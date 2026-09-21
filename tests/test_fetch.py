"""Fetching: conditional requests, breakers, and failure that degrades not stops.

All offline. Network calls are mocked, so the suite runs anywhere and cannot be
made flaky by a third party.
"""
import dataclasses
import datetime as dt
import logging

import httpx
import pytest
import respx

from tbot.data.chain import parse_cboe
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

# One Nasdaq option-chain row, shaped exactly like the live response: the whole
# book sits under data.table.rows, the underlying price is only in the prose of
# ``lastTrade``, and there is no top-level ``timestamp`` at all. The Cboe file
# has the opposite shape, which is why one parser cannot read the other.
NASDAQ_CHAIN = (
    b'{"data":{"symbol":"TSLA",'
    b'"lastTrade":"TSLA $356.29 -1.11 (-0.31%) AS OF Sep 3, 2026 4:00 PM ET",'
    b'"table":{"rows":[{"strike":"350.00","expiryDate":"Sep 11",'
    b'"c_Bid":"12.10","c_Ask":"12.40","c_Last":"12.25","c_Volume":"1,204",'
    b'"c_Openinterest":"3,880","p_Bid":"5.60","p_Ask":"5.85","p_Last":"5.70",'
    b'"p_Volume":"--","p_Openinterest":"2,140"}]}},"status":{"rCode":200}}'
)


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


@pytest.fixture(autouse=True)
def _empty_replay_cache():
    """Start every test with no replayed news.

    `_LAST_ITEMS` is process-global by design -- one bot, one memory of what
    each feed last said -- and that is right in production and wrong in a suite,
    where another test's live fetch leaks into this one. Found the moment a
    failed fetch began replaying instead of dropping: with real MarketWatch
    items left in the cache by an earlier test, a feed mocked to 403 here
    "delivered" ten stories.
    """
    from tbot.data.sources import _LAST_ITEMS, _PENDING

    _LAST_ITEMS.clear()
    _PENDING.clear()
    yield
    _LAST_ITEMS.clear()
    _PENDING.clear()


# ------------------------------------------------------------------ parsing
def test_rss_parses_items_with_timestamps():
    items = parse_rss(RSS, "cnbc")
    assert len(items) == 2
    assert items[0].title.startswith("Tesla recalls")
    assert items[0].published_ts == dt.datetime(2026, 9, 3, 13, 45, tzinfo=dt.UTC)


def test_rss_records_the_originating_publisher_separately():
    """EC-93: corroboration must count origination, not the delivering feed.

    The last assertion used to read ``items[1].origin == "cnbc"  # falls back to
    the feed``, and that encoded the defect rather than guarding against it: it
    passed only because the fixture hand-writes a ``<source>`` element that no
    live feed emits, so the one item without one silently became its carrier.
    Replaced 2026-09-09 with the link's publisher, which is what corroboration
    has to count.
    """
    items = parse_rss(RSS, "cnbc")
    assert items[0].source == "cnbc"
    assert items[0].origin_domain == "reuters.com"
    assert items[0].origin == "reuters.com"
    assert items[1].origin == "example.com"     # from the link, not the feed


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
    assert route.calls[-1].request.headers.get("If-None-Match") == "v1"
    # This asserted `body is None`, which was the defect written down as an
    # expectation. The conditional request asked "has it changed?" and the
    # server said "no" -- about content we already hold. See
    # test_a_304_replays_the_body_it_says_is_unchanged.
    assert second.body == RSS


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


# The fixture is a Cboe capture, so the spec is chosen by name. Indexing into
# CHAIN_SOURCES picked yahoo_chain and only passed because fetch_chain called
# parse_cboe on whatever it was given, which is the defect below.
CBOE = next(s for s in CHAIN_SOURCES if s.name == "cboe_delayed")
# `nasdaq_chain` is disabled by default under the terms rule
# (api.nasdaq.com/robots.txt is User-agent: * / Disallow: /), and
# `fetch_chain` returns None for a disabled spec before it reaches the
# dispatch this test is about. Armed here deliberately: the subject is
# parser dispatch, not policy, and the policy has its own test in
# test_a_source_that_answers_is_not_a_source_we_are_permitted_to_call.py.
NASDAQ = dataclasses.replace(
    next(s for s in CHAIN_SOURCES if s.name == "nasdaq_chain"), enabled=True)


