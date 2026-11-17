"""What a rule may say: the words of the rule file (LEARNING-LOOP T1.1, 17 Nov 2026).

This module only DECLARES. It holds the lists a rule may choose from, the features a
condition may read, and the keys a ``paper_setting`` may name. It computes no feature and
reads no data: computing a feature is a later task (T1.3). Every list is closed. A word that
is not here is refused by the validator with its reason; it is never guessed and never
snapped to the nearest one.

**A feature has** a source (where the reading comes from), a grid (the only values a
condition may compare against), a default (the value a NEW condition starts with in a
template; it is never used to fill a missing reading) and an availability (``bars`` for
a feature computed from closed bars alone, ``bars+book`` for one that also needs the
recorded option book or a computed greek).

**No feature reads a forming bar.** Every reading is taken from closed bars (CLAUDE.md
section 5: signals fire on a bar's close and fill on the next). A feature that cannot be
read at a minute is *unknown* there, and an unknown reading makes a condition false. It
never becomes a default value.

**Adding a feature is a code task**: its source, its grid and its test. A new vocabulary
version counts as a trial (``VOCABULARY_VERSION``).

**Dead families** are read from a JSON file the operator keeps beside the research ledger
(see :func:`load_dead_families`). A rule that falls in a dead family needs a
``stated_reason``.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

__all__ = [
    "BASES", "CONTROL_RULE_IDS", "DIRECTIONS", "FEATURES", "MODEL_ORIGINS", "ORIGINS",
    "PAPER_SETTING_KEYS", "REFUSED_BASES", "RUNG_KINDS", "SIDES", "STATUSES",
    "VOCABULARY_VERSION", "DeadFamilies", "Feature", "load_dead_families",
]

VOCABULARY_VERSION = 1
"""The version of these lists. A rule file names the version it was written against."""

ORIGINS = ("operator", "claude", "model", "learner", "council")
MODEL_ORIGINS = ("model", "council")
"""A rule made by a model or the council has no instrument block and no risk block, enters
as ``observed`` and may carry no ``paper_setting``. Code fills the instrument and the risk
from the base's own values."""

STATUSES = ("candidate", "observed", "control")
"""``control`` is not a rule to be judged: it is one of the copies of a live strategy that the
other rules are measured against (plan T1.5, T3.7). Only the ids in :data:`CONTROL_RULE_IDS`
may ask for it."""

BASES = ("none", "clock", "opening_drive", "macd_rsi", "long_term",
         "signal_desk:momentum", "signal_desk:mean_reversion", "signal_desk:macd_cross")

REFUSED_BASES: Mapping[str, str] = MappingProxyType({
    "signal_desk:conviction": ("it needs a news reading the bot does not record, so it cannot "
                               "be replayed from recorded data"),
    "signal_desk:negative_gamma": ("it needs a gamma-exposure reading the bot does not record, "
                                   "so it cannot be replayed from recorded data"),
})
"""Signal-desk signals the loop cannot replay, with the true reason for each."""

CONTROL_RULE_IDS: Mapping[str, str] = MappingProxyType({
    "long_term@base": "long_term",
    "opening_drive@base": "opening_drive",
    "macd_rsi@base": "macd_rsi",
})
"""The copies of live strategies that may be registered as controls: rule id -> base.

The ``signal_desk`` control has no entry: the file format names one signal desk signal per
base, and the control runs all three, so it cannot be written down here yet (plan T1.5)."""

DIRECTIONS = ("base", "inverse", "up", "down")
"""``base``: the side the base's own reading chooses. ``inverse``: the opposite side.
``up`` / ``down``: a fixed bet on the stock. ``none`` and ``clock`` have no reading of their
own, so they must say ``up`` or ``down``."""

SIDES = ("follow", "call", "put")
"""``follow``: a call for an up bet and a put for a down bet. ``call`` or ``put``: fixed."""

RUNG_KINDS: Mapping[str, tuple[str, tuple[Any, ...]]] = MappingProxyType({
    "trend_turn": ("bars", (5, 10, 15, 20)),
    "give_back": ("fraction", (0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50)),
    "decay_budget": ("per_day", (0.25, 0.50, 0.75, 1.0, 1.3)),
    "target": ("fraction", ("base", 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50)),
})
"""The exit rungs a rule may use, each with its one parameter and that parameter's grid.

``trend_turn``: sell when the closed 1-minute bars break their own channel of ``bars`` bars
against the lot. ``give_back``: sell when the bid falls ``fraction`` of the peak gain below
the peak. ``decay_budget``: sell when time decay costs more than ``per_day`` of the premium a
day. ``target``: sell at a gain of ``fraction`` of the price paid; ``"base"`` means the base
strategy's own take-profit, as the frozen config states it."""


