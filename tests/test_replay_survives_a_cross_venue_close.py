"""The venue guard must not make the ledger unreplayable.

`Portfolio.apply_fill` raises `VenueMismatch` so a live stage stops rather than
books a fill from a venue that does not hold the position. `rebuild_portfolio`
is not a live stage: it replays every fill ever recorded, at boot, before
anything else runs.

2026-09-22 put three phantom sells in the ledger permanently -- the in-process
simulator closed three positions held at Webull. A fill that has been recorded
cannot be un-recorded. So a raise that escapes replay is not a guard, it is a
process that cannot start: a traceback out of `build()`, relaunched by launchd
every `ThrottleInterval` seconds, with the positions the guard exists to protect
left unmanaged. The independent verifier caught this before the merge; the
regression tests here are named after what would have happened without it.
"""
import sqlite3

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio, record_order
from tests.test_risk_rules import TRADING_TS, quote

OCC = "TSLA260918C00380000"


def _ledger(tmp_path) -> sqlite3.Connection:
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _order(venue: str, *, key: str, side: Side, qty: int) -> PlacedOrder:
    """One filled order that claims a venue, built without a broker."""
    intent = OrderIntent(
        legs=[Leg(quote=quote(), side=side)],
        quantity=abs(qty), limit_price=1.50, submitted_at=TRADING_TS,
        profit_target=1000.0,
    )
    return PlacedOrder(
        order_id=f"{venue}-{key}", idempotency_key=key,
        status=OrderStatus.FILLED, intent=intent, submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=OCC, quantity=qty, price=1.42, fees=0.05,
                    filled_at=TRADING_TS, spread_at_fill=0.04, venue=venue)],
        venue=venue,
    )


def test_a_ledger_containing_a_cross_venue_close_could_not_be_replayed_at_boot(
        tmp_path):
    """The exact 2026-09-22 shape: buy at webull, sold by the simulator.

    Without the skip this raises `VenueMismatch` out of `rebuild_portfolio`,
    which `app.build()` calls as an argument to `Engine(...)` inside no `try`.
    Every start would end in a traceback, forever.
    """
    conn = _ledger(tmp_path)
    assert record_order(conn, _order("webull", key="w1", side=Side.BUY, qty=1))
    assert record_order(
        conn, _order("simulator", key="s1", side=Side.SELL, qty=-1))

    pf = rebuild_portfolio(conn, 1000.0)   # must not raise

    held = next((p for p in pf.open_positions if p.occ_symbol == OCC), None)
    assert held is not None, (
        "the phantom sell was absorbed, so the book went flat on a contract "
        "the venue is still holding -- which is the original defect")
    assert held.quantity == 1
    assert held.venue == "webull", (
        "the book must keep describing the venue that holds the position, "
        "not a hyphenated label naming both")


def test_the_skipped_fill_is_reported_rather_than_silently_dropped(
        tmp_path, caplog):
    """Skipping quietly is the other way to lose money on this.

    A contradiction that no one is told about is indistinguishable from a book
    that was always correct.
    """
    conn = _ledger(tmp_path)
    record_order(conn, _order("webull", key="w1", side=Side.BUY, qty=1))
    record_order(conn, _order("simulator", key="s1", side=Side.SELL, qty=-1))

    with caplog.at_level("ERROR"):
        rebuild_portfolio(conn, 1000.0)

    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert errors, "a skipped cross-venue fill was never reported"
    said = " ".join(r.getMessage() for r in errors)
    assert "cross-venue" in said and OCC in said, (
        "the report must name the contract, so it can be reconciled by hand")


def test_one_line_per_boot_not_one_per_fill(tmp_path, caplog):
    """56,669 warnings went unread here. Repetition is how that happens.

    Three phantom sells are three facts about one incident, and this line is
    printed on every boot for the life of the ledger.
    """
    conn = _ledger(tmp_path)
    record_order(conn, _order("webull", key="w1", side=Side.BUY, qty=3))
    for i in range(3):
        record_order(
            conn, _order("simulator", key=f"s{i}", side=Side.SELL, qty=-1))

    with caplog.at_level("ERROR"):
        rebuild_portfolio(conn, 1000.0)

    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1, (
        f"{len(errors)} ERROR lines for one incident; it must be one summary")
    assert "3 cross-venue fill(s)" in errors[0].getMessage()


def test_an_honest_ledger_still_replays_to_the_same_book(tmp_path, caplog):
    """The guard must cost nothing when nothing is wrong.

    Guarded in both directions on purpose: a skip that also swallowed ordinary
    fills would be the same failure by the other door.
    """
    conn = _ledger(tmp_path)
    record_order(conn, _order("webull", key="w1", side=Side.BUY, qty=2))
    record_order(conn, _order("webull", key="w2", side=Side.SELL, qty=-1))

    with caplog.at_level("ERROR"):
        pf = rebuild_portfolio(conn, 1000.0)

    held = next((p for p in pf.open_positions if p.occ_symbol == OCC), None)
    assert held is not None and held.quantity == 1
    assert not [r for r in caplog.records if r.levelname == "ERROR"], (
        "an honest ledger reported a cross-venue refusal")
