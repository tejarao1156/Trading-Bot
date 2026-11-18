"""Seeding helpers for the all-trades view tests (item 17, 18 Nov 2026).

Every row is written through the repository's own writers where one exists
(`record_shadow_candidate`, `resolve_prediction`), and by plain INSERT only for the three tables
whose writers need a running cycle (`macd_rsi_bar`, `signal_desk_decision_features`, `rejection`,
`host_gap`). The view is read on a SECOND, read-only connection, as the dashboard reads it.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

from tbot.market_calendar import ET
from tbot.storage.roundtrips import RoundTrip
from tbot.storage.shadow import (
    prediction_table_for,
    record_shadow_candidate,
    resolve_prediction,
)

BASE = dt.datetime(2026, 11, 18, 10, 0, tzinfo=ET)          # Wednesday 18 Nov 2026, 10:00 ET
CLOSE = dt.datetime(2026, 11, 18, 16, 0, tzinfo=ET)


def predict(conn, *, at, occ="TSLA261120C00400000", signal="opening_drive", hold_h=2.0,
            resolution="WIN", pnl=40.0, risk_allowed=True, rule=None, rank=1,
            exit_at=None, confidence=0.55):
    """One prediction row, optionally graded. ``resolution=None`` leaves it open."""
    due = at + dt.timedelta(hours=hold_h)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=rank,
        occ_symbol=occ, root="TSLA", right=occ[10] if len(occ) > 10 else "C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=2, entry_price=1.20, bid=1.10, ask=1.30, mid=1.20,
        delta=0.3, gamma=0.01, theta=-0.5, vega=0.1, iv=0.5, spot=400.0, spot_source="t",
        signal=signal, confidence=confidence, hold_hours=hold_h, risk_allowed=risk_allowed,
        refusing_rule=rule if not risk_allowed else None, quantity=1, resolve_after=due)
    if resolution is None:
        return
    table = prediction_table_for(signal)
    row = conn.execute(f"SELECT id FROM {table} WHERE cycle_at = ? AND occ_symbol = ?",
                       (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(
        conn, int(row["id"]), exit_at=exit_at or due, exit_price=1.0, exit_source="book",
        pnl_dollars=None if resolution == "UNKNOWN" else pnl,
        pnl_pct=None if resolution == "UNKNOWN" else 0.25, resolution=resolution, table=table)


def occ(strike: int, *, right: str = "C", expiry: str = "261120") -> str:
    return f"TSLA{expiry}{right}{strike * 1000:08d}"


def bar(conn, *, day: str, bar_ts: str, outcome: str = "none", status: str = "signal",
        side: str | None = "call", detail: str | None = None, occ_symbol: str | None = None,
        ret_30m_bp: float | None = None) -> None:
    conn.execute(
        "INSERT INTO macd_rsi_bar (day, bar_ts, closes_at, status, side, reason, outcome, "
        "outcome_detail, occ_symbol, ret_30m_bp, recorded_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (day, bar_ts, bar_ts, status, side, "rule words", outcome, detail, occ_symbol,
         ret_30m_bp, bar_ts, bar_ts))
    conn.commit()


def desk_reading(conn, *, at: dt.datetime, name: str, confidence: float,
                 quote_age_s: float | None = None) -> None:
    conn.execute(
        "INSERT INTO signal_desk_decision_features (cycle_at, market_date, signal_name, "
        "direction, confidence, quote_age_s, recorded_at) VALUES (?,?,?,?,?,?,?)",
        (at.astimezone(dt.UTC).isoformat(), at.astimezone(ET).date().isoformat(), name, "up",
         confidence, quote_age_s, at.astimezone(dt.UTC).isoformat()))
    conn.commit()


def rejection(conn, *, as_of: str, rule: str = "NO_CANDIDATE", detail: str = "") -> None:
    conn.execute("INSERT INTO rejection (as_of, rule_code, detail, recorded_at) VALUES (?,?,?,?)",
                 (as_of, rule, detail, as_of))
    conn.commit()


def host_gap(conn, *, start: dt.datetime, end: dt.datetime) -> None:
    conn.execute(
        "INSERT INTO host_gap (start_utc, end_utc, wall_s, in_session_s, state, recorded_at) "
        "VALUES (?,?,?,?,?,?)",
        (start.astimezone(dt.UTC).isoformat(), end.astimezone(dt.UTC).isoformat(),
         (end - start).total_seconds(), (end - start).total_seconds(), "asleep",
         end.astimezone(dt.UTC).isoformat()))
    conn.commit()


def trip(*, strategy: str = "long_term", closed: dt.datetime = BASE + dt.timedelta(hours=3),
         entry: float = 5.00, exit_: float = 5.20, venue: str = "webull",
         occ_symbol: str = "TSLA261120C00400000", reason: str = "target") -> RoundTrip:
    return RoundTrip(
        occ_symbol=occ_symbol, quantity=1, entry_price=entry, exit_price=exit_,
        entry_fees=0.06, exit_fees=0.06, opened_at=closed - dt.timedelta(minutes=30),
        closed_at=closed, why_bought={"strategy": strategy}, why_sold={"reason": reason},
        entry_venue=venue, exit_venue=venue, exit_order_id=f"ord-{closed.timestamp():.0f}")


def read_only(path: Path) -> sqlite3.Connection:
    """The dashboard's own kind of connection: read-only, with rows addressable by name."""
    ro = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    return ro


def find(payload: dict, day: str, strategy: str, kind: str) -> dict:
    """One ``(day, strategy, kind)`` block of a payload."""
    d = next(d for d in payload["days"] if d["date"] == day)
    s = next(s for s in d["strategies"] if s["name"] == strategy)
    return s["kinds"][kind]
