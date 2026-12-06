"""HOST-CLOCK-ALARM (25 Nov 2026): the host clock's offset from the venue's stamps, bounded from the fills the ledger holds.

On Mon 23 Nov 2026 the host clock ran about 7.9 s fast (the bot's own ``sntp``, run at 17:05:50 ET). Nothing in the bot said so: it was found from three
blank post-mortems and a hand check about seven hours after the first fill. Each fill carries two stamps of two clocks: the venue's
(``fill.filled_at``, taken as true time) and the host's own send time and rest time (``order_events.payload_json -> timing``:
``sent_at``, ``rested_s``). The fill happened between the send and the moment the adapter saw the order end, so the host's offset lies in
``[sent_at - filled_at, sent_at - filled_at + rested_s]`` for each fill, and the day's fills intersect.

Every test is named after the way it goes wrong. The real fills of 23 and 24 Nov are a fixture (``tests/fixtures``), read on 25 Nov from
a COPY of the ledger. ``tests/test_host_clock_alarm_wiring.py`` holds the loop, the page and the review.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import math
import re
import sqlite3
import threading
import time
from itertools import pairwise
from pathlib import Path

import pytest
from _host_clock_support import (
    DAY_23,
    DAY_24,
    FAST_THEN_FIXED,
    FIXTURE,
    LOGGER,
    RIGHT_THEN_FAST,
    ROOT,
    Capture,
    add_fill,
    at_of,
    new_ledger,
)

import tbot
from tbot.ops import clock_lead as cl

SRC = ROOT / "src" / "tbot"
MODULE = SRC / "ops" / "clock_lead.py"
ET = dt.timezone(dt.timedelta(hours=-5))          # November: Eastern standard time


def test_the_code_under_test_is_this_checkout():
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


@pytest.fixture()
def capture():
    handler = Capture()
    log = logging.getLogger(LOGGER)
    old_level, old_prop = log.level, log.propagate
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    yield handler
    log.removeHandler(handler)
    log.setLevel(old_level)
    log.propagate = old_prop


def synth(i: int, lead_s: float, rested_s: float | None = 1.0, *, day: str = "2026-11-24", order: str | None = None) -> dict:
    """A fill row (the fixture's shape) the venue stamped ``lead_s`` seconds BEFORE the host's send time, i.e. a host ahead
    by about that much. Stamped on a millisecond, as the venue's stamps are. One fill every 7 minutes from 10:00 ET."""
    filled = dt.datetime.fromisoformat(f"{day}T15:00:00.000+00:00") + dt.timedelta(minutes=7 * i)
    sent = filled + dt.timedelta(seconds=lead_s)
    return {"fill_id": 5000 + i, "order_id": order or f"synth-{i}", "side": "buy", "filled_at": filled.isoformat(),
            "sent_at": sent.isoformat(), "terminal_at": None, "rested_s": rested_s, "cycle_at": filled.isoformat()}


def pt(row: dict, rested_s: float | None = 1.0):
    """The point of a fixture row, with its order and fill ids (two points with no ids are one order)."""
    return cl.fill_point(row["sent_at"], row["filled_at"], rested_s, fill_id=row["fill_id"], order_id=row["order_id"])


class Step:
    def __init__(self, row, reading, new, at):
        self.row, self.reading, self.new, self.at = row, reading, new, at


def replay(rows, conn=None, watch=None, capture=None, *, after_s: float = 60.0) -> list[Step]:
    """Write the fills one at a time and step the watch once after each, at the fill's stamp plus ``after_s``."""
    conn = conn or new_ledger()
    watch = watch or cl.HostClockWatch(conn)
    steps = []
    for row in rows:
        add_fill(conn, row)
        before = len(capture.records) if capture is not None else 0
        at = at_of(row, after_s=after_s)
        reading = watch.step(at)
        new = [r for r in capture.records[before:] if r.levelno >= logging.INFO] if capture is not None else []
        steps.append(Step(row, reading, new, at))
    return steps


# ============================================================================ the two real days
def test_a_fast_host_clock_was_seen_only_in_the_post_mortem(capture):
    """23 Nov, the 8 real fills: a WARNING at the first (09:38 ET), an ERROR at the second (09:52 ET: two orders agree), the interval
    [+7.06, +7.80] s after the sixth, and never a line a cycle (a repeat at most once an hour)."""
    steps = replay(DAY_23, capture=capture)
    first, second = steps[0], steps[1]

    assert first.reading.state == "suspect"
    assert [r.levelno for r in first.new] == [logging.WARNING], first.new
    assert "6.8 s after the vendor's fill stamp" in first.new[0].getMessage()
    assert "One fill is not proof" in first.new[0].getMessage()

    assert second.reading.state == "fast"
    assert [r.levelno for r in second.new] == [logging.ERROR], second.new
    assert "FAST by 6.81 to 7.80 s" in second.new[0].getMessage()
    assert "against the venue's stamps" in second.new[0].getMessage(), "the line did not say what the offset is measured against"
    assert "a venue clock that runs behind reads the same" in second.new[0].getMessage()
    assert "This alarm does not stop an order" in second.new[0].getMessage()

    sixth = steps[5].reading
    assert (round(sixth.offset_lo_s, 2), round(sixth.offset_hi_s, 2)) == (7.06, 7.80), sixth
    assert sixth.fills == 6 and sixth.orders == 6 and sixth.consistent is True
    assert steps[-1].reading.state == "fast" and steps[-1].reading.fills == 8

    error_times = [s.at for s in steps for r in s.new if r.levelno == logging.ERROR]
    gaps = [(b - a).total_seconds() for a, b in pairwise(error_times)]
    assert gaps and all(g >= cl.REPEAT_EVERY_S for g in gaps), gaps
    assert [i for i, s in enumerate(steps) if s.new] == [0, 1, 4, 7], "lines at the first fill, the second, and the hourly repeats"


def test_a_right_host_clock_raised_a_clock_alarm(capture):
    """24 Nov, the 12 real fills (automatic time was on): state ok, the interval [-0.27, +0.20] s from the third fill on, and nothing
    written above DEBUG: an alarm that cries on a right clock is switched off by the person it is meant to help."""
    steps = replay(DAY_24, capture=capture)
    assert {s.reading.state for s in steps} == {"ok"}
    assert capture.at_least(logging.INFO) == [], capture.texts()
    for step in steps[2:]:
        assert (round(step.reading.offset_lo_s, 2), round(step.reading.offset_hi_s, 2)) == (-0.27, 0.20), step.reading
    assert steps[-1].reading.fills == 12 and steps[-1].reading.consistent is True


def test_the_two_days_replayed_through_one_watch_kept_the_days_apart(capture):
    """Both days in one ledger and one process: the 24 Nov reading holds none of 23 Nov's points (a clock fixed overnight starts clean),
    and the first ok of the new day says the alarm is over."""
    conn = new_ledger()
    watch = cl.HostClockWatch(conn)
    replay(DAY_23, conn, watch, capture)
    assert watch.step(at_of(DAY_23[-1], after_s=3600)).state == "fast"
    next_morning = dt.datetime(2026, 11, 24, 14, 0, tzinfo=dt.UTC)
    fresh = watch.step(next_morning)
    assert fresh.state == "unknown" and fresh.fills == 0 and fresh.offset_lo_s is None, "yesterday's alarm was inherited"
    steps = replay(DAY_24, conn, watch, capture)
    assert steps[0].reading.state == "ok" and steps[0].reading.day == dt.date(2026, 11, 24)
    infos = [r for r in steps[0].new if r.levelno == logging.INFO]
    assert len(infos) == 1 and "back to ok" in infos[0].getMessage(), "the fix was not confirmed in the log"


# ============================================================================ an offset that changes within a day
def test_a_clock_fixed_in_the_morning_stayed_suspect_for_the_rest_of_the_day(capture):
    """The day's stamps were intersected as ONE constant offset. A clock that is 6 s fast in the morning and is fixed at 11:00 leaves a day
    whose stamps contradict each other for good: ``suspect, stamps_disagree`` from the first right fill to the close, no 'back to ok' ever,
    the page amber with an interval that runs backwards. Replayed with real fills: the four fast fills of 23 Nov's morning, then 24 Nov's
    right-clock fills from 11:37 ET. Once the day contradicts itself the state is judged on the newest ``WINDOW_ORDERS`` orders: the two
    orders after the fix mix both clocks (a WARNING), the third reads ok again (one INFO)."""
    steps = replay(FAST_THEN_FIXED, capture=capture)
    keys = [(s.reading.state, s.reading.cause) for s in steps]
    assert keys == [("suspect", "one_order"), ("fast", None), ("fast", None), ("fast", None),
                    ("suspect", "stamps_disagree"), ("suspect", "stamps_disagree")] + [("ok", None)] * 5, keys
    assert steps[3].reading.moved is False and steps[3].reading.judged_orders == 4, "a day whose stamps agree is judged whole"
    back = steps[6].reading
    assert back.moved is True and back.consistent is True and (back.judged_orders, back.orders, back.fills) == (3, 7, 7), back
    assert (round(back.offset_lo_s, 2), round(back.offset_hi_s, 2)) == (-0.52, 0.27)
    assert [r.levelno for s in steps for r in s.new] == [logging.WARNING, logging.ERROR, logging.WARNING, logging.INFO]
    infos = [r.getMessage() for r in capture.records if r.levelno == logging.INFO]
    assert len(infos) == 1 and "back to ok" in infos[0] and "moved" in infos[0], infos
    assert steps[-1].reading.moved is True and steps[-1].reading.fills == 11, "the day's earlier fills were forgotten"


def test_a_clock_that_jumped_in_the_afternoon_was_never_called_fast(capture):
    """The other way round: right in the morning, 6 to 7 s ahead from 12:49 ET. The first fast order and the second are mixed with right
    ones (a WARNING: the stamps disagree), the third fast order has three agreeing orders in the window and reads FAST (one ERROR), where the
    day-wide intersection stayed ``suspect`` with 'the clock is not called wrong' for the rest of the day."""
    steps = replay(RIGHT_THEN_FAST, capture=capture)
    keys = [(s.reading.state, s.reading.cause) for s in steps]
    assert keys == [("ok", None)] * 4 + [("suspect", "stamps_disagree")] * 2 + [("fast", None)] * 2, keys
    last = steps[-1].reading
    assert last.moved is True and (last.judged_orders, last.orders, last.fills) == (3, 8, 8), last
    assert (round(last.offset_lo_s, 2), round(last.offset_hi_s, 2)) == (7.06, 8.28)
    assert [r.levelno for s in steps for r in s.new] == [logging.WARNING, logging.ERROR, logging.ERROR], "a warning, the error, its repeat"
    first_error = next(r for s in steps for r in s.new if r.levelno == logging.ERROR)
    assert "FAST by 7.06 to 8.28 s" in first_error.getMessage() and "moved" in first_error.getMessage(), first_error.getMessage()
    assert not [r for r in capture.records if r.levelno == logging.INFO], "an ok was announced that was never bad"


def test_the_window_counted_fills_not_orders(capture):
    """The window is the newest three ORDERS: two partial fills of one order are one observation here as everywhere. Three fast orders and
    then ONE right order that filled in three parts: a window of three FILLS holds that one order alone and reads ok; a window of three
    ORDERS holds two fast orders with it, and the stamps disagree."""
    conn = new_ledger()
    fast = [synth(i, 6.0 + i / 10, 1.0) for i in range(3)]
    right = synth(3, -1.0, 1.5, order="right-order")
    parts = [right] + [dict(right, fill_id=right["fill_id"] + k,
                            filled_at=(dt.datetime.fromisoformat(right["filled_at"]) + dt.timedelta(milliseconds=100 * k)).isoformat())
                       for k in (1, 2)]
    for row in fast + parts:
        add_fill(conn, row)
    reading = cl.HostClockWatch(conn).step(at_of(parts[-1]))
    assert (reading.fills, reading.orders, reading.judged_orders) == (6, 4, 3), reading
    assert (reading.state, reading.cause, reading.moved) == ("suspect", "stamps_disagree", False), "a window of fills held one order"
    assert cl.WINDOW_ORDERS == 3


def test_the_window_took_the_newest_inserted_not_the_newest_stamped():
    """The newest orders are the newest by the VENUE's stamp, not the last rows written: a ledger that was filled in another order (a
    restore, a discovered fill) must read the same. The right-clock fills are written first and the fast ones last, with higher fill
    ids, though the venue stamped the fast ones five hours earlier."""
    rows = FAST_THEN_FIXED
    conn = new_ledger()
    for i, row in enumerate(rows[4:] + rows[:4]):
        add_fill(conn, row, fill_id=8000 + i)
    reading = cl.HostClockWatch(conn).step(at_of(rows[-1]))
    assert (reading.state, reading.moved, reading.judged_orders) == ("ok", True, 3), reading
    assert (round(reading.offset_lo_s, 2), round(reading.offset_hi_s, 2)) == (-0.3, 0.49)


def test_the_whole_day_was_judged_on_a_window_while_its_stamps_agreed():
    """While the day's stamps agree nothing changes: the whole day is judged and its interval served. 24 Nov's 12 fills read the interval of
    all twelve (the newest three alone would give [-0.30, +0.49]), and a day whose early fast orders are NOT contradicted by later orders
    (no rest time, so no upper edge) stays FAST: the later orders say nothing against it."""
    ok = cl.assess([cl.fill_point(r["sent_at"], r["filled_at"], r["rested_s"], fill_id=r["fill_id"], order_id=r["order_id"]) for r in DAY_24])
    assert (ok.state, ok.moved, ok.judged_orders, ok.orders) == ("ok", False, 12, 12)
    assert (round(ok.offset_lo_s, 2), round(ok.offset_hi_s, 2)) == (-0.27, 0.2)
    early = [cl.fill_point(r["sent_at"], r["filled_at"], r["rested_s"], fill_id=r["fill_id"], order_id=r["order_id"]) for r in DAY_23[:2]]
    later = [cl.fill_point(r["sent_at"], r["filled_at"], None, fill_id=7100 + i, order_id=f"late-{i}") for i, r in enumerate(DAY_24[:5])]
    kept = cl.assess(early + later)
    assert (kept.state, kept.moved, kept.judged_orders, kept.orders) == ("fast", False, 7, 7), kept


# ============================================================================ the four traps
def test_a_fill_stamped_by_the_engine_clock_read_as_a_fast_host(capture):
    """The vendor's stamps have millisecond precision. When the vendor's stamp cannot be read the adapter falls back to the engine's own
    cycle clock, which has microseconds. The send time is later than the cycle start by what the cycle spent (4.3 to 21.3 s on the 20
    real orders), so such a fill reads as a clock that many seconds fast. It is not a point."""
    row = DAY_23[0]
    engine_stamp = row["cycle_at"]
    assert dt.datetime.fromisoformat(engine_stamp).microsecond % 1000 != 0, "premise: the cycle clock has microseconds"
    lead = (dt.datetime.fromisoformat(row["sent_at"]) - dt.datetime.fromisoformat(engine_stamp)).total_seconds()
    assert lead > 20, "premise: read as a vendor stamp this fill would say the host is 20 s fast"

    assert cl.fill_point(row["sent_at"], engine_stamp, row["rested_s"]) is None
    assert cl.why_not_a_point(row["sent_at"], engine_stamp) == cl.CYCLE_CLOCK_STAMP
    assert cl.fill_point(row["sent_at"], row["filled_at"], row["rested_s"]).lead_s == pytest.approx(6.808963)

    conn = new_ledger()
    add_fill(conn, row, filled_at=engine_stamp)
    reading = cl.HostClockWatch(conn).step(at_of(row))
    assert reading.state == "unknown" and reading.fills == 0
    assert reading.left_out == {cl.CYCLE_CLOCK_STAMP: 1} and reading.seen == 1
    assert capture.at_least(logging.WARNING) == []


def test_a_whole_second_vendor_stamp_was_called_the_engine_clock():
    """A vendor stamp with no fraction at all has microsecond 0, which is a multiple of 1000: it is a vendor stamp."""
    point = cl.fill_point("2026-11-24T15:00:08+00:00", "2026-11-24T15:00:05+00:00", 1.0)
    assert point is not None and point.lead_s == 3.0


def test_a_slow_host_clock_was_not_seen_at_all(capture):
    """The venue stamps its fills 9 s AFTER the host's send time although the order was seen to end 1.5 s after the send. The lead alone
    (-9 s) says nothing a normal latency cannot say; ``lead + rested`` (-7.5 s) says the host is slow."""
    rows = [synth(0, -9.0, 1.5), synth(1, -8.5, 1.0)]
    steps = replay(rows, capture=capture)
    assert steps[0].reading.state == "suspect"
    assert steps[1].reading.state == "slow"
    reading = steps[1].reading
    assert (reading.offset_lo_s, reading.offset_hi_s) == (-8.5, -7.5)
    errors = [r for r in capture.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "SLOW by 7.50 to 8.50 s" in errors[0].getMessage(), capture.texts()
    assert "clamped at zero" in errors[0].getMessage(), "the slow side must say what it does to a quote's age"
    assert not any("FAST" in t for t in capture.texts())


def test_a_normal_latency_was_called_a_slow_host():
    """24 Nov's real latencies (the venue stamps 0.3 to 2.3 s after the send) are inside a right clock: no ``upper`` is below -2 s."""
    points = [cl.fill_point(r["sent_at"], r["filled_at"], r["rested_s"]) for r in DAY_24]
    assert all(p is not None for p in points)
    assert min(p.upper_s for p in points) > 0.0 > max(p.lead_s for p in points)


def test_one_bad_stamp_raised_the_error(capture):
    """One order with a lead of +30 s among six normal ones: a single bad stamp (or another order's) is suspect and a WARNING, never
    ``fast`` and never an ERROR. The same order alone is suspect too."""
    rows = [synth(i, -1.0, 1.5) for i in range(6)] + [synth(6, 30.0, 1.0)]
    steps = replay(rows, capture=capture)
    last = steps[-1].reading
    assert last.state == "suspect" and last.consistent is False and last.fills == 7
    assert capture.at_least(logging.ERROR) == []
    assert [r.levelno for r in steps[-1].new] == [logging.WARNING]
    assert "disagree" in steps[-1].new[0].getMessage()
    assert cl.assess([cl.fill_point(rows[6]["sent_at"], rows[6]["filled_at"], 1.0)]).state == "suspect"


def test_two_partial_fills_of_one_order_raised_the_error(capture):
    """Two fill rows of ONE order share its send time and rest time: one observation, not two."""
    conn = new_ledger()
    a = synth(0, 6.8, 0.9, order="one-order")
    later = dt.datetime.fromisoformat(a["filled_at"]) + dt.timedelta(milliseconds=300)
    b = dict(a, fill_id=a["fill_id"] + 1, filled_at=later.isoformat())          # the same order, a partial fill 0.3 s on
    add_fill(conn, a)
    add_fill(conn, b)
    reading = cl.HostClockWatch(conn).step(at_of(b))
    assert reading.fills == 2 and reading.orders == 1
    assert reading.state == "suspect", "two rows of one order were counted as two agreeing observations"
    assert capture.at_least(logging.ERROR) == []
    # the order's own bounds are the tightest of its fills: the part filled first gives the larger lead (6.8), the part filled 0.3 s later
    # the smaller upper edge (6.5 + 0.9 = 7.4)
    assert (round(reading.offset_lo_s, 3), round(reading.offset_hi_s, 3)) == (6.8, 7.4), "an order did not keep its tightest bounds"


def test_a_clock_two_minutes_off_was_silent(capture):
    """Fills whose stamps are more than a minute from the send time are left out as 'not this order's'. With every fill of the day left
    out that way the alarm must not read 'not measured': two or more are a WARNING, said with their count."""
    steps = replay([synth(0, 90.0, 1.0), synth(1, 100.0, 1.0)], capture=capture)
    assert steps[0].reading.state == "unknown" and steps[0].reading.left_out == {cl.OUTSIDE_BAND: 1}
    last = steps[1].reading
    assert last.state == "suspect" and last.fills == 0 and last.left_out == {cl.OUTSIDE_BAND: 2}
    assert [r.levelno for r in steps[1].new] == [logging.WARNING] and "left out" in steps[1].new[0].getMessage()
    # one such fill beside good ones changes nothing: it is a stamp of another order
    ok = replay([synth(i, -1.0, 1.5) for i in range(3)] + [synth(3, 90.0, 1.0)])
    assert ok[-1].reading.state == "ok" and ok[-1].reading.left_out == {cl.OUTSIDE_BAND: 1}


def test_a_threshold_of_exactly_two_seconds_fired():
    """The alarm fires on MORE than 2 s: a lead of exactly 2.0 s is a normal latency's mirror image, 2.001 s is not."""
    assert cl.assess([pt(r) for r in (synth(0, 2.0), synth(1, 2.0))]).state == "ok"
    assert cl.assess([pt(r) for r in (synth(0, 2.001), synth(1, 2.001))]).state == "fast"
    assert cl.assess([pt(r) for r in (synth(0, -3.0), synth(1, -3.0))]).state == "ok"
    assert cl.assess([pt(r, 0.999) for r in (synth(0, -3.0), synth(1, -3.0))]).state == "slow"


def test_a_critical_offset_said_nothing_about_the_exit_bound(capture):
    """At 15 s or more the 30 s fresh-bid rule withholds a sale priced off a quote older than 30 minus that: the line says so."""
    steps = replay([synth(0, 16.0, 1.0), synth(1, 17.0, 1.0)], capture=capture)
    assert steps[1].reading.state == "fast"
    text = capture.at_least(logging.ERROR)[0].getMessage()
    assert "30 s fresh-bid rule" in text and "more than 13 s old" in text, text
    calm = replay([synth(0, 5.0, 1.0), synth(1, 5.5, 1.0)])
    level, calm_text = cl.describe(calm[1].reading)
    assert calm[1].reading.state == "fast" and level == logging.ERROR and "fresh-bid" not in calm_text, calm_text


# ============================================================================ lines: once, not every cycle
def test_the_clock_alarm_wrote_a_line_every_cycle(capture):
    """1,000 cycles in state ``fast``, ten seconds apart (2.8 hours): at most the first line and one repeat an hour, so three. A real
    session of 390 one-minute cycles writes at most seven."""
    conn = new_ledger()
    watch = cl.HostClockWatch(conn)
    for row in DAY_23[:2]:
        add_fill(conn, row)
    start = at_of(DAY_23[1])
    for i in range(1000):
        assert watch.step(start + dt.timedelta(seconds=10 * i)).state == "fast"
    assert len(capture.at_least(logging.WARNING)) <= 3, capture.texts()
    assert len(capture.at_least(logging.ERROR)) >= 1

    session = Capture()
    logging.getLogger(LOGGER).addHandler(session)
    try:
        watch2 = cl.HostClockWatch(conn)
        for i in range(390):
            watch2.step(start + dt.timedelta(seconds=60 * i))
    finally:
        logging.getLogger(LOGGER).removeHandler(session)
    assert 1 <= len(session.at_least(logging.INFO)) <= 7, session.texts()


def test_a_state_change_waited_for_the_hourly_repeat(capture):
    """suspect then fast, one fill apart and inside the hour: the change writes at once (the second line is the ERROR)."""
    steps = replay([synth(0, 6.0, 1.0), synth(1, 6.2, 1.0)], capture=capture)
    assert [len(s.new) for s in steps] == [1, 1]
    assert (steps[0].new[0].levelno, steps[1].new[0].levelno) == (logging.WARNING, logging.ERROR)


# ============================================================================ restart, ledger, switch
def test_a_restart_forgot_the_clock_alarm(capture):
    """A new watch over the same ledger reads the same state at its first step (the points come from the ledger, not from memory), and
    a restart says the alarm again."""
    conn = new_ledger()
    steps = replay(DAY_23, conn, capture=capture)
    before = steps[-1].reading
    capture.records.clear()
    reborn = cl.HostClockWatch(conn)
    after = reborn.step(steps[-1].at)
    assert (after.state, after.fills, after.orders) == (before.state, before.fills, before.orders) == ("fast", 8, 8)
    assert (after.offset_lo_s, after.offset_hi_s) == (before.offset_lo_s, before.offset_hi_s)
    assert [r.levelno for r in capture.at_least(logging.INFO)] == [logging.ERROR], "a restart did not say the alarm"


def test_a_naive_or_unreadable_send_time_stopped_the_clock_check(capture):
    """A bad payload costs its own fill, never the batch: every case beside a good fill, no raise, the good fill still counts, and every
    left-out fill is counted under ITS reason (a naive time is an error, never a guess of a zone: read as UTC, the naive copies below would
    be good points)."""
    def naive(text: str) -> str:
        return dt.datetime.fromisoformat(text).replace(tzinfo=None).isoformat()      # the same wall time, no zone

    good = synth(0, -1.0, 1.5)
    bad_payloads = {
        "naive send time": {"timing": {"sent_at": naive(synth(1, 6.0, 1.0)["sent_at"]), "rested_s": 1.0}},
        "send time that is not a time": {"timing": {"sent_at": "yesterday", "rested_s": 1.0}},
        "send time that is a number": {"timing": {"sent_at": 1790000000, "rested_s": 1.0}},
        "send time missing": {"timing": {"rested_s": 1.0}},
        "timing that is not an object": {"timing": "sent at noon"},
        "no timing at all": {"meta": {}},
        "payload that is a list": ["timing"],
        "payload that is not JSON": "{not json",
        "no payload": None,
    }
    conn = new_ledger()
    add_fill(conn, good)
    for i, payload in enumerate(bad_payloads.values(), start=1):
        add_fill(conn, synth(i, 6.0, 1.0), payload=payload)
    add_fill(conn, synth(20, 6.0, 1.0), filled_at="not a time")
    add_fill(conn, synth(21, 6.0, 1.0), filled_at=naive(synth(21, 6.0, 1.0)["filled_at"]))      # a naive fill stamp
    add_fill(conn, synth(22, 6.0, 1.0), with_event=False)
    reading = cl.HostClockWatch(conn).step(at_of(synth(22, 6.0, 1.0)))
    assert reading.fills == 1 and reading.state == "ok", reading
    assert reading.seen == len(bad_payloads) + 4, "every fill was looked at"
    assert reading.error is None
    assert sum(reading.left_out.values()) == len(bad_payloads) + 3, reading.left_out
    # a naive send time, a send time that is no time, a number, a timing that is no object, a fill stamp that is no time and a naive one;
    # one timing with no send time; five fills whose order carries no timing at all
    assert dict(reading.left_out) == {cl.UNREADABLE_TIME: 6, cl.NO_SEND_TIME: 1, cl.NO_TIMING: 5}, reading.left_out
    assert capture.at_least(logging.WARNING) == []


def test_a_missing_rest_time_was_read_as_zero():
    """``rested_s`` unknown gives no upper bound; it must not become ``upper = lead`` (a rest of zero), which would put every
    fill's offset at its lead and call a latency a slow clock."""
    for bad in (None, "x", True, -1.0, math.nan, math.inf, 601.0):
        point = cl.fill_point("2026-11-24T15:00:00.000+00:00", "2026-11-24T15:00:03.000+00:00", bad)
        assert point is not None and point.lead_s == -3.0, bad
        assert point.upper_s is None and point.rested_s is None, f"{bad!r} was read as a rest time"
    point = cl.fill_point("2026-11-24T15:00:00.000+00:00", "2026-11-24T15:00:03.000+00:00", 0.0)
    assert point.upper_s == -3.0, "a rest of exactly zero is a rest"
    # two orders whose leads would say 'slow' on a rest of zero: with no rest known they say nothing
    unknown = [pt(r, None) for r in (synth(0, -9.0), synth(1, -9.0))]
    reading = cl.assess(unknown)
    assert reading.state == "ok" and reading.offset_hi_s is None and reading.offset_lo_s == -9.0


def test_an_unmeasured_day_was_drawn_as_ok(capture):
    """No fill, or only fills with no send time: the state is ``unknown`` and the status says so; never ``ok``."""
    conn = new_ledger()
    watch = cl.HostClockWatch(conn)
    empty = watch.step(dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC))
    assert empty.state == "unknown" and empty.offset_lo_s is None and empty.offset_hi_s is None
    status = empty.as_status()
    assert status["state"] == "unknown" and status["fills"] == 0 and status["offset_lo_s"] is None
    add_fill(conn, synth(0, 6.0), payload={"meta": {}})
    older = watch.step(dt.datetime(2026, 11, 24, 15, 10, tzinfo=dt.UTC))
    assert older.state == "unknown" and older.seen == 1 and older.left_out == {cl.NO_TIMING: 1}
    assert older.as_status()["state"] == "unknown" and older.as_status()["offset_hi_s"] is None
    assert capture.at_least(logging.INFO) == []


def test_the_step_read_the_ledger_with_no_new_fill():
    """A cycle with no new fill is ONE ``SELECT max(fill_id)``: no fill read, no event read, no write."""
    conn = new_ledger()
    watch = cl.HostClockWatch(conn)
    for row in DAY_24[:3]:
        add_fill(conn, row)
    watch.step(at_of(DAY_24[2]))
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    for i in range(5):
        watch.step(at_of(DAY_24[2], after_s=60 + 60 * i))
    conn.set_trace_callback(None)
    assert len(seen) == 5 and all(s.lstrip().upper().startswith("SELECT MAX(FILL_ID)") for s in seen), seen


def test_the_watch_wrote_to_the_ledger():
    """Every statement of a whole replay is a SELECT. The alarm records nothing in the ledger."""
    conn = new_ledger()
    seen: list[str] = []
    watch = cl.HostClockWatch(conn)
    for row in DAY_23:
        add_fill(conn, row)
        conn.set_trace_callback(seen.append)
        watch.step(at_of(row))
        conn.set_trace_callback(None)
    assert seen and all(s.lstrip().upper().startswith("SELECT") for s in seen), [s for s in seen if not s.upper().startswith("SELECT")]


def test_a_ledger_that_could_not_be_read_was_drawn_as_ok(capture):
    """A ledger with no tables, then a closed one: no raise, the state is ``unknown`` with the cause, one WARNING a cause; and the
    next cycle tries again."""
    bare = sqlite3.connect(":memory:", check_same_thread=False)
    watch = cl.HostClockWatch(bare)
    at = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)
    first = watch.step(at)
    assert first.state == "unknown" and first.error and "no such table" in first.error
    for i in range(5):
        watch.step(at + dt.timedelta(seconds=60 * (i + 1)))
    assert len(capture.at_least(logging.WARNING)) == 1, "the same unreadable ledger was said every cycle"
    bare.executescript("CREATE TABLE fill (fill_id INTEGER PRIMARY KEY, order_id TEXT, filled_at TEXT);"
                       "CREATE TABLE order_events (event_id INTEGER PRIMARY KEY, order_id TEXT, payload_json TEXT);")
    assert watch.step(at + dt.timedelta(minutes=10)).error is None, "an unreadable ledger was never tried again"
    bare.close()
    closed = watch.step(at + dt.timedelta(minutes=11))
    assert closed.error and closed.state == "unknown"


