"""The post-mortem table: written once, definitive, off the trading path.

``trade_postmortem`` holds one row per (round trip, method version). A restart, a
retry or a book that later went missing must not duplicate it, replace a complete
answer with a degraded one, or freeze in an answer given before the book had
caught up. Numbers are real: trade #1 of 28 Sep 2026 (a TSLA put bought 09:47 ET,
sold 11:47 ET), its book rows from ``postmortem_golden_trades.json``.

**Built and not yet called (pending PM-2).** These tests prove the writer and the
reader work; nothing in ``Application`` calls them yet, and the board must not
call the feature done until PM-2 wires the stage and the page.
"""
import dataclasses
import datetime as dt
import json
import pathlib
import re
import sqlite3

import pytest

from tbot.config import load_config
from tbot.learning import postmortem as pm
from tbot.shadow_learning.compute.opening_drive import read_drive
from tbot.storage import db as dbmod
from tbot.storage import postmortem as store
from tbot.storage.db import connect, migrate
from tbot.storage.postgres import LEDGER_TABLES
from tbot.storage.roundtrips import read_round_trips
from tbot.storage.trades import record_order
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.postmortem_support import golden, later_row, when, write_book
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import order
from tests.test_exit_shadow_was_not_mirrored import FakePg, _columns_and_keys, _connected
from tests.test_opening_drive import DAY, _et, _series

UTC = dt.UTC
TRADE = golden()[0]
OCC = TRADE["occ_symbol"]
AFTER = dt.datetime(2026, 9, 29, 14, 0, tzinfo=UTC)             # the next morning: the book is complete
EXIT_AT = when(TRADE["exit_fill"]["at"])
SRC = pathlib.Path(__file__).resolve().parent.parent / "src" / "tbot"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _trade(conn, *, venue="webull", exit_venue=None, qty=1):
    """Trade #1 in the ledger: one buy order, one sell order."""
    record_order(conn, order("e1", qty=qty, price=TRADE["entry_fill"]["price"], limit=1.0,
                             venue=venue, at=when(TRADE["entry_fill"]["at"]), occ=OCC,
                             fees=TRADE["entry_fill"]["fees"], meta=TRADE["entry_meta"]))
    record_order(conn, order("x1", qty=-qty, price=TRADE["exit_fill"]["price"], limit=0.5,
                             venue=exit_venue or venue, at=EXIT_AT, occ=OCC,
                             fees=TRADE["exit_fill"]["fees"], meta=TRADE["exit_meta"]))


def _book(root, **overrides):
    """Both book rows of trade #1 and the next minute's snapshot (the book has caught up)."""
    rows = [dict(TRADE["entry_row"]), dict(TRADE["exit_row"]), later_row(TRADE["exit_row"])]
    return write_book(root, [{**r, **overrides} for r in rows])


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM trade_postmortem ORDER BY id")]


def _settle(conn, root, **kw):
    kw.setdefault("now", AFTER)
    return store.settle_postmortems(conn, parquet_dir=root, **kw)


# ------------------------------------------------------------ written once
def test_a_rerun_duplicated_the_postmortem_row(ledger, tmp_path, monkeypatch):
    _trade(ledger)
    _book(tmp_path / "pq")

    first = _settle(ledger, tmp_path / "pq")
    (original,) = _rows(ledger)
    second = _settle(ledger, tmp_path / "pq")

    assert first.inserted == 1 and first.complete == 1, first.describe()
    assert second.inserted == 0
    assert _rows(ledger) == [original], "the rerun touched the stored row"

    # The pre-read of existing keys makes the sequential rerun a no-op by itself, so
    # that half cannot tell INSERT from INSERT ... DO NOTHING. A writer that lands
    # BETWEEN the read and the insert (a second process, a restart) can: the run must
    # neither raise, nor replace the row that won, nor add a second.
    ledger.execute("DELETE FROM trade_postmortem")
    racer = {k: v for k, v in original.items() if k != "id"}
    real_answer = store._answer

    def lose_the_race(*args, **kw):
        verdict = real_answer(*args, **kw)
        store._insert_row(ledger, racer)
        return verdict

    monkeypatch.setattr(store, "_answer", lose_the_race)
    raced = _settle(ledger, tmp_path / "pq")

    assert raced.errors == 0 and raced.inserted == 0, raced.describe()
    (kept,) = _rows(ledger)
    assert kept["computed_at"] == original["computed_at"], "the row that won was replaced"
    assert kept["trip_key"] == original["trip_key"]


