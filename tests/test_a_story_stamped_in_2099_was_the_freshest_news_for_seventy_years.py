"""A future-dated story scored as brand new until real time caught up with it.

Only `parse_nasdaq_halts` refused a timestamp in the future. Every other parser
accepted one: a pubDate of 2099 became the item's ``published_ts``, which
becomes the cluster's ``first_seen``, and `score_cluster` clamps age at zero --
so the recency term read ``D = 1.0`` for as long as the item stayed in the feed.
The same stamp went to `record_content` as the feed's newest content, which set
``last_content_ts`` in the future and switched the non-sparse staleness check
off: the feed read HEALTHY at +365 days.

Measured by the audit (BLIND-RUN-BCD-W2 DS-6), and nothing in the live store
contradicts the fix: at 2026-09-23T11:10Z, 0 of 65,182 ``news_item`` rows
carried a ``published_ts`` later than the wall clock, and a live pass over all
16 enabled feeds reachable at a 120 s floor found 0 items more than 120 s ahead.

A stamp the source could not have written yet is an unknown time, not the
newest one. It is read as ``None`` -- the same answer as a missing pubDate --
and never reaches the recency term or the feed's content age.
"""
import datetime as dt

import httpx
import pytest
import respx

import tbot.data.sources as sources
from tbot.data.fetch import Fetcher
from tbot.data.sources import SourceSpec, fetch_news, parse_rss
from tbot.ops.health import SourceRegistry, Status

T0 = dt.datetime(2026, 9, 20, 14, 0, tzinfo=dt.UTC)


def _feed(*stamps: str) -> bytes:
    items = "".join(
        f"<item><title>story {n}</title><pubDate>{stamp}</pubDate>"
        f"<link>https://example.org/{n}</link><guid>g{n}</guid></item>"
        for n, stamp in enumerate(stamps))
    return (f'<?xml version="1.0"?><rss version="2.0"><channel>{items}'
            f"</channel></rss>").encode()


SPEC = SourceSpec("cnbc", "https://cnbc.test/rss", parse_rss,
                  expected_gap_s=1_440, min_interval_s=0.0)


@pytest.fixture(autouse=True)
def _clean_stage(monkeypatch):
    from tbot.data.sources import _EMPTY_STREAK, _LAST_ITEMS, _PENDING

    # The horizon is the later of the stage's clock and the wall clock; pin the
    # wall clock to the stage's so the grace boundary below is exact.
    monkeypatch.setattr(sources, "_wall_clock", lambda: T0)
    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()
    yield
    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()


def _rig():
    registry = SourceRegistry()
    registry.register(SPEC.name, critical=False,
                      expected_gap_s=SPEC.expected_gap_s)
    return registry, Fetcher(registry=registry, max_retries=0)


@respx.mock
def test_a_story_stamped_in_2099_was_the_freshest_news_for_seventy_years():
    registry, fetcher = _rig()
    try:
        respx.get(SPEC.url).mock(return_value=httpx.Response(200, content=_feed(
            "Tue, 22 Sep 2099 10:00:00 GMT",
            "Sun, 20 Sep 2026 13:45:00 GMT")))
        items, _ = fetch_news(fetcher, [SPEC], now=T0)
        by_title = {i.title: i.published_ts for i in items}
        assert by_title["story 0"] is None, (
            "a 2099 pubDate reached the recency term as the newest story there is")
        assert by_title["story 1"] == dt.datetime(2026, 9, 20, 13, 45,
                                                  tzinfo=dt.UTC)
        health = registry.sources[SPEC.name]
        assert health.last_content_ts == dt.datetime(2026, 9, 20, 13, 45,
                                                     tzinfo=dt.UTC), (
            "the feed's content age was set seventy years in the future")
        assert health.status(T0 + dt.timedelta(days=365)) is Status.DEAD, (
            "a feed whose newest real item is a year old read HEALTHY because "
            "one stamp was in the future")
    finally:
        fetcher.close()


@respx.mock
def test_a_feed_whose_only_stamp_is_in_the_future_has_no_content_time():
    registry, fetcher = _rig()
    try:
        respx.get(SPEC.url).mock(return_value=httpx.Response(200, content=_feed(
            "Tue, 22 Sep 2099 10:00:00 GMT")))
        fetch_news(fetcher, [SPEC], now=T0)
        assert registry.sources[SPEC.name].last_content_ts is None
    finally:
        fetcher.close()


@respx.mock
def test_a_filtered_feed_does_not_take_its_content_time_from_the_future():
    """The body-level content time for `records_in` feeds obeys the same horizon."""
    from tbot.data.sources import parse_nasdaq_halts, records_in_feed

    halts = SourceSpec("nasdaq_halts", "https://halts.test/rss",
                       parse_nasdaq_halts, expected_gap_s=86_400, sparse=True,
                       min_interval_s=0.0, records_in=records_in_feed)
    registry = SourceRegistry()
    registry.register(halts.name, expected_gap_s=86_400, sparse=True)
    fetcher = Fetcher(registry=registry, max_retries=0)
    body = _feed("Tue, 22 Sep 2099 04:00:00 GMT",
                 "Fri, 18 Sep 2026 04:00:00 GMT")
    try:
        respx.get(halts.url).mock(return_value=httpx.Response(200, content=body))
        fetch_news(fetcher, [halts], now=T0)
        assert registry.sources[halts.name].last_content_ts == dt.datetime(
            2026, 9, 18, 4, 0, tzinfo=dt.UTC)
    finally:
        fetcher.close()


@respx.mock
def test_clock_skew_inside_the_grace_is_not_the_future():
    """The other direction: a publisher a minute ahead of us is not refused."""
    registry, fetcher = _rig()
    try:
        respx.get(SPEC.url).mock(return_value=httpx.Response(200, content=_feed(
            "Sun, 20 Sep 2026 14:01:00 GMT",        # 60 s ahead of the stage
            "Sun, 20 Sep 2026 13:59:00 GMT")))
        items, _ = fetch_news(fetcher, [SPEC], now=T0)
        stamps = sorted(i.published_ts for i in items)
        assert stamps == [dt.datetime(2026, 9, 20, 13, 59, tzinfo=dt.UTC),
                          dt.datetime(2026, 9, 20, 14, 1, tzinfo=dt.UTC)]
        assert registry.sources[SPEC.name].last_content_ts == dt.datetime(
            2026, 9, 20, 14, 1, tzinfo=dt.UTC)
    finally:
        fetcher.close()


@respx.mock
def test_a_stage_clock_behind_the_wall_does_not_refuse_what_just_arrived(monkeypatch):
    """A harvested straggler parses under its submitting stage's clock.

    The body can carry stories published after that instant, so the horizon is
    the later of the two clocks -- otherwise a slow poll would strip the
    timestamp off the freshest story it brought back.
    """
    monkeypatch.setattr(sources, "_wall_clock",
                        lambda: T0 + dt.timedelta(minutes=10))
    _, fetcher = _rig()
    try:
        respx.get(SPEC.url).mock(return_value=httpx.Response(200, content=_feed(
            "Sun, 20 Sep 2026 14:08:00 GMT")))
        items, _ = fetch_news(fetcher, [SPEC], now=T0)
        assert items[0].published_ts == dt.datetime(2026, 9, 20, 14, 8,
                                                     tzinfo=dt.UTC)
    finally:
        fetcher.close()
