"""Shared by the host-clock alarm tests (HOST-CLOCK-ALARM, 25 Nov 2026): the real fills of 23 and 24 Nov as a fixture, a small
ledger with just the two tables the alarm reads, and a logger capture.

The fixture is read from ``tests/fixtures/host_clock_fills_2026_11_23_24.json``: the 20 fills whose order carries a ``timing``
object, taken on 25 Nov 2026 from a COPY of the live ledger (order ids replaced). Nothing here touches the real ledger.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "host_clock_fills_2026_11_23_24.json").read_text())
DAY_23 = [f for f in FIXTURE["fills"] if f["filled_at"].startswith("2026-11-23")]
DAY_24 = [f for f in FIXTURE["fills"] if f["filled_at"].startswith("2026-11-24")]
LOGGER = "tbot.ops.clock_lead"

SCHEMA = """
CREATE TABLE fill (
    fill_id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL, qty INTEGER NOT NULL DEFAULT 1,
    filled_at TEXT NOT NULL, venue TEXT);
CREATE TABLE order_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL, seq INTEGER NOT NULL DEFAULT 0,
    event_type TEXT NOT NULL DEFAULT 'filled', payload_json TEXT, occurred_at TEXT NOT NULL DEFAULT '',
    UNIQUE (order_id, seq));
"""


def new_ledger() -> sqlite3.Connection:
    """An in-memory ledger holding only ``fill`` and ``order_events`` (the two tables the alarm reads), shareable across
    threads like the bot's own connection."""
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def add_fill(conn: sqlite3.Connection, row: dict, *, payload: object = "default", filled_at: str | None = None,
             fill_id: int | None = None, order_id: str | None = None, with_event: bool = True) -> int:
    """Write one fixture fill: the ``fill`` row, and the order's event with its ``timing`` object (the writer's own shape:
    ``payload_json`` -> ``timing`` -> ``sent_at`` / ``terminal_at`` / ``rested_s`` / ``venue_status``). ``payload`` replaces the
    whole payload text (a string is written as it is, anything else through ``json.dumps``)."""
    oid = order_id or row["order_id"]
    conn.execute("INSERT INTO fill (fill_id, order_id, qty, filled_at, venue) VALUES (?,?,?,?,?)",
                 (fill_id if fill_id is not None else row["fill_id"], oid, 1 if row.get("side", "buy") == "buy" else -1,
                  filled_at or row["filled_at"], "webull"))
    if with_event:
        if payload == "default":
            payload = {"quantity": 1, "meta": {}, "timing": {
                "sent_at": row["sent_at"], "terminal_at": row.get("terminal_at"), "venue_status": "filled",
                **({"rested_s": row["rested_s"]} if row.get("rested_s") is not None else {})}}
        text = payload if isinstance(payload, str) or payload is None else json.dumps(payload)
        conn.execute("INSERT OR IGNORE INTO order_events (order_id, seq, payload_json, occurred_at) VALUES (?,?,?,?)",
                     (oid, 0, text, row.get("cycle_at", "")))
    conn.commit()
    return int(conn.execute("SELECT max(fill_id) FROM fill").fetchone()[0])


def at_of(row: dict, *, after_s: float = 60.0) -> dt.datetime:
    """The cycle that follows a fill: its vendor stamp plus ``after_s`` seconds (an aware UTC time)."""
    return dt.datetime.fromisoformat(row["filled_at"]) + dt.timedelta(seconds=after_s)


class Capture(logging.Handler):
    """Every record the alarm's own logger writes."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def at_least(self, level: int) -> list[logging.LogRecord]:
        return [r for r in self.records if r.levelno >= level]

    def texts(self, level: int = logging.INFO) -> list[str]:
        return [r.getMessage() for r in self.at_least(level)]


def on_day(rows: list[dict], day: str = "2026-11-24") -> list[dict]:
    """The fixture rows moved to ``day`` by whole days (the same wall times), so that one watch reads them as one Eastern day."""
    target = dt.date.fromisoformat(day)
    out = []
    for row in rows:
        delta = dt.timedelta(days=(target - dt.datetime.fromisoformat(row["filled_at"]).date()).days)
        moved = {key: (dt.datetime.fromisoformat(row[key]) + delta).isoformat()
                 for key in ("filled_at", "sent_at", "cycle_at", "terminal_at") if row.get(key)}
        out.append(dict(row, **moved))
    return out


def renumbered(rows: list[dict], start: int = 7000) -> list[dict]:
    """The rows with fill ids that ascend in this order (the watch reads past a cursor on ``fill_id``)."""
    return [dict(row, fill_id=start + i) for i, row in enumerate(rows)]


FAST_THEN_FIXED = renumbered(on_day(DAY_23[:4]) + DAY_24[5:])
"""One day in which the offset changed: the four real fills of 23 Nov's morning (a clock 5.7 to 6.8 s ahead, 09:38 to 10:11 ET), then the
real fills of 24 Nov from 11:37 ET (automatic time on, a clock within a quarter second): the operator fixed the clock in between."""

RIGHT_THEN_FAST = renumbered(DAY_24[:4] + on_day(DAY_23[4:]))
"""The other way: four real right-clock fills (09:34 to 10:28 ET), then four real fills of a clock that is 5.4 to 7.1 s ahead (12:49 to
15:40 ET): the clock went wrong in the middle of the day."""


def rows_today(day: str = "2026-11-20", n: int = 2, lead: float = 6.0):
    """Fills stamped on the day of the Rig's cycle clock (``AT``: 20 Nov, 10:00 ET), a host about ``lead`` s ahead."""
    out = []
    for i in range(n):
        filled = dt.datetime.fromisoformat(f"{day}T14:00:00.000+00:00") + dt.timedelta(minutes=7 * i)
        out.append({"fill_id": 9000 + i, "order_id": f"today-{i}", "side": "buy", "filled_at": filled.isoformat(),
                    "sent_at": (filled + dt.timedelta(seconds=lead)).isoformat(), "terminal_at": None, "rested_s": 1.0,
                    "cycle_at": filled.isoformat()})
    return out
