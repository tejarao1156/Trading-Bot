"""F-N4 step 1 (21 Nov 2026): a record of the chain read's timing, written one night BEFORE any wall.

THE MISTAKE. On 18 Nov at 15:03 ET one chain read took 103.9 s and stopped the loop for 118 s. No
thread wrote a line. Nobody can say whether the whole process paused or requests were slow: three
requests failed in the same second, which fits both. No per-request time exists anywhere.

THE RECORD (record only). Per read, one INFO line ``webull_chain: snapshot timing: ...`` with the
read seconds, the pool seconds, the per-request seconds and the slowest request, and the wake lag:
the dispatcher's blocking wait is cut into 1 s slices, and a slice that returns late means no thread
of the process ran (``wall`` tells a sleep from a pause). It sends no request, changes no decision
and edits no existing line. ``CHAIN_TIMING_RECORD`` False is the plain code (no proxy, no line, the
plain wait).

These tests prove: the line is right and parseable by nobody else's pattern; every OTHER line of a
read is identical with the record on and off; no request is added; a fault in the record cannot
change a book; the sliced wait returns what the plain wait returns and does not spin on an empty
set; a pause is told from a slow request; unmeasured is never printed as zero.
"""
from __future__ import annotations

import ast
import concurrent.futures as cf
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import tbot.data.webull_chain as wc
from tbot.data.chain_router import SourceNotDue
from tbot.data.webull_chain import WebullChainBuilder
from tests.test_held_read_through_timeout_pause import consumer_hits
from tests.test_the_open_time_breaker import _Clock
from tests.test_webull_chain_builder import (
    EXPIRY,
    VendorAnswer,
    _q,
    _raw,
    _stock,
)
from tests.test_webull_chain_builder import NOW as BOOK_NOW
from tests.test_webull_chain_concurrency import (
    NOW,
    Att,
    OrderedFake,
    ScriptReader,
    _ask,
    _builder,
    _said,
    _sim,
    _syms,
    _used,
)

LOGGER = "tbot.data.webull_chain"
TIMING = "webull_chain: snapshot timing:"
WARN = "webull_chain: the dispatcher's wait returned"
TIMING_TEMPLATE = re.compile(
    r"webull_chain: snapshot timing: read \d+\.\d\ds, pool (?:\d+\.\d\ds|n/a), "
    r"requests \d+ \(failed (?:\d+|n/a)\), "
    r"request seconds (?:p50 \d+\.\d\d p90 \d+\.\d\d max \d+\.\d\d|none), "
    r"slowest (?:ticket \d+ of \d+ \(\d+ symbols, [a-z_]+, attempt \d+, sent \+\d+\.\ds\)|none), "
    r"over 5s \d+, wake samples \d+ lag max (?:\d+\.\d\ds|none) wall (?:\d+\.\d\ds|none) late \d+")
WARN_TEMPLATE = re.compile(
    r"webull_chain: the dispatcher's wait returned \d+\.\ds late \(wall clock \d+\.\ds late\); "
    r"the process did not run for about that long \(a pause or a sleep\)")


class HangReader(ScriptReader):
    """``hang`` is a request that times out after ``hang_s`` seconds; the rest answer."""

    def __init__(self, script, *, hang_s=98.0, **kw):
        super().__init__(script, **kw)
        self.hang_s = hang_s

    def snapshot_attempt(self, batch):
        n = self._next()
        with self._lock:
            self.calls.append(list(batch))
        kind = self.script(n, batch)
        if kind == "hang":
            return Att({}, timed_out=True, took_s=self.hang_s, label=n, kind="timeout",
                       error=TimeoutError())
        return Att(self._answers(batch), took_s=self.took_s, label=n)


def _timing_lines(caplog):
    return _said(caplog, TIMING)


