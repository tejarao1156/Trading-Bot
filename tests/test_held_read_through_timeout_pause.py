"""Row 19 of the plan (HELD-READ-THROUGH-PAUSE, 21 Nov 2026): the held-contract read goes through a
shared pause that a run of TIMEOUTS alone opened.

THE MISTAKE. On 19 and 20 Nov the in-cycle held read (HELD-WATCH-ACT) was wanted 49 times and sent
6 times. All 43 skips had an open shared pause as the reason, each opened by "N consecutive
timeouts" with 5 to 29 s left. At 12:02:34 ET on 19 Nov a skip was followed two seconds later by a
manual Sell priced off a quote 119 s old. ``held_hold_reason`` held for ANY open shared breaker.

THE RULE (Q11 part P2, plan line 60). The held read may go while the shared breaker is open only
because of timeouts. A run that held a connection error (DNS, refused, reset), a 5xx, a 401, an
unclassified failure or a 429 keeps today's rule: the read stays shut. The watch breaker still
applies. A held answer or a held timeout never touches the shared count, the deadline, the cut-off
or the ladder, so R4's send-order counting and the 429's 900 s are what they were.

Every test is named after a way this could have been built wrong. No network, no sleeping: the
client is a fake and the clock is a fake (the helpers of ``test_the_open_time_breaker.py``).
"""
from __future__ import annotations

import ast
import logging
import re
import threading
from pathlib import Path

import pytest

import tbot.data.webull_quotes as wq
from tbot.data.webull_held_read import HeldReader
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

HELD_LINE = ("webull quotes: held request for %d symbol(s) sent through a timeout-only pause "
             "(%.0fs of it left); only the held path counts its outcome")


class _Unclassified(Exception):
    """A venue answer with a status that is neither 429 nor 5xx (a 401): ``unclassified``."""

    def __init__(self):
        super().__init__("HTTP Status: 401")
        self.http_status = 401


def _quotes(script, *, cost_s: float = 0.0, t: float = 100.0):
    clock = _Clock(t=t)
    api = _Api(clock, script, cost_s=cost_s)
    return _reader(api, clock), api, clock


def _scan_fail(q: wq.WebullQuotes, *excs: BaseException) -> None:
    """Settle scan attempts in SEND order, as R4's dispatcher does."""
    for exc in excs:
        q.settle_snapshot_attempt(
            wq.SnapshotAttempt(1, q._clock(), {}, exc, wq.classify_failure(exc)))


def _shared(q: wq.WebullQuotes) -> tuple:
    """Everything the scan's breaker keeps: what a held read must not move."""
    return (q._failures, q._open_until, q._cutoff, dict(q._openings),
            frozenset(q._non_timeout_sources), frozenset(q._connection_sources),
            q._last_failure_at)


def _three_timeouts(q: wq.WebullQuotes) -> None:
    _scan_fail(q, _timeout(), _timeout(), _timeout())


# ============================================================ the shape of 19 and 20 Nov
def test_the_held_read_was_skipped_through_a_timeout_only_pause():
    """Three scan timeouts in send order open the shared pause for 30 s. The exit stage runs 5 to
    29 s into it. The held read must go: one request, answered."""
    q, api, clock = _quotes(lambda n, c: None)
    _three_timeouts(q)
    assert q.breaker_reason() is not None, "three timeouts must open the shared pause"
    assert q._open_transient is True, "a pure run of timeouts was not marked as one"
    clock.t += 5.0
    assert q.held_hold_reason() is None, "the held read was held by a pause that timeouts alone opened"
    got = q.held_snapshot(_symbols(1))
    assert len(got) == 1 and len(api.times) == 1


def test_a_held_request_through_a_pause_sent_more_than_one_request():
    """One held read is ONE request, even through a pause (no retry, no second batch)."""
    q, api, clock = _quotes(lambda n, c: _timeout() if n == 1 else None, cost_s=3.0)
    _three_timeouts(q)
    clock.t += 1.0
    assert q.held_snapshot(_symbols(5)) == {}
    assert len(api.times) == 1, "a failed held request was asked again in the same call"
    held = HeldReader(q, _Limiter(), max_age_s=30.0)
    result = held([_symbols(1)[0]])
    assert result.requests <= 1


