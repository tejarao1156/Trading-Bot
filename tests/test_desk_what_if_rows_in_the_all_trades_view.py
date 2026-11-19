"""DESK-SHADOW-BAR (item 19 review B1, 18 Nov 2026): the desk's what-if rows in the all-trades view
and the Shadow page's headline.

The all-trades view (item 17) sent EVERY member of ``COUNTERFACTUAL_SIGNALS`` to ``opening_drive``,
so a ``macd_cross_below_bar`` row showed as an opening-drive what-if and a desk what-if was read
as the drive's. The ten ``*_below_bar`` names belong to ``signal_desk``; the drive's own
counterfactuals stay with ``opening_drive``. The desk's daily row ceiling is listed with the drive's.
"""
from __future__ import annotations

import datetime as dt

import pytest
from freezegun import freeze_time

from tbot.market_calendar import ET
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL, DESK_BELOW_BAR_RULE
from tbot.web import trades_view
from tbot.web.api import DashboardState, create_app
from tests.all_trades_support import BASE, CLOSE, find, occ, predict, read_only

DAY = "2026-11-18"
DESK_KEY = "shadow_signal_desk_max_rows_per_day"
CFG = {"shadow_confidence_refusal_max_rows_per_day": 100,
       "shadow_rich_lifted_max_rows_per_day": 600, "shadow_arms_max_rows_per_day": 6,
       DESK_KEY: 3}


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    yield conn, path
    conn.close()


def _build(path, *, config=CFG):
    ro = read_only(path)
    try:
        return trades_view.build(ro, [], now=CLOSE, days=1, stale_cycles=3, config=config)
    finally:
        ro.close()


def test_a_desk_what_if_row_was_shown_as_an_opening_drive_what_if(ledger):
    """A `macd_cross_below_bar` row lands in the signal_desk what-if block, with its gate, and
    NOT in opening_drive's; the drive's own confidence refusal still lands in opening_drive's."""
    conn, path = ledger
    predict(conn, at=BASE, occ=occ(400), signal="macd_cross_below_bar", risk_allowed=False,
            rule=DESK_BELOW_BAR_RULE, resolution=None)
    predict(conn, at=BASE + dt.timedelta(minutes=1), occ=occ(401), signal=CONFIDENCE_REFUSAL_SIGNAL,
            risk_allowed=False, rule="CONFIDENCE_BELOW_THRESHOLD", resolution=None)
    out = _build(path)
    desk = find(out, DAY, "signal_desk", "what_if")
    assert [r["contract"] for r in desk["rows"]] == [occ(400)]
    assert [r["gate"] for r in desk["rows"]] == [DESK_BELOW_BAR_RULE]
    drive = find(out, DAY, "opening_drive", "what_if")
    assert [r["contract"] for r in drive["rows"]] == [occ(401)]
    assert [r["gate"] for r in drive["rows"]] == ["CONFIDENCE_BELOW_THRESHOLD"]


def test_every_desk_what_if_name_is_a_desk_what_if(ledger):
    conn, path = ledger
    for i, name in enumerate(shadow_db.DESK_BELOW_BAR_SIGNALS):
        predict(conn, at=BASE + dt.timedelta(minutes=i), occ=occ(400 + i), signal=name,
                risk_allowed=False, rule=DESK_BELOW_BAR_RULE, resolution=None)
    out = _build(path, config={**CFG, DESK_KEY: 400})
    assert find(out, DAY, "signal_desk", "what_if")["counts"]["rows"] == 10
    assert find(out, DAY, "opening_drive", "what_if")["counts"]["rows"] == 0


def test_the_desk_daily_ceiling_was_not_listed_with_the_other_writers(ledger):
    """The desk's row ceiling is read from `shadow_signal_desk_max_rows_per_day` and counts the
    ten names together; unreadable is unknown, never a default."""
    conn, path = ledger
    last = None
    for i in range(3):
        last = BASE + dt.timedelta(minutes=i)
        predict(conn, at=last, occ=occ(400 + i), signal=shadow_db.DESK_BELOW_BAR_SIGNALS[i],
                risk_allowed=False, rule=DESK_BELOW_BAR_RULE, resolution=None)
    cap = next(c for c in _build(path)["days"][0]["ceilings"] if c["key"] == DESK_KEY)
    assert (cap["used"], cap["max"], cap["reached"]) == (3, 3, True)
    assert cap["reached_at"] == last.astimezone(ET).isoformat()
    short = next(c for c in _build(path, config={**CFG, DESK_KEY: 400})["days"][0]["ceilings"]
                 if c["key"] == DESK_KEY)
    assert (short["used"], short["max"], short["reached"]) == (3, 400, False)
    blind = next(c for c in _build(path, config={})["days"][0]["ceilings"] if c["key"] == DESK_KEY)
    assert (blind["max"], blind["reached"]) == (None, None)


def test_a_desk_what_if_row_raised_the_open_headline(ledger):
    """Item 17's fix (a) keeps the shared list's members out of the Shadow page's "Open" count;
    the desk's names are in that list, so an open what-if row is not an open shadow trade."""
    conn, _path = ledger
    predict(conn, at=BASE, occ=occ(400), signal="opening_drive", resolution=None)
    for i, name in enumerate(shadow_db.DESK_BELOW_BAR_SIGNALS):
        predict(conn, at=BASE + dt.timedelta(minutes=i + 1), occ=occ(410 + i), signal=name,
                risk_allowed=False, rule=DESK_BELOW_BAR_RULE, resolution=None)
    client = TestClientFor(conn)
    with freeze_time(CLOSE.astimezone(dt.UTC)):
        body = client.get("/api/shadow_pnl").json()
    assert body["open_by_signal"] == {"opening_drive": 1}, body["open_by_signal"]


def TestClientFor(conn):
    from fastapi.testclient import TestClient

    return TestClient(create_app(DashboardState(config={"symbol": "TSLA", "capital": 1000.0},
                                                conn=conn)))
