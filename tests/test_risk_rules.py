"""Every rule R1-R14 has a test that rejects a violating order.

This is the Phase 5 acceptance criterion. A rule without a test that actually
fires is a rule that will quietly stop working.
"""
import datetime as dt

import pytest

from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import AccountState, Leg, OrderIntent, OrderType, Side
from tbot.risk.rules import RULES, RuleContext, evaluate

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)   # a Thursday, mid-session
ASOF = dt.date(2026, 9, 3)


def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260918C00380000", root="TSLA", expiry=dt.date(2026, 9, 18),
        # ~$140 per contract: what the operator's $150 per-contract cap actually reaches on
        # the live chain. The spread is $0.02 (1.39 / 1.41, $2.00 of round-trip friction), not
        # the $0.04 it was until 2026-10-05: since the operator's override (multiple 4, a $12
        # quick-profit tier) R6 refuses a contract with more than $3.00 of friction, and the
        # fixture every "clean" order is built on has to clear the rules that ship. The mid
        # (1.40) is unchanged. A test about a WIDE spread says so with its own bid and ask.
        right="C", strike=405.0, bid=1.39, ask=1.41, bid_size=50, ask_size=50,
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


def debit_spread(width=20.0, **kw) -> OrderIntent:
    lo = quote(strike=380.0, occ_symbol="TSLA260918C00380000", bid=1.38, ask=1.42)
    hi = quote(strike=380.0 + width, occ_symbol="TSLA260918C00400000",
               bid=0.60, ask=0.62, delta=0.06, last=0.61)
    base = dict(
        legs=[Leg(quote=lo, side=Side.BUY), Leg(quote=hi, side=Side.SELL)],
        quantity=1,
        limit_price=0.82,
        submitted_at=TRADING_TS,
        profit_target=3000.0,
        quote_age_s=60.0,
        underlying_age_s=5.0,
    )
    base.update(kw)
    return OrderIntent(**base)


# ------------------------------------------------------------------ baseline
def test_a_clean_single_leg_passes_every_rule():
    d = evaluate(single_leg(), ctx())
    assert d.allowed, str(d)


def test_a_clean_wide_debit_spread_passes():
    d = evaluate(debit_spread(), ctx())
    assert d.allowed, str(d)


def test_every_rule_reports_a_verdict():
    d = evaluate(single_leg(), ctx())
    assert len(d.verdicts) == len(RULES)
    assert len({v.rule for v in d.verdicts}) == len(RULES)


# ------------------------------------------------------------ rule by rule
def test_r1_rejects_a_spread_in_a_cash_account():
    d = evaluate(debit_spread(), ctx(account=account(account_type="cash")))
    assert "R1" in d.reason_codes


def test_r1_rejects_a_spread_below_the_margin_floor():
    d = evaluate(debit_spread(), ctx(account=account(equity=1500.0, cash=1500.0,
                                                     buying_power=1500.0,
                                                     maintenance_excess=1500.0)))
    assert "R1" in d.reason_codes


def test_r2_rejects_a_position_over_a_quarter_of_capital():
    d = evaluate(single_leg(limit_price=14.00, quantity=1), ctx())
    assert "R2" in d.reason_codes or "R16" in d.reason_codes   # over both caps


def test_r3_rejects_a_cheap_contract():
    """Measured: options under $0.25 have a median spread of 100% of mid."""
    d = evaluate(single_leg(quote=quote(bid=0.10, ask=0.25, last=0.18)), ctx())
    assert "R3" in d.reason_codes


def test_r3_premium_floor_on_the_short_leg_would_refuse_every_wide_debit_spread():
    """The short leg of a wide spread is always cheaper. A blanket floor would
    make the very instrument the friction data recommends impossible.

    This test used the ``debit_spread`` fixture, whose short leg is 0.60/0.62
    -- mid $0.61, already above the $0.50 floor -- so it passed with the
    exemption deleted (mutant ``if mid < min_prem:`` survived the full suite).
    The short leg here is sized from config to sit *below* the premium floor
    while staying inside the spread and open-interest limits, so the only thing
    between it and an R3 refusal is the short-leg exemption.
    """
    cfg = load_config(env={})
    mid = cfg["min_premium"] * 0.6
    half = mid * cfg["max_spread_fraction"] * 0.25      # spread well inside the limit
    cheap = dict(strike=400.0, occ_symbol="TSLA260918C00400000",
                 bid=round(mid - half, 4), ask=round(mid + half, 4), last=mid,
                 delta=0.04, open_interest=cfg["min_open_interest"] * 5)
    assert quote(**cheap).mid < cfg["min_premium"], "fixture no longer below the floor"

    lo = quote(strike=380.0, occ_symbol="TSLA260918C00380000", bid=1.38, ask=1.42)
    spread = debit_spread(legs=[Leg(quote=lo, side=Side.BUY),
                                Leg(quote=quote(**cheap), side=Side.SELL)],
                          limit_price=round(1.42 - (mid - half), 2))
    v = next(v for v in evaluate(spread, ctx()).verdicts if v.rule == "R3")
    assert v.passed, f"R3 refused a spread whose only sub-floor leg is the short one: {v}"

    # The other direction: the same contract bought outright is still refused,
    # so the floor itself has not been switched off to make the above pass.
    bought = single_leg(quote=quote(**cheap), limit_price=round(mid + half, 2))
    assert "R3" in evaluate(bought, ctx()).reason_codes


def test_r3_still_rejects_an_illiquid_short_leg():
    lo = quote(strike=380.0)
    hi = quote(strike=400.0, occ_symbol="TSLA260918C00400000",
               bid=2.38, ask=2.45, delta=0.25, open_interest=10)
    intent = OrderIntent(
        legs=[Leg(quote=lo, side=Side.BUY), Leg(quote=hi, side=Side.SELL)],
        quantity=1, limit_price=3.2, submitted_at=TRADING_TS, profit_target=3000.0,
    )
    assert "R3" in evaluate(intent, ctx()).reason_codes


def test_r3_rejects_a_wide_spread():
    d = evaluate(single_leg(quote=quote(bid=1.30, ask=1.50)), ctx())
    assert "R3" in d.reason_codes


def test_r3_rejects_thin_open_interest():
    d = evaluate(single_leg(quote=quote(open_interest=50)), ctx())
    assert "R3" in d.reason_codes


def test_r3_rejects_a_one_sided_quote():
    d = evaluate(single_leg(quote=quote(bid=0.0)), ctx())
    assert "R3" in d.reason_codes


