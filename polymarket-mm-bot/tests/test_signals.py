"""Tests for signal generation."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from bot.strategy.signals import (
    calculate_window_delta,
    calculate_momentum,
    calculate_orderbook_imbalance,
    generate_directional_signal,
)
from bot.state import BotState
from bot.types import Outcome, OrderBook, PriceLevel


@pytest.fixture
def state():
    s = BotState()
    s.set_asset_price("btc", 50000.0)
    s.set_window_open_price("btc", 49000.0)
    return s


def test_window_delta_positive(state):
    delta = calculate_window_delta(state, "btc")
    expected = (50000 - 49000) / 49000
    assert abs(delta - expected) < 1e-9


def test_window_delta_zero_open(state):
    state.set_window_open_price("btc", 0.0)
    assert calculate_window_delta(state, "btc") == 0.0


def test_momentum_uptrend():
    candles = [{"close": float(i)} for i in range(100, 110)]
    m = calculate_momentum(candles, lookback=5)
    assert m > 0


def test_momentum_downtrend():
    candles = [{"close": float(i)} for i in range(110, 100, -1)]
    m = calculate_momentum(candles, lookback=5)
    assert m < 0


def test_momentum_flat():
    candles = [{"close": 100.0} for _ in range(10)]
    m = calculate_momentum(candles)
    assert m == 0.0


def test_momentum_insufficient_data():
    candles = [{"close": 100.0}]
    assert calculate_momentum(candles, lookback=5) == 0.0


def test_orderbook_imbalance_up_heavy():
    book_up = OrderBook(
        token_id="up",
        bids=[PriceLevel(0.45, 100), PriceLevel(0.44, 50)],
        asks=[PriceLevel(0.46, 10)],
    )
    book_down = OrderBook(
        token_id="down",
        bids=[PriceLevel(0.45, 10), PriceLevel(0.44, 5)],
        asks=[PriceLevel(0.46, 100)],
    )
    imbalance = calculate_orderbook_imbalance(book_up, book_down)
    assert imbalance > 0  # positive = more UP pressure


def test_orderbook_imbalance_none():
    assert calculate_orderbook_imbalance(None, None) == 0.0


def test_directional_signal_up(state):
    # BTC up 2% from open → should signal UP
    state.set_asset_price("btc", 49000 * 1.02)
    state.set_window_open_price("btc", 49000.0)
    candles = [{"close": float(49000 + i * 100)} for i in range(10)]
    outcome, confidence = generate_directional_signal(state, candles, "btc")
    assert outcome == Outcome.UP
    assert 0.0 <= confidence <= 1.0


def test_directional_signal_down(state):
    # BTC down 2% from open
    state.set_asset_price("btc", 49000 * 0.98)
    state.set_window_open_price("btc", 49000.0)
    candles = [{"close": float(49000 - i * 100)} for i in range(10)]
    outcome, confidence = generate_directional_signal(state, candles, "btc")
    assert outcome == Outcome.DOWN
    assert 0.0 <= confidence <= 1.0


def test_directional_confidence_range(state):
    candles = [{"close": 50000.0} for _ in range(10)]
    _, confidence = generate_directional_signal(state, candles, "btc")
    assert 0.0 <= confidence <= 1.0
