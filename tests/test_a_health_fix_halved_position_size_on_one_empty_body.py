"""A health fix changed what the bot buys, and said nothing about it.

"A 200 response is not health" is correct and it was missing from the news
stage. The way it was implemented reached the trading path by a route nobody
traced:

    _poll_one sees an empty body
      -> Fetcher.record_unusable
      -> SourceHealth.record_failure          consecutive_failures = 1
      -> SourceHealth.status                  DEGRADED
      -> CapabilityLadder._target             folded into `impaired`
      -> Level.L3_REDUCED                     size x0.5, ceiling 0.75

**MEASURED with the real ladder**, 20 healthy feeds and one transient empty
body from one ordinary feed:

    20 feeds, all answering     L4  size x1.0  ceiling 1.0
    one empty body              L3  size x0.5  ceiling 0.75
    the next cycle              L3  size x0.5  ceiling 0.75   (upgrades need
                                                               two confirmations)

Position size halved across the whole book, and the confidence ceiling cut from
1.00 to 0.75, by one empty response from one of twenty feeds -- including
`bing_news`, which supplies 91.6% of this bot's corpus (17,407 of 18,993 rows,
counted in the live store) and which has been seen answering 200 with 662 bytes
and no items. Before the fix an empty parse was recorded as a SUCCESS and cost
nothing at all. That was wrong. Costing half the book's size on the first
occurrence is also wrong, and it was never stated.

The evidence offered for the change was "no new DEGRADED or DEAD source from
this change" over two cycles of a Sunday dry run, which is not a measurement of
this at all.

The threshold is `sources.EMPTY_BODY_TOLERANCE`. Below it nothing is written
against health -- not a success, which is the original bug, and not a failure,
which is this one.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import EMPTY_BODY_TOLERANCE, SourceSpec, fetch_news, parse_rss
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry, Status

T0 = dt.datetime(2026, 9, 21, 14, 0, tzinfo=dt.UTC)

# What Bing answers when the query finds nothing: a well-formed feed with an
# empty channel.
EMPTY_CHANNEL = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<title>Tesla - Bing News</title><description>Search results</description>
</channel></rss>"""

