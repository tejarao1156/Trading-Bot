"""Politeness to the news hosts (gap hunt DATA-6, 20 Nov 2026).

The log of 20 Nov, from the 06:00 boot, counted what the bot asked for nothing:

* `GET https://www.fool.com/feeds/index.aspx` answered `301 Moved Permanently`
  661 to 962 times, each followed by `GET https://www.fool.com/a/feeds/foolwatch
  ?apikey=foolwatch-feed` answered 200. The 301 was never adopted, so the bot
  paid two requests for every poll, for ever.
* `https://insideevs.com/rss/make/tesla/` was asked 663 to 965 times and answered
  200 with a full body each time, for a spec whose own `expected_gap_s` is 603,600
  seconds (seven days) and which delivered 36 items in 30 days. No spec said how
  often to ask, so the 30 s default applied.
* `www.globenewswire.com` answered 403 Forbidden 47 to 70 times. A 403 is an
  answer, and asking again every cycle does not change it.

Nothing here changes what a feed's items say. It changes how often a host is asked.
"""
from __future__ import annotations

import datetime as dt
from urllib.parse import urlsplit

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import NEWS_SOURCES, fetch_news
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 11, 20, 14, 0, tzinfo=dt.UTC)

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla recalls 12,000 vehicles</title>
<pubDate>Fri, 20 Nov 2026 13:45:00 GMT</pubDate>
<link>https://example.com/a</link><guid>a1</guid></item>
</channel></rss>"""

OLD = "https://www.fool.com/feeds/index.aspx"
NEW = "https://www.fool.com/a/feeds/foolwatch?apikey=foolwatch-feed"


@pytest.fixture()
def registry():
    r = SourceRegistry()
    for spec in NEWS_SOURCES:
        r.register(spec.name, critical=spec.critical,
                   expected_gap_s=spec.expected_gap_s, sparse=spec.sparse)
    return r


@pytest.fixture()
def fetcher(registry):
    f = Fetcher(registry=registry, max_retries=0)
    yield f
    f.close()


@pytest.fixture(autouse=True)
def _empty_replay_cache():
    from tbot.data.sources import _EMPTY_STREAK, _LAST_ITEMS, _PENDING

    for table in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        table.clear()
    yield
    for table in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        table.clear()


def _redirect(to: str, status: int = 301) -> httpx.Response:
    return httpx.Response(status, headers={"Location": to})


# ----------------------------------------------------- a permanent redirect
@respx.mock
def test_a_permanent_redirect_was_followed_on_every_poll(fetcher):
    old = respx.get(OLD).mock(return_value=_redirect(NEW))
    new = respx.get(NEW).mock(return_value=httpx.Response(200, content=RSS))

    for _ in range(3):
        result = fetcher.get(OLD, source="motley_fool", now=T0)
        assert result.ok and result.body == RSS
        assert result.url == OLD, "callers key on the URL they asked for"

    assert old.call_count == 1, (
        f"the 301 was asked {old.call_count} times in 3 polls; once is the "
        "discovery, after that the target is asked directly")
    assert new.call_count == 3


@respx.mock
def test_a_redirect_to_a_dead_page_was_adopted(fetcher):
    """pr_newswire, measured 8 Sep 2026: 18 of 54 requests answered 301 to a
    path that returns 404 every time. Adopting that target turns a two-in-three
    feed into a dead one; only a redirect whose target ANSWERED 200 is adopted."""
    old = respx.get(OLD).mock(return_value=_redirect(NEW))
    respx.get(NEW).mock(return_value=httpx.Response(404))

    for _ in range(2):
        fetcher.get(OLD, source="motley_fool", now=T0)

    assert old.call_count == 2, "a target that answered 404 was adopted"


@respx.mock
def test_a_temporary_redirect_was_adopted_for_good(fetcher):
    for status in (302, 307):
        respx.clear()
        fetcher._adopted.clear()
        old = respx.get(OLD).mock(return_value=_redirect(NEW, status))
        respx.get(NEW).mock(return_value=httpx.Response(200, content=RSS))
        for _ in range(2):
            fetcher.get(OLD, source="motley_fool", now=T0)
        assert old.call_count == 2, f"a {status} was adopted as if permanent"


@respx.mock
def test_a_redirect_to_another_host_was_adopted(fetcher):
    """The host's crawl floor is keyed by host. A target on another host would
    be asked with that host's floor unset."""
    other = "https://elsewhere.example.net/feed"
    old = respx.get(OLD).mock(return_value=_redirect(other))
    respx.get(other).mock(return_value=httpx.Response(200, content=RSS))

    for _ in range(2):
        fetcher.get(OLD, source="motley_fool", now=T0)

    assert old.call_count == 2, "a cross-host redirect was adopted"


