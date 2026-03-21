"""Polymarket WebSocket feed: orderbook + fill events."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Callable, Dict, List, Optional, Set

import websockets

from ..state import BotState
from ..types import OrderBook, PriceLevel

logger = logging.getLogger(__name__)

_POLY_WS = "wss://ws-subscriptions-clob.polymarket.com/ws/market"


class PolymarketFeed:
    """Subscribe to Polymarket CLOB orderbook and fill events via WebSocket."""

    def __init__(
        self,
        state: BotState,
        on_book_update: Optional[Callable[[str, OrderBook], None]] = None,
        on_fill: Optional[Callable[[str, float, float], None]] = None,
    ) -> None:
        self._state = state
        self._on_book_update = on_book_update
        self._on_fill = on_fill
        self._subscribed_tokens: Set[str] = set()
        self._running = False
        self._ws = None
        self._task: Optional[asyncio.Task] = None
        self._sub_queue: asyncio.Queue = asyncio.Queue()

    async def start(self) -> None:
        self._running = True
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def __aenter__(self) -> "PolymarketFeed":
        await self.start()
        return self

    async def __aexit__(self, *_) -> None:
        await self.stop()

    async def subscribe(self, token_ids: List[str]) -> None:
        """Subscribe to orderbook updates for given token IDs."""
        new_tokens = [t for t in token_ids if t not in self._subscribed_tokens]
        if new_tokens:
            for t in new_tokens:
                self._subscribed_tokens.add(t)
            await self._sub_queue.put({"action": "subscribe", "tokens": new_tokens})

    # ------------------------------------------------------------------ #

    async def _run(self) -> None:
        backoff = 1.0
        while self._running:
            try:
                async with websockets.connect(_POLY_WS, ping_interval=20) as ws:
                    self._ws = ws
                    logger.info("Polymarket WS connected")
                    backoff = 1.0

                    # Re-subscribe existing tokens
                    if self._subscribed_tokens:
                        await self._send_subscribe(ws, list(self._subscribed_tokens))

                    # Run receive loop + pending subscription drain concurrently
                    await asyncio.gather(
                        self._recv_loop(ws),
                        self._sub_drain_loop(ws),
                    )
            except asyncio.CancelledError:
                break
            except Exception as exc:
                if self._running:
                    logger.warning(
                        "Polymarket WS disconnected, retry in %.0fs: %s", backoff, exc
                    )
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 30.0)

    async def _recv_loop(self, ws) -> None:
        async for raw in ws:
            if not self._running:
                break
            try:
                msgs = json.loads(raw)
                if not isinstance(msgs, list):
                    msgs = [msgs]
                for msg in msgs:
                    self._handle_message(msg)
            except Exception as exc:
                logger.debug("Polymarket parse error: %s", exc)

    async def _sub_drain_loop(self, ws) -> None:
        while self._running:
            try:
                item = await asyncio.wait_for(self._sub_queue.get(), timeout=1.0)
                await self._send_subscribe(ws, item["tokens"])
            except asyncio.TimeoutError:
                continue

    async def _send_subscribe(self, ws, token_ids: List[str]) -> None:
        payload = {
            "auth": {},
            "type": "Market",
            "assets_ids": token_ids,
        }
        await ws.send(json.dumps(payload))
        logger.debug("Subscribed to %d token(s)", len(token_ids))

    def _handle_message(self, msg: dict) -> None:
        event_type = msg.get("event_type", msg.get("type"))

        if event_type == "book":
            self._handle_book(msg)
        elif event_type == "price_change":
            self._handle_price_change(msg)
        elif event_type == "trade":
            self._handle_trade(msg)
        elif event_type == "order_filled":
            self._handle_fill(msg)

    def _handle_book(self, msg: dict) -> None:
        token_id = msg.get("asset_id", "")
        if not token_id:
            return

        bids = [
            PriceLevel(float(b["price"]), float(b["size"]))
            for b in msg.get("bids", [])
        ]
        asks = [
            PriceLevel(float(a["price"]), float(a["size"]))
            for a in msg.get("asks", [])
        ]
        # Sort: bids descending, asks ascending
        bids.sort(key=lambda x: x.price, reverse=True)
        asks.sort(key=lambda x: x.price)

        book = OrderBook(token_id=token_id, bids=bids, asks=asks, timestamp=time.time())
        self._state.update_orderbook(token_id, book)

        if self._on_book_update:
            self._on_book_update(token_id, book)

    def _handle_price_change(self, msg: dict) -> None:
        """Handle incremental price change updates."""
        token_id = msg.get("asset_id", "")
        if not token_id:
            return
        book = self._state.get_orderbook(token_id)
        if book is None:
            return

        changes = msg.get("changes", [])
        bids_map: Dict[float, float] = {b.price: b.size for b in book.bids}
        asks_map: Dict[float, float] = {a.price: a.size for a in book.asks}

        for change in changes:
            price = float(change["price"])
            size = float(change["size"])
            side = change.get("side", "")
            if side == "BUY":
                if size == 0:
                    bids_map.pop(price, None)
                else:
                    bids_map[price] = size
            elif side == "SELL":
                if size == 0:
                    asks_map.pop(price, None)
                else:
                    asks_map[price] = size

        new_bids = sorted(
            [PriceLevel(p, s) for p, s in bids_map.items()],
            key=lambda x: x.price, reverse=True,
        )
        new_asks = sorted(
            [PriceLevel(p, s) for p, s in asks_map.items()],
            key=lambda x: x.price,
        )
        new_book = OrderBook(
            token_id=token_id, bids=new_bids, asks=new_asks, timestamp=time.time()
        )
        self._state.update_orderbook(token_id, new_book)
        if self._on_book_update:
            self._on_book_update(token_id, new_book)

    def _handle_trade(self, msg: dict) -> None:
        pass  # future: track market trades volume

    def _handle_fill(self, msg: dict) -> None:
        order_id = msg.get("id", "")
        filled_size = float(msg.get("size_matched", 0))
        filled_price = float(msg.get("price", 0))
        if order_id and self._on_fill:
            self._on_fill(order_id, filled_size, filled_price)
