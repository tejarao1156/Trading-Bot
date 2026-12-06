"""Shared builders for the FLIP-A tests (``test_flip_shadow.py``, ``test_replay_flip_shadow.py``).

One description of a session, a list of :class:`Snap` (when the option book was held, and the
quote of each contract) plus a one-minute price path, is turned into either the pure objects
the module reads (:class:`World`) or the files the script reads (:func:`write_book`,
:func:`write_bars`), so the pure tests and the script tests agree about what was recorded.

The standard scenario (:func:`up_then_giveback`) is hand-computed, so a test can assert an exact
dollar figure instead of "something positive":

* open 100.00. The 09:40 bar closes 101.20, +1.2% from the open: the first leg, an up leg, signalled
  at that bar's close, 09:41:00.
* the stock runs to 102.00 (the 09:50 bar) and the half give-back is a close of 101.00 or lower
  (``102.00 - 0.5 * (102.00 - 100.00)``). The 10:05 bar closes 100.90: signalled at 10:06:00.
* a snapshot is held every minute at :05 seconds. The call is picked on the 09:40:05 snapshot and
  filled on the 09:41:05 one (S0) or the 09:42:05 one (S1). F-FOLLOW sells it on the give-back,
  10:06:05 (S0) or 10:07:05 (S1). The put is picked on the 10:05:05 snapshot and filled on the
  10:06:05 one, and F-OPP sells it 60 minutes later, 11:06:05 (S0) or 11:07:05 (S1).

Nothing here uses the network, a broker, a model or the live ledger.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from tbot.market_calendar import ET
from tbot.research import cost_alternatives as ca
from tbot.shadow_learning.research import entry_arms as ea
from tbot.storage.option_book import DIR_NAME, SCHEMA

UTC = dt.UTC
DAY = dt.date(2026, 10, 6)                 # a Tuesday, EDT: 09:30 ET is 13:30 UTC
EXPIRY = DAY + dt.timedelta(days=3)        # Fri 9 Oct: three days out, never a zero-day contract
SOURCE = "webull_chain"
OPEN_PX = 100.0
NOW = dt.datetime(2026, 10, 6, 21, 34, tzinfo=ET)   # 21:34 ET: the UTC date is already the 7th


def at(hh: int, mm: int, ss: int = 0, *, day: dt.date = DAY) -> dt.datetime:
    """An Eastern wall-clock time as the aware UTC instant a row is stamped with."""
    return dt.datetime.combine(day, dt.time(hh, mm, ss), tzinfo=ET).astimezone(UTC)


def occ(right: str, strike: float, expiry: dt.date = EXPIRY) -> str:
    return f"TSLA{expiry:%y%m%d}{right}{round(strike * 1000):08d}"


CALL = occ("C", 380)
PUT = occ("P", 340)


@dataclasses.dataclass
class Q:
    """One contract's quote on one snapshot."""

    bid: float | None
    ask: float | None
    delta: float = 0.30
    expiry: dt.date = EXPIRY
    oi: float | None = 500.0
    theta: float | None = -0.20
    age: float | None = 5.0
    root: str = "TSLA"


@dataclasses.dataclass
class Snap:
    """One recorded snapshot: when it was held and every contract it quoted."""

    ingest: dt.datetime
    quotes: dict[str, Q]
    und: float | None = OPEN_PX
    source: str = SOURCE
    lag_s: float = 5.0
    mixed_source: str | None = None
    """Parquet only: one extra row of THIS source under the same ``snapshot_key``."""

    @property
    def key(self) -> str:
        return f"{self.source}@{self.ingest.isoformat()}"

    @property
    def taken(self) -> dt.datetime:
        return self.ingest - dt.timedelta(seconds=self.lag_s)


Model = dict[tuple[int, int], tuple[float | None, float | None]]


def _quote_at(t: dt.datetime, model: Model, base: tuple[float | None, float | None],
              day: dt.date) -> tuple[float | None, float | None]:
    local = t.astimezone(ET)
    return model.get((local.hour, local.minute), base)


