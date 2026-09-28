"""L6 (DESIGN-learning-speedup-2026-09-27.md section 7): the claims about how
fast the learning record fills.

Three documents said the fast reading record reaches its 30-observation floor
"within one session" on the strength of "~78 independent observations per
signal per day". That figure is a theoretical ceiling that was never measured;
measured live it is a handful a day (F4-F5), and on 2026-09-28
``/api/learning`` reported 39 observations with nothing at its floor.

These tests read the prose, because the prose is the defect. They are the
only guard a wrong sentence has.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENGINE = (ROOT / "src/tbot/engine.py").read_text()
PRD = (ROOT / "docs/PRD-learned-confidence.md").read_text()
REQ = (ROOT / "docs/REQUIREMENTS.md").read_text()

_DISCLAIMED = re.compile(r"ceiling|never measured|wrong|disproved|unmeasured")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _section(text: str, heading: str) -> str:
    """The body of a ``###`` section, up to the next heading of any level."""
    start = text.index(heading)
    m = re.search(r"\n#{1,3} ", text[start + len(heading):])
    end = start + len(heading) + (m.start() if m else len(text))
    return text[start:end]


def _every_78_is_disclaimed(text: str, where: str) -> None:
    for m in re.finditer(r"~78", text):
        window = _flat(text[max(0, m.start() - 250): m.end() + 250])
        assert _DISCLAIMED.search(window), (
            f"{where} still states ~78 a day as fact near: {window}")


def test_the_engine_docstring_promised_hundreds_of_independent_observations():
    doc = _flat(ENGINE)
    assert "hundreds of independent observations" not in doc, (
        "engine.py again claims hundreds of independent observations from "
        "one session; the record measured 39 with nothing at its floor")
    field_doc = _flat(ENGINE[ENGINE.index("signal_readings: list"):
                             ENGINE.index("priced_candidates: list")])
    assert "30" in field_doc and "floor" in field_doc, (
        "the docstring no longer states the floor those readings must reach")
    assert "2026-09-28" in field_doc and "/api/learning" in field_doc, (
        "the docstring states a measurement without saying when or where")
    assert "39 observations" in field_doc


def test_the_prd_promised_the_floor_within_one_session():
    s = _flat(_section(PRD, "### 3.4 Iterative improvement"))
    assert "within one session" not in s, (
        "PRD 3.4 again promises a tag crosses the floor within one session")
    assert "~78" not in s, "the unmeasured ~78 a day figure is back in PRD 3.4"
    assert "39 observations" in s and "2026-09-28" in s, (
        "PRD 3.4 states no measurement for how fast the record fills")


def test_the_prd_kept_a_78_a_day_figure_outside_section_3_4():
    """The same figure sat in sections 2, 5 and 6; correcting one and leaving
    the others is the half-fix this repository keeps paying for."""
    _every_78_is_disclaimed(PRD, "the PRD")
    assert "within one session" not in _flat(PRD).replace(
        "instead of one session", ""), (
        "PRD still promises a floor 'within one session' as a success bar")


def test_requirements_a4_stated_no_measured_learning_state_and_a_false_speed():
    a4 = next(ln for ln in REQ.splitlines() if ln.startswith("| A4 "))
    assert "39 observations" in a4 and "2026-09-28" in a4, (
        "A4 states no measured learning state")
    assert "30" in a4 and "floor" in a4
    _every_78_is_disclaimed(REQ, "REQUIREMENTS")
