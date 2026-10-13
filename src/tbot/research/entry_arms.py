"""Entry arms: would WAITING after the drive fires, and then buying, have paid? (DRIVE-WAIT shadow)

**Pure functions, no I/O, no order.** This module is the whole of the question
``docs/audit/research/next-paper-strategies.md`` sections 4.3, 5.2 and 5.3 ask,
and it asks it of the bot's own recorded Webull option book and nothing else.
When the opening drive fires (a move of 0.30% from the official open), the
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
:class:`tbot.compute.opening_drive.OpeningDriveLog` used in memory; the contract
is :func:`tbot.compute.opening_drive.select_contract`, reached through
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
held in the drive's window whose own real-time print is 0.30% from the official
open, then the drive's re-fire rule. The live drive records a fire only after an
order fills, so on a minute where it found no contract it would try again a
minute later; this replay consumes the fire anyway. The volatility surface's
RICH-expiry skip, the repriced limit, the later risk-engine gates and the exit
ladder's target, stop and trail are not replayed (a fixed hold instead). A
shadow result is about timing and hold, not about what the live ladder would have
done. Fires use the snapshot's real-time ``underlying_last``, which is fresher
than the one-minute bars the live drive reads, so the fire clock is a best case;
the S1 pricing (one snapshot of delay on each leg) is the check on that.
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

from tbot.compute import opening_drive as od
from tbot.compute.opening_drive import _MOVE_EPS, OpeningDriveLog
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.learning.money_confidence import probability_positive
from tbot.market_calendar import ET, session_for
from tbot.research import cost_alternatives as ca
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.risk.exits import ExitRules

__all__ = [
    "ARMS",
    "CALIBRATION_BAND_USD",
    "CALIBRATION_SINCE",
    "CELLS",
    "CONTINUITY_FLOOR",
    "CONTROL_ARM",
    "FLOOR_SESSIONS",
    "FLOOR_WINDOWS",
    "HOLDS_MIN",
    "HORIZONS_MIN",
    "MAX_GAP_S",
    "OPEN_FROM_BARS",
    "OPEN_FROM_FILE",
    "PRIMARY",
    "PROMOTION_RULE",
    "RICH_SURFACE_FILTER",
    "SCHEMA_VERSION",
    "SELECTION_CONFIG_KEYS",
    "Arm",
    "ArmDecision",
    "ArmPrice",
    "ArmPricing",
    "CalibrationPair",
    "Cell",
    "Continuity",
    "Fire",
    "OpenReading",
    "PairedCell",
    "Persistence",
    "SnapMeta",
    "Timeline",
    "arm_records",
    "atm_iv",
    "build_summary",
    "calibration_check",
    "control_table",
    "decide_arm",
    "detect_fires",
    "fire_record",
    "mechanism_lines",
    "mechanism_summary",
    "official_open_from_bars",
    "paired_cell",
    "path_after",
    "persistence_ok",
    "price_arm",
    "price_decision",
    "promotion_check",
    "protocol",
    "registry_hash",
    "selection_rule",
    "session_bootstrap",
    "session_continuity",
    "summarise_cell",
    "verdict",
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
    "capital", "max_position_fraction", "max_cost_per_contract", od.BUDGET_SHARE_KEY,
    "theta_budget", "max_hold_hours",
    # R6's friction line is a hard constraint of the pick since QUICK-PROFIT-2 (F3): the multiple,
    # the quick-profit tier on/off and its dollars decide which contracts the drive may take.
    "target_friction_multiple", "quick_profit_enabled", "quick_profit_dollars",
)
"""Every configuration key the control's pick reads: the delta band, the tenor cap, the
liquidity gate (``passes_liquidity``), the budget rule (``lab_budget``) and the decay ceiling
(``theta_budget`` over ``max_hold_hours``). A test scans the drive's source for the keys it
reads and fails if one is missing here."""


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
        "max_dte": 45, "max_cost_per_contract": 1e9, od.BUDGET_SHARE_KEY: od.DEFAULT_BUDGET_SHARE,
        "theta_budget": rules.theta_budget, "max_hold_hours": rules.max_hold_hours,
    }
    resolved = {k: _num(config.get(k, defaults.get(k))) for k in SELECTION_CONFIG_KEYS}

    def derived(fn: Callable[[], float]) -> float | None:
        try:
            return _num(fn())
        except (KeyError, TypeError, ValueError):
            return None

    return {
        "config": resolved,
        "constants": {"min_dte": od.MIN_DTE, "session_hours": od.SESSION_HOURS,
                      "assumed_daily_decay": rules.assumed_daily_decay},
        "rich_surface_filter": RICH_SURFACE_FILTER,
        "lab_budget_usd": derived(lambda: od.lab_budget(dict(config))),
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
    threshold = float(config.get("opening_drive_move_threshold", 0.003))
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
            "refire_move_change": float(config.get("drive_refire_min_move_change", threshold)),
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
                 config: Mapping[str, Any], *, day: dt.date) -> list[Fire]:
    """The drive's trigger and its re-fire rule, replayed over one session's snapshots.

    A fire is the first snapshot **held** inside the drive's window whose own
    real-time print is at least the threshold from the official open. Further fires
    only by the drive's own rule, which is :class:`OpeningDriveLog` used in memory:
    under the day's cap, at least the gap since the last fire, and the move changed
    by a full threshold since it. Unknown is not zero: a snapshot with no print is
    skipped, and an absent or non-positive open produces no fire.
    """
    open_px = _num(official_open)
    if open_px is None or open_px <= 0:
        return []
    session = session_for(day)
    if session is None:
        return []
    threshold = float(config.get("opening_drive_move_threshold", 0.0030))
    start = session.open + dt.timedelta(minutes=DRIVE_START_MIN)
    end = session.open + dt.timedelta(minutes=float(config.get("opening_drive_end_min", 28.0)))
    limit = int(config.get("opening_drive_max_fires_per_day", 1) or 1)
    gap = float(config.get("drive_refire_min_gap_min", 120.0))
    change = float(config.get("drive_refire_min_move_change", threshold))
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
        threshold = float(config.get("opening_drive_move_threshold", 0.0030))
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
