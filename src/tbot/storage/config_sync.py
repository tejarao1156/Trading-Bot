"""Making a changed default reach the running bot, or say why it did not.

``ConfigTable`` has the last word on every setting the host's environment does
not set. ``app.py`` reads the built-in defaults, overlays the environment, and
then merges the settings table over them, except that a key the environment sets
keeps the variable's value (:func:`apply_overlay`). So a row in ``bot_config``
outranks a default in ``config.py``, and a ``TBOT_*`` variable this host sets,
in its launchd plist or its ``.env``, outranks the row. ``seed`` writes rows
``ON CONFLICT DO NOTHING``, deliberately -- an operator's edit must survive a
redeploy -- and the two together mean a row seeded from an *old* default is
never revisited.

So editing a default changes nothing on a service whose table was seeded before
the edit, and nothing anywhere says so.

That is not hypothetical. Measured on the operator's own service, 2026-09-14,
from ``~/.trading-bot/config_cache.json``, which ``ConfigTable._to_cache``
writes only after a successful Postgres read and is therefore a copy of what
``bot_config`` held while the bot traded: the model timeout was 25 in the table
against a default of 10. The default was lowered on 2026-09-08 on a
measurement -- two free models answered in 60s and 167s inside a 60-second
loop -- and the live bot has run at 25 ever since, with no warning in any log.
Every one of the account-size settings was likewise sitting at its pre-$1,000
value.

Two halves, and both are needed:

**Reporting.** :func:`apply_overlay` is what ``app.py`` merges with. It drops
rows for keys the environment has explicitly set, because a variable on this
host is a statement about this host that a shared table cannot make, and it
logs every remaining row that disagrees with the built-in value. A row still
wins -- that is what the table is for -- but it can no longer win in silence.

**Clearing.** :func:`clear_rows` deletes rows so the built-in default (or the
environment override) stands again, and ``python -m tbot.storage.config_sync``
is the operator's way to run it. Cleared rather than rewritten: ``seed``
re-inserts an absent key from the built-in defaults at the next start, so one
mechanism does the writing and there is no second path that could write
something different. The local last-known-good cache is cleared with it, or the
first Postgres outage after a sync restores exactly the value that was removed.

**Setting.** ``--set KEY=VALUE [KEY=VALUE ...]`` writes rows (STRATEGY-SPACE, group G5; the
design is docs/strategy-space.md section 15 and the operator's guide is docs/config-sync-set.md).
Clearing could only take a row away, so the operator had no tested way to turn the news path off
on paper, which he asked for on 2 Nov 2026. Every VALUE is JSON and is checked by the same
``validate_overlay`` the loader uses, against the built-in defaults and again against the rows
already in the table, before anything is written. One refusal stops all of them. The rows go in
one transaction, are read back, and are mirrored into the local last-known-good cache for the
reason the clearing half gives. ``--dry-run`` prints the plan and writes nothing.

Nothing here names a config key. The audit in ``tests/test_config.py`` reads
string constants out of the AST to find keys nothing honours, so a maintenance
tool that spelled one out would make an unread key look wired up.
``tests/test_config_sync.py`` holds this file to it: ``data_dir`` is the one key
it may name. So the tool cannot single out a setting for a caution, and the
ledger's opening balance gets none (docs/config-sync-set.md, section 9).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import math
import re
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.config import (
    ACKNOWLEDGED_SHADOW_ROWS,
    DEFAULTS,
    ENV_OVERRIDES,
    OLD_KEY_ROLLBACKS,
    OLD_KEY_SINCE,
    PROD,
    AutoPromotedRow,
    acknowledgement_notes,
    auto_promoted_rows,
    enforce_profile,
    env_set_keys,
    load_config,
    local_database_path,
    operator_set_notes,
    operator_set_rows,
    standing_rollback_rows,
)
from tbot.learning import change_ledger_door
from tbot.learning.rule_loop_door import check_approved_promotion
from tbot.learning.tier_promotion import (
    STRATEGY_MODE_KEYS,
    STRATEGY_OF_TUNABLE_KEY,
    TUNABLE_KEYS,
    bump_parameter_version,
)
from tbot.storage.config_table import (
    NEVER_SHARED,
    RELATIONS,
    _check_relations,
    validate_overlay,
)
from tbot.storage.db import connect_configured, migrate, utcnow_iso

log = logging.getLogger(__name__)

__all__ = ["AUTO_PROMOTION_TABLE", "REMEDY", "SET_REMEDY", "AppliedRow", "Cleared",
           "apply_overlay", "apply_tuned_row", "clear_rows", "describe", "drift", "main",
           "read_auto_promotions", "refresh_overlay", "remedy_for", "value_sources"]

REMEDY = "python -m tbot.storage.config_sync --apply"
"""How an operator makes the built-in value stand again.

Named in every drift warning. A warning that reports a problem and not its
remedy gets read once, which this project has already paid for: a dead settings
row was logged as refused on every cycle until the log stopped being read.

**Never printed bare.** A bare ``--apply`` deletes EVERY disagreeing row, and the rows
that disagree include the documented rollback of the paper override (see
:func:`remedy_for`), so a line that told the operator to run it without a name was a
command that could undo the rollback it appeared beside.
"""


def remedy_for(*keys: str) -> str:
    """The command that clears exactly ``keys``: the remedy, with the key's name in it.

    QUICK-PROFIT-2 (F9). The command printed beside a drifted row used to be the bare
    ``--apply``, which deletes every disagreeing row. Naming the key makes the line mean
    what it says and nothing else.
    """
    return f"{REMEDY} {' '.join(keys)}".rstrip()


SET_REMEDY = "python -m tbot.storage.config_sync --set"
"""How an operator writes a row on purpose: ``--set KEY=VALUE``. For a tuned key it also
bumps that strategy's parameter version (:func:`_bump_versions_for_tuned_keys`), which
clearing a row does not."""


# ------------------------------------------------- shadow auto-promotion's own rows
AUTO_PROMOTION_TABLE = "strategy_parameter_auto_promotion"
"""The local audit table :mod:`tbot.shadow_learning.learning.shadow_auto_promotion` writes one row to for
every settings row it writes (``schema.sql``). Read here, never written."""

_LONG_TERM_PREFIX = "long_term_"
"""Every ``long_term_*`` setting is the long-term strategy's own. With the four ``<strategy>_mode``
keys (:data:`STRATEGY_MODE_KEYS`), these are the rows a hand-typed ``--set`` could write that the
dashboard's Apply (the rule loop's gate, LEARNING-LOOP T3.6) refused until D12 (25 Nov 2026) removed
that button. A prefix, not a list of keys: :func:`_notes` may not spell a ``DEFAULTS`` key out
(``tests/test_config_sync.py::test_the_helper_cannot_make_an_unread_key_look_wired_up``)."""

_AUTO_PROMOTION_STRATEGIES = frozenset(TUNABLE_KEYS) - {"long_term"}
"""The strategies shadow auto-promotion may write a key for: the same set as
``tbot.shadow_learning.learning.shadow_auto_promotion.SHADOW_STRATEGIES``, computed the same way. Not
imported from there: that module imports ``tbot.learning.parameter_tuner``, which must stay
unreachable from this file (see :func:`_bump_versions_for_tuned_keys`). A parity test holds
the two equal."""

_AUTO_PROMOTION_READ_TIMEOUT_S = 0.5
"""How long a read of the audit table may wait for a busy database. It runs inside the boot
overlay and inside every live settings re-read, so it is short; a timeout is reported, never
waited out."""


def read_auto_promotions(config: Mapping[str, Any]
                         ) -> tuple[dict[str, AutoPromotedRow], str | None]:
    """Each tuned key's MOST RECENT shadow auto-promotion, from the local database:
    ``({key: record}, complaint)``. Never raises; never writes.

    SHADOW-AUTO-PROMOTE-STALE (10 Nov 2026). The settings table cannot tell a row that shadow
    auto-promotion wrote from a stale one; the audit table it writes beside every such row
    can. Opened ``mode=ro`` with ``query_only``, so it creates no file and takes no lock. A
    missing database or a database with no such table has no record, which is not a
    failure: ``({}, None)``. An unreadable one is ``({}, complaint)``, so the caller can say
    that a row it is about to call stale may be one shadow auto-promotion wrote.

    A record is honoured only for a key that belongs to the strategy it names and only for a
    strategy shadow auto-promotion may touch. Any other record is a write that mechanism must
    never make; it is named in the complaint, and its row is judged as ordinary drift.

    **Known limit.** The audit table is on the local disk of the host whose bot wrote the
    row, and the settings table is shared. Run on another host, this finds no record and the
    row reads as ordinary drift there.
    """
    try:
        path = Path(local_database_path(config))
        if not path.exists():
            return {}, None
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True,
                               timeout=_AUTO_PROMOTION_READ_TIMEOUT_S, isolation_level=None)
    except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
        return {}, _unread(exc)
    try:
        conn.execute("PRAGMA query_only=1")
        present = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (AUTO_PROMOTION_TABLE,)).fetchone()
        if present is None:
            return {}, None
        raw = conn.execute(
            f"SELECT strategy, key, new_value, independent_n, applied_at "
            f"FROM {AUTO_PROMOTION_TABLE} ORDER BY recorded_at ASC, id ASC").fetchall()
    except sqlite3.Error as exc:
        return {}, _unread(exc)
    finally:
        conn.close()
    newest: dict[str, tuple[Any, ...]] = {}
    for strategy, key, new_value, independent_n, applied_at in raw:
        newest[key] = (strategy, new_value, independent_n, applied_at)   # the last one wins
    out: dict[str, AutoPromotedRow] = {}
    foreign: list[str] = []
    for key, (strategy, new_value, independent_n, applied_at) in newest.items():
        if (strategy not in _AUTO_PROMOTION_STRATEGIES
                or STRATEGY_OF_TUNABLE_KEY.get(key) != strategy):
            foreign.append(f"{key} ({strategy})")
            continue
        try:
            value = float(new_value)
        except (TypeError, ValueError):
            continue
        out[key] = AutoPromotedRow(strategy=str(strategy), key=str(key), new_value=value,
                                   independent_n=int(independent_n or 0),
                                   applied_at=str(applied_at))
    complaint = None
    if foreign:
        complaint = (f"the shadow auto-promotion record names {', '.join(sorted(foreign))}, "
                     f"which that mechanism may never write; those rows are judged as "
                     f"ordinary drift. Check {AUTO_PROMOTION_TABLE} in the local database.")
    return out, complaint


def _unread(exc: BaseException) -> str:
    """The complaint for an audit table that could not be read: only the class is named."""
    return (f"could not read the shadow auto-promotion record in the local database "
            f"({type(exc).__name__}); a tuned key's row reported below as drift may be one "
            f"shadow auto-promotion wrote itself. Check GET /api/shadow_auto_promotions "
            f"before you clear it.")


def _auto_promoted(config: Mapping[str, Any], rows: Mapping[str, Any],
                   drifted: Mapping[str, tuple[Any, Any]]
                   ) -> tuple[dict[str, AutoPromotedRow], str | None]:
    """The drifting rows shadow auto-promotion wrote, and a complaint when that could not be
    told. Reads the local database only when a drifting row is a tuned key, so a table with no
    tuned row out of line costs no read (this runs at boot and on every live re-read)."""
    if not any(key in STRATEGY_OF_TUNABLE_KEY for key in drifted):
        return {}, None
    latest, complaint = read_auto_promotions(config)
    return auto_promoted_rows({k: rows[k] for k in drifted if k in rows}, latest), complaint


def _promoted_on(record: AutoPromotedRow) -> str:
    """The Eastern market date of the record's ``applied_at`` (never the UTC date)."""
    try:
        return market_date(dt.datetime.fromisoformat(record.applied_at)).isoformat() + " ET"
    except (TypeError, ValueError):
        return f"an unreadable date ({record.applied_at!r})"


