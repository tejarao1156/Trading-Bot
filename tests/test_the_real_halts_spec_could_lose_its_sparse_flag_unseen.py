"""The real nasdaq_halts spec's sparse flag has no test pinning it.

BLIND-RUN-REST3 ops-time-config#19: every existing nasdaq_halts test --
``test_a_working_halt_feed_was_recorded_unusable_on_every_poll``,
``test_a_halt_nasdaq_had_dropped_was_replayed_until_restart``,
``test_a_story_stamped_in_2099_was_the_freshest_news_for_seventy_years``,
``test_a_two_hundred_with_no_items_read_as_healthy`` -- builds its own
``SourceSpec("nasdaq_halts", ..., sparse=True)`` by hand and drives
``SourceRegistry.register(..., sparse=True)`` from that hand-built copy. None
of them ever look at the object ``NEWS_SOURCES`` actually hands the poller in
``src/tbot/data/sources.py``. Someone editing the real entry -- fixing a typo
in its URL, reordering its keyword arguments, dropping ``sparse=True`` while
touching the note above it -- would see every one of those tests stay green,
because each carries its own correct flag regardless of what production says.

``sparse=True`` is not cosmetic. ``health.py``'s ``SourceHealth.status``
skips the "body parsed into nothing usable" counter (``consecutive_unusable
>= unusable_limit``) only inside its ``if not self.sparse:`` branch. Every
poll of ``nasdaq_halts`` is a poll of a market-wide feed filtered down to one
ticker, so an unusable-content reading is the ordinary case, not an outage --
``records_in``/``_newest_in_feed`` shield most such polls today, but a body
whose halt items carry no parseable pubDate (malformed feed, a future-dated
stamp `_refuse_future_stamps` throws out) still lands on this counter, and
``sparse=True`` is what stops three of those from degrading the source and
capping the whole capability ladder at L3_REDUCED (half size, 0.75
confidence ceiling) for a feed that answered every request correctly.

This test reads the live ``SourceSpec`` out of ``NEWS_SOURCES`` by name, so a
regression in the real entry's ``sparse`` flag -- not a hand-built stand-in's
-- is what it exercises, both directly (the flag itself) and behaviourally
(what the flag actually buys a source that keeps answering with content the
TSLA filter cannot use).
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import NEWS_SOURCES, fetch_news
from tbot.ops.health import SourceHealth, SourceRegistry, Status

T0 = dt.datetime(2026, 9, 20, 14, 0, tzinfo=dt.UTC)

# A real nasdaqtrader.com halt body carrying one halt that is not TSLA: the
# body is readable (records_in > 0) and the TSLA-only parse yields nothing --
# the ordinary shape of a poll of this feed.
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


@pytest.fixture(autouse=True)
def _clean_stage():
    from tbot.data.sources import _EMPTY_STREAK, _LAST_ITEMS, _PENDING

    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()
    yield
    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()


def _real_halts_spec():
    """The actual object NEWS_SOURCES serves for nasdaq_halts, never a copy."""
    for spec in NEWS_SOURCES:
        if spec.name == "nasdaq_halts":
            return spec
    raise AssertionError(
        "nasdaq_halts is no longer registered in NEWS_SOURCES; the tier-one "
        "halt route this test protects has been removed or renamed")


def _rig(spec):
    registry = SourceRegistry()
    registry.register(spec.name, critical=spec.critical,
                      expected_gap_s=spec.expected_gap_s, sparse=spec.sparse)
    return registry, Fetcher(registry=registry, max_retries=0)


def _stages(fetcher, spec, n):
    for minute in range(n):
        fetch_news(fetcher, [spec], now=T0 + dt.timedelta(minutes=minute))


def test_the_real_halts_spec_could_lose_its_sparse_flag_unseen():
    spec = _real_halts_spec()
    assert spec.sparse is True, (
        "the real nasdaq_halts SourceSpec in NEWS_SOURCES no longer sets "
        "sparse=True; a market-wide feed with no Tesla halts would now be "
        "judged on content it was never supposed to carry")

    # Direct behavioural pin, built from the REAL spec's own attributes (not
    # a hand-picked True): three answering-but-unusable polls, the exact
    # shape `consecutive_unusable` exists to count, must not degrade this
    # source because the real entry says it is sparse.
    health = SourceHealth(name=spec.name, expected_gap_s=spec.expected_gap_s,
                          sparse=spec.sparse)
    now = T0
    for _ in range(3):
        health.record_success(now, content_ts=None, usable=False)
        now += dt.timedelta(minutes=1)
    assert health.consecutive_unusable == 3
    status = health.status(now)
    assert status == Status.HEALTHY, (
        f"three answering-but-unusable polls of nasdaq_halts reported "
        f"{status!r} instead of healthy; the real spec's sparse flag no "
        f"longer protects a market-wide feed from being judged on what the "
        f"TSLA filter kept rather than on whether it answered")


@respx.mock
def test_a_real_nasdaq_halts_poll_with_no_tsla_halts_stays_healthy():
    """End to end, through fetch_news, with the spec NEWS_SOURCES serves.

    A companion to the direct pin above: this drives the actual poller with
    the real spec object, a real (non-TSLA) halt body, and confirms the
    ordinary case -- most polls of this market-wide feed -- reads healthy
    too, not only the synthetic worst case.
    """
    spec = _real_halts_spec()
    registry, fetcher = _rig(spec)
    try:
        respx.get(spec.url).mock(
            return_value=httpx.Response(200, content=HALTS_NO_TSLA))
        _stages(fetcher, spec, 5)
        health = registry.sources[spec.name]
        status = health.status(T0 + dt.timedelta(minutes=5))
        assert status == Status.HEALTHY, (
            f"a working, market-wide halt feed with no Tesla halts reported "
            f"{status!r} instead of healthy")
    finally:
        fetcher.close()
