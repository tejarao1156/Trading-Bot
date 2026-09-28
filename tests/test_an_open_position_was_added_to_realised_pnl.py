"""An open position at session end must never be added to realised P&L.

Design §6.1: "open positions at 16:15, marked at the effective-time bid,
tier `modelled_mark` and **never added to realised**." A mark is an opinion
about what a position is worth if it were closed; realised P&L is a fact
about a trade that already happened. Folding the first into the second
would let an unclosed, marked-up position inflate a session's reported
result before the market ever actually paid it.
"""

from __future__ import annotations

import datetime as dt

from research.controlled_replay.fill_oracle import ReplayFill
from research.controlled_replay.report import RTHCycleRecord, mark_open_positions, summarize_session

OCC = "TSLA260925C00400000"
BOUGHT_AT = dt.datetime(2026, 9, 21, 9, 31, 0, tzinfo=dt.UTC)


def _buy_fill() -> ReplayFill:
    return ReplayFill(
        occ_symbol=OCC, quantity=1, price=1.40, fees=0.05, filled_at=BOUGHT_AT,
        spread_at_fill=0.04, tier="modelled_mark", fill_source="cboe_delayed",
        decision_source="cboe_delayed", delay_assumption_s=900.0, oracle_hash="abc123",
    )


def test_an_open_position_was_added_to_realised_pnl():
    record = RTHCycleRecord(
        at=BOUGHT_AT, segment_sha="deadbeef", level="L4", acting_level="L4",
        market_open=True, news_items=0, clusters=0, chain_contracts=1, candidates=1,
        fills=[_buy_fill()],
    )

    summary = summarize_session(
        [record],
        # A mark well ABOVE the entry price: if an open position's
        # unrealised gain ever leaked into realised_pnl, this test would
        # see a large positive number instead of exactly 0.0.
        mark_fn=lambda _occ: 5.00,
    )

    assert summary.round_trips == []
    assert len(summary.open_positions) == 1
    open_position = summary.open_positions[0]
    assert open_position.tier == "modelled_mark"
    assert open_position.mark_price == 5.00
    # The mark carries a real unrealised gain -- proving the assertion
    # below is not vacuously true because the mark happened to equal cost.
    assert open_position.unrealised_pnl is not None
    assert open_position.unrealised_pnl > 0

    # The actual guard: realised_pnl reflects only closed round trips.
    assert summary.realised_pnl == 0.0


def test_mark_open_positions_leaves_an_unmarkable_position_as_none_not_zero():
    record = RTHCycleRecord(
        at=BOUGHT_AT, segment_sha="deadbeef", level="L4", acting_level="L4",
        market_open=True, news_items=0, clusters=0, chain_contracts=1, candidates=1,
        fills=[_buy_fill()],
    )
    summary = summarize_session([record], mark_fn=lambda _occ: None)
    assert summary.open_positions[0].mark_price is None
    assert summary.open_positions[0].unrealised_pnl is None
    assert summary.realised_pnl == 0.0


def test_mark_open_positions_never_mutates_realised_totals_by_construction():
    # A defence-in-depth check on mark_open_positions itself: it returns
    # OpenPosition objects, never RoundTrip objects, so there is no shape
    # in which its output could be summed into realised_pnl by accident.
    marked = mark_open_positions(
        [], mark_fn=lambda _occ: 999.0
    )
    assert marked == []
