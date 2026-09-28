"""The mandate panel priced a position at cost with nothing saying so.

OPEN-2026-09-27 api-1#5. `_webull_mandate` feeds `state.view.marks` -- this
cycle's raw, per-symbol reading -- into `Book.equity`/`float_equity`. A
position with nothing in that dict (no bid this cycle, or past its expiry) is
carried at `avg_cost` by `Book.equity`'s own documented fallback, which is the
right thing for THIS number to do (never invent a mark) -- but the mandate
panel served no field naming which positions that fallback had touched, so an
operator reading `equity`/`float_equity` had no way to know either number was
resting on a cost basis rather than a market reading for one specific
contract. The engine's own `_mark_the_unsellable`/`_mark_the_expired` write a
confirmed no-bid or expired position down to $0.00 a cycle later in a variable
`app.py` never republishes, so the gap this hides is real money: equity here
can be healthier than the figure the kill switch and drawdown halt actually
act on.

This does not (and, confined to `api.py`/`index.html`, cannot) reproduce the
engine's own write-off -- that needs `app.py` to publish the post-write-off
marks, or the engine's own cross-cycle no-bid counter, neither of which this
module has a handle on. What it adds is naming the gap: any open position
(every venue, since `equity` is the whole book) with no mark this cycle is
now served under `unpriced` beside `equity`/`float_equity`, and the panel
shows it.
"""
import datetime as dt

import pytest

from tbot.risk.portfolio import Portfolio, Position
from tbot.web.api import DashboardState, _webull_mandate, _webull_positions

OPENED = dt.datetime(2026, 9, 15, 14, 0, tzinfo=dt.UTC)


def _pos(occ, venue, cost):
    return Position(occ_symbol=occ, quantity=1, avg_cost=cost, opened_at=OPENED,
                    venue=venue)


def test_a_position_with_no_mark_this_cycle_is_named_under_unpriced():
    pf = Portfolio(starting_cash=1000.0)
    p = _pos("TSLA260918C00350000", "webull", 2.00)
    pf.positions[p.occ_symbol] = p
    st = DashboardState(config={"capital": 1000.0}, portfolio=pf)  # marks: {}
    m = _webull_mandate(st, _webull_positions(st))
    assert m["unpriced"] == ["TSLA260918C00350000"], (
        "a position with no mark this cycle is carried at cost in equity and "
        "float_equity, and nothing names it")


def test_a_fully_marked_book_reports_unpriced_as_an_empty_list_not_absent():
    pf = Portfolio(starting_cash=1000.0)
    p = _pos("TSLA260918C00350000", "webull", 2.00)
    pf.positions[p.occ_symbol] = p
    st = DashboardState(config={"capital": 1000.0}, portfolio=pf,
                         marks={"TSLA260918C00350000": 2.10})
    m = _webull_mandate(st, _webull_positions(st))
    assert m["unpriced"] == [], (
        "a measured 'nothing unpriced' must be an empty list, not the key "
        "being absent -- absent would read as 'nobody checked'")


def test_unpriced_covers_the_whole_book_not_only_this_venues_positions():
    """`equity`/`float_equity` are the WHOLE book (every venue), so a position
    held elsewhere with no mark must still be named -- `positions` (the
    argument) is Webull-only and must not be what `unpriced` is filtered by."""
    pf = Portfolio(starting_cash=1000.0)
    for p in (_pos("TSLA260918C00350000", "webull", 2.00),
              _pos("TSLA260918C00355000", "simulator", 1.50)):
        pf.positions[p.occ_symbol] = p
    st = DashboardState(config={"capital": 1000.0}, portfolio=pf,
                         marks={"TSLA260918C00350000": 2.10})
    m = _webull_mandate(st, _webull_positions(st))
    assert m["unpriced"] == ["TSLA260918C00355000"]


def test_no_portfolio_at_all_reports_unpriced_as_empty_rather_than_raising():
    st = DashboardState(config={"capital": 1000.0})
    m = _webull_mandate(st, [])
    assert m["unpriced"] == []


def test_the_torn_read_fixture_still_names_its_own_unmarked_position():
    """The existing torn-portfolio regression fixture
    (test_the_mandate_panel_overstated_the_free_float.py) uses a `book`
    double that -- like any real `Book` -- carries `.unpriceable`. The
    mandate panel's `unpriced` field must call that canonical method (the
    same one the Account panel's `unpriceable` field and the L1_FROZEN
    freeze use) rather than a second, independent computation, even when
    `book` comes from `pf.book` mid-fill rather than `pf` itself (UI-6
    review)."""
    from test_the_mandate_panel_overstated_the_free_float import _TornPortfolio

    st = DashboardState(config={"capital": 1000.0})
    st.portfolio = _TornPortfolio()
    m = _webull_mandate(st, [])
    assert m["unpriced"] == ["TSLA260918C00355000"], (
        "the mandate panel must name the torn book's own unmarked position, "
        "read via the canonical Book.unpriceable() on the same `book` "
        "instant the rest of this reader already captured")


@pytest.mark.parametrize("field", ["equity", "float_equity"])
def test_unpriced_and_the_price_it_explains_are_served_side_by_side(field):
    pf = Portfolio(starting_cash=1000.0)
    p = _pos("TSLA260918C00350000", "webull", 2.00)
    pf.positions[p.occ_symbol] = p
    st = DashboardState(config={"capital": 1000.0}, portfolio=pf)
    m = _webull_mandate(st, _webull_positions(st))
    assert m[field] is not None
    assert "TSLA260918C00350000" in m["unpriced"]


def test_unpriced_symbols_reused_book_unpriceable_not_a_freestanding_copy(monkeypatch):
    """UI-6 review finding: `_unpriced_symbols` once recomputed "open
    positions with no mark this cycle" from `open_positions` /
    `marks.get(...) is None` from scratch, instead of calling the canonical
    `Book.unpriceable` -- the SAME predicate that already drives the Account
    panel's `unpriceable` field (api.py `/api/account`) and the capability
    ladder's L1_FROZEN freeze (app.py/engine.py). Two independently
    maintained copies of one risk-critical fact means a later change to the
    canonical definition (a grace period, different handling of an intraday
    close, a new instrument type) updates the Account panel and the freeze
    but silently misses the mandate panel, so the two panels could disagree
    about the same fact on the same cycle.

    This proves reuse rather than asserting it: patch the canonical method to
    return a value no correct recomputation from `open_positions` could ever
    produce (a symbol that is not even held), and require the mandate panel
    to serve exactly that. A freestanding reimplementation would ignore the
    patch and keep reporting the real, held, unmarked symbol -- so this test
    fails with the mistake reinstated and passes only when `_unpriced_symbols`
    calls `book.unpriceable(marks)` on the book it already has in hand.
    """
    from tbot.risk.portfolio import Book

    pf = Portfolio(starting_cash=1000.0)
    p = _pos("TSLA260918C00350000", "webull", 2.00)
    pf.positions[p.occ_symbol] = p
    st = DashboardState(config={"capital": 1000.0}, portfolio=pf)  # marks: {}
    monkeypatch.setattr(Book, "unpriceable",
                         lambda self, marks=None: ["NOT-A-HELD-SYMBOL"])
    m = _webull_mandate(st, _webull_positions(st))
    assert m["unpriced"] == ["NOT-A-HELD-SYMBOL"], (
        "_unpriced_symbols recomputed its own copy of Book.unpriceable's "
        "predicate instead of calling the canonical method, so patching the "
        "canonical definition had no effect on what the mandate panel served")
