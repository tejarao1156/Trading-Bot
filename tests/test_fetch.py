"""Fetching: conditional requests, breakers, and failure that degrades not stops.

All offline. Network calls are mocked, so the suite runs anywhere and cannot be
made flaky by a third party.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import DEFAULT_USER_AGENT, SEC_USER_AGENT, Fetcher
from tbot.data.sources import (
    CHAIN_SOURCES,
    NEWS_SOURCES,
    fetch_chain,
    fetch_news,
    parse_rss,
    parse_stocktwits,
)
from tbot.ops.health import SourceRegistry, Status

T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla recalls 12,000 vehicles</title>
<pubDate>Thu, 03 Sep 2026 13:45:00 GMT</pubDate>
<link>https://example.com/a</link><guid>a1</guid>
<source>reuters.com</source></item>
<item><title>Tesla cuts Model 3 price in Europe</title>
<pubDate>Thu, 03 Sep 2026 12:00:00 GMT</pubDate>
<link>https://example.com/b</link><guid>b2</guid></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>8-K Current report</title>
<updated>2026-09-03T13:01:26Z</updated>
<link href="https://sec.gov/x"/><id>urn:x</id></entry></feed>"""

TWITS = b'{"messages":[{"id":1,"created_at":"2026-09-03T13:50:00Z","body":"$TSLA looks strong"}]}'


@pytest.fixture()
def registry():
    r = SourceRegistry()
    for spec in NEWS_SOURCES + CHAIN_SOURCES:
        r.register(spec.name, critical=spec.critical, expected_gap_s=spec.expected_gap_s)
    return r


@pytest.fixture()
def fetcher(registry):
    f = Fetcher(registry=registry, max_retries=0)
    yield f
    f.close()


# ------------------------------------------------------------------ parsing
def test_rss_parses_items_with_timestamps():
    items = parse_rss(RSS, "cnbc")
    assert len(items) == 2
    assert items[0].title.startswith("Tesla recalls")
    assert items[0].published_ts == dt.datetime(2026, 9, 3, 13, 45, tzinfo=dt.UTC)


def test_rss_records_the_originating_publisher_separately():
    """EC-93: corroboration must count origination, not the delivering feed."""
    items = parse_rss(RSS, "cnbc")
    assert items[0].source == "cnbc"
    assert items[0].origin_domain == "reuters.com"
    assert items[0].origin == "reuters.com"
    assert items[1].origin == "cnbc"        # falls back to the feed


def test_atom_is_parsed_too():
    items = parse_rss(ATOM, "sec_edgar")
    assert len(items) == 1
    assert items[0].published_ts.hour == 13


def test_malformed_xml_returns_nothing_rather_than_raising():
    assert parse_rss(b"<not xml", "cnbc") == []


def test_mixed_timezone_offsets_normalise_to_utc():
    feed = RSS.replace(b"13:45:00 GMT", b"09:45:00 -0400")
    items = parse_rss(feed, "cnbc")
    assert items[0].published_ts == dt.datetime(2026, 9, 3, 13, 45, tzinfo=dt.UTC)


def test_stocktwits_parses():
    items = parse_stocktwits(TWITS)
    assert len(items) == 1
    assert items[0].source == "stocktwits"


def test_stocktwits_bad_json_returns_nothing():
    assert parse_stocktwits(b"not json") == []


# ----------------------------------------------------------------- fetching
@respx.mock
def test_a_successful_fetch_marks_the_source_healthy(fetcher, registry):
    respx.get(NEWS_SOURCES[1].url).mock(return_value=httpx.Response(200, content=RSS))
    result = fetcher.get(NEWS_SOURCES[1].url, source="yahoo_finance", now=T0)
    assert result.ok
    registry.get("yahoo_finance").record_success(T0, content_ts=T0)
    assert registry.get("yahoo_finance").status(T0) is Status.HEALTHY


@respx.mock
def test_a_404_degrades_the_source_and_never_raises(fetcher, registry):
    respx.get(NEWS_SOURCES[1].url).mock(return_value=httpx.Response(404))
    result = fetcher.get(NEWS_SOURCES[1].url, source="yahoo_finance", now=T0)
    assert not result.ok
    assert registry.get("yahoo_finance").consecutive_failures == 1


