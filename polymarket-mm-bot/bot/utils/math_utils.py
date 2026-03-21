"""Math utilities: ATR, Kelly, fee calculation."""
from __future__ import annotations

from typing import List, Sequence


def calculate_atr(candles: List[dict], period: int = 15) -> float:
    """Average True Range from list of {high, low, close} candles."""
    if len(candles) < 2:
        return 0.0

    true_ranges: List[float] = []
    for i in range(1, len(candles)):
        high = candles[i]["high"]
        low = candles[i]["low"]
        prev_close = candles[i - 1]["close"]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        true_ranges.append(tr)

    if not true_ranges:
        return 0.0

    recent = true_ranges[-period:]
    return sum(recent) / len(recent)


def half_kelly_fraction(edge: float, odds: float) -> float:
    """Half-Kelly position sizing fraction."""
    if odds <= 0:
        return 0.0
    f = edge / odds / 2.0
    return max(0.0, min(0.05, f))


def taker_fee(base_rate_bps: int, price: float, size: float) -> float:
    """Calculate taker fee for a given trade."""
    rate = base_rate_bps / 10_000
    return rate * min(price, 1.0 - price) * size


def maker_rebate(taker_fee_collected: float) -> float:
    """Maker rebate = 25% of taker fees collected."""
    return taker_fee_collected * 0.25


def round_price(price: float, tick: float = 0.01) -> float:
    """Round to nearest tick."""
    return round(round(price / tick) * tick, 10)


def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def slope(values: Sequence[float]) -> float:
    """Linear regression slope of a sequence (normalised per step)."""
    n = len(values)
    if n < 2:
        return 0.0
    xs = list(range(n))
    x_mean = sum(xs) / n
    y_mean = sum(values) / n
    num = sum((xs[i] - x_mean) * (values[i] - y_mean) for i in range(n))
    denom = sum((xs[i] - x_mean) ** 2 for i in range(n))
    if denom == 0:
        return 0.0
    return num / denom
