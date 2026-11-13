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
    assert "long_term" not in body["shadow"]
    assert set(body["shadow"].keys()) == {
        "opening_drive", "macd_rsi", "signal_desk"}


def test_a_shadow_trade_entry_carries_its_own_dollar_pnl_and_timestamps(ledger, monkeypatch):
    opened = BASE
    _predict(ledger, at=opened, signal="opening_drive", resolution="WIN", pnl=123.45)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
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
    with freeze_time(BASE.astimezone(dt.UTC)):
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
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["opening_drive"]
    assert len(box["all"]["wins"]) == 25
    assert len(box["closed"]["wins"]) == 20


def test_an_unresolved_shadow_row_is_open_not_closed(ledger, monkeypatch):
    _predict(ledger, at=BASE, signal="macd_rsi", resolution=None)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["macd_rsi"]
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
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["paper"]["long_term"]
    assert len(box["all"]["wins"]) == 1
    assert box["all"]["wins"][0]["occ_symbol"] == "TSLA261120C00400000"
    assert box["open"] == [{"occ_symbol": "TSLA261127C00380000",
                            "opened_at": BASE.isoformat(), "features": None}]


def test_signal_desk_potential_is_the_signals_endpoints_own_desk_entries(ledger, monkeypatch):
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    st = DashboardState(conn=ledger)
    client = TestClient(create_app(st))
    sig_body = client.get("/api/signals").json()
    body = client.get("/api/strategy_boxes").json()
    assert body["shadow"]["signal_desk"]["potential"] == sig_body.get("desk", {}).get("entries")



