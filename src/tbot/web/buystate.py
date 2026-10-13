"""How close the bot is to buying one contract, in six states.

The dashboard colours contracts by this, so it has exactly one job: never say
something the engine would not do. A colour that overstates an order is worse
than no colour at all -- it is specific, plausible and wrong, which is the shape
of failure this repository keeps paying for.

**Computed once, server-side.** The alternative was for the page to join
`/api/signals` against `/api/contracts` in JavaScript and decide there. That
would be a second implementation of a decision, and this repository has the rule
already: the proposer uses R3's own liquidity predicate rather than a copy of it
because the two drifted and it ranked contracts R3 rejected on every cycle.

**The strongest honest state on a candidate is an intention.** Nine gates stand
between a ranked signal and a fill, and four of them run *after* the proposer
has decided: eighteen risk rules, the 30-second cycle deadline, the capability
level, and dry run. So the top of the ramp is ``BUYING`` -- meaning *the
proposer will propose this on the next tick* -- and it renders as ``WOULD BUY``
when nothing can reach a venue. It never claims a position exists.

**HELD is not on the ramp.** Owning a contract is not a stronger form of wanting
it, so it is tested first and carried on a different hue, a different glyph, a
bracket on both edges and a quantity no candidate row can print. A contract you
already hold can never simultaneously render as a buy.

**Not scored is not "no".** Most rows in a chain are never ranked -- the
proposer scores what survives the affordability and liquidity funnel, and drops
anything under `SHOW_THRESHOLD` after that. Those rows get ``UNSCORED``: no
paint, no red, and a count stated beside the table. Unknown is not zero.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from tbot.compute.decision import ContractSignal
from tbot.compute.volatility import CHEAP_FACTOR
from tbot.risk.cost_gate import cost_gate, passes_cost_gate
from tbot.risk.rules import passes_liquidity

log = logging.getLogger(__name__)

__all__ = [
    "CONSIDERED",
    "ORDER",
    "VOLATILITY_CEILING",
    "BuyState",
    "buy_state",
    "index_signals",
]

VOLATILITY_CEILING = CHEAP_FACTOR
"""The width of CLOSE: a score of at least ``threshold / 1.10``.

Imported, not retyped: a copy of 1.10 here outlived nothing and was pinned by
nothing, so the factor could move and this band would not.

