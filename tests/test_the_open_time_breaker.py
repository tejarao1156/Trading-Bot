"""The open-time breaker (group O-B of ``docs/audit/research/open-and-events.md``).

THE DEFECT, MEASURED. On Thursday 1 Oct 2026 at 09:30:09, :11 and :13 ET three
Webull read timeouts (``read timeout=2.0``) opened the reader's per-host breaker
for ``BREAKER_COOLDOWN_S`` = 900 s. Hot coverage fell to 44 % (181 of 413) against
the 90 % floor, the log said "no chain snapshot this cycle" every minute until
09:46:07, and the recorded book has no 1 Oct open. It happened on 1 of the 4
recorded Webull mornings. The 900 s exists because a 429 means STOP; it was being
paid for a venue that was merely slow for four seconds.

THE DESIGN (written before the code; the numbers are measured below).

* A failure is classified, never guessed: ``timeout``, ``rate_limit``,
  ``connection``, ``server`` or ``unclassified``. Unknown is the CONSERVATIVE case.
* Only a run made entirely of timeouts gets the short, escalating cooldown:
  30 s, 60, 120, 240, 480, then capped at the full 900. Any other failure in the
  run, and any 429 at any time, takes the full 900 s exactly as before.
  (Group BRK-CONN widened "timeouts" to "timeouts and connection errors": a DNS
  burst is the same class of transient, 1 Oct 09:30:09-:13. A 429, a 5xx, a 401
  and anything unclassified still take the full 900 s. The tests for that are in
  ``test_the_breaker_survives_sleep_and_dns.py``.)
* After the cooldown the state stays "half open": ``_failures`` is still at the
  threshold, so the next request is a single probe and one more failure re-opens
  at once (a 6-batch snapshot sends 1 request, not 6).
* A success resets everything. The state is in memory and starts closed.

THE BUDGET, FOR ONE FAILING ENDPOINT. The probe is gated by the same
``_breaker_open`` check as every other request, so after the opening burst of
``BREAKER_THRESHOLD`` requests the reader sends at most one request per cooldown:
with the 30 s floor, at most 2 in any 60 s window, 4 including the opening burst,
against ``SNAPSHOT_REQUESTS_PER_60S`` = 60 (Webull's limit is 60, and since the
operator's 27/28 Oct 2026 decision there is no margin between them). In the chain's
real call order (1 stock print plus up to 3 option batches per recovery attempt,
one ladder per endpoint) the measured figures are in
``test_the_open_time_breaker_darkness.py``: at most 4 in any 60 s.

Round 2 (``test_the_open_time_breaker_darkness.py``) adds the cut-off: a run of
timeouts never keeps the breaker shut past its first opening + 900 s. Round 3
(``test_the_open_time_breaker_old_rule.py``) makes that cut-off the OLD rule's own
deadline and proves it against an embedded model of the old rule for any shape of
event, not only for a continuous outage.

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


@pytest.mark.parametrize("third", [_server_error,
                                   lambda: RuntimeError("boom")],
                         ids=["5xx", "unclassifiable"])
def test_a_run_mixing_a_timeout_with_any_other_failure_took_the_short_cooldown(
        third):
    """Failure types are never mixed. Two timeouts and then a 5xx or something
    nobody can classify is not 'transient slowness': it takes the full cooldown,
    as every failure did before. Unknown is not zero.

    (A connection error, the DNS case, was on this list until group BRK-CONN: it
    is now one of the two transient kinds and a run of timeouts and connection
    errors takes the short ladder; ``test_the_breaker_survives_sleep_and_dns.py``
    pins that, and that a 5xx or an unclassified error among them still takes
    the full cooldown.)"""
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


@pytest.mark.parametrize("make", [_server_error,
                                  lambda: RuntimeError("boom"),
                                  lambda: ServerException("UNAUTHORIZED", "", 401)],
                         ids=["5xx", "unclassifiable", "4xx"])
def test_three_failures_of_any_other_kind_kept_the_full_cooldown(make):
    """Three 5xx, three unclassified errors or three 401s keep the full 900 s.
    (Three connection errors left this list in group BRK-CONN: see
    ``test_the_breaker_survives_sleep_and_dns.py``.)"""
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
    """A persistent timeout is not transient: 30, 60, 120, 240, 450 (the 480 cut to the first opening + 900), then 900, 900."""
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
    assert waits == [30.0, 60.0, 120.0, 240.0, 450.0, 900.0, 900.0, 900.0], waits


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
    """The 429 budget: 60 requests per rolling 60 s, the full confirmed limit
    with no margin below it (operator decision, 27/28 Oct 2026). A caller that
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
    # The first 15 minutes cost 3 + 5 probes (30, 60, 120, 240, 450 s, the last cut
    # to the first opening + 900) for ONE failing endpoint hammered every second;
    # the chain's call order is measured in test_the_open_time_breaker_darkness.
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


