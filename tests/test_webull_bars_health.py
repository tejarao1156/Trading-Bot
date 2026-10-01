"""WB-D health (design 5.8, tests H1 to H6): the ``webull_bars`` ladder row.

The 27 Sep design said a non-critical row would not cap the ladder. The code
says otherwise (``ops/health.py``): any registered source that is not HEALTHY
or UNKNOWN puts the desk at L3 (half size, 0.75 ceiling), and one recorded
failure makes a source DEGRADED. So the row exists only in ``on`` mode, judges
content freshness rather than requests, and records a failure only after three
consecutive in-session cycles with no usable series. A persistent loss in
``on`` mode lowers the desk to L3 (decision D6, the default).

Every test is named after the mistake it guards and was mutation proven.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry, Status
from tests.test_webull_bars_wiring import (
    CLOSED_DAY,
    DAY,
    SATURDAY,
    WINDOW,
    FakeBarReader,
    et,
    make_app,
    new_stage,
)

ROW = "webull_bars"


def ladder_target(registry: SourceRegistry, now: dt.datetime):
    return CapabilityLadder(registry)._target(
        now, market_open=True, kill_switch=False, has_unpriceable_position=False)


def cycle(stage, k: int, *, start=WINDOW) -> dt.datetime:
    at = start + dt.timedelta(minutes=k)
    stage.begin_cycle(at)
    stage.refresh(at)
    return at


@pytest.mark.parametrize("bars,present", [("on", True), ("shadow", False),
                                          (None, False)])
def test_the_bars_source_had_no_health_row(tmp_path, monkeypatch, bars, present):
    """H1. An outage invisible on ``/api/health``. ``on`` registers the row
    (non-critical, ungrouped); ``off`` and ``shadow`` register nothing."""
    app, _ = make_app(tmp_path, monkeypatch, bars=bars, reader=FakeBarReader())
    try:
        assert (ROW in app.registry.sources) is present
        if present:
            row = app.registry.get(ROW)
            assert row.critical is False and row.group is None
            assert row.sparse is False and row.expected_gap_s == 120.0
    finally:
        app.close()


def test_one_missed_bars_fetch_halved_the_desk(tmp_path):
    """H2 (E13). One failed request makes a source DEGRADED and a degraded
    source puts the desk at L3. A single missed fetch, whether mid-session
    with bars held or at a cold start with nothing yet, must record no failure,
    leave the row healthy or unknown, and leave the ladder at L4."""
    # (a) bars held, then one fetch fails
    reader = FakeBarReader()
    stage, registry = new_stage(tmp_path / "a", reader=reader)
    cycle(stage, 0)
    reader.fail = True
    at = cycle(stage, 1)
    reader.fail = False
    row = registry.get(ROW)
    assert row.status(at) is Status.HEALTHY, row.status(at)
    assert registry.group_impaired(at) == []
    assert ladder_target(registry, at)[0] is Level.L4_FULL

    # (b) cold start: the very first fetch fails, the next works
    reader = FakeBarReader()
    reader.fail = True
    stage, registry = new_stage(tmp_path / "b", reader=reader)
    at = cycle(stage, 0)
    assert registry.get(ROW).status(at) is not Status.DEGRADED
    assert registry.get(ROW).status(at) is not Status.DEAD
    assert registry.group_impaired(at) == []
    assert ladder_target(registry, at)[0] is Level.L4_FULL
    reader.fail = False
    at = cycle(stage, 1)
    assert registry.get(ROW).status(at) is Status.HEALTHY


def test_a_persistent_bars_outage_left_the_ladder_at_full_size(tmp_path):
    """H3. A real loss must lower the desk. Three unusable in-session cycles, or
    content older than 240 seconds, put ``webull_bars`` in ``group_impaired``
    and the ladder at L3 naming it."""
    # three cycles with no usable series at all
    reader = FakeBarReader()
    reader.fail = True
    stage, registry = new_stage(tmp_path / "a", reader=reader)
    for k in range(3):
        at = cycle(stage, k)
    assert ROW in registry.group_impaired(at)
    level, reason = ladder_target(registry, at)
    assert level is Level.L3_REDUCED and ROW in reason

    # the feed dies AFTER delivering bars: the book keeps serving old finals
    # (so the series stays usable) and the content ages past 240 seconds
    reader = FakeBarReader()
    stage, registry = new_stage(tmp_path / "b", reader=reader)
    cycle(stage, 0)
    reader.raises = True
    for k in range(1, 7):
        at = cycle(stage, k)
    assert registry.get(ROW).status(at) in (Status.DEGRADED, Status.DEAD)
    assert ROW in registry.group_impaired(at)
    level, reason = ladder_target(registry, at)
    assert level is Level.L3_REDUCED and ROW in reason


def test_shadow_bars_health_moved_the_ladder(tmp_path):
    """H4. A shadow row capping a live desk makes 'shadow changes nothing'
    false. A shadow session with a failing reader: no row, no impairment, the
    ladder where it was."""
    reader = FakeBarReader()
    reader.fail = True
    stage, registry = new_stage(tmp_path, "shadow", reader=reader)
    before = ladder_target(registry, WINDOW)
    for k in range(6):
        at = cycle(stage, k)
    assert ROW not in registry.sources
    assert registry.group_impaired(at) == []
    assert ladder_target(registry, at) == before


@pytest.mark.parametrize("closed_at", [
    pytest.param(et(2, 0), id="02:00 ET"),
    pytest.param(et(12, 0, day=SATURDAY), id="a Saturday"),
    pytest.param(et(12, 0, day=CLOSED_DAY), id="2026-07-03 closure"),
])
def test_a_bars_outage_outside_the_session_degraded_the_desk(tmp_path, closed_at):
    """H5. A weekend or an overnight read as an outage. Nothing is recorded when
    no session is open, however many cycles fail, and the next session's status
    is unknown or healthy."""
    reader = FakeBarReader()
    reader.fail = True
    stage, registry = new_stage(tmp_path, reader=reader)
    for k in range(10):
        cycle(stage, k, start=closed_at)
    row = registry.get(ROW)
    assert row.last_failure is None and row.last_success is None
    assert row.status(closed_at) is Status.UNKNOWN
    reader.fail = False
    at = cycle(stage, 0, start=et(9, 31, 9))
    assert row.status(at) in (Status.HEALTHY, Status.UNKNOWN)
    assert registry.group_impaired(at) == []


def test_a_delayed_feed_read_as_a_healthy_source(tmp_path):
    """H6. A refused (delayed) series counted as a success. The host answers
    every cycle, but a 15-minute-late series is unusable: no success is ever
    recorded, and a failure only after the third cycle."""
    reader = FakeBarReader(delay=15.0)
    stage, registry = new_stage(tmp_path, reader=reader)
    row = registry.get(ROW)
    for k in range(2):
        at = cycle(stage, k)
        assert row.last_success is None and row.last_failure is None
    at = cycle(stage, 2)
    assert row.last_success is None, "a refused series was recorded as a success"
    assert row.last_failure is not None and "delayed 15 min" in row.detail
    assert ROW in registry.group_impaired(at)
    assert ladder_target(registry, at)[0] is Level.L3_REDUCED


def test_a_recovered_bars_feed_stayed_degraded(tmp_path):
    """After a persistent outage the first usable cycle clears the run: the row
    returns to healthy, so the ladder's confirmed-upgrade path can restore the
    desk, and one more unusable cycle starts a new run of one, not five."""
    reader = FakeBarReader()
    reader.fail = True
    stage, registry = new_stage(tmp_path, reader=reader)
    for k in range(4):
        at = cycle(stage, k)
    assert registry.get(ROW).status(at) is not Status.HEALTHY
    reader.fail = False
    at = cycle(stage, 4)
    assert registry.get(ROW).status(at) is Status.HEALTHY
    reader.delay = 15.0           # the same feed now answers late: one bad cycle
    at = cycle(stage, 5)
    assert registry.get(ROW).status(at) is Status.HEALTHY, (
        "the unusable run was not reset by the usable cycle")


def test_the_content_age_followed_the_request_not_the_bar(tmp_path):
    """The success is stamped with the newest final bar's end, not with the
    request: a feed answering with the same old bars every cycle ages."""
    reader = FakeBarReader()
    stage, registry = new_stage(tmp_path, reader=reader)
    at = cycle(stage, 0)
    row = registry.get(ROW)
    newest = stage.book.series("1m", at).newest_final_ts
    assert row.last_content_ts == newest + dt.timedelta(minutes=1)
    assert row.staleness_s(at) == pytest.approx(
        (at - newest - dt.timedelta(minutes=1)).total_seconds())
    assert newest.astimezone(ET).date() == DAY