@respx.mock
def test_an_adopted_target_that_went_dead_was_asked_for_ever(fetcher):
    old = respx.get(OLD).mock(return_value=_redirect(NEW))
    new = respx.get(NEW).mock(return_value=httpx.Response(200, content=RSS))
    fetcher.get(OLD, source="motley_fool", now=T0)
    fetcher.get(OLD, source="motley_fool", now=T0)
    assert old.call_count == 1

    new.mock(return_value=httpx.Response(404))          # the target moved again
    dead = fetcher.get(OLD, source="motley_fool", now=T0)
    assert not dead.ok

    new.mock(return_value=httpx.Response(200, content=RSS))
    again = fetcher.get(OLD, source="motley_fool", now=T0)
    assert again.ok
    assert old.call_count == 2, (
        "after the adopted target failed, the original URL must be asked again "
        "so the redirect is read afresh")


@respx.mock
def test_a_transient_error_on_an_adopted_target_dropped_the_adoption(fetcher):
    """A 503 or a timeout says nothing about where the feed lives."""
    old = respx.get(OLD).mock(return_value=_redirect(NEW))
    new = respx.get(NEW).mock(return_value=httpx.Response(200, content=RSS))
    fetcher.get(OLD, source="motley_fool", now=T0)

    new.mock(return_value=httpx.Response(500))
    fetcher.get(OLD, source="motley_fool", now=T0)
    new.mock(return_value=httpx.Response(200, content=RSS))
    fetcher.get(OLD, source="motley_fool", now=T0)

    assert old.call_count == 1, "a 500 made the bot forget a good redirect"


# -------------------------------------------------------- a 403 is an answer
@respx.mock
def test_a_host_that_said_403_was_asked_again_a_minute_later(fetcher):
    url = "https://www.globenewswire.com/RssFeed/orgclass/1"
    route = respx.get(url).mock(return_value=httpx.Response(403))
    now = {"t": 1000.0}
    fetcher.hold_clock = lambda: now["t"]

    first = fetcher.get(url, source="globe_newswire", now=T0)
    assert first.status == 0 and not first.ok
    for _ in range(5):
        now["t"] += 60.0
        skipped = fetcher.get(url, source="globe_newswire", now=T0)
        assert not skipped.ok and "not asked again" in skipped.error
    assert route.call_count == 1, (
        f"{route.call_count} requests in 5 minutes to a host that said 403")


@respx.mock
def test_a_403_hold_grows_and_a_good_answer_ends_it(fetcher):
    url = "https://www.globenewswire.com/RssFeed/orgclass/1"
    route = respx.get(url).mock(return_value=httpx.Response(403))
    now = {"t": 1000.0}
    fetcher.hold_clock = lambda: now["t"]
    # Not the breaker: that is a different, shorter, per-host brake.
    fetcher.breaker.cooldown_s = 1.0

    fetcher.get(url, source="globe_newswire", now=T0)             # 403 number 1
    now["t"] += 899.0
    assert "not asked again" in fetcher.get(
        url, source="globe_newswire", now=T0).error
    now["t"] += 2.0                                               # 901 s: due
    fetcher._last_call.clear()
    fetcher.get(url, source="globe_newswire", now=T0)             # 403 number 2
    assert route.call_count == 2
    now["t"] += 901.0                  # the second hold is twice the first
    assert "not asked again" in fetcher.get(
        url, source="globe_newswire", now=T0).error
    now["t"] += 1000.0
    fetcher._last_call.clear()
    route.mock(return_value=httpx.Response(200, content=RSS))
    assert fetcher.get(url, source="globe_newswire", now=T0).ok
    assert url not in fetcher._forbidden_until, "a 200 must end the hold"
    assert url not in fetcher._forbidden_count