def test_the_insert_itself_is_idempotent_on_the_natural_key(ledger, tmp_path):
    """The pre-read of existing keys is an optimisation; the guarantee is the
    statement. Two writers racing, or a restart between read and write, insert once."""
    _trade(ledger)
    _book(tmp_path / "pq")
    _settle(ledger, tmp_path / "pq")
    (row,) = _rows(ledger)
    again = {k: v for k, v in row.items() if k != "id"}

    assert store._insert_row(ledger, again) == 0
    assert len(_rows(ledger)) == 1


def test_two_lots_of_one_order_collided_on_the_trip_key(ledger, tmp_path):
    """One buy order of 2 contracts closed by one sell of 2: two round trips with the
    SAME pair of order ids. Without the ordinal the second collided with the first
    and vanished."""
    _trade(ledger, qty=2)
    trips, _ = read_round_trips(ledger)
    assert len(trips) == 2 and trips[0].entry_order_id == trips[1].entry_order_id

    keys = pm.trip_keys(trips)

    assert keys[0].endswith("#0") and keys[1].endswith("#1") and keys[0] != keys[1]
    _book(tmp_path / "pq")
    out = _settle(ledger, tmp_path / "pq", max_trips=5)
    assert len(_rows(ledger)) == 2
    assert {r["trip_key"] for r in _rows(ledger)} == set(keys)
    assert out.errors == 0


def test_a_complete_row_was_overwritten_by_a_later_degraded_one(ledger, tmp_path):
    _trade(ledger)
    paths = _book(tmp_path / "pq")
    _settle(ledger, tmp_path / "pq")
    (good,) = _rows(ledger)
    assert good["status"] == "complete"

    # the book file goes missing, and a degraded verdict for the same trip is offered
    for p in paths:
        p.unlink()
    degraded = {k: v for k, v in good.items() if k not in ("id",)}
    degraded.update(status="unavailable", why=json.dumps(["no_recorded_book_that_day"]),
                    move_usd=None, volatility_usd=None, decay_usd=None, unexplained_usd=None,
                    computed_at="2026-09-30T00:00:00+00:00")
    assert store._insert_row(ledger, degraded) == 0
    again = _settle(ledger, tmp_path / "pq")

    (still,) = _rows(ledger)
    assert still == good, "a complete answer was replaced"
    assert again.inserted == 0


def test_the_postmortem_stored_the_legs_the_research_found(ledger, tmp_path):
    _trade(ledger)
    _book(tmp_path / "pq")

    _settle(ledger, tmp_path / "pq")

    (row,) = _rows(ledger)
    want = TRADE["expected"]
    assert row["status"] == "complete" and row["book_source"] == "webull_chain"
    assert row["venue"] == "webull" and row["strategy"] == "opening_drive"
    assert row["market_date"] == "2026-09-28"
    assert row["opened_at"] == "2026-09-28T13:47:06.578000+00:00"
    assert row["move_usd"] == pytest.approx(want["delta"], abs=1e-9)
    assert row["volatility_usd"] == pytest.approx(want["vega"], abs=1e-9)
    assert row["decay_usd"] == pytest.approx(want["theta"], abs=1e-9)
    assert row["spread_usd"] == pytest.approx(want["spread"], abs=1e-9)
    assert row["venue_fill_usd"] == pytest.approx(want["fill_vs_touch"], abs=1e-9)
    assert row["unexplained_usd"] == pytest.approx(want["greek_residual"], abs=1e-9)
    legs = sum(row[k] for k in ("move_usd", "volatility_usd", "decay_usd", "spread_usd",
                                "venue_fill_usd", "unexplained_usd"))
    assert legs - row["fees"] == pytest.approx(row["net"], abs=1e-9)
    assert round(row["net"], 2) == -8.12 and abs(row["identity_error"]) < 1e-9
    assert 0 < row["entry_gap_s"] < 120 and 0 < row["exit_gap_s"] < 120
    cond = json.loads(row["conditions_json"])
    assert cond["bar_age_s"] == 414.0 and cond["exit_reason"] == "time"
    assert cond["hold_minutes"] == pytest.approx(120.3, abs=0.05)
    assert cond["move_lag_pp"] == pytest.approx(0.179, abs=5e-4)


