"""OPS-D1, the counter-case: a guard that can refuse an order must be shown
not to refuse one it should not.

A guard on the one path that sends orders costs a stop that is never sent if it
misfires, so every test here is a cycle that is slow, or short of the limit, or
not a cycle the guard was written for -- and each must go out exactly as it did
before the guard existed.
"""
import datetime as dt

import pytest

from tbot.config import DEFAULTS, load_config
from tbot.ops.hostclock import (
    GAP_DEFAULT_S,
    GAP_MAX_S,
    GAP_MIN_S,
    HOST_SLEEP_GAP_KEY,
    gap_threshold_s,
    hidden_seconds,
)
from tests._host_sleep_support import (
    INCIDENT_START,
    MIDDAY,
    FakeHost,
    SpyVenue,
    an_entry,
    build_engine,
    held_quote,
    snapshot_at,
)
from tests.legacy_friday import LEGACY_FRIDAY


def _slow_chain(host: FakeHost, seconds: float, *, hidden: float = 0.0):
    """A chain fetch that takes ``seconds`` awake, plus ``hidden`` asleep."""
    def fetch(now):
        host.run(seconds)
        if hidden:
            host.sleep(hidden, awake_s=0.0)
        return snapshot_at(now, held_quote())
    return fetch


def test_a_normal_cycle_still_submits():
    """A slow but awake cycle: 12 s of ingest with both clocks running, which is
    the live cadence. The flatten goes out and the position closes."""
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(host, venue, at=INCIDENT_START,
                          fetch_chain=_slow_chain(host, 12.0))
    engine.reconciled = True
    engine.begin_cycle(INCIDENT_START)

    result = engine.tick(INCIDENT_START)

    assert len(venue.sent) == 1, f"the exit was refused: {result.errors}"
    assert not engine.portfolio.open_positions
    assert not any(e.startswith(("host_sleep_gap:", "stale_clock:"))
                   for e in result.errors), result.errors
    assert engine.reconciled is True


def test_a_normal_cycle_still_opens():
    """The entry half of the same counter-case, at midday."""
    host = FakeHost(MIDDAY)
    venue = SpyVenue(clock=MIDDAY)
    engine = build_engine(host, venue, at=MIDDAY,
                          propose=lambda *_: [an_entry(MIDDAY)],
                          fetch_chain=_slow_chain(host, 12.0))
    engine.reconciled = True
    engine.begin_cycle(MIDDAY)

    result = engine.tick(MIDDAY)

    assert len(venue.sent) == 1, f"the entry was refused: {result.errors}"
    assert result.orders, result.errors
    assert not any(e.startswith(("host_sleep_gap:", "stale_clock:"))
                   for e in result.errors), result.errors


def test_a_bare_tick_with_no_loop_behind_it_still_submits():
    """``tick`` called directly -- a test, a replay, ``--once`` -- has no
    stopwatch armed by a loop and must behave exactly as it always did."""
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(host, venue, at=INCIDENT_START)
    engine.reconciled = True

    result = engine.tick(INCIDENT_START)

    assert len(venue.sent) == 1, result.errors


def test_an_engine_built_with_no_host_clock_at_all_still_submits():
    """The default: no injected clock, the real pair. A cycle that takes
    microseconds cannot have slept, on any machine."""
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(None, venue, at=INCIDENT_START)
    engine.reconciled = True

    result = engine.tick(INCIDENT_START)

    assert len(venue.sent) == 1, result.errors


@pytest.mark.parametrize("hidden, sends", [
    (10.0, True),     # a nap shorter than the limit: not a stall
    (19.0, True),     # just under
    (25.0, False),    # just over: the cycle's clock is no longer trusted
])
def test_the_limit_is_twenty_seconds_of_hidden_time(hidden, sends):
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    engine = build_engine(host, venue, at=INCIDENT_START,
                          fetch_chain=_slow_chain(host, 3.0, hidden=hidden))
    engine.reconciled = True

    result = engine.tick(INCIDENT_START)

    assert bool(venue.sent) is sends, (hidden, result.errors)


def test_the_limit_is_read_from_the_configuration_the_engine_was_given():
    """``host_sleep_gap_s`` is a setting: 60 s lets a 25 s hidden gap through."""
    host = FakeHost(INCIDENT_START)
    venue = SpyVenue(clock=INCIDENT_START)
    config = {**load_config(env={}), **LEGACY_FRIDAY, HOST_SLEEP_GAP_KEY: 60.0}
    engine = build_engine(host, venue, at=INCIDENT_START, config=config,
                          fetch_chain=_slow_chain(host, 3.0, hidden=25.0))
    engine.reconciled = True

    engine.tick(INCIDENT_START)

    assert len(venue.sent) == 1


def test_the_limit_has_a_default_a_range_and_an_environment_override():
    assert DEFAULTS[HOST_SLEEP_GAP_KEY] == GAP_DEFAULT_S == 20.0
    assert load_config(env={})[HOST_SLEEP_GAP_KEY] == 20.0
    assert load_config(env={"TBOT_HOST_SLEEP_GAP_S": "45"})[HOST_SLEEP_GAP_KEY] == 45.0
    # A typo that would switch the guard off is not honoured.
    for bad in ("0", "1", "100000", "-30"):
        got = load_config(env={"TBOT_HOST_SLEEP_GAP_S": bad})[HOST_SLEEP_GAP_KEY]
        assert got == 20.0, (bad, got)
    assert (GAP_MIN_S, GAP_MAX_S) == (5.0, 300.0)


def test_the_limit_is_a_bounded_setting_a_row_cannot_leave():
    from tbot.storage.config_table import BOUNDS, validate_overlay

    assert BOUNDS[HOST_SLEEP_GAP_KEY] == (5.0, 300.0)
    ok, _ = validate_overlay({HOST_SLEEP_GAP_KEY: 45.0}, DEFAULTS)
    assert ok == {HOST_SLEEP_GAP_KEY: 45.0}
    for bad in (0.0, 4.9, 301.0):
        ok, refused = validate_overlay({HOST_SLEEP_GAP_KEY: bad}, DEFAULTS)
        assert ok == {} and any(HOST_SLEEP_GAP_KEY in m for m in refused), (
            bad, ok, refused)


def test_a_limit_that_cannot_be_read_falls_back_to_the_default():
    for raw in (None, "twenty", True, float("nan"), float("inf"), 0, 4, 301, [20]):
        assert gap_threshold_s({HOST_SLEEP_GAP_KEY: raw}) == GAP_DEFAULT_S, raw
    assert gap_threshold_s(None) == GAP_DEFAULT_S
    assert gap_threshold_s({}) == GAP_DEFAULT_S
    assert gap_threshold_s({HOST_SLEEP_GAP_KEY: 45}) == 45.0


def test_hidden_time_is_never_negative_and_never_a_guess():
    utc = dt.UTC
    t0 = dt.datetime(2026, 10, 6, 12, 0, 0, tzinfo=utc)
    t1 = t0 + dt.timedelta(seconds=100)
    assert hidden_seconds(t0, 0.0, t1, 100.0) == 0.0          # awake
    assert hidden_seconds(t0, 0.0, t1, 130.0) == 0.0          # monotonic ran ahead
    assert hidden_seconds(t0, 0.0, t1, 2.0) == pytest.approx(98.0)
    assert hidden_seconds(t1, 0.0, t0, 0.0) == 0.0            # wall went back
    naive = dt.datetime(2026, 10, 6, 12, 0, 0)
    assert hidden_seconds(naive, 0.0, t1, 1.0) == 0.0         # never guessed
    assert hidden_seconds(t0, float("nan"), t1, 1.0) == 0.0
