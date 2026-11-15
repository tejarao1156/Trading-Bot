"""Day-to-day market-structure detail: GEX by strike, flow's top contracts, and the
near-the-money options-chain table -- three structures ``/api/market`` already computes
and serves over HTTP every time a browser polls it, and throws away the instant the
response is sent.

The operator's own words, 9 Nov 2026: "please try storing all the day-to-day data...
you can store something like all the GEX values and everything, day-to-day data, so
that in the future we can use it... Starting from tomorrow, it can be something like
every 30 seconds, or whatever you think, just try to store it."

**What was already durable before this file.** ``tbot.storage.history.record_snapshot``
(RECORD-HISTORY) already writes ``chain_summary`` and ``gex_levels`` once per engine
cycle -- but only four GEX scalars (``total_gex``/``call_gex``/``put_gex``/
``zero_gamma_level``) plus the FRONT expiry's call/put wall. The per-strike detail
(``gex["by_strike"]``), the flow leaders (``flow["top"]``) and the near-the-money chain
table (``chain["rows"]``, UI-8, 8 Nov 2026) are each computed fresh inside
``tbot.web.api.market()`` on every HTTP request and never written anywhere -- the exact
"built, tested and never [recorded]" gap CLAUDE.md's working practice warns about,
applied to storage rather than to a caller. This file is the writer those three lacked.

**Why a day-keyed JSONL file, not a new ``schema.sql`` table.** Two precedents already
exist in this repository for "per-cycle computed detail, record-only, nothing reads it
yet, local disk first": a SQLite table with ``_json`` TEXT columns (the convention
RAW-FEATURE-CAPTURE's own raw-reading table already uses, 7 Nov 2026), and a day-keyed
JSONL file (``tbot.storage.kronos_log``, ``tbot.storage.watch_log``). This file follows
the second,
because the data here is inherently three variable-length arrays per cycle, not fixed
scalar columns, and because it adds no new table to ``schema.sql`` -- on a night several
other groups are editing that file for unrelated work, a new file is the lower-collision
choice, and it needs no new SQLite migration to reason about. Modeled line-for-line on
``tbot.storage.kronos_log.KronosLog`` (same append-only file, same read-back-to-dedupe
idempotency, same NaN/inf -> ``None`` sanitiser, reused directly from there rather than
reimplemented).

**Writer / cycle.** ``tbot.app.TradingLoop._record_history`` calls
:meth:`MarketDetailLog.record` once per engine cycle -- not on a separate 30-second
timer. The operator's "every 30 seconds, or whatever you think" was offered as a
starting point, not a rule: the chain itself only refreshes once per ``cycle_seconds``
(default 60s, CLAUDE.md section 2's Webull rate-limit discipline is built entirely around
one chain read per cycle), so a faster standing timer would write the identical snapshot
twice as often for zero new information, doubling disk for no gain -- and would also be a
SECOND thread touching the same on-disk file the main cycle thread writes, which is
exactly the shape of bug memory already recorded once here ("a background thread cannot
use the main thread's SQLite connection"). Once per cycle, matching ``chain_summary`` and
``gex_levels``'s own cadence exactly, is the cadence that is actually correct for data
that only changes once per cycle.

**No fetch, ever.** Every argument to :meth:`MarketDetailLog.record` is already in the
caller's hand: ``snap`` is the engine's own ``last_snapshot`` for this cycle (the same
object ``record_snapshot`` already derives ``chain_summary``/``gex_levels`` from) and
``prior`` is the dashboard's own previous-cycle snapshot, read before this cycle's
``publish_cycle`` overwrites it -- the identical pairing ``/api/market``'s own
interval-flow logic already uses one HTTP request later. This module imports no data
source, no venue client and no HTTP/network library; see
``tests/test_market_detail_log_never_fetches.py``.

**Reader / visible.** Nothing reads this file today -- the same honest "write-only
infrastructure" state RAW-FEATURE-CAPTURE's own raw-reading table shipped in. A future
reader (a research script, a dashboard history view) can read it the way
``tbot.web.macd_rsi_watch_view`` reads ``watch_log``'s files; that is a separate, later
step, named here rather than silently assumed.

**Restart.** The day's file IS the state: the cycle's own ``snapshot_key`` (the SAME
deterministic key ``chain_summary``/``gex_levels`` already use,
:func:`tbot.storage.history.snapshot_key`) is the row's natural key, read back from the
file on first use. A restart, or a retried cycle that recomputes the same snapshot,
writes nothing twice.

Local disk only, like every table and file this precedent group already keeps off the
Postgres mirror -- the GEX-by-strike/flow/chain detail recorded here is re-derivable from
the option-book Parquet capture (``tbot.storage.option_book``) if it were ever lost, the
same "re-fetchable, not mirrored" reasoning ``postgres.py`` already states for
``flow_interval``.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from tbot.compute.flow import compute_flow, interval_flow
from tbot.compute.gex import compute_gex
from tbot.compute.timeto import market_date
from tbot.data.chain import ChainSnapshot
from tbot.storage.history import snapshot_key
from tbot.storage.kronos_log import json_safe

log = logging.getLogger(__name__)

__all__ = ["MarketDetailLog", "market_detail_payload"]

_DIR = "market_detail"

# Every bound below is copied verbatim from `tbot.web.api.market()`'s own handler
# (src/tbot/web/api.py, the `gex["by_strike"]`/`flow["top"]`/`chain["rows"]` block),
# so what this file records is byte-for-byte what the dashboard already shows for
# that cycle -- never a second, independently-tuned view of the same chain.
_GEX_BAND = 0.08
_CHAIN_BAND = 0.08
_FLOW_MAX_DTE = 7
_FLOW_TOP_N = 12


def _gex_by_strike(snap: ChainSnapshot, g: Any, band: float = _GEX_BAND) -> list[dict]:
    """``gex["by_strike"]``'s own near-the-money filter, api.py line ~10232-10237."""
    spot = snap.spot
    if not spot:
        return []
    return [
        {"strike": s.strike, "call": s.call_gex, "put": s.put_gex, "net": s.net}
        for s in g.by_strike
        if abs(s.strike - spot) / spot <= band
    ]