@dataclass(frozen=True)
class Feature:
    """One reading a condition may compare. Declared here; computed in a later task."""

    name: str
    meaning: str
    source: str
    kind: str                       # "number", "category" or "flag"
    grid: tuple[Any, ...]
    default: Any
    availability: str               # "bars" or "bars+book"
    scope: str                      # "entry", "hold" or "both"
    closed_bars_only: bool = True

    @property
    def ops(self) -> tuple[str, ...]:
        """The comparisons that make sense for this kind of feature."""
        return ("<", "<=", ">", ">=") if self.kind == "number" else ("==", "!=")


def _f(name: str, meaning: str, source: str, kind: str, grid: Sequence[Any], default: Any,
       availability: str = "bars", scope: str = "entry") -> tuple[str, Feature]:
    return name, Feature(name, meaning, source, kind, tuple(grid), default, availability, scope)


FEATURES: Mapping[str, Feature] = MappingProxyType(dict([
    _f("rsi5", "RSI on closed 5-minute bars of the stock",
       "shadow_learning/compute/macd_rsi.py:read_five (BarReading.rsi)", "number",
       [float(v) for v in range(20, 85, 5)], 50.0),
    _f("macd_hist5", "MACD histogram on closed 5-minute bars, in dollars of the stock",
       "shadow_learning/compute/macd_rsi.py:read_five (BarReading.hist)", "number",
       (-0.5, -0.2, -0.1, -0.05, 0.0, 0.05, 0.1, 0.2, 0.5), 0.0),
    _f("macd_hist_slope5", "change of the MACD histogram over the last closed 5-minute bar",
       "shadow_learning/compute/macd_rsi.py:read_five (BarReading.hist - hist_prev)", "number",
       (-0.2, -0.1, -0.05, -0.02, 0.0, 0.02, 0.05, 0.1, 0.2), 0.0),
    _f("adx5", "ADX on closed 5-minute bars of the stock",
       "shadow_learning/compute/macd_rsi.py:read_five (BarReading.adx)", "number",
       (10.0, 15.0, 20.0, 25.0, 30.0, 40.0), 20.0),
    _f("momentum_regime", "momentum of the stock's chart: rising, falling or flat",
       "compute/regime.py:read_regime (Regime.momentum)", "category",
       ("rising", "falling", "flat"), "flat"),
    _f("iv", "implied volatility of the contract the picker would choose",
       "recorded option book (iv), or computed for bought data (compute/greeks.py:implied_vol)",
       "number", (0.30, 0.40, 0.50, 0.60, 0.80, 1.00, 1.30), 0.80, availability="bars+book"),
    _f("delta", "absolute delta of the contract the picker would choose",
       "recorded option book (delta), or computed for bought data (compute/greeks.py:bs_delta)",
       "number", (0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80), 0.40,
       availability="bars+book"),
    _f("move_from_open_pct", "move of the stock since the session open, in percent",
       "closed 1-minute bars of the session (new)", "number",
       (-3.0, -2.0, -1.0, -0.5, 0.0, 0.5, 1.0, 2.0, 3.0), 0.0),
    _f("minute_of_day", "minutes after the 09:30 Eastern open",
       "the exchange calendar's session open (new)", "number",
       [float(v) for v in range(0, 390, 15)], 0.0, scope="both"),
    _f("session_range_pos", "where the stock sits in the session's high-low range, 0 to 1",
       "closed 1-minute bars of the session (new)", "number",
       [round(v / 10, 1) for v in range(0, 11)], 0.5),
    _f("vwap_gap_pct", "stock against its session VWAP, in percent",
       "closed 1-minute bars of the session (new)", "number",
       (-2.0, -1.0, -0.5, -0.25, 0.0, 0.25, 0.5, 1.0, 2.0), 0.0),
    _f("trend5_with_position", ("whether the closed 5-minute trend still agrees with the lot's "
                                "side: rising for a call, falling for a put"),
       "compute/regime.py:read_regime (Regime.momentum) against the lot's side", "flag",
       (True, False), True, scope="hold"),
]))
"""Every feature a condition may read, by name. The plan's list: 5-minute RSI, MACD histogram
and slope, ADX, momentum regime, implied volatility, delta, move from the open, minute of the
day, position in the session range, spot against the session VWAP; plus the one position-
relative reading an exit hold needs."""

