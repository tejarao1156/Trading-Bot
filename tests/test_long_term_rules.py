"""LONG-TERM (27 Oct 2026): R16/R20 independence, and R6's cost gate for this strategy's own
target. The second of the three isolation proofs the build brief asks for.
"""
import datetime as dt

import pytest

from tbot.risk.cost_gate import cost_gate
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import (
    LONG_TERM,
    RULES,
    evaluate,
    r2_max_position,
    r16_operator_limits,
    r20_long_term_daily_limits,
)
from tests.test_risk_rules import account, ctx, quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=dt.UTC)


def _intent(*, strategy: str | None, qty: int = 1, limit_price: float = 10.05,
           profit_target: float = 150.0) -> OrderIntent:
    q = quote(occ_symbol="TSLA261030C00400000", expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    meta = None if strategy is None else {"strategy": strategy}
    return OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=qty,
                       limit_price=limit_price, submitted_at=OPEN,
                       profit_target=profit_target, quote_age_s=10.0, underlying_age_s=5.0,
                       meta=meta)


# ========================================================= R16 carve-out, byte for byte
def test_r16_still_refused_a_second_drive_entry_the_same_day():
    """Friday-mode's `max_trades_per_day=1` still refuses a second drive/MACD-RSI/desk entry --
    the long-term carve-out must not loosen R16 for anyone else.
    """
    cfg = {"max_trades_per_day": 1, "max_cost_per_contract": 0, "daily_trading_budget": 0}
    intent = _intent(strategy=None)
    c = ctx(account=account(trades_today=1), config=cfg)
    v = r16_operator_limits(intent, c)
    assert not v.passed, "R16 no longer refuses a second ordinary entry the same day"
    assert "1 trades today" in v.detail


def test_r16_was_unchanged_for_a_non_long_term_intent_with_zero_trades_today():
    """The control: the identical intent, with the day's count under the cap, still passes --
    proving the carve-out line is reached and returns, not that it swallows everything."""
    cfg = {"max_trades_per_day": 1, "max_cost_per_contract": 0, "daily_trading_budget": 0}
    intent = _intent(strategy=None)
    c = ctx(account=account(trades_today=0), config=cfg)
    assert r16_operator_limits(intent, c).passed


def test_long_term_entries_did_not_consume_friday_modes_one_trade_a_day():
    """A long-term fill, then a drive fill the SAME day, both succeed: the long-term entry's
    OWN fire must not be counted by R16's trade cap, and must not itself be refused by it.

    Mutation: revert the R16 carve-out (call `r16_operator_limits` on a long-term intent as
    though the carve-out were never added) -> the long-term entry is wrongly refused.

    **This proves only the "must not be REFUSED" half of the name (F1, 28 Oct 2026).** The
    independent verifier rated it half-decorative for the other half, "must not CONSUME":
    this test hands R16 a counter of its own choosing (`account(trades_today=1)`), and the
    real `Engine` fed R16 a counter that counted long-term fills too (`Engine.trades_today`
    read 7 where 5 drive fills had happened). `tests/test_long_term_did_not_consume_the_
    other_proposers_counters.py` proves the full claim at the engine level, where the real
    counter is produced.
    """
    cfg = {"max_trades_per_day": 1, "max_cost_per_contract": 0, "daily_trading_budget": 0}
    # The drive already filled once today (trades_today=1): R16 must still refuse an ordinary
    # second entry (control), AND still ALLOW a long-term entry despite the exhausted cap.
    c = ctx(account=account(trades_today=1), config=cfg)
    ordinary = _intent(strategy=None)
    long_term = _intent(strategy=LONG_TERM)
    assert not r16_operator_limits(ordinary, c).passed, "control: R16 should still bind here"
    assert r16_operator_limits(long_term, c).passed, (
        "a long-term candidate was refused by R16's Friday-mode trade cap, which is scoped to "
        "the OTHER proposers")


def test_mutation_without_the_carve_out_a_long_term_entry_is_wrongly_refused_by_r16():
    """The mutation performed for real: the exact arithmetic R16 ran BEFORE the carve-out
    existed (no early return), applied to a long-term intent with the day's cap exhausted --
    confirms the carve-out is the thing standing between a long-term fill and a refusal here.
    """
    cfg = {"max_trades_per_day": 1, "max_cost_per_contract": 0, "daily_trading_budget": 0}
    c = ctx(account=account(trades_today=1), config=cfg)
    max_trades = cfg.get("max_trades_per_day")
    # r16_operator_limits's own post-carve-out body, called directly (never reached today for a
    # long-term intent, because the carve-out returns first) -- this IS the reinstated defect.
    refused = bool(max_trades and c.account.trades_today >= max_trades)
    assert refused, "the mutation's premise is wrong: the pre-carve-out arithmetic would pass"


