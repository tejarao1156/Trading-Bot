"""The paired reader of the opening-drive shadow arms (``tbot.research.od_arms``, 22 Nov 2026).

The pre-registration (``docs/research/opening-drive-arms-preregistration-2026-11-22.md``) judges each arm by the net of the arm
minus the net of ``opening_drive@base`` on every paired judged session. The nightly loop does not compute that difference. The
reader reads the loop's own database, read only. Every test is named after a mistake the reader could make; the database
under test is built with the loop's own tables (``loop_db.open_db``).
"""
from __future__ import annotations

import ast
import copy
import datetime as dt
import hashlib
import json
import pathlib
import sqlite3
import subprocess
import sys

import pytest

from tbot.research import od_arms
from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import stats as rule_stats
from tbot.shadow_learning.rules.adapters import JUDGING_TIER
from tbot.shadow_learning.rules.research import loop_db
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    live_seed_rows,
    real_dead_families,
    write_trials,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
SEED = ROOT / "rules" / "seed"
ARM, OTHER, CONTROL = "opening_drive@adx20", "opening_drive@inverse", "opening_drive@base"
FIRST = dt.date(2026, 11, 23)
HASH = "ab" * 32


def _day(i: int) -> str:
    return (FIRST + dt.timedelta(days=i)).isoformat()


def _row(rule: str, i: int, net, *, judged=1, exposure=None, lots=None, tier=JUDGING_TIER, version=1, rule_hash=HASH,
         s=None, r=None) -> dict:
    lots_ = (1 if net not in (None, 0, 0.0) else 0) if lots is None else lots
    paired = {"S": {"lots_paired": 0 if s is None else 1, "paired": 0.0 if s is None else s},
              "R": {"lots_paired": 0 if r is None else 1, "paired": 0.0 if r is None else r}}
    return {"rule_id": rule, "version": version, "tier": tier, "session_date": _day(i), "judged": judged,
            "exposure": (1 if lots_ else 0) if exposure is None else exposure, "lots": lots_, "net": net,
            "rule_hash": rule_hash, "paired_json": json.dumps(paired)}


def _lot(rule: str, i: int, n: int, *, version=1, tier=JUDGING_TIER) -> list[dict]:
    return [{"rule_id": rule, "version": version, "tier": tier, "session_date": _day(i), "lot_no": k,
             "status": "closed", "counted": 1, "pnl": 1.0} for k in range(n)]


def _build(tmp_path, results: list[dict], lots: list[dict] | None = None, stages: list[dict] | None = None):
    conn = loop_db.open_db(tmp_path / "loop")
    try:
        loop_db.insert_rows(conn, "session_result", results)
        if lots:
            loop_db.insert_rows(conn, "lot", lots)
        if stages:
            loop_db.insert_rows(conn, "stage", stages)
    finally:
        conn.close()
    return loop_db.db_path(tmp_path / "loop")


def _winner(n: int, *, arm=ARM, lots_each: int = 1) -> tuple[list[dict], list[dict]]:
    """``n`` sessions where the arm clearly beats the control: nets 20 to 24 against 8, matched random arms positive."""
    rows, lots = [], []
    for i in range(n):
        rows.append(_row(arm, i, 20.0 + i % 5, lots=lots_each, s=3.0, r=2.0))
        rows.append(_row(CONTROL, i, 8.0, lots=1))
        lots += _lot(arm, i, lots_each)
    return rows, lots


# ===================================================================== one field differs
def _file(name: str) -> dict:
    return json.loads((SEED / f"{name}.json").read_text())


def test_an_arm_differed_from_the_control_in_more_than_one_field():
    """The seed arm adds ONE condition to the control's file: nothing else differs but the header fields."""
    arm, control = _file("opening_drive@adx20"), _file("opening_drive@base")
    assert od_arms.field_differences(arm, control) == ["entry.conditions"]
    assert od_arms.one_field_problem(arm, control) is None


