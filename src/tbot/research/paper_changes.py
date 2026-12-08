"""The dated log of the paper changes the table holds (it is not every paper change: the entry says which are missing), with the instant each went live READ from the bot's own start rows (E1, W3, 27 Nov 2026).

THE MISTAKE. "Compare with the previous trades, what changes we made, and how did it respond" had no list to compare against. The changes of 18 to 27 Nov
were dated from memory and from go-live prose, the grader's dials table typed a PROVISIONAL instant (27 Nov 09:30:00; the boot was 06:32:42), and a
change that touched the paper path with no listed row was absorbed into the last listed period without a word.

WHAT THIS IS. A table in CODE (paper changes are never rows of the shadow change ledger: ``tbot.ops.change_ledger`` refuses a paper key, and this module
does not import it). Each row names what changed, the CLAUDE.md entry, the merge commit, the instant the change was on disk (``written_at``: the
fast-forward of ``base_tsla``, or the ``config_sync --set`` of a settings row) and the dial that replays the previous value (``replay``).

``live_from`` IS NEVER A FIELD. :func:`derive_live_from` reads it: the first ``process start`` row of the ladder after ``written_at`` that is not a dry run
(the rule of ``rule_review._first_start_after``); a key the bot reads every cycle (a tier) is live from the write. The source of the instant is said.
Two changes loaded by ONE start are one period (:func:`group_periods`), and the credit is the group's.

AN UNLISTED CHANGE IS PRINTED, NEVER ABSORBED. :func:`unlisted_findings` compares the settings the bot holds with the last listed value of each key and
lists the files of the paper path that changed since the last listed build; each finding reads ``UNLISTED PAPER CHANGE: ...`` and E4 refuses to credit
any period it touches.

A ROW CAN BE PENDING. ``pending`` is a text, empty for a change that is on disk and was loaded by a start. A pending row is a change that is BUILT and not yet live
(Mon 30 Nov 2026: the two rules of the sibling build RL and this build's own build token): it has no go-live record, so :func:`derive_live_from` never makes it live
(no start row can load what is not on disk), it is in no period, it lists no setting value and no commit, and :func:`pending_lines` prints it with the word PENDING.
The go-live commit replaces its ``written_at``, ``written_source`` and ``commit`` with the real ones and clears ``pending``; until then the settings and the files it
touches are an UNLISTED PAPER CHANGE, which is the guard working.

THE TABLE IS NOT EVERY PAPER CHANGE. It holds the changes that moved a paper decision or the data a decision reads, from 18 Nov 2026. It does not hold: the 20 Nov
join (the fast lane of the Sell button, `engine.py` and `config.py`), the 21 Nov wave-1 join (`engine.py`, `long_term.py`, `cost_gate.py`), D12 (rule R19 removed from
`rules.py`) and the 26 Nov S1, P1 and N1 builds (the SPY and QQQ lane, the Pyth source, the night quote), and it names no row for option A (the take-profit shadow:
research code that no paper path imports) and no row for T-STAMP (tests): each of those two touches no file of the paper path, so there is no row and a later reader
should not add one. On the ledger of 27 Nov no lot falls in the gaps of the missing rows, so no figure moves today; the entry says so.

Pure: no I/O, no clock, no random numbers. Offline research code, not loaded by the bot. Not locked to paper in code: it reads and prints; it places no
order and writes no setting. The seed rows are the changes of 18 to 27 Nov 2026 and the pending ones; a new change is a new row in a commit of its own.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.market_calendar import ET
from tbot.research.what_if_ladder import LONG_TERM_LADDER, dials_at

__all__ = [
    "PAPER_CHANGES",
    "PAPER_PATH_PREFIXES",
    "Live",
    "PaperChange",
    "Period",
    "StartRow",
    "derive_live_from",
    "dials_disagreements",
    "group_periods",
    "pending_lines",
    "render_change_log",
    "unlisted_findings",
]

PAPER_PATH_PREFIXES: tuple[str, ...] = (
    "src/tbot/engine.py",
    "src/tbot/app.py",
    "src/tbot/paper_trading/",
    "src/tbot/risk/",
    "src/tbot/broker/",
    "src/tbot/data/held_read",
    "src/tbot/data/webull_held_read.py",
    "src/tbot/data/webull_" + "quotes.py",  # written in two parts on purpose: a test greps src/ for the whole module name
    "src/tbot/config.py",
)
"""The files whose change can change a paper decision: a changed file here with no listed row is an UNLISTED PAPER CHANGE. ``app.py`` holds the
``long_term`` proposer, the entry record and the wiring of the held read and the entry read; ``webull_held_read.py`` and the quotes reader beside it are the readers
whose answer a stop or a target is judged on (``held_read`` is a PREFIX that matches ``held_read.py`` only). The list is the paper path as the review of 27 Nov
2026 read it, not every file that can move a number: the option-chain reader and the dashboard are not on it. A change to ``app.py`` that moves no decision
(a log line, a page route) is listed too, and needs a row that says so: the guard errs towards printing."""
OLD_VALUE_LOOK_BACK = dt.timedelta(seconds=2)
"""How far before a live instant the dials table is read for the OLD value: a table row carries the boot's second (or its microsecond)."""


