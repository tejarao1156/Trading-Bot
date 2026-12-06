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

**A lesson that is not on disk is not a lesson.** The file is written
atomically, the previous good copy is kept beside it, and decisions still in
their holding window are persisted with the conditions they were entered on.
Without all three, four days of live trading came back as
``{"resolved": [], "observations": []}``: one truncated write discarded the
history, and every decision still open at a restart was never settled at all.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path

from tbot.learning.attribution import attribute
from tbot.learning.calibration import (
    DROPPED_KEYS,
    GRADED,
    MANUAL_KEYS,
    MEASURED_NET_SOURCES,
    SOURCE_WRITER_FIXED_AT,
    Calibration,
    annotate_dropped,
    calibrate,
    grade_paths,
    graded_for_path,
    restate_refusals,
    tier_by_path,
)
from tbot.learning.earned import valid_judged_record
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.learning.precedent import MoveObservation, PrecedentBook
from tbot.learning.reflection import (
    Outcome,
    PendingDecision,
    Reflection,
    ReflectionLog,
)

log = logging.getLogger(__name__)

__all__ = ["LearningLoop"]

_SPLIT_VENUE_ANNOUNCED: set[tuple[str, str]] = set()
"""``(decision_id, why)`` of every split-venue lesson `withhold_cross_venue` has already
announced in this process. A log line, not state: it is never read for a decision and never
saved, so a restart announces each lesson once more, which is what "once per process" means."""

# How long a decision must season before it is judged. Short enough that a day
# trade is settled the same session, long enough that a one-minute wiggle is not
# mistaken for the outcome.
DEFAULT_HORIZON_MIN = 60

# Where a contract's ledger stands before anything in it has been graded. Read
# only, never mutated in place.
_NOTHING_CLAIMED = {"realised": 0.0, "fees": 0.0}

# How many spots to keep, and how far from a moment a remembered spot may be
# and still describe it. `settle` runs once a cycle on a 60-second budget, so
# 1,440 is two full sessions of trail and five minutes is five cycles: close
# enough that the stock is the same story, far enough to survive a few cycles
# that overran. Beyond it the trail says nothing rather than guessing, because
# a spot invented for a moment nobody observed is the kind of number this file
# exists to keep out of the record.
_SPOT_TRAIL_MAX = 1440
_SPOT_TRAIL_TOLERANCE_S = 300.0

# The IV analogue of the spot trail, one per contract rather than one for the
# whole book: vega is priced on the CONTRACT's own implied volatility, not on
# the underlying's. Bounded to the contracts a decision is still pending on
# (see `_remember_iv`), so a process that runs for weeks does not accumulate a
# trail for every symbol it has ever quoted -- only for the handful actually
# awaiting a grade at any moment. 500 samples at a 60-second cycle budget is
# over eight hours of history for one contract, comfortably past any horizon
# this loop uses.
_IV_TRAIL_MAX = 500


def _aware(raw) -> dt.datetime:
    """Parse a stored timestamp, refusing one with no zone.

    CLAUDE.md: a naive datetime is an error, not a default-to-UTC. A naive
    ``resolve_after`` restored from a hand-edited or older `lessons.json`
    compared against the loop's aware clock raised `TypeError` on every cycle
    (BLIND-RUN-BCD-W3, survivor 14). Raised here only inside `load`'s and
    `settle`'s per-row guards, which keep the row and move on.
    """
    ts = raw if isinstance(raw, dt.datetime) else dt.datetime.fromisoformat(raw)
    if ts.tzinfo is None:
        raise ValueError(f"naive timestamp {raw!r}; guessing its zone is how "
                         f"sessions end up an hour wrong")
    return ts


def _friction_of(entry: dict) -> float | None:
    """Dollars of bid-ask this decision crossed, or ``None`` if unmeasured.

    Only the caller can measure the entry leg: ``Portfolio`` accumulates
    friction by day across every contract, so attributing a day's total to one
    decision would be inventing the split. An unmeasured entry stays ``None``:
    the 0.0 that used to sit here is what had every lesson claim costs took 0%
    of the move.

    Both legs are charged whether or not the position is flat, and for two
    separate reasons that arrive at the same number. A closed trade really did
    cross the book twice. An open one is being graded against a *mark*, and a
    mark is a mid: the money the lesson credits it with exists only if the
    position is sold, and selling means crossing again. Charging one leg graded
    an exit that was free, which flips the sign on everything near breakeven --
    and on this universe most of the book is near breakeven. Measured from the
    live ledger of 2026-09-08, TSLA260916C00380000 was entered on a $0.15
    spread and exited on a $0.10 one: $7.50 + $5.00 = $12.50 of crossing on a
    $345 contract, so a $12 mark-to-mid gain is a $3 loss in fact. Doubling the
    entry leg is the same conservative convention ``round_trip_friction`` uses
    to price a trade before it is placed, and it is stated rather than silent.
    """
    entered = entry.get("friction")
    if entered is None:
        return None
    return entered * 2.0


