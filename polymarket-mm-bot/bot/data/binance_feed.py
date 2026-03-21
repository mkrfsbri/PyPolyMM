"""Binance WebSocket feed: real-time price + 1m klines for ATR."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from typing import Callable, Deque, List, Optional

import websockets

from ..state import BotState

logger = logging.getLogger(__name__)

_BINANCE_WS = "wss://stream.binance.com:9443/ws"
_MAX_CANDLES = 30  # keep 30 candles for rolling ATR


class BinanceFeed:
    """Async Binance WebSocket feed for price ticks and 1-minute klines."""

    def __init__(
        self,
        state: BotState,
        assets: Optional[List[str]] = None,
        on_price_update: Optional[Callable[[str, float, float], None]] = None,
    ) -> None:
        self._state = state
        self._assets = assets or ["btc"]
        self._on_price_update = on_price_update
        self._candles: dict[str, Deque[dict]] = {
            a: deque(maxlen=_MAX_CANDLES) for a in self._assets
        }
        self._running = False
        self._tasks: List[asyncio.Task] = []

    def get_candles(self, asset: str) -> List[dict]:
        return list(self._candles.get(asset.lower(), deque()))

    async def start(self) -> None:
        self._running = True
        for asset in self._assets:
            t = asyncio.create_task(self._stream_asset(asset))
            self._tasks.append(t)

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def __aenter__(self) -> "BinanceFeed":
        await self.start()
        return self

    async def __aexit__(self, *_) -> None:
        await self.stop()

    # ------------------------------------------------------------------ #

    def _symbol(self, asset: str) -> str:
        return f"{asset.lower()}usdt"

    def _stream_name(self, asset: str) -> str:
        sym = self._symbol(asset)
        return f"{sym}@ticker/{sym}@kline_1m"

    async def _stream_asset(self, asset: str) -> None:
        backoff = 1.0
        while self._running:
            url = f"{_BINANCE_WS}/{self._stream_name(asset)}"
            try:
                async with websockets.connect(url, ping_interval=20) as ws:
                    logger.info("Binance WS connected: %s", asset.upper())
                    backoff = 1.0
                    async for raw in ws:
                        if not self._running:
                            break
                        try:
                            msg = json.loads(raw)
                            self._handle_message(asset, msg)
                        except Exception as exc:
                            logger.debug("Binance parse error: %s", exc)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                if self._running:
                    logger.warning(
                        "Binance WS disconnected (%s), reconnecting in %.0fs: %s",
                        asset.upper(), backoff, exc,
                    )
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 30.0)

    def _handle_message(self, asset: str, msg: dict) -> None:
        event = msg.get("e")
        if event == "24hrTicker":
            price = float(msg["c"])
            ts = msg["E"] / 1000.0
            self._state.set_asset_price(asset, price)
            if self._on_price_update:
                self._on_price_update(asset, price, ts)
        elif event == "kline":
            k = msg["k"]
            if k.get("x"):  # closed candle
                candle = {
                    "open": float(k["o"]),
                    "high": float(k["h"]),
                    "low": float(k["l"]),
                    "close": float(k["c"]),
                    "volume": float(k["v"]),
                    "ts": k["t"] / 1000.0,
                }
                self._candles[asset.lower()].append(candle)
