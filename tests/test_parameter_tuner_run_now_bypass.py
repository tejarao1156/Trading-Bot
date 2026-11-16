"""`parameter_tuner.maybe_run_nightly`'s on-demand bypass (RUN-NOW-TRIGGER, 15 Nov 2026,
``docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md`` Part B). A pending ``run_now_request`` lets this
ONE gate's own "wait for the close" and "already ran today" checks be bypassed for one pass --
never the "is this a trading day at all" check, and never `propose_nudge`'s own 20-trade
floor, which lives in a different function entirely and is untouched by any of this.
"""
import datetime as dt

import pytest

from tbot.learning import parameter_tuner as pt
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.run_now_request import insert_run_now_request

MONDAY = dt.date(2026, 11, 2)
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


def _config(tmp_path, **overrides):
    cfg = {"data_dir": str(tmp_path)}
    cfg.update(overrides)
    return cfg


def _click(ledger, at: dt.datetime, *, strategy: str | None = None) -> int:
    row = insert_run_now_request(ledger, requested_at=at, source="test", strategy=strategy)
    ledger.commit()
    return row.id


def test_a_pending_run_now_request_bypasses_the_close_time_wait(ledger, tmp_path):
    _click(ledger, IN_SESSION)
    result = pt.maybe_run_nightly(ledger, _config(tmp_path), now=IN_SESSION)
    assert result is not None


def test_a_pending_run_now_request_bypasses_the_already_ran_today_check(ledger, tmp_path):
    cfg = _config(tmp_path)
    pt.maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE)       # ordinary pass, consumes nothing
    _click(ledger, LATER_AFTER_CLOSE)
    second = pt.maybe_run_nightly(ledger, cfg, now=LATER_AFTER_CLOSE)
    assert second is not None, "a pending click must re-run even though today already ran"


def test_the_same_run_now_request_is_never_consumed_twice(ledger, tmp_path):
    cfg = _config(tmp_path)
    _click(ledger, IN_SESSION)
    first = pt.maybe_run_nightly(ledger, cfg, now=IN_SESSION)
    assert first is not None
    again = pt.maybe_run_nightly(ledger, cfg, now=IN_SESSION + dt.timedelta(minutes=1))
    assert again is None, "the same pending id must not trigger a second bypassed run"


def test_a_run_now_request_does_not_bypass_a_non_trading_day(ledger, tmp_path):
    _click(ledger, SUNDAY)
    assert pt.maybe_run_nightly(ledger, _config(tmp_path), now=SUNDAY) is None


def test_a_run_now_request_does_not_lower_the_twenty_trade_floor(ledger, tmp_path):
    """The bypass only ever reaches `run_nightly_proposals`, which calls `propose_nudge`
    exactly as the ordinary nightly pass does -- no trades exist in this ledger, so every
    key must still come back Insufficient."""
    _click(ledger, IN_SESSION)
    outcomes = pt.maybe_run_nightly(ledger, _config(tmp_path), now=IN_SESSION)
    assert outcomes is not None
    assert all(isinstance(o, pt.Insufficient) for o in outcomes)


def test_a_pending_run_now_request_survives_a_restart_and_still_runs_once(ledger, tmp_path):
    """Simulated restart: the cursor lives only in the on-disk state file, re-read fresh --
    nothing in-process is relied on."""
    cfg = _config(tmp_path)
    request_id = _click(ledger, IN_SESSION)
    first = pt.maybe_run_nightly(ledger, cfg, now=IN_SESSION)
    assert first is not None
    assert pt.last_consumed_run_now_id(tmp_path) == request_id

    # "restart": a fresh call with no in-memory state, same on-disk cursor
    again = pt.maybe_run_nightly(ledger, cfg, now=IN_SESSION + dt.timedelta(minutes=5))
    assert again is None


def test_the_run_now_trigger_switch_off_disables_the_bypass(ledger, tmp_path):
    _click(ledger, IN_SESSION)
    cfg = _config(tmp_path, run_now_trigger_enabled=False)
    assert pt.maybe_run_nightly(ledger, cfg, now=IN_SESSION) is None


def test_an_ordinary_pass_after_a_bypass_does_not_un_consume_the_id(ledger, tmp_path):
    """A `_mark_nightly_run` call with no new id to consume must PRESERVE the existing
    cursor, never reset it to None -- otherwise the already-consumed id would read as
    pending again the next time this file is checked, re-running a stale click forever."""
    cfg = _config(tmp_path)
    request_id = _click(ledger, IN_SESSION)
    pt.maybe_run_nightly(ledger, cfg, now=IN_SESSION)            # bypass, consumes request_id
    assert pt.last_consumed_run_now_id(tmp_path) == request_id

    # the next trading day's ordinary pass (no new click) must not reset the cursor
    pt.maybe_run_nightly(ledger, cfg, now=IN_SESSION + dt.timedelta(days=1, hours=4))
    assert pt.last_consumed_run_now_id(tmp_path) == request_id


# --------------------------------------------------------------- per-strategy (16 Nov 2026)


def test_a_click_naming_long_term_only_proposes_long_terms_own_keys(ledger, tmp_path):
    _click(ledger, IN_SESSION, strategy="long_term")
    outcomes = pt.maybe_run_nightly(ledger, _config(tmp_path), now=IN_SESSION)
    assert outcomes is not None
    strategies = {o.strategy for o in outcomes}
    assert strategies == {"long_term"}


def test_a_click_naming_no_strategy_still_proposes_every_strategy(ledger, tmp_path):
    _click(ledger, IN_SESSION)
    outcomes = pt.maybe_run_nightly(ledger, _config(tmp_path), now=IN_SESSION)
    assert outcomes is not None
    strategies = {o.strategy for o in outcomes}
    assert strategies == set(pt.TUNABLE_KEYS)


def test_run_nightly_proposals_filters_to_one_strategy(ledger, tmp_path):
    outcomes = pt.run_nightly_proposals(ledger, _config(tmp_path), now=IN_SESSION,
                                        strategy="macd_rsi")
    assert {o.strategy for o in outcomes} == {"macd_rsi"}
    assert len(outcomes) == len(pt.TUNABLE_KEYS["macd_rsi"])


def test_run_nightly_proposals_with_no_strategy_covers_every_key(ledger, tmp_path):
    outcomes = pt.run_nightly_proposals(ledger, _config(tmp_path), now=IN_SESSION)
    total_keys = sum(len(keys) for keys in pt.TUNABLE_KEYS.values())
    assert len(outcomes) == total_keys
