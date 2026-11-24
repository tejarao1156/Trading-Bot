"""The trend shadow latches its counterfactual sale only on a bid the real ladder could sell at
(feature F7, D2; 24 Nov 2026, the brief ``docs/audit/research/long-term-shadow-one-record-per-lot-2026-11-24.md``).

The mistake these tests are named after. ``record_trend_shadow_reading`` latched the counterfactual sale
when ``verdict.fired and sellable is not None``, and ``sellable`` is the bid of whatever quote the cycle
held, with no age test. 6 of the 14 latched fires on the ledger copy of 23 Nov 2026 were on a quote older
than 30 s (240.9, 181.4, 419.9, 181.7, 63.1 and 356.2 s). On 23 Nov lot 3 latched at 10:35:05 ET on
``fired_mark`` 8.85, a bid that was 356 s old; the next fresh bid, at 10:38:06 ET, was 9.35: the row said
"fired in profit, +$25" on a number that did not describe the market (a fresh latch would have said +$75).
The give-back rung does not have the mistake: ``giveback_step`` reads ``fresh_printed_bid`` (age 30 s or less).

The engine now hands the recorder ``fresh_bid`` = ``fresh_printed_bid(sellable, printed_bid, quote_age_s, rules)``:
the lower of the sellable bid and the printed bid, ``None`` when the quote is older than 30 s, unstamped, or not
a finite positive number. A verdict that fires with no fresh bid is NOT latched; the row keeps ``last_fired`` 1 and
says so in ``last_reason``. Unknown is not a price (CLAUDE.md section 2).
"""
from __future__ import annotations

import datetime as dt
import types

import pytest

from tbot.app import Application
from tbot.data.chain import ChainSnapshot
from tbot.paper_trading.learning.long_term_trend_shadow import (
    record_trend_shadow_reading,
    trend_shadow_rows,
)
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules, TrendVerdict
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tests.test_engine_long_term_exit_snapshot import (
    OPEN,
    _falling_chart,
    bought,
    engine_for,
    snapshot_of,
)
from tests.test_risk_rules import quote

OCC = "TSLA261030C00400000"
OPENED = dt.datetime(2026, 11, 23, 15, 11, 10, tzinfo=dt.UTC)
BAR_TS = OPENED + dt.timedelta(minutes=20)
RULES = ExitRules(trend_mode="shadow")


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _fired(reason: str = "new 10-bar low against a call") -> TrendVerdict:
    return TrendVerdict(True, bar_ts=BAR_TS, reason=reason)


def _record(conn, *, now, verdict=None, sellable=None, quote_age_s=None, price_paid=8.60):
    record_trend_shadow_reading(
        conn, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=price_paid, quantity=1,
        verdict=verdict if verdict is not None else _fired(), sellable=sellable, now=now,
        quote_age_s=quote_age_s)


def _engine_with_one_lot(*, quote_age_s: float, bid: float = 10.00):
    """One ``long_term`` lot (a call, paid 12.00) under a falling chart, its only quote ``quote_age_s`` old."""
    q = quote(occ_symbol=OCC, expiry=dt.date(2026, 10, 30), strike=400.0, bid=bid, ask=bid + 0.10,
              last=bid + 0.05, delta=0.35, open_interest=500)
    # the book was stamped `quote_age_s` before this cycle read it (publisher-stamped: the age is measured)
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN - dt.timedelta(seconds=quote_age_s), ingest_ts=OPEN,
                         spot=372.80, quotes=[q], publisher_stamped=True)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, OCC, 12.00, opened)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=OCC, filled_at=opened, side="call", qty=1)
    return engine_for(pf, snap, marks=lambda: {OCC: bid + 0.05},
                      long_term_lot=lambda pos: ltlog.lot_side(pos) is not None, exit_rules=RULES,
                      fetch_bars=lambda _now: _falling_chart())


# ------------------------------------------------------------------------------ the engine side
def test_the_engine_priced_the_trend_shadow_on_a_fresh_printed_bid():
    eng = _engine_with_one_lot(quote_age_s=2.0)
    eng.tick(OPEN)
    [shadow] = eng.long_term_trend_shadows()
    assert shadow["verdict"].fired is True
    assert shadow["sellable"] == 10.00
    assert shadow["fresh_bid"] == 10.00
    assert shadow["quote_age_s"] == 2.0


def test_a_trend_shadow_fired_on_a_mark_older_than_30_seconds():
    """The 23 Nov case: the quote the cycle held was minutes old. The engine still reports the verdict and the
    mark it had (``sellable``), but there is no fresh printed bid to price a counterfactual sale on."""
    eng = _engine_with_one_lot(quote_age_s=120.0)
    eng.tick(OPEN)
    [shadow] = eng.long_term_trend_shadows()
    assert shadow["verdict"].fired is True, "the verdict is a reading of the chart, not of the quote"
    assert shadow["sellable"] == 10.00, "the mark of the cycle is still reported as it was"
    assert shadow["fresh_bid"] is None, "a bid 120 s old is not a bid the real ladder could sell at"
    assert shadow["quote_age_s"] == 120.0


