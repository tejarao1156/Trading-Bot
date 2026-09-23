"""An open breaker wrote a failure against its source for every request it refused.

Audit finding DS-5 (BLIND-RUN-BCD-W2 survivor 4). ``Fetcher.get`` checks the
breaker before anything else, and while it is open it called
``health.record_failure`` and returned. So for the whole 900-second cooldown every
stage added an attempt, an error and a consecutive failure for a request nobody
made. The triager's probe: a feed answering 500, fifteen one-minute stages, three
requests reached the transport -- and the record read ``consecutive_failures=15,
errors_1h=15, attempts_1h=15``.

``app._cboe`` already works around exactly this for the chain ("a skipped host
must not acquire a failure history for requests nobody made"); the news path was
never fixed. The contended-host rotation in ``fetch_news`` also moved a turn on
for a breaker refusal, because it looked like an answer rather than a skip.

The refusal is now what it always was: nothing was asked. It returns the not-due
skip the rest of the system already reads as "not a verdict on the source", with
the URL's last body to replay.

The second half is the error rate. ``errors_1h`` and ``attempts_1h`` are lifetime
totals (``storage/health_log.py`` states it, and a test pins it), so the 20%
rule read a lifetime ratio: a source that recovered from an outage stayed
DEGRADED until enough successes diluted it. The rule now also consults the last
hour, and it may only CLEAR a lifetime verdict, never add one -- so no source can
read worse than it did before this change.
"""
from __future__ import annotations

import datetime as dt

import httpx

from tbot.data.fetch import Fetcher
from tbot.ops.health import SourceHealth, SourceRegistry, Status

T0 = dt.datetime(2026, 9, 23, 14, 0, tzinfo=dt.UTC)
URL = "https://feeds.example.test/rss"
MIN = dt.timedelta(minutes=1)


def _fetcher(handler):
    reg = SourceRegistry()
    reg.register("pr_newswire", expected_gap_s=960)
    f = Fetcher(registry=reg, max_retries=0,
                _client=httpx.Client(transport=httpx.MockTransport(handler)))
    return f, reg.get("pr_newswire")


def test_an_open_breaker_recorded_failures_for_requests_never_sent():
    """The named regression, reproduced exactly as the triager probed it."""
    sent: list[httpx.Request] = []

    def handler(request):
        sent.append(request)
        return httpx.Response(500)

    f, health = _fetcher(handler)
    for i in range(15):
        f.get(URL, source="pr_newswire", now=T0 + i * MIN)

    assert len(sent) == 3, "the breaker should have opened after three failures"
    assert health.consecutive_failures == 3, (
        f"{health.consecutive_failures} consecutive failures for 3 requests sent")
    assert health.errors_1h == 3 and health.attempts_1h == 3
    # And it is still visibly dead: the three that were sent all failed.
    assert health.status(T0 + 15 * MIN) is Status.DEAD


def test_a_breaker_refusal_is_a_skip_that_replays_the_last_body():
    bodies = [httpx.Response(200, content=b"<rss>kept</rss>")] + [httpx.Response(500)] * 3

    def handler(request):
        return bodies.pop(0) if bodies else httpx.Response(500)

    f, health = _fetcher(handler)
    for i in range(4):
        f.get(URL, source="pr_newswire", now=T0 + i * MIN)

    refused = f.get(URL, source="pr_newswire", now=T0 + 5 * MIN)
    assert refused.not_due, "a request the breaker refused is not a request that failed"
    assert "circuit open" in (refused.error or "")
    assert refused.body == b"<rss>kept</rss>" and refused.from_cache
    assert not refused.ok
    # The page still says why the source is not being asked.
    assert "circuit open" in health.detail


def test_the_breaker_still_probes_after_its_cooldown():
    sent: list[httpx.Request] = []

    def handler(request):
        sent.append(request)
        return httpx.Response(500) if len(sent) <= 3 else httpx.Response(200, content=b"<rss/>")

    f, _ = _fetcher(handler)
    for i in range(3):
        f.get(URL, source="pr_newswire", now=T0 + i * MIN)
    # The breaker must refuse at least once inside the cooldown, or the new
    # refusal path is not on this test's route and the test cannot fail: the
    # round-1 verifier showed the earlier version passed with the original
    # record-a-failure refusal AND with a refusal that left a permanent hold.
    refused = f.get(URL, source="pr_newswire", now=T0 + 4 * MIN)
    assert refused.not_due and len(sent) == 3
    after = T0 + dt.timedelta(seconds=f.breaker.cooldown_s) + 3 * MIN
    assert f.get(URL, source="pr_newswire", now=after).ok
    # A 200 is not health -- the parser's caller records that -- so what this
    # pins is only that the probe was sent and the breaker closed on it.
    assert len(sent) == 4
    assert not f.breaker.is_open("feeds.example.test", after)


