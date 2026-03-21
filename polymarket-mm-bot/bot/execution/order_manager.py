"""Order lifecycle management: place, cancel, replace."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Dict, List, Optional, Tuple

from .clob_client import ClobClientWrapper
from ..state import BotState
from ..types import ActiveOrder, Market, Outcome, Side

logger = logging.getLogger(__name__)

_RATE_LIMIT_OPS = 10  # max ops per second
_RATE_INTERVAL = 1.0 / _RATE_LIMIT_OPS


class OrderManager:
    """Manages the full lifecycle of orders: place, track, cancel."""

    def __init__(self, client: ClobClientWrapper, state: BotState) -> None:
        self._client = client
        self._state = state
        self._last_op_time: float = 0.0
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    async def place_quote_pair(
        self,
        market: Market,
        up_bid: float,
        down_bid: float,
        up_size: float,
        down_size: float,
        fee_rate_bps: int,
        post_only: bool = True,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Place UP bid and DOWN bid simultaneously. Returns (up_id, down_id)."""
        async with self._lock:
            up_id = await self._place_one(
                market.token_id_up, Outcome.UP, Side.BUY,
                up_bid, up_size, fee_rate_bps, post_only,
            )
            down_id = await self._place_one(
                market.token_id_down, Outcome.DOWN, Side.BUY,
                down_bid, down_size, fee_rate_bps, post_only,
            )
        return up_id, down_id

    async def cancel_and_replace(
        self,
        old_ids: List[str],
        market: Market,
        up_bid: float,
        down_bid: float,
        up_size: float,
        down_size: float,
        fee_rate_bps: int,
        post_only: bool = True,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Atomically cancel existing orders and place new ones."""
        async with self._lock:
            # Cancel old orders
            for order_id in old_ids:
                await self._cancel_one(order_id)

            # Place new
            up_id = await self._place_one(
                market.token_id_up, Outcome.UP, Side.BUY,
                up_bid, up_size, fee_rate_bps, post_only,
            )
            down_id = await self._place_one(
                market.token_id_down, Outcome.DOWN, Side.BUY,
                down_bid, down_size, fee_rate_bps, post_only,
            )
        return up_id, down_id

    async def cancel_all_for_market(self, market: Market) -> int:
        """Cancel all active orders for a specific market."""
        orders = self._state.get_active_orders()
        token_ids = {market.token_id_up, market.token_id_down}
        to_cancel = [o.order_id for o in orders if o.token_id in token_ids]

        count = 0
        async with self._lock:
            for order_id in to_cancel:
                if await self._cancel_one(order_id):
                    count += 1
        return count

    async def emergency_cancel(self) -> int:
        """Cancel ALL open orders immediately."""
        logger.warning("EMERGENCY CANCEL triggered")
        async with self._lock:
            count = await self._client.cancel_all()
            self._state.clear_active_orders()
        return count

    def on_fill(self, order_id: str, filled_size: float, filled_price: float) -> None:
        """Called by Polymarket feed when an order is filled."""
        order = self._state.remove_active_order(order_id)
        if order is None:
            return

        self._state.increment_fills()
        self._state.add_inventory(
            self._asset_from_token(order.token_id),
            order.outcome,
            filled_size,
        )
        logger.info(
            "Fill: %s %s %.2f @ %.4f",
            order.outcome.value, order.side.value, filled_size, filled_price,
        )

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    async def _rate_limit(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_op_time
        if elapsed < _RATE_INTERVAL:
            await asyncio.sleep(_RATE_INTERVAL - elapsed)
        self._last_op_time = time.monotonic()

    async def _place_one(
        self,
        token_id: str,
        outcome: Outcome,
        side: Side,
        price: float,
        size: float,
        fee_rate_bps: int,
        post_only: bool,
    ) -> Optional[str]:
        await self._rate_limit()
        order_id = await self._client.place_limit_order(
            token_id=token_id,
            side=side.value,
            price=price,
            size=size,
            fee_rate_bps=fee_rate_bps,
            post_only=post_only,
        )
        if order_id:
            active = ActiveOrder(
                order_id=order_id,
                token_id=token_id,
                outcome=outcome,
                side=side,
                price=price,
                size=size,
                created_at=time.time(),
            )
            self._state.add_active_order(active)
        return order_id

    async def _cancel_one(self, order_id: str) -> bool:
        await self._rate_limit()
        success = await self._client.cancel_order(order_id)
        if success:
            self._state.remove_active_order(order_id)
        return success

    def _asset_from_token(self, token_id: str) -> str:
        """Reverse-lookup asset from token_id via active markets."""
        for asset in ["btc", "eth", "sol"]:
            market = self._state.get_current_market(asset)
            if market and token_id in (market.token_id_up, market.token_id_down):
                return asset
        return "btc"
