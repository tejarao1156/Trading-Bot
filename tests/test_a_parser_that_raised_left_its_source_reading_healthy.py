"""A parser that raised wrote nothing against health, and the source read HEALTHY.

`_poll_one` caught exactly one exception from a parser -- `UnreadableBody` --
and recorded it as a body with no readable records. Anything else a parser
raised went to `fetch_news`'s catch-all, which logs, replays the last parse and
writes **nothing** against `SourceHealth`. Meanwhile `Fetcher.get` had already
cached the unreadable body's ETag, so the next poll was a 304, which the
fetcher records as a success. From then on the source was HEALTHY on every
reading `status` makes, while no new body was ever parsed.

Measured by the audit (BLIND-RUN-BCD-W2 DS-1): one good body, then 200s the
parser raised on, then 304s. Over 8 stages ``consecutive_failures`` stayed 0 and
the sparse source read HEALTHY at +60 days. The sparse sources -- sec_edgar,
nasdaq_halts, the nhtsa feeds, inside_evs, cleantechnica, not_a_tesla_app --
are never age-checked, so nothing else would ever have caught it.

A parser raising is now read for what it is: a body this bot could not read,
counted by the same `EMPTY_BODY_TOLERANCE` streak as an empty one. The last good
parse is still replayed -- that half was always right.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import SourceSpec, fetch_news, parse_rss
from tbot.ops.health import SourceRegistry, Status

T0 = dt.datetime(2026, 9, 20, 14, 0, tzinfo=dt.UTC)

GOOD = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>old story</title>
<pubDate>Sun, 20 Sep 2026 13:45:00 GMT</pubDate>
<link>https://example.org/a</link><guid>a1</guid></item>
</channel></rss>"""

FRESH = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>new story</title>
<pubDate>Sun, 20 Sep 2026 14:05:00 GMT</pubDate>
<link>https://example.org/b</link><guid>b1</guid></item>
</channel></rss>"""

# Well-formed XML the parser below cannot handle: a stand-in for any parser
# bug, which is the class of failure this file is about.
BROKEN = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>BOOM</title><guid>x</guid></item></channel></rss>"""


def _parser(body: bytes, source: str):
    if b"BOOM" in body:
        raise RuntimeError("a parser bug, not an UnreadableBody")
    return parse_rss(body, source)


SPEC = SourceSpec("sparse_feed", "https://sparse.test/rss", _parser,
                  expected_gap_s=1_840_000, sparse=True, min_interval_s=0.0)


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
    registry.register(SPEC.name, critical=False,
                      expected_gap_s=SPEC.expected_gap_s, sparse=True)
    return registry, Fetcher(registry=registry, max_retries=0)


def _server(bodies):
    """Serve ``bodies`` in order, each with its own ETag, honouring 304s."""
    state = {"i": 0}

    def answer(request):
        i = min(state["i"], len(bodies) - 1)
        tag = f'"e{i}"'
        if request.headers.get("If-None-Match") == tag:
            return httpx.Response(304, headers={"ETag": tag})
        state["i"] += 1
        return httpx.Response(200, content=bodies[i], headers={"ETag": tag})

    return answer


def _stages(fetcher, n, start=T0):
    out = []
    for minute in range(n):
        items, results = fetch_news(fetcher, [SPEC],
                                    now=start + dt.timedelta(minutes=minute))
        out.append(([i.title for i in items], results[SPEC.name]))
    return out


@respx.mock
def test_a_parser_that_raised_left_its_source_reading_healthy():
    registry, fetcher = _rig()
    try:
        respx.get(SPEC.url).mock(side_effect=_server([GOOD, BROKEN]))
        stages = _stages(fetcher, 8)
        health = registry.sources[SPEC.name]
        # The replay half was always right and must stay right.
        assert all(titles == ["old story"] for titles, _ in stages), stages
        assert health.consecutive_failures >= 1, (
            "a parser raising on every body since the first wrote nothing "
            "against health")
        later = T0 + dt.timedelta(days=60)
        assert health.status(later) is not Status.HEALTHY, (
            "a sparse source whose parser raises on every body read HEALTHY "
            "at +60 days")
        assert "RuntimeError" in health.detail
    finally:
        fetcher.close()


@respx.mock
def test_a_parser_that_keeps_raising_reads_dead_like_an_empty_body_does():
    """Parity with the no-ETag empty-body control, which reads DEAD."""
    registry, fetcher = _rig()
    try:
        respx.get(SPEC.url).mock(side_effect=_server([GOOD, BROKEN]))
        _stages(fetcher, 8)
        assert registry.sources[SPEC.name].status(T0) is Status.DEAD
    finally:
        fetcher.close()


@respx.mock
def test_one_raise_then_a_readable_body_leaves_the_source_healthy():
    """The other direction: one bad body must not stick to a working feed."""
    registry, fetcher = _rig()
    try:
        respx.get(SPEC.url).mock(side_effect=_server([GOOD, BROKEN, FRESH]))
        stages = _stages(fetcher, 4)
        health = registry.sources[SPEC.name]
        assert stages[-1][0] == ["new story"]
        assert health.consecutive_failures == 0
        assert health.status(T0 + dt.timedelta(minutes=5)) is Status.HEALTHY
        assert health.last_content_ts == dt.datetime(2026, 9, 20, 14, 5,
                                                     tzinfo=dt.UTC)
    finally:
        fetcher.close()
