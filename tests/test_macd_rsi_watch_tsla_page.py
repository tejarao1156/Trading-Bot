"""TSLA's MACD/RSI page is built from the TRADING path's own record, never from the watcher's.

TSLA trades on the paper account. Its page shows the strategy's published state and per-bar rows
(``/api/macd_rsi``'s source) and the real paper round trips the strategy opened, read from the
ledger on the private read-only connection. The record-only watcher writes none of it. Each test is
named after the way it goes wrong.
"""
from __future__ import annotations

import datetime as dt
import json

from test_macd_rsi_dashboard import (  # the core's own builders
    FRIDAY,
    at,
    build_a_day,
    migrated,
    published,
    state_for,
)

from tbot.storage.roundtrips import RoundTrip
from tbot.web import api as api_mod
from tbot.web import macd_rsi_watch_view as view

NOW = at(FRIDAY, 10, 20, 30)


def _trip(occ, opened, closed, entry, exit_, *, carried_by="macd_rsi", reason="macd_rsi", qty=1):
    return RoundTrip(
        occ_symbol=occ, quantity=qty, entry_price=entry, exit_price=exit_, entry_fees=0.0,
        exit_fees=0.0, opened_at=opened, closed_at=closed,
        why_bought={"carried_by": carried_by}, why_sold={"reason": reason, "detail": ""},
        entry_venue="webull", exit_venue="webull")


def _state(tmp_path, as_of=None):
    conn = migrated(tmp_path)
    build_a_day(conn)
    return state_for(conn, published(as_of or NOW - dt.timedelta(seconds=20)))


def _trips(monkeypatch, trips):
    monkeypatch.setattr(api_mod, "read_round_trips", lambda conn: (trips, []))


def test_the_tsla_page_showed_a_fill_the_strategy_did_not_open(tmp_path, monkeypatch):
    """Only a lot whose OPENING order carries ``carried_by == "macd_rsi"`` is the strategy's, and
    only one that opened or closed on the page's day. The opening drive's fills, and the
    strategy's own from another day, are not on this page."""
    ours = _trip("TSLA261030C00345000", at(FRIDAY, 10, 5), at(FRIDAY, 10, 15), 3.20, 3.50)
    drive = _trip("TSLA261030C00350000", at(FRIDAY, 9, 40), at(FRIDAY, 9, 50), 2.00, 1.80,
                  carried_by="opening_drive", reason="stop")
    old = _trip("TSLA261023P00340000", at(dt.date(2026, 10, 22), 10, 0),
                at(dt.date(2026, 10, 22), 10, 30), 1.0, 1.1)
    _trips(monkeypatch, [old, drive, ours])
    out = api_mod._macd_rsi_tsla_view(_state(tmp_path), FRIDAY, NOW)
    assert [r["contract"] for r in out["rows"]] == ["TSLA261030C00345000"]
    row = out["rows"][0]
    assert row["side"] == "call" and row["qty"] == 1 and row["entry"] == 3.2 and row["exit"] == 3.5
    assert row["pnl"] == 30.0 and row["exit_reason"] == "macd_rsi" and row["venue"] == "webull"


def test_the_tsla_page_called_an_unreadable_ledger_an_empty_day(tmp_path, monkeypatch):
    monkeypatch.setattr(api_mod, "read_round_trips", lambda conn: None)
    out = api_mod._macd_rsi_tsla_view(_state(tmp_path), FRIDAY, NOW)
    assert out["rows"] is None and "could not be read" in out["note"]
    # and with no ledger attached at all: the same words, not zero fills
    none = api_mod._macd_rsi_tsla_view(state_for(None, published(NOW)), FRIDAY, NOW)
    assert none["rows"] is None and "could not be read" in none["note"]


