"""LEARNING-LOOP, review finding F3 (17 Nov 2026): the boot line for the two loop switches was
built and tested and nothing called it.

``tbot.learning.rule_loop_boot.report_rule_loop_switches`` says, at every start, the value and the
source of ``rule_loop_enabled`` and ``rule_promotion_gate_enabled``. Its own tests
(``tests/test_rule_loop_boot_line.py``) prove the function works. They cannot prove anyone calls
it: that is the "built, tested and never called" defect CLAUDE.md's working practice names. These
two tests do: one reads ``app.build`` from the parse tree, one starts the real application and
reads its boot log.
"""
from __future__ import annotations

import ast
import pathlib

import respx

from tbot.app import build

APP = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
LOOP = "rule_loop_enabled"
GATE = "rule_promotion_gate_enabled"


def _build_function() -> ast.FunctionDef:
    tree = ast.parse(APP.read_text())
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")


def _called_names(func: ast.FunctionDef) -> list[tuple[str, int]]:
    """Every call `build` makes by plain name, in source order, with its line."""
    calls = [(n.func.id, n.lineno) for n in ast.walk(func)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    return sorted(calls, key=lambda item: item[1])


def test_build_never_called_the_rule_loop_boot_report():
    names = [name for name, _line in _called_names(_build_function())]
    assert "report_rule_loop_switches" in names, (
        "app.build does not call report_rule_loop_switches: the loop switches say nothing at boot")


def test_the_rule_loop_boot_report_sat_beside_the_other_switch_reports():
    """The call sits directly after `_report_shadow_auto_promotion`, as the entry in CLAUDE.md
    says, and takes the same four arguments that call site uses."""
    func = _build_function()
    calls = [n for n in ast.walk(func) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name)
             and n.func.id in ("_report_shadow_auto_promotion", "report_rule_loop_switches")]
    calls.sort(key=lambda n: n.lineno)
    assert [c.func.id for c in calls] == ["_report_shadow_auto_promotion",
                                          "report_rule_loop_switches"]
    first, second = calls
    assert [ast.unparse(a) for a in second.args] == [ast.unparse(a) for a in first.args]
    where = {s.value: i for i, s in enumerate(func.body) if isinstance(s, ast.Expr)}
    assert first in where and second in where, "both calls must be statements of build() itself"
    assert where[second] == where[first] + 1


def test_the_boot_log_said_nothing_about_the_rule_loop_switches(tmp_path, capsys):
    """Start the real application (dry run, no network) and read what it logged.

    The boot log is read from the console stream, not from ``caplog``: ``build`` calls
    ``configure_logging``, whose ``basicConfig(force=True)`` removes every handler already on the
    root logger (pytest's included) and installs a console handler on the current ``sys.stderr``,
    which ``capsys`` holds for the length of the test."""
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
    finally:
        a.close()
    loop_lines = [m for m in lines if f"{LOOP}=" in m and " rule_loop ON" in m]
    gate_lines = [m for m in lines if f"{GATE}=" in m and " rule_promotion_gate RETIRED" in m]
    assert len(loop_lines) == 1, loop_lines
    assert len(gate_lines) == 1, gate_lines
    assert f"{LOOP}=True [default]" in loop_lines[0], loop_lines[0]
    assert f"{GATE}=True [default]" in gate_lines[0], gate_lines[0]
    # D12 (25 Nov 2026): the Apply gate was retired with the Apply and Reject buttons; the line says so.
    assert "Apply and Reject" in gate_lines[0] and "eight registered rules froze it" in gate_lines[0], gate_lines[0]
    # The line sits beside its siblings: it is logged after the shadow auto-promotion line and
    # before the tier-promotion line, as the call in `build` is.
    shadow = next(i for i, m in enumerate(lines) if "shadow_auto_promotion " in m)
    tier = next(i for i, m in enumerate(lines) if "tier_promotion: long_term may place" in m)
    assert shadow < lines.index(loop_lines[0]) < lines.index(gate_lines[0]) < tier


def test_a_failing_rule_loop_report_stopped_the_boot(tmp_path, capsys, monkeypatch):
    """Like `_report_shadow_auto_promotion` beside it, the report guards itself: a failure inside
    it is logged and the bot still starts."""
    from tbot.learning import rule_loop_boot

    def boom(*args, **kwargs):
        raise RuntimeError("the report broke")

    monkeypatch.setattr(rule_loop_boot, "value_sources", boom)
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        err = capsys.readouterr().err
        assert "could not report the learning-loop switches; trading is unaffected" in err
        assert a.engine is not None
    finally:
        a.close()
