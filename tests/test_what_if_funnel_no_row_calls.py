"""H4's three ``note_confidence_no_row`` calls, pinned through the application (G3 verifier note 2 of ``VERIFY.md``).

``app._stage_confidence_refusal`` says why a cycle where the drive fired and the confidence gate refused it left no what-if
row: the switch is off, no contract passed the drive's filters (that exit is pinned by
``test_what_if_funnel_app_wiring.py``), the contract could not be priced, or the staging raised. Removing the call for the
switch-off, the not-priced or the stage-raised exit kept all 16 tests green: the fire then stays open and is settled at the
next fire as "the recorder did not run for that cycle", so the log line carried the wrong reason (or none for the last
cycle). Each test below runs a real cycle through ``Application.run_once`` and reads the recorder's own counters. Written by
the reviewer of W2-RECORDS against the merged join head; each fails when its call site in ``app.py`` is removed.
"""
from __future__ import annotations

from tbot import app as app_module
from tbot.learning import shadow as shadow_loop
from tests.test_opening_drive import DAY as DRIVE_DAY
from tests.test_opening_drive import WINDOW, _application, _drive_orders, _series
from tests.test_opening_drive import drive_chain as drive_chain_fixture  # noqa: F401


def _run(tmp_path, chain, env, patch=None):
    series = _series(DRIVE_DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, chain, series, env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60", **env})
    try:
        if patch is not None:
            patch()
        result = app.run_once(WINDOW)
        assert not _drive_orders(result) and any("0.60" in e for e in result.errors)
        stats = app.dashboard.confidence_refused_stats
        return stats, app.conn.execute(
            "SELECT COUNT(*) FROM shadow_prediction WHERE signal = ?",
            (shadow_loop.shadow_db.CONFIDENCE_REFUSAL_SIGNAL,)).fetchone()[0]
    finally:
        app.close()


def test_a_switched_off_recorder_left_the_fire_open(tmp_path, drive_chain_fixture):  # noqa: F811
    stats, rows = _run(tmp_path, drive_chain_fixture, {"TBOT_SHADOW_CONFIDENCE_REFUSAL_ENABLED": "false"})
    assert stats is not None and stats.fires_seen == 1 and rows == 0
    assert stats.no_row == {shadow_loop.WHATIF_SWITCH_OFF: 1}, stats.no_row


def test_a_contract_that_could_not_be_priced_left_the_fire_open(tmp_path, drive_chain_fixture, monkeypatch):  # noqa: F811
    patch = lambda: monkeypatch.setattr(app_module.shadow_loop, "stage_confidence_refusal", lambda *a, **k: None)  # noqa: E731
    stats, rows = _run(tmp_path, drive_chain_fixture, {}, patch)
    assert stats.fires_seen == 1 and rows == 0
    assert stats.no_row == {shadow_loop.WHATIF_NOT_PRICED: 1}, stats.no_row


def test_a_stage_that_raised_left_the_fire_open(tmp_path, drive_chain_fixture, monkeypatch):  # noqa: F811
    def boom(*a, **k):
        raise RuntimeError("a defect in the staging")
    patch = lambda: monkeypatch.setattr(app_module, "select_contract", boom)  # noqa: E731
    stats, rows = _run(tmp_path, drive_chain_fixture, {}, patch)
    assert stats.fires_seen == 1 and rows == 0
    assert stats.no_row == {f"{shadow_loop.WHATIF_STAGE_ERROR}: RuntimeError": 1}, stats.no_row
