"""The freeze file: which shadow strategies are "frozen for promotion" (DR-LEARN, 22 Nov 2026). READ ONLY, fails closed.

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:13:07 "1. we asked to ignore 5 min check right we went
on with 7 to 8 per min. and yes" (the "yes" answers line 68 of the plan: while daily tuning runs, a shadow strategy cannot be
promoted; to promote it, its rules are frozen first); 14:27:47 "advice on all" (question six: a freeze only by the operator command
`scripts/review_freeze.py`, with his words; question seven: while any strategy is frozen, `shadow_auto_promotion_enabled` false is
LISTED for his one-row yes and never written by the review).

**Why.** Promotion needs 30 trades over 5 days with a win rate of 80% and an average of zero or better, on the window since the
strategy's latest `strategy_parameter_version` (`tier_promotion.compute_eligibility`). Every step of the review that sets a tunable key
bumps that version, so a strategy stepped each evening can never show 30 trades over 5 days on one version.

**The file** is `<data_dir>/rules-daily/promotion_freeze.json`::

    {"schema": 1, "frozen": {"<strategy>": {"frozen_at": ISO, "version_at_freeze": N, "version_started_at": ISO | null,
                                            "words": "<his words>", "by": "operator"}}}

It is written ONLY by `scripts/review_freeze.py` (an operator command, dry run by default). The review (`scripts/daily_rule_review.py`)
and the applier (`scripts/apply_shadow_step.py`) only read it, through this module. **A file that exists and cannot be read or parsed
freezes every shadow strategy** (unknown is not "not frozen"). A file that does not exist freezes nothing.

This module imports nothing of the bot. It does not write.
"""
from __future__ import annotations

import datetime as dt
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["FREEZE_NAME", "SCHEMA", "Freeze", "FreezeEntry", "freeze_path", "parse_freeze", "read_freeze"]

FREEZE_NAME = "promotion_freeze.json"
SCHEMA = 1


@dataclass(frozen=True, slots=True)
class FreezeEntry:
    strategy: str
    frozen_at: dt.datetime | None
    version_at_freeze: int | None
    version_started_at: dt.datetime | None
    words: str
    by: str


@dataclass(frozen=True, slots=True)
class Freeze:
    """What the file says. ``unreadable`` is set (with the reason) when the file exists and could not be read: every shadow strategy is
    then frozen for the evening (:meth:`reason_for`)."""

    entries: Mapping[str, FreezeEntry] = field(default_factory=dict)
    unreadable: str | None = None
    path: str = ""

    def entry(self, strategy: str) -> FreezeEntry | None:
        return self.entries.get(strategy)

    def reason_for(self, strategy: str) -> str | None:
        """The reason ``strategy`` gets no step this evening, or ``None`` when it is not frozen."""
        if self.unreadable is not None:
            return (f"the freeze file could not be read ({self.unreadable}), so no shadow strategy is stepped this evening: unknown is "
                    "not \"not frozen\"")
        entry = self.entries.get(strategy)
        if entry is None:
            return None
        when = "an unknown time" if entry.frozen_at is None else f"{entry.frozen_at:%a %d %b %Y %H:%M} ET"
        version = "an unknown version" if entry.version_at_freeze is None else f"version {entry.version_at_freeze}"
        return f"frozen for promotion since {when} at {version}: the review computes its evidence and applies no step"

    @property
    def any_frozen(self) -> bool:
        return self.unreadable is not None or bool(self.entries)


def freeze_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "rules-daily" / FREEZE_NAME


def _when(raw: Any) -> dt.datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        at = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


def parse_freeze(text: str) -> Freeze:
    """Parse the file's text. Any fault (not JSON, not an object, the wrong schema, a strategy that is not an object, a version that is
    not a whole number) is ``unreadable``: never a partial reading."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        return Freeze(unreadable=f"not JSON: {exc}")
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("frozen"), dict):
        return Freeze(unreadable=f"not a schema-{SCHEMA} freeze file")
    entries: dict[str, FreezeEntry] = {}
    for strategy, raw in data["frozen"].items():
        if not isinstance(strategy, str) or not isinstance(raw, dict):
            return Freeze(unreadable="a frozen strategy is not an object")
        version = raw.get("version_at_freeze")
        if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
            return Freeze(unreadable=f"the version of {strategy} is not a whole number")
        entries[strategy] = FreezeEntry(strategy, _when(raw.get("frozen_at")), version, _when(raw.get("version_started_at")),
                                        str(raw.get("words") or ""), str(raw.get("by") or ""))
    return Freeze(entries)


def read_freeze(data_dir: str | Path | None) -> Freeze:
    """Read the freeze file of ``data_dir``. No folder given: nothing is frozen and nothing is guessed (a caller that has no data
    folder has no ledger to step either). A missing file freezes nothing; an unreadable one freezes every shadow strategy."""
    if data_dir is None or str(data_dir).strip() == "":
        return Freeze()
    path = freeze_path(data_dir)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Freeze(path=str(path))
    except (OSError, UnicodeDecodeError) as exc:
        return Freeze(unreadable=f"{type(exc).__name__}", path=str(path))
    out = parse_freeze(text)
    return Freeze(out.entries, out.unreadable, str(path))
