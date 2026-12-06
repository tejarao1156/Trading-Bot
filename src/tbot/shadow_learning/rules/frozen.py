"""The configuration a rule was registered under, frozen (LEARNING-LOOP T1.1).

A rule is judged by replaying recorded data through the bot's own rules and exit ladder, and
those read a configuration. The replay must read the configuration the bot really ran with
when the rule was registered, not whatever the code defaults say today and not whatever the
operator changes next week. This module builds that copy and carries it.

**The chain is the bot's own, in the bot's own order** (registers R3a-F7, R2b-S6):

1. ``tbot.config.load_config(env)``: ``DEFAULTS``, then the ``TBOT_*`` values of the bot's
   environment, then the profile clamp.
2. The cached settings rows (``config_cache.json``, the last good copy of the shared
   table), each one checked for type and range by ``config_table.validate_overlay``.
3. Minus every key the environment sets itself (``config.env_set_keys``): this host's own
   word outranks a shared row.
4. ``config.enforce_profile`` last, so a row cannot loosen a prod ceiling or name the profile.
5. The orderings (``RELATIONS``) judged again on what is left, as ``config_sync`` does: a row
   that the environment or the clamp has put out of order is refused and the standing value
   stays.

``tests/test_rule_frozen_config_parity.py`` holds this chain equal to
``tbot.storage.config_sync.apply_overlay`` plus ``app.build``'s two post-overlay changes (step 6)
on the same inputs. This package may not import
``config_sync`` (an isolation test forbids it), so the chain is written out here.

6. The two changes ``app.build`` makes after the overlay (RULES-3, 20 Nov 2026), by
   :func:`apply_boot_derivations`: the staleness clamp on ``max_chain_staleness_s`` (design D3:
   ``min`` of the value and :data:`LIVE_ENTRY_MAX_AGE_S`, 300 s) and the derived
   ``exit_arms_enabled`` (the bool of ``exit_arms_shadow_enabled``). Before this the loop replayed
   R9 at the row's 1,200 s while the live bot refuses a quote older than 300 s, so a virtual
   ``long_term`` entry could use a quote the live bot would have refused.

**Not replicated, said plainly.** ``app.build`` makes one more change after the overlay that is
not part of this chain: a capital re-based from the capital ledger. A replay that needs it must
read it from its own source (``plan_for`` says its float out loud).

**What is stored.** Every resolved key EXCEPT the never-shared ones (paths, credentials,
identity and mode flags, ``config_table.NEVER_SHARED``), so a credential cannot reach a rule
file or a hash. Beside the values: a few declared constants (what the replay assumes where the
bot has no setting) and provenance (where each non-default value came from; not hashed).

**The mapping raises on a missing key.** ``Mapping.get`` hides a key the freeze did not
record, and a rule that reads one would run on a guess. ``FrozenConfig`` raises
``MissingConfigKey`` instead, from ``[]`` and from ``.get`` alike. It is a ``LookupError`` and
NOT a ``KeyError``, because ``Mapping.get`` swallows a ``KeyError`` and returns its default.
``in`` still answers a plain yes or no.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from tbot.config import (
    DEFAULTS,
    ENV_OVERRIDES,
    enforce_profile,
    env_set_keys,
    load_config,
    real_money_venues,
)
from tbot.storage.config_table import NEVER_SHARED, _check_relations, validate_overlay

__all__ = [
    "DECLARED_CONSTANTS", "FROZEN_SCHEMA", "LIVE_ENTRY_MAX_AGE_S", "REPLAY_HOST_VALUES",
    "VENUE_IS_REMOTE", "FrozenConfig", "FrozenConfigError", "MissingConfigKey", "ResolvedConfig",
    "apply_boot_derivations", "build_frozen", "parse_env_file", "read_settings_cache",
    "resolve_config", "tbot_environment",
]

FROZEN_SCHEMA = 1

LIVE_ENTRY_MAX_AGE_S = 300.0
"""The oldest chain a live entry may use, in seconds (design D3: ``5 * WEBULL_CHAIN_EXPECTED_GAP_S``).

Restates (does not import) ``tbot.app.WEBULL_ENTRY_MAX_AGE_S``, which ``app.build`` applies as
``min(max_chain_staleness_s, WEBULL_ENTRY_MAX_AGE_S)`` AFTER the settings overlay: this package
may not import ``tbot.app``. ``tests/test_rule_frozen_config_parity.py`` fails the build if the two
differ, or if ``app.build`` stops applying the clamp."""

VENUE_IS_REMOTE = True
"""What the live call site passes for the paper venue (``bool(venue_status.remote)``, True for
the paper broker; register R3a-F11). Never ``None``: with ``dry_run`` off, ``None`` refuses."""

DECLARED_CONSTANTS: Mapping[str, Any] = MappingProxyType({
    "capital_record_unknown": False,
    "event_iv_kink_threshold": 0.15,
    "venue_is_remote": VENUE_IS_REMOTE,
})
"""Keys two rules read that ``DEFAULTS`` does not hold (register R3a-F8), plus the venue flag.

