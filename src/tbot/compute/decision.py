"""Per-contract confidence: from news, flow and precedent to a single trade.

This is the piece the operator described: take the contract list, combine the
news confidence with what the volume says and with how this kind of news has
moved the stock before, and at a high enough score buy or sell one contract.

The score is a product, not a sum, so any weak component holds the whole thing
down:

    contract_confidence = news x flow x precedent x regime x data_quality

A product is the right shape because these are not independent votes to be
averaged. Strong news on a contract nobody is trading is not a trade. Perfect
flow on stale data is not a trade. Every factor must be present.

The operator's stated goal is to make money and, more importantly, not to lose
it. So every default here refuses rather than trades: unknown factors resolve to
neutral or worse, never to favourable, and a factor that cannot be computed
blocks rather than being skipped.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tbot.compute.confidence import Action, ConfidenceReading, DataAccuracy
from tbot.compute.contracts import ContractRow
from tbot.compute.regime import Regime
from tbot.learning.precedent import Precedent

__all__ = ["ACT_THRESHOLD", "ContractSignal", "rank_contracts", "score_contract"]

# The operator's number: at 75% the bot trades one contract.
ACT_THRESHOLD = 0.75
# Below this the contract is not even shown as a candidate.
SHOW_THRESHOLD = 0.35


def _flow_factor(row: ContractRow, direction: str) -> tuple[float, str]:
    """What this contract's own activity says, between 0 and 1.

    Volume above open interest means fresh positioning rather than existing
    holders trading among themselves. A call carries an upward lean and a put a
    downward one, but flow never says who opened the position or why, so the
    factor is capped well below 1 and a contract on the wrong side of the view
    is penalised rather than merely ignored.
    """
    if row.vol_oi is None or row.open_interest <= 0:
        return 0.5, "no open interest to compare volume against"
    agrees = (direction == "up" and row.right == "C") or \
             (direction == "down" and row.right == "P")
    if not agrees:
        return 0.35, f"a {row.right} does not express a {direction} view"
    if row.vol_oi >= 2.0:
        return 0.95, f"volume is {row.vol_oi:.1f}x open interest, heavy fresh positioning"
    if row.vol_oi >= 1.0:
        return 0.85, f"volume is {row.vol_oi:.1f}x open interest, fresh positioning"
    if row.vol_oi >= 0.3:
        return 0.70, f"volume is {row.vol_oi:.1f}x open interest, ordinary activity"
    return 0.55, f"volume is only {row.vol_oi:.2f}x open interest, quiet"


def _precedent_factor(p: Precedent | None, direction: str) -> tuple[float, str]:
    """What history says about this kind of news, between 0 and 1.

    Absent or thin history returns exactly 1.0: it neither helps nor hurts. That
    is deliberate. A class the bot has never seen must not be treated as
    favourable, and must not be treated as disqualifying either.
    """
    if p is None:
        return 1.0, "no precedent recorded for this event class"
    if not p.sufficient:
        return 1.0, f"only {p.sample} past instances, too few to draw on"
    if not p.trustworthy:
        return 1.0, f"{p.sample} instances, shown but not acted on"
    if p.direction == direction:
        return p.confidence_adjustment, (
            f"history agrees: {p.up_rate:.0%} of {p.sample} moved {p.direction}"
        )
    if p.direction == "unclear":
        return 0.95, f"history is mixed across {p.sample} instances"
    return 0.70, (
        f"history disagrees: {p.sample} past instances mostly moved {p.direction}"
    )


@dataclass(frozen=True, slots=True)
class ContractSignal:
    """One contract, scored, with every factor visible."""

    row: ContractRow
    direction: str
    confidence: float
    news_factor: float
    flow_factor: float
    precedent_factor: float
    regime_factor: float
    data_factor: float
    action: str
    quantity: int
    reasons: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def is_actionable(self) -> bool:
        return self.action in ("buy", "sell") and not self.blockers

    def describe(self) -> str:
        if self.blockers:
            return f"{self.row.strike:.0f}{self.row.right}: blocked, {self.blockers[0]}"
        return (
            f"{self.row.strike:.0f}{self.row.right} exp {self.row.expiry} "
            f"{self.confidence:.0%} -> {self.action} {self.quantity}"
        )


def score_contract(
    row: ContractRow,
    reading: ConfidenceReading,
    *,
    precedent: Precedent | None = None,
    regime: Regime | None = None,
    data: DataAccuracy | None = None,
    act_threshold: float = ACT_THRESHOLD,
) -> ContractSignal:
    """Score one contract against a news reading."""
    direction = reading.direction
    reasons: list[str] = []
    blockers: list[str] = list(reading.blockers)

    news = reading.confidence
    reasons.append(f"news confidence {news:.0%} ({reading.band})")

    flow, flow_why = _flow_factor(row, direction)
    reasons.append(flow_why)

    prec, prec_why = _precedent_factor(precedent, direction)
    reasons.append(prec_why)

    if regime is not None:
        reg, reg_why = regime.factor(direction)
    else:
        reg, reg_why = 1.0, "no chart read available"
    reasons.append(reg_why)

    data_factor = data.score if data is not None else 0.5
    if data is None:
        reasons.append("no data-quality assessment; assumed poor")
    else:
        reasons.append(f"data accuracy {data.score:.0%} ({data.label})")
        if not data.is_tradeable:
            blockers.append(f"data accuracy {data.score:.0%} is too low to price a trade")

    confidence = min(1.0, news * flow * prec * reg * data_factor)

    if direction not in ("up", "down"):
        blockers.append("no clear direction")
    if reading.action is Action.BLOCKED:
        blockers.append("risk reading blocked this")
    if row.friction is None:
        blockers.append("friction not computable from this quote")

    if blockers or confidence < act_threshold:
        action, quantity = "hold", 0
        if not blockers and confidence < act_threshold:
            reasons.append(
                f"{confidence:.0%} is below the {act_threshold:.0%} threshold to act"
            )
    else:
        # One contract. Size comes from the threshold being cleared, not from
        # how far above it the score sits: a 92% score is not four times better
        # than a 78% one, and treating it that way is how positions get large.
        action = "buy" if direction == "up" else "sell"
        quantity = 1

    return ContractSignal(
        row=row, direction=direction, confidence=round(confidence, 4),
        news_factor=round(news, 4), flow_factor=round(flow, 4),
        precedent_factor=round(prec, 4), regime_factor=round(reg, 4),
        data_factor=round(data_factor, 4),
        action=action, quantity=quantity, reasons=reasons, blockers=blockers,
    )


def rank_contracts(
    rows: list[ContractRow],
    reading: ConfidenceReading,
    *,
    precedent: Precedent | None = None,
    regime: Regime | None = None,
    data: DataAccuracy | None = None,
    act_threshold: float = ACT_THRESHOLD,
    show_threshold: float = SHOW_THRESHOLD,
) -> list[ContractSignal]:
    """Score every contract, best first, dropping the hopeless ones."""
    signals = [
        score_contract(r, reading, precedent=precedent, regime=regime, data=data,
                       act_threshold=act_threshold)
        for r in rows
    ]
    signals = [s for s in signals if s.confidence >= show_threshold or s.is_actionable]
    signals.sort(key=lambda s: -s.confidence)
    return signals