@pytest.mark.parametrize("path, value", [
    ("exit.stop_fraction", 0.2), ("exit.max_hold_minutes", 90), ("instrument.dte_max", 30), ("risk.entries_per_day", 5),
    ("entry.window", {"start_minute": 6, "end_minute": 60}), ("instrument.cost_cap", 1000.0),
    ("exit.rungs", [{"kind": "target", "fraction": "base"}]), ("risk.cooloff_minutes", 0),
])
def test_an_arm_that_changed_a_second_field_was_read_as_one_field(path, value):
    arm, control = _file("opening_drive@adx20"), _file("opening_drive@base")
    *parents, leaf = path.split(".")
    node = arm
    for key in parents:
        node = node[key]
    node[leaf] = value
    problem = od_arms.one_field_problem(arm, control)
    assert problem is not None and path in problem and "2 fields" in problem, problem


def test_an_arm_that_changed_only_an_exit_was_called_an_entry_arm():
    arm, control = _file("opening_drive@base"), _file("opening_drive@base")
    arm["exit"]["stop_fraction"] = 0.2
    problem = od_arms.one_field_problem(arm, control)
    assert problem is not None and "exit.stop_fraction" in problem and "not one of" in problem


def test_an_arm_equal_to_its_control_was_called_a_test():
    arm = _file("opening_drive@base")
    arm["rule_id"], arm["status_wanted"], arm["hypothesis"] = "opening_drive@copy", "observed", "a copy"
    assert "tests nothing" in od_arms.one_field_problem(arm, _file("opening_drive@base"))


def test_a_replaced_condition_was_read_as_an_added_one():
    """An added condition is the control's list plus ONE: a changed threshold, a replaced condition and a second condition are
    not. (Read against the base, the seed arm is one more; read against itself, a changed threshold is not.)"""
    base, arm = _file("opening_drive@base"), _file("opening_drive@adx20")
    assert od_arms.one_field_problem(arm, base) is None
    changed = copy.deepcopy(arm)
    changed["entry"]["conditions"][0]["value"] = 25.0
    assert "ONE condition" in od_arms.one_field_problem(changed, arm)
    two = copy.deepcopy(arm)
    two["entry"]["conditions"].append({"feature": "adx5", "op": ">=", "value": 20.0})
    assert "ONE condition" in od_arms.one_field_problem(two, base)
    replaced = copy.deepcopy(arm)
    replaced["entry"]["conditions"] = [{"feature": "rsi5", "op": "<=", "value": 30.0}]
    assert od_arms.one_field_problem(replaced, arm) is not None


def test_a_side_or_direction_arm_was_refused_as_a_different_field():
    puts, control = _file("opening_drive@base"), _file("opening_drive@base")
    puts["instrument"]["side"] = "put"
    assert od_arms.one_field_problem(puts, control) is None
    fade = _file("opening_drive@base")
    fade["entry"]["direction"] = "inverse"
    assert od_arms.one_field_problem(fade, control) is None
    both = copy.deepcopy(fade)
    both["instrument"]["side"] = "put"
    assert "2 fields" in od_arms.one_field_problem(both, control)


def test_a_key_missing_from_the_arm_was_not_a_difference():
    arm, control = _file("opening_drive@adx20"), _file("opening_drive@base")
    del arm["risk"]["cooloff_minutes"]
    assert "risk.cooloff_minutes" in od_arms.field_differences(arm, control)


# ================================================================ the pairs and the control
def test_the_paired_reader_compared_an_arm_with_the_wrong_control(tmp_path):
    """The control is ``opening_drive@base``: a decoy control of another strategy, an older version of the control and the
    arm's rows in another tier must not move the difference."""
    rows = []
    for i in range(3):
        rows += [_row(ARM, i, 30.0), _row(CONTROL, i, 10.0, version=2),
                 _row(CONTROL, i, 999.0, version=1),                                  # an OLDER version of the control
                 _row("long_term@base", i, -500.0),                                    # another strategy
                 _row(ARM, i, 77.0, tier="cboe_delayed"), _row(CONTROL, i, 1.0, tier="cboe_delayed", version=2)]
    path = _build(tmp_path, rows)
    got = od_arms.arm_results(path, (ARM, OTHER))
    result = got[0]
    assert result.paired == 3 and result.mean_difference == pytest.approx(20.0)
    assert result.arm_mean_net == pytest.approx(30.0) and result.control_mean_net == pytest.approx(10.0)
    assert result.other_tiers == ("cboe_delayed",), "another tier is named and left out, never blended"


