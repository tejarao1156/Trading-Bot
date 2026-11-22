"""LONG-TERM-GATE-FIRST-SHADOW (wave 3, row 17): the table's writer and reader, and the recorder wiring.

The mistakes they guard: a row that cannot be joined to its prediction row, a replayed cycle writing a
second row, a naive time written as UTC, a `walk_end` outside the five values, the table's DDL drifting
from the schema, and a recorder that is written and never called.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib
import sqlite3

import pytest

from tbot.learning.shadow import record_forward_cycle
from tbot.market_calendar import ET
from tbot.paper_trading.learning.long_term_gate_first import (
    cycle_at_text,
    gate_first_rows,
    record_gate_first,
)
from tbot.paper_trading.risk.long_term_gate_first import GateFirstLook
from tbot.storage.db import connect, migrate
from tests._long_term_gate_first_support import DDL, make_table
from tests.test_long_term_gate_first_shadow import _alt, _tick

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
AT = dt.datetime(2026, 11, 20, 10, 31, 2, 123456, tzinfo=ET)


def _look(**kw) -> GateFirstLook:
    base = dict(cycle_at=AT, market_date=dt.date(2026, 11, 20), direction="down",
                live_occ="TSLA261218P00300000", live_allowed=False, live_refusing="R6;R14",
                n_ranked=9, n_examined=4, first_allowed_occ="TSLA261218P00305000",
                first_allowed_rank=5, first_allowed_ask=4.35, first_allowed_quote_age_s=11.0,
                walk_end="found", first_allowed_book_tier="warm", first_allowed_carried=False,
                examined_blockers={"R6": 3, "R14": 1})
    base.update(kw)
    return GateFirstLook(**base)


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    make_table(conn)
    yield conn
    conn.close()


def test_a_gate_first_row_round_trips_with_every_unknown_kept_null(db):
    record_gate_first(db, _look(), now=AT)
    record_gate_first(db, _look(live_occ="TSLA261218P00310000", first_allowed_occ=None,
                                first_allowed_rank=None, first_allowed_ask=None,
                                first_allowed_quote_age_s=None, first_allowed_book_tier=None,
                                first_allowed_carried=None, walk_end="deadline", n_ranked=None,
                                examined_blockers={}), now=AT)
    rows = gate_first_rows(db)
    assert len(rows) == 2
    full, unknown = rows[0], rows[1]
    assert full["cycle_at"] == "2026-11-20T15:31:02.123456+00:00" and full["market_date"] == "2026-11-20"
    assert (full["live_allowed"], full["first_allowed_rank"], full["first_allowed_carried"]) == (0, 5, 0)
    assert full["examined_blockers"] == '{"R14": 1, "R6": 3}'
    assert all(unknown[k] is None for k in ("first_allowed_occ", "first_allowed_rank", "first_allowed_ask",
                                            "first_allowed_quote_age_s", "first_allowed_book_tier",
                                            "first_allowed_carried", "n_ranked"))
    assert unknown["walk_end"] == "deadline" and unknown["examined_blockers"] == "{}"
    assert gate_first_rows(db, market_date=dt.date(2026, 11, 19)) == []
    assert len(gate_first_rows(db, market_date=dt.date(2026, 11, 20))) == 2


def test_a_restart_replayed_a_gate_first_row(db):
    record_gate_first(db, _look(), now=AT)
    record_gate_first(db, _look(n_examined=9, walk_end="exhausted", first_allowed_occ=None), now=AT)
    rows = gate_first_rows(db)
    assert len(rows) == 1, "a replayed cycle wrote a second row for the same (cycle_at, live_occ)"
    assert rows[0]["walk_end"] == "exhausted"


def test_a_naive_cycle_time_was_written_as_utc(db):
    naive = dt.datetime(2026, 11, 20, 10, 31)
    with pytest.raises(ValueError):
        cycle_at_text(naive)
    with pytest.raises(ValueError):
        record_gate_first(db, _look(cycle_at=naive), now=AT)
    with pytest.raises(ValueError):
        record_gate_first(db, _look(), now=naive)
    assert gate_first_rows(db) == []


def test_a_walk_end_outside_the_five_values_was_written(db):
    with pytest.raises(ValueError):
        record_gate_first(db, _look(walk_end="timeout"), now=AT)
    assert gate_first_rows(db) == []


def test_the_gate_first_row_could_not_be_joined_to_its_prediction_row(db):
    """End to end: a real tick, the real `record_forward_cycle` writes the live pick's prediction row, and
    the gate-first row of the same cycle carries the identical `cycle_at` text."""
    eng, result = _tick(alts=[_alt(0)])
    assert record_forward_cycle(db, result, config=eng.config, spot=372.8, spot_source="test") >= 1
    record_gate_first(db, result.long_term_gate_first, now=result.at)
    pred = db.execute("SELECT cycle_at, occ_symbol, risk_allowed FROM long_term_prediction").fetchall()
    gf = db.execute("SELECT cycle_at, live_occ FROM long_term_gate_first").fetchall()
    assert len(pred) == 1 and len(gf) == 1, "only the live pick is a prediction row; the alternative is not"
    assert pred[0]["cycle_at"] == gf[0]["cycle_at"]
    assert pred[0]["occ_symbol"] == gf[0]["live_occ"]


def test_the_only_table_the_gate_first_writer_ever_writes_is_its_own():
    import re

    text = (SRC / "paper_trading" / "learning" / "long_term_gate_first.py").read_text()
    inserts = set(re.findall(r"INSERT(?: OR \w+)? INTO\s+(\w+)", text))
    updates = set(re.findall(r"(?<!DO )UPDATE\s+(\w+)\s+SET", text))
    deletes = set(re.findall(r"DELETE FROM\s+(\w+)", text))
    assert inserts | updates | deletes == {"long_term_gate_first"}


def test_the_gate_first_fixture_ddl_drifted_from_the_schema(tmp_path):
    """Until schema v24 carries the table this is skipped. Once it does, the fixture's columns must be the
    schema's, one for one (name, type, not-null, key)."""
    schema = (SRC / "storage" / "schema.sql").read_text()
    if "CREATE TABLE IF NOT EXISTS long_term_gate_first" not in schema:   # a comment that names it must not un-skip this
        pytest.skip("schema v24 does not carry long_term_gate_first yet (W3-SCHEMA)")
    migrated = connect(tmp_path / "a.sqlite3")
    migrate(migrated)
    fixture = sqlite3.connect(":memory:")
    fixture.execute(DDL)
    def cols(c):
        return [(r[1], r[2].upper(), r[3], r[5]) for r in c.execute("PRAGMA table_info(long_term_gate_first)")]
    assert cols(migrated) == cols(fixture)
    migrated.close()


def test_the_shadow_recorder_was_never_called_from_the_shadow_loop():
    """Built, tested and never called is not a feature: `_record_shadow_loop` writes the cycle's record."""
    tree = ast.parse((SRC / "app.py").read_text())
    loop = next(n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name == "_record_shadow_loop")
    names = {n.func.id for n in ast.walk(loop) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "record_gate_first" in names
    named = ({n.attr for n in ast.walk(loop) if isinstance(n, ast.Attribute)}
             | {n.value for n in ast.walk(loop) if isinstance(n, ast.Constant) and isinstance(n.value, str)})
    assert "long_term_gate_first" in named, "the loop never reads CycleResult.long_term_gate_first"


def test_the_proposer_never_built_the_gate_first_alternatives():
    tree = ast.parse((SRC / "app.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_long_term_intents")
    names = {n.func.id for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "_long_term_gate_first_carrier" in names
    assert "long_term_pick_contract" in names, "the live pick call must stay"
