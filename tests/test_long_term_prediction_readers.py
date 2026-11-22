"""Every reader that reads `long_term`'s own prediction rows BY NAME follows them into
`long_term_prediction` (SEGREGATION Group E, 11 Nov 2026).

After the split, `shadow_prediction` holds no `long_term` row. A reader still pointed only at
that table would not raise -- it would report `long_term` as having done nothing: an empty
funnel to the daily review, no candidates to Jev, zero trades to the promotion gate and the
parameter tuner. "Found nothing" and "looked in the wrong table" must never read the same, so
each reader that names `long_term` is held here to the table its rows now live in, and every
other strategy's reader is held to `shadow_prediction`.

Mutation-test: point any one of these readers back at `shadow_prediction` for `long_term`
and its test fails.
"""
from __future__ import annotations

import datetime as dt

import pytest
from _entry_order_support import record_entry_order

from tbot.learning import tier_promotion
from tbot.llm import daily_review_inputs, jev_trade_inputs, param_council_inputs
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

DAY = dt.date(2026, 11, 4)
OPENED = dt.datetime(2026, 11, 4, 15, 0, tzinfo=dt.UTC)


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    c = connect(path)
    migrate(c)
    yield c, path
    c.close()


def _resolved(conn, *, signal: str, occ: str, minute: int, pnl: float = 25.0,
              allowed: bool = True) -> None:
    at = OPENED + dt.timedelta(minutes=minute)
    assert shadow_db.record_resolved_shadow_prediction(
        conn, cycle_at=at, market_date=DAY, rank=1, occ_symbol=occ, root="TSLA", right="C",
        strike=420.0, expiry=dt.date(2026, 12, 4), dte=30, entry_price=9.05, bid=8.95,
        ask=9.05, mid=9.0, delta=0.4, gamma=0.01, theta=-0.2, vega=0.5, iv=0.55, spot=433.0,
        spot_source="test", signal=signal, confidence=0.6, hold_hours=1.0,
        risk_allowed=allowed, refusing_rule=None if allowed else "R6", quantity=1,
        resolve_after=at + dt.timedelta(hours=1), exit_at=at + dt.timedelta(hours=1),
        exit_price=9.30, exit_source="snap", pnl_dollars=pnl, pnl_pct=pnl / 905.0,
        resolution="WIN" if pnl > 0 else "LOSS")
    if signal == "long_term" and allowed:
        record_entry_order(conn, occ=occ, at=at)    # LEARN-3: a filled entry order makes it a trade


def _seed(conn) -> None:
    _resolved(conn, signal="long_term", occ="TSLA261204C00420000", minute=0)
    _resolved(conn, signal="long_term", occ="TSLA261204C00425000", minute=1, pnl=-10.0)
    _resolved(conn, signal="long_term", occ="TSLA261204C00430000", minute=2, allowed=False)
    _resolved(conn, signal="opening_drive", occ="TSLA261106C00435000", minute=0)
    assert conn.execute("SELECT count(*) FROM shadow_prediction WHERE signal = 'long_term'"
                        ).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM long_term_prediction").fetchone()[0] == 3


def test_the_storage_layer_routes_every_signal_to_exactly_one_table():
    assert shadow_db.prediction_table_for("long_term") == "long_term_prediction"
    for signal in ("opening_drive", "macd_rsi", "strategy_space", "momentum", "mean_reversion",
                   "opening_drive_rich_lifted", "opening_drive_confidence_refused", "", None):
        assert shadow_db.prediction_table_for(signal) == "shadow_prediction", signal


def test_the_routing_literal_is_the_proposers_own_name():
    """`tbot.storage.shadow` spells `"long_term"` itself rather than importing
    `tbot.paper_trading.compute.long_term` -- that import would put the live proposer into the import
    closure of every shadow-learning module that reads this storage (and
    `test_shadow_auto_promotion_cannot_reach_long_term` forbids exactly that)."""
    from tbot.paper_trading.compute.long_term import LONG_TERM

    assert shadow_db.LONG_TERM_SIGNAL == LONG_TERM


def test_the_promotion_gate_and_the_tuner_read_long_term_from_its_own_table(ledger):
    conn, _ = ledger
    _seed(conn)
    rows = tier_promotion.strategy_outcomes_since_version(conn, "long_term")
    assert sorted(r.occ_symbol for r in rows) == ["TSLA261204C00420000", "TSLA261204C00425000"]
    assert all(r.table == "long_term_prediction" for r in rows)
    snap = tier_promotion.compute_eligibility(conn, "long_term", now=OPENED + dt.timedelta(days=1))
    assert (snap.trades, snap.wins, snap.losses) == (2, 1, 1)
    od = tier_promotion.strategy_outcomes_since_version(conn, "opening_drive")
    assert [r.occ_symbol for r in od] == ["TSLA261106C00435000"]


def test_jev_reads_long_term_candidates_from_its_own_table(ledger):
    conn, path = ledger
    _seed(conn)
    assert jev_trade_inputs.LONG_TERM_TABLE == shadow_db.LONG_TERM_PREDICTION_TABLE
    out = jev_trade_inputs.JevTradeDoor(path).candidates(as_of=OPENED + dt.timedelta(days=1))
    assert not isinstance(out, jev_trade_inputs.Unreadable), out
    assert sorted((r.strategy, r.occ_symbol) for r in out) == [
        ("long_term", "TSLA261204C00420000"), ("long_term", "TSLA261204C00425000"),
        ("long_term", "TSLA261204C00430000"), ("opening_drive", "TSLA261106C00435000")]


