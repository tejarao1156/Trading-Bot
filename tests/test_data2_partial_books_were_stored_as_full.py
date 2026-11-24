"""DATA-2 (gap hunt, 20 Nov 2026; built 21 Nov): a pre-open or after-close book is a partial book, and it
was stored in ``chain_summary``, ``gex_levels`` and the option book as if it were the whole chain.

THE MISTAKE. On 19 Nov the four ``chain_summary`` rows after the close (``snapshot_ts`` 21:00:00.062 to
.073Z, recorded 02:15, 06:11, 06:41 and 12:29 the next day) held 441, 470, 427 and 428 contracts against
1,082 at 15:59:59, and a put/call open-interest ratio of 0.48, 1.49, 0.40 and 1.48 against 0.71 to 0.77 in
the last minutes of the session. The 20 Nov pre-market rows (07:30 to 09:16) swung 0.30 to 1.45. Nothing on
a row said which part of the day it was read in or how much of the chain it held, so a reader that takes
the last row of a date (the pre-market call, the review's closing spot, the gex summary) cannot tell a
closed-market partial book from the session's last.

THE FIX (record only). ``session_phase`` (pre | session | post | closed, from the exchange calendar, at the
instant the bot received the book) and ``book_scope`` (full | partial, from the builder's own selected and
held symbols) are stored beside every ``chain_summary`` and ``gex_levels`` row and at the end of every option
book row. NULL means unknown: a source that never says its scope, and every row written before v23. Never
``full`` by default. No decision reads either column.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import pathlib
import re

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import tbot.storage.history as history_module
from tbot.data.chain import ChainSnapshot
from tbot.storage.db import connect, migrate
from tbot.storage.history import _chain_summary_row, record_snapshot
from tbot.storage.option_book import (
    SCHEMA,
    OptionBookRecorder,
    band_rows,
    column_coverage,
    load_option_book,
)
from tests.test_option_book import _quote, _snap
from tests.test_webull_chain_priority_band import HOT_DAYS, WARM_DAYS, _world

PHASE_COLS = ("session_phase", "book_scope")
SMALL_HOT = (1, 2)
SMALL_WARM = (25,)
SMALL_STRIKES = range(90, 111)

UTC = dt.UTC
PRE_MARKET = dt.datetime(2026, 9, 24, 11, 29, tzinfo=UTC)       # 07:29 ET; the read lands at 07:30
SESSION = dt.datetime(2026, 9, 24, 13, 59, tzinfo=UTC)          # 09:59 ET; the read lands at 10:00
AFTER_CLOSE = dt.datetime(2026, 9, 24, 20, 59, tzinfo=UTC)      # 16:59 ET; the read lands at 17:00


def _asof(snap: ChainSnapshot) -> dt.date:
    from tbot.compute.timeto import market_date
    return market_date(snap.ingest_ts)


def _ledger(tmp_path):
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    return conn


def _read_at(tmp_path, sub, when, **world_kw):
    w = _world(tmp_path, sub, **world_kw)
    w.state["t"] = when
    snap = w.read()
    assert snap is not None
    return w, snap


def _stored(conn, table):
    return [dict(r) for r in conn.execute(f"SELECT * FROM {table}")]


# ============================================================ the builder says how much of the chain it holds
def test_a_partial_book_was_called_full_by_the_builder(tmp_path):
    """The first read of a cold builder asks the hot band and ONE 120-symbol warm slice of a warm tier of
    several hundred: most of what it selected is not in the book."""
    _, snap = _read_at(tmp_path, "cold", PRE_MARKET)
    assert snap.book_scope == "partial"


def test_a_book_holding_every_selected_contract_was_called_partial(tmp_path):
    """A small chain whose whole warm tier fits in one read: every contract the builder selected is in the
    book, so the scope is full. (The control for the test above: a builder that says 'partial' for
    everything would pass that one.)"""
    _, snap = _read_at(tmp_path, "small", SESSION, days=SMALL_HOT + SMALL_WARM, strikes=SMALL_STRIKES)
    assert snap.book_scope == "full"


def test_a_lost_warm_batch_left_the_scope_full(tmp_path):
    """The same small chain with its warm answers lost (a read timeout): the warm tier was selected and
    none of it is held, so the book is partial; the next read that gets the answers is full again. The
    scope is read off what the book holds, not off what was asked."""
    w = _world(tmp_path, "lossy", days=SMALL_HOT + SMALL_WARM, strikes=SMALL_STRIKES, lose_every=1)
    w.state["t"] = SESSION
    first = w.read()
    assert first is not None and first.book_scope == "partial"
    w.reader.lose_every = 0
    second = w.read()
    assert second is not None and second.book_scope == "full"
    # a copy carried from the cache counts as held: a third read that asks nothing new stays full
    third = w.read()
    assert third is not None and third.book_scope == "full"


def test_the_scope_changed_something_else_in_the_snapshot(tmp_path, monkeypatch):
    """The live chain path runs every cycle, so the old and the new snapshot must be equal field by
    field: two identical worlds, one with the scope computation switched off (as the code before this
    build), differ in ``book_scope`` and in nothing else, quotes included."""
    import tbot.data.webull_chain as wc

    _, new = _read_at(tmp_path, "new", SESSION, days=SMALL_HOT + SMALL_WARM, strikes=SMALL_STRIKES)
    monkeypatch.setattr(wc, "_book_scope", lambda selected, held: None)
    _, old = _read_at(tmp_path, "old", SESSION, days=SMALL_HOT + SMALL_WARM, strikes=SMALL_STRIKES)
    assert old.book_scope is None and new.book_scope == "full"
    assert dataclasses.replace(new, book_scope=None) == old
    assert len(new.quotes) == len(old.quotes) > 0


def test_a_source_that_never_says_was_given_a_scope():
    """Cboe, Nasdaq, Yahoo and every replay build a snapshot with no scope: it stays None (unknown)."""
    assert _snap([_quote()]).book_scope is None


# ============================================================ the phase comes from the calendar, at ingest
def test_the_phase_was_read_from_the_vendor_stamp_and_not_from_the_reading(tmp_path):
    """A book read at 21:15 ET carries a vendor stamp of 16:00:00 (the 19 Nov rows). The phase is the
    reading's, not the last trade's."""
    snap = _snap([_quote()], snapshot_ts=dt.datetime(2026, 11, 19, 21, 0, 0, 62_000, tzinfo=UTC),
                 ingest_ts=dt.datetime(2026, 11, 20, 2, 15, tzinfo=UTC))
    assert snap.session_phase == "closed"
    just_after = dataclasses.replace(snap, ingest_ts=dt.datetime(2026, 11, 19, 21, 0, 1, tzinfo=UTC))
    assert just_after.session_phase == "post"
    # the vendor stamp (16:00:00.062 ET, 'post') is not what the word is read from
    assert dataclasses.replace(snap, snapshot_ts=snap.ingest_ts).session_phase == "closed"


# ============================================================ chain_summary and gex_levels
def test_a_partial_premarket_book_was_stored_like_a_full_one(tmp_path):
    """Through the real builder and the real recorder: a pre-market partial book and an in-session full
    book each carry their own words in both history tables."""
    conn = _ledger(tmp_path)
    _, pre = _read_at(tmp_path, "pre", PRE_MARKET)
    _, full = _read_at(tmp_path, "full", SESSION, days=SMALL_HOT + SMALL_WARM, strikes=SMALL_STRIKES)
    assert record_snapshot(conn, pre, _asof(pre))
    assert record_snapshot(conn, full, _asof(full))

    by_key = {r["snapshot_ts"]: r for r in _stored(conn, "chain_summary")}
    p, f = by_key[pre.snapshot_ts.isoformat()], by_key[full.snapshot_ts.isoformat()]
    assert (p["session_phase"], p["book_scope"]) == ("pre", "partial")
    assert (f["session_phase"], f["book_scope"]) == ("session", "full")
    gex = {r["snapshot_ts"]: r for r in _stored(conn, "gex_levels")}
    assert (gex[pre.snapshot_ts.isoformat()]["session_phase"],
            gex[pre.snapshot_ts.isoformat()]["book_scope"]) == ("pre", "partial")
    assert (gex[full.snapshot_ts.isoformat()]["session_phase"],
            gex[full.snapshot_ts.isoformat()]["book_scope"]) == ("session", "full")


def test_an_unknown_scope_was_stored_as_full(tmp_path):
    """A source that never says is NULL in both history tables, and its phase is still the calendar's."""
    conn = _ledger(tmp_path)
    snap = _snap([_quote()])                      # Cboe-shaped, 13:50 UTC on 3 Sep = 09:50 ET
    assert record_snapshot(conn, snap, _asof(snap))
    [row] = _stored(conn, "chain_summary")
    [gex] = _stored(conn, "gex_levels")
    for r in (row, gex):
        assert r["book_scope"] is None, "a source that never says its scope was stored with one"
        assert r["session_phase"] == "session"


