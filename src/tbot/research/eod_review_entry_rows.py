"""The end-of-day review's lines for plan rows 16 to 19 and the expiry label (L3-6, 21 Nov 2026).

The operator's plan rows: 16 (price a ``long_term`` entry off a fresh read, and re-send once after a
cancel), 17 (rules before the pick, measured in shadow first), 18 (no lot on the opposite side while
one is held) and 19 (the held read goes through a pause that is only timeouts). Each names a pass line
in the 19 Nov review (``docs/rules-daily/2026-11-19/A-long-term.md`` section 6). **These lines report the
facts for those pass lines. They judge nothing and set nothing.** A day is one observation; the lines say
"insufficient" where a floor is not met and "unknown" where a source is missing, never zero.

**This module only reads values it is given.** It opens no ledger, no file and no socket, names no
table and writes nothing. The review (``tbot.research.eod_review``) loads the orders, the prediction rows,
the round trips, the ``long_term_gate_first`` rows, the option-book rows and the bot's log lines, and
passes them here. That is on purpose: the reader guard of the long-term prediction table (wave 2, L-1) pins every module that
names the long-term prediction table, and a second reader would need its own review; a module that is
handed the rows reads nothing.

**It is the one reader of the DATA-7 expiry label** (``tbot.market_calendar.is_monthly_opex`` and its three
siblings, record only). The reviewed reader list is ``tests/test_the_expiry_tag_cannot_reach_the_live_desk.py``.
The label is a function of the date, stores nothing and decides nothing. Any rule that refuses, sizes or exits
differently on an expiry day, or that avoids monthly contracts, needs the operator's word and its own
CLAUDE.md entry.

Not claimed: any edge. A hindsight grade is a read of the recorded book after the fact, not a trade.
"""
from __future__ import annotations

import datetime as dt
import itertools
import math
import re
import statistics
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.data.chain import parse_occ_symbol
from tbot.market_calendar import ET

__all__ = [
    "ENTRY_CANCELLED", "ENTRY_FILLED", "HELD_READ_FORMAT", "PAUSE_FORMAT", "BookRow", "Lot",
    "entry_order_lines", "entry_rows", "expiry_label_lines", "first_allowed_picks",
    "gate_first_lines", "held_read_lines", "lots_from_trips", "one_side_lines",
]

ENTRY_FILLED = frozenset({"filled", "partially_filled"})
ENTRY_CANCELLED = frozenset({"cancelled", "expired"})
"""The ledger's words for an entry order's end. A copy of the review's own pair (a test holds them equal);
this module may not import the review (the review imports this module)."""

MIN_ORDERS_FOR_PASS_LINE = 20
"""The 19 Nov review's pass line for the hot band is read over this many orders or more (A-long-term.md,
section 6: "Hot-band fill share above 70% over 20 or more orders")."""

HELD_READ_FORMAT = "held read (%s): %d lot(s) short of a fresh quote, %d request(s), %s ms, %d"
"""The engine's own sentence (``Engine`` held-read stage, ``log.info``), cut before its last two parts. The
review reads the bot's log, so it reads this sentence. ``tests/test_eod_review_entry_rows.py`` fails when the
engine stops writing it."""
PAUSE_FORMAT = "webull quotes: %s against %s; not asking again for %.0fs"
"""The reader's breaker sentence (``WebullQuotes._record_failure``). A pure run of timeouts reads
``N consecutive timeouts`` in the first slot (the quotes reader's own module); another cause names itself there."""

_LOG_STAMP = r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ET +"
_HELD_RE = re.compile(
    _LOG_STAMP + r"INFO +held read \((\w+)\): (\d+) lot\(s\) short of a fresh quote, (\d+) request\(s\), "
    r"(\S+) ms, (\d+) usable(?:; skipped: (.*))?$")
_PAUSE_RE = re.compile(
    _LOG_STAMP + r"WARNING +webull quotes: (\d+) consecutive timeouts against (\S+); "
    r"not asking again for (\d+)s")


@dataclass(frozen=True, slots=True)
class Lot:
    """One real ``long_term`` lot: its contract, its side and when it was held. ``closed_at`` is ``None``
    for a lot still open. ``right`` is ``"C"`` or ``"P"``, or ``"?"`` when the contract could not be read."""

    occ: str
    right: str
    opened_at: dt.datetime
    closed_at: dt.datetime | None


