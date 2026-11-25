"""Decisions, not rows: what a shadow strategy's own rule would have taken, counted beside its rows and its windows
(STEP S1a of plan row 31, 25 Nov 2026).

**The mistake.** A what-if record writes one row for every cycle in which a trigger is on. The opening drive's record held 856 rows
for the ten sessions 11 to 24 Nov 2026; the drive's OWN re-fire limits (a gap, a move that must change, a day cap), applied to those
rows, admit 67 fires: about 13 rows to a decision. `macd_rsi` has the same shape on a small scale: 6 rows for 4 signal bars. A
reader that counts rows reads 856 trades. The independent-window sweep answers another question (40 windows over the graded rows,
21 over the decision rows), and nothing computed the middle number.

**Three counts, three questions.** A row is a write. A decision is what the strategy's own rule would have taken. A window is a
time-disjoint one-hour hold: the statistical unit of independence, and the one a learner reads. Windows stay the unit of evidence;
the decision count says what the strategy would have done. This module counts the decisions and puts the three side by side.

**What it is.** A pure reader. It reads `PredictionRow` objects and the dict that `tbot.storage.shadow.load_decision_features`
returns, and it returns values. It opens no file and no database, writes no row, no file and no setting, prints nothing, and nothing
calls it yet (the review step that will is S1b). The drive's rule is COPIED, not imported: `tbot.shadow_learning.compute.
opening_drive` imports `tbot.risk` and the bot's own modules, which the review-family modules (`rule_review` and its siblings) may not
import directly, and the copy keeps this module a leaf that loads only `tbot.config` and `tbot.market_calendar`. (The first call of
:func:`three_counts` loads `tbot.research.eod_review` for its sweep, and that loads the engine and `tbot.risk` transitively: the
copy is a choice that keeps the rule testable without the bot, not a way round that guard.) A parity test runs the REAL
`OpeningDriveLog` beside the copy over random sequences and under seven sets of settings, and a second test runs the real
`read_drive` to pin the four numbers it hands the log; the setting names and the boundary slack are pinned to the drive's own. One
difference is known and not reachable: for two fires at one identical instant with a gap of 0 minutes the real log keeps the older
time and move and the replay keeps the newer; the settings doors allow a gap of 1 to 375 minutes, so the second row is blocked, and no
cycle of the record holds two drive rows.

**The drive's rule, as replayed** (per Eastern day, in time order). The first row of a day is a fire: nothing has fired, so nothing
blocks it. A later row is a fire only if the day cap has not been reached, at least the gap has passed since the last fire, and
its move from the open differs from the last fire's move by the change: on the same side of the open it must EXTEND away from the
open by that much (the directional rule), across the open it must differ by that much. A chart that agrees shortens the gap and the
change, never lengthens them. A later row with no known move is not a fire (the log says "cannot tell whether this is a new move").
Whether the chart agreed is read from the sentence the drive stored with the row: the words "chart agrees (" are the producer's, and
a test pins them against the real chart gate.

**`macd_rsi`.** One decision for each signal bar (the first row of the bar by time; its later rows on other contracts or in later
minutes are repeats). A row with no stored bar stamp is a decision of its own. One open position at a time, with the what-if hold,
is exactly the window sweep (a row starts at or after the previous kept row ends), so the module does not repeat it: the count of
`windows_decision_rows` in :func:`three_counts` is that count.

**What a figure is, said plainly.** HINDSIGHT, an estimate and a LOWER BOUND. The replay uses today's settings for every session
(CLAUDE.md puts the last change of these six on 27 Oct 2026, CAP-REVERT, which this module did not re-check against the settings
history; the record does not store them per row). It sees only fires that left a row: a fire with no
contract or no price left none, so zero rows is not a measured zero. It treats every what-if fire as filled, where the real log
records only fills. A row stored before the drive kept its sentence has no chart verdict and gets the strict change. Every figure
carries the settings it was made at.

**What it does not do.** It changes no stored series, no writer and no schema, and no learner reads it. In particular it is NOT
wired into the promotion bar, the eligibility snapshot, the money sample, the profit lock or any split: moving a number a learner
reads from rows to windows or to decisions is step S3 of the brief and needs the operator's word. Not claimed: any edge.
"""
from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from tbot.config import CHART_GATE_RANGES, DEFAULTS
from tbot.market_calendar import ET

if TYPE_CHECKING:
    from tbot.storage.shadow import PredictionRow

__all__ = [
    "CHART_AGREES_MARKER",
    "DRIVE_UNIT",
    "KEYS",
    "MOVE_EPS",
    "SIGNAL_BAR_UNIT",
    "Decision",
    "DriveRule",
    "MixedStreams",
    "drive_decisions",
    "macd_rsi_decisions",
    "three_counts",
]

