"""The shared Postgres gets NOTHING of schema v24 until the operator says yes (RULES-10; wave 3, S3-0).

His yes of 21 Nov 2026, 19:00:26 ET ("Okay, I approve 1. ...") named wave 2's counted list: 4 tables, 1 index, 9
columns. v24 is a different list (one new table, one new column on an existing table, no index), so it is HELD:
``postgres.HELD_BACK_FROM_SHARED_DATABASE`` names exactly what v24 added, built from ``db.V24_NEW_TABLES`` and
``db.V24_NEW_COLUMNS`` (defined once, in ``db.py``).

THE MISTAKE this guards. The mirror copies the ROWS of 14 tables but applies the DDL of EVERY table in ``schema.sql``
on every boot and every reconnect. Left alone, the first boot after wave 3 would create ``long_term_gate_first`` in
the shared database and send ``ALTER TABLE "strategy_parameter_candidate" ADD COLUMN "contract"`` there. Both are
empty and useless in Postgres (neither table is copied), and neither is his yes.

**His yes is one edit:** empty the constant (``HeldBack(frozenset(), frozenset())``) and restart. Measured when this
was written: the held reconnect stage has 1.11 s of room at the shipped ``STAGE_BUDGET_S`` of 21 s; the one new TABLE
adds one statement (0.17 s on the fake), so a RELEASE leaves 0.94 s, under the 1.0 s floor of
``test_two_new_tables_pushed_a_healthy_reconnect_past_its_stage_budget``. The release edit therefore also sets
``STAGE_BUDGET_S`` to 22.0 (1.94 s). ``test_the_v24_release_needs_a_wider_stage_budget`` runs the released shape at
22.0 and pins the numbers.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from test_the_mirror_disagreed_with_the_ledger_it_copies import (
    _ALTER,
    OCC,
    SqlitePg,
    _dial,
    _full_schema,
    _mirror,
    _trade,
)

from tbot.storage import postgres as pgmod
from tbot.storage.db import V24_NEW_COLUMNS, V24_NEW_TABLES, connect, migrate
from tests.test_p21w3_migration_v24 import _make_v23

HELD_COLUMNS = {(t, c) for t, c, _ in V24_NEW_COLUMNS}
HELD_TABLES = set(V24_NEW_TABLES)
SHAPE = Path(__file__).parent / "fixtures" / "shared_database_shape_v23.json"


def _released_constant():
    return pgmod.HeldBack(frozenset(), frozenset())


def _v23_remote(path) -> SqlitePg:
    """The shared database after the wave-2 boot: every table, the candidate table in its v23 shape (no ``contract``),
    no ``long_term_gate_first``."""
    pg = SqlitePg(path)
    _make_v23(pg.db)
    return pg


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _statements(pg, kind):
    return [s for s in pg.statements if s.strip().upper().startswith(kind)]


def _alters(pg):
    return [_ALTER.search(s).groups()[:2] for s in _statements(pg, "ALTER TABLE")]


def _created_tables(pg):
    return [m.group(1) for s in _statements(pg, "CREATE TABLE")
            if (m := re.match(r"\s*CREATE TABLE(?: IF NOT EXISTS)? (\w+)", s, re.I))]


def _boot(pg, tmp_path, monkeypatch, queue="q.db"):
    _dial(monkeypatch, pg)
    mirror = _mirror(tmp_path, queue)
    assert mirror.apply_schema(_full_schema()) is True
    return mirror


# ============================================================ the shipped value
def test_the_shipped_hold_is_exactly_what_v24_added():
    """The v23 hold was released by his yes of 19:00:26 ET, and its test pinned the shipped constant EMPTY and said
    that a hold that comes back is a decision someone takes again. This is that decision: v24 is held, because his
    yes did not name it. The constant is built from the migration's own lists, never typed twice."""
    shipped = pgmod.HELD_BACK_FROM_SHARED_DATABASE
    assert shipped.tables == HELD_TABLES == {"long_term_gate_first"}
    assert shipped.columns == HELD_COLUMNS == {("strategy_parameter_candidate", "contract")}


