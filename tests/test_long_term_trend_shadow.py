"""LONG-TERM-TREND-SHADOW (11 Nov 2026): `long_term`'s real exit function has no chart-
reading / trend exit on either side; this records the real `donchian_trend_verdict` reading
already computed every cycle for its lots, on BOTH the profit and loss side, as evidence
only, never applied.

Named after the motivating case: TSLA 395C and TSLA 400C both closed via the plain -20% stop
on 10 Nov 2026 (net -$195.13 and -$165.13) with no reversal-aware rule in play at all. These
tests hold the record straight: the row exists, upserts correctly, latches its first fire
(with a real price to compute a counterfactual) and never un-latches, and never fabricates a
latch when no sellable mark was available yet.
"""
import datetime as dt

import pytest

from tbot.paper_trading.learning.long_term_trend_shadow import (
    record_trend_shadow_reading,
    trend_shadow_rows,
)
from tbot.risk.exits import TrendVerdict
from tbot.storage.db import connect, migrate

OPENED = dt.datetime(2026, 11, 9, 14, 48, 3, tzinfo=dt.UTC)
OCC = "TSLA261127C00395000"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _verdict(*, fired=False, bar_ts=None, reason="") -> TrendVerdict:
    return TrendVerdict(fired, bar_ts=bar_ts, reason=reason)


def test_a_fresh_lot_is_recorded_on_its_first_cycle(ledger):
    now = OPENED + dt.timedelta(minutes=5)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=False, reason="only 3 bars since entry, need "
                                     "more than 10"), sellable=8.90, now=now)
    [row] = trend_shadow_rows(ledger)
    assert row["occ_symbol"] == OCC
    assert row["last_fired"] == 0
    assert row["last_reason"].startswith("only 3 bars")
    assert row["fired_at"] is None
    assert row["fired_mark"] is None
    assert row["fired_in_profit"] is None
    assert row["counterfactual_pnl_dollars"] is None
    assert row["first_seen_at"] == now.isoformat()


def test_a_later_cycle_upserts_the_same_row_not_a_second_one(ledger):
    t1 = OPENED + dt.timedelta(minutes=5)
    t2 = OPENED + dt.timedelta(minutes=10)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=False, reason="no adverse edge yet"),
        sellable=8.90, now=t1)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=False, reason="no adverse edge yet"),
        sellable=9.50, now=t2)
    rows = trend_shadow_rows(ledger)
    assert len(rows) == 1
    row = rows[0]
    assert row["first_seen_at"] == t1.isoformat(), "first_seen_at must not move on an upsert"
    assert row["last_seen_at"] == t2.isoformat()


def test_the_first_fired_cycle_with_a_sellable_mark_latches_and_computes_the_counterfactual(
        ledger):
    """The motivating case: the lot is DOWN against cost (loss side) when the trend turns."""
    bar_ts = OPENED + dt.timedelta(minutes=115)
    t2 = OPENED + dt.timedelta(minutes=120)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=True, bar_ts=bar_ts,
                                     reason="TR-DON(10) adverse edge, still holding"),
        sellable=7.05, now=t2)
    [row] = trend_shadow_rows(ledger)
    assert row["fired_at"] == t2.isoformat()
    assert row["fired_bar_ts"] == bar_ts.isoformat()
    assert row["fired_mark"] == 7.05
    assert row["fired_in_profit"] == 0, "7.05 sellable is below the 9.00 paid -- a loss"
    assert row["counterfactual_pnl_dollars"] == pytest.approx((7.05 - 9.00) * 100.0)


def test_a_fired_reading_with_no_sellable_mark_does_not_latch_yet(ledger):
    """No price means no counterfactual can be computed -- CLAUDE.md section 2, unknown is
    not zero. The latch must wait for a cycle that has both a fired verdict and a price."""
    t1 = OPENED + dt.timedelta(minutes=115)
    t2 = OPENED + dt.timedelta(minutes=120)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=True, reason="TR-DON(10) adverse edge, still "
                                     "holding"), sellable=None, now=t1)
    [row] = trend_shadow_rows(ledger)
    assert row["fired_at"] is None
    assert row["last_fired"] == 1, "the current reading still reflects this cycle's verdict"

    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=True, reason="TR-DON(10) adverse edge, still "
                                     "holding"), sellable=7.10, now=t2)
    [row] = trend_shadow_rows(ledger)
    assert row["fired_at"] == t2.isoformat(), "latches on the first cycle a price is actually available"
    assert row["fired_mark"] == 7.10


def test_a_second_fired_reading_never_overwrites_the_first_latch(ledger):
    """Mistake this guards: a lot that fires, is not actually sold (shadow-only), and the
    verdict re-arms on a later edge must not erase the FIRST counterfactual sale."""
    t1 = OPENED + dt.timedelta(minutes=120)
    t2 = OPENED + dt.timedelta(minutes=240)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=True, reason="first edge"), sellable=7.05, now=t1)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=True, reason="second, later edge"), sellable=6.00,
        now=t2)
    [row] = trend_shadow_rows(ledger)
    assert row["fired_at"] == t1.isoformat()
    assert row["fired_mark"] == 7.05
    assert row["counterfactual_pnl_dollars"] == pytest.approx((7.05 - 9.00) * 100.0)
    assert row["last_reason"] == "second, later edge", "the current reading still updates"


def test_the_verdict_recovering_updates_last_fired_without_touching_the_latch(ledger):
    t1 = OPENED + dt.timedelta(minutes=120)
    t2 = OPENED + dt.timedelta(minutes=180)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=True, reason="adverse edge, still holding"),
        sellable=7.05, now=t1)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(fired=False, reason="adverse edge, recovered"),
        sellable=8.80, now=t2)
    [row] = trend_shadow_rows(ledger)
    assert row["last_fired"] == 0
    assert row["last_reason"] == "adverse edge, recovered"
    assert row["fired_at"] == t1.isoformat(), "a prior latch survives a later recovery"
    assert row["fired_mark"] == 7.05


def test_two_lots_of_the_same_contract_are_two_rows(ledger):
    opened_2 = OPENED + dt.timedelta(days=1)
    now = opened_2 + dt.timedelta(minutes=5)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, verdict=_verdict(), sellable=8.90, now=now)
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=opened_2, venue="webull", price_paid=10.00,
        quantity=1, verdict=_verdict(), sellable=9.90, now=now)
    assert len(trend_shadow_rows(ledger)) == 2


def test_naive_now_or_opened_at_is_refused(ledger):
    now = OPENED + dt.timedelta(minutes=5)
    with pytest.raises(ValueError):
        record_trend_shadow_reading(
            ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
            quantity=1, verdict=_verdict(), sellable=8.90, now=dt.datetime(2026, 11, 9, 15, 0))
    with pytest.raises(ValueError):
        record_trend_shadow_reading(
            ledger, occ_symbol=OCC, opened_at=dt.datetime(2026, 11, 9, 14, 48),
            venue="webull", price_paid=9.00, quantity=1, verdict=_verdict(), sellable=8.90,
            now=now)
