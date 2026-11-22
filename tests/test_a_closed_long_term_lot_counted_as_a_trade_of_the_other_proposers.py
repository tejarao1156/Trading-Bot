"""M-2 (P21 wave 2, 21 Nov 2026): a CLOSED ``long_term`` lot still counted in R16's trade count.

G2's RULES-2 (``tests/test_a_restart_counted_long_term_fills_against_r16.py``) made the boot seed
and the live path agree on dollars and on entry ORDERS. Its reviewer found the book half left over
(G2 REVIEW M3(b)): ``Engine.trades_today`` is the larger of the entry-order count and
``len(_opened_on(day))``, and ``_opened_on`` skips a position only while the ``long_term_lot`` hook
answers for it, which is for an OPEN lot (``LongTermLog.lot_side`` returns ``None`` when the
position is closed). ``Portfolio.positions`` keeps a closed position with its ``opened_at``. So after
a ``long_term`` round trip the other proposers' R16 read one more "trade" and, after a restart, the
day was marked "unmeasured" for them. Measured on the live ledger: 7 and 8 ``long_term`` entries on
19 and 20 Nov, against ``max_trades_per_day`` 15.

The fix remembers the ``(contract, opening fill instant)`` of every ``long_term`` entry the engine
charges (live: ``_record_entry``; restart: ``_seed_todays_spend`` from the ledger's
``long_term_fills`` view) and ``_opened_on`` skips those keys, open or closed. An unreadable view
seeds nothing, so closed lots are counted again: the stricter reading.
"""
from __future__ import annotations

import datetime as dt
import logging

import pytest

from tbot.app import _note_long_term
from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.order import Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import LONG_TERM
from tbot.storage.db import connect, migrate
from tests.test_a_restart_counted_long_term_fills_against_r16 import (
    DRIVE_OCC,
    EARLIER,
    LT_OCC,
    NEW_OCC,
    _order,
    _restart,
)
from tests.test_long_term_did_not_consume_the_other_proposers_counters import (
    OPEN,
    _cfg,
    _intent,
    ladder_at,
)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _live_engine(*candidates, log: LongTermLog) -> Engine:
    """The live path: ``on_order`` writes the long-term log the way ``app.build`` wires it."""
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[c.legs[0].quote for c in candidates])
    return Engine(ladder=ladder_at(OPEN), portfolio=Portfolio(starting_cash=10_000.0),
                  broker=SimulatedBroker(clock=OPEN), config=_cfg(),
                  fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                  propose=lambda *_: list(candidates), exit_rules=ExitRules(), dry_run=False,
                  marks=dict, long_term_lot=lambda pos: log.lot_side(pos) is not None,
                  on_order=lambda order: _note_long_term(log, order))


def _sell(engine: Engine, occ: str, price: float, at: dt.datetime, key: str) -> None:
    engine.portfolio.apply_fill(
        Fill(occ_symbol=occ, quantity=-1, price=price, fees=0.05, filled_at=at,
             spread_at_fill=0.04, venue="simulator"), fill_key=key)


def test_a_closed_long_term_lot_counted_as_a_trade_of_the_other_proposers():
    """Live path. A long_term entry fills and is sold: R16's count for the OTHER proposers stays 0
    (open or closed), and a drive entry beside it is exactly 1."""
    lt = _intent(LT_OCC, 410.0, 5.00, strategy=LONG_TERM)
    log = LongTermLog(path=None)
    engine = _live_engine(lt, log=log)
    result = engine.tick(OPEN)
    assert [o for o in result.orders if not (o.intent.meta or {}).get("exit")], result.errors

    assert engine.trades_today(OPEN) == 0, "an OPEN long_term lot counted (the F1 fix regressed)"
    _sell(engine, LT_OCC, 5.50, OPEN + dt.timedelta(minutes=20), "lt-sell-1")
    assert not engine.portfolio.positions[LT_OCC].is_open
    assert engine.trades_today(OPEN) == 0, (
        f"a CLOSED long_term lot counted as a trade the other proposers used: "
        f"{engine.trades_today(OPEN)}")


