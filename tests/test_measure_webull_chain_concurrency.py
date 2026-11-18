"""``scripts/measure_webull_chain.py --concurrency N`` (LEARNING-LOOP R2).

The live option-chain fetch asks about 16 batches of 20 symbols one after the other. In
session each request now takes about 0.6 s, so the 10 s budget runs out first. R3 is a
measured run that times parallel batches against the real venue. This option is what R3
needs, and it must not become a second way to break the one thing the bot and the script
share: the vendor's request window of 60 per 60 s per endpoint, counted in
``~/.trading-bot/webull-rate``.

Every test is named after the mistake it guards. Nothing here opens a socket, reads a key,
or touches the live ledger: the suite points ``TBOT_CHAIN_RATE_DIR`` at a scratch directory
for every test (``tests/conftest.py``), and these tests pass their own ledger directory too.

**The script is loaded by a fixture, never at collection** (see
``tests/test_measure_webull_chain.py``).
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import pathlib
import sys
import threading
import time
from pathlib import Path

import pytest

from tbot.data.webull_chain import SYMBOLS_PER_REQUEST, WebullChainBuilder
from tests.test_webull_chain_production_cap import (
    NOW,
    TimedReader,
    Timeline,
    _stock,
    _wide_hot_book,
)

_SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "measure_webull_chain.py"


@pytest.fixture(scope="module")
def mwc():
    spec = importlib.util.spec_from_file_location("measure_webull_chain_concurrency", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- fakes
class _ThreadedReader:
    """A reader that is safe to call from many threads and says how many were inside at once.

    ``hold_until`` makes each call wait until that many calls are in flight together (or
    ``hold_timeout_s`` passes). A serial caller can never reach it, so a test that wants
    proof of overlap fails by timeout instead of passing by luck.
    """

    def __init__(self, *, hold_until: int = 0, hold_timeout_s: float = 5.0,
                 latency_s: float = 0.0) -> None:
        self.calls: list[list[str]] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self.hold_timed_out = False
        self._lock = threading.Lock()
        self._together = threading.Event()
        self._hold_until = hold_until
        self._hold_timeout_s = hold_timeout_s
        self._latency_s = latency_s

    def snapshot(self, symbols):
        with self._lock:
            self.calls.append(list(symbols))
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
            if self._hold_until and self.in_flight >= self._hold_until:
                self._together.set()
        if self._hold_until and not self._together.wait(self._hold_timeout_s):
            self.hold_timed_out = True
        if self._latency_s:
            time.sleep(self._latency_s)
        with self._lock:
            self.in_flight -= 1
        return {s: f"answer:{s}" for s in symbols}

    def list_contracts(self, underlying, pagination_key):
        return ([], None)

    def stock_snapshot(self, symbol):
        return None

    def breaker_reason(self):
        return None


def _symbols(n: int) -> list[str]:
    return [f"TSLA261218C{i:08d}" for i in range(n)]


def _builder(cls, tmp_path: Path, reader, *, limit: int = 60, **kw):
    """A builder over its OWN ledger directory, so a test counts its own requests."""
    return cls(reader, tmp_path / "data", snapshot_requests_per_60s=limit,
               rate_ledger_dir=tmp_path / "rate", budget_s=600.0, **kw)


def _concurrent(mwc, tmp_path: Path, reader, *, concurrency: int, limit: int = 60):
    return _builder(mwc._ConcurrentChainBuilder, tmp_path, reader, limit=limit,
                    concurrency=concurrency)


def _ledger_entries(tmp_path: Path) -> list:
    path = tmp_path / "rate" / "option_snapshot.json"
    return json.loads(path.read_text()) if path.exists() else []


def _plenty() -> float:
    return 1.0


def _seed_other_writer(tmp_path: Path, count: int) -> None:
    """Put ``count`` sends by ANOTHER process (the live bot) into the shared ledger, inside the
    60 s window that ``_ask`` is about to count."""
    rate = tmp_path / "rate"
    rate.mkdir(parents=True, exist_ok=True)
    stamp = NOW.timestamp() - 10.0
    entries = [[stamp + i * 0.001, "other-writer"] for i in range(count)]
    (rate / "option_snapshot.json").write_text(json.dumps(entries))


# ------------------------------------------------------- the old order stays
def test_concurrency_one_changed_the_order_the_bot_asks_its_batches(mwc, tmp_path):
    """Default 1 must be today's behaviour exactly: the same batches, in the same order, the
    same answers. Built with ``concurrency=1`` the script's builder must not reorder or
    regroup anything the bot's own ``_ask`` would have sent."""
    symbols = _symbols(7 * SYMBOLS_PER_REQUEST + 5)
    plain_reader = _ThreadedReader()
    plain = _builder(WebullChainBuilder, tmp_path / "plain", plain_reader)
    one_reader = _ThreadedReader()
    one = _concurrent(mwc, tmp_path / "one", one_reader, concurrency=1)

    plain_out, plain_asked = plain._ask(symbols, _plenty, NOW, request_cap=None)
    one_out, one_asked = one._ask(symbols, _plenty, NOW, request_cap=None)

    assert one_reader.calls == plain_reader.calls
    assert one_asked == plain_asked
    assert one_out == plain_out
    assert one_reader.max_in_flight == 1