class _Limiter:
    """A window with room; counts what the reader records."""

    def __init__(self):
        self.recorded = 0

    def remaining(self, now):
        return 100

    def record(self, now):
        self.recorded += 1


def test_the_held_reader_asked_twice_for_one_read_through_a_pause():
    """``HeldReader`` checks the gate, counts the request on the shared window, then the reader
    checks the gate again before it sends. Through a pause: exactly one request, one count."""
    q, api, clock = _quotes(lambda n, c: None)
    _three_timeouts(q)
    clock.t += 2.0
    limiter = _Limiter()
    result = HeldReader(q, limiter, max_age_s=30.0)([_symbols(1)[0]])
    assert result.skipped is None and result.requests == 1
    assert limiter.recorded == 1 and len(api.times) == 1


# ============================================================ row 60: connection errors
def test_a_connection_error_pause_was_read_as_a_timeout_pause(caplog):
    """Plan line 60: connection errors do not count as timeouts. ``only_timeouts`` in this module
    means "only the transient kinds" and INCLUDES connection errors (BRK-CONN), so a build that
    tested it alone would do the opposite of row 60. A run of timeout, timeout, DNS error opens a
    pause whose head reads "3 consecutive failures"; the held read stays shut."""
    q, api, _clock = _quotes(lambda n, c: None)
    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_quotes"):
        _scan_fail(q, _timeout(), _timeout(), _dns())
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "3 consecutive failures against" in text and "consecutive timeouts" not in text
    assert q.breaker_reason() is not None
    assert q._open_transient is False
    assert q.held_hold_reason() == q.breaker_reason()
    assert q.held_snapshot(_symbols(1)) == {} and api.times == []


def test_a_connect_timeout_was_read_as_a_connection_error():
    """A connect timeout says "timed out": the classifier calls it a timeout, so a run of them is a
    timeout-only pause. Only DNS, refused and reset are connection errors."""
    from tests.test_the_open_time_breaker import _connect_timeout

    q, _api, _clock = _quotes(lambda n, c: None)
    _scan_fail(q, _connect_timeout(), _connect_timeout(), _connect_timeout())
    assert q._open_transient is True and q.held_hold_reason() is None


# ============================================================ a 429, a 5xx, anything else
def test_a_429_inside_a_timeout_pause_kept_the_held_read_shut():
    """The venue said stop. The held request met a 429 inside a 30 s timeout pause: the shared
    breaker is now 900 s, the flag is False, and a second held read sends nothing."""
    q, api, clock = _quotes(lambda n, c: _rate_limited() if n == 1 else None)
    _three_timeouts(q)
    clock.t += 2.0
    assert q.held_hold_reason() is None
    assert q.held_snapshot(_symbols(1)) == {} and len(api.times) == 1
    assert q._open_transient is False, "a 429 left the pause marked as a timeout pause"
    assert q._open_until - clock.t > wq.BREAKER_COOLDOWN_S - 5.0, "the 429 did not hold 900 s"
    assert q.held_hold_reason() is not None
    assert q.held_snapshot(_symbols(1)) == {} and len(api.times) == 1
    assert q.snapshot_attempt(_symbols(5)).sent_at is None, "the scan was sent behind the 429"


def test_a_429_from_the_scan_inside_a_timeout_pause_closed_nothing():
    """A scan probe that meets a 429 re-opens for 900 s and clears the flag, so the held read is
    refused for the whole 900 s."""
    q, _api, clock = _quotes(lambda n, c: None)
    _three_timeouts(q)
    clock.t += 31.0
    _scan_fail(q, _rate_limited())
    assert q._open_transient is False
    for dt_s in (1.0, 100.0, 700.0):
        clock.t += dt_s
        assert q.held_hold_reason() is not None


