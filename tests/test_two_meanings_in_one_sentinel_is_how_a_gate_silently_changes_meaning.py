"""``seconds_since_last_close`` returned ``None`` for two opposite facts.

THE MISTAKE
    One sentinel carried both "the market is open, so the calendar imposes no
    floor" -- a measured zero -- and "no close could be found within the
    lookback, so I do not know". The merged implementation returned ``None``
    for both. The unmerged risk branch (Block B) defines the same function with
    the inverted contract: ``0.0`` in session, ``None`` only when the calendar
    fails.

    Today the only caller, :func:`tbot.market_calendar.age_at_least_s`,
    collapses the two on purpose and gets the right answer either way, so
    nothing was visibly broken. That is the whole danger. PRD 4.3 gives
    ``risk.rules.r9_quote_freshness`` this same floor, and a gate that reads
    ``None`` as "nothing to add" waves through precisely the case where the
    calendar failed -- where unknown is not zero. The meaning of the gate would
    have changed with no diff to the gate.

WHY THIS FILE EXISTS RATHER THAN A COMMENT
    Two of the three checks below cannot be satisfied by remembering. The
    contract check pins the return value in each state. The caller check walks
    the AST of every function in ``src`` that calls this function and fails if
    any of them tests the result for truthiness -- because ``0.0`` and ``None``
    are *both falsy*, so ``if since:`` or ``since or 0.0`` re-creates the
    conflation inside the caller after the function stopped having it. That is
    the form the defect would take when Block B merges, and it is the form a
    reviewer is least likely to see.
"""

from __future__ import annotations

import ast
import datetime as dt
import inspect
import pathlib

import pytest

from tbot.market_calendar import ET, age_at_least_s, seconds_since_last_close

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
FUNC = "seconds_since_last_close"

# 2026-09-18 is an ordinary Friday session, 09:30-16:00 ET.
IN_SESSION = dt.datetime(2026, 9, 18, 11, 0, tzinfo=ET)
AFTER_CLOSE = dt.datetime(2026, 9, 18, 22, 21, tzinfo=ET)
# 2026-09-14 09:27:25 ET -- the worst row in the live store, the minute before
# Monday's bell, with Friday's 16:00 close 65.5 hours behind it.
BEFORE_MONDAYS_BELL = dt.datetime(2026, 9, 14, 9, 27, 25, tzinfo=ET)


def test_in_session_is_a_measured_zero_and_not_the_unknown_sentinel():
    """The branch the defect lived in: open must not answer with ``None``."""
    since = seconds_since_last_close(IN_SESSION)

    assert since is not None, (
        "the market is OPEN at 11:00 ET on a Friday, so the calendar's answer "
        "is a measured zero -- there is no floor to apply. Returning None says "
        "'I do not know', which is the same value this function returns when "
        "the calendar could not answer at all. A caller cannot tell the two "
        "apart, and r9_quote_freshness is about to become such a caller")
    assert since == 0.0


def test_only_a_calendar_that_cannot_answer_returns_the_unknown_sentinel():
    """``None`` is reserved for genuine ignorance, and reachable only there."""
    # A lookback of one day cannot reach back past a weekend, so the calendar
    # runs out of room and must say so rather than inventing a floor.
    monday_premarket = seconds_since_last_close(BEFORE_MONDAYS_BELL,
                                                lookback_days=1)
    assert monday_premarket is None, (
        "with a one-day lookback the walk cannot reach Friday's close from "
        "Monday's pre-market, so the honest answer is that there is no floor "
        "to be had")

    # With room to walk, the same instant is a number -- 65.5 hours.
    reached = seconds_since_last_close(BEFORE_MONDAYS_BELL)
    assert reached is not None
    assert 65.0 * 3600 < reached < 66.0 * 3600, reached


def test_the_shut_market_still_measures_the_gap():
    since = seconds_since_last_close(AFTER_CLOSE)
    assert since == pytest.approx(6.35 * 3600, abs=120), since


def test_the_new_contract_leaves_age_at_least_s_answering_exactly_as_before():
    """The reconciliation must be invisible to the caller that exists today.

    ``age_at_least_s`` took ``None`` to mean "nothing to add" and returned the
    claim. Under the new contract the in-session case arrives as ``0.0`` and is
    absorbed by ``max(claimed, 0.0)`` instead -- same answer, by construction
    rather than by a branch that also swallows the unknown case.
    """
    assert age_at_least_s(900.0, IN_SESSION) == 900.0
    assert age_at_least_s(900.0, AFTER_CLOSE) == pytest.approx(22_860, abs=120)
    # A real venue stamp is the thing itself and is never floored.
    assert age_at_least_s(900.0, AFTER_CLOSE, measured=True) == 900.0
    # Nothing to reason about.
    assert age_at_least_s(None, AFTER_CLOSE) is None