def test_r4_rejects_a_delta_below_the_band():
    """The band widened to 0.08 to match what a $150 cap can reach, but a
    contract below even that is a lottery ticket."""
    d = evaluate(single_leg(quote=quote(delta=0.03)), ctx())
    assert "R4" in d.reason_codes


def test_r4_rejects_a_deep_in_the_money_single_leg():
    d = evaluate(single_leg(quote=quote(delta=0.92)), ctx())
    assert "R4" in d.reason_codes


def test_r4_does_not_apply_to_spreads():
    v = next(v for v in evaluate(debit_spread(), ctx()).verdicts if v.rule == "R4")
    assert v.passed


def test_r5_rejects_a_narrow_spread():
    """Measured: a $2-3 wide spread loses 66% of max profit to friction."""
    d = evaluate(debit_spread(width=2.0), ctx())
    assert "R5" in d.reason_codes


def test_r5_rejects_an_overly_wide_spread():
    d = evaluate(debit_spread(width=50.0), ctx())
    assert "R5" in d.reason_codes


def test_r6_rejects_a_target_below_the_multiple_of_friction():
    """Updated 2026-10-05 (QUICK-PROFIT; was "ten times friction"). Friction on the clean
    fixture contract is $2, the multiple is 4, so a $5 target is only 2.5x it."""
    d = evaluate(single_leg(profit_target=5.0), ctx())
    assert "R6" in d.reason_codes


def test_r6_accepts_a_target_that_clears_the_multiple_of_friction():
    """Updated 2026-10-05 (was a $50 target against $4 friction at ten times). The target R6
    tests is the smallest of the stated one, the ladder's +50% and the $12 quick-profit tier,
    so a $50 stated target is judged as $12: 6x the clean contract's $2 of friction."""
    v = next(v for v in evaluate(single_leg(profit_target=50.0), ctx()).verdicts
             if v.rule == "R6")
    assert v.passed, "a $12 effective target against $2 friction is 6x, comfortably clear"


def test_r6_rejects_a_missing_target():
    d = evaluate(single_leg(profit_target=None), ctx())
    assert "R6" in d.reason_codes


def test_r7_rejects_once_the_daily_friction_budget_is_spent():
    """Spent up to a dollar short of the budget, derived rather than written.

    This held a literal $124, which was a dollar under 2.5% of the $5,000
    account these helpers build. When the fraction moved to 4.0% for the
    $1,000 account the budget became $200, the same $124 was comfortably
    inside it, and a test named for a rejection stopped exercising one while
    still passing for the trade it allowed.
    """
    cfg = load_config(env={})
    acct = account()
    almost_spent = (acct.equity * cfg["daily_friction_budget_fraction"]) - 1.0
    d = evaluate(single_leg(),
                 ctx(account=account(friction_spent_today=almost_spent)))
    assert "R7" in d.reason_codes


def test_r7_allows_the_first_trade_of_the_day():
    v = next(v for v in evaluate(single_leg(), ctx()).verdicts if v.rule == "R7")
    assert v.passed


def test_r8_rejects_a_market_order():
    d = evaluate(single_leg(order_type=OrderType.MARKET), ctx())
    assert "R8" in d.reason_codes


def test_r8_rejects_a_nonpositive_limit():
    d = evaluate(single_leg(limit_price=0.0), ctx())
    assert "R8" in d.reason_codes


def test_r9_rejects_a_stale_underlying():
    d = evaluate(single_leg(underlying_age_s=300.0), ctx())
    assert "R9" in d.reason_codes


def test_r9_rejects_a_stale_chain():
    d = evaluate(single_leg(quote_age_s=2000.0), ctx())
    assert "R9" in d.reason_codes


def test_r10_rejects_buying_into_a_volatility_kink():
    """Measured: the 1-day expiry priced 72.4% against 44% for later expiries."""
    front = quote(expiry=dt.date(2026, 9, 4), occ_symbol="TSLA260904C00380000")
    d = evaluate(single_leg(quote=front), ctx(front_iv=0.724, baseline_iv=0.445))
    assert "R10" in d.reason_codes


def test_r10_allows_a_later_expiry_during_a_kink():
    d = evaluate(single_leg(), ctx(front_iv=0.724, baseline_iv=0.445))
    v = next(v for v in d.verdicts if v.rule == "R10")
    assert v.passed


def test_r10_is_inert_without_a_term_structure():
    v = next(v for v in evaluate(single_leg(), ctx()).verdicts if v.rule == "R10")
    assert v.passed


def test_r11_rejects_opening_a_zero_dte_position_late():
    today = quote(expiry=ASOF, occ_symbol="TSLA260903C00380000")
    late = dt.datetime(2026, 9, 3, 15, 30, tzinfo=ET)
    d = evaluate(single_leg(quote=today, submitted_at=late), ctx(now=late))
    assert "R11" in d.reason_codes


def test_r11_allows_a_zero_dte_position_early():
    today = quote(expiry=ASOF, occ_symbol="TSLA260903C00380000")
    early = dt.datetime(2026, 9, 3, 10, 0, tzinfo=ET)
    d = evaluate(single_leg(quote=today, submitted_at=early), ctx(now=early))
    v = next(v for v in d.verdicts if v.rule == "R11")
    assert v.passed


def test_r11_cutoff_scales_on_an_early_close_day():
    """A 13:00 close needs a proportionally earlier cutoff, not the same clock time."""
    day = dt.date(2026, 11, 27)
    today = quote(expiry=day, occ_symbol="TSLA261127C00380000")
    noon = dt.datetime(2026, 11, 27, 12, 30, tzinfo=ET)
    d = evaluate(single_leg(quote=today, submitted_at=noon), ctx(now=noon, asof=day))
    assert "R11" in d.reason_codes


def test_r12_rejects_an_uncovered_short():
    naked = OrderIntent(
        legs=[Leg(quote=quote(), side=Side.SELL)],
        quantity=1, limit_price=4.5, submitted_at=TRADING_TS, profit_target=1000.0,
    )
    d = evaluate(naked, ctx())
    assert "R12" in d.reason_codes


def test_r12_accepts_a_short_leg_covered_by_a_long_of_the_same_expiry():
    v = next(v for v in evaluate(debit_spread(), ctx()).verdicts if v.rule == "R12")
    assert v.passed


