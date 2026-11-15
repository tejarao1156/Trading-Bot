"""Storage for the standing VRP shadow arm (S4, 8 Nov 2026 backlog item).

``tbot.shadow_learning.storage.vrp_shadow`` opens, marks-to-market and resolves hypothetical short-premium
structures in `vrp_shadow_structure`, idempotently on the natural key `(market_date,
structure)`. Write-only infrastructure: nothing reads this table into a decision, proved
below the same way `test_shadow_sizing_overlay.py` proves it for its own table.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import pathlib

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.shadow_learning.research.vrp_shadow import StructureLeg, StructurePlan
from tbot.shadow_learning.storage.vrp_shadow import (
    load_open_structure,
    load_structures,
    open_structure,
    resolve_structure,
    update_mark,
)
from tbot.storage.db import connect, migrate

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

MARKET_DATE = "2026-11-09"
OPENED_AT = dt.datetime(2026, 11, 9, 10, 0, tzinfo=dt.UTC)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    yield c
    c.close()


def _quote(**overrides) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA261114C00400000", root="TSLA",
        expiry=dt.date(2026, 11, 14), right="C", strike=400.0,
        bid=10.0, ask=10.1, bid_size=10.0, ask_size=10.0, last=10.05,
        volume=100.0, open_interest=500.0, iv=0.45,
        delta=0.5, gamma=0.01, theta=-0.05, vega=0.1,
    )
    base.update(overrides)
    return OptionQuote(**base)


def _plan() -> StructurePlan:
    return StructurePlan(
        structure="short_straddle", expiry=dt.date(2026, 11, 14), dte=5,
        legs=(StructureLeg("TSLA261114C00400000", "C", 400.0, "SELL"),
             StructureLeg("TSLA261114P00400000", "P", 400.0, "SELL")),
        credit_received=(10.0 + 6.9) * 100.0, spot_at_open=400.0)


def _snapshot(*quotes: OptionQuote, spot: float = 400.0) -> ChainSnapshot:
    now = dt.datetime(2026, 11, 9, 15, 0, tzinfo=dt.UTC)
    return ChainSnapshot(source="test", snapshot_ts=now, ingest_ts=now, spot=spot,
                         quotes=list(quotes))


def test_the_table_exists_with_every_column_the_writer_uses(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(vrp_shadow_structure)")}
    expected = {
        "market_date", "structure", "expiry", "dte_at_open", "opened_at", "spot_at_open",
        "legs", "credit_received", "pricing_basis", "last_priced_at", "last_debit_to_close",
        "last_mtm_pnl", "resolved", "resolved_at", "resolution",
        "realized_debit_to_close", "realized_pnl", "recorded_at",
    }
    assert expected <= cols, f"missing columns: {expected - cols}"


def test_open_structure_writes_a_row_with_the_plans_own_legs_and_credit(conn):
    plan = _plan()
    assert open_structure(conn, market_date_=MARKET_DATE, plan=plan, opened_at=OPENED_AT)
    row = conn.execute(
        "SELECT * FROM vrp_shadow_structure WHERE market_date = ? AND structure = ?",
        (MARKET_DATE, "short_straddle")).fetchone()
    assert row is not None
    assert row["credit_received"] == pytest.approx(1690.0)
    assert row["resolved"] == 0
    assert row["pricing_basis"] == "bid_ask_cross_v1"


def test_open_structure_is_idempotent_and_never_overwrites_the_original_legs(conn):
    plan = _plan()
    assert open_structure(conn, market_date_=MARKET_DATE, plan=plan, opened_at=OPENED_AT)

    # A later cycle builds a DIFFERENT hypothetical plan under the SAME key (as would happen
    # if spot moved and a fresh build_structures() call picked different strikes). The
    # second open must be a pure no-op: the originally opened legs/credit must survive.
    different = dataclasses.replace(
        plan, credit_received=999.0,
        legs=(StructureLeg("TSLA261114C00410000", "C", 410.0, "SELL"),))
    later = OPENED_AT + dt.timedelta(minutes=1)
    assert open_structure(conn, market_date_=MARKET_DATE, plan=different, opened_at=later)

    row = conn.execute(
        "SELECT credit_received, opened_at FROM vrp_shadow_structure "
        "WHERE market_date = ? AND structure = ?", (MARKET_DATE, "short_straddle")).fetchone()
    assert row["credit_received"] == pytest.approx(1690.0)
    assert row["opened_at"] == OPENED_AT.isoformat()


def test_update_mark_writes_the_current_debit_and_pnl(conn):
    plan = _plan()
    open_structure(conn, market_date_=MARKET_DATE, plan=plan, opened_at=OPENED_AT)
    snap = _snapshot(
        _quote(bid=8.0, ask=8.1),
        _quote(occ_symbol="TSLA261114P00400000", right="P", strike=400.0, bid=5.0, ask=5.1,
              delta=-0.4))
    marked_at = OPENED_AT + dt.timedelta(minutes=5)
    assert update_mark(conn, market_date_=MARKET_DATE, structure="short_straddle", plan=plan,
                       snapshot=snap, priced_at=marked_at)
    row = conn.execute(
        "SELECT last_debit_to_close, last_mtm_pnl, resolved FROM vrp_shadow_structure "
        "WHERE market_date = ? AND structure = ?", (MARKET_DATE, "short_straddle")).fetchone()
    # buy back both legs at their ask: 8.1 + 5.1 = 13.2 -> $1320
    assert row["last_debit_to_close"] == pytest.approx(1320.0)
    assert row["last_mtm_pnl"] == pytest.approx(1690.0 - 1320.0)
    assert row["resolved"] == 0


def test_update_mark_writes_null_when_a_leg_is_unpriceable(conn):
    plan = _plan()
    open_structure(conn, market_date_=MARKET_DATE, plan=plan, opened_at=OPENED_AT)
    snap = _snapshot(_quote(bid=8.0, ask=8.1))   # the put leg is simply absent
    update_mark(conn, market_date_=MARKET_DATE, structure="short_straddle", plan=plan,
               snapshot=snap, priced_at=OPENED_AT + dt.timedelta(minutes=5))
    row = conn.execute(
        "SELECT last_debit_to_close, last_mtm_pnl FROM vrp_shadow_structure "
        "WHERE market_date = ? AND structure = ?", (MARKET_DATE, "short_straddle")).fetchone()
    assert row["last_debit_to_close"] is None
    assert row["last_mtm_pnl"] is None


def test_update_mark_is_a_noop_once_resolved(conn):
    plan = _plan()
    open_structure(conn, market_date_=MARKET_DATE, plan=plan, opened_at=OPENED_AT)
    flatten_snap = _snapshot(
        _quote(bid=1.0, ask=1.1),
        _quote(occ_symbol="TSLA261114P00400000", right="P", strike=400.0, bid=1.0, ask=1.1,
              delta=-0.5))
    resolve_structure(conn, market_date_=MARKET_DATE, structure="short_straddle", plan=plan,
                      snapshot=flatten_snap, resolved_at=OPENED_AT + dt.timedelta(hours=6))
    later_snap = _snapshot(
        _quote(bid=50.0, ask=50.1),
        _quote(occ_symbol="TSLA261114P00400000", right="P", strike=400.0, bid=50.0, ask=50.1,
              delta=-0.5))
    update_mark(conn, market_date_=MARKET_DATE, structure="short_straddle", plan=plan,
               snapshot=later_snap, priced_at=OPENED_AT + dt.timedelta(hours=7))
    row = conn.execute(
        "SELECT last_debit_to_close, resolved FROM vrp_shadow_structure "
        "WHERE market_date = ? AND structure = ?", (MARKET_DATE, "short_straddle")).fetchone()
    assert row["resolved"] == 1
    # the resolved snapshot's numbers (not the later, much larger ones) must survive
    assert row["last_debit_to_close"] == pytest.approx(220.0)


def test_resolve_structure_flatten_when_every_leg_is_priceable(conn):
    plan = _plan()
    open_structure(conn, market_date_=MARKET_DATE, plan=plan, opened_at=OPENED_AT)
    snap = _snapshot(
        _quote(bid=3.0, ask=3.1),
        _quote(occ_symbol="TSLA261114P00400000", right="P", strike=400.0, bid=2.0, ask=2.1,
              delta=-0.3))
    resolved_at = OPENED_AT + dt.timedelta(hours=6)
    assert resolve_structure(conn, market_date_=MARKET_DATE, structure="short_straddle",
                             plan=plan, snapshot=snap, resolved_at=resolved_at)
    row = conn.execute(
        "SELECT resolved, resolution, realized_debit_to_close, realized_pnl "
        "FROM vrp_shadow_structure WHERE market_date = ? AND structure = ?",
        (MARKET_DATE, "short_straddle")).fetchone()
    assert row["resolved"] == 1
    assert row["resolution"] == "FLATTEN"
    # buy back at the ask: 3.1 + 2.1 = 5.2 -> $520
    assert row["realized_debit_to_close"] == pytest.approx(520.0)
    assert row["realized_pnl"] == pytest.approx(1690.0 - 520.0)


def test_resolve_structure_unresolvable_when_a_leg_vanished(conn):
    plan = _plan()
    open_structure(conn, market_date_=MARKET_DATE, plan=plan, opened_at=OPENED_AT)
    snap = _snapshot(_quote(bid=3.0, ask=3.1))   # the put leg never reappeared
    resolve_structure(conn, market_date_=MARKET_DATE, structure="short_straddle", plan=plan,
                      snapshot=snap, resolved_at=OPENED_AT + dt.timedelta(hours=6))
    row = conn.execute(
        "SELECT resolution, realized_debit_to_close, realized_pnl FROM vrp_shadow_structure "
        "WHERE market_date = ? AND structure = ?", (MARKET_DATE, "short_straddle")).fetchone()
    assert row["resolution"] == "UNRESOLVABLE"
    assert row["realized_debit_to_close"] is None
    assert row["realized_pnl"] is None


def test_resolve_structure_is_idempotent_and_keeps_the_first_verdict(conn):
    plan = _plan()
    open_structure(conn, market_date_=MARKET_DATE, plan=plan, opened_at=OPENED_AT)
    first_snap = _snapshot(
        _quote(bid=3.0, ask=3.1),
        _quote(occ_symbol="TSLA261114P00400000", right="P", strike=400.0, bid=2.0, ask=2.1,
              delta=-0.3))
    resolve_structure(conn, market_date_=MARKET_DATE, structure="short_straddle", plan=plan,
                      snapshot=first_snap, resolved_at=OPENED_AT + dt.timedelta(hours=6))

    different_snap = _snapshot(
        _quote(bid=99.0, ask=99.1),
        _quote(occ_symbol="TSLA261114P00400000", right="P", strike=400.0, bid=99.0, ask=99.1,
              delta=-0.9))
    resolve_structure(conn, market_date_=MARKET_DATE, structure="short_straddle", plan=plan,
                      snapshot=different_snap, resolved_at=OPENED_AT + dt.timedelta(hours=7))

    row = conn.execute(
        "SELECT realized_debit_to_close FROM vrp_shadow_structure "
        "WHERE market_date = ? AND structure = ?", (MARKET_DATE, "short_straddle")).fetchone()
    assert row["realized_debit_to_close"] == pytest.approx(520.0)   # the FIRST verdict stands


def test_load_open_structure_returns_the_plan_while_open_and_none_once_resolved(conn):
    plan = _plan()
    open_structure(conn, market_date_=MARKET_DATE, plan=plan, opened_at=OPENED_AT)
    loaded = load_open_structure(conn, market_date_=MARKET_DATE, structure="short_straddle")
    assert loaded is not None
    assert loaded.credit_received == pytest.approx(1690.0)
    assert loaded.legs == plan.legs

    snap = _snapshot(
        _quote(bid=1.0, ask=1.1),
        _quote(occ_symbol="TSLA261114P00400000", right="P", strike=400.0, bid=1.0, ask=1.1,
              delta=-0.5))
    resolve_structure(conn, market_date_=MARKET_DATE, structure="short_straddle", plan=plan,
                      snapshot=snap, resolved_at=OPENED_AT + dt.timedelta(hours=6))
    assert load_open_structure(conn, market_date_=MARKET_DATE,
                               structure="short_straddle") is None


def test_load_open_structure_is_none_when_never_opened(conn):
    assert load_open_structure(conn, market_date_=MARKET_DATE, structure="iron_condor") is None


def test_load_structures_filters_by_market_date(conn):
    plan = _plan()
    open_structure(conn, market_date_="2026-11-09", plan=plan, opened_at=OPENED_AT)
    open_structure(conn, market_date_="2026-11-10", plan=plan,
                   opened_at=OPENED_AT + dt.timedelta(days=1))
    assert len(load_structures(conn)) == 2
    only_nine = load_structures(conn, market_date_="2026-11-09")
    assert len(only_nine) == 1
    assert next(iter(only_nine))[0] == "2026-11-09"


# ------------------------------------------------------ nothing reads this into a decision yet

NEEDLE = "vrp_shadow_structure"
WRITERS = {"src/tbot/shadow_learning/storage/vrp_shadow.py"}
"""The one module that names the table at all: the writer/reader
(``open_structure``/``update_mark``/``resolve_structure``/``load_open_structure``/
``load_structures``). ``tbot.shadow_learning.research.vrp_shadow`` is pure compute and never mentions the
table name; ``tbot.app`` calls the storage module's functions by name and never writes the
literal table name either."""

DECISION_PATH_FILES = (
    "src/tbot/engine.py", "src/tbot/risk/order.py", "src/tbot/paper_trading/compute/long_term.py",
    "src/tbot/shadow_learning/compute/opening_drive.py", "src/tbot/shadow_learning/compute/macd_rsi.py",
    "src/tbot/compute/contract_selection.py",
    "src/tbot/shadow_learning/compute/signal_desk.py", "src/tbot/compute/decision.py",
    "src/tbot/compute/money_gate.py",
)
"""None of these may mention the table, or import either new module: a reader here would mean
the hypothetical premium-selling structure had started influencing a real decision."""


def test_nothing_reads_the_vrp_shadow_table_into_a_decision_yet():
    found = set()
    for p in SRC.rglob("*.py"):
        if NEEDLE in p.read_text():
            found.add(str(p.relative_to(ROOT)))
    extra = found - WRITERS
    assert not extra, (
        f"a new reader of {NEEDLE} exists with no review: {sorted(extra)}. This table is "
        f"record-only and must never feed a real decision -- update this test deliberately "
        f"if that status ever changes.")
    for path in DECISION_PATH_FILES:
        full = ROOT / path
        if full.exists():
            text = full.read_text()
            assert NEEDLE not in text, f"{path} is a decision path and must never read {NEEDLE}"
            assert "vrp_shadow" not in text, (
                f"{path} is a decision path and must never import the VRP shadow modules")
