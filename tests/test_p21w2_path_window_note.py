"""P-11 (W2-PAGE, LEARN-2 page text only, 21 Nov 2026): the path table gave no word about where a lesson's window is
placed, and `calibration._independent` calls it "exact rather than assumed".

It is placed at the lesson's RESOLUTION time (`resolved_at - holding_s` to `resolved_at`), and for a lot sold before
the 60-minute horizon `resolved_at` is the horizon, not the sale: the window sits up to about an hour after the real
hold, so two lots held apart can read as overlapping, and the number of independent windows can be wrong. The count is
NOT changed here (it feeds the opening drive's gate: LEARN-2 is the operator's, with a verifier); the page says so.

5 Dec 2026 (removal, group G1): the page note (`learnwindownote`) went with the drive-lock note and the Learning panels of the removed
strategies; what stays here is the calibrator's own behaviour, which the learning loop and the tuner still depend on.

The note was shown to be TRUE by the real calibrator: two lots held apart whose lessons resolve at the same horizon are
counted as one window. If LEARN-2 is ever fixed, this test fails and the note must be removed with it.
"""
from __future__ import annotations

import datetime as dt

from tbot.learning.calibration import calibrate
from tbot.learning.reflection import Outcome, Reflection

T0 = dt.datetime(2026, 9, 22, 13, 0, tzinfo=dt.UTC)


def _lesson(did: str, *, held_s: float, resolved_at: dt.datetime) -> Reflection:
    return Reflection(
        decision_id=did, resolved_at=resolved_at, direction="up", event_class="STRUCTURAL", sources=("long_term",),
        outcome=Outcome(realised_pnl=40.0, friction=8.0, fees=0.5, holding_s=held_s, benchmark_move=0.01),
        lesson="", carried_by="long_term", venue="webull")


def _windows(*lessons) -> int:
    cal = calibrate(list(lessons), prior_band_floors={}, prior_source_weights={}, prior_class_direction={}, now=T0)
    return cal.path_performance["long_term"]["n"]


def test_the_window_note_was_true_of_the_calibrator():
    """Lot A is held 0:00 to 0:10 and sold; lot B is held 0:50 to 1:00. Held apart: two windows. Both lessons resolve
    at the 60-minute horizon, so each is placed at 0:50 to 1:00 and they overlap: one window. The note says the count
    can be wrong; here it is wrong, by this rule."""
    horizon = T0 + dt.timedelta(minutes=60)
    sold_early = _lesson("a", held_s=600.0, resolved_at=horizon)               # really held 0:00 to 0:10
    sold_late = _lesson("b", held_s=600.0, resolved_at=horizon)                # really held 0:50 to 1:00
    assert _windows(sold_early, sold_late) == 1, "the premise: placed at the resolution time, they overlap"
    # the same two lots with their windows at the real hold are two windows: the placement is what loses one
    really = _lesson("a", held_s=600.0, resolved_at=T0 + dt.timedelta(minutes=10))
    assert _windows(really, sold_late) == 2
