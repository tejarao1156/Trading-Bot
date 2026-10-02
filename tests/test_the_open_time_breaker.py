"""The open-time breaker (group O-B of ``docs/audit/research/open-and-events.md``).

THE DEFECT, MEASURED. On Thursday 1 Oct 2026 at 09:30:09, :11 and :13 ET three
Webull read timeouts (``read timeout=2.0``) opened the reader's per-host breaker
for ``BREAKER_COOLDOWN_S`` = 900 s. Hot coverage fell to 44 % (181 of 413) against
the 90 % floor, the log said "no chain snapshot this cycle" every minute until
09:46:07, and the recorded book has no 1 Oct open. The same three-timeouts-in-4-s
shape opened the breaker four times in four days. The 900 s exists because a 429
means STOP; it was being paid for a venue that was merely slow for four seconds.

THE DESIGN (written before the code; the numbers are measured below).

* A failure is classified, never guessed: ``timeout``, ``rate_limit``,
  ``connection``, ``server`` or ``unclassified``. Unknown is the CONSERVATIVE case.
* Only a run made entirely of timeouts gets the short, escalating cooldown:
  30 s, 60, 120, 240, 480, then capped at the full 900. Any other failure in the
  run, and any 429 at any time, takes the full 900 s exactly as before.
* After the cooldown the state stays "half open": ``_failures`` is still at the
  threshold, so the next request is a single probe and one more failure re-opens
  at once (a 6-batch snapshot sends 1 request, not 6).
* A success resets everything. The state is in memory and starts closed.

THE BUDGET. The probe is gated by the same ``_breaker_open`` check as every other
request, so after the opening burst of ``BREAKER_THRESHOLD`` requests the reader
sends at most one request per cooldown: with the 30 s floor, at most 2 in any
60 s window, 4 including the opening burst, against ``SNAPSHOT_REQUESTS_PER_60S``
= 48 (Webull's limit is 60). Measured below on a persistent two-hour outage.

No network, no sleeping: every client is a fake and the clock is a fake.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import logging
import tempfile
from pathlib import Path

import pytest

from tbot.data.chain_router import SourceNotDue
from tbot.data.webull_chain import SNAPSHOT_REQUESTS_PER_60S, WebullChainBuilder
from tbot.data.webull_quotes import (
    BREAKER_COOLDOWN_S,
    BREAKER_THRESHOLD,
    WebullQuotes,
)
from tests.test_webull_bar_reader_contract import _CLOSE, _RECORDED
from tests.test_webull_quotes import LIVE_ROW

SYMBOL = "TSLA260921C00370000"
READ_TIMEOUT_TEXT = ("HTTPSConnectionPool(host='api.webull.com', port=443): "
                     "Read timed out. (read timeout=2.0)")
CONNECT_TIMEOUT_TEXT = (
    "HTTPSConnectionPool(host='api.webull.com', port=443): Max retries "
    "exceeded with url: /openapi/x (Caused by ConnectTimeoutError(<urllib3."
    "connection.HTTPSConnection object at 0x1>, 'Connection to api.webull.com "
    "timed out. (connect timeout=2.0)'))")
DNS_TEXT = ("HTTPSConnectionPool(host='api.webull.com%20', port=443): Max "
            "retries exceeded (Caused by NameResolutionError: Failed to "
            "resolve 'api.webull.com%20')")


class ClientException(Exception):
    """The SDK's transport failure, in the SDK's own shape (``webull.core.
    exception.exceptions.ClientException``): ``error_code`` + ``error_msg``,
    no ``http_status``. ``SDK.HttpError`` wraps every ``IOError`` from
    ``requests`` as a STRING, which is why the classifier must read the text."""

    def __init__(self, code, msg=""):
        super().__init__()
        self.error_code = code
        self.error_msg = msg

    def __str__(self):
        return f"{self.error_code} {self.error_msg}"


class ServerException(Exception):
    """The SDK's answer-with-an-error-status shape: carries ``http_status``."""

    def __init__(self, code, msg="", http_status=None):
        super().__init__()
        self.error_code = code
        self.error_msg = msg
        self.http_status = http_status

    def __str__(self):
        return f"HTTP Status: {self.http_status}, Code: {self.error_code}"


