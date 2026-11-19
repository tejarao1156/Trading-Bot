"""DESK-SHADOW-BAR (item 19, 18 Nov 2026): the boot line for the what-if switch.

``tbot.learning.desk_shadow_bar_boot.report_desk_shadow_bar`` says, at every start, the value and
the source of the switch, the bar, the shared bar, and that the chart cap is unchanged. Its own
tests prove it works; these prove `app.build` calls it (the "built, tested and never called"
defect), after `report_earnings_blackout` so group A's lines above it do not move it.
"""
from __future__ import annotations

import ast
import pathlib

import respx

from tbot.app import build
from tbot.config import load_config
from tbot.learning.desk_shadow_bar_boot import report_desk_shadow_bar

APP = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
ENABLED = "signal_desk_shadow_bar_enabled"
BAR = "signal_desk_shadow_act_threshold"


def _build_function() -> ast.FunctionDef:
    tree = ast.parse(APP.read_text())
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")


def test_build_never_called_the_desk_shadow_bar_boot_report():
    calls = sorted((n.lineno, n.func.id) for n in ast.walk(_build_function())
                   if isinstance(n, ast.Call) and isinstance(n.func, ast.Name))
    names = [name for _line, name in calls]
    assert "report_desk_shadow_bar" in names
    assert names.index("report_desk_shadow_bar") > names.index("report_earnings_blackout"), (
        "the report must sit after report_earnings_blackout (group A inserts lines before it)")


def test_the_boot_line_names_the_switch_the_bar_and_what_it_does_not_change():
    cfg = load_config(env={})
    lines = report_desk_shadow_bar(cfg, dict(cfg), {}, {})
    assert len(lines) == 1
    line = lines[0]
    assert f"{ENABLED}=True [default]" in line
    assert f"{BAR}=0.08 [default]" in line
    assert "0.33" in line and "chart cap" in line and "unchanged" in line
    assert "never ordered" in line


def test_the_boot_line_says_a_prod_profile_overruled_the_switch():
    prod = load_config(env={"TBOT_PROFILE": "prod", "TBOT_SIGNAL_DESK_SHADOW_BAR_ENABLED": "true"})
    built_in = {**prod, ENABLED: True}
    lines = report_desk_shadow_bar(prod, built_in, {}, {"TBOT_SIGNAL_DESK_SHADOW_BAR_ENABLED": "true"})
    assert len(lines) == 1 and f"{ENABLED}=False" in lines[0]
    assert "pinned to False" in lines[0] and "OFF" in lines[0]


def test_the_boot_report_never_raises():
    assert report_desk_shadow_bar(None, None, None, None) == []  # type: ignore[arg-type]


def test_the_boot_log_said_nothing_about_the_desk_shadow_bar(tmp_path, capsys):
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
    finally:
        a.close()
    found = [m for m in lines if f"{ENABLED}=" in m and "desk_shadow_bar" in m]
    assert len(found) == 1, found
    assert f"{ENABLED}=True [default]" in found[0], found[0]
