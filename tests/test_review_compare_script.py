"""The compare of X19 (``tests/removal_review_gate/compare_reviews.py``) can pass and can fail (G0 of the removal).

It runs on small folders made here, not on the real reference (the real reference runs outside pytest: ``tests/removal_review_gate/run_reviews.py``
writes a run, the compare reads it; a group runs both and reads the result). Tests named after the mistake:

* ``test_a_changed_long_term_line_passed_the_compare`` -- a ``long_term`` line that moved must fail unless the group names it.
* ``test_a_changed_line_under_a_long_term_heading_passed_the_compare`` -- the heading rule: a line with no strategy name that sits under one.
* ``test_a_line_of_a_removed_strategy_failed_the_compare`` -- those lines are listed and never fail.
* ``test_an_unrelated_changed_line_passed_the_compare`` -- "only lines of removed strategies may change".
* ``test_a_new_fault_word_line_passed_the_compare`` -- the fault-word set difference.
* ``test_a_fault_word_line_the_reference_holds_failed_the_compare`` -- a fault word the reference already holds is not new.
* ``test_a_clock_line_failed_the_compare`` -- the header clocks, ``generated_at`` and the folder paths are masked.
* ``test_the_pending_paper_change_lines_failed_the_compare`` -- the removal's pending rows change these on purpose (X19 4c).
* ``test_a_named_change_failed_the_compare`` -- the allow file names a change.
* ``test_a_missing_day_passed_the_compare`` -- a date missing from the run fails.
* ``test_the_exit_line_of_a_console_file_was_not_compared`` -- a script that raised must fail.
* ``test_the_compare_script_ran_from_the_command_line_failed`` -- the exit code of the script itself.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent / "removal_review_gate"


def _load():
    spec = importlib.util.spec_from_file_location("removal_gate_compare_reviews", HERE / "compare_reviews.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["removal_gate_compare_reviews"] = module
    spec.loader.exec_module(module)
    return module


cmp = _load()
DAY = "2026-12-02"

EOD = """# Review of 2 Dec 2026

Generated 14:30 ET, 0 rows still open. Read-only.

## 1. Paper (`long_term`)

- long_term TSLA261231C00470000: net $19.88 after fees (complete)
- held 142 min

## 2. The drive

- opening_drive: 3 windows, net -$12.00
- an unrelated line of the day

## 3. Data gaps

- nothing recorded
"""

RULES_MD = """# Daily rule review

Written Wed 2 Dec 2026, 14:30 ET by `scripts/daily_rule_review.py` (clock read by the script).

## 5c. Paper changes

