"""Parallel option-snapshot batches in the chain builder (LEARNING-LOOP R4, 17 Nov 2026).

THE PROBLEM. Since 10 Nov the live chain fetch refused 79 to 92 percent of the in-session
minutes. A cycle has 15 to 19 batches of 20 symbols, the batches went one after another, a
batch took 0.6 to 0.7 s and a timeout took 3.0 s, and the cycle's budget is 10 s. The loop ran
out of time before it had asked the whole hot band.

WHAT R4 DOES. ``WebullChainBuilder._ask`` keeps up to ``CHAIN_CONCURRENCY`` (6) requests in
flight. Only the dispatcher thread (the one that runs ``_ask``) counts a request in the rate
limiter, checks the budget, checks the window and counts an outcome toward the reader's
breaker. A worker thread only sends one request. A batch that timed out gets up to
``CHAIN_RETRIES`` (2) retries, each counted in the window like any request, after every fresh
batch has gone. ``CHAIN_CONCURRENCY = 1`` is the old loop (the tests run at 1 unless they ask),
but it is NOT the rollback: R4 is removed completely by a fast-forward to ``ll/r4-rollback``
(CLAUDE.md, R4's entry). R4 is not locked to paper in code: nothing pins these constants on a
prod profile. (The operator's words that widened R4 were written at 15:41 ET on 17 Nov 2026; his
Webull page, seen at 17:04 ET, shows 1,500 requests a minute for option snapshots and for the
option contract list, and the cap stays 240.)

HOW THESE TESTS RUN. The scheduling tests use ``SimLanes``: the same dispatcher code, with the
requests run at once and the clock moved by hand, so a "10 s budget" and "3 s timeouts" are
exact and nothing sleeps. A few tests use real threads where the point IS threads (the limiter
is only ever touched by the dispatcher; a worker that raises does not reach the cycle; the book
built from real threads equals the serial one). No test makes a network request.
"""
from __future__ import annotations

import concurrent.futures as cf
import dataclasses
import datetime as dt
import itertools
import logging
import random
import threading
import time

import pytest

import tbot.data.webull_chain as wc
import tbot.data.webull_quotes as wq
from tbot.data.chain_router import SourceNotDue
from tbot.data.webull_chain import WebullChainBuilder
from tests.test_the_open_time_breaker import (
    _Api,
    _Clock,
    _rate_limited,
    _reader,
    _server_error,
    _symbols,
    _timeout,
)
from tests.test_webull_chain_builder import (
    EXPIRY,
    FakeReader,
    VendorAnswer,
    _q,
    _raw,
    _stock,
)
from tests.test_webull_chain_builder import NOW as BOOK_NOW

NOW = dt.datetime(2026, 11, 18, 14, 30, tzinfo=dt.UTC)


# --------------------------------------------------------------------------- doubles
@dataclasses.dataclass
class Att:
    """What ``snapshot_attempt`` returns, as far as the builder reads it."""

    answers: dict
    timed_out: bool = False
    took_s: float = 0.8
    label: int = 0
    kind: str | None = None
    error: object = None
    sent_at: float | None = 0.0


class ScriptReader:
    """An ordered reader (``snapshot_attempt`` + ``settle_snapshot_attempt``) driven by a script.

    ``script(call_no, batch)`` says what the ``call_no``-th request does: ``ok``, ``timeout``,
    ``empty`` (answered, nothing in it) or ``raise``. ``snapshot`` is the old one-call path and
    counts on the same numbers. With a ``clock`` the old path spends its time on it, as a
    serial loop would.
    """

    def __init__(self, script=None, *, took_s: float = 0.8, clock: _Clock | None = None):
        self.script = script or (lambda n, batch: "ok")
        self.took_s = took_s
        self.clock = clock
        self.calls: list[list[str]] = []
        self.snapshot_calls: list[list[str]] = []
        self.settled: list[int] = []
        self.attempt_threads: list[int] = []
        self.snapshot_threads: list[int] = []
        self.settle_threads: list[int] = []
        self.breaker: str | None = None
        self._lock = threading.Lock()
        self._n = 0

    def _next(self) -> int:
        with self._lock:
            self._n += 1
            return self._n

    def _answers(self, batch):
        return {s: f"quote-{s}" for s in batch}

    def snapshot_attempt(self, batch):
        n = self._next()
        with self._lock:
            self.calls.append(list(batch))
            self.attempt_threads.append(threading.get_ident())
        kind = self.script(n, batch)
        if kind == "raise":
            raise RuntimeError("boom")
        if kind == "timeout":
            return Att({}, timed_out=True, took_s=3.0, label=n, kind="timeout",
                       error=TimeoutError())
        if kind == "empty":
            return Att({}, took_s=self.took_s, label=n)
        return Att(self._answers(batch), took_s=self.took_s, label=n)

    def settle_snapshot_attempt(self, att):
        self.settled.append(att.label)
        self.settle_threads.append(threading.get_ident())

    def snapshot(self, symbols):
        n = self._next()
        with self._lock:
            self.snapshot_calls.append(list(symbols))
            self.snapshot_threads.append(threading.get_ident())
        kind = self.script(n, symbols)
        took = 3.0 if kind == "timeout" else self.took_s
        if self.clock is not None:
            self.clock.t += took
        return {} if kind in ("timeout", "empty") else self._answers(symbols)

    def breaker_reason(self):
        return self.breaker


class OnlySnapshot:
    """A reader with the old one-call API only: no ``snapshot_attempt``."""

    def __init__(self):
        self.snapshot_calls: list[list[str]] = []
        self.threads: list[int] = []

    def snapshot(self, symbols):
        self.snapshot_calls.append(list(symbols))
        self.threads.append(threading.get_ident())
        return {s: f"quote-{s}" for s in symbols}

    def breaker_reason(self):
        return None