``capital_record_unknown`` is set at boot only when the capital table could not be read; a
replay has its own virtual book, so the record is known. ``event_iv_kink_threshold`` is the
fallback ``config.get("event_iv_kink_threshold", 0.15)`` uses in the live reader."""

REPLAY_HOST_VALUES: Mapping[str, Any] = MappingProxyType({"dry_run": True, "learning_mode": True})
"""The two host mode flags the replay needs, declared and never read from the host.

Both are never-shared (a row may not set them) and they differ between hosts, so they are left
out of the stored copy and the hash (register R3a-F7). A replay places no order, so ``dry_run``
is True; ``learning_mode`` is True as shipped. The live bot's own values are not recorded."""

_MISSING = object()


class FrozenConfigError(ValueError):
    """The configuration could not be frozen, or a stored freeze is not what it claims."""


class MissingConfigKey(LookupError):
    """A rule read a key the freeze did not record. Not a ``KeyError``: see the module docstring."""


def _same_kind(value: Any, default: Any) -> bool:
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, int):
        return isinstance(value, int) and not isinstance(value, bool)
    if isinstance(default, float):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, type(default))


def _check_values(values: Mapping[str, Any]) -> None:
    """Every stored value is a key ``DEFAULTS`` declares, not a never-shared one, of its
    default's kind, and finite. Raises ``FrozenConfigError`` naming the first fault."""
    for key, value in values.items():
        if key in NEVER_SHARED:
            raise FrozenConfigError(f"{key}: a never shared key must not be in a frozen config")
        if key not in DEFAULTS:
            raise FrozenConfigError(f"{key}: no such setting in DEFAULTS")
        if not _same_kind(value, DEFAULTS[key]):
            raise FrozenConfigError(
                f"{key}: expected {type(DEFAULTS[key]).__name__}, got {type(value).__name__}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                finite = math.isfinite(value)
            except OverflowError:
                finite = False
            if not finite:
                raise FrozenConfigError(
                    f"{key}: the number is not finite (or too large for a float), so it "
                    "cannot be hashed")


class FrozenConfig(Mapping):
    """A read-only mapping of the frozen configuration. See the module docstring."""

    __slots__ = ("_declared", "_host", "_provenance", "_values")

    def __init__(self, values: Mapping[str, Any], *, declared: Mapping[str, Any] | None = None,
                 provenance: Mapping[str, Any] | None = None) -> None:
        _check_values(values)
        declared = dict(DECLARED_CONSTANTS if declared is None else declared)
        if declared != dict(DECLARED_CONSTANTS):
            raise FrozenConfigError(
                "the declared constants differ from the ones this code declares: "
                f"{declared!r} against {dict(DECLARED_CONSTANTS)!r}")
        self._values = MappingProxyType(dict(sorted(values.items())))
        self._declared = MappingProxyType(declared)
        self._host = REPLAY_HOST_VALUES
        self._provenance = json.loads(json.dumps(provenance or {}))

    # ---- the mapping protocol; only __getitem__ differs from a plain mapping's behaviour
    def __getitem__(self, key: str) -> Any:
        for layer in (self._values, self._declared, self._host):
            if key in layer:
                return layer[key]
        raise MissingConfigKey(
            f"the frozen config has no key {key!r}: a rule must not read a setting the "
            "freeze did not record")

    def __contains__(self, key: object) -> bool:
        return any(key in layer for layer in (self._values, self._declared, self._host))

    def __iter__(self) -> Iterator[str]:
        yield from self._values
        yield from self._declared
        yield from self._host

    def __len__(self) -> int:
        return len(self._values) + len(self._declared) + len(self._host)

    # ---- what is stored
    def hashed_part(self) -> dict[str, Any]:
        """The part a rule's hash covers: schema, values, declared constants."""
        return {"schema": FROZEN_SCHEMA, "values": dict(self._values),
                "declared": dict(self._declared)}

    def record(self) -> dict[str, Any]:
        """A copy of what goes into the rule file: the hashed part plus provenance."""
        out = json.loads(json.dumps({**self.hashed_part(), "provenance": self._provenance}))
        return out

    @classmethod
    def from_record(cls, record: Mapping[str, Any]) -> FrozenConfig:
        """Read a stored ``frozen_config`` back, checking it as if it were new."""
        if not isinstance(record, Mapping):
            raise FrozenConfigError("frozen_config must be an object")
        if record.get("schema") != FROZEN_SCHEMA:
            raise FrozenConfigError(
                f"frozen_config schema {record.get('schema')!r} is not {FROZEN_SCHEMA}")
        values = record.get("values")
        if not isinstance(values, Mapping):
            raise FrozenConfigError("frozen_config needs an object 'values'")
        declared = record.get("declared")
        if not isinstance(declared, Mapping):
            raise FrozenConfigError("frozen_config needs an object 'declared'")
        provenance = record.get("provenance", {})
        if not isinstance(provenance, Mapping):
            raise FrozenConfigError("frozen_config 'provenance' must be an object")
        return cls(values, declared=declared, provenance=provenance)


# ------------------------------------------------------------------ the chain
def tbot_environment(env: Mapping[str, str]) -> dict[str, str]:
    """The ``TBOT_*`` values worth freezing: names the config knows, not empty, and not for a
    never-shared key. No credential, path or host mode flag survives, and nothing that is not
    a ``TBOT_*`` name does, so real-money credentials in the host environment cannot change
    the frozen profile."""
    out: dict[str, str] = {}
    for name, value in env.items():
        key = ENV_OVERRIDES.get(name)
        if key is None or key in NEVER_SHARED:
            continue
        if not isinstance(value, str):
            raise FrozenConfigError(f"environment value {name} must be text")
        if value != "":
            out[name] = value
    return out


@dataclass(frozen=True)
class ResolvedConfig:
    """The result of the chain, with what happened to the rows on the way."""

    merged: dict[str, Any]
    rows_accepted: dict[str, Any]
    rows_refused: tuple[str, ...]
    rows_dropped_for_environment: tuple[str, ...]
    orderings_refused: tuple[str, ...]
    key_sources: dict[str, str]


def apply_boot_derivations(values: Mapping[str, Any]) -> dict[str, Any]:
    """``values`` with the two changes ``app.build`` makes after the settings overlay (RULES-3).

    * ``max_chain_staleness_s`` is ``min(value, LIVE_ENTRY_MAX_AGE_S)``: only ever lowered, and
      the type of the stored value is kept (an int stays an int, so the freeze's own type check
      still holds). A value that is not a finite number is left alone, as ``min`` leaves it.
    * ``exit_arms_enabled`` is ``bool(exit_arms_shadow_enabled)``, so the old key says what is
      running.

    Idempotent: a frozen config that already carries the clamp comes back unchanged, and a freeze
    made before this existed (the rule files hold 1,200) is read at 300 by the replay."""
    out = dict(values)
    staleness = out.get("max_chain_staleness_s")
    if isinstance(staleness, (int, float)) and not isinstance(staleness, bool):
        clamped = min(staleness, LIVE_ENTRY_MAX_AGE_S)
        if isinstance(staleness, int) and clamped == int(clamped):
            clamped = int(clamped)
        out["max_chain_staleness_s"] = clamped
    if "exit_arms_shadow_enabled" in out:
        out["exit_arms_enabled"] = bool(out["exit_arms_shadow_enabled"])
    return out


def resolve_config(env: Mapping[str, str], rows: Mapping[str, Any]) -> ResolvedConfig:
    """Run the bot's configuration chain on ``env`` and the cached ``rows``. Never reads
    ``os.environ`` and never logs: ``load_config`` and ``enforce_profile`` may."""
    environment = dict(env)
    base = load_config(environment)
    accepted, complaints = validate_overlay(dict(rows), base)
    pinned = env_set_keys(environment)
    usable = {k: v for k, v in accepted.items() if k not in pinned}
    dropped = tuple(sorted(set(accepted) & pinned))
    merged = enforce_profile({**base, **usable}, environment)

    # The orderings are judged again on what the environment and the clamp left (the same
    # re-check config_sync makes): a row they put out of order is refused, the standing value
    # stays, and the clamp runs once more.
    probe = {k: merged[k] for k in usable if k in merged}
    ordering_complaints: list[str] = []
    _check_relations(probe, merged, ordering_complaints)
    refused = sorted(k for k in usable if k in merged and k not in probe)
    if refused:
        for key in refused:
            if key in base:
                merged[key] = base[key]
            else:
                merged.pop(key, None)
        merged = enforce_profile(merged, environment)

    key_sources: dict[str, str] = {}
    for key, value in merged.items():
        if key not in DEFAULTS or value == DEFAULTS[key]:
            continue
        if key in usable and key not in refused and value == usable[key]:
            key_sources[key] = "settings row"
        elif value == base.get(key):
            key_sources[key] = "environment"
        else:
            key_sources[key] = "profile clamp"
    # The bot's own two changes after the overlay (step 6): made last, with the source said.
    derived = apply_boot_derivations(merged)
    for key, why in (("max_chain_staleness_s", "staleness clamp (design D3)"),
                     ("exit_arms_enabled", "derived from exit_arms_shadow_enabled")):
        if key in derived and derived[key] != merged.get(key):
            key_sources[key] = why
    merged = derived
    return ResolvedConfig(
        merged=merged, rows_accepted=accepted, rows_refused=tuple(complaints),
        rows_dropped_for_environment=dropped, orderings_refused=tuple(ordering_complaints),
        key_sources=dict(sorted(key_sources.items())))


def parse_env_file(path: str | Path) -> dict[str, str]:
    """The ``NAME=value`` lines of an environment file, read as ``storage.postgres.load_dotenv``
    reads them (blank lines and ``#`` lines skipped, one ``=`` splits, the value stripped of
    quotes) but into a dict: nothing is put in ``os.environ``. Every name is returned, so the
    caller can see credentials and refuse; :func:`tbot_environment` keeps only what a freeze may
    hold. The caller decides precedence: ``load_dotenv`` never overrides a variable that is
    already set, so the process's own values win over this file's.

    Never called on a file nobody named: there is no default path, and this module does not
    look for a ``.env``."""
    target = Path(path)
    if not target.exists():
        raise FrozenConfigError(f"environment file {target} not found")
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise FrozenConfigError(f"environment file {target} is unreadable: {exc}") from exc
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in out:
            out[key] = value
    return out


def read_settings_cache(path: str | Path) -> tuple[dict[str, Any], str]:
    """The cached settings rows and the SHA-256 of the file. Refuses a missing, unreadable or
    wrongly shaped file: freezing without the rows would freeze the wrong configuration and
    say nothing."""
    target = Path(path)
    if not target.exists():
        raise FrozenConfigError(
            f"settings cache {target} not found: without it the configuration the bot runs "
            "cannot be frozen")
    try:
        data = target.read_bytes()
        rows = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise FrozenConfigError(f"settings cache {target} is unreadable: {exc}") from exc
    if not isinstance(rows, dict):
        raise FrozenConfigError(
            f"settings cache {target} must hold a JSON object, found {type(rows).__name__}")
    return rows, hashlib.sha256(data).hexdigest()


def build_frozen(env: Mapping[str, str], cache_path: str | Path, *, now: dt.datetime,
                 require_paper: bool = True) -> FrozenConfig:
    """Freeze the configuration: ``env`` (the bot's ``TBOT_*`` values; anything else is
    ignored, except that real-money credential NAMES refuse the freeze), the settings cache at
    ``cache_path``, the chain above.

    Refuses a profile other than ``paper`` unless told otherwise: the loop is a paper-account
    tool, and a prod freeze would carry prod's ceilings into every replay. ``now`` must be
    timezone-aware; it is written to the provenance only.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    venues = real_money_venues(env)
    if venues:
        raise FrozenConfigError(
            f"credentials for {', '.join(venues)} are present in the environment: the bot would "
            "run as prod, and the rule loop freezes the paper account's configuration only "
            "(only the names were looked at; no value was read into the freeze)")
    environment = tbot_environment(env)
    rows, digest = read_settings_cache(cache_path)
    resolved = resolve_config(environment, rows)
    if require_paper and resolved.merged.get("profile") != "paper":
        raise FrozenConfigError(
            f"the profile is {resolved.merged.get('profile')!r}, not 'paper': the rule loop "
            "freezes the paper account's configuration only")
    values = {k: v for k, v in resolved.merged.items() if k not in NEVER_SHARED}
    provenance = {
        "defaults": "tbot.config.DEFAULTS",
        "settings_cache": str(Path(cache_path)),
        "settings_cache_sha256": digest,
        "environment_names": sorted(environment),
        "rows_offered": len(rows),
        "rows_accepted": len(resolved.rows_accepted),
        "rows_refused": list(resolved.rows_refused),
        "rows_dropped_for_environment": list(resolved.rows_dropped_for_environment),
        "orderings_refused": list(resolved.orderings_refused),
        "key_sources": {k: v for k, v in resolved.key_sources.items() if k in values},
        "frozen_at": now.isoformat(),
    }
    return FrozenConfig(values, provenance=provenance)