def test_run_with_the_default_built_the_bots_own_builder_not_the_script_subclass(
    mwc, monkeypatch, tmp_path,
):
    """``run(..., concurrency=1)`` is the path every earlier measurement took. It must build
    the bot's own class, so a defect in the script's own override can never reach a default
    run."""
    built = []

    class _Plain:
        def __init__(self, reader, data_dir):
            built.append("plain")

        def fetch(self, now):
            return None

        last_cycle_stats = None

    class _Wrong:
        def __init__(self, *a, **k):
            built.append("script-subclass")

    monkeypatch.setattr(mwc, "_build_reader", lambda: (_ThreadedReader(), None))
    monkeypatch.setattr(mwc, "_build_pyth_client", lambda: (None, "no key"))
    monkeypatch.setattr(mwc, "_pyth_underlying", lambda: None)
    monkeypatch.setattr(mwc, "WebullChainBuilder", _Plain)
    monkeypatch.setattr(mwc, "_ConcurrentChainBuilder", _Wrong)

    mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path)

    assert built == ["plain"]


# ----------------------------------------------------------- the shared ledger
def test_parallel_batches_were_not_each_counted_once_in_the_shared_ledger(mwc, tmp_path):
    """Three requests in flight at once, nine requests in all: the ledger file the bot reads
    must hold nine entries, from one writer, and the limiter must hold nine in memory. A
    request the ledger missed is a request the bot cannot see, and at a cap of 60 with no
    margin that is how a 429 and a 900 s blackout happen."""
    reader = _ThreadedReader(hold_until=3)
    builder = _concurrent(mwc, tmp_path, reader, concurrency=3)
    symbols = _symbols(9 * SYMBOLS_PER_REQUEST)

    out, asked = builder._ask(symbols, _plenty, NOW, request_cap=None)

    assert reader.hold_timed_out is False, "no three requests were ever in flight together"
    assert reader.max_in_flight == 3
    assert len(reader.calls) == 9
    assert sorted(asked) == sorted(symbols)
    assert set(out) == set(symbols)
    entries = _ledger_entries(tmp_path)
    assert len(entries) == 9
    assert len({writer for _stamp, writer in entries}) == 1
    assert len(builder._snapshot_limiter._own) == 9


