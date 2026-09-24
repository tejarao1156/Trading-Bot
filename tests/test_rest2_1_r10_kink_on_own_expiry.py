"""BLIND-RUN-REST2, survivor 104: R10 judged a candidate by the wrong expiry.

R10 used to ask only whether the term structure's own front -- the nearest
expiry with a reading at all -- was kinked, and then refuse a candidate
inside a fixed ``asof + 1`` day window of *today*. On TSLA's Monday /
Wednesday / Friday expiry calendar that front reading is routinely a 0DTE
print nobody can buy, while the real, tradeable event premium sits on the
first buyable expiry a day or two later -- a distance the fixed window never
reaches, because it never asked about the candidate's own reading at all.

Measured (the case the fix's own docstring cites): Monday IV 0.90 (0DTE,
unbuyable), Wednesday 0.75, Friday and the following Monday both 0.45 --
Wednesday's own reading is 30 points above what is priced behind it, and the
old rule passed it every time.
"""
import datetime as dt

from tbot.config import load_config
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RuleContext, r10_event_guard
from tests.test_risk_rules import account, quote

TRADING_TS = dt.datetime(2026, 9, 21, 11, 0, tzinfo=ET)   # a Monday, mid-session
ASOF = dt.date(2026, 9, 21)
MON = ASOF
WED = dt.date(2026, 9, 23)
FRI = dt.date(2026, 9, 25)
NEXT_MON = dt.date(2026, 9, 28)


def _ctx(**kw) -> RuleContext:
    base = dict(account=account(), config=load_config(env={}), now=TRADING_TS,
                asof=ASOF)
    base.update(kw)
    return RuleContext(**base)


def _intent(expiry: dt.date, occ: str) -> OrderIntent:
    q = quote(expiry=expiry, occ_symbol=occ)
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=q.ask,
        submitted_at=TRADING_TS, profit_target=1000.0, quote_age_s=60.0,
        underlying_age_s=5.0)


def test_r10_rejects_a_buyable_expiry_kinked_behind_an_unbuyable_front():
    curve = ((MON, 0.90), (WED, 0.75), (FRI, 0.45), (NEXT_MON, 0.45))
    ctx = _ctx(front_iv=0.90, baseline_iv=0.45, iv_curve=curve)
    intent = _intent(WED, "TSLA260923C00380000")

    verdict = r10_event_guard(intent, ctx)

    assert not verdict.passed, (
        "a genuinely kinked, buyable Wednesday contract passed R10 because "
        "the rule only ever asked about the term structure's own front "
        "expiry, not the candidate's own reading")


def test_r10_still_allows_a_calm_expiry_beside_a_kinked_front():
    """Requirement zero: the sharper test must not cost a legitimate trade.

    Friday's own reading (0.45) is flat against what is behind it (0.45),
    even though the term structure's front (Monday, 0.90) is kinked.
    """
    curve = ((MON, 0.90), (WED, 0.75), (FRI, 0.45), (NEXT_MON, 0.45))
    ctx = _ctx(front_iv=0.90, baseline_iv=0.45, iv_curve=curve)
    intent = _intent(FRI, "TSLA260925C00380000")

    verdict = r10_event_guard(intent, ctx)

    assert verdict.passed, str(verdict)


def test_r10_still_rejects_the_original_one_day_case():
    """The original, narrower defect stays fixed: a candidate expiring
    tomorrow, with no per-expiry curve at all, is still judged on the
    aggregate front/baseline fallback."""
    front = quote(expiry=dt.date(2026, 9, 22), occ_symbol="TSLA260922C00380000")
    intent = OrderIntent(
        legs=[Leg(quote=front, side=Side.BUY)], quantity=1,
        limit_price=front.ask, submitted_at=TRADING_TS, profit_target=1000.0,
        quote_age_s=60.0, underlying_age_s=5.0)
    ctx = _ctx(front_iv=0.724, baseline_iv=0.445)

    verdict = r10_event_guard(intent, ctx)

    assert not verdict.passed, str(verdict)
