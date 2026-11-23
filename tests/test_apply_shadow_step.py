"""W3-REVIEW R3-4 (21 Nov 2026): the one applier, named after the mistakes it must not make.

The operator, about 19:35 ET on 21 Nov 2026, line 7: "line 7: a": one writer: the daily review proposes and writes the change
row first; one separate applier applies it, shadow settings only. CLAUDE.md section 3: no number a model emits is ever a value.
The session that runs `scripts/apply_shadow_step.py` is a model: the command takes a change ID and nothing else, and the value is
recomputed by code from the value the settings table holds NOW.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path

import pytest

from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET
from tbot.ops import change_ledger as ledger

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "apply_shadow_step.py"
AFTER_CLOSE = dt.datetime(2026, 11, 23, 17, 20, tzinfo=ET)
CID = "2026-11-23-signal_desk-signal_desk_macd_cross_floor-1"
ROWS = {"signal_desk_mode": "shadow", "macd_rsi_mode": "shadow", "opening_drive_mode": "shadow"}


def _script():
    spec = importlib.util.spec_from_file_location("apply_shadow_step_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _change(tmp_path, *, key="signal_desk_macd_cross_floor", strategy="signal_desk", old=0.2, new=0.214, intent="looser",
            cid=CID, kind="setting", raw=False, approved=True):
    """``raw=True`` writes the line into the file as a person who edits it by hand would: the writer refuses a key off the allow-list
    (fix round, S2), and the applier must refuse it too. ``approved`` (DR-LEARN fix round 1): a `proposed` setting row carries his approval
    of the day's list, as `scripts/approve_shadow_steps.py` writes it; ``approved=False`` leaves it unapproved (the applier refuses it)."""
    change = {
        "change_id": cid, "kind": kind, "strategy": strategy, "key": key, "old": old, "new": new, "intent": intent,
        "looser_sign": 1, "reason": "test", "expected_effect": "test", "rollback": "test", "condition": "test",
        "evidence": {}, "proposed_at": AFTER_CLOSE, "by": "daily_rule_review", "day": "2026-11-23"}
    if not raw:
        ledger.append_change(tmp_path, change)
        if approved and kind == "setting":
            ledger.append_approval(tmp_path, cid, AFTER_CLOSE, words="go ahead", list_day="2026-11-23")
        return
    import json

    line = {**change, "type": "change", "schema": 1, "proposed_at": AFTER_CLOSE.astimezone(dt.UTC).isoformat()}
    with (tmp_path / door.LEDGER_NAME).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, sort_keys=True) + "\n")


class Runner:
    """Stands in for the subprocess that runs `python -m tbot.storage.config_sync --set ...`."""

    def __init__(self, dry="dry run: nothing was written.", real="wrote 1 settings row(s) in one transaction and read them back.",
                 dry_rc=0, real_rc=0):
        self.calls: list[list[str]] = []
        self.dry, self.real, self.dry_rc, self.real_rc = dry, real, dry_rc, real_rc

    def __call__(self, args):
        self.calls.append(list(args))
        if "--dry-run" in args:
            return self.dry_rc, self.dry
        return self.real_rc, self.real


def _run(tmp_path, *argv, runner=None, rows=None, env=None, now=AFTER_CLOSE, capsys=None):
    script = _script()
    runner = runner or Runner()
    table = {**ROWS, **(rows or {})}
    code = script.main([*argv, "--data-dir", str(tmp_path)], now=now, env=env if env is not None else {},
                       rows_reader=lambda: (table, None), runner=runner)
    out = capsys.readouterr().out if capsys else ""
    return code, runner, out


def test_the_applier_took_a_value_from_the_command_line(tmp_path, capsys):
    """The command has no value argument at all: a model cannot type one."""
    _change(tmp_path)
    script = _script()
    with pytest.raises(SystemExit):
        script.main([CID, "signal_desk_macd_cross_floor=0.9", "--data-dir", str(tmp_path)], now=AFTER_CLOSE, env={},
                    rows_reader=lambda: (dict(ROWS), None), runner=Runner())
    with pytest.raises(SystemExit):
        script.main([CID, "--value", "0.9", "--data-dir", str(tmp_path)], now=AFTER_CLOSE, env={},
                    rows_reader=lambda: (dict(ROWS), None), runner=Runner())
    assert "--value" not in SCRIPT.read_text().replace("`--value`", "")


