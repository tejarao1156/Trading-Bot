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

**Version 2 (21 Nov 2026, L3-3)** adds ONE rung kind, ``floor_ride`` (see :data:`RUNG_KINDS`), for the
shadow arm ``long_term@floor_ride``. The validator accepts versions 1 and 2
(:data:`VOCABULARY_VERSIONS`) and **a file keeps the version it names**: a v1 file normalises to v1, so
its hash does not change; a rung that is newer than the file's version is refused. The trial of the new
version is the one registration of the arm that needs it, not a second one.

**Version 3 (22 Nov 2026, opening-drive shadow arms)** adds ONE feature, ``drive_adx5`` (see :data:`FEATURES` and
:data:`FEATURE_SINCE`): the opening drive's OWN ADX(14), the number the drive records as ``od_adx``. It is not ``adx5``
(``read_five`` on gap-adjusted closes, unknown until 09:36). The validator accepts versions 1, 2 and 3, **a file keeps the
version it names**, a feature that is newer than the file's version is refused, and a file that says a newer version than
anything in it needs is refused too (one rule, one hash). The trial of the new version is the one registration of the arm
that needs it, as for version 2.

**Version 4 (24 Nov 2026)** adds THREE features, ``ret15_pct``, ``ret30_pct`` and ``gap_pct`` (see :data:`FEATURES` and
:data:`FEATURE_SINCE`): TSLA's own 15- and 30-minute return from bar close to bar close, and its overnight gap (the 09:30 bar's
open over the previous trading day's last regular-session bar close). All three are read from the closed one-minute bars the loop
already freezes and are unknown (``None``, never 0.0) when a bar is missing or too old; none reads a setting. They are NOT
side-relative (a condition does not know the bet), and they sit in the dead family ``direction_filters_on_tape``, so a rule that
uses one needs a ``stated_reason``. The validator accepts versions 1 to 4, **a file keeps the version it names**, a feature newer
than the file's version is refused, and a file that says a newer version than anything in it needs is refused too (one rule, one
hash). The trial of the new version is the one registration of the arm that needs it, as for versions 2 and 3.

**When they are known is a point-in-time question (review of 24 Nov 2026).** By the bars' own stamps ``gap_pct`` is known once the 09:30
bar's minute has ended (09:31:00) and the returns once the reference bar's minute has. A reader sees a bar only when the bar book has
made it FINAL, and on the recorded sessions of 28 Oct to 23 Nov that took 7 to 63 s after the minute: ``gap_pct`` is first known at
about 09:31:07 and on all 18 of those sessions by 09:32:05, never at 09:31:05. Of the 40 recorded sessions 8 have no served bar at all
and 8 more finalised late (510 to 6,129 s). So **a rule gated on ``gap_pct`` loses its 09:31 fires** (about 75% of the opening drive's
first fires are at 09:31), and it differs from its control on the time of its entries as well as on the filter; any arm's
pre-registration says so.

**Dead families** are named in a JSON file the operator keeps beside the research ledger
(``dead-families/1``, see :func:`load_dead_families`); the predicate that says whether a rule is
in one lives HERE, in code, keyed by the family's id (:data:`DEAD_FAMILY_MATCH`), because a rule
is judged on what its blocks say. A rule in a dead family needs a ``stated_reason``.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from tbot.shadow_learning.rules import bases
from tbot.shadow_learning.rules.frozen import FrozenConfig, FrozenConfigError

__all__ = [
    "BASES", "CONTROL_RULE_IDS", "DEAD_FAMILIES_FORMAT", "DEAD_FAMILY_MATCH", "DIRECTIONS",
    "FEATURES", "FEATURE_SINCE", "MACHINE_ORIGINS", "MODEL_ORIGINS", "NOT_EXPRESSIBLE", "ORIGINS",
    "PAPER_SETTING_KEYS", "REFUSED_BASES", "RUNG_KINDS", "RUNG_SINCE", "SIDES", "STATUSES", "VOCABULARY_VERSION",
    "VOCABULARY_VERSIONS", "DeadFamilies", "Feature", "load_dead_families",
]

VOCABULARY_VERSIONS = (1, 2, 3, 4)
"""The versions this code reads. A rule file names the version it was written against and keeps it."""
VOCABULARY_VERSION = 4
"""The newest version. A rule that uses nothing newer than version 1 may still say 1 (``rule_loop.py new``
writes 1, the oldest version that can say what its template says)."""

