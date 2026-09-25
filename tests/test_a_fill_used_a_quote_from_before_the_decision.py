"""A fill must never fall back to a quote the decision could already see.

Design §5 rule 1: "Deciding uses only data visible at `at`. Filling uses the
market after `at`, which only data recorded later can show." F19 names the
exact defect this guards: the exits-only tool this harness replaces "decided
on effective time" -- it filled against the same clock the decision itself
used, which is the one thing rule 1 forbids.

If no recorded key is ever effective after the decision instant, the correct
answer is "no market to fill against" (rule 6), never a quiet fallback to
whatever was last visible.
"""
from __future__ import annotations

import datetime as dt

from research.controlled_replay.fill_oracle import (
    FillOracle,
    FillOracleConfig,
    FillStatus,
    ReplayLeg,
    ReplayOrder,
    ReplayQuote,
    Side,
)

OCC = "TSLA260925C00400000"
AT = dt.datetime(2026, 9, 21, 14, 30, 0, tzinfo=dt.UTC)


def test_a_fill_used_a_quote_from_before_the_decision():
    # The only row on the book is from before `at` -- a tempting, cheap fill
    # if the search ever falls back to "the nearest key, whichever side".
    before = ReplayQuote(
        occ_symbol=OCC, source="cboe_delayed",
        ingest_ts=AT - dt.timedelta(seconds=120), data_age_s=0.0,
        bid=0.98, ask=1.00, bid_size=50, ask_size=50,
    )
    order = ReplayOrder(
        order_id="o1",
        legs=[ReplayLeg(occ_symbol=OCC, side=Side.BUY, ratio=1)],
        quantity=1, limit_price=2.00, decided_at=AT,
    )
    oracle = FillOracle(FillOracleConfig())

    decision = oracle.decide(order, {OCC: [before]})

    assert decision.status is FillStatus.CANCELLED
    assert decision.reason == "no_market_at_fill"
    assert decision.fills == []
