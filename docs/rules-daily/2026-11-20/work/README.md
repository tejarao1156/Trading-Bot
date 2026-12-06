# Work scripts of the 20 Nov 2026 rule review

Kept as the record of how the figures in `../../2026-11-20.md` were computed. They read the live ledger read-only
(`mode=ro`, `PRAGMA query_only=ON`). `replay_full*.py`, `dirflips.py` and `odbuckets.py` import helpers that stayed in the
session's scratch folder (shown as `<scratchpad>/...`), so they do not run from here as they are. They are stored as `.py.txt` so the repo's `ruff check` does not lint them.
