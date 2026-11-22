"""DR-LEARN Phase 1 (22 Nov 2026): "frozen for promotion", one mistake at a time.

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:13:07 "1. we asked to ignore 5 min check right we went on with 7
to 8 per min. and yes" (the yes: while daily tuning runs, a shadow strategy cannot be promoted, so its rules are frozen first, then it is
promoted); 14:27:47 "advice on all" (the sixth question: a freeze only by the operator command with his words; the seventh:
`shadow_auto_promotion_enabled` false is LISTED for his one-row yes while any strategy is frozen and never written by the review).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from tbot.learning import change_ledger_door as door
from tbot.research import promotion_freeze as pf
from tbot.research import rule_review_record as rec
from tests.eod_review_fixture import add_rejection, make_ledger, seed
from tests.test_apply_shadow_step import AFTER_CLOSE, CID, Runner, _change, _run
from tests.test_daily_review_fix_round_script import FRI, MON, TUE, _at, _book, _rows
from tests.test_daily_review_fix_round_script import _run as _run_review

NOTE = "opening drive +0.14% from the open: +0.14% is inside the +/-0.15% threshold"      # `DriveReading.describe()`'s own format

ROOT = Path(__file__).resolve().parents[1]
FREEZE_SCRIPT = ROOT / "scripts" / "review_freeze.py"
HIS_WORDS = "yes, freeze it, then promote it"


def _freeze_cli():
    spec = importlib.util.spec_from_file_location("review_freeze_under_test", FREEZE_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_freeze(root: Path, strategies=("opening_drive",), version=3):
    folder = root / "rules-daily"
    folder.mkdir(parents=True, exist_ok=True)
    frozen = {s: {"frozen_at": "2026-11-22T15:00:00-05:00", "version_at_freeze": version, "version_started_at": None,
                  "words": HIS_WORDS, "by": "operator"} for s in strategies}
    (folder / pf.FREEZE_NAME).write_text(json.dumps({"schema": 1, "frozen": frozen}), encoding="utf-8")


def _fill(conn):
    for day in (FRI, MON, TUE):
        for i in range(5):                          # the drive's move stayed just inside its trigger, every day: a reach of 5 a day
            add_rejection(conn, at=_at(day, 10, 10 + i), code="NO_CANDIDATE", detail=NOTE)


def _make_root(base: Path, name: str = "data") -> Path:
    root = base / name
    root.mkdir()
    seed(make_ledger(root / "tbot.sqlite3"), _fill)
    for day in (FRI, MON, TUE):
        _book(root, day)
    return root


@pytest.fixture
def data(tmp_path):
    return _make_root(tmp_path)


# ------------------------------------------------------------------------------------------------------ the review reads the file
def test_a_frozen_strategy_was_stepped_by_the_script(tmp_path, capsys):
    """Without the freeze the drive gets a step on Friday (five notes a day inside the trigger, each one looser step from firing). With the
    freeze it gets none, and the day file says why and still shows the evidence."""
    control = _make_root(tmp_path, "control")
    assert _run_review(control, FRI) == 0
    assert any(r.kind == "setting" and r.strategy == "opening_drive" for r in _rows(control).values()), "the control case stepped"
    frozen = _make_root(tmp_path, "frozen")
    _write_freeze(frozen)
    assert _run_review(frozen, FRI) == 0
    assert not [r for r in _rows(frozen).values() if r.kind == "setting" and r.strategy == "opening_drive"], "a frozen strategy was stepped"
    day = json.loads((frozen / "rules-daily" / f"{FRI}.json").read_text())
    drive = next(s for s in day["strategies"] if s["strategy"] == "opening_drive")
    assert drive["decision"]["kind"] == "no_step" and "frozen for promotion" in drive["decision"]["reason"]
    assert day["why_no_trade"]["opening_drive"]["refused_by"], "the evidence is still computed"
    assert day["promotion"]["opening_drive"] is None or day["promotion"]["opening_drive"]["frozen"] is True
    text = (frozen / "rules-daily" / f"{FRI}.md").read_text()
    assert "frozen for promotion" in text and "Why no trade" in text


def test_an_unreadable_freeze_file_read_as_not_frozen_by_the_script(data, capsys):
    folder = data / "rules-daily"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / pf.FREEZE_NAME).write_text("{ not json", encoding="utf-8")
    assert _run_review(data, FRI) == 0
    assert not [r for r in _rows(data).values() if r.kind == "setting"], "no shadow strategy was stepped"
    day = json.loads((folder / f"{FRI}.json").read_text())
    assert any("could not be read" in line for line in day["freeze"]), day["freeze"]
    assert all("could not be read" in s["decision"]["reason"] for s in day["strategies"]), [s["decision"] for s in day["strategies"]]


class _Snap:
    def __init__(self, version):
        self.parameter_version = version
        self.window_started_at = dt.datetime(2026, 11, 22, 18, 0, tzinfo=dt.UTC)
        self.trades, self.trading_days, self.win_rate, self.avg_pnl_dollars = 4, 2, 0.5, 1.0
        self.eligible, self.reasons = False, ()


def test_a_broken_freeze_was_not_said():
    snap = _Snap(5)
    entry = pf.FreezeEntry("macd_rsi", None, 3, None, HIS_WORDS, "operator")
    freeze = pf.Freeze({"macd_rsi": entry})
    lines = rec.freeze_lines(freeze, {"macd_rsi": snap}, {"shadow_auto_promotion_enabled": False})
    assert any("FREEZE BROKEN" in x and "version is 5" in x and "newer than 3" in x for x in lines), lines
    text = rec.progress_text("macd_rsi", snap, entry, freeze.reason_for("macd_rsi"))
    assert "FREEZE BROKEN" in text and "4 trades of 30" in text and "2 days of 5" in text and "never promotes" in text
    assert "FREEZE BROKEN" not in rec.progress_text("macd_rsi", _Snap(3), entry, freeze.reason_for("macd_rsi"))
    data = rec.progress_json(snap, entry, "reason")
    assert data["freeze_broken"] is True and data["bar"] == {"trades": 30, "days": 5, "win_rate": 0.8, "avg": 0.0}


def test_the_auto_promotion_row_was_written_or_not_listed_while_frozen():
    entry = pf.FreezeEntry("macd_rsi", None, 3, None, HIS_WORDS, "operator")
    lines = rec.freeze_lines(pf.Freeze({"macd_rsi": entry}), {}, {"shadow_auto_promotion_enabled": True})
    listed = [x for x in lines if "shadow_auto_promotion_enabled" in x]
    assert listed and "--set shadow_auto_promotion_enabled=false" in listed[0] and "never writes it" in listed[0]
    assert not rec.freeze_lines(pf.Freeze({"macd_rsi": entry}), {}, {"shadow_auto_promotion_enabled": False}) or all(
        "shadow_auto_promotion_enabled" not in x for x in rec.freeze_lines(pf.Freeze({"macd_rsi": entry}), {}, {"shadow_auto_promotion_enabled": False}))
    assert rec.freeze_lines(pf.Freeze(), {}, {"shadow_auto_promotion_enabled": True}) == [], "nothing frozen: nothing listed"


def test_the_review_wrote_the_freeze_file(data):
    """The review only reads the file: its own run, frozen or not, leaves the file's bytes as they were (or absent)."""
    assert not (data / "rules-daily" / pf.FREEZE_NAME).exists()
    assert _run_review(data, FRI) == 0
    assert not (data / "rules-daily" / pf.FREEZE_NAME).exists(), "the review created the freeze file"
    _write_freeze(data, ("macd_rsi",))
    before = hashlib.sha256((data / "rules-daily" / pf.FREEZE_NAME).read_bytes()).hexdigest()
    assert _run_review(data, MON) == 0
    assert hashlib.sha256((data / "rules-daily" / pf.FREEZE_NAME).read_bytes()).hexdigest() == before


