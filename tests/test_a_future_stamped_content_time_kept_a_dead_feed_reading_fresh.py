"""A content timestamp ahead of `now` kept a dead source reading fresh.

Audit finding ops-time-config#3 (docs/audit/OPEN-2026-09-27.json survivor 23).
A feed item can carry a publish time in the future -- the triager's example is
a publisher that stamps local time as +0000, which `sources._parse_rfc822`
accepts without clamping. Reproduced exactly as measured:
``record_success(t0, content_ts=t0+4h)``, then a status check 3h50m later,
gave ``staleness_s() == -600.0`` and ``status() is Status.HEALTHY``.

Two things were true at once. First, `staleness_s` could return a negative
number, which nothing downstream is built to expect. Second, and the real
harm: `last_content_ts` sat four hours ahead of the moment it was recorded, so
for every real second between that record and the moment the wall clock
finally caught up to the bogus stamp, the source's measured age stayed near
zero -- a feed that had actually gone dead read as freshly published, over and
over, for the whole gap. Clamping the read side alone (never returning a
negative age) would not have fixed this: a clamped age of 0.0 for four hours
is exactly as healthy-looking as a negative one.

The fix is at the write side: `record_success` now clamps a content timestamp
to a small grace boundary ahead of `now` (`SourceHealth.FUTURE_CONTENT_GRACE_S`,
matching the grace the news layer already grants ordinary clock skew before it
will let a timestamp through at all -- see
`tests/test_a_story_stamped_in_2099_was_the_freshest_news_for_seventy_years.py`,
whose `test_clock_skew_inside_the_grace_is_not_the_future` this fix must not
disturb). `staleness_s` also floors at zero as a read-side backstop for
anything that reaches `last_content_ts` some other way.
"""
import datetime as dt

from tbot.ops.health import SourceHealth, Status

T0 = dt.datetime(2026, 9, 24, 14, 0, tzinfo=dt.UTC)   # Thursday, market hours


def test_a_future_stamped_content_time_kept_a_dead_feed_reading_fresh():
    h = SourceHealth(name="marketwatch", expected_gap_s=900.0)
    h.record_success(T0, content_ts=T0 + dt.timedelta(hours=4))
    later = T0 + dt.timedelta(hours=3, minutes=50)

    # The clamp bites at the grace boundary (a couple of minutes past T0), not
    # exactly at T0 -- ordinary clock skew is still tolerated.
    assert h.last_content_ts <= T0 + dt.timedelta(
        seconds=SourceHealth.FUTURE_CONTENT_GRACE_S)
    assert h.last_content_ts > T0

    # staleness_s never goes negative, and it now measures real elapsed time
    # from the clamped instant rather than from four hours in the future.
    staleness = h.staleness_s(later)
    assert staleness is not None and staleness >= 0.0
    assert staleness > 11_000.0, (
        "the stamp was clamped close to record time, so most of the 3h50m "
        "must still show up as real staleness"
    )

    # And the status the ladder and the dashboard read is no longer HEALTHY
    # for a feed whose newest real content is hours old.
    assert h.status(later) is Status.DEAD


def test_ordinary_clock_skew_is_still_accepted_as_is():
    """The other direction: a source a minute ahead of us is not refused.

    This is `test_clock_skew_inside_the_grace_is_not_the_future`'s own
    scenario at the `SourceHealth` level: the fix must clamp a wrong stamp
    without re-refusing the small skew callers upstream already decided to
    accept.
    """
    h = SourceHealth(name="cnbc", expected_gap_s=1_440.0)
    skewed = T0 + dt.timedelta(seconds=60)
    h.record_success(T0, content_ts=skewed)
    assert h.last_content_ts == skewed, (
        "a content time within the grace window must be recorded exactly, "
        "not clamped down to `now`"
    )
