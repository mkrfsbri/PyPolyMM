"""Entry point: initialise all components and start the bot."""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

# Load .env before importing config
load_dotenv()

from .config import BotConfig
from .data.binance_feed import BinanceFeed
from .data.gamma_client import GammaClient
from .data.polymarket_feed import PolymarketFeed
from .execution.clob_client import ClobClientWrapper
from .execution.order_manager import OrderManager
from .monitoring.alerts import AlertManager
from .monitoring.api_server import DashboardServer
from .monitoring.logger import setup_logging
from .monitoring.metrics import MetricsAggregator
from .monitoring.trade_log import TradeLog
from .risk.circuit_breaker import CircuitBreaker
from .state import BotState
from .strategy.market_maker import MarketMaker

logger = logging.getLogger(__name__)

_BANNER = """
╔══════════════════════════════════════════════════════╗
║   ██████╗  ██████╗ ██╗  ██╗   ███╗   ███╗███╗   ███╗ ║
║   ██╔══██╗██╔═══██╗██║  ╚██╗  ████╗ ████║████╗ ████║ ║
║   ██████╔╝██║   ██║██║   ╚██╗ ██╔████╔██║██╔████╔██║ ║
║   ██╔═══╝ ██║   ██║██║    ╚██╗██║╚██╔╝██║██║╚██╔╝██║ ║
║   ██║     ╚██████╔╝███████╗╚████║ ╚═╝ ██║██║ ╚═╝ ██║ ║
║   ╚═╝      ╚═════╝ ╚══════╝ ╚═══╝     ╚═╝╚═╝     ╚═╝ ║
║                                                       ║
║   Polymarket Market Making Bot  v1.0.0                ║
║   Strategy: Hybrid MM + Directional Bias              ║
║   Mode: 5m/15m BTC/ETH/SOL Up/Down Markets            ║
╚══════════════════════════════════════════════════════╝
"""


async def main() -> None:
    # 1. Load config
    config_path = os.environ.get("CONFIG_PATH", "config.toml")
    config = BotConfig.load(config_path)

    # 2. Setup logging
    log_level = os.environ.get("LOG_LEVEL", "INFO")
    setup_logging(level=log_level)

    # 3. Print banner
    print(_BANNER)
    logger.info("Starting Polymarket MM Bot")
    logger.info(
        "Assets: %s | Market type: %s | Bankroll: $%.0f",
        config.strategy.assets,
        config.strategy.market_type,
        config.risk.bankroll,
    )

    # 4. Init shared state
    state = BotState()

    # 5. Init SQLite trade log
    trade_log = TradeLog(db_path="trades.db")
    await trade_log.init()

    # 6. Init CLOB client
    clob = ClobClientWrapper(config.polymarket)
    if config.polymarket.private_key:
        try:
            await clob.init()
            balances = await clob.get_balances()
            state.usdc_balance = balances.get("USDC", 0.0)
            logger.info("USDC balance: $%.2f", state.usdc_balance)
        except Exception as exc:
            logger.warning("CLOB init failed (running in sim mode?): %s", exc)
    else:
        logger.warning("No POLYMARKET_PRIVATE_KEY set — running in simulation mode")
        config.simulation.enabled = True

    # 7. Init components
    metrics = MetricsAggregator(state)
    circuit_breaker = CircuitBreaker(state, config.risk)
    alerts = AlertManager()
    gamma_client = GammaClient(
        gamma_url=config.polymarket.gamma_url,
        clob_url=config.polymarket.clob_url,
    )
    order_manager = OrderManager(clob, state)

    # 8. Binance feed
    binance_feed = BinanceFeed(state=state, assets=config.strategy.assets)

    # 9. Polymarket feed
    def on_fill(order_id: str, filled_size: float, filled_price: float) -> None:
        order_manager.on_fill(order_id, filled_size, filled_price)

    poly_feed = PolymarketFeed(state=state, on_fill=on_fill)

    # 10. Market Maker
    mm = MarketMaker(
        config=config,
        state=state,
        binance_feed=binance_feed,
        order_manager=order_manager,
        gamma_client=gamma_client,
        circuit_breaker=circuit_breaker,
        trade_log=trade_log,
        alerts=alerts,
    )

    # Send startup alert
    await alerts.bot_started(config.strategy.assets, config.risk.bankroll)

    # 11. Dashboard
    dashboard: DashboardServer | None = None
    if config.dashboard.enabled:
        dashboard = DashboardServer(
            config=config.dashboard,
            state=state,
            trade_log=trade_log,
            metrics=metrics,
            circuit_breaker=circuit_breaker,
            order_manager=order_manager,
        )
        await dashboard.start()

    # 12. Daily reset scheduler
    async def daily_reset_loop():
        while True:
            # Sleep until next UTC midnight
            now = time.time()
            next_midnight = (int(now / 86400) + 1) * 86400
            await asyncio.sleep(next_midnight - now)
            circuit_breaker.reset_daily()
            logger.info("Daily counters reset at UTC midnight")

    # 13. Start all tasks
    tasks = [
        asyncio.create_task(binance_feed.start(), name="binance-feed"),
        asyncio.create_task(poly_feed.start(), name="poly-feed"),
        asyncio.create_task(mm.run(), name="market-maker"),
        asyncio.create_task(daily_reset_loop(), name="daily-reset"),
    ]

    # 14. Shutdown handler
    stop_event = asyncio.Event()

    def _shutdown(*_):
        logger.info("Shutdown signal received")
        stop_event.set()

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _shutdown)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, _shutdown)

    # 15. Wait for stop
    await stop_event.wait()
    logger.info("Shutting down gracefully…")

    # Cancel all orders first
    try:
        count = await order_manager.emergency_cancel()
        logger.info("Cancelled %d open orders", count)
    except Exception as exc:
        logger.warning("Cancel-all error: %s", exc)

    # Stop feeds and tasks
    await binance_feed.stop()
    await poly_feed.stop()

    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    if dashboard:
        await dashboard.stop()

    await trade_log.close()
    await alerts.bot_stopped()
    logger.info("Bot stopped cleanly.")


def entry_point() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    entry_point()
