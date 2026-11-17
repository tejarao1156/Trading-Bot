"""Fixtures shared by the rule loop's replay tests (LEARNING-LOOP T1.3-T1.5, 17 Nov 2026).

Small synthetic books and bar files, built in a temporary folder. Nothing here reads the live
store. A bar file is written with the bot's own recorder (``BarBook``), so the replay reads
exactly the shape the bot writes. An option-book file is written with the bot's own schema.
"""
from __future__ import annotations

import datetime as dt
import math
import random
from collections.abc import Iterable, Sequence
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.research.option_book_replay import BookQuote, BookSnapshot
from tbot.storage.bar_book import BarBook
from tbot.storage.option_book import DIR_NAME, SCHEMA

SESSIONS = [dt.date(2026, 11, 9), dt.date(2026, 11, 10), dt.date(2026, 11, 11),
            dt.date(2026, 11, 12), dt.date(2026, 11, 13), dt.date(2026, 11, 16)]
"""Six consecutive regular sessions (09:30-16:00 Eastern). Veterans Day trades."""

FINAL_LAG_S = 85.0
"""Seconds after a minute ends at which the recorded bar became final (the real lag is the
same order: the bar book confirms a minute a cycle after it closes)."""

SOURCE = "webull"


def minute_bars(day: dt.date, *, seed: int, start: float = 380.0, drift: float = 0.0,
                n: int = 390) -> list[Bar]:
    """``n`` one-minute bars of ``day`` from its open, a seeded random walk."""
    session = session_for(day)
    assert session is not None, f"{day} is not a session"
    rng = random.Random(seed)
    price = start
    out: list[Bar] = []
    for i in range(n):
        ts = (session.open + dt.timedelta(minutes=i)).astimezone(ET)
        step = rng.gauss(drift, 0.12)
        o = price
        c = max(1.0, o + step)
        hi = max(o, c) + abs(rng.gauss(0, 0.03))
        lo = min(o, c) - abs(rng.gauss(0, 0.03))
        out.append(Bar(ts=ts, open=round(o, 4), high=round(hi, 4), low=round(lo, 4),
                       close=round(c, 4), volume=float(1000 + rng.randrange(500))))
        price = c
    return out


def write_bars(data_dir: Path, bars_by_day: dict[dt.date, Sequence[Bar]], *,
               source: str = SOURCE, symbol: str = "TSLA", lag_s: float = FINAL_LAG_S) -> BarBook:
    """Record each bar as the bot does: a version, then a final line ``lag_s`` after its close."""
    book = BarBook(data_dir)
    for bars in bars_by_day.values():
        for bar in bars:
            seen = bar.ts + dt.timedelta(minutes=1, seconds=lag_s)
            book.record_versions(symbol=symbol, source=source, endpoint="api.webull.com",
                                 delay_minutes=0.0, bars=[bar], first_seen=seen, at=seen)
            book.record_final(symbol=symbol, source=source, endpoint="api.webull.com",
                              delay_minutes=0.0, bar=bar, final_at=seen, confirmed_by=seen)
    assert book.write_failures == 0, book.last_error
    return book


def occ(expiry: dt.date, right: str, strike: float, root: str = "TSLA") -> str:
    return f"{root}{expiry:%y%m%d}{right}{round(strike * 1000):08d}"


