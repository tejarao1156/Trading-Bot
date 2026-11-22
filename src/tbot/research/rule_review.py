"""The daily rule review: the rules the operator decided on 21 Nov 2026, as code (W3-REVIEW, DR-5 to DR-7).

His words (21 Nov 2026, ET, `docs/BUILD-STATUS.md`): 19:23:24 "look like last 10 days trades and what all changes you made, so
that you don't repeat the same ... which didn't work, so you shouldn't be writing the same thing ... Do it daily."; 19:32:37
"ONE run after the close"; 19:40:04 "every day check if traded or not if not change rules"; 19:44:20 "you have to update the
parameters and rerun it again. Not stopping it."

**This module only decides. It reads and it returns values.** It imports `tbot.research.eod_review` (the review's readers, the
deny and allow lists, `LOOSER_SIGN`, `next_value`) and the ledger's read door. It does not import the settings writer, the
capital module, the engine or any broker (`tests/test_rule_review_cannot_reach_the_live_desk.py`). Nothing here reads the sealed
tape. No number a model emits is used: every value is `eod_review.next_value` arithmetic on the value the bot runs on.

**What it decides, in order** (every function is pure and takes its inputs; the script reads the data):

1. :func:`sessions_back`, ten trading days from the exchange calendar (never a count of calendar days).
2. :func:`day_finality`: is the day FINAL? From data only (in-session snapshot stamps, ungraded rows, the clock against that
   day's own close). **Cycles after the close keep writing snapshots stamped at the close (21:00:00.xxx UTC): they are never
   evidence that the session's tail is on disk** (`snapshot_minute_set` excludes them; so does this).
3. :func:`window_practice` and :func:`judge_changes`: the last ten sessions of each strategy, read ACROSS parameter versions
   (no `after_bump` cut: the operator's 10-day look-back), each ledger change marked from its own `live` time.
4. The refusal conditions of the day, ranked by count (:func:`drive_conditions`, :func:`desk_conditions`,
   :func:`macd_conditions`), each mapped by :data:`CONDITION_KEYS` to the shadow dials that could loosen it. **A condition with
   no dial is reported as "no lever", never replaced by an unrelated dial.** A new dial is one entry of that table (and the
   allow-list and `LOOSER_SIGN` of `eod_review`): the step rule needs no rewrite.
5. :func:`choose_step`: one step, or no step with every reason.

Not claimed: that looser rules give good trades. Every verdict is labelled with its n and "noisy" (under 10) or "insufficient"
(under 30). A step on one day's refusals is a hypothesis, not a finding.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.learning.change_ledger_door import LedgerRow
from tbot.market_calendar import ET, Session, is_trading_day, session_for
from tbot.research import eod_review as er

__all__ = [
    "CONDITION_KEYS",
    "FAILED",
    "FINAL_AFTER_CLOSE",
    "NO_KEY_REASONS",
    "OPEN_VERDICTS",
    "SEED_CHANGES",
    "TAIL_MINUTES",
    "TERMINAL",
    "TIGHTEN_KEYS",
    "WINDOW_SESSIONS",
    "Condition",
    "DayPractice",
    "Finality",
    "NoStep",
    "StepContext",
    "StepProposal",
    "Verdict",
    "choose_step",
    "choose_tighten",
    "day_finality",
    "decide",
    "degraded_session_days",
    "desk_conditions",
    "drive_conditions",
    "judge_changes",
    "losing_streak",
    "macd_conditions",
    "minimum_run_time",
    "morning_retry_time",
    "next_session_after",
    "protected_by_hand",
    "reconcile_live",
    "reversals_by_hand",
    "scheduled_restart_after",
    "sessions_back",
    "stale_proposals",
    "window_practice",
    "worst_group",
]

WINDOW_SESSIONS = 10
"""How many trading days the look-back reads (his 19:23:24 words: "last 10 days trades")."""

FINAL_AFTER_CLOSE = dt.timedelta(minutes=30)
"""The earliest a day can be final: 30 minutes after THAT day's close (from the calendar). His "about 17:15" is when he asks; the
tests below decide, not a clock."""

TAIL_MINUTES = 5
"""The last this many minutes of the session must hold an in-session snapshot (or the day has a gap at the close)."""

WHAT_IF_COUNTS_FOR = frozenset({"opening_drive", "signal_desk"})
"""Strategies whose own graded rows cannot exist while the act bar stands (0 own rows in 10 sessions, 9 to 20 Nov 2026): a
graded what-if row counts as their practice trade, LABELLED "what-if" (default of question Q1, 21 Nov 2026)."""

# --------------------------------------------------------------------------- the registry of levers
CONDITION_KEYS: dict[str, tuple[str, ...]] = {
    "drive.move_inside_threshold": ("opening_drive_move_threshold",),
    "desk.mean_reversion_rsi_band": ("signal_desk_mean_reversion_rsi_low", "signal_desk_mean_reversion_rsi_high"),
    "desk.below_act_bar": ("signal_desk_macd_cross_floor",),
    "macd.rsi_band": ("macd_rsi_rsi_low", "macd_rsi_rsi_high"),
    "macd.flat_adx": ("macd_rsi_adx_flat",),
}
"""Refusal condition -> the shadow dials that can loosen it, most useful first. **The one table a new dial is added to** (with
an `eod_review` allow-list entry and a `LOOSER_SIGN` line, both pinned by tests): the operator's line 67 may add wider shadow-only
bounds or a shadow-only bar. A key here that is not on the allow-list fails `tests/test_daily_rule_review_rules.py`."""

NO_KEY_REASONS: dict[str, str] = {
    "drive.confidence_gate": (
        "the drive's earned confidence is under the act bar (`learning_act_threshold`, on the deny list because it also gates "
        "paper; the drive's lock is LEARN-6, held by the operator); no shadow dial moves it"),
    "drive.unknown_clipped": "the note lost its end (cut at 400 characters before 21 Nov 2026), so the stage is unknown, not a refusal",
    "desk.silent_constant": (
        "a constant inside the signal (`read_regime`'s RSI 70 line and the like), not a setting"),
    "desk.no_macd_cross": "no MACD cross on the last closed bar: an event, not a setting (the floor only scales a cross's strength)",
    "desk.unknown_reason": "unknown, not the rule saying no (an unreadable chart, untradeable data or a signal that raised)",
    "desk.no_view_unexplained": (
        "no lever: the reason was not recorded (no `signal_desk_silence` table for this day), so no dial can be named; an unknown is "
        "not the rule saying no, and the mean-reversion RSI dials are not offered for it"),
    "macd.histogram_turn": (
        "the MACD histogram turn rule (under zero and just turned) is a code constant, not a setting"),
    "macd.cost_gate": (
        "the cost gate (R6, `target_friction_multiple`, `quick_profit_*`) is on `NEVER_LOOSENED` because it also guards paper"),
    "macd.blocked": "the desk did not reach the proposer this cycle (a capability level), not a setting",
}
"""Why a condition has no dial. A condition absent from both tables is `no lever: not mapped`."""

NOT_REFUSALS = frozenset({"no_chain", "no_note", "warming", "stale", "gap", "no-bars", "out-of-window"})
"""Funnel stages that are missing data or time, not a rule saying no: never ranked as a refusal (unknown is not a refusal)."""


@dataclass(frozen=True, slots=True)
class Condition:
    """One refusal condition of the day. ``reach`` is, per candidate key, how many of the day's bars a one-step change could turn
    into a signal (an UPPER bound), or ``None`` when that is not counted for this key."""

    cid: str
    label: str
    count: int
    keys: tuple[str, ...] = ()
    reach: Mapping[str, int | None] = field(default_factory=dict)
    note: str = ""

    @property
    def no_lever_reason(self) -> str:
        return NO_KEY_REASONS.get(self.cid, "not mapped to a shadow dial")


# --------------------------------------------------------------------------- 1. the calendar
def sessions_back(day: dt.date, n: int = WINDOW_SESSIONS) -> list[dt.date]:
    """The last ``n`` trading days ending at ``day`` (inclusive), oldest first, from the exchange calendar. ``day`` itself is
    included only when it is a trading day. Never a count of calendar days: Thanksgiving, weekends and half days are the
    calendar's."""
    if n <= 0:
        return []
    out: list[dt.date] = []
    cursor = day
    guard = 0
    while len(out) < n and guard < 400:
        if is_trading_day(cursor):
            out.append(cursor)
        cursor -= dt.timedelta(days=1)
        guard += 1
    return sorted(out)