ORIGINS = ("operator", "claude", "model", "learner", "council")
MACHINE_ORIGINS = ("model", "learner", "council")
"""Origins no person wrote. Such a rule enters as ``observed``, may carry no ``paper_setting``,
and taints its rule id: no later version of it may carry a ``paper_setting`` or be promoted to
a candidate (the store checks this against every earlier version).

``origin`` is SELF-DECLARED: it is a field of the rule file. These checks therefore hold only if
whatever takes a machine's file in (the AI proposer's intake, plan T4.1) stamps the origin from
the inbox the file arrived through and never from the file's own text."""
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
    **{rule_id: base for rule_id, (base, _direction) in bases.DESK_CONTROLS.items()},
})
"""The copies of live strategies that may be registered as controls: rule id -> base.

The ``signal_desk@base`` control is six entries (plan T1.5, register R3a-F10): the file format
names one signal desk signal per base, and the control runs the desk's three bar-only signals, each
as itself and as its ``_inverted`` mirror (``bases.DESK_CONTROLS`` holds each stream's direction)."""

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
    "floor_ride": ("profile", ("g1",)),
})
"""The exit rungs a rule may use, each with its one parameter and that parameter's grid.

``trend_turn``: sell when the closed 1-minute bars break their own channel of ``bars`` bars
against the lot. ``give_back``: sell when the bid falls ``fraction`` of the peak gain below
the peak. ``decay_budget``: sell when time decay costs more than ``per_day`` of the premium a
day. ``target``: sell at a gain of ``fraction`` of the price paid; ``"base"`` means the base
strategy's own take-profit, as the frozen config states it.

``floor_ride`` (vocabulary 2): the ``long_term`` exit with a floor and a ride, a named profile of fixed numbers
(``research/floor_ride.py``, profile ``g1``: once a fresh printed bid has been +12%, sell at +8%; at +15% do
not sell, and once armed sell at +10% or on a 5-minute-bar break; the 15:40 sale stays last). It rides past
the ``target`` rung, so a rule that uses it must carry a ``target`` rung of ``"base"``, sells the same day
(``overnight`` false), may not use ``hold_while``, and has the ``long_term`` base. The profile's numbers are
code, not rule fields: a second set of numbers is a new profile, a new code change and a new trial."""

RUNG_SINCE: Mapping[str, int] = MappingProxyType({"floor_ride": 2})
"""The vocabulary version each rung kind first appeared in; a kind not listed is version 1."""