def test_a_failed_read_erased_the_last_good_reading(capture):
    """A reading made from fills stays when a later read fails: the error is added, the state is not forgotten."""
    conn = new_ledger()
    watch = cl.HostClockWatch(conn)
    steps = replay(DAY_23[:2], conn, watch, capture)
    assert steps[-1].reading.state == "fast"
    conn.execute("ALTER TABLE fill RENAME TO fill_gone")
    after = watch.step(at_of(DAY_23[1], after_s=300))
    assert after.state == "fast" and after.error and after.fills == 2


def test_the_alarm_switch_did_not_stop_the_step(capture, monkeypatch):
    """``HOST_CLOCK_ALARM_ENABLED`` False: no statement, no line, a reading that says it is off."""
    conn = new_ledger()
    add_fill(conn, DAY_23[0])
    add_fill(conn, DAY_23[1])
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    monkeypatch.setattr(cl, "HOST_CLOCK_ALARM_ENABLED", False)
    reading = cl.HostClockWatch(conn).step(at_of(DAY_23[1]))
    assert seen == [] and capture.records == []
    assert reading.enabled is False and reading.as_status()["enabled"] is False and reading.fills == 0


def test_the_clock_step_took_the_write_lock_without_a_bound(capture):
    """A page panel holding the shared write lock for seconds must cost the cycle 0.2 s at the most; the check is tried again later."""
    conn = new_ledger()
    add_fill(conn, DAY_23[0])
    lock = threading.RLock()
    held, release = threading.Event(), threading.Event()

    def hold():
        with lock:
            held.set()
            release.wait(5.0)

    thread = threading.Thread(target=hold, daemon=True)
    thread.start()
    assert held.wait(2.0)
    watch = cl.HostClockWatch(conn, lock)
    started = time.monotonic()
    busy = watch.step(at_of(DAY_23[0]))
    elapsed = time.monotonic() - started
    assert elapsed < cl.LOCK_WAIT_S + 0.4, f"a held lock cost the cycle {elapsed:.2f} s"
    assert busy.state == "unknown" and busy.error and "busy" in busy.error
    release.set()
    thread.join(2.0)
    assert watch.step(at_of(DAY_23[0], after_s=120)).state == "suspect", "the check was not tried again after the lock came free"
    assert len(capture.at_least(logging.WARNING)) == 1, "a lock missed once was said: the only WARNING is the one-fill suspect"


