"""What a strategy has EARNED the right to believe about itself.

The loop recorded outcomes and adapted nothing. Measured 2026-09-17, after six
resolved lessons: ``adjustments: []``, ``class_direction: {}``,
``model_error_abs: None``, every band floor still at its prior, and
``path_performance`` -- which computes n, wins, net and a Wilson interval per
strategy -- read by **nobody**. Its only mention outside its own module was a
comment. Meanwhile the one strategy that trades acted on
``OPENING_DRIVE_CONFIDENCE = 0.55``, a constant: exactly as confident after six
trades as after six hundred, and exactly as confident having lost money as
having made it.

This is the reader.

**The floor is where adaptation begins, not where trading begins.** Below the
sample floor a strategy keeps its prior and goes on trading -- it has to, or it
can never gather the evidence the floor demands, and the whole loop deadlocks on
its own caution. Above the floor it trades on what it has earned:

    below the floor      the prior, unchanged, and said so
    above, admitted      raised toward the Wilson LOWER bound
    above, refused       capped DOWN, and the reason travels with it

Raised toward the *lower* bound and never the observed rate, because the
observed rate is what each of this project's three false edges reported -- a
credit spread that was 70% sample drift, an "81.6% accurate" rule whose base
rate was 62%, and a z=5.36 that was 344 overlapping windows standing in for 15.
:mod:`tbot.learning.evidence` is the gate all of that is enforced by; this
module only decides what to do with its verdict.

**A path judged at the floor and refused stays refused (DRIVE-LOCK, LEARN-6 / LEARN-2, 21 Nov 2026).** "Below the
floor: the prior" above is true of a path that was never judged. It is NOT true of a path that was judged at
``MIN_INDEPENDENT`` windows or more and refused: ``opening_drive`` was judged at 31 windows (10 right) and sat at 0.186
against the 0.33 acting bar, while 29 or fewer windows would give it the prior 0.55 back, which clears the bar. A change
that moves the count by two (a window rule, a degraded-session rule, a damaged lesson, a withdrawn path) must not do
that. ``judged`` is the last record that reached the floor (``Calibration.judged_at_floor``, kept by
``LearningLoop``). When the current record is under the floor, missing or unreadable, that marked record is judged again
with the same arithmetic, and if it was refused as a proven loser the refusal is kept. A record that was only
"unproven, not losing", or was admitted, is not held: it keeps its prior and keeps trading, so a NEW strategy still
learns by trading. The hold keeps a demotion, never a raise. The marked record is judged at the floor it carries
(``Claim.min_independent``), so a later change of ``MIN_INDEPENDENT`` does not un-judge it.

**When the lock cannot read its state it fails closed (fix round, 22 Nov 2026).** If the stored judged records or path
records could not be read (``LearningLoop.lock_unreadable`` gives the cause), a path with no valid judged record whose own
record is under the floor or unreadable cannot be told from one that was judged and refused. It is then held at
``UNREADABLE_LOCK_CONFIDENCE`` (0.0, a refusal and not a measurement), with the cause in the reason, and the loop and the
boot log it at ERROR. A first start (no file) is not that: it sets no cause and the path learns by trading. One constant,
``LOCK_FAILS_CLOSED``, puts the earlier behaviour back.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass

# `_wilson_lower` and `_z_for` are private to `evidence` because nothing
# outside that module is meant to invent its own statistics. Reused here
# rather than duplicated: this module needs the SAME z and the SAME Wilson
# formula `admits` gated on, to ask the mirrored question below, and a second
# implementation is how the two answers drift apart.
from tbot.learning.evidence import (
    MIN_INDEPENDENT,
    Claim,
    _wilson_lower,
    _z_for,
    admits,
)

__all__ = ["LOCK_FAILS_CLOSED", "UNREADABLE_LOCK_CONFIDENCE", "Earned", "earned_confidence", "valid_judged_record"]

log = logging.getLogger(__name__)

LOCK_FAILS_CLOSED = True
"""DRIVE-LOCK fix round (22 Nov 2026): what the lock does when the stored judgement state could not be read.

``True``: a path with no judged record of its own, and a record under the floor (or none), is held as judged and refused
at :data:`UNREADABLE_LOCK_CONFIDENCE`, and the loop and the boot say why at ERROR. ``False``: the earlier behaviour (the
prior comes back). It is the coordinator's reading of CLAUDE.md section 2 ("missing data must never become invented
data": a conservative assumption, stated), for the operator to confirm. One constant, no settings row, no pin."""

