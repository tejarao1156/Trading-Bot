"""The failure mode that looks fine: a feed answering 200 and saying nothing.

`_poll_one` read a body, parsed it, and called ``record_content`` whatever came
out. An empty parse therefore wrote a **success**: ``last_success`` fresh,
``consecutive_failures`` back to zero, ``last_content_ts`` untouched. Every
branch of `SourceHealth.status` then returns HEALTHY, because the only thing
that can contradict a fresh success is a content timestamp, and an empty parse
never writes one.

That matters here more than anywhere else in the source list. ``bing_news``
supplied 16,627 of the 18,201 news items in the live store on 2026-09-20 --
**91.4%** of everything this bot has ever read -- and the whole of its health
check was "the request did not fail".

CLAUDE.md has said *"a 200 response is not health"* since the day two feeds
were found serving year-old XML. Nothing in the news stage implemented it.

The second half of this file is the exception that makes the rule safe. A feed
this bot filters hard returns nothing on nearly every poll while working
perfectly, and judging *that* on the parser's output would mark it failed on
every cycle Tesla was not halted -- which is all of them. Those feeds declare
`SourceSpec.records_in` and are judged on what the body carried instead.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import (
    SourceSpec,
    fetch_news,
    parse_nasdaq_halts,
    parse_rss,
    records_in_feed,
)
from tbot.ops.health import SourceRegistry, Status

T0 = dt.datetime(2026, 9, 20, 14, 0, tzinfo=dt.UTC)

FULL = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla recalls 12,000 vehicles</title>
<pubDate>Sun, 20 Sep 2026 13:45:00 GMT</pubDate>
<link>https://reuters.com/a</link><guid>a1</guid></item>
</channel></rss>"""

