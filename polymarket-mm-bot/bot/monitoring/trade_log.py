"""SQLite persistence for trades, settlements, and daily summaries."""
from __future__ import annotations

import logging
from typing import List, Optional

import aiosqlite

logger = logging.getLogger(__name__)

_CREATE_ORDERS = """
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp REAL NOT NULL,
    market_slug TEXT NOT NULL,
    asset TEXT NOT NULL,
    token_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    side TEXT NOT NULL,
    price REAL NOT NULL,
    size REAL NOT NULL,
    fee REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    order_id TEXT NOT NULL
)
"""

_CREATE_SETTLEMENTS = """
CREATE TABLE IF NOT EXISTS settlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp REAL NOT NULL,
    market_slug TEXT NOT NULL,
    asset TEXT NOT NULL,
    winning_outcome TEXT NOT NULL,
    inv_up REAL NOT NULL,
    inv_down REAL NOT NULL,
    pnl REAL NOT NULL,
    rebate_est REAL NOT NULL,
    cumulative_pnl REAL NOT NULL
)
"""

_CREATE_DAILY = """
CREATE TABLE IF NOT EXISTS daily_summary (
    date TEXT PRIMARY KEY,
    trades INTEGER NOT NULL DEFAULT 0,
    wins INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0,
    pnl REAL NOT NULL DEFAULT 0,
    rebate REAL NOT NULL DEFAULT 0,
    total_pnl REAL NOT NULL DEFAULT 0
)
"""

_CREATE_PNL_SERIES = """
CREATE TABLE IF NOT EXISTS pnl_series (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp REAL NOT NULL,
    pnl REAL NOT NULL,
    cumulative_pnl REAL NOT NULL
)
"""


class TradeLog:
    def __init__(self, db_path: str = "trades.db") -> None:
        self._db_path = db_path
        self._db: Optional[aiosqlite.Connection] = None

    async def init(self) -> None:
        self._db = await aiosqlite.connect(self._db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute(_CREATE_ORDERS)
        await self._db.execute(_CREATE_SETTLEMENTS)
        await self._db.execute(_CREATE_DAILY)
        await self._db.execute(_CREATE_PNL_SERIES)
        await self._db.commit()
        logger.info("TradeLog initialised at %s", self._db_path)

    async def close(self) -> None:
        if self._db:
            await self._db.close()

    async def log_order(
        self,
        timestamp: float,
        market_slug: str,
        asset: str,
        token_id: str,
        outcome: str,
        side: str,
        price: float,
        size: float,
        fee: float,
        status: str,
        order_id: str,
    ) -> None:
        await self._db.execute(
            """INSERT INTO orders
               (timestamp, market_slug, asset, token_id, outcome, side, price, size, fee, status, order_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (timestamp, market_slug, asset, token_id, outcome, side, price, size, fee, status, order_id),
        )
        await self._db.commit()

    async def log_settlement(
        self,
        timestamp: float,
        market_slug: str,
        asset: str,
        winning_outcome: str,
        inv_up: float,
        inv_down: float,
        pnl: float,
        rebate_est: float,
        cumulative_pnl: float,
    ) -> None:
        await self._db.execute(
            """INSERT INTO settlements
               (timestamp, market_slug, asset, winning_outcome, inv_up, inv_down, pnl, rebate_est, cumulative_pnl)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (timestamp, market_slug, asset, winning_outcome, inv_up, inv_down, pnl, rebate_est, cumulative_pnl),
        )
        await self._db.execute(
            "INSERT INTO pnl_series (timestamp, pnl, cumulative_pnl) VALUES (?, ?, ?)",
            (timestamp, pnl, cumulative_pnl),
        )
        await self._db.commit()

    async def get_trade_history(self, days: int = 7) -> List[dict]:
        cutoff = __import__("time").time() - days * 86400
        async with self._db.execute(
            "SELECT * FROM orders WHERE timestamp > ? ORDER BY timestamp DESC",
            (cutoff,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def get_settlements(self, limit: int = 50) -> List[dict]:
        async with self._db.execute(
            "SELECT * FROM settlements ORDER BY timestamp DESC LIMIT ?", (limit,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def get_pnl_series(self, days: int = 30) -> List[dict]:
        cutoff = __import__("time").time() - days * 86400
        async with self._db.execute(
            "SELECT timestamp, cumulative_pnl FROM pnl_series WHERE timestamp > ? ORDER BY timestamp",
            (cutoff,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def get_daily_summaries(self, days: int = 30) -> List[dict]:
        async with self._db.execute(
            "SELECT * FROM daily_summary ORDER BY date DESC LIMIT ?", (days,)
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]