class SimLanes:
    """The dispatcher's lanes in virtual time: no threads, no sleeping.

    ``start`` runs the request AT ONCE (so requests are sent in dispatch order) and says when it
    will finish. ``wait_first`` moves the clock to the earliest finish and hands those requests
    back, exactly as a blocking wait on real threads would.
    """

    def __init__(self, clock: _Clock, duration_of=None):
        self.clock = clock
        self.duration_of = duration_of or (lambda r: getattr(r, "took_s", 0.0))
        self.pending: list[tuple[float, int, cf.Future, object]] = []
        self.starts: list[float] = []
        self.width: int | None = None
        self.max_in_flight = 0
        self.closed = False
        self._n = 0

    def __call__(self, width):
        self.width = width
        return self

    def start(self, fn, *args):
        result = fn(*args)
        self._n += 1
        fut: cf.Future = cf.Future()
        self.pending.append((self.clock.t + self.duration_of(result), self._n, fut, result))
        self.starts.append(self.clock.t)
        self.max_in_flight = max(self.max_in_flight, len(self.pending))
        return fut

    def wait_first(self, futures):
        mine = [p for p in self.pending if p[2] in futures]
        due = min(p[0] for p in mine)
        done = set()
        for p in mine:
            if p[0] == due:
                self.clock.t = max(self.clock.t, due)
                p[2].set_result(p[3])
                done.add(p[2])
                self.pending.remove(p)
        return done

    def close(self):
        self.closed = True


class LimiterProxy:
    """Records which thread called the limiter."""

    def __init__(self, inner):
        self.inner = inner
        self.calls: list[tuple[str, int]] = []

    def remaining(self, at):
        self.calls.append(("remaining", threading.get_ident()))
        return self.inner.remaining(at)

    def record(self, at):
        self.calls.append(("record", threading.get_ident()))
        return self.inner.record(at)


def _syms(n: int) -> list[str]:
    return [f"S{i:04d}" for i in range(n)]


def _builder(reader, tmp_path, *, concurrency=3, clock=None, cap=240, budget=10.0, **kw):
    tmp_path.mkdir(parents=True, exist_ok=True)
    return WebullChainBuilder(
        reader, tmp_path, rate_ledger_dir=tmp_path / "rate", concurrency=concurrency,
        clock=clock or time.monotonic, wall_clock=lambda: NOW,
        snapshot_requests_per_60s=cap, budget_s=budget, **kw)


def _ask(builder, symbols, *, clock=None, budget=10.0, request_cap=None):
    now_s = clock if clock is not None else time.monotonic
    started = now_s()
    return builder._ask(symbols, lambda: budget - (now_s() - started), NOW,
                        request_cap=request_cap)


def _sim(builder, clock, duration_of=None) -> SimLanes:
    lanes = SimLanes(clock, duration_of)
    builder._new_lanes = lanes
    return lanes


def _used(builder, cap: int = 240) -> int:
    """Requests counted in the snapshot window at the cycle's instant."""
    return cap - builder._snapshot_limiter.remaining(NOW)


# ============================================================ the constant and the rollback
def test_the_default_chain_concurrency_was_not_six(real_chain_concurrency, tmp_path):
    """6 in flight and 2 retries (the operator's widening, words written at 15:41 ET on 17 Nov
    2026: 3 and 1 before), and the window 240 a minute, 80 percent of Webull's 300 per endpoint.
    His Webull page (17:04 ET) shows 1,500 a minute for option snapshots and for the option
    contract list; the cap stays 240 (the first step, one step and not 120 first)."""
    assert wc.CHAIN_CONCURRENCY == 6 and wc.CHAIN_RETRIES == 2
    assert wc.SNAPSHOT_REQUESTS_PER_60S == 240 and wc.LISTING_REQUESTS_PER_60S == 240
    b = WebullChainBuilder(ScriptReader(), tmp_path, rate_ledger_dir=tmp_path / "rate")
    assert b._chain_concurrency == 6 and b._chain_retries == 2
    assert "CHAIN_CONCURRENCY" in wc.__all__ and "CHAIN_RETRIES" in wc.__all__


def test_a_builder_read_the_chain_concurrency_before_the_module_constant_moved(
    real_chain_concurrency, tmp_path, monkeypatch,
):
    """The rollback is ONE constant: set to 1, a builder built after it asks serially."""
    monkeypatch.setattr(wc, "CHAIN_CONCURRENCY", 1)
    b = WebullChainBuilder(ScriptReader(), tmp_path, rate_ledger_dir=tmp_path / "rate")
    assert b._chain_concurrency == 1


@pytest.mark.parametrize("bad", [0, -1, 9, 2.5, True, "3", 3.0])
def test_a_bad_chain_concurrency_was_accepted(bad, tmp_path):
    """Refused with a reason, never moved into range (CLAUDE.md "a validator refuses")."""
    with pytest.raises(ValueError):
        WebullChainBuilder(ScriptReader(), tmp_path, rate_ledger_dir=tmp_path / "rate",
                           concurrency=bad)


@pytest.mark.parametrize("bad", [-1, 5, 2.5, True, "2", 2.0])
def test_a_bad_chain_retries_was_accepted(bad, tmp_path):
    with pytest.raises(ValueError):
        WebullChainBuilder(ScriptReader(), tmp_path, rate_ledger_dir=tmp_path / "rate",
                           retries=bad)


def test_chain_concurrency_one_is_not_todays_request_order(tmp_path):
    """At 1 the old loop runs: the reader's ``snapshot`` called once per batch, in batch order,
    on the caller's thread, with no ``snapshot_attempt`` call and no retry."""
    reader = ScriptReader(lambda n, batch: "timeout" if n == 2 else "ok")
    b = _builder(reader, tmp_path, concurrency=1)
    out, asked = _ask(b, _syms(100))
    me = threading.get_ident()
    assert reader.snapshot_calls == [_syms(100)[i:i + 20] for i in range(0, 100, 20)]
    assert reader.calls == [] and reader.settled == [], "the ordered calls ran at concurrency 1"
    assert set(reader.snapshot_threads) == {me}, "a worker thread ran at concurrency 1"
    assert len(reader.snapshot_calls) == 5, "a batch was retried at concurrency 1"
    assert asked == _syms(100)
    assert set(out) == set(_syms(100)) - set(_syms(100)[20:40])
    assert _used(b) == 5