def test_two_threads_checked_the_window_before_either_recorded(mwc, tmp_path, monkeypatch):
    """The check ("is there room?") and the record ("one more sent") are two calls. Two
    threads that both check before either records both see room for the last request.
    Six callers fight over a window of 3: exactly 3 requests may leave, and the ledger must
    say 3. The check is slowed on purpose to open the gap the mistake lives in."""
    from tbot.data.webull_chain import _RollingRequestLimiter

    real_remaining = _RollingRequestLimiter.remaining

    def slow_remaining(self, now):
        room = real_remaining(self, now)
        time.sleep(0.02)
        return room

    monkeypatch.setattr(_RollingRequestLimiter, "remaining", slow_remaining)
    reader = _ThreadedReader()
    builder = _concurrent(mwc, tmp_path, reader, concurrency=3, limit=3)
    callers = 6
    start = threading.Barrier(callers)
    asked_by_caller: list[list[str]] = [[] for _ in range(callers)]

    def caller(i: int) -> None:
        batch_symbols = _symbols(3 * SYMBOLS_PER_REQUEST)
        start.wait(timeout=5)
        _out, asked = builder._ask(batch_symbols, _plenty, NOW, request_cap=None)
        asked_by_caller[i] = asked

    threads = [threading.Thread(target=caller, args=(i,)) for i in range(callers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert len(reader.calls) == 3, f"{len(reader.calls)} requests left against a window of 3"
    assert len(_ledger_entries(tmp_path)) == 3
    assert sum(len(a) for a in asked_by_caller) == 3 * SYMBOLS_PER_REQUEST


def test_a_full_cycle_at_the_production_cap_sent_more_than_sixty_when_parallel(
    mwc, tmp_path,
):
    """The real a-window cap (60 until 17 Nov 2026, 240 since his words of 15:41 ET: the operator's
    Premium decision, see ``SNAPSHOT_REQUESTS_PER_60S``), a book wide enough that only the cap
    can stop the cycle, three requests at a time: exactly 240 requests, and 240 entries in the
    ledger. Not 241, not 239 -- the cap is the ceiling and the serial path already reaches it."""
    rows, answers = _wide_hot_book()
    timeline = Timeline()
    reader = TimedReader(timeline, listing_pages=[rows], answers=answers, stock=_stock())
    builder = mwc._ConcurrentChainBuilder(
        reader, tmp_path / "data", concurrency=3, budget_s=600.0, clock=timeline,
        wall_clock=timeline.wall, rate_ledger_dir=tmp_path / "rate")

    builder.fetch(timeline.wall())

    assert len(reader.snapshot_at) == 240
    assert len(_ledger_entries(tmp_path)) == 240


def test_the_parallel_cycle_asked_different_batches_than_the_serial_one(mwc, tmp_path):
    """Same book, same cap: the set of requests a parallel cycle sends is the set a serial
    cycle sends. Only the order they leave in and how many are in flight may differ; a
    batch skipped or sent twice would change what the bot sees."""
    rows, answers = _wide_hot_book()

    def one_cycle(cls, where, **kw):
        timeline = Timeline()
        seen: list[frozenset[str]] = []

        class _Reader(TimedReader):
            def snapshot(self, symbols):
                seen.append(frozenset(symbols))
                return super().snapshot(symbols)

        reader = _Reader(timeline, listing_pages=[rows], answers=answers, stock=_stock())
        builder = cls(reader, where / "data", budget_s=600.0, clock=timeline,
                      wall_clock=timeline.wall, rate_ledger_dir=where / "rate", **kw)
        builder.fetch(timeline.wall())
        return seen

    serial_seen = one_cycle(WebullChainBuilder, tmp_path / "serial")
    parallel_seen = one_cycle(mwc._ConcurrentChainBuilder, tmp_path / "parallel",
                              concurrency=3)

    assert len(parallel_seen) == len(serial_seen)
    assert set(parallel_seen) == set(serial_seen)
    assert len(set(parallel_seen)) == len(parallel_seen), "a batch was sent twice"


def test_the_measurement_run_counted_in_a_ledger_of_its_own(mwc, monkeypatch, tmp_path):
    """R3 only means something if each request the script sends is one the bot can see: the
    script must build its builder with NO ledger directory of its own, so the builder falls
    back to the shared one (``TBOT_CHAIN_RATE_DIR``, else ``~/.trading-bot/webull-rate``).
    A private ledger would let the script and the bot each spend the whole window."""
    shared = tmp_path / "shared"
    monkeypatch.setenv("TBOT_CHAIN_RATE_DIR", str(shared))
    seen: list[dict] = []

    class _Recorder:
        def __init__(self, reader, data_dir, **kwargs):
            seen.append(kwargs)

        def fetch(self, now):
            return None

        last_cycle_stats = None

    monkeypatch.setattr(mwc, "_build_reader", lambda: (_ThreadedReader(), None))
    monkeypatch.setattr(mwc, "_build_pyth_client", lambda: (None, "no key"))
    monkeypatch.setattr(mwc, "_pyth_underlying", lambda: None)
    monkeypatch.setattr(mwc, "WebullChainBuilder", _Recorder)
    monkeypatch.setattr(mwc, "_ConcurrentChainBuilder", _Recorder)

    mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path / "data", concurrency=1)
    mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path / "data", concurrency=3)

    assert len(seen) == 2
    for kwargs in seen:
        assert "rate_ledger_dir" not in kwargs, "the script gave its builder a ledger of its own"


