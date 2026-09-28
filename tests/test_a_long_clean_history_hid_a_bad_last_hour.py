"""A source with a long clean history read HEALTHY through a genuinely bad hour.

Audit finding ops-time-config#2 (docs/audit/OPEN-2026-09-27.json survivor 22).
``SourceHealth.attempts_1h`` and ``errors_1h`` are LIFETIME totals -- nothing in
``src`` resets them, and ``storage/health_log.py`` says so in words -- but
``status()``'s error-rate gate divided them as though they measured the last
hour. Because the gate that consults the recent-hour window
(``SourceHealth._recent`` / ``_recent_errors``) sits INSIDE the
``attempts_1h``-ratio check, a long clean history dilutes the lifetime ratio
under the 20% limit for good, and the window is never even read: 1,000 clean
polls followed by 40 failing every other cycle over the next 40 minutes is a
LIFETIME rate of about 1.9% forever, although the last hour itself failed 50%
of the time. Between individual failures (``consecutive_failures`` resets to 0
on every success) the source read HEALTHY, and the ladder would climb back
towards L4_FULL, when the stated "20% per hour" rule -- and the actual last
hour of polls -- says it should be held down.

The fix adds a second, independent check that looks at the window alone once
it holds enough samples (``RECENT_INDEPENDENT_FLOOR``) that noise stops being
a plausible explanation. It leaves the original lifetime-ratio branch, and its
own regression coverage in
``tests/test_an_open_breaker_recorded_failures_for_requests_never_sent.py``
(especially ``test_the_window_never_degrades_what_the_lifetime_rate_passes``),
untouched: a handful of recent samples still cannot make a clean lifetime
verdict worse. This is a second, additional path, not a replacement.
"""
import datetime as dt

from tbot.ops.health import SourceHealth, Status

T0 = dt.datetime(2026, 9, 24, 14, 0, tzinfo=dt.UTC)   # Thursday, market hours


def test_a_long_clean_history_hid_a_bad_last_hour():
    h = SourceHealth(name="pr_newswire", expected_gap_s=960.0)
    # A long, spotless history -- all recorded at one instant, so none of it
    # can possibly still be inside the last-hour window by the time we check.
    for _ in range(1_000):
        h.record_success(T0, content_ts=T0)

    # Two hours later, the source starts flapping: 20 failures among 40
    # attempts, one a minute, all inside the hour that ends at the final
    # check below.
    window_start = T0 + dt.timedelta(hours=2)
    at = window_start
    for i in range(40):
        at = window_start + i * dt.timedelta(minutes=1)
        if i % 2 == 0:
            h.record_failure(at, "HTTP 500")
        else:
            h.record_success(at, content_ts=at)
    now = at   # the 40th and last event; the previous one was a success

    # The lifetime ratio is comfortably clean -- exactly what let this bug
    # hide for a whole audit round.
    assert h.attempts_1h == 1_040 and h.errors_1h == 20
    assert h.errors_1h / h.attempts_1h < 0.05, "the lifetime rate must stay well under the limit"
    # The window itself is not clean at all.
    assert len(h._recent) == 40 and h._recent_errors == 20
    assert h._recent_errors / len(h._recent) == 0.5, "half of the actual last hour failed"
    # The last individual attempt was a success, so a status decided by
    # `consecutive_failures` alone would also read HEALTHY here.
    assert h.consecutive_failures == 0

    assert h.status(now) is Status.DEGRADED, (
        "a lifetime rate diluted by 1,000 old polls hid a last hour that "
        "failed half the time"
    )
