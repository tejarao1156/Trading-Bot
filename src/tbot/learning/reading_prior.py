"""A per-tag, refute-only prior over the HOLD-HORIZON reading record (J5.4).

This is the reader for `signal_reading_hold` (built by the L1 group, table
DDL in `docs/audit/DESIGN-learning-speedup-2026-09-27.md` section 4.1). That
table grades each signal-desk reading at the hold it would actually have
been carried for -- the same horizon `learning.shadow.hold_hours` measures --
starting from the NEXT cycle's fresh, same-source, real-time spot and ending
where the exit ladder would have sold, never past the session's flatten.

**Why this cannot be the same module as `learned_rate.py`.** That module
reads `signal_reading`, a five-minute grade. Section 3 of the design works
the arithmetic: even a *perfect* five-minute call is right only about 56.5%
of the time two hours later, against a 65.6-71.3% break-even on the contracts
this bot actually buys. A five-minute rate can neither admit a strategy nor
retire one. Only a rate measured AT the hold horizon is in the gate's own
unit, and that is what this module reads.

**A bounded study, not a rolling window re-tested every session.** Re-testing
the same growing sample every day and acting on the first crossing is the
"twelve rules tried" error spread across sessions instead of across tags
(`tbot.learning.evidence`'s own docstring names the family). So this runs as
twelve SCHEDULED looks, five sessions apart, `k` = (parent claims) x (looks) =
5 x 12 = 60 today, and a status may change only when two consecutive looks
agree AND the verdict survives removing any one session.

**What it may do.** Refute a signal-desk tag's own hold-horizon claim -- never
admit one, never raise a score, size or limit, and never count toward a
promotion floor. `PriorVerdict` carries no field any of those could be read
from; that is structural, the same enforcement the model boundary uses.

**The drift-removed base.** A falling week makes every short call look like
skill (`tbot.learning.evidence`'s own history names this exact mistake). The
base this study compares against is the mean, over the tag's own counted
readings, of each reading's own SESSION's realised up/down split, ON THE
SAME `spot_source` AS THAT READING -- reading-weighted, not session-weighted,
because the statistic under test is wins/n and under the null each reading
wins with probability equal to its own session's, same-source split.
Weighting by session instead would compare a reading-weighted numerator
against a differently-weighted base, and on a day the tag fires often that
manufactures an edge out of nothing but trend-following. Pooling across
`spot_source` within one session would do the same kind of damage a
different way: CLAUDE.md's own precedent is two providers disagreeing on one
day's volume by a factor of three, and this system chooses its real-time
source by measured quality every cycle (F17), so a mid-session failover is
an expected event, not an edge case -- see
``test_a_source_switch_mid_session_pooled_two_disagreeing_bases_into_one``.

**A parent and its mirror are one claim.** `momentum` and `momentum_inverted`
grade the exact same cycle's move with opposite called directions, so a
`correct` on one is always the opposite of a `correct` on the other -- pooling
their rows would produce a rate that is identically 50% no matter what the
tag actually does. This module tests the PARENT's own rows only; a caller
asking about the mirror's status gets the parent's verdict reflected
(refuted <-> supported), through :func:`latest_verdict`, never a second,
redundant test. That is also why the mirror is never passed to
:func:`evaluate`, which refuses an ``_inverted`` name outright.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass, fields, replace

from tbot.learning.earned import MIN_INDEPENDENT
from tbot.learning.evidence import _wilson_lower, _z_for
from tbot.learning.learned_rate import TAG_ELIGIBILITY_KEY as ARMING_KEY
from tbot.learning.shadow import independent_rows
from tbot.market_calendar import is_trading_day
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS
from tbot.storage.db import utcnow_iso, write_lock

__all__ = [
    "ARMING_KEY",
    "FIRST_LOOK_SESSIONS",
    "LOOK_INTERVAL_SESSIONS",
    "MAX_LOOKS",
    "MIN_SESSIONS",
    "PriorVerdict",
    "evaluate",
    "is_armed",
    "k_claims",
    "latest_verdict",
    "look_number_for",
    "sessions_completed",
    "study_start",
    "tradeable_field_names",
]

MAX_LOOKS = 12
"""The study's whole life. After look 12 statuses freeze; continuing needs a
reviewed re-registration with a new ``k`` -- not a window that never stops."""

FIRST_LOOK_SESSIONS = 10
"""The floor itself: the earliest a look may fire, in completed sessions."""

LOOK_INTERVAL_SESSIONS = 5
"""Sessions between one scheduled look and the next."""

MIN_SESSIONS = 10
"""A trend day cannot supply the whole floor on its own. See
``test_one_trend_day_supplied_the_whole_floor``: below this many DISTINCT
sessions among the counted readings, the verdict is `insufficient` however
large ``n`` is."""


def is_armed(config: dict | None) -> bool:
    """Whether this study's refutation may hold a proposal. Off by default,
    and settable only from the host's ``.env`` -- L4 owns the wiring that
    makes that true; this only reads whatever ``config`` it is handed."""
    return bool((config or {}).get(ARMING_KEY, False))


def k_claims() -> int:
    """Parent claims this study may act on, counted from code -- never a
    copied constant. ``shock_*`` never proposes (it appends to the record but
    builds no intent), so it is not in :data:`tbot.shadow_learning.compute.signal_desk.
    LIVE_SIGNALS` and this study never evaluates it."""
    return len(LIVE_SIGNALS)


def sessions_completed(study_start_date: dt.date, market_date: dt.date) -> int:
    """Trading days strictly after ``study_start_date`` and strictly before
    ``market_date`` -- i.e. the sessions already finished by the time
    ``market_date`` opens."""
    if market_date <= study_start_date:
        return 0
    n = 0
    d = study_start_date + dt.timedelta(days=1)
    while d < market_date:
        if is_trading_day(d):
            n += 1
        d += dt.timedelta(days=1)
    return n


def look_number_for(study_start_date: dt.date, market_date: dt.date) -> int | None:
    """Which scheduled look (1..:data:`MAX_LOOKS`) fires at ``market_date``'s
    first cycle, or ``None`` when ``market_date`` is not a look session.

    A look fires at :data:`FIRST_LOOK_SESSIONS`, :data:`FIRST_LOOK_SESSIONS`
    + :data:`LOOK_INTERVAL_SESSIONS`, ... completed sessions after
    ``study_start_date`` -- evaluated at the NEXT session's open, which is
    exactly ``sessions_completed(study_start_date, market_date)`` sessions
    completed as of ``market_date``'s own open.
    """
    completed = sessions_completed(study_start_date, market_date)
    if completed < FIRST_LOOK_SESSIONS:
        return None
    offset = completed - FIRST_LOOK_SESSIONS
    if offset % LOOK_INTERVAL_SESSIONS:
        return None
    look_no = offset // LOOK_INTERVAL_SESSIONS + 1
    return look_no if look_no <= MAX_LOOKS else None


def study_start(conn: sqlite3.Connection, *, tag: str,
                horizon_min: float) -> dt.date | None:
    """The first ``market_date`` with a countable row for this tag and
    horizon -- derived from the data, so a restart cannot move it."""
    row = conn.execute(
        "SELECT MIN(market_date) AS d FROM signal_reading_hold"
        " WHERE tag = ? AND horizon_min = ? AND excluded_reason IS NULL",
        (tag, float(horizon_min))).fetchone()
    d = row["d"] if row is not None else None
    return dt.date.fromisoformat(d) if d else None


@dataclass(frozen=True, slots=True)
class _Reading:
    """One counted hold-horizon reading, shaped for
    :func:`tbot.learning.shadow.independent_rows` -- imported, not copied,
    hence the ``cycle_at``/``resolve_after`` names even though the window
    this module sweeps is ``[entry_at, resolve_after]``."""

    market_date: dt.date
    cycle_at: dt.datetime
    resolve_after: dt.datetime
    correct: bool
    direction: str
    spot_source: str | None = None
    """The source this reading's window was graded on. Drives which
    session's rows the drift-removed base may pool from -- see
    :func:`_moved_up_fraction`. Defaulted, not required, so the many tests
    that predate multi-source sessions and construct a bare ``_Reading``
    keep working unchanged, all implicitly agreeing on the one ``None``
    source."""


def _rows_for(conn: sqlite3.Connection, *, tag: str, horizon_min: float,
              study_start_date: dt.date, as_of: dt.datetime) -> list[_Reading]:
    """Every row this tag's study may point-in-time see at ``as_of``.

    Point-in-time: only rows RESOLVED at or before ``as_of`` -- a row
    resolved after the decision instant cannot have informed it
    (``test_a_reading_resolved_after_the_decision_instant_informed_that_
    decision``). Only this ``horizon_min`` -- a different hold is a different
    claim (``test_two_hold_lengths_were_graded_as_one_claim``). Never a row
    L1 marked ``excluded_reason`` for any reason -- delayed, stale, reduced,
    degraded, crosses_close, no_entry, gap or source_switch all mean this
    window is not a clean prediction (``test_a_degraded_session_counted_
    toward_a_prior``).
    """
    rows = conn.execute(
        "SELECT market_date, entry_at, resolve_after, correct, direction,"
        " spot_source"
        " FROM signal_reading_hold"
        " WHERE tag = ? AND horizon_min = ? AND market_date >= ?"
        " AND resolved = 1 AND resolved_at IS NOT NULL AND resolved_at <= ?"
        " AND correct IS NOT NULL AND excluded_reason IS NULL"
        " AND entry_at IS NOT NULL AND resolve_after IS NOT NULL",
        (tag, float(horizon_min), study_start_date.isoformat(),
         as_of.astimezone(dt.UTC).isoformat())).fetchall()
    out = []
    for r in rows:
        out.append(_Reading(
            market_date=dt.date.fromisoformat(str(r["market_date"])),
            cycle_at=dt.datetime.fromisoformat(str(r["entry_at"])),
            resolve_after=dt.datetime.fromisoformat(str(r["resolve_after"])),
            correct=bool(r["correct"]),
            direction=str(r["direction"]),
            spot_source=(None if r["spot_source"] is None
                        else str(r["spot_source"]))))
    return out


def _moved_up_fraction(conn: sqlite3.Connection, *, horizon_min: float,
                       market_date: dt.date,
                       spot_source: str | None = None) -> float | None:
    """The share of every COUNTABLE hold-horizon window in this one session,
    ON THE SAME ``spot_source``, whose underlying actually moved up -- across
    every tag, because this is a fact about the session's drift on that one
    source, not about any one tag's skill (design section 4.2 step 4: "the
    share of all H-windows in session s, on the same source, whose move went
    that way").

    Two real-time sources can disagree on the same day's direction (CLAUDE.md
    section 2's own precedent: "two providers disagreed on the same day's
    volume by a factor of three"), and this system fails over between
    real-time sources by measured quality every cycle (design F17), so a
    mid-session source switch is expected, not exotic. Pooling both sources'
    windows into one base would compare a reading against a blend of regimes
    it was never actually graded against, silently flipping a verdict --
    ``test_a_source_switch_mid_session_pooled_two_disagreeing_bases_into_one``
    pins this.

    ``spot_source=None`` matches rows recorded with no source at all (the
    shape every existing single-source fixture and test uses) -- it is never
    treated as "any source", which would be exactly the bug this guards
    against.

    ``None`` on a session with no countable, same-source window at all:
    unknown is not zero, and a missing base must never silently become 0.5.
    """
    rows = conn.execute(
        "SELECT direction, correct FROM signal_reading_hold"
        " WHERE horizon_min = ? AND market_date = ? AND spot_source IS ?"
        " AND resolved = 1"
        " AND correct IS NOT NULL AND excluded_reason IS NULL",
        (float(horizon_min), market_date.isoformat(), spot_source)).fetchall()
    if not rows:
        return None
    up = sum(1 for r in rows
             if (str(r["direction"]) == "up") == bool(r["correct"]))
    return up / len(rows)


_BaseKey = tuple[dt.date, str | None]
"""(market_date, spot_source) -- the base is a fact about one session ON one
source (see :func:`_moved_up_fraction`), so a plain ``market_date`` key would
silently blend two sources sharing a session. ``spot_source=None`` is its own
key, matching only other sourceless rows, never "any source"."""


@dataclass(frozen=True, slots=True)
class _Study:
    independent: tuple[_Reading, ...]
    base_cache: dict[_BaseKey, float | None]


def _study(conn: sqlite3.Connection, *, tag: str, horizon_min: float,
          study_start_date: dt.date, as_of: dt.datetime) -> _Study:
    readings = _rows_for(conn, tag=tag, horizon_min=horizon_min,
                         study_start_date=study_start_date, as_of=as_of)
    independent = tuple(independent_rows(readings))
    base_cache: dict[_BaseKey, float | None] = {}
    for r in independent:
        key = (r.market_date, r.spot_source)
        if key not in base_cache:
            base_cache[key] = _moved_up_fraction(
                conn, horizon_min=horizon_min, market_date=r.market_date,
                spot_source=r.spot_source)
    return _Study(independent=independent, base_cache=base_cache)


def _weighted_base(independent: list[_Reading],
                   base_cache: dict[_BaseKey, float | None]) -> float | None:
    """The mean, over the counted READINGS (not the sessions), of each
    reading's own session's realised rate in the direction that reading
    called, ON THAT READING'S OWN `spot_source`. Reading-weighted by
    construction -- see this module's docstring and
    ``test_a_busy_trend_day_counted_once_in_the_base_and_three_times_
    in_the_wins``, which pins the rejected session-weighted alternative.
    Keyed by ``(market_date, spot_source)``, never ``market_date`` alone --
    see ``test_a_source_switch_mid_session_pooled_two_disagreeing_bases_
    into_one``, which pins the rejected same-session-any-source alternative.
    """
    vals = []
    for r in independent:
        p_up = base_cache.get((r.market_date, r.spot_source))
        if p_up is None:
            continue
        vals.append(p_up if r.direction == "up" else (1.0 - p_up))
    return (sum(vals) / len(vals)) if vals else None


def _verdict_from(n: int, sessions: int, wins: int, base: float | None,
                  z: float) -> tuple[str, float | None, float | None]:
    """`insufficient` below either floor or with no base to compare against;
    otherwise a Wilson interval against the drift-removed base."""
    if n < MIN_INDEPENDENT or sessions < MIN_SESSIONS or base is None:
        return "insufficient", None, None
    lower = _wilson_lower(wins, n, z)
    upper = 1.0 - _wilson_lower(n - wins, n, z)
    if upper <= base:
        return "refuted", lower, upper
    if lower > base:
        return "supported", lower, upper
    return "unsettled", lower, upper


def _loso_holds(independent: list[_Reading], verdict: str, z: float,
                base_cache: dict[dt.date, float | None]) -> bool:
    """``True`` only if removing ANY one session's rows and recomputing still
    returns ``verdict``. A removal that itself drops below a floor FAILS the
    check rather than being skipped -- CLAUDE.md's own floor rule applies to
    the recomputation too, not only to the headline number."""
    sessions = sorted({r.market_date for r in independent})
    if verdict == "insufficient" or len(sessions) < MIN_SESSIONS:
        return False
    for held_out in sessions:
        remaining = [r for r in independent if r.market_date != held_out]
        remaining_sessions = {r.market_date for r in remaining}
        if (len(remaining) < MIN_INDEPENDENT
                or len(remaining_sessions) < MIN_SESSIONS):
            return False
        wins = sum(1 for r in remaining if r.correct)
        base = _weighted_base(remaining, base_cache)
        v, _, _ = _verdict_from(len(remaining), len(remaining_sessions),
                                wins, base, z)
        if v != verdict:
            return False
    return True


def _reflect(value: str) -> str:
    """A parent's verdict or status, reflected for its mirror -- the only
    two states a perfectly anti-correlated pair can swap between."""
    return {"refuted": "supported", "supported": "refuted"}.get(value, value)


@dataclass(frozen=True, slots=True)
class PriorVerdict:
    """One tag's frozen verdict at one scheduled look. No field here can
    express a price, a size, a limit or a contract -- see
    ``test_a_reading_prior_carried_a_number_a_caller_could_trade_on``, which
    scans this dataclass's own fields to hold that structurally, not by
    convention."""

    tag: str
    horizon_min: float
    look_date: dt.date
    look_no: int
    max_looks: int
    k_claims: int
    k_total: int
    z: float
    study_start: dt.date
    underlying_direction_hold_n: int
    """INDEPENDENT hold-horizon readings counted. Never a trade count."""
    underlying_direction_hold_sessions: int
    underlying_direction_hold_wins: int
    underlying_direction_hold_lower: float | None
    underlying_direction_hold_upper: float | None
    underlying_direction_hold_base: float | None
    """The drift-removed base this study compared against. ``None`` below
    the floor: an insufficient statistic is reported as insufficient, never
    as a finding."""
    verdict: str
    """``insufficient`` | ``unsettled`` | ``refuted`` | ``supported``, for
    THIS look alone."""
    loso_holds: bool
    status: str
    """The acted-on state after hysteresis. Only this field, never
    ``verdict``, may inform a caller -- a single look has not yet survived
    the two-consecutive-looks-plus-leave-one-session-out rule."""
    armed: bool
    as_of: dt.datetime

    @property
    def holds(self) -> bool:
        """``True`` only when armed and this tag's persisted STATUS is
        `refuted`. Never raises anything, admits anything, or sizes
        anything -- see :mod:`tbot.learning.learned_rate` for the parallel
        five-minute record, which is display-only."""
        return self.armed and self.status == "refuted"

    def mirrored(self, tag: str) -> PriorVerdict:
        """The named tag's verdict, read as the reflection of THIS one --
        never a second, independently-tested claim (design section 4.2 step
        8; ``test_a_signal_and_its_mirror_were_counted_as_two_findings``)."""
        return replace(self, tag=tag, verdict=_reflect(self.verdict),
                       status=_reflect(self.status))


_FORBIDDEN_FIELD_SUBSTRINGS = ("price", "size", "limit", "contract")
"""What ``TagEligibility``'s own docstring names: no field for a price, a
size, a limit or a contract. Deliberately NOT this module's own statistical
fields (``lower``/``upper``/``base``) -- those gate MEMBERSHIP, never a
number a caller could act on directly, exactly as the existing gate's bounds
do. Whether this module reads a model's own asserted belief number is a
separate, stricter question, held structurally by this module's own source
never naming that field at all -- checked by reading this file's text, not
by a rule that could be forgotten on the next edit."""


def tradeable_field_names(cls: type = PriorVerdict) -> tuple[str, ...]:
    """Every field name on ``cls`` that looks like a price, a size, a limit
    or a contract -- empty when the dataclass carries none, which is what
    ``test_a_reading_prior_carried_a_number_a_caller_could_trade_on`` checks.
    A function rather than an import-time assertion: a reinstated defect
    here must fail exactly that one named test, not break collection of
    every other test that imports this module.
    """
    return tuple(f.name for f in fields(cls)
                if any(s in f.name.lower() for s in _FORBIDDEN_FIELD_SUBSTRINGS))


def _row_to_verdict(row) -> PriorVerdict:
    return PriorVerdict(
        tag=str(row["tag"]), horizon_min=float(row["horizon_min"]),
        look_date=dt.date.fromisoformat(str(row["look_date"])),
        look_no=int(row["look_no"]), max_looks=int(row["max_looks"]),
        k_claims=int(row["k_claims"]), k_total=int(row["k_total"]),
        z=float(row["z"]),
        study_start=dt.date.fromisoformat(str(row["study_start"])),
        underlying_direction_hold_n=int(row["n"]),
        underlying_direction_hold_sessions=int(row["sessions"]),
        underlying_direction_hold_wins=int(row["wins"]),
        underlying_direction_hold_lower=(
            None if row["lower"] is None else float(row["lower"])),
        underlying_direction_hold_upper=(
            None if row["upper"] is None else float(row["upper"])),
        underlying_direction_hold_base=(
            None if row["base"] is None else float(row["base"])),
        verdict=str(row["verdict"]), loso_holds=bool(row["loso_holds"]),
        status=str(row["status"]), armed=bool(row["armed"]),
        as_of=dt.datetime.fromisoformat(str(row["as_of"])))


def _previous(conn: sqlite3.Connection, *, tag: str, horizon_min: float,
             look_date: dt.date, study_start: dt.date) -> PriorVerdict | None:
    """The look immediately before ``look_date`` WITHIN THIS STUDY, or
    ``None`` for a study's first look.

    Scoped by ``study_start`` as well as tag and horizon: hysteresis (a status
    changes only after two consecutive looks agree) is a claim about one
    bounded study. ``study_start`` is derived from the earliest countable
    row, so it moves when those rows are later excluded, and a re-registration
    opens a new study; the new study's first look must not see the old
    study's last verdict as its 'previous look', or one agreeing look counts
    as two (``test_a_new_study_inherited_the_old_studys_verdict``).
    """
    row = conn.execute(
        "SELECT * FROM reading_prior_verdict WHERE tag = ?"
        " AND horizon_min = ? AND study_start = ? AND look_date < ?"
        " ORDER BY look_date DESC LIMIT 1",
        (tag, float(horizon_min), study_start.isoformat(),
         look_date.isoformat())).fetchone()
    return _row_to_verdict(row) if row is not None else None


def latest_verdict(conn: sqlite3.Connection, *, tag: str, horizon_min: float,
                   as_of: dt.date | None = None) -> PriorVerdict | None:
    """The latest recorded status for ``tag`` at ``horizon_min``, as of
    ``as_of`` (today, when omitted). ``tag`` may be a parent or its
    ``_inverted`` mirror -- the mirror's row is never stored on its own; it
    is the parent's, reflected (see :meth:`PriorVerdict.mirrored`)."""
    base_tag = tag[: -len("_inverted")] if tag.endswith("_inverted") else tag
    where = "WHERE tag = ? AND horizon_min = ?"
    args: list[object] = [base_tag, float(horizon_min)]
    if as_of is not None:
        where += " AND look_date <= ?"
        args.append(as_of.isoformat())
    row = conn.execute(
        f"SELECT * FROM reading_prior_verdict {where}"
        " ORDER BY look_date DESC LIMIT 1", args).fetchone()
    if row is None:
        return None
    verdict = _row_to_verdict(row)
    return verdict.mirrored(tag) if tag != base_tag else verdict


