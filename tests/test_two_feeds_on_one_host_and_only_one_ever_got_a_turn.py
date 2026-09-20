"""A host with one slot handed it to the same feed for ever.

`Fetcher._claim_slot` gives a host's next request to whoever asks first, and
whoever asks first is whoever the thread pool started first, which is the order
`fetch_news` submitted them in. That order was the source list's order, and the
source list does not change.

**Measured before any fix**, on three specs sharing one host, over 90 stages at
a 60-second cadence against a 900-second host floor -- the shipped numbers:

    feed 0    6 of 6 slots      HEALTHY
    feed 1    0                 UNKNOWN
    feed 2    0                 UNKNOWN

Two thirds of the recall coverage was a component that was built, tested,
registered, and **never called once**. Nothing looked wrong: a source that is
never asked records neither a success nor a failure, so both sat at UNKNOWN,
and UNKNOWN is deliberately exempt from the capability ladder's impairment
check.

**The first fix moved which feed starved and did not stop the starvation, and
the test written for it could not see that.** It rotated submission order once
per *stage*; the host opens its slot once per *floor*. At `cycle_seconds=60`
against `min_interval_s=900` a slot exists on one stage in fifteen, so the
offset at every opportunity is `15k mod 3 == 0` and the same member took all of
them. Measured with the real `fetch_news` and a real `Fetcher` over the same 90
stages: 6 slots, all six to one feed, the other two still UNKNOWN. It happened
to work at a 70-second cycle (3/2/2), which is the whole problem with a
schedule that has to be coprime with a floor nobody checks. The original test
passed because it called `fetcher._last_call.clear()` before every stage,
manufacturing exactly one slot per stage -- a regime production never runs in.

**After the real fix**, same harness, same 90 stages at 60s/900s: 2/2/2, and
every feed HEALTHY. The turn moves once per slot actually consumed, so no
cadence divides into it.

This is not only an NHTSA problem. ``marketwatch`` and ``reuters_business``
both live on feeds.content.dowjones.io, and the two Yahoo feeds share a host
too; each pair currently has a member disabled, which is the only reason the
bias has not already cost a feed.
"""
import collections
import datetime as dt
import time
from urllib.parse import urlsplit

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import (
    _SLOTS_TAKEN,
    NEWS_SOURCES,
    SourceSpec,
    _contended_hosts,
    fetch_news,
    parse_rss,
)
from tbot.ops.health import SourceRegistry, Status

T0 = dt.datetime(2026, 9, 20, 14, 0, tzinfo=dt.UTC)

# The shipped numbers. `cycle_seconds` defaults to 60 in src/tbot/config.py and
# the three api.nhtsa.gov specs declare `min_interval_s=900.0`.
CYCLE_S = 60.0
HOST_FLOOR_S = 900.0

