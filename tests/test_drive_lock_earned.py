"""DRIVE-LOCK (LEARN-6 / LEARN-2, 21 Nov 2026), the pure half: ``earned_confidence(..., judged=)``.

The mistake. ``opening_drive`` was judged at 31 independent windows (10 right) and refused: confidence 0.186
against the 0.33 acting bar. Below 30 windows ``earned_confidence`` returns the PRIOR, 0.55, on purpose ("so a
strategy can learn by trading"). So a later change that moves the count by two (a window rule, a degraded-session
rule, a damaged lesson row, a withdrawn path) sent the drive back to 0.55, which clears the bar. The operator
chose option (a) of plan line 61: "judged on 30+ trades and refused stays refused". These tests pin the pure
function; ``tests/test_drive_lock_loop.py`` pins where the judged record is kept.
"""
from __future__ import annotations

import pytest

from tbot.learning import earned as earned_module
from tbot.learning.earned import earned_confidence
from tbot.learning.evidence import MIN_INDEPENDENT

PRIOR = 0.55
BE = 0.70
BAR = 0.33          # learning_act_threshold on the live bot
PATH = "opening_drive"


def _mark(n: int, wins: int, floor: int = MIN_INDEPENDENT) -> dict:
    return {"n": n, "wins": wins, "floor": floor, "seen_at": "2026-11-21T20:00:00+00:00", "seen_by": "boot"}


def _gate(performance, judged=None):
    return earned_confidence(PATH, PRIOR, performance, break_even=BE, judged=judged)


# The live record and the cliff, measured at the join head: 29 -> 0.55, 30 -> 0.167, 31 -> 0.186.
def test_the_cliff_the_lock_exists_for():
    assert _gate({"n": 29, "wins": 9}).confidence == PRIOR
    assert _gate({"n": 30, "wins": 9}).confidence == pytest.approx(0.167, abs=0.001)
    assert _gate({"n": 31, "wins": 10}).confidence == pytest.approx(0.186, abs=0.001)


def test_a_drop_in_the_drives_graded_count_returned_it_to_its_prior():
    """31 windows judged and refused, then the count falls: 29, a missing record, an empty one, a record that will
    not parse and one that cannot be true. None of them may return the drive to the 0.55 that clears the bar."""
    judged = _mark(31, 10)
    for dropped in ({"n": 29, "wins": 9}, {"n": 0, "wins": 0}, {"n": 12, "wins": 4}, None, {},
                    {"n": "lots", "wins": 2}, {"n": 3, "wins": 9}):
        without = _gate(dropped)
        held = _gate(dropped, judged)
        assert without.confidence == PRIOR, f"the control moved for {dropped!r}: the test proves nothing"
        assert held.confidence < BAR, f"a record of {dropped!r} returned the refused drive to {held.confidence}"
        assert held.confidence == pytest.approx(0.186, abs=0.001), held
        assert held.adapted is True and held.demoted is True, held


def test_the_hold_is_the_judgement_of_the_marked_record_not_an_invented_number():
    """The held confidence is ``earned_confidence`` on the marked record: the same arithmetic, no typed 0.0."""
    for n, wins in ((30, 9), (31, 10), (45, 12)):
        marked = _gate({"n": n, "wins": wins})
        held = _gate({"n": 7, "wins": 2}, _mark(n, wins))
        assert held.confidence == pytest.approx(marked.confidence), (n, wins)
        assert held.lower_bound == pytest.approx(marked.lower_bound)


def test_the_held_reason_named_the_path_twice():
    """`admits` already starts its reason with the path name; prepending it again made
    "opening_drive: opening_drive:" once (the comment in earned.py). The held reason says it once."""
    held = _gate({"n": 29, "wins": 9}, _mark(31, 10))
    assert held.reason.count(PATH) == 1, held.reason
    assert "31" in held.reason and "refused" in held.reason and "29" in held.reason, held.reason
    assert "does not return it to its prior" in held.reason, held.reason
    gone = _gate(None, _mark(31, 10))
    assert gone.reason.count(PATH) == 1 and "missing or unreadable" in gone.reason, gone.reason