def _shadow_in_every_source(mode_key: str, config: Mapping[str, Any], rows: Mapping[str, Any]) -> bool:
    """``True`` only when every source that speaks to ``mode_key`` says exactly ``shadow`` (the built-in value, the
    environment and a settings row). Any other word withdraws the acknowledgement: a strategy promoted to ``act`` is paper
    and its stepped dials drive real orders, so its rows must come back into view."""
    seen = [config.get(mode_key, DEFAULTS.get(mode_key))]
    if mode_key in rows:
        seen.append(rows[mode_key])
    return all(type(v) is str and v == "shadow" for v in seen)


def _ledgered(config: Mapping[str, Any], rows: Mapping[str, Any],
              drifted: Mapping[str, tuple[Any, Any]]) -> dict[str, change_ledger_door.Ack]:
    """The drifting rows the change ledger says are deliberate (W3-REVIEW R3-4, 21 Nov 2026; S-C11 again).

    A row is deliberate when the LATEST ledger change of that key is ``written`` or ``live``, of kind ``setting`` (the daily
    review's applier) or ``retro`` (a dated seed of a decision the operator made), the row holds exactly its value, of exactly
    its type, **the key is one of the shadow keys the review may name** (``change_ledger_door.SHADOW_KEY_OWNERS``, which also names
    its owner: never the ledger's label, a ledger row is a text file) **and the ledger row names that same strategy**, and that
    strategy is in ``shadow`` mode in every source. So a row for a risk rule, the shared act bar or any other key is never
    silenced by a ledger line, and a row that names the wrong strategy is not trusted (fix round of 22 Nov 2026, S2). Never a
    ``long_term`` row, never a strategy this module does not know. Read only; a missing, locked or unreadable ledger is no
    acknowledgement and never an error: this runs inside the boot overlay and inside every live settings re-read."""
    if not drifted:
        return {}
    try:
        acks, _complaint = change_ledger_door.acknowledged_rows(config.get("data_dir"))
    except Exception:                                   # a ledger that cannot be read acknowledges nothing
        return {}
    out: dict[str, change_ledger_door.Ack] = {}
    for key, (row, _built_in) in drifted.items():
        ack = acks.get(key)
        if ack is None or type(row) is not type(ack.value) or row != ack.value:
            continue
        owner = change_ledger_door.SHADOW_KEY_OWNERS.get(key)
        mode_key = STRATEGY_MODE_KEYS.get(owner) if owner is not None else None
        if mode_key is None or owner == "long_term" or ack.strategy != owner or key.startswith(_LONG_TERM_PREFIX):
            continue
        if not _shadow_in_every_source(mode_key, config, rows):
            continue
        out[key] = ack
    return out


@dataclass(frozen=True, slots=True)
class Cleared:
    """What a sync actually did. Reported, never inferred from success."""

    rows: int = 0
    """Rows deleted from the settings table."""
    cached: int = 0
    """Keys dropped from the local last-known-good cache."""
    complaints: tuple[str, ...] = field(default_factory=tuple)
    """What could not be done, and why. Empty is the only clean result."""


# ------------------------------------------------------------------ reading
def drift(config: Mapping[str, Any],
          overlay: Mapping[str, Any]) -> dict[str, tuple[Any, Any]]:
    """Rows that disagree with the configuration they are about to outrank.

    ``config`` is the built-in defaults with the environment already applied,
    which is what the row is really competing with. Returns
    ``{key: (row value, built-in value)}`` and nothing for a row that merely
    echoes the value it would replace -- most rows do, and reporting those
    trains the reader to ignore the warning.

    Compared by value, not by type. ``validate_overlay`` has already refused a
    row of the wrong type by the time one gets here, and a hand-edited row
    holding ``1600`` where the default is ``1600.0`` changes nothing about what
    the bot does; reporting it would be noise in a warning that has to stay
    worth reading.
    """
    return {key: (value, config[key]) for key, value in overlay.items()
            if key in config and value != config[key]}


