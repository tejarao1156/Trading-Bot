"""S-C2, the proposer's half (hunk H4 of ``INTEGRATOR-HUNKS.md``): ``app._stage_confidence_refusal`` tells the
recorder's funnel that a cycle was a fire and, when it stages nothing, why. RED in the G3 worktree until the
integrator applies H4 after G2's merge (``app.py`` has one owner); green with H4 on the join head."""
from __future__ import annotations

import contextlib
import datetime as dt
import logging

from tbot.learning import shadow as shadow_loop
from tests.test_opening_drive import DAY as DRIVE_DAY
from tests.test_opening_drive import (
    WINDOW,
    _application,
    _drive_orders,
    _series,
)
from tests.test_opening_drive import (
    drive_chain as drive_chain_fixture,  # noqa: F401 -- the fixture, under its own name
)


class _Collect(logging.Handler):
    """``caplog`` is attached to the root logger, which ``build()`` re-configures; a handler on the recorder's own
    logger is not."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@contextlib.contextmanager
def _recorder_log():
    handler = _Collect()
    logger = shadow_loop.log
    before = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)
        logger.setLevel(before)


def test_a_what_if_recorder_wrote_nothing_and_said_nothing_through_the_application(tmp_path, drive_chain_fixture):  # noqa: F811
    """The drive fires and the confidence gate refuses it; no contract fits the cost cap, so nothing is staged.
    The cycle is a fire with no row, and the funnel and the log say why."""
    series = _series(DRIVE_DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain_fixture, series,
                       env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60", "TBOT_MAX_COST_PER_CONTRACT": "5"})
    try:
        with _recorder_log() as seen:
            result = app.run_once(WINDOW)
        assert not _drive_orders(result) and any("0.60" in e for e in result.errors)
        stats = app.dashboard.confidence_refused_stats
        assert stats is not None and stats.fires_seen == 1
        assert stats.no_row == {shadow_loop.WHATIF_NO_CONTRACT: 1} and stats.rows_written == 0
        lines = [shadow_loop.parse_no_row_line(m) for m in seen.messages]
        assert [p.reason for p in lines if p is not None] == [shadow_loop.WHATIF_NO_CONTRACT]
        rows = app.conn.execute(
            "SELECT COUNT(*) FROM shadow_prediction WHERE signal = ?",
            (shadow_loop.shadow_db.CONFIDENCE_REFUSAL_SIGNAL,)).fetchone()[0]
        assert rows == 0
    finally:
        app.close()


def test_a_written_what_if_row_is_a_fire_with_a_row_and_no_reason_line(tmp_path, drive_chain_fixture):  # noqa: F811
    series = _series(DRIVE_DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain_fixture, series, env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60"})
    try:
        with _recorder_log() as seen:
            app.run_once(WINDOW)
        stats = app.dashboard.confidence_refused_stats
        assert stats.fires_seen == 1 and stats.rows_written == 1 and stats.no_row == {}
        assert not [m for m in seen.messages if shadow_loop.parse_no_row_line(m)]
    finally:
        app.close()


def test_a_fire_whose_recorder_never_ran_was_not_counted_as_a_fire(tmp_path, drive_chain_fixture):  # noqa: F811
    """The call ``note_confidence_fire`` at the top of hunk H4 is the only thing that counts a fire whose stage staged a
    candidate and whose recorder never ran (here the shadow loop is off, so ``_record_shadow_loop`` returns first). Without
    it the recorder and the no-row calls open the fire themselves, and this fire was invisible: no fire, no reason, no
    "the recorder did not run" at the next fire. Review finding V6 (the call could be removed with the tests green)."""
    series = _series(DRIVE_DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain_fixture, series,
                       env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60", "TBOT_SHADOW_LOOP_ENABLED": "false"})
    try:
        result = app.run_once(WINDOW)
        assert any("0.60" in e for e in result.errors), "the drive must have fired and been refused"
        assert app.conn.execute("SELECT COUNT(*) FROM shadow_prediction WHERE signal = ?",
                                (shadow_loop.shadow_db.CONFIDENCE_REFUSAL_SIGNAL,)).fetchone()[0] == 0
        stats = app.dashboard.confidence_refused_stats
        assert stats is not None, "the proposer never told the funnel about the fire"
        assert stats.fires_seen == 1 and stats.rows_written == 0 and stats.no_row == {}
        # the next fire settles the open one: nothing ever said what became of it
        stats.note_fire(WINDOW + dt.timedelta(minutes=1))
        assert stats.no_row == {shadow_loop.WHATIF_RECORDER_DID_NOT_RUN: 1}
    finally:
        app.close()