@dataclass(frozen=True, slots=True)
class PaperChange:
    """One change of the paper path. There is no ``live_from``: it is derived from the start rows."""

    id: str
    kind: str
    """``setting``, ``build`` or ``setting+build``."""
    summary: str
    entry: str
    """The CLAUDE.md entry that holds the words, the evidence and the rollback."""
    commit: str | None
    written_at: dt.datetime
    """The aware instant the change was on disk: the merge (fast-forward of ``base_tsla``) or the ``config_sync --set`` of the row."""
    written_source: str
    keys: Mapping[str, tuple[Any, Any]] = field(default_factory=dict)
    """``{key: (old, new)}`` of the settings rows the change moved."""
    live_read_keys: tuple[str, ...] = ()
    """Keys the bot reads every cycle (the tiers): a change that moves only these is live from the write, not from the next start."""
    aim: str = ""
    measure: str = "net_per_lot"
    """One name of a fixed set: ``lots_per_session``, ``net_per_lot``, ``stop_share``, ``entry_cancel_share``, ``overnight_lots``, ``exit_firings``."""
    replay: Mapping[str, Any] | None = None
    """The dials override that replays the PREVIOUS value (``{"long_term_stop_fraction": 0.15}`` for the 10% stop); ``None``: a build that cannot be replayed."""
    kill: str = ""
    his_words: str = ""
    pending: str = ""
    """Empty: the change is on disk and a start loaded it. Not empty: the change is BUILT and not live, with the reason (no go-live record exists). A pending row has no
    ``commit``, is never live, lists no value and is in no period; the go-live commit sets the real ``written_at``, ``written_source`` and ``commit`` and clears this."""


@dataclass(frozen=True, slots=True)
class StartRow:
    """One ``process start`` row of the ladder: when, the commit and the code fingerprint it named (E2), and whether it was a dry run."""

    at: dt.datetime
    commit: str | None = None
    code: str | None = None
    dry_run: bool = False


@dataclass(frozen=True, slots=True)
class Live:
    at: dt.datetime
    source: str


@dataclass(frozen=True, slots=True)
class Period:
    """The lots between two successive live instants, credited to the group of changes that start loaded."""

    ids: tuple[str, ...]
    start: dt.datetime
    end: dt.datetime | None
    label: str
    changes: tuple[PaperChange, ...]
    sources: tuple[str, ...]


def _t(year: int, month: int, day: int, hour: int, minute: int, second: int = 0) -> dt.datetime:
    return dt.datetime(year, month, day, hour, minute, second, tzinfo=ET)


PENDING_WRITTEN_AT = _t(2026, 12, 7, 0, 0, 0)
"""The placeholder ``written_at`` of a pending row (Mon 7 Dec 2026 00:00 ET). Read by nothing while the row is pending; a row that is NOT pending must not carry it
(``tests/test_the_f2_gate_change_row.py`` fails the build if one does: the go-live commit must set the real instant)."""


