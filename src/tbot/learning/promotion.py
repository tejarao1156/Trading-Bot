"""Which evidence paths have earned real money, and by what evidence.

DESIGN-real-money-switch.md section 3 (`PROMOTED_PATHS`). Today `PROMOTED_PATHS`
does not exist: `compute/conviction.py`'s own docstring says it "governs which
paths may clear the threshold when money is real", and it is the only hit in
`src` -- so in PROD the news path currently has NO evidence gate at all. This
module is that gate's machinery. It is **not wired to anything yet** (RM-C and
RM-H do that in later waves), so building it changes no behaviour on either
desk: nothing calls `evaluate` or `PromotionBook` outside this module's own
tests.

Three pieces, in the order a caller uses them:

1. :data:`ALL_PATHS` -- every ``carried_by`` string a producer can stamp,
   **computed from the producers** (:data:`tbot.shadow_learning.compute.signal_desk.
   LIVE_SIGNALS`, :data:`tbot.shadow_learning.compute.opening_drive.STRATEGY`,
   :data:`tbot.compute.conviction.INSTRUMENT_READ_BY` and what
   :func:`tbot.compute.conviction.combine_paths` can actually return), never
   typed out by hand. A hand-typed list is exactly the kind of thing that
   silently stops matching the code the day a signal is added or removed --
   see :func:`tbot.learning.calibration.grade_paths`'s own history of a
   per-path count drifting from what it claimed to measure.
2. :func:`path_of` -- the one place a raw ``meta["carried_by"]`` string is
   turned into a path the promotion gate may act on, or ``None``. ``None`` is
   never admitted, and it is never silently read as ``"news"`` -- that
   silent default is precisely how a structural reading with no headline at
   all, or a chart-carried tag, could ride on the news path's own promotion.
3. :func:`evaluate` -- one :class:`~tbot.research.readiness.Readiness`
   verdict per path, from the SAME recorded evidence the calibrator already
   tiers (:func:`tbot.learning.calibration.graded_for_path`), with an
   independent-holding-window floor added beside `assess_readiness`'s own
   trade-count floor, and :class:`PromotionBook`, the object a money gate
   actually calls ``.admits(path)`` on.

**What decides evidence, and what does not.** A path earns promotion on
resolved, usable, priced, ledgered round trips at ONE real venue -- never a
venue that was its own counterparty (`SIMULATED_VENUES`, enforced by
:func:`tbot.learning.calibration.tier_by_path`, never reimplemented here),
never an impaired or provisional grade (`Reflection.usable_for_learning`,
enforced the same way), and never a venue this call was told to treat as a
DIFFERENT tier's evidence (`disallowed_venues` below) -- which is how a real
desk's own fills stay out of the paper evidence that promotes it. Tiers are
never blended, in either direction.

**No promotion by hand.** Every path in :class:`PromotionBook` got there
through a :class:`~tbot.research.readiness.Readiness` verdict that
`assess_readiness` itself judged ready, at a fingerprint match
(:func:`fingerprint_of`). There is no argument, field or code path anywhere in
this module that marks a path promoted directly. The only hand lever is
`demoted`, and it can only ever remove a path, never add one.

**The reading prior may only veto** (DESIGN-learning-speedup-2026-09-27.md
section 4.3, build group L7). :func:`prior_vetoes` reads the
``reading_prior_verdict`` table the hold-horizon study writes
(:mod:`tbot.learning.reading_prior`) and names every signal-desk path whose own
readings that study has refuted; :meth:`PromotionBook.with_prior_veto` removes
those paths from a book. That is the whole of it. The prior never admits a path
(a `supported` or `unsettled` status is no finding), is never counted toward the
30 trades, 30 windows or 15 days, and never touches ``n_trials`` -- the veto
runs after :func:`evaluate` and cannot reach it. An unreadable verdict is a
veto, never a pass: unknown is not the favourable value.
"""

from __future__ import annotations

import ast
import datetime as dt
import hashlib
import importlib.util
import inspect
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.compute import contract_selection as _contract_selection_mod
from tbot.compute import conviction as _conviction_mod
from tbot.compute import decision as _decision_mod
from tbot.compute.conviction import INSTRUMENT_READ_BY, EvidencePath, combine_paths
from tbot.compute.timeto import market_date
from tbot.learning import reading_prior as _reading_prior
from tbot.learning.calibration import (
    MIN_PATH_SAMPLE,
    _independent,
    graded_for_path,
)
from tbot.learning.reflection import Reflection
from tbot.research.readiness import Readiness, assess_readiness
from tbot.shadow_learning.compute import opening_drive as _opening_drive_mod
from tbot.shadow_learning.compute import signal_desk as _signal_desk_mod
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS, SIGNAL_CONFIG_KEYS
from tbot.shadow_learning.strategy_space import live as _strategy_space_live
from tbot.storage.db import write_lock

__all__ = [
    "ALL_PATHS",
    "DEFAULT_DISALLOWED_VENUES",
    "DESK_TAGS",
    "MIN_INDEPENDENT_WINDOWS",
    "OPENING_DRIVE",
    "PATH_KEYS",
    "STRATEGY_SPACE",
    "PathReadiness",
    "PromotionBook",
    "evaluate",
    "fingerprint_of",
    "path_of",
    "prior_vetoes",
]

OPENING_DRIVE: str = _opening_drive_mod.STRATEGY
"""The drive's own path name, read from `opening_drive.py` rather than
retyped: `shadow_learning/compute/opening_drive.py:194` is the one place it is declared, and a
second literal here is a second place for the two to drift apart."""