def test_the_newest_version_of_the_arm_was_not_the_one_read(tmp_path):
    rows = [_row(ARM, 0, 5.0, version=1), _row(ARM, 0, 50.0, version=2), _row(CONTROL, 0, 10.0)]
    got = od_arms.arm_results(_build(tmp_path, rows), (ARM,))
    assert got[0].mean_difference == pytest.approx(40.0)


def test_a_no_lot_session_was_dropped_from_the_pair(tmp_path):
    """The arm may skip a day the control traded: a judged session with no lot and no carry is 0.00, a stored 0.0 or a NULL,
    and the pair stays (D = -control net)."""
    rows = [_row(ARM, 0, None, lots=0, exposure=0), _row(CONTROL, 0, 50.0),
            _row(ARM, 1, 0.0, lots=0, exposure=0), _row(CONTROL, 1, 30.0),
            _row(ARM, 2, 10.0), _row(CONTROL, 2, 10.0)]
    result = od_arms.arm_results(_build(tmp_path, rows), (ARM,))[0]
    assert result.paired == 3 and result.unknown_net == 0
    assert result.mean_difference == pytest.approx((-50.0 - 30.0 + 0.0) / 3)
    assert result.arm_mean_net == pytest.approx(10.0 / 3)


def test_a_control_with_no_lot_was_dropped_from_the_pair(tmp_path):
    rows = [_row(ARM, 0, 12.0), _row(CONTROL, 0, None, lots=0, exposure=0)]
    result = od_arms.arm_results(_build(tmp_path, rows), (ARM,))[0]
    assert result.paired == 1 and result.mean_difference == pytest.approx(12.0)


def test_a_degraded_session_was_paired(tmp_path):
    """Not judged for either rule: out for both. The arm judged and the control not: out. The control row missing: out."""
    rows = [_row(ARM, 0, 10.0), _row(CONTROL, 0, 5.0),
            _row(ARM, 1, 10.0), _row(CONTROL, 1, 5.0, judged=0),
            _row(ARM, 2, 10.0, judged=0), _row(CONTROL, 2, 5.0),
            _row(ARM, 3, 10.0),
            _row(ARM, 4, 10.0, judged=0), _row(CONTROL, 4, 5.0, judged=0)]
    result = od_arms.arm_results(_build(tmp_path, rows), (ARM,))[0]
    assert result.paired == 1 and result.not_paired == 4


def test_a_judged_session_with_an_unknown_net_was_counted_as_zero(tmp_path):
    """A lot (or a carry) and no stored net is unknown, not zero: the session is left out and counted."""
    rows = [_row(ARM, 0, None, lots=2, exposure=1), _row(CONTROL, 0, 5.0),
            _row(ARM, 1, 4.0), _row(CONTROL, 1, 1.0)]
    result = od_arms.arm_results(_build(tmp_path, rows), (ARM,))[0]
    assert result.paired == 1 and result.unknown_net == 1
    assert result.mean_difference == pytest.approx(3.0)


# ====================================================================== under 30 is insufficient
def test_a_pass_was_declared_below_30_sessions(tmp_path):
    rows, lots = _winner(29)
    text = "\n".join(od_arms.report_lines(_build(tmp_path, rows, lots), (ARM, OTHER)))
    assert "29 paired judged session(s)" in text and "INSUFFICIENT (29 of 30" in text
    assert "PASS" not in text and "UNDECIDED" not in text and "STOPPED" not in text
    assert "bootstrap" not in text and "Holm-adjusted" not in text and "Pass rule" not in text
    assert "mean difference" not in text.lower() and "Mean net" not in text and "+$" not in text
    assert "no p, no test, no verdict word" in text
    result = od_arms.arm_results(_build(tmp_path / "again", rows, lots), (ARM, OTHER))[0]
    assert result.p is None and result.tests == {} and result.label.startswith("INSUFFICIENT")