# ------------------------------------------------------------ the book behind the trade
def test_a_trade_with_the_book_behind_it_was_recorded_as_unexplainable(ledger, tmp_path):
    """Seconds after the sell fills, the cycle's own snapshot is not written yet.
    Writing 'unavailable' then froze in a verdict the next minute would have reversed."""
    _trade(ledger)
    rows = [dict(TRADE["entry_row"]), dict(TRADE["exit_row"])]       # nothing after the exit fill
    write_book(tmp_path / "pq", rows)
    during = EXIT_AT + dt.timedelta(seconds=40)                       # 11:48 ET: the session is open

    out = _settle(ledger, tmp_path / "pq", now=during)

    assert out.waiting == 1 and out.inserted == 0, out.describe()
    assert _rows(ledger) == [], "nothing is written for a trade the book has not caught up with"
    assert out.retry_at == during + dt.timedelta(seconds=300)     # five minutes, typed, not the constant

    write_book(tmp_path / "pq", [later_row(TRADE["exit_row"])] )
    done = _settle(ledger, tmp_path / "pq", now=during + dt.timedelta(minutes=2))
    assert done.complete == 1 and _rows(ledger)[0]["status"] == "complete"


def test_a_session_that_ended_with_no_later_book_row_waited_for_ever(ledger, tmp_path):
    _trade(ledger)
    write_book(tmp_path / "pq", [dict(TRADE["entry_row"]), dict(TRADE["exit_row"])])

    out = _settle(ledger, tmp_path / "pq", now=AFTER)

    (row,) = _rows(ledger)
    assert out.unavailable == 1 and row["status"] == "unavailable"
    assert "the book ends at" in json.loads(row["why"])[0]
    assert row["move_usd"] is None and row["unexplained_usd"] is None


def test_a_dead_book_file_stamped_a_trade_as_unexplainable_for_ever(ledger, tmp_path):
    _trade(ledger)
    paths = _book(tmp_path / "pq")
    good = paths[1].read_bytes()
    paths[1].write_bytes(good[:20])                                    # truncated on disk

    out = _settle(ledger, tmp_path / "pq")

    assert out.deferred == 1 and out.inserted == 0, out.describe()
    assert _rows(ledger) == [], "an unreadable book is not a book that says nothing"
    paths[1].write_bytes(good)
    fixed = _settle(ledger, tmp_path / "pq")
    assert fixed.complete == 1


def test_a_delayed_book_was_used_as_if_it_were_live(ledger, tmp_path):
    """Before 28 Sep the recorded books are 15-minute-delayed Cboe/Nasdaq. A delayed
    quote is not the state at a fill, and sources are never blended."""
    _trade(ledger)
    rows = [dict(TRADE["entry_row"], source="cboe_delayed"),
            dict(TRADE["exit_row"], source="nasdaq_chain"),
            later_row(dict(TRADE["exit_row"], source="nasdaq_chain"))]
    write_book(tmp_path / "pq", rows)

    out = _settle(ledger, tmp_path / "pq")

    (row,) = _rows(ledger)
    assert out.unavailable == 1 and row["status"] == "unavailable"
    assert json.loads(row["why"]) == [
        "no_webull_chain_row_at_or_before_the_fill "
        "(sources that day: cboe_delayed, nasdaq_chain)"]
    assert row["book_source"] is None and row["move_usd"] is None


def test_a_day_with_no_recorded_book_is_said_so(ledger, tmp_path):
    _trade(ledger)
    other_day = dict(TRADE["entry_row"])
    other_day.update(snapshot_ts="2026-09-16T14:00:00+00:00", quoted_at="2026-09-16T13:59:59+00:00",
                     ingest_ts="2026-09-16T14:00:01+00:00")
    write_book(tmp_path / "pq", [other_day])

    out = _settle(ledger, tmp_path / "pq")

    (row,) = _rows(ledger)
    assert out.unavailable == 1
    assert json.loads(row["why"]) == ["no_recorded_book_that_day"]


