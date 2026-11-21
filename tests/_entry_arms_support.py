"""Shared builders for the entry-arms tests (``test_entry_arms.py``, ``test_replay_entry_arms.py``).

One description of a session, :class:`S` (a snapshot: when it was held, the print it carries
and the quote of each contract), is turned into either the pure objects the module reads
(:class:`World`) or the parquet partition the script reads (:func:`write_book`), so the two
tests agree about what the book held. Nothing here uses the network, a broker, a model or
the live ledger.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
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
DAY = dt.date(2026, 9, 29)          # a Tuesday; 09:30 ET is 13:30 UTC (EDT)
PUT = "TSLA261002P00335000"
CALL = "TSLA261002C00375000"
CALL2 = "TSLA261002C00380000"
EXPIRY = dt.date(2026, 10, 2)
OPEN_PX = 100.0
SOURCE = "webull_chain"


def at(hh: int, mm: int, ss: int = 0, *, day: dt.date = DAY) -> dt.datetime:
    """An Eastern wall-clock time as the aware UTC instant a row is stamped with."""
    return dt.datetime.combine(day, dt.time(hh, mm, ss), tzinfo=ET).astimezone(UTC)


@dataclasses.dataclass
class S:
    """One snapshot: when it was held, the print it carries and the put/call quote."""

    ingest: dt.datetime
    und: float | None
    bid: float | None = 1.00
    ask: float | None = 1.02
    source: str = SOURCE
    lag_s: float = 5.0
    occs: tuple[str, ...] = (PUT, CALL)
    """Which contracts this snapshot quotes: a contract can be absent from one."""

    oi: float | None = 500.0
    theta: float | None = -0.20
    expiry: dt.date = EXPIRY
    quote_age_s: float | None = 5.0
    quotes: dict[str, tuple[float | None, float | None]] | None = None
    """Per-contract ``(bid, ask)`` overriding the snapshot's own ``bid`` and ``ask``."""

    mixed_source: str | None = None
    """Parquet only: one extra row of THIS source under the same ``snapshot_key``, so the
    snapshot carries two sources (two providers disagreed about one day's volume by 3x)."""

    def quote(self, occ: str) -> tuple[float | None, float | None]:
        if self.quotes and occ in self.quotes:
            return self.quotes[occ]
        return self.bid, self.ask

    @property
    def key(self) -> str:
        return f"{self.source}@{self.ingest.isoformat()}"

    @property
    def taken(self) -> dt.datetime:
        return self.ingest - dt.timedelta(seconds=self.lag_s)


def _value(v, t: dt.datetime):
    return v(t) if callable(v) else v


def minutes(first: tuple[int, int], last: tuple[int, int], und, *, day: dt.date = DAY,
            bid=1.00, ask=1.02, **kw) -> list[S]:
    """One snapshot a minute from ``first`` to ``last`` inclusive, at :05 seconds.

    ``und``, ``bid`` and ``ask`` are a number or a function of the snapshot's instant.
    """
    out = []
    t = at(first[0], first[1], 5, day=day)
    end = at(last[0], last[1], 5, day=day)
    while t <= end:
        out.append(S(t, _value(und, t), bid=_value(bid, t), ask=_value(ask, t), **kw))
        t += dt.timedelta(minutes=1)
    return out


def full_day(und, *, day: dt.date = DAY, bid=1.00, ask=1.02, **kw) -> list[S]:
    """09:30 to 15:59, every minute: a fully recorded session."""
    return minutes((9, 30), (15, 59), und, day=day, bid=bid, ask=ask, **kw)


def drive_up(day: dt.date = DAY, *, fire=(9, 46)):
    """A print that is flat at the open and 0.40% above it from ``fire`` onward."""
    cut = at(fire[0], fire[1], 0, day=day)
    return lambda t: OPEN_PX if t < cut else OPEN_PX * 1.004