@pytest.mark.parametrize("exc_factory", [_server_error, _Unclassified], ids=["5xx", "401"])
def test_a_5xx_or_an_unclassified_pause_was_read_as_transient(exc_factory):
    """A pause opened by a 5xx or a 401 (or by a run that held one) is the venue answering and
    refusing, not a slow host. The held read stays shut. A held request that meets one inside a
    timeout pause makes it a full-cooldown pause and clears the flag."""
    q, api, clock = _quotes(lambda n, c: None)
    _scan_fail(q, _timeout(), _timeout(), exc_factory())
    assert q._open_transient is False and q.held_hold_reason() is not None
    assert q.held_snapshot(_symbols(1)) == {} and api.times == []

    q, api, clock = _quotes(lambda n, c: exc_factory() if n == 1 else None)
    _three_timeouts(q)
    clock.t += 2.0
    assert q.held_hold_reason() is None
    q.held_snapshot(_symbols(1))
    assert q._open_transient is False
    assert q._open_until - clock.t > 800.0, "the refusal was held only a short while"
    assert q.held_snapshot(_symbols(1)) == {} and len(api.times) == 1


def test_a_probe_that_met_a_5xx_left_the_pause_marked_as_timeouts():
    """A transient pause re-opens when its probe fails again. A timeout probe keeps the flag; a 5xx
    probe clears it."""
    q, _api, clock = _quotes(lambda n, c: None)
    _three_timeouts(q)
    clock.t += 31.0
    _scan_fail(q, _timeout())
    assert q._open_transient is True and q.held_hold_reason() is None
    clock.t += 61.0
    _scan_fail(q, _server_error())
    assert q._open_transient is False and q.held_hold_reason() is not None


def test_an_unknown_cause_pause_let_the_held_read_through():
    """A deadline nobody set through ``_record_failure`` (a test, a future writer) has no flag. The
    default is shut: unknown is not a licence to ask."""
    q, api, clock = _quotes(lambda n, c: None)
    q._open_until = clock.t + 100.0
    assert q._open_transient is False
    assert q.held_hold_reason() == q.breaker_reason()
    assert q.held_snapshot(_symbols(1)) == {} and api.times == []


def test_a_straddle_hold_was_read_as_a_timeout_pause():
    """A request sent before the cut-off and recorded after it holds the breaker 15 s without an
    opening (``failures < 3``). It is not a transient opening: the flag is False."""
    q, _api, clock = _quotes(lambda n, c: None)
    _three_timeouts(q)                                   # opening at 100, cut-off 1000
    clock.t = 995.0
    q._record_success("snapshot", forget=True, sent=q._clock())    # closes; the cut-off survives
    assert q._failures == 0 and q._cutoff == 1000.0
    clock.t = 1001.0
    q._record_failure(_timeout(), 1, "snapshot", sent=995.5)       # straddles the cut-off
    assert q.breaker_reason() is not None and q._failures == 1
    assert q._open_transient is False and q.held_hold_reason() is not None


# ============================================================ what the held request does to R4
def test_a_held_read_success_closed_the_shared_breaker():
    """A held ANSWER closes the watch breaker only. Failures, deadline, cut-off, openings, both
    mark sets and the flag are what they were: R4's counting is not touched."""
    q, _api, clock = _quotes(lambda n, c: None)
    _three_timeouts(q)
    clock.t += 3.0
    before, flag = _shared(q), q._open_transient
    assert len(q.held_snapshot(_symbols(1))) == 1
    assert _shared(q) == before and q._open_transient is flag is True
    assert q.breaker_reason() is not None, "a held answer closed the shared pause"


def test_a_held_timeout_in_a_pause_was_counted_on_the_shared_breaker():
    """Held timeouts count on the WATCH breaker: the shared count and deadline do not move, and
    three of them stop the held read for 30 s (then 60, 120 ...)."""
    q, api, clock = _quotes(lambda n, c: _timeout(), cost_s=3.0)
    _three_timeouts(q)
    before = _shared(q)
    sent = []
    for _ in range(5):
        q.held_snapshot(_symbols(1))
        sent.append(len(api.times))
        clock.t += 1.0
    assert sent == [1, 2, 3, 3, 3], "the watch breaker did not stop the held read after 3"
    assert _shared(q) == before, "a held timeout moved the shared breaker"
    assert q._watch_failures == {"snapshot": 3} and q._watch_open_until is not None
    assert q.held_hold_reason() is not None


