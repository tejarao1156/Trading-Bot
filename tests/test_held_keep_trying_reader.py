"""HELD-READ-EVERY-5S (22 Nov 2026), the read's side: ``HeldReader`` (the engine's in-cycle read, one
retry) and ``WebullChainBuilder.refresh`` / ``watch_gate_reason`` (the idle-gap read) with
``held_read_keep_trying`` ON.

THE MISTAKES THESE KEEP OUT. (1) The in-cycle read sent ONE request, so one slow answer left the exit
stage with no price for a whole minute. (2) The idle-gap watch was stopped for the whole gap by the
shared reader's gate, skipped when no scan had asked yet (after a restart) and left the scan 8 requests
of jitter it could not use. (3) The retry must not be a second order path, a request the window did not
count, a request into a rate limit, or a request for a venue that ANSWERED with no row.

Fakes and a fake clock throughout: no network, no sleeping, no order path.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

import tbot.data.webull_quotes as wq
from tbot.data.webull_chain import WebullChainBuilder, _RollingRequestLimiter
from tbot.data.webull_held_read import HELD_RETRY_WITHIN_S, HeldReader
from tests.test_held_keep_trying_quotes import _Forbidden
from tests.test_held_read_engine import OCC, WALL, _venue_row
from tests.test_held_read_through_timeout_pause import _Unclassified
from tests.test_the_open_time_breaker import (
    _Clock,
    _dns,
    _rate_limited,
    _server_error,
    _timeout,
)


class _Venue:
    """The SDK's option-snapshot call: ``script(n)`` gives an exception or ``None`` (answer)."""

    def __init__(self, clock, script, *, cost_s: float = 0.0, rows=None, log=None) -> None:
        self.clock, self.script, self.cost_s = clock, script, cost_s
        self.rows = rows if rows is not None else {OCC: _venue_row("7.00", "7.20")}
        self.times: list[float] = []
        self.log = log if log is not None else []

    def get_option_snapshot(self, symbols, category):
        self.times.append(self.clock.t)
        self.log.append(("send", self.clock.t))
        exc = self.script(len(self.times))
        if exc is not None:
            self.clock.t += self.cost_s
            raise exc
        return [self.rows[s] for s in symbols if s in self.rows]


class _SpyLimiter(_RollingRequestLimiter):
    def __init__(self, left: int, log: list) -> None:
        super().__init__(240, None)
        self._left, self._log = left, log
        self.recorded = 0

    def remaining(self, now):
        return self._left - self.recorded

    def record(self, now):
        self.recorded += 1
        self._log.append(("count", self.recorded))


def _held(script, *, keep: bool = True, cost_s: float = 0.0, left: int = 100, rows=None):
    clock = _Clock(t=100.0)
    log: list = []
    venue = _Venue(clock, script, cost_s=cost_s, rows=rows, log=log)
    q = wq.WebullQuotes(app_key="k", app_secret="s")
    q._api = q._instrument_api = q._market_api = venue
    q._clock = clock
    q._wall_clock = lambda: WALL
    q.set_held_keep_trying(keep)
    limiter = _SpyLimiter(left, log)
    held = HeldReader(q, limiter, max_age_s=30.0, wall_clock=lambda: WALL, clock=clock)
    return held, q, venue, limiter, clock, log


# ===================================================================== the in-cycle retry
def test_a_slow_answer_left_the_exit_stage_with_no_price():
    """The first request times out; the read asks ONCE more and the second answers: the lot has a
    price at the exit stage. Two requests, both counted on the window."""
    held, _q, venue, limiter, _clock, _log = _held(lambda n: _timeout() if n == 1 else None)
    result = held([OCC])
    assert result.requests == 2 and len(venue.times) == 2 and limiter.recorded == 2
    read = result.reads[OCC]
    assert read.mark == pytest.approx(7.10) and read.gap is None, read


