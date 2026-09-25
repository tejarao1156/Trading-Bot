"""The shadow report counted degraded periods as evidence about a strategy.

``tbot.storage.shadow.graded_by_signal`` and ``degraded_windows`` exist,
are correctly built, and are exercised by
``test_the_unfiltered_shadow_report_hid_the_degraded_windows.py`` -- but
nothing under ``src/`` or ``scripts/`` ever called either of them.
``scripts/shadow_report.py``, the *one shipped reader* of
``shadow_prediction``, went straight from ``load_shadow_predictions`` to
``tbot.learning.shadow.stats_for`` and neither of those excludes anything.
So a prediction that resolved while the desk could not act -- the exact
scenario the detector was built to find -- was printed as an ordinary win,
folded into the signal's win rate and its 95% CI, on a report whose one job
is to say what the record honestly supports.

CLAUDE.md section 5: "Periods when the system was degraded are excluded. An
outage is not a market condition." Section "Working practice": "A component
that is built, tested and never called is not a feature."

Survivor storage-books#1 (docs/audit/BLIND-RUN-REST3.json, survivors[59]).
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import pathlib

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.shadow import record_shadow_candidate, resolve_prediction
from tbot.storage.trades import record_rejection

OPEN_ = dt.datetime(2026, 9, 21, 13, 40, tzinfo=dt.UTC)
BLOCKED = "EXIT NOT SENT: TSLA260925C00402500 has had its exit held back"
OCC_DEGRADED = "TSLA260925C00400000"
OCC_CLEAN = "TSLA260925C00410000"


def _load_script():
    script = (pathlib.Path(__file__).resolve().parents[1] / "scripts"
              / "shadow_report.py")
    spec = importlib.util.spec_from_file_location(
        "shadow_report_degraded_periods_test", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "t.sqlite3"
    conn = connect(path)
    migrate(conn)

    # One degraded window: 30 blocked cycles, 60s apart, well inside
    # DEGRADED_JOIN_S (900s) of each other, so `degraded_windows` finds one
    # span rather than 30.
    blocked_from = OPEN_ + dt.timedelta(hours=2)
    for i in range(30):
        record_rejection(conn, as_of=blocked_from + dt.timedelta(seconds=60 * i),
                         rule_code="NO_CANDIDATE", detail=f"{BLOCKED} #{i}")

    # A prediction whose outcome instant lands inside that window: the desk
    # could not act, so this row is a fact about the plumbing, not the
    # strategy.
    at = OPEN_ + dt.timedelta(minutes=30)
    due = blocked_from + dt.timedelta(minutes=10)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=dt.date(2026, 9, 21), rank=1,
        occ_symbol=OCC_DEGRADED, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 9, 25), dte=4, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal="opening_drive",
        confidence=0.55, hold_hours=2.0, risk_allowed=True, refusing_rule=None,
        quantity=1, resolve_after=due)
    pid = conn.execute(
        "SELECT id FROM shadow_prediction WHERE occ_symbol = ?",
        (OCC_DEGRADED,)).fetchone()[0]
    resolve_prediction(conn, int(pid), exit_at=due, exit_price=1.37,
                       exit_source="book", pnl_dollars=17.0, pnl_pct=0.14,
                       resolution="WIN")

    # A second, ordinary prediction well outside the outage, so a legitimate
    # observation is proven NOT to be swept up by the fix (requirement
    # zero: a guard/exclusion that could refuse real evidence is proven not
    # to refuse evidence it should keep).
    clean_at = OPEN_
    clean_due = OPEN_ + dt.timedelta(minutes=5)
    record_shadow_candidate(
        conn, cycle_at=clean_at, market_date=dt.date(2026, 9, 21), rank=1,
        occ_symbol=OCC_CLEAN, root="TSLA", right="C", strike=410.0,
        expiry=dt.date(2026, 9, 25), dte=4, entry_price=1.00, bid=0.95,
        ask=1.05, mid=1.00, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal="opening_drive",
        confidence=0.55, hold_hours=2.0, risk_allowed=True, refusing_rule=None,
        quantity=1, resolve_after=clean_due)
    pid2 = conn.execute(
        "SELECT id FROM shadow_prediction WHERE occ_symbol = ?",
        (OCC_CLEAN,)).fetchone()[0]
    resolve_prediction(conn, int(pid2), exit_at=clean_due, exit_price=1.10,
                       exit_source="book", pnl_dollars=10.0, pnl_pct=0.10,
                       resolution="WIN")

    conn.close()
    return path


def test_the_shadow_report_excludes_a_win_resolved_inside_an_outage(
        db_path, capsys):
    mod = _load_script()
    rc = mod.main(["--db", str(db_path)])
    assert rc == 0
    out = capsys.readouterr().out

    # The report must say a degraded window was found at all -- "0 windows"
    # when the record holds one reads as healthy, which is the mistake
    # `test_the_unfiltered_shadow_report_hid_the_degraded_windows.py` guards
    # in `graded_by_signal` itself; this guards the reader that was never
    # wired to call it.
    assert "degraded window(s) found: 1" in out, (
        "the shipped report never called degraded_windows/graded_by_signal, "
        "so an outage in the record was invisible to its one reader")

    assert "excluded as degraded: 1" in out, (
        "the win resolved inside the outage was folded into the signal's "
        "evidence instead of being counted and set aside")

    # The clean win outside the outage must still be counted -- proof this
    # is an exclusion of the degraded row, not a blanket suppression of the
    # signal's evidence.
    assert "n=1  independent_n=1" in out, (
        "excluding the degraded row must not also drop the legitimate one; "
        "exactly one graded row (the clean win) should remain"
    )
    assert "win rate: 1/1 = 100.0%" in out