def minutes(first: tuple[int, int], last: tuple[int, int], *, day: dt.date = DAY,
            call: Model | None = None, put: Model | None = None,
            call_base: tuple[float | None, float | None] = (1.00, 1.04),
            put_base: tuple[float | None, float | None] = (0.86, 0.90),
            extra: Callable[[dt.datetime], dict[str, Q]] | None = None,
            und: float | None = OPEN_PX, second: int = 5, **kw) -> list[Snap]:
    """One snapshot a minute from ``first`` to ``last`` inclusive, at ``:05`` seconds.

    ``call`` and ``put`` map ``(hour, minute)`` to a ``(bid, ask)`` for that minute's snapshot;
    every other minute uses the base quote.
    """
    out: list[Snap] = []
    t = at(first[0], first[1], second, day=day)
    end = at(last[0], last[1], second, day=day)
    while t <= end:
        cb, ca_ = _quote_at(t, call or {}, call_base, day)
        pb, pa_ = _quote_at(t, put or {}, put_base, day)
        expiry = day + dt.timedelta(days=3)
        quotes = {occ("C", 380, expiry): Q(cb, ca_, 0.30, expiry),
                  occ("P", 340, expiry): Q(pb, pa_, -0.30, expiry)}
        if extra is not None:
            quotes.update(extra(t))
        out.append(Snap(t, quotes, und=und, **kw))
        t += dt.timedelta(minutes=1)
    return out


# The hand-computed quotes of the standard scenario.
CALL_MODEL: Model = {
    (9, 41): (1.02, 1.06),        # S0 entry fill
    (9, 42): (1.05, 1.09),        # S1 entry fill
    (10, 6): (1.60, 1.64),        # S0 exit fill (the give-back)
    (10, 7): (1.50, 1.54),        # S1 exit fill
}
PUT_MODEL: Model = {
    (10, 6): (0.86, 0.90),        # S0 entry fill: ask 0.90
    (10, 7): (0.89, 0.93),        # S1 entry fill: ask 0.93
    (11, 6): (1.10, 1.14),        # S0 exit fill, 60 minutes after the fill
    (11, 7): (1.05, 1.09),        # S1 exit fill
}


def standard_snaps(day: dt.date = DAY, *, last: tuple[int, int] = (15, 59), **kw) -> list[Snap]:
    """A fully recorded session, 09:30 to ``last``, with the standard scenario's quotes."""
    kw.setdefault("call", CALL_MODEL)
    kw.setdefault("put", PUT_MODEL)
    return minutes((9, 30), last, day=day, **kw)


# ----------------------------------------------------------------------- the tape
def path(day: dt.date, points: list[tuple[int, int, float]],
         *, until: tuple[int, int] = (13, 0)) -> dict[dt.datetime, float]:
    """Minute closes from 09:30 to ``until``, each price held until the next point.

    ``points`` are ``(hour, minute, close)`` sorted by time; the first should be 09:30. The
    key is the bar's own stamp (the start of its minute), Eastern.
    """
    out: dict[dt.datetime, float] = {}
    t = dt.datetime.combine(day, dt.time(9, 30), tzinfo=ET)
    end = dt.datetime.combine(day, dt.time(*until), tzinfo=ET)
    price = points[0][2]
    pending = list(points)
    while t <= end:
        while pending and (t.hour, t.minute) >= (pending[0][0], pending[0][1]):
            price = pending.pop(0)[2]
        out[t] = price
        t += dt.timedelta(minutes=1)
    return out


STANDARD_PATH = [(9, 30, 100.0), (9, 31, 100.2), (9, 40, 101.2), (9, 41, 101.5), (9, 50, 102.0),
                 (9, 51, 101.6), (10, 5, 100.9), (10, 6, 100.5)]


def standard_path(day: dt.date = DAY, **kw) -> dict[dt.datetime, float]:
    return path(day, STANDARD_PATH, **kw)