def next_session_after(day: dt.date) -> Session:
    cursor = day + dt.timedelta(days=1)
    for _ in range(14):
        session = session_for(cursor)
        if session is not None:
            return session
        cursor += dt.timedelta(days=1)
    raise ValueError(f"no trading day within 14 days after {day}")


def minimum_run_time(day: dt.date) -> dt.datetime:
    """30 minutes after ``day``'s own close (a 13:00 close gives 13:30)."""
    session = session_for(day)
    if session is None:
        raise ValueError(f"{day} is not a trading day")
    return session.close.astimezone(ET) + FINAL_AFTER_CLOSE


def morning_retry_time(day: dt.date) -> dt.datetime:
    """06:15 Eastern on the next trading day after ``day``: the retry of a day that was not final in the evening (after the
    06:00 restart has settled; the rule loop's own rule, `nightly.py`)."""
    nxt = next_session_after(day)
    return dt.datetime.combine(nxt.date, dt.time(6, 15), tzinfo=ET)


# --------------------------------------------------------------------------- 2. is the day final
@dataclass(frozen=True, slots=True)
class Finality:
    final: bool
    reasons: tuple[str, ...]
    in_session_snapshots: int = 0
    tail_covered: bool | None = None
    pending_due: int = 0
    gap_at_close: bool = False
    """True when the day is judged although its last minutes have no snapshot (a data gap that waiting cannot fix, said)."""
    usable_share: float | None = None

    def line(self) -> str:
        if self.final:
            tail = "; gap at the close, said" if self.gap_at_close else ""
            return f"the day is FINAL{tail} ({self.in_session_snapshots} in-session snapshots, {self.pending_due} ungraded due rows)"
        return "day not final: " + "; ".join(self.reasons)


def day_finality(*, day: dt.date, now: dt.datetime, snapshot_times: Sequence[dt.datetime],
                 rows: Sequence[Any] = (), unreadable: Sequence[str] = ()) -> Finality:
    """Whether the run may judge ``day`` at ``now``. From data and the calendar only.

    1. ``now`` is at or after ``day``'s close plus 30 minutes (the close from the exchange calendar).
    2. Some in-session snapshot (``session.open <= stamp < session.close``) lies in the last :data:`TAIL_MINUTES` minutes.
       Stamps at or after the close are IGNORED: cycles after the close re-record the last chain stamped at the close.
    3. No row that was due (``resolve_after <= now``) is still unresolved.
    4. Everything the review needs could be read (``unreadable`` is empty).

    From 06:15 Eastern of the next trading day (:func:`morning_retry_time`) tests 2 and 3 stop blocking: waiting longer will not
    write a snapshot that was never taken, and a row still ungraded then stays "ungraded, not a loss". The line says so.
    A naive ``now`` is an error."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    session = session_for(day)
    if session is None:
        raise ValueError(f"{day} is not a trading day")
    reasons: list[str] = []
    early = minimum_run_time(day)
    if now < early:
        reasons.append(f"it is before {early:%H:%M} ET, 30 minutes after that day's close")
    inside = [t for t in snapshot_times if session.open <= t < session.close]
    tail = any(session.close - dt.timedelta(minutes=TAIL_MINUTES) <= t < session.close for t in inside)
    pending = sum(1 for r in rows if not getattr(r, "resolved", True) and getattr(r, "resolve_after", None) is not None
                  and r.resolve_after <= now)
    retry = now >= morning_retry_time(day)
    gap = False
    if not tail:
        if retry and not reasons:
            gap = True
        else:
            reasons.append(f"no in-session snapshot in the last {TAIL_MINUTES} minutes of the session (snapshots stamped at or "
                           "after the close are not counted)")
    if pending and not retry:
        reasons.append(f"{pending} row(s) that were due are not graded yet")
    for name in unreadable:
        reasons.append(f"{name} could not be read")
    minutes = session.minutes
    share = (len({t.astimezone(ET).replace(second=0, microsecond=0) for t in inside}) / minutes) if minutes else None
    return Finality(final=not reasons, reasons=tuple(reasons), in_session_snapshots=len(inside), tail_covered=tail,
                    pending_due=pending, gap_at_close=gap and not reasons, usable_share=share)


# --------------------------------------------------------------------------- 3. the ten-session look-back
@dataclass(frozen=True, slots=True)
class DayPractice:
    """One strategy on one session. ``own_*`` are risk-allowed graded rows of the strategy; ``what_if_*`` its counterfactual or
    risk-refused graded rows. Independent windows, never raw rows."""

    strategy: str
    day: dt.date
    own_n: int
    own_wins: int
    own_net: float
    what_if_n: int
    what_if_wins: int
    what_if_net: float
    pending: int = 0
    excluded_rows: int = 0

    @property
    def traded(self) -> bool:
        """The operator's "traded or not" (Q1): an own practice trade, or, for the drive and the desk only, a graded what-if row."""
        return self.own_n > 0 or (self.strategy in WHAT_IF_COUNTS_FOR and self.what_if_n > 0)

    @property
    def label(self) -> str:
        if self.own_n > 0:
            return "own"
        if self.strategy in WHAT_IF_COUNTS_FOR and self.what_if_n > 0:
            return "what-if"
        return "none"

    @property
    def n(self) -> int:
        return self.own_n if self.own_n > 0 else (self.what_if_n if self.strategy in WHAT_IF_COUNTS_FOR else 0)

    @property
    def net(self) -> float:
        return self.own_net if self.own_n > 0 else (self.what_if_net if self.strategy in WHAT_IF_COUNTS_FOR else 0.0)


def window_practice(history: Sequence[Any], days: Sequence[dt.date], windows: Sequence[Any] = ()
                    ) -> dict[tuple[str, dt.date], DayPractice]:
    """``{(strategy, day): DayPractice}`` for each shadow strategy and each of ``days``, from ``history`` (every prediction row
    through the last day). **No parameter-version cut:** `eod_review.strategy_samples` is called with no bumps, so the window
    reads trades across versions (the operator's 10-day look-back; plan decision 68). The caller marks each change from the ledger.

    **The desk's what-if rows count** (Q1; fix round 2, V-2): `eod_review.strategy_of_row` names a desk what-if row
    (``<tag>_below_bar``) by its own signal, on purpose, so that no learner counts it as the desk's own record. This review's "traded or
    not" counts them for the desk, as it counts the drive's, so they are added here: independent windows of graded rows outside the
    degraded windows, and the rows dropped as degraded go into ``excluded_rows`` (a session that lost its rows is not a no-trade day)."""
    out: dict[tuple[str, dt.date], DayPractice] = {}
    for day in days:
        samples = er.strategy_samples(history, day, windows, None)
        desk_rows = [r for r in history if r.market_date == day and r.signal in er.DESK_BELOW_BAR_SIGNALS]
        desk_kept = er.drop_degraded(desk_rows, windows)
        desk_n, desk_wins, desk_net = er._independent_net([r for r in desk_kept if er.is_graded(r)])
        for strategy, s in samples.items():
            if strategy == "signal_desk":
                out[(strategy, day)] = DayPractice(
                    strategy, day, s.n, s.wins, s.net, s.what_if_n + desk_n, s.what_if_wins + desk_wins, s.what_if_net + desk_net,
                    s.pending, s.excluded_rows + len(desk_rows) - len(desk_kept))
            else:
                out[(strategy, day)] = DayPractice(strategy, day, s.n, s.wins, s.net, s.what_if_n, s.what_if_wins, s.what_if_net,
                                                   s.pending, s.excluded_rows)
    return out


@dataclass(frozen=True, slots=True)
class Verdict:
    change_id: str
    verdict: str
    note: str
    n_before: int = 0
    n_after: int = 0
    session: dt.date | None = None
    """The trading day the verdict was made on (the first FULL session after the change went live), or the day of a reversal.
    The 10-session window of "never a step tried and failed in the last 10 trading days" counts from it."""


FAILED = frozenset({"no_effect", "worse", "wrong_way", "reversed"})
"""Verdicts that make a step "tried and failed": it is never proposed again in the window (same key, same direction)."""

