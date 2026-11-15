"""`long_term` and the shadow strategies never share a prediction row (SEGREGATION Group E,
11 Nov 2026, `docs/SEGREGATION-PLAN-2026-11-11.md`, "Database table segregation").

The operator's own ask: paper trading and shadow learning in separate tables, no overlap, each
side only ever touching its own. Confirmed live on 11 Nov 2026 before this was built:
`shadow_prediction` held 664 `long_term` rows beside every shadow strategy's rows, told apart
only by the `signal` text column -- and `shadow_decision_features` (39) and
`shadow_sizing_overlay` (214) held `long_term` rows too.

What this file holds the build to:

* the one-time move (`tbot.storage.shadow.move_long_term_rows`, run by `migrate` as schema v15)
  leaves NO `signal = 'long_term'` row in any of the three shared tables, and every row that was
  there is in its own table afterwards, every column unchanged, its `id` included;
* the move is idempotent -- a second and a third `migrate` change nothing;
* every other signal's rows are untouched by it;
* after the move, the live writer sends a `long_term` candidate to `long_term_prediction` and
  every other candidate to `shadow_prediction`, never the other way round;
* the resolver still grades a `long_term` prediction, in its own table, even when its `id`
  collides with a shadow row's `id` (the two tables number independently).

Mutation-test: make `prediction_table_for` return `"shadow_prediction"` for every signal, or
drop the DELETE from `move_long_term_rows`, and this file fails.
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from tbot.data.chain import OptionQuote
from tbot.engine import CycleResult
from tbot.learning.shadow import record_forward_cycle, resolve_due
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RiskDecision
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

AT = dt.datetime(2026, 11, 9, 10, 0, tzinfo=ET)

PREDICTION_COLUMNS = (
    "id", "cycle_at", "market_date", "rank", "occ_symbol", "root", "right", "strike", "expiry",
    "dte", "entry_price", "bid", "ask", "mid", "delta", "gamma", "theta", "vega", "iv", "spot",
    "spot_source", "signal", "confidence", "hold_hours", "risk_allowed", "refusing_rule",
    "quantity", "resolve_after", "resolved", "resolution", "exit_at", "exit_price",
    "exit_source", "pnl_dollars", "pnl_pct", "recorded_at",
)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    yield c
    c.close()


def _legacy_prediction(conn: sqlite3.Connection, *, id: int, signal: str, cycle_at: str,
                       occ_symbol: str, resolved: int = 1, resolution: str | None = "WIN",
                       pnl_dollars: float | None = 12.5) -> None:
    """One row exactly as the pre-split writer left it: in `shadow_prediction`, whatever the
    signal. Written with raw SQL on purpose -- the new writer can no longer produce this."""
    conn.execute(
        f"INSERT INTO shadow_prediction ({','.join(PREDICTION_COLUMNS)}) "
        f"VALUES ({','.join('?' * len(PREDICTION_COLUMNS))})",
        (id, cycle_at, "2026-11-04", 1, occ_symbol, "TSLA", "C", 420.0, "2026-12-04", 30,
         9.05, 8.95, 9.05, 9.0, 0.41, 0.011, -0.21, 0.52, 0.55, 433.12, "webull_chain",
         signal, 0.6, 1.0, 1, None, 1, cycle_at, resolved, resolution,
         cycle_at if resolved else None, 9.4 if resolved else None,
         "snap-1" if resolved else None, pnl_dollars, 0.0387 if resolved else None,
         "2026-11-04T15:00:01+00:00"))


def _legacy_features(conn, *, signal: str, cycle_at: str, occ_symbol: str,
                     volume: float = 321.0, open_interest: float = 4567.0) -> None:
    conn.execute(
        "INSERT INTO shadow_decision_features (cycle_at, occ_symbol, signal, market_date, "
        "volume, open_interest, recorded_at) VALUES (?,?,?,?,?,?,?)",
        (cycle_at, occ_symbol, signal, "2026-11-04", volume, open_interest,
         "2026-11-04T15:00:01+00:00"))


def _legacy_sizing(conn, *, signal: str, cycle_at: str, occ_symbol: str) -> None:
    conn.execute(
        "INSERT INTO shadow_sizing_overlay (cycle_at, occ_symbol, signal, market_date, iv_used, "
        "vol_aware_quantity, basis, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
        (cycle_at, occ_symbol, signal, "2026-11-04", 0.55, 1.0, "iv_inverse_v1",
         "2026-11-04T15:00:01+00:00"))


def _rows(conn, table: str, where: str = "", params: tuple = ()) -> list[tuple]:
    return [tuple(r) for r in conn.execute(
        f"SELECT * FROM {table} {where} ORDER BY cycle_at, occ_symbol", params).fetchall()]


def _seed_the_pre_split_ledger(conn) -> None:
    """Three long_term rows (two resolved, one still pending) beside two shadow rows, plus the
    sibling annotations each one had."""
    _legacy_prediction(conn, id=1150, signal="long_term",
                       cycle_at="2026-11-04T15:00:00+00:00", occ_symbol="TSLA261204C00420000")
    _legacy_prediction(conn, id=1151, signal="opening_drive",
                       cycle_at="2026-11-04T15:00:00+00:00", occ_symbol="TSLA261106C00435000",
                       resolution="LOSS", pnl_dollars=-7.0)
    _legacy_prediction(conn, id=1300, signal="long_term",
                       cycle_at="2026-11-05T15:01:00+00:00", occ_symbol="TSLA261120P00350000",
                       resolution="LOSS", pnl_dollars=-3.25)
    _legacy_prediction(conn, id=1301, signal="opening_drive_rich_lifted",
                       cycle_at="2026-11-05T15:01:00+00:00", occ_symbol="TSLA261107C00440000")
    _legacy_prediction(conn, id=1873, signal="long_term",
                       cycle_at="2026-11-06T15:02:00+00:00", occ_symbol="TSLA261211C00400000",
                       resolved=0, resolution=None, pnl_dollars=None)
    _legacy_features(conn, signal="long_term", cycle_at="2026-11-04T15:00:00+00:00",
                     occ_symbol="TSLA261204C00420000")
    _legacy_features(conn, signal="opening_drive_confidence_refused",
                     cycle_at="2026-11-04T15:00:00+00:00", occ_symbol="TSLA261106C00435000")
    _legacy_sizing(conn, signal="long_term", cycle_at="2026-11-04T15:00:00+00:00",
                   occ_symbol="TSLA261204C00420000")
    _legacy_sizing(conn, signal="long_term", cycle_at="2026-11-05T15:01:00+00:00",
                   occ_symbol="TSLA261120P00350000")
    _legacy_sizing(conn, signal="opening_drive", cycle_at="2026-11-04T15:00:00+00:00",
                   occ_symbol="TSLA261106C00435000")


# ------------------------------------------------------------------ the one-time move


def test_no_long_term_row_is_left_in_shadow_prediction_after_the_migration(conn):
    _seed_the_pre_split_ledger(conn)
    assert conn.execute("SELECT count(*) FROM shadow_prediction "
                        "WHERE signal = 'long_term'").fetchone()[0] == 3

    migrate(conn)

    for table in ("shadow_prediction", "shadow_decision_features", "shadow_sizing_overlay"):
        left = conn.execute(f"SELECT count(*) FROM {table} WHERE signal = 'long_term'"
                            ).fetchone()[0]
        assert left == 0, f"{left} long_term row(s) still in the shared table {table}"


def test_every_long_term_row_is_in_its_own_table_unchanged_with_its_id(conn):
    _seed_the_pre_split_ledger(conn)
    before = _rows(conn, "shadow_prediction", "WHERE signal = 'long_term'")
    features_before = [r[:4] + r[-3:] for r in _rows(
        conn, "shadow_decision_features", "WHERE signal = 'long_term'")]
    sizing_before = _rows(conn, "shadow_sizing_overlay", "WHERE signal = 'long_term'")
    assert len(before) == 3 and len(features_before) == 1 and len(sizing_before) == 2

    migrate(conn)

    after = _rows(conn, "long_term_prediction")
    assert after == before, "a long_term prediction changed, or was lost, in the move"
    # Spot-checks on the fields that carry the record: id, the contract, the verdict, the P&L.
    by_id = {r[0]: r for r in after}
    assert set(by_id) == {1150, 1300, 1873}
    assert by_id[1150][4] == "TSLA261204C00420000"
    assert by_id[1300][29] == "LOSS" and by_id[1300][33] == -3.25
    assert by_id[1873][28] == 0 and by_id[1873][29] is None   # still pending, still pending
    features_after = conn.execute(
        "SELECT cycle_at, occ_symbol, signal, market_date, volume, open_interest, recorded_at "
        "FROM long_term_decision_features").fetchall()
    assert [tuple(r) for r in features_after] == features_before
    sizing_after = _rows(conn, "long_term_sizing_overlay")
    assert sizing_after == sizing_before


def test_every_other_signals_rows_are_untouched_by_the_move(conn):
    _seed_the_pre_split_ledger(conn)
    others = _rows(conn, "shadow_prediction", "WHERE signal != 'long_term'")
    other_features = _rows(conn, "shadow_decision_features", "WHERE signal != 'long_term'")
    other_sizing = _rows(conn, "shadow_sizing_overlay", "WHERE signal != 'long_term'")

    migrate(conn)

    assert _rows(conn, "shadow_prediction") == others
    assert _rows(conn, "shadow_decision_features") == other_features
    assert _rows(conn, "shadow_sizing_overlay") == other_sizing


def test_the_move_is_idempotent(conn):
    _seed_the_pre_split_ledger(conn)
    migrate(conn)
    snapshot = {t: _rows(conn, t) for t in (
        "shadow_prediction", "long_term_prediction", "shadow_decision_features",
        "long_term_decision_features", "shadow_sizing_overlay", "long_term_sizing_overlay")}

    migrate(conn)
    split = shadow_db.move_long_term_rows(conn)

    assert split.moved == 0 and split.left_behind == 0
    for table, rows in snapshot.items():
        assert _rows(conn, table) == rows, f"a second run changed {table}"


def test_the_move_reports_what_it_moved(conn):
    _seed_the_pre_split_ledger(conn)
    split = shadow_db.move_long_term_rows(conn)
    assert split.predictions == 3
    assert split.features == 1
    assert split.sizing == 2
    assert split.left_behind == 0
    assert "3" in split.describe()


def test_a_long_term_id_already_taken_in_its_own_table_is_moved_under_a_new_id(conn):
    """The two tables number independently: a long_term row the new writer already put in
    `long_term_prediction` can hold an id a straggler in `shadow_prediction` also carries (a
    blue-green overlap with the old process still writing). The straggler is still moved --
    under a fresh id -- never dropped and never left behind."""
    _legacy_prediction(conn, id=5, signal="long_term", cycle_at="2026-11-07T15:00:00+00:00",
                       occ_symbol="TSLA261218C00410000")
    shadow_db.move_long_term_rows(conn)
    assert conn.execute("SELECT occ_symbol FROM long_term_prediction WHERE id = 5"
                        ).fetchone()[0] == "TSLA261218C00410000"
    # A straggler of a DIFFERENT contract carrying the same id number.
    _legacy_prediction(conn, id=5, signal="long_term", cycle_at="2026-11-09T15:00:00+00:00",
                       occ_symbol="TSLA261218C00420000")

    split = shadow_db.move_long_term_rows(conn)

    assert split.predictions == 1 and split.left_behind == 0
    assert conn.execute("SELECT count(*) FROM shadow_prediction WHERE signal = 'long_term'"
                        ).fetchone()[0] == 0
    rows = {r[1]: r[0] for r in conn.execute("SELECT id, occ_symbol FROM long_term_prediction")}
    assert rows["TSLA261218C00410000"] == 5, "the row already there kept its id"
    assert set(rows) == {"TSLA261218C00410000", "TSLA261218C00420000"}
    assert rows["TSLA261218C00420000"] != 5


# ------------------------------------------------------------------ the live writer, after


def _quote(occ_symbol: str = "TSLA261211C00420000", expiry=dt.date(2026, 12, 11)) -> OptionQuote:
    return OptionQuote(occ_symbol=occ_symbol, root="TSLA", expiry=expiry, right="C",
                       strike=420.0, bid=9.0, ask=9.1, bid_size=10.0, ask_size=10.0, last=9.05,
                       volume=321.0, open_interest=4567.0, iv=0.5, delta=0.4, gamma=0.02,
                       theta=-0.05, vega=0.1)


def _record(conn, *candidates: tuple[OptionQuote, dict]) -> int:
    pairs = []
    for q, meta in candidates:
        intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                             limit_price=q.ask, submitted_at=AT, meta=meta)
        pairs.append((intent, RiskDecision(allowed=True, verdicts=[])))
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True, priced_candidates=pairs)
    return record_forward_cycle(conn, result, config={}, spot=430.0, spot_source="test")


def test_a_long_term_candidate_is_written_only_to_long_term_prediction(conn):
    written = _record(conn, (_quote(), {"strategy": "long_term", "carried_by": "long_term"}))
    assert written == 1
    assert conn.execute("SELECT count(*) FROM shadow_prediction").fetchone()[0] == 0
    row = conn.execute("SELECT signal, occ_symbol FROM long_term_prediction").fetchone()
    assert tuple(row) == ("long_term", "TSLA261211C00420000")
    assert conn.execute("SELECT count(*) FROM shadow_decision_features").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM shadow_sizing_overlay").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM long_term_decision_features").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM long_term_sizing_overlay").fetchone()[0] == 1


def test_every_other_candidate_is_written_only_to_shadow_prediction(conn):
    written = _record(
        conn,
        (_quote("TSLA261113C00400000", dt.date(2026, 11, 13)), {"strategy": "opening_drive"}),
        (_quote("TSLA261114C00405000", dt.date(2026, 11, 14)), {"strategy": "macd_rsi"}),
        (_quote("TSLA261115C00410000", dt.date(2026, 11, 15)), {"carried_by": "momentum"}))
    assert written == 3
    assert conn.execute("SELECT count(*) FROM long_term_prediction").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM long_term_decision_features").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM long_term_sizing_overlay").fetchone()[0] == 0
    signals = {r[0] for r in conn.execute("SELECT signal FROM shadow_prediction")}
    assert signals == {"opening_drive", "macd_rsi", "momentum"}


def test_a_long_term_and_a_shadow_candidate_on_the_same_contract_are_both_kept(conn):
    """Before the split the first strategy to claim a `(cycle_at, occ_symbol)` kept it and the
    second was silently declined. In separate tables neither can collide with the other."""
    q = _quote()
    written = _record(conn, (q, {"strategy": "opening_drive"}), (q, {"strategy": "long_term"}))
    assert written == 2
    assert conn.execute("SELECT signal FROM shadow_prediction").fetchone()[0] == "opening_drive"
    assert conn.execute("SELECT signal FROM long_term_prediction").fetchone()[0] == "long_term"


# ------------------------------------------------------------------ the resolver, after


def test_the_resolver_grades_each_row_in_its_own_table_when_their_ids_collide(conn, tmp_path):
    """`id` is AUTOINCREMENT per table, so a shadow row and a long_term row can both be id 1.
    The resolver must update the row it read, in the table it read it from -- never the other
    table's row of the same number."""
    _record(conn, (_quote("TSLA261113C00400000", dt.date(2026, 11, 13)),
                   {"strategy": "opening_drive"}))
    _record(conn, (_quote(), {"strategy": "long_term"}))
    ids = (conn.execute("SELECT id FROM shadow_prediction").fetchone()[0],
           conn.execute("SELECT id FROM long_term_prediction").fetchone()[0])
    assert ids == (1, 1), "the fixture needs the ids to collide to prove anything"

    pending = shadow_db.pending_predictions(conn, AT + dt.timedelta(days=2))
    assert sorted((p.table, p.signal) for p in pending) == [
        ("long_term_prediction", "long_term"), ("shadow_prediction", "opening_drive")]

    # No option book at all and well past the grace: both resolve UNKNOWN, each in its own table.
    summary = resolve_due(conn, str(tmp_path / "no-book"), now=AT + dt.timedelta(days=2))
    assert summary.resolved == 2
    assert tuple(conn.execute("SELECT resolved, resolution FROM shadow_prediction"
                              ).fetchone()) == (1, "UNKNOWN")
    assert tuple(conn.execute("SELECT resolved, resolution FROM long_term_prediction"
                              ).fetchone()) == (1, "UNKNOWN")