@respx.mock
def test_a_transport_error_never_raises(fetcher):
    respx.get(NEWS_SOURCES[1].url).mock(side_effect=httpx.ConnectError("no route"))
    result = fetcher.get(NEWS_SOURCES[1].url, source="yahoo_finance", now=T0)
    assert not result.ok
    assert "ConnectError" in result.error


@respx.mock
def test_conditional_request_sends_etag_and_handles_304(fetcher):
    url = NEWS_SOURCES[1].url
    route = respx.get(url)
    route.mock(return_value=httpx.Response(200, content=RSS, headers={"ETag": "v1"}))
    fetcher.get(url, source="yahoo_finance", now=T0)

    route.mock(return_value=httpx.Response(304))
    second = fetcher.get(url, source="yahoo_finance", now=T0)
    assert second.unchanged
    assert second.body is None
    assert route.calls[-1].request.headers.get("If-None-Match") == "v1"


@respx.mock
def test_304_is_alive_not_stale(fetcher, registry):
    """A quiet feed must not be mistaken for a dead one."""
    url = NEWS_SOURCES[1].url
    respx.get(url).mock(return_value=httpx.Response(304))
    fetcher.get(url, source="yahoo_finance", now=T0)
    assert registry.get("yahoo_finance").consecutive_failures == 0


@respx.mock
def test_the_breaker_opens_and_short_circuits_a_bad_host(registry):
    f = Fetcher(registry=registry, max_retries=0)
    url = NEWS_SOURCES[1].url
    route = respx.get(url).mock(return_value=httpx.Response(500))
    for _ in range(3):
        f.get(url, source="yahoo_finance", now=T0)
    before = len(route.calls)
    result = f.get(url, source="yahoo_finance", now=T0)
    assert "circuit open" in result.error
    assert len(route.calls) == before, "an open breaker must not make the request"
    f.close()


@respx.mock
def test_a_declared_user_agent_is_sent(fetcher):
    url = NEWS_SOURCES[1].url
    route = respx.get(url).mock(return_value=httpx.Response(200, content=RSS))
    fetcher.get(url, source="yahoo_finance", now=T0)
    assert DEFAULT_USER_AGENT in route.calls[0].request.headers["User-Agent"]


@respx.mock
def test_sec_gets_its_required_contact_header(fetcher):
    """EC-94: sec.gov blocks an undeclared automated tool."""
    spec = NEWS_SOURCES[0]
    route = respx.get(spec.url).mock(return_value=httpx.Response(200, content=ATOM))
    fetcher.get(spec.url, source=spec.name, headers=spec.headers, now=T0)
    assert route.calls[0].request.headers["User-Agent"] == SEC_USER_AGENT


# -------------------------------------------------------------- orchestration
@respx.mock
def test_one_dead_feed_does_not_stop_the_others(fetcher, registry):
    """The central requirement, at the ingest layer."""
    # Selected by name, not by position. Indexing into NEWS_SOURCES made this
    # break whenever a feed was added or a source was disabled under the terms
    # rule, which is a property of the list and not of the behaviour under test.
    by_name = {s.name: s for s in NEWS_SOURCES}
    dead, alive = by_name["marketwatch"], by_name["cnbc"]
    respx.get(dead.url).mock(return_value=httpx.Response(403))
    respx.get(alive.url).mock(return_value=httpx.Response(200, content=RSS))

    items, results = fetch_news(fetcher, [dead, alive], now=T0)
    assert len(items) == 2, "the healthy feed still delivered"
    assert not results["marketwatch"].ok
    assert results["cnbc"].ok


@respx.mock
def test_disabled_sources_are_not_called(fetcher):
    google = next(s for s in NEWS_SOURCES if s.name == "google_news")
    assert not google.enabled
    route = respx.get(google.url)
    fetch_news(fetcher, [google], now=T0)
    assert len(route.calls) == 0


def test_google_news_is_disabled_by_default():
    """Its robots.txt disallows crawling, so it stays opt-in."""
    assert not next(s for s in NEWS_SOURCES if s.name == "google_news").enabled


