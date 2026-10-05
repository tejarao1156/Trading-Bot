"""Group O-B, round 2: the tests the author's own mutation survey asked for.

Round 1 was refused three times by reviewers who each found one more decorative
test. This round the AUTHOR mutated every comparison, boolean, arithmetic
operator and numeric constant in the new code of ``webull_quotes.py`` (107
mutants) and ran the O-B tests plus the quotes and bar-reader contract tests
against each. Twenty-five survived; the tests below were written to kill them.
The round-2 file claimed each was "named, with its reason, in the commit message":
none was (second review of 9600089, concern C-survivors), so the claim is gone and
the record is the round-3 survey that follows, which re-ran every mutant.

Round 3 ran the survey again over the code the cut-off rewrite added or changed
(80 mutants: every comparison operator, boolean operator and constant, arithmetic
operator, numeric constant and min/max in the lines changed against base_tsla; run
against the O-B tests plus the quotes and bar-reader contract tests; the module is
unparsed and re-run unmodified first, as the identity mutant, and passes). 76 were
killed. 4 survived; two of those are killed since by the last test in this file, and
the other two cannot change what the reader does:

* ``STRADDLE_HOLD_S = 15.0`` -> ``16.0``: any hold between the chain stage's
  longest remainder (``BUDGET_S`` 9 + ``READ_TIMEOUT_S`` 3 = 12 s) and half a cycle
  behaves identically; ``test_the_straddle_hold_covers_the_chain_budget_and_ends_
  inside_the_cycle`` pins the bounds, not the constant.
* ``2.0 ** min(max(openings, 0), 16)`` -> ``17``: 30 * 2**16 and 30 * 2**17 are both
  far above the 900 s ceiling, so the ``min`` returns 900 either way. The clamp only
  keeps the power from overflowing after a thousand openings.
* (killed since) the symbol count ``1`` -> ``2`` in the ``list_contracts`` and
  ``stock_snapshot`` failure calls: it only fills the "failed for N symbol(s)" log
  line, which ``test_a_failed_listing_and_a_failed_stock_print_logged_one_symbol``
  now pins.

Pure: fake clients, a fake clock, no network, no sleeping.
"""
from __future__ import annotations

import logging

import pytest

from tbot.data.webull_quotes import classify_failure
from tests.test_the_open_time_breaker import (
    _bar_reader,
    _Clock,
    _fetch,
    _Market,
    _server_error,
    _symbols,
    _timeout,
    _two_endpoint_reader,
    _TwoEndpoints,
)


# ------------------------------------------------------------------ the classifier
def test_a_requests_timeout_type_that_is_not_a_timeouterror_was_not_recognised():
    """``requests.ReadTimeout`` / ``ConnectTimeout`` and urllib3's timeout errors do
    NOT derive from the builtin ``TimeoutError``; the classifier must still call
    them timeouts. A subclass of an unrelated name stays the conservative case."""
    for name in ("ReadTimeout", "ConnectTimeout", "ReadTimeoutError",
                 "ConnectTimeoutError", "Timeout"):
        assert classify_failure(type(name, (Exception,), {})()) == "timeout", name
    assert classify_failure(TimeoutError()) == "timeout"
    assert classify_failure(type("TimeoutLike", (Exception,), {})()) == "unclassified"


def test_the_five_hundred_boundaries_of_a_server_error_were_off_by_one():
    class Status(Exception):
        def __init__(self, status):
            super().__init__()
            self.http_status = status

    assert classify_failure(Status(429)) == "rate_limit"
    assert classify_failure(Status(500)) == "server"
    assert classify_failure(Status(599)) == "server"
    assert classify_failure(Status(499)) == "unclassified"
    assert classify_failure(Status(600)) == "unclassified"
    assert classify_failure(Status(404)) == "unclassified"


# ------------------------------------------ the shared breaker's other endpoints
def test_every_batch_of_a_snapshot_was_asked_from_the_first_symbol(caplog):
    """The loop that chunks a snapshot starts at the first symbol, and the breaker
    closing is logged once it answers again."""
    caplog.set_level(logging.INFO, logger="tbot.data.webull_quotes")
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: _timeout() if n <= 3 else None,
                          option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    q.snapshot(_symbols(60))                         # three timeouts: it opens
    clock.t = 31.0
    assert len(q.snapshot(_symbols(20))) == 1         # the probe answers
    assert caplog.text.count("answered again; breaker closed") == 1
    symbols = _symbols(40)
    got = q.snapshot(symbols)
    assert sorted(got) == sorted([symbols[0], symbols[20]]), sorted(got)
    assert caplog.text.count("answered again; breaker closed") == 1, (
        "the breaker was reported closed again though it had not been open")