def describe(drifted: Mapping[str, tuple[Any, Any]], *,
             deliberate: Iterable[str] = (),
             auto_promoted: Mapping[str, AutoPromotedRow] | None = None,
             ledgered: Mapping[str, change_ledger_door.Ack] | None = None) -> list[str]:
    """One line per disagreement, naming both values and the remedy, with the key in it.

    ``deliberate`` is the set of rows that are the documented rollback of the paper override
    (:func:`tbot.config.standing_rollback_rows`). Those are said to be kept on purpose and
    are NOT told to be cleared: clearing one re-seeds the override's default and silently
    undoes the rollback.

    ``auto_promoted`` holds the rows shadow auto-promotion itself wrote
    (:func:`tbot.config.auto_promoted_rows`). Each is said to be deliberate, with the date
    and the strategy from its own record, and is NOT told to be cleared: clearing one puts
    the old value back with no version bump, and shadow auto-promotion never re-applies it
    (SHADOW-AUTO-PROMOTE-STALE, 10 Nov 2026). The way back it names is ``--set``.
    """
    kept = set(deliberate)
    promoted = dict(auto_promoted or {})
    stepped = dict(ledgered or {})
    out = []
    for key, (row, built_in) in sorted(drifted.items()):
        if key in promoted:
            record = promoted[key]
            out.append(
                f"{key}: the settings table says {row!r} and the built-in configuration says "
                f"{built_in!r}; shadow auto-promotion (CLAUDE.md section 5, SHADOW-AUTO-PROMOTE) "
                f"wrote this value for {record.strategy} on {_promoted_on(record)} "
                f"({record.independent_n} independent shadow trades; applied_at "
                f"{record.applied_at}). It is deliberate, not stale, and a bare --apply keeps "
                f"it. Nothing to clear. To undo it on purpose, set the value back: "
                f"{SET_REMEDY} {key}={_show(built_in)} (this also restarts {record.strategy}'s "
                f"learning window; deleting the row does not, and shadow auto-promotion never "
                f"applies the same value twice, so a deleted row does not come back).")
        elif key in stepped:
            ack = stepped[key]
            out.append(
                f"{key}: the settings table says {row!r} and the built-in configuration says "
                f"{built_in!r}; this is a deliberate setting, the daily rule review's change {ack.change_id} "
                f"({ack.kind}, {ack.state}, proposed for {ack.proposed_day or 'an unknown day'}; "
                f"`<data_dir>/change_ledger.jsonl`). Nothing to clear. To go back, set the old value on purpose "
                f"({SET_REMEDY} {key}=<old>, from the ledger row's rollback text) or clear it by name: {remedy_for(key)}")
        elif key in kept and key in operator_set_rows({key: row}):
            # OPERATOR-SET-ROWS (24 Nov 2026): a row the operator set by hand, at the listed value. Neither a rollback
            # nor a shadow row, so neither generic sentence fits; and it must never carry a command that deletes it
            # (no "--apply", no "Clear it with": the 267 lines of 24 Nov told the reader to undo his trial).
            # E2 (25 Nov 2026): only a strategy's TUNED key bumps a parameter version (`_bump_versions_for_tuned_keys`), so only
            # its line may promise a new learning window; the second listed row, the profit floor's level, is not one.
            window = ("this also starts a new learning window; deleting the row does not" if key in STRATEGY_OF_TUNABLE_KEY else
                      "this bumps no parameter version and starts no new learning window, and neither does deleting the row")
            out.append(
                f"{key}: the settings table says {row!r} and the built-in configuration says "
                f"{built_in!r}; this is the operator's own setting, {operator_set_rows({key: row})[key]}. "
                f"Nothing to clear. To go back on purpose: {SET_REMEDY} {key}={_show(built_in)} ({window}, "
                f"and the next start would seed the built-in value back without a word).")
        elif key in kept and key in OLD_KEY_ROLLBACKS:
            # DRIVE-TRIGGER and FRIDAY-MODE: an OLD key. A row at the old value is the documented
            # rollback AND what every table seeded before the change holds, and a value cannot say
            # which. Kept through a bare `--apply`, but never described as "nothing to clear".
            out.append(
                f"{key}: the settings table says {row!r} and the built-in configuration says "
                f"{built_in!r}, and the table wins. {row!r} is the value this key held before "
                f"{OLD_KEY_SINCE[key]}, so this row is EITHER the operator's rollback (set it to go back; "
                f"nothing to do) OR a copy an earlier boot seeded (then the new value is NOT "
                f"running), and a value cannot say which. A bare --apply keeps it. If it was "
                f"seeded, clear it by name: {remedy_for(key)}")
        elif key in kept and key in ACKNOWLEDGED_SHADOW_ROWS:
            # S-C11 / L3 of the G4 review (20 Nov 2026): a deliberate setting, not a rollback. The
            # sentence below is the generic one for a rollback row, which is false for these ten.
            out.append(
                f"{key}: the settings table says {row!r} and the built-in configuration says "
                f"{built_in!r}; this is a deliberate setting, {ACKNOWLEDGED_SHADOW_ROWS[key][1]}. "
                f"Nothing to clear. To go back, set or clear it by name: {remedy_for(key)}")
        elif key in kept:
            out.append(
                f"{key}: the settings table says {row!r} and the built-in configuration "
                f"says {built_in!r}; this row is the documented rollback of the paper "
                f"override (CLAUDE.md section 4) and is kept on purpose. Nothing to clear. "
                f"Delete it, by name, only to go back to the override: {remedy_for(key)}")
        else:
            out.append(
                f"{key}: the settings table says {row!r}, the built-in configuration "
                f"says {built_in!r}, and the table wins. Clear it with: {remedy_for(key)}")
    return out