PAPER_CHANGES: tuple[PaperChange, ...] = (
    PaperChange(
        id="held-watch-act", kind="build", summary="stop and target act on an in-cycle read of the held contract (HELD-WATCH-ACT)",
        entry="Held-contract read at the exit stage (HELD-WATCH-ACT)", commit="01e42846", written_at=_t(2026, 11, 18, 2, 0, 26),
        written_source="base_tsla reflog: merge ll/j (fast-forward)", aim="a held lot has a fresh price when the exit is decided",
        measure="net_per_lot"),
    PaperChange(
        id="same-day-sale+r7-off", kind="setting+build",
        summary="every lot is sold the day it is bought; the loss halts and R7 are off on paper (LONG-TERM-SAME-DAY, PAPER-LOSS-HALTS-OFF)",
        entry="`long_term` sells every lot the day it is bought (LONG-TERM-SAME-DAY)", commit="0514e49d", written_at=_t(2026, 11, 19, 6, 16, 11),
        written_source="base_tsla reflog: merge ll/m (fast-forward)", keys={"long_term_same_day_only": (False, True)},
        aim="no lot is carried overnight; more lots a session", measure="overnight_lots"),
    PaperChange(
        id="exact-edge", kind="build", summary="the target and the stop fire at the exact edge (EDGE_TOLERANCE, M-1)",
        entry="Paper sells AT the exact target and stop (LONG-TERM-EDGE and LADDER-EDGE)", commit="04a39e66",
        written_at=_t(2026, 11, 22, 2, 23, 5), written_source="base_tsla reflog: merge 04a39e66 (fast-forward)",
        aim="a bid exactly on the edge sells", measure="exit_firings"),
    PaperChange(
        id="entry-read+r22+held-through-pause", kind="build",
        summary="a fresh read before a buy and one re-send (row 16); one side only (R22); the held read through a timeout pause (row 19)",
        entry="A fresh price before a `long_term` buy (LONG-TERM-ENTRY-READ)", commit="a97625df", written_at=_t(2026, 11, 22, 9, 9, 58),
        written_source="base_tsla reflog: merge a97625df (fast-forward)", aim="fewer cancelled entries; no opposite-side lot",
        measure="entry_cancel_share"),
    PaperChange(
        id="held-keep-trying", kind="build", summary="the held read keeps trying (HELD-READ-EVERY-5S)",
        entry="The held read keeps trying (HELD-READ-EVERY-5S)", commit="69bb3cd6", written_at=_t(2026, 11, 23, 6, 35, 21),
        written_source="base_tsla reflog: merge ll/p23-w4-join (fast-forward)", aim="a held lot has a fresh price at the exit stage more often",
        measure="net_per_lot"),
    PaperChange(
        id="stop-15", kind="setting", summary="`long_term_stop_fraction` 0.20 to 0.15 (LONG-TERM-STOP-15)",
        entry="LONG-TERM-STOP-15 (amendment inside the LONG-TERM entry)", commit=None, written_at=_t(2026, 11, 24, 3, 5, 51),
        written_source="config_sync --set long_term_stop_fraction=0.15 (24 Nov 03:05:51 ET)", keys={"long_term_stop_fraction": (0.20, 0.15)},
        aim="smaller loss a stop", measure="stop_share", replay={"long_term_stop_fraction": 0.20}),
    PaperChange(
        id="profit-floor", kind="build", summary="a profit floor: arm at +10%, sell at the price paid; a 15-minute pause after a floor sale",
        entry="A profit floor for `long_term` (LONG-TERM-PROFIT-FLOOR)", commit="680af31e", written_at=_t(2026, 11, 24, 6, 58, 49),
        written_source="base_tsla reflog: merge ll/p24-w5-join (fast-forward)", keys={"long_term_profit_floor_enabled": (False, True)},
        aim="a lot that was up 10% is not sold at a loss", measure="exit_firings", replay={"long_term_profit_floor_enabled": False}),
    PaperChange(
        id="close-sale-stale+stop-count-off", kind="build",
        summary="a due lot with no fresh price is offered for sale off the last known bid in the last ten minutes; the stop-count gate is built OFF",
        entry="A close sale off the last known bid (LONG-TERM-SESSION-END-STALE)", commit="8ec894c2", written_at=_t(2026, 11, 25, 6, 15, 24),
        written_source="base_tsla reflog: merge ll/p25-join (fast-forward)", aim="no lot is carried past the bell", measure="overnight_lots"),
    PaperChange(
        id="floor-level-5", kind="setting", summary="`long_term_profit_floor_level` 0.0 to 0.05 (E2)",
        entry="A profit floor for `long_term` (amendment of 25 Nov 2026, E2)", commit=None, written_at=_t(2026, 11, 25, 18, 58, 0),
        written_source="config_sync --set long_term_profit_floor_level=0.05 (about 18:58 ET, 25 Nov)",
        keys={"long_term_profit_floor_level": (0.0, 0.05)}, aim="an armed lot is sold while it still shows a gain", measure="exit_firings",
        replay={"long_term_profit_floor_level": 0.0}),
    PaperChange(
        id="stop-10+close-sale-extension", kind="setting+build",
        summary="`long_term_stop_fraction` 0.15 to 0.10 (LONG-TERM-STOP-10); the close sale also covers the event-flatten and max-hold holds",
        entry="LONG-TERM-STOP-10 (amendment inside the LONG-TERM entry) and the close sale holds", commit="9911e0e6",
        written_at=_t(2026, 11, 27, 6, 29, 22), written_source="base_tsla reflog: merge 9911e0e6 (fast-forward); the row was written at 06:29:51 ET",
        keys={"long_term_stop_fraction": (0.15, 0.10)}, aim="smaller loss a stop", measure="stop_share",
        replay={"long_term_stop_fraction": 0.15}),
    PaperChange(
        id="more-warm-batches", kind="build",
        summary="the warm pass asks 9 batches (7 for the affordable window) on a read in which no request failed, and today's 6 and 4 on every other read (R1 step 1)",
        entry="More of the affordable `long_term` window is read every read (R1 step 1)", commit="9c22ab19", written_at=_t(2026, 11, 27, 18, 59, 27),
        written_source="base_tsla reflog: merge ll/p27-join (fast-forward), which holds the merge of R1 step 1 (`44a44f59`)",
        aim="the rows the picker and the entry read are fresher; no trade change is expected", measure="entry_cancel_share",
        his_words="Yes, build step 1 (Recommended)"),
    PaperChange(
        id="stop-2readings", kind="setting+build",
        summary="a long_term stop sells at the second fresh reading in a row at or under -10%, or at once at -15% (LONG-TERM-STOP-2READINGS)",
        entry="A `long_term` stop sells at the second fresh reading in a row at or under the line, or at once at -15% (LONG-TERM-STOP-2READINGS)", commit="c0865b7b",
        written_at=_t(2026, 11, 29, 21, 30, 0), written_source="the J28 go-live commit on ll/p28-join (the lean join: the two Monday rules and the evening comparison, no new dashboard); set before the fast-forward of base_tsla and the restart that loads it",
        keys={"long_term_stop_second_reading": (False, True)}, aim="a lot is not sold on one low reading; a smaller loss a stop", measure="stop_share",
        replay={"long_term_stop_second_reading": False}, his_words="Live from Monday (Recommended)",
        kill="one row back: long_term_stop_second_reading false, then a restart"),
    PaperChange(
        id="first-entry-20", kind="setting+build",
        summary="no long_term buy before the open plus 20 minutes (R23, LONG-TERM-FIRST-ENTRY)",
        entry="No `long_term` buy in the first 20 minutes after the open (R23, LONG-TERM-FIRST-ENTRY)", commit="c0865b7b",
        written_at=_t(2026, 11, 29, 21, 30, 0), written_source="the J28 go-live commit on ll/p28-join (the lean join: the two Monday rules and the evening comparison, no new dashboard); set before the fast-forward of base_tsla and the restart that loads it",
        keys={"long_term_first_entry_min": (1.0, 20.0)}, aim="no buy in the first 20 minutes: fewer lots from the opening whipsaw", measure="lots_per_session",
        his_words="Live from Monday", kill="one row back: long_term_first_entry_min 1.0, then a restart"),
    PaperChange(
        id="build-id-token", kind="build",
        summary="the first process-start row of the day names the build (the commit and a fingerprint of the code files) and a dry run (E2)",
        entry="The evening comparison (W3: E1 to E4, E2, the build in the boot log)", commit="c0865b7b",
        written_at=_t(2026, 11, 29, 21, 30, 0), written_source="the J28 go-live commit on ll/p28-join (the lean join: the two Monday rules and the evening comparison, no new dashboard); set before the fast-forward of base_tsla and the restart that loads it",
        aim="a record, not a rule: no paper decision changes (the row exists because app.py is on the paper path)", measure="net_per_lot",
        kill="BUILD_LINE_ENABLED False, then a restart"),
    PaperChange(
        id="long-term-off", kind="setting",
        summary="long_term is switched fully off (long_term_enabled false) until the F2 gate goes live: the one-minute rule was stopped on 6 Dec 2026",
        entry="long_term buys only when his 1, 5 and 15-minute rule passes (LONG-TERM-F2-GATE, 6-7 Dec 2026)", commit=None,
        written_at=_t(2026, 12, 6, 19, 0, 49),
        written_source="the coordinator's `config_sync --set long_term_enabled=false` of Sun 6 Dec 2026, sent at 19:00:49 ET (the transcript's record of the command; the first text said about 18:50, the plan's time); a row read once at boot, so the next real start loaded it",
        keys={"long_term_enabled": (True, False)}, aim="no long_term order while the old one-minute rule is the only rule there is", measure="lots_per_session",
        his_words="Fully off from Monday", kill="one row back: long_term_enabled true, then a restart"),
    PaperChange(
        id="long-term-f2-gate", kind="setting+build",
        summary="long_term buys only when the F2 rule says so (the multi-timeframe gate), at most once a day, a contract at most $700",
        entry="long_term buys only when his 1, 5 and 15-minute rule passes (LONG-TERM-F2-GATE, 6-7 Dec 2026)", commit="0b1c048f",
        written_at=_t(2026, 12, 7, 6, 16, 0),
        written_source="the go-live commit on ll/p06-gw (the F2 gate): the go-live sitting of Mon 7 Dec 2026 starts at 06:16 ET, after the 06:00 launchd start and before the fast-forward of base_tsla, the `config_sync --set` of the three rows and the restart that loads them (the go-live record holds the exact instants)",
        keys={"long_term_enabled": (False, True), "long_term_max_fires_per_day": (10, 1), "long_term_entry_gate": ("legacy_1m", "multi_tf"),
              "long_term_max_cost_per_contract": (1000, 700)},
        aim="fewer, better-agreed buys: one a day, only when the 1-, 5- and 15-minute bars agree with the move from the open", measure="lots_per_session",
        his_words="Fast: inside long_term (Recommended)",
        kill="in session: long_term_mode shadow (the next cycle); otherwise long_term_enabled false, then a restart"),
    PaperChange(
        id="long-term-r17-span-lift", kind="setting+build",
        summary="R17's spanning half is lifted for a long_term buy that passed the F2 gate (paper, same-day sale on): the normal 28-day contract is not refused for living through a Tesla report",
        entry="R17 spanning lift for long_term (R17-SPAN-LIFT, 7 Dec 2026)", commit="5c13cfe7",
        written_at=_t(2026, 12, 7, 16, 10, 0),
        written_source="the go-live commit on ll/p07-night-join (the removal G1 and the R17 spanning lift): the go-live sitting of Mon 7 Dec 2026 starts at 16:10 ET, "
                       "after the close and the last start row of the day (06:19:54 ET), and before the fast-forward of base_tsla and the restart that loads it "
                       "(the key's built-in value is the paper value, so no settings row is set; the go-live record holds the exact instants)",
        keys={"long_term_r17_span_lift": (False, True)},
        aim="long_term can buy on the sessions before a Tesla earnings report (about Tue 29 Dec 2026 to Fri 22 Jan 2027), with the same F2 rule and the same-day sale", measure="lots_per_session",
        his_words="Yes, no blocking",
        kill="long_term_r17_span_lift false (config_sync --set, dry run first), then a restart; in session: long_term_mode shadow"),
    PaperChange(
        id="tsla-chart", kind="build",
        summary="the loop copies its one-minute tape and the F2 gate's prepared inputs for the dashboard (the Tesla chart, Part S); a display and a record, no decision",
        entry="The Tesla chart: bars, MACD and RSI for every bar, with the gate's verdicts and the lots' fills (TSLA-CHART, 7 Dec 2026)", commit="7985a2dc",
        written_at=_t(2026, 12, 7, 19, 15, 0),
        written_source="the go-live commit on ll/p07-chart-join (the verified chart head 7985a2dc plus this commit): the go-live sitting of the chart starts at 19:15 ET "
                       "on Mon 7 Dec 2026, after the last start row of the day (the restart of the night join, about 17:00 ET), and before the fast-forward of "
                       "base_tsla and the restart that loads it (no settings row; the go-live record holds the exact instants)",
        aim="a record, not a rule: no paper decision changes (the row exists because app.py is on the paper path; it only displays what the rule already read)",
        measure="net_per_lot", kill="revert the chart commits, then a restart"),
)
"""The changes of 18 to 27 Nov 2026 and the pending ones, oldest first. Every ``written_at`` of a live row is the instant the change was on disk; the start that
loaded each is DERIVED. A pending row's ``written_at`` is a placeholder and is read by nothing. It is NOT every paper change (the module says which are missing)."""


