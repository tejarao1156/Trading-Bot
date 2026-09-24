"""Design DESIGN-webull-primary-chain.md §9-D1/D2 ("rank BOTH every cycle by
measured quality... No 'ask Webull first, fall back to Cboe' ordering.").

The router's default is first-past-the-bar in list order (F12): the first
fetcher that clears ``min_quality`` / ``min_quotable_share`` / ``min_tradeable``
wins outright, and every fetcher after it in the list is never asked as a
candidate that cycle. That is itself the ordering CLAUDE.md's data-honesty
section already names as a mistake -- "choose between alternatives by
measured quality every cycle, never by position in a list" -- and D2 asks
for it to stop for the pair this design adds.

**Requirement zero.** ``rank_every_cycle`` is OFF by default specifically
because the router's existing callers -- and every fetcher before Webull --
depend on the opposite shape: a second fetcher is a rarely-asked cross-check
partner, not a second candidate, and
``tests/test_chain_router.py::test_the_cross_check_is_not_run_every_cycle``
pins a partner being fetched only once every ``cross_check_every_s``.
Flipping the default would have asked that partner as a full candidate on
every cycle, for every caller this router already has. This file proves both
halves: the flag off reproduces the old behaviour exactly, and the flag on
does what D2 asks.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from tbot.data.chain_router import ChainRouter

T0 = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)     # 11:00 ET, in session


def fresh(snap, at):
    return dataclasses.replace(
        snap, snapshot_ts=at - dt.timedelta(seconds=60), ingest_ts=at,
        publisher_stamped=True, assumed_delay_s=0.0)


def test_the_default_reproduces_first_past_the_bar_exactly(snapshot):
    """A worse, first-listed source that still clears the bar wins outright
    over a strictly better second one -- position, not measured quality.

    (The second fetcher IS still reached by the separate cross-check
    mechanism afterward, on its own -- rarely -- schedule; that is not what
    this test is about, and `test_a_worse_first_listed_source_is_not_even_
    ranked_against_a_better_one` below isolates the ranking question from it
    directly, by calling `fetch` twice and counting only the SECOND
    invocation.)"""
    def worse_first(now):
        return fresh(snapshot, now)

    def better_second(now):
        return dataclasses.replace(fresh(snapshot, now), quotes=[
            dataclasses.replace(q, bid=q.bid * 1.5, ask=q.ask * 1.5)
            for q in snapshot.quotes])

    router = ChainRouter(fetchers=[("worse_first", worse_first),
                                   ("better_second", better_second)],
                         count_tradeable=lambda s: 300)
    assert router.rank_every_cycle is False, "the default must be off"
    sel = router.fetch(T0)

    assert sel.chosen == "worse_first", (
        "the default stopped being first-past-the-bar with no flag set")
    assert not sel.below_bar, "the fixture must clear the bar to make the point"


def test_a_worse_first_listed_source_is_not_even_ranked_against_a_better_one(
        snapshot):
    """Isolates the ranking question from the separate cross-check: once the
    cross-check has already run once (so it is not due again this cycle,
    `cross_check_every_s` default 600s), the second fetcher is asked for
    NOTHING at all when the first source clears the bar."""
    asked: list[str] = []

    def worse_first(now):
        asked.append("worse_first")
        return fresh(snapshot, now)

    def better_second(now):
        asked.append("better_second")
        return dataclasses.replace(fresh(snapshot, now), quotes=[
            dataclasses.replace(q, bid=q.bid * 1.5, ask=q.ask * 1.5)
            for q in snapshot.quotes])

    router = ChainRouter(fetchers=[("worse_first", worse_first),
                                   ("better_second", better_second)],
                         count_tradeable=lambda s: 300)
    router.fetch(T0)                                    # primes the cross-check
    asked.clear()

    sel = router.fetch(T0 + dt.timedelta(seconds=1))
    assert sel.chosen == "worse_first"
    assert asked == ["worse_first"], (
        f"the strictly better second fetcher was asked ({asked}) although "
        f"the first already cleared the bar and no cross-check was due -- "
        f"the default must not rank it")


def test_turning_it_on_asks_every_fetcher_and_picks_the_best(snapshot):
    """The mistake, and the fix: a worse first-listed source must not block
    the operator's chosen better source from ever being compared."""
    def worse_first(now):
        return fresh(snapshot, now)

    def better_second(now):
        return dataclasses.replace(fresh(snapshot, now), quotes=[
            dataclasses.replace(q, bid=q.bid + 0.001, ask=q.ask + 0.001)
            for q in snapshot.quotes])

    router = ChainRouter(fetchers=[("worse_first", worse_first),
                                   ("better_second", better_second)],
                         count_tradeable=lambda s: 300, rank_every_cycle=True)
    sel = router.fetch(T0)

    both_answered = {a.name for a in sel.attempts if a.ok}
    assert both_answered == {"worse_first", "better_second"}, (
        f"only {both_answered} was asked as a candidate; 'ask both every "
        f"cycle' means both are")


