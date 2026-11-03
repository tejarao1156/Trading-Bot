"""Synthetic data in the exact formats the strategy-space backtest reads. Support for
``tests/test_strategy_space_backtest.py``; not a test file.

The formats are the ones measured on the operator's disk on 3 Nov 2026 and written into the build brief:

* the underlying tape: a Databento ``ohlcv-1m`` CSV (named ``.bin``) with the header
  ``ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume``, ``ts_event`` in
  nanoseconds UTC at the bar START, prices as integers times 1e-9, extended hours included, four
  sentinel rows at 9223372036854775807, a renumbered ``instrument_id`` every day, and NOT split
  adjusted;
* the daily file: ``{"status": 200, "data": [{"t", "o", "h", "l", "c", "a", "v", "ch"}, ...]}``
  NEWEST FIRST and split adjusted;
* the recorded option book: parquet under ``parquet/option_book/date=YYYY-MM-DD/``, written with the
  repository's own ``SCHEMA`` so a column the reader needs cannot be forgotten here;
* the Webull one-minute bars, written by the repository's own ``BarBook`` writer.

Nothing here reads the operator's disk. Every writer takes the directory it writes to.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from tbot.data.bars import Bar as BotBar
from tbot.market_calendar import ET, session_for
from tbot.storage.bar_book import BarBook
from tbot.storage.option_book import DIR_NAME, SCHEMA

TAPE_HEADER = "ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume"
SENTINEL = 9223372036854775807
WEBULL_CHAIN = "webull_chain"
MINUTE = dt.timedelta(minutes=1)

# Ordinary trading days of Q4 2026 and Q1 2027 used as fixtures. 2026-11-26 is Thanksgiving, 2026-11-27 is
# a 13:00 early close, and 2026-12-24 is the other 13:00 early close.
EARLY_CLOSE_DAY = dt.date(2026, 11, 27)
EARLY_CLOSE_DAY_2 = dt.date(2026, 12, 24)


def et(day: dt.date, hour: int = 0, minute: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)


def ns_of(ts: dt.datetime) -> int:
    assert ts.tzinfo is not None
    delta = ts.astimezone(dt.UTC) - dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
    return (delta.days * 86400 + delta.seconds) * 1_000_000_000 + delta.microseconds * 1000


def trading_days(start: dt.date, count: int) -> list[dt.date]:
    """``count`` exchange-calendar sessions from ``start`` (inclusive), oldest first."""
    out: list[dt.date] = []
    day = start
    while len(out) < count:
        if session_for(day) is not None:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def regular_starts(day: dt.date) -> list[dt.datetime]:
    """Every one-minute bar start of the regular session on ``day`` (calendar-driven)."""
    session = session_for(day)
    assert session is not None, f"{day} is not a session"
    out: list[dt.datetime] = []
    at = session.open
    while at < session.close:
        out.append(at)
        at += MINUTE
    return out


# ------------------------------------------------------------------ the Databento tape
def session_rows(day: dt.date, price_at: Callable[[int], float], *, extended: bool = True,
                 skip: Sequence[int] = (), scale: float = 1.0, instrument_id: int = 0,
                 extended_price: float | None = None) -> list[tuple]:
    """CSV rows ``(ts_ns, instrument_id, o, h, l, c, volume)`` for one session.

    Regular minute ``k`` opens at ``price_at(k)`` and closes at ``price_at(k + 1)``, so the open of a
    bar is exactly the close of the one before it and a test can say what a fill at "the open of
    minute k" must be. ``scale`` multiplies every price (a raw, unadjusted tape is the adjusted one
    times the split ratio). ``extended`` adds pre- and post-market bars at a price nowhere near the
    regular one, so a session filter that leaks shows up as a wild number.
    """
    rows: list[tuple] = []
    starts = regular_starts(day)
    for k, start in enumerate(starts):
        if k in skip:
            continue
        a, b = price_at(k) * scale, price_at(k + 1) * scale
        hi = max(a, b) * 1.0002
        lo = min(a, b) * 0.9998
        rows.append((ns_of(start), instrument_id, a, hi, lo, b, 1000.0))
    if extended:
        wild = (extended_price if extended_price is not None else price_at(0) * 3.0) * scale
        for hour, minute in ((4, 0), (4, 30), (9, 29), (16, 0), (16, 1), (19, 59)):
            rows.append((ns_of(et(day, hour, minute)), instrument_id, wild, wild, wild, wild, 10.0))
    return rows


def write_tape(path: Path, rows: Sequence[tuple], *, sentinels: int = 0,
               header: str = TAPE_HEADER) -> Path:
    """Write a Databento-shaped CSV. Prices are integers times 1e-9, as measured."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [header]
    for ts_ns, iid, o, h, lo, c, vol in sorted(rows, key=lambda r: r[0]):
        scaled = [round(x * 1e9) for x in (o, h, lo, c)]
        lines.append(f"{ts_ns},33,2,{iid},{scaled[0]},{scaled[1]},{scaled[2]},{scaled[3]},{int(vol)}")
    first_ts = rows[0][0] if rows else 0
    for i in range(sentinels):
        lines.append(f"{first_ts + (i + 1) * 7_000_000_000},33,2,99,{SENTINEL},{SENTINEL},"
                     f"{SENTINEL},{SENTINEL},0")
    path.write_text("\n".join(lines) + "\n")
    return path