def test_the_applier_wrote_without_a_ledger_row(tmp_path, capsys):
    code, runner, out = _run(tmp_path, "no-such-change", capsys=capsys)
    assert code == 2 and "no change" in out and runner.calls == []


def test_the_applier_wrote_a_value_the_review_did_not_compute(tmp_path, capsys):
    """A hand-edited ledger value is refused: the value is recomputed from the row's old value by `next_value`."""
    _change(tmp_path, new=0.9)
    code, runner, out = _run(tmp_path, CID, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})
    assert code == 3 and "does not match" in out and runner.calls == []
    assert door.read_ledger(tmp_path).rows[0].state == "proposed", "nothing was planned"


def test_the_applier_wrote_over_a_value_that_changed_after_the_proposal(tmp_path, capsys):
    _change(tmp_path)
    code, runner, out = _run(tmp_path, CID, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.3})
    assert code == 3 and "changed since" in out and runner.calls == []


@pytest.mark.parametrize("key,strategy,old,new", [
    ("long_term_stop_fraction", "long_term", 0.2, 0.25),
    ("signal_desk_mode", "signal_desk", "shadow", "act"),
    ("signal_desk_enabled", "signal_desk", True, False),
    ("learning_act_threshold", "signal_desk", 0.33, 0.3),
    ("max_trades_per_day", "signal_desk", 15, 14),
    ("target_friction_multiple", "macd_rsi", 4.0, 5.0),
])
def test_the_applier_wrote_a_paper_denied_mode_or_enabled_key(tmp_path, capsys, key, strategy, old, new):
    _change(tmp_path, key=key, strategy=strategy, old=old, new=new, raw=True)
    code, runner, out = _run(tmp_path, CID, capsys=capsys, rows={key: old})
    assert code == 3 and runner.calls == [] and "may not move" in out
    assert door.read_ledger(tmp_path).rows[0].state == "proposed"


def test_the_applier_ran_on_a_prod_profile_or_with_real_money_credentials(tmp_path, capsys):
    _change(tmp_path)
    code, runner, out = _run(tmp_path, CID, capsys=capsys, env={"TBOT_PROFILE": "prod"})
    assert code == 3 and "prod profile" in out and runner.calls == []
    code, runner, out = _run(tmp_path, CID, capsys=capsys, env={"HOOD_API_KEY": "x", "HOOD_PASSWORD": "y"})
    assert code == 3 and runner.calls == [] and ("credentials" in out or "prod" in out)


def test_the_applier_changed_a_strategy_that_had_been_promoted_to_act(tmp_path, capsys):
    _change(tmp_path)
    code, runner, out = _run(tmp_path, CID, capsys=capsys, rows={"signal_desk_mode": "act"})
    assert code == 3 and "not shadow" in out and runner.calls == []
    code, runner, out = _run(tmp_path, CID, capsys=capsys, env={"TBOT_SIGNAL_DESK_MODE": "act"})
    assert code == 3 and "not shadow" in out and runner.calls == []
    unreadable = _script().main([CID, "--data-dir", str(tmp_path)], now=AFTER_CLOSE, env={},
                                rows_reader=lambda: (None, "Postgres did not answer"), runner=Runner())
    assert unreadable == 3, "an unreadable settings table is a refusal, never a guess"


def test_the_applier_ran_in_market_hours(tmp_path, capsys):
    _change(tmp_path)
    code, runner, out = _run(tmp_path, CID, capsys=capsys, now=dt.datetime(2026, 11, 23, 11, 0, tzinfo=ET))
    assert code == 3 and "REFUSED" in out and runner.calls == []


def test_a_lenient_row_moved_the_strict_way(tmp_path, capsys):
    """18 Nov 14:19 ET: a floor of 0.0 was set as "lenient". A row whose move opposes its stated intent is refused."""
    _change(tmp_path, old=0.2, new=0.186, intent="looser")        # 0.186 is the TIGHTER step of a floor (+1 loosens)
    code, runner, out = _run(tmp_path, CID, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})
    assert code == 3 and runner.calls == [] and ("opposes" in out or "does not match" in out)