def test_two_closed_long_term_round_trips_left_the_other_proposers_all_their_slots():
    """The shape of 19 and 20 Nov: several long_term round trips, then a drive entry."""
    a = _intent(LT_OCC, 410.0, 5.00, strategy=LONG_TERM)
    b = _intent("TSLA260925C00420000", 420.0, 5.00, strategy=LONG_TERM)
    drive = _intent(DRIVE_OCC, 400.0, 7.00, strategy="opening_drive")
    log = LongTermLog(path=None)
    engine = _live_engine(a, b, drive, log=log)
    engine.tick(OPEN)
    _sell(engine, LT_OCC, 5.50, OPEN + dt.timedelta(minutes=20), "lt-sell-a")
    _sell(engine, "TSLA260925C00420000", 5.50, OPEN + dt.timedelta(minutes=21), "lt-sell-b")
    assert engine.trades_today(OPEN) == 1, (
        f"the two closed long_term lots counted beside the one drive fill: "
        f"{engine.trades_today(OPEN)}")


def test_control_a_closed_lot_of_another_strategy_still_counts():
    """The exclusion is long_term's only: a drive lot that has been sold is still a trade."""
    drive = _intent(DRIVE_OCC, 400.0, 7.00, strategy="opening_drive")
    log = LongTermLog(path=None)
    engine = _live_engine(drive, log=log)
    engine.tick(OPEN)
    _sell(engine, DRIVE_OCC, 7.20, OPEN + dt.timedelta(minutes=20), "drive-sell")
    assert not engine.portfolio.positions[DRIVE_OCC].is_open
    assert engine.trades_today(OPEN) == 1


def test_a_restart_counted_a_closed_long_term_lot_in_trades_today(ledger):
    """The boot path. Two same-day long_term round trips (both sold) and nothing else, then a
    restart: the other proposers read 0 trades, as the live process did (G2 REVIEW M3(b):
    ``entries_by_day: 0  trades_today: 2``)."""
    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, LT_OCC, EARLIER + dt.timedelta(minutes=20), strategy=None, price=5.50,
           side=Side.SELL, exit_reason="long_term_target")
    _order(ledger, 3, "TSLA260925C00420000", EARLIER + dt.timedelta(minutes=2),
           strategy=LONG_TERM, price=5.00)
    _order(ledger, 4, "TSLA260925C00420000", EARLIER + dt.timedelta(minutes=25), strategy=None,
           price=5.40, side=Side.SELL, exit_reason="long_term_target")

    engine = _restart(ledger)

    assert engine._entries_by_day.get(OPEN.date(), 0) == 0
    assert engine.trades_today(OPEN) == 0, (
        f"the restart counted the closed long_term lots as trades: {engine.trades_today(OPEN)}")
    assert engine.spent_today(OPEN) == 0.0


def test_a_restart_with_a_closed_long_term_lot_still_counts_the_drive_entry(ledger):
    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, LT_OCC, EARLIER + dt.timedelta(minutes=20), strategy=None, price=5.50,
           side=Side.SELL, exit_reason="long_term_target")
    _order(ledger, 3, DRIVE_OCC, EARLIER + dt.timedelta(minutes=30), strategy="opening_drive",
           price=7.00)
    engine = _restart(ledger)
    assert engine.trades_today(OPEN) == 1
    assert engine.spent_today(OPEN) == pytest.approx(700.0)


def test_a_drive_candidate_after_a_restart_with_a_closed_long_term_lot_was_refused_by_r16(
        ledger):
    """The whole path (the verifier's case): a mid-session restart, a closed long_term lot in the
    ledger, one trade a day for the OTHER proposers. The drive candidate must fill."""
    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, LT_OCC, EARLIER + dt.timedelta(minutes=20), strategy=None, price=5.50,
           side=Side.SELL, exit_reason="long_term_target")
    candidate = _intent(NEW_OCC, 395.0, 7.00, strategy="opening_drive")
    engine = _restart(
        ledger, snap_quotes=[candidate.legs[0].quote], propose=lambda *_: [candidate],
        config_overrides={"daily_trading_budget": 1000.0, "max_trades_per_day": 1})

    result = engine.tick(OPEN)

    refusals = [str(d) for d in result.decisions if not d.allowed]
    filled = [o for o in result.orders if not (o.intent.meta or {}).get("exit")]
    assert not any("R16" in text for text in refusals), refusals
    assert len(filled) == 1, (refusals, result.errors)


