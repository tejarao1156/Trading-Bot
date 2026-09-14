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
    MIN_POLL_INTERVAL_S,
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


# ------------------------------------------------- a source's own error bar
def test_a_source_may_answer_with_its_own_error_bar_and_the_reading_keeps_it():
    """Pyth publishes a confidence band with every price.

    A source that states its own uncertainty and a caller that stores only the
    midpoint is "unknown is not zero" run backwards: the number arrives
    carrying how sure the publisher is, and throwing that away reports it as
    certain. `poll` takes either a bare price or an object with `.price` and
    `.conf`, so a source that measures its own error can say so.
    """
    class _WithBand:
        price = 360.4950
        conf = 0.03

    r = RotatingSpot(sources=[("pyth", lambda: _WithBand())])
    reading = r.poll(T0)
    assert reading.price == pytest.approx(360.4950)
    assert reading.conf == pytest.approx(0.03)
    assert "0.03" in r.describe(T0), "the band is shown, not hidden"


def test_a_source_with_no_band_reports_none_rather_than_a_zero_one():
    """stockanalysis publishes no error bar. That is unknown, not zero.

    Recording 0.0 would claim the vendor asserted perfect certainty, which it
    never did -- the same defect as reading Yahoo's absent bid size as a size
    of zero and making every order unfillable.
    """
    r = _rot(360.50)
    reading = r.poll(T0)
    assert reading.conf is None
    assert "+/-" not in r.describe(T0)


# --------------------------------------------- corroborating an outside price
def test_gap_against_measures_an_outside_price_against_the_live_sources():
    """What `freshmark` actually needs.

    The number the correction moves *towards* is the chain snapshot's own
    underlying -- same vendor as the book, so nothing is mixed inside the
    snapshot. What this class supplies is the second opinion that decides
    whether that number may be trusted, and that is a gap between the
    snapshot's price and the live sources, not a gap among the live sources
    alone.
    """
    r = _rot(360.50, 360.70)
    r.poll(T0)
    r.poll(T0 + dt.timedelta(seconds=60))
    now = T0 + dt.timedelta(seconds=60)
    # Widest, not nearest: a corroboration check that quotes its friendliest
    # source is not a check.
    assert r.gap_against(360.40, now) == pytest.approx(0.30)
    assert r.gap_against(360.60, now) == pytest.approx(0.10)


def test_gap_against_is_none_when_there_is_nothing_left_to_corroborate_with():
    """`None` means uncorroborated, and freshmark refuses on it.

    Never 0.0: a snapshot price compared against no live source at all has not
    been checked, and reporting perfect agreement would switch the correction
    on with nothing behind it.
    """
    r = _rot(360.50)
    assert r.gap_against(360.50, T0) is None, "nothing polled yet"
    r.poll(T0)
    stale = T0 + dt.timedelta(seconds=MAX_READING_AGE_S + 1)
    assert r.gap_against(360.50, stale) is None, "the only reading aged out"


@pytest.mark.parametrize("bad", [None, 0.0, -1.0, float("nan"), float("inf")])
def test_gap_against_an_unusable_price_is_uncorroborated_not_a_huge_number(bad):
    """A gap of 360 dollars would read as violent disagreement.

    It is not disagreement; it is a missing input, and the two must not look
    the same to the guard that reads them.
    """
    r = _rot(360.50)
    r.poll(T0)
    assert r.gap_against(bad, T0) is None


# ------------------------------------- a reading that cost no extra request
def test_a_reading_already_fetched_elsewhere_joins_the_vote_without_asking():
    """The dashboard already fetches stockanalysis every cycle.

    Adding it to the rotation as a *source* would ask the same host a second
    time for a price the process is already holding -- more requests for no
    more information, from the one project that has already been 429'd off a
    vendor for exactly that. `note` records what was fetched elsewhere.
    """
    calls = []

    def _pyth():
        calls.append("pyth")
        return 360.50

    r = RotatingSpot(sources=[("pyth", _pyth)])
    r.poll(T0)
    r.note("stockanalysis", 360.70, T0)
    assert calls == ["pyth"], "noting a reading asks nobody"
    assert {x.source for x in r.fresh(T0)} == {"pyth", "stockanalysis"}
    assert r.disagreement(T0) == pytest.approx(0.20)


@pytest.mark.parametrize("bad", [None, 0.0, -1.0, float("nan"), "oops"])
def test_a_noted_price_is_validated_exactly_like_a_polled_one(bad):
    r = RotatingSpot()
    assert r.note("stockanalysis", bad, T0) is None
    assert r.fresh(T0) == []


# ------------------------------------------- the operator's request budget
def _counting(name, price):
    """A source that records every time it is actually asked."""
    calls = []

    def f():
        calls.append(name)
        return price
    return calls, f