def value_sources(keys: Iterable[str], config: Mapping[str, Any],
                  rows: Mapping[str, Any], *,
                  env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Where each of ``keys`` takes its value from: ``environment``, ``settings row`` or
    ``default``.

    The same precedence :func:`apply_overlay` merges with and for the same reason it is
    stated here: an explicit ``TBOT_*`` variable on this host outranks a row, a row outranks
    a built-in default, and a value the operator did not choose is the hardest one to find.
    ``config`` is only used to say what a row is overruling. Nothing is written or raised.
    """
    pinned = env_set_keys(env)
    out: dict[str, str] = {}
    for key in keys:
        if key in pinned:
            out[key] = "environment"
        elif key in rows:
            built_in = DEFAULTS.get(key)
            out[key] = ("settings row" if rows[key] == built_in
                        else f"settings row (the built-in default is {built_in!r})")
        else:
            out[key] = "default"
    return out


# ------------------------------------------------------------------ merging
_NAMED_ONCE: set[tuple[str, str, str]] = set()
"""What this process has already said at INFO about a deliberate row (S-C11): ``(kind, key, value)``.
Per process, so once per boot. Tests that count INFO lines per call clear it."""


def _first_time(stamp: tuple[str, str, str]) -> bool:
    """``True`` the first time ``stamp`` is seen in this process, and remembers it."""
    if stamp in _NAMED_ONCE:
        return False
    _NAMED_ONCE.add(stamp)
    return True


def apply_overlay(config: Mapping[str, Any], overlay: Mapping[str, Any], *,
                  env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Merge the settings table over the configuration, out loud.

    Two things happen that a plain ``{**config, **overlay}`` did not do.

    A key the environment has explicitly set keeps the environment's value: a
    ``TBOT_*`` variable is this host speaking about this host, and a shared
    table has no way to know that. The row is dropped and named.

    Every remaining row that changes something is logged at WARNING with both
    values. The row still wins -- that is what an editable settings table is
    for -- but a default that has been quietly overruled for weeks is exactly
    the failure this module exists to end.

    Never raises: this runs inside ``build`` and a malformed table must degrade
    to the previous configuration rather than stop the bot.

    **The profile is not negotiable here, and neither are prod's ceilings.**
    The settings table is shared and durable, so without the re-assertion at the
    end a single row could do either of the two things the profile exists to
    prevent: pin ``profile`` to ``paper`` while Robinhood credentials sit in
    ``.env``, or widen ``drawdown_halt_fraction`` back to 0.9 on a prod host.
    Both were reachable when the profile first landed -- ``validate_overlay``
    accepted ``{"profile": "prod"}`` and ``{"drawdown_halt_fraction": 0.9}``
    without complaint -- and both are silent, because a settings row looks like
    policy rather than like an order. A row still wins for every other key.
    """
    merged = dict(config)
    if not overlay:
        return enforce_profile(merged, env)

    offered: set[str] = set(overlay)
    try:
        pinned = env_set_keys(env)
        usable = {k: v for k, v in overlay.items() if k not in pinned}
        for key in sorted(set(overlay) & pinned):
            log.warning(
                "settings row for %r ignored: the environment sets it "
                "explicitly on this host (%r), and a shared table does not get "
                "to overrule that", key, config.get(key))
        # The documented rollback rows are said once at INFO and are not told to be cleared:
        # they are the operator's decision, and a WARNING that asks for them to be deleted
        # every boot would be a standing instruction to undo it.
        kept = standing_rollback_rows(config, usable)
        drifted = drift(config, usable)
        # SHADOW-AUTO-PROMOTE-STALE (10 Nov 2026): a row shadow auto-promotion wrote is said at
        # INFO too, with its date, and is never told to be cleared. When the record cannot be
        # read, that is said at WARNING before the lines it may affect.
        promoted, unread = _auto_promoted(config, usable, drifted)
        if unread:
            log.warning("%s", unread)
        # W3-REVIEW R3-4 (21 Nov 2026): a row the daily review's applier wrote is deliberate too (a ledger row at this
        # exact value, the strategy in shadow mode). Read-only, never raises; INFO once per process like the others.
        ledgered = _ledgered(config, usable, drifted)
        for key, line in zip(sorted(drifted),
                             describe(drifted, deliberate=kept, auto_promoted=promoted, ledgered=ledgered),
                             strict=True):
            if key in promoted or key in ledgered or (key in kept and key not in OLD_KEY_ROLLBACKS):
                # A deliberate row is named ONCE per process (the boot), not on every read: the
                # refresh runs this every cycle through `Engine.promoted_strategies`. A row whose
                # value changes is a different row and is named again. This also quiets the other
                # INFO rows (documented rollbacks, auto-promoted rows) after their first line.
                if _first_time(("row", key, repr(drifted[key][0]))):
                    log.info("%s", line)
            else:
                log.warning("%s", line)
        # L4 of the G4 review: an acknowledged row that no longer matches is named once at INFO,
        # so a stale list is visible and the row's WARNING is not the only word about it.
        for key, note in sorted(acknowledgement_notes(usable, config).items()):
            if key in ledgered:             # the ledger covers this value: no advice to edit the code list
                continue
            if _first_time(("note", key, repr(usable[key]))):
                log.info("%s", note)
        # OPERATOR-SET-ROWS (24 Nov 2026): the same for a listed row he has since moved to another value.
        for key, note in sorted(operator_set_notes(usable).items()):
            if _first_time(("operator-note", key, repr(usable[key]))):
                log.info("%s", note)
        merged.update(usable)
        offered = set(usable)
    except Exception as exc:                        # pragma: no cover - guard
        log.warning("could not reconcile the settings table (%s); using it "
                    "unchanged", type(exc).__name__)
        merged.update(overlay)
    merged = enforce_profile(merged, env)
    return _keep_orderings(merged, config, offered, env)


def refresh_overlay(table: Any, built_in: Mapping[str, Any], *,
                    env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Re-run exactly the boot overlay -- a fresh table read, then :func:`apply_overlay` --
    on a fresh copy of ``built_in``, for a caller that wants THIS instant's settings rather
    than the boot-time snapshot ``app.build`` computed once and never revisits.

    TIER-PROMOTION-LIVE (8 Nov 2026; audit 2026-11-07 section 3.1). Lives here, not as a
    second direct ``table.load(...)`` call inside ``app.build`` itself, because
    ``tests/test_a_five_minute_direction_rate_is_not_an_option_outcome.py``'s own
    ``test_the_boot_only_citation_named_a_line_that_had_drifted`` pins ``app.py`` to exactly
    ONE call site of a settings-table reload, for a real reason (a second site is exactly how
    a drifted line-number citation, or an inconsistent cadence declaration from calling
    ``table.load`` twice with different bases, happens again). A caller elsewhere in the
    codebase that wants a live, non-boot-time read goes through this one function instead of
    reimplementing or duplicating the boot sequence.
    """
    base = dict(built_in)
    rows = table.load(base)
    return apply_overlay(base, rows, env=env)


def _keep_orderings(merged: dict[str, Any], config: Mapping[str, Any],
                    offered: set[str],
                    env: Mapping[str, str] | None) -> dict[str, Any]:
    """Judge ``RELATIONS`` again, on what the bot will actually run with.

    ``validate_overlay`` judged the rows before this module had spoken, and a
    pair of rows in order with each other is accepted as a pair. Then two
    things here can move ONE half of it: a row the environment pins is dropped,
    and prod's ceiling clamps what is left. Measured 2026-09-23 through the
    composition ``build`` runs: ``TBOT_OPENING_DRIVE_START_MIN=50`` over rows
    20/40 ran a drive window of 50 to 40; ``TBOT_PROFILE=prod`` over rows
    30/40 ran 30 to 28. Both empty, both accepted without a word -- the silent
    failure ``RELATIONS`` exists to refuse.

    A row that breaks an ordering here is refused with the same rule and the
    same words as before, and the value standing before the table spoke stands
    again. Only rows are refused: the environment and the profile are not this
    function's to overrule. Never raises -- this runs inside ``build`` at every
    start.
    """
    try:
        probe = {k: merged[k] for k in offered if k in merged}
        complaints: list[str] = []
        _check_relations(probe, merged, complaints)
        refused = sorted(k for k in offered if k in merged and k not in probe)
        if not refused:
            return merged
        for line in complaints:
            log.warning("settings row %s (judged after the environment and the "
                        "profile had their say)", line)
        for key in refused:
            if key in config:
                merged[key] = config[key]
            else:
                merged.pop(key, None)
        return enforce_profile(merged, env)
    except Exception as exc:     # guard: see test_the_recheck_never_raises_*
        log.warning("could not re-check the settings orderings (%s); the "
                    "merged configuration stands", type(exc).__name__)
        return merged


# ----------------------------------------------------------------- clearing
def clear_rows(table: Any, keys: Iterable[str], *,
               defaults: Mapping[str, Any] | None = None) -> Cleared:
    """Delete settings rows so the built-in configuration stands again.

    ``table`` is a :class:`~tbot.storage.config_table.ConfigTable`. The delete
    is by primary key and therefore idempotent: a retry after a half-finished
    run removes nothing and says so.

    A key no default declares is refused rather than deleted. Nothing reads it,
    so deleting it is at best a no-op and at worst a typo reporting success for
    work it did not do -- the same reason the settings table refuses an unknown
    key on the way in.
    """
    known = DEFAULTS if defaults is None else defaults
    complaints: list[str] = []
    wanted: list[str] = []
    for key in sorted(set(keys)):
        if key in known:
            wanted.append(key)
        else:
            complaints.append(
                f"{key}: no such setting, so there is nothing to clear; "
                f"check the spelling against config.py")
    if not wanted:
        return Cleared(complaints=tuple(complaints))

    rows = 0
    mirror = getattr(table, "mirror", None)
    if mirror is None:
        # Postgres is a mirror and the bot runs indefinitely without it. There
        # is no table to clear, which is not a failure.
        complaints.append("no settings table configured; nothing to clear "
                          "there")
    elif not mirror.connect():
        complaints.append(
            "the settings table is unreachable, so its rows still stand; "
            "run this again when Postgres answers")
    else:
        try:
            with mirror._conn.cursor() as cur:
                cur.execute(
                    f'DELETE FROM "{table.TABLE}" WHERE key = ANY(%s)',
                    (wanted,))
                rows = cur.rowcount or 0
        except Exception as exc:
            complaints.append(
                f"could not clear the settings table: {type(exc).__name__}")

    cached, cache_complaint = _clear_cache(
        getattr(table, "cache_path", None), wanted)
    if cache_complaint:
        complaints.append(cache_complaint)

    if rows or cached:
        log.warning("cleared %d settings row(s) and %d cached key(s); the "
                    "built-in configuration stands for: %s",
                    rows, cached, ", ".join(wanted))
    return Cleared(rows=rows, cached=cached, complaints=tuple(complaints))


def _clear_cache(cache_path: Any, keys: list[str]) -> tuple[int, str | None]:
    """Drop the same keys from the local last-known-good settings.

    ``ConfigTable.load`` falls back to this file when Postgres is unreachable,
    which is the right behaviour -- reverting to built-in defaults mid-outage
    would move position sizing exactly when the operator can least see why --
    and it means a row deleted from Postgres and left here comes back on the
    first outage.
    """
    if cache_path is None or not cache_path.exists():
        return 0, None
    try:
        cached = json.loads(cache_path.read_text())
    except (OSError, ValueError) as exc:
        return 0, f"could not read the local settings cache: {exc}"
    if not isinstance(cached, dict):
        return 0, "the local settings cache does not hold an object"
    remaining = {k: v for k, v in cached.items() if k not in keys}
    removed = len(cached) - len(remaining)
    if not removed:
        return 0, None
    try:
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(remaining, indent=1, default=str))
        tmp.replace(cache_path)
    except OSError as exc:
        return 0, f"could not rewrite the local settings cache: {exc}"
    return removed, None


# ------------------------------------------------------------------ setting
_SET_NOTE = "set by config_sync --set"
"""What a row's ``note`` says when the operator gave none."""

_ENV_NAME_OF = {key: name for name, key in ENV_OVERRIDES.items()}
"""The ``TBOT_*`` variable that sets each key, for the notes that name one."""

_ORDERED_KEYS = frozenset(key for lower, upper, *_ in RELATIONS for key in (lower, upper))
"""Every key that is half of an ordering the loader checks (``RELATIONS``)."""


def _strict_json(text: str) -> Any:
    """``json.loads`` for JSON only.

    Python's parser also takes ``NaN`` and ``Infinity``, which JSON does not have. A VALUE
    that is not JSON is refused, never guessed at, so those are refused too.
    """
    def not_json(name: str) -> Any:
        raise ValueError(f"{name} is not JSON")
    return json.loads(text, parse_constant=not_json)


def _show(value: Any) -> str:
    """A value as the operator typed it: JSON."""
    return json.dumps(value, default=str)


def _json_hint(key: str, text: str) -> str:
    """How to write a value of this key's own type, for the refusal of one that is not JSON.

    Only a hint. The value stays refused: reading ``full`` as ``"full"`` is the guess the
    refusal exists to avoid.
    """
    default = DEFAULTS.get(key)
    if isinstance(default, bool):
        return "A boolean is true or false, in lower case."
    if isinstance(default, str):
        word = text if re.fullmatch(r"[\w.-]+", text) else "text"
        return (f"Text needs JSON quotes inside the shell quotes, "
                f"for example {key}='\"{word}\"'.")
    if isinstance(default, (int, float)):
        return "A number is written plainly, for example 0.25 or 10."
    return ""


def _scrub(line: str) -> str:
    """A refusal line with any address (``scheme://...``) taken out.

    A refusal echoes what the operator typed, and what is typed into a settings command is
    sometimes pasted from somewhere it should not have come from: a database address in the
    place of a value. The address is a credential and is never printed back.
    """
    return re.sub(r"[A-Za-z][A-Za-z0-9+.-]*://\S*", "<address hidden>", line)


def _read_pairs(tokens: list[str]) -> tuple[dict[str, Any], list[str]]:
    """Split ``KEY=VALUE`` tokens and parse each VALUE as JSON: ``({key: value}, refusals)``.

    Nothing is cleaned up on the way: a key keeps its spelling and case, and a key named
    twice is refused, because choosing between two values would be a guess.
    """
    pairs: dict[str, Any] = {}
    refused: list[str] = []
    for place, token in enumerate(tokens, start=1):
        key, equals, text = token.partition("=")
        if not equals or not key:
            # Not echoed: with no key to say what it is, the token could be anything.
            refused.append(f"argument {place} after --set: expected KEY=VALUE, with a key, an "
                           f"equals sign and a value, and no space around the equals sign")
        elif key in pairs:
            refused.append(f"{key}: named more than once; give each setting one value")
        else:
            try:
                pairs[key] = _strict_json(text)
            except ValueError:
                # The text is echoed only for a setting that is shared and known: for a
                # credential it is the credential, and for an unknown key it is anything.
                seen = repr(text) if key in DEFAULTS and key not in NEVER_SHARED else "that text"
                refused.append(f"{key}: {seen} is not valid JSON, so it is refused and not "
                               f"guessed at. {_json_hint(key, text)}".rstrip())
    return pairs, refused


def _as_default_type(key: str, value: Any) -> Any:
    """The value in the numeric type its built-in default has, or a ``ValueError`` saying why not.

    ``validate_overlay`` takes ``0`` for a setting whose default is ``0.0`` and stores it as
    the integer it was. ``standing_rollback_rows`` keeps a documented rollback row through a
    bare ``--apply`` only when the row has the rollback's own type, so ``--set
    quick_profit_fraction=0`` wrote a row the next ``--apply`` deleted, and the next boot
    re-seeded the value it was written to undo. A whole number for a float setting is stored
    as the float it is. Infinity is refused whatever the key's bound is: ``json.dumps`` would
    store it as ``Infinity``.
    """
    if type(DEFAULTS[key]) is float and type(value) is int:
        try:
            return float(value)
        except OverflowError:
            raise ValueError(f"{key}: {str(value)[:20]}... is too large to be a number "
                             f"this setting can hold") from None
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{key}: {value!r} is not a finite number")
    return value


def _validate_pairs(pairs: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Judge every pair together against the built-in defaults, as the loader judges a row.

    ``validate_overlay`` is the loader's own check (unknown, never-shared, host-only,
    not-yet-read, type, format, bounds, relations), so a row this accepts is a row the bot
    reads. Returns the accepted values and one refusal per pair that failed.
    """
    accepted, complaints = validate_overlay(dict(pairs), DEFAULTS)
    refused = list(complaints)
    final: dict[str, Any] = {}
    for key, value in accepted.items():
        try:
            final[key] = _as_default_type(key, value)
        except ValueError as exc:
            refused.append(str(exc))
    return final, refused


def _judge_whole_table(existing: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """Refusals for ``new`` when the table is judged as the loader will judge it afterwards.

    ``validate_overlay`` was given the new rows alone, so a row was compared with the DEFAULT
    of its partner in an ordering. The loader reads every row in the table. A new row can be
    fine beside the default and break the order with a row already standing, and the bot
    then refuses it at the next boot while the operator believes it is set. Only the keys
    being set are judged here: an old row that is bad on its own is not this command's to
    refuse.
    """
    accepted, complaints = validate_overlay({**existing, **new}, DEFAULTS)
    lost = [key for key in new if key not in accepted]
    out = [c for c in complaints if any(key in c for key in lost)]
    out += [f"{key}: refused when judged with the rows already in the table"
            for key in lost if not any(key in c for c in out)]
    return out


def _prod_view(values: Mapping[str, Any]
               ) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """What a prod profile does to these keys: ``(runs, limits)``, or ``None`` if it cannot be told.

    ``enforce_profile`` is the one place that applies every prod pin, ceiling and floor, so it
    is asked rather than copied: a list of pinned dicts kept here would be wrong the day a new
    one is added. It is asked twice. ``runs`` is what prod runs for the values given. ``limits``
    is what prod forces for a key when the value is NaN, which no pin, ceiling or floor lets
    stand: it names every key prod holds to something, including a key whose row sits inside
    the limit and so changes nothing. Its warnings speak about a running prod bot and are
    silenced for the duration; they are not this command's.
    """
    quiet = logging.getLogger(enforce_profile.__module__)
    was_disabled = quiet.disabled
    quiet.disabled = True
    try:
        env = {"TBOT_PROFILE": PROD}
        asked = enforce_profile(dict(values), env)
        held = enforce_profile(dict.fromkeys(values, math.nan), env)
        return ({key: asked[key] for key in values if key in asked},
                {key: held[key] for key in values if key in held and held[key] == held[key]})
    except Exception:                     # a stage never raises: the notes are a courtesy
        return None
    finally:
        quiet.disabled = was_disabled


def _configuration_here() -> Mapping[str, Any]:
    """The built-in configuration with this shell's environment applied.

    It is what a bare ``--apply`` run from this shell compares the rows with, and what the next
    start judges them against, as far as this process can see it. The notes are a courtesy and a
    stage never raises, so when the environment cannot be read the built-in values stand in.
    """
    try:
        return load_config()
    except Exception:
        return DEFAULTS


def _order_notes(new: Mapping[str, Any], standing: Mapping[str, Any],
                 config: Mapping[str, Any], pinned: frozenset[str]) -> list[str]:
    """Rows that break an ordering only because of the environment this shell has.

    :func:`_judge_whole_table` judges against the built-in defaults, as the design says. The loader
    judges against the defaults with the host's environment applied, and a key the environment sets
    keeps the variable's value, so a row that is in order with the default of its partner can be
    out of order with the partner's variable. A prod profile does the same without a variable for
    the partner: it caps the end of the opening drive, and a first entry beyond the cap is an empty
    window. The bot then refuses the row at the next start (:func:`_keep_orderings`) after this
    tool said it was set. This is that same check, run with the same function over the same merge,
    and reported as a note and not a refusal: this shell is not necessarily the host, and it can
    name a variable it sees and no more.

    Not skipped when no variable is set. A real-money venue's credentials make the profile prod
    without a ``TBOT_*`` name, and ``config`` already carries what the profile does.
    """
    usable = {key: value for key, value in {**standing, **new}.items() if key not in pinned}
    merged = {**config, **usable}
    probe = {key: merged[key] for key in usable}
    complaints: list[str] = []
    _check_relations(probe, merged, complaints)
    lost = [key for key in sorted(new) if key in usable and key not in probe]
    notes = []
    for complaint in complaints:
        if any(key in complaint for key in lost):
            sets = [_ENV_NAME_OF[key] for key in sorted(_ORDERED_KEYS & pinned)
                    if key in complaint]
            who = (f"this environment sets {', '.join(sets)}" if sets
                   else "this environment changes a value that this row is ordered against")
            notes.append(f"  note: {who}. A host with the same environment refuses the row at "
                         f"the next start: {complaint}")
    return notes


def _watched_for_loop_approval(key: str) -> bool:
    """Whether a hand-set row for ``key`` gets the rule-loop notice: a ``long_term_*`` key or one
    of the four ``<strategy>_mode`` keys."""
    return key.startswith(_LONG_TERM_PREFIX) or key in STRATEGY_MODE_KEYS.values()


def _promotion_notes(new: Mapping[str, Any], config: Mapping[str, Any]) -> list[str]:
    """One note for each row set by hand on a ``long_term_*`` key or a ``<strategy>_mode`` key
    that the rule loop's database holds no approved promotion for (LEARNING-LOOP T3.6, review
    finding R3a-F15; plan section 4, T3.6).

    Until D12 (25 Nov 2026) the dashboard's Apply refused such a change without an approved loop
    promotion; that button is gone. This command has never checked
    the loop; the note says so, and why the loop does not approve this row, instead of leaving
    the difference unsaid. It is a
    courtesy and never a refusal. It reads the loop database through
    :func:`tbot.learning.rule_loop_door.check_approved_promotion` (read-only; never creates the
    database file or writes it; on a write-ahead-log file SQLite may create ``-shm`` and
    ``-wal`` beside it). A file that is locked, cannot be read or has a schema this tool does not
    read is "could not confirm an approved promotion", not "holds no approved promotion": the
    first says the tool does not know (review finding F11). Printed by the command line only:
    :func:`apply_tuned_row` runs inside the bot and never builds notes.
    """
    notes: list[str] = []
    data_dir = config.get("data_dir")
    for key in sorted(new):
        if not _watched_for_loop_approval(key):
            continue
        check = check_approved_promotion(data_dir, key, new[key])
        if check.ok:
            continue
        verdict = ("could not confirm an approved promotion" if check.unreadable
                   else "holds no approved promotion")
        notes.append(
            f"  note: {key} is a strategy setting and is being set by hand: the rule loop "
            f"{verdict} for {_show(new[key])} ({check.reason}). The dashboard's Apply button, which "
            f"refused such a change, was removed on 25 Nov 2026; this command does not check the loop. "
            f"A hand change is allowed, and it is not a promotion by the loop.")
    return notes


def _notes(new: Mapping[str, Any], standing: Mapping[str, Any]) -> list[str]:
    """What the operator should know about these rows beyond whether they are valid.

    ``standing`` is the table as it is now, without the rows that hold no JSON. Every note is a
    courtesy: none stops a write, and none is worked out from anything but this process.
    """
    notes: list[str] = []
    config = _configuration_here()
    prod = _prod_view(new)
    if prod is None:
        notes.append("  note: could not work out which of these a prod profile pins; "
                     "see docs/config-sync-set.md")
    else:
        runs, limits = prod
        for key in sorted(new):
            if key in runs and runs[key] != new[key]:
                notes.append(
                    f"  note: {key}: a prod profile runs {_show(runs[key])} for this key, "
                    f"not {_show(new[key])}. The pin wins on a prod profile, so this row "
                    f"changes nothing there.")
            elif key in limits:
                notes.append(
                    f"  note: {key}: a prod profile limits this key (a value it will not accept "
                    f"becomes {_show(limits[key])}). This row is inside the limit, so prod runs "
                    f"{_show(new[key])} as written.")
    # A bare `--apply` clears every row that differs from the built-in value except the documented
    # rollback rows. A row set here for any other key is one of them, so the deploy step that
    # runs `--apply` with no names would undo it without a word. Judged the way `main` judges it:
    # over the whole table (a rollback row is kept while its master switch is off, and the switch
    # may already be a row) and against the configuration with this shell's environment applied.
    table = {**standing, **new}
    disagreeing = drift(config, table)
    # A row shadow auto-promotion wrote is kept by a bare `--apply` too (`main`), so it is judged
    # the same way here. Its unreadable-record complaint is `main`'s and the boot's to say.
    promoted, _unread_note = _auto_promoted(config, table, disagreeing)
    kept = (standing_rollback_rows(config, table) | frozenset(promoted)
            | frozenset(_ledgered(config, table, disagreeing)))
    exposed = sorted(key for key in new if key in disagreeing and key not in kept)
    if exposed:
        notes.append(f"  note: a bare --apply deletes the row for {', '.join(exposed)} because it "
                     f"differs from the built-in value. Name the rows you mean to clear.")
    # OPERATOR-SET-ROWS (24 Nov 2026): a key on the operator's list set to another value is off the list: say so, so the
    # list is edited in the same change.
    for key, sentence in sorted(operator_set_notes(table).items()):
        if key in new:
            notes.append(f"  note: {sentence}.")
    # `apply_overlay` drops a row for a key the host's environment sets. This process can see
    # only its own environment and .env, so it can name a variable it sees and no more.
    pinned = env_set_keys()
    for key in sorted(set(new) & pinned):
        notes.append(f"  note: {key}: this environment sets {_ENV_NAME_OF[key]}. A host that sets "
                     f"it uses the variable and ignores this row.")
    notes += _order_notes(new, standing, config, pinned)
    try:
        notes += _promotion_notes(new, config)
    except Exception:
        # A note never stops a write (review finding F7): say the check was not made.
        notes.append("  note: could not read the rule loop's database, so whether it approves "
                     "these rows was not checked. This never stops a write.")
    return notes


def _reach(table: Any) -> str | None:
    """Why the settings table cannot be used, as a sentence for the operator; ``None`` when it can.

    Not configured and not answering are different facts: one wants a line in ``.env``, the other
    wants patience, so only the second says to run it again. Only the class of an exception is
    ever named. The text of a connection error holds the host and the user, and the address of
    the database is a credential.
    """
    mirror = getattr(table, "mirror", None)
    if mirror is None:
        return "no settings table is configured on this host, so nothing was written."
    if not getattr(mirror, "enabled", True):
        return ("Postgres is not configured on this host (no database address is set), so "
                "nothing was written.")
    again = "so nothing was written. Run this again when Postgres answers."
    try:
        answered = mirror.connect()
    except Exception as exc:
        return f"Postgres could not be reached ({type(exc).__name__}), {again}"
    return None if answered else f"Postgres did not answer, {again}"


def _read_rows(table: Any) -> dict[str, str]:
    """Every row of the settings table as stored: ``{key: value_json text}``."""
    with table.mirror._conn.cursor() as cur:
        cur.execute(f'SELECT key, value_json FROM "{table.TABLE}"')
        return {key: blob for key, blob in cur.fetchall()}


def _parse_rows(raw: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """The rows that hold JSON, and the text of the rows that do not (the loader skips those)."""
    readable: dict[str, Any] = {}
    unreadable: dict[str, str] = {}
    for key, blob in raw.items():
        try:
            readable[key] = json.loads(blob)
        except (TypeError, ValueError):
            unreadable[key] = str(blob)
    return readable, unreadable


def _upsert(table: Any, rows: Mapping[str, Any], *, note: str, now: str) -> None:
    """Write every row in ONE transaction: all of them or none.

    The mirror's connection is in autocommit mode, so each ``execute`` on its own would be its
    own transaction and a failure on the third row would leave the first two written.
    ``category`` is not in the update: a row keeps the one it has.
    """
    sql = (f'INSERT INTO "{table.TABLE}" (key, value_json, note, updated_at) '
           f'VALUES (%s, %s, %s, %s) ON CONFLICT (key) DO UPDATE SET '
           f'value_json = EXCLUDED.value_json, note = EXCLUDED.note, '
           f'updated_at = EXCLUDED.updated_at')
    conn = table.mirror._conn
    with conn.transaction(), conn.cursor() as cur:
        for key in sorted(rows):
            cur.execute(sql, (key, json.dumps(rows[key]), note, now))


def _not_held(table: Any, rows: Mapping[str, Any]) -> list[str]:
    """The keys the table does not hold with the value and type that were just written."""
    stored, _ = _parse_rows(_read_rows(table))
    return [key for key in sorted(rows) if key not in stored or stored[key] != rows[key]]


def _cache_set(cache_path: Any, rows: Mapping[str, Any]) -> tuple[int, str | None]:
    """Put the same rows into the local last-known-good settings: ``(keys written, complaint)``.

    The counterpart of :func:`_clear_cache`. ``ConfigTable.load`` falls back to this file when
    Postgres is unreachable at the next start, so a row written to Postgres and left out of
    it is the OLD value, back, on the first outage. A host with no cache file has never loaded
    the table; a file holding only these rows would pass for the whole table, so none is made.
    """
    if cache_path is None or not cache_path.exists():
        return 0, None
    try:
        cached = json.loads(cache_path.read_text())
    except (OSError, ValueError) as exc:
        return 0, f"could not read the local settings cache ({type(exc).__name__})"
    if not isinstance(cached, dict):
        return 0, "the local settings cache does not hold an object"
    try:
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({**cached, **rows}, indent=1, default=str))
        tmp.replace(cache_path)
    except OSError as exc:
        return 0, f"could not rewrite the local settings cache ({type(exc).__name__})"
    return len(rows), None


def _refuse(lines: list[str], asked: int) -> int:
    for line in lines:
        print(f"  ! {_scrub(line)}")
    print(f"nothing was written: {len(lines)} refusal(s) in {asked} pair(s). Fix them and run "
          f"the command again. Nothing is applied in part.")
    return 1


def _set_rows(args: argparse.Namespace, table: Any) -> int:
    """``--set``: validate, show old and new, then write in one transaction (or stop).

    Exit codes: 0 done (or a dry run that would be accepted), 1 refused or failed, 2 misuse.
    Prints only exception classes, never the text of an error: it can carry the database
    address.
    """
    if args.apply or args.keys:
        clash = "--apply" if args.apply else "the names of rows to clear"
        print(f"nothing was written: --set writes rows and cannot be used with {clash}, which "
              f"takes them away. Run them as two commands.")
        return 2

    pairs, refused = _read_pairs(args.to_set)
    rows, complaints = _validate_pairs(pairs)
    if refused or complaints:
        return _refuse(refused + complaints, len(args.to_set))

    if table is None:
        try:
            table = _open_table()
        except Exception as exc:
            print(f"could not open the settings table ({type(exc).__name__}), so nothing was "
                  f"written.")
            return 1
    why = _reach(table)
    if why:
        print(why)
        return 1
    try:
        raw = _read_rows(table)
    except Exception as exc:
        print(f"could not read the settings table ({type(exc).__name__}), so nothing was "
              f"written.")
        return 1
    standing, unreadable = _parse_rows(raw)

    refused = _judge_whole_table(standing, rows)
    if refused:
        return _refuse(refused, len(args.to_set))

    for key in sorted(rows):
        if key in unreadable:
            old = f"unreadable row ({unreadable[key][:30]!r})"
        elif key in standing:
            old = f"{_show(standing[key])} (settings row)"
        else:
            old = f"{_show(DEFAULTS[key])} (built-in default, no row)"
        before = standing.get(key, DEFAULTS[key])
        same = before == rows[key] and type(before) is type(rows[key]) and key not in unreadable
        print(f"{key}: {old} -> {_show(rows[key])}" + (" (no change in value)" if same else ""))
    for line in _notes(rows, standing):
        print(line)

    if args.dry_run:
        print(f"dry run: nothing was written. Run the same command without --dry-run to "
              f"write {len(rows)} row(s).")
        return 0

    try:
        _upsert(table, rows, note=args.note or _SET_NOTE, now=utcnow_iso())
    except Exception as exc:
        # The failure can come before the commit, and then no row was kept. It can also come AT the
        # commit: the server commits and the reply is lost. This tool cannot tell the two apart.
        print(f"the write did not complete ({type(exc).__name__}). It is one transaction, so a "
              f"failure before the commit kept no row. A failure at the commit may have kept all "
              f"of them, and this tool cannot tell which. Run the same command with --dry-run to "
              f"see the rows now in the table. A repeat is safe: it sets the same rows to the "
              f"same values.")
        return 1
    try:
        missing = _not_held(table, rows)
    except Exception as exc:
        print(f"the rows were written but could not be read back ({type(exc).__name__}). "
              f"Check the settings table before the next start.")
        return 1
    if missing:
        print(f"the settings table does not hold what was written for: {', '.join(missing)}. "
              f"Check it before the next start.")
        return 1

    cached, complaint = _cache_set(getattr(table, "cache_path", None), rows)
    print(f"wrote {len(rows)} settings row(s) in one transaction and read them back.")
    if cached:
        print(f"updated {cached} key(s) in the local settings cache.")
    if complaint:
        print(f"  ! {complaint}. The rows ARE written; if Postgres is down at the next start "
              f"the old value runs. Fix or delete the cache file.")
        return 1
    version_bump_failed = _bump_versions_for_tuned_keys(rows)
    print("The change takes effect at the next start of the bot. Nothing was restarted.")
    return 1 if version_bump_failed else 0


def _bump_versions_for_tuned_keys(rows: Mapping[str, Any]) -> bool:
    """A4 (8 Nov 2026; audit 2026-11-07 section 3.5), named after the mistake: promoting a
    parameter-tuner nudge through ``--set`` never reset the learning window, so
    ``strategy_outcomes_since_version`` kept mixing pre-change and post-change results
    forever -- the exact point-in-time leak CLAUDE.md section 5 exists to prevent, running
    forward instead of backward. ``bump_parameter_version`` had zero operational callers
    anywhere; this is the one.

    Returns ``True`` on failure (so the caller can exit non-zero) -- the settings row itself
    is already written and verified by the time this runs, so a failure HERE must say so
    plainly rather than implying nothing happened.

    Deliberately does not name any settings key: ``STRATEGY_OF_TUNABLE_KEY`` (defined in
    ``tbot.learning.tier_promotion``, never in ``tbot.learning.parameter_tuner`` itself --
    this file must not import that module at all, since it is reachable from the live/paper
    order path through ``tbot.capital``, and ``parameter_tuner`` must stay structurally
    unreachable from there) is the only thing consulted, matching this file's own rule that
    it names no config key besides ``data_dir``.
    """
    strategies = sorted({STRATEGY_OF_TUNABLE_KEY[k] for k in rows if k in STRATEGY_OF_TUNABLE_KEY})
    if not strategies:
        return False
    try:
        conn = connect_configured(load_config())
        try:
            migrate(conn)
            now = dt.datetime.now(dt.UTC)
            for strategy in strategies:
                version = bump_parameter_version(
                    conn, strategy, now=now,
                    reason="config_sync --set wrote one of this strategy's tunable keys")
                print(f"{strategy}: parameter version bumped to {version} -- its learning "
                      f"window starts over from this change, not before it.")
        finally:
            conn.close()
    except Exception as exc:
        print(f"  ! the settings row(s) above ARE written, but the parameter version for "
              f"{', '.join(strategies)} could NOT be bumped ({type(exc).__name__}): its "
              f"learning window will keep mixing results from before and after this change "
              f"until this is fixed by hand. Check the local database.")
        return True
    return False


@dataclass(frozen=True, slots=True)
class AppliedRow:
    """The result of :func:`apply_tuned_row`: never partial. ``written`` is true only when
    the row passed every check this file's own ``--set`` path runs, was committed in one
    transaction, and was read back unchanged; ``problems`` explains a refusal, or carries a
    cache-mirroring complaint on an otherwise-written row (the one case ``written`` is true
    and ``problems`` is non-empty: the row IS in the settings table, but the local
    last-known-good copy could not be updated to match, so the first Postgres outage after
    this runs the old value until that is fixed by hand)."""

    written: bool
    problems: tuple[str, ...]


def apply_tuned_row(table: Any, key: str, value: Any, *, note: str,
                    now: str | None = None) -> AppliedRow:
    """Write ONE settings row the exact way ``--set`` does: validated against the built-in
    defaults, judged against the whole table for an ordering a lone key cannot express,
    committed in one transaction, read back, and mirrored into the local last-known-good
    cache -- callable directly by a narrowly-scoped automated caller, rather than only
    through the CLI's own ``argparse`` surface.

    This file names no config key besides ``data_dir`` (module docstring, and
    ``tests/test_config_sync.py`` holds it to that), so this function is as generic as every
    other function here: it writes whatever single ``key``/``value`` pair it is given, after
    the same checks every pair given to ``--set`` already passes through. It is for ONE
    caller today -- a mechanism that is itself the sole, narrowly-scoped exception to "a
    settings change needs a human" (see that caller's own module for which one, and why) --
    and nothing about this function makes it a second, looser path for anything else: every
    refusal ``--set`` would print is a refusal here too, returned rather than printed.

    Never bumps a parameter version itself; the caller decides that, exactly as ``_set_rows``
    decides it below by calling :func:`_bump_versions_for_tuned_keys` on the rows it wrote.
    """
    pairs = {key: value}
    rows, complaints = _validate_pairs(pairs)
    if complaints:
        return AppliedRow(False, tuple(complaints))

    why = _reach(table)
    if why:
        return AppliedRow(False, (why,))

    try:
        raw = _read_rows(table)
    except Exception as exc:
        return AppliedRow(
            False, (f"could not read the settings table ({type(exc).__name__})",))
    standing, _unreadable = _parse_rows(raw)

    refused = _judge_whole_table(standing, rows)
    if refused:
        return AppliedRow(False, tuple(refused))

    when = now or utcnow_iso()
    try:
        _upsert(table, rows, note=note, now=when)
    except Exception as exc:
        return AppliedRow(
            False, (f"the write did not complete ({type(exc).__name__}); a failure before "
                    f"the commit kept no row, a failure at the commit may have kept it, and "
                    f"this function cannot tell which",))

    try:
        missing = _not_held(table, rows)
    except Exception as exc:
        return AppliedRow(
            False, (f"the row was written but could not be read back "
                    f"({type(exc).__name__})",))
    if missing:
        return AppliedRow(
            False, (f"the settings table does not hold what was written for: "
                    f"{', '.join(missing)}",))

    _cached, complaint = _cache_set(getattr(table, "cache_path", None), rows)
    if complaint:
        return AppliedRow(True, (complaint,))
    return AppliedRow(True, ())


# ---------------------------------------------------------------------- CLI
def _open_table() -> Any:
    """The same settings table ``app.py`` builds, built the same way: ``.env`` first.

    ``app.build`` merges ``.env`` into the environment and only then reads the configuration, and
    so does this. The data directory decides where the local cache and the mirror's queue are, and
    ``TBOT_DATA_DIR`` may be in ``.env`` alone. Read the other way round, the cache update went to
    the built-in directory, and the file the bot reads kept the old value. The caller reads its own
    configuration AFTER this returns, for the same reason.
    """
    from pathlib import Path

    from tbot.storage.config_table import ConfigTable
    from tbot.storage.postgres import PostgresMirror, load_dotenv

    load_dotenv()
    data_dir = Path(load_config()["data_dir"])
    return ConfigTable(
        mirror=PostgresMirror(queue_path=data_dir / "mirror_queue.db"),
        cache_path=data_dir / "config_cache.json")


def main(argv: list[str] | None = None, *, table: Any = None,
         overlay: Mapping[str, Any] | None = None) -> int:
    """Report what the settings table is overruling, and optionally clear it or set a row.

    Without ``--apply`` it only reads, and exits non-zero when anything is
    being overruled, so it can run as a check before a deploy. ``--set`` is
    the third thing it does and does not mix with the other two: see
    :func:`_set_rows`. ``table`` and ``overlay`` are injection points for the
    tests; the operator supplies neither.
    """
    parser = argparse.ArgumentParser(
        prog="python -m tbot.storage.config_sync",
        description="Report, and optionally clear, settings rows that are "
                    "overruling the built-in configuration; or set rows.")
    parser.add_argument(
        "keys", nargs="*",
        help="settings to clear; the default is every one that disagrees")
    parser.add_argument(
        "--apply", action="store_true",
        help="actually delete the rows (without this, nothing is written)")
    parser.add_argument(
        "--set", nargs="+", action="extend", dest="to_set", metavar="KEY=VALUE",
        help="write these rows. Each VALUE is JSON: false, 10, 0.25, \"full\" (text needs "
             "its quotes). All are checked first and one refusal stops all of them")
    parser.add_argument(
        "--note", default=None, metavar="TEXT",
        help="with --set: the note stored beside each row (default: "
             f"{_SET_NOTE!r})")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="with --set: print the plan and write nothing")
    args = parser.parse_args(argv)

    if args.to_set is not None:
        return _set_rows(args, table)
    if args.dry_run or args.note is not None:
        # Never ignored: `--apply --dry-run` reads as "show what would go" and would delete it.
        print("nothing was written: --dry-run and --note belong to --set and do nothing "
              "else. Without --apply this command already writes nothing.")
        return 2

    if table is None:
        table = _open_table()
    # AFTER the table is opened: opening it merges `.env` into the environment, and the bot reads
    # its configuration with `.env` in (`app.build`). The rows are compared with that.
    config = load_config()
    rows = table.load(config) if overlay is None else dict(overlay)

    disagreeing = drift(config, rows)
    # SHADOW-AUTO-PROMOTE-STALE (10 Nov 2026): a row shadow auto-promotion wrote is deliberate.
    # A bare `--apply` keeps it, as it keeps a rollback row; naming it still clears it.
    promoted, unread = _auto_promoted(config, rows, disagreeing)
    if unread:
        print(f"  ! {unread}")
    ledgered = _ledgered(config, rows, disagreeing)
    kept = standing_rollback_rows(config, rows) | frozenset(promoted) | frozenset(ledgered)
    for line in describe(disagreeing, deliberate=kept, auto_promoted=promoted, ledgered=ledgered):
        print(line)
    # What is left to clear: every disagreeing row except the documented rollback, which a
    # bare `--apply` must never delete. Naming a rollback row on the command line still
    # clears it -- that is the operator going back to the override, on purpose.
    actionable = {k: v for k, v in disagreeing.items() if k not in kept}
    # DRIVE-TRIGGER: OLD keys whose rollback value is also an earlier seeding's. Kept from a bare
    # `--apply` (it must never undo a rollback) but never reported as clean: a read-only check
    # exits non-zero while one stands, because nothing here can tell it from a stale copy. A row
    # whose value shadow auto-promotion's own record holds is not ambiguous: the record says who.
    ambiguous = sorted(k for k in kept
                       if k in OLD_KEY_ROLLBACKS and k in disagreeing and k not in promoted)
    # OPERATOR-SET-ROWS: the operator's own rows are kept, said apart, and never called a rollback row. They are SAID to stand
    # only when the row disagrees with the configuration (the environment can set the key to the row's own value).
    operator_listed = frozenset(operator_set_rows(rows))
    operator = frozenset(k for k in operator_listed if k in disagreeing)
    plain = sorted(k for k in kept if k not in OLD_KEY_ROLLBACKS and k not in promoted and k not in ledgered
                   and k not in operator_listed)
    # The date the ambiguous rows' values date from: one date when they share it (the sentence the
    # drive-trigger rows always had), both when a Friday row stands beside a drive-trigger one.
    since = " and ".join(sorted({OLD_KEY_SINCE[k] for k in ambiguous},
                                key=lambda d: dt.datetime.strptime(d, "%d %b %Y")))
    if not actionable:
        print("the settings table agrees with the built-in configuration"
              + (f", except the documented rollback rows, which stand: "
                 f"{', '.join(plain)}" if plain else "")
              + (f"{';' if plain else ','} except the operator's own settings, which stand: "
                 f"{', '.join(sorted(operator))}" if operator else "")
              + (f"{';' if plain or operator else ','} except the rows shadow auto-promotion wrote, which "
                 f"stand: {', '.join(sorted(promoted))}" if promoted else "")
              + (f"; except the rows the daily rule review wrote (the change ledger), which stand: "
                 f"{', '.join(sorted(ledgered))}" if ledgered else ""))
        if ambiguous and not args.keys:
            print(f"\nnot clean: {', '.join(ambiguous)} hold the value from before {since} "
                  f"and outrank the new default; a bare --apply keeps them. If they were "
                  f"seeded rather than chosen, clear them by name: {remedy_for(*ambiguous)}")
            return 1
        return 0 if not args.keys else _clear_named(table, config, args.keys,
                                                    disagreeing, apply=args.apply)

    if not args.apply:
        print(f"\nnothing was written. To clear these rows: "
              f"{remedy_for(*(args.keys or sorted(actionable)))}")
        return 1

    wanted = args.keys or sorted(actionable)
    result = clear_rows(table, wanted, defaults=config)
    print(f"cleared {result.rows} settings row(s) and {result.cached} "
          f"cached key(s)")
    for complaint in result.complaints:
        print(f"  ! {complaint}")
    remaining = {k: v for k, v in actionable.items() if k not in set(wanted)}
    if ambiguous and not args.keys:
        print(f"not cleared, on purpose: {', '.join(ambiguous)} (the value from before {since}; "
              f"kept in case it is the rollback). To clear: {remedy_for(*ambiguous)}")
    kept_operator = sorted(k for k in operator if k not in set(wanted))
    if kept_operator:
        print(f"not cleared, on purpose: {', '.join(kept_operator)} (the operator's own setting; see the line above "
              f"for each).")
    kept_promoted = sorted(k for k in promoted if k not in set(wanted))
    if kept_promoted:
        print(f"not cleared, on purpose: {', '.join(kept_promoted)} (written by shadow "
              f"auto-promotion; see the line above for each).")
    kept_ledgered = sorted(k for k in ledgered if k not in set(wanted))
    if kept_ledgered:
        print(f"not cleared, on purpose: {', '.join(kept_ledgered)} (written by the daily rule review; see the "
              f"line above for each).")
    return 1 if remaining or result.complaints or (ambiguous and not args.keys) else 0


def _clear_named(table: Any, config: Mapping[str, Any], keys: list[str],
                 disagreeing: Mapping[str, tuple[Any, Any]], *, apply: bool) -> int:
    """The operator named rows that are all deliberate rollback rows: clear exactly those."""
    if not apply:
        print(f"\nnothing was written. To clear these rows: {remedy_for(*keys)}")
        return 1
    result = clear_rows(table, keys, defaults=config)
    print(f"cleared {result.rows} settings row(s) and {result.cached} cached key(s)")
    for complaint in result.complaints:
        print(f"  ! {complaint}")
    return 1 if result.complaints else 0


if __name__ == "__main__":                          # pragma: no cover
    raise SystemExit(main())