def test_a_never_judged_strategy_was_stopped_from_learning_by_trading():
    """The deadlock the floor avoids: a strategy with no judged record keeps its prior at every count from 0 to
    29 and keeps trading. The lock must not touch it."""
    for n in range(0, MIN_INDEPENDENT):
        e = _gate({"n": n, "wins": n // 3})
        assert e.confidence == PRIOR and e.adapted is False, (n, e)
    assert _gate(None).confidence == PRIOR and _gate({}).confidence == PRIOR
    for junk in (None, {}, "x", [], {"n": 31}, {"n": 31, "wins": 10}, _mark(31, 10) | {"n": "x"}):
        # a mark that is not a valid record is not a judgement: the prior stands
        assert _gate({"n": 5, "wins": 1}, junk).confidence == PRIOR, junk


def test_a_mark_that_was_not_a_refusal_held_the_path():
    """"Unproven, not losing" keeps its prior and keeps trading (test_a_demoted_path_could_never_earn_its_way_back).
    A mark of such a record must not hold it: the lock is for a proven loser."""
    judged = _mark(30, 20)              # lower bound under the base rate, upper bound over the 0.70 break-even
    assert _gate({"n": 30, "wins": 20}).demoted is False, "the premise: this record keeps its prior"
    held = _gate({"n": 29, "wins": 19}, judged)
    assert held.confidence == PRIOR and held.adapted is False, held
    admitted = _mark(200, 170)
    assert _gate({"n": 200, "wins": 170}).confidence > PRIOR, "the premise: this record is admitted"
    assert _gate({"n": 10, "wins": 8}, admitted).confidence == PRIOR


def test_a_record_at_or_over_the_floor_ignores_the_mark():
    """Differential: from 30 windows the function is what it was, with or without a mark. A better record at the
    floor is judged on its own merits and can re-earn."""
    for n, wins in ((30, 9), (31, 10), (40, 33), (200, 170), (60, 20)):
        a = _gate({"n": n, "wins": wins})
        b = _gate({"n": n, "wins": wins}, _mark(31, 10))
        assert b == a, (n, wins, a, b)
    assert _gate({"n": 40, "wins": 33}, _mark(31, 10)).confidence >= PRIOR


def test_the_floor_was_raised_and_the_drive_was_unlocked(monkeypatch):
    """The mark carries the floor it was judged at. Raising MIN_INDEPENDENT must not un-judge a path. Fix round
    (review SF3): the REAL floor is the one `evidence.admits` reads, so both names are patched; the first form of this
    test patched only `earned`'s own copy and passed on code that was unlocked by a real raise."""
    monkeypatch.setattr(earned_module, "MIN_INDEPENDENT", 40)
    monkeypatch.setattr("tbot.learning.evidence.MIN_INDEPENDENT", 40)
    assert _gate({"n": 31, "wins": 10}).confidence == PRIOR, "the premise: 31 is under the raised floor"
    held = _gate({"n": 31, "wins": 10}, _mark(31, 10, floor=30))
    assert held.confidence == pytest.approx(0.186, abs=0.001) and held.demoted


def test_a_mark_judged_below_its_own_floor_held_the_path():
    """A mark whose n is under its own floor is not a judgement at the floor."""
    assert _gate({"n": 5, "wins": 1}, _mark(29, 9)).confidence == PRIOR
    assert _gate({"n": 5, "wins": 1}, _mark(31, 10, floor=0)).confidence == PRIOR
    assert _gate({"n": 5, "wins": 1}, _mark(31, 40)).confidence == PRIOR, "wins above n cannot be true"
    assert _gate({"n": 5, "wins": 1}, _mark(31, -1)).confidence == PRIOR
    assert _gate({"n": 5, "wins": 1}, _mark(31, True)).confidence == PRIOR, "a bool is not a count"


def test_a_corrupt_floor_mark_raised_in_the_drive_gate():
    """Never raises: a mark of the wrong shape is ignored, not trusted and not fatal."""
    for junk in ("x", 7, [1, 2], {"n": "x", "wins": 1, "floor": 30}, {"n": float("inf"), "wins": 1, "floor": 30},
                 {"n": 31, "wins": float("nan"), "floor": 30}, {"n": None}, {"floor": 30}, {}):
        for perf in (None, {}, {"n": 29, "wins": 9}, {"n": "x"}):
            e = _gate(perf, junk)
            assert e.confidence == PRIOR, (junk, perf, e)


def test_the_hold_inside_earned_confidence_never_raises_on_a_fault(monkeypatch):
    """A fault in the hold itself gives today's answer (the prior), never an exception."""
    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(earned_module, "_verdict_on", boom)
    assert _gate({"n": 29, "wins": 9}, _mark(31, 10)).confidence == PRIOR


def test_the_earned_confidence_source_still_does_not_read_the_net():
    """test_a_paths_net_is_not_what_earned_confidence_refuses_on: no code of this module reads ``net_after_costs`` (the
    docstring of `earned_confidence` names the key in prose and may keep doing so; the code must not)."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(earned_module))
    for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
        body = fn.body[1:] if (fn.body and isinstance(fn.body[0], ast.Expr)
                               and isinstance(fn.body[0].value, ast.Constant)) else fn.body
        for stmt in body:
            for node in ast.walk(stmt):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    assert "net_after_costs" not in node.value, (fn.name, node.lineno)
                if isinstance(node, ast.Attribute):
                    assert node.attr != "net_after_costs", (fn.name, node.lineno)


def test_judged_is_an_optional_keyword_with_no_effect_by_default():
    import inspect
    sig = inspect.signature(earned_confidence)
    assert sig.parameters["judged"].kind is inspect.Parameter.KEYWORD_ONLY
    assert sig.parameters["judged"].default is None


# Fix round, 22 Nov 2026, review finding SF3: the mark judges at its OWN floor.
def test_a_raise_of_the_real_floor_unjudged_the_drive(monkeypatch):
    """The review's probe: with the real floor (`evidence.MIN_INDEPENDENT`, which `admits` reads) raised from 30 to 40
    a record of 29 and the mark {31, 10, floor 30} gave 0.55, unlocked. The earlier test patched only `earned`'s own
    copy of the name, so it passed on the shipped code."""
    monkeypatch.setattr("tbot.learning.evidence.MIN_INDEPENDENT", 40)
    monkeypatch.setattr(earned_module, "MIN_INDEPENDENT", 40)
    assert _gate({"n": 31, "wins": 10}).confidence == PRIOR, "the premise: 31 is under the raised floor"
    for perf in ({"n": 29, "wins": 9}, {"n": 35, "wins": 11}, None, {}, {"n": "x"}):
        held = _gate(perf, _mark(31, 10))
        assert held.confidence == pytest.approx(0.186, abs=0.001) and held.demoted, (perf, held)


def test_the_mark_judges_at_its_own_floor_not_the_modules(monkeypatch):
    """The same arithmetic, the mark's own floor: a mark made at floor 20 (n = 25) is judged at 20 even though the
    module floor is 30."""
    mark = {"n": 25, "wins": 6, "floor": 20}
    held = _gate({"n": 3, "wins": 1}, mark)
    assert held.demoted and held.confidence < BAR, held
    plain = _gate({"n": 25, "wins": 6})
    assert plain.confidence == PRIOR, "the premise: 25 windows are under the module floor"
