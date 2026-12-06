"""The host clock, for the end-of-day review (HOST-CLOCK-ALARM, 25 Nov 2026). Record only.

Every fill the adapter sent carries the host's send time and rest time (``order_events.payload_json`` -> ``timing``); the fill row carries
the venue's stamp. :mod:`tbot.ops.clock_lead` turns each pair into a bound on the host clock's offset (host minus venue) and intersects the
day's bounds (when the day's stamps contradict each other, the newest orders' bounds: the offset moved, and the line says so). This module
prints that day for the review: every fill's lead and rest time, the interval, the state, and "NOT MEASURED" (never "ok") on a day with no
fill that carries a send time. An interval is printed the right way round or not at all: stamps that disagree have none.

**This line is more sensitive than the alarm.** The bot's alarm fires on a lower edge above +2.0 s or an upper edge below -2.0 s, because
the venue's own latency (0.3 to 2.3 s on 24 Nov) comes off every lead. An offset of +1.0 s shows here as an interval around +1 s and fires
nothing. The operator reads the interval daily, and a hand ``sntp`` is the cross-check; the review runs nothing.

**Why a module of its own and not a function of ``eod_review``.** The stated rollback order of DR-LEARN (CLAUDE.md, section 5) demands that
``eod_review.py`` is, afterwards, the text of the money head, as it was for the desk fates. The command (``scripts/eod_review.py``) adds
this module's lines to the data-quality part of the report; ``eod_review`` is not edited.

**Reads only.** The connection is the review's own read-only one; every statement is a SELECT (:func:`tbot.ops.clock_lead.read_day`).
Nothing here reaches a setting, an order or the bot's data folder.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Mapping

from tbot.market_calendar import ET
from tbot.ops import clock_lead as cl

__all__ = ["day_lines", "day_state", "unbuilt_line"]

HAND_CHECK_EDGE_S = 1.0
"""A lower edge above this, or an upper edge below its negative, earns the hand cross-check line even when no alarm fires."""

_WORDS = {cl.STATE_OK: "ok", cl.STATE_FAST: "FAST", cl.STATE_SLOW: "SLOW", cl.STATE_SUSPECT: "SUSPECT"}


def _signed(value: float | None, places: int = 3) -> str:
    return "unknown" if value is None else f"{value:+.{places}f}"


def _reasons(left: Mapping[str, int]) -> str:
    """The left-out fills by reason, in words, most numerous first."""
    ranked = sorted(left.items(), key=lambda kv: (-kv[1], kv[0]))
    return "; ".join(f"{n} {cl.REASON_WORDS.get(key, key)}" for key, n in ranked if n)


def unbuilt_line(exc: BaseException) -> list[str]:
    """The line the report carries when the section raised: it says so, and that the fills are still in the ledger. Never ok."""
    return [f"Host clock: the section could not be built ({type(exc).__name__}); the day's fills are in the ledger. This is not ok."]


def day_state(conn: sqlite3.Connection, day: dt.date) -> str:
    """The host clock's state for the Eastern ``day``: ``ok``, ``suspect``, ``fast``, ``slow`` or ``unknown``. A day with no fill that carries a send
    time, and a ledger that cannot be read, are ``unknown`` (never ``ok``): the caller that needs a clean clock must treat ``unknown`` as not clean."""
    try:
        return str(cl.read_day(conn, day).reading.state)
    except Exception:
        return cl.STATE_UNKNOWN


def day_lines(conn: sqlite3.Connection, day: dt.date) -> list[str]:
    """The host-clock lines of the Eastern ``day``: a headline and, indented, one line for each fill. Raises ``sqlite3.Error`` when the
    ledger cannot be read (the command wraps the call and prints :func:`unbuilt_line` instead)."""
    read = cl.read_day(conn, day)
    reading = read.reading
    if not read.rows:
        return [f"Host clock: NOT MEASURED (no fill on {day.isoformat()}, so no send time and no venue stamp to compare). "
                "That is not the same as ok."]
    if reading.state == cl.STATE_UNKNOWN:
        n = len(read.rows)
        return [f"Host clock: NOT MEASURED ({n} fill{'' if n == 1 else 's'} on {day.isoformat()}, none usable: "
                f"{_reasons(reading.left_out)}). That is not the same as ok."]
    word = _WORDS.get(reading.state, reading.state)
    lo, hi = reading.offset_lo_s, reading.offset_hi_s
    if not reading.fills:
        where = "No offset can be read"
    elif not reading.consistent:
        scope = "" if reading.judged_orders >= reading.orders else f" (the newest {reading.judged_orders} orders)"
        where = (f"The stamps disagree{scope}: one order puts the offset above {lo:+.2f} s and another below {hi:+.2f} s, "
                 "so no offset can be read")
    elif reading.moved:
        where = (f"The newest {reading.judged_orders} of {reading.orders} orders put the offset {cl.interval_words(lo, hi)}; the day's "
                 "earlier stamps disagree with them, so read the whole day's table below")
    elif hi is None:
        where = f"The offset lies above {lo:+.2f} s (no rest time was known, so there is no upper edge)"
    else:
        where = f"The offset lies {cl.interval_words(lo, hi)}"
    detail = f" ({reading.note})" if reading.note else ""
    left_n = sum(reading.left_out.values())
    counts = (f"{reading.fills} fill{'' if reading.fills == 1 else 's'}, {reading.orders} order{'' if reading.orders == 1 else 's'}"
              + (f", {left_n} left out" if left_n else ""))
    lines = [
        f"Host clock (this machine's send times against the venue's fill stamps; offset = host minus venue, so a positive number is a "
        f"clock ahead): {word}{detail}. {where} ({counts}). The alarm fires on a lower edge above +{cl.WARN_S:.1f} s or an upper edge "
        f"below -{cl.WARN_S:.1f} s; this line is more sensitive than the alarm: an offset of +1.0 s shows here as an interval around "
        "+1 s and fires nothing."]
    for row in read.rows:
        at = row.filled_at.astimezone(ET).strftime("%H:%M:%S") if row.filled_at else "?"
        if row.point is not None:
            p = row.point
            rest = "no rest time" if p.rested_s is None else f"rested {p.rested_s:.3f} s"
            lines.append(f"  - {at} ET fill {row.fill_id}: sent {p.lead_s:+.3f} s after the venue's stamp, {rest}: offset in "
                         f"[{_signed(p.lead_s)}, {_signed(p.upper_s)}] s")
        else:
            lines.append(f"  - {at} ET fill {row.fill_id}: left out ({cl.REASON_WORDS.get(row.reason or '', row.reason or 'unknown')})")
    quiet = (reading.state == cl.STATE_OK and not reading.moved and (lo is None or lo <= HAND_CHECK_EDGE_S)
             and (hi is None or hi >= -HAND_CHECK_EDGE_S))
    if not quiet:
        lines.append("  - Cross-check by hand: `sntp time.apple.com` (it prints the server's time minus this clock's, so a clock that is "
                     "ahead reads negative there). The review runs nothing.")
    return lines
