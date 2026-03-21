"""
Backtest runner: replay historical Binance 1m candles through the MM strategy.

Usage:
    python -m bot.backtest --asset btc --days 7 --bankroll 1000

Fetches historical klines from Binance REST API and simulates the full
4-phase MM strategy with configurable fill probability, writing results
to backtest_results.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass
from typing import List, Optional

import httpx

from .config import BotConfig, RiskConfig, StrategyConfig
from .state import BotState
from .strategy.pricing import calculate_quotes
from .strategy.signals import generate_directional_signal
from .strategy.volatility import detect_regime, size_for_regime
from .types import Market, MarketType, Outcome, TradingPhase, VolRegime
from .utils.math_utils import maker_rebate, taker_fee
from .utils.time_utils import get_period_secs

logger = logging.getLogger(__name__)

_BINANCE_REST = "https://api.binance.com"
_CANDLES_PER_WINDOW = {"5m": 5, "15m": 15}


@dataclass
class BacktestResult:
    asset: str
    market_type: str
    days: int
    total_windows: int
    traded_windows: int
    total_pnl: float
    total_rebate: float
    wins: int
    losses: int
    win_rate: float
    avg_pnl_per_window: float
    max_drawdown: float
    fill_rate: float
    final_bankroll: float


async def fetch_klines(
    asset: str, interval: str = "1m", days: int = 7
) -> List[dict]:
    """Fetch historical klines from Binance REST API."""
    symbol = f"{asset.upper()}USDT"
    limit = min(1000, days * 24 * 60)  # 1m candles, max 1000 per call
    url = f"{_BINANCE_REST}/api/v3/klines"

    all_candles: List[dict] = []
    end_time = int(time.time() * 1000)
    start_time = end_time - days * 86400 * 1000

    async with httpx.AsyncClient(timeout=30.0) as client:
        while start_time < end_time:
            params = {
                "symbol": symbol,
                "interval": interval,
                "startTime": start_time,
                "endTime": end_time,
                "limit": 1000,
            }
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            raw = resp.json()
            if not raw:
                break

            for k in raw:
                all_candles.append({
                    "ts": k[0] / 1000.0,
                    "open": float(k[1]),
                    "high": float(k[2]),
                    "low": float(k[3]),
                    "close": float(k[4]),
                    "volume": float(k[5]),
                })

            start_time = int(raw[-1][0]) + 60_000  # move past last candle
            await asyncio.sleep(0.1)  # rate-limit friendly

    logger.info("Fetched %d 1m candles for %s", len(all_candles), asset)
    return all_candles


def group_into_windows(candles: List[dict], period_secs: int) -> List[List[dict]]:
    """Group 1m candles into market windows."""
    windows: List[List[dict]] = []
    current_window: List[dict] = []
    window_start: Optional[float] = None

    for c in candles:
        ts = c["ts"]
        win_ts = ts - (int(ts) % period_secs)
        if window_start is None:
            window_start = win_ts
        if win_ts != window_start:
            if current_window:
                windows.append(current_window)
            current_window = []
            window_start = win_ts
        current_window.append(c)

    if current_window:
        windows.append(current_window)

    return windows


def simulate_window(
    window_candles: List[dict],
    prior_candles: List[dict],
    config: StrategyConfig,
    risk: RiskConfig,
    state: BotState,
    fill_prob: float = 0.35,
) -> dict:
    """
    Simulate one market window.
    Returns dict with pnl, rebate, inv_up, inv_down, winner.
    """
    import random

    if len(window_candles) < 2:
        return {"pnl": 0, "rebate": 0, "inv_up": 0, "inv_down": 0, "winner": None}

    open_candle = window_candles[0]
    close_candle = window_candles[-1]
    open_price = open_candle["open"]
    close_price = close_candle["close"]

    # Determine actual outcome
    winner = Outcome.UP if close_price > open_price else Outcome.DOWN

    state.set_window_open_price("btc", open_price)
    state.set_asset_price("btc", open_price)

    period_secs = len(window_candles) * 60
    # Fake market object
    now = window_candles[0]["ts"]
    market = Market(
        condition_id="backtest",
        slug=f"backtest-{int(now)}",
        token_id_up="token_up",
        token_id_down="token_down",
        start_ts=now,
        end_ts=now + period_secs,
        market_type=MarketType.FIVE_MIN,
        asset="btc",
        fee_rate_bps=int(risk.bankroll * 0),  # simplified: 0 for now
    )

    total_inv_up = 0.0
    total_inv_down = 0.0
    quotes_count = 0
    fills = 0

    # Simulate quote-refresh loop through the window
    for i, candle in enumerate(window_candles):
        elapsed = i * 60
        remaining = period_secs - elapsed
        phase = _determine_phase(remaining, config)

        if phase == TradingPhase.PHASE_D:
            break

        # Update simulated price
        state.set_asset_price("btc", candle["close"])

        # Build rolling candle window for signals
        all_so_far = prior_candles + window_candles[:i + 1]
        regime = detect_regime(all_so_far, candle["close"], config.vol_lookback_minutes)
        signal = generate_directional_signal(state, all_so_far)

        quotes = calculate_quotes(
            state=state,
            market=market,
            config=config,
            phase=phase,
            directional_signal=signal,
            vol_regime=regime,
            time_remaining_secs=remaining,
        )
        quotes.up_size = size_for_regime(regime, config.order_size)
        quotes.down_size = size_for_regime(regime, config.order_size)

        quotes_count += 2  # one quote per side per refresh

        # Simulate fills against the candle's range
        if random.random() < fill_prob:
            # UP fill: bid must be within candle range
            if candle["low"] <= quotes.up_bid <= candle["high"]:
                total_inv_up += quotes.up_size
                fills += 1
                state.add_inventory("btc", Outcome.UP, quotes.up_size)

        if random.random() < fill_prob:
            # DOWN fill
            if candle["low"] <= quotes.down_bid <= candle["high"]:
                total_inv_down += quotes.down_size
                fills += 1
                state.add_inventory("btc", Outcome.DOWN, quotes.down_size)

    # Settlement PnL
    pnl = 0.0
    if winner == Outcome.UP:
        pnl = total_inv_up * 1.0 - total_inv_down * 0.0
    else:
        pnl = total_inv_down * 1.0 - total_inv_up * 0.0

    # Rebate estimate (25% of taker fees our quotes attracted)
    total_inv = total_inv_up + total_inv_down
    avg_price = 0.45
    fee_bps = 200  # ~2% typical
    rebate = maker_rebate(taker_fee(fee_bps, avg_price, total_inv))

    state.reset_inventory("btc")

    return {
        "pnl": pnl,
        "rebate": rebate,
        "inv_up": total_inv_up,
        "inv_down": total_inv_down,
        "winner": winner.value,
        "fills": fills,
        "quotes": quotes_count,
    }


def _determine_phase(remaining: float, config: StrategyConfig) -> TradingPhase:
    if remaining <= config.phase_d_start_secs:
        return TradingPhase.PHASE_D
    if remaining <= config.phase_b_end_secs:
        return TradingPhase.PHASE_C
    if remaining <= config.phase_a_end_secs:
        return TradingPhase.PHASE_B
    return TradingPhase.PHASE_A


async def run_backtest(
    asset: str = "btc",
    market_type: str = "5m",
    days: int = 7,
    bankroll: float = 1000.0,
    fill_prob: float = 0.35,
    output_file: str = "backtest_results.json",
) -> BacktestResult:
    """Run full backtest and return results."""
    logging.basicConfig(level=logging.INFO)

    # Load config
    config = BotConfig.load("config.toml")
    config.risk.bankroll = bankroll
    state = BotState()

    # Fetch candles
    logger.info("Fetching %d days of 1m candles for %s...", days, asset.upper())
    candles = await fetch_klines(asset, "1m", days)

    period_secs = get_period_secs(market_type)
    windows = group_into_windows(candles, period_secs)
    logger.info("Grouped into %d windows (%s)", len(windows), market_type)

    # Run simulation
    total_pnl = 0.0
    total_rebate = 0.0
    wins = 0
    losses = 0
    traded = 0
    fill_total = 0
    quote_total = 0
    pnl_series = []
    peak_pnl = 0.0
    max_drawdown = 0.0
    window_results = []

    lookback = 30  # candles of prior history for signals

    for i, window in enumerate(windows):
        prior = candles[max(0, sum(len(w) for w in windows[:i]) - lookback):
                        sum(len(w) for w in windows[:i])]

        result = simulate_window(
            window_candles=window,
            prior_candles=prior,
            config=config.strategy,
            risk=config.risk,
            state=state,
            fill_prob=fill_prob,
        )

        if result["fills"] == 0:
            window_results.append({**result, "window": i})
            continue

        traded += 1
        pnl = result["pnl"] + result["rebate"]
        total_pnl += pnl
        total_rebate += result["rebate"]
        fill_total += result["fills"]
        quote_total += result["quotes"]

        if result["winner"] and (
            (result["winner"] == "UP" and result["inv_up"] >= result["inv_down"]) or
            (result["winner"] == "DOWN" and result["inv_down"] >= result["inv_up"])
        ):
            wins += 1
        else:
            losses += 1

        pnl_series.append(total_pnl)
        peak_pnl = max(peak_pnl, total_pnl)
        drawdown = peak_pnl - total_pnl
        max_drawdown = max(max_drawdown, drawdown)
        window_results.append({**result, "window": i, "cumulative_pnl": total_pnl})

    total_settled = wins + losses
    win_rate = wins / total_settled if total_settled > 0 else 0.0
    avg_pnl = total_pnl / traded if traded > 0 else 0.0
    fill_rate = fill_total / quote_total if quote_total > 0 else 0.0

    result = BacktestResult(
        asset=asset,
        market_type=market_type,
        days=days,
        total_windows=len(windows),
        traded_windows=traded,
        total_pnl=round(total_pnl, 4),
        total_rebate=round(total_rebate, 4),
        wins=wins,
        losses=losses,
        win_rate=round(win_rate, 4),
        avg_pnl_per_window=round(avg_pnl, 4),
        max_drawdown=round(max_drawdown, 4),
        fill_rate=round(fill_rate, 4),
        final_bankroll=round(bankroll + total_pnl, 4),
    )

    output = {
        "summary": asdict(result),
        "windows": window_results,
        "pnl_series": pnl_series,
    }
    with open(output_file, "w") as f:
        json.dump(output, f, indent=2)

    logger.info("=== BACKTEST RESULTS ===")
    logger.info("Windows:     %d total / %d traded", len(windows), traded)
    logger.info("Win rate:    %.1f%%", win_rate * 100)
    logger.info("Fill rate:   %.1f%%", fill_rate * 100)
    logger.info("Total PnL:   $%.4f", total_pnl)
    logger.info("Total rebate:$%.4f", total_rebate)
    logger.info("Max drawdown:$%.4f", max_drawdown)
    logger.info("Final bank:  $%.2f", bankroll + total_pnl)
    logger.info("Results saved to %s", output_file)

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Polymarket MM Bot Backtester")
    parser.add_argument("--asset", default="btc", help="Asset (btc/eth/sol)")
    parser.add_argument("--market-type", default="5m", choices=["5m", "15m"])
    parser.add_argument("--days", type=int, default=7, help="Days of history")
    parser.add_argument("--bankroll", type=float, default=1000.0)
    parser.add_argument("--fill-prob", type=float, default=0.35,
                        help="Simulated fill probability per quote (0-1)")
    parser.add_argument("--output", default="backtest_results.json")
    args = parser.parse_args()

    asyncio.run(run_backtest(
        asset=args.asset,
        market_type=args.market_type,
        days=args.days,
        bankroll=args.bankroll,
        fill_prob=args.fill_prob,
        output_file=args.output,
    ))


if __name__ == "__main__":
    main()
