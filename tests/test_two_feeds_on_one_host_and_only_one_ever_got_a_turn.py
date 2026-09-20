"""A host with one slot handed it to the same feed for ever.

`Fetcher._claim_slot` gives a host's next request to whoever asks first, and
whoever asks first is whoever the thread pool started first, which is the order
`fetch_news` submitted them in. That order was the source list's order, and the
source list does not change.

**Measured before the fix**, on the three ``nhtsa_*`` specs -- which share
api.nhtsa.gov by necessity, because the recall API answers only to
make + model + modelYear together -- over 60 stages with a host floor above the
fetcher's 2-second blocking threshold:

    nhtsa_model_y      15 of 15 slots
    nhtsa_cybertruck    0
    nhtsa_model_3       0

Two thirds of the recall coverage was a component that was built, tested,
registered, and **never called once**. Nothing looked wrong: a source that is
never asked records neither a success nor a failure, so both would have sat at
UNKNOWN for ever, and UNKNOWN is deliberately exempt from the capability
ladder's impairment check.

After the fix the same 15 slots split 5 / 5 / 5.

This is not only an NHTSA problem. ``marketwatch`` and ``reuters_business``
both live on feeds.content.dowjones.io, and the two Yahoo feeds share a host
too; each pair currently has a member disabled, which is the only reason the
bias has not already cost a feed.
"""
import collections
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import (
    NEWS_SOURCES,
    SourceSpec,
    _submission_order,
    fetch_news,
    parse_rss,
)
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 9, 20, 14, 0, tzinfo=dt.UTC)

FEED = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla recalls 12,000 vehicles</title>
<pubDate>Sun, 20 Sep 2026 13:45:00 GMT</pubDate>
<link>https://example.com/a</link><guid>a1</guid></item>
</channel></rss>"""


@pytest.fixture(autouse=True)
def _clean():
    from tbot.data.sources import _LAST_ITEMS, _PENDING

    _LAST_ITEMS.clear()
    _PENDING.clear()
    yield
    _LAST_ITEMS.clear()
    _PENDING.clear()


def _shared(n):
    return [SourceSpec(f"shared_{i}", f"https://one.test/feed{i}", parse_rss,
                       expected_gap_s=3600) for i in range(n)]


def test_a_feed_that_shares_a_host_is_not_starved_of_its_slot():
    """Driven through the real fetcher, with a floor that skips rather than waits."""
    specs = _shared(3)
    registry = SourceRegistry()
    for spec in specs:
        registry.register(spec.name, expected_gap_s=spec.expected_gap_s)
    fetcher = Fetcher(registry=registry, max_retries=0)
    # Above `_MAX_BLOCKING_WAIT_S`, so the losers are SKIPPED rather than
    # staggered inside the same stage. Below that threshold the fetcher simply
    # waits its turn and every feed gets through, which is not the case that
    # starved anything.
    fetcher.set_rate_limit("one.test", 30.0)

    won = collections.Counter()
    try:
        with respx.mock:
            for spec in specs:
                respx.get(spec.url).mock(
                    return_value=httpx.Response(200, content=FEED))
            for cycle in range(9):
                # Each stage is 30s of simulated time later, so exactly one
                # request is due each time.
                fetcher._last_call.clear()
                _, results = fetch_news(
                    fetcher, specs, now=T0 + dt.timedelta(seconds=30 * cycle),
                    stage_deadline_s=5.0)
                for name, result in results.items():
                    if result.status == 200:
                        won[name] += 1
    finally:
        fetcher.close()

    assert sum(won.values()) == 9, "one slot per stage, nine stages"
    starved = [s.name for s in specs if won[s.name] == 0]
    assert not starved, (
        f"{starved} never won the host's slot once in nine stages; a feed that "
        f"is never asked records neither success nor failure, so it sits at "
        f"UNKNOWN for ever and nothing looks wrong")
    assert max(won.values()) - min(won.values()) <= 1, (
        f"the slot is not being shared evenly: {dict(won)}")


def test_a_feed_on_its_own_host_keeps_its_position_in_the_stage():
    """Rotation must not shuffle the whole list.

    Submission order decides which feeds are in the first wave of workers, and
    that should not wander from cycle to cycle for feeds that are not competing
    for anything.
    """
    alone = [SourceSpec(f"alone_{i}", f"https://host{i}.test/feed", parse_rss,
                        expected_gap_s=3600) for i in range(5)]
    for turn in range(7):
        assert [s.name for s in _submission_order(alone, turn)] == \
            [s.name for s in alone]


def test_the_rotation_covers_every_member_of_a_group():
    specs = _shared(3)
    seen = {_submission_order(specs, turn)[0].name for turn in range(3)}
    assert seen == {"shared_0", "shared_1", "shared_2"}


def test_the_real_source_list_has_a_shared_host_group_to_rotate():
    """If this ever stops being true the rotation is dead code, not a fix."""
    from urllib.parse import urlsplit

    hosts = collections.Counter(
        urlsplit(s.url).netloc for s in NEWS_SOURCES if s.enabled)
    shared = {host: n for host, n in hosts.items() if n > 1}
    assert shared, (
        "no enabled feed shares a host any more, so nothing exercises the "
        "rotation; remove it or the next shared host will be starved silently")
    assert shared.get("api.nhtsa.gov") == 3