def test_a_review_step_moved_a_registered_arm(data):
    """The nightly loop's registered rules hold their own frozen copy of the settings. The review writes only the day files and the change
    ledger: a `rules/` folder beside the ledger is not touched, whatever the review stepped."""
    rules = data / "rules" / "registered"
    rules.mkdir(parents=True)
    arm = rules / "opening_drive@base.v1.json"
    arm.write_text(json.dumps({"frozen_config": {"opening_drive_move_threshold": 0.0015}}), encoding="utf-8")
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in data.rglob("rules/**/*") if p.is_file()}
    assert _run_review(data, FRI) == 0
    after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in data.rglob("rules/**/*") if p.is_file()}
    assert after == before and arm in after


# ------------------------------------------------------------------------------------------------------ the applier
def test_the_applier_wrote_a_row_for_a_frozen_strategy(tmp_path, capsys):
    _change(tmp_path)
    _write_freeze(tmp_path, ("signal_desk",))
    ledger_before = (tmp_path / door.LEDGER_NAME).read_text()
    code, runner, out = _run(tmp_path, CID, capsys=capsys)
    assert code == 3 and "frozen for promotion" in out and "Nothing was written" in out, out
    assert runner.calls == [] and (tmp_path / door.LEDGER_NAME).read_text() == ledger_before, "the applier wrote for a frozen strategy"
    other = Runner()
    _write_freeze(tmp_path, ("macd_rsi",))                      # another strategy is frozen: this one is not
    code, other, out = _run(tmp_path, CID, runner=other, capsys=capsys)
    assert code == 0 and other.calls, out