# ------------------------------------------------------------- pure objects
def leg_of(s: S, occ: str) -> ca.Leg:
    right = occ[-9:-8]
    bid, ask = s.quote(occ)
    return ca.Leg(
        occ_symbol=occ, root="TSLA", right=right, strike=float(occ[-8:]) / 1000.0,
        expiry=s.expiry, source=s.source, snapshot_key=s.key, taken_at=s.taken,
        ingest_ts=s.ingest, bid=bid, ask=ask, bid_size=10.0, ask_size=10.0,
        delta=0.30 if right == "C" else -0.30, theta=s.theta, vega=0.10, iv=0.45, gamma=0.01,
        open_interest=s.oi, underlying_last=s.und, quote_age_s=s.quote_age_s)


class World:
    """A session described by its snapshots, as the pure functions read it."""

    def __init__(self, snaps: list[S]) -> None:
        web = [s for s in snaps if s.source == SOURCE]
        self.snaps = web
        self.legs = {s.key: [leg_of(s, occ) for occ in s.occs] for s in web}
        self.timeline = ea.Timeline(
            ea.SnapMeta(s.key, s.taken, s.ingest, s.und) for s in web)
        by_occ: dict[str, list[ca.Leg]] = {}
        for s in web:
            for leg in self.legs[s.key]:
                by_occ.setdefault(leg.occ_symbol, []).append(leg)
        self.series = {occ: ca.LegSeries(v) for occ, v in by_occ.items()}

    def chain_at(self, meta: ea.SnapMeta) -> ca.ChainView | None:
        legs = self.legs.get(meta.key)
        return ca.chain_view(legs) if legs else None


CFG = None


def config() -> dict:
    """The shipped drive configuration, no environment overlaid, judged at the cost gate the
    synthetic worlds here were written against.

    The worlds price a contract whose spread WIDENS across the day (ask 1.02 against a bid of
    0.90 is $12 of friction) to test the one-snapshot-of-delay arithmetic. The shipped gate
    (multiple 4, a $12 tier) refuses such a contract before the ranking now -- the live
    drive's behaviour since QUICK-PROFIT-2, with its own tests -- so these tests judge the
    pricing at the gate they were written for. See ``tests/legacy_cost_gate.py``.
    """
    from tbot.config import load_config
    from tests.legacy_cost_gate import LEGACY_COST_GATE
    from tests.legacy_drive_trigger import LEGACY_DRIVE_TRIGGER
    from tests.legacy_friday import LEGACY_FRIDAY
    # The worlds' moves (+0.29%, +0.40%, a refire "thirty minutes on") were written against the
    # 0.30% trigger and the thirty-minute gap; the shipped paper numbers are 0.15% and one minute
    # since 13 Oct 2026 (DRIVE-TRIGGER) and are covered by `tests/test_drive_trigger.py`.
    # And the fifteen fires a day and the $250 cap they were written under (FRIDAY-MODE of 19 Oct
    # 2026 took the drive to one fire a day on paper): the refire arithmetic is the subject, not
    # the cap (tests/legacy_friday.py).
    return {**load_config({}), **LEGACY_COST_GATE, **LEGACY_DRIVE_TRIGGER, **LEGACY_FRIDAY}


def fires_and_pricing(world: World, official_open: float = OPEN_PX, *, day: dt.date = DAY,
                      cfg: dict | None = None):
    """Every fire of the session, each priced at every arm: ``[(fire, {arm: ArmPricing})]``."""
    cfg = cfg or config()
    out = []
    for f in ea.detect_fires(world.timeline, official_open, cfg, day=day):
        decided: dict[str, ea.ArmDecision] = {}
        for arm in ea.ARMS:
            decided[arm.name] = ea.decide_arm(f, arm, world.timeline, world.chain_at, cfg,
                                              control=decided.get(ea.CONTROL_ARM))
        out.append((f, {n: ea.price_arm(d, world.series, world.timeline)
                        for n, d in decided.items()}))
    return out


def all_records(world: World, **kw) -> list[dict]:
    recs: list[dict] = []
    for f, pricing in fires_and_pricing(world, **kw):
        recs.extend(ea.arm_records(f, pricing, open_source=ea.OPEN_FROM_BARS))
    return recs


