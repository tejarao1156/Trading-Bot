"""How far this machine's clock is from the venue's, bounded from the fills the ledger already holds (HOST-CLOCK-ALARM, 25 Nov 2026).

**The mistake it answers.** On Mon 23 Nov 2026 the host clock ran about 7.9 s fast (the bot's own ``sntp``, run at 17:05:50 ET). Nothing in the bot
said so: it was found from three blank post-mortems and a hand check about seven hours after the first fill, and nothing watched for it
to come back. Every quote age the bot measures is the host's clock minus the venue's stamp, so this is the one offset that matters to it.

**What it reads, and how.** Each filled order the adapter sent carries, in ``order_events.payload_json`` -> ``timing``, the HOST's send
time (``sent_at``) and the host's own rest time (``rested_s``, the send to the moment the adapter saw the order end: both host stamps, so
the offset cancels inside it). The fill row carries the VENUE's stamp (``fill.filled_at``, taken as true time). The venue fills between
the send and the moment the adapter saw the end, so for every fill::

    sent_at - filled_at  <=  host offset  <=  sent_at - filled_at + rested_s        (host minus venue)

The day's fills intersect: the largest lower edge and the smallest upper edge. A fast clock shows in the lower edge (a venue stamp BEFORE
the send is impossible on a right clock), a slow clock in the upper edge (a stamp after the order was seen to end). On the real ledger
the 8 fills of 23 Nov give [+7.06, +7.80] s (the bot's ``sntp`` said +7.9) and the 12 fills of 24 Nov, with automatic time on, give
[-0.27, +0.20] s. A lead above :data:`WARN_S` is certain, not probable, because the venue's latency only ever lowers it.

**What it says.** Two orders that agree (a lower edge above :data:`WARN_S`, or an upper edge below its negative) make ``fast`` or
``slow``, one ERROR line; one order alone is ``suspect``, a WARNING (one stamp may be another order's); stamps that disagree are a WARNING
and never an ERROR. A line is written when the state changes and at most once an hour while it stays bad, never one a cycle. A day with
no fill that carries a send time is ``unknown``: it is never drawn as ok. The reading is also served to the page and printed by the
evening review (``tbot.research.host_clock_lines``).

**An offset that changes within a day.** While the day's stamps agree, the whole day is judged and its interval served. When they contradict
each other (the clock was fixed, or went wrong, in the middle of the day; or one stamp is not its order's) the day-wide intersection is empty
for good, and a state read from it would stay ``suspect`` until the close and never say ok again. So then the state is judged on the newest
:data:`WINDOW_ORDERS` orders (orders, not fills): if those agree, the state and the interval are read from them and ``moved`` says that the
day's earlier stamps do not; if they disagree too, the state is ``suspect`` (a WARNING). An offset that changed is read again three orders
after the change, and the orders in between read ``suspect``. The evening review prints the whole day's table beside it.

**Four traps, each with a test named after it.** (1) The venue's stamps have millisecond precision; when the adapter cannot read the
venue's stamp it falls back to the cycle clock, which has microseconds, and a cycle's send time is 4 to 21 s later than the cycle's start,
so such a fill reads as a clock that many seconds fast: a stamp whose microseconds are not a multiple of 1000 is not a point. (2) The send
time and the venue's stamp are believed to describe one order only inside the band the post-mortem uses (the stamp at most 60 s before and
120 s after the send time); the numbers are the post-mortem's, under this module's own names. (3) The model sidecar compares a reply's HTTP
``Date`` header with the clock at the moment the reply ARRIVES: 60 to 91 s on 6 of 7 days, one of them a day the fills prove a right clock.
This module reads the ledger and nothing from the network. (4) On the slow side a quote's age is clamped at zero, so a slow host is not
"refused, safe": it reads a quote fresher than it is by up to the offset. The line says so; nothing here refuses anything.

**Not claimed.** That the clock is right when the alarm is quiet: an offset under about 2.5 s is not seen (the venue's latency, 0.3 to
2.3 s, comes off the lead). That the venue's stamps are true time: this measures the host against the VENDOR, which is what the quote-age
rules compare. That an offset over 60 s is read as an offset: those fills are left out as "not this order's" and counted (two such fills
and no usable one make a WARNING). That it changes any decision: it reads the ledger with SELECT statements, writes a log line and a
dict, and nothing on the trading path reads either.

Standard library and the exchange calendar's zone only. ``HOST_CLOCK_ALARM_ENABLED`` is the one switch (no settings row: a new key
would move the frozen configuration of the nightly loop); False returns before any read and before any line.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import math
import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = [
    "BUSY_LINE_AFTER",
    "CRITICAL_S",
    "CYCLE_CLOCK_STAMP",
    "DISAGREE_SLACK_S",
    "FILL_AFTER_SEND_BELIEVED_S",
    "HOST_CLOCK_ALARM_ENABLED",
    "LEAD_BELIEVED_MAX_S",
    "LOCK_WAIT_S",
    "NO_SEND_TIME",
    "NO_TIMING",
    "OUTSIDE_BAND",
    "REASON_WORDS",
    "REPEAT_EVERY_S",
    "STATES",
    "UNREADABLE_TIME",
    "WARN_S",
    "WINDOW_ORDERS",
    "ClockPoint",
    "ClockReading",
    "DayRead",
    "FillRow",
    "HostClockWatch",
    "assess",
    "describe",
    "describe_recovery",
    "fill_point",
    "interval_words",
    "read_day",
    "why_not_a_point",
]

HOST_CLOCK_ALARM_ENABLED = True
"""The one switch. False: the step returns before any read and writes no line; the page row says "off". A module constant, not a
settings row (a new ``DEFAULTS`` key moves the frozen configuration the nightly loop's rule hashes are made from). Not locked to
paper in code: the module reads the ledger and writes a log line, on every profile."""

WARN_S = 2.0
"""An offset beyond this many seconds is reported: a lower edge above it, or an upper edge below its negative. Strict (``>``)."""

CRITICAL_S = 15.0
"""At this offset or more the line adds what the exits' fresh-bid bound (:data:`FRESH_BID_LIMIT_S`) does to a held quote."""

FRESH_BID_LIMIT_S = 30.0
"""The exits' bound on a bid's age, ``trail_max_quote_age_s`` of ``tbot.risk.exits``. A copy: ``tests/test_host_clock_alarm_wiring.py``
reads both source texts and fails when they differ."""

LEAD_BELIEVED_MAX_S = 60.0
FILL_AFTER_SEND_BELIEVED_S = 120.0
"""The band inside which a send time and a venue stamp are believed to describe one order: the lead (send time minus venue stamp) may be
at most 60 s and at least minus 120 s. The numbers of the post-mortem's believed band; ``tests/test_host_clock_alarm.py`` compares the two
source texts."""

REST_BELIEVED_MAX_S = 600.0
"""A rest time above this, below zero or not a finite number is not a rest time: the fill still counts, with no upper edge."""

DISAGREE_SLACK_S = 0.5
"""The lower edge may exceed the upper by this much before the day's stamps are said to disagree (the venue's own jitter)."""

WINDOW_ORDERS = 3
"""When the day's stamps contradict each other, the state is judged on the newest this-many ORDERS (two partial fills of one order are one).
Three: two orders are the least that can agree, and a third lets one stamp that is not its order's stand out as a disagreement instead of
passing as half of an agreement. While the day's stamps agree the whole day is judged, however many orders it holds."""

REPEAT_EVERY_S = 3600.0
"""A bad state repeats its line at most this often (in cycle-clock seconds). A change of state writes at once. A failed read of the ledger
repeats its WARNING at most this often too, however many good reads come between."""

BUSY_LINE_AFTER = 5
"""A write lock that another thread holds past :data:`LOCK_WAIT_S` is "try again next cycle": a DEBUG line. After this many cycles in a row
it is a WARNING, said once and then at most once every :data:`REPEAT_EVERY_S`; a lock the page held for a moment is not news."""

LOCK_WAIT_S = 0.2
"""The most the read waits for the shared write lock (the bound the Sell lane and the entry record use for the same lock). A miss is
"try again next cycle" (:data:`BUSY_LINE_AFTER`)."""

FIRST_READ_FILLS = 400
"""The first step of a process looks at this many of the newest fills, so a restart does not forget the day (a day has about 20)."""

IN_CHUNK = 200
"""Order ids per ``IN (...)`` list."""

STATE_UNKNOWN, STATE_OK, STATE_SUSPECT, STATE_FAST, STATE_SLOW = "unknown", "ok", "suspect", "fast", "slow"
STATES = (STATE_UNKNOWN, STATE_OK, STATE_SUSPECT, STATE_FAST, STATE_SLOW)

NO_TIMING = "no_timing"
NO_SEND_TIME = "no_send_time"
UNREADABLE_TIME = "unreadable_time"
CYCLE_CLOCK_STAMP = "cycle_clock_stamp"
OUTSIDE_BAND = "outside_band"
REASON_WORDS: Mapping[str, str] = {
    NO_TIMING: "the order carries no timing (an order another process sent, one from before the send time was recorded, or the simulator)",
    NO_SEND_TIME: "the timing has no send time",
    UNREADABLE_TIME: "a send time or a fill stamp that is naive or not a time",
    CYCLE_CLOCK_STAMP: "a fill stamped by the cycle clock (microsecond precision), not by the venue",
    OUTSIDE_BAND: "the send time and the venue's stamp are more than a minute apart",
}
"""Why a fill is not a point, in words, for the page and the review."""

CAUSE_ONE_ORDER, CAUSE_DISAGREE, CAUSE_OUT_OF_BAND = "one_order", "stamps_disagree", "out_of_band"


# ---------------------------------------------------------------------------------------------- one fill
@dataclasses.dataclass(frozen=True)
class ClockPoint:
    """What one fill says about the host's offset (host minus venue): between ``lead_s`` and ``upper_s`` (``None`` when the rest time
    is not known: unknown is not a bound, and never zero)."""

    fill_id: int
    order_id: str
    filled_at: dt.datetime
    sent_at: dt.datetime
    lead_s: float
    rested_s: float | None
    upper_s: float | None


def _aware(value: object) -> dt.datetime | None:
    """An aware time from a datetime or ISO text; ``None`` for anything else, for a naive time and for text that is not a time (a
    naive time is an error, never a guess of a zone)."""
    if isinstance(value, dt.datetime):
        moment = value
    elif isinstance(value, str):
        try:
            moment = dt.datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    return moment if moment.tzinfo is not None and moment.utcoffset() is not None else None


def _rest(value: object) -> float | None:
    """A believable rest time in seconds, or ``None``."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    seconds = float(value)
    return seconds if math.isfinite(seconds) and 0.0 <= seconds <= REST_BELIEVED_MAX_S else None


def why_not_a_point(sent_at: object, filled_at: object) -> str | None:
    """``None`` when this send time and this fill stamp make a point; otherwise the reason's key. The stamp's precision comes before
    the band: a fill stamped by the cycle clock is not the venue's, whatever its lead."""
    sent, filled = _aware(sent_at), _aware(filled_at)
    if sent is None or filled is None:
        return UNREADABLE_TIME
    if filled.microsecond % 1000 != 0:
        return CYCLE_CLOCK_STAMP
    lead = (sent - filled).total_seconds()
    if not -FILL_AFTER_SEND_BELIEVED_S <= lead <= LEAD_BELIEVED_MAX_S:
        return OUTSIDE_BAND
    return None


def fill_point(sent_at: object, filled_at: object, rested_s: object, *, fill_id: int = 0, order_id: str = "") -> ClockPoint | None:
    """The point of one fill, or ``None`` (see :func:`why_not_a_point`). ``sent_at`` and ``filled_at`` are aware times or ISO text."""
    if why_not_a_point(sent_at, filled_at) is not None:
        return None
    sent, filled = _aware(sent_at), _aware(filled_at)
    assert sent is not None and filled is not None
    lead = (sent - filled).total_seconds()
    rested = _rest(rested_s)
    return ClockPoint(fill_id=fill_id, order_id=order_id, filled_at=filled, sent_at=sent, lead_s=lead, rested_s=rested,
                      upper_s=None if rested is None else lead + rested)


_ABSENT = object()


def _timing_in(payload: object) -> Any:
    """The ``timing`` value of one order event's payload text, or ``_ABSENT`` (no payload, not JSON, not an object, no timing)."""
    if not isinstance(payload, str):
        return _ABSENT
    try:
        body = json.loads(payload)
    except ValueError:
        return _ABSENT
    if not isinstance(body, dict) or body.get("timing") is None:
        return _ABSENT
    return body["timing"]


def _timings_of(conn: sqlite3.Connection, order_ids: Iterable[object]) -> dict[str, Any]:
    """``{order_id: timing}`` for the named orders: the newest event that carries a ``timing`` value. Raises ``sqlite3.Error``."""
    ids = sorted({i for i in order_ids if isinstance(i, str) and i})
    found: dict[str, Any] = {}
    for start in range(0, len(ids), IN_CHUNK):
        chunk = ids[start:start + IN_CHUNK]
        rows = conn.execute("SELECT order_id, payload_json FROM order_events WHERE order_id IN (" + ",".join("?" * len(chunk))
                            + ") ORDER BY event_id", chunk).fetchall()
        for row in rows:
            timing = _timing_in(row[1])
            if timing is not _ABSENT:
                found[row[0]] = timing
    return found


def _judge(fill_id: int, order_id: str, filled_at: object, timing: Any) -> tuple[ClockPoint | None, str | None]:
    """One fill, judged: ``(point, None)`` or ``(None, reason)``. Never raises."""
    try:
        if timing is _ABSENT or timing is None:
            return None, NO_TIMING
        if not isinstance(timing, dict):
            return None, UNREADABLE_TIME
        if timing.get("sent_at") is None:
            return None, NO_SEND_TIME
        point = fill_point(timing["sent_at"], filled_at, timing.get("rested_s"), fill_id=fill_id, order_id=order_id)
        if point is not None:
            return point, None
        return None, why_not_a_point(timing["sent_at"], filled_at) or UNREADABLE_TIME
    except Exception:
        log.debug("host clock: fill %s could not be judged", fill_id, exc_info=True)
        return None, UNREADABLE_TIME


# ---------------------------------------------------------------------------------------------- the day
@dataclasses.dataclass(frozen=True)
class ClockReading:
    """The day's reading. ``offset_lo_s`` and ``offset_hi_s`` bound the host's offset (host minus venue, seconds; ``None`` is unknown,
    never zero). ``fills`` are the fills that made a point, ``orders`` the distinct orders among them (two partial fills of one order are
    ONE observation), ``seen`` every fill of the day looked at. ``consistent`` says that the stamps the state is judged on agree, and
    ``judged_orders`` how many orders those are: the whole day while its stamps agree, else the newest :data:`WINDOW_ORDERS`. ``moved`` says
    that the day's stamps contradict each other while the newest orders agree: the offset changed during the day (or an earlier stamp is not
    its order's), and the state and the interval are those of the newest orders alone."""

    state: str
    cause: str | None = None
    enabled: bool = True
    fills: int = 0
    orders: int = 0
    seen: int = 0
    offset_lo_s: float | None = None
    offset_hi_s: float | None = None
    consistent: bool = True
    moved: bool = False
    judged_orders: int = 0
    newest_fill_at: dt.datetime | None = None
    day: dt.date | None = None
    as_of: dt.datetime | None = None
    left_out: Mapping[str, int] = dataclasses.field(default_factory=dict)
    note: str | None = None
    error: str | None = None
    witness: Mapping[str, Any] | None = None

    def as_status(self) -> dict[str, Any]:
        """What the page is served: plain JSON values, no order id and no path."""
        def r3(value: float | None) -> float | None:
            return None if value is None else round(value, 3)

        def iso(value: dt.datetime | dt.date | None) -> str | None:
            return None if value is None else value.isoformat()

        return {"enabled": self.enabled, "state": self.state, "cause": self.cause, "fills": self.fills, "orders": self.orders,
                "seen": self.seen, "offset_lo_s": r3(self.offset_lo_s), "offset_hi_s": r3(self.offset_hi_s),
                "consistent": self.consistent, "moved": self.moved, "judged_orders": self.judged_orders,
                "newest_fill_at": iso(self.newest_fill_at), "day": iso(self.day),
                "as_of": iso(self.as_of), "left_out": dict(self.left_out), "note": self.note, "error": self.error}


def _by_order(points: Iterable[ClockPoint]) -> list[dict[str, Any]]:
    """One record per ORDER: the tightest bounds of its fills (the largest lead, the smallest known upper edge), the venue's stamp of its
    newest fill and the highest of its fill ids."""
    orders: dict[str, dict[str, Any]] = {}
    for p in points:
        key = p.order_id or f"fill-{p.fill_id}"
        cur = orders.get(key)
        if cur is None:
            orders[key] = {"order_id": p.order_id, "lead": p.lead_s, "upper": p.upper_s, "fills": 1, "newest": p.filled_at,
                           "last_fill": p.fill_id}
            continue
        cur["fills"] += 1
        cur["lead"] = max(cur["lead"], p.lead_s)
        if p.upper_s is not None:
            cur["upper"] = p.upper_s if cur["upper"] is None else min(cur["upper"], p.upper_s)
        cur["newest"] = max(cur["newest"], p.filled_at)
        cur["last_fill"] = max(cur["last_fill"], p.fill_id)
    return list(orders.values())


def _bounds(orders: list[dict[str, Any]]) -> tuple[float, float | None, bool]:
    """The intersection of the orders' bounds: the largest lower edge, the smallest known upper edge (``None`` when no order has one), and
    whether the stamps agree (the lower edge is not above the upper by more than :data:`DISAGREE_SLACK_S`)."""
    lo = max(o["lead"] for o in orders)
    uppers = [o["upper"] for o in orders if o["upper"] is not None]
    hi = min(uppers) if uppers else None
    return lo, hi, hi is None or lo <= hi + DISAGREE_SLACK_S


def _verdict(orders: list[dict[str, Any]]) -> tuple[str, str | None, str | None, dict[str, Any] | None]:
    """``(state, cause, note, witness)`` of orders whose stamps agree: two orders over :data:`WARN_S` are ``fast``, two with an upper edge
    below its negative ``slow``, one order alone ``suspect``, otherwise ``ok``."""
    fast = [o for o in orders if o["lead"] > WARN_S]
    slow = [o for o in orders if o["upper"] is not None and o["upper"] < -WARN_S]
    if len(fast) >= 2:
        return STATE_FAST, None, None, None
    if len(slow) >= 2:
        return STATE_SLOW, None, None, None
    if fast:
        top = max(fast, key=lambda o: o["lead"])
        return STATE_SUSPECT, CAUSE_ONE_ORDER, "one order only: not proof", {
            "side": STATE_FAST, "order_id": top["order_id"], "lead_s": top["lead"]}
    if slow:
        low = min(slow, key=lambda o: o["upper"])
        return STATE_SUSPECT, CAUSE_ONE_ORDER, "one order only: not proof", {
            "side": STATE_SLOW, "order_id": low["order_id"], "upper_s": low["upper"]}
    return STATE_OK, None, None, None


MOVED_NOTE = "the offset moved today, or an earlier stamp is not its order's"


def assess(points: Iterable[ClockPoint], *, left_out: Mapping[str, int] | None = None, seen: int | None = None,
           day: dt.date | None = None) -> ClockReading:
    """The state of a set of points (pure). Rules: no point is ``unknown`` (unless two or more fills were left out as outside the band:
    ``suspect``). While the day's stamps agree the whole day is judged: two orders with a lead above :data:`WARN_S` are ``fast``, two with
    an upper edge below its negative ``slow``, one order ``suspect``, otherwise ``ok``. When the day's stamps disagree (the lower edge above
    the upper by more than :data:`DISAGREE_SLACK_S`) and the day holds more than :data:`WINDOW_ORDERS` orders, the same rules are applied to
    the newest :data:`WINDOW_ORDERS` orders (by the venue's stamp): if those agree the reading is theirs, ``moved``; if they disagree too
    the state is ``suspect`` and never ``fast`` or ``slow``."""
    pts = list(points)
    left = {k: int(v) for k, v in (left_out or {}).items() if v}
    total = sum(left.values()) + len(pts) if seen is None else seen
    orders = _by_order(pts)
    if not orders:
        if left.get(OUTSIDE_BAND, 0) >= 2:
            return ClockReading(state=STATE_SUSPECT, cause=CAUSE_OUT_OF_BAND, seen=total, left_out=left, day=day,
                                note="every fill of the day is more than a minute from its send time")
        return ClockReading(state=STATE_UNKNOWN, seen=total, left_out=left, day=day,
                            note="no fill with a send time today")
    lo, hi, consistent = _bounds(orders)
    judged, moved = orders, False
    if not consistent and len(orders) > WINDOW_ORDERS:
        judged = sorted(orders, key=lambda o: (o["newest"], o["last_fill"]))[-WINDOW_ORDERS:]
        lo, hi, consistent = _bounds(judged)
        moved = consistent
    cause: str | None = None
    note: str | None = None
    witness: dict[str, Any] | None = None
    if not consistent:
        scope = "the day's stamps" if len(judged) == len(orders) else f"the stamps of the newest {len(judged)} orders"
        state, cause, note = STATE_SUSPECT, CAUSE_DISAGREE, f"{scope} disagree"
    else:
        state, cause, note, witness = _verdict(judged)
        if moved:
            note = MOVED_NOTE if note is None else f"{note}; {MOVED_NOTE}"
    return ClockReading(
        state=state, cause=cause, fills=len(pts), orders=len(orders), seen=total, offset_lo_s=lo, offset_hi_s=hi,
        consistent=consistent, moved=moved, judged_orders=len(judged), newest_fill_at=max(p.filled_at for p in pts), day=day,
        left_out=left, note=note, witness=witness)


# ---------------------------------------------------------------------------------------------- the words
def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _newest(reading: ClockReading) -> str:
    if reading.newest_fill_at is None:
        return "no fill"
    return f"newest {reading.newest_fill_at.astimezone(ET):%H:%M} ET"


def interval_words(lo: float | None, hi: float | None) -> str:
    """The bounds of an offset in words that always read the right way round: ``between -0.27 and +0.20 s``, ``above +7.06 s``,
    ``below +0.30 s``, ``no bound``; and, for edges that cross by the venue's jitter (the lower edge above the upper, by at most
    :data:`DISAGREE_SLACK_S`), ``about +0.22 s (the edges cross by 0.16 s)``. An interval that runs backwards is never printed."""
    if lo is None and hi is None:
        return "no bound"
    if hi is None:
        return f"above {lo:+.2f} s"
    if lo is None:
        return f"below {hi:+.2f} s"
    if lo <= hi:
        return f"between {lo:+.2f} and {hi:+.2f} s"
    return f"about {(lo + hi) / 2:+.2f} s (the edges cross by {lo - hi:.2f} s)"


def _when(reading: ClockReading) -> str:
    """What the line was made from: the day's fills and, when the offset moved, that it is judged on the newest orders alone."""
    text = f"{_plural(reading.fills, 'fill')} today, {_newest(reading)}"
    if reading.moved:
        text += f"; the offset moved today (or an earlier stamp is not its order's): judged on the newest {reading.judged_orders} of {reading.orders} orders"
    return text


def describe(reading: ClockReading) -> tuple[int, str] | None:
    """The log line a bad reading earns, as ``(level, text)``; ``None`` for ``ok``, ``unknown`` and a switched-off reading. A WARNING
    for ``suspect``, an ERROR for ``fast`` and ``slow``."""
    if not reading.enabled or reading.state not in (STATE_SUSPECT, STATE_FAST, STATE_SLOW):
        return None
    lo, hi = reading.offset_lo_s, reading.offset_hi_s
    when = _when(reading)
    if reading.state == STATE_FAST and lo is not None:
        if hi is None:
            span = f"at least {lo:.2f} s"
        else:
            span = f"{lo:.2f} to {hi:.2f} s" if lo <= hi else f"about {(lo + hi) / 2:.2f} s"
        text = (f"host clock: FAST by {span} against the venue's stamps ({when}). Quote ages read about {lo:.0f} s too old, the safe "
                "direction for entries. Check System Settings > Date & Time; a venue clock that runs behind reads the same. "
                "This alarm does not stop an order.")
        if lo >= CRITICAL_S:
            text += (f" At this offset the {FRESH_BID_LIMIT_S:.0f} s fresh-bid rule withholds a sale priced off any quote more than "
                     f"{max(0.0, FRESH_BID_LIMIT_S - lo):.0f} s old.")
        return logging.ERROR, text
    if reading.state == STATE_SLOW and lo is not None and hi is not None:
        span = f"{-hi:.2f} to {-lo:.2f} s" if lo <= hi else f"about {-(lo + hi) / 2:.2f} s"
        text = (f"host clock: SLOW by {span} against the venue's stamps ({when}). A quote reads fresher than it is by up "
                f"to this much (its age is clamped at zero), so a bid just past the {FRESH_BID_LIMIT_S:.0f} s limit can pass it. "
                "Check System Settings > Date & Time; a venue clock that runs ahead reads the same. This alarm does not stop an order.")
        if -hi >= CRITICAL_S:
            text += f" At this offset a bid as old as {FRESH_BID_LIMIT_S - hi:.0f} s can pass the {FRESH_BID_LIMIT_S:.0f} s fresh-bid rule."
        return logging.ERROR, text
    if reading.cause == CAUSE_DISAGREE and lo is not None and hi is not None:
        scope = "today" if reading.judged_orders >= reading.orders else f"the newest {reading.judged_orders} orders"
        return logging.WARNING, (
            f"host clock: the stamps of {scope} disagree: the fills put the offset above {lo:+.2f} s and below {hi:+.2f} s at once, "
            f"so no offset is read ({when}). A bad stamp, a jittering venue clock or an offset that changed between these orders; the "
            f"clock is not called wrong on this evidence. It is read again from the newest {WINDOW_ORDERS} orders once they agree.")
    if reading.cause == CAUSE_OUT_OF_BAND:
        n = reading.left_out.get(OUTSIDE_BAND, 0)
        return logging.WARNING, (
            f"host clock: {_plural(n, 'fill')} today {'was' if n == 1 else 'were'} left out because the send time and the venue's fill "
            "stamp are more than a minute apart, and no fill was usable. Either this host's clock is off by more than a minute or the "
            "stamps are not these fills'; no offset can be read.")
    witness = reading.witness or {}
    order = str(witness.get("order_id") or "")[:12] or "?"
    if witness.get("side") == STATE_SLOW:
        gap = -float(witness.get("upper_s", 0.0))
        return logging.WARNING, (
            f"host clock: order {order} was seen to end {gap:.1f} s before the venue's fill stamp. The venue cannot fill after the "
            f"order has ended, so this host's clock is slow by at least {gap:.1f} s, or the stamp is not this fill's. "
            "One fill is not proof.")
    lead = float(witness.get("lead_s", lo or 0.0))
    return logging.WARNING, (
        f"host clock: the send time of order {order} is {lead:.1f} s after the vendor's fill stamp. The venue cannot fill before the "
        f"order is sent, so this host's clock is fast by at least {lead:.1f} s, or the stamp is not this fill's. One fill is not proof.")


def describe_recovery(reading: ClockReading) -> str:
    """The INFO line that follows a bad state when the day reads ok again."""
    lo, hi = reading.offset_lo_s, reading.offset_hi_s
    span = "inside the limit" if lo is None and hi is None else interval_words(lo, hi)
    day = reading.day.isoformat() if reading.day else "today"
    if reading.moved:
        return (f"host clock: back to ok. The newest {reading.judged_orders} of {reading.orders} orders of {day} put the offset {span}; the "
                f"day's earlier stamps disagree with them: {MOVED_NOTE}.")
    return f"host clock: back to ok. The {_plural(reading.fills, 'fill')} of {day} put the offset {span}."


# ---------------------------------------------------------------------------------------------- the watch
class HostClockWatch:
    """The day's points and the one step a cycle runs. ``conn`` is the bot's shared SQLite connection; ``lock`` is the process-wide write
    lock every reader of that connection holds (``tbot.storage.db.write_lock()``; ``None`` for no lock, a test), taken with a wait of at
    most :data:`LOCK_WAIT_S`. Reads only; every statement is a SELECT. :meth:`step` never raises."""

    def __init__(self, conn: sqlite3.Connection, lock: Any = None) -> None:
        self._conn = conn
        self._lock = lock
        self._day: dt.date | None = None
        self._cursor: int | None = None
        self._points: dict[int, ClockPoint] = {}
        self._left: Counter[str] = Counter()
        self._seen = 0
        self._reading: ClockReading | None = None
        self._error: str | None = None
        self._said: dict[str, dt.datetime | None] = {}           # cause -> the cycle clock when its WARNING was last written
        self._busy_run = 0                                       # cycles in a row in which the write lock was busy
        self._now: dt.datetime | None = None                     # the cycle clock of the step in progress
        self._last_key: tuple[str, str | None] | None = None
        self._last_line_at: dt.datetime | None = None
        self._announced_bad = False

    # -------------------------------------------------------------------------- the step
    def step(self, now: dt.datetime) -> ClockReading:
        """Read the fills written since the last step, update the day's reading, say it if it changed (or hourly while bad) and return
        it. With :data:`HOST_CLOCK_ALARM_ENABLED` False nothing is read and nothing is said."""
        if not HOST_CLOCK_ALARM_ENABLED:
            return ClockReading(state=STATE_UNKNOWN, enabled=False, as_of=now if isinstance(now, dt.datetime) else None)
        try:
            return self._step(now)
        except Exception as exc:                                    # a guard that fails must not stop the cycle
            self._fail(f"{type(exc).__name__}: {exc}")
            return dataclasses.replace(self._reading or ClockReading(state=STATE_UNKNOWN), error=self._error)

    def _step(self, now: dt.datetime) -> ClockReading:
        if not isinstance(now, dt.datetime) or now.tzinfo is None:
            raise ValueError("the cycle's clock is not an aware time")
        self._now = now
        today = now.astimezone(ET).date()
        changed = self._reading is None
        if self._day != today:                                      # a new day starts clean: the clock may have been fixed overnight
            self._day = today
            self._points.clear()
            self._left.clear()
            self._seen = 0
            changed = True
        if self._read_new(today):
            changed = True
        reading = self._reading
        if changed or reading is None:
            reading = assess(self._points.values(), left_out=self._left, seen=self._seen, day=today)
        reading = dataclasses.replace(reading, as_of=now, error=self._error)
        self._reading = reading
        self._announce(reading, now)
        return reading

    # -------------------------------------------------------------------------- the read
    def _read_new(self, today: dt.date) -> bool:
        """Read and judge the fills past the cursor. ``True`` when the day's points changed. A failed read leaves the cursor where it
        was (the next cycle asks again) and says why in ``self._error``."""
        lock = self._lock
        got = True if lock is None else lock.acquire(timeout=LOCK_WAIT_S)
        if not got:
            self._fail(f"the write lock was busy for more than {LOCK_WAIT_S:g} s; tried again next cycle", busy=True)
            return False
        try:
            top_row = self._conn.execute("SELECT MAX(fill_id) FROM fill").fetchone()
            top = None if top_row is None or top_row[0] is None else int(top_row[0])
            if top is None:
                self._cursor = max(self._cursor or 0, 0)
                self._ok()
                return False
            if self._cursor is not None and top < self._cursor:      # not the ledger this watch read: start again
                self._cursor = None
                self._points.clear()
                self._left.clear()
                self._seen = 0
            start = max(0, top - FIRST_READ_FILLS) if self._cursor is None else self._cursor
            if self._cursor is not None and top <= start:
                self._ok()
                return False
            fills = self._conn.execute(
                "SELECT fill_id, order_id, filled_at FROM fill WHERE fill_id > ? AND fill_id <= ? ORDER BY fill_id",
                (start, top)).fetchall()
            timings = _timings_of(self._conn, (row[1] for row in fills))
        except Exception as exc:                                    # sqlite3.Error, a closed connection, a missing table
            self._fail(f"{type(exc).__name__}: {exc}")
            return False
        finally:
            if lock is not None and got:
                lock.release()
        changed = False
        for fill_id, order_id, filled_text in ((int(r[0]), r[1], r[2]) for r in fills):
            filled = _aware(filled_text)
            if filled is not None and filled.astimezone(ET).date() != today:
                continue                                            # another day's fill
            self._seen += 1
            changed = True
            point, reason = _judge(fill_id, order_id if isinstance(order_id, str) else "", filled_text,
                                   timings.get(order_id, _ABSENT))
            if point is not None:
                self._points[fill_id] = point
            elif reason is not None:
                self._left[reason] += 1
                log.debug("host clock: fill %s is not a point (%s)", fill_id, reason)
        self._cursor = top
        self._ok()
        return changed

    def _fail(self, cause: str, *, busy: bool = False) -> None:
        """Record why the ledger was not read, and say it at WARNING once, then at most once every :data:`REPEAT_EVERY_S` (the memory is
        NOT cleared by a good read: a miss, a read, a miss ... is one line an hour, not one a miss). A busy write lock is said only after
        :data:`BUSY_LINE_AFTER` cycles in a row."""
        self._error = cause
        if busy:
            self._busy_run += 1
            if self._busy_run < BUSY_LINE_AFTER:
                log.debug("host clock: %s (%d of %d cycles before a line)", cause, self._busy_run, BUSY_LINE_AFTER)
                return
        if cause in self._said:
            last = self._said[cause]
            if last is None or self._now is None or (self._now - last).total_seconds() < REPEAT_EVERY_S:
                return
        self._said[cause] = self._now
        if busy:
            log.warning("host clock: the write lock was busy for %d cycles in a row (%g s each): the ledger was not read and the check is "
                        "tried again next cycle", self._busy_run, LOCK_WAIT_S)
        else:
            log.warning("host clock: the ledger could not be read (%s); the check is tried again next cycle", cause)

    def _ok(self) -> None:
        self._error = None
        self._busy_run = 0

    # -------------------------------------------------------------------------- the lines
    def _announce(self, reading: ClockReading, now: dt.datetime) -> None:
        key = (reading.state, reading.cause)
        changed = key != self._last_key
        self._last_key = key
        line = describe(reading)
        if line is not None:
            repeat = (self._last_line_at is None or (now - self._last_line_at).total_seconds() >= REPEAT_EVERY_S)
            if changed or repeat:
                level, text = line
                log.log(level, "%s", text)
                self._last_line_at = now
                self._announced_bad = True
        elif reading.state == STATE_OK and self._announced_bad:
            log.info("%s", describe_recovery(reading))
            self._last_line_at = now
            self._announced_bad = False


# ---------------------------------------------------------------------------------------------- one past day (the review)
@dataclasses.dataclass(frozen=True)
class FillRow:
    """One fill of a day with what became of it: a point, or the reason it is not one."""

    fill_id: int
    order_id: str
    filled_at: dt.datetime | None
    point: ClockPoint | None
    reason: str | None


@dataclasses.dataclass(frozen=True)
class DayRead:
    day: dt.date
    rows: tuple[FillRow, ...]
    reading: ClockReading


def read_day(conn: sqlite3.Connection, day: dt.date) -> DayRead:
    """Every fill of the Eastern ``day``, judged, and the day's reading (for the evening review). Reads with SELECT only; raises
    ``sqlite3.Error`` when the ledger cannot be read."""
    midnight = dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET)
    floor = (midnight - dt.timedelta(days=1)).astimezone(dt.UTC).isoformat()
    ceiling = (midnight + dt.timedelta(days=2)).astimezone(dt.UTC).isoformat()
    fills = conn.execute("SELECT fill_id, order_id, filled_at FROM fill WHERE filled_at >= ? AND filled_at < ? ORDER BY fill_id",
                         (floor, ceiling)).fetchall()
    mine = []
    for row in fills:
        filled = _aware(row[2])
        if filled is not None and filled.astimezone(ET).date() == day:
            mine.append((int(row[0]), row[1] if isinstance(row[1], str) else "", row[2], filled))
    timings = _timings_of(conn, (m[1] for m in mine))
    rows: list[FillRow] = []
    left: Counter[str] = Counter()
    points: list[ClockPoint] = []
    for fill_id, order_id, text, filled in mine:
        point, reason = _judge(fill_id, order_id, text, timings.get(order_id, _ABSENT))
        rows.append(FillRow(fill_id, order_id, filled, point, reason))
        if point is not None:
            points.append(point)
        elif reason is not None:
            left[reason] += 1
    return DayRead(day=day, rows=tuple(rows), reading=assess(points, left_out=left, seen=len(mine), day=day))
