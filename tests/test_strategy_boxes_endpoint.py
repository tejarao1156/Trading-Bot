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

import tbot.web.api as api
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import RoundTrip
from tbot.storage.shadow import record_shadow_candidate, resolve_prediction
from tbot.web.api import DashboardState, create_app

BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)       # Monday 2 Nov 2026


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _predict(conn, *, at, occ="TSLA261120C00400000", signal="opening_drive",
             hold_h=2.0, resolution="WIN", pnl=40.0):
    due = at + dt.timedelta(hours=hold_h)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal=signal, confidence=0.55,
        hold_hours=hold_h, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=due)
    if resolution is None:
        return
    row = conn.execute(
        "SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=0.25,
                       resolution=resolution)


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
    assert "long_term" not in body["shadow"]
    assert set(body["shadow"].keys()) == {
        "opening_drive", "macd_rsi", "signal_desk", "strategy_space"}


def test_a_shadow_trade_entry_carries_its_own_dollar_pnl_and_timestamps(ledger, monkeypatch):
    opened = BASE
    _predict(ledger, at=opened, signal="opening_drive", resolution="WIN", pnl=123.45)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["opening_drive"]
    (entry,) = box["all"]["wins"]
    assert entry["pnl_dollars"] == 123.45
    assert entry["won"] is True
    assert entry["opened_at"] == opened.astimezone(dt.UTC).isoformat()
    assert entry["closed_at"] is not None
    assert box["closed"]["wins"] == box["all"]["wins"]       # under the cap, identical
    assert box["last_trade_at"] == entry["closed_at"]


def test_wins_and_losses_are_split_not_one_undifferentiated_list(ledger, monkeypatch):
    _predict(ledger, at=BASE, signal="macd_rsi", occ="TSLA261106C00400000",
             resolution="WIN", pnl=10.0)
    _predict(ledger, at=BASE + dt.timedelta(hours=3), signal="macd_rsi",
             occ="TSLA261106C00410000", resolution="LOSS", pnl=-15.0)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["macd_rsi"]
    assert len(box["all"]["wins"]) == 1 and len(box["all"]["losses"]) == 1
    assert box["all"]["wins"][0]["pnl_dollars"] == 10.0
    assert box["all"]["losses"][0]["pnl_dollars"] == -15.0


def test_closed_is_capped_at_twenty_but_all_is_not(ledger, monkeypatch):
    for i in range(25):
        _predict(ledger, at=BASE + dt.timedelta(hours=3 * i),
                 occ=f"TSLA26110{6+i%3}C004{i:02d}000", signal="opening_drive",
                 resolution="WIN", pnl=1.0)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["opening_drive"]
    assert len(box["all"]["wins"]) == 25
    assert len(box["closed"]["wins"]) == 20


def test_an_unresolved_shadow_row_is_open_not_closed(ledger, monkeypatch):
    _predict(ledger, at=BASE, signal="strategy_space", resolution=None)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["strategy_space"]
    assert box["open"] is not None and len(box["open"]) == 1
    assert box["all"]["wins"] == [] and box["all"]["losses"] == []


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
    body = client.get("/api/strategy_boxes").json()
    box = body["paper"]["long_term"]
    assert len(box["all"]["wins"]) == 1
    assert box["all"]["wins"][0]["occ_symbol"] == "TSLA261120C00400000"
    assert box["open"] == [{"occ_symbol": "TSLA261127C00380000",
                            "opened_at": BASE.isoformat()}]


def test_signal_desk_potential_is_the_signals_endpoints_own_desk_entries(ledger, monkeypatch):
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    st = DashboardState(conn=ledger)
    client = TestClient(create_app(st))
    sig_body = client.get("/api/signals").json()
    body = client.get("/api/strategy_boxes").json()
    assert body["shadow"]["signal_desk"]["potential"] == sig_body.get("desk", {}).get("entries")


def test_strategy_space_potential_is_the_strategies_endpoints_own_possible_buys(
        ledger, monkeypatch):
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    st = DashboardState(conn=ledger)
    client = TestClient(create_app(st))
    sp_body = client.get("/api/strategies").json()
    body = client.get("/api/strategy_boxes").json()
    assert body["shadow"]["strategy_space"]["potential"] == sp_body.get("possible_buys")


def test_lab_books_read_the_journal_and_report_a_read_error_rather_than_a_fabricated_zero(
        ledger, monkeypatch, tmp_path):
    from tbot.research.lab_journal import LabJournal

    class _Book:
        def __init__(self, book_id):
            class _Spec:
                pass
            self.spec = _Spec()
            self.spec.book_id = book_id

    class _Lab:
        def __init__(self, journal, books):
            self.journal = journal
            self.books = books

    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    journal = LabJournal(path=tmp_path / "lab_events.jsonl")
    journal.append({"key": "k1", "event": "close", "book": "E_meanrev_inv",
                    "ts": BASE.isoformat(), "occ": "TSLA261120C00400000",
                    "opened_at": (BASE - dt.timedelta(hours=2)).isoformat(),
                    "net": 42.0})
    journal.append({"key": "k2", "event": "close", "book": "E_meanrev_inv",
                    "ts": (BASE + dt.timedelta(hours=1)).isoformat(),
                    "occ": "TSLA261120C00410000",
                    "opened_at": BASE.isoformat(), "net": -5.0})
    st = DashboardState(conn=ledger)
    st.lab = _Lab(journal, [_Book("E_meanrev_inv")])
    client = TestClient(create_app(st))
    body = client.get("/api/strategy_boxes").json()
    box = body["lab_books"]["E_meanrev_inv"]
    assert len(box["all"]["wins"]) == 1 and box["all"]["wins"][0]["pnl_dollars"] == 42.0
    assert len(box["all"]["losses"]) == 1 and box["all"]["losses"][0]["pnl_dollars"] == -5.0
    assert body["lab_books_note"] is None

    # A journal that failed to load must say so, not read back as "no trades".
    journal._read_error = True
    body = client.get("/api/strategy_boxes").json()
    assert body["lab_books"] == {}
    assert "could not be read" in body["lab_books_note"]
