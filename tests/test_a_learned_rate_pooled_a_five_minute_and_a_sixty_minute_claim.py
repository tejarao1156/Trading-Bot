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