def test_a_book_the_calendar_could_not_place_was_stored_as_a_session_book(tmp_path, monkeypatch):
    """The phase is derived inside the row that is about to be written. A calendar that cannot answer
    makes it NULL; it must neither skip the row nor invent a word."""
    import tbot.data.session_phase as sp

    def boom(year):
        raise RuntimeError("no calendar")
    monkeypatch.setattr(sp, "_extended_schedule", boom)
    conn = _ledger(tmp_path)
    snap = _snap([_quote()])
    assert record_snapshot(conn, snap, _asof(snap)) is True, "an unknown phase dropped the history row"
    [row] = _stored(conn, "chain_summary")
    assert row["session_phase"] is None


def test_the_old_columns_of_a_history_row_moved(tmp_path):
    """The two new values are appended: every earlier position of the row tuple is what it was."""
    snap = _snap([_quote()])
    row = _chain_summary_row(snap, None)
    assert len(row) == 14
    assert row[2] == "cboe_delayed" and row[3] == 372.805 and row[4] == 1 and row[5] == 1
    assert row[8] == int(snap.data_age_s) and row[9] == int(snap.age_is_measured)
    assert row[12:] == ("session", None)


def test_an_upsert_of_the_same_snapshot_did_not_refresh_the_scope(tmp_path):
    """The key is the snapshot's own; recording it again (a retry, a restart) refreshes every column,
    these two included, and never makes a second row."""
    conn = _ledger(tmp_path)
    snap = _snap([_quote()])
    assert record_snapshot(conn, snap, _asof(snap))
    assert record_snapshot(conn, dataclasses.replace(snap, book_scope="partial"), _asof(snap))
    rows = _stored(conn, "chain_summary")
    assert len(rows) == 1 and rows[0]["book_scope"] == "partial"
    gex = _stored(conn, "gex_levels")
    assert len(gex) == 1 and gex[0]["book_scope"] == "partial", "the GEX upsert kept the first scope"


