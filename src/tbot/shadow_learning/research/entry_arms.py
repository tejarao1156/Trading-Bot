"""Entry arms: would WAITING after the drive fires, and then buying, have paid? (DRIVE-WAIT shadow)

**Pure functions, no I/O, no order.** This module is the whole of the question
``docs/audit/research/next-paper-strategies.md`` sections 4.3, 5.2 and 5.3 ask,
and it asks it of the bot's own recorded Webull option book and nothing else.
When the opening drive fires (a move of ``opening_drive_move_threshold`` from the official
open: 0.30% when this was written, 0.15% on paper from 13 Oct 2026), the
control arm ``W0`` buys the drive's contract at that snapshot's ask. The
candidate arms ``W10`` and ``W15`` do nothing for ten or fifteen minutes, buy
only if the same-direction reading still holds on the snapshot then held, choose
the contract by the drive's own rule on that snapshot, and are compared with the
control **pair by pair**, same fire, same hold, buy the ask and sell the bid.
A diagnostic arm ``W10s`` (the fire's own contract, bought ten minutes later) is
the regression anchor against the research brief's delayed-entry table; it is
never judged.

**What this is not.** It does not trade, does not size, does not import a broker,
and **below 30 independent windows over 15 sessions it is a description and not
a finding**. Nothing it prints is a recommendation: the promotion rule is printed
and never applied. The research's own prior for the effect is small (the 8-year
tape says about +$2.80 a contract, t 1.5, negative in the last 250 sessions); the
14 real entries said +$7.00 after looking at 15 cells (adjusted p 0.14). A
result here that agrees with either is not news, and a result that disagrees is
as likely noise as correction.

**Nothing is copied from the drive.** The trigger and its re-fire rule are
:class:`tbot.shadow_learning.compute.opening_drive.OpeningDriveLog` used in memory; the contract
is :func:`tbot.compute.contract_selection.select_contract`, reached through
:func:`tbot.research.cost_alternatives.pick_at_budget`; the pricing, the fixed
hold, the flatten and the overlap sweep are the cost-alternatives module's
:func:`~tbot.research.cost_alternatives.price_structure`,
:func:`~tbot.research.cost_alternatives.hold_exit` and
:func:`~tbot.research.cost_alternatives.independent_windows`. The floors are
imported (:data:`FLOOR_WINDOWS`, :data:`FLOOR_SESSIONS`). A second copy of a
rule is the defect this repository keeps paying for.

**The four things (CLAUDE.md).**

* *Writer*: ``scripts/replay_entry_arms.py`` writes ``~/.trading-bot/entry_arms.json``
  once after the close; the recorders (``OptionBookRecorder`` and the Webull bar
  recorder, each once per 60-second cycle) write its inputs. **Nothing schedules
  it.** The nightly runner's row for it is a later group's, so until that lands
  the caller is a person.
* *Reader*: the file and the script's printed report. The dashboard panel
  (``/api/entry_arms``) is a later group's, so today this has a writer and a file
  for a reader, which the repository's rule calls not-yet-a-feature; it is stated
  here and not hidden.
* *Across a restart*: stateless. A date's rows are replaced by key from the
  recorded book; a restart loses nothing the next night cannot rebuild.
* *Venue*: Webull only. Every row carries ``venue='webull'`` and
  ``source='webull_chain'``; a row of any other source is rejected, never blended.

**Replay, and what it does not replay.** A fire is a *signal*: the first snapshot
held in the drive's window whose own real-time print is the configured threshold from the
official open, then the drive's re-fire rule. The live drive records a fire only after an
order fills, so on a minute where it found no contract it would try again a
minute later; this replay consumes the fire anyway. The volatility surface's
RICH-expiry skip, the repriced limit, the later risk-engine gates and the exit
ladder's target, stop and trail are not replayed (a fixed hold instead). A
shadow result is about timing and hold, not about what the live ladder would have
done. Fires use the snapshot's real-time ``underlying_last``, which is fresher
than the one-minute bars the live drive reads, so the fire clock is a best case;
the S1 pricing (one snapshot of delay on each leg) is the check on that.

**ENTRY-ARMS-2: four isolated timing arms (the last section of this module).** FADE (the
opposite side at the drive's reading), WAIT_PULLBACK (the drive's side after a pullback and a
one-minute close back), NEAR_MONEY (the drive's side at delta 0.40-0.50, DTE 2-7) and LATE_SKIP
(the drive's trade, refused when the move is already 1.5% or more) are recorded beside the
drive's baseline trade, priced from recorded quotes alone, and graded by the same paired
cells, independence windows, floors and verdict rules. They are a **separate section** with
their own registry, records and summary, so nothing the DRIVE-WAIT arms record, hash or
conclude can change when a timing arm is added, changed or fails (rule J0). The script that
runs them guards every stage the timing arms own on its own: the plan (fires, bars, signals and
the snapshot keys they read), a SECOND chain load and a SECOND contract-series load for the
snapshots and contracts only they read (DRIVE-WAIT's inputs are loaded first, exactly as before),
the decisions, the pricing, the summary, and the serialisation of the finished section. A
failure in any of them is recorded in the timing section (``unloadable``, or an explicit
``timing section failed`` record) and never reaches a DRIVE-WAIT row, note, hash or the exit
code. Their writer, cycle, reader and restart behaviour are the DRIVE-WAIT shadow's own (see
above): the same script, the same nightly row, the same file under a new key.

**What the operator should know before reading any of it (measured on the recorded book).**

* *Nothing schedules the nightly runner*, so neither these arms nor the DRIVE-WAIT arms write
  a file anyone can read until a person runs ``scripts/replay_entry_arms.py`` after 16:05 ET
  (or installs the runner's job). The recorded book accumulates meanwhile and loses nothing.
* *NEAR_MONEY cannot buy at the $191 contract budget.* At every one of 33 fires there were 2 to
  6 contracts in the 0.40-0.50 delta band at 2-7 DTE, none within budget; the cheapest ask was
  $3.25, a $325 contract. Applying the drive's affordability gate before ranking, as asked,
  makes the arm unbuyable on this account: it will not reach a window at this budget.
* *WAIT_PULLBACK's 11:00 ET give-up excludes 61% of fires* (20 of 33 came at or after it: the
  live drive re-fires through the day), and 9 more fell on sessions whose bars were written
  after the fact. It bought at 4 of 33 (3 windows over 2 sessions). It has no minimum
  extension: one signal was armed on a $0.31 extension.
* *The control still fails calibration against the real orders* (the replayed W0's ask is off
  the real limit by $0.35 on average and picks the same contract for 6 of 13), so at the floors
  every arm reads ``withheld`` until it passes. The comparator is honest, not yet validated.
"""

from __future__ import annotations

import bisect
import dataclasses
import datetime as dt
import hashlib
import json
import math
import random
import statistics
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.compute import contract_selection as cs
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.learning.money_confidence import probability_positive
from tbot.market_calendar import ET, session_for
from tbot.research import cost_alternatives as ca
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.risk.exits import ExitRules, entry_decay_horizon_hours
from tbot.shadow_learning.compute import opening_drive as od
from tbot.shadow_learning.compute.opening_drive import _MOVE_EPS, OpeningDriveLog

__all__ = [
    "ARMS",
    "CALIBRATION_BAND_USD",
    "CALIBRATION_SINCE",
    "CELLS",
    "CONTINUITY_FLOOR",
    "CONTROL_ARM",
    "FADE",
    "FLOOR_SESSIONS",
    "FLOOR_WINDOWS",
    "HOLDS_MIN",
    "HORIZONS_MIN",
    "LATE_SKIP",
    "LATE_SKIP_MOVE",
    "MAX_GAP_S",
    "NEAR_MONEY",
    "OPEN_FROM_BARS",
    "OPEN_FROM_FILE",
    "PRIMARY",
    "PROMOTION_RULE",
    "RICH_SURFACE_FILTER",
    "SCHEMA_VERSION",
    "SELECTION_CONFIG_KEYS",
    "TIMING_ARMS",
    "TIMING_HOLDS_MIN",
    "TIMING_JUDGED",
    "TIMING_PRIMARY_HOLD_MIN",
    "TIMING_PROMOTION_RULE",
    "TIMING_SCHEMA_VERSION",
    "TIMING_TRIAL_CELLS",
    "WAIT_DEADLINE_ET",
    "WAIT_PULLBACK",
    "WAIT_PULLBACK_FRACTION",
    "Arm",
    "ArmDecision",
    "ArmPrice",
    "ArmPricing",
    "Bar1m",
    "BarsReading",
    "CalibrationPair",
    "Cell",
    "Continuity",
    "Fire",
    "OpenReading",
    "PairedCell",
    "Persistence",
    "RealDriveTrade",
    "SnapMeta",
    "Timeline",
    "TimingArm",
    "TimingDecision",
    "WaitSignal",
    "arm_records",
    "atm_iv",
    "build_summary",
    "build_timing_summary",
    "calibration_check",
    "control_table",
    "decide_arm",
    "decide_control",
    "decide_fade",
    "decide_late_skip",
    "decide_near_money",
    "decide_timing",
    "decide_wait_pullback",
    "detect_fires",
    "fire_record",
    "late_skip_real",
    "mechanism_lines",
    "mechanism_summary",
    "minute_bars_from_book",
    "official_open_from_bars",
    "paired_cell",
    "path_after",
    "persistence_ok",
    "pick_near_money",
    "price_arm",
    "price_decision",
    "promotion_check",
    "protocol",
    "registry_hash",
    "selection_rule",
    "session_bootstrap",
    "session_continuity",
    "skip_cell",
    "snapshot_after",
    "summarise_cell",
    "timing_cell",
    "timing_protocol",
    "timing_records",
    "timing_registry_hash",
    "timing_snapshot_keys",
    "verdict",
    "wait_signal",
]

SCHEMA_VERSION = 2

SOURCE = ca.SOURCE
"""The only source read. Another tier's row is rejected, not blended."""

VENUE = ca.VENUE
PRICE_BASIS = ca.PRICE_BASIS

MAX_GAP_S = ca.MAX_ROW_GAP_S
"""A snapshot older than this at the time asked for is not that time's quote: a gap in
the recording is unpriced and the next snapshot after it is never borrowed to fill it."""

FLOOR_WINDOWS = MIN_INDEPENDENT
"""Independent hold windows below which nothing is a finding (imported, never retyped)."""

FLOOR_SESSIONS = MIN_TRADING_DAYS
"""Distinct sessions below which nothing is a finding (imported, never retyped)."""

CONTINUITY_FLOOR = 0.90
"""A session with fewer than this share of its 09:31 to 15:59 minutes recorded is "not
recorded": out of the session count and out of every denominator, and printed. One
lid-closed sleep removed the whole of Friday 2 Oct; a day the machine slept through is
not a day on which the drive had no signal."""

DRIVE_START_MIN = 16.0
"""Minutes after the open at which the shadow's trigger opens: the brief's 09:46, pinned on purpose.
The shadow used to read the live drive's ``opening_drive_start_min``; DRIVE-EARLY retired that key
(the live drive now opens at 09:31 under ``opening_drive_first_entry_min``) and the read fell back to
16.0 by accident. The shadow compares entry rules against the 09:46 trigger the brief pre-registered,
so its window must not move when the live drive's does; 16.0 also keeps the registry hash, and every
file written under it, valid."""

CALIBRATION_BAND_USD = 0.02
"""The replayed control's ask must match the real order's limit to within this, on average."""

CALIBRATION_SINCE = dt.date(2026, 9, 28)
"""First session the recorded ``webull_chain`` book exists. A real entry before it has no
recorded chain to compare with, which is a missing book and not a failed replay."""

PROMOTION_MEAN_USD = 3.0
PROMOTION_SIGN_SHARE = 0.80
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261003
"""Fixed, so the same book prints the same interval twice."""

HORIZONS_MIN: tuple[int, ...] = (5, 15, 30, 60)
"""Minutes after a fire at which the implied volatility and the spot are read."""

OPEN_FROM_BARS = "webull bars book"
OPEN_FROM_FILE = "opens file"
"""The operator's ``--opens`` map. It is not an estimate, but it is not the recorded open
either, so a sample that leans on one gets no verdict."""

BARS_SOURCE = "webull"
BARS_SYMBOL = "TSLA"
BARS_INTERVAL = "1m"

STATUS_COMPUTED = "computed"
STATUS_NOT_RECORDED = "not recorded"
STATUS_NO_OPEN = "no official open"
STATUS_NO_SNAPSHOTS = "no usable snapshots"
STATUS_UNLOADABLE = "unloadable"

FOREIGN_KEY = "foreign_source"
"""The ``excluded`` count of records that are not this venue's, this source's. Never paired."""


# ---------------------------------------------------------------- the arm set
@dataclass(frozen=True, slots=True)
class Arm:
    """One way of entering after a fire. Frozen: a changed arm is a new trial."""

    name: str
    delay_min: int
    persistence: bool
    """Must the same-direction reading still hold on the snapshot then held?"""

    same_contract: bool
    """Buy the control's own contract instead of choosing again (diagnostic only)."""

    role: str


CONTROL_ARM = "W0"

ARMS: tuple[Arm, ...] = (
    Arm("W0", 0, False, False, "control"),
    Arm("W10", 10, True, False, "candidate"),
    Arm("W15", 15, True, False, "candidate"),
    Arm("W10s", 10, False, True, "diagnostic"),
)

HOLDS_MIN: tuple[int, ...] = (45, 60)
"""Minutes held after each arm's own fill. 45 is primary; 60 is secondary."""

PRIMARY_HOLD_MIN = 45


@dataclass(frozen=True, slots=True)
class Cell:
    """One judged comparison: ``arm`` less the control, at one hold."""

    arm: str
    hold_min: int

    @property
    def label(self) -> str:
        return f"{self.arm}-{CONTROL_ARM} @{self.hold_min}m"


PRIMARY = Cell("W10", PRIMARY_HOLD_MIN)
CELLS: tuple[Cell, ...] = (PRIMARY, Cell("W15", 45), Cell("W10", 60), Cell("W15", 60))
"""The primary cell and the three secondary ones. The primary was chosen after looking at
the 14 real entries; it is frozen for the forward sample, which has not been looked at."""