def test_the_30th_paired_session_was_not_the_first_with_a_verdict(tmp_path):
    rows, lots = _winner(30)
    result = od_arms.arm_results(_build(tmp_path, rows, lots), (ARM, OTHER))[0]
    assert result.paired == 30 and result.p is not None and result.holm_p is not None
    assert all(result.tests.values()), result.tests
    assert result.label.startswith("PASS") and result.kill is None
    text = "\n".join(od_arms.report_lines(_build(tmp_path / "again", rows, lots), (ARM, OTHER)))
    assert "Pass rule (all five)" in text and "never SUPPORTED" in text


def test_the_second_arm_that_was_never_registered_was_dropped_from_the_family(tmp_path):
    """K is 2 whatever is in the database: with one arm registered, Holm still multiplies the best p by 2."""
    rows, lots = _winner(40)
    result = od_arms.arm_results(_build(tmp_path, rows, lots), (ARM, OTHER))[0]
    assert result.p is not None
    assert result.holm_p == pytest.approx(min(1.0, 2 * result.p))
    one_arm = od_arms.arm_results(_build(tmp_path / "b", rows, lots), (ARM,))[0]
    assert one_arm.holm_p == pytest.approx(min(1.0, od_arms.FAMILY_K * one_arm.p)), \
        "an arm read alone is still judged as one of the family"
    unregistered = od_arms.arm_results(_build(tmp_path / "c", rows, lots), (ARM, OTHER))[1]
    assert unregistered.registered is False and "not registered" in unregistered.label


# =================================================================== the five parts of the pass rule
def _full(**over) -> od_arms.ArmResult:
    base = dict(arm_id=ARM, control_id=CONTROL, tier=JUDGING_TIER, registered=True, paired=40, arm_lots=45,
                arm_mean_net=5.0, mean_difference=4.0, without_best=3.0, mean_paired_s=1.0, mean_paired_r=1.0, holm_p=0.01)
    base.update(over)
    return od_arms.ArmResult(**base)


def test_the_pass_rule_was_met_with_a_part_missing():
    assert all(od_arms._pass_tests(_full()).values())
    broken = {
        "at least 30 paired sessions and 30 closed lots": dict(arm_lots=29),
        "Holm-adjusted p at most 0.05": dict(holm_p=0.06),
        "arm's own mean net above 0": dict(arm_mean_net=0.0),
        "vs arm S and vs arm R above 0": dict(mean_paired_r=-0.1),
        "mean difference above 0 without the best session": dict(without_best=0.0),
    }
    for name, change in broken.items():
        tests = od_arms._pass_tests(_full(**change))
        assert tests[name] is False and sum(1 for ok in tests.values() if not ok) == 1, (name, tests)


def test_an_unknown_figure_passed_its_test():
    for change in (dict(arm_lots=None), dict(holm_p=None), dict(arm_mean_net=None), dict(mean_paired_s=None),
                   dict(mean_paired_r=None), dict(without_best=None)):
        assert not all(od_arms._pass_tests(_full(**change)).values()), change


def test_an_arm_that_lost_less_than_the_control_was_called_a_pass(tmp_path):
    """Beating the control while losing money is "not shown": the arm's own mean net must be above zero."""
    rows = []
    for i in range(35):
        rows += [_row(ARM, i, -5.0 - i % 3, s=3.0, r=2.0), _row(CONTROL, i, -30.0)]
    result = od_arms.arm_results(_build(tmp_path, rows, [r for i in range(35) for r in _lot(ARM, i, 1)]), (ARM, OTHER))[0]
    assert result.mean_difference > 20 and result.arm_mean_net < 0
    assert result.tests["arm's own mean net above 0"] is False and not result.label.startswith("PASS")