def test_the_stock_endpoint_never_forgot_its_climb_after_an_answer():
    """An endpoint's own answer clears its escalation: the next burst starts at
    30 s again. (A default of ``forget=False`` on the stock path kept the climb for
    ever.)"""
    clock = _Clock()
    fail = {1, 2, 3, 4, 6, 7, 8}                    # call 5 answers
    venue = _TwoEndpoints(clock, stock=lambda n: _timeout() if n in fail else None)
    q = _two_endpoint_reader(venue, clock)
    for _ in range(3):
        q.stock_snapshot("TSLA")                     # opens at 30 s
    clock.t += 31.0
    q.stock_snapshot("TSLA")                         # fails: second opening, 60 s
    clock.t += 61.0
    assert q.stock_snapshot("TSLA") is not None      # answers: the climb is forgotten
    for _ in range(3):
        q.stock_snapshot("TSLA")                     # a fresh burst
    t = clock.t
    clock.t = t + 29.0
    assert q.breaker_reason() is not None
    clock.t = t + 31.0
    assert q.breaker_reason() is None, "the stock climb survived its own answer"


def test_the_listing_endpoint_never_forgot_its_climb_after_an_answer():
    clock = _Clock()
    fail = {1, 2, 3, 4, 6, 7, 8}
    venue = _TwoEndpoints(clock, listing=lambda n: _timeout() if n in fail else None)
    q = _two_endpoint_reader(venue, clock)
    for _ in range(3):
        q.list_contracts("TSLA")
    clock.t += 31.0
    q.list_contracts("TSLA")
    clock.t += 61.0
    assert q.list_contracts("TSLA") is not None
    for _ in range(3):
        q.list_contracts("TSLA")
    t = clock.t
    clock.t = t + 31.0
    assert q.breaker_reason() is None, "the listing climb survived its own answer"


