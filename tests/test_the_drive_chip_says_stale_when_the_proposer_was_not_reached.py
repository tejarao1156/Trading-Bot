"""TEN-SEC, display half: the drive chip kept saying "drive up" after the proposer stopped.

The opening-drive reading is rewritten only when the proposer is reached. Measured on the
rehearsal (docs/audit/research/monday-rehearsal.md, the TEN-SEC row): it stayed ``fires:
true`` through four halted cycles while cycles kept publishing. ``/api/opening_drive`` served
the reading's ``at`` but no age and no verdict, so the chip drew a signal that was minutes old
as a live one. The server now serves ``age_s``, ``cycle_seconds``, ``view_at``, ``stale`` and
``stale_why`` -- decided in SESSION time, so the chip is not alarming all night -- and the
page draws a stale reading as stale, never as ``drive up``/``drive down``.

Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page

NOON = dt.datetime(2026, 10, 1, 11, 0, 30, tzinfo=ET)        # a Thursday, in session
NIGHT = dt.datetime(2026, 10, 1, 21, 0, 0, tzinfo=ET)        # the same day, market closed
CFG = {"symbol": "TSLA", "cycle_seconds": 60,
       "opening_drive_first_entry_min": 1, "opening_drive_end_min": 46}


def _reading(at, **kw):
    base = dict(at=at, fires=True, in_window=True, direction="up", move=0.0123,
                session_open=350.0, last=354.3, bar_age_s=42.0, why="up 1.23% from the open")
    base.update(kw)
    return SimpleNamespace(**base)


def _served(reading, *, view_at, when):
    state = DashboardState(config=dict(CFG))
    state.opening_drive = reading
    if view_at is not None:
        state.publish_cycle(CycleResult(at=view_at, level=Level.L4_FULL, market_open=True),
                            marks={}, snapshot=None, clusters=[])
    client = TestClient(create_app(state))
    # Frozen around the REQUEST only: building the app under a frozen ``date`` is a
    # pydantic metaclass conflict.
    with freeze_time(when):
        return client.get("/api/opening_drive").json()


def _chip(payload, tmp_path):
    return run_page(f"""
      renderDrive({js(payload)});
      const el = __els['c-drive'];
      __out = {{text: el.textContent, cls: el.className, title: el.title}};
    """, tmp_path=tmp_path)


def test_the_drive_chip_says_stale_when_the_proposer_was_not_reached(tmp_path):
    payload = {"available": True, "fires": True, "in_window": True, "direction": "up",
               "move": 0.0123, "bar_age_s": 42.0, "age_s": 312.0, "stale": True,
               "stale_why": "cycles kept publishing but the proposer was not reached",
               "market_closed": False, "why": "up 1.23% from the open",
               "window": {"label": "09:31-10:16 ET"}}
    chip = _chip(payload, tmp_path)
    assert "stale" in chip["text"], chip
    assert "312" in chip["text"], "the chip does not say how stale"
    assert "drive up" not in chip["text"] and "live" not in chip["cls"].split(), chip
    assert "above today's open" not in chip["text"] and "drive fires" not in chip["text"], chip     # F15
    assert "warn" in chip["cls"].split(), chip
    assert "the proposer was not reached" in chip["title"], "the title lost the reason"
    assert "bar 42s old" in chip["title"], "the title lost the existing bar age"
    assert "09:31-10:16 ET" in chip["title"], "the window label was dropped"


def test_a_fresh_drive_reading_stopped_saying_it_fires(tmp_path):
    """The other direction: a reading the server calls fresh is drawn exactly as before."""
    payload = {"available": True, "fires": True, "in_window": True, "direction": "up",
               "move": 0.0123, "bar_age_s": 42.0, "age_s": 8.0, "stale": False, "stale_why": "",
               "market_closed": False, "why": "up", "window": {"label": "09:31-10:16 ET"}}
    chip = _chip(payload, tmp_path)
    # F15 (24 Nov 2026): the chip used to say "drive up +1.23%", which was read as a direction. It says what is measured.
    # This payload has no previous-close figure, so that part reads "unknown" (never +0.00%).
    assert chip["text"] == "drive fires · above today's open +1.23% · vs previous close unknown", chip
    assert "live" in chip["cls"].split(), chip


def test_a_drive_reading_from_four_halted_cycles_still_said_it_fires():
    """A reading 5 minutes old with the view published 10 seconds ago, session open.

    ``fires`` is the reading's own value and is served unchanged -- it is the FLAG that must
    tell the page the reading is not current."""
    body = _served(_reading(NOON - dt.timedelta(minutes=5)),
                   view_at=NOON - dt.timedelta(seconds=10), when=NOON)
    assert body["fires"] is True
    assert body["stale"] is True, body
    assert 295 <= body["age_s"] <= 305
    assert body["cycle_seconds"] == 60.0
    assert body["view_at"] == (NOON - dt.timedelta(seconds=10)).isoformat()
    assert body["stale_why"], "a stale verdict with no reason"


def test_a_stale_drive_reading_was_judged_on_its_own_age_alone():
    """A reading just UNDER three cycles old, with cycles still publishing around it.

    150 s of market time is inside the 180 s limit, so its age alone says fresh. The view is
    145 s newer than it, which is more than 1.5 cycles: the proposer was not reached for
    two cycles in a row while the loop kept publishing."""
    body = _served(_reading(NOON - dt.timedelta(seconds=150)),
                   view_at=NOON - dt.timedelta(seconds=5), when=NOON)
    assert body["stale"] is True, body
    assert "proposer was not reached" in body["stale_why"], body["stale_why"]


def test_a_drive_reading_older_than_three_cycles_was_judged_by_the_view_alone():
    """The reading-age rule on its own: 200 s of market time old, with the published view no
    newer than the reading itself, so the "proposer not reached" rule has nothing to say (the
    whole loop stopped, not just the proposer). Only "older than three cycles" can call this
    one stale, and it must name that reason, not the other."""
    at = NOON - dt.timedelta(seconds=200)
    for view_at in (None, at + dt.timedelta(seconds=5)):
        body = _served(_reading(at), view_at=view_at, when=NOON)
        assert body["stale"] is True, (view_at, body)
        assert "market time old" in body["stale_why"], body["stale_why"]
        assert "proposer was not reached" not in body["stale_why"]
        assert 195 <= body["age_s"] <= 205


def test_a_drive_reading_just_inside_three_cycles_was_called_stale():
    """The other side of that line: 170 s old with the view alongside it is fresh (limit 180)."""
    at = NOON - dt.timedelta(seconds=170)
    body = _served(_reading(at), view_at=at + dt.timedelta(seconds=5), when=NOON)
    assert body["stale"] is False and body["stale_why"] == "", body


def test_a_live_drive_reading_was_called_stale():
    """Written this cycle by the proposer: 5 seconds old, the view 3 seconds old."""
    body = _served(_reading(NOON - dt.timedelta(seconds=5)),
                   view_at=NOON - dt.timedelta(seconds=3), when=NOON)
    assert body["stale"] is False and body["stale_why"] == ""
    assert body["fires"] is True


def test_the_drive_chip_called_a_closed_market_stale(tmp_path):
    """The same 5-minute-old reading at 21:00 ET: not stale, not alarming, and not applicable."""
    old = _reading(NIGHT - dt.timedelta(minutes=5), fires=False, in_window=False,
                   direction=None, move=0.002, why="outside the entry window")
    body = _served(old, view_at=NIGHT - dt.timedelta(seconds=10), when=NIGHT)
    assert body["stale"] is None, body
    assert body["stale_why"] == "market closed"
    assert body["market_closed"] is True
    chip = _chip({**body, "window": {"label": "09:31-10:16 ET"}}, tmp_path)
    assert chip["text"] == "drive: outside window", chip
    assert "warn" not in chip["cls"].split() and "stale" not in chip["text"]


def test_a_drive_that_fired_before_the_close_still_said_drive_up_all_night(tmp_path):
    """A closed market has no live drive, whatever the last reading said."""
    old = _reading(NIGHT - dt.timedelta(hours=5), fires=True, in_window=True)
    body = _served(old, view_at=NIGHT - dt.timedelta(seconds=10), when=NIGHT)
    chip = _chip(body, tmp_path)
    assert "drive up" not in chip["text"] and "live" not in chip["cls"].split(), chip
    assert "above today's open" not in chip["text"] and "drive fires" not in chip["text"], chip     # F15


def test_a_naive_drive_reading_time_was_guessed_into_a_zone():
    """A naive stamp is an error, not a default-to-UTC: served as an unknown age."""
    naive = _reading(dt.datetime(2026, 10, 1, 10, 55, 0))
    body = _served(naive, view_at=NOON - dt.timedelta(seconds=10), when=NOON)
    assert body["age_s"] is None and body["stale"] is None
    assert "no timezone-aware time" in body["stale_why"]


def test_a_reading_from_yesterday_looked_fresh_in_the_first_minutes_of_the_session():
    """09:31: yesterday's 15:59 reading is one minute of MARKET time old, but it is not
    today's. The first cycle of a session must not draw it as a current reading."""
    open_ish = dt.datetime(2026, 10, 2, 9, 31, 20, tzinfo=ET)
    yesterday = _reading(dt.datetime(2026, 10, 1, 15, 59, 30, tzinfo=ET))
    body = _served(yesterday, view_at=open_ish - dt.timedelta(seconds=5), when=open_ish)
    assert body["stale"] is True, body
    assert "earlier session" in body["stale_why"]


def test_the_drive_endpoint_with_no_reading_served_an_age():
    body = _served(None, view_at=None, when=NOON)
    assert body["available"] is False
    assert "stale" not in body and "age_s" not in body, "an age was invented for no reading"
