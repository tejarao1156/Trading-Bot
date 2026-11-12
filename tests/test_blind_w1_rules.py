"""Three risk-rule findings from blind run W1 (survivors 15, 18 and 19).

**15 -- R6 compared the target with itself.** Every production producer
(``app.py`` twice, ``shadow_learning/compute/signal_desk.py``) sets
``profit_target = quote.round_trip_friction() * target_friction_multiple``, and
R6 then checked ``profit_target >= friction * target_friction_multiple``. At
one contract that is ``x >= x``. Probe: a 100%-wide quote, bid 0.50 / ask 1.50,
passed R6; only R3 and R7 refused it. The number the exit ladder actually takes
-- ``ExitRules.target_fraction`` of the premium paid -- was read by nothing in
the rule engine, so ``exits.py``'s claim that lowering it "would reject the
widest permitted contracts" was false.

**18 -- an unrealised gain loosened R2.** ``AccountState.equity`` is marked
float equity, so a winner elsewhere in the book raised the per-position cap. A
second $142 lot reached $284 against the $250 cap on a $1,000 float once another
position was marked up $250. R7 had already been moved off marked equity for
exactly this reason; R2 had not. R2 now sizes on the book at cost (cash plus
cost basis), which removes the unrealised gain and nothing else.

**19 -- R3 reported an unpublished open interest as a measured zero.** Nasdaq
publishes ``--`` on roughly a quarter of rows; the parser stands in 0.0 with
``open_interest_known=False``, and R3's refusal read "open interest 0 below
200" about a number nobody measured.

Every regression test here fails with its defect reinstated.
"""
import itertools

import pytest

from tbot.compute.repricer import round_to_tick
from tbot.config import load_config
from tbot.risk import rules as rules_mod
from tbot.risk.exits import ExitRules
from tbot.risk.order import AccountState, Leg, OrderIntent, Side
from tbot.risk.rules import (
    RuleContext,
    evaluate,
    r2_max_position,
    r3_liquidity_gate,
    r6_profit_target,
    r15_concurrent_exposure,
)
from tests.legacy_caps import LEGACY_CAPS
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.test_risk_rules import ASOF, TRADING_TS, debit_spread, quote

FLOAT = 1000.0


def _cfg(**over) -> dict:
    cfg = load_config(env={})
    cfg["capital"] = FLOAT
    # QUICK-PROFIT (2026-10-05): the R6 findings below are theorems about the LADDER term of the
    # target (half the premium against ten times friction), which the operator's shipped gate
    # (multiple 4, a $12 tier that is the smallest term on every premium over $0.24) masks. They
    # are judged at the gate they were proved under; the shipped gate is covered in
    # tests/test_quick_profit_cost_gate.py. R2, R3 and R15 read none of these keys.
    cfg.update(LEGACY_COST_GATE)
    # R2's cap in this file is a quarter of the float ($125 on $500, $312.50 on $1,250): the
    # figures are the 23 Sep measurement, and the shipped share became 0.40 on 13 Oct 2026
    # (paper only). tests/legacy_caps.py; tests/test_the_operator_caps.py covers what ships.
    cfg.update(LEGACY_CAPS)
    cfg.update(over)
    return cfg


def _account(equity: float = FLOAT, cash: float = FLOAT,
             held: dict[str, float] | None = None) -> AccountState:
    return AccountState(equity=equity, cash=cash, buying_power=cash,
                        account_type="margin", friction_spent_today=0.0,
                        maintenance_excess=cash, open_positions=0,
                        held_cost_by_occ=held)


def _ctx(account: AccountState | None = None, **cfg_over) -> RuleContext:
    return RuleContext(account=account or _account(), config=_cfg(**cfg_over),
                       now=TRADING_TS, asof=ASOF)


def _production_intent(q, *, limit: float | None = None, qty: int = 1,
                       mult: float = 10.0) -> OrderIntent:
    """The shape all three live producers build: target = friction x multiple."""
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=qty,
        limit_price=q.ask if limit is None else limit,
        submitted_at=TRADING_TS,
        profit_target=q.round_trip_friction() * mult,
        quote_age_s=60.0, underlying_age_s=5.0)


# ------------------------------------------------------ finding 15: R6 decorative

def test_r6_passed_every_production_intent_because_its_target_was_built_from_the_friction_it_checks():
    """The blind run's probe: a 100%-wide quote passed R6.

    Friction is $100 a contract, so the rule wants a $1,000 target; the exit
    ladder will take half of a $1.50 premium, $75. R6 said yes because the
    producer had written $1,000 into ``profit_target`` from the same friction.
    """
    q = quote(bid=0.50, ask=1.50, last=1.00)
    v = r6_profit_target(_production_intent(q), _ctx())
    assert not v.passed, v
    assert "exit ladder" in v.detail