FEATURE_SINCE: Mapping[str, int] = MappingProxyType({"drive_adx5": 3, "ret15_pct": 4, "ret30_pct": 4, "gap_pct": 4})
"""The vocabulary version each feature first appeared in; a feature not listed is version 1."""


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
    _f("drive_adx5", ("the opening drive's own ADX(14) on the closed regular-session 5-minute bars of the stock: the "
                      "number the drive records as od_adx. At the first minutes of a session it is the previous "
                      "session's last value, as the drive's is"),
       "shadow_learning/compute/opening_drive.py:trend_strength_reading (TrendStrengthReading.adx; od_adx)",
       "number", (10.0, 15.0, 20.0, 25.0, 30.0, 40.0), 20.0),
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
    _f("ret15_pct", ("TSLA's own return over the last 15 minutes, in percent, from bar close to bar close: the newest closed "
                     "regular-session bar's close over the close of the bar stamped exactly 15 minutes earlier, the same session "
                     "(never the overnight change: that is gap_pct). Known from the first observation after the bar 15 minutes into "
                     "the session is final (09:46:00 by the stamps, plus the bar book's 7 to 63 s on the recorded sessions); unknown "
                     "when the newest closed bar is more than 3 minutes old, or when the bar exactly 15 minutes earlier is missing"),
       ("closed 1-minute bars of the session: the newest closed bar's close over the close of the bar stamped exactly 15 minutes "
        "earlier (no nearest bar); unknown if the newest closed bar is more than 3 minutes old, which move_from_open_pct does "
        "not require (vocabulary 4)"),
       "number", (-1.0, -0.6, -0.4, -0.2, -0.1, 0.0, 0.1, 0.2, 0.4, 0.6, 1.0), 0.0),
    _f("ret30_pct", ("TSLA's own return over the last 30 minutes, in percent, from bar close to bar close: the newest closed "
                     "regular-session bar's close over the close of the bar stamped exactly 30 minutes earlier, the same session "
                     "(never the overnight change: that is gap_pct). Known from the first observation after the bar 30 minutes into "
                     "the session is final (10:01:00 by the stamps, plus the bar book's 7 to 63 s on the recorded sessions); unknown "
                     "when the newest closed bar is more than 3 minutes old, or when the bar exactly 30 minutes earlier is missing"),
       ("closed 1-minute bars of the session: the newest closed bar's close over the close of the bar stamped exactly 30 minutes "
        "earlier (no nearest bar); unknown if the newest closed bar is more than 3 minutes old, which move_from_open_pct does "
        "not require (vocabulary 4)"),
       "number", (-1.5, -1.0, -0.6, -0.3, 0.0, 0.3, 0.6, 1.0, 1.5), 0.0),
    _f("gap_pct", ("TSLA's overnight gap in percent: the open of the bar stamped 09:30 ET today over the close of the last "
                   "regular-session bar of the previous trading day (15:59 ET, or 12:59 on an early close), minus one. A bar "
                   "open and a bar close, not the official opening or closing auction price. Known from the first observation "
                   "after the 09:30 bar is final: the bar book finalises a bar 7 to 63 s after its minute on the recorded sessions of 28 Oct to 23 Nov, so "
                   "09:31:07 at the earliest and 09:32:05 at the latest there (a rule gated on it loses its 09:31 fires); unknown "
                   "when the previous session is not in the tape or its last bar is not its last minute"),
       ("closed 1-minute bars: the 09:30 bar's open over the close of the previous trading day's last regular-session bar; the "
        "previous trading day comes from the exchange calendar, never 'yesterday' (vocabulary 4)"),
       "number", (-5.0, -3.0, -2.0, -1.0, -0.5, 0.0, 0.5, 1.0, 2.0, 3.0, 5.0), 0.0),
    _f("trend5_with_position", ("whether the closed 5-minute trend still agrees with the lot's "
                                "side: rising for a call, falling for a put"),
       "compute/regime.py:read_regime (Regime.momentum) against the lot's side", "flag",
       (True, False), True, scope="hold"),
]))
"""Every feature a condition may read, by name. The plan's list: 5-minute RSI, MACD histogram
and slope, ADX, momentum regime, implied volatility, delta, move from the open, minute of the
day, position in the session range, spot against the session VWAP; plus the one position-
relative reading an exit hold needs."""

PAPER_SETTING_KEYS = ("long_term_min_dte", "long_term_max_dte", "long_term_max_fires_per_day")
"""The only settings a rule's ``paper_setting`` may name (register R3b-B2).

An allow-list of ``long_term`` ENTRY-side keys, each of which has a field in the rule that says
the same thing: the smallest and largest expiry the picker may choose (``instrument.dte_min``,
``instrument.dte_max``) and how many entries a day it may make (``risk.entries_per_day``).
``long_term_target_dte`` is NOT here: the rule has no target-expiry field, so a rule could not
be equal to the strategy that setting would make. Never a ``*_mode`` key (a tier switch), never
a risk, halt, kill, capital or exit key, never a key in ``lab_gates.NEVER_LOOSENED``. A key
outside this tuple is refused with the reason for its kind, never accepted because it is in
range. A setting may only TIGHTEN what the freeze says (``schema``), and the rule must equal the
``long_term`` strategy in every block except the one field the key maps to."""


# ----------------------------------------------------------------------- dead families
DEAD_FAMILIES_FORMAT = "dead-families/1"
"""The only format of the dead-family file this code reads: an object
``{"format": "dead-families/1", "families": [{id, description, evidence, dead_until_kind,
dead_until, variants?}, ...]}`` (written by task T0.3 beside the research ledger)."""

DELTA_IN_THE_MONEY = 0.5
"""An option whose delta is at least this is at or in the money. The ``longer_dated_itm_...``
family matches a rule whose SMALLEST allowed delta is this high: every contract it may pick is
in the money."""

