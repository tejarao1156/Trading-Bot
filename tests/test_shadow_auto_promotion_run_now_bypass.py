"""`shadow_auto_promotion.maybe_run_nightly`'s on-demand bypass (RUN-NOW-TRIGGER, 15 Nov
2026, ``docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md`` Part B) -- the deliberate, operator-
confirmed override of this module's own "shadow only, end-of-day cadence (never real-time,
never per-trade)" scope, for THIS trigger alone. Never bypasses the 5-trade floor, the
``long_term`` exclusion, or the ``shadow_auto_promotion_enabled`` switch.
"""
import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.shadow_learning.learning import shadow_auto_promotion as sap
from tbot.storage.db import connect, migrate
from tbot.storage.run_now_request import insert_run_now_request

STRATEGY = "macd_rsi"
KEY = "macd_rsi_rsi_low"
CURRENT_VALUE = 30.0

IN_SESSION = dt.datetime(2026, 11, 2, 12, 0, tzinfo=ET)
AFTER_CLOSE = dt.datetime(2026, 11, 2, 16, 1, tzinfo=ET)
LATER_AFTER_CLOSE = dt.datetime(2026, 11, 2, 23, 0, tzinfo=ET)
SUNDAY = dt.datetime(2026, 11, 1, 12, 0, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _config(tmp_path, **overrides) -> dict:
    cfg = {"data_dir": str(tmp_path), "shadow_auto_promotion_enabled": True,
          KEY: CURRENT_VALUE}
    cfg.update(overrides)
    return cfg


def _click(ledger, at: dt.datetime) -> int:
    row = insert_run_now_request(ledger, requested_at=at, source="test")
    ledger.commit()
    return row.id


def test_a_pending_run_now_request_bypasses_the_close_time_wait(ledger, tmp_path):
    _click(ledger, IN_SESSION)
    result = sap.maybe_run_nightly(ledger, _config(tmp_path), now=IN_SESSION,
                                   apply_row=lambda *a: None)
    assert result is not None


def test_a_pending_run_now_request_bypasses_the_already_ran_today_check(ledger, tmp_path):
    cfg = _config(tmp_path)
    sap.maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE, apply_row=lambda *a: None)
    _click(ledger, LATER_AFTER_CLOSE)
    second = sap.maybe_run_nightly(ledger, cfg, now=LATER_AFTER_CLOSE,
                                   apply_row=lambda *a: None)
    assert second is not None


def test_the_same_run_now_request_is_never_consumed_twice(ledger, tmp_path):
    cfg = _config(tmp_path)
    _click(ledger, IN_SESSION)
    first = sap.maybe_run_nightly(ledger, cfg, now=IN_SESSION, apply_row=lambda *a: None)
    assert first is not None
    again = sap.maybe_run_nightly(ledger, cfg, now=IN_SESSION + dt.timedelta(minutes=1),
                                  apply_row=lambda *a: None)
    assert again is None


def test_a_run_now_request_does_not_bypass_a_non_trading_day(ledger, tmp_path):
    _click(ledger, SUNDAY)
    assert sap.maybe_run_nightly(ledger, _config(tmp_path), now=SUNDAY,
                                 apply_row=lambda *a: None) is None


def test_a_run_now_request_is_ignored_when_shadow_auto_promotion_enabled_is_false(
        ledger, tmp_path):
    _click(ledger, IN_SESSION)
    cfg = _config(tmp_path, shadow_auto_promotion_enabled=False)
    assert sap.maybe_run_nightly(ledger, cfg, now=IN_SESSION, apply_row=lambda *a: None) is None


def test_a_run_now_request_does_not_bypass_the_five_trade_floor(ledger, tmp_path):
    """No resolved candidate rows exist in this ledger -- the bypass only ever reaches
    `evaluate_candidates`, which must still refuse for insufficient sample."""
    _click(ledger, IN_SESSION)
    outcomes = sap.maybe_run_nightly(ledger, _config(tmp_path), now=IN_SESSION,
                                     apply_row=lambda *a: None)
    assert outcomes is not None
    applied = [o for o in outcomes if isinstance(o, sap.Applied)]
    assert applied == []


def test_a_pending_run_now_request_survives_a_restart_and_still_runs_once(ledger, tmp_path):
    cfg = _config(tmp_path)
    request_id = _click(ledger, IN_SESSION)
    first = sap.maybe_run_nightly(ledger, cfg, now=IN_SESSION, apply_row=lambda *a: None)
    assert first is not None
    assert sap.last_consumed_run_now_id(tmp_path) == request_id

    again = sap.maybe_run_nightly(ledger, cfg, now=IN_SESSION + dt.timedelta(minutes=5),
                                  apply_row=lambda *a: None)
    assert again is None


def test_the_run_now_trigger_switch_off_disables_the_bypass(ledger, tmp_path):
    _click(ledger, IN_SESSION)
    cfg = _config(tmp_path, run_now_trigger_enabled=False)
    assert sap.maybe_run_nightly(ledger, cfg, now=IN_SESSION, apply_row=lambda *a: None) is None
