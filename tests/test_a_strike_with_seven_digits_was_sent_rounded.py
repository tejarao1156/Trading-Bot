"""A strike with seven significant digits was sent to the venue rounded.

Both contract builders -- ``_resolve_contract`` for an entry and
``_protective_contract`` for the standing sell -- wrote ``strike_price`` with
``f"{strike:g}"``, and ``:g`` keeps six significant digits:
``f"{1037.125:g}"`` is ``'1037.12'`` and ``f"{1233.333:g}"`` is ``'1233.33'``.
The round-trip guard above each one checks the *parsed float* against the OCC
symbol, not the string that is sent, so it passed while the order named a
different strike -- a 417 at best, a different listed contract at worst, and on
the standing-sell path a SELL_TO_CLOSE of a contract the account does not hold.

Not reachable on TSLA's grid today: it needs a strike of 1000 or more with
three decimals, which is an adjusted contract after a corporate action. The
strings the venue has actually accepted -- ``"360"``, ``"2.5"`` -- are pinned
below so the fix cannot move them.
"""
import datetime as dt

import pytest

from tbot.data.chain import OptionQuote, occ_symbol
from tbot.risk.order import Leg, Side
from tests.test_unsettled_ghost_clears import FakeVenue, broker


def _quote(strike: float) -> OptionQuote:
    expiry = dt.date(2026, 10, 16)
    return OptionQuote(
        occ_symbol=occ_symbol("TSLA", expiry, "C", strike), root="TSLA",
        expiry=expiry, right="C", strike=strike,
        bid=1.0, ask=1.1, bid_size=10, ask_size=10, last=1.05, volume=10,
        open_interest=10, iv=0.5, delta=0.4, gamma=0.01, theta=-0.1, vega=0.1)


@pytest.mark.parametrize("strike, sent", [
    (1037.125, "1037.125"),
    (1233.333, "1233.333"),
    (360.0, "360"),       # the shape the sandbox accepted on 2026-09-14
    (2.5, "2.5"),
    (12.5, "12.5"),
    (0.5, "0.5"),
])
def test_a_strike_with_seven_digits_was_sent_rounded(strike, sent):
    b = broker(FakeVenue())
    entry = b._leg_payload(Leg(quote=_quote(strike), side=Side.BUY))
    assert entry["strike_price"] == sent

    standing = b._protective_contract(_quote(strike).occ_symbol)
    assert standing["strike_price"] == sent
