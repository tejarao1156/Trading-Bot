"""The paired reader of the opening-drive shadow arms (``tbot.research.od_arms``, 22 Nov 2026; fix round 1 the same day).

The pre-registration (``docs/research/opening-drive-arms-preregistration-2026-11-22.md``) judges each arm by the net of the arm
minus the net of ``opening_drive@base`` on every paired judged session, at two looks. The nightly loop does not compute that
difference. The reader reads the loop's database, read only. Every test is named after a mistake the reader could make; the
database under test is built with the loop's own tables (``loop_db.open_db``). The looks, the identity of the rules and the
freeze checks have their own files: ``test_od_arms_looks.py`` and ``test_od_arms_registry.py``.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import sqlite3
import subprocess
import sys

import pytest

from tbot.research import od_arms
from tbot.shadow_learning.rules import stats as rule_stats
from tbot.shadow_learning.rules.adapters import JUDGING_TIER
from tests._od_arms_support import (
    ARM,
    CONTROL,
    HASH,
    OTHER,
    ROOT,
    SEED,
    TEST_EXPECTED,
    VERSIONS,
    build,
    lot,
    read,
    row,
    text,
    winner,
)


def _file(name: str) -> dict:
    folder = VERSIONS if name == OTHER else SEED
    return json.loads((folder / f"{name}.json").read_text())


# ===================================================================== one field differs
def test_an_arm_differed_from_the_control_in_more_than_one_field():
    """The seed arm adds ONE condition to the control's file: nothing else differs but the header fields."""
    arm, control = _file(ARM), _file(CONTROL)
    assert od_arms.field_differences(arm, control) == ["entry.conditions"]
    assert od_arms.one_field_problem(arm, control) is None


def test_the_fade_arm_version_differed_from_the_control_in_more_than_one_field():
    """Version 2 of the fade arm is the control's file with the direction reversed: ``version`` and ``parent`` are header fields
    (they say which version of a registered rule this is), not tested content."""
    arm, control = _file(OTHER), _file(CONTROL)
    assert od_arms.field_differences(arm, control) == ["entry.direction"]
    assert od_arms.one_field_problem(arm, control) is None
    assert arm["version"] == 2 and control["version"] == 1


@pytest.mark.parametrize("path, value", [
    ("exit.stop_fraction", 0.2), ("exit.max_hold_minutes", 90), ("instrument.dte_max", 30), ("risk.entries_per_day", 5),
    ("entry.window", {"start_minute": 6, "end_minute": 60}), ("instrument.cost_cap", 1000.0),
    ("exit.rungs", [{"kind": "target", "fraction": "base"}]), ("risk.cooloff_minutes", 0),
])
def test_an_arm_that_changed_a_second_field_was_read_as_one_field(path, value):
    arm, control = _file(ARM), _file(CONTROL)
    *parents, leaf = path.split(".")
    node = arm
    for key in parents:
        node = node[key]
    node[leaf] = value
    problem = od_arms.one_field_problem(arm, control)
    assert problem is not None and path in problem and "2 fields" in problem, problem


def test_an_arm_that_changed_only_an_exit_was_called_an_entry_arm():
    arm, control = _file(CONTROL), _file(CONTROL)
    arm["exit"]["stop_fraction"] = 0.2
    problem = od_arms.one_field_problem(arm, control)
    assert problem is not None and "exit.stop_fraction" in problem and "not one of" in problem


def test_an_arm_equal_to_its_control_was_called_a_test():
    arm = _file(CONTROL)
    arm["rule_id"], arm["status_wanted"], arm["hypothesis"] = "opening_drive@copy", "observed", "a copy"
    assert "tests nothing" in od_arms.one_field_problem(arm, _file(CONTROL))


