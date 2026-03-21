"""Position sizing: Half-Kelly, exposure limits, risk checks."""
from __future__ import annotations

from typing import Tuple

from ..config import BotConfig
from ..state import BotState
from ..utils.math_utils import half_kelly_fraction


def can_trade(state: BotState, config: BotConfig) -> Tuple[bool, str]:
    """Returns (True, '') if trading is allowed, else (False, reason)."""
    rc = config.risk

    if state.is_paused:
        return False, "Bot is paused"

    daily_pnl = state.daily_pnl
    loss_limit = -rc.bankroll * rc.daily_loss_limit_pct
    if daily_pnl < loss_limit:
        return False, f"Daily loss limit hit (pnl={daily_pnl:.2f})"

    if state.consecutive_losses >= rc.circuit_breaker_losses:
        return False, f"Circuit breaker: {state.consecutive_losses} consecutive losses"

    return True, ""


def calculate_size(
    edge: float,
    odds: float,
    state: BotState,
    config: BotConfig,
    asset: str = "btc",
) -> float:
    """
    Half-Kelly position size.
    edge: estimated win probability advantage
    odds: payout multiple (e.g. ~2.0 for binary)
    """
    rc = config.risk
    f = half_kelly_fraction(edge, odds)
    raw_size = rc.bankroll * f

    # Cap by max exposure
    max_exposure = rc.bankroll * rc.max_exposure_pct
    raw_size = min(raw_size, max_exposure)

    # Check inventory ratio limit
    ratio = state.get_inventory_ratio(asset)
    if ratio > rc.max_inventory_ratio:
        raw_size *= 0.5  # reduce size if too unbalanced

    return max(5.0, round(raw_size))