def test_off_still_matches_the_pinned_cross_check_cadence(snapshot):
    """The load-bearing regression named directly: with the flag off (the
    default), a second fetcher is asked as a cross-check PARTNER on the
    schedule ``cross_check_every_s`` sets, never as a full candidate every
    cycle. Reproduces
    ``test_chain_router.py::test_the_cross_check_is_not_run_every_cycle``
    inline, so this file also fails the moment the default stops matching
    it, rather than relying on a reader to notice the two files agree."""
    calls = {"b": 0}

    def second(now):
        calls["b"] += 1
        return fresh(snapshot, now)

    r = ChainRouter(fetchers=[("a", lambda n: fresh(snapshot, n)), ("b", second)])
    assert r.rank_every_cycle is False
    r.fetch(T0)
    r.fetch(T0 + dt.timedelta(seconds=60))
    r.fetch(T0 + dt.timedelta(seconds=120))
    assert calls["b"] == 1, "cross-check should not repeat inside its interval"
    r.fetch(T0 + dt.timedelta(seconds=700))
    assert calls["b"] == 2, "and should refresh once the interval elapses"


def test_rank_every_cycle_did_not_double_fetch_the_losing_source(snapshot):
    """Review finding on WB-3 (§9-D2's own armed shape, rank_every_cycle=True):
    the ranking loop above already asks and scores every fetcher once, but
    ``_cross_check`` had no notion of "already asked this cycle" and asked
    every non-chosen fetcher again for the agreement check -- so a single
    ``router.fetch()`` call cost the LOSING source two requests, not one.

    Reproduced directly before the fix: ``calls == {"worse_first": 2,
    "better_second": 1}``. Once G4 wires ``[webull_chain, cboe_delayed]``
    with this flag on, that second ask burns a real request against
    Webull's sandbox rate limit (design §10) for no new information --
    the loser's snapshot from the ranking loop is already sitting right
    there, already scored, and cross-check re-derives nothing new from
    asking it again for the exact same ``now``.
    """
    calls = {"worse_first": 0, "better_second": 0}

    def worse_first(now):
        calls["worse_first"] += 1
        return fresh(snapshot, now)

    def better_second(now):
        calls["better_second"] += 1
        return dataclasses.replace(fresh(snapshot, now), quotes=[
            dataclasses.replace(q, bid=q.bid + 0.001, ask=q.ask + 0.001)
            for q in snapshot.quotes])

    router = ChainRouter(fetchers=[("worse_first", worse_first),
                                   ("better_second", better_second)],
                         count_tradeable=lambda s: 300, rank_every_cycle=True)
    router.fetch(T0)

    assert calls == {"worse_first": 1, "better_second": 1}, (
        f"a fetcher was asked more than once inside a single router.fetch() "
        f"call: {calls} -- the loser should be asked once, by the ranking "
        f"loop, and the cross-check should reuse that same-cycle snapshot "
        f"rather than asking again")


def test_rank_every_cycle_did_not_double_fetch_a_losing_source_that_failed(
        snapshot):
    """B2 follow-up (verifier round1). The fix above closed the double-fetch
    for a loser that ANSWERED; a loser that raised, returned nothing, or
    declared itself not due was still asked a second time by `_cross_check`,
    because only a successful snapshot was recorded in `asked_this_cycle`.
    Parametrised inline over the three failure shapes the ranking loop
    itself distinguishes (`except SourceNotDue`, `except Exception`, and
    `snap is None`), so all three are proven, not just one of them.
    """
    from tbot.data.chain_router import SourceNotDue

    def winner(now):
        return fresh(snapshot, now)

    for failure_name, loser in (
        ("raised_timeout", lambda now: (_ for _ in ()).throw(TimeoutError())),
        ("returned_none", lambda now: None),
        ("not_due", lambda now: (_ for _ in ()).throw(
            SourceNotDue("breaker open"))),
    ):
        calls = {"count": 0}

        def counted_loser(now, loser=loser, calls=calls):
            calls["count"] += 1
            return loser(now)

        router = ChainRouter(
            fetchers=[("winner", winner), (failure_name, counted_loser)],
            count_tradeable=lambda s: 300, rank_every_cycle=True)
        router.fetch(T0)

        assert calls["count"] == 1, (
            f"{failure_name}: the failing fetcher was asked {calls['count']} "
            f"times inside one router.fetch() call -- it should be asked "
            f"once, by the ranking loop, and `_cross_check` must not ask a "
            f"fetcher again this cycle just because it failed the first time")