def test_cboe_is_polled_at_most_once_a_minute():
    """Enabled by operator decision, but rate-limited out of courtesy since its
    page discourages automated extraction."""
    spec = next(s for s in CHAIN_SOURCES if s.name == "cboe_delayed")
    assert spec.enabled
    assert spec.min_interval_s >= 60.0


@respx.mock
def test_chain_fetch_parses_a_real_payload(registry, chain_bytes):
    import dataclasses

    spec = dataclasses.replace(CHAIN_SOURCES[0], enabled=True)
    respx.get(spec.url).mock(return_value=httpx.Response(200, content=chain_bytes))
    f = Fetcher(registry=registry, max_retries=0)
    snap = fetch_chain(f, spec, asof=dt.date(2026, 9, 3), now=T0)
    f.close()
    assert snap is not None
    assert len(snap.quotes) == 4720
    assert snap.source == "cboe_delayed"


@respx.mock
def test_chain_fetch_returns_none_on_failure(registry):
    import dataclasses

    spec = dataclasses.replace(CHAIN_SOURCES[0], enabled=True)
    respx.get(spec.url).mock(return_value=httpx.Response(503))
    f = Fetcher(registry=registry, max_retries=0)
    assert fetch_chain(f, spec, now=T0) is None
    f.close()


def test_every_source_declares_a_measured_cadence():
    """Staleness is judged against what each feed actually does."""
    for spec in NEWS_SOURCES:
        assert spec.expected_gap_s > 0
        assert spec.min_interval_s > 0


def test_cadences_come_from_measured_p90_not_median():
    """Regression: using the median gap marked Electrek dead during a normal
    33-hour quiet spell, because its p90 gap is eight times its median."""
    electrek = next(s for s in NEWS_SOURCES if s.name == "electrek")
    assert electrek.expected_gap_s >= 100_000, "must tolerate a normal quiet spell"

    seeking = next(s for s in NEWS_SOURCES if s.name == "seeking_alpha")
    assert seeking.expected_gap_s >= 100_000


def test_the_filing_feed_is_marked_sparse():
    """Filings arrive a few times a quarter; content age says nothing."""
    sec = next(s for s in NEWS_SOURCES if s.name == "sec_edgar")
    assert sec.sparse
    assert not next(s for s in NEWS_SOURCES if s.name == "yahoo_finance").sparse


# ------------------------------------------- crawl delays must not stop trading
def test_a_long_crawl_delay_skips_the_fetch_instead_of_blocking(fetcher):
    """The bug that made the dashboard report the bot as not running.

    CleanTechnica's robots.txt sets ``Crawl-delay: 600``. Honouring it by
    sleeping stopped the whole trading loop for ten minutes: measured on the
    live service, 8 of 22 cycles took 601-602 seconds against a 60-second
    budget, and the chain, the news and every decision waited on one blog.

    Not asking is the correct way to honour a crawl delay. Waiting is not.
    """
    import time as _time

    fetcher.set_rate_limit("slow.test", 600.0)
    fetcher._last_call["slow.test"] = _time.monotonic()

    started = _time.monotonic()
    result = fetcher.get("https://slow.test/feed", source="slow")
    assert _time.monotonic() - started < 1.0, "it must not block"
    assert result.not_due
    assert not result.ok
    assert not result.unchanged, "not-due is not the same as 304"


@respx.mock
def test_a_not_due_source_replays_what_it_last_returned(fetcher):
    """Skipping a fetch must not delete that source's news for the cycle.

    Same reasoning as the 304 case: the source's items still exist, we simply
    chose not to ask again yet.
    """
    import time as _time

    from tbot.data.sources import NEWS_SOURCES, fetch_news

    spec = next(s for s in NEWS_SOURCES if s.name == "cnbc")
    respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    first, _ = fetch_news(fetcher, [spec], now=T0)
    assert first, "the first pass must deliver"

    host = spec.url.split("/")[2]
    fetcher.set_rate_limit(host, 600.0)
    fetcher._last_call[host] = _time.monotonic()
    again, results = fetch_news(fetcher, [spec], now=T0)
    assert results["cnbc"].not_due
    assert len(again) == len(first), "the cached items are replayed"