def test_one_session_carried_the_pass(tmp_path):
    """One big day makes the mean positive; without it the mean difference is not above zero."""
    rows = []
    for i in range(30):
        rows += [_row(ARM, i, 100.0 if i == 7 else 0.5, s=1.0, r=1.0), _row(CONTROL, i, 1.5)]
    result = od_arms.arm_results(_build(tmp_path, rows, [r for i in range(30) for r in _lot(ARM, i, 1)]), (ARM, OTHER))[0]
    assert result.mean_difference > 0 and result.without_best < 0
    assert result.tests["mean difference above 0 without the best session"] is False
    assert not result.label.startswith("PASS")


def test_the_random_arms_were_averaged_over_sessions_that_had_none(tmp_path):
    """``paired_s`` and ``paired_r`` are the means over the sessions where the loop paired a lot (``lots_paired`` above
    zero); a session with none is not a zero in the mean."""
    rows = []
    for i in range(30):
        rows += [_row(ARM, i, 20.0 + i % 4, s=4.0 if i % 2 == 0 else None, r=2.0), _row(CONTROL, i, 8.0)]
    result = od_arms.arm_results(_build(tmp_path, rows), (ARM, OTHER))[0]
    assert result.mean_paired_s == pytest.approx(4.0) and result.mean_paired_r == pytest.approx(2.0)


def test_a_session_with_no_paired_lot_made_the_random_arm_mean_zero(tmp_path):
    rows = []
    for i in range(30):
        rows += [_row(ARM, i, 20.0 + i % 4), _row(CONTROL, i, 8.0)]                     # no matched lots at all
    result = od_arms.arm_results(_build(tmp_path, rows), (ARM, OTHER))[0]
    assert result.mean_paired_s is None and result.mean_paired_r is None
    assert result.tests["vs arm S and vs arm R above 0"] is False, "unknown is not above zero"


# ===================================================================================== the kills
def test_a_losing_arm_was_read_past_the_30th_paired_session(tmp_path):
    """(a): at the 30th paired session the mean difference or the arm's own mean net is at or below zero: stop. The first
    30 sessions are read, so later wins do not undo it."""
    rows, lots = [], []
    for i in range(45):
        a = -5.0 if i < 30 else 50.0
        rows += [_row(ARM, i, a, s=2.0, r=2.0), _row(CONTROL, i, -1.0 if i < 30 else 5.0)]
        lots += _lot(ARM, i, 1)
    result = od_arms.arm_results(_build(tmp_path, rows, lots), (ARM, OTHER))[0]
    assert result.label == "STOPPED" and result.kill and result.kill.startswith("(a)")


def test_a_rule_the_loop_retired_was_read_on(tmp_path):
    rows, lots = _winner(12)
    stages = [{"rule_id": ARM, "version": 1, "stage": "RETIRED", "entered_at": "2026-12-20T22:00:00+00:00",
               "reason": "S5 futility"}]
    result = od_arms.arm_results(_build(tmp_path, rows, lots, stages), (ARM, OTHER))[0]
    assert result.kill and result.kill.startswith("(b)") and "S5 futility" in result.kill
    assert result.label.startswith("INSUFFICIENT"), "under 30 sessions the label is still insufficient"
    assert "Kill rule: (b)" in "\n".join(od_arms.report_lines(_build(tmp_path / "x", rows, lots, stages), (ARM, OTHER)))


def test_sixty_paired_sessions_without_a_pass_were_read_on(tmp_path):
    """(c): 60 paired sessions and no pass: stop. A mild, noisy winner that never clears Holm."""
    rows, lots = [], []
    for i in range(60):
        rows += [_row(ARM, i, 1.0 + (3.0 if i % 2 else -3.0) * (1 + i % 3), s=1.0, r=1.0), _row(CONTROL, i, 0.5)]
        lots += _lot(ARM, i, 1)
    result = od_arms.arm_results(_build(tmp_path, rows, lots), (ARM, OTHER))[0]
    assert result.paired == 60 and not all(result.tests.values())
    assert result.kill is not None and (result.kill.startswith("(c)") or result.kill.startswith("(a)")), result.kill


