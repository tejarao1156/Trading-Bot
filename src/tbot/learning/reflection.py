"""Outcome-grounded reflection.

The pattern is taken from TradingAgents and kept for the same reason: a
reflection written at decision time records intentions, and intentions are not
evidence. A reflection is only written once the trade's outcome is fully known.

Three properties, each preventing a specific way learning goes wrong:

* **Deferred.** A decision is stored pending with no model call. It resolves only
  after the holding window has completely elapsed.
* **Point-in-time gated.** Every lesson carries the date it resolved, and a
  backtest may only read lessons resolved on or before the bar it is simulating.
  Without this, memory leaks the future into every backtest.
* **Impairment-aware.** Trades made while the system was degraded are excluded,
  so an outage is never mistaken for a market condition.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from tbot.compute.timeto import market_date

__all__ = ["Outcome", "PendingDecision", "Reflection", "ReflectionLog"]


@dataclass(frozen=True, slots=True)
class Outcome:
    """What actually happened, measured rather than described.

    ``friction`` and ``fees`` are ``None`` when the cost of the trade was not
    measured, never 0.0. The writer used to pass zero for both, which made the
    gross move identical to the net one, reduced the directional verdict to
    "did it make money", and had every lesson claim costs took 0% of the gross
    move on a system whose thesis is that a $15-46 round trip decides more
    outcomes than direction does.
    """

    realised_pnl: float
    friction: float | None
    fees: float | None
    holding_s: float
    benchmark_move: float | None = None
    """The underlying's move over the window the position was actually on.

    ``None`` when that window could not be established, on the same convention
    as ``friction`` and ``fees`` above and for the same reason: 0.0 here is the
    claim that the stock did not move, which is a measurement, and nobody made
    it. `LearningLoop._spot_at` used to answer an unmeasurable window with the
    caller's *current* spot, so after a restart inside the sixty-minute horizon
    the lesson was measured to the settle instant instead of to the exit.
    Verified on the live ledger: TSLA260916C00385000 was held 300.9 seconds and
    stored ``benchmark_move: -0.025940638``, which is the move to the resolve
    time an hour later; the move over its own five minutes was -1.446%. The row
    went into the precedent book stamped ``horizon_minutes: 5``.
    """

    @property
    def costs_known(self) -> bool:
        return self.friction is not None and self.fees is not None

    @property
    def total_cost(self) -> float | None:
        if self.friction is None or self.fees is None:
            return None
        return self.friction + self.fees

    @property
    def gross_pnl(self) -> float | None:
        """The move before costs, or ``None`` when a cost was not measured.

        **The crossing, and not the fees.** ``realised_pnl`` is booked by
        ``Portfolio.apply_fill`` as ``(price - avg_cost) * 100 * closing *
        direction`` -- fill prices only -- and fees go to a separate
        ``fees_paid`` counter that never touches it. So the spread IS already
        inside ``realised_pnl`` and adding it back recovers the gross move,
        while adding the fees back charges the account for money it did not
        lose on this line.

        This returned ``realised_pnl + friction + fees`` and was wrong by
        exactly the fees. The giveaway on the live ledger is that the corrected
        figures are round and the old ones are not, because the underlying
        arithmetic is whole cents times a hundred:

            realised -143.00  friction 11.00  fees 0.0812
                was -131.9188                 is  -132.00
            realised  133.00  friction  7.00  fees 0.1739
                was  140.1739                 is   140.00

        The direction is not neutral. Gross was overstated on a loss and
        understated on a win, so :attr:`was_right_directionally` credited a
        losing trade to friction slightly too often -- and a hit rate that is
        too high LOWERS the calibrator's band floors and RAISES its source
        weights. Correcting it tightens both.

        ``None`` still requires BOTH costs, because :attr:`cost_share` divides
        by this and a ratio built on a cost nobody recorded is an invention.
        """
        if self.friction is None or self.fees is None:
            return None
        return self.realised_pnl + self.friction

    @property
    def was_right_directionally(self) -> bool:
        """Whether the view was correct before costs.

        Kept separate from profitability on purpose: a correct call that lost to
        friction is a different lesson from a wrong call. With an unmeasured
        cost the gross move is unknown, and costs are never negative, so a net
        win was certainly right before costs; a net loss is left as wrong rather
        than credited to friction the bot cannot show it paid.
        """
        gross = self.gross_pnl
        return (self.realised_pnl if gross is None else gross) > 0

    @property
    def cost_share(self) -> float | None:
        gross, cost = self.gross_pnl, self.total_cost
        if gross is None or cost is None or gross == 0:
            return None
        return cost / abs(gross)


@dataclass(frozen=True, slots=True)
class PendingDecision:
    """A decision awaiting its outcome. No model call is made to create one."""

    decision_id: str
    made_at: dt.datetime
    direction: str
    confidence: float
    event_class: str
    sources: tuple[str, ...]
    occ_symbol: str
    capability_level: str
    resolve_after: dt.datetime
    carried_by: str = "news"
    """Which evidence path produced this decision: news, chart, or both.

    Allowing more than one route to the action threshold roughly doubles the
    false-positive rate -- two chances at one bar. The only honest way to pay for
    that is to grade the routes separately, which needs the route recorded at
    the moment the belief is formed rather than inferred later. Without it the
    paths average into a single win rate, and a path that never works cannot be
    told from one that always does.
    """
    venue: str | None = None
    """Where this decision's fill happened, or ``None`` on an ungraded venue.

    The same argument as ``carried_by`` above, applied to whose market it was.
    Measured 2026-09-17: `path_performance` reported the drive at 2 wins from 6
    -- and BOTH wins were 09-10 and 09-11, before the Webull cutover, from a
    simulator that was its own counterparty. At the real venue the record was
    0 from 3. No lesson carried a venue, so the calibrator averaged the two
    tiers into one number and the strategy looked twice as good as it was.

    CLAUDE.md: "Data provenance travels with every result and tiers are never
    blended." This is the field that lets the calibrator honour that.
    """

    def is_resolvable(self, now: dt.datetime) -> bool:
        return now >= self.resolve_after


@dataclass(frozen=True, slots=True)
class Reflection:
    """A resolved lesson."""

    decision_id: str
    resolved_at: dt.datetime
    direction: str
    event_class: str
    sources: tuple[str, ...]
    outcome: Outcome
    lesson: str
    venue: str | None = None
    """Whose market this outcome came from. See `PendingDecision.venue`."""
    provisional: bool = False
    """True while the position it grades is still open.

    A mark is not an outcome. The horizon is 60 minutes and the desk's hold cap
    is two hours, so most decisions reach the horizon still open and used to be
    graded there and never revisited -- `resolve` popped them from pending
    permanently. The 2026-09-08 winner would have been judged on an unrealised
    mark thirteen minutes before it closed at +$315.

    Grading only closed trades is not the answer either: the positions held
    longest are exactly the ones that went against it, so a closed-only sample
    leans toward winners. Both, then -- provisional here, final at the exit, and
    the final REPLACES this one so a trade is never counted twice.
    """

    impaired: bool = False
    carried_by: str = "news"
    """The evidence path that produced the belief this reflection grades."""

    @property
    def usable_for_learning(self) -> bool:
        """Whether this grade may move a threshold, a weight or a prior.

        Two disqualifications, and both are about the grade rather than the
        trade. A trade made while the system was degraded teaches nothing about
        markets -- an outage is not a market condition. And a *provisional*
        grade is a mark on a position that is still open, so learning from it
        means learning from a price nobody was paid: the 2026-09-08 winner read
        as a loser at its horizon and closed at +$315 thirteen minutes later.

        Both still appear in the record and on the dashboard. They are excluded
        from adapting anything, not from being seen.
        """
        return not self.impaired and not self.provisional


@dataclass
class ReflectionLog:
    """Pending decisions in, resolved lessons out."""

    pending: dict[str, PendingDecision] = field(default_factory=dict)
    resolved: list[Reflection] = field(default_factory=list)

    def store(self, decision: PendingDecision) -> bool:
        """Record a decision. Idempotent on its id, before AND after its grade.

        This checked only ``pending``, and a final grade pops the decision from
        pending -- so the same id recorded after its final grade went in as new,
        matured an hour later, and `resolve` deleted the real lesson and filed
        the replay's in its place. The id is the order's idempotency key, and
        the venue hands back the stored filled order for a known key, so a
        re-proposed identical entry re-records the same trade every cycle.
        Reproduced: +$100 held 600 s at t+61 min became $0 held -3120 s at
        t+125, with a second precedent row for one trade.

        Only a FINAL grade closes the id. A provisional one is a mark on an
        open position and leaves the decision pending for its exit on purpose.
        """
        if decision.decision_id in self.pending:
            return False
        if any(r.decision_id == decision.decision_id and not r.provisional
               for r in self.resolved):
            return False
        self.pending[decision.decision_id] = decision
        return True

    def resolvable(self, now: dt.datetime) -> list[PendingDecision]:
        """Decisions whose holding window has fully elapsed.

        A partially elapsed window is never settled: judging a trade early is
        how a lucky first hour becomes a permanent lesson.
        """
        return [d for d in self.pending.values() if d.is_resolvable(now)]

    def resolve(self, decision_id: str, outcome: Outcome, now: dt.datetime,
                lesson: str = "", *, provisional: bool = False,
                impaired: bool | None = None) -> Reflection | None:
        """Grade one decision. A provisional grade stays open for a final one.

        ``provisional`` means the position is still open, so the outcome is a
        mark rather than money. The decision is left pending, because a mark is
        not the end of the trade -- this used to pop it permanently, so every
        lesson was written at the halfway point of a two-hour hold and never
        revisited.

        When the final grade arrives it REPLACES the provisional one. Two
        reflections for one decision would be two votes in every consumer that
        counts them: the calibrator's hit rate, the readiness gate's sample, the
        precedent book's history. One trade is one observation.

        ``impaired`` lets the caller supply a fuller verdict than this log can
        derive on its own. Left at the default, this only ever looks at the
        capability level the decision was ENTERED under -- and entries are
        gated to L4/L3, so that alone is always False: a trade opened healthy
        and left to run through an outage that froze its exit would be taught
        as an ordinary market loss, which is exactly the outage CLAUDE.md's
        "periods when the system was degraded are excluded" rule exists to
        keep out. The caller -- `LearningLoop.settle`, which watches the
        capability level on every cycle the decision is pending, not only the
        one it was opened on -- passes the fuller answer here rather than this
        log inferring a partial one.
        """
        decision = self.pending.get(decision_id)
        if decision is None:
            return None
        if not decision.is_resolvable(now):
            return None
        if not provisional:
            self.pending.pop(decision_id, None)
        # A final grade supersedes the provisional one rather than joining it.
        self.resolved = [r for r in self.resolved if r.decision_id != decision_id]
        entry_impaired = decision.capability_level not in ("L4", "L3")
        reflection = Reflection(
            provisional=provisional,
            decision_id=decision_id,
            resolved_at=now,
            direction=decision.direction,
            event_class=decision.event_class,
            sources=decision.sources,
            outcome=outcome,
            lesson=lesson or self._describe(decision, outcome),
            impaired=entry_impaired if impaired is None else (
                entry_impaired or impaired),
            carried_by=decision.carried_by,
            venue=decision.venue,
        )
        self.resolved.append(reflection)
        return reflection

    @staticmethod
    def _describe(decision: PendingDecision, outcome: Outcome) -> str:
        """A factual summary, written by code rather than by a model.

        A model may add colour later; the record itself must be measurement.
        """
        verdict = "right" if outcome.was_right_directionally else "wrong"
        cost = outcome.cost_share
        if cost is not None:
            cost_note = f", costs took {cost:.0%} of the gross move"
        elif not outcome.costs_known:
            # Saying nothing here would read as a free trade, which is the
            # reading that hid friction and fees being hardcoded to zero.
            cost_note = ", costs were not measured"
        else:
            cost_note = ""
        return (
            f"{decision.event_class} {decision.direction} at confidence "
            f"{decision.confidence:.2f} was directionally {verdict}; "
            f"net ${outcome.realised_pnl:+.0f}{cost_note}"
        )

    # -------------------------------------------------------- point in time
    def lessons_asof(self, asof: dt.datetime | dt.date, *, limit: int = 5,
                     include_impaired: bool = False) -> list[Reflection]:
        """Lessons that had resolved by ``asof``.

        This is what stops memory leaking the future into a backtest. A lesson
        resolved on the 10th is invisible to a simulation of the 9th.

        Pass the simulated bar's instant, timezone-aware, and the gate compares
        instants: a lesson resolved at 15:30 ET does not exist at 09:30 ET. This
        compared ``resolved_at.date()`` at day granularity, so that morning's
        bar saw the afternoon's lesson -- and the date was the UTC one, which
        from 20:00 ET is already tomorrow. A bare ``date`` is still accepted and
        means the whole of that EASTERN market date.

        A naive ``asof`` is refused rather than guessed. A lesson whose own
        ``resolved_at`` carries no zone cannot be placed before the bar, so it
        is withheld -- not raised on, and not assumed to be known.
        """
        if isinstance(asof, dt.datetime):
            if asof.tzinfo is None:
                raise ValueError("lessons_asof needs a timezone-aware instant")

            def known(at: dt.datetime) -> bool:
                return at <= asof
        else:
            def known(at: dt.datetime) -> bool:
                return market_date(at) <= asof
        usable = [
            r for r in self.resolved
            if r.resolved_at.tzinfo is not None
            and known(r.resolved_at)
            and (include_impaired or r.usable_for_learning)
        ]
        usable.sort(key=lambda r: r.resolved_at, reverse=True)
        return usable[:limit]

    def hit_rate(self, *, event_class: str | None = None,
                 min_sample: int = 30) -> tuple[float | None, int]:
        """Directional hit rate for a class, or ``None`` below the sample floor.

        Refusing to answer is the point. A hit rate from six trades is noise, and
        publishing it invites it to be quoted later as though it were a finding.
        """
        pool = [r for r in self.resolved if r.usable_for_learning]
        if event_class is not None:
            pool = [r for r in pool if r.event_class == event_class]
        if len(pool) < min_sample:
            return None, len(pool)
        wins = sum(1 for r in pool if r.outcome.was_right_directionally)
        return wins / len(pool), len(pool)
