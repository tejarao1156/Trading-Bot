"""Per-strategy boxes (6 Nov 2026): potential / open / closed / all trades, one
box per strategy, each trade entry carrying its own dollar P&L and its own
open/close date and time -- never just a win/loss flag.

`long_term` is Paper Trading's box alone; every other strategy plus Strategy
Lab's books are Shadow/Learning's. The two never mix
(SHADOW-LLM-PAPER-SPLIT, 6 Nov 2026: the operator's words, "whatever is in
the shadow or learning, it shouldn't use any paper trade trading... it
should be like virtual shadow only").
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

import tbot.web.api as api
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import RoundTrip
from tbot.storage.shadow import (
    prediction_table_for,
    record_shadow_candidate,
    resolve_prediction,
)
from tbot.web.api import DashboardState, create_app

BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)       # Monday 2 Nov 2026
OLD = BASE - dt.timedelta(days=35)       # outside the 30-day display window


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _predict(conn, *, at, occ="TSLA261120C00400000", signal="opening_drive",
             hold_h=2.0, resolution="WIN", pnl=40.0, features=None):
    due = at + dt.timedelta(hours=hold_h)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal=signal, confidence=0.55,
        hold_hours=hold_h, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=due, features=features)
    if resolution is None:
        return
    # long_term's rows live in their own table since SEGREGATION Group E (11 Nov 2026).
    table = prediction_table_for(signal)
    row = conn.execute(
        f"SELECT id FROM {table} WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=0.25,
                       resolution=resolution, table=table)


def _trip(*, occ, strategy, won, opened=BASE, held_h=1.0) -> RoundTrip:
    closed = opened + dt.timedelta(hours=held_h)
    entry, exit_ = (1.00, 2.00) if won else (2.00, 1.00)       # net sign follows `won`
    return RoundTrip(
        occ_symbol=occ, quantity=1, entry_price=entry, exit_price=exit_,
        entry_fees=0.07, exit_fees=0.07, opened_at=opened, closed_at=closed,
        why_bought={"strategy": strategy}, entry_venue="webull", exit_venue="webull")


def test_the_route_is_available_and_read_only(ledger):
    client = TestClient(create_app(DashboardState(conn=ledger)))
    assert client.get("/api/strategy_boxes").status_code == 200
    assert client.post("/api/strategy_boxes").status_code in (404, 405)


def test_no_ledger_is_available_false(ledger):
    body = TestClient(create_app(DashboardState())).get("/api/strategy_boxes").json()
    assert body["available"] is False


def test_long_term_is_under_paper_never_under_shadow(ledger, monkeypatch):
    _predict(ledger, at=BASE, signal="long_term", resolution="WIN", pnl=50.0)
    _predict(ledger, at=BASE, signal="opening_drive", occ="TSLA261106C00400000")
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    body = client.get("/api/strategy_boxes").json()
    assert "long_term" in body["paper"]
    # the removal of 5 Dec 2026 (G1): long_term is the only strategy, so there is no shadow side and no other box
    assert "shadow" not in body
    assert set(body["paper"].keys()) == {"long_term"}


def test_long_term_box_filters_round_trips_by_strategy_and_shows_open_positions(
        ledger, monkeypatch):
    from tbot.risk.portfolio import Position

    trips = [
        _trip(occ="TSLA261120C00400000", strategy="long_term", won=True),
        _trip(occ="TSLA261120C00410000", strategy="opening_drive", won=True),
    ]
    monkeypatch.setattr(api, "read_round_trips", lambda conn: (trips, []))

    class _FakePortfolio:
        def __init__(self):
            self.positions = {"TSLA261127C00380000": Position(
                occ_symbol="TSLA261127C00380000", quantity=1, avg_cost=9.2,
                opened_at=BASE)}

    st = DashboardState(config={"symbol": "TSLA"}, conn=ledger)
    st.portfolio = _FakePortfolio()
    client = TestClient(create_app(st))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["paper"]["long_term"]
    assert len(box["all"]["wins"]) == 1
    assert box["all"]["wins"][0]["occ_symbol"] == "TSLA261120C00400000"
    assert box["open"] == [{"occ_symbol": "TSLA261127C00380000",
                            "opened_at": BASE.isoformat()}]


def test_long_term_box_also_windows_closed_and_all_to_thirty_days(ledger, monkeypatch):
    trips = [_trip(occ="TSLA261120C00400000", strategy="long_term", won=True, opened=OLD)]
    monkeypatch.setattr(api, "read_round_trips", lambda conn: (trips, []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["paper"]["long_term"]
    assert box["all"]["wins"] == [] and box["all"]["losses"] == []
    assert box["last_trade_at"] is not None


def test_trade_count_trend_buckets_by_window_against_now():
    """TRADE-TREND-SUMMARY, 7 Nov 2026: the operator's own words, "last
    day... last week... last 2 weeks and last 4 weeks... how many positive
    or negative trades." Each window is trailing from `now`, and windows
    nest (a win inside the day window is also inside every wider one)."""
    now = BASE
    entries = [
        {"closed_at": (now - dt.timedelta(hours=2)).isoformat(), "won": True},
        {"closed_at": (now - dt.timedelta(days=3)).isoformat(), "won": False},
        {"closed_at": (now - dt.timedelta(days=10)).isoformat(), "won": True},
        {"closed_at": (now - dt.timedelta(days=20)).isoformat(), "won": False},
        {"closed_at": (now - dt.timedelta(days=40)).isoformat(), "won": True},
    ]
    trend = api._trade_count_trend(entries, now)
    assert trend["day"] == {"wins": 1, "losses": 0,
                            "win_change_pct": None, "loss_change_pct": None}
    assert trend["week"]["wins"] == 1 and trend["week"]["losses"] == 1
    assert trend["two_weeks"]["wins"] == 2 and trend["two_weeks"]["losses"] == 1
    assert trend["four_weeks"]["wins"] == 2 and trend["four_weeks"]["losses"] == 2
    # the 40-day-old win is outside every window above, never counted anywhere
    assert sum(w["wins"] for w in trend.values()) < 4 * 2


def test_trade_count_trend_pct_change_against_the_immediately_prior_window():
    now = BASE
    entries = [
        {"closed_at": (now - dt.timedelta(days=1)).isoformat(), "won": True},
        {"closed_at": (now - dt.timedelta(days=2)).isoformat(), "won": True},
        {"closed_at": (now - dt.timedelta(days=9)).isoformat(), "won": True},  # prior week
    ]
    trend = api._trade_count_trend(entries, now)
    assert trend["week"]["wins"] == 2
    assert trend["week"]["win_change_pct"] == 100.0       # prior week's 1 -> this week's 2


def test_trade_count_trend_pct_change_is_none_not_zero_when_the_prior_window_is_empty():
    """CLAUDE.md section 2: unknown is not zero. A strategy's first-ever
    trade must not report a fabricated "0% change" or a divide-by-zero."""
    now = BASE
    entries = [{"closed_at": (now - dt.timedelta(hours=1)).isoformat(), "won": True}]
    trend = api._trade_count_trend(entries, now)
    assert trend["day"]["wins"] == 1
    assert trend["day"]["win_change_pct"] is None
    assert trend["day"]["loss_change_pct"] is None


def test_the_endpoint_serves_a_trend_summary_on_the_box(ledger, monkeypatch):
    now = BASE + dt.timedelta(hours=3)        # strictly after the trade's own exit below
    trips = [_trip(occ="TSLA261120C00400000", strategy="long_term", won=True, opened=BASE)]
    monkeypatch.setattr(api, "read_round_trips", lambda conn: (trips, []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    with freeze_time(now.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    paper_trend = body["paper"]["long_term"]["trend"]
    assert set(paper_trend.keys()) == {"day", "week", "two_weeks", "four_weeks"}
    assert paper_trend["day"]["wins"] == 1


# ------------------------------------------- per-trade parameter readout (8 Nov 2026)


# ------------------------------- per-strategy summary (STRATEGIES-PAGE-SUMMARY, 13 Nov 2026)


def test_long_term_summary_is_filtered_by_strategy_the_same_as_its_other_boxes(
        ledger, monkeypatch):
    """A long_term win and an opening_drive win on the same day: the summary
    must count only the one `_long_term_box` itself would show, the exact
    filter every other key on this box already uses."""
    now = BASE
    trips = [
        _trip(occ="TSLA261120C00400000", strategy="long_term", won=True, opened=now),
        _trip(occ="TSLA261120C00410000", strategy="opening_drive", won=True, opened=now),
    ]
    monkeypatch.setattr(api, "read_round_trips", lambda conn: (trips, []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    with freeze_time((now + dt.timedelta(hours=2)).astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    summary = body["paper"]["long_term"]["summary"]
    assert summary["today"] == {"trades": 1, "wins": 1, "losses": 0}
    assert summary["all_time"] == {"trades": 1, "wins": 1, "losses": 0}


def test_long_term_summarys_all_time_is_not_capped_to_thirty_days(ledger, monkeypatch):
    trips = [_trip(occ="TSLA261120C00400000", strategy="long_term", won=True, opened=OLD)]
    monkeypatch.setattr(api, "read_round_trips", lambda conn: (trips, []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["paper"]["long_term"]
    assert box["all"]["wins"] == []                      # the 30-day display window excludes it
    assert box["summary"]["all_time"] == {"trades": 1, "wins": 1, "losses": 0}


def test_long_term_box_summary_is_zeroed_not_missing_with_no_ledger_attached():
    """`_long_term_box`'s own `state.conn is None` guard: the summary key must
    still be present and zeroed, never absent (a caller indexing `summary`
    must not KeyError just because the ledger was never attached)."""
    box = api._long_term_box(DashboardState(), dt.datetime.now(dt.UTC))
    zero = {"trades": 0, "wins": 0, "losses": 0}
    assert box["summary"] == {"today": zero, "week": zero, "all_time": zero}
