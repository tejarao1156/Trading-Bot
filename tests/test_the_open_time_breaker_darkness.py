"""Group O-B, round 2: how long the chain stays DARK, against the old rule.

Round 1 compared the number of requests with the old flat 900 s rule but never
how long the chain stayed dark. An independent review (Opus, Fri 2 Oct 2026)
found that for a continuous timeout outage that ends 12 to 16 minutes after it
begins the chain stayed dark up to five minutes LONGER than under the old rule,
and the bars up to four: the ladder 30+60+120+240+480 sums to 930 s, not 900, and
every endpoint restarts its own climb at 30 s when it becomes the probe.

THE SEMANTICS PINNED IN ROUND 2 (per breaker: the shared quotes breaker, and the
bars breaker separately). Round 3 replaced the second and third bullets with the old
rule's own deadline (``test_the_open_time_breaker_old_rule.py``); the continuous
outage sweep below still holds and still runs:

* for a run made only of timeouts a breaker NEVER stays shut past that run's
  first opening + 900 s, which is the instant the old rule would have let its
  probe through;
* only a failure at or after that instant moves the deadline, to that failure
  + 900 s;
* a 429, a mixed run or an unclassifiable error keeps exactly now + 900 s and is
  never shortened by the cap.

These tests carry a tiny model of the OLD rule inside the test (the old file is
not imported) and compare, on identical input, with a fake venue and a fake clock:
no network, no sleeping.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import tempfile
from pathlib import Path

from tbot.data.chain_router import SourceNotDue
from tbot.data.webull_chain import SNAPSHOT_REQUESTS_PER_60S, WebullChainBuilder
from tbot.data.webull_quotes import BREAKER_THRESHOLD, WebullQuotes
from tests.test_the_open_time_breaker import (
    _CLOSE,
    _RECORDED,
    LIVE_ROW,
    _Api,
    _bar_reader,
    _book_rows,
    _Clock,
    _fetch,
    _Market,
    _rate_limited,
    _reader,
    _rolling_max,
    _symbols,
    _timeout,
)


class _OutageVenue:
    """One fake venue for every endpoint: a request times out (and costs 2 s of
    the fake clock, as a 2.0 s read timeout does) while ``failing(endpoint, t)``."""

    def __init__(self, clock: _Clock, failing) -> None:
        self.clock, self.failing = clock, failing
        self.sent: list[tuple[str, float]] = []

    def request(self, endpoint: str) -> bool:
        self.sent.append((endpoint, self.clock.t))
        if self.failing(endpoint, self.clock.t):
            self.clock.t += 2.0
            return False
        return True

    # the SDK shapes the reader calls
    def get_option_snapshot(self, symbols, category):
        if not self.request("option"):
            raise _timeout()
        return [dict(LIVE_ROW, symbol=s) for s in symbols[:1]]

    def get_snapshot(self, symbols, category, **kw):
        if not self.request("stock"):
            raise _timeout()
        return [{"symbol": "TSLA", "price": "350.00", "bid": "349.95",
                 "ask": "350.05"}]

    def list_option_contracts(self, **kw):
        if not self.request("listing"):
            raise _timeout()
        return {"instruments": []}

    def get_batch_history_bar(self, *args, **kwargs):
        if not self.request("bars"):
            raise _timeout()
        return _RECORDED


class _OldRule:
    """The flat rule of ba7d227 in a dozen lines: three consecutive failures of
    ANY endpoint open ONE shared breaker for 900 s; a failed request after the
    cooldown re-opens it at once; any answer closes it."""

    def __init__(self, clock: _Clock, venue: _OutageVenue) -> None:
        self.clock, self.venue = clock, venue
        self.failures, self.until = 0, None

    def _shut(self) -> bool:
        return self.until is not None and self.clock.t < self.until

    def call(self, endpoint: str) -> bool | None:
        if self._shut():
            return None
        ok = self.venue.request(endpoint)
        if ok:
            self.failures, self.until = 0, None
        else:
            self.failures += 1
            if self.failures >= BREAKER_THRESHOLD:
                self.until = self.clock.t + 900.0
        return ok

    def chain_cycle(self) -> bool:
        stock = self.call("stock")
        answered = 0
        for _ in range(3):
            got = self.call("option")
            if got is None:
                break
            answered += bool(got)
        return stock is True and answered == 3

    def bars_cycle(self) -> bool:
        return self.call("bars") is True


_FAILING = {
    "host": lambda r: (lambda ep, t: ep != "bars" and t < r),
    "option": lambda r: (lambda ep, t: ep == "option" and t < r),
    "bars": lambda r: (lambda ep, t: ep == "bars" and t < r),
}


def _first_answer(kind: str, outage_s: float, *, old: bool) -> float:
    """The start of the first 60 s cycle that got a full answer (a stock print
    plus all three option batches, or the bars) when every request of ``kind``
    times out from 0 s until ``outage_s``. The new reader is the REAL one."""
    clock = _Clock()
    venue = _OutageVenue(clock, _FAILING[kind](outage_s))
    if old:
        rule = _OldRule(clock, venue)
        step = rule.bars_cycle if kind == "bars" else rule.chain_cycle
    else:
        q = _reader(venue, clock)
        if kind == "bars":
            def step() -> bool:
                return q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is not None
        else:
            def step() -> bool:
                stock = q.stock_snapshot("TSLA")
                options = q.snapshot(_symbols(60))   # asked even if the stock print failed
                return stock is not None and len(options) == 3
    for k in range(400):
        clock.t = 60.0 * k
        start = clock.t
        if step():
            return start
    raise AssertionError("the venue recovered but no cycle ever got an answer")


def test_a_thirteen_minute_outage_kept_the_chain_dark_past_the_old_rule():
    """The reviewer's trace: every Webull request times out from 09:30:00 to
    09:43:00 ET, then the venue answers. The old rule shipped the first book at
    09:46:00; round 1 shipped it at 09:51:00. A breaker never stays shut past the
    moment the old rule would have let its probe through."""
    outage = 13 * 60.0
    old = _first_answer("host", outage, old=True)
    new = _first_answer("host", outage, old=False)
    assert old == 16 * 60.0, f"the reference model drifted: {old}"
    assert new <= old, (f"first book at +{new:.0f}s against the old rule's "
                        f"+{old:.0f}s: dark {new - old:.0f}s LONGER")
    # and the 4-second shape of 1 Oct is still answered one cycle later
    assert _first_answer("host", 4.0, old=False) == 60.0


def test_the_new_breaker_was_never_later_than_the_old_one_for_any_outage_length():
    """Sweep outages of 10 s to 3,690 s, for a whole host timing out, for the
    option endpoint alone (the stock print answers and closes the shared breaker
    in between) and for the bars breaker, each against the old rule on identical
    input. The bands the reviewer found (670-960, 730-960 and 790-1080 s) are
    inside the sweep, and the step is far finer than a probe period."""
    worse, earlier = [], 0
    for kind in ("host", "option", "bars"):
        for outage in range(10, 3700, 10):
            old = _first_answer(kind, float(outage), old=True)
            new = _first_answer(kind, float(outage), old=False)
            if new > old:
                worse.append((kind, outage, old, new))
            earlier += new < old
    assert not worse, (f"{len(worse)} outage lengths were dark LONGER than the "
                       f"old rule; first: {worse[:6]}")
    assert earlier > 100, "the sweep never showed the gain: it proves nothing"


def _wait_until_shut_no_more(q: WebullQuotes, clock: _Clock) -> None:
    """Step the fake clock a second at a time until the quotes breaker lets a
    request through."""
    while q.breaker_reason() is not None:
        clock.t += 1.0


def test_a_429_after_a_timeout_run_kept_the_full_cooldown():
    """A timeout run opens the breaker at t=0. When a probe is finally answered
    with a 429 (after the 5th minute), the breaker stays shut for the FULL 900 s
    from that 429: the cap that bounds a run of timeouts must never shorten it."""
    clock = _Clock()

    def script(n, c):
        if n <= 3 or c.t < 300.0:
            return _timeout()
        return _rate_limited()

    q = _reader(_Api(clock, script), clock)
    q.snapshot(_symbols(60))                         # t=0: timeouts open it
    while True:
        _wait_until_shut_no_more(q, clock)
        if clock.t >= 300.0:
            break
        q.snapshot(_symbols(20))                     # probes keep timing out
    q.snapshot(_symbols(20))                         # the 429
    hit = clock.t
    assert hit >= 300.0
    clock.t = hit + 899.0
    assert q.breaker_reason() is not None, "the 429 cooldown was cut short"
    clock.t = hit + 900.0
    assert q.breaker_reason() is None


def test_a_429_after_a_timeout_run_kept_the_full_cooldown_on_the_bars_breaker():
    clock = _Clock()

    def script(n, c):
        return _timeout() if (n <= 3 or c.t < 300.0) else _rate_limited()

    q = _bar_reader(_Market(clock, script), clock)
    for _ in range(3):
        _fetch(q)
    while True:
        while q.bar_breaker_reason() is not None:
            clock.t += 1.0
        if clock.t >= 300.0:
            break
        _fetch(q)                                    # probes keep timing out
    _fetch(q)                                        # the 429
    hit = clock.t
    clock.t = hit + 899.0
    assert q.bar_breaker_reason() is not None, "the 429 cooldown was cut short"
    clock.t = hit + 900.0
    assert q.bar_breaker_reason() is None


def _persistent_outage_requests(kind: str, *, old: bool) -> list[float]:
    """Request times over a PERSISTENT two-hour outage of ``kind``, one cycle a
    minute, in the chain's real call order: the stock print, then up to three
    option batches."""
    clock = _Clock()
    venue = _OutageVenue(clock, _FAILING[kind](1e9))
    if old:
        rule = _OldRule(clock, venue)
        step = rule.bars_cycle if kind == "bars" else rule.chain_cycle
    else:
        q = _reader(venue, clock)
        if kind == "bars":
            def step() -> bool:
                return q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is not None
        else:
            def step() -> bool:
                q.stock_snapshot("TSLA")
                return len(q.snapshot(_symbols(60))) == 3
    for k in range(120):
        clock.t = 60.0 * k
        step()
    return [t for _, t in venue.sent]


def test_a_recovery_attempt_in_the_chains_call_order_exceeded_the_stated_budget():
    """The figures round 1 wrote ("at most 2 per 60 s, 4 including the burst")
    described ONE failing endpoint. In the chain's order a recovery attempt is 1
    stock print plus up to 3 option batches, and the ladder restarts per endpoint.
    Measured over a persistent two hour outage (60 s cycles): a whole host timing
    out sends 15 requests (old rule 10), at most 3 in any 60 s; the option endpoint
    alone sends 48 (old 32), at most 4 in any 60 s; the bars send 14 (old 10), at
    most 1. Far inside the 60 per 60 s the builder's limiter enforces."""
    for kind, ceiling_per_60s in (("host", 3), ("option", 4), ("bars", 1)):
        new = _persistent_outage_requests(kind, old=False)
        old = _persistent_outage_requests(kind, old=True)
        window = max(sum(1 for t in new if t0 <= t < t0 + 60.0) for t0 in new)
        assert window <= ceiling_per_60s, (kind, window)
        assert window < SNAPSHOT_REQUESTS_PER_60S / 4, (
            f"nowhere near the {SNAPSHOT_REQUESTS_PER_60S} per 60 s request cap")
        assert len(new) <= 2 * len(old) + 3, (kind, len(new), len(old))