def _write(conn: sqlite3.Connection, pv: PriorVerdict) -> None:
    """Idempotent on ``(look_date, tag, horizon_min)`` -- a retried cycle or
    a restart replaces the row rather than duplicating it, like every other
    write in this codebase."""
    with write_lock():
        conn.execute(
            "INSERT INTO reading_prior_verdict (look_date, tag, horizon_min,"
            " study_start, look_no, max_looks, k_claims, k_total, z, n,"
            " sessions, wins, lower, upper, base, verdict, loso_holds,"
            " status, armed, as_of, recorded_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT (look_date, tag, horizon_min) DO UPDATE SET"
            " study_start=excluded.study_start, look_no=excluded.look_no,"
            " max_looks=excluded.max_looks, k_claims=excluded.k_claims,"
            " k_total=excluded.k_total, z=excluded.z, n=excluded.n,"
            " sessions=excluded.sessions, wins=excluded.wins,"
            " lower=excluded.lower, upper=excluded.upper, base=excluded.base,"
            " verdict=excluded.verdict, loso_holds=excluded.loso_holds,"
            " status=excluded.status, armed=excluded.armed,"
            " as_of=excluded.as_of, recorded_at=excluded.recorded_at",
            (pv.look_date.isoformat(), pv.tag, float(pv.horizon_min),
             pv.study_start.isoformat(), int(pv.look_no), int(pv.max_looks),
             int(pv.k_claims), int(pv.k_total), float(pv.z),
             int(pv.underlying_direction_hold_n),
             int(pv.underlying_direction_hold_sessions),
             int(pv.underlying_direction_hold_wins),
             pv.underlying_direction_hold_lower,
             pv.underlying_direction_hold_upper,
             pv.underlying_direction_hold_base, pv.verdict,
             1 if pv.loso_holds else 0, pv.status, 1 if pv.armed else 0,
             pv.as_of.astimezone(dt.UTC).isoformat(), utcnow_iso()))


