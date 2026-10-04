"""Recorded data -> the real objects the decision path reads. Read-only on every recorded file.

* snapshots: ``<data dir>/parquet/option_book`` (the Webull chain recorder's research band:
  |delta| 0.02-0.70, dte<=60) -> ``tbot.data.chain.ChainSnapshot`` / ``OptionQuote``, one source per snapshot.
* bars: ``<data dir>/bars/webull-<date>.jsonl`` -> ``tbot.data.bars.Bar`` (final minute bars).

Nothing here writes anywhere. The data directory is a parameter (``--data-dir`` on the command line), not a
constant: the live one is only ever read.
"""
from __future__ import annotations

import collections
import datetime as dt
import glob
import json
import math
import pathlib
import sys
from dataclasses import dataclass

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))

import pyarrow.parquet as pq

from tbot.data.bars import Bar
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.storage.option_book import SCHEMA

UTC = dt.UTC


def book_root(data_dir) -> pathlib.Path:
    return pathlib.Path(data_dir) / "parquet" / "option_book"


def bars_dir(data_dir) -> pathlib.Path:
    return pathlib.Path(data_dir) / "bars"


def _f(v, default=float("nan")):
    if v is None:
        return default
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


def _fs(s):
    """``field=source;field=source`` -> a sorted tuple of pairs (empty on a primary book)."""
    if not s:
        return ()
    out = []
    for part in str(s).split(";"):
        if "=" in part:
            a, b = part.split("=", 1)
            out.append((a, b))
    return tuple(sorted(out))


@dataclass
class Rec:
    key: str
    ingest: dt.datetime
    snapshot_ts: dt.datetime
    rows: list[dict]
    meta: dict


def load_recs(day: dt.date, lo=(9, 0), hi=(10, 5), *, root) -> list[Rec]:
    """Every recorded snapshot whose INGEST time lies in [lo, hi) Eastern, oldest first.

    ``root`` is the option-book folder (``book_root(data_dir)``). A snapshot whose rows come from more than
    one source is refused whole (never mix sources inside one snapshot), on stderr.
    """
    a = dt.datetime.combine(day, dt.time(*lo), tzinfo=ET).astimezone(UTC)
    b = dt.datetime.combine(day, dt.time(*hi), tzinfo=ET).astimezone(UTC)
    by_key: dict[str, dict[str, tuple]] = collections.defaultdict(dict)   # key -> occ -> (recorded_at, row)
    for f in sorted(glob.glob(f"{glob.escape(str(root))}/date={day}/*.parquet")):
        try:
            t = pq.read_table(f, schema=SCHEMA, filters=[("ingest_ts", ">=", a), ("ingest_ts", "<", b)])
        except Exception as exc:
            print("UNREADABLE", f, exc, file=sys.stderr)
            continue
        if not t.num_rows:
            continue
        d = t.to_pydict()
        names = list(d)
        for i in range(t.num_rows):
            row = {n: d[n][i] for n in names}
            cur = by_key[row["snapshot_key"]].get(row["occ_symbol"])
            if cur is None or (row["recorded_at"] is not None and (cur[0] is None or row["recorded_at"] > cur[0])):
                by_key[row["snapshot_key"]][row["occ_symbol"]] = (row["recorded_at"], row)
    recs: list[Rec] = []
    for key, occs in by_key.items():
        rows = [r for _, r in occs.values()]
        sources = {r["source"] for r in rows}
        if len(sources) != 1:
            print("MIXED SOURCES, refused whole:", key, sources, file=sys.stderr)
            continue
        r0 = rows[0]
        recs.append(Rec(key=key, ingest=r0["ingest_ts"].astimezone(UTC), snapshot_ts=r0["snapshot_ts"].astimezone(UTC),
                        rows=rows, meta={"source": r0["source"], "publisher_stamped": bool(r0["publisher_stamped"]),
                                         "assumed_delay_s": r0["assumed_delay_s"], "data_age_s": r0["data_age_s"],
                                         "spot": r0["spot"], "underlying_last": r0["underlying_last"],
                                         "underlying_realtime": r0["underlying_realtime"],
                                         "greeks_source": r0["greeks_source"], "market_date": r0["market_date"]}))
    recs.sort(key=lambda r: (r.ingest, r.key))
    return recs


def to_quote(r: dict) -> OptionQuote:
    nan = float("nan")
    oi = r["open_interest"]
    return OptionQuote(
        occ_symbol=r["occ_symbol"], root=r["root"], expiry=r["expiry"], right=r["right"], strike=float(r["strike"]),
        bid=_f(r["bid"]), ask=_f(r["ask"]),
        bid_size=None if r["bid_size"] is None else float(r["bid_size"]),
        ask_size=None if r["ask_size"] is None else float(r["ask_size"]),
        last=_f(r["last"], 0.0), volume=_f(r["volume"], 0.0), open_interest=_f(oi, 0.0),
        iv=_f(r["iv"], 0.0), delta=_f(r["delta"], nan), gamma=_f(r["gamma"], 0.0),
        theta=_f(r["theta"], nan), vega=_f(r["vega"], 0.0),
        volume_known=bool(r["volume_known"]) if r["volume_known"] is not None else True,
        open_interest_known=bool(r["open_interest_known"]) if r["open_interest_known"] is not None else True,
        iv_known=bool(r["iv_known"]) if r["iv_known"] is not None else True,
        vega_known=bool(r["vega_known"]) if r["vega_known"] is not None else True,
        last_trade_at=r["last_trade_at"], quoted_at=r["quoted_at"], field_sources=_fs(r["field_sources"]),
    )


def to_snapshot(rec: Rec) -> ChainSnapshot:
    m = rec.meta
    quotes = [to_quote(r) for r in rec.rows]
    stamped = m["publisher_stamped"]
    return ChainSnapshot(
        source=m["source"], snapshot_ts=rec.snapshot_ts, ingest_ts=rec.ingest, spot=float(m["spot"]),
        quotes=quotes, publisher_stamped=stamped,
        assumed_delay_s=0.0 if m["assumed_delay_s"] is None else float(m["assumed_delay_s"]),
        # INFERRED (I): the parquet has no age_basis column. Every recorded Webull book is publisher-stamped, which the
        # builder labels "measured_stamps"; the service log prints that label on every shipped book.
        age_basis="measured_stamps" if stamped else "declared_delay",
        underlying_last=None if m["underlying_last"] is None else float(m["underlying_last"]),
        underlying_last_ts=None,          # not recorded
        underlying_realtime=m["underlying_realtime"],
        greeks_source=m["greeks_source"] or "vendor",
    )


# ------------------------------------------------------------------ bars
def load_bars(day: dt.date, *, directory) -> list[Bar]:
    """The final one-minute bars the bar book recorded for ``day`` (the newest version of each minute).

    A day with no bar file returns ``[]``: that is a real, documented morning (28 Sep 2026 has no morning
    bars) and the engine refuses on it. The caller says so aloud; this function never invents a bar.
    """
    path = pathlib.Path(directory) / f"webull-{day}.jsonl"
    if not path.exists():
        return []
    newest: dict[dt.datetime, dict] = {}
    with open(path) as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("kind") != "version" or r.get("interval") != "1m":
                continue
            ts = dt.datetime.fromisoformat(r["bar_ts"]).astimezone(ET)
            cur = newest.get(ts)
            if cur is None or r["first_seen"] >= cur["first_seen"]:
                newest[ts] = r
    return [Bar(ts, r["o"], r["h"], r["l"], r["c"], r["v"]) for ts, r in sorted(newest.items())]