LONGER_CONTRACT_DTE = 14
"""``opening_drive_on_longer_contracts`` starts at 14 days to expiry (the file's own words:
"14 to 30 DTE")."""


def _used(rule: Mapping[str, Any]) -> list[str]:
    return [c["feature"] for c in (rule.get("entry") or {}).get("conditions") or []]


def _features_any(*names: str) -> Callable[[Mapping[str, Any]], bool]:
    return lambda rule: any(f in names for f in _used(rule))


def _features_only(rule: Mapping[str, Any], *names: str) -> bool:
    used = _used(rule)
    return bool(used) and all(f in names for f in used)


def _time_of_day_alone(rule: Mapping[str, Any]) -> bool:
    entry = rule.get("entry") or {}
    return (entry.get("base") == "clock" and not _used(rule)) \
        or _features_only(rule, "minute_of_day")


def _opening_drive_on_longer_contracts(rule: Mapping[str, Any]) -> bool:
    dte = (rule.get("instrument") or {}).get("dte_min")
    return (rule.get("entry") or {}).get("base") == "opening_drive" and dte is not None \
        and dte >= LONGER_CONTRACT_DTE


def _delta_min_at_least(rule: Mapping[str, Any], floor: float) -> bool:
    delta = (rule.get("instrument") or {}).get("delta_min")
    return delta is not None and delta >= floor


def _in_the_money_legs(rule: Mapping[str, Any]) -> bool:
    return _delta_min_at_least(rule, DELTA_IN_THE_MONEY)


def _longer_dated_short_term_entry(rule: Mapping[str, Any]) -> bool:
    """A short-term live base (the drive, MACD/RSI, a signal-desk signal) whose smallest allowed
    expiry is 14 days or more: the strategy built for an hour's hold, on a contract that lives
    for weeks.

    ``dte_min`` alone decides, not ``dte_max``: the live bands of these strategies already run
    from 0 or 5 days out to 90, so a rule that keeps the live band REACHES 14 days or more
    without choosing a longer contract. Testing ``dte_max`` would call every such rule
    longer-dated. A rule that raises its minimum to 14 has chosen it."""
    dte = (rule.get("instrument") or {}).get("dte_min")
    return (rule.get("entry") or {}).get("base") in bases.SHORT_TERM_BASES and dte is not None \
        and dte >= LONGER_CONTRACT_DTE


def _longer_dated_itm_vertical_structures(rule: Mapping[str, Any]) -> bool:
    return _in_the_money_legs(rule) or _longer_dated_short_term_entry(rule)


def _exit_tuning_on_current_entries(rule: Mapping[str, Any]) -> bool:
    """The rule enters on one of the bot's own entries and its exit block is not that
    strategy's own. A base whose exit cannot be derived (the ``signal_desk`` signals, or a
    freeze missing a key) counts as tuned: unknown is not "the same"."""
    base = (rule.get("entry") or {}).get("base")
    if base not in bases.LIVE_BASES or not isinstance(rule.get("exit"), Mapping):
        return False
    frozen = rule.get("frozen_config")
    try:
        config = bases.config_for(FrozenConfig.from_record(frozen) if frozen else None)
    except FrozenConfigError:
        config = bases.config_for(None)
    derived = bases.base_blocks(base, config)
    return derived is None or rule["exit"] != derived["exit"]


DEAD_FAMILY_MATCH: Mapping[str, Callable[[Mapping[str, Any]], bool]] = MappingProxyType({
    "direction_filters_on_tape": _features_any(
        "move_from_open_pct", "vwap_gap_pct", "session_range_pos", "ret15_pct", "ret30_pct", "gap_pct"),
    "macd_rsi_threshold_forms": _features_any("rsi5", "macd_hist5", "macd_hist_slope5"),
    "price_bar_regime_classifiers": _features_any("adx5", "drive_adx5", "momentum_regime"),
    "time_of_day_alone": _time_of_day_alone,
    "longer_dated_itm_vertical_structures": _longer_dated_itm_vertical_structures,
    "opening_drive_on_longer_contracts": _opening_drive_on_longer_contracts,
    "exit_tuning_on_current_entries": _exit_tuning_on_current_entries,
})
"""The predicate for each dead family the rule format can express, keyed by the family's id in
the dead-family file. The predicates live in code, not in the file, because a rule is judged on
what its blocks say. A predicate takes a normalised rule and answers True when the rule is in
the family.

``longer_dated_itm_vertical_structures`` is matched through two of its parts: an in-the-money leg
(``instrument.delta_min`` at or above :data:`DELTA_IN_THE_MONEY`) and a longer-dated contract
(``dte_min`` at or above :data:`LONGER_CONTRACT_DTE`) on one of the short-term live bases. The
format has no vertical, straddle or midpoint limit, and a longer-dated contract on ``long_term``
is how that strategy is written, so on its own it is not treated as dead."""

