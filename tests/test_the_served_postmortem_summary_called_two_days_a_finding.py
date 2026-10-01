"""The served post-mortem summary stated a handful of days as a lesson (PM-2).

PM-1 pinned the pure aggregate (``test_an_aggregate_lesson_below_the_floor_was_called_a_finding.py``).
These tests go through the SERVED summary (``/api/trades`` -> ``postmortem_summary``),
which is what the page prints: the floor is applied once, in code, imported and
never retyped by the endpoint, and the sentence below it says "not a finding".
"""
import ast
import datetime as dt

from tbot.learning import money_confidence
from tbot.web import api
from tests.postmortem_wiring_support import source


def stored(day: str, n: int, *, net=-8.0, vol=-10.0, strategy="opening_drive", status="complete"):
    return [{"status": status, "strategy": strategy, "market_date": day,
             "move_usd": 2.0, "volatility_usd": vol, "decay_usd": 0.0, "spread_usd": 0.0,
             "venue_fill_usd": 0.0, "unexplained_usd": 0.0, "fees": 0.0, "net": net}
            for _ in range(n)]


def test_the_endpoint_retyped_the_floor_instead_of_importing_it():
    tree = ast.parse(source("web", "api.py"))
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name == "_postmortem_summary":
            literals = [n.value for n in ast.walk(fn) if isinstance(n, ast.Constant)
                        and n.value == money_confidence.FLOOR_DAYS and not isinstance(n.value, bool)]
            assert literals == [], f"the endpoint types the floor as {literals}"
            break
    else:
        raise AssertionError("_postmortem_summary is gone")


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