# ------------------------------------------------------------- the stats records
def rec(day: dt.date, arm: str, hold: int, *, fire: str = "14:00:00", s0: float | None = 0.0,
        s1: float | None = 0.0, traded: bool = True, cut: bool = False, fresh: bool = True,
        priced: bool = True, hold_span_min: int = 55, source: str = SOURCE) -> dict:
    """One arm record as the file holds it, without a book behind it."""
    start = dt.datetime.fromisoformat(f"{day.isoformat()}T{fire}+00:00")
    end = start + dt.timedelta(minutes=hold_span_min)

    def price(p: float | None) -> dict:
        return {"priced": priced and p is not None, "reason": None, "pnl_usd": p,
                "fresh": fresh, "cut_by_flatten": cut, "fill_at": start.isoformat(),
                "exit_at": end.isoformat()}

    return {"key": f"{day}|{start.isoformat()}|{arm}|{hold}", "market_date": day.isoformat(),
            "fire_ts": start.isoformat(), "arm": arm, "hold_min": hold, "traded": traded,
            "s0": price(s0), "s1": price(s1), "open_source": ea.OPEN_FROM_BARS,
            "venue": "webull", "source": source}


def pair_records(diffs: list[float], *, start: dt.date = dt.date(2026, 9, 1),
                 arm: str = "W10", hold: int = 45, base: float = -10.0,
                 fires_per_day: int = 1, s1_shift: float = 0.0) -> list[dict]:
    """Control and arm records whose paired difference is each of ``diffs``, one fire a day.

    Fires are placed far enough apart that no two hold windows overlap (14:00 and 19:00 UTC).
    ``s1_shift`` is added to the arm's S1 result only, so the S0 and S1 pairs can differ.
    """
    out: list[dict] = []
    fire_times = ["14:00:00", "19:00:00", "23:00:00"][:fires_per_day]
    for i, d in enumerate(diffs):
        day = start + dt.timedelta(days=i // fires_per_day)
        fire = fire_times[i % fires_per_day]
        out.append(rec(day, ea.CONTROL_ARM, hold, fire=fire, s0=base, s1=base))
        out.append(rec(day, arm, hold, fire=fire, s0=base + d, s1=base + d + s1_shift))
    return out


OVERLAPPING = ("14:00:00", "14:20:00", "14:40:00")
"""Fires twenty minutes apart: at a 45-minute hold (55-minute span) they are ONE window."""


def overlapping_records(per_day: list[list[float]], *, start: dt.date = dt.date(2026, 9, 1),
                        arm: str = "W10", hold: int = 45, base: float = -10.0,
                        fire_times: tuple[str, ...] = OVERLAPPING) -> list[dict]:
    """One session a day with several fires whose hold windows overlap.

    ``per_day[i]`` is the list of paired differences of that session's fires, in time order.
    Pairs outnumber independent windows, which is the point.
    """
    out: list[dict] = []
    for i, diffs in enumerate(per_day):
        day = start + dt.timedelta(days=i)
        for fire, d in zip(fire_times, diffs, strict=False):
            out.append(rec(day, ea.CONTROL_ARM, hold, fire=fire, s0=base, s1=base))
            out.append(rec(day, arm, hold, fire=fire, s0=base + d, s1=base + d))
    return out


# ------------------------------------------------------------------ parquet
def _row(s: S, occ: str, *, day: dt.date, source: str | None = None) -> dict:
    right = occ[-9:-8]
    bid, ask = s.quote(occ)
    mid = None if bid is None or ask is None else (bid + ask) / 2.0
    return {
        "snapshot_key": s.key, "occ_symbol": occ, "root": "TSLA", "right": right,
        "strike": float(occ[-8:]) / 1000.0, "expiry": s.expiry,
        "dte": (s.expiry - day).days, "bid": bid, "ask": ask, "bid_size": 10.0,
        "ask_size": 10.0, "mid": mid, "last": None, "last_trade_at": None, "volume": 100.0,
        "volume_known": True, "open_interest": s.oi, "open_interest_known": s.oi is not None,
        "iv": 0.45, "iv_known": True, "delta": 0.30 if right == "C" else -0.30, "gamma": 0.01,
        "theta": s.theta, "vega": 0.10, "vega_known": True, "snapshot_ts": s.taken,
        "ingest_ts": s.ingest, "market_date": day, "source": source or s.source, "spot": s.und,
        "underlying_last": s.und, "underlying_realtime": True, "data_age_s": s.lag_s,
        "age_is_measured": True, "assumed_delay_s": None, "publisher_stamped": True,
        "greeks_source": "vendor", "greeks_solved_at": None, "solved_rate": None,
        "solved_rate_source": None, "quoted_at": None, "quote_age_s": s.quote_age_s,
        "field_sources": None, "recorded_at": s.ingest,
        "fetched_at": None, "carried": None,
        "session_phase": None, "book_scope": None,
        "delta_known": None, "gamma_known": None, "theta_known": None,
    }


def write_book(root: Path, snaps: list[S], *, day: dt.date = DAY) -> Path:
    rows = [_row(s, occ, day=day) for s in snaps for occ in s.occs]
    # a different contract, so the book's own de-duplication on (snapshot, contract) cannot
    # hide that this snapshot's rows came from two providers
    rows += [_row(s, CALL2, day=day, source=s.mixed_source)
             for s in snaps if s.mixed_source is not None]
    directory = root / DIR_NAME / f"date={day.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(
        [{f.name: r[f.name] for f in SCHEMA} for r in rows], schema=SCHEMA),
        directory / "book-0001-test.parquet")
    return root


