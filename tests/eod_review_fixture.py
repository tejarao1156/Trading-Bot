"""Builders for the end-of-day review's tests: prediction rows, a small ledger, bars, a book snapshot.

Nothing here reads the live data directory. A ledger is built in a temporary folder with the real
schema, and every stamp is timezone-aware.
"""
from __future__ import annotations

import datetime as dt
import json
import random
from pathlib import Path

from tbot.market_calendar import ET
from tbot.research.eod_review import Bar
from tbot.research.option_book_replay import BookQuote, BookSnapshot
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import (
    SHADOW_PREDICTION_TABLE,
    PredictionRow,
    prediction_table_for,
    record_shadow_candidate,
    resolve_prediction,
)

DAY = dt.date(2026, 11, 18)                         # Wednesday, a full session
OPEN = dt.datetime(2026, 11, 18, 9, 30, tzinfo=ET)
CLOSE = dt.datetime(2026, 11, 18, 16, 0, tzinfo=ET)
AFTER_CLOSE = dt.datetime(2026, 11, 18, 17, 0, tzinfo=ET)


def prediction(*, at: dt.datetime, hold_h: float = 1.0, occ: str = "TSLA261204C00400000",
               right: str = "C", signal: str = "opening_drive", risk_allowed: bool = True,
               refusing_rule: str | None = None, resolved: bool = True, resolution: str | None = "WIN",
               pnl: float | None = 10.0, table: str = SHADOW_PREDICTION_TABLE,
               rid: int = 1) -> PredictionRow:
    due = at + dt.timedelta(hours=hold_h)
    return PredictionRow(
        id=rid, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1, occ_symbol=occ, right=right,
        strike=400.0, expiry=dt.date(2026, 12, 4), dte=16, entry_price=1.3, bid=1.1, ask=1.3, mid=1.2,
        delta=0.3, gamma=0.01, theta=-0.5, vega=0.1, iv=0.5, spot=385.0, spot_source="t", signal=signal,
        confidence=0.5, hold_hours=hold_h, risk_allowed=risk_allowed, refusing_rule=refusing_rule,
        quantity=1, resolve_after=due, resolved=resolved, resolution=resolution if resolved else None,
        exit_at=due if resolved else None, exit_price=1.0 if resolved else None,
        exit_source="book" if resolved else None, pnl_dollars=pnl if resolved else None,
        pnl_pct=None, table=table)


def make_ledger(path: Path) -> Path:
    """A real-schema ledger with no rows, left in rollback-journal mode with no side files, so a
    read-only open creates nothing beside it."""
    conn = connect(path)
    migrate(conn)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.commit()
    conn.close()
    return path


def add_rejection(conn, *, at: dt.datetime, code: str, detail: str, contract_id: int | None = None) -> None:
    conn.execute("INSERT INTO rejection (as_of, rule_code, detail, contract_id, recorded_at) "
                 "VALUES (?, ?, ?, ?, ?)",
                 (at.astimezone(dt.UTC).isoformat(), code, detail, contract_id,
                  at.astimezone(dt.UTC).isoformat()))


def add_capability(conn, *, at: dt.datetime, level: str, reason: str = "test") -> None:
    conn.execute("INSERT INTO capability_event (at, level, reason) VALUES (?, ?, ?)",
                 (at.astimezone(dt.UTC).isoformat(), level, reason))


def add_macd_bar(conn, *, closes_at: dt.datetime, status: str, outcome: str = "none",
                 side: str | None = None) -> None:
    stamp = closes_at.astimezone(dt.UTC).isoformat()
    conn.execute("INSERT INTO macd_rsi_bar (day, bar_ts, closes_at, status, side, reason, outcome, "
                 "recorded_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (closes_at.astimezone(ET).date().isoformat(), stamp, stamp, status, side, "test",
                  outcome, stamp, stamp))


def random_walk(n: int = 240, *, seed: int = 7, start: float = 385.0, step: float = 0.0014) -> list[Bar]:
    """Minute bars from the open, volatile enough that every trigger kind appears."""
    rng = random.Random(seed)
    px = start
    out: list[Bar] = []
    for i in range(n):
        nxt = px * (1.0 + rng.gauss(0.0, step))
        out.append(Bar(OPEN + dt.timedelta(minutes=i), px, max(px, nxt), min(px, nxt), nxt))
        px = nxt
    return out