UNREADABLE_LOCK_CONFIDENCE = 0.0
"""The confidence a closed lock hands the gate: a refusal, not a measurement. There is no measured value to hold at when
the record cannot be read, so none is invented; 0.0 is below every acting bar and says "no confidence"."""

_FAULT_SAID: set[str] = set()
"""Faults of the hold already logged by this process: the gate runs every cycle and a standing fault must not
write a traceback a minute."""


@dataclass(frozen=True, slots=True)
class Earned:
    """A strategy's confidence, and how it came to have it."""

    confidence: float
    prior: float
    adapted: bool
    """False while the strategy is still on its prior, for any reason."""
    reason: str
    n: int = 0
    lower_bound: float | None = None

    @property
    def demoted(self) -> bool:
        return self.adapted and self.confidence < self.prior


def earned_confidence(
    path: str,
    prior: float,
    performance: dict | None,
    *,
    break_even: float,
    base_rate: float = 0.50,
    hypotheses_tested: int = 1,
    ceiling: float = 0.95,
    judged: Mapping | None = None,
    judged_unreadable: str | None = None,
) -> Earned:
    """What ``path`` may act on, given its own graded record.

    ``performance`` is one entry out of ``Calibration.path_performance`` --
    ``{"n": .., "wins": .., "net_after_costs": .., "verdict": ..}`` -- or
    ``None`` when the path has never been graded.

    ``break_even`` is the hit rate at which this trade stops losing money after
    costs, measured per contract rather than assumed: 70.0% on the best contract
    affordable at this float on 2026-09-17, 270.2% on the worst. Beating a coin
    flip is not the bar; paying for the spread and the decay is.

    ``judged`` (DRIVE-LOCK, 21 Nov 2026) is the last record this path reached the floor with, as
    ``Calibration.judged_at_floor`` keeps it: ``{"n", "wins", "floor", ...}``, or ``None`` for a path that was never
    judged. It matters only where this function would otherwise hand back the prior for want of a usable record (never
    graded, unreadable, inconsistent, or under the floor): the marked record is judged again, with the same arithmetic,
    and if it was REFUSED as a proven loser the refusal is kept. A record that was admitted, or was only unproven, is
    not held. A ``judged`` that is not a valid record is ignored.

    ``judged_unreadable`` (fix round, 22 Nov 2026) is the cause the loop gives when it could not read the stored judgement
    state (``LearningLoop.lock_unreadable``), or ``None``. With a cause, a path with no valid ``judged`` record whose own
    record is under the floor or unreadable cannot be told from one that was judged and refused, and it FAILS CLOSED: it is
    held at :data:`UNREADABLE_LOCK_CONFIDENCE` with the cause in the reason (:data:`LOCK_FAILS_CLOSED` turns that off). A
    valid ``judged`` record is the measured value and wins; a record at or over the floor is judged on what it says. A cause
    that is not text is not a cause.

    Never raises. A malformed record leaves the strategy on its prior, which is
    the behaviour it had before this module existed.
    """
    def on_prior(early: Earned, count: int | None) -> Earned:
        """``early`` (the prior, for want of a usable record) unless the path was judged at the floor and refused, or
        (fix round) its judgement state could not be read and so it cannot be told from one that was."""
        held = _held_by_judgement(
            path, prior, judged, count, break_even=break_even, base_rate=base_rate,
            hypotheses_tested=hypotheses_tested, ceiling=ceiling)
        if held is not None:
            return held
        if valid_judged_record(judged) is None:
            closed = _held_unreadable(path, prior, judged_unreadable)
            if closed is not None:
                return closed
        return early

    if not performance:
        return on_prior(Earned(prior, prior, False,
                               f"{path}: never graded, so it acts on its prior", 0), None)
    try:
        # A record that is not a table at all (a string a damaged file left there) will not parse either: it used to
        # raise AttributeError here, against the "never raises" above (found by the fail-closed tests, 22 Nov 2026).
        if not isinstance(performance, Mapping):
            raise TypeError("the record is not a table")
        n = int(performance.get("n") or 0)
        wins = int(performance.get("wins") or 0)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: `json.loads` accepts `Infinity`, and `int(inf)` raises
        # it -- a corrupt calibration file made "never raises" false.
        return on_prior(Earned(prior, prior, False,
                               f"{path}: its record will not parse, so it acts on its prior", 0), None)
    if n < 0 or wins < 0 or wins > n:
        # A record that cannot be true. `calibrate` counts `wins` from the same
        # rows as `n`, so only a corrupt or hand-edited file gets here -- and
        # without this, 45 wins from 30 trades read as a 138.6% lower bound and
        # promoted the path to the ceiling, while negative wins demoted it to 0.
        return on_prior(Earned(prior, prior, False,
                               f"{path}: its record is inconsistent (wins={wins}, n={n}), "
                               f"so it acts on its prior", 0), None)

    if n < MIN_INDEPENDENT:
        # Deliberately still trading. A strategy capped to nothing below the
        # floor can never reach the floor -- the loop would deadlock on its own
        # caution, and the operator's stated purpose is to learn by trading.
        return on_prior(Earned(
            prior, prior, False,
            f"{path}: {n} of {MIN_INDEPENDENT} graded outcomes, so it acts on "
            f"its prior and keeps collecting", n), n)

    return _verdict_on(path, prior, n, wins, break_even=break_even, base_rate=base_rate,
                       hypotheses_tested=hypotheses_tested, ceiling=ceiling)


