"""HELD-READ-EVERY-5S (22 Nov 2026), the reader's side: with ``held_read_keep_trying`` ON the held
read never stops trying for a slow host, and waits only a short, bounded time after a rate limit.

THE MISTAKE. The held read (HELD-WATCH-ACT, row 19) stopped for three reasons that are not "the venue
said stop": the shared pause (a run of timeouts, a connection error, a 5xx), its own ladder (3
timeouts in a row, then 30 s ... 900 s) and a 429 (900 s for every reader, so every held position was
unpriced for a quarter of an hour). The operator, 22 Nov 2026, 13:37:36 ET: "it have to keep on
trying never stop trying it have to try every 5 sec for holding items", and 13:39:22 ET: "yes and
next item" to a short wait (about a minute) after "too many requests", then back to every 5 seconds.

Every test is named after a way this could have been built wrong. No network, no sleeping: the SDK
client is a fake and the clock is a fake (the helpers of ``test_the_open_time_breaker.py``). The
flag is OFF on a fresh reader (the object default): every row-19 test of the old gate still runs
the old code, which is what the rollback is.
"""
from __future__ import annotations

import logging
import random
import threading

import pytest

import tbot.data.webull_quotes as wq
from tbot.data.held_read import HELD_RATE_LIMIT_WAIT_WORDS, HELD_REFUSED_WORDS
from tests.test_held_read_through_timeout_pause import (
    _scan_fail,
    _shared,
    _three_timeouts,
    _Unclassified,
    consumer_hits,
)
from tests.test_the_open_time_breaker import (
    ServerException,
    _Api,
    _Clock,
    _dns,
    _rate_limited,
    _reader,
    _server_error,
    _symbols,
    _timeout,
)

LOGGER = "tbot.data.webull_quotes"


class _Forbidden(Exception):
    def __init__(self):
        super().__init__("HTTP Status: 403")
        self.http_status = 403


def _on(script, *, cost_s: float = 0.0, t: float = 100.0):
    """A reader with the flag ON over a scripted client and a fake clock."""
    clock = _Clock(t=t)
    api = _Api(clock, script, cost_s=cost_s)
    q = _reader(api, clock)
    q.set_held_keep_trying(True)
    return q, api, clock


def _held_lines(caplog) -> list:
    return [r for r in caplog.records if r.getMessage().startswith("webull quotes: held keep-trying")]


# ============================================================ the flag
def test_the_flag_ships_off_on_a_fresh_reader():
    """The object default is OFF: a reader nobody switched on runs the row-19 code byte for byte (the
    rollback). Only ``set_held_keep_trying(True)`` (the app, paper only) changes it, and only a real
    ``True`` does."""
    q = _reader(_Api(_Clock(), lambda n, c: None), _Clock())
    assert q.held_keep_trying is False
    for odd in (1, "true", None, 0.5, "yes"):
        q.set_held_keep_trying(odd)
        assert q.held_keep_trying is False, odd
    q.set_held_keep_trying(True)
    assert q.held_keep_trying is True
    q.set_held_keep_trying(False)
    assert q.held_keep_trying is False


def test_the_constants_are_what_the_operator_agreed():
    """60, then 120, 300, 900: the ladder of the brief (Q3). A floor of 60 is pinned: a number below
    the vendor's own window would invite a second 429 inside it."""
    assert wq.HELD_RATE_LIMIT_LADDER_S == (60.0, 120.0, 300.0, 900.0)
    assert min(wq.HELD_RATE_LIMIT_LADDER_S) >= 60.0
    assert wq.HELD_RATE_LIMIT_LADDER_S[-1] == wq.BREAKER_COOLDOWN_S
    assert wq.HELD_AUTH_RETRY_S == 60.0
    for name in ("HELD_RATE_LIMIT_LADDER_S", "HELD_AUTH_RETRY_S"):
        assert name in wq.__all__


