"""Group O-B, round 3: the new breaker is never darker than the OLD rule, for any shape.

Round 2 compared the new reader with the pre-O-B flat 900 s rule only for CONTINUOUS
timeout outages on exact 60 s cycles with a fixed 2 s timeout. An independent
stronger-model review (Opus, Fri 2 Oct 2026) then found three other shapes in
which the new reader shipped its first book LATER than the old rule, by up to
900 s. Nothing in the suite compared them, so nothing failed.

THE ONE CAUSE, AND THE RULE THAT CLOSES IT (per breaker: the shared quotes breaker,
and the bars breaker separately). "Never later than the old rule" needs the
cut-off to follow what the OLD rule saw, which is nothing between its opening and
its deadline:

* the first opening of a run sets a cut-off D = that opening + 900 s, the instant
  the old rule would have let its probe through;
* no opening except a 429 may keep the breaker shut past D;
* only a request SENT at or after D may move D (a failure: to that failure + 900 s)
  or end it (an answer); requests SENT before D change nothing about D, whether
  they answer, time out or get a 5xx, and whenever they fail or answer (the
  reader's own record time is not the send time);
* a 429 at any moment holds exactly now + 900 s.

The three shapes, each a regression test below: FLAPPING (a timeout outage with one
answering second inside), the STRADDLE (a request sent just before D that fails just
after it), and a 5xx or connection reset on a LADDER PROBE.

The reference model of the old rule below is a dozen lines inside this file; the old
reader is not imported. Fake venue, fake clock: no network, no sleeping.
"""
from __future__ import annotations

import logging
import random

import pytest

from tbot.data.webull_quotes import BREAKER_COOLDOWN_S, BREAKER_THRESHOLD
from tests.test_the_open_time_breaker import (
    _CLOSE,
    _RECORDED,
    LIVE_ROW,
    ServerException,
    _Clock,
    _dns,
    _rate_limited,
    _reader,
    _server_error,
    _symbols,
    _timeout,
)

CYCLE_S = 60.0


def _unauthorized() -> Exception:
    return ServerException("UNAUTHORIZED", "", 401)


_EXC = {"timeout": _timeout, "503": _server_error, "reset": _dns,
        "429": _rate_limited, "401": _unauthorized, "rt": RuntimeError}


@pytest.fixture(autouse=True)
def _quiet_the_reader_log():
    log = logging.getLogger("tbot.data.webull_quotes")
    before = log.level
    log.setLevel(logging.CRITICAL)
    yield
    log.setLevel(before)


class _Venue:
    """What the venue does to a request SENT at ``t``: ``segments`` is a list of
    ``(end, kind)`` and the venue answers after the last one. ``scope`` is the
    endpoints that obey the timeline: ``host`` (stock, option, listing), ``option``
    alone, or ``bars`` alone. A timeout costs ``timeout_s`` of the fake clock, or a
    duration in ``(low, high)`` derived from the send time when ``timeout_s`` is a
    pair, or 2 to 5 s when it is None.
    The same input gives the same output for the new reader and the old model."""

    def __init__(self, clock: _Clock, segments, scope: str = "host",
                 timeout_s: float | tuple[float, float] | None = 3.0,
                 answers=(), err_cost: float = 0.3) -> None:
        self.clock, self.segments, self.scope = clock, segments, scope
        self.timeout_s = timeout_s
        self.answers = tuple(answers)    # (endpoint, start, end): answers regardless
        self.err_cost = err_cost         # what a 5xx, reset or 429 costs the clock
        self.sent: list[tuple[str, float, str]] = []     # (endpoint, sent, kind)

    def kind_at(self, endpoint: str, t: float) -> str:
        if any(e == endpoint and a <= t < b for e, a, b in self.answers):
            return "ok"
        if self.scope == "host" and endpoint == "bars":
            return "ok"
        if self.scope == "option" and endpoint != "option":
            return "ok"
        if self.scope == "bars" and endpoint != "bars":
            return "ok"
        for end, kind in self.segments:
            if t < end:
                return kind
        return "ok"

    def request(self, endpoint: str) -> str:
        t = self.clock.t
        kind = self.kind_at(endpoint, t)
        self.sent.append((endpoint, t, kind))
        if kind == "timeout":
            lo, hi = (self.timeout_s if isinstance(self.timeout_s, tuple)
                      else (2.0, 5.0) if self.timeout_s is None
                      else (self.timeout_s, self.timeout_s))
            self.clock.t += lo + (hi - lo) * random.Random(f"{endpoint}:{t:.3f}").random()
        elif kind != "ok":
            self.clock.t += self.err_cost
        else:
            self.clock.t += 0.2
        return kind

    def _go(self, endpoint: str) -> None:
        kind = self.request(endpoint)
        if kind != "ok":
            raise _EXC[kind]()

    def get_option_snapshot(self, symbols, category):
        self._go("option")
        return [dict(LIVE_ROW, symbol=s) for s in symbols[:1]]

    def get_snapshot(self, symbols, category, **kw):
        self._go("stock")
        return [{"symbol": "TSLA", "price": "350.00", "bid": "349.95",
                 "ask": "350.05"}]

    def list_option_contracts(self, **kw):
        self._go("listing")
        return {"instruments": []}

    def get_batch_history_bar(self, *args, **kwargs):
        self._go("bars")
        return _RECORDED