def test_a_held_connection_error_in_a_pause_poisoned_the_run():
    """A held DNS error is the watch breaker's. It is not added to the shared run's connection
    marks, so the pause stays a timeout pause."""
    q, _api, clock = _quotes(lambda n, c: _dns())
    _three_timeouts(q)
    clock.t += 2.0
    before = _shared(q)
    q.held_snapshot(_symbols(1))
    assert _shared(q) == before and q._connection_sources == set()
    assert q._watch_failures == {"snapshot": 1} and q._open_transient is True


def test_the_half_open_state_let_the_held_read_go():
    """After the 30 s the breaker is half open (``_failures`` still 3): the held read goes, as it
    always did. Unchanged."""
    q, _api, clock = _quotes(lambda n, c: None)
    _three_timeouts(q)
    clock.t += 31.0
    assert q.breaker_reason() is None and q._failures == 3
    assert q.held_hold_reason() is None
    assert len(q.held_snapshot(_symbols(1))) == 1


def test_a_stale_connection_mark_kept_the_held_read_shut():
    """A DNS error on the listing endpoint leaves ``_connection_sources = {list_contracts}``; a
    snapshot answer forgets only its own source. Until the listing answers (or 1,020 s pass with
    no failure) every pause reads "failures" and row 19 is inert. The safe direction."""
    q, _api, clock = _quotes(lambda n, c: None)
    q._record_failure(_dns(), 1, "list_contracts", sent=q._clock())
    clock.t += 60.0
    q._record_success("snapshot", forget=True, sent=q._clock())
    assert q._connection_sources == {"list_contracts"}
    clock.t += 60.0
    _three_timeouts(q)
    assert q.breaker_reason() is not None
    assert q._open_transient is False and q.held_hold_reason() is not None


def test_a_quiet_gap_forgot_a_stale_connection_mark():
    """After more than ``QUIET_RUN_GAP_S`` without a failure the earlier run is over: the stale
    mark is forgotten and a pure run of timeouts is a timeout pause again."""
    q, _api, clock = _quotes(lambda n, c: None)
    q._record_failure(_dns(), 1, "list_contracts", sent=q._clock())
    clock.t += wq.QUIET_RUN_GAP_S + 80.0
    _three_timeouts(q)
    assert q._open_transient is True and q.held_hold_reason() is None


def test_the_flag_outlived_the_pause_it_described():
    """The flag is cleared by a success, and recomputed at every opening."""
    q, _api, clock = _quotes(lambda n, c: None)
    _three_timeouts(q)
    assert q._open_transient is True
    q._record_success("stock_snapshot", sent=q._clock())
    assert q._open_transient is False and q._open_until is None
    clock.t += 5.0
    _scan_fail(q, _timeout(), _timeout(), _timeout())
    assert q._open_transient is True
    clock.t += 31.0
    _scan_fail(q, _dns())                                   # a re-opening that held a DNS error
    assert q._open_transient is False


# ============================================================ the head and the flag
def test_the_flag_and_the_digest_head_disagreed(caplog):
    """The flag is True if and only if the opening line says "N consecutive timeouts" (the words
    the nightly digest and the monitor read). One expression feeds both; a test keeps it so: at
    EVERY opening, over random runs of failures and answers on three endpoints."""
    import random

    rng = random.Random(19)
    factories = [_timeout, _timeout, _timeout, _dns, _server_error, _rate_limited, _Unclassified]
    openings_seen = 0
    for _ in range(200):
        q, _api, clock = _quotes(lambda n, c: None)
        for _step in range(rng.randint(1, 9)):
            clock.t += rng.choice((1.0, 5.0, 40.0, 700.0))
            source = rng.choice(("snapshot", "stock_snapshot", "list_contracts"))
            if rng.random() < 0.15:
                q._record_success(source, forget=rng.random() < 0.7, sent=q._clock())
                assert q._open_transient is False
                continue
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger="tbot.data.webull_quotes"):
                q._record_failure(rng.choice(factories)(), 1, source, sent=q._clock())
            lines = [r.getMessage() for r in caplog.records
                     if "not asking again for" in r.getMessage()]
            if lines:
                openings_seen += 1
                says_timeouts = bool(re.search(r"\d+ consecutive timeouts against", lines[-1]))
                assert q._open_transient is says_timeouts, (q._open_transient, lines[-1])
    assert openings_seen > 100


