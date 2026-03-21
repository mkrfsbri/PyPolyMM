"""Tests for volatility regime detection."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from bot.strategy.volatility import detect_regime, spread_for_regime, size_for_regime
from bot.types import VolRegime
from bot.utils.math_utils import calculate_atr


def make_candles(high_low_spread: float, n: int = 20, base: float = 50000.0):
    return [
        {
            "open": base,
            "high": base + high_low_spread / 2,
            "low": base - high_low_spread / 2,
            "close": base,
        }
        for _ in range(n)
    ]


def test_atr_flat():
    candles = make_candles(0.0)
    atr = calculate_atr(candles)
    assert atr == 0.0


def test_atr_nonzero():
    candles = make_candles(100.0)
    atr = calculate_atr(candles)
    assert atr > 0


def test_regime_low():
    # ATR pct < 0.05%
    candles = make_candles(10.0, base=50000.0)  # 0.02% range
    regime = detect_regime(candles, 50000.0)
    assert regime == VolRegime.LOW


def test_regime_medium():
    # 0.05% <= ATR pct < 0.15%
    candles = make_candles(40.0, base=50000.0)  # ~0.08%
    regime = detect_regime(candles, 50000.0)
    assert regime == VolRegime.MEDIUM


def test_regime_high():
    # ATR pct >= 0.15%
    candles = make_candles(200.0, base=50000.0)  # ~0.4%
    regime = detect_regime(candles, 50000.0)
    assert regime == VolRegime.HIGH


def test_regime_empty_candles():
    assert detect_regime([], 50000.0) == VolRegime.MEDIUM


def test_regime_zero_price():
    candles = make_candles(100.0)
    assert detect_regime(candles, 0.0) == VolRegime.MEDIUM


def test_spread_for_regime():
    base = 0.04
    assert spread_for_regime(VolRegime.LOW, base) < spread_for_regime(VolRegime.MEDIUM, base)
    assert spread_for_regime(VolRegime.MEDIUM, base) < spread_for_regime(VolRegime.HIGH, base)
    assert spread_for_regime(VolRegime.MEDIUM, base) == base


def test_size_for_regime():
    base = 10.0
    assert size_for_regime(VolRegime.LOW, base) > size_for_regime(VolRegime.MEDIUM, base)
    assert size_for_regime(VolRegime.MEDIUM, base) > size_for_regime(VolRegime.HIGH, base)
    assert size_for_regime(VolRegime.MEDIUM, base) == base
