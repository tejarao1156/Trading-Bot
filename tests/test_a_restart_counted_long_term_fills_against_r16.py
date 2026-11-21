"""RULES-2: after a restart ``_seed_todays_spend`` counted ``long_term`` fills against R16.

The live path keeps them out. ``Engine._record_entry`` returns before it charges anything
when ``order.intent.meta["strategy"] == "long_term"``: a ``long_term`` fill consumes neither
the day's trade count nor the day's dollar budget that every OTHER proposer's R16 reads
(CLAUDE.md section 4, LONG-TERM and F1). The boot seed read every buy fill of the Eastern day
from the ledger, whatever order it came from. So after any restart on a day with a
``long_term`` buy, the opening drive and MACD/RSI saw a budget and a trade count that the live
process would never have shown them: a mid-session restart on 18 Nov (and every one after a
``long_term`` fill) cost the other proposers the premium of a strategy that has its own cap
(R20) and its own envelope (R21).

The seed reads the ledger's own ``long_term_fills`` view, as ``_seed_r7_exempt_friction`` does
for R7, and leaves those orders out. A read of the view that fails seeds the old, stricter
number (every fill counted) and says so: unknown is not "not long_term".

Every test below drives the real boot path: orders written by ``record_order`` (the live
writer), the book replayed by ``rebuild_portfolio``, the count and spend seeded by
``_seed_todays_spend``, the long-term lots recovered by ``LongTermLog.seed_from_ledger``, and
the answer read from a real ``Engine`` -- directly (``trades_today``, ``spent_today``) and
through a whole ``tick`` of an ``opening_drive`` candidate under R16.
"""

from __future__ import annotations

import datetime as dt
import logging

import pytest

from tbot.app import _seed_todays_spend
from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import LONG_TERM
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio, record_order
from tests.test_long_term_did_not_consume_the_other_proposers_counters import (
    OPEN,
    _cfg,
    _intent,
    ladder_at,
)
from tests.test_risk_rules import quote

LT_OCC = "TSLA260925C00410000"
DRIVE_OCC = "TSLA260925C00400000"
NEW_OCC = "TSLA260925C00395000"
EARLIER = OPEN - dt.timedelta(hours=1)          # 10:00 Eastern, the same market date as OPEN


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _order(conn, n: int, occ: str, at: dt.datetime, *, strategy: str | None, price: float,
           side: Side = Side.BUY, qty: int = 1, exit_reason: str | None = None) -> None:
    """One filled order and its fill, through the writer the live path uses."""
    sign = 1 if side is Side.BUY else -1
    meta: dict | None = None
    if strategy is not None:
        meta = {"strategy": strategy}
    if exit_reason is not None:
        meta = {"exit": True, "reason": exit_reason}
    intent = OrderIntent(legs=[Leg(quote=quote(occ_symbol=occ), side=side)], quantity=qty,
                         limit_price=price, submitted_at=at, meta=meta)
    record_order(conn, PlacedOrder(
        order_id=f"order-{n}", idempotency_key=f"{side.value}|{n}|{occ}",
        status=OrderStatus.FILLED, intent=intent, submitted_at=at, venue="simulator",
        fills=[Fill(occ_symbol=occ, quantity=sign * qty, price=price, fees=0.05, filled_at=at,
                    spread_at_fill=0.04, venue="simulator")]))


def _restart(conn, *, snap_quotes=(), propose=None, config_overrides=None) -> Engine:
    """What ``build`` does at boot: replay the book, recover the long-term lots, seed the day.

    The engine is the real one, wired as ``build`` wires it for the two hooks that matter here
    (``long_term_lot`` and ``on_order``) and with a candidate producer of the test's choosing.
    """
    portfolio = rebuild_portfolio(conn, 10_000.0)
    ltlog = LongTermLog(path=None)
    ltlog.seed_from_ledger(conn, strategy=LONG_TERM)
    # The held lots are quoted and marked, as they are live: an unpriceable lot makes the ladder forbid
    # opening (L1), and that would refuse the candidate for a reason that is not R16.
    held = [_intent(occ, strike, price, strategy=None).legs[0].quote
            for occ, strike, price in ((LT_OCC, 410.0, 5.00), (DRIVE_OCC, 400.0, 7.00))
            if occ in portfolio.positions and portfolio.positions[occ].is_open]
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[*snap_quotes, *held])
    config = {**_cfg(), **(config_overrides or {})}
    engine = Engine(
        ladder=ladder_at(OPEN), portfolio=portfolio, broker=SimulatedBroker(clock=OPEN),
        config=config, fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
        propose=propose or (lambda *_: []), exit_rules=ExitRules(), dry_run=False,
        marks=lambda: {q.occ_symbol: q.mid for q in held},
        long_term_lot=lambda pos: ltlog.lot_side(pos) is not None)
    _seed_todays_spend(engine, conn, now=OPEN)
    return engine


