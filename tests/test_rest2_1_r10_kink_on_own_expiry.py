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
NEXT_WED = dt.date(2026, 9, 30)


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

    **The decorative-test defect (REST2-1 round 2, B1).** The own-expiry
    branch only runs when at least two expiries are priced behind the
    candidate (``len(behind) >= 2`` in ``r10_event_guard``). With only
    ``NEXT_MON`` behind Friday, that branch never ran here, and the
    assertion below passed through the *fallback* front/baseline test
    instead -- which does not read the candidate's own expiry at all, so
    this test could not tell the own-expiry branch's correct "no kink" from
    a bug that always allows through. A curve with a second expiry behind
    Friday forces the own-expiry branch to actually judge this candidate.
    """
    curve = ((MON, 0.90), (WED, 0.75), (FRI, 0.45), (NEXT_MON, 0.45),
             (NEXT_WED, 0.45))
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


def test_an_intent_with_no_legs_raised_inside_r10():
    """REST2-1 round 2, N4: a leg-less intent must refuse cleanly, not raise.

    ``front = min(leg.quote.expiry for leg in intent.legs)`` is now the
    first thing ``r10_event_guard`` computes, unconditionally -- unlike the
    original rule, which only reached that line after the aggregate
    front/baseline kink test had already passed, so a leg-less intent
    almost never got there. ``evaluate`` runs every rule over whatever
    intent it is handed, with no upstream guarantee that ``intent.legs`` is
    non-empty, and this repository's own rule is that a cycle never raises.
    A ``ValueError`` out of ``min()`` on an empty generator, uncaught inside
    the risk gate, is exactly that.
    """
    intent = OrderIntent(legs=[], quantity=1, limit_price=1.0,
                         submitted_at=TRADING_TS, profit_target=1000.0,
                         quote_age_s=60.0, underlying_age_s=5.0)
    ctx = _ctx(front_iv=0.90, baseline_iv=0.45,
              iv_curve=((MON, 0.90), (WED, 0.75), (FRI, 0.45)))

    verdict = r10_event_guard(intent, ctx)

    assert not verdict.passed
    assert verdict.rule == "R10"