@respx.mock
def test_chain_fetch_parses_a_real_payload(registry, chain_bytes):
    respx.get(CBOE.url).mock(return_value=httpx.Response(200, content=chain_bytes))
    f = Fetcher(registry=registry, max_retries=0)
    snap = fetch_chain(f, CBOE, asof=dt.date(2026, 9, 3), now=T0)
    f.close()
    assert snap is not None
    assert len(snap.quotes) == 4720
    assert snap.source == "cboe_delayed"


@respx.mock
def test_chain_fetch_returns_none_on_failure(registry):
    respx.get(CBOE.url).mock(return_value=httpx.Response(503))
    f = Fetcher(registry=registry, max_retries=0)
    assert fetch_chain(f, CBOE, now=T0) is None
    f.close()


def test_the_cboe_parser_cannot_read_a_nasdaq_body():
    """Why dispatch matters: the two files share no shape at all.

    Cboe keys the snapshot time off a top-level ``timestamp`` and Nasdaq has no
    such field, so handing one to the other is not a degraded parse, it is a
    KeyError inside the fetch stage of a cycle.
    """
    with pytest.raises(KeyError):
        parse_cboe(NASDAQ_CHAIN, ingest_ts=T0, asof=dt.date(2026, 9, 3))


@respx.mock
def test_a_nasdaq_spec_is_never_handed_to_the_cboe_parser(registry, caplog):
    """The mistake: fetch_chain ignored spec.parser and always called parse_cboe.

    ``nasdaq_chain`` carries ``parser="nasdaq_chain"`` as a string that nothing
    ever dispatched on, and app.py's fallback walks every enabled chain spec in
    turn. So the first time Cboe failed, Nasdaq's JSON went to the Cboe parser
    and the cycle got a KeyError instead of a snapshot — from the source that
    exists precisely so Cboe is not a single point of failure.

    ``parse_nasdaq`` needs a spot price, which fetch_chain has no way to obtain;
    Nasdaq publishes none with the chain and a guessed one mis-solves every
    implied volatility in the book. So the honest answer is None with a reason,
    and the caller falls through to NasdaqChainClient, which does have the spot.
    """
    route = respx.get(NASDAQ.url).mock(
        return_value=httpx.Response(200, content=NASDAQ_CHAIN))
    f = Fetcher(registry=registry, max_retries=0)
    with caplog.at_level(logging.WARNING, logger="tbot.data.sources"):
        snap = fetch_chain(f, NASDAQ, asof=dt.date(2026, 9, 3), now=T0)
    f.close()

    assert snap is None
    assert "nasdaq_chain" in caplog.text, "a source that produces nothing must say why"
    assert len(route.calls) == 0, (
        "no point spending a request, and a slot in the host's crawl budget, on a "
        "body this function cannot parse"
    )


@respx.mock
def test_a_source_that_never_produced_a_snapshot_is_not_marked_healthy(registry):
    """Health is a snapshot delivered, not a spec skipped.

    Recording a success for a source this function deliberately does not fetch
    would put a green light on the health panel next to a chain the bot has
    never once received.
    """
    respx.get(NASDAQ.url).mock(return_value=httpx.Response(200, content=NASDAQ_CHAIN))
    f = Fetcher(registry=registry, max_retries=0)
    assert fetch_chain(f, NASDAQ, now=T0) is None
    f.close()
    assert registry.get("nasdaq_chain").last_success is None


def test_every_chain_source_names_its_parser():
    """``parser=None`` on a chain spec is how the dispatch bug hid.

    A spec that declares nothing looks identical to one whose parser is the
    default, so the wrong default was invisible.
    """
    for spec in CHAIN_SOURCES:
        assert isinstance(spec.parser, str) and spec.parser, spec.name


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


def test_pr_newswire_keeps_the_bare_url_because_the_redirect_target_is_dead():
    """The trap: about a third of requests 301 to a URL that always 404s.

    Measured 2026-09-08 over 54 requests from one client, unchanged user agent:
    36 returned the feed and 18 answered 301 to the same path with a trailing
    slash. That target was then requested 16 times and returned 404 every time.
    Cloudflare fronts the host and only some origins redirect, so the split is
    per-request rather than per-client.

    The obvious repair is to follow the redirect once and adopt the URL it
    names, which would take a wire that works two thirds of the time and break
    it completely. The feed itself is healthy: 20 items, all timestamped, newest
    seven minutes old, p90 inter-item gap 960s against the 1800s declared here.
    """
    prn = next(s for s in NEWS_SOURCES if s.name == "pr_newswire")
    assert prn.enabled, "a wire that answers two requests in three is not a dead feed"
    assert not prn.url.endswith("/"), "the trailing-slash form 404s, 16 times out of 16"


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


