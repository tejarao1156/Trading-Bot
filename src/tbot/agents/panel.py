"""The agent layer: a cheap first pass, then a panel only where it matters.

Shaped by a hard constraint. A full multi-agent debate costs about a dozen model
calls, and the free tier allows fifty a day. Running a panel on every news
cluster would exhaust the budget before the opening bell.

So the design is two-stage:

1. **A deterministic gate.** Confidence scoring, event classification and
   corroboration are pure code and cost nothing. Most clusters are resolved here.
2. **One model call to triage** each cluster that clears the gate.
3. **A panel** only for the few that a triage call marks as convicted.

Everything degrades. If no model is available the deterministic path still
produces a view, at lower conviction, and the bot keeps trading.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from tbot.agents.schemas import (
    Conviction,
    Direction,
    NewsView,
    PanelView,
    parse_news_view,
    parse_panel_view,
)
from tbot.data.news import EventClass, NewsCluster, score_cluster
from tbot.llm.client import extract_json
from tbot.llm.router import FreeFirstRouter, RouterError

__all__ = [
    "DIRECTIONAL_PRIOR",
    "PANEL_PROMPT",
    "TRIAGE_PROMPT",
    "AgentPanel",
    "PanelResult",
    "deterministic_view",
]

# Direction a class implies before any model is consulted. Deliberately
# incomplete: a class with no established direction stays unclear rather than
# being guessed.
DIRECTIONAL_PRIOR: dict[EventClass, Direction] = {
    EventClass.RECALL: Direction.DOWN,
    EventClass.HALT: Direction.UNCLEAR,
    EventClass.REGULATORY: Direction.DOWN,
    EventClass.LEGAL: Direction.DOWN,
    EventClass.EXEC_CHANGE: Direction.UNCLEAR,
    EventClass.PRICE_CHANGE: Direction.UNCLEAR,
}

TRIAGE_PROMPT = """You are a market analyst reading one news cluster about Tesla (TSLA).

Headlines:
{headlines}

Event class (from a keyword pass): {event_class}
Independent sources: {sources}
Confidence score (source reliability x corroboration x recency): {confidence:.2f}

Answer ONLY with a JSON object:
{{"direction": "up"|"down"|"unclear",
  "conviction": "low"|"medium"|"high",
  "event_class": "<one short label>",
  "rationale": "<one sentence, at most 25 words>"}}

Rules:
- Judge the effect on TSLA's share price over the next few hours.
- "unclear" is a valid and often correct answer. Do not manufacture a view.
- Do not mention prices, targets, position sizes or option contracts.
- Headline tone is not direction: a price cut is negative in tone and ambiguous
  in effect.
"""

PANEL_PROMPT = """You are chairing a short investment debate about Tesla (TSLA).

Headlines:
{headlines}

Initial read: direction {direction}, conviction {conviction}
Rationale: {rationale}
Market structure: net gamma {gex}, spot {spot}, front-month IV {iv}

Argue both sides briefly, then decide. Answer ONLY with a JSON object:
{{"direction": "up"|"down"|"unclear",
  "conviction": "low"|"medium"|"high",
  "bull_case": "<one sentence>",
  "bear_case": "<one sentence>",
  "key_risk": "<one sentence>",
  "dissent": true|false,
  "rationale": "<one sentence>"}}