class _OldRule:
    """The pre-O-B flat rule in a dozen lines: three consecutive failures of ANY
    endpoint, or one 429, shut ONE shared breaker for 900 s from the moment the
    failure was recorded; a failed request after the cooldown re-opens it at once;
    any answer closes it. (For bars: the same, separately.)"""

    def __init__(self, clock: _Clock, venue: _Venue) -> None:
        self.clock, self.venue = clock, venue
        self.failures = {"chain": 0, "bars": 0}
        self.until: dict[str, float | None] = {"chain": None, "bars": None}

    def shut(self, which: str) -> bool:
        until = self.until[which]
        return until is not None and self.clock.t < until

    def call(self, endpoint: str):
        which = "bars" if endpoint == "bars" else "chain"
        if self.shut(which):
            return None
        kind = self.venue.request(endpoint)
        if kind == "ok":
            self.failures[which], self.until[which] = 0, None
        else:
            self.failures[which] += 1
            if kind == "429" or self.failures[which] >= BREAKER_THRESHOLD:
                self.until[which] = self.clock.t + BREAKER_COOLDOWN_S
        return kind == "ok"


class _Cycle:
    """One cycle of the chain in its real call order -- a stock print, the listing
    refresh when it is due, then up to three option batches, one request each,
    stopping when the breaker is shut -- or one bars request. Run against the
    REAL reader or the old model, on the same fake venue."""

    def __init__(self, scope: str, segments, *, old: bool,
                 timeout_s: float | tuple[float, float] | None = 3.0) -> None:
        self.scope = scope
        self.clock = _Clock()
        self.venue = _Venue(self.clock, segments, scope, timeout_s)
        self.old = old
        self.rule = _OldRule(self.clock, self.venue) if old else None
        self.q = None if old else _reader(self.venue, self.clock)
        self.hold_checks = 0

    # ------------------------------------------------------------- the calls
    def _stock(self):
        if self.old:
            return self.rule.call("stock")
        return self.q.stock_snapshot("TSLA") is not None

    def _listing(self):
        if self.old:
            return self.rule.call("listing")
        return self.q.list_contracts("TSLA") is not None

    def _option(self, i: int):
        if self.old:
            return self.rule.call("option")
        got = self.q.snapshot(_symbols(60)[20 * i:20 * i + 20])
        return bool(got)

    def _shut(self) -> bool:
        if self.old:
            return self.rule.shut("chain")
        return self.q.breaker_reason() is not None

    def _bars(self):
        if self.old:
            return self.rule.call("bars")
        return self.q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is not None

    def run(self, offset: float, with_listing: bool) -> bool:
        """One cycle starting ``offset`` s into the minute; True if it delivered
        (a stock print AND at least one option batch for the chain; the bars
        request for the bars)."""
        if self.scope == "bars":
            return bool(self._bars())
        stock = self._stock()
        if with_listing:
            self._listing()
        answered = 0
        for i in range(3):
            if self._shut():
                break
            answered += bool(self._option(i))
        return bool(stock) and answered > 0

    def deliveries(self, offsets, listings, cycles: int) -> list[bool]:
        """Whether each of ``cycles`` one-minute cycles delivered."""
        out = []
        for k in range(cycles):
            off = offsets(k) if callable(offsets) else offsets
            self.clock.t = max(self.clock.t, CYCLE_S * k + off)
            out.append(self.run(off, listings(k) if callable(listings)
                                else bool(listings)))
        return out


def _marks(delivered: list[bool]) -> tuple[int | None, int]:
    """(the first cycle that delivered, the cycle from which EVERY later one did)."""
    first = next((i for i, d in enumerate(delivered) if d), None)
    return first, 1 + max((i for i, d in enumerate(delivered) if not d), default=-1)


def _cycles_for(segments) -> int:
    """Enough cycles for the old rule's last 900 s to run out, and some to spare."""
    return int((segments[-1][0] + 1300.0) / CYCLE_S) + 5