# ============================================================ a slow host never stops the read
def test_a_held_lot_went_unpriced_during_a_timeout_pause():
    """19 and 20 Nov: the scan's three timeouts shut the shared pause and the idle-gap watch sent
    nothing until it ended (the watch's gate holds on any open or counting shared reader). With the
    flag ON both the watch's read and the engine's read go through it."""
    q, api, clock = _on(lambda n, c: None)
    _three_timeouts(q)
    assert q.breaker_reason() is not None and q._failures > 0
    clock.t += 5.0
    assert q.held_hold_reason() is None
    assert len(q.watch_snapshot(_symbols(1))) == 1, "the watch's read did not go through the pause"
    clock.t += 5.0
    assert len(q.held_snapshot(_symbols(1))) == 1, "the engine's read did not go through the pause"
    assert len(api.times) == 2

    # the control: the same pause with the flag OFF sends nothing from the watch (row 19's rule)
    q2, api2, clock2 = _on(lambda n, c: None)
    q2.set_held_keep_trying(False)
    _three_timeouts(q2)
    clock2.t += 5.0
    assert q2.watch_snapshot(_symbols(1)) == {} and api2.times == []


@pytest.mark.parametrize("make", [_timeout, _dns, _server_error], ids=["timeout", "connection", "5xx"])
def test_a_shared_pause_of_any_transient_kind_shut_the_held_read(make):
    """Not only a pause that timeouts alone opened (row 19): a connection error or a 5xx in the
    run that opened the shared pause does not shut the held read either."""
    q, api, clock = _on(lambda n, c: None)
    _scan_fail(q, _timeout(), _timeout(), make())
    assert q.breaker_reason() is not None
    clock.t += 3.0
    assert q.held_hold_reason() is None, q.held_hold_reason()
    assert len(q.held_snapshot(_symbols(1))) == 1 and len(api.times) == 1


def test_the_held_read_stopped_trying_after_a_timeout():
    """Three held timeouts in a row opened the held path's own pause (30 s, then 60 ... 900 s), so
    the 4th read waited. With the flag ON the 4th, 5th and 6th are sent at the next step each, and
    the first answer is read."""
    q, api, clock = _on(lambda n, c: _timeout() if n <= 5 else None)
    sent_at = []
    for _ in range(7):
        q.held_snapshot(_symbols(1))
        sent_at.append(len(api.times))
        clock.t += 5.0
    assert sent_at == [1, 2, 3, 4, 5, 6, 7], f"a read was withheld: {sent_at}"
    assert q._watch_open_until is None and q._watch_failures == {}, "the held path's own pause moved"
    assert q.held_hold_reason() is None


@pytest.mark.parametrize("make", [_timeout, _dns, _server_error], ids=["timeout", "connection", "5xx"])
def test_a_transient_held_failure_moved_the_shared_reader(make):
    """A held timeout, connection error or 5xx never touches the shared count, deadline, cut-off,
    ladder or marks (R4's send-order counting is what it was), and never the entry read's gate."""
    q, _api, clock = _on(lambda n, c: make())
    before = _shared(q)
    for _ in range(6):
        q.held_snapshot(_symbols(1))
        clock.t += 5.0
    assert _shared(q) == before
    assert q.breaker_reason() is None and q.entry_hold_reason() is None
    assert q.watch_hold_reason() is None, "the strict gate (stock print, entry read) was shut by held trouble"


def test_a_held_answer_moved_the_shared_breaker():
    """A held answer closes nothing and extends nothing: a scan 429's 900 s runs to its end whatever
    the held reads do (``test_a_held_read_success_closed_the_shared_breaker`` of row 19, with the
    flag ON and after the held wait)."""
    q, api, clock = _on(lambda n, c: None)
    _scan_fail(q, _rate_limited())
    until = q._open_until
    clock.t += 61.0
    assert len(q.held_snapshot(_symbols(1))) == 1 and len(api.times) == 1
    assert q._open_until == until and q.breaker_reason() is not None, "a held answer moved the 900 s"
    assert q.snapshot_attempt(_symbols(5)).sent_at is None, "the scan was sent behind the 429"