def test_r12_rejects_a_short_covered_only_by_a_different_expiry():
    lo = quote(strike=380.0, expiry=dt.date(2026, 9, 18))
    hi = quote(strike=400.0, expiry=dt.date(2026, 10, 16),
               occ_symbol="TSLA261016C00400000", bid=2.3, ask=2.45, delta=0.25)
    calendar = OrderIntent(
        legs=[Leg(quote=lo, side=Side.BUY), Leg(quote=hi, side=Side.SELL)],
        quantity=1, limit_price=4.9, submitted_at=TRADING_TS, profit_target=3000.0,
    )
    assert "R12" in evaluate(calendar, ctx()).reason_codes


def test_r13_rejects_a_holiday():
    hol = dt.datetime(2026, 7, 3, 11, 0, tzinfo=ET)
    d = evaluate(single_leg(submitted_at=hol), ctx(now=hol))
    assert "R13" in d.reason_codes


def test_r13_rejects_after_the_close():
    late = dt.datetime(2026, 9, 3, 16, 0, tzinfo=ET)
    d = evaluate(single_leg(submitted_at=late), ctx(now=late))
    assert "R13" in d.reason_codes


def test_r13_rejects_a_weekend():
    sat = dt.datetime(2026, 9, 5, 11, 0, tzinfo=ET)
    d = evaluate(single_leg(submitted_at=sat), ctx(now=sat))
    assert "R13" in d.reason_codes


def test_r14_rejects_beyond_buying_power():
    d = evaluate(single_leg(), ctx(account=account(buying_power=100.0)))
    assert "R14" in d.reason_codes


def test_r14_rejects_an_order_creating_a_margin_deficit():
    d = evaluate(single_leg(), ctx(account=account(maintenance_excess=100.0)))
    assert "R14" in d.reason_codes


# ------------------------------------------------------------------ engine
def test_all_rules_run_even_after_one_fails():
    """A rejection log naming only the first problem makes debugging harder."""
    bad = single_leg(order_type=OrderType.MARKET, profit_target=1.0,
                     quote=quote(open_interest=1))
    d = evaluate(bad, ctx())
    assert len(d.verdicts) == len(RULES)
    assert len(d.failures) >= 3


def test_stop_early_short_circuits_when_asked():
    bad = single_leg(submitted_at=dt.datetime(2026, 7, 3, 11, 0, tzinfo=ET))
    d = evaluate(bad, ctx(now=dt.datetime(2026, 7, 3, 11, 0, tzinfo=ET)), stop_early=True)
    assert len(d.verdicts) == 1
    assert not d.allowed


def test_decision_renders_its_reasons():
    d = evaluate(single_leg(profit_target=1.0), ctx())
    assert "REJECTED" in str(d)
    assert "R6" in str(d)


def test_friction_accounts_for_both_legs_of_a_spread():
    """A spread crosses two markets, which is why width matters."""
    one = single_leg().round_trip_friction()
    two = debit_spread().round_trip_friction()
    assert two > one


# --------------------------------------------------- R15 concurrent exposure
def test_r15_caps_the_number_of_open_positions():
    """Derived from the configured limit, not hardcoded beside it.

    This read `open_positions=3` against a limit of 1, and went on passing when
    the limit became 2. At 4 it finally stopped exercising R15 at all and the
    refusal came back R16 -- a test named after one rule asserting another. The
    slot count has moved three times in two days ($500 float -> $1,000 float ->
    the operator's multi-position mandate); the test now moves with it.
    """
    limit = load_config(env={})["max_concurrent_positions"]
    d = evaluate(single_leg(), ctx(account=account(open_positions=limit)))
    assert "R15" in d.reason_codes, (
        f"R15 did not fire with {limit} of {limit} slots taken; got {d.reason_codes}")

    room = evaluate(single_leg(), ctx(account=account(open_positions=limit - 1)))
    assert "R15" not in room.reason_codes, "R15 refused a position there was room for"


def test_r15_caps_total_deployed_capital():
    """Four positions each inside the 25% per-position cap together committed
    88% of the account. A per-position limit says nothing about the portfolio.
    """
    cfg = load_config(env={})
    equity = 5000.0
    # Deployed is equity minus cash, so size the cash to sit just OVER the
    # configured ceiling whatever that ceiling is. Hardcoding "deployed = 4500"
    # tested a 60% ceiling and silently stopped testing anything when the
    # ceiling moved to 95%.
    over = cfg["max_total_exposure_fraction"] + 0.02
    nearly_full = account(equity=equity, cash=equity * (1.0 - over),
                          buying_power=equity, maintenance_excess=equity,
                          open_positions=1)
    d = evaluate(single_leg(), ctx(account=nearly_full))
    assert "R15" in d.reason_codes, (
        f"R15 did not fire at {over:.0%} deployed against a "
        f"{cfg['max_total_exposure_fraction']:.0%} ceiling; got {d.reason_codes}")


def test_r15_ignoring_the_arriving_orders_debit_lets_it_push_past_the_ceiling():
    """The account sits *under* the ceiling and this order is what takes it over.

    ``test_r15_caps_total_deployed_capital`` starts the account already over
    the ceiling, so it cannot tell whether R15 counts the order it is judging:
    mutant ``deployed + intent.net_debit > ...`` -> ``deployed > ...`` survived
    the full suite. That is exactly the 88% case -- each order looked fine
    against what was already deployed.
    """
    cfg = load_config(env={})
    equity = 5000.0
    ceiling = equity * cfg["max_total_exposure_fraction"]
    order = single_leg()
    assert order.net_debit > 100.0, "fixture order too small to cross a $100 gap"

    def with_headroom(headroom: float) -> AccountState:
        return account(equity=equity, cash=equity - (ceiling - headroom),
                       buying_power=equity, maintenance_excess=equity,
                       open_positions=1)

    # $100 of room, $142 order: under the ceiling before, over it after.
    tight = with_headroom(100.0)
    assert tight.equity - tight.cash < ceiling
    d = evaluate(order, ctx(account=tight))
    assert "R15" in d.reason_codes, (
        f"R15 let a ${order.net_debit:,.0f} order through ${100:,.0f} of headroom "
        f"under a {cfg['max_total_exposure_fraction']:.0%} ceiling; got {d.reason_codes}")

    # The other direction: with room for the order, R15 must not refuse it.
    roomy = with_headroom(order.net_debit + 50.0)
    v = next(v for v in evaluate(order, ctx(account=roomy)).verdicts if v.rule == "R15")
    assert v.passed, f"R15 refused an order that fits under the ceiling: {v}"