def _compare(scope, segments, *, offsets=0.0, listings=False, timeout_s=3.0):
    """The new reader and the old model on identical input; returns both lists."""
    n = _cycles_for(segments)
    old = _Cycle(scope, segments, old=True, timeout_s=timeout_s).deliveries(
        offsets, listings, n)
    new = _Cycle(scope, segments, old=False, timeout_s=timeout_s).deliveries(
        offsets, listings, n)
    return old, new


def _assert_never_later(scope, old: list[bool], new: list[bool], label="") -> None:
    """Three claims, from weakest to strongest. The new reader's FIRST delivery is
    never later than the old rule's; the cycle from which it delivers EVERY time is
    never later (this is the one a flap breaks: an early answer is a gain, the dark
    stretch after it is the cost); and in no cycle where the old rule delivered did
    the new reader fail to."""
    (fo, so), (fn, sn) = _marks(old), _marks(new)
    assert fo is not None, "the reference model never recovered: bad input"
    assert fn is not None and fn <= fo, (
        f"{label}{scope}: first delivery in cycle {fn} against the old rule's "
        f"{fo}")
    assert sn <= so, (
        f"{label}{scope}: delivering for good only from cycle {sn} against the old "
        f"rule's {so}: {(sn - so) * CYCLE_S:.0f} s dark LONGER")
    behind = [k for k, (o, n) in enumerate(zip(old, new, strict=True)) if o and not n]
    assert not behind, f"{label}{scope}: dark in cycles {behind[:5]} where the old rule delivered"


# ======================================================== the three shapes, named
@pytest.mark.parametrize(("scope", "answer_at", "outage_ends"),
                         [("host", 60.0, 900.0), ("option", 60.0, 900.0),
                          ("bars", 180.0, 1050.0)])
def test_a_flapping_outage_with_one_answering_second_was_dark_longer_than_the_old_rule(
        scope, answer_at, outage_ends):
    """The reviewer's most plausible shape: every request times out (2 s) from
    09:30:00 to 09:45:00 except for ONE second at 09:31:00; afterwards the venue
    answers. The old rule never saw that answer (its breaker was shut) and shipped
    at 09:46:00. The new reader took the answer as the end of the run, started a new
    run with a later deadline, and shipped for good at 09:48:00 (the bars reader,
    with one request a cycle, needs its own input: an answer at 180 s and an outage
    to 1,050 s, old 18 cycles, defect 22)."""
    segments = [(answer_at, "timeout"), (answer_at + 1.0, "ok"),
                (outage_ends, "timeout")]
    old, new = _compare(scope, segments, timeout_s=2.0)
    _assert_never_later(scope, old, new)


@pytest.mark.parametrize("scope", ["host", "option", "bars"])
def test_a_flap_anywhere_in_the_outage_was_dark_longer_than_the_old_rule(scope):
    """Swept: one answering second at 30..780 s into the outage, the outage ending
    at 900..1,650 s, 2 s and 3 s timeouts. With the defect reinstated 85 of the 870
    chain inputs and 44 of the 870 bars inputs of the full sweep were later than the
    old rule, by up to 780 s and 540 s."""
    cases = 0
    for answer_at in range(30, 900, 150):
        for outage_ends in range(900, 1800, 150):
            for timeout_s in (2.0, 3.0):
                segments = [(float(answer_at), "timeout"), (answer_at + 1.0, "ok"),
                            (float(outage_ends), "timeout")]
                old, new = _compare(scope, segments, timeout_s=timeout_s)
                _assert_never_later(
                    scope, old, new,
                    f"answer at {answer_at}, outage to {outage_ends}, "
                    f"{timeout_s} s timeouts: ")
                cases += 1
    assert cases == 72


@pytest.mark.parametrize("kind", ["503", "reset"])
@pytest.mark.parametrize("scope", ["host", "option", "bars"])
def test_a_5xx_or_reset_on_a_ladder_probe_took_a_full_cooldown_past_the_old_rules_probe(
        scope, kind):
    """Timeouts from 09:30:00, then the venue answers 503 (or resets the
    connection) for two minutes and is healthy afterwards. The old rule never sent
    the probe that drew the 503: it shipped at 09:46:00. The new reader gave that
    failure a fresh 900 s from its own moment and shipped at 09:58:00. Swept over
    when the timeouts end, so a probe lands inside the error window whatever the
    ladder did."""
    for ends in range(30, 1200, 30):
        segments = [(float(ends), "timeout"), (ends + 120.0, kind)]
        old, new = _compare(scope, segments)
        _assert_never_later(scope, old, new, f"timeouts until {ends}: ")


