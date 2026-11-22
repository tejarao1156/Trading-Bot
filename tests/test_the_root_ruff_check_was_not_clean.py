"""`ruff check` at the repository root had 33 errors in three old files (LINT-1, 20 Nov 2026).

The gap hunt ran the root check and found `docs/research/scripts/indicator_edge.py`,
`indicator_edge_stress.py` and the repository-root `test_selfcheck.py` failing. CLAUDE.md "Working
practice": "`ruff check` and the full suite pass before anything is called done." A root check that
is red for old reasons hides a new error among the old ones, so a person stops reading it.

This runs the same command a person runs, from the repository root.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _ruff() -> list[str] | None:
    probe = subprocess.run([sys.executable, "-m", "ruff", "--version"],
                           capture_output=True, text=True, check=False)
    return [sys.executable, "-m", "ruff"] if probe.returncode == 0 else None


def test_the_root_ruff_check_was_not_clean():
    ruff = _ruff()
    if ruff is None:
        pytest.skip("ruff is not installed in this interpreter")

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
