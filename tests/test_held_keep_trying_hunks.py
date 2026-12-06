"""HELD-READ-EVERY-5S: the two hunks this branch ships for ``src/tbot/app.py`` (``hunks/app-py.patch`` and, from fix round 1,
``hunks/app-py-2.patch``, for the integrator).

``src/tbot/app.py`` is edited by another builder of the same night, so this branch does not touch it. Each patch (made with
``diff -u`` from a scratch copy of the file at ``973d15e3``, applied with ``patch -p1``) holds: ``app-py.patch``, the import
of ``apply_held_keep_trying`` and ``report_held_keep_trying``; ``Application._watch_gate`` asking
``builder.watch_gate_reason()`` (the builder's own gate, ``None`` with ``held_read_keep_trying`` ON, else ``hold_reason()``;
a test double without the method gives ``hold_reason()``); and ``build`` switching the Webull reader and writing the boot line
BEFORE the held reader is built. ``app-py-2.patch`` (fix round 1, S1): the held-read boot line reads the rule in force
(the request count and the pause words) instead of printing row 19's rule in both states.

Two kinds of test. The first group applies the patches to a copy of the file in a temporary folder (or reads the file
itself once the integrator has applied them) and checks the shape: it passes today. **The second group is the JOIN CHECK:
``test_JOIN_HUNK_*`` read the real ``src/tbot/app.py`` and FAIL until the integrator applies BOTH patches at the join.** They
are the proof that the hunks are present; a green suite without them is not a finished join.

The patches are applied with ``patch -p1``, never ``git apply`` (the home folder is itself a git repository, and
``git apply`` run inside a folder under it applies nothing and prints nothing).
"""
from __future__ import annotations

import ast
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "hunks" / "app-py.patch"
PATCH2 = ROOT / "hunks" / "app-py-2.patch"
APP = "src/tbot/app.py"
MARK = "apply_held_keep_trying"
MARK2 = "held_read_request_words("


def _apply(target_root: Path, patch: Path) -> None:
    for args in (["--dry-run"], []):
        done = subprocess.run(["patch", "-p1", "-s", *args, "-i", str(patch)], cwd=target_root,
                              capture_output=True, text=True)
        assert done.returncode == 0, f"{patch.name} does not apply: {done.stdout} {done.stderr}"


def _patched_text() -> str:
    """The text of ``app.py`` with BOTH hunks applied: the file itself when the integrator already applied them (each is
    applied to the copy only if its own mark is missing)."""
    text = (ROOT / APP).read_text()
    if MARK in text and MARK2 in text:
        return text
    if shutil.which("patch") is None:
        pytest.skip("patch is not available")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / APP
        target.parent.mkdir(parents=True)
        target.write_text(text)
        for mark, patch in ((MARK, PATCH), (MARK2, PATCH2)):
            assert patch.is_file(), f"hunks/{patch.name} is missing"
            if mark not in target.read_text():
                _apply(Path(tmp), patch)
        return target.read_text()


def _function(tree: ast.AST, name: str) -> ast.FunctionDef:
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


def _call_lines(fn: ast.FunctionDef) -> dict[str, int]:
    out: dict[str, int] = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            out.setdefault(n.func.id, n.lineno)
    return out


# ============================================================ the shape of the hunk (passes today)
def test_the_patch_applies_to_the_base_app_and_parses():
    ast.parse(_patched_text())


