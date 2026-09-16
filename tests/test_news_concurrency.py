"""The news stage: sixteen feeds at once, under one wall clock.

Every test here is named after something that actually went wrong, or after a
property that must survive the move from "one after another" to "all together".

The measured problem, over 6,856 live cycles: the 15s ingest budget covers a
chain fetch plus sixteen news feeds polled in series, each allowed a 10s timeout
with two retries, so ONE feed could legally spend ~33s. 81% of in-session
breaches were exactly one such stall. The chain was never the problem (median
5.0s, p99 10.0s); the news stage was (median 6s, p90 16s, p99 37s, max 68s). On
one day 118 cycles were skipped for it, including cycles inside the
opening-drive window.

All offline. Network calls are mocked, so the suite runs anywhere and cannot be
made flaky by a third party.
"""
import contextlib
import datetime as dt
import logging
import threading
import time

import httpx
import pytest
import respx

from tbot.config import DEFAULTS
from tbot.data.fetch import Fetcher
from tbot.data.sources import (
    DEFAULT_NEWS_MAX_CONCURRENCY,
    DEFAULT_NEWS_STAGE_DEADLINE_S,
    NEWS_SOURCES,
    NewsPoller,
    SourceSpec,
    fetch_news,
    parse_rss,
)
from tbot.engine import Engine
from tbot.ops.health import SourceRegistry, Status

T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)


def _rss(*titles: str) -> bytes:
    body = ["<?xml version='1.0'?><rss version='2.0'><channel>"]
    for i, title in enumerate(titles):
        body.append(
            f"<item><title>{title}</title>"
            f"<pubDate>Thu, 03 Sep 2026 13:{40 + i:02d}:00 GMT</pubDate>"
            f"<link>https://example.com/{i}</link><guid>{title}</guid></item>")
    body.append("</channel></rss>")
    return "".join(body).encode()


def _spec(name: str, host: str | None = None, *, path: str = "/feed",
          **kw) -> SourceSpec:
    return SourceSpec(name, f"https://{host or name}.test{path}", parse_rss,
                      expected_gap_s=3600, **kw)


