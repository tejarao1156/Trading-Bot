"""Builders for the ENTRY-ARMS-2 tests (``test_entry_timing_arms.py``, ``test_replay_entry_timing_arms.py``).

They sit beside ``tests/_entry_arms_support.py`` and reuse its snapshot description, clock and
parquet writer. What is new here is what the timing arms need that the DRIVE-WAIT tests did not:
contracts with their own delta, expiry and quote path (NEAR_MONEY), and a recorded one-minute
bars book (WAIT_PULLBACK). Nothing here uses the network, a broker, a model or the live ledger.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from collections.abc import Callable, Sequence
from pathlib import Path

from tbot.market_calendar import ET
from tbot.research import cost_alternatives as ca
from tbot.shadow_learning.research import entry_arms as ea
from tests._entry_arms_support import DAY, OPEN_PX, SOURCE, at, config, minutes

__all__ = ["DAY", "OPEN_PX", "SOURCE", "BarSpec", "ChainWorld", "Spec", "at", "bars_from_closes",
           "config", "drive_prints", "fires_of", "minutes", "write_minute_bars"]

CALL = "TSLA261002C00375000"
PUT = "TSLA261002P00335000"


@dataclasses.dataclass
class Spec:
    """One contract: its fixed description and a quote that may move through the session."""

    occ: str
    delta: float
    bid: float | Callable[[dt.datetime], float] = 1.00
    ask: float | Callable[[dt.datetime], float] = 1.02
    expiry: dt.date = dt.date(2026, 10, 2)
    oi: float | None = 500.0
    theta: float | None = -0.20

    def quote(self, t: dt.datetime) -> tuple[float, float]:
        bid = self.bid(t) if callable(self.bid) else self.bid
        ask = self.ask(t) if callable(self.ask) else self.ask
        return bid, ask


class ChainWorld:
    """A session as the pure functions read it: snapshots on a clock, each quoting every spec.

    ``prints`` is the underlying print of the snapshot ingested at a given instant. Every
    snapshot quotes every contract (``absent`` names contracts a snapshot does NOT quote, by
    ingest instant, so a test can leave one out of exactly one snapshot).
    """

    def __init__(self, specs: Sequence[Spec], prints: Callable[[dt.datetime], float | None], *,
                 first: tuple[int, int] = (9, 30), last: tuple[int, int] = (15, 59),
                 day: dt.date = DAY, lag_s: float = 5.0,
                 absent: dict[dt.datetime, set[str]] | None = None,
                 skip: set[dt.datetime] | None = None) -> None:
        self.specs = {s.occ: s for s in specs}
        self.day = day
        self.times = [s.ingest for s in minutes(first, last, 0.0, day=day)
                      if s.ingest not in (skip or set())]
        self.legs: dict[str, list[ca.Leg]] = {}
        metas = []
        by_occ: dict[str, list[ca.Leg]] = {}
        for t in self.times:
            und = prints(t)
            key = f"{SOURCE}@{t.isoformat()}"
            taken = t - dt.timedelta(seconds=lag_s)
            metas.append(ea.SnapMeta(key, taken, t, und))
            legs = []
            for spec in specs:
                if spec.occ in (absent or {}).get(t, set()):
                    continue
                bid, ask = spec.quote(t)
                leg = ca.Leg(
                    occ_symbol=spec.occ, root="TSLA", right=spec.occ[-9:-8],
                    strike=float(spec.occ[-8:]) / 1000.0, expiry=spec.expiry, source=SOURCE,
                    snapshot_key=key, taken_at=taken, ingest_ts=t, bid=bid, ask=ask,
                    bid_size=10.0, ask_size=10.0,
                    delta=spec.delta if spec.occ[-9:-8] == "C" else -abs(spec.delta),
                    theta=spec.theta, vega=0.10, iv=0.45, gamma=0.01, open_interest=spec.oi,
                    underlying_last=und, quote_age_s=5.0)
                legs.append(leg)
                by_occ.setdefault(spec.occ, []).append(leg)
            self.legs[key] = legs
        self.timeline = ea.Timeline(metas)
        self.series = {occ: ca.LegSeries(v) for occ, v in by_occ.items()}

    def chain_at(self, meta: ea.SnapMeta) -> ca.ChainView | None:
        legs = self.legs.get(meta.key)
        return ca.chain_view(legs) if legs else None


def drive_prints(closes: Sequence[float], *, open_px: float = OPEN_PX, day: dt.date = DAY
                 ) -> Callable[[dt.datetime], float]:
    """The print a snapshot ingested at ``hh:mm:05`` carries: the close of the minute before.

    ``closes[i]`` is the close of the one-minute bar that starts ``i`` minutes after 09:30.
    The first snapshot of the session (09:30:05) has no closed bar behind it and prints the
    open. Past the last close the print holds its last value.
    """
    open_at = at(9, 30, 0, day=day)

    def fn(t: dt.datetime) -> float:
        k = int((t - open_at).total_seconds() // 60) - 1
        if k < 0:
            return open_px
        return closes[min(k, len(closes) - 1)]

    return fn


def fires_of(world: ChainWorld, *, official_open: float = OPEN_PX,
             cfg: dict | None = None, start_min: float = 1.0) -> list[ea.Fire]:
    """The timing section's fires for a session: the live drive's first-entry minute."""
    return ea.detect_fires(world.timeline, official_open, cfg or config(), day=world.day,
                           start_min=start_min)


# ----------------------------------------------------------------- the bars
@dataclasses.dataclass(frozen=True)
class BarSpec:
    """One finalised one-minute bar as a test describes it."""

    ts: dt.datetime
    open: float
    close: float
    lag_s: float = 30.0
    """Seconds after the bar closed that it was served as final."""


def bars_from_closes(closes: Sequence[float], *, open_px: float = OPEN_PX, day: dt.date = DAY,
                     lag_s: float = 2.0, first: tuple[int, int] = (9, 30)
                     ) -> list[ea.Bar1m]:
    """Finalised bars from a list of closes; each bar opens at the previous close."""
    out = []
    start = dt.datetime.combine(day, dt.time(*first), tzinfo=ET)
    prev = open_px
    for i, c in enumerate(closes):
        ts = start + dt.timedelta(minutes=i)
        final = ts + dt.timedelta(seconds=60 + lag_s)
        out.append(ea.Bar1m(ts, prev, c, final, final))
        prev = c
    return out


def write_minute_bars(data_dir: Path, day: dt.date, bars: Sequence[ea.Bar1m], *,
                      also_held_only: Sequence[ea.Bar1m] = ()) -> Path:
    """The Webull bars book for one date: a ``version`` and a ``final`` line per bar.

    ``also_held_only`` are bars written as a version that was never served as final.
    """
    directory = data_dir / "bars"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"webull-{day.isoformat()}.jsonl"
    lines = []
    for n, bar in enumerate(list(bars) + list(also_held_only)):
        stamp = bar.ts.isoformat()
        h = f"h{n:05d}"
        lines.append({"kind": "version", "symbol": "TSLA", "interval": "1m", "source": "webull",
                      "endpoint": "api.webull.com", "delay_minutes": 0.0, "bar_ts": stamp,
                      "o": bar.open, "h": max(bar.open, bar.close) + 0.01,
                      "l": min(bar.open, bar.close) - 0.01, "c": bar.close, "v": 1000.0,
                      "content_hash": h,
                      "first_seen": (bar.first_seen or bar.final_at).isoformat()})
        if bar in bars:
            lines.append({"kind": "final", "symbol": "TSLA", "interval": "1m",
                          "source": "webull", "endpoint": "api.webull.com",
                          "delay_minutes": 0.0, "bar_ts": stamp, "content_hash": h,
                          "final_at": bar.final_at.isoformat(),
                          "confirmed_by": bar.final_at.isoformat()})
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return path