def _script_the_cutoff_at_909(venue_answers, scope="host"):
    clock = _Clock()
    venue = _Venue(clock, [(921.0, "timeout")], scope, 3.0, answers=venue_answers)
    return clock, venue, _reader(venue, clock)


def test_a_listing_request_sent_before_the_cutoff_that_failed_after_it_shut_the_chain_past_the_old_rules_probe():
    """The straddle. Three 3 s timeouts at 0, 3 and 6 s open the breaker at 9 s: the
    old rule's deadline is 909 s. The listing's own ladder climbs to 240 s while the
    breaker is shut and reopens, the stock print answers at 510 s (the breaker
    closes; the cut-off survives), and then a listing request SENT at 907 s times
    out at 910 s, one second after the cut-off. The old rule never sent it, so its
    failure re-arms nothing: judged on when it was RECORDED it moved the cut-off to
    1810 s and kept the chain shut until 1390 s, a 430 s lateness against the old
    rule's 960 s."""
    clock, venue, q = _script_the_cutoff_at_909([("stock", 510.0, 511.0)])
    for t, call in ((0.0, lambda: q.stock_snapshot("TSLA")),
                    (3.0, lambda: q.snapshot(_symbols(1))),
                    (6.0, lambda: q.snapshot(_symbols(1)))):
        clock.t = t
        call()
    assert q.breaker_reason() is not None
    for t in (40.0, 75.0, 140.0, 265.0):            # the listing's ladder
        clock.t = t
        assert q.list_contracts("TSLA") is None
    clock.t = 510.0
    assert q.stock_snapshot("TSLA") is not None
    assert q.breaker_reason() is None
    for t, call in ((901.0, lambda: q.snapshot(_symbols(1))),
                    (904.0, lambda: q.snapshot(_symbols(1))),
                    (907.0, lambda: q.list_contracts("TSLA"))):
        clock.t = t
        call()
    assert venue.sent[-1] == ("listing", 907.0, "timeout")
    assert clock.t == 910.0
    sent_so_far = len(venue.sent)
    assert q.snapshot(_symbols(1)) == {} and len(venue.sent) == sent_so_far, (
        "the cycle went on asking after a failure the old rule could not have drawn")
    clock.t = 940.0
    assert q.breaker_reason() is None, (
        "a request the old rule could not have sent kept the chain shut for more "
        "than one base step past the cut-off")
    clock.t = 960.0
    assert q.stock_snapshot("TSLA") is not None, (
        "the chain was dark at 960 s, when the old rule's own probe answers")


def test_a_bars_request_sent_before_the_cutoff_that_failed_after_it_shut_the_bars_past_the_old_rules_probe():
    """The same straddle on the bars breaker: its cut-off is 909 s. The ladder runs
    30, 60, 120, 240 s (probes at 40, 110 and 240 s), and then a probe SENT at
    906.5 s, 2.5 s before the cut-off, times out at 909.5 s, after it. Its wait is
    480 s; judged on when it was recorded, that failure moved the cut-off to
    1809.5 s and shut the bars until 1389.5 s, so the 960 s probe the old rule
    makes was never sent."""
    clock, venue, q = _script_the_cutoff_at_909([], "bars")
    for t in (0.0, 3.0, 6.0, 40.0, 110.0, 240.0):
        clock.t = t
        assert q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is None
    assert q.bar_breaker_reason() is not None
    clock.t = 906.5                                  # the ladder expired at 483 s
    assert q.bar_breaker_reason() is None
    assert q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is None
    assert venue.sent[-1] == ("bars", 906.5, "timeout")
    assert clock.t == 909.5
    sent_so_far = len(venue.sent)
    assert q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is None
    assert len(venue.sent) == sent_so_far, (
        "the cycle went on asking after a failure the old rule could not have drawn")
    clock.t = 940.0
    assert q.bar_breaker_reason() is None, (
        "a bars request the old rule could not have sent kept the bars shut for "
        "more than one base step past the cut-off")
    clock.t = 960.0
    assert q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is not None


@pytest.mark.parametrize(("scope", "seed"), [("option", 5593), ("option", 7217),
                                             ("option", 3840)])
def test_a_slow_request_that_crossed_the_cutoff_without_opening_the_breaker_let_the_cycle_rearm_late(
        scope, seed):
    """Found by the property test at 30,000 shapes, after the straddle rule was in:
    the stock print answers every cycle and so resets the failure count, so a slow
    option request sent before the cut-off and recorded after it is only the SECOND
    failure and opens nothing. The cycle's third option request, sent just after the
    cut-off, then failed and re-armed the cut-off a whole cycle later than the old
    rule's own probe would have; the chain was dark 900 s longer (seed 5593: first
    delivering for good in cycle 47 against the old rule's 32). A straddling
    failure holds the breaker one base step whether or not it opened it."""
    segments, offsets, listings = _random_shape(seed, allow_429=False)
    old, new = _compare(scope, segments, offsets=offsets, listings=listings,
                        timeout_s=None)
    _assert_never_later(scope, old, new, f"seed {seed}: ")


