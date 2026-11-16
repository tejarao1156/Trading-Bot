"""The ``run_now_request`` table: an operator click asking the council/tuner pipeline to run
on its next cycle instead of waiting for the once-a-trading-day cadence (RUN-NOW-TRIGGER,
15 Nov 2026, ``docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md`` Part B).

Append-only, unlike ``manual_close_request``: there is no ``status`` column and no
``AlreadyPending`` refusal, because a single shared signal is independently consumed by
THREE different gates (two in the main bot process, one in the sidecar), each tracking its
own "have I acted on this id yet" cursor -- a second click before the first is consumed just
produces a higher id, and every downstream pass is already idempotent on its own natural key.
"""
import datetime as dt

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.run_now_request import (
    SOURCES,
    insert_run_now_request,
    latest_request_id,
    strategy_for_request,
    table_present,
)

UTC = dt.UTC


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_table_present_is_true_after_migrate(ledger):
    assert table_present(ledger)


def test_insert_request_requires_tz_aware_requested_at(ledger):
    with pytest.raises(ValueError):
        insert_run_now_request(ledger, requested_at=dt.datetime(2026, 11, 16, 9, 35))


def test_insert_request_refuses_an_unknown_source(ledger):
    with pytest.raises(ValueError):
        insert_run_now_request(ledger, requested_at=dt.datetime.now(UTC), source="operator")


def test_sources_are_never_a_user_name(ledger):
    """Mirrors manual_close_request's own discipline -- CLAUDE.md's outbound-identity rule."""
    assert SOURCES == ("cli", "test", "dashboard")


def test_latest_request_id_is_none_when_no_request_exists(ledger):
    assert latest_request_id(ledger) is None


def test_latest_request_id_returns_the_highest_id_after_several_clicks(ledger):
    now = dt.datetime.now(UTC)
    first = insert_run_now_request(ledger, requested_at=now, source="dashboard")
    ledger.commit()
    second = insert_run_now_request(ledger, requested_at=now + dt.timedelta(seconds=1),
                            source="dashboard")
    ledger.commit()
    assert second.id > first.id
    assert latest_request_id(ledger) == second.id


def test_a_second_click_before_the_first_is_consumed_is_never_refused(ledger):
    """Deliberate, documented contrast with manual_close_request's AlreadyPending: there is
    no cost or safety reason to refuse a second click here, since every downstream consumer
    is already idempotent on its own natural key."""
    now = dt.datetime.now(UTC)
    insert_run_now_request(ledger, requested_at=now, source="dashboard")
    ledger.commit()
    second = insert_run_now_request(ledger, requested_at=now + dt.timedelta(seconds=1),
                            source="dashboard")
    ledger.commit()
    assert second is not None


def test_insert_request_stores_the_optional_reason(ledger):
    row = insert_run_now_request(ledger, requested_at=dt.datetime.now(UTC), reason="testing",
                         source="test")
    ledger.commit()
    assert row.reason == "testing"


# --------------------------------------------------------------- per-strategy (16 Nov 2026)


def test_insert_request_defaults_to_no_strategy_meaning_all(ledger):
    row = insert_run_now_request(ledger, requested_at=dt.datetime.now(UTC), source="dashboard")
    ledger.commit()
    assert row.strategy is None


def test_insert_request_stores_a_named_strategy(ledger):
    row = insert_run_now_request(ledger, requested_at=dt.datetime.now(UTC), source="dashboard",
                                 strategy="long_term")
    ledger.commit()
    assert row.strategy == "long_term"


def test_strategy_for_request_returns_the_stored_value(ledger):
    row = insert_run_now_request(ledger, requested_at=dt.datetime.now(UTC), source="dashboard",
                                 strategy="macd_rsi")
    ledger.commit()
    assert strategy_for_request(ledger, row.id) == "macd_rsi"


def test_strategy_for_request_returns_none_for_an_unscoped_click(ledger):
    row = insert_run_now_request(ledger, requested_at=dt.datetime.now(UTC), source="dashboard")
    ledger.commit()
    assert strategy_for_request(ledger, row.id) is None


def test_strategy_for_request_returns_none_for_an_unknown_id(ledger):
    assert strategy_for_request(ledger, 999999) is None


def test_strategy_for_request_fails_open_on_a_missing_table(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")   # no migrate() -- table genuinely absent
    assert strategy_for_request(conn, 1) is None
    conn.close()


def test_latest_request_id_is_none_when_the_table_is_absent(tmp_path):
    """Fail-open, not fail-closed, on a stale/pre-migration ledger -- mirrors
    manual_close.load_requests's own ``strict=False`` default contract."""
    conn = connect(tmp_path / "t.sqlite3")   # no migrate() -- table genuinely absent
    assert latest_request_id(conn) is None
    conn.close()


# --------------------------------------------------------------------------- paper-only pin


def test_run_now_trigger_enabled_defaults_to_true():
    from tbot.config import DEFAULTS

    assert DEFAULTS["run_now_trigger_enabled"] is True


def test_a_prod_profile_kept_the_run_now_trigger_disabled_whatever_a_row_or_a_line_says():
    from tbot.config import RUN_NOW_TRIGGER_PINNED, enforce_profile

    enforced = enforce_profile({"run_now_trigger_enabled": True}, {"TBOT_PROFILE": "prod"})
    assert enforced["run_now_trigger_enabled"] is RUN_NOW_TRIGGER_PINNED[
        "run_now_trigger_enabled"] is False


def test_paper_keeps_the_run_now_trigger_on_by_default():
    from tbot.config import load_config

    cfg = load_config(env={"TBOT_PROFILE": "paper"})
    assert cfg["run_now_trigger_enabled"] is True
