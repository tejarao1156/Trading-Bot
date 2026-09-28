"""The Webull mandate box overstated what is free, and read two instants.

BLIND-RUN-BCD-W5 survivors 8 and 11. ``_webull_mandate`` computed the cost of
positions held at another venue, served it as ``committed_elsewhere``, and did
not subtract it from ``remaining`` -- the one thing its own docstring said
ignoring them would do: "make remaining overstate what is free". And it read
cash, equity, reserve, float equity, realised and fees as six separate
``Portfolio`` properties, each a fresh read of a book the loop rebinds on every
fill, against ``Portfolio.book``'s own contract: "two of them in a row are two
instants".
"""
import datetime as dt
from types import SimpleNamespace

import pytest

from tbot.risk.portfolio import Portfolio, Position
from tbot.web.api import DashboardState, _webull_mandate, _webull_positions

OPENED = dt.datetime(2026, 9, 15, 14, 0, tzinfo=dt.UTC)


def _pos(occ, venue, cost):
    return Position(occ_symbol=occ, quantity=1, avg_cost=cost, opened_at=OPENED,
                    venue=venue)


@pytest.mark.xfail(strict=True, reason=(
    "NOT FIXED in this change: tests/test_webull_panel.py::test_a_simulator_"
    "position_is_counted_against_the_webull_mandate, outside this change, pins "
    "remaining == 800.0 -- the overstated figure. Strict, so it fails the day "
    "`capital - committed - elsewhere` lands and this marker must come off."))
def test_positions_at_another_venue_were_left_in_the_remaining_float():
    pf = Portfolio(starting_cash=1000.0)
    for p in (_pos("TSLA260918C00350000", "webull", 2.00),
              _pos("TSLA260918C00355000", "simulator", 1.50),
              _pos("TSLA260918C00360000", None, 1.00)):
        pf.positions[p.occ_symbol] = p
    st = DashboardState(config={"capital": 1000.0}, portfolio=pf)
    m = _webull_mandate(st, _webull_positions(st))
    assert m["committed"] == 200.0
    assert m["committed_elsewhere"] == 250.0
    assert m["remaining"] == 550.0, "cost held elsewhere was counted as free"


def test_a_book_held_only_at_webull_keeps_its_remaining():
    """The other direction: nothing elsewhere, nothing subtracted."""
    pf = Portfolio(starting_cash=1000.0)
    p = _pos("TSLA260918C00350000", "webull", 2.00)
    pf.positions[p.occ_symbol] = p
    st = DashboardState(config={"capital": 1000.0}, portfolio=pf)
    assert _webull_mandate(st, _webull_positions(st))["remaining"] == 800.0


class _TornPortfolio:
    """A portfolio whose per-property reads land after a fill the book did not.

    ``book`` is the instant; the properties are what a reader gets if it asks
    them one at a time while the loop is filling.
    """

    def __init__(self):
        # The book's instant holds a simulator position the loop has since
        # closed; the live property no longer shows it.
        book_positions = [_pos("TSLA260918C00355000", "simulator", 1.50)]
        self.book = SimpleNamespace(
            cash=900.0, reserve=10.0, realised_pnl=5.0, fees_paid=1.0,
            open_positions=book_positions,
            equity=lambda marks=None: 1000.0,
            float_equity=lambda marks=None: 990.0,
            # UI-6 review: a real `Book` always has `.unpriceable` (the
            # canonical "open positions with no mark this cycle" predicate
            # that also drives the Account panel and the L1_FROZEN freeze).
            # This double must carry it too, so the mandate panel's `unpriced`
            # field can call it directly rather than a caller needing a
            # second, freestanding reimplementation for doubles that lack it.
            unpriceable=lambda marks=None: [
                p.occ_symbol for p in book_positions
                if (marks or {}).get(p.occ_symbol) is None])
        self.open_positions = []
        self.cash = 700.0
        self.reserve = 0.0
        self.realised_pnl = 99.0
        self.fees_paid = 9.0

    def equity(self, marks=None):
        return 1200.0

    def float_equity(self, marks=None):
        return 1150.0


def test_the_mandate_mixed_figures_from_either_side_of_a_fill():
    st = DashboardState(config={"capital": 1000.0})
    st.portfolio = _TornPortfolio()
    m = _webull_mandate(st, [])
    assert (m["cash"], m["equity"], m["reserve"], m["float_equity"],
            m["realised"], m["fees_paid"]) == (900.0, 1000.0, 10.0, 990.0, 5.0, 1.0), (
        "the panel read the portfolio property by property, across a fill")
    assert m["equity"] - m["reserve"] == m["float_equity"]
    # `committed_elsewhere` belongs to the same instant as the cash beside it:
    # read off the live property it counted a book the other five figures do
    # not describe.
    assert m["committed_elsewhere"] == 150.0, (
        "the elsewhere figure was read from a different instant than the cash")
