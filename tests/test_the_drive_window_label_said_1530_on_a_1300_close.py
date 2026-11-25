"""D2 of the half-day rehearsal (24 Nov 2026): the page said the opening drive's window ends at 15:30 on a 13:00 close.

``web.api._drive_window`` returned ``open + opening_drive_end_min`` and never looked at the close, so on Fri 27 Nov 2026 and
Thu 24 Dec 2026 (the two 13:00 closes of 2026) the Features row, ``/api/opening_drive`` and the page's chip said
"09:31-15:30 ET" for a drive that cannot fire after 12:38: the engine refuses every new position from 12:39:00
(``tbot.risk.exits.too_late_to_open``: the flatten window plus one cycle before the close). DISPLAY ONLY: the engine's gate was
always right; the label was a second copy of the arithmetic that did not know the close.

The window now ends at the earlier of the configured end and the first minute the engine takes no new position. Every test is
named after the way it goes wrong, and each full-session value below is the old value, unchanged.
"""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from tbot.config import load_config
from tbot.market_calendar import ET, session_for
from tbot.risk.exits import ExitRules, event_aware_rules, too_late_to_open
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app

HALF = dt.date(2026, 11, 27)          # Friday after Thanksgiving: closes at 13:00 ET
XMAS_EVE = dt.date(2026, 12, 24)      # the other 13:00 close of 2026
FULL = dt.date(2026, 11, 25)          # Wednesday: a full 09:30 to 16:00 session
RELEASE_EVE = dt.date(2026, 10, 20)   # the eve of the Q3 earnings report: the flatten window is 30 minutes


def noon(day: dt.date) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=ET)


def window(day: dt.date, **cfg):
    return api_mod._drive_window({**load_config({}), **cfg}, now=noon(day))


def test_the_drive_window_label_said_1530_on_a_1300_close():
    """The mistake itself: a 13:00 close was given the label of a 16:00 one."""
    for day in (HALF, XMAS_EVE):
        assert session_for(day).is_early_close
        got = window(day)
        assert got is not None
        assert got["end"] == "12:39", got
        assert got["label"] == "09:31-12:39 ET", got
        assert "15:30" not in got["label"], got


def test_a_full_session_kept_its_1530_end():
    """The clamp binds on a short session only: Wednesday 25 Nov is exactly what it was."""
    got = window(FULL)
    assert got == {"start": "09:31", "end": "15:30", "label": "09:31-15:30 ET"}, got


def test_the_label_ended_after_the_minute_the_engine_stops_opening():
    """The label's end is the engine's own gate, not a second typed number: at that minute ``too_late_to_open`` is True and a
    minute before it is False, on both half days, with the cycle read from the same configuration."""
    cfg = load_config({})
    for day in (HALF, XMAS_EVE):
        end = window(day)["end"]
        hh, mm = (int(x) for x in end.split(":"))
        rules = event_aware_rules(noon(day), ExitRules(cycle_seconds=float(cfg["cycle_seconds"])))
        at_end = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)
        assert too_late_to_open(at_end, rules) is True, (day, end)
        assert too_late_to_open(at_end - dt.timedelta(seconds=1), rules) is False, (day, end)


def test_the_drive_label_ignored_the_configured_cycle():
    """The engine refuses new positions from ``close - (flatten window + one cycle)``, and the cycle is a setting (``cycle_seconds``).
    The label reads the cycle from the SAME configuration it is given: a 90 s cycle moves the first refused second to 12:38:30 and the
    label to 12:38; 120 s gives 12:38:00; 30 s gives 12:39:30 and 60 s the 12:39:00 that every other test pins. A label that kept the
    default 60 s whatever the configuration said was green on every test before this one."""
    for cycle, end, first_refused in ((90, "12:38", (12, 38, 30)), (120, "12:38", (12, 38, 0)), (30, "12:39", (12, 39, 30)),
                                      (60, "12:39", (12, 39, 0))):
        got = window(HALF, cycle_seconds=float(cycle))
        assert got is not None and got["end"] == end, (cycle, got)
        assert got["label"] == f"09:31-{end} ET", (cycle, got)
        rules = event_aware_rules(noon(HALF), ExitRules(cycle_seconds=float(cycle)))
        refused = dt.datetime(2026, 11, 27, *first_refused, tzinfo=ET)
        assert too_late_to_open(refused, rules) is True, (cycle, refused)
        assert too_late_to_open(refused - dt.timedelta(seconds=1), rules) is False, (cycle, refused)


