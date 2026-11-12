"""Regression for VALIDATE-0927 survivor 0 (app-opening-drive, MONEY).

``_note_opening_drive`` writes ``OpeningDriveLog.record`` from the identical
``_on_order`` hook for a submitted fill AND a reconcile-discovered one, keyed
only on ``order.intent.submitted_at or order.submitted_at``. A discovered
fill's timestamp is the order's own decision time, which can be well before a
LATER, real entry that has already written today's row -- exactly the case
when this process placed an order, lost track of whether it reached the
venue, fired a SECOND, real entry while the first was unresolved, and only
then had reconcile tell it the first one filled after all.

Measured live 2026-09-25: an entry at 11:33 ET, then at 11:56:20 a reconcile
that books order ``44e02fd47c42f7e8c9b3438cebc069b8`` -- submitted at
11:26:09, well before the 11:33 entry -- FILLED. ``record`` used to overwrite
the day's row unconditionally, so from 11:56:22 ``OpeningDriveLog.blocked``'s
30-minute TIME gate measured from 11:26 instead of 11:33, and a second BUY at
11:58:16 -- 25 minutes after the real entry -- cleared it. That lot realised
-$11.

This reproduces the same shape without the venue: a real fire, then a
discovered fill whose own timestamp predates it, then a candidate 25 minutes
after the real entry and 32 minutes after the backdated one. The TIME gate
must still refuse it.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from tbot.app import _note_opening_drive
from tbot.market_calendar import ET
from tbot.shadow_learning.compute.opening_drive import STRATEGY, OpeningDriveLog

DAY = dt.date(2026, 9, 25)


def _et(hour: int, minute: int, second: int = 0) -> dt.datetime:
    return dt.datetime(DAY.year, DAY.month, DAY.day, hour, minute, second,
                       tzinfo=ET)


def _fake_order(*, submitted_at: dt.datetime, occ_symbol: str,
                direction: str, move: float) -> object:
    """A minimal stand-in for ``PlacedOrder``/``DiscoveredBooking``.

    ``_note_opening_drive`` reads only ``order.intent.meta``,
    ``order.intent.submitted_at``, ``order.intent.legs[0].quote.occ_symbol``,
    ``order.submitted_at`` and ``order.fills`` (for truthiness) -- duck-typed
    rather than an ``isinstance`` check, so a plain namespace exercises the
    real function exactly as a real ``PlacedOrder`` would.
    """
    leg = SimpleNamespace(quote=SimpleNamespace(occ_symbol=occ_symbol))
    intent = SimpleNamespace(
        submitted_at=submitted_at,
        legs=[leg],
        meta={"strategy": STRATEGY,
             "drive": {"direction": direction, "move": move}},
    )
    fill = SimpleNamespace(occ_symbol=occ_symbol, quantity=1, price=0.87,
                           filled_at=submitted_at)
    return SimpleNamespace(intent=intent, submitted_at=submitted_at,
                           fills=[fill])


def test_a_reconcile_discovered_fill_does_not_backdate_the_drive_cooldown(tmp_path):
    drive_log = OpeningDriveLog(path=tmp_path / "opening_drive.json")

    # The real, live entry at 11:33 ET. Recorded exactly as `_on_order` does
    # for any filled order.
    real_entry_at = _et(11, 33, 0)
    _note_opening_drive(drive_log, _fake_order(
        submitted_at=real_entry_at, occ_symbol="TSLA260930C00385000",
        direction="up", move=0.0033))
    assert drive_log.last_fire(DAY)["at"] == real_entry_at.isoformat()

    # 11:56 ET: reconcile discovers a lost order that was actually SUBMITTED
    # at 11:26:09 -- before the real entry above -- and only just now booked
    # a fill. `_on_order` calls `_note_opening_drive` on this exactly as it
    # does on a submitted order's own fill.
    lost_order_submitted_at = _et(11, 26, 9)
    _note_opening_drive(drive_log, _fake_order(
        submitted_at=lost_order_submitted_at, occ_symbol="TSLA260930P00352500",
        direction="down", move=-0.0362))

    # The day now shows two fires (both really happened), but the row's own
    # `at` must still be the LATER, real one: the whole point of the gate is
    # to measure from when the position actually, recently opened.
    assert drive_log.fires_on(DAY) == 2
    assert drive_log.last_fire(DAY)["at"] == real_entry_at.isoformat(), (
        "the discovered fill's earlier decision time overwrote the later "
        "real entry's row, which backdates the re-entry cooldown clock")

    # 11:58:16 ET: a candidate 25 minutes after the real entry (32 minutes
    # after the backdated one). The 30-minute TIME gate must still refuse it.
    blocked = drive_log.blocked(
        DAY, limit=20, move=0.0033, now=_et(11, 58, 16),
        min_gap_min=30.0, min_move_change=0.003)
    assert blocked is not None, (
        "a reconcile-discovered fill backdated the drive's re-entry clock: "
        "a second entry 25 minutes after the real one was let through, "
        "which the 30-minute gate should have refused")
    assert "30m" in blocked, blocked
