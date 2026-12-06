"""W3-REVIEW (21 Nov 2026): the `run the checks` command end to end, on a small real-schema ledger in a temporary folder.

It reads the ledger `mode=ro`, writes the data folder only (the day files and the change ledger), writes no setting, and judges a
day only when it is final. Named after the mistakes: a part day judged, a run in market hours, a ledger row written after the
change, a second run that duplicated a row, a setting written by the review.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET, session_for
from tbot.research import rule_review as rr
from tbot.shadow_learning.compute import macd_rsi as m
from tests.eod_review_fixture import add_prediction, add_rejection, fixture_log, make_ledger, seed

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "daily_rule_review.py"
DAY = dt.date(2026, 11, 20)                      # a Friday: the week section is written too
CLOCK = dt.datetime(2026, 11, 20, 17, 20, tzinfo=ET)
P = m.MacdRsiProfile(symbol="XYZ", rsi_low=30.0, rsi_high=70.0, rsi_exit=50.0, adx_flat=20.0, window_start_min=5.0,
                     window_end_min=385.0, take_profit_dollars=30.0, max_fires_per_day=15, min_dte=5)


def _script():
    spec = importlib.util.spec_from_file_location("daily_rule_review_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _at(hh, mm, ss=0, day=DAY):
    return dt.datetime.combine(day, dt.time(hh, mm, ss), tzinfo=ET)


def _book(data_dir: Path, *, last_minute: int = 389) -> None:
    folder = data_dir / "parquet" / "option_book" / f"date={DAY.isoformat()}"
    folder.mkdir(parents=True)
    open_at = session_for(DAY).open
    stamps = [(open_at + dt.timedelta(minutes=i, seconds=20)).astimezone(dt.UTC) for i in range(last_minute + 1)]
    table = pa.table({"snapshot_key": [f"k{i}" for i in range(len(stamps))],
                      "snapshot_ts": pa.array(stamps, pa.timestamp("us", tz="UTC"))})
    pq.write_table(table, folder / "part-webull_chain-0001.parquet")


def _macd_bar(conn, closes_at, reason, status="no-signal"):
    stamp = closes_at.astimezone(dt.UTC).isoformat()
    conn.execute("INSERT INTO macd_rsi_bar (day, bar_ts, closes_at, status, side, reason, outcome, recorded_at, updated_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (DAY.isoformat(), stamp, stamp, status, None, reason, "none", stamp, stamp))


def _fill(conn):
    near = m._why_not(m.BarReading(state="ok", why="", rsi=30.5, hist=-0.3, hist_prev=-0.4, hist_prev2=-0.5, adx=20.0), P)
    for i in range(6):
        _macd_bar(conn, _at(10, 5 * i + 5), near)
    for i in range(5):
        add_rejection(conn, at=_at(10, 10 + i), code="NO_CANDIDATE",
                      detail="opening drive +0.14% from the open: +0.14% is inside the +/-0.15% threshold")
    # the drive's what-if row: graded, refused by the confidence gate
    add_prediction(conn, at=_at(10, 30), signal="opening_drive_confidence_refused", refusing_rule="CONFIDENCE_BELOW_THRESHOLD",
                   risk_allowed=False, right="C", resolve=("LOSS", -20.0))


@pytest.fixture
def world(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    seed(make_ledger(data / "tbot.sqlite3"), _fill)
    _book(data)
    return data


def _tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _run(data: Path, *argv, now=CLOCK):
    script = _script()
    rc = script.main(["--data-dir", str(data), "--log", str(fixture_log(data.parent)), *argv], now=now)
    return script, rc


def test_the_run_wrote_the_row_before_the_change_and_no_setting(world, capsys):
    _, rc = _run(world)
    assert rc == 0, capsys.readouterr().out
    out = world / "rules-daily"
    assert (out / "2026-11-20.md").is_file() and (out / "2026-11-20.json").is_file()
    rows = door.read_ledger(world).rows
    steps = [r for r in rows if r.kind == "setting"]
    assert [(r.strategy, r.key, r.old, r.state) for r in steps] == [("macd_rsi", "macd_rsi_rsi_low", 30.0, "proposed")]
    assert steps[0].new == 30.7 and steps[0].intent == "looser"
    assert {r.kind for r in rows} == {"setting", "retro"} and len([r for r in rows if r.kind == "retro"]) == len(rr.SEED_CHANGES)
    assert not (world / "config_cache.json").exists(), "the review writes no setting and no cache"
    day = json.loads((out / "2026-11-20.json").read_text())
    assert day["final"] is True
    by = {s["strategy"]: s for s in day["strategies"]}
    assert by["opening_drive"]["practice_today"] == "what-if"
    assert by["opening_drive"]["decision"]["kind"] == "no_step" and "keep" in by["opening_drive"]["decision"]["reason"]
    assert by["macd_rsi"]["decision"]["kind"] == "step" and by["macd_rsi"]["change_id"] == steps[0].change_id
    text = (out / "2026-11-20.md").read_text()
    assert "## 6. The week" in text and "Not claimed" in text and steps[0].change_id in text
    assert "no dial" in text or "No lever" in text


def test_a_second_run_duplicated_a_ledger_row(world):
    _run(world)
    first = door.ledger_path(world).read_text()
    _run(world)
    again = door.ledger_path(world).read_text()
    assert again == first, "a second run of the same day wrote nothing new"


def test_a_part_day_was_judged(tmp_path, capsys):
    data = tmp_path / "data"
    data.mkdir()
    seed(make_ledger(data / "tbot.sqlite3"), _fill)
    _book(data, last_minute=300)                                           # the feed stopped at 14:30
    before = _tree(data)
    _, rc = _run(data)
    out = capsys.readouterr().out
    assert rc == 4 and "day not final" in out and "last 5 minutes" in out
    assert not door.ledger_path(data).exists(), "no ledger row for a part day"
    assert not (data / "rules-daily" / "2026-11-20.md").exists()
    marker = data / "rules-daily" / "not_final-2026-11-20.json"
    assert json.loads(marker.read_text())["reasons"]
    after = _tree(data)
    assert {k for k in after if k not in before} == {"rules-daily/not_final-2026-11-20.json"}
    assert all(after[k] == before[k] for k in before), "nothing that was there changed"


def test_the_marked_day_was_not_finished_by_the_next_run(tmp_path):
    """The next run finishes a marked day first (no startup job exists to retry it)."""
    data = tmp_path / "data"
    data.mkdir()
    seed(make_ledger(data / "tbot.sqlite3"), _fill)
    _book(data, last_minute=300)
    _run(data)                                                              # not final: marker written
    morning = dt.datetime(2026, 11, 23, 6, 30, tzinfo=ET)
    _, rc = _run(data, "--date", "2026-11-20", now=morning)
    assert rc == 0, "the next morning waiting will not write a snapshot never taken: judged, with the gap said"
    assert not (data / "rules-daily" / "not_final-2026-11-20.json").exists(), "the marker is removed once the day is judged"
    assert "gap at the close" in (data / "rules-daily" / "2026-11-20.md").read_text()


def test_the_run_ran_in_market_hours(world, capsys):
    before = _tree(world)
    _, rc = _run(world, now=_at(11, 0))
    assert rc == 3 and "REFUSED" in capsys.readouterr().out
    assert _tree(world) == before


def test_a_thirteen_hundred_close_was_refused_until_sixteen_hundred(tmp_path, capsys):
    """Fri 27 Nov 2026 closes at 13:00; the run at 13:45 is allowed (13:45 from the calendar, never a typed 16:05)."""
    script = _script()
    early = dt.date(2026, 11, 27)
    data = tmp_path / "data"
    data.mkdir()
    make_ledger(data / "tbot.sqlite3")
    rc = script.main(["--data-dir", str(data), "--log", str(fixture_log(tmp_path)), "--date", early.isoformat()],
                     now=dt.datetime.combine(early, dt.time(13, 45), tzinfo=ET))
    assert rc != 3, capsys.readouterr().out                                 # not refused: it ran and found the day not final (no book)


def test_no_propose_wrote_a_row_or_an_event(world):
    _, rc = _run(world, "--no-propose")
    assert rc == 0
    assert not door.ledger_path(world).exists()
    assert (world / "rules-daily" / "2026-11-20.md").is_file()


def test_the_export_copied_the_files_and_the_ledger(world, tmp_path):
    repo_docs = tmp_path / "docs-rules-daily"
    _, rc = _run(world, "--export-to", str(repo_docs))
    assert rc == 0
    assert (repo_docs / "2026-11-20.md").is_file() and (repo_docs / "ledger.jsonl").is_file()
    assert (repo_docs / "ledger.jsonl").read_text() == door.ledger_path(world).read_text()
    assert not list(repo_docs.glob("not_final-*"))


def test_a_script_test_read_the_machines_real_log(world):
    """The default log is the repo's real one (238 MB); every run here passes a fixture log."""
    text = SCRIPT.read_text()
    assert '"--log"' in text and "tbot.err.log" in text