def test_an_inactive_arm_was_read_past_60_sessions():
    pairs = [od_arms.Pair(f"2026-12-{(i % 28) + 1:02d}", 1.0, 0.5, 0 if i else 1, None, None) for i in range(60)]
    assert od_arms._kill(pairs, 1, None, False).startswith("(d)")
    pairs_ok = [od_arms.Pair(f"d{i}", 1.0, 0.5, 1, None, None) for i in range(60)]
    assert od_arms._kill(pairs_ok, 60, None, False).startswith("(c)")
    assert od_arms._kill(pairs_ok, 60, None, True) is None


# ========================================================================= the seed and the stats
def test_the_seed_of_the_bootstrap_was_not_a_number_the_stats_accept():
    """The brief said "first 8 bytes"; ``stats.decision_p`` refuses 2**32 or more. Four bytes, as the loop's gates take."""
    seed = od_arms.seed_for(HASH)
    assert 0 <= seed < 2 ** 32
    assert seed == int.from_bytes(hashlib.sha256(("od-arms-v1|" + HASH).encode()).digest()[:4], "big")
    assert od_arms.seed_for("cd" * 32) != seed
    rule_stats.decision_p([1.0, 2.0, 1.5, 3.0, 2.5], resamples=50, seed=seed)       # does not raise


def test_the_resamples_were_not_the_loops():
    assert od_arms.RESAMPLES == rule_stats.S6_RESAMPLES == 20_000
    assert od_arms.MIN_PAIRED_SESSIONS == 30 and od_arms.MIN_ARM_LOTS == 30
    assert od_arms.HOLM_ALPHA == 0.05 and od_arms.FAMILY_K == 2 == len(od_arms.ARM_IDS)
    assert od_arms.KILL_PAIRED_SESSIONS == 60 and od_arms.INACTIVE_LOTS == 15


def test_a_constant_series_raised_in_the_reader(tmp_path):
    rows = []
    for i in range(30):
        rows += [_row(ARM, i, 10.0), _row(CONTROL, i, 10.0)]                           # D is 0 every session
    result = od_arms.arm_results(_build(tmp_path, rows), (ARM, OTHER))[0]
    assert result.p is None and result.p_note and "constant" in result.p_note
    assert result.holm_p is None and not result.label.startswith("PASS")


# =================================================================================== writes nothing
def _snapshot(folder: pathlib.Path) -> dict[str, str]:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def test_the_arm_report_wrote_under_the_live_data_dir(tmp_path):
    """The script prints and writes nothing: the database and its folder are byte for byte the same afterwards, and a
    run with no database creates none."""
    rows, lots = _winner(31)
    db = _build(tmp_path, rows, lots)
    home = tmp_path / "home"
    home.mkdir()
    before = _snapshot(tmp_path)
    env = {"HOME": str(home), "TBOT_DATA_DIR": str(tmp_path / "loop"), "PATH": "/usr/bin:/bin"}
    script = ROOT / "scripts" / "od_arms_report.py"
    run = subprocess.run([sys.executable, "-I", str(script), "--db", str(db)], capture_output=True, text=True, env=env,
                         cwd=str(tmp_path), check=False, timeout=300)
    assert run.returncode == 0, run.stderr
    assert "Opening-drive arms against opening_drive@base" in run.stdout and "opening_drive@adx20" in run.stdout
    assert _snapshot(tmp_path) == before
    missing = subprocess.run([sys.executable, "-I", str(script), "--db", str(tmp_path / "nothing.sqlite3")],
                             capture_output=True, text=True, env=env, cwd=str(tmp_path), check=False, timeout=300)
    assert missing.returncode == 0 and "no loop database" in missing.stdout
    assert _snapshot(tmp_path) == before and list(home.iterdir()) == []
    default = subprocess.run([sys.executable, "-I", str(script)], capture_output=True, text=True, env=env,
                             cwd=str(tmp_path), check=False, timeout=300)
    assert "Opening-drive arms against opening_drive@base" in default.stdout
    assert _snapshot(tmp_path) == before