DRIVE_UNIT = "drive fire"
SIGNAL_BAR_UNIT = "signal bar"

CHART_AGREES_MARKER = "chart agrees ("
"""The opening of the chart gate's sentence when the five-minute chart agrees with the move. The drive stores its own sentence with
every row (its clear-the-trigger words, then the verdict's words after a semicolon), and the replay reads this out of it. A
producer's text is the reader's contract: `tests/test_decision_rows.py::test_the_chart_agrees_words_changed_and_the_replay_used_the_
strict_change` runs the real chart gate and fails the build if the words move."""

MOVE_EPS = 1e-9
"""The drive's slack on the directional move test (`opening_drive._MOVE_EPS`): a move of exactly the change counts, although
0.013 - 0.010 is 0.002999999999999999 in binary. Pinned equal to the drive's. The symmetric test has no slack, as in the drive."""

KEYS = {
    "limit": "opening_drive_max_fires_per_day",
    "gap": "drive_refire_min_gap_min",
    "chart_gap": "drive_refire_gap_chart_agrees_min",
    "change": "drive_refire_min_move_change",
    "chart_change": "drive_refire_min_move_change_when_chart_agrees",
    "directional": "drive_refire_directional",
}
"""The six settings of the drive's re-fire rule, by their names in the settings table. Pinned to the drive's own constants."""


class MixedStreams(ValueError):
    """The rows are not one stream (more than one signal). A replay of one rule over a mix is a number about nothing."""


@dataclass(frozen=True, slots=True)
class Decision:
    """One decision: the row that is it, and how many rows were attributed to it."""

    first: PredictionRow
    """The row that is the decision: the first row of the fire (the drive) or of the signal bar (`macd_rsi`)."""
    repeats: int
    """The rows after this decision, before the next one or the end of the day, that the rule did not take. For the last decision of
    a day on which the day cap bound, they include the rows the cap refused: a count of refused rows attributed to the decision
    before them, not a claim that they were the same reading."""
    unit: str
    """:data:`DRIVE_UNIT` or :data:`SIGNAL_BAR_UNIT`."""


def _chart_number(config: Mapping[str, Any], key: str) -> float:
    """One of the chart gate's numbers, as the drive reads it: the configured value, or the shipped default when it is not a finite
    number inside its range (a bool is not a number). The drive says so once at ERROR; this reader only reads."""
    low, high = CHART_GATE_RANGES[key]
    default = float(DEFAULTS[key])
    raw = config.get(key, default)
    if (isinstance(raw, bool) or not isinstance(raw, int | float)
            or not math.isfinite(raw) or not low <= raw <= high):
        return default
    return float(raw)


@dataclass(frozen=True, slots=True)
class DriveRule:
    """The drive's re-fire limits: the numbers `read_drive` hands `OpeningDriveLog.blocked`, with the chart's speed-up kept apart."""

    max_fires_per_day: int
    min_gap_min: float
    chart_gap_min: float
    min_move_change: float
    chart_move_change: float
    directional: bool

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> DriveRule:
        """The rule for a settings mapping, read the way the drive reads it (including what a missing key means to the drive: a cap
        of one a day and a gap of 120 minutes, not the paper values). The review passes its effective settings."""
        return cls(
            max_fires_per_day=max(1, int(config.get(KEYS["limit"], 1) or 1)),
            min_gap_min=float(config.get(KEYS["gap"], 120.0)),
            chart_gap_min=_chart_number(config, KEYS["chart_gap"]),
            min_move_change=float(config.get(KEYS["change"], DEFAULTS[KEYS["change"]])),
            chart_move_change=_chart_number(config, KEYS["chart_change"]),
            directional=config.get(KEYS["directional"], False) is True,
        )

    def gap_for(self, agrees: bool) -> float:
        """The gap in minutes a re-fire needs: the chart's shortens the base when the chart agrees, never lengthens it."""
        return min(self.min_gap_min, self.chart_gap_min) if agrees else self.min_gap_min

    def change_for(self, agrees: bool) -> float:
        """The change in the move a re-fire needs: the chart's shortens the base when the chart agrees, never lengthens it."""
        return min(self.min_move_change, self.chart_move_change) if agrees else self.min_move_change

    def as_dict(self) -> dict[str, Any]:
        return {"max_fires_per_day": self.max_fires_per_day, "min_gap_min": self.min_gap_min,
                "chart_gap_min": self.chart_gap_min, "min_move_change": self.min_move_change,
                "chart_move_change": self.chart_move_change, "directional": self.directional}

    def describe(self) -> str:
        side = ("on the same side of the open the move must extend that far away from the open (directional), across the open it "
                "must differ by that much" if self.directional else "the move must differ by that much either way (symmetric)")
        return (f"a gap of {self.min_gap_min:.1f} min ({self.chart_gap_min:.1f} min when the chart agrees, never longer than the "
                f"base), a move change of {self.min_move_change:.2%} ({self.chart_move_change:.2%} when the chart agrees, never "
                f"larger than the base), {side}, at most {self.max_fires_per_day} a day")