# ------------------------------------------------ 304 on the chain path
@respx.mock
def test_a_304_replays_the_body_it_says_is_unchanged(fetcher):
    """"Unchanged" is not "empty", and the chain path had never learned that.

    Measured live against Cboe: the first request returned 200 with 2,110,257
    bytes and every request after it returned 304 with nothing. `ok` was False
    for those, so no snapshot was produced, the router recorded "failed (no
    data)", and the source registry recorded a failure -- for a feed that had
    answered correctly and promptly every time.

    The consequence was worse than a mislabelled health row. Cboe is the only
    chain source that works without a bootstrap spot, so on every cached cycle
    the bot's most reliable chain simply vanished.
    """
    url = NEWS_SOURCES[1].url
    route = respx.get(url)
    route.mock(return_value=httpx.Response(200, content=RSS,
                                           headers={"ETag": "v1"}))
    assert fetcher.get(url, source="yahoo_finance", now=T0).body == RSS

    route.mock(return_value=httpx.Response(304))
    second = fetcher.get(url, source="yahoo_finance", now=T0)
    assert second.status == 304, "the server really did say unchanged"
    assert second.ok, "a 304 with a replayed body is usable, not a failure"
    assert second.body == RSS
    assert second.from_cache
    assert len(route.calls) == 2, "the request was made; only the body was reused"


@respx.mock
def test_a_304_with_nothing_cached_is_still_not_usable(fetcher):
    """The replay is honest about having nothing to replay.

    A 304 for a URL this process has never fetched -- after a restart, say --
    carries no body and must not pretend to.
    """
    url = NEWS_SOURCES[1].url
    respx.get(url).mock(return_value=httpx.Response(304))
    r = fetcher.get(url, source="yahoo_finance", now=T0)
    assert r.status == 304
    assert r.body is None
    assert not r.ok


# --------------------------------------- origination, the syndication trap
# Two feeds, one article. Both bodies are the live shapes, copied from a probe
# of the running source list on 2026-09-09: Bing wraps every link in its own
# apiclick redirector with the publisher in the `url=` parameter, and Seeking
# Alpha links straight at itself. On that probe these exact two items -- same
# headline, same Seeking Alpha article id 4944035 -- were sitting in both feeds
# at the same moment.
BING_SYNDICATED = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla: Still Far Away From Being A Convenient Investment</title>
<pubDate>Tue, 08 Sep 2026 13:45:00 GMT</pubDate>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=6aa0ee4f&amp;url=https%3a%2f%2fseekingalpha.com%2farticle%2f4944035-tesla-still-far-away-from-being-a-convenient-investment&amp;c=6018526274619843212&amp;mkt=en-us</link>
<guid>bing-1</guid></item>
</channel></rss>"""

SEEKING_ALPHA_SYNDICATED = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla: Still Far Away From Being A Convenient Investment</title>
<pubDate>Tue, 08 Sep 2026 13:45:00 GMT</pubDate>
<link>https://seekingalpha.com/article/4944035-tesla-still-far-away-from-being-a-convenient-investment?source=feed_symbol_TSLA</link>
<guid>sa-1</guid></item>
</channel></rss>"""