# ============================================================ the option book
def test_the_option_book_rows_carry_the_phase_and_scope_of_their_snapshot(tmp_path):
    _, snap = _read_at(tmp_path, "ob", PRE_MARKET)
    rows = band_rows(snap, _asof(snap), min_abs_delta=0.0, max_abs_delta=1.0, max_dte=400)
    assert rows
    assert {r["session_phase"] for r in rows} == {"pre"}
    assert {r["book_scope"] for r in rows} == {"partial"}

    recorder = OptionBookRecorder(root=tmp_path / "book", compact_every=1000)
    assert recorder.record(snap, _asof(snap)) > 0
    frame = load_option_book(tmp_path / "book")
    assert set(frame["session_phase"]) == {"pre"} and set(frame["book_scope"]) == {"partial"}


def test_the_option_book_stored_an_unknown_scope_as_full(tmp_path):
    rows = band_rows(_snap([_quote()]), dt.date(2026, 9, 3))
    assert len(rows) == 1
    assert rows[0]["book_scope"] is None
    assert rows[0]["session_phase"] == "session"


def test_the_new_columns_come_last_in_the_option_book_schema():
    """Appended, never inserted: a positional reader and every older file keep their meaning."""
    names = list(SCHEMA.names)
    assert names.index("session_phase") == names.index("carried") + 1
    assert names.index("book_scope") == names.index("session_phase") + 1
    assert SCHEMA.field("session_phase").type == pa.string()
    assert SCHEMA.field("book_scope").type == pa.string()


