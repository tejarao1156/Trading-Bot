"""PAPER-5 / M-7 (P21 wave 2, 21 Nov 2026): the candidate test saw one lot of two.

The parameter-candidate test asks, for each ``long_term`` exit key a proposal names, "would this value
have sold the strategy's lot this cycle when the real rule did not?". It was handed the exit inputs
of ONE lot: the lot ``Engine._run_exits`` processed last. With two lots open the first lot was never
tested (the verdict rows that decide a promotion never saw it), and nothing said so.

Now the engine keeps every lot's inputs (``Engine.long_term_exit_snapshots``), ``Application`` builds
one context per lot (``LongTermCandidateContext.lots``) and the handler runs the exit test on each.
Three levels: the handler with hand-built lots, the application's context builder over the engine's
snapshots, and the whole ``_run_parameter_candidates`` hook.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.app import build
from tbot.data.chain import ChainSnapshot
from tbot.learning import parameter_candidates as pc
from tbot.market_calendar import ET
from tbot.paper_trading.risk.long_term_exits import decide
from tbot.storage.db import connect, migrate
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import tape
from tests.test_parameter_candidates_long_term import (
    ASOF,
    CFG,
    EXPIRY,
    NOW,
    OPENED_AT,
    _FakeSnapshot,
    _rows,
)
from tests.test_run_parameter_candidates_long_term_wiring import NOW as WIRING_NOW
from tests.test_run_parameter_candidates_long_term_wiring import (
    OPEN_RESULT,
    _insert_proposed_row,
)


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


OCC_UP = "TSLA261124C00400000"      # up 5%: no stop, real or hypothetical, sells it
OCC_DOWN = "TSLA270101C00400000"    # down 11%: a 10% stop would sell it, the shipped 20% does not


def _lot(occ: str, entry: float, bid: float, *, now: dt.datetime = NOW) -> pc.LongTermCandidateContext:
    """One lot's context, built the way ``Application`` builds it from one engine snapshot."""
    real = decide(now=now, entry_price=entry, mark=bid, sellable=bid, opened_at=OPENED_AT,
                  expiry=EXPIRY, config=CFG, next_event_date=None, printed_bid=bid, quote_age_s=5.0)
    return pc.LongTermCandidateContext(
        now=now, asof=ASOF, config=CFG, snapshot=_FakeSnapshot([]), occ_symbol=occ,
        entry_price=entry, quantity=1, mark=bid, sellable=bid, opened_at=OPENED_AT, expiry=EXPIRY,
        printed_bid=bid, quote_age_s=5.0, next_event_date=None,
        real_exit_reason=str(real.reason))


def _context_with_lots(*lots: pc.LongTermCandidateContext) -> dict:
    """The context dict ``_run_parameter_candidates`` builds: the base context is the LAST lot's (what
    the old single-lot snapshot served), and ``lots`` carries every lot."""
    import dataclasses

    base = dataclasses.replace(lots[-1], lots=tuple(lots))
    return {"long_term_context": base}


def test_the_candidate_test_read_another_lots_exit_inputs(conn):
    """The handler: the lot processed last is the one that does NOT sell; the first lot would."""
    down = _lot(OCC_DOWN, entry=9.00, bid=8.00)
    up = _lot(OCC_UP, entry=9.00, bid=9.45)
    pc._long_term_candidate_handler(
        conn, CFG, NOW, {"key": "long_term_stop_fraction", "proposed_value": 0.10},
        _context_with_lots(down, up))

    rows = _rows(conn, key="long_term_stop_fraction")
    assert [r["occ_symbol"] for r in rows] == [OCC_DOWN], (
        "the first lot was never tested: only the lot processed last reached the candidate test")
    assert rows[0]["resolution"] == "LOSS"


def test_each_lot_fired_on_its_own_inputs(conn):
    """Two lots that both would sell on the same cycle, at different prices. The table's unique key
    has no contract in it, so the second lot's row would REPLACE the first's (or, with a guard alone, be
    dropped and fire a cycle later, which loses it if the lot recovers or leaves meanwhile: review M8).
    Now both rows are written on that cycle, each with its own contract and its own loss; the second
    lot's ``cycle_at`` is one microsecond later, so the two keys differ."""
    a = _lot(OCC_UP, entry=9.00, bid=8.00)                         # -11.1%
    b = _lot(OCC_DOWN, entry=4.80, bid=4.00)                       # -16.7%
    row = {"key": "long_term_stop_fraction", "proposed_value": 0.10}
    pc._long_term_candidate_handler(conn, CFG, NOW, row, _context_with_lots(a, b))

    by_occ = {r["occ_symbol"]: r for r in _rows(conn, key="long_term_stop_fraction")}
    assert set(by_occ) == {OCC_UP, OCC_DOWN}, "the second lot's fire replaced or lost the first's"
    assert by_occ[OCC_UP]["pnl_dollars"] == pytest.approx((8.00 - 9.00) * 100.0)
    assert by_occ[OCC_DOWN]["pnl_dollars"] == pytest.approx((4.00 - 4.80) * 100.0)
    assert by_occ[OCC_UP]["entry_price"] == 9.00 and by_occ[OCC_DOWN]["entry_price"] == 4.80
    gap = (dt.datetime.fromisoformat(by_occ[OCC_DOWN]["cycle_at"])
           - dt.datetime.fromisoformat(by_occ[OCC_UP]["cycle_at"]))
    assert dt.timedelta(0) < gap <= dt.timedelta(milliseconds=1), gap

    # A later cycle fires nothing again for either lot: each has its row.
    later = NOW + dt.timedelta(minutes=1)
    pc._long_term_candidate_handler(
        conn, CFG, later, row,
        _context_with_lots(_lot(OCC_UP, 9.00, 8.00, now=later), _lot(OCC_DOWN, 4.80, 4.00, now=later)))
    assert len(_rows(conn, key="long_term_stop_fraction")) == 2, "a lot fired twice"