# ------------------------------------------------------------------------------------------------ reading a row
def _placed(row: Any) -> bool:
    """True when the row has an aware ``cycle_at``: it can be put on the timeline. A naive stamp is not read as UTC."""
    at = getattr(row, "cycle_at", None)
    return isinstance(at, dt.datetime) and at.tzinfo is not None


def _swept(row: Any) -> bool:
    """True when the window sweep can place the row (an aware start and an aware end)."""
    end = getattr(row, "resolve_after", None)
    return _placed(row) and isinstance(end, dt.datetime) and end.tzinfo is not None


def _one_stream(rows: Iterable[Any]) -> list[Any]:
    rows = list(rows)
    signals = {getattr(r, "signal", None) for r in rows}
    if len(signals) > 1:
        raise MixedStreams(f"one stream at a time, not {sorted(str(s) for s in signals)}")
    return rows


def _in_time_order(rows: Iterable[Any]) -> list[Any]:
    """The rows that can be placed, in a total order: time, then rank, contract and id (never the order the ledger gave)."""
    return sorted((r for r in rows if _placed(r)),
                  key=lambda r: (r.cycle_at, getattr(r, "rank", 0) or 0, str(getattr(r, "occ_symbol", "") or ""),
                                 getattr(r, "id", 0) or 0))


def _features_of(row: Any, features: Mapping[Any, Any]) -> Mapping[str, Any] | None:
    """The decision-time reading stored for this row, keyed ``(cycle_at text, contract)`` as the loader keys it: the writer's UTC
    text, or the row's own spelling. A feature row of another signal is not this row's reading (the table keeps the first signal's)."""
    at = row.cycle_at
    for text in dict.fromkeys((at.isoformat(), at.astimezone(dt.UTC).isoformat())):
        hit = features.get((text, row.occ_symbol))
        if hit is None:
            continue
        stored = hit.get("signal")
        if stored is not None and (stored or "") != (getattr(row, "signal", None) or ""):
            return None
        return hit
    return None


def _number(value: object) -> float | None:
    """A finite number, or ``None``: a bool, a NaN, an infinity and a non-number are unknown, never a favourable value."""
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _agrees(feature: Mapping[str, Any] | None) -> bool:
    why = None if feature is None else feature.get("od_why")
    return isinstance(why, str) and CHART_AGREES_MARKER in why


def _has_sentence(feature: Mapping[str, Any] | None) -> bool:
    """True when the row stored the drive's sentence (its trigger words and the chart verdict's): a row stored before the drive kept
    it has none, and the replay reads it as "the chart did not agree" (the strict change)."""
    why = None if feature is None else feature.get("od_why")
    return isinstance(why, str) and bool(why.strip())


# ------------------------------------------------------------------------------------------------ the opening drive
@dataclass(slots=True)
class _Fired:
    """What the drive's log keeps for a day: how many fires, and the last one's time and move."""

    fires: int
    at: dt.datetime
    move: float | None


def _blocked(last: _Fired, rule: DriveRule, move: float | None, now: dt.datetime, agrees: bool) -> bool:
    """`OpeningDriveLog.blocked` for a day that has fired, as a yes or no (the log gives its reason in words; a parity test holds the
    two together). Order: the day cap, the gap, the move."""
    if last.fires >= rule.max_fires_per_day:
        return True
    gap = rule.gap_for(agrees)
    if gap > 0 and (now - last.at).total_seconds() / 60.0 < gap:
        return True
    change = rule.change_for(agrees)
    if change > 0:
        if move is None or last.move is None:
            return True                                    # cannot tell whether this is a new move: treated as the same one
        if rule.directional and move * last.move > 0:
            gained = (move - last.move) if last.move > 0 else (last.move - move)
            return gained + MOVE_EPS < change
        return abs(move - last.move) < change
    return False