class _slow:
    """A respx side effect that holds the socket open for a while first.

    It counts requests as they *arrive*, which ``route.calls`` cannot: respx
    records a call when the response comes back, so a request that is still in
    flight -- the only interesting kind here -- does not appear there at all.
    """

    def __init__(self, seconds: float, body: bytes, status: int = 200):
        self.seconds = seconds
        self.body = body
        self.status = status
        self.started = 0
        self._lock = threading.Lock()

    def __call__(self, request):
        with self._lock:
            self.started += 1
        time.sleep(self.seconds)
        return httpx.Response(self.status, content=self.body)

    def wait_until_started(self, n: int = 1, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while self.started < n and time.monotonic() < deadline:
            time.sleep(0.01)
        assert self.started >= n, f"request never left: {self.started} < {n}"


@pytest.fixture()
def registry():
    return SourceRegistry()


@pytest.fixture()
def fetcher(registry):
    """A fetcher whose stragglers are drained before the client is closed.

    A poll that missed the stage cap is still running when the test body ends,
    by design -- that is the whole point of the cap. Waiting for it here rather
    than letting it run on keeps one test's abandoned request out of the next
    test's mocks, and closes the client only once nothing is using it.
    """
    f = Fetcher(registry=registry, max_retries=0)
    yield f
    from tbot.data.sources import _PENDING

    for future in list(_PENDING.values()):
        with contextlib.suppress(Exception):
            future.result(timeout=10)
    f.close()


def _register(registry: SourceRegistry, *specs: SourceSpec) -> None:
    for spec in specs:
        registry.register(spec.name, critical=spec.critical,
                          expected_gap_s=spec.expected_gap_s, sparse=spec.sparse)


# ------------------------------------------------------------ the headline bug
@respx.mock
def test_one_slow_feed_ate_the_whole_ingest_budget(fetcher, registry):
    """Sixteen feeds in series meant the stage cost their *sum*, not their max.

    Four feeds, each holding its socket for half a second. Polled one after
    another that is two seconds of a fifteen-second ingest budget that also has
    to buy the option chain; polled together it is half a second. On the live
    numbers the same arithmetic is the difference between a 6s median and the
    37s p99 that skipped 118 cycles in a day.
    """
    specs = [_spec(f"feed{i}") for i in range(4)]
    _register(registry, *specs)
    for i, spec in enumerate(specs):
        respx.get(spec.url).mock(side_effect=_slow(0.5, _rss(f"story {i}")))

    started = time.monotonic()
    one_at_a_time, _ = fetch_news(fetcher, specs, now=T0,
                                  max_workers=1, stage_deadline_s=30.0)
    in_series = time.monotonic() - started

    started = time.monotonic()
    together, _ = fetch_news(fetcher, specs, now=T0,
                             max_workers=4, stage_deadline_s=30.0)
    in_parallel = time.monotonic() - started

    assert len(one_at_a_time) == len(together) == 4, "the same news either way"
    assert in_series > 1.5, (
        "the shipped behaviour: four half-second feeds cost two seconds")
    assert in_parallel < 1.2, (
        f"polled together the stage costs its slowest feed, not their sum "
        f"({in_parallel:.2f}s against {in_series:.2f}s in series)")


@respx.mock
def test_a_stalled_feed_held_the_whole_stage_past_its_budget(fetcher, registry):
    """The cap, and what it is for.

    One feed hangs. Without a stage deadline the other three wait behind it and
    the cycle's ingest budget is gone. With one, the stage returns on time and
    the three healthy feeds still delivered.
    """
    stalled = _spec("stalled")
    healthy = [_spec(f"ok{i}") for i in range(3)]
    _register(registry, stalled, *healthy)
    respx.get(stalled.url).mock(side_effect=_slow(5.0, _rss("late")))
    for i, spec in enumerate(healthy):
        respx.get(spec.url).mock(return_value=httpx.Response(200, content=_rss(f"s{i}")))

    started = time.monotonic()
    items, results = fetch_news(fetcher, [stalled, *healthy], now=T0,
                                max_workers=4, stage_deadline_s=1.0)
    elapsed = time.monotonic() - started

    assert elapsed < 2.0, f"the stage must end on its own clock, took {elapsed:.2f}s"
    assert results["stalled"].over_cap
    assert not results["stalled"].ok
    assert not results["stalled"].not_due, "asked-and-waiting is not never-asked"
    assert len(items) == 3, "the three feeds that answered still delivered"


# ------------------------------------------------- absent is not empty, again
@respx.mock
def test_a_feed_that_missed_the_cap_had_its_stories_deleted_for_the_cycle(
        fetcher, registry):
    """The 304 lesson, reached by a third route.

    Unchanged is not empty; not-due is not empty; and a feed the cycle stopped
    waiting for is not empty either. Its stories still exist -- we simply have
    no fresher answer than the one we already hold.
    """
    spec = _spec("slowpoke")
    _register(registry, spec)
    route = respx.get(spec.url)
    route.mock(return_value=httpx.Response(200, content=_rss("a", "b")))
    first, _ = fetch_news(fetcher, [spec], now=T0, max_workers=2,
                          stage_deadline_s=5.0)
    assert len(first) == 2

    route.mock(side_effect=_slow(3.0, _rss("a", "b", "c")))
    again, results = fetch_news(fetcher, [spec], now=T0, max_workers=2,
                                stage_deadline_s=0.2)
    assert results["slowpoke"].over_cap
    assert len(again) == 2, "what it last returned is replayed, not dropped"
    assert [i.title for i in again] == ["a", "b"]


@respx.mock
def test_a_feed_that_missed_the_cap_said_nothing_about_it(fetcher, registry,
                                                          caplog):
    """A source that produces nothing must say why.

    The same rule `fetch_chain` follows when it refuses a body it cannot parse.
    Nothing on the dashboard renders a stage miss -- `/api/health` serves each
    source's `detail` and the page draws only the status dot and the staleness
    -- so the log is where an operator finds out that a feed has been replaying
    rather than answering, and it has to name the feed and the budget.
    """
    spec = _spec("mute")
    _register(registry, spec)
    respx.get(spec.url).mock(side_effect=_slow(0.6, _rss("x")))

    with caplog.at_level(logging.WARNING, logger="tbot.data.sources"):
        fetch_news(fetcher, [spec], now=T0, max_workers=2, stage_deadline_s=0.05)

    assert "mute" in caplog.text
    assert "0.1s" in caplog.text or "0.05" in caplog.text, (
        f"the cap that fired must be in the line: {caplog.text!r}")


@respx.mock
def test_a_capped_feed_was_asked_again_while_it_was_still_thinking(
        fetcher, registry):
    """Giving up waiting must not become a second request.

    Abandoning the future and re-submitting next cycle would double the request
    rate at the one host that is already struggling, and would do it every cycle
    until it recovered.
    """
    spec = _spec("thinker")
    _register(registry, spec)
    answer = _slow(1.5, _rss("x"))
    respx.get(spec.url).mock(side_effect=answer)

    fetch_news(fetcher, [spec], now=T0, max_workers=2, stage_deadline_s=0.1)
    answer.wait_until_started()
    _, results = fetch_news(fetcher, [spec], now=T0, max_workers=2,
                            stage_deadline_s=0.1)

    assert results["thinker"].over_cap
    assert answer.started == 1, "one poll still in flight is not two polls"


@respx.mock
def test_a_straggler_delivered_on_the_next_cycle_rather_than_never(
        fetcher, registry):
    """Dropping the future would have desynced the ETag cache from the replay.

    The worker writes the fetcher's cache the moment the body lands, so a
    forgotten future leaves a fresh body cached that nothing ever parsed:
    `_LAST_ITEMS` still holds the previous parse, the next cycle's conditional
    request is answered 304, and the feed's new stories are replayed away by
    their own predecessors until the feed next publishes. Keeping the future and
    harvesting it is what makes "late" mean late rather than lost.
    """
    spec = _spec("late")
    _register(registry, spec)
    respx.get(spec.url).mock(side_effect=_slow(0.6, _rss("breaking")))

    missed, results = fetch_news(fetcher, [spec], now=T0, max_workers=2,
                                 stage_deadline_s=0.05)
    assert results["late"].over_cap
    assert missed == [], "nothing had ever been cached for this feed"

    harvested, results = fetch_news(fetcher, [spec], now=T0, max_workers=2,
                                    stage_deadline_s=2.0)
    assert [i.title for i in harvested] == ["breaking"]
    assert results["late"].status == 200
    from tbot.data.sources import _LAST_ITEMS

    assert len(_LAST_ITEMS["late"]) == 1, (
        "the replay cache and the ETag cache must advance together")


# -------------------------------------------------------------- determinism
@respx.mock
def test_the_news_order_followed_the_answers_instead_of_the_feeds(
        fetcher, registry):
    """A cycle has to be reproducible, so completion order must not reach it.

    The second feed answers first here. Collecting items as they land would put
    its story first and make the same inputs produce two different news lists,
    which is a backtest that cannot be replayed and a decision that cannot be
    explained.
    """
    first, second = _spec("alpha"), _spec("beta")
    _register(registry, first, second)
    respx.get(first.url).mock(side_effect=_slow(0.4, _rss("alpha story")))
    respx.get(second.url).mock(return_value=httpx.Response(200, content=_rss("beta story")))

    items, results = fetch_news(fetcher, [first, second], now=T0,
                                max_workers=2, stage_deadline_s=5.0)

    assert [i.title for i in items] == ["alpha story", "beta story"]
    assert list(results) == ["alpha", "beta"]


# ------------------------------------------ the politeness rules must survive
def test_a_crawl_delay_was_honoured_by_waiting_while_the_feeds_ran_together(
        fetcher, registry):
    """A `time.sleep` honouring a crawl delay once stopped the loop for ten
    minutes. Running the feeds on threads must not quietly make sleeping
    affordable again -- a not-due source is still skipped, not waited on.
    """
    spec = _spec("cleantech")
    _register(registry, spec)
    host = spec.url.split("/")[2]
    fetcher.set_rate_limit(host, 600.0)
    fetcher._last_call[host] = time.monotonic()

    started = time.monotonic()
    items, results = fetch_news(fetcher, [spec], now=T0, max_workers=4,
                                stage_deadline_s=5.0)
    elapsed = time.monotonic() - started

    assert elapsed < 1.0, "it must not block, on the main thread or on a worker"
    assert results["cleantech"].not_due
    assert items == [], "nothing cached yet, so nothing to replay"


@respx.mock
def test_two_feeds_on_one_host_both_fired_inside_the_crawl_delay(
        fetcher, registry):
    """`_last_call` was written only once a response came back.

    Two feeds share a host today -- `marketwatch` and `reuters_business` are
    both on feeds.content.dowjones.io -- so polled together they could both read
    "due", both pass the check, and both hit the host inside its own floor. The
    slot is claimed before the lock is released instead.
    """
    a = _spec("first", host="shared", path="/a")
    b = _spec("second", host="shared", path="/b")
    _register(registry, a, b)
    fetcher.set_rate_limit("shared.test", 600.0)
    answer_a, answer_b = _slow(0.3, _rss("a")), _slow(0.3, _rss("b"))
    respx.get(a.url).mock(side_effect=answer_a)
    respx.get(b.url).mock(side_effect=answer_b)

    _, results = fetch_news(fetcher, [a, b], now=T0, max_workers=2,
                            stage_deadline_s=5.0)

    asked = answer_a.started + answer_b.started
    assert asked == 1, "one host, one request inside its own crawl delay"
    skipped = [name for name, r in results.items() if r.not_due]
    assert len(skipped) == 1, f"the other feed must be not-due, got {results}"


@respx.mock
def test_a_304_stopped_replaying_its_cached_parse_once_the_feeds_ran_together(
        fetcher, registry):
    """Unchanged still means unchanged. Proven through the concurrent path."""
    spec = _spec("quiet")
    _register(registry, spec)
    route = respx.get(spec.url)
    route.mock(return_value=httpx.Response(200, content=_rss("only story"),
                                           headers={"ETag": "v1"}))
    first, _ = fetch_news(fetcher, [spec], now=T0, max_workers=4,
                          stage_deadline_s=5.0)
    assert len(first) == 1

    route.mock(return_value=httpx.Response(304))
    again, results = fetch_news(fetcher, [spec], now=T0, max_workers=4,
                                stage_deadline_s=5.0)
    assert results["quiet"].unchanged
    assert [i.title for i in again] == ["only story"]
    assert registry.get("quiet").consecutive_failures == 0, "304 is alive"


@respx.mock
def test_the_breaker_stopped_opening_per_host_when_the_feeds_ran_together(
        fetcher, registry):
    """One bad host must still be cut off, and only that host."""
    bad = _spec("bad")
    good = _spec("good")
    _register(registry, bad, good)
    bad_route = respx.get(bad.url).mock(return_value=httpx.Response(500))
    respx.get(good.url).mock(return_value=httpx.Response(200, content=_rss("fine")))

    for _ in range(3):
        fetch_news(fetcher, [bad, good], now=T0, max_workers=4,
                   stage_deadline_s=5.0)
    calls_before = len(bad_route.calls)

    items, results = fetch_news(fetcher, [bad, good], now=T0, max_workers=4,
                                stage_deadline_s=5.0)
    assert "circuit open" in (results["bad"].error or "")
    assert len(bad_route.calls) == calls_before, "an open breaker must not ask"
    assert results["good"].ok, "the breaker is per host, not per stage"
    assert len(items) == 1


# ---------------------------------------------------------- the shared state
@respx.mock
def test_the_fetchers_shared_dicts_tore_when_threads_wrote_them_at_once(
        registry):
    """`_cache`, `_last_call`, `_min_interval_s` and the breaker are one object.

    This repository has been burned by threading once already -- every history
    write from the trading loop failed silently for 44 cycles because a
    background thread used the main thread's SQLite connection, and nothing
    raised because a failing stage is recorded rather than raised. So the shared
    state is hammered here rather than reasoned about: sixteen threads, forty
    URLs, and the cache must end up holding exactly what was fetched.
    """
    urls = [f"https://host{i}.test/feed" for i in range(40)]
    for i, url in enumerate(urls):
        respx.get(url).mock(
            return_value=httpx.Response(200, content=_rss(f"story {i}"),
                                        headers={"ETag": f"v{i}"}))
    f = Fetcher(registry=registry, max_retries=0)
    for url in urls:
        f.set_rate_limit(url.split("/")[2], 0.0)

    errors: list[BaseException] = []
    barrier = threading.Barrier(16)

    def hammer(offset: int) -> None:
        try:
            barrier.wait(timeout=10)
            for n in range(40):
                url = urls[(offset + n) % 40]
                result = f.get(url, source=f"s{offset}")
                assert result.ok or result.not_due
        except BaseException as exc:
            # Recorded, not raised: an exception on a worker thread would
            # otherwise be printed and the test would pass regardless.
            errors.append(exc)

    threads = [threading.Thread(target=hammer, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    f.close()

    assert not errors, f"concurrent fetching raised: {errors[:3]}"
    assert set(f._cache) == set(urls), "every URL must be cached exactly once"
    for i, url in enumerate(urls):
        assert f._cache[url].etag == f"v{i}", "a torn write would cross them over"
    assert set(f._last_call) == {u.split("/")[2] for u in urls}


@respx.mock
def test_a_parser_that_raised_took_the_whole_news_stage_with_it(
        fetcher, registry, caplog):
    """A cycle never raises, and one feed's parser is not the news stage.

    The parse used to be a bare call inside the loop, so anything a parser threw
    unwound all sixteen feeds and the engine recorded one `news: ...` error for
    a stage that had otherwise worked.
    """
    def _explode(body: bytes, source: str):
        raise ValueError("unreadable")

    broken = SourceSpec("broken", "https://broken.test/feed", _explode,
                        expected_gap_s=3600)
    good = _spec("survivor")
    _register(registry, broken, good)
    respx.get(broken.url).mock(return_value=httpx.Response(200, content=_rss("x")))
    respx.get(good.url).mock(return_value=httpx.Response(200, content=_rss("y")))

    with caplog.at_level(logging.WARNING, logger="tbot.data.sources"):
        items, results = fetch_news(fetcher, [broken, good], now=T0,
                                    max_workers=2, stage_deadline_s=5.0)

    assert [i.title for i in items] == ["y"], "the healthy feed still delivered"
    assert "ValueError" in (results["broken"].error or "")
    assert "broken" in caplog.text, "a feed that produces nothing must say why"


@respx.mock
def test_a_capped_feed_was_marked_dead_for_being_slow(fetcher, registry):
    """A budget decision on this side of the wire is not evidence about a feed.

    Recording a failure when the stage stops waiting would walk a merely slow
    source to three consecutive failures, DEAD, and a capability downgrade --
    changing what the bot is allowed to trade because of a number chosen to
    protect the cycle clock. The request is still in flight and records its own
    outcome when it lands.
    """
    spec = _spec("dawdler")
    _register(registry, spec)
    respx.get(spec.url).mock(side_effect=_slow(2.0, _rss("eventually")))

    _, results = fetch_news(fetcher, [spec], now=T0, max_workers=2,
                            stage_deadline_s=0.05)

    health = registry.get("dawdler")
    assert results["dawdler"].over_cap
    assert health.consecutive_failures == 0
    assert health.errors_1h == 0, "a budget decision is not an error against a feed"
    assert health.status(T0) is Status.UNKNOWN, (
        "nothing has been learned about this feed yet, and unknown is not dead")
    assert health.status(T0) is not Status.DEAD


# ------------------------------------------------------------ the numbers
def test_the_news_stage_cap_did_not_fit_inside_the_ingest_budget():
    """The cap is derived from the budget it has to live in, not chosen.

    The first attempt used 8.0s, which fits beside the chain's *median* and not
    beside its p99 -- so on the chain's worst measured cycle the news stage
    would still have taken ingest over budget, which is the whole defect. The
    arithmetic that has to hold is against the p99, and the cap is also below
    the fetcher's own per-request timeout on purpose: a feed that has hung is
    abandoned before its first timeout even fires.
    """
    chain_p99_s = 10.0          # measured over 6,856 live cycles
    cap = DEFAULTS["news_stage_deadline_s"]
    assert cap == DEFAULT_NEWS_STAGE_DEADLINE_S
    assert cap < Engine.ingest_deadline_s, (
        "a stage cap at or above the whole ingest budget bounds nothing")
    assert cap + chain_p99_s <= Engine.ingest_deadline_s, (
        "the chain is fetched first and its measured p99 is 10.0s, so a cap "
        "that only fits beside the chain's median breaches the budget on the "
        "cycles the budget exists for")
    assert cap < Fetcher.timeout_s, (
        "a hung feed must be abandoned by the stage before its own timeout")


def test_the_concurrency_default_covers_the_feeds_that_are_enabled():
    """Eight against sixteen enabled feeds is two waves, not sixteen sockets."""
    enabled = [s for s in NEWS_SOURCES if s.enabled]
    assert DEFAULTS["news_max_concurrency"] == DEFAULT_NEWS_MAX_CONCURRENCY
    assert 1 < DEFAULT_NEWS_MAX_CONCURRENCY <= len(enabled), (
        f"{len(enabled)} feeds are enabled; a concurrency above that buys "
        f"nothing and a concurrency of one is the behaviour being replaced")


@respx.mock
def test_the_news_threads_outlived_the_process_that_started_them(fetcher,
                                                                 registry):
    """The pool is a process resource, so something has to be able to drop it.

    `Application.close` calls this before it closes the client the workers fetch
    through. Dropping it must also leave the next poll able to build a new one,
    or a shutdown in a long-lived embedding would silently end the news.
    """
    from tbot.data import sources

    spec = _spec("tidy")
    _register(registry, spec)
    respx.get(spec.url).mock(return_value=httpx.Response(200, content=_rss("a")))

    fetch_news(fetcher, [spec], now=T0, max_workers=2, stage_deadline_s=5.0)
    assert sources._POOL is not None

    sources.close_news_pool()
    assert sources._POOL is None

    again, _ = fetch_news(fetcher, [spec], now=T0, max_workers=2,
                          stage_deadline_s=5.0)
    assert len(again) == 1, "a closed pool must not be the end of the news"


def test_the_poller_carries_the_budget_it_was_built_with(registry):
    """A closure hides what it was built with; this must not."""
    poller = NewsPoller(Fetcher(registry=registry), max_workers=3,
                        stage_deadline_s=1.5)
    assert poller.max_workers == 3
    assert poller.stage_deadline_s == 1.5
    poller.fetcher.close()


# ============================ found by review, after the concurrent poll landed
def test_a_returning_request_never_releases_a_slot_another_thread_claimed():
    """The post-response write moved the host's clock BACKWARDS over a live claim.

    `_claim_slot` writes the time a request *will* be sent. A response landing
    now may be from a request that started BEFORE a later claim, and overwriting
    `_last_call` with the current instant erased that claim -- letting a third
    request fire inside the per-host floor.

    Reproduced on one host, floor 2.0s, three requests: A fires and claims 0.0;
    B claims 2.0 and sleeps; A's response at 0.3 erases B's claim; C claims 2.30
    and fires **0.303s** behind B against a declared 2.0s floor.

    It needs three requests to ONE host inside one floor, which is why the
    existing tests miss it: the stress test sets every floor to 0.0, and the
    shared-host test uses two feeds. `marketwatch` and `reuters_business` are
    both on feeds.content.dowjones.io, so the case is real.
    """
    import threading
    import time

    from tbot.data.fetch import Fetcher
    from tbot.ops.health import SourceRegistry

    f = Fetcher(registry=SourceRegistry())
    host = "shared.example"
    floor = 2.0
    f._min_interval_s[host] = floor

    sends: list[float] = []
    t0 = time.monotonic()

    def claim_and_send(delay_before_response: float) -> None:
        wait = f._claim_slot(host)
        if wait is None:
            return
        if wait:
            time.sleep(wait)
        sends.append(time.monotonic() - t0)
        # The response lands, and the old code wrote monotonic() here flatly.
        time.sleep(delay_before_response)
        with f._lock:
            f._last_call[host] = max(f._last_call.get(host, 0.0), time.monotonic())

    # A claims 0.0 and answers quickly; B claims the floor and is still waiting
    # when A's response lands; C must not be let through early.
    a = threading.Thread(target=claim_and_send, args=(0.30,))
    a.start()
    time.sleep(0.02)
    b = threading.Thread(target=claim_and_send, args=(0.01,))
    b.start()
    time.sleep(0.05)
    c = threading.Thread(target=claim_and_send, args=(0.01,))
    c.start()
    for t in (a, b, c):
        t.join(timeout=15)

    # Two correct outcomes, and the test is about neither count: the third
    # request may be SENT a full floor after the second, or SKIPPED because the
    # wait exceeded `_MAX_BLOCKING_WAIT_S` -- "honour a crawl delay by not
    # asking, never by waiting" is this repository's rule and a skip obeys it.
    # What must never happen is a send inside the floor.
    assert len(sends) >= 2, f"the first two requests did not both send: {sends}"
    gaps = [sends[i + 1] - sends[i] for i in range(len(sends) - 1)]
    assert min(gaps) >= floor * 0.9, (
        f"two requests to one host went {min(gaps):.3f}s apart against a "
        f"{floor}s floor; sends at {[round(s, 3) for s in sends]}")
    assert len(sends) <= 3


def test_the_claim_is_only_ever_moved_later_never_earlier():
    """The invariant behind it, asserted directly rather than through timing.

    A timing test can pass on a fast machine for the wrong reason. This states
    the property: a post-response write takes a `max` against whatever claim is
    already standing.
    """
    import inspect

    from tbot.data.fetch import Fetcher

    whole = inspect.getsource(Fetcher)
    # The CLAIM site legitimately reads `= time.monotonic() + wait`; only a
    # bare assignment ending the line is the defect.
    bare = [ln.strip() for ln in whole.splitlines()
            if ln.strip() == "self._last_call[host] = time.monotonic()"]
    assert not bare, "a bare post-response assignment is back; it releases a live claim"
    assert "max(" in whole and "self._last_call.get(host, 0.0)" in whole, \
        "the post-response write no longer takes a max against the claim"