def test_a_replaced_condition_was_read_as_an_added_one():
    """An added condition is the control's list plus ONE: a changed threshold, a replaced condition and a second condition are
    not. (Read against the base, the seed arm is one more; read against itself, a changed threshold is not.)"""
    base, arm = _file(CONTROL), _file(ARM)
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
    puts, control = _file(CONTROL), _file(CONTROL)
    puts["instrument"]["side"] = "put"
    assert od_arms.one_field_problem(puts, control) is None
    fade = _file(CONTROL)
    fade["entry"]["direction"] = "inverse"
    assert od_arms.one_field_problem(fade, control) is None
    both = copy.deepcopy(fade)
    both["instrument"]["side"] = "put"
    assert "2 fields" in od_arms.one_field_problem(both, control)


def test_a_key_missing_from_the_arm_was_not_a_difference():
    arm, control = _file(ARM), _file(CONTROL)
    del arm["risk"]["cooloff_minutes"]
    assert "risk.cooloff_minutes" in od_arms.field_differences(arm, control)


def test_a_registered_file_was_called_a_two_field_arm_for_its_freeze():
    """A registered file carries a ``frozen_config`` the seed does not. Read as it is, the fade arm differs from the control in
    two fields; the freeze is the freeze check's business, so ``strip_freeze`` takes it out first."""
    fade = _file(OTHER)
    fade["frozen_config"] = {"schema": 1, "values": {}, "declared": {}}
    control = _file(CONTROL)
    assert od_arms.field_differences(fade, control) == ["entry.direction", "frozen_config"]
    assert od_arms.field_differences(od_arms.strip_freeze(fade), control) == ["entry.direction"]
    assert "frozen_config" in fade, "the strip made a copy"


# ================================================================ the pairs and the control
def test_the_paired_reader_compared_an_arm_with_the_wrong_control(tmp_path):
    """The control is ``opening_drive@base``: a decoy control of another strategy, an older version of the control and the
    arm's rows in another tier must not move the difference."""
    rows = []
    for i in range(3):
        rows += [row(ARM, i, 30.0), row(CONTROL, i, 10.0, version=2),
                 row(CONTROL, i, 999.0, version=1),                                  # an OLDER version of the control
                 row("long_term@base", i, -500.0),                                    # another strategy
                 row(ARM, i, 77.0, tier="cboe_delayed"), row(CONTROL, i, 1.0, tier="cboe_delayed", version=2)]
    expected = {**TEST_EXPECTED, CONTROL: od_arms.Expected(2, HASH, "0" * 64)}
    got = read(build(tmp_path, rows), expected=expected)
    result = got[0]
    assert result.paired == 3 and result.looks == []
    assert result.pairs and sum(p.difference for p in result.pairs) / 3 == pytest.approx(20.0)
    assert result.arm_mean_net == pytest.approx(30.0) and result.control_mean_net == pytest.approx(10.0)
    assert result.other_tiers == ("cboe_delayed",), "another tier is named and left out, never blended"


def test_the_newest_version_of_the_arm_was_not_the_one_read(tmp_path):
    rows = [row(ARM, 0, 5.0, version=1), row(ARM, 0, 50.0, version=2), row(CONTROL, 0, 10.0)]
    expected = {**TEST_EXPECTED, ARM: od_arms.Expected(2, HASH, "0" * 64)}
    got = read(build(tmp_path, rows), (ARM,), expected=expected)
    assert got[0].mean_difference == pytest.approx(40.0)


def test_a_no_lot_session_was_dropped_from_the_pair(tmp_path):
    """The arm may skip a day the control traded: a judged session with no lot and no carry is 0.00, a stored 0.0 or a NULL,
    and the pair stays (D = -control net)."""
    rows = [row(ARM, 0, None, lots=0, exposure=0), row(CONTROL, 0, 50.0),
            row(ARM, 1, 0.0, lots=0, exposure=0), row(CONTROL, 1, 30.0),
            row(ARM, 2, 10.0), row(CONTROL, 2, 10.0)]
    result = read(build(tmp_path, rows), (ARM,))[0]
    assert result.paired == 3 and result.unknown_net == 0
    assert result.mean_difference == pytest.approx((-50.0 - 30.0 + 0.0) / 3)
    assert result.arm_mean_net == pytest.approx(10.0 / 3)


