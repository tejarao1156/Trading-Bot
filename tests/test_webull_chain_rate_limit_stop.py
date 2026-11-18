"""A rate-limit (429) answer stops the chain dispatcher at once (item 13, 18 Nov 2026).

THE MISTAKE. R4 counts the outcomes of parallel requests toward the reader's breaker in the order
the requests were SENT (CLAUDE.md, R4's "breaker rule"). That order is right and stays. But it had a
side effect nobody wrote down: a 429 on request k is only counted after every request sent before
it has come back. While an earlier, slower request was still in flight the breaker was still
shut, so the dispatcher kept SENDING: fresh batches and queued retries went out after the vendor
had already said stop. A 429 means STOP (CLAUDE.md: "honour a limit by not asking").

THE FIX. The moment a finished attempt is a rate-limit answer, the dispatcher sends nothing more
this call and retries nothing. Requests already in flight finish and keep their rows; every
outcome is still counted in send order, so the breaker is told exactly what it was told before.

Every test runs the real dispatcher on virtual time (``SimLanes``: no threads, no sleeping, no
network). Tests 1 and 2 use the real reader on a scripted fake API, so the breaker they check is
the real breaker.
"""
from __future__ import annotations

import itertools
import logging

import tbot.data.webull_chain as wc
import tbot.data.webull_quotes as wq
from tests.test_the_open_time_breaker import (
    _Api,
    _Clock,
    _rate_limited,
    _reader,
    _symbols,
    _timeout,
)
from tests.test_webull_chain_concurrency import (
    Att,
    ScriptReader,
    _ask,
    _builder,
    _sim,
    _syms,
)

_OUT = {"ok": lambda: None, "timeout": _timeout, "429": _rate_limited}


def _real_run(tmp_path, seq, durations, *, concurrency=3, sub="r"):
    """The real reader on a scripted API. ``seq[i]`` is what request ``i`` (in send order) gets,
    ``durations[i]`` how many virtual seconds it takes. Beyond the script: healthy, 0.8 s."""
    clock = _Clock()
    api = _Api(clock, lambda n, c: _OUT[seq[n - 1]]() if n <= len(seq) else None)
    q = _reader(api, clock)
    b = _builder(q, tmp_path / sub, concurrency=concurrency, clock=clock)
    ticket = itertools.count()

    def duration_of(_att):
        # Called once per request, in send order, right after the request is sent.
        i = next(ticket)
        return durations[i] if i < len(durations) else 0.8

    lanes = _sim(b, clock, duration_of)
    counted: list[float] = []
    original = q.settle_snapshot_attempt

    def settle(att):
        counted.append(att.sent_at)
        original(att)

    q.settle_snapshot_attempt = settle
    return q, api, b, clock, lanes, counted


def test_a_rate_limit_answer_did_not_stop_the_dispatcher(tmp_path):
    """Request 0 is slow (5.0 s) and answers; request 1 is a 429 that comes back at 1.5 s. The 429
    cannot be counted until request 0 returns, so the breaker is still shut at 1.5 s. Before the
    fix the dispatcher kept sending fresh batches from 1.5 s until request 0 came back. Now
    nothing leaves after 1.5 s, the answers of the requests in flight are kept, and the breaker
    still opens for the full 900 s once the 429 is counted."""
    q, api, b, _clock, lanes, counted = _real_run(
        tmp_path, ["ok", "429"], [5.0, 1.5], sub="a")
    out, _asked = _ask(b, _symbols(200), clock=_clock)
    late = [t for t in lanes.starts if t >= 1.5]
    assert late == [], f"requests were sent after the 429 had come back: starts {lanes.starts}"
    assert len(api.times) == 4, "3 in the first wave and one fresh batch before the 429"
    assert q.breaker_reason() is not None, "the 429 was never counted toward the breaker"
    assert q._open_until - _clock.t > 800.0, "a 429 must hold the breaker for the full cooldown"
    assert len(out) == 3, "rows of the requests that were in flight were thrown away"
    assert counted == sorted(counted), "outcomes were counted out of send order"