def test_the_scripts_builders_fell_back_to_the_shared_ledger_directory(
    mwc, monkeypatch, tmp_path,
):
    """The other half of the test above: with no directory given, both of the script's builders
    count in the directory the environment names, which is where the bot counts."""
    shared = tmp_path / "shared"
    monkeypatch.setenv("TBOT_CHAIN_RATE_DIR", str(shared))

    plain = WebullChainBuilder(_ThreadedReader(), tmp_path / "a")
    parallel = mwc._ConcurrentChainBuilder(_ThreadedReader(), tmp_path / "b", concurrency=3)

    assert plain._snapshot_limiter._path == shared / "option_snapshot.json"
    assert parallel._snapshot_limiter._path == shared / "option_snapshot.json"


# ----------------------------------------------- stops the serial loop honoured
def test_the_parallel_ask_kept_sending_after_the_window_was_spent(mwc, tmp_path):
    """Eight batches against a window of 5: five requests, and the symbols of the other three
    are reported as not asked, so the caller never mistakes them for unanswered."""
    reader = _ThreadedReader()
    builder = _concurrent(mwc, tmp_path, reader, concurrency=3, limit=5)
    symbols = _symbols(8 * SYMBOLS_PER_REQUEST)

    out, asked = builder._ask(symbols, _plenty, NOW, request_cap=None)

    assert len(reader.calls) == 5
    assert sorted(asked) == sorted(symbols[: 5 * SYMBOLS_PER_REQUEST])
    assert set(out) == set(asked)
    assert len(_ledger_entries(tmp_path)) == 5


def test_a_spent_window_was_logged_where_the_report_could_not_see_it(mwc, tmp_path, caplog):
    """The serial loop says "rolling 60s rate limit spent" on the builder's own logger, and the
    script's report reads refusal reasons from that logger. The parallel loop must say it in
    the same place, or a window-limited cycle reads as a silent refusal."""
    reader = _ThreadedReader()
    builder = _concurrent(mwc, tmp_path, reader, concurrency=3, limit=2)

    with caplog.at_level("WARNING", logger="tbot.data.webull_chain"):
        builder._ask(_symbols(5 * SYMBOLS_PER_REQUEST), _plenty, NOW, request_cap=None)

    assert any("rate limit spent" in r.getMessage() and r.name == "tbot.data.webull_chain"
               for r in caplog.records)


