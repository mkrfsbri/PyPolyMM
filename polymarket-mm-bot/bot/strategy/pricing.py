"""Quote calculation: spread, skew, phases, inventory adjustment."""
from __future__ import annotations

from typing import Optional, Tuple

from ..config import StrategyConfig
from ..state import BotState
from ..types import Market, Outcome, QuotePair, TradingPhase, VolRegime
from ..utils.math_utils import clamp, round_price
from .volatility import spread_for_regime


_TICK = 0.01
_MIN_PRICE = 0.01
_SKEW_PER_10PCT = 0.03  # 3 cents skew per 10% inventory imbalance


def calculate_quotes(
    state: BotState,
    market: Market,
    config: StrategyConfig,
    phase: TradingPhase,
    directional_signal: Tuple[Outcome, float],  # (predicted, confidence)
    vol_regime: VolRegime,
    time_remaining_secs: float,
) -> QuotePair:
    """Core quote engine. Returns bid/ask prices and sizes for UP and DOWN tokens."""

    predicted_outcome, confidence = directional_signal
    base_spread = spread_for_regime(vol_regime, config.base_spread)

    mid = config.target_bid_price + base_spread / 2.0  # near 0.50

    # --- Phase A: symmetric pure MM ---
    up_bid = mid - base_spread / 2.0
    down_bid = mid - base_spread / 2.0
    up_size = config.order_size
    down_size = config.order_size

    # Time-decay: compress spread towards end of Phase A
    total_phase_a = 300.0 - config.phase_a_end_secs  # ~240s
    if phase == TradingPhase.PHASE_A and total_phase_a > 0:
        elapsed_pct = max(0.0, (total_phase_a - time_remaining_secs + config.phase_a_end_secs) / total_phase_a)
        spread_decay = base_spread * (1.0 - 0.5 * elapsed_pct)
        spread_decay = max(config.min_spread, spread_decay)
        up_bid = mid - spread_decay / 2.0
        down_bid = mid - spread_decay / 2.0

    # --- Phase B: begin directional skew ---
    elif phase == TradingPhase.PHASE_B and config.directional_bias_enabled:
        if confidence >= config.directional_threshold:
            shift = confidence * 0.02
            if predicted_outcome == Outcome.UP:
                down_bid += shift   # more aggressive on DOWN (hedge)
                up_bid -= shift     # back off UP slightly
            else:
                up_bid += shift
                down_bid -= shift

    # --- Phase C: heavy directional skew ---
    elif phase == TradingPhase.PHASE_C and config.directional_bias_enabled:
        if confidence >= config.directional_threshold:
            shift = confidence * 0.05
            if predicted_outcome == Outcome.UP:
                up_bid = mid - base_spread / 2.0 + shift   # aggressive UP side
                down_bid = mid - base_spread / 2.0 - shift  # pulled back DOWN
                down_size = config.order_size * 0.5
            else:
                down_bid = mid - base_spread / 2.0 + shift
                up_bid = mid - base_spread / 2.0 - shift
                up_size = config.order_size * 0.5

    # --- Inventory skew overlay (all phases) ---
    inv_ratio = state.get_inventory_ratio(market.asset)
    deviation = inv_ratio - 0.5  # positive → too much UP
    skew = deviation * _SKEW_PER_10PCT * 10.0  # scale per unit deviation
    up_bid -= skew    # if too much UP, lower UP bid to slow accumulation
    down_bid += skew  # and raise DOWN bid to rebalance

    # --- Clamp, round, apply max_token_price ---
    up_bid = round_price(clamp(up_bid, _MIN_PRICE, config.max_token_price), _TICK)
    down_bid = round_price(clamp(down_bid, _MIN_PRICE, config.max_token_price), _TICK)

    # Asks (we mainly quote bids, but keep asks for completeness)
    up_ask = round_price(clamp(up_bid + base_spread, _MIN_PRICE, 0.99), _TICK)
    down_ask = round_price(clamp(down_bid + base_spread, _MIN_PRICE, 0.99), _TICK)

    up_size = max(5.0, round(up_size))
    down_size = max(5.0, round(down_size))

    return QuotePair(
        up_bid=up_bid,
        up_ask=up_ask,
        down_bid=down_bid,
        down_ask=down_ask,
        up_size=up_size,
        down_size=down_size,
    )