def test_r15_allows_an_empty_account():
    v = next(v for v in evaluate(single_leg(), ctx()).verdicts if v.rule == "R15")
    assert v.passed


# ------------------------------------------------- R16 operator limits
def test_r16_rejects_a_contract_over_the_per_contract_cap():
    """Derived from config rather than hardcoded.

    This test asserted a $5.70 ask against a $150 cap. The cap has since been
    raised twice on measured evidence, and each time the literal quietly stopped
    testing anything -- $570 is comfortably inside an $800 limit. A limit test
    written in absolute numbers stops being a limit test the first time the
    limit moves.
    """
    cap = load_config(env={})["max_cost_per_contract"]
    over = (cap / 100.0) + 1.0
    dear = quote(bid=over - 0.10, ask=over, last=over - 0.05)
    d = evaluate(single_leg(quote=dear, limit_price=over), ctx())
    assert "R16" in d.reason_codes

    inside = (cap / 100.0) - 1.0
    ok = quote(bid=inside - 0.10, ask=inside, last=inside - 0.05)
    assert "R16" not in evaluate(
        single_leg(quote=ok, limit_price=inside), ctx()).reason_codes


def test_r16_rejects_once_the_daily_budget_is_spent():
    """Also derived: the budget moved from $500 to $1,600 when it turned out
    $500 could not afford a single contract at the raised per-contract cap.

    This test used to spend the budget by setting ``cash = equity - budget``,
    which is not spending anything -- it is holding an open book worth that
    much, on any day, from any earlier session. It encoded the defect the rule
    had, so it is written against the day's spend instead.
    """
    budget = load_config(env={})["daily_trading_budget"]
    spent = account(equity=5000.0, cash=5000.0, buying_power=5000.0,
                    maintenance_excess=5000.0, spent_today=budget)
    d = evaluate(single_leg(), ctx(account=spent))
    assert "R16" in d.reason_codes


def test_r16_rejects_beyond_the_daily_trade_count():
    """1, at the operator's explicit instruction, 2026-10-19 (FRIDAY-MODE): "max 1 new trade per
    day". (15, 2026-10-13: "Max trades per day make it 15."; 20, 2026-09-17: "Max 20 trades.",
    until then.) The test derives its numbers from the shipped limit, so it holds at any count;
    the figures in the messages are the limit's own.

    It was 500 before this -- a count so large nothing in this bot's history
    had ever come close, so the rule fired on money alone
    (`daily_trading_budget`, the friction budget, the kill switch) and never on
    the count. It fires on the count now: a config that silently could not
    reject is worse than no config at all, so this derives the limit from
    `DEFAULTS` rather than hardcoding it, and would fail loudly if the two
    numbers ever drifted apart.
    """
    from tbot.config import DEFAULTS

    limit = DEFAULTS["max_trades_per_day"]
    assert limit == 1, "the operator's explicit ceiling moved; update it here too"
    busy = account(trades_today=limit)
    d = evaluate(single_leg(), ctx(account=busy))
    assert "R16" in d.reason_codes, f"the rule must fire at trade number {limit + 1}"

    room = account(trades_today=limit - 1)
    ok = evaluate(single_leg(), ctx(account=room))
    assert "R16" not in ok.reason_codes, f"trade number {limit} must not be refused on count"
    # and at the count it replaced, which a deployment that keeps the rollback row still runs
    fifteen = {**ctx().config, "max_trades_per_day": 15}
    assert "R16" in evaluate(single_leg(), ctx(config=fifteen,
                                               account=account(trades_today=15))).reason_codes
    assert "R16" not in evaluate(single_leg(), ctx(config=fifteen,
                                                   account=account(trades_today=14))).reason_codes


def test_r16_allows_a_normal_trade():
    v = next(v for v in evaluate(single_leg(), ctx()).verdicts if v.rule == "R16")
    assert v.passed


def test_r16_does_not_cap_the_short_leg_of_a_spread():
    """The cap is on what you pay, and a short leg is a credit."""
    v = next(v for v in evaluate(debit_spread(), ctx()).verdicts if v.rule == "R16")
    assert v.passed


# ================= R17 / R18: the two measured negative-expectancy trades
def test_r17_refuses_premium_held_through_a_scheduled_earnings():
    """The best-evidenced negative result this project has found.

    de Silva, Smith and So, Review of Finance 2026, over 32,758 quarterly
    announcements: at-the-money straddles underperform on high expected-
    announcement-volatility dates by 11%, **t = 19.55**, plus 9% of half-spread
    and 9% of sluggish closing. That t-statistic is an order of magnitude past
    the t >= 3.0 threshold Harvey, Liu and Zhu argue for once the number of
    trials in the literature is counted.

    A contract expiring after the announcement is held through it, which is the
    same exposure arriving by a different route -- so it is the contract's life
    that is tested, not merely today's date.
    """
    from tbot.data.events import TSLA_SCHEDULE
    from tbot.risk.rules import r17_no_premium_across_earnings

    nxt = next(e for e in TSLA_SCHEDULE if e.kind == "earnings")
    spanning = single_leg(quote=quote(expiry=nxt.when.date() + dt.timedelta(days=2)))
    v = r17_no_premium_across_earnings(spanning, ctx())
    assert not v.passed
    assert "announcement" in v.detail


def test_r17_allows_a_contract_that_expires_before_the_announcement():
    """The gate is about holding through the event, not about the calendar."""
    from tbot.data.events import TSLA_SCHEDULE
    from tbot.risk.rules import r17_no_premium_across_earnings

    nxt = next(e for e in TSLA_SCHEDULE if e.kind == "earnings")
    before = single_leg(quote=quote(expiry=nxt.when.date() - dt.timedelta(days=5)))
    assert r17_no_premium_across_earnings(before, ctx()).passed


def test_r17_refuses_a_new_position_inside_an_fomc_release_window():
    """TI-5 (BLIND-RUN-BCD-W6 survivors[42]): the macro branch of R17 --
    rules.py:855-871, refusing new premium for 13:30-15:30 ET around an FOMC
    statement -- had no test anywhere in the suite. A mutant that replaced its
    ``if event is not None and event.kind == "macro":`` guard with ``if False:``
    left all 3,800+ tests green, which is indistinguishable from the calendar
    silently having stopped mattering: exactly the failure mode R17's earnings
    half already paid to learn about (events.py's own docstring: "Until
    2026-09-15 there was no guard on it at all ... Nothing raised ... a rule
    that has stopped working reads exactly like a rule with nothing to
    object to").

    This does not touch the earnings/deliveries blackout above it -- that is
    covered by the two tests above this one -- only the macro branch, which is
    a different code path with its own message ("release window").
    """
    from tbot.data.events import MACRO_SCHEDULE
    from tbot.risk.rules import r17_no_premium_across_earnings

    fomc = next(e for e in MACRO_SCHEDULE if "FOMC" in e.name)
    v = r17_no_premium_across_earnings(single_leg(), ctx(now=fomc.when))
    assert not v.passed, "a new position was allowed inside the FOMC statement window"
    assert "release window" in v.detail


