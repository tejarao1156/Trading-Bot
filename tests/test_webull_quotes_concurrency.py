"""The quote reader, asked from several threads (LEARNING-LOOP R4, 17 Nov 2026).

Before R4 one thread asked the reader, one request at a time. R4 puts up to
``CHAIN_CONCURRENCY`` option-snapshot requests in flight. These tests hold what the
reader must do so that does not change what the breaker would have decided.

THE RULE FOR THE BREAKER (stated once, here, and in ``CLAUDE.md`` section 2):

* A worker thread only SENDS a request and reads the answer (``snapshot_attempt``).
  It never counts anything toward the breaker.
* ONE thread, the dispatcher, then counts each attempt (``settle_snapshot_attempt``) in
  DISPATCH order: the order a serial loop would have sent them. The breaker therefore
  sees the same sequence of answers it saw before, whatever order the answers arrived in.
  Three timeouts that are three in a row in dispatch order open it, as before. A success
  between two timeouts resets it, as before. Nothing else does.

No network, no sleeping beyond a few milliseconds: every client is a fake.
"""
from __future__ import annotations

import itertools
import sys
import threading
from types import SimpleNamespace

import pytest

import tbot.data.webull_quotes as wq
from tbot.data.webull_quotes import BREAKER_THRESHOLD, WebullQuotes
from tests.test_the_open_time_breaker import (
    _Api,
    _Clock,
    _rate_limited,
    _reader,
    _server_error,
    _symbols,
    _timeout,
)


class _QuietLog:
    """Stand-in for the module logger: counts nothing, prints nothing."""

    def __getattr__(self, name):
        return lambda *a, **k: None


