"""Three of the register's invariants as daily checks of the end-of-day review (INV-01, INV-03, INV-04; plan row 41; 25 Nov 2026).

**Record only.** Each check reads the ledger through the review's own read-only connection after the close and says in one line, for
the session, whether the invariant held. It stops nothing and sets nothing: an offline line reports. The refusal of INV-01 in the entry
stage (box #122, R-F) is a paper change and is not here.

* **INV-01, every held ``long_term`` lot has a printed bid at most 30 s old, each cycle.** A held-lot cycle is one row of
  ``position_price_snapshot`` (read by ``eod_review.load_held_lot_cycles``, the one allowed reader of that table). It is FRESH when the
  bid is a positive number and the age a finite number from 0 to 30 s: the exits' own bound (``fresh_printed_bid``). A missing bid, a
  missing or negative age is not fresh (unknown is not fresh). A run of 3 or more cycles in a row without a fresh bid is BROKEN: the
  exit stage was blind for the lot, and its stop, target and same-day sale act only on a fresh printed bid. Shorter runs are a WARN. A
  hole of more than 2.5 cycles between two rows of one lot is "cycles with no row": it ends the run on each side, is never counted as
  fresh and keeps the line from saying ``held``. **What the check could not read is a finding, never a pass:** a row that no entry fill
  names is left out and COUNTED, and a day with such rows is at least a WARN (``not checked`` when no row of the day matched a lot); a
  lot that was held and has no row at all (found from the entry and exit fills, ``eod_review.SilentLot``) reads "no rows recorded for lot
  X (held HH:MM-HH:MM ET)", a WARN. Rows that stop early, before a lot's sale or the close, are still not seen. Judged from 19 Nov 2026
  (the first session of the same-day regime) only.
* **INV-03, every stop sale is filled within 2 cycles of its verdict.** A stop sale is an exit order whose ``meta.reason`` is
  ``long_term_stop``. The verdict is the cycle clock (``order_events.occurred_at``) of the first stop order of the chain and the fill is
  the cycle clock of the order that filled: both are the host's cycle clock, so the count is whole cycle lengths (:func:`cycles_between`:
  one rule, written down). **The vendor's fill stamp is never subtracted from a host stamp** (on 23 Nov 2026 the host clock ran about
  7.9 s fast and fills were stamped before the sends); the seconds are printed as information only. One or two cycles late is "late" (a
  WARN, inside the invariant); more than 2, or never filled, is BROKEN. A cancelled stop order names no contract, so two lots are told
  apart by the PRICE PAID in the order's detail text (:func:`paid_of`); only when it is absent does the pairing fall back to cycle
  order, and the line says so. **It sees a stop that was sent.** A verdict that made no order (no fresh bid) is not in the ledger: that is
  INV-01's.
* **INV-04, every entry order carries its why, its entry record, its quote stamp and its open.** Read from
  ``order_events.payload_json -> meta.long_term``. Each field has its OWN "live from" instant (:data:`LIVE_FROM`): an order sent before a
  field existed is never read as a failure. The open is ``entry_record.tape.open_px``; its SOURCE is not stored, so the line states it as
  a constant (:data:`OPEN_SOURCE_TEXT`), true while ``_long_term_direction`` reads the Webull 1-minute bar book and nothing else (a test
  pins that premise). A stamp that is present and null is UNKNOWN, a WARN counted apart; an absent key is the defect. An order that
  carries no strategy tag is left out and COUNTED, and a day with such orders is at least a WARN (``not checked`` when no tagged order
  was recorded).

Every judge is a pure function of plain rows; the loaders read through the connection the caller gives (never a second one) and the
entry point :func:`day_results` never raises: a table that cannot be read is "not checked", never "held". Nothing here is loaded by the
bot (``tests/test_daily_invariants_cannot_reach_the_live_desk.py``). Each later invariant (INV-02, INV-05 to INV-12) can be one more
function and one more entry of :func:`day_results`.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import sqlite3
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tbot.compute.repricer import tick_size
from tbot.market_calendar import ET, session_for
from tbot.research import eod_review as er

__all__ = [
    "EntryOrder",
    "EntryOrders",
    "InvariantResult",
    "StopOrder",
    "cycles_between",
    "day_results",
    "judge_entry_orders",
    "judge_held_lot_bids",
    "judge_stop_sales",
    "load_entry_orders_raw",
    "load_stop_orders",
    "paid_of",
    "pair_stop_sales",
    "render_lines",
    "summary_line",
    "unbuilt_results",
]

STATUS_HELD = "held"
STATUS_WARN = "WARN"
STATUS_BROKEN = "BROKEN"
STATUS_NO_CASES = "no cases"
STATUS_NOT_CHECKED = "not checked"
LINE_PREFIXES = tuple(f"{status}:" for status in (STATUS_HELD, STATUS_WARN, STATUS_BROKEN, STATUS_NO_CASES, STATUS_NOT_CHECKED))
"""The five words a line of a check starts with after its code (``INV-01 held:``). A later reader (box #166) parses them; a test pins them."""

FRESH_AGE_S = er.FRESH_QUOTE_AGE_S
"""The exits' own bound on a bid they sell off (``ExitRules.trail_max_quote_age_s``), the review's constant: one number, compared by a test."""
STOP_REASON = "long_term_stop"
"""The ``meta.reason`` the engine writes on a stop sale's order (``str(LongTermExitReason.STOP)``). A test compares it with the engine's own
enum and with the line of ``engine.py`` that writes it: a rename there must fail here, not turn INV-03 into "no cases" every day."""
STALE_RUN_CYCLES = 3
"""A run of this many cycles in a row without a fresh bid is BROKEN (the register's "after 3 cycles")."""
GAP_CYCLES = 2.5
"""A hole between two rows of one lot of more than this many cycles (150 s at a 60 s cycle) is cycles with no row, not a late cycle."""
WINDOW_JOIN_CYCLES = 1.5
"""Runs of different lots that overlap or touch within this many cycles are one window."""
STOP_LATE_LIMIT_CYCLES = 2
"""The invariant: a stop sale is filled within this many cycles of its verdict."""
CHAIN_LINK_CYCLES = 3.5
"""A later stop order with NO price paid belongs to the chain of an unfilled one when it comes within this many cycles of that chain's last
order: nothing else says that the two belong together."""
KEYED_CHAIN_LINK_CYCLES = 10.0
"""The same window for a chain whose orders name the price paid (the key that tells two lots apart): a stall of the whole process (321 s on
18 Nov 2026, 5.4 cycles) must not cut one stop sale in two, so the window is wider; 10 cycles is 600 s."""
CYCLE_CLOCK_SLACK_S = 1.0
"""The slack in the count of cycles: two real consecutive cycle clocks are 59.9994 s apart at the least (1,281 gaps, 19 to 24 Nov 2026), so a
count of whole cycle lengths allows one second."""
SILENT_GRACE_CYCLES = 2
"""A lot held for less than this many cycles is not due a row of ``position_price_snapshot`` (it is written in the cycle after the fill)."""
SAME_CYCLE_FRACTION = 0.5
"""Stop orders closer than this fraction of a cycle are one cycle."""
DEFAULT_CYCLE_S = 60.0
MAX_RUN_LINES = 12
INV01_SCOPE_START = dt.date(2026, 11, 19)
"""INV-01 is judged from this Eastern date (``practice_splits.LONG_TERM_BREAK``): the first session of the same-day regime. Before it a
lot was held overnight and the check was never meant to hold; the earlier days would read BROKEN (12, 16 and 17 Nov) and are history."""

LIVE_FROM: dict[str, dt.datetime] = {
    "why": dt.datetime(2026, 11, 13, 0, 0, tzinfo=ET),
    "quote_stamp": dt.datetime(2026, 11, 21, 15, 37, 12, tzinfo=ET),
    "entry_record": dt.datetime(2026, 11, 24, 7, 3, 24, tzinfo=ET),
}
"""When each field of an entry order began to exist, in Eastern time. ``why``: STRATEGY-DATA-MAXIMAL-CAPTURE, commit of 13 Nov 2026 05:56
(no entry order exists between 12 Nov and 16 Nov, so the first order that carries it is 16 Nov). ``quote_stamp``: RD20-4, live with the
wave-1 restart of 21 Nov (the bot's own ``process start`` row, 15:37:12; the go-live record says 15:36:46, the kickstart). ``entry_record``:
LONG-TERM-ENTRY-RECORD, live with the wave-5 restart of 24 Nov (the ``process start`` row, 07:03:24; the go-live record says 07:04). The
open sits inside the entry record and is judged from its instant."""
FIELD_NAMES = ("why", "quote_stamp", "entry_record", "open_px")
ENTRY_RECORD_SWITCH = "long_term_entry_record_enabled"
OPEN_SOURCE_TEXT = "Webull 1-minute bar book, the 09:30 bar"
"""The source of the open on an entry order. NOT a stored field: derived, and true while ``app._long_term_direction`` reads that book and
nothing else (``tests/test_daily_invariants_entry_orders.py`` pins the premise)."""
RECORD_GROUPS = ("tape", "needed", "iv", "readings")
UNREAD_BY_DESIGN = frozenset({"readings.donchian"})
"""A group that holds only a reason is "unread". The Donchian reading is unread for every entry (it needs a held position's ``opened_at``)."""


@dataclass(frozen=True, slots=True)
class InvariantResult:
    """One invariant's verdict for one session, as plain data (a later box can store it without parsing the text)."""

    code: str
    status: str
    checked: int | None
    """The population judged: held-lot cycles (INV-01), stop sales (INV-03), entry orders (INV-04); ``None`` when not checked."""
    broken: int | None
    """How many of them broke the invariant: lot-runs of 3 or more (INV-01), stop sales over the limit or never filled (INV-03), entry
    orders with a missing field (INV-04)."""
    lines: tuple[str, ...]
    short: str
    """The words of the one-line summary the command prints."""
    detail: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class StopOrder:
    """One ``long_term_stop`` exit order and how it ended."""

    order_id: str
    event: str
    """The ledger's word for the order's end (``filled``, ``cancelled`` ...): its LAST event."""
    at: dt.datetime
    """The cycle clock (``order_events.occurred_at`` of its first event), aware."""
    printed_bid: float | None
    limit_price: float | None
    fill_price: float | None
    """The quantity-weighted price of its fill rows, ``None`` when it has none."""
    fill_at: dt.datetime | None
    """The vendor's stamp of the first fill row: information only, never subtracted from a cycle clock to count cycles."""
    occ_symbol: str | None
    """The contract of the fill: a cancelled order names none."""
    event_id: int = 0
    """The ledger's own number of the order's first event, the tie-break inside one cycle."""
    paid: float | None = None
    """The price paid for the lot, read from the order's ``meta.detail`` ("... of the $9.45 paid ..."): the key that tells two lots apart,
    because a cancelled stop order names no contract. ``None`` when the text does not carry it (unknown is not a key)."""


@dataclass(frozen=True, slots=True)
class EntryOrder:
    """One ``long_term`` entry order with its ``meta.long_term`` as written."""

    order_id: str
    at: dt.datetime
    event: str
    long_term: Mapping[str, Any] | None


@dataclass(frozen=True, slots=True)
class EntryOrders:
    orders: tuple[EntryOrder, ...] = ()
    untagged: int = 0
    """Entry-like orders of the day (not an exit) that carry no strategy tag: left out and counted."""


# ------------------------------------------------------------------------------------------------------------------ helpers
def cycle_seconds_of(settings: Mapping[str, Any] | None) -> float:
    """The cycle length from the effective settings; a value that is not a positive finite number is the 60 s default."""
    value = (settings or {}).get("cycle_seconds")
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or value <= 0:
        return DEFAULT_CYCLE_S
    return float(value)


def _aware(raw: object) -> dt.datetime | None:
    """A time-zone-aware stamp from ledger text, or ``None``: a naive stamp is an error, never a guess (CLAUDE.md section 1)."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _count(n: int, word: str, plural: str | None = None) -> str:
    return f"{n} {word if n == 1 else (plural or word + 's')}"


def _et(at: dt.datetime) -> str:
    return f"{at.astimezone(ET):%H:%M:%S}"


def _number(value: object) -> float | None:
    """A finite number or ``None`` (a bool is not a number here)."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _clip(value: object, n: int = 90) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= n else text[:n - 3] + "..."


_PAID_TEXT = re.compile(r"\bof the \$([0-9]+(?:\.[0-9]+)?) paid\b")


def paid_of(detail: object) -> float | None:
    """The price paid out of the sentence the stop rule writes into ``meta.detail`` ("fresh printed bid $8.00 is -15.3% of the $9.45 paid, at
    or below the -15% stop"). ``None`` when the text is not a string or does not say it, or when the price is not above zero. A test pins the
    sentence in ``long_term_exits.decide``: a rewording there must fail here and not turn every pairing into a guess."""
    if not isinstance(detail, str):
        return None
    found = _PAID_TEXT.search(detail)
    if found is None:
        return None
    value = float(found.group(1))
    return value if value > 0.0 else None


def _result(code: str, status: str, checked: int | None, broken: int | None, lines: Sequence[str], short: str,
            **detail: Any) -> InvariantResult:
    return InvariantResult(code, status, checked, broken, tuple(lines), short, detail)


def _not_checked(code: str, why: str, *, short: str | None = None, **detail: Any) -> InvariantResult:
    return _result(code, STATUS_NOT_CHECKED, None, None, [f"{code} not checked: {why}."], short or f"{code} not checked", **detail)


def _session_label(day: dt.date) -> str:
    session = session_for(day)
    if session is None:
        return "the session"
    return f"{session.open.astimezone(ET):%H:%M} to {session.close.astimezone(ET):%H:%M} ET"


# --------------------------------------------------------------------------------------------------------------------- INV-01
@dataclass(frozen=True, slots=True)
class _Run:
    occ: str
    cycles: tuple[er.HeldLotCycle, ...]

    @property
    def first(self) -> dt.datetime:
        return self.cycles[0].cycle_at

    @property
    def last(self) -> dt.datetime:
        return self.cycles[-1].cycle_at


def _is_fresh(row: er.HeldLotCycle) -> bool:
    """The exit rules' own test of a bid they may sell off: a positive finite bid and an age from 0 to the bound, inclusive."""
    bid, age = _number(row.bid), _number(row.quote_age_s)
    return bid is not None and bid > 0.0 and age is not None and 0.0 <= age <= FRESH_AGE_S


def _age_text(value: object) -> str:
    number = _number(value)
    return "unknown" if number is None else f"{number:.0f} s"


def judge_held_lot_bids(held: er.HeldLotCycles, *, cycle_seconds: float = DEFAULT_CYCLE_S,
                        scope_start: dt.date | None = INV01_SCOPE_START) -> InvariantResult:
    """INV-01 for ``held.day``. Pure: the rows are given. ``scope_start`` ``None`` lifts the scope (history, and the tests)."""
    day = held.day
    if scope_start is not None and day < scope_start:
        return _not_checked("INV-01", f"{day:%a %d %b %Y} is before {scope_start:%d %b %Y}, the first session of the same-day regime "
                                      "(a lot was held overnight before it and the check was never meant to hold on those days); "
                                      "no judgement is made")
    gap_s, join_s = GAP_CYCLES * cycle_seconds, WINDOW_JOIN_CYCLES * cycle_seconds
    lots: dict[tuple[str, str], list[er.HeldLotCycle]] = {}
    for row in held.rows:
        lots.setdefault((row.occ_symbol, row.opened_at), []).append(row)
    fresh = unknown = missing = 0
    runs: list[_Run] = []

    def close(occ: str, current: list[er.HeldLotCycle]) -> None:
        if current:
            runs.append(_Run(occ, tuple(current)))

    for (occ, _key), rows in sorted(lots.items()):
        rows.sort(key=lambda r: r.cycle_at)
        current: list[er.HeldLotCycle] = []
        previous: er.HeldLotCycle | None = None
        for row in rows:
            if previous is not None:
                gap = (row.cycle_at - previous.cycle_at).total_seconds()
                if gap > gap_s:
                    missing += max(1, int(gap // cycle_seconds) - 1)
                    close(occ, current)
                    current = []
            if _is_fresh(row):
                fresh += 1
                close(occ, current)
                current = []
            else:
                current.append(row)
                if _number(row.bid) is None and _number(row.quote_age_s) is None:
                    unknown += 1
            previous = row
        close(occ, current)
    total = len(held.rows)
    broken_runs = sorted((r for r in runs if len(r.cycles) >= STALE_RUN_CYCLES), key=lambda r: (r.first, r.occ))
    short_runs = [r for r in runs if len(r.cycles) < STALE_RUN_CYCLES]
    longest = max((len(r.cycles) for r in runs), default=0)
    windows: list[list[dt.datetime]] = []
    for run in broken_runs:
        if windows and run.first <= windows[-1][1] + dt.timedelta(seconds=join_s):
            windows[-1][1] = max(windows[-1][1], run.last)
        else:
            windows.append([run.first, run.last])
    not_fresh = total - fresh
    silent = tuple(s for s in held.silent_lots if (s.end - s.start).total_seconds() >= SILENT_GRACE_CYCLES * cycle_seconds)
    detail = dict(lots=len(lots), cycles=total, fresh=fresh, not_fresh=not_fresh, runs=len(broken_runs), windows=len(windows),
                  longest=longest, missing_cycles=missing, unmatched=held.unmatched, warn_runs=len(short_runs), unknown_rows=unknown,
                  silent_lots=len(silent))
    span = _session_label(day)
    tail = f" Left out: rows with no lot match: {held.unmatched}." if held.unmatched else ""
    if silent:
        tail += (f" {_count(len(silent), 'lot')} held in the session {'has' if len(silent) == 1 else 'have'} no row at all: "
                 "the exit stage recorded nothing for it, so nothing about its bids can be judged.")
    silent_lines = [f"  - no rows recorded for lot {s.occ_symbol} (held {s.start.astimezone(ET):%H:%M}-{s.end.astimezone(ET):%H:%M} ET)."
                    for s in silent]
    hole = (f" {_count(missing, 'cycle')} with no row (a gap of more than {gap_s:.0f} s between two rows of one lot): never counted as "
            "fresh, and a hole ends a run on each side.") if missing else ""

    def short_of(word: str, *own: str) -> str:
        """``INV-01 WARN (1 run, 7 rows with no lot match, 1 lot with no rows)``: the numbers of what was left out are in the summary line."""
        parts = [*own]
        if held.unmatched:
            parts.append(f"{_count(held.unmatched, 'row')} with no lot match")
        if silent:
            parts.append(f"{_count(len(silent), 'lot')} with no rows")
        return f"INV-01 {word}" + (f" ({', '.join(parts)})" if parts else "")

    if total == 0:
        if held.unmatched:
            return _result("INV-01", STATUS_NOT_CHECKED, None, None,
                           [f"INV-01 not checked: {_count(held.unmatched, 'row')} of the session {'was' if held.unmatched == 1 else 'were'} "
                            f"recorded and none matches a long_term entry fill, so no lot was judged.{tail}"],
                           short_of("not checked"), **detail)
        if silent:
            return _result("INV-01", STATUS_WARN, 0, 0,
                           [f"INV-01 WARN: no held-lot cycle was recorded between {span}.{tail}", *silent_lines],
                           short_of("WARN"), **detail)
        return _result("INV-01", STATUS_NO_CASES, 0, 0, [f"INV-01 no cases: no held long_term lot-cycle was recorded between {span}."],
                       "INV-01 no cases", **detail)
    if broken_runs:
        lot_names = {r.occ for r in broken_runs}
        head = (f"INV-01 BROKEN: {_count(len(broken_runs), 'lot-run')} of {STALE_RUN_CYCLES} or more cycles in a row without a printed bid "
                f"at most {FRESH_AGE_S:.0f} s old ({_count(len(windows), 'window')}, {_count(len(lot_names), 'lot')}; longest {longest} "
                f"cycles). {not_fresh} of {total} held-lot cycles ({span}) were not fresh in all"
                + (f", {unknown} of them with no bid and no age at all (unknown is not fresh)" if unknown else "")
                + ". Exposure, not a loss: the exit stage was blind for the lot, so its stop, target and same-day sale could not act."
                + hole + tail)
        lines = [head]
        for run in broken_runs[:MAX_RUN_LINES]:
            lines.append(f"  - {run.occ}: {len(run.cycles)} cycles in a row, {_et(run.first)} to {_et(run.last)} ET, age "
                         f"{_age_text(run.cycles[0].quote_age_s)} to {_age_text(run.cycles[-1].quote_age_s)}.")
        if len(broken_runs) > MAX_RUN_LINES:
            lines.append(f"  - and {len(broken_runs) - MAX_RUN_LINES} more runs, not listed.")
        return _result("INV-01", STATUS_BROKEN, total, len(broken_runs), [*lines, *silent_lines],
                       short_of("BROKEN", _count(len(broken_runs), "run")), **detail)
    if not_fresh or missing:
        if not_fresh:
            head = (f"INV-01 WARN: {not_fresh} of {total} held-lot cycles ({_count(len(lots), 'lot')}, {span}) had no printed bid at most "
                    f"{FRESH_AGE_S:.0f} s old, in {_count(len(short_runs), 'run')} of 1 or 2 cycles (longest {longest}); no run of "
                    f"{STALE_RUN_CYCLES} or more." + hole + tail)
        else:
            head = (f"INV-01 WARN: every one of the {total} held-lot cycles that has a row ({_count(len(lots), 'lot')}, {span}) had a "
                    f"printed bid at most {FRESH_AGE_S:.0f} s old, but" + hole + tail)
        return _result("INV-01", STATUS_WARN, total, 0, [head, *silent_lines], short_of("WARN"), **detail)
    if held.unmatched or silent:
        head = (f"INV-01 WARN: {total} of {total} held-lot cycles ({_count(len(lots), 'lot')}, {span}) had a printed bid at most "
                f"{FRESH_AGE_S:.0f} s old, but the session is not fully read." + tail)
        return _result("INV-01", STATUS_WARN, total, 0, [head, *silent_lines], short_of("WARN"), **detail)
    head = (f"INV-01 held: {total} of {total} held-lot cycles ({_count(len(lots), 'lot')}, {span}) had a printed bid at most "
            f"{FRESH_AGE_S:.0f} s old. Longest stale run: 0.")
    return _result("INV-01", STATUS_HELD, total, 0, [head], "INV-01 held", **detail)


# --------------------------------------------------------------------------------------------------------------------- INV-03
def _order_window(day: dt.date) -> tuple[str, str]:
    """The ``recorded_at`` window that holds every order whose cycle clock falls on the Eastern ``day`` (the review's own window)."""
    lo = (dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET) - dt.timedelta(days=1)).astimezone(dt.UTC).isoformat()
    hi = dt.datetime.combine(day + dt.timedelta(days=2), dt.time(0, 0), tzinfo=ET).astimezone(dt.UTC).isoformat()
    return lo, hi


def load_stop_orders(conn: sqlite3.Connection, day: dt.date) -> list[StopOrder]:
    """The ``long_term_stop`` exit orders of the Eastern ``day`` on the Webull paper venue, from ``order_events``, with their fills. One
    entry for each ORDER: its end is its LAST event and its payload the latest event that carries ``meta`` (the review's own rule V10).
    A manual Sell, a same-day sale, another strategy's exit and a simulator order are left out. Raises ``sqlite3.Error``."""
    lo, hi = _order_window(day)
    rows = conn.execute("SELECT event_id, order_id, event_type, payload_json, occurred_at, venue FROM order_events "
                        "WHERE recorded_at >= ? AND recorded_at < ? ORDER BY event_id", (lo, hi)).fetchall()
    last_event: dict[str, str] = {}
    first_at: dict[str, dt.datetime | None] = {}
    first_event_id: dict[str, int] = {}
    stops: dict[str, tuple[Mapping[str, Any], Mapping[str, Any]]] = {}
    for row in rows:
        if row["venue"] != "webull":
            continue
        order_id = str(row["order_id"])
        last_event[order_id] = str(row["event_type"])
        if order_id not in first_at:
            first_at[order_id] = _aware(row["occurred_at"])
            first_event_id[order_id] = int(row["event_id"])
        try:
            payload = json.loads(row["payload_json"]) or {}
        except (TypeError, ValueError):
            continue
        meta = payload.get("meta") if isinstance(payload, dict) else None
        if isinstance(meta, dict) and meta.get("exit") and meta.get("reason") == STOP_REASON:
            stops[order_id] = (payload, meta)
    wanted = [oid for oid in stops if first_at.get(oid) is not None and first_at[oid].astimezone(ET).date() == day]
    fills: dict[str, list[sqlite3.Row]] = {}
    for start in range(0, len(wanted), 400):
        chunk = wanted[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        for fill in conn.execute(
                "SELECT f.order_id AS order_id, f.price AS price, f.qty AS qty, f.filled_at AS filled_at, c.occ_symbol AS occ_symbol "
                f"FROM fill AS f JOIN option_contract AS c ON c.contract_id = f.contract_id WHERE f.order_id IN ({marks}) "
                "ORDER BY f.fill_id", chunk):
            fills.setdefault(str(fill["order_id"]), []).append(fill)
    out: list[StopOrder] = []
    for order_id in wanted:
        payload, meta = stops[order_id]
        mine = fills.get(order_id, [])
        priced = [(float(f["price"]), abs(int(f["qty"]))) for f in mine if _number(f["price"]) is not None and int(f["qty"]) != 0]
        weight = sum(q for _p, q in priced)
        price = sum(p * q for p, q in priced) / weight if weight else None
        out.append(StopOrder(
            order_id=order_id, event=last_event[order_id], at=first_at[order_id], printed_bid=_number(meta.get("printed_bid")),
            limit_price=_number(payload.get("limit_price")), fill_price=price,
            fill_at=_aware(mine[0]["filled_at"]) if mine else None, occ_symbol=str(mine[0]["occ_symbol"]) if mine else None,
            event_id=first_event_id[order_id], paid=paid_of(meta.get("detail"))))
    return sorted(out, key=lambda o: (o.at, o.event_id, o.order_id))


@dataclass(slots=True, eq=False)
class _Chain:
    """The stop orders of one stop sale so far. ``paid`` is its key (the first price paid any of its orders named)."""

    orders: list[StopOrder] = field(default_factory=list)
    guessed: bool = False
    paid: float | None = None

    def add(self, order: StopOrder, guessed: bool) -> None:
        self.orders.append(order)
        self.guessed = self.guessed or guessed
        if self.paid is None:
            self.paid = order.paid

    def link_s(self, cycle_s: float) -> float:
        """How long after its last order the chain stays open for a later order."""
        return (KEYED_CHAIN_LINK_CYCLES if self.paid is not None else CHAIN_LINK_CYCLES) * cycle_s


@dataclass(frozen=True, slots=True)
class StopSale:
    """One stop sale: the orders sent for it, the one that filled, and how many cycles after the verdict it filled."""

    orders: tuple[StopOrder, ...]
    filled: StopOrder | None
    cycles_late: int | None
    guessed: bool
    """The orders were paired by cycle order where the price paid could not tell the lots apart (a cancelled stop order names no contract)."""

    @property
    def first(self) -> StopOrder:
        return self.orders[0]


def cycles_between(first: dt.datetime, last: dt.datetime, cycle_s: float) -> int:
    """The cycles late of a stop sale: the WHOLE cycle lengths between the cycle clock of the verdict and the cycle clock of the fill, with
    :data:`CYCLE_CLOCK_SLACK_S` of slack (two real consecutive cycle clocks are 59.9994 s apart at the least), and at least 1 for an order of a
    later cycle. 0 for the same cycle (within :data:`SAME_CYCLE_FRACTION` of a cycle). So 59 s is 1, 90 s is 1 (one late cycle), 119 s is 2,
    150 s is 2, 321 s (the stall of 18 Nov 2026) is 5. The earlier count, ``round()`` of the seconds over the cycle length, rounded half to
    even: 90 s and 150 s both read 2."""
    elapsed = (last - first).total_seconds()
    if elapsed <= SAME_CYCLE_FRACTION * cycle_s:
        return 0
    return max(1, int((elapsed + CYCLE_CLOCK_SLACK_S) // cycle_s))


def _sale(chain: _Chain, cycle_s: float) -> StopSale:
    last = chain.orders[-1]
    if last.event == "filled":
        return StopSale(tuple(chain.orders), last, cycles_between(chain.orders[0].at, last.at, cycle_s), chain.guessed)
    return StopSale(tuple(chain.orders), None, None, chain.guessed)


def _continue(order: StopOrder, free: Sequence[_Chain], n_cluster: int) -> tuple[_Chain | None, bool]:
    """The open chain (from an EARLIER cycle) that ``order`` continues, and whether choosing it was a guess.

    An order with a price paid goes to the chain with the same price paid (there is only one: an order with that price joins it and never
    opens a second), a guess when a chain with no price paid is also open; with none of those it goes to a chain with no price paid (a
    guess), and with none of those it is a new stop. An order with no price paid goes to the oldest open chain: a guess when another chain
    is open, when a chain has a price paid (it may belong to that lot) or when another order is in its cycle."""
    if order.paid is not None:
        same = [c for c in free if c.paid == order.paid]
        loose = [c for c in free if c.paid is None]
        if same:
            return same[0], bool(loose)
        if loose:
            return loose[0], True
        return None, False
    if not free:
        return None, False
    return free[0], any(c.paid is not None for c in free) or len(free) > 1 or n_cluster > 1


def pair_stop_sales(orders: Sequence[StopOrder], cycle_s: float) -> list[StopSale]:
    """Group stop orders into stop sales, cycle by cycle. An order that filled ends its chain; an order that did not fill leaves the chain
    open for a later cycle's order. A cancelled stop order carries no contract, so the PRICE PAID in its detail text is the key that tells
    two lots apart (:func:`_continue`); only when it is absent does the pairing fall back to cycle order, and the sale says so (``guessed``).

    **A cycle's orders are paired against the chains of EARLIER cycles** (the first build let an order join a chain that another order had
    just opened in the same cycle, so the result depended on the order of two events in the ledger). The one exception is an order with a
    price paid that meets another order with the same price paid in its own cycle: that is a retry of the lot inside the cycle (the engine
    sends one when the first order is declined at its deadline), joined to the first, and flagged as a guess when another lot's order is
    in the cycle too. Orders with no price paid never join a chain opened in their own cycle."""
    ordered = sorted({o.order_id: o for o in orders}.values(), key=lambda o: (o.at, o.event_id, o.order_id))
    same = SAME_CYCLE_FRACTION * cycle_s
    sales: list[StopSale] = []
    open_chains: list[_Chain] = []
    i = 0
    while i < len(ordered):
        cluster = [ordered[i]]
        while i + len(cluster) < len(ordered) and (ordered[i + len(cluster)].at - cluster[0].at).total_seconds() <= same:
            cluster.append(ordered[i + len(cluster)])
        i += len(cluster)
        now = cluster[0].at
        free: list[_Chain] = []
        for chain in open_chains:
            if (now - chain.orders[-1].at).total_seconds() > chain.link_s(cycle_s):
                sales.append(_sale(chain, cycle_s))
            else:
                free.append(chain)
        touched: list[_Chain] = []
        this_cycle: dict[float, _Chain] = {}
        for order in [o for o in cluster if o.paid is not None] + [o for o in cluster if o.paid is None]:
            chain: _Chain | None = None
            guessed = False
            if order.paid is not None and order.paid in this_cycle:
                chain, guessed = this_cycle[order.paid], True
            else:
                chain, guessed = _continue(order, free, len(cluster))
                if chain is not None:
                    free.remove(chain)
            if chain is None:
                chain = _Chain()
            chain.add(order, guessed)
            if order.event == "filled":
                touched = [c for c in touched if c is not chain]
                if order.paid is not None:
                    this_cycle.pop(order.paid, None)
                sales.append(_sale(chain, cycle_s))
            else:
                if all(c is not chain for c in touched):
                    touched.append(chain)
                if order.paid is not None:
                    this_cycle[order.paid] = chain
        open_chains = sorted([*free, *touched], key=lambda c: (c.orders[0].at, c.orders[0].event_id))
    sales.extend(_sale(chain, cycle_s) for chain in open_chains)
    return sorted(sales, key=lambda s: (s.first.at, s.first.event_id))


def _ticks_under(order: StopOrder) -> float | None:
    """How many ticks under the decision bid the stop sold (positive) or over it (negative); ``None`` when a price is unknown."""
    if order.printed_bid is None or order.fill_price is None or order.fill_price <= 0:
        return None
    return round((order.printed_bid - order.fill_price) / tick_size(order.fill_price), 6)


def _ticks_text(ticks: float) -> str:
    shown = int(ticks) if float(ticks).is_integer() else round(ticks, 1)
    return f"{shown} {'tick' if shown == 1 else 'ticks'}"


def _late_words(late: int) -> str:
    return f"{late} {'cycle' if late == 1 else 'cycles'} late"


def _late_summary(late: Sequence[int | None]) -> str:
    """``1 filled 1 cycle late, 2 filled 2 cycles late`` for a list of cycle counts."""
    counts = Counter(v for v in late if v is not None)
    return ", ".join(f"{counts[v]} filled {_late_words(v)}" for v in sorted(counts))


def judge_stop_sales(orders: Sequence[StopOrder], *, day: dt.date, cycle_seconds: float = DEFAULT_CYCLE_S) -> InvariantResult:
    """INV-03 for the stop orders of ``day``. Pure: the orders are given."""
    sales = pair_stop_sales(orders, cycle_seconds)
    covers = "Covers stops that were sent: a stop that was never sent (no fresh bid) is INV-01's."
    if not sales:
        return _result("INV-03", STATUS_NO_CASES, 0, 0,
                       [f"INV-03 no cases: no stop sale (reason {STOP_REASON}) was sent on this day. {covers}"], "INV-03 no cases",
                       max_cycles_late=None)
    late_by = [s.cycles_late for s in sales if s.cycles_late is not None]
    unfilled = [s for s in sales if s.filled is None]
    over = [s for s in sales if s.cycles_late is not None and s.cycles_late > STOP_LATE_LIMIT_CYCLES]
    late = [s for s in sales if s.cycles_late is not None and 0 < s.cycles_late <= STOP_LATE_LIMIT_CYCLES]
    seconds = [(s.filled.fill_at - s.filled.at).total_seconds() for s in sales if s.filled is not None and s.filled.fill_at is not None]
    no_row = [s for s in sales if s.filled is not None and s.filled.fill_at is None]
    ticks = sorted((t for s in sales if s.filled is not None and (t := _ticks_under(s.filled)) is not None and t > 0), reverse=True)
    n = len(sales)
    broken = len(over) + len(unfilled)
    detail = dict(stops=n, own_cycle=sum(1 for s in sales if s.cycles_late == 0), late=len(late), over=len(over), unfilled=len(unfilled),
                  max_cycles_late=max(late_by) if late_by else None, under_bid_ticks=ticks, no_fill_row=len(no_row),
                  guessed=any(s.guessed for s in sales))
    info = ""
    if seconds:
        info = (f" (cycle clock to fill stamp {min(seconds):.1f} to {max(seconds):.1f} s, information only: the fill stamp is the "
                "vendor's clock, and on a day the host clock ran fast it can be earlier than the cycle clock)")
    under = f"; {len(ticks)} sold under the decision bid ({', '.join(_ticks_text(t) for t in ticks)})" if ticks else ""
    norow = f" {_count(len(no_row), 'filled order')} had no fill row (price and ticks unknown)." if no_row else ""
    pairing = (" The orders were paired by cycle order where the price paid could not tell the lots apart (a cancelled stop order names "
               "no contract, so two lots stopped in one window may be mixed).") if detail["guessed"] else ""

    def sale_line(sale: StopSale) -> str:
        first, filled = sale.first, sale.filled
        lot = filled.occ_symbol if filled is not None and filled.occ_symbol else "a lot"
        ends = ", ".join(o.event for o in sale.orders)
        if filled is None:
            return (f"  - {lot}: verdict {_et(first.at)} ET, never filled ({_count(len(sale.orders), 'order')}: {ends}); what became of the "
                    "lot afterwards is not read here.")
        sold = ""
        t = _ticks_under(filled)
        if filled.fill_price is not None and filled.printed_bid is not None:
            sold = f"; sold at {filled.fill_price:.2f} against the decision bid {filled.printed_bid:.2f}"
            if t is not None and t > 0:
                sold += f" ({_ticks_text(t)} under)"
        return (f"  - {lot}: verdict {_et(first.at)} ET, filled {_et(filled.at)} ET, {_late_words(sale.cycles_late or 0)}, "
                f"{_count(len(sale.orders), 'order')} ({ends}){sold}.")

    if broken:
        parts = []
        if over:
            parts.append(f"{len(over)} filled more than {STOP_LATE_LIMIT_CYCLES} cycles after the verdict ("
                         + ", ".join(_late_words(s.cycles_late or 0) for s in over) + ")")
        if unfilled:
            parts.append(f"{len(unfilled)} never filled")
        lines = [f"INV-03 BROKEN: {broken} of {_count(n, 'stop sale')} broke the invariant of {STOP_LATE_LIMIT_CYCLES} cycles ("
                 + "; ".join(parts) + "). The stop line was crossed and the order did not fill in time; box #30 names this as the trigger to make the stop "
                 f"must-fill. An exposure, not a measured loss.{info}{under}.{norow}{pairing} {covers}"]
        lines += [sale_line(s) for s in sales if s in over or s in unfilled or s in late]
        return _result("INV-03", STATUS_BROKEN, n, broken, lines, f"INV-03 BROKEN ({broken} of {n})", **detail)
    if late:
        own = detail["own_cycle"]
        lines = [f"INV-03 WARN: {_count(n, 'stop sale')}: {own} filled in {'its' if own == 1 else 'their'} own cycle, "
                 f"{_late_summary([s.cycles_late for s in late])} (late is inside the invariant of {STOP_LATE_LIMIT_CYCLES} cycles; box #30 "
                 f"treats a stop that fails to fill inside its cycle as the trigger for a must-fill stop){info}{under}.{norow}{pairing} {covers}"]
        lines += [sale_line(s) for s in late]
        return _result("INV-03", STATUS_WARN, n, 0, lines, f"INV-03 WARN ({len(late)} late)", **detail)
    who = "filled in its own cycle" if n == 1 else "all filled in their own cycle"
    line = f"INV-03 held: {_count(n, 'stop sale')}, {who}{info}{under}.{norow}{pairing} {covers}"
    return _result("INV-03", STATUS_HELD, n, 0, [line], "INV-03 held", **detail)


# --------------------------------------------------------------------------------------------------------------------- INV-04
def load_entry_orders_raw(conn: sqlite3.Connection, day: dt.date) -> EntryOrders:
    """The ``long_term`` ENTRY orders of the Eastern ``day`` on the Webull paper venue, with their ``meta.long_term`` exactly as written
    (``eod_review.load_entry_orders`` reads four keys and cannot tell an absent key from a null one). The same orders as that reader: an
    exit order, another strategy's order, a simulator order and another day's order are left out; a cancelled entry order counts; one
    entry for each ORDER, its end the last event it has and its payload the latest event that carries ``meta.long_term``. An order that is
    not an exit and carries no strategy tag is counted in ``untagged``. Raises ``sqlite3.Error``."""
    lo, hi = _order_window(day)
    rows = conn.execute("SELECT order_id, event_type, payload_json, occurred_at, venue FROM order_events "
                        "WHERE recorded_at >= ? AND recorded_at < ? ORDER BY event_id", (lo, hi)).fetchall()
    last_event: dict[str, str] = {}
    first_at: dict[str, dt.datetime | None] = {}
    tagged: dict[str, Mapping[str, Any] | None] = {}
    untagged: set[str] = set()
    for row in rows:
        if row["venue"] != "webull":
            continue
        order_id = str(row["order_id"])
        last_event[order_id] = str(row["event_type"])
        first_at.setdefault(order_id, _aware(row["occurred_at"]))
        try:
            payload = json.loads(row["payload_json"]) or {}
        except (TypeError, ValueError):
            continue
        meta = payload.get("meta") if isinstance(payload, dict) else None
        if not isinstance(meta, dict) or meta.get("exit"):
            continue
        if meta.get("strategy") == "long_term":
            detail = meta.get("long_term")
            tagged[order_id] = detail if isinstance(detail, dict) else tagged.get(order_id)
        elif not meta.get("strategy"):
            untagged.add(order_id)

    def on_day(order_id: str) -> bool:
        at = first_at.get(order_id)
        return at is not None and at.astimezone(ET).date() == day

    orders = [EntryOrder(order_id, first_at[order_id], last_event[order_id], detail)  # type: ignore[arg-type]
              for order_id, detail in tagged.items() if on_day(order_id)]
    loose = sum(1 for order_id in untagged - set(tagged) if on_day(order_id))
    return EntryOrders(tuple(sorted(orders, key=lambda o: (o.at, o.order_id))), loose)


def _stamp_problem(long_term: Mapping[str, Any]) -> tuple[str | None, bool]:
    """``(problem, unknown)`` for the quote stamp: a key that is absent or not a stamp is a problem; a key that is present and null is
    UNKNOWN (a carried warm row whose arrival is not known)."""
    if "quote_stamp" not in long_term:
        return "quote_stamp is absent", False
    value = long_term["quote_stamp"]
    if value is None:
        return None, True
    if not isinstance(value, str):
        return f"quote_stamp is not text ({type(value).__name__})", False
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return f"quote_stamp is not a stamp ({_clip(value, 40)!r})", False
    if parsed.tzinfo is None:
        return f"quote_stamp has no time zone ({_clip(value, 40)!r})", False
    return None, False


def _record_problems(record: object) -> tuple[list[str], list[str]]:
    """``(problems, unread groups)`` of an entry record: a record that is not a table, a top-level fault, a version other than 1, a
    missing group, a group (or a sub-reading of ``readings``) that holds a fault. A group that holds only a reason is unread."""
    if not isinstance(record, Mapping):
        return [f"entry_record is not a table ({type(record).__name__})"], []
    if "fault" in record:
        return [f"entry_record holds a fault ({_clip(record['fault'])})"], []
    problems: list[str] = []
    unread: list[str] = []
    version = record.get("v")
    if isinstance(version, bool) or version != 1:
        problems.append(f"entry_record version {version!r} (expected 1)")
    for group in RECORD_GROUPS:
        value = record.get(group)
        if not isinstance(value, Mapping):
            problems.append(f"entry_record group {group} is missing")
        elif "fault" in value:
            problems.append(f"entry_record group {group} holds a fault ({_clip(value['fault'])})")
        elif set(value) == {"why"}:
            unread.append(group)
        elif group == "readings":
            for name, sub in value.items():
                if isinstance(sub, Mapping) and "fault" in sub:
                    problems.append(f"entry_record group readings.{name} holds a fault ({_clip(sub['fault'])})")
                elif isinstance(sub, Mapping) and set(sub) == {"why"} and f"readings.{name}" not in UNREAD_BY_DESIGN:
                    unread.append(f"readings.{name}")
    return problems, unread


def _open_of(record: object) -> float | None:
    tape = record.get("tape") if isinstance(record, Mapping) else None
    value = _number(tape.get("open_px")) if isinstance(tape, Mapping) else None
    return value if value is not None and value > 0 else None


def judge_entry_orders(entries: EntryOrders, *, day: dt.date, settings: Mapping[str, Any] | None = None) -> InvariantResult:
    """INV-04 for the entry orders of ``day``. Pure: the orders are given. A field is required of an order only from its own live-from
    instant (:data:`LIVE_FROM`); the entry record and the open are not checked while the switch ``long_term_entry_record_enabled`` is off."""
    record_on = (settings or {}).get(ENTRY_RECORD_SWITCH) is not False
    orders = sorted(entries.orders, key=lambda o: o.at)
    left = entries.untagged
    left_short = f"{_count(left, 'order')} with no strategy tag" if left else ""
    tag = f" {left_short} {'was' if left == 1 else 'were'} left out." if left else ""

    def short_of(word: str, *own: str) -> str:
        """``INV-04 WARN (1 unknown stamp, 2 orders with no strategy tag)``: what was left out is in the summary line the command prints."""
        parts = [p for p in (*own, left_short) if p]
        return f"INV-04 {word}" + (f" ({', '.join(parts)})" if parts else "")

    if not orders:
        if left:
            return _result("INV-04", STATUS_NOT_CHECKED, None, None,
                           [f"INV-04 not checked: no tagged long_term entry order was recorded on this day, and {left_short} "
                            f"{'was' if left == 1 else 'were'} left out, so nothing was judged."],
                           short_of("not checked"), unknown_stamps=0, left_out=left)
        return _result("INV-04", STATUS_NO_CASES, 0, 0, ["INV-04 no cases: no long_term entry order was recorded on this day."],
                       "INV-04 no cases", unknown_stamps=0, left_out=left)
    required_n = dict.fromkeys(("why", "quote_stamp", "entry_record", "open"), 0)
    passed_n = dict(required_n)
    broken: list[tuple[EntryOrder, list[str]]] = []
    unknown = 0
    opens: set[float] = set()
    unread: set[str] = set()
    for order in orders:
        detail: Mapping[str, Any] = order.long_term if isinstance(order.long_term, Mapping) else {}
        problems: list[str] = []
        live = {name: order.at >= LIVE_FROM[name] for name in LIVE_FROM}
        if live["why"]:
            required_n["why"] += 1
            why = detail.get("why")
            if "why" not in detail:
                problems.append("why is absent")
            elif not isinstance(why, str):
                problems.append(f"why is not text ({type(why).__name__})")
            elif not why.strip():
                problems.append("why is empty")
            else:
                passed_n["why"] += 1
        if live["quote_stamp"]:
            required_n["quote_stamp"] += 1
            problem, is_unknown = _stamp_problem(detail)
            if problem:
                problems.append(problem)
            elif is_unknown:
                unknown += 1
            else:
                passed_n["quote_stamp"] += 1
        if live["entry_record"] and record_on:
            required_n["entry_record"] += 1
            required_n["open"] += 1
            if "entry_record" not in detail:
                problems.append("entry_record is absent (the key is not on the order)")
            else:
                record = detail["entry_record"]
                found, unread_groups = _record_problems(record)
                problems.extend(found)
                unread.update(unread_groups)
                if not found:
                    passed_n["entry_record"] += 1
                open_px = _open_of(record)
                if open_px is None:
                    problems.append("open is missing (tape.open_px is not a positive number)")
                else:
                    passed_n["open"] += 1
                    opens.add(open_px)
        if problems:
            broken.append((order, problems))
    n = len(orders)
    if not any(required_n.values()):
        when = "; ".join(f"{name} from {LIVE_FROM[name]:%d %b %Y %H:%M} ET" for name in LIVE_FROM)
        return _result("INV-04", STATUS_NOT_CHECKED, None, None,
                       [f"INV-04 not checked: none of the fields of an entry order existed yet for the {_count(n, 'order')} of this "
                        f"day ({when}).{tag}"], short_of("not checked"), left_out=left)
    switch_note = ("" if record_on else " (entry record: switch off, not checked; long_term_entry_record_enabled is false, so the open "
                                        "is not checked either)")
    unread_note = f" {_count(len(unread), 'group')} unread ({', '.join(sorted(unread))})." if unread else ""
    stamp_note = f" {_count(unknown, 'unknown stamp')}."
    detail_out = dict(orders=n, required=required_n, passed=passed_n, unknown_stamps=unknown, left_out=entries.untagged,
                      opens=sorted(opens), unread=sorted(unread), record_switch_on=record_on)
    if broken:
        fields = sorted({p.split(" ")[0] for _o, ps in broken for p in ps})
        lines = [f"INV-04 BROKEN: {len(broken)} of {_count(n, 'entry order')} lack a field that existed when the order was sent "
                 f"({', '.join(fields)}). The order was still sent in every case: the check records, it stops nothing."
                 f"{stamp_note}{unread_note}{switch_note}{tag}"]
        for order, problems in broken:
            lines.append(f"  - {_et(order.at)} ET ({order.event}): {'; '.join(problems)}.")
        return _result("INV-04", STATUS_BROKEN, n, len(broken), lines, short_of("BROKEN", f"{len(broken)} of {n}"), **detail_out)
    open_text = "/".join(f"{v:g}" for v in sorted(opens))
    everything = required_n["why"] == n and required_n["quote_stamp"] == n and (not record_on or required_n["entry_record"] == n)
    if everything:
        what = "why, quote stamp" if not record_on else f"why, entry record, quote stamp and open {open_text}"
        body = f"{n} of {n} entry orders carry {what} (open source: {OPEN_SOURCE_TEXT}, a constant: it is not a stored field)."
    else:
        shown = [f"{label} {passed_n[key]} of {required_n[key]}" for label, key in
                 (("why", "why"), ("quote stamp", "quote_stamp"), ("entry record", "entry_record"), ("open", "open")) if required_n[key]]
        body = (f"{n} of {n} entry orders carry the fields that existed when they were sent ({', '.join(shown)}); a field that was not "
                "live yet is never read as a failure (" + ", ".join(f"{k} from {v:%d %b %Y %H:%M} ET" for k, v in LIVE_FROM.items()) + ").")
    if unknown:
        line = (f"INV-04 WARN: {body} {_count(unknown, 'unknown stamp')}: the key is on the order and its value is null (a carried warm "
                f"row whose arrival is not known), counted apart, not a failure.{unread_note}{switch_note}{tag}")
        return _result("INV-04", STATUS_WARN, n, 0, [line], short_of("WARN", _count(unknown, "unknown stamp")), **detail_out)
    if left:
        return _result("INV-04", STATUS_WARN, n, 0, [f"INV-04 WARN: {body}{stamp_note}{unread_note}{switch_note}{tag} The day is not fully "
                                                      "read: an order with no strategy tag is not judged."],
                       short_of("WARN"), **detail_out)
    return _result("INV-04", STATUS_HELD, n, 0, [f"INV-04 held: {body}{stamp_note}{unread_note}{switch_note}"], "INV-04 held",
                   **detail_out)


# ------------------------------------------------------------------------------------------------------------ entry points
def _guarded(code: str, build: Callable[[], InvariantResult]) -> InvariantResult:
    """One invariant's result; a table that cannot be read or a fault while it is built is "not checked", never "held", and never
    stops the other invariants."""
    try:
        return build()
    except sqlite3.Error as exc:
        return _not_checked(code, f"the ledger could not be read ({type(exc).__name__}: {_clip(exc, 70)})")
    except Exception as exc:
        return _not_checked(code, f"it could not be built ({type(exc).__name__})")


def day_results(conn: sqlite3.Connection, day: dt.date, settings: Mapping[str, Any] | None = None, *,
                scope_start: dt.date | None = INV01_SCOPE_START) -> list[InvariantResult]:
    """The three invariants for the Eastern ``day``, in the order INV-01, INV-03, INV-04. Reads through ``conn`` only. Each is guarded
    alone: one that fails is "not checked" and the others are still judged. ``scope_start`` is INV-01's first day (``None`` lifts it)."""
    cycle_s = cycle_seconds_of(settings)

    def held() -> InvariantResult:
        before_scope = scope_start is not None and day < scope_start
        rows = er.HeldLotCycles(day) if before_scope else er.load_held_lot_cycles(conn, day)
        return judge_held_lot_bids(rows, cycle_seconds=cycle_s, scope_start=scope_start)

    return [_guarded("INV-01", held),
            _guarded("INV-03", lambda: judge_stop_sales(load_stop_orders(conn, day), day=day, cycle_seconds=cycle_s)),
            _guarded("INV-04", lambda: judge_entry_orders(load_entry_orders_raw(conn, day), day=day, settings=settings))]


def render_lines(results: Sequence[InvariantResult]) -> list[str]:
    """The lines of the section, in order."""
    return [line for result in results for line in result.lines]


def summary_line(results: Sequence[InvariantResult]) -> str:
    """The one line the command prints: ``invariants: INV-01 held, INV-03 held, INV-04 held``."""
    return "invariants: " + (", ".join(r.short for r in results) if results else "none")


def unbuilt_results(exc: BaseException) -> list[InvariantResult]:
    """The three results that stand for the section when it could not be built at all (the command uses them)."""
    return [_not_checked(code, f"the section could not be built ({type(exc).__name__})") for code in ("INV-01", "INV-03", "INV-04")]
