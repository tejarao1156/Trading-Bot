"""F16 fix round (24 Nov 2026), after the adversarial review (``REVIEW.md``: MERGE AFTER FIXES, no blocking finding).

F3: three behaviours that nothing pinned (the review's survivors M05, M06 and M18): the boot request's 15 s deadline, the lane's own cap
of six, and the gate's window judged at the SEND time. F4: a symbol that never answers kept every request at 1,200 bars for BOTH
symbols, a full-size request and a 15 s deadline every cycle of the session, and one WARNING a cycle. F5: a lane that only yields said nothing.

Every test is named after the mistake and was proved red by putting the defect back (``HANDOFF.md``, fix round).
"""
from __future__ import annotations

import datetime as dt
import itertools
import logging
import threading
import time

import pytest

import tbot.data.market_lane as ml
import tbot.data.webull_quotes as wq
from tbot.data.market_lane import (
    HISTORY_DEADLINE_FACTOR,
    MARKET_BARS_DEADLINE_S,
    OWN_CAP_PER_60S,
    SILENT_AFTER_CYCLES,
    SILENT_RETRY_S,
    MarketLaneGate,
    _WallDeadlineBatch,
)
from tbot.data.webull_bars import _BOOT_COUNT, _MIN_COUNT
from tests.test_market_bars_fetch import NOW, _group, _Market, _quotes
from tests.test_market_lane import DAY, Rig, et

AT = et(10, 30)


class _Keep(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)

    def lines(self, level: int | None = None, startswith: str = "") -> list[str]:
        return [r.getMessage() for r in self.records
                if (level is None or r.levelno == level) and r.getMessage().startswith(startswith)]


@pytest.fixture()
def keep():
    """The lane's own logger, so that a handler a ``build`` elsewhere removed cannot hide a line."""
    handler = _Keep()
    ml.log.addHandler(handler)
    old = ml.log.level
    ml.log.setLevel(logging.DEBUG)
    yield handler
    ml.log.removeHandler(handler)
    ml.log.setLevel(old)


# ============================================================================== F3
def test_the_boot_request_got_the_short_deadline():
    """A request for more than 200 bars (the boot history: 1,200 for two symbols) waits 15 s, not 8 s. With the
    factor at 1.0 a slow host abandons the boot request at 8 s, and because the count stays at 1,200 until an answer
    lands, every later try would be abandoned at 8 s too and the lane would never start."""
    assert MARKET_BARS_DEADLINE_S == 8.0 and HISTORY_DEADLINE_FACTOR == 15.0 / 8.0
    wall = _WallDeadlineBatch(object())
    assert wall._deadline_for(10) == 8.0 and wall._deadline_for(200) == 8.0
    assert wall._deadline_for(201) == 15.0 and wall._deadline_for(_BOOT_COUNT) == 15.0
    wall.room_s = 9.0                                  # still cut to the room left, less the second
    assert wall._deadline_for(_BOOT_COUNT) == 8.0
    wall.room_s = 30.0
    assert wall._deadline_for(_BOOT_COUNT) == 15.0 and wall._deadline_for(10) == 8.0


def test_a_slow_boot_request_was_abandoned_at_the_short_deadline(tmp_path):
    """The same, with real threads and small numbers: a request that takes 1.4 s is answered at the history deadline (1.0 s
    x 15/8 = 1.875 s) and abandoned at the short one (1.0 s)."""
    rig = Rig(tmp_path, deadline_s=1.0)
    real = rig.market.get_batch_history_bar

    def slow(*a, **k):
        time.sleep(1.4)
        return real(*a, **k)

    rig.market.get_batch_history_bar = slow            # type: ignore[method-assign]
    out = rig.cycle(et(10, 30))                        # the first request asks 1,200 bars: the long deadline
    assert out["answered"] is True, out
    assert rig.market.calls[0]["count"] == _BOOT_COUNT
    out = rig.cycle(et(10, 31))                        # then 10 bars: the short deadline abandons it
    assert out["answered"] is False and "no answer in 1.0 s" in (out["problem"] or ""), out
    for t in threading.enumerate():                    # the abandoned request records its call when it ends
        if t.name == "market-lane-bars":
            t.join(5)
    assert rig.market.calls[1]["count"] == _MIN_COUNT


