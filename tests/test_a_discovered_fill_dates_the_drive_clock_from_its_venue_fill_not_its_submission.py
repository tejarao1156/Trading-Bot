"""Regression for VALIDATE-0927 survivor 0, round 2 (fix-VAL-1-verify.md B1).

Round 1 stopped a backdated record from OVERWRITING a later one, but left the
half of the defect that matters when the discovered fill is the only row on
file: it still recorded a ``DiscoveredBooking`` at
``order.intent.submitted_at`` -- the order's own decision time -- rather than
at the moment the position actually opened at the venue.

Measured live 2026-09-25: order ``44e02fd4...`` was submitted at 11:26:09 and
filled at the venue at 11:56:07 (``fill_id 58``, ``filled_at
2026-09-25T15:56:07.849Z`` UTC). With nothing else on file that morning, the
old code recorded the day's row at 11:26:09. The 30-minute re-entry gate then
measured a candidate at 11:58:16 as 32 minutes after that stamp and ALLOWED
it, when the position had in fact opened only 2 minutes and 9 seconds
earlier and the gate's own rule -- "so the previous position has closed and
its outcome is a separate fact" -- should have refused it.

The fix: a ``DiscoveredBooking`` is dated from the venue fill time of the leg
it newly booked (``fill_keys``-filtered, exactly as
``app._note_discovered_decision`` filters), never from its submission time.
An ordinary submitted order is untouched -- it is dated from its own
decision time as before, because for a submitted order that IS when the
position opened (a resting, unfilled limit is not recorded at all;
``_note_opening_drive`` already returns before this on ``not order.fills``).

Both directions of the (now two-part) ordering rule are held: a discovered
fill that opened the position AFTER the entry already on file must advance
the clock, and one that opened it BEFORE must not rewind it -- that half is
``OpeningDriveLog.record``'s own "never move backward" guard from round 1,
exercised here again with the corrected input.
"""

from __future__ import annotations

import datetime as dt

from tbot.app import _note_opening_drive
from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.engine import DiscoveredBooking
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.shadow_learning.compute.opening_drive import STRATEGY, OpeningDriveLog
from tests.test_strategy_lab import _quote

DAY = dt.date(2026, 9, 25)


def _et(hour: int, minute: int, second: int = 0) -> dt.datetime:
    return dt.datetime(DAY.year, DAY.month, DAY.day, hour, minute, second,
                       tzinfo=ET)


def _submitted(*, submitted_at: dt.datetime, occ_symbol: str, strike: float,
              right: str, direction: str, move: float,
              filled_at: dt.datetime | None = None) -> PlacedOrder:
    """An ordinary, in-cycle fill: submitted and filled the same instant, as
    every submitted order this desk places is (``filled_at`` overrides that
    only to prove the ordinary path ignores the fill's own stamp)."""
    q = _quote(dt.date(2026, 9, 30), strike, right, 0.85, 0.89)
    intent = OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=0.87,
        submitted_at=submitted_at,
        meta={"strategy": STRATEGY, "drive": {"direction": direction, "move": move}})
    fill = Fill(occ_symbol=occ_symbol, quantity=1, price=0.87, fees=0.05,
               filled_at=filled_at if filled_at is not None else submitted_at)
    return PlacedOrder(order_id="submitted-1", idempotency_key="entry|k",
                       status=OrderStatus.FILLED, intent=intent,
                       submitted_at=submitted_at, fills=[fill])


def _discovered(*, submitted_at: dt.datetime, filled_at: dt.datetime,
                occ_symbol: str, strike: float, right: str, direction: str,
                move: float, order_id: str = "lost-order-1") -> DiscoveredBooking:
    """A reconcile-discovered fill: DECIDED (submitted) at one instant and
    FILLED at the venue at a different, later-discovered one -- the shape
    that only exists because this process lost track of the order in
    between."""
    q = _quote(dt.date(2026, 9, 30), strike, right, 0.85, 0.89)
    key = f"venue-fill|webull|{order_id}"
    intent = OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=0.87,
        submitted_at=submitted_at,
        meta={"strategy": STRATEGY, "drive": {"direction": direction, "move": move}})
    fill = Fill(occ_symbol=occ_symbol, quantity=1, price=0.87, fees=0.05,
               filled_at=filled_at, venue="webull")
    return DiscoveredBooking(
        order_id=order_id, idempotency_key=key, status=OrderStatus.FILLED,
        intent=intent, submitted_at=submitted_at, fills=[fill], venue="webull",
        fill_keys=(f"{key}:0:1",))