def _timeout() -> Exception:
    return ClientException("SDK.HttpError", READ_TIMEOUT_TEXT)


def _connect_timeout() -> Exception:
    return ClientException("SDK.HttpError", CONNECT_TIMEOUT_TEXT)


def _dns() -> Exception:
    return ClientException("SDK.HttpError", DNS_TEXT)


def _rate_limited() -> Exception:
    return ServerException("TOO_MANY_REQUESTS", "slow down", 429)


def _server_error() -> Exception:
    return ServerException("SERVICE_UNAVAILABLE", "", 503)


class _Clock:
    """Monotonic seconds and a wall clock that move only when told to."""

    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def wall(self) -> dt.datetime:
        return dt.datetime(2026, 10, 1, 13, 30, 0, tzinfo=dt.UTC) + dt.timedelta(
            seconds=self.t)


class _Api:
    """A fake option-snapshot client driven by a script of outcomes.

    ``script`` is a callable ``(call_number, clock) -> exception | None``; a
    ``None`` is a healthy answer. Every call is stamped with the clock so a test
    can measure the rolling request rate, and a failing call "takes" ``cost_s``
    of the fake clock the way a 2.0 s read timeout really does.
    """

    def __init__(self, clock: _Clock, script, cost_s: float = 0.0) -> None:
        self.clock = clock
        self.script = script
        self.cost_s = cost_s
        self.times: list[float] = []

    def get_option_snapshot(self, symbols, category):
        self.times.append(self.clock.t)
        exc = self.script(len(self.times), self.clock)
        if exc is not None:
            self.clock.t += self.cost_s
            raise exc
        return [dict(LIVE_ROW, symbol=s) for s in symbols[:1]]


def _symbols(n: int) -> list[str]:
    return [f"TSLA2609{21 + (i // 40):02d}C{370000 + i:08d}" for i in range(n)]


def _reader(api: _Api, clock: _Clock) -> WebullQuotes:
    q = WebullQuotes(app_key="k", app_secret="s")
    q._api = api
    q._instrument_api = api
    q._market_api = api
    q._clock = clock
    q._wall_clock = clock.wall
    return q


def _rolling_max(times: list[float], window: float = 60.0) -> int:
    best = 0
    for i, t0 in enumerate(times):
        best = max(best, sum(1 for t in times[i:] if t - t0 < window))
    return best


# ================================================================ the quotes breaker
def test_three_slow_reads_at_the_open_blinded_the_chain_for_sixteen_minutes():
    """1 Oct 09:30:09, :11, :13: three read timeouts in one cycle (three
    20-symbol requests, 2.0 s each). The breaker stayed shut for 900 s, until
    09:46:07, and the chain returned nothing for those 16 minutes. The next
    cycle is 60 s away; the chain must be asking again by then."""
    clock = _Clock(t=0.0)
    api = _Api(clock, lambda n, c: _timeout() if n <= 3 else None, cost_s=2.0)
    q = _reader(api, clock)

    assert q.snapshot(_symbols(60)) == {}, "three timeouts: nothing came back"
    assert len(api.times) == BREAKER_THRESHOLD
    assert q.breaker_reason() is not None, "three timeouts must open it"
    opened_at = clock.t

    # Not asked inside the short cooldown (it is a breaker, not decoration).
    clock.t = opened_at + 20.0
    assert q.breaker_reason() is not None
    assert q.snapshot(_symbols(20)) == {} and len(api.times) == 3

    # The next 60-second cycle: the chain is asking again and gets an answer.
    clock.t = opened_at + 60.0
    assert q.breaker_reason() is None, (
        "the chain was still dark one cycle after three transient timeouts "
        f"(breaker held for the full {BREAKER_COOLDOWN_S:.0f}s)")
    assert len(q.snapshot(_symbols(20))) == 1
    assert len(api.times) == 4