def test_the_applier_read_an_unreadable_freeze_file_as_not_frozen(tmp_path, capsys):
    _change(tmp_path)
    folder = tmp_path / "rules-daily"
    folder.mkdir()
    (folder / pf.FREEZE_NAME).write_text("garbage", encoding="utf-8")
    code, runner, out = _run(tmp_path, CID, capsys=capsys)
    assert code == 3 and "could not be read" in out and runner.calls == [], out


# ------------------------------------------------------------------------------------------------------ the command
def test_the_freeze_command_froze_a_paper_strategy(tmp_path, capsys):
    cli = _freeze_cli()
    root = tmp_path / "data"
    root.mkdir()
    make_ledger(root / "tbot.sqlite3")
    now = AFTER_CLOSE
    for strategy in ("long_term", "strategy_space", "nonsense"):
        assert cli.main(["freeze", strategy, "--words", HIS_WORDS, "--apply", "--data-dir", str(root)], now=now, env={}) == 3
    out = capsys.readouterr().out
    assert out.count("is not a shadow strategy") == 3 and "Nothing was written" in out
    (root / "config_cache.json").write_text(json.dumps({"macd_rsi_mode": "act"}))
    assert cli.main(["freeze", "macd_rsi", "--words", HIS_WORDS, "--apply", "--data-dir", str(root)], now=now, env={}) == 3
    assert "not 'shadow'" in capsys.readouterr().out
    assert not (root / "rules-daily" / pf.FREEZE_NAME).exists()


def test_the_freeze_command_wrote_without_his_words_or_without_apply(tmp_path, capsys):
    cli = _freeze_cli()
    root = tmp_path / "data"
    root.mkdir()
    make_ledger(root / "tbot.sqlite3")
    path = root / "rules-daily" / pf.FREEZE_NAME
    assert cli.main(["freeze", "macd_rsi", "--apply", "--data-dir", str(root)], now=AFTER_CLOSE, env={}) == 2, "no words, no freeze"
    assert cli.main(["freeze", "macd_rsi", "--words", "  ", "--apply", "--data-dir", str(root)], now=AFTER_CLOSE, env={}) == 2
    assert cli.main(["freeze", "macd_rsi", "--words", HIS_WORDS, "--data-dir", str(root)], now=AFTER_CLOSE, env={}) == 0
    assert "dry run" in capsys.readouterr().out and not path.exists(), "a dry run wrote the file"
    assert cli.main(["freeze", "macd_rsi", "--words", HIS_WORDS, "--apply", "--data-dir", str(root)], now=AFTER_CLOSE, env={}) == 0
    data = json.loads(path.read_text())
    assert data["schema"] == 1 and data["frozen"]["macd_rsi"]["words"] == HIS_WORDS and data["frozen"]["macd_rsi"]["by"] == "operator"
    assert data["frozen"]["macd_rsi"]["version_at_freeze"] == 1, "the version found (a ledger with no bump reads 1)"
    assert pf.read_freeze(root).reason_for("macd_rsi") is not None
    assert cli.main(["freeze", "macd_rsi", "--words", HIS_WORDS, "--apply", "--data-dir", str(root)], now=AFTER_CLOSE, env={}) == 3
    assert cli.main(["unfreeze", "macd_rsi", "--words", HIS_WORDS, "--apply", "--data-dir", str(root)], now=AFTER_CLOSE, env={}) == 0
    assert pf.read_freeze(root).entries == {}
    assert [h["event"] for h in json.loads(path.read_text())["history"]] == ["freeze", "unfreeze"]


