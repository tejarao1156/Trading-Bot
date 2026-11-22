"""HELD-READ-EVERY-5S: the one hunk this branch ships for ``src/tbot/app.py`` (``hunks/app-py.patch``, for the integrator).

``src/tbot/app.py`` is edited by another builder of the same night, so this branch does not touch it. The patch
(made with ``diff -u`` from a scratch copy of the file at ``973d15e3``, applied with ``patch -p1``) holds three
changes: the import of ``apply_held_keep_trying`` and ``report_held_keep_trying``; ``Application._watch_gate``
asking ``builder.watch_gate_reason()`` (the builder's own gate, ``None`` with ``held_read_keep_trying`` ON, else
``hold_reason()``; a test double without the method gives ``hold_reason()``); and ``build`` switching the Webull reader
and writing the boot line BEFORE the held reader is built.

Two kinds of test. The first group applies the patch to a copy of the file in a temporary folder (or reads the file
itself once the integrator has applied the hunk) and checks the shape: it passes today. **The second group is the
JOIN CHECK: ``test_JOIN_HUNK_*`` read the real ``src/tbot/app.py`` and FAIL until the integrator applies
``hunks/app-py.patch`` at the join.** They are the proof that the hunk is present; a green suite without them is not
a finished join.

The patch is applied with ``patch -p1``, never ``git apply`` (the home folder is itself a git repository, and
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
APP = "src/tbot/app.py"
MARK = "apply_held_keep_trying"


def _patched_text() -> str:
    """The text of ``app.py`` with the hunk applied: the file itself when the integrator already applied it."""
    text = (ROOT / APP).read_text()
    if MARK in text:
        return text
    if shutil.which("patch") is None:
        pytest.skip("patch is not available")
    assert PATCH.is_file(), "hunks/app-py.patch is missing"
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / APP
        target.parent.mkdir(parents=True)
        shutil.copy(ROOT / APP, target)
        for args in (["--dry-run"], []):
            done = subprocess.run(["patch", "-p1", "-s", *args, "-i", str(PATCH)], cwd=tmp,
                                  capture_output=True, text=True)
            assert done.returncode == 0, f"app-py.patch does not apply: {done.stdout} {done.stderr}"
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
    for needle in ("broker.submit(", "OrderIntent("):
        assert text.count(needle) == base.stdout.count(needle), needle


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
