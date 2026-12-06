"""HELD-WATCH-ACT (17 Nov 2026), the reader half: what the engine's in-cycle read may ask of the
venue, and what asking does to the scan's own breaker.

``WebullQuotes.held_snapshot`` is the watch's request behind a different gate. The watch holds while
the shared reader counts failures ("the cycle's own request is the probe"); on 17 Nov 2026 that was
the state of every cycle whose scan had just timed out, which are the cycles that need a price for a
held lot (25 of 68 idle gaps had no watch tick at all). Every test here is named after a way the
read could have been silenced when it was needed, or have asked a host that was saying no.
"""
from __future__ import annotations

import ast
from pathlib import Path

from tbot.data.webull_quotes import BREAKER_COOLDOWN_S, BREAKER_THRESHOLD, WebullQuotes
from tests.test_the_open_time_breaker import (
    _Api,
    _Clock,
    _rate_limited,
    _reader,
    _server_error,
    _symbols,
    _timeout,
)


def _quotes(clock: _Clock, script, *, cost_s: float = 0.0) -> tuple[WebullQuotes, _Api]:
    api = _Api(clock, script, cost_s=cost_s)
    return _reader(api, clock), api


def test_the_exit_read_was_silenced_by_the_scan_s_own_timeouts():
    """Two scan timeouts leave the shared reader counting failures with its breaker still shut.
    The watch is held (the scan's next request is the probe); the exit read is the cycle's own
    request and goes."""
    clock = _Clock(t=0.0)
    q, api = _quotes(clock, lambda n, c: _timeout() if n <= 2 else None, cost_s=2.0)
    assert q.snapshot(_symbols(5)) == {} and q.snapshot(_symbols(5)) == {}
    assert q._failures == 2 and q.breaker_reason() is None
    assert q.watch_hold_reason() is not None, "the watch's own gate no longer holds"
    assert q.watch_snapshot(_symbols(5)) == {} and len(api.times) == 2
    assert q.held_hold_reason() is None
    assert len(q.held_snapshot(_symbols(5))) == 1, "the exit read was silenced by the scan"
    assert len(api.times) == 3


def test_the_exit_read_asked_a_host_whose_breaker_was_open():
    """A breaker with a deadline is a host that is saying no, whatever the failure count says."""
    clock = _Clock(t=50.0)
    q, api = _quotes(clock, lambda n, c: None)
    q._open_until = clock.t + 100.0
    assert q.held_hold_reason() == q.breaker_reason()
    assert q.held_snapshot(_symbols(5)) == {} and api.times == []
    clock.t = 151.0
    assert q.held_hold_reason() is None
    assert len(q.held_snapshot(_symbols(5))) == 1


def test_a_429_on_the_exit_read_was_not_booked_as_the_exit_read_s_own_trouble():
    """The venue refusing is the scan's machinery's to judge: a 429 opens the SHARED breaker for
    its full cooldown, and the scan, the watch and the exit read are then all refused without a
    request (a quarter hour with no option book is the cost the repo already accepted)."""
    clock = _Clock(t=100.0)
    q, api = _quotes(clock, lambda n, c: _rate_limited() if n == 1 else None)
    assert q.held_snapshot(_symbols(5)) == {} and len(api.times) == 1
    t_open = clock.t
    for dt_s in (1.0, 30.0, 300.0, BREAKER_COOLDOWN_S - 1.0):
        clock.t = t_open + dt_s
        assert q.breaker_reason() is not None, f"the shared breaker was shut only {dt_s}s"
        assert q.held_hold_reason() is not None
        assert q.held_snapshot(_symbols(5)) == {} and q.snapshot(_symbols(20)) == {}
    assert len(api.times) == 1, "the venue was dialled while rate limited"
    clock.t = t_open + BREAKER_COOLDOWN_S + 1.0
    assert q.breaker_reason() is None and q.held_hold_reason() is None