def _flow_top(f: Any, n: int = _FLOW_TOP_N) -> list[dict]:
    """``flow["top"]`` exactly, api.py line ~10244-10253. Unpublished stays ``None``,
    never the stand-in ``0.0`` -- CLAUDE.md section 2, "unknown is not zero"."""
    return [
        {"strike": r.quote.strike, "right": r.quote.right,
         "volume": (r.quote.volume if getattr(r.quote, "volume_known", True) else None),
         "open_interest": (r.quote.open_interest
                            if getattr(r.quote, "open_interest_known", True) else None),
         "vol_oi": r.vol_oi, "premium": r.premium, "unusual": r.unusual}
        for r in f.top_by_premium(n)
    ]


def _chain_table_rows(snap: ChainSnapshot, asof: dt.date,
                       band: float = _CHAIN_BAND) -> tuple[dt.date | None, list[dict]]:
    """``chain["rows"]`` exactly, api.py line ~10128-10156 (UI-8). ONE expiry -- the
    nearest tradeable one -- within the same near-the-money band the GEX panel uses."""
    if not snap.spot:
        return None, []
    expiries = [e for e in snap.expiries() if e >= asof]
    expiry = expiries[0] if expiries else None
    if expiry is None:
        return None, []
    by_strike_side: dict[tuple[float, str], Any] = {}
    for q in snap.quotes:
        if q.expiry == expiry and abs(q.strike - snap.spot) / snap.spot <= band:
            by_strike_side[(q.strike, q.right)] = q

    def _leg(q: Any | None) -> dict | None:
        if q is None:
            return None
        return {
            "open_interest": (q.open_interest
                              if getattr(q, "open_interest_known", True) else None),
            "volume": q.volume if getattr(q, "volume_known", True) else None,
            "iv": q.iv if getattr(q, "iv_known", True) else None,
            "delta": q.delta,
        }

    rows = [
        {"strike": strike, "call": _leg(by_strike_side.get((strike, "C"))),
         "put": _leg(by_strike_side.get((strike, "P")))}
        for strike in sorted({k[0] for k in by_strike_side})
    ]
    return expiry, rows