def test_the_in_cycle_retry_sent_a_third_request():
    """At most two requests for one read, whatever happens to the second."""
    held, _q, venue, limiter, _clock, _log = _held(lambda n: _timeout())
    result = held([OCC])
    assert result.requests == 2 and len(venue.times) == 2 and limiter.recorded == 2
    assert result.reads[OCC].mark is None and result.reads[OCC].gap, "a failed read gave a price"


def test_the_in_cycle_retry_ran_when_the_venue_answered_with_no_row():
    """A venue that ANSWERED (an empty list, a contract it has no quote for) is not a failure: the
    second request would only repeat the answer."""
    held, _q, venue, limiter, _clock, _log = _held(lambda n: None, rows={})
    result = held([OCC])
    assert result.requests == 1 and len(venue.times) == 1 and limiter.recorded == 1
    assert "no two-sided row" in (result.reads[OCC].gap or "")


@pytest.mark.parametrize("make", [_timeout, _dns, _server_error], ids=["timeout", "connection", "5xx"])
def test_the_retry_covers_a_slow_or_broken_host(make):
    held, _q, venue, _limiter, _clock, _log = _held(lambda n: make() if n == 1 else None)
    assert held([OCC]).requests == 2 and len(venue.times) == 2


@pytest.mark.parametrize("make", [_rate_limited, _Unclassified, _Forbidden],
                         ids=["429", "401", "403"])
def test_a_refused_request_was_asked_again_in_the_same_read(make):
    """A rate limit is a stop (the held path waits), a refused credential cannot be fixed by asking
    again. Neither is retried."""
    held, _q, venue, limiter, _clock, _log = _held(lambda n: make() if n == 1 else None)
    result = held([OCC])
    assert result.requests == 1 and len(venue.times) == 1 and limiter.recorded == 1


def test_the_retry_started_when_the_first_request_had_already_taken_too_long():
    """The retry starts only within ``HELD_RETRY_WITHIN_S`` (4 s) of the first request's start: a request that took
    4 s or more leaves no time for a second one before the decision, and none is sent. A 3 s read timeout is inside."""
    assert HELD_RETRY_WITHIN_S == 4.0
    held, _q, venue, _limiter, _clock, _log = _held(lambda n: _timeout(), cost_s=HELD_RETRY_WITHIN_S + 0.5)
    assert held([OCC]).requests == 1 and len(venue.times) == 1
    held, _q, venue, _limiter, _clock, _log = _held(lambda n: _timeout(), cost_s=3.1)
    assert held([OCC]).requests == 2, "a 3 s read timeout left no time for the retry"


def test_the_retry_sum_did_not_fit_its_room():
    """Fix round 1, N2. The first request fails, the retry fails too: what the read costs, against the Sell lane's room
    (``LANE_MIN_ROOM_S``, 8 s: a pass starts only with that much left before the next cycle).

    The CHOICE, said here and in the CLAUDE.md entry: the retry is CAPPED (it starts only within 4 s of the first
    request's start) and ``LANE_MIN_ROOM_S`` is NOT retuned. The realistic bad pair, two 3 s read timeouts, costs about
    6.2 s and fits the room. The bounded worst case (a first request that fails at just under 4 s, then a retry that
    takes its full 2 s connect and 3 s read) is 9 s: 1 s more than the room, and the read has no wall of its own (F-N4)."""
    from tbot.app import LANE_MIN_ROOM_S
    from tbot.data.webull_quotes import CONNECT_TIMEOUT_S, READ_TIMEOUT_S

    held, _q, venue, _limiter, clock, _log = _held(lambda n: _timeout(), cost_s=READ_TIMEOUT_S + 0.1)
    t0 = clock.t
    result = held([OCC])
    spent = clock.t - t0
    assert result.requests == 2 and len(venue.times) == 2
    assert spent == pytest.approx(2 * (READ_TIMEOUT_S + 0.1)) and spent <= LANE_MIN_ROOM_S, spent
    bounded_worst = HELD_RETRY_WITHIN_S + CONNECT_TIMEOUT_S + READ_TIMEOUT_S
    assert bounded_worst == 9.0 and bounded_worst <= LANE_MIN_ROOM_S + 1.0, bounded_worst


