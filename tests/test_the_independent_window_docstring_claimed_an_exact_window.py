"""LEARN-2 (gap hunt 20 Nov 2026, confirmed lower by its refuter), text half, named after the mistake.

``calibration._independent`` counts a path's independent trades by sweeping each lesson's holding
window. Its docstring said the window ``[resolved_at - holding_s, resolved_at)`` is "the trade's own
observed window, exact rather than assumed". It is not. ``holding_s`` is the real hold (entry to
sale) but ``resolved_at`` is the instant the LESSON was resolved, which is at the horizon (60
minutes after the entry) for a lot sold sooner. So a lot sold after 3 minutes has a window of 3
minutes placed up to 57 minutes after the sale. Measured on the live lessons on 20 Nov: 11 of the 16
usable ``long_term`` lots were held under the horizon; with each lesson's own ``closed_at`` the same
sweep gives 11 windows and 9 wins for ``long_term`` (9 and 7 as placed), and 30 for ``opening_drive``
(31 as placed).

This build changes the WORDS only. How windows are counted is the operator's decision (plan phase C):
``opening_drive``'s earned confidence is 0.186 at 31 windows, 0.167 at 30 and the prior 0.55 at 29 or
fewer, and the prior would let the drive pass the 0.33 bar. The second test pins today's counting so
a change to it cannot arrive unannounced.
"""
from __future__ import annotations

import datetime as dt

from tbot.learning import calibration
from tbot.learning.reflection import Outcome, Reflection

ENTRY_A = dt.datetime(2026, 11, 19, 15, 0, tzinfo=dt.UTC)       # 10:00 ET
HORIZON = dt.timedelta(minutes=60)


def _flat(text: str | None) -> str:
    return " ".join((text or "").split())


def _lesson(decision_id: str, *, resolved_at: dt.datetime, holding_s: float) -> Reflection:
    return Reflection(
        decision_id=decision_id, resolved_at=resolved_at, direction="up",
        event_class="STRUCTURAL", sources=("long_term",),
        outcome=Outcome(realised_pnl=40.0, friction=8.0, fees=0.5, holding_s=holding_s,
                        benchmark_move=0.01),
        lesson="", carried_by="long_term", venue="webull")


def test_the_independent_window_docstring_claimed_an_exact_window():
    doc = _flat(calibration._independent.__doc__)
    assert "exact rather than assumed" not in doc, (
        "the window is placed at the lesson's resolution time, not at the sale")
    assert "LEARN-2" in doc, "the docstring must name the finding a reader can look up"
    assert "resolved_at" in doc and "closed_at" in doc
    assert "up to 57 minutes" in doc, "the docstring must say how late the window can sit"
    assert "operator" in doc, "the docstring must say who decides how windows are counted"
    assert "No count moves" in doc or "no count moves" in doc


def test_two_real_windows_that_do_not_overlap_were_counted_as_one():
    """TODAY's counting, pinned (not a claim that it is right): lot A is held 3 minutes and lot B 55
    minutes, B entered after A was sold, so their real windows do not overlap. Both lessons resolve at
    their horizon, which puts B's window over A's, and the sweep keeps one of them."""
    a_sold = ENTRY_A + dt.timedelta(minutes=3)
    b_entry = ENTRY_A + dt.timedelta(minutes=5)
    b_sold = b_entry + dt.timedelta(minutes=55)
    assert b_entry > a_sold, "fixture: the real windows must not overlap"

    as_placed = [
        _lesson("a", resolved_at=ENTRY_A + HORIZON, holding_s=180.0),
        _lesson("b", resolved_at=b_entry + HORIZON, holding_s=3300.0),
    ]
    assert len(calibration._independent(as_placed)) == 1

    real = [
        _lesson("a", resolved_at=a_sold, holding_s=180.0),
        _lesson("b", resolved_at=b_sold, holding_s=3300.0),
    ]
    assert len(calibration._independent(real)) == 2
