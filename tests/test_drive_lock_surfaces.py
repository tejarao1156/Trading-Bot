"""DRIVE-LOCK (21 Nov 2026): what the operator can read. The docstrings that said a count drop would unlock the
drive, the `/api/learning` field, and the one page sentence (map item P3-4) with the 30 taken from the code.
"""
from __future__ import annotations

import re
from pathlib import Path

from fastapi import testclient as fastapi_testclient

from tbot.learning import calibration, earned
from tbot.learning.calibration import Calibration
from tbot.learning.evidence import MIN_INDEPENDENT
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


def _note() -> str:
    page = PAGE.read_text(encoding="utf-8")
    start = page.index('id="learnwindownote"')
    return _flat(re.sub(r"<[^>]+>", " ", page[start:page.index("</div>", start)]))


def test_the_page_said_a_count_drop_would_unlock_the_drive():
    note = _note()
    assert "stays refused" in note and "refused" in note, note
    assert "falls under" in note, note
    assert "not corrected here" in note, "the count itself is still not changed by this text"


def test_the_page_note_named_a_different_floor_than_the_code():
    note = _note()
    match = re.search(r"judged at (\d+) windows or more and refused", note)
    assert match, note
    assert int(match.group(1)) == MIN_INDEPENDENT, f"the page says {match.group(1)}, the code says {MIN_INDEPENDENT}"
    assert re.search(r"falls under (\d+)", note).group(1) == str(MIN_INDEPENDENT), note


def test_the_page_has_a_reader_for_the_judged_record():
    page = PAGE.read_text(encoding="utf-8")
    assert 'id="learnjudged"' in page, "the served judged record has no place on the page"
    assert "lr.judged_at_floor" in page, "the page never reads the judged record"
    start = page.index('id="learnwindownote"')
    block = page[start - 120:page.index("</div>", page.index('id="learnjudged"'))]
    for forbidden in ("<button", "<form", "<input", "method:", "body:", "headers:", "fetch("):
        assert forbidden not in block, forbidden


def test_the_page_renders_the_judged_record_without_innerhtml():
    """Server strings are drawn with textContent: nothing from the file reaches innerHTML unescaped."""
    page = PAGE.read_text(encoding="utf-8")
    start = page.index("const judgedBox=")
    # Layout C (26 Nov 2026): `if(want("paper")){` became a bare block (the tabs, and `want`, are gone); the next block starts at `cycles`.
    block = page[start:page.index('const cb=$("cycles")', start)]
    assert "lr.judged_at_floor" in block, block
    assert "textContent" in block and "innerHTML" not in block, block