def test_the_second_lots_record_was_lost_when_it_recovered_before_the_deferred_cycle(conn):
    """Review M8: with the second lot's fire deferred a cycle, a lot that recovered (or was sold) in
    between had NO record. Now it is written on the cycle it fired."""
    a = _lot(OCC_UP, entry=9.00, bid=8.00)
    b = _lot(OCC_DOWN, entry=4.80, bid=4.00)
    row = {"key": "long_term_stop_fraction", "proposed_value": 0.10}
    pc._long_term_candidate_handler(conn, CFG, NOW, row, _context_with_lots(a, b))

    later = NOW + dt.timedelta(minutes=1)
    recovered = _lot(OCC_DOWN, entry=4.80, bid=5.20, now=later)        # up: no stop, real or hypothetical
    pc._long_term_candidate_handler(
        conn, CFG, later, row, _context_with_lots(_lot(OCC_UP, 9.00, 8.00, now=later), recovered))
    by_occ = {r["occ_symbol"]: r for r in _rows(conn, key="long_term_stop_fraction")}
    assert set(by_occ) == {OCC_UP, OCC_DOWN}, f"the recovered lot's record was lost: {sorted(by_occ)}"

    # The other way: the second lot LEFT the book before the next cycle. A stop of 11% sells both lots
    # (down 11.1% and 16.7%); the shipped 20% sells neither. Both rows exist from the first cycle.
    gone = {"key": "long_term_stop_fraction", "proposed_value": 0.11}
    pc._long_term_candidate_handler(conn, CFG, NOW, gone, _context_with_lots(a, b))
    pc._long_term_candidate_handler(          # the second lot left the book: only the first is held
        conn, CFG, later, gone, _context_with_lots(_lot(OCC_UP, 9.00, 8.00, now=later)))
    eleven = [r["occ_symbol"] for r in _rows(conn, key="long_term_stop_fraction")
              if r["proposed_value"] == 0.11]
    assert sorted(eleven) == sorted([OCC_UP, OCC_DOWN]), eleven


def test_more_lots_than_the_offset_range_are_skipped_and_said_not_overwritten(conn, caplog, monkeypatch):
    """The offset is bounded (a runaway loop is a stopped loop): past it a fire is skipped and said, and
    nothing already recorded is replaced."""
    monkeypatch.setattr(pc, "LOT_OFFSET_LIMIT", 2)
    lots = [_lot(f"TSLA2701{n:02d}C00400000", entry=9.00, bid=8.00) for n in range(1, 4)]
    row = {"key": "long_term_stop_fraction", "proposed_value": 0.10}
    with caplog.at_level("WARNING"):
        pc._long_term_candidate_handler(conn, CFG, NOW, row, _context_with_lots(*lots))
    kept = sorted(r["occ_symbol"] for r in _rows(conn, key="long_term_stop_fraction"))
    assert kept == sorted(lot.occ_symbol for lot in lots[:2]), kept
    assert any("is not recorded" in r.getMessage() for r in caplog.records)


def test_a_resubmitted_fire_of_the_same_lot_still_replaces_its_row(conn):
    """The idempotency the writer exists for is unchanged: the same lot, the same cycle."""
    a = _lot(OCC_UP, entry=9.00, bid=8.00)
    kw = dict(conn=conn, key="long_term_stop_fraction", proposed_value=0.10, cycle_at=NOW,
              occ_symbol=OCC_UP, direction=None, entry_price=9.00, quantity=1, status="resolved",
              resolution="LOSS", resolved_at=NOW, keep_another_lots_row=True)
    pc._long_term_record_fire(pnl_dollars=-100.0, **kw)
    pc._long_term_record_fire(pnl_dollars=-90.0, **kw)
    rows = _rows(conn, key="long_term_stop_fraction")
    assert len(rows) == 1 and rows[0]["pnl_dollars"] == -90.0
    assert a.occ_symbol == rows[0]["occ_symbol"]