# ============================================================ the line
def test_a_hundred_second_read_left_no_record_of_its_slowest_request(tmp_path, caplog):
    """Ten batches, six in flight; two of them hang 98 s (the 18 Nov shape: three of nine). The
    line names the slowest request, its seconds and the count over 5 s."""
    clock = _Clock(t=0.0)
    reader = HangReader(lambda n, batch: "hang" if n in (2, 4) else "ok", clock=clock)
    b = _builder(reader, tmp_path, concurrency=6, clock=clock)
    _sim(b, clock, lambda r: r.took_s)
    b._timing = wc._ReadTiming(clock())
    _got, asked = _ask(b, _syms(200), clock=clock, budget=10.0)
    assert len(asked) >= 100
    with caplog.at_level(logging.INFO, logger=LOGGER):
        b._log_snapshot_timing(0.0)
    (line,) = _timing_lines(caplog)
    assert TIMING_TEMPLATE.fullmatch(line), line
    assert "max 98.00" in line and "over 5s 2" in line, line
    assert re.search(r"slowest ticket (2|4) of \d+ \(20 symbols, timeout, attempt 1, sent \+0\.0s\)",
                     line), line
    assert "(failed 2)" in line


def test_the_timing_line_was_unmeasured_but_printed_as_zero(tmp_path, caplog):
    """No wake slice timed out (the simulated lanes have no wait to time): the lag is ``none``, not
    ``0.00``. The serial path measured no request: ``pool n/a``, ``request seconds none``."""
    clock = _Clock(t=0.0)
    reader = ScriptReader(clock=clock)
    b = _builder(reader, tmp_path, concurrency=6, clock=clock)
    _sim(b, clock, lambda r: r.took_s)
    b._timing = wc._ReadTiming(clock())
    _ask(b, _syms(60), clock=clock)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        b._log_snapshot_timing(0.0)
    (line,) = _timing_lines(caplog)
    assert TIMING_TEMPLATE.fullmatch(line) and "wake samples 0 lag max none wall none late 0" in line

    caplog.clear()
    serial = _builder(ScriptReader(clock=clock), tmp_path / "serial", concurrency=1, clock=clock)
    serial._timing = wc._ReadTiming(clock())
    _ask(serial, _syms(40), clock=clock)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        serial._log_snapshot_timing(clock() - 2.0)
    (line,) = _timing_lines(caplog)
    assert TIMING_TEMPLATE.fullmatch(line), line
    assert "pool n/a" in line and "request seconds none" in line and "slowest none" in line, line
    assert "(failed n/a)" in line, "an unmeasured failure count was printed as a number"


def _timed_line(b, caplog):
    with caplog.at_level(logging.INFO, logger=LOGGER):
        b._log_snapshot_timing(0.0)
    (line,) = _timing_lines(caplog)
    assert TIMING_TEMPLATE.fullmatch(line), line
    return line


def test_a_request_second_was_counted_from_the_start_of_the_read(tmp_path, caplog):
    """V12 of the verifier. "request seconds" are the seconds from a request's SEND to its pickup, not
    from the start of the read: with two lanes and six batches of 0.8 s each, the later requests are
    sent at +0.8 s and +1.6 s, and every one of them is 0.80 s, not 1.6 s or 2.4 s."""
    clock = _Clock(t=0.0)
    reader = ScriptReader(clock=clock)
    b = _builder(reader, tmp_path, concurrency=2, clock=clock)
    _sim(b, clock, lambda r: r.took_s)
    b._timing = wc._ReadTiming(clock())
    _ask(b, _syms(120), clock=clock, budget=60.0)
    line = _timed_line(b, caplog)
    assert "requests 6 (failed 0)" in line, line
    assert "request seconds p50 0.80 p90 0.80 max 0.80" in line, line


def test_an_empty_answer_was_counted_as_a_failed_request(tmp_path, caplog):
    """V14. ``(failed N)`` counts the requests that did not answer (a timeout, a worker that raised,
    a refusal). A request the venue ANSWERED with nothing in it is not a failure."""
    clock = _Clock(t=0.0)
    reader = ScriptReader(lambda n, batch: {2: "empty", 3: "timeout"}.get(n, "ok"), clock=clock)
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock, lambda r: r.took_s)
    b._timing = wc._ReadTiming(clock())
    _ask(b, _syms(80), clock=clock, budget=60.0)
    line = _timed_line(b, caplog)
    assert "(failed 1)" in line, line


def test_the_pool_seconds_were_the_last_pool_and_not_the_sum(tmp_path, caplog):
    """V16. A read opens the pool for each of its passes (the hot band, the warm tier ...). ``pool`` is
    the SUM of their seconds: two passes of 0.8 s are 1.60 s, not 0.80 s."""
    clock = _Clock(t=0.0)
    reader = ScriptReader(clock=clock)
    b = _builder(reader, tmp_path, concurrency=2, clock=clock)
    _sim(b, clock, lambda r: r.took_s)
    b._timing = wc._ReadTiming(clock())
    _ask(b, _syms(40), clock=clock, budget=60.0)
    _ask(b, _syms(40), clock=clock, budget=60.0)
    line = _timed_line(b, caplog)
    assert "pool 1.60s" in line and "requests 4 (failed 0)" in line, line


