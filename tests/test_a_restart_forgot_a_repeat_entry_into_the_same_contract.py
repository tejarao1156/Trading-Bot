"""A restart forgot how many times today's contract had been entered (AC-1).

``trades_today`` is the larger of two counts: positions the book says were
opened today, and entries this process filled. The book count survives a
restart but is keyed by contract, so entering one contract four times reads as
one; the process count is right about repeats and dies with the process.
``_seed_todays_spend`` recovered the day's dollar spend from the ledger at boot
and never the entry count, so after a restart ``max_trades_per_day`` saw ONE
trade where the ledger held four. The 2026-09-28 session re-entered
TSLA261002P00335000 four times, so this is live, not theoretical.

Every test drives the real boot path: fills written by ``record_order`` (the
live writer), the book replayed by ``rebuild_portfolio``, the count seeded by
``_seed_todays_spend``, and the answer read from ``Engine.trades_today``.
"""
import datetime as dt

import pytest

from tbot.app import _seed_todays_spend
from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio, record_order
from tests.test_risk_rules import quote

OCC = "TSLA260918C00380000"          # what `quote()` describes
NOW = dt.datetime(2026, 9, 28, 14, 0, tzinfo=ET)
YESTERDAY = NOW - dt.timedelta(days=1)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _order(conn, n: int, at: dt.datetime, *, side: Side = Side.BUY,
           fills_qty: tuple[int, ...] = (1,), price: float = 0.90) -> None:
    """One order and its fill(s), through the writer the live path uses."""
    sign = 1 if side is Side.BUY else -1
    intent = OrderIntent(legs=[Leg(quote=quote(occ_symbol=OCC), side=side)],
                         quantity=sum(fills_qty), limit_price=price,
                         submitted_at=at)
    record_order(conn, PlacedOrder(
        order_id=f"order-{n}", idempotency_key=f"{side.value}|{n}|{OCC}",
        status=OrderStatus.FILLED, intent=intent, submitted_at=at,
        venue="webull",
        fills=[Fill(occ_symbol=OCC, quantity=sign * q, price=price, fees=0.05,
                    filled_at=at, spread_at_fill=0.04, venue="webull")
               for q in fills_qty[:1]]))


def _engine(portfolio: Portfolio) -> Engine:
    return Engine(ladder=CapabilityLadder(None), portfolio=portfolio,
                  broker=None, config={}, fetch_news=lambda now: [],
                  fetch_chain=lambda now: None, propose=lambda **_: [])


def _restart(conn) -> Engine:
    """What `build` does at boot: replay the book, then seed the day."""
    engine = _engine(rebuild_portfolio(conn, 5000.0))
    _seed_todays_spend(engine, conn, now=NOW)
    return engine


def test_a_restart_forgot_a_repeat_entry_into_the_same_contract(ledger):
    """Enter the same contract twice (with the exit between), restart: two."""
    _order(ledger, 1, NOW - dt.timedelta(hours=3))
    _order(ledger, 2, NOW - dt.timedelta(hours=2, minutes=30), side=Side.SELL)
    _order(ledger, 3, NOW - dt.timedelta(hours=1))

    engine = _restart(ledger)

    assert engine.trades_today(NOW) == 2, (
        "the restart counted the contract once: max_trades_per_day is blind to "
        "every re-entry made before the restart")
    assert engine.spent_today(NOW) == pytest.approx(2 * 0.90 * 100.0)


def test_four_entries_into_one_contract_are_four_trades_after_a_restart(ledger):
    """Today's session, as measured: one contract, four entries."""
    for n in range(4):
        _order(ledger, n, NOW - dt.timedelta(hours=4 - n))
    assert _restart(ledger).trades_today(NOW) == 4


def test_a_restart_on_a_day_with_no_entries_still_counts_zero(ledger):
    """The other direction: seeding must not invent a trade."""
    engine = _restart(ledger)
    assert engine.trades_today(NOW) == 0


def test_yesterdays_entries_are_not_todays_trades(ledger):
    """The other direction: only the Eastern market date counts."""
    _order(ledger, 1, YESTERDAY)
    _order(ledger, 2, YESTERDAY + dt.timedelta(hours=1))
    _order(ledger, 3, NOW - dt.timedelta(hours=1))
    assert _restart(ledger).trades_today(NOW) == 1


def test_an_exit_is_not_a_trade_after_a_restart(ledger):
    """The other direction: the limit restrains new risk, never the exit."""
    _order(ledger, 1, NOW - dt.timedelta(hours=3))
    _order(ledger, 2, NOW - dt.timedelta(hours=2), side=Side.SELL)
    assert _restart(ledger).trades_today(NOW) == 1


def test_one_order_that_filled_in_two_pieces_is_one_trade(ledger):
    """The engine counts a trade per ORDER; two fills of one order are one."""
    at = NOW - dt.timedelta(hours=1)
    conn = ledger
    _order(conn, 9, at)
    row = conn.execute("SELECT contract_id FROM fill LIMIT 1").fetchone()
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
        "idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
        ("order-9", row[0], 1, 0.90, 0.05,
         (at + dt.timedelta(seconds=30)).isoformat(), "buy|9|second-piece",
         "webull"))
    conn.commit()
    assert _restart(ledger).trades_today(NOW) == 1


def test_seeding_the_count_never_lowers_a_count_already_held():
    """A count this process already holds is a lower bound; seeding may only
    raise it."""
    engine = _engine(Portfolio(starting_cash=5000.0))
    day = NOW.date()
    engine._entries_by_day[day] = 3
    engine.seed_spend(day, 100.0, entries=1)
    assert engine._entries_by_day[day] == 3
    engine.seed_spend(day, 100.0, entries=5)
    assert engine._entries_by_day[day] == 5


def test_seed_spend_without_a_count_leaves_the_count_alone():
    """Callers that only know the spend (older scripts, the open-session test)
    keep their behaviour."""
    engine = _engine(Portfolio(starting_cash=5000.0))
    day = NOW.date()
    engine.seed_spend(day, 250.0)
    assert engine._entries_by_day.get(day, 0) == 0
    assert engine.spent_today(NOW) == pytest.approx(250.0)