class FlakyLock:
    """A stand-in for the process-wide write lock, busy on demand (the real one is a re-entrant lock the page's panels hold)."""

    def __init__(self) -> None:
        self.busy = False

    def acquire(self, timeout: float | None = None) -> bool:
        return not self.busy

    def release(self) -> None:
        pass


def test_a_busy_write_lock_repeated_its_warning_after_every_good_read(capture):
    """A lock the page held for a moment is "try again next cycle", not news: one miss costs a DEBUG line, so a right day writes no WARNING.
    A lock that stays busy for ``BUSY_LINE_AFTER`` cycles in a row is news, said once, and not again for an hour however many good reads
    come between (the first build cleared its memory at every good read: a miss, a read, a miss ... was a WARNING at every miss)."""
    watch = cl.HostClockWatch(new_ledger(), lock := FlakyLock())
    t0 = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)
    cycle = iter(range(100_000))

    def step(busy: bool):
        lock.busy = busy
        return watch.step(t0 + dt.timedelta(minutes=next(cycle)))

    for _ in range(20):                                   # a miss, a good read, a miss ...
        assert "busy" in (step(True).error or "")
        assert step(False).error is None
    assert capture.at_least(logging.WARNING) == [], capture.texts(logging.WARNING)
    for _ in range(cl.BUSY_LINE_AFTER):                   # busy for several cycles in a row
        step(True)
    assert len(capture.at_least(logging.WARNING)) == 1 and "busy" in capture.texts(logging.WARNING)[0], capture.texts(logging.WARNING)
    step(False)
    for _ in range(cl.BUSY_LINE_AFTER + 3):               # a good read, then busy again inside the hour
        step(True)
    assert len(capture.at_least(logging.WARNING)) == 1, "the line came back after one good read"
    for _ in range(int(cl.REPEAT_EVERY_S // 60)):         # an hour of good reads
        step(False)
    for _ in range(cl.BUSY_LINE_AFTER):
        step(True)
    assert len(capture.at_least(logging.WARNING)) == 2, "a lock busy again an hour later was not said"


def test_a_fill_after_the_utc_midnight_was_read_on_the_utc_day(capture):
    """At 19:55 ET the UTC date is already tomorrow (CLAUDE.md, section 1). Two fast fills at 19:55 and 19:58 ET and a cycle at 19:59 ET
    belong to the Eastern day of 20 Nov: the loop's watch and the review's read of that day both say FAST, on that day."""
    rows = [{"fill_id": 9300 + i, "order_id": f"late-{i}", "side": "buy", "filled_at": f"2026-11-21T00:{minute}:00.000+00:00",
             "sent_at": f"2026-11-21T00:{minute}:06.000+00:00", "terminal_at": None, "rested_s": 1.0,
             "cycle_at": f"2026-11-21T00:{minute}:00.000+00:00"} for i, minute in enumerate(("55", "58"))]
    conn = new_ledger()
    for row in rows:
        add_fill(conn, row)
    reading = cl.HostClockWatch(conn).step(dt.datetime(2026, 11, 21, 0, 59, 30, tzinfo=dt.UTC))          # 19:59:30 ET on 20 Nov
    assert (reading.day, reading.state, reading.fills) == (dt.date(2026, 11, 20), "fast", 2), reading
    read = cl.read_day(conn, dt.date(2026, 11, 20))
    assert (read.reading.state, len(read.rows)) == ("fast", 2)
    assert cl.read_day(conn, dt.date(2026, 11, 21)).rows == (), "the fills were read on the UTC day"


def test_a_naive_cycle_clock_stopped_the_clock_check(capture):
    """The loop hands the watch an aware time. A naive one is a bug somewhere else, and the check must not take the cycle down with it: no
    raise, the reading says why, the state is not ok, and the same fault is said once."""
    watch = cl.HostClockWatch(new_ledger())
    reading = watch.step(dt.datetime(2026, 11, 24, 15, 0))                            # naive
    assert reading.state == "unknown" and reading.error and "aware" in reading.error, reading
    assert len(capture.at_least(logging.WARNING)) == 1
    again = watch.step(dt.datetime(2026, 11, 24, 15, 1))
    assert again.error and len(capture.at_least(logging.WARNING)) == 1, "the same fault was said every cycle"


def test_a_swapped_ledger_was_not_read_again(capture):
    """A ledger restored from a backup, or another file behind the same connection, holds LOWER fill ids than the cursor. The watch must
    notice, forget its points and read the new ledger; it must not sit on the old reading for ever."""
    conn = new_ledger()
    watch = cl.HostClockWatch(conn)
    right = [synth(i, -1.0, 1.5) for i in range(4)]
    for i, row in enumerate(right):
        add_fill(conn, row, fill_id=100 + i)
    assert watch.step(at_of(right[-1])).state == "ok"
    conn.execute("DELETE FROM fill")
    conn.execute("DELETE FROM order_events")
    conn.commit()
    fast = [synth(i, 6.0 + i / 10, 1.0, order=f"swapped-{i}") for i in range(2)]
    for i, row in enumerate(fast):
        add_fill(conn, row, fill_id=1 + i)
    after = watch.step(at_of(fast[-1], after_s=120))
    assert (after.state, after.fills) == ("fast", 2), "the old ledger's reading was kept"


def test_an_interval_that_ran_backwards_was_printed_as_an_interval(capture):
    """The lower edge may exceed the upper by ``DISAGREE_SLACK_S`` (the venue's own jitter) and the day still reads: the words must not
    print 'between +0.30 and +0.14 s', an interval that runs backwards, in the log, the review or the page."""
    assert cl.interval_words(-0.27, 0.20) == "between -0.27 and +0.20 s"
    assert cl.interval_words(7.06, None) == "above +7.06 s" and cl.interval_words(None, 0.3) == "below +0.30 s"
    assert cl.interval_words(None, None) == "no bound"
    crossed = cl.interval_words(0.30, 0.14)
    assert "between" not in crossed and "+0.22" in crossed and "0.16" in crossed, crossed
    two = [cl.fill_point("2026-11-24T15:00:02.400+00:00", "2026-11-24T15:00:00.000+00:00", 0.0, fill_id=1, order_id="a"),
           cl.fill_point("2026-11-24T15:00:02.300+00:00", "2026-11-24T15:00:00.000+00:00", 0.0, fill_id=2, order_id="b")]
    reading = cl.assess(two)                                                  # leads 2.4 and 2.3 with no rest: the edges cross by 0.1
    assert reading.state == "fast" and reading.offset_lo_s > reading.offset_hi_s, "premise: the edges cross"
    level, text = cl.describe(reading)
    assert level == logging.ERROR and "2.40 to 2.30" not in text and "about 2.35 s" in text, text
    assert "between +2.40 and +2.30" not in cl.describe_recovery(reading)


# ============================================================================ guards on the source
def _module_ast() -> ast.Module:
    return ast.parse(MODULE.read_text(encoding="utf-8"))


def test_the_clock_alarm_reached_a_decision():
    """The module is stdlib plus the exchange calendar's zone. It imports nothing of the engine, the risk rules, the broker, the
    settings or any storage writer, names no order, and writes no SQL but SELECT."""
    imported = set()
    for node in ast.walk(_module_ast()):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    tbot_imports = {m for m in imported if m.startswith("tbot")}
    assert tbot_imports <= {"tbot.market_calendar"}, tbot_imports
    text = MODULE.read_text(encoding="utf-8")
    for word in ("submit(", "OrderIntent", "broker", "engine", "config_sync", "INSERT ", "UPDATE ", "DELETE ", "REPLACE ", "ATTACH ",
                 "DROP ", "CREATE ", "PRAGMA", "commit(", "executescript"):
        assert word not in text, f"the clock alarm names {word!r}"
    sql = [n.value for n in ast.walk(_module_ast()) if isinstance(n, ast.Constant) and isinstance(n.value, str)
           and n.value.lstrip().upper().startswith(("SELECT", "WITH"))]
    assert sql and all(s.lstrip().upper().startswith("SELECT") for s in sql), sql


def test_the_sidecar_clock_check_was_copied_into_the_bot():
    """The model sidecar's check compares a reply's HTTP ``Date`` header with the wall clock at arrival: 60 to 91 s on 6 of 7 days, one
    of them proved a right clock. The bot's alarm reads the ledger and nothing from the network."""
    imported = set()
    for node in ast.walk(_module_ast()):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported.isdisjoint({"httpx", "http", "urllib", "socket", "ssl", "requests", "subprocess", "ntplib", "asyncio"}), imported
    constants = {n.value for n in ast.walk(_module_ast()) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not {c for c in constants if c.strip().lower() in {"date", "headers"}}, constants
    for word in ("sntp ", "time.apple", "ntp.org", "tbot.llm", "egress"):
        assert word not in MODULE.read_text(encoding="utf-8").replace("`sntp`", ""), word


def test_the_alarms_believed_band_drifted_from_the_post_mortems():
    """The send time and the venue's stamp are believed to describe one order only inside the band the post-mortem uses: the stamp may be
    at most 60 s BEFORE the send time and at most 120 s AFTER it. The numbers are the post-mortem's, under this module's own names (a guard
    forbids any other module the post-mortem's names), so a drift between the two is caught here by reading both source texts."""
    pm = (SRC / "storage" / "postmortem.py").read_text(encoding="utf-8")
    host_lead = float(re.search(r"^MAX_HOST_LEAD_S = ([0-9.]+)", pm, re.M).group(1))
    send_to_fill = float(re.search(r"^MAX_SEND_TO_FILL_S = ([0-9.]+)", pm, re.M).group(1))
    assert (host_lead, send_to_fill) == (cl.LEAD_BELIEVED_MAX_S, cl.FILL_AFTER_SEND_BELIEVED_S)
    assert cl.why_not_a_point("2026-11-24T15:00:30.000+00:00", "2026-11-24T15:00:00.000+00:00") is None          # +30
    assert cl.why_not_a_point("2026-11-24T15:01:00.001+00:00", "2026-11-24T15:00:00.000+00:00") == cl.OUTSIDE_BAND     # +60.001
    assert cl.why_not_a_point("2026-11-24T15:00:00.000+00:00", "2026-11-24T15:02:00.000+00:00") is None          # -120
    assert cl.why_not_a_point("2026-11-24T15:00:00.000+00:00", "2026-11-24T15:02:00.001+00:00") == cl.OUTSIDE_BAND     # -120.001


def test_the_module_used_a_name_the_post_mortem_guard_reserves():
    """``tests/test_the_postmortem_host_clock_settlement.py`` fails the build when a module outside the two post-mortem modules names
    one of those identifiers. Read here as the same AST scan, so the failure is named in this file too."""
    reserved = {"USE_HOST_SEND_TIME", "host_sent_at", "_trusted_send_time", "_timing_by_order", "MAX_HOST_LEAD_S",
                "MAX_SEND_TO_FILL_S", "_WARNED_SEND_TIMES"}
    names = set()
    for node in ast.walk(_module_ast()):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.keyword) and node.arg:
            names.add(node.arg)
        elif isinstance(node, ast.alias):
            names.add(node.name)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
    assert not names & reserved, names & reserved


def test_the_fixture_stopped_being_the_real_fills():
    """Premise: the fixture holds the 20 real fills and reproduces the figures the operator's day review quotes (23 Nov: leads 5.41 to
    7.06 s; 24 Nov: -2.32 to -0.27 s)."""
    assert (len(DAY_23), len(DAY_24)) == (8, 12) and len(FIXTURE["fills"]) == 20
    leads23 = [cl.fill_point(r["sent_at"], r["filled_at"], r["rested_s"]).lead_s for r in DAY_23]
    leads24 = [cl.fill_point(r["sent_at"], r["filled_at"], r["rested_s"]).lead_s for r in DAY_24]
    assert (round(min(leads23), 2), round(max(leads23), 2)) == (5.41, 7.06)
    assert (round(min(leads24), 2), round(max(leads24), 2)) == (-2.32, -0.27)


# ============================================================================ the real writer, read back
def test_the_clock_check_read_what_the_adapter_wrote(tmp_path):
    """A real Webull adapter (a fake venue, a ticking host clock) places and fills an order; ``record_order`` writes it to a REAL
    migrated ledger with the adapter's own timing; the alarm reads that ledger. The test that types the shape of the payload beside the
    code that reads it cannot fail (LESSONS, 20 Nov): this one reads what the writer wrote."""
    from test_webull_broker import TRADING_TS, FakeVenue, Resp, broker, intent

    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import record_order

    class Ticking:
        def __init__(self, start):
            self.t = start

        def __call__(self):
            self.t = self.t + dt.timedelta(seconds=1)
            return self.t

    venue_stamp = (TRADING_TS + dt.timedelta(seconds=3.25)).astimezone(dt.UTC)           # the venue's clock: 3.25 s after the cycle
    row = {"order_status": "FILLED", "order_id": "WB-1", "filled_quantity": "1", "avg_filled_price": "1.40",
           "filled_time_at": venue_stamp.strftime("%Y-%m-%dT%H:%M:%S.") + f"{venue_stamp.microsecond // 1000:03d}Z"}
    b = broker(FakeVenue(details=[Resp({"orders": [row]})]), clock=Ticking(TRADING_TS + dt.timedelta(seconds=7)))
    order = b.submit(intent(), "entry|e2e")
    timing = b.order_timing(order.order_id)
    assert timing and timing["sent_at"] and timing["rested_s"] is not None

    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    assert record_order(conn, order, timing=timing)
    stored = conn.execute("SELECT filled_at FROM fill").fetchone()[0]
    assert dt.datetime.fromisoformat(stored).microsecond % 1000 == 0, "premise: the stored stamp is the venue's"

    reading = cl.HostClockWatch(conn).step(venue_stamp + dt.timedelta(minutes=5))
    sent = dt.datetime.fromisoformat(timing["sent_at"])
    expected = (sent - dt.datetime.fromisoformat(stored)).total_seconds()
    assert reading.fills == 1 and reading.orders == 1 and reading.state == "suspect", reading
    assert reading.offset_lo_s == pytest.approx(expected, abs=1e-3) and expected > 2.0
    assert reading.offset_hi_s == pytest.approx(expected + timing["rested_s"], abs=1e-3)
    conn.close()