TERMINAL = FAILED | frozenset({"worked"})
"""A verdict that is written ONCE and kept (his 19:23:24 words: the review must know what it did "2 days back"). The first terminal
verdict of a change stands; a later run never writes a second one (fix round, 22 Nov 2026, B3)."""

OPEN_VERDICTS = frozenset({"pending", "insufficient"})
"""A step that is live but not judged yet: its key is not stepped again until it is (B1)."""


def _row_day(row: LedgerRow) -> dt.date:
    try:
        return dt.date.fromisoformat(row.day)
    except ValueError:
        return row.proposed_at.astimezone(ET).date()


def _first_session_after(live_at: dt.datetime) -> dt.date | None:
    """The first trading day whose OPEN is at or after ``live_at``, from the exchange calendar: never from the window (a change
    older than the window has its first session before it, and the window's own first day is not that session: fix round B3)."""
    cursor = live_at.astimezone(ET).date()
    for _ in range(14):
        session = session_for(cursor)
        if session is not None and session.open.astimezone(ET) >= live_at.astimezone(ET):
            return cursor
        cursor += dt.timedelta(days=1)
    return None


def session_is_clean(practice: Mapping[tuple[str, dt.date], DayPractice], strategy: str, day: dt.date,
                     degraded_days: Collection[dt.date] = ()) -> bool:
    """Whether ``day`` can say "no practice trade" for ``strategy``. A session that is unknown (no entry), marked degraded, or
    whose own rows were all dropped as degraded is NOT a no-trade day: CLAUDE.md section 5, "periods when the system was degraded
    are excluded", and his rule judges the first FULL session. A day that traded is clean whatever else was dropped."""
    entry = practice.get((strategy, day))
    if entry is None or day in degraded_days:
        return False
    return entry.traded or entry.excluded_rows == 0


def degraded_session_days(sessions: Sequence[dt.date], windows: Sequence[Any]) -> set[dt.date]:
    """The sessions with under half of their minutes outside every degraded window (`eod_review.USABLE_MINUTES_FLOOR`, the
    review's own whole-day rule). A window is anything with ``covers(aware datetime)``: a degraded window of the ledger or a
    capability-level window. A day with no window is not marked: the day's own snapshot coverage is `day_finality`'s test."""
    out: set[dt.date] = set()
    for day in sessions:
        session = session_for(day)
        if session is None or not windows:
            continue
        minutes = [session.open + dt.timedelta(minutes=i) for i in range(int(session.minutes))]
        covered = sum(1 for m in minutes if any(w.covers(m) for w in windows))
        if minutes and (len(minutes) - covered) < er.USABLE_MINUTES_FLOOR * len(minutes):
            out.add(day)
    return out


def _stored_terminal(row: LedgerRow) -> Verdict | None:
    """The FIRST terminal verdict already written for ``row`` (the ledger is append-only; a verdict is written once)."""
    for event in row.events:
        if event.event != "verdict":
            continue
        word = event.detail.get("verdict")
        if word not in TERMINAL:
            continue
        try:
            session = dt.date.fromisoformat(str(event.detail.get("session")))
        except ValueError:
            session = event.at.astimezone(ET).date()
        try:
            n_before, n_after = int(event.detail.get("n_before") or 0), int(event.detail.get("n_after") or 0)
        except (TypeError, ValueError):
            n_before = n_after = 0
        return Verdict(row.change_id, str(word), str(event.detail.get("note") or ""), n_before, n_after, session)
    return None


def judge_changes(rows: Iterable[LedgerRow], practice: Mapping[tuple[str, dt.date], DayPractice],
                  sessions: Sequence[dt.date], judged_through: dt.date, *,
                  degraded_days: Collection[dt.date] = ()) -> dict[str, Verdict]:
    """A verdict for each ledger change of a shadow strategy, from its own `live` time (never from the clock of the write).

    ``live`` is the time of the BOOT that read the new value (the script stamps the event at the boot, not at its own run), so the
    first session judged is the first FULL session after the bot's next start (his rule: "the next day").

    * ``not_live``: the change was written but no boot has read it (or the ledger says `not_live`): it cannot have worked or failed.
    * ``operator``: a dated decision of the operator (kind ``retro``, ``hand``): never judged "failed" by this review, never reversed.
    * ``reversed``: a step he rolled back by hand (the review writes the event): a failed step.
    * a verdict already written (``worked``, ``no_effect``, ``worse``, ...) **stands**: a change is judged once, on the sessions
      after it, and the ledger keeps that verdict (fix round B3: a change judged again on every later window gave contradicting
      verdicts for ever).
    * ``expired``: its first session is before the window's first day. It is outside the 10-day look-back and is not judged now.
    * ``pending``: live, but its first FULL session (not degraded, not unknown) is after ``judged_through``.
    * a **loosening** step (the no-trade rule): ``worked`` when the strategy traded on that first full session,
      ``no_effect`` when it still did not (his 19:40:04 words: "still no trade the next day -> that change is marked did not work").
    * a **tightening** step: ``worse`` when the net per independent trade over the sessions after `live` is below the net over
      the sessions before it (both measured, n shown), ``insufficient`` when either side has no trade, else ``worked``.
    A "wrong way" step (the move opposes its stated intent) is ``wrong_way``. Every verdict made here carries its session."""
    out: dict[str, Verdict] = {}
    window_start = sessions[0] if sessions else None
    for row in rows:
        if row.strategy not in er.SHADOW_STRATEGIES:
            continue
        if row.kind in ("retro", "hand", "auto"):
            out[row.change_id] = Verdict(row.change_id, "operator" if row.kind != "auto" else "auto",
                                         "a change made outside this review: never judged as failed, never reversed by it")
            continue
        if row.state == "reversed":
            when = next((e.at for e in reversed(row.events) if e.event == "reversed"), None)
            out[row.change_id] = Verdict(row.change_id, "reversed", "reversed after it was written",
                                         session=when.astimezone(ET).date() if when is not None else None)
            continue
        sign = er.LOOSER_SIGN.get(row.key)
        try:
            moved = (float(row.new) - float(row.old)) * (sign or 0)
        except (TypeError, ValueError):
            moved = 0.0
        if sign and ((row.intent == "looser" and moved <= 0) or (row.intent == "tighter" and moved >= 0)):
            out[row.change_id] = Verdict(row.change_id, "wrong_way", "the move opposes its stated intent")
            continue
        stored = _stored_terminal(row)
        if stored is not None:
            out[row.change_id] = stored
            continue
        live = row.live_at
        if row.state != "live" or live is None:
            out[row.change_id] = Verdict(row.change_id, "not_live" if row.state in ("not_live", "abandoned", "planned")
                                         else "pending", f"state {row.state}: not read by a boot yet")
            continue
        first_after = _first_session_after(live)
        if first_after is None or window_start is None or first_after < window_start:
            out[row.change_id] = Verdict(row.change_id, "expired",
                                         "its first session is before the 10-session look-back: not judged again, and no block on "
                                         "its key lasts past the look-back")
            continue
        candidates = [d for d in sessions if first_after <= d <= judged_through]
        first = next((d for d in candidates if session_is_clean(practice, row.strategy, d, degraded_days)), None)
        if first is None:
            skipped = f" ({len(candidates)} session(s) after it were degraded or unknown, so they are not a no-trade day)" if candidates else ""
            out[row.change_id] = Verdict(row.change_id, "pending", f"the first full session after it is not judged yet{skipped}")
            continue
        after = [practice[(row.strategy, d)] for d in sessions if first <= d <= judged_through and (row.strategy, d) in practice]
        before = [practice[(row.strategy, d)] for d in sessions if d < first and (row.strategy, d) in practice]
        if row.intent == "looser":
            traded = practice[(row.strategy, first)]
            if traded.traded:
                out[row.change_id] = Verdict(row.change_id, "worked", f"it traded on {first} ({traded.label})", len(before), len(after),
                                             first)
            else:
                out[row.change_id] = Verdict(row.change_id, "no_effect", f"still no practice trade on {first}", len(before),
                                             len(after), first)
            continue
        n_a, n_b = sum(p.n for p in after), sum(p.n for p in before)
        if n_a == 0 or n_b == 0:
            out[row.change_id] = Verdict(row.change_id, "insufficient", f"n before {n_b}, n after {n_a}", n_b, n_a, first)
            continue
        net_a, net_b = sum(p.net for p in after) / n_a, sum(p.net for p in before) / n_b
        word = "worse" if net_a < net_b else "worked"
        out[row.change_id] = Verdict(row.change_id, word, f"net per independent trade {net_b:+.2f} before (n={n_b}) and "
                                     f"{net_a:+.2f} after (n={n_a}); {er.noise_label(min(n_a, n_b))}", n_b, n_a, first)
    return out


