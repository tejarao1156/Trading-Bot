"""`opening_drive`'s own earn-back readiness, made visible (DRIVE-EARN-BACK, 11 Nov 2026).

The operator's own words, this session: "What I did or what I declared .md files for the
question number one, and just make this happen" -- give `opening_drive` (locked out of real
trading since 29 Oct 2026, 32% win rate) a real path to earn its way back, using whatever this
codebase has ALREADY declared for this shape of decision, never a new, one-off scheme.

**The deadlock, found by research, confirmed live.** `opening_drive`'s real-trading gate
(`Application._opening_drive_intents`) computes `earned_confidence` fresh every cycle from
`path_performance[OPENING_DRIVE]` -- there is no separate "earn-back" flag to flip; if fresh
evidence reached it, the strategy would already re-earn its own confidence automatically, by
design. The catch: `path_performance` is built by `tbot.learning.calibration.calibrate` from
`reflections` -- REAL resolved trades only. While `opening_drive` places zero real orders, that
record is frozen at its demotion-day state forever. A genuine deadlock, not a missing feature.

**What is already declared for exactly this question.**
`tbot.learning.tier_promotion.compute_eligibility` -- built for "is a strategy's shadow record
good enough to trust", reading the same shadow-tier evidence store `opening_drive` CAN still
write into while locked out of real trading (confirmed via the OPENING-DRIVE-SHADOW-GAP fix,
9 Nov 2026) -- already carries the right bar (30 trades, 5 trading days, 80% win rate, avg P&L
>= $0, the same bar this repository uses everywhere else to trust a result) and had zero live
callers before this. No new statistic, no new floor invented here. This module never names or
reads that store directly; it only calls `compute_eligibility`, the same discipline every
sibling module under this package already follows (`tests/test_learn_rich_shadow.py` fails the
build if that ever changes).

**What this module does, and does not, do.** `maybe_run_nightly` is a once-a-trading-day,
AFTER-the-close caller of `compute_eligibility` for `opening_drive` -- mirroring
`tbot.shadow_learning.learning.shadow_auto_promotion.maybe_run_nightly`'s own gate pattern exactly (own state
file, same atomic-write idiom; a fifth copy of this project's own "once a day" gate idiom
rather than an import of any of the first four, for the same reason
`shadow_auto_promotion`'s own module docstring already gives for not importing
`parameter_tuner`'s: guaranteeing cross-module reachability never changes is not this module's
job to take on). It writes NOTHING to the real ledger -- no settings row, no order, not even
its own evidence table -- only the small once-a-day state marker every sibling nightly gate
already writes, and returns the live `EligibilitySnapshot` for `Application` to log loudly and
serve read-only on the dashboard. **The only thing that can ever re-arm real trading is a
separate, explicit operator action**: setting `opening_drive_earn_back_override` via
`python -m tbot.storage.config_sync --set`, the same human-run path every other settings change
in this project already goes through -- never auto-applied, never written by this module.

Proven never to reach the live order path, the settings table, or any write beyond its own
state marker: `tests/test_drive_earn_back_cannot_reach_the_live_desk.py`.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from tbot.learning.tier_promotion import EligibilitySnapshot, compute_eligibility
from tbot.market_calendar import ET, session_for

__all__ = ["maybe_run_nightly"]

log = logging.getLogger("tbot")

STRATEGY = "opening_drive"
"""The literal shadow-record signal key / `STRATEGY_TAGS` key -- not imported from
`tbot.shadow_learning.compute.opening_drive`, the same choice `tier_promotion.STRATEGY_TAGS`'s own comment
already explains: a one-word literal identical to the dict key, and importing the proposer
module here would be the heavier, not the safer, choice -- and it keeps this module clear of
`tbot.shadow_learning.compute.opening_drive`, which the live-desk test below checks for directly."""

NIGHTLY_STATE_FILENAME = "drive_earn_back_nightly.json"
"""Lives beside `shadow_auto_promotion_nightly.json` in `config['data_dir']`."""


_NO_DATA_DIR_SAID: set[str] = set()
"""Modules that have already said, in this process, that the configuration has no ``data_dir``. The gate is called every
cycle and a standing fault must not write a line a minute. Tests replace it with a fresh set."""


def _configured_data_dir(config: dict[str, Any]) -> str | os.PathLike[str] | None:
    """The configured data folder, or ``None`` when the configuration has none (DATA-DIR, 21 Nov 2026).

    There is NO fallback to a default folder. ``config.get("data_dir") or Path.home() / ".trading-bot"`` stood here, and a
    configuration with no ``data_dir`` (a test, a probe) wrote the once-a-day marker into the LIVE data folder (join note
    N5 of W2-RECORDS: a file appeared in ``~/.trading-bot/`` at 14:29 ET on 21 Nov). With none, the pass is not run, nothing
    is read or written, and ONE error per process says so. A built bot always has the key: ``load_config`` derives its ledger
    path from it.
    """
    data_dir = config.get("data_dir")
    if isinstance(data_dir, (str, os.PathLike)) and str(data_dir):
        return data_dir
    if "drive_earn_back" not in _NO_DATA_DIR_SAID:
        _NO_DATA_DIR_SAID.add("drive_earn_back")
        log.error("drive_earn_back: the configuration has no data_dir; the nightly pass is not run and nothing is written "
                  "(there is no fallback to a default folder: the marker follows the configured data directory only)")
    return None


def _nightly_state_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / NIGHTLY_STATE_FILENAME


def last_nightly_run_date(data_dir: str | Path) -> dt.date | None:
    """The trading date this module last ran a pass on, or ``None`` for "never" and for
    anything unreadable -- fail OPEN, same as every sibling nightly gate: a duplicate pass
    here is harmless, since this module writes nothing but its own evidence-free readiness
    read."""
    path = _nightly_state_path(data_dir)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text())
        return dt.date.fromisoformat(raw["last_run_date"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("drive-earn-back nightly state at %s unreadable (%s); treating as not "
                   "yet run today", path, exc)
        return None


def _mark_nightly_run(data_dir: str | Path, day: dt.date) -> None:
    """Atomic write: a temp file in the same directory, then a rename."""
    path = _nightly_state_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump({"last_run_date": day.isoformat()}, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def maybe_run_nightly(conn: sqlite3.Connection, config: dict[str, Any], *,
                      now: dt.datetime) -> EligibilitySnapshot | None:
    """Once a trading day, after that day's close, compute and return `opening_drive`'s real
    eligibility snapshot -- or `None` when it is not due yet (before close, or already run
    today), never a failure.

    Called from `Application._run_drive_earn_back_nightly`, which logs the result loudly and
    nothing more. Writes no settings row, no order, no evidence table -- only the once-a-day
    state marker every sibling nightly gate already writes.
    """
    if now.tzinfo is None:
        raise ValueError("maybe_run_nightly: now must be tz-aware")
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None or now < session.close:
        return None
    data_dir = _configured_data_dir(config)
    if data_dir is None:
        return None
    if last_nightly_run_date(data_dir) == local.date():
        return None
    snapshot = compute_eligibility(conn, STRATEGY, now=now)
    _mark_nightly_run(data_dir, local.date())
    return snapshot