def test_a_control_with_no_lot_was_dropped_from_the_pair(tmp_path):
    rows = [row(ARM, 0, 12.0), row(CONTROL, 0, None, lots=0, exposure=0)]
    result = read(build(tmp_path, rows), (ARM,))[0]
    assert result.paired == 1 and result.mean_difference == pytest.approx(12.0)


def test_a_degraded_session_was_paired(tmp_path):
    """Not judged for either rule: out for both. The arm judged and the control not: out. The control row missing: out."""
    rows = [row(ARM, 0, 10.0), row(CONTROL, 0, 5.0),
            row(ARM, 1, 10.0), row(CONTROL, 1, 5.0, judged=0),
            row(ARM, 2, 10.0, judged=0), row(CONTROL, 2, 5.0),
            row(ARM, 3, 10.0),
            row(ARM, 4, 10.0, judged=0), row(CONTROL, 4, 5.0, judged=0)]
    result = read(build(tmp_path, rows), (ARM,))[0]
    assert result.paired == 1 and result.not_paired == 4


def test_a_judged_session_with_an_unknown_net_was_counted_as_zero(tmp_path):
    """A lot (or a carry) and no stored net is unknown, not zero: the session is left out and counted."""
    rows = [row(ARM, 0, None, lots=2, exposure=1), row(CONTROL, 0, 5.0),
            row(ARM, 1, 4.0), row(CONTROL, 1, 1.0)]
    result = read(build(tmp_path, rows), (ARM,))[0]
    assert result.paired == 1 and result.unknown_net == 1
    assert result.mean_difference == pytest.approx(3.0)


def test_a_carry_with_no_lot_and_no_net_was_counted_as_zero(tmp_path):
    """The no-lot rule is "no lot AND nothing carried": a judged session with exposure (a carried P&L) and no lot and no stored
    net is unknown, not 0.00 (the note says so, and a reader that looked at the lots alone would count it as zero)."""
    rows = [row(ARM, 0, None, lots=0, exposure=1), row(CONTROL, 0, 5.0),
            row(ARM, 1, None, lots=0, exposure=0), row(CONTROL, 1, 2.0)]
    result = read(build(tmp_path, rows), (ARM,))[0]
    assert result.paired == 1 and result.unknown_net == 1
    assert result.mean_difference == pytest.approx(-2.0)


# =================================================================== under 30 is insufficient
def test_a_pass_was_declared_below_30_sessions(tmp_path):
    rows, lots = winner(29)
    path = build(tmp_path, rows, lots)
    out = text(path)
    assert "29 paired judged session(s)" in out and "INSUFFICIENT (29 of 30" in out
    assert "PASS" not in out and "UNDECIDED" not in out and "STOPPED" not in out and "LOOK" not in out
    assert "bootstrap" not in out and "Holm-adjusted" not in out and "Pass rule" not in out
    assert "mean difference" not in out.lower() and "Mean net" not in out and "+$" not in out
    assert "no p, no test, no verdict word" in out
    result = read(build(tmp_path / "again", rows, lots))[0]
    assert result.looks == [] and result.label.startswith("INSUFFICIENT")


def test_the_second_arm_that_was_never_registered_was_dropped_from_the_family(tmp_path):
    """K is 2 whatever is in the database: with one arm registered, Holm still multiplies the best p by 2."""
    rows, lots = winner(40)
    result = read(build(tmp_path, rows, lots))[0]
    look = result.looks[0]
    assert look.p is not None
    assert look.holm_p == pytest.approx(min(1.0, 2 * look.p))
    one_arm = read(build(tmp_path / "b", rows, lots), (ARM,))[0].looks[0]
    assert one_arm.holm_p == pytest.approx(min(1.0, od_arms.FAMILY_K * one_arm.p)), \
        "an arm read alone is still judged as one of the family"
    unregistered = read(build(tmp_path / "c", rows, lots))[1]
    assert unregistered.registered is False and "not registered" in unregistered.label