# --------------------------------------------------------------------------- 4. the refusal conditions
def drive_conditions(funnel: er.Funnel | None) -> list[Condition]:
    """The drive's refusals of the day, from the stages of `eod_review.classify_drive`, most-refusing first."""
    if funnel is None:
        return []
    stages = funnel.stages
    out: list[Condition] = []
    if stages.get("no_signal", 0):
        out.append(Condition("drive.move_inside_threshold", "the move stayed inside the trigger", stages["no_signal"],
                             CONDITION_KEYS["drive.move_inside_threshold"],
                             {"opening_drive_move_threshold": None}))
    if stages.get("refused_confidence", 0):
        out.append(Condition("drive.confidence_gate", "refused by the confidence gate", stages["refused_confidence"]))
    if stages.get(er.UNKNOWN_CLIPPED, 0):
        out.append(Condition("drive.unknown_clipped", "note cut before its stage", stages[er.UNKNOWN_CLIPPED]))
    return sorted(out, key=lambda c: (-c.count, c.cid))


_SILENCE_TO_CONDITION = {
    "rsi_inside_band": "desk.mean_reversion_rsi_band",
    "no_cross_on_last_closed_bar": "desk.no_macd_cross",
}
_SILENCE_UNKNOWN = ("chart_unknown", "data_not_tradeable", "gamma_unknown", "error", "unexplained")


def desk_conditions(funnel: er.Funnel | None, silence_rows: Sequence[Any] | None, settings: Mapping[str, Any]) -> list[Condition]:
    """The desk's refusals: views under the act bar, and why each signal was silent (`signal_desk_silence`, live after the wave-2
    go-live; ``None`` or empty means "not recorded", never a measured zero). The act bar has no shadow dial; the desk's
    ``macd_cross`` floor is offered ONLY when the chart cap does not already hold every view under the bar."""
    out: list[Condition] = []
    stages = funnel.stages if funnel is not None else Counter()
    below = stages.get("below_bar", 0)
    if below:
        held = er._act_bar_holds_every_view(settings)
        keys = CONDITION_KEYS["desk.below_act_bar"] if held is None else ()
        out.append(Condition("desk.below_act_bar", "views existed but stayed under the act bar", below, keys,
                             {k: None for k in keys}, note=held or ""))
    by_code: Counter[str] = Counter()
    for row in silence_rows or ():
        code = str(getattr(row, "code", ""))
        if code in ("read", "off"):
            continue
        by_code[code] += int(getattr(row, "n", 0) or 0)
    for code, n in by_code.items():
        if code in _SILENCE_TO_CONDITION:
            cid = _SILENCE_TO_CONDITION[code]
        elif code in _SILENCE_UNKNOWN:
            cid = "desk.unknown_reason"
        else:
            cid = "desk.silent_constant"
        keys = CONDITION_KEYS.get(cid, ())
        out.append(Condition(cid, f"a signal was silent: {code}", n, keys, {k: None for k in keys}))
    if not silence_rows and stages.get("no_signal", 0):
        out.append(Condition("desk.no_view_unexplained", "no view (the reason was not recorded)", stages["no_signal"], (), {},
                             note="evidence label I: no silence table for this day"))
    merged: dict[str, Condition] = {}
    for c in out:
        prev = merged.get(c.cid)
        merged[c.cid] = c if prev is None else dataclasses.replace(prev, count=prev.count + c.count)
    return sorted(merged.values(), key=lambda c: (-c.count, c.cid))


_RSI_NUMBER = re.compile(r"RSI (\d+(?:\.\d+)?)")
BAND_PHRASE = " is between "
TURN_PHRASES = (" is low but ", " is high but ")
"""Pieces of `shadow_learning.compute.macd_rsi._why_not`; `tests/test_daily_rule_review_rules.py` builds the real texts from that
function and fails if these stop matching them."""
NO_CONTRACT_PREFIX = "no-contract"
BLOCKED_PREFIX = "blocked"


def macd_conditions(bars: Sequence[Mapping[str, Any]], settings: Mapping[str, Any]) -> list[Condition]:
    """The MACD/RSI refusals of the day from its bar rows (`macd_rsi_bar`: status, reason, outcome, best_outcome). For the RSI
    line the condition also says how many bars a one-step change could turn into a signal: an UPPER bound (the histogram turn
    needs a bar that is not stored), so a step that could not move one bar is not a step."""
    low, high = settings.get("macd_rsi_rsi_low"), settings.get("macd_rsi_rsi_high")
    low_next = er.next_value("macd_rsi_rsi_low", low, "looser") if isinstance(low, int | float) else None
    high_next = er.next_value("macd_rsi_rsi_high", high, "looser") if isinstance(high, int | float) else None
    counts: Counter[str] = Counter()
    reach = {"macd_rsi_rsi_low": 0, "macd_rsi_rsi_high": 0}
    for bar in bars:
        status = str(bar.get("status") or "")
        if status in NOT_REFUSALS:
            continue
        if status == "no-signal":
            reason = str(bar.get("reason") or "")
            if BAND_PHRASE in reason:
                counts["macd.rsi_band"] += 1
                m = _RSI_NUMBER.search(reason)
                if m is not None:
                    rsi = float(m.group(1))
                    if isinstance(low, int | float) and low_next is not None and low < rsi <= low_next:
                        reach["macd_rsi_rsi_low"] += 1
                    if isinstance(high, int | float) and high_next is not None and high_next <= rsi < high:
                        reach["macd_rsi_rsi_high"] += 1
            elif any(p in reason for p in TURN_PHRASES):
                counts["macd.histogram_turn"] += 1
        elif status == "flat-ignored":
            counts["macd.flat_adx"] += 1
        elif status == "signal":
            outcome = str(bar.get("best_outcome") or bar.get("outcome") or "")
            if outcome.startswith(NO_CONTRACT_PREFIX):
                counts["macd.cost_gate"] += 1
            elif outcome.startswith(BLOCKED_PREFIX):
                counts["macd.blocked"] += 1
    labels = {"macd.rsi_band": "RSI inside the band", "macd.histogram_turn": "RSI past the line but the histogram did not turn",
              "macd.flat_adx": "a signal ignored for a flat ADX", "macd.cost_gate": "a signal with no contract after the cost gate",
              "macd.blocked": "the desk did not reach the proposer"}
    out = []
    for cid, n in counts.items():
        keys = CONDITION_KEYS.get(cid, ())
        r: dict[str, int | None] = {k: None for k in keys}
        if cid == "macd.rsi_band":
            r = {"macd_rsi_rsi_low": reach["macd_rsi_rsi_low"], "macd_rsi_rsi_high": reach["macd_rsi_rsi_high"]}
        out.append(Condition(cid, labels.get(cid, cid), n, keys, r))
    return sorted(out, key=lambda c: (-c.count, c.cid))


# --------------------------------------------------------------------------- 5. one step, or none
@dataclass(frozen=True, slots=True)
class StepProposal:
    strategy: str
    key: str
    old: float | int
    new: float | int
    intent: str
    condition: str
    condition_count: int
    reason: str
    expected_effect: str
    looser_sign: int
    cite: str
    evidence: dict[str, Any]
    rollback: str
    skipped: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NoStep:
    strategy: str
    reason: str
    no_lever: tuple[str, ...] = ()
    blocked: tuple[str, ...] = ()
    code_items: tuple[str, ...] = ()


OPERATOR_KINDS = ("retro", "hand", "auto")
"""Ledger kinds that record a change made OUTSIDE the review: a dated decision of the operator (`retro`), a diff the review found
(`hand`) and a write of shadow auto-promotion (`auto`)."""

TRIAL_ROWS_PROTECTED_FOR_EVER = False
"""**The one constant behind the coordinator's reading of 22 Nov 2026 (option B), for the operator to confirm.** False: a change
he decided BY NAME (a `hand` row, or a `retro` row with ``evidence["named_by_him"]``: the 44.3 of his line 12) is protected for ever, and
every other outside change (the 18 Nov lenient trial rows, shadow auto-promotion's writes) is protected for the 10-session window like any
other change. True: every outside change is protected for ever (option A, the first build of this round)."""