def test_the_own_cap_of_the_lane_was_not_six(tmp_path):
    """Six sends in 60 s, no more. The other tests pass their own cap; nothing pinned the shipped one."""
    assert OWN_CAP_PER_60S == 6
    gate = MarketLaneGate(tmp_path / "rate")
    for k in range(OWN_CAP_PER_60S - 1):
        gate.sent(AT + dt.timedelta(seconds=k))
        assert gate.check(AT + dt.timedelta(seconds=10)) is None, f"held after {k + 1} sends"
    gate.sent(AT + dt.timedelta(seconds=5))
    held = gate.check(AT + dt.timedelta(seconds=10))
    assert held is not None and "own request window is spent" in held
    assert gate.check(AT + dt.timedelta(seconds=200)) is None      # a minute later it is free again


def test_a_send_was_counted_at_the_cycle_start_not_at_the_send_time():
    """The lane runs after the tick and is handed the cycle's START instant, but its request leaves later. The gate counts a
    send at the later of the cycle start and the wall clock, so that a send made 50 s into a slow cycle is still in the
    window 60 s after the SEND, not 60 s after the cycle began."""
    wall = [AT + dt.timedelta(seconds=50)]
    gate = MarketLaneGate(None, own_cap=1, clock=lambda: wall[0])
    assert gate.check(AT) is None
    gate.sent(AT)                                      # recorded at AT + 50 s (the wall clock), not at AT
    wall[0] = AT + dt.timedelta(seconds=100)           # 50 s after the send, 100 s after the cycle start
    held = gate.check(AT + dt.timedelta(seconds=10))
    assert held is not None and "window is spent" in held, "the send was counted at the cycle start"
    wall[0] = AT + dt.timedelta(seconds=112)           # 62 s after the send
    assert gate.check(AT + dt.timedelta(seconds=10)) is None


@pytest.mark.parametrize("clock", [lambda: (_ for _ in ()).throw(RuntimeError("no clock")),
                                   lambda: dt.datetime(2026, 11, 24, 10, 31),         # naive
                                   lambda: "soon", lambda: None,
                                   lambda: AT - dt.timedelta(hours=1)],               # behind the cycle
                         ids=["raises", "naive", "string", "none", "behind"])
def test_a_gate_clock_that_failed_was_used(clock):
    """A clock that raises, is naive, is not a time or runs behind the caller is not used: the window is judged at the cycle
    clock, which can only count more sends, never fewer."""
    gate = MarketLaneGate(None, own_cap=1, clock=clock)
    assert gate.check(AT) is None
    gate.sent(AT)
    assert "window is spent" in (gate.check(AT + dt.timedelta(seconds=5)) or "")
    assert gate.check(AT + dt.timedelta(seconds=61)) is None


# ============================================================================== F4
def test_a_symbol_that_never_answered_kept_every_request_at_1200_bars(tmp_path, keep):
    """QQQ's group is missing from every answer. Before: both symbols were asked for 1,200 bars in EVERY cycle of the session
    (390 full-size requests, a 15 s deadline each, and a WARNING a cycle). Now: the long history is asked until the symbol has
    missed ``SILENT_AFTER_CYCLES`` asked cycles, then only the short window, with ONE WARNING for the episode."""
    rig = Rig(tmp_path)
    rig.market.skip = {"QQQ"}
    for k in range(12):
        rig.cycle(et(10, 30 + k))
    counts = [c["count"] for c in rig.market.calls]
    assert counts == [_BOOT_COUNT] * SILENT_AFTER_CYCLES + [_MIN_COUNT] * (12 - SILENT_AFTER_CYCLES), counts
    assert len(rig.market.calls) == 12, "more than one request a cycle"
    assert len(rig.lines("SPY", "version")) > 60 and rig.lines("QQQ", "version") == []
    warned = keep.lines(logging.WARNING, "market lane: QQQ")
    assert len(warned) == 1 and "backing off" in warned[0] and "short window" in warned[0], warned
    assert keep.lines(logging.WARNING) == warned, "a second WARNING for the same episode"