def test_lab_books_read_the_journal_and_report_a_read_error_rather_than_a_fabricated_zero(
        ledger, monkeypatch, tmp_path):
    from tbot.shadow_learning.research.lab_journal import LabJournal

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
    # Frozen 2h after both closes (not at BASE itself) -- the trend windows
    # end at "now" with an exclusive upper bound, matching a real read,
    # which always lands strictly after a trade that already closed.
    with freeze_time((BASE + dt.timedelta(hours=2)).astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["lab_books"]["E_meanrev_inv"]
    assert len(box["all"]["wins"]) == 1 and box["all"]["wins"][0]["pnl_dollars"] == 42.0
    assert len(box["all"]["losses"]) == 1 and box["all"]["losses"][0]["pnl_dollars"] == -5.0
    assert body["lab_books_note"] is None
    assert box["trend"]["day"] == {"wins": 1, "losses": 1,
                                   "win_change_pct": None, "loss_change_pct": None}

    # A journal that failed to load must say so, not read back as "no trades".
    journal._read_error = True
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    assert body["lab_books"] == {}
    assert "could not be read" in body["lab_books_note"]


def test_a_shadow_trade_older_than_thirty_days_is_excluded_but_still_sets_last_trade_at(
        ledger, monkeypatch):
    """TRADE-HISTORY-WINDOW, 7 Nov 2026: the operator's own words, "only show
    me for the last 30 days... everything you can store in the DB, that's a
    different thing." "closed"/"all" are windowed; `last_trade_at` is not --
    a strategy quiet for 35 days must say so, never look identical to one
    that traded today (CLAUDE.md section 2, unknown is not zero)."""
    _predict(ledger, at=OLD, signal="opening_drive", resolution="WIN", pnl=99.0)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["opening_drive"]
    assert box["all"]["wins"] == [] and box["all"]["losses"] == []
    assert box["closed"]["wins"] == [] and box["closed"]["losses"] == []
    assert box["last_trade_at"] is not None


def test_a_recent_shadow_trade_is_kept_while_an_older_one_in_the_same_strategy_is_dropped(
        ledger, monkeypatch):
    _predict(ledger, at=OLD, occ="TSLA261106C00500000", signal="opening_drive",
             resolution="WIN", pnl=1.0)
    _predict(ledger, at=BASE, occ="TSLA261106C00400000", signal="opening_drive",
             resolution="LOSS", pnl=-2.0)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["opening_drive"]
    assert box["all"]["wins"] == []                 # the 35-day-old win fell outside the window
    assert len(box["all"]["losses"]) == 1            # the recent loss stays
    assert box["all"]["losses"][0]["pnl_dollars"] == -2.0


def test_long_term_box_also_windows_closed_and_all_to_thirty_days(ledger, monkeypatch):
    trips = [_trip(occ="TSLA261120C00400000", strategy="long_term", won=True, opened=OLD)]
    monkeypatch.setattr(api, "read_round_trips", lambda conn: (trips, []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["paper"]["long_term"]
    assert box["all"]["wins"] == [] and box["all"]["losses"] == []
    assert box["last_trade_at"] is not None


def test_lab_book_all_trades_also_windows_to_thirty_days(ledger, monkeypatch, tmp_path):
    from tbot.shadow_learning.research.lab_journal import LabJournal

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
                    "ts": OLD.isoformat(), "occ": "TSLA261120C00400000",
                    "opened_at": (OLD - dt.timedelta(hours=2)).isoformat(),
                    "net": 42.0})
    st = DashboardState(conn=ledger)
    st.lab = _Lab(journal, [_Book("E_meanrev_inv")])
    client = TestClient(create_app(st))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["lab_books"]["E_meanrev_inv"]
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


def test_the_endpoint_serves_a_trend_summary_on_every_box_type(ledger, monkeypatch):
    now = BASE + dt.timedelta(hours=3)        # strictly after both trades' own exits below
    _predict(ledger, at=BASE, signal="opening_drive", resolution="WIN", pnl=10.0)
    trips = [_trip(occ="TSLA261120C00400000", strategy="long_term", won=True, opened=BASE)]
    monkeypatch.setattr(api, "read_round_trips", lambda conn: (trips, []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    with freeze_time(now.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    shadow_trend = body["shadow"]["opening_drive"]["trend"]
    assert set(shadow_trend.keys()) == {"day", "week", "two_weeks", "four_weeks"}
    assert shadow_trend["day"]["wins"] == 1
    paper_trend = body["paper"]["long_term"]["trend"]
    assert set(paper_trend.keys()) == {"day", "week", "two_weeks", "four_weeks"}
    assert paper_trend["day"]["wins"] == 1


# ------------------------------------------- per-trade parameter readout (8 Nov 2026)


def test_an_opening_drive_trade_shows_its_own_captured_feature_readout(ledger, monkeypatch):
    _predict(ledger, at=BASE, signal="opening_drive", resolution="WIN", pnl=10.0,
            features={"od_move": 0.004, "od_rsi": 61.0, "od_adx": 23.4,
                      "volume": 321.0, "open_interest": 4567.0})
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["opening_drive"]
    (entry,) = box["all"]["wins"]
    assert entry["features"]["od_move"] == pytest.approx(0.004)
    assert entry["features"]["od_rsi"] == pytest.approx(61.0)
    assert entry["features"]["od_adx"] == pytest.approx(23.4)
    assert entry["features"]["volume"] == pytest.approx(321.0)
    assert entry["features"]["open_interest"] == pytest.approx(4567.0)
    # macd_rsi columns never leak into an opening_drive readout
    assert "mr_rsi" not in entry["features"]
    assert box["features_note"] is None


def test_a_macd_rsi_trade_with_no_captured_row_shows_a_null_readout_not_a_fabricated_one(
        ledger, monkeypatch):
    _predict(ledger, at=BASE, signal="macd_rsi", resolution="WIN", pnl=10.0)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["macd_rsi"]
    (entry,) = box["all"]["wins"]
    assert entry["features"] is None


def test_an_opening_drive_trade_shows_its_od_maximal_capture_fields(ledger, monkeypatch):
    """OD-MAXIMAL-CAPTURE, 13 Nov 2026: `od_why`/`od_bar_age_s`/`od_in_window`/
    `od_quote_age_s`/`od_underlying_age_s` are captured beside the fields the 8 Nov readout
    already showed, read exactly as stored, never fabricated."""
    _predict(ledger, at=BASE, signal="opening_drive", resolution="WIN", pnl=10.0,
            features={"od_move": 0.004, "od_why": "move cleared the threshold",
                      "od_bar_age_s": 12.5, "od_in_window": True,
                      "od_quote_age_s": 1.1, "od_underlying_age_s": 0.3})
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["opening_drive"]
    (entry,) = box["all"]["wins"]
    assert entry["features"]["od_why"] == "move cleared the threshold"
    assert entry["features"]["od_bar_age_s"] == pytest.approx(12.5)
    assert entry["features"]["od_in_window"] == 1
    assert entry["features"]["od_quote_age_s"] == pytest.approx(1.1)
    assert entry["features"]["od_underlying_age_s"] == pytest.approx(0.3)


def test_a_macd_rsi_trade_shows_its_mr_maximal_capture_fields(ledger, monkeypatch):
    """MR-MAXIMAL-CAPTURE, 13 Nov 2026: `mr_reason`/`mr_bar_ts`/`mr_closes_at`/`mr_age_s`/
    `mr_holes`/`mr_in_window`/`mr_slot_ts` are captured beside the fields the 8 Nov readout
    already showed, read exactly as stored, never fabricated."""
    bar_ts = (BASE - dt.timedelta(minutes=1)).isoformat()
    closes_at = BASE.isoformat()
    slot_ts = BASE.isoformat()
    _predict(ledger, at=BASE, signal="macd_rsi", resolution="WIN", pnl=10.0,
            features={"mr_rsi": 71.0, "mr_reason": "RSI extreme with MACD confirmation",
                      "mr_bar_ts": bar_ts, "mr_closes_at": closes_at, "mr_age_s": 4.0,
                      "mr_holes": 0, "mr_in_window": True, "mr_slot_ts": slot_ts})
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["macd_rsi"]
    (entry,) = box["all"]["wins"]
    assert entry["features"]["mr_reason"] == "RSI extreme with MACD confirmation"
    assert entry["features"]["mr_bar_ts"] == bar_ts
    assert entry["features"]["mr_closes_at"] == closes_at
    assert entry["features"]["mr_age_s"] == pytest.approx(4.0)
    assert entry["features"]["mr_holes"] == 0
    assert entry["features"]["mr_in_window"] == 1
    assert entry["features"]["mr_slot_ts"] == slot_ts


def test_signal_desk_trade_with_no_captured_row_shows_a_null_readout_not_a_fabricated_one(
        ledger, monkeypatch):
    """signal_desk's own `signal_desk_decision_features` table
    (SIGNAL-DESK-MAXIMAL-CAPTURE, 13 Nov 2026) is keyed by `(cycle_at, signal_name)`, never
    `(cycle_at, occ_symbol)` -- a `shadow_prediction` row with no matching
    `signal_desk_decision_features` row (as here: none was written) must still show `None`,
    never a fabricated reading, and `features_note` must no longer claim nothing is captured
    at all (CLAUDE.md section 2, unknown is not zero)."""
    # signal_desk's box aggregates its raw signal names (mean_reversion, momentum, ...);
    # the literal string "signal_desk" is never written to shadow_prediction itself.
    _predict(ledger, at=BASE, signal="mean_reversion", resolution="WIN", pnl=5.0,
            occ="TSLA261106C00400000")
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["signal_desk"]
    assert box["features_note"] is None
    (entry,) = box["all"]["wins"]
    assert entry["features"] is None


def test_signal_desk_trade_reads_its_own_feature_row_by_cycle_at_and_signal_name(
        ledger, monkeypatch):
    """A `signal_desk_decision_features` row keyed `(cycle_at, signal_name)` is joined onto
    its matching `shadow_prediction` trade entry, even though `signal_desk_decision_features`
    carries no `occ_symbol` column at all -- the join is on the signal tag, never the
    contract."""
    from tbot.storage.signal_desk_features import record_signal_desk_decision_features

    _predict(ledger, at=BASE, signal="mean_reversion", resolution="WIN", pnl=5.0,
            occ="TSLA261106C00400000")
    record_signal_desk_decision_features(
        ledger, cycle_at=BASE, market_date=BASE.astimezone(ET).date(),
        rows=[{"signal_name": "mean_reversion", "direction": "up", "confidence": 0.62,
              "why": "RSI oversold bounce", "reasons": ["rsi_below_30"],
              "blockers": [], "carried_by": "chart", "chart_rsi": 28.5,
              "quote_age_s": 1.2, "underlying_age_s": 0.4}])
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["shadow"]["signal_desk"]
    assert box["features_note"] is None
    (entry,) = box["all"]["wins"]
    assert entry["features"]["direction"] == "up"
    assert entry["features"]["why"] == "RSI oversold bounce"
    assert entry["features"]["reasons"] == ["rsi_below_30"]
    assert entry["features"]["blockers"] == []
    assert entry["features"]["chart_rsi"] == pytest.approx(28.5)
    assert entry["features"]["quote_age_s"] == pytest.approx(1.2)
    # macd_rsi/opening_drive columns never leak into a signal_desk readout
    assert "mr_rsi" not in entry["features"]
    assert "od_move" not in entry["features"]


def test_a_long_term_trade_reads_its_od_feature_readout_from_its_own_why_bought(
        ledger, monkeypatch):
    trip = RoundTrip(
        occ_symbol="TSLA261120C00400000", quantity=1, entry_price=1.0, exit_price=2.0,
        entry_fees=0.07, exit_fees=0.07, opened_at=BASE,
        closed_at=BASE + dt.timedelta(hours=1),
        why_bought={"strategy": "long_term",
                   "drive": {"move": 0.006, "chart": {"rsi": 58.0}, "trend": {"adx": 19.0}}},
        entry_venue="webull", exit_venue="webull")
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([trip], []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["paper"]["long_term"]
    (entry,) = box["all"]["wins"]
    assert entry["features"]["od_move"] == pytest.approx(0.006)
    assert entry["features"]["od_rsi"] == pytest.approx(58.0)
    assert entry["features"]["od_adx"] == pytest.approx(19.0)
    # not available through why_bought -- None, never a fabricated zero
    assert entry["features"]["volume"] is None
    assert entry["features"]["open_interest"] is None


def test_a_long_term_trade_reads_od_why_bar_age_and_in_window_from_its_own_why_bought(
        ledger, monkeypatch):
    """OD-MAXIMAL-CAPTURE, 13 Nov 2026: `why`/`bar_age_s`/`in_window` are `DriveReading`'s
    own fields, already written into `why_bought['drive']` under their bare names by
    `app._drive_meta` -- a `long_term` trade's readout must surface them exactly like
    `move`/`chart`/`trend` already are. `od_quote_age_s`/`od_underlying_age_s` stay `None`:
    they are never written into this sub-dict at all (see `_od_readout_from_drive`'s own
    docstring), so there is nothing here to fabricate a reading from."""
    trip = RoundTrip(
        occ_symbol="TSLA261120C00400000", quantity=1, entry_price=1.0, exit_price=2.0,
        entry_fees=0.07, exit_fees=0.07, opened_at=BASE,
        closed_at=BASE + dt.timedelta(hours=1),
        why_bought={"strategy": "long_term",
                   "drive": {"move": 0.006, "why": "move cleared the threshold up",
                            "bar_age_s": 7.5, "in_window": True}},
        entry_venue="webull", exit_venue="webull")
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([trip], []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["paper"]["long_term"]
    (entry,) = box["all"]["wins"]
    assert entry["features"]["od_why"] == "move cleared the threshold up"
    assert entry["features"]["od_bar_age_s"] == pytest.approx(7.5)
    assert entry["features"]["od_in_window"] is True
    assert entry["features"]["od_quote_age_s"] is None
    assert entry["features"]["od_underlying_age_s"] is None


# ------------------------------- per-strategy summary (STRATEGIES-PAGE-SUMMARY, 13 Nov 2026)


def test_a_shadow_strategys_summary_splits_today_week_and_all_time(ledger, monkeypatch):
    """opening_drive gets a win today (Wednesday), a loss earlier this same
    calendar week (Monday, BASE itself), a win last calendar week, and a much
    older win that only shows up in all time -- the four windows must not
    blur together, and all_time must not drop the 35-day-old trade the "all"
    display list already excludes (TRADE-HISTORY-WINDOW)."""
    now = BASE + dt.timedelta(days=2, hours=5)         # Wednesday, this same week
    last_week = BASE - dt.timedelta(days=7)             # Monday, the week before
    _predict(ledger, at=now - dt.timedelta(hours=2), occ="TSLA261106C00400000",
             signal="opening_drive", resolution="WIN", pnl=10.0)
    _predict(ledger, at=BASE, occ="TSLA261106C00410000",      # this week, not today
             signal="opening_drive", resolution="LOSS", pnl=-5.0)
    _predict(ledger, at=last_week, occ="TSLA261106C00430000",
             signal="opening_drive", resolution="WIN", pnl=2.0)
    _predict(ledger, at=OLD, occ="TSLA261106C00420000",
             signal="opening_drive", resolution="WIN", pnl=1.0)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([], []))
    client = TestClient(create_app(DashboardState(conn=ledger)))
    with freeze_time(now.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    summary = body["shadow"]["opening_drive"]["summary"]
    assert summary["today"] == {"trades": 1, "wins": 1, "losses": 0}
    assert summary["week"] == {"trades": 2, "wins": 1, "losses": 1}
    # all_time counts both the prior-week trade and the 35-day-old trade the
    # "all" display window (30 days) already excludes -- a real, separate
    # count, never the windowed one.
    assert summary["all_time"] == {"trades": 4, "wins": 3, "losses": 1}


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


def test_a_long_term_trade_with_no_drive_in_why_bought_shows_a_null_readout(
        ledger, monkeypatch):
    trip = _trip(occ="TSLA261120C00400000", strategy="long_term", won=True)
    monkeypatch.setattr(api, "read_round_trips", lambda conn: ([trip], []))
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"}, conn=ledger)))
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/strategy_boxes").json()
    box = body["paper"]["long_term"]
    (entry,) = box["all"]["wins"]
    assert entry["features"] is None