class _PartlyAnsweringVenue:
    """The stock print answers and so does the FIRST option batch of every
    snapshot; the later batches time out (review concern C2)."""

    def __init__(self, clock: _Clock) -> None:
        self.clock = clock
        self.option_times: list[float] = []
        self.first = _symbols(80)[0]

    def get_option_snapshot(self, symbols, category):
        self.option_times.append(self.clock.t)
        if symbols[0] == self.first:
            return [dict(LIVE_ROW, symbol=s) for s in symbols[:1]]
        self.clock.t += 2.0
        raise _timeout()

    def get_snapshot(self, symbols, category, **kw):
        return [{"symbol": "TSLA", "price": "350.00", "bid": "349.95",
                 "ask": "350.05"}]


def test_a_partly_answering_endpoint_restarted_its_climb_at_thirty_seconds_every_cycle():
    """A caller that passes SEVERAL batches in one ``snapshot`` call (``overlays()``;
    the chain builder does not, see the next test): the first option batch answers,
    the rest time out. Each batch answer closed the breaker AND forgot the
    endpoint's escalation, so every cycle opened the breaker at 30 s again. Only a
    call whose every batch answered forgets its climb. This pins the multi-batch
    path; it says nothing about production's figure, which is below."""
    clock = _Clock()
    venue = _PartlyAnsweringVenue(clock)
    q = _reader(venue, clock)
    for k in range(60):                              # sixty one-minute cycles
        clock.t = 60.0 * k
        q.stock_snapshot("TSLA")
        q.snapshot(_symbols(80))                     # four batches of 20
    sent = len(venue.option_times)
    assert sent <= 40, (f"{sent} option requests in an hour against a partly "
                        "answering endpoint (the old rule sent about 16)")
    window = max(sum(1 for t in venue.option_times if t0 <= t < t0 + 60.0)
                 for t0 in venue.option_times)
    assert window <= 5, f"{window} option requests inside one 60 s window"