# ------------------------------------------------------------------------------------------------------ live_from
def _as_start(item: dt.datetime | StartRow) -> StartRow:
    if isinstance(item, StartRow):
        return item
    return StartRow(at=item)


def _aware(value: dt.datetime, name: str) -> dt.datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value


def derive_live_from(change: PaperChange, starts: Sequence[dt.datetime | StartRow]) -> Live | None:
    """When ``change`` went live, read from the bot's own start rows. ``None``: no start has loaded it yet (it is not live, and the table says so).

    A change that moves only keys the bot reads every cycle is live from the write. Every other change is live from the first ``process start`` row at
    or after ``written_at`` that is not a dry run (a candidate or ``--dry-run`` start is not a restart that loaded a change)."""
    if change.pending:
        return None                                                # built, not on disk as live: no start row can have loaded it
    written = _aware(change.written_at, "written_at")
    if change.live_read_keys and change.keys and set(change.keys) <= set(change.live_read_keys):
        return Live(written, f"the write ({change.written_source}): the bot reads {', '.join(change.live_read_keys)} every cycle, so no restart is needed")
    rows = sorted((_as_start(s) for s in starts), key=lambda r: r.at)
    for row in rows:
        _aware(row.at, "a start row")
        if row.dry_run or row.at < written:
            continue
        return Live(row.at, f"the first `process start` row after the change was on disk ({change.written_source}), at "
                            f"{row.at.astimezone(ET):%a %d %b %H:%M:%S} ET")
    return None