Rules:
- Set "dissent" true when the bull and bear cases are genuinely balanced.
- "unclear" with dissent is the right answer more often than not.
- Never mention prices, targets, position sizes or option contracts.
"""


def deterministic_view(cluster: NewsCluster, confidence: float) -> NewsView:
    """A view derived without any model.

    This is the floor the system never drops below. Conviction is capped at
    medium, because a keyword prior is weaker evidence than a reasoned read.
    """
    direction = DIRECTIONAL_PRIOR.get(cluster.event_class, Direction.UNCLEAR)
    if direction is Direction.UNCLEAR:
        conviction = Conviction.LOW
    elif confidence >= 0.75:
        conviction = Conviction.MEDIUM
    else:
        conviction = Conviction.LOW
    return NewsView(
        direction=direction,
        conviction=conviction,
        event_class=str(cluster.event_class),
        rationale="deterministic prior; no model consulted",
    )


@dataclass(frozen=True, slots=True)
class PanelResult:
    cluster_id: str
    confidence: float
    view: NewsView
    panel: PanelView | None = None
    model_calls: int = 0
    degraded: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def is_actionable(self) -> bool:
        """Both stages must agree before anything reaches the risk engine."""
        if self.panel is not None:
            return self.panel.is_tradeable
        return self.view.is_tradeable

    @property
    def direction(self) -> Direction:
        return self.panel.direction if self.panel else self.view.direction


@dataclass
class AgentPanel:
    """Runs the two-stage read, within a per-day call budget."""

    router: FreeFirstRouter | None = None
    call: object | None = None                 # the client's callable
    triage_threshold: float = 0.60
    panel_threshold: float = 0.75
    max_calls_per_day: int = 45
    calls_today: int = 0
    _day: dt.date | None = None

    def _budget_ok(self, now: dt.datetime) -> bool:
        day = now.date()
        if self._day != day:
            self._day, self.calls_today = day, 0
        return self.calls_today < self.max_calls_per_day

    def _ask(self, prompt: str, now: dt.datetime) -> tuple[dict | None, str, bool]:
        """One model call. Returns ``(payload, raw, degraded)``."""
        if self.router is None or self.call is None or not self._budget_ok(now):
            return None, "", True
        try:
            result = self.router.complete(prompt, now=now, call=self.call, need_json=True)
        except RouterError:
            return None, "", True
        self.calls_today += 1
        return extract_json(result.content), result.content, False

    def evaluate(self, cluster: NewsCluster, now: dt.datetime,
                 *, ceiling: float = 1.0, context: dict | None = None) -> PanelResult:
        """Read one cluster, spending model calls only where they can matter."""
        context = context or {}
        score = score_cluster(cluster, now, ceiling=ceiling)
        confidence = score.confidence
        notes: list[str] = []

        # Stage 1: free. Most clusters end here.
        if confidence < self.triage_threshold:
            return PanelResult(
                cluster_id=cluster.cluster_id, confidence=confidence,
                view=deterministic_view(cluster, confidence),
                notes=["below triage threshold; no model call"],
            )

        headlines = "\n".join(f"- {i.title}" for i in cluster.items[:6])
        payload, raw, degraded = self._ask(
            TRIAGE_PROMPT.format(
                headlines=headlines,
                event_class=cluster.event_class,
                sources=", ".join(sorted(cluster.origins)),
                confidence=confidence,
            ),
            now,
        )
        if degraded:
            notes.append("no model available; deterministic view used")
            return PanelResult(
                cluster_id=cluster.cluster_id, confidence=confidence,
                view=deterministic_view(cluster, confidence),
                degraded=True, notes=notes,
            )

        view = parse_news_view(payload, raw)
        calls = 1
        if view.needs_review:
            notes.append("triage response unparseable; REVIEW, not a default")
            return PanelResult(cluster_id=cluster.cluster_id, confidence=confidence,
                               view=view, model_calls=calls, notes=notes)

        # Stage 3: the panel, only for a convicted view on a strong cluster.
        if confidence < self.panel_threshold or view.conviction is not Conviction.HIGH:
            notes.append("panel not convened; triage view stands")
            return PanelResult(cluster_id=cluster.cluster_id, confidence=confidence,
                               view=view, model_calls=calls, notes=notes)

        payload2, _, degraded2 = self._ask(
            PANEL_PROMPT.format(
                headlines=headlines,
                direction=view.direction,
                conviction=view.conviction,
                rationale=view.rationale,
                gex=context.get("gex", "unknown"),
                spot=context.get("spot", "unknown"),
                iv=context.get("iv", "unknown"),
            ),
            now,
        )
        if degraded2:
            notes.append("panel unavailable; triage view stands")
            return PanelResult(cluster_id=cluster.cluster_id, confidence=confidence,
                               view=view, model_calls=calls, degraded=True, notes=notes)

        panel = parse_panel_view(payload2)
        calls += 1
        if panel.needs_review:
            notes.append("panel response unparseable; REVIEW")
        return PanelResult(cluster_id=cluster.cluster_id, confidence=confidence,
                           view=view, panel=panel, model_calls=calls, notes=notes)
