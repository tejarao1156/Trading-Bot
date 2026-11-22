"""Learned adjustments to the things the bot would otherwise guess.

Every threshold in this system started as a convention. This module replaces
each with a measured value once there is enough evidence, and leaves it alone
until then.

What adapts, and from what evidence:

* **Confidence bands.** A band claiming "act" should win more often than one
  saying "lean". If the measured hit rates say otherwise, the thresholds move.
* **Source reliability.** The priors were assigned by reputation. They are
  replaced by how often each source's news actually preceded a move.
* **Model pricing error.** The repricer's band starts at a measured default and
  narrows or widens as real fills accumulate.
* **Event-class direction.** A recall is assumed negative. If the record says
  otherwise for TSLA specifically, the prior yields to the record.

The rule that governs all of it: **nothing adapts below its sample floor.** With
one or two trades a day, most cells will stay at their priors for a long time,
and a system that adjusts on six observations is not learning, it is chasing
noise.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path

from tbot.learning.earned import valid_judged_record
from tbot.learning.reflection import Reflection
from tbot.storage.ledger_join import SIMULATED, SIMULATED_VENUES

log = logging.getLogger(__name__)

__all__ = [
    "MANUAL_EXIT_REASON",
    "MANUAL_KEYS",
    "MIN_BAND_SAMPLE",
    "MIN_CLASS_SAMPLE",
    "MIN_SOURCE_SAMPLE",
    "SET_ASIDE_BUCKETS",
    "SOURCE_WRITER_FIXED_AT",
    "Adjustment",
    "Calibration",
    "annotate_dropped",
    "calibrate",
    "grade_paths",
    "graded_for_path",
    "restate_refusals",
    "tier_by_path",
]

SOURCE_WRITER_FIXED_AT = dt.datetime(2026, 9, 25, 4, 0, tzinfo=dt.UTC)
"""The instant before which a lesson's ``sources`` came from the OLD writer.

25 Sep 2026 00:00 Eastern, which is 04:00Z. Commit ``6f62831`` (learning-core#10,
committed 24 Sep 22:43 CDT, 23:43 ET) stopped ``Application._learn`` filing
confidence-factor and strategy names as a decision's sources.

MEASURED on the live record, read-only 2026-10-13: 28 lessons carry a strategy
name as a source (24 ``opening_drive``, 4 ``signal_desk``), resolved 9 Sep to
24 Sep 15:45 ET; the 30 lessons resolved since, the first at 25 Sep 10:56 ET,
all carry ``sources=()``. The cutoff lies between the two groups with no lesson
within hours of it on either side.

A lesson is placed by ``resolved_at`` because that is the only timestamp a
``Reflection`` carries. A decision recorded by the old writer and resolved
after this instant would be counted as live -- the conservative direction: the
alarm stays up and says so. None exists in the data.
"""

# Floors, chosen so an adjustment means something. Separating a 55% hit rate
# from 50% needs hundreds of observations; thirty is the minimum at which a
# direction of travel is worth acting on at all, and it is the floor the
# standing rules state.
#
# Two of these read 20. Bands, classes and evidence paths honoured thirty; the
# source weight and the repricer's fill error did not -- so the two cells that
# reach furthest into live behaviour, what a headline is worth and how wide the
# repricer's band is, were the two allowed to move on a third less evidence
# than everything else. At twenty the 95% interval on a fair coin still spans
# roughly 27% to 73%, so a source could be downweighted by a run that cannot be
# told from chance.
MIN_BAND_SAMPLE = 30
MIN_SOURCE_SAMPLE = 30
MIN_CLASS_SAMPLE = 30
MIN_FILL_SAMPLE = 30
MIN_PATH_SAMPLE = 30
"""Observations before an evidence path's win rate is reported as a finding.

