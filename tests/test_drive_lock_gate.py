"""DRIVE-LOCK (21 Nov 2026), the wiring half: the drive's gate reads the judged record, the override still opens
it, and the loop saves a new mark once.

"A component that is built, tested and never called is not a feature" (CLAUDE.md): the pure function and the
storage have their own tests; these fail the build if `_opening_drive_intents` stops handing the mark to
`earned_confidence`, or if the service never saves a mark the boot seeded.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib

import pytest

from tbot.config import load_config
from tbot.learning.calibration import Calibration
from tbot.shadow_learning.compute.opening_drive import STRATEGY, OpeningDriveLog
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.test_opening_drive import (  # noqa: F401  (drive_chain is a fixture)
    DAY,
    WINDOW,
    _application,
    _drive_orders,
    _drive_surface,
    _DriveView,
    _et,
    _series,
    drive_chain,
)

APP = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
MARK = {"n": 31, "wins": 10, "floor": 30, "seen_at": "2026-11-21T20:00:00+00:00", "seen_by": "boot"}


def _calibration(perf, judged):
    return Calibration(path_performance={} if perf is None else {STRATEGY: perf},
                       judged_at_floor={} if judged is None else {STRATEGY: judged})


def _drive(tmp_path, chain, perf, judged, tag):
    from tbot.app import _opening_drive_intents
    from tbot.engine import CycleResult
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState

    state = DashboardState()
    state.intraday = _series(DAY, open_px=400.0, last_px=402.40)
    state.calibration = _calibration(perf, judged)
    result = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL, market_open=True)
    intents = _opening_drive_intents(
        chain, result, config=load_config({}), state=state,
        drive_log=OpeningDriveLog(path=tmp_path / f"drive-{tag}.json"),
        surface=_drive_surface(chain), asof=DAY, view=_DriveView())
    return intents, result


def test_the_drive_gate_never_read_the_floor_mark(tmp_path, drive_chain):  # noqa: F811
    """31 windows judged and refused; a later change leaves 29. Without the lock the prior (0.55) clears the 0.33
    bar and the drive proposes; with it the gate refuses and says why."""
    control, _ = _drive(tmp_path, drive_chain, {"n": 29, "wins": 9}, None, "control")
    assert control, "the control proposed nothing; the fixture proves nothing (the prior is 0.55)"
    held, result = _drive(tmp_path, drive_chain, {"n": 29, "wins": 9}, MARK, "held")
    assert held == [], "the drive acted on its prior after a count drop although it was judged and refused"
    text = " ".join(result.errors)
    assert "below the" in text and "threshold" in text, text
    assert "judged at 31" in text and "does not return it to its prior" in text, text
    gone, _ = _drive(tmp_path, drive_chain, None, MARK, "gone")
    assert gone == [], "a record that vanished returned the refused drive to its prior"


def test_a_never_judged_drive_still_acts_on_its_prior(tmp_path, drive_chain):  # noqa: F811
    """The map's design held a never-graded drive at 0.0. Option (a) does not: no mark, no hold."""
    for perf in (None, {}, {"n": 6, "wins": 2}, {"n": 29, "wins": 9}):
        intents, _ = _drive(tmp_path, drive_chain, perf, None, f"fresh{perf}")
        assert intents, f"a drive that was never judged at the floor was refused at {perf!r}"


def test_a_record_over_the_floor_is_judged_as_before(tmp_path, drive_chain):  # noqa: F811
    losing, _ = _drive(tmp_path, drive_chain, {"n": 200, "wins": 20}, MARK, "losing")
    plain, _ = _drive(tmp_path, drive_chain, {"n": 200, "wins": 20}, None, "plain")
    assert [i.meta["confidence"] for i in losing] == [i.meta["confidence"] for i in plain]


def _earned_call() -> ast.Call:
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_opening_drive_intents")
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "earned_confidence"]
    assert len(calls) == 1, "the drive's gate must call earned_confidence exactly once"
    return calls[0]


def test_the_drive_gate_passed_no_judged_keyword():
    call = _earned_call()
    keywords = {k.arg: ast.unparse(k.value) for k in call.keywords}
    assert "judged" in keywords, "earned_confidence is called without the judged record"
    assert "judged_at_floor" in keywords["judged"], keywords["judged"]
    assert "OPENING_DRIVE" in keywords["judged"], "the mark is keyed by the stamped constant, never a typed literal"
    assert ast.unparse(call.args[0]) == "OPENING_DRIVE"
    source = ast.get_source_segment(APP.read_text(encoding="utf-8"), call) or ""
    assert source.index("path_performance") < source.index("judged="), (
        "test_the_drive_is_actually_wired_to_this reads 500 characters after the call for path_performance")
    assert len(source) < 500


def test_the_override_no_longer_opened_the_drive_gate(tmp_path, drive_chain):  # noqa: F811
    """With the hold active the operator's override is still the one way past the gate."""
    series = _series(DAY, open_px=400.0, last_px=402.40)
    (tmp_path / "plain").mkdir()
    (tmp_path / "override").mkdir()
    app = _application(tmp_path / "plain", drive_chain, series)
    try:
        app.dashboard.calibration = _calibration({"n": 29, "wins": 9}, MARK)
        assert not _drive_orders(app.run_once(WINDOW)), "the hold did not refuse the drive in the whole application"
    finally:
        app.close()
    app = _application(tmp_path / "override", drive_chain, series,
                       env={"TBOT_OPENING_DRIVE_EARN_BACK_OVERRIDE": "true"})
    try:
        app.dashboard.calibration = _calibration({"n": 29, "wins": 9}, MARK)
        assert _drive_orders(app.run_once(WINDOW)), "the override no longer opens a held drive"
    finally:
        app.close()


AT = dt.datetime(2026, 11, 21, 20, 0, tzinfo=dt.UTC)


@pytest.fixture()
def app(tmp_path):
    from tbot.app import build

    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    assert a.learning is not None
    yield a
    a.close()


def test_a_seeded_mark_was_never_saved_by_the_service(app, tmp_path):
    """The boot seeds the mark in memory only. The service saves it once, in `_learn`, so a restart that
    follows before any lesson resolves does not lose it."""
    import json

    from tbot.engine import CycleResult
    from tbot.ops.health import Level

    loop = app.learning
    loop.calibration = _calibration({"n": 31, "wins": 10}, None)
    loop._note_floor_judgements(loop.calibration, AT, "boot")
    assert loop.floor_marks_unsaved is True
    saves: list[int] = []
    real_save = loop.save

    def counting_save():
        saves.append(1)
        return real_save()

    loop.save = counting_save                                   # type: ignore[method-assign]
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    app._learn(AT, result)
    app._learn(AT, result)
    assert len(saves) == 1, f"the unsaved mark was saved {len(saves)} times (once is the contract)"
    assert loop.floor_marks_unsaved is False
    stored = json.loads((tmp_path / "lessons.json").read_text())["calibration"]
    assert stored["judged_at_floor"][STRATEGY]["n"] == 31


def test_the_service_never_saved_a_seeded_mark_in_learn():
    """`_learn` is the service's step (a read-only process never cycles); the save is guarded by the loop's own
    flag, right after the loop is known to exist."""
    import re

    text = APP.read_text(encoding="utf-8")
    start = text.index("    def _learn(self, now")
    body = text[start:start + 2500]
    assert re.search(r"if getattr\(loop, \"floor_marks_unsaved\", False\):[^\n]*\n\s*loop\.save\(\)", body), body[:1800]
    assert body.index("if loop is None") < body.index("floor_marks_unsaved")
