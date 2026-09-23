"""The unfiltered shadow report hid the degraded windows it did not filter by.

``graded_by_signal``'s docstring promised "the windows are returned either
way", and the code set ``windows = ()`` whenever ``exclude_degraded`` was
False. So the report asked for precisely to price an outage -- "how much did
the outage cost us" -- printed ``0 excluded as degraded across 0 window(s)``
while the record held one, which reads as "the system was healthy". Stale data
is always visibly stale; so is an outage nobody was charged for.

The windows are now always found and returned; ``exclude_degraded`` decides
only whether they filter the rows.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.shadow import (
    graded_by_signal,
    record_shadow_candidate,
    resolve_prediction,
)
from tbot.storage.trades import record_rejection

OPEN_ = dt.datetime(2026, 9, 21, 13, 40, tzinfo=dt.UTC)
BLOCKED = "EXIT NOT SENT: TSLA260925C00402500 has had its exit held back"
OCC = "TSLA260925C00400000"


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _outage_and_a_win_inside_it(conn) -> None:
    blocked_from = OPEN_ + dt.timedelta(hours=2)
    for i in range(30):
        record_rejection(conn, as_of=blocked_from + dt.timedelta(seconds=60 * i),
                         rule_code="NO_CANDIDATE", detail=f"{BLOCKED} #{i}")
    at = OPEN_ + dt.timedelta(minutes=30)
    due = blocked_from + dt.timedelta(minutes=10)
    assert record_shadow_candidate(
        conn, cycle_at=at, market_date=dt.date(2026, 9, 21), rank=1,
        occ_symbol=OCC, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 9, 25), dte=4, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal="opening_drive",
        confidence=0.55, hold_hours=2.0, risk_allowed=True, refusing_rule=None,
        quantity=1, resolve_after=due)
    pid = conn.execute("SELECT id FROM shadow_prediction").fetchone()[0]
    assert resolve_prediction(conn, int(pid), exit_at=due, exit_price=1.37,
                              exit_source="book", pnl_dollars=17.0,
                              pnl_pct=0.14, resolution="WIN")


def test_the_unfiltered_report_still_shows_the_degraded_windows(conn):
    _outage_and_a_win_inside_it(conn)
    raw = graded_by_signal(conn, exclude_degraded=False)
    assert len(raw.windows) == 1, (
        "the unfiltered report returned no windows while the record holds one, "
        "so it read as a healthy period")
    assert raw.describe()[0].endswith("across 1 window(s)")
    assert any(line.startswith("  degraded: ") for line in raw.describe())
    # ... and they filtered nothing, which is the point of asking unfiltered.
    assert raw.excluded_degraded == 0
    assert raw.by_signal[0].n == 1 and raw.by_signal[0].wins == 1
    assert raw.by_signal[0].excluded_degraded == 0


def test_the_filtered_report_still_excludes_the_outage(conn):
    """The other direction: returning the windows unfiltered must not stop the
    default report from filtering by them."""
    _outage_and_a_win_inside_it(conn)
    rec = graded_by_signal(conn)
    assert len(rec.windows) == 1
    assert rec.excluded_degraded == 1
    assert rec.by_signal[0].n == 0 and rec.by_signal[0].excluded_degraded == 1
