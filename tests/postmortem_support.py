"""Shared builders for the trade post-mortem tests (not collected: no ``test_`` prefix).

The numbers are REAL: ``postmortem_golden_trades.json`` is 11 closed Webull
trades from 28-29 Sep 2026 with the book rows at both fills and every expected
leg to the cent, and ``postmortem_edge_cases.json`` is trade #1 plus eleven
one-change variants of it and one real call. Both came from the research
prototype (reconciled to the ledger's own net, -$56.32 over the 11 trades).
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import pathlib

import pyarrow as pa
import pyarrow.parquet as pq

from tbot.learning.postmortem import BookRow, Fill, PostMortem, explain
from tbot.market_calendar import ET
from tbot.storage.option_book import DIR_NAME, SCHEMA

FIXTURES = pathlib.Path(__file__).parent / "fixtures"

# fixture leg name -> PostMortem field
LEGS = {"delta": "move_usd", "theta": "decay_usd", "vega": "volatility_usd",
        "spread": "spread_usd", "fill_vs_touch": "venue_fill_usd"}


def golden() -> list[dict]:
    return json.loads((FIXTURES / "postmortem_golden_trades.json").read_text())["trades"]


def edge_cases() -> list[dict]:
    return json.loads((FIXTURES / "postmortem_edge_cases.json").read_text())["cases"]


def baseline() -> dict:
    """Trade #1 unchanged, as a mutable case dict."""
    return copy.deepcopy(next(c for c in edge_cases() if c["name"] == "baseline"))


def when(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text)


def book_row(d: dict) -> BookRow:
    d = dict(d)
    for key in ("snapshot_ts", "quoted_at", "ingest_ts"):
        if d.get(key) is not None:
            d[key] = when(d[key])
    return BookRow(**d)


def fill(d: dict) -> Fill:
    return Fill(price=d["price"], fees=d["fees"], at=when(d["at"]))


def run(case: dict, **kw) -> PostMortem:
    """``explain`` on a case or a golden trade (both carry the same input keys)."""
    return explain(quantity=case.get("quantity", 1), entry=fill(case["entry_fill"]),
                   exit=fill(case["exit_fill"]), e=book_row(case["entry_row"]),
                   x=book_row(case["exit_row"]), **kw)


def shifted(stamp: str, seconds: float) -> str:
    return (when(stamp) + dt.timedelta(seconds=seconds)).isoformat()


# ------------------------------------------------------------------ a recorded book on disk
_BOOK_COLUMNS = ["snapshot_key", "recorded_at", "occ_symbol", "snapshot_ts", "quoted_at",
                 "ingest_ts", "bid", "ask", "mid", "iv", "delta", "gamma", "theta", "vega",
                 "underlying_last", "source", "iv_known", "vega_known"]


def write_book(root, rows: list[dict]) -> list[pathlib.Path]:
    """One parquet part per row, in the directory of its EASTERN market date."""
    root = pathlib.Path(root)
    paths = []
    for i, row in enumerate(rows):
        row = dict(row)
        for key in ("snapshot_ts", "quoted_at", "ingest_ts"):
            if isinstance(row.get(key), str):
                row[key] = when(row[key])
        row.setdefault("snapshot_key", f"snap-{i}-{row['snapshot_ts'].isoformat()}")
        row.setdefault("recorded_at", row.get("ingest_ts") or row["snapshot_ts"])
        day = row["snapshot_ts"].astimezone(ET).date()
        folder = root / DIR_NAME / f"date={day.isoformat()}"
        folder.mkdir(parents=True, exist_ok=True)
        table = pa.table({k: [row.get(k)] for k in _BOOK_COLUMNS},
                         schema=pa.schema([SCHEMA.field(n) for n in _BOOK_COLUMNS]))
        path = folder / f"part-{i}-{row['snapshot_key'].replace(':', '')[:40]}.parquet"
        pq.write_table(table, path)
        paths.append(path)
    return paths


def later_row(row: dict, seconds: float = 61.0) -> dict:
    """The next minute's snapshot of the same contract: what makes the book 'caught up'."""
    out = dict(row)
    for key in ("snapshot_ts", "quoted_at", "ingest_ts"):
        out[key] = shifted(row[key], seconds)
    return out
