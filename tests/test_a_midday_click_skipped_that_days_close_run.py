"""A Run Council Now click before the close must not use up that day's after-close pass
(G11, 17 Nov 2026).

The mistake. ``parameter_tuner.maybe_run_nightly`` and ``shadow_auto_promotion.
maybe_run_nightly`` stamp ``last_run_date`` as TODAY after a bypass pass. A click at 10:57
ET therefore made the gate's own "already ran today" check true, and the after-close pass,
the only one that sees the whole session's outcomes, never ran. Found live: both state
files held ``{"last_run_date": "2026-11-16", "last_run_now_request_id": 3}``, last written at
10:57 ET on 16 Nov, before that day's 16:00 close.

The rule these tests pin, for both gates:

* a bypass pass before that session's close records the consumed request id and leaves
  ``last_run_date`` as it was;
* a bypass pass after the close, and every ordinary pass, stamp the date as today;
* an ordinary pass keeps the consumed cursor (it never un-consumes an id).
"""
import datetime as dt
import json
import logging

import pytest

from tbot.learning import parameter_tuner as pt
from tbot.market_calendar import ET
from tbot.shadow_learning.learning import shadow_auto_promotion as sap
from tbot.storage.db import connect, migrate
from tbot.storage.run_now_request import insert_run_now_request

MONDAY = dt.date(2026, 11, 2)
BEFORE_OPEN = dt.datetime(2026, 11, 2, 8, 0, tzinfo=ET)
MID_MORNING = dt.datetime(2026, 11, 2, 10, 57, tzinfo=ET)
NOON = dt.datetime(2026, 11, 2, 12, 0, tzinfo=ET)
AFTER_CLOSE = dt.datetime(2026, 11, 2, 16, 1, tzinfo=ET)
LATER_AFTER_CLOSE = dt.datetime(2026, 11, 2, 23, 0, tzinfo=ET)
TUESDAY_AFTER_CLOSE = dt.datetime(2026, 11, 3, 16, 1, tzinfo=ET)