# The same aggregator item with no publisher to read: Bing's own search page.
BING_UNREADABLE = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla: Still Far Away From Being A Convenient Investment</title>
<pubDate>Tue, 08 Sep 2026 13:45:00 GMT</pubDate>
<link>https://www.bing.com/news/search?q=Tesla+TSLA</link>
<guid>bing-2</guid></item>
</channel></rss>"""


def test_corroboration_counted_the_feed_name_because_no_feed_emits_a_source_element():
    """EC-93 was only half fixed, and the missing half is the half that trades.

    `parse_rss` set `origin_domain` from an RSS `<source>` element and nothing
    else, so `NewsItem.origin` fell back to the delivering feed. Probed live on
    2026-09-09 across every reachable feed in `NEWS_SOURCES` -- cnbc,
    marketwatch, seeking_alpha, electrek, teslarati, investing_com, benzinga,
    globe_newswire, inside_evs, not_a_tesla_app, motley_fool and bing_news --
    **not one item carried a `<source>` element**: 0 of 351. Every origin key
    the live bot held was therefore a feed name, confirmed against
    127.0.0.1:8787 the same morning: across 18 clusters the keys were
    `bing_news`, `not_a_tesla_app`, `teslarati`, `seeking_alpha`, `electrek`
    and `inside_evs`, and the only domain-shaped key in the whole set was
    `stocktwits.com`, which is hard-coded in `parse_stocktwits`.

    The link -- which carries the real publisher -- was parsed, stored on
    `NewsItem.url`, and read by nothing.
    """
    bing = parse_rss(BING_SYNDICATED, "bing_news")[0]
    sa = parse_rss(SEEKING_ALPHA_SYNDICATED, "seeking_alpha")[0]

    assert bing.origin == "seekingalpha.com"
    assert sa.origin == "seekingalpha.com"
    assert bing.origin == sa.origin, "one article cannot corroborate itself"


def test_one_article_in_two_feeds_scored_as_two_independent_origins():
    """The cost, end to end: parse, cluster, score.

    Counting the delivering feed gives C = 1 - (1 - 0.6*0.5)^2 = 0.51 against
    the honest single-origin C = 0.30, a 70% overstatement of corroboration on
    a story that nobody has independently confirmed.
    """
    from tbot.data.news import cluster_items, score_cluster

    items = parse_rss(BING_SYNDICATED, "bing_news") + parse_rss(
        SEEKING_ALPHA_SYNDICATED, "seeking_alpha")
    clusters = cluster_items(items)
    assert len(clusters) == 1, "identical headlines must cluster"
    assert clusters[0].origins == {"seekingalpha.com"}
    assert score_cluster(clusters[0], T0).c == pytest.approx(0.30)


def test_an_aggregator_was_its_own_origin():
    """bing_news' own spec note says it can only corroborate through the
    originating domain, never on its own. It did exactly the opposite.

    Live on 2026-09-09, `bing_news` was the sole origin key of 5 of the 18
    clusters the bot held, each scoring C = 0.30 on its own name. An aggregator
    whose publisher cannot be read is an unknown origin, and unknown is not a
    source.
    """
    item = parse_rss(BING_UNREADABLE, "bing_news")[0]
    assert item.origin_domain is None, "no publisher is readable from that link"
    assert not item.corroborates, "an aggregator never corroborates on its own"


def test_a_feed_that_names_its_source_is_still_believed():
    """A `<source>` element remains authoritative where a feed emits one.

    None of the live feeds do, but a feed that states who wrote a story is
    better evidence than the domain its link happens to point at.
    """
    items = parse_rss(RSS, "cnbc")
    assert items[0].origin_domain == "reuters.com"


# ---------------------------------------------- replaying through a bad cycle
@respx.mock
def test_a_failed_fetch_deleted_that_feeds_news_for_the_cycle(fetcher):
    """A transient failure must not un-publish news the source already had.

    The 304 and not-due paths replay `_LAST_ITEMS`; the not-ok path fell
    straight through to `continue` and dropped them. pr_newswire fails about
    one request in three -- measured 2026-09-08, 18 of 54 requests answered 301
    to a target that returns 404 -- so a cluster lost an origin on a third of
    cycles and the same story was tradeable on one cycle and not the next.
    Nothing about the story changed; one host's edge cache did.
    """
    spec = next(s for s in NEWS_SOURCES if s.name == "cnbc")
    route = respx.get(spec.url)
    route.mock(return_value=httpx.Response(200, content=RSS))
    first, _ = fetch_news(fetcher, [spec], now=T0)
    assert len(first) == 2

    route.mock(return_value=httpx.Response(500))
    again, results = fetch_news(fetcher, [spec], now=T0)
    assert not results["cnbc"].ok, "the failure is still recorded as a failure"
    assert len(again) == len(first), "what it last returned is replayed"


@respx.mock
def test_an_unparseable_200_poisoned_the_replay_cache(fetcher):
    """An empty parse overwrote the replay cache, so the loss was permanent.

    A truncated or error body parses to zero items, and that was written
    straight over `_LAST_ITEMS`. The source's news then did not come back on
    the next 304 either: one bad body and the feed was silent until it next
    served a full 200.
    """
    spec = next(s for s in NEWS_SOURCES if s.name == "cnbc")
    route = respx.get(spec.url)
    route.mock(return_value=httpx.Response(200, content=RSS))
    first, _ = fetch_news(fetcher, [spec], now=T0)
    assert len(first) == 2

    route.mock(return_value=httpx.Response(200, content=b"<rss><channel>"))
    again, _ = fetch_news(fetcher, [spec], now=T0)
    assert len(again) == 2, "an unreadable body is not news that stopped existing"
    from tbot.data.sources import _LAST_ITEMS

    assert len(_LAST_ITEMS["cnbc"]) == 2, "the cache still holds the last real parse"
