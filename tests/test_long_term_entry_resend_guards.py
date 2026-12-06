"""LONG-TERM-ENTRY-READ, fix round of 22 Nov 2026, finding S5 of the review of row 16: two guards of the re-send had no
test that failed without them (mutants M34 and M16): the second look that accepts a filled order, and the room check
made when the re-send is queued."""
from __future__ import annotations

from pathlib import Path

import tbot.app as app_module
from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tests._entry_read_support import (
    OCC,
    OPEN,
    Reads,
    ScriptedVenue,
    build,
    read_of,
    result_of,
)
from tests._order_sites import assert_order_sites

FIRST = result_of(read_of(5.10, 5.20))
SECOND = result_of(read_of(5.20, 5.30))


def _filled_but_cancelled(venue: ScriptedVenue, order_id: str) -> PlacedOrder:
    """The venue's second answer about the first order: CANCELLED, and it holds a fill (a late fill)."""
    first = venue.placed[order_id]
    fill = Fill(occ_symbol=OCC, quantity=1, price=first.intent.limit_price, fees=0.05, filled_at=first.submitted_at,
                spread_at_fill=0.10, venue=venue.venue)
    return PlacedOrder(order_id=first.order_id, idempotency_key=first.idempotency_key, status=OrderStatus.CANCELLED,
                       intent=first.intent, submitted_at=first.submitted_at, fills=[fill], reject_reason=None,
                       venue=venue.venue)


def test_a_second_look_that_accepted_a_filled_order_opened_a_second_lot():
    """The first order came back CANCELLED with no fill, and the second look (``get_order``) shows it CANCELLED
    HOLDING A FILL: the venue filled it late. A re-send would be two lots for one decision. None goes."""
    venue = ScriptedVenue(["cancel", "fill"], second_look=_filled_but_cancelled)
    eng, venue, _pf = build(reads=Reads([FIRST, SECOND]), venue=venue, mode="read_resend")
    result = eng.tick(OPEN)
    assert venue.gets == ["sc1"], "the second look was not made"
    assert len(venue.submitted) == 1, "a second order went out beside a first that holds a fill"
    assert any(e.startswith("long_term: re-send not sent: " + OCC) and "holding a fill" in e
               for e in result.errors), result.errors


def test_the_resend_did_its_first_room_check():
    """The order-detail window is asked when the re-send is QUEUED, before the new read and before the second look:
    both spend a call of the scarce endpoint (30 per 60 s) and a request of the shared window. With 12 calls left
    nothing fits, so no read and no ``get_order`` go out for a re-send that cannot be sent."""
    venue = ScriptedVenue(["cancel", "fill"], detail_room=(12, 0))
    eng, venue, _pf = build(reads=Reads([FIRST, SECOND]), venue=venue, mode="read_resend")
    result = eng.tick(OPEN)
    assert len(venue.submitted) == 1
    assert len(eng.entry_reads.calls) == 1, "a read was sent for a re-send the order-detail window could not hold"
    assert venue.gets == [], "the second look spent an order-detail call on a re-send that could not go"
    assert any(e.startswith("long_term: re-send not sent: " + OCC + ": the venue's order-detail window has room for 12")
              for e in result.errors), result.errors


def test_the_fix_round_changed_no_order_site():
    root = Path(app_module.__file__).resolve().parent
    engine, app = (root / "engine.py").read_text(), (root / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)