def test_a_discovered_fill_dates_the_drive_clock_from_its_venue_fill_not_its_submission():
    drive_log = OpeningDriveLog()  # no path: exercised in memory only

    # No earlier drive row today. A lost order, submitted 11:26:09, is only
    # now discovered FILLED at the venue at 11:56:07 -- 30 minutes later.
    lost_order_submitted_at = _et(11, 26, 9)
    venue_fill_at = _et(11, 56, 7)
    _note_opening_drive(drive_log, _discovered(
        submitted_at=lost_order_submitted_at, filled_at=venue_fill_at,
        occ_symbol="TSLA260930P00352500", strike=352.5, right="P",
        direction="down", move=-0.0362))

    # The row must be dated from when the position actually opened -- the
    # venue fill -- never from the order's own decision time.
    row = drive_log.last_fire(DAY)
    assert row["at"] == venue_fill_at.isoformat(), (
        "a discovered fill was dated from its own submission time "
        f"({lost_order_submitted_at.isoformat()}) rather than the venue fill "
        f"that actually opened the position ({venue_fill_at.isoformat()})")

    # 11:58:16 ET: 2 minutes 9 seconds after the position ACTUALLY opened.
    # The 30-minute TIME gate must refuse a candidate this soon.
    blocked = drive_log.blocked(
        DAY, limit=20, move=-0.0362, now=_et(11, 58, 16),
        min_gap_min=30.0, min_move_change=0.003)
    assert blocked is not None, (
        "a discovered fill's submission time (not its venue fill) dated the "
        "drive clock, so a candidate 2 minutes after the position actually "
        "opened cleared the 30-minute re-entry gate")
    assert "30m" in blocked, blocked


def test_a_discovered_fill_that_opened_after_the_entry_on_file_advances_the_clock():
    drive_log = OpeningDriveLog()

    real_entry_at = _et(11, 33, 0)
    _note_opening_drive(drive_log, _submitted(
        submitted_at=real_entry_at, occ_symbol="TSLA260930C00385000",
        strike=385.0, right="C", direction="up", move=0.0033))

    # Discovered later: submitted well BEFORE the real entry, but the venue
    # did not fill it until well AFTER -- the position it represents opened
    # later than the one already on file, so the clock must advance to it.
    later_fill_at = _et(12, 10, 0)
    _note_opening_drive(drive_log, _discovered(
        submitted_at=_et(11, 0, 0), filled_at=later_fill_at,
        occ_symbol="TSLA260930P00352500", strike=352.5, right="P",
        direction="down", move=-0.0362))

    row = drive_log.last_fire(DAY)
    assert row["at"] == later_fill_at.isoformat(), (
        "a discovered fill that opened its position after the entry already "
        "on file did not advance the drive clock")


def test_a_discovered_fill_that_opened_before_the_entry_on_file_does_not_rewind_the_clock():
    drive_log = OpeningDriveLog()

    real_entry_at = _et(11, 33, 0)
    _note_opening_drive(drive_log, _submitted(
        submitted_at=real_entry_at, occ_symbol="TSLA260930C00385000",
        strike=385.0, right="C", direction="up", move=0.0033))

    # Discovered later: this one actually filled at the venue BEFORE the real
    # entry (an earlier lost order). It happened, so it counts as a fire, but
    # it must never move the clock backward.
    earlier_fill_at = _et(11, 20, 0)
    _note_opening_drive(drive_log, _discovered(
        submitted_at=_et(11, 5, 0), filled_at=earlier_fill_at,
        occ_symbol="TSLA260930P00352500", strike=352.5, right="P",
        direction="down", move=-0.0362))

    row = drive_log.last_fire(DAY)
    assert row["at"] == real_entry_at.isoformat(), (
        "a discovered fill that opened its position before the entry already "
        "on file rewound the drive clock")
    assert drive_log.fires_on(DAY) == 2, "the discovered fill still happened"


def test_an_ordinary_submitted_fill_is_still_dated_from_its_own_decision_time():
    """Requirement zero: this fix must not change the ordinary, non-discovered
    path. A submitted order's `fill.filled_at` can differ from
    `intent.submitted_at` in the fixture even though in practice they are the
    same instant; the row must still key off the decision time, matching
    round 1's behaviour exactly, not the fill's own stamp."""
    drive_log = OpeningDriveLog()

    submitted_at = _et(11, 33, 0)
    # The fill stamp disagrees with the decision time, to prove the ordinary
    # path reads `submitted_at` and not `fill.filled_at`.
    order = _submitted(
        submitted_at=submitted_at, occ_symbol="TSLA260930C00385000",
        strike=385.0, right="C", direction="up", move=0.0033,
        filled_at=submitted_at + dt.timedelta(minutes=5))

    _note_opening_drive(drive_log, order)

    row = drive_log.last_fire(DAY)
    assert row["at"] == submitted_at.isoformat(), (
        "an ordinary submitted fill was dated from its fill stamp instead of "
        "its own decision time")