def valid_judged_record(raw: object) -> dict | None:
    """``raw`` as a judged record, or ``None`` when it is not one.

    A judged record is what ``Calibration.judged_at_floor`` keeps for a path: whole-number ``n``, ``wins`` and
    ``floor`` (a ``bool`` is not a number), ``1 <= floor <= n`` (it was judged AT its own floor) and ``0 <= wins <=
    n``. ``seen_at`` and ``seen_by`` travel when they are text. Anything else is unknown, and unknown is not a
    judgement: the prior stands. One definition, read by the gate and by ``Calibration.from_dict``.
    """
    if not isinstance(raw, Mapping):
        return None
    n, wins, floor = raw.get("n"), raw.get("wins"), raw.get("floor")
    for value in (n, wins, floor):
        if isinstance(value, bool) or not isinstance(value, int):
            return None
    if floor < 1 or n < floor or wins < 0 or wins > n:
        return None
    record: dict = {"n": n, "wins": wins, "floor": floor}
    for key in ("seen_at", "seen_by"):
        if isinstance(raw.get(key), str):
            record[key] = raw[key]
    return record


def _held_by_judgement(path: str, prior: float, judged: object, count: int | None, *,
                       break_even: float, base_rate: float, hypotheses_tested: int,
                       ceiling: float) -> Earned | None:
    """The refusal a path keeps when its current record cannot be judged, or ``None`` (DRIVE-LOCK).

    The marked record is judged again by :func:`_verdict_on`, the SAME arithmetic the gate used when it was judged,
    at its OWN floor: the floor travels into the evidence check (``Claim.min_independent``), so a later change of
    ``MIN_INDEPENDENT``, in this module or in ``evidence``, does not un-judge it (review SF3, 22 Nov 2026; the first build
    said so and did not do it: ``admits`` applied the module floor itself). Only a proven loser is held. Never raises: a
    fault gives ``None`` (today's answer, the prior) and says so once.
    """
    record = valid_judged_record(judged)
    if record is None:
        return None
    try:
        kept = _verdict_on(path, prior, record["n"], record["wins"], break_even=break_even,
                           base_rate=base_rate, hypotheses_tested=hypotheses_tested, ceiling=ceiling,
                           floor=record["floor"])
    except Exception:
        if path not in _FAULT_SAID:
            _FAULT_SAID.add(path)
            log.error("earned_confidence: the judged record of %s could not be judged again; it acts as it did "
                      "before the lock existed", path, exc_info=True)
        return None
    if not kept.demoted:
        return None
    now = ("its record is now missing or unreadable" if count is None
           else f"its count is now {count} of the {record['floor']} that judged it")
    return Earned(
        kept.confidence, prior, True,
        f"{kept.reason} -- judged at {record['n']} graded windows ({record['wins']} right) and refused; {now}, "
        f"and a count under the floor does not return it to its prior",
        count or 0, kept.lower_bound)


def _held_unreadable(path: str, prior: float, cause: object) -> Earned | None:
    """The refusal a path gets when the stored judgement state could not be read, or ``None`` (DRIVE-LOCK fix round).

    Only with a cause that is non-empty text, and only while :data:`LOCK_FAILS_CLOSED` is true. Never raises: if the cause
    cannot be shown, the hold stands and the reason says so."""
    if not LOCK_FAILS_CLOSED or not isinstance(cause, str) or not cause:
        return None
    try:
        shown = str(cause)
    except Exception:
        shown = "the cause could not be shown"
    try:
        reason = (f"{path}: the lock could not read its record ({shown}), so it fails closed: {path} is held as judged "
                  f"and refused, at a confidence of {UNREADABLE_LOCK_CONFIDENCE:.2f} (a refusal, not a measurement), until "
                  f"a readable record at the floor is graded")
    except Exception:
        reason = f"{path}: the lock could not read its record, so it fails closed"
    return Earned(UNREADABLE_LOCK_CONFIDENCE, prior, True, reason, 0, None)


