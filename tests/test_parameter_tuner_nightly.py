"""TRADE-LEARNING-LOOP Phase 3 (8 Nov 2026): the scheduled caller for
propose_nudge/record_proposal that CLAUDE.md section 5's own module docstring listed as
"not yet built". Everything here is still "propose, never apply" -- these tests are about
WHEN the pass runs (once a trading day, after the close) and that it reads each key's
current value from the live config, never about what propose_nudge itself computes.
"""
import datetime as dt
import json

import pytest

from tbot.learning import parameter_tuner as pt
from tbot.learning.tier_promotion import TUNABLE_KEYS
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate

MONDAY = dt.date(2026, 11, 2)
IN_SESSION = dt.datetime(2026, 11, 2, 12, 0, tzinfo=ET)
AFTER_CLOSE = dt.datetime(2026, 11, 2, 16, 1, tzinfo=ET)
LATER_AFTER_CLOSE = dt.datetime(2026, 11, 2, 23, 0, tzinfo=ET)
NEXT_DAY_AFTER_CLOSE = dt.datetime(2026, 11, 3, 16, 1, tzinfo=ET)
SUNDAY = dt.datetime(2026, 11, 1, 12, 0, tzinfo=ET)

TOTAL_KEYS = sum(len(keys) for keys in TUNABLE_KEYS.values())


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _config(tmp_path, **overrides):
    cfg = {"data_dir": str(tmp_path)}
    cfg.update(overrides)
    return cfg


def test_run_nightly_proposals_writes_a_row_for_every_whitelisted_key(ledger, tmp_path):
    outcomes = pt.run_nightly_proposals(ledger, _config(tmp_path), now=AFTER_CLOSE)
    assert len(outcomes) == TOTAL_KEYS
    rows = pt.proposal_rows(ledger)
    assert len(rows) == TOTAL_KEYS
    seen = {(r["strategy"], r["key"]) for r in rows}
    expected = {(s, k) for s, keys in TUNABLE_KEYS.items() for k in keys}
    assert seen == expected


def test_a_missing_config_value_is_insufficient_not_a_crash(ledger, tmp_path):
    cfg = _config(tmp_path)   # no tunable keys set -> config.get returns None for all
    outcomes = pt.run_nightly_proposals(ledger, cfg, now=AFTER_CLOSE)
    assert all(isinstance(o, pt.Insufficient) for o in outcomes)
    assert all("is not a number" in o.reason for o in outcomes)


def test_maybe_run_nightly_refuses_inside_the_session(ledger, tmp_path):
    assert pt.maybe_run_nightly(ledger, _config(tmp_path), now=IN_SESSION) is None
    assert pt.proposal_rows(ledger) == []


def test_maybe_run_nightly_refuses_on_a_non_trading_day(ledger, tmp_path):
    assert pt.maybe_run_nightly(ledger, _config(tmp_path), now=SUNDAY) is None
    assert pt.proposal_rows(ledger) == []


def test_maybe_run_nightly_runs_once_after_close_and_not_again_the_same_day(ledger, tmp_path):
    cfg = _config(tmp_path)
    first = pt.maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE)
    assert first is not None and len(first) == TOTAL_KEYS
    again = pt.maybe_run_nightly(ledger, cfg, now=LATER_AFTER_CLOSE)
    assert again is None, "a second call the same day must not re-run the pass"


def test_maybe_run_nightly_runs_again_on_a_later_trading_day(ledger, tmp_path):
    cfg = _config(tmp_path)
    pt.maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE)
    second = pt.maybe_run_nightly(ledger, cfg, now=NEXT_DAY_AFTER_CLOSE)
    assert second is not None, "a new trading day's close must run the pass again"


def test_last_nightly_run_date_round_trips(tmp_path):
    assert pt.last_nightly_run_date(tmp_path) is None
    pt._mark_nightly_run(tmp_path, MONDAY)
    assert pt.last_nightly_run_date(tmp_path) == MONDAY


def test_an_unreadable_state_file_fails_open_not_closed(tmp_path):
    """Unlike opening_drive's FiredLog (a real trade is at stake there), a duplicate
    nightly pass here is harmless -- record_proposal is idempotent on (strategy, key) --
    so an unreadable file is read as "not yet run today", never as "held off"."""
    path = tmp_path / pt.NIGHTLY_STATE_FILENAME
    path.write_text("not valid json")
    assert pt.last_nightly_run_date(tmp_path) is None


def test_a_resubmission_the_same_day_replaces_rather_than_duplicates(ledger, tmp_path):
    """Calling run_nightly_proposals twice (bypassing the once-a-day gate directly, the
    way a test or a restart-then-manual-call might) must not pile up rows."""
    cfg = _config(tmp_path)
    pt.run_nightly_proposals(ledger, cfg, now=AFTER_CLOSE)
    pt.run_nightly_proposals(ledger, cfg, now=LATER_AFTER_CLOSE)
    assert len(pt.proposal_rows(ledger)) == TOTAL_KEYS


def test_the_nightly_state_file_is_valid_json_with_an_iso_date(tmp_path):
    pt._mark_nightly_run(tmp_path, MONDAY)
    raw = json.loads((tmp_path / pt.NIGHTLY_STATE_FILENAME).read_text())
    # D12 (25 Nov 2026): the run-now cursor is gone from the file; only the day is written.
    assert raw == {"last_run_date": "2026-11-02"}