def test_r17_refuses_a_contract_expiring_on_the_announcement_date_itself():
    """TI-6 (BLIND-RUN-BCD-W6 survivors[43]): the boundary at rules.py:913,
    ``leg.quote.expiry >= announced_on``, had no test at the boundary itself --
    the two tests above this one use +2 days and -5 days. A mutant that
    weakened ``>=`` to ``>`` left the full suite green, which would let a
    contract expiring on the announcement date itself (still held *through*
    the after-the-close announcement, per the docstring above
    ``announced_on``) trade past R17 -- the same exposure the earnings-day
    Eastern-conversion fix at that line already exists to catch.
    """
    from tbot.data.events import TSLA_SCHEDULE
    from tbot.risk.rules import r17_no_premium_across_earnings

    nxt = next(e for e in TSLA_SCHEDULE if e.kind == "earnings")
    announced_on = nxt.when.astimezone(ET).date()
    same_day = single_leg(quote=quote(expiry=announced_on))
    v = r17_no_premium_across_earnings(same_day, ctx())
    assert not v.passed, "a contract expiring ON the announcement date was allowed through"
    assert "announcement" in v.detail


def test_r18_refuses_buying_an_option_that_expires_today():
    """Bogousslavsky and Muravyev (2025), 2.4 million verified brokerage round
    trips: 0DTE trades lose 4.71% relative to other option trades, t = -10.09,
    while non-0DTE trades earn +0.19% and are indistinguishable from zero.

    R11 previously blocked this only after a wall-clock cutoff, which treats it
    as assignment risk. Assignment is a separate hazard and R11 still covers it;
    the expectancy applies from the opening bell.
    """
    from tbot.risk.rules import r18_no_zero_dte_premium

    today = TRADING_TS.astimezone(ET).date()
    v = r18_no_zero_dte_premium(single_leg(quote=quote(expiry=today)), ctx())
    assert not v.passed
    assert "-4.71%" in v.detail


def test_r18_fires_in_the_morning_not_only_near_the_close():
    """The whole point of separating it from R11."""
    from tbot.risk.rules import r18_no_zero_dte_premium

    morning = dt.datetime(2026, 9, 3, 9, 35, tzinfo=ET)
    v = r18_no_zero_dte_premium(
        single_leg(quote=quote(expiry=morning.date())), ctx(now=morning))
    assert not v.passed, "0DTE buying is negative expectancy all session, not just late"


def test_r18_leaves_a_later_expiry_alone():
    from tbot.risk.rules import r18_no_zero_dte_premium
    assert r18_no_zero_dte_premium(single_leg(), ctx()).passed


def test_both_new_rules_are_actually_registered():
    """A rule that is written and never run is not a rule.

    Every subsystem in this repository that was built, tested and left unwired
    had passing tests. The call path is what makes it real.
    """
    from tbot.risk.rules import (
        RULES,
        r17_no_premium_across_earnings,
        r18_no_zero_dte_premium,
    )
    assert r17_no_premium_across_earnings in RULES
    assert r18_no_zero_dte_premium in RULES


# ================================================ the kill switch, finally armed
def test_the_kill_switch_halts_the_day_once_the_loss_limit_is_crossed():
    """`kill_switch_daily_loss_fraction` was declared from the first version and
    passed to the ladder by nobody. The parameter existed, the config key
    existed, and the control could never engage.
    """
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    day = dt.date(2026, 9, 8)
    at = dt.datetime(2026, 9, 8, 14, 0, tzinfo=dt.UTC)
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=2, price=2.00,
                       fees=0.16, filled_at=at), fill_key="a")
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=-2, price=0.50,
                       fees=0.16, filled_at=at), fill_key="b")

    assert pf.realised_on(day) < 0, "the day closed out at a loss"
    lost = pf.day_loss_fraction(day, equity=pf.equity())
    assert lost > 0.05, f"{lost:.1%} of equity gone today"


def test_a_profitable_day_never_trips_the_switch():
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    day = dt.date(2026, 9, 8)
    at = dt.datetime(2026, 9, 8, 14, 0, tzinfo=dt.UTC)
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=1.00,
                       fees=0.08, filled_at=at), fill_key="a")
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=-1, price=3.00,
                       fees=0.08, filled_at=at), fill_key="b")
    assert pf.day_loss_fraction(day, equity=pf.equity()) == 0.0


def test_yesterdays_loss_does_not_halt_this_morning():
    """A running total cannot answer "how much today", and a loss carried from
    last week must not stop the bot at the open."""
    import datetime as dt

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio

    yesterday = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=3, price=2.00,
                       fees=0.24, filled_at=yesterday), fill_key="a")
    pf.apply_fill(Fill(occ_symbol="TSLA260918C00380000", quantity=-3, price=0.10,
                       fees=0.24, filled_at=yesterday), fill_key="b")

    assert pf.day_loss_fraction(dt.date(2026, 9, 4), equity=pf.equity()) > 0.05
    assert pf.day_loss_fraction(dt.date(2026, 9, 8), equity=pf.equity()) == 0.0


def test_an_engaged_kill_switch_halts_the_ladder():
    """L0 is the level that opens nothing. The switch has to reach it."""
    from tbot.ops.health import CapabilityLadder as _Ladder
    from tbot.ops.health import Level, SourceRegistry

    ladder = _Ladder(registry=SourceRegistry())
    halted = ladder.evaluate(TRADING_TS, market_open=True,
                             has_unpriceable_position=False, kill_switch=True)
    assert halted is Level.L0_HALTED
    assert not halted.may_open


def test_a_degraded_level_sizes_smaller_than_a_healthy_one():
    """`Level.size_multiplier` promised that "position sizing is halved in a
    degraded state rather than unchanged", and was referenced only in tests --
    so a degraded system sized exactly like a healthy one."""
    from tbot.app import _sized_for_level
    from tbot.ops.health import Level

    assert _sized_for_level(4, Level.L4_FULL) == 4
    assert _sized_for_level(4, Level.L3_REDUCED) == 2


