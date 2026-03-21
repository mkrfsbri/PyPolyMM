"""
Telegram and Discord alert integration.

Configure in .env:
    TELEGRAM_BOT_TOKEN=your_token
    TELEGRAM_CHAT_ID=your_chat_id
    DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger(__name__)


class AlertManager:
    """Send critical bot events to Telegram and/or Discord."""

    def __init__(
        self,
        telegram_token: Optional[str] = None,
        telegram_chat_id: Optional[str] = None,
        discord_webhook: Optional[str] = None,
    ) -> None:
        self._tg_token = telegram_token or os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self._tg_chat = telegram_chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")
        self._discord_url = discord_webhook or os.environ.get("DISCORD_WEBHOOK_URL", "")
        self._enabled = bool(self._tg_token or self._discord_url)

        if not self._enabled:
            logger.debug("Alerts disabled — no TELEGRAM_BOT_TOKEN or DISCORD_WEBHOOK_URL set")

    async def send(self, message: str, level: str = "INFO") -> None:
        """Send an alert message. level: INFO | WARNING | CRITICAL"""
        if not self._enabled:
            return
        prefix = {"INFO": "ℹ️", "WARNING": "⚠️", "CRITICAL": "🚨"}.get(level, "")
        full = f"{prefix} **Polymarket MM Bot**\n{message}"

        tasks = []
        if self._tg_token and self._tg_chat:
            tasks.append(self._send_telegram(full))
        if self._discord_url:
            tasks.append(self._send_discord(full))

        results = await asyncio.gather(*tasks, return_exceptions=True)
        for r in results:
            if isinstance(r, Exception):
                logger.debug("Alert delivery failed: %s", r)

    async def _send_telegram(self, text: str) -> None:
        url = f"https://api.telegram.org/bot{self._tg_token}/sendMessage"
        payload = {
            "chat_id": self._tg_chat,
            "text": text,
            "parse_mode": "Markdown",
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()

    async def _send_discord(self, text: str) -> None:
        payload = {"content": text}
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(self._discord_url, json=payload)
            resp.raise_for_status()

    # ── Convenience helpers ────────────────────────────────────────────────

    async def circuit_breaker_triggered(self, reason: str) -> None:
        await self.send(f"Circuit breaker triggered: {reason}", level="CRITICAL")

    async def daily_pnl_update(self, daily_pnl: float, total_pnl: float, win_rate: float) -> None:
        sign = "+" if daily_pnl >= 0 else ""
        msg = (
            f"Daily PnL: {sign}${daily_pnl:.2f}\n"
            f"Total PnL: ${total_pnl:.2f}\n"
            f"Win rate: {win_rate*100:.1f}%"
        )
        level = "WARNING" if daily_pnl < -10 else "INFO"
        await self.send(msg, level=level)

    async def low_fill_rate(self, fill_rate: float) -> None:
        await self.send(
            f"Low fill rate alert: {fill_rate*100:.1f}% (target: 30–50%)",
            level="WARNING",
        )

    async def settlement(self, slug: str, winner: str, pnl: float) -> None:
        sign = "+" if pnl >= 0 else ""
        await self.send(
            f"Settlement: {slug}\nWinner: {winner} | PnL: {sign}${pnl:.4f}",
            level="INFO",
        )

    async def bot_started(self, assets: list, bankroll: float) -> None:
        await self.send(
            f"Bot started\nAssets: {', '.join(assets).upper()}\nBankroll: ${bankroll:.0f}",
            level="INFO",
        )

    async def bot_stopped(self) -> None:
        await self.send("Bot stopped gracefully.", level="INFO")