# ------------------------------------- one breaker, several endpoints (review round)
class _TwoEndpoints:
    """Option snapshot, listing and stock print as separate scripts on ONE
    reader: the chain builder calls the stock print first every cycle, so after
    a cooldown that call is the probe."""

    def __init__(self, clock: _Clock, option=None, stock=None, listing=None,
                 option_cost_s: float = 2.0) -> None:
        self.clock = clock
        self.option = option or (lambda n: None)
        self.stock = stock or (lambda n: None)
        self.listing = listing or (lambda n: None)
        self.option_cost_s = option_cost_s
        self.option_times: list[float] = []
        self.stock_times: list[float] = []
        self.listing_times: list[float] = []

    def get_option_snapshot(self, symbols, category):
        self.option_times.append(self.clock.t)
        exc = self.option(len(self.option_times))
        if exc is not None:
            self.clock.t += self.option_cost_s
            raise exc
        return [dict(LIVE_ROW, symbol=s) for s in symbols[:1]]

    def get_snapshot(self, symbols, category, **kw):
        self.stock_times.append(self.clock.t)
        exc = self.stock(len(self.stock_times))
        if exc is not None:
            raise exc
        return [{"symbol": "TSLA", "price": "350.00", "bid": "349.95",
                 "ask": "350.05"}]

    def list_option_contracts(self, **kw):
        self.listing_times.append(self.clock.t)
        exc = self.listing(len(self.listing_times))
        if exc is not None:
            raise exc
        return {"instruments": []}


def _two_endpoint_reader(venue: _TwoEndpoints, clock: _Clock) -> WebullQuotes:
    q = WebullQuotes(app_key="k", app_secret="s")
    q._api = venue
    q._instrument_api = venue
    q._market_api = venue
    q._clock = clock
    q._wall_clock = clock.wall
    return q


def _chain_cycle(q: WebullQuotes) -> None:
    """What the chain builder does each cycle: the stock print first, then the
    option snapshot (``webull_chain.py``)."""
    q.stock_snapshot("TSLA")
    q.snapshot(_symbols(60))


def test_a_healthy_stock_endpoint_made_the_timing_out_option_endpoint_forget_its_escalation():
    """Review finding, measured: every endpoint shares ONE breaker, and the
    chain asks the stock print first each cycle. After the 30 s cooldown that
    healthy stock answer is the probe, and its success zeroed the escalation, so
    the option snapshot was hit with 3 timed-out requests EVERY 60 s cycle (180
    requests in an hour; the old rule sent about 12). The escalation belongs to
    the endpoint that keeps failing."""
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: _timeout())
    q = _two_endpoint_reader(venue, clock)
    for _ in range(60):                      # sixty one-minute cycles
        start = clock.t
        _chain_cycle(q)
        clock.t = start + 60.0
    assert len(venue.stock_times) > 0, "the stock endpoint was never asked"
    assert len(venue.option_times) <= 27, (
        f"{len(venue.option_times)} option requests in an hour against a "
        "persistently timing-out endpoint while the stock endpoint answered")
    # Steady state: after the escalation has had 10 minutes to climb, no more
    # than one burst of three per 250 s (the gap after the cut to the first
    # opening + 900 is 300 s, then 900 s), never one per cycle.
    late = [t for t in venue.option_times if t > 600.0]
    assert _rolling_max(late, window=250.0) <= BREAKER_THRESHOLD, late