def test_a_level_that_may_not_open_sizes_to_nothing():
    from tbot.app import _sized_for_level
    from tbot.ops.health import Level

    assert _sized_for_level(4, Level.L2_DEFENSIVE) == 0
    assert _sized_for_level(4, Level.L0_HALTED) == 0


def test_halving_the_minimum_size_does_not_silently_forbid_trading():
    """The smallest tradeable size is one contract, so halving one gives zero.
    Taking that literally would turn L3_REDUCED into a no-trade state, which
    contradicts `may_open` -- which explicitly admits L3."""
    from tbot.app import _sized_for_level
    from tbot.ops.health import Level

    assert Level.L3_REDUCED.may_open
    assert _sized_for_level(1, Level.L3_REDUCED) == 1


def test_r16_prices_a_spread_by_its_net_debit_not_its_long_leg():
    """Testing each leg separately rejected every debit spread on its long leg,
    even when the short leg paid most of it back -- so no spread could ever be
    built, and R1, R5 and R12, which exist to govern spreads, sat behind it as
    dead paths.

    Latent rather than live: the proposer only ever builds single legs today, so
    R16 has never seen a multi-leg intent. Fixed so the first spread is not
    rejected by a rule nobody thought to re-check.
    """
    from tbot.risk.rules import r16_operator_limits

    cap = load_config(env={})["max_cost_per_contract"]
    long_leg = quote(strike=350.0, bid=cap / 100.0 + 4.0, ask=cap / 100.0 + 4.2)
    short_leg = quote(occ_symbol="TSLA260918C00370000", strike=370.0,
                      bid=cap / 100.0 + 2.0, ask=cap / 100.0 + 2.2)

    assert long_leg.ask * 100.0 > cap, "the long leg alone exceeds the cap"
    spread = OrderIntent(
        legs=[Leg(quote=long_leg, side=Side.BUY),
              Leg(quote=short_leg, side=Side.SELL)],
        quantity=1, limit_price=2.10, submitted_at=TRADING_TS,
        profit_target=1000.0, quote_age_s=60.0, underlying_age_s=5.0)

    assert abs(spread.net_debit) <= cap, "but the net debit is well inside it"
    assert r16_operator_limits(spread, ctx()).passed


def test_r16_still_refuses_a_spread_whose_net_debit_is_too_large():
    from tbot.risk.rules import r16_operator_limits

    cap = load_config(env={})["max_cost_per_contract"]
    spread = OrderIntent(
        legs=[Leg(quote=quote(strike=350.0), side=Side.BUY),
              Leg(quote=quote(occ_symbol="TSLA260918C00370000", strike=370.0),
                  side=Side.SELL)],
        quantity=1, limit_price=cap / 100.0 + 5.0, submitted_at=TRADING_TS,
        profit_target=1000.0, quote_age_s=60.0, underlying_age_s=5.0)
    v = r16_operator_limits(spread, ctx())
    assert not v.passed
    assert "net" in v.detail


def test_r16_is_unchanged_for_the_single_leg_the_bot_actually_builds():
    from tbot.risk.rules import r16_operator_limits

    cap = load_config(env={})["max_cost_per_contract"]
    dear = single_leg(quote=quote(bid=cap / 100.0 + 1.0, ask=cap / 100.0 + 1.2))
    assert not r16_operator_limits(dear, ctx()).passed
    assert r16_operator_limits(single_leg(), ctx()).passed


def test_r17_blackout_covers_deliveries_but_spanning_does_not():
    """Two strengths of evidence, so two strengths of rule.

    de Silva, Smith and So measured 32,758 *earnings* announcements. Extending
    that to delivery numbers is a mechanism analogy, not a measurement, and
    analogies do not get t = 19.55.

    The cost of over-extending was concrete: with Q3 deliveries on 2026-10-02,
    blocking every contract whose life spanned them cut the tradeable window
    from 45 days to about three weeks and rejected 11 of 13 otherwise-actionable
    candidates in a live simulated session.
    """
    from tbot.data.events import TSLA_SCHEDULE
    from tbot.risk.rules import r17_no_premium_across_earnings

    deliveries = next(e for e in TSLA_SCHEDULE if e.kind == "deliveries")
    earnings = next(e for e in TSLA_SCHEDULE if e.kind == "earnings")
    assert deliveries.when < earnings.when, "the fixture this test relies on"

    # Spans deliveries but not earnings: allowed.
    spans_deliveries = single_leg(
        quote=quote(expiry=deliveries.when.date() + dt.timedelta(days=3)))
    assert r17_no_premium_across_earnings(spans_deliveries, ctx()).passed

    # Spans earnings: still refused.
    spans_earnings = single_leg(
        quote=quote(expiry=earnings.when.date() + dt.timedelta(days=2)))
    assert not r17_no_premium_across_earnings(spans_earnings, ctx()).passed


def test_r17_still_refuses_opening_inside_a_deliveries_blackout():
    """Updated 2026-10-01 to the new meaning, not loosened.

    This test used to assert that the day BEFORE a deliveries release was
    refused ("opening premium in the days immediately before one is what the
    measurement is most directly about"). That measurement (-11% at t=19.55) is
    for EARNINGS; for deliveries it is an analogy, and a bot that is flat by
    15:40 every night cannot be holding on the morning the number prints. The
    deliveries window is now intraday, from the release minute, so what R17
    still refuses is an entry INSIDE that window, and what it now allows is the
    Wednesday and Thursday before. The earnings half keeps its three-days-
    before window exactly, and is pinned here so the two cannot be confused.
    """
    from tbot.data.events import TSLA_SCHEDULE
    from tbot.risk.rules import r17_no_premium_across_earnings

    deliveries = next(e for e in TSLA_SCHEDULE if e.kind == "deliveries")

    # Inside the release window: still refused, and says so.
    inside = deliveries.when + dt.timedelta(minutes=10)
    v = r17_no_premium_across_earnings(
        single_leg(quote=quote(expiry=inside.date())), ctx(now=inside))
    assert not v.passed
    assert "blackout" in v.detail

    # The days before are allowed: Thursday morning and the day before that.
    for before in (deliveries.when - dt.timedelta(days=1),
                   deliveries.when - dt.timedelta(days=2)):
        v = r17_no_premium_across_earnings(
            single_leg(quote=quote(expiry=before.date())), ctx(now=before))
        assert v.passed, f"{before}: {v.detail}"

    # The earnings analogue, unchanged in FULL mode: three days before is still refused. The
    # paper default is now `same_day` (R17-SAME-DAY, 19 Oct 2026), which opens this window to
    # a position the flatten closes the same day; this assertion is about the full blackout,
    # so it names it. The same-day behaviour is held by tests/test_r17_same_day.py.
    earnings = next(e for e in TSLA_SCHEDULE if e.kind == "earnings")
    full = load_config(env={}) | {"earnings_blackout_mode": "full"}
    for before in (earnings.when - dt.timedelta(days=3) + dt.timedelta(minutes=1),
                   earnings.when - dt.timedelta(days=1)):
        v = r17_no_premium_across_earnings(
            single_leg(quote=quote(expiry=before.date())), ctx(now=before, config=full))
        assert not v.passed, f"{before} was allowed"
        assert "blackout" in v.detail