NOT_EXPRESSIBLE: Mapping[str, str] = MappingProxyType({
    "realised_volatility_regime": ("vocabulary 1 has no realised-volatility feature, so no rule "
                                   "can be written in this family"),
    "passive_limit_orders": ("the rule format has no order-type field: every entry crosses the "
                             "spread, so no rule can be written in this family"),
})
"""Dead families that vocabulary 1 cannot write down. They are named in the notes of every
load, and they refuse nothing because no rule can be in them."""


@dataclass(frozen=True)
class DeadFamilies:
    """The dead families, as the file names them, and what was loaded.

    ``families`` holds the file's families that code can apply (each has an entry in
    :data:`DEAD_FAMILY_MATCH`); ``not_expressible`` names the ones vocabulary 1 cannot write.
    ``loaded`` is False when no file was read: the list is then EMPTY and ``notes`` says so.
    Unknown is not zero: a missing list is never read as "nothing is dead" without saying it,
    and ``register`` refuses while it is not loaded.
    """

    families: tuple[Mapping[str, Any], ...] = ()
    loaded: bool = False
    notes: tuple[str, ...] = ()
    path: str | None = None
    not_expressible: tuple[str, ...] = field(default=())

    def matching(self, rule: Mapping[str, Any]) -> list[str]:
        """The ids of every dead family the (normalised) rule falls in."""
        return [str(f["id"]) for f in self.families if DEAD_FAMILY_MATCH[str(f["id"])](rule)]


def load_dead_families(path: str | Path | None) -> DeadFamilies:
    """Read the dead-family file at ``path``. A missing file is an empty list that says so.

    The file is the envelope described at :data:`DEAD_FAMILIES_FORMAT`. A malformed file
    raises ``ValueError``, and so does a file of another format (a bare list included), a
    repeated id, and an id that code has no entry for: a family that code cannot judge must
    never quietly refuse nothing. An id in :data:`NOT_EXPRESSIBLE` is accepted and named in
    the notes.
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
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"dead-family list {target} is unreadable: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("format") != DEAD_FAMILIES_FORMAT:
        found = raw.get("format") if isinstance(raw, dict) else type(raw).__name__
        raise ValueError(f"dead-family list {target} has format {found!r}; this code reads "
                         f"only {DEAD_FAMILIES_FORMAT!r}")
    items = raw.get("families")
    if not isinstance(items, list):
        raise ValueError(f"dead-family list {target} needs a 'families' list")
    families: list[Mapping[str, Any]] = []
    unwritable: list[str] = []
    seen: set[str] = set()
    for i, item in enumerate(items):
        name = item.get("id") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name:
            raise ValueError(f"dead-family list {target}: family {i} needs a string 'id'")
        if name in seen:
            raise ValueError(f"dead-family list {target}: family {name!r} appears twice")
        seen.add(name)
        if name in NOT_EXPRESSIBLE:
            unwritable.append(name)
        elif name in DEAD_FAMILY_MATCH:
            families.append({key: item[key] for key in
                             ("id", "description", "dead_until_kind", "dead_until")
                             if key in item})
        else:
            raise ValueError(
                f"dead-family list {target} names {name!r}, which this code has no entry for: "
                "add it to vocabulary.DEAD_FAMILY_MATCH (a predicate) or NOT_EXPRESSIBLE "
                "(with the reason); a family code cannot judge must not refuse nothing "
                "without being asked to")
    notes = tuple(f"dead family {name!r} cannot be applied: {NOT_EXPRESSIBLE[name]}"
                  for name in unwritable)
    return DeadFamilies(families=tuple(families), loaded=True, notes=notes, path=str(target),
                        not_expressible=tuple(unwritable))