def test_jev_still_reads_a_ledger_that_has_no_long_term_table_yet(tmp_path):
    """A store opened before the migration ran: the shadow table is read as before, and the
    missing long_term table is not an error."""
    import sqlite3

    path = tmp_path / "old.sqlite3"
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE shadow_prediction (cycle_at TEXT, rank INTEGER, occ_symbol TEXT, "
              "right TEXT, dte INTEGER, signal TEXT, confidence REAL, strike REAL, spot REAL)")
    c.execute("INSERT INTO shadow_prediction VALUES (?,?,?,?,?,?,?,?,?)",
              (OPENED.isoformat(), 1, "TSLA261106C00435000", "C", 2, "opening_drive", 0.5,
               435.0, 433.0))
    c.commit()
    c.close()
    out = jev_trade_inputs.JevTradeDoor(path).candidates(as_of=OPENED + dt.timedelta(days=1))
    assert [r.strategy for r in out] == ["opening_drive"]


def test_the_daily_review_reads_long_terms_funnel_and_fires_from_its_own_table(ledger):
    conn, path = ledger
    _seed(conn)
    assert (daily_review_inputs.FUNNEL_SIGNAL_TABLES["long_term"]
            == shadow_db.LONG_TERM_PREDICTION_TABLE)
    for strategy in ("opening_drive", "macd_rsi"):
        assert (daily_review_inputs.FUNNEL_SIGNAL_TABLES[strategy]
                == shadow_db.SHADOW_PREDICTION_TABLE)
    door = daily_review_inputs.ReviewInputsDoor(path)
    funnel = door.funnel(DAY, "long_term")
    assert (funnel.candidates_seen, funnel.risk_passed, funnel.top_refusing_rule) == (3, 2, "R6")
    fires = door.shadow_fires(DAY, "long_term")
    assert sorted(f.occ_symbol for f in fires) == [
        "TSLA261204C00420000", "TSLA261204C00425000", "TSLA261204C00430000"]
    od = door.funnel(DAY, "opening_drive")
    assert (od.candidates_seen, od.risk_passed) == (1, 1)


def test_the_parameter_council_counts_long_terms_days_from_its_own_table(ledger):
    conn, path = ledger
    _seed(conn)
    assert param_council_inputs.LONG_TERM_SHADOW_TABLE == shadow_db.LONG_TERM_PREDICTION_TABLE
    door = param_council_inputs.ProposalDoor(path)
    rows = door._shadow_rows_by_strategy({"long_term", "opening_drive"})
    assert len(rows["long_term"]) == 2          # resolved AND risk-allowed only
    assert len(rows["opening_drive"]) == 1


def test_the_parameter_council_says_unread_not_zero_without_the_long_term_table(tmp_path):
    """A ledger not yet migrated has no `long_term_prediction`: `long_term` is ABSENT from the
    answer (unknown), never an empty list (a measured zero), and the shadow strategies are
    still read."""
    import sqlite3

    path = tmp_path / "old.sqlite3"
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE shadow_prediction (signal TEXT, resolved INTEGER, "
              "risk_allowed INTEGER, cycle_at TEXT, market_date TEXT)")
    c.execute("INSERT INTO shadow_prediction VALUES ('opening_drive', 1, 1, ?, '2026-11-04')",
              (OPENED.isoformat(),))
    c.commit()
    c.close()
    rows = param_council_inputs.ProposalDoor(path)._shadow_rows_by_strategy(
        {"long_term", "opening_drive"})
    assert "long_term" not in rows
    assert len(rows["opening_drive"]) == 1


def test_the_all_trades_view_reads_long_term_from_its_own_table(ledger):
    """The all-trades view (item 17, 18 Nov 2026) reads `long_term`'s what-ifs from
    `long_term_prediction` and every other strategy from `shadow_prediction`. Pointed at the shared
    table alone it would show `long_term` as having done nothing: "looked in the wrong table"."""
    import sqlite3

    from tbot.web import trades_view

    conn, path = ledger
    _seed(conn)
    ro = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    try:
        out = trades_view.build(ro, [], now=OPENED + dt.timedelta(hours=6), days=1,
                                stale_cycles=3, config={})
    finally:
        ro.close()
    blocks = {s["name"]: s["kinds"] for s in out["days"][0]["strategies"]}
    lt = blocks["long_term"]["what_if"]
    assert sorted(r["contract"] for r in lt["rows"]) == [
        "TSLA261204C00420000", "TSLA261204C00425000", "TSLA261204C00430000"]
    assert {r["source_table"] for r in lt["rows"]} == {"long_term_prediction"}
    od = blocks["opening_drive"]["shadow"]
    assert [r["contract"] for r in od["rows"]] == ["TSLA261106C00435000"]
    assert {r["source_table"] for r in od["rows"]} == {"shadow_prediction"}
    sources = {(s["table"], s["kind"]): s for s in out["sources"]}
    assert sources[("long_term_prediction", "what_if")]["rows_read"] == 3