def test_a_context_with_no_lots_list_behaves_as_before(conn):
    """A hand-built context (every older caller) has no ``lots``: the exit test runs on its own
    exit fields, exactly as it did."""
    one = _lot(OCC_DOWN, entry=9.00, bid=8.00)
    assert one.lots == ()
    pc._long_term_candidate_handler(
        conn, CFG, NOW, {"key": "long_term_stop_fraction", "proposed_value": 0.10},
        {"long_term_context": one})
    assert [r["occ_symbol"] for r in _rows(conn, key="long_term_stop_fraction")] == [OCC_DOWN]


def _snapshot_for(occ: str, entry: float, bid: float) -> dict:
    return {"occ_symbol": occ, "entry_price": entry, "quantity": 1, "mark": bid, "sellable": bid,
            "opened_at": WIRING_NOW - dt.timedelta(days=5), "expiry": dt.date(2026, 12, 18),
            "printed_bid": bid, "quote_age_s": 5.0, "next_event_date": None,
            "real_exit_reason": "hold"}


def test_the_applications_context_carried_every_lot(tmp_path):
    """``Application._build_long_term_candidate_context`` over two engine snapshots: one context
    per lot, each with its own inputs; the base context stays the last lot's."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        # The lots below were "opened five days ago": the same-day sale (paper default) would sell
        # both at the first fresh bid whatever the stop key says. These tests are about the keys.
        app.config["long_term_same_day_only"] = False
        app.engine.last_snapshot = ChainSnapshot(source="cboe", snapshot_ts=WIRING_NOW,
                                                 ingest_ts=WIRING_NOW, spot=400.0, quotes=[])
        app.bar_stage = tape(WIRING_NOW.date(), WIRING_NOW, 401.0)
        app.engine._long_term_exit_snapshots = {
            OCC_UP: _snapshot_for(OCC_UP, 9.00, 9.45),
            OCC_DOWN: _snapshot_for(OCC_DOWN, 4.80, 4.00)}

        ctx = app._build_long_term_candidate_context(WIRING_NOW, OPEN_RESULT)

        assert ctx is not None and len(ctx.lots) == 2
        by_occ = {lot.occ_symbol: lot for lot in ctx.lots}
        assert set(by_occ) == {OCC_UP, OCC_DOWN}
        assert (by_occ[OCC_UP].entry_price, by_occ[OCC_UP].mark) == (9.00, 9.45)
        assert (by_occ[OCC_DOWN].entry_price, by_occ[OCC_DOWN].mark) == (4.80, 4.00)
        assert ctx.occ_symbol == OCC_DOWN and ctx.entry_price == 4.80, "the base is the last lot"
        assert all(lot.snapshot is ctx.snapshot and lot.direction == ctx.direction
                   for lot in ctx.lots), "the entry side is shared, not re-derived per lot"
        assert all(lot.lots == () for lot in ctx.lots)
    finally:
        app.close()


def test_the_whole_hook_tested_the_lot_the_cycle_processed_first(tmp_path):
    """End to end through the real ``_run_parameter_candidates``: a proposed stop of 0.10 and two
    open lots, the first (in processing order) down 16.7%, the last up 5%. A row must exist for the
    first lot."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        # The lots below were "opened five days ago": the same-day sale (paper default) would sell
        # both at the first fresh bid whatever the stop key says. These tests are about the keys.
        app.config["long_term_same_day_only"] = False
        app.engine.last_snapshot = ChainSnapshot(source="cboe", snapshot_ts=WIRING_NOW,
                                                 ingest_ts=WIRING_NOW, spot=400.0, quotes=[])
        app.bar_stage = tape(WIRING_NOW.date(), WIRING_NOW, 401.0)
        app.engine._long_term_exit_snapshots = {
            OCC_DOWN: _snapshot_for(OCC_DOWN, 4.80, 4.00),
            OCC_UP: _snapshot_for(OCC_UP, 9.00, 9.45)}
        _insert_proposed_row(app.conn, strategy="long_term", key="long_term_stop_fraction",
                             proposed_value=0.10, current_value=0.20, now=WIRING_NOW)

        app._run_parameter_candidates(WIRING_NOW, OPEN_RESULT)

        rows = app.conn.execute(
            "SELECT occ_symbol, resolution FROM strategy_parameter_candidate "
            "WHERE strategy='long_term' AND key='long_term_stop_fraction'").fetchall()
        assert [(r[0], r[1]) for r in rows] == [(OCC_DOWN, "LOSS")], rows
    finally:
        app.close()


def test_the_et_clock_of_the_two_fixtures_is_one_session():
    """Guard for this file's own fixtures: the handler tests and the wiring tests use two clocks."""
    assert NOW.tzinfo is ET and WIRING_NOW.tzinfo is ET