STRATEGY_SPACE: str = _strategy_space_live.STRATEGY
"""The strategy space's own path name (STRATEGY-SPACE, 3 Nov 2026), read from
`shadow_learning/strategy_space/live.py` -- the producer that stamps it into every intent's
`carried_by` -- rather than retyped, for the drive's reason above. Without it
here `path_of` read a strategy-space fill as an unstamped signal (`None`), and
the promotion gate could neither grade nor admit the path."""



# --------------------------------------------------------------------- ALL_PATHS

def _desk_tags() -> frozenset[str]:
    """Every ``carried_by`` the signal desk can stamp: each live signal, plain
    and inverted. Derived from :data:`LIVE_SIGNALS`, which is itself derived
    from the signal registry (`signal_desk.py:73`) -- so a signal added there
    is picked up here with no second edit, and one retired there cannot go on
    being asked for.
    """
    return frozenset(
        tag for name in LIVE_SIGNALS for tag in (name, f"{name}_inverted"))


DESK_TAGS: frozenset[str] = _desk_tags()


def _composite_names() -> frozenset[str]:
    """Every ``carried_by`` string an AGREED :func:`combine_paths` call across
    two distinct instruments can return.

    Run empirically against the real function rather than reasoned about by
    hand, because reasoning about it by hand is exactly how this repository's
    own `combine_paths` docstring records getting it wrong once already
    (`conviction.py`'s note on a structural reading corroborating a chart read
    of the same bars). Two instrument-reading paths corroborate only when they
    read DIFFERENT instruments (`INSTRUMENT_READ_BY`): `chart` and `structure`
    read the same one, so `_one_per_instrument` keeps only the stronger of the
    two and no composite of them can ever form. `news` is the only name that
    reads its own, distinct instrument, so it is the only one that can pair
    with either of the other two -- `news+chart` and `news+structure` -- in
    the order production actually builds them: the news-or-structural reading
    first, the second instrument second (`decision.py:579-588`).
    """
    names = tuple(INSTRUMENT_READ_BY)          # ("news", "chart", "structure")
    out: set[str] = set()
    for second in names:
        if second == "news":
            continue
        if INSTRUMENT_READ_BY["news"] == INSTRUMENT_READ_BY[second]:
            continue                            # same instrument: never agrees
        a = EvidencePath("news", 0.7, "up", "a")
        b = EvidencePath(second, 0.7, "up", "b")
        combined = combine_paths([a, b])
        if combined.agreement == "agreed":
            out.add(combined.carried_by)
    return frozenset(out)


_COMPOSITE_NAMES: frozenset[str] = _composite_names()

ALL_PATHS: frozenset[str] = frozenset(
    {OPENING_DRIVE, STRATEGY_SPACE, *DESK_TAGS, *INSTRUMENT_READ_BY, *_COMPOSITE_NAMES})
"""Every evidence path a producer can stamp into `carried_by` today: the
drive, the strategy space, the ten desk tags, the three instrument-reading
names, and the two composites `combine_paths` can agree into. 16 at the time
this was written, 17 since the strategy space (3 Nov 2026) --
`test_every_path_a_producer_can_stamp_is_in_all_paths` fails the build the day
that count changes without this module changing with it. (MACD/RSI and the
long-term strategy stamp `carried_by` too and are NOT here; that predates this
and is not changed by it.)"""


# --------------------------------------------------------------------- path_of

def path_of(meta: Mapping[str, Any] | None) -> str | None:
    """The path ``meta`` claims to have been carried by, or ``None``.

    ``None`` on a missing ``carried_by``, on a non-string value, and on any
    string this code has never stamped -- never a fallback to ``"news"``.
    `app.py:2084` records a missing value AS ``"news"`` for the LEARNING
    record's own reasons, but that recording fallback is not evidence of which
    path fired, and a promotion gate that read it as news would let an
    unstamped signal, or a producer wired with the wrong `path=`, ride on
    news's own promotion -- the exact failure this module exists to close.
    """
    if not meta:
        return None
    value = meta.get("carried_by")
    if not isinstance(value, str):
        return None
    return value if value in ALL_PATHS else None


# -------------------------------------------------------------------- PATH_KEYS

EXCLUDED_CLAMP_KEYS: frozenset[str] = frozenset({
    # PROD_CEILINGS (config.py:976-983)
    "drawdown_halt_fraction", "kill_switch_daily_loss_fraction",
    "max_concurrent_positions", "max_total_exposure_fraction",
    "opening_drive_max_fires_per_day", "opening_drive_end_min",
    # the first-sessions ceiling (DESIGN-real-money-switch.md sec 4.4)
    "max_trades_per_day", "daily_trading_budget",
    # the account-type precondition (D6)
    "account_type",
    # STRATEGY-SPACE (3 Nov 2026): its switch, its mode and its two counts are caps and switches --
    # they change what the path may risk, never what it believes. The gate's three numbers (the
    # sample floor, the bound, the fold fraction) are NOT here: moving one changes which sides
    # qualify, so the path's fingerprint moves with it.
    "strategy_space_enabled", "strategy_space_mode", "strategy_space_max_fires_per_day",
    "strategy_space_max_open_positions",
})
"""Keys a fingerprint must never depend on.

These are the switch's OWN clamps -- they change what a path may risk, never
what it believes -- and DESIGN-real-money-switch.md sec 3.4 excludes them by
name: "Clamp and risk keys (`PROD_CEILINGS`, the first-sessions ceiling,
`account_type`) are excluded." Folding them in would reset a path's evidence
every time the operator tightened a ceiling, which is backwards: a ceiling is
supposed to be freely tightenable without touching what has been learned.
"""