def tape_dir(data_dir: Path) -> Path:
    return data_dir / "databento_cache"


def write_decoy_files(data_dir: Path) -> None:
    """The other files in ``databento_cache``: OPRA definitions and quotes, with other headers."""
    d = tape_dir(data_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "timeseries.get_range.00000000decoy-quotes.bin").write_text(
        "ts_recv,ts_event,rtype,publisher_id,instrument_id,action,side,price,size,bid_px_00,ask_px_00\n"
        "1,1,1,2,5,A,B,99999999999,1,1,2\n")
    (d / "timeseries.get_range.00000000decoy-binary.bin").write_bytes(
        b"\x00\x01\x02DBN\xff\xfe" + bytes(range(256)))


def write_daily_file(data_dir: Path, closes: Mapping[dt.date, float],
                     capture: str = "20260925T000740Z") -> Path:
    """The split-adjusted daily file, NEWEST FIRST, one flat bar per session."""
    path = data_dir / "replay_captures" / capture / "history_daily.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = [{"t": d.isoformat(), "o": c, "h": c * 1.01, "l": c * 0.99, "c": c, "a": c,
             "v": 1_000_000, "ch": 0.0}
            for d, c in sorted(closes.items(), reverse=True)]
    path.write_text(json.dumps({"status": 200, "data": data}))
    return path


def walk(n: int, start: float = 100.0, step: float = 0.02) -> Callable[[int], float]:
    """A gentle, deterministic up-drift with a small wiggle: RSI stays high, nothing crosses 35."""
    def price_at(k: int) -> float:
        return start + step * k + 0.05 * ((k * 7) % 5 - 2)
    return price_at


def flat(price: float) -> Callable[[int], float]:
    return lambda k: price


def ramp(start: float, per_minute: float) -> Callable[[int], float]:
    return lambda k: start + per_minute * k


# ------------------------------------------------------------------ the recorded option book
def book_contract(*, right: str, strike: float, expiry: dt.date, bid: float, ask: float,
                  delta: float, theta: float | None = -0.05, open_interest: float = 5000.0,
                  bid_size: float | None = 50.0, ask_size: float | None = 50.0,
                  iv: float = 0.6, quote_age_s: float | None = 2.0, root: str = "TSLA") -> dict:
    return {"right": right, "strike": strike, "expiry": expiry, "bid": bid, "ask": ask,
            "delta": delta, "theta": theta, "open_interest": open_interest,
            "bid_size": bid_size, "ask_size": ask_size, "iv": iv, "quote_age_s": quote_age_s,
            "root": root}


def occ_of(c: Mapping, root: str = "TSLA") -> str:
    return f"{root}{c['expiry']:%y%m%d}{c['right']}{round(c['strike'] * 1000):08d}"


