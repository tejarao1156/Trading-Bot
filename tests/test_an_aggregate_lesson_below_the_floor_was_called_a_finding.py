"""A handful of explained trades was stated as a lesson (PM-2, the aggregate).

Thirty observations minimum, and a statistic below it is reported as insufficient,
never as a finding (CLAUDE.md section 5). One observation is one Eastern market
date per strategy, the MC-1 rule: the six trades of one Monday shared one move and
are one observation, not six. These tests go through the SERVED summary
(``/api/trades`` -> ``postmortem_summary``), which is what the page prints.
"""
import ast
import datetime as dt

import pytest

from tbot.learning import money_confidence
from tbot.learning import postmortem as pm
from tbot.web import api
from tests.postmortem_wiring_support import source


def stored(day: str, n: int, *, net=-8.0, vol=-10.0, strategy="opening_drive", status="complete"):
    """``n`` complete stored rows closed on one Eastern market date."""
    return [{"status": status, "strategy": strategy, "market_date": day,
             "move_usd": 2.0, "volatility_usd": vol, "decay_usd": 0.0, "spread_usd": 0.0,
             "venue_fill_usd": 0.0, "unexplained_usd": 0.0, "fees": 0.0, "net": net}
            for _ in range(n)]


def days(n: int, per_day: int = 1, **kw):
    start = dt.date(2026, 7, 1)
    rows = []
    for i in range(n):
        rows += stored((start + dt.timedelta(days=i)).isoformat(), per_day, **kw)
    return rows


# ------------------------------------------------------------ below the floor
def test_two_days_of_trades_were_stated_as_a_lesson():
    out = pm.aggregate(days(2, per_day=5))["opening_drive"]

    assert out["status"] == "insufficient"
    assert out["lesson"] is None
    assert out["n_days"] == 2 and out["needed"] == 28
    assert out["unit"] == "explained market dates"
    # What it does give is a description of the sums, labelled as such.
    assert out["description"]["net"] == pytest.approx(-80.0)


def test_six_trades_on_one_day_counted_as_six_observations():
    """The six Monday trips shared one move: one observation."""
    out = pm.aggregate(stored("2026-09-28", 6))["opening_drive"]
    assert out["n_days"] == 1 and out["n_trades"] == 6
    assert out["status"] == "insufficient" and out["needed"] == 29

    # And across days: 31 trades on 3 dates are 3 observations, not 31.
    out = pm.aggregate(days(3, per_day=11))["opening_drive"]
    assert out["n_days"] == 3 and out["n_trades"] == 33 and out["status"] == "insufficient"


def test_a_partial_or_unavailable_trade_counted_toward_the_floor():
    """Only a COMPLETE row can be summed into a bundle."""
    rows = days(5) + days(40, status="unavailable") + days(40, status="partial")
    out = pm.aggregate(rows)["opening_drive"]
    assert out["n_days"] == 5 and out["status"] == "insufficient"


def test_the_floor_was_retyped_instead_of_imported():
    """The floor is MC-1's, imported. A second copy of the number drifts the day the
    first is changed."""
    assert pm.FLOOR_DAYS is money_confidence.FLOOR_DAYS
    for path in ("learning/postmortem.py", "web/api.py"):
        tree = ast.parse(source(*path.split("/")))
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and (
                    fn.name in ("aggregate", "_lesson", "_postmortem_summary")):
                literals = [n.value for n in ast.walk(fn) if isinstance(n, ast.Constant)
                            and n.value == money_confidence.FLOOR_DAYS and not isinstance(n.value, bool)]
                assert literals == [], f"{path}:{fn.name} types the floor as {literals}"
    assert "FLOOR_DAYS" in source("learning", "postmortem.py")
    # The default really is the imported floor: 29 days is insufficient, 30 is not.
    assert pm.aggregate(days(29))["opening_drive"]["status"] == "insufficient"
    assert pm.aggregate(days(money_confidence.FLOOR_DAYS))["opening_drive"]["status"] == "sufficient"


def test_a_bucket_with_one_day_in_it_reported_a_percentage():
    """A conditional lesson counts the distinct dates INSIDE the bucket. Thirty days
    overall do not make a thirty-day bucket."""
    rows = days(40)
    rows[7]["bar_age_s"] = 500.0                      # one day in the bucket
    out = pm.aggregate(rows, bucket=lambda r: r.get("bar_age_s", 0) > 300)["opening_drive"]

    assert out["n_days"] == 1
    assert out["status"] == "insufficient" and out["lesson"] is None


# ------------------------------------------------------------ at the floor
def test_at_the_floor_the_lesson_describes_and_forecasts_nothing():
    """Thirty losing days of time-and-volatility cost: a lesson, in code, that says
    it describes past days."""
    rows = days(30, net=-8.0, vol=-10.0)
    out = pm.aggregate(rows)["opening_drive"]
    assert out["status"] == "sufficient"
    assert "30 of 30 losing days" in out["lesson"]
    assert "forecasts nothing" in out["lesson"]

    # Thirty days of which only seven lose is seven observations of a LOSING day.
    mixed = days(23, net=5.0, vol=1.0) + days(7, net=-8.0, vol=-10.0)
    for i, r in enumerate(mixed):
        r["market_date"] = (dt.date(2026, 7, 1) + dt.timedelta(days=i)).isoformat()
    out = pm.aggregate(mixed)["opening_drive"]
    assert out["status"] == "sufficient" and out["lesson"] is None


# ------------------------------------------------------------ the served sentence
def test_the_served_summary_called_two_days_a_finding():
    """Through the endpoint: eleven explained trades on two dates say '2 of 30' and
    'Description only, not a finding', and carry no lesson."""
    keys = [f"o{i}>c{i}#0" for i in range(11)]
    rows = {}
    for i, key in enumerate(keys):
        day = "2026-09-28" if i < 6 else "2026-09-29"
        rows[key] = {**stored(day, 1)[0], "trip_key": key}

    class Trip:
        def __init__(self, i):
            self.closed_at = dt.datetime(2026, 9, 28 + (i >= 6), 15, 0, tzinfo=dt.UTC)

    trips = [Trip(i) for i in range(11)]
    out = api._postmortem_summary(trips, keys, rows, dt.datetime(2026, 10, 1, 15, 0, tzinfo=dt.UTC))

    entry = out["strategies"]["opening_drive"]
    assert (entry["n_days"], entry["n_trades"], entry["floor_days"]) == (2, 11, 30)
    assert entry["status"] == "insufficient" and entry["lesson"] is None
    assert "opening_drive: 2 of 30 explained market dates (28 more needed)." in out["line"]
    assert "Description only, not a finding." in out["line"]
    assert "%" not in out["line"], "a percentage was printed below the floor"
    assert out["complete"] == 11 and out["waiting"] == 0 and out["late"] == 0


def test_the_summary_counted_trades_with_no_row_as_explained():
    rows = {"a>b#0": {**stored("2026-09-28", 1)[0]}}

    class Trip:
        def __init__(self, hours_ago):
            self.closed_at = dt.datetime(2026, 10, 1, 15, 0, tzinfo=dt.UTC) - dt.timedelta(hours=hours_ago)

    trips = [Trip(1), Trip(0.01), Trip(0.5)]
    out = api._postmortem_summary(trips, ["a>b#0", "c>d#0", "e>f#0"], rows,
                                  dt.datetime(2026, 10, 1, 15, 0, tzinfo=dt.UTC))
    assert out["complete"] == 1 and out["waiting"] == 2 and out["late"] == 1
    assert out["strategies"]["opening_drive"]["n_trades"] == 1

