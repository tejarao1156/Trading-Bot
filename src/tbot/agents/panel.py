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
import logging
import time
from dataclasses import dataclass, field

from tbot.agents.schemas import (
    Conviction,
    Direction,
    NewsView,
    PanelView,
    parse_news_view,
    parse_panel_view,
)
from tbot.compute.timeto import market_date
from tbot.data.news import EventClass, NewsCluster, score_cluster
from tbot.llm.client import extract_json, leak_report
from tbot.llm.router import FreeFirstRouter, RouterError

log = logging.getLogger(__name__)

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
    budget_s: float = 15.0
    """Wall clock for all model work in one ``evaluate``, not one request.

    A per-request timeout is not a bound on the stage. Measured 2026-09-08, the
    rotation can hold four models and one free model took 167 seconds to answer,
    inside a loop with a 60-second budget and a 30-second cycle deadline. The
    four models that answered usefully took 1.9-6.7 seconds, so 15 seconds
    covers two of them and stops well short of the cycle.
    """

    catalog: object | None = None
    """The live free-model roster, held only so ``status`` can report its age.
    The panel never reads it; the router owns model choice."""

    calls_today: int = 0
    refusals: int = 0
    """Prompts refused for carrying account state. A caller defect, counted so
    it is visible instead of looking like an ordinary degradation."""

    _day: dt.date | None = None

    def _budget_ok(self, now: dt.datetime) -> bool:
        # The market's date, Eastern. `now.date()` on an aware UTC `now` is the
        # UTC date, which rolled the daily pacer over at 20:00 Eastern: a
        # different day for four hours every evening.
        day = market_date(now)
        if self._day != day:
            self._day, self.calls_today = day, 0
        return self.calls_today < self.max_calls_per_day

    def _ask(self, prompt: str, now: dt.datetime,
             remaining_s: float) -> tuple[dict | None, str, bool]:
        """One model call. Returns ``(payload, raw, degraded)``.

        The account-state check runs here as well as in the client, and it runs
        *first*. The router books a request against the daily quota whether or
        not the call succeeds, so letting a doomed prompt reach it would spend
        budget to be refused.
        """
        if self.router is None or self.call is None or not self._budget_ok(now):
            return None, "", True
        if remaining_s <= 0:
            return None, "", True
        label = leak_report(prompt)
        if label:
            # The pattern's name and a hash of the match, never the figure: a log
            # line that names the balance publishes what the refusal protects.
            log.error("agent prompt refused before dispatch: account state (pattern %s)",
                      label)
            self.refusals += 1
            return None, "", True
        try:
            result = self.router.complete(prompt, now=now, call=self.call,
                                          deadline_s=remaining_s)
        except RouterError:
            return None, "", True
        self.calls_today += 1
        return extract_json(result.content), result.content, False

    def evaluate(self, cluster: NewsCluster, now: dt.datetime,
                 *, ceiling: float = 1.0, context: dict | None = None) -> PanelResult:
        """Read one cluster, spending model calls only where they can matter."""
        context = context or {}
        started = time.monotonic()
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
            self.budget_s - (time.monotonic() - started),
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
            self.budget_s - (time.monotonic() - started),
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

    def _requests_booked_today(self, now: dt.datetime) -> int | None:
        """The true count of provider requests booked today, or ``None`` when
        there is no ledger to read it from.

        ``self.calls_today`` exists only to pace ``_budget_ok`` within this
        process: it adds 1 on a success and 0 on a caught :class:`RouterError`
        however many models the rotation actually tried, and every restart
        zeroes it. ``QuotaLedger.record`` (router.py) runs once per booked
        attempt, win or lose, and persists to disk, so it is the only number
        that matches what the provider actually saw. ``status()`` reports
        this instead of the in-process pacer (llm-agents#7,
        test_calls_today_miscounted_booked_attempts.py).
        """
        ledger = getattr(self.router, "ledger", None) if self.router else None
        quotas = getattr(ledger, "quotas", None) if ledger is not None else None
        if not quotas:
            return None
        usages = [ledger.usage(provider, now) for provider in quotas]
        if any(u is None for u in usages):
            return None     # an unreadable ledger is unknown, not zero
        return sum(u[0] for u in usages)

    # ----------------------------------------------------------------- status
    def status(self, now: dt.datetime) -> dict:
        """What the operator needs to see, and nothing the operator can press.

        Read-only by construction: the dashboard renders this dict and has no
        route that reaches the panel. An interface that could switch the agent
        layer on would be a second path into the decision loop.
        """
        booked = self._requests_booked_today(now)
        out: dict = {
            "enabled": self.router is not None and self.call is not None,
            "calls_today": self.calls_today if booked is None else booked,
            "call_cap": self.max_calls_per_day,
            "budget_s": self.budget_s,
            "prompt_refusals": self.refusals,
        }
        # Which gate this layer's client was built with. ``DenyAll`` means every
        # request is refused at the door, so ``enabled`` above (a router and a
        # callable exist) must not be read as "can send".
        gate = getattr(self.call, "gate", None)
        if gate is not None:
            try:
                out["gate"] = str(gate.status().get("gate", ""))
            except Exception:
                out["gate"] = "unreadable"
        if self.router is not None:
            out["router"] = self.router.status(now)
        if self.catalog is not None:
            out["catalog"] = self.catalog.status(now)
        return out