def test_the_window_check_counted_only_the_scripts_own_sends_not_the_bots(mwc, tmp_path):
    """The whole point of the shared ledger: the bot has already spent 58 of the 60 requests in
    this window, so the script may send 2 and no more, and the ledger must then say 60. A check
    that counted only the script's own sends would send all 6 batches and put the key at 64
    against the vendor's 60."""
    _seed_other_writer(tmp_path, 58)
    reader = _ThreadedReader()
    builder = _concurrent(mwc, tmp_path, reader, concurrency=3, limit=60)

    _out, asked = builder._ask(_symbols(6 * SYMBOLS_PER_REQUEST), _plenty, NOW, request_cap=None)

    assert len(reader.calls) == 2
    assert len(asked) == 2 * SYMBOLS_PER_REQUEST
    assert len(_ledger_entries(tmp_path)) == 60


def test_a_window_the_bot_had_already_spent_was_still_sent_into(mwc, tmp_path, caplog):
    """The other edge: the bot has spent all 60. The script sends nothing, says why on the
    builder's own logger, and leaves the ledger as it found it."""
    _seed_other_writer(tmp_path, 60)
    reader = _ThreadedReader()
    builder = _concurrent(mwc, tmp_path, reader, concurrency=3, limit=60)

    with caplog.at_level("WARNING", logger="tbot.data.webull_chain"):
        _out, asked = builder._ask(_symbols(6 * SYMBOLS_PER_REQUEST), _plenty, NOW,
                                   request_cap=None)

    assert reader.calls == []
    assert asked == []
    assert len(_ledger_entries(tmp_path)) == 60
    assert any("rate limit spent" in r.getMessage() and r.name == "tbot.data.webull_chain"
               for r in caplog.records)


def test_a_request_left_before_its_send_was_in_the_ledger(mwc, tmp_path):
    """A request counted AFTER it leaves is a request the bot can miss: for a moment the key has
    spent more than the ledger says. Each call reads the ledger file at the instant it starts
    and must find at least as many entries as calls have started, at 3 in flight."""
    path = tmp_path / "rate" / "option_snapshot.json"

    class _LedgerWatcher(_ThreadedReader):
        def __init__(self):
            super().__init__()
            self.early: list[tuple[int, int]] = []

        def snapshot(self, symbols):
            with self._lock:
                self.calls.append(list(symbols))
                started = len(self.calls)
            try:
                written = len(json.loads(path.read_text()))
            except (FileNotFoundError, ValueError):
                written = 0
            if written < started:
                with self._lock:
                    self.early.append((started, written))
            return {s: f"answer:{s}" for s in symbols}

    reader = _LedgerWatcher()
    builder = _concurrent(mwc, tmp_path, reader, concurrency=3)

    builder._ask(_symbols(9 * SYMBOLS_PER_REQUEST), _plenty, NOW, request_cap=None)

    assert len(reader.calls) == 9
    assert reader.early == [], f"(started, in ledger) when a call began early: {reader.early}"


def test_the_parallel_ask_sent_every_batch_before_the_budget_was_read_again(mwc, tmp_path):
    """The budget is checked before a batch leaves. If the loop does not wait for a free lane
    first, it dispatches all 20 batches at once, every check passes, and 20 requests are in the
    queue against a budget of 0.5 s. With 2 lanes and 0.2 s a request, no batch can leave after
    0.5 s, so at most 6 leave (pairs at 0, 0.2 and 0.4 s)."""
    reader = _ThreadedReader(latency_s=0.2)
    builder = _concurrent(mwc, tmp_path, reader, concurrency=2)
    started = time.monotonic()

    def half_a_second() -> float:
        return 0.5 - (time.monotonic() - started)

    _out, asked = builder._ask(_symbols(20 * SYMBOLS_PER_REQUEST), half_a_second, NOW,
                               request_cap=None)

    sent = len(reader.calls)
    assert 2 <= sent <= 6, f"{sent} requests left against a 0.5 s budget at 0.2 s each, 2 lanes"
    assert reader.max_in_flight <= 2
    assert len(asked) == sent * SYMBOLS_PER_REQUEST


