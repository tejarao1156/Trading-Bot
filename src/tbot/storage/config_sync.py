"""Making a changed default reach the running bot, or say why it did not.

``ConfigTable`` has the last word on every setting. ``app.py`` reads the
built-in defaults, overlays the environment, and then merges the settings table
over both, so a row in ``bot_config`` outranks a default in ``config.py`` *and*
a ``TBOT_*`` variable in this host's launchd plist. ``seed`` writes rows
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

Nothing here names a config key. The audit in ``tests/test_config.py`` reads
string constants out of the AST to find keys nothing honours, so a maintenance
tool that spelled one out would make an unread key look wired up.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from tbot.config import (
    AMBIGUOUS_ROLLBACK_KEYS,
    DEFAULTS,
    DRIVE_TRIGGER_ROLLBACK,
    RICH_BAND_PREVIOUS,
    SEEDED_OR_ROLLBACK_WORDS,
    enforce_profile,
    env_set_keys,
    load_config,
    standing_rollback_rows,
)
from tbot.storage.config_table import _check_relations

log = logging.getLogger(__name__)

__all__ = ["REMEDY", "Cleared", "apply_overlay", "clear_rows", "describe",
           "drift", "main", "remedy_for", "value_sources"]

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
             deliberate: Iterable[str] = ()) -> list[str]:
    """One line per disagreement, naming both values and the remedy, with the key in it.

    ``deliberate`` is the set of rows that are the documented rollback of the paper override
    (:func:`tbot.config.standing_rollback_rows`). Those are said to be kept on purpose and
    are NOT told to be cleared: clearing one re-seeds the override's default and silently
    undoes the rollback.
    """
    kept = set(deliberate)
    out = []
    for key, (row, built_in) in sorted(drifted.items()):
        if key in kept and key in DRIVE_TRIGGER_ROLLBACK:
            # DRIVE-TRIGGER: an OLD key. A row at the old value is the documented rollback AND
            # what every table seeded before 13 Oct 2026 holds, and a value cannot say which.
            # Kept through a bare `--apply`, but never described as "nothing to clear".
            out.append(
                f"{key}: the settings table says {row!r} and the built-in configuration says "
                f"{built_in!r}, and the table wins. {row!r} is the value this key held before "
                f"13 Oct 2026, so this row is {SEEDED_OR_ROLLBACK_WORDS}. A bare --apply keeps "
                f"it. If it was seeded, clear it by name: {remedy_for(key)}")
        elif key in kept and key in AMBIGUOUS_ROLLBACK_KEYS:
            # DEFAULT-BAND: the drive's rich-expiry band, also an OLD key. Any legal row BELOW the
            # new default is the documented rollback (+9 or +5) AND what every table seeded before
            # the default moved holds (+9), and a value cannot say which. The same words.
            out.append(
                f"{key}: the settings table says {row!r} and the built-in configuration says "
                f"{built_in!r}, and the table wins. {row!r} is below the new built-in default "
                f"(this key held {RICH_BAND_PREVIOUS!r} until the 14 Oct 2026 decision, so every "
                f"table seeded before it holds that), so this row is {SEEDED_OR_ROLLBACK_WORDS}. "
                f"A bare --apply keeps it. If it was seeded, clear it by name: "
                f"{remedy_for(key)}")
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
        for key, line in zip(sorted(drift(config, usable)),
                             describe(drift(config, usable), deliberate=kept),
                             strict=True):
            (log.info if key in kept and key not in AMBIGUOUS_ROLLBACK_KEYS
             else log.warning)("%s", line)
        merged.update(usable)
        offered = set(usable)
    except Exception as exc:                        # pragma: no cover - guard
        log.warning("could not reconcile the settings table (%s); using it "
                    "unchanged", type(exc).__name__)
        merged.update(overlay)
    merged = enforce_profile(merged, env)
    return _keep_orderings(merged, config, offered, env)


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


# ---------------------------------------------------------------------- CLI
def _open_table(config: Mapping[str, Any]) -> Any:
    """The same settings table ``app.py`` builds, built the same way."""
    from pathlib import Path

    from tbot.storage.config_table import ConfigTable
    from tbot.storage.postgres import PostgresMirror, load_dotenv

    load_dotenv()
    data_dir = Path(config["data_dir"])
    return ConfigTable(
        mirror=PostgresMirror(queue_path=data_dir / "mirror_queue.db"),
        cache_path=data_dir / "config_cache.json")


def main(argv: list[str] | None = None, *, table: Any = None,
         overlay: Mapping[str, Any] | None = None) -> int:
    """Report what the settings table is overruling, and optionally clear it.

    Without ``--apply`` it only reads, and exits non-zero when anything is
    being overruled, so it can run as a check before a deploy. ``table`` and
    ``overlay`` are injection points for the tests; the operator supplies
    neither.
    """
    parser = argparse.ArgumentParser(
        prog="python -m tbot.storage.config_sync",
        description="Report, and optionally clear, settings rows that are "
                    "overruling the built-in configuration.")
    parser.add_argument(
        "keys", nargs="*",
        help="settings to clear; the default is every one that disagrees")
    parser.add_argument(
        "--apply", action="store_true",
        help="actually delete the rows (without this, nothing is written)")
    args = parser.parse_args(argv)

    config = load_config()
    if table is None:
        table = _open_table(config)
    rows = table.load(config) if overlay is None else dict(overlay)

    disagreeing = drift(config, rows)
    kept = standing_rollback_rows(config, rows)
    for line in describe(disagreeing, deliberate=kept):
        print(line)
    # What is left to clear: every disagreeing row except the documented rollback, which a
    # bare `--apply` must never delete. Naming a rollback row on the command line still
    # clears it -- that is the operator going back to the override, on purpose.
    actionable = {k: v for k, v in disagreeing.items() if k not in kept}
    # DRIVE-TRIGGER and DEFAULT-BAND: OLD keys whose rollback value is also an earlier seeding's.
    # Kept from a bare `--apply` (it must never undo a rollback) but never reported as clean: a
    # read-only check exits non-zero while one stands, because nothing here can tell it from a
    # stale copy.
    ambiguous = sorted(k for k in kept if k in AMBIGUOUS_ROLLBACK_KEYS and k in disagreeing)
    plain = sorted(k for k in kept if k not in AMBIGUOUS_ROLLBACK_KEYS)
    if not actionable:
        print("the settings table agrees with the built-in configuration"
              + (f", except the documented rollback rows, which stand: "
                 f"{', '.join(plain)}" if plain else ""))
        if ambiguous and not args.keys:
            print(f"\nnot clean: {', '.join(ambiguous)} hold a value from before the new "
                  f"default (the trigger and gap: the value before 13 Oct 2026; the rich band: "
                  f"any value below the new default) and outrank it; a bare --apply keeps them. "
                  f"If they were seeded rather than chosen, clear them by name: "
                  f"{remedy_for(*ambiguous)}")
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
        print(f"not cleared, on purpose: {', '.join(ambiguous)} (a value from before the new "
              f"default; kept in case it is the rollback). To clear: {remedy_for(*ambiguous)}")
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