def test_an_old_option_book_file_read_back_without_the_new_columns(tmp_path):
    """A file written before v23 has neither column: it reads back with both, all NULL, and the coverage
    count says 0, so nobody concludes from a unified schema that the column is absent from the tree."""
    root = tmp_path / "book"
    recorder = OptionBookRecorder(root=root, compact_every=1000)
    old_snap = _snap([_quote()])
    assert recorder.record(old_snap, dt.date(2026, 9, 3)) == 1
    [path] = sorted(root.rglob("*.parquet"))
    table = pq.read_table(path)
    pq.write_table(table.drop_columns(list(PHASE_COLS)), path)       # what a v22 file is
    assert not set(PHASE_COLS) & set(pq.read_schema(path).names)

    frame = load_option_book(root)
    assert len(frame) == 1
    assert frame["session_phase"].isna().all() and frame["book_scope"].isna().all()
    cov = column_coverage(root, "session_phase")
    assert cov.present == 0 and cov.carried == 0 and cov.rows == 1

    # and a new file beside the old one: both read, the old one unknown
    _, new = _read_at(tmp_path, "new", SESSION, days=SMALL_HOT + SMALL_WARM, strikes=SMALL_STRIKES)
    assert recorder.record(new, _asof(new)) > 0
    mixed = load_option_book(root)
    assert mixed["book_scope"].isna().sum() == 1
    assert set(mixed["book_scope"].dropna()) == {"full"}


def test_a_compaction_of_old_and_new_parts_lost_the_new_columns(tmp_path):
    """Compaction reads every part with ``schema=SCHEMA``: old parts gain the columns as NULL and new
    parts keep their words."""
    root = tmp_path / "book"
    recorder = OptionBookRecorder(root=root, compact_every=2)
    day = dt.date(2026, 9, 3)
    snap1 = _snap([_quote()])
    assert recorder.record(snap1, day) == 1
    [old_path] = sorted(root.rglob("*.parquet"))
    pq.write_table(pq.read_table(old_path).drop_columns(list(PHASE_COLS)), old_path)
    snap2 = dataclasses.replace(
        _snap([_quote()]), snapshot_ts=snap1.snapshot_ts + dt.timedelta(minutes=1),
        ingest_ts=snap1.ingest_ts + dt.timedelta(minutes=1), book_scope="partial")
    assert recorder.record(snap2, day) == 1
    frame = load_option_book(root)
    assert len(frame) == 2
    assert sorted(frame["book_scope"].fillna("NULL")) == ["NULL", "partial"]


# ============================================================ the readers of "the last row of a date"
SRC = pathlib.Path(__file__).resolve().parent.parent / "src" / "tbot"
TABLES = re.compile(r"\b(chain_summary|gex_levels)\b")