def test_the_retry_was_sent_without_a_request_to_spare():
    """The shared window must have one request to spare for the retry as it did for the first."""
    held, _q, venue, limiter, _clock, _log = _held(lambda n: _timeout(), left=1)
    result = held([OCC])
    assert result.requests == 1 and len(venue.times) == 1 and limiter.recorded == 1


def test_the_retry_went_out_before_it_was_counted():
    """Counted BEFORE it is sent, in memory first, exactly as the first request is."""
    held, _q, _venue, _limiter, _clock, log = _held(lambda n: _timeout())
    held([OCC])
    assert [k for k, _ in log] == ["count", "send", "count", "send"], log


def test_the_retry_ignored_a_rate_limit_that_came_in_between():
    """The gate is asked again before the second request: a 429 recorded after the first one (by a
    scan thread, a worker) stops it."""
    held, q, venue, _limiter, _clock, _log = _held(lambda n: _timeout())
    real = q.held_hold_reason
    calls = {"n": 0}

    def gate():
        # call 1 is the reader's own check, call 2 the held loop's check before the first request,
        # call 3 the retry's check: a 429 that arrived in between
        calls["n"] += 1
        return None if calls["n"] <= 2 else "waiting for Webull's rate limit (test)"

    q.held_hold_reason = gate
    result = held([OCC])
    assert result.requests == 1 and len(venue.times) == 1, "a request went into a rate-limit wait"
    q.held_hold_reason = real


def test_the_flag_off_read_sent_a_retry():
    """The rollback: with the flag OFF the read is row 19's, one request and no retry."""
    held, _q, venue, limiter, _clock, _log = _held(lambda n: _timeout(), keep=False)
    result = held([OCC])
    assert result.requests == 1 and len(venue.times) == 1 and limiter.recorded == 1


def test_the_entry_read_was_retried():
    """The ENTRY read injects its own gate and snapshot (LONG-TERM-ENTRY-READ): it never retries, and
    its failures never reach the held path."""
    _held_reader, q, venue, limiter, clock, _log = _held(lambda n: _timeout())
    entry = HeldReader(q, limiter, max_age_s=30.0, wall_clock=lambda: WALL, clock=clock,
                       hold_reason=q.entry_hold_reason, snapshot=q.entry_snapshot)
    result = entry([OCC])
    assert result.requests == 1 and len(venue.times) == 1


def test_a_held_read_sent_through_a_rate_limit_wait():
    """A 429 on the scan: the in-cycle read sends nothing for the wait (never 0 s) and says why."""
    held, q, venue, limiter, clock, _log = _held(lambda n: None)
    q._record_failure(_rate_limited(), 1, "snapshot", sent=clock.t)
    result = held([OCC])
    assert result.requests == 0 and venue.times == [] and limiter.recorded == 0
    assert result.skipped and "rate limit" in result.skipped
    clock.t += 61.0
    assert held([OCC]).requests == 1


# ===================================================================== S1: the reader's own words, in both states
def test_the_reader_docstring_said_it_sends_at_most_one_request():
    """Fix round 1, S1. The class and module docstrings of ``HeldReader`` said "at most one request": false with the key on.
    Both states are said, and the properties the boot line reads are right."""
    import tbot.data.webull_held_read as mod

    flat = " ".join((HeldReader.__doc__ or "").split())
    assert "two requests" in flat and "held_read_keep_trying" in flat and "one request" in flat, flat
    modflat = " ".join((mod.__doc__ or "").split())
    assert "held_read_keep_trying" in modflat and "two requests" in modflat
    held_on, *_ = _held(lambda n: None, keep=True)
    held_off, *_ = _held(lambda n: None, keep=False)
    assert held_on.keeps_trying is True and held_off.keeps_trying is False
    q = wq.WebullQuotes(app_key="k", app_secret="s")
    q.set_held_keep_trying(True)
    entry = HeldReader(q, _SpyLimiter(10, []), max_age_s=30.0, hold_reason=q.entry_hold_reason,
                       snapshot=q.entry_snapshot)
    assert entry.keeps_trying is False, "the entry read reported that it retries"
    assert HeldReader(object(), _SpyLimiter(10, []), max_age_s=30.0).keeps_trying is False


