"""An empty body that carried an ETag was followed by 304s that read as success.

`_EMPTY_STREAK` advanced only on a fresh 200. `Fetcher.get` caches the
validators of every 200, empty or not, so the poll after an empty body was a
conditional request, the server answered 304, the fetcher recorded an
unqualified success and `_poll_one` returned before the streak. The streak sat
at 1 for ever and `EMPTY_BODY_TOLERANCE` never fired.

Measured by the audit (BLIND-RUN-BCD-W2 DS-2): a 200 carrying an empty channel
and ``ETag: "e1"``, then 304 on ``If-None-Match: "e1"``, ten stages. Sparse and
non-sparse both read HEALTHY at +10 minutes and at +30 days. The same empty
body served without an ETag read DEAD. The verdict on a body depended on
whether the server happened to send a validator with it.

A validator for a body this bot could not read is not worth keeping, so a feed
whose last body was unreadable is asked unconditionally until it sends a
readable one. The empty-body path then runs exactly as it does without an ETag.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import SourceSpec, fetch_news, parse_rss
from tbot.ops.health import SourceRegistry, Status

T0 = dt.datetime(2026, 9, 20, 14, 0, tzinfo=dt.UTC)

EMPTY_CHANNEL = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<title>Tesla - Bing News</title></channel></rss>"""

FULL = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla recalls 12,000 vehicles</title>
<pubDate>Sun, 20 Sep 2026 13:45:00 GMT</pubDate>
<link>https://reuters.com/a</link><guid>a1</guid></item>
</channel></rss>"""


@pytest.fixture(autouse=True)
def _clean_stage():
    from tbot.data.sources import _EMPTY_STREAK, _LAST_ITEMS, _PENDING

    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()
    yield
    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()


def _spec(sparse):
    return SourceSpec("feed", "https://feed.test/rss", parse_rss,
                      expected_gap_s=30_600, sparse=sparse, min_interval_s=0.0)


def _rig(spec):
    registry = SourceRegistry()
    registry.register(spec.name, critical=False,
                      expected_gap_s=spec.expected_gap_s, sparse=spec.sparse)
    return registry, Fetcher(registry=registry, max_retries=0)


def _honest_server(body, etag):
    """304 to a matching validator, the body to anything else."""
    def answer(request):
        if etag and request.headers.get("If-None-Match") == etag:
            return httpx.Response(304, headers={"ETag": etag})
        headers = {"ETag": etag} if etag else {}
        return httpx.Response(200, content=body, headers=headers)
    return answer


def _stages(fetcher, spec, n):
    for minute in range(n):
        fetch_news(fetcher, [spec], now=T0 + dt.timedelta(minutes=minute))


@pytest.mark.parametrize("sparse", [False, True])
@respx.mock
def test_an_etag_on_an_empty_body_made_every_later_poll_a_success(sparse):
    spec = _spec(sparse)
    registry, fetcher = _rig(spec)
    try:
        respx.get(spec.url).mock(side_effect=_honest_server(EMPTY_CHANNEL, '"e1"'))
        _stages(fetcher, spec, 10)
        health = registry.sources[spec.name]
        assert health.status(T0 + dt.timedelta(minutes=10)) is Status.DEAD, (
            f"ten empty bodies behind an ETag read "
            f"{health.status(T0 + dt.timedelta(minutes=10)).value}; the same "
            f"body without one reads DEAD")
        assert health.status(T0 + dt.timedelta(days=30)) is not Status.HEALTHY
    finally:
        fetcher.close()


@pytest.mark.parametrize("etag", [None, '"e1"'])
@respx.mock
def test_the_verdict_on_an_empty_body_does_not_depend_on_its_validator(etag):
    """The control the audit used, held as a pair."""
    spec = _spec(False)
    registry, fetcher = _rig(spec)
    try:
        respx.get(spec.url).mock(side_effect=_honest_server(EMPTY_CHANNEL, etag))
        _stages(fetcher, spec, 5)
        health = registry.sources[spec.name]
        assert health.consecutive_failures == 3
        assert health.status(T0) is Status.DEAD
    finally:
        fetcher.close()


@respx.mock
def test_a_server_that_answers_304_even_unasked_still_advances_the_streak():
    """A server that 304s an unconditional request replays the same empty body.

    That is not a well-behaved server, and the fetcher records a success on
    every 304 whatever the request was, so this cannot read DEAD -- but it must
    not read HEALTHY, which is what it did.
    """
    spec = _spec(True)
    registry, fetcher = _rig(spec)
    state = {"n": 0}

    def answer(request):
        state["n"] += 1
        if state["n"] == 1:
            return httpx.Response(200, content=EMPTY_CHANNEL,
                                  headers={"ETag": '"e1"'})
        return httpx.Response(304, headers={"ETag": '"e1"'})

    try:
        respx.get(spec.url).mock(side_effect=answer)
        _stages(fetcher, spec, 6)
        health = registry.sources[spec.name]
        assert health.status(T0 + dt.timedelta(minutes=6)) is not Status.HEALTHY
        assert "no readable records" in health.detail
    finally:
        fetcher.close()


@respx.mock
def test_a_readable_body_keeps_its_conditional_requests():
    """The other direction: a working feed is still asked politely."""
    spec = _spec(False)
    registry, fetcher = _rig(spec)
    seen = []

    def answer(request):
        seen.append(request.headers.get("If-None-Match"))
        if request.headers.get("If-None-Match") == '"f1"':
            return httpx.Response(304, headers={"ETag": '"f1"'})
        return httpx.Response(200, content=FULL, headers={"ETag": '"f1"'})

    try:
        respx.get(spec.url).mock(side_effect=answer)
        _stages(fetcher, spec, 4)
        assert seen == [None, '"f1"', '"f1"', '"f1"']
        assert registry.sources[spec.name].status(
            T0 + dt.timedelta(minutes=4)) is Status.HEALTHY
    finally:
        fetcher.close()