def test_a_simulated_trip_was_explained_from_a_recorded_book(ledger, tmp_path):
    """The simulator was its own counterparty: a recorded Webull book says nothing
    about its fills, even when the same contract trades the same minute."""
    _trade(ledger, venue="simulator")
    _book(tmp_path / "pq")

    out = _settle(ledger, tmp_path / "pq")

    (row,) = _rows(ledger)
    assert out.unavailable == 1 and row["status"] == "unavailable"
    assert json.loads(row["why"]) == ["tier_not_recorded"]
    assert row["move_usd"] is None and row["book_source"] is None


def test_a_venue_with_no_book_of_its_own_is_unavailable_with_that_reason(ledger, tmp_path):
    _trade(ledger, venue="ibkr")
    _book(tmp_path / "pq")

    _settle(ledger, tmp_path / "pq")

    (row,) = _rows(ledger)
    assert json.loads(row["why"]) == ["no_recorded_book_for_venue"]


def test_a_trip_that_cannot_be_explained_still_carries_the_ledgers_money(ledger, tmp_path):
    _trade(ledger, venue="simulator")
    (tmp_path / "pq").mkdir()

    _settle(ledger, tmp_path / "pq")

    (row,) = _rows(ledger)
    assert row["gross"] == pytest.approx(-8.0) and row["fees"] == pytest.approx(0.12)
    assert row["net"] == pytest.approx(-8.12)


# ------------------------------------------------------------ requirement zero
def test_the_postmortem_ran_with_its_switch_off(ledger, tmp_path):
    _trade(ledger)
    _book(tmp_path / "pq")

    out = _settle(ledger, tmp_path / "pq", enabled=False)

    assert out.inserted == 0 and "off" in out.reason
    assert _rows(ledger) == []


def test_the_postmortem_stage_blocked_the_trading_loop(ledger, tmp_path):
    """Four trips, two per call: the stage costs a bounded slice of any cycle."""
    _trade(ledger, qty=4)
    _book(tmp_path / "pq")

    sizes = [_settle(ledger, tmp_path / "pq").inserted for _ in range(4)]

    assert sizes == [2, 2, 0, 0]
    assert len(_rows(ledger)) == 4


def test_a_waiting_trip_at_the_head_of_the_list_starved_every_trip_behind_it(ledger, tmp_path):
    """Trips the book cannot answer yet are looked at and left, and they write nothing,
    so the inserted cap never stops the loop. Only the examined bound does: five
    waiting trips and ``max_trips=1`` look at exactly three (1 x MAX_EXAMINED_FACTOR),
    not all five and not fewer."""
    _trade(ledger, qty=5)
    write_book(tmp_path / "pq", [dict(TRADE["entry_row"]), dict(TRADE["exit_row"])])
    during = EXIT_AT + dt.timedelta(seconds=40)           # the book has not caught up

    out = _settle(ledger, tmp_path / "pq", now=during, max_trips=1)

    assert (out.examined, out.waiting, out.inserted) == (3, 3, 0), out.describe()
    wide = _settle(ledger, tmp_path / "pq", now=during, max_trips=2)
    assert (wide.examined, wide.waiting) == (5, 5), "the bound scales with max_trips"
    assert _rows(ledger) == []


def test_a_naive_now_raised_into_the_cycle(ledger, tmp_path):
    _trade(ledger)
    _book(tmp_path / "pq")

    out = _settle(ledger, tmp_path / "pq", now=dt.datetime(2026, 9, 29, 10, 0))

    assert out.errors == 1 and out.inserted == 0
    assert _rows(ledger) == []


def test_a_missing_book_directory_wrote_unavailable_rows_for_a_disk_that_was_unplugged(ledger, tmp_path):
    _trade(ledger)

    out = _settle(ledger, tmp_path / "does-not-exist")

    assert out.inserted == 0 and "no recorded option book" in out.reason
    assert _rows(ledger) == []


def test_the_ledger_that_could_not_be_read_wrote_nothing(tmp_path, caplog):
    """An unreadable ledger is reported as that, by the guard on ``read_round_trips``
    returning None. Without the guard the next line indexes None, the wrapper's
    catch-all swallows the TypeError, and the run reports 'the settlement raised' and
    one error: a different, worse answer (a raise the cycle had to absorb, and a
    reason that points at the log instead of the ledger)."""
    conn = sqlite3.connect(":memory:")           # no tables at all
    root = tmp_path / "pq"
    root.mkdir()

    out = store.settle_postmortems(conn, parquet_dir=root, now=AFTER)

    assert out.reason == "the trade ledger could not be read", out.describe()
    assert out.errors == 0 and out.inserted == 0 and out.examined == 0
    assert not [r for r in caplog.records if r.levelname == "ERROR"], "an exception was logged"


