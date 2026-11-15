"""``tbot.storage.config_sync.apply_tuned_row`` (SHADOW-AUTO-PROMOTE, 9 Nov 2026): the write
path a narrowly-scoped automated caller uses to write ONE settings row the exact way
``python -m tbot.storage.config_sync --set`` does -- validated, judged against the whole
table, committed in one transaction, read back, and mirrored into the local last-known-good
cache. See ``tbot.shadow_learning.learning.shadow_auto_promotion`` for the one caller.

The table is a real SQL engine (in-memory SQLite behind just enough of psycopg's shape),
mirroring ``tests/test_config_sync_set.py``'s own fixture pattern, kept intentionally
smaller here since this file only exercises ``apply_tuned_row`` itself, not the CLI surface
``--set`` already has its own, larger suite for.
"""
from __future__ import annotations

import contextlib
import json
import sqlite3

from tbot.storage import config_sync
from tbot.storage.config_table import BOUNDS, ConfigTable

KEY = "opening_drive_move_threshold"
LOW, HIGH = BOUNDS[KEY]
VALID_VALUE = (LOW + HIGH) / 2


class _FakeCursor:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._rows: list = []

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def execute(self, sql: str, params=None) -> None:
        cur = self.conn.execute(sql.replace("%s", "?"), tuple(params or ()))
        self._rows = cur.fetchall() if cur.description else []

    def fetchall(self) -> list:
        return list(self._rows)


class _FakeConn:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.db)

    @contextlib.contextmanager
    def transaction(self):
        self.db.execute("BEGIN")
        try:
            yield self
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")


class _FakeMirror:
    enabled = True

    def __init__(self, *, connects: bool = True, rows: dict | None = None) -> None:
        self.connects = connects
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.execute(ConfigTable.DDL)
        for key, value in (rows or {}).items():
            self.db.execute(
                "INSERT INTO bot_config (key, value_json, category, note, updated_at) "
                "VALUES (?, ?, 'general', 'seeded', '2026-11-02T01:00:00+00:00')",
                (key, json.dumps(value)))
        self._connection = _FakeConn(self.db)

    def connect(self) -> bool:
        return self.connects

    @property
    def _conn(self) -> _FakeConn:
        return self._connection

    def rows(self) -> dict:
        return {k: json.loads(v) for k, v in
               self.db.execute("SELECT key, value_json FROM bot_config")}


class _FakeTable:
    TABLE = "bot_config"

    def __init__(self, mirror: _FakeMirror, cache_path=None) -> None:
        self.mirror = mirror
        self.cache_path = cache_path


def test_apply_tuned_row_writes_validated_and_reads_back():
    mirror = _FakeMirror()
    table = _FakeTable(mirror)
    result = config_sync.apply_tuned_row(table, KEY, VALID_VALUE, note="test note")
    assert result.written is True
    assert result.problems == ()
    assert mirror.rows()[KEY] == VALID_VALUE


def test_apply_tuned_row_refuses_a_value_outside_the_bound():
    mirror = _FakeMirror()
    table = _FakeTable(mirror)
    result = config_sync.apply_tuned_row(table, KEY, HIGH + 1.0, note="test note")
    assert result.written is False
    assert result.problems
    assert mirror.rows() == {}, "an invalid row must never be written"


def test_apply_tuned_row_refuses_when_postgres_is_unreachable():
    mirror = _FakeMirror(connects=False)
    table = _FakeTable(mirror)
    result = config_sync.apply_tuned_row(table, KEY, VALID_VALUE, note="test note")
    assert result.written is False
    assert any("not" in p.lower() or "unreach" in p.lower() or "answer" in p.lower()
              for p in result.problems)


def test_apply_tuned_row_writes_the_note_column():
    mirror = _FakeMirror()
    table = _FakeTable(mirror)
    config_sync.apply_tuned_row(table, KEY, VALID_VALUE, note="shadow-auto-promote: fixture")
    (note,) = mirror.db.execute(
        "SELECT note FROM bot_config WHERE key = ?", (KEY,)).fetchone()
    assert note == "shadow-auto-promote: fixture"


def test_apply_tuned_row_updates_the_local_last_known_good_cache(tmp_path):
    cache_path = tmp_path / "config_cache.json"
    cache_path.write_text(json.dumps({"some_other_key": 1}))
    mirror = _FakeMirror()
    table = _FakeTable(mirror, cache_path=cache_path)
    result = config_sync.apply_tuned_row(table, KEY, VALID_VALUE, note="test note")
    assert result.written is True
    cached = json.loads(cache_path.read_text())
    assert cached[KEY] == VALID_VALUE
    assert cached["some_other_key"] == 1


def test_apply_tuned_row_judges_against_a_row_already_in_the_table():
    """A lone key can look fine beside the DEFAULT of its ordering partner and still break
    the order with a row already standing -- `_judge_whole_table`'s own reason to exist,
    exercised here through the public function rather than only through `--set`."""
    from tbot.config import DEFAULTS

    # single_leg_delta_min/max have a RELATIONS ordering: max must not fall below min.
    mirror = _FakeMirror(rows={"single_leg_delta_max": 0.10})
    table = _FakeTable(mirror)
    result = config_sync.apply_tuned_row(
        table, "single_leg_delta_min", 0.50, note="test note")
    assert result.written is False
    assert result.problems
    assert mirror.rows().get("single_leg_delta_min") is None
    assert DEFAULTS["single_leg_delta_max"] != 0.10   # sanity: this is really the seeded row