def _verdict_on(path: str, prior: float, n: int, wins: int, *, break_even: float, base_rate: float,
                hypotheses_tested: int, ceiling: float, floor: int | None = None) -> Earned:
    """What a record of ``n`` independent windows and ``wins`` right earns, at or over the floor.

    The body of :func:`earned_confidence` from the evidence gate on, split out so the lock can judge a marked
    record again with exactly this code. ``floor`` is the floor the evidence check applies (``None``: the module's).
    Its callers test the floor first (the lock tests the mark's own).
    """
    verdict = admits(Claim(
        name=path, wins=wins, n=n, base_rate=base_rate, break_even=break_even,
        hypotheses_tested=hypotheses_tested,
        # A live record is out-of-sample by construction: every one of these
        # outcomes was unknown when the trade that produced it was placed.
        out_of_sample=True,
        # Trading through a real session cannot select its own drift the way a
        # backtest over a chosen window can.
        drift_removed=True,
        min_independent=floor,
    ))
    lower = verdict.lower_bound

    if verdict.admitted and lower is not None:
        # Toward the lower bound, and never past the operator's own ceiling.
        # Raising confidence to the OBSERVED rate is what every false edge in
        # this project did.
        return Earned(min(max(prior, lower), ceiling), prior, True,
                      verdict.reason, n, lower)

    # Refused. The strategy is not stopped -- that is the risk engine's job and
    # the operator's -- but it no longer acts on a belief its own record does
    # not support. Held at the break-even it cannot clear, scaled by how far
    # short it fell, so a path that is merely unproven is treated differently
    # from one that is measurably losing.
    if lower is None:
        return Earned(prior, prior, False, verdict.reason, n)

    # A DEMOTED PATH COULD NEVER EARN ITS WAY BACK. `admits` only ever reads
    # the lower bound, so every refusal above landed here and was demoted the
    # same way -- but this is the only caller, opening_drive's confidence
    # gates whether it is offered another trade at all (app.py:2967-2970), and
    # a path that stops trading stops grading: `n` and `wins` freeze at
    # exactly the count that produced this verdict. Call this function again
    # next cycle with that same frozen record and it returns the identical
    # demotion, forever -- 20 of 30 (lower 48.8% against a 50% base) held
    # below the desk's threshold with no way to ever collect observation 31.
    #
    # The distinction the paragraph above already promises -- unproven is not
    # losing -- was never actually implemented; both refusal branches of
    # `admits` fell straight through to the same clamp. It is implemented
    # here, with the SAME record, by asking the mirrored question: the Wilson
    # interval is symmetric under wins <-> losses (p <-> 1-p) at a fixed n and
    # z, so `1 - lower_bound(losses)` is the UPPER bound this record supports.
    # When even that best-case reading cannot clear break-even, the record has
    # proven a loser and stays held down, exactly as before. When it still
    # could, nothing here has been disproven yet -- only left short at this
    # sample size -- so it keeps its prior and keeps trading, the same
    # deadlock-avoidance the sample floor above relies on. That is what lets
    # `n` grow past 30 at all.
    z = _z_for(hypotheses_tested)
    upper = 1.0 - _wilson_lower(n - wins, n, z)
    if upper > break_even:
        # `adapted=True`: the record WAS evaluated against the evidence gate,
        # same as an admitted or a measurably-losing verdict -- it is only the
        # DEMOTION that is withheld. `Earned.demoted` is `adapted and
        # confidence < prior`, so holding `confidence == prior` here already
        # reports this correctly as "not demoted" without a second flag, and
        # a below-floor record (truly untouched, `adapted=False`) stays
        # distinguishable from this one (touched, held, unproven).
        # `verdict.reason` already starts with `f"{path}: ..."` (`admits`
        # builds it from `Claim.name`, which this module always sets to
        # `path`) -- prepending `f"{path}: "` again here doubled it into
        # "opening_drive: opening_drive: lower bound 48.8%...". Invisible
        # until review-REST3-11.json MAJOR traced it, because nothing read
        # `Earned.reason` outside this module's own tests.
        return Earned(
            prior, prior, True,
            f"{verdict.reason} -- but the record's own upper bound "
            f"{upper:.1%} has not ruled out clearing the {break_even:.1%} "
            f"break-even. Unproven, not losing, so it keeps its prior and "
            f"keeps collecting", n, lower)

    demoted = max(0.0, min(prior, lower))
    return Earned(demoted, prior, True, verdict.reason, n, lower)