def test_the_boot_words_for_the_request_count_said_one_in_both_states():
    from tbot.data.webull_held_read import held_read_request_words

    assert held_read_request_words(False) == "one option request"
    on = held_read_request_words(True)
    assert "two option requests" in on and "failed" in on
    unknown = held_read_request_words(None)
    assert "one option request" in unknown and "held_read_keep_trying" in unknown and "two" in unknown


# ===================================================================== no order site, one lot one order
def test_two_sell_orders_went_out_for_one_lot():
    """Through the real engine: a first request that times out, a retry that answers a stop price, ONE
    sell for the lot, and a second cycle on the now-flat book reads and sends nothing. The retry is a
    request to the market-data host, never an order."""
    import tests.test_held_read_engine as E

    clock = _Clock(t=100.0)
    venue = _Venue(clock, lambda n: _timeout() if n == 1 else None,
                   rows={E.OCC: E._venue_row("7.00", "7.20")})
    q = wq.WebullQuotes(app_key="k", app_secret="s")
    q._api = q._instrument_api = q._market_api = venue
    q._clock = clock
    q._wall_clock = lambda: E.WALL
    q.set_held_keep_trying(True)
    limiter = _RollingRequestLimiter(60, None)
    held = HeldReader(q, limiter, max_age_s=E.ExitRules().trail_max_quote_age_s,
                      wall_clock=lambda: E.WALL, clock=clock)
    eng, pf, broker, _ = E.build(reads=held)
    eng.tick(E.OPEN)
    assert len(venue.times) == 2, "the read was not retried"
    assert len(broker.submitted) == 1, f"{len(broker.submitted)} orders for one lot"
    intent, _key = broker.submitted[0]
    assert intent.legs[0].side.name == "SELL" and intent.meta["exit"] is True
    assert pf.positions[E.OCC].is_open is False
    eng.tick(E.OPEN + dt.timedelta(minutes=1))
    assert len(broker.submitted) == 1 and len(venue.times) == 2


def test_the_keep_trying_change_added_an_order_site():
    """No file this change owns may place an order, and the request sites stay as row 19 left them:
    the held loop reuses the ONE option-snapshot call (``_held_request``), so ``webull_quotes.py`` still
    makes eight SDK calls."""
    import ast

    import tbot.data.webull_held_read as held_mod

    def names(tree):
        return ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
                | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)})

    root = Path(wq.__file__).parent
    for path in (Path(wq.__file__), Path(held_mod.__file__), root / "held_read.py",
                 root.parent / "ops" / "held_keep_trying.py"):
        tree = ast.parse(path.read_text())
        assert not names(tree) & {"OrderIntent", "place_order", "cancel_order", "TradeClient", "submit"}, path.name
    tree = ast.parse(Path(wq.__file__).read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr in {"get_option_snapshot", "get_snapshot", "list_option_contracts",
                                 "get_batch_history_bar"}]
    # nine from F16 (24 Nov 2026) to S1 (25 Nov 2026): the market lane's one batched bars request
    # (``market_bars_fetch``, SPY and QQQ, ``US_ETF``) was the ninth, and the operator removed the lane; eight again, and
    # ``tests/test_spy_and_qqq_are_gone.py`` pins the eight by the function that holds each
    assert len(calls) == 8, [c.lineno for c in calls]
    callers = set()
    base = Path(wq.__file__).parent.parent.parent
    for path in base.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Attribute) and node.attr == "held_hold_reason":
                callers.add(path.relative_to(base).as_posix())
    assert callers <= {"tbot/data/webull_quotes.py", "tbot/data/webull_held_read.py", "tbot/app.py"}, callers