def test_the_parallel_ask_kept_sending_after_the_budget_ran_out(mwc, tmp_path):
    """The budget is read once per batch, before it leaves, exactly as the serial loop reads
    it. A budget that allows four checks must send four requests."""
    reader = _ThreadedReader()
    builder = _concurrent(mwc, tmp_path, reader, concurrency=3)
    checks = {"n": 0}

    def four_then_nothing() -> float:
        checks["n"] += 1
        return 1.0 if checks["n"] <= 4 else 0.0

    _out, asked = builder._ask(_symbols(9 * SYMBOLS_PER_REQUEST), four_then_nothing, NOW,
                               request_cap=None)

    assert len(reader.calls) == 4
    assert len(asked) == 4 * SYMBOLS_PER_REQUEST
    assert checks["n"] == 5


def test_the_parallel_ask_ignored_the_request_cap(mwc, tmp_path):
    reader = _ThreadedReader()
    builder = _concurrent(mwc, tmp_path, reader, concurrency=3)

    _out, asked = builder._ask(_symbols(9 * SYMBOLS_PER_REQUEST), _plenty, NOW, request_cap=4)

    assert len(reader.calls) == 4
    assert len(asked) == 4 * SYMBOLS_PER_REQUEST


def test_the_scripts_ask_drifted_from_the_bots_ask_signature(mwc):
    """The script overrides a private method of the bot's builder. If the bot's ``_ask``
    gains or loses a parameter, an override with the old shape would be called wrongly or,
    worse, quietly stop being the thing the bot runs. The shapes must match, so a change
    in ``webull_chain.py`` fails here, in the build, and not in the measured run."""
    assert (inspect.signature(mwc._ConcurrentChainBuilder._ask)
            == inspect.signature(WebullChainBuilder._ask))


# ------------------------------------------------------------ the counting reader
def test_the_counting_reader_lost_counts_when_threads_called_it_together(mwc):
    """The counters are read, added to and written back by several threads. A reader that looks
    at two of them in the middle of an update sees one moved and the other not. The inner
    reader answers nothing every time, so at every moment the request count, the empty-answer
    count and the number of timings must be equal. 8 threads write, one reads."""
    class _Silent:
        def snapshot(self, symbols):
            return {}

    counting = mwc._CountingReader(_Silent())
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    torn: list[dict] = []
    done = threading.Event()

    def look() -> None:
        while not done.is_set():
            seen = counting.summary()
            if not (seen["snapshot_requests"] == seen["snapshot_empty_answers"]
                    == len(seen["snapshot_latencies_s"])):
                torn.append(seen)

    reader_thread = threading.Thread(target=look)
    writers = [
        threading.Thread(target=lambda: [counting.snapshot(["A"]) for _ in range(500)])
        for _ in range(8)
    ]
    try:
        reader_thread.start()
        for t in writers:
            t.start()
        for t in writers:
            t.join(timeout=60)
    finally:
        done.set()
        reader_thread.join(timeout=10)
        sys.setswitchinterval(old)

    assert not torn, "a read caught the counters half-updated"
    final = counting.summary()
    assert final["snapshot_requests"] == final["snapshot_empty_answers"] == 4000
    assert len(final["snapshot_latencies_s"]) == 4000


def test_the_first_parallel_request_built_the_sdk_client_in_two_threads(mwc):
    """The credentialed reader builds its SDK client the first time it is used, with no lock.
    Two threads arriving together on a cold reader could build it twice, and the build makes
    a network call. The first request must run alone; later ones may overlap."""
    class _SlowInner:
        def __init__(self):
            self._lock = threading.Lock()
            self.entered = 0
            self.entered_when_the_first_woke = None

        def snapshot(self, symbols):
            with self._lock:
                index = self.entered
                self.entered += 1
            time.sleep(0.05 if index == 0 else 0.03)
            if index == 0:
                with self._lock:
                    self.entered_when_the_first_woke = self.entered
            return {"A": "ok"}

    inner = _SlowInner()
    counting = mwc._CountingReader(inner)
    start = threading.Barrier(4)

    def go() -> None:
        start.wait(timeout=5)
        counting.snapshot(["A"])

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert inner.entered_when_the_first_woke == 1, "a second thread entered a cold reader"
    assert counting.snapshot_requests == 4
    assert counting.max_in_flight >= 2, "the warm-up lock serialised every request, not one"