# ------------------------------------------------------------- the error rate
def test_a_recovered_outage_does_not_keep_a_source_degraded_for_ever():
    """Ten failures, then a clean hour: the lifetime ratio is still 50%."""
    h = SourceHealth(name="pr_newswire", expected_gap_s=960)
    for i in range(10):
        h.record_failure(T0 + i * MIN, "HTTP 500")
    back = T0 + dt.timedelta(minutes=75)
    for i in range(10):
        h.record_success(back + i * MIN, content_ts=back + i * MIN)
    now = back + 10 * MIN
    assert h.errors_1h / h.attempts_1h == 0.5          # lifetime, unchanged
    assert h.status(now) is Status.HEALTHY, (
        "an outage that ended over an hour ago still degrades the source")


def test_errors_inside_the_last_hour_still_degrade():
    """The other direction: a source flapping right now is still DEGRADED."""
    h = SourceHealth(name="pr_newswire", expected_gap_s=960)
    for i, ok in enumerate([True, False, True, False, True, False, True]):
        at = T0 + i * MIN
        if ok:
            h.record_success(at, content_ts=at)
        else:
            h.record_failure(at, "HTTP 500")
    assert h.status(T0 + 7 * MIN) is Status.DEGRADED


def test_the_window_never_degrades_what_the_lifetime_rate_passes():
    """Requirement zero: the recent hour can only clear a verdict, never add one.

    100 clean polls, then two failures among five in the last hour: 40% over the
    hour but 1.9% over the life of the process. That read HEALTHY before this
    change and must still, or a fix for a stuck DEGRADED would have become a new
    source of them.
    """
    h = SourceHealth(name="pr_newswire", expected_gap_s=960)
    for i in range(100):
        at = T0 + i * MIN
        h.record_success(at, content_ts=at)
    late = T0 + dt.timedelta(hours=3)
    for i, ok in enumerate([True, False, True, False, True]):
        at = late + i * MIN
        if ok:
            h.record_success(at, content_ts=at)
        else:
            h.record_failure(at, "HTTP 500")
    assert h.status(late + 5 * MIN) is Status.HEALTHY


def _history(h: SourceHealth, outcomes: list[bool], every: dt.timedelta) -> dt.datetime:
    """Record ``outcomes`` (True = success) ``every`` apart; return the last time."""
    at = T0
    for i, ok in enumerate(outcomes):
        at = T0 + i * every
        if ok:
            h.record_success(at, content_ts=at)
        else:
            h.record_failure(at, "HTTP 500")
    return at


def test_too_few_recent_attempts_defers_to_the_lifetime_rate():
    """A 900-second feed makes four attempts an hour. Four is below the floor of
    five, so the hour is not evidence and the lifetime verdict stands.

    The four in the window are CLEAN, and that is what makes this test bite: with
    the floor dropped or lowered to four, a spotless hour of four polls would
    clear a 43% lifetime error rate and the source would read HEALTHY. An earlier
    version of this test left an error inside the window, so it read DEGRADED
    with or without the floor and proved nothing.
    """
    h = SourceHealth(name="nhtsa_recalls", expected_gap_s=86_400)
    last = _history(h, [False, False, False, True, True, True, True],
                    dt.timedelta(minutes=15))
    # Lifetime 3/7 = 43%, above the 20% limit, on seven attempts.
    assert h.attempts_1h == 7 and h.errors_1h == 3
    assert h.consecutive_failures == 0
    # The hour before the latest attempt holds exactly the four successes.
    assert len(h._recent) == 4 and h._recent_errors == 0
    assert h.status(last) is Status.DEGRADED, (
        "four clean attempts cleared a lifetime error rate of 43%")


def test_five_clean_recent_attempts_do_clear_the_lifetime_rate():
    """The other side of the floor: five is enough evidence. A feed polled every
    twelve minutes whose last five were clean reads HEALTHY although its
    lifetime rate (3/8) is still above the limit."""
    h = SourceHealth(name="nhtsa_recalls", expected_gap_s=86_400)
    last = _history(h, [False, False, False, True, True, True, True, True],
                    dt.timedelta(minutes=12))
    assert h.attempts_1h == 8 and h.errors_1h == 3
    assert len(h._recent) == 5 and h._recent_errors == 0
    assert h.status(last) is Status.HEALTHY
