"""`learned_rates` pooled every horizon a tag was graded at into one number.

`score_by_tag` grouped by tag alone, so a tag graded at 5 minutes and then --
after an operator moved ``signal_grading_horizon_min``, an editable setting
bounded 1..390 -- at 60 minutes came back as ONE `LearnedRate`, ready, with one
Wilson bound over both claims. The dashboard's "What it has learned" line and
the per-contract "learned vs needs" cell would then print a single percentage
describing neither claim. `tag_eligibility` already refused exactly that shape
as "more than one claim"; the display path did not.

The fix carries the horizons on the score, and a rate over more than one of
them is never ``ready``. The second test is the other direction: a tag graded
at a single horizon is exactly as ready as it was before.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning.earned import MIN_INDEPENDENT
from tbot.learning.learned_rate import learned_rates
from tbot.storage.db import connect, migrate
from tbot.storage.signal_reading import (
    due_readings,
    record_reading,
    resolve_reading,
    score_by_tag,
)

DAY = dt.date(2026, 9, 18)
T0 = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _grade(conn, tag, n, wins, *, horizon, start=T0):
    for i in range(n):
        at = start + dt.timedelta(minutes=i * horizon)
        record_reading(conn, cycle_at=at, market_date=DAY, tag=tag,
                       direction="up", confidence=0.5, spot_at=100.0,
                       spot_source="t", horizon_min=horizon)
        for row in due_readings(conn, at + dt.timedelta(minutes=horizon)):
            resolve_reading(conn, row,
                            spot_now=101.0 if i < wins else 99.0, source="t")


def test_a_learned_rate_pooled_a_five_minute_and_a_sixty_minute_claim(conn):
    # Each horizon alone is below the floor; pooled they cross it. That is the
    # case where the blend is not merely mislabelled but manufactures a
    # "learned" rate neither claim has earned.
    half = MIN_INDEPENDENT // 2 + 1
    _grade(conn, "momentum", half, half, horizon=5.0)
    _grade(conn, "momentum", half, half, horizon=60.0,
           start=T0 + dt.timedelta(days=1))

    r = learned_rates(conn)["momentum"]
    assert r.independent >= MIN_INDEPENDENT
    assert r.ready is False, (
        "a 5-minute and a 60-minute direction claim were pooled into one "
        "learned rate")
    assert r.horizon_min is None
    assert r.horizons == (5.0, 60.0)
    text = r.describe()
    assert "%" not in text, f"a pooled rate was printed as a number: {text!r}"
    assert "5, 60 min" in text and "more than one claim" in text


def test_a_tag_graded_at_one_horizon_is_as_ready_as_it_ever_was(conn):
    """Requirement zero: the guard must not withhold a rate that was earned."""
    _grade(conn, "momentum", MIN_INDEPENDENT, MIN_INDEPENDENT, horizon=5.0)
    _grade(conn, "slow", MIN_INDEPENDENT, MIN_INDEPENDENT, horizon=30.0)

    rates = learned_rates(conn)
    for tag, horizon in (("momentum", 5.0), ("slow", 30.0)):
        r = rates[tag]
        assert r.ready is True
        assert r.horizon_min == horizon
        assert r.horizons == (horizon,)
        assert r.lower is not None and r.lower > 0.5
        assert f"over {horizon:g} min" in r.describe()


def test_the_score_carries_the_horizons_its_counted_rows_were_graded_at(conn):
    """The horizons come from the SAME rows the count does, one query."""
    _grade(conn, "momentum", 3, 3, horizon=5.0)
    _grade(conn, "momentum", 3, 3, horizon=60.0,
           start=T0 + dt.timedelta(days=1))
    _grade(conn, "slow", 3, 3, horizon=30.0)
    by_tag = {s.tag: s for s in score_by_tag(conn)}
    assert by_tag["momentum"].horizons == (5.0, 60.0)
    assert by_tag["slow"].horizons == (30.0,)


def test_a_stray_reading_at_a_retired_horizon_did_not_block_a_rate_forever(conn):
    """The fix above (carrying `horizons` off a tag's WHOLE history) closed
    the pooling bug by making `ready` require a single horizon across every
    row a tag has ever been graded on -- which meant one reading taken before
    an operator moved `signal_grading_horizon_min` (an editable, bounded
    1..390 setting) blocked that tag forever afterward, no matter how much
    clean evidence piled up at the horizon actually in use. The one old row
    never aged out.

    `score_by_tag`'s `horizon_window` fixes this: once the most recent
    `horizon_window` INDEPENDENT readings agree on one horizon, the tag is
    scored on its whole record at THAT horizon, dropping only the retired
    one -- not capped back down to the window.
    """
    _grade(conn, "momentum", 1, 1, horizon=5.0)
    _grade(conn, "momentum", MIN_INDEPENDENT + 5, MIN_INDEPENDENT + 5,
           horizon=60.0, start=T0 + dt.timedelta(days=1))

    unwindowed = {s.tag: s for s in score_by_tag(conn)}["momentum"]
    assert unwindowed.horizons == (5.0, 60.0), (
        "sanity: the raw record really does span two horizons")

    windowed = {s.tag: s for s in
                score_by_tag(conn, horizon_window=MIN_INDEPENDENT)}["momentum"]
    assert windowed.horizons == (60.0,), (
        "a single retired-horizon reading is still naming this tag's horizon")
    assert windowed.independent == MIN_INDEPENDENT + 5, (
        "recovery capped the record back down to the window instead of "
        "keeping the full clean history at the current horizon")
    assert windowed.n == MIN_INDEPENDENT + 5

    r = learned_rates(conn)["momentum"]
    assert r.ready is True, (
        "a stray reading at a horizon this tag no longer uses blocked its "
        "rate forever, even after the floor was cleared many times over at "
        "the horizon actually in use")
    assert r.horizon_min == 60.0


def test_a_horizon_switch_still_visible_in_the_recent_window_is_not_recovered_early(conn):
    """The other direction of the fix above: recovery must not fire while the
    tag's most RECENT readings still straddle two horizons -- only once they
    agree. Firing early would let two claims blend into one "learned" number,
    which is the original pooling bug this file exists to stop, arriving back
    through the fix meant to relax it."""
    half = MIN_INDEPENDENT // 2 + 1
    _grade(conn, "momentum", half, half, horizon=5.0)
    _grade(conn, "momentum", half, half, horizon=60.0,
           start=T0 + dt.timedelta(days=1))

    windowed = {s.tag: s for s in
                score_by_tag(conn, horizon_window=MIN_INDEPENDENT)}["momentum"]
    assert windowed.horizons == (5.0, 60.0), (
        "recovery fired while the recent window still mixed two horizons")

    r = learned_rates(conn)["momentum"]
    assert r.ready is False


def test_describing_a_ready_rate_with_no_horizon_raised_in_the_panel():
    """``describe()`` is called by the dashboard's learned panel OUTSIDE its
    try. A ready rate built without horizons -- every caller that predates the
    field -- must still print, and print no horizon, rather than raise on
    formatting ``None``."""
    from tbot.learning.learned_rate import LearnedRate

    r = LearnedRate(tag="t", independent=40, wins=30, observed=0.75,
                    lower=0.6, ready=True, upper=0.85)
    text = r.describe()
    assert text.startswith("60% learned (")
    assert "over" not in text