Thirty, the standing floor. A path is a hypothesis about where an edge comes
from, and reporting one on eleven trades is how a lucky fortnight becomes a
permanent belief.
"""


@dataclass(frozen=True, slots=True)
class Adjustment:
    """One learned change, with the evidence that produced it."""

    key: str
    prior: float
    learned: float
    sample: int
    hit_rate: float | None = None
    reason: str = ""

    @property
    def delta(self) -> float:
        return self.learned - self.prior

    def describe(self) -> str:
        arrow = "raised" if self.delta > 0 else "lowered"
        return (
            f"{self.key}: {arrow} from {self.prior:.2f} to {self.learned:.2f} "
            f"on {self.sample} observations"
            + (f", hit rate {self.hit_rate:.0%}" if self.hit_rate is not None else "")
        )


@dataclass
class Calibration:
    """The learned state. Persisted, so learning survives a restart."""

    band_floors: dict[str, float] = field(default_factory=dict)
    source_weights: dict[str, float] = field(default_factory=dict)
    class_direction: dict[str, str] = field(default_factory=dict)
    path_performance: dict[str, dict] = field(default_factory=dict)
    """Per evidence path: n, win rate, and a Wilson 95% lower bound.

    This is what pays for letting more than one path reach the action threshold.
    Two routes to one bar roughly doubles the false-positive rate, and the only
    honest answer to that is to grade the routes separately -- so a path that
    does not work can be found and stopped rather than being averaged into a
    single number that hides it.

    Below the sample floor a path reports ``"insufficient"`` and no rate. That
    is a finding in itself: it says the question is still open, which is
    different from saying the answer is zero.
    """
    model_error_abs: float | None = None
    adjustments: list[Adjustment] = field(default_factory=list)
    updated_at: str | None = None
    observations: int = 0
    refused_sources: dict[str, int] = field(default_factory=dict)
    """Names that reached the source bucket but are not sources, and their counts.

    Empty when the writer is behaving. Non-empty means something upstream is
    feeding this function strings that are not news outlets, and the number
    beside each is how many graded trades were filed under it -- which is
    exactly how much source evidence has been lost.

    It exists because the failure it records was silent and plausible. See the
    refusal in :func:`calibrate`.

    Only lessons resolved AT OR AFTER :data:`SOURCE_WRITER_FIXED_AT` are
    counted here. Earlier ones are in :attr:`legacy_sources`: they were filed by
    a writer that has since been fixed, so they describe history, and counting
    them made this alarm impossible to clear for ever.
    """
    legacy_sources: dict[str, int] = field(default_factory=dict)
    """Names a lesson filed BEFORE the writer fix carries, and their counts.

    The same shape as :attr:`refused_sources`, for lessons resolved before
    :data:`SOURCE_WRITER_FIXED_AT`. A reporting bucket and nothing more: the
    name is refused exactly as it is in ``refused_sources`` and never learned,
    so no weight, floor or decision reads this. It exists so the history is
    named plainly instead of being either an alarm that cannot clear or a
    silence that would also hide a regression. Read by :meth:`summary`, which
    `/api/learning` serves and the learning panel draws.
    """
    legacy_lessons: int = 0
    """How many DISTINCT lessons ``legacy_sources`` covers.

    A lesson filed under five names is five entries in the dict and one lesson,
    and the sentence the operator reads says lessons.
    """
    judged_at_floor: dict[str, dict] = field(default_factory=dict)
    """Per path: the last record that reached ``MIN_INDEPENDENT`` independent windows (DRIVE-LOCK, 21 Nov 2026).

    ``{path: {"n", "wins", "floor", "seen_at", "seen_by"}}``. ``floor`` is the floor the record was judged at;
    ``seen_at`` is the aware UTC instant this process first saw that record and ``seen_by`` is ``recalibrate`` or
    ``boot``. ``LearningLoop`` writes and carries it (``calibrate`` builds a FRESH ``Calibration`` on every call and
    knows nothing of it); :func:`tbot.learning.earned.earned_confidence` reads it. It is replaced only by a record that
    is itself at or over the floor, and it is never lowered or deleted by a re-grade: a path judged at 31 windows and
    refused is not returned to its prior by a later count of 29. An older file has no key: empty, "never judged".
    """

    @property
    def is_learning(self) -> bool:
        """Whether anything has actually been learned yet."""
        return bool(self.adjustments)

    def summary(self) -> str:
        # The refusal is said out loud, because the thing it catches is a writer
        # defect and a writer defect that is only visible in a field nobody
        # reads is the same as one that is invisible.
        refused = (
            f"; {len(self.refused_sources)} name(s) reached the source bucket "
            f"that are not sources and were refused "
            f"({', '.join(sorted(self.refused_sources))})"
            if self.refused_sources else ""
        )
        # History is reported, plainly, in a different sentence from the
        # alarm: a lesson from before the writer was fixed is not a live
        # defect and must not borrow the wording of one, and a live regression
        # must not be reachable only through a count that includes history.
        n = self.legacy_lessons or sum(self.legacy_sources.values())
        legacy = (
            f"; {n} {'lesson predates' if n == 1 else 'lessons predate'} the "
            f"writer fix, not counted as a live defect ("
            + ", ".join(f"{k} {self.legacy_sources[k]}"
                        for k in sorted(self.legacy_sources))
            + "; ignored, never learned from)"
            if self.legacy_sources else ""
        )
        if not self.is_learning:
            return (
                f"no adjustments yet: {self.observations} observations, "
                f"all thresholds at their priors{refused}{legacy}"
            )
        return (f"{len(self.adjustments)} learned adjustments from "
                f"{self.observations} observations{refused}{legacy}")

    # ------------------------------------------------------------ persistence
    def as_dict(self) -> dict:
        """Everything that was learned, in the one shape every writer uses.

        ``path_performance`` was absent from what ``save`` wrote, so the per-path
        record was recomputed every cycle and thrown away every time: it could
        never be compared against the previous cycle, and a restart lost it
        outright. That record is what pays for allowing two evidence routes to
        reach the action threshold -- two chances at one bar roughly doubles the
        false-positive rate, and grading the routes separately is the only
        honest answer to it. Computing the grade and discarding it is the same
        as never having graded them.
        """
        return {
            "band_floors": self.band_floors,
            "source_weights": self.source_weights,
            "class_direction": self.class_direction,
            "path_performance": self.path_performance,
            "model_error_abs": self.model_error_abs,
            "adjustments": [asdict(a) for a in self.adjustments],
            "updated_at": self.updated_at,
            "observations": self.observations,
            "refused_sources": self.refused_sources,
            "legacy_sources": self.legacy_sources,
            "legacy_lessons": self.legacy_lessons,
            "judged_at_floor": self.judged_at_floor,
        }

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.as_dict(), indent=2))

    @classmethod
    def load(cls, path: str | Path) -> Calibration:
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            raw = json.loads(p.read_text())
        except ValueError:
            return cls()
        return cls.from_dict(raw)

    @classmethod
    def from_dict(cls, raw: dict) -> Calibration:
        """Rebuild from :meth:`as_dict`. Older files predate some keys."""
        return cls(
            band_floors=raw.get("band_floors", {}),
            source_weights=raw.get("source_weights", {}),
            class_direction=raw.get("class_direction", {}),
            path_performance={
                k: _restate_stale_path(v)
                for k, v in (raw.get("path_performance") or {}).items()},
            model_error_abs=raw.get("model_error_abs"),
            adjustments=[Adjustment(**a) for a in raw.get("adjustments", [])],
            updated_at=raw.get("updated_at"),
            observations=int(raw.get("observations", 0)),
            refused_sources=raw.get("refused_sources", {}),
            # Absent in a file written before the field existed, and tolerated
            # when malformed: a reporting bucket is not worth refusing to boot
            # over, and `_restore_calibration` would answer a raise here by
            # discarding the whole stored calibration.
            legacy_sources=(raw["legacy_sources"]
                            if isinstance(raw.get("legacy_sources"), dict)
                            else {}),
            legacy_lessons=_count(raw.get("legacy_lessons")),
            # Absent in a file written before DRIVE-LOCK: "never judged". A mark that is not a valid record is
            # dropped and said, one line each: unknown is not a judgement, and a damaged mark must not refuse to boot.
            judged_at_floor=_restore_judged_at_floor(raw.get("judged_at_floor")),
        )


MEASURED_NET_SOURCES = frozenset({
    "ledger", "no_ledger", "partly_unledgered", "costs_unmeasured",
})
"""Every value :func:`calibrate` can write into a path's ``net_source``.