def test_a_reader_without_the_ordered_calls_was_asked_in_parallel(tmp_path, caplog):
    """The breaker rule needs ``snapshot_attempt``. A reader without it (a wrapper, a fake) is
    asked serially, as at 1, and the log says why once."""
    reader = OnlySnapshot()
    b = _builder(reader, tmp_path, concurrency=3)
    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_chain"):
        out, asked = _ask(b, _syms(100))
        _ask(b, _syms(40))
    assert set(reader.threads) == {threading.get_ident()}
    assert len(out) == 100 and asked == _syms(100)
    said = [r for r in caplog.records if "snapshot_attempt" in r.getMessage()]
    assert len(said) == 1, "the fallback was not said exactly once"


# ============================================================ who touches the limiter
def test_a_worker_thread_touched_the_request_limiter(tmp_path):
    """Real threads. Three requests are held in flight AT ONCE (a barrier that only opens when
    all three are inside the reader), so this is parallel. Every limiter call, and every count
    toward the breaker, was made by the dispatcher; the workers only sent requests."""
    barrier = threading.Barrier(3, timeout=10)

    def script(n, batch):
        barrier.wait()
        return "ok"

    reader = ScriptReader(script)
    b = _builder(reader, tmp_path, concurrency=3)
    proxy = LimiterProxy(b._snapshot_limiter)
    b._snapshot_limiter = proxy
    out, _asked = _ask(b, _syms(60))
    me = threading.get_ident()
    assert len(out) == 60
    assert proxy.calls, "the limiter was never called"
    assert {t for _name, t in proxy.calls} == {me}, "a worker thread touched the limiter"
    assert len(reader.attempt_threads) == 3 and me not in reader.attempt_threads
    assert len(set(reader.attempt_threads)) == 3, "the three requests were not in flight at once"
    assert set(reader.settle_threads) == {me}, "a worker thread counted an outcome"
    assert [n for n, _t in proxy.calls].count("record") == 3


def test_a_pool_thread_outlived_the_ask(tmp_path):
    """``_ask`` returns only when every request is done, so the held-position watch (same
    thread, between cycles) never shares the limiter or the reader with a worker."""
    b = _builder(ScriptReader(), tmp_path, concurrency=3)
    _ask(b, _syms(100))
    assert [t for t in threading.enumerate() if t.name.startswith("chain-batch")] == []


# ============================================================ a worker that raises
def test_a_worker_exception_reached_the_cycle(tmp_path, caplog):
    """A worker that raises is that batch's failure. ``_ask`` returns, with the other batches'
    answers, and every batch counted as asked."""
    reader = ScriptReader(lambda n, batch: "raise" if n == 2 else "ok")
    b = _builder(reader, tmp_path, concurrency=3)
    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_chain"):
        out, asked = _ask(b, _syms(100))
    assert len(reader.calls) == 5, "a raising batch was retried"
    assert len(out) == 80 and asked == _syms(100)
    assert any("RuntimeError" in r.getMessage() for r in caplog.records)
    assert [t for t in threading.enumerate() if t.name.startswith("chain-batch")] == []


def test_a_worker_exception_text_reached_the_log(tmp_path, caplog):
    """The reader redacts credentials out of a failure's text before it logs it. A worker that
    raised may carry one, so the builder names the TYPE and never the text."""
    secret = "app-secret-0123456789"

    class Leaky(ScriptReader):
        def snapshot_attempt(self, batch):
            raise RuntimeError(f"the key {secret} was echoed")

    b = _builder(Leaky(), tmp_path, concurrency=3)
    with caplog.at_level(logging.DEBUG):
        _ask(b, _syms(40))
    assert secret not in caplog.text


def test_a_worker_exception_was_said_to_be_counted_toward_the_breaker_but_was_not(tmp_path, caplog):
    """The log line and the code note said a worker that raises is "counted as that batch's
    failure"; the dispatcher skips that batch BEFORE the count (``attempt is None``), so the
    reader's breaker is never told. The code is right and the words were wrong: a raise is a
    fault in our own code or in the parsing of an answer, not evidence about the host, and
    three of them must not open a breaker that means "the host is dead" (the dashboard and the
    capability ladder read it so). So the batch returns no rows, the other batches are counted
    in send order around it, and the line says exactly that."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "raise" if n == 2 else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_chain"):
        out, asked = _ask(b, _syms(100), clock=clock)
    assert reader.settled == [1, 3, 4, 5], "the raised batch was counted, or the others were not"
    assert len(out) == 80 and asked == _syms(100)
    said = [r.getMessage() for r in caplog.records if "a snapshot batch of" in r.getMessage()]
    assert len(said) == 1 and "RuntimeError" in said[0]
    assert "not counted toward the reader's breaker" in said[0]
    assert "counted as that batch's failure" not in said[0], "the line says it was counted"


# ============================================================ one counted retry
def test_a_retry_was_not_counted_in_the_window(tmp_path):
    """A batch that timed out is asked once more. That request is one more request at the
    vendor, so it is one more in the window, the cycle's counters and the retry's log."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n == 1 else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    out, asked = _ask(b, _syms(60), clock=clock)
    assert len(reader.calls) == 4, "3 batches and one retry"
    assert _used(b) == 4, "the retry was sent and not counted in the window"
    assert b._cycle_option_requests == 4 and b._cycle_requests == 4
    assert set(out) == set(_syms(60)), "the retry's answer was lost"
    assert asked == _syms(60), "a retry must not list its symbols as asked twice"


def test_a_batch_that_timed_out_twice_was_asked_a_third_time(tmp_path):
    """Up to TWO retries: a batch whose first try and first retry both timed out is asked a
    third time, and that answer is kept."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n in (1, 4) else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    out, _asked = _ask(b, _syms(60), clock=clock)
    assert len(reader.calls) == 5
    assert set(out) == set(_syms(60)), "the second retry's answer was lost"
    assert _used(b) == 5, "the second retry was sent and not counted in the window"


def test_a_batch_that_timed_out_three_times_was_asked_a_fourth_time(tmp_path):
    """...and no more: two retries, never three."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n in (1, 4, 5) else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    out, _asked = _ask(b, _syms(60), clock=clock)
    assert len(reader.calls) == 5, "a third retry was sent"
    assert set(out) == set(_syms(60)) - set(_syms(60)[:20])