def snapshot_rows(day: dt.date, at: dt.datetime, contracts: Sequence[Mapping], *, spot: float,
                  source: str = WEBULL_CHAIN, age_s: float = 3.0,
                  recorded_at: dt.datetime | None = None) -> list[dict]:
    """The parquet rows of one snapshot. ``at`` is when the quotes were true (``snapshot_ts``)."""
    snap_ts = at.astimezone(dt.UTC)
    ingest = snap_ts + dt.timedelta(seconds=age_s)
    key = f"{source}@{snap_ts.isoformat()}"
    recorded = recorded_at or ingest
    rows: list[dict] = []
    for c in contracts:
        bid, ask = c["bid"], c["ask"]
        two_sided = bid is not None and ask is not None and bid > 0 and ask >= bid
        rows.append({
            "snapshot_key": key, "occ_symbol": occ_of(c, c.get("root", "TSLA")),
            "root": c.get("root", "TSLA"), "right": c["right"], "strike": float(c["strike"]),
            "expiry": c["expiry"], "dte": (c["expiry"] - day).days,
            "bid": bid, "ask": ask, "bid_size": c.get("bid_size"), "ask_size": c.get("ask_size"),
            "mid": (bid + ask) / 2.0 if two_sided else None, "last": None, "last_trade_at": None,
            "volume": 100.0, "volume_known": True, "open_interest": c.get("open_interest"),
            "open_interest_known": c.get("open_interest") is not None,
            "iv": c.get("iv"), "iv_known": c.get("iv") is not None, "delta": c.get("delta"),
            "gamma": 0.01, "theta": c.get("theta"), "vega": 0.1, "vega_known": True,
            "snapshot_ts": snap_ts, "ingest_ts": ingest, "market_date": day, "source": source,
            "spot": spot, "underlying_last": spot, "underlying_realtime": True,
            "data_age_s": age_s, "age_is_measured": True, "assumed_delay_s": None,
            "publisher_stamped": True, "greeks_source": "vendor", "greeks_solved_at": None,
            "solved_rate": None, "solved_rate_source": None, "quoted_at": snap_ts,
            "quote_age_s": c.get("quote_age_s"), "field_sources": None, "recorded_at": recorded,
        })
    return rows


def write_book(data_dir: Path, day: dt.date, rows: Sequence[dict], *, name: str | None = None) -> Path:
    """One compacted-style file of ``rows`` under the day's partition, with the repository's schema."""
    directory = data_dir / "parquet" / DIR_NAME / f"date={day.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(json.dumps(sorted({r["snapshot_key"] for r in rows})).encode()).hexdigest()[:16]
    path = directory / (name or f"book-{len({r['snapshot_key'] for r in rows}):04d}-{digest}.parquet")
    names = [f.name for f in SCHEMA]
    columns = {n: [r.get(n) for r in rows] for n in names}
    pq.write_table(pa.table(columns, schema=SCHEMA), path)
    return path


def webull_minutes(day: dt.date, price_at: Callable[[int], float], *,
                   skip: Sequence[int] = ()) -> list[BotBar]:
    out: list[BotBar] = []
    for k, start in enumerate(regular_starts(day)):
        if k in skip:
            continue
        a, b = price_at(k), price_at(k + 1)
        out.append(BotBar(ts=start.astimezone(ET), open=a, high=max(a, b) * 1.0002,
                          low=min(a, b) * 0.9998, close=b, volume=1000.0))
    return out


def write_webull_bars(data_dir: Path, bars: Sequence[BotBar], *, symbol: str = "TSLA") -> None:
    """Webull one-minute bars through the repository's own writer, so the reader's format is real."""
    book = BarBook(data_dir)
    by_day: dict[dt.date, list[BotBar]] = {}
    for bar in bars:
        by_day.setdefault(bar.ts.astimezone(ET).date(), []).append(bar)
    for day, day_bars in by_day.items():
        close = session_for(day).close
        served = close + dt.timedelta(minutes=5)
        written = book.record_versions(symbol=symbol, source="webull", endpoint="fixture",
                                       delay_minutes=0.0, bars=day_bars, first_seen=served, at=served)
        assert written == len(day_bars), f"{written} of {len(day_bars)} bars written"
        for bar in day_bars:
            book.record_final(symbol=symbol, source="webull", endpoint="fixture",
                              delay_minutes=0.0, bar=bar, final_at=served, confirmed_by=served)
