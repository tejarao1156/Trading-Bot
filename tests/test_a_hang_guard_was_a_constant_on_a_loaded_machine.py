"""A hang guard that is a constant measures the machine, not the code.

Three tests failed under load for one cause: a fixed limit. The two nested
``pytest`` runs used ``subprocess.run(..., timeout=300)`` -- the AC-3 gate was
refused on 28 Sep with ``TimeoutExpired 300.065 s`` on exactly that call while the
child was paused behind a busy machine -- and the node render helper used
``timeout=60`` at four places, which a machine at load 50 also exceeds without
anything being wrong. A timeout exists to kill a child that HAS hung; slow is not
hung.

The fix is ``load_tolerant_timeout(base_s)``: ``base`` times the one-minute load
average per core, clamped to ``[1, 6]``. That is not a loosened assertion -- no
test asserts on the duration -- and a child that really hangs still dies, at six
times its base at most.

The third case, the 0.10 s ledger-lock wait in the exit-arms golden test, is
covered in ``test_exit_arms_follow1.py`` (its control sits beside it). What is
here is the helper's arithmetic and, because a helper nobody calls is not a fix,
a scan that none of the five call sites went back to a number.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

from tests import offline_support
from tests.offline_support import load_tolerant_timeout

TESTS = Path(__file__).resolve().parent

# (file, what the timeout is on) -- the five sites named in the order that built this.
SITES = (
    "test_webull_chain_suite_isolation.py",
    "test_money_suite_isolation.py",
    "page_harness.py",
    "test_dashboard_render.py",
)


def _loaded(monkeypatch, load: float | None, cores: int | None):
    def getloadavg():
        if load is None:
            raise OSError("no load average here")
        return (load, load, load)

    monkeypatch.setattr(os, "getloadavg", getloadavg)
    monkeypatch.setattr(os, "cpu_count", lambda: cores)


def test_a_quiet_machine_gets_exactly_the_base_timeout(monkeypatch):
    _loaded(monkeypatch, 0.5, 8)
    assert load_tolerant_timeout(60.0) == 60.0
    _loaded(monkeypatch, 8.0, 8)
    assert load_tolerant_timeout(60.0) == 60.0


def test_a_machine_at_load_four_per_core_gets_four_times_the_timeout(monkeypatch):
    _loaded(monkeypatch, 32.0, 8)
    assert load_tolerant_timeout(60.0) == 240.0
    assert load_tolerant_timeout(300.0) == 1200.0


def test_a_hung_child_still_dies_at_six_times_its_base_at_most(monkeypatch):
    """The ceiling: load 50 on 8 cores is a factor of 6.25 and it is held at 6."""
    _loaded(monkeypatch, 50.0, 8)
    assert load_tolerant_timeout(60.0) == 360.0
    _loaded(monkeypatch, 10_000.0, 1)
    assert load_tolerant_timeout(300.0) == 1800.0


def test_an_unreadable_load_is_the_floor_and_not_a_guess(monkeypatch):
    _loaded(monkeypatch, None, 8)
    assert load_tolerant_timeout(60.0) == 60.0
    _loaded(monkeypatch, 40.0, None)           # cpu_count() is None: treat as one core
    assert load_tolerant_timeout(10.0) == 60.0


def test_the_helper_never_shrinks_a_timeout(monkeypatch):
    for load in (0.0, 0.01, 1.0, 3.0, 99.0):
        _loaded(monkeypatch, load, 4)
        assert load_tolerant_timeout(7.0) >= 7.0


def _numeric_timeouts(source: str) -> list[tuple[int, str]]:
    """Every ``timeout=<number>`` keyword in a call, and every ``timeout`` parameter
    whose default is a number: the two shapes the constants took."""
    found: list[tuple[int, str]] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "timeout" and isinstance(kw.value, ast.Constant) \
                        and isinstance(kw.value.value, (int, float)):
                    found.append((kw.value.lineno, f"timeout={kw.value.value}"))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            names = [a.arg for a in args.args + args.kwonlyargs]
            defaults = [None] * (len(args.args) - len(args.defaults)) + list(args.defaults)
            defaults += list(args.kw_defaults)
            for name, default in zip(names, defaults, strict=True):
                if name == "timeout" and isinstance(default, ast.Constant) \
                        and isinstance(default.value, (int, float)):
                    found.append((default.lineno, f"def {node.name}(timeout={default.value})"))
    return sorted(found)


def test_a_hang_guard_was_a_constant_on_a_loaded_machine():
    """The call sites: none of the files that started a child with a fixed timeout
    may go back to one. ``page_harness.run_page`` takes ``None`` and scales the
    base; the four others call the helper."""
    offenders = []
    for name in SITES:
        source = (TESTS / name).read_text(encoding="utf-8")
        for line, what in _numeric_timeouts(source):
            offenders.append(f"{name}:{line} {what}")
    assert not offenders, (
        "a child process is guarded by a fixed number of seconds, which measures the "
        "machine's load rather than a hang; wrap it in load_tolerant_timeout():\n  "
        + "\n  ".join(offenders))


def test_the_scan_sees_the_constants_it_was_written_for():
    """Control: the scan reads both shapes -- a keyword on a call and a parameter's
    default -- so it cannot pass by looking at nothing."""
    bad = ("import subprocess\n"
           "def run_page(body, *, timeout: float = 60.0):\n"
           "    subprocess.run(['x'], timeout=300)\n"
           "    subprocess.run(['x'], timeout=timeout)\n")
    assert _numeric_timeouts(bad) == [(2, "def run_page(timeout=60.0)"),
                                      (3, "timeout=300")]
    assert _numeric_timeouts(
        "subprocess.run(['x'], timeout=load_tolerant_timeout(300))") == []


@pytest.mark.parametrize("name", SITES)
def test_every_site_imports_the_one_helper(name):
    """And each site reaches the one function rather than a private copy of the
    arithmetic: a second copy is how the ceiling drifts."""
    source = (TESTS / name).read_text(encoding="utf-8")
    assert "load_tolerant_timeout" in source, name
    assert "getloadavg" not in source, f"{name} computes its own load factor"
    assert offline_support.load_tolerant_timeout is load_tolerant_timeout
