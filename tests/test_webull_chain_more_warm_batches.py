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
    r"unknown_outcomes|suspended), option requests before the warm pass (\d+), failed (\d+|n/a)")


class OrderedReader(FakeReader):
    """A fake reader with the two ordered calls (``snapshot_attempt`` and ``settle_snapshot_attempt``) the parallel
    path needs. ``script(n, batch)`` says what the ``n``-th request does: ``ok``, ``timeout``, ``server``,
    ``connection``, ``rate_limit``, ``empty`` (answered, nothing in it) or ``raise``. A settled 429 opens the fake's breaker
    the way the real reader's does."""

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
        if kind == "rate_limit":
            return Att({}, took_s=0.1, label=n, kind="rate_limit", error=RuntimeError("HTTP 429"))
        if kind == "empty":
            return Att({}, took_s=0.3, label=n)
        return Att(FakeReader.snapshot(self, symbols), took_s=0.3, label=n)

    def settle_snapshot_attempt(self, attempt):
        self.settled.append(attempt.label)
        if attempt.kind == "rate_limit":
            self.breaker = "a rate-limit pause"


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
           **builder_kw) -> World:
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

    reader = OrderedReader(listing_pages=[[_raw(r.occ_symbol) for r in rows]],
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
    builder = WebullChainBuilder(
        reader, tmp_path / sub, rate_ledger_dir=tmp_path / sub / "rate", band=band, clock=clock,
        wall_clock=lambda: state["t"], budget_s=budget_s, **kw)
    if concurrency is not None and concurrency > 1:
        builder._new_lanes = SimLanes(clock)
    asks: list = []
    original_ask = builder._ask

    def spy(symbols, budget_left, now, *, request_cap):
        answers, asked = original_ask(symbols, budget_left, now, request_cap=request_cap)
        asks.append((list(symbols), request_cap, list(asked)))
        return answers, asked

    builder._ask = spy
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
@pytest.mark.parametrize("kind", ["timeout", "server", "connection", "raise"])
def test_a_read_with_a_failed_request_sent_the_extra_warm_batches(kind, tmp_path):
    """One failed option request in the hot band (a timeout, a server error, a connection error, a worker that raised) and the warm
    pass is today's: 6 batches, 4 for the window, 2 for the rest. The count of failed requests is on the stats."""
    w = _world(tmp_path, kind)
    assert w.read() is not None                              # warm up: a clean read, and the cold probe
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
    stats = w.builder.last_cycle_stats
    assert stats["warm_cap_used"] == 6 and stats["warm_regime"] == "failed_read"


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


def test_a_read_whose_outcomes_were_not_known_was_called_clean(tmp_path):
    """Unknown is not zero. On the one-at-a-time path (R4's own rollback, ``CHAIN_CONCURRENCY`` 1, or a reader without the ordered
    calls) the builder cannot read a request's outcome, so it cannot say that none failed: today's counts, the regime says why, and
    the failed count is ``None`` and not 0."""
    serial = _world(tmp_path, "serial", concurrency=1)
    assert serial.read() is not None
    stats = serial.builder.last_cycle_stats
    assert (stats["warm_cap_used"], stats["warm_priority_used"], stats["warm_regime"]) == (6, 4, "unknown_outcomes")
    assert stats["pre_warm_failed_requests"] is None

    class Override(WebullChainBuilder):
        """The measurement script's shape: it overrides ``_ask`` and counts the request but records no outcome."""

        def _ask(self, symbols, budget_left, now, *, request_cap):
            out, asked = {}, []
            for i in range(0, len(symbols), SYMBOLS_PER_REQUEST):
                batch = symbols[i:i + SYMBOLS_PER_REQUEST]
                self._cycle_option_requests += 1
                out.update(self._reader.snapshot(batch))
                asked.extend(batch)
                if request_cap is not None and (i // SYMBOLS_PER_REQUEST) + 1 >= request_cap:
                    break
            return out, asked

    w = _world(tmp_path, "override", concurrency=1)
    w.builder.__class__ = Override
    assert w.read() is not None
    stats = w.builder.last_cycle_stats
    assert stats["warm_regime"] == "unknown_outcomes" and stats["warm_cap_used"] == 6


def test_the_suspended_sweep_got_warm_batches(tmp_path):
    """While a short-dated lot is held the warm sweep yields to the watch (HELD-WATCH-A): 0 batches, whatever the read's outcomes were,
    and the record says so."""
    w = _world(tmp_path, "held", suspend_warm_while_held=True, warm_suspend_held_provider=lambda: {"TSLA261211C00300000"})
    assert w.read() is not None
    assert w.warm_calls()[0][1] == 0 and w.warm_calls()[0][2] == []
    stats = w.builder.last_cycle_stats
    assert stats["warm_cap_used"] == 0 and stats["warm_regime"] == "suspended" and stats["warm_asked"] == 0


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