def test_the_second_reads_line_carried_the_first_reads_requests(tmp_path, caplog):
    """V17. The record is reset at the top of every read: the second read's line counts the second
    read's requests (the ticket count after ``of`` equals ``requests``), not a running total of the
    night."""
    b, _reader = _book(tmp_path, "twice", 6)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert b.fetch(BOOK_NOW) is not None
        assert b.fetch(BOOK_NOW + dt_seconds(120)) is not None
    lines = _timing_lines(caplog)
    assert len(lines) == 2, lines
    for line in lines:
        asked = int(re.search(r"requests (\d+) ", line).group(1))
        sent = int(re.search(r"slowest ticket \d+ of (\d+) ", line).group(1))
        assert asked == sent, ("the line counted requests that were not this read's", line)


def test_the_timing_line_matched_the_quality_monitor_or_the_digest(tmp_path, caplog):
    """Every parser of the log (monitor, board, digest, ``why_no_order.sh``, the scripts) ignores
    the new lines: the template's two shapes, a real line, and the wake-lag WARNING."""
    texts = [
        "webull_chain: snapshot timing: read 9.84s, pool 8.12s, requests 22 (failed 2), request "
        "seconds p50 0.91 p90 2.43 max 3.10, slowest ticket 14 of 22 (20 symbols, timeout, attempt "
        "1, sent +4.2s), over 5s 0, wake samples 9 lag max 0.02s wall 0.02s late 0",
        "webull_chain: snapshot timing: read 3.10s, pool n/a, requests 2 (failed n/a), request "
        "seconds none, slowest none, over 5s 0, wake samples 0 lag max none wall none late 0",
        "webull_chain: the dispatcher's wait returned 91.2s late (wall clock 91.3s late); the "
        "process did not run for about that long (a pause or a sleep)",
    ]
    for text in texts:
        assert consumer_hits(text) == [], (text, consumer_hits(text))
    assert TIMING_TEMPLATE.fullmatch(texts[0]) and TIMING_TEMPLATE.fullmatch(texts[1])
    assert WARN_TEMPLATE.fullmatch(texts[2])
    # and the real line of a real read
    b, _reader = _fetch_book(tmp_path, "mon", 6)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert b.fetch(BOOK_NOW) is not None
    (line,) = _timing_lines(caplog)
    assert TIMING_TEMPLATE.fullmatch(line), line
    assert consumer_hits(line) == [], consumer_hits(line)


# ============================================================ the real read
def _book(tmp_path, sub, concurrency, *, clock=None, **reader_kw):
    rows, answers = [], {}
    stamp = BOOK_NOW - dt_seconds(2)
    for strike in [60 + 0.5 * i for i in range(161)]:
        for right in ("C", "P"):
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50, iv=0.76), stamp)
    reader = OrderedFake(listing_pages=[rows], answers=answers,
                         stock=_stock({"t": BOOK_NOW}), **reader_kw)
    (tmp_path / sub).mkdir()
    kw = {} if clock is None else {"clock": clock}
    b = WebullChainBuilder(
        reader, tmp_path / sub, rate_ledger_dir=tmp_path / sub / "rate",
        concurrency=concurrency, wall_clock=lambda: BOOK_NOW, **kw)
    return b, reader


def dt_seconds(n):
    import datetime as dt

    return dt.timedelta(seconds=n)


def _fetch_book(tmp_path, sub, concurrency, **reader_kw):
    return _book(tmp_path, sub, concurrency, **reader_kw)


def test_a_real_read_wrote_no_timing_or_two(tmp_path, caplog):
    """One line a read that sent option requests, with the same request count as the R4 read line,
    and the router's second call with the same ``now`` writes nothing."""
    b, _reader = _book(tmp_path, "one", 6)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert b.fetch(BOOK_NOW) is not None
        assert b.fetch(BOOK_NOW) is not None          # the memo: no second read, no second line
    (line,) = _timing_lines(caplog)
    (read_line,) = _said(caplog, "option snapshots this read")
    requests = int(re.search(r"requests (\d+)$", read_line).group(1))
    assert f"requests {requests} (failed 0)" in line, (line, read_line)
    assert re.search(r"pool \d+\.\d\ds", line), line