# --------------------------------------------- R9 is fed a real underlying age
def test_the_underlying_staleness_check_is_never_fed_a_hardcoded_zero():
    """R9 was handed a literal `0.0` at every construction site.

    `max_underlying_staleness_s` was configured, the rule read it, and the value
    it compared against was the zero the proposer passed -- so the underlying
    half of R9 could not fail, whatever the spot's real age was. The rule's own
    docstring measures what it was unable to catch: a 15-minute-stale quote on a
    delta-0.50 contract is wrong by about three times its entire bid-ask.

    Unknown is not zero, and on a freshness gate zero is the optimistic reading:
    the one direction that lets a stale price through.
    """
    import ast
    import pathlib

    import tbot.app

    tree = ast.parse(pathlib.Path(tbot.app.__file__).read_text())
    zeros = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.keyword) and node.arg == "underlying_age_s"
        and isinstance(node.value, ast.Constant) and node.value.value in (0, 0.0)
    ]
    assert not zeros, (
        f"underlying_age_s is a hardcoded zero at app.py lines {zeros}; R9's "
        f"underlying check can never fail")


def test_the_underlying_age_is_the_age_of_the_chain_that_carried_it():
    """The spot and the book it prices arrive together, by construction.

    Cboe publishes a spot with its quotes; the Nasdaq snapshot re-derives its
    own from put-call parity over the quotes it just returned. So there is one
    age, not two, and it is the snapshot's.

    This was not true before. The Nasdaq path was priced off the close of the
    last five-minute bar -- up to eight minutes old with the reader's cache, and
    used for every implied volatility and every greek in the snapshot -- while
    R9 was told the spot was zero seconds old. Measured on 297 of one session's
    five-minute bars, TSLA's median absolute move over five minutes is $0.38,
    which mis-prices a delta-0.50 contract by $19, against a $15-46 round-trip
    friction.
    """
    import datetime as dt

    from tbot.app import underlying_age_s
    from tbot.data.chain import ChainSnapshot

    now = dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET)
    snap = ChainSnapshot(source="cboe_delayed",
                         snapshot_ts=now - dt.timedelta(minutes=15),
                         ingest_ts=now, spot=356.55, quotes=[],
                         publisher_stamped=True)

    class _S:
        intraday = None

    assert underlying_age_s(snap, _S(), now) == pytest.approx(900.0, abs=1.0)
    assert underlying_age_s(snap, _S(), now) > 0.0, "never an optimistic zero"

    fresh = ChainSnapshot(source="nasdaq_chain", snapshot_ts=now,
                          ingest_ts=now, spot=365.4, quotes=[],
                          publisher_stamped=True)
    assert underlying_age_s(fresh, _S(), now) == pytest.approx(0.0, abs=1.0)


def test_r9_refuses_an_underlying_older_than_the_book_it_prices():
    """Superseded in substance by the three tests below, kept for the shape.

    This asserted against the *absolute* underlying age, which is what rejected
    every Cboe candidate. The rule now measures the lag between the spot and
    the quotes it prices, so the intent has to be built with both.
    """
    from dataclasses import replace

    from tbot.risk.rules import r9_quote_freshness

    c = ctx()
    lag = c.config["max_underlying_staleness_s"]
    base = replace(single_leg(), quote_age_s=30.0)

    assert r9_quote_freshness(
        replace(base, underlying_age_s=30.0 + lag - 1.0), c).passed
    bad = r9_quote_freshness(
        replace(base, underlying_age_s=30.0 + lag + 1.0), c)
    assert not bad.passed and "older than the book" in bad.detail


def test_a_delayed_but_self_consistent_book_is_not_refused_by_the_underlying_check():
    """R9's underlying half compared an absolute age against 120s.

    Cboe's own quotes carry a 900s assumed delay, so `underlying_age_s` is 900
    on every Cboe snapshot and **every Cboe candidate was rejected
    unconditionally** the moment the age stopped being a hardcoded 0.0. It did
    not bite on 2026-09-08 only because the router happened to pick Nasdaq at
    46s; with Nasdaq down the bot would have stopped trading entirely and the
    reason would have read as a rule, not an outage.

    The absolute age is already policed, by R9's own chain half against
    `max_chain_staleness_s`. What the underlying half can meaningfully police,
    now that both sources carry a spot that arrives *with* their quotes, is
    whether the two came from the same instant -- a spot from one moment pricing
    a book from another is the mixed-sources failure, and it is what this check
    is for.
    """
    from dataclasses import replace

    from tbot.risk.rules import r9_quote_freshness

    c = ctx()
    delayed = replace(single_leg(), quote_age_s=900.0, underlying_age_s=900.0)
    v = r9_quote_freshness(delayed, c)
    assert v.passed, (
        "a 15-minute-delayed chain whose spot came from the same snapshot is "
        "self-consistent; the chain half of R9 is what bounds its age")


def test_a_spot_from_a_different_instant_than_the_book_is_refused():
    """The failure the underlying check exists for.

    Before put-call parity the Nasdaq path was priced against a five-minute bar
    close up to eight minutes older than the quotes it priced, and that spot
    set every implied volatility and every greek in the snapshot.
    """
    from dataclasses import replace

    from tbot.risk.rules import r9_quote_freshness

    c = ctx()
    lag = c.config["max_underlying_staleness_s"]
    mixed = replace(single_leg(), quote_age_s=60.0,
                    underlying_age_s=60.0 + lag + 1.0)
    v = r9_quote_freshness(mixed, c)
    assert not v.passed and "older than the book" in v.detail