def test_the_freeze_command_overwrote_a_file_it_could_not_read(tmp_path, capsys):
    cli = _freeze_cli()
    root = tmp_path / "data"
    root.mkdir()
    make_ledger(root / "tbot.sqlite3")
    path = root / "rules-daily" / pf.FREEZE_NAME
    path.parent.mkdir()
    path.write_text("not json", encoding="utf-8")
    assert cli.main(["freeze", "macd_rsi", "--words", HIS_WORDS, "--apply", "--data-dir", str(root)], now=AFTER_CLOSE, env={}) == 3
    assert path.read_text() == "not json" and "cannot be read" in capsys.readouterr().out


def test_the_freeze_command_froze_a_strategy_with_a_step_not_live(tmp_path, capsys):
    cli = _freeze_cli()
    root = tmp_path / "data"
    root.mkdir()
    make_ledger(root / "tbot.sqlite3")
    _change(root)
    from tbot.ops import change_ledger as ledger

    ledger.append_event(root, CID, "planned", AFTER_CLOSE)
    ledger.append_event(root, CID, "written", AFTER_CLOSE)
    assert cli.main(["freeze", "signal_desk", "--words", HIS_WORDS, "--apply", "--data-dir", str(root)], now=AFTER_CLOSE, env={}) == 3
    assert "written but not live" in capsys.readouterr().out and not (root / "rules-daily" / pf.FREEZE_NAME).exists()


def test_the_freeze_command_ran_on_a_prod_host(tmp_path, capsys):
    cli = _freeze_cli()
    root = tmp_path / "data"
    root.mkdir()
    make_ledger(root / "tbot.sqlite3")
    assert cli.main(["freeze", "macd_rsi", "--words", HIS_WORDS, "--apply", "--data-dir", str(root)], now=AFTER_CLOSE,
                    env={"TBOT_PROFILE": "prod"}) == 3
    assert "prod" in capsys.readouterr().out and not (root / "rules-daily" / pf.FREEZE_NAME).exists()


def test_the_freeze_command_status_said_nothing_when_nothing_was_frozen(tmp_path, capsys):
    cli = _freeze_cli()
    root = tmp_path / "data"
    root.mkdir()
    make_ledger(root / "tbot.sqlite3")
    assert cli.main(["status", "--data-dir", str(root)], now=AFTER_CLOSE, env={}) == 0
    out = capsys.readouterr().out
    assert "Nothing is frozen" in out and "trades of 30" in out
    assert _at(MON, 1, 1).year == 2026


def test_the_freeze_file_was_left_behind_by_the_export(data, tmp_path):
    """`--export-to` copies the day files and the ledger into the repo's folder; the freeze file goes with them (a copy: the original stays)."""
    from tests.test_daily_review_fix_round_script import _script

    _write_freeze(data, ("macd_rsi",))
    dest = tmp_path / "docs-rules-daily"
    log = tmp_path / "fixture.err.log"
    log.write_text("2026-11-18 10:00:00 ET INFO    mirrored 4 local rows to Postgres\n", encoding="utf-8")
    code = _script().main(["--data-dir", str(data), "--log", str(log), "--date", FRI.isoformat(), "--export-to", str(dest)], now=_at(FRI, 17, 20))
    assert code == 0
    copied = dest / pf.FREEZE_NAME
    assert copied.is_file() and json.loads(copied.read_text())["frozen"].keys() == {"macd_rsi"}
    assert (data / "rules-daily" / pf.FREEZE_NAME).is_file(), "the original stays where the review reads it"
    assert (dest / f"{FRI}.md").is_file() and (dest / "ledger.jsonl").is_file()
