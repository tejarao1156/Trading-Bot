#!/usr/bin/env python
"""Operator entry for the replay tier. The logic, the tests and the rules live in
``tbot.research.replay_tier``; this is only the command the dead-symbol guard counts as
its caller, the way ``scripts/historical_event_study.py`` is the event study's.

    python scripts/replay_tier.py --register --registry FILE
    python scripts/replay_tier.py --registry FILE --bars-dir DIR --out FILE

``python -m tbot.research.replay_tier`` runs the same ``main``. An offline research tool, off
the trading path: it reads bar CSVs, a registry and a registration log, and writes two files.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.research.replay_tier import main

if __name__ == "__main__":
    raise SystemExit(main())