def book_quote(*, at: dt.datetime, expiry: dt.date, right: str = "C", strike: float = 390.0,
               bid: float | None = 4.0, ask: float | None = 4.1, delta: float | None = 0.40,
               iv: float | None = 0.50, iv_known: bool | None = True,
               open_interest: float | None = 2500.0, open_interest_known: bool | None = True,
               theta: float | None = -0.05, vega: float | None = 0.20,
               vega_known: bool | None = True, gamma: float | None = 0.01,
               spot: float | None = 380.0, source: str = "webull_chain",
               bid_size: float | None = 20.0, ask_size: float | None = 20.0,
               quote_age_s: float | None = 5.0, quoted_at: dt.datetime | None = None,
               publisher_stamped: bool | None = True, key: str | None = None,
               ingest_ts: dt.datetime | None = None,
               data_age_s: float | None = 3.0, age_is_measured: bool | None = True,
               assumed_delay_s: float | None = None) -> BookQuote:
    """One recorded row as the replay reads it."""
    mid = None if bid is None or ask is None or ask < bid else round((bid + ask) / 2.0, 6)
    return BookQuote(
        occ_symbol=occ(expiry, right, strike), snapshot_key=key or f"{source}@{at.isoformat()}",
        taken_at=at, source=source, expiry=expiry, right=right, strike=strike, bid=bid, ask=ask,
        bid_size=bid_size, ask_size=ask_size, recorded_mid=mid, theta=theta, delta=delta,
        greeks_source="vendor", spot=spot, underlying_realtime=True, data_age_s=data_age_s,
        age_is_measured=age_is_measured, assumed_delay_s=assumed_delay_s,
        quote_age_s=quote_age_s, field_sources=None,
        ingest_ts=ingest_ts or at + dt.timedelta(seconds=3), open_interest=open_interest,
        open_interest_known=open_interest_known, iv=iv, iv_known=iv_known, gamma=gamma,
        vega=vega, vega_known=vega_known,
        quoted_at=quoted_at if quoted_at is not None else at - dt.timedelta(seconds=5),
        publisher_stamped=publisher_stamped)


def book_snapshot(at: dt.datetime, quotes: Iterable[BookQuote], *,
                  source: str = "webull_chain") -> BookSnapshot:
    rows = {q.occ_symbol: q for q in quotes}
    return BookSnapshot(taken_at=at, snapshot_key=f"{source}@{at.isoformat()}", source=source,
                        session_date=at.astimezone(ET).date(), quotes=rows)


# ------------------------------------------------------------------ parquet option book
def _row(q: BookQuote, *, recorded_at: dt.datetime | None = None) -> dict:
    ingest = q.ingest_ts or q.taken_at
    return {
        "snapshot_key": q.snapshot_key, "occ_symbol": q.occ_symbol, "root": "TSLA",
        "right": q.right, "strike": q.strike, "expiry": q.expiry,
        "dte": (q.expiry - q.taken_at.astimezone(ET).date()).days,
        "bid": q.bid, "ask": q.ask, "bid_size": q.bid_size, "ask_size": q.ask_size,
        "mid": q.recorded_mid, "last": None, "last_trade_at": None, "volume": None,
        "volume_known": False, "open_interest": q.open_interest,
        "open_interest_known": q.open_interest_known, "iv": q.iv, "iv_known": q.iv_known,
        "delta": q.delta, "gamma": q.gamma, "theta": q.theta, "vega": q.vega,
        "vega_known": q.vega_known, "snapshot_ts": q.taken_at, "ingest_ts": ingest,
        "market_date": q.taken_at.astimezone(ET).date(), "source": q.source, "spot": q.spot,
        "underlying_last": q.spot, "underlying_realtime": q.underlying_realtime,
        "data_age_s": q.data_age_s, "age_is_measured": q.age_is_measured,
        "assumed_delay_s": q.assumed_delay_s, "publisher_stamped": q.publisher_stamped,
        "greeks_source": q.greeks_source, "greeks_solved_at": None, "solved_rate": None,
        "solved_rate_source": None, "quoted_at": q.quoted_at, "quote_age_s": q.quote_age_s,
        "field_sources": q.field_sources, "recorded_at": recorded_at or ingest,
    }


def write_option_book(root: Path, quotes: Iterable[BookQuote], *, name: str = "book-0001-aaaa",
                      recorded_at: dt.datetime | None = None) -> list[Path]:
    """Write ``quotes`` as parquet under ``root/option_book/date=<Eastern date>/``."""
    by_day: dict[dt.date, list[dict]] = {}
    for q in quotes:
        by_day.setdefault(q.taken_at.astimezone(ET).date(), []).append(
            _row(q, recorded_at=recorded_at))
    written: list[Path] = []
    for day, rows in by_day.items():
        directory = root / DIR_NAME / f"date={day.isoformat()}"
        directory.mkdir(parents=True, exist_ok=True)
        trimmed = [{f.name: r[f.name] for f in SCHEMA} for r in rows]
        path = directory / f"{name}.parquet"
        pq.write_table(pa.Table.from_pylist(trimmed, schema=SCHEMA), path)
        written.append(path)
    return written


def finite(x: float | None) -> bool:
    return x is not None and math.isfinite(x)
