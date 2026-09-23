"""A halt feed judged on its body for failure was judged on its filter for use.

`SourceSpec.records_in` exists so a market-wide feed is judged on what the
BODY carried, not on what survived this bot's TSLA filter -- and `_poll_one`
did that for the failure half. The success half then called
``record_content(max(published_ts of the FILTERED parse))``, which is ``None``
on every poll Tesla was not halted, and `Fetcher.record_content` reads a
``None`` content time as ``usable=False``. So every good poll of a working feed
added one to ``consecutive_unusable``.

Measured live, read-only, from ``GET /api/health`` (BLIND-RUN-BCD-W2 DS-11):
``nasdaq_halts`` healthy, ``consecutive_unusable`` 458, and a
``staleness_basis`` of "no content has been read from this source yet" -- about
a feed that had been read 458 times. Status survived only because the spec is
``sparse=True``; the counter was already wrong on the page, and flipping that
flag would have put the ladder at L3 inside three polls.

The body's own newest record is the content time for these feeds: the newest
thing the source published, whether or not it was ours.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import (
    EMPTY_BODY_TOLERANCE,
    SourceSpec,
    fetch_news,
    parse_nasdaq_halts,
    records_in_feed,
)
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 9, 20, 14, 0, tzinfo=dt.UTC)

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

NOT_A_FEED = b"<html><head><title>Page Not Available</title></head></html>"

HALTS = SourceSpec("nasdaq_halts", "https://halts.test/rss",
                   parse_nasdaq_halts, expected_gap_s=86_400, sparse=True,
                   min_interval_s=0.0, records_in=records_in_feed)


@pytest.fixture(autouse=True)
def _clean_stage():
    from tbot.data.sources import _EMPTY_STREAK, _LAST_ITEMS, _PENDING

    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()
    yield
    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()


def _rig():
    registry = SourceRegistry()
    registry.register(HALTS.name, critical=False,
                      expected_gap_s=HALTS.expected_gap_s, sparse=True)
    return registry, Fetcher(registry=registry, max_retries=0)


def _stages(fetcher, n):
    for minute in range(n):
        fetch_news(fetcher, [HALTS], now=T0 + dt.timedelta(minutes=minute))


@respx.mock
def test_a_working_halt_feed_was_recorded_unusable_on_every_poll():
    registry, fetcher = _rig()
    try:
        respx.get(HALTS.url).mock(
            return_value=httpx.Response(200, content=HALTS_NO_TSLA))
        _stages(fetcher, 5)
        health = registry.sources[HALTS.name]
        assert health.consecutive_unusable == 0, (
            f"five good polls of a working market-wide feed were recorded as "
            f"{health.consecutive_unusable} unusable answers")
        assert health.consecutive_failures == 0
        assert health.last_content_ts == dt.datetime(2026, 9, 18, 4, 0,
                                                     tzinfo=dt.UTC), (
            "the feed's own newest record is the content it published")
        assert "no content has been read" not in health.staleness_basis(T0)
    finally:
        fetcher.close()


@respx.mock
def test_a_halt_feed_that_carries_nothing_is_still_a_failure():
    """The other direction: the body, not the filter, still decides failure."""
    registry, fetcher = _rig()
    try:
        respx.get(HALTS.url).mock(
            return_value=httpx.Response(200, content=NOT_A_FEED))
        _stages(fetcher, EMPTY_BODY_TOLERANCE)
        health = registry.sources[HALTS.name]
        assert health.last_success is None
        assert health.consecutive_failures == 1
    finally:
        fetcher.close()