@dataclass(frozen=True, slots=True)
class BookRow:
    """One recorded option-book row for a contract. ``carried`` is True for a warm-cache copy, False for a
    row answered in that read and ``None`` when the source never said (an older file): unknown, not "fresh"."""

    occ: str
    at: dt.datetime
    bid: float | None
    carried: bool | None


def _signed(value: float, places: int = 0) -> str:
    """``+$150`` or ``-$0.15``: a signed dollar figure."""
    return f"{'+' if value >= 0 else '-'}${abs(value):,.{places}f}"


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _right_of(occ: str) -> str:
    try:
        return parse_occ_symbol(occ)[2]
    except (ValueError, TypeError, IndexError, KeyError):
        return "?"


def lots_from_trips(trips: Sequence[Any] | None) -> list[Lot] | None:
    """The review's round trips (``occ_symbol``, ``opened_at``, ``closed_at``) as :class:`Lot` values.
    ``None`` in, ``None`` out: a ledger that could not be read is not an empty list. The caller passes the
    ``long_term`` trips only."""
    if trips is None:
        return None
    return [Lot(occ=t.occ_symbol, right=_right_of(t.occ_symbol), opened_at=t.opened_at,
                closed_at=getattr(t, "closed_at", None)) for t in trips]


def first_allowed_picks(rows: Iterable[Any]) -> list[dict[str, Any]]:
    """For each contract, the first cycle at which the risk rules allowed it as the top candidate:
    ``[{"occ", "cycle_at"}]`` from the ``long_term`` prediction rows (rank 1 and ``risk_allowed``)."""
    first: dict[str, dt.datetime] = {}
    for row in rows:
        if row.rank != 1 or not row.risk_allowed:
            continue
        have = first.get(row.occ_symbol)
        if have is None or row.cycle_at < have:
            first[row.occ_symbol] = row.cycle_at
    return [{"occ": occ, "cycle_at": at} for occ, at in sorted(first.items(), key=lambda kv: kv[1])]


# ------------------------------------------------------------------------------------------- (a) row 16
def _tally(group: Sequence[Mapping[str, Any]]) -> tuple[int, int, int, int]:
    filled = sum(1 for o in group if o["event"] in ENTRY_FILLED)
    cancelled = sum(1 for o in group if o["event"] in ENTRY_CANCELLED)
    rejected = sum(1 for o in group if o["event"] == "rejected")
    return len(group), filled, cancelled, rejected


