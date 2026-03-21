"""Tests for risk management: Kelly sizing, circuit breaker, inventory."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from bot.risk.position_sizer import can_trade, calculate_size
from bot.risk.circuit_breaker import CircuitBreaker
from bot.risk.inventory import InventoryManager
from bot.config import BotConfig, RiskConfig, StrategyConfig, PolymarketConfig, BinanceConfig, DashboardConfig, SimulationConfig
from bot.state import BotState
from bot.types import Outcome


@pytest.fixture
def config():
    return BotConfig(
        polymarket=PolymarketConfig(),
        binance=BinanceConfig(),
        strategy=StrategyConfig(),
        risk=RiskConfig(
            bankroll=1000.0,
            max_exposure_pct=0.02,
            daily_loss_limit_pct=0.05,
            circuit_breaker_losses=5,
            max_inventory_ratio=0.70,
        ),
        dashboard=DashboardConfig(),
        simulation=SimulationConfig(),
    )


@pytest.fixture
def state():
    return BotState()


# ── can_trade ─────────────────────────────────────────────────────────────────

def test_can_trade_ok(state, config):
    ok, reason = can_trade(state, config)
    assert ok
    assert reason == ""


def test_can_trade_paused(state, config):
    state.pause()
    ok, reason = can_trade(state, config)
    assert not ok
    assert "paused" in reason.lower()


def test_can_trade_daily_loss_limit(state, config):
    state.add_daily_pnl(-100.0)  # -10% of $1000 bankroll
    ok, reason = can_trade(state, config)
    assert not ok
    assert "loss" in reason.lower()


def test_can_trade_consecutive_losses(state, config):
    state.consecutive_losses = 5
    ok, reason = can_trade(state, config)
    assert not ok


# ── calculate_size ─────────────────────────────────────────────────────────────

def test_calculate_size_basic(state, config):
    size = calculate_size(edge=0.05, odds=2.0, state=state, config=config)
    assert size >= 5.0  # at least minimum


def test_calculate_size_zero_edge(state, config):
    size = calculate_size(edge=0.0, odds=2.0, state=state, config=config)
    assert size == 5.0  # minimum


def test_calculate_size_capped_by_exposure(state, config):
    # Even with huge edge, max exposure limits the size
    size = calculate_size(edge=1.0, odds=2.0, state=state, config=config)
    max_size = config.risk.bankroll * config.risk.max_exposure_pct
    assert size <= max_size


# ── CircuitBreaker ─────────────────────────────────────────────────────────────

def test_circuit_breaker_ok(state, config):
    cb = CircuitBreaker(state, config.risk)
    ok, reason = cb.check()
    assert ok


def test_circuit_breaker_loss_streak(state, config):
    state.consecutive_losses = 5
    cb = CircuitBreaker(state, config.risk)
    ok, reason = cb.check()
    assert not ok
    assert state.is_paused


def test_circuit_breaker_daily_loss(state, config):
    state.add_daily_pnl(-60.0)  # > 5% of 1000
    cb = CircuitBreaker(state, config.risk)
    ok, reason = cb.check()
    assert not ok
    assert state.is_paused


def test_circuit_breaker_manual_resume(state, config):
    state.pause()
    cb = CircuitBreaker(state, config.risk)
    cb.manual_resume()
    assert not state.is_paused


# ── InventoryManager ─────────────────────────────────────────────────────────────

def test_inventory_ratio_balanced():
    inv = InventoryManager(RiskConfig())
    inv.add("btc", Outcome.UP, 50.0)
    inv.add("btc", Outcome.DOWN, 50.0)
    assert inv.get_ratio("btc") == 0.5


def test_inventory_ratio_all_up():
    inv = InventoryManager(RiskConfig())
    inv.add("btc", Outcome.UP, 100.0)
    assert inv.get_ratio("btc") == 1.0


def test_inventory_ratio_empty():
    inv = InventoryManager(RiskConfig())
    assert inv.get_ratio("btc") == 0.5


def test_inventory_skew_up_heavy():
    rc = RiskConfig(max_inventory_ratio=0.70)
    inv = InventoryManager(rc)
    inv.add("btc", Outcome.UP, 80.0)
    inv.add("btc", Outcome.DOWN, 20.0)
    up_mult, down_mult = inv.get_skew_adjustment("btc", 10.0)
    assert up_mult < 1.0  # reduce UP side
    assert down_mult == 1.0


def test_inventory_reset():
    inv = InventoryManager(RiskConfig())
    inv.add("btc", Outcome.UP, 100.0)
    inv.reset("btc")
    assert inv.get_ratio("btc") == 0.5


def test_total_exposure():
    inv = InventoryManager(RiskConfig())
    inv.add("btc", Outcome.UP, 30.0)
    inv.add("btc", Outcome.DOWN, 20.0)
    inv.add("eth", Outcome.UP, 10.0)
    assert inv.total_exposure() == 60.0