def test_an_empty_answer_was_counted_as_an_answer(mwc):
    """The reader returns ``{}`` for a request that failed (it never raises). R3 must see how
    many of its requests failed, so the counting reader keeps that number apart."""
    class _Inner(_ThreadedReader):
        def snapshot(self, symbols):
            return {} if symbols == ["bad"] else {"A": "ok"}

    counting = mwc._CountingReader(_Inner())
    counting.snapshot(["A"])
    counting.snapshot(["bad"])
    counting.snapshot(["bad"])

    assert counting.snapshot_requests == 3
    assert counting.snapshot_empty_answers == 2


# ------------------------------------------------------------------ the option
def test_a_concurrency_outside_the_allowed_range_was_clamped_not_refused(mwc, monkeypatch):
    """A value the script cannot honour is refused with a reason. It is never moved into range
    (a clamp would run a different experiment from the one asked for). ``run`` is stubbed, so
    a validator that lets a value through can never reach a reader."""
    monkeypatch.setattr(mwc, "_load_env", lambda path: 0)
    monkeypatch.setattr(mwc, "run", lambda *a, **k: {"measured": False, "reason": "stub"})
    for bad in ("0", "-2", str(mwc.MAX_CONCURRENCY + 1), "two"):
        monkeypatch.setattr(sys, "argv", ["measure_webull_chain.py", "--concurrency", bad])
        with pytest.raises(SystemExit) as raised:
            mwc.main()
        assert raised.value.code == 2, bad


@pytest.mark.parametrize("with_data_dir", [False, True])
def test_the_concurrency_option_was_not_passed_to_the_run(
    mwc, monkeypatch, tmp_path, with_data_dir,
):
    """Both ways ``main`` calls ``run`` (a private temp directory, or the one named by
    ``--data-dir``) must carry the option, and must carry 1 when it is not given."""
    seen = {}

    def fake_run(cycles, interval_s, data_dir, *, concurrency=1):
        seen["concurrency"] = concurrency
        return {"measured": False, "reason": "test stub"}

    monkeypatch.setattr(mwc, "run", fake_run)
    monkeypatch.setattr(mwc, "_load_env", lambda path: 0)
    where = ["--data-dir", str(tmp_path)] if with_data_dir else []

    monkeypatch.setattr(sys, "argv", ["measure_webull_chain.py", "--cycles", "1", *where])
    mwc.main()
    assert seen["concurrency"] == 1, "the default must be today's serial behaviour"

    monkeypatch.setattr(sys, "argv", ["measure_webull_chain.py", "--cycles", "1",
                                      "--concurrency", "3", "--confirm-flat-book", *where])
    mwc.main()
    assert seen["concurrency"] == 3


@pytest.mark.parametrize("bad", [2.5, 3.0, "3", True, None])
def test_a_concurrency_that_was_not_a_whole_number_was_truncated_not_refused(
    mwc, tmp_path, bad,
):
    """``int(2.5)`` is 2 and ``int(True)`` is 1: a caller who asked for something else would get a
    different experiment and never be told. The builder refuses anything that is not an int."""
    with pytest.raises(ValueError, match="concurrency"):
        mwc._ConcurrentChainBuilder(_ThreadedReader(), tmp_path / "data", concurrency=bad,
                                    rate_ledger_dir=tmp_path / "rate")