def _per_fill(filled: int, cancelled: int) -> str:
    if filled:
        return f"{cancelled / filled:.1f} cancels a fill"
    return "no fill" if cancelled else "no cancel"


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def entry_order_lines(orders: Sequence[Mapping[str, Any]] | None,
                      picks: Sequence[Mapping[str, Any]] | None) -> list[str]:
    """Entry orders, fills and cancels by band, per decision, the fresh read, and the minutes from the first
    allowed pick to the fill (row 16). ``orders`` are the review's entry orders (``event``, ``at``,
    ``book_tier``, ``entry_read``, optional ``occ``); ``picks`` come from :func:`first_allowed_picks`."""
    head = "Entry orders (long_term)"
    if orders is None:
        return [f"{head}: the order events could not be read, so no entry-order figure is shown."]
    orders = list(orders)
    if not orders:
        return [f"{head}: no long_term entry order on this day."]
    n, filled, cancelled, rejected = _tally(orders)
    out = [f"{head}: {_plural(n, 'order')}, {filled} filled, {cancelled} cancelled, {rejected} rejected "
           f"({_per_fill(filled, cancelled)})."]
    by_band: dict[str, list[Mapping[str, Any]]] = {}
    for order in orders:
        tier = order.get("book_tier")
        by_band.setdefault(tier if tier in ("hot", "warm") else "unknown", []).append(order)
    parts = []
    for name in ("hot", "warm", "unknown"):
        if name in by_band:
            bn, bf, bc, _br = _tally(by_band[name])
            label = name if name != "unknown" else "band unknown"
            parts.append(f"{label}: {_plural(bn, 'order')}, {bf} filled, {bc} cancelled "
                         f"({_per_fill(bf, bc)})")
    out.append("  - By band: " + "; ".join(parts) + ".")

    reads = [o for o in orders if isinstance(o.get("entry_read"), Mapping)]
    attempts = [o for o in reads if o["entry_read"].get("attempt") in (1, 2)]
    if attempts:
        decisions: dict[str, list[Mapping[str, Any]]] = {}
        for order in attempts:
            read = order["entry_read"]
            key = read.get("first_order_id") if read.get("attempt") == 2 and read.get("first_order_id") \
                else order["order_id"]
            decisions.setdefault(str(key), []).append(order)
        done = sum(1 for group in decisions.values() if any(o["event"] in ENTRY_FILLED for o in group))
        out.append(f"  - Per decision (an order and its re-send count once): {_plural(len(decisions), 'decision')}, "
                   f"{done} filled, {len(decisions) - done} never filled.")
    else:
        out.append("  - Per decision: not available (no order carries meta.long_term.entry_read.attempt: "
                   "needs M3-4's re-send record). Per order, a cancel then a fill is 1.0 cancels a fill.")

    if not reads:
        out.append("  - Fresh read of the picked contract: no order carries entry_read (written only by a build "
                   "with the fresh-quote entry): unknown, not zero.")
    else:
        asked = [o for o in reads if o["entry_read"].get("asked") is True]
        usable = [o for o in asked if o["entry_read"].get("usable") is True]
        gaps = []
        for o in usable:
            fresh, book = _num(o["entry_read"].get("fresh_ask")), _num(o["entry_read"].get("book_ask"))
            if fresh is not None and book is not None:
                gaps.append(fresh - book)
        line = (f"  - Fresh read of the picked contract (entry_read): asked on {len(asked)} of {len(orders)} "
                f"orders, usable on {len(usable)} of {len(asked)}")
        if gaps:
            line += (f"; median fresh ask minus book ask {_signed(statistics.median(gaps), 2)} "
                     f"on {_plural(len(gaps), 'order')}")
        out.append(line + ".")
        why = Counter(str(o["entry_read"].get("why") or "no reason given") for o in asked
                      if o["entry_read"].get("usable") is not True)
        if why:
            out.append("  - Reads that gave nothing usable: " + "; ".join(
                f"{text} ({count})" for text, count in why.most_common(4)) + ".")

    out.append(_pick_to_fill_line(orders, picks))
    out.append(_pass_line(orders, by_band, filled, cancelled))
    return out


def _pick_to_fill_line(orders: Sequence[Mapping[str, Any]], picks: Sequence[Mapping[str, Any]] | None) -> str:
    head = "  - Minutes from the first allowed pick to the fill"
    fills = [o for o in orders if o["event"] in ENTRY_FILLED]
    if not fills:
        return f"{head}: no fill on this day."
    if picks is None or not any(o.get("occ") for o in fills):
        return (f"{head}: not available (the order rows carry no contract, or the prediction rows were not "
                "read), so no pick can be matched to a fill.")
    first = {p["occ"]: p["cycle_at"] for p in picks}
    minutes, unknown = [], 0
    for order in fills:
        pick = first.get(order.get("occ"))
        if pick is None:
            unknown += 1
            continue
        minutes.append((order["at"] - pick).total_seconds() / 60.0)
    if not minutes:
        return f"{head}: unknown for {unknown} filled (no allowed pick for the contract)."
    tail = f"; unknown for {unknown} filled" if unknown else ""
    return (f"{head}: median {statistics.median(minutes):.1f} on {_plural(len(minutes), 'filled order')} "
            f"(min {min(minutes):.1f}, max {max(minutes):.1f}){tail}.")


def _pass_line(orders: Sequence[Mapping[str, Any]], by_band: Mapping[str, Sequence[Mapping[str, Any]]],
               filled: int, cancelled: int) -> str:
    hot = by_band.get("hot", [])
    hot_share = (sum(1 for o in hot if o["event"] in ENTRY_FILLED) / len(hot)) if hot else None
    ratio = f"{cancelled / filled:.1f}" if filled else ("no fill" if cancelled else "no cancel")
    share = "no hot-band order" if hot_share is None else (
        f"hot-band fill share {hot_share:.0%} of {_plural(len(hot), 'order')}")
    text = ("  - Pass line of the 19 Nov review (a reading, not a proof): cancels per fill under 1 and hot-band "
            f"fill share over 70% on {MIN_ORDERS_FOR_PASS_LINE} or more orders. Today: cancels per fill {ratio}; {share}")
    if len(hot) < MIN_ORDERS_FOR_PASS_LINE:
        text += f" (under {MIN_ORDERS_FOR_PASS_LINE} orders: insufficient)"
    return text + "."