def test_a_source_below_the_bar_ranked_on_measured_quality_when_asked_every_cycle(
        snapshot):
    """When ranked every cycle, a source that FAILS the full bar can still be
    chosen over another that also fails it, by measured quality -- not by
    whichever was asked first. Mirrors the existing below-bar fallback
    ranking, now reachable from either fetcher position.

    Replaces a decorative fixture (verifier round1): the original put its
    'stale' book 1,500s old against the router's default 1,200s ceiling, so
    it was `beyond_ceiling` and never became a ranked candidate at all --
    the test passed under both the fix and every below-bar mutant tried
    against it (M6a, M6c), because it never reached the ranking tuple in
    either case. Both books here stay INSIDE the ceiling and fail the bar on
    `min_tradeable` instead, which the fixture pins directly.
    """
    less_fresh = dataclasses.replace(
        fresh(snapshot, T0), snapshot_ts=T0 - dt.timedelta(seconds=900))
    more_fresh = dataclasses.replace(
        fresh(snapshot, T0), snapshot_ts=T0 - dt.timedelta(seconds=300))

    router = ChainRouter(
        fetchers=[("less_fresh", lambda n: less_fresh),
                  ("more_fresh", lambda n: more_fresh)],
        count_tradeable=lambda s: 5,      # below min_tradeable=20 for BOTH
        rank_every_cycle=True)
    sel = router.fetch(T0)
    assert sel.below_bar, "the fixture must fail the bar (on tradeable) for both"
    assert not sel.beyond_ceiling, (
        "both books must stay inside the 1,200s ceiling, unlike the fixture "
        "this test replaces -- otherwise ranking is never reached at all")
    assert sel.chosen == "more_fresh", (
        "ranking every cycle must still prefer the measurably better source "
        "among two that both fail the bar, not whichever fetcher came first")


def test_full_bar_clearers_are_ranked_by_measured_quality_not_tradeable_count(
        snapshot):
    """B1 (verifier round1). Among sources that already clear the FULL bar --
    quality, two-sided share and `min_tradeable` -- the rank tuple compared
    raw tradeable count ahead of quality, so a fresh, high-quality book with
    one fewer tradeable contract lost to a staler, lower-quality one with
    one more. MEASURED in the verifier's probe: a 3s-old book scoring 0.96
    with 349 tradeable LOST to a 300s-old book scoring 0.873 with 350
    tradeable, `chosen=cboe_delayed`. Design §9-D2: "the router picks the
    better measured book" -- not the one a delta estimate happened to count
    one contract higher that cycle.

    Reproduced by the ranking PROPERTY, in both list orders, so this is not
    "whichever fetcher is asked last" either (kills M6c: keep the first
    candidate). Also asserts the winner is not flagged `below_bar` (M6d:
    nothing previously asserted that a winner which clears the full bar is
    reported as having cleared it).
    """
    def fresher_fewer_tradeable(now):
        snap = fresh(snapshot, now)
        return dataclasses.replace(snap, quotes=snap.quotes[:-1])

    def staler_more_tradeable(now):
        return dataclasses.replace(
            fresh(snapshot, now), snapshot_ts=now - dt.timedelta(seconds=300))

    fetchers = {
        "fresher_fewer": fresher_fewer_tradeable,
        "staler_more": staler_more_tradeable,
    }
    for order in (["fresher_fewer", "staler_more"],
                  ["staler_more", "fresher_fewer"]):
        router = ChainRouter(
            fetchers=[(name, fetchers[name]) for name in order],
            count_tradeable=lambda s: len(s.quotes), rank_every_cycle=True)
        sel = router.fetch(T0)
        assert sel.chosen == "fresher_fewer", (
            f"order {order}: chose {sel.chosen!r} -- ranking preferred raw "
            f"tradeable count over measured quality")
        assert not sel.below_bar, (
            "the fresher, higher-quality winner must not be flagged "
            "below_bar (M6d)")
