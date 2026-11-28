"""`scripts/what_if_regrade.py`: the after-close, offline re-grade. Read only on the ledger and the book.

It prints the report. It writes a SECOND grade to a side file only when asked (`--out FILE`, or `--apply` for
`<data dir>/what_if_grades.sqlite3`), never to the ledger, never in market hours, never into a file that is not a grade file.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.research import what_if_grade_store as store
from tbot.research import what_if_ladder as wl
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tests.test_what_if_ladder import OCC, T0, _write_book
from tests.test_what_if_ladder_fidelity import _lot

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "what_if_regrade.py"
AFTER_CLOSE = dt.datetime(2026, 11, 25, 2, 0, 0, tzinfo=ET)          # a Wednesday, 02:00 ET
IN_SESSION = dt.datetime(2026, 11, 25, 11, 0, 0, tzinfo=ET)
AFTER_FLOOR_BOOT = dt.datetime(2026, 11, 25, 20, 30, 0, tzinfo=ET)  # after the boot of 25 Nov 19:00:02 ET that loaded the floor level 0.05
OCC_REFUSED = "TSLA261218C00410000"
OCC_DRIVE = "TSLA261125C00395000"
UTC = dt.UTC


def _script():
    spec = importlib.util.spec_from_file_location("what_if_regrade_script_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): _digest(p) for p in sorted(root.rglob("*"))
            if p.is_file() and not p.name.endswith(("-shm", "-wal", "-journal"))}


def _prediction(conn, *, at, occ, signal, allowed, entry, exit_price, resolution="LOSS") -> None:
    assert shadow_db.record_resolved_shadow_prediction(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1, occ_symbol=occ, root="TSLA", right="C",
        strike=400.0, expiry=dt.date(2026, 12, 18), dte=28, entry_price=entry, bid=entry - 0.3, ask=entry, mid=entry - 0.15,
        delta=0.4, gamma=0.01, theta=-0.3, vega=0.3, iv=0.5, spot=400.0, spot_source="test", signal=signal,
        confidence=0.5, hold_hours=1.0, risk_allowed=allowed, refusing_rule=None if allowed else "R6", quantity=1,
        resolve_after=at + dt.timedelta(hours=1), exit_at=at + dt.timedelta(hours=1), exit_price=exit_price,
        exit_source="book", pnl_dollars=(exit_price - entry) * 100.0, pnl_pct=None, resolution=resolution)


@pytest.fixture()
def data_dir(tmp_path) -> Path:
    """A data folder: a ledger (two long_term rows, one a real lot stopped at minute 8; one drive what-if row) and a book."""
    root = tmp_path / "data"
    root.mkdir()
    conn = connect(root / "tbot.sqlite3")
    migrate(conn)
    _prediction(conn, at=T0, occ=OCC, signal="long_term", allowed=True, entry=10.00, exit_price=9.80)
    _prediction(conn, at=T0 + dt.timedelta(hours=2), occ=OCC_REFUSED, signal="long_term", allowed=False, entry=5.00,
                exit_price=5.10, resolution="WIN")
    _prediction(conn, at=T0 + dt.timedelta(minutes=5), occ=OCC_DRIVE, signal="opening_drive_confidence_refused",
                allowed=False, entry=1.00, exit_price=1.02, resolution="WIN")
    _lot(conn, occ=OCC, entered=T0.astimezone(UTC), entry_price=10.00, exited=(T0 + dt.timedelta(minutes=7)).astimezone(UTC),
         exit_price=7.90, reason="long_term_stop", key="a")
    conn.close()
    t = T0.astimezone(UTC)
    book = [(t + dt.timedelta(minutes=k), OCC, bid, bid + 0.30, 3.0)
            for k, bid in enumerate([9.9, 9.8, 9.6, 9.3, 9.0, 8.5, 7.95, 7.90, 8.6, 9.0], start=1)]
    book += [(t + dt.timedelta(hours=2, minutes=k), OCC_REFUSED, 5.0, 5.2, 3.0) for k in range(1, 4)]
    book += [(t + dt.timedelta(minutes=5 + k), OCC_DRIVE, bid, bid + 0.04, 3.0)
             for k, bid in enumerate([1.02, 1.05, 1.13, 1.10, 1.0], start=1)]
    _write_book(root / "parquet", book)
    return root


def _run(*args: str, now: dt.datetime = AFTER_CLOSE) -> int:
    return _script().main(list(args), now=now)


def test_the_regrade_wrote_under_the_real_data_folder(data_dir, capsys):
    """The default run prints and writes NOTHING: no store file, no byte of the folder moves (the suite's own guard fails any
    write under the real data folder; this pins that the script's default has none to make)."""
    before = _tree(data_dir)
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24") == 0
    out = capsys.readouterr().out
    assert _tree(data_dir) == before
    assert not list(data_dir.rglob(store.FILE_NAME))
    assert "dry run" in out and "nothing was written" in out
    assert wl.GRADER_VERSION in out and "wl0" in out and "Fidelity" in out and "long_term_prediction / long_term" in out


def test_the_regrade_wrote_into_the_ledger(data_dir, capsys):
    ledger = data_dir / "tbot.sqlite3"
    before = _digest(ledger)
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--out", str(ledger)) == 2
    assert "not a what-if grade file" in capsys.readouterr().out
    assert _digest(ledger) == before


def test_the_regrade_changed_the_ledger_it_read(data_dir, tmp_path):
    ledger = data_dir / "tbot.sqlite3"
    before = _digest(ledger)
    out = tmp_path / "scratch" / "g.sqlite3"
    out.parent.mkdir()
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--out", str(out)) == 0
    assert _digest(ledger) == before
    assert not (data_dir / store.FILE_NAME).exists(), "--out put the file somewhere else; the default place stays empty"
    rows = store.read_grades(out, grader_version=wl.GRADER_VERSION)
    by = {(r["source_table"], r["signal"]): r for r in rows}
    lt = by[("long_term_prediction", "long_term")]
    assert lt["exit_reason"] == "long_term_stop" and lt["net"] < -200.0 and lt["basis"] in ("measured", "modelled")
    drive = by[("shadow_prediction", "opening_drive_confidence_refused")]
    assert drive["exit_reason"] == "quick_profit" and drive["ladder"] == "shared" and drive["complete_ladder"] == 0
    assert len(rows) == 2, "the refused long_term row is not graded unless asked"


def test_a_refused_long_term_row_was_graded_without_being_asked(data_dir, tmp_path):
    out = tmp_path / "g.sqlite3"
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--out", str(out),
                "--include-refused-long-term") == 0
    rows = store.read_grades(out, grader_version=wl.GRADER_VERSION)
    assert len(rows) == 3
    assert sum(1 for r in rows if r["risk_allowed"] == 0 and r["source_table"] == "long_term_prediction") == 1