def is_named_by_him(row: LedgerRow) -> bool:
    """Whether ``row`` is a change the operator decided by name (protected for ever): a `hand` row (a change the settings record
    shows with no ledger row of its own), a seed marked ``named_by_him``, or any row when :data:`TRIAL_ROWS_PROTECTED_FOR_EVER`."""
    return TRIAL_ROWS_PROTECTED_FOR_EVER or row.kind == "hand" or row.evidence.get("named_by_him") is True


def protected_by_hand(key: str, rows: Iterable[LedgerRow], settings: Mapping[str, Any], *, now_day: dt.date,
                      window: Sequence[dt.date] = ()) -> set[str]:
    """The directions (``"looser"``, ``"tighter"``) this review may NOT step ``key`` in, because the operator (or anyone else
    outside the review) set it. The LATEST protected change of the key decides: the opposite of its direction is blocked; a change of
    unknown direction blocks both. A later change by him the other way moves the block with it.

    **Two classes (the coordinator's reading of 22 Nov 2026, built as option B; reversible by :data:`TRIAL_ROWS_PROTECTED_FOR_EVER`,
    for the operator to confirm in the morning).**

    * A change he decided BY NAME is protected **for ever**: the 44.3 (his line 12, 21 Nov 19:00:26 ET: "Okay, I approve 1. ...
      Okay, you can do it."), and any later change he makes by hand (a `hand` row, found by the settings diff).
    * The 18 Nov lenient trial rows (and 19 Nov 06:17 ET, and shadow auto-promotion's writes) get the normal 10-session window. The
      bot set them under his 18 Nov 14:18 ET words "and just try making the rules more lenient so that it trades will know which is
      good and which is bad, right?" and "every day at the end of the day we'll make sure that we tune it": they are meant to be
      tuned daily, so the review may tighten them once they leave the window (and inside it, only the opposite of its own direction is
      blocked, as for any change). Protecting them for ever would stop the step aimed at the losses (his 19:44:20 ET "update the
      parameters") on `signal_desk_macd_cross_floor`, the desk RSI lines and `macd_rsi_rsi_high`.

    A value that stands in `config.ACKNOWLEDGED_SHADOW_ROWS` with a dated reason and has NO ledger row of any date is his decision too,
    direction unknown: both directions are blocked. A key that has any outside row, in or out of the window, never falls back to it
    (a trial row that left the window must not come back as an unbounded block). ``window`` is the 10 sessions that end at the run's day."""
    from tbot.config import ACKNOWLEDGED_SHADOW_ROWS

    outside = [r for r in rows if r.key == key and r.kind in OPERATOR_KINDS and _row_day(r) <= now_day]
    first = window[0] if window else now_day
    eligible = [r for r in outside if is_named_by_him(r) or _row_day(r) >= first]
    blocked: set[str] = set()
    if eligible:
        latest = max(eligible, key=lambda r: (_row_day(r), r.proposed_at))
        if latest.intent == "looser":
            blocked.add("tighter")
        elif latest.intent == "tighter":
            blocked.add("looser")
        else:
            blocked.update(("looser", "tighter"))
        return blocked
    ack = ACKNOWLEDGED_SHADOW_ROWS.get(key)
    if not outside and ack is not None and settings.get(key) == ack[0] and type(settings.get(key)) is type(ack[0]):
        blocked.update(("looser", "tighter"))
    return blocked


@dataclass(frozen=True, slots=True)
class StepContext:
    day: dt.date
    settings: Mapping[str, Any]
    ledger: Sequence[LedgerRow]
    verdicts: Mapping[str, Verdict]
    window: Sequence[dt.date]
    practice: Mapping[tuple[str, dt.date], DayPractice]
    degraded: bool = False
    held: frozenset[str] = frozenset()


def _rollback(key: str, old: Any) -> str:
    import json

    return f"python -m tbot.storage.config_sync --set {key}={json.dumps(old)}"


def _step_blocker(strategy: str, mine: Sequence[LedgerRow], ctx: StepContext) -> NoStep | None:
    """A reason this strategy gets NO step today, whatever the day's conditions: (1) a `setting` step of it is written but not live
    yet (no second step until a boot has read it or it is abandoned); (2) a step of it was already APPLIED for this very day (his rule:
    one rule, one step, a day; a run made the next morning for the day before must not add a second one, and a DIFFERENT rule is for
    the next day: fix round 2, review note N-b)."""
    in_flight = [r for r in mine if r.kind == "setting" and r.state in ("planned", "written")]
    if in_flight:
        ids = ", ".join(r.change_id for r in in_flight)
        return NoStep(strategy, f"a change ({ids}) is written but not live yet: no second step on this strategy until a boot "
                                "has read it or it is abandoned")
    today = ctx.day.isoformat()
    done = [r for r in mine if r.kind == "setting" and r.day == today and r.state in ("live", "not_live", "reversed")]
    if done:
        ids = ", ".join(r.change_id for r in done)
        return NoStep(strategy, f"a step ({ids}) was already applied for this day: one step a day for a strategy; a different rule is "
                                "loosened the next day")
    return None


def choose_step(strategy: str, conditions: Sequence[Condition], ctx: StepContext) -> StepProposal | NoStep:
    """The day's one step for ``strategy`` on a NO-PRACTICE-TRADE day, or why there is none (his 19:40:04 rule).

    Conditions are walked most-refusing first. A condition with no dial is reported, not replaced. A key is skipped, with the
    reason, when: it is denied or off the allow-list; it has no room to loosen; its (key, direction) failed in the window (the last
    10 sessions: a block does not last longer); a live step of this key is not judged yet; the operator set it by hand (the opposite
    direction is never stepped, for ever); another change of this strategy is written but not live; it is held; or the step could
    turn no bar into a signal (an upper bound of zero). A DIFFERENT key may still be stepped while a step is pending."""
    settings = ctx.settings
    if settings.get(f"{strategy}_mode") == "act":
        return NoStep(strategy, "it runs in act mode, so it is a paper strategy: its settings need the operator's word")
    if settings.get(f"{strategy}_enabled") is False:
        return NoStep(strategy, "the operator turned its `_enabled` row off; this review never switches a strategy off or on")
    if ctx.degraded:
        return NoStep(strategy, "the day is degraded (under half of its minutes usable): facts only, no step")
    mine = [r for r in ctx.ledger if r.strategy == strategy]
    blocker = _step_blocker(strategy, mine, ctx)
    if blocker is not None:
        return blocker
    failed = _failed_in_window(mine, ctx.verdicts, ctx.window)
    no_lever: list[str] = []
    blocked: list[str] = []
    code_items: list[str] = []
    for cond in conditions:
        if not cond.keys:
            line = f"{cond.cid} (n={cond.count}): {cond.no_lever_reason}"
            no_lever.append(line)
            code_items.append(f"{strategy}: {cond.label} ({cond.cid}, n={cond.count}) has no shadow dial; {cond.no_lever_reason}")
            continue
        for key in cond.keys:
            skip = _why_not_this_key(strategy, key, "looser", cond, ctx, failed, mine)
            if skip is not None:
                blocked.append(f"{key}: {skip}")
                continue
            old = settings[key]
            new = er.next_value(key, old, "looser")
            assert new is not None
            lo, hi, _step, where = er.key_grid(key)
            reach = cond.reach.get(key)
            sign = er.LOOSER_SIGN[key]
            return StepProposal(
                strategy=strategy, key=key, old=old, new=new, intent="looser", condition=cond.cid,
                condition_count=cond.count,
                reason=(f"no practice trade today; the condition that refused most with a dial is {cond.label} (n={cond.count}); "
                        f"one grid step of `{key}` ({where})"),
                expected_effect=("more bars or views pass this condition"
                                 + (f"; at most {reach} of today's bars (an upper bound)" if reach is not None else
                                    "; how many is not counted for this key")),
                looser_sign=sign, cite=f"LOOSER_SIGN[{key!r}] = {sign:+d} in tbot.research.eod_review",
                evidence={"label": "I", "condition": cond.cid, "count": cond.count, "reach": reach,
                          "grid": [lo, hi], "no_lever": no_lever, "blocked": blocked},
                rollback=_rollback(key, old), skipped=tuple(blocked))
    reason = "no step is possible today"
    if no_lever and not blocked:
        reason = "the conditions that refused it have no shadow dial"
    elif blocked and not no_lever:
        reason = "every dial that could help is blocked"
    elif blocked and no_lever:
        reason = "the conditions that refused it have no shadow dial, and the dials that could help are blocked"
    elif not conditions:
        reason = "no refusal condition was recorded for it today"
    return NoStep(strategy, reason, tuple(no_lever), tuple(blocked), tuple(code_items))


