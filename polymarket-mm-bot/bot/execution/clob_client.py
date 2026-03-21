"""py-clob-client wrapper with retry logic."""
from __future__ import annotations

import asyncio
import logging
from typing import Dict, List, Optional

from ..config import PolymarketConfig

logger = logging.getLogger(__name__)

_RETRY_ATTEMPTS = 3
_RETRY_DELAY = 0.5


def _retry_sync(func):
    """Decorator: retry sync function up to _RETRY_ATTEMPTS times."""
    import functools

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        last_exc = None
        for attempt in range(_RETRY_ATTEMPTS):
            try:
                return func(*args, **kwargs)
            except Exception as exc:
                last_exc = exc
                if attempt < _RETRY_ATTEMPTS - 1:
                    import time
                    time.sleep(_RETRY_DELAY)
                    logger.debug("Retry %d/%d: %s", attempt + 1, _RETRY_ATTEMPTS, exc)
        raise last_exc

    return wrapper


class ClobClientWrapper:
    """
    Thin async-friendly wrapper around py_clob_client.ClobClient.
    Heavy operations are offloaded to a thread pool to avoid blocking the event loop.
    """

    def __init__(self, config: PolymarketConfig) -> None:
        self._config = config
        self._client = None
        self._loop = None

    async def init(self) -> None:
        """Initialise the CLOB client (blocking I/O in thread pool)."""
        self._loop = asyncio.get_event_loop()
        await self._loop.run_in_executor(None, self._init_sync)

    def _init_sync(self) -> None:
        try:
            from py_clob_client.client import ClobClient
        except ImportError:
            raise ImportError(
                "py-clob-client is not installed. Run: pip install py-clob-client"
            )

        self._client = ClobClient(
            self._config.clob_url,
            key=self._config.private_key,
            chain_id=self._config.chain_id,
            signature_type=self._config.signature_type,
            funder=self._config.funder_address,
        )
        self._client.set_api_creds(self._client.create_or_derive_api_creds())
        logger.info("CLOB client initialised (chain_id=%d)", self._config.chain_id)

    # ------------------------------------------------------------------ #
    # Orders
    # ------------------------------------------------------------------ #

    async def place_limit_order(
        self,
        token_id: str,
        side: str,
        price: float,
        size: float,
        fee_rate_bps: int,
        post_only: bool = True,
    ) -> Optional[str]:
        """Place a limit order and return the order_id, or None on failure."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._place_limit_order_sync,
            token_id, side, price, size, fee_rate_bps, post_only,
        )

    @_retry_sync
    def _place_limit_order_sync(
        self,
        token_id: str,
        side: str,
        price: float,
        size: float,
        fee_rate_bps: int,
        post_only: bool,
    ) -> Optional[str]:
        from py_clob_client.clob_types import OrderArgs, OrderType
        from py_clob_client.order_builder.constants import BUY, SELL

        clob_side = BUY if side.upper() == "BUY" else SELL
        args = OrderArgs(
            price=price,
            size=size,
            side=clob_side,
            token_id=token_id,
            fee_rate_bps=fee_rate_bps,
        )
        signed = self._client.create_order(args)
        # GTX = post-only (maker-only). Falls back to GTC if GTX unsupported.
        if post_only:
            order_type = getattr(OrderType, "GTX", OrderType.GTC)
        else:
            order_type = OrderType.GTC
        resp = self._client.post_order(signed, order_type)

        if resp and resp.get("success"):
            order_id = resp.get("orderID", resp.get("order_id"))
            logger.info(
                "Order placed: %s %s %.4f @ %.4f (id=%s)",
                side, token_id[:8], size, price, order_id,
            )
            return order_id
        logger.warning("Order rejected: %s", resp)
        return None

    async def cancel_order(self, order_id: str) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._cancel_order_sync, order_id)

    @_retry_sync
    def _cancel_order_sync(self, order_id: str) -> bool:
        resp = self._client.cancel(order_id=order_id)
        success = bool(resp and resp.get("success", resp.get("canceled")))
        logger.debug("Cancel %s: %s", order_id[:12], "ok" if success else "fail")
        return success

    async def cancel_all(self) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._cancel_all_sync)

    @_retry_sync
    def _cancel_all_sync(self) -> int:
        resp = self._client.cancel_all()
        count = len(resp.get("canceled", [])) if resp else 0
        logger.info("Cancelled %d orders", count)
        return count

    async def get_open_orders(self) -> List[dict]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_open_orders_sync)

    @_retry_sync
    def _get_open_orders_sync(self) -> List[dict]:
        resp = self._client.get_orders()
        if isinstance(resp, list):
            return resp
        return resp.get("data", []) if resp else []

    async def get_order_book(self, token_id: str) -> Optional[dict]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_book_sync, token_id)

    @_retry_sync
    def _get_book_sync(self, token_id: str) -> Optional[dict]:
        book = self._client.get_order_book(token_id)
        return book

    async def get_balances(self) -> Dict[str, float]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_balances_sync)

    @_retry_sync
    def _get_balances_sync(self) -> Dict[str, float]:
        try:
            resp = self._client.get_balance_allowance()
            usdc = float(resp.get("balance", 0)) / 1e6  # USDC has 6 decimals
            return {"USDC": usdc}
        except Exception:
            return {"USDC": 0.0}