def test_a_failed_batch_followed_by_an_answer_forgot_the_endpoints_climb():
    """Batch one times out and the LAST batch answers: that snapshot did not fully
    answer, so the option endpoint keeps its climb (the next burst waits 60 s, not
    30). Only a snapshot whose every batch answered forgets."""
    clock = _Clock()
    fail = {1, 2, 3, 4, 6, 7, 8}                     # call 5 (the last batch) answers
    venue = _TwoEndpoints(clock, option=lambda n: _timeout() if n in fail else None,
                          option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    q.snapshot(_symbols(60))                         # calls 1-3: opens at 30 s
    clock.t += 31.0
    assert q.stock_snapshot("TSLA") is not None      # the probe closes the breaker
    q.snapshot(_symbols(40))                         # call 4 times out, call 5 answers
    assert len(venue.option_times) == 5
    q.snapshot(_symbols(60))                         # calls 6-8: a fresh burst of three
    t = clock.t
    clock.t = t + 31.0
    assert q.breaker_reason() is not None, (
        "a snapshot with a failed batch forgot the option endpoint's climb")
    clock.t = t + 61.0
    assert q.breaker_reason() is None


# ------------------------------------------------------- the run's cut-off instant
def test_a_cut_off_from_a_finished_outage_made_a_fresh_burst_wait_the_full_cooldown():
    """The cut-off belongs to ONE run of timeouts. When the endpoint has answered,
    the run is over: a transient burst two hours later is a new run and waits 30 s,
    not the 900 s a stale cut-off would give it."""
    clock = _Clock()
    fail = {1, 2, 3, 5, 6, 7}                        # call 4 answers
    venue = _TwoEndpoints(clock, option=lambda n: _timeout() if n in fail else None,
                          option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    q.snapshot(_symbols(60))                         # t=0: the run opens
    clock.t = 31.0
    assert len(q.snapshot(_symbols(20))) == 1        # answered: the run is over
    clock.t = 7200.0
    q.snapshot(_symbols(60))                         # a new burst of three
    clock.t = 7200.0 + 31.0
    assert q.breaker_reason() is None, (
        "a cut-off from a run that ended two hours ago lengthened a new burst")


def test_a_cut_off_outlived_the_flat_rules_probe_moment_after_a_healthy_answer():
    """The listing times out three times at t=0 and is then served from its cache
    for hours (so it never answers or fails again). A healthy stock print at
    EXACTLY t=900 s is what would have closed the old breaker, and ends the run. A
    transient stock burst at t=1000 is a new run: 30 s, not 900."""
    clock = _Clock()
    stock_fails = {2, 3, 4}                          # call 1 answers, 2-4 time out
    venue = _TwoEndpoints(clock, listing=lambda n: _timeout(),
                          stock=lambda n: _timeout() if n in stock_fails else None)
    q = _two_endpoint_reader(venue, clock)
    for _ in range(3):
        q.list_contracts("TSLA")                     # opens at 30 s, listing climb = 1
    clock.t = 900.0
    assert q.stock_snapshot("TSLA") is not None      # the run is over at exactly 900
    clock.t = 1000.0
    for _ in range(3):
        q.stock_snapshot("TSLA")                     # a transient burst
    clock.t = 1031.0
    assert q.breaker_reason() is None, (
        "a stale cut-off turned a transient stock burst into a 900 s cooldown")


# ------------------------------------------------------------ the bars breaker's climb
def _bars_waits(q, clock, n):
    waits = []
    for _ in range(n):
        waited = 0.0
        while q.bar_breaker_reason() is not None:
            clock.t += 1.0
            waited += 1.0
        waits.append(waited)
        _fetch(q)
    return waits


def test_the_bars_cooldown_doubled_and_was_cut_at_the_first_opening_plus_900():
    """30, 60, 120, 240, then 450 (the 480 cut to the first opening + 900), then
    the flat 900 from every failure at or after that moment."""
    clock = _Clock()
    q = _bar_reader(_Market(clock, lambda n, c: _timeout()), clock)
    for _ in range(3):
        _fetch(q)                                    # opens
    assert _bars_waits(q, clock, 8) == [30.0, 60.0, 120.0, 240.0, 450.0,
                                        900.0, 900.0, 900.0]


def test_a_bars_answer_forgot_the_climb_and_the_failure_count(caplog):
    caplog.set_level(logging.INFO, logger="tbot.data.webull_quotes")
    clock = _Clock()
    healthy = {"on": False}
    q = _bar_reader(_Market(clock, lambda n, c: None if healthy["on"] else _timeout()),
                    clock)
    for _ in range(3):
        _fetch(q)
    assert "bars 3 consecutive timeouts" in caplog.text
    assert "not asking again for 30s" in caplog.text
    clock.t += 31.0
    _fetch(q)                                        # second opening, 60 s
    assert "not asking again for 60s" in caplog.text
    clock.t += 61.0
    healthy["on"] = True
    assert _fetch(q) is not None                     # answers: closed, forgotten
    assert "bars" in caplog.text and "closed" in caplog.text
    healthy["on"] = False
    _fetch(q)
    _fetch(q)
    assert q.bar_breaker_reason() is None, (
        "an answer left a failure behind: two timeouts opened the breaker")
    _fetch(q)                                        # the third: opens at 30 s
    t = clock.t
    clock.t = t + 31.0
    assert q.bar_breaker_reason() is None
    _fetch(q)                                        # a failed probe: the SECOND opening
    t = clock.t
    clock.t = t + 59.0
    assert q.bar_breaker_reason() is not None, "the second opening was not 60 s"
    clock.t = t + 61.0
    assert q.bar_breaker_reason() is None


@pytest.mark.parametrize("kind", ["failures", "timeouts"])
def test_the_opening_cause_named_what_actually_opened_it(caplog, kind):
    caplog.set_level(logging.INFO, logger="tbot.data.webull_quotes")
    clock = _Clock()
    # "failures" is a 503: a connection error ("Name or service not known") is a
    # transient kind since BRK-CONN and is named separately, in
    # test_the_breaker_survives_sleep_and_dns.py.
    exc = _timeout() if kind == "timeouts" else _server_error()
    q = _bar_reader(_Market(clock, lambda n, c: exc), clock)
    for _ in range(3):
        _fetch(q)
    assert f"bars 3 consecutive {kind}" in caplog.text
    assert q.bar_breaker_reason() is not None
    assert f"3 consecutive {kind}" in q.bar_breaker_reason()


def test_a_failed_listing_and_a_failed_stock_print_logged_one_symbol(caplog):
    """The symbol count of a failed single-symbol read is 1: the listing and the
    stock print are one request each (round 3 survey, survivors 73 and 74)."""
    caplog.set_level(logging.WARNING, logger="tbot.data.webull_quotes")
    clock = _Clock()
    venue = _TwoEndpoints(clock, option=lambda n: None, option_cost_s=0.0)
    q = _two_endpoint_reader(venue, clock)
    venue.stock = lambda n: _timeout()
    venue.listing = lambda n: _timeout()
    q.stock_snapshot("TSLA")
    q.list_contracts("TSLA")
    assert caplog.text.count("snapshot failed for 1 symbol(s)") == 2, caplog.text
