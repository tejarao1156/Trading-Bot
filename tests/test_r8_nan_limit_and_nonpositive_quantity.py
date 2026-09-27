"""Regression tests for OPEN-2026-09-27 survivors[28] (TI-13).

R8 ("limit orders only") is the house's first rule, and read only
``order_type`` and ``limit_price <= 0``. Two shapes sailed straight through
it and every other rule with no failed verdict at all:

* A NaN limit price. ``nan <= 0`` is False under IEEE 754, so the existing
  "must be positive" check never fires on a NaN -- it needs an explicit
  finiteness check.
* A quantity of zero or -1. R8 never looked at ``quantity`` at all, and a
  negative quantity makes ``net_debit`` negative, which would let R2, R14,
  R15 and R16 pass vacuously on a producer regression (each of those reads a
  magnitude derived from ``net_debit`` or ``quantity``, not a sign-checked
  one).

Every producer today refuses both shapes before they reach ``evaluate``, and
the Webull adapter refuses them again (``webull.py:1302`` and ``:1331``), so
this is defence in depth, not the first line of defense against a live
order -- but the whole point of R8 is to be the rule that a producer
regression cannot get past.
"""
import datetime as dt
import math

from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import AccountState, Leg, OrderIntent, Side
from tbot.risk.rules import RuleContext, evaluate

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
ASOF = dt.date(2026, 9, 3)


def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260918C00380000", root="TSLA", expiry=dt.date(2026, 9, 18),
        right="C", strike=405.0, bid=1.38, ask=1.42, bid_size=50, ask_size=50,
        last=1.40, volume=1000, open_interest=3000, iv=0.45, delta=0.12,
        gamma=0.01, theta=-0.6, vega=0.3,
    )
    base.update(kw)
    return OptionQuote(**base)


def account(**kw) -> AccountState:
    base = dict(equity=5000.0, cash=5000.0, buying_power=5000.0,
                account_type="margin", friction_spent_today=0.0,
                maintenance_excess=5000.0, open_positions=0)
    base.update(kw)
    return AccountState(**base)


def ctx(**kw) -> RuleContext:
    base = dict(account=account(), config=load_config(env={}), now=TRADING_TS, asof=ASOF)
    base.update(kw)
    return RuleContext(**base)


def single_leg(**kw) -> OrderIntent:
    q = kw.pop("quote", quote())
    base = dict(
        legs=[Leg(quote=q, side=Side.BUY)],
        quantity=1,
        limit_price=1.42,
        submitted_at=TRADING_TS,
        profit_target=1000.0,
        quote_age_s=60.0,
        underlying_age_s=5.0,
    )
    base.update(kw)
    return OrderIntent(**base)


def test_r8_a_nan_limit_price_survived_the_nonpositive_check():
    """``nan <= 0`` is False, so a NaN limit used to read as a passing R8 --
    and as a passing *everything*, since no other rule checked finiteness."""
    d = evaluate(single_leg(limit_price=float("nan")), ctx())
    assert "R8" in d.reason_codes
    assert not d.allowed


def test_r8_a_zero_quantity_passed_every_rule():
    d = evaluate(single_leg(quantity=0), ctx())
    assert "R8" in d.reason_codes
    assert not d.allowed


def test_r8_a_negative_quantity_passed_every_rule():
    """A negative quantity makes ``net_debit`` negative, which would let
    magnitude-based rules (R2, R14, R15, R16) pass vacuously on a producer
    regression -- R8 is the rule meant to stop that before it reaches them."""
    d = evaluate(single_leg(quantity=-1), ctx())
    assert "R8" in d.reason_codes
    assert not d.allowed


def test_r8_still_accepts_a_clean_single_leg():
    """Requirement zero, run in both directions: the fix must refuse nothing
    that a legitimate order shape already clears."""
    d = evaluate(single_leg(), ctx())
    assert d.allowed, str(d)


def test_r8_still_accepts_a_normal_multi_contract_order():
    """A quantity greater than one must keep passing R8 -- the new check is
    ``<= 0``, not a reversion to a single-contract-only gate."""
    v = next(v for v in evaluate(single_leg(quantity=3), ctx()).verdicts if v.rule == "R8")
    assert v.passed, str(v)


def test_isfinite_itself_rejects_nan_and_inf_but_not_ordinary_prices():
    # Sanity check on the primitive the fix relies on, independent of R8.
    assert not math.isfinite(float("nan"))
    assert not math.isfinite(float("inf"))
    assert math.isfinite(1.42)
