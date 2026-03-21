"""Directional signal generation: delta, momentum, book imbalance."""
from __future__ import annotations

from typing import List, Optional, Tuple

from ..state import BotState
from ..types import OrderBook, Outcome
from ..utils.math_utils import slope, clamp


def calculate_window_delta(state: BotState, asset: str = "btc") -> float:
    """(current_price - open_price) / open_price."""
    return state.get_window_delta(asset)


def calculate_momentum(candles_1m: List[dict], lookback: int = 5) -> float:
    """Normalised slope of last `lookback` close prices."""
    if len(candles_1m) < lookback:
        return 0.0
    closes = [c["close"] for c in candles_1m[-lookback:]]
    if closes[0] == 0:
        return 0.0
    # Normalise to price scale
    s = slope(closes)
    return s / closes[0]


def calculate_orderbook_imbalance(
    book_up: Optional[OrderBook],
    book_down: Optional[OrderBook],
) -> float:
    """
    Positive → more UP buy pressure, negative → more DOWN buy pressure.
    Returns value in [-1, 1].
    """
    if book_up is None or book_down is None:
        return 0.0

    def bid_vol(book: OrderBook, levels: int = 3) -> float:
        return sum(b.size for b in book.bids[:levels])

    def ask_vol(book: OrderBook, levels: int = 3) -> float:
        return sum(a.size for a in book.asks[:levels])

    up_bid = bid_vol(book_up)
    down_bid = bid_vol(book_down)
    total = up_bid + down_bid
    if total == 0:
        return 0.0
    return (up_bid - down_bid) / total


def generate_directional_signal(
    state: BotState,
    candles_1m: List[dict],
    asset: str = "btc",
) -> Tuple[Outcome, float]:
    """
    Combine delta (50%), momentum (30%), book imbalance (20%)
    to produce a directional signal.

    Returns (predicted_outcome, confidence 0..1).
    """
    delta = calculate_window_delta(state, asset)
    momentum = calculate_momentum(candles_1m)

    market = state.get_current_market(asset)
    imbalance = 0.0
    if market:
        book_up = state.get_orderbook(market.token_id_up)
        book_down = state.get_orderbook(market.token_id_down)
        imbalance = calculate_orderbook_imbalance(book_up, book_down)

    # Weighted composite (all signals are positive=UP)
    raw = 0.50 * delta * 20 + 0.30 * momentum * 100 + 0.20 * imbalance
    # Map to [0, 1] via sigmoid-like clamp
    confidence = clamp((raw + 1.0) / 2.0, 0.0, 1.0)

    predicted = Outcome.UP if confidence >= 0.5 else Outcome.DOWN
    # Normalise confidence to distance from 0.5
    final_confidence = abs(confidence - 0.5) * 2.0  # 0..1 where 1 = very sure

    return predicted, final_confidence