def test_the_watch_gate_asked_the_strict_gate_with_keep_trying_on():
    """``_watch_gate`` must ask the builder's own gate: with the strict ``hold_reason`` one open pause stopped
    the whole idle gap."""
    fn = _function(ast.parse(_patched_text()), "_watch_gate")
    attrs = {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
    assert "watch_gate_reason" in attrs, "the gate does not ask the builder's keep-trying gate"
    assert "hold_reason" in attrs, "a builder without the gate has no fallback (a test double)"


def test_the_keep_trying_wiring_came_after_the_held_reader():
    """The reader's flag must be set before the held reader and the watch use it, and the boot line says what it
    did: ``apply_held_keep_trying`` then ``report_held_keep_trying`` then ``_build_held_reader``."""
    fn = _function(ast.parse(_patched_text()), "build")
    lines = _call_lines(fn)
    for name in ("apply_held_keep_trying", "report_held_keep_trying", "_build_held_reader"):
        assert name in lines, f"build never calls {name}"
    assert lines["apply_held_keep_trying"] < lines["report_held_keep_trying"] < lines["_build_held_reader"]


def test_the_wiring_passed_the_exact_arguments():
    text = _patched_text()
    assert "apply_held_keep_trying(config, measured_quotes, read_only=read_only)" in text
    assert "applied=held_keep_trying" in text and "quotes_present=measured_quotes is not None" in text
    assert "from tbot.ops.held_keep_trying import apply_held_keep_trying, report_held_keep_trying" in text


def test_the_hunk_added_an_order_site_or_a_request_site():
    """The hunk adds no order and no request: the counts of ``broker.submit(`` (0) and ``OrderIntent(`` (4) in
    ``app.py`` are the base's."""
    base = subprocess.run(["git", "show", "973d15e3:" + APP], cwd=ROOT, capture_output=True, text=True)
    if base.returncode != 0:
        pytest.skip("the base revision is not in this repository")
    text = _patched_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the pin is the SITE rule (tests/_order_sites.py) applied to both sides, not a text count of the base:
    # the removal deletes order sites of app.py, so a count compared with the base would fail on it for the right reason.
    from tests._order_sites import order_sites

    for side in (base.stdout, text):
        assert side.count("broker.submit(") == 0
    before, after = order_sites(base.stdout), order_sites(text)
    assert set(after) <= set(before), f"the hunk added an order site in {sorted(set(after) - set(before))}"
    assert all(count <= before[name] for name, count in after.items()), "the hunk added a second OrderIntent( to a function"


# ============================================================ the JOIN CHECK (fails until the hunk is applied)
def test_JOIN_HUNK_app_py_calls_the_keep_trying_wiring():
    """JOIN CHECK. FAILS until the integrator applies ``hunks/app-py.patch`` to ``src/tbot/app.py``. When it is red
    at the join, the held read keeps trying nowhere: the flag in the reader is never switched on and the boot never
    says so."""
    text = (ROOT / APP).read_text()
    assert "apply_held_keep_trying(config, measured_quotes, read_only=read_only)" in text, (
        "JOIN HUNK MISSING: apply hunks/app-py.patch to src/tbot/app.py (patch -p1)")
    assert "report_held_keep_trying(" in text


def test_JOIN_HUNK_app_py_watch_gate_asks_the_builder():
    """JOIN CHECK. FAILS until ``hunks/app-py.patch`` is applied: the idle-gap watch's gate is still the strict one."""
    fn = _function(ast.parse((ROOT / APP).read_text()), "_watch_gate")
    attrs = {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
    assert "watch_gate_reason" in attrs, "JOIN HUNK MISSING: apply hunks/app-py.patch to src/tbot/app.py (patch -p1)"


# ============================================================ fix round 1, S1: the held-read boot line (hunks/app-py-2.patch)
def _base_app() -> str:
    base = subprocess.run(["git", "show", "973d15e3:" + APP], cwd=ROOT, capture_output=True, text=True)
    if base.returncode != 0:
        pytest.skip("the base revision is not in this repository")
    return base.stdout


def test_the_two_patches_apply_to_the_base_in_either_order():
    """Both hunks are made from ``973d15e3``'s ``app.py`` and touch different lines: either order applies, and each alone."""
    if shutil.which("patch") is None:
        pytest.skip("patch is not available")
    base = _base_app()
    results = []
    for order in ((PATCH, PATCH2), (PATCH2, PATCH), (PATCH,), (PATCH2,)):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / APP
            target.parent.mkdir(parents=True)
            target.write_text(base)
            for patch in order:
                _apply(Path(tmp), patch)
            text = target.read_text()
            ast.parse(text)
            results.append(text)
    assert results[0] == results[1], "the two hunks do not commute"


def test_the_held_read_boot_line_said_one_request_in_both_states():
    """The held-read boot line printed row 19's rule ("at most one option request a cycle ... skipped when <row 19's pause
    words>") whatever the key said. With the second hunk it reads the rule in force: both the request count and the pause
    words come from the reader's state, and a reader that says nothing gets the words true in both states."""
    text = _patched_text()
    fn = _function(ast.parse(text), "_report_held_read")
    called = {n.func.id for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert {"held_read_pause_words", "held_read_request_words"} <= called
    assert "at most one option request a cycle" not in text.split("def _report_held_read", 1)[1].split("\ndef ", 1)[0], \
        "the boot line still says one request in both states"
    assert "from tbot.data.webull_held_read import HeldReader, held_read_request_words" in text
    if MARK2 in (ROOT / APP).read_text():                       # the integrator applied it: run the real line
        from types import SimpleNamespace

        import tbot.data.webull_held_read as whr
        import tbot.data.webull_quotes as wq
        from tbot.app import _report_held_read
        from tbot.config import load_config

        config = dict(load_config({}))
        for state in (True, False, None):
            reader = SimpleNamespace() if state is None else SimpleNamespace(keeps_trying=state)
            line = _report_held_read(config, config, {}, {}, reader, builder_present=True, read_only=False)
            assert wq.held_read_pause_words(state) in line, (state, line)
            assert f"at most {whr.held_read_request_words(state)} a cycle" in line, (state, line)
            assert line.startswith("held read: ON, act."), line


def test_JOIN_HUNK_app_py_2_boot_line_reads_the_rule_in_force():
    """JOIN CHECK. FAILS until the integrator applies ``hunks/app-py-2.patch`` to ``src/tbot/app.py``. When it is red at the
    join, the held-read boot line says row 19's rule while the key is ON (the paper default)."""
    text = (ROOT / APP).read_text()
    assert MARK2 in text and "held_read_pause_words(keep" in text, (
        "JOIN HUNK MISSING: apply hunks/app-py-2.patch to src/tbot/app.py (patch -p1)")