# ============================================================ the hold, on a remote shaped like the shared database
def test_the_first_boot_after_v24_altered_the_shared_database(tmp_path, monkeypatch):
    pg = _v23_remote(tmp_path / "pg.sqlite3")
    assert "contract" not in pg.columns()["strategy_parameter_candidate"], "the fixture is not a v23 remote"
    _boot(pg, tmp_path, monkeypatch)

    assert _alters(pg) == [], "an ALTER was sent to the shared database with the hold in force"
    assert "long_term_gate_first" not in _created_tables(pg), "a held table was created in the shared database"
    assert "contract" not in pg.columns()["strategy_parameter_candidate"]
    # the hold skips v24 and nothing else: every OTHER CREATE TABLE of the schema is still applied
    declared = [s for s in pgmod._statements(_full_schema()) if s.lstrip().upper().startswith("CREATE TABLE")]
    assert len(_created_tables(pg)) == len(declared) - 1


def test_the_hold_left_the_v24_reconnect_alone(ledger, tmp_path, monkeypatch):
    """A dropped link re-applies the remembered schema (``connect`` then ``_ensure_schema`` with ``resume=True``);
    that path is held back too."""
    pg = _v23_remote(tmp_path / "pg.sqlite3")
    mirror = _boot(pg, tmp_path, monkeypatch)
    mirror.close()
    pg.statements.clear()
    mirror.mirror_local(ledger)
    created = [s for s in pg.statements if s.strip().upper().startswith("CREATE")]
    assert len(created) > 50, "the reconnect did not re-apply the schema: the test cannot show the hold"
    assert _alters(pg) == []
    assert "long_term_gate_first" not in _created_tables(pg)