def test_a_slow_read_with_no_request_wrote_no_timing_line(tmp_path, caplog):
    """A read that sent no option request and took under 15 s writes nothing (the breaker open is
    ``SourceNotDue``, nothing was asked); one that took over 15 s writes a line with ``requests 0``
    (the engine's own "over budget" line says only the total)."""
    clock = _Clock(t=0.0)
    reader = ScriptReader(clock=clock)
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        clock.t = 3.0
        b._log_snapshot_timing(0.0)
        assert _timing_lines(caplog) == []
        clock.t = 20.0
        b._log_snapshot_timing(0.0)
    (line,) = _timing_lines(caplog)
    assert TIMING_TEMPLATE.fullmatch(line) and "read 20.00s" in line and "requests 0 (failed 0)" in line

    caplog.clear()
    broken = ScriptReader()
    broken.breaker = "api.webull.com: breaker open (20s)"
    b2 = _builder(broken, tmp_path / "open", concurrency=3)
    with caplog.at_level(logging.INFO, logger=LOGGER), pytest.raises(SourceNotDue):
        b2.fetch(NOW)
    assert _timing_lines(caplog) == []


# ============================================================ nothing else changed
_NUMBERS = re.compile(r"\d+\.\d+|\b\d+s\b")


def _other_lines(caplog):
    new = (TIMING, WARN)
    return [_NUMBERS.sub("#", r.getMessage()) for r in caplog.records
            if r.name == LOGGER and not r.getMessage().startswith(new)]


def test_the_timing_record_changed_another_chain_line(tmp_path, caplog, monkeypatch):
    """The same read, the same data, with the record on and off: every other ``webull_chain``
    message is identical (floats and ages masked), in the same order, and the book is the same.
    The monitor's READ_OK line, the R4 read line and the priority line are among them."""
    outputs = {}
    for label, on in (("on", True), ("off", False)):
        monkeypatch.setattr(wc, "CHAIN_TIMING_RECORD", on)
        b, reader = _book(tmp_path, label, 6, stall="first")
        caplog.clear()
        with caplog.at_level(logging.DEBUG, logger=LOGGER):
            book = b.fetch(BOOK_NOW)
        assert book is not None
        outputs[label] = (_other_lines(caplog), sorted(q.occ_symbol for q in book.quotes),
                          len(reader.attempts),
                          bool(_timing_lines(caplog)))
    assert outputs["on"][3] is True and outputs["off"][3] is False
    assert outputs["on"][0] == outputs["off"][0], "a chain line changed with the record on"
    assert outputs["on"][1] == outputs["off"][1], "the book changed with the record on"
    assert outputs["on"][2] == outputs["off"][2], "a request was added or dropped by the record"
    assert any(m.startswith("webull_chain: hot ") for m in outputs["on"][0])


def test_the_timing_record_sent_a_request(tmp_path):
    """Requests, limiter counts and answers are equal with the record on and off (simulated
    lanes: the same dispatcher code, the clock moved by hand)."""
    results = {}
    for label, on in (("on", True), ("off", False)):
        old = wc.CHAIN_TIMING_RECORD
        wc.CHAIN_TIMING_RECORD = on
        try:
            clock = _Clock(t=0.0)
            reader = HangReader(lambda n, batch: "hang" if n == 3 else "ok", clock=clock)
            b = _builder(reader, tmp_path / label, concurrency=6, clock=clock)
            _sim(b, clock, lambda r: r.took_s)
            got, asked = _ask(b, _syms(160), clock=clock)
            results[label] = (sorted(got), asked, len(reader.calls), _used(b), reader.settled)
        finally:
            wc.CHAIN_TIMING_RECORD = old
    assert results["on"] == results["off"]


def test_the_timing_record_changed_the_breakers_send_order_counting(tmp_path):
    """R4's rule: outcomes are counted in the order the requests were SENT, whatever order they
    arrive. With the record on the settle order is still the ticket order, and a request that
    timed out behind one that answered is counted after it."""
    for on in (True, False):
        old = wc.CHAIN_TIMING_RECORD
        wc.CHAIN_TIMING_RECORD = on
        try:
            clock = _Clock(t=0.0)
            reader = HangReader(lambda n, batch: "hang" if n == 1 else "ok", hang_s=3.0, clock=clock)
            b = _builder(reader, tmp_path / str(on), concurrency=4, clock=clock)
            _sim(b, clock, lambda r: r.took_s)
            _ask(b, _syms(80), clock=clock)
            assert reader.settled == sorted(reader.settled), reader.settled
            assert reader.settled[0] == 1
        finally:
            wc.CHAIN_TIMING_RECORD = old


