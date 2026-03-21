"""Time utilities: slug calculation, window alignment."""
from __future__ import annotations

import time
from typing import Optional

from ..types import Market, MarketType


def get_period_secs(market_type: str) -> int:
    if market_type == "5m":
        return 300
    if market_type == "15m":
        return 900
    raise ValueError(f"Unknown market_type: {market_type}")


def current_window_ts(period_secs: int, now: Optional[float] = None) -> int:
    """Return the start timestamp of the current window."""
    t = int(now if now is not None else time.time())
    return t - (t % period_secs)


def next_window_ts(period_secs: int, now: Optional[float] = None) -> int:
    return current_window_ts(period_secs, now) + period_secs


def get_slug(asset: str, market_type: str, now: Optional[float] = None) -> str:
    """Deterministic slug: {asset}-updown-{5m|15m}-{window_ts}"""
    period_secs = get_period_secs(market_type)
    window_ts = current_window_ts(period_secs, now)
    return f"{asset.lower()}-updown-{market_type}-{window_ts}"


def calculate_next_slug(asset: str, market_type: str, now: Optional[float] = None) -> str:
    period_secs = get_period_secs(market_type)
    ts = next_window_ts(period_secs, now)
    return f"{asset.lower()}-updown-{market_type}-{ts}"


def time_remaining(market: Market, now: Optional[float] = None) -> float:
    t = now if now is not None else time.time()
    return max(0.0, market.end_ts - t)


def secs_until_next_window(market_type: str, now: Optional[float] = None) -> float:
    period_secs = get_period_secs(market_type)
    t = now if now is not None else time.time()
    return next_window_ts(period_secs, t) - t