def test_r6_reads_the_exit_ladders_own_target_fraction(monkeypatch):
    """What ``ExitRules.target_fraction``'s docstring claims is now true.

    A 4% spread is inside R3's 5% cap and clears R6 at a 50% ladder target. At
    a 25% target the ladder takes $36 against $60 of friction x 10 -- so
    lowering the field rejects it, which is the sentence in ``exits.py`` that
    nothing used to make true.
    """
    q = quote(bid=1.47, ask=1.53, last=1.50)       # $0.06 on $1.50: 4.0%
    intent = _production_intent(q)
    assert r3_liquidity_gate(intent, _ctx()).passed
    assert r6_profit_target(intent, _ctx()).passed
    monkeypatch.setattr(rules_mod, "_LADDER_TARGET_FRACTION", 0.25)
    assert not r6_profit_target(intent, _ctx()).passed


def test_r6_reads_the_same_target_fraction_the_engine_exits_on(tmp_path):
    """The constant R6 reads is the fraction the *real* engine exits on.

    Pinning ``Engine``'s dataclass field against ``ExitRules()`` proves the two
    declarations agree with each other -- it does not prove ``app.build`` wires
    them together, and it would still pass if ``build`` started passing a
    different ``exit_rules`` explicitly. So this builds the actual
    ``Application`` the production entry point constructs and reads
    ``exit_rules`` off the live engine.
    """
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.engine.exit_rules.target_fraction == rules_mod._LADDER_TARGET_FRACTION
    finally:
        app.close()
    assert ExitRules().target_fraction == rules_mod._LADDER_TARGET_FRACTION


@pytest.mark.parametrize("mid", [0.50, 0.75, 1.00, 1.42, 2.37, 4.10, 7.95])
def test_an_honest_r6_refuses_nothing_r3_admits_at_the_live_thresholds(mid):
    """Requirement zero, the direction that must not move.

    A production buy limit is ``marketable_limit("buy")`` -- the ask, rounded
    up -- so it is never below the mid, and R3 caps the spread at 5% of mid.
    Half the limit is therefore at least ten spreads, which is R6. Swept over
    every spread R3 admits at each premium; measured separately on 230 recorded
    option-book files (2026-09): 1,012,380 R3-passing rows, 0 refused.
    """
    for cents in itertools.count(0):
        spread = cents / 100.0
        bid, ask = round(mid - spread / 2, 4), round(mid + spread / 2, 4)
        q = quote(bid=bid, ask=ask, last=mid)
        intent = _production_intent(q, limit=round_to_tick(ask, "up"))
        if not r3_liquidity_gate(intent, _ctx()).passed:
            break
        assert r6_profit_target(intent, _ctx()).passed, (bid, ask)
    assert cents > 0     # the sweep ran over at least one admitted spread


def test_r6_still_passes_a_clean_order_at_several_contracts():
    """The per-contract fix of 2026-09-09 is kept: size does not move R6."""
    q = quote(bid=1.38, ask=1.42, last=1.40)
    for qty in (1, 2, 3):
        assert r6_profit_target(_production_intent(q, qty=qty), _ctx()).passed


def test_r6_leaves_a_debit_spreads_stated_target_alone():
    """The exit ladder prices one contract per position; a spread is not one.

    So R6 measures a spread against the target it was given, as before. The
    clean spread the suite prices passes exactly as it did.
    """
    assert r6_profit_target(debit_spread(), _ctx()).passed


def test_r6_honours_a_stated_target_below_the_ladders():
    """The lab states ``target_fraction * limit * 100`` at its own fraction.

    The lesser of the two is what R6 reads, so a book aiming lower than the live
    ladder is judged on its own aim, never raised to the ladder's.
    """
    q = quote(bid=1.47, ask=1.53, last=1.50)       # $60 of friction x 10
    lab = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                      limit_price=1.53, submitted_at=TRADING_TS,
                      profit_target=0.25 * 1.53 * 100.0,
                      quote_age_s=60.0, underlying_age_s=5.0)
    assert not r6_profit_target(lab, _ctx()).passed


