"""Group M2 BREAKERS: a DNS burst and a laptop sleep must not cost the chain or
the bars up to fifteen minutes of data.

Two defects, one file of source (``src/tbot/data/webull_quotes.py``), both found
by the Monday rehearsal (``docs/audit/research/monday-rehearsal.md``, section 6,
rows BRK-CONN and BRK-AWAKE; WB-D follow-up Q7).

BRK-CONN. Only a run made entirely of TIMEOUTS got the short ladder (30, 60, 120,
240, 480 s). Three DNS errors (a connection error: ``SDK.HttpError`` whose text
does not say "timed out") took the full ``BREAKER_COOLDOWN_S`` = 900 s, although a
DNS failure is the same class of transient: on 1 Oct the log shows
09:30:09-:13 and the chain dark until 09:46:07. A connection error is now one of
the two transient kinds, in BOTH breakers (the shared chain breaker and the bars
breaker). A 429 stays at exactly 900 s, and so do a 5xx, a 401 and anything
unclassified, alone or inside a mixed run: unknown is the conservative case. The
cut-off (the old rule's own deadline) is untouched, so the ladder still only ever
shortens and "never later than the old rule" must still hold for DNS: it is swept
below against the embedded reference model of the old rule.

BRK-AWAKE. Both breakers aged on ``time.monotonic``, which on macOS is
``mach_absolute_time`` and STOPS while the Mac sleeps (measured on this host:
``CLOCK_MONOTONIC`` 1,055,574 s against ``CLOCK_UPTIME_RAW`` 779,985 s, so the
sleep-inclusive clock is 276,000 s ahead). A breaker opened by a DarkWake cycle
(three DNS errors while the network is still down) was therefore still "open" for
up to 900 AWAKE seconds after the real wake: on 2 Oct it needed 895 awake seconds
across 2 h 40 min. The breaker clock is now the sleep-inclusive monotonic clock on
macOS and ``time.monotonic`` elsewhere. It is never ``time.time``: a wall-clock
step must not open or close a breaker.

The remedy "skip data fetches in a DarkWake cycle" lives in ``app.py``, which this
group does not own; it is deliberately not built here. Because it is not built,
every DarkWake cycle still sends the one probe a half-open breaker sends, and the
review of f5a2e10 found what that costs: failed probes climbed the per-endpoint
ladder, so after about four DarkWakes the first probe of the real wake took the
900 s rung, later than the base code. The last section ("round 2: the ladder")
reproduces it with a fake sleeping Mac and guards the fix, a silence longer than
``QUIET_RUN_GAP_S`` ending the run.

Nothing here touches the network or sleeps: every venue is a fake and every clock
is a fake. The two clocks that matter (the one that stops asleep and the one that
counts sleep) are modelled by ``_SleepingMac`` and put in place of the module's
``time`` for the tests that need the reader's REAL default wiring.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import random
import sys
import time
import types

import pytest

from tbot.data import webull_quotes as wq
from tbot.data.webull_quotes import (
    BREAKER_COOLDOWN_S,
    BREAKER_THRESHOLD,
    WebullQuotes,
)
from tests.test_nightly_learning import nl
from tests.test_the_open_time_breaker import (
    _CLOSE,
    _RECORDED,
    LIVE_ROW,
    ServerException,
    _Api,
    _bar_reader,
    _Clock,
    _dns,
    _fetch,
    _Market,
    _rate_limited,
    _reader,
    _server_error,
    _symbols,
    _timeout,
    _two_endpoint_reader,
    _TwoEndpoints,
)
from tests.test_the_open_time_breaker_old_rule import (
    _assert_never_later,
    _compare,
    _cycles_for,
    _marks,
    _OldRule,
    _Venue,
)
from tests.test_the_open_time_breaker_survivors import _bars_waits

_LOGGER = "tbot.data.webull_quotes"


def _unauthorized() -> Exception:
    return ServerException("UNAUTHORIZED", "", 401)


def _unclassified() -> Exception:
    return RuntimeError("boom")


_FACTORIES = {"timeout": _timeout, "dns": _dns, "429": _rate_limited,
              "5xx": _server_error, "401": _unauthorized, "rt": _unclassified}


def _shut_for(probe, clock: _Clock, t0: float, offsets) -> list[bool]:
    """Whether ``probe()`` says the breaker is shut at each ``t0 + offset``."""
    out = []
    for off in offsets:
        clock.t = t0 + off
        out.append(probe() is not None)
    return out


# ==================================================================== BRK-CONN
def test_three_dns_errors_at_the_open_cost_minutes_not_fifteen():
    """1 Oct 09:30:09-:13, but with the network's answer a DNS failure instead of
    a read timeout: three 20-symbol requests fail in one cycle. A DNS failure is
    the same class of transient as a slow read, so the chain must be asking again
    inside the first ladder step (30 s) and certainly by the next 60 s cycle, not
    at 09:46. It was shut for the full 900 s because the ladder knew only
    timeouts."""
    clock = _Clock()
    api = _Api(clock, lambda n, c: _dns() if n <= 3 else None, cost_s=0.2)
    q = _reader(api, clock)

    assert q.snapshot(_symbols(60)) == {}, "three DNS errors: nothing came back"
    assert len(api.times) == BREAKER_THRESHOLD
    assert q.breaker_reason() is not None, "three DNS errors must open it"
    opened_at = clock.t

    clock.t = opened_at + 29.0
    assert q.breaker_reason() is not None, "a breaker, not decoration: 29 s in"
    assert q.snapshot(_symbols(20)) == {} and len(api.times) == 3
    clock.t = opened_at + 31.0
    assert q.breaker_reason() is None, (
        "three DNS errors kept the chain dark past the first 30 s ladder step "
        f"(held for the full {BREAKER_COOLDOWN_S:.0f}s)")
    clock.t = opened_at + 60.0               # the next 60 s cycle
    assert len(q.snapshot(_symbols(20))) == 1
    assert len(api.times) == 4


def test_three_dns_errors_at_the_open_cost_the_bars_minutes_not_fifteen():
    """The bars twin. One bars request a cycle, so the breaker takes three
    CYCLES to trip (09:30, 09:31, 09:32); the chart and the opening drive were
    then dark until 09:47. The next cycle after the trip must ask again."""
    clock = _Clock()
    market = _Market(clock, lambda n, c: _dns() if n <= 3 else None, cost_s=0.2)
    q = _bar_reader(market, clock)
    for _ in range(3):
        assert _fetch(q) is None
        clock.t += 29.0
    assert len(market.times) == 3
    # 29 s after the trip: still inside the first step.
    assert q.bar_breaker_reason() is not None
    clock.t += 2.0                           # 31 s
    assert q.bar_breaker_reason() is None, (
        "the bars reader was still shut 31 s after three DNS errors "
        f"(held for the full {BREAKER_COOLDOWN_S:.0f}s)")
    assert _fetch(q) is not None
    assert len(market.times) == 4


def test_a_persistent_dns_outage_climbed_the_same_ladder_as_a_timeout_outage():
    """30, 60, 120, 240, 450 (the 480 cut to the first opening + 900), then 900:
    the DNS ladder is the timeout ladder, step for step, in both breakers."""
    expected = [30.0, 60.0, 120.0, 240.0, 450.0, 900.0, 900.0, 900.0]

    clock = _Clock()
    q = _reader(_Api(clock, lambda n, c: _dns(), cost_s=0.0), clock)
    q.snapshot(_symbols(60))
    waits = []
    for _ in range(8):
        waited = 0.0
        while q.breaker_reason() is not None:
            clock.t += 1.0
            waited += 1.0
        waits.append(waited)
        q.snapshot(_symbols(20))
    assert waits == expected, waits

    clock = _Clock()
    q = _bar_reader(_Market(clock, lambda n, c: _dns()), clock)
    for _ in range(3):
        _fetch(q)
    assert _bars_waits(q, clock, 8) == expected


@pytest.mark.parametrize("order", [("dns", "dns", "timeout"),
                                   ("timeout", "dns", "timeout"),
                                   ("dns", "timeout", "timeout"),
                                   ("timeout", "timeout", "dns")],
                         ids=lambda o: "-".join(o))
@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_run_of_timeouts_and_dns_errors_took_the_short_ladder(scope, order):
    """The two transient kinds are one class: any mix of them is a transient run,
    in any order, on either breaker."""
    clock = _Clock()
    seq = [_FACTORIES[k]() for k in order]
    if scope == "chain":
        q = _reader(_Api(clock, lambda n, c: seq[n - 1] if n <= 3 else None,
                         cost_s=0.1), clock)
        q.snapshot(_symbols(60))
        probe = q.breaker_reason
    else:
        q = _bar_reader(_Market(clock, lambda n, c: seq[n - 1] if n <= 3 else None,
                                cost_s=0.1), clock)
        for _ in range(3):
            _fetch(q)
        probe = q.bar_breaker_reason
    t = clock.t
    assert _shut_for(probe, clock, t, (10.0, 29.0)) == [True, True]
    assert probe() is not None
    clock.t = t + 31.0
    assert probe() is None, f"{scope} {order}: a transient mix took the full cooldown"


@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_429_still_costs_900_s_after_a_dns_run(scope):
    """The 429 path is untouched: it holds exactly 900 s from the moment it is
    recorded, whether it arrives inside a DNS run or on the probe the DNS ladder
    let through. A DNS run must never shorten it (the operator's rule: a 429
    means STOP)."""
    def build(seq):
        clock = _Clock()
        if scope == "chain":
            q = _reader(_Api(clock, lambda n, c: seq[n - 1] if n <= len(seq)
                             else _rate_limited(), cost_s=0.1), clock)
            return clock, q, (lambda: q.snapshot(_symbols(20))), q.breaker_reason
        q = _bar_reader(_Market(clock, lambda n, c: seq[n - 1] if n <= len(seq)
                                else _rate_limited(), cost_s=0.1), clock)
        return clock, q, (lambda: _fetch(q)), q.bar_breaker_reason

    # (i) two DNS errors, then a 429 on the third request.
    clock, _q, call, probe = build([_dns(), _dns(), _rate_limited()])
    for _ in range(3):
        call()
    hit = clock.t
    assert _shut_for(probe, clock, hit, (31.0, 61.0, 450.0, 899.0)) == [True] * 4, (
        "a 429 inside a DNS run was shortened to the ladder")
    clock.t = hit + 901.0
    assert probe() is None

    # (ii) three DNS errors open the 30 s ladder; the probe draws a 429.
    clock, _q, call, probe = build([_dns(), _dns(), _dns()])
    for _ in range(3):
        call()
    clock.t += 31.0
    assert probe() is None
    call()                                   # the probe: a 429
    hit = clock.t
    assert _shut_for(probe, clock, hit, (31.0, 61.0, 450.0, 899.0)) == [True] * 4, (
        "a 429 on the probe after a DNS run was shortened to the ladder")
    clock.t = hit + 901.0
    assert probe() is None


@pytest.mark.parametrize("order", [("x", "x", "x"), ("dns", "dns", "x"),
                                   ("x", "dns", "dns"), ("dns", "x", "dns"),
                                   ("timeout", "dns", "x")],
                         ids=lambda o: "-".join(o))
@pytest.mark.parametrize("kind", ["5xx", "rt", "401"],
                         ids=["5xx", "unclassified", "4xx"])
@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_5xx_and_an_unclassified_error_keep_the_full_cooldown_after_the_dns_change(
        scope, kind, order):
    """Unknown is the conservative case. Widening the ladder to connection errors
    must not widen it to anything else: a run that contains ANY 5xx, 401 or
    unclassified error, alone or among DNS errors and timeouts, takes the full
    900 s from the failure that opened it."""
    seq = [_FACTORIES[kind if k == "x" else k]() for k in order]
    clock = _Clock()
    if scope == "chain":
        q = _reader(_Api(clock, lambda n, c: seq[n - 1] if n <= 3 else None,
                         cost_s=0.1), clock)
        q.snapshot(_symbols(60))
        probe = q.breaker_reason
    else:
        q = _bar_reader(_Market(clock, lambda n, c: seq[n - 1] if n <= 3 else None,
                                cost_s=0.1), clock)
        for _ in range(3):
            _fetch(q)
        probe = q.bar_breaker_reason
    t = clock.t
    assert _shut_for(probe, clock, t, (31.0, 61.0, 125.0, 450.0, 899.0)) == [True] * 5, (
        f"{scope} {kind} {order}: the full cooldown was shortened")
    clock.t = t + 901.0
    assert probe() is None


def test_a_dns_failure_on_the_listing_then_option_timeouts_took_the_short_ladder_across_endpoints():
    """The cross-endpoint accounting after the change: a DNS failure on the listing
    and two option timeouts are ONE transient run and take the ladder (this was the
    full cooldown while a connection error counted as a non-timeout); with a 5xx on
    the listing instead they stay a mixed run on the full cooldown (pinned in
    ``test_a_server_error_on_the_listing_then_option_timeouts_took_the_full_cooldown``)."""
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: _timeout(),
                          listing=lambda n: _dns(), option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    assert q.list_contracts("TSLA") is None
    q.snapshot(_symbols(60))                 # two timeouts reach the threshold
    assert len(venue.option_times) == 2
    t = clock.t
    clock.t = t + 29.0
    assert q.breaker_reason() is not None
    clock.t = t + 31.0
    assert q.breaker_reason() is None, "a DNS-and-timeout run took the full cooldown"


def test_a_dns_climb_was_kept_per_endpoint_while_a_healthy_stock_print_probed():
    """The shared breaker is closed by any answer, and the DNS climb is kept per
    endpoint like the timeout climb: option DNS errors keep climbing while a
    healthy stock print probes and closes the shared breaker in between."""
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: _dns(), option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    q.snapshot(_symbols(60))
    waits = []
    for _ in range(6):
        waited = 0.0
        while q.breaker_reason() is not None:
            clock.t += 1.0
            waited += 1.0
        waits.append(waited)
        assert q.stock_snapshot("TSLA") is not None
        q.snapshot(_symbols(60))
    assert waits == [30.0, 60.0, 120.0, 240.0, 450.0, 900.0], waits


# ----------------------------------------------- the words the log and the reason use
def _opening_lines(caplog) -> str:
    return " | ".join(r.getMessage() for r in caplog.records
                      if "not asking again" in r.getMessage())


def test_a_dns_run_was_logged_without_saying_it_was_a_transient_run(caplog):
    """The log said 'N consecutive failures' for a DNS run (when it cost 900 s)
    and 'N consecutive timeouts' only for a timeout run; once a DNS run takes the
    ladder it must say what it was. The head stays ``N consecutive failures``
    because ``scripts/nightly_learning.py`` reads exactly that shape (see the next
    test); the kinds follow the cooldown."""
    clock = _Clock()
    q = _reader(_Api(clock, lambda n, c: _dns(), cost_s=0.1), clock)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        q.snapshot(_symbols(60))
    line = _opening_lines(caplog)
    assert ("webull quotes: 3 consecutive failures against api.sandbox.webull.com; "
            "not asking again for 30s (timeouts and connection errors only)") in line, line
    assert "consecutive timeouts" not in line, (
        "a DNS run was named a run of timeouts")


def test_the_bars_reason_for_a_dns_run_names_the_kinds():
    clock = _Clock()
    q = _bar_reader(_Market(clock, lambda n, c: _dns()), clock)
    for _ in range(3):
        _fetch(q)
    reason = q.bar_breaker_reason()
    assert reason is not None
    assert "3 consecutive failures (timeouts and connection errors only)" in reason, reason
    assert "429" not in reason and "consecutive timeouts" not in reason


def test_a_pure_timeout_run_is_still_named_timeouts_and_never_connection_errors(caplog):
    clock = _Clock()
    q = _reader(_Api(clock, lambda n, c: _timeout(), cost_s=0.1), clock)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        q.snapshot(_symbols(60))
    line = _opening_lines(caplog)
    assert "3 consecutive timeouts against api.sandbox.webull.com" in line, line
    assert "connection error" not in line

    bars = _bar_reader(_Market(clock, lambda n, c: _timeout()), clock)
    for _ in range(3):
        _fetch(bars)
    assert "3 consecutive timeouts" in bars.bar_breaker_reason()
    assert "connection error" not in bars.bar_breaker_reason()


@pytest.mark.parametrize("kind", ["5xx", "rt"], ids=["5xx", "unclassified"])
def test_a_run_with_a_5xx_among_dns_errors_is_not_called_transient_in_the_log(caplog, kind):
    clock = _Clock()
    seq = [_dns(), _dns(), _FACTORIES[kind]()]
    q = _reader(_Api(clock, lambda n, c: seq[n - 1] if n <= 3 else None,
                     cost_s=0.1), clock)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        q.snapshot(_symbols(60))
    line = _opening_lines(caplog)
    assert "3 consecutive failures against api.sandbox.webull.com; not asking again for 900s" in line
    assert "connection errors only" not in line, (
        "a run holding a 5xx or an unclassified error was described as transient")


def test_a_connection_error_from_before_an_answer_was_named_in_the_next_runs_cause(caplog):
    """A DNS failure on the stock print, an answer from it, then a purely-timeout
    burst on the options: the old run is forgotten, so the opening is a run of
    TIMEOUTS and says so (the endpoint that answered forgets its own history)."""
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: _timeout(),
                          stock=lambda n: _dns() if n == 1 else None,
                          option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    assert q.stock_snapshot("TSLA") is None          # the DNS failure
    assert q.stock_snapshot("TSLA") is not None      # the answer: forgotten
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        q.snapshot(_symbols(60))                     # three timeouts
    line = _opening_lines(caplog)
    assert "3 consecutive timeouts against api.sandbox.webull.com" in line, line
    assert "connection error" not in line, (
        "a connection error from before an answer was named in a later run")


def test_a_bars_connection_error_from_before_an_answer_was_named_in_the_next_runs_cause():
    clock = _Clock()
    seq = {1: _dns(), 2: _dns()}                     # call 3 answers
    market = _Market(clock, lambda n, c: seq.get(n) if n <= 3 else _timeout())
    q = _bar_reader(market, clock)
    for _ in range(3):
        _fetch(q)                                    # dns, dns, answer
    for _ in range(3):
        _fetch(q)                                    # three timeouts: a fresh run
    reason = q.bar_breaker_reason()
    assert reason is not None and "3 consecutive timeouts" in reason, reason
    assert "connection error" not in reason


def test_the_nightly_digest_stopped_counting_a_dns_burst_opening(tmp_path, caplog):
    """The reader of the opening line, outside this module: ``scripts/
    nightly_learning.py`` counts breaker openings with a pattern that knows only
    ``N consecutive failures`` and ``N consecutive timeouts`` right before
    ``against <host>``. A DNS run that read 'N consecutive timeouts or connection
    errors against ...' was silently dropped from the digest's count of the
    openings that blind the open, so the cause text keeps one of the two heads
    and the kinds follow the cooldown. Fed the REAL reader's lines, for the chain
    and for the bars."""
    clock = _Clock()
    chain = _reader(_Api(clock, lambda n, c: _dns(), cost_s=0.1), clock)
    bars = _bar_reader(_Market(clock, lambda n, c: _dns()), clock)
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        chain.snapshot(_symbols(60))
        for _ in range(3):
            _fetch(bars)
    day = dt.date(2026, 9, 28)
    lines = [f"{day} 09:30:{i:02d} ET {r.levelname:<7} {r.getMessage()}"
             for i, r in enumerate(caplog.records)
             if "not asking again" in r.getMessage()]
    assert len(lines) == 2, lines
    log = tmp_path / "BREAKERS-dns.log"
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    counted = nl.log_section(log, day)["breaker_openings"]
    assert counted["total"] == 2, (counted, lines)
    assert counted["by_breaker"] == {"webull quotes (api.sandbox.webull.com)": 1,
                                     "webull bars (api.sandbox.webull.com)": 1}, counted


# --------------------------------- "never later than the old rule", now for DNS too
def test_the_dns_ladder_never_outlives_the_old_rules_cutoff():
    """The ladder sums to 930 s and every endpoint restarts its own climb, so on
    its own it could keep a breaker shut LONGER than the old flat 900 s rule: the
    cut-off (the old rule's own deadline) is what prevents that, and it is
    untouched. A continuous DNS outage ending 30 s to 3,690 s in (the 600 to
    1,100 s band, where the ladder alone runs past the old rule's 09:46, every
    25 s), for the whole host, the option endpoint alone (the stock print answers
    and closes the shared breaker in between) and the bars breaker, each against
    the embedded model of the old rule on identical input: the new reader is
    never dark longer.

    **The cycles must not sit on an exact 60 s grid.** On a grid the old rule's
    deadline (opening + 900.9 s) falls between two cycles whatever happens, so a
    cut-off one ladder step (30 s) too late delivers in the same cycle as the old
    rule and the sweep cannot see it (the mutation survived exactly that way). Each
    cycle starts 0 to 25 s into its minute, drawn per cycle from a seeded
    generator, six draws a case, as the live loop's phase wanders."""
    outages = sorted({30, 300, 1500, 2400, 3690, *range(600, 1101, 25)})
    cases, earlier = 0, 0
    for scope in ("host", "option", "bars"):
        for outage in outages:
            for seed in range(6):
                rng = random.Random(f"{scope}:{outage}:{seed}")
                offs = [rng.uniform(0.0, 25.0) for _ in range(300)]
                old, new = _compare(scope, [(float(outage), "reset")],
                                    offsets=lambda k, offs=offs: offs[k],
                                    timeout_s=3.0)
                _assert_never_later(scope, old, new,
                                    f"DNS outage to {outage}, draw {seed}: ")
                earlier += sum(1 for o, n in zip(old, new, strict=True) if n and not o)
                cases += 1
    assert cases == len(outages) * 6 * 3
    assert earlier > cases, "the sweep never showed the gain: it proves nothing"


def test_the_dns_ladder_beat_the_old_rule_on_the_first_of_octobers_shape():
    """Three DNS errors at the open and then a healthy venue: the old rule's first
    delivery is cycle 16 (900 s), the new reader's is the next cycle. (The bars
    reader sends one request a cycle, so its burst is three cycles long.)"""
    for scope, ends in (("host", 6.0), ("option", 6.0), ("bars", 150.0)):
        old, new = _compare(scope, [(ends, "reset")], timeout_s=3.0)
        (fo, _), (fn, _) = _marks(old), _marks(new)
        assert fo is not None and fn is not None
        assert fn < fo, (scope, fn, fo)
        assert fn <= 3, (scope, "the DNS burst still cost minutes", fn)


def _dns_heavy_shape(seed: int):
    """A random timeline weighted to DNS errors: a first stretch of DNS or
    timeouts, then up to seven stretches of DNS, timeouts, 5xx and answers."""
    rng = random.Random(seed)
    kinds = ["reset"] * 5 + ["timeout"] * 2 + ["503", "ok", "ok"]
    out, t = [], rng.uniform(5.0, 400.0)
    out.append((t, rng.choice(["reset", "reset", "timeout"])))
    for _ in range(rng.randint(1, 7)):
        t += rng.choice([rng.uniform(0.5, 5.0), rng.uniform(5.0, 120.0),
                         rng.uniform(120.0, 900.0)])
        out.append((t, rng.choice(kinds)))
    offs = [rng.uniform(0.0, 25.0) for _ in range(500)]
    lists = [rng.random() < 0.4 for _ in range(500)]
    return out, (lambda k: offs[k]), (lambda k: lists[k])


def test_the_new_breaker_was_never_later_than_the_old_one_for_any_dns_event_shape():
    """The same property for random DNS-heavy event sequences (DNS, timeouts, 5xx
    and answers over stretches of 0.5 to 900 s; the chain fetched 0 to 25 s into
    the minute, a listing refresh in 40% of the cycles, 1 to 8 s timeouts), for the
    host, the option endpoint alone and the bars. The first delivered cycle, the
    cycle from which every later one delivers, and every single cycle the old rule
    delivered are never later."""
    worse, cases, earlier = [], 0, 0
    for scope in ("host", "option", "bars"):
        for seed in range(200):
            segments, offsets, listings = _dns_heavy_shape(seed)
            assert _cycles_for(segments) < 500
            old, new = _compare(scope, segments, offsets=offsets,
                                listings=listings, timeout_s=(1.0, 8.0))
            cases += 1
            try:
                _assert_never_later(scope, old, new, f"dns seed {seed}: ")
            except AssertionError as exc:
                worse.append(str(exc))
            earlier += sum(1 for o, n in zip(old, new, strict=True) if n and not o)
    assert not worse, (f"{len(worse)} of {cases} DNS event shapes were dark LONGER "
                       f"than the old rule; first: {worse[:3]}")
    assert earlier > cases, "the sweep never showed the gain: it proves nothing"


# ================================================================== BRK-AWAKE
MAC_CONTINUOUS_CLOCK_ID = 6                  # the id this fake answers to


class _SleepingMac:
    """The three clocks of a Mac, and what a sleep does to each.

    ``uptime`` is ``mach_absolute_time``: ``time.monotonic`` on macOS. It STOPS
    while the Mac sleeps. ``continuous`` is ``CLOCK_MONOTONIC`` on macOS (the
    wall clock minus ``kern.boottime``, measured; NOT ``mach_continuous_time``,
    which is ``CLOCK_MONOTONIC_RAW``): it counts the sleep. ``wall`` is the wall
    clock, which also counts the sleep and can be STEPPED (NTP, the operator)."""

    EPOCH = dt.datetime(2026, 10, 1, 13, 30, 0, tzinfo=dt.UTC)   # 09:30:00 ET

    def __init__(self) -> None:
        self.awake = 1000.0
        self.slept = 0.0
        self.stepped = 0.0

    def uptime(self) -> float:
        return self.awake

    def continuous(self) -> float:
        return self.awake + self.slept

    def clock_gettime(self, clock_id: int) -> float:
        assert clock_id == MAC_CONTINUOUS_CLOCK_ID, (
            f"the breaker read clock {clock_id}, not the sleep-counting one")
        return self.continuous()

    def epoch(self) -> float:
        return self.wall().timestamp()

    def wall(self) -> dt.datetime:
        return self.EPOCH + dt.timedelta(
            seconds=self.awake - 1000.0 + self.slept + self.stepped)

    def run(self, seconds: float) -> None:
        self.awake += seconds

    def sleep(self, seconds: float) -> None:
        self.slept += seconds

    def step_wall(self, seconds: float) -> None:
        self.stepped += seconds


def _on_a_mac(monkeypatch, mac: _SleepingMac) -> None:
    """Put the Mac's clocks where the reader looks for them. Every other use of
    ``time`` in the module (there is none) would see the same fake."""
    monkeypatch.setattr(wq, "time", types.SimpleNamespace(
        monotonic=mac.uptime, clock_gettime=mac.clock_gettime, time=mac.epoch,
        CLOCK_MONOTONIC=MAC_CONTINUOUS_CLOCK_ID))
    monkeypatch.setattr(wq, "_SLEEP_COUNTING_CLOCK_ID", MAC_CONTINUOUS_CLOCK_ID)


class _DarkWakeVenue:
    """One venue for the option snapshot and the bars: every request fails with
    ``failure()`` while ``down`` is true, and answers when it is not."""

    def __init__(self, failure) -> None:
        self.failure = failure
        self.down = True
        self.asked = 0

    def get_option_snapshot(self, symbols, category):
        self.asked += 1
        if self.down:
            raise self.failure()
        return [dict(LIVE_ROW, symbol=s) for s in symbols[:1]]

    def get_batch_history_bar(self, *args, **kwargs):
        self.asked += 1
        if self.down:
            raise self.failure()
        return _RECORDED


def _mac_reader(venue, mac: _SleepingMac) -> WebullQuotes:
    """A reader on the DEFAULT clock wiring (``_clock`` is not overridden)."""
    q = WebullQuotes(app_key="k", app_secret="s")
    q._api = venue
    q._market_api = venue
    q._wall_clock = mac.wall
    return q


def _three_failures_each(q: WebullQuotes) -> None:
    for _ in range(3):
        q.snapshot(_symbols(20))
        q.stock_bars_fetch("TSLA", 200, now=_CLOSE)


@pytest.mark.parametrize("failure", [_dns, _server_error], ids=["dns", "5xx"])
def test_a_breaker_opened_by_darkwake_failures_does_not_outlive_the_sleep(
        monkeypatch, failure):
    """2 Oct: the Mac woke for a DarkWake cycle with the network still down, three
    DNS errors opened both breakers, and the Mac went back to sleep for 2 h 40 min.
    The breakers aged on a clock that stops asleep, so they were still shut for
    895 AWAKE seconds after the real wake. On the sleep-inclusive clock they are
    simply over. Both the 30 s ladder (DNS) and the full 900 s (a 5xx) are gone
    by a wake two hours later, for the chain and for the bars, through the
    reader's DEFAULT clock."""
    mac = _SleepingMac()
    _on_a_mac(monkeypatch, mac)
    venue = _DarkWakeVenue(failure)
    q = _mac_reader(venue, mac)

    _three_failures_each(q)
    assert q.breaker_reason() is not None and q.bar_breaker_reason() is not None
    asked = venue.asked
    assert asked == 6

    mac.sleep(2 * 3600 + 40 * 60)            # the lid shut again: awake clock stops
    venue.down = False                       # and the network is back when it wakes

    assert q.breaker_reason() is None, (
        "the chain breaker opened in a DarkWake cycle was still shut after a "
        "2 h 40 min sleep: it aged on a clock that does not run asleep")
    assert q.bar_breaker_reason() is None, (
        "the bars breaker opened in a DarkWake cycle was still shut after a "
        "2 h 40 min sleep")
    assert len(q.snapshot(_symbols(20))) == 1, "the chain was not asked on wake"
    assert q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is not None
    assert venue.asked == asked + 2


def test_a_sleep_shorter_than_the_cooldown_took_off_exactly_its_length(monkeypatch):
    """The other half: a sleep is time spent, not time forgiven. A 5xx run
    (900 s) with a 300 s sleep and 60 s awake after it has 540 s left; a breaker
    is not a toy that a nap resets."""
    mac = _SleepingMac()
    _on_a_mac(monkeypatch, mac)
    venue = _DarkWakeVenue(_server_error)
    q = _mac_reader(venue, mac)
    _three_failures_each(q)
    mac.sleep(300.0)
    mac.run(60.0)
    reason = q.breaker_reason()
    assert reason is not None and "(540s)" in reason, reason
    asked = venue.asked
    assert q.snapshot(_symbols(20)) == {} and venue.asked == asked, (
        "a request went out while the breaker still had 540 s to run")
    mac.sleep(541.0)
    assert q.breaker_reason() is None


def test_a_wake_after_a_darkwake_trip_sent_one_probe_not_a_fresh_burst(monkeypatch):
    """The failure counts stay as they were: after the sleep the breaker is half
    open (still at the threshold), so the first request after the wake is ONE
    probe, and with the network still down that one failure re-opens it at once
    rather than granting three more (six batches wanted, one sent)."""
    mac = _SleepingMac()
    _on_a_mac(monkeypatch, mac)
    venue = _DarkWakeVenue(_dns)
    q = _mac_reader(venue, mac)
    _three_failures_each(q)
    mac.sleep(3 * 3600.0)
    asked = venue.asked
    assert q.snapshot(_symbols(120)) == {}
    assert venue.asked == asked + 1, f"{venue.asked - asked} requests on the wake"
    assert q.breaker_reason() is not None, "the failed probe did not re-open it"
    assert q.snapshot(_symbols(120)) == {} and venue.asked == asked + 1


def test_the_bars_reopen_time_after_a_sleep_was_late_by_the_whole_sleep(monkeypatch):
    """``bar_breaker_reason`` prints a reopen WALL time computed from the remaining
    seconds. The breaker opened at 09:30:00 for 900 s, so it reopens at 09:45:00 ET.
    After a 400 s sleep (09:36:40) on a clock that stops asleep it printed
    09:51:40 (the remaining seconds had not moved); on the sleep-inclusive clock it
    still says 09:45:00, which is neither in the past nor late."""
    mac = _SleepingMac()
    _on_a_mac(monkeypatch, mac)
    venue = _DarkWakeVenue(_server_error)
    q = _mac_reader(venue, mac)
    for _ in range(3):
        q.stock_bars_fetch("TSLA", 200, now=_CLOSE)
    mac.sleep(400.0)
    reason = q.bar_breaker_reason()
    assert reason is not None
    stamp = reason.rsplit("until ", 1)[1].removesuffix(" ET")
    assert stamp == "09:45:00", reason
    now_et = mac.wall().astimezone(wq.ET).strftime("%H:%M:%S")
    assert stamp > now_et, f"the reopen time {stamp} is in the past (now {now_et})"


def test_a_wall_clock_step_opened_or_closed_a_breaker(monkeypatch):
    """The breaker clock is monotonic, never the wall clock: a step of the wall
    clock (an NTP correction, the operator changing the time) must neither close a
    breaker that is shut nor open one that is closed. Forward an hour, then back
    two, on a shut chain breaker and a shut bars breaker, and on a closed one."""
    mac = _SleepingMac()
    _on_a_mac(monkeypatch, mac)

    shut = _mac_reader(_DarkWakeVenue(_server_error), mac)
    _three_failures_each(shut)
    assert shut.breaker_reason() is not None and shut.bar_breaker_reason() is not None
    mac.step_wall(3600.0)
    assert shut.breaker_reason() is not None, "a forward wall step closed the chain breaker"
    assert shut.bar_breaker_reason() is not None, "a forward wall step closed the bars breaker"
    mac.step_wall(-7200.0)
    assert shut.breaker_reason() is not None
    assert shut.bar_breaker_reason() is not None
    mac.run(901.0)                           # the cooldown, in real seconds
    assert shut.breaker_reason() is None
    assert shut.bar_breaker_reason() is None

    closed = _mac_reader(_DarkWakeVenue(_dns), mac)
    _three_failures_each(closed)
    mac.run(31.0)                            # the 30 s step has run out
    assert closed.breaker_reason() is None and closed.bar_breaker_reason() is None
    mac.step_wall(-3600.0)                   # the wall clock goes back an hour
    assert closed.breaker_reason() is None, "a backward wall step re-opened the chain breaker"
    assert closed.bar_breaker_reason() is None, "a backward wall step re-opened the bars breaker"


def test_without_a_sleep_counting_clock_the_breaker_clock_is_time_monotonic(
        monkeypatch):
    """Where there is no sleep-counting clock (anything but macOS) the breaker
    clock is ``time.monotonic``: not the wall clock, and not a read of a clock id
    the platform does not have."""
    mac = _SleepingMac()
    _on_a_mac(monkeypatch, mac)
    monkeypatch.setattr(wq, "_SLEEP_COUNTING_CLOCK_ID", None)
    q = WebullQuotes(app_key="k", app_secret="s")
    before = q._clock()
    mac.run(5.0)
    mac.sleep(1000.0)                        # time.monotonic does not see this
    mac.step_wall(777.0)
    assert q._clock() - before == pytest.approx(5.0)


def test_the_sleep_counting_clock_id_is_chosen_by_platform():
    pick = wq._sleep_counting_clock_id
    assert pick("darwin", 6) == 6
    assert pick("linux", 1) is None, "Linux has no sleep-counting CLOCK_MONOTONIC"
    assert pick("win32", None) is None
    assert pick("darwin", None) is None, "no CLOCK_MONOTONIC constant: fall back"


@pytest.mark.skipif(sys.platform != "darwin",
                    reason="the sleep-counting CLOCK_MONOTONIC is macOS's")
def test_the_default_breaker_clock_counts_the_time_the_machine_slept():
    """The real default, no fakes. On macOS ``time.monotonic`` is
    ``mach_absolute_time`` and does not run while the Mac sleeps; ``CLOCK_MONOTONIC``
    is the wall clock minus ``kern.boottime`` (not ``mach_continuous_time``, which is
    ``CLOCK_MONOTONIC_RAW``) and does run. On this host the two differ by the total
    sleep since boot (276,000 s when measured); on a Mac that never slept they are
    equal, so the identity of the clock is pinned as well as its reading."""
    q = WebullQuotes(app_key="k", app_secret="s")
    assert q._clock is not time.monotonic, (
        "the breaker still ages on time.monotonic, which stops when the Mac sleeps")
    reading = q._clock()
    assert reading == pytest.approx(time.clock_gettime(time.CLOCK_MONOTONIC), abs=2.0)
    assert reading >= time.clock_gettime(time.CLOCK_UPTIME_RAW) - 1.0
    reads = [q._clock() for _ in range(2000)]
    assert reads == sorted(reads), "the breaker clock went backwards"


def test_the_default_breaker_clock_is_monotonic_and_not_the_wall_clock():
    q = WebullQuotes(app_key="k", app_secret="s")
    assert q._clock is not time.time
    assert isinstance(q._clock(), float)
    reads = [q._clock() for _ in range(2000)]
    assert reads == sorted(reads)


# ================================================ BRK-AWAKE, round 2: the ladder
# The reviewer's finding on f5a2e10 (MAJOR), reproduced and fixed here. The
# sleep-counting clock expires a breaker across a sleep, so every DarkWake cycle
# is a half-open probe; a probe that fails with the network still down is an
# ordinary failure and climbs the per-endpoint ladder, and nothing but an ANSWER
# ever put the ladder back. After about four DarkWakes the first probe of the real
# wake (Wi-Fi not up yet) took the 900 s rung: LATER than the base code, which
# never probed asleep. Each test below is named after what it cost.
_CYCLE_S = 60.0
_DARKWAKE_S = 40.0


def _on_the_grid(seconds: float) -> float:
    """The first 60 s cycle start at or after ``seconds`` (a probe waits for it)."""
    return math.ceil(max(seconds, 0.0) / _CYCLE_S) * _CYCLE_S


def _old_rules_answer_after_the_wake(shut_for_s: float, network_down_s: float) -> float:
    """Awake seconds after the wake at which the BASE code (f98a6f6: a flat 900 s
    breaker on a clock that stops asleep, DNS included) first got an answer.

    That breaker is shut for 900 AWAKE seconds from the evening burst, and a
    DarkWake only spends its few awake seconds of them (it sends nothing: shut), so
    ``shut_for_s`` is what is left at the wake. The first cycle at or after that
    probes; a probe made while the network is still down fails and shuts it
    for another 900 s."""
    t = _on_the_grid(shut_for_s)
    while t < network_down_s:
        t = _on_the_grid(t + BREAKER_COOLDOWN_S)
    return t


def _a_night_and_a_wake(monkeypatch, scope: str, darkwakes: int, *,
                        network_down_s: float, spacing_s: float = 3600.0,
                        evening=_dns) -> tuple[float, float]:
    """A lid-closed Mac. Three failures in the evening open the breaker; then
    ``darkwakes`` maintenance wakes, ``spacing_s`` of sleep apart, each awake for
    40 s and each sending the ONE request a cycle sends (the network is still
    down); then the real wake, whose 60 s cycles find the network down for the
    first ``network_down_s`` seconds. Returns ``(awake seconds after the wake until
    the first answer, awake seconds the base code's breaker had left at the
    wake)``."""
    mac = _SleepingMac()
    _on_a_mac(monkeypatch, mac)
    venue = _DarkWakeVenue(evening)
    q = _mac_reader(venue, mac)
    if scope == "chain":
        def attempt() -> bool:
            return len(q.snapshot(_symbols(20))) == 1
    else:
        def attempt() -> bool:
            return q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is not None
    for _ in range(3):
        assert attempt() is False
    opened_awake = mac.awake
    for _ in range(darkwakes):
        mac.sleep(spacing_s)
        attempt()                            # the DarkWake probe: network down
        mac.run(_DARKWAKE_S)
    mac.sleep(spacing_s)
    shut_for_s = BREAKER_COOLDOWN_S - (mac.awake - opened_awake)
    elapsed = 0.0
    while elapsed <= 4 * BREAKER_COOLDOWN_S:
        venue.down = elapsed < network_down_s
        if attempt():
            return elapsed, shut_for_s
        mac.run(_CYCLE_S)
        elapsed += _CYCLE_S
    pytest.fail("the reader never answered, even with the network back")


@pytest.mark.parametrize("network_down_s", [5.0, 100.0, 200.0],
                         ids=lambda s: f"net-down-{s:.0f}s")
@pytest.mark.parametrize("darkwakes", [0, 1, 2, 4, 6, 8, 12],
                         ids=lambda n: f"{n}-darkwakes")
@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_darkwake_probes_climbed_the_ladder_and_the_wake_was_later_than_the_old_rule(
        monkeypatch, scope, darkwakes, network_down_s):
    """The reviewer's finding, as a sweep. Hourly DarkWakes with the network still
    down, then the real wake with the network down for its first 5, 100 or 200 s.
    The sleep-counting clock expires the breaker across every sleep, so every
    DarkWake probes and fails, and the failures climbed the ladder to its 900 s
    rung: after four DarkWakes plus a first wake probe that failed, the chain and
    the bars were dark 900 s, where the base code was dark 780 (4 DarkWakes) down
    to 420 (12). The wake must never be later than the old rule's, on every row.

    The range stops at 200 s on purpose: the fresh ladder's probes fall at 0, 60,
    120, 240 and 480 s, and the old rule's single probe at the wake falls at 420 s
    (12 DarkWakes) to 900 s (none), so a network that stays down until the 480 s
    probe has failed is a different, longer outage, measured in the next test."""
    answered, shut_for_s = _a_night_and_a_wake(
        monkeypatch, scope, darkwakes, network_down_s=network_down_s)
    old = _old_rules_answer_after_the_wake(shut_for_s, network_down_s)
    assert shut_for_s > 240.0, "the sweep row left the range the claim covers"
    assert answered <= old, (
        f"{scope}: after {darkwakes} DarkWake probes the {scope} answered "
        f"{answered:.0f} awake seconds after the wake, the old rule {old:.0f}")


@pytest.mark.parametrize("darkwakes", [0, 4, 8], ids=lambda n: f"{n}-darkwakes")
@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_wake_into_a_long_outage_climbed_a_fresh_ladder_and_waited_at_most_one_cooldown(
        monkeypatch, scope, darkwakes):
    """The other side of the sweep above, stated rather than hidden: a network that
    stays down for 500 s after the wake is a NEW outage, and its probes follow the
    ladder from the first rung: a request at 0, 30, 90, 210 and 450 s (each step
    begins where the last cooldown, 30, 60, 120, 240 s, ends), then the cut-off at
    900 s, anchored on the first failure of the wake like any awake outage. With
    eight DarkWakes behind it the old rule could have answered at 600 s, so this
    is not 'never later than the old rule'; it is never later than one flat
    cooldown from the first failure after the wake. Before the fix the ladder
    arrived at the wake already at its top rung and the probes were 0 and 900 s."""
    mac = _SleepingMac()
    _on_a_mac(monkeypatch, mac)
    venue = _DarkWakeVenue(_dns)
    q = _mac_reader(venue, mac)
    if scope == "chain":
        def attempt() -> bool:
            return len(q.snapshot(_symbols(20))) == 1
    else:
        def attempt() -> bool:
            return q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is not None
    for _ in range(3):
        attempt()
    for _ in range(darkwakes):
        mac.sleep(3600.0)
        attempt()
        mac.run(_DARKWAKE_S)
    mac.sleep(3600.0)
    probes: list[float] = []
    answered = None
    for elapsed in range(0, 2000, 10):               # a 10 s grid, to see the probes
        venue.down = elapsed < 500
        before = venue.asked
        ok = attempt()
        if venue.asked > before:
            probes.append(float(elapsed))
        if ok:
            answered = float(elapsed)
            break
        mac.run(10.0)
    assert probes == [0.0, 30.0, 90.0, 210.0, 450.0, 900.0], (
        f"{scope}: the wake's probes were at {probes}: not the fresh 30, 60, 120, "
        "240 s ladder (each step starts when the last one's cooldown ends)")
    assert answered is not None and answered <= BREAKER_COOLDOWN_S, (
        f"{scope}: answered at {answered}, past one flat cooldown")


@pytest.mark.parametrize("darkwakes", [1, 4, 12], ids=lambda n: f"{n}-darkwakes")
@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_wake_with_the_network_down_for_five_seconds_cost_one_cycle_not_fifteen_minutes(
        monkeypatch, scope, darkwakes):
    """The same night, pinned to the number the operator lives with: Wi-Fi is back
    5 s after the lid opens, the first probe fails on DNS and the 30 s step has
    run out by the second 60 s cycle. The reviewer measured 900 s here after 4
    DarkWakes (120 after one)."""
    answered, _ = _a_night_and_a_wake(
        monkeypatch, scope, darkwakes, network_down_s=5.0)
    assert answered == 60.0, (
        f"{scope}: {answered:.0f} s of dark after {darkwakes} DarkWake probes; "
        "a DNS miss on the first cycle after the wake must cost one cycle")


@pytest.mark.parametrize("spacing_s", [1200.0, 3600.0, 4 * 3600.0],
                         ids=["20min", "1h", "4h"])
@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_darkwakes_at_any_realistic_spacing_left_the_wake_no_later_than_the_old_rule(
        monkeypatch, scope, spacing_s):
    """The 2 Oct log spaced its DarkWake cycles 2 h 34 min, 1 h 1 min and 4 h 44 min
    apart; a Power Nap schedule can be closer. Every spacing beyond a full cooldown
    and two cycles ends the run between probes."""
    answered, shut_for_s = _a_night_and_a_wake(
        monkeypatch, scope, 8, network_down_s=5.0, spacing_s=spacing_s)
    assert answered <= _old_rules_answer_after_the_wake(shut_for_s, 5.0)
    assert answered == 60.0


# ------------------------------------------- the quiet-run rule, on a fake clock
def _a_ladder_on_a_fake_clock(scope: str, failure=_dns, first=None):
    """``(clock, ask, wait_out)`` for one breaker. ``ask()`` sends the one request
    a cycle sends (``first`` is the failure the first three get, ``failure`` every
    later one); ``wait_out()`` advances the clock a second at a time until the
    breaker is closed and returns the seconds it took. Three requests have been
    asked, so the breaker is open on its first rung."""
    clock = _Clock()
    def script(n, c):
        return first() if first is not None and n <= 3 else failure()

    if scope == "chain":
        api = _Api(clock, script, cost_s=0.0)
        q = _reader(api, clock)
        ask, reason = (lambda: q.snapshot(_symbols(20))), q.breaker_reason
    else:
        market = _Market(clock, script, cost_s=0.0)
        q = _bar_reader(market, clock)
        ask, reason = (lambda: _fetch(q)), q.bar_breaker_reason

    def wait_out() -> float:
        waited = 0.0
        while reason() is not None:
            clock.t += 1.0
            waited += 1.0
        return waited

    for _ in range(3):
        ask()
    assert reason() is not None, "three failures must open the breaker"
    return clock, ask, wait_out


def _climb(clock, ask, wait_out, rungs: int) -> list[float]:
    """Wait out the cooldown and probe, ``rungs`` times: the awake ladder."""
    waits = []
    for _ in range(rungs):
        waits.append(wait_out())
        ask()
    return waits


@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_silence_longer_than_a_cooldown_and_two_cycles_did_not_end_the_run_one_second_early(scope):
    """The boundary, both sides, on a ladder that has climbed 30, 60, 120 s (the
    next rung is 240 s, the one after 480 s, cut to the old rule's own deadline).
    A failure exactly :data:`QUIET_RUN_GAP_S` after the last one is still the same
    run and takes the next rung from where the climb is; one second more is a new
    run, which takes the FIRST rung (30 s) from ONE request, not three: the
    breaker is still half open."""
    gap = wq.QUIET_RUN_GAP_S
    for idle, expected in ((gap, 480.0), (gap + 1.0, 30.0)):
        clock, ask, wait_out = _a_ladder_on_a_fake_clock(scope)
        assert _climb(clock, ask, wait_out, 3) == [30.0, 60.0, 120.0]
        clock.t += idle
        ask()                                # the probe after the silence
        assert wait_out() == expected, (
            f"{scope}: after a silence of {idle:.0f} s the next cooldown was not "
            f"{expected:.0f} s")


@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_one_failed_probe_after_a_sleep_reopened_the_breaker_at_once(scope):
    """The failure COUNT outlives the quiet run: a breaker that ran out while the
    Mac slept is half open, so ONE failed probe opens it again at once. A run that
    forgot its count would grant three more requests into a network that is
    still down, on every wake."""
    clock, ask, wait_out = _a_ladder_on_a_fake_clock(scope)
    _climb(clock, ask, wait_out, 2)
    clock.t += 3 * 3600.0
    ask()                                    # ONE request after the sleep
    assert wait_out() > 0.0, "one failed probe after a sleep did not re-open it"


@pytest.mark.parametrize("quiet", ["bars", "chain"])
def test_a_silence_ended_the_chain_run_but_not_the_bars_run_of_the_same_reader(quiet):
    """Per breaker. The reader keeps two breakers; the chain failing every minute
    says nothing about a bars breaker that went quiet for 40 minutes, and the
    reverse. One shared timestamp hid the silence of whichever breaker was
    quieter behind the other's activity."""
    clock = _Clock()
    api = _Api(clock, lambda n, c: _dns(), cost_s=0.0)
    market = _Market(clock, lambda n, c: _dns(), cost_s=0.0)
    q = WebullQuotes(app_key="k", app_secret="s")
    q._api, q._market_api = api, market
    q._clock, q._wall_clock = clock, clock.wall
    breakers = {"chain": (lambda: q.snapshot(_symbols(20)), q.breaker_reason),
                "bars": (lambda: _fetch(q), q.bar_breaker_reason)}
    for ask, _ in breakers.values():
        for _ in range(3):
            ask()
    for step in (30.0, 60.0, 120.0):         # both ladders climb to the 240 s rung
        clock.t += step
        for ask, _ in breakers.values():
            ask()
    active = breakers["chain" if quiet == "bars" else "bars"]
    ask_silent, reason_silent = breakers[quiet]
    for _ in range(40):                      # 40 minutes: the other one keeps asking
        clock.t += 60.0
        active[0]()
    assert reason_silent() is None, "the silent breaker should have run out"
    ask_silent()                             # its first failure in 40 minutes
    cooldown = 0.0
    while reason_silent() is not None:
        clock.t += 1.0
        cooldown += 1.0
    assert cooldown == 30.0, (
        f"the {quiet} breaker was silent for 40 minutes and its next cooldown "
        f"was {cooldown:.0f} s, not the first rung: the other breaker's "
        "failures hid its silence")


@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_request_in_flight_when_the_lid_closed_failed_into_a_fresh_run(scope):
    """A request SENT before the sleep and failing after it (the socket dies when
    the Mac wakes) is recorded long after the previous failure. Its send time is
    before the old rule's cut-off, which is KEPT across a quiet run (Opus review of
    9a15cc4, B1: it is the flat rule's own deadline, not evidence about the
    network), so it reads as the O-B 'straddle' and holds the breaker
    :data:`STRADDLE_HOLD_S` = 15 s. The ladder position and the failure kinds of the
    run before it are forgotten, but the hold is the straddle's, shorter than a
    first rung and over before the next 60 s cycle."""
    clock = _Clock()
    fall_asleep = {"on": False}

    def script(n, c):
        if fall_asleep["on"]:
            fall_asleep["on"] = False
            c.t += 5000.0                    # the lid shut mid-request
        return _dns()

    if scope == "chain":
        q = _reader(_Api(clock, script, cost_s=0.0), clock)
        ask, reason = (lambda: q.snapshot(_symbols(20))), q.breaker_reason
    else:
        q = _bar_reader(_Market(clock, script, cost_s=0.0), clock)
        ask, reason = (lambda: _fetch(q)), q.bar_breaker_reason
    for _ in range(3):
        ask()                                # open at t=0: the cut-off is t=900
    clock.t = 100.0                          # sent while the cut-off is still ahead
    fall_asleep["on"] = True
    ask()                                    # recorded at t=5100
    assert reason() is not None
    waited = 0.0
    while reason() is not None:
        clock.t += 1.0
        waited += 1.0
    assert waited == wq.STRADDLE_HOLD_S, (
        f"{scope}: a request in flight across a sleep held the breaker "
        f"{waited:.0f} s, not the {wq.STRADDLE_HOLD_S:.0f} s straddle hold")


@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_5xx_from_before_a_sleep_made_the_wake_probes_dns_miss_cost_fifteen_minutes(scope):
    """The kinds belong to the run. A 5xx three hours ago (a flat 900 s breaker)
    followed by a sleep and then a DNS miss on the first probe of the wake was
    read as a MIXED run (unknown is conservative), so the wake cost 900 s; the
    5xx says nothing about the network now. The DNS miss alone takes 30 s."""
    clock, ask, wait_out = _a_ladder_on_a_fake_clock(scope, failure=_dns,
                                                     first=_server_error)
    assert wait_out() == BREAKER_COOLDOWN_S, "a 5xx run must still cost 900 s"
    clock.t += 3 * 3600.0
    ask()                                    # the first probe of the wake: DNS
    assert wait_out() == 30.0, (
        f"{scope}: a DNS miss after a sleep was judged against a 5xx from three "
        "hours before it")


@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_5xx_after_a_sleep_still_cost_the_full_cooldown(scope):
    """The conservative side is untouched: a 5xx IN the new run is a 5xx. The
    quiet-run rule forgets the old kinds, never the new failure's own."""
    clock, ask, wait_out = _a_ladder_on_a_fake_clock(scope, failure=_server_error)
    wait_out()
    clock.t += 3 * 3600.0
    ask()
    assert wait_out() == BREAKER_COOLDOWN_S


@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_429_after_a_long_silence_still_holds_900_s(scope):
    """A 429 means STOP and keeps exactly 900 s, whatever came before."""
    clock, ask, wait_out = _a_ladder_on_a_fake_clock(scope, failure=_rate_limited)
    clock.t += 3 * 3600.0
    ask()
    assert wait_out() == BREAKER_COOLDOWN_S


def _first_delivery_after_a_silence(scope: str, kind: str, *, old: bool) -> float:
    """The first time at or after t=3000 that a request is ANSWERED, for the new
    reader (``old=False``) or for the pre-O-B flat rule (``old=True``), on one
    venue timeline and one request grid.

    The shape: timeouts at 0, 60 and 120 (the third opens the breaker; the new
    reader's cut-off, the flat rule's deadline, is 900 s later); an answer at 180,
    which only a ladder probe could receive, so the flat rule never sees it and
    its count stays at three; then NO request for 2,820 s (the closed session, a
    loop stall, a sleep: far more than ``QUIET_RUN_GAP_S``); then ``kind`` at
    3000, 3060 and 3120; the venue is healthy again from 3500. One request a
    cycle on a 60 s grid, no cost in fake seconds, so every number is exact."""
    clock = _Clock()
    venue = _Venue(clock, [(150.0, "timeout"), (2999.0, "ok"), (3500.0, kind)],
                   scope="bars" if scope == "bars" else "host",
                   timeout_s=0.0, err_cost=0.0)
    if old:
        rule = _OldRule(clock, venue)
        endpoint = "bars" if scope == "bars" else "stock"
        def ask() -> bool:
            return bool(rule.call(endpoint))
    else:
        q = _reader(venue, clock)
        if scope == "bars":
            def ask() -> bool:
                return q.stock_bars_fetch("TSLA", 200, now=_CLOSE) is not None
        else:
            def ask() -> bool:
                return q.stock_snapshot("TSLA") is not None
    grid = [0.0, 60.0, 120.0, 180.0] + [3000.0 + 60.0 * k for k in range(30)]
    for t in grid:
        clock.t = max(clock.t, t)
        if ask() and t >= 3000.0:
            return t
    raise AssertionError(f"{scope}/{kind}: never answered again")


@pytest.mark.parametrize("kind", ["503", "401", "rt"],
                         ids=["5xx", "401", "unclassified"])
@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_503s_after_a_silence_were_held_from_their_third_failure_not_rearmed_from_their_first(
        scope, kind):
    """Opus review of 9a15cc4, B1. The quiet-run rule forgot the old rule's
    CUT-OFF along with the ladder. The cut-off is not evidence about the network
    (that is what a quiet run forgets); it is the old flat rule's own deadline, the
    thing that makes the build "never later than the old rule". An answer sent
    BEFORE the cut-off (a ladder probe) leaves it standing, so after a silence the
    first failure SENT at or after it re-arms it to that failure + 900 s, exactly
    as the flat rule re-opens at once. Clearing it meant nothing re-armed: a 5xx, a
    401 or an unclassified error held the breaker from its THIRD failure, 120 s
    (two cycles) longer than the flat rule and than main, chain and bars alike.

    Here the flat rule re-opens at 3000 for 900 s and its next probe, at 3900,
    meets a healthy venue; the build must ask at the same cycle, not at 4020."""
    flat = _first_delivery_after_a_silence(scope, kind, old=True)
    assert flat == 3900.0, "the reference model of the flat rule moved"
    built = _first_delivery_after_a_silence(scope, kind, old=False)
    assert built <= flat, (
        f"{scope}/{kind}: the first answer after the silence came at t={built:.0f}, "
        f"the flat rule's at t={flat:.0f}: the quiet-run rule dropped the cut-off "
        "and the breaker was held from the third failure instead of re-armed "
        "from the first")


def test_run_went_quiet_is_strict_and_knows_nothing_before_the_first_failure():
    quiet = wq.run_went_quiet
    gap = wq.QUIET_RUN_GAP_S
    assert quiet(10_000.0, None) is False, "no failure yet is not a quiet run"
    assert quiet(1000.0 + gap, 1000.0) is False, "exactly the gap is one run"
    assert quiet(1000.0 + gap + 0.001, 1000.0) is True
    assert quiet(900.0, 1000.0) is False, "a clock that read earlier is not a gap"


def test_the_quiet_gap_covers_the_longest_probe_interval_of_a_persistent_outage():
    """In a persistent outage the longest silence between two recorded failures is
    a flat cooldown, the wait for the next 60 s cycle and a slow chain stage
    (``STRADDLE_HOLD_S`` stands for it). A gap shorter than that makes an awake
    outage restart its ladder at 30 s every quarter hour."""
    assert wq.QUIET_RUN_GAP_S > BREAKER_COOLDOWN_S + 60.0 + wq.STRADDLE_HOLD_S


@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_persistent_outage_probing_every_quarter_hour_was_taken_for_a_sleep(scope):
    """Three awake hours of DNS errors, 60 s cycles whose request lands anywhere
    from 0 to 12 s into the cycle (a slow chain stage). After the ladder's climb
    the probes are a flat cooldown plus the wait for the next cycle apart: 900 to
    972 s. None of those silences may look like a sleep, or the ladder would restart
    at 30 s and send a probe every cycle for the next five."""
    clock = _Clock()
    if scope == "chain":
        api = _Api(clock, lambda n, c: _dns(), cost_s=0.0)
        q = _reader(api, clock)
        ask, sent = (lambda: q.snapshot(_symbols(20))), api
    else:
        market = _Market(clock, lambda n, c: _dns(), cost_s=0.0)
        q = _bar_reader(market, clock)
        ask, sent = (lambda: _fetch(q)), market
    for minute in range(3 * 60):
        clock.t = minute * 60.0 + (minute * 7) % 13
        ask()
    gaps = [b - a for a, b in zip(sent.times, sent.times[1:], strict=False)]
    first_flat = next((i for i, g in enumerate(gaps) if g >= BREAKER_COOLDOWN_S),
                      len(gaps))
    flat = gaps[first_flat:]
    assert first_flat <= 8 and len(flat) >= 8, (
        f"{scope}: the outage never settled on flat probes: {gaps}")
    assert min(flat) >= BREAKER_COOLDOWN_S, (
        f"{scope}: a probe went out {min(flat):.0f} s after the last one in a "
        "persistent outage: a quarter-hour silence was taken for a sleep and the "
        f"ladder restarted (gaps {[round(g) for g in gaps]})")


@pytest.mark.parametrize("scope", ["chain", "bars"])
def test_a_probe_971_seconds_after_the_last_failure_was_still_the_same_run(scope):
    """The longest silence an awake outage produces: the flat cooldown, the wait
    for the next 60 s cycle (this probe lands at the start of the NEXT one) and a
    slow chain stage (11 s). It is one probe interval of one run, so the next
    cooldown is still the flat 900 s and the ladder is not back at 30 s."""
    clock, ask, wait_out = _a_ladder_on_a_fake_clock(scope)
    assert _climb(clock, ask, wait_out, 5) == [30.0, 60.0, 120.0, 240.0, 450.0]
    assert wait_out() == BREAKER_COOLDOWN_S  # the flat rung
    clock.t += 71.0                          # 900 + 71: the probe is late
    ask()
    assert wait_out() == BREAKER_COOLDOWN_S, (
        f"{scope}: a probe 971 s after the last failure was taken for a sleep")