A persisted row carrying none of them was written before a path's net was
measured from the fill ledger, so its ``net_after_costs`` is the sum of
``outcome.realised_pnl``, which is the CONTRACT'S cumulative pool.
"""

STALE_PRECORRECTION = "stale_precorrection"
"""What a restored pre-ledger path row reports instead of a number."""


def _restate_stale_path(entry: dict) -> dict:
    """Refuse to republish a net that was computed before the ledger join.

    A ``Calibration`` is persisted inside ``lessons.json`` and restored
    verbatim by ``LearningLoop.load``, which runs in ``build()`` before
    anything settles. So correcting :func:`calibrate` was not enough: the row
    the corrected code would never write again is read straight back off disk
    and served until the next lesson resolves -- and in an ordinary session
    nothing resolves for the length of the holding window.

    MEASURED on the live store, read-only 2026-09-19. ``~/.trading-bot/
    lessons.json`` (written 2026-09-18T18:52:46Z) carries
    ``mean_reversion {n: 4, wins: 3, net_after_costs: 710.17}`` and **no**
    ``net_source`` key, against the ledger's four matching FIFO round trips at
    **$228.67**. Loading it into a `LearningLoop` restored all sixteen lessons
    and republished the 710.17 unchanged. ``/api/learning`` serves
    ``path_performance`` straight from that object, and the page's explanation
    is keyed off ``net_source`` -- absent, so no caveat was drawn -- while the
    colour class keyed off the number's sign, so the figure T2 exists to kill
    was rendered as a confident green $710.17.

    Unknown is not zero and it is certainly not 3.1x. The number is withdrawn,
    the reason travels with the row, and the discredited figure is kept under a
    name nothing renders so the contradiction between the two stores stays on
    the record rather than being quietly deleted.

    A ``positive`` verdict is demoted with it: ``calibrate`` requires
    ``net > 0`` before a path may act, so a verdict resting on a withdrawn net
    is a verdict resting on nothing. ``insufficient`` is left alone -- it is a
    statement about sample size, which the ledger has no bearing on.
    """
    if not isinstance(entry, dict):
        return entry
    out = dict(entry)
    if out.get("net_source") in MEASURED_NET_SOURCES:
        return out
    net = out.get("net_after_costs")
    if net is not None:
        # Kept, not deleted: two stores disagree, and the disagreement is the
        # finding. Nothing reads this key -- see the reader in index.html.
        out.setdefault("net_discredited", net)
    out["net_after_costs"] = None
    out["net_source"] = STALE_PRECORRECTION
    if out.get("verdict") == "positive":
        out["verdict"] = "unproven"
    return out


def _hit_rate(rows: list[Reflection]) -> float:
    if not rows:
        return 0.0
    return sum(1 for r in rows if r.outcome.was_right_directionally) / len(rows)


def _count(raw) -> int:
    """A stored non-negative count, or 0 for anything that is not one."""
    try:
        return max(int(raw), 0)
    except (TypeError, ValueError):
        return 0


def _restore_judged_at_floor(raw) -> dict[str, dict]:
    """The stored ``judged_at_floor``, keeping only the entries that are valid judged records (DRIVE-LOCK).

    Never raises: a section of the wrong type is empty, and each entry that is not a record
    (:func:`tbot.learning.earned.valid_judged_record`) is dropped with one warning that names the path.
    """
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        log.warning("judged_at_floor is a %s, not an object; no path is held by a judgement from it",
                    type(raw).__name__)
        return {}
    kept: dict[str, dict] = {}
    for path, entry in raw.items():
        record = valid_judged_record(entry)
        if record is None:
            log.warning("the judged record of %r is not a valid record and is dropped: that path is read as "
                        "never judged at the floor", path)
            continue
        kept[str(path)] = record
    return kept


def _predates(r: Reflection, legacy_before: dt.datetime | None) -> bool:
    """Whether this lesson was written before the cutoff.

    ``False`` for a lesson whose ``resolved_at`` carries no zone: a naive
    datetime is an error, not a default-to-UTC, so it cannot be placed before
    the cutoff and is NOT given the benefit of the doubt -- the alarm keeps it.
    Never raises on the comparison, so one malformed row cannot stop every
    other lesson being calibrated.
    """
    if legacy_before is None:
        return False
    at = r.resolved_at
    if at.tzinfo is None or at.utcoffset() is None:
        return False
    return at < legacy_before


def _split_refusals(filed: dict[str, list[Reflection]],
                    legacy_before: dt.datetime | None,
                    ) -> tuple[dict[str, int], dict[str, int], int]:
    """``(refused, legacy, legacy_lessons)`` for lessons filed under non-sources.

    ``filed`` maps each refused name to every usable lesson carrying it. A name
    is counted in ``refused`` over lessons resolved at or after
    ``legacy_before`` and in ``legacy`` over the earlier ones; with
    ``legacy_before=None`` every lesson is refused, exactly as before there was
    a partition. The name is never learned on either side -- this only decides
    which sentence reports it.

    ``legacy_lessons`` counts distinct lessons, not names: one lesson filed
    under five names is one lesson.
    """
    refused: dict[str, int] = {}
    legacy: dict[str, int] = {}
    legacy_ids: set[str] = set()
    for name, rows in filed.items():
        old = [r for r in rows if _predates(r, legacy_before)]
        live = len(rows) - len(old)
        if live:
            refused[name] = live
        if old:
            legacy[name] = len(old)
            legacy_ids.update(r.decision_id for r in old)
    return refused, legacy, len(legacy_ids)


def restate_refusals(cal: Calibration, reflections: list[Reflection],
                     legacy_before: dt.datetime | None) -> bool:
    """Re-partition a RESTORED calibration's refusal counts. ``True`` if changed.

    A stored calibration is put back verbatim at startup and served until the
    next lesson resolves, and a session in which nothing resolves is the
    ordinary case (so is the 19 to 21 Oct blackout). Without this a file the
    previous build wrote -- ``refused_sources`` holding history, no
    ``legacy_sources`` -- would keep raising the alarm after the fix was
    merged and restarted, which is the same defect with a new commit.

    Only names the stored calibration already refused are looked at, and only
    when the lessons visible now ACCOUNT FOR the stored count exactly (per
    name: visible usable lessons == stored refused + legacy). If they do not --
    a row that failed to parse is kept verbatim and not loaded, or the file
    and the calibration disagree -- the stored figures are left exactly as they
    were: missing data must never become a clean bill of health. A recalibration
    on the next resolved lesson then settles it from the whole record.

    Idempotent: the result is a pure function of the lessons and the cutoff,
    so a second start changes nothing.
    """
    names = set(cal.refused_sources) | set(cal.legacy_sources)
    if not names or legacy_before is None:
        return False
    usable = [r for r in reflections if r.usable_for_learning]
    filed = {n: [r for r in usable if n in r.sources] for n in names}
    for n in names:
        stored = cal.refused_sources.get(n, 0) + cal.legacy_sources.get(n, 0)
        if len(filed[n]) != stored:
            return False
    refused, legacy, lessons = _split_refusals(filed, legacy_before)
    if (refused, legacy, lessons) == (
            cal.refused_sources, cal.legacy_sources, cal.legacy_lessons):
        return False
    cal.refused_sources = refused
    cal.legacy_sources = legacy
    cal.legacy_lessons = lessons
    return True


def _independent(rows: list[Reflection]) -> list[Reflection]:
    """The non-overlapping subset of ``rows``, by HOLDING WINDOW.

    A path's ``n`` counted lots, not independent windows: ``entry = {"n":
    len(rows), ...}`` fed straight into a Wilson bound and, through
    :func:`tbot.learning.earned.earned_confidence`, into
    ``MIN_INDEPENDENT`` -- which ``tbot.learning.evidence`` documents as
    counting INDEPENDENT observations, the exact distinction CLAUDE.md names:
    "344 overlapping windows... were 15 independent ones." Concurrent lots
    held over one window -- five ``opening_drive`` lots opened 2026-09-21 and
    all settled together 2026-09-22T13:32:41 -- each counted separately toward
    the 30-observation floor and narrowed the interval as if they were five
    independent trials of the same coin, when they are one trial repeated
    five times over.

    This is the same interval-scheduling sweep as
    :func:`tbot.learning.shadow.independent_rows`, applied to the window a
    ``Reflection`` itself carries rather than to a ``PredictionRow``'s
    ``cycle_at``/``resolve_after``: ``outcome.holding_s`` is the REALISED hold
    -- ``loop.py``'s ``(ended_at - entry["at"]).total_seconds()`` -- and
    ``resolved_at`` is the instant the lesson was RESOLVED, so
    ``[resolved_at - holding_s, resolved_at)`` has the right LENGTH and is
    placed at the lesson's resolution time. Sort by end, keep a window only
    when it starts at or after the last KEPT window's end -- deterministic,
    because ``sorted`` is stable and the key is values, never the rows.

    **The window is not exact (LEARN-2, 21 Nov 2026).** An earlier version of
    this text called it the trade's own observed window and said it was exact,
    not assumed. That holds only for a lot still open at its horizon. A lot
    SOLD before the horizon (60 minutes after the entry, ``DEFAULT_HORIZON_MIN``
    in ``loop.py``) is resolved at the horizon, not at the sale, so its window
    sits up to 57 minutes after the hold it measures: a lot sold after 3
    minutes keeps a 3-minute window that ends at the horizon. The lesson's own
    ``entry["closed_at"]`` (kept in ``lessons.json``) is the instant of the
    sale, and nothing here reads it. Measured by the gap hunt on the live
    lessons on 20 Nov 2026 (read only, not repeated here): 11 of the 16 usable
    ``long_term`` lots were sold under the horizon; with each lesson's own
    window the same sweep gives 11 independent windows and 9 wins for
    ``long_term`` (9 and 7 as placed) and 30 for ``opening_drive`` (31 as
    placed).

    No count moves with this text. Whether to place the window from
    ``closed_at`` is the operator's decision: ``earned_confidence`` reads this
    ``n`` against ``MIN_INDEPENDENT`` (30), and ``opening_drive``'s earned
    confidence is 0.186 at 31 windows and 0.167 at 30. A count of 29 or fewer
    gives the prior 0.55 to a path that was never judged at the floor. It no
    longer does so for a path that WAS judged there and refused (DRIVE-LOCK,
    21 Nov 2026): the last record judged at the floor is kept
    (:attr:`Calibration.judged_at_floor`) and held, so a change that moves this
    count below 30 cannot return the drive to the prior. The same rule
    sets :func:`_independent_count` (the source, event-class and band floors).
    ``tests/test_the_independent_window_docstring_claimed_an_exact_window.py``
    pins today's counting.
    """
    ordered = sorted(
        rows,
        key=lambda r: (r.resolved_at,
                       r.resolved_at - dt.timedelta(seconds=r.outcome.holding_s)))
    kept: list[Reflection] = []
    frontier: dt.datetime | None = None
    for r in ordered:
        start = r.resolved_at - dt.timedelta(seconds=r.outcome.holding_s)
        if frontier is None or start >= frontier:
            kept.append(r)
            frontier = r.resolved_at
    return kept


def _independent_count(rows: list[Reflection]) -> int:
    """How many independent windows ``rows`` hold: the number a sample FLOOR reads.

    The source, event-class and band arms gate on this. It is
    ``len(_independent(...))`` over the lessons whose window can be placed in
    time, and nothing else -- the rule itself is still the one sweep above.

    A lesson with no place on the timeline -- a ``resolved_at`` that carries no
    zone, or a ``holding_s`` that cannot be turned into a window -- cannot be
    shown independent of anything, so it is not an observation here: unknown is
    not evidence. It is also kept out of the sweep because the sweep sorts by
    ``resolved_at`` and a naive datetime sorted against an aware one RAISES.
    These arms never read a timestamp and so never raised on one; counting
    windows must not let one malformed row stop every other lesson being
    calibrated (CLAUDE.md section 6: a cycle never raises). The lesson still
    counts in the arm's rate and reported sample, exactly as it did.
    """
    placed = []
    for r in rows:
        at = r.resolved_at
        if at.tzinfo is None or at.utcoffset() is None:
            continue
        try:
            at - dt.timedelta(seconds=r.outcome.holding_s)
        except (TypeError, ValueError, OverflowError):
            continue
        placed.append(r)
    return len(_independent(placed))


GRADED = "graded"
SET_ASIDE_SIMULATED = "set_aside_simulated"
SET_ASIDE_SPLIT_VENUE = "set_aside_split_venue"
SET_ASIDE_NO_FILLS = "set_aside_no_fills"
SET_ASIDE_UNASKED = "set_aside_unasked"

SET_ASIDE_BUCKETS = (SET_ASIDE_SIMULATED, SET_ASIDE_SPLIT_VENUE,
                     SET_ASIDE_NO_FILLS, SET_ASIDE_UNASKED)
"""Every reason a usable lesson can fail to reach a path's measurement.