TRIAL_CELLS = len(CELLS) + 1
"""Cells counted against multiplicity: the four judged plus the diagnostic anchor, the
conservative reading of the brief's "five non-trivial cells"."""


RICH_SURFACE_FILTER = "not replayed"
"""``select_contract`` skips an expiry its ``vols`` argument calls RICH. The shadow passes none
(the recorded book carries no term-structure reading), so the control and every candidate pick
as the drive would with the filter idle. Stated in the registry so that replaying it later is a
new registry and never pools with output made without it."""

SELECTION_CONFIG_KEYS = (
    "single_leg_delta_min", "single_leg_delta_max", "max_dte",
    "min_premium", "max_spread_fraction", "min_open_interest",
    "capital", "max_position_fraction", "max_cost_per_contract", cs.BUDGET_SHARE_KEY,
    "theta_budget", "max_hold_hours",
    # The hold the drive's decay ceiling is priced against (DECAY-HORIZON, 13 Oct 2026): a
    # key of its own since the ladder's `max_hold_hours` stopped being what the filter reads.
    # Adding it moves every registry hash, which is the point -- a ceiling of 130% a day picks
    # contracts a 65% one never could, so output made under the new key never pools with the
    # old.
    "entry_decay_horizon_hours",
    # R6's friction line is a hard constraint of the pick since QUICK-PROFIT-2 (F3): the multiple,
    # the quick-profit tier on/off and its dollars decide which contracts the drive may take.
    "target_friction_multiple", "quick_profit_enabled", "quick_profit_dollars",
    # The tier is the larger of the dollars and this share of the premium (FRIDAY-MODE, 19 Oct
    # 2026): the gate reads it, so a changed fraction picks different contracts for the same fire
    # and output made under it never pools with output made before.
    "quick_profit_fraction",
)
"""Every configuration key the control's pick reads: the delta band, the tenor cap, the
liquidity gate (``passes_liquidity``), the budget rule (``lab_budget``) and the decay ceiling
(``theta_budget`` over ``entry_decay_horizon_hours``; ``max_hold_hours`` is the ladder's clock
and stays listed so that a change to it is still a new registry). A test scans the drive's
source for the keys it reads and fails if one is missing here, and another that the horizon
(read through ``entry_decay_horizon_hours``, which a literal-key scan cannot see) is."""


def selection_rule(config: Mapping[str, Any]) -> dict[str, Any]:
    """Every number that decides WHICH CONTRACT the control (and each candidate) buys.

    The trigger is hashed elsewhere; this is the other half of what a result depends on. A
    changed delta band, tenor cap, liquidity gate or budget picks different contracts for
    the same fire, so output made under it must never pool with output made before.

    A key the drive reads with a default is recorded at that same default; a key it reads
    without one is ``None`` when absent (unknown is not zero, and the registry does not
    raise on a config the drive would refuse). The two derived budgets are the drive's own
    functions, called, not a second copy of them.
    """
    rules = ExitRules()
    defaults: dict[str, Any] = {
        "max_dte": 45, "max_cost_per_contract": 1e9, cs.BUDGET_SHARE_KEY: cs.DEFAULT_BUDGET_SHARE,
        "theta_budget": rules.theta_budget, "max_hold_hours": rules.max_hold_hours,
    }
    resolved = {k: _num(config.get(k, defaults.get(k))) for k in SELECTION_CONFIG_KEYS}
    # What the pick actually reads, by the drive's own function: a configuration that names no
    # horizon is recorded at the two hours the drive falls back to, and one the drive would
    # refuse is recorded as the value it would use, never as the unusable number.
    resolved["entry_decay_horizon_hours"] = _num(entry_decay_horizon_hours(config))

    def derived(fn: Callable[[], float]) -> float | None:
        try:
            return _num(fn())
        except (KeyError, TypeError, ValueError):
            return None

    return {
        "config": resolved,
        "constants": {"min_dte": cs.MIN_DTE, "session_hours": cs.SESSION_HOURS,
                      "assumed_daily_decay": rules.assumed_daily_decay},
        "rich_surface_filter": RICH_SURFACE_FILTER,
        "lab_budget_usd": derived(lambda: cs.lab_budget(dict(config))),
        "control_budget_effective_usd": derived(
            lambda: ca.effective_budget(config, ca.CONTROL_BUDGET_USD)),
    }


def protocol(config: Mapping[str, Any]) -> dict[str, Any]:
    """Everything a result depends on, as one JSON-safe mapping.

    The drive's trigger parameters are read from ``config`` (the shipped defaults,
    not the environment): a changed default is a changed trigger and must not pool
    with earlier output. So are the numbers that choose the contract
    (:func:`selection_rule`): a changed selection rule is a new registry.
    """
    threshold = od._trigger(config)
    return {
        "schema": SCHEMA_VERSION,
        "arms": [dataclasses.asdict(a) for a in ARMS],
        "holds_min": list(HOLDS_MIN),
        "cells": [dataclasses.asdict(c) for c in CELLS],
        "primary": dataclasses.asdict(PRIMARY),
        "control": CONTROL_ARM,
        "fees_usd": [ca.FEE_BUY_USD, ca.FEE_SELL_USD],
        "max_gap_s": MAX_GAP_S,
        "control_budget_usd": ca.CONTROL_BUDGET_USD,
        "selection": selection_rule(config),
        "flatten_before_close_min": ExitRules().close_before_end_min,
        "continuity_floor": CONTINUITY_FLOOR,
        "floors": {"windows": FLOOR_WINDOWS, "sessions": FLOOR_SESSIONS},
        "promotion": {"mean_usd": PROMOTION_MEAN_USD, "sign_share": PROMOTION_SIGN_SHARE},
        "calibration": {"band_usd": CALIBRATION_BAND_USD, "since": CALIBRATION_SINCE.isoformat()},
        "pricing": {"S0": "buy the ask, sell the bid", "S1": "one snapshot of delay on each leg"},
        "horizons_min": list(HORIZONS_MIN),
        "bootstrap": {"resamples": BOOTSTRAP_RESAMPLES, "seed": BOOTSTRAP_SEED},
        "fire": {
            "threshold": threshold,
            "start_min": DRIVE_START_MIN,
            "end_min": float(config.get("opening_drive_end_min", 28.0)),
            "max_fires": int(config.get("opening_drive_max_fires_per_day", 1) or 1),
            "refire_gap_min": float(config.get("drive_refire_min_gap_min", 120.0)),
            "refire_move_change": od._refire_change(config),
        },
    }