FULL = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla recalls 12,000 vehicles</title>
<pubDate>Mon, 21 Sep 2026 13:45:00 GMT</pubDate>
<link>https://reuters.com/a</link><guid>a1</guid></item>
</channel></rss>"""

BING = SourceSpec("bing_news", "https://bing.test/news", parse_rss,
                  expected_gap_s=30600, min_interval_s=0.0)
OTHERS = 19


@pytest.fixture(autouse=True)
def _clean():
    from tbot.data.sources import _EMPTY_STREAK, _LAST_ITEMS, _PENDING

    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()
    yield
    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()


def _rig():
    """One feed under test plus nineteen that are answering perfectly."""
    registry = SourceRegistry()
    registry.register(BING.name, expected_gap_s=BING.expected_gap_s)
    for i in range(OTHERS):
        registry.register(f"feed_{i}", expected_gap_s=1800.0)
        registry.sources[f"feed_{i}"].record_success(T0, content_ts=T0)
    fetcher = Fetcher(registry=registry, max_retries=0)
    ladder = CapabilityLadder(registry=registry)
    return registry, fetcher, ladder


def _settle(ladder, at=T0, cycles=3):
    """Run the ladder until it has climbed to where the feeds put it."""
    level = None
    for c in range(cycles):
        level = ladder.evaluate(at + dt.timedelta(seconds=60 * c),
                                market_open=True)
    return level


@respx.mock
def test_one_empty_body_from_one_feed_does_not_halve_position_size():
    """The whole finding, at the level that decides what the bot buys."""
    _registry, fetcher, ladder = _rig()
    try:
        route = respx.get(BING.url)
        route.mock(return_value=httpx.Response(200, content=FULL))
        fetch_news(fetcher, [BING], now=T0, stage_deadline_s=5.0)
        assert _settle(ladder) is Level.L4_FULL, "the rig must start at the top"

        route.mock(return_value=httpx.Response(200, content=EMPTY_CHANNEL))
        fetch_news(fetcher, [BING], now=T0 + dt.timedelta(minutes=1),
                   stage_deadline_s=5.0)
        level = ladder.evaluate(T0 + dt.timedelta(minutes=1), market_open=True)

        assert level is Level.L4_FULL, (
            f"one empty body from one of twenty feeds dropped the ladder to "
            f"{level} -- size x{level.size_multiplier}, ceiling "
            f"{level.confidence_ceiling}. That is a change to what the bot "
            f"buys, introduced by a health fix")
        assert level.size_multiplier == 1.0
        assert level.confidence_ceiling == 1.0
    finally:
        fetcher.close()


@respx.mock
def test_an_empty_body_is_still_never_recorded_as_a_success():
    """Waiting is not forgiving. The original bug must not come back with it."""
    registry, fetcher, _ = _rig()
    try:
        respx.get(BING.url).mock(
            return_value=httpx.Response(200, content=EMPTY_CHANNEL))
        fetch_news(fetcher, [BING], now=T0, stage_deadline_s=5.0)
        health = registry.sources["bing_news"]
        assert health.last_success is None, (
            "an empty channel was recorded as a successful poll; that is the "
            "reading that let the source supplying 91% of this bot's news sit "
            "at HEALTHY while returning nothing")
        assert health.status(T0) is Status.UNKNOWN, (
            "nothing has been established about this feed, and UNKNOWN is the "
            "honest reading of that -- not HEALTHY")
    finally:
        fetcher.close()


@respx.mock
def test_a_feed_that_keeps_saying_nothing_is_condemned_on_the_third():
    """The tolerance is a delay, not an amnesty."""
    registry, fetcher, ladder = _rig()
    try:
        route = respx.get(BING.url)
        route.mock(return_value=httpx.Response(200, content=FULL))
        fetch_news(fetcher, [BING], now=T0, stage_deadline_s=5.0)
        assert _settle(ladder) is Level.L4_FULL

        route.mock(return_value=httpx.Response(200, content=EMPTY_CHANNEL))
        health = registry.sources["bing_news"]
        seen = []
        for minute in range(1, EMPTY_BODY_TOLERANCE + 1):
            at = T0 + dt.timedelta(minutes=minute)
            fetch_news(fetcher, [BING], now=at, stage_deadline_s=5.0)
            seen.append(health.consecutive_failures)
        assert seen == [0] * (EMPTY_BODY_TOLERANCE - 1) + [1], (
            f"failures after each of {EMPTY_BODY_TOLERANCE} empty bodies were "
            f"{seen}; the tolerance must delay the verdict and then deliver it")
        assert health.status(T0) is Status.DEGRADED
        assert "3 in a row" in health.detail
        level = ladder.evaluate(T0 + dt.timedelta(minutes=EMPTY_BODY_TOLERANCE),
                                market_open=True)
        assert level is Level.L3_REDUCED, (
            "a feed that has said nothing for three consecutive polls IS an "
            "impairment, and the ladder must say so")
    finally:
        fetcher.close()


@respx.mock
def test_one_readable_body_clears_the_streak():
    """Consecutive means consecutive. Two empties a day apart are not an outage."""
    registry, fetcher, _ = _rig()
    try:
        route = respx.get(BING.url)
        health = registry.sources["bing_news"]
        for minute in range(6):
            body = EMPTY_CHANNEL if minute % 2 == 0 else FULL
            route.mock(return_value=httpx.Response(200, content=body))
            fetch_news(fetcher, [BING], now=T0 + dt.timedelta(minutes=minute),
                       stage_deadline_s=5.0)
        assert health.consecutive_failures == 0, (
            "alternating empty and full bodies were counted as a run")
        assert health.status(T0) is Status.HEALTHY
    finally:
        fetcher.close()