def test_held_reads_never_moved_the_shared_reader_over_random_runs():
    """Property: over random runs of scan outcomes and held outcomes (timeouts, connection errors, 5xx,
    answers) the shared reader's state equals that of a twin that saw the scan outcomes alone. The
    held requests are the only difference, and they leave no trace on it (the row-19 property)."""
    rng = random.Random(22)
    for _ in range(60):
        clock_a, clock_b = _Clock(t=100.0), _Clock(t=100.0)
        held_script = []
        api_a = _Api(clock_a, lambda n, c, s=held_script: s[(n - 1) % len(s)] if s else None)
        api_b = _Api(clock_b, lambda n, c: None)
        a, b = _reader(api_a, clock_a), _reader(api_b, clock_b)
        a.set_held_keep_trying(True)
        for _step in range(40):
            dt_s = rng.choice((0.0, 1.0, 5.0, 31.0, 61.0, 200.0, 950.0))
            clock_a.t += dt_s
            clock_b.t += dt_s
            if rng.random() < 0.5:
                exc = rng.choice((None, _timeout, _dns, _server_error, _rate_limited))
                for q in (a, b):
                    if exc is None:
                        q._record_success("snapshot", forget=True, sent=q._clock())
                    else:
                        _scan_fail(q, exc())
            else:
                held_script[:] = [rng.choice((None, _timeout(), _dns(), _server_error()))]
                a.held_snapshot(_symbols(1))
            assert _shared(a) == _shared(b), "a held request moved the shared reader"


# ============================================================ the rate limit
def test_a_rate_limit_answer_was_ignored_by_the_held_read():
    """A 429 from the SCAN: the held read waits (never 0 s), then resumes. A 429 from a HELD request
    waits at once, with nothing else sent."""
    q, api, clock = _on(lambda n, c: None)
    _scan_fail(q, _rate_limited())
    for dt_s in (0.0, 1.0, 29.0, 29.0):                       # 0, 1, 30, 59 s after the 429
        clock.t += dt_s
        assert q.held_hold_reason() is not None, f"the held read ignored a 429 at +{clock.t - 100:.0f}s"
        assert q.held_snapshot(_symbols(1)) == {} and api.times == []
    clock.t += 1.0                                            # +60 s: the wait is over
    assert q.held_hold_reason() is None

    q, api, clock = _on(lambda n, c: _rate_limited() if n == 1 else None)
    assert q.held_snapshot(_symbols(1)) == {} and len(api.times) == 1
    assert q.held_hold_reason() is not None
    assert q.held_snapshot(_symbols(1)) == {} and len(api.times) == 1, "a request went out after a 429"


def test_the_held_read_waited_out_the_15_minute_block():
    """Today a 429 shuts every reader for 900 s and every held position goes unpriced. Now the held
    path resumes after the short wait while the shared pause (the scan, the listing, the stock
    print, the entry read) keeps its 900 s."""
    q, api, clock = _on(lambda n, c: None)
    _scan_fail(q, _rate_limited())
    clock.t += 61.0
    assert q.held_hold_reason() is None
    got = q.held_snapshot(_symbols(1))
    assert len(got) == 1 and len(api.times) == 1, "the held read did not resume after the short wait"
    remaining = q._open_until - clock.t
    assert remaining > 800.0, f"the shared pause was cut to {remaining:.0f}s"
    assert q.breaker_reason() is not None
    # and the old rule, flag OFF: the same 429 holds the held read for the whole 900 s
    q2, _api2, clock2 = _on(lambda n, c: None)
    q2.set_held_keep_trying(False)
    _scan_fail(q2, _rate_limited())
    clock2.t += 61.0
    assert q2.held_hold_reason() is not None and q2.held_snapshot(_symbols(1)) == {}


def test_a_repeated_rate_limit_did_not_back_off():
    """Consecutive 429s with no answer in between wait 60, 120, 300, 900, 900 s, each counted from
    the instant the 429 was recorded. An answer puts the ladder back to 60."""
    q, api, clock = _on(lambda n, c: _rate_limited())
    for rung in (60.0, 120.0, 300.0, 900.0, 900.0):
        sent = len(api.times)
        assert q.held_hold_reason() is None
        q.held_snapshot(_symbols(1))
        assert len(api.times) == sent + 1
        start = clock.t
        assert q.held_hold_reason() is not None
        clock.t = start + rung - 1.0
        assert q.held_hold_reason() is not None, f"the {rung:.0f} s wait ended early"
        assert q.held_snapshot(_symbols(1)) == {} and len(api.times) == sent + 1, "sent inside the wait"
        clock.t = start + rung
        assert q.held_hold_reason() is None, f"the {rung:.0f} s wait did not end at {rung:.0f} s"
    # an answered request starts the ladder again
    api.script = lambda n, c: None
    assert len(q.held_snapshot(_symbols(1))) == 1
    assert q._held_429_streak == 0
    api.script = lambda n, c: _rate_limited()
    start = clock.t
    q.held_snapshot(_symbols(1))
    clock.t = start + 59.0
    assert q.held_hold_reason() is not None
    clock.t = start + 60.0
    assert q.held_hold_reason() is None, "an answer did not reset the ladder to 60 s"