def _functions_calling(name: str):
    """Every function in ``src`` whose body calls ``name``, as (path, node)."""
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if node.name == name:
                continue                      # the definition is not a caller
            calls = {
                c.func.id if isinstance(c.func, ast.Name)
                else getattr(c.func, "attr", None)
                for c in ast.walk(node) if isinstance(c, ast.Call)
            }
            if name in calls:
                yield path, node


def _calls_the_floor(node: ast.AST) -> bool:
    """Is this node a call to :data:`FUNC`, plain or attribute-qualified."""
    return (isinstance(node, ast.Call)
            and (getattr(node.func, "id", None) == FUNC
                 or getattr(node.func, "attr", None) == FUNC))


def _assignment_targets(node: ast.AST) -> list[ast.expr]:
    """The targets of every spelling of assignment, not only ``ast.Assign``.

    The first version of this walked ``ast.Assign`` alone, so an annotated
    binding -- ``since: float | None = seconds_since_last_close(now)``, which is
    an ``ast.AnnAssign`` and is how a typed codebase actually writes this --
    never entered the set, and ``if not since:`` two lines below went unseen.
    """
    if isinstance(node, ast.Assign):
        return list(node.targets)
    if isinstance(node, ast.AnnAssign | ast.NamedExpr | ast.AugAssign):
        return [node.target]
    if isinstance(node, ast.For | ast.AsyncFor):
        return [node.target]
    return []


def _names_the_floor_reaches(fn: ast.AST) -> set[str]:
    """Every local name the floor's result is bound to, in ANY spelling.

    The value is searched rather than pattern-matched: ``x = f()``,
    ``x: T = f()``, ``x = f() or 0.0`` and ``x = float(f() or 0)`` all put the
    floor into ``x``, and a truthiness test on ``x`` is the same conflation in
    each. Matching only ``node.value`` being an ``ast.Call`` missed three of
    those four.
    """
    bound: set[str] = set()
    for node in ast.walk(fn):
        targets = _assignment_targets(node)
        value = getattr(node, "value", None) if targets else None
        if value is None or not any(
                _calls_the_floor(c) for c in ast.walk(value)):
            continue
        for target in targets:
            for sub in ast.walk(target):
                if isinstance(sub, ast.Name):
                    bound.add(sub.id)
    return bound


def _floor_defused_at_the_call_site(fn: ast.AST) -> list[str]:
    """``seconds_since_last_close(...) or 0.0`` -- the conflation with no name.

    This is the spelling that actually converts "the calendar could not answer"
    into a zero floor, and it never binds a plain ``Name`` to an ``ast.Call``,
    so a check that only looked at assignment targets walked straight past it.
    The unknown sentinel is swallowed at the call, before anything could test
    it.
    """
    out: list[str] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.BoolOp):
            for v in node.values[:-1]:
                if _calls_the_floor(v):
                    out.append(f"`{FUNC}(...) or ...` short-circuits the "
                               f"unknown sentinel into the right-hand default")
        elif isinstance(node, ast.IfExp) and _calls_the_floor(node.test):
            out.append(f"`... if {FUNC}(...) else ...` tests the call itself "
                       f"for truthiness")
        elif isinstance(node, ast.If | ast.While) and _calls_the_floor(node.test):
            out.append(f"`if {FUNC}(...)` tests the call itself for truthiness")
    return out


def _truthiness_tested_names(fn: ast.AST) -> set[str]:
    """Names this function tests for truthiness rather than against a sentinel."""
    bad: set[str] = set()

    def note(test: ast.AST) -> None:
        if isinstance(test, ast.Name):
            bad.add(test.id)
        elif isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            note(test.operand)
        elif isinstance(test, ast.BoolOp):
            for v in test.values:
                note(v)

    for node in ast.walk(fn):
        if isinstance(node, ast.If | ast.While | ast.IfExp):
            note(node.test)
        elif isinstance(node, ast.BoolOp):
            # `since or 0.0` -- the other spelling of the same conflation.
            for v in node.values[:-1]:
                note(v)
    return bad