def _shifted_trade(conn, root, *, exit_at: dt.datetime, with_later_row: bool):
    """Trade #1 moved in time so its exit fills at ``exit_at`` (aware); the book holds
    the entry row and the exit row, plus the next minute's snapshot when asked."""
    delta = exit_at - EXIT_AT

    def mvrow(row):
        return {**row, **{k: (when(row[k]) + delta).isoformat()
                          for k in ("snapshot_ts", "quoted_at", "ingest_ts")}}

    record_order(conn, order("e1", qty=1, price=TRADE["entry_fill"]["price"], limit=1.0,
                             venue="webull", at=when(TRADE["entry_fill"]["at"]) + delta, occ=OCC,
                             fees=TRADE["entry_fill"]["fees"], meta=TRADE["entry_meta"]))
    record_order(conn, order("x1", qty=-1, price=TRADE["exit_fill"]["price"], limit=0.5,
                             venue="webull", at=exit_at, occ=OCC,
                             fees=TRADE["exit_fill"]["fees"], meta=TRADE["exit_meta"]))
    rows = [mvrow(TRADE["entry_row"]), mvrow(TRADE["exit_row"])]
    if with_later_row:
        rows.append(later_row(rows[1]))
    write_book(root, rows)


@pytest.fixture()
def cadence():
    """Declare a loop cadence for one test and put the old one back."""
    previous = dbmod.cycle_seconds()
    yield dbmod.declare_cycle_seconds
    dbmod.declare_cycle_seconds(previous)


def test_the_writer_handed_the_pure_module_a_gap_ceiling_that_ignored_the_cadence(
        ledger, tmp_path, cadence):
    """The touch ceiling is TOUCH_GAP_CYCLES x the declared cycle length, not a literal
    and not infinity. Trade #1's quotes sit 14.2 s (entry) and 11.2 s (exit) before
    their fills: a ceiling just under that must refuse the trip, one just over must
    explain it. A ceiling of 'never' or of three cycles explains both."""
    _trade(ledger)
    _book(tmp_path / "pq")

    cadence(14.0 / store.TOUCH_GAP_CYCLES)
    refused = _settle(ledger, tmp_path / "pq")

    (row,) = _rows(ledger)
    assert refused.unavailable == 1 and row["status"] == "unavailable", refused.describe()
    assert "ceiling" in json.loads(row["why"])[0]
    assert row["move_usd"] is None

    ledger.execute("DELETE FROM trade_postmortem")
    cadence(14.5 / store.TOUCH_GAP_CYCLES)
    allowed = _settle(ledger, tmp_path / "pq")

    assert allowed.complete == 1, allowed.describe()
    assert _rows(ledger)[0]["status"] == "complete"


CLOSE_UTC = dt.datetime(2026, 9, 28, 20, 0, tzinfo=UTC)                # 16:00 ET, a full session


def test_a_trade_closed_at_the_bell_waited_until_tomorrow_for_a_book_that_was_over(
        ledger, tmp_path):
    """Sold at 15:59 ET, the recorder has no later minute to write: once the session
    is over (the close plus the recorder's last cycle) the answer is 'unavailable',
    written today. Before that margin it still waits for the book."""
    _shifted_trade(ledger, tmp_path / "pq", exit_at=CLOSE_UTC - dt.timedelta(seconds=30),
                   with_later_row=False)
    bell = CLOSE_UTC + dt.timedelta(seconds=30)                        # 16:00:30 ET, inside the margin

    inside = _settle(ledger, tmp_path / "pq", now=bell)

    assert inside.waiting == 1 and inside.inserted == 0, inside.describe()
    assert _rows(ledger) == []

    margin = store.SESSION_OVER_MARGIN_CYCLES * dbmod.cycle_seconds()
    over = _settle(ledger, tmp_path / "pq", now=CLOSE_UTC + dt.timedelta(seconds=margin + 1))

    (row,) = _rows(ledger)
    assert over.unavailable == 1 and over.waiting == 0, over.describe()
    assert row["status"] == "unavailable" and "the book ends at" in json.loads(row["why"])[0]
    assert row["market_date"] == "2026-09-28"