class _PartlyAnsweringChainVenue:
    """Fake SDK clients for the REAL chain builder: the stock print answers, the
    first option batch of each cycle answers and every later batch times out."""

    def __init__(self, clock: _Clock, wall0: dt.datetime) -> None:
        self.clock, self.wall0 = clock, wall0
        self.option_times: list[float] = []
        self.all_times: list[float] = []
        self._option_calls_this_cycle = 0

    def now(self) -> dt.datetime:
        return self.wall0 + dt.timedelta(seconds=self.clock.t)

    def list_option_contracts(self, **kw):
        self.all_times.append(self.clock.t)
        return {"instruments": [
            {"symbol": s, "root_symbol": "TSLA", "def_type": "STANDARD",
             "multiplier": 100, "status": "LISTING"} for s in _book_rows()]}

    def get_snapshot(self, symbols, category, **kw):
        self.all_times.append(self.clock.t)
        self._option_calls_this_cycle = 0
        return [{"symbol": "TSLA", "price": "350.00", "bid": "349.95",
                 "ask": "350.05",
                 "quote_time": int((self.now() - dt.timedelta(seconds=1))
                                   .timestamp() * 1000)}]

    def get_option_snapshot(self, symbols, category):
        self.option_times.append(self.clock.t)
        self.all_times.append(self.clock.t)
        self._option_calls_this_cycle += 1
        if self._option_calls_this_cycle == 1:
            stamp = int((self.now() - dt.timedelta(seconds=2)).timestamp() * 1000)
            return [dict(LIVE_ROW, symbol=s, bid="10.00", ask="10.10",
                         delta="0.5", imp_vol="0.76", quote_time=stamp,
                         last_trade_time=stamp, delay_minutes=0) for s in symbols]
        self.clock.t += 2.0
        raise _timeout()


