"""One transient 403 held a tier-one wire off for 15 minutes (review D8, 20 Nov 2026, DATA-6).

The 403 hold begins at 900 s, so after one 403 the halts feed, the 8-K feed and NHTSA were not asked
for a quarter of an hour (base: one minute), and a feed that keeps answering 403 read DEGRADED for
45 minutes before DEAD (failures are recorded only when asked: now, +15, +45; base: DEAD at +2). The
tier-one sources (`news.TIER1`) are the ones that matter inside a session, so their first hold is
120 s, doubling to the same one-day cap; every other feed keeps 900 s.
"""
from __future__ import annotations

import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import FORBIDDEN_HOLD_BASE_S, TIER_ONE_FORBIDDEN_HOLD_S, Fetcher
from tbot.data.news import TIER1
from tbot.data.sources import NEWS_SOURCES, _poll_one
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 11, 23, 15, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def _clean():
    from tbot.data.sources import _EMPTY_STREAK, _LAST_ITEMS, _PENDING

    for t in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        t.clear()
    yield
    for t in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        t.clear()


def _fetcher():
    registry = SourceRegistry()
    for spec in NEWS_SOURCES:
        registry.register(spec.name, critical=spec.critical, expected_gap_s=spec.expected_gap_s,
                          sparse=spec.sparse)
    f = Fetcher(registry=registry, max_retries=0)
    f.breaker.cooldown_s = 1.0
    return f


def _clock(f):
    now = {"t": 1000.0}
    f.hold_clock = lambda: now["t"]
    return now


def _asked_again(f, spec, now, seconds):
    now["t"] += seconds
    f._last_call.clear()
    return "not asked again" not in (_poll_one(f, spec, T0)[0].error or "")


@respx.mock
def test_a_transient_403_blinded_a_tier_one_feed_for_fifteen_minutes():
    spec = next(s for s in NEWS_SOURCES if s.name == "nasdaq_halts")
    assert spec.name in TIER1
    route = respx.get(spec.url).mock(return_value=httpx.Response(403))
    f = _fetcher()
    now = _clock(f)

    _poll_one(f, spec, T0)                                       # the 403
    assert route.call_count == 1
    assert _asked_again(f, spec, now, TIER_ONE_FORBIDDEN_HOLD_S - 1) is False
    assert _asked_again(f, spec, now, 2) is True, "a tier-one feed was still held after its 120 s"
    assert route.call_count == 2
    assert _asked_again(f, spec, now, 2 * TIER_ONE_FORBIDDEN_HOLD_S - 1) is False, (
        "the second hold did not double")
    assert _asked_again(f, spec, now, 2) is True
    f.close()


@respx.mock
def test_a_feed_that_is_not_tier_one_kept_the_long_first_hold():
    spec = next(s for s in NEWS_SOURCES if s.name == "cnbc")
    assert spec.name not in TIER1
    route = respx.get(spec.url).mock(return_value=httpx.Response(403))
    f = _fetcher()
    now = _clock(f)

    _poll_one(f, spec, T0)
    assert _asked_again(f, spec, now, TIER_ONE_FORBIDDEN_HOLD_S + 1) is False
    assert _asked_again(f, spec, now, FORBIDDEN_HOLD_BASE_S) is True
    assert route.call_count == 2
    f.close()


@respx.mock
def test_a_tier_one_feed_that_keeps_saying_403_was_not_dead_for_forty_five_minutes():
    """Failures are recorded when asked: with 120 s doubling that is minute 0, 2 and 6, so the feed
    reads DEAD by minute 6, not 45."""
    spec = next(s for s in NEWS_SOURCES if s.name == "nasdaq_halts")
    respx.get(spec.url).mock(return_value=httpx.Response(403))
    f = _fetcher()
    now = _clock(f)
    asked = 0
    t_min = 0.0
    for minute in range(0, 8):
        step = 60.0
        if minute:
            now["t"] += step
            f._last_call.clear()
        result = _poll_one(f, spec, T0 + dt.timedelta(minutes=minute))[0]
        if "not asked again" not in (result.error or ""):
            asked += 1
            t_min = minute
    assert asked == 3, f"asked {asked} times in 8 minutes"
    assert t_min == 6
    health = f.registry.get("nasdaq_halts")
    assert health.consecutive_failures == 3
    f.close()


def test_the_tier_one_hold_is_shorter_than_the_default_and_not_zero():
    assert 0 < TIER_ONE_FORBIDDEN_HOLD_S < FORBIDDEN_HOLD_BASE_S
