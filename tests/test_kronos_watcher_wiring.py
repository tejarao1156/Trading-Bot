"""``tbot.research.kronos_watcher.KronosWatcher``: off by default, pinned off for real
money, never raises, and writes a forecast row for each horizon it is given.

Modeled on ``tests/test_macd_rsi_watch_logic.py``'s own pin and wiring tests.
"""
from __future__ import annotations

import datetime as dt

from test_kronos_forecast_point_in_time import FakePredictor, bars_ending_at, et

from tbot.research.kronos_watcher import (
    KronosWatcher,
    kronos_watch_allowed,
)

ONE_MIN = dt.timedelta(minutes=1)


def _watcher(tmp_path, bars, *, config=None, env=None, horizons=(5, 15), predictor_factory=None):
    cfg = {"kronos_watch_enabled": True}
    if config:
        cfg.update(config)
    watcher = KronosWatcher(
        data_dir=str(tmp_path), config=cfg, env={} if env is None else env,
        tsla_bars=lambda now: bars, horizons_minutes=horizons,
        predictor_factory=predictor_factory if predictor_factory is not None
                          else (lambda: FakePredictor()))
    return watcher


# --------------------------------------------------------------------- off by default
def test_kronos_watch_is_off_by_default():
    """CLAUDE.md "Working with BMAD" section 4: a new strategy's switch is off by
    default on anything but an explicit paper-shadow setting. An empty config (the
    shape a fresh settings table or a brand-new deploy has) must not run it."""
    ok, why = kronos_watch_allowed({}, {})
    assert ok is False and "kronos_watch_enabled" in why


def test_kronos_watch_enabled_must_be_exactly_true():
    for value in (False, "true", 1, None, "True"):
        ok, _why = kronos_watch_allowed({"kronos_watch_enabled": value}, {})
        assert ok is False, value
    ok, why = kronos_watch_allowed({"kronos_watch_enabled": True}, {})
    assert ok is True and why == ""


# --------------------------------------------------------------- pinned off, real money
def test_the_kronos_watcher_ran_with_real_money_credentials(tmp_path):
    """Record-only is still pinned off for real money: with any real-money venue's
    credentials, a prod profile, or the switch not exactly true, the watcher runs no
    forecast and writes no file. The same config with a paper environment DOES run."""
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, 40)
    for env in ({"IBKR_ACCOUNT": "x"}, {"HOOD_USERNAME": "x"}, {"TBOT_PROFILE": "prod"},
               {"TBOT_PROFILE": "production"}):
        label = next(iter(env))
        watcher = _watcher(tmp_path / f"pinned-{len(env)}-{label}", bars, env=env)
        out = watcher.run_cycle(now)
        assert out["ran"] is False and "pinned off" in out["why"], (env, out)
        assert not (tmp_path / f"pinned-{len(env)}-{label}" / "kronos_watch").exists()
        if "IBKR_ACCOUNT" in env or "HOOD_USERNAME" in env:
            assert "credentials for" in out["why"], out

    for value in (False, "true", 1, None):
        watcher = _watcher(tmp_path / f"off-{value}", bars, config={"kronos_watch_enabled": value})
        out = watcher.run_cycle(now)
        assert out["ran"] is False

    watcher = _watcher(tmp_path / "paper", bars)
    out = watcher.run_cycle(now)
    assert out["ran"] is True
    assert (tmp_path / "paper" / "kronos_watch").exists()


# ------------------------------------------------------------------------- the cycle
def test_a_kronos_cycle_wrote_a_forecast_row_per_horizon(tmp_path):
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, 40)
    watcher = _watcher(tmp_path, bars, horizons=(5, 15))
    out = watcher.run_cycle(now)
    assert out["ran"] is True
    assert set(out["horizons"]) == {5, 15}
    rows = watcher.log.read_day("TSLA", now.date())
    forecasts = [r for r in rows if r["kind"] == "forecast"]
    assert {r["horizon_minutes"] for r in forecasts} == {5, 15}
    for r in forecasts:
        assert r["error"] is None


def test_a_naive_cycle_clock_was_silently_treated_as_eastern(tmp_path):
    bars = bars_ending_at(et(2026, 10, 27, 9, 59), 40)
    watcher = _watcher(tmp_path, bars)
    out = watcher.run_cycle(dt.datetime(2026, 10, 27, 10, 0))     # no tzinfo
    assert out["ran"] is False and "timezone" in out["why"]


def test_the_watcher_throttles_its_own_cadence(tmp_path):
    """CLAUDE.md section 6: "one slow host cannot consume the cycle budget." The
    watcher must not re-forecast every 60-second cycle; it runs on its own, slower
    interval."""
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, 40)
    watcher = _watcher(tmp_path, bars)
    first = watcher.run_cycle(now)
    assert first["ran"] is True
    second = watcher.run_cycle(now + dt.timedelta(minutes=1))
    assert second["ran"] is False and "not due" in second["why"]
    third = watcher.run_cycle(now + dt.timedelta(minutes=16))
    assert third["ran"] is True