@dataclass
class LearningLoop:
    """Turns filled orders into lessons, and lessons into changed behaviour."""

    reflections: ReflectionLog = field(default_factory=ReflectionLog)
    precedent: PrecedentBook = field(default_factory=PrecedentBook)
    calibration: Calibration | None = None
    horizon_min: int = DEFAULT_HORIZON_MIN
    path: Path | None = None
    conn: object | None = None
    """The trade ledger, read-only, so a lesson's MONEY can come from the fills.

    Set by whoever builds the loop; ``None`` is a supported state and not a
    default to work around. `Outcome.realised_pnl` is the contract's cumulative
    pool rather than the round trip's own result, so without this `recalibrate`
    reports every path's net as ``None`` -- unknown, never zero and never the
    inflated figure. Nothing here ever writes: the money is read, the ledger is
    not touched.
    """

    # Entry conditions, kept per decision so an outcome can be attributed. Never
    # discarded after a decision settles: `recalibrate` reads the confidence a
    # lesson was taken at from here.
    _entry: dict[str, dict] = field(default_factory=dict)
    # The ledger totals already claimed by earlier lessons, per contract. The
    # position's own counters run for the life of the contract, so this is the
    # line between what has been graded and what has not.
    _attributed: dict[str, dict[str, float]] = field(default_factory=dict)
    # Spots this loop has been shown, oldest first. `settle` is called every
    # cycle, so within a session this is a minute-by-minute trail of the
    # underlying -- enough to grade a trade against where the stock was when the
    # trade ended rather than where it has got to by the time the loop came
    # round.
    #
    # In memory only, and deliberately so. It is not what survives a restart:
    # `_freeze_exit_spots` copies the one value that matters -- the spot at the
    # moment a position closed -- into that decision's entry conditions the
    # first cycle the closure is visible, and those are persisted. Persisting
    # 1,440 (timestamp, price) pairs instead would put roughly 100KB of trail
    # into lessons.json on every save and still not cover the case that matters,
    # because `save` runs on a fill or a resolved lesson and an exit is neither.
    _spots: list[tuple[dt.datetime, float]] = field(default_factory=list)
    # The same trail, per contract, for implied volatility. See
    # `_remember_iv` and `_iv_at`. In memory only, for the same reason as
    # `_spots`: `_freeze_one` copies the one value that matters -- the IV at
    # the moment a position closed, or the latest reading while it is still
    # open -- into that decision's entry conditions, and that is what
    # `save` persists.
    _iv_trail: dict[str, list[tuple[dt.datetime, float]]] = field(
        default_factory=dict)

    # Resolved rows `load` could not parse, kept VERBATIM so `save` can write
    # them back. `load` skips a malformed row per-row so the process can start
    # -- refusing to boot because one lesson is damaged would be the
    # durability layer causing the outage it exists to prevent -- and `save`
    # serialises `self.reflections.resolved`, which by then does not contain
    # it. Before `restate_path_performance` was called from `load`, that only
    # cost you the row on the next save that happened for some other reason;
    # now the FIRST restart on which a restatement fires would delete it, with
    # one `.bak` generation as the only recovery. A skipped row must not
    # become a deleted row: local disk is the primary store, and the bot does
    # not get to decide that a lesson it cannot read never happened.
    _unparsed_resolved: list[dict] = field(default_factory=list)
    # The same rule for the three sections beside `resolved`, which had no
    # per-row guard at all (BLIND-RUN-BCD-W3, survivor 10): one pending row
    # missing `direction`, one entry row missing `at`, or one observation whose
    # `at` read "nope" raised out of `load`, out of `build()`, and into a
    # KeepAlive crash-loop -- with the `.bak` fallback never firing, because a
    # file with one bad row in it still PARSES. Each is skipped per row and
    # written back verbatim by `save`.
    _unparsed_observations: list = field(default_factory=list)
    _unparsed_pending: list = field(default_factory=list)
    _unparsed_entry: dict = field(default_factory=dict)
    _unparsed_attributed: dict = field(default_factory=dict)
    # A whole section of the wrong container type (`"pending": {}` where a list
    # belongs). Kept verbatim under its own key rather than merged, because a
    # value of the wrong shape cannot be merged into the right one.
    _unparsed_sections: dict = field(default_factory=dict)

    # Path records a recalibration no longer produces, kept VERBATIM and kept
    # OUT of `self.calibration.path_performance` (BLIND-RUN-BCD-W3, survivor
    # 13). Out of the active record because `earned_confidence` reads `n` and
    # `wins` straight off it, and a path whose evidence the current measurement
    # no longer grades must not keep a confidence on the strength of it. Kept
    # at all because erasing a record is not a repair: `recalibrate` used to
    # assign a fresh `Calibration` wholesale, and the next `save` dropped the
    # path from `lessons.json` for good.
    _withdrawn_paths: dict = field(default_factory=dict)

    # The last `restate_path_performance` report, kept so the restatement has
    # a READER. It happens exactly once, at startup, and it rewrote $710.17 to
    # $228.67 on the live record with no log line and its return value thrown
    # away at the only call site. `/api/learning` serves this and the page
    # draws it, so a number that changed under the operator is not a number
    # that changed in silence.
    last_restatement: dict | None = None

    # True while `calibration.judged_at_floor` holds a mark that no `save` has written (DRIVE-LOCK, 21 Nov 2026).
    # `load` seeds the marks in memory only (a reporting process and the repair script's dry run must write
    # nothing); the service saves once, in `Application._learn`, when this is set, so a restart that follows before
    # any lesson resolves does not lose the mark. Cleared by every successful `save`.
    floor_marks_unsaved: bool = False

    # Why the lock could not read its stored judgement state, or None (DRIVE-LOCK fix round, 22 Nov 2026). Set by `load` when
    # the judged records or the path records of the stored calibration are unreadable (a bad field, a table that is not a
    # table), or when `lessons.json` and its backup exist and neither can be read. A path with no judged record of its own and
    # no readable record at the floor is then held as judged and refused (`earned.LOCK_FAILS_CLOSED`): unknown is not
    # "never judged". Kept in the lessons file (a restart must not turn a closed lock into an open one); no re-grade clears
    # it, because a re-grade measures the record again and cannot recover what was judged before. A path that earns a
    # judged record of its own is governed by it. No file at all is a first start and sets nothing.
    lock_unreadable: str | None = None

    # The state archive (LEARNING-ARCHIVE, 22 Nov 2026; `tbot.ops.state_archive`): duck-typed, NO import, so this module reaches
    # nothing it did not reach before. `save` hands it the exact bytes it just wrote (`archive.on_save("lessons.json", bytes)`):
    # one new locked version per content-changing save. `None` in a reporting process, in the repair script and in a test that
    # wires none. Every call is guarded: the archive can never fail a save.
    archive: object | None = None
    # The archive version `lessons.json` was put back from at this boot, or None (read by the boot line and the tests).
    restored_from: str | None = None

    # ---------------------------------------------------------------- record
    def record(self, *, decision_id: str, now: dt.datetime, occ_symbol: str,
               direction: str, confidence: float, event_class: str,
               sources: tuple[str, ...], level: str, entry_price: float,
               spot: float, quantity: int = 1,
               entry_friction: float | None = None, portfolio=None,
               carried_by: str = "news", venue: str | None = None,
               greeks: dict | None = None,
               model_price: float | None = None) -> bool:
        """Store what the bot believed, before the outcome is known.

        Returns False if this decision was already recorded. Idempotency matters
        here as much as in order placement: a retried cycle must not double-count
        one trade as two pieces of evidence.

        ``quantity`` is the number of contracts filled. A caller that does not
        state one is taken to have bought a single contract, the smallest size
        that trades, so an unstated size understates a lesson rather than
        inflating it. ``entry_friction`` is the dollars of bid-ask crossed
        entering, which only the caller can measure: the portfolio accumulates
        friction by day across every contract, and splitting a day's total
        between contracts would be inventing the number.

        ``portfolio`` is optional and read only to note where the contract's
        ledger stood before this trade, so a second round trip in the same
        contract is graded on its own profit and loss.

        ``model_price`` is the repricer's own theoretical value for this
        contract at the moment of the fill -- the caller already computes it
        (``meta["repriced"]``) to build the entry's limit and used to discard
        it here. Without it :meth:`_fill_errors` has nothing to measure, the
        repricer's ``model_error_abs`` never moves off its $0.20 default, and
        the docstring's claim that "the live calibration loop updates" it was
        false on every restart (learning-core#12).
        """
        stored = self.reflections.store(PendingDecision(
            decision_id=decision_id, made_at=now, direction=direction,
            confidence=confidence, event_class=event_class, sources=sources,
            occ_symbol=occ_symbol, capability_level=level,
            resolve_after=now + dt.timedelta(minutes=self.horizon_min),
            carried_by=carried_by, venue=venue,
        ))
        if stored:
            claimed = self._attributed.get(occ_symbol, _NOTHING_CLAIMED)
            pos = (portfolio.positions.get(occ_symbol)
                   if portfolio is not None else None)
            self._entry[decision_id] = {
                "price": entry_price, "spot": spot, "at": now,
                "confidence": confidence, "occ": occ_symbol,
                "quantity": int(quantity), "friction": entry_friction,
                "realised_at_entry": (pos.realised if pos is not None
                                      else claimed["realised"]),
                # How many lots share this contract's realised pool. Revised by
                # `_claim_pool_lot` below as each further lot arrives, so the
                # denominator is the same for every sibling however they settle.
                "pool_lots": int(quantity),
                # Not the position's current fee total: a decision is recorded
                # from a fill the portfolio has already applied, so reading it
                # here would drop the entry leg from the trade's cost. What
                # earlier lessons already claimed is the line instead.
                "fees_at_entry": claimed["fees"],
                # The greeks the decision was actually made on. Attribution
                # built from these explains the decision; greeks read back
                # afterwards would explain the market instead, which is a
                # different and much less useful thing.
                "greeks": greeks or {},
                # The repricer's theoretical value at the fill, so
                # `_fill_errors` can measure how far the market traded from
                # the model. `None` when the caller did not have one -- never
                # coerced to the fill price, which would report a perfect
                # model on every trade nobody actually priced.
                "model_price": model_price,
            }
            # Bring every lot of this contract into agreement about how many
            # lots share its realised pool, INCLUDING the ones recorded before
            # this one. Done here rather than at settle because a denominator
            # derived from whichever lots happen to be resolvable in one cycle
            # changes between cycles, and three lots settling in two batches
            # would then book more than the contract ever made.
            self._claim_pool_lot(decision_id)
            # Written now rather than when something else happens to settle.
            # `save` used to be reached only from the calibration branch, which
            # runs only when a lesson resolved in the same cycle -- and in an
            # ordinary session nothing resolves for the length of the holding
            # window. So every decision made inside that window lived in memory
            # alone: measured on 2026-09-08, three fills at 10:26 ET were
            # recorded, the service restarted at 12:21, and the three real round
            # trips of that session produced no lesson at all while the loop
            # reported "no resolved trades yet" and looked healthy.
            self.save()

        return stored

    # ---------------------------------------------------------------- settle
    def settle(self, now: dt.datetime, *, marks: dict[str, float],
               spot: float | None, portfolio=None, level: str | None = None,
               iv_marks: dict[str, float] | None = None) -> list[Reflection]:
        """Judge every decision whose window has fully elapsed.

        A position still open at the end of its window is judged on its mark,
        not skipped. Refusing to learn from open positions would mean the bot
        only ever learned from trades it had already exited, which is a biased
        sample: the ones it held are exactly the ones that went against it.

        The cost travels with the outcome: fees come from the position's own
        ledger, friction from what the caller measured on the way in. Neither
        is ever defaulted to zero. A lesson that says the trade was free is
        worse than one that says the cost was not measured.

        ``level`` is THIS cycle's capability level, watched against every
        decision still pending -- not only the ones resolving today. Entries
        are gated to L4/L3, so a decision's own entry level is always healthy;
        without this, a trade opened cleanly and left to run through an
        outage that froze its exit was taught as an ordinary market loss.
        Every cycle this loop is called stamps the decisions it is watching,
        and the stamp is sticky for the life of the decision (learning-core#6).

        ``iv_marks`` is the current implied volatility for every contract a
        decision is pending on, keyed by occ symbol. Without it the vega leg
        of every attribution is permanently unmeasured, and IV crush can never
        be named as a cause -- it is misfiled as a wrong call or as decay
        (learning-core#13). ``None`` is a supported state: the leg stays
        unmeasured exactly as it always has, never invented.
        """
        self._remember_spot(now, spot)
        self._remember_iv(now, iv_marks)
        self._mark_impaired_pending(level)
        self._freeze_exit_spots(portfolio)
        out: list[Reflection] = []
        resolvable = self._resolvable(now)
        shares = self._pool_shares(resolvable)
        for pending in resolvable:
            # Per decision. One decision that cannot be judged -- a naive
            # timestamp from a hand-edited file, a malformed entry row -- used
            # to raise out of `settle` on EVERY cycle, `_learn` logged it as
            # "learning failed; trading unaffected", and nothing ever settled
            # again while pending grew (BLIND-RUN-BCD-W3, survivor 14). It now
            # costs its own lesson, stays pending where it can be repaired,
            # and every other decision settles.
            try:
                self._settle_one(pending, now, marks=marks,
                                 portfolio=portfolio, shares=shares, out=out)
            except Exception:
                log.exception("could not settle %s; it stays pending and the "
                              "rest settle without it", pending.decision_id)
        return out

    def _mark_impaired_pending(self, level: str | None) -> None:
        """Stamp every pending decision if the system is degraded THIS cycle.

        Sticky, and written into the persisted entry row rather than an
        in-memory trail: once impaired during the hold, a decision stays
        impaired even if the level recovers before the window elapses and
        even across a restart. An outage during any part of the hold
        contaminates the whole observation, not only the instant it happens
        to be checked (learning-core#6). ``level in (None, "L4", "L3")`` is
        healthy or unknown, and unknown is never treated as degraded here --
        the entry-level gate in `ReflectionLog.resolve` is the floor this
        adds to, not a floor this could lower.

        **A degraded cycle cannot contaminate an outcome that was already
        fixed.** A decision whose entry row carries ``closed_at`` was seen
        flat by an EARLIER cycle (`_freeze_one` writes it), so what this cycle
        reports about the system cannot change what that trade made. The
        capability ladder returns ``L0 "market closed"`` before anything else
        (`health.py`), so the 16:00 cycle is degraded by construction, and a
        decision entered after 15:00 ET is still pending at the bell. MEASURED
        on the live record, read-only 2026-10-13: of the 30 lessons resolved
        since the writer fix, exactly 3 resolved after the bell (28 Sep, 29
        Sep, 5 Oct), and all 3 are impaired although their entry rows carry a
        ``closed_at`` of 15:41 to 15:42 ET -- discarded from
        `usable_for_learning` (3 of 58 lessons in all). Only the 5 Oct one can
        be shown to have seen no degraded cycle before the bell; the
        capability record starts 3 Oct.

        Three things are deliberately unchanged, each with a test:

        * a position still OPEN at a degraded cycle is stamped, as before --
          an outage during the hold contaminates the observation;
        * the cycle that first sees the exit is still judged, because this
          runs BEFORE `_freeze_exit_spots` writes ``closed_at`` in `settle`;
        * a stamp already written is never cleared here -- this only declines
          to write a new one.

        A decision with no ``closed_at`` is unknown, not flat, and is stamped.
        """
        if not level or level in ("L4", "L3"):
            return
        for decision_id in self.reflections.pending:
            entry = self._entry.get(decision_id)
            if entry is None:
                continue
            if entry.get("closed_at") is not None:
                # Flat on an earlier cycle: its outcome was fixed before this
                # one ran. Nothing is cleared -- a stamp written while the
                # position was open stays, and is read back as `impaired`.
                continue
            entry["impaired"] = True

    def _remember_iv(self, now: dt.datetime,
                     iv_marks: dict[str, float] | None) -> None:
        """Note each pending contract's implied vol this cycle.

        Mirrors `_remember_spot`, one trail per occ_symbol rather than one for
        the whole book, because vega is priced on the CONTRACT's own IV.
        Bounded to the contracts a decision is still pending on: a trail for a
        symbol nothing is waiting on is pruned, so a process that runs for
        weeks does not accumulate one per symbol it has ever quoted.
        """
        if not iv_marks:
            return
        live = {p.occ_symbol for p in self.reflections.pending.values()}
        for occ in list(self._iv_trail):
            if occ not in live:
                del self._iv_trail[occ]
        for occ in live:
            iv = iv_marks.get(occ)
            if iv is None:
                continue
            trail = self._iv_trail.setdefault(occ, [])
            trail.append((now, float(iv)))
            del trail[:-_IV_TRAIL_MAX]

    def _iv_at(self, occ_symbol: str, when: dt.datetime) -> float | None:
        """The remembered IV of one contract nearest ``when``, within tolerance.

        Same contract as :meth:`_spot_at`: never interpolated, never extended
        past the tolerance, and ``None`` -- not the caller's current reading
        -- when the trail has nothing near enough to answer honestly.
        """
        trail = self._iv_trail.get(occ_symbol)
        if not trail:
            return None
        best: float | None = None
        best_gap: float | None = None
        for ts, iv in trail:
            gap = abs((ts - when).total_seconds())
            if best_gap is None or gap < best_gap:
                best, best_gap = iv, gap
        if best is None or best_gap > _SPOT_TRAIL_TOLERANCE_S:
            return None
        return best

    def _fill_errors(self) -> list[float]:
        """Every entry's fill price against the repriced estimate, all-time.

        Independent of how the trade went: this measures the MODEL, not the
        strategy, so a decision still pending contributes exactly as much as
        one long resolved -- the same convention `recalibrate`'s
        ``confidence_of`` already uses over `self._entry`. A decision recorded
        before this field existed, or recorded without a repriced estimate
        available, carries no ``model_price`` and is skipped rather than
        treated as a zero error.
        """
        out: list[float] = []
        for e in self._entry.values():
            model_price = e.get("model_price")
            price = e.get("price")
            if model_price is None or price is None:
                continue
            out.append(price - model_price)
        return out

    def _resolvable(self, now: dt.datetime) -> list:
        """`ReflectionLog.resolvable`, one decision at a time.

        The same test -- ``now >= resolve_after`` -- but a decision whose clock
        cannot be compared with ``now`` is logged and left pending instead of
        raising for the whole log. A naive ``resolve_after`` against an aware
        ``now`` raised `TypeError` inside the list comprehension, so one row
        stopped every lesson from settling, for good.
        """
        out = []
        for pending in list(self.reflections.pending.values()):
            try:
                if pending.is_resolvable(now):
                    out.append(pending)
            except Exception as exc:
                log.error("decision %s cannot be compared with the clock (%s: "
                          "%s); it is left pending and every other decision "
                          "settles", pending.decision_id, type(exc).__name__,
                          exc)
        return out

    def _settle_one(self, pending, now: dt.datetime, *, marks: dict,
                    portfolio, shares: dict, out: list) -> None:
        """Judge one matured decision. See :meth:`settle`."""
        entry = self._entry.get(pending.decision_id)
        if entry is None:
            # A decision with no entry conditions has nothing to be judged
            # against and never will have. Leaving it pending would grow the
            # pending count forever while nothing resolved, which is the
            # silent kind of failure this loop exists to break.
            log.warning("no entry conditions for %s; it cannot be judged",
                        pending.decision_id)
            self.reflections.pending.pop(pending.decision_id, None)
            return
        exit_price = marks.get(pending.occ_symbol)
        pos = (portfolio.positions.get(pending.occ_symbol)
               if portfolio is not None else None)
        closed = pos is not None and pos.closed_at is not None
        closed_at = pos.closed_at if closed else None
        realised_pool = pos.realised if pos is not None else None
        fees_pool = pos.fees_paid if pos is not None else None
        frozen = self._frozen_close(entry)
        if frozen is not None:
            # This decision's position was seen FLAT, and what the contract
            # has done since is somebody else's trade. `apply_fill` resets
            # `closed_at` to None when the contract is bought again, and
            # `_cooling_off` blocks re-entry only after a loss, so after a win
            # it is routinely re-bought inside the horizon. Reading the live
            # position here graded A provisionally on B's MARK, then finally
            # on B's round trip as well: measured on a real `Portfolio`, A
            # +$100 and B +$50 were graded $150 and $50 against a book of
            # $150, and A's holding time ran to B's exit (BLIND-RUN-BCD-W3,
            # survivor 11). The close frozen by `_freeze_exit_spots` is used
            # instead, and the live mark -- B's -- is not this trade's exit.
            closed = True
            closed_at, realised_pool, fees_pool = frozen
            exit_price = None

        if (closed and entry.get("realised_at_entry") is not None
                and realised_pool is not None):
            # The ledger is authoritative once the position is flat, but
            # Position.realised runs for the life of the contract: trading
            # the same contract twice made the second lesson report the sum
            # of both round trips, so only the part since entry is this
            # decision's.
            # `realised_at_entry` handles a contract traded twice in
            # SEQUENCE, which is what the comment below was written for.
            # The SHARE handles lots bought before any is sold, which it
            # cannot: each of those captured the same zero. See
            # `_pool_shares` -- the denominator is fixed when the lot is
            # recorded, so it does not matter which cycle each lot settles
            # in, and three winning lots read as three wins rather than one
            # win and two blanks.
            realised = ((realised_pool - entry["realised_at_entry"])
                        * shares.get(pending.decision_id, 1.0))
        elif exit_price is None:
            return
        else:
            realised = ((exit_price - entry["price"]) * 100.0
                        * entry.get("quantity", 1))

        # With no ledger to read, what the trade cost stays unknown rather
        # than becoming zero.
        fees = None
        if fees_pool is not None and entry.get("fees_at_entry") is not None:
            # Position.fees_paid is cumulative as well, so only what has
            # been paid since this decision opened belongs to it.
            fees = ((fees_pool - entry["fees_at_entry"])
                    * shares.get(pending.decision_id, 1.0))
        friction = _friction_of(entry)

        # To the exit when there was one, not to whenever the cycle loop
        # next came round. `settle` is driven by that loop, so `now` runs
        # past the exit by a cycle at best and by hours after a restart --
        # the three decisions in the live lessons.json.bak were made at
        # 14:46 with a 15:46 horizon and were still pending when the process
        # was replaced. This is the multiplier on the theta term, and theta
        # is the dominant cost in this book: 8.61% of premium per day
        # measured on the live chain, against a 2.8% round-trip spread. An
        # overstated clock inflates the cost the attribution is most likely
        # to blame, so "you held it too long" gets written about a trade
        # that was closed in twenty minutes.
        ended_at = closed_at if closed else now
        holding_s = (ended_at - entry["at"]).total_seconds()
        # And the same clock governs the underlying. Measuring to `now`
        # credited the trade with -- or blamed it for -- every cent the stock
        # moved after the position was flat, and that number goes into the
        # precedent book, which is the record the next trade of this class
        # is judged against. A move the position was not on for is not
        # evidence about this class of news; it is evidence about a later
        # afternoon.
        # Frozen at the cycle the exit was first seen, when it was seen, and
        # persisted with the entry conditions. A restart inside the horizon
        # empties the trail, and the old fallback then measured the lesson
        # to the settle instant instead. This service restarts often enough
        # for that to be the normal case rather than the rare one: twenty-two
        # restarts in a fortnight are recorded elsewhere in this file, and
        # the audit that found this counted seven "restored N prior lessons"
        # lines inside a single err log -- a figure taken from that log,
        # which is not in the tree, rather than measured here. On an open
        # position there is nothing frozen and nothing
        # to freeze: `ended_at` is `now`, and `_remember_spot` has just put
        # `now` in the trail, so the trail answers exactly.
        spot_out = entry.get("spot_out") if closed else None
        if spot_out is None:
            spot_out = self._spot_at(ended_at)
        # Same convention as `spot_out`, one contract at a time: frozen at the
        # close for a closed position, read fresh off this cycle's trail for
        # one still open. `None` when neither trail has an answer within
        # tolerance -- never the entry IV, which would make the vega leg
        # exactly zero and misreport "volatility did not move" about a leg
        # nobody observed (learning-core#13).
        iv_out = entry.get("iv_out") if closed else None
        if iv_out is None:
            iv_out = self._iv_at(pending.occ_symbol, ended_at)
        # An entry spot of 0.0 is the writer saying nobody observed it --
        # `app.py` records 0.0 when the engine has no snapshot -- and a move
        # needs BOTH ends. The move below was already guarded on it; the
        # attribution was not, and was handed ``spot_in=0.0`` beside a real
        # exit, so the delta leg became ``delta * (401 - 0) * 100`` and the
        # lesson said "the move earned $20,050" about a move nobody measured
        # (BLIND-RUN-BCD-W3, survivor 26). One guard, used by both.
        spot_in = entry.get("spot") or None
        if spot_in is None:
            spot_out = None
        move = ((spot_out - spot_in) / spot_in
                if spot_out is not None and spot_in is not None else None)
        g = entry.get("greeks") or {}
        split = attribute(
            # Fees only. `Portfolio.apply_fill` books `realised` as
            # `(price - avg_cost) * 100 * closing * direction` from FILL
            # prices, so the crossing is already inside it -- which is
            # exactly what `Outcome.gross_pnl` says when it recovers the
            # gross move as `realised_pnl + friction`. Subtracting friction
            # here charged the same dollars a second time, and on the five
            # live lessons it understated every net by its own friction:
            # $11, $7, $10, $4, $2. `_read` selects the verdict on
            # `net > 0`, so a trade that realised +$5 against $11 of spread
            # was graded "wrong on direction" about a move that went the
            # right way. Fees are a separate counter that never touches
            # `realised`, so they are still subtracted.
            net=realised - (fees or 0.0),
            entry_price=entry["price"],
            exit_price=exit_price if exit_price is not None else entry["price"],
            quantity=entry.get("quantity", 1),
            # Not `spot_out or entry["spot"]`. Substituting the entry spot
            # made the delta leg exactly zero and sent the verdict down a
            # false branch -- "wrong on direction: $0 lost on the move
            # itself" about a move nobody measured. `attribute` reports an
            # unmeasured delta as unmeasured.
            spot_in=spot_in or 0.0, spot_out=spot_out,
            delta_at_entry=g.get("delta"), theta_at_entry=g.get("theta"),
            iv_in=g.get("iv"), iv_out=iv_out,
            vega_at_entry=g.get("vega"),
            holding_days=holding_s / 86400.0,
            friction=(friction or 0.0) + (fees or 0.0)
            if friction is not None else None,
        )
        reflection = self.reflections.resolve(
            pending.decision_id,
            Outcome(realised_pnl=realised, friction=friction, fees=fees,
                    holding_s=holding_s, benchmark_move=move),
            now,
            # Provisional only when the position is KNOWN to be open.
            #
            # A mark is not money: the horizon is 60 minutes against a
            # two-hour hold, so most decisions arrive here still open and
            # used to be graded on that mark and never looked at again.
            # The 2026-09-08 winner read as a loser at its horizon and
            # closed at +$315 thirteen minutes later.
            #
            # `pos is None` is not "still open", it is "no portfolio was
            # supplied to look in" -- unknown is not a state to act on, and
            # marking those provisional would hold every such grade open
            # for a close that nothing here can ever observe.
            provisional=pos is not None and not closed,
            # Why, not merely whether. A win rate cannot separate "the setup
            # was wrong" from "the setup was right and decay ate it", and
            # those imply opposite corrections.
            #
            # Only when the split actually explained something. With no
            # greeks recorded there is nothing to attribute, and the
            # existing description -- which still reports the measured cost
            # -- is more informative than saying the trade is a mystery.
            lesson=(split.lesson if split.primary_cause != "unmeasured"
                    else ""),
            # Sticky across the whole hold, not only the entry gate: see
            # `_mark_impaired_pending` and the docstring on `resolve` itself.
            # `entry.get("impaired")` is unset, not False, until a degraded
            # cycle has actually stamped it, so `bool(...)` is the correct
            # default for a decision that was never once watched degraded.
            impaired=bool(entry.get("impaired")),
        )
        if reflection is None:
            return
        out.append(reflection)
        if realised_pool is not None and fees_pool is not None:
            # Everything the ledger shows for this contract has now been
            # graded, so the next decision in it starts from here -- and for
            # a frozen close, "here" is where THIS trade ended, not wherever a
            # later trade in the same contract has since got to.
            self._attributed[pending.occ_symbol] = {
                "realised": realised_pool, "fees": fees_pool}
        # Only a FINAL grade reaches the precedent book. A provisional one
        # is revisited when the position closes, and recording both would
        # file one trade as two pieces of evidence -- in a book whose whole
        # purpose is counting how often a class of news preceded a move.
        if reflection.provisional:
            log.info("provisional: %s", reflection.lesson)
            return
        if move is None:
            # An observation whose window cannot be established is not
            # evidence about this event class, and the book has no field in
            # which to say so: `move` and `horizon_minutes` sit side by side
            # with nothing recording that they were measured over different
            # windows. The live row proves the cost of filing it anyway --
            # {opening_drive, move -2.594%, horizon_minutes 5}, a move taken
            # over an hour and stamped five minutes -- and that row is what
            # the next trade of the class would be judged against.
            log.warning(
                "no precedent row for %s: the underlying was not observed "
                "at entry or within %.0fs of the exit, so the window this "
                "lesson covers cannot be established", pending.decision_id,
                _SPOT_TRAIL_TOLERANCE_S)
        else:
            # Remember the move itself, so the next trade of this class is
            # judged against a slightly larger history than this one was.
            self.precedent.record(MoveObservation(
                at=ended_at, event_class=pending.event_class, move=move,
                # The window this move was actually measured over, not the
                # nominal horizon. Every row used to be stamped 60 whatever
                # it measured, so a trade closed in twenty minutes and a
                # decision settled five hours late after a restart were
                # filed as the same kind of evidence. An observation has to
                # say what it observed.
                horizon_minutes=max(1, round(holding_s / 60.0)),
                observed=True,
                # This instance was selected by the score it will go on to
                # adjust: `record` has one caller and it is here, after a
                # fill. See `MoveObservation.traded`.
                traded=True,
                note=f"live {pending.direction} at {pending.confidence:.0%}",
            ))
        log.info("lesson: %s", reflection.lesson)

    # ----------------------------------------------------------- the spot trail
    def _pool_shares(self, resolvable) -> dict[str, float]:
        """What fraction of a contract's realised pool belongs to each decision.

        `Position.realised` is one pool for the whole contract, and
        `realised_at_entry` gives a decision only the part since it opened. That
        works when the same contract is traded twice in SEQUENCE -- the case the
        comment at the call site was written for -- and fails completely when
        several lots are bought before any is sold.

        Measured on the live book, 2026-09-18: three decisions bought
        TSLA260928C00390000 one minute apart, each recorded
        `realised_at_entry: 0.0` because nothing had been sold yet, and each
        settled to the position's FULL $241.00. `calibration.json` carried the
        consequence exactly -- `path_performance["mean_reversion"]` with
        `net_after_costs: 710.17`, which is `3 x (241 - 0.2494) + (-12 -
        0.0798)`. One $241 result booked three times, with the fee side tripled
        alongside it.

        That number gates money: `calibrate` requires `net_after_costs` to be
        positive before a path may act, so the error ran in the LOOSENING
        direction. It was held back only by `MIN_PATH_SAMPLE = 30` against n=4.

        **Split by quantity, not by cost.** `apply_fill` weighted-averages the
        lots into one `avg_cost`, so after the second buy the position itself
        cannot tell them apart -- every contract in it is economically
        identical, and a finer split would invent a precision the book does not
        have.

        **The denominator is fixed when the lot is RECORDED, not here.** Deriving
        it from whichever decisions happen to be resolvable in this cycle looks
        equivalent and is not: three lots that settle in two different cycles
        would take a half share each and then a whole one, booking more than the
        contract ever made. `_claim_pool_lot` keeps every sibling's denominator
        in step as each new lot arrives.
        """
        shares: dict[str, float] = {}
        for pending in resolvable:
            entry = self._entry.get(pending.decision_id)
            if entry is None:
                continue
            qty = int(entry.get("quantity", 1) or 1)
            lots = int(entry.get("pool_lots", qty) or qty)
            # An unreadable denominator gives the decision its whole pool, which
            # is the pre-existing behaviour and the only honest answer when the
            # split cannot be established.
            shares[pending.decision_id] = (qty / lots) if lots > 0 else 1.0
        return shares

    def _claim_pool_lot(self, decision_id: str) -> None:
        """Keep every lot of one contract agreeing on how many lots there are.

        Called as each decision is recorded. Decisions sharing a contract AND a
        `realised_at_entry` are lots of one realised pool; a genuinely
        sequential re-entry carries a different baseline and forms its own pool
        of one, so it is untouched.
        """
        entry = self._entry.get(decision_id)
        if entry is None:
            return
        key = (entry.get("occ"), entry.get("realised_at_entry"))
        siblings = [d for d, e in self._entry.items()
                    if (e.get("occ"), e.get("realised_at_entry")) == key
                    and d in self.reflections.pending]
        total = sum(int(self._entry[d].get("quantity", 1) or 1)
                    for d in siblings)
        for d in siblings:
            self._entry[d]["pool_lots"] = total

    def _remember_spot(self, now: dt.datetime, spot: float | None) -> None:
        """Note where the underlying was on this cycle.

        `settle` is called once a cycle whether or not anything matures, so this
        accumulates a minute-by-minute trail for free. Trimmed from the front,
        because an unbounded list in a process that runs for weeks is a leak.
        """
        if not spot:
            return
        self._spots.append((now, float(spot)))
        del self._spots[:-_SPOT_TRAIL_MAX]

    def _freeze_exit_spots(self, portfolio) -> None:
        """Copy the spot at each newly closed position's exit into its entry row.

        The guard that makes the exit-time measurement survive a restart, and it
        is here rather than in a persisted trail because of when `save` runs.
        `save` is called from `record`, on a fill, and from `_learn`, when a
        lesson resolves. An exit is neither: exits leave the engine as strings
        in ``CycleResult.exits``, never as orders, so nothing writes to disk
        between a position closing and the next entry or the next resolution.
        Persisting the whole trail would therefore have missed the live case
        exactly as the memory-only trail did.

        What this does instead is notice the closure on the first cycle it is
        visible -- the cycle budget is 60 seconds and the tolerance is 300, so
        the trail still holds the exit moment -- write the one float that
        matters into ``_entry[decision_id]["spot_out"]``, which `save` already
        persists verbatim, and save once. `pos.closed_at` is replayed from the
        fill ledger and survives the restart on its own, so the spot is the only
        piece that needed rescuing.

        Every *pending* decision, not only the matured ones: a position that
        closes ten minutes into a sixty-minute horizon is exactly the case that
        broke, and the resolvable loop does not look at it for another fifty.
        """
        if portfolio is None:
            return
        frozen = 0
        for pending in list(self.reflections.pending.values()):
            try:
                frozen += self._freeze_one(pending, portfolio)
            except Exception:           # one row must not stop the others
                log.exception("could not freeze the exit of %s",
                              pending.decision_id)
        if frozen:
            self.save()

    def _freeze_one(self, pending, portfolio) -> int:
        """Freeze one decision's exit. Returns 1 if anything was written.

        The CLOSE itself is frozen as well as the spot: the realised and fee
        pools at the moment the position was first seen flat, and when it
        closed. The position object cannot be asked later, because a re-entry
        in the same contract resets its ``closed_at`` and keeps running its
        pools -- see the frozen branch in :meth:`_settle_one`. Stored as an
        ISO string beside the other entry conditions so `save` persists it
        verbatim and a restart inside the horizon keeps it.
        """
        entry = self._entry.get(pending.decision_id)
        if entry is None:
            return 0
        pos = portfolio.positions.get(pending.occ_symbol)
        closed_at = getattr(pos, "closed_at", None) if pos is not None else None
        wrote = 0
        if closed_at is not None and entry.get("closed_at") is None:
            entry["closed_at"] = closed_at.isoformat()
            entry["realised_at_close"] = pos.realised
            entry["fees_at_close"] = pos.fees_paid
            wrote = 1
        if entry.get("closed_at") is not None:
            closed_at = _aware(entry["closed_at"])
        if closed_at is None:
            return wrote
        if entry.get("spot_out") is None:
            px = self._spot_at(closed_at)
            if px is not None:
                entry["spot_out"] = px
                wrote = 1
        if entry.get("iv_out") is None:
            iv = self._iv_at(pending.occ_symbol, closed_at)
            if iv is not None:
                entry["iv_out"] = iv
                wrote = 1
            # Neither trail ever gets closer to a past instant once it has
            # moved on, so a miss here will not improve on a later cycle.
            # Left unset rather than filled with something else, and the leg
            # it belongs to is graded as unmeasured.
        return wrote

    @staticmethod
    def _frozen_close(entry: dict):
        """``(closed_at, realised, fees)`` frozen at the first flat cycle, or None."""
        at = entry.get("closed_at")
        if at is None or entry.get("realised_at_close") is None:
            return None
        return (_aware(at), entry["realised_at_close"],
                entry.get("fees_at_close"))

    def _spot_at(self, when: dt.datetime) -> float | None:
        """The remembered spot nearest ``when``, or ``None`` if none is near.

        Never interpolated and never extended past the tolerance.

        It used to take a ``fallback`` and return the caller's *current* spot
        when the trail had nothing to say, which quietly turned this guard into
        the behaviour it was written to replace.

        From the live ledger of 2026-09-14: TSLA260916C00385000 entered
        13:47:29Z at a spot of 367.46760321511033 and stopped out at 13:52:30Z,
        300.9 seconds later. The service restarted at 10:42 ET, emptying the
        trail; the reflection resolved at 14:47:47Z; nothing was within 300s of
        the exit, so the fallback returned the 14:47:47Z chain snapshot's spot,
        357.935259141364. (367.467603 -> 357.935259) / 367.467603 =
        -0.0259406380, which is the ``benchmark_move`` stored in lessons.json.
        The move over the five minutes the position was actually on was -1.446%,
        and the precedent book took the hour-long number stamped
        ``horizon_minutes: 5``.
        `test_a_restart_inside_the_horizon_does_not_measure_a_lesson_to_the_wrong_hour`
        replays exactly that sequence and reproduced the stored figure against
        HEAD before this changed.

        A real price of the wrong moment is still a fabricated answer to the
        question asked, and the caller cannot tell the two apart. ``None`` can
        be told apart, so ``None`` it is.
        """
        best: float | None = None
        best_gap: float | None = None
        for ts, px in self._spots:
            gap = abs((ts - when).total_seconds())
            if best_gap is None or gap < best_gap:
                best, best_gap = px, gap
        if best is None or best_gap > _SPOT_TRAIL_TOLERANCE_S:
            return None
        return best

    # ------------------------------------------------------------- calibrate
    def recalibrate(self, now: dt.datetime, *, band_floors: dict[str, float],
                    source_weights: dict[str, float],
                    class_direction: dict[str, str],
                    conn=None) -> Calibration | None:
        """Move thresholds toward what actually worked.

        Returns ``None`` while the sample is too small, rather than an
        adjustment built on three trades. The calibrator enforces its own
        minimums and this never works around them.

        ``conn`` is the trade ledger, and it is what makes each path's
        ``net_after_costs`` a measurement rather than a multiple of one.
        ``Outcome.realised_pnl`` is the CONTRACT'S cumulative pool, so several
        lots of one contract each carry the position's whole run: measured
        2026-09-18, ``calibration.json`` recorded
        ``mean_reversion.net_after_costs = 710.17`` where the ledger's four
        matching round trips total **$228.67**.

        Falls back to :attr:`conn` on the loop, and with neither the calibrator
        reports each path's net as ``None`` -- never as the inflated figure and
        never as zero.

        An earlier version of this paragraph said "`earned_confidence` already
        refuses to act on ``None``". That was WRONG, and vacuously so:
        `earned_confidence` never reads ``net_after_costs`` at all -- only
        ``n`` and ``wins``. MEASURED, same record at n=40 wins=30: a net of
        +$500, of ``None`` and of -$900 all return the identical
        ``Earned(confidence=0.5981, adapted=True)``. See
        `test_a_paths_net_is_not_what_earned_confidence_refuses_on`.

        The real None-safety is in :func:`calibrate`'s own verdict branch --
        ``"unproven" if net is None else "positive" if lo > 0.5 and net > 0
        else "unproven"`` -- and the money gate on the acting path is
        `earned_confidence`'s ``break_even`` argument, the per-contract hit
        rate at which a trade stops losing money after costs. A ``None`` net
        therefore loosens nothing, but not for the reason that was given.
        """
        if not self.reflections.resolved:
            return None
        ledger = conn if conn is not None else self.conn
        # The ledger is read ONCE for the tier question and the venue
        # question, both from the same connection, so the skip below and the
        # `calibrate` call it guards can never see two different readings of
        # one ledger.
        ledger_tier_of = self.ledger_tiers(ledger)
        venue_of = self.recorded_venues(ledger)
        # G-L1: a lesson the ledger cannot tier never teaches. `ledger_tiers`
        # and `recorded_venues` both return `None` for two different reasons
        # -- no connection was ever handed to this loop (`ledger is None`,
        # unchanged behaviour, `calibrate` sets every untiered lesson aside
        # as usual), or a connection WAS handed to this loop and reading it
        # raised or came back unavailable (`join_round_trips`'s own
        # `available` flag, MEASURED to be `False` only "when there is no
        # store to read or the read failed" -- never for a ledger that is
        # simply empty so far, which reads back `{}`, not `None`).
        #
        # The second case is a cycle whose ledger read failed: a degraded
        # period, and CLAUDE.md Section 5 excludes degraded periods from
        # learning. Before this, `calibrate` was still called with
        # `ledger_tier_of=None`, so every lesson with no venue of its own --
        # exactly the shape a lesson written before `Reflection.venue`
        # existed takes, and exactly the shape the 2026-09-14 simulated
        # round trip takes once its own venue field cannot be read -- fell
        # into `set_aside_unasked`, which `calibrate` counted as evidence
        # for the source, class and band arms. A trade that never happened
        # at a real venue taught the calibrator on the one cycle nobody
        # could prove it hadn't.
        #
        # The skip sits here, at the caller, rather than in `calibrate`
        # itself: `calibrate` is also called directly, by its own tests and
        # by callers with no ledger at all, and for those `ledger_tier_of`
        # being `None` is not a read failure, it is "nobody asked" -- a
        # different claim, handled as it always was. Only THIS caller knows
        # whether a connection existed to fail.
        if ledger is not None and ledger_tier_of is None:
            log.warning(
                "recalibrate: the trade ledger could not be read this "
                "cycle; calibration is left exactly as the last good cycle "
                "left it, and no lesson is graded or set aside on it")
            return self.calibration
        cal = calibrate(
            # The ENTRY venue is withheld from a round trip the ledger says
            # exited somewhere else, so the calibrator files it under
            # `set_aside_split_venue` instead of grading a sell the venue
            # never received. See :meth:`withhold_cross_venue` for the six
            # this was measured on. The stored list is never mutated.
            self.withhold_cross_venue(self.reflections.resolved,
                                      self.cross_venue_artifacts(ledger)),
            prior_band_floors=band_floors,
            prior_source_weights=source_weights,
            prior_class_direction=class_direction,
            now=now,
            # Every entry's fill against the repriced estimate, all-time --
            # not only today's. Below `MIN_FILL_SAMPLE` `calibrate` reports
            # `model_error_abs` as unchanged rather than guessed, the same
            # convention as every other arm here.
            fill_errors=self._fill_errors(),
            confidence_of={d: e["confidence"] for d, e in self._entry.items()},
            round_trip_net=self.round_trip_net(ledger),
            # LEARN-4: the exit cause of each round trip, from the same ledger, so a manual Sell
            # is counted apart from the strategy's own exits. Record only.
            exit_reason_of=self.exit_reasons(ledger),
            venue_of=venue_of,
            # The same ledger, asked a THIRD question: not what a decision
            # made, nor where it executed, but whether the ledger has a round
            # trip for it at all. Without it "correctly excluded" and "nobody
            # supplied these fills" are one number.
            ledger_tier_of=ledger_tier_of,
            # The same ledger, asked a second question: not "what did this
            # decision make" but "where was it executed". Without it every
            # lesson written before `Reflection.venue` existed is untiered
            # forever, and `calibrate` -- correctly, on what it was given --
            # sets it aside. Measured live 2026-09-20: 6 of 13 round trips set
            # aside, 5 of those 6 recoverable from the ledger as `webull`.
            #
            # Which lessons were filed by the writer that has since been
            # fixed. Reporting only: it decides which sentence names a
            # strategy that reached the source bucket (an alarm, or history),
            # never whether it is learned from. Without it 28 lessons from 9
            # to 24 Sep kept the "refused sources" alarm on for ever.
            legacy_before=SOURCE_WRITER_FIXED_AT,
        )
        self._carry_path_history(cal, now)
        self._carry_floor_judgements(cal, now)
        self.calibration = cal
        return cal

    def _carry_path_history(self, cal: Calibration, now: dt.datetime) -> None:
        """Keep what a fresh measurement cannot know about the path record.

        `calibrate` builds a new `Calibration`, and its path rows come only
        from `grade_paths`, which sets neither ``net_discredited`` nor
        ``net_correction``. Assigning it wholesale erased both on the next
        save (BLIND-RUN-BCD-W3, survivor 13). MEASURED read-only on the live
        store 2026-09-23: both paths carry ``net_discredited: None`` and a
        ``net_correction`` whose ``was`` equals its ``now`` (-123.12/-123.12,
        228.67/228.67) -- the 710.17 that `restate_path_performance` promised
        to keep "FOR EVER" is no longer on the record.

        * ``net_discredited`` is history: the figure a pre-ledger store
          published. Nothing decides on it, and it is carried as it was.
        * ``net_correction`` is the last restatement that CHANGED the row.
          Carried as history; the restater no longer needs its key to see that
          a freshly measured row already says what the ledger says -- see the
          equality check in :meth:`restate_path_performance`.
        * A path the measurement no longer produces goes to
          :attr:`_withdrawn_paths`, verbatim, not into the active record:
          `earned_confidence` reads ``n`` and ``wins`` off that record, and a
          path must not keep a confidence on evidence the current measurement
          does not grade.
        * DRIVE-LOCK (21 Nov 2026) is the one exception, and it runs the other
          way: :meth:`_carry_floor_judgements` keeps a path's judged record
          (the last one at the floor) when the measurement no longer grades
          the path. That keeps a DEMOTION, never a confidence: the gate holds a
          path that was judged and refused, and cannot raise one.
        """
        old = (getattr(self.calibration, "path_performance", None) or {}
               if self.calibration is not None else {})
        for path, prev in old.items():
            if not isinstance(prev, dict):
                continue
            row = cal.path_performance.get(path)
            if row is None:
                if path not in self._withdrawn_paths:
                    self._withdrawn_paths[path] = {
                        **prev, "withdrawn_at": now.isoformat(),
                        "withdrawn_why": ("no graded evidence in the "
                                          "measurement of this date")}
                    log.warning("path %r is not produced by the current "
                                "measurement; its record is kept in the store "
                                "and withdrawn from the active record", path)
                continue
            for key in ("net_discredited", "net_correction"):
                if prev.get(key) is not None and key not in row:
                    row[key] = prev[key]

    def _carry_floor_judgements(self, cal: Calibration, now: dt.datetime) -> None:
        """Keep the judged records across a re-grade, then note the ones this measurement reached (DRIVE-LOCK).

        `calibrate` builds a fresh `Calibration` with an empty ``judged_at_floor``; assigning it wholesale would
        clear every mark on the next save, which is the failure the lock exists to stop. Never raises: a fault leaves
        the marks as they were carried and the recalibration goes on.
        """
        try:
            old = getattr(self.calibration, "judged_at_floor", None) if self.calibration is not None else None
            for path, record in (old or {}).items():
                cal.judged_at_floor.setdefault(path, dict(record))
            self._note_floor_judgements(cal, now, "recalibrate")
        except Exception:
            log.exception("could not carry the judged records across the recalibration; they are left as carried")

    def _note_floor_judgements(self, cal: Calibration, now: dt.datetime, seen_by: str) -> bool:
        """Record, for every path in ``cal.path_performance`` whose record is at or over the floor, that record as the
        path's judged record (DRIVE-LOCK, 21 Nov 2026). ``True`` when a mark was written or changed.

        The rule, and why each part is there:

        * only a record with ``n >= MIN_INDEPENDENT`` (and ``0 <= wins <= n``) is written: a record under the floor is
          not a judgement, so a new strategy that is still learning by trading gets no mark;
        * it REPLACES an older mark only with a record that is itself at or over the floor, so a re-grade that lowers
          the count never lowers the mark, and a path that has left the active record (withdrawn, or every lesson
          dropped) keeps the one it had;
        * an unchanged record keeps its stamp, so a recalibration with nothing new writes nothing and asks for no save;
        * ``seen_at`` is the aware UTC instant this process first saw that record. A naive ``now`` is an error, not a
          default to UTC: it is logged and no mark is written.

        Never raises.
        """
        try:
            if now.tzinfo is None or now.utcoffset() is None:
                log.error("the judged records were not updated: the clock %r carries no time zone, and a naive "
                          "time is never read as UTC", now)
                return False
            changed = False
            for path, row in (cal.path_performance or {}).items():
                if not isinstance(row, dict):
                    continue
                n, wins = row.get("n"), row.get("wins")
                record = valid_judged_record({"n": n, "wins": wins, "floor": MIN_INDEPENDENT})
                if record is None:
                    continue                      # under the floor, unreadable or inconsistent: not a judgement
                kept = cal.judged_at_floor.get(path)
                if kept is not None and (kept["n"], kept["wins"], kept["floor"]) == (
                        record["n"], record["wins"], record["floor"]):
                    continue
                cal.judged_at_floor[path] = {**record, "seen_at": now.isoformat(), "seen_by": seen_by}
                changed = True
            if changed:
                self.floor_marks_unsaved = True
            return changed
        except Exception:
            log.exception("could not note the judged records; they are left as they were")
            return False

    @staticmethod
    def _lock_state_problem(raw: object) -> str | None:
        """Why the lock cannot read the judgement state of a STORED calibration section, or ``None`` when it can (DRIVE-LOCK
        fix round, 22 Nov 2026). The lock needs two tables from it, ``judged_at_floor`` and ``path_performance``, and every
        entry of each must be a record the gate can read. A section that is absent, null or an empty table is "no record
        yet", not a problem HERE: it is what a first start looks like (``_note_lessons_without_calibration`` says when the
        lessons beside it show that it is not). A section that is not a table at all is a problem whatever it holds, even
        when it is falsy (``[]``, ``""``, ``0``, ``false``: verifier note 1a, 22 Nov 2026). Pure; never raises."""
        try:
            if raw is None or raw == {}:
                return None
            if not isinstance(raw, dict):
                return f"the stored calibration is not a table (it is {type(raw).__name__})"
            marks = raw.get("judged_at_floor")
            if marks is not None:
                if not isinstance(marks, dict):
                    return "the stored judged records are not a table"
                for path, record in marks.items():
                    if valid_judged_record(record) is None:
                        return f"the stored judged record of {path} is unreadable"
            rows = raw.get("path_performance")
            if rows is not None:
                if not isinstance(rows, dict):
                    return "the stored path records are not a table"
                for path, row in rows.items():
                    if not isinstance(row, dict):
                        return f"the stored record of {path} is unreadable"
                    try:
                        n, wins = int(row.get("n") or 0), int(row.get("wins") or 0)
                    except (TypeError, ValueError, OverflowError):
                        return f"the stored record of {path} will not parse"
                    if n < 0 or wins < 0 or wins > n:
                        return f"the stored record of {path} is inconsistent (wins {wins}, n {n})"
            return None
        except Exception as exc:
            return f"the stored calibration could not be checked ({type(exc).__name__})"

    def _flag_lock_unreadable(self, cause: str) -> None:
        """Say, at ERROR, that the lock could not read its state, and keep the cause (DRIVE-LOCK fix round). Never raises."""
        try:
            from tbot.learning import earned as earned_module

            self.lock_unreadable = cause
            if earned_module.LOCK_FAILS_CLOSED:
                what = (f"every path with no judged record of its own FAILS CLOSED: it is held as judged and refused (a "
                        f"confidence of {earned_module.UNREADABLE_LOCK_CONFIDENCE:.2f}, a refusal and not a measurement) "
                        f"until a readable record at the floor is graded")
            else:
                what = "earned.LOCK_FAILS_CLOSED is False, so the paths with no judged record keep their prior"
            log.error("the drive lock could not read its stored state (%s): %s. A first start looks the same as a lost file "
                      "and sets nothing; this is a file that exists and cannot be read", cause, what)
        except Exception:
            log.exception("could not flag the unreadable lock state")

    def _note_lock_state(self, payload: dict) -> None:
        """After the calibration was restored: flag a stored state the lock cannot read, and carry a flag a previous run
        saved (DRIVE-LOCK fix round). Never raises."""
        try:
            problem = self._lock_state_problem(payload.get("calibration"))
            kept = payload.get("lock_unreadable")
            cause = problem or (kept if isinstance(kept, str) and kept else None)
            if cause:
                self._flag_lock_unreadable(cause)
        except Exception:
            log.exception("could not check the stored lock state")

    def _note_lessons_without_calibration(self, payload: dict) -> None:
        """A calibration section that is null, empty or absent beside resolved lessons is not a first start (DRIVE-LOCK fix
        round 2, verifier note 1b, 22 Nov 2026). A first start has no lessons. Lessons carried by a path and no record of any
        path mean the record was lost, and what was judged from those lessons is unknown. Flags the global cause (kept with
        the lessons) when none is set yet. It does not look at a calibration that exists: a recalibrated section whose path
        table is empty is the ordinary state of a loop whose lessons are all set aside. The loop is path-agnostic, so the
        cause names the paths its lessons are carried by. Never raises."""
        try:
            raw = payload.get("calibration")
            if self.lock_unreadable or not (raw is None or raw == {}):
                return
            counts: dict[str, int] = {}
            for lesson in self.reflections.resolved:
                if lesson.carried_by:
                    counts[lesson.carried_by] = counts.get(lesson.carried_by, 0) + 1
            if not counts:
                return
            named = ", ".join(f"{path} ({n})" for path, n in sorted(counts.items())[:5])
            self._flag_lock_unreadable(
                f"the stored calibration is missing or empty, but lessons.json holds {sum(counts.values())} resolved "
                f"lessons carried by {named}: what was judged from them is unknown")
        except Exception:
            log.exception("could not check the lessons against the stored calibration")

    def _flag_unreadable_files(self) -> None:
        """Neither lessons file could be parsed. When one of them EXISTS the lock state is lost to damage, not to a first
        start, and the lock says so (DRIVE-LOCK fix round). No file at all is a first start. Never raises."""
        try:
            present = [p.name for p in (self.path, self.backup_path) if p is not None and p.exists()]
            if present:
                self._flag_lock_unreadable(f"{' and '.join(present)} exist but could not be read")
        except Exception:
            log.exception("could not check the lessons files for damage")

    def _salvage_floor_state(self, raw: object) -> None:
        """After `Calibration.from_dict` raised on the stored section: keep what the lock needs from it, field by field
        (DRIVE-LOCK fix round, 22 Nov 2026). One bad field elsewhere (``observations``, an adjustment) used to take the
        judged records with it. The marks that read are kept, and a path record at the floor with no mark is marked, as the
        boot seed does. The rest of the calibration stays on its priors, as before. Never raises."""
        try:
            if not isinstance(raw, dict):
                return
            marks, rows = {}, {}
            stored = raw.get("judged_at_floor")
            if isinstance(stored, dict):
                for path, record in stored.items():
                    ok = valid_judged_record(record)
                    if ok is not None:
                        marks[path] = ok
            table = raw.get("path_performance")
            if isinstance(table, dict):
                for path, row in table.items():
                    if isinstance(row, dict):
                        rows[path] = {"n": row.get("n"), "wins": row.get("wins")}
            scratch = Calibration(path_performance=rows, judged_at_floor=marks)
            self._note_floor_judgements(scratch, dt.datetime.now(dt.UTC), "boot (salvaged)")
            if not scratch.judged_at_floor:
                return
            cal = self.calibration if self.calibration is not None else Calibration()
            for path, record in scratch.judged_at_floor.items():
                cal.judged_at_floor.setdefault(path, record)
            self.calibration = cal
            self.floor_marks_unsaved = True
            log.warning("the stored calibration could not be read, but %d judged record(s) were kept from it: %s",
                        len(scratch.judged_at_floor), ", ".join(sorted(scratch.judged_at_floor)))
        except Exception:
            log.exception("could not keep the judged records of the unreadable calibration")

    def repair_from_ledger(self, conn, *, apply: bool = False,
                           tolerance: float = 0.005) -> dict:
        """Re-price already-resolved lessons against the fill ledger.

        `_pool_shares` divides a contract's realised pool by the number of lots
        sharing it, with the denominator fixed when the lot is recorded. That
        fix is live and **inert on history**: every one of the sixteen entry
        records in the live ``lessons.json`` predates it and carries no
        ``pool_lots`` at all (**MEASURED**: ``Counter({'None': 16})``), so
        ``int(entry.get("pool_lots", qty) or qty)`` yields 1 and the share is
        1.0. Resolved reflections are terminal and are never re-graded, so the
        three $241.00 rows stay $241.00 each.

        **The repair joins the ledger; it does not divide by a lot count.**
        The PRD's recipe -- group the persisted entries by
        ``(occ, realised_at_entry)`` and divide -- is wrong on this file, and
        measurably so. ``TSLA260921P00355000`` appears twice with the same
        ``realised_at_entry`` of 108.999..., at 14:54:28 and at 17:41:47, two
        hours and forty-seven minutes apart on a sixty-minute horizon: they are
        SEQUENTIAL re-entries, each a pool of one, and the live
        `_claim_pool_lot` correctly gave each ``pool_lots`` 1 because the first
        had left ``pending`` before the second was recorded. The persisted file
        keeps no record of what was pending when, so that key cannot tell the
        two cases apart. Grouping them would halve a row the ledger already
        agrees with to the cent: -$6.08 would become -$3.04.

        The ledger has no such ambiguity. FIFO pairs each lot to its own exit,
        which is also *more* exact than an equal split: the three lots of
        ``TSLA260928C00390000`` are +$74.92, +$88.92 and +$76.92, not $80.25
        three times. They sum to the same $240.75 either way, and only one of
        the two is what happened -- the equal split is wrong by up to **$8.67 a
        lot**, and every one of those five figures is measured on the live
        ledger, read-only 2026-09-19, on the one $240.75 base. (An earlier
        write-up of this quoted "$80.17 a lot, wrong by up to $12.73". That was
        an equal split of the TEST FIXTURE'S net, $240.50/3, compared against
        per-lot figures taken from the LIVE ledger's $253.00 gross pool: two
        bases, so the difference it reported was not a difference in anything.
        The conclusion it drew is unaffected; the arithmetic is corrected here
        because a number nobody can reproduce is not evidence.)

        **A row whose lesson has not settled is never stamped.** See the guard
        in the ``apply`` branch: a round trip can be closed in the ledger while
        its reflection is still inside the holding window, and marking that lot
        reconciled would hand it the contract's whole pool at settle.

        Read-only unless ``apply`` is true, and a row that cannot be joined is
        left exactly as it is and reported. Returns the report either way, so a
        dry run and a real run answer the same question.
        """

        from tbot.storage.ledger_join import join_round_trips
        from tbot.storage.roundtrips import cross_venue_note

        join = join_round_trips(conn)
        if not join.available:
            return {"available": False, "changed": [], "unjoinable": [],
                    "already_correct": 0, "pending_untouched": [],
                    "cross_venue": [], "applied": False}
        net_by = join.by_decision

        changed, unjoinable, cross_venue = [], [], []
        replacements: dict[int, Reflection] = {}
        already = 0
        for i, refl in enumerate(self.reflections.resolved):
            trip = net_by.get(refl.decision_id)
            if trip is None:
                unjoinable.append(refl.decision_id)
                continue
            # **A phantom exit price is not the ledger being authoritative.**
            # This method's whole warrant is that the fill ledger knows what
            # a trade made better than the lesson does. That holds only while
            # both halves are fills a venue actually made. Six live round
            # trips were closed on 2026-09-22 by an in-process
            # `SimulatedBroker` against positions Webull still holds, so
            # `trip.gross` for those is a sale price nobody paid -- and an
            # `--apply` run would write it into `lessons.json` as though the
            # venue had. Reported under its own name, never merged into
            # `unjoinable`: the ledger joined it perfectly well, and the
            # finding is what the join revealed.
            note = cross_venue_note(trip)
            if note is not None:
                cross_venue.append({"decision_id": refl.decision_id,
                                    "occ_symbol": trip.occ_symbol,
                                    "venue": trip.venue, "why": note})
                continue
            was = refl.outcome.realised_pnl - (refl.outcome.fees or 0.0)
            now_net = trip.net
            if abs(was - now_net) <= tolerance:
                already += 1
                continue
            changed.append({"decision_id": refl.decision_id,
                            "occ_symbol": trip.occ_symbol,
                            "was": round(was, 4), "now": round(now_net, 4),
                            "delta": round(now_net - was, 4)})
            # `friction` is untouched: it is the spread this decision crossed,
            # which the caller measured on the way in and the ledger does not
            # record per decision. Only the two fields the ledger is
            # authoritative about are rewritten.
            replacements[i] = replace(
                refl, outcome=replace(refl.outcome,
                                      realised_pnl=trip.gross,
                                      fees=trip.fees))
        if apply:
            for i, refl in replacements.items():
                self.reflections.resolved[i] = refl
            # **Only rows this pass actually reconciled.** A decision can be
            # closed in the LEDGER while its reflection is still PENDING: the
            # live 2026-09-18 shape bought three lots of TSLA260928C00390000 at
            # 14:16/14:17/14:18 and sold them at 15:16/15:17/15:18, so from
            # 15:18 until the sixty-minute horizon expires every round trip is
            # in `net_by` and every lesson is still in `reflections.pending`.
            #
            # Stamping `pool_lots = 1` on those pending rows would hand each lot
            # the contract's WHOLE realised pool when it finally settles --
            # `_pool_shares` reads the stamp and divides by 1 -- which is the
            # exact defect this repair exists to remove, reinstated by the
            # repair itself and in the loosening direction. MEASURED on that
            # fixture: `changed: 0, already_correct: 0` (the pass looks like a
            # no-op) and the three lessons then book $759.00 against a $253.00
            # pool.
            #
            # "Stop the bot first" does not help: `save` persists
            # `reflections.pending` and `load` restores it, so a clobbered
            # denominator survives the restart and fires on the first settle
            # after it.
            #
            # The stamp is not needed on a pending row at all. `_pool_shares`
            # runs only over resolvable PENDING decisions, and a resolved
            # reflection is terminal -- it is never re-graded, so its
            # denominator is never read again. Only the resolved rows this pass
            # joined are marked, and the mark is a record of what was
            # reconciled rather than an instruction to a future divide.
            reconciled = {r.decision_id for r in self.reflections.resolved}
            for did, trip in net_by.items():
                if did in self.reflections.pending or did not in reconciled:
                    continue
                entry = self._entry.get(did)
                if entry is not None:
                    # Recorded so the next reader can see this row has been
                    # reconciled, and so `_pool_shares` can never divide it
                    # again: its money now comes from the ledger, whole.
                    entry["pool_lots"] = 1
                    entry["repriced_from_ledger"] = trip.closed_at.isoformat()
        # Counted and returned, so the guard is VISIBLE rather than merely
        # present: `scripts/repair_lessons_from_the_ledger.py` prints it, and a
        # non-zero count is the operator's signal that lots are mid-horizon.
        pending_untouched = sorted(d for d in net_by
                                   if d in self.reflections.pending)
        return {"available": True, "changed": changed,
                "unjoinable": unjoinable, "already_correct": already,
                "pending_untouched": pending_untouched,
                # Its own key, so the operator script can print WHICH lessons
                # the ledger could price and this refused to price from, and
                # why. A refusal folded into `unjoinable` would read as a
                # missing fill, which is the one thing an operator can act on
                # -- and acting on it here would mean supplying fills that
                # already exist.
                "cross_venue": cross_venue,
                "applied": bool(apply)}

    @staticmethod
    def exit_reasons(conn) -> dict[str, str] | None:
        """``{decision_id: exit reason}`` from the fill ledger, or ``None`` with no readable store
        (LEARN-4).

        The reason is the ``meta.reason`` of the order that closed the round trip (the exit
        ladder's own word: ``long_term_target``, ``long_term_stop``, ``operator_manual`` ...), read
        through the same join as :meth:`round_trip_net`. A decision whose exit order carries no
        reason (the join says ``unknown``) is left OUT of the map: it is unknown, never a reason.
        A decision that several lots closed has its LAST lot's reason (``_one_decision``), so a
        count of manual closes made from this map is a lower bound for those decisions.
        ``None`` rather than ``{}`` for the reason :meth:`round_trip_net` gives."""
        if conn is None:
            return None
        from tbot.storage.ledger_join import join_round_trips

        join = join_round_trips(conn)
        if not join.available:
            return None
        out: dict[str, str] = {}
        for did, trip in join.by_decision.items():
            reason = (trip.why_sold or {}).get("reason")
            if isinstance(reason, str) and reason and reason != "unknown":
                out[did] = reason
        return out

    @staticmethod
    def round_trip_net(conn) -> dict[str, float] | None:
        """``{decision_id: net}`` from the fill ledger, or ``None`` with no store.

        ``None`` rather than ``{}``: an empty mapping would say "every path made
        nothing", and a missing ledger says nothing at all about what any path
        made. The two are opposite claims and only one of them can ever be true.

        The join key needs no schema change. A decision is recorded as
        ``decision_id=order.idempotency_key`` and ``record_order`` writes that
        same string into ``order_events.idempotency_key``; verified
        byte-identical on the live store for all 13 round trips.
        """
        if conn is None:
            return None
        from tbot.storage.ledger_join import join_round_trips

        join = join_round_trips(conn)
        if not join.available:
            return None
        return {did: trip.net for did, trip in join.by_decision.items()}

    def restate_path_performance(self, conn=None, *,
                                 now: dt.datetime | None = None) -> dict:
        """Re-measure the STORED path record from the ledger. Idempotent.

        `_restate_stale_path` withdraws the pre-ledger figure as the file is
        read, so nothing SERVES it any more -- and the file on disk still says
        it. MEASURED read-only 2026-09-20: ``~/.trading-bot/lessons.json``
        carries ``path_performance.mean_reversion.net_after_costs = 710.17``
        where the ledger's four matching FIFO round trips total **$228.67**,
        while ``/api/learning`` serves ``net_after_costs: null, net_source:
        "stale_precorrection", net_discredited: 710.17``. The API is honest
        and the store is not, and the store is what the next reader opens.

        It does not currently gate anything -- `earned_confidence` reads only
        ``n`` and ``wins``, never ``net_after_costs`` -- which is exactly why
        it has to be fixed now rather than when something starts reading it.

        Waiting for `recalibrate` does not fix it either. That runs only on a
        cycle in which a lesson RESOLVED, and in an ordinary session nothing
        resolves for the length of the holding window; the live file has stood
        since 2026-09-18.

        **Idempotent on a deterministic natural key.** The key is a digest of
        the evidence itself -- the path's name, the decision ids composing it,
        and what the ledger says each one made -- so a replay recomputes the
        same key, finds it already stamped on the row, and does nothing. It is
        not a digest of the stored row: that would change the moment the row
        was corrected, and a key that cannot be recomputed is not a key. When
        the evidence itself changes the key changes with it and the row is
        restated again, which is a new measurement rather than a double-apply.

        The withdrawn figure is kept under ``net_discredited``, and it is the
        FIRST one -- the figure the pre-ledger store published -- not whatever
        the previous restatement wrote. It survives every later restatement,
        so the contradiction between the two stores stays on the record
        instead of being quietly deleted on the next one. A measured net that
        a newer measurement supersedes is NOT discredited and is not written
        here; ``net_correction.was`` records that.

        Read-only in three cases, each for its own reason: with no stored
        calibration there is nothing to correct; with no resolved lessons
        nothing can be measured and wiping the record would be worse than a
        stale number; and a path whose fresh measurement is ``None`` is left
        exactly as it was, because replacing one unknown with another is not a
        correction. A stored path the measurement no longer produces is kept
        and logged rather than deleted -- erasing a record is not a repair.

        Returns the report either way, so a run that changed nothing and a run
        that changed everything answer the same question. Never raises: this is
        reached from `load`, which runs inside `build()`, and a raise there is
        a crash-loop under KeepAlive.
        """
        # `ran` and `why` say whether the comparison HAPPENED. The two early
        # returns and the `except` below all handed back this same all-empty
        # report, and the dashboard reads an empty report as "the stored record
        # already matches the ledger" -- a verification claim made from a
        # comparison that never ran, including when grading raised and the
        # file still held a withdrawn figure (BLIND-RUN-BCD-W5, survivor 29).
        report: dict = {"restated": [], "unchanged": [], "unmeasurable": [],
                        "dropped_from_measurement": [], "saved": False,
                        "ran": False, "why": None}
        cal = self.calibration
        if cal is None or not getattr(cal, "path_performance", None):
            report["why"] = ("no stored path record to compare with the ledger")
            return report
        if not self.reflections.resolved:
            # Nothing to measure is not "every path made nothing". Returning
            # here keeps both the stored record and the restored one exactly
            # as they are -- and `build()` assigns `dashboard.calibration =
            # learning.calibration` on the very next line, so a record emptied
            # in memory is a record served empty.
            report["why"] = ("no resolved lesson to measure the stored record "
                             "against")
            return report
        try:
            ledger = conn if conn is not None else self.conn
            net_by = self.round_trip_net(ledger)
            venues = self.recorded_venues(ledger)
            tiers = self.ledger_tiers(ledger)
            # The record AT REST is corrected by the SAME rule as the live
            # one. Without this, a boot would stamp the simulator's money
            # into `lessons.json` under `net_after_costs` and keep it there
            # across every restart -- `restate_path_performance` runs from
            # `load`, and it is the one thing in an ordinary session that
            # writes that figure.
            #
            # Withheld ONCE, above the split, so `grade_paths` and
            # `_correction_key` below digest the identical population. Two
            # filters would be two answers, and a key that moves on evidence
            # the measurement never saw cannot tell a replay from a new
            # measurement -- the one property a key is for.
            resolved = self.withhold_cross_venue(
                self.reflections.resolved, self.cross_venue_artifacts(ledger))
            usable = [r for r in resolved if r.usable_for_learning]
            fresh = grade_paths(usable, round_trip_net=net_by,
                                venue_of=venues, ledger_tier_of=tiers,
                                exit_reason_of=self.exit_reasons(ledger))
            # LEARN-1: the same record-only counters `calibrate` writes (lessons, impaired,
            # impaired_net), from the FULL list, so a fresh row and a stored one say the same.
            annotate_dropped(fresh, resolved, round_trip_net=net_by)
            stamp = (now or dt.datetime.now(dt.UTC)).isoformat()
            changed = False
            for path in list(cal.path_performance):
                if path not in fresh:
                    report["dropped_from_measurement"].append(path)
                    log.warning(
                        "stored path %r is not produced by the current "
                        "measurement; it is kept rather than deleted", path)
            for path, entry in fresh.items():
                stored = cal.path_performance.get(path) or {}
                if path in cal.path_performance:
                    # LEARN-1: bring the record-only counters of a row written before they
                    # existed up to date, in memory, WITHOUT calling it a restatement: the
                    # measurement is unchanged, and the equality check below must not read a
                    # missing counter as a changed net (a "correction" of a row to itself).
                    for key in (*DROPPED_KEYS, *MANUAL_KEYS):
                        if key not in stored or stored[key] != entry.get(key):
                            stored[key] = entry.get(key)
                if entry.get("net_after_costs") is None:
                    report["unmeasurable"].append(path)
                    continue
                key = self._correction_key(path, usable, net_by,
                                           venue_of=venues,
                                           ledger_tier_of=tiers)
                if (stored.get("net_correction") or {}).get("key") == key:
                    report["unchanged"].append(path)
                    continue
                if (stored.get("net_source") in MEASURED_NET_SOURCES
                        and all(stored.get(k) == v for k, v in entry.items())):
                    # The stored row already says, field for field, what the
                    # ledger says. `recalibrate` writes measured rows with no
                    # key, so every boot after a lesson resolved "restated"
                    # each path to its own value and the dashboard's panel
                    # reported corrections that changed nothing -- live,
                    # 2026-09-23: was -123.12 now -123.12 (BLIND-RUN-BCD-W3,
                    # survivor 13). A correction that changes nothing is not
                    # a correction, and nothing is rewritten.
                    report["unchanged"].append(path)
                    continue
                was = stored.get("net_after_costs")
                if was is None:
                    # `_restate_stale_path` already withdrew it on the way in
                    # and parked the original here. That original is what the
                    # FILE still says, and it is what a correction is FROM.
                    was = stored.get("net_discredited")
                row = dict(entry)
                # THE FIRST WITHDRAWN FIGURE, KEPT FOR EVER. `row` is a fresh
                # `grade_paths` entry with no `net_discredited` of its own, so
                # `row.setdefault("net_discredited", was)` was not a guard at
                # all: on the SECOND restatement `was` is the already-corrected
                # number and it overwrote the original. PROVEN on a byte copy
                # of the live record -- 1st restate `opening_drive net=-59.64
                # discredited=-56.32`; after one more ordinary ledgered webull
                # round trip resolved, 2nd restate gave `net=-9.74
                # discredited=-59.64` and **-56.32 was gone from the file**.
                # Days of ordinary operation, not an exotic path.
                #
                # And only what was genuinely DISCREDITED is kept here. A
                # measured net superseded by a newer measurement was not
                # withdrawn, it was just older, and `net_correction.was`
                # already records it -- writing it here would turn an ordinary
                # re-measurement into a permanent accusation.
                discredited = stored.get("net_discredited")
                if (discredited is None
                        and stored.get("net_source") not in MEASURED_NET_SOURCES):
                    discredited = stored.get("net_after_costs")
                if discredited is not None:
                    row["net_discredited"] = discredited
                row["net_correction"] = {
                    "key": key, "was": was,
                    "now": entry.get("net_after_costs"),
                    "source": entry.get("net_source"), "at": stamp}
                cal.path_performance[path] = row
                report["restated"].append(
                    {"path": path, "was": was,
                     "now": entry.get("net_after_costs"),
                     "source": entry.get("net_source"),
                     "n_was": stored.get("n"), "n_now": entry.get("n"),
                     "venue_recovered": entry.get("venue_recovered"),
                     "key": key})
                changed = True
            if changed:
                report["saved"] = self.save()
            report["ran"] = True
        except Exception as exc:        # a cycle never raises
            log.exception("could not restate the stored path record; it is "
                          "left exactly as it was")
            report["ran"] = False
            report["why"] = (f"the comparison raised {type(exc).__name__}; the "
                             f"stored record is left exactly as it was")
        return report

    @staticmethod
    def _correction_key(path: str, usable: list, net_by: dict | None, *,
                        venue_of: dict | None = None,
                        ledger_tier_of: dict | None = None) -> str:
        """The natural key of one path's correction: its own evidence.

        Deterministic and recomputable: the path's name, the decision ids the
        MEASUREMENT GRADES in sorted order, and what the ledger says each
        made, to the cent. Not a digest of the stored row -- that changes the
        instant the row is corrected, and a key you cannot recompute cannot
        tell a replay from a new measurement.

        **Graded, not filed.** It used to iterate every usable lesson filed
        under the path, which is a SUPERSET of the evidence it claims to key.
        MEASURED on the live record 2026-09-20: `opening_drive`'s key covered
        **12** decision ids against a measurement of **n=8**, and the four
        extras were exactly the ids the measurement deliberately excludes --
        2026-09-09/10/11, which have no round trip, and the 2026-09-14
        simulator trip. The moment the operator supplies those three sets of
        fills the key changes and a restatement fires, on a measurement whose
        graded set may not have moved at all. A key that moves on data that
        did not enter the measurement cannot tell a replay from a new
        measurement, which is the one property it exists for.

        :func:`tbot.learning.calibration.graded_for_path` is the same code the
        measurement uses to decide that, so the two cannot drift apart.
        """
        graded = graded_for_path(usable, path, venue_of=venue_of,
                                 ledger_tier_of=ledger_tier_of)
        parts = [path]
        for did in sorted(r.decision_id for r in graded):
            money = (net_by or {}).get(did)
            parts.append(f"{did}={'?' if money is None else format(money, '.2f')}")
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]

    @staticmethod
    def ledger_tiers(conn) -> dict[str, str] | None:
        """``{decision_id: tier}`` for every round trip the ledger holds.

        It admits nothing. :meth:`recorded_venues` decides what may be graded
        and this decides nothing at all -- it only says WHY a lesson the
        measurement excluded was excluded, which is the difference between
        "correctly excluded forever" and "nobody has supplied these fills".

        The distinction is invisible without it, and that is not a stylistic
        point. MEASURED live, read-only 2026-09-20: `opening_drive` sets four
        lessons aside, and `grade_paths` on its own sees all four as "no venue
        at either store" -- because `recorded_venues` deliberately withholds
        simulated trips, the 2026-09-14 simulator round trip arrives looking
        exactly like the 2026-09-09/10/11 lessons that have no round trip at
        all. One of those four is permanently, correctly out; three are the
        only evidence anybody could ever supply, and the record could not tell
        them apart.

        ``None`` rather than ``{}`` with no store: an empty mapping would say
        "the ledger holds no round trip for any decision", and no ledger says
        nothing about any of them. Never raises -- a cycle never raises.
        """
        if conn is None:
            return None
        from tbot.storage.ledger_join import join_round_trips, tier_of

        try:
            join = join_round_trips(conn)
        except Exception:               # a cycle never raises
            log.exception("could not read round-trip tiers from the ledger")
            return None
        if not join.available:
            return None
        return {did: tier_of(trip) for did, trip in join.by_decision.items()}

    @staticmethod
    def recorded_venues(conn) -> dict[str, str] | None:
        """``{decision_id: venue}`` for round trips executed at ONE real venue.

        The tier a lesson belongs to is what decides whether it may teach
        anything, and ``lessons.json`` is not where that fact lives -- the fill
        ledger is. ``Reflection.venue`` was added on 2026-09-17 and the
        RESOLVED payload learned to persist it a day later, so every lesson
        written before that carries ``None`` and `calibrate` set all of them
        aside. MEASURED on the live store, read-only 2026-09-20: 13 FIFO round
        trips, 13 matching resolved lessons, **6** of them carrying
        ``venue=None``. One of the six really is untiered evidence --
        2026-09-14, executed at ``simulator`` -- and the other **five** are
        ``webull`` fills the ledger has recorded all along.

        Only ``RECORDED`` trips are returned. The other three tiers are left
        out deliberately, each for its own reason:

        * ``SIMULATED`` -- a venue that was its own counterparty is not
          evidence about live money, and returning it would re-admit exactly
          what the tier filter exists to exclude.
        * ``MIXED`` -- a trip whose halves executed at different venues is not
          evidence about either one, and ``RoundTrip.venue`` renders it as
          ``"a->b"``, which is not a venue name and must never be filtered as
          though it were.
        * ``UNKNOWN`` -- the ledger has no venue either. Unknown stays unknown;
          it does not acquire a default on the way through this function.

        ``None`` rather than ``{}`` when there is no store: an empty mapping
        would say "the ledger knows no venue for any decision", and a missing
        ledger says nothing at all about any of them. Never raises -- a cycle
        never raises, and an unreadable ledger leaves every lesson exactly as
        tiered as it already was.
        """
        if conn is None:
            return None
        from tbot.storage.ledger_join import RECORDED, join_round_trips, tier_of

        try:
            join = join_round_trips(conn)
        except Exception:               # a cycle never raises
            log.exception("could not read venues from the trade ledger")
            return None
        if not join.available:
            return None
        from tbot.storage.roundtrips import phantom_close_note

        # A recorded trip whose lot a phantom sell was booked against first is
        # sound MONEY and unsound EVIDENCE: its lesson was settled on the
        # phantom. Recovering its venue here would hand `_classify` the very
        # venue `withhold_cross_venue` withheld, and the lesson is graded
        # again -- measured on the live record, opening_drive n 12 -> 18,
        # wins 2 -> 5 (review of e49813e).
        return {did: str(trip.venue)
                for did, trip in join.by_decision.items()
                if tier_of(trip) == RECORDED and trip.venue
                and phantom_close_note(trip) is None}

    # --------------------------------------------- the cross-venue artifact
    @staticmethod
    def cross_venue_artifacts(conn) -> dict[str, str] | None:
        """``{decision_id: why}`` for round trips whose two halves disagree.

        Read from the LEDGER, which is the only store that knows both halves.
        `Reflection.venue` knows one: it records where the decision was filled
        AT ENTRY, and it is silent about the exit.

        WHY THIS EXISTS, and it is not a duplicate of :meth:`recorded_venues`.
        That method withholds a cross-venue trip correctly, and withholding is
        not enough, because `calibration._classify` only consults the ledger
        when the LESSON carries no venue of its own::

            venue = (getattr(r, "venue", None) or "").strip().lower()
            ...
            if venue and venue not in SIMULATED_VENUES:
                return GRADED, ...              # <-- taken, every time
            ...
            tier = ledger_tier_of.get(r.decision_id)
            return SET_ASIDE_SPLIT_VENUE, ...   # <-- never reached

        So a lesson stamped ``webull`` at entry was graded as live evidence
        while the ledger held the exit at ``simulator``. `recorded_venues`
        returned nothing for it, which also meant the disagreement branch
        above never fired: the lesson's own venue stood unchallenged.

        MEASURED on the live record, read-only 2026-09-22. Six round trips
        entered at Webull were closed at 09:32:41 by an in-process
        `SimulatedBroker` that has no holding check of any kind; the venue
        never received a sell and still holds the calls. Through `grade_paths`
        on that record:

            opening_drive              n=14 -> n=8,  wins 5 -> 2
            net_after_costs         -121.36 -> -59.64
            set_aside_split_venue         0 -> 6
            mean_reversion           n=4, net 228.67, unchanged

        -59.64 is the figure `test_a_lesson_the_ledger_can_tier_is_not_untiered`
        recorded from the ledger on 2026-09-20, before any of this happened:
        the six phantom trips were the whole of the difference.

        ``None`` rather than ``{}`` with no store, on the same convention as
        `recorded_venues` beside it: ``{}`` claims the ledger holds no
        cross-venue trip, and no ledger makes no claim at all. Never raises --
        a cycle never raises, and this is reached from `load`.
        """
        if conn is None:
            return None
        from tbot.storage.ledger_join import join_round_trips
        from tbot.storage.roundtrips import cross_venue_note, phantom_close_note

        try:
            join = join_round_trips(conn)
        except Exception:               # a cycle never raises
            log.exception("could not read cross-venue artifacts from the "
                          "trade ledger")
            return None
        if not join.available:
            return None
        found = {}
        for did, trip in join.by_decision.items():
            # Two ways a lesson is the phantom's. The trip's halves disagree
            # (nothing at the lot's venue ever closed it), or the trip is
            # sound but a foreign sell was booked against its lot first and
            # the lesson settled on that. The second is the live 2026-09-22
            # shape once the operator's Webull sells were paired.
            note = cross_venue_note(trip) or phantom_close_note(trip)
            if note is not None:
                found[did] = note
        return found

    @staticmethod
    def withhold_cross_venue(rows: list, artifacts: dict | None) -> list:
        """``rows`` with the ENTRY venue withheld from every cross-venue trip.

        WITHHELD, not dropped, and the distinction is the whole point. Dropping
        the six would have been silent: `set_aside_split_venue` is a per-path
        counter that exists for exactly this finding, it is rendered beside
        every path's record, and it read **0** through all six phantom grades.
        A lesson handed on with ``venue=None`` falls through `_classify` to the
        ledger tier, is filed under that bucket by name, and a reader can see
        both that the sample is 8 and that 6 were set aside as split-venue.

        Withholding is honest about what the field means. ``Reflection.venue``
        is a true statement about the ENTRY and no statement at all about the
        exit; when the ledger says the two halves disagree it is not a fact
        about the round trip, and handing it to the calibrator as though it
        were is how a sell that never reached a venue graded a real entry.

        Returns a NEW list of NEW reflections. `Reflection` is frozen, and
        `self.reflections.resolved` is what :meth:`save` writes back to
        `lessons.json`: mutating it here would edit the record of what
        happened, and the ledger is a record of the mistakes too. Exclusion is
        a read-time decision.

        ``artifacts`` of ``None`` -- no ledger -- withholds nothing. Unknown is
        not a licence to exclude any more than it is a licence to admit: with
        no ledger the lessons are exactly as tiered as they already were.
        """
        if not artifacts:
            return list(rows)
        out = []
        for r in rows:
            why = artifacts.get(getattr(r, "decision_id", None))
            if why is None or getattr(r, "venue", None) is None:
                out.append(r)
                continue
            # Said once per (lesson, reason) per process. This runs on every
            # calibration read, summary and restatement, and the same six lessons
            # were announced 9,198 times; the rows returned (and the
            # `set_aside_split_venue` count made from them) are the same on every
            # call, only the log line is not repeated. A changed reason is a new
            # fact and is announced again.
            key = (str(r.decision_id), str(why))
            if key not in _SPLIT_VENUE_ANNOUNCED:
                _SPLIT_VENUE_ANNOUNCED.add(key)
                log.warning(
                    "lesson %s is filed at venue %r, which is where it was "
                    "ENTERED; the ledger says %s, so the venue is withheld and "
                    "the lesson is set aside as split-venue rather than graded",
                    r.decision_id, r.venue, why)
            out.append(replace(r, venue=None))
        return out

    # ------------------------------------------------------------- durability
    @property
    def backup_path(self) -> Path | None:
        """The last file that was known to parse."""
        return None if self.path is None else self.path.with_name(self.path.name + ".bak")

    def save(self) -> bool:
        """Lessons must outlive the process that learned them.

        A restart that forgets everything would mean the bot relearns the same
        thing every time it crashes, which is the same as never learning.

        The write is atomic for the reason ``ops.supervisor.Checkpoint`` is: a
        file half-written when the process is killed looks valid and is not, and
        :meth:`load` treats an unreadable file as absent, so one truncated write
        discarded every lesson while the run carried on looking healthy. On the
        live machine four days of trading came back as
        ``{"resolved": [], "observations": []}``. The payload goes to a
        temporary file in the same directory, is flushed and fsynced, and is
        renamed over the target; a rename within one filesystem is atomic, so a
        reader sees either the whole old file or the whole new one. The previous
        good file is kept beside it as ``.bak``, so even a damaged current file
        has something to recover from.

        Pending decisions and their entry conditions are written alongside the
        resolved lessons. Without them a restart lost every decision still in
        its holding window, so nothing recorded before the restart ever settled.

        **Rows `load` could not parse are written back verbatim.** This method
        serialises `self.reflections.resolved`, and a row `load` skipped is
        not in it -- so every save silently deleted it. That was survivable
        while `load` never wrote: the damaged row sat in the file until some
        later cycle happened to save, and on the live machine lessons.json had
        not been rewritten since 2026-09-18 14:53. `restate_path_performance`
        is now called from `load`, so the first restart on which a restatement
        fires would have erased it permanently, with one `.bak` generation as
        the only recovery and the warning that named it scrolling past in the
        boot log. See :attr:`_unparsed_resolved`.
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
                     "impaired": r.impaired, "provisional": r.provisional,
                     "carried_by": r.carried_by,
                     # The TIER. Without it every reflection comes back from
                     # disk untiered, `calibrate` sets all of them aside rather
                     # than average a simulator's wins with a venue's losses,
                     # and `path_performance` stays empty forever -- so
                     # `earned_confidence` reads "never graded" on every path
                     # and returns the prior unchanged.
                     #
                     # This is the same defect as the one fixed in `record` on
                     # 2026-09-17, one layer deeper: the writer was given a
                     # venue and the PENDING payload was taught to persist it,
                     # while the RESOLVED payload beside it was not. Measured
                     # 2026-09-18: 6 pending rows carrying venue='webull' and 9
                     # resolved rows carrying None, one of them resolved that
                     # same morning.
                     "venue": r.venue,
                     "outcome": {"realised_pnl": r.outcome.realised_pnl,
                                 "friction": r.outcome.friction,
                                 "fees": r.outcome.fees,
                                 "holding_s": r.outcome.holding_s,
                                 "benchmark_move": r.outcome.benchmark_move}}
                    for r in self.reflections.resolved
                ] + list(self._unparsed_resolved),
                "observations": [
                    {"at": o.at.isoformat(), "event_class": o.event_class,
                     "move": o.move, "horizon_minutes": o.horizon_minutes,
                     "observed": o.observed, "traded": o.traded, "note": o.note}
                    for o in self.precedent.observations
                ] + list(self._unparsed_observations),
                "pending": [
                    {"decision_id": p.decision_id, "made_at": p.made_at.isoformat(),
                     "direction": p.direction, "confidence": p.confidence,
                     "event_class": p.event_class, "sources": list(p.sources),
                     "occ_symbol": p.occ_symbol,
                     "capability_level": p.capability_level,
                     "resolve_after": p.resolve_after.isoformat(),
                     "carried_by": p.carried_by, "venue": p.venue}
                    for p in self.reflections.pending.values()
                ] + list(self._unparsed_pending),
                "entry": {
                    **self._unparsed_entry,
                    **{did: {**e, "at": e["at"].isoformat()}
                       for did, e in self._entry.items()},
                },
                "attributed": {**self._unparsed_attributed,
                               **self._attributed},
                # The calibration travels with the lessons it was derived from,
                # so the two can never disagree about what the evidence said.
                # `Calibration.save` writes a second copy beside this one and
                # `Calibration.load` had no caller anywhere in the source tree,
                # which is why nothing learned survived a restart.
                "calibration": (self.calibration.as_dict()
                                if self.calibration is not None else None),
            }
            # Only when there is something to keep, so a clean file stays the
            # shape it always was.
            if self._withdrawn_paths:
                payload["withdrawn_paths"] = self._withdrawn_paths
            if self._unparsed_sections:
                payload["unparsed_sections"] = self._unparsed_sections
            if self.lock_unreadable:
                payload["lock_unreadable"] = self.lock_unreadable      # DRIVE-LOCK fix round: survives a restart
            body = json.dumps(payload, indent=2)
            self._keep_previous()
            self._write_atomically(self.path, body)
            self.floor_marks_unsaved = False
            self._archive_saved(body)
            return True
        except Exception as exc:
            log.warning("could not save lessons: %s", exc)
            return False

    def _archive_saved(self, body: str) -> None:
        """Hand the bytes just written to the state archive, which makes them a new locked version when they differ from the
        newest one (LEARNING-ARCHIVE). The working file is already written: nothing here can fail the save, and it never
        raises. The same bytes as `_write_atomically` wrote (UTF-8 text)."""
        archive = self.archive
        if archive is None or self.path is None:
            return
        try:
            archive.on_save(self.path.name, body.encode("utf-8"))        # type: ignore[attr-defined]
        except Exception:
            log.debug("the state archive could not take this save", exc_info=True)

    def note_state_restore(self, report: object) -> None:
        """After `load`: take what the boot restore (`StateArchive.restore_missing`) found (LEARNING-ARCHIVE). A `lock_cause` on the
        report (the ledger shows real fills but lessons.json, its backup and the archive are gone; an older archived version was
        put back; the working file is shorter than the archive) is flagged through the SAME fail-closed path a damaged pair uses
        (`lock_unreadable`, saved with the lessons, so a restart does not open the lock). A restored file sets
        `floor_marks_unsaved`, so the first `_learn` saves once. Never raises."""
        try:
            cause = getattr(report, "lock_cause", None)
            if isinstance(cause, str) and cause and not self.lock_unreadable:
                self._flag_lock_unreadable(cause)
            elif isinstance(cause, str) and cause:
                log.error("learning archive: %s (the lock was already flagged: %s)", cause, self.lock_unreadable)
            if getattr(report, "lessons_restored", False):
                self.floor_marks_unsaved = True
                self.restored_from = getattr(report, "lessons_source", None)
            if cause and not getattr(report, "lessons_restored", False):
                self.floor_marks_unsaved = True      # the flag itself must reach lessons.json
        except Exception:
            log.exception("could not take the archive's restore report")

    @staticmethod
    def _write_atomically(path: Path, body: str) -> None:
        """Whole file or old file, never a truncated one."""
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(body)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)   # a half-written temp helps nobody
            raise

    def _keep_previous(self) -> None:
        """Copy the current file aside before it is replaced.

        A failed backup must not stop the save: losing the recovery path is
        worse than losing this cycle's lessons, but losing both is worse still.
        """
        if self.path is None or self.backup_path is None or not self.path.exists():
            return
        try:
            self._write_atomically(self.backup_path, self.path.read_text())
        except Exception as exc:
            log.warning("could not back up lessons: %s", exc)

    def load(self) -> int:
        """Restore prior lessons, pending decisions and their entry conditions.

        A damaged file falls back to the ``.bak`` kept before the last save, and
        only then starts empty. Refusing to start because the memory of the last
        run is damaged would be the durability layer causing the outage it
        exists to prevent.
        """
        if self.path is None:
            return 0
        payload = self._read(self.path)
        if payload is None and self.backup_path is not None:
            payload = self._read(self.backup_path)
            if payload is not None:
                log.warning("lessons unreadable; recovered %s", self.backup_path.name)
        if payload is None:
            self._flag_unreadable_files()
            return 0
        # What a previous run could not read and kept, restored first so it is
        # written back again rather than dropped by this run's save.
        prior = payload.get("unparsed_sections")
        if isinstance(prior, dict):
            self._unparsed_sections.update(prior)
        withdrawn = payload.get("withdrawn_paths")
        if isinstance(withdrawn, dict):
            self._withdrawn_paths.update(withdrawn)
        skipped = 0
        for row in self._section(payload, "resolved", list):
            # Per row, because `load` runs inside `build()` and a raise here
            # dies before the process is up -- a crash-loop under KeepAlive.
            #
            # The `.bak` fallback above does not help: it triggers on an
            # unreadable *file*, and a file with one malformed row inside it
            # reads perfectly. This method's own docstring already states the
            # principle -- "refusing to start because the memory of the last run
            # is damaged would be the durability layer causing the outage it
            # exists to prevent" -- and the per-row path did not honour it.
            try:
                o = row["outcome"]
                self.reflections.resolved.append(Reflection(
                    decision_id=row["decision_id"],
                    resolved_at=dt.datetime.fromisoformat(row["resolved_at"]),
                    direction=row["direction"], event_class=row["event_class"],
                    sources=tuple(row["sources"]),
                    outcome=Outcome(**o), lesson=row["lesson"],
                    impaired=row.get("impaired", False),
                    # Older files predate the field. Absent means final, which
                    # is what every grade written before provisional existed
                    # was: they were all popped from pending permanently.
                    provisional=row.get("provisional", False),
                    # Older logs predate the field; they were all news-path
                    # trades, because that was the only path there was.
                    carried_by=row.get("carried_by", "news"),
                    # `None` for a file written before the field existed, which
                    # is the honest reading: those grades really were untiered,
                    # and `calibrate` setting them aside is correct rather than
                    # unfortunate. Never defaulted to a venue name -- inventing
                    # provenance is worse than admitting there is none.
                    venue=row.get("venue"),
                ))
            except Exception as exc:
                skipped += 1
                # Kept verbatim, not merely counted. `save` writes it back
                # unchanged, so the damaged row survives every restart and
                # every restatement and stays visible in the file where
                # somebody can repair it.
                self._unparsed_resolved.append(row)
                log.warning("lesson row skipped (%s): %s",
                            type(exc).__name__, str(row)[:120])
        if skipped:
            log.error("%d lesson(s) could not be read and were skipped; the "
                      "graded history is short by that much. They are kept "
                      "verbatim and written back on every save, so none is "
                      "lost -- repair them in %s", skipped, self.path)
            skipped = 0
        # Every section below is guarded PER ROW, for the reason the resolved
        # loop above gives: `load` runs inside `build()`, and one malformed
        # row in a file that parses defeats the `.bak` fallback entirely
        # (BLIND-RUN-BCD-W3, survivor 10). A skipped row is kept verbatim and
        # written back by `save`, so skipping is never deleting. A timestamp
        # with no zone is refused rather than guessed (survivor 14): read as
        # naive, it raised against the aware clock on every later cycle.
        observations = []
        for row in self._section(payload, "observations", list):
            try:
                observations.append(MoveObservation(
                    at=_aware(row["at"]),
                    event_class=row["event_class"], move=row["move"],
                    horizon_minutes=row["horizon_minutes"],
                    observed=row.get("observed", True),
                    # Older rows predate the field, and every one of them came
                    # from `settle`, after a fill. Reading them as untraded
                    # would let the self-selected history the defect produced
                    # be the very evidence that unlocks the confidence boost
                    # the defect made unsafe.
                    traded=row.get("traded", True),
                    note=row.get("note", ""),
                ))
            except Exception as exc:
                skipped += 1
                self._unparsed_observations.append(row)
                log.warning("observation row skipped (%s: %s): %s",
                            type(exc).__name__, exc, str(row)[:120])
        # In one call: `record_many` had no caller anywhere in the source tree,
        # and a bulk recorder that nothing bulk-records through is not a
        # feature. This is the bulk restore it was written for.
        self.precedent.record_many(observations)
        for row in self._section(payload, "pending", list):
            try:
                self.reflections.store(PendingDecision(
                    decision_id=row["decision_id"],
                    made_at=_aware(row["made_at"]),
                    direction=row["direction"], confidence=row["confidence"],
                    event_class=row["event_class"],
                    sources=tuple(row["sources"]),
                    occ_symbol=row["occ_symbol"],
                    capability_level=row["capability_level"],
                    resolve_after=_aware(row["resolve_after"]),
                    carried_by=row.get("carried_by", "news"),
                    venue=row.get("venue"),
                ))
            except Exception as exc:
                skipped += 1
                self._unparsed_pending.append(row)
                log.warning("pending row skipped (%s: %s): %s",
                            type(exc).__name__, exc, str(row)[:120])
        for did, row in self._section(payload, "entry", dict).items():
            try:
                if row.get("closed_at") is not None:
                    _aware(row["closed_at"])     # refused now, not every cycle
                self._entry[did] = {**row, "at": _aware(row["at"])}
            except Exception as exc:
                skipped += 1
                self._unparsed_entry[did] = row
                log.warning("entry row %s skipped (%s: %s)", did,
                            type(exc).__name__, exc)
        for occ, row in self._section(payload, "attributed", dict).items():
            try:
                if not isinstance(row, dict) or not {"realised",
                                                     "fees"} <= set(row):
                    raise ValueError("an attributed row needs realised and fees")
                self._attributed[occ] = row
            except Exception as exc:
                skipped += 1
                self._unparsed_attributed[occ] = row
                log.warning("attributed row %s skipped (%s: %s)", occ,
                            type(exc).__name__, exc)
        if skipped:
            log.error("%d row(s) of %s could not be read and were skipped. They "
                      "are kept verbatim and written back on every save, so "
                      "none is lost -- repair them there", skipped, self.path)
        self._restore_calibration(payload.get("calibration"))
        self._note_lock_state(payload)           # DRIVE-LOCK fix round: say it when the lock's own state was unreadable
        self._note_lessons_without_calibration(payload)   # fix round 2: lessons with no calibration are not a first start
        # DRIVE-LOCK: seed the judged records from the STORED path record, BEFORE `restate_path_performance` can
        # re-measure it. A counting change that ships in this very boot would otherwise lower a path from 31 windows
        # to 29 before anything had noted that it was judged at the floor. In memory only: a reporting process and
        # the repair script's dry run write nothing; the service saves it once from `Application._learn`.
        self._seed_floor_judgements()
        # And correct the record AT REST, here, where `_restate_stale_path`
        # has just withdrawn the pre-ledger figure in memory and the file on
        # disk still carries it. This is the only moment in an ordinary
        # session that can: `recalibrate` runs solely on a cycle in which a
        # lesson resolved, and nothing resolves for the length of the holding
        # window -- the live figure has stood since 2026-09-18. Idempotent on
        # a deterministic key, so the second start writes nothing.
        report = self.restate_path_performance()
        self.last_restatement = report
        self._seed_floor_judgements()           # a record the restatement raised to the floor is a judgement too
        # USED, not discarded. `reconcile()`'s thrown-away return value is one
        # of the five instances CLAUDE.md names of exactly this defect, and
        # this rewrote a figure in the primary learning store with no log line
        # at all on the branch that changed something.
        for row in report["restated"]:
            log.info("path %r restated from the ledger: net %s -> %s (%s), "
                     "n %s -> %s, key %s", row["path"], row["was"],
                     row["now"], row["source"],
                     row["n_was"], row["n_now"], row["key"])
        if report["unmeasurable"]:
            log.info("path record left exactly as it was for %s: the ledger "
                     "could not measure them, and replacing one unknown with "
                     "another is not a correction",
                     ", ".join(report["unmeasurable"]))
        if report["restated"] and not report["saved"]:
            log.error("the path record was restated in memory and NOT written "
                      "to %s; the file still carries the withdrawn figures",
                      self.path)
        return len(self.reflections.resolved)

    def _seed_floor_judgements(self) -> None:
        """Note the judged records of the calibration in memory, stamped by this boot (DRIVE-LOCK). Never raises."""
        try:
            if self.calibration is not None:
                self._note_floor_judgements(self.calibration, dt.datetime.now(dt.UTC), "boot")
        except Exception:
            log.exception("could not seed the judged records at the start; they stay as stored")

    def _restore_calibration(self, raw: dict | None) -> None:
        """Put what was learned back into force, not merely back into memory.

        `Calibration.load` had no caller anywhere in the source tree: the
        learned weights were written to disk every cycle that resolved a lesson
        and read back never. The only code that installs them, `_learn`, runs
        that step inside `if lessons:`, and in an ordinary session nothing
        resolves for the length of the holding window -- so a replacement
        process scored news on its frozen priors until some later cycle happened
        to settle a trade. This bot restarted six times in four days, which
        means learning could never accumulate at all. That is the difference
        between a mirror and a loop, and it is on the reinstalling side of it.

        Wrapped, because `load` runs inside `build()`: a raise here dies before
        the process is up, which is a crash-loop under KeepAlive. Starting on
        the priors is a degraded mode; not starting is an outage.
        """
        if not raw:
            return
        try:
            cal = Calibration.from_dict(raw)
        except Exception as exc:
            log.warning("stored calibration unreadable (%s); starting from the "
                        "priors", type(exc).__name__)
            self._salvage_floor_state(raw)       # DRIVE-LOCK fix round: the lock's own state is read field by field
            return
        self.calibration = cal
        # The stored refusal counts are history until proven otherwise: a file
        # the previous build wrote holds every lesson the old source writer
        # filed under "refused", and it is served from here until a lesson next
        # resolves. Re-partition it from the lessons just loaded. Guarded for
        # the same reason as the block above -- a raise here dies before the
        # process is up -- and a no-op when the lessons cannot account for the
        # stored counts.
        try:
            if restate_refusals(cal, self.reflections.resolved,
                                SOURCE_WRITER_FIXED_AT):
                log.info(
                    "refused-source counts restated at start: %d lesson(s) "
                    "predate the writer fix and are reported as legacy "
                    "(%s), %d name(s) still refused as a live defect",
                    cal.legacy_lessons,
                    ", ".join(f"{k} {v}"
                              for k, v in sorted(cal.legacy_sources.items())),
                    len(cal.refused_sources))
        except Exception as exc:
            log.warning("could not restate the refused-source counts "
                        "(%s: %s); they stay as stored",
                        type(exc).__name__, exc)
        try:
            # Imported here rather than at module scope for the same reason
            # `_learn` does it: the learning package must stay loadable by the
            # backtester without dragging in the live news stack.
            from tbot.data.news import set_learned_reliability
            changed = set_learned_reliability(cal.source_weights)
        except Exception as exc:
            log.warning("could not reinstall learned weights: %s", exc)
            return
        if changed:
            log.info("restored %d learned source weight(s) from the last run",
                     changed)

    @staticmethod
    def _read(path: Path) -> dict | None:
        """The parsed file, or ``None`` if it is absent or damaged."""
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text())
        except Exception as exc:
            log.warning("%s unreadable: %s", path.name, exc)
            return None
        if not isinstance(payload, dict):
            # Parses, and is not a lessons file: `[]` raised AttributeError
            # on the first `.get` and crash-looped the boot, with the `.bak`
            # never consulted because the file was "readable".
            log.warning("%s is not a lessons object (top level is %s); "
                        "treated as unreadable", path.name,
                        type(payload).__name__)
            return None
        return payload

    def _section(self, payload: dict, key: str, kind: type):
        """One section of the file, or an empty one if it has the wrong shape.

        A section of the wrong container type is kept VERBATIM under
        ``unparsed_sections`` and written back by `save`, for the same reason
        a skipped row is: the bot does not get to decide that a record it
        cannot read never happened.
        """
        raw = payload.get(key)
        if raw is None:
            return kind()
        if isinstance(raw, kind):
            return raw
        log.error("lessons section %r is a %s, not a %s; it is kept verbatim "
                  "and this run starts without it", key, type(raw).__name__,
                  kind.__name__)
        self._unparsed_sections[key] = raw
        return kind()

    # ------------------------------------------------------------------ view
    def summary(self) -> dict:
        """The loop at a glance, published as ``dashboard.learning``.

        ``net_pnl`` used to be the sum of ``outcome.realised_pnl`` over every
        usable lesson: the CONTRACT'S cumulative pool -- the 710.17-for-228.67
        defect -- with simulator lessons summed in beside venue ones, and a
        ``hit_rate`` of ``realised_pnl > 0`` where every other rate in this
        package is directional (BLIND-RUN-BCD-W3, survivor 27). Money now comes
        from the fill ledger over the GRADED tier only -- the lessons
        `grade_paths` would measure -- and is ``None`` unless every one of them
        joined. ``graded`` is that tier's count, and it is the count a sample
        should be: ``usable`` is kept, meaning what it always meant, and is
        tier-blended.

        Called unguarded from `build()`, so it never raises: a ledger that
        cannot be read leaves the money unknown, not the boot dead.
        """
        rows = [r for r in self.reflections.resolved if r.usable_for_learning]
        wins = [r for r in rows if r.outcome.was_right_directionally]
        graded, net = None, None
        try:
            ledger = self.conn
            usable = [r for r in self.withhold_cross_venue(
                          self.reflections.resolved,
                          self.cross_venue_artifacts(ledger))
                      if r.usable_for_learning]
            tiers = tier_by_path(usable, venue_of=self.recorded_venues(ledger),
                                 ledger_tier_of=self.ledger_tiers(ledger))
            graded_rows = [r for b in tiers.values() for r in b[GRADED]]
            graded = len(graded_rows)
            net_by = self.round_trip_net(ledger)
            if net_by is not None and all(r.decision_id in net_by
                                          for r in graded_rows):
                net = round(sum(net_by[r.decision_id] for r in graded_rows), 2)
        except Exception:               # a boot never dies on a summary
            log.exception("could not tier the learning summary; its money is "
                          "reported as unknown")
        return {
            "pending": len(self.reflections.pending),
            "resolved": len(self.reflections.resolved),
            "usable": len(rows),
            "graded": graded,
            "hit_rate": round(len(wins) / len(rows), 3) if rows else None,
            "net_pnl": net,
            "classes_learned": len(self.precedent.classes()),
            "calibrated": self.calibration.summary() if self.calibration else None,
        }