def bar_records(closes: dict[dt.datetime, float], *, open_px: float = OPEN_PX,
                served: str = "live", day: dt.date | None = None,
                skip: set[tuple[int, int]] = frozenset(),
                no_final: set[tuple[int, int]] = frozenset(),
                late: set[tuple[int, int]] = frozenset(),
                final: bool = True, source: str = "webull") -> list[dict]:
    """The bars book lines (a ``version`` and a ``final`` per minute) for a price path.

    ``served='live'``: the bar was final two seconds after its minute ended, so a snapshot held
    five seconds after the close already had it. ``served='after'``: it was only recorded at
    20:00 that night (what the pre-registration week's files look like). ``late`` serves only the
    bars stamped at those ``(hour, minute)`` after the fact and the rest live, so a test can tell
    which bar an arm leaned on.
    """
    out: list[dict] = []
    prev = open_px
    for ts in sorted(closes):
        c = closes[ts]
        local = ts.astimezone(ET)
        if (local.hour, local.minute) in skip:
            prev = c
            continue
        o = open_px if len(out) == 0 and (local.hour, local.minute) == (9, 30) else prev
        closed = ts + dt.timedelta(seconds=60)
        is_live = served == "live" and (local.hour, local.minute) not in late
        seen = closed + dt.timedelta(seconds=2) if is_live else dt.datetime.combine(
            local.date(), dt.time(20, 0), tzinfo=ET)
        content = hashlib.sha1(f"{ts.isoformat()}|{c}".encode()).hexdigest()[:12]
        common = {"symbol": "TSLA", "interval": "1m", "source": source,
                  "endpoint": "api.webull.com", "delay_minutes": 0.0,
                  "bar_ts": ts.isoformat()}
        out.append({"kind": "version", **common, "o": o, "h": max(o, c) + 0.05,
                    "l": min(o, c) - 0.05, "c": c, "v": 1000.0, "content_hash": content,
                    "first_seen": seen.isoformat()})
        if final and (local.hour, local.minute) not in no_final:
            out.append({"kind": "final", **common, "content_hash": content,
                        "final_at": seen.isoformat(), "confirmed_by": seen.isoformat()})
        prev = c
    return out


def write_bars(data_dir: Path, day: dt.date, records: list[dict], *,
               source: str = "webull") -> Path:
    directory = data_dir / "bars"
    directory.mkdir(parents=True, exist_ok=True)
    file = directory / f"{source}-{day.isoformat()}.jsonl"
    file.write_text("\n".join(json.dumps(r) for r in records) + ("\n" if records else ""))
    return file


# --------------------------------------------------------------- pure objects
def leg_of(s: Snap, symbol: str) -> ca.Leg:
    q = s.quotes[symbol]
    right = symbol[-9:-8]
    return ca.Leg(
        occ_symbol=symbol, root=q.root, right=right, strike=float(symbol[-8:]) / 1000.0,
        expiry=q.expiry, source=s.source, snapshot_key=s.key, taken_at=s.taken,
        ingest_ts=s.ingest, bid=q.bid, ask=q.ask, bid_size=10.0, ask_size=10.0, delta=q.delta,
        theta=q.theta, vega=0.10, iv=0.45, gamma=0.01, open_interest=q.oi, underlying_last=s.und,
        quote_age_s=q.age)


class World:
    """A session described by its snapshots, as the pure functions read it."""

    def __init__(self, snaps: list[Snap]) -> None:
        web = [s for s in snaps if s.source == SOURCE]
        self.snaps = web
        self.legs = {s.key: [leg_of(s, o) for o in s.quotes] for s in web}
        self.timeline = ea.Timeline(ea.SnapMeta(s.key, s.taken, s.ingest, s.und) for s in web)
        by_occ: dict[str, list[ca.Leg]] = {}
        for s in web:
            for leg in self.legs[s.key]:
                by_occ.setdefault(leg.occ_symbol, []).append(leg)
        self.series = {o: ca.LegSeries(v) for o, v in by_occ.items()}
        self.loaded: list[set[str]] = []

    def chain_at(self, meta: ea.SnapMeta) -> ca.ChainView | None:
        legs = self.legs.get(meta.key)
        return ca.chain_view(legs) if legs else None

    def load_series(self, symbols: set[str]) -> dict[str, ca.LegSeries]:
        self.loaded.append(set(symbols))
        return {o: v for o, v in self.series.items() if o in symbols}


def evaluate(fs, world: World, records: list[dict], *, day: dt.date = DAY,
             now: dt.datetime = NOW, **kw) -> dict:
    """One session through the module's public entry point."""
    return fs.evaluate_session(day, bars_records=records, timeline=world.timeline,
                               chain_at=world.chain_at, load_series=world.load_series,
                               now=now, **kw)


def standard_session(fs, *, day: dt.date = DAY, served: str = "live", **kw):
    """The hand-computed up-then-give-back session, evaluated."""
    world = World(standard_snaps(day))
    records = bar_records(standard_path(day), served=served, day=day)
    return world, records, evaluate(fs, world, records, day=day, **kw)