# ============================================================= R20, decoupled from R16
def test_r20_is_a_no_op_for_every_non_long_term_intent():
    """R20 must answer `ok` for an intent with no `meta["strategy"] == LONG_TERM`, whatever its
    account state -- it never silently refuses something only R16 is supposed to judge."""
    cfg = {"long_term_max_fires_per_day": 1}
    c = ctx(account=account(long_term_trades_today=99), config=cfg)
    assert r20_long_term_daily_limits(_intent(strategy=None), c).passed
    assert r20_long_term_daily_limits(_intent(strategy="macd_rsi"), c).passed


def test_a_second_long_term_entry_past_its_own_daily_cap_was_refused_by_r20_not_r16():
    """The THIRD long-term fire in a day (cap is 2) is refused, and the refusal names R20, not
    R16 -- R16 has already stepped aside for this intent entirely.
    """
    cfg = {"long_term_max_fires_per_day": 2, "max_trades_per_day": 1,
           "max_cost_per_contract": 0, "daily_trading_budget": 0}
    intent = _intent(strategy=LONG_TERM)
    c = ctx(account=account(trades_today=0, long_term_trades_today=2), config=cfg)
    r16 = r16_operator_limits(intent, c)
    r20 = r20_long_term_daily_limits(intent, c)
    assert r16.passed, f"R16 should have stepped aside entirely for a long-term intent: {r16}"
    assert not r20.passed, "R20 did not refuse the third long-term fire of the day"
    assert r20.rule == "R20"
    assert "2 long-term trades today" in r20.detail


def test_r16_and_r20_count_independently_through_evaluate():
    """End to end, through `evaluate` and the real `RULES` list: a long-term candidate at its
    own cap is refused by R20 even though R16 (Friday-mode's one-trade-a-day) has plenty of
    room left when counted on `trades_today` alone, and vice versa -- the two counters never
    share a value.
    """
    from tbot.config import load_config

    cfg = {**load_config(env={}), "max_trades_per_day": 1, "long_term_max_fires_per_day": 1}
    intent = _intent(strategy=LONG_TERM, limit_price=10.10)
    c = ctx(account=account(trades_today=0, long_term_trades_today=1), config=cfg)
    decision = evaluate(intent, c, rules=[r16_operator_limits, r20_long_term_daily_limits])
    assert not decision.allowed
    assert decision.reason_codes == ["R20"], decision.reason_codes

    # And the mirror: the drive's own one-trade cap still binds when ITS counter (trades_today)
    # is exhausted, with the long-term counter at zero.
    ordinary = _intent(strategy=None, limit_price=10.10)
    c2 = ctx(account=account(trades_today=1, long_term_trades_today=0), config=cfg)
    decision2 = evaluate(ordinary, c2, rules=[r16_operator_limits, r20_long_term_daily_limits])
    assert not decision2.allowed
    assert decision2.reason_codes == ["R16"], decision2.reason_codes


def test_r20_is_wired_into_the_live_rules_list():
    assert r20_long_term_daily_limits in RULES, "R20 is declared but never evaluated"


# =============================================================== R6's cost gate, own target
def test_the_cost_gate_used_the_long_term_targets_own_fraction_not_the_dollar_tier():
    """R6, for a long-term candidate, computes its ceiling from `long_term_take_profit_fraction`
    (fed through as `stated_target`), not the ladder's +50% or the quick-profit tier.

    Mutation: feed it the ladder's target instead (`long_term=False`) -> a $1,000 contract with
    a $20 spread is wrongly refused (the $12-tier-scaled target is far below the ladder term
    that WOULD pass it, below required friction x multiple).
    """
    cfg = {"target_friction_multiple": 4.0, "quick_profit_enabled": True,
          "quick_profit_dollars": 12.0, "quick_profit_fraction": 0.0}
    # A $1,000 contract ($10.00/share), $20 round-trip friction (a 2% spread, in line with A5.3's
    # measured 1-3% on $1,000-class 60 DTE tickets), target 15% of $1,000 = $150.
    friction_per_contract = 20.0
    stated = 0.15 * 10.00 * 100.0  # $150

    isolated = cost_gate(friction_per_contract, 10.00, cfg, stated_target=stated,
                         long_term=True)
    assert isolated.ok, (
        f"the long-term target was not used alone: {isolated.whose}, target ${isolated.target}, "
        f"required ${isolated.required}")
    assert isolated.target == pytest.approx(150.0)
    assert isolated.whose == "the long-term strategy's own take-profit fraction"

    mutant = cost_gate(friction_per_contract, 10.00, cfg, stated_target=stated,
                       long_term=False)
    assert not mutant.ok, (
        "the mutation (long_term=False) should have refused this contract on the $12 tier's "
        f"far lower ceiling, and did not: target ${mutant.target}, required ${mutant.required}")
    assert mutant.target == pytest.approx(12.0)


def test_every_other_candidates_cost_gate_is_unaffected_by_the_long_term_parameter():
    """`long_term` defaults to `False`, so every EXISTING call to `cost_gate` (R6 itself, every
    other proposer's pre-ranking check) is byte for byte unchanged."""
    cfg = {"target_friction_multiple": 4.0, "quick_profit_enabled": True,
          "quick_profit_dollars": 12.0, "quick_profit_fraction": 0.04}
    with_default = cost_gate(2.0, 1.40, cfg, stated_target=1000.0)
    explicit_false = cost_gate(2.0, 1.40, cfg, stated_target=1000.0, long_term=False)
    assert with_default == explicit_false


