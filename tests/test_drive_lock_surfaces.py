"""DRIVE-LOCK (21 Nov 2026): what the operator can read. The docstrings that said a count drop would unlock the
drive, the `/api/learning` field, and the one page sentence (map item P3-4) with the 30 taken from the code.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import testclient as fastapi_testclient

from tbot.learning import calibration, earned
from tbot.learning.calibration import Calibration
from tbot.web.api import DashboardState, create_app

PAGE = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"
MARK = {"n": 31, "wins": 10, "floor": 30, "seen_at": "2026-11-21T20:00:00+00:00", "seen_by": "boot"}


def _flat(text: str | None) -> str:
    return " ".join((text or "").split())


def test_the_learn2_docstring_said_a_count_drop_would_unlock_the_drive():
    doc = _flat(calibration._independent.__doc__)
    assert "which would let the drive pass the shared acting bar" not in doc, (
        "since DRIVE-LOCK a count of 29 no longer reopens the drive's gate")
    assert "DRIVE-LOCK" in doc and "judged" in doc and "refused" in doc, doc
    # the words test_the_independent_window_docstring_claimed_an_exact_window pins stay
    for kept in ("LEARN-2", "resolved_at", "closed_at", "up to 57 minutes", "operator", "No count moves"):
        assert kept in doc, kept


def test_the_earned_module_said_below_the_floor_the_prior_unchanged():
    doc = _flat(earned.__doc__)
    assert "DRIVE-LOCK" in doc and "judged" in doc, doc
    fn = _flat(earned.earned_confidence.__doc__)
    assert "judged" in fn, fn


def test_the_carry_text_said_a_path_must_not_keep_a_confidence_on_withdrawn_evidence():
    from tbot.learning.loop import LearningLoop

    doc = _flat(LearningLoop._carry_path_history.__doc__)
    assert "DRIVE-LOCK" in doc and "demotion" in doc.lower(), (
        "the carry text forbids keeping a CONFIDENCE on withdrawn evidence; the lock keeps a DEMOTION, which is the "
        "opposite direction, and the text must say so")


def _client(cal):
    state = DashboardState(config={"capital": 1000.0})
    state.calibration = cal
    return fastapi_testclient.TestClient(create_app(state))


def test_the_api_never_served_the_judged_record():
    body = _client(Calibration(path_performance={"opening_drive": {"n": 31, "wins": 10}},
                               judged_at_floor={"opening_drive": MARK})).get("/api/learning").json()
    assert body["judged_at_floor"] == {"opening_drive": MARK}
    assert _client(Calibration()).get("/api/learning").json()["judged_at_floor"] == {}