def test_a_partly_answering_endpoint_through_the_real_builder_stayed_inside_the_stated_bound():
    """The figure round 2 wrote ("32 an hour") was measured on a call shape the
    chain builder never makes, while production kept the round-1 behaviour. This
    drives the REAL ``WebullChainBuilder`` over the real reader for an hour of 60 s
    cycles against an endpoint whose first option batch answers and whose later
    batches time out, and pins the TRUE figures. Measured: 240 option requests an
    hour (301 in all, with the stock prints and the listing), at most 4 option and
    6 requests in any 60 s, against the old rule's 16 an hour (the reviewer's
    measurement of the old tree, not reproduced here). 15 times the old rule's
    requests, and far inside the 60 per 60 s the builder's limiter enforces: bounded,
    not a ban risk."""
    clock = _Clock(0.0)
    venue = _PartlyAnsweringChainVenue(
        clock, dt.datetime(2026, 10, 1, 14, 0, 0, tzinfo=dt.UTC))
    q = WebullQuotes(app_key="k", app_secret="s")
    q._api = venue
    q._instrument_api = venue
    q._market_api = venue
    q._clock = clock
    q._wall_clock = venue.now
    with tempfile.TemporaryDirectory() as tmp:
        builder = WebullChainBuilder(q, Path(tmp), wall_clock=venue.now,
                                     budget_s=9.0, clock=clock,
                                     rate_ledger_dir=Path(tmp) / "rate")
        for k in range(60):
            clock.t = max(clock.t, 60.0 * k)
            with contextlib.suppress(SourceNotDue):
                builder.fetch(venue.now())
    assert len(venue.option_times) <= 240, len(venue.option_times)
    assert len(venue.option_times) >= 200, (
        "the scenario no longer reaches the endpoint: it proves nothing")
    assert len(venue.all_times) <= 310, len(venue.all_times)
    assert _rolling_max(venue.option_times) <= 5
    assert _rolling_max(venue.all_times) <= 6
    assert _rolling_max(venue.all_times) < SNAPSHOT_REQUESTS_PER_60S // 4
