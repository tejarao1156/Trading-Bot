"""The point-in-time gate on lessons: an instant, on the market's clock.

`ReflectionLog.lessons_asof` compared ``r.resolved_at.date()`` -- the UTC
calendar date -- with a date, at day granularity. Two defects in one line:

* A backtest simulating a bar could only ask by date, so a lesson resolved at
  15:30 ET was visible to that morning's 09:30 bar. That is memory leaking the
  future into the simulation, which the gate exists to stop.
* The date it compared was UTC. From 20:00 ET the UTC date is already tomorrow,
  so a lesson resolved on the evening of the 14th was filed under the 15th.
  CLAUDE.md: the market's date is Eastern, never UTC.

The gate now takes an aware instant and compares instants, and a bare date is
read as the whole of that Eastern market date.
"""
import datetime as dt

import pytest

from tbot.learning.reflection import Outcome, PendingDecision, ReflectionLog

ET = dt.timezone(dt.timedelta(hours=-4))  # EDT, fixed for the fixtures below


def _log_with_lesson(resolved_at: dt.datetime) -> ReflectionLog:
    made = resolved_at - dt.timedelta(hours=1)
    log = ReflectionLog()
    log.store(PendingDecision(
        decision_id="d1", made_at=made, direction="up", confidence=0.7,
        event_class="opening_drive", sources=("cnbc",),
        occ_symbol="TSLA260918C00380000", capability_level="L4",
        resolve_after=made + dt.timedelta(minutes=60)))
    assert log.resolve("d1", Outcome(realised_pnl=50.0, friction=10.0,
                                     fees=0.1, holding_s=3600), resolved_at)
    return log


def test_a_lesson_resolved_in_the_afternoon_leaked_into_that_mornings_bar():
    log = _log_with_lesson(dt.datetime(2026, 9, 14, 15, 30, tzinfo=ET))
    morning_bar = dt.datetime(2026, 9, 14, 9, 30, tzinfo=ET)
    assert log.lessons_asof(morning_bar) == [], (
        "a lesson resolved at 15:30 ET did not exist at 09:30 ET")
    assert len(log.lessons_asof(dt.datetime(2026, 9, 14, 15, 31, tzinfo=ET))) == 1


def test_a_lesson_is_visible_at_the_instant_it_resolved_and_not_a_second_before():
    at = dt.datetime(2026, 9, 14, 19, 30, tzinfo=dt.UTC)
    log = _log_with_lesson(at)
    assert len(log.lessons_asof(at)) == 1
    assert log.lessons_asof(at - dt.timedelta(seconds=1)) == []


def test_an_evening_lesson_was_filed_under_the_utc_date_not_the_eastern_one():
    """21:00 ET on the 14th is 01:00 UTC on the 15th. It belongs to the 14th."""
    log = _log_with_lesson(dt.datetime(2026, 9, 15, 1, 0, tzinfo=dt.UTC))
    assert len(log.lessons_asof(dt.date(2026, 9, 14))) == 1, (
        "the lesson resolved on the 14th's Eastern date")
    assert log.lessons_asof(dt.date(2026, 9, 13)) == []


def test_a_naive_asof_is_refused_rather_than_guessed():
    log = _log_with_lesson(dt.datetime(2026, 9, 14, 15, 30, tzinfo=ET))
    with pytest.raises(ValueError):
        log.lessons_asof(dt.datetime(2026, 9, 14, 16, 0))


def test_a_lesson_with_no_zone_is_never_shown_as_already_known():
    """Unknown is not zero: a lesson whose moment cannot be placed is not
    proven to predate the bar, so the gate withholds it instead of raising."""
    log = _log_with_lesson(dt.datetime(2026, 9, 14, 15, 30, tzinfo=ET))
    from dataclasses import replace
    log.resolved[0] = replace(log.resolved[0],
                              resolved_at=dt.datetime(2026, 9, 14, 15, 30))
    assert log.lessons_asof(dt.datetime(2026, 9, 30, tzinfo=dt.UTC)) == []
    assert log.lessons_asof(dt.date(2026, 9, 30)) == []
