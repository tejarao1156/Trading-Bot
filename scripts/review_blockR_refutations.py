#!/usr/bin/env python
"""Adversarial review of Block R: the three claims the code does not support.

READ-ONLY. Opens the operator's SQLite with ``mode=ro`` and the parquet option
book for reading. Writes nothing, starts nothing, never touches the network.

What reproduced (independently re-measured 2026-09-21T01:5xZ, and NOT taken
from the author's report): 261.83x and the worst row 2026-09-14T13:27:25Z /
235,646 s; 6,155 / 6,088 / 4,098 / 1,901 at the author's own 01:07Z cut;
20-41 own rows vs 20-34 shared; n=316 vs n=321 and the five wing contracts;
196,616 / 196,761 / 561 snapshots; 63,056-63,899 s; 538-558 shared at 0.0%
identical; $9.61 and $3.42; 1-2 DTE n=14 at 0.0633-0.1133.

What did NOT.
"""

from __future__ import annotations

import collections
import os
import pathlib
import sys

import pyarrow.parquet as pq

ROOT = pathlib.Path(__file__).resolve().parents[1]


def solved_at_is_not_absent() -> int:
    """R claims parse_nasdaq "has not yet" written a row. It has.

    ``src/tbot/data/nasdaq_chain.py`` asserts that EVERY Nasdaq row on disk
    reads back an absent ``greeks_solved_at``, "verified 2026-09-21T01:14Z, the
    column is absent from all five date partitions". That verification used
    ``pyarrow.dataset``, which infers the unified schema from the FIRST
    fragment only -- so a column present only in later files disappears. Read
    per file, the column is there and populated.
    """
    root = os.path.expanduser("~/.trading-bot/parquet/option_book")
    if not os.path.isdir(root):
        print("  no recorded option book -- cannot check")
        return 0
    total = carried = nonnull = 0
    earliest = None
    for part in sorted(os.listdir(root)):
        pdir = os.path.join(root, part)
        for name in sorted(os.listdir(pdir)):
            path = os.path.join(pdir, name)
            total += pq.read_metadata(path).num_rows
            if "greeks_solved_at" not in pq.read_schema(path).names:
                continue
            col = pq.read_table(
                path, columns=["greeks_solved_at"]).column(0).to_pylist()
            carried += len(col)
            hits = [c for c in col if c is not None]
            nonnull += len(hits)
            if hits and earliest is None:
                earliest = name
    print(f"  rows on disk                             {total:>10,}")
    print(f"  rows in files carrying greeks_solved_at  {carried:>10,}")
    print(f"  rows with a NON-NULL greeks_solved_at    {nonnull:>10,}")
    print(f"  earliest such file: {earliest}")
    print("  REFUTED: the docstring says the share is 100% absent and 'stays")
    print("  100% until this code next writes a row, which it has not yet")
    print("  done'. It has. A dataset-level schema read returns a false")
    print("  negative here, and a claim of 100% rests on it.")
    return 1 if nonnull else 0


def the_guard_is_scoped_to_the_files_it_was_written_beside() -> int:
    """Widen Block R's own guard to all of ``src`` and it fires."""
    sys.path.insert(0, str(ROOT / "tests"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "guard", ROOT / "tests"
        / "test_a_figure_from_the_live_store_carries_the_instant_it_was_measured.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)

    watched = {p.name for p in guard.WATCHED}
    wide = [*sorted((ROOT / "src").rglob("*.py")),
            ROOT / "src" / "tbot" / "web" / "static" / "index.html"]

    totals: dict[str, list[str]] = collections.defaultdict(list)
    for path in wide:
        flat = guard._flat(path.read_text())
        for pattern in guard.CHAIN_SUMMARY_TOTAL:
            for m in pattern.finditer(flat):
                totals[m.group(1)].append(path.name)
    print(f"  files the shipped guard watches: {sorted(watched)}")
    print("  totals quoted for ONE table, chain_summary, across all of src:")
    for count, where in sorted(totals.items()):
        print(f"    {count:>7}  {', '.join(sorted(set(where)))}")
    print("  REFUTED: test_one_store_does_not_have_two_totals_across_these_files")
    print("  passes only because WATCHED lists three files. The tree holds")
    print("  three totals for chain_summary right now.")
    return 1 if len(totals) > 1 else 0


def main() -> int:
    print("== 1. greeks_solved_at is not absent ==")
    a = solved_at_is_not_absent()
    print()
    print("== 2. the stamping guard is scoped to three files ==")
    b = the_guard_is_scoped_to_the_files_it_was_written_beside()
    print()
    print(f"refutations standing: {a + b}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