# ===================================================================== the idle-gap read (builder)
class _Reader:
    """The shared reader's watch surface, scripted. ``held_keep_trying`` is the flag."""

    def __init__(self, *, keep: bool = True) -> None:
        self.held_keep_trying = keep
        self.strict: str | None = None
        self.held: str | None = None
        self.words: str | None = None
        self.option_calls: list[list[str]] = []
        self.stock_calls = 0
        self.answers: dict = {}

    def watch_hold_reason(self):
        return self.strict

    def held_hold_reason(self):
        return self.held

    def watch_loop_hold_reason(self):
        return self.held if self.held_keep_trying else self.strict

    def held_status_words(self):
        return self.words

    def watch_snapshot(self, symbols):
        self.option_calls.append(list(symbols))
        return dict(self.answers)

    def watch_stock_snapshot(self, symbol):
        self.stock_calls += 1
        return None


class _Wall:
    def __init__(self) -> None:
        self.t = 0.0

    def mono(self) -> float:
        return self.t

    def wall(self) -> dt.datetime:
        return WALL + dt.timedelta(seconds=self.t)


def _builder(tmp_path: Path, reader, *, cap: int = 240, wall: _Wall | None = None):
    wall = wall or _Wall()
    b = WebullChainBuilder(reader, tmp_path, rate_ledger_dir=tmp_path, snapshot_requests_per_60s=cap,
                           clock=wall.mono, wall_clock=wall.wall)
    return b, wall


def test_the_idle_loop_gate_stopped_the_loop_for_a_pause(tmp_path: Path):
    """The loop's gate is the strict one with the flag OFF (one pause stops the whole idle period);
    with the flag ON the loop keeps its 5 s step and each tick says why it sent nothing."""
    reader = _Reader(keep=True)
    reader.strict = "api.webull.com: breaker open (20s)"
    b, _w = _builder(tmp_path, reader)
    assert b.watch_gate_reason() is None
    reader.held_keep_trying = False
    assert b.watch_gate_reason() == "api.webull.com: breaker open (20s)" == b.hold_reason()


def test_an_unknown_scan_count_silenced_the_held_read(tmp_path: Path):
    """After a restart no scan has asked, so the scan's own request count is unknown, and the watch
    skipped every tick until one had. With the flag ON the unknown count is read as 40 requests and
    the tick goes; OFF it is skipped as before."""
    reader = _Reader(keep=True)
    b, w = _builder(tmp_path, reader)
    result = b.refresh([OCC], w.wall(), purpose="held")
    assert result.option_requests == 1 and reader.option_calls == [[OCC]], result.skipped
    assert result.k_last == wq_unknown_scan()
    reader2 = _Reader(keep=False)
    b2, w2 = _builder(tmp_path / "off", reader2)
    result = b2.refresh([OCC], w2.wall(), purpose="held")
    assert result.option_requests == 0 and "no scan has asked yet" in (result.skipped or "")


def wq_unknown_scan() -> int:
    from tbot.data.webull_chain import WATCH_UNKNOWN_SCAN_REQUESTS
    assert WATCH_UNKNOWN_SCAN_REQUESTS == 40
    return WATCH_UNKNOWN_SCAN_REQUESTS


def test_the_held_read_gave_way_to_the_scans_reserve(tmp_path: Path):
    """The watch left 1 + 8 requests of the shared window for the scan's jitter and sent nothing below
    that. One held request needs only ONE (the window's own cap is absolute); an empty window still
    sends nothing."""
    for keep, left, sends in ((True, 5, 1), (True, 1, 1), (True, 0, 0), (False, 5, 0)):
        reader = _Reader(keep=keep)
        b, w = _builder(tmp_path / f"{keep}{left}", reader)
        b._scan_requests.append(20)
        for _ in range(240 - left):
            b._snapshot_limiter.record(w.wall())
        result = b.refresh([OCC], w.wall(), purpose="held")
        assert result.option_requests == sends, (keep, left, result.skipped)
        if sends == 0:
            assert "shared option window" in (result.skipped or ""), result.skipped