def test_a_restart_counted_long_term_fills_against_r16(ledger):
    """One ``long_term`` buy ($500) and one ``opening_drive`` buy ($700) before the restart:
    the other proposers' counters read ONE trade and $700, exactly what the live process
    held, not two trades and $1,200."""
    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, DRIVE_OCC, EARLIER + dt.timedelta(minutes=5), strategy="opening_drive",
           price=7.00)

    engine = _restart(ledger)

    assert engine.trades_today(OPEN) == 1, (
        f"the restart counted the long_term entry as a trade R16 limits: {engine.trades_today(OPEN)}")
    assert engine.spent_today(OPEN) == pytest.approx(700.0), (
        f"the restart counted the long_term premium against R16's budget: {engine.spent_today(OPEN)}")


def test_the_live_process_and_the_restarted_one_agree_on_a_long_term_day(ledger):
    """The same orders through the live path (``_record_entry``) and through the boot seed give
    the same two numbers. This is the property the item exists for, stated once."""
    drive = _intent(DRIVE_OCC, 400.0, 7.00, strategy="opening_drive")
    lt = _intent(LT_OCC, 410.0, 5.00, strategy=LONG_TERM)
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[drive.legs[0].quote, lt.legs[0].quote])
    from tbot.app import _note_long_term
    from tbot.risk.portfolio import Portfolio
    live_log = LongTermLog(path=None)
    live = Engine(ladder=ladder_at(OPEN), portfolio=Portfolio(starting_cash=10_000.0),
                  broker=SimulatedBroker(clock=OPEN), config=_cfg(),
                  fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
                  propose=lambda *_: [drive, lt], exit_rules=ExitRules(), dry_run=False,
                  marks=dict, long_term_lot=lambda pos: live_log.lot_side(pos) is not None,
                  on_order=lambda order: _note_long_term(live_log, order))
    live.tick(OPEN)

    _order(ledger, 1, DRIVE_OCC, EARLIER, strategy="opening_drive", price=7.00)
    _order(ledger, 2, LT_OCC, EARLIER + dt.timedelta(minutes=5), strategy=LONG_TERM, price=5.00)
    restarted = _restart(ledger)

    assert (restarted.trades_today(OPEN), restarted.spent_today(OPEN)) == (
        live.trades_today(OPEN), live.spent_today(OPEN))


def test_an_opening_drive_candidate_after_a_restart_on_a_long_term_day_was_refused_by_r16(
        ledger):
    """The whole path. A budget of $1,000 and one trade a day. The morning's ``long_term`` buy
    ($500) is in the ledger. After the restart an ``opening_drive`` candidate ($700) must fill:
    the live process would have let it, because the ``long_term`` fill never touched the
    drive's budget or its one trade. Before the fix the seed read $500 spent and one trade
    taken, and R16 refused the candidate for both."""
    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    candidate = _intent(NEW_OCC, 395.0, 7.00, strategy="opening_drive")
    engine = _restart(
        ledger, snap_quotes=[candidate.legs[0].quote], propose=lambda *_: [candidate],
        config_overrides={"daily_trading_budget": 1000.0, "max_trades_per_day": 1})

    result = engine.tick(OPEN)

    filled = [o for o in result.orders if not (o.intent.meta or {}).get("exit")]
    refusals = [str(d) for d in result.decisions if not d.allowed]
    assert not any("R16" in text for text in refusals), (
        f"R16 refused the opening_drive candidate after the restart: {refusals}")
    assert len(filled) == 1, (
        f"the opening_drive candidate did not fill after the restart: {refusals} {result.errors}")


def test_control_a_non_long_term_buy_still_counts_after_a_restart(ledger):
    """The other direction: swap the ``long_term`` buy for an ``opening_drive`` buy of the same
    premium and the same candidate IS refused. The exclusion is long_term's only; the seed still
    restrains every other proposer."""
    _order(ledger, 1, DRIVE_OCC, EARLIER, strategy="opening_drive", price=5.00)
    candidate = _intent(NEW_OCC, 395.0, 7.00, strategy="opening_drive")
    engine = _restart(
        ledger, snap_quotes=[candidate.legs[0].quote], propose=lambda *_: [candidate],
        config_overrides={"daily_trading_budget": 1000.0, "max_trades_per_day": 1})

    result = engine.tick(OPEN)

    filled = [o for o in result.orders if not (o.intent.meta or {}).get("exit")]
    assert filled == [], "the seed stopped counting an ordinary entry"
    assert any("R16" in str(d) for d in result.decisions if not d.allowed), (
        "the candidate was refused for a reason that is not R16")
    assert engine.trades_today(OPEN) == 1
    assert engine.spent_today(OPEN) == pytest.approx(500.0)