# What Bing answers when the query finds nothing: a well-formed feed with an
# empty channel. Measured 2026-09-20 at 971 bytes for `q=Tesla+OR+TSLA`.
EMPTY_CHANNEL = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<title>Tesla - Bing News</title><description>Search results</description>
</channel></rss>"""

# A market-wide halt feed in perfect health, carrying nobody's halt but ours.
HALTS_NO_TSLA = (
    b'<?xml version="1.0"?>'
    b'<rss version="2.0" xmlns:ndaq="http://www.nasdaqtrader.com/"><channel>'
    b"<item><title>UZX</title>"
    b"<pubDate>Fri, 18 Sep 2026 04:00:00 GMT</pubDate>"
    b"<ndaq:HaltDate>09/18/2026</ndaq:HaltDate>"
    b"<ndaq:HaltTime>19:50:00.000</ndaq:HaltTime>"
    b"<ndaq:IssueSymbol>UZX</ndaq:IssueSymbol>"
    b"<ndaq:IssueName>Linkage Global Inc</ndaq:IssueName>"
    b"<ndaq:Market>NASDAQ</ndaq:Market><ndaq:ReasonCode>T1</ndaq:ReasonCode>"
    b"</item></channel></rss>")

# The one that could not be reproduced: HTTP 200, 212 bytes, not a feed.
NOT_A_FEED = b"<html><head><title>Page Not Available</title></head></html>"


@pytest.fixture(autouse=True)
def _empty_replay_cache():
    from tbot.data.sources import _LAST_ITEMS, _PENDING

    _LAST_ITEMS.clear()
    _PENDING.clear()
    yield
    _LAST_ITEMS.clear()
    _PENDING.clear()


def _rig(spec):
    registry = SourceRegistry()
    registry.register(spec.name, critical=spec.critical,
                      expected_gap_s=spec.expected_gap_s, sparse=spec.sparse)
    return registry, Fetcher(registry=registry, max_retries=0)


BING = SourceSpec("bing_news", "https://bing.test/news", parse_rss,
                  expected_gap_s=30600, min_interval_s=0.0)
HALTS = SourceSpec("nasdaq_halts", "https://halts.test/rss",
                   parse_nasdaq_halts, expected_gap_s=86_400, sparse=True,
                   min_interval_s=0.0, records_in=records_in_feed)


@respx.mock
def test_a_two_hundred_with_no_items_is_not_recorded_as_healthy():
    registry, fetcher = _rig(BING)
    try:
        respx.get(BING.url).mock(
            return_value=httpx.Response(200, content=EMPTY_CHANNEL))
        fetch_news(fetcher, [BING], now=T0, stage_deadline_s=5.0)
        health = registry.sources["bing_news"]
        assert health.consecutive_failures == 1, (
            "an empty channel was recorded as a successful poll")
        assert health.status(T0) is not Status.HEALTHY, (
            "the source supplying 91% of this bot's news read HEALTHY while "
            "returning nothing")
        assert "no readable records" in health.detail
    finally:
        fetcher.close()


@respx.mock
def test_a_feed_that_keeps_saying_nothing_eventually_reads_dead():
    registry, fetcher = _rig(BING)
    try:
        respx.get(BING.url).mock(
            return_value=httpx.Response(200, content=EMPTY_CHANNEL))
        for minute in range(3):
            fetch_news(fetcher, [BING],
                       now=T0 + dt.timedelta(minutes=minute),
                       stage_deadline_s=5.0)
        assert registry.sources["bing_news"].status(T0) is Status.DEAD
    finally:
        fetcher.close()


@respx.mock
def test_an_empty_answer_still_replays_what_the_feed_last_said():
    """Absent is not empty, and the failure does not take the news with it."""
    registry, fetcher = _rig(BING)
    try:
        route = respx.get(BING.url)
        route.mock(return_value=httpx.Response(200, content=FULL))
        items, _ = fetch_news(fetcher, [BING], now=T0, stage_deadline_s=5.0)
        assert len(items) == 1
        assert registry.sources["bing_news"].status(T0) is Status.HEALTHY

        route.mock(return_value=httpx.Response(200, content=EMPTY_CHANNEL))
        items, _ = fetch_news(fetcher, [BING],
                              now=T0 + dt.timedelta(minutes=1),
                              stage_deadline_s=5.0)
        assert len(items) == 1, (
            "the last real parse must still be replayed; a health verdict is "
            "not a reason to drop a feed's news")
        assert registry.sources["bing_news"].consecutive_failures == 1
    finally:
        fetcher.close()


@respx.mock
def test_a_working_market_wide_feed_is_not_failed_by_its_own_filter():
    """`records_in` is the exception, and it is the whole reason it exists."""
    registry, fetcher = _rig(HALTS)
    try:
        respx.get(HALTS.url).mock(
            return_value=httpx.Response(200, content=HALTS_NO_TSLA))
        items, _ = fetch_news(fetcher, [HALTS], now=T0, stage_deadline_s=5.0)
        assert items == [], "no Tesla halt, so nothing for the news list"
        health = registry.sources["nasdaq_halts"]
        assert health.consecutive_failures == 0, (
            "a healthy market-wide feed was failed for carrying somebody "
            "else's halt, which is every day")
        assert health.status(T0) is Status.HEALTHY
    finally:
        fetcher.close()


@respx.mock
def test_a_body_that_is_not_a_feed_at_all_still_fails_that_source():
    """The case `records_in` must not hide: 200 with 212 bytes of HTML."""
    registry, fetcher = _rig(HALTS)
    try:
        respx.get(HALTS.url).mock(
            return_value=httpx.Response(200, content=NOT_A_FEED))
        fetch_news(fetcher, [HALTS], now=T0, stage_deadline_s=5.0)
        health = registry.sources["nasdaq_halts"]
        assert health.consecutive_failures == 1, (
            "an exempted source must still be failed when the body carries no "
            "records at all")
        assert health.status(T0) is not Status.HEALTHY
    finally:
        fetcher.close()
