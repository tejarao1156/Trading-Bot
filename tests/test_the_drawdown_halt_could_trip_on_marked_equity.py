"""Regression: nothing pinned that the drawdown halt trips on cost, not marks.

``drawdown.float_state`` reads two figures off the same book:

    float_equity            equity(marks) - reserve      -- reported, marked
    realised_float_equity   equity()      - reserve      -- what ``breached`` tests

The docstring on ``float_state`` in ``src/tbot/risk/drawdown.py`` explains why:
the sweep ratchets on *realised* profit only, so a halt that tripped on an
*unrealised* loss would measure the two sides of the account with different
rulers, and one bad print could latch the desk shut until a human noticed it.

Blind audit REST3, test-integrity#13: a mutant that changed
``realised_float_equity=portfolio.equity() - reserve`` to
``portfolio.equity(marks) - reserve`` survived the whole suite. Every existing
test that reaches ``float_state`` calls it as ``float_state(pf, cfg, {})`` --
an empty marks dict -- so ``equity()`` and ``equity(marks)`` were identical at
every call site and nothing could tell the two readings apart. Current code is
correct; this file is the missing pin. It also carries the negative case the
mutant's own evidence does not mention: an unrealised *gain* on an open
position must not mask a halt that a realised loss has already reached.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.market_calendar import ET
from tbot.risk.drawdown import float_state
from tbot.risk.portfolio import Portfolio

FLOAT = 500.0
HALT_FRACTION = 0.50
CFG = {"drawdown_halt_fraction": HALT_FRACTION}          # halt_level == 250.0

NOON = dt.datetime(2026, 9, 24, 12, 0, tzinfo=ET)


def _fill(symbol: str, qty: int, price: float, minute: int) -> Fill:
    return Fill(occ_symbol=symbol, quantity=qty, price=price, fees=0.0,
                filled_at=NOON + dt.timedelta(minutes=minute))


def _round_trip(pf: Portfolio, symbol: str, *, paid: float, sold: float,
                minute: int) -> None:
    pf.apply_fill(_fill(symbol, 1, paid, minute))
    pf.apply_fill(_fill(symbol, -1, sold, minute + 1))


# --------------------------------------------------------- the direct pin
def test_realised_float_equity_is_the_same_whatever_marks_are_handed_in():
    """The guard the blind audit proposed: the figure the halt trips on must
    not move when the marks dict does, on a book with an open position."""
    pf = Portfolio(starting_cash=FLOAT)
    pf.apply_fill(_fill("OPEN", 1, 2.00, 0))              # $200 at cost, open

    baseline = float_state(pf, CFG, {}).realised_float_equity
    for marks in ({"OPEN": 0.01}, {"OPEN": 100.0}, {"OPEN": 2.00},
                  {"OPEN": 2.00, "OTHER": 9.00}):
        state = float_state(pf, CFG, marks)
        assert state.realised_float_equity == pytest.approx(baseline), (
            f"realised_float_equity moved under marks={marks!r}; the halt "
            f"must trip on cost, not on the screen")


# ------------------------------------------- an unrealised loss must not halt
def test_the_drawdown_halt_could_trip_on_marked_equity():
    """An intraday mark-down on an open position must not itself arm the halt.

    Float 500, halt at 50% (level 250). A realised loss of $150 leaves the
    book at $350 at cost -- 100 clear of the halt. A fresh $150 position is
    then opened and marked down to a dime on the screen: marked equity falls
    to $210, *under* the halt level, while nothing has actually been
    realised. Before this test, a regression that read marks here would halt
    the desk on a print that reverses the moment the mark does, with no
    sell ever having happened -- exactly the "one bad print latches the desk
    shut" failure the module's own docstring warns about.
    """
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "A", paid=1.50, sold=0.00, minute=0)   # -$150 realised
    assert pf.equity() == pytest.approx(350.0)

    pf.apply_fill(_fill("B", 1, 1.50, 10))                 # $150 at cost, open
    assert pf.equity() == pytest.approx(350.0), "opening at cost moves nothing"

    marks = {"B": 0.10}                                    # marked to a dime
    state = float_state(pf, CFG, marks)

    assert state.float_equity == pytest.approx(210.0), (
        "the marked figure is still reported, for the operator to see")
    assert state.realised_float_equity == pytest.approx(350.0), (
        "the halt reads cost, not the mark")
    assert not state.breached, (
        "an unrealised mark-down halted the desk on a print that has not "
        "been realised and could reverse on the next quote")


# ----------------------------------------- an unrealised gain must not hide it
def test_a_marked_up_position_does_not_paper_over_a_realised_drawdown():
    """The other direction: a screen gain on an open position must not lift
    a halt that a realised loss has already reached.

    Float 500, halt at 50%. A realised loss of exactly $250 puts the book at
    the halt level. A further position is opened at cost and marked up 10x --
    marked equity now reads $700, comfortably clear of $250 -- but nothing
    has actually come back into the float: the gain is on the screen, and the
    reserve (which only ratchets on realised profit) has not moved. The halt
    must still be armed.
    """
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "A", paid=2.50, sold=0.00, minute=0)   # -$250 realised
    assert pf.equity() == pytest.approx(250.0)

    pf.apply_fill(_fill("C", 1, 0.50, 10))                 # $50 at cost, open
    marks = {"C": 5.00}                                    # marked 10x up

    state = float_state(pf, CFG, marks)

    assert state.float_equity == pytest.approx(700.0), (
        "the marked figure shows the gain")
    assert state.realised_float_equity == pytest.approx(250.0), (
        "the halt still reads cost")
    assert state.breached, (
        "a marked-up open position papered over a realised loss that had "
        "already reached the halt level")
