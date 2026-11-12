"""DRIVE-EARN-BACK (11 Nov 2026): `Application._run_drive_earn_back_nightly` is a thin
wrapper over `tbot.shadow_learning.learning.drive_earn_back.maybe_run_nightly` -- it writes nothing, only
logs the readiness snapshot loudly.

A lightweight unit test of the wrapper itself -- a stand-in with just ``.conn``/``.config``
duck-typed, the same way ``tests/test_long_term_giveback_shadow_app_wiring.py`` unit-tests
its own thin per-cycle hook, rather than a full ``build()`` scaffold (whose own logging setup
does not propagate to ``caplog``).
"""
import datetime as dt
import logging
import types

import pytest

from tbot.app import Application
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate

AFTER_CLOSE = dt.datetime(2026, 11, 2, 16, 1, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _fake_app(conn, tmp_path):
    return types.SimpleNamespace(conn=conn, config={"data_dir": str(tmp_path)})


def test_no_connection_is_a_no_op(tmp_path):
    app = types.SimpleNamespace(conn=None, config={"data_dir": str(tmp_path)})
    Application._run_drive_earn_back_nightly(app, AFTER_CLOSE)      # must not raise


def test_the_wrapper_logs_a_readiness_line(ledger, tmp_path, caplog):
    app = _fake_app(ledger, tmp_path)
    with caplog.at_level(logging.INFO, logger="tbot"):
        Application._run_drive_earn_back_nightly(app, AFTER_CLOSE)
    text = "\n".join(r.message for r in caplog.records if r.name.startswith("tbot"))
    assert "drive-earn-back" in text
    assert "opening_drive" in text


def test_a_second_call_the_same_day_logs_nothing_new(ledger, tmp_path, caplog):
    app = _fake_app(ledger, tmp_path)
    Application._run_drive_earn_back_nightly(app, AFTER_CLOSE)
    with caplog.at_level(logging.INFO, logger="tbot"):
        Application._run_drive_earn_back_nightly(app, AFTER_CLOSE + dt.timedelta(minutes=5))
    text = "\n".join(r.message for r in caplog.records if r.name.startswith("tbot"))
    assert "drive-earn-back" not in text