def market_detail_payload(snap: ChainSnapshot, prior: ChainSnapshot | None,
                          asof: dt.date) -> dict[str, Any]:
    """Everything this file records for one cycle, derived purely from ``snap`` (and
    ``prior``, for the same interval-vs-cumulative flow choice ``/api/market`` makes).

    No argument here is fetched: both are snapshots the caller already holds. Calling
    ``compute_gex``/``compute_flow`` again is the same redundant-but-free recomputation
    ``tbot.storage.history._gex_row`` already performs on this exact ``snap`` -- a pure
    function re-run, never a new source read.
    """
    g = compute_gex(snap)
    flow_kind = "cumulative"
    f = compute_flow(snap, asof, max_dte=_FLOW_MAX_DTE)
    if (prior is not None and prior.source == snap.source
            and prior.snapshot_ts < snap.snapshot_ts):
        try:
            if market_date(prior.snapshot_ts) == asof:
                f = interval_flow(prior, snap, asof, max_dte=_FLOW_MAX_DTE)
                flow_kind = "interval"
        except ValueError:
            pass  # sources/ordering/date mismatch: keep the cumulative fallback
    chain_expiry, chain_rows = _chain_table_rows(snap, asof)
    return {
        "snapshot_ts": snap.snapshot_ts,
        "source": snap.source,
        "spot": snap.spot,
        "market_date": asof,
        "gex_band": _GEX_BAND,
        "gex_by_strike": _gex_by_strike(snap, g),
        "flow_kind": flow_kind,
        "flow_top": _flow_top(f),
        "chain_band": _CHAIN_BAND,
        "chain_expiry": chain_expiry,
        "chain_dte": (chain_expiry - asof).days if chain_expiry else None,
        "chain_rows": chain_rows,
    }


class MarketDetailLog:
    """The recorder. One instance per process, held by ``TradingLoop`` across cycles.

    Modeled on :class:`tbot.storage.kronos_log.KronosLog`: an in-memory cache of the
    keys already on each day's file, so a long session does not re-read the whole file
    on every cycle; the cache is rebuilt by reading the file back on first use, so a
    restart loses nothing.
    """

    def __init__(self, data_dir: str | os.PathLike[str]) -> None:
        self.root = Path(data_dir) / _DIR
        self._lock = threading.Lock()
        self._keys: dict[Path, set[str]] = {}
        self.torn_lines = 0
        self.write_failures = 0
        self.last_error: str | None = None

    def path_for(self, day: dt.date) -> Path:
        return self.root / f"{day.isoformat()}.jsonl"

    def _fail(self, message: str) -> None:
        self.write_failures += 1
        self.last_error = message
        log.warning("market detail log: %s", message)

    def _read_keys(self, path: Path) -> set[str]:
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return set()
        except OSError as exc:
            self._fail(f"cannot read {path.name}: {exc}")
            return set()
        keys: set[str] = set()
        torn = 0
        for line in raw.decode("utf-8", errors="replace").split("\n"):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                torn += 1
                continue
            if isinstance(rec, dict) and isinstance(rec.get("key"), str):
                keys.add(rec["key"])
            else:
                torn += 1
        self.torn_lines = torn
        return keys

    def record(self, snap: ChainSnapshot | None, prior: ChainSnapshot | None,
               asof: dt.date, *, cycle_s: float | None = None) -> bool:
        """Append one row for this cycle's snapshot, unless its key is already on
        disk. ``True`` when written, ``False`` on a refusal (no snapshot, e.g. a
        cycle that fetched no chain) or a duplicate. Never raises -- CLAUDE.md
        section 6: "a failing stage is recorded and the loop continues."
        """
        if snap is None:
            return False
        try:
            key = snapshot_key(snap, cycle_s=cycle_s)
            payload = market_detail_payload(snap, prior, asof)
        except Exception as exc:                          # never reaches the cycle
            self._fail(f"detail not derivable: {type(exc).__name__}: {exc}")
            return False

        try:
            path = self.path_for(asof)
            rec = {**json_safe(payload), "key": key}
            line = json.dumps(rec, separators=(",", ":"), allow_nan=False) + "\n"
            with self._lock:
                known = self._keys.get(path)
                if known is None:
                    known = self._read_keys(path)
                    self._keys[path] = known
                if key in known:
                    return False
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "ab") as fh:
                    if fh.tell() > 0:
                        with open(path, "rb") as probe:
                            probe.seek(-1, os.SEEK_END)
                            if probe.read(1) != b"\n":
                                fh.write(b"\n")          # isolate a torn last line
                    fh.write(line.encode("utf-8"))
                known.add(key)
            return True
        except Exception as exc:
            self._fail(f"row not written: {type(exc).__name__}: {exc}")
            return False

    def read_day(self, day: dt.date) -> list[dict[str, Any]]:
        """Every row of one Eastern date, in file order. Never raises. No live
        reader calls this yet; it exists for the future reuse the operator asked
        for and is exercised directly by this module's own tests."""
        try:
            with self._lock:
                path = self.path_for(day)
                raw = path.read_bytes()
        except FileNotFoundError:
            return []
        except Exception as exc:
            self._fail(f"day not read: {type(exc).__name__}: {exc}")
            return []
        out: list[dict[str, Any]] = []
        for line in raw.decode("utf-8", errors="replace").split("\n"):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out