def test_a_silent_symbol_was_never_asked_for_again(tmp_path, keep):
    """The back-off is not for ever: once every ``SILENT_RETRY_S`` the silent symbol is asked for its long history once; it
    stays silent (no new WARNING) when it still does not come."""
    rig = Rig(tmp_path)
    rig.market.skip = {"QQQ"}
    start = et(10, 0)
    probes: list[int] = []
    for k in range(75):
        before = len(rig.market.calls)
        rig.cycle(start + dt.timedelta(minutes=k))
        if k >= 4 and rig.market.calls[-1]["count"] == _BOOT_COUNT and len(rig.market.calls) > before:
            probes.append(k)
    assert 1 <= len(probes) <= 3, probes
    spacing = [b - a for a, b in itertools.pairwise(probes)]
    assert all(s * 60 >= SILENT_RETRY_S for s in spacing), (probes, spacing)
    assert SILENT_RETRY_S == 1800.0
    assert len(keep.lines(logging.WARNING, "market lane: QQQ")) == 1


def test_a_symbol_that_came_back_kept_its_back_off(tmp_path, keep):
    """The symbol answers again: its bars are recorded, the back-off ends, the next request is short, and one INFO says so.
    A second silence is a second episode with its own WARNING."""
    rig = Rig(tmp_path)
    rig.market.skip = {"QQQ"}
    start = et(10, 0)
    for k in range(10):
        rig.cycle(start + dt.timedelta(minutes=k))
    assert rig.lines("QQQ", "version") == []
    rig.market.skip = set()
    k = 10
    while len(keep.lines(logging.INFO, "market lane: QQQ delivers again")) == 0 and k < 60:
        rig.cycle(start + dt.timedelta(minutes=k))
        k += 1
    assert keep.lines(logging.INFO, "market lane: QQQ delivers again"), "the symbol never came back"
    assert rig.lines("QQQ", "version"), "the symbol that came back recorded nothing"
    n = len(rig.market.calls)
    rig.cycle(start + dt.timedelta(minutes=k))
    rig.cycle(start + dt.timedelta(minutes=k + 1))
    assert [c["count"] for c in rig.market.calls[n:]] == [_MIN_COUNT, _MIN_COUNT]
    rig.market.skip = {"QQQ"}
    for j in range(2, 8):
        rig.cycle(start + dt.timedelta(minutes=k + j))
    assert len(keep.lines(logging.WARNING, "market lane: QQQ")) == 2


def test_a_missing_group_was_warned_every_cycle(tmp_path):
    """At the request layer: the answer that names SPY and not QQQ is said ONCE per episode (WARNING), not once a cycle, and
    the symbol's return is said once (INFO)."""
    seen: list[tuple[int, str]] = []

    class _H(logging.Handler):
        def emit(self, record):
            seen.append((record.levelno, record.getMessage()))

    h = _H(level=logging.DEBUG)
    wq.log.addHandler(h)
    old = wq.log.level
    wq.log.setLevel(logging.DEBUG)
    try:
        only_spy = {"result": [_group("SPY", [500.0, 500.5])]}
        both = {"result": [_group("SPY", [500.0, 500.5]), _group("QQQ", [400.0, 400.4])]}
        market = _Market(only_spy)
        q, _m, _c = _quotes(market)
        for _ in range(6):
            q.market_bars_fetch(("SPY", "QQQ"), 10, now=NOW)
        market.answer = both
        q.market_bars_fetch(("SPY", "QQQ"), 10, now=NOW)
        market.answer = only_spy
        for _ in range(3):
            q.market_bars_fetch(("SPY", "QQQ"), 10, now=NOW)
    finally:
        wq.log.removeHandler(h)
        wq.log.setLevel(old)
    warned = [m for lv, m in seen if lv == logging.WARNING and "holds no group named QQQ" in m]
    back = [m for lv, m in seen if lv == logging.INFO and "QQQ" in m and "answer names" in m]
    assert len(warned) == 2, warned                    # two episodes, one WARNING each
    assert len(back) == 1, back


