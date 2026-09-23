"""``RepricedQuote.limit_price`` rounded a buy to the nearest tick.

The rule this repository paid for: limit orders only, and round in the
direction that fills. Rounding a buy limit to the nearest tick left it a cent
short, so orders rested forever while the strategy believed it was in the
market. ``round_to_tick``'s own docstring says so, and ``marketable_limit`` --
the method production actually calls -- already rounds a buy up and a sell
down. ``limit_price`` called ``round_to_tick(px)`` with the default
``"nearest"``, so the public API still offered the forbidden rounding to the
next caller, and ``tests/test_integration.py`` built an ``OrderIntent`` from it.

No production caller today (grep of ``.limit_price(`` across src and scripts
finds none), which is why the audit graded it cosmetic: this closes the door
rather than stopping a loss.
"""
from __future__ import annotations

import pytest

from tbot.compute.repricer import RepricedQuote, round_to_tick


def _rq(theo: float, buffer: float) -> RepricedQuote:
    return RepricedQuote(
        occ_symbol="TSLA260918C00400000", theo=theo, delta=0.5, gamma=0.01,
        iv_used=0.5, spot_used=400.0, stale_bid=theo - 0.1,
        stale_ask=theo + 0.1, staleness_s=900.0, buffer=buffer)


# theo 1.234, buffer 0.10: the band is (1.134, 1.334) and the midpoint is 1.234,
# which the nearest tick takes DOWN to 1.23 -- a cent below the price asked for.
# theo 1.236: the nearest tick takes it UP to 1.24, a cent above, on a sell.
def test_a_buy_limit_is_never_rounded_below_the_price_it_was_asked_for():
    rq = _rq(1.234, 0.10)
    px = rq.limit_price("buy", aggression=0.5)
    assert px == 1.24, f"buy limit {px} rounds 1.234 down: it can rest forever"


def test_a_sell_limit_is_never_rounded_above_the_price_it_was_asked_for():
    rq = _rq(1.236, 0.10)
    px = rq.limit_price("sell", aggression=0.5)
    assert px == 1.23, f"sell limit {px} rounds 1.236 up: it can rest forever"


@pytest.mark.parametrize("theo", [0.47, 1.23, 2.99, 3.05, 12.40])
@pytest.mark.parametrize("side", ["buy", "sell"])
def test_an_on_tick_limit_is_not_moved_a_tick_in_either_direction(theo, side):
    """Requirement zero: directional rounding must not charge a tick it does
    not need. The midpoint of a symmetric band is ``theo`` itself, and a
    ``theo`` already on the tick grid comes back unchanged -- the binary
    floating-point trap ``round_to_tick`` documents (0.29 / 0.01) included."""
    rq = _rq(theo, 0.10)
    assert rq.limit_price(side, aggression=0.5) == round_to_tick(theo)


@pytest.mark.parametrize("theo", [0.4712, 1.2349, 2.9951, 3.071, 12.43])
def test_buy_is_never_below_and_sell_never_above_the_unrounded_price(theo):
    rq = _rq(theo, 0.25)
    for aggression in (0.0, 0.25, 0.5, 0.75, 1.0):
        lo, hi = rq.band
        want_buy = lo + (hi - lo) * aggression
        want_sell = lo + (hi - lo) * (1.0 - aggression)
        assert rq.limit_price("buy", aggression) >= want_buy - 1e-9
        assert rq.limit_price("sell", aggression) <= want_sell + 1e-9
