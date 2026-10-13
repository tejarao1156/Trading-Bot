#!/usr/bin/env python
"""The premium of each position in the minutes after its fill, from the recorded book.

An **analysis tool, off the trading path**. For every entry it reads from the
bot's own recorded option book (``parquet_dir``) the bid, ask and mid of that
contract at each minute after the fill, as-of joined on the instant each quote
was true, against the fill price, so an exit can be judged on what the premium
did and not only on the one price it sold at. Nothing here is a live fill.
It builds no broker client, reaches no network, calls no model, and places,
cancels, amends and previews nothing. The ledger, when entries come from it, is
opened ``mode=ro``.

    python scripts/entry_track.py --entries ~/.trading-bot/tbot.sqlite3 \\
        --book-dir ~/.trading-bot/parquet --out ~/.trading-bot/entry_track
    python scripts/entry_track.py --entries entries.json --book-dir DIR --out DIR --minutes 60

``--entries`` is the ledger's SQLite file (its closed round trips, read through
the pairing ``/api/trades`` serves from) or a JSON list of ``{occ_symbol,
opened_at, entry_price, quantity?, venue?}``. It is the same entry point as
``python -m tbot.research.entry_track``; the logic, and every rule about gaps,
sources and clocks, is in :mod:`tbot.research.entry_track`.

**The four things.** Writer of its input: the option-book recorder, once per
cycle (about 60 s), and the ledger. Reader of its output: a person reading the
text table or the JSONL; nothing schedules it and nothing reads it. Across a
restart: stateless, the output is rebuilt from the recorded book and replaces
its own files by name. Per venue: every entry carries its venue and the tier of
its fill, and a track carries the book source and tier of each quote.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.research.entry_track import main

if __name__ == "__main__":
    raise SystemExit(main())