def drive_decisions(rows: Iterable[PredictionRow], features: Mapping[Any, Any], rule: DriveRule) -> list[Decision]:
    """The drive's decisions among its what-if rows: a replay of its own re-fire limits, as if every what-if fire had been filled.

    ``rows`` are ONE stream's rows (a mix raises :class:`MixedStreams`); ``features`` is what ``load_decision_features`` returns. Rows
    with no aware ``cycle_at`` are left out (``three_counts`` counts them). The result is in time order. Pure."""
    days: dict[dt.date, _Fired] = {}
    open_decision: dict[dt.date, list] = {}
    found: list[list] = []
    for row in _in_time_order(_one_stream(rows)):
        local = row.cycle_at.astimezone(ET)
        day = local.date()
        feature = _features_of(row, features)
        move = _number(None if feature is None else feature.get("od_move"))
        last = days.get(day)
        if last is None or not _blocked(last, rule, move, local, _agrees(feature)):
            days[day] = _Fired(1 if last is None else last.fires + 1, local, move)
            entry = [row, 0]
            open_decision[day] = entry
            found.append(entry)
        else:
            open_decision[day][1] += 1
    return [Decision(first=r, repeats=n, unit=DRIVE_UNIT) for r, n in found]


# ------------------------------------------------------------------------------------------------ macd_rsi
def _bar_key(feature: Mapping[str, Any] | None) -> tuple[str, Any] | None:
    """The signal bar a row was proposed on: its stored stamp as an instant (10:45 ET and 15:45 UTC are one bar), or as its own text
    when it cannot be read as an aware time (never assumed to be UTC), or ``None`` when there is none."""
    stamp = None if feature is None else feature.get("mr_bar_ts")
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    text = stamp.strip()
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return ("text", text)
    if parsed.tzinfo is None:
        return ("text", text)
    return ("at", parsed.astimezone(dt.UTC))


def macd_rsi_decisions(rows: Iterable[PredictionRow], features: Mapping[Any, Any]) -> list[Decision]:
    """One decision for each signal bar of ``macd_rsi``: the first row of the bar by time. A second row for the same bar (another
    contract, a later cycle inside the signal's five minutes) is a repeat. A row with no stored bar stamp is a decision of its own:
    unknown is not a repeat. ``rows`` are ONE stream's rows (a mix raises :class:`MixedStreams`). The result is in time order. Pure."""
    seen: dict[tuple[str, Any], list] = {}
    found: list[list] = []
    for row in _in_time_order(_one_stream(rows)):
        key = _bar_key(_features_of(row, features))
        entry = None if key is None else seen.get(key)
        if entry is None:
            entry = [row, 0]
            found.append(entry)
            if key is not None:
                seen[key] = entry
        else:
            entry[1] += 1
    return [Decision(first=r, repeats=n, unit=SIGNAL_BAR_UNIT) for r, n in found]


# ------------------------------------------------------------------------------------------------ the three counts
_NO_ROW = {
    DRIVE_UNIT: "a drive fire that left no row (no contract, not priced)",
    SIGNAL_BAR_UNIT: "a signal bar that left no row (no contract, a cap, a refusal before the proposal)",
}


def _unread(row: Any, features: Mapping[Any, Any], unit: str) -> bool:
    """True when the row has no usable decision-time reading for its unit: no stored move (the drive) or no stored bar stamp."""
    feature = _features_of(row, features)
    if unit == DRIVE_UNIT:
        return _number(None if feature is None else feature.get("od_move")) is None
    return _bar_key(feature) is None


