"""The human-approved Apply/Reject path for `long_term`'s own parameter-tuner proposals
(LLM-CONSOLE Feature 7, 14 Nov 2026), reusing the SAME validated write
`tbot.storage.config_sync.apply_tuned_row` already provides, never a second, divergent write
path -- mirroring `tbot.shadow_learning.learning.shadow_auto_promotion`'s own write flow
(staleness check, `apply_row` injected rather than imported, `bump_parameter_version` on a
real apply) but triggered by ONE human click on ONE `(strategy, key)`, never a nightly sweep,
and only ever for `long_term` -- the one strategy `shadow_auto_promotion` itself refuses to
touch (CLAUDE.md section 5's own "long_term exclusion").

**Why `long_term` needed a separate mechanism at all.** `shadow_auto_promotion` auto-applies
a shadow strategy's proposal with no human approval once it clears a 5-trade floor; `long_term`
places real paper orders, so CLAUDE.md deliberately keeps its own promotion a human decision.
Before this module, that meant an operator typing a `config_sync --set` command by hand after
reading `/api/parameter_proposals` and the council board separately -- this module is the
button that replaces the hand-typed command, not a new way to change what gets approved.

**Why this is a new module, not a function added to `tbot.learning.parameter_tuner`.**
`parameter_tuner` is structurally "propose, never apply"
(`tests/test_parameter_tuner_cannot_reach_the_live_desk.py`): it must never import
`tbot.storage.config_sync` and its own source text must contain no settings-table write SQL.
Adding an apply path there would break that invariant for the whole module. This module keeps
the identical write-free discipline at the SOURCE level -- it, too, never imports
`config_sync` -- by taking `apply_row` as a parameter exactly as `shadow_auto_promotion`
already does, so the live write path still lives in exactly one place.

**The Apply gate (LEARNING-LOOP T3.6, 17 Nov 2026; decision P5, accepted with the answer
"Accept all recommended").** Apply now also refuses unless the nightly rule loop's database holds
an APPROVED promotion for exactly this ``(key, value)`` whose run completed
(``tbot.learning.rule_loop_door``). **With today's code no approved promotion can match an Apply,
so Apply refuses every ``long_term`` proposal.** This function takes only the keys in
``tier_promotion.TUNABLE_KEYS["long_term"]`` (``long_term_stop_fraction``,
``long_term_take_profit_fraction``, ``long_term_target_dte``). A rule's ``paper_setting`` may hold
only ``tbot.shadow_learning.rules.vocabulary.PAPER_SETTING_KEYS`` (``long_term_min_dte``,
``long_term_max_dte``, ``long_term_max_fires_per_day``). The two lists do not meet, and each
changes only by a reviewed code change (decision P27, decided 17 Nov 2026: keep as built; review
finding F1;
``tests/test_the_gate_was_said_to_open_once_a_rule_passed_while_no_rule_can_carry_an_apply_key.py``
fails if they ever do). Dismiss is never gated: it writes no setting. The gate sits between the
dismiss branch and ``apply_row``, reads the loop database read-only before and outside any write
lock, and is lifted only by ``config["rule_promotion_gate_enabled"] is False`` (CLAUDE.md section
7, 17 Nov 2026 entry). This module imports nothing of the rules package, ``config_sync`` or the
order path directly. Through ``tier_promotion`` and ``parameter_tuner`` it loads the risk layer,
``tbot.broker.base``, ``tbot.engine`` and ``tbot.paper_trading.risk`` for shared types, as it did
before the gate; it calls no order function.

WRITER / CYCLE: one HTTP request, `POST /api/long_term/council_proposals/<key>/apply` or
`.../dismiss` (`tbot.web.api`), at most once per resolved `(strategy, key, proposed_value)` --
idempotent by construction, enforced twice (checked before any write, and backstopped by
`long_term_proposal_resolution`'s own unique index).
READER / VISIBLE: `GET /api/llm_console` (the Console's own merge) and the endpoint's own
response.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from tbot.learning import tier_promotion
from tbot.learning.parameter_tuner import proposal_rows
from tbot.learning.rule_loop_door import check_approved_promotion
from tbot.market_calendar import ET
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = [
    "GATE_SWITCH",
    "ApplyRowFn",
    "Refused",
    "Resolved",
    "resolution_for",
    "resolve_proposal",
]

GATE_SWITCH = "rule_promotion_gate_enabled"
"""The configuration key that lifts the Apply gate when it is exactly ``False``. A missing key,
``None``, ``0`` or a string leaves the gate ON: only a deliberate boolean turns a restriction
off (``tbot.config``, ``rule_promotion_gate_enabled``)."""

_STRATEGY = "long_term"
"""The one strategy this module may ever touch -- never a parameter, by construction: see
the module docstring for why `long_term` is the only strategy that needs this path at all."""

ApplyRowFn = Callable[[str, Any, str], Any]
"""`fn(key, value, note) -> AppliedRow` (`tbot.storage.config_sync.AppliedRow`): writes ONE
settings row the exact way `--set` does. Taken as a parameter, never imported and called
directly against a hand-built table -- the identical shape
`shadow_auto_promotion.ApplyRowFn` already uses, so a test can supply a fake and the live
process supplies a closure built in `app.build()` over the real `ConfigTable`."""


@dataclass(frozen=True, slots=True)
class Resolved:
    """One proposal this module actually resolved, applied or dismissed alike."""

    strategy: str
    key: str
    outcome: str                  # 'applied' | 'dismissed'
    old_value: float | None
    new_value: float
    resolved_at: dt.datetime


@dataclass(frozen=True, slots=True)
class Refused:
    """Why nothing happened for this `(strategy, key)` -- stated, never silent (CLAUDE.md
    section 2: unknown is not zero, and a refusal is not a non-event)."""

    key: str
    reason: str


def resolution_for(conn: sqlite3.Connection, strategy: str, key: str,
                   proposed_value: float) -> str | None:
    """The outcome ('applied'/'dismissed') already recorded for this EXACT
    `(strategy, key, proposed_value)`, or `None` if it has never been resolved. A different
    `proposed_value` for the same key is a different proposal and reads back `None` here,
    never blocked by an older resolution's own history."""
    row = conn.execute(
        "SELECT outcome FROM long_term_proposal_resolution "
        "WHERE strategy = ? AND key = ? AND proposed_value = ?",
        (strategy, key, proposed_value)).fetchone()
    return row[0] if row is not None else None