def registry_hash(config: Mapping[str, Any]) -> str:
    """A short digest of :func:`protocol`. Output with another hash is never pooled."""
    blob = json.dumps(protocol(config), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


# ------------------------------------------------------------------ small things
def _num(value: object) -> float | None:
    """A finite float, or ``None``. A null and a NaN both mean unknown."""
    if value is None:
        return None
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _aware(ts: object, what: str) -> dt.datetime:
    if not isinstance(ts, dt.datetime):
        raise TypeError(f"{what} must be a datetime, got {type(ts).__name__}")
    if ts.tzinfo is None:
        raise ValueError(f"{what} {ts!r} is naive; a naive timestamp is an error, "
                         "not a default-to-UTC")
    return ts


def _iso(ts: dt.datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(dt.UTC).isoformat()


def _clean(obj: Any) -> Any:
    """JSON-safe: floats rounded to 6 places, a non-finite number becomes ``None``."""
    if isinstance(obj, float):
        return round(obj, 6) if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


# ------------------------------------------------------------- the snapshots
@dataclass(frozen=True, slots=True)
class SnapMeta:
    """One recorded ``webull_chain`` capture, reduced to what the clock needs."""

    key: str
    taken_at: dt.datetime
    """The snapshot's own stamp."""

    ingest_ts: dt.datetime
    """When this machine had the whole of it (the latest ingest of any row): the only
    moment a decision may use it."""

    underlying_last: float | None
    """This snapshot's own real-time print, never a later one. ``None`` is unknown."""

    atm_iv: float | None = None
    """Mechanism only, derived from the recorded quote volatilities. Never a price."""

    def __post_init__(self) -> None:
        _aware(self.taken_at, "taken_at")
        _aware(self.ingest_ts, "ingest_ts")
        object.__setattr__(self, "underlying_last", _num(self.underlying_last))
        object.__setattr__(self, "atm_iv", _num(self.atm_iv))


class Timeline:
    """A session's snapshots on the clock this machine held them on."""

    __slots__ = ("_index", "_ingests", "snaps")

    def __init__(self, snaps: Iterable[SnapMeta]) -> None:
        self.snaps: tuple[SnapMeta, ...] = tuple(
            sorted(snaps, key=lambda s: (s.ingest_ts, s.key)))
        self._ingests = [s.ingest_ts for s in self.snaps]
        self._index = {s.key: i for i, s in enumerate(self.snaps)}

    def __len__(self) -> int:
        return len(self.snaps)

    def held(self, at: dt.datetime, max_gap_s: float = MAX_GAP_S
             ) -> tuple[SnapMeta | None, str | None]:
        """The latest snapshot this machine had received at ``at``, and why not if none.

        Point in time: only a snapshot whose ingest is at or before ``at``. And only one
        no more than ``max_gap_s`` old by its own stamp: a gap in the recording is
        unpriced, and the next snapshot after it is never borrowed to fill it.
        """
        _aware(at, "at")
        i = bisect.bisect_right(self._ingests, at) - 1
        if i < 0:
            return None, "no snapshot had been received by then"
        snap = self.snaps[i]
        gap = (at - snap.taken_at).total_seconds()
        if gap > max_gap_s:
            return None, (f"the latest snapshot held was {gap:.0f} s old, over the "
                          f"{max_gap_s:.0f} s limit (a recording gap is unpriced)")
        return snap, None

    def step(self, key: str, n: int = 1, max_hop_s: float = MAX_GAP_S) -> SnapMeta | None:
        """The snapshot ``n`` places after ``key``, or ``None`` across a recording hole.

        A delay that spans a hole in the recording is the hole, not a delay.
        """
        i = self._index.get(key)
        if i is None or i + n >= len(self.snaps):
            return None
        for m in range(i + 1, i + n + 1):
            hop = (self.snaps[m].ingest_ts - self.snaps[m - 1].ingest_ts).total_seconds()
            if hop > max_hop_s:
                return None
        return self.snaps[i + n]


@dataclass(frozen=True, slots=True)
class Continuity:
    recorded_minutes: int
    expected_minutes: int
    fraction: float
    ok: bool


def session_continuity(timeline: Timeline, day: dt.date,
                       floor: float = CONTINUITY_FLOOR) -> Continuity | None:
    """How much of the session's 09:31 to 15:59 minutes has a snapshot held in it.

    ``None`` when ``day`` is not a session. The expected count comes from the
    exchange calendar (a 13:00 close has fewer), never a hard-coded 390.
    """
    session = session_for(day)
    if session is None:
        return None
    expected = max(0, session.minutes - 1)
    seen: set[int] = set()
    for snap in timeline.snaps:
        k = int((snap.ingest_ts - session.open).total_seconds() // 60)
        if 1 <= k <= expected:
            seen.add(k)
    frac = len(seen) / expected if expected else 0.0
    return Continuity(len(seen), expected, frac, frac >= floor)


# --------------------------------------------------------------------- fires
@dataclass(frozen=True, slots=True)
class Fire:
    market_date: dt.date
    at: dt.datetime
    """The fire snapshot's ingest: the instant the drive could have acted."""

    snapshot_key: str
    direction: str
    move: float
    official_open: float
    spot: float

    @property
    def key(self) -> str:
        return f"{self.market_date.isoformat()}|{_iso(self.at)}"

    @property
    def right(self) -> str:
        return "C" if self.direction == "up" else "P"


def detect_fires(timeline: Timeline, official_open: float | None,
                 config: Mapping[str, Any], *, day: dt.date,
                 start_min: float | None = None) -> list[Fire]:
    """The drive's trigger and its re-fire rule, replayed over one session's snapshots.

    A fire is the first snapshot **held** inside the drive's window whose own
    real-time print is at least the threshold from the official open. Further fires
    only by the drive's own rule, which is :class:`OpeningDriveLog` used in memory:
    under the day's cap, at least the gap since the last fire, and the move changed
    by a full threshold since it. Unknown is not zero: a snapshot with no print is
    skipped, and an absent or non-positive open produces no fire.

    ``start_min`` moves the window's start (minutes after the open); the default is the
    pinned :data:`DRIVE_START_MIN`, so every DRIVE-WAIT call is unchanged. The timing arms
    pass the live drive's own first-entry minute (which is after the 09:30 bar has closed,
    so the open it reads the move against is the one the live drive reads).
    """
    open_px = _num(official_open)
    if open_px is None or open_px <= 0:
        return []
    session = session_for(day)
    if session is None:
        return []
    threshold = od._trigger(config)
    start = session.open + dt.timedelta(
        minutes=DRIVE_START_MIN if start_min is None else float(start_min))
    end = session.open + dt.timedelta(minutes=float(config.get("opening_drive_end_min", 28.0)))
    limit = int(config.get("opening_drive_max_fires_per_day", 1) or 1)
    gap = float(config.get("drive_refire_min_gap_min", 120.0))
    change = od._refire_change(config)
    drive_log = OpeningDriveLog()          # no path: in memory, nothing on disk
    out: list[Fire] = []
    for snap in timeline.snaps:
        local = snap.ingest_ts.astimezone(ET)
        if local.date() != day or not (start <= local < end):
            continue
        last = snap.underlying_last
        if last is None:
            continue
        move = (last - open_px) / open_px
        if drive_log.blocked(day, limit=limit, move=move, now=local,
                             min_gap_min=gap, min_move_change=change) is not None:
            continue
        if abs(move) + _MOVE_EPS < threshold:
            continue
        direction = "up" if move > 0 else "down"
        out.append(Fire(market_date=day, at=snap.ingest_ts, snapshot_key=snap.key,
                        direction=direction, move=move, official_open=open_px, spot=last))
        drive_log.record(day, occ_symbol="", direction=direction, move=move, at=local)
    return out


@dataclass(frozen=True, slots=True)
class Persistence:
    ok: bool
    move: float | None
    reason: str


def persistence_ok(snap: SnapMeta, fire: Fire, threshold: float) -> Persistence:
    """Does the fire's reading still hold on ``snap``? Same sign and the full threshold.

    Read from that snapshot's own print and nothing else. A print that is absent is
    unknown, and unknown does not persist.
    """
    last = snap.underlying_last
    if last is None or fire.official_open <= 0:
        return Persistence(False, None, "the snapshot carries no print, so persistence is unknown")
    move = (last - fire.official_open) / fire.official_open
    if (move > 0) != (fire.direction == "up") or move == 0:
        return Persistence(False, move, f"the move reversed: {move:+.2%} against a "
                                        f"{fire.direction} fire")
    if abs(move) + _MOVE_EPS < threshold:
        return Persistence(False, move, f"the move faded to {move:+.2%}, inside the "
                                        f"{threshold:.2%} threshold")
    return Persistence(True, move, "the same-direction reading still holds")


# ------------------------------------------------------------------ decisions
@dataclass(frozen=True, slots=True)
class ArmDecision:
    """Whether an arm bought after a fire, and if not, why not. Never a zero."""

    arm: str
    fire_key: str
    nominal_at: dt.datetime
    snapshot_key: str | None
    traded: bool
    reason: str | None
    persistence_move: float | None
    right: str | None
    symbol: str | None
    leg: ca.Leg | None = dataclasses.field(default=None, compare=False)
    """The recorded leg at the decision snapshot, or ``None`` for a same-contract arm
    (whose entry row is read from the contract's series at the nominal time)."""


def _no_trade(arm: Arm, fire: Fire, nominal: dt.datetime, why: str, *,
              snap: SnapMeta | None = None, move: float | None = None) -> ArmDecision:
    return ArmDecision(arm=arm.name, fire_key=fire.key, nominal_at=nominal,
                       snapshot_key=None if snap is None else snap.key, traded=False,
                       reason=why, persistence_move=move, right=fire.right, symbol=None)


def decide_arm(fire: Fire, arm: Arm, timeline: Timeline,
               chain_at: Callable[[SnapMeta], ca.ChainView | None],
               config: Mapping[str, Any], *,
               control: ArmDecision | None = None) -> ArmDecision:
    """What ``arm`` would have bought after ``fire``, or why it bought nothing.

    The snapshot is the latest this machine had **received** by the arm's nominal
    time (fire plus delay), and a recording gap makes the arm unpriced rather than
    borrowing a later snapshot. A persistence arm buys only if the same-direction
    reading still holds on that snapshot's own print; the contract is then chosen by
    the drive's own rule (:func:`tbot.research.cost_alternatives.pick_at_budget`,
    which calls ``select_contract``) at the control budget. A same-contract arm takes
    the control's contract and needs the control to have traded.
    """
    nominal = fire.at + dt.timedelta(minutes=arm.delay_min)
    snap, why = timeline.held(nominal)
    if snap is None:
        return _no_trade(arm, fire, nominal, why or "no snapshot")
    if arm.same_contract:
        if control is None or not control.traded or control.symbol is None:
            return _no_trade(arm, fire, nominal, "the control arm made no trade, so there is "
                             "no contract to hold back", snap=snap)
        return ArmDecision(arm=arm.name, fire_key=fire.key, nominal_at=nominal,
                           snapshot_key=snap.key, traded=True, reason=None,
                           persistence_move=None, right=control.right, symbol=control.symbol)
    move: float | None = None
    if arm.persistence:
        threshold = od._trigger(config)
        held = persistence_ok(snap, fire, threshold)
        move = held.move
        if not held.ok:
            return _no_trade(arm, fire, nominal, held.reason, snap=snap, move=move)
    chain = chain_at(snap)
    if chain is None:
        return _no_trade(arm, fire, nominal, "the snapshot's chain could not be built",
                         snap=snap, move=move)
    leg = ca.pick_at_budget(chain, right=fire.right, asof=fire.market_date,
                            budget=ca.CONTROL_BUDGET_USD, config=config)
    if leg is None:
        return _no_trade(arm, fire, nominal, "no contract passes the drive's filters at the "
                         "control budget", snap=snap, move=move)
    return ArmDecision(arm=arm.name, fire_key=fire.key, nominal_at=nominal,
                       snapshot_key=snap.key, traded=True, reason=None, persistence_move=move,
                       right=fire.right, symbol=leg.occ_symbol, leg=leg)


# -------------------------------------------------------------------- pricing
@dataclass(frozen=True, slots=True)
class ArmPrice:
    priced: bool
    reason: str | None
    pnl_usd: float | None
    fresh: bool
    cut_by_flatten: bool | None
    fill_at: dt.datetime | None = None
    exit_at: dt.datetime | None = None
    entry_ask: float | None = None
    exit_bid: float | None = None
    entry_quote_age_s: float | None = None
    exit_quote_age_s: float | None = None
    spot_in: float | None = None
    spot_out: float | None = None


def _unpriced(why: str, cut: bool | None = None) -> ArmPrice:
    return ArmPrice(priced=False, reason=why, pnl_usd=None, fresh=False, cut_by_flatten=cut)


def price_decision(decision: ArmDecision, series: Mapping[str, ca.LegSeries], hold_min: float,
                   *, timeline: Timeline | None = None, delay_snapshots: int = 0) -> ArmPrice:
    """Price one decision at one hold: buy the ask, sell the bid, the ledger's fees.

    ``delay_snapshots=0`` is **S0**. ``delay_snapshots=1`` is **S1**, the judge: the
    buy is the ask of the snapshot after the decision snapshot and the sale is the bid
    of the snapshot after the S0 exit, each across no recording hole. It needs the
    session's :class:`Timeline` to know what the next snapshot is, and it is
    unpriced, never filled from a snapshot further on, when the contract is absent
    from it.

    A hold the flatten cuts short is returned flagged and exits at the flatten: a
    120-minute hold that lasted 50 minutes is not a 120-minute observation. A recorded
    bid of zero is a real zero; a missing bid is not.
    """
    if not decision.traded or decision.symbol is None:
        return _unpriced(decision.reason or "no trade")
    series_for = series.get(decision.symbol)
    if series_for is None or not len(series_for):
        return _unpriced(f"{decision.symbol}: no recorded rows")
    nominal = decision.nominal_at
    leg = decision.leg or series_for.at(nominal)
    if leg is None:
        return _unpriced(f"{decision.symbol}: no row held at the entry time inside "
                         f"{MAX_GAP_S:.0f} s (a gap is unpriced, not filled from a later row)")
    try:
        hold = ca.hold_exit(nominal, hold_min)
    except ValueError as exc:
        return _unpriced(str(exc))
    t_entry, t_exit = nominal, hold.at
    if delay_snapshots:
        if timeline is None:
            raise ValueError("S1 pricing needs the session's timeline")
        by_key = {row.snapshot_key: row for row in series_for.rows}
        nxt = timeline.step(leg.snapshot_key, delay_snapshots)
        if nxt is None:
            return _unpriced("no delayed entry snapshot inside a recording-gap-free hop",
                             hold.cut_by_flatten)
        leg1 = by_key.get(nxt.key)
        if leg1 is None or leg1.ingest_ts is None:
            return _unpriced("contract not quoted at the delayed entry snapshot",
                             hold.cut_by_flatten)
        exit_row = series_for.at(hold.at)
        if exit_row is None:
            return _unpriced(f"no quote within {MAX_GAP_S:.0f} s of the exit time",
                             hold.cut_by_flatten)
        nxt_exit = timeline.step(exit_row.snapshot_key, delay_snapshots)
        leg_exit = None if nxt_exit is None else by_key.get(nxt_exit.key)
        if leg_exit is None or leg_exit.ingest_ts is None:
            return _unpriced("no delayed exit snapshot inside a recording-gap-free hop, or the "
                             "contract is absent from it", hold.cut_by_flatten)
        leg, t_entry, t_exit = leg1, leg1.ingest_ts, leg_exit.ingest_ts
    price = ca.price_structure(((leg, 1),), {decision.symbol: series_for},
                               t_entry=t_entry, t_exit=t_exit)
    if not price.priced or price.pnl_usd is None:
        return _unpriced(price.reason or "unpriced", hold.cut_by_flatten)
    lp = price.legs[0]
    return ArmPrice(
        priced=True, reason=None, pnl_usd=price.pnl_usd, fresh=price.fresh,
        cut_by_flatten=hold.cut_by_flatten, fill_at=t_entry, exit_at=t_exit,
        entry_ask=lp.entry_price, exit_bid=lp.exit_price,
        entry_quote_age_s=lp.entry_quote_age_s, exit_quote_age_s=lp.exit_quote_age_s,
        spot_in=price.spot_in, spot_out=price.spot_out)


@dataclass(frozen=True, slots=True)
class ArmPricing:
    decision: ArmDecision
    s0: Mapping[int, ArmPrice]
    s1: Mapping[int, ArmPrice]


def price_arm(decision: ArmDecision, series: Mapping[str, ca.LegSeries],
              timeline: Timeline, holds: Sequence[int] = HOLDS_MIN) -> ArmPricing:
    """One decision priced at every hold, at S0 and at S1."""
    return ArmPricing(
        decision=decision,
        s0={h: price_decision(decision, series, h) for h in holds},
        s1={h: price_decision(decision, series, h, timeline=timeline, delay_snapshots=1)
            for h in holds})


# -------------------------------------------------------------------- records
def _price_dict(p: ArmPrice) -> dict[str, Any]:
    return {"priced": p.priced, "reason": p.reason, "pnl_usd": p.pnl_usd, "fresh": p.fresh,
            "cut_by_flatten": p.cut_by_flatten, "fill_at": _iso(p.fill_at),
            "exit_at": _iso(p.exit_at), "entry_ask": p.entry_ask, "exit_bid": p.exit_bid,
            "entry_quote_age_s": p.entry_quote_age_s, "exit_quote_age_s": p.exit_quote_age_s,
            "spot_in": p.spot_in, "spot_out": p.spot_out}


def fire_record(fire: Fire, *, open_source: str,
                path: Mapping[int, Mapping[str, float | None]] | None = None) -> dict[str, Any]:
    """The fire itself: when, which way, from which open, and the path after it."""
    return _clean({
        "key": fire.key, "schema": SCHEMA_VERSION, "market_date": fire.market_date.isoformat(),
        "fire_ts": _iso(fire.at), "direction": fire.direction, "move": fire.move,
        "official_open": fire.official_open, "open_source": open_source, "spot": fire.spot,
        "venue": VENUE, "source": SOURCE, "price_basis": PRICE_BASIS,
        "path": {str(h): dict(v) for h, v in (path or {}).items()}})


def arm_records(fire: Fire, pricing: Mapping[str, ArmPricing], *,
                open_source: str) -> list[dict[str, Any]]:
    """One record per arm and hold for one fire. The key is deterministic.

    ``(market_date, fire_ts, arm, hold)``: a rerun replaces a record and never adds
    a second.
    """
    out: list[dict[str, Any]] = []
    for arm in ARMS:
        ap = pricing.get(arm.name)
        if ap is None:
            continue
        d = ap.decision
        for hold in sorted(ap.s0):
            out.append(_clean({
                "key": f"{fire.key}|{arm.name}|{hold}", "schema": SCHEMA_VERSION,
                "market_date": fire.market_date.isoformat(), "fire_ts": _iso(fire.at),
                "arm": arm.name, "role": arm.role, "hold_min": hold,
                "direction": fire.direction, "fire_move": fire.move,
                "official_open": fire.official_open, "open_source": open_source,
                "venue": VENUE, "source": SOURCE, "price_basis": PRICE_BASIS,
                "decided_at": _iso(d.nominal_at), "decision_snapshot": d.snapshot_key,
                "traded": d.traded, "reason": d.reason, "persistence_move": d.persistence_move,
                "symbol": d.symbol, "right": d.right,
                "s0": _price_dict(ap.s0[hold]), "s1": _price_dict(ap.s1[hold])}))
    return out


# --------------------------------------------------------------------- pairing
PRICING = ("S0", "S1")


@dataclass(frozen=True, slots=True)
class PairRow:
    market_date: str
    fire_ts: str
    diff_usd: float
    control_usd: float
    arm_usd: float
    start: dt.datetime
    end: dt.datetime


@dataclass(frozen=True, slots=True)
class PairedCell:
    arm: str
    hold_min: int
    pricing: str
    rows: tuple[PairRow, ...]
    excluded: Mapping[str, int]
    seen: int
    """Records of the arm at this hold, before any exclusion."""


def _parse(ts: str | None) -> dt.datetime | None:
    if ts is None:
        return None
    return dt.datetime.fromisoformat(ts)


def _is_ours(record: Mapping[str, Any]) -> bool:
    """Is this record a recorded ``webull_chain`` row at venue ``webull``?

    A record that names another source, another venue, or neither is not evidence about
    this book and is never paired with one that is: two providers once disagreed about the
    same day's volume by a factor of three. Unknown is not a match.
    """
    return record.get("source") == SOURCE and record.get("venue") == VENUE


def paired_cell(records: Iterable[Mapping[str, Any]], arm: str, hold_min: int,
                pricing: str = "S1") -> PairedCell:
    """``arm`` less the control, per fire, at one hold and one pricing.

    **A pair needs both sides.** An arm that did not trade, or a control that did not,
    or a side that is unpriced, has no pair: it is counted in ``excluded`` and left out,
    **never valued at zero**. A record of another source or venue is counted under
    ``foreign_source`` and left out, and a control of another source is not a control. The comparison is with the control's *same* hold, not the
    drive's real two-hour exit. A hold the flatten cut short on either side is
    excluded and counted, not passed off as a full hold, and so is a side whose quote
    was stale at either end.
    """
    if pricing not in PRICING:
        raise ValueError(f"pricing must be one of {PRICING}, not {pricing!r}")
    key = pricing.lower()
    pool = [r for r in records if r.get("hold_min") == hold_min]
    controls = {r["fire_ts"]: r for r in pool if r.get("arm") == CONTROL_ARM
                and r.get("market_date") is not None and _is_ours(r)}
    excluded = {"control_no_trade": 0, "arm_no_trade": 0, "unpriced": 0,
                "cut_by_flatten": 0, "stale_quote": 0, FOREIGN_KEY: 0}
    rows: list[PairRow] = []
    seen = 0
    for r in pool:
        if r.get("arm") != arm:
            continue
        seen += 1
        if not _is_ours(r):
            excluded[FOREIGN_KEY] += 1
            continue
        c = controls.get(r["fire_ts"])
        if c is None or not c.get("traded"):
            excluded["control_no_trade"] += 1
            continue
        if not r.get("traded"):
            excluded["arm_no_trade"] += 1
            continue
        a, b = r.get(key) or {}, c.get(key) or {}
        if not (a.get("priced") and b.get("priced") and a.get("pnl_usd") is not None
                and b.get("pnl_usd") is not None):
            excluded["unpriced"] += 1
            continue
        if a.get("cut_by_flatten") or b.get("cut_by_flatten"):
            excluded["cut_by_flatten"] += 1
            continue
        if not (a.get("fresh") and b.get("fresh")):
            excluded["stale_quote"] += 1
            continue
        ends = [t for t in (_parse(a.get("exit_at")), _parse(b.get("exit_at"))) if t]
        start = _parse(r["fire_ts"])
        if not ends or start is None:
            excluded["unpriced"] += 1
            continue
        rows.append(PairRow(r["market_date"], r["fire_ts"], a["pnl_usd"] - b["pnl_usd"],
                            b["pnl_usd"], a["pnl_usd"], start, max(ends)))
    return PairedCell(arm, hold_min, pricing, tuple(rows), excluded, seen)


def _independent(rows: Sequence[PairRow]) -> list[PairRow]:
    """The non-overlapping pairs, by the repository's own sweep (hold windows)."""
    by_key = {r.fire_ts: r for r in rows}
    kept = ca.independent_windows(
        ca.HoldWindow(cycle_at=r.start, resolve_after=r.end, key=r.fire_ts) for r in rows)
    return sorted((by_key[w.key] for w in kept), key=lambda r: r.fire_ts)


def session_bootstrap(by_session: Mapping[str, Sequence[float]], *, level: float = 0.95,
                      resamples: int = BOOTSTRAP_RESAMPLES,
                      seed: int = BOOTSTRAP_SEED) -> tuple[float, float]:
    """A percentile interval for the mean, resampling whole sessions.

    The unit that is resampled is the session, because two fires in one session share
    one market. The statistic is the mean over every pair in the sessions drawn.
    """
    sessions = [list(v) for _, v in sorted(by_session.items()) if len(v)]
    if not sessions:
        raise ValueError("no sessions to resample")
    sums = [math.fsum(v) for v in sessions]
    counts = [len(v) for v in sessions]
    rng = random.Random(seed)
    n = len(sessions)
    means = []
    for _ in range(resamples):
        total = 0.0
        count = 0
        for _i in range(n):
            j = rng.randrange(n)
            total += sums[j]
            count += counts[j]
        means.append(total / count)
    means.sort()
    tail = (1.0 - level) / 2.0
    lo = means[math.floor(tail * resamples)]
    hi = means[min(resamples - 1, math.ceil((1.0 - tail) * resamples) - 1)]
    return lo, hi


def summarise_cell(cell: PairedCell, *, floor_windows: int | None = None,
                   floor_sessions: int | None = None) -> dict[str, Any]:
    """The statistics of one cell, or ``INSUFFICIENT`` with only the counts.

    Computed over the **independent** windows, the same observations the count claims.
    Below :data:`FLOOR_WINDOWS` windows or :data:`FLOOR_SESSIONS` sessions the mean, the
    interval, the sign by session, the halves and the confidence are not computed at all,
    so there is nothing to misread as a finding.
    """
    fw = FLOOR_WINDOWS if floor_windows is None else floor_windows
    fs = FLOOR_SESSIONS if floor_sessions is None else floor_sessions
    kept = _independent(cell.rows)
    by_session: dict[str, list[float]] = {}
    for r in kept:
        by_session.setdefault(r.market_date, []).append(r.diff_usd)
    sessions = len(by_session)
    out: dict[str, Any] = {
        "arm": cell.arm, "hold_min": cell.hold_min, "pricing": cell.pricing,
        "label": f"{cell.arm}-{CONTROL_ARM} @{cell.hold_min}m {cell.pricing}",
        "records": cell.seen, "pairs": len(cell.rows), "windows": len(kept),
        "sessions": sessions, "floor_windows": fw, "floor_sessions": fs,
        "excluded": dict(cell.excluded),
        "better": sum(1 for r in kept if r.diff_usd > 0),
        "worse": sum(1 for r in kept if r.diff_usd < 0),
        "insufficient": len(kept) < fw or sessions < fs,
        "mean_usd": None, "interval_usd": None, "session_signs": None,
        "positive_session_share": None, "halves_usd": None, "shadow_confidence": None,
        "label_shadow": "SHADOW: replayed quotes, never a real-venue fill; not money confidence"}
    if out["insufficient"]:
        return out
    diffs = [r.diff_usd for r in kept]
    means = {d: statistics.fmean(v) for d, v in sorted(by_session.items())}
    lo, hi = session_bootstrap(by_session)
    dates = sorted(by_session)
    half = len(dates) // 2
    first = [x for d in dates[:half] for x in by_session[d]]
    second = [x for d in dates[half:] for x in by_session[d]]
    out.update({
        "mean_usd": statistics.fmean(diffs), "interval_usd": [lo, hi],
        "session_signs": [{"market_date": d, "n": len(by_session[d]), "mean_usd": m,
                           "sign": "+" if m > 0 else "-" if m < 0 else "0"}
                          for d, m in means.items()],
        "positive_session_share": sum(1 for m in means.values() if m > 0) / len(means),
        "halves_usd": [statistics.fmean(first) if first else None,
                       statistics.fmean(second) if second else None],
        "shadow_confidence": probability_positive(list(means.values()))})
    return out


PROMOTION_RULE = (
    "Promotion rule (printed, not applied; nothing here promotes anything): at "
    f"{FLOOR_WINDOWS} independent windows over {FLOOR_SESSIONS} sessions, the primary cell "
    f"({PRIMARY.label}) has a paired mean at S1 pricing of at least +${PROMOTION_MEAN_USD:.0f} "
    "a contract with a 95% session-bootstrap lower bound above zero, a positive mean on at "
    f"least {PROMOTION_SIGN_SHARE:.0%} of sessions and in BOTH halves (split by date), and the "
    "same cell at S0 pricing is also positive; the trial count includes everything in the "
    "research brief's section 4.4 item 5. Otherwise: no edge shown.")


def promotion_check(s1: Mapping[str, Any], s0: Mapping[str, Any]) -> tuple[str, str]:
    """``(status, reason)`` for the primary cell. Informational only.

    ``INSUFFICIENT``, ``no edge shown`` or ``rule satisfied``. The last is eligibility
    for an operator decision about a paper arm, not a claim of an edge.
    """
    if s1["insufficient"]:
        return "INSUFFICIENT", (f"{s1['windows']} independent window(s) over {s1['sessions']} "
                                f"session(s); the floor is {s1['floor_windows']} over "
                                f"{s1['floor_sessions']}")
    if s0["insufficient"]:
        return "INSUFFICIENT", (f"the same cell at S0 pricing has {s0['windows']} window(s) "
                                f"over {s0['sessions']} session(s)")
    lo = s1["interval_usd"][0]
    if not s1["mean_usd"] >= PROMOTION_MEAN_USD:
        return "no edge shown", (f"S1 paired mean {s1['mean_usd']:+.2f} is under "
                                 f"+{PROMOTION_MEAN_USD:.2f}")
    if not lo > 0:
        return "no edge shown", f"the 95% lower bound {lo:+.2f} is not above zero"
    if s1["positive_session_share"] < PROMOTION_SIGN_SHARE:
        return "no edge shown", (f"only {s1['positive_session_share']:.0%} of sessions are "
                                 f"positive; {PROMOTION_SIGN_SHARE:.0%} are needed")
    h1, h2 = s1["halves_usd"]
    if not (h1 is not None and h2 is not None and h1 > 0 and h2 > 0):
        return "no edge shown", f"a half is not positive (first {h1}, second {h2})"
    if not s0["mean_usd"] > 0:
        return "no edge shown", f"the S0 paired mean {s0['mean_usd']:+.2f} is not above zero"
    return "rule satisfied", ("eligible for an operator decision about a paper arm; this is "
                              "not a claim of an edge")


# ------------------------------------------------------------- calibration
@dataclass(frozen=True, slots=True)
class CalibrationPair:
    """A real drive entry, what the book recorded for it, and what the replayed control would buy."""

    market_date: dt.date
    real_symbol: str
    real_limit: float | None
    real_contract_ask: float | None
    """The recorded ask of the **real** contract on the snapshot held at the fill: did the
    book record the quote the drive saw? ``None`` when the book did not quote it then."""

    pick_symbol: str | None = None
    """The contract the replayed control chooses on that snapshot, at the budget the real
    order had. ``None`` when the control would have bought nothing."""

    pick_ask: float | None = None
    """The recorded ask of **that** contract: the price the replayed ``W0`` would have paid."""


def _mean_abs_gap(values: Iterable[float | None], limits: Iterable[float]) -> float | None:
    gaps = [abs(v - lim) for v, lim in zip(values, limits, strict=True) if v is not None]
    return statistics.fmean(gaps) if gaps else None


def calibration_check(pairs: Iterable[CalibrationPair],
                      band: float = CALIBRATION_BAND_USD) -> dict[str, Any]:
    """Does the replayed control pay what the drive really paid?

    The design's rule: the replayed ``W0`` ask must equal the real order's limit on days the
    drive really bought, to within ``band`` on average, otherwise the report says so and
    **withholds**. Only real entries since :data:`CALIBRATION_SINCE` with a known limit count.

    Two prices are compared with the limit, and both must reproduce:

    * the **control's own ask** (``pick_ask``): the contract ``W0`` would have bought on the
      snapshot held at the real fill, at the budget the real order had. This is the judged
      figure, because the arms are paired with the control and not with the drive. A control
      that would have bought a different, dearer or cheaper contract is not the drive, and
      a verdict about waiting after *its* purchase is not a verdict about the drive;
    * the recorded ask of the **real contract** (``real_contract_ask``): did the book record
      the quote the drive saw? Without this a failed replay could not be told from a book
      that is wrong.

    A contract the book did not quote, or a control that would have bought nothing, is a
    failure to reproduce and not a gap of zero. ``unverified`` when there is nothing to
    compare (not a pass); ``failed`` when either mean gap is over the band; the caller
    withholds the verdict on ``failed``. Whether the control chose the same contract is
    reported beside it.
    """
    usable = [p for p in pairs if p.market_date >= CALIBRATION_SINCE
              and p.real_limit is not None]
    if not usable:
        return {"status": "unverified", "n": 0, "priced": 0, "book_priced": 0,
                "selection_matched": 0, "mean_abs_gap_usd": None,
                "book_mean_abs_gap_usd": None, "band_usd": band, "reason": (
                    f"no real Webull drive entry since {CALIBRATION_SINCE} with a recorded "
                    "limit to compare against")}
    limits = [p.real_limit for p in usable]            # type: ignore[misc]
    priced = [p for p in usable if p.pick_ask is not None]
    book_priced = [p for p in usable if p.real_contract_ask is not None]
    mean_gap = _mean_abs_gap([p.pick_ask for p in usable], limits)
    book_gap = _mean_abs_gap([p.real_contract_ask for p in usable], limits)
    same = sum(1 for p in usable if p.pick_symbol == p.real_symbol)
    n = len(usable)
    out: dict[str, Any] = {
        "n": n, "priced": len(priced), "book_priced": len(book_priced),
        "selection_matched": same, "mean_abs_gap_usd": mean_gap,
        "book_mean_abs_gap_usd": book_gap, "band_usd": band,
        "pairs": [{"market_date": p.market_date.isoformat(), "real_symbol": p.real_symbol,
                   "real_limit": p.real_limit, "real_contract_ask": p.real_contract_ask,
                   "pick_symbol": p.pick_symbol, "pick_ask": p.pick_ask} for p in usable]}
    sel = (f"; the replayed control would have chosen the same contract for {same} of {n} "
           f"({n - same} different contract(s); W0 is the drive's rule without its RICH-expiry "
           "skip, not the drive)")
    problems: list[str] = []
    if len(priced) < n:
        problems.append(f"the replayed control would have bought nothing for {n - len(priced)} "
                        f"of {n} real entries")
    if len(book_priced) < n:
        problems.append(f"the book did not quote the real contract at the fill for "
                        f"{n - len(book_priced)} of {n} real entries")
    if mean_gap is not None and mean_gap > band + 1e-9:
        problems.append(f"the replayed control's ask differs from the real limit by "
                        f"${mean_gap:.4f} on average, over the ${band:.2f} band")
    if book_gap is not None and book_gap > band + 1e-9:
        problems.append(f"the book's ask for the real contract differs from the real limit by "
                        f"${book_gap:.4f} on average, over the ${band:.2f} band")
    if problems:
        out.update(status="failed", reason="; ".join(problems) + sel)
    else:
        out.update(status="ok", reason=f"{n} of {n} replayed control prices reproduced the real "
                                       f"limit inside ${band:.2f}{sel}")
    return out


# ----------------------------------------------------------------- the open
@dataclass(frozen=True, slots=True)
class OpenReading:
    price: float | None
    source: str | None
    note: str


def official_open_from_bars(records: Iterable[Mapping[str, Any]], day: dt.date) -> OpenReading:
    """The official open: the open of the first ``09:30`` Webull one-minute bar.

    Read from the recorded bars book and from nothing else: not a decision rationale
    (which exists only on days the drive bought, and so selects the sample), not the
    first bar available, not the previous close. The bar must be stamped exactly at the
    session open and **final** (served as final at some cycle). Where versions disagree
    the earliest-finalised one is used and the disagreement is named. ``None`` when
    there is no such bar: an absent open is an exclusion, never an estimate.
    """
    session = session_for(day)
    if session is None:
        return OpenReading(None, None, f"{day} is not a trading session")
    want = session.open.astimezone(ET)
    versions: list[Mapping[str, Any]] = []
    finals: dict[str, str] = {}
    for r in records:
        if r.get("symbol") != BARS_SYMBOL or r.get("interval") != BARS_INTERVAL \
                or r.get("source") != BARS_SOURCE:
            continue
        try:
            stamp = dt.datetime.fromisoformat(str(r.get("bar_ts")))
        except ValueError:
            continue
        if stamp.tzinfo is None or stamp.astimezone(ET) != want:
            continue
        if r.get("kind") == "version":
            versions.append(r)
        elif r.get("kind") == "final" and r.get("content_hash") and r.get("final_at"):
            h = str(r["content_hash"])
            if h not in finals or str(r["final_at"]) < finals[h]:
                finals[h] = str(r["final_at"])
    finalised = [(finals[str(v["content_hash"])], v) for v in versions
                 if str(v.get("content_hash")) in finals and _num(v.get("o")) is not None
                 and _num(v.get("o")) > 0]  # type: ignore[operator]
    if not finalised:
        why = "a 09:30 bar exists but none was served as final" if versions \
            else "no 09:30 bar in the Webull bars book"
        return OpenReading(None, None, why)
    finalised.sort(key=lambda t: t[0])
    chosen = finalised[0][1]
    opens = sorted({float(v["o"]) for _, v in finalised})
    note = "first final 09:30 bar"
    if len(opens) > 1:
        note += f"; versions disagree on the open ({', '.join(f'{o:.4f}' for o in opens)})"
    return OpenReading(float(chosen["o"]), OPEN_FROM_BARS, note)


# ------------------------------------------------------------- the mechanism
def atm_iv(rows: Iterable[tuple[dt.date, float, float | None]], spot: float | None,
           asof: dt.date) -> float | None:
    """The implied volatility at the money in the nearest expiry that is not today's.

    ``rows`` are ``(expiry, strike, iv)``. The expiry is the soonest after ``asof`` that
    has a row with a known volatility; the strike is the one nearest ``spot``; the
    figure is the mean of what was recorded there. Derived from recorded quote
    volatilities, labelled so wherever it is shown, and ``None`` when anything is
    unknown (never zero).
    """
    s = _num(spot)
    if s is None:
        return None
    usable = [(e, k, v) for e, k, iv in rows if (v := _num(iv)) is not None and v > 0
              and e > asof and _num(k) is not None]
    if not usable:
        return None
    expiry = min(e for e, _, _ in usable)
    near = [(abs(k - s), k, v) for e, k, v in usable if e == expiry]
    best = min(d for d, _, _ in near)
    return statistics.fmean(v for d, _, v in near if d == best)


def path_after(timeline: Timeline, snap: SnapMeta, direction: str,
               horizons: Sequence[int] = HORIZONS_MIN) -> dict[int, dict[str, float | None]]:
    """How the implied volatility (vol points) and the spot (signed to the direction) moved.

    Each horizon reads the snapshot held at ``snap`` plus that many minutes. A missing
    snapshot, a recording gap, or an unknown figure is ``None``, never a zero change.
    """
    sign = 1.0 if direction == "up" else -1.0
    out: dict[int, dict[str, float | None]] = {}
    for h in horizons:
        later, _why = timeline.held(snap.ingest_ts + dt.timedelta(minutes=h))
        iv = spot = None
        if later is not None and later.key != snap.key:
            if later.atm_iv is not None and snap.atm_iv is not None:
                iv = (later.atm_iv - snap.atm_iv) * 100.0
            if later.underlying_last is not None and snap.underlying_last is not None:
                spot = sign * (later.underlying_last - snap.underlying_last)
        out[h] = {"iv_change_pts": iv, "spot_change_signed": spot}
    return out


def bucket_of(ts: dt.datetime) -> str:
    """The 30-minute Eastern clock bucket of a timestamp, e.g. ``09:30``, ``10:00``."""
    local = _aware(ts, "ts").astimezone(ET)
    return f"{local.hour:02d}:{30 * (local.minute // 30):02d}"


def control_table(timeline: Timeline, config: Mapping[str, Any], *,
                  day: dt.date) -> dict[str, dict[str, dict[str, float]]]:
    """Unconditional one-session aggregates of the same paths, by clock bucket.

    Every snapshot held in the drive's window contributes its own path to each horizon,
    whether or not anything fired. Spot changes are kept unsigned (a control has no
    direction); the matched comparison applies each fire's sign. Small enough to store
    per session, so a later night does not need an old session's book.
    """
    session = session_for(day)
    if session is None:
        return {}
    start = session.open + dt.timedelta(minutes=DRIVE_START_MIN)
    end = session.open + dt.timedelta(minutes=float(config.get("opening_drive_end_min", 28.0)))
    table: dict[str, dict[str, dict[str, float]]] = {}
    for snap in timeline.snaps:
        local = snap.ingest_ts.astimezone(ET)
        if local.date() != day or not (start <= local < end):
            continue
        path = path_after(timeline, snap, "up")
        cell = table.setdefault(bucket_of(snap.ingest_ts), {})
        for h, p in path.items():
            agg = cell.setdefault(str(h), {"n_iv": 0, "iv_sum": 0.0, "n_spot": 0, "spot_sum": 0.0})
            if p["iv_change_pts"] is not None:
                agg["n_iv"] += 1
                agg["iv_sum"] += p["iv_change_pts"]
            if p["spot_change_signed"] is not None:
                agg["n_spot"] += 1
                agg["spot_sum"] += p["spot_change_signed"]
    return table


def mechanism_summary(fires: Iterable[Mapping[str, Any]],
                      tables: Iterable[Mapping[str, Mapping[str, Mapping[str, float]]]]
                      ) -> dict[str, Any]:
    """Post-fire paths beside the matched unconditional minutes, with n for both.

    Each fire is matched to the control population of its own 30-minute clock bucket,
    pooled over every recorded session; the control spot change takes the fire's
    direction. A path read with the control left out would be a clock effect mistaken
    for a signal: implied volatility falls through the morning whether or not anything
    fired.
    """
    pooled: dict[str, dict[str, dict[str, float]]] = {}
    for table in tables:
        for bucket, per_h in table.items():
            for h, agg in per_h.items():
                dst = pooled.setdefault(bucket, {}).setdefault(
                    h, {"n_iv": 0, "iv_sum": 0.0, "n_spot": 0, "spot_sum": 0.0})
                for k in dst:
                    dst[k] += float(agg.get(k, 0.0))
    out: dict[str, Any] = {}
    fire_list = list(fires)
    for h in HORIZONS_MIN:
        iv_f, sp_f, iv_c, sp_c = [], [], [], []
        n_iv_c = n_sp_c = 0
        for f in fire_list:
            p = (f.get("path") or {}).get(str(h)) or {}
            sign = 1.0 if f.get("direction") == "up" else -1.0
            agg = pooled.get(bucket_of(_aware(_parse(f["fire_ts"]), "fire_ts")), {}).get(str(h))
            if p.get("iv_change_pts") is not None:
                iv_f.append(p["iv_change_pts"])
                if agg and agg["n_iv"]:
                    iv_c.append(agg["iv_sum"] / agg["n_iv"])
                    n_iv_c += int(agg["n_iv"])
            if p.get("spot_change_signed") is not None:
                sp_f.append(p["spot_change_signed"])
                if agg and agg["n_spot"]:
                    sp_c.append(sign * agg["spot_sum"] / agg["n_spot"])
                    n_sp_c += int(agg["n_spot"])
        out[str(h)] = {
            "fire_n_iv": len(iv_f), "fire_iv_change_pts": statistics.fmean(iv_f) if iv_f else None,
            "control_n_iv": n_iv_c, "control_iv_change_pts": statistics.fmean(iv_c) if iv_c else None,
            "fire_n_spot": len(sp_f),
            "fire_spot_change_signed": statistics.fmean(sp_f) if sp_f else None,
            "control_n_spot": n_sp_c,
            "control_spot_change_signed": statistics.fmean(sp_c) if sp_c else None}
    return out


def mechanism_lines(summary: Mapping[str, Any]) -> list[str]:
    """The mechanism as printed lines: every figure beside its control and both counts."""
    def fmt(v: float | None, spec: str) -> str:
        return "n/a" if v is None else format(v, spec)

    lines = ["mechanism (derived from recorded quote volatilities, not a price): the path "
             "after a fire beside matched unconditional minutes of the same clock bucket"]
    for h in HORIZONS_MIN:
        m = summary.get(str(h))
        if not m:
            continue
        lines.append(
            f"  +{h:>2} min  IV change (vol pts): after a fire {fmt(m['fire_iv_change_pts'], '+.2f')} "
            f"(n={m['fire_n_iv']}) | matched unconditional {fmt(m['control_iv_change_pts'], '+.2f')} "
            f"(n={m['control_n_iv']});  spot in the fire's direction ($ a share): after a fire "
            f"{fmt(m['fire_spot_change_signed'], '+.2f')} (n={m['fire_n_spot']}) | matched "
            f"unconditional {fmt(m['control_spot_change_signed'], '+.2f')} "
            f"(n={m['control_n_spot']})")
    return lines


# ---------------------------------------------------------------- the verdict
def verdict(summary: Mapping[str, Any]) -> tuple[str, str]:
    """``(status, reason)`` for the whole run.

    ``INSUFFICIENT`` below the floor on the primary cell. ``withheld`` when the replay is
    not shown to reproduce the real orders, or when the numbers pass on a sample that
    leans on an open that is not from the bars book. ``no edge shown`` when the rule is
    not met. ``rule satisfied`` is eligibility for an operator decision, not an edge.
    """
    s1, s0 = summary["primary"]["S1"], summary["primary"]["S0"]
    status, reason = promotion_check(s1, s0)
    if status == "INSUFFICIENT":
        return status, reason
    cal = summary["calibration"]
    if cal["status"] == "failed":
        return "withheld", ("the replayed control does not reproduce the real orders: "
                            + str(cal["reason"]))
    if status == "rule satisfied" and summary["non_bars_open_sessions"]:
        return "withheld", (f"the numbers pass, but {summary['non_bars_open_sessions']} "
                            "session(s) use an official open that is not the recorded bars "
                            "book's; no verdict is given on that sample")
    return status, reason


def build_summary(records: Sequence[Mapping[str, Any]], *, calibration: Mapping[str, Any],
                  sessions: Mapping[str, Mapping[str, Any]],
                  fires: Sequence[Mapping[str, Any]], tables: Iterable[Mapping[str, Any]],
                  floor_windows: int | None = None,
                  floor_sessions: int | None = None) -> dict[str, Any]:
    """Everything the report prints, from the records on file. Pure."""
    cells: dict[str, dict[str, Any]] = {}
    for cell in CELLS:
        for pricing in PRICING:
            s = summarise_cell(paired_cell(records, cell.arm, cell.hold_min, pricing),
                               floor_windows=floor_windows, floor_sessions=floor_sessions)
            cells[f"{cell.arm}|{cell.hold_min}|{pricing}"] = s
    primary = {p: cells[f"{PRIMARY.arm}|{PRIMARY.hold_min}|{p}"] for p in PRICING}
    used_dates = {r["market_date"] for r in records}
    non_bars = sum(1 for d in used_dates if (sessions.get(d) or {}).get("open_source")
                   not in (None, OPEN_FROM_BARS))
    computed = [d for d, s in sessions.items() if s.get("status") == STATUS_COMPUTED]
    summary: dict[str, Any] = {
        "schema": SCHEMA_VERSION, "venue": VENUE, "source": SOURCE, "price_basis": PRICE_BASIS,
        "sessions_computed": len(computed),
        "sessions_excluded": {d: s.get("status") for d, s in sorted(sessions.items())
                              if s.get("status") != STATUS_COMPUTED},
        "fires": len(fires), "cells": cells, "primary": primary, "calibration": dict(calibration),
        "non_bars_open_sessions": non_bars, "trial_cells": TRIAL_CELLS,
        "mechanism": mechanism_summary(fires, tables),
        "promotion_rule": PROMOTION_RULE, "promotion_applied": False,
    }
    status, reason = verdict(summary)
    summary["verdict"] = {"status": status, "reason": reason}
    return _clean(summary)


# =====================================================================================
# ENTRY-ARMS-2: the timing arms (FADE, WAIT_PULLBACK, NEAR_MONEY, LATE_SKIP)
# =====================================================================================
#
# Everything below is a SEPARATE section (rule J0: a new strategy may never change an
# existing one). It has its own registry, its own records and its own summary. Nothing above
# this line reads anything below it, so adding, changing or failing a timing arm cannot move a
# DRIVE-WAIT row, hash, cell or verdict. It reuses the snapshot timeline, the picker, the
# pricing, the cost model, the independence sweep, the paired cell, the summary and the
# verdict by calling them, never by copying them.

TIMING_SCHEMA_VERSION = 1

FADE = "FADE"
WAIT_PULLBACK = "WAIT_PULLBACK"
NEAR_MONEY = "NEAR_MONEY"
LATE_SKIP = "LATE_SKIP"

ROLE_CONTROL = "control"
ROLE_CANDIDATE = "candidate"
ROLE_REFUSAL = "refusal"

TIMING_HOLDS_MIN: tuple[int, ...] = (15, 30, 45, 60)
"""Minutes held after each arm's own fill. 15 and 30 are the horizons the 8-year tape study
(``entry-timing.md``, second study) found the fade's effect at; 45 and 60 are the DRIVE-WAIT
holds, kept so a timing cell and a wait cell can be read side by side."""

TIMING_PRIMARY_HOLD_MIN = 30
"""The one hold each timing arm is judged on (the others are secondary). Chosen before any
timing row existed: 30 minutes is the longer of the two horizons the study named, and the one
the option's spread is least able to swallow."""

WAIT_PULLBACK_FRACTION = 1.0 / 3.0
"""A drive must give back at least this share of its extension before a resume can signal."""

WAIT_DEADLINE_ET = dt.time(11, 0)
"""WAIT_PULLBACK gives up at this Eastern clock time: no signal at or after it, no fill at or
after it. The exchange calendar's early closes all fall after it."""

NEAR_MONEY_DELTA_MIN = 0.40
NEAR_MONEY_DELTA_MAX = 0.50
NEAR_MONEY_DTE_MIN = 2
NEAR_MONEY_DTE_MAX = 7

LATE_SKIP_MOVE = 0.015
"""LATE_SKIP refuses a fire whose move off the open, at the reading, is at least this."""

_PRICE_EPS = 1e-9

REASON_NO_SNAPSHOT = "no_snapshot"
REASON_NO_CHAIN = "no_chain"
REASON_NO_CONTRACT = "no_contract"
REASON_SKIPPED = "skipped_late_move"


@dataclass(frozen=True, slots=True)
class TimingArm:
    """One timing arm, frozen: a changed arm is a new trial (a new registry hash)."""

    name: str
    role: str
    rule: str


TIMING_ARMS: tuple[TimingArm, ...] = (
    TimingArm(CONTROL_ARM, ROLE_CONTROL,
              "the drive's own contract at the fire snapshot: the DRIVE-WAIT control's rule, "
              "replayed on this section's own fires and holds"),
    TimingArm(FADE, ROLE_CANDIDATE,
              "at the fire snapshot, buy the OPPOSITE side by the drive's own contract rule"),
    TimingArm(WAIT_PULLBACK, ROLE_CANDIDATE,
              "the drive's side, only after the move gave back at least one third of its "
              "extension and a one-minute bar then closed back in the drive's direction "
              "(signal on the bar's close, fill on the next snapshot, give up at 11:00 ET)"),
    TimingArm(NEAR_MONEY, ROLE_CANDIDATE,
              "the drive's side, at |delta| 0.40-0.50 and 2-7 DTE, every other gate the "
              "drive's own picker's, all applied before ranking"),
    TimingArm(LATE_SKIP, ROLE_REFUSAL,
              "the drive's own trade, refused when the move off the open at the reading is "
              "already 1.5% or more"),
)

TIMING_JUDGED: tuple[str, ...] = tuple(a.name for a in TIMING_ARMS if a.role != ROLE_CONTROL)
"""The arms with a verdict. The control is the baseline every one of them is read against."""

TIMING_TRIAL_CELLS = len(TIMING_JUDGED) * len(TIMING_HOLDS_MIN)

TIMING_PROMOTION_RULE = (
    "Promotion rule (printed, not applied; nothing here promotes anything), per arm: at "
    f"{FLOOR_WINDOWS} independent windows over {FLOOR_SESSIONS} sessions, the arm's primary cell "
    f"(its paired difference against the baseline at {TIMING_PRIMARY_HOLD_MIN} minutes) has a "
    f"mean at S1 pricing of at least +${PROMOTION_MEAN_USD:.0f} a contract with a 95% "
    f"session-bootstrap lower bound above zero, positive on at least {PROMOTION_SIGN_SHARE:.0%} "
    "of sessions and in BOTH halves, and the same cell at S0 pricing is also positive. "
    f"{TIMING_TRIAL_CELLS} cells are judged here besides the DRIVE-WAIT cells, so a pass is "
    "eligibility for an operator decision about a paper arm and never a finding. "
    "Otherwise: no edge shown.")


# ------------------------------------------------------------- the registry
def timing_protocol(config: Mapping[str, Any]) -> dict[str, Any]:
    """Everything a timing result depends on, as one JSON-safe mapping.

    The fire window starts at the live drive's own first-entry minute (read from the shipped
    configuration, so a change to it is a new trial, not a silent move of a pre-registered
    window). Nothing here is shared with :func:`protocol`: a change to either registry can
    never invalidate the other.
    """
    threshold = od._trigger(config)
    return {
        "schema": TIMING_SCHEMA_VERSION,
        "arms": [dataclasses.asdict(a) for a in TIMING_ARMS],
        "holds_min": list(TIMING_HOLDS_MIN),
        "primary_hold_min": TIMING_PRIMARY_HOLD_MIN,
        "control": CONTROL_ARM,
        "fees_usd": [ca.FEE_BUY_USD, ca.FEE_SELL_USD],
        "max_gap_s": MAX_GAP_S,
        "control_budget_usd": ca.CONTROL_BUDGET_USD,
        "selection": selection_rule(config),
        "flatten_before_close_min": ExitRules().close_before_end_min,
        "continuity_floor": CONTINUITY_FLOOR,
        "floors": {"windows": FLOOR_WINDOWS, "sessions": FLOOR_SESSIONS},
        "promotion": {"mean_usd": PROMOTION_MEAN_USD, "sign_share": PROMOTION_SIGN_SHARE},
        "pricing": {"S0": "buy the ask, sell the bid", "S1": "one snapshot of delay on each leg"},
        "bootstrap": {"resamples": BOOTSTRAP_RESAMPLES, "seed": BOOTSTRAP_SEED},
        "fire": {
            "threshold": threshold,
            "start_min": float(config.get("opening_drive_first_entry_min", DRIVE_START_MIN)),
            "end_min": float(config.get("opening_drive_end_min", 28.0)),
            "max_fires": int(config.get("opening_drive_max_fires_per_day", 1) or 1),
            "refire_gap_min": float(config.get("drive_refire_min_gap_min", 120.0)),
            "refire_move_change": od._refire_change(config),
        },
        "wait_pullback": {
            "pullback_fraction": WAIT_PULLBACK_FRACTION,
            "deadline_et": WAIT_DEADLINE_ET.strftime("%H:%M"),
            "bars": "finalised one-minute bars of the recorded Webull bars book; a hole is "
                    "no signal",
            "extension": "the most extended bar close so far, from the open",
            "resume": "a bar that closes beyond its own open in the drive's direction, after "
                      "the bar that made the pullback",
            "signal": "the instant the last bar read was held final, never before the signal "
                      "bar closed; a bar first held after the deadline is no signal",
            "fill": "the first snapshot received at or after the signal, never the snapshot "
                    "the contract was chosen on",
        },
        "near_money": {"delta_min": NEAR_MONEY_DELTA_MIN, "delta_max": NEAR_MONEY_DELTA_MAX,
                       "dte_min": NEAR_MONEY_DTE_MIN, "dte_max": NEAR_MONEY_DTE_MAX},
        "late_skip": {"move": LATE_SKIP_MOVE},
    }


def timing_registry_hash(config: Mapping[str, Any]) -> str:
    """A short digest of :func:`timing_protocol`. Timing output with another hash is not pooled."""
    blob = json.dumps(timing_protocol(config), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


# ------------------------------------------------- the bars the pullback is read from
@dataclass(frozen=True, slots=True)
class Bar1m:
    """One FINALISED one-minute Webull bar, stamped at the start of its minute."""

    ts: dt.datetime
    open: float
    close: float
    first_seen: dt.datetime | None
    final_at: dt.datetime
    """The first cycle at which this version was served as final. Only a bar with one is a bar.

    On a session recorded live it is seconds after the bar closes (a median of about 30 s, and
    up to about two minutes on a bad cycle); on a session whose bars were written after the fact
    it is days later. It is the
    instant the recorder's own cycle, the same cycle the live drive reads its bars on, could
    first hold the close, so a signal is never placed before it."""

    @property
    def closes_at(self) -> dt.datetime:
        """The instant the bar is complete: a bar still forming is not a bar."""
        return self.ts + dt.timedelta(seconds=60)

    @property
    def known_at(self) -> dt.datetime:
        """The instant a reader could hold this bar's final close: never before it closed."""
        return max(self.closes_at, self.final_at)


@dataclass(frozen=True, slots=True)
class BarsReading:
    bars: tuple[Bar1m, ...]
    held_only: int
    """Stamps whose only versions were never served as final. A held version is never used."""

    foreign: int
    """Records of another symbol, interval or source. Counted and refused, never blended."""

    revised: int
    """Stamps with more than one finalised version that disagree on the close."""

    bad_stamp: int
    """Records with a naive or unparseable stamp: an error, never a guess of UTC."""


def _stamp(value: object) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return None if parsed.tzinfo is None else parsed.astimezone(ET)


def minute_bars_from_book(records: Iterable[Mapping[str, Any]], day: dt.date) -> BarsReading:
    """The session's finalised one-minute bars, from the recorded Webull bars book's lines.

    Only a ``version`` line with a matching ``final`` line (same bar stamp, same content hash)
    is a bar: a version that was only ever held is not a bar anyone had. Where one stamp has
    several finalised versions the earliest-finalised is used, as
    :func:`official_open_from_bars` does, and the disagreement is counted.
    """
    session = session_for(day)
    if session is None:
        return BarsReading((), 0, 0, 0, 0)
    finals: dict[tuple[str, str], dt.datetime] = {}
    versions: list[tuple[dt.datetime, Mapping[str, Any]]] = []
    foreign = bad = 0
    for r in records:
        kind = r.get("kind")
        if kind not in ("version", "final"):
            continue
        if r.get("symbol") != BARS_SYMBOL or r.get("interval") != BARS_INTERVAL \
                or r.get("source") != BARS_SOURCE:
            foreign += 1
            continue
        stamp = _stamp(r.get("bar_ts"))
        if stamp is None:
            bad += 1
            continue
        if not (session.open <= stamp < session.close):
            continue
        if kind == "final":
            final_at = _stamp(r.get("final_at"))
            if final_at is None or not r.get("content_hash"):
                bad += 1
                continue
            k = (stamp.isoformat(), str(r["content_hash"]))
            if k not in finals or final_at < finals[k]:
                finals[k] = final_at
        else:
            versions.append((stamp, r))
    per_stamp: dict[dt.datetime, list[Bar1m]] = {}
    held: set[dt.datetime] = set()
    for stamp, r in versions:
        o, c = _num(r.get("o")), _num(r.get("c"))
        if o is None or c is None or o <= 0 or c <= 0:
            continue
        final_at = finals.get((stamp.isoformat(), str(r.get("content_hash"))))
        if final_at is None:
            held.add(stamp)
            continue
        per_stamp.setdefault(stamp, []).append(
            Bar1m(stamp, o, c, _stamp(r.get("first_seen")), final_at))
    revised = 0
    chosen: list[Bar1m] = []
    for vs in per_stamp.values():
        vs.sort(key=lambda b: b.final_at)
        if len({b.close for b in vs}) > 1:
            revised += 1
        chosen.append(vs[0])
    chosen.sort(key=lambda b: b.ts)
    return BarsReading(tuple(chosen), len(held - set(per_stamp)), foreign, revised, bad)


# ----------------------------------------------------------- the snapshot after
def snapshot_after(timeline: Timeline, at: dt.datetime, *, not_key: str | None = None,
                   max_gap_s: float = MAX_GAP_S) -> tuple[SnapMeta | None, str | None]:
    """The first snapshot received at or after ``at`` and within ``max_gap_s`` of it.

    ``not_key`` is the snapshot a decision was read from: it is never the fill, even when it
    was received at exactly ``at``. A signal fires on a bar's close and fills on the next
    snapshot. A signal with no snapshot inside the window is missed, never filled from a
    later one.
    """
    _aware(at, "at")
    snaps = timeline.snaps
    i = bisect.bisect_left(snaps, at, key=lambda s: s.ingest_ts)
    while i < len(snaps) and snaps[i].key == not_key:
        i += 1
    if i >= len(snaps):
        return None, "no snapshot was received after the signal"
    lag = (snaps[i].ingest_ts - at).total_seconds()
    if lag > max_gap_s:
        return None, (f"the first snapshot after the signal arrived {lag:.0f} s later, over the "
                      f"{max_gap_s:.0f} s limit (a recording gap is missed, never filled)")
    return snaps[i], None


# ------------------------------------------------------------ WAIT_PULLBACK
@dataclass(frozen=True, slots=True)
class WaitSignal:
    """What WAIT_PULLBACK saw after one fire: a signal and its fill, or why none."""

    ok: bool
    code: str
    reason: str
    deadline: dt.datetime | None = None
    armed_bar: Bar1m | None = None
    """The bar whose close first gave back a third of the extension."""

    signal_bar: Bar1m | None = None
    """The later bar that closed back in the drive's direction."""

    signal_at: dt.datetime | None = None
    """When the signal existed: the instant the last bar it read (the open's bar through the
    signal bar) was held final, and never before the signal bar closed."""

    extreme: float | None = None
    """The most extended close in the drive's direction known when the pullback was armed."""

    reach: float | None = None
    decision: SnapMeta | None = None
    """The snapshot held at the signal: the contract is chosen on it."""

    fill: SnapMeta | None = None
    """The first snapshot received at or after the signal: the contract is bought on it."""


def _no_signal(code: str, reason: str, *, deadline: dt.datetime | None = None,
               armed: Bar1m | None = None) -> WaitSignal:
    return WaitSignal(ok=False, code=code, reason=reason, deadline=deadline, armed_bar=armed)


def wait_signal(fire: Fire, bars: Sequence[Bar1m], timeline: Timeline) -> WaitSignal:
    """When, if at all, WAIT_PULLBACK would have bought after ``fire``. Pure; reads no chain.

    From the session open, bar by bar, with the running extension (the most extended CLOSE in
    the drive's direction so far, never the session's eventual extreme). On a bar the live
    system came to hold after the fire: the move is *armed* when a close has given back at
    least :data:`WAIT_PULLBACK_FRACTION` of the extension known before that bar; the first
    LATER bar that closes beyond its own open in the drive's direction is the signal. The
    signal exists when the last bar it read was held final (a bar still forming is not a
    bar), the contract is chosen on the snapshot held then, and the fill is the first snapshot
    received after, inside the deadline: a signal on a close fills on the next snapshot, never
    the same one. A minute with no finalised bar is a hole in the tape the extension was read
    from: no signal (unknown, never a flat minute). A bar the recorder only held after the
    deadline (a session whose bars were written after the fact) is a bar the live system did
    not have: no signal, and said so, never read as a move that did not pull back.
    """
    session = session_for(fire.market_date)
    if session is None:
        return _no_signal("not_a_session", f"{fire.market_date} is not a trading session")
    deadline = dt.datetime.combine(fire.market_date, WAIT_DEADLINE_ET, tzinfo=ET)
    if fire.at >= deadline:
        return _no_signal("after_deadline", f"the fire came at or after the "
                          f"{WAIT_DEADLINE_ET:%H:%M} ET deadline", deadline=deadline)
    by_ts = {b.ts: b for b in bars}
    up = fire.direction == "up"
    open_px = fire.official_open
    extreme: float | None = None
    armed: Bar1m | None = None
    armed_extreme = armed_reach = None
    signal: Bar1m | None = None
    held_by: dt.datetime | None = None
    t = session.open.astimezone(ET)
    one_minute = dt.timedelta(minutes=1)
    while t + one_minute < deadline:          # a bar that closes at the deadline is too late
        bar = by_ts.get(t)
        if bar is None:
            return _no_signal("bars_missing", f"no finalised one-minute bar at {t:%H:%M} ET: a "
                              "hole in the tape the extension is read from is not a flat minute",
                              deadline=deadline, armed=armed)
        held_by = bar.known_at if held_by is None else max(held_by, bar.known_at)
        if held_by >= deadline:
            return _no_signal("bars_not_held_in_time",
                              f"the {t:%H:%M} ET bar was first held final at "
                              f"{held_by.astimezone(ET):%Y-%m-%d %H:%M} ET, at or after the "
                              f"{WAIT_DEADLINE_ET:%H:%M} deadline: the live system did not have "
                              "it (a session whose bars were written after the fact)",
                              deadline=deadline, armed=armed)
        if bar.known_at > fire.at and extreme is not None:
            reach = (extreme - open_px) if up else (open_px - extreme)
            if reach > _PRICE_EPS:
                if armed is None:
                    given = (extreme - bar.close) if up else (bar.close - extreme)
                    if given + _PRICE_EPS >= WAIT_PULLBACK_FRACTION * reach:
                        armed, armed_extreme, armed_reach = bar, extreme, reach
                else:
                    resumed = bar.close > bar.open if up else bar.close < bar.open
                    if resumed:
                        signal = bar
                        break
        extreme = bar.close if extreme is None else (
            max(extreme, bar.close) if up else min(extreme, bar.close))
        t += one_minute
    if signal is None:
        if armed is None:
            return _no_signal("no_pullback", "the move never gave back a third of its extension "
                              f"before {WAIT_DEADLINE_ET:%H:%M} ET", deadline=deadline)
        return _no_signal("no_resume", "the move pulled back but no bar closed back in the "
                          f"drive's direction before {WAIT_DEADLINE_ET:%H:%M} ET",
                          deadline=deadline, armed=armed)
    assert held_by is not None
    signal_at = held_by
    decision, why = timeline.held(signal_at)
    if decision is None:
        return _no_signal("no_snapshot_at_signal", why or "no snapshot held at the signal",
                          deadline=deadline, armed=armed)
    fill, why = snapshot_after(timeline, signal_at, not_key=decision.key)
    if fill is None:
        return _no_signal("missed_fill", why or "no fill snapshot", deadline=deadline,
                          armed=armed)
    if fill.ingest_ts >= deadline:
        return _no_signal("after_deadline", f"the first snapshot after the signal came at or "
                          f"after the {WAIT_DEADLINE_ET:%H:%M} ET deadline: gave up, no fill",
                          deadline=deadline, armed=armed)
    return WaitSignal(ok=True, code="signal", reason="signalled", deadline=deadline,
                      armed_bar=armed, signal_bar=signal, signal_at=signal_at,
                      extreme=armed_extreme, reach=armed_reach, decision=decision, fill=fill)


# --------------------------------------------------------------- decisions
@dataclass(frozen=True, slots=True)
class TimingDecision:
    """What one timing arm did at one fire: a priceable decision, or why it did not buy."""

    arm: str
    decision: ArmDecision
    code: str | None
    """Why nothing was bought (``None`` when something was): a short stable word."""

    detail: Mapping[str, Any] = dataclasses.field(default_factory=dict, compare=False)
    skipped: bool = False
    """A refusal arm that declined a fire the baseline took. Distinct from "could not trade":
    a skip is a decision (P&L exactly zero), a missing quote is unknown (never zero)."""


def _no_buy(arm: str, fire: Fire, nominal: dt.datetime, why: str, *,
            snapshot_key: str | None = None) -> ArmDecision:
    return ArmDecision(arm=arm, fire_key=fire.key, nominal_at=nominal, snapshot_key=snapshot_key,
                       traded=False, reason=why, persistence_move=None, right=fire.right,
                       symbol=None)


def _decide_at_fire(arm: Arm, fire: Fire, timeline: Timeline,
                    chain_at: Callable[[SnapMeta], ca.ChainView | None],
                    config: Mapping[str, Any]) -> tuple[ArmDecision, str | None]:
    """:func:`decide_arm` for a no-delay arm, and a structural reason code if it bought nothing."""
    chain_missing = False

    def spy(snap: SnapMeta) -> ca.ChainView | None:
        nonlocal chain_missing
        chain = chain_at(snap)
        chain_missing = chain is None
        return chain

    d = decide_arm(fire, arm, timeline, spy, config)
    if d.traded:
        return d, None
    if d.snapshot_key is None:
        return d, REASON_NO_SNAPSHOT
    return d, REASON_NO_CHAIN if chain_missing else REASON_NO_CONTRACT


def decide_control(fire: Fire, timeline: Timeline,
                   chain_at: Callable[[SnapMeta], ca.ChainView | None],
                   config: Mapping[str, Any]) -> TimingDecision:
    """The baseline: the drive's own contract at the fire snapshot (the W0 rule, called)."""
    arm = next(a for a in ARMS if a.name == CONTROL_ARM)
    d, code = _decide_at_fire(arm, fire, timeline, chain_at, config)
    return TimingDecision(CONTROL_ARM, d, code, {"right": fire.right})


def decide_fade(fire: Fire, timeline: Timeline,
                chain_at: Callable[[SnapMeta], ca.ChainView | None],
                config: Mapping[str, Any]) -> TimingDecision:
    """Buy the OPPOSITE side at the drive's reading, by the drive's own contract rule.

    The fire is mirrored (direction flipped) and handed to the same function the control
    uses, so the contract rule, the budget, the book gate and the cost model are the drive's,
    on the other side. It is the *rule* that is mirrored, not the control's strike.
    """
    mirrored = dataclasses.replace(fire, direction="down" if fire.direction == "up" else "up")
    arm = Arm(FADE, 0, False, False, ROLE_CANDIDATE)
    d, code = _decide_at_fire(arm, mirrored, timeline, chain_at, config)
    return TimingDecision(FADE, d, code, {"drive_right": fire.right, "fade_right": mirrored.right})


def pick_near_money(chain: ca.ChainView, *, right: str, asof: dt.date,
                    config: Mapping[str, Any]) -> tuple[ca.Leg | None, dict[str, Any]]:
    """The drive's own picker, restricted to |delta| 0.40-0.50 and 2-7 DTE. Hard limits first.

    The expiry window is applied by removing every other contract from the chain **before**
    the picker ranks anything, and the delta band and the tenor cap are the picker's own
    configuration keys, so liquidity, premium, the spread, the decay ceiling, the stale-book
    refusal and the per-contract budget are exactly the drive's, all applied before the
    picker ranks: "rank only what you can buy". The diagnostics (how many contracts were in
    the band, how many of those the budget could buy, the cheapest ask) say *why* an arm that
    bought nothing could not: at a $191 contract budget an at-the-money TSLA option is
    usually out of reach, and the report must say so rather than look like an arm that
    chose not to trade.
    """
    budget = ca.effective_budget(config, ca.CONTROL_BUDGET_USD)
    in_dte = tuple(leg for leg in chain.legs
                   if NEAR_MONEY_DTE_MIN <= (leg.expiry - asof).days <= NEAR_MONEY_DTE_MAX)
    band = [leg for leg in in_dte if leg.right == right and leg.abs_delta is not None
            and NEAR_MONEY_DELTA_MIN <= leg.abs_delta <= NEAR_MONEY_DELTA_MAX]
    asks = [leg.ask for leg in band if leg.ask is not None and leg.ask > 0]
    diag: dict[str, Any] = {
        "in_band": len(band),
        "in_band_within_budget": sum(1 for a in asks if a * 100.0 <= budget),
        "cheapest_in_band_ask": min(asks) if asks else None,
        "budget_usd": budget,
    }
    if not in_dte:
        return None, diag
    cfg = dict(config)
    cfg["single_leg_delta_min"] = NEAR_MONEY_DELTA_MIN
    cfg["single_leg_delta_max"] = NEAR_MONEY_DELTA_MAX
    cfg["max_dte"] = NEAR_MONEY_DTE_MAX
    narrowed = dataclasses.replace(chain, legs=in_dte)
    leg = ca.pick_at_budget(narrowed, right=right, asof=asof, budget=ca.CONTROL_BUDGET_USD,
                            config=cfg)
    return leg, diag


def decide_near_money(fire: Fire, timeline: Timeline,
                      chain_at: Callable[[SnapMeta], ca.ChainView | None],
                      config: Mapping[str, Any]) -> TimingDecision:
    """The drive's side at the fire snapshot, on a near-the-money contract."""
    snap, why = timeline.held(fire.at)
    if snap is None:
        return TimingDecision(NEAR_MONEY, _no_buy(NEAR_MONEY, fire, fire.at,
                                                  why or "no snapshot"), REASON_NO_SNAPSHOT)
    chain = chain_at(snap)
    if chain is None:
        return TimingDecision(NEAR_MONEY, _no_buy(NEAR_MONEY, fire, fire.at,
                                                  "the snapshot's chain could not be built",
                                                  snapshot_key=snap.key), REASON_NO_CHAIN)
    leg, diag = pick_near_money(chain, right=fire.right, asof=fire.market_date, config=config)
    if leg is None:
        cheapest = diag["cheapest_in_band_ask"]
        why = (f"no contract at |delta| {NEAR_MONEY_DELTA_MIN:.2f}-{NEAR_MONEY_DELTA_MAX:.2f}, "
               f"{NEAR_MONEY_DTE_MIN}-{NEAR_MONEY_DTE_MAX} DTE passes the drive's gates at the "
               f"${diag['budget_usd']:.0f} contract budget ({diag['in_band']} in the band, "
               f"{diag['in_band_within_budget']} within budget"
               + ("" if cheapest is None else f", cheapest ask ${cheapest:.2f}") + ")")
        return TimingDecision(NEAR_MONEY, _no_buy(NEAR_MONEY, fire, fire.at, why,
                                                  snapshot_key=snap.key), REASON_NO_CONTRACT, diag)
    d = ArmDecision(arm=NEAR_MONEY, fire_key=fire.key, nominal_at=fire.at, snapshot_key=snap.key,
                    traded=True, reason=None, persistence_move=None, right=fire.right,
                    symbol=leg.occ_symbol, leg=leg)
    return TimingDecision(NEAR_MONEY, d, None,
                          {**diag, "delta": leg.delta, "dte": (leg.expiry - fire.market_date).days})


def decide_wait_pullback(fire: Fire, signal: WaitSignal,
                         chain_at: Callable[[SnapMeta], ca.ChainView | None],
                         config: Mapping[str, Any]) -> TimingDecision:
    """The drive's side on the first snapshot after a pullback and a resume.

    The contract is chosen by the drive's rule on the snapshot held at the signal and bought
    at the ask the same contract was recorded at on the fill snapshot (the next one): the
    signal fires on a bar's close and the fill is on the next. A contract the fill snapshot
    does not quote is not bought and is never read from a neighbour.
    """
    nominal = signal.fill.ingest_ts if signal.fill is not None else fire.at
    detail: dict[str, Any] = {"signal_code": signal.code}
    if not signal.ok or signal.decision is None or signal.fill is None:
        return TimingDecision(WAIT_PULLBACK, _no_buy(WAIT_PULLBACK, fire, nominal, signal.reason),
                              signal.code, detail)
    detail.update({
        "armed_bar": _iso(signal.armed_bar.ts) if signal.armed_bar else None,
        "signal_bar": _iso(signal.signal_bar.ts) if signal.signal_bar else None,
        "signal_at": _iso(signal.signal_at), "extreme": signal.extreme, "reach": signal.reach,
        "decision_snapshot": signal.decision.key, "fill_snapshot": signal.fill.key,
        "deadline": _iso(signal.deadline),
        "signal_bar_closes_at": _iso(signal.signal_bar.closes_at) if signal.signal_bar else None,
        "signal_bar_final_at": _iso(signal.signal_bar.final_at) if signal.signal_bar else None})
    chain = chain_at(signal.decision)
    if chain is None:
        return TimingDecision(WAIT_PULLBACK, _no_buy(
            WAIT_PULLBACK, fire, nominal, "the signal snapshot's chain could not be built",
            snapshot_key=signal.decision.key), REASON_NO_CHAIN, detail)
    pick = ca.pick_at_budget(chain, right=fire.right, asof=fire.market_date,
                             budget=ca.CONTROL_BUDGET_USD, config=config)
    if pick is None:
        return TimingDecision(WAIT_PULLBACK, _no_buy(
            WAIT_PULLBACK, fire, nominal, "no contract passes the drive's filters at the "
            "control budget on the signal snapshot", snapshot_key=signal.decision.key),
            REASON_NO_CONTRACT, detail)
    fill_chain = chain_at(signal.fill)
    fill_leg = None if fill_chain is None else fill_chain.get(pick.occ_symbol)
    if fill_leg is None:
        return TimingDecision(WAIT_PULLBACK, _no_buy(
            WAIT_PULLBACK, fire, nominal, f"{pick.occ_symbol} was not quoted on the fill "
            "snapshot (never read from a neighbour)", snapshot_key=signal.fill.key),
            "not_quoted_at_fill", detail)
    d = ArmDecision(arm=WAIT_PULLBACK, fire_key=fire.key, nominal_at=nominal,
                    snapshot_key=signal.fill.key, traded=True, reason=None,
                    persistence_move=None, right=fire.right, symbol=pick.occ_symbol,
                    leg=fill_leg)
    return TimingDecision(WAIT_PULLBACK, d, None, detail)


def decide_late_skip(fire: Fire, control: TimingDecision) -> TimingDecision:
    """The drive's own trade, refused when the move off the open at the reading is 1.5%+.

    At or over the threshold the arm *declines* (a decision: its P&L is exactly zero and the
    baseline's trade is what it avoided). Under it the arm takes the baseline's trade
    unchanged, so there is nothing to learn from that fire and none is graded.
    """
    detail = {"fire_move": fire.move, "threshold": LATE_SKIP_MOVE}
    if abs(fire.move) + _MOVE_EPS >= LATE_SKIP_MOVE:
        why = (f"skipped: the move off the open at the reading was {fire.move:+.2%}, at least "
               f"{LATE_SKIP_MOVE:.2%}")
        d = _no_buy(LATE_SKIP, fire, fire.at, why, snapshot_key=control.decision.snapshot_key)
        return TimingDecision(LATE_SKIP, d, REASON_SKIPPED, detail, skipped=True)
    return TimingDecision(LATE_SKIP, dataclasses.replace(control.decision, arm=LATE_SKIP),
                          control.code, detail)


def decide_timing(fire: Fire, *, timeline: Timeline,
                  chain_at: Callable[[SnapMeta], ca.ChainView | None],
                  config: Mapping[str, Any], signal: WaitSignal) -> dict[str, TimingDecision]:
    """Every timing arm's decision for one fire, the baseline first."""
    control = decide_control(fire, timeline, chain_at, config)
    return {
        CONTROL_ARM: control,
        FADE: decide_fade(fire, timeline, chain_at, config),
        WAIT_PULLBACK: decide_wait_pullback(fire, signal, chain_at, config),
        NEAR_MONEY: decide_near_money(fire, timeline, chain_at, config),
        LATE_SKIP: decide_late_skip(fire, control),
    }


def timing_snapshot_keys(fire: Fire, timeline: Timeline, signal: WaitSignal) -> set[str]:
    """The snapshots whose chains the timing decisions of one fire read."""
    keys: set[str] = set()
    snap, _why = timeline.held(fire.at)
    if snap is not None:
        keys.add(snap.key)
    if signal.ok and signal.decision is not None and signal.fill is not None:
        keys.update((signal.decision.key, signal.fill.key))
    return keys


# ---------------------------------------------------------------- records
def _skipped_price() -> dict[str, Any]:
    return _price_dict(_unpriced("skipped by the arm: no position was opened"))


def timing_records(fire: Fire, decisions: Mapping[str, TimingDecision],
                   pricing: Mapping[str, ArmPricing | None], *,
                   open_source: str) -> list[dict[str, Any]]:
    """One record per timing arm and hold for one fire. The key is deterministic.

    ``(market_date, fire_ts, arm, hold)``, in this section's own list: a rerun replaces a
    record and never adds a second, and no key can equal a DRIVE-WAIT record's (the control
    here is its own row, not a reference to that section's).
    """
    out: list[dict[str, Any]] = []
    for arm in TIMING_ARMS:
        td = decisions.get(arm.name)
        if td is None:
            continue
        ap = pricing.get(arm.name)
        for hold in TIMING_HOLDS_MIN:
            s0 = s1 = _skipped_price()
            if ap is not None:
                s0, s1 = _price_dict(ap.s0[hold]), _price_dict(ap.s1[hold])
            d = td.decision
            out.append(_clean({
                "key": f"{fire.key}|{arm.name}|{hold}", "schema": TIMING_SCHEMA_VERSION,
                "market_date": fire.market_date.isoformat(), "fire_ts": _iso(fire.at),
                "arm": arm.name, "role": arm.role, "hold_min": hold,
                "direction": fire.direction, "fire_move": fire.move,
                "official_open": fire.official_open, "open_source": open_source,
                "venue": VENUE, "source": SOURCE, "price_basis": PRICE_BASIS,
                "decided_at": _iso(d.nominal_at), "decision_snapshot": d.snapshot_key,
                "traded": d.traded, "skipped": td.skipped, "reason": d.reason,
                "reason_code": td.code, "symbol": d.symbol, "right": d.right,
                "detail": dict(td.detail), "s0": s0, "s1": s1}))
    return out


# --------------------------------------------------------------- the pairing
def skip_cell(records: Iterable[Mapping[str, Any]], arm: str, hold_min: int,
              pricing: str = "S1") -> PairedCell:
    """A refusal arm less the baseline, over the fires the arm DECLINED and no others.

    On a fire the arm took, it did exactly what the baseline did, so the pair would be zero
    by construction and would only count windows the rule never touched. On a fire it
    declined the arm's P&L is exactly zero (no position), so the pair is the avoided trade's
    loss: ``0 - baseline``. **A baseline that is unpriced is not a zero**: it has no pair and
    is counted, never read as "avoided nothing".
    """
    if pricing not in PRICING:
        raise ValueError(f"pricing must be one of {PRICING}, not {pricing!r}")
    key = pricing.lower()
    pool = [r for r in records if r.get("hold_min") == hold_min]
    controls = {r["fire_ts"]: r for r in pool if r.get("arm") == CONTROL_ARM
                and r.get("market_date") is not None and _is_ours(r)}
    excluded = {"control_no_trade": 0, "not_skipped": 0, "unpriced": 0,
                "cut_by_flatten": 0, "stale_quote": 0, FOREIGN_KEY: 0}
    rows: list[PairRow] = []
    seen = 0
    for r in pool:
        if r.get("arm") != arm:
            continue
        seen += 1
        if not _is_ours(r):
            excluded[FOREIGN_KEY] += 1
            continue
        c = controls.get(r["fire_ts"])
        if c is None or not c.get("traded"):
            excluded["control_no_trade"] += 1
            continue
        if not r.get("skipped"):
            excluded["not_skipped"] += 1
            continue
        b = c.get(key) or {}
        if not (b.get("priced") and b.get("pnl_usd") is not None):
            excluded["unpriced"] += 1
            continue
        if b.get("cut_by_flatten"):
            excluded["cut_by_flatten"] += 1
            continue
        if not b.get("fresh"):
            excluded["stale_quote"] += 1
            continue
        start, end = _parse(r["fire_ts"]), _parse(b.get("exit_at"))
        if start is None or end is None:
            excluded["unpriced"] += 1
            continue
        rows.append(PairRow(r["market_date"], r["fire_ts"], 0.0 - b["pnl_usd"], b["pnl_usd"],
                            0.0, start, end))
    return PairedCell(arm, hold_min, pricing, tuple(rows), excluded, seen)


def timing_cell(records: Iterable[Mapping[str, Any]], arm: str, hold_min: int,
                pricing: str = "S1") -> PairedCell:
    """The paired cell of one timing arm: the refusal arm's own pairing, else the standard one."""
    records = list(records)
    if arm == LATE_SKIP:
        return skip_cell(records, arm, hold_min, pricing)
    return paired_cell(records, arm, hold_min, pricing)


# -------------------------------------------------------- real trades (ledger)
@dataclass(frozen=True, slots=True)
class RealDriveTrade:
    """One real, recorded-tier Webull opening-drive round trip, from the ledger."""

    market_date: dt.date
    opened_at: dt.datetime
    closed_at: dt.datetime
    symbol: str
    direction: str | None
    move: float | None
    """The move off the open at the drive's own reading, as the caller read it from the entry
    decision's record. ``None`` when that record carries none: unknown is neither skipped nor
    kept. This module reads no ledger; the caller does, and hands the trips in."""

    net_usd: float
    """The ledger's own arithmetic: exit less entry, less both fees, times the quantity."""


def late_skip_real(trades: Iterable[RealDriveTrade], *, threshold: float = LATE_SKIP_MOVE,
                   floor_windows: int | None = None,
                   floor_sessions: int | None = None) -> dict[str, Any]:
    """Which REAL trades LATE_SKIP would have avoided, and what each made.

    The pairs are the real round trips the rule would have declined: ``0 - net`` each, over
    the repository's own independence sweep and floors. A trade with no recorded reading is
    counted apart and never judged. Below the floors the mean and interval are withheld; the
    trades themselves are listed (a description, with their real P&L).
    """
    listed: list[dict[str, Any]] = []
    rows: list[PairRow] = []
    no_reading = kept = 0
    total = 0
    for t in sorted(trades, key=lambda x: x.opened_at):
        total += 1
        if t.move is None:
            no_reading += 1
            continue
        skip = abs(t.move) + _MOVE_EPS >= threshold
        kept += 0 if skip else 1
        if skip:
            listed.append({"market_date": t.market_date.isoformat(),
                           "opened_at": _iso(t.opened_at), "symbol": t.symbol,
                           "direction": t.direction, "move": t.move, "net_usd": t.net_usd})
            rows.append(PairRow(t.market_date.isoformat(), _iso(t.opened_at) or "",
                                0.0 - t.net_usd, t.net_usd, 0.0, t.opened_at, t.closed_at))
    cell = PairedCell(LATE_SKIP, 0, "REAL", tuple(rows),
                      {"not_skipped": kept, "no_reading": no_reading}, total)
    stats = summarise_cell(cell, floor_windows=floor_windows, floor_sessions=floor_sessions)
    stats["label"] = f"{LATE_SKIP} on real trades (ledger, recorded tier): declined less taken"
    stats["label_shadow"] = ("REAL: the ledger's own fills and fees, one contract each; a "
                             "different exit ladder from the replayed holds")
    return _clean({"threshold": threshold, "trades": total, "with_reading": total - no_reading,
                   "no_reading": no_reading, "would_skip": len(rows), "would_keep": kept,
                   "skipped_trades": listed, "cell": stats})


# ------------------------------------------------------------- the summary
def _arm_activity(records: Sequence[Mapping[str, Any]], arm: str) -> dict[str, Any]:
    """What an arm did at the fires, from the primary hold's records: bought, or why not."""
    mine = [r for r in records if r.get("arm") == arm
            and r.get("hold_min") == TIMING_PRIMARY_HOLD_MIN and _is_ours(r)]
    reasons: dict[str, int] = {}
    for r in mine:
        if not r.get("traded"):
            code = str(r.get("reason_code") or "unspecified")
            reasons[code] = reasons.get(code, 0) + 1
    out: dict[str, Any] = {"fires": len(mine), "bought": sum(1 for r in mine if r.get("traded")),
                           "not_bought": dict(sorted(reasons.items()))}
    if arm == NEAR_MONEY:
        details = [r.get("detail") or {} for r in mine]
        seen = [d for d in details if d.get("in_band") is not None]
        asks = [d["cheapest_in_band_ask"] for d in seen
                if d.get("cheapest_in_band_ask") is not None]
        out["band"] = {
            "fires_read": len(seen),
            "fires_with_a_contract_in_band": sum(1 for d in seen if d["in_band"] > 0),
            "fires_with_one_within_budget": sum(1 for d in seen if d["in_band_within_budget"] > 0),
            "cheapest_ask_seen": min(asks) if asks else None,
            "budget_usd": next((d["budget_usd"] for d in seen), None)}
    return out


def build_timing_summary(records: Sequence[Mapping[str, Any]], *,
                         real_trades: Sequence[RealDriveTrade],
                         calibration: Mapping[str, Any],
                         sessions: Mapping[str, Mapping[str, Any]],
                         fires: Sequence[Mapping[str, Any]],
                         floor_windows: int | None = None,
                         floor_sessions: int | None = None) -> dict[str, Any]:
    """Everything the timing report prints, from the timing records on file. Pure.

    The verdict of each arm is :func:`verdict` called on that arm's primary cell, so the
    floors, the S0 and S1 agreement, the bootstrap bound, the halves, the calibration
    withhold and the non-bars-open withhold are the DRIVE-WAIT shadow's own rules.
    """
    used_dates = {r["market_date"] for r in records}
    non_bars = sum(1 for d in used_dates if (sessions.get(d) or {}).get("open_source")
                   not in (None, OPEN_FROM_BARS))
    computed = [d for d, s in sessions.items() if s.get("status") == STATUS_COMPUTED]
    arms: dict[str, Any] = {}
    for arm in TIMING_ARMS:
        if arm.role == ROLE_CONTROL:
            continue
        cells: dict[str, Any] = {}
        for hold in TIMING_HOLDS_MIN:
            for pricing in PRICING:
                cells[f"{hold}|{pricing}"] = summarise_cell(
                    timing_cell(records, arm.name, hold, pricing),
                    floor_windows=floor_windows, floor_sessions=floor_sessions)
        primary = {p: cells[f"{TIMING_PRIMARY_HOLD_MIN}|{p}"] for p in PRICING}
        status, reason = verdict({"primary": primary, "calibration": dict(calibration),
                                  "non_bars_open_sessions": non_bars})
        arms[arm.name] = {"role": arm.role, "rule": arm.rule,
                          "activity": _arm_activity(records, arm.name),
                          "cells": cells, "primary": primary,
                          "verdict": {"status": status, "reason": reason}}
    statuses = {name: a["verdict"]["status"] for name, a in arms.items()}
    if all(s == "INSUFFICIENT" for s in statuses.values()):
        windows = ", ".join(f"{n} {a['primary']['S1']['windows']}" for n, a in arms.items())
        overall = ("INSUFFICIENT", f"independent windows at the primary hold (floor "
                                   f"{floor_windows or FLOOR_WINDOWS}): {windows}")
    else:
        overall = ("per arm", "; ".join(f"{n}: {s}" for n, s in statuses.items()))
    return _clean({
        "schema": TIMING_SCHEMA_VERSION, "venue": VENUE, "source": SOURCE,
        "price_basis": PRICE_BASIS, "sessions_computed": len(computed),
        "sessions_excluded": {d: s.get("status") for d, s in sorted(sessions.items())
                              if s.get("status") != STATUS_COMPUTED},
        "fires": len(fires), "primary_hold_min": TIMING_PRIMARY_HOLD_MIN,
        "trial_cells": TIMING_TRIAL_CELLS, "non_bars_open_sessions": non_bars,
        "arms": arms,
        "late_skip_real": late_skip_real(real_trades, floor_windows=floor_windows,
                                         floor_sessions=floor_sessions),
        "promotion_rule": TIMING_PROMOTION_RULE, "promotion_applied": False,
        "verdict": {"status": overall[0], "reason": overall[1]}})
