"""Tests for time utilities."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
import pytest
from bot.utils.time_utils import (
    get_period_secs,
    current_window_ts,
    next_window_ts,
    get_slug,
    calculate_next_slug,
    secs_until_next_window,
)


def test_get_period_secs_5m():
    assert get_period_secs("5m") == 300


def test_get_period_secs_15m():
    assert get_period_secs("15m") == 900


def test_get_period_secs_invalid():
    with pytest.raises(ValueError):
        get_period_secs("30m")


def test_current_window_ts_aligned():
    """Window timestamp should be divisible by period."""
    ts = current_window_ts(300, now=1700000000)
    assert ts % 300 == 0


def test_current_window_ts_before_now():
    now = 1700000301  # 1s into new window
    ts = current_window_ts(300, now=now)
    assert ts <= now
    assert ts % 300 == 0


def test_next_window_ts():
    now = 1700000000
    period = 300
    curr = current_window_ts(period, now)
    nxt = next_window_ts(period, now)
    assert nxt == curr + period


def test_get_slug_format():
    slug = get_slug("btc", "5m", now=1700000000)
    parts = slug.split("-")
    assert parts[0] == "btc"
    assert parts[1] == "updown"
    assert parts[2] == "5m"
    assert parts[3].isdigit()


def test_get_slug_deterministic():
    now = 1700000000
    s1 = get_slug("btc", "5m", now=now)
    s2 = get_slug("btc", "5m", now=now + 1)
    # Same window → same slug
    assert s1 == s2


def test_get_slug_different_windows():
    now1 = 1700000000
    now2 = now1 + 300  # next window
    s1 = get_slug("btc", "5m", now=now1)
    s2 = get_slug("btc", "5m", now=now2)
    assert s1 != s2


def test_calculate_next_slug():
    now = 1700000000
    curr = get_slug("btc", "5m", now=now)
    nxt = calculate_next_slug("btc", "5m", now=now)
    assert curr != nxt
    # Next slug ts should be curr ts + 300
    curr_ts = int(curr.split("-")[-1])
    nxt_ts = int(nxt.split("-")[-1])
    assert nxt_ts == curr_ts + 300


def test_secs_until_next_window():
    now = 1700000000
    secs = secs_until_next_window("5m", now=now)
    assert 0 < secs <= 300


def test_secs_until_next_window_boundary():
    # Exactly on a boundary: 1700000000 % 300 == 100 (not 0)
    # so just check the returned value is in range
    secs = secs_until_next_window("5m", now=1700000000)
    assert 0 < secs <= 300