# ============================================================ a fault in the record
class _Lanes:
    """Whatever the builder's lanes are: ``start`` returns a future, ``wait_first`` the done set."""

    def __init__(self, result):
        self.fut = cf.Future()
        self.fut.set_result(result)
        self.closed = False

    def start(self, fn, *args):
        return self.fut

    def wait_first(self, futures):
        return {self.fut}

    def close(self):
        self.closed = True


def test_a_recorder_fault_changed_the_read():
    """Every method of the recorder returns exactly what the wrapped call returned; its own
    bookkeeping sits inside try/except. A clock that raises and a result that raises lose a sample
    and nothing else."""
    sink = wc._ReadTiming(0.0)

    def boom():
        raise ZeroDivisionError

    for clock in (boom, lambda: 5.0):
        inner = _Lanes(result=object())          # no ``kind``, no ``answers``
        lanes = wc._TimedLanes(inner, clock, sink)
        fut = lanes.start(lambda b: b, ["A", "B"])
        assert fut is inner.fut
        assert lanes.wait_first({fut}) == {inner.fut}
        lanes.close()
        assert inner.closed is True
    inner = _Lanes(result=None)
    inner.fut = cf.Future()
    inner.fut.set_exception(RuntimeError("a worker raised"))
    lanes = wc._TimedLanes(inner, lambda: 1.0, sink)
    assert lanes.start(lambda b: b, ["A"]) is inner.fut
    assert lanes.wait_first({inner.fut}) == {inner.fut}


def test_a_timing_fault_stopped_the_read(tmp_path, caplog, monkeypatch):
    """The line itself raising (a bad format, a bad number) costs the line and nothing else: the
    read ships its book, and one WARNING says the line could not be written."""
    def boom(self, elapsed):
        raise ValueError("format")

    monkeypatch.setattr(wc.WebullChainBuilder, "_snapshot_timing_text", boom)
    b, _reader = _book(tmp_path, "boom", 6)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert b.fetch(BOOK_NOW) is not None
    assert _timing_lines(caplog) == []
    (warn,) = _said(caplog, "could not write the snapshot timing line")
    assert consumer_hits(warn) == [], consumer_hits(warn)


# ============================================================ the wait
class _Clocks:
    """A monotonic and a wall clock moved by hand."""

    def __init__(self):
        self.m = 0.0
        self.w = 0.0

    def now(self):
        return self.m

    def wall(self):
        return self.w


def test_a_process_pause_looked_like_a_slow_request(caplog):
    """A slice of the dispatcher's wait that returns 90 s late is the whole process not running.
    It is counted as a late wake and written as one WARNING with the exact words; a slice that
    returns 0.4 s late is not."""
    clocks = _Clocks()
    fut = cf.Future()
    slices = iter([("late", 91.0), ("ok", 1.4), ("done", 0.2)])

    def waiter(futures, timeout=None, return_when=None):
        kind, took = next(slices)
        clocks.m += took
        clocks.w += took
        if kind == "done":
            fut.set_result(1)
            return {fut}, set()
        return set(), {fut}

    lanes = wc._ThreadLanes(1, tick_s=1.0, now=clocks.now, wall=clocks.wall, waiter=waiter)
    try:
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert lanes.wait_first({fut}) == {fut}
    finally:
        lanes.close()
    samples, lag_max, wall_max, late = lanes.wake_report()
    assert samples == 2 and late == 1
    assert lag_max == pytest.approx(90.0) and wall_max == pytest.approx(90.0)
    (warn,) = _said(caplog, WARN)
    assert warn == ("webull_chain: the dispatcher's wait returned 90.0s late (wall clock 90.0s late); "
                    "the process did not run for about that long (a pause or a sleep)")
    assert WARN_TEMPLATE.fullmatch(warn)