def test_apply_wrote_the_default_file_in_the_data_folder(data_dir):
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--apply") == 0
    assert (data_dir / store.FILE_NAME).is_file()
    assert len(store.read_grades(data_dir / store.FILE_NAME, grader_version=wl.GRADER_VERSION)) == 2


def test_a_second_run_wrote_two_sets_of_rows(data_dir, tmp_path):
    out = tmp_path / "g.sqlite3"
    args = ("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--out", str(out))
    assert _run(*args) == 0
    assert _run(*args) == 0
    assert len(store.read_grades(out, grader_version=wl.GRADER_VERSION)) == 2


def test_the_regrade_ran_in_market_hours(data_dir, tmp_path, capsys):
    out = tmp_path / "g.sqlite3"
    before = _tree(data_dir)
    assert _run("--data-dir", str(data_dir), "--out", str(out), now=IN_SESSION) == 3
    assert "REFUSED" in capsys.readouterr().out
    assert _tree(data_dir) == before and not out.exists()


def test_a_book_root_one_folder_too_deep_read_as_an_empty_book(data_dir, tmp_path, capsys):
    """A data folder whose `parquet` holds no `option_book`: the loader would hand back an empty frame without a word and
    every grade would read "no quote". The script says so and stops."""
    other = tmp_path / "other"
    other.mkdir()
    (other / "tbot.sqlite3").write_bytes((data_dir / "tbot.sqlite3").read_bytes())
    (other / "parquet").mkdir()
    assert _run("--data-dir", str(other), "--from", "2026-11-19", "--to", "2026-11-24") == 2
    assert "option_book" in capsys.readouterr().out


def test_a_data_folder_with_no_ledger_was_read_as_an_empty_one(tmp_path, capsys):
    assert _run("--data-dir", str(tmp_path)) == 2
    assert "no ledger" in capsys.readouterr().out


def test_the_data_folder_came_from_the_configuration(data_dir, monkeypatch, capsys):
    monkeypatch.setenv("TBOT_DATA_DIR", str(data_dir))
    assert _run("--from", "2026-11-19", "--to", "2026-11-24") == 0
    assert "long_term_prediction / long_term" in capsys.readouterr().out
    text = SCRIPT.read_text()
    assert "Path.home()" not in text and ".trading-bot" not in text, "a fallback to the home folder"


def test_the_report_named_the_real_lot_and_the_dials_in_force(data_dir, capsys):
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24") == 0
    out = capsys.readouterr().out
    assert f"lots with a {wl.GRADER_VERSION} grade: 1" in out, out
    assert "dials" in out.lower()


