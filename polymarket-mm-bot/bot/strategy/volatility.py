"""Volatility regime detection using ATR."""
from __future__ import annotations

from typing import List

from ..types import VolRegime
from ..utils.math_utils import calculate_atr


def detect_regime(candles_1m: List[dict], asset_price: float, period: int = 15) -> VolRegime:
    """Detect volatility regime from 1-minute candles."""
    if not candles_1m or asset_price <= 0:
        return VolRegime.MEDIUM

    atr = calculate_atr(candles_1m, period)
    if atr == 0:
        return VolRegime.MEDIUM

    atr_pct = atr / asset_price * 100.0

    if atr_pct < 0.05:
        return VolRegime.LOW
    if atr_pct < 0.15:
        return VolRegime.MEDIUM
    return VolRegime.HIGH


def spread_for_regime(regime: VolRegime, base_spread: float) -> float:
    multipliers = {
        VolRegime.LOW: 0.7,
        VolRegime.MEDIUM: 1.0,
        VolRegime.HIGH: 1.5,
    }
    return base_spread * multipliers[regime]


def size_for_regime(regime: VolRegime, base_size: float) -> float:
    multipliers = {
        VolRegime.LOW: 1.3,
        VolRegime.MEDIUM: 1.0,
        VolRegime.HIGH: 0.6,
    }
    return base_size * multipliers[regime]