def test_retries_set_to_zero_still_retried(tmp_path):
    """``CHAIN_RETRIES`` 0 is the pool without the retries."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n == 1 else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock, retries=0)
    _sim(b, clock)
    _ask(b, _syms(60), clock=clock)
    assert len(reader.calls) == 3


def test_a_batch_that_failed_for_another_reason_was_retried(tmp_path):
    """Only a TIMEOUT is retried. An empty answer, a 5xx, a 429 or a DNS error is not."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "empty" if n == 1 else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    _ask(b, _syms(60), clock=clock)
    assert len(reader.calls) == 3


def test_a_retry_took_a_lane_before_a_fresh_batch(tmp_path):
    """Fresh batches go first, in batch order. A retry only uses a lane no fresh batch needs,
    so a slow vendor never delays the rest of the band to retry one batch."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n == 1 else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    lanes = _sim(b, clock)
    _ask(b, _syms(80), clock=clock)
    batches = [_syms(80)[i:i + 20] for i in range(0, 80, 20)]
    assert reader.calls == [batches[0], batches[1], batches[2], batches[3], batches[0]]
    assert lanes.max_in_flight == 3


def test_a_retry_was_sent_while_fresh_batches_were_still_waiting(tmp_path):
    """The queue-jump. 8 batches, 3 lanes, every request 0.8 s. Batch 1 times out in the first
    wave, so its retry is READY at the same instant as five fresh batches that have not gone yet.
    Every fresh batch goes first, in batch order; the retry takes the last lane there is.

    The older test above cannot see this: its timeout comes back after the last fresh batch has
    left, so a retry that jumps the queue and one that waits are the same run. Planted bug
    (mutation M15): ``if next_fresh < len(batches) and not retries`` took the retry first, so a
    slow vendor delayed the rest of the band to retry one batch, and a budget that ran out
    left fresh batches unasked while a retry went."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n == 1 else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    lanes = _sim(b, clock, duration_of=lambda a: 0.8)
    _ask(b, _syms(160), clock=clock)
    batches = [_syms(160)[i:i + 20] for i in range(0, 160, 20)]
    assert reader.calls[:8] == batches, "a retry was sent before the fresh batches had all gone"
    assert reader.calls[8:] == [batches[0]], "the retry was not sent last, once"
    assert lanes.starts[:3] == [0.0] * 3 and lanes.starts[3:6] == [0.8] * 3, \
        "a fresh batch waited for a free lane that a retry took"


def test_a_retry_did_not_cost_a_fresh_batch_its_place_in_the_budget(tmp_path):
    """The same queue-jump, seen from the budget. Every request takes 4 s, the budget is 10 s, 3
    lanes: a wave leaves at 0, 4 and 8 s, nine requests. Batch 1 times out in the first wave.
    All nine requests must be FRESH batches (the budget ends before a retry's turn): a retry that
    went ahead would spend one of the nine on batch 1 and leave a fresh batch unasked."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n == 1 else "ok", took_s=4.0)
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock, duration_of=lambda a: 4.0)
    _out, asked = _ask(b, _syms(380), clock=clock, budget=10.0)
    batches = [_syms(380)[i:i + 20] for i in range(0, 380, 20)]
    assert reader.calls == batches[:9], "a retry took a fresh batch's place before the budget ended"
    assert asked == _syms(180)


def test_a_retry_was_sent_after_the_breaker_opened(tmp_path):
    """Three timeouts in a row open the breaker; the retries queued behind them are not sent."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n <= 3 else "ok", clock=clock)
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)

    def settle(att):
        reader.settled.append(att.label)
        if len(reader.settled) == 3:
            reader.breaker = "api.example: breaker open (30s)"

    reader.settle_snapshot_attempt = settle
    out, _asked = _ask(b, _syms(120), clock=clock)
    assert len(reader.calls) == 3, "something was sent after the breaker opened"
    assert out == {}


def test_a_batch_was_dispatched_into_an_open_breaker(tmp_path):
    clock = _Clock()
    reader = ScriptReader()
    reader.breaker = "api.example: breaker open (30s)"
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    out, asked = _ask(b, _syms(60), clock=clock)
    assert out == {} and asked == [] and reader.calls == [] and _used(b) == 0


# ============================================================ the window
def test_the_window_was_exceeded_by_one_batch(tmp_path, caplog):
    """A window of 5. 19 batches, 3 in flight. Exactly 5 requests are sent, never 6: the check
    and the count of each request are one step on one thread, before the request leaves."""
    clock = _Clock()
    reader = ScriptReader()
    b = _builder(reader, tmp_path, concurrency=3, clock=clock, cap=5)
    _sim(b, clock)
    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_chain"):
        out, asked = _ask(b, _syms(380), clock=clock)
    assert len(reader.calls) == 5
    assert _used(b, cap=5) == 5 and b._snapshot_limiter.remaining(NOW) == 0
    assert asked == _syms(100) and len(out) == 100
    assert any("rolling 60s rate limit spent" in r.getMessage() for r in caplog.records)