- stop-10: live from Fri 27 Nov 06:32:42 ET.
- PENDING stop-x: built and not live.
"""

RULES_JSON = {"day": DAY, "generated_at": "2026-12-02T19:30:00+00:00", "paper_changes": {"changes": [{"id": "stop-10", "pending": False},
                                                                                                    {"id": "later", "pending": True}]},
              "strategies": {"long_term": {"net": 19.88}, "opening_drive": {"net": -12.0}}}


def _write(root: pathlib.Path, *, eod: str = EOD, rules_md: str = RULES_MD, rules_json: dict | None = None, exit_line: str = "exit: 0") -> pathlib.Path:
    (root / "eod").mkdir(parents=True, exist_ok=True)
    (root / "rules-daily").mkdir(parents=True, exist_ok=True)
    (root / "console").mkdir(parents=True, exist_ok=True)
    (root / "eod" / f"{DAY}.md").write_text(eod, encoding="utf-8")
    (root / "rules-daily" / f"{DAY}.md").write_text(rules_md, encoding="utf-8")
    (root / "rules-daily" / f"{DAY}.json").write_text(json.dumps(RULES_JSON if rules_json is None else rules_json), encoding="utf-8")
    for script in ("eod_review", "daily_rule_review"):
        (root / "console" / f"{DAY}-{script}.txt").write_text(f"{exit_line}\n{root}/eod/{DAY}.md\n", encoding="utf-8")
    return root


def _compare(tmp_path, *, allow=(), **run_kwargs):
    ref = _write(tmp_path / "reference")
    run = _write(tmp_path / "run", **run_kwargs)
    return cmp.run_compare(ref, run, [DAY], list(allow))


def test_two_equal_runs_passed_with_no_changed_line(tmp_path):
    failures, changed = _compare(tmp_path)
    assert failures == [] and changed == []


def test_a_changed_long_term_line_passed_the_compare(tmp_path):
    failures, changed = _compare(tmp_path, eod=EOD.replace("net $19.88", "net $19.89"))
    assert any(f.startswith("LONG_TERM line changed") for f in failures), failures
    assert {c["class"] for c in changed} == {"LONG_TERM"}


def test_a_changed_line_under_a_long_term_heading_passed_the_compare(tmp_path):
    failures, _ = _compare(tmp_path, eod=EOD.replace("held 142 min", "held 143 min"))
    assert any("LONG_TERM line changed" in f and "held 143 min" in f for f in failures), failures


def test_a_line_of_a_removed_strategy_failed_the_compare(tmp_path):
    failures, changed = _compare(tmp_path, eod=EOD.replace("3 windows, net -$12.00", "4 windows, net -$20.00"))
    assert failures == [], failures
    assert {c["class"] for c in changed} == {"REMOVED"} and len(changed) == 2


def test_an_unrelated_changed_line_passed_the_compare(tmp_path):
    failures, _ = _compare(tmp_path, eod=EOD.replace("an unrelated line of the day", "a changed line of the day"))
    assert any(f.startswith("OTHER line changed") for f in failures), failures


def test_a_new_fault_word_line_passed_the_compare(tmp_path):
    failures, _ = _compare(tmp_path, eod=EOD + "- the section could not be built\n")
    assert any(f.startswith("new fault-word line") for f in failures), failures


def test_a_fault_word_line_the_reference_holds_failed_the_compare(tmp_path):
    ref = _write(tmp_path / "reference", eod=EOD + "- the section could not be built\n")
    run = _write(tmp_path / "run", eod=EOD + "- the section could not be built\n")
    failures, changed = cmp.run_compare(ref, run, [DAY], [])
    assert failures == [] and changed == []


@pytest.mark.parametrize("word", ["could not", "failed", "not built", "not wired", "no line is printed", "returned no day"])
def test_every_fault_word_was_seen(tmp_path, word):
    failures, _ = _compare(tmp_path, eod=EOD + f"- a section {word} today\n")
    assert any(f.startswith("new fault-word line") for f in failures), (word, failures)


def test_a_clock_line_failed_the_compare(tmp_path):
    run_eod = EOD.replace("Generated 14:30 ET", "Generated 15:41 ET")
    run_rules = RULES_MD.replace("14:30 ET by", "15:41 ET by")
    failures, changed = _compare(tmp_path, eod=run_eod, rules_md=run_rules,
                                 rules_json={**RULES_JSON, "generated_at": "2026-12-02T20:41:00+00:00"})
    assert failures == [] and changed == [], (failures, changed)


def test_the_pending_paper_change_lines_failed_the_compare(tmp_path):
    failures, changed = _compare(tmp_path, rules_md=RULES_MD.replace("- PENDING stop-x: built and not live.", "- PENDING undo: another pending row."),
                                 rules_json={**RULES_JSON, "paper_changes": {"changes": [{"id": "stop-10", "pending": False},
                                                                                         {"id": "undo", "pending": True},
                                                                                         {"id": "again", "pending": True}]}})
    assert failures == [] and changed == [], (failures, changed)


def test_a_listed_change_of_a_real_row_failed_the_compare(tmp_path):
    """The pending mask drops only PENDING rows: a real change row that moved fails."""
    failures, _ = _compare(tmp_path, rules_json={**RULES_JSON, "paper_changes": {"changes": [{"id": "stop-10", "pending": False, "x": 1},
                                                                                             {"id": "later", "pending": True}]}})
    assert failures, "a changed real row was masked as pending"


def test_a_named_change_failed_the_compare(tmp_path):
    failures, _changed = _compare(tmp_path, allow=("net $19.89",), eod=EOD.replace("net $19.88", "net $19.89"))
    assert any("net $19.88" in f for f in failures), "the reference-side line is not named by the allow file"
    failures2, _ = _compare(tmp_path / "again", allow=("net $19.8",), eod=EOD.replace("net $19.88", "net $19.89"))
    assert failures2 == [], failures2


def test_a_missing_day_passed_the_compare(tmp_path):
    ref = _write(tmp_path / "reference")
    run = _write(tmp_path / "run")
    (run / "eod" / f"{DAY}.md").unlink()
    failures, _ = cmp.run_compare(ref, run, [DAY], [])
    assert any("the run holds no such file" in f for f in failures), failures


def test_the_exit_line_of_a_console_file_was_not_compared(tmp_path):
    failures, _ = _compare(tmp_path, exit_line="exit: RAISED ValueError: boom")
    assert any("the exit line differs" in f for f in failures), failures


def test_the_compare_script_ran_from_the_command_line_failed(tmp_path):
    ref = _write(tmp_path / "reference")
    same = _write(tmp_path / "same")
    changed = _write(tmp_path / "changed", eod=EOD.replace("net $19.88", "net $19.89"))
    base = [sys.executable, str(HERE / "compare_reviews.py"), "--reference", str(ref), "--dates", DAY]
    ok = subprocess.run([*base, "--run", str(same)], capture_output=True, text=True)
    bad = subprocess.run([*base, "--run", str(changed)], capture_output=True, text=True)
    assert ok.returncode == 0 and "PASS" in ok.stdout, ok.stdout + ok.stderr
    assert bad.returncode == 1 and "FAIL" in bad.stdout, bad.stdout + bad.stderr
