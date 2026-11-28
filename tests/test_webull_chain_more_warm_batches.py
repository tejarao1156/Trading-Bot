"""More of the affordable ``long_term`` window is read every read, only on a read with no failed request (R1 step 1, 26 Nov 2026).

THE MISTAKE. The warm tier is asked 6 batches a read, 4 of them for ``long_term``'s window (N5, 20 Nov 2026). On a normal
day (24 and 25 Nov) the window is more than 4 batches of 20 symbols once the dear contracts are moved out of it, so the
window is read every second read: 40 to 47 percent of its rows in the recorded book were a copy carried from the read
before, and the what-if grader and the gate-first record found 40 to 47 percent of the window's rows older than 30 s.
About 200 of the 240 option requests a minute went unused. The research brief
(``docs/audit/research/more-tesla-data-2026-11-26.md``, section 7) asks for step 1 only: priority 4 to 7 batches and warm 6 to
9, the extra 3 batches only on a read where no option request has failed before the warm pass. On a slow day (23 Nov: 1,836
read timeouts, 1 read in 100 with no failed request) the vendor is the limit, and more requests make it worse, so the warm pass
stays exactly as it was.

WHAT THESE TESTS PIN. The two clean-read constants (9 and 7), the two fallback constants (6 and 4: today's counts, so the split
is 4/2 and never 5/1), the guard (a failed request of ANY kind before the warm pass, or an outcome the builder cannot read,
gives the fallback), that nothing else moves (the hot band, its 90 percent floor, the budget, the 240 window, R4's send-order
counting, the stop after a 429), and the record of which counts a read used. Nothing here touches a network: a fake reader with the
ordered calls, the dispatcher's own code on virtual time (``SimLanes``), one thread.

FIX ROUND 1 (26 Nov 2026, after the adversarial review). Tests added for: a rollback of ONE constant that stopped the boot (SF1); a
429 that kept no memory, so the first clean read after the 900 s pause asked 9 again (SF2); a read whose answers were slow but all
arrived, which paid a whole extra round (SF3); a failure of kind "unclassified" or "rate_limit" that was not a failure (SF4); a
replaced ``_ask`` that was never run by its own test, and one that counted no request at all and read clean (SF5); a stock print or
a listing page that failed in a read that was called clean (N9); and two record values that no test pinned (N8).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import re
import threading
from pathlib import Path

import pytest

import tbot.data.webull_chain as wc
from tbot.data.webull_chain import (
    SYMBOLS_PER_REQUEST,
    SelectionBand,
    StockPrint,
    WebullChainBuilder,
)
from tests.test_a_lost_warm_batch_left_no_record import LINE as WARM_BATCHES_LINE
from tests.test_the_open_time_breaker import _Clock
from tests.test_webull_chain_builder import FakeReader, VendorAnswer, _q, _raw
from tests.test_webull_chain_concurrency import Att, SimLanes
from tests.test_webull_chain_priority_band import (
    CAP,
    CHEAP_ASK,
    COLD_IV,
    DEAR_ASK,
    MONITOR_READ_OK,
    NOW,
    SPOT,
    WINDOW,
    _delta_of,
    _listing,
    _price,
    _priority_set,
    _warm_symbols,
)

PRIO_FALLBACK_SYMS, REST_FALLBACK_SYMS = 80, 40          # 4 and 2 batches of 20: today's split
PRIO_CLEAN_SYMS, REST_CLEAN_SYMS = 140, 40               # 7 and 2 batches of 20: step 1

COUNTS_LINE = re.compile(
    r"webull_chain: warm counts this read: batches (\d+), priority (\d+), regime (clean|failed_read|"
    r"unknown_outcomes|suspended|slow_read|rate_limited), option requests before the warm pass (\d+), failed (\d+|n/a), "
    r"elapsed before the warm pass (\d+\.\d)s")


class OrderedReader(FakeReader):
    """A fake reader with the two ordered calls (``snapshot_attempt`` and ``settle_snapshot_attempt``) the parallel
    path needs. ``script(n, batch)`` says what the ``n``-th request does: ``ok``, ``timeout``, ``server``,
    ``connection``, ``unclassified`` (an HTTP 401, 403 or 404, or an exception nobody can classify), ``rate_limit``, ``empty``
    (answered, nothing in it) or ``raise``. A settled 429 opens the fake's breaker the way the real reader's does."""

    def __init__(self, *a, script=None, **k):
        super().__init__(*a, **k)
        self.script = script or (lambda n, batch: "ok")
        self.attempts: list[list[str]] = []
        self.settled: list[int] = []
        self.n = 0
        self._lock = threading.Lock()

    def snapshot_attempt(self, symbols):
        with self._lock:
            self.n += 1
            n = self.n
            self.attempts.append(list(symbols))
        kind = self.script(n, list(symbols))
        if kind == "raise":
            raise RuntimeError("boom")
        if kind == "timeout":
            return Att({}, timed_out=True, took_s=3.0, label=n, kind="timeout", error=TimeoutError())
        if kind == "server":
            return Att({}, took_s=0.3, label=n, kind="server", error=RuntimeError("HTTP 503"))
        if kind == "connection":
            return Att({}, took_s=0.3, label=n, kind="connection", error=ConnectionError("reset"))
        if kind == "unclassified":
            return Att({}, took_s=0.3, label=n, kind="unclassified", error=RuntimeError("HTTP 401"))
        if kind == "rate_limit":
            return Att({}, took_s=0.1, label=n, kind="rate_limit", error=RuntimeError("HTTP 429"))
        if kind == "empty":
            return Att({}, took_s=0.3, label=n)
        return Att(FakeReader.snapshot(self, symbols), took_s=0.3, label=n)

    def settle_snapshot_attempt(self, attempt):
        self.settled.append(attempt.label)
        if attempt.kind == "rate_limit":
            self.breaker = "a rate-limit pause"


class CountingReader(OrderedReader):
    """An :class:`OrderedReader` that also says how many HTTP 429 answers it has recorded, as the real reader does
    (``WebullQuotes.rate_limits_seen``): the count goes up when a settled attempt is a 429, and a test raises it by hand for a 429
    that another request of the same reader met (a held read, an entry read, the stock print, the listing)."""

    rate_limits_seen = 0

    def settle_snapshot_attempt(self, attempt):
        super().settle_snapshot_attempt(attempt)
        if attempt.kind == "rate_limit":
            self.rate_limits_seen += 1


@dataclasses.dataclass
class World:
    builder: WebullChainBuilder
    reader: OrderedReader
    rows: list
    state: dict
    clock: _Clock
    asks: list      # (symbols passed in, request_cap, symbols actually asked), every _ask call

    def read(self, minutes: float = 1.0):
        """One chain read, ``minutes`` after the last (virtual time)."""
        self.state["t"] += dt.timedelta(minutes=minutes)
        self.reader.stock = StockPrint(price=SPOT, bid=SPOT - 0.1, ask=SPOT + 0.1,
                                       quote_time=self.state["t"] - dt.timedelta(seconds=1))
        return self.builder.fetch(self.state["t"])

    def warm_calls(self):
        return [a for a in self.asks if a[1] is not None]

    def hot_calls(self):
        return [a for a in self.asks if a[1] is None]

    def failing_next(self, offset: int, kind: str = "timeout"):
        """Make the request ``offset`` places after the last one fail with ``kind``, once."""
        target = self.reader.n + offset
        self.reader.script = lambda n, batch: kind if n == target else "ok"


def _world(tmp_path: Path, sub: str, *, script=None, window: dict | None = WINDOW, dear: bool = False,
           concurrency: int | None = 6, took_s: float | None = None, budget_s: float = 10.0,
           reader_cls=OrderedReader, builder_cls=WebullChainBuilder, spy: bool = True, **builder_kw) -> World:
    rows = _listing()
    state = {"t": NOW - dt.timedelta(minutes=1)}
    clock = _Clock()

    def answer(row):
        def make():
            quote = _q(row.occ_symbol, "TSLA", row.expiry, row.right, row.strike,
                       delta=_delta_of(row, state["t"]) * (1 if row.right == "C" else -1),
                       iv=COLD_IV - wc.COLD_SKEW_MARGIN_IV)
            return VendorAnswer(quote, state["t"] - dt.timedelta(seconds=2))
        return make

    reader = reader_cls(listing_pages=[[_raw(r.occ_symbol) for r in rows]],
                        answers={r.occ_symbol: answer(r) for r in rows}, script=script)
    if took_s is not None:
        original = reader.snapshot_attempt

        def slow(symbols, original=original):
            attempt = original(symbols)
            return dataclasses.replace(attempt, took_s=took_s) if attempt.kind != "rate_limit" else attempt

        reader.snapshot_attempt = slow
    win = dict(window, priority_max_ask=CAP) if (window and dear) else (window or {})
    band = SelectionBand(hot_max_dte=21, warm_max_dte=90, **win)
    (tmp_path / sub).mkdir(parents=True, exist_ok=True)
    kw = dict(builder_kw)
    if concurrency is not None:
        kw["concurrency"] = concurrency
    builder = builder_cls(
        reader, tmp_path / sub, rate_ledger_dir=tmp_path / sub / "rate", band=band, clock=clock,
        wall_clock=lambda: state["t"], budget_s=budget_s, **kw)
    if concurrency is not None and concurrency > 1:
        builder._new_lanes = SimLanes(clock)
    asks: list = []
    if spy:
        original_ask = builder._ask

        def spy_ask(symbols, budget_left, now, *, request_cap):
            answers, asked = original_ask(symbols, budget_left, now, request_cap=request_cap)
            asks.append((list(symbols), request_cap, list(asked)))
            return answers, asked

        builder._ask = spy_ask
    return World(builder, reader, rows, state, clock, asks)


def _dear_world(tmp_path: Path, sub: str, *, rolled_back=None, **kw):
    """A world whose window rows are priced: two of every three window symbols (sorted) are dear, so the cheap
    part of the window is smaller than the clean read's 7 batches (140 symbols) and larger than today's 4 (80). With
    ``rolled_back`` (the test's ``monkeypatch``) the builder is made after the documented rollback edit."""
    w = (_world(tmp_path, sub, dear=True, **kw) if rolled_back is None
         else _world_after_the_rollback(tmp_path, sub, rolled_back, dear=True, **kw))
    window = sorted(_priority_set(w.rows) & _warm_symbols(w.rows))
    dear = {s for i, s in enumerate(window) if i % 3 != 0}
    _price(w, {s: (DEAR_ASK if s in dear else CHEAP_ASK) for s in window})
    return w, [s for s in window if s not in dear]


def _world_after_the_rollback(tmp_path: Path, sub: str, monkeypatch, **kw) -> World:
    """The documented rollback, applied: the two clean-read constants back to today's 6 and 4 while the builder is made (the edit and
    the restart), then the module's constants are put back for the rest of the test. ``monkeypatch`` is the test's own and is never
    ``undo()``ne: the suite's isolation patches share it."""
    shipped = (wc.WARM_REQUESTS_PER_CYCLE, wc.WARM_PRIORITY_BATCHES)
    monkeypatch.setattr(wc, "WARM_REQUESTS_PER_CYCLE", 6)
    monkeypatch.setattr(wc, "WARM_PRIORITY_BATCHES", 4)
    try:
        return _world(tmp_path, sub, **kw)
    finally:
        monkeypatch.setattr(wc, "WARM_REQUESTS_PER_CYCLE", shipped[0])
        monkeypatch.setattr(wc, "WARM_PRIORITY_BATCHES", shipped[1])


# ================================================================== the constants
def test_the_clean_read_counts_were_not_the_ones_the_brief_names(real_chain_concurrency):
    """Step 1 of the brief: priority 4 to 7 and warm 6 to 9, the rest keeps its 2 batches. The fallback pair is today's 6 and 4,
    and the 240 window, the hot floor, the six requests in flight and the two retries do not move."""
    assert wc.WARM_REQUESTS_PER_CYCLE == 9 and wc.WARM_PRIORITY_BATCHES == 7
    assert wc.WARM_REQUESTS_FALLBACK == 6 and wc.WARM_PRIORITY_FALLBACK == 4
    assert wc.WARM_REQUESTS_PER_CYCLE - wc.WARM_PRIORITY_BATCHES == 2 == wc.WARM_REQUESTS_FALLBACK - wc.WARM_PRIORITY_FALLBACK
    assert wc.SNAPSHOT_REQUESTS_PER_60S == 240 and wc.HOT_MIN_COVERAGE == 0.90
    assert wc.CHAIN_CONCURRENCY == 6 and wc.CHAIN_RETRIES == 2
    for name in ("WARM_REQUESTS_FALLBACK", "WARM_PRIORITY_FALLBACK", "WARM_REQUESTS_PER_CYCLE", "WARM_PRIORITY_BATCHES"):
        assert name in wc.__all__, name


@pytest.mark.parametrize("bad", [-1, 10, 2.5, True, "3"])
def test_a_priority_share_above_the_clean_cap_was_accepted(bad, tmp_path):
    """The bound follows the new cap: 10 is refused with a reason, as are a negative, a fraction, a bool and a string."""
    with pytest.raises(ValueError):
        WebullChainBuilder(FakeReader(), tmp_path, rate_ledger_dir=tmp_path / "rate", warm_priority_batches=bad)


def test_a_priority_share_of_seven_was_refused_at_the_new_cap(tmp_path):
    """The bound follows the new cap: 7 was refused at the cap of 6 and is the shipped clean share now; 9 (all of it) is the last
    accepted value."""
    for share in (7, 9, 0):
        WebullChainBuilder(FakeReader(), tmp_path, rate_ledger_dir=tmp_path / f"rate{share}", warm_priority_batches=share)


# ================================================================== what a clean read does
def test_the_affordable_window_waited_two_reads_for_a_fresh_quote(tmp_path, monkeypatch):
    """Once the dear contracts are out of the priority class the cheap window is more than 4 batches and fewer than 7. On a clean
    read every cheap window row is FETCHED in that read (``fetched_at`` is the read's own start, ``carried`` is False); at today's 4
    batches some of them are a copy from the read before. The control is the same world on the rollback constants."""
    w, cheap = _dear_world(tmp_path, "clean")
    assert PRIO_FALLBACK_SYMS < len(cheap) <= PRIO_CLEAN_SYMS, f"the fixture is wrong: the cheap window is {len(cheap)} symbols"
    for _ in range(4):
        assert w.read() is not None
    for _ in range(3):
        book = w.read()
        assert book is not None
        held = {q.occ_symbol: q for q in book.quotes}
        carried = [s for s in cheap if held[s].carried or held[s].fetched_at != w.state["t"]]
        assert not carried, f"{len(carried)} cheap window rows were a copy from an earlier read on a clean read"
    assert w.builder.last_cycle_stats["warm_regime"] == "clean"

    old, old_cheap = _dear_world(tmp_path, "old", rolled_back=monkeypatch)
    assert old_cheap == cheap
    for _ in range(4):
        assert old.read() is not None
    stale_reads = 0
    for _ in range(3):
        book = old.read()
        held = {q.occ_symbol: q for q in book.quotes}
        stale_reads += any(held[s].carried or held[s].fetched_at != old.state["t"] for s in cheap)
    assert stale_reads == 3, "the control did not show the old two-read cadence: the fixture proves nothing"


def test_a_clean_read_sent_the_old_counts(tmp_path):
    """The first clean read asks 9 batches: 7 for the window (140 symbols), then the rest's 2 (40 symbols), in that order; the
    cap handed to the dispatcher is 9."""
    w = _world(tmp_path, "nine")
    assert w.read() is not None
    [(to_ask, cap, asked)] = w.warm_calls()
    prio = _priority_set(w.rows)
    assert cap == 9 and len(to_ask) == 180 and asked == to_ask
    assert all(s in prio for s in to_ask[:PRIO_CLEAN_SYMS]), "a symbol outside the window took one of the 7 reserved batches"
    assert not any(s in prio for s in to_ask[PRIO_CLEAN_SYMS:]), "the rest got no slots"
    stats = w.builder.last_cycle_stats
    assert (stats["warm_cap_used"], stats["warm_priority_used"], stats["warm_regime"]) == (9, 7, "clean")
    assert stats["pre_warm_failed_requests"] == 0


def test_the_rest_lost_its_two_batches_to_the_window(tmp_path):
    """The window is bigger than its 7 batches (the fixture's whole window is about 250 symbols, so it could take every slot), and the
    rest still gets its 2 batches every read, every read."""
    w = _world(tmp_path, "rest", window=WINDOW)
    prio = _priority_set(w.rows)
    for read in range(1, 7):
        assert w.read() is not None
        _to, cap, asked = w.warm_calls()[-1]
        assert cap == 9
        assert sum(1 for s in asked if s not in prio) >= REST_CLEAN_SYMS, f"the rest got fewer than 2 batches on read {read}"


# ================================================================== the guard
@pytest.mark.parametrize("kind", ["timeout", "server", "connection", "unclassified", "raise"])
def test_a_read_with_a_failed_request_sent_the_extra_warm_batches(kind, tmp_path):
    """One failed option request in the hot band (a timeout, a server error, a connection error, an "unclassified" failure (an HTTP
    401, 403 or 404, or an exception nobody can classify), a worker that raised) and the warm pass is today's: 6 batches, 4 for
    the window, 2 for the rest. The count of failed requests is on the stats. A guard is only proved by BOTH halves: the clean read
    before it asks 9 (so the test fails on a build with no extras at all, on a wrong count, and not only on a missing stats key)."""
    w = _world(tmp_path, kind)
    assert w.read() is not None                              # warm up: a clean read, and the cold probe
    assert w.warm_calls()[-1][1] == 9, "the clean read before the failed one did not ask the extra batches"
    w.failing_next(3, kind)
    assert w.read() is not None
    [(to_ask, cap, _asked)] = w.warm_calls()[-1:]
    stats = w.builder.last_cycle_stats
    assert cap == 6 and len(to_ask) == 120, f"a read with a failed {kind} request asked {cap} warm batches"
    assert (stats["warm_cap_used"], stats["warm_priority_used"], stats["warm_regime"]) == (6, 4, "failed_read")
    assert stats["pre_warm_failed_requests"] >= 1


def test_a_failed_request_in_the_cold_probe_sent_the_extra_warm_batches(tmp_path):
    """The cold-start probe is option requests of the same read: its first request failing is a failed read too."""
    w = _world(tmp_path, "probe", script=lambda n, batch: "timeout" if n == 1 else "ok")
    assert w.read() is not None
    assert w.warm_calls()[-1][1] == 6, "a read whose cold probe failed asked more than today's 6 warm batches"
    stats = w.builder.last_cycle_stats
    assert stats["warm_cap_used"] == 6 and stats["warm_regime"] == "failed_read"
    w.reader.script = lambda n, batch: "ok"
    assert w.read() is not None and w.warm_calls()[-1][1] == 9, "the next read, with no failure, did not ask the extra batches"


def test_an_empty_answer_was_counted_as_a_failed_request(tmp_path):
    """The brief's guard is the timing line's ``failed`` count: a request that was ANSWERED with nothing in it (an empty, valid vendor
    answer) is not a failure; a timeout, a connection error, a server error, a 429 and a worker that raised are."""
    w = _world(tmp_path, "empty")
    assert w.read() is not None
    w.failing_next(3, "empty")
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert stats["warm_regime"] == "clean" and stats["pre_warm_failed_requests"] == 0 and stats["warm_cap_used"] == 9


def test_a_guarded_read_moved_the_old_warm_split(tmp_path, monkeypatch):
    """The detail the brief says the build must pin: the priority share scales with the warm cap, so 7 of 9 on a read of 6 batches
    would split 5/1. The fallback is today's 4/2, EXACTLY: the same symbols in the same order as a world on the rollback
    constants, and 80 + 40 symbols and not 100 + 20."""
    # the FIRST read of both worlds fails one hot request (the 4th request: the cold probe is 1 or 2), so both start from the
    # same state and the warm pass of that read is the whole comparison
    fail_fourth = lambda n, batch: "server" if n == 4 else "ok"      # noqa: E731
    shipped = _world(tmp_path, "shipped", script=fail_fourth)
    control = _world_after_the_rollback(tmp_path, "control", monkeypatch, script=fail_fourth)
    for w in (shipped, control):
        assert w.read() is not None
    to_shipped, cap_shipped, asked_shipped = shipped.warm_calls()[-1]
    to_control, cap_control, asked_control = control.warm_calls()[-1]
    assert shipped.builder.last_cycle_stats["warm_regime"] == "failed_read"
    assert (cap_shipped, cap_control) == (6, 6)
    assert to_shipped == to_control and asked_shipped == asked_control, "the guarded read is not the old read"
    prio = _priority_set(shipped.rows)
    assert sum(1 for s in to_shipped if s in prio) == PRIO_FALLBACK_SYMS
    assert sum(1 for s in to_shipped if s not in prio) == REST_FALLBACK_SYMS


def test_a_failed_read_kept_the_next_read_on_the_old_counts(tmp_path):
    """The failure count belongs to ONE read: it is zeroed at the top of every read. A read that failed is followed by a clean read that
    gets the clean counts again (no memory of the failed read), and a failure INSIDE the warm pass does not change the counts of the
    read it is in: they were decided before the pass."""
    w = _world(tmp_path, "reset")
    assert w.read() is not None
    w.failing_next(3, "server")
    assert w.read() is not None and w.builder.last_cycle_stats["warm_cap_used"] == 6
    w.reader.script = lambda n, batch: "ok"
    assert w.read() is not None
    assert w.builder.last_cycle_stats["warm_cap_used"] == 9 and w.builder.last_cycle_stats["pre_warm_failed_requests"] == 0

    warm = _warm_symbols(w.rows)
    first_warm = {}

    def script(n, batch):
        if batch[0] in warm and not first_warm:
            first_warm["n"] = n
            return "timeout"
        return "ok"

    w.reader.script = script
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert first_warm, "no warm request went: the fixture is wrong"
    assert stats["warm_cap_used"] == 9 and stats["warm_regime"] == "clean" and stats["pre_warm_failed_requests"] == 0, (
        "a failure inside the warm pass moved the counts the pass was already given")
    w.reader.script = lambda n, batch: "ok"
    assert w.read() is not None and w.builder.last_cycle_stats["warm_cap_used"] == 9


def test_the_guard_read_a_record_only_switch(tmp_path, monkeypatch):
    """The guard reads its own counter, never the timing record's proxy: with ``CHAIN_TIMING_RECORD`` off a failed read still gets
    today's 6 batches, and a clean read still gets 9."""
    monkeypatch.setattr(wc, "CHAIN_TIMING_RECORD", False)
    w = _world(tmp_path, "norecord")
    assert w.read() is not None and w.builder.last_cycle_stats["warm_cap_used"] == 9
    w.failing_next(3, "server")
    assert w.read() is not None
    assert w.builder.last_cycle_stats["warm_cap_used"] == 6 and w.builder.last_cycle_stats["warm_regime"] == "failed_read"


def _counting_ask(*, count_requests: bool):
    """The shape of ``scripts/measure_webull_chain.py``'s ``_ConcurrentChainBuilder._ask``: a replaced ``_ask`` that sends every batch
    through the plain ``snapshot`` call. With ``count_requests`` it also counts the request, as the script does, and records no
    outcome; without it, it counts nothing at all."""
    ran: list[int | None] = []

    def _ask(self, symbols, budget_left, now, *, request_cap):
        ran.append(request_cap)
        out, asked = {}, []
        for i in range(0, len(symbols), SYMBOLS_PER_REQUEST):
            batch = symbols[i:i + SYMBOLS_PER_REQUEST]
            if count_requests:
                self._cycle_option_requests += 1
            out.update(self._reader.snapshot(batch))
            asked.extend(batch)
            if request_cap is not None and (i // SYMBOLS_PER_REQUEST) + 1 >= request_cap:
                break
        return out, asked

    return _ask, ran


def test_a_read_whose_outcomes_were_not_known_was_called_clean(tmp_path):
    """Unknown is not zero. On the one-at-a-time path (R4's own rollback, ``CHAIN_CONCURRENCY`` 1, or a reader without the ordered
    calls) the builder cannot read a request's outcome, so it cannot say that none failed: today's counts, the regime says why, and
    the failed count is ``None`` and not 0. The same holds for a REPLACED ``_ask`` that counts its requests and records no outcome.
    Fix round 1 (SF5): the override really runs (the first build's test swapped the class under an instance attribute that still held
    the old ``_ask``, so the override was never called and this half proved nothing): the test fails if the override did not run."""
    serial = _world(tmp_path, "serial", concurrency=1)
    assert serial.read() is not None
    stats = serial.builder.last_cycle_stats
    assert (stats["warm_cap_used"], stats["warm_priority_used"], stats["warm_regime"]) == (6, 4, "unknown_outcomes")
    assert stats["pre_warm_failed_requests"] is None

    ask, ran = _counting_ask(count_requests=True)
    Override = type("Override", (WebullChainBuilder,), {"_ask": ask})
    w = _world(tmp_path, "override", concurrency=1, builder_cls=Override, spy=False)
    assert w.read() is not None
    assert len(ran) >= 2 and ran[-2] is None and ran[-1] == 6, f"the replaced _ask did not run for the hot pass and the warm pass: {ran}"
    stats = w.builder.last_cycle_stats
    assert stats["warm_regime"] == "unknown_outcomes" and stats["warm_cap_used"] == 6
    assert stats["pre_warm_failed_requests"] is None, "unknown outcomes were reported as a count"


def test_a_replaced_ask_that_counted_nothing_was_called_clean(tmp_path):
    """Positive evidence (fix round 1, SF5): a replaced ``_ask`` that counts no request leaves ``_cycle_option_requests`` at 0 and
    the outcomes read at 0, and 0 equals 0. The first build called that read clean and asked 9 batches, even when a request had
    failed (the review ran a case that asked 9 after a timeout). A read is clean only when at least one outcome was read AND every
    request sent had its outcome read."""
    ask, ran = _counting_ask(count_requests=False)
    Override = type("CountsNothing", (WebullChainBuilder,), {"_ask": ask})
    w = _world(tmp_path, "nocount", concurrency=1, builder_cls=Override, spy=False)
    assert w.read() is not None
    assert len(ran) >= 2 and ran[-2] is None, f"the replaced _ask did not run for the hot pass and the warm pass: {ran}"
    stats = w.builder.last_cycle_stats
    assert stats["warm_regime"] == "unknown_outcomes", f"a read in which nothing was counted was called {stats['warm_regime']} and asked {ran[-1]} warm batches"
    assert stats["warm_cap_used"] == 6 and stats["pre_warm_failed_requests"] is None


def test_the_measure_scripts_builder_asked_the_extra_warm_batches(tmp_path):
    """``scripts/measure_webull_chain.py`` with ``--concurrency`` above 1 builds ``_ConcurrentChainBuilder``, which replaces ``_ask``,
    counts each request and records no outcome. A hand run of that tool must measure today's counts and not step 1 (the entry says
    so): the script's own class, run through a read, says ``unknown_outcomes`` and asks 6. A direct test; before fix round 1 the entry
    claimed it with no test of the script."""
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "scripts" / "measure_webull_chain.py"
    spec = importlib.util.spec_from_file_location("measure_webull_chain_for_the_warm_counts", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    w = _world(tmp_path, "script", concurrency=2, builder_cls=module._ConcurrentChainBuilder, spy=False)
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert (stats["warm_regime"], stats["warm_cap_used"], stats["warm_priority_used"]) == ("unknown_outcomes", 6, 4)
    assert stats["pre_warm_failed_requests"] is None
    assert stats["warm_asked"] == 120, f"the measurement script's builder asked {stats['warm_asked']} warm symbols, not today's 120"


def test_the_suspended_sweep_got_warm_batches(tmp_path):
    """While a short-dated lot is held the warm sweep yields to the watch (HELD-WATCH-A): 0 batches, whatever the read's outcomes were,
    and the record says so."""
    w = _world(tmp_path, "held", suspend_warm_while_held=True, warm_suspend_held_provider=lambda: {"TSLA261211C00300000"})
    assert w.read() is not None
    assert w.warm_calls()[0][1] == 0 and w.warm_calls()[0][2] == []
    stats = w.builder.last_cycle_stats
    assert stats["warm_cap_used"] == 0 and stats["warm_regime"] == "suspended" and stats["warm_asked"] == 0
    assert stats["warm_priority_used"] == 0, "a suspended sweep said it reserved batches for the window (the share is bounded by the cap)"


def test_an_explicit_warm_count_was_overridden_by_the_guard(tmp_path):
    """A count handed to the constructor is the caller's own (the tests and the research tools): it applies on every read, clean or
    not, and the guard never widens it."""
    w = _world(tmp_path, "explicit", warm_requests_per_cycle=4, warm_priority_batches=3)
    assert w.read() is not None
    assert w.warm_calls()[-1][1] == 4
    w.failing_next(3, "server")
    assert w.read() is not None
    assert w.warm_calls()[-1][1] == 4 and w.builder.last_cycle_stats["warm_priority_used"] == 3
    none = _world(tmp_path, "explicit0", warm_requests_per_cycle=0)
    assert none.read() is not None
    assert none.warm_calls()[-1][1] == 0 and none.warm_calls()[-1][2] == []


def test_the_rollback_did_not_restore_the_old_counts(tmp_path, monkeypatch):
    """The documented rollback is the two constants back to 6 and 4, then a restart. A builder made after that behaves as today on every
    read: the same warm batches, in the same order, as a builder handed 6 and 4 explicitly (the code of 25 Nov), clean or not."""
    rolled = _world_after_the_rollback(tmp_path, "rolled", monkeypatch)
    explicit = _world(tmp_path, "explicit46", warm_requests_per_cycle=6, warm_priority_batches=4)
    for w in (rolled, explicit):
        for read in range(4):
            if read == 2:
                w.failing_next(3, "timeout")
            else:
                w.reader.script = lambda n, batch: "ok"
            assert w.read() is not None
    assert [(a[0], a[1], a[2]) for a in rolled.warm_calls()] == [(a[0], a[1], a[2]) for a in explicit.warm_calls()]
    assert [a[1] for a in rolled.warm_calls()] == [6, 6, 6, 6]
    assert rolled.reader.attempts == explicit.reader.attempts


# ================================================================== nothing else moved
def test_the_extra_warm_batches_moved_the_hot_band_or_its_floor(tmp_path, monkeypatch):
    """The hot band is the same list, in the same order, whatever the warm counts are; the 90 percent floor refuses a read the same
    way, before the warm pass; and a read whose hot pass takes the whole budget leaves the warm pass no more than it had."""
    def pair(name, **kw):
        return (_world(tmp_path, name + "-new", **kw), _world_after_the_rollback(tmp_path, name + "-old", monkeypatch, **kw))

    new, old = pair("hot")
    for w in (new, old):
        for _ in range(5):
            assert w.read() is not None
    assert [a[0] for a in new.hot_calls()] == [a[0] for a in old.hot_calls()], "the extra warm batches changed the hot band"
    assert wc.HOT_MIN_COVERAGE == 0.90

    # the floor: the first 3 hot requests of a read answer a server error (not retried), about 83 percent of the hot band is
    # answered, and both builds refuse the read before the warm pass
    for w in pair("floor"):
        assert w.read() is not None
        target = w.reader.n
        w.reader.script = lambda n, batch, target=target: "server" if target < n <= target + 3 else "ok"
        warm_before = len(w.warm_calls())
        assert w.read() is None, "a read under the 90 percent hot floor shipped a book"
        assert len(w.warm_calls()) == warm_before, "the warm pass ran on a read the hot floor refused"
        assert "hot coverage" in (w.builder.last_refusal or "")

    # a slow vendor: every request takes 3 s, so the hot band alone takes 9 of the 10 s budget
    sent = {}
    for name, w in zip(("new", "old"), pair("slow", took_s=3.0), strict=True):
        assert w.read() is not None
        started = w.clock.t
        assert w.read() is not None
        sent[name] = (len(w.hot_calls()[-1][2]), len(w.warm_calls()[-1][2]), w.clock.t - started)
    assert sent["new"][:2] == sent["old"][:2], f"the extra warm batches changed what a slow read could ask: {sent}"
    assert sent["new"][2] <= 10.0 + 3.0 + 1e-9, f"the extra warm batches stretched a read past its budget and one request: {sent}"


def test_the_extra_warm_batches_were_sent_after_a_429(tmp_path):
    """A 429 inside the warm pass stops the sending at once (item 13, 18 Nov): the 6 warm batches that went out together are all that goes, the 3 extra batches are never
    sent though the read had a cap of 9, and no retry is sent. The 429 is counted toward the breaker only in send order, so the first warm request is a slow one that is still
    in flight when the second answers 429: the breaker is still shut then, and only the stop itself keeps the extras back."""
    warm = _warm_symbols(_listing())
    seen: list[int] = []

    def script(n, batch):
        if batch[0] in warm:
            seen.append(n)
            return "timeout" if len(seen) == 1 else "rate_limit" if len(seen) == 2 else "ok"
        return "ok"

    w = _world(tmp_path, "r429")
    assert w.read() is not None                                   # a clean first read: no script yet
    w.reader.script = script
    w.reader.breaker = None
    before = w.reader.n
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert stats["warm_cap_used"] == 9, "the clean read had its cap of 9 and the 429 came inside the pass"
    warm_requests = [b for b in w.reader.attempts[before:] if b[0] in warm]
    assert len(seen) >= 2
    assert len(warm_requests) == 6, f"{len(warm_requests)} warm requests went after a 429 (6 were in flight together; no extra batch and no retry may follow)"
    assert len(w.warm_calls()[-1][2]) <= 6 * SYMBOLS_PER_REQUEST


def test_the_extra_warm_batches_went_past_the_rolling_window(tmp_path):
    """The extras are counted in the 240 window like any request and honour it by not asking. With the window left room for the hot pass
    and 5 more requests, the warm pass sends 5 batches and not its cap of 9, and the window is never exceeded."""
    probe = _world(tmp_path, "probe-cap")
    assert probe.read() is not None
    hot_requests = sum(-(-len(asked) // SYMBOLS_PER_REQUEST) for _to, _cap, asked in probe.hot_calls())
    assert hot_requests > 0
    w = _world(tmp_path, "tight", snapshot_requests_per_60s=hot_requests + 5)
    assert w.read() is not None
    [(_to, cap, asked)] = w.warm_calls()
    assert cap == 9 and len(asked) == 5 * SYMBOLS_PER_REQUEST, f"the window left room for 5 and {len(asked) // SYMBOLS_PER_REQUEST} went"
    assert w.builder._snapshot_limiter.remaining(w.state["t"] + dt.timedelta(seconds=5)) == 0, "the window was not spent"


def test_the_extra_warm_batches_cost_more_than_three_requests_a_read(tmp_path, monkeypatch):
    """The cost, per read: the same world after the rollback sends exactly 3 fewer option requests on a clean read (9 warm batches
    against 6), a clean read stays far under the 240 window, and the extra requests are all warm ones."""
    new = _world(tmp_path, "cost-new")
    old = _world_after_the_rollback(tmp_path, "cost-old", monkeypatch)
    counts = {}
    for name, w in (("new", new), ("old", old)):
        counts[name] = []
        for _ in range(5):
            before = w.reader.n
            assert w.read() is not None
            counts[name].append(w.reader.n - before)
    assert [n - o for n, o in zip(counts["new"], counts["old"], strict=True)] == [3, 3, 3, 3, 3], counts
    assert max(counts["new"]) <= 40, counts
    used = 240 - new.builder._snapshot_limiter.remaining(new.state["t"] + dt.timedelta(seconds=5))
    assert used <= 60, f"a read a minute used {used} of the 240 window"
    assert len(new.warm_calls()[-1][2]) // SYMBOLS_PER_REQUEST == 9 and len(old.warm_calls()[-1][2]) // SYMBOLS_PER_REQUEST == 6


# ================================================================== the record and the log
def test_the_chain_log_lines_the_monitor_reads_changed_with_the_new_counts(tmp_path, caplog):
    """The data-quality monitor's read line, the warm priority line and the warm batches line keep their exact format with 9 batches;
    the new counts line starts differently, matches none of the monitor's patterns and says which counts the read used."""
    w = _world(tmp_path, "log")
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        for _ in range(3):
            assert w.read() is not None
        w.failing_next(3, "server")
        assert w.read() is not None
    messages = [r.getMessage() for r in caplog.records]
    reads = [m for m in messages if m.startswith("webull_chain: hot ") and " warm " in m]
    assert len(reads) == 4
    for m in reads:
        assert MONITOR_READ_OK.match(m), m
        assert re.fullmatch(
            r"webull_chain: hot \d+/\d+ warm \d+/\d+ tradeable \d+/\d+, \d+ requests in [\d.]+s, "
            r"age -?\d+s \((?:measured_stamps|declared_delay): measured (?:\d+s|none), declared "
            r"(?:\d+s|none)\), stock (?:\d+s|unstamped|none), spot [\d.]+", m), m
    warm_lines = [m for m in messages if m.startswith("webull_chain: warm batches")]
    assert len(warm_lines) == 4 and all(WARM_BATCHES_LINE.fullmatch(m) for m in warm_lines)
    priority = [m for m in messages if m.startswith("webull_chain: warm priority")]
    assert len(priority) == 4
    for m in priority:
        assert re.fullmatch(
            r"webull_chain: warm priority: asked \d+ of \d+, rows held \d+ of \d+, age \(vendor stamp\) "
            r"p50 (?:\d+s|none) p90 (?:\d+s|none) max (?:\d+s|none), fetched p90 (?:\d+s|none), "
            r"unstamped \d+, warm rows held \d+ of \d+", m), m
    counts = [m for m in messages if m.startswith("webull_chain: warm counts")]
    assert len(counts) == 4, "one counts line a read that reached the warm pass"
    seen = []
    for m in counts:
        found = COUNTS_LINE.fullmatch(m)
        assert found, m
        assert not MONITOR_READ_OK.match(m) and not m.startswith("webull_chain: hot ")
        for words in ("hot coverage", "rate limited (HTTP 429)", "option snapshots at boot", "a snapshot batch of",
                      "snapshot timing", "option snapshots this read"):
            assert words not in m
        seen.append((int(found.group(1)), int(found.group(2)), found.group(3)))
    assert seen == [(9, 7, "clean")] * 3 + [(6, 4, "failed_read")], seen


def test_a_refused_read_wrote_a_counts_line_or_a_count(tmp_path, caplog):
    """A read the hot floor refuses never reaches the warm pass: no counts line, and the stats keep ``None`` (unknown is not zero)."""
    w = _world(tmp_path, "refused")
    assert w.read() is not None
    target = w.reader.n
    w.reader.script = lambda n, batch: "server" if target < n <= target + 6 else "ok"
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        assert w.read() is None
    stats = w.builder.last_cycle_stats
    assert stats["warm_cap_used"] is None and stats["warm_priority_used"] is None and stats["warm_regime"] is None
    assert stats["pre_warm_failed_requests"] is None
    assert not [r for r in caplog.records if r.getMessage().startswith("webull_chain: warm counts")]


def test_the_stats_did_not_say_which_counts_a_read_used(tmp_path):
    """Four keys in ``last_cycle_stats``: the cap and the priority share the read used, the regime that decided them, and the number of
    failed option requests before the warm pass (``None`` when the outcomes were not known)."""
    w = _world(tmp_path, "stats")
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    for key in ("warm_cap_used", "warm_priority_used", "warm_regime", "pre_warm_failed_requests"):
        assert key in stats, key
    assert stats["warm_asked"] == 180 and stats["warm_tier_size"] > 180


# ================================================================== fix round 1 (26 Nov 2026, after the adversarial review)
def _warm_lines(caplog, *, levelno=None):
    """The records the builder wrote about its warm CONSTANTS (a line of its own, at boot), not the per-read counts line."""
    return [r for r in caplog.records if r.getMessage().startswith("webull_chain: warm constants")
            and (levelno is None or r.levelno == levelno)]


# ---------------------------------------------------------------------------------------------------- SF1: the boot
def test_a_one_constant_rollback_left_a_bot_that_cannot_boot(tmp_path, monkeypatch, caplog):
    """The way back is ONE edit: ``WARM_REQUESTS_PER_CYCLE = 6``. The first build bounded the priority share (7) by that cap (6) and
    raised ``ValueError`` at the top level of ``build()``: the bot did not start, with a lot held. Now the builder boots, says once at
    INFO that step 1 is off, and every read asks today's 6 batches with 4 for the window, the same warm batches in the same order as a
    builder handed 6 and 4 (the code of 25 Nov)."""
    monkeypatch.setattr(wc, "WARM_REQUESTS_PER_CYCLE", 6)          # the one edit; WARM_PRIORITY_BATCHES stays 7
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        w = _world(tmp_path, "oneedit")                             # must not raise
    notes = _warm_lines(caplog)
    assert len(notes) == 1 and notes[0].levelno == logging.INFO and "step 1 is off" in notes[0].getMessage(), [n.getMessage() for n in notes]
    explicit = _world(tmp_path, "oneedit-explicit", warm_requests_per_cycle=6, warm_priority_batches=4)
    for world in (w, explicit):
        for read in range(4):
            if read == 2:
                world.failing_next(3, "timeout")
            else:
                world.reader.script = lambda n, batch: "ok"
            assert world.read() is not None
    assert [(a[0], a[1], a[2]) for a in w.warm_calls()] == [(a[0], a[1], a[2]) for a in explicit.warm_calls()]
    assert [a[1] for a in w.warm_calls()] == [6, 6, 6, 6]
    prio = _priority_set(w.rows)
    assert sum(1 for s in w.warm_calls()[0][0] if s in prio) == PRIO_FALLBACK_SYMS


@pytest.mark.parametrize("name, constants", [
    ("share above the cap", {"WARM_REQUESTS_PER_CYCLE": 9, "WARM_PRIORITY_BATCHES": 12}),
    ("negative share", {"WARM_REQUESTS_PER_CYCLE": 9, "WARM_PRIORITY_BATCHES": -1}),
    ("share that is a float", {"WARM_REQUESTS_PER_CYCLE": 9, "WARM_PRIORITY_BATCHES": 7.0}),
    ("share that is None", {"WARM_REQUESTS_PER_CYCLE": 9, "WARM_PRIORITY_BATCHES": None}),
    ("cap that is a string", {"WARM_REQUESTS_PER_CYCLE": "9", "WARM_PRIORITY_BATCHES": 7}),
    ("cap that is a bool", {"WARM_REQUESTS_PER_CYCLE": True, "WARM_PRIORITY_BATCHES": 7}),
    ("share above a cap that is above the fallback", {"WARM_REQUESTS_PER_CYCLE": 8, "WARM_PRIORITY_BATCHES": 9}),
])
def test_a_mis_set_pair_of_warm_constants_stopped_the_boot(name, constants, tmp_path, monkeypatch, caplog):
    """No mis-set pair of the two clean-read constants may stop the boot. The builder says so ONCE, at WARNING, when it is made (not at
    every read), and every read asks the fallback counts, 6 and 4 (step 1 is off until the file is fixed)."""
    for key, value in constants.items():
        monkeypatch.setattr(wc, key, value)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        w = _world(tmp_path, "misset")                              # must not raise
    warnings = _warm_lines(caplog, levelno=logging.WARNING)
    assert len(warnings) == 1, f"{name}: {[r.getMessage() for r in caplog.records]}"
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        for _ in range(3):
            assert w.read() is not None
    assert not _warm_lines(caplog), "the constants note was written again at a read"
    assert [a[1] for a in w.warm_calls()] == [6, 6, 6], f"{name}: asked {[a[1] for a in w.warm_calls()]}"
    prio = _priority_set(w.rows)
    assert sum(1 for s in w.warm_calls()[-1][0] if s in prio) == PRIO_FALLBACK_SYMS


@pytest.mark.parametrize("name, constants", [
    ("fallback share above the fallback cap", {"WARM_REQUESTS_FALLBACK": 6, "WARM_PRIORITY_FALLBACK": 8}),
    ("fallback cap that is a float", {"WARM_REQUESTS_FALLBACK": 6.5, "WARM_PRIORITY_FALLBACK": 4}),
    ("negative fallback cap", {"WARM_REQUESTS_FALLBACK": -1, "WARM_PRIORITY_FALLBACK": 4}),
    ("fallback cap that is a string", {"WARM_REQUESTS_FALLBACK": "6", "WARM_PRIORITY_FALLBACK": 4}),
])
def test_a_mis_set_fallback_pair_stopped_the_boot(name, constants, tmp_path, monkeypatch, caplog):
    """The same for the two fallback constants: the builder boots, says so once at WARNING, a clean read still asks 9 batches with 7
    for the window, and every other read asks today's 6 and 4 (the literal numbers the code keeps for this case)."""
    for key, value in constants.items():
        monkeypatch.setattr(wc, key, value)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        w = _world(tmp_path, "fbset")
    assert len(_warm_lines(caplog, levelno=logging.WARNING)) == 1, name
    assert w.read() is not None and w.warm_calls()[-1][1] == 9, f"{name}: a clean read did not ask 9"
    w.failing_next(3, "timeout")
    assert w.read() is not None
    to_ask, cap, _asked = w.warm_calls()[-1]
    prio = _priority_set(w.rows)
    assert cap == 6 and sum(1 for s in to_ask if s in prio) == PRIO_FALLBACK_SYMS, f"{name}: a failed read asked {cap} batches"


# ---------------------------------------------------------------------------------------------------- SF2: a 429 is remembered
def _last_hot_batch(w: World) -> tuple[str, ...]:
    """The last batch of the hot pass of the world's latest read: failing the request that carries it leaves the read above the 90 percent floor."""
    asked = w.hot_calls()[-1][2]
    size = len(asked) % SYMBOLS_PER_REQUEST or SYMBOLS_PER_REQUEST
    return tuple(asked[-size:])


def test_a_429_was_forgotten_when_its_read_ended(tmp_path, caplog):
    """He was asked (26 Nov 2026, 14:13:12 ET): the extra reading "only on reads where nothing failed, and it stops at once on any 'too many
    requests' answer from Webull". The first build stopped for ONE read and for the 900 s pause: the guard read only this read's two counters,
    so the first clean read after the pause asked 9 again. A 429 now keeps every later warm pass on today's 6 and 4 until the process
    restarts, and one WARNING says so, once. The 429 is met by the dispatcher itself (a reader with no counter of its own)."""
    w = _world(tmp_path, "latch")
    assert w.read() is not None and w.read() is not None
    assert w.warm_calls()[-1][1] == 9
    target = _last_hot_batch(w)
    w.reader.script = lambda n, batch: "rate_limit" if tuple(batch) == target else "ok"
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        assert w.read() is not None, "the 429 on the last hot batch left the hot band under its floor: the fixture is wrong"
        stats = w.builder.last_cycle_stats
        assert stats["pre_warm_failed_requests"] == 1, "a 429 was not counted as a failed request"
        assert stats["warm_regime"] == "rate_limited" and stats["warm_cap_used"] == 6
        w.reader.script = lambda n, batch: "ok"
        w.reader.breaker = None                                      # the 900 s pause is over
        for _ in range(5):
            assert w.read() is not None
            assert w.warm_calls()[-1][1] == 6 and len(w.warm_calls()[-1][0]) == 120, "a read after a 429 asked the extra batches"
            stats = w.builder.last_cycle_stats
            assert (stats["warm_regime"], stats["warm_cap_used"], stats["warm_priority_used"], stats["pre_warm_failed_requests"]) == ("rate_limited", 6, 4, 0)
    lines = [r for r in caplog.records if r.getMessage().startswith("webull_chain: warm counts: Webull answered")]
    assert len(lines) == 1 and lines[0].levelno == logging.WARNING, [r.getMessage() for r in lines]
    text = lines[0].getMessage()
    assert "until the process restarts" in text and "6" in text and "rate limited (HTTP 429)" not in text


def test_a_429_that_another_request_met_was_not_seen_by_the_extra_warm_batches(tmp_path, caplog):
    """Any request of the shared reader can meet the 429 (a held read, an entry read, the stock print, the listing), not only the scan:
    ``rate_limits_seen`` counts them all. A builder whose own requests all answered still stops the extra batches for good when the
    count rises between two reads. The control: a count that does not move leaves the clean counts."""
    w = _world(tmp_path, "other", reader_cls=CountingReader)
    for _ in range(3):
        assert w.read() is not None and w.warm_calls()[-1][1] == 9 and w.builder.last_cycle_stats["warm_regime"] == "clean"
    w.reader.rate_limits_seen += 1                                   # a held request met a 429 between the reads
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        for _ in range(4):
            assert w.read() is not None
            stats = w.builder.last_cycle_stats
            assert stats["warm_regime"] == "rate_limited" and w.warm_calls()[-1][1] == 6 and stats["warm_priority_used"] == 4
    lines = [r for r in caplog.records if r.getMessage().startswith("webull_chain: warm counts: Webull answered")]
    assert len(lines) == 1, "the latch line was not written exactly once"


def test_a_reader_counter_that_was_already_raised_at_boot_latched_a_fresh_builder(tmp_path):
    """The builder remembers the reader's count when it is made: a 429 that came before this builder existed (a test, or a reader that
    is shared) is not this builder's, so its reads are clean; a rise AFTER it was made latches."""

    class AlreadyRaised(CountingReader):
        rate_limits_seen = 3                      # the count when the builder is made

    w = _world(tmp_path, "boot", reader_cls=AlreadyRaised)
    for _ in range(2):
        assert w.read() is not None and w.builder.last_cycle_stats["warm_regime"] == "clean" and w.warm_calls()[-1][1] == 9
    w.reader.rate_limits_seen = 4
    assert w.read() is not None and w.builder.last_cycle_stats["warm_regime"] == "rate_limited" and w.warm_calls()[-1][1] == 6


def test_the_reader_did_not_count_a_429_from_every_request(tmp_path):
    """The REAL reader: ``rate_limits_seen`` goes up for a 429 of the scan, the entry read, the stock print and the listing (every request
    reaches ``_record_failure``), and does not move for a timeout or a server error."""
    from tests.test_the_open_time_breaker import (
        _Api,
        _rate_limited,
        _reader,
        _server_error,
        _symbols,
        _timeout,
    )
    from tests.test_the_open_time_breaker import _Clock as BreakerClock

    clock = BreakerClock()
    state = {"fail": None}
    api = _Api(clock, lambda n, c: state["fail"]() if state["fail"] else None)
    q = _reader(api, clock)
    assert q.rate_limits_seen == 0
    state["fail"] = _timeout
    q.snapshot(_symbols(20))
    state["fail"] = _server_error
    clock.t += 1000.0
    q.snapshot(_symbols(20))
    assert q.rate_limits_seen == 0, "a timeout or a server error was counted as a 429"
    state["fail"] = _rate_limited
    clock.t += 1000.0
    q.snapshot(_symbols(20))
    assert q.rate_limits_seen == 1, "a 429 of the scan was not counted"
    clock.t += 1000.0
    q.entry_snapshot(_symbols(1))
    assert q.rate_limits_seen == 2, "a 429 of the entry read was not counted"
    q._record_failure(_rate_limited(), 1, "stock_snapshot")
    q._record_failure(_rate_limited(), 1, "list_contracts")
    assert q.rate_limits_seen == 4, "a 429 of the stock print or the listing was not counted"


# ---------------------------------------------------------------------------------------------------- SF3: a slow read
def _pre_warm_s(w: World) -> float:
    return w.builder.last_cycle_stats["pre_warm_s"]


def test_a_slow_read_that_answered_everything_asked_the_extra_warm_batches(tmp_path, monkeypatch):
    """The guard counted FAILURES only. On 25 Nov 2026 from 09:58 to 10:32 ET every request was answered and slow (p50 up to 3.45 s,
    one read of 10.7 s a request); the guard called those reads clean and the extras cost one more slow round (the review's model: up to
    4.7 s more). A read that has already used more than ``WARM_CLEAN_MAX_PRE_WARM_S`` seconds before the warm pass keeps today's counts,
    and says ``slow_read``. The same world on fast answers stays clean. The bound is compared with ``>``: a read exactly at the bound is
    clean, a read just over is not."""
    fast = _world(tmp_path, "fast", took_s=0.3)
    slow = _world(tmp_path, "slow", took_s=1.5)
    for w in (fast, slow):
        assert w.read() is not None and w.read() is not None
    assert fast.builder.last_cycle_stats["warm_regime"] == "clean" and fast.warm_calls()[-1][1] == 9
    assert _pre_warm_s(fast) < wc.WARM_CLEAN_MAX_PRE_WARM_S < _pre_warm_s(slow)
    stats = slow.builder.last_cycle_stats
    assert (stats["warm_regime"], stats["warm_cap_used"], stats["warm_priority_used"]) == ("slow_read", 6, 4)
    assert stats["pre_warm_failed_requests"] == 0, "a read in which every request was answered said it had failures"
    assert slow.warm_calls()[-1][1] == 6 and len(slow.warm_calls()[-1][0]) == 120
    measured = _pre_warm_s(slow)
    for bound, regime in ((measured, "clean"), (measured - 0.001, "slow_read")):
        monkeypatch.setattr(wc, "WARM_CLEAN_MAX_PRE_WARM_S", bound)
        again = _world(tmp_path, f"edge-{regime}", took_s=1.5)
        assert again.read() is not None and again.read() is not None
        assert again.builder.last_cycle_stats["warm_regime"] == regime, (bound, _pre_warm_s(again))


def test_the_slow_read_gate_was_a_number_nobody_measured(tmp_path):
    """The bound is 4.0 s (40 percent of the 10 s budget), read from the bot's log of 24 and 25 Nov 2026: the read p50 was 1.65 and 1.70 s
    and the p90 3.5 and 4.7 s; the time before the warm pass was over 4.0 s on 1.5 to 3.9 percent (24 Nov) and 7.5 to 10.8 percent (25 Nov) of the
    reads, and over 3.0 s on 3.6 to 13.7 and 12.1 to 19.8 percent (estimates: the log has no time for the hot pass alone). The constant and its
    word are pinned here; a different number is a decision with a new measurement."""
    assert wc.WARM_CLEAN_MAX_PRE_WARM_S == 4.0
    assert "WARM_CLEAN_MAX_PRE_WARM_S" in wc.__all__


def test_the_elapsed_time_before_the_warm_pass_was_not_recorded(tmp_path):
    """The record: ``pre_warm_s`` in the stats and ``elapsed before the warm pass`` on the counts line, so the first live session can say how
    many reads the gate held back and whether 4.0 s is right. ``None`` on a read that never reached the warm pass (unknown is not zero)."""
    w = _world(tmp_path, "elapsed", took_s=0.3)
    assert w.builder.last_cycle_stats is None
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert isinstance(stats["pre_warm_s"], float) and 0.0 < stats["pre_warm_s"] < 4.0


def test_a_refused_read_recorded_the_time_before_a_warm_pass_that_never_ran(tmp_path):
    w = _world(tmp_path, "refused-time")
    assert w.read() is not None
    target = w.reader.n
    w.reader.script = lambda n, batch: "server" if target < n <= target + 6 else "ok"
    assert w.read() is None
    assert w.builder.last_cycle_stats["pre_warm_s"] is None


# ---------------------------------------------------------------------------------------------------- SF4: the two kinds nobody tested
def test_a_429_in_the_hot_band_was_not_counted_as_a_failed_request(tmp_path):
    """"rate_limit" in the failure list (the review's mutant MR04): one 429 on the last hot batch is one failed request, and the read says
    ``rate_limited`` and not ``clean``. With the real reader a settled 429 opens the 900 s breaker before the warm pass, so no extra batch
    goes either way; only the record would say ``clean``."""
    w = _world(tmp_path, "r429-hot")
    assert w.read() is not None and w.read() is not None
    target = _last_hot_batch(w)
    w.reader.script = lambda n, batch: "rate_limit" if tuple(batch) == target else "ok"
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert stats["pre_warm_failed_requests"] == 1 and stats["warm_regime"] == "rate_limited"


# ---------------------------------------------------------------------------------------------------- N9: the other endpoints
def test_a_stock_print_that_failed_was_called_a_clean_read(tmp_path):
    """The stock print is another endpoint of the same host and counts on the same breaker. When it does not come back the read goes on with the
    previous book's spot (it is under 5 minutes old), and the first build called that read clean. Now it is one failed request: today's counts."""
    w = _world(tmp_path, "stock")
    assert w.read() is not None and w.warm_calls()[-1][1] == 9
    w.state["t"] += dt.timedelta(minutes=1)
    w.reader.stock = None                                             # the print did not come back
    assert w.builder.fetch(w.state["t"]) is not None, "the read was refused: the fixture is wrong (the prior spot is under 5 minutes old)"
    stats = w.builder.last_cycle_stats
    assert (stats["warm_regime"], stats["warm_cap_used"], stats["pre_warm_failed_requests"]) == ("failed_read", 6, 1)
    assert w.read() is not None and w.builder.last_cycle_stats["warm_cap_used"] == 9


def test_a_listing_page_that_failed_was_called_a_clean_read(tmp_path):
    """A refresh of the contract listing that could not read its first page keeps the old listing and the read goes on. It is a failed request
    of the same host: today's counts."""
    w = _world(tmp_path, "listing", listing_max_age_s=30.0)
    assert w.read() is not None and w.read() is not None
    assert w.builder.last_cycle_stats["warm_regime"] == "clean"
    w.reader.unreadable_listing = True
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert (stats["warm_regime"], stats["warm_cap_used"], stats["pre_warm_failed_requests"]) == ("failed_read", 6, 1)
    w.reader.unreadable_listing = False
    assert w.read() is not None and w.builder.last_cycle_stats["warm_regime"] == "clean"


# ---------------------------------------------------------------------------------------------------- N8: two record values
def test_the_counts_line_said_the_warm_requests_were_before_the_warm_pass(tmp_path, caplog):
    """The counts line is written BEFORE the warm pass, so "option requests before the warm pass" is the hot pass's (and the probe's)
    requests and not those plus the warm batches (the review's mutant MR21). Held to the requests the reader had received when the first warm
    batch arrived."""
    w = _world(tmp_path, "countsline")
    warm = _warm_symbols(w.rows)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_chain"):
        assert w.read() is not None
    before_warm = next(i for i, batch in enumerate(w.reader.attempts) if batch[0] in warm)
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("webull_chain: warm counts this read"))
    found = COUNTS_LINE.fullmatch(line)
    assert found and int(found.group(4)) == before_warm, f"{line}: the reader had received {before_warm} requests before the first warm batch"
    assert int(found.group(4)) < len(w.reader.attempts)
