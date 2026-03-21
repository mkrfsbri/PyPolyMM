"""Gamma API client for market discovery."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

import httpx

from ..types import Market, MarketType
from ..utils.time_utils import get_slug, get_period_secs, current_window_ts

logger = logging.getLogger(__name__)

_GAMMA_URL = "https://gamma-api.polymarket.com"
_CLOB_URL = "https://clob.polymarket.com"


class GammaClient:
    def __init__(
        self,
        gamma_url: str = _GAMMA_URL,
        clob_url: str = _CLOB_URL,
    ) -> None:
        self._gamma_url = gamma_url
        self._clob_url = clob_url

    async def find_active_market(
        self, asset: str, market_type: str, now: Optional[float] = None
    ) -> Optional[Market]:
        """Find the currently active Polymarket market for given asset+type."""
        slug = get_slug(asset, market_type, now)
        return await self._fetch_market_by_slug(slug, asset, market_type)

    async def _fetch_market_by_slug(
        self, slug: str, asset: str, market_type: str
    ) -> Optional[Market]:
        url = f"{self._gamma_url}/markets"
        params = {"slug": slug}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()

            markets = data if isinstance(data, list) else data.get("markets", [])
            if not markets:
                logger.debug("No market found for slug: %s", slug)
                return None

            raw = markets[0]
            return self._parse_market(raw, asset, market_type)

        except httpx.HTTPError as exc:
            logger.warning("Gamma API error: %s", exc)
            return None
        except Exception as exc:
            logger.error("Unexpected error fetching market: %s", exc)
            return None

    def _parse_market(self, raw: dict, asset: str, market_type: str) -> Optional[Market]:
        try:
            condition_id = raw.get("conditionId", raw.get("condition_id", ""))
            slug = raw.get("slug", "")

            # Parse start / end timestamps
            start_ts = self._parse_ts(raw.get("startDate", raw.get("start_date", 0)))
            end_ts = self._parse_ts(raw.get("endDate", raw.get("end_date", 0)))

            # Get tokens — look for UP/DOWN or YES/NO outcomes
            tokens = raw.get("tokens", [])
            token_id_up = ""
            token_id_down = ""

            for t in tokens:
                outcome = t.get("outcome", "").upper()
                if outcome in ("UP", "YES"):
                    token_id_up = t.get("token_id", t.get("tokenId", ""))
                elif outcome in ("DOWN", "NO"):
                    token_id_down = t.get("token_id", t.get("tokenId", ""))

            if not token_id_up or not token_id_down:
                logger.warning("Could not parse token IDs for slug: %s", slug)
                return None

            fee_rate_bps = int(raw.get("feeRateBps", raw.get("fee_rate_bps", 0)))
            neg_risk = raw.get("negRisk", raw.get("neg_risk", False))

            mtype = MarketType.FIVE_MIN if market_type == "5m" else MarketType.FIFTEEN_MIN

            return Market(
                condition_id=condition_id,
                slug=slug,
                token_id_up=token_id_up,
                token_id_down=token_id_down,
                start_ts=start_ts,
                end_ts=end_ts,
                market_type=mtype,
                asset=asset.lower(),
                fee_rate_bps=fee_rate_bps,
                neg_risk=neg_risk,
            )
        except Exception as exc:
            logger.error("Failed to parse market data: %s", exc)
            return None

    @staticmethod
    def _parse_ts(value) -> float:
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            # Try ISO format
            from datetime import datetime, timezone
            try:
                dt = datetime.fromisoformat(value.rstrip("Z"))
                return dt.replace(tzinfo=timezone.utc).timestamp()
            except ValueError:
                return float(value)
        return 0.0

    async def get_fee_rate(self, token_id: str) -> int:
        """Fetch fee rate in bps for a given token from CLOB API."""
        try:
            url = f"{self._clob_url}/markets/{token_id}"
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                data = resp.json()
            return int(data.get("feeRateBps", data.get("fee_rate_bps", 0)))
        except Exception as exc:
            logger.warning("Failed to get fee rate for %s: %s", token_id, exc)
            return 0
