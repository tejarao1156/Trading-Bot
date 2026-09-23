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
BOOK = pathlib.Path(os.path.expanduser("~/.trading-bot/parquet/option_book"))
GUARD = (ROOT / "tests" / "test_a_figure_from_the_live_store_carries_the_"
         "instant_it_was_measured.py")
CHAIN_SUMMARY = "rows of chain_summary in the live store"

# Each check returns True (the refutation stands), False (it does not) or None
# (it could not be checked). None is never folded into False: a check that did
# not run is not a clean result.


def solved_at_is_not_absent(root: pathlib.Path = BOOK) -> bool | None:
    """R claims parse_nasdaq "has not yet" written a row. It has.

    ``src/tbot/data/nasdaq_chain.py`` asserts that EVERY Nasdaq row on disk
    reads back an absent ``greeks_solved_at``, "verified 2026-09-21T01:14Z, the
    column is absent from all five date partitions". That verification used
    ``pyarrow.dataset``, which infers the unified schema from the FIRST
    fragment only -- so a column present only in later files disappears. Read
    per file, the column is there and populated.
    """
    if not os.path.isdir(root):
        print("  no recorded option book -- cannot check")
        return None
    total = carried = nonnull = unreadable = 0
    earliest = None
    for part in sorted(os.listdir(root)):
        pdir = os.path.join(root, part)
        if not os.path.isdir(pdir):
            continue
        for name in sorted(os.listdir(pdir)):
            path = os.path.join(pdir, name)
            try:
                rows = pq.read_metadata(path).num_rows
                if "greeks_solved_at" not in pq.read_schema(path).names:
                    total += rows
                    continue
                col = pq.read_table(
                    path, columns=["greeks_solved_at"]).column(0).to_pylist()
            except Exception:           # a file mid-write, or not parquet
                unreadable += 1
                continue
            total += rows
            carried += len(col)
            hits = [c for c in col if c is not None]
            nonnull += len(hits)
            if hits and earliest is None:
                earliest = name
    print(f"  rows on disk                             {total:>10,}")
    print(f"  rows in files carrying greeks_solved_at  {carried:>10,}")
    print(f"  rows with a NON-NULL greeks_solved_at    {nonnull:>10,}")
    print(f"  files that could not be read             {unreadable:>10,}")
    print(f"  earliest such file: {earliest}")
    if nonnull:
        print("  REFUTED: the docstring says the share is 100% absent and 'stays")
        print("  100% until this code next writes a row, which it has not yet")
        print("  done'. It has. A dataset-level schema read returns a false")
        print("  negative here, and a claim of 100% rests on it.")
        return True
    if unreadable:
        print("  cannot check: no populated greeks_solved_at in the files read,")
        print("  but some files could not be read")
        return None
    print("  NOT REFUTED: every greeks_solved_at on disk reads back absent.")
    return False


def the_guard_is_scoped_to_the_files_it_was_written_beside(
        guard_path: pathlib.Path = GUARD,
        src: pathlib.Path = ROOT / "src") -> bool | None:
    """Widen Block R's own guard to all of ``src`` and see whether it fires.

    Written against a guard exposing ``WATCHED`` (a three-file list) and
    ``CHAIN_SUMMARY_TOTAL``. That guard was rewritten to ``TRACKED_TOTALS`` and
    a derived ``_watched()``, and this raised AttributeError on it. Both shapes
    are read now, and any other is reported as unchecked rather than raising.
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location("guard", guard_path)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)

    flat = getattr(guard, "_flat", None)
    if hasattr(guard, "WATCHED") and hasattr(guard, "CHAIN_SUMMARY_TOTAL"):
        watched = {p.name for p in guard.WATCHED}
        patterns = guard.CHAIN_SUMMARY_TOTAL
    elif (hasattr(guard, "_watched")
          and CHAIN_SUMMARY in getattr(guard, "TRACKED_TOTALS", {})):
        watched = {p.name for p in guard._watched()}
        patterns = guard.TRACKED_TOTALS[CHAIN_SUMMARY]
    else:
        flat = None
    if flat is None:
        print("  guard shape changed; cannot check")
        return None

    wide = [*sorted(src.rglob("*.py"))]
    page = src / "tbot" / "web" / "static" / "index.html"
    if page.is_file():
        wide.append(page)

    totals: dict[str, list[str]] = collections.defaultdict(list)
    for path in wide:
        text = flat(path.read_text())
        for pattern in patterns:
            for m in pattern.finditer(text):
                totals[m.group(1)].append(path.name)
    print(f"  files the shipped guard watches: {len(watched)}")
    print("  totals quoted for ONE table, chain_summary, across all of src:")
    for count, where in sorted(totals.items()):
        print(f"    {count:>7}  {', '.join(sorted(set(where)))}")
    if len(totals) > 1:
        print("  REFUTED: the tree holds more than one total for chain_summary.")
        return True
    print("  NOT REFUTED: across all of src, chain_summary has at most one total.")
    return False


def main() -> int:
    """1 if any refutation stands; 2 if none does but a check could not run;
    0 only when every check ran and none stands."""
    print("== 1. greeks_solved_at is not absent ==")
    a = solved_at_is_not_absent()
    print()
    print("== 2. the stamping guard is scoped to three files ==")
    b = the_guard_is_scoped_to_the_files_it_was_written_beside()
    print()
    standing = sum(v is True for v in (a, b))
    unchecked = sum(v is None for v in (a, b))
    print(f"refutations standing: {standing}   unchecked: {unchecked}")
    if standing:
        return 1
    return 2 if unchecked else 0


if __name__ == "__main__":
    sys.exit(main())
