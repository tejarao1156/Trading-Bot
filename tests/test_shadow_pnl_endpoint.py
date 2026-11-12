"""The shadow-side P&L panel the operator asked for (6 Nov 2026): today / this
week / the whole record, per strategy, mirroring what /api/pnl already shows
for real fills -- but for the strategies that place no real order.

Every number here is `graded_by_signal`'s own statistic (CLAUDE.md section 5:
a row count is not a sample size), never a second computation of it. Verified
tonight against the live store: `strategy_space` has written zero rows to
`shadow_prediction` ever -- its own shadow activity lives in a separate store
(`tbot.shadow_learning.strategy_space.shadow.ShadowBook`), confirmed by
`tbot.learning.tier_promotion`'s own docstring -- so this endpoint must say so
explicitly rather than serve a fabricated zero-valued row that reads as "it
ran and did nothing".
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.learning import tier_promotion
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import (
    COUNTERFACTUAL_SIGNALS,
    prediction_table_for,
    record_shadow_candidate,
    resolve_prediction,
)
from tbot.web.api import DashboardState, create_app

BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)       # Monday 2 Nov 2026


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _predict(conn, *, at, occ="TSLA261120C00400000", signal="opening_drive",
             hold_h=2.0, resolution="WIN", pnl=40.0, risk_allowed=True):
    due = at + dt.timedelta(hours=hold_h)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal=signal, confidence=0.55,
        hold_hours=hold_h, risk_allowed=risk_allowed,
        refusing_rule=None if risk_allowed else "R7", quantity=1,
        resolve_after=due)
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


def _client(conn) -> TestClient:
    st = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=conn)
    client = TestClient(create_app(st))
    client.get("/api/shadow_pnl")            # warm every lazy import outside any clock
    return client


def test_the_route_is_available_and_read_only(ledger):
    client = _client(ledger)
    assert client.post("/api/shadow_pnl").status_code in (404, 405)
    before = ledger.execute(
        "SELECT count(*), sum(resolved), max(id) FROM shadow_prediction").fetchone()[:]
    for _ in range(3):
        assert client.get("/api/shadow_pnl").status_code == 200
    after = ledger.execute(
        "SELECT count(*), sum(resolved), max(id) FROM shadow_prediction").fetchone()[:]
    assert tuple(before) == tuple(after)


def test_today_week_and_all_time_partition_correctly(ledger):
    # Monday 2 Nov (this week, not today), Thursday 5 Nov (this week, not
    # today), Friday 6 Nov (today), and one row from last week entirely.
    _predict(ledger, at=BASE, occ="TSLA261120C00401000")                       # Mon 2 Nov
    _predict(ledger, at=BASE + dt.timedelta(days=3), occ="TSLA261120C00402000")  # Thu 5 Nov
    today = BASE + dt.timedelta(days=4)                                        # Fri 6 Nov
    _predict(ledger, at=today, occ="TSLA261120C00403000")
    _predict(ledger, at=BASE - dt.timedelta(days=3), occ="TSLA261120C00404000")  # last week
    client = _client(ledger)
    with freeze_time(today.astimezone(dt.UTC)):
        body = client.get("/api/shadow_pnl").json()
    assert body["available"] is True
    assert body["asof"] == "2026-11-06"
    (today_row,) = body["today"]["by_signal"]
    assert today_row["n"] == 1
    (week_row,) = body["week"]["by_signal"]
    assert week_row["n"] == 3, "the week must hold Monday through today, not just today"
    (all_row,) = body["all_time"]["by_signal"]
    assert all_row["n"] == 4, "all_time must also hold last week's row"


def test_a_monday_boundary_excludes_the_prior_friday(ledger):
    monday = BASE
    friday_before = monday - dt.timedelta(days=3)
    _predict(ledger, at=friday_before, occ="TSLA261120C00404000")
    _predict(ledger, at=monday, occ="TSLA261120C00401000")
    client = _client(ledger)
    with freeze_time(monday.astimezone(dt.UTC)):
        body = client.get("/api/shadow_pnl").json()
    (week_row,) = body["week"]["by_signal"]
    assert week_row["n"] == 1, "the prior Friday is a different week and must not count"
    (today_row,) = body["today"]["by_signal"]
    assert today_row["n"] == 1


def test_counterfactual_signals_are_excluded(ledger):
    _predict(ledger, at=BASE, signal="opening_drive")
    for sig in COUNTERFACTUAL_SIGNALS:
        _predict(ledger, at=BASE, occ=f"TSLA261120C0040{len(sig)}000", signal=sig)
    client = _client(ledger)
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/shadow_pnl").json()
    names = {r["signal"] for r in body["all_time"]["by_signal"]}
    assert names == {"opening_drive"}
    assert not (names & set(COUNTERFACTUAL_SIGNALS))


def test_a_signal_with_zero_rows_is_named_absent_not_fabricated_as_zero(ledger):
    _predict(ledger, at=BASE, signal="opening_drive")
    client = _client(ledger)
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = client.get("/api/shadow_pnl").json()
    names = {r["signal"] for r in body["all_time"]["by_signal"]}
    assert "strategy_space" not in names, (
        "zero rows must not be served as a fabricated zero-valued entry")
    assert "strategy_space" in body["no_data_strategies"]
    assert "ShadowBook" in body["strategy_space_note"]
    assert "shadow_prediction" in body["strategy_space_note"]


def test_open_predictions_are_counted_by_signal_without_unsafe_sql(ledger, monkeypatch):
    now = BASE + dt.timedelta(hours=1)
    _predict(ledger, at=BASE, occ="TSLA261120C00401000", resolution=None)   # still open
    _predict(ledger, at=BASE, occ="TSLA261120C00402000", resolution="WIN")  # closed
    # Prove no text comparison on resolve_after reached SQL: corrupt the column
    # with a naive/unparseable stamp on an UNRESOLVED row and confirm the open
    # count still reflects it (a `resolve_after <= ?` WHERE clause would have
    # either crashed on comparison or silently miscounted it).
    ledger.execute("INSERT INTO shadow_prediction (cycle_at, market_date, rank, occ_symbol,"
                   " root, right, strike, expiry, signal, hold_hours, risk_allowed, quantity,"
                   " resolve_after, resolved, recorded_at) VALUES (?, '2026-11-02', 1, ?,"
                   " 'TSLA', 'C', 1, '2026-11-20', 'opening_drive', 2, 1, 1, ?, 0, 'now')",
                   (BASE.astimezone(dt.UTC).isoformat(), "TSLA261120C00409000", "garbage"))
    ledger.commit()
    client = _client(ledger)
    with freeze_time(now.astimezone(dt.UTC)):
        body = client.get("/api/shadow_pnl").json()
    assert body["open_by_signal"]["opening_drive"] == 2


def test_no_ledger_and_unreadable_ledger_are_distinct_from_empty(ledger):
    client = _client(ledger)
    body = client.get("/api/shadow_pnl").json()
    assert body["available"] is True and body["all_time"]["by_signal"] == []

    ledger.execute("DROP TABLE shadow_prediction")
    ledger.commit()
    body = _client(ledger).get("/api/shadow_pnl").json()
    assert body["available"] is False and "note" in body

    assert TestClient(create_app(DashboardState())).get(
        "/api/shadow_pnl").json()["available"] is False


def test_strategy_tiers_are_read_from_the_existing_tier_promotion_module(ledger):
    cfg = {"symbol": "TSLA", "capital": 1000.0, "long_term_mode": "act",
          "opening_drive_mode": "shadow"}
    st = DashboardState(config=cfg, conn=ledger)
    client = TestClient(create_app(st))
    body = client.get("/api/shadow_pnl").json()
    full = tier_promotion.promoted_strategies(cfg)
    assert full["long_term"] == "paper"                    # the source still has it
    assert "long_term" not in body["strategy_tiers"]        # this endpoint never serves it
    assert body["strategy_tiers"] == {k: v for k, v in full.items() if k != "long_term"}
    assert body["strategy_tiers"]["opening_drive"] == "shadow"
    assert "long_term" not in body["strategy_groups"]
    assert body["strategy_groups"] == {k: list(v) for k, v in
                                       tier_promotion.STRATEGY_TAGS.items()
                                       if k != "long_term"}


def test_long_term_is_excluded_even_though_its_own_shadow_record_exists(ledger):
    """SHADOW-LLM-PAPER-SPLIT, 6 Nov 2026: the operator's words, "whatever is
    in the shadow or learning, it shouldn't use any paper trade trading...
    it should be like virtual shadow only." `long_term` is promoted (paper
    tier) and keeps writing its own shadow-tracked rows unchanged -- but this
    endpoint must never serve them."""
    _predict(ledger, at=BASE, signal="long_term", resolution="WIN", pnl=50.0)
    _predict(ledger, at=BASE, signal="opening_drive", occ="TSLA261106C00400000")
    with freeze_time(BASE.astimezone(dt.UTC)):
        body = _client(ledger).get("/api/shadow_pnl").json()
    for window in ("today", "week", "all_time"):
        signals = {r["signal"] for r in body[window]["by_signal"]}
        assert "long_term" not in signals, (window, signals)
        assert "opening_drive" in signals
    assert "long_term" not in body["open_by_signal"]
    assert "long_term" not in body["no_data_strategies"]
    # The row really is still recorded, just not served by this endpoint -- in
    # long_term's own table since SEGREGATION Group E (11 Nov 2026), never in
    # the shadow strategies' shared one.
    assert ledger.execute(
        "SELECT COUNT(*) FROM long_term_prediction WHERE signal = 'long_term'"
    ).fetchone()[0] == 1
    assert ledger.execute(
        "SELECT COUNT(*) FROM shadow_prediction WHERE signal = 'long_term'"
    ).fetchone()[0] == 0


def test_the_handler_calls_graded_by_signal_and_does_not_recompute_its_statistics(
        ledger, monkeypatch):
    import tbot.storage.shadow as shadow_db

    _predict(ledger, at=BASE, signal="opening_drive")
    calls = []
    real = shadow_db.graded_by_signal

    def spy(conn, **kw):
        calls.append(kw)
        return real(conn, **kw)

    # The handler does `from tbot.storage.shadow import graded_by_signal`
    # locally (this module's own convention, see `_shadow_payload`), so
    # patching the attribute on `tbot.storage.shadow` itself is what a
    # call-time import actually resolves against.
    monkeypatch.setattr(shadow_db, "graded_by_signal", spy)
    client = _client(ledger)
    calls.clear()                    # drop the warm-up call from _client()
    with freeze_time(BASE.astimezone(dt.UTC)):
        client.get("/api/shadow_pnl")
    assert len(calls) == 3, "expected one graded_by_signal call per window (today/week/all_time)"
    starts_ends = {(c.get("start"), c.get("end")) for c in calls}
    assert (None, None) in starts_ends or any(
        c.get("start") is None for c in calls), "all_time must pass no lower bound"