def test_the_column_catch_up_alone_sent_a_held_column(tmp_path, monkeypatch):
    """The boot test and the reconnect test both run ``_add_missing_columns`` among 100 other statements, and the
    reconnect test cannot see a leak: the boot has already added the column. This calls the column catch-up ALONE on a
    live link to a v23-shaped remote, so a missing skip of the held pair fails here (review M11)."""
    pg = _v23_remote(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    mirror = _mirror(tmp_path)
    assert mirror.connect() is True
    assert mirror._add_missing_columns(_full_schema()) is True
    assert _alters(pg) == [], "the column catch-up sent a held column"
    assert "contract" not in pg.columns()["strategy_parameter_candidate"]


def test_the_column_catch_up_alone_sent_the_released_column(tmp_path, monkeypatch):
    """The other half: with the constant emptied (his yes) the same call adds exactly the one column."""
    monkeypatch.setattr(pgmod, "HELD_BACK_FROM_SHARED_DATABASE", _released_constant())
    pg = _v23_remote(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    mirror = _mirror(tmp_path)
    assert mirror.connect() is True
    assert mirror._add_missing_columns(_full_schema()) is True
    assert _alters(pg) == [("strategy_parameter_candidate", "contract")]


def test_the_held_boot_stopped_the_trade_record_copy(ledger, tmp_path, monkeypatch):
    """The hold changes DDL only. The trade record still copies to a remote that has the v23 shape, and nothing is
    stalled."""
    pg = _v23_remote(tmp_path / "pg.sqlite3")
    mirror = _boot(pg, tmp_path, monkeypatch)
    for i in range(2):
        _trade(ledger, OCC[i], i)
    mirror.mirror_local(ledger)
    assert pg.one("SELECT count(*) FROM fill")[0] == 2
    assert mirror.status()["stalled"] == {}
    assert _alters(pg) == []


# ============================================================ his yes is one edit
def test_one_edit_released_the_v24_objects(tmp_path, monkeypatch):
    """Held and released boots differ by exactly one ALTER (the candidate table's ``contract``) and one CREATE
    TABLE, and by nothing else."""
    held_pg = _v23_remote(tmp_path / "held.sqlite3")
    _boot(held_pg, tmp_path, monkeypatch, "q1.db")
    free_pg = _v23_remote(tmp_path / "free.sqlite3")
    monkeypatch.setattr(pgmod, "HELD_BACK_FROM_SHARED_DATABASE", _released_constant())
    _boot(free_pg, tmp_path, monkeypatch, "q2.db")

    assert _alters(free_pg) == [("strategy_parameter_candidate", "contract")]
    assert "long_term_gate_first" in _created_tables(free_pg)
    from collections import Counter

    def norm(statements):
        return Counter(re.sub(r"\s+", " ", s).strip() for s in statements)

    extra = norm(free_pg.statements) - norm(held_pg.statements)
    kinds = Counter(" ".join(s.split()[:2]).upper() for s in extra.elements())
    assert kinds == {"ALTER TABLE": 1, "CREATE TABLE": 1}, kinds
    assert not norm(held_pg.statements) - norm(free_pg.statements), "the hold sent something the release does not"


def _stage_room(tmp_path, monkeypatch, ledger, *, budget: float, tag: str) -> float:
    """The body of ``test_two_new_tables_pushed_a_healthy_reconnect_past_its_stage_budget``, on a v24 remote."""
    clock = {"t": 0.0}
    pg = SqlitePg(tmp_path / f"{tag}-pg.sqlite3", clock=clock, per_statement_s=0.17)
    _dial(monkeypatch, pg)
    for i in range(3):
        _trade(ledger, OCC[i], i)
    m = _mirror(tmp_path, f"{tag}.db")
    m.stage_clock = lambda: clock["t"]
    m.stage_budget_s = budget
    m.apply_schema(_full_schema())
    m.close()
    started = clock["t"]
    m.mirror_local(ledger)
    assert m.status()["stage_overruns"] == 0, "a healthy reconnect was deferred"
    return m.stage_budget_s - (clock["t"] - started)


def test_the_v24_release_needs_a_wider_stage_budget(ledger, tmp_path, monkeypatch):
    """Measured on the fake at 0.17 s a statement. HELD: the shipped 21 s leaves 1.11 s. RELEASED (the one new
    table is one more CREATE TABLE in every reconnect): 21 s leaves 0.94 s, under the 1.0 s floor; 22 s leaves
    1.94 s. So the release edit is the constant AND ``STAGE_BUDGET_S`` 22.0."""
    held = _stage_room(tmp_path, monkeypatch, ledger, budget=pgmod.STAGE_BUDGET_S, tag="held")
    assert held == pytest.approx(1.11, abs=0.02), held
    monkeypatch.setattr(pgmod, "HELD_BACK_FROM_SHARED_DATABASE", _released_constant())
    released_at_21 = _stage_room(tmp_path, monkeypatch, ledger, budget=21.0, tag="r21")
    released_at_22 = _stage_room(tmp_path, monkeypatch, ledger, budget=22.0, tag="r22")
    assert released_at_21 == pytest.approx(0.94, abs=0.02), released_at_21
    assert released_at_22 == pytest.approx(1.94, abs=0.02), released_at_22
    assert released_at_22 >= 1.0


# ============================================================ a schema change cannot skip the hold
def _unheld_differences(held):
    """Every table or column the CURRENT schema declares that the shared database did not hold after wave 2 and that
    the hold does not name."""
    shape = json.loads(SHAPE.read_text())["tables"]
    out = []
    for table, columns in pgmod.declared_columns(_full_schema()).items():
        if table in held.tables:
            continue
        if table not in shape:
            out.append((table, "*"))
            continue
        out.extend((table, name) for name, _kind in columns
                   if name not in shape[table] and (table, name) not in held.columns)
    return out


def test_a_schema_change_reached_the_shared_database_without_the_hold():
    """Any new table, or any new column on an old table, that is not in the hold would be created or ALTERed in the
    shared database by the first boot: the operator's decision (RULES-10). The frozen shape is what the shared
    database holds after the wave-2 boot."""
    shipped = pgmod.HELD_BACK_FROM_SHARED_DATABASE
    assert _unheld_differences(shipped) == []


def test_the_guard_saw_what_v24_added():
    """The guard has teeth: with nothing held it finds exactly v24's two objects."""
    found = _unheld_differences(_released_constant())
    assert sorted(found) == sorted([("long_term_gate_first", "*"), ("strategy_parameter_candidate", "contract")]), found


def test_the_frozen_shape_is_the_v23_schema_without_v24():
    shape = json.loads(SHAPE.read_text())["tables"]
    assert "long_term_gate_first" not in shape
    assert "contract" not in shape["strategy_parameter_candidate"]
    assert "session_phase" in shape["chain_summary"], "the shape must include wave 2 (v23)"
    assert len(shape) == 63