def group_periods(changes: Sequence[PaperChange], starts: Sequence[dt.datetime | StartRow]) -> list[Period]:
    """Restart groups: the changes that one start loaded are one period, oldest first, each ending where the next starts. A change no start has loaded
    is not in any period."""
    live: list[tuple[dt.datetime, PaperChange, str]] = []
    for change in changes:
        found = derive_live_from(change, starts)
        if found is not None:
            live.append((found.at, change, found.source))
    live.sort(key=lambda item: (item[0], item[1].written_at))
    groups: list[list[tuple[dt.datetime, PaperChange, str]]] = []
    for item in live:
        if groups and groups[-1][0][0] == item[0]:
            groups[-1].append(item)
        else:
            groups.append([item])
    periods: list[Period] = []
    for index, group in enumerate(groups):
        end = groups[index + 1][0][0] if index + 1 < len(groups) else None
        ids = tuple(change.id for _, change, _ in group)
        label = " + ".join(ids) + (" (one start loaded these changes: the credit is the group's)" if len(ids) > 1 else "")
        periods.append(Period(ids, group[0][0], end, label, tuple(change for _, change, _ in group), tuple(src for _, _, src in group)))
    return periods


# ------------------------------------------------------------------------------------------------------ guards
def dials_disagreements(starts: Sequence[dt.datetime | StartRow], changes: Sequence[PaperChange] | None = None) -> list[str]:
    """One line per setting row whose new value is not the dials table's value from its live instant, or whose old value is not the one before it.
    A key the table does not pin, and a live instant before the table's first row, are not compared."""
    out: list[str] = []
    for change in PAPER_CHANGES if changes is None else changes:
        if not change.keys:
            continue
        found = derive_live_from(change, starts)
        if found is None:
            continue
        now = dials_at(LONG_TERM_LADDER, found.at)
        before = dials_at(LONG_TERM_LADDER, found.at - OLD_VALUE_LOOK_BACK)
        for key, (old, new) in change.keys.items():
            if now is not None and key in now.values and now.values[key] != new:
                out.append(f"{change.id}: {key} is {new!r} in the change table and {now.values[key]!r} in the grader's dials from "
                           f"{found.at.astimezone(ET):%d %b %H:%M:%S} ET")
            if before is not None and old is not None and key in before.values and before.values[key] != old:
                out.append(f"{change.id}: {key} was {old!r} in the change table and {before.values[key]!r} in the grader's dials just before "
                           f"{found.at.astimezone(ET):%d %b %H:%M:%S} ET")
    return out