def three_counts(rows: Iterable[PredictionRow], decisions: Iterable[Decision], *, rule: DriveRule | None = None,
                 unit: str | None = None, features: Mapping[Any, Any] | None = None) -> dict[str, Any]:
    """Rows, decisions and windows side by side, as plain values (a JSON-able dict), with the words that say what they are.

    ``windows_all_rows`` is the independent windows over the GRADED rows and ``windows_decision_rows`` over the graded decision
    rows, both through the review's own total-order sweep (the figure ``StreamStats.independent_n`` prints). ``rule`` is the drive's
    limits, printed with the figure (a drive figure with none says the settings are not stated). ``unit`` defaults to the unit of
    the decisions. A row the sweep cannot place (no aware start or end) is left out of the windows and counted in ``unplaced_rows``.
    ``features`` (what the decisions were made from) lets the count say how many placed rows had no usable reading, ``rows_without_
    reading``: no stored move (a later one cannot be told from the same move, so it is not a fire) or no stored bar stamp. A feature
    table that could not be read gives ``{}``, and the drive's decisions then fall to one a day: that is said, not left to be read as
    the day's count. ``None`` when ``features`` is not given: unknown is not zero. ``rows_without_chart_sentence`` (the drive only)
    counts the placed rows that HAVE a stored move and no stored sentence (rows stored before the drive kept it): the replay reads them
    as "the chart did not agree", the strict change, so the count of decisions can be too low (11 and 12 Nov: 59 rows; with the chart
    read as agreeing on all of them the ten sessions give 69 decisions where 67 print). ``rows_per_decision`` is the rows the replay
    read (placed ones) over the decisions. ``rows`` must be ONE stream's rows: a mix raises :class:`MixedStreams`.
    ``lower_bound`` is always true: a decision that left no row is invisible here, so a zero is not a measured zero."""
    # Imported here: the review (S1b) may import this module at the top of ITS file, and a module-level import the other way round
    # would be a cycle. Both are the review's own functions: the sweep is its total-order one, never the shared sweep.
    from tbot.research.eod_review import independent_rows_in_total_order, is_graded

    rows = _one_stream(rows)                    # a mix of streams raises, as in the two replays: windows over a pooled list are a number about nothing
    decisions = list(decisions)
    unit = unit or (decisions[0].unit if decisions else None)
    graded = [r for r in rows if is_graded(r)]
    first_rows = [d.first for d in decisions]
    graded_first = [r for r in first_rows if is_graded(r)]
    windows_all = len(independent_rows_in_total_order(r for r in graded if _swept(r)))
    windows_decision = len(independent_rows_in_total_order(r for r in graded_first if _swept(r)))
    placed = [r for r in rows if _placed(r)]
    per_decision = round(len(placed) / len(decisions), 2) if decisions else None      # the rows the replay read, not the unplaced ones
    unread = None
    no_sentence = None
    if features is not None and unit in (DRIVE_UNIT, SIGNAL_BAR_UNIT):
        unread = sum(1 for r in placed if _unread(r, features, unit))
    if features is not None and unit == DRIVE_UNIT:
        no_sentence = sum(1 for r in placed if not _unread(r, features, unit) and not _has_sentence(_features_of(r, features)))
    text = _text(unit, len(rows), len(graded), len(decisions), len(graded_first), windows_all, windows_decision, per_decision, rule,
                 unread, no_sentence)
    return {
        "label": "I", "unit": unit, "rows": len(rows), "graded_rows": len(graded),
        "unplaced_rows": sum(1 for r in rows if not _swept(r)), "decisions": len(decisions),
        "graded_decisions": len(graded_first), "rows_per_decision": per_decision, "rows_without_reading": unread,
        "rows_without_chart_sentence": no_sentence, "windows_all_rows": windows_all, "windows_decision_rows": windows_decision, "lower_bound": True,
        "settings": None if rule is None else rule.as_dict(), "text": text,
    }


def _text(unit: str | None, rows: int, graded: int, decisions: int, graded_decisions: int, windows_all: int, windows_decision: int,
          per_decision: float | None, rule: DriveRule | None, unread: int | None, no_sentence: int | None = None) -> str:
    what = unit or "decision"
    ratio = "" if per_decision is None else f"; {per_decision:g} rows to a decision"
    head = (f"{rows} rows ({graded} graded), {decisions} decisions ({what}; {graded_decisions} graded), {windows_all} independent "
            f"windows over the graded rows and {windows_decision} over the graded decision rows{ratio}")
    invisible = _NO_ROW.get(unit or "", "a decision that left no row")
    base = (f"counted afterwards (hindsight): an estimate, and a lower bound, because {invisible} is invisible here, so 0 rows is "
            "not a measured zero. Windows, not rows or decisions, are the unit of independence.")
    if unit == DRIVE_UNIT or rule is not None:
        settings = ("Re-fire settings not stated by the caller, so the figure cannot be reproduced" if rule is None
                    else f"Re-fire limits replayed: {rule.describe()}")
        base = (f"a replay of the drive's own re-fire limits at today's settings for every session, as if every what-if fire had "
                f"been filled: hindsight, an estimate, and a lower bound, because {invisible} is invisible here, so 0 rows is "
                f"not a measured zero. Windows, not rows or decisions, are the unit of independence. {settings}.")
    note = ""
    if unread:
        note = (f" {unread} rows had no stored move (a later one cannot be told from the same move, so it was not counted as a fire)."
                if unit == DRIVE_UNIT else f" {unread} rows had no stored bar stamp (each is counted as a decision of its own).")
    if no_sentence:
        note += (f" {no_sentence} rows had a stored move but no stored chart sentence (they were replayed as 'the chart did not agree', "
                 "the strict change, so the count of decisions may be too low).")
    return f"{head}.{note} {base[0].upper()}{base[1:]}"
