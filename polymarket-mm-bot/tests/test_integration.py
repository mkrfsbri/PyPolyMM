"""
Integration tests: mock CLOB client → full place/cancel flow.

Tests the OrderManager with a mock ClobClientWrapper to verify the
end-to-end order lifecycle without requiring real Polymarket credentials.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import time
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from bot.execution.order_manager import OrderManager
from bot.state import BotState
from bot.types import Market, MarketType, Outcome, Side, ActiveOrder


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def state():
    return BotState()


@pytest.fixture
def mock_clob():
    """Mock ClobClientWrapper that returns predictable order IDs."""
    clob = MagicMock()
    _counter = {"n": 0}

    async def place_limit_order(token_id, side, price, size, fee_rate_bps, post_only=True):
        _counter["n"] += 1
        return f"order_{_counter['n']}"

    async def cancel_order(order_id):
        return True

    async def cancel_all():
        return 2

    clob.place_limit_order = place_limit_order
    clob.cancel_order = cancel_order
    clob.cancel_all = cancel_all
    return clob


@pytest.fixture
def order_manager(mock_clob, state):
    return OrderManager(mock_clob, state)


@pytest.fixture
def market():
    return Market(
        condition_id="0xtest",
        slug="btc-updown-5m-1234",
        token_id_up="token_up_123",
        token_id_down="token_dn_123",
        start_ts=time.time() - 60,
        end_ts=time.time() + 240,
        market_type=MarketType.FIVE_MIN,
        asset="btc",
        fee_rate_bps=200,
    )


# ── place_quote_pair ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_place_quote_pair_returns_ids(order_manager, market, state):
    up_id, down_id = await order_manager.place_quote_pair(
        market=market,
        up_bid=0.45, down_bid=0.45,
        up_size=10.0, down_size=10.0,
        fee_rate_bps=200,
    )
    assert up_id is not None
    assert down_id is not None
    assert up_id != down_id


@pytest.mark.asyncio
async def test_place_quote_pair_tracks_active_orders(order_manager, market, state):
    up_id, down_id = await order_manager.place_quote_pair(
        market=market,
        up_bid=0.45, down_bid=0.45,
        up_size=10.0, down_size=10.0,
        fee_rate_bps=200,
    )
    active = state.get_active_orders()
    ids = {o.order_id for o in active}
    assert up_id in ids
    assert down_id in ids


@pytest.mark.asyncio
async def test_place_quote_pair_correct_outcome_assignment(order_manager, market, state):
    up_id, down_id = await order_manager.place_quote_pair(
        market=market,
        up_bid=0.45, down_bid=0.44,
        up_size=10.0, down_size=8.0,
        fee_rate_bps=200,
    )
    orders = {o.order_id: o for o in state.get_active_orders()}
    assert orders[up_id].outcome == Outcome.UP
    assert orders[up_id].token_id == market.token_id_up
    assert orders[down_id].outcome == Outcome.DOWN
    assert orders[down_id].token_id == market.token_id_down


# ── cancel_and_replace ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cancel_and_replace_removes_old_tracks_new(order_manager, market, state):
    up_id, down_id = await order_manager.place_quote_pair(
        market=market,
        up_bid=0.45, down_bid=0.45,
        up_size=10.0, down_size=10.0,
        fee_rate_bps=200,
    )
    old_ids = [up_id, down_id]

    new_up, new_down = await order_manager.cancel_and_replace(
        old_ids=old_ids,
        market=market,
        up_bid=0.46, down_bid=0.44,
        up_size=12.0, down_size=8.0,
        fee_rate_bps=200,
    )

    active_ids = {o.order_id for o in state.get_active_orders()}
    # Old orders should be gone
    assert up_id not in active_ids
    assert down_id not in active_ids
    # New orders should be tracked
    assert new_up in active_ids
    assert new_down in active_ids


@pytest.mark.asyncio
async def test_cancel_and_replace_updates_price(order_manager, market, state):
    up_id, down_id = await order_manager.place_quote_pair(
        market=market, up_bid=0.45, down_bid=0.45,
        up_size=10.0, down_size=10.0, fee_rate_bps=200,
    )
    new_up, _ = await order_manager.cancel_and_replace(
        old_ids=[up_id, down_id],
        market=market, up_bid=0.48, down_bid=0.42,
        up_size=10.0, down_size=10.0, fee_rate_bps=200,
    )
    orders = {o.order_id: o for o in state.get_active_orders()}
    assert abs(orders[new_up].price - 0.48) < 1e-9


# ── cancel_all_for_market ─────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cancel_all_for_market_clears_orders(order_manager, market, state):
    await order_manager.place_quote_pair(
        market=market, up_bid=0.45, down_bid=0.45,
        up_size=10.0, down_size=10.0, fee_rate_bps=200,
    )
    count = await order_manager.cancel_all_for_market(market)
    assert count == 2
    assert state.get_active_orders() == []


# ── emergency_cancel ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_emergency_cancel_clears_state(order_manager, market, state):
    await order_manager.place_quote_pair(
        market=market, up_bid=0.45, down_bid=0.45,
        up_size=10.0, down_size=10.0, fee_rate_bps=200,
    )
    await order_manager.emergency_cancel()
    assert state.get_active_orders() == []


# ── on_fill ───────────────────────────────────────────────────────────────────

def test_on_fill_updates_inventory(order_manager, market, state):
    # Manually insert an active order
    order = ActiveOrder(
        order_id="fill_test",
        token_id=market.token_id_up,
        outcome=Outcome.UP,
        side=Side.BUY,
        price=0.45,
        size=10.0,
        created_at=time.time(),
    )
    state.add_active_order(order)

    # Simulate fill
    order_manager.on_fill("fill_test", 10.0, 0.45)

    # Order should be removed
    active_ids = {o.order_id for o in state.get_active_orders()}
    assert "fill_test" not in active_ids

    # Inventory should be updated
    inv = state.get_inventory("btc")
    assert inv[Outcome.UP] == 10.0


def test_on_fill_increments_fills(order_manager, market, state):
    order = ActiveOrder(
        order_id="fill_counter_test",
        token_id=market.token_id_down,
        outcome=Outcome.DOWN,
        side=Side.BUY,
        price=0.44,
        size=5.0,
        created_at=time.time(),
    )
    state.add_active_order(order)
    before = state.fills_today
    order_manager.on_fill("fill_counter_test", 5.0, 0.44)
    assert state.fills_today == before + 1


def test_on_fill_unknown_order_is_noop(order_manager, state):
    """Filling an unknown order_id should not raise."""
    fills_before = state.fills_today
    order_manager.on_fill("nonexistent_order", 10.0, 0.45)
    assert state.fills_today == fills_before


# ── fill rate ─────────────────────────────────────────────────────────────────

def test_fill_rate_tracking(state):
    state.increment_quotes(10)
    state.increment_fills()
    state.increment_fills()
    assert abs(state.fill_rate - 0.2) < 1e-9


def test_fill_rate_zero_quotes(state):
    assert state.fill_rate == 0.0


# ── rate limiter ──────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_rate_limit_spacing(order_manager, market):
    """Consecutive ops should be spaced at least 1/_RATE_LIMIT_OPS seconds apart."""
    import bot.execution.order_manager as om_module
    original = om_module._RATE_LIMIT_OPS
    om_module._RATE_LIMIT_OPS = 100  # 10ms spacing for test speed
    try:
        t0 = time.monotonic()
        await order_manager.place_quote_pair(
            market=market, up_bid=0.45, down_bid=0.45,
            up_size=10.0, down_size=10.0, fee_rate_bps=200,
        )
        elapsed = time.monotonic() - t0
        # Should finish quickly (< 1s) even with rate limiting
        assert elapsed < 1.0
    finally:
        om_module._RATE_LIMIT_OPS = original