# ------------------------------------------------------------ built once, under a lock
def test_two_threads_built_the_sdk_client_twice(monkeypatch):
    """``_client`` was ``if self._api is None: self._api = build()`` with no lock. Two
    workers asking at the same moment each saw ``None`` and each built an SDK client:
    two token checks, two loggers attached, and one client thrown away while a request
    was already using it."""
    q = WebullQuotes(app_key="k", app_secret="s")
    builds: list[int] = []
    enough = threading.Event()

    def slow_build():
        builds.append(threading.get_ident())
        if len(builds) >= 3:
            enough.set()
        enough.wait(0.3)        # a racing thread, if any, gets in while this one waits
        return SimpleNamespace(option_market_data=object(), instrument=object(),
                               market_data=object())

    monkeypatch.setattr(q, "_build_data_client", slow_build)
    start = threading.Barrier(3, timeout=5)
    got: list[object] = []

    def ask():
        start.wait()
        got.append(q._client())

    threads = [threading.Thread(target=ask) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(builds) == 1, f"the SDK client was built {len(builds)} times by 3 racing threads"
    assert len({id(c) for c in got}) == 1, "the racing threads were handed different clients"


def test_the_three_operation_clients_shared_one_data_client_built_once(monkeypatch):
    """The three client accessors share ONE ``DataClient``. Three threads, one per accessor,
    must still build it once: a second build is a second token check on the vendor."""
    constructed: list[int] = []
    gate = threading.Event()

    class FakeApi:
        def __init__(self, *a, **k):
            pass

        def add_endpoint(self, *a, **k):
            pass

    class FakeData:
        def __init__(self, api_client):
            constructed.append(1)
            gate.wait(0.3)
            self.option_market_data = object()
            self.instrument = object()
            self.market_data = object()

    import webull.core.client as sdk_client
    import webull.data.data_client as sdk_data
    monkeypatch.setattr(sdk_client, "ApiClient", FakeApi)
    monkeypatch.setattr(sdk_data, "DataClient", FakeData)
    monkeypatch.setattr(wq, "_silence_sdk_logging", lambda client: None)   # no global side effect
    q = WebullQuotes(app_key="k", app_secret="s")
    start = threading.Barrier(3, timeout=5)

    def ask(fn):
        start.wait()
        fn()

    threads = [threading.Thread(target=ask, args=(fn,))
               for fn in (q._client, q._instrument_client, q._market_client)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(constructed) == 1, f"DataClient was built {len(constructed)} times"


# ------------------------------------------------------ the breaker counters, under a lock
class _SpyLock:
    """A re-entrant lock that says how deep it is held."""

    def __init__(self):
        self._lock = threading.RLock()
        self.depth = 0

    def __enter__(self):
        self._lock.acquire()
        self.depth += 1
        return self

    def __exit__(self, *exc):
        self.depth -= 1
        self._lock.release()


def test_the_breaker_counters_were_changed_without_the_lock(monkeypatch):
    """``_failures += 1`` and ``_open_until = ...`` ran with no lock. Held here by watching the
    lock's depth from inside the work: ``classify_failure`` runs inside ``_record_failure``,
    and the ``log.info`` of a close runs inside ``_record_success``."""
    q = WebullQuotes(app_key="k", app_secret="s")
    spy = _SpyLock()
    q._breaker_lock = spy
    depths: list[tuple[str, int]] = []
    real_classify = wq.classify_failure

    def classify(exc):
        depths.append(("failure", spy.depth))
        return real_classify(exc)

    class _Log:
        def info(self, *a, **k):
            depths.append(("success", spy.depth))

        def __getattr__(self, name):
            return lambda *a, **k: None

    monkeypatch.setattr(wq, "classify_failure", classify)
    monkeypatch.setattr(wq, "log", _Log())
    q._record_failure(_timeout(), 20, "snapshot", sent=0.0)
    q._open_until = 1e9              # so a success logs "answered again; breaker closed"
    q._record_success("snapshot", sent=0.0)
    assert ("failure", 1) in depths, f"_record_failure ran outside the lock: {depths}"
    assert ("success", 1) in depths, f"_record_success ran outside the lock: {depths}"


def test_threads_lost_failure_counts_without_the_lock(monkeypatch):
    """Six threads, 300 failures each, a 1-microsecond switch interval. With the lock every
    one is counted. (Without it, a count is lost whenever a switch lands between the read
    and the write of ``_failures``; the figure depends on the interval, so the lock test
    above is the deterministic one and this is the stress one.)"""
    monkeypatch.setattr(wq, "log", _QuietLog())
    q = WebullQuotes(app_key="k", app_secret="s")
    q._clock = lambda: 0.0
    start = threading.Barrier(6, timeout=5)

    def hammer():
        start.wait()
        for _ in range(300):
            q._record_failure(_timeout(), 20, "snapshot", sent=0.0)

    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        threads = [threading.Thread(target=hammer) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
    finally:
        sys.setswitchinterval(old)
    assert q._failures == 1800, f"{1800 - q._failures} of 1800 failure counts were lost"


def test_a_breaker_read_raced_with_a_close_and_raised():
    """``_breaker_open`` read ``_open_until`` twice. A close between the two reads made it
    compare a clock reading with ``None``: a ``TypeError`` inside a worker. It reads once."""
    q = WebullQuotes(app_key="k", app_secret="s")
    q._open_until = 10.0

    def clock():
        q._open_until = None          # another thread closed the breaker between the reads
        return 5.0

    q._clock = clock
    assert q._breaker_open() is True, "one consistent reading of an open breaker"
    q._open_until = 10.0
    assert q.breaker_reason() is not None


# ---------------------------------------------------- an attempt does not touch the breaker
def _ok_reader(clock):
    return _reader(_Api(clock, lambda n, c: None), clock)


def test_an_attempt_read_the_same_rows_as_snapshot():
    clock = _Clock(7.0)
    a = _ok_reader(clock)
    b = _ok_reader(_Clock(7.0))
    syms = _symbols(20)
    attempt = a.snapshot_attempt(syms)
    assert attempt.answers == b.snapshot(syms)
    assert attempt.error is None and attempt.kind is None and attempt.timed_out is False
    assert attempt.sent_at == 7.0 and attempt.n == 20


def test_an_attempt_moved_the_breaker_before_it_was_settled():
    """Counting belongs to the dispatcher. Five timed-out attempts, none settled: the
    breaker has not moved, which is what keeps completion order out of it."""
    clock = _Clock()
    api = _Api(clock, lambda n, c: _timeout())
    q = _reader(api, clock)
    attempts = [q.snapshot_attempt(_symbols(20)) for _ in range(5)]
    assert all(a.timed_out and a.answers == {} for a in attempts)
    assert q._failures == 0 and q.breaker_reason() is None
    for a in attempts[:BREAKER_THRESHOLD]:
        q.settle_snapshot_attempt(a)
    assert q.breaker_reason() is not None, "three settled timeouts must open it"


def test_an_attempt_was_sent_while_the_breaker_was_open():
    clock = _Clock()
    api = _Api(clock, lambda n, c: _timeout())
    q = _reader(api, clock)
    for a in [q.snapshot_attempt(_symbols(20)) for _ in range(3)]:
        q.settle_snapshot_attempt(a)
    sent_before = len(api.times)
    late = q.snapshot_attempt(_symbols(20))
    assert late.sent_at is None and late.answers == {} and late.error is None
    assert len(api.times) == sent_before, "the venue was dialled behind an open breaker"
    failures = q._failures
    q.settle_snapshot_attempt(late)
    assert q._failures == failures, "an attempt that was never sent was counted"


def test_an_attempt_of_more_than_twenty_symbols_was_sent():
    """One attempt is ONE request. The venue answers 417 past 20 symbols."""
    q = _ok_reader(_Clock())
    with pytest.raises(ValueError):
        q.snapshot_attempt(_symbols(21))


def test_an_empty_attempt_asked_the_venue():
    clock = _Clock()
    api = _Api(clock, lambda n, c: None)
    q = _reader(api, clock)
    attempt = q.snapshot_attempt([])
    assert attempt.answers == {} and attempt.sent_at is None and api.times == []


# ------------------------------------- settled in dispatch order == serial, for every short run
_OUTCOMES = {
    "ok": lambda: None,
    "timeout": _timeout,
    "503": _server_error,
    "429": _rate_limited,
}


def _state(q: WebullQuotes):
    return (q._failures, q._open_until is not None, dict(q._openings),
            set(q._non_timeout_sources), set(q._connection_sources))


def test_settled_in_dispatch_order_the_breaker_matched_the_serial_loop_for_every_short_run(
    monkeypatch,
):
    """For EVERY sequence of up to five answers over {ok, timeout, 503, 429}: attempts all sent,
    then counted in dispatch order until the breaker opens, leave the breaker exactly where the
    old one-request-at-a-time ``snapshot`` loop left it. That is the whole claim of the rule."""
    monkeypatch.setattr(wq, "log", _QuietLog())
    checked = 0
    for length in range(1, 6):
        for seq in itertools.product(_OUTCOMES, repeat=length):
            # The serial loop: one snapshot() per batch; an open breaker sends nothing.
            c1 = _Clock()
            serial = _reader(_Api(c1, lambda n, c, s=seq: _OUTCOMES[s[n - 1]]()
                                  if n <= len(s) else None), c1)
            for _ in seq:
                serial.snapshot(_symbols(1))
            # The new way: every attempt is sent, then counted in dispatch order.
            c2 = _Clock()
            fresh = _reader(_Api(c2, lambda n, c, s=seq: _OUTCOMES[s[n - 1]]()
                                 if n <= len(s) else None), c2)
            attempts = [fresh.snapshot_attempt(_symbols(1)) for _ in seq]
            for a in attempts:
                fresh.settle_snapshot_attempt(a)
                if fresh.breaker_reason() is not None:
                    break
            assert _state(fresh) == _state(serial), f"diverged on {seq}"
            checked += 1
    assert checked == 4 + 16 + 64 + 256 + 1024