def test_resolve_prediction_refuses_a_table_that_is_not_a_prediction_table(conn):
    assert shadow_db.resolve_prediction(
        conn, 1, exit_at=AT, exit_price=None, exit_source=None, pnl_dollars=None,
        pnl_pct=None, resolution="UNKNOWN", table="fill") is False


# ------------------------------------------------------------------ a copy of the real ledger


@pytest.mark.skipif(not os.environ.get("TBOT_LIVE_DB_COPY"),
                    reason="set TBOT_LIVE_DB_COPY to a COPY of the live ledger to run this")
def test_the_move_on_a_copy_of_the_real_ledger(tmp_path):
    """Run on demand against a copy of the real ledger (never the ledger itself -- the copy is
    copied again into tmp_path): every long_term row that was in `shadow_prediction` is in
    `long_term_prediction` afterwards, every column equal, and none is left behind."""
    source = Path(os.environ["TBOT_LIVE_DB_COPY"])
    target = tmp_path / "tbot.sqlite3"
    shutil.copy2(source, target)
    for suffix in ("-wal", "-shm"):
        if Path(str(source) + suffix).exists():
            shutil.copy2(Path(str(source) + suffix), Path(str(target) + suffix))
    c = connect(target)
    try:
        has_new = c.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table' "
                            "AND name = 'long_term_prediction'").fetchone()[0]
        before = (_rows(c, "shadow_prediction", "WHERE signal = 'long_term'")
                  if not has_new else None)
        others = _rows(c, "shadow_prediction", "WHERE signal != 'long_term'")
        migrate(c)
        assert c.execute("SELECT count(*) FROM shadow_prediction WHERE signal = 'long_term'"
                         ).fetchone()[0] == 0
        assert _rows(c, "shadow_prediction") == others
        if before is not None:
            after = _rows(c, "long_term_prediction")
            assert len(after) == len(before)
            assert after == before
    finally:
        c.close()
