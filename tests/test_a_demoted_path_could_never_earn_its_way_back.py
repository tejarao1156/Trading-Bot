"""BLIND-RUN-REST3.json survivors[73] (learning-rest#4).

opening_drive's confidence gates whether `_opening_drive_intents` (app.py:2967)
offers another trade at all -- refuse the gate and the strategy places no
order, settles no fill, and grades no outcome. `earned_confidence`'s only
inputs past the sample floor are `n` and `wins` off `path_performance`, so a
record that stops growing makes this a PURE function of a FROZEN record: call
it again next cycle with the same `{"n": 30, "wins": 20}` and it returns the
identical answer, forever.

The old code did not distinguish why a record was refused. `admits` refuses
both "the lower bound doesn't clear the base rate" (merely unproven, at this
sample size) and "the lower bound doesn't clear break-even" (nearer to
measurably losing), and both landed on the same
``demoted = max(0.0, min(prior, lower))`` clamp -- despite the module's own
docstring promising "a path that is merely unproven is treated differently
from one that is measurably losing." 20 of 30 (lower 48.8% against a 50% base,
this file's exact finding) got demoted exactly like a strategy that is
genuinely losing money, and had no way left to ever collect observation 31.

Requirement zero, both directions:
  1. the fix must not let a MEASURABLY LOSING record trade unrestrained
     (the guard must still refuse what it always refused); and
  2. it must stop an UNPROVEN record from being locked out of collecting the
     evidence that could someday admit or refute it.
"""
from __future__ import annotations

from tbot.learning.earned import earned_confidence

PRIOR = 0.55
BE = 0.70


def test_a_demoted_path_could_never_earn_its_way_back():
    """The core regression: the exact 20/30 example from the finding.

    Before the fix this record demoted to ~0.488 < PRIOR, `n` and `wins` never
    grow because `_opening_drive_intents` stops offering the trade that would
    grow them, and the SAME call next cycle returns the SAME 0.488 forever --
    a demoted path could never earn its way back. After the fix, an unproven
    record (its own upper bound still clears break-even) keeps the prior and
    keeps trading, so it keeps collecting the observations a verdict needs.
    """
    frozen_record = {"n": 30, "wins": 20}

    first = earned_confidence("opening_drive", PRIOR, frozen_record, break_even=BE,
                              base_rate=0.50)
    again = earned_confidence("opening_drive", PRIOR, frozen_record, break_even=BE,
                              base_rate=0.50)

    assert first.demoted is False, (
        "20/30 (lower 48.8%) is merely unproven, not measurably losing -- "
        "demoting it locks the path out of ever collecting observation 31"
    )
    assert first.confidence == PRIOR
    assert first.adapted is True, (
        "the record WAS evaluated against the gate -- only the demotion is "
        "withheld, so a below-floor path (never evaluated) stays distinct"
    )
    # Calling it again on the SAME frozen record (what happens every cycle
    # while the path is locked out) must not drift or degrade further.
    assert again.confidence == first.confidence
    assert again.demoted is False


def test_the_18_of_30_example_from_the_finding_is_unproven_not_losing():
    """The finding's other example: lower 42.3% against a 50% base."""
    e = earned_confidence("opening_drive", PRIOR, {"n": 30, "wins": 18},
                          break_even=BE, base_rate=0.50)
    assert e.demoted is False
    assert e.confidence == PRIOR


def test_a_measurably_losing_record_still_stays_demoted():
    """Requirement zero, direction one: the guard must still refuse a real
    loser. 8 of 40 (20% observed) cannot plausibly clear a 70% break-even even
    read in the most favourable light its own record supports."""
    e = earned_confidence("opening_drive", PRIOR, {"n": 40, "wins": 8},
                          break_even=BE, base_rate=0.50)
    assert e.demoted is True
    assert e.confidence < PRIOR


def test_beating_the_base_rate_but_not_the_toll_still_stays_demoted():
    """180 of 300 (60% observed) clears the 50% base rate comfortably but, at
    this sample size, cannot plausibly clear a 70% break-even either -- this
    is the "beats the base rate, not the toll" refusal branch, and its own
    upper bound (~65%) still falls short. Still measurably losing money after
    costs, so it must still stay demoted."""
    e = earned_confidence("opening_drive", PRIOR, {"n": 300, "wins": 180},
                          break_even=BE, base_rate=0.50)
    assert e.demoted is True
    assert e.confidence < PRIOR


def test_an_unproven_path_can_actually_earn_its_way_up_once_it_trades_more():
    """End to end: because the unproven record above keeps its prior and keeps
    trading, more graded outcomes can actually accumulate -- and once they
    do, a genuinely winning record still gets admitted and raised, exactly as
    `earned_confidence` always promised for a record that clears the gate."""
    unproven = earned_confidence("opening_drive", PRIOR, {"n": 30, "wins": 20},
                                 break_even=BE, base_rate=0.50)
    assert unproven.demoted is False, "it must be free to keep collecting"

    # The path kept trading and the record grew into a real edge: 75 of 90
    # (lower bound 74.3%) clears the 70% break-even outright.
    grown = earned_confidence("opening_drive", PRIOR, {"n": 90, "wins": 75},
                              break_even=BE, base_rate=0.50)
    assert grown.adapted is True
    assert grown.demoted is False
    assert grown.confidence > PRIOR, "a genuinely strong record must still raise confidence"


def test_the_reason_still_names_the_path_when_unproven():
    e = earned_confidence("opening_drive", PRIOR, {"n": 30, "wins": 20},
                          break_even=BE, base_rate=0.50)
    assert "opening_drive" in e.reason
    assert "unproven" in e.reason.lower() or "not ruled out" in e.reason.lower()


def test_the_unproven_reason_does_not_double_the_path_prefix():
    """review-REST3-11.json MAJOR.

    `admits` already returns a reason built from `f"{claim.name}: ..."`
    (``claim.name`` is this same ``path``), so the unproven branch prepending
    `f"{path}: "` a second time produced
    "opening_drive: opening_drive: lower bound 48.8%..." -- invisible until
    review traced it, because nothing outside this module's own tests ever
    read `Earned.reason`.
    """
    e = earned_confidence("opening_drive", PRIOR, {"n": 30, "wins": 20},
                          break_even=BE, base_rate=0.50)
    assert e.reason.count("opening_drive") == 1, (
        f"the path prefix doubled: {e.reason!r}"
    )
    assert not e.reason.startswith("opening_drive: opening_drive"), e.reason
