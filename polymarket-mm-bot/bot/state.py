"""Global bot state with thread-safe access."""
from __future__ import annotations

import time
import threading
from typing import Dict, List, Optional

from .types import (
    ActiveOrder,
    BotMetrics,
    Market,
    OrderBook,
    Outcome,
    TradingPhase,
    VolRegime,
)


class BotState:
    """Centralised, thread-safe state store for the bot."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._start_time: float = time.time()

        # Price data
        self._btc_price: float = 0.0
        self._eth_price: float = 0.0
        self._sol_price: float = 0.0
        self._window_open_prices: Dict[str, float] = {}  # asset -> price

        # Inventory: {asset: {Outcome: shares}}
        self._inventory: Dict[str, Dict[Outcome, float]] = {}

        # PnL
        self._daily_pnl: float = 0.0
        self._total_pnl: float = 0.0
        self._rebate_estimate: float = 0.0

        # Risk / trading state
        self._consecutive_losses: int = 0
        self._is_paused: bool = False
        self._current_phase: TradingPhase = TradingPhase.IDLE
        self._vol_regime: VolRegime = VolRegime.MEDIUM

        # Market data
        self._current_markets: Dict[str, Market] = {}  # asset -> Market
        self._active_orders: Dict[str, ActiveOrder] = {}  # order_id -> ActiveOrder
        self._orderbooks: Dict[str, OrderBook] = {}  # token_id -> OrderBook

        # Stats
        self._fills_today: int = 0
        self._wins_today: int = 0
        self._losses_today: int = 0
        self._quotes_today: int = 0  # total quote-side placements (for fill rate)

        # USDC balance
        self._usdc_balance: float = 0.0

    # ------------------------------------------------------------------ #
    # Price accessors
    # ------------------------------------------------------------------ #

    @property
    def btc_price(self) -> float:
        with self._lock:
            return self._btc_price

    @btc_price.setter
    def btc_price(self, v: float) -> None:
        with self._lock:
            self._btc_price = v

    def get_asset_price(self, asset: str) -> float:
        with self._lock:
            return {
                "btc": self._btc_price,
                "eth": self._eth_price,
                "sol": self._sol_price,
            }.get(asset.lower(), 0.0)

    def set_asset_price(self, asset: str, price: float) -> None:
        with self._lock:
            key = asset.lower()
            if key == "btc":
                self._btc_price = price
            elif key == "eth":
                self._eth_price = price
            elif key == "sol":
                self._sol_price = price

    def set_window_open_price(self, asset: str, price: float) -> None:
        with self._lock:
            self._window_open_prices[asset.lower()] = price

    def get_window_open_price(self, asset: str) -> float:
        with self._lock:
            return self._window_open_prices.get(asset.lower(), 0.0)

    def get_window_delta(self, asset: str) -> float:
        """Return (current - open) / open, or 0.0 if no open price."""
        with self._lock:
            open_p = self._window_open_prices.get(asset.lower(), 0.0)
            cur_p = {
                "btc": self._btc_price,
                "eth": self._eth_price,
                "sol": self._sol_price,
            }.get(asset.lower(), 0.0)
            if open_p == 0.0:
                return 0.0
            return (cur_p - open_p) / open_p

    # ------------------------------------------------------------------ #
    # Inventory
    # ------------------------------------------------------------------ #

    def add_inventory(self, asset: str, outcome: Outcome, shares: float) -> None:
        with self._lock:
            asset = asset.lower()
            if asset not in self._inventory:
                self._inventory[asset] = {Outcome.UP: 0.0, Outcome.DOWN: 0.0}
            self._inventory[asset][outcome] += shares

    def get_inventory(self, asset: str) -> Dict[Outcome, float]:
        with self._lock:
            asset = asset.lower()
            return dict(self._inventory.get(asset, {Outcome.UP: 0.0, Outcome.DOWN: 0.0}))

    def get_inventory_ratio(self, asset: str) -> float:
        """Return UP / (UP + DOWN), or 0.5 if empty."""
        with self._lock:
            asset = asset.lower()
            inv = self._inventory.get(asset, {})
            up = inv.get(Outcome.UP, 0.0)
            down = inv.get(Outcome.DOWN, 0.0)
            total = up + down
            if total == 0.0:
                return 0.5
            return up / total

    def reset_inventory(self, asset: str) -> None:
        with self._lock:
            self._inventory[asset.lower()] = {Outcome.UP: 0.0, Outcome.DOWN: 0.0}

    # ------------------------------------------------------------------ #
    # PnL
    # ------------------------------------------------------------------ #

    @property
    def daily_pnl(self) -> float:
        with self._lock:
            return self._daily_pnl

    def add_daily_pnl(self, amount: float) -> None:
        with self._lock:
            self._daily_pnl += amount
            self._total_pnl += amount

    @property
    def total_pnl(self) -> float:
        with self._lock:
            return self._total_pnl

    @property
    def rebate_estimate(self) -> float:
        with self._lock:
            return self._rebate_estimate

    def add_rebate_estimate(self, amount: float) -> None:
        with self._lock:
            self._rebate_estimate += amount

    # ------------------------------------------------------------------ #
    # Risk state
    # ------------------------------------------------------------------ #

    @property
    def consecutive_losses(self) -> int:
        with self._lock:
            return self._consecutive_losses

    @consecutive_losses.setter
    def consecutive_losses(self, v: int) -> None:
        with self._lock:
            self._consecutive_losses = v

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._is_paused

    def pause(self) -> None:
        with self._lock:
            self._is_paused = True

    def resume(self) -> None:
        with self._lock:
            self._is_paused = False

    @property
    def current_phase(self) -> TradingPhase:
        with self._lock:
            return self._current_phase

    @current_phase.setter
    def current_phase(self, v: TradingPhase) -> None:
        with self._lock:
            self._current_phase = v

    @property
    def vol_regime(self) -> VolRegime:
        with self._lock:
            return self._vol_regime

    @vol_regime.setter
    def vol_regime(self, v: VolRegime) -> None:
        with self._lock:
            self._vol_regime = v

    # ------------------------------------------------------------------ #
    # Markets & Orders
    # ------------------------------------------------------------------ #

    def set_current_market(self, asset: str, market: Optional[Market]) -> None:
        with self._lock:
            if market is None:
                self._current_markets.pop(asset.lower(), None)
            else:
                self._current_markets[asset.lower()] = market

    def get_current_market(self, asset: str) -> Optional[Market]:
        with self._lock:
            return self._current_markets.get(asset.lower())

    def add_active_order(self, order: ActiveOrder) -> None:
        with self._lock:
            self._active_orders[order.order_id] = order

    def remove_active_order(self, order_id: str) -> Optional[ActiveOrder]:
        with self._lock:
            return self._active_orders.pop(order_id, None)

    def get_active_orders(self) -> List[ActiveOrder]:
        with self._lock:
            return list(self._active_orders.values())

    def clear_active_orders(self) -> None:
        with self._lock:
            self._active_orders.clear()

    def update_orderbook(self, token_id: str, book: OrderBook) -> None:
        with self._lock:
            self._orderbooks[token_id] = book

    def get_orderbook(self, token_id: str) -> Optional[OrderBook]:
        with self._lock:
            return self._orderbooks.get(token_id)

    # ------------------------------------------------------------------ #
    # Stats
    # ------------------------------------------------------------------ #

    @property
    def fills_today(self) -> int:
        with self._lock:
            return self._fills_today

    def increment_fills(self) -> None:
        with self._lock:
            self._fills_today += 1

    def increment_quotes(self, count: int = 2) -> None:
        """Track quote placements (2 per cycle = UP + DOWN)."""
        with self._lock:
            self._quotes_today += count

    @property
    def fill_rate(self) -> float:
        """fills / quotes placed today."""
        with self._lock:
            if self._quotes_today == 0:
                return 0.0
            return self._fills_today / self._quotes_today

    def record_win(self) -> None:
        with self._lock:
            self._wins_today += 1
            self._consecutive_losses = 0

    def record_loss(self) -> None:
        with self._lock:
            self._losses_today += 1
            self._consecutive_losses += 1

    @property
    def usdc_balance(self) -> float:
        with self._lock:
            return self._usdc_balance

    @usdc_balance.setter
    def usdc_balance(self, v: float) -> None:
        with self._lock:
            self._usdc_balance = v

    # ------------------------------------------------------------------ #
    # Snapshot & reset
    # ------------------------------------------------------------------ #

    def get_metrics(self) -> BotMetrics:
        with self._lock:
            wins = self._wins_today
            losses = self._losses_today
            total_settled = wins + losses
            win_rate = (wins / total_settled) if total_settled > 0 else 0.0

            # Aggregate inventory for BTC (primary asset)
            inv = self._inventory.get("btc", {Outcome.UP: 0.0, Outcome.DOWN: 0.0})
            inv_up = inv.get(Outcome.UP, 0.0)
            inv_down = inv.get(Outcome.DOWN, 0.0)
            total_inv = inv_up + inv_down
            ratio = (inv_up / total_inv) if total_inv > 0 else 0.5

            open_p = self._window_open_prices.get("btc", 0.0)
            delta_pct = 0.0
            if open_p > 0:
                delta_pct = (self._btc_price - open_p) / open_p * 100

            return BotMetrics(
                daily_pnl=self._daily_pnl,
                total_pnl=self._total_pnl,
                inv_up=inv_up,
                inv_down=inv_down,
                ratio=ratio,
                btc_price=self._btc_price,
                delta_pct=delta_pct,
                active_orders=len(self._active_orders),
                fills_today=self._fills_today,
                win_rate=win_rate,
                current_phase=self._current_phase.value,
                vol_regime=self._vol_regime.value,
                rebate_est=self._rebate_estimate,
                uptime_secs=time.time() - self._start_time,
                is_paused=self._is_paused,
                consecutive_losses=self._consecutive_losses,
                usdc_balance=self._usdc_balance,
            )

    def reset_daily(self) -> None:
        with self._lock:
            self._daily_pnl = 0.0
            self._fills_today = 0
            self._wins_today = 0
            self._losses_today = 0
            self._quotes_today = 0
            self._rebate_estimate = 0.0
            self._consecutive_losses = 0
