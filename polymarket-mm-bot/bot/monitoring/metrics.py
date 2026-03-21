"""Real-time metrics aggregation."""
from __future__ import annotations

import time
from typing import Optional

from ..state import BotState
from ..types import BotMetrics


class MetricsAggregator:
    """Snapshot metrics from state for API/WS consumption."""

    def __init__(self, state: BotState) -> None:
        self._state = state
        self._last_snapshot: Optional[BotMetrics] = None
        self._last_snapshot_time: float = 0.0

    def snapshot(self, max_age: float = 0.5) -> BotMetrics:
        """Return cached snapshot if fresh enough, otherwise recompute."""
        now = time.time()
        if (self._last_snapshot is None or
                now - self._last_snapshot_time > max_age):
            self._last_snapshot = self._state.get_metrics()
            self._last_snapshot_time = now
        return self._last_snapshot