# Friday 27 Nov 2026 is a 13:00 early close.
EARLY_CLOSE_DAY = dt.date(2026, 11, 27)
EARLY_CLOSE_NOON = dt.datetime(2026, 11, 27, 12, 0, tzinfo=ET)
EARLY_CLOSE_AFTER = dt.datetime(2026, 11, 27, 13, 30, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _click(ledger, at: dt.datetime, *, strategy: str | None = None) -> int:
    row = insert_run_now_request(ledger, requested_at=at, source="test", strategy=strategy)
    ledger.commit()
    return row.id


class _Gate:
    """One once-a-day gate, called the way the bot calls it every cycle."""

    def __init__(self, module, run):
        self.module = module
        self._run = run

    def run(self, ledger, tmp_path, now, **config):
        return self._run(ledger, tmp_path, now, **config)

    def date(self, tmp_path):
        return self.module.last_nightly_run_date(tmp_path)

    def cursor(self, tmp_path):
        return self.module.last_consumed_run_now_id(tmp_path)

    def state_path(self, tmp_path):
        return tmp_path / self.module.NIGHTLY_STATE_FILENAME


def _tuner_run(ledger, tmp_path, now, **config):
    return pt.maybe_run_nightly(ledger, {"data_dir": str(tmp_path), **config}, now=now)


def _promotion_run(ledger, tmp_path, now, **config):
    cfg = {"data_dir": str(tmp_path), "shadow_auto_promotion_enabled": True, **config}
    return sap.maybe_run_nightly(ledger, cfg, now=now, apply_row=lambda *a: None)


@pytest.fixture(params=["parameter_tuner", "shadow_auto_promotion"])
def gate(request) -> _Gate:
    if request.param == "parameter_tuner":
        return _Gate(pt, _tuner_run)
    return _Gate(sap, _promotion_run)


def _seed_state(gate: _Gate, tmp_path, *, date: str | None, cursor: int | None) -> None:
    gate.state_path(tmp_path).write_text(
        json.dumps({"last_run_date": date, "last_run_now_request_id": cursor}))


# ------------------------------------------------------------------ the mistake itself


def test_a_midday_click_skipped_that_days_close_run(gate, ledger, tmp_path):
    _click(ledger, MID_MORNING)
    assert gate.run(ledger, tmp_path, MID_MORNING) is not None, "the click's own pass runs"

    after_close = gate.run(ledger, tmp_path, AFTER_CLOSE)
    assert after_close is not None, (
        "the after-close pass, the one that sees the whole session, must still run")

    assert gate.run(ledger, tmp_path, LATER_AFTER_CLOSE) is None, (
        "and once the after-close pass has run, the day is done: no third pass")


def test_a_second_midday_click_still_leaves_the_close_run(gate, ledger, tmp_path):
    _click(ledger, MID_MORNING)
    assert gate.run(ledger, tmp_path, MID_MORNING) is not None
    second = _click(ledger, NOON)
    assert gate.run(ledger, tmp_path, NOON) is not None
    assert gate.cursor(tmp_path) == second
    assert gate.run(ledger, tmp_path, AFTER_CLOSE) is not None


def test_a_click_before_the_open_left_the_close_run(gate, ledger, tmp_path):
    _click(ledger, BEFORE_OPEN)
    assert gate.run(ledger, tmp_path, BEFORE_OPEN) is not None
    assert gate.run(ledger, tmp_path, AFTER_CLOSE) is not None


# ----------------------------------------------------------- what is written to the file


def test_a_pre_close_bypass_leaves_the_stamped_date_as_it_was(gate, ledger, tmp_path):
    _seed_state(gate, tmp_path, date="2026-10-30", cursor=2)
    request_id = _click(ledger, MID_MORNING)
    assert gate.run(ledger, tmp_path, MID_MORNING) is not None
    assert gate.date(tmp_path) == dt.date(2026, 10, 30), "the date is not stamped as today"
    assert gate.cursor(tmp_path) == request_id, "but the consumed id is recorded"


def test_a_pre_close_bypass_with_no_earlier_state_writes_no_date_and_no_warning(
        gate, ledger, tmp_path, caplog):
    request_id = _click(ledger, MID_MORNING)
    assert gate.run(ledger, tmp_path, MID_MORNING) is not None
    assert gate.state_path(tmp_path).exists(), "the cursor must reach the disk"
    assert gate.cursor(tmp_path) == request_id

    with caplog.at_level(logging.WARNING):
        assert gate.date(tmp_path) is None
    assert not [r for r in caplog.records if "unreadable" in r.getMessage()], (
        "a deliberately absent date is not an unreadable file")


def test_a_pre_close_bypass_is_not_run_twice(gate, ledger, tmp_path):
    _click(ledger, MID_MORNING)
    assert gate.run(ledger, tmp_path, MID_MORNING) is not None
    assert gate.run(ledger, tmp_path, MID_MORNING + dt.timedelta(minutes=1)) is None, (
        "the same id is consumed once, and the close has not come yet")


# ----------------------------------------------------------------------- after the close


def test_a_click_after_the_close_stamps_the_day_and_no_second_pass_runs(
        gate, ledger, tmp_path):
    request_id = _click(ledger, AFTER_CLOSE)
    assert gate.run(ledger, tmp_path, AFTER_CLOSE) is not None
    assert gate.date(tmp_path) == MONDAY
    assert gate.cursor(tmp_path) == request_id
    assert gate.run(ledger, tmp_path, AFTER_CLOSE + dt.timedelta(minutes=1)) is None
    assert gate.run(ledger, tmp_path, LATER_AFTER_CLOSE) is None


def test_a_click_after_a_done_day_stamps_the_day_again(gate, ledger, tmp_path):
    assert gate.run(ledger, tmp_path, AFTER_CLOSE) is not None        # the ordinary pass
    request_id = _click(ledger, LATER_AFTER_CLOSE)
    assert gate.run(ledger, tmp_path, LATER_AFTER_CLOSE) is not None
    assert gate.date(tmp_path) == MONDAY
    assert gate.cursor(tmp_path) == request_id


@pytest.mark.parametrize(("now", "stamps"), [
    (EARLY_CLOSE_NOON, False),
    (EARLY_CLOSE_AFTER, True),
], ids=["before_the_13:00_close", "after_the_13:00_close"])
def test_on_an_early_close_day_the_close_is_the_sessions_own_close(
        gate, ledger, tmp_path, now, stamps):
    """The test reads the session's close, not a fixed 16:00: 13:30 on an early-close day is
    already after the close."""
    _click(ledger, now)
    assert gate.run(ledger, tmp_path, now) is not None
    assert (gate.date(tmp_path) == EARLY_CLOSE_DAY) is stamps


# --------------------------------------------------------------------- the ordinary pass


def test_an_ordinary_pass_after_a_midday_bypass_keeps_the_cursor(gate, ledger, tmp_path):
    """The ordinary passes here run with the click trigger OFF, so they pass no request id to
    the state writer: the cursor can only survive if the writer carries it forward. With the
    trigger on, an ordinary pass passes the pending id itself, and the carry-forward is never
    exercised (G11 review F2: the carry-forward could be deleted and this test still passed)."""
    request_id = _click(ledger, MID_MORNING)
    assert gate.run(ledger, tmp_path, MID_MORNING) is not None
    assert gate.run(ledger, tmp_path, AFTER_CLOSE,
                    run_now_trigger_enabled=False) is not None      # the ordinary pass
    assert gate.date(tmp_path) == MONDAY, "an ordinary pass stamps the date as today"
    assert gate.cursor(tmp_path) == request_id, "and never un-consumes the id"

    assert gate.run(ledger, tmp_path, TUESDAY_AFTER_CLOSE,
                    run_now_trigger_enabled=False) is not None
    assert gate.cursor(tmp_path) == request_id
    assert gate.run(ledger, tmp_path, TUESDAY_AFTER_CLOSE + dt.timedelta(minutes=1),
                    run_now_trigger_enabled=False) is None


def test_a_state_write_that_stamps_no_day_and_names_no_id_keeps_both(
        gate, ledger, tmp_path):
    """The writer called with no day and no id carries the stored date and the stored cursor
    forward unchanged."""
    _seed_state(gate, tmp_path, date="2026-10-30", cursor=7)
    gate.module._mark_nightly_run(tmp_path, None)
    assert gate.date(tmp_path) == dt.date(2026, 10, 30)
    assert gate.cursor(tmp_path) == 7


# --------------------------------------------------------------------- the per-strategy click


CLOSE_PLUS_30S = dt.datetime(2026, 11, 2, 16, 0, 30, tzinfo=ET)
NEXT_CYCLE = dt.datetime(2026, 11, 2, 16, 1, 30, tzinfo=ET)


def test_a_scoped_click_after_the_close_skipped_the_other_strategies_close_run(
        gate, ledger, tmp_path):
    """G11 review F1. A click that names one strategy, landing after the close but before the
    day's ordinary pass (the bot's first cycle after the close comes later, or the bot was
    down at the close; the dashboard is a separate process), must not stamp the day. If it
    does, the all-strategy pass never runs that day."""
    request_id = _click(ledger, CLOSE_PLUS_30S, strategy="macd_rsi")
    first = gate.run(ledger, tmp_path, CLOSE_PLUS_30S)
    assert first is not None, "the click's own scoped pass runs"
    assert gate.date(tmp_path) is None, "a named pass never stamps the day"
    assert gate.cursor(tmp_path) == request_id

    second = gate.run(ledger, tmp_path, NEXT_CYCLE)
    assert second is not None, "the next cycle runs the day's all-strategy pass"
    assert gate.date(tmp_path) == MONDAY
    assert gate.cursor(tmp_path) == request_id
    assert gate.run(ledger, tmp_path, LATER_AFTER_CLOSE) is None, "and then the day is done"


def test_a_scoped_click_after_the_close_runs_the_tuners_every_strategy_pass_next(
        ledger, tmp_path):
    _click(ledger, CLOSE_PLUS_30S, strategy="macd_rsi")
    first = _tuner_run(ledger, tmp_path, CLOSE_PLUS_30S)
    assert {o.strategy for o in first} == {"macd_rsi"}
    second = _tuner_run(ledger, tmp_path, NEXT_CYCLE)
    assert {o.strategy for o in second} > {"macd_rsi"}


def test_an_unscoped_click_after_the_close_still_stamps_the_day_when_nothing_is_named(
        gate, ledger, tmp_path):
    """An unscoped click covers every strategy, so it is the day's pass (unchanged)."""
    _click(ledger, CLOSE_PLUS_30S)
    assert gate.run(ledger, tmp_path, CLOSE_PLUS_30S) is not None
    assert gate.date(tmp_path) == MONDAY
    assert gate.run(ledger, tmp_path, NEXT_CYCLE) is None


def test_a_scoped_midday_click_leaves_the_unscoped_close_pass(ledger, tmp_path):
    """A click that names one strategy narrows its own pass only. The after-close pass that
    follows is the ordinary one: every strategy, not just the named one."""
    _click(ledger, MID_MORNING, strategy="long_term")
    scoped = _tuner_run(ledger, tmp_path, MID_MORNING)
    assert scoped is not None
    assert {o.strategy for o in scoped} == {"long_term"}

    close_pass = _tuner_run(ledger, tmp_path, AFTER_CLOSE)
    assert close_pass is not None
    assert {o.strategy for o in close_pass} > {"long_term"}, (
        "the after-close pass covers every strategy, not only the one the click named")
