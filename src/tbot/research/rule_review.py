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

6. **The money lens (22 Nov 2026, his 11:55:47 ET words: "if working good else if not worked and you already made that change and it
   didnt work you can try in a diffeent way. and if a rule is working and making money never mess it").** :class:`DayMoney` is a
   second per-session record, beside :class:`DayPractice` (whose ``n`` and ``net`` answer "did it trade" and do not move):
   own and what-if rows never added together, the desk's ``_inverted`` mirror rows reported apart and never counted, the drive's
   experiment arms left out by name, rows graded by the old window left out and counted. :func:`judge_money` writes a SECOND verdict
   (``money_ok`` or ``money_lost``) once, when its window closes. :func:`profit_lock` keeps a strategy in profit out of rule 6.
   Both use :func:`window_money`: one definition of "money".

Not claimed: that looser rules give good trades. Every verdict is labelled with its n and "noisy" (under 10) or "insufficient"
(under 30). A step on one day's refusals is a hypothesis, not a finding. A money verdict is a hypothesis too: modelled dollars,
before fees, one regime, and no row says which setting let a trade through.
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
from tbot.research import pnl_summary as pnl
from tbot.research import practice_splits as ps
from tbot.research.promotion_freeze import Freeze
from tbot.storage.shadow import ARM_SIGNALS, RICH_LIFTED_SIGNAL

__all__ = [
    "CONDITION_KEYS",
    "EXPERIMENT_SIGNALS",
    "FAILED",
    "FINAL_AFTER_CLOSE",
    "MONEY_FAILED",
    "MONEY_TERMINAL",
    "MONEY_WINDOW_SESSIONS",
    "NO_KEY_REASONS",
    "OPEN_VERDICTS",
    "PAPER_HELD_KEYS",
    "PAPER_PROPOSAL_KEYS",
    "PROFIT_LOCK_COVERS_LOOSEN",
    "PROFIT_LOCK_MIN_TRADES",
    "SEED_CHANGES",
    "TAIL_MINUTES",
    "TERMINAL",
    "TIGHTEN_KEYS",
    "WINDOW_SESSIONS",
    "Condition",
    "DayMoney",
    "DayPractice",
    "EvidenceReading",
    "Finality",
    "MoneySample",
    "MoneyVerdict",
    "NoStep",
    "PaperProposal",
    "ProfitLock",
    "StepContext",
    "StepProposal",
    "Verdict",
    "build_split_inputs",
    "choose_step",
    "choose_tighten",
    "day_finality",
    "day_money",
    "decide",
    "degraded_session_days",
    "desk_conditions",
    "drive_conditions",
    "judge_changes",
    "judge_money",
    "losing_streak",
    "macd_conditions",
    "minimum_run_time",
    "money_event_detail",
    "money_noise",
    "money_text",
    "morning_retry_time",
    "named_by_him_rows",
    "next_session_after",
    "paper_proposals",
    "profit_lock",
    "protected_by_hand",
    "reconcile_live",
    "reversals_by_hand",
    "scheduled_restart_after",
    "sessions_back",
    "split_windows",
    "stale_proposals",
    "widen_items",
    "window_money",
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

MONEY_WINDOW_SESSIONS = 5
"""**One constant, for his word (22 Nov 2026).** How many CLEAN sessions after a loosening step went live the money window holds.
The window closes sooner when the next change of the same strategy is in force. The drive gives about 2 independent windows a
session, the desk about 6 and `macd_rsi` about 0.3 (brief, section 7): five sessions give about 10, 30 and 1.5 trades, and leave five
sessions of the 10-session block inside the look-back. Its default is the bot's reading of "a few days", not his number."""

PROFIT_LOCK_COVERS_LOOSEN = False
"""**One constant, for his word (22 Nov 2026).** False: the profit lock stops only the step aimed at the losses after three losing
traded sessions (rule 6). True: the same lock also stops the loosening of a no-trade day (rule 4). The default is False because
`macd_rsi` trades about once in ten sessions: one lucky winner would otherwise stop its loosening for good, and loosening a strategy
that does not trade is the whole point of rule 4."""

PROFIT_LOCK_MIN_TRADES = 1
"""In profit = at least this many independent trades AND a net above zero over the 10-session look-back. One, not a floor: his 18 Nov
words take the floor off daily tuning, and a floor on the lock would make it apply LESS, which is the opposite of his 22 Nov words. The
noise label in every figure says how thin it is."""

MONEY_TERMINAL = frozenset({"money_ok", "money_lost"})
"""The words of the SECOND verdict. A `verdict` ledger event whose ``detail["verdict"]`` is one of these is written ONCE per change and
kept. They are not in :data:`TERMINAL`, so the code of before this build (and the live bot's `config_sync` door, which reads no verdict)
skips them."""

MONEY_FAILED = frozenset({"money_lost"})
"""A step whose money verdict is one of these is "tried and failed" for its key and direction, for the 10-session look-back."""

EXPERIMENT_SIGNALS = (*ARM_SIGNALS, RICH_LIFTED_SIGNAL)
"""The drive's cost-gate-lifted experiments (LEARN-RICH-SHADOW): not the drive's rule, left out of its money sample by name. They stopped
being written on 22 and 29 Oct 2026; the exclusion keeps old rows and a future run honest."""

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
    "drive.data_not_tradeable": (
        "the cycle's data accuracy was too low to price a trade, or there was no assessment: a data refusal, not the rule saying no, and no "
        "shadow dial moves it"),
    "drive.refire_blocked": "the re-fire gate (a fire already taken today, a re-entry gap, or the same move): not a shadow dial",
    "drive.data_gap": "no bars or no official open reached the drive: a data gap, not a rule",
    "drive.unclassified": "a drive note whose stage this review does not read: not a rule it can name, so no dial",
}
"""Why a condition has no dial. A condition absent from both tables is `no lever: not mapped`."""

DATA_GAP_CONDITIONS = frozenset({"drive.data_not_tradeable", "drive.data_gap", "drive.unknown_clipped", "desk.unknown_reason",
                                 "desk.no_view_unexplained"})
"""Conditions that are missing or unusable DATA, not a rule saying no. The why-no-trade block lists them under "data gaps"; a step is
never taken for one (they carry no dial)."""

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
class DayMoney:
    """One strategy on one session, for MONEY (22 Nov 2026): a second record beside :class:`DayPractice`, which it never replaces.

    **Which rows count, and why** (brief `daily-review-money-verdict-2026-11-22`, section 3.1; on the 10 sessions 9 to 20 Nov these
    four rules turn the drive from +$9 to -$371 and the desk from +$59 to -$62):

    * only graded rows, outside degraded windows (CLAUDE.md section 5);
    * **own** = risk-allowed rows of the strategy's exact tags. **what-if** = the drive's confidence-refused and risk-refused rows
      (its :data:`EXPERIMENT_SIGNALS` left out by name and counted in ``experiment_rows``), the desk's PLAIN ``<tag>_below_bar`` rows,
      and nothing for `macd_rsi` (a what-if row is not its trade);
    * the desk's ``_inverted`` MIRROR rows are the opposite bet on the same contract: reported apart in ``mirror_n`` and
      ``mirror_net``, never counted;
    * rows with ``PredictionRow.graded_before_hold_ended`` (the old grading window, LEARN-5) are left out of every count and
      counted in ``old_window_rows`` (raw rows) and ``old_window_n`` (independent windows the old rule carried: the cut re-sweeps, so
      this is NOT "windows left out").

    **The order is fixed: cut the old-window rows FIRST, THEN take the independent windows.** A sweep first and a cut after loses
    the fresh row that an early-graded row overlaps (on the real ledger the drive reads -$21 that way and -$371 the other way). The
    figure is fragile either way: the greedy sweep re-selects every later window when one early row goes, and on 19 Nov seven
    flagged rows of 94 move the desk from -$170 to +$100 while its 94 raw rows sum to -$3,077. So the raw figures are kept beside
    the sweep (``*_raw_n``, ``*_raw_net``: the COUNTED rows of the session, one row each, no sweep), and the profit lock needs both.

    ``own_*`` and ``what_if_*`` are independent windows of one session (`independent_rows`) and are never added together:
    :func:`window_money` reports BOTH bases and takes ONE of them for a verdict. A ``None`` raw figure is unknown (an older caller).
    Every dollar is modelled and holds no fee ("before fees")."""

    strategy: str
    day: dt.date
    own_n: int
    own_wins: int
    own_net: float
    what_if_n: int
    what_if_wins: int
    what_if_net: float
    mirror_n: int = 0
    mirror_net: float = 0.0
    old_window_n: int = 0
    old_window_rows: int = 0
    experiment_rows: int = 0
    own_raw_n: int | None = None
    own_raw_net: float | None = None
    what_if_raw_n: int | None = None
    what_if_raw_net: float | None = None
    mirror_wins: int = 0
    own_values: tuple[float, ...] | None = None
    """The dollars of each of the session's own independent windows (MONEY-FIGURES, 25 Nov 2026), so a standard error can be printed
    beside their sum. ``None`` = not recorded (a record built by hand or by an older caller): unknown, never an empty tuple.
    Display only: nothing decides from it."""
    what_if_values: tuple[float, ...] | None = None
    """The same for the what-if windows."""

    @property
    def n(self) -> int:
        """The session's independent trades on ITS basis (own if any, else what-if for the drive and the desk): what the losing
        streak reads. Never own and what-if added."""
        return self.own_n if self.own_n > 0 else (self.what_if_n if self.strategy in WHAT_IF_COUNTS_FOR else 0)

    @property
    def net(self) -> float:
        return self.own_net if self.own_n > 0 else (self.what_if_net if self.strategy in WHAT_IF_COUNTS_FOR else 0.0)

    @property
    def traded(self) -> bool:
        return self.n > 0


@dataclass(frozen=True, slots=True)
class DayPractice:
    """One strategy on one session. ``own_*`` are risk-allowed graded rows of the strategy; ``what_if_*`` its counterfactual or
    risk-refused graded rows. Independent windows, never raw rows.

    ``n`` and ``traded`` answer "did it trade" for the FIRST verdict and for rule 4. They count the desk's mirror rows (as a number
    of windows: ``pooled_n``), the drive's experiment arms and rows graded by the old window, and they blend own and what-if rows
    day by day. They are NOT a money figure: ``money`` is (``None`` = not computed; unknown is not zero). Since fix round 1 (22 Nov
    2026) rule 6's losing streak reads ``money`` too.

    **The desk's two streams (F13, 24 Nov 2026).** ``what_if_n/_wins/_net`` of the signal desk are its PLAIN rows
    (``<tag>_below_bar``) and the desk's own refused rows; ``mirror_n/_wins/_net`` are the ``_inverted`` rows, the OPPOSITE bet,
    reported apart and never added. The two were swept into one set of windows, and when a plain row and a mirror row tied the
    sweep kept the one that came first in the input, so the pooled dollars were a fact about the load order (20 Nov: +$205 or
    -$25 on the same rows). No pooled desk money figure exists anywhere in the review now. ``net`` is the desk's plain figure."""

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
    money: DayMoney | None = None
    mirror_n: int = 0
    mirror_wins: int = 0
    mirror_net: float = 0.0
    pooled_n: int | None = None

    @property
    def _what_if_count(self) -> int:
        """The what-if windows that answer "did it trade". For the desk (F13, 24 Nov 2026) ``what_if_*`` hold its PLAIN rows
        only and ``mirror_*`` the opposite bet, and this is the union's window count (``pooled_n``): a count, never a money
        figure, and independent of row order (tied rows are the same interval). Every other strategy: ``what_if_n``."""
        return self.what_if_n if self.pooled_n is None else self.pooled_n

    @property
    def traded(self) -> bool:
        """The operator's "traded or not" (Q1): an own practice trade, or, for the drive and the desk only, a graded what-if row.
        A day with only the desk's mirror rows still counts (open question (a) of F13: the default keeps today's rule)."""
        return self.own_n > 0 or (self.strategy in WHAT_IF_COUNTS_FOR and self._what_if_count > 0)

    @property
    def label(self) -> str:
        if self.own_n > 0:
            return "own"
        if self.strategy in WHAT_IF_COUNTS_FOR and self._what_if_count > 0:
            return "what-if"
        return "none"

    @property
    def n(self) -> int:
        return self.own_n if self.own_n > 0 else (self._what_if_count if self.strategy in WHAT_IF_COUNTS_FOR else 0)

    @property
    def net(self) -> float:
        return self.own_net if self.own_n > 0 else (self.what_if_net if self.strategy in WHAT_IF_COUNTS_FOR else 0.0)


def _is_mirror(signal: str | None) -> bool:
    """A desk what-if signal that is the OPPOSITE bet of its plain twin (``<tag>_inverted_below_bar``)."""
    return bool(signal) and "_inverted_below_bar" in str(signal)


def _without_old_window(rows: Sequence[Any]) -> tuple[list[Any], int, int]:
    """``(graded rows not graded by the old window, independent windows the old sweep carried on them, raw old-window rows)``. The cut
    comes FIRST; the caller sweeps what is left (:class:`DayMoney`)."""
    graded = [r for r in rows if er.is_graded(r)]
    fresh = [r for r in graded if not getattr(r, "graded_before_hold_ended", False)]
    old_windows = sum(1 for r in er.independent_rows_in_total_order(graded) if getattr(r, "graded_before_hold_ended", False))
    return fresh, old_windows, len(graded) - len(fresh)


def _money_rows(kept: Sequence[Any], strategy: str) -> tuple[list[Any], list[Any], list[Any], int]:
    """``(own rows, what-if rows, mirror rows, experiment rows left out)`` of ``strategy`` from rows already outside degraded windows.
    The one place that says which rows are the money sample: :func:`day_money` and :func:`worst_group` both read it."""
    tags = er._tags(strategy)
    own_rows = [r for r in kept if r.signal in tags and r.risk_allowed]
    what_if_rows: list[Any] = []
    mirror_rows: list[Any] = []
    experiments = 0
    if strategy == "opening_drive":
        wanted = [r for r in kept if er.strategy_of_row(r) == strategy and er.kind_of_row(r) == "what_if"]
        what_if_rows = [r for r in wanted if r.signal not in EXPERIMENT_SIGNALS]
        experiments = sum(1 for r in wanted if r.signal in EXPERIMENT_SIGNALS and er.is_graded(r))
    elif strategy == "signal_desk":
        below = [r for r in kept if r.signal in er.DESK_BELOW_BAR_SIGNALS]
        what_if_rows = [r for r in below if not _is_mirror(r.signal)]
        mirror_rows = [r for r in below if _is_mirror(r.signal)]
    return own_rows, what_if_rows, mirror_rows, experiments


def day_money(rows_of_day: Sequence[Any], strategy: str, day: dt.date, windows: Sequence[Any] = ()) -> DayMoney:
    """The money record of ``strategy`` on ``day`` from that day's prediction rows (:class:`DayMoney` says which rows count)."""
    kept = er.drop_degraded([r for r in rows_of_day if r.market_date == day], windows)
    own_rows, what_if_rows, mirror_rows, experiments = _money_rows(kept, strategy)
    own, own_old_n, own_old_rows = _without_old_window(own_rows)
    what_if, wi_old_n, wi_old_rows = _without_old_window(what_if_rows)
    mirror, _mirror_old_n, _mirror_old_rows = _without_old_window(mirror_rows)
    own_n, own_wins, own_net = er._independent_net(own)
    wi_n, wi_wins, wi_net = er._independent_net(what_if)
    mirror_n, mirror_wins, mirror_net = er._independent_net(mirror)
    return DayMoney(strategy, day, own_n, own_wins, own_net, wi_n, wi_wins, wi_net, mirror_n, mirror_net,
                    own_old_n + wi_old_n, own_old_rows + wi_old_rows, experiments,
                    len(own), round(sum(r.pnl_dollars or 0.0 for r in own), 2),
                    len(what_if), round(sum(r.pnl_dollars or 0.0 for r in what_if), 2), mirror_wins,
                    er._independent_values(own), er._independent_values(what_if))


def window_practice(history: Sequence[Any], days: Sequence[dt.date], windows: Sequence[Any] = ()
                    ) -> dict[tuple[str, dt.date], DayPractice]:
    """``{(strategy, day): DayPractice}`` for each shadow strategy and each of ``days``, from ``history`` (every prediction row
    through the last day). **No parameter-version cut:** `eod_review.strategy_samples` is called with no bumps, so the window
    reads trades across versions (the operator's 10-day look-back; plan decision 68). The caller marks each change from the ledger.

    **The desk's what-if rows count** (Q1; fix round 2, V-2): `eod_review.strategy_of_row` names a desk what-if row
    (``<tag>_below_bar``) by its own signal, on purpose, so that no learner counts it as the desk's own record. This review's "traded or
    not" counts them for the desk, as it counts the drive's, so they are added here: independent windows of graded rows outside the
    degraded windows, and the rows dropped as degraded go into ``excluded_rows`` (a session that lost its rows is not a no-trade day).

    Each :class:`DayPractice` also carries ``money`` (:func:`day_money`), the sample the money verdict, the profit lock and the losing
    streak use."""
    out: dict[tuple[str, dt.date], DayPractice] = {}
    rows_by_day: dict[dt.date, list[Any]] = {}
    for row in history:
        rows_by_day.setdefault(row.market_date, []).append(row)
    for day in days:
        samples = er.strategy_samples(history, day, windows, None)
        desk_rows = [r for r in history if r.market_date == day and r.signal in er.DESK_BELOW_BAR_SIGNALS]
        desk_kept = er.drop_degraded(desk_rows, windows)
        desk_graded = [r for r in desk_kept if er.is_graded(r)]
        # F13: the plain rows and the mirror rows are two streams, each swept alone; the union's window COUNT answers "did it trade".
        plain_n, plain_wins, plain_net = er._independent_net([r for r in desk_graded if not _is_mirror(r.signal)])
        mirror_n, mirror_wins, mirror_net = er._independent_net([r for r in desk_graded if _is_mirror(r.signal)])
        union_n, _union_wins, _union_net = er._independent_net(desk_graded)
        today_rows = rows_by_day.get(day, [])
        for strategy, s in samples.items():
            money = day_money(today_rows, strategy, day, windows)
            if strategy == "signal_desk":
                out[(strategy, day)] = DayPractice(
                    strategy, day, s.n, s.wins, s.net, s.what_if_n + plain_n, s.what_if_wins + plain_wins, s.what_if_net + plain_net,
                    s.pending, s.excluded_rows + len(desk_rows) - len(desk_kept), money,
                    mirror_n, mirror_wins, round(mirror_net, 2), s.what_if_n + union_n)
            else:
                out[(strategy, day)] = DayPractice(strategy, day, s.n, s.wins, s.net, s.what_if_n, s.what_if_wins, s.what_if_net,
                                                   s.pending, s.excluded_rows, money)
    return out


def _dollars(value: float) -> str:
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


@dataclass(frozen=True, slots=True)
class BasisFigure:
    """The money of one basis over a set of sessions: independent windows (``n``, ``wins``, ``net``) and the raw counted rows
    (``raw_n``, ``raw_net``; ``None`` = not recorded, which is unknown, not zero)."""

    n: int = 0
    wins: int = 0
    net: float = 0.0
    raw_n: int | None = 0
    raw_net: float | None = 0.0

    @property
    def per_trade(self) -> float | None:
        return self.net / self.n if self.n else None


def _figure(days: Sequence[DayMoney], basis: str) -> BasisFigure:
    """One basis summed over clean sessions. A raw figure is unknown when a session that holds windows did not record it."""
    n = wins = 0
    net = raw_net = 0.0
    raw_n: int | None = 0
    raw_known = True
    for m in days:
        if basis == "own":
            d_n, d_wins, d_net, d_raw_n, d_raw_net = m.own_n, m.own_wins, m.own_net, m.own_raw_n, m.own_raw_net
        else:
            d_n, d_wins, d_net, d_raw_n, d_raw_net = m.what_if_n, m.what_if_wins, m.what_if_net, m.what_if_raw_n, m.what_if_raw_net
        n += d_n
        wins += d_wins
        net += d_net
        if d_raw_n is None or d_raw_net is None:
            raw_known = raw_known and d_n == 0                 # a session with no window has no raw row either
        else:
            raw_n = (raw_n or 0) + d_raw_n
            raw_net += d_raw_net
    if not raw_known:
        return BasisFigure(n, wins, round(net, 2), None, None)
    return BasisFigure(n, wins, round(net, 2), raw_n, round(raw_net, 2))


@dataclass(frozen=True, slots=True)
class MoneySample:
    """The money of one strategy over a set of sessions (:func:`window_money`). **Both bases are always kept** (``own`` and
    ``what_if``); ``basis`` names the ONE a verdict reads: ``own`` (any own independent trade), ``what-if`` (the drive and the desk),
    ``none`` (a money record was read and no basis holds a trade) or ``unknown`` (no clean session with a money record: an older
    caller, or every session degraded; unknown is not zero). ``n``, ``wins`` and ``net`` are the chosen basis's. ``asked`` is how many
    sessions were asked for: the sample reads the CLEAN ones among them."""

    strategy: str
    basis: str
    own: BasisFigure = BasisFigure()
    what_if: BasisFigure = BasisFigure()
    sessions: tuple[dt.date, ...] = ()
    skipped: tuple[dt.date, ...] = ()
    old_window_n: int = 0
    old_window_rows: int = 0
    experiment_rows: int = 0
    mirror_n: int = 0
    mirror_net: float = 0.0
    asked: int = 0
    mirror_wins: int = 0
    own_values: tuple[tuple[dt.date, float], ...] | None = None
    """``(session, dollars)`` of each own independent window of the clean sessions (MONEY-FIGURES, 25 Nov 2026), for the SE.
    ``None`` = a session that holds windows did not record its values: unknown, never a smaller sample. ``BasisFigure`` does NOT
    carry them: ``money_event_detail`` writes it into the change ledger."""
    what_if_values: tuple[tuple[dt.date, float], ...] | None = None

    @property
    def known(self) -> bool:
        return self.basis != "unknown"

    def summary(self, basis: str | None = None) -> pnl.PnlSummary | None:
        """The standard-error summary of ``basis`` (default: the chosen one), clustered on the session, or ``None`` when the values
        were not recorded or the sample is unknown. Display only."""
        which = basis or self.basis
        values = self.own_values if which == "own" else (self.what_if_values if which == "what-if" else None)
        if not self.known or values is None:
            return None
        return pnl.summarize([v for _, v in values], session_keys=[d for d, _ in values], unit="window")

    @property
    def chosen(self) -> BasisFigure:
        return self.own if self.basis == "own" else (self.what_if if self.basis == "what-if" else BasisFigure())

    @property
    def n(self) -> int:
        return self.chosen.n

    @property
    def wins(self) -> int:
        return self.chosen.wins

    @property
    def net(self) -> float:
        return self.chosen.net

    @property
    def per_trade(self) -> float | None:
        return self.chosen.per_trade


def _pooled_values(days: Sequence[DayMoney], basis: str) -> tuple[tuple[dt.date, float], ...] | None:
    """``(session, dollars)`` of every independent window of one basis over the clean sessions, or ``None`` when a session that holds
    windows did not record them (or recorded a different number than it counted): unknown, never a smaller sample."""
    out: list[tuple[dt.date, float]] = []
    for m in days:
        values, count = (m.own_values, m.own_n) if basis == "own" else (m.what_if_values, m.what_if_n)
        if values is None:
            if count:
                return None
            continue
        if len(values) != count:
            return None
        out.extend((m.day, v) for v in values)
    return tuple(out)


def window_money(practice: Mapping[tuple[str, dt.date], DayPractice], strategy: str, days: Iterable[dt.date], *,
                 degraded_days: Collection[dt.date] = (), basis: str | None = None) -> MoneySample:
    """The money sample of ``strategy`` over ``days``: independent windows, no mirror rows, no old-window rows.

    A session in ``degraded_days`` is skipped and named. A session with no money record is not read (unknown is not zero). With no
    clean session the sample is ``unknown``. **Both bases are summed and kept**; the basis a verdict reads is ``own`` when any clean
    session holds an own independent trade, else ``what-if`` (the drive and the desk), else ``none``. Own and what-if rows are never
    added together. The BEFORE side of a verdict passes the AFTER side's ``basis``."""
    asked = list(days)
    clean: list[DayMoney] = []
    used: list[dt.date] = []
    skipped: list[dt.date] = []
    for day in asked:
        entry = practice.get((strategy, day))
        money = None if entry is None else entry.money
        if money is None:
            continue
        if day in degraded_days:
            skipped.append(day)
            continue
        clean.append(money)
        used.append(day)
    if not clean:
        return MoneySample(strategy, "unknown", skipped=tuple(skipped), asked=len(asked))
    own = _figure(clean, "own")
    what_if = _figure(clean, "what-if") if strategy in WHAT_IF_COUNTS_FOR else BasisFigure()
    if basis is None:
        if own.n > 0:
            basis = "own"
        elif what_if.n > 0:
            basis = "what-if"
        else:
            basis = "none"
    elif basis not in ("own", "what-if"):
        basis = "none"                                  # the other side had no trade, or no sample: nothing to compare on
    return MoneySample(strategy, basis, own, what_if, tuple(used), tuple(skipped),
                       sum(m.old_window_n for m in clean), sum(m.old_window_rows for m in clean), sum(m.experiment_rows for m in clean),
                       sum(m.mirror_n for m in clean), round(sum(m.mirror_net for m in clean), 2), len(asked),
                       sum(m.mirror_wins for m in clean),
                       own_values=_pooled_values(clean, "own"),
                       what_if_values=_pooled_values(clean, "what-if") if strategy in WHAT_IF_COUNTS_FOR else ())


def money_noise(n: int, other: int | None = None) -> str:
    """The noise label of a figure (`eod_review.noise_label`); of a two-sided figure the SMALLER n decides, as the tightening
    verdict always did."""
    return er.noise_label(n if other is None else min(n, other))


_BASIS_WORDS = {"own": "own shadow trades", "what-if": "what-if windows (modelled)"}


def _left_out(sample: MoneySample) -> list[str]:
    parts: list[str] = []
    if sample.old_window_rows:
        parts.append(f"{sample.old_window_rows} row(s) graded by the old rule left out")
    if sample.experiment_rows:
        parts.append(f"{sample.experiment_rows} experiment row(s) (arms, rich-lifted) left out")
    if sample.skipped:
        parts.append(f"{len(sample.skipped)} degraded session(s) skipped ({', '.join(d.isoformat() for d in sample.skipped)})")
    if sample.mirror_n:
        parts.append(f"mirror rows (the opposite bet; reported apart, never counted): n={sample.mirror_n}, {sample.mirror_wins} right, "
                     f"net {_dollars(sample.mirror_net)} before fees, {er.noise_label(sample.mirror_n)}")
    return parts


def _se_clause(values: Sequence[tuple[dt.date, float]] | None) -> str:
    """The SE of one basis (MONEY-FIGURES, 25 Nov 2026): the mean, the SE or why there is none (one session), the one-sided 95% t
    bound and the session-clustered figures. ``None`` values were not recorded: said, never a guessed SE."""
    if values is None:
        return "SE not recorded (the windows' dollars were not kept for this record)"
    return pnl.se_text(pnl.summarize([v for _, v in values], session_keys=[d for d, _ in values], unit="window"))


def _figure_text(word: str, fig: BasisFigure, values: Sequence[tuple[dt.date, float]] | None = None) -> str:
    if fig.n == 0:
        return f"{word}: no independent trade"
    raw = (f"raw {fig.raw_n} row(s) summing {_dollars(fig.raw_net)}" if fig.raw_n is not None and fig.raw_net is not None
           else "raw rows not recorded")
    return (f"{word}: n={fig.n} independent, {fig.wins} wins, net {_dollars(fig.net)} before fees "
            f"({_dollars(fig.net / fig.n)} a trade), {raw}, {er.noise_label(fig.n)}, {_se_clause(values)}")


def money_text(sample: MoneySample) -> str:
    """The ONE sentence every money figure is written with. **Both bases are always in it** (own shadow trades, and what-if windows
    for the drive and the desk), each with its basis, n (independent windows), wins, net "before fees" (no modelled row holds a
    fee), the raw rows beside the sweep, and the noise label; then how many CLEAN sessions of the last N it reads, and what was left
    out. One own trade does not hide the what-if windows. No figure is turned into a verdict word without its n."""
    if not sample.known:
        if sample.skipped:
            return (f"no clean session among these {sample.asked} ({len(sample.skipped)} degraded session(s) skipped: "
                    f"{', '.join(d.isoformat() for d in sample.skipped)}): unknown, never read as zero")
        return "money not computed for these sessions (no money record): unknown, never read as zero"
    parts = [_figure_text(_BASIS_WORDS["own"], sample.own, sample.own_values)]
    if sample.strategy in WHAT_IF_COUNTS_FOR:
        parts.append(_figure_text(_BASIS_WORDS["what-if"], sample.what_if, sample.what_if_values))
        if sample.own.n > 0 and sample.what_if.n > 0:
            parts.append(f"a verdict reads the {sample.basis} basis; the two are never added")
    parts.append(f"the {len(sample.sessions)} clean session(s) of its last {sample.asked}")
    return "; ".join([*parts, *_left_out(sample)])


@dataclass(frozen=True, slots=True)
class ProfitLock:
    """Whether a strategy is "in profit" over the clean sessions of its look-back. ``True`` only when EVERY basis that has data (at
    least :data:`PROFIT_LOCK_MIN_TRADES` independent trade) has a net above zero in the independent windows AND in its raw counted rows;
    ``failed`` says which basis is not. A basis with no trade neither locks nor unlocks. ``False`` when no basis has data or one is not
    in profit. ``None`` when the money sample is unknown (no lock: unknown is not "in profit")."""

    strategy: str
    sample: MoneySample
    in_profit: bool | None
    failed: tuple[str, ...] = ()

    @property
    def locked(self) -> bool:
        return self.in_profit is True

    @property
    def word(self) -> str:
        """The lock in three words, for a line that already shows the figures."""
        return {None: "money not computed: no lock", True: "in profit: locked"}.get(self.in_profit, "not in profit: no lock")

    def text(self) -> str:
        if self.in_profit is None:
            return f"{money_text(self.sample)}: no lock (unknown is not \"in profit\")"
        if self.in_profit:
            return f"in profit ({money_text(self.sample)})"
        why = "; ".join(self.failed) if self.failed else "no basis holds an independent trade"
        return f"not in profit: {why} ({money_text(self.sample)}): no lock"


def profit_lock(practice: Mapping[tuple[str, dt.date], DayPractice], strategy: str, days: Iterable[dt.date], *,
                degraded_days: Collection[dt.date] = ()) -> ProfitLock:
    """The profit lock of ``strategy`` over ``days`` (the look-back ending at the run's day; the CLEAN sessions are read). Every basis
    that has data (:data:`PROFIT_LOCK_MIN_TRADES` independent trade or more) must have a net strictly above zero, in its independent
    windows AND in its raw counted rows (a greedy sweep can net above zero while the rows sum below it). Net exactly $0.00 is not in
    profit; a degraded session is skipped; an empty basis is ignored; an unknown sample is no lock."""
    sample = window_money(practice, strategy, days, degraded_days=degraded_days)
    if not sample.known:
        return ProfitLock(strategy, sample, None)
    bases = [("own", sample.own)] + ([("what-if", sample.what_if)] if strategy in WHAT_IF_COUNTS_FOR else [])
    checked = [(_BASIS_WORDS[name], fig) for name, fig in bases if fig.n >= PROFIT_LOCK_MIN_TRADES]
    failed: list[str] = []
    for word, fig in checked:
        if not fig.net > 0:
            failed.append(f"{word}: net {_dollars(fig.net)} over {fig.n} independent trade(s)")
        elif fig.raw_net is None:
            failed.append(f"{word}: its raw rows were not recorded")
        elif not fig.raw_net > 0:
            failed.append(f"{word}: its {fig.raw_n} raw row(s) sum to {_dollars(fig.raw_net)}")
    return ProfitLock(strategy, sample, bool(checked) and not failed, tuple(failed))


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


def _is_split_tighten(row: LedgerRow) -> bool:
    """A tightening step that came from the evidence list (``condition`` ``split:<id>``; DR-LEARN, 22 Nov 2026). Its first verdict waits
    for the same money window of 5 clean sessions as a loosening step's money verdict: the early verdict (the first time both sides have a
    trade, ``n_after`` may be 1) blocked a key for 10 sessions on one trade (the money brief's own risk 1)."""
    return row.kind == "setting" and row.intent == "tighter" and str(row.condition).startswith("split:")


def _money_window(row: LedgerRow, rows: Sequence[LedgerRow], practice: Mapping[tuple[str, dt.date], DayPractice],
                  sessions: Sequence[dt.date], first: dt.date, judged_through: dt.date, degraded_days: Collection[dt.date]
                  ) -> tuple[list[dt.date], list[dt.date], dt.date | None, bool]:
    """``(window, skipped, following, closed)``: the first :data:`MONEY_WINDOW_SESSIONS` CLEAN sessions from ``first`` to
    ``judged_through``, ended sooner by the next change of the same strategy that is in force (``following``). A degraded session or one
    with no practice record is ``skipped``. ``closed``: the window holds five sessions or the next change is in force on a session at or
    before ``judged_through``. One definition, read by :func:`judge_money` and by the tightening verdict of a split step."""
    following = _next_change_session(row, rows)
    window: list[dt.date] = []
    skipped: list[dt.date] = []
    for day in sessions:
        if day < first or day > judged_through:
            continue
        if following is not None and day >= following:
            break
        if day in degraded_days or (row.strategy, day) not in practice:
            skipped.append(day)
            continue
        window.append(day)
        if len(window) >= MONEY_WINDOW_SESSIONS:
            break
    by_next = following is not None and following <= judged_through
    return window, skipped, following, (len(window) >= MONEY_WINDOW_SESSIONS or by_next)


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
      the sessions before it (both measured, n shown), ``insufficient`` when either side has no trade, else ``worked``. Since 22 Nov
      2026 both sides are the MONEY sample (:func:`window_money`: one basis, the after side's; no mirror rows; no old-window rows;
      before fees), and an unknown sample is ``insufficient``, never zero. Its rule and its timing did not change.
    A "wrong way" step (the move opposes its stated intent) is ``wrong_way``. Every verdict made here carries its session."""
    out: dict[str, Verdict] = {}
    rows = list(rows)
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
        if row.intent == "looser":
            after = [d for d in sessions if first <= d <= judged_through and (row.strategy, d) in practice]
            before = [d for d in sessions if d < first and (row.strategy, d) in practice]
            traded = practice[(row.strategy, first)]
            if traded.traded:
                out[row.change_id] = Verdict(row.change_id, "worked", f"it traded on {first} ({traded.label})", len(before), len(after),
                                             first)
            else:
                out[row.change_id] = Verdict(row.change_id, "no_effect", f"still no practice trade on {first}", len(before),
                                             len(after), first)
            continue
        days_after = [d for d in sessions if first <= d <= judged_through]
        judged_on = first
        if _is_split_tighten(row):
            window, skipped, _following, closed = _money_window(row, rows, practice, sessions, first, judged_through, degraded_days)
            if not closed:
                out[row.change_id] = Verdict(
                    row.change_id, "pending",
                    f"a step from the evidence list waits for its window: {len(window)} of {MONEY_WINDOW_SESSIONS} clean sessions and "
                    "no later change of this strategy in force yet; one trade does not judge it (nothing written, no key held)")
                continue
            days_after = sorted([*window, *(d for d in skipped if d in degraded_days)])
            judged_on = window[-1] if window else first
        days_before = [d for d in sessions if d < first]
        mon_a = window_money(practice, row.strategy, days_after, degraded_days=degraded_days)
        if not mon_a.known:
            out[row.change_id] = Verdict(row.change_id, "insufficient",
                                         "the money sample was not computed for these sessions: unknown, never read as zero", 0, 0,
                                         judged_on)
            continue
        mon_b = window_money(practice, row.strategy, days_before, degraded_days=degraded_days, basis=mon_a.basis)
        n_a, n_b = mon_a.n, mon_b.n
        basis_word = _BASIS_WORDS.get(mon_a.basis, "no trade on the money basis")
        if n_a == 0 or n_b == 0:
            side = "no trade before it" if n_b == 0 else "no trade after it"
            out[row.change_id] = Verdict(row.change_id, "insufficient",
                                         f"{basis_word}: n before {n_b}, n after {n_a}; {side} on this basis (both sides are read on "
                                         "the after side's basis, before fees)", n_b, n_a, judged_on)
            continue
        net_a, net_b = mon_a.net / n_a, mon_b.net / n_b
        word = "worse" if net_a < net_b else "worked"
        left_out = _left_out(mon_a)
        out[row.change_id] = Verdict(row.change_id, word, f"{basis_word}: net per independent trade {net_b:+.2f} before (n={n_b}) and "
                                     f"{net_a:+.2f} after (n={n_a}), before fees; {money_noise(n_a, n_b)}"
                                     + (f"; after side: {'; '.join(left_out)}" if left_out else ""), n_b, n_a, judged_on)
    return out


# --------------------------------------------------------------------------- 3b. the money verdict (the second verdict)
@dataclass(frozen=True, slots=True)
class MoneyVerdict:
    """The SECOND verdict of a loosening step (22 Nov 2026): did the trades after it lose money?

    ``verdict`` is ``money_ok`` or ``money_lost`` (:data:`MONEY_TERMINAL`: written once, kept), or one of three states that are never
    written: ``pending`` (the window is not closed), ``insufficient`` (closed, no trade on the money basis; holds no key) and
    ``expired`` (the step's first session is before the look-back; no block). ``session`` is the LAST session of the window: the
    10-session block of a ``money_lost`` step counts from it. ``window`` holds the clean sessions of the window (a stored verdict: its
    first and last). ``detail`` is the ledger event's detail."""

    change_id: str
    verdict: str
    note: str
    session: dt.date | None = None
    window: tuple[dt.date, ...] = ()
    detail: dict[str, Any] = field(default_factory=dict)
    stored: bool = False


def _stored_money(row: LedgerRow) -> MoneyVerdict | None:
    """The FIRST money verdict already written for ``row`` (the ledger is append-only; a money verdict is written once)."""
    for event in row.events:
        if event.event != "verdict" or event.detail.get("verdict") not in MONEY_TERMINAL:
            continue
        try:
            session = dt.date.fromisoformat(str(event.detail.get("session")))
        except ValueError:
            session = event.at.astimezone(ET).date()
        window: list[dt.date] = []
        for raw in event.detail.get("window") or ():
            try:
                window.append(dt.date.fromisoformat(str(raw)))
            except ValueError:
                continue
        return MoneyVerdict(row.change_id, str(event.detail["verdict"]), str(event.detail.get("note") or ""), session,
                            tuple(window), dict(event.detail), stored=True)
    return None


def _in_force_at(row: LedgerRow) -> dt.datetime | None:
    """When a change of the ledger took effect: a `setting` row from its `live` event (the bot's boot), every other kind (`retro`,
    `hand`, `auto`) from its `written` event (a `hand` row is dated at the time the review FOUND it: an upper bound). ``None`` when the
    change is not in force yet."""
    return row.live_at if row.kind == "setting" else row.written_at


def _next_change_session(row: LedgerRow, rows: Sequence[LedgerRow]) -> dt.date | None:
    """The first session of the next change of the same strategy that is in force: the earliest `_first_session_after` over the other
    rows of the strategy that took effect at or after this one. ``None`` when there is none."""
    mine = _in_force_at(row)
    if mine is None:
        return None
    found: list[dt.date] = []
    for other in rows:
        if other.change_id == row.change_id or other.strategy != row.strategy:
            continue
        at = _in_force_at(other)
        if at is None or at < mine:
            continue
        session = _first_session_after(at)
        if session is not None:
            found.append(session)
    return min(found) if found else None


def judge_money(rows: Iterable[LedgerRow], practice: Mapping[tuple[str, dt.date], DayPractice], sessions: Sequence[dt.date],
                judged_through: dt.date, verdicts: Mapping[str, Verdict], *,
                degraded_days: Collection[dt.date] = ()) -> dict[str, MoneyVerdict]:
    """The money verdict of each loosening `setting` step whose first verdict is ``worked`` (it traded). Any other change has none:
    a step that did not trade has no trades to judge, and a `retro`, `hand` or `auto` row is not this review's.

    **The window.** ``first`` is the session of the ``worked`` verdict. The window is the first :data:`MONEY_WINDOW_SESSIONS` CLEAN
    sessions from ``first`` to ``judged_through``, ended sooner by the next change of the same strategy that is in force. A degraded
    session (or one with no practice record) is skipped, named, and not counted toward the five. It is CLOSED when it holds five
    sessions, or when the next change is in force on a session at or before ``judged_through``; until then it is ``pending`` and
    nothing is written.

    **The rule** (``after`` = the window, ``before`` = the clean sessions of the look-back before ``first``, on the after side's basis)::

        money_lost    n_after >= 1 and net_after < 0 and (n_before == 0 or net_after / n_after < net_before / n_before)
        money_ok      n_after >= 1 otherwise
        insufficient  n_after == 0 on the money basis, or the before side is UNKNOWN (closed; nothing written; holds no key)

    **WORSE than before means strictly worse per trade: an equal loss per trade is not worse, so it is ``money_ok``** (the operator was
    told "did worse than before"). "Nothing before" is a measured zero (sessions of the look-back before the step, with no trade); a
    look-back with NO clean session before the step has an unknown before side, and the loss alone does not decide.

    A stored money verdict stands (written once). ``expired``: ``first`` is before the look-back (not judged, no block). A row with no
    money event is NEVER read as ``money_ok``: it is derived here, from the data, each run, until it is written."""
    rows = list(rows)
    out: dict[str, MoneyVerdict] = {}
    window_start = sessions[0] if sessions else None
    for row in rows:
        split_tighten = _is_split_tighten(row)
        if row.strategy not in er.SHADOW_STRATEGIES or row.kind != "setting" or (row.intent != "looser" and not split_tighten):
            continue
        first_verdict = verdicts.get(row.change_id)
        if first_verdict is None or first_verdict.verdict not in (("worked", "worse") if split_tighten else ("worked",)):
            continue
        stored = _stored_money(row)
        if stored is not None:
            out[row.change_id] = stored
            continue
        first = first_verdict.session
        if split_tighten:
            # its first verdict is written when the window closes, on the LAST session of the window: the window itself starts at the
            # step's first clean session after it went live
            live = row.live_at
            start = None if live is None else _first_session_after(live)
            first = next((d for d in sessions if start is not None and d >= start and d <= judged_through
                          and session_is_clean(practice, row.strategy, d, degraded_days)), None)
        if first is None or window_start is None or first < window_start:
            out[row.change_id] = MoneyVerdict(row.change_id, "expired",
                                              "its first session is before the 10-session look-back: its money is not judged, and no "
                                              "block on its key lasts past the look-back")
            continue
        window, skipped, following, closed_window = _money_window(row, rows, practice, sessions, first, judged_through, degraded_days)
        if not closed_window:
            out[row.change_id] = MoneyVerdict(
                row.change_id, "pending",
                f"the money window has {len(window)} of {MONEY_WINDOW_SESSIONS} clean sessions and no later change of this strategy "
                "is in force yet: not judged, nothing written", window=tuple(window))
            continue
        degraded_in_window = [d for d in skipped if d in degraded_days]
        after = window_money(practice, row.strategy, sorted([*window, *degraded_in_window]), degraded_days=degraded_in_window)
        before = window_money(practice, row.strategy, [d for d in sessions if d < first], degraded_days=degraded_days,
                              basis=after.basis)
        closed = (f"the window closed: {MONEY_WINDOW_SESSIONS} clean sessions" if len(window) >= MONEY_WINDOW_SESSIONS
                  else f"the window closed by the next change of this strategy, in force from {following}")
        if not window or after.n == 0:
            out[row.change_id] = MoneyVerdict(
                row.change_id, "insufficient",
                f"{closed}, and no independent trade on the money basis in it ({money_text(after)}): nothing written, no key held",
                window[-1] if window else None, tuple(window))
            continue
        if not before.known:
            before_days = [d for d in sessions if d < first]
            why = ("no session of the look-back before it" if not before_days
                   else "no clean session of the look-back before it (all degraded or without a money record)")
            out[row.change_id] = MoneyVerdict(
                row.change_id, "insufficient",
                f"{closed}, but its before side is unknown ({why}), so \"worse than before\" cannot be told: nothing written, "
                "no key held", window[-1], tuple(window))
            continue
        lost = after.net < 0 and (before.n == 0 or after.net / after.n < before.net / before.n)
        word = "money_lost" if lost else "money_ok"
        versus = (f"before it: n={before.n}, net {_dollars(before.net)} ({_dollars(before.net / before.n)} a trade)" if before.n
                  else "nothing before it on this basis (the loss alone decides)")
        note = (f"{money_text(after)}; {versus}; {closed}; sessions {window[0]} to {window[-1]}")
        out[row.change_id] = MoneyVerdict(row.change_id, word, note, window[-1], tuple(window),
                                          money_event_detail(word, note, window, after, before))
    return out


def money_event_detail(word: str, note: str, window: Sequence[dt.date], after: MoneySample, before: MoneySample) -> dict[str, Any]:
    """The ``detail`` of the `verdict` ledger event of a money verdict. Additive: every key is new, and the code of before this build
    reads none of them (it skips the word)."""
    return {
        "verdict": word, "basis": "money", "note": note, "session": window[-1].isoformat(),
        "window": [window[0].isoformat(), window[-1].isoformat()],
        "n_before": before.n, "n_after": after.n, "net_before": before.net, "net_after": after.net,
        "trade_basis": after.basis, "fees": "before fees", "noise": money_noise(after.n, before.n if before.n else None),
        "bases": {"own": dataclasses.asdict(after.own), "what_if": dataclasses.asdict(after.what_if)},
        "clean_sessions": len(after.sessions), "asked_sessions": after.asked,
        "old_window_n": after.old_window_n, "old_window_rows": after.old_window_rows, "experiment_rows": after.experiment_rows,
        "mirror_n": after.mirror_n, "mirror_net": after.mirror_net,
        "skipped_degraded": [d.isoformat() for d in after.skipped],
    }


# --------------------------------------------------------------------------- 4. the refusal conditions
def drive_conditions(funnel: er.Funnel | None, settings: Mapping[str, Any] | None = None) -> list[Condition]:
    """The drive's refusals of the day, from the stages of `eod_review.classify_drive` and what each note SAYS
    (`eod_review.classify_drive_detail`), most-refusing first.

    **The reach of a looser trigger is counted** (DR-LEARN, 22 Nov 2026): how many of the day's notes said "the move +x% is inside the
    +/-y% threshold" with ``|x|`` between the one-step looser trigger and the trigger. Without ``settings`` (or without the notes) it is
    ``None``: not counted, which a no-trade day's step treats as no step. Before this, a day with a data refusal read "no refusal
    condition recorded": a data refusal, a re-fire block and a data gap are conditions now (with no dial)."""
    if funnel is None:
        return []
    stages = funnel.stages
    out: list[Condition] = []
    if stages.get("no_signal", 0):
        reach: int | None = None
        key = "opening_drive_move_threshold"
        value = (settings or {}).get(key)
        if funnel.drive_moves and isinstance(value, int | float) and not isinstance(value, bool):
            looser = er.next_value(key, value, "looser")
            reach = 0 if looser is None else sum(1 for _at, move, _thr in funnel.drive_moves if looser <= abs(move) < value)
        out.append(Condition("drive.move_inside_threshold", "the move stayed inside the trigger", stages["no_signal"],
                             CONDITION_KEYS["drive.move_inside_threshold"], {key: reach}))
    if stages.get("refused_confidence", 0):
        out.append(Condition("drive.confidence_gate", "refused by the confidence gate", stages["refused_confidence"]))
    if stages.get(er.UNKNOWN_CLIPPED, 0):
        out.append(Condition("drive.unknown_clipped", "note cut before its stage", stages[er.UNKNOWN_CLIPPED]))
    for sub, cid, label in (("data_not_tradeable", "drive.data_not_tradeable", "the cycle's data was too poor to price a trade"),
                            ("refire_blocked", "drive.refire_blocked", "the re-fire gate stopped a fire"),
                            ("drive_data_gap", "drive.data_gap", "no bars or no official open reached the drive")):
        if funnel.sub.get(sub, 0):
            out.append(Condition(cid, label, funnel.sub[sub]))
    unread = funnel.sub.get("other", 0)
    if unread:
        out.append(Condition("drive.unclassified", "a note whose stage was not recognised", unread))
    return sorted(out, key=lambda c: (-c.count, c.cid))


_SILENCE_TO_CONDITION = {
    "rsi_inside_band": "desk.mean_reversion_rsi_band",
    "no_cross_on_last_closed_bar": "desk.no_macd_cross",
}
_SILENCE_UNKNOWN = ("chart_unknown", "data_not_tradeable", "gamma_unknown", "error", "unexplained")


def _desk_rsi_reach(settings: Mapping[str, Any], rsi_readings: Sequence[float] | None) -> dict[str, int | None]:
    """The reach of a looser desk RSI line from the MACD/RSI bar record's RSI (a proxy: `rsi` equals the desk's chart RSI within 1.0 on 98%
    of 553 cycles, brief G-S1): how many of the day's bars a one-step looser line would let through. ``None`` when not counted."""
    keys = CONDITION_KEYS["desk.mean_reversion_rsi_band"]
    if rsi_readings is None:
        return {k: None for k in keys}
    out: dict[str, int | None] = {}
    low, high = settings.get(keys[0]), settings.get(keys[1])
    low_next = er.next_value(keys[0], low, "looser") if isinstance(low, int | float) and not isinstance(low, bool) else None
    high_next = er.next_value(keys[1], high, "looser") if isinstance(high, int | float) and not isinstance(high, bool) else None
    out[keys[0]] = None if low_next is None else sum(1 for r in rsi_readings if low < r <= low_next)
    out[keys[1]] = None if high_next is None else sum(1 for r in rsi_readings if high_next <= r < high)
    return out


def desk_conditions(funnel: er.Funnel | None, silence_rows: Sequence[Any] | None, settings: Mapping[str, Any],
                    rsi_readings: Sequence[float] | None = None) -> list[Condition]:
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
        reach = _desk_rsi_reach(settings, rsi_readings) if cid == "desk.mean_reversion_rsi_band" else {k: None for k in keys}
        out.append(Condition(cid, f"a signal was silent: {code}", n, keys, reach))
    if not silence_rows and stages.get("no_signal", 0):
        out.append(Condition("desk.no_view_unexplained", "no view (the reason was not recorded)", stages["no_signal"], (), {},
                             note="evidence label I: no silence table for this day"))
    merged: dict[str, Condition] = {}
    for c in out:
        prev = merged.get(c.cid)
        merged[c.cid] = c if prev is None else dataclasses.replace(prev, count=prev.count + c.count)
    return sorted(merged.values(), key=lambda c: (-c.count, c.cid))


_RSI_NUMBER = re.compile(r"RSI (\d+(?:\.\d+)?)")
_ADX_NUMBER = re.compile(r"ADX (\d+(?:\.\d+)?) is under")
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
    flat = settings.get("macd_rsi_adx_flat")
    flat_next = er.next_value("macd_rsi_adx_flat", flat, "looser") if isinstance(flat, int | float) and not isinstance(flat, bool) else None
    counts: Counter[str] = Counter()
    reach = {"macd_rsi_rsi_low": 0, "macd_rsi_rsi_high": 0}
    flat_reach = 0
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
            adx_value = bar.get("adx")
            if not isinstance(adx_value, int | float) or isinstance(adx_value, bool):
                m_adx = _ADX_NUMBER.search(str(bar.get("reason") or ""))
                adx_value = float(m_adx.group(1)) if m_adx is not None else None
            if adx_value is not None and flat_next is not None and isinstance(flat, int | float) and flat_next <= adx_value < flat:
                flat_reach += 1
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
        elif cid == "macd.flat_adx":
            r = {"macd_rsi_adx_flat": None if flat_next is None else flat_reach}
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
    profit_lock: ProfitLock | None = None
    """Set when the profit lock is why there is no step (:func:`decide`): the day file and the JSON say so, with its figures."""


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


def named_by_him_rows(key: str, rows: Iterable[LedgerRow], *, now_day: dt.date) -> list[LedgerRow]:
    """The outside rows of ``key`` (dated ``now_day`` or earlier) that record a value he NAMED (``evidence["named_by_him"]``: his 44.3 of
    `macd_rsi_rsi_low`, line 12, 21 Nov 2026, 19:00:26 ET). **A key with such a row is never stepped by the review in EITHER direction**
    (DR-LEARN fix round 1, review SHOULD-FIX-1: the first build blocked only the opposite of his direction, so a split could tighten his 44.3
    to 43.6). :func:`protected_by_hand` is unchanged and still says which direction a reversal would take; :func:`_why_not_this_key`, the one
    check every step passes (the evidence step, rule 4 and rule 6), refuses both directions for these keys first. A `hand` row keeps the
    older rule (only the reversal of its direction is blocked): this fix is scoped to the value he named."""
    return [r for r in rows if r.key == key and r.kind in OPERATOR_KINDS and r.evidence.get("named_by_him") is True
            and _row_day(r) <= now_day]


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
    money: Mapping[str, MoneyVerdict] = field(default_factory=dict)
    """The money verdicts of the ledger's loosening steps (:func:`judge_money`): a ``money_lost`` step blocks its key and direction, a
    ``pending`` one holds its looser pair. Empty = none was computed (an older caller): nothing is blocked by money."""
    degraded_days: Collection[dt.date] = frozenset()
    """The sessions that are degraded as a whole day: skipped by the profit lock (CLAUDE.md section 5)."""
    splits: Mapping[str, Sequence[ps.SplitResult]] = field(default_factory=dict)
    """The results of the fixed split list, by strategy (:func:`tbot.research.practice_splits.evaluate_splits`; DR-LEARN, 22 Nov 2026).
    Empty = none were computed (an older caller): no evidence step."""
    freeze: Freeze | None = None
    """The freeze file (`promotion_freeze.read_freeze`). ``None`` = not read (an older caller): nothing is frozen. A file that exists and
    cannot be read freezes every shadow strategy (:meth:`Freeze.reason_for`)."""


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
    failed = _failed_in_window(mine, ctx.verdicts, ctx.window, ctx.money)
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
            if skip is None and cond.reach.get(key) is None:
                # DR-LEARN (22 Nov 2026, rule 4 amended): a no-trade day loosens only a dial whose step would let at least one
                # RECORDED near-miss through. "Not counted" is not "at least one": there is no recorded stream to say what the step does.
                skip = ("no recorded near-miss stream for this dial, so the step's reach is not counted: a step that cannot be shown "
                        "to turn one recorded bar or fire into a signal is not taken (reach >= 1)")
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


def _failed_in_window(mine: Sequence[LedgerRow], verdicts: Mapping[str, Verdict], window: Sequence[dt.date],
                      money: Mapping[str, MoneyVerdict] | None = None) -> set[tuple[str, str]]:
    """The (key, intent) pairs of ``mine`` that were tried and failed INSIDE the look-back: a failed verdict whose session (the day
    it was judged, or the day it was reversed, or the day it was proposed) is one of the window's days. His rule is "the last 10
    days", not for ever (fix round, B3). **Since 22 Nov 2026 a ``money_lost`` verdict (``money``) is a failure too:** its session is the
    last session of its money window, so its block lasts the 10 sessions of the look-back counted from there."""
    first = window[0] if window else None
    out: set[tuple[str, str]] = set()
    for row in mine:
        if row.intent not in ("looser", "tighter"):
            continue
        verdict = verdicts.get(row.change_id)
        if verdict is not None and verdict.verdict in FAILED:
            tried = verdict.session or _row_day(row)
            if first is None or tried >= first:
                out.add((row.key, row.intent))
        mv = (money or {}).get(row.change_id)
        if mv is not None and mv.verdict in MONEY_FAILED:
            tried = mv.session or _row_day(row)
            if first is None or tried >= first:
                out.add((row.key, row.intent))
    return out


def _pending_money_keys(mine: Sequence[LedgerRow], money: Mapping[str, MoneyVerdict] | None) -> set[str]:
    """The keys of steps whose money window is not closed yet. They hold ONLY their looser pair (a second looser step on the key waits);
    the tighter direction stays free, so rule 6 can tighten what the step just loosened."""
    verdicts = money or {}
    return {row.key for row in mine if (mv := verdicts.get(row.change_id)) is not None and mv.verdict == "pending"}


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
    if direction == "looser" and key in _pending_money_keys(mine, ctx.money):
        return ("the money of an earlier step of this key is not judged yet: its money window is open (a step aimed at the losses is "
                "not held)")
    if (key, direction) in failed:
        if (key, direction) in _failed_in_window(mine, {}, ctx.window, ctx.money):
            return ("a step of this key in this direction was tried in the last 10 sessions and lost money (its money verdict, "
                    "`money_lost`)")
        return "a step of this key in this direction was tried in the last 10 sessions and did not work"
    if named_by_him_rows(key, ctx.ledger, now_day=ctx.day):
        return ("his own value, named by him (a ledger row marked `named_by_him`, the 44.3 of his line 12): this review never steps it, "
                "in either direction (DR-LEARN fix round 1)")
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
                  sessions: int = er.LOSING_STREAK_SESSIONS, *, degraded_days: Collection[dt.date] = ()) -> list[dt.date]:
    """The last ``sessions`` TRADED sessions of ``strategy`` in the window when each of them lost (a net under zero); else ``[]``. A
    session with no practice trade is skipped, not counted as a loss (the operator's 19:44:20 rule is about "losing days in a row" of
    a strategy that trades).

    **It reads the MONEY sample (fix round 1, 22 Nov 2026, review N-3):** the same rows as the profit lock and the money verdict, so
    the desk's mirror rows, the drive's arms and rows graded by the old window cannot make a streak, and the lock cannot unlock what
    the streak would have stepped. A session counts as traded when its money record holds an independent trade (on its own basis: own,
    else what-if for the drive and the desk), and its net is that basis's. A degraded session is skipped, as the lock skips it. A
    session with no money record is unknown: not traded, not a loss."""
    traded: list[tuple[dt.date, float]] = []
    for day in window:
        entry = practice.get((strategy, day))
        money = None if entry is None else entry.money
        if money is None or day in degraded_days or not money.traded:
            continue
        traded.append((day, money.net))
    last = traded[-sessions:]
    if len(last) == sessions and all(net < 0 for _day, net in last):
        return [day for day, _net in last]
    return []


def worst_group(strategy: str, rows: Sequence[Any], windows: Sequence[Any] = ()) -> str | None:
    """The side or signal of ``strategy`` that lost the most over ``rows``: ``"C"`` or ``"P"`` (right), or a desk ``"signal:right"``
    marker. ``None`` when nothing lost. **It reads the money sample's rows (fix round 1, review N-3):** outside the degraded
    ``windows``, graded, one basis a session (own, else what-if for the drive and the desk), not the desk's mirror rows, not the drive's
    experiment arms, not rows graded by the old window, independent windows. The key rule 6 tightens follows the side that lost, so it
    must be the side the streak lost on."""
    totals: dict[str, float] = {}
    by_day: dict[dt.date, list[Any]] = {}
    for row in er.drop_degraded(rows, windows):
        by_day.setdefault(row.market_date, []).append(row)
    for day_rows in by_day.values():
        own_rows, what_if_rows, _mirror, _experiments = _money_rows(day_rows, strategy)
        own, _o1, _o2 = _without_old_window(own_rows)
        what_if, _w1, _w2 = _without_old_window(what_if_rows)
        chosen = own if own else what_if
        for r in er.independent_rows_in_total_order(chosen):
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
    skip = _why_not_this_key(strategy, key, "tighter", cond, ctx, _failed_in_window(mine, ctx.verdicts, ctx.window, ctx.money), mine)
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


@dataclass(frozen=True, slots=True)
class EvidenceReading:
    """What the fixed split list says today for one strategy, after the dial checks of this review (:func:`_evidence_candidate`)."""

    step: StepProposal | None = None
    also_passed: tuple[str, ...] = ()
    blocked: tuple[str, ...] = ()
    widen: tuple[str, ...] = ()
    """Evidence for a wider limit of a dial at the end of its grid: listed for his word, never a step."""


def widen_items(strategy: str, results: Sequence[ps.SplitResult]) -> tuple[str, ...]:
    """The lines of section 4 for a dial at the end of its grid whose split passed the test: "widen the limit of X: <evidence>", for his word
    (his advice, question three: the review never widens a limit). One line per result."""
    return tuple(f"{strategy}: widen the limit of `{r.key}`? {r.line()}" for r in results if r.widen_for_word and r.key is not None)


def _evidence_candidate(strategy: str, ctx: StepContext) -> EvidenceReading:
    """Walk the fixed split list in its fixed order (S1 to S9; a result that is not on the list never steps). **The first split that
    passes the test AND whose key and direction this review may step** gives one step; a later split that also passes is listed
    "also passed; not applied (one step a day)". The checks a key must pass are the ones every step passes
    (:func:`_why_not_this_key`: room, a failed or money-lost step of the key and direction in the last 10 sessions, an open money window,
    the operator's hand, the allow list). A split whose key is blocked is listed and the next split is tried: the review does not stay
    on a split it may not act on. The review does NOT pick the largest gap of many."""
    results = sorted((r for r in ctx.splits.get(strategy, ()) if r.sid in ps.SPLIT_IDS and r.strategy == strategy and r.key is not None),
                     key=lambda r: (ps.SPLIT_IDS.index(r.sid), 0 if r.direction == "tighter" else 1))   # the fixed order, whatever the caller's
    mine = [r for r in ctx.ledger if r.strategy == strategy]
    failed = _failed_in_window(mine, ctx.verdicts, ctx.window, ctx.money)
    step: StepProposal | None = None
    also: list[str] = []
    blocked: list[str] = []
    for r in results:
        if not r.passed or r.key is None or r.new is None or r.old is None:
            continue
        cond = Condition(f"split:{r.sid}", f"split {r.sid}", r.zone.n, (r.key,), {r.key: r.reach})
        skip = _why_not_this_key(strategy, r.key, r.direction, cond, ctx, failed, mine)
        if skip is not None:
            blocked.append(f"{r.sid}: {r.key}: {skip}")
            continue
        if step is not None:
            also.append(f"{r.sid} also passed ({r.key} {r.direction}); not applied: one step a day for a strategy")
            continue
        sign = er.LOOSER_SIGN[r.key]
        lo, hi, _s, where = er.key_grid(r.key)
        what = "the marginal windows a tighter dial would cut lost money and did worse than the rest" if r.direction == "tighter" \
            else "the near-miss stream the dial refuses today would have won"
        step = StepProposal(
            strategy=strategy, key=r.key, old=r.old, new=r.new, intent=r.direction, condition=f"split:{r.sid}",
            condition_count=r.zone.n,
            reason=(f"{r.sid}, {next(x.title for x in ps.SPLITS if x.sid == r.sid)}: {what} ({r.line()}); one grid step of `{r.key}` "
                    f"({where})"),
            expected_effect=("fewer of the same marginal entries" if r.direction == "tighter" else "more of the same near-miss entries")
                            + (f"; reach {r.reach} recorded window(s) or bar(s)" if r.reach is not None else ""),
            looser_sign=sign, cite=f"LOOSER_SIGN[{r.key!r}] = {sign:+d} in tbot.research.eod_review",
            evidence={**r.evidence(), "grid": [lo, hi]}, rollback=_rollback(r.key, r.old))
    return EvidenceReading(step, tuple(also), tuple(blocked), widen_items(strategy, results))


def decide(strategy: str, *, today: DayPractice, conditions: Sequence[Condition], ctx: StepContext,
           marker: str | None = None) -> StepProposal | NoStep:
    """The one decision for ``strategy`` on ``ctx.day``. **The order of the checks** (DR-LEARN, 22 Nov 2026; brief section 5.4):

    1. act mode, the `_enabled` row off, a degraded day: no step (:func:`choose_step` says which, in one place);
    2. **frozen for promotion** (the freeze file, or a freeze file that cannot be read): no step; the evidence is still computed and
       printed, each passing split marked "would have stepped; not applied: frozen";
    3. a step written but not live, or one already applied for this day (:func:`_step_blocker`): no second step;
    4. **the profit lock** (his 22 Nov 11:55:47 ET words: "if a rule is working and making money never mess it"): a strategy in profit over
       the clean sessions of its last 10 (:func:`profit_lock`) gets no evidence step, whichever way, and no step after a losing streak
       (rule 6). :data:`PROFIT_LOCK_COVERS_LOOSEN` keeps its meaning for the no-trade loosening (rule 4) only;
    5. **the evidence step** (:func:`_evidence_candidate`): the first split of the fixed list that passes (and whose key may be stepped)
       gives one step, tighter or looser, condition ``split:<id>``;
    6. rule 6: the day traded and completes a losing streak of its last three traded sessions: :func:`choose_tighten`;
    7. rule 4: no practice trade today: :func:`choose_step`, now gated by reach >= 1 (a dial whose step would let no recorded near-miss
       through is not stepped);
    8. otherwise no step, with every reason (a traded day with no streak is a keep).

    Not built, said plainly (review S6, kept): a loosen step on a day that traded is the evidence step only; rules 4 and 6 do not say which
    dial or on what evidence, so they keep."""
    settings = ctx.settings
    if settings.get(f"{strategy}_mode") == "act" or settings.get(f"{strategy}_enabled") is False or ctx.degraded:
        return choose_step(strategy, conditions, ctx)          # the same three refusals, in one place
    evidence = _evidence_candidate(strategy, ctx)

    def add(out: StepProposal | NoStep, **kw: Any) -> StepProposal | NoStep:
        """A no-step result carries the widen-for-his-word items and the evidence splits that were blocked (never lost)."""
        if isinstance(out, StepProposal):
            return out
        return dataclasses.replace(out, code_items=(*out.code_items, *evidence.widen), blocked=(*out.blocked, *evidence.blocked), **kw)

    if ctx.freeze is not None:
        why = ctx.freeze.reason_for(strategy)
        if why is not None:
            return add(NoStep(strategy, why))
    days = [d for d in ctx.window if d <= ctx.day]
    mine = [r for r in ctx.ledger if r.strategy == strategy]
    if evidence.step is not None:
        blocker = _step_blocker(strategy, mine, ctx)
        if blocker is not None:
            return add(blocker)
        lock = profit_lock(ctx.practice, strategy, days, degraded_days=ctx.degraded_days)
        if lock.locked:
            return add(NoStep(strategy, f"split {evidence.step.condition.removeprefix('split:')} passed ({evidence.step.key} "
                                        f"{evidence.step.intent}), but it is {lock.text()}: the profit lock leaves its rules alone",
                              profit_lock=lock))
        return dataclasses.replace(evidence.step, skipped=(*evidence.blocked, *evidence.also_passed))
    if not today.traded:
        if PROFIT_LOCK_COVERS_LOOSEN:
            lock = profit_lock(ctx.practice, strategy, days, degraded_days=ctx.degraded_days)
            if lock.locked:
                return add(NoStep(strategy, f"no practice trade today, but it is {lock.text()}: the profit lock (it also covers the "
                                            "no-trade loosening) leaves its rules alone", profit_lock=lock))
        return add(choose_step(strategy, conditions, ctx))
    streak = losing_streak(ctx.practice, strategy, days, degraded_days=ctx.degraded_days)
    if streak and streak[-1] == ctx.day:
        lock = profit_lock(ctx.practice, strategy, days, degraded_days=ctx.degraded_days)
        if lock.locked:
            return add(NoStep(strategy, f"it lost on each of its last {len(streak)} traded sessions "
                                        f"({', '.join(d.isoformat() for d in streak)}), but it is {lock.text()}: the profit lock leaves its "
                                        "rules alone (a report line, not a step: rule 6 amended 22 Nov 2026)", profit_lock=lock))
        blocker = _step_blocker(strategy, mine, ctx)
        if blocker is not None:
            return add(blocker)
        return add(choose_tighten(strategy, streak, marker, ctx))
    return add(NoStep(strategy, f"it traded today ({today.label}, n={today.n}) and has no losing streak: keep; the ten sessions "
                                "are in the table"))


def build_split_inputs(history: Sequence[Any], days: Sequence[dt.date], windows: Sequence[Any], *,
                       move_features: Mapping[Any, float] | None, desk_readings: Mapping[Any, Any] | None,
                       macd_readings: Sequence[Mapping[str, Any]] | None) -> ps.SplitInputs:
    """The inputs of the fixed split list for the CLEAN sessions ``days`` (:func:`tbot.research.practice_splits.evaluate_splits`).

    * S1: the drive's money-sample windows (:func:`split_windows`) joined to the move at the fire (``move_features``); a window with no
      recorded move is left out;
    * S7, S8, S9: the desk's PLAIN what-if windows (no mirror rows), by signal: ``mean_reversion`` joined to the chart RSI of the view
      (``desk_readings``), ``macd_cross`` as a whole stream;
    * S2 to S6: the stored `macd_rsi_bar` readings of the clean sessions, **less every reading inside a degraded window**
      (:func:`tbot.research.eod_review.reading_in_windows`; DR-LEARN fix round 1, review SHOULD-FIX-2: the first build filtered by clean
      SESSION only, so a reading inside a window of a clean session fed S2 to S8). A dropped reading is not invented back: the bar after it
      has no predecessor in the table and replays as ``unknown``, and a bar whose bar one hour later was dropped has no grade.
    A reader that could not be read (``None``) gives an empty stream: the split then says it has no window, never a made-up one."""
    clean = tuple(days)
    drive_rows, _b = split_windows("opening_drive", history, clean, windows)
    drive = [ps.Obs(r.market_date, r.cycle_at, abs(move_features[(r.cycle_at, r.occ_symbol, r.signal)]), r.pnl_dollars, r.right[:1])
             for r in drive_rows if move_features and (r.cycle_at, r.occ_symbol, r.signal) in move_features]
    desk_rows, _b2 = split_windows("signal_desk", history, clean, windows)
    desk_rsi: list[ps.Obs] = []
    desk_cross: list[ps.Obs] = []
    for r in desk_rows:
        tag = str(r.signal or "").replace("_below_bar", "")
        if tag == "macd_cross":
            desk_cross.append(ps.Obs(r.market_date, r.cycle_at, None, r.pnl_dollars, r.right[:1]))
        elif tag == "mean_reversion" and desk_readings:
            reading = desk_readings.get((r.cycle_at, tag))
            rsi = None if reading is None else reading.get("chart_rsi")
            if isinstance(rsi, int | float) and not isinstance(rsi, bool):
                desk_rsi.append(ps.Obs(r.market_date, r.cycle_at, float(rsi), r.pnl_dollars, r.right[:1]))
    keep = {d.isoformat() for d in clean}
    macd = [b for b in (macd_readings or ()) if str(b.get("day")) in keep and not er.reading_in_windows(b, windows)]
    return ps.SplitInputs(days=clean, drive=tuple(drive), macd_bars=tuple(macd), desk_rsi=tuple(desk_rsi), desk_cross=tuple(desk_cross))


def split_windows(strategy: str, rows: Sequence[Any], days: Sequence[dt.date], windows: Sequence[Any] = ()) -> tuple[list[Any], str]:
    """The independent windows of ``strategy`` over ``days`` on its MONEY basis: ``(windows, basis)``. **One basis, never both:** own
    (risk-allowed rows of the strategy) when any own window exists in ``days``, else what-if for the drive and the desk, else none.
    Rows are the money sample's (:func:`_money_rows`): outside degraded windows, graded, not the desk's mirror rows, not the drive's
    experiment arms, and the rows graded by the old window are cut FIRST and the sweep made after (the order the money build fixed). One
    sweep per session. A split reads these windows and never a raw row."""
    by_day: dict[dt.date, list[Any]] = {}
    for row in er.drop_degraded(rows, windows):
        by_day.setdefault(row.market_date, []).append(row)
    own_all: list[Any] = []
    wi_all: list[Any] = []
    for day in days:
        own_rows, what_if_rows, _mirror, _experiments = _money_rows(by_day.get(day, []), strategy)
        own, _a, _b = _without_old_window(own_rows)
        what_if, _c, _d = _without_old_window(what_if_rows)
        own_all += er.independent_rows_in_total_order(own)
        wi_all += er.independent_rows_in_total_order(what_if)
    if own_all:
        return own_all, "own"
    if strategy in WHAT_IF_COUNTS_FOR and wi_all:
        return wi_all, "what-if"
    return [], "none"


# --------------------------------------------------------------------------- 6b. paper (`long_term`): proposals only
PAPER_PROPOSAL_KEYS: dict[str, str] = {
    "long_term_stop_fraction": "a narrower stop sells a falling lot earlier; a wider stop gives it more room before it sells",
    "long_term_target_dte": "the expiry the pick aims at, in days: a move toward a nearer or a later expiry",
}
"""**The only two `long_term` settings this review may PROPOSE a value for** (DR-LEARN, 22 Nov 2026; his advice, question five). A proposal is
a named line for his one-word yes: no ledger row, no `change_id`, no `strategy_parameter_proposal` row (that table feeds the dashboard's
Apply button and belongs to the tuner), and no applier ever takes it (`scripts/apply_shadow_step.py` refuses every `long_term_*` key). The
value comes from :func:`tbot.research.practice_splits.paper_step`, a copy of `eod_review.next_value`'s arithmetic that exists only for these
two keys, so the denied path of `next_value` stays closed."""

PAPER_HELD_KEYS: dict[str, str] = {
    "long_term_take_profit_fraction": "row 46: R6's spread line is tied to the take-profit; he said to wait for it",
    "long_term_max_cost_per_contract": "row 20: the cost cap",
    "long_term_capital_dollars": "row 20: the capital envelope",
    "the give-back rung on paper": "Q12: a give-back rung for long_term is his decision (no key)",
}
"""Held by him: never proposed, whatever the evidence says (README rule 7: "do not propose again until he raises them")."""


@dataclass(frozen=True, slots=True)
class PaperProposal:
    """A named `long_term` change for his one-word yes. **Never applied by this review and never a ledger row.**"""

    pid: str
    key: str
    old: float | int
    new: float | int
    meaning: str
    evidence: tuple[str, ...]
    rollback: str
    if_yes: str
    label: str = "I (inferred, replay). Not a finding."

    def lines(self) -> list[str]:
        out = [f"Paper proposal {self.pid} [needs your word; one setting at a time; never applied by the review]",
               f"  Key: `{self.key}` {self.old} -> {self.new} (one step; BOUNDS {PAPER_BOUNDS_TEXT[self.key]})",
               f"  Meaning: {self.meaning}."]
        out += [f"  Evidence: {line}" for line in self.evidence]
        out += [f"  Label: {self.label}", f"  Rollback: `{self.rollback}`",
                f"  If you say yes: `{self.if_yes}` (dry run first with `--dry-run`; it takes effect at the next start of the bot)"]
        return out


PAPER_BOUNDS_TEXT = {"long_term_stop_fraction": "0.10 to 0.50", "long_term_target_dte": "14 to 90"}


def paper_proposals(day: dt.date, results: Sequence[ps.LongTermResult], *, lots: int, sessions: int) -> list[PaperProposal]:
    """One :class:`PaperProposal` for each S10 or S11 result that passed the test, for a key on :data:`PAPER_PROPOSAL_KEYS` and not on
    :data:`PAPER_HELD_KEYS`. At most one a key (the first pass in the order tighter, looser). The evidence says its sample and noise label."""
    out: list[PaperProposal] = []
    seen: set[str] = set()
    for r in results:
        if not r.passed or r.new is None or r.key not in PAPER_PROPOSAL_KEYS or r.key in PAPER_HELD_KEYS or r.key in seen:
            continue
        seen.add(r.key)
        noise = er.noise_label(r.n)
        evidence = [f"{r.sid}: {r.n} changed lot(s) or zone window(s) on {r.sessions} session(s) of the same-day regime (since "
                    f"{ps.LONG_TERM_BREAK:%d %b %Y}; {lots} lot(s) in {sessions} session(s)); {noise}; under 30 it is insufficient."]
        if r.sid == "S10":
            evidence.append(f"Replay on the recorded fresh bids (hindsight; fresh bids only): {r.changed} lot(s) would have exited "
                            f"differently; net now ${r.net_now:+,.2f}, net with the change ${r.net_with:+,.2f} (before fees: fees are not "
                            "modelled in the replay).")
            if r.worst:
                evidence.append(f"Worst case in the replay: {r.worst}.")
        else:
            evidence.append(r.note)
        pid = f"PP-{day.isoformat()}-{len(out) + 1}"
        out.append(PaperProposal(pid, r.key, r.old, r.new, PAPER_PROPOSAL_KEYS[r.key], tuple(evidence),
                                 _rollback(r.key, r.old), _rollback(r.key, r.new)))
    return out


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
       after the step went live: fix round 2, V-1). ``starts`` are the starts of the LIVE bot: ``eod_review.load_process_starts`` leaves out a
       row that ends ``; dry_run`` (a ``--once``, ``--dry-run`` or candidate start, W3's S8; 28 Nov 2026), which loaded no change into the live bot.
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
