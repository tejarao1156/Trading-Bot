"""The application layer on a 13:00 close: ``Application.run_once`` at the cycle clocks of Fri 27 Nov 2026, with the steps spied.

``tests/test_rehearse_half_day_script.py`` runs the real ENGINE through a half day. This file runs the layer above it, the loop's
``run_once``, which holds the once-a-day steps (the parameter tuner, shadow auto-promotion, the drive's earn-back readiness, the big
moves record) and the record-only step after the tick (the MACD/RSI watcher; the market lane was the second until S1, 25 Nov 2026). Each of those decides "after the close"
from the exchange calendar inside its own module; this file proves the whole loop reaches them at 13:00:08 and not at 12:59:08, once,
and that a closed Thursday runs none of them.

Plan row 18, brief ``docs/audit/research/friday-half-day-2026-11-27-rehearsal-2026-11-24.md`` section 6. Every test is named after the
mistake it guards. Nothing here reaches the network (``offline_world``) or a data folder other than the test's own.
"""
from __future__ import annotations

import datetime as dt

import pytest

import tbot.app as app_mod
from tbot.app import build
from tbot.market_calendar import ET

HALF = dt.date(2026, 11, 27)
THURSDAY = dt.date(2026, 11, 26)

NIGHTLY = ("_maybe_run_tuner_nightly", "_maybe_run_shadow_auto_promotion", "_maybe_run_drive_earn_back", "_maybe_run_big_moves")


def at(day: dt.date, hour: int, minute: int, second: int = 8) -> dt.datetime:
    """A cycle clock: the live loop's cycles land a few seconds past the minute (the 23 Nov log: 16:00:17)."""
    return dt.datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=ET)


class Recorder:
    """What a spied step was asked, and what it answered."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dt.datetime, object]] = []

    def ran(self, name: str, now: dt.datetime) -> bool:
        """Did the step called ``name`` at cycle ``now`` do its pass (it answered something, not ``None``)?"""
        return any(n == name and t == now and out is not None for n, t, out in self.calls)

    def called(self, name: str, now: dt.datetime) -> bool:
        return any(n == name and t == now for n, t, _ in self.calls)


class SpyStep:
    """A stand-in for a record-only step object (the watcher): remembers every cycle it was handed."""

    def __init__(self) -> None:
        self.cycles: list[dt.datetime] = []

    def run_cycle(self, now: dt.datetime, room_s: float | None = None) -> dict:
        self.cycles.append(now)
        return {"ran": True}


@pytest.fixture()
def app(tmp_path, monkeypatch, offline_world):
    """A whole application over a temporary data folder with the network replaced, and the nightly steps spied.

    The chain, news and marks are empty: on a closed cycle the engine reads nothing, and on an open one it proposes nothing, so the
    only thing that differs between the clocks is what the application's own steps decide."""
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false"})
    a.engine.fetch_chain = lambda now: None
    a.engine.fetch_news = lambda now: []
    a.engine.marks = lambda: {}
    a.engine.reconciled = True
    a.dashboard.regime_reader = None
    a.dashboard.regime = None
    a.dashboard.daily_closes = []
    rec = Recorder()
    for name in NIGHTLY:
        real = getattr(app_mod, name)

        def wrapper(*args, _real=real, _name=name, **kwargs):
            out = _real(*args, **kwargs)
            rec.calls.append((_name, kwargs.get("now"), out))
            return out

        monkeypatch.setattr(app_mod, name, wrapper)
    a.recorder = rec
    a.watcher_spy = SpyStep()
    a.macd_rsi_watcher = a.watcher_spy
    yield a
    a.close()


def run(app, *clocks: dt.datetime):
    out = []
    for now in clocks:
        out.append(app.run_once(now))
    return out


# ============================================================================== once a day, after the 13:00 close
def test_the_tuner_waited_for_the_1600_close_on_a_half_day(app):
    """Three of the four once-a-day passes read ``session.close`` from the exchange calendar: nothing at 12:59:08, the whole pass at the
    first cycle after 13:00:00, and not again at the cycles after it (they stamp the day). A literal 16:00 would have run them at
    16:00:08. (The fourth, the big moves record, is the next test: it also makes up an earlier session.)"""
    clocks = [at(HALF, 12, 59), at(HALF, 13, 0), at(HALF, 13, 5), at(HALF, 13, 14), at(HALF, 16, 0), at(HALF, 16, 30)]
    run(app, *clocks)
    for name in ("_maybe_run_tuner_nightly", "_maybe_run_shadow_auto_promotion", "_maybe_run_drive_earn_back"):
        assert all(app.recorder.called(name, c) for c in clocks), (name, "the loop did not reach the step at every cycle")
        pattern = [app.recorder.ran(name, c) for c in clocks]
        assert pattern == [False, True, False, False, False, False], (name, pattern)