PAPER_SETTING_KEYS = ("long_term_min_dte", "long_term_target_dte", "long_term_max_dte",
                      "long_term_max_fires_per_day")
"""The only settings a rule's ``paper_setting`` may name (register R3b-B2).

An allow-list of ``long_term`` ENTRY-side keys: the expiry band the picker searches and how
many entries a day it may make. Never a ``*_mode`` key (a tier switch), never a risk, halt,
kill, capital or exit key, never a key in ``lab_gates.NEVER_LOOSENED``. A key outside this
tuple is refused with the reason for its kind, never accepted because it is in range."""


# ----------------------------------------------------------------------- dead families
@dataclass(frozen=True)
class DeadFamilies:
    """The families the research ledger calls dead, and what was loaded.

    ``loaded`` is False when the file was missing: the list is then EMPTY and ``notes`` says
    so. Unknown is not zero -- a missing list is never read as "nothing is dead" without
    saying it.
    """

    families: tuple[Mapping[str, Any], ...] = ()
    loaded: bool = False
    notes: tuple[str, ...] = ()
    path: str | None = None
    unmatchable: tuple[str, ...] = field(default=())

    def matching(self, rule: Mapping[str, Any]) -> list[str]:
        """The ids of every dead family the (normalised) rule falls in."""
        return [str(f["id"]) for f in self.families if _matches(f["match"], rule)]


MATCH_KEYS = ("bases", "features_any", "features_only", "no_conditions", "dte_min_at_least")


def load_dead_families(path: str | Path | None) -> DeadFamilies:
    """Read the dead-family list from ``path`` (a JSON list); say so when it is missing.

    Each item is an object with an ``id``, a ``why`` and a ``match`` object, or a bare string
    (a name only). ``match`` holds any of: ``bases`` (the entry base is one of these),
    ``features_any`` (a condition reads one of these features), ``features_only`` (there is at
    least one condition and every condition reads one of these), ``no_conditions`` (true: the
    rule has none), ``dte_min_at_least`` (the instrument's smallest expiry is this many days
    or more). All keys given must hold. An item with no ``match`` cannot be applied by code:
    it is listed in ``unmatchable`` and in ``notes``, and it refuses nothing.

    A missing or unreadable file is an empty list with a note. A malformed file is an error,
    not an empty list.
    """
    if path is None:
        return DeadFamilies(notes=("no dead-family list was given: treated as empty",))
    target = Path(path)
    if not target.exists():
        return DeadFamilies(
            notes=(f"dead-family list {target} not found: treated as empty, so no rule is "
                   "refused as a dead family",), path=str(target))
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"dead-family list {target} is unreadable: {exc}") from exc
    if not isinstance(raw, list):
        raise ValueError(f"dead-family list {target} must be a JSON list, found "
                         f"{type(raw).__name__}")
    families: list[Mapping[str, Any]] = []
    unmatchable: list[str] = []
    for i, item in enumerate(raw):
        if isinstance(item, str):
            unmatchable.append(item)
            continue
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            raise ValueError(f"dead-family list {target}: item {i} needs a string 'id'")
        match = item.get("match")
        if match is None:
            unmatchable.append(item["id"])
            continue
        if not isinstance(match, dict) or not match or set(match) - set(MATCH_KEYS):
            raise ValueError(f"dead-family list {target}: item {item['id']!r} has a 'match' "
                             f"that is empty or uses a key outside {list(MATCH_KEYS)}")
        families.append({"id": item["id"], "why": str(item.get("why", "")), "match": match})
    notes = tuple(f"dead family {name!r} has no 'match': code cannot apply it, so it "
                  "refuses nothing" for name in unmatchable)
    return DeadFamilies(families=tuple(families), loaded=True, notes=notes, path=str(target),
                        unmatchable=tuple(unmatchable))


def _matches(match: Mapping[str, Any], rule: Mapping[str, Any]) -> bool:
    entry = rule.get("entry") or {}
    used = [c["feature"] for c in entry.get("conditions") or []]
    instrument = rule.get("instrument") or {}
    for key, want in match.items():
        if key == "bases":
            ok = entry.get("base") in want
        elif key == "features_any":
            ok = any(f in want for f in used)
        elif key == "features_only":
            ok = bool(used) and all(f in want for f in used)
        elif key == "no_conditions":
            ok = (not used) == bool(want)
        elif key == "dte_min_at_least":
            ok = instrument.get("dte_min") is not None and instrument["dte_min"] >= want
        else:                                    # unreachable: load_dead_families checks keys
            return False
        if not ok:
            return False
    return True