def test_the_held_loop_spent_more_than_its_ceiling_of_requests(tmp_path: Path):
    """The watch's own ceiling of 12 requests in any 60 s stays with the flag ON: a tick every 2 s for
    three minutes sends at most 12 in any minute."""
    reader = _Reader(keep=True)
    b, w = _builder(tmp_path, reader)
    sent = []
    for _ in range(90):
        r = b.refresh([OCC], w.wall(), purpose="held")
        if r.option_requests:
            sent.append(w.t)
        w.t += 2.0
    worst = max(sum(1 for s in sent if t0 <= s < t0 + 60.0) for t0 in sent)
    assert worst <= 12, f"{worst} held requests in one minute"
    assert len(sent) >= 30, "the held loop did not keep trying"


def test_a_tick_started_when_its_worst_case_did_not_fit_before_the_cycle(tmp_path: Path):
    reader = _Reader(keep=True)
    b, w = _builder(tmp_path, reader)
    r = b.refresh([OCC], w.wall(), purpose="held", budget_s=3.0, request_worst_s=5.0)
    assert r.option_requests == 0 and reader.option_calls == []
    assert "worst case" in (r.skipped or "")
    r = b.refresh([OCC], w.wall(), purpose="held", budget_s=6.0, request_worst_s=5.0)
    assert r.option_requests == 1


def test_the_held_tick_sent_through_a_wait_the_reader_said_to_keep(tmp_path: Path):
    """The reader's held gate says wait (a 429, a refused credential): the tick sends nothing and the
    reading carries the reader's own words, which the page shows."""
    reader = _Reader(keep=True)
    reader.held = "api.webull.com: waiting for Webull's rate limit, 40s more (resumes at 10:02:10 ET)"
    b, w = _builder(tmp_path, reader)
    r = b.refresh([OCC], w.wall(), purpose="held")
    assert r.option_requests == 0 and reader.option_calls == [] and r.skipped == reader.held


def test_the_stock_print_went_out_through_a_pause(tmp_path: Path):
    """The held loop sends its option request through a pause the strict gate would hold, but the
    stock print keeps the strict gate and goes nowhere."""
    reader = _Reader(keep=True)
    reader.strict = "api.webull.com: breaker open (20s)"
    b, w = _builder(tmp_path, reader)
    r = b.refresh([OCC], w.wall(), purpose="held", with_stock=True)
    assert r.option_requests == 1 and r.stock_requests == 0 and reader.stock_calls == 0
    reader.strict = None
    reader.answers = {OCC: object()}
    w.t += 5.0
    r = b.refresh([OCC], w.wall(), purpose="held", with_stock=True)
    assert r.option_requests == 1 and r.stock_requests == 1 and reader.stock_calls == 1


def test_a_failed_held_request_said_nothing_on_the_reading(tmp_path: Path):
    """A tick whose request failed carries the reader's episode words, so the page can say how long
    and why the price is old."""
    reader = _Reader(keep=True)
    reader.words = "no answer for 18s, 4 attempt(s); last: read timeout"
    b, w = _builder(tmp_path, reader)
    r = b.refresh([OCC], w.wall(), purpose="held")
    assert r.option_requests == 1 and r.skipped == reader.words


def test_the_flag_off_refresh_is_the_old_refresh(tmp_path: Path):
    """The rollback: OFF, the gate is the strict one and the request needs the 1 + 8 reserve."""
    reader = _Reader(keep=False)
    reader.strict = "api.webull.com: watch breaker open (12s)"
    b, w = _builder(tmp_path, reader)
    b._scan_requests.append(20)
    r = b.refresh([OCC], w.wall(), purpose="held")
    assert r.option_requests == 0 and r.skipped == reader.strict
