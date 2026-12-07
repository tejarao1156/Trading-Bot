"""The rule engine.

Every rule is an independent, individually testable gate returning a
:class:`Verdict`. An order passes all of them or it is rejected with a reason
code that names the rule. Rejections are recorded, never silent.

The rules are not preferences. Each is derived from measurement on the live TSLA
chain, and the docstring of each says what the measurement was. Changing a
threshold without repeating the measurement is how a system quietly starts
losing money.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from tbot.data.events import (
    earnings_blackout_mode,
    earnings_coverage,
    is_in_event_window,
    same_day_cutoff,
)
from tbot.market_calendar import ET, can_submit_order, session_for
from tbot.risk.cost_gate import LADDER_TARGET_FRACTION, cost_gate
from tbot.risk.order import UNKNOWN_RIGHT, AccountState, OrderIntent, OrderType, Side
from tbot.risk.portfolio import per_contract_ceiling

log = logging.getLogger(__name__)

__all__ = [
    "LONG_TERM",
    "RULES",
    "RiskDecision",
    "RuleContext",
    "Verdict",
    "evaluate",
    "passes_liquidity",
]

LONG_TERM = "long_term"
"""The long-term strategy's own ``meta["strategy"]`` tag (LONG-TERM, 27 Oct 2026).

A plain string literal, not an import of ``tbot.paper_trading.compute.long_term.LONG_TERM``, so this module
stays free of any dependency on the compute package (``paper_trading.compute.long_term`` reads
``config["max_spread_fraction"]``/``["min_open_interest"]`` directly rather than importing
``passes_liquidity`` from here, for exactly the same reason: no cycle either way).
``test_the_long_term_strategy_tag_is_the_same_string_everywhere`` holds the two equal.
"""


@dataclass(frozen=True, slots=True)
class Verdict:
    rule: str
    passed: bool
    detail: str = ""

    @staticmethod
    def ok(rule: str, detail: str = "") -> Verdict:
        return Verdict(rule, True, detail)

    @staticmethod
    def fail(rule: str, detail: str) -> Verdict:
        return Verdict(rule, False, detail)


@dataclass(frozen=True, slots=True)
class RuleContext:
    """Everything a rule may consult. Rules never reach outside this."""

    account: AccountState
    config: dict
    now: dt.datetime
    asof: dt.date
    front_iv: float | None = None       # nearest-expiry at-the-money implied vol
    baseline_iv: float | None = None    # the next expiries' at-the-money implied vol
    # Every usable (expiry, implied) reading, ascending by expiry. Lets R10
    # judge a candidate's OWN expiry against what is priced behind it, rather
    # than only the term structure's own front -- which may be an expiry
    # nobody can buy. See `Engine._term_structure`.
    iv_curve: tuple[tuple[dt.date, float], ...] | None = None
    # PAPER-LOSS-HALTS-OFF (18 Nov 2026): False only for a real-tier `long_term` BUY on a paper
    # profile whose `paper_friction_budget_enabled` switch is off. `Engine._rule_context` sets it
    # from the live config. Since REPLAY-R7 (24 Nov 2026) so does the nightly rule loop's replay,
    # for a `long_term` rule only, from the rule's own frozen config (`replay._r7_is_off_for`, a
    # copy of the engine's predicate). The Strategy Lab, the older exit replay and every hand-built
    # context keep the default True, so they keep the old gate: ``tests/test_paper_loss_halts_off.py``.
    # R7 then passes with "not enforced on paper" instead of judging the day's spend.
    r7_enforced: bool = True
    # R17-SPAN-LIFT (plan item L1, 7 Dec 2026): True only for a BUY-only, real-tier `long_term` intent that passed the F2 gate (it carries
    # `meta["long_term"]["rule"]`), on a paper profile, while the same-day sale is on and `earnings_blackout_mode` is `same_day` and the switch
    # `long_term_r17_span_lift` is on. `Engine._rule_context` is the ONE producer (the `r7_enforced` precedent); the Strategy Lab, the older exit
    # replay, the nightly rule loop's replay (it cannot see the F2 record) and every hand-built context keep the default False. R17 lifts ONLY its
    # spanning half for it: the report-day 14:00 ET cut-off, the deliveries and FOMC windows and the blind-calendar refusal are untouched.
    r17_span_lifted: bool = False


@dataclass(frozen=True, slots=True)
class RiskDecision:
    allowed: bool
    verdicts: list[Verdict]

    @property
    def failures(self) -> list[Verdict]:
        return [v for v in self.verdicts if not v.passed]

    @property
    def reason_codes(self) -> list[str]:
        return [v.rule for v in self.failures]

    def __str__(self) -> str:
        if self.allowed:
            return "ALLOWED"
        return "REJECTED: " + "; ".join(f"{v.rule} ({v.detail})" for v in self.failures)


# --------------------------------------------------------------------- rules

def r1_capital_floor(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """Spreads require a margin account, which requires $2,000 of equity.

    Measured: the cheapest contract meeting the liquidity gate costs $470, which
    needs $1,880 at a 25% maximum position. Below the Reg T floor a margin
    account cannot hold a spread at all.
    """
    floor = 2000.0
    if intent.is_spread and ctx.account.account_type == "cash":
        return Verdict.fail("R1", "a cash account cannot hold a spread")
    if intent.is_spread and ctx.account.equity < floor:
        return Verdict.fail("R1", f"equity ${ctx.account.equity:,.0f} below the ${floor:,.0f} margin floor")
    return Verdict.ok("R1")


def _already_held_by_this_order(intent: OrderIntent,
                                account: AccountState) -> float | None:
    """Cost basis the book already carries in the contracts this order buys.

    Short legs are deliberately excluded. Selling a contract the book is long
    *reduces* the holding, so adding its basis to the order about to reduce it
    would refuse the one order that makes the position smaller. Only the legs
    that add to a holding are counted, which is the case the cap is about.

    ``None`` when the account did not supply the mapping -- see
    :attr:`AccountState.held_cost_by_occ`. Not zero: the two are different
    facts and the caller has to be able to say which it had.
    """
    if account.held_cost_by_occ is None:
        return None
    total = 0.0
    counted: set[str] = set()
    for leg in intent.legs:
        if leg.is_short:
            continue
        occ = leg.quote.occ_symbol
        if occ in counted:
            continue
        counted.add(occ)
        total += account.held_cost(occ) or 0.0
    return total


def _unmarked_basis(ctx: RuleContext) -> float:
    """Float equity with no unrealised gain in it: what R2 sizes the cap on.

    ``AccountState.equity`` is marked, so an open winner carries it above the
    float until the gain is realised -- and a cap sized on it loosens on a
    number that can be gone by the close. So the basis is the marked figure,
    never more than the book **at cost**:

    * With the book supplied (``held_cost_by_occ``, which the engine always
      supplies) that is ``cash + sum(held cost)``. For a long-premium book it
      is exactly ``Portfolio.float_equity()`` without marks, and
      ``Book.swept`` runs on every fill, so it never exceeds the portfolio's
      own float. It removes the unrealised gain and nothing else: a realised
      gain is swept before it can get here, and a book seeded with a float of
      its own is sized on that float rather than on a second copy read from
      configuration that could disagree with it.
    * Without it -- the lab and the exit replay, which start their portfolio at
      ``capital`` -- the declared float, ``capital``, as R7 reads.

    The lesser in both, so an unrealised *loss* still tightens at once.
    """
    basis = ctx.account.equity
    held = ctx.account.held_cost_by_occ
    if held is not None:
        return min(basis, ctx.account.cash + sum(held.values()))
    mandate = ctx.config.get("capital")
    if mandate:
        basis = min(basis, float(mandate))
    return basis


def r2_max_position(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """No **position** exceeds 25% of capital -- the holding, not the order.

    Below that fraction no contract clears the liquidity gate, and above it a
    single trade can end the account.

    **The cap is on what the account ends up holding.** Until 2026-09-21 this
    rule read ``intent.net_debit`` and nothing else about the book, so it capped
    an *order* rather than a position, and the account's only other view of what
    it already held was ``AccountState.open_positions`` -- a bare count, which
    cannot see concentration at all because ``Portfolio.positions`` is keyed on
    the contract and three lots of one symbol are one position. So three
    separate one-lot orders for the same contract each passed independently,
    and passed all eighteen rules with it.

    Reproduced by execution twice, independently. On a $1,000 float with the
    $142 contract the suite uses, lots 1 through 6 were every one of them
    ALLOWED and a single contract reached **$852.00 -- 3.41x the $250 cap, 85.2%
    of the float** -- before anything refused; what refused was R15's
    *portfolio* ceiling at 95%, not this rule. On the live book two lots had
    already done it: ``TSLA260925C00397500`` at a $294.00 basis was 31.5% of the
    $932.07 float equity this rule reads, 126% of the $233.02 cap then in force,
    and ``TSLA260928C00390000`` at $466.00 was 50.7% of $919.36, 200% of the
    cap.

    Nothing else caught it, and it is worth naming why, because each looks as
    though it should have. R16's ``max_cost_per_contract`` tests one contract's
    *sticker price* (``ask x 100``), which is $142 on the seventh lot exactly as
    it was on the first. R15's ``max_concurrent_positions`` counts positions,
    and stacking one symbol never increments it. R15's exposure test does see
    the money, but at ``max_total_exposure_fraction`` 0.95 it is a whole-float
    backstop and not a per-position cap.

    When ``held_cost_by_occ`` was not supplied this measures the arriving order
    alone -- the old behaviour -- and says so in its verdict. A silent fallback
    would make "the book was never consulted" indistinguishable from "the book
    was consulted and is flat".

    **The cap is a fraction of the float, never of an unrealised gain.** Until
    2026-09-23 it was ``equity * frac`` on marked float equity, so a winner
    elsewhere in the book raised it: with another position marked up $250 on a
    $1,000 float the cap read $312.50 and a second $142 lot -- $284 of one
    contract -- passed, the stacking this rule was fixed for. The basis is now
    :func:`_unmarked_basis`: marked equity, never more than the book at cost.
    With no winner open nothing changes, and a loss still tightens at once.

    **The cap also has a dollar ceiling** (the capital ledger, design 4.8): it is
    ``min(fraction x basis, max_cost_per_contract)``, so money added to the float
    buys more positions, never a bigger one, and raising trade size is one explicit
    setting rather than a side effect of a deposit. A ``max_cost_per_contract`` of
    zero means no ceiling, exactly as R16 reads it. With the recorded ledger the
    ceiling never binds (the basis is at most the $1,000 float, so a quarter of it
    is at most $250), which is why this changed no verdict there.

    **It refuses everything while the sizing base is unknown.** When the capital
    record could not be read at boot (``capital_record_unknown`` in the config, set
    by ``app.build`` and cleared by the first successful pickup), a withdrawal that
    is on record and missing here would overstate every cap, so no entry is sized
    -- on the armed desk as well as the unarmed one. Exits are not R2's business.

    **A long-term intent (R2-LONG-TERM-CAP, 4 Nov 2026) sizes off its own dollar
    ceiling, not the fraction.** Live-read finding the same morning: the
    fraction (``max_position_fraction`` 0.4 of a ~$1,366 trading base) computed
    a ~$547 cap, and every long-term proposal that cycle priced $740-$965 --
    under ``long_term_max_cost_per_contract`` ($1,000) but over this rule's
    fraction-based number, so R2 refused every one of them, all day, regardless
    of signal quality. The operator's own words sized this strategy in flat
    dollars, not a percentage of the whole float (LONG-TERM, 27 Oct 2026:
    "you can buy maximum of $1,000... we can have 2,000 dollars at place"); R21
    already caps the $2,000 total across every open long-term lot, so a second,
    tighter, account-fraction cap on top of that was never the design, just an
    oversight this rule never carried the already-authorised number for. The
    anti-stacking check below (the reason this rule exists) still applies
    unchanged: a long-term intent can still be refused for topping up a
    contract it already holds too much of, just measured against
    ``long_term_max_cost_per_contract`` rather than the fraction.
    """
    unknown = ctx.config.get("capital_record_unknown")
    if unknown:
        # The capital record could not be read at boot, so the sizing base is
        # UNKNOWN -- not zero events. A withdrawal that is on record and missing
        # here would overstate every cap, so no entry is sized until a read
        # succeeds (the live pickup clears this). Exits are never gated by R2.
        return Verdict.fail(
            "R2", f"the capital record could not be read ({unknown}), so the "
                  f"sizing base is unknown; new entries wait for a successful "
                  f"read (exits are not stopped)")
    is_long_term = (intent.meta or {}).get("strategy") == LONG_TERM
    if is_long_term:
        # The operator's own flat dollar figure for this strategy, not a
        # fraction of the general trading float -- see the docstring above.
        cap = per_contract_ceiling(
            ctx.config, key="long_term_max_cost_per_contract")
        against = "long_term_max_cost_per_contract"
        of = ""
    else:
        frac = ctx.config["max_position_fraction"]
        basis = _unmarked_basis(ctx)
        cap = basis * frac
        # **The dollar ceiling is per POSITION as well as per order** (capital
        # ledger, design 4.8). R16 caps one contract's sticker price; this caps what
        # the account ends up HOLDING in one contract, so a float that grows past
        # $1,000 buys more positions, never a bigger one. Zero means no ceiling, as
        # R16 reads it. The text below is unchanged unless the ceiling is what bound.
        ceiling = per_contract_ceiling(ctx.config)
        ceiling_bound = cap > ceiling
        if ceiling_bound:
            cap = ceiling
        # Which number the cap was taken of, when it was not the equity field --
        # the lesson R7 paid for: "over the $250 cap" against an equity reading of
        # $1,250 cannot be traced without it.
        against = f"{frac:.0%} of equity"
        of = ("" if basis == ctx.account.equity else
              f"; {frac:.0%} of ${basis:,.2f} at cost, not of the "
              f"${ctx.account.equity:,.2f} marked equity")
        if ceiling_bound:
            of += (f"; capped at the ${ceiling:,.0f} per-position limit "
                   f"(max_cost_per_contract), whatever the float")
    held = _already_held_by_this_order(intent, ctx.account)
    if held is None:
        if intent.net_debit > cap:
            return Verdict.fail(
                "R2",
                f"cost ${intent.net_debit:,.0f} exceeds {against} "
                f"(${cap:,.0f}{of}) -- measured on this order alone; what the "
                f"book already holds in these contracts was not supplied",
            )
        return Verdict.ok(
            "R2", "this order alone is inside the cap; holdings in the same "
                  "contracts were not supplied and were not measured")
    total = held + intent.net_debit
    if total > cap:
        return Verdict.fail(
            "R2",
            f"would hold ${total:,.0f} of this contract (${held:,.0f} already "
            f"plus ${intent.net_debit:,.0f} now), over {against} "
            f"(${cap:,.0f}{of})",
        )
    return Verdict.ok("R2")


def passes_liquidity(quote, config: dict, *, is_long: bool = True) -> bool:
    """The R3 liquidity test for a single quote, callable before an intent exists.

    R3 is the authority on what is liquid enough to trade, but it can only run
    on a fully-formed ``OrderIntent``, which is far too late for a proposer that
    has to choose between thousands of contracts. Without a shared predicate the
    two drifted apart: the contract table filtered only on expiry, volume and
    distance from spot, so the proposer ranked and proposed a contract that R3
    then rejected on every single cycle.

    That is worse than it sounds. The cycle has a 30-second deadline, so
    candidates spent on contracts that can never pass are candidates a tradeable
    one never gets.

    Both paths now read this, and both read it from the same config keys, so
    they cannot disagree again.
    """
    mid = quote.mid
    if mid is None or mid <= 0:
        return False
    if is_long and mid < config["min_premium"]:
        return False
    frac = quote.spread_fraction
    if frac is None or frac > config["max_spread_fraction"]:
        return False
    return quote.open_interest >= config["min_open_interest"]


def r3_liquidity_gate(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """Bid-ask at most 5% of mid and open interest at least 200, on **every** leg.
    Premium at least $0.50 on the **long** leg only.

    Measured on 4,505 quotable TSLA contracts: options under $0.25 have a median
    bid-ask of 100% of mid, and the $0.50-$1.00 bucket 50%. Those are unbuyable
    at any edge. Above $5 the median falls to 6.5%, and above $15 to 3.3%.

    The floor is ``min_premium``, and it is $0.50, not the "$5" this docstring
    claimed until 2026-09-09. The floor was only ever a proxy for "cheap options
    have terrible spreads", which ``max_spread_fraction`` measures directly; at
    a $2.00 floor the operator's per-contract cap left zero tradeable contracts,
    and at $0.50 thirty-nine survive with a 3.4% median spread. A docstring
    citing a limit ten times the enforced one makes every acceptance between
    them look like a bug.

    The premium floor deliberately does not apply to the short leg of a spread.
    The short leg is further out of the money and therefore always cheaper, so a
    blanket floor would make wide debit spreads impossible — and wide spreads
    are exactly what the friction measurements say to use. What matters for the
    short leg is that it is liquid, which the spread-fraction and open-interest
    checks already establish directly.
    """
    min_prem = ctx.config["min_premium"]
    max_spread = ctx.config["max_spread_fraction"]
    min_oi = ctx.config["min_open_interest"]
    for leg in intent.legs:
        q = leg.quote
        mid = q.mid
        if mid is None:
            return Verdict.fail("R3", f"{q.occ_symbol} has no two-sided quote")
        if not leg.is_short and mid < min_prem:
            return Verdict.fail("R3", f"{q.occ_symbol} premium ${mid:.2f} below ${min_prem:.2f}")
        if q.spread_fraction > max_spread:
            return Verdict.fail(
                "R3", f"{q.occ_symbol} spread {q.spread_fraction:.1%} above {max_spread:.1%}"
            )
        if q.open_interest < min_oi:
            if not q.open_interest_known:
                # The same refusal, in words that are true. The source
                # published no open interest and the parser stood in 0.0;
                # "open interest 0" would report a measurement nobody made,
                # and an operator could not tell a thin contract from an
                # unreported one. The decision is unchanged: unknown is
                # refused against a live floor, and a floor of 0 -- how the
                # replay says the test did not run -- still admits it.
                return Verdict.fail(
                    "R3", f"{q.occ_symbol} open interest not published by the "
                          f"source; refused as unknown against the {min_oi} floor")
            return Verdict.fail(
                "R3", f"{q.occ_symbol} open interest {q.open_interest:.0f} below {min_oi}"
            )
    return Verdict.ok("R3")


def r4_single_leg_delta(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """A single leg sits between delta 0.08 and 0.65.

    Lower deltas need implausible moves to reach a target: a delta-0.11 contract
    needs TSLA to move $4.61 to gain $50. That is the cost of the band's lower
    edge, and it is paid deliberately: the highest delta a per-contract cap of
    this size could reach on the live chain was 0.12, so a 0.40 floor excluded
    everything affordable, which is a halt rather than a rule.

    The band is ``single_leg_delta_min``/``max``. This docstring said "0.40 and
    0.65" until 2026-09-09, months after config was widened to 0.08, so a reader
    checking whether a delta-0.12 acceptance was correct was told it was a bug.

    **A leg-less intent refuses here rather than raising.** ``is_spread`` is
    ``len(legs) > 1``, so an empty ``legs`` is "not a spread" and fell through to
    ``legs[0]``: an ``IndexError`` inside the risk gate, which ``evaluate`` does
    not catch and which took every other rule's verdict with it (R10 had been
    taught the same lesson and said so in its own docstring). The delta of a
    contract the order does not name cannot be read, so the answer is the same
    one R10 gives -- a refusal that carries its rule code and its reason. No
    producer builds one (every one makes a single ``Leg``); this is the
    regression net, guarded by
    ``test_a_legless_intent_raised_out_of_the_risk_gate``.
    """
    if intent.is_spread:
        return Verdict.ok("R4", "not a single leg")
    if not intent.legs:
        return Verdict.fail(
            "R4", "no legs: the delta band cannot be read from an order that "
                  "names no contract")
    lo = ctx.config["single_leg_delta_min"]
    hi = ctx.config["single_leg_delta_max"]
    d = abs(intent.legs[0].quote.delta)
    if not (lo <= d <= hi):
        return Verdict.fail("R4", f"delta {d:.2f} outside {lo:.2f}-{hi:.2f}")
    return Verdict.ok("R4")


def r5_spread_width(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """A debit spread is 15 to 30 points wide.

    Measured medians: a $2-3 wide spread loses 66% of its maximum profit to
    bid-ask friction. A $16-30 wide spread loses 4%. Width is the lever.
    """
    if not intent.is_spread:
        return Verdict.ok("R5", "not a spread")
    w = intent.spread_width
    lo = ctx.config["spread_width_min"]
    hi = ctx.config["spread_width_max"]
    if w is None or not (lo <= w <= hi):
        return Verdict.fail("R5", f"width {w} outside {lo:.0f}-{hi:.0f}")
    return Verdict.ok("R5")


_LADDER_TARGET_FRACTION: float = LADDER_TARGET_FRACTION
"""``ExitRules.target_fraction`` as declared: the rung the live exit ladder takes.