def test_a_rate_limit_wait_was_counted_from_the_send_not_from_the_record():
    """The vendor counts a request when it ARRIVES, and the answer is recorded when it comes back, up
    to 5 s after the send. The 60 s is counted from the record: a request sent at 100 s that took 4 s
    to be refused waits until 164 s, not 160 s."""
    q, _api, clock = _on(lambda n, c: _rate_limited() if n == 1 else None, cost_s=4.0)
    q.held_snapshot(_symbols(1))
    assert clock.t == 104.0
    clock.t = 160.0
    assert q.held_hold_reason() is not None, "the wait was counted from the send"
    clock.t = 163.9
    assert q.held_hold_reason() is not None
    clock.t = 164.0
    assert q.held_hold_reason() is None


def test_a_second_rate_limit_inside_a_wait_climbed_the_ladder():
    """Two requests in flight when the venue said stop both come back 429: ONE event. The second
    answer, recorded inside the first wait, is the same event: it does not climb to 120 s."""
    q, _api, clock = _on(lambda n, c: None)
    _scan_fail(q, _rate_limited(), _rate_limited())
    assert q._held_429_streak == 1
    clock.t += 59.0
    assert q.held_hold_reason() is not None
    clock.t += 1.0
    assert q.held_hold_reason() is None, "the second answer of one event doubled the wait"


def test_an_old_rate_limit_streak_doubled_a_fresh_wait():
    """A 429 at 10:00, the wait over, no held read for hours (a flat book), then a 429 at 14:00: the
    first rung (60 s), not the second."""
    q, _api, clock = _on(lambda n, c: None)
    _scan_fail(q, _rate_limited())
    clock.t += 61.0 + wq.HELD_RATE_LIMIT_FORGET_S + 1.0
    _scan_fail(q, _rate_limited())
    assert q._held_429_streak == 1
    clock.t += 60.0
    assert q.held_hold_reason() is None


def test_the_fourth_rate_limit_in_a_row_was_a_warning(caplog):
    """One WARNING each, ERROR from the 4th in a row (the operator is told)."""
    q, _api, clock = _on(lambda n, c: _rate_limited())
    with caplog.at_level(logging.INFO, logger=LOGGER):
        for _ in range(5):
            q.held_snapshot(_symbols(1))
            clock.t += 1000.0
    levels = [r.levelno for r in _held_lines(caplog)]
    assert levels.count(logging.ERROR) == 2, levels                   # the 4th and the 5th
    assert levels.count(logging.WARNING) == 3, levels                 # the 1st, 2nd and 3rd
    for r in _held_lines(caplog):
        assert consumer_hits(r.getMessage()) == [], (r.getMessage(), consumer_hits(r.getMessage()))


def test_the_scan_sent_through_a_rate_limit_wait():
    """The shared 900 s still applies to everything but the held read: the scan, the listing, the
    stock print and the entry read are all shut after a held 429, and stay shut when the held wait
    is over (Q6)."""
    q, api, clock = _on(lambda n, c: _rate_limited() if n == 1 else None)
    q.held_snapshot(_symbols(1))
    for dt_s in (1.0, 61.0, 400.0):
        clock.t += dt_s
        assert q.snapshot_attempt(_symbols(5)).sent_at is None, "the scan went through a 429"
        assert q.list_contracts("TSLA") is None, "the listing went through a 429"
        assert q.watch_stock_snapshot("TSLA") is None, "the stock print went through a 429"
        assert q.entry_hold_reason() is not None, "the entry read gate was open in a 429 pause"
    assert len(api.times) == 1


def test_a_held_429_did_not_pause_the_scan_stock_print_and_entry_read():
    """A held request's 429 opens the shared 900 s as for any request (the board's rule that a 429
    on a held request is an R4 rollback trigger stands)."""
    q, _api, clock = _on(lambda n, c: _rate_limited())
    q.held_snapshot(_symbols(1))
    assert q.breaker_reason() is not None
    assert q._open_until - clock.t > wq.BREAKER_COOLDOWN_S - 5.0