FEED = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla recalls 12,000 vehicles</title>
<pubDate>Sun, 20 Sep 2026 13:45:00 GMT</pubDate>
<link>https://example.com/a</link><guid>a1</guid></item>
</channel></rss>"""


@pytest.fixture(autouse=True)
def _clean():
    from tbot.data.sources import _LAST_ITEMS, _PENDING

    for store in (_LAST_ITEMS, _PENDING, _SLOTS_TAKEN):
        store.clear()
    yield
    for store in (_LAST_ITEMS, _PENDING, _SLOTS_TAKEN):
        store.clear()


@pytest.fixture
def clock(monkeypatch):
    """A wall clock that only moves when a stage says so.

    The whole defect lives in the ratio between how often a stage runs and how
    often a host's floor elapses, so a test that cannot hold that ratio cannot
    see it. `Fetcher._claim_slot` reads `time.monotonic`, so this is the one
    thing that has to be faked; nothing else about the path is a double.
    """
    class Clock:
        t = 1_000.0

        def tick(self, seconds: float) -> None:
            self.t += seconds

    c = Clock()
    monkeypatch.setattr(time, "monotonic", lambda: c.t)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    return c


def _shared(n, *, floor=HOST_FLOOR_S, host="one.test"):
    return [SourceSpec(f"shared_{i}", f"https://{host}/feed{i}", parse_rss,
                       expected_gap_s=3600, sparse=True, min_interval_s=floor)
            for i in range(n)]


def _fetcher_for(specs, floor=HOST_FLOOR_S):
    registry = SourceRegistry()
    for spec in specs:
        registry.register(spec.name, expected_gap_s=spec.expected_gap_s,
                          sparse=True)
    fetcher = Fetcher(registry=registry, max_retries=0)
    for host in {urlsplit(s.url).netloc for s in specs}:
        fetcher.set_rate_limit(host, floor)
    return fetcher, registry


def _run(specs, clock, *, stages, cycle_s=CYCLE_S, floor=HOST_FLOOR_S,
         fetcher=None, registry=None):
    """Drive the real news stage for ``stages`` cycles. Returns wins + health.

    ``fetcher`` may be passed in so a test can run two segments against ONE
    host clock: a new `Fetcher` has an empty ``_last_call``, which makes every
    host due again and is the manufactured regime this whole file exists to
    stop relying on.
    """
    if fetcher is None:
        fetcher, registry = _fetcher_for(specs, floor)
        owned = True
    else:
        owned = False

    won: collections.Counter = collections.Counter()
    try:
        with respx.mock:
            for spec in specs:
                respx.get(url=spec.url).mock(
                    return_value=httpx.Response(200, content=FEED))
            for _ in range(stages):
                _, results = fetch_news(fetcher, specs, now=T0,
                                        stage_deadline_s=5.0)
                for name, result in results.items():
                    if result.status == 200:
                        won[name] += 1
                clock.tick(cycle_s)
    finally:
        if owned:
            fetcher.close()
    status = {s.name: registry.sources[s.name].status(T0) for s in specs}
    return won, status


def test_a_feed_that_shares_a_host_is_not_starved_of_its_slot(clock):
    """At the SHIPPED cadence, not one manufactured slot per stage."""
    specs = _shared(3)
    won, status = _run(specs, clock, stages=90)

    # 90 stages x 60s = 5,400s of simulated time against a 900s floor.
    assert sum(won.values()) == 6, f"six openings in 90 stages, got {dict(won)}"
    starved = [s.name for s in specs if won[s.name] == 0]
    assert not starved, (
        f"{starved} never won the host's slot once in 90 stages at the shipped "
        f"60s cadence; a feed that is never asked records neither success nor "
        f"failure, so it sits at UNKNOWN for ever and nothing looks wrong")
    assert max(won.values()) - min(won.values()) <= 1, (
        f"the slot is not being shared evenly: {dict(won)}")
    assert not [n for n, s in status.items() if s is Status.UNKNOWN], (
        f"a feed left unobserved reads UNKNOWN, which the capability ladder "
        f"exempts from its impairment check: {status}")


def test_a_turn_that_advances_per_stage_lands_on_the_same_feed_every_slot(clock):
    """The mistake, stated as arithmetic: 900/60 == 15, and 15 mod 3 == 0.

    This is the assertion the first fix's test could not make. It does not care
    how the rotation is implemented -- only that the turn cannot be a function
    of the stage count, because the stage count is a multiple of the group size
    at exactly the cadence this bot ships with.
    """
    specs = _shared(3)
    won, _ = _run(specs, clock, stages=90)

    # The turn moved exactly as many times as the host granted a slot, and six
    # is the number of 900-second openings in 90 stages of 60 seconds. A turn
    # driven by stages would read 90 here -- and 90 mod 3 is 0, the same member
    # at every single opening, which is the defect wearing the fix's clothes.
    assert _SLOTS_TAKEN["one.test"] == 6 == sum(won.values()), (
        f"the turn advanced {_SLOTS_TAKEN['one.test']} times against "
        f"{sum(won.values())} slots actually granted in 90 stages; anything "
        f"driven by the stage count reads 90 and lands on 90 mod 3 == 0")


def test_a_stage_that_consumed_no_slot_does_not_move_the_turn(clock):
    """Fourteen stages in fifteen ask and are refused. None may move the turn.

    If a refusal moved it, the group would wander between openings and land on
    whichever member the arithmetic happened to pick -- which is the original
    defect with extra steps.
    """
    specs = _shared(3)
    fetcher, registry = _fetcher_for(specs)
    try:
        # One fetcher, two segments, one host clock.
        _run(specs, clock, stages=1, fetcher=fetcher, registry=registry)
        after_first = _SLOTS_TAKEN["one.test"]
        # 14 x 60s = 840s, still inside the 900s floor: fourteen refusals.
        won, _ = _run(specs, clock, stages=14, fetcher=fetcher,
                      registry=registry)
    finally:
        fetcher.close()
    assert sum(won.values()) == 0, "no slot may open inside the floor"
    assert _SLOTS_TAKEN["one.test"] == after_first, (
        "a stage where the host granted nothing advanced the turn anyway")


def test_a_feed_on_its_own_host_is_never_deferred():
    """Rotation must not touch feeds that are not competing for anything."""
    alone = [SourceSpec(f"alone_{i}", f"https://host{i}.test/feed", parse_rss,
                        expected_gap_s=3600, min_interval_s=900.0)
             for i in range(5)]
    assert _contended_hosts(alone) == {}


def test_a_shared_host_whose_floor_fits_in_one_stage_is_not_gated(clock):
    """Sharing a host is not contention.

    A floor at or below the fetcher's `_MAX_BLOCKING_WAIT_S` is staggered
    *inside* one stage -- the second member waits its second and fetches -- so
    gating it would halve both feeds' cadence for nothing.
    """
    specs = _shared(2, floor=1.0, host="polite.test")
    assert _contended_hosts(specs) == {}
    won, _ = _run(specs, clock, stages=4, floor=1.0)
    assert won["shared_0"] == 4 and won["shared_1"] == 4, (
        f"both feeds fit inside one stage at a 1s floor: {dict(won)}")


def test_a_raising_parser_does_not_hold_its_hosts_turn_for_ever(clock):
    """The error path is the other way to starve a group.

    A parser that always throws never produces a `FetchResult` to read, so a
    turn that only moves on a readable outcome would sit on it for ever -- the
    original defect, reintroduced through the branch that exists so a cycle
    never raises.
    """
    def explodes(_body, _source):
        raise ValueError("this parser is broken")

    specs = [SourceSpec("shared_0", "https://one.test/feed0", explodes,
                        expected_gap_s=3600, sparse=True,
                        min_interval_s=HOST_FLOOR_S),
             SourceSpec("shared_1", "https://one.test/feed1", parse_rss,
                        expected_gap_s=3600, sparse=True,
                        min_interval_s=HOST_FLOOR_S)]
    won, _ = _run(specs, clock, stages=60)
    assert won["shared_1"] > 0, (
        "the feed behind a raising parser never got a turn; a broken parser "
        "must not own its host")


def test_the_real_source_list_has_a_shared_host_group_to_rotate():
    """If this ever stops being true the rotation is dead code, not a fix."""
    hosts = collections.Counter(
        urlsplit(s.url).netloc for s in NEWS_SOURCES if s.enabled)
    shared = {host: n for host, n in hosts.items() if n > 1}
    assert shared, (
        "no enabled feed shares a host any more, so nothing exercises the "
        "rotation; remove it or the next shared host will be starved silently")
    assert shared.get("api.nhtsa.gov") == 3
    assert "api.nhtsa.gov" in _contended_hosts(
        [s for s in NEWS_SOURCES if s.enabled]), (
        "the three recall feeds declare a 900s floor and must be gated; if "
        "their floor ever drops to 2s or less this stops being true and the "
        "fetcher staggers them instead")