def test_a_429_still_stops_the_reader_for_the_full_cooldown():
    """The 900 s exists because a 429 means STOP. It must be immediate (one
    request, not three) and last the FULL cooldown, on every endpoint the
    reader serves, whatever came before it."""
    clock = _Clock(t=100.0)
    api = _Api(clock, lambda n, c: _rate_limited() if n == 1 else None)
    q = _reader(api, clock)

    assert q.snapshot(_symbols(120)) == {}
    assert len(api.times) == 1, "a 429 must stop the cycle at once"
    t_open = clock.t
    for dt_s in (30.0, 61.0, 300.0, BREAKER_COOLDOWN_S - 1.0):
        clock.t = t_open + dt_s
        assert q.breaker_reason() is not None, f"reopened {dt_s}s after a 429"
        assert q.snapshot(_symbols(20)) == {}
        assert q.list_contracts("TSLA") is None
        assert q.stock_snapshot("TSLA") is None
    assert len(api.times) == 1, "the venue was dialled while rate limited"
    clock.t = t_open + BREAKER_COOLDOWN_S + 1.0
    assert q.breaker_reason() is None
    assert len(q.snapshot(_symbols(20))) == 1


def test_a_429_after_two_timeouts_still_took_the_full_cooldown():
    """Mixed run: two timeouts then a 429. The 429 owns the cooldown."""
    clock = _Clock()
    seq = [_timeout(), _timeout(), _rate_limited()]
    api = _Api(clock, lambda n, c: seq[n - 1] if n <= 3 else None, cost_s=2.0)
    q = _reader(api, clock)
    q.snapshot(_symbols(60))
    t = clock.t
    clock.t = t + 120.0
    assert q.breaker_reason() is not None
    clock.t = t + BREAKER_COOLDOWN_S - 5.0
    assert q.breaker_reason() is not None
    clock.t = t + BREAKER_COOLDOWN_S + 1.0
    assert q.breaker_reason() is None


def test_a_probe_that_hit_a_429_after_a_timeout_burst_took_the_full_cooldown():
    clock = _Clock()
    api = _Api(clock, lambda n, c: _timeout() if n <= 3 else _rate_limited(),
               cost_s=2.0)
    q = _reader(api, clock)
    q.snapshot(_symbols(60))
    clock.t += 31.0                       # past the short cooldown: the probe
    q.snapshot(_symbols(20))
    assert len(api.times) == 4
    t = clock.t
    clock.t = t + 400.0
    assert q.breaker_reason() is not None, "a 429 on the probe was shortened"
    clock.t = t + BREAKER_COOLDOWN_S + 1.0
    assert q.breaker_reason() is None


@pytest.mark.parametrize("third", [_dns, _server_error,
                                   lambda: RuntimeError("boom")],
                         ids=["connection", "5xx", "unclassifiable"])
def test_a_run_mixing_a_timeout_with_any_other_failure_took_the_short_cooldown(
        third):
    """Failure types are never mixed. Two timeouts and then a connection error,
    a 5xx or something nobody can classify is not 'transient slowness': it takes
    the full cooldown, as every failure did before. Unknown is not zero."""
    clock = _Clock()
    seq = [_timeout(), _timeout(), third()]
    api = _Api(clock, lambda n, c: seq[n - 1] if n <= 3 else None, cost_s=2.0)
    q = _reader(api, clock)
    q.snapshot(_symbols(60))
    t = clock.t
    clock.t = t + 61.0
    assert q.breaker_reason() is not None, (
        "a run containing a non-timeout failure got the short cooldown")
    clock.t = t + BREAKER_COOLDOWN_S + 1.0
    assert q.breaker_reason() is None