# ============================================================ no torn read
def test_a_torn_read_of_the_flag_let_a_held_read_through_a_429_pause():
    """``held_hold_reason`` reads the deadline and the flag together, under the breaker lock. While
    another thread holds the lock (a failure being recorded) the read must wait, not return a
    half-updated answer. The F-N4 background read will record failures on another thread."""
    q, _api, _clock = _quotes(lambda n, c: None)
    _three_timeouts(q)
    out: list = []
    q._breaker_lock.acquire()
    try:
        worker = threading.Thread(target=lambda: out.append(q.held_hold_reason()), daemon=True)
        worker.start()
        worker.join(0.3)
        assert worker.is_alive() and out == [], "held_hold_reason read the breaker without its lock"
    finally:
        q._breaker_lock.release()
    worker.join(5.0)
    assert out == [None]


# ============================================================ the log line
def test_the_held_read_sent_into_a_pause_without_saying_so(caplog):
    """One INFO line per held request sent while the shared breaker is open; none when it is
    closed; none for a request the gate refused."""
    q, api, clock = _quotes(lambda n, c: None)
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_quotes"):
        q.held_snapshot(_symbols(1))                       # closed: no line
        _three_timeouts(q)
        clock.t += 10.0
        caplog.clear()
        q.held_snapshot(_symbols(3))                       # through the pause: one line
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("webull quotes: held")]
    assert said == [HELD_LINE % (3, 20.0)], said

    q, api, clock = _quotes(lambda n, c: None)
    _scan_fail(q, _timeout(), _timeout(), _dns())
    with caplog.at_level(logging.INFO, logger="tbot.data.webull_quotes"):
        caplog.clear()
        q.held_snapshot(_symbols(1))                       # refused: no line, no request
    assert not [r for r in caplog.records if "held request" in r.getMessage()]
    assert api.times == []


# the patterns every consumer of the log reads, copied from their files (they live outside src):
# the monitor (~/tbot-wt/webull_quality_monitor.py), the board (~/tbot-wt/check_v_rows.py), the
# scripts and the nightly digest. ``test_the_copies_still_match_the_files`` keeps the copies honest
# when those files are present.
CONSUMER_PATTERNS = {
    "monitor CHAIN_PAUSE": r"^webull quotes: \d+ consecutive (?:timeouts|failures) against ",
    "monitor PAUSE_900_LINE": r"^webull quotes: \d+ consecutive failures against api\.webull\.com; "
                              r"not asking again for 900s",
    "monitor BARS_PAUSE": r"^webull quotes: bars \d+ consecutive (?:timeouts|failures) against ",
    "monitor NOT_ASKING": r"not asking again for (\d+)s",
    "monitor HOT_COVERAGE": r"webull_chain: hot coverage (\d+)% \((\d+)/(\d+)\) below",
    "monitor READ_OK": r"^webull_chain: hot (\d+)/(\d+) warm (\d+)/(\d+)\b.*?"
                       r"(\d+) requests in ([\d.]+)s, age (-?\d+)s",
    "monitor HELD_WATCH": r"^held watch: (\d+) tick\(s\), (\d+) skipped, (\d+) option \+ (\d+) stock",
    "monitor PERMISSION_STATUS": r"HTTP Status: (401|403)",
    "monitor SNAPSHOT_BATCH_RAISED": r"a snapshot batch of \d+ raised",
    "monitor R4_BOOT_PATTERN": r"option snapshots at boot: in flight [2-9], retries [1-9], cap \d+ a minute",
    "digest _WEBULL_BREAKER_OPEN": r"webull quotes: (bars )?(?:rate limited \(HTTP \d+\)|\d+ consecutive "
                                   r"(?:failures|timeouts)) against (\S+?); not asking again for (\d+)s",
    "digest _BREAKER_OPEN": r"(\S+) breaker open for (\d+)s after (\d+) failures",
    "bars _CHAIN": r"^webull_chain: hot .*?, (\d+) requests in ",
    "board held read count": r"^held read:",
    "board held read boot": r"held read: ON, act\.",
    "board warm priority": r"^webull_chain: warm priority:",
}
CONSUMER_SUBSTRINGS = (
    "webull quotes: rate limited (HTTP 429) against api.webull.com",    # monitor RATE_LIMIT
    "consecutive watch timeouts or connection errors against",          # monitor WATCH_PAUSE
    "CLOCK_SKEW_EXCEEDED", "asking one batch at a time",                # monitor
    "webull_chain: fetch failed unexpectedly", "could not count a snapshot outcome",
    "a snapshot request was answered with a rate limit",                # board
    "breaker closed", "no chain snapshot", "breaker", "Traceback",      # digest, why_no_order.sh
)


