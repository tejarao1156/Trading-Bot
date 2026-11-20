"""N16 (19 Nov 2026): the boot line for the Sell fast lane, and the wiring that makes it real.

``_report_manual_close_fast_lane`` says, at every start, whether a Sell click acts at once, where the
switch came from and, when it is OFF, why and that a Sell then waits for the next cycle. Its own tests
prove it works; these prove ``build`` calls it (the "built, tested and never called" defect), after the
held-read report it depends on, and that ``build`` hands the engine its re-read hook and tells the page
whether the lane is on.
"""
from __future__ import annotations

import ast
import pathlib

import respx

from tbot.app import _report_held_read, _report_manual_close_fast_lane, build
from tbot.config import load_config

APP = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
KEY = "manual_close_fast_lane"


def _build_function() -> ast.FunctionDef:
    tree = ast.parse(APP.read_text())
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")


def _config(**over):
    base = dict(load_config(env={}))
    base.update({KEY: True, "manual_close_enabled": True, "held_read_mode": "act",
                 "profile": "paper", **over})
    return base


def _say(config, built_in=None, rows=None, env=None, **kw) -> str:
    kw.setdefault("reader_present", True)
    kw.setdefault("read_only", False)
    return _report_manual_close_fast_lane(config, built_in or dict(config), rows or {}, env or {}, **kw)


def test_build_never_called_the_manual_close_fast_lane_boot_report():
    calls = sorted((n.lineno, n.func.id) for n in ast.walk(_build_function())
                   if isinstance(n, ast.Call) and isinstance(n.func, ast.Name))
    names = [name for _line, name in calls]
    assert "_report_manual_close_fast_lane" in names
    assert names.index("_report_manual_close_fast_lane") > names.index("_report_held_read"), (
        "the report names the held read it depends on, so it sits after that report")


def test_build_never_wired_the_lane_or_told_the_page():
    """``build`` returns the application only after ``_wire_manual_close_lane`` has handed the engine
    its re-read hook and told the page whether the fast lane is on."""
    fn = _build_function()
    wired = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute) and n.func.attr == "_wire_manual_close_lane"]
    assert len(wired) == 1
    returns = [n for n in ast.walk(fn) if isinstance(n, ast.Return)]
    assert returns and wired[0].lineno < max(r.lineno for r in returns)


def test_the_boot_line_said_a_sell_waits_for_the_next_cycle_when_the_lane_is_on():
    line = _say(_config())
    assert line.startswith("manual_close fast lane ON."), line
    assert f"{KEY}=True" in line and "Rollback: set manual_close_fast_lane to false" in line
    assert "never wakes the loop" in line and "ONE fresh held-contract read" in line
    assert "not a cycle" in line and "Paper only" in line


def test_the_boot_line_named_the_source_and_the_reason_when_off(monkeypatch):
    # the exit group's config hunk registers the variable; this keeps the test about the LINE
    import tbot.config as config_module

    monkeypatch.setitem(config_module.ENV_OVERRIDES, "TBOT_MANUAL_CLOSE_FAST_LANE", KEY)
    base = _config()
    on_default = _say(base)
    assert f"{KEY}=True [default]" in on_default, on_default
    row = _say(base, rows={KEY: True})
    assert f"{KEY}=True [settings row" in row, row
    env = _say(base, env={"TBOT_MANUAL_CLOSE_FAST_LANE": "true"})
    assert f"{KEY}=True [environment]" in env, env

    cases = [
        ({KEY: False}, {}, "manual_close_fast_lane is not true"),
        ({"manual_close_enabled": False}, {}, "manual_close_enabled is false"),
        ({"held_read_mode": "shadow"}, {}, "not act"),
        ({"profile": "prod", KEY: False}, {}, "prod profile"),
        ({}, {"reader_present": False}, "the held-contract read is not running"),
        ({}, {"read_only": True}, "reporting process"),
        ({}, {"lane_in_engine": False}, "no exit-only pass"),
    ]
    for over, kw, expect in cases:
        line = _say(_config(**over), **kw)
        assert line.startswith("manual_close fast lane OFF ("), (over, kw, line)
        assert expect in line, (over, kw, line)
        assert "waits for the next cycle" in line, line
        assert "To start it, set manual_close_fast_lane to true and restart" in line, line


def test_the_boot_line_said_nothing_of_a_profile_that_was_not_paper():
    """L5: a profile that is neither paper nor prod is OFF, and the line says which profile it saw."""
    line = _say(_config(profile="papr"))
    assert line.startswith("manual_close fast lane OFF ("), line
    assert "not the paper profile" in line and "'papr'" in line, line
    line = _say({k: v for k, v in _config().items() if k != "profile"})
    assert line.startswith("manual_close fast lane OFF (") and "not the paper profile" in line, line


def test_the_boot_line_said_a_prod_pin_was_obeyed_and_why():
    prod = _config(profile="prod", **{KEY: False})
    built_in = {**prod, KEY: True}
    line = _say(prod, built_in)
    assert "asked True, held to False by the prod profile" in line, line
    assert line.startswith("manual_close fast lane OFF (this is a prod profile"), line


def test_the_boot_line_never_raises():
    assert _report_manual_close_fast_lane(None, None, None, None,  # type: ignore[arg-type]
                                          reader_present=True, read_only=False) == ""
    assert _report_manual_close_fast_lane({}, {}, {}, {}, reader_present=False, read_only=False)


def test_the_held_read_boot_line_kept_its_old_sentence_and_added_the_exception():
    """``tests/test_held_read_config.py`` pins the old substring; the Sell request is the one
    exception (N16)."""
    default = dict(load_config({}))

    class _Reader:
        pass

    line = _report_held_read(default, default, {}, {}, _Reader(), builder_present=True,
                             read_only=False)
    assert "No other strategy's lot is read" in line
    assert "except a lot with a pending Sell request" in line and "manual_close_fast_lane" in line


def test_the_boot_log_said_nothing_about_the_fast_lane(tmp_path, capsys):
    """Through the real ``build``: exactly one line, ON or OFF with a reason."""
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
        found = [m for m in lines if "manual_close fast lane " in m]
        assert len(found) == 1, found
        assert found[0].split("manual_close fast lane ", 1)[1][:3] in ("ON.", "OFF"), found[0]
        assert isinstance(a.dashboard.manual_close_fast_lane, bool)
    finally:
        a.close()


def test_the_lane_was_wired_for_a_prod_build(tmp_path):
    """A prod profile builds an application with no hook on the engine and a page told ``False``."""
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", "TBOT_PROFILE": "prod"})
    try:
        assert a.dashboard.manual_close_fast_lane is False
        assert getattr(a.engine, "manual_close_refresh", None) is None
        assert a._fast_lane_wired() is False
    finally:
        a.close()

