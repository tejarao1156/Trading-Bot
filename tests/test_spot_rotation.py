"""The rotating spot provider, and the reasons each rule exists.

The correction that prices a fifteen-minute-old book depends entirely on this
one number being live and right. Every rule here is a measurement or a rule this
repository already paid for.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tbot.data.spot import (
    MAX_READING_AGE_S,
    RotatingSpot,
    SpotReading,
    nasdaq_allowed,
)

T0 = dt.datetime(2026, 9, 11, 14, 0, tzinfo=dt.UTC)


def _rot(*prices):
    """One source per price; each returns its own constant."""
    return RotatingSpot(sources=[(f"s{i}", (lambda p=p: p))
                                 for i, p in enumerate(prices)])


# ------------------------------------------------------------- rotation
def test_exactly_one_source_is_asked_per_poll():
    """Asking every source every minute is how this project lost Yahoo.

    It returned 429 to every request from 2026-09-04 and has not stopped. One
    host per cycle keeps each one at a request every N minutes.
    """
    calls = []

    def make(name, price):
        def f():
            calls.append(name)
            return price
        return f

    r = RotatingSpot(sources=[("a", make("a", 100.0)),
                              ("b", make("b", 101.0)),
                              ("c", make("c", 102.0))])
    r.poll(T0)
    assert calls == ["a"], "a poll must ask exactly one source"
    r.poll(T0 + dt.timedelta(seconds=60))
    r.poll(T0 + dt.timedelta(seconds=120))
    assert calls == ["a", "b", "c"], "and the next one each time, in turn"
    r.poll(T0 + dt.timedelta(seconds=180))
    assert calls == ["a", "b", "c", "a"], "then wrap"


def test_every_sources_last_reading_still_votes_even_though_only_one_was_asked():
    """Rotation is about *asking*, not about forgetting.

    If only the polled source counted, the consensus would be one reading and
    the agreement check -- the thing that decides whether a mark may be
    corrected at all -- would never have a second opinion.
    """
    r = _rot(100.0, 101.0, 102.0)
    for i in range(3):
        r.poll(T0 + dt.timedelta(seconds=60 * i))
    fresh = r.fresh(T0 + dt.timedelta(seconds=120))
    assert len(fresh) == 3
    assert r.consensus(T0 + dt.timedelta(seconds=120)) == pytest.approx(101.0)


# ------------------------------------------------------------- the vote
def test_the_consensus_is_a_median_so_one_bad_tick_cannot_move_it():
    """A mean moves on every bad print; a median of three does not move at all.

    That is the entire reason to run a third source rather than two.
    """
    r = _rot(100.0, 100.10, 250.0)          # one source printing nonsense
    for i in range(3):
        r.poll(T0 + dt.timedelta(seconds=60 * i))
    now = T0 + dt.timedelta(seconds=120)
    assert r.consensus(now) == pytest.approx(100.10)
    assert r.consensus(now) < 101.0, "a mean would have been dragged to ~150"


def test_a_single_source_is_uncorroborated_rather_than_in_perfect_agreement():
    """`None`, never 0.0.

    `freshmark` refuses to correct a mark on an uncorroborated spot. Reporting
    0.0 disagreement for one source would be a measurement nobody made, and it
    would switch the correction on with no second opinion behind it.
    """
    r = _rot(100.0, 101.0)
    r.poll(T0)
    now = T0 + dt.timedelta(seconds=10)
    assert len(r.fresh(now)) == 1
    assert r.disagreement(now) is None
    assert "uncorroborated" in r.describe(now)


def test_disagreement_is_the_widest_gap_across_the_fresh_sources():
    r = _rot(100.0, 100.40, 100.90)
    for i in range(3):
        r.poll(T0 + dt.timedelta(seconds=60 * i))
    now = T0 + dt.timedelta(seconds=120)
    assert r.disagreement(now) == pytest.approx(0.90)


def test_a_reading_that_missed_its_whole_turn_stops_voting():
    """A stale price voting against fresh ones inverts the agreement check.

    The window is one full rotation plus a cycle's slack, so a source only
    drops out after it has actually failed its turn.
    """
    r = _rot(100.0, 101.0)
    r.poll(T0)                                   # s0 at T0
    r.poll(T0 + dt.timedelta(seconds=60))        # s1 at T0+60
    # Measured from the OLDER reading, so s0 (age 181s) drops and s1 (121s)
    # survives. Anchoring on the newer one ages both out and proves nothing.
    late = T0 + dt.timedelta(seconds=MAX_READING_AGE_S + 1)
    fresh = r.fresh(late)
    assert [x.source for x in fresh] == ["s1"], "the T0 reading must have aged out"
    assert r.disagreement(late) is None, "one fresh source is uncorroborated"


# ------------------------------------------------------- absent is absent
def test_a_failing_source_is_absent_from_the_vote_rather_than_taking_it_down():
    """A cycle never raises, and a broken vendor must not remove the others."""
    def boom():
        raise RuntimeError("vendor down")

    r = RotatingSpot(sources=[("bad", boom), ("good", lambda: 100.0)])
    assert r.poll(T0) is None
    assert r.poll(T0 + dt.timedelta(seconds=60)) is not None
    now = T0 + dt.timedelta(seconds=60)
    assert [x.source for x in r.fresh(now)] == ["good"]


@pytest.mark.parametrize("bad", [None, 0.0, -1.0, float("nan"),
                                 float("inf"), "oops"])
def test_an_unusable_price_never_becomes_a_reading(bad):
    """Unknown is not zero, and a non-finite price is not a price.

    A zero spot reaching the correction turns a $5.00 mid into $190.00 --
    $18,500 on one contract -- which is why `freshmark._usable` exists and why
    nothing unusable may get this far.
    """
    r = RotatingSpot(sources=[("s", lambda: bad)])
    assert r.poll(T0) is None
    assert r.fresh(T0) == []
    assert r.consensus(T0) is None


def test_no_sources_at_all_is_a_refusal_not_a_crash():
    r = RotatingSpot()
    assert r.poll(T0) is None
    assert r.consensus(T0) is None
    assert r.disagreement(T0) is None
    assert "no live spot" in r.describe(T0)


# ------------------------------------------------------------ permission
def test_a_host_that_says_disallow_all_is_off_unless_the_operator_says_otherwise():
    """`api.nasdaq.com` publishes `User-agent: * / Disallow: /`.

    That is the same blanket prohibition that disables every Yahoo source here.
    Its own comment says the intent is to stop search-engine indexing rather
    than API use, so the position is arguable -- and the standing rule resolves
    an arguable position by disabling. This mirrors `TBOT_ALLOW_YAHOO` exactly.
    """
    assert nasdaq_allowed({}) is False
    assert nasdaq_allowed({"TBOT_ALLOW_NASDAQ": ""}) is False
    assert nasdaq_allowed({"TBOT_ALLOW_NASDAQ": "0"}) is False
    assert nasdaq_allowed({"TBOT_ALLOW_NASDAQ": "false"}) is False
    for yes in ("1", "true", "TRUE", "yes", "on"):
        assert nasdaq_allowed({"TBOT_ALLOW_NASDAQ": yes}) is True


def test_the_reading_carries_its_own_source_so_provenance_travels():
    r = SpotReading(price=100.0, source="stockanalysis", at=T0)
    assert r.source == "stockanalysis"
    assert r.age_s(T0 + dt.timedelta(seconds=30)) == pytest.approx(30.0)
    # A clock that goes backwards is never a negative age.
    assert r.age_s(T0 - dt.timedelta(seconds=30)) == 0.0
