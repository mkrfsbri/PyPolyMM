"""Core MarketMaker orchestrator."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, List, Optional

from ..config import BotConfig
from ..data.binance_feed import BinanceFeed
from ..data.gamma_client import GammaClient
from ..execution.order_manager import OrderManager
from ..monitoring.alerts import AlertManager
from ..risk.circuit_breaker import CircuitBreaker
from ..risk.position_sizer import can_trade
from ..state import BotState
from ..types import Market, Outcome, TradingPhase, VolRegime
from ..utils.time_utils import secs_until_next_window, time_remaining as calc_time_remaining
from .pricing import calculate_quotes
from .signals import generate_directional_signal
from .volatility import detect_regime, size_for_regime

_LOW_FILL_RATE_THRESHOLD = 0.10   # warn if fill rate drops below 10%
_FILL_RATE_CHECK_WINDOWS = 10     # check after every N windows traded

logger = logging.getLogger(__name__)


class MarketMaker:
    """
    Main loop: discover markets, trade windows, handle settlement.
    """

    def __init__(
        self,
        config: BotConfig,
        state: BotState,
        binance_feed: BinanceFeed,
        order_manager: OrderManager,
        gamma_client: GammaClient,
        circuit_breaker: CircuitBreaker,
        on_metrics_update: Optional[Callable] = None,
        trade_log=None,
        alerts: Optional[AlertManager] = None,
    ) -> None:
        self._config = config
        self._state = state
        self._binance = binance_feed
        self._order_manager = order_manager
        self._gamma = gamma_client
        self._cb = circuit_breaker
        self._on_metrics = on_metrics_update
        self._trade_log = trade_log
        self._alerts = alerts or AlertManager()
        self._windows_traded = 0

    async def run(self) -> None:
        """Infinite market making loop."""
        logger.info("MarketMaker started. Assets: %s", self._config.strategy.assets)

        while True:
            try:
                await self._cycle()
            except asyncio.CancelledError:
                logger.info("MarketMaker cancelled — shutting down")
                await self._order_manager.emergency_cancel()
                break
            except Exception as exc:
                logger.error("Unexpected error in MM loop: %s", exc, exc_info=True)
                await asyncio.sleep(5)

    async def _cycle(self) -> None:
        sc = self._config.strategy
        assets = sc.assets
        market_types = (
            ["5m", "15m"] if sc.market_type == "both"
            else [sc.market_type]
        )

        # Discover all active markets concurrently
        discover_tasks = [
            self._gamma.find_active_market(asset, mt)
            for asset in assets
            for mt in market_types
        ]
        discovered = await asyncio.gather(*discover_tasks, return_exceptions=True)

        # Pair each result with (asset, mt)
        pairs = [
            (asset, mt)
            for asset in assets
            for mt in market_types
        ]

        tradeable: list[Market] = []
        cfg = self._config.risk
        for (asset, mt), market in zip(pairs, discovered):
            if isinstance(market, Exception) or market is None:
                logger.debug("No active %s market for %s", mt, asset)
                continue
            remaining = calc_time_remaining(market)
            if remaining < cfg.pre_settlement_cancel_secs + 5:
                logger.debug("Window too close to end for %s/%s", asset, mt)
                continue
            if len(tradeable) >= cfg.max_concurrent_markets:
                logger.debug("Max concurrent markets reached, skipping %s/%s", asset, mt)
                continue
            tradeable.append(market)

        if not tradeable:
            mt = market_types[0]
            wait = min(secs_until_next_window(mt), 30.0)
            logger.info("No active markets — waiting %.0fs for next window", wait)
            await asyncio.sleep(max(1.0, wait))
            return

        # Trade all markets in parallel
        async def _trade_one(market: Market) -> None:
            self._state.set_current_market(market.asset, market)
            try:
                await self._trade_window(market)
            finally:
                self._state.set_current_market(market.asset, None)

        await asyncio.gather(*[_trade_one(m) for m in tradeable], return_exceptions=True)

    async def _trade_window(self, market: Market) -> None:
        """Trade a single market window from entry to Phase D exit."""
        asset = market.asset
        sc = self._config.strategy

        # Record open price
        open_price = self._state.get_asset_price(asset)
        self._state.set_window_open_price(asset, open_price)
        logger.info(
            "Window open: %s | ends in %.0fs | open_price=%.2f",
            market.slug,
            calc_time_remaining(market),
            open_price,
        )

        active_up_id: Optional[str] = None
        active_down_id: Optional[str] = None
        fee_refresh_counter = 0
        _FEE_REFRESH_EVERY = 30  # refresh every 30 quote cycles (~60s)

        while True:
            remaining = calc_time_remaining(market)
            phase = self._determine_phase(remaining)
            self._state.current_phase = phase

            # Phase D — cancel and exit
            if phase == TradingPhase.PHASE_D:
                logger.info("Phase D: cancelling all for %s", market.slug)
                await self._order_manager.cancel_all_for_market(market)
                active_up_id = active_down_id = None
                break

            # Risk checks
            ok, reason = can_trade(self._state, self._config)
            if not ok:
                logger.warning("Risk check failed: %s — pausing", reason)
                await self._order_manager.cancel_all_for_market(market)
                active_up_id = active_down_id = None
                await asyncio.sleep(sc.quote_refresh_secs)
                continue

            cb_ok, cb_reason = self._cb.check()
            if not cb_ok:
                logger.warning("Circuit breaker: %s", cb_reason)
                await self._order_manager.cancel_all_for_market(market)
                active_up_id = active_down_id = None
                await asyncio.sleep(sc.quote_refresh_secs)
                continue

            # Periodic fee-rate refresh
            fee_refresh_counter += 1
            if fee_refresh_counter >= _FEE_REFRESH_EVERY:
                fee_refresh_counter = 0
                new_fee = await self._gamma.refresh_fee_rate(market)
                if new_fee and new_fee != market.fee_rate_bps:
                    logger.info("Fee rate updated: %d → %d bps", market.fee_rate_bps, new_fee)
                    market.fee_rate_bps = new_fee

            # Update vol regime
            candles = self._binance.get_candles(asset)
            asset_price = self._state.get_asset_price(asset)
            regime = detect_regime(candles, asset_price, sc.vol_lookback_minutes)
            self._state.vol_regime = regime

            # Directional signal
            signal = generate_directional_signal(self._state, candles, asset)

            # Calculate quotes
            quotes = calculate_quotes(
                state=self._state,
                market=market,
                config=sc,
                phase=phase,
                directional_signal=signal,
                vol_regime=regime,
                time_remaining_secs=remaining,
            )

            # Adjust size for regime
            quotes.up_size = size_for_regime(regime, sc.order_size)
            quotes.down_size = size_for_regime(regime, sc.order_size)

            old_ids = [i for i in [active_up_id, active_down_id] if i]

            if old_ids:
                active_up_id, active_down_id = await self._order_manager.cancel_and_replace(
                    old_ids=old_ids,
                    market=market,
                    up_bid=quotes.up_bid,
                    down_bid=quotes.down_bid,
                    up_size=quotes.up_size,
                    down_size=quotes.down_size,
                    fee_rate_bps=market.fee_rate_bps,
                    post_only=sc.post_only,
                )
            else:
                active_up_id, active_down_id = await self._order_manager.place_quote_pair(
                    market=market,
                    up_bid=quotes.up_bid,
                    down_bid=quotes.down_bid,
                    up_size=quotes.up_size,
                    down_size=quotes.down_size,
                    fee_rate_bps=market.fee_rate_bps,
                    post_only=sc.post_only,
                )

            # Track quote placements for fill rate
            self._state.increment_quotes(2)

            logger.debug(
                "Quotes [%s] UP=%.4f DOWN=%.4f phase=%s regime=%s remaining=%.0fs",
                market.slug, quotes.up_bid, quotes.down_bid,
                phase.value, regime.value, remaining,
            )

            # Push metrics update
            if self._on_metrics:
                self._on_metrics(self._state.get_metrics())

            await asyncio.sleep(sc.quote_refresh_secs)

        # --- Settlement ---
        await self._settle_window(market)

    async def _settle_window(self, market: Market) -> None:
        """Query Gamma API for resolution and compute PnL."""
        # Brief wait to let Polymarket propagate resolution
        await asyncio.sleep(8)

        asset = market.asset
        inv = self._state.get_inventory(asset)
        inv_up = inv.get(Outcome.UP, 0.0)
        inv_down = inv.get(Outcome.DOWN, 0.0)

        # Query actual resolution from Gamma API (up to 60s poll)
        winner = await self._gamma.wait_for_resolution(market, timeout=60.0)

        pnl = 0.0
        rebate_est = 0.0

        if inv_up > 0 or inv_down > 0:
            if winner == "UP":
                pnl = inv_up * 1.0 - inv_down * 0.0   # winning tokens worth $1
                self._state.record_win() if inv_up >= inv_down else self._state.record_loss()
            elif winner == "DOWN":
                pnl = inv_down * 1.0 - inv_up * 0.0
                self._state.record_win() if inv_down >= inv_up else self._state.record_loss()
            else:
                logger.warning("Settlement unknown for %s — no PnL recorded", market.slug)

            # Estimate rebate (25% of taker fees on our maker quotes)
            from ..utils.math_utils import maker_rebate, taker_fee
            total_inv = inv_up + inv_down
            avg_price = 0.45  # approximate mid
            rebate_est = maker_rebate(taker_fee(market.fee_rate_bps, avg_price, total_inv))
            self._state.add_rebate_estimate(rebate_est)

        self._state.add_daily_pnl(pnl)

        logger.info(
            "Settlement %s: winner=%s inv_up=%.2f inv_down=%.2f pnl=%.4f rebate=%.4f",
            market.slug, winner or "?", inv_up, inv_down, pnl, rebate_est,
        )

        # Persist to trade log
        if self._trade_log and (inv_up > 0 or inv_down > 0):
            import time as _time
            await self._trade_log.log_settlement(
                timestamp=_time.time(),
                market_slug=market.slug,
                asset=asset,
                winning_outcome=winner or "UNKNOWN",
                inv_up=inv_up,
                inv_down=inv_down,
                pnl=pnl,
                rebate_est=rebate_est,
                cumulative_pnl=self._state.total_pnl,
            )

        # Reset inventory for this asset
        self._state.reset_inventory(asset)
        self._state.current_phase = TradingPhase.IDLE

        # Send settlement alert
        if winner and (inv_up > 0 or inv_down > 0):
            asyncio.create_task(
                self._alerts.settlement(market.slug, winner, pnl)
            )

        # Periodic fill rate check
        self._windows_traded += 1
        if self._windows_traded % _FILL_RATE_CHECK_WINDOWS == 0:
            fill_rate = self._state.fill_rate
            if fill_rate < _LOW_FILL_RATE_THRESHOLD and fill_rate > 0:
                logger.warning("Low fill rate: %.1f%%", fill_rate * 100)
                asyncio.create_task(self._alerts.low_fill_rate(fill_rate))

    def _determine_phase(self, remaining: float) -> TradingPhase:
        sc = self._config.strategy
        if remaining <= sc.phase_d_start_secs:
            return TradingPhase.PHASE_D
        if remaining <= sc.phase_b_end_secs:
            return TradingPhase.PHASE_C
        if remaining <= sc.phase_a_end_secs:
            return TradingPhase.PHASE_B
        return TradingPhase.PHASE_A