# ============================================================ refused credentials
@pytest.mark.parametrize("make", [_Unclassified, _Forbidden], ids=["401", "403"])
def test_an_authorisation_error_was_retried_every_5_seconds(make, caplog):
    """Trying every 5 s cannot fix a refused credential and looks like a login attack: the held read
    waits 60 s, says so at ERROR, and the shared reader hears it as for any request."""
    q, api, clock = _on(lambda n, c: make() if n == 1 else None)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        q.held_snapshot(_symbols(1))
    assert len(api.times) == 1
    for dt_s in (5.0, 25.0, 29.0):                              # +5, +30, +59
        clock.t += dt_s
        assert q.held_hold_reason() is not None, f"retried at +{clock.t - 100:.0f}s"
        assert q.held_snapshot(_symbols(1)) == {} and len(api.times) == 1
    clock.t += 1.0                                              # +60
    assert q.held_hold_reason() is None
    assert len(q.held_snapshot(_symbols(1))) == 1
    errors = [r for r in _held_lines(caplog) if r.levelno >= logging.ERROR]
    assert errors and "refused access" in errors[0].getMessage()
    assert "tries again in 60s and every 60s after" in errors[0].getMessage().replace("  ", " ")
    assert q._failures == 1, "the shared reader did not hear the refusal"
    assert all(not consumer_hits(r.getMessage()) for r in errors), [consumer_hits(r.getMessage()) for r in errors]


def test_the_page_words_name_the_refused_access_and_the_wait():
    """The red words say what was refused, which request, when the held path last got an answer, and when the bot
    asks again. They name NO cause (F11, 24 Nov 2026): a 403 used to say "a key, a permission or a block of the
    source address" and a 401 "the credentials ... until the API key is fixed", which the code cannot know (the key
    had answered 43 s before the 401 of 23 Nov). Fix round 1, N7 said "claim no cause"; the text of 401 did claim one."""
    q, _api, _clock = _on(lambda n, c: _Forbidden() if n == 1 else None)
    q.held_snapshot(_symbols(1))
    why = q.held_hold_reason()
    assert why is not None and HELD_REFUSED_WORDS in why and "60s" in why.replace(" ", ""), why
    assert "HTTP 403" in why and "a held read of 1 symbol(s)" in why and "last held answer none in this run" in why, why
    for claim in ("a block", "a permission", "a key", "credentials", "API key", "fixed", "restored"):
        assert claim not in why, (claim, why)
    q, _api, _clock = _on(lambda n, c: _Unclassified() if n == 1 else None)
    q.held_snapshot(_symbols(1))
    why = q.held_hold_reason()
    assert why is not None and HELD_REFUSED_WORDS in why and "HTTP 401" in why, why
    for claim in ("credentials", "API key", "fixed", "restored"):
        assert claim not in why, (claim, why)
    q, _api, _clock = _on(lambda n, c: _rate_limited() if n == 1 else None)
    q.held_snapshot(_symbols(1))
    why = q.held_hold_reason()
    assert why is not None and HELD_RATE_LIMIT_WAIT_WORDS in why, why
    assert "breaker" not in why.lower() and "consecutive" not in why and "not asking again" not in why


def test_an_unclassified_error_was_retried_every_5_seconds():
    """A status that is not a rate limit, a refusal of credentials or a server error (a 417, say) or
    an exception of our own is not a slow host either: 60 s, and the shared reader counts it."""
    class _Odd(Exception):
        http_status = 417

    q, _api, clock = _on(lambda n, c: _Odd() if n == 1 else None)
    q.held_snapshot(_symbols(1))
    clock.t += 5.0
    assert q.held_hold_reason() is not None
    clock.t += 55.0
    assert q.held_hold_reason() is None
    assert q._failures == 1


# ============================================================ the other readers are strict
def test_the_stock_print_went_out_through_a_pause():
    """The watch's stock print is display only and keeps the strict gate: it is not sent while the
    shared reader is open or counting failures, even with the flag ON."""
    from tests.test_the_open_time_breaker import _two_endpoint_reader, _TwoEndpoints

    clock = _Clock(t=100.0)
    venue = _TwoEndpoints(clock)
    q = _two_endpoint_reader(venue, clock)
    q.set_held_keep_trying(True)
    _three_timeouts(q)
    clock.t += 3.0
    assert q.watch_hold_reason() is not None
    assert q.watch_stock_snapshot("TSLA") is None
    assert venue.stock_times == [], "the stock print was sent through a pause"
    assert len(q.watch_snapshot(_symbols(1))) == 1 and len(venue.option_times) == 1