@pytest.mark.parametrize("make", [_dns, _server_error,
                                  lambda: RuntimeError("boom"),
                                  lambda: ServerException("UNAUTHORIZED", "", 401)],
                         ids=["connection", "5xx", "unclassifiable", "4xx"])
def test_three_failures_of_any_other_kind_kept_the_full_cooldown(make):
    clock = _Clock()
    api = _Api(clock, lambda n, c: make() if n <= 3 else None, cost_s=0.1)
    q = _reader(api, clock)
    q.snapshot(_symbols(60))
    t = clock.t
    for after in (31.0, 120.0, 600.0, BREAKER_COOLDOWN_S - 2.0):
        clock.t = t + after
        assert q.breaker_reason() is not None, f"asked again after {after}s"
    clock.t = t + BREAKER_COOLDOWN_S + 1.0
    assert q.breaker_reason() is None


def test_a_connect_timeout_was_not_recognised_as_a_timeout():
    """The other half of a timeout: 'Connection to ... timed out. (connect
    timeout=2.0)' arrives wrapped in the same SDK.HttpError string."""
    clock = _Clock()
    api = _Api(clock, lambda n, c: _connect_timeout() if n <= 3 else None,
               cost_s=2.0)
    q = _reader(api, clock)
    q.snapshot(_symbols(60))
    clock.t += 60.0
    assert q.breaker_reason() is None


def test_the_timeout_cooldown_doubled_and_capped_at_the_full_cooldown():
    """A persistent timeout is not transient: 30, 60, 120, 240, 480, 900, 900."""
    clock = _Clock()
    api = _Api(clock, lambda n, c: _timeout(), cost_s=0.0)
    q = _reader(api, clock)
    q.snapshot(_symbols(60))                 # the opening burst
    waits = []
    for _ in range(8):
        # find the exact cooldown by stepping the clock until it closes
        waited = 0.0
        while q.breaker_reason() is not None:
            clock.t += 1.0
            waited += 1.0
        waits.append(waited)
        q.snapshot(_symbols(20))             # the probe fails again
    assert waits == [30.0, 60.0, 120.0, 240.0, 480.0, 900.0, 900.0, 900.0], waits


def test_a_success_forgot_the_escalation_so_the_next_burst_started_short_again():
    clock = _Clock()
    healthy = {"on": False}
    api = _Api(clock, lambda n, c: None if healthy["on"] else _timeout())
    q = _reader(api, clock)
    q.snapshot(_symbols(60))
    clock.t += 31.0
    q.snapshot(_symbols(20))                 # fails: second opening, 60 s
    clock.t += 61.0
    healthy["on"] = True
    assert len(q.snapshot(_symbols(20))) == 1    # the probe succeeds: closed
    healthy["on"] = False
    q.snapshot(_symbols(60))                 # a fresh burst of three
    t = clock.t
    clock.t = t + 31.0
    assert q.breaker_reason() is None, (
        "the next burst inherited the escalated cooldown of the previous one")


def test_an_open_time_probe_cannot_exceed_the_rate_limit_budget():
    """The 429 budget: 48 requests per rolling 60 s (limit 60). A caller that
    hammers the reader every second through a PERSISTENT two-hour timeout outage
    must stay far inside it: after the opening burst, at most one request per
    cooldown, never more than 2 in a minute, and a probe is ONE request even
    when the caller has six batches to send."""
    clock = _Clock()
    api = _Api(clock, lambda n, c: _timeout(), cost_s=2.0)
    q = _reader(api, clock)
    for _ in range(2 * 60 * 60):
        q.snapshot(_symbols(120))            # 6 batches wanted every second
        clock.t += 1.0
    times = api.times
    assert times[:BREAKER_THRESHOLD] == [0.0, 2.0, 4.0]
    window = _rolling_max(times)
    assert window <= BREAKER_THRESHOLD + 1, (
        f"{window} requests inside 60 s against an outage")
    assert window < SNAPSHOT_REQUESTS_PER_60S
    steady = _rolling_max([t for t in times if t > 60.0])
    assert steady <= 2, f"{steady} requests in a minute after the opening burst"
    # Probes after the opening burst are single requests, never a fresh burst.
    gaps = [b - a for a, b in zip(times[BREAKER_THRESHOLD - 1:],
                                  times[BREAKER_THRESHOLD:], strict=False)]
    assert all(g >= 29.0 for g in gaps), gaps
    # The first 15 minutes cost 3 + 6 probes (30, 60, 120, 240, 480 s then 900).
    assert len([t for t in times if t < 900.0]) <= BREAKER_THRESHOLD + 6