def test_a_long_term_buy_from_another_day_and_its_sale_change_nothing(ledger):
    """Only entries of the Eastern day count, and a ``long_term`` sale is not an entry."""
    _order(ledger, 1, LT_OCC, EARLIER - dt.timedelta(days=1), strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, LT_OCC, EARLIER, strategy=None, price=5.50, side=Side.SELL,
           exit_reason="long_term_session_end")
    _order(ledger, 3, DRIVE_OCC, EARLIER + dt.timedelta(minutes=5), strategy="opening_drive",
           price=2.00)
    engine = _restart(ledger)
    assert engine.trades_today(OPEN) == 1
    assert engine.spent_today(OPEN) == pytest.approx(200.0)


def test_a_manual_sale_of_a_long_term_lot_is_not_an_entry_either(ledger):
    """A lot sold by hand carries no ``long_term_`` reason (the Sell button's order says
    ``operator_manual``); it is a sale (qty < 0) and the seed never read sales."""
    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, LT_OCC, EARLIER + dt.timedelta(minutes=30), strategy=None, price=5.20,
           side=Side.SELL, exit_reason="operator_manual")
    engine = _restart(ledger)
    # What the seed wrote, and (since M-2, 21 Nov 2026) `trades_today` too: its book half used to count
    # a CLOSED long_term position (the hook reads an open lot only), live and after a restart alike.
    # `tests/test_a_closed_long_term_lot_counted_as_a_trade_of_the_other_proposers.py` owns that fix.
    assert engine._entries_by_day.get(OPEN.date(), 0) == 0
    assert engine.trades_today(OPEN) == 0
    assert engine.spent_today(OPEN) == 0.0


def test_an_unreadable_long_term_view_seeded_the_old_stricter_number(ledger, caplog):
    """Unknown is not "not long_term". When the view cannot be read the seed counts every fill,
    as it did before this change (R16 restrains, never loosens), and says why."""
    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, DRIVE_OCC, EARLIER + dt.timedelta(minutes=5), strategy="opening_drive",
           price=7.00)
    ledger.execute("DROP VIEW long_term_fills")
    ledger.commit()

    with caplog.at_level(logging.WARNING, logger="tbot"):
        engine = _restart(ledger)

    assert engine.spent_today(OPEN) == pytest.approx(1200.0)
    assert engine.trades_today(OPEN) == 2
    assert any("long_term" in r.getMessage() and "every fill" in r.getMessage()
               for r in caplog.records), [r.getMessage() for r in caplog.records]


def test_an_untagged_buy_was_left_out_of_the_restart_seed(ledger):
    """The other half of "unknown is not long_term" (verifier note 3, mutant R2-c survived): an order
    with NO ``meta.strategy`` is not in the ``long_term_fills`` view, so the seed counts it, as the live
    path would have (``_record_entry`` leaves out only an order tagged ``long_term``). A seed that read an
    untagged buy as long_term would hand the other proposers back a budget and a trade they had spent."""
    _order(ledger, 1, DRIVE_OCC, EARLIER, strategy=None, price=4.80)
    _order(ledger, 2, LT_OCC, EARLIER + dt.timedelta(minutes=5), strategy=LONG_TERM, price=5.00)

    engine = _restart(ledger)

    assert engine._entries_by_day.get(OPEN.date(), 0) == 1, "the untagged buy was left out of the count"
    assert engine.spent_today(OPEN) == pytest.approx(480.0), (
        f"the untagged $480 buy was read as long_term and left out of the budget: {engine.spent_today(OPEN)}")


def test_the_boot_log_line_says_what_was_left_out(ledger, caplog):
    """The recovery line names the long_term entries it left out, so a reader can see the
    seed and the live counter agree."""
    _order(ledger, 1, LT_OCC, EARLIER, strategy=LONG_TERM, price=5.00)
    _order(ledger, 2, DRIVE_OCC, EARLIER + dt.timedelta(minutes=5), strategy="opening_drive",
           price=7.00)
    with caplog.at_level(logging.INFO, logger="tbot"):
        _restart(ledger)
    lines = [r.getMessage() for r in caplog.records if "premium already committed" in r.getMessage()]
    assert len(lines) == 1, [r.getMessage() for r in caplog.records]
    assert "$700.00" in lines[0] and "1 entry order" in lines[0]
    assert "long_term" in lines[0] and "left out" in lines[0], lines[0]


def test_the_session_helper_zone_is_eastern():
    """Guard for this file's own fixtures: OPEN and EARLIER are the same Eastern date."""
    assert OPEN.astimezone(ET).date() == EARLIER.astimezone(ET).date()