def evaluate(conn: sqlite3.Connection, *, tag: str, horizon_min: float,
            market_date: dt.date, as_of: dt.datetime, armed: bool,
            hypotheses_total: int | None = None) -> PriorVerdict | None:
    """Run and record this tag's look, if ``market_date`` is a scheduled one.

    Returns ``None`` on every other session -- most cycles, for most tags,
    this is a no-op, which is the whole point of a BOUNDED study
    (``test_the_prior_re_tested_daily_and_stopped_at_the_first_crossing``):
    it does not re-test a growing sample every day and act on the first
    crossing, it looks twelve times, on a fixed schedule, and pays for all
    twelve up front in ``k_total`` however few of them have happened yet.

    ``tag`` must be a parent from :data:`tbot.shadow_learning.compute.signal_desk.
    LIVE_SIGNALS`, never its ``_inverted`` mirror -- see this module's
    docstring and ``test_a_signal_and_its_mirror_were_counted_as_two_
    findings``. Ask :func:`latest_verdict` for the mirror's status instead.

    ``as_of`` must be timezone-aware, like every timestamp in this system.
    """
    if tag.endswith("_inverted"):
        raise ValueError(
            f"{tag!r}: reading_prior tests the PARENT tag only; a mirror's "
            f"verdict is the parent's reflected, never tested a second time "
            f"(see latest_verdict)")
    if as_of.tzinfo is None:
        raise ValueError("evaluate() needs a timezone-aware as_of")

    start = study_start(conn, tag=tag, horizon_min=horizon_min)
    if start is None:
        return None
    look_no = look_number_for(start, market_date)
    if look_no is None:
        return None

    kc = k_claims()
    k_total = (hypotheses_total if hypotheses_total is not None
              else kc * MAX_LOOKS)
    z = _z_for(k_total)

    study = _study(conn, tag=tag, horizon_min=horizon_min,
                   study_start_date=start, as_of=as_of)
    independent = list(study.independent)
    n = len(independent)
    sessions = len({r.market_date for r in independent})
    wins = sum(1 for r in independent if r.correct)
    base = _weighted_base(independent, study.base_cache)
    verdict, lower, upper = _verdict_from(n, sessions, wins, base, z)
    loso = _loso_holds(independent, verdict, z, study.base_cache)

    prev = _previous(conn, tag=tag, horizon_min=horizon_min,
                     look_date=market_date, study_start=start)
    if (prev is not None and prev.verdict == verdict and loso
            and prev.loso_holds):
        status = verdict
    else:
        status = prev.status if prev is not None else "insufficient"

    pv = PriorVerdict(
        tag=tag, horizon_min=float(horizon_min), look_date=market_date,
        look_no=look_no, max_looks=MAX_LOOKS, k_claims=kc, k_total=k_total,
        z=z, study_start=start, underlying_direction_hold_n=n,
        underlying_direction_hold_sessions=sessions,
        underlying_direction_hold_wins=wins,
        underlying_direction_hold_lower=lower,
        underlying_direction_hold_upper=upper,
        underlying_direction_hold_base=base, verdict=verdict,
        loso_holds=loso, status=status, armed=armed, as_of=as_of)
    _write(conn, pv)
    return pv
