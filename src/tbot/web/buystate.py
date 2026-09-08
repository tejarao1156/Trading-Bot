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

VOLATILITY_CEILING = 1.10
"""The most `apply_volatility` can lift a score.

`VolReading.buyer_factor` is bounded 0.70-1.10, so a signal at
`threshold / 1.10` is the weakest one a favourable volatility read could still
carry over the bar. That is the definition of CLOSE, and it is a bound rather
than a guess.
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
) -> BuyState:
    """Classify one contract. First match wins, in this order.

    ``may_open`` collapses everything to UNSCORED, because at or below
    L2_DEFENSIVE the engine proposes nothing at all -- a row painted green while
    the ladder forbids opening would be the most misleading state on the page.
    Held positions survive that collapse: they are still held, and exits still
    run at every level but L0.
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
        return BuyState("NO", "NO", f"costs ${cost:,.0f}, over the ${cap:,.0f} cap")
    if quote is not None and not passes_liquidity(quote, config):
        return BuyState(
            "NO", "NO",
            f"fails the liquidity gate (min premium ${config['min_premium']:.2f}, "
            f"max spread {config['max_spread_fraction']:.0%}, min open interest "
            f"{config.get('min_open_interest', 0)})")

    if signal is not None:
        blockers = tuple(signal.blockers or ())
        conf = float(signal.confidence)
        if blockers:
            return BuyState("NO", "NO", blockers[0], confidence=conf,
                            blockers=blockers)
        if conf >= threshold:
            # The second affordability test, on ask rather than mid. The funnel
            # tested `(mid or last) * 100`; the proposer tests the ask, so a
            # contract at mid $7.90 and ask $8.20 clears the first and is
            # dropped by the second. Claiming BUYING here would overstate.
            if cap is not None and ask_cost is not None and ask_cost > cap:
                return BuyState(
                    "CLOSE", "CLOSE",
                    f"scores {conf:.0%}, but the ask is ${ask_cost:,.0f} against "
                    f"a ${cap:,.0f} cap", confidence=conf)
            label = "WOULD BUY" if dry_run else "BUYING"
            return BuyState(
                "BUYING", label,
                f"scores {conf:.0%} against a {threshold:.0%} bar, nothing blocking",
                confidence=conf, quantity=signal.quantity)
        if conf >= threshold / VOLATILITY_CEILING:
            return BuyState(
                "CLOSE", "CLOSE",
                f"scores {conf:.0%}, within one volatility re-weight of the "
                f"{threshold:.0%} bar", confidence=conf)
        return BuyState(
            "NO", "NO",
            f"scores {conf:.0%}, under the {threshold:.0%} bar and out of reach "
            f"of a favourable volatility read", confidence=conf)

    if watch is not None:
        trigger = str(watch.get("trigger") or "a trigger")
        needs = str(watch.get("needs") or "").strip()
        return BuyState(
            "WAITING", f"WAITING · {trigger}",
            needs or f"waiting on {trigger}")

    return BuyState("UNSCORED", "—", "not scored this cycle")