def test_an_open_time_probe_is_one_request_not_a_fresh_burst():
    clock = _Clock()
    api = _Api(clock, lambda n, c: _timeout(), cost_s=2.0)
    q = _reader(api, clock)
    q.snapshot(_symbols(120))
    assert len(api.times) == 3
    clock.t += 31.0
    q.snapshot(_symbols(120))                # six batches wanted
    assert len(api.times) == 4, (
        f"the half-open probe sent {len(api.times) - 3} requests")


# ------------------------------------------------- what the SDK really raises
def test_the_sdks_own_exceptions_were_classified_by_a_guessed_shape():
    """The classifier is only as good as the shape it reads. This builds the
    SDK's REAL exception classes with the text of the 1 Oct log line."""
    exc_mod = pytest.importorskip("webull.core.exception.exceptions")
    from webull.core.exception import error_code

    from tbot.data.webull_quotes import classify_failure
    http = error_code.SDK_HTTP_ERROR
    assert classify_failure(exc_mod.ClientException(http, READ_TIMEOUT_TEXT)) \
        == "timeout"
    assert classify_failure(exc_mod.ClientException(http, CONNECT_TIMEOUT_TEXT)) \
        == "timeout"
    assert classify_failure(exc_mod.ClientException(http, DNS_TEXT)) == "connection"
    assert classify_failure(exc_mod.ServerException("X", "", 429, "r")) \
        == "rate_limit"
    assert classify_failure(exc_mod.ServerException("X", "", 503, "r")) == "server"
    assert classify_failure(exc_mod.ServerException("X", "", 401, "r")) \
        == "unclassified"
    assert classify_failure(RuntimeError("read timed out")) == "unclassified"
    assert classify_failure(TimeoutError("x")) == "timeout"


def test_the_log_named_the_cause_and_the_cooldown(caplog):
    clock = _Clock()
    api = _Api(clock, lambda n, c: _timeout(), cost_s=2.0)
    q = _reader(api, clock)
    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_quotes"):
        q.snapshot(_symbols(60))
    assert "3 consecutive timeouts" in caplog.text
    assert "not asking again for 30s" in caplog.text
    assert "The chain is unaffected" not in caplog.text, (
        "the 1 Oct log line said the chain was unaffected; it went dark")


# ================================================================= the bars breaker
class _Market:
    def __init__(self, clock: _Clock, script, cost_s: float = 0.0) -> None:
        self.clock, self.script, self.cost_s = clock, script, cost_s
        self.times: list[float] = []

    def get_batch_history_bar(self, *args, **kwargs):
        self.times.append(self.clock.t)
        exc = self.script(len(self.times), self.clock)
        if exc is not None:
            self.clock.t += self.cost_s
            raise exc
        return _RECORDED

    def get_history_bar(self, *a, **kw):  # pragma: no cover - guard
        raise AssertionError("the single-symbol bar path must never be asked")


def _bar_reader(market: _Market, clock: _Clock) -> WebullQuotes:
    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = market
    q._clock = clock
    q._wall_clock = clock.wall
    return q


def _fetch(q: WebullQuotes):
    return q.stock_bars_fetch("TSLA", 200, now=_CLOSE)