def test_r6_reads_the_ladders_achievable_target_not_only_the_stated_one():
    """A stated ``profit_target`` above what the live ladder actually takes is
    not enough on its own -- R6 must read the lesser of the two.

    ``test_r6_honours_a_stated_target_below_the_ladders`` above already fails
    on its stated target alone (below the $60 required), so it passes whether
    or not R6 reads the ladder at all and cannot tell the fix apart from a full
    revert. This one can: a $0.10-wide quote makes friction $10.00 a contract,
    $100.00 required at the 10x multiple. The stated field claims $150, which
    clears $100 on its own -- the pre-2026-09-23 rule, reading ``profit_target``
    alone, passed exactly this order. But the live ladder only ever takes 50% of
    the $1.05 premium, $52.50, well under what is required, and R6 must refuse
    on that number.
    """
    q = quote(bid=0.95, ask=1.05, last=1.00)
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=1.05, submitted_at=TRADING_TS,
                         profit_target=150.0,
                         quote_age_s=60.0, underlying_age_s=5.0)
    v = r6_profit_target(intent, _ctx())
    assert not v.passed, v
    assert "exit ladder" in v.detail


# --------------------------------------------- finding 18: R2 on marked equity

# One $142 lot already held, one $250 position elsewhere: $392 at cost on a
# $1,000 float leaves $608 of cash. Consistent books only -- cash plus cost is
# what the portfolio's own `float_equity()` reads with no marks.
HELD = {"OTHER": 250.0, "TSLA260918C00380000": 142.0}
CASH_AT_COST = FLOAT - sum(HELD.values())


def test_an_unrealised_gain_on_another_position_loosened_the_per_position_cap():
    """The probe, reproduced: $250 float cap, a second $142 lot is $284.

    With the other position marked up $250 the equity field read $1,250 and R2
    passed, because its cap was 25% of *marked* equity -- $312.50.
    """
    q = quote(bid=1.38, ask=1.42, last=1.40)
    intent = _production_intent(q)
    flat = r2_max_position(intent, _ctx(_account(equity=FLOAT, cash=CASH_AT_COST,
                                                 held=HELD)))
    up = r2_max_position(intent, _ctx(_account(equity=1250.0, cash=CASH_AT_COST,
                                               held=HELD)))
    assert not flat.passed
    assert not up.passed, up
    assert "at cost" in up.detail


def test_an_unrealised_gain_loosened_r2_when_the_book_was_not_supplied_either():
    """The lab and the replay supply no book; their float is ``capital``."""
    q = quote(bid=2.58, ask=2.62, last=2.60)       # $262 an order
    intent = _production_intent(q)
    assert not r2_max_position(intent, _ctx(_account(equity=1250.0))).passed


def test_r2_on_the_book_at_cost_changes_nothing_without_an_open_winner():
    """Requirement zero: only the unrealised gain is taken out.

    Flat book, a book whose other position is at cost, and a drawn-down book:
    the cap is exactly what it was. A lot inside the cap still passes on a
    marked-up book.
    """
    q = quote(bid=1.38, ask=1.42, last=1.40)
    intent = _production_intent(q)
    other = {"OTHER": 250.0}
    for equity, cash, held in ((FLOAT, FLOAT, {}),
                               (FLOAT, FLOAT - 250.0, other),
                               (1250.0, FLOAT - 250.0, other),
                               (900.0, FLOAT - 250.0, other)):
        v = r2_max_position(intent, _ctx(_account(equity=equity, cash=cash, held=held)))
        assert v.passed, (equity, v)
    # Marked down to $500: cap $125, so the $142 lot refuses -- as it did before.
    v = r2_max_position(intent, _ctx(_account(equity=500.0, cash=FLOAT - 250.0,
                                              held=other)))
    assert not v.passed and "$125" in v.detail


def test_r2_sizes_a_book_seeded_above_capital_on_its_own_float():
    """Requirement zero, the other direction: no second float from configuration.

    A portfolio can be seeded with a float of its own (``Portfolio.float_amount``
    says a book seeded from a broker balance would differ from ``capital``). At
    cost, with no mark in it, that book's equity *is* its float, so R2 sizes on
    it exactly as before: $2,000 at cost, $500 cap, a second $142 lot passes.

    This book carries no unrealised gain (equity and ``cash + held cost`` are
    both exactly $2,000), so this test does not exercise finding 18's fix at
    all -- it passes identically before and after that change, which is the
    point: it pins the *other* design decision the same ``_unmarked_basis``
    function makes, that a declared ``capital`` below the book's own float must
    never become a second, tighter cap. It is mutation-sensitive to exactly
    that: folding ``ctx.config["capital"]`` into the ``min`` unconditionally --
    the "rejected ``min(equity, capital)`` alternative" -- drops the cap to
    $500 x 0.25 = $125 and this $142 lot would then fail.
    """
    q = quote(bid=1.38, ask=1.42, last=1.40)
    held = {"TSLA260918C00380000": 142.0}
    acct = _account(equity=2000.0, cash=2000.0 - 142.0, held=held)
    # The dollar ceiling is lifted: since the capital ledger R2 caps a position at
    # min(25% of the base, max_cost_per_contract), and at $250 it would hide the
    # property this test pins (the BASIS is the book's own $2,000, not a second
    # float read from configuration). With the ceiling out of the way the cap is
    # 25% of whichever basis was used, exactly as before.
    assert r2_max_position(_production_intent(q),
                           _ctx(acct, max_cost_per_contract=1000.0)).passed