def test_a_slow_bars_request_that_crossed_the_cutoff_without_opening_the_breaker_let_the_next_one_go():
    """The bars breaker, same shape: an answer at 490 s reset the count, so the
    request sent at 906.5 s and recorded at 909.5 s (cut-off 909 s) is only the first
    failure and opens nothing. The request that follows it at once is not one the old
    rule would have sent."""
    clock, venue, q = _script_the_cutoff_at_909([("bars", 490.0, 491.0)], "bars")
    for t in (0.0, 3.0, 6.0, 40.0, 110.0, 240.0):
        clock.t = t
        assert q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is None
    clock.t = 490.0
    assert q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is not None
    clock.t = 906.5
    assert q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is None
    assert clock.t == 909.5
    sent_so_far = len(venue.sent)
    assert q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is None
    assert len(venue.sent) == sent_so_far, (
        "the bars reader asked again at once after a failure the old rule could "
        "not have drawn")
    clock.t = 940.0
    assert q.bar_breaker_reason() is None


@pytest.mark.parametrize(("name", "sends", "follow_up_goes"), [
    ("opening recorded exactly at the cut-off", (900.0, 903.0, 906.0), False),
    ("sub-threshold failure recorded exactly at the cut-off", (906.0,), False),
    ("failure sent exactly at the cut-off", (909.0,), True),
])
def test_the_cutoff_boundary_was_off_by_one_in_a_straddle(name, sends, follow_up_goes):
    """The boundaries, with exact fake times. The cut-off is 909.0 s (three 3 s
    timeouts at 0, 3 and 6 s). A stock answer at 40 s closes the breaker and resets
    the failure count; the cut-off survives it. Then: (1) three failures, the third
    SENT at 906.0 and recorded at 909.0 EXACTLY, open the breaker; (2) one failure
    sent at 906.0 and recorded at 909.0 opens nothing; (3) one failure SENT at 909.0,
    the cut-off itself, is the old rule's own probe. A request sent before the
    cut-off and recorded at it is a straddle (the follow-up is held); a request sent
    at the cut-off is not (the follow-up goes)."""
    clock, venue, q = _script_the_cutoff_at_909([("stock", 40.0, 41.0)])
    for t, call in ((0.0, lambda: q.stock_snapshot("TSLA")),
                    (3.0, lambda: q.snapshot(_symbols(1))),
                    (6.0, lambda: q.snapshot(_symbols(1)))):
        clock.t = t
        call()
    clock.t = 40.0
    assert q.stock_snapshot("TSLA") is not None
    for t in sends:
        clock.t = t
        q.snapshot(_symbols(1))
    # the last failure was recorded exactly at 909 s, or 3 s after being sent at it
    assert clock.t == sends[-1] + 3.0
    sent_so_far = len(venue.sent)
    q.snapshot(_symbols(1))
    assert (len(venue.sent) == sent_so_far + 1) == follow_up_goes, name


@pytest.mark.parametrize("answer_at", [910.0, 902.5])
@pytest.mark.parametrize("scope", ["host", "bars"])
def test_an_answer_that_ended_the_run_left_a_stale_cutoff_that_cut_the_next_opening_short(
        scope, answer_at):
    """Three 503s at 0, 1 and 2 s (0.5 s each) open the breaker: the cut-off is
    902.5 s. A probe SENT at or after it is answered (at 910.0 s, and at exactly
    902.5 s, the instant the old rule's breaker lets it through), which ends the run:
    the cut-off is cleared. Then 503s at 1,000, 1,060 and 1,120 s open the breaker
    afresh, and a fresh run holds the full 900 s from the third, exactly as the old
    rule does. With the answer NOT clearing the cut-off, the first of those 503s
    re-armed a stale one and the opening was cut 120 s short."""
    endpoint = "bars" if scope == "bars" else "option"
    clock = _Clock()
    venue = _Venue(clock, [(1e9, "503")], scope, 3.0,
                   answers=[(endpoint, answer_at, answer_at + 0.25)], err_cost=0.5)
    q = _reader(venue, clock)

    def ask():
        if scope == "bars":
            return q.stock_bars_fetch("TSLA", 10, now=_CLOSE)
        return q.snapshot(_symbols(1))

    def reason():
        return q.bar_breaker_reason() if scope == "bars" else q.breaker_reason()

    for t in (0.0, 1.0, 2.0):
        clock.t = t
        ask()
    assert reason() is not None
    clock.t = answer_at
    assert ask(), "the probe was not answered"
    assert reason() is None
    for t in (1000.0, 1060.0, 1120.0):
        clock.t = t
        ask()
    opened = clock.t
    assert opened == 1120.5
    assert reason() is not None
    clock.t = opened + 899.0
    assert reason() is not None, "the opening was cut short by a stale cut-off"
    clock.t = opened + 900.0
    assert reason() is None, "the opening was held past the old rule's 900 s"