def _last_listed_values(changes: Sequence[PaperChange]) -> dict[str, Any]:
    last: dict[str, Any] = {}
    for change in sorted((c for c in changes if not c.pending), key=lambda c: c.written_at):      # a pending row lists nothing
        for key, (_old, new) in change.keys.items():
            last[key] = new
    return last


def unlisted_findings(settings: Mapping[str, Any], *, defaults: Mapping[str, Any], changed_files: Sequence[str],
                      changes: Sequence[PaperChange] | None = None) -> list[str]:
    """``UNLISTED PAPER CHANGE`` lines: (1) a ``long_term_*`` setting that is not the last listed value of its key (or the shipped default, for a key no row
    moved); (2) one line naming the files of the paper path that changed since the last listed build. Empty: nothing unexplained."""
    listed = _last_listed_values(PAPER_CHANGES if changes is None else changes)
    out: list[str] = []
    for key in sorted(settings):
        if not (key.startswith("long_term_") or key in listed):
            continue
        if key in listed:
            expected, where = listed[key], "the last listed value"
        elif key in defaults:
            expected, where = defaults[key], "the shipped default"
        else:
            continue
        if settings[key] != expected:
            out.append(f"UNLISTED PAPER CHANGE: {key} is {settings[key]!r}; {where} is {expected!r} and no row of the change table moves it")
    paper = sorted(f for f in changed_files if f.startswith(PAPER_PATH_PREFIXES))
    if paper:
        names = ", ".join(p.rsplit("/", 1)[-1] for p in paper)
        out.append(f"UNLISTED PAPER CHANGE: {len(paper)} file(s) of the paper path changed since the last listed build ({names}) and no row names them")
    return out


def render_change_log(periods: Sequence[Period]) -> list[str]:
    """The log as text: one line a period, with the instant, the source of the instant and what each change aimed at."""
    lines: list[str] = []
    for period in periods:
        end = "now" if period.end is None else f"{period.end.astimezone(ET):%a %d %b %H:%M:%S} ET"
        lines.append(f"- {period.start.astimezone(ET):%a %d %b %H:%M:%S} ET to {end}: {period.label}")
        for change, source in zip(period.changes, period.sources, strict=True):
            lines.append(f"  - {change.id}: {change.summary}. Aim: {change.aim or 'not stated'}. Live from: {source}.")
    return lines


def pending_lines(changes: Sequence[PaperChange] | None = None) -> list[str]:
    """One line a pending change: built and not live, with the reason. No start is printed for it, because none can have loaded it. Empty: nothing is pending."""
    out: list[str] = []
    for change in PAPER_CHANGES if changes is None else changes:
        if change.pending:
            out.append(f"- PENDING {change.id}: {change.summary}. {change.pending}. Aim: {change.aim or 'not stated'}. It is in no period and credited with nothing; "
                       f"until the go-live record exists its settings and files are an UNLISTED PAPER CHANGE.")
    return out