def test_a_release_eve_label_ignored_the_longer_flatten_window():
    """On the eve of a Tesla report the flatten window is 30 minutes, so the engine stops opening at 15:29 and the label says
    so (it said 15:30)."""
    got = window(RELEASE_EVE)
    assert got["end"] == "15:29" and got["label"] == "09:31-15:29 ET", got


def test_a_window_inside_the_clamp_was_moved():
    """A rolled-back window (09:46-09:58) is entirely before the cutoff and must not be touched by it, on a half day too."""
    got = window(HALF, opening_drive_first_entry_min=16.0, opening_drive_end_min=28.0)
    assert got["label"] == "09:46-09:58 ET", got


def test_a_window_that_ends_before_it_starts_was_drawn():
    """The window is a window only if the start is before the clamped end: a start after the engine stops opening (a first-entry
    minute of 300 on a 13:00 close) is unreadable, said as ``None``, never drawn as a reversed range."""
    assert window(HALF, opening_drive_first_entry_min=300.0, opening_drive_end_min=360.0) is None


def test_an_unreadable_window_was_clamped_into_a_readable_one():
    """The old refusals stand: absurd, non-finite, boolean and reversed values give ``None``, not a clamped guess."""
    for bad in (dict(opening_drive_end_min=1e308), dict(opening_drive_end_min=float("nan")),
                dict(opening_drive_first_entry_min=True), dict(opening_drive_first_entry_min=10.0, opening_drive_end_min=5.0)):
        assert window(HALF, **bad) is None, bad


def test_the_half_day_label_never_reached_the_cycle_seconds_it_did_not_have():
    """A partial configuration with no ``cycle_seconds`` (a hand-built page state) is read with the default cycle, not refused."""
    got = api_mod._drive_window({"opening_drive_first_entry_min": 1.0, "opening_drive_end_min": 360.0}, now=noon(HALF))
    assert got is not None and got["end"] == "12:39", got


def test_the_routes_served_the_old_label_on_the_half_day(monkeypatch):
    """Through the served routes: ``/api/opening_drive`` and the Features row both carry the clamped label on 27 Nov."""
    monkeypatch.setattr(api_mod, "market_date", lambda _now=None: HALF)
    cfg = load_config({})
    client = TestClient(create_app(DashboardState(config=cfg)))
    assert client.get("/api/opening_drive").json()["window"]["label"] == "09:31-12:39 ET"
    row = next(r for r in client.get("/api/features").json()["features"] if r["name"] == "opening drive")
    assert "09:31-12:39 ET" in row["evidence"] and "09:31-15:30 ET" not in row["evidence"], row["evidence"]


def test_the_label_followed_the_session_a_weekend_looks_back_to():
    """On the Saturday after a half day the helper looks back to the last session, as before, and says its window."""
    got = api_mod._drive_window(load_config({}), now=dt.datetime(2026, 11, 28, 12, 0, tzinfo=ET))
    assert got["label"] == "09:31-12:39 ET", got


def test_the_look_back_over_the_christmas_holiday_found_the_half_day():
    """Christmas Day is shut; the helper walks back to 24 Dec and reads ITS close."""
    got = api_mod._drive_window(load_config({}), now=dt.datetime(2026, 12, 25, 12, 0, tzinfo=ET))
    assert got["label"] == "09:31-12:39 ET", got