def test_a_pause_that_ended_with_an_answer_left_no_late_wake(caplog):
    """S1 of the review of 22 Nov 2026. A slice that returns late TOGETHER with a finished request
    is a late wake: that is the shape of 18 Nov (the silence ended and three requests failed in
    the same second). ``wait_first`` returned before it sampled such a slice, so the line said "no
    lag, slowest request about 4.6 s, timeout", which reads as slow requests when the whole process
    had stopped. Every slice is timed; this one is 89 s late on both clocks."""
    clocks = _Clocks()
    fut = cf.Future()

    def waiter(futures, timeout=None, return_when=None):
        clocks.m += 90.0
        clocks.w += 90.0
        fut.set_result(1)
        return {fut}, set()

    lanes = wc._ThreadLanes(1, tick_s=1.0, now=clocks.now, wall=clocks.wall, waiter=waiter)
    try:
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert lanes.wait_first({fut}) == {fut}
    finally:
        lanes.close()
    samples, lag_max, wall_max, late = lanes.wake_report()
    assert samples == 1 and late == 1, (samples, late)
    assert lag_max == pytest.approx(89.0) and wall_max == pytest.approx(89.0)
    (warn,) = _said(caplog, WARN)
    assert WARN_TEMPLATE.fullmatch(warn), warn


def test_an_answer_inside_its_tick_was_counted_as_a_late_wake(caplog):
    """The other side of S1: a slice that ends on a completion INSIDE its tick has no lag. It is
    not a sample (no wake was due) and not a late wake, so the fix adds no false positive, and an
    empty set of futures (the plain wait returns at once) is not a sample either."""
    clocks = _Clocks()
    fut = cf.Future()

    def waiter(futures, timeout=None, return_when=None):
        clocks.m += 0.3
        clocks.w += 0.3
        if futures:
            fut.set_result(1)
            return {fut}, set()
        return set(), set()

    lanes = wc._ThreadLanes(1, tick_s=1.0, now=clocks.now, wall=clocks.wall, waiter=waiter)
    try:
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert lanes.wait_first({fut}) == {fut}
            assert lanes.wait_first(set()) == set()
    finally:
        lanes.close()
    assert lanes.wake_report() == (0, None, None, 0)
    assert _said(caplog, WARN) == []


_STOPPED_CHILD = r"""
import json, socket, sys
sys.path.insert(0, sys.argv[2])
import tbot.data.webull_chain as wc
print(wc.__file__, flush=True)
out = []
for _ in range(int(sys.argv[1])):
    lanes = wc._ThreadLanes(1, tick_s=0.1)
    a, b = socket.socketpair()
    a.settimeout(0.5)
    fut = lanes.start(a.recv, 1)
    print("ready", flush=True)
    lanes.wait_first({fut})
    out.append(lanes.wake_report())
    lanes.close()
    a.close()
    b.close()
print(json.dumps(out), flush=True)
"""


@pytest.mark.skipif(not hasattr(signal, "SIGSTOP"), reason="needs SIGSTOP")
def test_a_stopped_process_left_no_late_wake_in_the_record():
    """S1 against a real process, no network: a child runs the real ``_ThreadLanes`` over one
    request (a socket read with a 0.5 s timeout); the parent stops it with SIGSTOP 0.02 s in, for
    0.9 s, so the request's own timeout passes while the process is stopped. When the child wakes,
    the slice and the request finish together, in either order. With the old loop the late wake was
    missed in about a quarter of the trials (3 of 12 in the review's probe); every trial must record
    it."""
    src = str(Path(wc.__file__).resolve().parents[2])
    trials = 12
    child = subprocess.Popen([sys.executable, "-c", _STOPPED_CHILD, str(trials), src],
                             stdout=subprocess.PIPE, text=True, env=dict(os.environ))
    try:
        assert Path(child.stdout.readline().strip()).resolve() == Path(wc.__file__).resolve()
        for _ in range(trials):
            assert child.stdout.readline().strip() == "ready"
            time.sleep(0.02)
            os.kill(child.pid, signal.SIGSTOP)
            time.sleep(0.9)
            os.kill(child.pid, signal.SIGCONT)
        reports = json.loads(child.stdout.readline())
        child.wait(timeout=10)
    finally:
        if child.poll() is None:
            os.kill(child.pid, signal.SIGCONT)
            child.kill()
    missed = [r for r in reports if not (r[0] >= 1 and r[1] is not None and r[1] >= 0.4)]
    assert not missed, f"{len(missed)} of {trials} stops left no late wake in the record: {missed}"