# ------------------------------------------------------------------------------------------- (b) row 18
def one_side_lines(rows: Sequence[Any] | None, lots: Sequence[Lot] | None) -> list[str]:
    """Direction flips and lots on both sides at once (row 18). ``rows`` are the day's ``long_term``
    prediction rows already loaded by the review (rank 1 is the cycle's top candidate); ``lots`` the day's real
    ``long_term`` lots, or ``None`` when the ledger could not be read."""
    head = "Direction and sides (long_term)"
    tops: dict[dt.datetime, str] = {}
    for row in rows or ():
        if row.rank == 1:
            tops.setdefault(row.cycle_at, row.right)
    cycles = sorted(tops)
    flips = [at for prev, at in itertools.pairwise(cycles) if tops[prev] != tops[at]]
    out: list[str] = []
    if rows is None:
        out.append(f"{head}: the prediction rows could not be read, so no direction figure is shown.")
    elif not cycles:
        out.append(f"{head}: no recorded cycle with a candidate.")
    else:
        line = f"{head}: {_plural(len(cycles), 'recorded cycle')} with a candidate; the top candidate changed side " \
               f"{len(flips)} time{'' if len(flips) == 1 else 's'}"
        if lots is not None:
            held = sum(1 for at in flips
                       if any(lot.opened_at <= at and (lot.closed_at is None or at < lot.closed_at) for lot in lots))
            line += f", {held} of them while a long_term lot was open"
        out.append(line + ".")
        out.append("  - Note: a cycle with no candidate writes no row, so a flip across a gap is not seen; a flip "
                   "count is a lower bound.")
    if lots is None:
        out.append("  - Lots on both sides at once: the lots could not be read (the round trips were not read), so no "
                   "pair count is shown.")
    else:
        pairs = []
        for i, a in enumerate(lots):
            for b in lots[i + 1:]:
                if "?" in (a.right, b.right) or a.right == b.right:
                    continue
                a_end, b_end = a.closed_at, b.closed_at
                if (a_end is None or b.opened_at < a_end) and (b_end is None or a.opened_at < b_end):
                    pairs.append((a, b))
        shown = ", ".join(f"{a.occ} with {b.occ}" for a, b in pairs[:3])
        out.append(f"  - Lots on both sides at once: {_plural(len(pairs), 'opposite pair')}"
                   + (f" ({shown})" if shown else "") + ". Pass line: zero opposite pairs, from the first session "
                   "with the one-side rule (R22) live.")
    return out


# ------------------------------------------------------------------------------------------- (c) row 17
def _aware(value: object) -> dt.datetime | None:
    """An aware instant from a datetime or an ISO text, else ``None`` (a naive stamp is unknown, never a guessed
    zone: CLAUDE.md section 1)."""
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, dt.datetime) and value.tzinfo is not None:
        return value
    return None