def test_a_row_of_another_method_version_hid_the_trip_from_the_current_one(ledger, tmp_path):
    """The 'already have' set is per method version. A trip explained under an older
    method still needs its row under the current one; without the version in the
    filter it never gets it."""
    _trade(ledger)
    _book(tmp_path / "pq")
    _settle(ledger, tmp_path / "pq")
    ledger.execute("UPDATE trade_postmortem SET method_version = 'pm0'")

    out = _settle(ledger, tmp_path / "pq")

    assert out.inserted == 1 and out.complete == 1, out.describe()
    assert sorted(r["method_version"] for r in _rows(ledger)) == ["pm0", pm.METHOD_VERSION]


# ------------------------------------------------------------ the reader
def test_a_failed_read_of_the_postmortems_was_returned_as_none_computed(ledger, tmp_path):
    bare = sqlite3.connect(":memory:")           # the table does not exist
    assert store.read_postmortems(bare) is None, "a failure is not an empty table"

    assert store.read_postmortems(ledger) == {}, "read, and nothing computed yet"


def test_the_reader_returns_each_trip_by_its_own_key(ledger, tmp_path):
    _trade(ledger, qty=2)
    _book(tmp_path / "pq")
    _settle(ledger, tmp_path / "pq", max_trips=5)
    trips, _ = read_round_trips(ledger)
    keys = pm.trip_keys(trips)

    everything = store.read_postmortems(ledger)
    one = store.read_postmortems(ledger, [keys[1]])
    none = store.read_postmortems(ledger, ["nothing>nothing#0"])

    assert set(everything) == set(keys) and set(one) == {keys[1]} and none == {}
    row = everything[keys[0]]
    assert row["why"] == [] and row["conditions"]["bar_age_s"] == 414.0
    assert "conditions_json" not in row


def test_the_reader_only_serves_the_current_method_version(ledger, tmp_path):
    _trade(ledger)
    _book(tmp_path / "pq")
    _settle(ledger, tmp_path / "pq")
    ledger.execute("UPDATE trade_postmortem SET method_version = 'pm0'")

    assert store.read_postmortems(ledger) == {}


# ------------------------------------------------------------ the table and the mirror
def test_the_trade_postmortem_table_needed_a_migration(tmp_path):
    """A new table is CREATE TABLE IF NOT EXISTS: no migration, no version bump."""
    assert dbmod.SCHEMA_VERSION >= 9      # EA-2 added v10 for a column; this table needed none
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    migrate(conn)                                 # runs the whole file at every start
    cols = {r[1] for r in conn.execute("PRAGMA table_info(trade_postmortem)")}
    assert {"trip_key", "method_version", "status", "why", "book_source", "conditions_json",
            "move_usd", "volatility_usd", "decay_usd", "spread_usd", "venue_fill_usd",
            "unexplained_usd", "identity_error"} <= cols
    indexes = {r[1] for r in conn.execute("PRAGMA index_list(trade_postmortem)")}
    assert "ix_trade_postmortem_day" in indexes
    conn.close()


def test_the_trade_postmortem_was_not_mirrored(ledger, tmp_path):
    """Its inputs are on one Mac's disk, so the derived rows cannot be rebuilt if it is lost."""
    spec = next((s for s in LEDGER_TABLES if s.table == "trade_postmortem"), None)
    assert spec is not None, "trade_postmortem is not in LEDGER_TABLES"
    assert spec.key == "id"
    assert not spec.rewritten, "a row is final: it is never rewritten, so never re-swept"

    _trade(ledger)
    _book(tmp_path / "pq")
    _settle(ledger, tmp_path / "pq")
    pg = FakePg(_columns_and_keys())
    mirror = _connected(tmp_path, pg)

    assert mirror.mirror_local(ledger) > 0
    (row,) = pg.inserted["trade_postmortem"]
    assert row["trip_key"].endswith("#0") and row["status"] == "complete"
    assert row["method_version"] == "pm1"


def test_a_fresh_ledger_reusing_id_one_overwrote_the_old_mirrors_postmortem():
    from tbot.storage.postgres import _IDENTITY

    assert _IDENTITY["trade_postmortem"] == ("trip_key", "method_version")


