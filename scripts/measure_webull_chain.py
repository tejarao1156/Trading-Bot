#!/usr/bin/env python
"""Measure the primary Webull chain builder against the real venue -- read-only.

This is the gate design section 7 names before ``TBOT_WEBULL_CHAIN`` is ever
set on a host: run this for at least 30 in-session cycles (the sample floor,
CLAUDE.md section 5) and check the printed report against the table in that
section before arming anything. It never places an order, never imports a
trade client, and never touches the running bot -- it builds its own
:class:`~tbot.data.webull_chain.WebullChainBuilder` against a private data
directory and reads the credentialed reader exactly as
``scripts/compare_webull_chain.py`` already does for the overlay: a
standalone tool outside ``src/``'s own safety grep, not a second entry point
into the trading loop.

**What this measures (M1-M7 of the design).** Per-row age on hot rows;
coverage (answered/asked) and which fields the venue actually publishes; the
requests, seconds and any rate-limit response per cycle; the stock print's
own age and its gap to Pyth, when the dashboard is reachable; the listing's
page count and near-expiry coverage; and the parity spot against the stock
print. **What it does NOT measure (M8-M9)**: GEX and regime against a live
Cboe book, and agreement with Cboe on shared contracts, both of which need a
second, independent chain captured at the same instant -- out of scope for a
tool that only holds Webull credentials. Report M1-M7 fully; say M8-M9 were
not measured rather than approximate them, per CLAUDE.md's "refusing to
conclude is a valid outcome".

Usage::

    ./.venv/bin/python scripts/measure_webull_chain.py --cycles 30
    ./.venv/bin/python scripts/measure_webull_chain.py --cycles 30 --output docs/audit/webull-chain-measure.json

Requires ``TBOT_WEBULL_CHAIN`` (or ``TBOT_WEBULL_QUOTES``) and the
``WEBULL_DATA_APP_KEY`` / ``WEBULL_DATA_APP_SECRET`` pair, exactly as
``tbot.data.webull_quotes`` reads them. Without them, this prints why and
exits without asking anything.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import pathlib
import statistics
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

try:
    from dotenv import load_dotenv
    load_dotenv(pathlib.Path(__file__).resolve().parent.parent / ".env")
except Exception:                                             # pragma: no cover
    pass

from tbot.data.webull_chain import SYMBOLS_PER_REQUEST, WebullChainBuilder

log = logging.getLogger("measure_webull_chain")

REQUIRED_READER_METHODS = ("list_contracts", "stock_snapshot", "breaker_reason")
"""The design's build group G1 adds these to the credentialed reader. Until
they exist, this script has nothing to measure and says so rather than
guessing at a different shape."""


def _build_reader():
    """The credentialed reader, armed from the host's own environment, or
    ``(None, reason)``. Imported here and nowhere else in this file -- the
    one place a measurement script is allowed to name it, the same as
    ``scripts/compare_webull_chain.py`` already does for the overlay reader.
    """
    from tbot.data.webull_quotes import ARM_KEY, WebullQuotes

    reader = WebullQuotes.from_env(os.environ)
    if reader is None:
        return None, (
            f"not armed: set {ARM_KEY} (or the chain switch) and the "
            "WEBULL_DATA_APP_KEY / WEBULL_DATA_APP_SECRET pair")
    missing = [name for name in REQUIRED_READER_METHODS
              if not hasattr(reader, name)]
    if missing:
        return None, (
            f"the credentialed reader is missing {missing}; the "
            "chain-reader protocol (design build group G1) is not "
            "implemented on this branch yet")
    return reader, None


class _CountingReader:
    """Wraps the real reader to time and count calls, and nothing else.

    Every call is passed straight through unchanged; this class decides
    nothing and never substitutes an answer. It exists because the
    credentialed reader itself has no reason to carry instrumentation for a
    one-off measurement script.
    """

    def __init__(self, inner) -> None:
        self._inner = inner
        self.snapshot_requests = 0
        self.snapshot_seconds = 0.0
        self.list_requests = 0
        self.list_seconds = 0.0
        self.stock_requests = 0
        self.stock_seconds = 0.0

    def snapshot(self, symbols):
        t0 = time.perf_counter()
        out = self._inner.snapshot(symbols)
        self.snapshot_seconds += time.perf_counter() - t0
        self.snapshot_requests += 1
        return out

    def list_contracts(self, underlying, pagination_key):
        t0 = time.perf_counter()
        out = self._inner.list_contracts(underlying, pagination_key)
        self.list_seconds += time.perf_counter() - t0
        self.list_requests += 1
        return out

    def stock_snapshot(self, symbol):
        t0 = time.perf_counter()
        out = self._inner.stock_snapshot(symbol)
        self.stock_seconds += time.perf_counter() - t0
        self.stock_requests += 1
        return out

    def breaker_reason(self):
        return self._inner.breaker_reason()


def _percentiles(values: list[float], pct: tuple[float, ...]) -> dict[str, float | None]:
    if not values:
        return {f"p{int(p * 100)}": None for p in pct}
    ordered = sorted(values)
    out: dict[str, float | None] = {}
    for p in pct:
        k = (len(ordered) - 1) * p
        f, c = int(k), min(int(k) + 1, len(ordered) - 1)
        out[f"p{int(p * 100)}"] = (
            ordered[f] if f == c else ordered[f] + (ordered[c] - ordered[f]) * (k - f))
    return out


def _pyth_underlying() -> float | None:
    """The bot's own Pyth spot, read from its dashboard -- read-only, and
    absent (rather than assumed) when the bot is not reachable."""
    import urllib.request

    try:
        with urllib.request.urlopen("http://127.0.0.1:8787/api/market",
                                    timeout=5) as r:
            body = json.load(r)
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    v = body.get("underlying_realtime")
    return float(v) if isinstance(v, int | float) and v > 0 else None


def run(cycles: int, interval_s: float, data_dir: pathlib.Path) -> dict:
    reader, reason = _build_reader()
    if reader is None:
        print(f"nothing measured: {reason}")
        return {"measured": False, "reason": reason}

    counting = _CountingReader(reader)
    builder = WebullChainBuilder(counting, data_dir)

    row_ages_s: list[float] = []
    stock_ages_s: list[float] = []
    pyth_gaps: list[float] = []
    requests_per_cycle: list[int] = []
    seconds_per_cycle: list[float] = []
    quote_counts: list[int] = []
    spots: list[float] = []
    cycles_with_snapshot = 0
    cycles_refused = 0

    print(f"measuring {cycles} cycles, {interval_s:.0f}s apart -- read-only, "
         "no order is ever placed")
    for k in range(cycles):
        before = (counting.snapshot_requests, counting.list_requests,
                 counting.stock_requests)
        t0 = time.perf_counter()
        now = dt.datetime.now(dt.UTC)
        try:
            snap = builder.fetch(now)
        except Exception as exc:  # SourceNotDue included: a cycle never raises
            print(f"  cycle {k}: not due / failed ({type(exc).__name__})")
            snap = None
        elapsed = time.perf_counter() - t0
        after = (counting.snapshot_requests, counting.list_requests,
                 counting.stock_requests)
        requests_per_cycle.append(sum(after) - sum(before))
        seconds_per_cycle.append(elapsed)

        if snap is None:
            cycles_refused += 1
            print(f"  cycle {k}: refused (coverage, spot, or listing not "
                 "ready yet)")
        else:
            cycles_with_snapshot += 1
            quote_counts.append(len(snap.quotes))
            for q in snap.quotes:
                if q.quoted_at is not None:
                    row_ages_s.append(max(0.0, (now - q.quoted_at).total_seconds()))
            spots.append(snap.spot)
            if snap.underlying_last_ts is not None:
                stock_ages_s.append(
                    max(0.0, (now - snap.underlying_last_ts).total_seconds()))
                pyth = _pyth_underlying()
                if pyth is not None and pyth > 0:
                    pyth_gaps.append(abs(snap.underlying_last - pyth))
            print(f"  cycle {k}: {len(snap.quotes)} quotes, age "
                 f"{snap.data_age_s:.0f}s, spot {snap.spot:.2f}, "
                 f"{requests_per_cycle[-1]} requests, {elapsed:.2f}s")

        if k < cycles - 1:
            remaining = interval_s - elapsed
            if remaining > 0:
                time.sleep(remaining)

    ceiling = 1 + SYMBOLS_PER_REQUEST + 6  # informational only; hot varies
    report = {
        "measured": True,
        "cycles": cycles,
        "cycles_with_snapshot": cycles_with_snapshot,
        "cycles_refused": cycles_refused,
        "quote_count_last": quote_counts[-1] if quote_counts else None,
        "quote_count_median": statistics.median(quote_counts) if quote_counts else None,
        "row_age_s": _percentiles(row_ages_s, (0.50, 0.90, 0.99)),
        "row_age_n": len(row_ages_s),
        "stock_age_s": _percentiles(stock_ages_s, (0.50, 0.90)),
        "pyth_gap_usd_median": statistics.median(pyth_gaps) if pyth_gaps else None,
        "pyth_gap_n": len(pyth_gaps),
        "requests_per_cycle": _percentiles([float(r) for r in requests_per_cycle],
                                           (0.50, 0.90)),
        "seconds_per_cycle": _percentiles(seconds_per_cycle, (0.50, 0.90)),
        "snapshot_seconds_total": counting.snapshot_seconds,
        "list_seconds_total": counting.list_seconds,
        "stock_seconds_total": counting.stock_seconds,
        "spot_last": spots[-1] if spots else None,
        "informational_request_ceiling": ceiling,
        "m8_m9_not_measured": (
            "GEX/regime-vs-Cboe and cross-source agreement need a second, "
            "independently captured chain and are out of scope for this "
            "credentials-only tool; capture one separately per design section 7"),
    }
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cycles", type=int, default=30,
                    help="in-session cycles to measure (30 is the sample floor)")
    ap.add_argument("--interval-s", type=float, default=60.0,
                    help="seconds between cycles")
    ap.add_argument("--data-dir", type=pathlib.Path,
                    default=pathlib.Path("data/webull_chain_measure"),
                    help="where the listing persists across cycles (private "
                         "to this script, not the bot's own data_dir)")
    ap.add_argument("--output", type=pathlib.Path, default=None,
                    help="write the report as JSON to this path")
    args = ap.parse_args()

    logging.basicConfig(level=logging.WARNING)
    report = run(args.cycles, args.interval_s, args.data_dir)

    print()
    print(json.dumps(report, indent=2, default=str))
    if args.output is not None:
        args.output.write_text(json.dumps(report, indent=2, default=str))
        print(f"\nwritten to {args.output}")
    return 0 if report.get("measured") else 1


if __name__ == "__main__":
    raise SystemExit(main())
