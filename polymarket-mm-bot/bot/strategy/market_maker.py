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
from ..risk.circuit_breaker import CircuitBreaker
from ..risk.position_sizer import can_trade
from ..state import BotState
from ..types import Market, Outcome, TradingPhase, VolRegime
from ..utils.time_utils import secs_until_next_window, time_remaining as calc_time_remaining
from .pricing import calculate_quotes
from .signals import generate_directional_signal
from .volatility import detect_regime, size_for_regime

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
    ) -> None:
        self._config = config
        self._state = state
        self._binance = binance_feed
        self._order_manager = order_manager
        self._gamma = gamma_client
        self._cb = circuit_breaker
        self._on_metrics = on_metrics_update
        self._trade_log = trade_log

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

        traded_any = False
        for asset in assets:
            for mt in market_types:
                market = await self._gamma.find_active_market(asset, mt)
                if market is None:
                    logger.debug("No active %s market for %s", mt, asset)
                    continue

                remaining = calc_time_remaining(market)
                cfg = self._config.risk
                if remaining < cfg.pre_settlement_cancel_secs + 5:
                    logger.debug("Window too close to end for %s/%s", asset, mt)
                    continue

                self._state.set_current_market(asset, market)
                await self._trade_window(market)
                self._state.set_current_market(asset, None)
                traded_any = True

        if not traded_any:
            # Wait until next window
            mt = market_types[0]
            wait = secs_until_next_window(mt)
            wait = min(wait, 30.0)
            logger.info("No active markets — waiting %.0fs for next window", wait)
            await asyncio.sleep(max(1.0, wait))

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
        """Wait for settlement and compute PnL."""
        # Wait for market to resolve (~10s after end)
        await asyncio.sleep(12)

        asset = market.asset
        inv = self._state.get_inventory(asset)
        inv_up = inv.get(Outcome.UP, 0.0)
        inv_down = inv.get(Outcome.DOWN, 0.0)

        if inv_up == 0 and inv_down == 0:
            logger.info("No inventory at settlement for %s", market.slug)
            return

        # TODO: Query actual resolution from Gamma API
        # For now: assume no position changes (PnL calculated on fills)
        logger.info(
            "Settlement %s: inv_up=%.2f inv_down=%.2f",
            market.slug, inv_up, inv_down,
        )

        # Reset inventory for this asset
        self._state.reset_inventory(asset)
        self._state.current_phase = TradingPhase.IDLE

    def _determine_phase(self, remaining: float) -> TradingPhase:
        sc = self._config.strategy
        if remaining <= sc.phase_d_start_secs:
            return TradingPhase.PHASE_D
        if remaining <= sc.phase_b_end_secs:
            return TradingPhase.PHASE_C
        if remaining <= sc.phase_a_end_secs:
            return TradingPhase.PHASE_B
        return TradingPhase.PHASE_A