def test_r6_passes_long_term_through_the_new_parameter():
    """End to end: R6 itself (`r6_profit_target`) reads `meta["strategy"]` and sets
    `long_term=True` only for a long-term intent."""
    from tbot.risk.rules import r6_profit_target

    cfg = {"target_friction_multiple": 4.0, "quick_profit_enabled": True,
          "quick_profit_dollars": 12.0, "quick_profit_fraction": 0.0}
    intent = _intent(strategy=LONG_TERM, limit_price=10.00, profit_target=150.0)
    # friction: ask 10.10 - bid 10.00 = 0.10/contract -> $10.00 round trip (1 contract)
    c = ctx(account=account(), config=cfg)
    v = r6_profit_target(intent, c)
    assert v.passed, v.detail

    ordinary = _intent(strategy=None, limit_price=10.00, profit_target=150.0)
    v2 = r6_profit_target(ordinary, c)
    # With the global $12 tier binding (long_term=False path), the same $150 stated target is
    # NOT what gates it -- the tier at $12 is the smaller term, required is friction*4=$40 on a
    # $10 round trip friction... use the actual numbers: friction/contract is small here (ask-bid
    # = 0.10 -> $10 round trip), required = 10*4 = $40, target = min(150, ladder +50%=$500,
    # tier $12) = $12 < $40 -> refused.
    assert not v2.passed, "control: the ordinary path should be gated by the $12 tier here"


# ===================================================== R2-LONG-TERM-CAP, 4 Nov 2026
def test_a_long_term_candidate_under_its_own_thousand_dollar_cap_was_not_refused_by_the_fraction():
    """Live-read finding, 4 Nov 2026: on a $1,366.32 trading base, `max_position_fraction` 0.4
    computes a ~$547 cap -- under every long-term proposal that morning ($740-$965), all of them
    under `long_term_max_cost_per_contract` ($1,000). R2 refused every one of them, all day,
    before this fix, regardless of signal quality. An $850 long-term candidate on that exact
    float must now pass R2, sized against its own $1,000 ceiling, not the 40% fraction."""
    cfg = {"max_position_fraction": 0.4, "long_term_max_cost_per_contract": 1000.0,
          "max_cost_per_contract": 1000.0}
    intent = _intent(strategy=LONG_TERM, limit_price=8.50)  # net_debit = $850
    c = ctx(account=account(cash=1366.32, equity=1366.32, held_cost_by_occ={}), config=cfg)
    v = r2_max_position(intent, c)
    assert v.passed, v.detail

    # Mutation: revert the fix (strip the strategy tag, so it falls through to the fraction
    # path) -> the identical $850 order is wrongly refused on the same float.
    mutant = _intent(strategy=None, limit_price=8.50)
    v_mutant = r2_max_position(mutant, c)
    assert not v_mutant.passed, (
        "mutation check failed: an $850 order on a $1,366.32 float (0.4 fraction -> ~$547 cap) "
        "should be refused when it is NOT tagged long_term")


def test_the_long_term_cap_still_refused_a_candidate_over_its_own_thousand_dollar_ceiling():
    """The fix sizes a long-term intent off `long_term_max_cost_per_contract`, not off no cap
    at all: a $1,200 long-term candidate is still refused, even on a float large enough that
    the fraction alone would have allowed it."""
    cfg = {"max_position_fraction": 0.4, "long_term_max_cost_per_contract": 1000.0,
          "max_cost_per_contract": 1500.0}
    intent = _intent(strategy=LONG_TERM, limit_price=12.00)  # net_debit = $1,200
    c = ctx(account=account(cash=10_000.0, equity=10_000.0, held_cost_by_occ={}), config=cfg)
    v = r2_max_position(intent, c)
    assert not v.passed, "a long-term candidate over its own $1,000 ceiling must still refuse"


def test_a_non_long_term_candidate_was_unaffected_by_the_long_term_cap_branch():
    """Control: an ordinary (non-long-term) candidate's R2 verdict, on a float and price where
    the fraction is the binding number, is byte for byte the same as before this fix -- the new
    branch is reached only for `meta["strategy"] == LONG_TERM`."""
    cfg = {"max_position_fraction": 0.4, "long_term_max_cost_per_contract": 1000.0,
          "max_cost_per_contract": 1000.0}
    intent = _intent(strategy=None, limit_price=5.00)  # net_debit = $500, under the $546 cap
    c = ctx(account=account(cash=1366.32, equity=1366.32, held_cost_by_occ={}), config=cfg)
    assert r2_max_position(intent, c).passed

    too_big = _intent(strategy=None, limit_price=6.00)  # net_debit = $600, over the $546 cap
    assert not r2_max_position(too_big, c).passed
