#!/usr/bin/env python
"""Operator entry for the daily research run: ONE command, after the close.

    ./.venv/bin/python scripts/research_daily.py            # after 16:05 ET on a trading day
    ./.venv/bin/python scripts/research_daily.py --force    # lifts this runner's market-hours
                                                            # refusal only (see below)

Runs, in order, each as a subprocess at ``nice 19`` with a timeout and a recorded outcome:
``replay_entry_arms.py``, ``entry_track.py`` (the closed trips of today and the trading
session before) and ``replay_exit_arms.py``. The ledger is copied once, read-only, into a
temporary directory and every step reads the copy. It writes
``<data_dir>/research_daily/YYYY-MM-DD.json`` and ``latest.json`` (what ``GET
/api/research_daily`` and the Learning tab's panel read). The logic, the rules and the tests
live in ``tbot.research.research_daily``; this file is the command the dead-symbol guard
counts as its caller.

**Exit codes.** 0 the run was written and no step failed (a step with no data, below its
floor or refused is recorded as exactly that, not as a failure); 1 a step failed; 2 the report
could not be written; 3 refused. It refuses 09:20 to 16:05 ET on a weekday: market hours are
for the live bot, and the replay tools keep their own refusal of the trading day, which
``--force`` does not lift.

It is NOT installed, scheduled or called by the bot, and it must not be: it is run by a person
or by the operator's own session, outside market hours. An offline tool, off the trading path.
"""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.research.research_daily import NICE, main

if __name__ == "__main__":
    # The runner's own work (the ledger copy) is niced too; every child inherits or sets it.
    with contextlib.suppress(OSError, AttributeError):
        os.setpriority(os.PRIO_PROCESS, 0, NICE)
    raise SystemExit(main())