def _record_resolution(conn: sqlite3.Connection, *, strategy: str, key: str,
                       proposed_value: float, outcome: str, resolved_at: dt.datetime) -> None:
    recorded_at = dt.datetime.now(dt.UTC).isoformat()
    with write_lock():
        conn.execute(
            "INSERT INTO long_term_proposal_resolution "
            "(strategy, key, proposed_value, outcome, resolved_at, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (strategy, key, proposed_value, outcome,
             resolved_at.astimezone(dt.UTC).isoformat(), recorded_at))
        conn.commit()


def _proposal_row(conn: sqlite3.Connection, strategy: str, key: str) -> sqlite3.Row | None:
    for row in proposal_rows(conn):
        if row["strategy"] == strategy and row["key"] == key:
            return row
    return None


def resolve_proposal(conn: sqlite3.Connection, key: str, action: str, *,
                     config: Mapping[str, Any], apply_row: ApplyRowFn,
                     now: dt.datetime) -> Resolved | Refused:
    """Apply or dismiss `long_term`'s own live proposal for `key`, exactly once.

    1. `key` must be one of `long_term`'s own whitelisted tunable keys
       (`tier_promotion.TUNABLE_KEYS["long_term"]`) -- never an arbitrary settings key.
    2. A live, `status='proposed'` row must exist for `(long_term, key)` -- an insufficient or
       missing proposal is refused the same way.
    3. This exact `(strategy, key, proposed_value)` must not already be resolved
       (`resolution_for`) -- idempotent: a double-click or a retried request is a refused
       no-op, never a second write or a second resolution row.
    4. The live value `config` reads for `key` right now must still match the proposal's own
       recorded `current_value` -- a mismatch means something (very possibly a human) has
       already changed this key since the proposal was computed, and applying over that would
       silently clobber an unrelated change; refused and stated, never applied anyway.

    5. (Apply only; LEARNING-LOOP T3.6) the rule loop's database must hold an approved
       promotion for this exact ``(key, value)`` (:func:`tbot.learning.rule_loop_door.
       check_approved_promotion`), unless ``config["rule_promotion_gate_enabled"] is False``.
       A missing, locked, unreadable or wrong-schema file is a refusal with its reason. The
       file is opened before ``_record_resolution`` takes the write lock and outside it, and a
       refusal here writes nothing and bumps nothing: the proposal stays live.

    On `action="dismiss"`: records `'dismissed'`, writes nothing to the settings table.
    On `action="apply"`: writes the settings row through `apply_row`, bumps `long_term`'s own
    parameter version (`tier_promotion.bump_parameter_version`, resetting its learning window,
    the same A4 fix every other promotion path already gets), records `'applied'`, and logs a
    `log.warning` line naming the key, the old and new values, and that a human approved the
    write. A refused settings write bumps nothing and records nothing -- the proposal stays
    live for the operator to retry.
    """
    if action not in ("apply", "dismiss"):
        raise ValueError(f"action must be 'apply' or 'dismiss', got {action!r}")

    if key not in tier_promotion.TUNABLE_KEYS.get(_STRATEGY, ()):
        return Refused(key, f"{key!r} is not one of {_STRATEGY}'s own tunable keys")

    row = _proposal_row(conn, _STRATEGY, key)
    if row is None or row["status"] != "proposed" or row["proposed_value"] is None:
        return Refused(key, "no live proposal is on record for this key")

    proposed_value = float(row["proposed_value"])
    current_raw = row["current_value"]
    proposal_current_value = float(current_raw) if current_raw is not None else None

    if resolution_for(conn, _STRATEGY, key, proposed_value) is not None:
        return Refused(key, "this exact proposal has already been resolved")

    live_raw = config.get(key)
    try:
        live_value = float(live_raw)
    except (TypeError, ValueError):
        return Refused(key, f"the live configuration value {live_raw!r} for {key!r} is not "
                            f"a number")

    if (proposal_current_value is not None
            and not math.isclose(live_value, proposal_current_value, rel_tol=1e-9,
                                 abs_tol=1e-9)):
        return Refused(
            key, f"the live value ({live_value}) has moved since this proposal was computed "
                f"against {proposal_current_value}; something else has already changed this "
                f"key, so it is refused rather than overwritten")

    if action == "dismiss":
        _record_resolution(conn, strategy=_STRATEGY, key=key, proposed_value=proposed_value,
                           outcome="dismissed", resolved_at=now)
        log.warning("LLM-CONSOLE: %s.%s's proposal (%s -> %s) was dismissed by the operator "
                   "via the dashboard.", _STRATEGY, key, live_value, proposed_value)
        return Resolved(_STRATEGY, key, "dismissed", live_value, proposed_value, now)

    if config.get(GATE_SWITCH, True) is False:
        log.warning("LLM-CONSOLE APPLY for %s.%s is NOT checked against the rule loop: %s is "
                    "false (the Apply gate is lifted).", _STRATEGY, key, GATE_SWITCH)
    else:
        promotion = check_approved_promotion(config.get("data_dir"), key, proposed_value)
        if not promotion.ok:
            log.warning("LLM-CONSOLE APPLY refused for %s.%s by the rule-promotion gate: %s",
                        _STRATEGY, key, promotion.reason)
            return Refused(
                key, f"Apply needs an approved rule-loop promotion for {key} = "
                     f"{proposed_value!r} (LEARNING-LOOP T3.6): {promotion.reason}")
        log.info("LLM-CONSOLE APPLY for %s.%s passed the rule-promotion gate: %s", _STRATEGY,
                 key, promotion.reason)

    note = (f"llm-console-apply: {_STRATEGY}.{key} {live_value!r} -> {proposed_value!r}, "
           f"operator-approved via the dashboard, {now.astimezone(ET).date().isoformat()}")
    applied_row = apply_row(key, proposed_value, note)
    if not getattr(applied_row, "written", False):
        problems = list(getattr(applied_row, "problems", ()) or ())
        reason = "; ".join(problems) or "unknown reason"
        log.warning("LLM-CONSOLE APPLY refused for %s.%s: %s", _STRATEGY, key, reason)
        return Refused(key, f"the settings write was refused: {reason}")

    version = tier_promotion.bump_parameter_version(
        conn, _STRATEGY, now=now,
        reason=f"operator-approved console apply: {key} {live_value!r} -> {proposed_value!r}")
    _record_resolution(conn, strategy=_STRATEGY, key=key, proposed_value=proposed_value,
                       outcome="applied", resolved_at=now)
    log.warning(
        "LLM-CONSOLE APPLY: %s.%s changed from %s to %s, operator-approved via the dashboard "
        "(parameter version now %d). Rollback: set the key back by hand with "
        "`python -m tbot.storage.config_sync --set %s <old value>`.",
        _STRATEGY, key, live_value, proposed_value, version, key)
    return Resolved(_STRATEGY, key, "applied", live_value, proposed_value, now)