def test_the_tsla_page_drew_a_stale_reading_as_live(tmp_path, monkeypatch):
    _trips(monkeypatch, [])
    fresh = api_mod._macd_rsi_tsla_view(_state(tmp_path / "a"), FRIDAY, NOW)["live"]
    assert fresh["state"] == "LIVE" and fresh["live"] is True and fresh["status"] == "signal"
    assert fresh["reading"]["rsi"] == 27.4 and fresh["reading"]["state"] == "ok"
    # the published state is a quarter of an hour old: STALE, in the core's own words
    old = api_mod._macd_rsi_tsla_view(
        _state(tmp_path / "b", NOW - dt.timedelta(minutes=15)), FRIDAY, NOW)["live"]
    assert old["state"] == "STALE" and old["live"] is False and old["why"]
    # fresh state but the newest closed bar closed 20 minutes ago: the BAR is stale
    late = api_mod._macd_rsi_tsla_view(_state(tmp_path / "c"), FRIDAY,
                                       NOW + dt.timedelta(minutes=25))["live"]
    assert late["state"] == "STALE" and late["live"] is False
    # after the bell
    closed = api_mod._macd_rsi_tsla_view(_state(tmp_path / "d"), FRIDAY,
                                         at(FRIDAY, 17, 0))["live"]
    assert closed["state"] == "CLOSED" and closed["live"] is False
    # a strategy switched off says so, rather than looking live
    off = published(NOW, enabled=False, switch_why="a prod profile")
    state = state_for(None, off)
    assert api_mod._macd_rsi_tsla_view(state, FRIDAY, NOW)["live"]["state"] == "NO DATA"


def test_a_dead_bar_feed_under_a_live_cycle_was_shown_as_live(tmp_path, monkeypatch):
    """The mistake (verifier mutant M50): the bar-age rule was never reached by a test, because
    the stale case above also had an old published state. Here the state is 20 s old (fresh)
    but the newest closed 5-minute bar closed at 11:05, 25 minutes before 11:30: over 600 s."""
    _trips(monkeypatch, [])
    now = at(FRIDAY, 11, 30, 0)
    pub = published(now - dt.timedelta(seconds=20))
    pub["last"]["bar_ts"] = at(FRIDAY, 11, 0).isoformat()
    pub["last"]["closes_at"] = at(FRIDAY, 11, 5).isoformat()
    conn = migrated(tmp_path)
    build_a_day(conn)
    live = api_mod._macd_rsi_tsla_view(state_for(conn, pub), FRIDAY, now)["live"]
    assert live["state"] == "STALE" and live["live"] is False


def test_the_tsla_page_lost_what_happened_to_each_signal(tmp_path, monkeypatch):
    _trips(monkeypatch, [])
    out = api_mod._macd_rsi_tsla_view(_state(tmp_path), FRIDAY, NOW)
    by_status = {(s["status"], s["side"]): s["outcome"] for s in out["signals"]}
    assert by_status[("flat-ignored", "call")] == "none"
    assert by_status[("signal", "call")] == "refused-by-R17: R17: earnings blackout"
    assert by_status[("signal", "put")] == "filled"
    assert len(out["recent_bars"]) == 4 and out["recent_bars"][0]["status"] == "no-signal"
    assert out["fires_today"] == 2 and out["fires_cap"] == 10


def test_the_tsla_page_through_the_endpoint_carried_the_traded_record(tmp_path, monkeypatch):
    """End to end through ``payload``: TSLA's signals and fills come from its own record, the
    watcher's files for TSLA hold only the pre-market look and the learned profile, and TSLA is the
    only page served (N13, 20 Nov 2026: SPY and QQQ were removed)."""
    from freezegun import freeze_time

    ours = _trip("TSLA261030P00345000", at(FRIDAY, 10, 5), at(FRIDAY, 10, 15), 3.2, 3.6)
    _trips(monkeypatch, [ours])
    state = _state(tmp_path)
    with freeze_time(NOW.astimezone(dt.UTC)):
        def traded(_symbol, day):
            return api_mod._macd_rsi_tsla_view(state, day, NOW)

        every = view.payload_all({}, tmp_path / "data", NOW, traded_provider=traded)
    assert set(every["symbols"]) == {"TSLA"}, "a page other than TSLA's is served"
    tsla = every["symbols"]["TSLA"]
    assert tsla["mode"] == "traded" and tsla["live"]["state"] == "LIVE"
    assert tsla["traded"]["rows"][0]["contract"] == "TSLA261030P00345000"
    assert [s["status"] for s in tsla["signals"]] == ["flat-ignored", "signal", "signal"]
    assert tsla["learned"]["name"] == "learned_15m" and "trades" not in tsla   # S12: no shadow-symbol keys
    # a symbol that is no longer watched is refused, and never reaches the trading path's view
    asked = []
    gone = view.payload({}, tmp_path / "data", "SPY", NOW,
                        traded_provider=lambda s, d: asked.append(s) or {"rows": []})
    assert gone["available"] is False and "not a watched symbol" in gone["note"] and asked == []
    assert "TSLA261030P00345000" not in json.dumps(gone)