# ------------------------------------------------------------------ parquet
def _row(s: Snap, symbol: str, *, day: dt.date, source: str | None = None) -> dict:
    q = s.quotes[symbol]
    right = symbol[-9:-8]
    mid = None if q.bid is None or q.ask is None else (q.bid + q.ask) / 2.0
    return {
        "snapshot_key": s.key, "occ_symbol": symbol, "root": q.root, "right": right,
        "strike": float(symbol[-8:]) / 1000.0, "expiry": q.expiry,
        "dte": (q.expiry - day).days, "bid": q.bid, "ask": q.ask, "bid_size": 10.0,
        "ask_size": 10.0, "mid": mid, "last": None, "last_trade_at": None, "volume": 100.0,
        "volume_known": True, "open_interest": q.oi, "open_interest_known": q.oi is not None,
        "iv": 0.45, "iv_known": True, "delta": q.delta, "gamma": 0.01,
        "theta": q.theta, "vega": 0.10, "vega_known": True, "snapshot_ts": s.taken,
        "ingest_ts": s.ingest, "market_date": day, "source": source or s.source, "spot": s.und,
        "underlying_last": s.und, "underlying_realtime": True, "data_age_s": s.lag_s,
        "age_is_measured": True, "assumed_delay_s": None, "publisher_stamped": True,
        "greeks_source": "vendor", "greeks_solved_at": None, "solved_rate": None,
        "solved_rate_source": None, "quoted_at": None, "quote_age_s": q.age,
        "field_sources": None, "recorded_at": s.ingest,
        "fetched_at": None, "carried": None,
        "session_phase": None, "book_scope": None,
        "delta_known": None, "gamma_known": None, "theta_known": None,
    }


def write_book(root: Path, snaps: list[Snap], *, day: dt.date = DAY) -> Path:
    rows = [_row(s, o, day=day) for s in snaps for o in s.quotes]
    extra_symbol = occ("C", 390)
    rows += [_row(dataclasses.replace(s, quotes={extra_symbol: Q(1.0, 1.04)}), extra_symbol,
                  day=day, source=s.mixed_source)
             for s in snaps if s.mixed_source is not None]
    directory = root / DIR_NAME / f"date={day.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(
        [{f.name: r[f.name] for f in SCHEMA} for r in rows], schema=SCHEMA),
        directory / "book-0001-test.parquet")
    return root


def trading_days(n: int, start: dt.date = dt.date(2026, 10, 5)) -> list[dt.date]:
    """The first ``n`` exchange-calendar sessions from ``start``."""
    from tbot.market_calendar import is_trading_day
    out, d = [], start
    while len(out) < n:
        if is_trading_day(d):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


# ------------------------------------------------------- synthetic stored sessions
def scored(net_s1: float, net_s0: float | None = None, provenance: str = "as_seen_live") -> dict:
    return {"outcome": "scored", "reason": None, "net_s1_usd": net_s1,
            "net_s0_usd": net_s1 if net_s0 is None else net_s0, "bars_provenance": provenance}


def stored_record(follow: dict | None, opp: dict | None, *, tier: str = "registered",
                  excluded: str | None = None, triggered: bool = True) -> dict:
    """A session record as the file holds it, without a book behind it."""
    none = {"outcome": "none", "reason": "no_first_leg", "detail": None}
    grades = {} if excluded else {"F-FOLLOW": follow or none, "F-OPP": opp or none}
    return {"tier": tier, "excluded_reason": excluded, "excluded_detail": None,
            "decision": {"written_at": "2026-10-07T01:34:00+00:00", "late_write": False,
                         "first_leg": {"direction": "up"} if triggered and not excluded else None},
            "grades": grades}


def synthetic_doc(fs, follow: list[float | None], opp: list[float | None] | None = None, *,
                  provenance: str = "as_seen_live", start: dt.date = dt.date(2026, 10, 5)) -> dict:
    """A document with one registered session per entry, on consecutive exchange-calendar days."""
    opp = follow if opp is None else opp
    doc = fs.new_document(NOW)
    for day, f, o in zip(trading_days(len(follow), start), follow, opp, strict=True):
        rec = stored_record(None if f is None else scored(f, provenance=provenance),
                            None if o is None else scored(o, provenance=provenance))
        fs.merge_record(doc, day, rec, now=NOW)
    return doc