# Every module that names ``chain_summary`` or ``gex_levels`` in code (a string that is not a docstring),
# classified once, by hand, with the evidence. ``names_phase`` False is a KNOWN GAP of a record-only wave:
# DATA-2 stores the words and changes no reader. A reader moves out of the gap list by reading
# ``session_phase`` (this test then requires its source to say so); a module that is not listed fails.
INVENTORY: dict[str, tuple[str, bool, str]] = {
    "app.py": ("reader", False,
               "_measured_chain_gap_s: in-session rows chosen by session_for(...).contains on snapshot_ts; "
               "a calendar window, not session_phase"),
    "llm/jev_inputs.py": ("reader", False,
                          "spots(): the chain's spot readings inside a caller's [since, until] window"),
    "llm/daily_review_inputs.py": ("reader", False,
                                   "earliest and latest chain_summary rows RECORDED inside the regular "
                                   "session window; price_action reads min/max of spot over the day"),
    "llm/gex_greeks_summary.py": ("reader", False,
                                  "the gex_levels row nearest before a moment, within a lookback"),
    "storage/premarket_call.py": ("reader", False,
                                  "gex_candidates(): the newest gex_levels rows of one source, newest "
                                  "first -- the last row before 09:25 is a pre-market partial book"),
    "storage/chain_iv_history.py": ("reader", False,
                                    "LONG-TERM-ENTRY-RECORD (24 Nov 2026): the atm_iv of the row NEAREST one in-session "
                                    "clock (within 5 minutes) of each earlier Eastern date, to rank today's value; neither the "
                                    "first nor the last row of a date, and an in-session clock reaches an in-session row"),
    "storage/history.py": ("writer", True, "record_snapshot writes both columns"),
    "storage/db.py": ("migration", True, "adds the columns (v23)"),
    "storage/postgres.py": ("mirror", False, "copies rows by column name; reads no date"),
}
"""module path under ``src/tbot`` -> (role, names the phase, what it does). A role of ``reader`` that
takes the first or last row of a date is the thing DATA-2 exists for."""


def _code_strings(tree: ast.AST):
    docstring_ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str):
            docstring_ids.add(id(node.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and id(node) not in docstring_ids:
            yield node


def _modules_naming_the_tables() -> dict[str, str]:
    found: dict[str, str] = {}
    for path in sorted(SRC.rglob("*.py")):
        source = path.read_text()
        if not TABLES.search(source):
            continue
        tree = ast.parse(source)
        if any(TABLES.search(node.value) for node in _code_strings(tree)):
            found[str(path.relative_to(SRC))] = source
    return found


def test_a_reader_of_the_last_row_of_a_date_named_no_phase():
    """The guard. Every module that reads or writes ``chain_summary`` or ``gex_levels`` is classified in
    :data:`INVENTORY`. A new one fails the build until somebody decides whether it takes the first or last
    row of a date (and, if it does, whether it reads ``session_phase``). A module listed as naming the
    phase must say so in its source, and a gap that has closed must be taken off the list: the list only
    shrinks."""
    found = _modules_naming_the_tables()
    unlisted = sorted(set(found) - set(INVENTORY))
    assert not unlisted, (
        f"{unlisted} name chain_summary or gex_levels in code and are not in the DATA-2 reader inventory "
        "(tests/test_data2_partial_books_were_stored_as_full.py): say whether they take the first or "
        "last row of a date and whether they name the phase")
    gone = sorted(set(INVENTORY) - set(found))
    assert not gone, f"{gone} no longer name the tables: take them off the inventory"
    for module, (role, names_phase, why) in INVENTORY.items():
        says = "session_phase" in found[module]
        assert says == names_phase, (
            f"{module} ({role}: {why}): the inventory says names_phase={names_phase} but its source "
            f"{'does' if says else 'does not'} mention session_phase")


def test_the_history_writer_is_where_the_columns_are_written():
    """The writer names both columns in both inserts (so a refactor that drops one is a red test, not a
    silent NULL)."""
    for sql in (history_module._CHAIN_SUMMARY_SQL, history_module._GEX_SQL):
        for col in PHASE_COLS:
            assert col in sql
            assert f"{col}=excluded.{col}" in sql


@pytest.mark.parametrize("days, strikes, expected", [
    (HOT_DAYS + WARM_DAYS, range(40, 161), "partial"),
    (SMALL_HOT + SMALL_WARM, SMALL_STRIKES, "full"),
])
def test_the_scope_is_a_property_of_the_book_not_of_the_hour(tmp_path, days, strikes, expected):
    """The same hour, two chains: the word follows what the book holds."""
    _, snap = _read_at(tmp_path, "hour", SESSION, days=days, strikes=strikes)
    assert snap.book_scope == expected and snap.session_phase == "session"