def test_a_held_timeout_shut_the_entry_read_or_the_stock_print():
    """The held path's old pause was read by the entry read and the stock print. With the flag ON a
    run of held timeouts sets none, so they are not shut by it."""
    q, _api, clock = _on(lambda n, c: _timeout())
    for _ in range(5):
        q.held_snapshot(_symbols(1))
        clock.t += 5.0
    assert q.entry_hold_reason() is None and q.watch_hold_reason() is None


# ============================================================ one request in flight
def test_two_held_requests_were_in_flight_at_once():
    """Only one held request is in flight at a time: a second caller (a future worker, the Sell
    lane) that arrives while one is out sends nothing."""
    q, api, _clock = _on(lambda n, c: None)
    gate, release = threading.Event(), threading.Event()
    real = api.get_option_snapshot
    entered: list[int] = []

    def slow(symbols, category):
        entered.append(1)
        gate.set()
        assert release.wait(5.0)
        return real(symbols, category)

    api.get_option_snapshot = slow
    first: dict = {}
    t = threading.Thread(target=lambda: first.setdefault("got", q.held_snapshot(_symbols(1))))
    t.start()
    try:
        assert gate.wait(5.0)
        assert q.held_snapshot(_symbols(1)) == {}, "a second held request was sent while one was in flight"
        assert q.held_snapshot_checked(_symbols(1)).sent == 0
        assert len(entered) == 1
    finally:
        release.set()
        t.join(5.0)
    assert len(first["got"]) == 1 and len(api.times) == 1


# ============================================================ the log
def test_the_held_episode_wrote_a_warning_per_request(caplog):
    """12 reads a minute for a long outage would be 700 lines an hour. One WARNING at the start of
    an episode, one INFO summary a minute, ONE error after 300 s, one INFO when it ends: and no
    line the monitor, the board or the digest reads."""
    q, _api, clock = _on(lambda n, c: _timeout() if n <= 100 else None)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        for _ in range(100):                                     # 500 s of 5 s reads
            q.held_snapshot(_symbols(1))
            clock.t += 5.0
        q.held_snapshot(_symbols(1))                             # the 101st answers
    lines = _held_lines(caplog)
    assert len(lines) <= 14, f"{len(lines)} lines for one episode"
    warnings = [r for r in lines if r.levelno == logging.WARNING]
    errors = [r for r in lines if r.levelno == logging.ERROR]
    assert len(warnings) == 1 and len(errors) == 1, [(r.levelname, r.getMessage()) for r in lines]
    assert lines[-1].getMessage().startswith("webull quotes: held keep-trying: answered again")
    assert not [r for r in caplog.records if "snapshot failed for" in r.getMessage()], \
        "a held timeout was logged as a failed scan request"
    for r in lines:
        assert consumer_hits(r.getMessage()) == [], (r.getMessage(), consumer_hits(r.getMessage()))
        assert not r.getMessage().startswith("held read:")


def test_a_failure_episode_said_nothing_in_the_status_words_when_nothing_failed():
    q, _api, _clock = _on(lambda n, c: None)
    assert q.held_status_words() is None
    q.held_snapshot(_symbols(1))
    assert q.held_status_words() is None


def test_the_status_words_named_the_last_error_and_the_attempts():
    q, _api, clock = _on(lambda n, c: _timeout())
    for _ in range(4):
        q.held_snapshot(_symbols(1))
        clock.t += 5.0
    words = q.held_status_words()
    assert words is not None and "4 attempt" in words and "timeout" in words.lower(), words
    assert consumer_hits(words) == []