def test_a_request_sent_at_the_cutoff_that_failed_moved_it_to_a_fresh_nine_hundred_seconds():
    """The other half of the rule: a request SENT at or after the cut-off is one the
    old rule would have sent, so its failure re-arms the cut-off to failure + 900 s
    (the old rule's own re-arm) and the breaker keeps its ordinary cooldown, never
    longer than the old flat 900 s."""
    clock, _venue, q = _script_the_cutoff_at_909([])
    for t, call in ((0.0, lambda: q.stock_snapshot("TSLA")),
                    (3.0, lambda: q.snapshot(_symbols(1))),
                    (6.0, lambda: q.snapshot(_symbols(1)))):
        clock.t = t
        call()
    clock.t = 909.0                                  # the old rule's probe moment
    assert q.stock_snapshot("TSLA") is None          # sent at 909, fails at 912
    assert q.breaker_reason() is not None, (
        "a failure sent after the cut-off left the breaker open: capped at a "
        "cut-off that was already in the past")
    # the cut-off is now 1812 s: nothing sent from here on may keep it shut longer
    clock.t = 912.0 + 900.0
    assert q.breaker_reason() is None


# ====================================================== the property, all shapes
def _random_segments(rng: random.Random, *, allow_429: bool) -> list[tuple[float, str]]:
    """A random timeline: an outage of timeouts, 5xx and resets with answers
    between, each stretch 3 to 900 s. Ends healthy."""
    kinds = ["timeout"] * 4 + ["503", "reset", "ok", "ok"]
    if allow_429:
        kinds += ["429"] * 2
    out, t = [], 0.0
    first = rng.choice(["timeout", "timeout", "503", "reset"])
    t += rng.uniform(10.0, 600.0)
    out.append((t, first))
    for _ in range(rng.randint(1, 6)):
        kind = rng.choice(kinds)
        t += rng.choice([rng.uniform(1.0, 5.0), rng.uniform(5.0, 120.0),
                         rng.uniform(120.0, 900.0)])
        out.append((t, kind))
    return out


def _random_shape(seed: int, *, allow_429: bool):
    rng = random.Random(seed)
    segments = _random_segments(rng, allow_429=allow_429)
    offs = [rng.uniform(0.0, 12.0) for _ in range(400)]
    lists = [rng.random() < 0.25 for _ in range(400)]
    return segments, (lambda k: offs[k]), (lambda k: lists[k])


def test_the_new_breaker_was_never_later_than_the_old_one_for_any_event_shape():
    """Drive the new reader and the embedded old rule through the same seeded random
    event sequences -- per-request outcomes in {answer, timeout, 5xx, connection
    reset} over stretches of 3 to 900 s, 2 to 5 s timeouts, the chain fetched 0 to
    12 s into each cycle, a listing refresh in a quarter of them, so requests
    straddle the cut-off -- for the whole host, the option endpoint alone and the
    bars breaker. The new reader's first delivered cycle is NEVER later than the
    old rule's. (Continuous outages, the shape the round-2 sweep covered, are the
    special case of one stretch.)"""
    worse, earlier, cases = [], 0, 0
    for scope in ("host", "option", "bars"):
        for seed in range(250):
            segments, offsets, listings = _random_shape(seed, allow_429=False)
            old, new = _compare(scope, segments, offsets=offsets,
                                listings=listings, timeout_s=None)
            cases += 1
            try:
                _assert_never_later(scope, old, new, f"seed {seed}: ")
            except AssertionError as exc:
                worse.append(str(exc))
            earlier += sum(1 for o, n in zip(old, new, strict=True) if n and not o)
    assert not worse, (f"{len(worse)} of {cases} event shapes were dark LONGER than "
                       f"the old rule; first: {worse[:3]}")
    assert earlier > cases, "the sweep never showed the O-B gain: it proves nothing"


