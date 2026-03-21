"""aiohttp REST + WebSocket server for the dashboard."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import asdict
from typing import Optional, Set

import orjson
from aiohttp import web

from ..config import DashboardConfig
from ..monitoring.metrics import MetricsAggregator
from ..monitoring.trade_log import TradeLog
from ..risk.circuit_breaker import CircuitBreaker
from ..state import BotState

logger = logging.getLogger(__name__)

_WS_PUSH_INTERVAL = 1.0  # seconds between metric pushes


def _json_response(data, status: int = 200) -> web.Response:
    return web.Response(
        body=orjson.dumps(data),
        status=status,
        content_type="application/json",
        headers={"Access-Control-Allow-Origin": "*"},
    )


class DashboardServer:
    def __init__(
        self,
        config: DashboardConfig,
        state: BotState,
        trade_log: TradeLog,
        metrics: MetricsAggregator,
        circuit_breaker: Optional[CircuitBreaker] = None,
        order_manager=None,
    ) -> None:
        self._config = config
        self._state = state
        self._trade_log = trade_log
        self._metrics = metrics
        self._cb = circuit_breaker
        self._order_manager = order_manager
        self._ws_clients: Set[web.WebSocketResponse] = set()
        self._app = web.Application()
        self._runner: Optional[web.AppRunner] = None

    def _setup_routes(self) -> None:
        r = self._app.router
        r.add_get("/api/metrics", self._get_metrics)
        r.add_get("/api/trades", self._get_trades)
        r.add_get("/api/settlements", self._get_settlements)
        r.add_get("/api/pnl", self._get_pnl)
        r.add_get("/api/daily", self._get_daily)
        r.add_get("/api/orders", self._get_orders)
        r.add_get("/api/config", self._get_config)
        r.add_post("/api/pause", self._post_pause)
        r.add_post("/api/resume", self._post_resume)
        r.add_post("/api/cancel-all", self._post_cancel_all)
        r.add_get("/ws", self._websocket_handler)
        r.add_get("/prometheus", self._get_prometheus)
        r.add_get("/", self._serve_index)
        r.add_route("OPTIONS", "/{tail:.*}", self._options_handler)

    async def start(self) -> None:
        self._setup_routes()
        self._runner = web.AppRunner(self._app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "0.0.0.0", self._config.port)
        await site.start()
        logger.info("Dashboard API running on http://0.0.0.0:%d", self._config.port)

        # Start WS push task
        asyncio.create_task(self._ws_push_loop())

    async def stop(self) -> None:
        if self._runner:
            await self._runner.cleanup()

    # ------------------------------------------------------------------ #
    # REST endpoints
    # ------------------------------------------------------------------ #

    async def _options_handler(self, request: web.Request) -> web.Response:
        return web.Response(
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
            }
        )

    async def _serve_index(self, request: web.Request) -> web.Response:
        return web.Response(
            text="<html><body><h1>Polymarket MM Bot</h1>"
                 "<p>Dashboard: connect from React app on port 3000</p>"
                 "<p><a href='/api/metrics'>API Metrics</a></p></body></html>",
            content_type="text/html",
        )

    async def _get_metrics(self, request: web.Request) -> web.Response:
        m = self._metrics.snapshot()
        return _json_response(asdict(m))

    async def _get_trades(self, request: web.Request) -> web.Response:
        limit = int(request.rel_url.query.get("limit", 50))
        days = int(request.rel_url.query.get("days", 7))
        data = await self._trade_log.get_trade_history(days)
        return _json_response(data[:limit])

    async def _get_settlements(self, request: web.Request) -> web.Response:
        limit = int(request.rel_url.query.get("limit", 50))
        data = await self._trade_log.get_settlements(limit)
        return _json_response(data)

    async def _get_pnl(self, request: web.Request) -> web.Response:
        days = int(request.rel_url.query.get("days", 30))
        data = await self._trade_log.get_pnl_series(days)
        return _json_response(data)

    async def _get_daily(self, request: web.Request) -> web.Response:
        days = int(request.rel_url.query.get("days", 30))
        data = await self._trade_log.get_daily_summaries(days)
        return _json_response(data)

    async def _get_orders(self, request: web.Request) -> web.Response:
        orders = self._state.get_active_orders()
        data = [
            {
                "order_id": o.order_id,
                "token_id": o.token_id,
                "outcome": o.outcome.value,
                "side": o.side.value,
                "price": o.price,
                "size": o.size,
                "filled": o.filled,
                "created_at": o.created_at,
                "age_secs": time.time() - o.created_at,
            }
            for o in orders
        ]
        return _json_response(data)

    async def _get_prometheus(self, request: web.Request) -> web.Response:
        """Prometheus text exposition format for Grafana scraping."""
        m = self._metrics.snapshot()
        lines = [
            "# HELP polymarket_daily_pnl Daily profit/loss in USDC",
            "# TYPE polymarket_daily_pnl gauge",
            f"polymarket_daily_pnl {m.daily_pnl}",
            "# HELP polymarket_total_pnl Cumulative profit/loss in USDC",
            "# TYPE polymarket_total_pnl gauge",
            f"polymarket_total_pnl {m.total_pnl}",
            "# HELP polymarket_btc_price Current BTC price",
            "# TYPE polymarket_btc_price gauge",
            f"polymarket_btc_price {m.btc_price}",
            "# HELP polymarket_inv_up UP token inventory",
            "# TYPE polymarket_inv_up gauge",
            f"polymarket_inv_up {m.inv_up}",
            "# HELP polymarket_inv_down DOWN token inventory",
            "# TYPE polymarket_inv_down gauge",
            f"polymarket_inv_down {m.inv_down}",
            "# HELP polymarket_active_orders Current open orders",
            "# TYPE polymarket_active_orders gauge",
            f"polymarket_active_orders {m.active_orders}",
            "# HELP polymarket_fills_today Fills today",
            "# TYPE polymarket_fills_today counter",
            f"polymarket_fills_today {m.fills_today}",
            "# HELP polymarket_win_rate Win rate (settled markets)",
            "# TYPE polymarket_win_rate gauge",
            f"polymarket_win_rate {m.win_rate}",
            "# HELP polymarket_rebate_est Estimated rebate income today (USDC)",
            "# TYPE polymarket_rebate_est gauge",
            f"polymarket_rebate_est {m.rebate_est}",
            "# HELP polymarket_uptime_secs Bot uptime in seconds",
            "# TYPE polymarket_uptime_secs counter",
            f"polymarket_uptime_secs {m.uptime_secs}",
            "# HELP polymarket_is_paused 1 if bot is paused",
            "# TYPE polymarket_is_paused gauge",
            f"polymarket_is_paused {1 if m.is_paused else 0}",
            "# HELP polymarket_consecutive_losses Consecutive losing settlements",
            "# TYPE polymarket_consecutive_losses gauge",
            f"polymarket_consecutive_losses {m.consecutive_losses}",
            "# HELP polymarket_usdc_balance USDC wallet balance",
            "# TYPE polymarket_usdc_balance gauge",
            f"polymarket_usdc_balance {m.usdc_balance}",
        ]
        body = "\n".join(lines) + "\n"
        return web.Response(body=body, content_type="text/plain")

    async def _get_config(self, request: web.Request) -> web.Response:
        from ..config import StrategyConfig, RiskConfig
        sc = self._state  # avoid leaking secrets
        # Return non-sensitive config fields
        return _json_response({
            "strategy": {
                "market_type": "n/a",
                "assets": [],
                "base_spread": 0,
                "order_size": 0,
            }
        })

    async def _post_pause(self, request: web.Request) -> web.Response:
        self._state.pause()
        logger.info("Bot paused via API")
        return _json_response({"status": "paused"})

    async def _post_resume(self, request: web.Request) -> web.Response:
        if self._cb:
            self._cb.manual_resume()
        else:
            self._state.resume()
        logger.info("Bot resumed via API")
        return _json_response({"status": "resumed"})

    async def _post_cancel_all(self, request: web.Request) -> web.Response:
        if self._order_manager:
            count = await self._order_manager.emergency_cancel()
            logger.warning("Emergency cancel via API: %d orders cancelled", count)
            return _json_response({"status": "cancelled", "count": count})
        return _json_response({"status": "no_order_manager"}, 503)

    # ------------------------------------------------------------------ #
    # WebSocket
    # ------------------------------------------------------------------ #

    async def _websocket_handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self._ws_clients.add(ws)
        logger.debug("WS client connected (total=%d)", len(self._ws_clients))

        try:
            async for msg in ws:
                pass  # client messages ignored for now
        finally:
            self._ws_clients.discard(ws)
            logger.debug("WS client disconnected (total=%d)", len(self._ws_clients))

        return ws

    async def _ws_push_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(_WS_PUSH_INTERVAL)
                if not self._ws_clients:
                    continue
                m = self._metrics.snapshot()
                payload = orjson.dumps({"type": "metrics", "data": asdict(m)})
                dead = set()
                for ws in self._ws_clients:
                    try:
                        await ws.send_bytes(payload)
                    except Exception:
                        dead.add(ws)
                self._ws_clients -= dead
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("WS push error: %s", exc)

    async def push_event(self, event_type: str, data: dict) -> None:
        """Push a one-off event to all connected WS clients."""
        if not self._ws_clients:
            return
        payload = orjson.dumps({"type": event_type, "data": data})
        dead = set()
        for ws in self._ws_clients:
            try:
                await ws.send_bytes(payload)
            except Exception:
                dead.add(ws)
        self._ws_clients -= dead
