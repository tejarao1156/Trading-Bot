"""LONG-TERM-ENTRY-READ, fix round of 22 Nov 2026, finding S2 of the review of row 16: a failed ENTRY read must never
block or delay the HELD exit read.

The entry reader was a second ``HeldReader`` over the same ``WebullQuotes.held_snapshot``. A refusal that is not a
timeout (a 5xx, a 401, anything unclassified) set the 60 s watch back-off there, and three timeouts in a row opened the
watch breaker; ``held_hold_reason`` holds for both, and so does the exit read. An entry read happens 15 to 25 s into
cycle N and the exit read at the top of cycle N+1 is 40 to 50 s later, inside the 60 s: the stop and the target of a
held ``long_term`` lot went back to HOLD. HELD-WATCH-ACT exists because a lot could not stop out for 69 cycles in a row.

The entry read now has its own path on the shared reader (``entry_hold_reason``, ``entry_snapshot``): it yields to the
exit read (any open breaker holds it), and its failures are its own, except a rate limit and an error nobody can
classify, which the shared machinery still sees (a 429 means STOP for every reader).
"""
from __future__ import annotations

from dataclasses import dataclass

import pytest

from tbot.data.webull_held_read import HeldReader
from tests.test_the_open_time_breaker import (
    _Api,
    _Clock,
    _connect_timeout,
    _rate_limited,
    _reader,
    _server_error,
    _timeout,
)

HELD_OCC = "TSLA261218P00400000"
ENTRY_OCC = "TSLA261218C00450000"


class Window:
    def remaining(self, now):
        return 100

    def record(self, now):
        return None


@dataclass
class Rig:
    clock: _Clock
    api: _Api
    quotes: object
    entry: HeldReader
    exits: HeldReader


def _rig(script) -> Rig:
    clock = _Clock(t=0.0)
    api = _Api(clock, script)
    quotes = _reader(api, clock)
    common = dict(max_age_s=30.0, wall_clock=clock.wall, clock=clock)
    exits = HeldReader(quotes, Window(), **common)
    entry = HeldReader(quotes, Window(), hold_reason=quotes.entry_hold_reason, snapshot=quotes.entry_snapshot,
                       **common)
    return Rig(clock, api, quotes, entry, exits)


def _state(q):
    """Everything the held path and the shared reader keep, so a test can say it did not move."""
    return (dict(q._watch_failures), q._watch_open_until, q._watch_openings, q._failures, q._open_until, q._cutoff,
            dict(q._openings))


@pytest.mark.parametrize("failure", [_server_error, _timeout, _connect_timeout], ids=["503", "timeout", "connect"])
def test_a_failed_entry_read_blinded_the_next_cycles_exit_read(failure):
    rig = _rig(lambda n, c: failure() if n == 1 else None)
    got = rig.entry([ENTRY_OCC])
    assert got.requests == 1 and got.skipped is None
    rig.clock.t = 45.0                                   # the exit read at the top of the next cycle
    held = rig.exits([HELD_OCC])
    assert held.requests == 1, f"the exit read of the next cycle was held: {held.skipped}"
    assert len(rig.api.times) == 2


def test_three_failed_entry_reads_blinded_the_exit_read():
    """Three entry timeouts in a row used to open the watch breaker (30 s, then 60, 120 ...)."""
    rig = _rig(lambda n, c: _timeout() if n <= 3 else None)
    for at in (0.0, 1.0, 2.0):
        rig.clock.t = at
        assert rig.entry([ENTRY_OCC]).requests == 1
    rig.clock.t = 3.0
    held = rig.exits([HELD_OCC])
    assert held.requests == 1, f"the exit read was held after three failed entry reads: {held.skipped}"


@pytest.mark.parametrize("failure", [_server_error, _timeout, _connect_timeout], ids=["503", "timeout", "connect"])
def test_an_entry_read_failure_wrote_the_held_path_or_the_shared_breaker(failure):
    """A server error, a timeout and a connection error of an ENTRY read are the entry path's own: the watch ladder,
    the watch back-off, the shared failure count, the shared deadline and the cut-off do not move."""
    rig = _rig(lambda n, c: failure())
    before = _state(rig.quotes)
    rig.entry([ENTRY_OCC])
    assert _state(rig.quotes) == before, "an entry read's failure moved the held path or the shared breaker"


def test_an_entry_read_success_forgot_the_held_paths_failures():
    """The held path's own count belongs to the held path: an answered ENTRY read does not close its breaker."""
    rig = _rig(lambda n, c: _timeout() if n <= 2 else None)
    rig.exits([HELD_OCC])
    rig.clock.t = 1.0
    rig.exits([HELD_OCC])
    assert rig.quotes._watch_failures.get("snapshot") == 2
    rig.clock.t = 2.0
    assert rig.entry([ENTRY_OCC]).requests == 1                   # answered
    assert rig.quotes._watch_failures.get("snapshot") == 2, "an entry read's answer reset the held path's count"