def test_the_record_off_still_wrapped_the_lanes_in_the_proxy(tmp_path, monkeypatch):
    """T10 of the review. "``CHAIN_TIMING_RECORD`` False is the plain code" includes no proxy around
    the lanes: with the record off ``_ask_parallel`` uses the lanes as they are. (The proxy is
    behaviour-neutral, so only a test of the wiring can keep this true.)"""
    made = []

    class Spy(wc._TimedLanes):
        def __init__(self, *a, **kw):
            made.append(1)
            super().__init__(*a, **kw)

    monkeypatch.setattr(wc, "_TimedLanes", Spy)
    for on, expected in ((False, 0), (True, 1)):
        monkeypatch.setattr(wc, "CHAIN_TIMING_RECORD", on)
        made.clear()
        clock = _Clock(t=0.0)
        reader = HangReader(lambda n, batch: "ok", clock=clock)
        b = _builder(reader, tmp_path / str(on), concurrency=3, clock=clock)
        _sim(b, clock, lambda r: r.took_s)
        _ask(b, _syms(40), clock=clock)
        assert len(made) == expected, (on, made)


def test_a_sleep_looked_like_a_pause():
    """The monotonic clock stops while the Mac sleeps; the wall clock does not. A late wall clock
    with a monotonic lag of 0 is a sleep: both columns are kept so the two can be told apart."""
    clocks = _Clocks()
    fut = cf.Future()
    steps = iter(["late", "done"])

    def waiter(futures, timeout=None, return_when=None):
        if next(steps) == "late":
            clocks.m += 1.0
            clocks.w += 3601.0
            return set(), {fut}
        fut.set_result(1)
        return {fut}, set()

    lanes = wc._ThreadLanes(1, tick_s=1.0, now=clocks.now, wall=clocks.wall, waiter=waiter)
    try:
        lanes.wait_first({fut})
    finally:
        lanes.close()
    samples, lag_max, wall_max, late = lanes.wake_report()
    assert samples == 1 and late == 1 and lag_max == pytest.approx(0.0)
    assert wall_max == pytest.approx(3600.0)


def test_the_sliced_wait_returned_a_different_set():
    """Real threads, a short tick: ``wait_first`` returns what the plain wait returns (the done
    futures, at least one), for random completion times, and returns at once for an empty set (the
    plain wait does; a loop that waited for ``done`` only would spin for ever)."""
    import random

    rng = random.Random(7)
    for _ in range(15):
        lanes = wc._ThreadLanes(4, tick_s=0.01)
        try:
            futs = {lanes.start(time.sleep, rng.choice((0.0, 0.03, 0.06, 0.09))) for _ in range(4)}
            done = lanes.wait_first(futs)
            assert done and all(f.done() for f in done) and done <= futs
            plain, _ = cf.wait(futs, return_when=cf.FIRST_COMPLETED)
            assert done <= {f for f in futs if f.done()} and plain >= done
        finally:
            lanes.close()
    lanes = wc._ThreadLanes(1, tick_s=0.01)
    out: list = []
    worker = threading.Thread(target=lambda: out.append(lanes.wait_first(set())), daemon=True)
    worker.start()
    worker.join(2.0)
    try:
        assert not worker.is_alive(), "the sliced wait spun on an empty set"
        assert out == [set()]
    finally:
        lanes.close()


def test_the_plain_wait_was_changed_when_the_record_is_off():
    """``tick_s`` None, or the master constant False: ``cf.wait`` is called once, with no timeout,
    exactly as R4 wrote it."""
    calls = []

    def waiter(futures, timeout="unset", return_when=None):
        calls.append(timeout)
        fut = next(iter(futures))
        fut.set_result(1)
        return {fut}, set()

    for kwargs in ({"tick_s": None}, {"tick_s": 0}):
        fut = cf.Future()
        lanes = wc._ThreadLanes(1, waiter=waiter, **kwargs)
        try:
            assert lanes.wait_first({fut}) == {fut}
        finally:
            lanes.close()
    assert calls == ["unset", "unset"], calls
    old = wc.CHAIN_TIMING_RECORD
    try:
        wc.CHAIN_TIMING_RECORD = False
        lanes = wc._ThreadLanes(1)
        assert lanes._tick_s in (None, 0)
        lanes.close()
    finally:
        wc.CHAIN_TIMING_RECORD = old
    lanes = wc._ThreadLanes(1)
    assert lanes._tick_s == wc.WAKE_TICK_S == 1.0
    lanes.close()