def test_a_source_polled_at_T_is_not_asked_again_at_T_plus_60_only_at_T_plus_120():
    """The operator's Pyth quota has to last the session.

    Rotation alone asks one source per cycle, so with Pyth the only keyed source
    a 60-second loop asks it about 390 times across a 6.5-hour session. The
    operator states Pyth's bandwidth is limited and asked for the interval to be
    doubled: at 120 seconds it is about 195.

    T+120 exactly, not T+121. The gate is "at least this long has passed", and a
    strict comparison would slip a whole cycle every time a poll landed on the
    boundary -- which, on a loop whose period is a divisor of the interval, is
    every single time.
    """
    calls, f = _counting("pyth", 360.50)
    r = RotatingSpot(sources=[("pyth", f)], min_interval_s=120.0)

    r.poll(T0)
    assert calls == ["pyth"]
    r.poll(T0 + dt.timedelta(seconds=60))
    assert calls == ["pyth"], "asked again inside the interval"
    r.poll(T0 + dt.timedelta(seconds=119))
    assert calls == ["pyth"], "one second early is still early"
    r.poll(T0 + dt.timedelta(seconds=120))
    assert calls == ["pyth", "pyth"], "and due on the boundary, not after it"


def test_the_default_interval_is_the_one_the_operator_asked_for():
    """120 seconds, and a RotatingSpot built with no argument uses it."""
    assert MIN_POLL_INTERVAL_S == 120.0
    assert RotatingSpot().min_interval_s == MIN_POLL_INTERVAL_S


def test_a_source_that_is_not_due_is_skipped_so_the_cycle_is_not_wasted():
    """Honour the interval by not asking, never by waiting.

    A `Crawl-delay: 600` honoured with `time.sleep` stopped this whole trading
    loop for ten minutes -- 8 of 22 live cycles took 601 seconds against a
    60-second budget -- so a source on a timer must cost nothing at all. The
    next source in rotation is tried instead, and the skipped one keeps its
    place rather than losing its slot.
    """
    a_calls, a = _counting("a", 360.50)
    b_calls, b = _counting("b", 360.60)
    r = RotatingSpot(sources=[("a", a), ("b", b)], min_interval_s=120.0)

    r.poll(T0)                                    # a
    r.poll(T0 + dt.timedelta(seconds=60))         # b
    assert (a_calls, b_calls) == (["a"], ["b"])

    # Neither is due, and the cycle costs nothing rather than blocking.
    assert r.poll(T0 + dt.timedelta(seconds=90)) is None
    assert (a_calls, b_calls) == (["a"], ["b"])

    # a comes due first, and is taken even though the turn had moved past it.
    reading = r.poll(T0 + dt.timedelta(seconds=120))
    assert reading is not None and reading.source == "a"
    assert (a_calls, b_calls) == (["a", "a"], ["b"])


def test_a_request_that_failed_still_spends_the_interval():
    """The budget is requests made, not readings obtained.

    Keying the gate off the last successful reading would leave a failing host
    asked every single cycle -- the one host least able to take it, and the
    behaviour a per-host breaker exists to stop.
    """
    calls = []

    def boom():
        calls.append("x")
        raise RuntimeError("vendor down")

    r = RotatingSpot(sources=[("x", boom)], min_interval_s=120.0)
    assert r.poll(T0) is None
    r.poll(T0 + dt.timedelta(seconds=60))
    assert calls == ["x"], "a failure must not license an immediate retry"
    r.poll(T0 + dt.timedelta(seconds=120))
    assert calls == ["x", "x"]


def test_a_gated_source_keeps_voting_until_its_next_turn():
    """Gating the *asking* must not silently gate the *voting* too.

    The arithmetic is in MAX_READING_AGE_S's own docstring: a source becomes due
    `MIN_POLL_INTERVAL_S` after its last ask and is asked at the first cycle at
    or after that, so with N sources on a 60-second loop the worst gap between
    two asks is `interval + N x 60`. The reading has to outlive that, or a
    source would age out of the vote while waiting for permission to speak, and
    the spot would read as uncorroborated on the cycles the gate itself created.
    """
    worst_gap = MIN_POLL_INTERVAL_S + 2 * 60.0
    assert worst_gap < MAX_READING_AGE_S, (
        f"a reading dies at {MAX_READING_AGE_S:.0f}s and its source cannot be "
        f"asked again for up to {worst_gap:.0f}s")

    calls, f = _counting("pyth", 360.50)
    r = RotatingSpot(sources=[("pyth", f)], min_interval_s=MIN_POLL_INTERVAL_S)
    r.poll(T0)
    r.note("stockanalysis", 360.60, T0)
    # Every cycle up to the next ask: the polled source is still in the vote,
    # so the spot stays corroborated rather than falling to one reading.
    for seconds in range(60, int(MIN_POLL_INTERVAL_S) + 1, 60):
        at = T0 + dt.timedelta(seconds=seconds)
        r.poll(at)
        r.note("stockanalysis", 360.60, at)
        assert {x.source for x in r.fresh(at)} == {"pyth", "stockanalysis"}
        assert r.disagreement(at) is not None
    assert calls == ["pyth", "pyth"], "asked exactly twice across 120 seconds"