# -------------------------------------------------------------------- never raises
def test_a_bar_reader_exception_escaped_the_cycle(tmp_path):
    """A bars callable that raises (a disk error, a corrupt bar file) must not escape
    `run_cycle` -- CLAUDE.md section 6: "a cycle never raises"."""
    now = et(2026, 10, 27, 10, 0)

    def boom(_now):
        raise RuntimeError("the bar book blew up")

    watcher = KronosWatcher(data_dir="unused", config={"kronos_watch_enabled": True}, env={},
                            tsla_bars=boom, predictor_factory=lambda: FakePredictor())
    out = watcher.run_cycle(now)                      # must not raise
    assert out["ran"] is False, out      # a cycle that never read a bar did not "run"
    assert watcher.last_problem and "RuntimeError" in watcher.last_problem
    assert out["horizons"] == {}         # no horizon was even attempted


def test_one_horizon_failing_did_not_stop_the_other(tmp_path, monkeypatch):
    """One failing horizon must not stop the rest, matching the macd/rsi watcher's
    own `_guarded` per-symbol isolation."""
    import tbot.research.kronos_watcher as kw

    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, 40)
    watcher = _watcher(tmp_path, bars, horizons=(5, 15))

    real_forecast = kw.forecast

    def flaky(bars_, *, now, horizon_minutes, predictor, **kw2):
        if horizon_minutes == 5:
            raise RuntimeError("boom")
        return real_forecast(bars_, now=now, horizon_minutes=horizon_minutes,
                             predictor=predictor, **kw2)

    monkeypatch.setattr(kw, "forecast", flaky)
    out = watcher.run_cycle(now)
    assert out["ran"] is True
    assert out["horizons"][5] == {"error": "RuntimeError"}
    assert out["horizons"][15]["error"] is None
    rows = watcher.log.read_day("TSLA", now.date())
    assert {r["horizon_minutes"] for r in rows if r["kind"] == "forecast"} == {15}


def test_the_watcher_with_no_predictor_recorded_why_not(tmp_path):
    """Before a caller ever installs torch, the watcher is still usable: it records
    `error="no predictor loaded"` rather than raising or silently doing nothing."""
    now = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(now - ONE_MIN, 40)
    watcher = _watcher(tmp_path, bars, predictor_factory=lambda: None)
    out = watcher.run_cycle(now)
    assert out["ran"] is True
    rows = watcher.log.read_day("TSLA", now.date())
    forecasts = [r for r in rows if r["kind"] == "forecast"]
    assert forecasts and all(r["error"] == "no predictor loaded" for r in forecasts)


# --------------------------------------------------------------------------- grading
def test_a_kronos_grade_was_written_before_its_horizon_closed(tmp_path):
    """CLAUDE.md section 5: "reflections resolve only after the full outcome window" --
    a grade must appear only once the resolving bar is itself a settled bar at or
    before the current clock, never estimated early."""
    start = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(start - ONE_MIN, 40)
    watcher = _watcher(tmp_path, bars, horizons=(5,))
    watcher.run_cycle(start)
    rows_before = watcher.log.read_day("TSLA", start.date())
    assert not any(r["kind"] == "grade" for r in rows_before)

    # Advance the clock past the 5-minute horizon and supply the bars that resolve it,
    # including the target minute itself, now settled.
    later = start + dt.timedelta(minutes=16)
    extended = bars_ending_at(later - ONE_MIN, 56)
    watcher2 = KronosWatcher(data_dir=str(tmp_path), config={"kronos_watch_enabled": True},
                             env={}, tsla_bars=lambda now: extended,
                             predictor_factory=lambda: FakePredictor(), horizons_minutes=(5,))
    watcher2.run_cycle(later)
    rows_after = watcher2.log.read_day("TSLA", start.date())
    grades = [r for r in rows_after if r["kind"] == "grade"]
    assert grades, "the 5-minute horizon has long since closed and should be graded"
    assert grades[0]["direction_correct"] in (True, False)
    assert grades[0]["lazy_direction_correct"] in (True, False)


def test_a_kronos_grade_used_a_bar_that_had_not_yet_closed(tmp_path):
    """The resolving bar itself must be a SETTLED bar, not merely present in the
    watcher's bar supply: a buggy (or live, mid-minute) bars callable can hand back a
    bar that is still forming. Grading on it would be the same mistake as a same-bar
    fill in a backtest (CLAUDE.md section 5)."""
    start = et(2026, 10, 27, 10, 0)
    bars = bars_ending_at(start - ONE_MIN, 40)
    watcher = _watcher(tmp_path, bars, horizons=(5,))
    watcher.run_cycle(start)                           # forecast target: start+4min

    forming_now = start + dt.timedelta(minutes=4)      # the target bar just OPENED
    forming_bars = bars_ending_at(forming_now, 44)      # includes a bar at ts=forming_now,
                                                         # whose own close is forming_now+1min
    watcher2 = KronosWatcher(data_dir=str(tmp_path), config={"kronos_watch_enabled": True},
                             env={}, tsla_bars=lambda now: forming_bars,
                             predictor_factory=lambda: FakePredictor(), horizons_minutes=(5,))
    watcher2.run_cycle(forming_now)
    rows = watcher2.log.read_day("TSLA", start.date())
    assert not any(r["kind"] == "grade" for r in rows), (
        "graded on a bar that had not yet closed")
