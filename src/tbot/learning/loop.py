"""Closing the loop: every trade becomes a lesson.

The pieces to learn from outcomes all existed and were tested, and none of them
was ever called. `ReflectionLog` had no writer, `calibrate` had no caller, and
the precedent book was read but never written. The bot consulted history and
added nothing to it, so it would have made the same mistake on day two hundred
that it made on day one. This module is the writer.

The cycle it closes has four steps:

1. **Record.** A filled order stores what the bot believed at the moment it
   committed: the direction, the confidence, the event class, the sources. This
   is written *before* the outcome is known, which is the entire point. A belief
   reconstructed afterwards is not evidence.
2. **Settle.** When the holding window has fully elapsed, the realised profit
   and loss is measured and the belief is judged against it.
3. **Calibrate.** Once enough outcomes accumulate, thresholds and source weights
   move toward what actually worked.
4. **Remember.** The realised move is added to the precedent book, so the next
   trade of that event class is judged against a slightly larger history.

Three rules keep this honest.

**A window is settled only when it has fully elapsed.** Judging early turns a
lucky first hour into a permanent lesson.

**Trades made while the system was degraded are recorded but excluded.** Losing
on stale data teaches something about the plumbing, not about the market, and
mixing the two corrupts both.

**Nothing is learned from a sample too small to mean anything.** The calibrator
enforces its own minimums and this module never works around them.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from tbot.learning.calibration import Calibration, calibrate
from tbot.learning.precedent import MoveObservation, PrecedentBook
from tbot.learning.reflection import (
    Outcome,
    PendingDecision,
    Reflection,
    ReflectionLog,
)

log = logging.getLogger(__name__)

__all__ = ["LearningLoop"]

# How long a decision must season before it is judged. Short enough that a day
# trade is settled the same session, long enough that a one-minute wiggle is not
# mistaken for the outcome.
DEFAULT_HORIZON_MIN = 60


@dataclass
class LearningLoop:
    """Turns filled orders into lessons, and lessons into changed behaviour."""

    reflections: ReflectionLog = field(default_factory=ReflectionLog)
    precedent: PrecedentBook = field(default_factory=PrecedentBook)
    calibration: Calibration | None = None
    horizon_min: int = DEFAULT_HORIZON_MIN
    path: Path | None = None
    # Entry conditions, kept per decision so an outcome can be attributed.
    _entry: dict[str, dict] = field(default_factory=dict)

    # ---------------------------------------------------------------- record
    def record(self, *, decision_id: str, now: dt.datetime, occ_symbol: str,
               direction: str, confidence: float, event_class: str,
               sources: tuple[str, ...], level: str, entry_price: float,
               spot: float) -> bool:
        """Store what the bot believed, before the outcome is known.

        Returns False if this decision was already recorded. Idempotency matters
        here as much as in order placement: a retried cycle must not double-count
        one trade as two pieces of evidence.
        """
        stored = self.reflections.store(PendingDecision(
            decision_id=decision_id, made_at=now, direction=direction,
            confidence=confidence, event_class=event_class, sources=sources,
            occ_symbol=occ_symbol, capability_level=level,
            resolve_after=now + dt.timedelta(minutes=self.horizon_min),
        ))
        if stored:
            self._entry[decision_id] = {
                "price": entry_price, "spot": spot, "at": now,
                "confidence": confidence, "occ": occ_symbol,
            }
        return stored

    # ---------------------------------------------------------------- settle
    def settle(self, now: dt.datetime, *, marks: dict[str, float],
               spot: float | None, portfolio=None) -> list[Reflection]:
        """Judge every decision whose window has fully elapsed.

        A position still open at the end of its window is judged on its mark,
        not skipped. Refusing to learn from open positions would mean the bot
        only ever learned from trades it had already exited, which is a biased
        sample: the ones it held are exactly the ones that went against it.
        """
        out: list[Reflection] = []
        for pending in self.reflections.resolvable(now):
            entry = self._entry.get(pending.decision_id)
            if entry is None:
                continue
            exit_price = marks.get(pending.occ_symbol)
            friction = fees = 0.0
            if portfolio is not None:
                pos = portfolio.positions.get(pending.occ_symbol)
                if pos is not None and pos.closed_at is not None:
                    exit_price = None       # realised, so use the ledger
                    realised = pos.realised
                elif exit_price is None:
                    continue
                else:
                    realised = (exit_price - entry["price"]) * 100.0
            elif exit_price is None:
                continue
            else:
                realised = (exit_price - entry["price"]) * 100.0

            move = ((spot - entry["spot"]) / entry["spot"]
                    if spot and entry["spot"] else 0.0)
            reflection = self.reflections.resolve(
                pending.decision_id,
                Outcome(realised_pnl=realised, friction=friction, fees=fees,
                        holding_s=(now - entry["at"]).total_seconds(),
                        benchmark_move=move),
                now,
            )
            if reflection is None:
                continue
            out.append(reflection)
            # Remember the move itself, so the next trade of this class is
            # judged against a slightly larger history than this one was.
            self.precedent.record(MoveObservation(
                at=now, event_class=pending.event_class, move=move,
                horizon_minutes=self.horizon_min, observed=True,
                note=f"live {pending.direction} at {pending.confidence:.0%}",
            ))
            log.info("lesson: %s", reflection.lesson)
        return out

    # ------------------------------------------------------------- calibrate
    def recalibrate(self, now: dt.datetime, *, band_floors: dict[str, float],
                    source_weights: dict[str, float],
                    class_direction: dict[str, str]) -> Calibration | None:
        """Move thresholds toward what actually worked.

        Returns ``None`` while the sample is too small, rather than an
        adjustment built on three trades. The calibrator enforces its own
        minimums and this never works around them.
        """
        if not self.reflections.resolved:
            return None
        cal = calibrate(
            self.reflections.resolved,
            prior_band_floors=band_floors,
            prior_source_weights=source_weights,
            prior_class_direction=class_direction,
            now=now,
            confidence_of={d: e["confidence"] for d, e in self._entry.items()},
        )
        self.calibration = cal
        return cal

    # ------------------------------------------------------------- durability
    def save(self) -> bool:
        """Lessons must outlive the process that learned them.

        A restart that forgets everything would mean the bot relearns the same
        thing every time it crashes, which is the same as never learning.
        """
        if self.path is None:
            return False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "resolved": [
                    {"decision_id": r.decision_id,
                     "resolved_at": r.resolved_at.isoformat(),
                     "direction": r.direction, "event_class": r.event_class,
                     "sources": list(r.sources), "lesson": r.lesson,
                     "impaired": r.impaired,
                     "outcome": {"realised_pnl": r.outcome.realised_pnl,
                                 "friction": r.outcome.friction,
                                 "fees": r.outcome.fees,
                                 "holding_s": r.outcome.holding_s,
                                 "benchmark_move": r.outcome.benchmark_move}}
                    for r in self.reflections.resolved
                ],
                "observations": [
                    {"at": o.at.isoformat(), "event_class": o.event_class,
                     "move": o.move, "horizon_minutes": o.horizon_minutes,
                     "observed": o.observed, "note": o.note}
                    for o in self.precedent.observations
                ],
            }
            self.path.write_text(json.dumps(payload, indent=2))
            return True
        except Exception as exc:
            log.warning("could not save lessons: %s", exc)
            return False

    def load(self) -> int:
        """Restore prior lessons. A damaged file starts empty rather than fails."""
        if self.path is None or not self.path.exists():
            return 0
        try:
            payload = json.loads(self.path.read_text())
        except Exception as exc:
            log.warning("lessons unreadable, starting fresh: %s", exc)
            return 0
        for row in payload.get("resolved", []):
            o = row["outcome"]
            self.reflections.resolved.append(Reflection(
                decision_id=row["decision_id"],
                resolved_at=dt.datetime.fromisoformat(row["resolved_at"]),
                direction=row["direction"], event_class=row["event_class"],
                sources=tuple(row["sources"]),
                outcome=Outcome(**o), lesson=row["lesson"],
                impaired=row.get("impaired", False),
            ))
        for row in payload.get("observations", []):
            self.precedent.record(MoveObservation(
                at=dt.datetime.fromisoformat(row["at"]),
                event_class=row["event_class"], move=row["move"],
                horizon_minutes=row["horizon_minutes"],
                observed=row.get("observed", True), note=row.get("note", ""),
            ))
        return len(self.reflections.resolved)

    # ------------------------------------------------------------------ view
    def summary(self) -> dict:
        rows = [r for r in self.reflections.resolved if r.usable_for_learning]
        wins = [r for r in rows if r.outcome.realised_pnl > 0]
        return {
            "pending": len(self.reflections.pending),
            "resolved": len(self.reflections.resolved),
            "usable": len(rows),
            "hit_rate": round(len(wins) / len(rows), 3) if rows else None,
            "net_pnl": round(sum(r.outcome.realised_pnl for r in rows), 2),
            "classes_learned": len(self.precedent.classes()),
            "calibrated": self.calibration.summary() if self.calibration else None,
        }