def test_the_option_cooldown_still_doubled_while_the_stock_endpoint_answered():
    """30, 60, 120, 240, 450 (cut to the first opening + 900), 900 between the bursts, with a healthy stock
    endpoint probing and closing the shared breaker in between."""
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: _timeout(), option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    q.snapshot(_symbols(60))                 # the opening burst
    waits = []
    for _ in range(7):
        waited = 0.0
        while q.breaker_reason() is not None:
            clock.t += 1.0
            waited += 1.0
        waits.append(waited)
        assert q.stock_snapshot("TSLA") is not None    # the healthy probe
        q.snapshot(_symbols(60))                       # three more timeouts
    assert waits == [30.0, 60.0, 120.0, 240.0, 450.0, 900.0, 900.0], waits


def test_a_stock_success_did_not_reset_the_shared_failure_count():
    """The per-endpoint escalation leaves the shared failure COUNT as it was: a
    healthy answer from any endpoint zeroes it, so two later timeouts are a run
    of two and the breaker stays shut."""
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: _timeout(), option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    q.snapshot(_symbols(60))                 # opens (3 failures)
    clock.t += 31.0
    assert q.stock_snapshot("TSLA") is not None
    assert q.breaker_reason() is None
    n = len(venue.option_times)
    q.snapshot(_symbols(40))                 # two batches, two timeouts
    assert len(venue.option_times) == n + 2
    assert q.breaker_reason() is None, (
        "failures from before a healthy stock answer were still counted")


def test_the_listing_cooldown_doubled_while_the_stock_endpoint_answered():
    """The escalation is kept for whichever endpoint is failing, not only for
    the option snapshot: a listing that keeps timing out climbs too."""
    clock = _Clock()
    venue = _TwoEndpoints(clock, listing=lambda n: _timeout())
    q = _two_endpoint_reader(venue, clock)
    for _ in range(3):
        q.list_contracts("TSLA")             # the opening burst
    waits = []
    for _ in range(5):
        waited = 0.0
        while q.breaker_reason() is not None:
            clock.t += 1.0
            waited += 1.0
        waits.append(waited)
        assert q.stock_snapshot("TSLA") is not None
        for _ in range(3):
            q.list_contracts("TSLA")
    assert waits == [30.0, 60.0, 120.0, 240.0, 450.0], waits


def test_a_server_error_on_the_listing_then_option_timeouts_took_the_full_cooldown():
    """Failures are counted across endpoints, so a mixed run is judged across
    endpoints: a 503 on the listing and two option timeouts reach the threshold
    together and must take the FULL cooldown (named after the mistake of judging
    each endpoint on its own, which calls this 'only timeouts'). It was a DNS
    failure on the listing until group BRK-CONN made a connection error one of
    the transient kinds; the 503 keeps the cross-endpoint accounting pinned."""
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: _timeout(),
                          listing=lambda n: _server_error(), option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    assert q.list_contracts("TSLA") is None
    q.snapshot(_symbols(60))                 # two timeouts reach the threshold
    assert len(venue.option_times) == 2
    t = clock.t
    clock.t = t + 61.0
    assert q.breaker_reason() is not None, "a mixed run got the short cooldown"
    clock.t = t + BREAKER_COOLDOWN_S + 1.0
    assert q.breaker_reason() is None


def test_a_429_on_the_stock_endpoint_then_option_timeouts_kept_the_full_cooldown():
    """A 429 stops the whole reader for the full time; the endpoint that
    answers the probe afterwards does not launder it for the others."""
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: _timeout(),
                          stock=lambda n: _rate_limited() if n == 1 else None,
                          option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    assert q.stock_snapshot("TSLA") is None
    t = clock.t
    clock.t = t + 400.0
    assert q.breaker_reason() is not None
    assert venue.option_times == []
    clock.t = t + BREAKER_COOLDOWN_S + 1.0
    q.snapshot(_symbols(60))                 # three timeouts, 429 not forgotten
    t2 = clock.t
    clock.t = t2 + 61.0
    assert q.breaker_reason() is not None, (
        "the option endpoint's timeouts took the short cooldown while the "
        "stock endpoint's 429 had never been answered")