def test_a_429_on_the_entry_read_stops_every_reader():
    """The vendor said stop: the shared breaker opens for its full cooldown, and the exit read is held too. This is
    the one failure of an entry read (with an error nobody can classify) that reaches the shared machinery: R4's
    risk, unchanged and stated in the entry."""
    rig = _rig(lambda n, c: _rate_limited() if n == 1 else None)
    rig.entry([ENTRY_OCC])
    assert rig.quotes._breaker_open(), "a 429 on an entry read did not stop the shared reader"
    rig.clock.t = 45.0
    held = rig.exits([HELD_OCC])
    assert held.requests == 0 and held.skipped


def test_the_entry_read_yielded_to_a_held_path_that_is_failing():
    """The other direction: when the held path's own breaker is open (three held timeouts), the entry read sends
    nothing, so it cannot be the request that probes a struggling host ahead of a stop."""
    rig = _rig(lambda n, c: _timeout() if n <= 3 else None)
    for at in (0.0, 1.0, 2.0):
        rig.clock.t = at
        rig.exits([HELD_OCC])
    assert rig.quotes._watch_breaker_open()
    rig.clock.t = 3.0
    got = rig.entry([ENTRY_OCC])
    assert got.requests == 0 and "watch breaker open" in (got.skipped or "")
    assert len(rig.api.times) == 3


def test_the_entry_read_yielded_to_an_open_shared_breaker():
    """Whatever opened the shared breaker, the entry read does not go through it (the held read may, for a pause that
    timeouts alone opened: row 19)."""
    rig = _rig(lambda n, c: _server_error())
    for at in (0.0, 1.0, 2.0):                           # the scan meets three server errors: the breaker opens
        rig.clock.t = at
        rig.quotes._record_failure(_server_error(), 1)
    assert rig.quotes._breaker_open()
    got = rig.entry([ENTRY_OCC])
    assert got.requests == 0 and got.skipped


def test_repeated_entry_failures_stopped_the_entry_read_for_a_minute_and_only_the_entry_read():
    """The entry path's own back-off: three failures in a row and it asks again after 60 s, so a host that is slow only
    for this call does not cost a 5 s block every cycle. The exit read is never held by it."""
    rig = _rig(lambda n, c: _timeout() if n <= 3 else None)
    for at in (0.0, 1.0, 2.0):
        rig.clock.t = at
        assert rig.entry([ENTRY_OCC]).requests == 1
    rig.clock.t = 3.0
    held_back = rig.entry([ENTRY_OCC])
    assert held_back.requests == 0 and "entry read" in (held_back.skipped or ""), held_back.skipped
    assert rig.exits([HELD_OCC]).requests == 1
    rig.clock.t = 2.0 + 61.0
    assert rig.entry([ENTRY_OCC]).requests == 1, "the entry read stayed shut past its minute"


def test_the_entry_reader_without_its_own_calls_read_the_held_path():
    """``HeldReader`` with no ``hold_reason`` and no ``snapshot`` is the exit-side reader it always was."""
    clock = _Clock(t=0.0)
    api = _Api(clock, lambda n, c: None)
    quotes = _reader(api, clock)
    plain = HeldReader(quotes, Window(), max_age_s=30.0, wall_clock=clock.wall, clock=clock)
    assert plain([HELD_OCC]).requests == 1 and len(api.times) == 1


def test_the_entry_read_did_not_go_through_a_pause_that_timeouts_alone_opened():
    """Composition with row 19 (``ll/p21-w3-heldread``): the HELD read may go through a shared pause that a run of
    timeouts alone opened (``HELD_READ_THROUGH_TIMEOUT_PAUSE``). The entry read may not: it adds load to a slow host
    and gains a price, where the held read protects a lot. Skipped on a tree without row 19."""
    import tbot.data.webull_quotes as wq

    if not hasattr(wq, "HELD_READ_THROUGH_TIMEOUT_PAUSE"):
        pytest.skip("row 19 (the held read through a timeout-only pause) is not in this tree")
    rig = _rig(lambda n, c: None)
    for at in (0.0, 1.0, 2.0):                           # three scan timeouts in a row: a timeouts-only pause
        rig.clock.t = at
        rig.quotes._record_failure(_timeout(), 1)
    assert rig.quotes._breaker_open()
    assert rig.exits([HELD_OCC]).requests == 1, "row 19's held read no longer goes through the pause"
    rig.clock.t = 3.0
    got = rig.entry([ENTRY_OCC])
    assert got.requests == 0 and got.skipped, "the entry read went through a shared pause"
