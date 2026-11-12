"""SHADOW-AUTO-PROMOTE-STALE (10 Nov 2026), named after the mistake: a settings row that
shadow auto-promotion itself wrote was reported as stale, and the remedy printed beside it
deleted it.

Shadow auto-promotion (CLAUDE.md section 5, SHADOW-AUTO-PROMOTE) writes a tuned key's row to
the settings table and records the write in ``strategy_parameter_auto_promotion``. The row
then differs from the built-in default -- by design -- and the stale-row detection could not
tell it from a row seeded from an old default. So:

* every boot (``apply_overlay``) logged a WARNING telling the operator to run
  ``python -m tbot.storage.config_sync --apply <key>``, the by-name command this project's own
  deployment notes use as routine practice;
* a bare ``config_sync --apply`` deleted the row.

Deleting it puts the old value back with no parameter-version bump, and shadow
auto-promotion's ``_already_applied`` then refuses to apply the same value again, so the
change is lost with no word.

The audit rows here are written by the REAL writer (``evaluate_candidates`` over a real
ledger), never by hand -- except the one record shadow auto-promotion can never write (a
``long_term`` key), which is the point of that test.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3

import pytest

from tbot.config import AutoPromotedRow, auto_promoted_rows, load_config
from tbot.market_calendar import ET
from tbot.shadow_learning.learning import shadow_auto_promotion as sap
from tbot.storage import config_sync
from tbot.storage.db import connect, migrate

STRATEGY = "macd_rsi"
KEY = "macd_rsi_rsi_low"           # a tuned key of a strategy shadow auto-promotion may touch
BUILT_IN = 30.0                    # its built-in default
PROMOTED = 28.0                    # what shadow auto-promotion writes
STALE_KEY = "capital"              # an ordinary row seeded from an old default
STALE_ROW = 5000.0

BASE = dt.datetime(2026, 11, 2, 9, 46, tzinfo=ET)
# 23:00 ET is 04:00 UTC the NEXT day: the record's own date must be read in Eastern time.
PROMOTED_AT = dt.datetime(2026, 11, 2, 23, 0, tzinfo=ET)


class _AppliedRow:
    def __init__(self) -> None:
        self.written = True
        self.problems: tuple[str, ...] = ()


def _ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    return path, conn


def _promote(conn, *, current: float, proposed: float, now: dt.datetime,
             settings: dict) -> None:
    """Run the REAL shadow auto-promotion pass so it writes its own audit row: a proposal at
    ``current -> proposed`` and five independent, genuinely positive candidate trades."""
    conn.execute(
        "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
        "proposed_value, measured_target, independent_n, status, reason, proposed_at, "
        "recorded_at) VALUES (?, ?, ?, ?, ?, ?, 'proposed', NULL, ?, ?) "
        "ON CONFLICT(strategy, key) DO UPDATE SET current_value=excluded.current_value, "
        "proposed_value=excluded.proposed_value, status=excluded.status, "
        "proposed_at=excluded.proposed_at",
        (STRATEGY, KEY, current, proposed, proposed, 25, now.isoformat(),
         dt.datetime.now(dt.UTC).isoformat()))
    for i in range(5):
        start = BASE + dt.timedelta(hours=2 * i)
        conn.execute(
            "INSERT INTO strategy_parameter_candidate (strategy, key, proposed_value, "
            "cycle_at, market_date, occ_symbol, direction, entry_price, quantity, status, "
            "resolution, pnl_dollars, resolved_at, recorded_at) VALUES "
            "(?, ?, ?, ?, ?, ?, 'up', 2.0, 1, 'resolved', 'WIN', 50.0, ?, ?)",
            (STRATEGY, KEY, proposed, start.isoformat(), start.date().isoformat(),
             f"TSLA261106C0040{i}000", (start + dt.timedelta(minutes=30)).isoformat(),
             dt.datetime.now(dt.UTC).isoformat()))
    conn.commit()

    def apply_row(key, value, note):
        settings[key] = value
        return _AppliedRow()

    outcomes = sap.evaluate_candidates(conn, {KEY: current}, now=now, apply_row=apply_row)
    assert [type(o) for o in outcomes] == [sap.Applied], outcomes
    assert settings[KEY] == proposed


def _config(db_path) -> dict:
    return {**load_config(env={}), "sqlite_path": str(db_path)}


def _lines_about(caplog, key: str, level: int) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.name == config_sync.__name__ and r.levelno == level
            and r.getMessage().startswith(f"{key}:")]


# ------------------------------------------------------------------------------ the boot
def test_the_boot_told_the_operator_to_clear_a_row_shadow_auto_promotion_wrote(
        tmp_path, caplog):
    """The real symptom: every boot after a real auto-promotion logged a WARNING whose remedy
    is ``config_sync --apply <key>``, which deletes the row the mechanism just wrote."""
    db, conn = _ledger(tmp_path)
    settings: dict = {}
    _promote(conn, current=BUILT_IN, proposed=PROMOTED, now=PROMOTED_AT, settings=settings)
    conn.close()

    with caplog.at_level(logging.INFO, logger=config_sync.__name__):
        merged = config_sync.apply_overlay(_config(db), dict(settings), env={})

    assert merged[KEY] == PROMOTED, "the auto-promoted row must still win"
    assert not _lines_about(caplog, KEY, logging.WARNING), (
        "a row shadow auto-promotion wrote was reported at WARNING as stale")
    [line] = _lines_about(caplog, KEY, logging.INFO)
    assert "shadow auto-promotion" in line and STRATEGY in line
    assert config_sync.remedy_for(KEY) not in line, (
        "the line beside an auto-promoted row printed the command that deletes it")
    assert "2026-11-02 ET" in line, "the date must be the record's own, in Eastern time"
    assert "2026-11-03 ET" not in line, "the UTC date was printed as the market's date"


def test_a_genuinely_stale_row_still_warns_with_its_remedy_beside_an_auto_promoted_one(
        tmp_path, caplog):
    """The normal case is untouched: a row seeded from an old default is still a WARNING
    naming the command that clears it, in the same boot as an auto-promoted row."""
    db, conn = _ledger(tmp_path)
    settings: dict = {}
    _promote(conn, current=BUILT_IN, proposed=PROMOTED, now=PROMOTED_AT, settings=settings)
    conn.close()

    with caplog.at_level(logging.INFO, logger=config_sync.__name__):
        config_sync.apply_overlay(_config(db), {**settings, STALE_KEY: STALE_ROW}, env={})

    [warning] = _lines_about(caplog, STALE_KEY, logging.WARNING)
    assert config_sync.remedy_for(STALE_KEY) in warning


def test_a_tuned_row_that_does_not_hold_the_latest_promoted_value_is_still_stale(
        tmp_path, caplog):
    """Only the key's MOST RECENT record makes its row deliberate. After 30 -> 28 -> 26, a row
    at 28 is not what shadow auto-promotion last wrote (something put it back), and a row at a
    value it never wrote is ordinary drift: both are reported and cleared exactly as before."""
    db, conn = _ledger(tmp_path)
    settings: dict = {}
    _promote(conn, current=BUILT_IN, proposed=PROMOTED, now=PROMOTED_AT, settings=settings)
    _promote(conn, current=PROMOTED, proposed=26.0,
             now=PROMOTED_AT + dt.timedelta(days=1), settings=settings)
    conn.close()
    config = _config(db)

    for row in (PROMOTED, 27.0):
        caplog.clear()
        with caplog.at_level(logging.INFO, logger=config_sync.__name__):
            config_sync.apply_overlay(config, {KEY: row}, env={})
        [warning] = _lines_about(caplog, KEY, logging.WARNING)
        assert config_sync.remedy_for(KEY) in warning, row

    caplog.clear()
    with caplog.at_level(logging.INFO, logger=config_sync.__name__):
        config_sync.apply_overlay(config, {KEY: 26.0}, env={})
    assert not _lines_about(caplog, KEY, logging.WARNING)
    assert "2026-11-03 ET" in _lines_about(caplog, KEY, logging.INFO)[0]


def test_an_unreadable_record_is_said_and_the_row_is_judged_as_before(tmp_path, caplog):
    """Unknown is not "deliberate": when the record cannot be read the row is reported as it
    always was, and a WARNING says the row may be one shadow auto-promotion wrote."""
    db = tmp_path / "tbot.sqlite3"
    db.write_bytes(b"this is not a sqlite database" * 64)

    with caplog.at_level(logging.INFO, logger=config_sync.__name__):
        config_sync.apply_overlay(_config(db), {KEY: PROMOTED}, env={})

    assert any("could not read the shadow auto-promotion record" in r.getMessage()
               and r.levelno == logging.WARNING for r in caplog.records)
    [warning] = _lines_about(caplog, KEY, logging.WARNING)
    assert config_sync.remedy_for(KEY) in warning


def test_a_record_shadow_auto_promotion_may_never_write_is_not_honoured(tmp_path, caplog):
    """A ``long_term`` key is never shadow auto-promotion's to write. A record for one (written
    by hand here: the real writer cannot make it) must not turn its row into a quiet INFO line;
    the row stays ordinary drift and the record is named."""
    db, conn = _ledger(tmp_path)
    conn.execute(
        "INSERT INTO strategy_parameter_auto_promotion (strategy, key, old_value, new_value, "
        "independent_n, reasons, note, applied_at, recorded_at) VALUES "
        "('long_term', 'long_term_stop_fraction', 0.2, 0.3, 5, '[]', 'by hand', ?, ?)",
        (PROMOTED_AT.astimezone(dt.UTC).isoformat(), dt.datetime.now(dt.UTC).isoformat()))
    conn.commit()
    conn.close()

    with caplog.at_level(logging.INFO, logger=config_sync.__name__):
        config_sync.apply_overlay(_config(db), {"long_term_stop_fraction": 0.3}, env={})

    assert _lines_about(caplog, "long_term_stop_fraction", logging.WARNING)
    assert any("may never write" in r.getMessage() for r in caplog.records)


def test_a_table_with_no_tuned_row_out_of_line_never_opens_the_database(
        tmp_path, monkeypatch):
    """The overlay runs at boot and on every live settings re-read: the audit table is read
    only when a drifting row is a tuned key."""
    def refuse(config):
        raise AssertionError("the auto-promotion record was read with no tuned row drifting")

    monkeypatch.setattr(config_sync, "read_auto_promotions", refuse)
    merged = config_sync.apply_overlay(_config(tmp_path / "none.sqlite3"),
                                       {STALE_KEY: STALE_ROW, KEY: BUILT_IN}, env={})
    assert merged[STALE_KEY] == STALE_ROW


# ------------------------------------------------------------------------------- the CLI
class _Rows:
    """A mirror holding `bot_config` rows, with just enough of psycopg for a DELETE."""

    enabled = True

    def __init__(self, rows):
        self.rows = dict(rows)
        self.deleted: list[str] = []

    def connect(self):
        return True

    class _Cur:
        def __init__(self, outer):
            self.o = outer
            self.rowcount = 0

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            if "DELETE" in sql.upper():
                doomed = [k for k in params[0] if k in self.o.rows]
                for key in doomed:
                    del self.o.rows[key]
                self.o.deleted += doomed
                self.rowcount = len(doomed)

    @property
    def _conn(self):
        outer = self

        class _C:
            def cursor(self):
                return outer._Cur(outer)

        return _C()


class _Table:
    TABLE = "bot_config"

    def __init__(self, mirror):
        self.mirror = mirror
        self.cache_path = None


@pytest.fixture()
def promoted_ledger(tmp_path, monkeypatch):
    db, conn = _ledger(tmp_path)
    settings: dict = {}
    _promote(conn, current=BUILT_IN, proposed=PROMOTED, now=PROMOTED_AT, settings=settings)
    conn.close()
    # `main` reads its configuration the way the operator's shell does: from the environment.
    monkeypatch.setenv("TBOT_SQLITE_PATH", str(db))
    return settings


def test_a_bare_apply_deleted_the_row_shadow_auto_promotion_wrote(promoted_ledger, capsys):
    """(a) the auto-promoted row survives a bare ``--apply``; (b) the stale row beside it is
    deleted exactly as before."""
    rows = {**promoted_ledger, STALE_KEY: STALE_ROW}
    mirror = _Rows(rows)

    config_sync.main(["--apply"], table=_Table(mirror), overlay=rows)

    assert mirror.deleted == [STALE_KEY], (
        "a bare --apply must clear the stale row and keep the auto-promoted one")
    assert mirror.rows == {KEY: PROMOTED}
    out = capsys.readouterr().out
    assert f"not cleared, on purpose: {KEY}" in out


def test_the_read_only_report_does_not_list_an_auto_promoted_row_to_clear(
        promoted_ledger, capsys):
    rows = {**promoted_ledger, STALE_KEY: STALE_ROW}

    assert config_sync.main([], table=_Table(_Rows(rows)), overlay=rows) == 1
    out = capsys.readouterr().out
    [remedy] = [line for line in out.splitlines() if "To clear these rows:" in line]
    assert remedy.endswith(config_sync.remedy_for(STALE_KEY)), remedy
    assert KEY not in remedy
    [line] = [line for line in out.splitlines() if line.startswith(f"{KEY}:")]
    assert "deliberate, not stale" in line and config_sync.remedy_for(KEY) not in line


def test_with_only_the_auto_promoted_row_the_table_reads_clean(promoted_ledger, capsys):
    assert config_sync.main([], table=_Table(_Rows(promoted_ledger)),
                            overlay=dict(promoted_ledger)) == 0
    out = capsys.readouterr().out
    assert "except the rows shadow auto-promotion wrote, which stand: " + KEY in out


def test_naming_the_auto_promoted_row_still_clears_it(promoted_ledger):
    """Kept from a BARE ``--apply`` only. The operator naming the row is a decision, as it is
    for a documented rollback row."""
    mirror = _Rows(promoted_ledger)
    config_sync.main(["--apply", KEY], table=_Table(mirror), overlay=dict(promoted_ledger))
    assert mirror.deleted == [KEY]


# ------------------------------------------------------------------------------ the parts
def test_the_matcher_reads_the_value_only_and_refuses_what_is_not_a_number():
    record = AutoPromotedRow(strategy=STRATEGY, key=KEY, new_value=PROMOTED,
                             independent_n=5, applied_at="2026-11-03T04:00:00+00:00")
    latest = {KEY: record}
    assert auto_promoted_rows({KEY: 28}, latest) == latest          # an int row of the value
    assert auto_promoted_rows({KEY: PROMOTED + 1e-12}, latest) == latest
    for not_it in (27.99, True, "28.0", float("nan"), None):
        assert auto_promoted_rows({KEY: not_it}, latest) == {}, not_it
    assert auto_promoted_rows({}, latest) == {}


def test_the_reader_keeps_the_same_strategies_shadow_auto_promotion_may_touch():
    """``config_sync`` may not import ``shadow_auto_promotion`` (it reaches
    ``parameter_tuner``), so it computes the set itself; this holds the two equal."""
    assert config_sync._AUTO_PROMOTION_STRATEGIES == sap.SHADOW_STRATEGIES


def test_a_missing_database_or_table_has_no_record_and_no_complaint(tmp_path):
    assert config_sync.read_auto_promotions(
        {"sqlite_path": str(tmp_path / "absent.sqlite3")}) == ({}, None)
    assert not (tmp_path / "absent.sqlite3").exists(), "a read created the database"
    bare = tmp_path / "bare.sqlite3"
    sqlite3.connect(bare).close()
    assert config_sync.read_auto_promotions({"sqlite_path": str(bare)}) == ({}, None)