@respx.mock
def test_a_403_on_one_feed_held_every_feed_on_the_host(fetcher):
    """nhtsa has three feeds on one host, and marketwatch shares one with
    reuters_business: a 403 is about a path, not about the host."""
    a, b = ("https://api.example.org/a", "https://api.example.org/b")
    ra = respx.get(a).mock(return_value=httpx.Response(403))
    rb = respx.get(b).mock(return_value=httpx.Response(200, content=RSS))

    fetcher.get(a, source="x", now=T0)
    assert fetcher.get(b, source="y", now=T0).ok
    assert ra.call_count == 1 and rb.call_count == 1


# ------------------------------------------------- a seven-day feed, every minute
def test_a_seven_day_feed_was_polled_every_minute():
    spec = next(s for s in NEWS_SOURCES if s.name == "inside_evs")
    assert spec.sparse and spec.expected_gap_s == 603_600
    assert spec.min_interval_s >= spec.expected_gap_s / 100, (
        "a feed whose p90 gap is seven days must not be asked every 30 seconds")
    assert spec.min_interval_s >= 60.0


@respx.mock
def test_a_seven_day_feed_was_sent_a_second_request_a_minute_later(fetcher):
    spec = next(s for s in NEWS_SOURCES if s.name == "inside_evs")
    host = urlsplit(spec.url).netloc
    fetcher.set_rate_limit(host, spec.min_interval_s)       # as `app.build` does
    route = respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))

    fetch_news(fetcher, [spec], now=T0)
    fetcher._last_call[host] -= 60.0                         # a minute later
    fetch_news(fetcher, [spec], now=T0 + dt.timedelta(minutes=1))

    assert route.call_count == 1, (
        f"the feed was asked {route.call_count} times in two polls a minute apart")


# ------------------------------------------- a 403 does not starve a shared host
@respx.mock
def test_a_forbidden_feed_kept_its_shared_hosts_turn_for_ever(fetcher):
    """Three nhtsa feeds share one host and one slot. A held URL answered as a
    "not due" skip keeps the turn (`fetch_news` moves it on only for a request
    that was answered), so one forbidden member would starve the other two."""
    import dataclasses

    from tbot.data import sources

    base = next(s for s in NEWS_SOURCES if s.name == "cnbc")
    host = "shared.example.org"
    a = dataclasses.replace(base, name="shared_a", url=f"https://{host}/a",
                            min_interval_s=600.0, enabled=True)
    b = dataclasses.replace(base, name="shared_b", url=f"https://{host}/b",
                            min_interval_s=600.0, enabled=True)
    for spec in (a, b):
        fetcher.registry.register(spec.name, critical=False,
                                  expected_gap_s=spec.expected_gap_s)
    fetcher.set_rate_limit(host, 600.0)
    route_a = respx.get(a.url).mock(return_value=httpx.Response(403))
    route_b = respx.get(b.url).mock(return_value=httpx.Response(200, content=RSS))
    sources._SLOTS_TAKEN.pop(host, None)
    now = {"t": 5000.0}
    fetcher.hold_clock = lambda: now["t"]

    try:
        for stage in range(4):
            fetch_news(fetcher, [a, b], now=T0 + dt.timedelta(minutes=10 * stage))
            fetcher._last_call[host] -= 600.0          # the host's next slot
            now["t"] += 10.0
    finally:
        sources._SLOTS_TAKEN.pop(host, None)

    assert route_a.call_count == 1, "the forbidden feed was asked again inside its hold"
    assert route_b.call_count >= 2, (
        f"the neighbour was asked {route_b.call_count} time(s) in 4 stages: the "
        "forbidden feed kept the host's turn")