def _config_var_names(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _keys_from_nodes(nodes: Any, var_names: tuple[str, ...]) -> set[str]:
    """The shared half of the two scanners below: every string literal read
    as ``<var>["key"]`` or ``<var>.get("key", ...)`` among ``nodes``, where
    ``<var>``'s own name (or, for ``self.config``, its attribute name) is one
    of ``var_names``. A key built with an f-string or any other expression is
    invisible to this on purpose, for the reason
    `signal_desk.SIGNAL_CONFIG_KEYS`'s own docstring gives: an f-string builds
    its value at RUN time, not parse time, so a dynamically-built key cannot be
    enumerated by a parser and a typo in it raises nothing until the cycle that
    hits it. This is exactly why `SIGNAL_CONFIG_KEYS` spells each signal's
    switch out as a literal rather than templating it, and this scanner is
    what makes that spelling load-bearing: see `_desk_path_keys` below.
    """
    keys: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Subscript):
            if _config_var_names(node.value) in var_names:
                key_node = node.slice
                if isinstance(key_node, ast.Constant) and isinstance(key_node.value, str):
                    keys.add(key_node.value)
        elif isinstance(node, ast.Call):
            func = node.func
            if (isinstance(func, ast.Attribute) and func.attr == "get"
                    and _config_var_names(func.value) in var_names
                    and node.args):
                arg0 = node.args[0]
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    keys.add(arg0.value)
    return keys


def _literal_config_keys(module: Any,
                         var_names: tuple[str, ...] = ("config", "cfg"),
                         ) -> frozenset[str]:
    """Every string literal read as a config key inside ``module``'s source.

    See :func:`_keys_from_nodes` for the matching rule.
    """
    source_path = Path(inspect.getfile(module))
    tree = ast.parse(source_path.read_text())
    return frozenset(_keys_from_nodes(ast.walk(tree), var_names))