def test_the_dials_table_hid_a_drift_from_the_settings_cache_in_the_report(data_dir, capsys):
    """The data folder's settings cache laid over the defaults: a key the table pins differently is named in the report."""
    import json

    (data_dir / "config_cache.json").write_text(json.dumps({"long_term_stop_fraction": 0.25}))
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24") == 0
    out = capsys.readouterr().out
    assert "long_term_stop_fraction" in out and "STALE" in out


def test_the_regrade_printed_stale_for_the_floor_level_row_the_bot_runs(data_dir, capsys):
    """After tonight's boot (25 Nov 19:00:02 ET) the settings cache holds the operator's two rows, the 15% stop and the floor level
    0.05 (E2). The table had no row for the level: the command printed STALE for the `long_term` ladder and graded rows after the
    boot at level 0.0. With the dated row it says the table is in step."""
    import json

    # 27 Nov 2026 (the build of the two Monday rules, RL): DEFAULTS carry the two Monday rules ON, so a date before Monday is modelled by their
    # two rollback rows (the way back the entries name): the old rules, which is what the table says before its Monday row.
    (data_dir / "config_cache.json").write_text(json.dumps({"long_term_stop_fraction": 0.15,
                                                            "long_term_profit_floor_level": 0.05, **BEFORE_MONDAY}))
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", now=AFTER_FLOOR_BOOT) == 0
    out = capsys.readouterr().out
    assert "STALE" not in out, out
    assert "Dials table (long_term): in step with the settings" in out


BEFORE_MONDAY = {"long_term_stop_second_reading": False, "long_term_first_entry_min": 1.0}
"""The two Monday rules' rollback rows: a settings cache that says the old rules, which is what the grader's table says before its Monday row (30 Nov 2026 09:30 ET)."""
MONDAY_EVENING = dt.datetime(2026, 11, 30, 20, 30, 0, tzinfo=ET)
FRIDAY_EVENING = dt.datetime(2026, 11, 27, 20, 30, 0, tzinfo=ET)       # after the 10% row of Fri 27 Nov 06:32:42 ET (the boot's process start) and after the 13:00 close


def test_the_regrade_printed_stale_for_the_15_percent_stop_after_the_10_percent_row(data_dir, capsys):
    """LONG-TERM-STOP-10 (26 Nov 2026): from the first session after the restart the bot runs the 10% stop. With the settings cache
    at 0.10 and the floor level 0.05 the command says the table is in step on the Friday; a cache still at 0.15 (the restart did
    not load the row) is STALE, and the command names the stop."""
    import json

    (data_dir / "config_cache.json").write_text(json.dumps({"long_term_stop_fraction": 0.10,
                                                            "long_term_profit_floor_level": 0.05, **BEFORE_MONDAY}))
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", now=FRIDAY_EVENING) == 0
    out = capsys.readouterr().out
    assert "STALE" not in out, out
    assert "Dials table (long_term): in step with the settings" in out
    (data_dir / "config_cache.json").write_text(json.dumps({"long_term_stop_fraction": 0.15,
                                                            "long_term_profit_floor_level": 0.05, **BEFORE_MONDAY}))
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", now=FRIDAY_EVENING) == 0
    out = capsys.readouterr().out
    assert "STALE" in out and "long_term_stop_fraction" in out, out


def test_the_regrade_printed_stale_for_the_monday_rules_the_table_did_not_know(data_dir, capsys):
    """RL (27 Nov 2026): from the first session after the restart that loads the two Monday rules the bot runs them and the table's Monday row says so; a
    cache that holds the two rollback rows (the old rules) after Monday is STALE, and the command names the first-buy key."""
    import json

    (data_dir / "config_cache.json").write_text(json.dumps({"long_term_stop_fraction": 0.10, "long_term_profit_floor_level": 0.05}))
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", now=MONDAY_EVENING) == 0
    out = capsys.readouterr().out
    assert "STALE" not in out and "Dials table (long_term): in step with the settings" in out, out
    (data_dir / "config_cache.json").write_text(json.dumps({"long_term_stop_fraction": 0.10, "long_term_profit_floor_level": 0.05, **BEFORE_MONDAY}))
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", now=MONDAY_EVENING) == 0
    out = capsys.readouterr().out
    assert "STALE" in out and "long_term_first_entry_min" in out, out


def test_the_regrade_never_names_a_write_to_the_ledger():
    """The script opens the ledger through the review's read-only door and holds no SQL write of its own."""
    text = SCRIPT.read_text()
    assert "open_readonly" in text
    for banned in ("INSERT", "UPDATE ", "DELETE", "DROP ", "ALTER ", "CREATE ", "executescript", "sqlite3.connect"):
        assert banned not in text, banned