def consumer_hits(line: str) -> list[str]:
    hits = [name for name, pattern in CONSUMER_PATTERNS.items() if re.search(pattern, line)]
    hits += [text for text in CONSUMER_SUBSTRINGS if text in line]
    return hits


def test_the_new_held_line_matched_a_digest_or_monitor_pattern():
    """The new line must be invisible to every parser of the log: the monitor, the board, the
    nightly digest, ``why_no_order.sh`` (any line with the word ``breaker``) and the scripts."""
    line = HELD_LINE % (1, 12.0)
    assert consumer_hits(line) == [], consumer_hits(line)
    assert not line.startswith("held read:")        # the board counts lines that start so
    assert "sent through a timeout-only pause" in Path(wq.__file__).read_text()


def test_the_copies_still_match_the_files():
    """The monitor and the board live outside the repository. When they are present, each fragment
    of a copied pattern must still be in their source; when not, this skips."""
    home = Path.home() / "tbot-wt"
    monitor, board = home / "webull_quality_monitor.py", home / "check_v_rows.py"
    if not monitor.is_file() or not board.is_file():
        pytest.skip("the monitor and the board are not on this host")
    text = monitor.read_text()
    for fragment in (r"not asking again for (\d+)s", r"webull_chain: hot coverage (\d+)%",
                     r"^held watch: (\d+) tick\(s\)", r"a snapshot batch of \d+ raised",
                     r"^webull quotes: \d+ consecutive (?:timeouts|failures) against ",
                     r"option snapshots at boot: in flight [2-9], retries [1-9], cap \d+ a minute",
                     r"HTTP Status: (401|403)", "consecutive watch timeouts or connection errors against",
                     "webull quotes: rate limited (HTTP 429) against api.webull.com"):
        assert fragment in text, fragment
    assert 'startswith("held read:")' in board.read_text()
    assert r"held read: ON, act\." in board.read_text()


# ============================================================ the gate, its callers, the pin
def test_the_held_gate_gained_a_second_caller():
    """``held_hold_reason`` has ONE caller, ``HeldReader``. That is what keeps the constant off a
    prod profile (the held reader is not built there). A second caller fails the build; the
    CLAUDE.md entry's "unreachable on prod" claim must then be re-read."""
    root = Path(wq.__file__).parent.parent.parent
    callers = set()
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and node.attr == "held_hold_reason") or (isinstance(node, ast.Constant) and node.value == "held_hold_reason"):
                callers.add(path.relative_to(root).as_posix())
    assert callers == {"tbot/data/webull_quotes.py", "tbot/data/webull_held_read.py",
                       "tbot/app.py"}, callers
    # app.py names it only to test that the reader has the call (a string for getattr)
    app_tree = ast.parse((root / "tbot" / "app.py").read_text())
    called = [n for n in ast.walk(app_tree) if isinstance(n, ast.Call)
              and isinstance(n.func, ast.Attribute) and n.func.attr == "held_hold_reason"]
    assert called == [], "app.py calls the held gate itself"