def test_the_reader_opened_the_database_for_writing():
    text = (ROOT / "src" / "tbot" / "research" / "od_arms.py").read_text()
    assert "mode=ro" in text and "PRAGMA query_only=ON" in text
    for source in (text, (ROOT / "scripts" / "od_arms_report.py").read_text()):
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                assert name not in ("write_text", "write_bytes", "executescript", "executemany", "insert_rows",
                                    "transaction", "open_db", "unlink", "rename", "replace", "mkdir"), name
                if name == "open" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                    assert not set(str(node.args[1].value)) & set("wax+"), "a file was opened for writing"
                if name == "execute" and node.args and isinstance(node.args[0], ast.Constant):
                    sql = str(node.args[0].value).lstrip().upper()
                    assert sql.startswith(("SELECT", "PRAGMA QUERY_ONLY")), sql


def test_the_reader_connected_without_read_only_mode(tmp_path, monkeypatch):
    """The connection the reader makes is a read-only URI and is put in ``query_only`` before any query: what it opens, it
    cannot change."""
    rows, lots = _winner(3)
    db = _build(tmp_path, rows, lots)
    seen: list[str] = []
    real = sqlite3.connect

    def spy(target, *args, **kwargs):
        seen.append(str(target))
        conn = real(target, *args, **kwargs)
        seen.append("uri" if kwargs.get("uri") else "plain")
        return conn

    monkeypatch.setattr(sqlite3, "connect", spy)
    od_arms.report_lines(db)
    assert seen and "mode=ro" in seen[0] and seen[1] == "uri", seen
    conn = real(f"file:{db}?mode=ro", uri=True)
    try:
        conn.execute("PRAGMA query_only=ON")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO meta(key, value) VALUES ('x', 'y')")
    finally:
        conn.close()


def test_a_damaged_database_raised_in_the_reader(tmp_path):
    bad = tmp_path / "rule_loop.sqlite3"
    bad.write_bytes(b"this is not a database" * 50)
    assert "could not be read" in "\n".join(od_arms.report_lines(bad))
    empty = tmp_path / "empty" / "rule_loop.sqlite3"
    empty.parent.mkdir()
    sqlite3.connect(str(empty)).close()
    assert "could not be read" in "\n".join(od_arms.report_lines(empty))
    assert "no loop database" in "\n".join(od_arms.report_lines(None))


# ================================================================================ one freeze
def _register(tmp_path, rows: dict, files: dict[str, dict]):
    """Register each file under its own freeze (``rows[name]`` are the settings rows of that freeze), control first."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    for name, raw in files.items():
        folder = tmp_path / f"freeze-{name}"
        folder.mkdir()
        frozen = frozen_for_tests(folder, {**live_seed_rows(), **rows.get(name, {})})
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(raw))
        done = intake.submit_file(path, root=root, frozen=frozen, dead_families=real_dead_families(),
                                  trials_json=trials, now=NOW)
        assert isinstance(done, store.Registration), (name, getattr(done, "reason", ""))
    return root


def test_an_arm_and_its_control_were_registered_under_different_freezes(tmp_path):
    arm, control = _file("opening_drive@adx20"), _file("opening_drive@base")
    same = _register(tmp_path / "same", {}, {"control": control, "arm": arm})
    assert od_arms.freeze_difference(same, ARM, CONTROL) is None
    differ = _register(tmp_path / "differ", {"arm": {"opening_drive_move_threshold": 0.002}},
                       {"control": control, "arm": arm})
    said = od_arms.freeze_difference(differ, ARM, CONTROL)
    assert said and "opening_drive_move_threshold" in said and "not a one-field test" in said
    assert "not registered" in od_arms.freeze_difference(tmp_path / "empty", ARM, CONTROL)