# ============================================================ the outcome the retry reads
def test_the_outcome_told_a_failed_request_from_an_empty_answer():
    q, _api, clock = _on(lambda n, c: _timeout() if n == 1 else None)
    bad = q.held_snapshot_checked(_symbols(1))
    assert bad.failed is True and bad.kind == wq.FAILURE_TIMEOUT and bad.sent == 1 and bad.answers == {}
    good = q.held_snapshot_checked(_symbols(1))
    assert good.failed is False and good.sent == 1 and len(good.answers) == 1

    class _Empty(_Api):
        def get_option_snapshot(self, symbols, category):
            self.times.append(self.clock.t)
            return []

    clock = _Clock(t=100.0)
    q = _reader(_Empty(clock, lambda n, c: None), clock)
    q.set_held_keep_trying(True)
    empty = q.held_snapshot_checked(_symbols(1))
    assert empty.failed is False and empty.sent == 1 and empty.answers == {}, "an empty answer was a failure"


def test_the_outcome_sent_nothing_behind_a_wait():
    q, api, _clock = _on(lambda n, c: None)
    _scan_fail(q, _rate_limited())
    out = q.held_snapshot_checked(_symbols(1))
    assert out.sent == 0 and out.failed is False and api.times == []


def test_a_restart_remembered_a_rate_limit_wait():
    """The wait and the episode are in memory only: a new reader (a restart) starts with the held gate open. The shared
    rate ledger still carries the vendor's window (the builder's limiter, not this class); a restart inside a 429 wait
    may send one request into it, the class of risk N11 names (said in the CLAUDE.md entry)."""
    q, _api, _clock = _on(lambda n, c: _rate_limited())
    q.held_snapshot(_symbols(1))
    assert q.held_hold_reason() is not None
    fresh, _api2, _clock2 = _on(lambda n, c: None)
    assert fresh.held_hold_reason() is None and fresh.held_status_words() is None
    assert fresh._held_429_streak == 0 and fresh._held_rate_limit_until is None


# ============================================================ S3: an episode ends after a quiet gap
def test_a_flat_book_made_a_false_error(caplog):
    """Fix round 1, S3. 11:00 ET one held timeout, the lot sells, nothing is held for 3 hours, then a new lot and one more
    timeout at 14:00: the episode of 11:00 is over. It must not write ``no answer for ... 180m`` at ERROR."""
    q, _api, clock = _on(lambda n, c: _timeout())
    with caplog.at_level(logging.INFO, logger=LOGGER):
        q.held_snapshot(_symbols(1))
        clock.t += 3 * 3600.0
        q.held_snapshot(_symbols(1))
    lines = _held_lines(caplog)
    assert not [r for r in lines if r.levelno >= logging.ERROR], [r.getMessage() for r in lines]
    assert [r.levelno for r in lines if "no answer from" in r.getMessage()] == [logging.WARNING, logging.WARNING], \
        "the second failure did not start a new episode"
    ended = [r.getMessage() for r in lines if "ended" in r.getMessage()]
    assert ended and "no held read" in ended[0], ended
    assert q.held_status_words() == "no answer for 0s, 1 attempt(s); last: read timeout"
    for r in lines:
        assert consumer_hits(r.getMessage()) == [], r.getMessage()


def test_the_status_words_outlived_the_episode():
    """The page's words ("no answer for 18s ...") clear when no held read has failed for ``HELD_EPISODE_GAP_S``."""
    assert wq.HELD_EPISODE_GAP_S == 300.0 and "HELD_EPISODE_GAP_S" in wq.__all__
    q, _api, clock = _on(lambda n, c: _timeout())
    q.held_snapshot(_symbols(1))
    clock.t += wq.HELD_EPISODE_GAP_S
    assert q.held_status_words() is not None, "the words cleared inside the gap"
    clock.t += 1.0
    assert q.held_status_words() is None, "the words outlived a quiet gap"


def test_a_failing_episode_did_not_end_while_reads_kept_failing(caplog):
    """The gap is measured from the LAST failure: a read that fails every minute for an hour is one episode, and its
    ERROR at 300 s is still written."""
    q, _api, clock = _on(lambda n, c: _timeout())
    with caplog.at_level(logging.INFO, logger=LOGGER):
        for _ in range(8):
            q.held_snapshot(_symbols(1))
            clock.t += 60.0
    lines = _held_lines(caplog)
    assert [r.levelno for r in lines if "no answer from" in r.getMessage()] == [logging.WARNING]
    assert len([r for r in lines if r.levelno == logging.ERROR]) == 1