def _literal_config_keys_in_function(dotted_module: str, func_name: str, *,
                                     var_names: tuple[str, ...] = ("config", "cfg"),
                                     ) -> frozenset[str]:
    """Every string literal config key read inside ONE function of a module
    this file must never import.

    This exists for exactly one caller, :func:`_instrument_path_keys`:
    ``chart_cap`` and the acting threshold reach `conviction.py`/`decision.py`
    as already-resolved call arguments, computed once in
    `app.py:decision_levels` from four config keys (`learning_mode`,
    `learning_act_threshold`, `dry_run`, `chart_cap`) that no literal scan of
    `conviction.py` or `decision.py` themselves can ever see, because those
    modules never read `config[...]` for them -- their caller already did.
    Without this, `PATH_KEYS` for `news`, `chart`, `structure` and both
    composites stays the empty set forever, and `fingerprint_of` for those
    five of sixteen paths would never change when the config that actually
    governs their acting threshold changes.

    ``dotted_module`` is resolved with :func:`importlib.util.find_spec`,
    which locates the file WITHOUT running a single line of it. This module
    must never ``import tbot.app``: `app.py` is the composition root, its
    import graph reaches `broker/webull.py` and the whole trading path, and
    RM-B is read-only learning code that has no business anywhere near it --
    doubly so once RM-H wires THIS module into `app.py`, which would make a
    plain import circular. Parsing the source text costs nothing at import
    time and carries no execution risk.

    Only ``func_name``'s own body is walked, never the rest of the module --
    `app.py` reads config keys by the hundred for reasons that have nothing
    to do with any evidence path's behaviour, and folding all of them in
    would reset a path's fingerprint the day the operator changed a port
    number. A missing module or function returns the empty set (unknown is
    not zero, but it is also not a crash on an import path this scanner does
    not control): `test_a_strategy_reads_a_key_its_fingerprint_does_not_hold`
    is what proves this actually finds the four keys on the real tree.
    """
    spec = importlib.util.find_spec(dotted_module)
    if spec is None or spec.origin is None:
        return frozenset()
    tree = ast.parse(Path(spec.origin).read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            return frozenset(_keys_from_nodes(ast.walk(node), var_names))
    return frozenset()


def _strategy_modules() -> tuple[Any, ...]:
    """The modules this promotion gate's fingerprint is allowed to depend on.

    Exactly RM-B's read-only dependencies that are actual STRATEGY code:
    `opening_drive.py` and `signal_desk.py` (what fires), `conviction.py` and
    `decision.py` (how the fired reading is scored), and `shadow_learning/strategy_space/live.py` (the strategy
    space's gate numbers and the order it builds; STRATEGY-SPACE, 3 Nov 2026). `calibration.py`,
    `reflection.py`, `loop.py` and `readiness.py` are read for their DATA, not
    scanned here -- none of them decides what a path does with a config key,
    and hashing their reads into a strategy's fingerprint would reset every
    path's evidence on a change to how evidence is GRADED, which is a
    different question from whether the strategy itself changed (D9: "should a
    merge touching a strategy module reset that path's evidence? Yes, for
    strategy modules only.").

    `contract_selection.py` is here because it is the opening drive's contract pick, budget and
    funnel, moved out of `opening_drive.py` unchanged (SEGREGATION-PLAN step 3, 11 Nov 2026).
    Its config reads were scanned as part of `opening_drive.py` until then, and still are, for
    the same path (:func:`_opening_drive_keys`).
    """
    return (_opening_drive_mod, _contract_selection_mod, _signal_desk_mod, _conviction_mod,
            _decision_mod, _strategy_space_live)


def _opening_drive_keys() -> frozenset[str]:
    """The opening drive's keys: what `opening_drive.py` reads, and what its contract selection
    reads in `contract_selection.py`.

    The selection moved out of `opening_drive.py` unchanged on 11 Nov 2026 (SEGREGATION-PLAN
    step 3), so the union of the two files is exactly the key set the one file held before. A
    scan of `opening_drive.py` alone would drop the selection's keys (`capital`, the delta band,
    the tenor cap, the liquidity floors, `theta_budget`) and move this path's fingerprint
    for the same configuration: `test_fingerprint_of_is_deterministic_and_config_sensitive`
    caught exactly that.
    """
    return (_literal_config_keys(_opening_drive_mod)
            | _literal_config_keys(_contract_selection_mod)) - EXCLUDED_CLAMP_KEYS


def _desk_path_keys() -> dict[str, frozenset[str]]:
    shared = _literal_config_keys(_signal_desk_mod) - EXCLUDED_CLAMP_KEYS
    out: dict[str, frozenset[str]] = {}
    for name, key in SIGNAL_CONFIG_KEYS.items():
        keys = shared | {key}
        out[name] = keys
        out[f"{name}_inverted"] = keys
    return out


_DECISION_LEVELS_MODULE = "tbot.app"
_DECISION_LEVELS_FUNC = "decision_levels"
"""Where `chart_cap` and the acting threshold are actually decided.

`conviction.py` and `decision.py` read no config directly by literal key --
`effective_chart_cap` and `act_threshold` arrive at both as already-resolved
call arguments. Their one producer is `app.py:decision_levels`
(`(chart_cap, act_threshold) for one configuration`), which reads exactly
`learning_mode`, `learning_act_threshold`, `dry_run` and `chart_cap` off
`config` by literal key. See :func:`_literal_config_keys_in_function` for why
this is scanned rather than imported.
"""


def _instrument_path_keys() -> frozenset[str]:
    """Keys shared by the three instrument-reading paths.

    `conviction.py` and `decision.py` read no config directly by literal key
    at the time this was written for their OWN reasons -- their caller,
    `app.py:decision_levels`, already resolved `chart_cap` and the acting
    threshold before calling in. Scanning only those two modules would leave
    `PATH_KEYS['news']`/`['chart']`/`['structure']` (and both composites)
    empty forever, so `fingerprint_of` would never change for those five of
    sixteen paths when the config that actually governs their acting
    threshold changes -- the fingerprint's whole point (sec 3.4: "a
    promotion applies only to what earned it") silently defeated for exactly
    the paths most exposed to a chart-cap or threshold change.
    `test_a_strategy_reads_a_key_its_fingerprint_does_not_hold` is what
    catches the day either producer's literal keys drift from this set.
    """
    direct = _literal_config_keys(_conviction_mod) | _literal_config_keys(_decision_mod)
    resolved = _literal_config_keys_in_function(
        _DECISION_LEVELS_MODULE, _DECISION_LEVELS_FUNC)
    return (direct | resolved) - EXCLUDED_CLAMP_KEYS


def _composite_path_keys(name: str, keys_by_path: Mapping[str, frozenset[str]],
                         ) -> frozenset[str]:
    out: frozenset[str] = frozenset()
    for part in name.split("+"):
        out = out | keys_by_path.get(part, frozenset())
    return out


def _all_path_keys() -> dict[str, frozenset[str]]:
    keys: dict[str, frozenset[str]] = {}
    keys[OPENING_DRIVE] = _opening_drive_keys()
    keys[STRATEGY_SPACE] = _literal_config_keys(_strategy_space_live) - EXCLUDED_CLAMP_KEYS
    keys.update(_desk_path_keys())
    instrument_keys = _instrument_path_keys()
    for instrument in INSTRUMENT_READ_BY:
        keys[instrument] = instrument_keys
    for composite in _COMPOSITE_NAMES:
        keys[composite] = _composite_path_keys(composite, keys)
    return keys


PATH_KEYS: dict[str, frozenset[str]] = _all_path_keys()
"""Per path, the config keys its fingerprint is built from.

Computed from the actual source of `opening_drive.py`, `signal_desk.py`,
`conviction.py` and `decision.py`, never typed out -- so a config read added
to one of those modules without a matching change here is a fingerprint that
silently stopped covering it, which is exactly what
`test_a_strategy_reads_a_key_its_fingerprint_does_not_hold` exists to catch.
A composite path's keys are the union of its components' (sec 3.4: "A
composite's `PATH_KEYS` is the union of its components' keys").
"""


def fingerprint_of(path: str, config: Mapping[str, Any], *,
                    calibration: Any | None = None) -> str:
    """A hash of what this path's evidence was earned UNDER.

    Sec 3.4: "a hash of the config keys that path reads (`PATH_KEYS`) plus the
    learned adjustments it acts on." The config half is every key in
    `PATH_KEYS[path]`, read off `config` at the instant this is called --
    never guessed, never cached past that read. The learned half is the whole
    of what :func:`tbot.learning.calibration.calibrate` can write (band
    floors, source weights, class directions, the repricer's error band):
    a path acts on a calibration it did not choose which cells of, so the
    fingerprint has to cover the whole object rather than guess a subset.

    ``calibration=None`` (the default) fingerprints on config alone. This
    module is unwired, and no caller yet has a `Calibration` to pass; every
    caller until RM-H wires this reads the SAME `None`, so two evaluations
    against the same config still compare equal.
    """
    keys = PATH_KEYS.get(path, frozenset())
    cfg_part = tuple(sorted((k, config.get(k)) for k in keys))
    if calibration is None:
        learned_part: tuple[Any, ...] = ()
    else:
        learned_part = (
            tuple(sorted(calibration.band_floors.items())),
            tuple(sorted(calibration.source_weights.items())),
            tuple(sorted(calibration.class_direction.items())),
            calibration.model_error_abs,
        )
    payload = repr((path, cfg_part, learned_part)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


# --------------------------------------------------------------------- evaluate

MIN_INDEPENDENT_WINDOWS: int = MIN_PATH_SAMPLE
"""The same 30-observation floor `calibration.py` states for a path's own
sample, applied a second time to the INDEPENDENT subset. Sec 3.2: "Promotion
requires both: at least 30 trades through `assess_readiness`, and at least 30
independent windows." They are different numbers on a book with concurrent
lots, and `assess_readiness`'s own trade count cannot see the difference --
five `opening_drive` lots opened on one date and settled together are one
trial repeated five times, not five trials, and only the independent count
catches that. See :func:`tbot.learning.calibration._independent`, reused here
rather than reimplemented, so there is exactly one definition of "independent
holding window" in this codebase."""

_independent_windows = _independent
"""Reused, never reimplemented -- see :data:`MIN_INDEPENDENT_WINDOWS`. Bound
to a private name here as well, because it is one: a caller outside this
module has no business calling it directly, and importing it under its own
name keeps that visible at every call site in this file."""


class _PathTrade:
    """The one thing `research.readiness.assess_readiness` needs per trade."""

    __slots__ = ("net", "opened", "won")

    def __init__(self, net: float, opened: Any) -> None:
        self.net = net
        self.opened = opened
        self.won = net > 0


def _effective_venue(r: Reflection, venue_of: Mapping[str, str] | None) -> str | None:
    """The venue a lesson is actually evidence about: its own, or the ledger's.

    Same priority `calibration._classify` uses -- the lesson's own recorded
    venue first, the fill ledger's only when the lesson never recorded one --
    so a caller filtering by venue here sees the same population the
    calibrator would tier, not a narrower or wider one.
    """
    own = (r.venue or "").strip().lower()
    if own:
        return own
    ledger = ((venue_of or {}).get(r.decision_id) or "").strip().lower()
    return ledger or None


DEFAULT_DISALLOWED_VENUES: frozenset[str] = frozenset({"webull-live"})
"""What ``evaluate`` excludes when a caller passes nothing at all.

Round-2 review (N2): a bare ``frozenset()`` default meant blending was
allowed unless every single caller remembered to name the real venue --
exactly the silent, forgettable failure mode sec 3.2 exists to close ("Real-
money outcomes are recorded in the real store under `webull-live`... and
never blended"). The real venue label is a fixed, reviewed constant
(DESIGN-real-money-switch.md sec 2.3: "Fill venue label: `webull-live`"), so
defaulting to it is not a guess -- a caller wiring the REAL desk's own
evaluation must pass something else, and would only ever do so to
deliberately widen the exclusion, never to narrow it below this.
"""


def _normalised(venues: frozenset[str]) -> frozenset[str]:
    """Case- and whitespace-insensitive, matching how :func:`_effective_venue`
    already reads a lesson's own venue -- so ``{"WEBULL-LIVE"}`` and
    ``{"webull-live"}`` refuse the same evidence rather than one of them
    silently admitting it.
    """
    return frozenset(v.strip().lower() for v in venues if v and v.strip())


def _without_disallowed_venues(usable: list[Reflection], *,
                               venue_of: Mapping[str, str] | None,
                               disallowed_venues: frozenset[str],
                               ) -> list[Reflection]:
    """Drop every lesson whose effective venue is one promotion may not use.

    This is what stops a real desk's own fills (`venue="webull-live"`) from
    being summed into the PAPER evidence that promotes a path for it. Neither
    `SIMULATED_VENUES` nor `tier_by_path` sees this distinction -- both
    "webull" and "webull-live" are real, non-simulated venues to them -- so
    without this filter two tiers that must never blend would blend the
    moment a caller concatenated both stores' reflections into one list. See
    sec 3.2: "Real-money outcomes are recorded in the real store under
    `webull-live`, shown, and never blended."
    """
    disallowed_venues = _normalised(disallowed_venues)
    if not disallowed_venues:
        return usable
    return [r for r in usable
            if _effective_venue(r, venue_of) not in disallowed_venues]


def _as_market_date(value: Any) -> dt.date | None:
    """``value`` as an Eastern market date, or ``None`` when it is not one.

    A plain :class:`datetime.date` is taken as it is. An AWARE ``datetime``
    is converted with :func:`tbot.compute.timeto.market_date` (Eastern, never
    UTC). A naive ``datetime`` or anything else is unknown -- never guessed
    into a zone, and never an exception out of a pass that must not raise.
    """
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return None
        return market_date(value)
    if isinstance(value, dt.date):
        return value
    return None


def _trades_for_path(usable: list[Reflection], path: str, *,
                     round_trip_net: Mapping[str, float] | None,
                     venue_of: Mapping[str, str] | None,
                     ledger_tier_of: Mapping[str, str] | None,
                     opened_of: Mapping[str, Any] | None,
                     evidence_since: dt.date | None,
                     ) -> tuple[list[_PathTrade], int, int]:
    """``(trades, independent_windows, lots)`` for one path's own evidence.

    ``trades`` is every graded, priced, ledgered, POINT-IN-TIME round trip
    this path can show -- what `assess_readiness`'s own 30-trade floor and
    net-after-costs read. ``independent_windows`` is the SEPARATE, stricter
    count sec 3.2 adds beside it, and -- since the round-2 fix -- it is
    counted over the exact SAME population as ``trades``, never over every
    graded lesson: a lesson with unknown friction or with no ledger round trip
    is not a trade this verdict may use, so it must not narrow the
    independent-window bound either (round-2 finding B2; see
    :func:`tbot.learning.promotion.evaluate`'s docstring).

    ``evidence_since`` is the first Eastern market date of this path's
    CURRENT fingerprint's run (sec 3.4: "a promotion applies only to what
    earned it... changing a path's parameters restarts its evidence"), or
    ``None`` when that date is not known -- and an unknown cutoff is NO
    evidence, never all of it (round-3, RB2): nothing is counted.

    The boundary is EXCLUSIVE: only ``opened > evidence_since`` counts
    (round-3, RN1). Evidence is dated to the Eastern market date, and the
    cutoff date can hold trades from BOTH configurations -- a restart after a
    change writes the new fingerprint's first row mid-session -- so a trade
    opened on it, before or after the change, cannot prove which
    configuration it ran under, and is excluded. A trade opened before the
    cutoff was earned under an abandoned configuration. A trade whose
    opening date is unknown (absent, naive, or not a date) is EXCLUDED
    rather than admitted -- unknown is not the favourable value (round-2
    finding B1).

    Both come from the ONE tiering `graded_for_path` already does (never
    reimplemented): a venue that was its own counterparty, a split-venue
    trip, or a trip the ledger was never asked about are excluded from
    ``graded`` the same way `calibration.grade_paths` excludes them from a
    path's calibration record, so the two consumers of one lesson log can
    never silently disagree about what counts as this path's evidence.
    """
    if evidence_since is None:
        return [], 0, 0
    graded = graded_for_path(usable, path, venue_of=venue_of,
                             ledger_tier_of=ledger_tier_of)
    trades: list[_PathTrade] = []
    windowed: list[Reflection] = []
    for r in graded:
        if not r.outcome.costs_known:
            continue
        net = (round_trip_net or {}).get(r.decision_id)
        if net is None:
            # Unknown is not zero: a lesson with no round trip in the fill
            # ledger is not evidence a real-money verdict may use, whatever
            # its own `outcome.realised_pnl` claims -- that field is the
            # CONTRACT'S cumulative pool, not this round trip's own money.
            continue
        opened = _as_market_date((opened_of or {}).get(r.decision_id))
        if opened is None or opened <= evidence_since:
            # Excluded, never admitted: an undated trade cannot prove it was
            # taken under the current fingerprint, one that predates the run
            # was taken under an abandoned one, and one ON the run's first
            # date may have been (RN1).
            continue
        windowed.append(r)
        trades.append(_PathTrade(net, opened))
    independent = len(_independent_windows(windowed))
    return trades, independent, len(windowed)


@dataclass(frozen=True, slots=True)
class PathReadiness:
    """A path's :class:`Readiness` verdict, together with the independent-
    window count that fed into it.

    Round-2 review (N1): the count used to exist only inside a failure
    STRING, present when the floor was NOT cleared and absent otherwise --
    so a writer like `record_promotion_verdict(independent_windows=...)`
    (sec 3.9's own writer contract) had no number to write once a path
    actually cleared the floor, and `/api/promotion`'s "independent windows
    out of 30" (sec 3.8) had nothing to read without recomputing what
    `evaluate` had already measured. This carries it alongside the verdict
    unconditionally.

    Attribute access falls through to the wrapped :class:`Readiness`, so a
    caller that only wants ``.ready``/``.trades``/``.summary()`` -- every
    caller before this round -- reads it exactly as before.
    """

    readiness: Readiness
    independent_windows: int

    def __getattr__(self, name: str) -> Any:
        return getattr(self.readiness, name)


def evaluate(reflections: list[Reflection], *,
            starting_capital: float,
            round_trip_net: Mapping[str, float] | None = None,
            venue_of: Mapping[str, str] | None = None,
            ledger_tier_of: Mapping[str, str] | None = None,
            opened_of: Mapping[str, Any] | None = None,
            disallowed_venues: frozenset[str] = DEFAULT_DISALLOWED_VENUES,
            evidence_since: Mapping[str, dt.date] | None = None,
            n_trials: int | None = None,
            paths: frozenset[str] | None = None,
            ) -> dict[str, PathReadiness]:
    """One :class:`PathReadiness` verdict per path, in :data:`ALL_PATHS`.

    ``reflections`` are resolved lessons from ONE store, meant to be the paper
    desk's own (sec 3.2, "Source"). ``round_trip_net``, ``venue_of`` and
    ``ledger_tier_of`` are the same three ledger-derived mappings
    `calibration.calibrate` and `calibration.grade_paths` already take, so a
    caller wiring this reads the ledger once and passes the same three
    mappings to both. ``opened_of`` is ``{decision_id: date}`` for the
    EASTERN session a decision was entered in -- see `web/api.py`'s own
    `entry_date` for why this must be the entry date and never the resolve
    date. ``disallowed_venues`` excludes tiers this call must never see (a
    real desk's own venue label, so its outcomes cannot blend into the paper
    evidence that promotes it -- see :func:`_without_disallowed_venues`),
    and defaults to :data:`DEFAULT_DISALLOWED_VENUES` rather than an empty
    set, so a caller that forgets to name it still gets the one exclusion
    sec 3.2 states as a standing rule, not an opt-in.

    ``evidence_since`` is ``{path: date}``, the first Eastern market date of
    the CURRENT contiguous run of each path's running fingerprint -- sec
    3.2's "point in time": "opened after the path's fingerprint froze...
    changing a path's parameters restarts its evidence." Build it with
    :func:`tbot.storage.promotion.evidence_cutoffs`, which applies every
    fallback below from the stored history, so it survives a restart and is
    never re-derived from "today". Only trades opened strictly AFTER a
    path's date count (see :func:`_trades_for_path` for why the date itself
    is excluded).

    **Unknown is never unrestricted** (round-3, RB2). A path absent from the
    mapping, and every path when the mapping is ``None`` (the default, and
    what `evidence_cutoffs` returns when the history cannot be read), is
    judged on NO evidence, with that reason named first in its failures. A
    fingerprint with no recorded history is cut off at the evaluation's own
    market date by `evidence_cutoffs`, so it too starts from nothing.

    **The caller applies `LearningLoop.withhold_cross_venue`** to
    ``reflections`` first, with the ledger artifacts, exactly as the loop
    does before `calibration.grade_paths` (round-3, RN2). This function does
    not: a lesson whose entry and exit filled at different venues must reach
    it with its venue withheld, or `graded_for_path` tiers the split trip as
    a round trip at the entry's venue.

    ``n_trials`` defaults to ``len(ALL_PATHS)`` (16 at the time this was
    written): sec 3.3, "the size of the search that is running, not the
    number of paths that happen to have trades" -- a path with zero trades
    still costs the OTHER fifteen a wider bound, because the search ran
    whether or not this particular path fired.

    ``paths`` restricts which paths are judged (default: every path in
    :data:`ALL_PATHS`), for a caller that only needs one or a few -- a full
    pass over sixteen paths is sixteen `assess_readiness` calls, and a reader
    of `/api/promotion` for one path should not pay for the other fifteen.

    Every path in :data:`ALL_PATHS` not named in ``paths`` is simply absent
    from the result rather than given a default -- there is no "not
    evaluated" verdict, and a caller that wants B9's "a verdict exists for
    today" has to check the dict's own keys.
    """
    n_trials = len(ALL_PATHS) if n_trials is None else n_trials
    judged = ALL_PATHS if paths is None else (paths & ALL_PATHS)
    usable = [r for r in reflections if r.usable_for_learning]
    usable = _without_disallowed_venues(
        usable, venue_of=venue_of, disallowed_venues=disallowed_venues)
    verdicts: dict[str, PathReadiness] = {}
    for path in sorted(judged):
        since = _as_market_date((evidence_since or {}).get(path))
        trades, independent, lots = _trades_for_path(
            usable, path, round_trip_net=round_trip_net, venue_of=venue_of,
            ledger_tier_of=ledger_tier_of, opened_of=opened_of,
            evidence_since=since)
        extra_failures: list[str] = []
        if since is None:
            extra_failures.append(
                "no evidence cutoff known for this path's current "
                "fingerprint: judged on no evidence (unknown is never "
                "unrestricted)")
        if independent < MIN_INDEPENDENT_WINDOWS:
            extra_failures.append(
                f"{independent} independent holding window(s) against a "
                f"floor of {MIN_INDEPENDENT_WINDOWS} ({lots} lot(s) total); "
                f"concurrent lots held over one window are one trial, not "
                f"many")
        readiness = assess_readiness(
            trades, n_trials=n_trials, starting_capital=starting_capital,
            extra_failures=extra_failures)
        verdicts[path] = PathReadiness(readiness=readiness,
                                       independent_windows=independent)
    return verdicts


# ------------------------------------------------------------------ prior veto

_PRIOR_STATUSES: frozenset[str] = frozenset(
    {"insufficient", "unsettled", "refuted", "supported"})
"""Every acted-on status `reading_prior` writes. A status outside this set is
one this code has never seen, and is treated as unreadable, not as a pass."""


def _prior_veto_reason(conn: sqlite3.Connection, tag: str, *,
                       horizon_min: float, as_of: dt.date) -> str | None:
    """Why ``tag`` is vetoed, or ``None`` when the prior has no objection.

    Reads only the persisted ``status`` -- the acted-on state after
    hysteresis -- never a single look's raw ``verdict`` and never the ``armed``
    flag: ``armed`` gates whether the PROPOSER holds a refuted tag, and a
    refutation recorded while that switch was off is still a refutation. A
    tag with no row is the study before its first look: no finding.
    """
    try:
        with write_lock():
            found = _reading_prior.latest_verdict(
                conn, tag=tag, horizon_min=horizon_min, as_of=as_of)
        if found is None:
            return None
        if found.status not in _PRIOR_STATUSES:
            raise ValueError(f"unrecognised prior status {found.status!r}")
    except (sqlite3.Error, ValueError, TypeError, KeyError, IndexError,
            AttributeError) as exc:
        return (f"reading prior unreadable for {tag} at {horizon_min:g} min "
                f"({type(exc).__name__}): unknown is not the favourable "
                f"value, so it is not promoted")
    if found.status == "refuted":
        return (f"reading prior refuted {tag} at {horizon_min:g} min "
                f"(look {found.look_date.isoformat()}, "
                f"{found.underlying_direction_hold_n} independent readings "
                f"over {found.underlying_direction_hold_sessions} sessions)")
    return None


def prior_vetoes(conn: sqlite3.Connection | None, *, horizon_min: float,
                 as_of: dt.date) -> dict[str, str]:
    """``{path: reason}`` for every signal-desk path the reading prior vetoes.

    Only :data:`DESK_TAGS` can appear: the drive, the news / chart / structure
    readings and both composites make no hold-horizon direction claim, so the
    prior has nothing to say about them. A tag is vetoed when its latest
    persisted status, as of ``as_of`` and at ``horizon_min``, is `refuted`
    (a mirror reads its parent's row, reflected -- see
    :func:`tbot.learning.reading_prior.latest_verdict`).

    **Point in time**: ``as_of`` is the Eastern market date the promotion is
    being decided for; a look dated after it had not been made yet and is not
    read. It is required, never defaulted to "today".

    **Unknown is not the favourable value.** A ``None`` or closed connection,
    a missing table, a connection that does not yield ``sqlite3.Row`` rows, a
    row that cannot be parsed, an unrecognised status, and an ``as_of`` that
    is not a date all veto (every desk tag, or the one tag whose row failed),
    each with a reason containing "unreadable". This function never raises and
    never writes: the real desk reads the paper desk's store read-only.
    """
    day = _as_market_date(as_of)
    out: dict[str, str] = {}
    for tag in sorted(DESK_TAGS):
        if conn is None or day is None:
            out[tag] = (f"reading prior unreadable for {tag} at "
                        f"{horizon_min:g} min (no store or no date): unknown "
                        f"is not the favourable value, so it is not promoted")
            continue
        reason = _prior_veto_reason(
            conn, tag, horizon_min=horizon_min, as_of=day)
        if reason is not None:
            out[tag] = reason
    return out


# ----------------------------------------------------------------- PromotionBook

def _summary_of(verdict: Any) -> str:
    """A verdict's one-line summary: a method on a live `Readiness`, recorded
    text on a stored `PromotionRecord`."""
    summary = getattr(verdict, "summary", None)
    if callable(summary):
        return str(summary())
    return str(summary) if summary else "not ready"


@dataclass(frozen=True, slots=True)
class PromotionBook:
    """Which paths may reach real money right now.

    Exactly two ways to get one, and neither takes a bare set of path names:

    * :meth:`open` -- the paper desk's book. Every path in `ALL_PATHS` is
      admitted, which is today's behaviour (sec 3.6.4: "On paper the gate is
      the same call on an open book... `promotions=None` in PROD admits
      nothing, which is today's behaviour, so RM-C can merge before the
      wiring and changes nothing").
    * :meth:`from_verdicts` -- the real desk's book, built from
      :func:`evaluate`'s own `Readiness` verdicts and a fingerprint match, the
      ONLY two things that can put a path in it. `demoted` may only ever take
      a path OUT.

    There is no third constructor, and no field or method on this class takes
    a path name and marks it promoted unconditionally --
    `test_a_path_could_be_promoted_by_hand` is the structural test that
    catches the day one is added. Sec 3.5: "No promote-by-hand field exists
    anywhere, and a structural test enforces that."
    """

    _promoted: frozenset[str] | None
    _reasons: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def open(cls) -> PromotionBook:
        return cls(_promoted=None)

    @classmethod
    def from_verdicts(cls, verdicts: Mapping[str, Any], *,
                      running_fingerprint_of: Mapping[str, str],
                      frozen_fingerprint_of: Mapping[str, str] | None = None,
                      demoted: frozenset[str] = frozenset(),
                      ) -> PromotionBook:
        """Build the real desk's book from measured verdicts, not a wish.

        A path is admitted only when ALL of:

        * a `Readiness` verdict for it is present and `.ready`;
        * `frozen_fingerprint_of` (the fingerprint the FROZEN verdict for
          today was computed under -- absent means "compare against the
          running fingerprint", so a caller that has not wired persistence
          yet still gets a real check rather than a free pass) equals
          `running_fingerprint_of` (what the real desk is running right now).
          A mismatch means the evidence was earned under a configuration this
          desk is not running under any more, and sec 3.4 is explicit that a
          promotion is "for a fingerprint", never for a path in the
          abstract;
        * the path is not in `demoted`.

        ``verdicts`` values may be :func:`evaluate`'s own results or the
        frozen records `storage.promotion.load_promotion_verdict` reads back
        -- the round trip sec 3.5 requires on every restart. A record carries
        its summary as recorded text rather than a method; both are read.

        Every refusal reason is recorded, even for a path that was never
        going to be evaluated at all, so `/api/promotion` (RM-I) has
        something to show for every path in `ALL_PATHS`, not only the ones
        that happened to have evidence.
        """
        promoted: set[str] = set()
        reasons: dict[str, str] = {}
        for path in ALL_PATHS:
            if path in demoted:
                reasons[path] = "demoted by operator (TBOT_DEMOTE)"
                continue
            verdict = verdicts.get(path)
            if verdict is None:
                reasons[path] = "no verdict for today's market date"
                continue
            if verdict.ready is not True:
                reasons[path] = _summary_of(verdict)
                continue
            running = running_fingerprint_of.get(path)
            frozen = (running if frozen_fingerprint_of is None
                     else frozen_fingerprint_of.get(path))
            if running is None or frozen is None or running != frozen:
                reasons[path] = (
                    f"fingerprint mismatch: evidence was earned under "
                    f"{frozen!r}, this desk runs under {running!r}")
                continue
            promoted.add(path)
        return cls(_promoted=frozenset(promoted), _reasons=reasons)

    def with_prior_veto(self, vetoes: Mapping[str, str]) -> PromotionBook:
        """This book with every path in ``vetoes`` removed -- never one added.

        ``vetoes`` is :func:`prior_vetoes`'s ``{path: reason}``. The result
        holds a subset of this book's promoted paths: a name that is not in
        the book (or not a path at all) changes nothing, so a veto can never
        turn into an admission. Each removed path keeps the veto's reason for
        `/api/promotion`.

        The open book (paper) has no promotions to veto and is returned
        unchanged: the prior's hold on a paper tag is the proposer's own
        switch, not the promotion gate's.
        """
        if self._promoted is None:
            return self
        removed = self._promoted & frozenset(vetoes)
        reasons = dict(self._reasons)
        for path in removed:
            reasons[path] = vetoes[path]
        return PromotionBook(_promoted=self._promoted - removed,
                             _reasons=reasons)

    def admits(self, path: str | None) -> bool:
        """Whether ``path`` may reach the venue on this desk right now.

        ``None`` (an unstamped or unrecognised path, see :func:`path_of`) is
        never admitted, on either desk. Sec 3.6: "`path=None` in PROD is
        refused."
        """
        if path is None or path not in ALL_PATHS:
            return False
        if self._promoted is None:
            return True
        return path in self._promoted

    def reason(self, path: str) -> str | None:
        """Why ``path`` is not admitted, or ``None`` on an open book or an
        admitted path."""
        if self._promoted is None or path in self._promoted:
            return None
        return self._reasons.get(path)

    @property
    def promoted(self) -> frozenset[str]:
        """Every admitted path, or all of `ALL_PATHS` on an open book."""
        return ALL_PATHS if self._promoted is None else self._promoted