def test_a_rate_limit_answer_was_retried(tmp_path):
    """The retry that was already queued. 4 batches, 3 in flight. Request 1 times out at 1.0 s (its
    batch is queued for a retry), request 2 is a 429 at 1.5 s, request 0 is still in flight until
    5.0 s so nothing is counted yet. Before the fix the retry of batch 1 went out at 1.5 s, after
    the 429. Now nothing is retried once a 429 has come back, and the 429's own batch is not
    asked again either."""
    q, api, _b, clock, lanes, _counted = _real_run(
        tmp_path, ["ok", "timeout", "429", "ok"], [5.0, 1.0, 1.5, 0.8], sub="b")
    out, asked = _ask(_b, _symbols(80), clock=clock)
    assert len(api.times) == 4, f"a request was retried after the 429: starts {lanes.starts}"
    assert [t for t in lanes.starts if t >= 1.5] == []
    assert asked == _symbols(80), "the four batches were each asked once"
    assert q.breaker_reason() is not None
    assert len(out) == 2, "the answers of requests 0 and 3 are kept"


def test_a_timeout_did_not_stop_the_dispatcher_any_more_than_before(tmp_path):
    """The stop is for a 429 only. A timeout is retried and nothing else changes: the same slow
    request 0 and a timeout (not a 429) at 1.5 s leave the dispatcher sending."""
    _q, api, b, clock, lanes, _counted = _real_run(
        tmp_path, ["ok", "timeout"], [5.0, 1.5], sub="c")
    _ask(b, _symbols(200), clock=clock)
    assert [t for t in lanes.starts if t >= 1.5], "a timeout stopped the dispatcher"
    assert len(api.times) > 4


# --------------------------------------------------------------------------- the counting order
class _RateLimitingReader(ScriptReader):
    """A fake ordered reader: ``rate_limit`` as a script word returns a 429-shaped attempt."""

    def snapshot_attempt(self, batch):
        n = self._next()
        with self._lock:
            self.calls.append(list(batch))
        kind = self.script(n, batch)
        if kind == "rate_limit":
            return Att({}, kind=wq.FAILURE_RATE_LIMIT, took_s=1.5, label=n, error=RuntimeError())
        return Att(self._answers(batch), took_s=5.0 if n == 1 else 0.8, label=n)


def test_stopping_on_a_rate_limit_answer_counted_outcomes_out_of_send_order(tmp_path):
    """The stop must not touch the breaker rule: every request that was sent is counted, once, in
    the order it was SENT, the 429 included, even though it came back before request 1."""
    clock = _Clock()
    reader = _RateLimitingReader(lambda n, batch: "rate_limit" if n == 2 else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    _out, _asked = _ask(b, _syms(200), clock=clock)
    assert reader.settled == [1, 2, 3, 4], f"counted {reader.settled}"
    assert len(reader.calls) == 4, "something was sent after the 429"


def test_the_rate_limit_stop_was_said_in_the_log_once(tmp_path, caplog):
    """One warning line, from the builder, with counts and no text from the vendor; and not one
    of the lines the data-quality monitor reads as an error."""
    clock = _Clock()
    reader = _RateLimitingReader(lambda n, batch: "rate_limit" if n == 2 else "ok")
    b = _builder(reader, tmp_path, concurrency=3, clock=clock)
    _sim(b, clock)
    with caplog.at_level(logging.WARNING, logger="tbot.data.webull_chain"):
        _ask(b, _syms(200), clock=clock)
    said = [r.getMessage() for r in caplog.records if "rate limit" in r.getMessage()]
    assert len(said) == 1, said
    # The monitor's own error strings (webull_quality_monitor.py: RATE_LIMIT, ERROR_FIRST_LINES,
    # SNAPSHOT_BATCH_RAISED): this line must match none of them.
    assert "webull quotes: rate limited (HTTP 429) against api.webull.com" not in said[0]
    assert "fetch failed unexpectedly" not in said[0]
    assert "could not count a snapshot outcome" not in said[0]
    assert "a snapshot batch of" not in said[0]


def test_the_rate_limit_kind_the_dispatcher_reads_was_not_the_readers(tmp_path):
    """The builder may not import the credentialed reader, so it compares ``attempt.kind`` with its
    own copy of the word. The copy must equal the reader's, and a real 429 must carry it."""
    assert wc._RATE_LIMIT_KIND == wq.FAILURE_RATE_LIMIT
    clock = _Clock()
    api = _Api(clock, lambda n, c: _rate_limited())
    attempt = _reader(api, clock).snapshot_attempt(_symbols(3))
    assert attempt.kind == wc._RATE_LIMIT_KIND
    assert not attempt.timed_out