def test_a_prod_profile_built_a_held_reader():
    """The pin that keeps row 19 off a prod profile: no ``HeldReader`` is built there."""
    from tbot.app import _build_held_reader

    class Builder:
        _snapshot_limiter = _Limiter()

    class Quotes:
        def held_snapshot(self, symbols):
            return {}

        def held_hold_reason(self):
            return None

    class Rules:
        trail_max_quote_age_s = 30.0

    got = _build_held_reader({"held_read_mode": "act", "profile": "prod"}, Builder(), Quotes(),
                             Rules(), read_only=False)
    assert got is None, "a prod profile built a held reader"
    assert _build_held_reader({"held_read_mode": "act", "profile": "paper"}, Builder(), Quotes(),
                              Rules(), read_only=False) is not None
    assert _build_held_reader({"held_read_mode": "off", "profile": "paper"}, Builder(), Quotes(),
                              Rules(), read_only=False) is None


def test_the_constant_off_gave_todays_gate():
    """``HELD_READ_THROUGH_TIMEOUT_PAUSE`` False is the rollback: a timeout pause shuts the held read
    exactly as before."""
    q, api, _clock = _quotes(lambda n, c: None)
    _three_timeouts(q)
    old = wq.HELD_READ_THROUGH_TIMEOUT_PAUSE
    try:
        wq.HELD_READ_THROUGH_TIMEOUT_PAUSE = False
        assert q.held_hold_reason() == q.breaker_reason()
        assert q.held_snapshot(_symbols(1)) == {} and api.times == []
    finally:
        wq.HELD_READ_THROUGH_TIMEOUT_PAUSE = old
    assert q.held_hold_reason() is None


def test_the_pause_constant_was_made_a_settings_row():
    """The constant is a module constant, not a dial: nothing in ``config.py`` names it, and
    ``enforce_profile`` does not read it (said plainly in the CLAUDE.md entry)."""
    import tbot.config as cfg

    assert "HELD_READ_THROUGH_TIMEOUT_PAUSE" not in Path(cfg.__file__).read_text()
    assert wq.HELD_READ_THROUGH_TIMEOUT_PAUSE is True
    assert "HELD_READ_THROUGH_TIMEOUT_PAUSE" in wq.__all__


# ============================================================ order sites
def test_the_heldread_branch_added_an_order_site():
    """Neither file this change owns may place an order. ``webull_quotes.py`` has no ``submit`` at
    all and names no order type; ``webull_chain.py`` has exactly ONE ``.submit(`` (the thread pool
    of R4) and no order type. The engine and the app are not edited by this change."""
    import tbot.data.webull_chain as wc

    quotes = ast.parse(Path(wq.__file__).read_text())
    chain = ast.parse(Path(wc.__file__).read_text())

    def submit_calls(tree):
        return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute) and n.func.attr == "submit"]

    def names(tree):
        return ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
                | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)})

    assert submit_calls(quotes) == []
    assert len(submit_calls(chain)) == 1
    for tree in (quotes, chain):
        assert not names(tree) & {"OrderIntent", "place_order", "cancel_order", "TradeClient"}


def test_the_heldread_change_added_a_request_site():
    """No new request: ``webull_quotes.py`` makes eight SDK calls, as it did before row 19 (the
    option snapshot in ``snapshot``, ``snapshot_attempt`` and ``_held_batches``, the listing, the stock
    print in ``stock_snapshot`` and ``watch_stock_snapshot``, the bars in ``stock_bars_fetch`` and
    ``shadow_bars_fetch``). The held read sends through the SAME ``_held_batches`` call; the flag only
    changes whether the gate lets it."""
    tree = ast.parse(Path(wq.__file__).read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute)
             and n.func.attr in {"get_option_snapshot", "get_snapshot", "list_option_contracts",
                                 "get_batch_history_bar"}]
    assert len(calls) == 8, [c.lineno for c in calls]