def test_the_schema_file_declares_the_unique_key_the_insert_conflicts_on():
    sql = (SRC / "storage" / "schema.sql").read_text()
    block = re.search(r"CREATE TABLE IF NOT EXISTS trade_postmortem \((.*?)\n\);", sql, re.S).group(1)
    assert "UNIQUE (trip_key, method_version)" in block


ADVISORY_READERS = {pathlib.Path("llm/daily_review_inputs.py")}
"""`ReviewInputsDoor.closed_trades` (COUNCIL-DISCUSSION, 9 Nov 2026) reads `trade_postmortem`
to give the daily-review discussion a closed trade's own dollar legs to discuss -- the
same non-decision guarantee every other advisory reader in this package already has
(mirrors `tests/test_shadow_decision_features.py`'s own `ADVISORY_READERS`, same file,
same reasoning): the reading only ever reaches a free-text, logged-only model reply
(`tbot.llm.daily_review_discussion`), never a settings row or a decision input -- proven
by `tests/test_daily_review_discussion_cannot_reach_the_live_desk.py`'s AST import-closure
check rather than by this docstring alone."""


# ------------------------------------------------------------ display only
def test_nothing_in_the_trading_path_reads_the_postmortem():
    """The post-mortem is a description of a closed trade. If an engine, a risk rule,
    the proposer or the learning loop ever reads it, this fails and the change has
    to be argued for rather than arrived at (the dashboard may; the bot may not).
    `ADVISORY_READERS` is the one deliberate, reviewed exception -- update it deliberately
    when a new one lands, don't let it drift in unreviewed."""
    trading_path = ("engine.py", "risk", "paper_trading/risk", "compute", "shadow_learning/compute", "paper_trading/compute", "agents", "broker", "data", "llm", "learning", "shadow_learning/learning",
                    "paper_trading/learning")
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC)
        if not str(rel).startswith(trading_path):
            continue
        if rel == pathlib.Path("learning/postmortem.py") or rel in ADVISORY_READERS:
            continue
        text = path.read_text().lower()
        for name in ("trade_postmortem", "postmortem"):
            if name in text:
                offenders.append(f"{rel} mentions {name}")
    assert offenders == [], offenders


def test_the_pure_module_imports_no_io():
    import ast
    tree = ast.parse((SRC / "learning" / "postmortem.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not {m for m in imported if m.split(".")[0] in {"sqlite3", "requests", "httpx", "socket",
                                                          "urllib", "pandas", "pyarrow", "os", "pathlib"}}
    assert not {m for m in imported if m.startswith(("tbot.storage", "tbot.shadow_learning.storage", "tbot.paper_trading.storage"))
                       or m.startswith("tbot.broker")}


def test_the_postmortem_imports_no_order_path():
    for rel in ("learning/postmortem.py", "storage/postmortem.py"):
        text = (SRC / rel).read_text()
        assert "webull.trade" not in text and "TradeClient" not in text
        assert not re.search(r"^\s*(from|import)\s+tbot\.broker", text, re.M), rel


# ------------------------------------------------------------ the bar age the page will show
def test_the_bar_age_is_still_in_the_headline_the_drive_writes():
    """The drive's structured meta does not carry the bar age; the headline does. If
    the producer's sentence changes, the post-mortem silently loses the one number
    that explains a stale entry."""
    config = load_config({}) | {"opening_drive_max_fires_per_day": 1, "opening_drive_end_min": 28.0}
    series = _series(DAY, open_px=400.0, last_px=402.0, last_at=dt.time(9, 40))   # 6 minutes old at 09:46

    plain = read_drive(now=_et(DAY, 9, 46), series=series, config=config)
    named = read_drive(now=_et(DAY, 9, 46), series=series, config=config, source="webull")

    assert plain.fires and named.fires
    assert pm.bar_age_s_from_headline(plain.why) == pytest.approx(360.0)
    assert pm.bar_age_s_from_headline(named.why) == pytest.approx(360.0)
    assert "minutes old" in named.why and "webull" in named.why
    assert plain.bar_age_s == pytest.approx(360.0)


def test_the_postmortem_row_dataclass_matches_what_the_writer_stores():
    fields = {f.name for f in dataclasses.fields(pm.PostMortem)}
    assert {"move_usd", "volatility_usd", "decay_usd", "spread_usd", "venue_fill_usd",
            "unexplained_usd", "identity_error", "entry_quoted_at", "exit_quoted_at",
            "book_source"} <= fields
