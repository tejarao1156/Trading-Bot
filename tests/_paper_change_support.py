"""The 14 seed ids of the paper-change table (G0 of the 5 Dec 2026 removal, plan X12).

The older checks of the table (``tests/test_evening_arms_claude_md_entry.py``, ``tests/test_paper_changes.py`` and
``tests/test_evening_arms_fix_round_1_part_b.py``) are limited to these 14 rows, so that a row the removal adds (pending, then stamped) does not fail a check that
was written for the 14. The checks of the whole table live in ``tests/test_paper_change_rows.py``. This file is kept in its G0 form.
"""
from __future__ import annotations

SEED_IDS = (
    "held-watch-act", "same-day-sale+r7-off", "exact-edge", "entry-read+r22+held-through-pause", "held-keep-trying", "stop-15", "profit-floor",
    "close-sale-stale+stop-count-off", "floor-level-5", "stop-10+close-sale-extension", "more-warm-batches", "stop-2readings", "first-entry-20",
    "build-id-token",
)
"""The 14 rows of the table at ``34d2eecf``, in table order."""