def test_a_change_was_written_before_its_ledger_row(tmp_path, capsys):
    """`planned` is appended BEFORE the settings write, and `written` only after it succeeded."""
    _change(tmp_path)
    events_seen: list[list[str]] = []

    class Spy(Runner):
        def __call__(self, args):
            events_seen.append([e.event for e in door.read_ledger(tmp_path).rows[0].events if e.event != "note"])   # his approval is a note
            return super().__call__(args)

    code, runner, out = _run(tmp_path, CID, runner=Spy(), capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})
    assert code == 0, out
    assert events_seen == [["planned"], ["planned"]], "both the dry run and the write ran after `planned`"
    (row,) = door.read_ledger(tmp_path).rows
    assert row.state == "written" and [e.event for e in row.events if e.event != "note"] == ["planned", "written"]
    assert runner.calls[0][:3] == ["--set", "signal_desk_macd_cross_floor=0.214", "--note"] or "--set" in runner.calls[0]
    assert "--dry-run" in runner.calls[0] and "--dry-run" not in runner.calls[1]
    assert any(CID in part for part in runner.calls[1]), "the change id travels in the note"


def test_a_refused_dry_run_left_a_planned_row_stuck(tmp_path, capsys):
    _change(tmp_path)
    runner = Runner(dry="  ! signal_desk_macd_cross_floor: refused\nnothing was written: 1 refusal(s) in 1 pair(s).", dry_rc=1)
    code, runner, _out = _run(tmp_path, CID, runner=runner, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})
    assert code == 1 and len(runner.calls) == 1
    assert door.read_ledger(tmp_path).rows[0].state == "abandoned"


def test_the_applier_wrote_a_row_the_environment_overrules(tmp_path, capsys):
    """`config_sync` notes that a variable of this environment overrules the row: the row would change nothing."""
    _change(tmp_path)
    runner = Runner(dry="note: signal_desk_macd_cross_floor: this environment sets TBOT_SIGNAL_DESK_MACD_CROSS_FLOOR. A host that "
                        "sets it uses the variable and ignores this row.\ndry run: nothing was written.")
    code, runner, out = _run(tmp_path, CID, runner=runner, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})
    assert code == 1 and len(runner.calls) == 1 and "environment sets" in out
    assert door.read_ledger(tmp_path).rows[0].state == "abandoned"


def test_a_write_that_was_not_read_back_was_recorded_as_written(tmp_path, capsys):
    _change(tmp_path)
    runner = Runner(real="the write did not complete (OperationalError).", real_rc=1)
    code, runner, _out = _run(tmp_path, CID, runner=runner, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})
    assert code == 1
    assert door.read_ledger(tmp_path).rows[0].state == "planned", "no `written` without the read-back line: the next run reconciles"


def test_a_row_written_but_its_version_bump_failed_was_called_not_written(tmp_path, capsys):
    """config_sync exits 1 AFTER the row is written when the parameter-version bump fails: the row IS written."""
    _change(tmp_path)
    runner = Runner(real="wrote 1 settings row(s) in one transaction and read them back.\n  ! the settings row(s) above ARE written, "
                         "but the parameter version for signal_desk could NOT be bumped", real_rc=1)
    code, runner, _out = _run(tmp_path, CID, runner=runner, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})
    assert code == 1
    row = door.read_ledger(tmp_path).rows[0]
    assert row.state == "written" and any("bump" in str(e.detail) for e in row.events)


def test_the_dry_run_flag_planned_a_change(tmp_path, capsys):
    _change(tmp_path)
    code, runner, _out = _run(tmp_path, CID, "--dry-run", capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})
    assert code == 0 and len(runner.calls) == 1 and "--dry-run" in runner.calls[0]
    assert door.read_ledger(tmp_path).rows[0].state == "proposed", "a dry run records nothing"


def test_a_change_was_applied_twice(tmp_path, capsys):
    _change(tmp_path)
    assert _run(tmp_path, CID, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})[0] == 0
    code, runner, out = _run(tmp_path, CID, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.214})
    assert code == 3 and "already" in out and runner.calls == []


def test_the_applier_applied_a_seed_or_a_hand_row(tmp_path, capsys):
    _change(tmp_path, kind="retro")
    code, runner, out = _run(tmp_path, CID, capsys=capsys, rows={"signal_desk_macd_cross_floor": 0.2})
    assert code == 3 and "only a `setting` row" in out and runner.calls == []


def test_the_applier_runs_config_sync_by_module_in_a_child_and_imports_nothing_of_it():
    """It reaches the settings writer through a subprocess only (the review module may not import it, and the applier follows)."""
    import ast

    tree = ast.parse(SCRIPT.read_text())
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    assert not [n for n in imported if n.startswith(("tbot.storage.config_sync", "tbot.capital", "tbot.engine", "tbot.broker"))]
    assert "tbot.storage.config_sync" in SCRIPT.read_text(), "the child's module name is the one thing it spells"