def test_three_slow_bar_reads_at_the_open_blinded_the_chart_for_fifteen_minutes():
    """The bars reader has its OWN breaker with the same 900 s. One request a
    cycle means three CYCLES to trip it (09:30, 09:31, 09:32), and then the
    chart and the opening drive are dark until 09:47. The next cycle after the
    trip must ask again."""
    clock = _Clock()
    market = _Market(clock, lambda n, c: _timeout() if n <= 3 else None,
                     cost_s=2.0)
    q = _bar_reader(market, clock)
    for _ in range(3):
        assert _fetch(q) is None
        clock.t += 58.0                      # the next 60 s cycle
    assert len(market.times) == 3
    # The breaker opened on the third failure; the next cycle is ~58 s later.
    assert q.bar_breaker_reason() is None, (
        "the bars reader was still shut one cycle after three transient "
        f"timeouts (held for {BREAKER_COOLDOWN_S:.0f}s)")
    assert _fetch(q) is not None
    assert len(market.times) == 4


def test_the_bars_breaker_held_inside_the_short_cooldown_and_named_the_cause():
    clock = _Clock()
    market = _Market(clock, lambda n, c: _timeout(), cost_s=0.0)
    q = _bar_reader(market, clock)
    for _ in range(3):
        _fetch(q)
    reason = q.bar_breaker_reason()
    assert reason is not None
    assert "3 consecutive timeouts" in reason and "429" not in reason
    clock.t += 10.0
    assert _fetch(q) is None and len(market.times) == 3, "asked inside cooldown"


def test_a_429_still_stops_the_bars_reader_for_the_full_cooldown():
    clock = _Clock()
    market = _Market(clock, lambda n, c: _rate_limited() if n == 1 else None)
    q = _bar_reader(market, clock)
    assert _fetch(q) is None
    t = clock.t
    for after in (30.0, 61.0, 400.0, BREAKER_COOLDOWN_S - 1.0):
        clock.t = t + after
        reason = q.bar_breaker_reason()
        assert reason is not None and "429" in reason, after
        assert _fetch(q) is None
    assert len(market.times) == 1, "the bars endpoint was dialled while limited"
    clock.t = t + BREAKER_COOLDOWN_S + 1.0
    assert q.bar_breaker_reason() is None
    assert _fetch(q) is not None


def test_a_bars_run_mixing_a_timeout_with_another_failure_took_the_short_cooldown():
    clock = _Clock()
    seq = [_timeout(), _timeout(), _server_error()]
    market = _Market(clock, lambda n, c: seq[n - 1] if n <= 3 else None)
    q = _bar_reader(market, clock)
    for _ in range(3):
        _fetch(q)
    t = clock.t
    clock.t = t + 61.0
    assert q.bar_breaker_reason() is not None
    clock.t = t + BREAKER_COOLDOWN_S + 1.0
    assert q.bar_breaker_reason() is None


def test_an_open_time_bar_probe_cannot_exceed_the_rate_limit_budget():
    clock = _Clock()
    market = _Market(clock, lambda n, c: _timeout(), cost_s=2.0)
    q = _bar_reader(market, clock)
    for _ in range(2 * 60 * 60):
        _fetch(q)
        clock.t += 1.0
    times = market.times
    window = _rolling_max(times)
    assert window <= BREAKER_THRESHOLD + 1, window
    assert window < SNAPSHOT_REQUESTS_PER_60S
    assert _rolling_max([t for t in times if t > 60.0]) <= 2
    assert len([t for t in times if t < 900.0]) <= BREAKER_THRESHOLD + 6


def test_a_bar_timeout_burst_silenced_the_option_chain():
    """The two breakers stay independent (``test_a_bar_rate_limit_silenced_the_
    option_chain``): a bars timeout burst must not open the chain's."""
    clock = _Clock()
    market = _Market(clock, lambda n, c: _timeout())
    q = _bar_reader(market, clock)
    for _ in range(3):
        _fetch(q)
    assert q.bar_breaker_reason() is not None
    assert q._breaker_open() is False