The number is `VolReading.buyer_factor`'s upper bound, borrowed as a scale for
"near" and nothing more. It is **not** a route over the bar, and this docstring
used to say it was ("the weakest score a favourable volatility read could still
carry over"). Two facts make that false: the confidence the cycle publishes is
already post-volatility (`apply_volatility` runs before `state.signals` is set),
and `apply_volatility` can withdraw an action and never create one -- a hold it
lifts over the bar stays a hold. What moves a CLOSE contract to an order is the
next cycle's own score clearing the bar, which no bound here predicts.
"""

ORDER = ("HELD", "BUYING", "CLOSE", "WAITING", "NO", "UNSCORED")
"""Sort order. Strongest intent first, unknown last."""

CONSIDERED = ("HELD", "BUYING", "CLOSE", "WAITING")
"""The states the potential box lists.

``NO`` and ``UNSCORED`` are counted and not listed. Measured on the live chain,
a 400-row week table gave 18 contracts waiting on a trigger against 297 that
fail a rule unconditionally; listing those 297 would bury the 18 the box exists
to show. They keep their colour in the week table, where the question is "what
is in the chain", not "what is it considering".
"""


@dataclass(frozen=True, slots=True)
class BuyState:
    """One contract's standing, with the reason it is in that state."""

    state: str
    label: str
    why: str
    confidence: float | None = None
    """The engine's own post-volatility confidence, or None when unscored.

    Never the watchlist's `confidence_if_triggered`, which is conditional: it
    replaces the binding factor with the best it could reach. The two are not
    comparable and must never share a column.
    """

    quantity: int = 0
    blockers: tuple[str, ...] = field(default_factory=tuple)

    @property
    def rank(self) -> int:
        return ORDER.index(self.state) if self.state in ORDER else len(ORDER)

    def as_dict(self) -> dict:
        return {
            "state": self.state, "label": self.label, "why": self.why,
            "confidence": self.confidence, "quantity": self.quantity,
            "blockers": list(self.blockers),
        }


def index_signals(signals) -> dict[str, ContractSignal]:
    """The strongest signal per contract, by OCC symbol.

    A defensive reduction. The proposer ranks one row per contract so there is
    nothing to deduplicate on that path -- but the endpoint this replaced looped
    over news clusters and emitted the top three contracts *per cluster*, so one
    symbol appeared several times with a different confidence each, and any join
    picked whichever came first in an order nobody controlled.
    """
    out: dict[str, ContractSignal] = {}
    for sig in signals or []:
        occ = getattr(getattr(sig, "row", None), "occ_symbol", None)
        if occ is None:
            continue
        prior = out.get(occ)
        if prior is None or sig.confidence > prior.confidence:
            out[occ] = sig
    return out


def buy_state(
    *,
    occ_symbol: str,
    dte: int | None,
    cost: float | None,
    ask_cost: float | None,
    friction: float | None,
    quote,
    signal: ContractSignal | None,
    watch: dict | None,
    held_quantity: int,
    threshold: float,
    cap: float | None,
    config: dict,
    dry_run: bool,
    may_open: bool,
    repriceable: bool | None = None,
    fair_value_ok: bool | None = None,
    sized_quantity: int | None = None,
) -> BuyState:
    """Classify one contract. First match wins, in this order.

    ``may_open`` collapses everything to UNSCORED, because at or below
    L2_DEFENSIVE the engine proposes nothing at all -- a row painted green while
    the ladder forbids opening would be the most misleading state on the page.
    Held positions survive that collapse: they are still held, and exits still
    run at every level but L0.

    ``repriceable``, ``fair_value_ok`` and ``sized_quantity`` are the
    proposer's own remaining pre-order gates (``app.py``'s candidate loop,
    same stage as ``is_actionable`` and the ask-vs-cap check this function
    already makes): can ``reprice()`` find a volatility to price the quote
    from at all, does ``entry_limit()`` find the ask at or below what that
    repricing considers fair, and does the capability level's own sizing
    (``sized_for_level``) leave more than zero contracts. Without them an
    actionable signal under the cap on the ask could still be one the
    proposer drops as "unrepriceable", "asking above fair value" or "sized
    to zero" -- three real refusals this module used to have no way to see,
    so it promised BUYING for an order that had already been refused.

    Each defaults to ``None``, meaning *not checked here* -- unknown, never a
    rejection. A caller that has not computed these (today's only caller,
    ``api.py``'s week table, which has no vol surface or capability level
    at hand) sees exactly the BUYING it saw before this parameter existed.
    Only an explicit ``False`` (or a non-positive ``sized_quantity``)
    downgrades the row, because a guard built from a caller's *absence* of
    data would refuse contracts nobody has actually shown would be refused.
    """
    if held_quantity:
        return BuyState(
            "HELD", f"HELD x{abs(held_quantity)}",
            "already open; exits are managed by the exit engine",
            quantity=held_quantity)

    if not may_open:
        return BuyState(
            "UNSCORED", "—",
            "the capability level forbids opening, so nothing was scored")

    # Certain rejections, in the order the engine applies them. Each is a rule
    # that cannot be argued out of by a higher score.
    if dte is not None and dte <= 0:
        return BuyState("NO", "NO", "expires today (R18 refuses same-day premium)")
    if friction is None:
        return BuyState("NO", "NO", "friction is not computable from this quote")
    if cap is not None and cost is not None and cost > cap:
        return BuyState("NO", "NO", f"costs ${cost:,.2f}, over the ${cap:,.2f} cap")
    if quote is not None and not passes_liquidity(quote, config):
        return BuyState(
            "NO", "NO",
            f"fails the liquidity gate (min premium ${config['min_premium']:.2f}, "
            f"max spread {config['max_spread_fraction']:.0%}, min open interest "
            f"{config.get('min_open_interest', 0)})")

    # R6's friction line (QUICK-PROFIT-2). A certain refusal like the ones above, and the one
    # this page painted BUYING anyway: the week table said "buying" for a contract the cost
    # gate then refused on every cycle. The ask is what the buy limit is built from, so it is
    # the premium the ladder term is measured on; the mid's cost stands in only when the row
    # carries no ask, and with neither the line is not judged -- an absent price is not a
    # rejection (see the parameters below). The same arithmetic R6 runs, imported.
    price = (ask_cost / 100.0) if ask_cost else (cost / 100.0 if cost else None)
    if price is not None and not passes_cost_gate(friction, price, config,
                                                  limit_price=price):
        ceiling = cost_gate(friction, price, config).friction_ceiling
        return BuyState(
            "NO", "NO",
            f"round-trip friction ${friction:,.2f} is over the ${ceiling:,.2f} the cost "
            f"gate (R6) admits at this premium")

    if signal is not None:
        blockers = tuple(signal.blockers or ())
        conf = float(signal.confidence)
        if blockers:
            return BuyState("NO", "NO", blockers[0], confidence=conf,
                            blockers=blockers)
        if conf >= threshold and not signal.is_actionable:
            # The proposer's own first gate, read rather than re-derived: it
            # drops every signal that is `not sig.is_actionable` as "below
            # threshold". Deciding BUYING from `conf >= threshold` alone was a
            # second implementation of that gate, and the two disagree on a
            # hold whose DISPLAYED score clears the bar -- `apply_volatility`
            # lifts a hold's confidence and keeps it a hold, and
            # `score_contract` tests the unrounded score but stores it rounded
            # to four places (0.54996 holds, reads 0.55). Both painted BUYING
            # x0 for a contract that was never proposed. This can only withdraw
            # BUYING, never grant it: `conf >= threshold` is still required, so
            # an action decided at some other bar cannot promote a row.
            return BuyState(
                "CLOSE", "CLOSE",
                f"reads {conf:.0%} against a {threshold:.0%} bar, but the engine "
                f"is holding it: the score it was judged on was under the bar, "
                f"and a volatility re-weight or rounding that lifts the reading "
                f"never creates an order", confidence=conf)
        if conf >= threshold:
            # The second affordability test, on ask rather than mid. The funnel
            # tested `(mid or last) * 100`; the proposer tests the ask, so a
            # contract at mid $7.90 and ask $8.20 clears the first and is
            # dropped by the second. Claiming BUYING here would overstate.
            if cap is not None and ask_cost is not None and ask_cost > cap:
                return BuyState(
                    "CLOSE", "CLOSE",
                    f"scores {conf:.0%}, but the ask is ${ask_cost:,.2f} against "
                    f"a ${cap:,.2f} cap", confidence=conf)
            # The proposer's remaining pre-order gates -- reprice(), then
            # entry_limit(), then the level's own sizing -- read exactly as
            # `app.py`'s candidate loop applies them, in that order, and only
            # when the caller has actually run them. A `None` here means
            # "not checked", not "clear": see the docstring above.
            if repriceable is False:
                return BuyState(
                    "CLOSE", "CLOSE",
                    f"scores {conf:.0%}, but the repricer finds no volatility "
                    f"to price this quote from (unrepriceable), so no order "
                    f"forms", confidence=conf)
            if fair_value_ok is False:
                return BuyState(
                    "CLOSE", "CLOSE",
                    f"scores {conf:.0%}, but the ask is above what repricing "
                    f"considers fair value, so no order forms", confidence=conf)
            qty = signal.quantity if sized_quantity is None else sized_quantity
            if qty <= 0:
                return BuyState(
                    "CLOSE", "CLOSE",
                    f"scores {conf:.0%}, but the capability level sizes this "
                    f"to zero contracts, so no order forms", confidence=conf)
            label = "WOULD BUY" if dry_run else "BUYING"
            checked = (repriceable is not None and fair_value_ok is not None
                       and sized_quantity is not None)
            why = (f"scores {conf:.0%} against a {threshold:.0%} bar, "
                   + ("nothing blocking" if checked
                      else "clears every gate this page can check"))
            return BuyState(
                "BUYING", label, why, confidence=conf, quantity=qty)
        if conf >= threshold / VOLATILITY_CEILING:
            return BuyState(
                "CLOSE", "CLOSE",
                f"scores {conf:.0%}, under the {threshold:.0%} bar and near it "
                f"(the bar is at most 10% above this score); it needs its own "
                f"score to clear the bar on a later cycle",
                confidence=conf)
        return BuyState(
            "NO", "NO",
            f"scores {conf:.0%}, under the {threshold:.0%} bar and not near it "
            f"(the bar is more than 10% above this score)", confidence=conf)

    if watch is not None:
        trigger = str(watch.get("trigger") or "a trigger")
        needs = str(watch.get("needs") or "").strip()
        return BuyState(
            "WAITING", f"WAITING · {trigger}",
            needs or f"waiting on {trigger}")

    return BuyState("UNSCORED", "—", "not scored this cycle")