def test_a_parallel_run_started_without_the_operator_saying_the_book_was_flat(
    mwc, monkeypatch, capsys,
):
    """At N above 1 the run is real burst traffic on the live bot's key, inside its own request
    limit. It must not start unless the person running it said no position is open. Refused at
    parse time, with the reason, before any reader is built."""
    ran = []
    monkeypatch.setattr(mwc, "run", lambda *a, **k: ran.append(k) or {"measured": False})
    monkeypatch.setattr(mwc, "_load_env", lambda path: 0)
    monkeypatch.setattr(sys, "argv", ["measure_webull_chain.py", "--concurrency", "3"])

    with pytest.raises(SystemExit) as raised:
        mwc.main()

    assert raised.value.code == 2
    assert ran == []
    err = capsys.readouterr().err
    assert "--confirm-flat-book" in err
    assert "request limit" in err
    assert "no position is open" in err


def test_a_serial_run_was_refused_for_want_of_a_flat_book_confirmation(mwc, monkeypatch):
    """The default (1) is the bot's own serial loop and is unchanged: no confirmation needed. With
    the flag, a parallel run is allowed and carries the setting through."""
    seen = []

    def fake_run(cycles, interval_s, data_dir, *, concurrency=1):
        seen.append(concurrency)
        return {"measured": False, "reason": "test stub"}

    monkeypatch.setattr(mwc, "run", fake_run)
    monkeypatch.setattr(mwc, "_load_env", lambda path: 0)

    monkeypatch.setattr(sys, "argv", ["measure_webull_chain.py", "--cycles", "1"])
    mwc.main()
    monkeypatch.setattr(sys, "argv", ["measure_webull_chain.py", "--cycles", "1",
                                      "--concurrency", "1"])
    mwc.main()
    monkeypatch.setattr(sys, "argv", ["measure_webull_chain.py", "--cycles", "1",
                                      "--concurrency", "3", "--confirm-flat-book"])
    mwc.main()

    assert seen == [1, 1, 3]


def test_the_report_did_not_say_how_many_requests_ran_at_once(mwc, monkeypatch, tmp_path):
    """R3 compares runs at different settings. A report that does not carry the setting, the
    most requests seen in flight, and per-request times cannot be told apart from another run."""
    class _Snap:
        spot = 100.0
        underlying_last = 100.0
        underlying_last_ts = None
        quotes = ()
        data_age_s = 0.0

    class _SleepyReader(_ThreadedReader):
        def snapshot(self, symbols):
            time.sleep(0.05)
            return super().snapshot(symbols)

    class _ParallelBuilder:
        def __init__(self, reader, data_dir, *, concurrency):
            self.reader = reader
            self.concurrency = concurrency

        @property
        def last_cycle_stats(self):
            return {"hot_asked": 0, "hot_answered": 0, "warm_asked": 0, "warm_answered": 0,
                    "listing_size": 1, "hot_symbols": frozenset()}

        def fetch(self, now):
            self.reader.snapshot(["first"])  # the first request of a run goes alone
            together = threading.Barrier(self.concurrency)

            def go() -> None:
                together.wait(timeout=5)
                self.reader.snapshot(["A"])

            threads = [threading.Thread(target=go) for _ in range(self.concurrency)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
            return _Snap()

    monkeypatch.setattr(mwc, "_build_reader", lambda: (_SleepyReader(), None))
    monkeypatch.setattr(mwc, "_build_pyth_client", lambda: (None, "no key"))
    monkeypatch.setattr(mwc, "_pyth_underlying", lambda: None)
    monkeypatch.setattr(mwc, "_ConcurrentChainBuilder", _ParallelBuilder)

    report = mwc.run(cycles=1, interval_s=0.0, data_dir=tmp_path, concurrency=3)

    assert report["concurrency"] == 3
    assert report["m4_max_in_flight"] == 3
    assert report["m4_snapshot_request_seconds"]["p50"] is not None
    assert report["m4_snapshot_empty_answers"] == 0