# ===================================================== the real 1 Oct sequence
def _book_rows(n: int = 100) -> list[str]:
    return [f"TSLA261020C00{(300 + i) * 1000:06d}" for i in range(n)]


class _RealisticVenue:
    """Fake SDK clients for the chain: a listing, an option snapshot and a stock
    print, with the first three snapshot requests timing out (1 Oct 09:30:09,
    :11, :13) and every later one answering."""

    def __init__(self, clock: _Clock, wall0: dt.datetime) -> None:
        self.clock = clock
        self.wall0 = wall0
        self.snapshot_times: list[float] = []

    def now(self) -> dt.datetime:
        return self.wall0 + dt.timedelta(seconds=self.clock.t)

    # instrument client
    def list_option_contracts(self, **kw):
        rows = [{"symbol": s, "root_symbol": "TSLA", "def_type": "STANDARD",
                 "multiplier": 100, "status": "LISTING"} for s in _book_rows()]
        return {"instruments": rows}

    # market client
    def get_snapshot(self, symbols, category, **kw):
        return [{"symbol": "TSLA", "price": "350.00", "bid": "349.95",
                 "ask": "350.05",
                 "quote_time": int((self.now() - dt.timedelta(seconds=1))
                                   .timestamp() * 1000)}]

    # option client
    def get_option_snapshot(self, symbols, category):
        self.snapshot_times.append(self.clock.t)
        if len(self.snapshot_times) <= 3:
            self.clock.t += 2.0
            raise _timeout()
        stamp = int((self.now() - dt.timedelta(seconds=2)).timestamp() * 1000)
        return [dict(LIVE_ROW, symbol=s, bid="10.00", ask="10.10",
                     delta="0.5", imp_vol="0.76", quote_time=stamp,
                     last_trade_time=stamp, delay_minutes=0) for s in symbols]


def test_the_first_of_october_open_replayed_the_chain_answers_inside_the_short_cooldown():
    """Replay of the logged sequence through the real chain builder over the
    real reader: timeouts at 09:30:09, :11, :13 (the chain's three snapshot
    requests), the reader's breaker opens at :13, the 09:31 cycle must be the
    chain answering again - not 09:46.

    Pure: fake SDK, fake clocks, no network, no sleep."""
    open_wall = dt.datetime(2026, 10, 1, 13, 30, 9, tzinfo=dt.UTC)   # 09:30:09 ET
    clock = _Clock(t=0.0)
    venue = _RealisticVenue(clock, open_wall)
    q = WebullQuotes(app_key="k", app_secret="s")
    q._api = venue
    q._instrument_api = venue
    q._market_api = venue
    q._clock = clock
    q._wall_clock = venue.now
    with tempfile.TemporaryDirectory() as tmp:
        builder = WebullChainBuilder(q, Path(tmp), wall_clock=venue.now,
                                     budget_s=60.0, clock=clock)
        # 09:30:09 cycle: the hot band is asked in several requests; the first
        # three time out and the reader's breaker opens at 09:30:13.
        first = None
        with contextlib.suppress(SourceNotDue):
            first = builder.fetch(venue.now())
        assert first is None, "a cycle of three timeouts must not ship a book"
        assert len(venue.snapshot_times) == 3, venue.snapshot_times
        assert venue.snapshot_times == [0.0, 2.0, 4.0]
        assert q.breaker_reason() is not None

        # 09:30:30: still inside the cooldown, the builder says so and asks nothing.
        clock.t = 21.0
        with pytest.raises(SourceNotDue):
            builder.fetch(venue.now())
        assert len(venue.snapshot_times) == 3

        # 09:31:13: the next cycle. The reader answers; the chain has a book.
        clock.t = 64.0
        second = builder.fetch(venue.now())
        assert second is not None, (
            "the 09:31 cycle still had no chain; the log shows 09:46:12")
        assert len(venue.snapshot_times) > 3