def gate_first_lines(records: Sequence[Mapping[str, Any]] | None,
                     book: Mapping[str, Sequence[BookRow]], flatten_at: dt.datetime) -> list[str]:
    """The gate-first shadow record (row 17). ``records`` are the day's ``long_term_gate_first`` rows (one a
    cycle); ``book`` holds recorded option-book rows by contract; ``flatten_at`` is the day's flatten instant
    from the exchange calendar. **A hindsight grade, not a trade:** the alternative's ask against the last bid
    at or after the cycle that picked it and on or before the flatten, from rows that are not carried copies.
    A bid from before the pick is not hindsight (22 Nov review, S3) and is left out, counted and said."""
    head = "Gate-first picker (shadow)"
    if records is None:
        return [f"{head}: the gate-first rows could not be read, so no figure is shown."]
    records = list(records)
    if not records:
        return [f"{head}: no cycle with a recorded gate-first row on this day."]
    refused = [r for r in records if not r.get("live_allowed")]
    later = [r for r in refused if r.get("first_allowed_occ")]
    out = [f"{head}: {_plural(len(records), 'cycle')} recorded; live pick refused in {len(refused)}; a later ranked "
           f"contract was allowed in {len(later)}."]
    # One alternative per contract: its EARLIEST cycle (the input order is not the clock), whose pick instant, ask
    # and carried flag are the ones graded. A cycle whose time cannot be read sorts last and is never "earliest".
    alternatives: dict[str, tuple[dt.datetime | None, float | None, Any]] = {}
    far = dt.datetime.max.replace(tzinfo=dt.UTC)
    for rec in sorted(later, key=lambda r: _aware(r.get("cycle_at")) or far):
        alternatives.setdefault(rec["first_allowed_occ"], (
            _aware(rec.get("cycle_at")), _num(rec.get("first_allowed_ask")), rec.get("first_allowed_carried")))
    if not alternatives:
        return out
    out.append(f"  - {_plural(len(alternatives), 'distinct alternative')} (contract, day) over "
               f"{_plural(len(later), 'cycle')}. Hindsight, not a trade: the ask the shadow would have paid "
               "against the last bid from the pick to the flatten, from recorded rows that are not carried copies.")
    total, graded, carried_out, unstated, before_pick, ask_carried = 0.0, 0, 0, 0, 0, 0
    for occ, (picked_at, ask, ask_flag) in sorted(alternatives.items()):
        if ask_flag is True or ask_flag == 1:
            ask_carried += 1
        rows = [r for r in book.get(occ, ()) if r.at <= flatten_at]
        if picked_at is not None:
            before_pick += sum(1 for r in rows if r.at < picked_at)
            rows = [r for r in rows if r.at >= picked_at]
        carried_out += sum(1 for r in rows if r.carried is True)
        unstated += sum(1 for r in rows if r.carried is None)
        usable = sorted((r for r in rows if r.carried is False and r.bid is not None and r.bid > 0.0),
                        key=lambda r: r.at)
        if picked_at is None:
            out.append(f"  - {occ}: grade unknown (the cycle that picked it has no readable time, so no bid can be "
                       "called later than the pick).")
            continue
        if ask is None or not usable:
            out.append(f"  - {occ}: grade unknown (no usable recorded bid from the pick to the flatten).")
            continue
        diff = (usable[-1].bid - ask) * 100.0
        total += diff
        graded += 1
        note = " The ask was a carried copy." if ask_flag is True or ask_flag == 1 else ""
        out.append(f"  - {occ}: ask {ask:.2f}, last bid {usable[-1].bid:.2f} at "
                   f"{usable[-1].at.astimezone(ET):%H:%M} ET: {_signed(diff)} a contract (hindsight, not a trade).{note}")
    if graded:
        out.append(f"  - Graded {graded} of {len(alternatives)}: {_signed(total)} in all, one contract each "
                   "(hindsight, not a trade).")
    if carried_out or unstated:
        out.append(f"  - Book rows left out of the grade: {_plural(carried_out, 'carried row')} left out, "
                   f"{_plural(unstated, 'row')} with carried not stated (not read as fresh).")
    if before_pick:
        out.append(f"  - {_plural(before_pick, 'book row')} before the pick left out (a bid from before the "
                   "decision is not hindsight).")
    if ask_carried:
        out.append(f"  - {_plural(ask_carried, 'alternative')} priced off an ask the record marks as a carried copy "
                   "(the price may be older than the pick).")
    return out


