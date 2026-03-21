"""Shared types, enums, and dataclasses."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class MarketType(Enum):
    FIVE_MIN = "5m"
    FIFTEEN_MIN = "15m"


class Side(Enum):
    BUY = "BUY"
    SELL = "SELL"


class Outcome(Enum):
    UP = "UP"
    DOWN = "DOWN"


class TradingPhase(Enum):
    IDLE = "IDLE"
    PHASE_A = "PHASE_A"   # Pure MM (T-300s to T-60s)
    PHASE_B = "PHASE_B"   # Transitional (T-60s to T-15s)
    PHASE_C = "PHASE_C"   # Directional heavy skew (T-15s to T-5s)
    PHASE_D = "PHASE_D"   # Exit / cancel all (T-5s to T-0s)


class VolRegime(Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


# ---------------------------------------------------------------------------
# Core dataclasses
# ---------------------------------------------------------------------------


@dataclass
class PriceLevel:
    price: float
    size: float


@dataclass
class OrderBook:
    token_id: str
    bids: List[PriceLevel] = field(default_factory=list)
    asks: List[PriceLevel] = field(default_factory=list)
    timestamp: float = 0.0

    def best_bid(self) -> Optional[float]:
        return self.bids[0].price if self.bids else None

    def best_ask(self) -> Optional[float]:
        return self.asks[0].price if self.asks else None

    def mid_price(self) -> Optional[float]:
        bb = self.best_bid()
        ba = self.best_ask()
        if bb is not None and ba is not None:
            return (bb + ba) / 2.0
        return None

    def spread(self) -> Optional[float]:
        bb = self.best_bid()
        ba = self.best_ask()
        if bb is not None and ba is not None:
            return ba - bb
        return None


@dataclass
class Market:
    condition_id: str
    slug: str
    token_id_up: str
    token_id_down: str
    start_ts: float
    end_ts: float
    market_type: MarketType
    asset: str
    fee_rate_bps: int = 0
    neg_risk: bool = False

    def time_remaining(self, now: float) -> float:
        return max(0.0, self.end_ts - now)


@dataclass
class ActiveOrder:
    order_id: str
    token_id: str
    outcome: Outcome
    side: Side
    price: float
    size: float
    filled: float = 0.0
    created_at: float = 0.0


@dataclass
class TradeRecord:
    timestamp: float
    order_id: str
    market_slug: str
    outcome: Outcome
    side: Side
    price: float
    size: float
    fee: float
    status: str  # "filled", "partial", "cancelled"


@dataclass
class SettlementRecord:
    timestamp: float
    market_slug: str
    winning_outcome: Outcome
    inv_up: float
    inv_down: float
    pnl: float
    rebate_est: float


@dataclass
class QuotePair:
    up_bid: float
    up_ask: float
    down_bid: float
    down_ask: float
    up_size: float
    down_size: float


@dataclass
class BotMetrics:
    daily_pnl: float = 0.0
    total_pnl: float = 0.0
    inv_up: float = 0.0
    inv_down: float = 0.0
    ratio: float = 0.5
    btc_price: float = 0.0
    delta_pct: float = 0.0
    active_orders: int = 0
    fills_today: int = 0
    win_rate: float = 0.0
    current_phase: str = "IDLE"
    vol_regime: str = "MEDIUM"
    rebate_est: float = 0.0
    uptime_secs: float = 0.0
    is_paused: bool = False
    consecutive_losses: int = 0
    usdc_balance: float = 0.0
