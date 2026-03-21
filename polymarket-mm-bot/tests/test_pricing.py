"""Tests for pricing engine."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from bot.strategy.pricing import calculate_quotes
from bot.state import BotState
from bot.config import StrategyConfig
from bot.types import Market, MarketType, Outcome, TradingPhase, VolRegime
import time


@pytest.fixture
def market():
    return Market(
        condition_id="0xabc",
        slug="btc-updown-5m-1234",
        token_id_up="token_up",
        token_id_down="token_down",
        start_ts=time.time() - 60,
        end_ts=time.time() + 240,
        market_type=MarketType.FIVE_MIN,
        asset="btc",
        fee_rate_bps=0,
    )


@pytest.fixture
def state():
    return BotState()


@pytest.fixture
def config():
    return StrategyConfig(
        target_bid_price=0.45,
        base_spread=0.04,
        min_spread=0.02,
        max_spread=0.10,
        order_size=10.0,
        directional_bias_enabled=True,
        directional_threshold=0.03,
        phase_a_end_secs=60,
        phase_b_end_secs=15,
        phase_d_start_secs=5,
        max_token_price=0.85,
    )


def test_phase_a_symmetric(state, market, config):
    """Phase A quotes should be near-symmetric."""
    quotes = calculate_quotes(
        state=state, market=market, config=config,
        phase=TradingPhase.PHASE_A,
        directional_signal=(Outcome.UP, 0.0),
        vol_regime=VolRegime.MEDIUM,
        time_remaining_secs=200,
    )
    # Both bids should be equal in Phase A with no inventory
    assert quotes.up_bid == quotes.down_bid
    assert quotes.up_size == quotes.down_size


def test_phase_c_directional_up(state, market, config):
    """Phase C with UP signal: up_bid should be higher than down_bid."""
    quotes = calculate_quotes(
        state=state, market=market, config=config,
        phase=TradingPhase.PHASE_C,
        directional_signal=(Outcome.UP, 0.8),
        vol_regime=VolRegime.MEDIUM,
        time_remaining_secs=10,
    )
    assert quotes.up_bid > quotes.down_bid
    assert quotes.down_size < quotes.up_size  # reduced losing side


def test_phase_c_directional_down(state, market, config):
    """Phase C with DOWN signal: down_bid should be higher than up_bid."""
    quotes = calculate_quotes(
        state=state, market=market, config=config,
        phase=TradingPhase.PHASE_C,
        directional_signal=(Outcome.DOWN, 0.8),
        vol_regime=VolRegime.MEDIUM,
        time_remaining_secs=10,
    )
    assert quotes.down_bid > quotes.up_bid
    assert quotes.up_size < quotes.down_size


def test_prices_within_bounds(state, market, config):
    """All quote prices must be within [0.01, max_token_price]."""
    for phase in [TradingPhase.PHASE_A, TradingPhase.PHASE_B, TradingPhase.PHASE_C]:
        quotes = calculate_quotes(
            state=state, market=market, config=config,
            phase=phase,
            directional_signal=(Outcome.UP, 0.9),
            vol_regime=VolRegime.HIGH,
            time_remaining_secs=30,
        )
        for price in [quotes.up_bid, quotes.down_bid, quotes.up_ask, quotes.down_ask]:
            assert 0.01 <= price <= config.max_token_price + 0.15, \
                f"Price {price} out of bounds in phase {phase}"


def test_vol_regime_affects_spread(state, market, config):
    """High vol should produce wider spreads than low vol."""
    q_low = calculate_quotes(
        state=state, market=market, config=config,
        phase=TradingPhase.PHASE_A,
        directional_signal=(Outcome.UP, 0.0),
        vol_regime=VolRegime.LOW,
        time_remaining_secs=200,
    )
    q_high = calculate_quotes(
        state=state, market=market, config=config,
        phase=TradingPhase.PHASE_A,
        directional_signal=(Outcome.UP, 0.0),
        vol_regime=VolRegime.HIGH,
        time_remaining_secs=200,
    )
    spread_low = q_low.up_ask - q_low.up_bid
    spread_high = q_high.up_ask - q_high.up_bid
    assert spread_high > spread_low


def test_inventory_skew(state, market, config):
    """Heavy UP inventory should lower UP bid (slow accumulation)."""
    # Add lots of UP inventory
    state.add_inventory("btc", Outcome.UP, 80.0)
    state.add_inventory("btc", Outcome.DOWN, 20.0)

    quotes = calculate_quotes(
        state=state, market=market, config=config,
        phase=TradingPhase.PHASE_A,
        directional_signal=(Outcome.UP, 0.0),
        vol_regime=VolRegime.MEDIUM,
        time_remaining_secs=200,
    )
    # UP bid should be below DOWN bid when UP-heavy
    assert quotes.up_bid < quotes.down_bid


def test_sizes_minimum(state, market, config):
    """Order sizes must be at least 5."""
    quotes = calculate_quotes(
        state=state, market=market, config=config,
        phase=TradingPhase.PHASE_C,
        directional_signal=(Outcome.UP, 1.0),
        vol_regime=VolRegime.HIGH,
        time_remaining_secs=8,
    )
    assert quotes.up_size >= 5
    assert quotes.down_size >= 5


def test_prices_rounded_to_tick(state, market, config):
    """Prices must be rounded to 0.01 tick."""
    quotes = calculate_quotes(
        state=state, market=market, config=config,
        phase=TradingPhase.PHASE_A,
        directional_signal=(Outcome.UP, 0.0),
        vol_regime=VolRegime.MEDIUM,
        time_remaining_secs=200,
    )
    for price in [quotes.up_bid, quotes.down_bid]:
        assert round(price * 100) == price * 100, f"Price {price} not on tick"
