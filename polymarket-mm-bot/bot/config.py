"""Configuration models using Pydantic Settings."""
from __future__ import annotations

import tomllib
from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class PolymarketConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="POLYMARKET_")

    clob_url: str = "https://clob.polymarket.com"
    gamma_url: str = "https://gamma-api.polymarket.com"
    ws_url: str = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    chain_id: int = 137
    signature_type: int = 2
    private_key: str = ""
    funder_address: str = ""


class BinanceConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BINANCE_")

    ws_url: str = "wss://stream.binance.com:9443/ws"
    rest_url: str = "https://api.binance.com"


class StrategyConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="STRATEGY_")

    target_bid_price: float = 0.45
    base_spread: float = 0.04
    min_spread: float = 0.02
    max_spread: float = 0.10
    order_size: float = 10.0
    quote_refresh_secs: float = 2.0
    market_type: str = "5m"  # "5m", "15m", "both"
    assets: List[str] = Field(default_factory=lambda: ["btc"])
    post_only: bool = True
    directional_bias_enabled: bool = True
    directional_threshold: float = 0.03
    phase_a_end_secs: int = 60
    phase_b_end_secs: int = 15
    phase_d_start_secs: int = 5
    max_token_price: float = 0.85
    vol_lookback_minutes: int = 15

    @field_validator("market_type")
    @classmethod
    def validate_market_type(cls, v: str) -> str:
        if v not in ("5m", "15m", "both"):
            raise ValueError("market_type must be '5m', '15m', or 'both'")
        return v


class RiskConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RISK_")

    bankroll: float = 1000.0
    max_exposure_pct: float = 0.02
    max_concurrent_markets: int = 3
    daily_loss_limit_pct: float = 0.05
    max_inventory_ratio: float = 0.70
    circuit_breaker_losses: int = 5
    pre_settlement_cancel_secs: int = 10


class DashboardConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DASHBOARD_")

    enabled: bool = True
    port: int = 8080
    ws_port: int = 8081


class SimulationConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIMULATION_")

    enabled: bool = False
    fill_probability: float = 0.40
    slippage_bps: int = 5


class BotConfig:
    """Top-level config that aggregates all sections."""

    def __init__(
        self,
        polymarket: PolymarketConfig,
        binance: BinanceConfig,
        strategy: StrategyConfig,
        risk: RiskConfig,
        dashboard: DashboardConfig,
        simulation: SimulationConfig,
    ) -> None:
        self.polymarket = polymarket
        self.binance = binance
        self.strategy = strategy
        self.risk = risk
        self.dashboard = dashboard
        self.simulation = simulation

    @classmethod
    def load(cls, config_path: str = "config.toml") -> "BotConfig":
        """Load config from TOML file, env vars override."""
        raw: dict = {}
        path = Path(config_path)
        if path.exists():
            with open(path, "rb") as f:
                raw = tomllib.load(f)

        def _section(key: str) -> dict:
            return raw.get(key, {})

        return cls(
            polymarket=PolymarketConfig(**_section("polymarket")),
            binance=BinanceConfig(**_section("binance")),
            strategy=StrategyConfig(**_section("strategy")),
            risk=RiskConfig(**_section("risk")),
            dashboard=DashboardConfig(**_section("dashboard")),
            simulation=SimulationConfig(**_section("simulation")),
        )