Read from the declaration rather than from ``ExitRules()``, whose other fields
load the config -- R6 runs once per candidate per cycle. ``Engine.exit_rules``
is ``field(default_factory=ExitRules)`` and no production path builds it any
other way, so this is the fraction the engine exits on.
``test_r6_reads_the_same_target_fraction_the_engine_exits_on`` pins the pair.
"""


def r6_profit_target(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """The target must exceed ``target_friction_multiple`` times measured round-trip friction.

    The multiple was ten until 2026-10-05. The operator, on paper money, lowered it to
    four and added a $12 quick-profit exit tier (CLAUDE.md section 4 records the
    override and the way back); the single-leg target tested here is then the SMALLEST of
    the stated target, the ladder's +50% of the premium and ``quick_profit_dollars``, and
    the failure message names whichever one it used.

    Measured: friction runs $15-$46 per round trip, so a $100 target loses 15% to
    46% of itself before the trade can be right. The honest floor is about $150
    on a single leg.

    Both sides are **per contract**, and that is the whole of this rule's care
    about size. ``profit_target`` is documented per contract and all three
    producers set it that way; ``intent.round_trip_friction()`` is the whole
    order and multiplies by quantity. Comparing the two directly made the
    required threshold grow with size while the target it was measured against
    stood still, so a $40 target against $4.00 of friction passed at one
    contract and was rejected at two. Position sizing above one contract was
    structurally impossible, which app.py's `sig.quantity` path reaches.

    A cost ratio is scale-free: buying twice as much of the same contract doubles
    both the friction and the money at stake, and does not make the trade any
    cheaper or dearer relative to its target.

    **The target is the one the exit ladder will actually take.** Until
    2026-09-23 this read ``intent.profit_target`` alone, and every production
    producer -- ``app.py`` twice and ``shadow_learning/compute/signal_desk.py`` -- writes that
    field as ``quote.round_trip_friction() * target_friction_multiple``. At one
    contract the rule compared a number with itself and could refuse nothing:
    a 100%-wide quote, bid $0.50 / ask $1.50, passed it, and only R3 and R7
    stood between the house's first rule and the order. What the position
    really aims at is ``ExitRules.target_fraction`` of the premium paid, and
    nothing in the rule engine read that, so the claim in ``exits.py`` that
    lowering it "would reject the widest permitted contracts" was false.

    So for a single bought contract -- the shape every live producer builds,
    and the only one the per-contract exit ladder prices -- the target is the
    lesser of the stated one and ``target_fraction x limit x 100``. The lesser,
    so a book that states a lower aim (the lab states its own fraction of the
    limit) is judged on it and never raised. A spread keeps its stated target:
    the ladder exits each leg as its own position and has no spread target to
    read.

    Requirement zero, argued and measured. A live buy limit is
    ``marketable_limit("buy")``, the ask rounded up, so it is never below the
    mid; R3 caps the spread at ``max_spread_fraction`` (5%) of mid; so half the
    limit is at least ten spreads and R6 refuses nothing R3 admits at the live
    thresholds. Measured over 230 recorded option-book files from 2026-09:
    **1,012,380 R3-passing rows, 0 refused**, the tightest with $1.00 of
    headroom. What it adds is that the invariant now holds by rule rather than
    by coincidence: a lower ``target_fraction`` or a higher multiple binds here.
    """
    friction = intent.round_trip_friction()
    if friction is None:
        return Verdict.fail("R6", "friction not computable from these quotes")
    if intent.profit_target is None:
        return Verdict.fail("R6", "no profit target set")
    per_contract = friction / max(1, intent.quantity)
    # The arithmetic is `tbot.risk.cost_gate.cost_gate`, the one the opening drive, the signal
    # desk, the candidate funnel and the week table also call BEFORE they rank, so the line
    # they refuse on and the line this rule refuses on cannot drift apart
    # (`test_the_cost_gate_line_was_computed_in_two_places`). Everything R6 said about the
    # target above -- the lesser of the stated target, the ladder's +50% of the premium and,
    # with the quick-profit exit on, its tier -- is decided there, for a single bought leg;
    # a spread keeps its stated target. `_LADDER_TARGET_FRACTION` is passed in so the pin
    # on this module's name for it still means something.
    gate = cost_gate(
        per_contract, intent.limit_price, ctx.config,
        stated_target=intent.profit_target,
        single_long_leg=len(intent.legs) == 1 and not intent.legs[0].is_short,
        ladder_fraction=_LADDER_TARGET_FRACTION,
        # LONG-TERM (27 Oct 2026): that strategy's own exit never sells off the ladder's +50%
        # rung or the quick-profit tier, so its friction is judged against its OWN stated target
        # alone, the same shape of exception a spread already has. Every other intent (no
        # `meta["strategy"] == LONG_TERM`) takes `long_term=False`, the default, unchanged.
        long_term=(intent.meta or {}).get("strategy") == LONG_TERM)
    if not gate.ok:
        return Verdict.fail(
            "R6",
            f"target ${gate.target:.0f} a contract ({gate.whose}) below "
            f"{gate.multiple:g}x friction (${gate.required:.0f})",
        )
    return Verdict.ok("R6")


def r7_friction_budget(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """The day's bid-ask spend is capped at 5.0% of capital.

    This is what replaces a fixed trades-per-day number. Thirty trades a day at
    measured friction would cost several times the account.

    The figure is ``daily_friction_budget_fraction``. It was 1%, then 2.5% from
    2026-09-09 -- two single legs cost 1.5% of a $2,000 account in bid-ask and
    one 15-30 wide debit spread costs 2.0%, so a 1% budget blocked every wide
    spread, the instrument the friction measurements say to prefer -- and it is
    5.0% since the per-trade cap became $500.

    The fraction is applied to equity, so it is not the same rule at every
    size, and it has to clear what the other limits already permit: R3 refuses
    a bid-ask above ``max_spread_fraction`` of mid, R16 caps the day's premium
    at ``daily_trading_budget``, and a round trip costs one full spread, so a
    fully compliant day cannot exceed ``daily_trading_budget * 5%`` -- $45 at
    today's $900. A budget equal to that ceiling fires on the last trade of
    precisely the day the
    other rules allow, and fires silently. ``config.py`` carries the
    measurements; a guard test fails if the pair ever contradicts itself again.

    **The basis is the lesser of the mandate and what the book has left**, and
    each half is there for its own reason.

    *Lesser.* ``AccountState.equity`` is ``Portfolio.float_equity(marks)`` --
    marked, not realised -- and the reserve only ratchets on a realised sweep,
    so an open winner marked up carries float equity above the float itself. A
    $250 position marked +40% took the day's churn cap from $25.00 to $30.00 on
    an unrealised number that can be gone by the close. This repository has
    already paid twice for money above the float loosening a gate -- a swept
    profit reaching ``AccountState.equity``, and a swept profit raising the
    proposer's cap -- and the answer both times was that it does not.

    *What is left.* On a drawn-down book the equity-scaled figure is the
    tighter of the two and it stays. It also means the structural inequality in
    ``config.py`` -- budget above ``daily_trading_budget * max_spread_fraction``
    = $22.50 -- holds only on a whole float: at $434.92, where the live book
    stood after the 2026-09-14 stop, the budget is $21.75, already $0.75 under
    that ceiling, and at $250.00 (the halt level) it is $12.50. So on a
    drawn-down book R7 can bind before R16 does. That is a refusal and not a
    loosening, and the deliberate choice is to leave it: a churn cap is not
    something to widen after a loss. What the rejection now says is *which*
    number it used, because an operator reading "over the $19 budget" against a
    config file that says $25.00 has no way to find the difference.

    The recorded consequence, stated rather than fixed here: whether a second
    trade is collected on a day is conditioned on how the first one went, which
    is a selection effect in the sample the next fortnight produces. Sizing
    ``daily_trading_budget`` so a drawn-down book can actually spend it is a
    ``config.py`` decision and belongs with the measurements there.
    """
    if not ctx.r7_enforced:
        # PAPER-LOSS-HALTS-OFF: a pass that SAYS it was not evaluated, like the other
        # "not evaluated: ..." verdicts, so a refusal log or a shadow row never reads it as a
        # budget that was checked and met.
        return Verdict.ok("R7", "not enforced on paper")
    frac = ctx.config["daily_friction_budget_fraction"]
    # `capital` is the float, which never grows; `equity` is what is left of
    # it, marked. Whichever is smaller is the honest basis for a day's churn.
    mandate = ctx.config.get("capital")
    basis = ctx.account.equity
    if mandate:
        basis = min(basis, float(mandate))
    budget = basis * frac
    friction = intent.round_trip_friction()
    if friction is None:
        # `or 0.0` here charged a one-sided quote nothing at all. Unknown is not
        # zero, least of all inside the rule whose only job is adding costs up.
        return Verdict.fail("R7", "friction not computable from these quotes")
    spent = ctx.account.friction_spent_today
    if spent + friction > budget:
        note = ""
        if spent == 0 and friction > budget:
            # Worth saying out loud: at this capital the contract's own friction
            # exceeds a whole day's budget, so the position is too expensive to
            # trade at all, not merely too late in the day.
            note = " (a single round trip exceeds the entire daily budget)"
        return Verdict.fail(
            "R7",
            f"friction ${friction:.0f} would take today's spend to "
            f"${spent + friction:.0f}, over the ${budget:.2f} budget "
            f"({frac:.1%} of ${basis:,.2f}){note}",
        )
    return Verdict.ok("R7")


def r8_limit_orders_only(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """Never a market order. Delayed data makes one unpriceable.

    **A NaN limit passed here.** ``intent.limit_price <= 0`` is the whole
    check, and IEEE 754 makes every ordered comparison against ``nan`` False,
    including ``nan <= 0``. A NaN never legitimately reaches here -- no
    producer emits one -- but this is the last gate before the adapter, and
    the adapter's own ``isfinite`` check (``webull.py:1792``) was untested
    until ``test_a_nan_limit_order_survived_untested_at_the_adapter`` closed
    that gap too. A non-finite limit must fail here explicitly rather than
    rely on a producer that could regress.

    **A zero or negative quantity passed here too**, for the same reason: this
    rule is titled "limit orders only" and read only ``order_type`` and
    ``limit_price``, never ``quantity``. Every producer already refuses
    ``quantity <= 0`` (``app._sized_for_level``'s callers) and the adapter
    refuses it again (``webull.py:1767``), so this is defence in depth, not
    the first line -- but a negative quantity makes ``net_debit`` negative,
    which would let R2, R14, R15 and R16 pass vacuously on a producer
    regression, so the house's own first rule should not be the one that lets
    it through.

    Guarded by ``test_r8_a_nan_limit_price_survived_the_nonpositive_check``,
    ``test_r8_a_zero_quantity_passed_every_rule``,
    ``test_r8_a_negative_quantity_passed_every_rule``, and, on the adapter
    side, ``test_a_zero_quantity_order_survived_untested_at_the_adapter`` and
    ``test_a_nan_limit_order_survived_untested_at_the_adapter``.
    """
    if intent.order_type is not OrderType.LIMIT:
        return Verdict.fail("R8", f"{intent.order_type.value} orders are never allowed")
    if not math.isfinite(intent.limit_price) or intent.limit_price <= 0:
        return Verdict.fail("R8", "limit price must be a finite positive number")
    if intent.quantity <= 0:
        return Verdict.fail("R8", "quantity must be positive")
    return Verdict.ok("R8")


def r9_quote_freshness(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """Refuse stale inputs, and inputs that disagree about when they are from.

    Two different questions, and they were both being asked as one.

    **Absolute age** is the chain's, against ``max_chain_staleness_s``. That is
    the real staleness bound: a limit derived from a book fifteen minutes old is
    submitted into a market that has moved, and it fills mainly when the move
    went against it. Measured: a 15-minute-stale quote on a delta-0.50 contract
    is wrong by about three times its entire bid-ask.

    **Relative lag** is the underlying's, against ``max_underlying_staleness_s``.
    This is the mixed-sources check -- a spot from one instant pricing a book
    from another. It matters because the spot is not a display value: it solves
    every implied volatility and every greek in the snapshot. Before put-call
    parity the Nasdaq path was priced against a five-minute bar close up to
    eight minutes older than the quotes it priced.

    **Where `quote_age_s` comes from**, because this rule spent its whole life
    reading a constant. Every `OrderIntent` in this tree sets it from
    `ChainSnapshot.quote_age_for(quote)` -- the worse of the book's declared age
    and any second venue's stamp on *that contract* -- and not from
    `data_age_s`, which is the assumed 900 on every Nasdaq row of the live store
    and so could never trip the absolute check. What `quote_age_for` returns
    depends on the book. On the Webull primary book, whose rows the vendor
    stamps individually (`ChainSnapshot.age_basis` is set), a stamped row reads
    the worse of the book's age and its own stamp, and a row with NO stamp reads
    the worse of the book's age and the book's OLDEST stamp -- never the median
    that `data_age_s` is, which is fresher than a row stamped hours ago
    (DATA-AGE F1; `test_an_unknown_age_was_read_as_a_fresh_one.py`). A Webull
    book that carries no stamp at all (its declared-delay fallback) and every
    book whose producer leaves `age_basis` unset (Nasdaq, Cboe, Yahoo, an
    overlay that stamps a few contracts) still return `data_age_s` for an
    unstamped row, as they always did: there is no oldest stamp to read, or the
    book never said its rows are stamped. On the live feed this tightens the
    rule only for a quotable row the vendor answered without a `quote_time`,
    which no capture on record contains. `quote_age_for` can raise the age and
    never lower it.
    `test_every_order_intent_in_the_tree_reads_the_per_contract_age` fails the
    build if a construction site goes back to the constant.

    The underlying half used to compare the **absolute** age against 120s.
    Cboe's own quotes carry a 900s assumed delay, so `underlying_age_s` is 900
    on every Cboe snapshot, and the moment that age stopped being a hardcoded
    0.0 the rule rejected every Cboe candidate unconditionally. It did not bite
    on 2026-09-08 only because the router happened to pick Nasdaq at 46s; with
    Nasdaq down the bot would have gone silent and the reason would have read as
    a rule rather than an outage. Two checks against one number, where one of
    them was already doing the job.

    **The relative half is one-signed, and this says so.** ``lag`` is
    ``underlying_age_s - quote_age_s`` and the half fails when it is POSITIVE and
    over the limit: the spot older than the book it prices, which is also what
    its message says. A negative lag -- the spot FRESHER than the row -- is not
    refused by this half; how old a row may be beside a fresh spot is bounded by
    the absolute half alone, ``max_chain_staleness_s``. Every producer in this tree
    hands over the book's own declared age as the spot's
    (``app.underlying_age_s``, ``signal_desk``), and ``quote_age_for`` never
    returns less than it, so ``lag <= 0`` for every intent they build and this
    half cannot fire on one -- by design, pinned by
    ``test_the_measured_age_cannot_loosen_r9s_relative_lag_half``
    (AUDIT-RISK-REFUTE C1: no decision depended on it -- of the 72 live entries
    matchable to a recorded snapshot the oldest row was 13.3 s -- and the
    absolute bound held). Reading it as symmetric would be a policy change and
    not a bug fix -- a row's allowed age beside a fresh spot falling from the
    chain limit to this one -- and it cannot be made here alone: the lab
    (``shadow_learning/research/lab.py``) builds its entry intents with ``quote_age_s`` from
    ``quote_age_for`` and ``underlying_age_s`` left at the dataclass's 0.0, so a
    symmetric half would refuse every lab entry on a row older than the limit
    whatever the spot was. See ``docs/audit-rules-harden.md``.

    **A non-finite age is refused, not read as fresh** (AUDIT-RISK-REFUTE C4).
    Every ordered comparison against NaN is False, so a NaN age used to walk
    through both halves above and pass; ``-inf`` as the spot's age did the same
    through a lag of ``-inf``. The two tests keep the reason they always gave an
    age they refuse (``+inf`` included) and the finiteness test runs after them.
    This is the rule's side only: ``ChainSnapshot.data_age_s`` turns a NaN
    declared delay into 0.0 upstream, before this rule sees it.
    ``test_r9_passed_a_nan_age`` and
    ``test_the_r9_hardening_changed_a_decision_on_a_finite_age`` guard both.
    """
    max_lag = ctx.config["max_underlying_staleness_s"]
    max_c = ctx.config["max_chain_staleness_s"]
    lag = intent.underlying_age_s - intent.quote_age_s
    if lag > max_lag:
        return Verdict.fail(
            "R9", f"the spot is {lag:.0f}s older than the book it prices, "
                  f"limit {max_lag}s")
    if intent.quote_age_s > max_c:
        return Verdict.fail("R9", f"chain {intent.quote_age_s:.0f}s old, limit {max_c}s")
    # An age that is not a number is an age nobody measured. Every ordered
    # comparison against NaN is False, so a NaN walked through BOTH halves above
    # and the rule that exists to refuse unknown or excessive age passed it
    # (``test_r9_passed_a_nan_age``); ``-inf`` as the spot's age made the lag
    # ``-inf`` and passed the same way. Unknown is not zero (CLAUDE.md section
    # 2), so it is refused, with the number in the reason. Placed AFTER the two
    # tests above on purpose: an intent they already refused keeps the exact
    # reason it had (``+inf`` among them), and only what they passed gets here.
    for which, age in (("quote", intent.quote_age_s),
                       ("spot", intent.underlying_age_s)):
        if not math.isfinite(age):
            return Verdict.fail(
                "R9", f"the {which} age is {age}, not a finite number; an "
                      f"unknown age is not a fresh one")
    return Verdict.ok("R9")


def r10_event_guard(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """No new position into a front-month volatility kink.

    Measured on 2026-09-03: the next day's expiry priced 72.4% implied volatility
    against 43-46% for every later expiry. Buying that contract means paying a
    28-point event premium that collapses afterwards.

    **Two tests, and the first is the one that matters.** The original rule
    asked only whether the term structure's own front -- the nearest expiry
    with a reading at all -- was kinked, and then refused any candidate
    inside ``asof + 1`` day of it. On TSLA's Monday/Wednesday/Friday expiry
    calendar the front reading is routinely a 0DTE expiry nobody can buy,
    while the real, tradeable event premium sits on the first BUYABLE expiry
    a day or two later -- which the fixed one-day window let straight
    through, because it only ever asked about the calendar distance from
    *today*, never about the candidate's own reading. Measured: Monday IV
    0.90 (0DTE, unbuyable), Wednesday 0.75, Friday and the following Monday
    both 0.45 -- Wednesday is 30 points above its own baseline and R10 used
    to pass it (BLIND-RUN-REST2, survivor 104; the same fixed window also
    let a kinked expiry two-plus days out through, survivor 0).

    So the candidate's **own** reading is asked first, against the median of
    what is priced behind *it* -- the same test, relocated to the expiry
    actually being bought rather than assumed to be the nearest one. That
    closes both gaps at once and needs no notion of "buyable" here: whatever
    the universe filter upstream did or did not let through, this is the
    last gate before a submit and it judges the contract in the order.

    The **fallback** -- the original front/baseline test inside a fixed
    window -- stays for when the candidate's own expiry has no reading in
    the curve (a multi-leg spread whose legs straddle expiries with only
    one measured, or ``iv_curve`` unavailable), so a candidate is never
    judged by a number that was not measured for it.

    **A leg-less intent refuses here rather than raising.** ``front`` is now
    computed unconditionally, before either the curve or the fallback test
    can short-circuit -- unlike the original, which only reached
    ``min(leg.quote.expiry for leg in intent.legs)`` after the aggregate
    kink had already cleared the threshold, so an empty ``intent.legs``
    almost never got there. ``evaluate`` runs every rule over whatever
    intent it is handed and a cycle never raises (this repository's own
    rule), so ``min()`` on an empty generator here would turn a malformed
    intent into an uncaught ``ValueError`` inside the risk gate itself.
    """
    if not intent.legs:
        return Verdict.fail("R10", "no legs to evaluate")
    threshold = ctx.config.get("event_iv_kink_threshold", 0.15)
    front = min(leg.quote.expiry for leg in intent.legs)
    curve = ctx.iv_curve
    if curve:
        by_expiry: dict[dt.date, float] = {}
        for e, iv in curve:
            by_expiry.setdefault(e, iv)
        own_iv = by_expiry.get(front)
        if own_iv is not None:
            # Sorted by EXPIRY, not by IV: the baseline is what is priced on
            # the next three expiries behind the candidate, matching both this
            # rule's own docstring and `Engine._term_structure`. Sorting the
            # bare IVs instead (dropping the expiry) picked the three LOWEST
            # prints anywhere on the curve -- a single far-dated, illiquid
            # low-IV strike dragged the baseline down and manufactured a kink
            # against every nearer candidate. See
            # test_r10_baselined_on_the_lowest_ivs_not_the_next_expiries.
            #
            # Counted by DISTINCT EXPIRY, not by curve entry: built from
            # `by_expiry` above, which already collapsed the curve to one
            # reading per expiry (first one seen), so two readings for the
            # same expiry occupy one slot here, not two. `_term_structure`
            # emits exactly one entry per expiry today, so this changes
            # nothing in production -- it guards the rule against a future
            # producer that emits more than one reading for an expiry, where
            # "the next three" must still mean three expiries, not three
            # prints. See
            # test_duplicate_readings_for_one_expiry_counted_as_three_expiries.
            behind = sorted(((e, iv) for e, iv in by_expiry.items() if e > front),
                            key=lambda pair: pair[0])
            if len(behind) >= 2:
                own_baseline = statistics.median(iv for _, iv in behind[:3])
                own_kink = own_iv - own_baseline
                if own_kink >= threshold:
                    return Verdict.fail(
                        "R10",
                        f"{front.isoformat()} IV {own_iv:.1%} is "
                        f"{own_kink:.1%} above the {own_baseline:.1%} median "
                        f"of what is priced behind it; event premium",
                    )
    if ctx.front_iv is None or ctx.baseline_iv is None:
        return Verdict.ok("R10", "no volatility term structure available")
    kink = ctx.front_iv - ctx.baseline_iv
    if kink < threshold:
        return Verdict.ok("R10")
    if front <= ctx.asof + dt.timedelta(days=1):
        return Verdict.fail(
            "R10", f"front-month IV kink {kink:.1%} above {threshold:.0%}; event premium"
        )
    return Verdict.ok("R10")


def r11_expiry_discipline(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """No new position in a contract expiring today after the cutoff.

    Auto-exercise at a penny in the money can turn a $470 option into a
    $37,000 stock position the account cannot fund, at which point the broker
    liquidates at a time of its choosing.
    """
    local = ctx.now.astimezone(ET)
    session = session_for(local.date())
    if session is None:
        return Verdict.ok("R11", "market closed; session gate handles this")

    cutoff_h, cutoff_m = (int(x) for x in ctx.config["expiry_no_open_after"].split(":"))
    cutoff = local.replace(hour=cutoff_h, minute=cutoff_m, second=0, microsecond=0)
    if session.is_early_close:
        # Scale the cutoff with the shorter session rather than using a constant.
        cutoff -= dt.timedelta(hours=3)

    expiring_today = [leg for leg in intent.legs if leg.quote.expiry == local.date()]
    if expiring_today and local >= cutoff:
        return Verdict.fail(
            "R11", f"cannot open a 0DTE position after {cutoff.strftime('%H:%M')} ET"
        )
    return Verdict.ok("R11")


def r12_defined_risk_only(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """Never an uncovered short option.

    A naked short has unbounded loss, which no account of this size can survive.
    """
    if intent.has_uncovered_short:
        return Verdict.fail("R12", "order contains an uncovered short leg")
    return Verdict.ok("R12")


def r13_session_gate(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """Trade only inside the regular session. Options have no extended hours."""
    ts = intent.submitted_at or ctx.now
    allowed, reason = can_submit_order(ts)
    if not allowed:
        return Verdict.fail("R13", reason)
    return Verdict.ok("R13")


def r16_operator_limits(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """The operator's own stated limits: per-contract cost, daily budget, trade count.

    These sit alongside the measured rules rather than replacing them. Both must
    pass: the operator's limits bound what they are willing to risk, and the
    measured rules bound what the market makes possible.

    **LONG-TERM (27 Oct 2026) steps ENTIRELY aside for a long-term candidate**, both this
    function's dollar-budget term (``daily_trading_budget``, a Friday-mode dial scoped to a
    $1,500 ticket, not this strategy's $1,000/$2,000 economics) and its trade-count term
    (``max_trades_per_day``, which Friday-mode set to 1 for the OTHER proposers): a long-term
    fill must not compete with the drive's or MACD/RSI's one trade a day for the SAME daily
    slot, in either direction. The strategy gets its OWN cap instead, R20 below, keyed on its
    own counter (``ctx.account.long_term_trades_today``). For every OTHER intent (no
    ``meta["strategy"] == LONG_TERM``) this function is reached exactly as before and returns
    exactly what it returns today -- byte for byte, because the line below is a no-op for them
    (``test_r16_still_refused_a_second_drive_entry_the_same_day``,
    ``test_long_term_entries_did_not_consume_friday_modes_one_trade_a_day``).
    """
    if (intent.meta or {}).get("strategy") == LONG_TERM:
        return Verdict.ok("R16")
    max_contract = ctx.config.get("max_cost_per_contract")
    if max_contract:
        # What the operator's limit means is what the position costs, and for a
        # spread that is the net debit, not the long leg's sticker price. Testing
        # each leg separately rejected every debit spread on its long leg even
        # when the short leg paid most of it back -- so no spread could ever be
        # built, and R1, R5 and R12, which exist to govern spreads, were dead
        # paths behind it.
        #
        # Latent rather than live: the proposer only ever builds single legs
        # today, so R16 has never actually seen a multi-leg intent. It is fixed
        # now so that the first spread is not rejected by a rule nobody thought
        # to re-check.
        if len(intent.legs) > 1:
            cost = abs(intent.net_debit) / max(1, intent.quantity)
            if cost > max_contract:
                return Verdict.fail(
                    "R16",
                    f"the spread costs ${cost:,.0f} net, over the "
                    f"${max_contract:,.0f} per-contract limit",
                )
        else:
            for leg in intent.legs:
                cost = leg.quote.ask * 100.0
                if not leg.is_short and cost > max_contract:
                    return Verdict.fail(
                        "R16",
                        f"{leg.quote.occ_symbol} costs ${cost:,.0f}, over the "
                        f"${max_contract:,.0f} per-contract limit",
                    )

    budget = ctx.config.get("daily_trading_budget")
    if budget:
        # The operator's budget is money *spent today*, which is what
        # `spent_today` holds. It used to be `equity - cash`, which is
        # mark-to-market exposure: it counts positions opened on earlier days
        # and it moves with the mark rather than with anything the account
        # spent. One position bought last week and marked at $1,600 exhausted a
        # $1,600 "daily budget" before the opening bell, and the rejection said
        # "would deploy $X today" about money nobody had spent today. R15 is the
        # rule that governs exposure, and it does so on its own measurement.
        spent = ctx.account.spent_today
        if spent is None:
            # Unknown, so the gate is not dropped -- but it stops claiming to be
            # something it is not. Neither producer supplies the day's spend
            # yet; until one does this is the old exposure figure, named.
            exposure = ctx.account.equity - ctx.account.cash
            if exposure + intent.net_debit > budget:
                return Verdict.fail(
                    "R16",
                    f"${exposure + intent.net_debit:,.0f} of open exposure, over the "
                    f"${budget:,.0f} daily budget -- measured as mark-to-market "
                    f"exposure, not today's spend, which was not supplied",
                )
        elif spent + intent.net_debit > budget:
            return Verdict.fail(
                "R16",
                f"would spend ${spent + intent.net_debit:,.0f} today, over the "
                f"${budget:,.0f} daily budget",
            )

    max_trades = ctx.config.get("max_trades_per_day")
    if max_trades and ctx.account.trades_today >= max_trades:
        return Verdict.fail(
            "R16", f"{ctx.account.trades_today} trades today, limit {max_trades}"
        )
    return Verdict.ok("R16")


def r20_long_term_daily_limits(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """The long-term strategy's OWN daily-fire cap (LONG-TERM, 27 Oct 2026), decoupled from R16.

    A no-op for every intent that is not this strategy's own
    (``meta["strategy"] == tbot.risk.rules.LONG_TERM``): R16's carve-out above sends those
    nowhere near this rule's refusal, but it still has to answer ``ok`` for them, never silently
    skip them, so every candidate still gets a verdict from every rule in :data:`RULES`.

    ``ctx.account.long_term_trades_today`` is a NEW, separately-computed counter
    (``Engine._account_state``), filtered to ``meta.get("strategy") == LONG_TERM`` the same way
    ``trades_today`` already counts every other entry -- a parallel counter, not a shared one, so
    this rule and R16 count independently
    (``test_a_second_long_term_entry_past_its_own_daily_cap_was_refused_by_r20_not_r16``).

    R2 (per-position cap), R15 (concurrent exposure), R7 (daily friction budget) and R17
    (earnings blackout) are NOT exempted for a long-term candidate -- only R16's two
    Friday-mode-specific terms are, above. This is the narrowest carve-out that satisfies the
    requirement, and the only other place (besides R16 and R6's cost gate) this build touches a
    shared risk rule at all.
    """
    if (intent.meta or {}).get("strategy") != LONG_TERM:
        return Verdict.ok("R20")
    cap = ctx.config.get("long_term_max_fires_per_day")
    if cap and ctx.account.long_term_trades_today >= cap:
        return Verdict.fail(
            "R20", f"{ctx.account.long_term_trades_today} long-term trades today, limit {cap}"
        )
    return Verdict.ok("R20")


def r21_long_term_capital_envelope(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """The operator's own capital envelope for the long-term strategy (B3, 28 Oct 2026):
    "we can have 2,000 dollars at place" (``long_term_capital_dollars``).

    **The gap this closes.** The dial was read into ``tbot.paper_trading.compute.long_term.LongTermProfile.
    capital_dollars`` the night the strategy shipped (27 Oct) and never consulted by any rule.
    An independent verifier's run (``docs/audit/fix-INTEGRATION-FINAL-verify.md``, B3) filled
    five $500 long-term lots -- $2,500 of open cost against a $2,000 dial -- with only R20's
    unrelated 5-fires-a-day cap, not this dial, stopping a sixth. A stale or zero row did
    nothing either way, because nothing read it in either case.

    A no-op for every intent that is not this strategy's own
    (``meta["strategy"] == tbot.risk.rules.LONG_TERM``), the identical shape R20 above uses, so
    it answers ``ok`` for every other proposer's candidate rather than silently skip them.

    For a long-term candidate: refuse when ``ctx.account.long_term_open_cost`` -- every
    CURRENTLY OPEN long-term lot's cost basis, summed fresh for this candidate by
    ``Engine._account_state`` (CLAUDE.md section 4: "account state is recomputed for every
    candidate, never once per tick"), never a count taken once at the top of the cycle -- plus
    THIS candidate's own cost (``intent.net_debit``) would exceed the envelope.

    Zero or missing ``long_term_capital_dollars`` means no envelope, the same "0 means no
    ceiling" convention R16's ``max_cost_per_contract`` and R2's dollar ceiling already use: a
    blank or mistyped dial must never turn into "refuse every long-term candidate", which is the
    opposite direction of the mistake this rule exists to catch.
    """
    if (intent.meta or {}).get("strategy") != LONG_TERM:
        return Verdict.ok("R21")
    envelope = ctx.config.get("long_term_capital_dollars")
    if not envelope:
        return Verdict.ok("R21")
    held = ctx.account.long_term_open_cost
    candidate_cost = abs(intent.net_debit)
    total = held + candidate_cost
    if total > envelope:
        return Verdict.fail(
            "R21",
            f"${held:,.0f} already open in long-term lots plus ${candidate_cost:,.0f} more "
            f"would reach ${total:,.0f}, over the ${envelope:,.0f} long-term capital envelope",
        )
    return Verdict.ok("R21")


LONG_TERM_ONE_SIDE_KEY = "long_term_one_side_only"
"""The settings key of R22's switch (LONG-TERM-ONE-SIDE, wave 3). A plain string literal, not an import of
``tbot.config``, as :data:`LONG_TERM` is not an import of the compute package: this module stays free of the
dependency. ``tests/test_long_term_one_side.py`` holds it equal to the ``DEFAULTS`` key."""

LONG_TERM_ONE_SIDE_DEFAULT = True
"""What R22 does when its key is absent from a configuration: ON, the shipped default and the safe direction for a
rule that only refuses. A test holds it equal to ``DEFAULTS[LONG_TERM_ONE_SIDE_KEY]``."""

_RIGHT_WORDS = {"C": "call", "P": "put"}


def _one_side_enforced(config) -> bool:
    """Whether R22 is ON in ``config``. Never raises.

    The key is asked with ``in`` FIRST. The rule loop's ``FrozenConfig`` raises ``MissingConfigKey`` (a
    ``LookupError``, not a ``KeyError``) from ``.get`` for a key the freeze did not record, and a rule registered
    before this key existed has no such key: it means the shipped default, ON. Only the real boolean ``False``
    switches the rule off; a ``0``, a string or ``None`` is read as ON (this rule only refuses)."""
    try:
        if LONG_TERM_ONE_SIDE_KEY not in config:
            return LONG_TERM_ONE_SIDE_DEFAULT
        return config[LONG_TERM_ONE_SIDE_KEY] is not False
    except Exception:
        return LONG_TERM_ONE_SIDE_DEFAULT


def _right_words(rights) -> str:
    """``call``, ``put`` or ``call and put`` for a set of option rights, call first."""
    return " and ".join(_RIGHT_WORDS[r] for r in ("C", "P") if r in rights)


def r22_long_term_one_side(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """No opposite-side ``long_term`` lot while one is held (LONG-TERM-ONE-SIDE, wave 3, plan row 18, L-C4).

    The direction reading changes while a lot is held (5, 8 and 26 times on 19, 20 and 18 Nov 2026) and nothing
    in the rules knew about sides: only the float and the cost gate kept a call away from a held put, and the
    19 Nov replay with a gate-first picker opened a call beside a put. A ``long_term`` call is not bought while a
    ``long_term`` put lot is open, and the reverse. A second lot on the SAME side stays allowed (R20 and R21 cap
    the count and the cost). Hysteresis on the direction is NOT built.

    **A no-op for every intent that is not ``long_term``'s own BUY** (``meta["strategy"] == LONG_TERM``; every
    leg a BUY): the shape of R20 and R21. A SELL is an exit and is never refused here.

    **Only refuses.** It can remove an entry and never add one, so it holds on every profile
    (``config.LONG_TERM_ONE_SIDE_PINNED``): ``long_term`` itself is pinned off on prod.

    The held sides are ``ctx.account.long_term_open_rights`` (``Engine._account_state``): the OCC right of every
    open lot the engine's one long-term hook counts, read fresh for every candidate. An empty set means no
    long-term lot is held. :data:`tbot.risk.order.UNKNOWN_RIGHT` in the set is a held lot whose right could not be
    read: unknown is not "no lot", so every ``long_term`` buy is refused beside it. A candidate whose own right
    cannot be read, or with no BUY leg to read it from, is refused when any lot is held, and passes when none is
    (nothing to be beside). This rule never raises: a raise here would end the whole entry loop for the cycle.

    The refusal says "long-term" and names the switch: the blockers panel labels a refusal "does not say which
    strategy" unless it contains "long-term" or "long_term" (``web/api.py``, ``_refusal_names_long_term``).

    **Carried limits (not built; review of 22 Nov 2026).** (a) A lot the long_term log does not know (a venue
    order discovered with no tag, a mixed position) is not counted, as for R21. (b) An entry order that RESTS at
    the venue, or whose outcome is unknown, is not a held side yet: ``Engine._account_state`` reads only the
    open positions, and ``Engine._lost_order_on`` blocks only the same contract and side. So "a call is lost,
    the direction flips, a put is sent" passes R22. The ledger holds 0 ``submission_unknown`` events (30
    ``long_term`` entry orders were cancelled and 29 filled, 4 to 20 Nov 2026), so this is a carried limit, not a
    measured loss. (c) A pending manual Sell still counts its lot as a held side until the sale fills: intended.
    """
    if (intent.meta or {}).get("strategy") != LONG_TERM:
        return Verdict.ok("R22")
    legs = list(intent.legs or [])
    buys = [leg for leg in legs if not leg.is_short]
    if legs and not buys:
        return Verdict.ok("R22")
    if not _one_side_enforced(ctx.config):
        return Verdict.ok("R22", f"not enforced: {LONG_TERM_ONE_SIDE_KEY} is off")
    held = frozenset(getattr(ctx.account, "long_term_open_rights", None) or ())
    if not held:
        return Verdict.ok("R22")
    cand = set()
    for leg in buys:
        right = getattr(leg.quote, "right", None)
        right = right.upper() if isinstance(right, str) else None
        cand.add(right if right in _RIGHT_WORDS else UNKNOWN_RIGHT)
    if not cand or UNKNOWN_RIGHT in cand:
        return Verdict.fail(
            "R22",
            f"this long-term buy has no readable side and a long-term lot is open, so it is not bought "
            f"beside it ({LONG_TERM_ONE_SIDE_KEY})")
    if UNKNOWN_RIGHT in held:
        return Verdict.fail(
            "R22",
            f"a long-term lot is open and its side could not be read, so no long-term buy is made beside "
            f"it ({LONG_TERM_ONE_SIDE_KEY})")
    conflicting = {h for h in held if any(h != c for c in cand)}
    if conflicting:
        return Verdict.fail(
            "R22",
            f"a long-term {_right_words(conflicting)} lot is already open, so a long-term "
            f"{_right_words(cand)} is not bought beside it ({LONG_TERM_ONE_SIDE_KEY})")
    return Verdict.ok("R22")


LONG_TERM_FIRST_ENTRY_KEY = "long_term_first_entry_min"
"""The settings key of R23's number (LONG-TERM-FIRST-ENTRY, 27 Nov 2026). A plain string literal, not an import of ``tbot.config``, as
:data:`LONG_TERM` is not an import of the compute package. ``tests/test_long_term_first_entry.py`` holds it equal to the ``DEFAULTS`` key."""

LONG_TERM_FIRST_ENTRY_DEFAULT_MIN = 20.0
"""What R23 does when its key holds something it cannot use: the SHIPPED 20.0 minutes (the rule only refuses, so unknown restrains). A test holds it
equal to ``DEFAULTS[LONG_TERM_FIRST_ENTRY_KEY]``."""

_FIRST_ENTRY_RANGE = (1.0, 60.0)
"""The closed range of the key, held equal to ``config.LONG_TERM_RANGES`` and ``config_table.BOUNDS`` by a test. At 1.0 the rule refuses nothing."""

_FIRST_ENTRY_REPORTED: set[str] = set()


def _first_entry_minutes(config) -> float | None:
    """Minutes after the exchange's open before a ``long_term`` buy may be made, read from ``config``; ``None`` when the key is absent (a rule frozen
    before it existed, a hand-built mapping: R23 is off there).

    ``in`` is asked FIRST, because the rule loop's ``FrozenConfig`` raises (``MissingConfigKey``, a ``LookupError``) from ``.get`` for a key the
    freeze did not record. A value that is not a number from 1.0 to 60.0 (a bool, a string, ``None``, NaN, infinity, a sign typo) is the SHIPPED
    20.0 with one ERROR: the rule only ever refuses a buy, so unknown restrains. Never raises."""
    try:
        if LONG_TERM_FIRST_ENTRY_KEY not in config:
            return None
        raw = config[LONG_TERM_FIRST_ENTRY_KEY]
    except Exception:
        return None
    low, high = _FIRST_ENTRY_RANGE
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or not low <= raw <= high:
        if repr(raw) not in _FIRST_ENTRY_REPORTED:
            _FIRST_ENTRY_REPORTED.add(repr(raw))
            log.error("%s=%r is not a number from %s to %s; R23 uses the shipped %s minutes instead",
                      LONG_TERM_FIRST_ENTRY_KEY, raw, low, high, LONG_TERM_FIRST_ENTRY_DEFAULT_MIN)
        return LONG_TERM_FIRST_ENTRY_DEFAULT_MIN
    return float(raw)


def r23_long_term_first_entry(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """No ``long_term`` BUY in the first ``long_term_first_entry_min`` minutes after the exchange's open (LONG-TERM-FIRST-ENTRY, 27 Nov 2026).

    On the six sessions of 19 to 27 Nov 2026 the five buys decided before 09:50 ET (19 Nov 09:32:59, 23 Nov 09:37:55, 24 Nov 09:34:53, 25 Nov
    09:35:17, 27 Nov 09:33:17) were 4 stops and 1 target: -$560.66 after fees (M, five lots: far under the floor of 30, one regime, and a rule on the
    clock alone is in the dead family ``time_of_day_alone``). His dialog answer of Fri 27 Nov 2026, 14:27:50 ET, "Live from Monday", is the
    reason it is built; the 20 minutes was chosen after the data was seen (a forking path), so the key is not tunable.

    **Why a risk rule and not a later direction window or a ``continue`` in the entry loop.** Only a risk refusal leaves the record the evening
    table needs: the refused candidate stays in ``result.priced_candidates`` with its decision, so the existing writers record its
    ``long_term_prediction`` row (``risk_allowed`` 0, ``refusing_rule`` holding ``R23``) and a refusal row with these words. A row refused ONLY by
    R23 is a buy the bot would have made at 09:31.

    **A no-op for every intent that is not ``long_term``'s own BUY** (``meta["strategy"] == LONG_TERM``; at least one BUY leg): the shape of R20,
    R21 and R22. A SELL is an exit and is never refused here. **Only refuses**, so there is no prod pin: ``long_term`` itself is pinned off on prod.

    The day is the EASTERN date of ``ctx.now`` (the cycle clock the engine stamps before ``evaluate``), never the UTC date; the open is
    ``session_for(day).open`` (09:30 ET, a 13:00 half day too), never a typed 09:30; the edge is strict (09:49:59.999 is refused, 09:50:00 is
    allowed). A day with no session passes (R13 refuses outside a session). A calendar that raises, or a clock that is not timezone-aware,
    REFUSES with words that say so (unknown restrains), and this rule never raises: a raise would end the whole entry loop for the cycle.

    The refusal says "long-term" and names the key: the blockers panel labels a refusal "does not say which strategy" unless it does.
    """
    if (intent.meta or {}).get("strategy") != LONG_TERM:
        return Verdict.ok("R23")
    buys = [leg for leg in (intent.legs or []) if not leg.is_short]
    if not buys:
        return Verdict.ok("R23")
    minutes = _first_entry_minutes(ctx.config)
    if minutes is None:
        return Verdict.ok("R23", f"not enforced: {LONG_TERM_FIRST_ENTRY_KEY} is not in this configuration")
    try:
        if ctx.now.tzinfo is None or ctx.now.utcoffset() is None:
            raise ValueError("the cycle clock is not timezone-aware")
        session = session_for(ctx.now.astimezone(ET).date())
        if session is None:
            return Verdict.ok("R23")
        start = session.open + dt.timedelta(minutes=minutes)
        if ctx.now < start:
            return Verdict.fail(
                "R23",
                f"no long-term buy before {start.astimezone(ET):%H:%M} ET: the first {minutes:g} minutes after the open are skipped "
                f"({LONG_TERM_FIRST_ENTRY_KEY})")
    except Exception as exc:
        return Verdict.fail(
            "R23",
            f"no long-term buy: the exchange calendar or the clock could not be read ({type(exc).__name__}), so the first minutes after the "
            f"open cannot be told apart from the rest ({LONG_TERM_FIRST_ENTRY_KEY})")
    return Verdict.ok("R23")


def r15_concurrent_exposure(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """Cap how many positions may be open, and total exposure across them.

    Observed in a live dry run: four positions each inside the 25% per-position
    cap together committed 88% of the account. A per-position limit says nothing
    about the portfolio, and an account fully deployed cannot act on anything
    better that appears an hour later.

    **The basis stays marked equity, deliberately, unlike R2 and R7.** Here an
    unrealised gain is not a loosening: ``deployed = equity - cash`` rises by
    the whole gain while the ceiling rises by only ``max_total`` of it, so the
    room for a new order *falls* as a position is marked up ($700 at cost, $687
    with the same $250 position marked to $500 on a $1,000 float). Taking the
    lesser with ``capital`` here would tighten twice and refuse orders the
    float can fund. ``test_an_unrealised_gain_already_tightens_r15_so_its_basis_is_left_marked``.
    """
    max_open = ctx.config.get("max_concurrent_positions", 3)
    if ctx.account.open_positions >= max_open:
        return Verdict.fail(
            "R15", f"{ctx.account.open_positions} positions already open, limit {max_open}"
        )
    max_total = ctx.config.get("max_total_exposure_fraction", 0.60)
    deployed = ctx.account.equity - ctx.account.cash
    if deployed + intent.net_debit > ctx.account.equity * max_total:
        return Verdict.fail(
            "R15",
            f"would deploy ${deployed + intent.net_debit:,.0f}, over "
            f"{max_total:.0%} of ${ctx.account.equity:,.0f}",
        )
    return Verdict.ok("R15")


def r14_buying_power(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """The order must fit inside buying power, and not create a margin deficit.

    This is what replaced the Pattern Day Trader rule: intraday maintenance
    excess is monitored continuously rather than day trades being counted.

    The two tests below are the same inequality against two different broker
    quantities, and today they are the same *number* as well: both
    ``Engine._account_state`` and ``LabRunner._account_state`` pass
    ``max(portfolio.cash, 0.0)`` for ``buying_power`` and for
    ``maintenance_excess``, so the second check cannot fire unless the first
    already has. They are kept apart rather than merged because they are not the
    same fact -- a real broker reports buying power and maintenance excess
    separately, and they diverge the moment the account holds anything on
    margin. The duplication to remove is in the two producers, which is where a
    real maintenance figure has to come from; it is not fixable here.
    """
    if intent.net_debit > ctx.account.buying_power:
        return Verdict.fail(
            "R14",
            f"cost ${intent.net_debit:,.0f} exceeds buying power ${ctx.account.buying_power:,.0f}",
        )
    if ctx.account.maintenance_excess - intent.net_debit < 0:
        return Verdict.fail("R14", "order would create an intraday margin deficit")
    return Verdict.ok("R14")


RuleFn = Callable[[OrderIntent, RuleContext], Verdict]

def r17_no_premium_across_earnings(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """Never hold bought premium through a scheduled earnings announcement.

    This is the best-evidenced negative result in anything this project has
    reviewed. de Silva, Smith and So, *Review of Finance* 30(2) 2026, using
    Nasdaq NOM and PHLX open/close data by clientele over **32,758 quarterly
    announcements**, decompose retail losses around earnings:

        at-the-money straddles underperform on high expected-announcement-
        volatility dates by 11%, **t = 19.55**
        the half-spread costs a further 9%
        closing sluggishly costs another 9% over the following fortnight, t = 8.26

    A t-statistic of 19.55 is an order of magnitude past the t >= 3.0 that Harvey,
    Liu and Zhu argue is the real threshold once the number of trials in the
    literature is accounted for. Nothing else reviewed here comes close.

    The apparent counter-example strengthens it. Gao, Xing and Zhang (*JFQA*
    2018) find pre-earnings straddles profitable at mid-quotes -- but charging
    the full quoted spread, their large-firm result is **0.55%, t = 0.79**,
    indistinguishable from zero, and the profit concentrates in small, opaque,
    low-coverage firms. TSLA is the maximal opposite of that, and their sample
    ends in December 2010, months after TSLA listed.

    R10 already refuses a front-month volatility kink, which catches this
    indirectly when the term structure has already priced the event. This rule
    is the direct form: it uses the published calendar, so it holds even when
    the kink has not appeared yet, and it covers any contract whose life spans
    the announcement rather than only the front expiry.

    **The calendar is this rule's single point of failure, so it is checked.**
    The evidence above is worth nothing without a date, and the date comes from
    a hand-written list in ``tbot.data.events`` that nothing fetches and nothing
    verifies. Until 2026-09-15 there was no guard on it at all: past the last
    entry, ``is_in_event_window`` returned ``None`` for every date and the
    spanning check found no event ahead of it, so R17 returned ``ok`` for every
    intent from that moment on. Nothing raised -- a cycle never raises -- and a
    rule that has stopped working reads exactly like a rule with nothing to
    object to. Tesla's Q1 2027 announcement was uncovered, at -11% and t = 19.55
    on a $250 position against a $500 float.

    So when the calendar cannot answer, this rule refuses. Refusing is the
    conservative direction and it is the one that gets noticed: the rejection
    carries the reason and the failing entry's provenance, the operator sees it
    in the refusal log, and replacing that one entry *in place* clears it --
    appending Tesla's announced date beside the stale guess does not, because a
    guess that is behind us cannot be stepped over. The alternative is a gate
    that has quietly turned itself off.

    **The halt has a date, and the suite carries it.** As this is written the
    calendar runs out at 2027-01-27 16:05 ET -- the unconfirmed Q4 2026 entry;
    Q3 2026 was confirmed on 2026-10-13 from Tesla's announcement of 2026-10-02
    -- so the first session R17 refuses outright is Friday 2027-01-29, the
    Thursday before it already being inside the blackout.
    ``test_the_earnings_calendar_goes_red_before_r17_starts_refusing_everything``
    fails the build a fortnight before that rather than asking anyone to
    remember, because the events panel beside the refusal log will still be
    counting down cheerfully to a date this gate no longer trusts.
    """
    # Two strengths of evidence, so two strengths of rule.
    #
    # The blackout window applies to any scheduled catalyst, earnings and
    # deliveries alike: opening premium in the days immediately before one is
    # the case the measurement is most directly about.
    #
    # A deliveries release is blacked out only for an intraday window from its
    # release minute (see `_DELIVERIES_AFTER` in `tbot.data.events`): the bot is
    # flat by 15:40, so a Wednesday or Thursday entry cannot be holding when
    # Friday's number prints. Earnings keep their day window. The config key
    # `deliveries_blackout_intraday` is the rollback: False restores the old
    # two-days-before, one-day-after deliveries window. A config that does not
    # carry the key reads as the default (True).
    #
    # **R17-SAME-DAY (19 Oct 2026).** `earnings_blackout_mode` is "full" (everything above) or
    # "same_day" (the paper default; the operator: "Open R17 on paper, same-day only"). In
    # same_day mode an EARNINGS window refuses a new position only on the report's own Eastern
    # trading day, from 14:00 ET until the report -- and the rest of the window is open because
    # the session-end flatten closes every lot the same day, so nothing is held through the
    # report. That also means the contract's own life is not the position's life: the spanning
    # half below is lifted for the entries the window now admits, and for those only, or the
    # window would open and every contract that could be bought would still be refused (one
    # that lives through the report is all there is, and 0DTE is R18's). Deliveries, macro and
    # a calendar that cannot answer are untouched by the mode. The mode is read from the one
    # reader, which returns "full" for anything it cannot prove is paper and same_day.
    mode = earnings_blackout_mode(ctx.config)
    event = is_in_event_window(
        ctx.now,
        deliveries_intraday=bool(ctx.config.get("deliveries_blackout_intraday", True)),
        earnings_mode=mode)
    if event is not None and event.kind in ("earnings", "deliveries"):
        cutoff = same_day_cutoff(event) if mode == "same_day" else None
        if cutoff is not None:
            return Verdict.fail(
                "R17", f"no new position after {cutoff:%H:%M} ET on the day of {event.name} "
                       f"(same-day mode; nothing is held through the report)"
            )
        return Verdict.fail(
            "R17", f"inside the blackout for {event.name}: buying premium into a "
                   f"scheduled announcement measured -11% at t=19.55"
        )
    if event is not None and event.kind == "macro":
        # A macro release moves the whole tape at a published minute, so the
        # window is intraday and narrow rather than the multi-day blackout
        # above: 13:30-15:30 around an FOMC statement and its press conference,
        # and 08:00-09:00 around an 08:30 BLS release, which closes before the
        # opening bell and therefore refuses nothing.
        #
        # Narrow on purpose. The day-granularity window applied to the 2026
        # FOMC, CPI and jobs calendars blocks 106 of 261 weekdays -- 41% of the
        # trading year -- on a bot whose measured problem is that it trades too
        # little. What this stops is one specific thing: opening a position
        # into a binary that is about to print.
        return Verdict.fail(
            "R17", f"{event.name} is inside its release window "
                   f"({event.when:%H:%M} ET); no new position into a scheduled "
                   f"macro print"
        )

    # Asked of `tbot.data.events` every time rather than bound at import, so a
    # refreshed calendar reaches the gate that reads it.
    coverage = earnings_coverage(ctx.now)
    if not coverage.covered:
        # The calendar cannot say where the next announcement is, so this rule
        # cannot say that a contract does not span one. There is no safe
        # default: a silent pass here is the -11% trade, and it is invisible.
        #
        # `coverage.gap` carries the failing entry's own `source` with it, and
        # this refusal is the one place either is read: `record_rejection`
        # writes the detail to the ledger and `/api/refusals` serves it back, so
        # the operator is told which of four look-alike lines has rotted and
        # what to replace it with, not merely that something has.
        return Verdict.fail(
            "R17", f"no new premium: the earnings calendar cannot answer, so "
                   f"nothing can be shown not to span an announcement. "
                   f"{coverage.gap}"
        )

    # Refusing every contract whose *life* spans the event is a much larger
    # restriction, and it is applied only to **earnings**, where the evidence
    # actually is. de Silva, Smith and So measured earnings announcements --
    # 32,758 of them -- and extending that to delivery numbers is a mechanism
    # analogy, not a measurement. Analogies do not get t = 19.55.
    #
    # The cost of over-extending it was concrete rather than theoretical: with
    # Q3 deliveries on 2026-10-02, spanning-blocked deliveries cut the tradeable
    # expiry window from 45 days to about three weeks, and rejected 11 of 13
    # otherwise-actionable candidates in a live simulated session. That is a
    # large amount of the strategy given up for an analogy.
    #
    # Only the next announcement can be spanned by a 45-day contract, so only
    # the next one is tested. The date is read in Eastern because the expiry it
    # is compared against is an Eastern calendar date. Taking `.date()` off the
    # raw stamp only worked while the stamp happened to be before 00:00 UTC: an
    # announcement at or after 19:00 ET -- 20:00 under EDT -- carries the *next*
    # UTC date, so `.date()` would name the day after the announcement and let a
    # contract expiring on the announcement day itself through.
    ev = coverage.event
    announced_on = ev.when.astimezone(ET).date()
    # R17-SAME-DAY: inside the window the mode has opened, the position is closed today whatever
    # the contract's expiry, so "lives through the report" is a statement about the contract and
    # not about the lot. Only here: before the window opens the spanning half applies as ever.
    if (mode == "same_day" and ev.contains(ctx.now) and same_day_cutoff(ev) is not None):
        return Verdict.ok(
            "R17", f"same-day mode: the position is closed today, so the contract's life through "
                   f"{ev.name} on {announced_on} is not the position's")
    if any(leg.quote.expiry >= announced_on for leg in intent.legs):
        # R17-SPAN-LIFT (plan item L1, 7 Dec 2026; his words of Sun 6 Dec 2026, 19:32:13 ET "there should be no blocking override" and 19:33:01 ET
        # "Yes, no blocking"): for a real-tier `long_term` buy that passed the F2 gate, on a paper profile, every lot is sold the day it is bought, so the
        # contract's life through the report is not the position's. Only here, after the report-day cut-off, the deliveries and macro windows and the
        # blind-calendar refusal above have all said yes. The rule re-checks the mode (a second lock behind the engine's reader). The words must NOT
        # carry the refusal phrase, so no counter of spanning refusals reads this pass as one.
        if ctx.r17_span_lifted and mode == "same_day":
            return Verdict.ok(
                "R17", f"same-day long_term buy: the contract's life through {ev.name} on {announced_on} is not the position's, because the "
                       f"lot is sold the day it is bought (long_term_r17_span_lift)")
        unconfirmed = "" if ev.confirmed else " (that date is unconfirmed)"
        return Verdict.fail(
            "R17", f"this contract lives through {ev.name} on {announced_on}; "
                   f"premium held across an announcement{unconfirmed}"
        )
    return Verdict.ok("R17")


def r18_no_zero_dte_premium(intent: OrderIntent, ctx: RuleContext) -> Verdict:
    """Never buy an option expiring today. Measured, not assumed.

    Bogousslavsky and Muravyev (2025) use verified retail brokerage journals --
    5,182 traders, 2.4 million round-trip parent trades, roughly $15bn, 2020-2022
    -- and it is the best-identified retail dataset in existence. Their finding:
    0DTE trades lose **4.71% relative to other option trades, t = -10.09**, while
    non-0DTE trades earn +0.19% and are statistically indistinguishable from
    zero. With controls the penalty is 2.27% to 2.95%. **97.1% of non-index 0DTE
    trades start with a purchase**, so this is a result about buying.

    Their overall conclusion is notably *mild* -- "concerns about severe retail
    option losses may be overstated" -- which makes the 0DTE exception more
    striking, not less: it is the one thing that stood out in a dataset whose
    authors were inclined to find nothing.

    Consistent with the theta measured on this chain: at 0 days to expiry decay
    runs 12-14% of premium per day, so a directional view has to resolve within
    hours or the position dies whether or not the view was right.

    R11 previously blocked a 0DTE open only after a wall-clock cutoff, which
    treated the problem as assignment risk. Assignment is a real and separate
    hazard, and R11 still covers it; this rule covers the expectancy, which
    applies from the opening bell.
    """
    today = ctx.now.astimezone(ET).date()
    zero_dte = [leg for leg in intent.legs
                if leg.quote.expiry == today and leg.side is Side.BUY]
    if zero_dte:
        return Verdict.fail(
            "R18", "buying an option expiring today: measured -4.71% per trade "
                   "against other option trades, t=-10.09"
        )
    return Verdict.ok("R18")


RULES: list[RuleFn] = [
    r13_session_gate,        # cheapest and most often decisive, so first
    r8_limit_orders_only,
    r12_defined_risk_only,
    r9_quote_freshness,
    r3_liquidity_gate,
    r1_capital_floor,
    r2_max_position,
    r4_single_leg_delta,
    r5_spread_width,
    r6_profit_target,
    r7_friction_budget,
    r10_event_guard,
    r11_expiry_discipline,
    r17_no_premium_across_earnings,
    r18_no_zero_dte_premium,
    r15_concurrent_exposure,
    r16_operator_limits,
    r14_buying_power,
    r20_long_term_daily_limits,     # LONG-TERM: a no-op for every other strategy
    r21_long_term_capital_envelope,  # B3: a no-op for every other strategy
    r22_long_term_one_side,         # LONG-TERM-ONE-SIDE: a no-op for every other strategy; only refuses
    r23_long_term_first_entry,      # LONG-TERM-FIRST-ENTRY: a no-op for every other strategy; only refuses
]


def evaluate(intent: OrderIntent, ctx: RuleContext, *, stop_early: bool = False,
             rules: Sequence[RuleFn] | None = None) -> RiskDecision:
    """Run every rule.

    All rules run by default even after one fails, because a rejection log that
    names only the first problem makes debugging a strategy far harder than it
    needs to be.

    ``rules`` narrows the set, and the trading path never passes it: it is for a
    caller whose inputs cannot answer every rule and which must therefore say,
    in one declared place, exactly which gates it is and is not applying.
    :mod:`tbot.research.intraday_exit_replay` is the one such caller -- a
    recording with no greeks in it cannot evaluate R4 -- and it exists so that
    caller runs *these* functions rather than a copy of them. Anything that
    submits an order runs all of ``RULES``, which is the default.
    """
    verdicts: list[Verdict] = []
    for rule in (RULES if rules is None else rules):
        v = rule(intent, ctx)
        verdicts.append(v)
        if stop_early and not v.passed:
            break
    return RiskDecision(allowed=all(v.passed for v in verdicts), verdicts=verdicts)
