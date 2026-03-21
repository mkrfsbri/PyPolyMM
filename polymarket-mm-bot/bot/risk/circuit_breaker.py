"""Circuit breaker: auto-pause on loss streaks and daily limits."""
from __future__ import annotations

import logging
from typing import Tuple

from ..config import RiskConfig
from ..state import BotState

logger = logging.getLogger(__name__)


class CircuitBreaker:
    def __init__(self, state: BotState, risk_config: RiskConfig) -> None:
        self._state = state
        self._risk = risk_config

    def check(self) -> Tuple[bool, str]:
        """Returns (ok, reason). If not ok, trading should be halted."""
        rc = self._risk

        # Check manual pause
        if self._state.is_paused:
            return False, "Manual pause active"

        # Check consecutive loss limit
        if self._state.consecutive_losses >= rc.circuit_breaker_losses:
            self._state.pause()
            msg = f"Auto-paused: {self._state.consecutive_losses} consecutive losses"
            logger.warning("CIRCUIT BREAKER: %s", msg)
            return False, msg

        # Check daily loss limit
        daily_pnl = self._state.daily_pnl
        daily_limit = -rc.bankroll * rc.daily_loss_limit_pct
        if daily_pnl < daily_limit:
            self._state.pause()
            msg = f"Auto-paused: daily loss limit hit ({daily_pnl:.2f} < {daily_limit:.2f})"
            logger.warning("CIRCUIT BREAKER: %s", msg)
            return False, msg

        return True, ""

    def manual_resume(self) -> None:
        """Resume from manual or auto pause."""
        self._state.resume()
        logger.info("Circuit breaker reset — trading resumed")

    def reset_daily(self) -> None:
        """Called at UTC midnight to reset daily counters."""
        self._state.reset_daily()
        logger.info("Daily counters reset")
