"""DRIVE-LOCK (21 Nov 2026): the boot line.

``tbot.learning.drive_lock_boot.report_drive_lock`` says, at every start, what the opening drive's gate will do
with the judged record: the mark, the confidence it holds, the acting bar, the tier (which lock is first), and
how the operator lets the drive act again. Its own tests prove it works; these prove `app.build` calls it.
"""
from __future__ import annotations

import ast
import json
import logging
import pathlib

import respx

from tbot.app import build
from tbot.learning.calibration import Calibration
from tbot.learning.drive_lock_boot import report_drive_lock

APP = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
PATH = "opening_drive"
MARK = {"n": 31, "wins": 10, "floor": 30, "seen_at": "2026-11-21T20:00:00+00:00", "seen_by": "boot"}
CONFIG = {"opening_drive_mode": "shadow", "learning_act_threshold": 0.33, "drive_break_even": 0.70,
          "opening_drive_earn_back_override": False}


def _cal(perf, judged=None):
    return Calibration(path_performance={PATH: perf} if perf is not None else {},
                       judged_at_floor={PATH: judged} if judged else {})


def _line(config=CONFIG, cal=None):
    lines = report_drive_lock(config, cal, path=PATH, prior=0.55)
    assert len(lines) == 1, lines
    return lines[0]


def test_the_boot_line_names_the_mark_the_held_confidence_and_the_locks():
    line = _line(cal=_cal({"n": 29, "wins": 9}, MARK))
    assert line.startswith("drive lock: "), line
    assert "judged at 31 graded windows (10 right)" in line, line
    assert "2026-11-21" in line and "boot" in line, line
    assert "29 of 30" in line, line
    assert "0.19" in line and "0.33" in line, line
    assert "opening_drive_mode is 'shadow'" in line and "second lock" in line, line
    assert "opening_drive_earn_back_override" in line, line
    assert "0.55" in line, line


def test_the_boot_line_at_the_live_record():
    line = _line(cal=_cal({"n": 31, "wins": 10}, MARK))
    assert "31 of 30" in line and "0.19" in line, line


def test_the_boot_line_says_the_lock_is_the_only_one_in_act_mode():
    line = _line({**CONFIG, "opening_drive_mode": "act"}, _cal({"n": 29, "wins": 9}, MARK))
    assert "opening_drive_mode is 'act'" in line and "only lock" in line, line


def test_the_boot_line_for_a_path_never_judged_at_the_floor():
    line = _line(cal=_cal({"n": 12, "wins": 4}))
    assert "never judged" in line and "12 of 30" in line and "acts on its prior" in line, line
    assert "never judged" in _line(cal=_cal(None))


def test_a_record_at_the_floor_with_no_mark_is_an_error(caplog):
    with caplog.at_level(logging.ERROR, logger="tbot"):
        line = _line(cal=_cal({"n": 31, "wins": 10}, None))
    assert "ERROR" in line or "no judged record" in line, line
    assert any(r.levelno >= logging.ERROR and "drive lock" in r.getMessage() for r in caplog.records), caplog.text


def test_the_boot_report_never_raises():
    assert report_drive_lock(None, None, path=PATH, prior=0.55)  # type: ignore[arg-type]
    assert report_drive_lock({}, object(), path=PATH, prior=0.55)  # type: ignore[arg-type]


def _build_function() -> ast.FunctionDef:
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")


def test_the_boot_never_reported_the_drive_lock():
    calls = [n for n in ast.walk(_build_function()) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "report_drive_lock"]
    assert len(calls) == 1, "build must call report_drive_lock exactly once"
    text = ast.unparse(calls[0])
    assert "learning.calibration" in text and "OPENING_DRIVE" in text, text


def test_the_boot_log_said_nothing_about_the_drive_lock(tmp_path, capsys):
    stored = {"resolved": [], "observations": [], "pending": [], "entry": {}, "attributed": {},
              "calibration": {"band_floors": {}, "source_weights": {}, "class_direction": {},
                              "path_performance": {PATH: {"n": 31, "wins": 10, "lots": 49,
                                                          "net_after_costs": -471.56, "net_source": "ledger",
                                                          "verdict": "unproven"}},
                              "model_error_abs": None, "adjustments": [], "updated_at": None,
                              "observations": 0, "refused_sources": {}}}
    (tmp_path / "lessons.json").write_text(json.dumps(stored))
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
        marked = a.learning.calibration.judged_at_floor
    finally:
        a.close()
    found = [m for m in lines if "drive lock:" in m]
    assert len(found) == 1, found
    assert "judged at 31 graded windows (10 right)" in found[0] and "boot" in found[0], found[0]
    assert marked[PATH]["n"] == 31