One counter said all of this at once, and the two halves it merged are the
exact decision an operator is being asked to make. MEASURED on the live
record 2026-09-20, `opening_drive`: ``set_aside_untiered: 4`` -- which is one
2026-09-14 round trip the ledger tiers `simulated` and correctly excludes
FOREVER, beside three 2026-09-09/10/11 lessons with no round trip in the
ledger at all, which are the only ones anybody could ever supply. Reported as
a single 4, they are indistinguishable, and "how much of this is recoverable"
has no answer in the record.

They are never summed into a verdict. Each is a different claim:

``set_aside_simulated``
    A venue that was its own counterparty. Tiers are never blended, so this is
    correctly excluded and nothing can change it.
``set_aside_split_venue``
    The ledger has the round trip and it cannot yield one real venue -- halves
    at two venues (`RoundTrip.venue` renders `"a->b"`, which is not a venue
    name), or a trip whose venue the ledger never recorded either. Evidence
    about neither venue; correctly excluded.
``set_aside_no_fills``
    The ledger has NO round trip for this decision. **This is the only bucket
    an operator can act on**, by supplying the missing fills.
``set_aside_unasked``
    There was no ledger to ask. Unknown is not zero and it is not
    ``no_fills`` either: nobody looked.
"""


def _classify(r: Reflection, *, venue_of: dict[str, str] | None,
              ledger_tier_of: dict[str, str] | None) -> tuple[str, bool, bool]:
    """``(bucket, recovered, disagreed)`` for one lesson. No counting.

    Split out so the measurement and :meth:`tbot.learning.loop.LearningLoop.
    _correction_key` decide what is evidence by running the SAME code. They
    did not: the key digested every usable lesson filed under the path while
    the measurement graded only the venue-tiered subset, so on the live record
    ``opening_drive``'s key covered 12 decision ids against a measurement of
    n=8 -- and the 4 extras were precisely the ids the measurement excludes.
    A key that moves on data that did not enter the measurement cannot tell a
    replay from a new measurement, which is the one property a key is for.
    """
    venue = (getattr(r, "venue", None) or "").strip().lower()
    ledger_venue = ((venue_of or {}).get(r.decision_id) or "").strip().lower()
    recovered = disagreed = False
    if venue and ledger_venue and venue != ledger_venue:
        disagreed = True
        log.warning("decision %s is filed at %r in the lesson log and %r "
                    "in the fill ledger; the lesson is kept and the "
                    "disagreement is recorded", r.decision_id, venue,
                    ledger_venue)
    elif not venue and ledger_venue:
        venue = ledger_venue
        recovered = True
    if venue and venue not in SIMULATED_VENUES:
        return GRADED, recovered, disagreed
    if venue:                                   # the lesson itself says sim
        return SET_ASIDE_SIMULATED, recovered, disagreed
    # No venue at either store. WHY is a different question in each case, and
    # merging them is what hid the one an operator could fix.
    if ledger_tier_of is None:
        return SET_ASIDE_UNASKED, recovered, disagreed
    tier = ledger_tier_of.get(r.decision_id)
    if tier is None:
        return SET_ASIDE_NO_FILLS, recovered, disagreed
    if tier == SIMULATED:
        return SET_ASIDE_SIMULATED, recovered, disagreed
    return SET_ASIDE_SPLIT_VENUE, recovered, disagreed


def tier_by_path(usable: list[Reflection], *,
                 venue_of: dict[str, str] | None = None,
                 ledger_tier_of: dict[str, str] | None = None,
                 ) -> dict[str, dict]:
    """Per evidence path: what it grades, and what it set aside and why.

    **Per path, not global.** Every one of these counters used to be totalled
    across all usable lessons and then stamped into EVERY path's entry.
    MEASURED on the live record 2026-09-20: `mean_reversion` recovered nothing
    -- all five recoveries were `opening_drive` -- and its stored row read
    ``venue_recovered: 5``. A reader asking "was this path's sample recovered
    from the ledger or recorded in its own lessons?" got 5 where the answer
    is 0. A per-path-looking provenance field that is false for that path is
    invented data, and provenance travels with the result it describes or it
    describes nothing.
    """
    return _tier(_classified(usable, venue_of=venue_of,
                             ledger_tier_of=ledger_tier_of))


def _classified(usable: list[Reflection], *,
                venue_of: dict[str, str] | None,
                ledger_tier_of: dict[str, str] | None,
                ) -> list[tuple[Reflection, str, bool, bool]]:
    """Every lesson with its :func:`_classify` verdict, classified ONCE.

    Once, because `_classify` logs every venue disagreement, and because the
    path record and the calibrator's other arms must read one verdict per
    lesson rather than two computations that could drift.
    """
    return [(r, *_classify(r, venue_of=venue_of, ledger_tier_of=ledger_tier_of))
            for r in usable]


def _tier(classified: list[tuple[Reflection, str, bool, bool]]
          ) -> dict[str, dict]:
    """:func:`tier_by_path` over lessons already classified."""
    out: dict[str, dict] = {}
    for r, bucket, recovered, disagreed in classified:
        d = out.setdefault(r.carried_by, {
            GRADED: [], "venue_recovered": 0, "venue_disagreed": 0,
            **{b: 0 for b in SET_ASIDE_BUCKETS}})
        d["venue_recovered"] += int(recovered)
        d["venue_disagreed"] += int(disagreed)
        if bucket == GRADED:
            d[GRADED].append(r)
        else:
            d[bucket] += 1
    return out


def graded_for_path(usable: list[Reflection], path: str, *,
                    venue_of: dict[str, str] | None = None,
                    ledger_tier_of: dict[str, str] | None = None,
                    ) -> list[Reflection]:
    """Exactly the lessons :func:`grade_paths` measures for ``path``.

    The one definition of "this path's evidence", so a natural key digests the
    evidence and not a superset of it.
    """
    return tier_by_path(usable, venue_of=venue_of,
                        ledger_tier_of=ledger_tier_of
                        ).get(path, {}).get(GRADED, [])


def grade_paths(usable: list[Reflection], *,
                round_trip_net: dict[str, float] | None = None,
                venue_of: dict[str, str] | None = None,
                ledger_tier_of: dict[str, str] | None = None,
                exit_reason_of: dict[str, str] | None = None,
                ) -> dict[str, dict]:
    """How each evidence path is actually doing, one tier only.

    Grouped by the route that produced the belief, not by anything inferred
    afterwards, and reported with a Wilson lower bound rather than a raw rate:
    7 wins from 10 and 700 from 1000 are the same rate and not the same
    evidence.

    **One tier, not two.** Outcomes from a venue that was its own counterparty
    are excluded, because averaging them with real fills is how a strategy
    reports twice the record it has. Measured 2026-09-17: the drive read 2 wins
    from 6, and BOTH wins were 09-10 and 09-11, before the Webull cutover -- at
    the real venue it was 0 from 3.

    ``venue_of`` is ``{decision_id: venue}`` read from the FILL LEDGER, and it
    is what stops "unknown" being permanent. A lesson with no recorded venue is
    still never assumed live -- but a lesson whose venue was never written to
    `lessons.json` is not a trade nobody can tier; it is a trade the ledger
    tiered all along, and refusing to look there discards real evidence under
    the name of caution.

    ``ledger_tier_of`` is ``{decision_id: tier}`` for every round trip the
    ledger holds, and it is what tells the two kinds of set-aside apart. It
    never admits anything: a decision it tiers `simulated` is excluded exactly
    as before. It only records WHY, which is the difference between "correctly
    excluded forever" and "nobody has supplied these fills yet" -- and only
    the second is something an operator can act on.

    MEASURED on the live store, read-only 2026-09-20. Thirteen FIFO round trips
    join to thirteen resolved lessons. Six carried ``venue=None`` because they
    were written before `Reflection.venue` existed, so the filter set all six
    aside and **7 of 13** reached a path's record. Of the six:

        1  correctly excluded -- 2026-09-14, tier `simulated`, the venue was
           its own counterparty and tiers are never blended
        5  silently dropped  -- tier `recorded`, venue `webull` in the ledger,
           unknown only in the lesson file

    With the ledger consulted, ``opening_drive`` goes **n=3 -> n=8** and 12 of
    13 round trips reach the learner. Nothing is invented: the venue comes from
    the ledger row, which is the authoritative record of what executed where.

    **Every count on an entry is that path's own.** They were totalled across
    the whole calibration and stamped into each path, which made them read as
    per-path provenance while being nothing of the kind. MEASURED on the live
    record, before the fix: `mean_reversion` recovered **0** of its four
    lessons from the ledger -- all five recoveries were `opening_drive` -- and
    its row published ``venue_recovered: 5``.

    The set-aside total is split by reason, because one number merged the only
    bucket anybody can act on with three they cannot. On the live record
    `opening_drive`'s four are **one** 2026-09-14 trip the ledger tiers
    `simulated` -- correctly excluded forever -- and **three** 2026-09-09/10/11
    lessons with no round trip in the ledger at all, which is the whole of what
    an operator could supply. See :data:`SET_ASIDE_BUCKETS`.

    Only a round trip whose two halves executed at the SAME real venue is
    recovered -- see :meth:`tbot.learning.loop.LearningLoop.recorded_venues`.
    A trip split across two venues is not evidence about either one and stays
    unknown.

    Where the lesson and the ledger BOTH name a venue and disagree, the lesson
    is kept and the disagreement is counted into ``venue_disagreed`` and
    logged, rather than silently resolved: two stores contradicting each other
    about where money was executed is a finding, not a merge conflict.
    """
    # A lesson with NO venue at either store is excluded rather than assumed
    # live: unknown is not the favourable value, and every lesson written
    # before `Reflection.venue` existed carries None. What was set aside
    # travels with the result -- per path and split by REASON -- so a path is
    # never silently graded on a sample smaller than it appears, and the one
    # bucket an operator can do anything about is not merged into three they
    # cannot.
    return _grade(tier_by_path(usable, venue_of=venue_of,
                               ledger_tier_of=ledger_tier_of),
                  round_trip_net=round_trip_net, exit_reason_of=exit_reason_of)


DROPPED_KEYS = ("lessons", "impaired", "impaired_net")
"""The keys :func:`annotate_dropped` adds to a ``path_performance`` row (LEARN-1)."""

MANUAL_EXIT_REASON = "operator_manual"
"""The ``meta.reason`` the exit order of a lot the operator closed with the Sell button carries.
Spelled out here, not imported from ``tbot.risk.exits`` (``ExitReason.OPERATOR_MANUAL``): the
learner does not import the exit ladder. ``tests/test_a_manual_sell_was_pooled_with_the_strategys_
own_exit.py`` fails the build if the two words differ."""

MANUAL_KEYS = ("manual", "manual_net", "exit_unknown")
"""The keys :func:`_grade` puts on a ``path_performance`` row for the exit cause (LEARN-4):
``manual`` (graded lots closed by a manual Sell), ``manual_net`` (what those lots made, from the
ledger) and ``exit_unknown`` (graded lots whose exit cause the ledger does not carry, so
``manual`` is a lower bound while it is above zero). All three are ``None`` when no exit causes
were supplied: unknown is not zero."""


def _manual_counts(rows: list[Reflection], exit_reason_of: dict[str, str] | None,
                   round_trip_net: dict[str, float] | None
                   ) -> tuple[int | None, float | None, int | None]:
    """``(manual, manual_net, exit_unknown)`` over the lots a path row grades (LEARN-4).

    Counted in lots, the unit of the row's ``lots`` (not of its independent-window ``n``). A
    decision that several lots closed carries its LAST lot's exit reason (``LearningLoop.
    exit_reasons``), so ``manual`` is a lower bound on those; a one-lot decision is exact. Record
    only: nothing here changes which lesson is graded. ``manual_net`` is ``None`` when any manual
    lot has no round trip in the ledger (a partial sum looks like a measurement of the whole), and
    ``0.0`` when no lot is manual."""
    if exit_reason_of is None:
        return None, None, None
    manual_lots = [r for r in rows if exit_reason_of.get(r.decision_id) == MANUAL_EXIT_REASON]
    unknown = sum(1 for r in rows if not exit_reason_of.get(r.decision_id))
    if not manual_lots:
        return 0, 0.0, unknown
    if round_trip_net is None or any(r.decision_id not in round_trip_net for r in manual_lots):
        return len(manual_lots), None, unknown
    return (len(manual_lots), round(sum(round_trip_net[r.decision_id] for r in manual_lots), 2),
            unknown)


def annotate_dropped(entries: dict[str, dict], resolved: list[Reflection], *,
                     round_trip_net: dict[str, float] | None) -> None:
    """Say, on each path's row, how many of its lessons were dropped as degraded (LEARN-1).

    ``resolved`` is EVERY resolved lesson, not the usable ones: :func:`grade_paths` is handed only
    the usable lessons and cannot count what it never saw, so the two production callers
    (:func:`calibrate`, and ``LearningLoop.restate_path_performance``) add this afterwards from the
    full list, and both must, or the record at rest and the live one disagree and every boot
    "restates" a row to itself. In place. Keys added to each row that exists:

    ``lessons``
        every resolved lesson of the path (``carried_by``), whatever happened to it: provisional
        marks of positions still open and lessons of other venue tiers are in it too. So the number
        of lessons USED is ``lots`` (with the set-aside counts), never ``lessons - impaired``; the
        two agree on a row only when nothing else was left out.
    ``impaired``
        how many of them were taken while the system was degraded and so are not used
        (:attr:`Reflection.impaired`; CLAUDE.md section 5: an outage is not a market condition).
        A lesson that is only provisional is not counted here.
    ``impaired_net``
        what those lessons made, summed from the fill ledger; ``None`` when there is no ledger or
        any of them has no round trip in it (unknown is not zero, and a partial sum looks like a
        measurement of the whole). ``0.0`` when nothing was dropped.

    Record only: nothing here changes which lesson is graded, learned from or counted in ``n``,
    ``wins`` or ``lots``. A path whose every lesson was dropped has no graded evidence and so no
    row to carry the count (``_grade`` skips it, as it always did).
    """
    by_path: dict[str, list[Reflection]] = {}
    for r in resolved:
        by_path.setdefault(r.carried_by, []).append(r)
    for path, entry in entries.items():
        lessons = by_path.get(path, [])
        dropped = [r for r in lessons if r.impaired]
        if not dropped:
            net: float | None = 0.0
        elif round_trip_net is None or any(r.decision_id not in round_trip_net for r in dropped):
            net = None
        else:
            net = round(sum(round_trip_net[r.decision_id] for r in dropped), 2)
        entry["lessons"] = len(lessons)
        entry["impaired"] = len(dropped)
        entry["impaired_net"] = net


def _grade(tiered: dict[str, dict], *,
           round_trip_net: dict[str, float] | None,
           exit_reason_of: dict[str, str] | None = None) -> dict[str, dict]:
    """:func:`grade_paths` over a tiering already made, so one is made once."""
    from tbot.research.metrics import wilson_interval

    out: dict[str, dict] = {}
    for path, bucket in tiered.items():
        rows = bucket[GRADED]
        if not rows:
            # No graded evidence is not a path record. It is reported through
            # the set-aside counters of the paths that do have one, and
            # through `restate_path_performance`'s dropped list.
            continue
        # `n` and `wins` grade the INDEPENDENT subset, not every lot. Five
        # concurrent `opening_drive` lots held over one 2026-09-21/22 window
        # are one trial of the strategy repeated five times, not five trials
        # -- counting all five inflated `n` toward the 30-observation floor
        # and narrowed the Wilson bound as if they disagreed with chance five
        # times over instead of once. See :func:`_independent`. `lots` keeps
        # the raw count: provenance travels with the result, and how many
        # lots a window was held over is itself evidence for an operator
        # deciding whether to supply more fills.
        indep = _independent(rows)
        wins = sum(1 for r in indep if r.outcome.was_right_directionally)
        # Costs are None when they were not measured, and a None must not be
        # read as a zero: "this trade cost nothing" and "nobody measured what
        # this trade cost" are opposite claims, and only one of them is ever
        # true. A path whose costs are incomplete reports its net as unknown.
        # `priced` requires BOTH costs to have been measured.
        priced = [r for r in rows if r.outcome.friction is not None
                  and r.outcome.fees is not None]
        # The money itself comes from the LEDGER, not from
        # `outcome.realised_pnl`. That field is the CONTRACT'S cumulative pool,
        # so three lots of one contract each booked the position's whole run:
        # measured 2026-09-18, `mean_reversion` reported $710.17 where the
        # ledger's four matching round trips total $228.67. Summing
        # `realised_pnl - fees` here was the second place that 3.1x error was
        # published, and this one gates whether a path may act.
        joined = ([round_trip_net[r.decision_id] for r in priced
                   if r.decision_id in round_trip_net]
                  if round_trip_net is not None else [])
        if round_trip_net is None:
            net, net_source = None, "no_ledger"
        elif len(priced) != len(rows):
            net, net_source = None, "costs_unmeasured"
        elif len(joined) != len(rows):
            # Unknown is not zero, and a partial sum is worse than unknown: it
            # looks like a measurement of the whole path.
            net, net_source = None, "partly_unledgered"
        else:
            net, net_source = round(sum(joined), 2), "ledger"
        set_aside = {b: bucket[b] for b in SET_ASIDE_BUCKETS}
        manual, manual_net, exit_unknown = _manual_counts(rows, exit_reason_of, round_trip_net)
        entry = {"n": len(indep), "wins": wins, "lots": len(rows),
                 # LEARN-4: how many of the graded lots a manual Sell closed (record only).
                 "manual": manual, "manual_net": manual_net, "exit_unknown": exit_unknown,
                 "net_after_costs": net,
                 "net_source": net_source, "ledgered": len(joined),
                 "priced": len(priced),
                 # THIS path's provenance, never the calibration's. How many
                 # of its lessons were tiered from the ledger rather than from
                 # their own record, so a reader can tell a path graded on
                 # what was written from one graded on what was recovered --
                 # and how many never reached it at all, split by whether
                 # anybody could ever change that.
                 "venue_recovered": bucket["venue_recovered"],
                 "venue_disagreed": bucket["venue_disagreed"],
                 "set_aside": sum(set_aside.values()),
                 **set_aside}
        if len(indep) < MIN_PATH_SAMPLE:
            entry["verdict"] = "insufficient"
            entry["needs"] = MIN_PATH_SAMPLE - len(indep)
        else:
            lo, hi = wilson_interval(wins, len(indep))
            # "positive" requires beating chance *and* being net positive after
            # costs. A path that is right more often than not and still loses
            # money to friction has not earned anything, and on this universe
            # -- $15-46 a round trip -- that is the common case.
            entry.update(win_rate=round(wins / len(indep), 4),
                         ci_low=round(lo, 4), ci_high=round(hi, 4),
                         verdict=("unproven" if net is None
                                  else "positive" if lo > 0.5 and net > 0
                                  else "unproven"))
        out[path] = entry
    return out


def calibrate(
    reflections: list[Reflection],
    *,
    prior_band_floors: dict[str, float],
    prior_source_weights: dict[str, float],
    prior_class_direction: dict[str, str],
    now: dt.datetime,
    fill_errors: list[float] | None = None,
    confidence_of: dict[str, float] | None = None,
    round_trip_net: dict[str, float] | None = None,
    venue_of: dict[str, str] | None = None,
    ledger_tier_of: dict[str, str] | None = None,
    legacy_before: dt.datetime | None = None,
    exit_reason_of: dict[str, str] | None = None,
) -> Calibration:
    """Derive learned values from resolved outcomes.

    ``confidence_of`` maps a decision id to the confidence it was taken at, so
    outcomes can be grouped by band. Without it, band calibration is skipped
    rather than guessed.

    ``round_trip_net`` maps a decision id to what that ROUND TRIP actually made,
    net of its own fees, read from the fill ledger. It exists because
    ``Outcome.realised_pnl`` does not answer that question: it is read off
    ``Position.realised``, one pool for the whole *contract*, so several lots of
    one contract bought before any is sold each settle to the position's entire
    figure. Measured on the live store 2026-09-18,
    ``calibration.json`` recorded ``mean_reversion.net_after_costs = 710.17``
    against the ledger's **$228.67** -- 3.1x, and in the loosening direction,
    because ``calibrate`` requires ``net > 0`` before a path may earn its
    confidence. Only ``MIN_PATH_SAMPLE = 30`` against n=4 was holding it back.

    Without it a path's net is reported as ``None``, never as the inflated
    figure and never as zero: "this path made nothing" and "nobody could
    establish what this path made" are opposite claims. ``net_source`` on each
    entry says which of the three it is, so a reader never has to infer it from
    the shape of the number.

    **Where the ``None`` is actually made safe**, corrected. An earlier version
    of this paragraph said "``earned_confidence`` already refuses to act on
    ``None``". It does not, and cannot: it never reads ``net_after_costs`` --
    only ``n`` and ``wins``. MEASURED, same record at n=40 wins=30: +$500,
    ``None`` and -$900 all return the identical
    ``Earned(confidence=0.5981, adapted=True)``. The refusal is the verdict
    branch inside :func:`grade_paths` -- ``"unproven" if net is None`` -- and
    the money gate on the acting path is ``earned_confidence``'s
    ``break_even`` argument, the per-contract hit rate at which a trade stops
    losing money after costs. A ``None`` net loosens nothing; the stated
    reason was wrong.

    ``venue_of`` maps a decision id to the venue the FILL LEDGER recorded for
    that round trip, and it decides how much of the evidence reaches the
    learner at all. Measured live 2026-09-20: without it, 6 of 13 round trips
    were set aside as untiered and only 7 reached a path's record; with it,
    12 do. See :func:`grade_paths` for the breakdown of which six and why one
    of them stays out.

    ``exit_reason_of`` maps a decision id to the ``meta.reason`` of the order that closed it, read
    from the same ledger join (``LearningLoop.exit_reasons``). It only feeds the record-only
    ``manual`` counters of each path row (LEARN-4); ``None`` leaves them ``None``.

    ``legacy_before`` is the instant the source WRITER was fixed
    (:data:`SOURCE_WRITER_FIXED_AT`; the one production caller passes it). A
    lesson that carries a name which is not a source is reported in
    ``refused_sources`` only if it resolved at or after it; an earlier one is
    history, reported in ``legacy_sources``. Without it the refusal counted all
    28 lessons the old writer had filed, so the alarm could never clear and a
    regression of the writer would have hidden in the same noise. It decides
    only WHICH sentence reports a name: the name is never learned either way,
    and ``None`` (the default) refuses every unknown name exactly as before.
    Must be timezone-aware -- a naive instant is an error, not UTC.
    """
    if legacy_before is not None and legacy_before.utcoffset() is None:
        raise ValueError(
            "legacy_before must be timezone-aware; a naive datetime is an "
            "error, not a default-to-UTC")
    usable = [r for r in reflections if r.usable_for_learning]
    cal = Calibration(
        band_floors=dict(prior_band_floors),
        source_weights=dict(prior_source_weights),
        class_direction=dict(prior_class_direction),
        observations=len(usable),
        updated_at=now.isoformat(),
    )
    adjustments: list[Adjustment] = []

    # --- how each evidence path is actually doing --------------------------
    # `SIMULATED_VENUES` is imported from `storage.ledger_join` rather than
    # spelled out here: the same set was also a local in `web.api` holding only
    # {"simulator"}, so the panel and the calibrator could disagree about
    # whether a `paper_sim` fill was real. One definition, and the wider of the
    # two. The grading itself is :func:`grade_paths`, which lives outside this
    # function because the record AT REST needs exactly the same measurement --
    # see `LearningLoop.restate_path_performance`. One definition there too.
    classified = _classified(usable, venue_of=venue_of,
                             ledger_tier_of=ledger_tier_of)
    graded_paths = _grade(_tier(classified), round_trip_net=round_trip_net,
                          exit_reason_of=exit_reason_of)
    # LEARN-1: say how many lessons the usable filter dropped, per path. Record only.
    annotate_dropped(graded_paths, reflections, round_trip_net=round_trip_net)
    cal.path_performance.update(graded_paths)

    # The source, class and band arms read the SAME tiering. They looped over
    # `usable`, so the tiering above bound one arm of four: MEASURED, 30
    # simulator losers gave `path_performance == {}` beside "band:strong:
    # raised from 0.90 to 0.95 on 30 observations", turned `is_learning` True,
    # and would have moved a live source weight through
    # `set_learned_reliability` had a source name matched. Tiers are never
    # blended, in any arm.
    #
    # Every tier the lesson or the ledger ESTABLISHES as not-live is withheld:
    # the simulator, a split-venue round trip, and a decision the ledger was
    # asked about and holds no fills for. `set_aside_unasked` -- no venue on
    # the lesson and no ledger passed at all -- is still learned from here,
    # as it was, and that is a stated residual rather than a judgement that
    # it is live: with NO ledger at all (a direct caller, including this
    # module's own tests) "nobody looked" is simply unknown, on the same
    # convention as every other unknown in this system, and unknown is
    # withheld from nothing further here.
    #
    # A cycle whose ledger read FAILED -- a connection existed and reading it
    # raised or came back unavailable -- is a different claim: a degraded
    # period (CLAUDE.md Section 5), not an ordinary absence of a ledger, and
    # withholding this bucket would not be enough to fix it by itself: every
    # OTHER lesson already resolved this cycle would still be handed to
    # `calibrate` untiered too, on a ledger question this function cannot
    # tell apart from "no ledger was ever configured". That distinction can
    # only be made by whoever held the connection before calling in here.
    # G-L1: `LearningLoop.recalibrate`, the one production caller, makes it
    # -- when its own ledger read fails, it skips this call entirely and
    # returns the prior cycle's `Calibration` unchanged, so no lesson from a
    # failed-read cycle reaches `learns_from` at all. See its docstring.
    learns_from = (GRADED, SET_ASIDE_UNASKED)
    learnable = {id(r) for r, bucket, _, _ in classified
                 if bucket in learns_from}
    learning = [r for r in usable if id(r) in learnable]

    # --- source reliability, from whether a source's news preceded a move -----
    # Every lesson filed under a name that is not a source, by name. Split into
    # the live alarm and the legacy history only at the end -- see
    # `_split_refusals` -- so the refusal itself stays one decision.
    refused_filed: dict[str, list[Reflection]] = {}
    by_source: dict[str, list[Reflection]] = {}
    # Over every usable lesson: a refusal is a diagnostic about the WRITER, and
    # a factor name filed as a source is a defect whatever venue executed it.
    for r in usable:
        for s in r.sources:
            by_source.setdefault(s, []).append(r)
    for source, filed in by_source.items():
        if source not in prior_source_weights:
            # A name with no prior is not a source, and a weight learned for one
            # is not a measurement of anything.
            #
            # What this catches, measured against HEAD: the live writer passes
            # the five confidence-factor NAMES as a reflection's sources --
            # ('chart','data','flow','news','precedent') for a desk trade,
            # ('opening_drive',) for a drive trade -- so every news-path
            # reflection ever written carries the same constant tuple and the
            # feed that carried the headline is nowhere in the record. This loop
            # then read `prior_source_weights.get("flow", 0.30)`, moved a third
            # of the way toward the measured hit rate, and wrote "source:flow:
            # raised from 0.30 to 0.42 on 34 observations, hit rate 65%".
            # `set_learned_reliability` installed all five, `calibration.json`
            # recorded five learned adjustments, and the dashboard showed the
            # bot learning about its sources. Not one of the five named a
            # source, and reuters_business sat at its untested 0.80 throughout.
            #
            # The default was the whole mechanism: 0.30 made a name that had
            # never been heard of indistinguishable from a real but poorly
            # regarded outlet, so the defect produced a plausible number instead
            # of an error. Refusing here makes it visible on the first cycle.
            # It cannot suppress a real source: the live caller passes
            # `dict(SOURCE_RELIABILITY)`, all 31 of them.
            refused_filed[source] = filed
            continue
        rows = [r for r in filed if id(r) in learnable]
        # The floor is over INDEPENDENT windows, not lots. Thirty lots opened
        # separately and settled together are one observation of this source,
        # and `len(rows)` cleared the floor on that one: the path arm above
        # reported such a record `insufficient` while this arm moved a live
        # weight on it. CLAUDE.md section 5: nothing adapts below its floor.
        # Only the GATE counts windows. The rate and the `sample` an
        # adjustment reports are still over `rows`, exactly as they were.
        if _independent_count(rows) < MIN_SOURCE_SAMPLE:
            continue
        prior = prior_source_weights[source]
        rate = _hit_rate(rows)
        # Move a third of the way toward the evidence. A full jump would let one
        # unusual month erase a reputation built over years.
        learned = round(prior + (rate - prior) / 3.0, 3)
        learned = min(max(learned, 0.05), 1.0)
        if abs(learned - prior) >= 0.02:
            cal.source_weights[source] = learned
            adjustments.append(Adjustment(
                key=f"source:{source}", prior=prior, learned=learned,
                sample=len(rows), hit_rate=rate,
                reason="measured how often this source's news preceded a move",
            ))

    # --- event-class direction, where the record contradicts the prior --------
    by_class: dict[str, list[Reflection]] = {}
    for r in learning:
        by_class.setdefault(r.event_class, []).append(r)
    for cls, rows in by_class.items():
        # Independent windows, not lots: see the source arm above.
        if _independent_count(rows) < MIN_CLASS_SAMPLE:
            continue
        rate = _hit_rate(rows)
        prior_dir = prior_class_direction.get(cls)
        if prior_dir in ("up", "down") and rate < 0.40:
            # The prior was wrong often enough that asserting it is worse than
            # asserting nothing.
            cal.class_direction[cls] = "unclear"
            adjustments.append(Adjustment(
                key=f"class:{cls}", prior=1.0, learned=0.0, sample=len(rows),
                hit_rate=rate,
                reason=f"prior direction '{prior_dir}' was right only {rate:.0%} of the time",
            ))

    # --- confidence bands, from hit rate by band -----------------------------
    if confidence_of:
        buckets: dict[str, list[Reflection]] = {}
        for r in learning:
            conf = confidence_of.get(r.decision_id)
            if conf is None:
                continue
            band = _band_name(conf, prior_band_floors)
            buckets.setdefault(band, []).append(r)
        for band, rows in buckets.items():
            # Independent windows, not lots: see the source arm above. A band
            # floor reaches the dashboard reading and the promotion hash, and
            # a lucky window of winners LOWERS it.
            if _independent_count(rows) < MIN_BAND_SAMPLE:
                continue
            rate = _hit_rate(rows)
            prior = prior_band_floors.get(band)
            if prior is None:
                continue
            # A band that acts should be right more often than not. If it is not,
            # demand more confidence before entering it.
            if rate < 0.50:
                learned = round(min(prior + 0.05, 0.95), 3)
            elif rate > 0.65:
                learned = round(max(prior - 0.03, 0.05), 3)
            else:
                continue
            if abs(learned - prior) >= 0.01:
                cal.band_floors[band] = learned
                adjustments.append(Adjustment(
                    key=f"band:{band}", prior=prior, learned=learned,
                    sample=len(rows), hit_rate=rate,
                    reason="threshold moved to match the band's measured hit rate",
                ))

    # --- model pricing error, from realised fills ----------------------------
    if fill_errors and len(fill_errors) >= MIN_FILL_SAMPLE:
        errs = sorted(abs(e) for e in fill_errors)
        p75 = errs[int(len(errs) * 0.75)]
        cal.model_error_abs = round(p75, 3)
        adjustments.append(Adjustment(
            key="repricer:model_error_abs", prior=0.20, learned=round(p75, 3),
            sample=len(errs),
            reason="75th percentile of realised fill against the repriced estimate",
        ))

    # Which sentence reports a refused name is the only thing the cutoff
    # decides. The name was refused above and never reached a weight.
    cal.refused_sources, cal.legacy_sources, cal.legacy_lessons = \
        _split_refusals(refused_filed, legacy_before)
    cal.adjustments = adjustments
    return cal


def _band_name(confidence: float, floors: dict[str, float]) -> str:
    best, best_floor = "none", -1.0
    for name, floor in floors.items():
        if confidence >= floor > best_floor:
            best, best_floor = name, floor
    return best