def _failed_in_window(mine: Sequence[LedgerRow], verdicts: Mapping[str, Verdict],
                      window: Sequence[dt.date]) -> set[tuple[str, str]]:
    """The (key, intent) pairs of ``mine`` that were tried and failed INSIDE the look-back: a failed verdict whose session (the day
    it was judged, or the day it was reversed, or the day it was proposed) is one of the window's days. His rule is "the last 10
    days", not for ever (fix round, B3)."""
    first = window[0] if window else None
    out: set[tuple[str, str]] = set()
    for row in mine:
        verdict = verdicts.get(row.change_id)
        if verdict is None or verdict.verdict not in FAILED or row.intent not in ("looser", "tighter"):
            continue
        tried = verdict.session or _row_day(row)
        if first is not None and tried < first:
            continue
        out.add((row.key, row.intent))
    return out


def _unjudged_keys(mine: Sequence[LedgerRow], verdicts: Mapping[str, Verdict]) -> set[str]:
    """The keys with a `setting` step that is live and not judged yet (pending or too little evidence)."""
    out: set[str] = set()
    for row in mine:
        if row.kind != "setting" or row.state != "live":
            continue
        verdict = verdicts.get(row.change_id)
        if verdict is None or verdict.verdict in OPEN_VERDICTS:
            out.add(row.key)
    return out


def _why_not_this_key(strategy: str, key: str, direction: str, cond: Condition, ctx: StepContext,
                      failed: set[tuple[str, str]], mine: Sequence[LedgerRow]) -> str | None:
    if er.is_denied(key) or key not in er.shadow_allow_list() or key not in er.LOOSER_SIGN:
        return "not a shadow setting this review may move (deny list or off the allow-list)"
    if key in ctx.held:
        return "held by the operator"
    current = ctx.settings.get(key)
    if not isinstance(current, int | float) or isinstance(current, bool):
        return "the value the bot runs on could not be read"
    if er.next_value(key, current, direction) is None:
        lo, hi, _s, _w = er.key_grid(key)
        return f"no room to go {direction}: it is at the end of its grid ({lo:g} to {hi:g})"
    if key in _unjudged_keys(mine, ctx.verdicts):
        return "a live step of this key is not judged yet: it waits for its first full session (a different rule may be loosened)"
    if (key, direction) in failed:
        return "a step of this key in this direction was tried in the last 10 sessions and did not work"
    protected = protected_by_hand(key, ctx.ledger, ctx.settings, now_day=ctx.day, window=ctx.window)
    if direction in protected:
        return ("this value was set outside this review (his own decision for ever, a trial row for the 10-session window); this "
                "review never reverses a hand change")
    reach = cond.reach.get(key, None)
    if reach is not None and reach == 0:
        return "a step could turn none of today's bars into a signal (an upper bound of zero)"
    return None


# --------------------------------------------------------------------------- 6. a losing streak, and the day's decision
TIGHTEN_KEYS: dict[str, dict[str, str]] = {
    # strategy -> {"signal/side marker": key}. A tighter value lets less through: the drive's trigger up, RSI lines toward the
    # middle's far side, the cross floor down (LOOSER_SIGN of each key says which way, and `next_value` follows it).
    "opening_drive": {"*": "opening_drive_move_threshold"},
    "macd_rsi": {"P": "macd_rsi_rsi_high", "C": "macd_rsi_rsi_low"},
    "signal_desk": {"macd_cross": "signal_desk_macd_cross_floor", "mean_reversion:P": "signal_desk_mean_reversion_rsi_high",
                    "mean_reversion:C": "signal_desk_mean_reversion_rsi_low"},
}
"""The key a step aimed at the LOSSES moves, by the side or signal that lost the most (the same choices as `eod_review._choose`)."""


def losing_streak(practice: Mapping[tuple[str, dt.date], DayPractice], strategy: str, window: Sequence[dt.date],
                  sessions: int = er.LOSING_STREAK_SESSIONS) -> list[dt.date]:
    """The last ``sessions`` TRADED sessions of ``strategy`` in the window when each of them lost (a net under zero); else
    ``[]``. A session with no practice trade is skipped, not counted as a loss (the operator's 19:44:20 rule is about "losing
    days in a row" of a strategy that trades)."""
    traded = [d for d in window if (strategy, d) in practice and practice[(strategy, d)].traded]
    last = traded[-sessions:]
    if len(last) == sessions and all(practice[(strategy, d)].net < 0 for d in last):
        return last
    return []


def worst_group(strategy: str, rows: Sequence[Any]) -> str | None:
    """The side or signal of ``strategy`` that lost the most over ``rows`` (graded, independent, risk-allowed OR what-if for the
    strategies that count them): ``"C"`` or ``"P"`` (right), or a desk ``"signal:right"`` marker. ``None`` when nothing lost."""
    from tbot.learning.shadow import independent_rows

    mine = [r for r in rows if (er.strategy_of_row(r) == strategy
                                 or (strategy == "signal_desk" and r.signal in er.DESK_BELOW_BAR_SIGNALS))
            and er.is_graded(r) and (r.risk_allowed or strategy in WHAT_IF_COUNTS_FOR)]
    totals: dict[str, float] = {}
    for r in independent_rows(mine):
        right = str(r.right).upper()[:1]
        if strategy == "signal_desk":
            base = str(r.signal or "").replace("_below_bar", "").replace("_inverted", "")
            marker = base if base == "macd_cross" else f"{base}:{right}"
        elif strategy == "macd_rsi":
            marker = right
        else:
            marker = "*"
        totals[marker] = totals.get(marker, 0.0) + (r.pnl_dollars or 0.0)
    if not totals or min(totals.values()) >= 0:
        return None
    return min(totals, key=lambda k: totals[k])


def choose_tighten(strategy: str, streak: Sequence[dt.date], marker: str | None, ctx: StepContext) -> StepProposal | NoStep:
    """A step aimed at the losses after a losing streak (his 19:44:20 words: "update the parameters", "Not stopping it")."""
    text = f"it lost on each of its last {len(streak)} traded sessions ({', '.join(d.isoformat() for d in streak)})"
    table = TIGHTEN_KEYS.get(strategy, {})
    key = table.get(marker or "") or table.get("*")
    if key is None:
        return NoStep(strategy, f"{text}, but the side or signal that lost could not be read, so no key is named",
                      code_items=(f"{strategy}: {text}; no dial is named for losses from {marker or 'an unknown source'}",))
    cond = Condition("losses", f"losses from {marker or 'the strategy'}", len(streak), (key,), {key: None})
    mine = [r for r in ctx.ledger if r.strategy == strategy]
    skip = _why_not_this_key(strategy, key, "tighter", cond, ctx, _failed_in_window(mine, ctx.verdicts, ctx.window), mine)
    if skip is not None:
        return NoStep(strategy, f"{text}; the step aimed at the losses is blocked: {key}: {skip}", blocked=(f"{key}: {skip}",))
    old = ctx.settings[key]
    new = er.next_value(key, old, "tighter")
    assert new is not None
    lo, hi, _s, where = er.key_grid(key)
    sign = er.LOOSER_SIGN[key]
    return StepProposal(
        strategy=strategy, key=key, old=old, new=new, intent="tighter", condition="losses", condition_count=len(streak),
        reason=f"{text}; one grid step of `{key}` ({where}) aimed at the side that lost ({marker or 'all'})",
        expected_effect="fewer of the same losing entries", looser_sign=sign,
        cite=f"LOOSER_SIGN[{key!r}] = {sign:+d} in tbot.research.eod_review",
        evidence={"label": "I", "streak": [d.isoformat() for d in streak], "marker": marker, "grid": [lo, hi]},
        rollback=_rollback(key, old))