def test_the_scan_sent_nothing_behind_a_429_the_exit_read_met():
    """With R4 the scan's workers ask through ``snapshot_attempt``. A 429 met by the exit read opens
    the SHARED breaker, so the scan's next attempt is never sent (and so never counted): the exit
    read cannot be the request that lets the scan re-probe a host that just said stop."""
    clock = _Clock(t=100.0)
    q, api = _quotes(clock, lambda n, c: _rate_limited() if n == 1 else None)
    assert q.held_snapshot(_symbols(5)) == {} and len(api.times) == 1
    clock.t += 60.0
    attempt = q.snapshot_attempt(_symbols(5))
    assert attempt.sent_at is None and attempt.answers == {}, "the scan was sent behind a 429"
    assert len(api.times) == 1
    q.settle_snapshot_attempt(attempt)                      # never sent, so never counted
    assert q.breaker_reason() is not None
    clock.t += BREAKER_COOLDOWN_S
    assert q.snapshot_attempt(_symbols(5)).sent_at is not None


def test_a_timeout_on_the_exit_read_blinded_the_scan_s_reader():
    """Three exit-read timeouts open the watch-path breaker, never the shared one: the scan's own
    reader is untouched and its request still goes."""
    clock = _Clock(t=0.0)
    q, api = _quotes(clock, lambda n, c: _timeout() if n <= BREAKER_THRESHOLD else None,
                     cost_s=2.0)
    for _ in range(BREAKER_THRESHOLD):
        assert q.held_snapshot(_symbols(5)) == {}
        clock.t += 5.0
    assert q.breaker_reason() is None, "the exit read's timeouts opened the scan's breaker"
    assert q._failures == 0, "the exit read's timeouts were counted on the shared failure count"
    assert q.held_hold_reason() is not None, "three timeouts did not stop the exit read itself"
    calls = len(api.times)
    assert q.held_snapshot(_symbols(5)) == {} and len(api.times) == calls
    assert len(q.snapshot(_symbols(5))) == 1


def test_a_503_on_the_exit_read_was_asked_again_inside_a_minute():
    """A refusal that is not a timeout puts the watch path quiet for WATCH_BACKOFF_S, and the exit
    read is on that path: it must not be the request that re-probes a host that just refused."""
    clock = _Clock(t=0.0)
    q, api = _quotes(clock, lambda n, c: _server_error() if n == 1 else None)
    assert q.held_snapshot(_symbols(5)) == {}
    assert q._failures == 1, "the refusal was not counted by the shared machinery"
    clock.t = 5.0
    assert q.held_hold_reason() is not None
    assert q.held_snapshot(_symbols(5)) == {} and len(api.times) == 1


def test_the_exit_read_sent_a_different_request_than_the_watch():
    """Same SDK call, same arguments, same row reader: the two paths share one loop."""
    clock = _Clock(t=0.0)
    calls: list = []

    class Rec(_Api):
        def get_option_snapshot(self, symbols, category):
            calls.append((tuple(symbols), category))
            return super().get_option_snapshot(symbols, category)

    api = Rec(clock, lambda n, c: None)
    q = _reader(api, clock)
    watch = q.watch_snapshot(_symbols(3))
    held = q.held_snapshot(_symbols(3))
    assert calls[0] == calls[1] and watch.keys() == held.keys()


def test_the_watch_was_gated_differently_after_the_exit_read_existed():
    """The refactor behind both paths changed nothing for the watch: it still holds while the
    shared reader counts a failure."""
    clock = _Clock(t=0.0)
    q, api = _quotes(clock, lambda n, c: None)
    q._failures = 1
    assert q.watch_hold_reason() is not None
    assert q.watch_snapshot(_symbols(5)) == {} and api.times == []


def test_the_exit_read_defined_a_way_to_place_an_order():
    """Nothing the exit read added to the reader is, or can reach, an order."""
    import tbot.data.webull_quotes as module

    names = {n.name for n in ast.walk(ast.parse(Path(module.__file__).read_text()))
             if isinstance(n, ast.FunctionDef)}
    assert {"held_snapshot", "held_hold_reason"} <= names
    assert not names & {"submit", "place", "place_order", "cancel", "cancel_order", "preview"}
