"""LONG-TERM-GIVEBACK-SHADOW (10 Nov 2026): `long_term`'s real exit function has no
give-back / profit-protection rung; this records the real `giveback_step` reading already
computed for its lots every cycle, as evidence only, never applied.

Named after the mistake this closes: two real calls on 9 Nov 2026 peaked at +$40/+$35 then
closed at -$110/-$100 with nothing selling them, because the reading existed but was
discarded. These tests hold the record straight: the row exists, upserts correctly, latches
its first fire and never un-latches, and never nulls out a known reading on an unreadable
cycle.
"""
import datetime as dt

import pytest

from tbot.paper_trading.learning.long_term_giveback_shadow import (
    giveback_shadow_rows,
    record_giveback_shadow_reading,
)
from tbot.risk.exits import GivebackReading
from tbot.storage.db import connect, migrate

OPENED = dt.datetime(2026, 11, 9, 14, 48, 3, tzinfo=dt.UTC)
OCC = "TSLA261127C00395000"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _reading(*, fired=False, bid=8.50, peak=9.00, armed=True) -> GivebackReading:
    return GivebackReading(fired=fired, bid=bid, previous_bid=8.60, peak_bid=peak,
                           armed=armed, eligible=True, why="", sell_at=8.25)


def test_a_fresh_lot_is_recorded_on_its_first_cycle(ledger):
    now = OPENED + dt.timedelta(minutes=5)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=_reading(fired=False, bid=8.90, peak=9.00, armed=False), now=now)
    [row] = giveback_shadow_rows(ledger)
    assert row["occ_symbol"] == OCC
    assert row["last_bid"] == 8.90
    assert row["peak_bid"] == 9.00
    assert row["armed"] == 0
    assert row["fired_at"] is None
    assert row["fired_bid"] is None
    assert row["counterfactual_pnl_dollars"] is None
    assert row["first_seen_at"] == now.isoformat()


def test_a_later_cycle_upserts_the_same_row_not_a_second_one(ledger):
    t1 = OPENED + dt.timedelta(minutes=5)
    t2 = OPENED + dt.timedelta(minutes=10)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=_reading(fired=False, bid=8.90, peak=9.00, armed=False), now=t1)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=_reading(fired=False, bid=9.50, peak=9.50, armed=False), now=t2)
    rows = giveback_shadow_rows(ledger)
    assert len(rows) == 1
    row = rows[0]
    assert row["last_bid"] == 9.50
    assert row["peak_bid"] == 9.50
    assert row["first_seen_at"] == t1.isoformat(), "first_seen_at must not move on an upsert"
    assert row["last_seen_at"] == t2.isoformat()


def test_the_first_fired_cycle_latches_and_computes_the_counterfactual_pnl(ledger):
    t1 = OPENED + dt.timedelta(minutes=5)
    t2 = OPENED + dt.timedelta(minutes=120)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=_reading(fired=False, bid=9.40, peak=9.40, armed=True), now=t1)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=_reading(fired=True, bid=9.30, peak=9.40, armed=True), now=t2)
    [row] = giveback_shadow_rows(ledger)
    assert row["fired_at"] == t2.isoformat()
    assert row["fired_bid"] == 9.30
    assert row["counterfactual_pnl_dollars"] == pytest.approx((9.30 - 9.00) * 100.0)


def test_a_second_fired_reading_never_overwrites_the_first_latch(ledger):
    """Mistake this guards: a lot that fires, is not actually sold (shadow-only), and the
    bid later climbs through the gate again must not erase the FIRST counterfactual sale."""
    t1 = OPENED + dt.timedelta(minutes=120)
    t2 = OPENED + dt.timedelta(minutes=240)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=_reading(fired=True, bid=9.30, peak=9.40, armed=True), now=t1)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=_reading(fired=True, bid=11.00, peak=11.50, armed=True), now=t2)
    [row] = giveback_shadow_rows(ledger)
    assert row["fired_at"] == t1.isoformat()
    assert row["fired_bid"] == 9.30
    assert row["counterfactual_pnl_dollars"] == pytest.approx((9.30 - 9.00) * 100.0)
    assert row["last_bid"] == 11.00, "the live reading still updates even after the latch"
    assert row["peak_bid"] == 11.50


def test_an_unreadable_cycle_does_not_null_out_the_known_bid_or_unarm_the_gate(ledger):
    t1 = OPENED + dt.timedelta(minutes=60)
    t2 = OPENED + dt.timedelta(minutes=65)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=_reading(fired=False, bid=9.40, peak=9.40, armed=True), now=t1)
    unreadable = GivebackReading(fired=None, bid=None, previous_bid=9.40, peak_bid=9.40,
                                 armed=False, eligible=True, why="bid stale")
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=unreadable, now=t2)
    [row] = giveback_shadow_rows(ledger)
    assert row["last_bid"] == 9.40, "an unreadable cycle must not blank the last known bid"
    assert row["peak_bid"] == 9.40
    assert row["armed"] == 1, "armed must not regress to false on a transient unreadable cycle"
    assert row["last_seen_at"] == t2.isoformat()


def test_two_lots_of_the_same_contract_are_two_rows(ledger):
    opened_2 = OPENED + dt.timedelta(days=1)
    now = opened_2 + dt.timedelta(minutes=5)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
        quantity=1, reading=_reading(), now=now)
    record_giveback_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=opened_2, venue="webull", price_paid=10.00,
        quantity=1, reading=_reading(), now=now)
    assert len(giveback_shadow_rows(ledger)) == 2


def test_naive_now_or_opened_at_is_refused(ledger):
    now = OPENED + dt.timedelta(minutes=5)
    with pytest.raises(ValueError):
        record_giveback_shadow_reading(
            ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=9.00,
            quantity=1, reading=_reading(), now=dt.datetime(2026, 11, 9, 15, 0))
    with pytest.raises(ValueError):
        record_giveback_shadow_reading(
            ledger, occ_symbol=OCC, opened_at=dt.datetime(2026, 11, 9, 14, 48),
            venue="webull", price_paid=9.00, quantity=1, reading=_reading(), now=now)