def decide(strategy: str, *, today: DayPractice, conditions: Sequence[Condition], ctx: StepContext,
           marker: str | None = None) -> StepProposal | NoStep:
    """The one decision for ``strategy`` on ``ctx.day`` (his 19:40:04 and 19:44:20 rules):

    * a day with NO practice trade loosens one step (a different rule than any failed or pending one), or says why it cannot. It
      never tightens, whatever the strategy did on earlier days (fix round B2: a streak that was completed days ago tightened on
      every later no-trade day);
    * a day that traded and COMPLETES (or extends) a losing streak of its last three traded sessions gets a step aimed at the
      losses, never a failed step of the last 10 days and never a key whose step is not judged yet; it is never a switch-off;
    * any other day that traded is a keep. **Not built, said plainly (review S6):** his words say the review "loosens, tightens or
      keeps" once the strategy trades. The tighten branch is the streak step above; a loosen step on a day that traded is not built,
      because his rules do not say which dial or on what evidence. The day record says "keep" and shows the ten sessions."""
    settings = ctx.settings
    if settings.get(f"{strategy}_mode") == "act" or settings.get(f"{strategy}_enabled") is False or ctx.degraded:
        return choose_step(strategy, conditions, ctx)          # the same three refusals, in one place
    if not today.traded:
        return choose_step(strategy, conditions, ctx)
    streak = losing_streak(ctx.practice, strategy, [d for d in ctx.window if d <= ctx.day])
    if streak and streak[-1] == ctx.day:
        blocker = _step_blocker(strategy, [r for r in ctx.ledger if r.strategy == strategy], ctx)
        if blocker is not None:
            return blocker
        return choose_tighten(strategy, streak, marker, ctx)
    return NoStep(strategy, f"it traded today ({today.label}, n={today.n}) and has no losing streak: keep; the ten sessions "
                            "are in the table")


# --------------------------------------------------------------------------- 7. the seed, and the boot check
def _seed(day: str, hhmm: str, strategy: str, key: str, old: float, new: float, intent: str, why: str, *,
          named: bool = False) -> dict[str, Any]:
    stamp = dt.datetime.combine(dt.date.fromisoformat(day), dt.time.fromisoformat(hhmm), tzinfo=ET)
    return {"change_id": f"seed-{day}-{key}", "kind": "retro", "strategy": strategy, "key": key, "old": old, "new": new,
            "intent": intent, "looser_sign": er.LOOSER_SIGN.get(key), "condition": "operator decision", "reason": why,
            "expected_effect": "as he stated", "check_after_sessions": 1,
            "rollback": f"python -m tbot.storage.config_sync --set {key}={old}",
            "evidence": {"label": "O", "seed": True, "named_by_him": named}, "proposed_at": stamp, "by": "operator", "day": day}


_W18 = ("set by hand on 18 Nov 2026 at 14:19 ET under his words of 14:18 ET: \"try making the rules more lenient so that it "
        "trades ... It should trade all day, with whatever data\" (CLAUDE.md DESK-SHADOW-BAR); seeded from the record, not from a ledger row")
SEED_CHANGES: tuple[dict[str, Any], ...] = (
    _seed("2026-11-18", "14:19", "macd_rsi", "macd_rsi_rsi_low", 30.0, 45.0, "looser", _W18),
    _seed("2026-11-18", "14:19", "macd_rsi", "macd_rsi_rsi_high", 70.0, 55.0, "looser", _W18),
    _seed("2026-11-18", "14:19", "macd_rsi", "macd_rsi_adx_flat", 20.0, 5.0, "looser", _W18),
    _seed("2026-11-18", "14:19", "macd_rsi", "macd_rsi_cooloff_min", 15.0, 0.0, "looser", _W18),
    _seed("2026-11-18", "14:19", "macd_rsi", "macd_rsi_last_signal_min", 330.0, 385.0, "looser", _W18),
    _seed("2026-11-18", "14:19", "signal_desk", "signal_desk_mean_reversion_rsi_low", 30.0, 45.0, "looser", _W18),
    _seed("2026-11-18", "14:19", "signal_desk", "signal_desk_mean_reversion_rsi_high", 70.0, 55.0, "looser", _W18),
    _seed("2026-11-19", "06:17", "opening_drive", "shadow_confidence_refusal_max_rows_per_day", 100, 400, "looser",
          "the drive's what-if record runs all day (item 19 H2, 18 Nov 2026), set at 19 Nov 06:17 ET under his 14:18 ET words"),
    _seed("2026-11-19", "06:17", "signal_desk", "signal_desk_macd_cross_floor", 0.0, 0.2, "looser",
          "the correction of the wrong-way row of 18 Nov 14:19 ET: the code ADDS the floor to a cross's strength, so 0.0 was the "
          "strictest value (CLAUDE.md, correction to the 14:19 ET shadow settings)"),
    _seed("2026-11-21", "19:00", "macd_rsi", "macd_rsi_rsi_low", 45.0, 44.3, "tighter",
          "his line 12, 21 Nov 2026, 19:00:26 ET: \"Okay, I approve 1. For the second question, I didn't understand it. and 12. "
          "Okay, you can do it.\" It moved the RSI line the TIGHT way (LOOSER_SIGN +1), against the bot's advice (n=1); applied at "
          "the wave-2 go-live", named=True),
)
"""The changes of 18 to 21 Nov 2026 that were made by hand, so the first run has a window to read. Seeded once, idempotent by
`change_id`, `kind` ``retro``, by the operator: never judged as failed and never reversed by this review. The 18 Nov wrong-way
floor row (0.20 -> 0.0, reversed 19 Nov 06:17) is left out: its correction is what stands. Times are the times of the record."""


DAILY_RESTART = dt.time(6, 0)
"""The bot's own restart, every trading day at 06:00 Eastern (the launchd job; the operator's deployment, not the exchange calendar).
Used only as a FALLBACK when the ledger holds no `process start` row after a write (:func:`reconcile_live`), and said so."""


def scheduled_restart_after(after: dt.datetime) -> dt.datetime:
    """The next scheduled bot restart strictly after ``after``: ``DAILY_RESTART`` Eastern on the first TRADING day (the exchange
    calendar: a weekend or a holiday has none) whose 06:00 is later than ``after``."""
    day = after.astimezone(ET).date()
    for _ in range(14):
        if is_trading_day(day):
            stamp = dt.datetime.combine(day, DAILY_RESTART, tzinfo=ET)
            if stamp > after:
                return stamp
        day += dt.timedelta(days=1)
    raise ValueError(f"no trading day within 14 days after {after}")


def _first_start_after(written_at: dt.datetime, latest_start: dt.datetime | None,
                       starts: Sequence[dt.datetime] | None) -> tuple[dt.datetime | None, str]:
    """``(the instant of the FIRST start of the bot after ``written_at``, where that came from)``, or ``(None, "")`` when no start
    after the write can be shown.

    1. **The durable record:** the first `process start` row (`capability_event`) after the write. It survives later restarts, which
       the lock file's time does not (the bot restarts every day, so by the time a run is made the lock file may name a start days
       after the step went live: fix round 2, V-1).
    2. **No such row** (the record is off, or empty): the first start is NOT known. It is the next scheduled 06:00 ET restart of a
       trading day, or the lock file's time when that is earlier, and only when the lock file's time is after the write (the bot has
       started since). This is an assumption, and the detail says so."""
    after = sorted(b for b in (starts or ()) if b > written_at)
    if after:
        return after[0], "recorded: the bot's own `process start` row in the ledger (capability_event)"
    if latest_start is None or latest_start <= written_at:
        return None, ""
    scheduled = scheduled_restart_after(written_at)
    return (min(latest_start, scheduled),
            "no durable record of a start after the write (no `process start` row): the next scheduled 06:00 ET restart of a "
            "trading day, or the lock file's time when that is earlier; assumed, not shown")