def test_r2_without_a_declared_float_or_a_book_reads_equity_as_before():
    """No book and no ``capital`` key: nothing to take the lesser of."""
    q = quote(bid=2.58, ask=2.62, last=2.60)
    cfg = _cfg(max_cost_per_contract=1000.0)        # the ceiling is not this test's subject
    cfg.pop("capital")
    ctx = RuleContext(account=_account(equity=1250.0), config=cfg,
                      now=TRADING_TS, asof=ASOF)
    assert r2_max_position(_production_intent(q), ctx).passed   # $262 <= $312.50


def test_an_unrealised_gain_already_tightens_r15_so_its_basis_is_left_marked():
    """Why R15 was not given R2's ``min``: on R15 a marked gain is not a loosening.

    ``deployed = equity - cash`` rises by the whole gain while the ceiling rises
    by only ``max_total_exposure_fraction`` of it, so the room left for a new
    order *falls* as a position is marked up. Taking the lesser there would
    tighten twice and refuse orders the float can fund. Pinned so nobody
    "completes" the finding's guard snippet without reading this.

    The directional check below (``marked_up < at_cost``) holds regardless of
    whether R15's *ceiling* is capped at ``capital`` or not -- deployed money
    rising with the mark shrinks the room either way, so it cannot by itself
    tell "R15 stayed on marked equity" apart from "R15 was given R2's ``min``
    too". The pinned probe that follows can: at a $1,000 float with a $250
    winner marked to $500 (equity $1,250, cash $750), the true ceiling is
    ``0.95 x 1,250 = $1,187.50`` against $500 deployed, $687.50 of room, so a
    $600 order must pass. Capping the ceiling at ``min(equity, capital)`` --
    the finding's own guard snippet, applied to R15 as well as R2 -- puts the
    ceiling at ``0.95 x 1,000 = $950``, only $450 of room, and the same $600
    order would then be refused.
    """
    def room(equity: float, cash: float) -> float:
        lo, hi = 0.0, 5000.0
        for _ in range(60):
            mid = (lo + hi) / 2
            q = quote(bid=mid / 100 - 0.01, ask=mid / 100, last=mid / 100)
            it = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                             limit_price=mid / 100, submitted_at=TRADING_TS,
                             profit_target=1e9, quote_age_s=60.0,
                             underlying_age_s=5.0)
            ok = r15_concurrent_exposure(it, _ctx(_account(equity=equity, cash=cash))).passed
            lo, hi = (mid, hi) if ok else (lo, mid)
        return lo
    at_cost = room(equity=FLOAT, cash=750.0)          # $250 position at cost
    marked_up = room(equity=1250.0, cash=750.0)       # the same position at $500
    assert marked_up < at_cost

    # The pinned probe: a value, not just a direction, so a `min(equity,
    # capital)` mutation on R15's ceiling is caught even though it preserves
    # the inequality above.
    q = quote(bid=5.98, ask=6.02, last=6.00)                    # $600 net debit
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=6.02, submitted_at=TRADING_TS,
                         profit_target=1e9, quote_age_s=60.0, underlying_age_s=5.0)
    v = r15_concurrent_exposure(intent, _ctx(_account(equity=1250.0, cash=750.0)))
    assert v.passed, v


# ----------------------------------- finding 19: unknown open interest reported

def test_r3_reported_an_unpublished_open_interest_as_a_measured_zero():
    q = quote(open_interest=0.0, open_interest_known=False)
    v = r3_liquidity_gate(_production_intent(q), _ctx())
    assert not v.passed
    assert "not published" in v.detail, v.detail
    assert "open interest 0 below" not in v.detail


def test_r3_still_reports_a_published_zero_as_a_measurement():
    q = quote(open_interest=0.0, open_interest_known=True)
    v = r3_liquidity_gate(_production_intent(q), _ctx())
    assert not v.passed
    assert "open interest 0 below 200" in v.detail


def test_r3_decision_on_unknown_open_interest_is_unchanged():
    """Requirement zero: only the words moved.

    A floor of 0 is how ``intraday_exit_replay`` says the test did not run on a
    recording that carries no open interest, and it must still admit; the live
    floor of 200 must still refuse. Evaluated through the full rule set so the
    reason code is R3's.
    """
    q = quote(open_interest=0.0, open_interest_known=False)
    intent = _production_intent(q)
    assert r3_liquidity_gate(intent, _ctx(min_open_interest=0)).passed
    assert "R3" in evaluate(intent, _ctx()).reason_codes
