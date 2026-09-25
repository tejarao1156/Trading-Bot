"""``_maintain_one`` said "left alone" and then ratcheted the stop anyway.

BLIND-RUN-DEFERRED survivor engine-3#9: when the venue's standing sell covers a
different quantity than the book holds -- an oversize sell after a partial
manual close, or an undersize one after a second lot is bought onto the same
identity -- ``_maintain_one`` logs "It is left alone: a replace carries the
resting size and cancelling to re-place would leave the position naked in
between" and then falls straight through into the ratchet, which can still
amend the very order the line just said nothing was done to.

A stop moved on an order whose quantity this process knows is wrong is a
decision made about an order it does not understand, and it makes the log line
a lie on the very cycle it fires. The fix is the one the message already
promises: once the mismatch is logged, the standing sell is left alone in
full, not just in its quantity.
"""
from tbot.broker.base import Fill
from tbot.risk.portfolio import Portfolio
from tests.test_protection_engine import (
    NOW,
    OPENED,
    StandingSellVenue,
    engine_with,
    ladder,  # noqa: F401  (pytest fixture)
    quote,
    resting_at,
)


def held_two(q, *, entry: float = 1.20) -> Portfolio:
    """Two contracts held, as ``tests.test_protection_engine.book`` but sized 2."""
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=q.occ_symbol, quantity=2, price=entry, fees=0.04,
             filled_at=OPENED, spread_at_fill=0.04, venue="fake-venue"),
        fill_key="opened-before-these-tests")
    return pf


def test_a_mismatched_standing_sell_was_repriced_while_logged_left_alone(
        ladder):  # noqa: F811
    """Two held, one resting -- a live mark that wants the stop ratcheted up."""
    q = quote(bid=1.18, ask=1.22, last=1.20)
    # Only 1 of the 2 held contracts is covered by the resting sell -- the
    # undersize case (b): a second lot bought onto the same identity.
    mismatched = StandingSellVenue(clock=NOW, resting=resting_at(q, 0.60,
                                                                  quantity=1))
    eng = engine_with(ladder, mismatched, q, held_two(q),
                      marks={q.occ_symbol: 1.60})

    result = eng.tick(NOW)

    assert any("covers 1 contract(s) against 2 held" in e for e in result.errors
              ), result.errors
    assert "reprice" not in mismatched.kinds(), (
        "the stop was ratcheted on a standing sell the same cycle logged as "
        f"'left alone' over a quantity mismatch: {mismatched.log}")
    # Untouched: still resting at the price it opened at.
    assert mismatched.resting[q.occ_symbol].stop_price == 0.60, (
        mismatched.resting)
