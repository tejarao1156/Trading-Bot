"""Design DESIGN-webull-primary-chain.md §2 (G3, "cross-check fix").

A real-time book (Webull, production) can sit a few seconds old beside a
delayed one (Cboe, measured 901-915s in the sandbox) that clears the same
1,200s ceiling. Comparing them measures about fifteen minutes of TSLA
trading, not whether the two sources agree about the same instant --
``compare_snapshots`` cannot tell the difference, and ``assess_data`` charges
whatever gap it finds straight to the agreement term: 10% error zeroes a
fifth of a data score that multiplies a confidence which must clear 0.75.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from tbot.data.chain_router import CROSS_CHECK_MAX_AGE_GAP_S, ChainRouter

T0 = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)     # 11:00 ET, in session


def aged(snap, at, age_s):
    """The captured book, presented as a publisher-stamped one ``age_s`` old.

    Stamped (``publisher_stamped=True``) so the ceiling age is exactly the
    number written here -- ``age_at_least_s`` returns a measured claim
    untouched -- matching the pattern already used for this fixture in
    ``tests/test_chain_router.py``.
    """
    return dataclasses.replace(
        snap, snapshot_ts=at - dt.timedelta(seconds=age_s), ingest_ts=at,
        publisher_stamped=True, assumed_delay_s=0.0)


def test_a_realtime_book_was_charged_for_disagreeing_with_a_delayed_one(snapshot):
    """The mistake, reproduced with the exact shape the design describes: a
    3-second-old book and a 900-second one, both inside the 1,200s ceiling."""
    realtime = aged(snapshot, T0, 3.0)
    delayed = aged(snapshot, T0, 900.0)

    router = ChainRouter(
        fetchers=[("webull_chain", lambda n: realtime),
                  ("cboe_delayed", lambda n: delayed)],
        count_tradeable=lambda s: 300)
    sel = router.fetch(T0)

    assert sel.chosen == "webull_chain"
    assert router.agreement is None, (
        "a real-time book and a fifteen-minute-delayed one were compared as "
        "though the fifteen minutes between them were a source disagreement")
    assert sel.sources_agreeing == 1


def test_two_books_at_the_same_delayed_floor_are_still_compared(snapshot):
    """The other half of the fix: it narrows the check, it does not disable
    it. Two books near the SAME ~900s measured floor -- a delayed Webull
    against Cboe -- must still be cross-checked (design §2: "a delayed
    Webull against Cboe is still compared")."""
    a = aged(snapshot, T0, 901.0)
    b = aged(snapshot, T0, 915.0)
    assert abs(901.0 - 915.0) < CROSS_CHECK_MAX_AGE_GAP_S

    router = ChainRouter(
        fetchers=[("webull_chain", lambda n: a), ("cboe_delayed", lambda n: b)],
        count_tradeable=lambda s: 300)
    sel = router.fetch(T0)

    assert sel.sources_agreeing == 2, (
        "two books at the same measured delayed floor must still be "
        "cross-checked -- the fix bounds the gap, it does not turn the check "
        "off")
    assert router.agreement is not None


def test_the_gap_check_reads_the_same_ceiling_age_the_ranking_used(snapshot):
    """The gap must be measured in the same terms as everything else this
    router compares books by -- the calendar-floored ceiling age
    (``_ceiling_age``), not the source's raw, unfloored claim -- or the check
    could pass a pair the rest of the router disagrees is close in age."""
    realtime = aged(snapshot, T0, 3.0)
    just_inside = aged(snapshot, T0, 3.0 + CROSS_CHECK_MAX_AGE_GAP_S - 1.0)
    just_outside = aged(snapshot, T0, 3.0 + CROSS_CHECK_MAX_AGE_GAP_S + 1.0)

    inside_router = ChainRouter(
        fetchers=[("webull_chain", lambda n: realtime),
                  ("cboe_delayed", lambda n: just_inside)],
        count_tradeable=lambda s: 300)
    inside_router.fetch(T0)
    assert inside_router.agreement is not None, (
        "a gap just under the bound was refused")

    outside_router = ChainRouter(
        fetchers=[("webull_chain", lambda n: realtime),
                  ("cboe_delayed", lambda n: just_outside)],
        count_tradeable=lambda s: 300)
    outside_router.fetch(T0)
    assert outside_router.agreement is None, (
        "a gap just over the bound was still recorded as agreement")