def test_the_chain_half_still_bounds_absolute_age():
    """Nothing above is allowed to loosen the real staleness bound."""
    from dataclasses import replace

    from tbot.risk.rules import r9_quote_freshness

    c = ctx()
    limit = c.config["max_chain_staleness_s"]
    old = replace(single_leg(), quote_age_s=limit + 1.0,
                  underlying_age_s=limit + 1.0)
    v = r9_quote_freshness(old, c)
    assert not v.passed and "chain" in v.detail


# ===================================================== regressions, 2026-09-09
def test_r6_rejected_every_order_of_more_than_one_contract():
    """R6 compared a whole-order friction against a per-contract target.

    ``OrderIntent.profit_target`` is documented as dollars per contract, and
    all three producers set it that way -- app.py twice as
    ``quote.round_trip_friction() * target_friction_multiple``, lab.py as
    ``target_fraction * limit * 100``. ``OrderIntent.round_trip_friction()``,
    by contrast, is the whole order and multiplies by quantity. So the required
    threshold grew with size while the target it was compared against did not,
    and a ratio that should be scale-free moved with quantity.

    Measured on the fixture: friction is $4.00 a contract, so a producer sets a
    $40 target. At one contract that is exactly 10x and passes; at two the rule
    demanded $80 against the same $40 and rejected. Sizing above one contract
    was structurally impossible, and app.py already sizes from ``sig.quantity``.
    """
    # Built exactly as app.py builds it: the *quote's* round trip, per contract. The quote is
    # the clean fixture's own (QUICK-PROFIT, 2026-10-05: the plain `quote()`'s $4 of friction is
    # over the $3.00 line the shipped multiple and tier draw).
    target = (single_leg().legs[0].quote.round_trip_friction()
              * load_config(env={})["target_friction_multiple"])
    assert "R6" not in evaluate(single_leg(quantity=1, profit_target=target),
                                ctx()).reason_codes
    assert "R6" not in evaluate(single_leg(quantity=2, profit_target=target),
                                ctx()).reason_codes, (
        "the same contract at twice the size is the same trade economically")


def test_r6_still_rejects_a_thin_target_at_size():
    """The fix must not turn R6 into a rule that passes whatever it is given."""
    thin = single_leg(quantity=4,
                      profit_target=single_leg().legs[0].quote.round_trip_friction() * 3.0)
    assert "R6" in evaluate(thin, ctx()).reason_codes


def test_r16_daily_budget_was_mark_to_market_exposure_not_spend():
    """The number R16 enforced was not the number its message claimed.

    ``deployed = equity - cash`` is what the open book is worth right now. It
    counts positions opened on earlier days and it moves with the mark rather
    than with anything the account spent. A position bought last week and now
    marked at the whole budget exhausted "today's" budget before the opening
    bell, and the rejection said "would deploy $X today" about money nobody
    spent today.
    """
    from tbot.risk.rules import r16_operator_limits

    budget = load_config(env={})["daily_trading_budget"]
    yesterdays = account(equity=5000.0, cash=5000.0 - budget, buying_power=5000.0,
                         maintenance_excess=5000.0, open_positions=1,
                         spent_today=0.0)
    v = r16_operator_limits(single_leg(), ctx(account=yesterdays))
    assert v.passed, v.detail


def test_r16_daily_budget_counts_what_was_spent_today():
    from tbot.risk.rules import r16_operator_limits

    budget = load_config(env={})["daily_trading_budget"]
    spent = account(equity=5000.0, cash=5000.0, buying_power=5000.0,
                    maintenance_excess=5000.0, spent_today=budget)
    v = r16_operator_limits(single_leg(), ctx(account=spent))
    assert not v.passed and "daily budget" in v.detail


def test_r16_says_so_when_it_is_measuring_exposure_rather_than_spend():
    """Unknown is not zero, and a substituted measure is visibly substituted.

    Neither producer supplies today's spend yet, so the rule keeps enforcing
    the exposure figure rather than silently dropping a live gate -- but it
    stops calling that figure the day's spend.
    """
    from tbot.risk.rules import r16_operator_limits

    budget = load_config(env={})["daily_trading_budget"]
    unknown = account(equity=5000.0, cash=5000.0 - budget, buying_power=5000.0,
                      maintenance_excess=5000.0, open_positions=1)
    assert unknown.spent_today is None
    v = r16_operator_limits(single_leg(), ctx(account=unknown))
    assert not v.passed
    assert "measured as mark-to-market exposure, not today's spend" in v.detail


def test_rule_docstrings_do_not_contradict_config():
    """Three rules documented limits the code had not enforced for months.

    R4's docstring said delta 0.40-0.65 while config says 0.08-0.65; R7's said
    1% of capital while config says 2.5%; R3's said a $5 premium floor while
    config says $0.50. Each threshold was moved on measured evidence and the
    docstring was left behind -- and the docstring is what a reader trusts when
    deciding whether a rejection was correct.

    Asserted against config rather than a literal, so the next move fails here
    instead of quietly disagreeing again.
    """
    from tbot.risk.rules import (
        r3_liquidity_gate,
        r4_single_leg_delta,
        r7_friction_budget,
    )

    cfg = load_config(env={})

    # The sentence each rule opens with, not merely the digits somewhere in the
    # prose: a docstring that explains which number it used to state contains
    # the right figure either way, and asserting on that proves nothing.
    lo, hi = cfg["single_leg_delta_min"], cfg["single_leg_delta_max"]
    assert f"delta {lo:.2f} and {hi:.2f}" in r4_single_leg_delta.__doc__

    frac = cfg["daily_friction_budget_fraction"]
    assert f"capped at {frac:.1%} of capital" in r7_friction_budget.__doc__

    assert (f"Premium at least ${cfg['min_premium']:.2f} on"
            in r3_liquidity_gate.__doc__)


def test_r7_treated_uncomputable_friction_as_free():
    """``intent.round_trip_friction() or 0.0`` charged a one-sided quote zero.

    A quote with no bid has no computable friction. R6 refuses it outright; R7
    counted it as nothing against the day's budget, which is the "unknown is
    not zero" failure inside the one rule whose whole job is adding costs up.
    """
    from tbot.risk.rules import r7_friction_budget

    one_sided = quote(bid=0.0, ask=1.42)
    v = r7_friction_budget(single_leg(quote=one_sided), ctx())
    assert not v.passed and "not computable" in v.detail