# ------------------------------------------------------------------------------------------- (d) row 19
def held_read_lines(log_lines: Iterable[str] | None) -> list[str]:
    """Held reads sent and skipped, inside and outside a timeout pause (row 19), from the bot's own log lines of
    the day. A pause is a ``consecutive timeouts`` breaker line and the seconds it says it will not ask for. The
    log is the only record of these reads."""
    head = "Held reads (long_term lots without a fresh chain quote)"
    if log_lines is None:
        return [f"{head}: the log was not read, so no held-read figure is shown."]
    reads: list[tuple[dt.datetime, int, str | None]] = []
    pauses: list[tuple[dt.datetime, dt.datetime]] = []
    for line in log_lines:
        text = line.rstrip("\n")
        if "held read (" in text:
            match = _HELD_RE.match(text)
            if match is not None:
                reads.append((_stamp(match.group(1)), int(match.group(4)), match.group(7)))
        elif "consecutive timeouts against" in text:
            match = _PAUSE_RE.match(text)
            if match is not None and match.group(3) == "api.webull.com":
                start = _stamp(match.group(1))
                pauses.append((start, start + dt.timedelta(seconds=int(match.group(4)))))
    if not reads:
        return [f"{head}: no held read in the day's log."]

    def inside(at: dt.datetime) -> bool:
        return any(start <= at < end for start, end in pauses)

    def count(group: Sequence[tuple[dt.datetime, int, str | None]]) -> str:
        sent = sum(1 for _at, requests, _why in group if requests > 0)
        return f"{sent} sent, {len(group) - sent} skipped"

    ins = [r for r in reads if inside(r[0])]
    outs = [r for r in reads if not inside(r[0])]
    out = [f"{head}: {_plural(len(reads), 'held-read cycle')}: {count(reads)}; inside a timeout pause: "
           f"{len(ins)} ({count(ins)}); outside: {len(outs)} ({count(outs)})."]
    why = Counter(r[2] for r in reads if r[1] == 0 and r[2])
    if why:
        out.append("  - Skipped because: " + "; ".join(f"{text} ({n})" for text, n in why.most_common(4)) + ".")
    if pauses:
        out.append(f"  - {_plural(len(pauses), 'timeout pause')} in the log (the breaker line and the seconds it "
                   "named); an hour the log does not hold is unknown.")
    return out


def _stamp(text: str) -> dt.datetime:
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET)


# ------------------------------------------------------------------------------------------- (e) DATA-7
def _calendar_tags() -> Any:
    from tbot import market_calendar

    return market_calendar


def expiry_label_lines(day: dt.date, lots: Sequence[Lot] | None, tags: Any = None) -> list[str]:
    """The monthly-expiry label of ``day`` and of each lot's contract (DATA-7). Label only. ``tags`` stands in
    for ``tbot.market_calendar`` (a test hands its own); the default imports the four labels there."""
    t = tags if tags is not None else _calendar_tags()
    monthly = t.is_monthly_opex(day)
    quad = t.is_quad_witching(day)
    out = [f"Expiry tags (label only): {day:%a %d %b %Y} is {'' if monthly else 'not '}a monthly expiry day; quad "
           f"witching: {'yes' if quad else 'no'}; {t.days_to_monthly_opex(day)} days to the next monthly expiry."]
    for lot in lots or ():
        try:
            expiry = parse_occ_symbol(lot.occ)[1]
        except (ValueError, TypeError, IndexError):
            out.append(f"  - {lot.occ}: expiry unknown (the contract symbol could not be read).")
            continue
        out.append(f"  - {lot.occ} expires {expiry.isoformat()}: "
                   f"{'monthly' if t.expiry_is_monthly(expiry) else 'not a monthly'}.")
    out.append("  - Label only: n = 3 third Fridays against a floor of 30 (insufficient); no rule reads it, and any "
               "rule that uses it needs the operator's word.")
    return out


# --------------------------------------------------------------------------------------------- the whole
def _guarded(name: str, build: Callable[[], list[str]]) -> list[str]:
    """One section behind a guard: a fault is said, never raised, and the other sections still print."""
    try:
        return build()
    except Exception as exc:                      # a review section must not take the report down
        return [f"{name}: could not be built ({type(exc).__name__})."]


def entry_rows(*, day: dt.date, orders: Sequence[Mapping[str, Any]] | None,
               picks: Sequence[Mapping[str, Any]] | None, prediction_rows: Sequence[Any] | None,
               lots: Sequence[Lot] | None, gate_first: Sequence[Mapping[str, Any]] | None,
               book: Mapping[str, Sequence[BookRow]], flatten_at: dt.datetime,
               log_lines: Iterable[str] | None, tags: Any = None) -> list[str]:
    """Every section of this module, in the order the report prints them."""
    out: list[str] = []
    out += _guarded("Entry orders (long_term)", lambda: entry_order_lines(orders, picks))
    out += _guarded("Direction and sides (long_term)", lambda: one_side_lines(prediction_rows, lots))
    out += _guarded("Gate-first picker (shadow)", lambda: gate_first_lines(gate_first, book, flatten_at))
    out += _guarded("Held reads", lambda: held_read_lines(log_lines))
    out += _guarded("Expiry tags (label only)", lambda: expiry_label_lines(day, lots, tags))
    return out
