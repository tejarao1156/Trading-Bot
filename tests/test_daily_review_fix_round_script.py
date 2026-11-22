"""W3-REVIEW fix round (22 Nov 2026): the real `daily_rule_review.py` over several sessions.

`REVIEW.md` finding B1: the unit tests built the `live` event by hand at 06:01 (the boot), while the script stamped it at the run's
clock. So a step applied on Friday and run by the bot on Monday was `live` from Monday 17:20, not judged on Monday, and the review
proposed the SAME key again. His 19:40:04 rule: "still no trade the next day -> that change is marked did not work, kept, and a
DIFFERENT rule is loosened". Each test here drives the SCRIPT, not a hand-built ledger.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET, session_for
from tbot.ops import change_ledger as ledger
from tbot.research import rule_review as rr
from tests.eod_review_fixture import add_rejection, fixture_log, make_ledger, seed

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "daily_rule_review.py"
FRI, MON, TUE = dt.date(2026, 11, 20), dt.date(2026, 11, 23), dt.date(2026, 11, 24)
KEY = "opening_drive_move_threshold"


def _script():
    spec = importlib.util.spec_from_file_location("daily_rule_review_fix_round", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _at(day, hh, mm, ss=0):
    return dt.datetime.combine(day, dt.time(hh, mm, ss), tzinfo=ET)


def _book(data_dir: Path, day: dt.date) -> None:
    folder = data_dir / "parquet" / "option_book" / f"date={day.isoformat()}"
    folder.mkdir(parents=True)
    open_at = session_for(day).open
    stamps = [(open_at + dt.timedelta(minutes=i, seconds=20)).astimezone(dt.UTC) for i in range(390)]
    table = pa.table({"snapshot_key": [f"k{day}-{i}" for i in range(len(stamps))],
                      "snapshot_ts": pa.array(stamps, pa.timestamp("us", tz="UTC"))})
    pq.write_table(table, folder / "part-webull_chain-0001.parquet")


def _fill(conn):
    for day in (FRI, MON, TUE):
        for i in range(5):                                      # the drive's move stayed inside its trigger, every day
            add_rejection(conn, at=_at(day, 10, 10 + i), code="NO_CANDIDATE",
                          detail="opening drive +0.14% from the open: +0.14% is inside the +/-0.15% threshold")


@pytest.fixture
def data(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    seed(make_ledger(root / "tbot.sqlite3"), _fill)
    for day in (FRI, MON, TUE):
        _book(root, day)
    return root


def _run(root: Path, day: dt.date):
    script = _script()
    return script.main(["--data-dir", str(root), "--log", str(fixture_log(root.parent)), "--date", day.isoformat()],
                       now=_at(day, 17, 20))


def _rows(root: Path) -> dict[str, door.LedgerRow]:
    return {r.change_id: r for r in door.read_ledger(root).rows}


def _apply_by_hand_on_friday(root: Path):
    """What `apply_shadow_step.py` does (its own tests cover it): `planned` and `written` on Friday 18:00 and the settings cache; then
    the bot restarts on Monday at 06:00 (the lock file's time, which the review reads as the boot)."""
    step = next(r for r in _rows(root).values() if r.kind == "setting" and r.day == FRI.isoformat())
    ledger.append_event(root, step.change_id, "planned", _at(FRI, 18, 0))
    ledger.append_event(root, step.change_id, "written", _at(FRI, 18, 1))
    (root / "config_cache.json").write_text(json.dumps({step.key: step.new}))
    lock = root / "tbot.lock"
    lock.write_text("1")
    boot = _at(MON, 6, 0).timestamp()
    os.utime(lock, (boot, boot))
    return step


def test_the_live_stamp_was_the_review_clock_not_the_boot(data, capsys):
    assert _run(data, FRI) == 0, capsys.readouterr().out
    step = _apply_by_hand_on_friday(data)
    assert step.key == KEY and step.intent == "looser" and step.new < step.old
    assert _run(data, MON) == 0, capsys.readouterr().out
    rows = _rows(data)
    mine = rows[step.change_id]
    assert mine.state == "live"
    assert mine.live_at == _at(MON, 6, 0).astimezone(dt.UTC), "`live` is stamped at the boot the bot ran Monday on, not at 17:20"
    verdicts = [e for e in mine.events if e.event == "verdict"]
    assert [e.detail["verdict"] for e in verdicts] == ["no_effect"], "Monday had no trade: his rule marks it did not work, once"
    assert verdicts[0].detail["session"] == MON.isoformat()
    monday_steps = [r for r in rows.values() if r.kind == "setting" and r.day == MON.isoformat()]
    assert monday_steps == [], "the same key was stepped again (the drive has no other lever: no step, with the reason)"
    day = json.loads((data / "rules-daily" / "2026-11-23.json").read_text())
    drive = next(s for s in day["strategies"] if s["strategy"] == "opening_drive")
    assert drive["decision"]["kind"] == "no_step"


def test_a_later_run_wrote_a_second_verdict(data, capsys):
    """B3 through the script: a verdict is written once. A run on a later day appends no second terminal verdict."""
    _run(data, FRI)
    step = _apply_by_hand_on_friday(data)
    _run(data, MON)
    _run(data, TUE)
    mine = _rows(data)[step.change_id]
    terminal = [e.detail["verdict"] for e in mine.events if e.event == "verdict" and e.detail["verdict"] in rr.TERMINAL]
    assert terminal == ["no_effect"], terminal


def test_a_rollback_by_hand_left_the_stepped_change_live(data, capsys):
    """S3 (b) through the script: he runs the step's own rollback line by hand (back to the old value). The settings record shows it:
    the review writes a `hand` row (so the looser direction is blocked for ever) and marks the stepped change `reversed`."""
    _run(data, FRI)
    step = _apply_by_hand_on_friday(data)
    _run(data, MON)
    (data / "config_cache.json").write_text(json.dumps({step.key: step.old}))               # his rollback, run by hand
    assert _run(data, TUE) == 0, capsys.readouterr().out
    rows = _rows(data)
    assert rows[step.change_id].state == "reversed"
    hand = rows[f"hand-{TUE.isoformat()}-{step.key}"]
    assert hand.kind == "hand" and hand.intent == "tighter" and hand.old == step.new and hand.new == step.old
    assert rr.protected_by_hand(step.key, list(rows.values()), {step.key: step.old}, now_day=TUE,
                                window=rr.sessions_back(TUE)) == {"looser"}
    tuesday_steps = [r for r in rows.values() if r.kind == "setting" and r.day == TUE.isoformat()]
    assert tuesday_steps == [], "the review does not loosen what he just rolled back"


def test_the_seed_text_changed_and_the_review_stopped(data, monkeypatch, capsys):
    """N4: the seed ids are fixed and `append_change` refuses other content, so a later wording fix raised on every run (exit 1,
    not a documented code). The ledger's row stands, the run says so and goes on."""
    _run(data, FRI)
    before = door.ledger_path(data).read_text()
    capsys.readouterr()
    changed = tuple({**s, "reason": s["reason"] + " (reworded)"} if i == 0 else s for i, s in enumerate(rr.SEED_CHANGES))
    monkeypatch.setattr(rr, "SEED_CHANGES", changed)
    assert _run(data, MON) == 0
    assert "differs from the row the ledger already holds" in capsys.readouterr().out
    assert "(reworded)" not in door.ledger_path(data).read_text(), "ids are never reused: the ledger's own row is kept"
    assert door.ledger_path(data).read_text().startswith(before.splitlines()[0])