def test_a_quote_exactly_at_the_freshness_bound_still_priced():
    eng = _engine_with_one_lot(quote_age_s=30.0)
    eng.tick(OPEN)
    [shadow] = eng.long_term_trend_shadows()
    assert shadow["fresh_bid"] == 10.00, "the bound is 30 s or less, the real ladder's own bound"


def test_a_lot_with_no_quote_this_cycle_was_priced_on_an_unknown_age():
    """The contract is not in the cycle's book: the age of any quote held for it is unknown, never fresh."""
    other = quote(occ_symbol="TSLA261030C00405000", expiry=dt.date(2026, 10, 30), strike=405.0,
                  bid=8.0, ask=8.1, last=8.05, delta=0.3, open_interest=500)
    pf = Portfolio(starting_cash=5000.0)
    opened = OPEN - dt.timedelta(days=5)
    bought(pf, OCC, 12.00, opened)
    ltlog = LongTermLog(path=None)
    ltlog.note_entry(opened.date(), occ=OCC, filled_at=opened, side="call", qty=1)
    eng = engine_for(pf, snapshot_of(other), marks=lambda: {OCC: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None, exit_rules=RULES,
                     fetch_bars=lambda _now: _falling_chart())
    eng.tick(OPEN)
    for shadow in eng.long_term_trend_shadows():
        assert shadow["fresh_bid"] is None
        assert shadow["quote_age_s"] is None


# --------------------------------------------------------------------- the application passes it on
def test_the_application_latched_on_the_fresh_bid_not_on_the_cycle_mark(ledger):
    snapshot = {"occ_symbol": OCC, "opened_at": OPENED, "venue": "webull", "price_paid": 8.60,
                "quantity": 1, "verdict": _fired(), "sellable": 8.85, "fresh_bid": None,
                "quote_age_s": 356.0}
    eng = types.SimpleNamespace(long_term_trend_shadows=lambda: [snapshot])
    app = types.SimpleNamespace(conn=ledger, engine=eng)
    Application._record_long_term_trend_shadow(app, OPENED + dt.timedelta(minutes=24))
    [row] = trend_shadow_rows(ledger)
    assert row["fired_at"] is None and row["fired_mark"] is None, "nothing is latched on a 356 s old mark"
    assert row["counterfactual_pnl_dollars"] is None and row["fired_in_profit"] is None
    assert row["last_fired"] == 1
    assert row["last_reason"].endswith("(quote age 356 s)"), (
        "the age the engine measured reaches the row: not 'age unknown', not another number: " + row["last_reason"])

    snapshot.update(fresh_bid=9.35, quote_age_s=3.0)
    Application._record_long_term_trend_shadow(app, OPENED + dt.timedelta(minutes=27))
    [row] = trend_shadow_rows(ledger)
    assert row["fired_mark"] == 9.35
    assert row["counterfactual_pnl_dollars"] == 75.0, "9.35 over 8.60 is +$75, not the +$25 of the old bid"
    assert "not priced" not in row["last_reason"], "a cycle priced on a fresh bid carries no note"


# ---------------------------------------------------------------------------------- the recorder
def test_a_trend_fire_on_an_unstamped_mark_was_latched(ledger):
    """No fresh bid and no age at all (an unstamped or remembered quote): unknown is not a price."""
    _record(ledger, now=BAR_TS + dt.timedelta(minutes=1), sellable=None, quote_age_s=None)
    [row] = trend_shadow_rows(ledger)
    assert row["last_fired"] == 1
    assert row["fired_at"] is None and row["fired_mark"] is None and row["fired_bar_ts"] is None
    assert row["fired_in_profit"] is None and row["counterfactual_pnl_dollars"] is None


def test_a_stale_trend_fire_said_nothing_about_being_unpriced(ledger):
    _record(ledger, now=BAR_TS + dt.timedelta(minutes=1), sellable=None, quote_age_s=356.2)
    [row] = trend_shadow_rows(ledger)
    assert row["last_reason"].startswith("new 10-bar low against a call")
    assert row["last_reason"].endswith(" | not priced this cycle: no fresh printed bid (quote age 356 s)")

    _record(ledger, now=BAR_TS + dt.timedelta(minutes=2), sellable=None, quote_age_s=None)
    [row] = trend_shadow_rows(ledger)
    assert row["last_reason"].endswith(" | not priced this cycle: no fresh printed bid (quote age unknown)")


def test_the_not_priced_note_piled_up_across_cycles(ledger):
    for minute in range(1, 5):
        _record(ledger, now=BAR_TS + dt.timedelta(minutes=minute), sellable=None, quote_age_s=100.0 + minute)
    [row] = trend_shadow_rows(ledger)
    assert row["last_reason"].count("not priced") == 1, "the reason is rewritten each cycle, never appended to"


def test_a_verdict_that_did_not_fire_got_a_not_priced_note(ledger):
    _record(ledger, now=BAR_TS + dt.timedelta(minutes=1), verdict=TrendVerdict(False, reason="no adverse edge"),
            sellable=None, quote_age_s=356.0)
    [row] = trend_shadow_rows(ledger)
    assert row["last_reason"] == "no adverse edge"
    assert row["last_fired"] == 0


def test_a_fresh_priced_fire_got_a_not_priced_note(ledger):
    _record(ledger, now=BAR_TS + dt.timedelta(minutes=1), sellable=9.35, quote_age_s=3.0)
    [row] = trend_shadow_rows(ledger)
    assert row["last_reason"] == "new 10-bar low against a call"
    assert row["fired_mark"] == 9.35


def test_the_trend_latch_waited_for_a_fresh_bid_and_then_latched_once(ledger):
    """Cycle 1: fired, mark 356 s old: no latch. Cycle 2: fired, a fresh bid 9.35: the latch, at THIS cycle's
    time. Cycle 3: fired, a fresh bid 9.80: the first latch is kept (COALESCE), the later bid is not."""
    t1, t2, t3 = (BAR_TS + dt.timedelta(minutes=m) for m in (1, 4, 5))
    _record(ledger, now=t1, sellable=None, quote_age_s=356.0)
    [row] = trend_shadow_rows(ledger)
    assert row["fired_at"] is None

    _record(ledger, now=t2, sellable=9.35, quote_age_s=2.0)
    [row] = trend_shadow_rows(ledger)
    assert row["fired_at"] == t2.isoformat()
    assert row["fired_mark"] == 9.35
    assert row["fired_in_profit"] == 1
    assert row["counterfactual_pnl_dollars"] == 75.0
    assert "not priced" not in row["last_reason"]

    _record(ledger, now=t3, sellable=9.80, quote_age_s=2.0)
    [row] = trend_shadow_rows(ledger)
    assert row["fired_at"] == t2.isoformat() and row["fired_mark"] == 9.35
    assert row["last_seen_at"] == t3.isoformat()


def test_a_verdict_that_recovered_before_a_fresh_bid_arrived_was_latched_retroactively(ledger):
    """Not retroactive: the verdict fired on a stale mark, then did not fire when a fresh bid came."""
    _record(ledger, now=BAR_TS + dt.timedelta(minutes=1), sellable=None, quote_age_s=356.0)
    _record(ledger, now=BAR_TS + dt.timedelta(minutes=4), verdict=TrendVerdict(False, reason="still holding"),
            sellable=9.35, quote_age_s=2.0)
    [row] = trend_shadow_rows(ledger)
    assert row["last_fired"] == 0 and row["fired_at"] is None and row["fired_mark"] is None


def test_the_recorder_still_takes_a_call_that_names_no_age(ledger):
    """The older call shape (no ``quote_age_s``) still records: a fired verdict with a price latches, with none it
    does not, and the note then says the age is unknown."""
    record_trend_shadow_reading(
        ledger, occ_symbol=OCC, opened_at=OPENED, venue="webull", price_paid=8.60, quantity=1,
        verdict=_fired(), sellable=9.35, now=BAR_TS)
    [row] = trend_shadow_rows(ledger)
    assert row["fired_mark"] == 9.35


def test_a_fault_pricing_the_trend_shadow_skipped_a_real_exit(monkeypatch):
    """The shadow's price is read inside the exit stage's own per-position ``try``. A fault there must be
    "no price", never a skipped sale: the lot is above its +15% target and must still be sold."""
    import tbot.engine as engine_module

    def boom(*_args, **_kwargs):
        raise TypeError("a quote field of the wrong type")

    monkeypatch.setattr(engine_module, "fresh_printed_bid", boom)
    eng = _engine_with_one_lot(quote_age_s=2.0, bid=14.00)           # paid 12.00: +16.7%, past the +15% target
    result = eng.tick(OPEN)
    assert any("long_term_target" in line for line in result.exits), result.exits
    [shadow] = eng.long_term_trend_shadows()
    assert shadow["fresh_bid"] is None and shadow["sellable"] == 14.00


def test_the_not_priced_note_after_the_latch_read_as_if_the_latch_had_failed(ledger):
    """The latch was set on a fresh bid; later the verdict still fires on a 200 s old quote. The note must say that
    THIS cycle was not priced (it said "not priced: ... the mark was 200 s old" with the latch standing), and the
    latch must stand."""
    _record(ledger, now=BAR_TS + dt.timedelta(minutes=1), sellable=9.35, quote_age_s=3.0)
    _record(ledger, now=BAR_TS + dt.timedelta(minutes=5), sellable=None, quote_age_s=200.0)
    [row] = trend_shadow_rows(ledger)
    assert row["fired_mark"] == 9.35 and row["fired_at"] == (BAR_TS + dt.timedelta(minutes=1)).isoformat()
    assert row["last_reason"].endswith("not priced this cycle: no fresh printed bid (quote age 200 s)")


def test_a_fresh_aged_quote_with_no_usable_bid_was_called_a_stale_mark(ledger):
    """No usable bid on a 4 s old quote: the note states the age as data and does not call the mark old."""
    _record(ledger, now=BAR_TS + dt.timedelta(minutes=1), sellable=None, quote_age_s=4.0)
    [row] = trend_shadow_rows(ledger)
    assert "was 4 s old" not in row["last_reason"] and "mark was" not in row["last_reason"]
    assert row["last_reason"].endswith("(quote age 4 s)")