def test_a_restart_asked_the_long_history_for_a_symbol_that_had_stored_bars(tmp_path):
    """After a restart the books seed from disk. A symbol with stored bars needs only the minutes since its newest bar (plus
    three), not the 1,200-bar history; the long history is for a symbol with NO stored bars. (The first request of a boot
    asked 1,200 bars for both symbols whatever the disk held.)"""
    first = Rig(tmp_path)
    for k in range(6):
        first.cycle(et(10, 30 + k))
    assert first.lines("SPY", "final") and first.lines("QQQ", "final")

    restarted = Rig(tmp_path)                          # a new process: new books over the same folder
    restarted.cycle(et(10, 40))
    count = restarted.market.calls[0]["count"]
    assert _MIN_COUNT <= count < 40, count

    # a symbol with no stored bars at all: the long history, for the one request that carries both
    for path in (tmp_path / "bars").glob("webull-QQQ-*.jsonl"):
        path.unlink()
    again = Rig(tmp_path)
    again.cycle(et(10, 41))
    assert again.market.calls[0]["count"] == _BOOT_COUNT


def test_a_restart_after_days_asked_less_than_the_history_it_needed(tmp_path):
    """The stored bars are three days old: the gap is longer than the venue's window, so the request is the full 1,200 (the
    count is clamped, never larger)."""
    first = Rig(tmp_path)
    for k in range(6):
        first.cycle(et(10, 30 + k, day=DAY))
    later = Rig(tmp_path)
    later.cycle(et(10, 30, day=dt.date(2026, 11, 27)))
    assert later.market.calls[0]["count"] == _BOOT_COUNT


def test_the_first_book_was_the_one_that_chose_the_count(tmp_path):
    """The batch size is the reader's, not the first book's: a first book (SPY) that never delivered asks 1,200 for itself
    for ever, and that is exactly the silent symbol's mistake over again when the silent symbol is the FIRST one."""
    rig = Rig(tmp_path)
    rig.market.skip = {"SPY"}
    for k in range(8):
        rig.cycle(et(10, 30 + k))
    counts = [c["count"] for c in rig.market.calls]
    assert counts[SILENT_AFTER_CYCLES:] == [_MIN_COUNT] * (8 - SILENT_AFTER_CYCLES), counts


# ============================================================================== F5
def test_a_lane_that_yielded_for_lack_of_room_said_nothing(tmp_path, keep):
    """Under two seconds of room the lane sends nothing. It says so ONCE for the episode (INFO), and once when it asks again."""
    rig = Rig(tmp_path)
    for k in range(5):
        rig.cycle(et(10, 30 + k), room_s=1.0)
    said = keep.lines(logging.INFO, "market lane: not asking")
    assert len(said) == 1 and "of the cycle is left" in said[0], said
    assert keep.lines(logging.INFO, "market lane: asking again") == []
    rig.cycle(et(10, 35))
    back = keep.lines(logging.INFO, "market lane: asking again")
    assert len(back) == 1 and "5 cycle(s)" in back[0], back
    for k in range(3):
        rig.cycle(et(10, 36 + k), room_s=0.5)
    assert len(keep.lines(logging.INFO, "market lane: not asking")) == 2
    assert rig.market.calls and len(rig.market.calls) == 1


def test_a_lane_that_only_yielded_said_nothing(tmp_path, keep):
    """The gate says no (the TSLA chain is held) for several cycles: ONE INFO naming the reason, and one when it resumes."""
    state = {"hold": "3 consecutive failures on the shared reader"}
    rig = Rig(tmp_path, chain_hold=lambda: state["hold"])
    for k in range(4):
        rig.cycle(et(10, 30 + k))
    said = keep.lines(logging.INFO, "market lane: not asking")
    assert len(said) == 1 and "the TSLA chain is held" in said[0], said
    state["hold"] = None
    rig.cycle(et(10, 34))
    assert len(keep.lines(logging.INFO, "market lane: asking again")) == 1


def test_an_episode_that_spanned_the_close_was_said_again_the_next_morning(tmp_path, keep):
    """The session's end ends the episode silently (no resume line at 16:05): the next morning's first yield is a new episode."""
    rig = Rig(tmp_path)
    rig.cycle(et(15, 0), room_s=1.0)
    rig.cycle(et(15, 1), room_s=1.0)
    rig.cycle(et(18, 0))                               # outside the session: nothing, and the episode is over
    assert keep.lines(logging.INFO, "market lane: asking again") == []
    rig.cycle(et(9, 31, day=dt.date(2026, 11, 25)), room_s=1.0)
    assert len(keep.lines(logging.INFO, "market lane: not asking")) == 2
