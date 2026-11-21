"""`ruff check` at the repository root had 33 errors in three old files (LINT-1, 20 Nov 2026).

The gap hunt ran the root check and found `docs/research/scripts/indicator_edge.py`,
`indicator_edge_stress.py` and the repository-root `test_selfcheck.py` failing. CLAUDE.md "Working
practice": "`ruff check` and the full suite pass before anything is called done." A root check that
is red for old reasons hides a new error among the old ones, so a person stops reading it.

This runs the same command a person runs, from the repository root.

**A gate that skips is not a gate (G5 verifier, D12, 21 Nov 2026).** The test used to skip when
``python -m ruff`` did not answer in the test interpreter, so a run from an interpreter without ruff
reported the lint gate as passed-by-skipping, in a line most people never read. ruff is a declared
dev dependency (``pyproject.toml``, ``dev``), so its absence is a broken environment and the test
now FAILS, with the way to fix it. The one way to skip is explicit and named: set
``TBOT_ALLOW_SKIP_ROOT_RUFF=1``, and the skip says so.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALLOW_SKIP = "TBOT_ALLOW_SKIP_ROOT_RUFF"
"""The one way to skip the root lint gate on purpose (a host that cannot install the dev set)."""


def _ruff() -> list[str] | None:
    probe = subprocess.run([sys.executable, "-m", "ruff", "--version"],
                           capture_output=True, text=True, check=False)
    return [sys.executable, "-m", "ruff"] if probe.returncode == 0 else None


def _require_ruff(ruff: list[str] | None, environ: dict[str, str]) -> list[str]:
    """``ruff`` as a command, or a FAILURE (never a quiet skip) when this interpreter has none."""
    if ruff is not None:
        return ruff
    if environ.get(ALLOW_SKIP) == "1":
        pytest.skip(f"ruff is not installed in this interpreter, and {ALLOW_SKIP}=1 says to skip "
                    "the root lint gate: nothing was checked")
    pytest.fail("ruff is not installed in this interpreter, so the root lint gate could not run. "
                "ruff is a declared dev dependency (pip install '.[dev]'). To skip this gate on "
                f"purpose set {ALLOW_SKIP}=1; a skip is reported as nothing checked.")


def test_the_root_ruff_check_was_not_clean():
    ruff = _require_ruff(_ruff(), dict(os.environ))

    done = subprocess.run([*ruff, "check", "--output-format", "concise"], cwd=ROOT,
                          capture_output=True, text=True, check=False)

    assert done.returncode == 0, "ruff check at the repository root is not clean:\n" + (
        done.stdout[-3000:])


def test_the_waived_research_scripts_are_named_not_globbed():
    """Only the two frozen scripts are waived. A new script under docs/research/scripts is
    linted like any other file."""
    import tomllib

    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    waived = config["tool"]["ruff"]["lint"]["per-file-ignores"]

    assert sorted(waived) == ["docs/research/scripts/indicator_edge.py",
                              "docs/research/scripts/indicator_edge_stress.py"]
    for codes in waived.values():
        assert set(codes) <= {"B023", "E401", "E701", "E702", "F841", "I001"}, codes
    assert "exclude" not in config["tool"]["ruff"], (
        "a blanket exclude would hide new files; waive named rules for named files")


def _outcome(ruff: list[str] | None, environ: dict[str, str]) -> str:
    """What ``_require_ruff`` does: ``"ran"``, ``"skipped"`` or ``"failed"``. Asked by catching the
    outcome, because a skip raised inside a test would otherwise turn THIS test into a skip."""
    try:
        _require_ruff(ruff, environ)
    except pytest.skip.Exception:
        return "skipped"
    except pytest.fail.Exception:
        return "failed"
    return "ran"


def test_the_root_ruff_gate_skipped_without_ruff():
    """With no ruff in the interpreter the gate fails; it skips only when told to, by name."""
    assert _outcome(None, {}) == "failed", "a missing ruff must not pass the gate by skipping"
    assert _outcome(None, {ALLOW_SKIP: "0"}) == "failed", "anything but \"1\" is not the opt-out"
    assert _outcome(None, {ALLOW_SKIP: "1"}) == "skipped"
    assert _outcome(["ruff"], {}) == "ran", "a present ruff is used as it is"
    assert _require_ruff(["ruff"], {}) == ["ruff"]


def test_the_root_ruff_gate_found_no_ruff_in_the_test_interpreter():
    """This interpreter has ruff (a dev dependency); if it does not, this is where it is said."""
    assert _ruff() is not None, (
        "`python -m ruff` did not answer in the test interpreter; install the dev set "
        "(pip install '.[dev]')")