def test_no_caller_reads_the_floor_with_a_truthiness_test():
    """``0.0`` and ``None`` are both falsy. ``is None`` is the only safe test.

    The function stopped conflating the two states; this stops a caller from
    starting. It is written against the AST rather than against a string so
    that it keeps working when Block B's ``r9_quote_freshness`` arrives as the
    second caller -- which is the merge this test exists for.

    Both spellings are checked, because the first draft of this test caught
    neither: ``since: float | None = f(now)`` is an ``ast.AnnAssign`` and
    ``since = f(now) or 0.0`` binds an ``ast.BoolOp``, and the draft only
    walked ``ast.Assign`` nodes whose value was an ``ast.Call``. See
    ``test_the_guard_catches_both_spellings_of_the_conflation_not_only_the_plain_one``.
    """
    callers = list(_functions_calling(FUNC))
    assert callers, (
        f"nothing in src calls {FUNC}. A component that is built, tested and "
        f"never called is not a feature -- either a caller was deleted or this "
        f"test is looking in the wrong place")

    offenders = []
    for path, fn in callers:
        where = f"{path.relative_to(SRC)}:{fn.lineno} {fn.name}()"
        for name in sorted(_names_the_floor_reaches(fn)
                           & _truthiness_tested_names(fn)):
            offenders.append(f"{where} tests `{name}` for truthiness")
        for note in _floor_defused_at_the_call_site(fn):
            offenders.append(f"{where} {note}")

    assert not offenders, (
        "a caller of seconds_since_last_close tests its result for truthiness. "
        "0.0 (in session, a measured zero) and None (the calendar could not "
        "answer) are BOTH falsy, so this merges the two states again inside "
        "the caller -- the exact defect the function was just fixed for, moved "
        "one level out. Use `is None`.\n  " + "\n  ".join(offenders))


# The two spellings that walked past the first draft of the guard above, as
# source text. They are compiled and inspected here rather than written into
# `src`, so the proof that the guard bites does not depend on anyone
# remembering to reinstate a defect by hand.
SPELLINGS = {
    "annotated assignment (ast.AnnAssign, not ast.Assign)": f"""
def age_at_least_s(claimed, now):
    since: float | None = {FUNC}(now)
    if not since:
        return claimed
    return max(claimed, since)
""",
    "short-circuit default (ast.BoolOp, not ast.Call)": f"""
def age_at_least_s(claimed, now):
    since = {FUNC}(now) or 0.0
    return max(claimed, since)
""",
    "plain assignment, the spelling the first draft did catch": f"""
def age_at_least_s(claimed, now):
    since = {FUNC}(now)
    if not since:
        return claimed
    return max(claimed, since)
""",
    "tested at the call site, never bound at all": f"""
def age_at_least_s(claimed, now):
    if {FUNC}(now):
        return max(claimed, {FUNC}(now))
    return claimed
""",
}


@pytest.mark.parametrize("spelling", sorted(SPELLINGS))
def test_the_guard_catches_both_spellings_of_the_conflation_not_only_the_plain_one(
        spelling):
    """THE MISTAKE: the guard passed with the defect it is named for, twice.

    ``test_no_caller_reads_the_floor_with_a_truthiness_test`` walked
    ``ast.Assign`` nodes whose ``value`` was an ``ast.Call``. An annotated
    binding is an ``ast.AnnAssign``; ``f(now) or 0.0`` binds an ``ast.BoolOp``.
    Neither name entered the set, so both re-created the conflation with the
    suite at exit 0 -- and the second is the one that actually turns "the
    calendar could not answer" into a zero floor.
    """
    fn = ast.parse(SPELLINGS[spelling]).body[0]
    offenders = sorted(_names_the_floor_reaches(fn)
                       & _truthiness_tested_names(fn))
    offenders += _floor_defused_at_the_call_site(fn)
    assert offenders, (
        f"the guard does not see the conflation spelled as a {spelling}. "
        f"A test that passes with its own defect reinstated is decoration:\n"
        + SPELLINGS[spelling])


def test_the_guard_does_not_fire_on_the_correct_spelling():
    """The counterpart: `is None` must stay clean, or the guard is unusable."""
    fn = ast.parse(f"""
def age_at_least_s(claimed, now):
    since: float | None = {FUNC}(now)
    if since is None:
        return claimed
    return max(claimed, float(since))
""").body[0]
    assert not (_names_the_floor_reaches(fn) & _truthiness_tested_names(fn))
    assert not _floor_defused_at_the_call_site(fn)


def test_the_docstring_states_the_contract_it_is_now_held_to():
    """A contract that lives only in a test is the next thing to drift."""
    doc = inspect.getdoc(seconds_since_last_close) or ""
    assert "0.0" in doc and "None" in doc
    assert "r9_quote_freshness" in doc, (
        "the docstring must name the caller this contract was reconciled for, "
        "so the next person to touch it knows why the sentinel is narrow")