# =================================================================== the five parts of the pass rule
def _full(**over) -> od_arms.LookResult:
    base = dict(look=30, paired=30, arm_lots=45, arm_mean_net=5.0, mean_difference=4.0, without_best=3.0,
                mean_paired_s=1.0, mean_paired_r=1.0, holm_p=0.01)
    base.update(over)
    return od_arms.LookResult(**base)


def test_the_pass_rule_was_met_with_a_part_missing():
    assert all(od_arms._pass_tests(_full()).values())
    broken = {
        "at least 30 paired sessions and 30 closed lots": dict(arm_lots=29),
        "Holm-adjusted p at most 0.025 at this look": dict(holm_p=0.026),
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


def test_the_holm_level_was_the_old_five_percent():
    """One look at 0.05 was the first design; two looks at 0.025 each are the pre-registered one."""
    assert od_arms.LOOK_ALPHA == 0.025
    assert od_arms._pass_tests(_full(holm_p=0.03))["Holm-adjusted p at most 0.025 at this look"] is False


def test_an_arm_that_lost_less_than_the_control_was_called_a_pass(tmp_path):
    """Beating the control while losing money is "not shown": the arm's own mean net must be above zero."""
    rows = []
    for i in range(35):
        rows += [row(ARM, i, -5.0 - i % 3, s=3.0, r=2.0), row(CONTROL, i, -30.0)]
    result = read(build(tmp_path, rows, [r for i in range(35) for r in lot(ARM, i, 1)]))[0]
    assert result.looks[0].mean_difference > 20 and result.looks[0].arm_mean_net < 0
    assert result.looks[0].tests["arm's own mean net above 0"] is False and not result.looks[0].passed
    assert not result.label.startswith(("LOOK 1: PASS", "PASS at"))


def test_one_session_carried_the_pass(tmp_path):
    """One big day makes the mean positive; without it the mean difference is not above zero."""
    rows = []
    for i in range(30):
        rows += [row(ARM, i, 100.0 if i == 7 else 0.5, s=1.0, r=1.0), row(CONTROL, i, 1.5)]
    result = read(build(tmp_path, rows, [r for i in range(30) for r in lot(ARM, i, 1)]))[0]
    look = result.looks[0]
    assert look.mean_difference > 0 and look.without_best < 0
    assert look.tests["mean difference above 0 without the best session"] is False and not look.passed
    assert not result.label.startswith(("LOOK 1: PASS", "PASS at"))


def test_the_random_arms_were_averaged_over_sessions_that_had_none(tmp_path):
    """``paired_s`` and ``paired_r`` are the means over the sessions where the loop paired a lot (``lots_paired`` above
    zero); a session with none is not a zero in the mean."""
    rows = []
    for i in range(30):
        rows += [row(ARM, i, 20.0 + i % 4, s=4.0 if i % 2 == 0 else None, r=2.0), row(CONTROL, i, 8.0)]
    look = read(build(tmp_path, rows))[0].looks[0]
    assert look.mean_paired_s == pytest.approx(4.0) and look.mean_paired_r == pytest.approx(2.0)


def test_a_session_with_no_paired_lot_made_the_random_arm_mean_zero(tmp_path):
    rows = []
    for i in range(30):
        rows += [row(ARM, i, 20.0 + i % 4), row(CONTROL, i, 8.0)]                     # no matched lots at all
    look = read(build(tmp_path, rows))[0].looks[0]
    assert look.mean_paired_s is None and look.mean_paired_r is None
    assert look.tests["vs arm S and vs arm R above 0"] is False, "unknown is not above zero"


# ========================================================================= the lots of the pass rule
def test_open_and_uncounted_lots_counted_toward_the_lot_floor(tmp_path):
    """Part 1 wants 30 CLOSED, COUNTED lots of the arm in the paired sessions. Lots still open, lots a degraded session does not
    count, lots of another tier, of another version and of an unpaired day are not."""
    rows, lots = winner(30, lots_each=1)
    lots += lot(ARM, 0, 5, status="open", start=10) + lot(ARM, 1, 5, counted=0, start=10)  # not closed, not counted
    lots += lot(ARM, 2, 4, tier="cboe_delayed")                                           # another tier
    lots += lot(ARM, 3, 6, version=0)                                                     # another version
    rows.append(row(ARM, 40, 5.0))
    lots += lot(ARM, 40, 9)                                                               # a day with no control row
    result = read(build(tmp_path, rows, lots))[0]
    assert result.looks[0].arm_lots == 30, "30 sessions of one closed, counted lot each"


def test_a_lot_table_that_cannot_be_read_counted_zero_lots(tmp_path):
    rows, _lots = winner(30)
    path = build(tmp_path, rows)
    conn = sqlite3.connect(str(path))
    conn.execute("DROP TABLE lot")
    conn.commit()
    conn.close()
    look = read(path)[0].looks[0]
    assert look.arm_lots is None and look.tests["at least 30 paired sessions and 30 closed lots"] is False


# ===================================================================================== the kills
def test_a_rule_the_loop_retired_was_read_on(tmp_path):
    rows, lots = winner(12)
    stages = [{"rule_id": ARM, "version": 1, "stage": "RETIRED", "entered_at": "2026-12-20T22:00:00+00:00",
               "reason": "S5 futility"}]
    result = read(build(tmp_path, rows, lots, stages))[0]
    assert result.kill and result.kill.startswith("(b)") and "S5 futility" in result.kill
    assert result.label.startswith("INSUFFICIENT"), "under 30 sessions the label is still insufficient"
    assert "Kill rule: (b)" in text(build(tmp_path / "x", rows, lots, stages))


def test_an_inactive_arm_was_read_past_60_sessions():
    pairs = [od_arms.Pair(f"2026-12-{(i % 28) + 1:02d}", 1.0, 0.5, 0 if i else 1, None, None) for i in range(60)]
    assert od_arms._kill_look_two(pairs, passed_before=False).startswith("(d)")
    pairs_ok = [od_arms.Pair(f"d{i}", 1.0, 0.5, 1, None, None) for i in range(60)]
    assert od_arms._kill_look_two(pairs_ok, passed_before=False).startswith("(c)")
    assert od_arms._kill_look_two(pairs_ok, passed_before=True) is None


# ========================================================================= the seed and the stats
def test_the_seed_of_the_bootstrap_was_not_a_number_the_stats_accept():
    """The brief said "first 8 bytes"; ``stats.decision_p`` refuses 2**32 or more. Four bytes, as the loop's gates take."""
    seed = od_arms.seed_for(HASH, 30)
    assert 0 <= seed < 2 ** 32
    assert seed == int.from_bytes(hashlib.sha256(("od-arms-v1|" + HASH + "|30").encode()).digest()[:4], "big")
    assert od_arms.seed_for("cd" * 32, 30) != seed and od_arms.seed_for(HASH, 60) != seed
    rule_stats.decision_p([1.0, 2.0, 1.5, 3.0, 2.5], resamples=50, seed=seed)       # does not raise


def test_the_p_was_not_drawn_with_the_registered_hash(tmp_path):
    """R5 of the review: the bootstrap seed is the REGISTERED hash of the arm. A reader that seeded from anything else (the
    arm's id) gave another p with nothing to say so. Noisy data, two hashes: two p values, each equal to ``decision_p`` with
    that hash's own seed."""
    rows, lots = [], []
    for i in range(30):
        rows += [row(ARM, i, 2.0 + (7.0 if i % 3 == 0 else -4.0) + i % 5), row(CONTROL, i, 1.0)]
        lots += lot(ARM, i, 1)
    diffs = [r["net"] - 1.0 for r in rows if r["rule_id"] == ARM]
    seen = {}
    for hash_ in ("ab" * 32, "cd" * 32):
        rows_h = [{**r, "rule_hash": hash_} if r["rule_id"] == ARM else r for r in rows]
        expected = {**TEST_EXPECTED, ARM: od_arms.Expected(1, hash_, "0" * 64)}
        look = read(build(tmp_path / hash_[:2], rows_h, lots), (ARM,), expected=expected)[0].looks[0]
        want = rule_stats.decision_p(diffs, resamples=od_arms.RESAMPLES, seed=od_arms.seed_for(hash_, 30)).p
        assert look.p == pytest.approx(want), hash_
        seen[hash_] = look.p
    assert seen["ab" * 32] != seen["cd" * 32], "the two seeds drew the same p: the test cannot tell a seed from another"


def test_the_resamples_were_not_the_loops():
    assert od_arms.RESAMPLES == rule_stats.S6_RESAMPLES == 20_000
    assert od_arms.MIN_PAIRED_SESSIONS == 30 and od_arms.MIN_ARM_LOTS == 30
    assert od_arms.LOOK_SESSIONS == (30, 60) and od_arms.LOOK_ALPHA == 0.025
    assert od_arms.FAMILY_K == 2 == len(od_arms.ARM_IDS)
    assert od_arms.KILL_PAIRED_SESSIONS == 60 and od_arms.INACTIVE_LOTS == 15


def test_a_constant_series_raised_in_the_reader(tmp_path):
    rows = []
    for i in range(30):
        rows += [row(ARM, i, 10.0), row(CONTROL, i, 10.0)]                           # D is 0 every session
    result = read(build(tmp_path, rows))[0]
    look = result.looks[0]
    assert look.p is None and look.p_note and "constant" in look.p_note
    assert look.holm_p is None and not look.passed
    assert not result.label.startswith(("LOOK 1: PASS", "PASS at"))


# =================================================================================== writes nothing
def _snapshot(folder) -> dict[str, str]:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def test_the_arm_report_wrote_under_the_live_data_dir(tmp_path):
    """The script prints and writes nothing: the database and its folder are byte for byte the same afterwards, and a
    run with no database creates none."""
    rows, lots = winner(31)
    db = build(tmp_path, rows, lots)
    home = tmp_path / "home"
    home.mkdir()
    before = _snapshot(tmp_path)
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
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
    (home / ".trading-bot").mkdir()
    default = subprocess.run([sys.executable, "-I", str(script)], capture_output=True, text=True, env=env,
                             cwd=str(tmp_path), check=False, timeout=300)
    assert "no loop database" in default.stdout, "the default is <home>/.trading-bot, as rule_loop.py has it"
    assert _snapshot(tmp_path) == before and list((home / ".trading-bot").iterdir()) == []


def test_the_reader_opened_the_database_for_writing():
    text_ = (ROOT / "src" / "tbot" / "research" / "od_arms.py").read_text()
    assert "mode=ro" in text_ and "PRAGMA query_only=ON" in text_
    for source in (text_, (ROOT / "scripts" / "od_arms_report.py").read_text()):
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
    rows, lots = winner(3)
    db = build(tmp_path, rows, lots)
    seen: list[str] = []
    real = sqlite3.connect

    def spy(target, *args, **kwargs):
        seen.append(str(target))
        conn = real(target, *args, **kwargs)
        seen.append("uri" if kwargs.get("uri") else "plain")
        return conn

    monkeypatch.setattr(sqlite3, "connect", spy)
    od_arms.report_lines(db, expected=TEST_EXPECTED)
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


def test_a_database_of_another_schema_version_was_read(tmp_path):
    """``loop_db`` says a reader treats an other-version file as no data. Version 2 is not a table this reader knows."""
    rows, lots = winner(30)
    out = text(build(tmp_path, rows, lots, schema_version="2"))
    assert "schema version" in out and "'2'" in out and "no arm result" in out
    assert "PASS" not in out and "paired judged" not in out


def test_the_judging_tier_was_the_loops():
    assert JUDGING_TIER == "webull_chain"
