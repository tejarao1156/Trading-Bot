"""SHADOW-FRESHNESS-COUNTERFACTUAL (10 Nov 2026), named after the mistake: the opening
drive's confidence-refusal counterfactual rows made ``/api/shadow`` look fresh while the
real loop had recorded nothing.

OPENING-DRIVE-SHADOW-GAP (9 Nov 2026) records, on every cycle the drive's own earned
confidence does not clear its acting threshold, the contract it WOULD have bought, as a
shadow row of the signal ``opening_drive_confidence_refused``. ``_read_shadow_facts`` kept the
rich-lifted and the arm counterfactuals out of ``newest`` by name, but not this one, so on a
day the gate refused ~100 checks ``last_recorded_at`` read a minute old. CLAUDE.md section 7:
stale data is always visibly stale.

The refusal rows here are written by the REAL writer (``record_confidence_refusal``).
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from fastapi.testclient import TestClient

from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tbot.web import api as api_module
from tbot.web.api import DashboardState, create_app

DRIVE_AT = dt.datetime(2026, 11, 9, 9, 50, tzinfo=ET)
REFUSED_FROM = dt.datetime(2026, 11, 9, 10, 0, tzinfo=ET)
REFUSALS = 40


def _quote(strike: float) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA261113C00{int(strike * 1000):06d}", root="TSLA",
        expiry=dt.date(2026, 11, 13), right="C", strike=strike, bid=1.0, ask=1.1,
        bid_size=10.0, ask_size=10.0, last=1.05, volume=321.0, open_interest=4567.0,
        iv=0.5, delta=0.4, gamma=0.02, theta=-0.05, vega=0.1)


def _real_drive_row(conn) -> None:
    """One candidate the real loop recorded for the opening drive itself."""
    assert shadow_db.record_shadow_candidate(
        conn, cycle_at=DRIVE_AT, market_date=market_date(DRIVE_AT), rank=1,
        occ_symbol="TSLA261113C00395000", root="TSLA", right="C", strike=395.0,
        expiry=dt.date(2026, 11, 13), dte=4, entry_price=1.20, bid=1.10, ask=1.30, mid=1.20,
        delta=0.3, gamma=0.01, theta=-0.5, vega=0.1, iv=0.5, spot=400.0, spot_source="t",
        signal="opening_drive", confidence=0.55, hold_hours=1.0, risk_allowed=True,
        refusing_rule=None, quantity=1, resolve_after=DRIVE_AT + dt.timedelta(hours=1))


def _confidence_refusals(conn, n: int) -> None:
    """``n`` confidence-refusal rows, one a minute from 10:00 ET, through the real writer."""
    config = load_config(env={})
    for i in range(n):
        batch = shadow_loop.stage_confidence_refusal(
            _quote(400.0 + i), price_of=lambda q: SimpleNamespace(price=1.05),
            cycle_at=REFUSED_FROM + dt.timedelta(minutes=i), confidence=0.40,
            act_threshold=0.55, earned_reason="unproven", drive_meta={}, spot=400.0,
            spot_source="t")
        assert batch is not None
        assert shadow_loop.record_confidence_refusal(conn, batch, config=config) == 1
    assert shadow_db.count_signal_rows(
        conn, shadow_db.CONFIDENCE_REFUSAL_SIGNAL, market_date(REFUSED_FROM)) == n


def _ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _state(conn) -> DashboardState:
    return DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=conn)


def test_a_confidence_refusal_row_made_the_shadow_page_look_fresh(tmp_path):
    """The refusal rows are the NEWEST in the table. The freshness reading must still be the
    real loop's own last row, on the facts and on the page."""
    conn = _ledger(tmp_path)
    _real_drive_row(conn)
    _confidence_refusals(conn, REFUSALS)
    state = _state(conn)

    ok, facts = api_module._ro_read(state, api_module._read_shadow_facts)
    assert ok
    assert facts["newest"] == DRIVE_AT, (
        "the age of the newest REAL candidate moved for a confidence-refusal counterfactual")
    assert facts["refused"] == 0, "a confidence refusal was counted as a risk-rule refusal"

    body = TestClient(create_app(state)).get("/api/shadow").json()
    assert body["available"] is True, body
    assert dt.datetime.fromisoformat(body["last_recorded_at"]) == DRIVE_AT
    assert [s["signal"] for s in body["by_signal"]] == ["opening_drive"]


def test_a_day_of_only_confidence_refusals_has_no_last_recorded_instant(tmp_path):
    """The exact symptom: the real loop recorded nothing and the gate refused all day. The
    page must say nothing was recorded, not "a minute ago"."""
    conn = _ledger(tmp_path)
    _confidence_refusals(conn, REFUSALS)
    state = _state(conn)

    ok, facts = api_module._ro_read(state, api_module._read_shadow_facts)
    assert ok
    assert facts["newest"] is None
    body = TestClient(create_app(state)).get("/api/shadow").json()
    assert body["last_recorded_at"] is None and body["last_recorded_age_s"] is None


def test_every_counterfactual_signal_is_kept_out_of_the_freshness_reading():
    """One list names the counterfactuals; the confidence refusal is in it, so the reader's
    exclusion by that list covers it (and any counterfactual added to it later)."""
    assert shadow_db.CONFIDENCE_REFUSAL_SIGNAL in shadow_db.COUNTERFACTUAL_SIGNALS