# ---------------------- a success forgot nothing / forgot too little (survivors)
def test_a_success_did_not_reset_the_failure_count_so_two_old_failures_counted_again():
    """Two timeouts, then an answer, then ONE more timeout is a run of one, not
    three: the breaker must stay shut."""
    clock = _Clock()
    calls = {"n": 0}

    def script(n, c):
        calls["n"] += 1
        return None if calls["n"] == 3 else _timeout()

    api = _Api(clock, script, cost_s=0.0)
    q = _reader(api, clock)
    q.snapshot(_symbols(20))                 # timeout (1)
    q.snapshot(_symbols(20))                 # timeout (2)
    assert q.breaker_reason() is None
    q.snapshot(_symbols(20))                 # answers: the count is forgotten
    q.snapshot(_symbols(20))                 # exactly one more timeout
    assert calls["n"] == 4
    assert q.breaker_reason() is None, (
        "failures from before an answer were counted into the next run")


def test_a_success_did_not_forget_a_non_timeout_so_the_next_timeouts_took_the_long_cooldown():
    """Two 5xx, an answer, then three timeouts: a fresh run made only of
    timeouts, so the SHORT cooldown. The old run is forgotten. (Two 5xx, not two
    connection errors: a connection error is a transient kind since BRK-CONN, so
    forgetting it would show nothing.)"""
    clock = _Clock()
    calls = {"n": 0}

    def script(n, c):
        calls["n"] += 1
        if calls["n"] <= 2:
            return _server_error()
        if calls["n"] == 3:
            return None
        return _timeout()

    api = _Api(clock, script, cost_s=0.0)
    q = _reader(api, clock)
    q.snapshot(_symbols(20))                 # 5xx (1 failure, closed)
    q.snapshot(_symbols(20))                 # 5xx (2 failures, closed)
    assert q.breaker_reason() is None
    q.snapshot(_symbols(20))                 # answers: the run is forgotten
    for _ in range(3):
        q.snapshot(_symbols(20))             # three timeouts
    assert q.breaker_reason() is not None
    t = clock.t
    clock.t = t + 31.0
    assert q.breaker_reason() is None, (
        "a 5xx from before an answer lengthened the next, purely transient, "
        "cooldown")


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


def test_a_bars_success_did_not_reset_the_failure_count_so_old_failures_counted_again():
    clock = _Clock()
    seq = {1: _timeout(), 2: _timeout(), 4: _timeout()}      # call 3 answers
    market = _Market(clock, lambda n, c: seq.get(n))
    q = _bar_reader(market, clock)
    for _ in range(3):
        _fetch(q)                            # fail, fail, answer
    assert len(market.times) == 3
    _fetch(q)                                # one more failure: a run of one
    assert len(market.times) == 4
    assert q.bar_breaker_reason() is None, (
        "bar failures from before an answer were counted into the next run")


def test_a_bars_success_did_not_forget_a_non_timeout_so_the_next_timeouts_were_lengthened():
    clock = _Clock()
    seq = {1: _server_error(), 2: _server_error()}           # call 3 answers
    market = _Market(clock, lambda n, c: seq.get(n) if n <= 3 else _timeout())
    q = _bar_reader(market, clock)
    for _ in range(3):
        _fetch(q)                            # 5xx, 5xx, answer
    for _ in range(3):
        _fetch(q)                            # three timeouts: a fresh run
    assert q.bar_breaker_reason() is not None
    t = clock.t
    clock.t = t + 31.0
    assert q.bar_breaker_reason() is None, (
        "a 5xx from before an answer lengthened the next transient cooldown")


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
