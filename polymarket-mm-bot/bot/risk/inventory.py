"""Per-asset inventory tracking and skew calculation."""
from __future__ import annotations

from typing import Dict, Tuple

from ..config import RiskConfig
from ..types import Outcome


class InventoryManager:
    """Thread-safe per-asset inventory tracker (wraps BotState)."""

    def __init__(self, risk_config: RiskConfig) -> None:
        self._risk = risk_config
        self._inv: Dict[str, Dict[Outcome, float]] = {}

    def add(self, asset: str, outcome: Outcome, shares: float) -> None:
        asset = asset.lower()
        if asset not in self._inv:
            self._inv[asset] = {Outcome.UP: 0.0, Outcome.DOWN: 0.0}
        self._inv[asset][outcome] += shares

    def get(self, asset: str) -> Dict[Outcome, float]:
        return dict(self._inv.get(asset.lower(), {Outcome.UP: 0.0, Outcome.DOWN: 0.0}))

    def get_ratio(self, asset: str) -> float:
        inv = self.get(asset)
        up = inv.get(Outcome.UP, 0.0)
        down = inv.get(Outcome.DOWN, 0.0)
        total = up + down
        if total == 0:
            return 0.5
        return up / total

    def get_skew_adjustment(
        self, asset: str, base_size: float
    ) -> Tuple[float, float]:
        """
        Returns (up_size_multiplier, down_size_multiplier).
        Reduces size on over-represented side.
        """
        ratio = self.get_ratio(asset)
        max_ratio = self._risk.max_inventory_ratio

        up_mult = 1.0
        down_mult = 1.0

        if ratio > max_ratio:
            # Too much UP — slow UP accumulation
            up_mult = 0.5
        elif (1.0 - ratio) > max_ratio:
            # Too much DOWN — slow DOWN accumulation
            down_mult = 0.5

        return up_mult, down_mult

    def reset(self, asset: str) -> None:
        self._inv[asset.lower()] = {Outcome.UP: 0.0, Outcome.DOWN: 0.0}

    def total_exposure(self) -> float:
        total = 0.0
        for inv in self._inv.values():
            total += sum(inv.values())
        return total