def test_a_slow_real_request_was_counted_as_a_late_wake():
    """Real threads and real time: a request that takes 0.35 s with a 0.05 s tick is a slow request,
    not a pause: samples are taken, the lag stays small and no wake is late."""
    lanes = wc._ThreadLanes(2, tick_s=0.05)
    try:
        fut = lanes.start(time.sleep, 0.35)
        assert lanes.wait_first({fut}) == {fut}
    finally:
        lanes.close()
    samples, lag_max, _wall_max, late = lanes.wake_report()
    assert samples >= 3 and late == 0 and lag_max < 1.0, (samples, lag_max, late)


def test_the_wake_loop_blocked_the_dispatcher_in_a_busy_loop(tmp_path):
    """A request that takes 0.5 s must cost no more than a few dozen wakes (one a tick), not a busy
    loop: the waiter is called about once per tick."""
    calls = []
    real = cf.wait

    def counting(futures, timeout=None, return_when=None):
        calls.append(timeout)
        return real(futures, timeout=timeout, return_when=return_when)

    lanes = wc._ThreadLanes(1, tick_s=0.1, waiter=counting)
    try:
        assert lanes.wait_first({lanes.start(time.sleep, 0.5)})
    finally:
        lanes.close()
    assert 3 <= len(calls) <= 12, calls


# ============================================================ guards
def test_the_pool_guard_flagged_the_recorder():
    """The pool guard (``_venue_submit_problems``): exactly one class owns ``_pool``, every
    ``.submit(`` sits inside it, nothing reaches the broker. The recorder is a proxy with no pool and
    no submit."""
    from tests.test_r17_same_day_nothing_held import _venue_submit_problems

    text = Path(wc.__file__).read_text()
    assert _venue_submit_problems(text) == []
    tree = ast.parse(text)
    classes = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
    assert "_TimedLanes" in classes
    for node in ast.walk(classes["_TimedLanes"]):
        assert not (isinstance(node, ast.Attribute) and node.attr in ("submit", "_pool"))


def test_the_constants_are_module_level_and_not_dials():
    """Module constants; not locked to paper in code, said so in the entry: no settings row, no
    ``TBOT_*`` variable, no mention in ``config.py``."""
    import tbot.config as cfg

    text = Path(cfg.__file__).read_text()
    for name in ("CHAIN_TIMING_RECORD", "WAKE_TICK_S", "LATE_WAKE_S", "LONG_REQUEST_S",
                 "SLOW_READ_LINE_S"):
        assert hasattr(wc, name) and name not in text
    assert wc.CHAIN_TIMING_RECORD is True and wc.WAKE_TICK_S == 1.0 and wc.LATE_WAKE_S == 1.5
    assert wc.LONG_REQUEST_S == 5.0 and wc.SLOW_READ_LINE_S == 15.0


def test_the_wake_tick_was_longer_than_one_requests_worst_case_or_less_than_the_lag_line():
    """The late line is only meaningful if the tick is short against it: tick 1 s, late over 1.5 s."""
    assert 0 < wc.WAKE_TICK_S < wc.LATE_WAKE_S


def test_the_record_added_an_order_site():
    """No order site is added by this change: ``webull_chain.py`` keeps exactly ONE ``.submit(``
    (R4's pool) and names no order type."""
    tree = ast.parse(Path(wc.__file__).read_text())
    submits = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
               and isinstance(n.func, ast.Attribute) and n.func.attr == "submit"]
    assert len(submits) == 1
    names = ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
             | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)})
    assert not names & {"OrderIntent", "place_order", "cancel_order", "TradeClient"}


def test_a_worker_thread_touched_the_timing_record():
    """The recorder is touched by the dispatcher thread only (a worker only sends a request): the
    proxy's methods run on the thread that calls them. A worker never calls ``start``/``wait_first``."""
    ids = set()

    class Spy(_Lanes):
        def start(self, fn, *args):
            ids.add(threading.get_ident())
            return super().start(fn, *args)

    lanes = wc._TimedLanes(Spy(result=None), lambda: 0.0, wc._ReadTiming(0.0))
    lanes.start(lambda b: b, ["A"])
    assert ids == {threading.get_ident()}
