"""A sudden mid-session move, detected and graded, and never traded.

`opening_drive` measures only from the session open, so a 3% spike at 14:00 on a
flat day produces no signal at all. This closes that gap -- as a READING.

Buying the direction of a fast move is measured at 42.5-47.2% against the ~53%
an option needs, across five trigger variants and 478 events, flat in every
feature bucket (40.1-45.5%), and fading it collapsed out of sample. So
``test_a_shock_never_becomes_an_order`` is the test that matters most here.
"""
from __future__ import annotations

import datetime as dt
import pathlib

import pytest

from tbot.compute.shock import (
    DEFAULT_THRESHOLD,
    DEFAULT_WINDOW_MIN,
    read_shock,
)
from tbot.risk.exits import SpotTrail

NOW = dt.datetime(2026, 9, 18, 18, 0, tzinfo=dt.UTC)


def _trail(points):
    """A real SpotTrail, built through its own public `note`."""
    t = SpotTrail()
    for mins_ago, px in points:
        t.note(px, NOW - dt.timedelta(minutes=mins_ago))
    return t


def test_a_sharp_move_is_detected_with_its_direction():
    t = _trail([(9, 100.0), (6, 101.0), (3, 102.5), (0, 103.0)])
    s = read_shock(t, NOW)
    assert s is not None
    assert s.direction == "up"
    assert s.move == pytest.approx(0.03, abs=1e-6)
    assert s.tag == "shock_up"


def test_a_sharp_fall_is_detected_too():
    t = _trail([(9, 100.0), (6, 99.0), (3, 98.0), (0, 97.0)])
    s = read_shock(t, NOW)
    assert s is not None and s.direction == "down" and s.tag == "shock_down"


def test_an_ordinary_wiggle_is_not_a_shock():
    """TSLA's median 15-minute move is 0.237%; a detector that fires on that
    teaches nothing about shocks."""
    t = _trail([(9, 100.0), (6, 100.1), (3, 100.2), (0, 100.3)])
    assert read_shock(t, NOW) is None


def test_the_window_ends_now_and_never_spans_it():
    """Strictly causal. A move that finished before the window is not a shock now.

    Entering at the largest move inside a window produced a clean 60.1% "edge"
    in this project that collapsed to 50.5% once the look-ahead was removed;
    this dimension is where that mistake is easiest and most flattering.
    """
    # the 3% move happened 20-30 minutes ago; the last 10 minutes are flat
    t = _trail([(28, 100.0), (25, 103.0), (9, 103.0), (6, 103.0), (0, 103.0)])
    assert read_shock(t, NOW, window_min=10.0) is None


def test_a_thin_trail_yields_nothing_rather_than_a_number():
    """Two ticks is a feed artefact more often than a shock, and an empty trail
    after a restart must not produce a reading."""
    assert read_shock(SpotTrail(), NOW) is None
    assert read_shock(_trail([(5, 100.0), (0, 103.0)]), NOW) is None


def test_a_zero_reference_is_refused():
    t = SpotTrail()
    t._points = [(NOW - dt.timedelta(minutes=m), 0.0) for m in (9, 6, 3)]
    assert read_shock(t, NOW) is None


def test_the_threshold_sits_in_the_measured_tail():
    """0.237% median, 1.025% p95 over 15 minutes -- 2% over 10 is the tail."""
    assert DEFAULT_THRESHOLD >= 0.015
    assert DEFAULT_WINDOW_MIN <= SpotTrail.WINDOW_MIN * 2, (
        "the window cannot exceed what the trail retains")


# --------------------------------------------------------------- the wiring
def test_the_reading_reaches_the_grader_from_where_the_engine_exists():
    """The first draft read `state.engine.spot_trail` inside the proposer.

    The proposer is handed a `DashboardState`, which carries no engine and no
    trail, so it would have been silently inert -- the "built, tested and never
    called" defect this repository has shipped five times in one day. It now
    lives in `_record_signal_readings`, where `self.engine` genuinely exists.
    """
    import tbot.app as app_mod
    from tbot.web.api import DashboardState

    assert "engine" not in DashboardState.__dataclass_fields__, (
        "if the dashboard ever gains an engine handle, re-check this wiring "
        "-- and note the dashboard is read-only by test")

    src = pathlib.Path(app_mod.__file__).read_text()
    i = src.index("def _record_signal_readings")
    body = src[i:i + 3000]
    assert "self.engine.spot_trail" in body, "the shock reads no trail"
    assert "result.signal_readings.append" in body, "it reaches no grader"
    assert "self._record_signal_readings(result, snap)" in src, "never called"


def test_a_shock_never_becomes_an_order():
    """The measurement that forbids it: 42.5-47.2% continuation, five variants,
    flat across every feature bucket, and the fade failed out of sample.

    The reading is emitted with `cleared=False` so no path can mistake it for a
    signal that met the acting bar.
    """
    import tbot.app as app_mod

    src = pathlib.Path(app_mod.__file__).read_text()
    i = src.index("def _record_signal_readings")
    body = src[i:i + 3000]
    assert "(sk.tag, sk.direction, abs(sk.move), False)" in body, (
        "a shock reading must be recorded as NOT having cleared the bar")
    for forbidden in ("OrderIntent", "submit(", "intents.append"):
        assert forbidden not in body, f"the shock path touches {forbidden}"


# ------------------------------------------------------- seen on the screen
def test_the_shock_is_published_served_and_rendered():
    """An event lasting minutes that appears nowhere is the same as not existing.

    It was recorded into the graded record and written to the log, and the log
    is not a place anyone is watching during the two minutes a shock is live.
    """
    import tbot.app as app_mod
    import tbot.web.api as api_mod
    from tbot.web.api import DashboardState

    assert "shock" in DashboardState.__dataclass_fields__, (
        "the dashboard cannot carry a shock")

    app_src = pathlib.Path(app_mod.__file__).read_text()
    assert "self.dashboard.shock = sk" in app_src, "the cycle publishes nothing"

    api_src = pathlib.Path(api_mod.__file__).read_text()
    assert '"shock": (None if state.shock is None else {' in api_src, (
        "/api/market does not serve it")

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert 'id="c-shock"' in page, "there is no chip to show it"
    assert "SHOCK UP" in page and "SHOCK DOWN" in page


def test_a_dump_is_not_coloured_green():
    """Colouring both directions green would be the page cheering a fall."""
    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    body = page[page.index("const el=$(\"c-shock\")"):][:900]
    assert 'up?"up":"neg"' in body.replace(" ", ""), (
        "direction does not drive the colour")


def test_the_banner_never_reads_as_a_buy_signal():
    """The page must not contradict its own evidence.

    42.5-47.2% continuation against a ~53% requirement, flat in every feature
    bucket. A chip reading "BUY" would be the dashboard recommending the one
    thing this repository has measured as losing.
    """
    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    body = page[page.index("const el=$(\"c-shock\")"):][:1200]
    assert "watching" in body, "the chip does not say it is only watching"
    for forbidden in ("BUY", "SELL", "ENTER", "opportunity"):
        assert forbidden not in body, f"the shock chip says {forbidden!r}"


def test_a_stale_shock_chip_is_cleared():
    """Published every cycle including the None, or the banner outlives the move."""
    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    body = page[page.index("const el=$(\"c-shock\")"):][:600]
    assert "el.hidden=true" in body.replace(" ", ""), (
        "the chip is never hidden again once shown")