def write_bars(data_dir: Path, day: dt.date, open_px: float | None, *, final: bool = True,
               bar_minute: tuple[int, int] = (9, 30)) -> Path:
    """The Webull bars book for one date: the 09:30 bar's version and its final line."""
    directory = data_dir / "bars"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"webull-{day.isoformat()}.jsonl"
    if open_px is None:
        path.write_text("")
        return path
    stamp = dt.datetime.combine(day, dt.time(*bar_minute), tzinfo=ET).isoformat()
    lines = [{"kind": "version", "symbol": "TSLA", "interval": "1m", "source": "webull",
              "endpoint": "api.webull.com", "delay_minutes": 0.0, "bar_ts": stamp,
              "o": open_px, "h": open_px + 0.2, "l": open_px - 0.2, "c": open_px + 0.1,
              "v": 1000.0, "content_hash": "abc123", "first_seen": at(20, 0, day=day).isoformat()}]
    if final:
        lines.append({"kind": "final", "symbol": "TSLA", "interval": "1m", "source": "webull",
                      "endpoint": "api.webull.com", "delay_minutes": 0.0, "bar_ts": stamp,
                      "content_hash": "abc123", "final_at": at(20, 0, day=day).isoformat(),
                      "confirmed_by": at(20, 0, day=day).isoformat()})
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return path


def trading_days(n: int, start: dt.date = dt.date(2026, 9, 1)) -> list[dt.date]:
    """The first ``n`` exchange-calendar sessions from ``start``."""
    from tbot.market_calendar import is_trading_day
    out, d = [], start
    while len(out) < n:
        if is_trading_day(d):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


Fn = Callable[[dt.datetime], float]


def delayed_same_contract(symbol: str, right: str, nominal_at: dt.datetime) -> ea.ArmDecision:
    """A decision to buy ``symbol`` at ``nominal_at`` from the row then held.

    The research brief's delayed-entry table is built this way, from the real fill time of a
    real entry; ``price_decision`` reproduces it from this.
    """
    return ea.ArmDecision(arm="W10s", fire_key="", nominal_at=nominal_at, snapshot_key=None,
                          traded=True, reason=None, persistence_move=None, right=right,
                          symbol=symbol, leg=None)