def reconcile_live(rows: Iterable[LedgerRow], boot_time: dt.datetime | None, settings: Mapping[str, Any], *,
                   boots: Sequence[dt.datetime] | None = None) -> list[tuple[str, str, dict[str, Any]]]:
    """``(change_id, event, detail)`` for each `written` change a boot has read since: ``live`` when the cache holds exactly the
    new value (same type), else ``not_live`` with what the cache holds. The ``boot`` of the detail is the FIRST start of the bot after
    the write (:func:`_first_start_after`), never the latest one; ``boot_source`` says where it came from. ``boot_time`` is the bot's
    latest start (the lock file's time) and ``boots`` the durable record of its starts; both ``None`` means nothing is decided
    (unknown is not "live")."""
    out: list[tuple[str, str, dict[str, Any]]] = []
    for row in rows:
        if row.state != "written" or row.kind not in ("setting", "retro") or row.written_at is None:
            continue
        boot, source = _first_start_after(row.written_at, boot_time, boots)
        if boot is None:
            continue
        have = settings.get(row.key)
        base = {"boot": boot.astimezone(dt.UTC).isoformat(), "boot_source": source}
        if type(have) is type(row.new) and have == row.new:
            out.append((row.change_id, "live", {**base, "verified": "the settings cache holds the new value; not verified by a boot line"}))
        else:
            out.append((row.change_id, "not_live", {**base, "cache_value": have, "expected": row.new}))
    return out


def stale_proposals(rows: Iterable[LedgerRow], day: dt.date) -> list[str]:
    """Change ids of `setting` rows still only `proposed` from an EARLIER day: never applied, so superseded by today's run."""
    return [r.change_id for r in rows if r.kind == "setting" and r.state == "proposed" and r.day < day.isoformat()]


# --------------------------------------------------------------------------- 8. the other two writers of shadow keys
def strategy_of_key(key: str) -> str | None:
    """The shadow strategy a shadow key belongs to (by its own name), or ``None``."""
    for prefix, strategy in (("opening_drive", "opening_drive"), ("shadow_confidence_refusal", "opening_drive"),
                             ("macd_rsi", "macd_rsi"), ("signal_desk", "signal_desk")):
        if key.startswith(prefix):
            return strategy
    return None


def watched_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """The values of every key this review may name, and each shadow strategy's mode: what the day-over-day diff compares."""
    keys = set(er.shadow_allow_list()) | {f"{s}_mode" for s in er.SHADOW_STRATEGIES}
    return {k: settings[k] for k in sorted(keys) if k in settings}


def _intent(key: str, old: Any, new: Any) -> str:
    sign = er.LOOSER_SIGN.get(key)
    try:
        moved = (float(new) - float(old)) * (sign or 0)
    except (TypeError, ValueError):
        return "operator"
    if not sign or moved == 0:
        return "operator"
    return "looser" if moved > 0 else "tighter"


def detect_hand_changes(previous: Mapping[str, Any] | None, current: Mapping[str, Any], rows: Iterable[LedgerRow], *,
                        day: dt.date, at: dt.datetime) -> list[dict[str, Any]]:
    """Changes found by the day-over-day settings diff that have no ledger row of their own (a hand-run `config_sync --set` bypasses
    the ledger; this is the only enforcement of "a row before every change"). ``previous`` is the watched values at the last run
    (``None`` on the first run: nothing can be said, and nothing is invented). A key that changed to the value of the LATEST ledger
    row of that key (kind `setting`, `retro` or `auto`, `written` or `live`) is documented. **Not any value an older row once wrote**
    (fix round, S3: when he ran a step's own rollback line, 0.214 back to 0.2, the old value was in the ledger as the 19 Nov seed's
    new value, so no `hand` row was written and the direction he turned away from stayed open). The rest are `hand` rows, direction
    from `LOOSER_SIGN`, so the review never reverses them (:func:`protected_by_hand`), and :func:`reversals_by_hand` names the step
    his change undid."""
    if previous is None:
        return []
    latest: dict[str, tuple[dt.datetime, Any]] = {}
    for r in rows:
        if r.state not in ("written", "live") or r.kind not in ("setting", "retro", "auto"):
            continue
        stamp = r.written_at or r.proposed_at
        if r.key not in latest or stamp >= latest[r.key][0]:
            latest[r.key] = (stamp, r.new)
    out: list[dict[str, Any]] = []
    for key, new in current.items():
        if key not in previous or (previous[key] == new and type(previous[key]) is type(new)):
            continue
        if key.endswith("_mode"):
            strategy = key.removesuffix("_mode")
        else:
            strategy = strategy_of_key(key) or ""
        documented = latest.get(key)
        if not strategy or (documented is not None and type(documented[1]) is type(new) and documented[1] == new):
            continue
        old = previous[key]
        out.append({
            "change_id": f"hand-{day.isoformat()}-{key}", "kind": "hand", "strategy": strategy, "key": key, "old": old, "new": new,
            "intent": _intent(key, old, new), "looser_sign": er.LOOSER_SIGN.get(key), "condition": "found by the settings diff",
            "reason": "the settings differ from the last run and no ledger row covers them: made by hand, or by another writer",
            "expected_effect": "unknown", "check_after_sessions": 1,
            "rollback": f"python -m tbot.storage.config_sync --set {key}={old!r}".replace("'", '"'),
            "evidence": {"label": "M", "found_by": "settings diff"}, "proposed_at": at, "by": "unknown", "day": day.isoformat()})
    return out


def reversals_by_hand(rows: Iterable[LedgerRow], change: Mapping[str, Any]) -> list[tuple[str, str]]:
    """``(stepped change id, hand change id)`` for the step a hand change undid: the most recent `setting` step of the same key that
    is `written`, `live` or `not_live` and whose NEW value is the value the hand change moved AWAY from. The script appends a
    `reversed` event to it (that verdict was dead code before: nothing ever wrote the event), so the step counts as failed for its
    window and is never proposed again there. At most one step, and none when no step wrote that value."""
    old = change.get("old")
    candidates = [r for r in rows if r.key == change.get("key") and r.kind == "setting" and r.state in ("written", "live", "not_live")
                  and type(r.new) is type(old) and r.new == old]
    if not candidates:
        return []
    latest = max(candidates, key=lambda r: (r.written_at or r.proposed_at, r.change_id))
    return [(latest.change_id, str(change["change_id"]))]


def auto_changes(table_rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Ledger changes for the rows shadow auto-promotion wrote (`strategy_parameter_auto_promotion`; the second automatic writer of
    shadow keys, 0 rows so far). ``kind`` is `auto`: it acknowledges nothing (that mechanism has its own record) and is never
    reversed by this review. Idempotent by the table's own id."""
    out: list[dict[str, Any]] = []
    for row in table_rows:
        applied = row.get("applied_at")
        try:
            stamp = dt.datetime.fromisoformat(str(applied))
        except (TypeError, ValueError):
            continue
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            continue
        key = str(row.get("key") or "")
        try:
            old, new = float(row.get("old_value")), float(row.get("new_value"))
        except (TypeError, ValueError):
            continue
        out.append({
            "change_id": f"auto-{row.get('id')}", "kind": "auto", "strategy": str(row.get("strategy") or ""), "key": key, "old": old,
            "new": new, "intent": _intent(key, old, new), "looser_sign": er.LOOSER_SIGN.get(key), "condition": "shadow auto-promotion",
            "reason": (f"shadow auto-promotion wrote this row ({row.get('independent_n')} independent shadow trades, "
                       f"its floor is 5); recorded here so the ten-session look-back and the never-reverse rule see it"),
            "expected_effect": "as its candidate test measured", "check_after_sessions": 1,
            "rollback": f"python -m tbot.storage.config_sync --set {key}={old}", "evidence": {"label": "M", "source": "audit table"},
            "proposed_at": stamp, "by": "shadow_auto_promotion", "day": stamp.astimezone(ET).date().isoformat()})
    return out


def reconcile_planned(rows: Iterable[LedgerRow], settings: Mapping[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    """A `planned` row whose applier stopped between the plan and the write (a crash, a lost connection) is reconciled against
    the settings cache: the new value stands (exact value and type) -> ``written`` (the write did happen); otherwise
    ``abandoned``. Two stores (the ledger and the settings table) are not one transaction: this is how they are brought together."""
    out: list[tuple[str, str, dict[str, Any]]] = []
    for row in rows:
        if row.kind != "setting" or row.state != "planned":
            continue
        have = settings.get(row.key)
        if type(have) is type(row.new) and have == row.new:
            out.append((row.change_id, "written", {"reconciled": "the settings cache holds the new value"}))
        else:
            out.append((row.change_id, "abandoned", {"reconciled": "the settings cache does not hold the new value", "cache_value": have}))
    return out
