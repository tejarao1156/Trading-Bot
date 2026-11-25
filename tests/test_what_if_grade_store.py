"""The side file of the second grade (A2 of the brief): `what_if_grades.sqlite3`, never the ledger.

The store is written by the re-grade script only, keyed `(source_table, prediction_id, grader_version)`, and read by a
reader that must NAME the version of the grade it wants: the one-hour grade (`wl0`) and the ladder grade (`wl1`) are two
definitions of one row and are never added.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import sqlite3

import pytest

from tbot.market_calendar import ET
from tbot.research import what_if_grade_store as store
from tbot.research import what_if_ladder as wl
from tests.test_what_if_ladder import LT, SH, path, row

T0 = dt.datetime(2026, 11, 20, 10, 0, 0, tzinfo=ET)
NOW = dt.datetime(2026, 11, 25, 2, 0, 0, tzinfo=ET)


def _grade(**over) -> wl.LadderGrade:
    g = wl.grade_row(row(), path(T0, [10.6, 11.6, 11.2, 11.9]), schedule=[])
    assert g.net is not None
    return dataclasses.replace(g, **over) if over else g


def _digest(p) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_a_regrade_twice_wrote_two_rows(tmp_path):
    out = tmp_path / "what_if_grades.sqlite3"
    conn = store.open_store(out)
    assert store.write_grades(conn, [_grade()], graded_at=NOW) == 1
    assert store.write_grades(conn, [_grade()], graded_at=NOW + dt.timedelta(hours=1)) == 1
    changed = _grade(net=-5.0, gross=-4.87)
    store.write_grades(conn, [changed], graded_at=NOW + dt.timedelta(hours=2))
    conn.close()
    rows = store.read_grades(out, grader_version=wl.GRADER_VERSION)
    assert len(rows) == 1, "one row, one version, one key: a second run replaces, it never adds"
    assert rows[0]["net"] == pytest.approx(-5.0)
    assert rows[0]["graded_at"] == (NOW + dt.timedelta(hours=2)).astimezone(dt.UTC).isoformat()


def test_two_grader_versions_were_pooled(tmp_path):
    """The key holds the grader version: a `wl0` row and a `wl1` row of one prediction are two rows, and a reader gets the
    one it names. A reader that names none is a TypeError, never the pool of both."""
    out = tmp_path / "g.sqlite3"
    conn = store.open_store(out)
    store.write_grades(conn, [_grade(), _grade(grader_version=wl.CONTROL_VERSION, net=-20.0)], graded_at=NOW)
    conn.close()
    assert [r["grader_version"] for r in store.read_grades(out, grader_version="wl1")] == ["wl1"]
    assert [r["net"] for r in store.read_grades(out, grader_version="wl0")] == [-20.0]
    with pytest.raises(TypeError):
        store.read_grades(out)                                      # type: ignore[call-arg]
    with pytest.raises(ValueError):
        store.read_grades(out, grader_version="")


def test_a_what_if_row_without_a_grader_version_was_counted_in_the_money_sample(tmp_path):
    out = tmp_path / "g.sqlite3"
    conn = store.open_store(out)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO what_if_grade (source_table, prediction_id, grader_version, signal, occ_symbol, "
                     "market_date, cycle_at, ladder, complete_ladder, risk_allowed, quantity, basis, observations_read, "
                     "graded_at) VALUES ('t', 1, NULL, 's', 'o', '2026-11-20', 'x', 'l', 1, 1, 1, 'unknown', 0, 'x')")
    conn.close()


def test_the_regrade_wrote_into_the_ledger(tmp_path):
    """`--out` pointed at a file that is not a store (the ledger, a typo) is refused and the file is left byte for byte."""
    ledger = tmp_path / "tbot.sqlite3"
    c = sqlite3.connect(ledger)
    c.execute("CREATE TABLE shadow_prediction (id INTEGER PRIMARY KEY, signal TEXT)")
    c.execute("INSERT INTO shadow_prediction VALUES (1, 'opening_drive')")
    c.commit()
    c.close()
    before = _digest(ledger)
    with pytest.raises(ValueError, match="not a what-if grade file"):
        store.open_store(ledger)
    junk = tmp_path / "junk.sqlite3"
    junk.write_bytes(b"this is not a database at all, but it is not empty")
    junk_before = _digest(junk)
    with pytest.raises(ValueError, match="not a what-if grade file"):
        store.open_store(junk)
    assert _digest(ledger) == before and _digest(junk) == junk_before


def test_the_store_needs_a_folder_that_exists(tmp_path):
    with pytest.raises(ValueError, match="folder"):
        store.open_store(tmp_path / "nowhere" / "g.sqlite3")


def test_an_unknown_grade_was_stored_as_a_zero(tmp_path):
    out = tmp_path / "g.sqlite3"
    conn = store.open_store(out)
    unknown = wl.grade_row(row(), [], schedule=[])
    assert unknown.net is None
    store.write_grades(conn, [unknown], graded_at=NOW)
    conn.close()
    [rec] = store.read_grades(out, grader_version="wl1")
    assert rec["net"] is None and rec["gross"] is None and rec["exit_at"] is None and rec["exit_price"] is None
    assert rec["basis"] == wl.BASIS_UNKNOWN and rec["unknown_why"]


def test_a_stamp_was_stored_without_a_zone(tmp_path):
    out = tmp_path / "g.sqlite3"
    conn = store.open_store(out)
    store.write_grades(conn, [_grade()], graded_at=NOW)
    conn.close()
    [rec] = store.read_grades(out, grader_version="wl1")
    for key in ("cycle_at", "decided_at", "exit_at", "graded_at"):
        assert dt.datetime.fromisoformat(rec[key]).tzinfo is not None, key
    naive = _grade()
    with pytest.raises(ValueError, match="timezone"):
        store.write_grades(store.open_store(tmp_path / "h.sqlite3"), [naive], graded_at=dt.datetime(2026, 11, 25, 2, 0))


def test_two_streams_with_one_prediction_id_were_one_row(tmp_path):
    """`id` numbers each prediction table on its own: the table is part of the key."""
    out = tmp_path / "g.sqlite3"
    conn = store.open_store(out)
    a = wl.grade_row(row(pid=5), path(T0, [10.6, 11.6, 11.2, 11.9]), schedule=[])
    b = wl.grade_row(row(pid=5, table=SH), path(T0, [10.6, 11.6, 11.2, 11.9]), schedule=[])
    assert a.source_table == LT and b.source_table == SH and a.prediction_id == b.prediction_id == 5
    store.write_grades(conn, [a, b], graded_at=NOW)
    conn.close()
    assert len(store.read_grades(out, grader_version="wl1")) == 2


def test_the_store_wrote_only_its_own_tables(tmp_path):
    out = tmp_path / "g.sqlite3"
    conn = store.open_store(out)
    conn.close()
    ro = sqlite3.connect(f"file:{out}?mode=ro", uri=True)
    tables = sorted(r[0] for r in ro.execute("SELECT name FROM sqlite_master WHERE type = 'table'"))
    ro.close()
    assert tables == ["what_if_grade", "what_if_grade_meta"]