def bars_file(path: Path, bars: list[Bar], *, source: str = "webull", delay: float = 0.0,
              extra: list[dict] | None = None) -> Path:
    """A ``webull-<date>.jsonl`` the way the recorder writes it: a version line, then a final line that
    names the version's ``content_hash``."""
    lines: list[dict] = []
    for i, bar in enumerate(bars):
        digest = f"h{i:04d}"
        stamp = bar.ts.isoformat()
        lines.append({"kind": "version", "symbol": "TSLA", "interval": "1m", "source": source,
                      "delay_minutes": delay, "bar_ts": stamp, "o": bar.o, "h": bar.hi, "l": bar.lo,
                      "c": bar.c, "v": 1000.0, "content_hash": digest})
        lines.append({"kind": "final", "symbol": "TSLA", "interval": "1m", "source": source,
                      "delay_minutes": delay, "bar_ts": stamp, "content_hash": digest})
    lines.extend(extra or [])
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    return path


def quote(occ: str, *, right: str, strike: float, expiry: dt.date, bid: float | None, ask: float | None,
          delta: float | None, age: float | None, source: str = "webull_chain",
          key: str = "k1", at: dt.datetime | None = None) -> BookQuote:
    return BookQuote(
        occ_symbol=occ, snapshot_key=key, taken_at=at or dt.datetime(2026, 11, 18, 15, 0, tzinfo=dt.UTC),
        source=source, expiry=expiry, right=right, strike=strike, bid=bid, ask=ask, bid_size=None,
        ask_size=None, recorded_mid=None, delta=delta, quote_age_s=age)


def snapshot(quotes: list[BookQuote], *, key: str = "k1", source: str = "webull_chain",
             at: dt.datetime | None = None) -> BookSnapshot:
    return BookSnapshot(taken_at=at or dt.datetime(2026, 11, 18, 15, 0, tzinfo=dt.UTC), snapshot_key=key,
                        source=source, session_date=DAY, quotes={q.occ_symbol: q for q in quotes})


def seed(path: Path, fill) -> Path:
    """Open the ledger with the bot's own connection, let ``fill(conn)`` write rows, and leave it in
    rollback-journal mode with no side files."""
    conn = connect(path)
    fill(conn)
    conn.commit()
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.close()
    return path


def add_prediction(conn, *, at: dt.datetime, signal: str, refusing_rule: str | None = None,
                   risk_allowed: bool = False, right: str = "P", occ: str = "TSLA261218P00350000",
                   hold_h: float = 1.0, resolve: tuple[str, float] | None = None) -> None:
    """One prediction row written by the bot's own writer (long_term rows land in their own table)."""
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1, occ_symbol=occ, root="TSLA",
        right=right, strike=350.0, expiry=dt.date(2026, 12, 18), dte=30, entry_price=9.2, bid=9.0, ask=9.2,
        mid=9.1, delta=-0.3, gamma=0.01, theta=-0.1, vega=0.1, iv=0.5, spot=385.0, spot_source="t",
        signal=signal, confidence=0.5, hold_hours=hold_h, risk_allowed=risk_allowed,
        refusing_rule=refusing_rule, quantity=1, resolve_after=at + dt.timedelta(hours=hold_h))
    if resolve is not None:
        table = prediction_table_for(signal)
        row = conn.execute(f"SELECT id FROM {table} WHERE cycle_at = ? AND occ_symbol = ?",
                           (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
        resolve_prediction(conn, int(row["id"]), exit_at=at + dt.timedelta(hours=hold_h), exit_price=9.0,
                           exit_source="book", pnl_dollars=resolve[1], pnl_pct=None, resolution=resolve[0],
                           table=table)


def fixture_log(directory: Path) -> Path:
    """A small log file for ``scripts/eod_review.py --log``. A script test that omits ``--log`` reads the default,
    ``<repo>/logs/tbot.err.log``: from the live checkout that is the machine's real log, 238 MB scanned per call (review
    finding V9). Every call of ``main([...])`` in the review's tests passes this file instead."""
    path = directory / "fixture.err.log"
    path.write_text("2026-11-18 10:00:00 ET INFO    mirrored 4 local rows to Postgres\n", encoding="utf-8")
    return path
