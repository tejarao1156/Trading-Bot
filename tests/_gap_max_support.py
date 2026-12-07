"""Support for the gap-max practice-copy tests (7 Dec 2026). Nothing here imports the module under test at import time (each helper imports it when called),
so a test of a name that does not exist fails by itself and the file still collects. No network, no file outside ``tmp_path``, no read of the live data folder."""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tests import _evening_arms_support as S

D7 = dt.date(2026, 12, 7)
"""Mon 7 Dec 2026: a full session, the first day the practice copy counts."""
OPEN7 = dt.datetime(2026, 12, 7, 9, 30, tzinfo=ET)
CLOSE7 = dt.datetime(2026, 12, 7, 16, 0, tzinfo=ET)


def gm():
    import tbot.research.gap_max_shadow as module

    return module


def at(hhmm: str, day: dt.date = D7) -> dt.datetime:
    return S.at(hhmm, day)


def series(k: int, xs, *, lag_s: float = 40.0, rsis=None, atrs=None, closes=None, late: dict | None = None):
    """A ``HistSeries`` of explicit points: bar ``j`` ends at 09:30 + (j + 1) k minutes and is known ``lag_s`` later (``late[j]``: its own lag). ``None`` in ``xs`` is an unknown histogram."""
    m = gm()
    pts = []
    for j, h in enumerate(xs):
        end = OPEN7 + dt.timedelta(minutes=(j + 1) * k)
        known = end + dt.timedelta(seconds=(late or {}).get(j, lag_s))
        pts.append(m.SeriesPoint(j, end, known, h, None if rsis is None else rsis[j], None if atrs is None else atrs[j],
                                 100.0 + j if closes is None else closes[j]))
    return m.HistSeries.from_points(k, pts)


def lot(**kw):
    kw.setdefault("day", D7)
    kw.setdefault("opened", "10:20")
    kw.setdefault("closed", "15:41")
    return S.lot(**kw)


def flat_path(bid=8.00, start="10:21", end="15:45"):
    return S.minutes(start, end, lambda i: bid, day=D7)


def path_from(*segments):
    """``(start, end, bid)`` segments of one fresh reading a minute, joined (a later segment replaces an earlier one at the same minute)."""
    out: dict = {}
    for start, end, bid in segments:
        for p in S.minutes(start, end, lambda i, b=bid: b, day=D7):
            out[p.at] = p
    return tuple(out[k] for k in sorted(out))


# ---------------------------------------------------------------------------- real-shaped fixtures for the loaders (fix round 1, 7 Dec 2026)
def write_bars(data_dir, day: dt.date, *, minutes: int = 30, delay: float | None = 0.0, final: bool = True, base: float = 400.0,
               final_at: dt.datetime | None = None) -> None:
    """Write ``minutes`` one-minute bars of ``day`` into ``data_dir`` through the bar book's own writers, so the shape is the shape the bot writes.
    ``delay``: the vendor's delay in minutes (0.0 = real time); ``final``: also write the 'final' line; ``final_at``: the cycle clock of that line (default: one minute after the close)."""
    from tbot.data.bars import Bar
    from tbot.market_calendar import session_for
    from tbot.storage.bar_book import BarBook

    s = session_for(day)
    assert s is not None
    fa = final_at or (s.close + dt.timedelta(minutes=1))
    book = BarBook(data_dir)
    for k in range(min(minutes, s.minutes)):
        ts = s.open + dt.timedelta(minutes=k)
        px = base + 0.01 * k
        bar = Bar(ts=ts, open=px, high=px + 0.5, low=px - 0.5, close=px + 0.1, volume=1000.0)
        book.record_versions(symbol="TSLA", source="webull", endpoint="api.webull.com", delay_minutes=delay, bars=[bar], first_seen=fa, at=fa)
        if final:
            book.record_final(symbol="TSLA", source="webull", endpoint="api.webull.com", delay_minutes=delay, bar=bar, final_at=fa, confirmed_by=fa)


def ledger(tmp_path):
    """A migrated ledger with the real schema (``order_events``, ``fill``, the ``long_term_fills`` view, ...). The caller closes it."""
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _contract(conn, occ: str) -> int:
    conn.execute("INSERT OR IGNORE INTO option_contract (occ_symbol, underlying, expiry, strike, right, root_symbol, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?)",
                 (occ, "TSLA", "2026-12-18", 420.0, "C", "TSLA", "2026-12-07", "2026-12-07"))
    return conn.execute("SELECT contract_id FROM option_contract WHERE occ_symbol = ?", (occ,)).fetchone()[0]


def add_order(conn, order_id: str, meta: dict, *, venue: str = "webull", recorded_at: str = "2026-12-07T15:20:00+00:00") -> None:
    """One order as the ledger keeps it: an ``accepted`` event with no meta, then a ``filled`` event carrying the intent's meta."""
    import json

    conn.execute("INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
                 (order_id, 0, "accepted", json.dumps({"quantity": 1}), recorded_at, recorded_at, f"{order_id}:0", venue))
    conn.execute("INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
                 (order_id, 1, "filled", json.dumps({"quantity": 1, "meta": meta}), recorded_at, recorded_at, f"{order_id}:1", venue))


def add_fill(conn, order_id: str, *, qty: int = 1, price: float = 8.10, filled_at: str = "2026-12-07T15:20:05+00:00", venue: str = "webull", spread: float | None = 0.20,
             spread_estimated: int | None = 0, touch: float | None = 8.10, gap: float | None = 1.0, source: str | None = "webull_chain", limit: float | None = 8.15,
             occ: str = "TSLA261218C00420000") -> None:
    conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, venue, spread_at_fill, spread_estimated, limit_price, touch_price, "
                 "touch_gap_s, touch_source, touch_asof) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (order_id, _contract(conn, occ), qty, price, 0.65, filled_at, f"fill:{order_id}:{filled_at}", venue, spread, spread_estimated, limit, touch, gap, source, filled_at))
