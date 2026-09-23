"""A clear that re-armed on the half cent the record was rounded to.

``FloatState.as_json`` writes ``realised_float_equity`` to two decimal places.
``DrawdownHalt.clear`` copies that rounded figure into ``resume_below``, and
``arm`` then compared the *unrounded* equity against it. Whenever the part
below a cent rounded up -- $211.2678 stored as $211.27 -- a book that had not
moved at all was "below" the level the operator had just acknowledged, so the
very next cycle armed the halt again. The operator's one documented remedy
reported success and did nothing, about half the time, and every repeat clear
re-derived the same rounded figure.

It is ordinary, not contrived: every live fill carries fractional-cent fees
(49 of 49 on 2026-09-22), and cash is reduced by them exactly, so realised
float equity is almost never a whole number of cents. Plain float arithmetic
does it too -- a cent-exact book can read $211.29999999999998, which rounds to
$211.30.

Each test is named after the mistake it prevents, and each runs in both
directions: the acknowledgement must stop re-arming on the unchanged book and
must still arm on a book that has really fallen below it.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.risk.drawdown import DrawdownHalt, FloatState

NOW = dt.datetime(2026, 9, 22, 15, 0, tzinfo=dt.UTC)


def _state(equity: float) -> FloatState:
    return FloatState(float_amount=500.0, reserve=0.0, equity=equity,
                      float_equity=equity, realised_float_equity=equity,
                      halt_fraction=0.5, halt_level=250.0)


@pytest.mark.parametrize("equity", [211.2678, 211.2650001, 211.29999999999998,
                                    211.2634, 130.0])
def test_a_clear_rearmed_on_the_half_cent_it_was_rounded_to(tmp_path, equity):
    """Arm, clear, and a fresh process looks at the same unchanged book."""
    path = tmp_path / "drawdown_halt.json"
    assert DrawdownHalt(path).arm(_state(equity), NOW)
    assert DrawdownHalt(path).clear(by="operator", now=NOW)

    # A fresh instance is what the running bot is: the clear arrived from a
    # second process, and this one only knows the file.
    fresh = DrawdownHalt(path)
    acknowledged = fresh.record().resume_below
    assert fresh.arm(_state(equity), NOW) is False, (
        f"the unchanged book at ${equity!r} armed the halt again the cycle "
        f"after the operator cleared it at ${acknowledged!r}")
    assert not fresh.is_halted()


@pytest.mark.parametrize("equity, fallen_to", [
    (211.2678, 211.2549),        # a cent and more under what was shown
    (211.2634, 211.2549),
    (211.29999999999998, 211.28),
    (130.0, 129.99),
])
def test_the_acknowledgement_still_arms_on_a_book_that_really_fell(
        tmp_path, equity, fallen_to):
    """The other direction: rounding must not buy the desk a free cent-band
    of further loss. A book below the figure the operator was shown -- at the
    cent the operator was shown it -- arms again."""
    path = tmp_path / "drawdown_halt.json"
    DrawdownHalt(path).arm(_state(equity), NOW)
    DrawdownHalt(path).clear(by="operator", now=NOW)

    fresh = DrawdownHalt(path)
    assert fresh.arm(_state(fallen_to), NOW) is True
    assert fresh.is_halted()


def test_a_clear_on_a_book_with_fractional_fees_held_through_the_engine(
        tmp_path, snapshot):
    """The same mistake on the path the bot actually runs.

    ``Engine._drawdown_gate`` builds the state from ``Portfolio.equity``, which
    is cash reduced by each fill's exact fee. Two fees of the size the live
    ledger holds leave the float at $249.9278 -- written as $249.93 -- and the
    engine re-armed the halt on the first cycle after the operator cleared it,
    on a book no order had touched.
    """
    from tbot.risk.portfolio import Portfolio
    from tests.test_float_and_reserve import OPEN, _engine, _fill

    pf = Portfolio(starting_cash=500.0)
    pf.apply_fill(_fill("C", 1, 2.50, 0, fees=0.0375))
    pf.apply_fill(_fill("C", -1, 0.00, 1, fees=0.0347))
    assert pf.float_equity() == pytest.approx(249.9278)

    path = tmp_path / "drawdown_halt.json"
    halt = DrawdownHalt(path)
    eng = _engine(pf, halt=halt, snapshot=snapshot)
    assert eng.tick(OPEN).drawdown_halt, "it halts"

    # The operator's act arrives from a second process, after the engine
    # armed on the wall clock -- so it is stamped on the wall clock too.
    assert DrawdownHalt(path).clear(by="operator")
    assert DrawdownHalt(path).record().resume_below == pytest.approx(249.93)

    for _ in range(3):
        assert eng.tick(OPEN).drawdown_halt is None, (
            "the clear was undone on an unchanged book")
    assert not halt.is_halted()