def _harsh_shape(seed: int):
    """A harsher cycle than the one above: the chain fetched 0 to 25 s into the
    minute, a listing refresh in half the cycles, more and shorter stretches of
    errors, answers between them. Meant to be run with 1 to 8 s timeouts."""
    rng = random.Random(seed)
    kinds = ["timeout"] * 3 + ["503", "reset", "ok", "ok", "ok"]
    out, t = [], rng.uniform(5.0, 400.0)
    out.append((t, rng.choice(["timeout", "503", "reset"])))
    for _ in range(rng.randint(2, 10)):
        t += rng.choice([rng.uniform(0.5, 4.0), rng.uniform(4.0, 60.0),
                         rng.uniform(60.0, 600.0)])
        out.append((t, rng.choice(kinds)))
    offs = [rng.uniform(0.0, 25.0) for _ in range(500)]
    lists = [rng.random() < 0.5 for _ in range(500)]
    return out, (lambda k: offs[k]), (lambda k: lists[k])


@pytest.mark.parametrize(("scope", "seed"), [("host", 3908), ("option", 14122)])
def test_the_straddle_hold_was_longer_than_the_rest_of_the_cycle(scope, seed):
    """Found by the harsher sweep (36,000 shapes, 3 failed) after the straddle hold
    was the 30 s base step: a chain stage that ran 11 s long ended in a straddling
    failure, and 30 s from there is past the next cycle's start, so the probe the old
    rule makes was never sent and the chain was dark one cycle longer (host seed
    3908: delivering for good from cycle 17 against the old rule's 16)."""
    segments, offsets, listings = _harsh_shape(seed)
    old, new = _compare(scope, segments, offsets=offsets, listings=listings,
                        timeout_s=(1.0, 8.0))
    _assert_never_later(scope, old, new, f"harsh seed {seed}: ")


def test_the_new_breaker_was_never_later_than_the_old_one_under_a_harsher_cycle():
    """The same property under the harsher generator (long chain stages, many
    listing refreshes, 1 to 8 s timeouts): 200 shapes of the 36,000 swept offline
    for each scope."""
    for scope in ("host", "option", "bars"):
        for seed in range(200):
            segments, offsets, listings = _harsh_shape(seed)
            old, new = _compare(scope, segments, offsets=offsets,
                                listings=listings, timeout_s=(1.0, 8.0))
            _assert_never_later(scope, old, new, f"harsh seed {seed}: ")


def test_the_straddle_hold_covers_the_chain_budget_and_ends_inside_the_cycle():
    """The hold has to outlast the rest of a chain stage -- the builder checks its
    9 s budget BEFORE each request, and one request may still be in flight for the
    read timeout -- and end before the next 60 s cycle asks."""
    from tbot.data.webull_chain import BUDGET_S
    from tbot.data.webull_quotes import READ_TIMEOUT_S, STRADDLE_HOLD_S
    assert STRADDLE_HOLD_S >= BUDGET_S + READ_TIMEOUT_S
    assert STRADDLE_HOLD_S < CYCLE_S / 2


def test_a_429_in_any_event_shape_held_exactly_nine_hundred_seconds_on_both_breakers():
    """Random sequences that DO contain a 429 (anywhere: on a first request, on a
    ladder probe, after a flap): from the moment a 429 is recorded the breaker that
    saw it -- the shared one for the chain endpoints, the bars one for bars -- gets
    NO request for 900 s, and the first cycle after those 900 s asks again (a hold
    cut short, or stretched past 900 s, would show here). The 429 cost 0.3 s."""
    checked = 0
    for scope in ("host", "option", "bars"):
        for seed in range(200):
            segments, offsets, listings = _random_shape(1000 + seed, allow_429=True)
            c = _Cycle(scope, segments, old=False, timeout_s=None)
            c.deliveries(offsets, listings, 100)
            sent = c.venue.sent
            end = c.clock.t
            for ep, s, kind in sent:
                if kind != "429":
                    continue
                hit = s + 0.3
                same = [(e, t) for e, t, _ in sent if (e == "bars") == (ep == "bars")]
                early = [t for _, t in same if hit < t < hit + BREAKER_COOLDOWN_S]
                assert not early, (f"{scope} seed {seed}: a 429 at {hit:.1f}s was "
                                   f"followed by a request at {early[0]:.1f}s")
                if hit + BREAKER_COOLDOWN_S + CYCLE_S + 13.0 < end:
                    assert any(hit + BREAKER_COOLDOWN_S <= t
                               < hit + BREAKER_COOLDOWN_S + CYCLE_S + 13.0
                               for _, t in same), (
                        f"{scope} seed {seed}: the 429 at {hit:.1f}s kept the "
                        f"breaker shut well past 900 s")
                checked += 1
    assert checked > 60, "the sweep drew too few 429s to prove anything"


