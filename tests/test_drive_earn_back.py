"""DRIVE-EARN-BACK (11 Nov 2026): `opening_drive` has been locked out of real trading since
29 Oct 2026 (32% win rate), and the research found the lockout is a genuine deadlock -- its
own confidence gate only re-earns trust from REAL resolved trades, and it places none while
locked out. `tier_promotion.compute_eligibility` already has the right, already-tested bar
(30 trades, 5 trading days, 80% win rate, avg P&L >= $0) and zero live callers; this is the
once-a-trading-day caller that makes its readiness visible, nothing more -- it writes no
settings row and places no order. A separate, explicit operator command
(`opening_drive_earn_back_override`, via `config_sync`) is the only thing that ever re-arms
real trading, never this module.
"""
import datetime as dt

import pytest

from tbot.learning.tier_promotion import EligibilitySnapshot
from tbot.market_calendar import ET
from tbot.shadow_learning.learning.drive_earn_back import NIGHTLY_STATE_FILENAME, maybe_run_nightly
from tbot.storage.db import connect, migrate

BEFORE_CLOSE = dt.datetime(2026, 11, 11, 15, 0, tzinfo=ET)     # 15:00 ET, still open
AFTER_CLOSE = dt.datetime(2026, 11, 11, 16, 5, tzinfo=ET)      # 16:05 ET, closed
NEXT_DAY_AFTER_CLOSE = dt.datetime(2026, 11, 12, 16, 5, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture()
def cfg(tmp_path):
    return {"data_dir": str(tmp_path)}


def test_before_close_does_not_run(ledger, cfg):
    assert maybe_run_nightly(ledger, cfg, now=BEFORE_CLOSE) is None


def test_after_close_runs_once_and_returns_the_real_eligibility_snapshot(ledger, cfg):
    snapshot = maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE)
    assert isinstance(snapshot, EligibilitySnapshot)
    assert snapshot.strategy == "opening_drive"
    # No graded shadow fire exists in this fresh ledger -- the real, honest answer is "not
    # eligible, no evidence yet", never a guess.
    assert snapshot.eligible is False
    assert snapshot.trades == 0


def test_a_second_call_the_same_day_is_a_noop(ledger, cfg):
    first = maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE)
    assert first is not None
    second = maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE + dt.timedelta(minutes=10))
    assert second is None, "already ran today; must not run again until the next trading day"


def test_the_next_trading_day_runs_again(ledger, cfg):
    first = maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE)
    assert first is not None
    second = maybe_run_nightly(ledger, cfg, now=NEXT_DAY_AFTER_CLOSE)
    assert second is not None, "a new trading day is due for a fresh pass"


def test_naive_now_is_refused(ledger, cfg):
    with pytest.raises(ValueError):
        maybe_run_nightly(ledger, cfg, now=dt.datetime(2026, 11, 11, 16, 5))


def test_an_unreadable_state_file_fails_open(ledger, cfg, tmp_path):
    (tmp_path / NIGHTLY_STATE_FILENAME).write_text("not json")
    snapshot = maybe_run_nightly(ledger, cfg, now=AFTER_CLOSE)
    assert snapshot is not None, "an unreadable state file must be treated as 'not run yet'"