def test_the_big_moves_pass_saw_the_half_day_as_a_closed_session_at_1300(app):
    """PD-2: the record covers 27 Nov from the first cycle at or after 13:00:00, once. Before it, the same step makes up the PREVIOUS
    closed session (Wed 25 Nov: Thursday had none), which is its own rule, so the day under test is judged by the date in the note."""
    clocks = [at(HALF, 12, 59), at(HALF, 13, 0), at(HALF, 13, 5), at(HALF, 16, 0)]
    run(app, *clocks)
    notes = [(t, out) for n, t, out in app.recorder.calls if n == "_maybe_run_big_moves" and out]
    covered_the_day = [t for t, out in notes if "2026-11-27" in out]
    assert covered_the_day == [at(HALF, 13, 0)], notes
    assert all("2026-11-25" in out for t, out in notes if t < at(HALF, 13, 0)), notes
    got = app.conn.execute("select session_date, status from big_move_coverage order by session_date").fetchall()
    assert [r[0] for r in got] == ["2026-11-25", "2026-11-27"], [tuple(r) for r in got]


# ============================================================================== a closed Thursday
def test_a_closed_thursday_cycle_ran_a_session_step(app):
    """Thu 26 Nov (Thanksgiving), six cycles from 09:31 to 16:30. No order, the market reads closed, and the passes that need a session
    do nothing (the calendar has none for the day); the big moves step may make up Wednesday, which is a CLOSED session, but never
    covers Thursday itself."""
    clocks = [at(THURSDAY, 9, 31), at(THURSDAY, 10, 0), at(THURSDAY, 12, 40), at(THURSDAY, 15, 45), at(THURSDAY, 16, 0), at(THURSDAY, 16, 30)]
    results = run(app, *clocks)
    assert all(not r.market_open for r in results), [r.market_open for r in results]
    assert all(not r.orders and not r.exits for r in results)
    for name in ("_maybe_run_tuner_nightly", "_maybe_run_shadow_auto_promotion", "_maybe_run_drive_earn_back"):
        assert not any(app.recorder.ran(name, c) for c in clocks), name
    notes = [out for n, _t, out in app.recorder.calls if n == "_maybe_run_big_moves" and out]
    assert not any("2026-11-26" in out for out in notes), notes
    assert not app.engine.portfolio.open_positions


# ============================================================================== the loop did not gate a record-only step itself
def test_the_loop_gated_a_record_only_step_by_a_literal_1600(app):
    """The watcher is asked every cycle, including after the 13:00 close: its own hours (ten minutes after the bell) are the calendar's and
    are covered by ``check`` (reader R12). A literal 16:00 in the loop would have stopped asking at 13:00 and the book of the last minutes
    would never have been finalised. (The market lane, which was asked the same way with five minutes of its own, was removed on 25 Nov
    2026, S1; so was its reader R6.)"""
    clocks = [at(HALF, 12, 59), at(HALF, 13, 0), at(HALF, 13, 5), at(HALF, 13, 9), at(HALF, 13, 14), at(HALF, 16, 0)]
    run(app, *clocks)
    assert app.watcher_spy.cycles == clocks


# ============================================================================== the learning archive's daily set
def test_the_archive_daily_set_ran_before_1630(tmp_path):
    """A pin on today's FIXED clock, said plainly: the daily set is taken from 16:30 ET whatever the close is, trading day or not
    (``DAILY_SET_FROM_ET``). On a 13:00 close that is three and a half hours later than it needs to be, which is not wrong: it copies
    whatever the steps after 13:05 wrote. A later move of it to the calendar is a deliberate edit of this test too."""
    from tbot.ops import state_archive

    assert dt.time(16, 30) == state_archive.DAILY_SET_FROM_ET
    archive = state_archive.StateArchive(tmp_path / "data")
    for clock in (at(HALF, 12, 59), at(HALF, 13, 5), at(HALF, 16, 29, 59)):
        got = archive.daily_set(clock)
        assert got.skipped == "before the daily-set time", (clock, got)
    assert archive.daily_set(at(HALF, 16, 30, 0)).skipped != "before the daily-set time"
    # said plainly: the loop hands the archive NO clock (``_run_state_archive`` passes ``None``), so the daily set follows the host's
    # own clock, not the cycle's; a rehearsal through ``run_once`` cannot move it, and this direct call is the only way to pin it.


# ============================================================================== the cycle does not raise
def test_a_half_day_cycle_after_the_close_raised(app):
    """``run_once`` never raises: at each clock of the half day it returns a cycle result, and from 13:00:08 the market reads closed."""
    clocks = [at(HALF, 12, 28), at(HALF, 12, 40), at(HALF, 12, 59), at(HALF, 13, 0), at(HALF, 13, 5), at(HALF, 16, 30)]
    results = run(app, *clocks)
    assert [r.market_open for r in results] == [True, True, True, False, False, False]
    assert all(isinstance(r.summary(), str) for r in results)
    steps = [name for name, *_ in app.last_cycle_steps]
    assert "tuner_nightly" in steps and "state_archive" in steps and "postmortem" in steps, steps
