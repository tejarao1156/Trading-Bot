"""The rule file: its format, its validator, its hash (LEARNING-LOOP T1.1, 17 Nov 2026).

A rule is one JSON file that the operator, Claude, a learner, the council or a model writes.
This module turns raw JSON into a **normalised rule** or a **refusal with the reason**, and
nothing else. It reads no market data, places no order, writes no setting.

**The format** (every field is required unless this says otherwise; the closed field lists
are :data:`FIELDS`):

* header: ``schema``, ``vocabulary``, ``rule_id``, ``version``, ``parent`` (null, or the hash
  of the version this one replaces), ``origin``, ``hypothesis``, ``stated_reason`` (null, or
  text; required for a dead family), ``status_wanted``, ``operator_words`` (optional; his
  words verbatim; only for ``origin: operator``), ``paper_setting`` (optional).
* ``entry``: ``base``, ``direction``, ``window`` (null, or minutes after the open),
  ``conditions`` (up to three of ``{feature, op, value}``).
* ``instrument``: ``side``, ``dte_min``, ``dte_max``, ``delta_min``, ``delta_max``,
  ``cost_cap`` (the most one contract may cost), ``max_spread_share``.
* ``exit``: ``stop_fraction``, ``max_hold_minutes``, ``overnight``, ``rungs`` (up to three),
  ``agree`` (how many must agree), ``on_target`` (``sell`` or ``hold_while(<condition>)``).
* ``risk``: ``max_open_lots``, ``entries_per_day``, ``cooloff_minutes``.
* ``frozen_config``: written by the loop at registration, never by hand
  (see ``frozen.py``).

**No field names a price, a quantity, a contract or capital.** An unknown field is refused,
at every level, by name. ``cost_cap`` and ``max_spread_share`` are limits on what the picker
may choose; the picker, never the rule, chooses the contract and the engine sizes it.

**A rule made by a model or the council** has no ``instrument`` and no ``risk`` block (code
fills them from the base's own values), enters as ``observed`` and may carry no
``paper_setting``. The same ``observed`` limit holds for a learner.

**The validator never clamps.** A value outside its range, off its grid, of the wrong type or
missing is refused as written, with the field and the reason. Every fault found is reported,
not only the first. Each numeric range is the settings table's own range
(``config_table.BOUNDS``) where the settings table has one for the same quantity, so a rule
cannot ask for more than the bot could be set to.

**The hash** is a SHA-256 of the canonical JSON of the vocabulary version, ``entry``,
``instrument``, ``exit``, ``risk`` and the hashed part of ``frozen_config`` (its values and
declared constants; where the freeze came from is not hashed) and nothing else. A renamed rule is therefore a
duplicate; and a header field that is NOT hashed (``paper_setting``, the hypothesis) is
protected another way: the store keeps a digest of the whole file in its log.

**``origin`` is self-declared.** It is a field of the file, so everything that rests on it (a
machine's rule enters as observed and carries no ``paper_setting``; a machine ancestor in a
rule's lineage forbids one; ``stated_reason`` and ``operator_words`` follow the origin) is only as
good as the intake that stamps it. The AI proposer's intake (plan T4.1) must take the origin from
the inbox a file arrived through, never from the file.

**Canonical JSON** is this module's own: sorted keys, no spaces, no NaN or infinity, string
keys only; and a file with a repeated key is refused rather than read as the last one.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from tbot.config import DEFAULTS
from tbot.shadow_learning.research.lab_gates import NEVER_LOOSENED
from tbot.shadow_learning.rules import bases
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.shadow_learning.rules.frozen import FrozenConfig, FrozenConfigError
from tbot.storage.config_table import BOUNDS, NEVER_SHARED, validate_overlay

__all__ = [
    "EXIT_BOUNDS", "FIELDS", "INSTRUMENT_BOUNDS", "RISK_BOUNDS", "SCHEMA_VERSION",
    "Refusal", "Rule", "RuleFileError", "canonical_json", "parse_rule_text", "render_file",
    "rule_hash", "template", "validate_rule",
]

SCHEMA_VERSION = 1

TEMPLATE_VOCABULARY = 1
"""The version ``rule_loop.py new`` writes: the OLDEST that can say what the template says, so a file nobody
changed is readable by the oldest code that knows the format. A rule that needs version 2 says so itself."""

FIELDS: Mapping[str, tuple[str, ...]] = {
    "header": ("schema", "vocabulary", "rule_id", "version", "parent", "origin", "hypothesis",
               "stated_reason", "status_wanted", "operator_words", "paper_setting",
               "entry", "instrument", "exit", "risk", "frozen_config"),
    "entry": ("base", "direction", "window", "conditions"),
    "window": ("start_minute", "end_minute"),
    "condition": ("feature", "op", "value"),
    "instrument": ("side", "dte_min", "dte_max", "delta_min", "delta_max", "cost_cap",
                   "max_spread_share"),
    "exit": ("stop_fraction", "max_hold_minutes", "overnight", "rungs", "agree", "on_target"),
    "risk": ("max_open_lots", "entries_per_day", "cooloff_minutes"),
    "paper_setting": ("key", "value"),
}
"""Every field the format has, by block. A field not listed here is refused by name."""

OPTIONAL_HEADER = frozenset({"operator_words", "paper_setting", "frozen_config"})
"""Header fields that may be left out (absent means null). Everything else must be present."""

BLOCKS_BY_ORIGIN = frozenset({"instrument", "risk"})
"""Blocks whose presence depends on the origin: required, except for a model or the council,
which may have neither. Checked after the origin is known."""

_RULE_ID = re.compile(r"^[a-z0-9][a-z0-9_@-]{0,63}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_HOLD = re.compile(r"^hold_while\(\s*([a-z0-9_]+)\s*(<=|>=|==|!=|<|>)\s*([^\s()]+)\s*\)$")

SESSION_MINUTES = 390
"""Minutes in a regular session, 09:30 to 16:00 Eastern."""

FLATTEN_MINUTES = 370
"""Minutes after the open at which the bot's own flatten runs (15:40 Eastern); a rule that
may not stay overnight is closed by then."""

INSTRUMENT_BOUNDS: Mapping[str, tuple[float, float]] = {
    "dte_min": BOUNDS["max_dte"],
    "dte_max": BOUNDS["max_dte"],
    "delta_min": (BOUNDS["single_leg_delta_min"][0], BOUNDS["single_leg_delta_max"][1]),
    "delta_max": (BOUNDS["single_leg_delta_min"][0], BOUNDS["single_leg_delta_max"][1]),
    "cost_cap": BOUNDS["max_cost_per_contract"],
    "max_spread_share": BOUNDS["max_spread_fraction"],
}
EXIT_BOUNDS: Mapping[str, tuple[float, float]] = {
    "stop_fraction": BOUNDS["long_term_stop_fraction"],
    "max_hold_minutes": (1, 129600),
}
RISK_BOUNDS: Mapping[str, tuple[float, float]] = {
    "max_open_lots": (1, BOUNDS["max_concurrent_positions"][1]),
    "entries_per_day": (1, 20),
    "cooloff_minutes": (0, 1440),
}

MAX_TEXT = {"hypothesis": 600, "stated_reason": 1000, "operator_words": 4000}


class RuleFileError(ValueError):
    """The text is not a JSON object this loop will read (bad JSON, NaN, a repeated key)."""


# --------------------------------------------------------------------- canonical JSON
def _duplicate_key_refusal(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    for key, value in pairs:
        if key in seen:
            raise RuleFileError(f"duplicate key {key!r} in a rule file: refused, not read as "
                                "the last one")
        seen[key] = value
    return seen


def _constant_refusal(name: str) -> Any:
    raise RuleFileError(f"{name} is not allowed in a rule file")


def parse_rule_text(text: str) -> dict[str, Any]:
    """Read rule-file text: one JSON object, no NaN or infinity, no repeated key."""
    try:
        value = json.loads(text, object_pairs_hook=_duplicate_key_refusal,
                           parse_constant=_constant_refusal)
    except json.JSONDecodeError as exc:
        raise RuleFileError(f"not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise RuleFileError("nested too deeply to read") from exc
    except ValueError as exc:               # a number of more than 4300 digits
        raise RuleFileError(f"a number is too long to read: {exc}") from exc
    if not isinstance(value, dict):
        raise RuleFileError(f"a rule file holds one JSON object, found {type(value).__name__}")
    return value


def _finite(value: Any) -> bool:
    """True for a number a float can hold. A 400-digit integer is a number but not one: it is
    refused, where ``math.isfinite`` would raise ``OverflowError``."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _check_plain(obj: Any, where: str = "$") -> None:
    if obj is None or isinstance(obj, (bool, int, str)):
        return
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"{where}: {obj!r} is not allowed in canonical JSON")
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise ValueError(f"{where}: key {key!r} is not text")
            _check_plain(value, f"{where}.{key}")
        return
    if isinstance(obj, (list, tuple)):
        for i, value in enumerate(obj):
            _check_plain(value, f"{where}[{i}]")
        return
    raise ValueError(f"{where}: {type(obj).__name__} is not JSON")