def test_a_retry_was_sent_with_the_window_spent(tmp_path):
    """4 fresh batches and a window of 5: one retry fits, a second does not."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n in (1, 2) else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock, cap=5)
    _sim(b, clock)
    out, _asked = _ask(b, _syms(80), clock=clock)
    assert len(reader.calls) == 5 and _used(b, cap=5) == 5
    # Batch 1 (the first to time out) got the one retry that fitted; batch 2 did not.
    assert set(_syms(80)[:20]) <= set(out) and not set(_syms(80)[20:40]) & set(out)


def test_another_process_spent_the_window_this_builder_could_not_see(tmp_path):
    """The window is the vendor's, shared through the ledger. Spent by a foreign writer, the
    builder sends nothing, however many lanes are free."""
    clock = _Clock()
    other = WebullChainBuilder(ScriptReader(), tmp_path, rate_ledger_dir=tmp_path / "rate",
                               concurrency=1, snapshot_requests_per_60s=240)
    for _ in range(240):
        other._snapshot_limiter.record(NOW)
    reader = ScriptReader()
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    out, asked = _ask(b, _syms(60), clock=clock)
    assert reader.calls == [] and out == {} and asked == []


def test_the_request_cap_was_exceeded_by_a_retry(tmp_path):
    """``request_cap`` (the warm sweep's) bounds the requests of the whole call, retries too."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout" if n == 1 else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    _ask(b, _syms(60), clock=clock, request_cap=3)
    assert len(reader.calls) == 3, "a retry went past request_cap"
    reader2 = ScriptReader(lambda n, batch: "timeout" if n == 1 else "ok")
    b2 = _builder(reader2, tmp_path / "two", concurrency=3, clock=clock)
    _sim(b2, clock)
    _ask(b2, _syms(40), clock=clock, request_cap=3)
    assert len(reader2.calls) == 3, "2 batches and a retry fit under a cap of 3"


# ============================================================ the budget
def test_a_batch_was_dispatched_after_the_budget_was_spent(tmp_path):
    """Every request takes 4 s, the budget is 10 s, 3 lanes. The dispatcher checks the budget
    right before each dispatch, AFTER it has waited for a free lane, so nothing leaves at or
    after 10 s. The call returns when the last request is back: the budget plus ONE request."""
    clock = _Clock()
    reader = ScriptReader(took_s=4.0)
    b = _builder(reader, tmp_path, concurrency=3, clock=clock, cap=60)
    lanes = _sim(b, clock)
    out, asked = _ask(b, _syms(380), clock=clock, budget=10.0)
    assert lanes.starts == [0.0] * 3 + [4.0] * 3 + [8.0] * 3
    assert max(lanes.starts) < 10.0, "a batch left after the budget was gone"
    assert len(reader.calls) == 9 and asked == _syms(180) and len(out) == 180
    assert clock.t <= 10.0 + 4.0, "the cycle waited past the budget plus one request"
    assert lanes.closed


def test_the_cycle_waited_past_the_budget_plus_one_timeout(tmp_path):
    """Worst case: a timeout dispatched an instant before the budget ends. The wait is the
    budget plus one timeout, as in the serial loop, and never the sum of the in-flight ones."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout", took_s=0.8)
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    lanes = _sim(b, clock)
    _ask(b, _syms(380), clock=clock, budget=10.0)
    assert max(lanes.starts) < 10.0
    assert clock.t <= 10.0 + 3.0 + 1e-9


# ============================================================ the book
def test_parallel_batches_built_a_different_book_than_serial_order(tmp_path):
    """Real threads, completion order shuffled by a few milliseconds of jitter. The book built
    at 3 in flight equals the one built at 1, quote for quote, and the cycle stats agree."""

    class Jittery(FakeReader):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.attempts = 0
            self._l = threading.Lock()

        def snapshot_attempt(self, symbols):
            with self._l:
                self.attempts += 1
            time.sleep((sum(map(ord, symbols[0])) % 4) * 0.002)
            return Att(self.snapshot(symbols))

        def settle_snapshot_attempt(self, att):
            pass

    strikes = [60 + 0.5 * i for i in range(161)]
    rows, answers = [], {}
    stamp = BOOK_NOW - dt.timedelta(seconds=2)
    for strike in strikes:
        for right in ("C", "P"):
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50, iv=0.76), stamp)

    def book(concurrency, sub):
        reader = Jittery(listing_pages=[rows], answers=dict(answers),
                         stock=_stock({"t": BOOK_NOW}))
        (tmp_path / sub).mkdir()
        # 26 Nov 2026 (R1 step 1): the same warm counts are handed to both builders. Left to its defaults the one-at-a-time
        # path (which cannot read an outcome) asks today's 6 warm batches and the parallel path, on a clean read, asks 9, so the
        # two books would differ by design; this test is about what the parallelism itself changes, and it changes nothing.
        b = WebullChainBuilder(
            reader, tmp_path / sub, rate_ledger_dir=tmp_path / sub / "rate",
            concurrency=concurrency, wall_clock=lambda: BOOK_NOW,
            warm_requests_per_cycle=6, warm_priority_batches=4)
        return b.fetch(BOOK_NOW), b, reader

    serial, sb, sr = book(1, "serial")
    parallel, pb, pr = book(3, "parallel")
    assert serial is not None and parallel is not None
    assert sr.attempts == 0 and pr.attempts > 0, "the parallel path never ran"
    assert len(sr.snapshot_calls) >= 4, "the fixture is too small to need parallel batches"
    key = lambda snap: [(q.occ_symbol, q.bid, q.ask, q.delta, q.quoted_at)  # noqa: E731
                        for q in sorted(snap.quotes, key=lambda q: q.occ_symbol)]
    assert key(parallel) == key(serial)
    assert parallel.spot == serial.spot and parallel.snapshot_ts == serial.snapshot_ts
    # 26 Nov 2026 (R1 step 1): the record of which counts a read used says how it knew (the one-at-a-time path cannot read an
    # outcome); every other key agrees. Fix round 1: `pre_warm_s` is the wall time the read had used before the warm pass, so it
    # differs between two builds by nature (the two builders run one after the other on the real clock).
    record = ("warm_regime", "pre_warm_failed_requests", "pre_warm_s")
    assert {k: v for k, v in pb.last_cycle_stats.items() if k not in record} == {
        k: v for k, v in sb.last_cycle_stats.items() if k not in record}
    assert (sb.last_cycle_stats["warm_regime"], sb.last_cycle_stats["pre_warm_failed_requests"]) == ("unknown_outcomes", None)
    assert (pb.last_cycle_stats["warm_regime"], pb.last_cycle_stats["pre_warm_failed_requests"]) == ("clean", 0)
    assert sorted(map(tuple, sr.snapshot_calls)) == sorted(map(tuple, pr.snapshot_calls))


# ============================================================ the breaker rule
_OUT = {"ok": lambda: None, "timeout": _timeout, "503": _server_error, "429": _rate_limited}


def _real_duration(att):
    if att is None:
        return 0.0
    if att.timed_out:
        return 3.0
    if att.kind == "rate_limit":
        return 1.5
    return 0.8


def _real(tmp_path, seq, *, sub="r", cap=60):
    clock = _Clock()
    api = _Api(clock, lambda n, c: _OUT[seq[n - 1]]() if n <= len(seq) else None)
    q = _reader(api, clock)
    b = _builder(q, tmp_path / sub, concurrency=3, clock=clock, cap=cap)
    lanes = _sim(b, clock, _real_duration)
    return q, api, b, clock, lanes


def test_three_batches_that_timed_out_together_opened_the_breaker(tmp_path):
    """Four batches that answer timeout, ok, timeout, timeout (in dispatch order). One request
    at a time that is a failure count of 1, 0, 1, 2: the breaker stays shut. With 3 in flight
    the two slow timeouts finish AFTER the fast answer and, counted as they arrive, three
    failures in a row opened the breaker for 30 s and the cycle lost its book."""
    q, _api, b, clock, _lanes = _real(tmp_path, ["timeout", "ok", "timeout", "timeout"])
    out, _asked = _ask(b, _symbols(80), clock=clock)
    assert q.breaker_reason() is None, "parallel timeouts opened a breaker serial order would not"
    assert q._failures == 0, "the retries answered, so the run ends clear"
    assert len(out) == 4, "every batch answered in the end (3 by retry)"


def test_three_timeouts_in_a_row_did_not_open_the_breaker(tmp_path):
    """The other half: three timeouts that ARE three in a row in dispatch order open it, exactly
    as before, and nothing more is sent behind it, retries included."""
    q, api, b, clock, _lanes = _real(tmp_path, ["timeout"] * 3, sub="a")
    out, asked = _ask(b, _symbols(120), clock=clock)
    assert q.breaker_reason() is not None
    assert len(api.times) == 3, "a request was sent after the breaker opened"
    assert out == {} and asked == _symbols(60)


def test_an_answer_sent_before_a_429_closed_the_breaker(tmp_path):
    """A 429 opens the breaker for 900 s. Requests already in flight behind it may still ANSWER;
    their rows are kept, but they are not counted toward the breaker, because the vendor said
    stop and a stray answer is not it changing its mind."""
    q, api, b, clock, _lanes = _real(tmp_path, ["429", "ok", "ok", "ok", "ok"], sub="c")
    out, _asked = _ask(b, _symbols(120), clock=clock)
    assert q.breaker_reason() is not None, "an answer sent before the 429 closed the breaker"
    assert q._open_until - clock.t > 800.0, "a 429 must hold for the full cooldown"
    assert len(out) == 4, "the answers that did arrive were thrown away"
    assert len(api.times) == 5, "something was sent after the 429 arrived"


def test_outcomes_were_counted_in_completion_order_not_dispatch_order(tmp_path):
    """The reader is told the outcomes in the order the requests LEFT, whatever order they came
    back in. (A fake reader that records the order it is told.)"""
    clock = _Clock()
    durations = {1: 3.0, 2: 0.8, 3: 1.5, 4: 0.8, 5: 0.8}

    class Slow(ScriptReader):
        def snapshot_attempt(self, batch):
            att = super().snapshot_attempt(batch)
            att.took_s = durations.get(att.label, 0.8)
            return att

    reader = Slow()
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    _ask(b, _syms(100), clock=clock)
    assert reader.settled == [1, 2, 3, 4, 5], f"counted out of dispatch order: {reader.settled}"


def test_parallel_opened_the_breaker_where_serial_order_would_not(tmp_path, monkeypatch):
    """For every sequence of up to four answers over {ok, timeout, 503, 429}: run through the
    dispatcher at 3 in flight (answers arriving in a different order than they left, retries and
    all), then replay the SAME tickets one request at a time on a fresh reader. The breaker
    state is the same. This is the claim: parallelism changes WHEN answers arrive, never what the
    breaker is told."""
    monkeypatch.setattr(wq, "log", type("Q", (), {"__getattr__": lambda s, n: lambda *a, **k: None})())
    n_runs = 0
    for length in range(1, 5):
        for seq in itertools.product(_OUT, repeat=length):
            q, _api, b, clock, _lanes = _real(tmp_path, list(seq), sub=f"p{n_runs}")
            counted: list[int] = []
            orig = q.settle_snapshot_attempt
            q.settle_snapshot_attempt = lambda a, orig=orig, counted=counted: (
                counted.append(1), orig(a))[1]
            _ask(b, _symbols(20 * length), clock=clock)

            c2 = _Clock()
            ref = _reader(_Api(c2, lambda n, c, s=seq: _OUT[s[n - 1]]() if n <= len(s) else None), c2)
            for _ in counted:
                ref.snapshot(_symbols(1))
            state = lambda r: (r._failures, r._open_until is not None, dict(r._openings),  # noqa: E731
                               set(r._non_timeout_sources), set(r._connection_sources))
            assert state(q) == state(ref), f"diverged on {seq}"
            n_runs += 1
    assert n_runs == 4 + 16 + 64 + 256


# ============================================================ the two log lines
BOOT_LINE = "webull_chain: option snapshots at boot: in flight %d, retries %d, cap %d a minute"
READ_LINE = "webull_chain: option snapshots this read: in flight %d, retries used %d, requests %d"
_CHAIN_LOGGER = "tbot.data.webull_chain"


def _said(caplog, needle):
    return [r.getMessage() for r in caplog.records if needle in r.getMessage()]


def test_the_boot_did_not_say_how_many_requests_would_be_in_flight(tmp_path, caplog):
    """Once, when the builder is made, from the builder's OWN values (not the module constants):
    how many requests it keeps in flight, how many retries can really happen, and the cap."""
    with caplog.at_level(logging.INFO, logger=_CHAIN_LOGGER):
        _builder(ScriptReader(), tmp_path, concurrency=4, retries=1, cap=100)
    assert _said(caplog, "at boot") == [BOOT_LINE % (4, 1, 100)]


def test_the_boot_line_counted_retries_that_cannot_happen_at_one_in_flight(tmp_path, caplog):
    """At 1 the old loop runs and asks nothing twice, whatever ``retries`` holds: 0, not 2."""
    with caplog.at_level(logging.INFO, logger=_CHAIN_LOGGER):
        _builder(ScriptReader(), tmp_path, concurrency=1, retries=2)
    assert _said(caplog, "at boot") == [BOOT_LINE % (1, 0, 240)]


def test_the_boot_line_counted_lanes_a_reader_without_the_ordered_calls_cannot_use(
    tmp_path, caplog,
):
    """A reader with no ``snapshot_attempt`` is always asked one batch at a time. The line says
    1 and 0, and names the setting it did not use. (It does not use the phrase of the first
    read's own warning, which the plan's error list counts.)"""
    with caplog.at_level(logging.INFO, logger=_CHAIN_LOGGER):
        _builder(OnlySnapshot(), tmp_path, concurrency=6, retries=2)
    said = _said(caplog, "at boot")
    assert len(said) == 1
    assert said[0].startswith(BOOT_LINE % (1, 0, 240))
    assert "configured 6" in said[0] and "asking one batch at a time" not in said[0]
    assert not _said(caplog, "snapshot_attempt/settle_snapshot_attempt"), \
        "the first read's own warning was moved to boot"


def test_the_boot_line_read_the_shipped_constants_when_asked_for_nothing(
    real_chain_concurrency, tmp_path, caplog,
):
    with caplog.at_level(logging.INFO, logger=_CHAIN_LOGGER):
        WebullChainBuilder(ScriptReader(), tmp_path, rate_ledger_dir=tmp_path / "rate")
    assert _said(caplog, "at boot") == [BOOT_LINE % (6, 2, 240)]


def test_the_log_lines_were_written_in_app_py(tmp_path):
    """Both lines belong to the builder (R4 stays apart from the staging change to ``app.py``):
    the words are in ``webull_chain.py`` and nowhere in ``app.py``."""
    import pathlib

    chain_src = pathlib.Path(wc.__file__).read_text()
    app_src = (pathlib.Path(wc.__file__).parent.parent / "app.py").read_text()
    for words in ("option snapshots at boot", "option snapshots this read"):
        assert words in chain_src
        assert words not in app_src


class OrderedFake(FakeReader):
    """A fake reader for ``fetch`` with the two ordered calls. ``stall`` says which requests
    time out: ``"first"`` the very first one sent, ``"all"`` every one, ``None`` none."""

    def __init__(self, *a, stall=None, **k):
        super().__init__(*a, **k)
        self.stall = stall
        self.attempts: list[list[str]] = []
        self._l = threading.Lock()

    def snapshot_attempt(self, symbols):
        with self._l:
            first = not self.attempts
            self.attempts.append(list(symbols))
        if self.stall == "all" or (self.stall == "first" and first):
            return Att({}, timed_out=True, kind="timeout", error=TimeoutError())
        return Att(self.snapshot(symbols))

    def settle_snapshot_attempt(self, att):
        pass


def _fetch_book(tmp_path, sub, concurrency, **reader_kw):
    rows, answers = [], {}
    stamp = BOOK_NOW - dt.timedelta(seconds=2)
    for strike in [60 + 0.5 * i for i in range(161)]:
        for right in ("C", "P"):
            sym = f"TSLA261020{right}00{int(strike * 1000):06d}"
            rows.append(_raw(sym))
            answers[sym] = VendorAnswer(
                _q(sym, "TSLA", EXPIRY, right, strike, delta=0.50, iv=0.76), stamp)
    reader = OrderedFake(listing_pages=[rows], answers=answers,
                         stock=_stock({"t": BOOK_NOW}), **reader_kw)
    (tmp_path / sub).mkdir()
    b = WebullChainBuilder(
        reader, tmp_path / sub, rate_ledger_dir=tmp_path / sub / "rate",
        concurrency=concurrency, wall_clock=lambda: BOOK_NOW)
    return b, reader


def test_a_read_did_not_say_how_many_requests_were_in_flight_or_retried(tmp_path, caplog):
    """One line a read, from the read itself: the most requests in flight at once, the retries
    the read used and the option requests it sent (retries included). One request stalls and is
    asked again, so: retries used 1, one request more than there are batches."""
    b, reader = _fetch_book(tmp_path, "p", 6, stall="first")
    with caplog.at_level(logging.INFO, logger=_CHAIN_LOGGER):
        book = b.fetch(BOOK_NOW)
    assert book is not None
    batches = {tuple(a) for a in reader.attempts}
    assert len(batches) >= 6, "the fixture is too small to keep 6 in flight"
    assert len(reader.attempts) == len(batches) + 1
    assert _said(caplog, "option snapshots this read") == [
        READ_LINE % (6, 1, len(batches) + 1)]


def test_a_read_at_one_in_flight_said_it_was_parallel(tmp_path, caplog):
    """The old path is told from the new one by the line: at 1 it says in flight 1, no retries."""
    b, reader = _fetch_book(tmp_path, "s", 1)
    with caplog.at_level(logging.INFO, logger=_CHAIN_LOGGER):
        book = b.fetch(BOOK_NOW)
    assert book is not None and reader.attempts == []
    assert len(reader.snapshot_calls) >= 6
    assert _said(caplog, "option snapshots this read") == [
        READ_LINE % (1, 0, len(reader.snapshot_calls))]


def test_a_refused_read_said_nothing_about_its_requests(tmp_path, caplog):
    """The read that is refused (every request stalls, coverage 0) is the one the line is for.
    Retries used: two for each batch."""
    b, reader = _fetch_book(tmp_path, "r", 6, stall="all")
    with caplog.at_level(logging.INFO, logger=_CHAIN_LOGGER):
        book = b.fetch(BOOK_NOW)
    assert book is None
    batches = {tuple(a) for a in reader.attempts}
    assert len(reader.attempts) == 3 * len(batches)
    assert _said(caplog, "option snapshots this read") == [
        READ_LINE % (min(6, len(batches)), 2 * len(batches), 3 * len(batches))]


def test_a_read_that_asked_nothing_wrote_a_read_line(tmp_path, caplog):
    """A read the open breaker stopped before any request left has no requests to describe."""
    b, reader = _fetch_book(tmp_path, "n", 6)
    reader.breaker = "api.example: breaker open (30s)"
    with caplog.at_level(logging.INFO, logger=_CHAIN_LOGGER), pytest.raises(SourceNotDue):
        b.fetch(BOOK_NOW)
    assert not _said(caplog, "option snapshots this read")


# ============================================================ the model at today's latencies
HOT_SYMBOLS = 365


def _coverage(tmp_path, concurrency, timeouts, sub):
    """One modelled cycle: 365 symbols (19 batches), 0.8 s a request, a 3.0 s timeout for each
    request number in ``timeouts``, a 10 s budget, the window at its shipped 240.

    Returns (answered share, dispatched share, seconds taken, requests sent)."""
    clock = _Clock()
    script = lambda n, batch: "timeout" if n in timeouts else "ok"  # noqa: E731
    reader = ScriptReader(script, clock=clock)
    b = _builder(reader, tmp_path / sub, concurrency=concurrency, clock=clock)
    if concurrency > 1:
        _sim(b, clock)
    out, asked = _ask(b, _syms(HOT_SYMBOLS), clock=clock)
    return len(out) / HOT_SYMBOLS, len(asked) / HOT_SYMBOLS, clock.t, b._cycle_option_requests


def test_the_hot_band_did_not_fit_the_budget_at_one_request_at_a_time(tmp_path):
    """The log line: "(c/b of the selected symbols were actually dispatched)" with c at 60 to 200
    of 365. At 0.8 s a request and two 3.0 s timeouts, the serial loop dispatches 10 of 19."""
    answered, dispatched, took, requests = _coverage(tmp_path, 1, {4, 13}, "serial")
    assert dispatched == pytest.approx(200 / 365)
    assert answered == pytest.approx(180 / 365) and answered < wc.HOT_MIN_COVERAGE
    assert took > 10.0 and requests == 10


def test_the_hot_band_fits_the_budget_at_three_in_flight(tmp_path):
    """The first design (3 in flight): all 19 batches go out inside the budget, the two timed-out
    ones are asked again, and coverage is whole. The timeouts are placed by hand."""
    answered, dispatched, took, requests = _coverage(tmp_path, 3, {4, 13}, "three")
    assert dispatched == 1.0 and answered == 1.0
    assert took < 10.0 and requests == 21


def test_the_hot_band_fits_the_budget_at_six_in_flight_with_two_retries(tmp_path):
    """The shipped setting: 6 in flight, up to 2 retries. 19 batches at 0.8 s with two 3.0 s
    stalls finish well inside the 10 s budget, every symbol answered, 21 requests."""
    answered, dispatched, took, requests = _coverage(tmp_path, 6, {4, 13}, "six")
    assert dispatched == 1.0 and answered == 1.0
    assert took == pytest.approx(5.4) and took < 10.0
    assert requests == 21 < wc.SNAPSHOT_REQUESTS_PER_60S


def test_a_stall_that_outlived_the_first_retry_was_not_asked_a_second_time(tmp_path):
    """Request 4 stalls, its retry (request 20) stalls too: the second retry answers. One retry
    would have left that batch out (345 of 365 is still above the floor, 325 is not)."""
    answered, _d, _t, requests = _coverage(tmp_path, 6, {4, 13, 20, 21}, "two")
    assert answered == 1.0 and requests == 23


def test_the_worst_cycle_stayed_under_the_window(tmp_path, caplog):
    """Every request stalls. The worst a cycle can send is each of 19 batches and two retries
    of each: 57 requests, well inside 240 a minute (one cycle a minute), and the window's
    own warning never fires."""
    clock = _Clock()
    reader = ScriptReader(lambda n, batch: "timeout", clock=clock)
    b = _builder(reader, tmp_path, concurrency=6, clock=clock, budget=1000.0)
    _sim(b, clock)
    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_chain"):
        out, asked = _ask(b, _syms(HOT_SYMBOLS), clock=clock, budget=1000.0)
    assert out == {} and asked == _syms(HOT_SYMBOLS)
    assert len(reader.calls) == 19 * 3 == 57 < wc.SNAPSHOT_REQUESTS_PER_60S
    assert _used(b) == 57
    assert not any("rate limit spent" in r.getMessage() for r in caplog.records)


def test_the_modelled_cycles_cleared_the_floor_more_often_at_six_in_flight(tmp_path):
    """150 modelled cycles, each request independently a 3.0 s stall with probability 0.10
    (the live share on 16 Nov was 11 percent; they are NOT independent in life, they cluster).
    A MODEL of the scheduler, not a measurement of the vendor. Requests per cycle stay far
    inside the 240 a minute."""
    rng = random.Random(20261117)
    clear = {1: 0, 6: 0}
    most_requests = 0
    for cycle in range(150):
        slow = {n for n in range(1, 80) if rng.random() < 0.10}
        for conc in (1, 6):
            answered, _d, _t, requests = _coverage(tmp_path, conc, slow, f"m{cycle}-{conc}")
            clear[conc] += answered >= wc.HOT_MIN_COVERAGE
            if conc == 6:
                most_requests = max(most_requests, requests)
    assert clear[1] <= 15, f"serial cleared the floor in {clear[1]} of 150 modelled cycles"
    assert clear[6] >= 135, f"6 in flight cleared the floor in only {clear[6]} of 150"
    assert most_requests < wc.SNAPSHOT_REQUESTS_PER_60S