def test_an_unreadable_long_term_view_left_closed_lots_uncounted(ledger, caplog):
    """Unknown is not "not counted". When the ledger's ``long_term_fills`` view cannot be read the
    seed cannot name the long_term lots, so every closed lot is counted again (the stricter
    reading: R16 restrains, it never loosens) and the boot says so."""
    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, LT_OCC, EARLIER + dt.timedelta(minutes=20), strategy=None, price=5.50,
           side=Side.SELL, exit_reason="long_term_target")
    ledger.execute("DROP VIEW long_term_fills")
    ledger.commit()

    with caplog.at_level(logging.WARNING, logger="tbot"):
        engine = _restart(ledger)

    assert engine.trades_today(OPEN) == 1, "an unreadable view loosened R16's count"
    assert any("long_term" in r.getMessage() and "every fill" in r.getMessage()
               for r in caplog.records), [r.getMessage() for r in caplog.records]


def test_a_closed_long_term_lot_marked_the_day_unmeasured(ledger):
    """``_observe_day`` reads ``_opened_on``: a closed long_term lot in a replayed book made the
    day 'unmeasured' for R16's budget (spend unknown), with nothing from another strategy."""
    from tbot.storage.trades import rebuild_portfolio

    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, LT_OCC, EARLIER + dt.timedelta(minutes=20), strategy=None, price=5.50,
           side=Side.SELL, exit_reason="long_term_target")
    portfolio = rebuild_portfolio(ledger, 10_000.0)
    assert not portfolio.positions[LT_OCC].is_open
    engine = Engine(ladder=ladder_at(OPEN), portfolio=portfolio,
                    broker=SimulatedBroker(clock=OPEN), config=_cfg(),
                    fetch_news=lambda _now: [], fetch_chain=lambda _now: None,
                    propose=lambda *_: [], exit_rules=ExitRules(), dry_run=False, marks=dict)
    engine.seed_long_term_entries([(LT_OCC, EARLIER)])
    assert engine.spent_today(OPEN) == 0.0, "the day was marked unmeasured by a closed long_term lot"
    assert engine.trades_today(OPEN) == 0


def test_control_the_book_half_still_counts_a_closed_lot_of_another_strategy(ledger):
    """The book half (``_opened_on``) is the only count here: a replayed book with NO seed, so the
    entry-order count (``_entries_by_day``) is empty and cannot mask it. A closed drive lot is a
    trade, a closed long_term lot beside it is not. Skipping every closed position (too wide a
    fix) fails this; skipping none (the defect) fails the long_term half."""
    from tbot.storage.trades import rebuild_portfolio

    _order(ledger, 1, DRIVE_OCC, EARLIER, strategy="opening_drive", price=7.00)
    _order(ledger, 2, DRIVE_OCC, EARLIER + dt.timedelta(minutes=20), strategy=None, price=7.20,
           side=Side.SELL, exit_reason="target")
    _order(ledger, 3, LT_OCC, EARLIER + dt.timedelta(minutes=2), strategy=LONG_TERM, price=5.00)
    _order(ledger, 4, LT_OCC, EARLIER + dt.timedelta(minutes=25), strategy=None, price=5.50,
           side=Side.SELL, exit_reason="long_term_target")
    portfolio = rebuild_portfolio(ledger, 10_000.0)
    assert not portfolio.positions[DRIVE_OCC].is_open and not portfolio.positions[LT_OCC].is_open
    engine = Engine(ladder=ladder_at(OPEN), portfolio=portfolio,
                    broker=SimulatedBroker(clock=OPEN), config=_cfg(),
                    fetch_news=lambda _now: [], fetch_chain=lambda _now: None,
                    propose=lambda *_: [], exit_rules=ExitRules(), dry_run=False, marks=dict)
    engine.seed_long_term_entries([(LT_OCC, EARLIER + dt.timedelta(minutes=2))])
    assert engine._entries_by_day.get(OPEN.date(), 0) == 0
    assert engine.trades_today(OPEN) == 1
