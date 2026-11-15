"""Replay the chart gate on the ledger's real entries -- read-only, in-sample, and it says so.

What it does: for every closed round trip of the Webull venue in a COPY of the ledger, it takes
the decision clock of the entry order (``order_events.occurred_at`` of the entry order, the
cycle's clock) and the direction the drive traded, rebuilds the five-minute chart as the Webull
book would have served it at that clock from one-minute closes, and asks the gate's own
``chart_agreement`` what it would have said. Nothing else: no price, no option book, no order.

Two properties are the point:

* **One path.** The replay builds its five-minute bars with the book's own aggregator
  (:func:`five_minute_series`, ``tbot.data.bar_aggregate.aggregate_bars``) and reads them with
  the gate itself (:func:`verdict_at`). ``test_the_gate_and_the_replay_read_the_chart_two_ways``
  holds this module's bars and verdicts equal to a real ``WebullBarBook``'s and the gate's.
* **Closed bars, and nothing from after the decision.** A minute is used only if it had ended at
  the decision clock; the bucket must have ended before it too (the aggregator's grace). The
  gate then drops anything still forming.

Inputs are files, not a database: ``--par-dir`` holds ``par_<YYYY-MM-DD>.npz`` per session with
``mins`` (the epoch second each row's minute ENDS, the OPRA harness' convention), ``u2`` (the
recorded Webull one-minute close of the minute that ended there; NaN where the bar was not
recorded) and ``u1`` (an underlying derived from option put-call parity, a different tier). The
two tiers are never pooled: ``--tier u2`` is the recorded Webull tape, ``--tier u1`` is derived
and says so on every line.

    python -m tests.chart_gate_replay --ledger LEDGER_COPY.sqlite3 --par-dir DIR --tier u2
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sqlite3
from collections.abc import Iterable
from pathlib import Path

from tbot.config import load_config
from tbot.data.bar_aggregate import aggregate_bars
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import ET
from tbot.shadow_learning.compute.opening_drive import ChartVerdict, chart_agreement

__all__ = ["BOOK_SESSIONS", "Trade", "five_minute_series", "load_minutes", "load_trades", "replay", "verdict_at"]


def five_minute_series(minutes: Iterable[Bar], *, now: dt.datetime,
                       symbol: str = "TSLA") -> BarSeries:
    """The five-minute series the Webull book would serve at ``now`` from a one-minute tape.

    The book's own aggregator: buckets anchored on the session open, served only when all five
    minutes are present and the bucket ended at least the finality grace before ``now``. Every
    minute given is taken as final -- the caller hands it only minutes that had ended by ``now``.
    """
    agg = aggregate_bars(minutes, 5, now=now, is_final=lambda _ts: True)
    return BarSeries(symbol, "5m", agg.bars)


BOOK_SESSIONS = 5
"""How many sessions the Webull book holds: ``tbot.data.webull_bars._SEED_SESSIONS`` (a test
holds the two equal). The live chart is read from AT MOST this many sessions of history, so the
replay keeps no more, or its indicators would be warmer than the live ones ever were."""


def verdict_at(minutes: Iterable[Bar], at: dt.datetime, direction: str, config: dict, *,
               source: str | None = "webull") -> ChartVerdict:
    """The gate's verdict at clock ``at`` from the one-minute bars that had ended by then.

    Only the newest ``BOOK_SESSIONS`` session dates up to ``at``'s own are kept, as the book's
    tape is trimmed to them: a replay may not know more history than the live gate was given.
    """
    one = dt.timedelta(minutes=1)
    known = [b for b in minutes if b.ts + one <= at]
    days = sorted({b.ts.astimezone(ET).date() for b in known})[-BOOK_SESSIONS:]
    keep = set(days)
    known = [b for b in known if b.ts.astimezone(ET).date() in keep]
    return chart_agreement(five_minute_series(known, now=at), direction, now=at,
                           config=config, source=source)


class Trade:
    """One real entry: when the bot decided, which way it traded, and what the round trip made."""

    __slots__ = (
        "decided_at",
        "direction",
        "market_date",
        "net",
        "occ",
        "opened_at",
        "strategy",
        "trade_id",
    )

    def __init__(self, **kw) -> None:
        for k in self.__slots__:
            setattr(self, k, kw[k])


def load_trades(ledger: Path, *, venue: str = "webull") -> list[Trade]:
    """The venue's closed round trips from a ledger COPY, oldest first. Opened read-only."""
    conn = sqlite3.connect(f"file:{ledger}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    out: list[Trade] = []
    try:
        rows = conn.execute(
            "SELECT id, entry_order_id, occ_symbol, strategy, market_date, opened_at, net "
            "FROM trade_postmortem WHERE venue = ? ORDER BY opened_at", (venue,)).fetchall()
        for r in rows:
            ev = conn.execute(
                "SELECT occurred_at, payload_json FROM order_events WHERE order_id = ? "
                "ORDER BY seq LIMIT 1", (r["entry_order_id"],)).fetchone()
            if ev is None:
                continue
            try:
                meta = (json.loads(ev["payload_json"] or "{}").get("meta") or {})
            except ValueError:
                meta = {}
            direction = (meta.get("drive") or {}).get("direction")
            if direction not in ("up", "down"):
                right = r["occ_symbol"][-9] if len(r["occ_symbol"]) >= 9 else ""
                direction = {"C": "up", "P": "down"}.get(right)
            out.append(Trade(
                trade_id=r["id"], market_date=r["market_date"],
                decided_at=dt.datetime.fromisoformat(ev["occurred_at"]).astimezone(ET),
                opened_at=dt.datetime.fromisoformat(r["opened_at"]).astimezone(ET),
                strategy=r["strategy"], occ=r["occ_symbol"], direction=direction,
                net=float(r["net"])))
    finally:
        conn.close()
    return out


def load_minutes(par_dir: Path, tier: str) -> tuple[list[Bar], dict[str, int]]:
    """One-minute ``Bar``s from the ``par_<day>.npz`` files, and a count per session.

    A bar's stamp is its OPEN (the repository's convention): the row stamp less 60 s. Only
    finite closes become bars; a missing minute is a hole, never an interpolation. ``tier`` is
    ``u2`` (recorded Webull closes) or ``u1`` (put-call-parity derived).
    """
    import numpy as np

    if tier not in ("u1", "u2"):
        raise ValueError("tier must be u1 or u2")
    bars: list[Bar] = []
    per_day: dict[str, int] = {}
    for f in sorted(Path(par_dir).glob("par_*.npz")):
        day = f.stem.removeprefix("par_")
        z = np.load(f, allow_pickle=True)
        mins, close = z["mins"].astype("int64"), z[tier].astype(float)
        n = 0
        for end, c in zip(mins, close, strict=True):
            if not math.isfinite(c):
                continue
            ts = dt.datetime.fromtimestamp(int(end) - 60, ET)
            bars.append(Bar(ts=ts, open=float(c), high=float(c), low=float(c),
                            close=float(c), volume=0.0))
            n += 1
        per_day[day] = n
    bars.sort(key=lambda b: b.ts)
    return bars, per_day


def replay(trades: list[Trade], minutes: list[Bar], config: dict, *, source: str):
    """``[(trade, verdict)]`` for every trade that has a direction."""
    out = []
    for t in trades:
        if t.direction not in ("up", "down"):
            continue
        out.append((t, verdict_at(minutes, t.decided_at, t.direction, config, source=source)))
    return out


def _summary(rows) -> str:
    lines = []
    groups = {"pass": [], "veto": [], "unreadable": []}
    for t, v in rows:
        groups[v.state].append(t)
    lines.append("| verdict | n | net $ | mean $ | wins |")
    lines.append("|---|---|---|---|---|")
    for state in ("pass", "veto", "unreadable"):
        g = groups[state]
        net = sum(t.net for t in g)
        mean = net / len(g) if g else float("nan")
        wins = sum(1 for t in g if t.net > 0)
        lines.append(f"| {state} | {len(g)} | {net:+.2f} | {mean:+.2f} | {wins} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ledger", required=True, type=Path)
    ap.add_argument("--par-dir", required=True, type=Path)
    ap.add_argument("--tier", choices=("u1", "u2"), default="u2")
    ap.add_argument("--strategy", default=None, help="only this strategy (e.g. opening_drive)")
    args = ap.parse_args(argv)

    config = load_config({})
    trades = load_trades(args.ledger)
    if args.strategy:
        trades = [t for t in trades if t.strategy == args.strategy]
    minutes, per_day = load_minutes(args.par_dir, args.tier)
    source = {"u2": "webull (recorded 1m closes)", "u1": "parity-derived (NOT recorded bars)"}[
        args.tier]
    print(f"tier {args.tier}: {source}; {len(minutes)} one-minute bars over "
          f"{sum(1 for n in per_day.values() if n)} sessions")
    print("sessions with bars:", {d: n for d, n in per_day.items() if n})
    rows = replay(trades, minutes, config, source=source)
    print(f"\n{len(rows)} entries replayed (in-sample, below the 30-window floor: a description, "
          f"not a finding)\n")
    print("| id | decided (ET) | booked | strategy | dir | verdict | failed | bars | net $ | why |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for t, v in rows:
        print(f"| {t.trade_id} | {t.decided_at:%Y-%m-%d %H:%M:%S} | {t.market_date} | "
              f"{t.strategy} | "
              f"{t.direction} | {v.state} | {','.join(v.failed) or '-'} | {v.bars} | "
              f"{t.net:+.2f} | {v.why[:110]} |")
    print()
    print(_summary(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
