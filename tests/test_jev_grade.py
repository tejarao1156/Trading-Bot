"""Grading a Jev view against recorded prices, in code, never from story time (LLM-JEV).

Every test is named after the mistake it prevents. All instants are built in
Eastern and are timezone-aware; 5 Oct 2026 is a Monday and an ordinary 09:30-16:00
session.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib

import pytest
from _llm_gate_support import MON, et

from tbot.agents.schemas import YesNo
from tbot.llm import jev_grade
from tbot.llm.hours import Phase
from tbot.llm.jev_grade import GradeState, SpotPoint, grade
from tbot.market_calendar import ET, session_for

SESSION = session_for(MON)
CLOSE_NOW = et(16, 30)


def pt(hh, mm, spot, ss=0, *, age=5, measured=True) -> SpotPoint:
    return SpotPoint(et(hh, mm, ss), spot, age, measured)


def tape(start_hh, start_mm, minutes, base=100.0, drift=0.0, step=1) -> list[SpotPoint]:
    t0 = et(start_hh, start_mm)
    return [SpotPoint(t0 + dt.timedelta(minutes=i), base + drift * i, 5, True)
            for i in range(0, minutes + 1, step)]


def run(word=YesNo.YES, phase=Phase.SESSION, answered=None, points=None, now=CLOSE_NOW):
    return grade(word=word, phase=phase, answered_at=answered or et(10, 0),
                 points=points if points is not None else [], session=SESSION, now=now)


# ------------------------------------------------------------------- the anchor
def test_a_model_view_was_filled_at_the_story_time_instead_of_the_first_fresh_price():
    """A pre-open answer given at 07:45 is entered at the first fresh price at or
    after 09:31, not at the premarket print nearest the headline."""
    points = [pt(7, 46, 90.0), pt(9, 0, 95.0), pt(9, 30, 99.0), pt(9, 31, 100.0, ss=10),
              *tape(10, 0, 40, base=100.0, drift=0.1)]
    result = run(phase=Phase.PREOPEN, answered=et(7, 45), points=points)
    assert result.state is GradeState.GRADED
    assert result.entry_at == et(9, 31, 10) and result.entry_spot == 100.0
    assert result.exit_at is not None and result.exit_at <= result.entry_at + dt.timedelta(
        minutes=60)


def test_a_model_view_was_filled_on_the_bar_it_was_asked_about():
    """A session view is entered strictly AFTER the instant the answer arrived."""
    points = [pt(10, 0, 100.0, ss=0), pt(10, 0, 100.0, ss=30), *tape(10, 1, 70, drift=0.0)]
    result = run(answered=et(10, 0, 0), points=points)
    assert result.entry_at is not None and result.entry_at > et(10, 0, 0)


def test_a_view_answered_in_the_first_minute_was_entered_on_the_opening_print():
    """Answered at 09:30:20 the entry is still the first fresh print at or after 09:31."""
    points = [pt(9, 30, 100.0, ss=30), pt(9, 30, 100.5, ss=50), pt(9, 31, 101.0, ss=5),
              *tape(9, 32, 80, base=101.0)]
    result = run(answered=dt.datetime(2026, 10, 5, 9, 30, 20, tzinfo=ET), points=points)
    assert result.entry_at == et(9, 31, 5) and result.entry_spot == 101.0


def test_a_model_view_was_graded_before_its_window_closed():
    """An hour has not passed: PENDING, not a grade from a lucky first minutes."""
    points = tape(10, 1, 20, drift=0.5)
    result = run(answered=et(10, 0), points=points, now=et(10, 21))
    assert result.state is GradeState.PENDING
    assert result.outcome == "" and result.scored is None


# ------------------------------------------------------------------- the grade
def test_a_yes_that_was_followed_by_a_rise_is_right_and_a_fall_is_wrong():
    rise = run(YesNo.YES, answered=et(10, 0), points=tape(10, 1, 80, drift=0.05))
    assert (rise.outcome, rise.scored) == ("UP", 1)
    fall = run(YesNo.YES, answered=et(10, 0), points=tape(10, 1, 80, drift=-0.05))
    assert (fall.outcome, fall.scored) == ("DOWN", 0)
    no_fall = run(YesNo.NO, answered=et(10, 0), points=tape(10, 1, 80, drift=-0.05))
    assert (no_fall.outcome, no_fall.scored) == ("DOWN", 1)
    no_rise = run(YesNo.NO, answered=et(10, 0), points=tape(10, 1, 80, drift=0.05))
    assert (no_rise.outcome, no_rise.scored) == ("UP", 0)


def test_a_zero_move_marked_both_a_model_call_and_its_mirror_wrong():
    flat = tape(10, 1, 80, drift=0.0)
    for word in (YesNo.YES, YesNo.NO):
        result = run(word, answered=et(10, 0), points=flat)
        assert result.outcome == "FLAT" and result.scored is None, word


def test_an_unclear_answer_was_scored_wrong():
    result = run(YesNo.UNCLEAR, answered=et(10, 0), points=tape(10, 1, 80, drift=0.05))
    assert result.outcome == "UP" and result.scored is None


def test_a_stale_or_assumed_age_price_was_used_as_the_entry():
    """Fresh means measured and under a minute old. An assumed age, an old one and a
    row with no spot are not prices."""
    bad = [pt(10, 1, 100.0, age=300), pt(10, 1, 100.0, ss=20, measured=False),
           SpotPoint(et(10, 1, 40), None, 5, True), pt(10, 1, 100.0, ss=50, age=61),
           SpotPoint(et(10, 1, 55), 100.0, 5, None)]
    assert run(answered=et(10, 0), points=bad, now=et(10, 5)).state is GradeState.PENDING
    assert run(answered=et(10, 0), points=bad).outcome == "UNRESOLVED"
    assert jev_grade.is_fresh(pt(10, 1, 100.0, age=60))
    assert not jev_grade.is_fresh(pt(10, 1, 100.0, age=61))


def test_a_view_far_from_any_fresh_price_was_given_a_guessed_entry():
    gap = [pt(10, 20, 100.0), *tape(11, 21, 5)]
    result = run(answered=et(10, 0), points=gap)
    assert (result.outcome, result.reason) == ("UNRESOLVED", "ENTRY_GAP")


def test_a_hold_that_reached_past_the_flatten_was_scored():
    """Answered at 14:45, an hour runs past 15:30: UNRESOLVED, counted, not scored."""
    points = tape(14, 46, 60, drift=0.1)
    result = run(answered=et(14, 45), points=points)
    assert (result.outcome, result.reason, result.scored) == (
        "UNRESOLVED", "CROSSES_FLATTEN", None)


def test_the_flatten_comes_from_the_calendar_on_an_early_close():
    """On a 13:00 close the flatten is 12:30: an answer at 11:45 crosses it."""
    early = dt.date(2026, 11, 27)
    session = session_for(early)
    assert session is not None and session.close.astimezone(ET).hour == 13
    t0 = dt.datetime(2026, 11, 27, 11, 46, tzinfo=ET)
    points = [SpotPoint(t0 + dt.timedelta(minutes=i), 100.0 + 0.1 * i, 5, True)
              for i in range(0, 90)]
    result = grade(word=YesNo.YES, phase=Phase.SESSION,
                   answered_at=dt.datetime(2026, 11, 27, 11, 45, tzinfo=ET),
                   points=points, session=session,
                   now=dt.datetime(2026, 11, 27, 14, 0, tzinfo=ET))
    assert result.reason == "CROSSES_FLATTEN"


def test_a_view_with_no_later_price_stayed_pending_forever():
    """After the close with nothing recorded, it is UNRESOLVED / NO_LATER_DATA."""
    assert run(answered=et(10, 0), points=[], now=et(12, 0)).state is GradeState.PENDING
    late = run(answered=et(10, 0), points=[], now=et(16, 5))
    assert (late.outcome, late.reason) == ("UNRESOLVED", "NO_LATER_DATA")


def test_a_naive_timestamp_was_guessed_to_be_utc():
    naive = dt.datetime(2026, 10, 5, 10, 0)
    result = grade(word=YesNo.YES, phase=Phase.SESSION, answered_at=naive, points=[],
                   session=SESSION, now=CLOSE_NOW)
    assert (result.outcome, result.reason) == ("UNRESOLVED", "NAIVE_TIMESTAMP")
    points = [SpotPoint(dt.datetime(2026, 10, 5, 10, 1), 100.0, 5, True)]
    assert run(answered=et(10, 0), points=points, now=et(10, 30)).state is GradeState.PENDING


def test_a_utc_stamp_and_an_eastern_stamp_of_one_instant_graded_the_same():
    """Compared as instants, never as text: 14:01Z is 10:01 ET. The ledger holds both
    forms, so one price list can carry both: every third reading is in Eastern, the rest
    in UTC, at a 90 second cadence so the exit minute falls on a different zone from
    the entry."""
    base = [SpotPoint(et(10, 1) + dt.timedelta(seconds=90 * i), 100.0 + 0.002 * i, 5, True)
            for i in range(0, 80)]
    mixed = [p if i % 3 == 0 else SpotPoint(p.at.astimezone(dt.UTC), p.spot, p.data_age_s,
                                            p.age_is_measured)
             for i, p in enumerate(base)]
    all_utc = [SpotPoint(p.at.astimezone(dt.UTC), p.spot, p.data_age_s, p.age_is_measured)
               for p in base]
    results = [run(answered=et(10, 0), points=pts) for pts in (base, mixed, all_utc)]
    first = results[0]
    assert first.outcome == "UP" and first.exit_at is not None
    for other in results[1:]:
        assert (other.outcome, other.entry_spot, other.exit_spot) == (
            first.outcome, first.entry_spot, first.exit_spot)
        assert other.exit_at == first.exit_at, "the same instant, whatever its zone"
    assert first.exit_at == et(10, 1) + dt.timedelta(minutes=60)


def test_the_grader_could_reach_a_model_or_a_network():
    """Replay is pure: the grader imports no client, gate, sqlite or socket."""
    tree = ast.parse(pathlib.Path(jev_grade.__file__).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden = {"httpx", "sqlite3", "socket", "requests", "urllib", "tbot.llm.client",
                 "tbot.llm.gate", "tbot.llm.decision", "tbot.llm.egress", "tbot.llm.spend"}
    assert not (imported & forbidden), sorted(imported & forbidden)


def test_the_flatten_margin_drifted_from_the_exit_rules():
    from tbot.risk.exits import ExitRules

    rules = ExitRules()
    assert (rules.close_before_end_min + rules.pre_release_extra_flatten_min
            == jev_grade.FLATTEN_BEFORE_CLOSE_MIN)


@pytest.mark.parametrize("hh,mm", [(9, 30), (9, 31)])
def test_a_preopen_view_was_entered_on_the_opening_print_before_09_31(hh, mm):
    """The anchor is 09:31: a 09:30:20 print is not an entry for a pre-open view."""
    points = [pt(hh, mm, 100.0, ss=20), pt(9, 32, 101.0), *tape(10, 30, 45, base=101.0)]
    result = run(phase=Phase.PREOPEN, answered=et(8, 0), points=points)
    assert result.entry_at is not None and result.entry_at >= et(9, 31)
