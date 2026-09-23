"""R12's coverage test let one long leg cover any number of shorts.

``OrderIntent.has_uncovered_short`` asked, for each short leg in turn, whether
*some* long leg of the same right and expiry existed with a ratio at least its
own. It never consumed that long, so in ``[BUY C380, SELL C390, SELL C400]``
both shorts found the same C380 and both counted as covered. Probed on the
blind run of 2026-09-22: ``has_uncovered_short`` False, R12
``Verdict(passed=True)`` -- a 1x2 ratio spread whose second short is naked,
which is the unbounded-loss position R12's docstring exists to forbid.

Latent today, because every production intent is a single BUY leg; it becomes
a money defect on the first multi-leg proposer. Found as survivors[16] of
``docs/audit/BLIND-RUN-BCD-W1.json``.

Requirement zero is tested in the other direction too: every shape that really
is covered -- a vertical, two longs for two shorts, one long at ratio 2 for two
shorts, a call and a put vertical side by side, a plain long -- must still pass.
"""
import datetime as dt

from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import AccountState, Leg, OrderIntent, Side
from tbot.risk.rules import RuleContext, evaluate

TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 9, 18)


def _q(strike: float, right: str = "C", expiry: dt.date = EXPIRY) -> OptionQuote:
    occ = f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}"
    return OptionQuote(
        occ_symbol=occ, root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=1.38, ask=1.42, bid_size=50, ask_size=50, last=1.40, volume=1000,
        open_interest=3000, iv=0.45, delta=0.12, gamma=0.01, theta=-0.6, vega=0.3,
    )


def _intent(*legs: Leg) -> OrderIntent:
    return OrderIntent(
        legs=list(legs), quantity=1, limit_price=0.5, submitted_at=TS,
        profit_target=3000.0, quote_age_s=60.0, underlying_age_s=5.0,
    )


def _r12(intent: OrderIntent):
    ctx = RuleContext(
        account=AccountState(equity=5000.0, cash=5000.0, buying_power=5000.0,
                             maintenance_excess=5000.0),
        config=load_config(env={}), now=TS, asof=TS.date(),
    )
    return next(v for v in evaluate(intent, ctx).verdicts if v.rule == "R12")


def buy(strike, right="C", ratio=1, expiry=EXPIRY):
    return Leg(quote=_q(strike, right, expiry), side=Side.BUY, ratio=ratio)


def sell(strike, right="C", ratio=1, expiry=EXPIRY):
    return Leg(quote=_q(strike, right, expiry), side=Side.SELL, ratio=ratio)


# ---------------------------------------------------------------- the defect
def test_one_long_leg_was_counted_as_covering_two_short_legs():
    ratio_spread = _intent(buy(380), sell(390), sell(400))
    assert ratio_spread.has_uncovered_short is True
    assert _r12(ratio_spread).passed is False


def test_two_longs_do_not_cover_three_shorts_split_across_legs():
    order = _intent(buy(380), buy(385), sell(390), sell(395), sell(400))
    assert order.has_uncovered_short is True
    assert _r12(order).passed is False


def test_a_short_leg_with_a_nonpositive_ratio_cannot_cancel_another_short():
    # A summed coverage count must not let a malformed short subtract from the
    # shorts: the order below holds a naked C390 and no long at all.
    order = _intent(sell(390), sell(400, ratio=-1))
    assert order.has_uncovered_short is True
    zero = _intent(buy(380), sell(390), sell(400, ratio=0))
    assert zero.has_uncovered_short is True


# ------------------------------------------- requirement zero: still passes
def test_a_plain_long_single_leg_still_has_no_uncovered_short():
    order = _intent(buy(405))
    assert order.has_uncovered_short is False
    assert _r12(order).passed is True


def test_a_one_by_one_vertical_is_still_covered():
    order = _intent(buy(380), sell(400))
    assert order.has_uncovered_short is False
    assert _r12(order).passed is True


def test_two_longs_still_cover_two_shorts():
    order = _intent(buy(380), buy(385), sell(390), sell(400))
    assert order.has_uncovered_short is False
    assert _r12(order).passed is True


def test_one_long_at_ratio_two_still_covers_two_shorts():
    order = _intent(buy(380, ratio=2), sell(390), sell(400))
    assert order.has_uncovered_short is False
    assert _r12(order).passed is True


def test_a_call_vertical_and_a_put_vertical_together_are_still_covered():
    condor = _intent(buy(380, "P"), sell(390, "P"), sell(410), buy(420))
    assert condor.has_uncovered_short is False
    assert _r12(condor).passed is True


# -------------------------------- the existing boundaries it must not loosen
def test_a_long_of_the_other_right_still_does_not_cover_a_short():
    order = _intent(buy(380, "P"), sell(400, "C"))
    assert order.has_uncovered_short is True


def test_a_long_of_another_expiry_still_does_not_cover_a_short():
    order = _intent(buy(380, expiry=dt.date(2026, 10, 16)), sell(400))
    assert order.has_uncovered_short is True


def test_a_one_by_two_by_ratio_is_still_uncovered():
    order = _intent(buy(380), sell(390, ratio=2))
    assert order.has_uncovered_short is True


def test_a_malformed_long_ratio_does_not_make_a_long_only_order_uncovered():
    assert _intent(buy(380, ratio=-1)).has_uncovered_short is False
    assert _intent(buy(380, ratio=-1), sell(400)).has_uncovered_short is True