class _StreamVenue(_Venue):
    """A venue whose answer to the NEXT request is set by the test."""

    next_kind = "ok"

    def kind_at(self, endpoint: str, t: float) -> str:
        return self.next_kind


def test_a_stream_with_no_timeouts_in_it_behaved_differently_from_the_old_rule():
    """A 429 must behave EXACTLY as before, and so must every failure that is
    neither a timeout nor a connection error (a connection reset, the DNS case,
    left this list in group BRK-CONN: it takes the ladder now, and its property is
    "never later than the old rule", swept by the event-shape tests above and by
    ``test_the_breaker_survives_sleep_and_dns.py``, not "identical to it").
    Random call streams of answers, 429s, 503s, 401s and plain
    exceptions (no timeouts, no resets), with clock jumps that land on both sides of every
    cooldown, drive the new reader and the embedded old rule side by side. After
    every step the two have sent the same requests and are shut for the same number
    of seconds on the shared breaker and on the bars breaker.

    Found by the reviewer's reader differential after the cut-off followed a 429:
    a sub-threshold failure that came after the 429's hold re-armed a cut-off left
    over from the 429, and the next 503 opened the breaker 62 s short of the old
    rule's 900 s (3,534 of 20,000 streams). A 429 ends the run; it leaves no
    cut-off behind."""
    kinds = ["ok", "ok", "429", "503", "401", "rt"]
    jumps = [0.0, 0.5, 2.0, 29.0, 31.0, 60.0, 61.0, 300.0, 899.0, 901.0, 1800.0]
    steps = 0
    for seed in range(300):
        rng = random.Random(seed)
        clock_new, clock_old = _Clock(), _Clock()
        venue_new = _StreamVenue(clock_new, [], "host", 3.0)
        venue_old = _StreamVenue(clock_old, [], "host", 3.0)
        q = _reader(venue_new, clock_new)
        rule = _OldRule(clock_old, venue_old)
        for step in range(rng.randint(5, 60)):
            endpoint = rng.choice(["option", "stock", "listing", "bars"])
            venue_new.next_kind = venue_old.next_kind = rng.choice(kinds)
            if endpoint == "option":
                q.snapshot(_symbols(20))
            elif endpoint == "stock":
                q.stock_snapshot("TSLA")
            elif endpoint == "listing":
                q.list_contracts("TSLA")
            else:
                q.stock_bars_fetch("TSLA", 10, now=_CLOSE)
            rule.call(endpoint)
            assert venue_new.sent == venue_old.sent, (
                f"seed {seed} step {step}: requests differ: {venue_new.sent[-2:]} "
                f"against {venue_old.sent[-2:]}")
            for which, reason in (("chain", q.breaker_reason()),
                                  ("bars", q.bar_breaker_reason())):
                until = rule.until[which]
                old_shut = until is not None and clock_old.t < until
                assert (reason is not None) == old_shut, (
                    f"seed {seed} step {step} {which}: shut {reason!r} against "
                    f"the old rule's {'shut' if old_shut else 'open'}")
                if which == "chain" and old_shut:
                    assert reason.endswith(f"({until - clock_old.t:.0f}s)"), (
                        f"seed {seed} step {step}: {reason!r} against "
                        f"{until - clock_old.t:.1f}s left")
            jump = rng.choice(jumps)
            clock_new.t += jump
            clock_old.t += jump
            steps += 1
    assert steps > 5000


def test_a_restart_inherited_a_shut_breaker_or_a_cutoff_from_the_previous_process():
    """Across a restart: the breaker state, the escalation and the cut-off live in
    memory only. The process that is replaced (launchd restarts the bot at 07:00 ET)
    leaves nothing behind: a fresh reader has both breakers closed, the first
    failure after boot is the first of three, and the three-failure opening that
    follows starts a fresh run with its own cut-off."""
    clock = _Clock()
    old = _reader(_Venue(clock, [(1e9, "timeout")], "host", 3.0), clock)
    for t in (0.0, 3.0, 6.0):
        clock.t = t
        old.snapshot(_symbols(1))
    assert old.breaker_reason() is not None

    clock2 = _Clock(10.0)
    venue = _Venue(clock2, [(1e9, "timeout")], "host", 3.0)
    fresh = _reader(venue, clock2)
    assert fresh.breaker_reason() is None
    assert fresh.bar_breaker_reason() is None
    fresh.snapshot(_symbols(1))
    assert fresh.breaker_reason() is None, "one failure after boot opened the breaker"
    fresh.snapshot(_symbols(1))
    fresh.snapshot(_symbols(1))
    assert fresh.breaker_reason() is not None
    assert len(venue.sent) == 3
