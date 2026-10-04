"""The capital ledger is mirrored, and keyed on its natural key (CAPITAL-CORE).

CLAUDE.md section 6: "Local disk is the primary store. Postgres is a mirror." --
and a restore can only rebuild the book if the mirror holds the record of money
the operator added or took out. A withdrawal lost with the disk is a sizing base
overstated by its amount, so the table is on ``LEDGER_TABLES`` (right behind the
fills) and keyed, on the mirror, by ``event_key``, the one thing about a row that
is the same on every ledger that ever held it.

Each test is named after the mistake it prevents and was watched to fail with
that mistake reinstated.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tbot.storage.capital import record_capital_events
from tbot.storage.db import connect, migrate
from tbot.storage.postgres import (
    _IDENTITY,
    LEDGER_TABLES,
    declared_columns,
    to_postgres_schema,
)
from tests._capital_support import SUNDAY_NOON, stored_event
from tests.test_exit_shadow_was_not_mirrored import FakePg, _columns_and_keys, _connected


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _spec(table: str):
    return next((s for s in LEDGER_TABLES if s.table == table), None)


def test_a_capital_event_was_mirrored_without_its_natural_key():
    spec = _spec("capital_event")
    assert spec is not None, (
        "capital_event is not in LEDGER_TABLES: a lost disk loses every withdrawal, "
        "and a restored book would be sized on money that was taken out")
    assert spec.key == "event_id"
    assert not spec.refresh and not spec.rewritten, (
        "a capital event is append-only; a mirror that re-reads or rewrites it "
        "could carry a hand edit over a row the bot has already applied")
    names = [s.table for s in LEDGER_TABLES]
    assert names.index("capital_event") == names.index("fill") + 1, (
        "money record goes right behind the fills")
    assert _IDENTITY["capital_event"] == ("event_key",), (
        "without the natural key a fresh ledger reusing event_id 1 would have its "
        "deposit dropped by DO NOTHING while the mirror counted it copied")


def test_the_mirror_did_not_know_the_capital_tables_columns():
    schema = Path("src/tbot/storage/schema.sql").read_text()
    columns = {name for name, _type in declared_columns(schema)["capital_event"]}
    assert {"event_id", "event_key", "batch_key", "kind", "amount_cents",
            "effective_date", "recorded_at", "note", "source",
            "config_capital_cents"} <= columns
    ddl = to_postgres_schema(schema)
    start = ddl.index("CREATE TABLE IF NOT EXISTS capital_event")
    statement = ddl[start:ddl.index(");", start)]
    assert "event_id        BIGSERIAL PRIMARY KEY" in statement
    assert "event_key       TEXT NOT NULL UNIQUE" in statement, (
        "the natural key must be UNIQUE on the mirror too: ON CONFLICT depends on it")


def test_a_recorded_capital_event_actually_reaches_the_mirror(ledger, tmp_path):
    record_capital_events(ledger, [
        stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON, note="top up"),
        stored_event(kind="withdrawal", cents=5000, recorded_at=SUNDAY_NOON)])
    pg = FakePg(_columns_and_keys())
    mirror = _connected(tmp_path, pg)

    assert mirror.mirror_local(ledger) > 0

    rows = pg.inserted.get("capital_event")
    assert rows, "the capital ledger reached the local disk and not the mirror"
    by_kind = {r["kind"]: r for r in rows}
    assert by_kind["deposit"]["amount_cents"] == 13582
    assert by_kind["deposit"]["event_key"].endswith(":0")
    assert by_kind["deposit"]["note"] == "top up"
    assert by_kind["deposit"]["source"] == "test"
    assert by_kind["withdrawal"]["amount_cents"] == 5000


def test_a_capital_row_was_edited_after_it_was_applied(ledger):
    """Red team (low): a hand edit of an applied row made live and replay disagree.

    The bot applied the old amount in memory; the next restart would replay the new
    one. The table is append-only: UPDATE and DELETE abort, INSERT (and the
    idempotent ON CONFLICT DO NOTHING retry) work, and the triggers survive a
    second `migrate`.
    """
    import sqlite3

    record_capital_events(ledger, [stored_event(
        kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)])
    for statement in ("UPDATE capital_event SET amount_cents = 999999",
                      "DELETE FROM capital_event"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ledger.execute(statement)
    assert ledger.execute("SELECT amount_cents FROM capital_event").fetchone()[0] == 13582
    again = record_capital_events(ledger, [stored_event(
        kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)])
    assert again.inserted == () and len(again.existing) == 1, "the retry must stay a no-op"
    migrate(ledger)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        ledger.execute("DELETE FROM capital_event")
    triggers = {r[0] for r in ledger.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'capital_event'")}
    assert triggers == {"capital_event_no_update", "capital_event_no_delete"}