def canonical_json(obj: Any) -> str:
    """Sorted keys, no spaces, no NaN or infinity, string keys only."""
    _check_plain(obj)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def render_file(data: Mapping[str, Any]) -> str:
    """The text a registered rule is stored as: sorted keys, two-space indent, one newline."""
    _check_plain(data)
    return json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def rule_hash(data: Mapping[str, Any]) -> str:
    """SHA-256 over the vocabulary version, entry, instrument, exit, risk and the hashed part of
    the frozen config. The vocabulary version is in it because a feature that is recomputed
    under a new version is a different rule even when its words are the same."""
    frozen = data.get("frozen_config")
    if not isinstance(frozen, Mapping):
        raise ValueError("a rule with no frozen config has no hash")
    part = {
        "vocabulary": data["vocabulary"],
        "entry": data["entry"], "instrument": data.get("instrument"), "exit": data["exit"],
        "risk": data.get("risk"),
        "frozen_config": {k: frozen[k] for k in ("schema", "values", "declared")},
    }
    return hashlib.sha256(canonical_json(part).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------- the results
@dataclass(frozen=True)
class Rule:
    """A rule that passed. ``data`` is the normalised rule; ``rule_hash`` is None until it
    has a frozen config. ``notes`` are things the validator wants said (not faults)."""

    data: dict[str, Any]
    rule_hash: str | None
    notes: tuple[str, ...] = ()
    frozen: FrozenConfig | None = None

    @property
    def rule_id(self) -> str:
        return self.data["rule_id"]

    @property
    def version(self) -> int:
        return self.data["version"]

    @property
    def origin(self) -> str:
        return self.data["origin"]

    @property
    def status_wanted(self) -> str:
        return self.data["status_wanted"]

    @property
    def base(self) -> str:
        return self.data["entry"]["base"]


@dataclass(frozen=True)
class Refusal:
    """A rule that did not pass, with every reason found."""

    rule_id: str | None
    reasons: tuple[str, ...]

    @property
    def reason(self) -> str:
        return "; ".join(self.reasons)


# --------------------------------------------------------------------------- checks
class _Check:
    """Collects faults; each ``take_*`` returns the normalised value or None on a fault."""

    def __init__(self) -> None:
        self.problems: list[str] = []

    def bad(self, where: str, message: str) -> None:
        self.problems.append(f"{where}: {message}")

    def obj(self, value: Any, where: str, block: str, *, required: tuple[str, ...] | None = None
            ) -> dict[str, Any] | None:
        """``value`` must be an object whose keys are the block's fields; report the rest."""
        if not isinstance(value, dict):
            self.bad(where, f"must be an object, found {type(value).__name__}")
            return None
        allowed = FIELDS[block]
        for key in value:
            if key not in allowed:
                self.bad(f"{where}.{key}", f"unknown field (the {block} block has "
                         f"{list(allowed)})")
        for key in (allowed if required is None else required):
            if key not in value:
                self.bad(f"{where}.{key}", "required field is missing")
        return value

    def whole(self, value: Any, where: str, lo: int, hi: int) -> int | None:
        if type(value) is not int:
            self.bad(where, f"must be a whole number, found {value!r}")
            return None
        if not lo <= value <= hi:
            self.bad(where, f"{value} is outside {lo} to {hi}; refused, not clamped")
            return None
        return value

    def real(self, value: Any, where: str, lo: float, hi: float) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self.bad(where, f"must be a number, found {value!r}")
            return None
        if not _finite(value):
            self.bad(where, "is not a finite number a float can hold")
            return None
        if not lo <= value <= hi:
            self.bad(where, f"{value} is outside {lo} to {hi}; refused, not clamped")
            return None
        return float(value)

    def choice(self, value: Any, where: str, options: tuple[Any, ...]) -> Any:
        if not isinstance(value, str) or value not in options:
            self.bad(where, f"{value!r} is not one of {list(options)}")
            return None
        return value

    def text(self, value: Any, where: str, *, limit: int, nullable: bool) -> str | None:
        if value is None:
            if not nullable:
                self.bad(where, "required text is missing")
            return None
        if not isinstance(value, str) or not value.strip():
            self.bad(where, "must be non-empty text" + (" or null" if nullable else ""))
            return None
        if len(value) > limit:
            self.bad(where, f"is {len(value)} characters; the limit is {limit}")
            return None
        return value


def _condition(c: _Check, raw: Any, where: str, scope: str, version: int = 1) -> dict[str, Any] | None:
    """One ``{feature, op, value}``. ``scope`` is ``entry`` or ``hold``; ``version`` is the vocabulary version the file
    names (a feature newer than it is refused, as a rung is: a file keeps the version it names)."""
    node = c.obj(raw, where, "condition")
    if node is None or any(k not in node for k in FIELDS["condition"]):
        return None
    name, op, value = node["feature"], node["op"], node["value"]
    feature = vocab.FEATURES.get(name) if isinstance(name, str) else None
    if feature is None:
        c.bad(f"{where}.feature", f"{name!r} is not a feature; the vocabulary has "
              f"{sorted(vocab.FEATURES)}")
        return None
    since = vocab.FEATURE_SINCE.get(name, 1)
    if since > version:
        c.bad(f"{where}.feature", f"{name!r} needs vocabulary {since}, and this file says vocabulary {version}")
        return None
    if feature.scope not in (scope, "both"):
        c.bad(f"{where}.feature", f"{name!r} is a {feature.scope}-only feature, not an {scope} "
              "feature" if scope == "entry" else
              f"{name!r} is an {feature.scope}-only feature and cannot be used in on_target "
              "hold_while (it is not a hold feature)")
        return None
    if op not in feature.ops:
        c.bad(f"{where}.op", f"{op!r} is not one of {list(feature.ops)} for {name}")
        return None
    normal = _grid_value(c, value, f"{where}.value", feature)
    if normal is None:
        return None
    return {"feature": name, "op": op, "value": normal[0]}


def _grid_value(c: _Check, value: Any, where: str, feature: vocab.Feature) -> tuple[Any] | None:
    """The value on the feature's grid, normalised; a 1-tuple so a falsy value is a result."""
    if feature.kind == "number":
        ok = (not isinstance(value, bool) and isinstance(value, (int, float))
              and _finite(value) and any(value == g for g in feature.grid))
        normal = float(value) if ok else None
    elif feature.kind == "flag":
        ok = isinstance(value, bool)
        normal = value if ok else None
    else:
        ok = isinstance(value, str) and value in feature.grid
        normal = value if ok else None
    if not ok:
        c.bad(where, f"{value!r} is not on the grid of {feature.name}: {list(feature.grid)} "
              "(refused, not snapped to the nearest)")
        return None
    return (normal,)


def _entry(c: _Check, raw: Any, version: int = 1) -> dict[str, Any] | None:
    node = c.obj(raw, "entry", "entry")
    if node is None:
        return None
    base = node.get("base")
    if isinstance(base, str) and base in vocab.REFUSED_BASES:
        c.bad("entry.base", f"{base!r} is refused: {vocab.REFUSED_BASES[base]}")
        base = None
    elif "base" in node:
        base = c.choice(base, "entry.base", vocab.BASES)
    direction = c.choice(node["direction"], "entry.direction", vocab.DIRECTIONS) \
        if "direction" in node else None

    window = None
    if "window" in node and node["window"] is not None:
        w = c.obj(node["window"], "entry.window", "window")
        if w is not None and all(k in w for k in FIELDS["window"]):
            start = c.whole(w["start_minute"], "entry.window.start_minute", 0, SESSION_MINUTES)
            end = c.whole(w["end_minute"], "entry.window.end_minute", 0, SESSION_MINUTES)
            if start is not None and end is not None:
                if start >= end:
                    c.bad("entry.window", f"start_minute {start} is not before end_minute {end}")
                else:
                    window = {"start_minute": start, "end_minute": end}

    conditions: list[dict[str, Any]] = []
    raw_conditions = node.get("conditions")
    if "conditions" in node:
        if not isinstance(raw_conditions, list):
            c.bad("entry.conditions", "must be a list")
        elif len(raw_conditions) > 3:
            c.bad("entry.conditions", f"{len(raw_conditions)} conditions; at most 3 are allowed")
        else:
            for i, item in enumerate(raw_conditions):
                cond = _condition(c, item, f"entry.conditions[{i}]", "entry", version)
                if cond is not None:
                    conditions.append(cond)

    if base in ("none", "clock") and direction in ("base", "inverse"):
        c.bad("entry.direction", f"a rule with base {base!r} has no reading of its own to follow; "
              "say 'up' or 'down'")
    if base == "none" and "conditions" in node and isinstance(raw_conditions, list) \
            and not raw_conditions:
        c.bad("entry.conditions", "a rule with base 'none' needs at least one condition: "
              "nothing else says when to enter")
    if base == "clock" and "window" in node and node["window"] is None:
        c.bad("entry.window", "a rule with base 'clock' needs a window: it enters when the "
              "window opens")
    return {"base": base, "direction": direction, "window": window, "conditions": conditions}


def _instrument(c: _Check, raw: Any, direction: str | None) -> dict[str, Any] | None:
    node = c.obj(raw, "instrument", "instrument")
    if node is None:
        return None
    out: dict[str, Any] = {}
    if "side" in node:
        out["side"] = c.choice(node["side"], "instrument.side", vocab.SIDES)
    for key in ("dte_min", "dte_max"):
        if key in node:
            out[key] = c.whole(node[key], f"instrument.{key}", *map(int, INSTRUMENT_BOUNDS[key]))
    for key in ("delta_min", "delta_max", "cost_cap", "max_spread_share"):
        if key in node:
            out[key] = c.real(node[key], f"instrument.{key}", *INSTRUMENT_BOUNDS[key])
    lo, hi = out.get("dte_min"), out.get("dte_max")
    if lo is not None and hi is not None and lo > hi:
        c.bad("instrument.dte_min", f"dte_min={lo} is above dte_max={hi}")
    lo, hi = out.get("delta_min"), out.get("delta_max")
    if lo is not None and hi is not None and lo >= hi:
        c.bad("instrument.delta_min", f"delta_min={lo} is not below delta_max={hi}")
    side = out.get("side")
    if side in ("call", "put") and direction in ("up", "down") \
            and (direction == "up") != (side == "call"):
        c.bad("instrument.side", f"side {side!r} contradicts entry.direction {direction!r}: "
              "an up bet is a call and a down bet is a put")
    return out


def _rung(c: _Check, raw: Any, where: str, version: int = 1) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        c.bad(where, f"must be an object, found {type(raw).__name__}")
        return None
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in vocab.RUNG_KINDS:
        c.bad(f"{where}.kind", f"{kind!r} is not one of {sorted(vocab.RUNG_KINDS)}")
        return None
    since = vocab.RUNG_SINCE.get(kind, 1)
    if since > version:
        c.bad(f"{where}.kind", f"{kind!r} needs vocabulary {since}, and this file says vocabulary {version}")
        return None
    param, grid = vocab.RUNG_KINDS[kind]
    extra = sorted(set(raw) - {"kind", param})
    if extra:
        c.bad(where, f"unknown field {extra} (a {kind} rung has only 'kind' and {param!r})")
        return None
    if param not in raw:
        c.bad(f"{where}.{param}", "required field is missing")
        return None
    value = raw[param]
    if param == "profile":                                               # a named profile: text, on the grid
        ok = isinstance(value, str) and value in grid
    elif isinstance(grid[0], int) and not isinstance(grid[0], bool):     # a whole-number grid
        ok = type(value) is int and value in grid
    else:
        ok = (value == "base" and "base" in grid) or (
            isinstance(value, (int, float)) and not isinstance(value, bool)
            and _finite(value) and any(value == g for g in grid if g != "base"))
    if not ok:
        c.bad(f"{where}.{param}", f"{value!r} is not on the grid of a {kind} rung: "
              f"{list(grid)} (refused, not snapped to the nearest)")
        return None
    if param == "profile" or (isinstance(grid[0], int) and not isinstance(grid[0], bool)):
        return {"kind": kind, param: value}
    return {"kind": kind, param: value if isinstance(value, str) else float(value)}


def _render_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return repr(value) if isinstance(value, float) else str(value)


def _on_target(c: _Check, raw: Any, rungs: list[dict[str, Any]], version: int = 1) -> str | None:
    if raw == "sell":
        return "sell"
    match = _HOLD.match(raw) if isinstance(raw, str) else None
    if match is None:
        c.bad("exit.on_target", f"{raw!r} is not 'sell' or 'hold_while(<feature> <op> <value>)'")
        return None
    name, op, token = match.groups()
    low = token.lower()
    if low in ("true", "false"):
        value: Any = low == "true"
    else:
        try:
            value = float(token)
            if not math.isfinite(value):
                value = token
        except ValueError:
            value = token
    cond = _condition(c, {"feature": name, "op": op, "value": value}, "exit.on_target", "hold", version)
    if cond is None:
        return None
    if not any(r["kind"] == "target" for r in rungs):
        c.bad("exit.on_target", "hold_while holds a position past its target, so the exit "
              "block needs a 'target' rung")
        return None
    return f"hold_while({cond['feature']} {cond['op']} {_render_value(cond['value'])})"


def _exit(c: _Check, raw: Any, version: int = 1, base: str | None = None) -> dict[str, Any] | None:
    node = c.obj(raw, "exit", "exit")
    if node is None:
        return None
    out: dict[str, Any] = {}
    if "stop_fraction" in node:
        out["stop_fraction"] = c.real(node["stop_fraction"], "exit.stop_fraction",
                                      *EXIT_BOUNDS["stop_fraction"])
    if "max_hold_minutes" in node:
        out["max_hold_minutes"] = c.whole(node["max_hold_minutes"], "exit.max_hold_minutes",
                                          *map(int, EXIT_BOUNDS["max_hold_minutes"]))
    if "overnight" in node:
        if isinstance(node["overnight"], bool):
            out["overnight"] = node["overnight"]
        else:
            c.bad("exit.overnight", f"must be true or false, found {node['overnight']!r}")
    rungs: list[dict[str, Any]] = []
    if "rungs" in node:
        raw_rungs = node["rungs"]
        if not isinstance(raw_rungs, list):
            c.bad("exit.rungs", "must be a list")
        elif len(raw_rungs) > 3:
            c.bad("exit.rungs", f"{len(raw_rungs)} rungs; at most 3 are allowed")
        else:
            for i, item in enumerate(raw_rungs):
                rung = _rung(c, item, f"exit.rungs[{i}]", version)
                if rung is not None:
                    rungs.append(rung)
            kinds = [r["kind"] for r in rungs]
            if len(set(kinds)) != len(kinds):
                c.bad("exit.rungs", "each kind of rung may be used once")
            out["rungs"] = rungs
    if "agree" in node:
        n = len(node["rungs"]) if isinstance(node.get("rungs"), list) else 0
        if type(node["agree"]) is not int:
            c.bad("exit.agree", f"must be a whole number, found {node['agree']!r}")
        elif (n == 0 and node["agree"] != 0) or (n > 0 and not 1 <= node["agree"] <= n):
            c.bad("exit.agree", f"{node['agree']} must agree, but there are {n} rung(s): use 0 "
                  "for none, otherwise 1 to the number of rungs")
        else:
            out["agree"] = node["agree"]
    if "on_target" in node:
        out["on_target"] = _on_target(c, node["on_target"], rungs, version)
    _floor_ride_rules(c, out, base)
    if out.get("overnight") is False and isinstance(out.get("max_hold_minutes"), int) \
            and out["max_hold_minutes"] > SESSION_MINUTES:
        c.bad("exit.overnight", f"overnight is false but max_hold_minutes is "
              f"{out['max_hold_minutes']}, more than one session of {SESSION_MINUTES}")
    return out


def _oldest_version(exit_: Mapping[str, Any], entry: Mapping[str, Any] | None = None) -> int:
    """The oldest vocabulary version that can say what the rule says: the newest ``RUNG_SINCE`` among the exit's rungs and
    the newest ``FEATURE_SINCE`` among the entry's conditions and the exit's ``hold_while`` feature (1 when nothing in
    them is newer than version 1)."""
    rungs = exit_.get("rungs")
    kinds = [r.get("kind") for r in rungs if isinstance(r, Mapping)] if isinstance(rungs, list) else []
    needed = [vocab.RUNG_SINCE.get(kind, 1) for kind in kinds]
    names = [cond.get("feature") for cond in ((entry or {}).get("conditions") or []) if isinstance(cond, Mapping)]
    hold = exit_.get("on_target")
    match = _HOLD.match(hold) if isinstance(hold, str) else None
    if match is not None:
        names.append(match.group(1))
    needed += [vocab.FEATURE_SINCE.get(name, 1) for name in names if isinstance(name, str)]
    return max([1, *needed])


def _floor_ride_rules(c: _Check, out: Mapping[str, Any], base: str | None) -> None:
    """What a ``floor_ride`` rung needs around it (vocabulary 2). It rides past the base's own take-profit, so
    the rule needs a ``target`` rung of ``"base"`` (R6 and the picker still read +15% as live does), it sells
    the same day, it does not also hold past the target, and it is the ``long_term`` exit."""
    rungs = out.get("rungs")
    if not isinstance(rungs, list) or not any(r.get("kind") == "floor_ride" for r in rungs):
        return
    others = sorted({str(r.get("kind")) for r in rungs} - {"target", "floor_ride"})
    if others:
        # 22 Nov review, S4: in the replay the ride's HOLD is returned before the trend and give-back code, so a
        # give_back or trend_turn rung beside it would act only between +10% and +15% and never above the target
        # while the ride is armed. Nobody specified that, so the combination is refused, not run.
        c.bad("exit.rungs", f"a floor_ride rule has only a 'target' rung and the floor_ride rung: {others} beside it "
              "would act in ways nobody specified (the ride decides what happens above its floor)")
    target = [r for r in rungs if r.get("kind") == "target"]
    if not target:
        c.bad("exit.rungs", "a floor_ride rung rides past the target, so the exit block needs a 'target' rung")
    elif target[0].get("fraction") != "base":
        c.bad("exit.rungs", "a floor_ride rung rides past the base's own take-profit: its target rung must be "
              "'base' (the profile's numbers assume the live 15%), not "
              f"{target[0].get('fraction')!r}")
    if out.get("overnight") is not False:
        c.bad("exit.overnight", "a floor_ride rule sells the same day (the ride never passes 15:40): overnight "
              "must be false")
    if out.get("on_target") not in (None, "sell"):
        c.bad("exit.on_target", "a floor_ride rule may not also use hold_while: both would decide what happens "
              "at the target")
    if base is not None and base != "long_term":
        c.bad("exit.rungs", f"floor_ride is a rung of the long_term exit; this rule's entry.base is {base!r}")


def _risk(c: _Check, raw: Any) -> dict[str, Any] | None:
    node = c.obj(raw, "risk", "risk")
    if node is None:
        return None
    return {key: c.whole(node[key], f"risk.{key}", *map(int, RISK_BOUNDS[key]))
            for key in FIELDS["risk"] if key in node}


# --------------------------------------------------------------- paper setting
def _why_not_a_paper_setting(key: Any) -> str | None:
    """The reason ``key`` may not be a ``paper_setting``, or None if the allow-list has it."""
    if not isinstance(key, str):
        return "the key must be text"
    if key in vocab.PAPER_SETTING_KEYS:
        return None
    if key in NEVER_LOOSENED:
        return (f"{key} is in lab_gates.NEVER_LOOSENED (the fill model, fees, R6, the live "
                "desk's own bar and cap, capital, halts, the sample floor): a rule may never set it")
    if key.endswith("_mode"):
        return (f"{key} is a *_mode key: it switches a strategy between acting and shadow, and "
                "a rule may never set one")
    if key not in DEFAULTS:
        return f"{key!r} is not a setting the bot has"
    if key in NEVER_SHARED:
        return (f"{key} is never shared through the settings table (a path, credential, "
                "identity or mode flag)")
    if key == "long_term_target_dte":
        return (f"{key} has no field in the rule format (a rule says the smallest and largest "
                "expiry, not the one it prefers), so no rule can be equal to the strategy that "
                "setting would make")
    named = (("capital", "a capital key"), ("drawdown", "a halt key"), ("halt", "a halt key"),
             ("kill", "a kill-switch key"), ("stop", "an exit key"),
             ("take_profit", "an exit key"), ("hold", "an exit key"),
             ("flatten", "an exit key"), ("enabled", "a switch"),
             ("max_cost", "a per-contract money cap"), ("budget", "a money budget"),
             ("exposure", "a risk limit"), ("loss", "a risk limit"), ("risk", "a risk key"))
    for token, kind in named:
        if token in key:
            return f"{key} is {kind}: a rule may never set it (only long_term entry-side keys)"
    return (f"{key} is not on the allow-list of long_term entry-side keys "
            f"{list(vocab.PAPER_SETTING_KEYS)}")


PAPER_SETTING_FIELD = {
    "long_term_max_fires_per_day": ("risk", "entries_per_day"),
    "long_term_min_dte": ("instrument", "dte_min"),
    "long_term_max_dte": ("instrument", "dte_max"),
}
"""The one field of the rule each allowed key stands for."""


def _diff(expected: Any, actual: Any, path: str) -> list[str]:
    """Where ``actual`` differs from ``expected``, one line each, by path."""
    if isinstance(expected, Mapping) and isinstance(actual, Mapping):
        out: list[str] = []
        for key in sorted(set(expected) | set(actual)):
            out += _diff(expected.get(key, "<missing>"), actual.get(key, "<missing>"),
                         f"{path}.{key}")
        return out
    return [] if expected == actual else [
        f"{path} is {actual!r} in the rule but {expected!r} in the strategy"]


def _loosening(key: str, value: int, config: Mapping[str, Any]) -> str | None:
    """Why ``value`` loosens what the freeze says, or None if it only tightens or keeps it.

    A rule's setting may make paper MORE careful than the freeze and never less: more entries
    a day, a shorter minimum expiry or an expiry beyond what the book records and the chain
    fetch warms would each widen what the strategy buys."""
    if key == "long_term_max_fires_per_day":
        limit = config[key]
        return None if value <= limit else (
            f"{key}={value} would loosen the frozen {limit}: a rule's setting may only tighten")
    if key == "long_term_min_dte":
        limit = config[key]
        return None if value >= limit else (
            f"{key}={value} would loosen the frozen {limit}: a rule's setting may only tighten")
    ceiling = min(config["long_term_max_dte"], config["option_book_max_dte"],
                  config["chain_warm_max_dte"])
    return None if value <= ceiling else (
        f"{key}={value} would loosen the ceiling of {ceiling} (the smallest of the frozen "
        f"long_term_max_dte {config['long_term_max_dte']}, option_book_max_dte "
        f"{config['option_book_max_dte']} and chain_warm_max_dte {config['chain_warm_max_dte']}): "
        "a rule's setting may only tighten")


def _paper_setting(c: _Check, raw: Any, *, origin: str | None, blocks: Mapping[str, Any],
                   config: Mapping[str, Any]) -> dict[str, Any] | None:
    """Check a ``paper_setting``. ``blocks`` holds the rule's normalised entry, instrument,
    exit and risk; ``config`` is its freeze (the code defaults when it has none yet).

    A setting is accepted only if all of these hold (register R3b-B2, review B3-B5):
    the origin is a person (not a model, the council or a learner); the key is on the
    allow-list; the rule's base is ``long_term``; the value is inside the settings table's
    range and only TIGHTENS what the freeze says; and the rule equals the ``long_term``
    strategy written from the same freeze in every block except the one field the key stands
    for. The last check is what makes the setting mean "paper becomes this rule".

    A value EQUAL to the freeze is refused too ("changes nothing"): the rule's blocks would then
    equal the ``long_term@base`` control's, and because a setting is not hashed the rule would
    have the control's hash. Registered first, it would make the control refuse as a duplicate,
    and later it could pass for a switch that switches nothing.

    **Judged against the REGISTRATION-time freeze (review V3).** "Only tightens" and "equals the
    strategy" are checked against the configuration frozen into this rule when it was
    registered, not against paper as it is when someone acts on the setting. The automatic
    switch (plan T5.6) MUST re-check both against the LIVE paper configuration at the moment it
    writes: with a rollback row ``long_term_max_fires_per_day`` = 1 in force, a rule registered
    under a freeze of 10 with a setting of 5 passes here and would LOOSEN live paper.

    **Origin is self-declared (review V6).** ``origin`` is a field of the file, and so are the
    ancestry checks that rest on it (this function's refusal of a model, council or learner
    setting, and the store's refusal of a machine lineage). They hold only if whatever takes a
    machine's file in (the AI proposer's intake, plan T4.1) stamps the origin from the inbox the
    file arrived through, never from the file's own text.

    **What a setting is not (review V8).** Narrowing a dte band is not strictly less risk: a
    lower ``long_term_max_dte`` buys contracts that decay faster. The rule is "tighter than the
    freeze", which is what is checked. And a setting cannot be added to a rule that is already
    registered: it is not hashed, so a later version that only adds one has the hash of the
    version before it and the store refuses it as a duplicate. A setting is chosen when the
    rule is first registered.

    **Not checked here, and a T5.6 task:** the replay-equivalence check of R3b-B2 (that
    ``long_term@base`` replayed with the setting applied reproduces this rule's own lots
    exactly). Equality of the blocks says the rule is written as the strategy would be; only a
    replay says it behaves as the strategy would. A setting must not reach paper before that
    check has passed.
    """
    if raw is None:
        return None
    if origin in vocab.MACHINE_ORIGINS:
        c.bad("paper_setting", f"a {origin} rule may carry no paper_setting: nothing a model, "
              "the council or a learner wrote may reach a paper setting")
        return None
    node = c.obj(raw, "paper_setting", "paper_setting")
    if node is None or "key" not in node or "value" not in node:
        return None
    key, value = node["key"], node["value"]
    why = _why_not_a_paper_setting(key)
    if why is not None:
        c.bad("paper_setting.key", why)
        return None
    entry = blocks["entry"]
    if entry is None or entry["base"] != "long_term":
        c.bad("paper_setting", f"{key} is a long_term setting, but this rule's base is "
              f"{entry['base'] if entry else None!r}")
        return None
    accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
    if complaints or key not in accepted:
        c.bad("paper_setting.value", "; ".join(complaints) or f"{value!r} was not accepted")
        return None
    value = accepted[key]
    try:
        loosens = _loosening(key, value, config)
        dte = {k: config[k] for k in ("long_term_min_dte", "long_term_target_dte",
                                      "long_term_max_dte")}
        derived = bases.base_blocks("long_term", config)
    except LookupError as exc:
        c.bad("paper_setting", f"the freeze lacks {exc}: the setting cannot be judged")
        return None
    if loosens is not None:
        c.bad("paper_setting.value", loosens)
        return None
    if value == config[key]:
        c.bad("paper_setting.value", f"{key}={value} is the value the freeze already runs: a "
              "setting that changes nothing is not a switch, and a rule carrying one would "
              "have the hash of the long_term@base control")
        return None
    if key in dte:
        dte[key] = value
        if not dte["long_term_min_dte"] <= dte["long_term_target_dte"] <= dte["long_term_max_dte"]:
            c.bad("paper_setting.value", f"{key}={value} breaks the order min_dte <= "
                  f"target_dte <= max_dte against the other two ({dte})")
            return None
    if derived is None:
        c.bad("paper_setting", "the long_term strategy cannot be written from this freeze, so "
              "the rule cannot be compared with it")
        return None
    block, field = PAPER_SETTING_FIELD[key]
    derived[block][field] = value
    if any(blocks[name] is None for name in derived):
        return None                               # a block already failed; it was said
    diffs = _diff(derived, dict(blocks), "rule")
    if diffs:
        c.bad("paper_setting", f"{key}={value} would not make the coded strategy equal this "
              "rule: it must equal the long_term strategy in every block except "
              f"{block}.{field}; " + "; ".join(diffs[:6])
              + (f"; and {len(diffs) - 6} more" if len(diffs) > 6 else ""))
        return None
    return {"key": key, "value": value}


# ------------------------------------------------------------------- the validator
def validate_rule(raw: Any, *, frozen: FrozenConfig | None = None,
                  dead_families: vocab.DeadFamilies | None = None,
                  registered: bool = False) -> Rule | Refusal:
    """Turn raw JSON into a normalised :class:`Rule`, or a :class:`Refusal` with every reason.

    ``frozen``: the freeze to attach (a new rule). It is written into the rule and the rule
    gets its hash. Without it the rule is checked but has no hash.
    ``dead_families``: a rule that falls in one needs a ``stated_reason``. None means the
    check was not made, and a note says so.
    ``registered``: the rule is read back from the store, so ``frozen_config`` must be
    present and valid, and ``dead_families`` is not consulted (a newer list must not
    unregister an old rule).

    Never clamps, never guesses a missing value, never raises on bad input (a ``TypeError``
    is raised only for a wrong KIND of argument, which is a bug in the caller).
    """
    if frozen is not None and not isinstance(frozen, FrozenConfig):
        raise TypeError("frozen must be a FrozenConfig")
    if not isinstance(raw, dict):
        return Refusal(None, (f"a rule is a JSON object, found {type(raw).__name__}",))
    try:
        return _validate(raw, frozen, dead_families, registered)
    except (OverflowError, RecursionError) as exc:
        # A last resort: a value this validator could not even look at. Said, never raised.
        return Refusal(raw.get("rule_id") if isinstance(raw.get("rule_id"), str) else None,
                       (f"the rule holds a value too large or too deep to read "
                        f"({type(exc).__name__})",))
    except ValueError as exc:
        if "digits" not in str(exc):                 # only the integer-size limit is ours to say
            raise
        return Refusal(raw.get("rule_id") if isinstance(raw.get("rule_id"), str) else None,
                       (f"the rule holds a number too long to read: {exc}",))


def _validate(raw: dict[str, Any], frozen: FrozenConfig | None,
              dead_families: vocab.DeadFamilies | None, registered: bool) -> Rule | Refusal:
    c = _Check()
    rule_id_raw = raw.get("rule_id")
    rule_id = rule_id_raw if isinstance(rule_id_raw, str) and _RULE_ID.match(rule_id_raw) else None
    node = c.obj(raw, "$", "header", required=tuple(
        k for k in FIELDS["header"] if k not in OPTIONAL_HEADER | BLOCKS_BY_ORIGIN))
    if node is None:
        return Refusal(None, tuple(c.problems))
    notes: list[str] = []

    if node.get("schema") != SCHEMA_VERSION or isinstance(node.get("schema"), bool):
        c.bad("schema", f"{node.get('schema')!r} is not the format version {SCHEMA_VERSION}")
    file_version = node.get("vocabulary")
    if file_version not in vocab.VOCABULARY_VERSIONS or isinstance(file_version, bool) \
            or type(file_version) is not int:
        c.bad("vocabulary", f"{file_version!r} is not a vocabulary version this code "
              f"knows (it knows {', '.join(str(v) for v in vocab.VOCABULARY_VERSIONS)})")
        file_version = None
    if "rule_id" in node and rule_id is None:
        c.bad("rule_id", f"{rule_id_raw!r} must be 1 to 64 characters of a-z, 0-9, _, @ or -, "
              "starting with a letter or digit")
    version = node.get("version")
    if "version" in node and (type(version) is not int or version < 1):
        c.bad("version", f"{version!r} must be a whole number of 1 or more")
        version = None
    parent = node.get("parent")
    if "parent" in node:
        is_hash = isinstance(parent, str) and bool(_HEX64.match(parent))
        if version == 1:
            if parent is not None:
                c.bad("parent", "a first version has no parent")
        elif isinstance(version, int):
            if not is_hash:
                c.bad("parent", "a later version names the hash of the version it replaces "
                      "(64 hex characters)")
        elif parent is not None and not is_hash:
            c.bad("parent", "must be null or a 64-character hash")
    origin = c.choice(node["origin"], "origin", vocab.ORIGINS) if "origin" in node else None
    status = c.choice(node["status_wanted"], "status_wanted", vocab.STATUSES) \
        if "status_wanted" in node else None

    hypothesis = c.text(node.get("hypothesis"), "hypothesis", limit=MAX_TEXT["hypothesis"],
                        nullable=False) if "hypothesis" in node else None
    if hypothesis is not None and hypothesis.strip().lower().startswith("todo"):
        c.bad("hypothesis", "still reads as the template's TODO: say what this rule tests")
        hypothesis = None
    stated = c.text(node.get("stated_reason"), "stated_reason",
                    limit=MAX_TEXT["stated_reason"], nullable=True) \
        if "stated_reason" in node else None
    words = None
    if origin == "operator":
        words = c.text(node.get("operator_words"), "operator_words",
                       limit=MAX_TEXT["operator_words"], nullable=False)
    elif origin is not None and node.get("operator_words") is not None:
        c.bad("operator_words", f"only a rule with origin 'operator' carries operator_words; "
              f"this rule's origin is {origin!r} (put where the idea came from in stated_reason)")

    # entry first: instrument and paper_setting depend on it.
    entry = _entry(c, node.get("entry"), file_version or 1) if "entry" in node else None
    base = entry["base"] if entry else None
    direction = entry["direction"] if entry else None

    no_blocks = origin in vocab.MODEL_ORIGINS
    instrument = risk = None
    for name, value in (("instrument", node.get("instrument")), ("risk", node.get("risk"))):
        if no_blocks:
            if value is not None:
                c.bad(name, f"a {origin} rule has no {name} block: code fills it from the "
                      "base's own values")
        elif value is None:
            if name in node or origin is not None:
                c.bad(name, "required block is missing" if name not in node
                      else "must be an object for this origin")
        elif name == "instrument":
            instrument = _instrument(c, value, direction)
        else:
            risk = _risk(c, value)
    exit_ = _exit(c, node.get("exit"), file_version or 1, base) if "exit" in node else None
    if file_version is not None and exit_ is not None:
        needed = _oldest_version(exit_, entry)
        if file_version > needed:
            # 22 Nov review, S5: the version is in the hash, so a v2 copy of a v1 rule would register beside it
            # (two slots, two trials, one piece of evidence judged twice). The oldest version that can say what
            # the file says is the only one accepted, as the template writes it.
            c.bad("vocabulary", f"vocabulary {file_version} is more than this rule says: nothing in it needs "
                  f"more than vocabulary {needed}, so write it as vocabulary {needed} (one rule has one hash; a "
                  "copy under another version would be registered and judged twice)")

    # frozen config: written by the loop, never by hand. Rebuilt FIRST on a read-back, so that
    # everything below is judged against the freeze the rule was registered under and not
    # against today's defaults (review B2).
    frozen_record: dict[str, Any] | None = None
    if registered:
        raw_frozen = node.get("frozen_config")
        if raw_frozen is None:
            c.bad("frozen_config", "a registered rule must carry its frozen config")
        else:
            try:
                frozen = FrozenConfig.from_record(raw_frozen)
            except FrozenConfigError as exc:
                c.bad("frozen_config", str(exc))
                frozen = None
    elif node.get("frozen_config") is not None:
        c.bad("frozen_config", "is written by the loop at registration, never by hand")
    if frozen is not None:
        frozen_record = frozen.record()
    config = bases.config_for(frozen)
    blocks = {"entry": entry, "instrument": instrument, "exit": exit_, "risk": risk}

    # status against origin and the control list.
    if origin in vocab.MACHINE_ORIGINS and status is not None and status != "observed":
        c.bad("status_wanted", f"a rule made by {origin} enters as 'observed', not {status!r}")
    if status == "control" and origin not in vocab.MACHINE_ORIGINS:
        want = vocab.CONTROL_RULE_IDS.get(rule_id or "")
        if want is None:
            c.bad("status_wanted", f"{rule_id!r} is not a control: only "
                  f"{sorted(vocab.CONTROL_RULE_IDS)} may ask for 'control'")
        elif base is not None and base != want:
            c.bad("status_wanted", f"control {rule_id} copies the {want} strategy, but the "
                  f"entry base is {base!r}")
        elif all(blocks[name] is not None for name in blocks):
            derived = bases.control_blocks(rule_id or "", want, config)
            if derived is None:
                c.bad("status_wanted", f"the {want} strategy cannot be written from this "
                      "freeze, so a control for it cannot be checked")
            else:
                diffs = _diff(derived, blocks, "rule")
                if diffs:
                    c.bad("status_wanted", f"control {rule_id} must be the {want} strategy as "
                          "the freeze runs it; " + "; ".join(diffs[:6])
                          + (f"; and {len(diffs) - 6} more" if len(diffs) > 6 else ""))
        if node.get("paper_setting") is not None:
            c.bad("paper_setting", "a control carries no paper_setting")
    elif rule_id in vocab.CONTROL_RULE_IDS and status is not None and status != "control":
        c.bad("status_wanted", f"{rule_id} names a control, so its status must be 'control'")

    paper = _paper_setting(c, node.get("paper_setting"), origin=origin, blocks=blocks,
                           config=config) if "paper_setting" in node else None

    # dead families: a rule in one needs a stated reason.
    normalised: dict[str, Any] = {
        "schema": SCHEMA_VERSION, "vocabulary": file_version, "rule_id": rule_id,
        "version": version, "parent": parent, "origin": origin, "hypothesis": hypothesis,
        "stated_reason": stated, "status_wanted": status, "operator_words": words,
        "paper_setting": paper, "entry": entry, "instrument": instrument, "exit": exit_,
        "risk": risk, "frozen_config": frozen_record,
    }
    if not registered and status != "control" and not c.problems:
        if dead_families is None:
            notes.append("the dead-family list was not checked (none was given)")
        else:
            notes.extend(dead_families.notes)
            hits = dead_families.matching(normalised)
            if hits and stated is None:
                c.bad("stated_reason", f"the rule falls in dead families {hits}; the research "
                      "ledger found no edge there, so a stated_reason is required")
            elif hits:
                notes.append(f"dead families {hits}: allowed on the stated reason")

    if c.problems:
        return Refusal(rule_id, tuple(c.problems))
    digest = rule_hash(normalised) if frozen_record is not None else None
    return Rule(data=normalised, rule_hash=digest, notes=tuple(notes), frozen=frozen)


def template(name: str) -> dict[str, Any]:
    """A starting file for ``rule_loop.py new <name>``. It is valid except for its hypothesis,
    which says TODO, so it cannot be registered by accident."""
    if not _RULE_ID.match(name):
        raise ValueError(f"{name!r} is not a usable rule id: 1 to 64 characters of a-z, 0-9, _, "
                         "@ or -, starting with a letter or digit")
    return {
        "schema": SCHEMA_VERSION, "vocabulary": TEMPLATE_VOCABULARY, "rule_id": name,
        "version": 1, "parent": None, "origin": "claude",
        "hypothesis": "TODO: say, in one or two sentences, what this rule tests and why.",
        "stated_reason": None, "status_wanted": "observed", "operator_words": None,
        "paper_setting": None,
        "entry": {"base": "none", "direction": "up", "window": None,
                  "conditions": [{"feature": "minute_of_day", "op": ">=", "value": 60.0}]},
        "instrument": {"side": "follow", "dte_min": 14, "dte_max": 45, "delta_min": 0.20,
                       "delta_max": 0.60, "cost_cap": 500.0, "max_spread_share": 0.05},
        "exit": {"stop_fraction": 0.25, "max_hold_minutes": FLATTEN_MINUTES, "overnight": False,
                 "rungs": [{"kind": "target", "fraction": 0.15}], "agree": 1,
                 "on_target": "sell"},
        "risk": {"max_open_lots": 1, "entries_per_day": 1, "cooloff_minutes": 0},
    }