# ============================================================ N4: the scan's answer ends a run of 429s
def test_a_scan_answer_did_not_reset_the_rate_limit_streak():
    """Fix round 1, N4. Scan 429, 61 s later the scan is answered, then another scan 429: the held wait is 60 s (the first
    rung), not 120 s. Only an answered OPTION request ends the run: a stock print's answer does not."""
    q, _api, clock = _on(lambda n, c: None)
    _scan_fail(q, _rate_limited())
    clock.t += 61.0
    q._record_success("stock_snapshot", forget=True, sent=q._clock())
    assert q._held_429_streak == 1, "a stock print's answer ended a run of option 429s"
    q._record_success("snapshot", forget=True, sent=q._clock())
    assert q._held_429_streak == 0, "the scan's option answer did not reset the 429 streak"
    _scan_fail(q, _rate_limited())
    clock.t += 59.0
    assert q.held_hold_reason() is not None
    clock.t += 1.0
    assert q.held_hold_reason() is None, "the second 429 waited more than the first rung"


# ============================================================ S1: the reader's boot sentence, in both states
def test_the_reader_boot_line_said_row_19s_rule_while_the_key_was_on(caplog, monkeypatch):
    """Fix round 1, S1. ``from_env`` logs the rule at construction, before the key is applied, so the sentence must be true
    in BOTH states: row 19's rule, and that with ``held_read_keep_trying`` on only a rate-limit wait or a refused-access
    hold skips the read. Called with a known state the words are that state's rule alone."""
    env = {"TBOT_WEBULL_CHAIN": "1", "WEBULL_DATA_APP_KEY": "k" * 12, "WEBULL_DATA_APP_SECRET": "s" * 12}
    for through in (True, False):
        monkeypatch.setattr(wq, "HELD_READ_THROUGH_TIMEOUT_PAUSE", through)
        caplog.clear()
        with caplog.at_level(logging.INFO, logger=LOGGER):
            assert wq.WebullQuotes.from_env(env) is not None
        said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("webull quotes: the in-cycle held read")]
        assert said == ["webull quotes: the in-cycle held read is skipped when " + wq.held_read_pause_words()], said
        line = said[0]
        assert "held_read_keep_trying" in line and "rate-limit wait" in line and "refused-access hold" in line, line
        assert ("timeouts alone did not open it" in line) is through
        assert consumer_hits(line) == [], consumer_hits(line)
    on, off, unknown = wq.held_read_pause_words(True), wq.held_read_pause_words(False), wq.held_read_pause_words()
    assert "rate-limit wait" in on and "refused-access hold" in on and "no longer hold" in on
    assert "the held read's own pause is open" not in on and "timeouts alone" not in on
    assert "held_read_keep_trying" not in off and "the held read's own pause is open" in off
    assert off in unknown and "held_read_keep_trying" in unknown and "401" not in unknown.replace(off, "")


# ============================================================ robustness
def test_the_held_gate_raised_inside_a_cycle(monkeypatch):
    """An unreadable state is a reason to wait, never an exception (a cycle never raises)."""
    q, _api, _clock = _on(lambda n, c: None)

    class _Boom:
        def __enter__(self):
            raise RuntimeError("lock")

        def __exit__(self, *a):
            return False

    q._breaker_lock = _Boom()
    assert q.held_hold_reason() == "the reader's breaker state could not be read"


def test_the_flag_off_gate_is_row_19s_gate():
    """With the flag OFF the three states of row 19 hold: a 429 holds the read, a timeout pause lets
    it through, a connection error holds it."""
    q, _api, clock = _on(lambda n, c: None)
    q.set_held_keep_trying(False)
    _three_timeouts(q)
    clock.t += 2.0
    assert q.held_hold_reason() is None
    q2, _api2, _c2 = _on(lambda n, c: None)
    q2.set_held_keep_trying(False)
    _scan_fail(q2, _timeout(), _timeout(), _dns())
    assert q2.held_hold_reason() is not None
    q3, _api3, _c3 = _on(lambda n, c: None)
    q3.set_held_keep_trying(False)
    _scan_fail(q3, _rate_limited())
    assert q3.held_hold_reason() is not None


def test_a_server_exception_class_matches_the_sdk_shape():
    """The helper's 429 is the SDK's own shape (``http_status`` 429), so the classifier sees it."""
    assert wq.classify_failure(_rate_limited()) == wq.FAILURE_RATE_LIMIT
    assert isinstance(_rate_limited(), ServerException)
