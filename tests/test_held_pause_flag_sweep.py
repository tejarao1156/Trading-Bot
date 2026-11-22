"""Row 19, the property that matters most: a held read through a timeout-only pause leaves R4's
breaker counting exactly as it was.

Two readers get the same scan events (failures and answers, on three endpoints, with the clock
moving). Reader R also gets held requests that ANSWER, TIME OUT or meet a DNS error; reader S gets
none. After every event the shared breaker state of R must equal that of S: failures, deadline,
cut-off, openings, both mark sets, the last failure time, and the flag. That is "the held read never
closes a 429's 900 s, never resets a timeout run R4 counts, and never counts toward the shared
breaker", for any shape of events.

A second sweep adds held 5xx and 429 answers and checks the rules that must hold whatever happens:
no held request is sent while a 429's pause is open; a held request is sent while the breaker is
open only when the flag says the pause is a timeout pause; the flag is True only when no other kind
of failure marks the run; a held 5xx sent THROUGH a pause moves nothing shared (S4 of the review of
22 Nov 2026), while a 429, and a 5xx with the breaker closed, change the shared state as they always
did; and a pause of the held path that a held request sets through a pause never ends after the
shared pause (S2).

Seeded, so a failure is a failure every time. The existing sweep
``test_the_new_breaker_was_never_later_than_the_old_one_for_any_event_shape`` is not edited and must
stay green: this change does not move ``_open_until``.
"""
from __future__ import annotations

import random

import tbot.data.webull_quotes as wq
from tests.test_the_open_time_breaker import (
    _Api,
    _Clock,
    _dns,
    _rate_limited,
    _reader,
    _server_error,
    _symbols,
    _timeout,
)

SOURCES = ("snapshot", "stock_snapshot", "list_contracts")
SCAN_FAILURES = (_timeout, _timeout, _timeout, _timeout, _timeout, _timeout, _dns, _server_error,
                 _rate_limited)


def _pair():
    out = []
    for _ in range(2):
        clock = _Clock(t=100.0)
        box = {"next": None}
        api = _Api(clock, lambda n, c, box=box: box["next"], cost_s=0.0)
        out.append((_reader(api, clock), api, clock, box))
    return out


def _shared(q: wq.WebullQuotes) -> tuple:
    return (q._failures, q._open_until, q._cutoff, dict(q._openings),
            frozenset(q._non_timeout_sources), frozenset(q._connection_sources),
            q._last_failure_at, q._open_transient)


def _events(rng: random.Random, n: int, held_kinds: tuple) -> list:
    events = []
    for _ in range(n):
        roll = rng.random()
        if roll < 0.42:
            events.append(("fail", rng.randrange(len(SCAN_FAILURES)), rng.choice(SOURCES)))
        elif roll < 0.58:
            events.append(("ok", rng.choice(SOURCES), rng.random() < 0.7))
        elif roll < 0.85:
            events.append(("held", rng.choice(held_kinds)))
        else:
            events.append(("tick", rng.choice((0.5, 2.0, 2.0, 12.0, 12.0, 35.0, 80.0, 700.0, 1100.0))))
    return events


def _held_exception(kind: str):
    return {"ok": None, "timeout": _timeout(), "dns": _dns(),
            "429": _rate_limited(), "5xx": _server_error()}[kind]


def test_a_held_read_through_a_pause_changed_what_r4_counts():
    """R sees held answers, timeouts and DNS errors; S sees none; the shared state is equal after
    every event of 300 random runs."""
    rng = random.Random(21)
    sent_through = 0
    for _run in range(300):
        (r, r_api, r_clock, r_box), (s, _s_api, s_clock, _s_box) = _pair()
        for event in _events(rng, 24, ("ok", "timeout", "dns")):
            kind = event[0]
            if kind == "tick":
                r_clock.t += event[1]
                s_clock.t += event[1]
            elif kind == "fail":
                for q, _clock in ((r, r_clock), (s, s_clock)):
                    q._record_failure(SCAN_FAILURES[event[1]](), 1, event[2], sent=q._clock())
            elif kind == "ok":
                for q in (r, s):
                    q._record_success(event[1], forget=event[2], sent=q._clock())
            else:
                before = len(r_api.times)
                r_box["next"] = _held_exception(event[1])
                r.held_snapshot(_symbols(1))
                sent_through += (len(r_api.times) > before and r.breaker_reason() is not None)
            assert _shared(r) == _shared(s), (event, _shared(r), _shared(s))
    assert sent_through > 50, "the sweep never sent a held request through an open pause"


def test_a_held_request_was_sent_into_a_pause_it_may_not_enter():
    """With held 5xx and 429 answers added: (1) no held request is sent while a 429's pause is
    open; (2) a held request sent while the breaker is open means the flag was True; (3) the flag
    is True only when no other kind of failure marks the run; (4) a held answer, timeout or DNS
    error moves nothing shared."""
    rng = random.Random(22)
    through = 0
    for _run in range(300):
        ((q, api, clock, box), _other) = _pair()
        pause_429_until = None
        for event in _events(rng, 24, ("ok", "timeout", "dns", "429", "5xx", "ok", "timeout")):
            kind = event[0]
            if kind == "tick":
                clock.t += event[1]
            elif kind == "fail":
                q._record_failure(SCAN_FAILURES[event[1]](), 1, event[2], sent=q._clock())
                if SCAN_FAILURES[event[1]] is _rate_limited:
                    pause_429_until = clock.t + wq.BREAKER_COOLDOWN_S
            elif kind == "ok":
                q._record_success(event[1], forget=event[2], sent=q._clock())
                pause_429_until = None
            else:
                was_open, flag = q.breaker_reason() is not None, q._open_transient
                before_calls, before_state = len(api.times), _shared(q)
                watch_before = q._watch_open_until
                box["next"] = _held_exception(event[1])
                q.held_snapshot(_symbols(1))
                sent = len(api.times) > before_calls
                if sent:
                    assert pause_429_until is None or clock.t >= pause_429_until, \
                        "a held request was sent inside a 429's 900 s"
                    assert (not was_open) or flag, "a held request entered a pause the flag denied"
                    through += was_open
                if event[1] in ("429", "5xx") and sent:
                    pause_429_until = clock.t + wq.BREAKER_COOLDOWN_S if event[1] == "429" \
                        else pause_429_until
                if event[1] in ("ok", "timeout", "dns") or (event[1] == "5xx" and was_open and sent):
                    assert _shared(q) == before_state, ("a held " + event[1] + " moved the breaker")
                if sent and was_open and event[1] in ("timeout", "dns") \
                        and q._watch_open_until is not None:
                    assert q._watch_open_until <= max(watch_before or 0.0, q._open_until or 0.0,
                                                      clock.t), \
                        "a held pause outlasted the shared pause it was sent through"
            if q._open_transient:
                assert not q._non_timeout_sources and not q._connection_sources, \
                    "the flag was True with another kind of failure in the run"
    assert through > 30