def test_the_regrade_wrote_a_file_it_did_not_read_back(data_dir, tmp_path, monkeypatch, capsys):
    """The file is read back after it is written (as a settings write is): a store that kept nothing is an error, not a
    sentence that says it wrote the rows."""
    script = _script()
    monkeypatch.setattr(script.store, "write_grades", lambda *a, **k: 2)
    out = tmp_path / "g.sqlite3"
    code = script.main(["--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--out", str(out)],
                       now=AFTER_CLOSE)
    assert code == 2
    assert "not read back" in capsys.readouterr().out


# ----------------------------------------------------------------- the report (the review's S1, S2, S3 and notes, 25 Nov 2026)
def test_the_report_pooled_the_allowed_and_the_refused_long_term_rows(data_dir, capsys):
    """`--include-refused-long-term` puts the refused rows beside the allowed ones: two streams, each with its own
    filled-entry count (1 of 1 allowed rows had a filled entry order, 0 of 1 refused)."""
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--include-refused-long-term") == 0
    out = capsys.readouterr().out
    assert "long_term_prediction / long_term (what_if; risk_allowed true" in out, out
    assert "long_term_prediction / long_term (what_if; risk_allowed false" in out, out
    assert "1 of 1 rows had a filled entry order (LEARN-3)" in out and "0 of 1 rows had a filled entry order (LEARN-3)" in out


def test_the_report_said_nothing_of_the_missing_rungs(data_dir, capsys):
    """The report names what the shared-ladder replay leaves out, in the stream label and in the Not claimed paragraph: the
    trend hold of 1 h to 4 h, the strategy's own target and indicator exit (`macd_rsi`), and that a long_term stream holds
    rows no order followed and nets of overlapping rows."""
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24") == 0
    out = capsys.readouterr().out
    claimed = out[out.index("Not claimed:"):]
    for text in ("no trend hold", "1 h", "4 h", "$30 target", "indicator exit", "overlapping", "no order followed"):
        assert text in claimed, f"{text!r} is not in the Not claimed paragraph"
    assert "PARTIAL ladder" in out and "no trend hold" in out.split("Not claimed:")[0]


def test_the_report_file_was_written_into_a_data_folder(data_dir, tmp_path, capsys, monkeypatch):
    """`--report FILE` writes text to any path it is given, the ledger and the settings cache included. It refuses a path
    inside the data folder in use and inside the configured one, before it reads anything, and writes nothing there."""
    before = _tree(data_dir)
    for target in (data_dir / "report.txt", data_dir / "tbot.sqlite3", data_dir / "sub" / "r.txt"):
        assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--report", str(target)) == 2
        assert "--report" in capsys.readouterr().out
    assert _tree(data_dir) == before and not (data_dir / "report.txt").exists()
    live = tmp_path / "configured"
    live.mkdir()
    monkeypatch.setenv("TBOT_DATA_DIR", str(live))
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--report", str(live / "r.txt")) == 2
    assert not (live / "r.txt").exists()
    capsys.readouterr()
    ok = tmp_path / "scratch" / "report.txt"
    ok.parent.mkdir()
    assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--report", str(ok)) == 0
    assert "What-if re-grade" in ok.read_text()
    assert _tree(data_dir) == before


def test_the_report_overwrote_the_ledger(data_dir, tmp_path, capsys):
    """`--report FILE` wrote text over any file it was given: the verifier replaced a copy of the ledger (293,732,352 bytes)
    with 7,813 bytes of text. The report is create-only: a path that exists (the ledger, a symlink or a hard link to it, a
    file with text in it, a directory, a dangling link) or whose folder is missing is refused with exit 2, before anything
    is read, and the file is left byte for byte."""
    import os
    import shutil

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    ledger_copy = scratch / "ledger_copy.sqlite3"
    shutil.copy(data_dir / "tbot.sqlite3", ledger_copy)
    symlink = scratch / "link.txt"
    symlink.symlink_to(ledger_copy)
    hardlink = scratch / "hard.txt"
    os.link(ledger_copy, hardlink)
    text_file = scratch / "notes.txt"
    text_file.write_text("keep me")
    empty_file = scratch / "empty.txt"
    empty_file.write_text("")
    dangling = scratch / "dangling.txt"
    dangling.symlink_to(scratch / "nowhere")
    before = {p: _digest(p) for p in (ledger_copy, text_file, empty_file)}
    for target in (ledger_copy, symlink, hardlink, text_file, empty_file, dangling, scratch, scratch / "missing" / "r.txt"):
        assert _run("--data-dir", str(data_dir), "--from", "2026-11-19", "--to", "2026-11-24", "--report", str(target)) == 2, target
        out = capsys.readouterr().out
        assert "--report" in out, target
        assert "What-if re-grade" not in out, f"{target}: the refusal came after the ledger was read and the report built"
    assert {p: _digest(p) for p in before} == before
    assert not (scratch / "missing").exists() and not (scratch / "nowhere").exists()
    assert _digest(ledger_copy) == _digest(data_dir / "tbot.sqlite3")
