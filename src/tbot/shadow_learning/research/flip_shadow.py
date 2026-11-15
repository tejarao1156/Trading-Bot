"""FLIP-A: after TSLA moves 1% from the open, does following it, or buying the other side at the
half give-back, make money in option premium after the real spread and fees? (a watch-only shadow)

**Pure functions, no I/O, no order.** This is the whole of the pre-registered protocol
``docs/audit/DESIGN-flip-a-protocol.md`` (frozen 4 Oct 2026, canonical SHA-256 :data:`PROTOCOL_HASH`)
asks of the bot's own recorded Webull option book and one-minute bars book, and nothing else. Each
session has at most one first leg, so each arm has at most one observation per session and the
session is the independent unit:

* the **first leg** is the first one-minute bar stamped 09:30 to 09:59 whose *close* is at least 1.0%
  from the official open, read from the bars book (never from the opening drive's state, never from
  the ledger). The signal is that bar's close, ``bar_ts + 60 s``;
* **F-FOLLOW** buys the first leg's side (a call after an up leg) at the first snapshot received after
  the signal and sells at the half give-back's fill, or 120 minutes after its own fill, whichever is
  first;
* **F-OPP**, the operator's leg, buys the *opposite* side at the half give-back's fill and sells 60
  minutes after its own fill. The half give-back is the first later bar close that has given back
  half of the most extended close *so far*, within 120 minutes of the first leg and by
  ``min(12:00, close - 81 min)``;
* the contract is the bot's own picker (:func:`tbot.research.cost_alternatives.pick_at_budget`, which
  calls ``select_contract``) on the latest snapshot received by the signal, at the budget and
  settings the protocol pins, with every contract expiring on the session date removed first;
* a trade is bought at the ask and sold at the bid, net of the bot's own fee model. **S1** is the same
  trade one snapshot later on each leg, and the judged figure is ``min(S0, S1)``, so the pessimistic
  price is never kinder than the plain one.

**What this is not.** It does not trade, size, import a broker or the engine, call a model, read the
ledger or reach the network, and **below 30 observations an arm shows its count and nothing else**.
The pass condition is printed and never applied. The tape's prior for both arms is about zero
(F-OPP +7.2 bp gross against a 7.3 bp cost on 2,002 sessions), so a forward pass would be a surprise
to be re-checked, not a confirmation.

**The four things (CLAUDE.md).**

* *Writer and cycle*: ``scripts/replay_flip_shadow.py``, once per trading day after 16:05 ET, written
  by hand today and by the nightly runner when its row lands (a later group's). Its inputs are written
  by the option-book recorder and the Webull bar recorder, each once per 60-second cycle.
* *Reader*: the script's printed report, kept in the nightly digest, and the ``view`` block of the
  file. The dashboard panel (``/api/flip_shadow``) is a later group's, so until it lands this has a
  writer and a file for a reader, which the repository's rule calls not-yet-a-feature; it is stated
  here and not hidden.
* *Across a restart*: nothing is held in memory. The file is keyed and idempotent; a session's
  ``decision`` and ``grades`` blocks are never rewritten, and a recomputation that disagrees is
  appended to ``audit`` and exits 7 instead of replacing anything.
* *Venue*: Webull only. Every row carries ``venue='webull'`` and ``source='webull_chain'``; a snapshot
  of any other source is counted and refused, never blended.

**Point in time, and what that does and does not give.** The replay runs after the close, so it is
not a record written before the outcome existed (``prospective: false`` on every decision). It is
point-in-time by construction instead: a decision reads only bars closed by its signal and the latest
snapshot *received* by it, and a fill is always a later snapshot.
"""

from __future__ import annotations

import bisect
import dataclasses
import datetime as dt
import hashlib
import json
import math
import statistics
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tbot.broker.fees import round_trip_fees
from tbot.compute.timeto import market_date
from tbot.data import events as ev
from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.market_calendar import ET, Session, session_for
from tbot.research import cost_alternatives as ca
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.shadow_learning.research import entry_arms as ea

__all__ = [
    "ARMS",
    "EXIT_INSUFFICIENT",
    "EXIT_WITHHELD",
    "FIRST_REGISTERED_SESSION",
    "LOOKS",
    "PROTOCOL",
    "PROTOCOL_HASH",
    "PROTOCOL_JSON",
    "SCHEMA_VERSION",
    "STRATA",
    "WATCH_ONLY_LABEL",
    "ArmPlan",
    "BarsReading",
    "Continuity",
    "FirstLeg",
    "GiveBack",
    "MinuteBar",
    "SessionPlan",
    "build_summary",
    "build_view",
    "comparable",
    "cutoff_at",
    "decision_snapshot_keys",
    "evaluate_session",
    "exit_code_for",
    "fill_snapshot",
    "find_first_leg",
    "find_give_back",
    "flip_continuity",
    "grade_arm",
    "holm_adjust",
    "merge_record",
    "minute_bars",
    "new_document",
    "pick_leg",
    "plan_session",
    "protocol_hash",
    "stratum_of",
    "trade_fees",
]

SCHEMA_VERSION = 1

# --------------------------------------------------------------- the registration
PROTOCOL_JSON = r"""{
  "id": "FLIP-A",
  "version": 1,
  "registered_on": "2026-10-04",
  "first_registered_session": "2026-10-05",
  "question": "After TSLA moves 1% from the official open in the first 30 minutes, does following the move, or buying the opposite side once half of it has been given back, make money in dollars of premium after the real spread and fees?",
  "symbol": "TSLA",
  "venue": "webull",
  "chain_source": "webull_chain",
  "bars": {"source": "webull", "symbol": "TSLA", "interval": "1m", "stamp": "start of the minute; a bar is closed at bar_ts + 60 s", "official_open": "tbot.research.entry_arms.official_open_from_bars"},
  "first_leg": "the first bar stamped 09:30 to 09:59 whose close c has abs(c / official_open - 1) >= 0.010; signal at that bar's close; direction = sign",
  "give_back": "after the first-leg bar, extreme = the most extended close so far in the first leg's direction; the half give-back is the first bar close with (extreme - c) >= 0.5 * (extreme - official_open) for an up leg (mirror for down), within 120 minutes of the first-leg signal and at or before the cutoff",
  "cutoff": "min(12:00, session.close - 20 min - 61 min) on the session's own clock (11:39 on a 13:00 close)",
  "fill": "first webull_chain snapshot ingested at or after the signal bar's close and within 130 s (S0); the next snapshot within 130 s of that (S1)",
  "contract": {
    "picker": "tbot.research.cost_alternatives.pick_at_budget on the latest snapshot ingested at or before the signal (age <= 130 s)",
    "hard_filter_before_ranking": "expiry strictly after the session date (no zero-day contract, never subject to the 15:30 below-DTE-floor close)",
    "budget_usd": 172.27,
    "picker_config": {
      "single_leg_delta_min": 0.08, "single_leg_delta_max": 0.65, "max_dte": 45, "min_premium": 0.5,
      "max_spread_fraction": 0.05, "min_open_interest": 200, "capital": 1000.0,
      "max_position_fraction": 0.25, "max_cost_per_contract": 250.0,
      "opening_drive_budget_share": 1.0, "theta_budget": 0.2, "max_hold_hours": 2.0
    },
    "quantity": 1
  },
  "rules": {
    "F-FOLLOW": "buy the first leg's side (call for up) at the first-leg fill; sell at the half give-back's fill or at entry + 120 min, whichever is first",
    "F-OPP": "the operator's leg: at the half give-back's fill buy the opposite side (put after an up leg); sell at entry + 60 min"
  },
  "pricing": "as OVN-A: cost_alternatives.price_structure for S0, S1 = min(S0, one snapshot of delay on each leg), fees = max(0.12, tbot.broker.fees.round_trip_fees(1, 1, entry_ask, session_date)), zero bid real, missing bid UNPRICED",
  "tested_family": ["F-FOLLOW absolute", "F-OPP absolute"],
  "statistic": {
    "unit": "one session; at most one observation per arm per session",
    "outcome": "net_usd per contract at S1",
    "t": "mean / (sd / sqrt(n)), two-sided",
    "interval": "bootstrap over sessions, 10000 resamples, seed 20261004, 95%",
    "bar_abs_t": 3.3, "holm_fwer": 0.05,
    "looks_observations_per_arm": [30, 60],
    "between_looks": "no verdict is recomputed; counts and the last look's frozen verdict only",
    "floor_observations": 30, "floor_sessions": 15,
    "pass_printed_never_applied": "t >= +3.3, Holm p < 0.05 over the two, bootstrap lower bound > 0, S0 also > 0, same sign in both halves"
  },
  "strata": {
    "primary": "no scheduled event (TSLA_SCHEDULE + MACRO_SCHEDULE) between the previous session's close and the cutoff + 61 min, not inside an earnings or deliveries window, calendars covered",
    "reported_never_pooled": ["event_morning", "r17", "event_status_unknown", "early_close"]
  },
  "continuity": "a session with fewer than 90% of its 09:31 to cutoff+61 minutes holding a snapshot no older than 130 s is not_recorded (excluded and counted), never a session without a trigger",
  "isolation": "the first leg is read from the bars book, never from the opening drive's state or the ledger"
}
"""
"""The frozen protocol, copied verbatim from ``docs/audit/research/ovn-0_scratch/protocol_flip_a.json``.
A changed value is a new trial: it changes :data:`PROTOCOL_HASH`, and a file written under another
hash is never appended to (the script exits 6)."""

PROTOCOL: dict[str, Any] = json.loads(PROTOCOL_JSON)


def protocol_hash(protocol: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical form: sorted keys, compact separators."""
    blob = json.dumps(protocol, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


PROTOCOL_HASH = protocol_hash(PROTOCOL)

# ------------------------------------------------------------ the rule constants
# Each is also written in prose inside PROTOCOL; a test cross-checks every one against it, so a
# constant that drifts from the registered text fails the build rather than quietly becoming a
# different trial.
SYMBOL = "TSLA"
VENUE = ca.VENUE
SOURCE = ca.SOURCE
PRICE_BASIS = ca.PRICE_BASIS
BARS_SOURCE = "webull"
BARS_INTERVAL = "1m"

FIRST_REGISTERED_SESSION = dt.date.fromisoformat(PROTOCOL["first_registered_session"])
FIRST_LEG_THRESHOLD = 0.010
FIRST_LEG_BARS = 30
"""Bars stamped 09:30 through 09:59: thirty one-minute stamps from the open."""

GIVE_BACK_FRACTION = 0.5
GIVE_BACK_WINDOW_MIN = 120
CUTOFF_CLOCK = dt.time(12, 0)
FLATTEN_BEFORE_CLOSE_MIN = 20
"""Pinned, not read from ``ExitRules``: the protocol is frozen, the exit ladder is not."""

CUTOFF_HOLD_MIN = 61
FOLLOW_MAX_HOLD_MIN = 120
OPP_HOLD_MIN = 60
MAX_GAP_S = ca.MAX_ROW_GAP_S
BUDGET_USD = float(PROTOCOL["contract"]["budget_usd"])
PICKER_CONFIG: dict[str, Any] = dict(PROTOCOL["contract"]["picker_config"])
QUANTITY = 1
FEE_FLOOR_USD = round(ca.FEE_BUY_USD + ca.FEE_SELL_USD, 10)
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261004
BAR_ABS_T = 3.3
HOLM_FWER = 0.05
LOOKS: tuple[int, ...] = (30, 60)
FLOOR_OBSERVATIONS = MIN_INDEPENDENT
FLOOR_SESSIONS = MIN_TRADING_DAYS
CONTINUITY_FLOOR = ea.CONTINUITY_FLOOR
"""0.90, imported: the share of the session's minutes that must hold a fresh snapshot."""

_EPS = 1e-9

F_FOLLOW = "F-FOLLOW"
F_OPP = "F-OPP"
ARMS: tuple[str, ...] = (F_FOLLOW, F_OPP)

TIER_REGISTERED = "registered"
TIER_PRE_REGISTRATION = "pre_registration"
"""Sessions before the first registered night are described only and never pooled."""

WATCH_ONLY_LABEL = "watch-only: never places, sizes or blocks a trade"

# outcomes
SCORED = "scored"
NONE_ = "none"
EXCLUDED = "excluded"
PLANNED = "planned"

# session-level exclusions
NOT_RECORDED = "not_recorded"
NO_OFFICIAL_OPEN = "no_official_open"
BARS_NOT_RECORDED = "bars_not_recorded"

# arm-level reasons
NO_FIRST_LEG = "no_first_leg"
NO_GIVE_BACK = "no_give_back"
NO_CONTRACT = "no_contract"
MISSED_DECISION = "missed_decision"
NO_CHAIN = "no_chain"
MISSED_ENTRY = "missed_entry"
UNKNOWN_EXIT = "unknown_exit"
LEG_ABSENT_AT_ENTRY = "leg_absent_at_entry"
LEG_ABSENT_AT_EXIT = "leg_absent_at_exit"
BAD_QUOTE = "bad_quote"
CUT_BY_FLATTEN = "cut_by_flatten"
S1_UNPRICED = "s1_unpriced"
UNPRICED = "unpriced"

PRIMARY = "primary"
EVENT_MORNING = "event_morning"
R17 = "r17"
EVENT_STATUS_UNKNOWN = "event_status_unknown"
EARLY_CLOSE = "early_close"
STRATA: tuple[str, ...] = (PRIMARY, EVENT_MORNING, R17, EVENT_STATUS_UNKNOWN, EARLY_CLOSE)

LIVE = "as_seen_live"
AFTER = "as_served_after"

EXIT_INSUFFICIENT = 4
EXIT_WITHHELD = 5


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


# ------------------------------------------------------------------- the bars
@dataclass(frozen=True, slots=True)
class MinuteBar:
    """One finalised one-minute Webull bar. Stamped at the start of its minute."""

    ts: dt.datetime
    open: float
    close: float
    first_seen: dt.datetime | None
    final_at: dt.datetime | None
    """The first cycle at which this version was served as final. A bar is only used if it has one."""

    @property
    def closes_at(self) -> dt.datetime:
        """The instant the bar is complete: a bar is closed at ``bar_ts + 60 s``."""
        return self.ts + dt.timedelta(seconds=60)


@dataclass(frozen=True, slots=True)
class BarsReading:
    bars: tuple[MinuteBar, ...]
    held_only: int
    """Stamps whose only versions were never served as final. Held bars are never used."""

    foreign: int
    """Records of another symbol, interval or source. Counted and refused, never blended."""

    revised: int
    """Stamps with more than one finalised version that disagree on the close. The earliest-finalised
    version, the one the live system had first, is used."""

    bad_stamp: int
    """Records whose bar stamp was naive or unparseable. A naive timestamp is an error, never UTC."""


def _stamp(value: object) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return None if parsed.tzinfo is None else parsed.astimezone(ET)


def minute_bars(records: Iterable[Mapping[str, Any]], day: dt.date) -> BarsReading:
    """The session's finalised Webull one-minute bars from the recorded bars book's lines.

    Read from ``version`` lines that have a matching ``final`` line (the same bar stamp and content
    hash). A version that was only ever held is not a bar anyone had, and is counted, not used.
    Where a stamp has several finalised versions the earliest-finalised is used, and the
    disagreement is counted.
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
        if r.get("symbol") != SYMBOL or r.get("interval") != BARS_INTERVAL \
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
    per_stamp: dict[dt.datetime, list[MinuteBar]] = {}
    held = set()
    for stamp, r in versions:
        o, c = _num(r.get("o")), _num(r.get("c"))
        k = (stamp.isoformat(), str(r.get("content_hash")))
        if o is None or c is None or o <= 0 or c <= 0:
            continue
        final_at = finals.get(k)
        if final_at is None:
            held.add(stamp)
            continue
        per_stamp.setdefault(stamp, []).append(
            MinuteBar(stamp, o, c, _stamp(r.get("first_seen")), final_at))
    revised = 0
    chosen: list[MinuteBar] = []
    for vs in per_stamp.values():
        vs.sort(key=lambda b: b.final_at)  # type: ignore[arg-type, return-value]
        if len({b.close for b in vs}) > 1:
            revised += 1
        chosen.append(vs[0])
    chosen.sort(key=lambda b: b.ts)
    return BarsReading(tuple(chosen), len(held - set(per_stamp)), foreign, revised, bad)


def cutoff_at(session: Session) -> dt.datetime:
    """The last instant a give-back may be signalled: ``min(12:00, close - 20 min - 61 min)``.

    On the session's own clock, so a 13:00 close gives 11:39 and a hold of 60 minutes started at
    the cutoff still ends by the 12:40 flatten.
    """
    noon = dt.datetime.combine(session.open.astimezone(ET).date(), CUTOFF_CLOCK, tzinfo=ET)
    late = session.close - dt.timedelta(minutes=FLATTEN_BEFORE_CLOSE_MIN + CUTOFF_HOLD_MIN)
    return min(noon, late)


def _missing_stamps(bars: Sequence[MinuteBar], start: dt.datetime, end: dt.datetime) -> int:
    """Whole-minute stamps in ``[start, end)`` with no finalised bar."""
    have = {b.ts for b in bars}
    n = 0
    t = start
    while t < end:
        if t not in have:
            n += 1
        t += dt.timedelta(minutes=1)
    return n


def bars_window_coverage(bars: Sequence[MinuteBar], session: Session) -> float:
    """The share of the first-leg window's thirty one-minute stamps that hold a finalised bar."""
    end = session.open + dt.timedelta(minutes=FIRST_LEG_BARS)
    return 1.0 - _missing_stamps(bars, session.open, end) / FIRST_LEG_BARS


# ------------------------------------------------------------------ the trigger
@dataclass(frozen=True, slots=True)
class FirstLeg:
    direction: str
    bar: MinuteBar
    signal_at: dt.datetime
    close: float
    move: float
    official_open: float
    missing_bars_before: int
    """Stamps between the open and this bar with no finalised bar: a recording hole in the tape the
    trigger was read from. The first qualifying bar *seen* may not be the first that happened."""


def find_first_leg(bars: Sequence[MinuteBar], official_open: float, session: Session
                   ) -> FirstLeg | None:
    """The first bar stamped 09:30 to 09:59 whose close is at least 1.0% from the official open.

    The signal is that bar's **close**, ``bar_ts + 60 s``: a bar still forming is not a bar. Read
    from the tape alone, the one function the opening drive's state could have leaked into.
    """
    open_px = _num(official_open)
    if open_px is None or open_px <= 0:
        return None
    last = session.open + dt.timedelta(minutes=FIRST_LEG_BARS)
    for bar in sorted(bars, key=lambda b: b.ts):
        if not (session.open <= bar.ts < last):
            continue
        move = bar.close / open_px - 1.0
        if abs(move) + _EPS >= FIRST_LEG_THRESHOLD:
            return FirstLeg(
                direction="up" if move > 0 else "down", bar=bar, signal_at=bar.closes_at,
                close=bar.close, move=move, official_open=open_px,
                missing_bars_before=_missing_stamps(bars, session.open, bar.ts))
    return None


@dataclass(frozen=True, slots=True)
class GiveBack:
    bar: MinuteBar
    signal_at: dt.datetime
    close: float
    extreme: float
    """The most extended close in the first leg's direction **up to the bar before this one**: what
    was known at the signal, never the session's eventual extreme."""

    missing_bars_between: int


def find_give_back(bars: Sequence[MinuteBar], leg: FirstLeg, session: Session) -> GiveBack | None:
    """The first later bar close that has given back half of the extreme *so far*.

    ``(extreme - c) >= 0.5 * (extreme - official_open)`` for an up leg, mirrored for a down leg,
    within 120 minutes of the first-leg signal and at or before the cutoff. The extreme is the running
    one, updated bar by bar: a top chosen with the day's hindsight is the mistake this exists to
    prevent. A bar whose own close is the new extreme cannot give anything back.
    """
    cutoff = cutoff_at(session)
    deadline = min(cutoff, leg.signal_at + dt.timedelta(minutes=GIVE_BACK_WINDOW_MIN))
    up = leg.direction == "up"
    extreme = leg.close
    for bar in sorted(bars, key=lambda b: b.ts):
        if bar.ts <= leg.bar.ts:
            continue
        if bar.closes_at > deadline:
            break
        c = bar.close
        given = (extreme - c) if up else (c - extreme)
        reach = (extreme - leg.official_open) if up else (leg.official_open - extreme)
        if given + _EPS >= GIVE_BACK_FRACTION * reach:
            return GiveBack(bar, bar.closes_at, c, extreme,
                            _missing_stamps(bars, leg.bar.ts + dt.timedelta(minutes=1), bar.ts))
        extreme = max(extreme, c) if up else min(extreme, c)
    return None


# ----------------------------------------------------------------- the book clock
@dataclass(frozen=True, slots=True)
class Continuity:
    held_minutes: int
    expected_minutes: int
    fraction: float
    ok: bool


def flip_continuity(timeline: ea.Timeline, session: Session) -> Continuity:
    """The share of 09:31 to ``cutoff + 61 min`` whose minute has a snapshot no older than 130 s.

    The window is the protocol's, not the entry-arms report's: a session is only as recorded as the
    part of it this shadow reads. A session under :data:`CONTINUITY_FLOOR` is ``not_recorded``,
    excluded and counted, never a session with no trigger.
    """
    end = cutoff_at(session) + dt.timedelta(minutes=CUTOFF_HOLD_MIN)
    expected = held = 0
    t = session.open + dt.timedelta(minutes=1)
    while t <= end:
        expected += 1
        snap, _why = timeline.held(t, MAX_GAP_S)
        if snap is not None:
            held += 1
        t += dt.timedelta(minutes=1)
    frac = held / expected if expected else 0.0
    return Continuity(held, expected, frac, frac + _EPS >= CONTINUITY_FLOOR)


def fill_snapshot(timeline: ea.Timeline, signal_at: dt.datetime, decision_key: str | None
                  ) -> tuple[ea.SnapMeta | None, str | None]:
    """The first snapshot received at or after ``signal_at`` and within 130 s of it.

    **Never the snapshot the decision was read from**, even when one was received at exactly the
    signal instant: a signal fires on a bar's close and fills on the next snapshot. A signal with no
    snapshot inside the window is missed, not filled from a later one.
    """
    _aware(signal_at, "signal_at")
    snaps = timeline.snaps
    i = bisect.bisect_left(snaps, signal_at, key=lambda s: s.ingest_ts)
    while i < len(snaps) and snaps[i].key == decision_key:
        i += 1
    if i >= len(snaps):
        return None, "no snapshot was received after the signal"
    snap = snaps[i]
    lag = (snap.ingest_ts - signal_at).total_seconds()
    if lag > MAX_GAP_S:
        return None, (f"the first snapshot after the signal arrived {lag:.0f} s later, over the "
                      f"{MAX_GAP_S:.0f} s limit (a recording gap is missed, never filled)")
    return snap, None


# ------------------------------------------------------------------- the contract
def pick_leg(chain: ca.ChainView, right: str, day: dt.date) -> ca.Leg | None:
    """The contract the bot's own picker would buy at the pinned budget and settings.

    The hard constraint comes first: every contract expiring on or before the session date is
    removed **before** the picker ranks anything, so no zero-day contract is ever chosen and none is
    subject to the 15:30 below-DTE-floor close. The settings are the protocol's, not the live
    configuration's: a drive-config change must not move a registered trial's picks.
    """
    legs = tuple(leg for leg in chain.legs if leg.expiry > day)
    if not legs:
        return None
    narrowed = dataclasses.replace(chain, legs=legs)
    return ca.pick_at_budget(narrowed, right=right, asof=day, budget=BUDGET_USD,
                             config=dict(PICKER_CONFIG))


# ------------------------------------------------------------------- the plan
@dataclass(frozen=True, slots=True)
class ArmPlan:
    arm: str
    outcome: str
    """``planned``, ``none`` (no signal or nothing affordable: counted, never scored) or ``excluded``."""

    reason: str | None
    detail: str | None = None
    right: str | None = None
    signal_at: dt.datetime | None = None
    decision: ea.SnapMeta | None = None
    pick: ca.Leg | None = None
    exit_signal_at: dt.datetime | None = None
    bars: tuple[MinuteBar, ...] = ()
    """The bars this arm's decisions depend on (for the provenance label)."""


@dataclass(frozen=True, slots=True)
class SessionPlan:
    day: dt.date
    first_leg: FirstLeg | None
    give_back: GiveBack | None
    arms: Mapping[str, ArmPlan]


def _opposite(right: str) -> str:
    return "P" if right == "C" else "C"


def plan_session(day: dt.date, session: Session, *, bars: Sequence[MinuteBar],
                 official_open: float, timeline: ea.Timeline,
                 chain_at: Callable[[ea.SnapMeta], ca.ChainView | None]) -> SessionPlan:
    """What each arm would buy, and when, from the tape and the snapshots held at each signal."""
    leg = find_first_leg(bars, official_open, session)
    gb = find_give_back(bars, leg, session) if leg is not None else None
    arms: dict[str, ArmPlan] = {}
    for arm in ARMS:
        if leg is None:
            arms[arm] = ArmPlan(arm, NONE_, NO_FIRST_LEG)
            continue
        if arm == F_OPP and gb is None:
            arms[arm] = ArmPlan(arm, NONE_, NO_GIVE_BACK)
            continue
        side = "C" if leg.direction == "up" else "P"
        if arm == F_FOLLOW:
            right, signal_at, used = side, leg.signal_at, (leg.bar,)
            exit_signal = None if gb is None else gb.signal_at
            if gb is not None:
                used = (leg.bar, gb.bar)
        else:
            right, signal_at, used = _opposite(side), gb.signal_at, (leg.bar, gb.bar)  # type: ignore[union-attr]
            exit_signal = None
        snap, why = timeline.held(signal_at, MAX_GAP_S)
        if snap is None:
            arms[arm] = ArmPlan(arm, EXCLUDED, MISSED_DECISION, why, right, signal_at)
            continue
        chain = chain_at(snap)
        if chain is None:
            arms[arm] = ArmPlan(arm, EXCLUDED, NO_CHAIN,
                                "the snapshot's chain could not be built", right, signal_at, snap)
            continue
        pick = pick_leg(chain, right, day)
        if pick is None:
            arms[arm] = ArmPlan(arm, NONE_, NO_CONTRACT,
                                "no contract passes the picker's filters at the pinned budget",
                                right, signal_at, snap)
            continue
        arms[arm] = ArmPlan(arm, PLANNED, None, None, right, signal_at, snap, pick, exit_signal, used)
    return SessionPlan(day, leg, gb, arms)


# ----------------------------------------------------------------------- grading
def trade_fees(entry_ask: float, day: dt.date) -> float:
    """``max($0.12, round_trip_fees(1, 1, entry_ask, day))``: never less than the bot's own model."""
    return max(FEE_FLOOR_USD, round_trip_fees(QUANTITY, 1, entry_ask, day))


def _quote_dict(leg: ca.Leg | None) -> dict[str, Any] | None:
    if leg is None:
        return None
    return {"snapshot": leg.snapshot_key, "ingest_ts": _iso(leg.ingest_ts), "bid": leg.bid,
            "ask": leg.ask, "quote_age_s": leg.quote_age_s}


def _bad_quote(leg: ca.Leg) -> str | None:
    """Why a recorded quote cannot be traded against, or ``None``. Unknown age is not stale."""
    if leg.bid is None or leg.ask is None:
        return "a one-sided quote"
    if leg.ask < leg.bid:
        return "a crossed quote"
    if leg.quote_age_s is not None and leg.quote_age_s > MAX_GAP_S:
        return f"the venue's own stamp was {leg.quote_age_s:.0f} s old"
    return None


def _leg_row(by_key: Mapping[str, ca.Leg], snap: ea.SnapMeta | None) -> ca.Leg | None:
    return None if snap is None else by_key.get(snap.key)


def _excluded(reason: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"outcome": EXCLUDED, "reason": reason, "detail": detail, **extra}


def _provenance(deps: Sequence[tuple[MinuteBar, dt.datetime]]) -> str:
    """``as_seen_live`` when every bar the arm leaned on was already final by the fill that used it.

    A bar first served after the fill it decided is final data, not look-ahead, but it is not what
    the live system had, so it carries its own tier and a verdict never blends the two.
    """
    for bar, fill_at in deps:
        if bar.final_at is None or bar.final_at > fill_at:
            return AFTER
    return LIVE


def grade_arm(plan: ArmPlan, *, series: Mapping[str, ca.LegSeries], timeline: ea.Timeline,
              day: dt.date) -> dict[str, Any]:
    """Price one planned arm at S0 and S1, or say why it cannot be priced. Never a zero.

    Buy the ask and sell the bid on the recorded rows, net of :func:`trade_fees`. A fill is the first
    snapshot received after the signal; a clock exit is the snapshot held at that instant; a contract
    absent from the snapshot a fill needs is unpriced, never read from a neighbour. A recorded bid of
    zero is a real zero and a missing bid is unpriced.
    """
    if plan.outcome != PLANNED or plan.pick is None:
        return {"outcome": plan.outcome, "reason": plan.reason, "detail": plan.detail}
    symbol = plan.pick.occ_symbol
    decision_key = plan.decision.key if plan.decision is not None else None
    ctx = {"right": plan.right, "symbol": symbol, "signal_at": _iso(plan.signal_at),
           "decision_snapshot": decision_key}

    def excl(reason: str, detail: str, **extra: Any) -> dict[str, Any]:
        return _excluded(reason, detail, **ctx, **extra)

    rows = series.get(symbol)
    if rows is None or not len(rows):
        return excl(LEG_ABSENT_AT_ENTRY, f"{symbol}: no recorded rows")
    by_key = {r.snapshot_key: r for r in rows.rows}

    fill, why = fill_snapshot(timeline, plan.signal_at, decision_key)  # type: ignore[arg-type]
    if fill is None:
        return excl(MISSED_ENTRY, why or "no fill snapshot")
    entry0 = _leg_row(by_key, fill)
    if entry0 is None:
        return excl(LEG_ABSENT_AT_ENTRY,
                    f"{symbol} was not quoted on the fill snapshot {fill.key}")

    # ---- the exit: the give-back's fill or the clock, whichever is first
    exit_kind = "clock"
    exit_signal: dt.datetime | None = None
    x_snap: ea.SnapMeta | None = None
    if plan.arm == F_FOLLOW and plan.exit_signal_at is not None:
        held, _w = timeline.held(plan.exit_signal_at, MAX_GAP_S)
        gb_snap, gb_why = fill_snapshot(timeline, plan.exit_signal_at,
                                        None if held is None else held.key)
        if gb_snap is None:
            return excl(UNKNOWN_EXIT, gb_why or "no give-back fill snapshot",
                        exit_kind="give_back")
        clock_at = fill.ingest_ts + dt.timedelta(minutes=FOLLOW_MAX_HOLD_MIN)
        if gb_snap.ingest_ts <= clock_at:
            exit_kind, exit_signal, x_snap = "give_back", plan.exit_signal_at, gb_snap
    if x_snap is None:
        minutes = FOLLOW_MAX_HOLD_MIN if plan.arm == F_FOLLOW else OPP_HOLD_MIN
        hold = ca.hold_exit(fill.ingest_ts, minutes, close_before_end_min=FLATTEN_BEFORE_CLOSE_MIN)
        if hold.cut_by_flatten:
            return excl(CUT_BY_FLATTEN,
                        f"a {minutes}-minute hold from {fill.ingest_ts:%H:%M:%S} UTC would pass "
                        f"the flatten at {hold.flatten_at.astimezone(ET):%H:%M} ET; a cut hold "
                        "is not a full observation")
        x_snap, why = timeline.held(hold.at, MAX_GAP_S)
        if x_snap is None:
            return excl(UNKNOWN_EXIT, why or "no snapshot held at the exit time")
    exit0 = _leg_row(by_key, x_snap)
    if exit0 is None:
        return excl(LEG_ABSENT_AT_EXIT,
                    f"{symbol} was not quoted on the exit snapshot {x_snap.key}",
                    exit_kind=exit_kind)
    if x_snap.ingest_ts <= fill.ingest_ts:
        return excl(UNPRICED, "the exit snapshot was not received after the entry fill",
                    exit_kind=exit_kind)
    for leg, end in ((entry0, "entry"), (exit0, "exit")):
        bad = _bad_quote(leg)
        if bad:
            return excl(BAD_QUOTE, f"{end} quote is {bad}", exit_kind=exit_kind)

    def price(entry: ca.Leg, exit_leg: ca.Leg) -> dict[str, Any] | str:
        px = ca.price_structure(((entry, 1),), {symbol: rows}, t_entry=entry.ingest_ts,  # type: ignore[arg-type]
                                t_exit=exit_leg.ingest_ts)  # type: ignore[arg-type]
        if not px.priced or not px.legs:
            return px.reason or "unpriced"
        lp = px.legs[0]
        gross = (lp.exit_price - lp.entry_price) * 100.0  # type: ignore[operator]
        fees = trade_fees(lp.entry_price, day)  # type: ignore[arg-type]
        return {"gross": gross, "fees": fees, "net": gross - fees, "ask": lp.entry_price,
                "bid": lp.exit_price, "fresh": px.fresh}

    s0 = price(entry0, exit0)
    if isinstance(s0, str):
        return excl(UNPRICED, s0, exit_kind=exit_kind)

    # ---- S1: one snapshot of delay on each leg
    nxt_in = timeline.step(fill.key, 1)
    nxt_out = timeline.step(x_snap.key, 1)
    entry1, exit1 = _leg_row(by_key, nxt_in), _leg_row(by_key, nxt_out)
    s1: dict[str, Any] | str
    if entry1 is None or exit1 is None:
        s1 = "the delayed snapshot is past a recording hole, or the contract is absent from it"
    elif _bad_quote(entry1) or _bad_quote(exit1):
        s1 = "a delayed quote is unusable"
    else:
        s1 = price(entry1, exit1)
    base: dict[str, Any] = {
        "right": plan.right, "symbol": symbol, "exit_kind": exit_kind,
        "signal_at": _iso(plan.signal_at), "exit_signal_at": _iso(exit_signal),
        "decision_snapshot": plan.decision.key if plan.decision else None,
        "entry_s0": _quote_dict(entry0), "exit_s0": _quote_dict(exit0),
        "entry_s1": _quote_dict(entry1), "exit_s1": _quote_dict(exit1),
        "gross_s0_usd": s0["gross"], "fees_s0_usd": s0["fees"], "net_s0_usd": s0["net"],
        "pct_s0": s0["net"] / (s0["ask"] * 100.0), "fresh_s0": s0["fresh"],
    }
    deps = [(plan.bars[0], fill.ingest_ts)]
    if plan.arm == F_OPP:
        deps.append((plan.bars[1], fill.ingest_ts))
    elif exit_kind == "give_back":
        deps.append((plan.bars[1], x_snap.ingest_ts))
    base["bars_provenance"] = _provenance(deps)
    if isinstance(s1, str):
        return {**base, "outcome": EXCLUDED, "reason": S1_UNPRICED, "detail": s1}
    delayed = s1["net"]
    chosen = min(s0["net"], delayed)
    pessimistic = s1 if delayed < s0["net"] else s0
    return {**base, "outcome": SCORED, "reason": None, "detail": None,
            "net_delayed_usd": delayed, "gross_s1_usd": pessimistic["gross"],
            "fees_s1_usd": pessimistic["fees"], "net_s1_usd": chosen,
            "pct_s1": chosen / (pessimistic["ask"] * 100.0)}


def decision_snapshot_keys(day: dt.date, *, bars_records: Iterable[Mapping[str, Any]],
                           timeline: ea.Timeline) -> set[str]:
    """The snapshots :func:`plan_session` will read a chain from, so a caller loads only those.

    It runs the planner itself with a chain reader that records what it was asked for, so there is
    one definition of "the snapshot held at the signal" and not two.
    """
    session = session_for(day)
    if session is None:
        return set()
    records = list(bars_records)
    reading = ea.official_open_from_bars(records, day)
    if reading.price is None or reading.source != ea.OPEN_FROM_BARS:
        return set()
    asked: set[str] = set()

    def record(snap: ea.SnapMeta) -> ca.ChainView | None:
        asked.add(snap.key)
        return None

    plan_session(day, session, bars=minute_bars(records, day).bars, official_open=reading.price,
                 timeline=timeline, chain_at=record)
    return asked


# ------------------------------------------------------------------ one session
def _session_block(session: Session) -> dict[str, Any]:
    return {"open": _iso(session.open), "close": _iso(session.close),
            "early_close": session.is_early_close, "cutoff": _iso(cutoff_at(session))}


def _first_leg_dict(leg: FirstLeg | None) -> dict[str, Any] | None:
    if leg is None:
        return None
    return {"direction": leg.direction, "bar_ts": _iso(leg.bar.ts), "signal_at": _iso(leg.signal_at),
            "close": leg.close, "move": leg.move, "official_open": leg.official_open,
            "missing_bars_before": leg.missing_bars_before,
            "bar_first_seen": _iso(leg.bar.first_seen), "bar_final_at": _iso(leg.bar.final_at)}


def _give_back_dict(gb: GiveBack | None) -> dict[str, Any] | None:
    if gb is None:
        return None
    return {"bar_ts": _iso(gb.bar.ts), "signal_at": _iso(gb.signal_at), "close": gb.close,
            "extreme": gb.extreme, "missing_bars_between": gb.missing_bars_between,
            "bar_first_seen": _iso(gb.bar.first_seen), "bar_final_at": _iso(gb.bar.final_at)}


def _arm_decision_dict(plan: ArmPlan) -> dict[str, Any]:
    out: dict[str, Any] = {"outcome": plan.outcome, "reason": plan.reason, "detail": plan.detail,
                           "right": plan.right, "signal_at": _iso(plan.signal_at),
                           "exit_signal_at": _iso(plan.exit_signal_at)}
    if plan.decision is not None:
        out["decision_snapshot"] = plan.decision.key
        out["decision_snapshot_ingest"] = _iso(plan.decision.ingest_ts)
    if plan.pick is not None:
        p = plan.pick
        out["pick"] = {"symbol": p.occ_symbol, "strike": p.strike, "expiry": p.expiry.isoformat(),
                       "abs_delta": p.abs_delta, "bid": p.bid, "ask": p.ask,
                       "bid_size": p.bid_size, "ask_size": p.ask_size, "quote_age_s": p.quote_age_s,
                       "snapshot": p.snapshot_key}
    return out


def evaluate_session(day: dt.date, *, bars_records: Iterable[Mapping[str, Any]],
                     timeline: ea.Timeline,
                     chain_at: Callable[[ea.SnapMeta], ca.ChainView | None],
                     load_series: Callable[[set[str]], Mapping[str, ca.LegSeries]],
                     now: dt.datetime, diagnostics: Mapping[str, Any] | None = None
                     ) -> dict[str, Any]:
    """Everything one session gives the shadow: a ``decision`` block and a ``grades`` block.

    ``now`` is when the record is written; it must be timezone-aware. A session the book did not
    record, or whose tape has no official open, is **excluded and counted**, never a session with no
    trigger. ``load_series`` is called once, with the contracts the picks chose, so a caller reads the
    rest of the book only for those.
    """
    _aware(now, "now")
    session = session_for(day)
    if session is None:
        raise ValueError(f"{day} is not a trading session")
    tier = TIER_REGISTERED if day >= FIRST_REGISTERED_SESSION else TIER_PRE_REGISTRATION
    cont = flip_continuity(timeline, session)
    decision: dict[str, Any] = {
        "written_at": _iso(now), "late_write": market_date(now) > day, "prospective": False,
        "protocol_hash": PROTOCOL_HASH, "market_date": day.isoformat(), "venue": VENUE,
        "dividend_tracked": False,
        "source": SOURCE, "price_basis": PRICE_BASIS, "session": _session_block(session),
        "book": {"snapshots": len(timeline),
                 "continuity": {"held_minutes": cont.held_minutes,
                                "expected_minutes": cont.expected_minutes,
                                "fraction": cont.fraction, "ok": cont.ok},
                 **dict(diagnostics or {})},
    }
    out: dict[str, Any] = {"tier": tier, "excluded_reason": None, "excluded_detail": None,
                           "decision": decision, "grades": {}}

    def exclude(reason: str, detail: str) -> dict[str, Any]:
        out["excluded_reason"], out["excluded_detail"] = reason, detail
        return _clean(out)

    if not cont.ok:
        return exclude(NOT_RECORDED, (
            f"{cont.held_minutes} of {cont.expected_minutes} minutes ({cont.fraction:.0%}) hold a "
            f"snapshot no older than {MAX_GAP_S:.0f} s, under the {CONTINUITY_FLOOR:.0%} floor; "
            "excluded and counted, never a session without a trigger"))
    records = list(bars_records)
    reading = ea.official_open_from_bars(records, day)
    decision.update({"official_open": reading.price, "open_source": reading.source,
                     "open_note": reading.note})
    if reading.price is None or reading.source != ea.OPEN_FROM_BARS:
        return exclude(NO_OFFICIAL_OPEN, f"{reading.note}; excluded, never estimated")
    tape = minute_bars(records, day)
    coverage = bars_window_coverage(tape.bars, session)
    decision["bars"] = {"minutes": len(tape.bars), "first_leg_window_coverage": coverage,
                        "held_only": tape.held_only, "foreign": tape.foreign,
                        "revised": tape.revised, "bad_stamp": tape.bad_stamp}
    plan = plan_session(day, session, bars=tape.bars, official_open=reading.price,
                        timeline=timeline, chain_at=chain_at)
    if plan.first_leg is None and coverage + _EPS < CONTINUITY_FLOOR:
        return exclude(BARS_NOT_RECORDED, (
            f"no first leg was seen and only {coverage:.0%} of the 09:30 to 09:59 bars were "
            f"recorded, under the {CONTINUITY_FLOOR:.0%} floor; a hole in the tape is not a "
            "session without a trigger"))
    decision["first_leg"] = _first_leg_dict(plan.first_leg)
    decision["give_back"] = _give_back_dict(plan.give_back)
    decision["arms"] = {a: _arm_decision_dict(p) for a, p in plan.arms.items()}
    wanted = {p.pick.occ_symbol for p in plan.arms.values() if p.pick is not None}
    series = load_series(wanted) if wanted else {}
    out["grades"] = {a: grade_arm(p, series=series, timeline=timeline, day=day)
                     for a, p in plan.arms.items()}
    return _clean(out)


# ------------------------------------------------------------------------ strata
def _previous_close(session: Session) -> dt.datetime:
    day = session.date
    for _ in range(14):
        day -= dt.timedelta(days=1)
        prev = session_for(day)
        if prev is not None:
            return prev.close
    return session.open - dt.timedelta(days=1)


def stratum_of(day: dt.date, *, tsla: list[ev.ScheduledEvent] | None = None,
               macro: list[ev.ScheduledEvent] | None = None) -> str:
    """Which stratum a session belongs to. Strata are reported, never pooled.

    Derived from the calendar in force, never stored in the immutable blocks. In order:
    ``event_status_unknown`` when any of the earnings, deliveries or macro calendars cannot say what
    is ahead of the session's open (an uncovered calendar is never read as event-free);
    ``event_morning`` when a scheduled event falls between the previous close and ``cutoff + 61
    min``; ``r17`` when an earnings or deliveries blackout window overlaps that span;
    ``early_close``; otherwise ``primary``.
    """
    session = session_for(day)
    if session is None:
        raise ValueError(f"{day} is not a trading session")
    tsla = ev.TSLA_SCHEDULE if tsla is None else tsla
    macro = ev.MACRO_SCHEDULE if macro is None else macro
    opened = session.open
    covered = (ev.earnings_coverage(opened, tsla, quiet=True).covered
               and ev.deliveries_coverage(opened, tsla, quiet=True).covered
               and ev.macro_schedule_coverage(opened, macro, quiet=True).covered)
    if not covered:
        return EVENT_STATUS_UNKNOWN
    start = _previous_close(session)
    end = cutoff_at(session) + dt.timedelta(minutes=CUTOFF_HOLD_MIN)
    events = [*tsla, *macro]
    if any(start < e.when <= end for e in events):
        return EVENT_MORNING
    for e in events:
        if e.kind in ("earnings", "deliveries"):
            lo, hi = e.window()
            if lo <= end and hi >= start:
                return R17
    return EARLY_CLOSE if session.is_early_close else PRIMARY


# ----------------------------------------------------------------------- the file
def new_document(now: dt.datetime) -> dict[str, Any]:
    _aware(now, "now")
    return {"schema_version": SCHEMA_VERSION, "protocol": PROTOCOL, "protocol_hash": PROTOCOL_HASH,
            "registered_on": PROTOCOL["registered_on"], "venue": VENUE, "source": SOURCE,
            "created_at": _iso(now), "sessions": {}, "summary": {}, "view": {}}


_VOLATILE = ("written_at", "late_write")


def comparable(record: Mapping[str, Any]) -> dict[str, Any]:
    """A session record without the fields that legitimately differ between two writes."""
    out = json.loads(json.dumps(record))
    out.pop("audit", None)
    decision = out.get("decision")
    if isinstance(decision, dict):
        for k in _VOLATILE:
            decision.pop(k, None)
    return out


def _diff_paths(a: Any, b: Any, prefix: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[str] = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{prefix}.{k}".lstrip("."))
            else:
                out.extend(_diff_paths(a[k], b[k], f"{prefix}.{k}"))
        return out
    return [] if a == b else [prefix.lstrip(".")]


def merge_record(doc: dict[str, Any], day: dt.date, record: Mapping[str, Any], *,
                 now: dt.datetime) -> str:
    """Put a session's record in the document, once. Returns ``added``, ``unchanged`` or ``mismatch``.

    A written ``decision`` or ``grades`` block is **never rewritten**. A rerun recomputes and
    compares: the same is ``unchanged``; a difference leaves the stored record exactly as it was and
    appends what differed to the session's ``audit``, which is ``mismatch`` (the script exits 7).
    """
    _aware(now, "now")
    key = day.isoformat()
    stored = doc["sessions"].get(key)
    fresh = json.loads(json.dumps(record))
    if stored is None:
        fresh["audit"] = []
        doc["sessions"][key] = fresh
        return "added"
    diffs = _diff_paths(comparable(stored), comparable(fresh))
    if not diffs:
        return "unchanged"
    stored.setdefault("audit", []).append({
        "at": _iso(now), "kind": "recomputation_mismatch", "differs": diffs[:40],
        "recomputed_sha256": hashlib.sha256(json.dumps(
            comparable(fresh), sort_keys=True, separators=(",", ":")).encode()).hexdigest()})
    return "mismatch"


# --------------------------------------------------------------------- statistics
@dataclass(frozen=True, slots=True)
class Obs:
    day: str
    net_s1: float
    net_s0: float
    provenance: str


def holm_adjust(p_by_arm: Mapping[str, float | None]) -> dict[str, float]:
    """Holm step-down adjusted p-values. An arm with no p-value counts as 1.0, the worst case.

    An arm that has not reached the look cannot be rejected, and giving it the worst p keeps the
    other arm's threshold at ``0.05 / m``: conservative, never kinder.
    """
    items = sorted(((1.0 if p is None else float(p)), arm) for arm, p in p_by_arm.items())
    m = len(items)
    out: dict[str, float] = {}
    running = 0.0
    for i, (p, arm) in enumerate(items):
        running = max(running, min(1.0, (m - i) * p))
        out[arm] = running
    return out


def _two_sided_p(t_stat: float, df: int) -> float:
    from scipy import stats
    return float(2.0 * stats.t.sf(abs(t_stat), df))


def _look_block(obs: Sequence[Obs], look: int) -> dict[str, Any]:
    """The statistics of the first ``look`` observations by date. Frozen: later ones cannot move it."""
    sel = list(obs[:look])
    x = [o.net_s1 for o in sel]
    n = len(x)
    mean = statistics.fmean(x)
    sd = statistics.stdev(x) if n > 1 else None
    t_stat = None if not sd else mean / (sd / math.sqrt(n))
    lo, hi = ea.session_bootstrap({o.day: [o.net_s1] for o in sel}, resamples=BOOTSTRAP_RESAMPLES,
                                  seed=BOOTSTRAP_SEED)
    half = n // 2
    first, second = x[:half], x[half:]
    return {"look": look, "n": n, "first_day": sel[0].day, "last_day": sel[-1].day,
            "mean_s1_usd": mean, "sd_s1_usd": sd, "t": t_stat,
            "p_two_sided": None if t_stat is None else _two_sided_p(t_stat, n - 1),
            "interval_s1_usd": [lo, hi], "mean_s0_usd": statistics.fmean(o.net_s0 for o in sel),
            "halves_s1_usd": [statistics.fmean(first) if first else None,
                              statistics.fmean(second) if second else None],
            "as_served_after": sum(1 for o in sel if o.provenance == AFTER)}


def _gate(block: Mapping[str, Any], holm_p: float | None) -> dict[str, Any]:
    """The printed pass condition. Evaluated and shown, never applied to anything."""
    h1, h2 = block["halves_s1_usd"]
    checks = {
        f"t >= +{BAR_ABS_T}": block["t"] is not None and block["t"] >= BAR_ABS_T,
        f"Holm p < {HOLM_FWER}": holm_p is not None and holm_p < HOLM_FWER,
        "bootstrap lower bound > 0": block["interval_s1_usd"][0] > 0,
        "S0 mean also > 0": block["mean_s0_usd"] > 0,
        "same sign in both halves": h1 is not None and h2 is not None and h1 > 0 and h2 > 0,
    }
    return {"checks": checks, "met": all(checks.values()),
            "failed": [k for k, v in checks.items() if not v]}


def _arm_block(obs: Sequence[Obs]) -> dict[str, Any]:
    """One arm's statistics for one stratum, or only its counts below the floor."""
    obs = sorted(obs, key=lambda o: o.day)
    n = len(obs)
    days = len({o.day for o in obs})
    block: dict[str, Any] = {
        "n": n, "sessions": days, "floor_observations": FLOOR_OBSERVATIONS,
        "floor_sessions": FLOOR_SESSIONS, "looks": [], "frozen_look": None,
        "insufficient": n < FLOOR_OBSERVATIONS or days < FLOOR_SESSIONS,
        "as_served_after": sum(1 for o in obs if o.provenance == AFTER)}
    if block["insufficient"]:
        return block
    reached = [lk for lk in LOOKS if n >= lk]
    block["looks"] = [_look_block(obs, lk) for lk in reached]
    block["frozen_look"] = reached[-1] if reached else None
    return block


def _verdict(block: Mapping[str, Any], holm: Mapping[int, float], obs: Sequence[Obs]
             ) -> dict[str, str]:
    if block["insufficient"]:
        return {"status": "INSUFFICIENT", "reason": (
            f"{block['n']} observation(s) over {block['sessions']} session(s); the floor is "
            f"{block['floor_observations']} over {block['floor_sessions']}. No mean, interval or "
            "sign is shown below it.")}
    look = block["looks"][-1]
    gate = _gate(look, holm.get(look["look"]))
    if gate["met"]:
        ordered = sorted(obs, key=lambda o: o.day)[:look["look"]]
        live = [o for o in ordered if o.provenance == LIVE]
        if len(live) < FLOOR_OBSERVATIONS:
            return {"status": "withheld", "reason": (
                f"the pass condition is met at look {look['look']}, but only {len(live)} of its "
                f"{look['n']} observations rest on bars already final when the fill was priced "
                f"(the rest are {AFTER}), under the floor of {FLOOR_OBSERVATIONS}: no verdict is "
                "given on a blend of tiers")}
        sub = _look_block(live, len(live))
        sub_gate = _gate(sub, holm.get(look["look"]))
        if not sub_gate["met"]:
            return {"status": "withheld", "reason": (
                "the pass condition is met on every observation but not on the "
                f"{AFTER}-free subset ({', '.join(sub_gate['failed'])}): no verdict is given")}
        return {"status": "gate met (printed, never applied)", "reason": (
            f"look {look['look']}: every printed condition holds, with and without the "
            f"{AFTER} observations. This is eligibility for a second look and nothing more.")}
    if (look["t"] is not None and look["t"] <= -BAR_ABS_T
            and holm.get(look["look"], 1.0) < HOLM_FWER and look["interval_s1_usd"][1] < 0):
        return {"status": "significantly negative", "reason": (
            f"look {look['look']}: t {look['t']:+.2f}; a finding about cost, not about direction")}
    return {"status": "no edge shown", "reason": (
        f"look {look['look']}: not met ({', '.join(gate['failed'])}). Refusing to conclude "
        "'no edge exists' at this sample size is correct.")}


def _observations(doc: Mapping[str, Any], arm: str) -> dict[str, list[Obs]]:
    """Scored observations of ``arm`` by stratum, registered sessions only."""
    out: dict[str, list[Obs]] = {s: [] for s in STRATA}
    for day_s, rec in sorted(doc.get("sessions", {}).items()):
        if rec.get("tier") != TIER_REGISTERED or rec.get("excluded_reason"):
            continue
        g = (rec.get("grades") or {}).get(arm) or {}
        if g.get("outcome") != SCORED:
            continue
        out[stratum_of(dt.date.fromisoformat(day_s))].append(
            Obs(day_s, g["net_s1_usd"], g["net_s0_usd"], g.get("bars_provenance", AFTER)))
    return out


def _counts(doc: Mapping[str, Any]) -> dict[str, Any]:
    registered = pre = 0
    excluded: dict[str, int] = {}
    per_arm: dict[str, dict[str, Any]] = {
        a: {"triggered": 0, "no_signal": 0, "none": {}, "excluded": {}, "scored": 0}
        for a in ARMS}
    strata: dict[str, int] = dict.fromkeys(STRATA, 0)
    for day_s, rec in doc.get("sessions", {}).items():
        if rec.get("tier") != TIER_REGISTERED:
            pre += 1
            continue
        registered += 1
        if rec.get("excluded_reason"):
            excluded[rec["excluded_reason"]] = excluded.get(rec["excluded_reason"], 0) + 1
            continue
        strata[stratum_of(dt.date.fromisoformat(day_s))] += 1
        for arm in ARMS:
            g = (rec.get("grades") or {}).get(arm) or {}
            a = per_arm[arm]
            if g.get("outcome") == SCORED:
                a["scored"] += 1
            elif g.get("outcome") == EXCLUDED:
                a["excluded"][g["reason"]] = a["excluded"].get(g["reason"], 0) + 1
            elif g.get("reason") == NO_FIRST_LEG:
                a["no_signal"] += 1
            elif g.get("outcome") == NONE_:
                a["none"][g["reason"]] = a["none"].get(g["reason"], 0) + 1
        if ((rec.get("decision") or {}).get("first_leg")) is not None:
            for arm in ARMS:
                per_arm[arm]["triggered"] += 1
    return {"registered": registered, "pre_registration": pre, "excluded": excluded,
            "strata": strata, "arms": per_arm}


def build_summary(doc: Mapping[str, Any]) -> dict[str, Any]:
    """Counts, statistics and the frozen verdict, rebuilt from the stored sessions. Pure.

    The verdict is read only from the primary stratum, only once an arm has 30 observations, and from
    the first 30 (or 60) of them: an observation added between looks cannot move it. Other strata are
    shown beside it, never pooled into it.
    """
    counts = _counts(doc)
    by_arm = {arm: _observations(doc, arm) for arm in ARMS}
    out_arms: dict[str, Any] = {}
    p_at: dict[str, dict[int, float | None]] = {a: {} for a in ARMS}
    primary_blocks = {a: _arm_block(by_arm[a][PRIMARY]) for a in ARMS}
    for a, blk in primary_blocks.items():
        for lk in blk["looks"]:
            p_at[a][lk["look"]] = lk["p_two_sided"]
    holm_by_look: dict[int, dict[str, float]] = {}
    for lk in LOOKS:
        holm_by_look[lk] = holm_adjust({a: p_at[a].get(lk) for a in ARMS})
    for a in ARMS:
        blk = primary_blocks[a]
        holm = {lk: holm_by_look[lk][a] for lk in LOOKS}
        verdict = _verdict(blk, holm, by_arm[a][PRIMARY])
        for look_blk in blk["looks"]:
            look_blk["holm_p"] = holm[look_blk["look"]]
            look_blk["gate"] = _gate(look_blk, holm[look_blk["look"]])
        out_arms[a] = {**counts["arms"][a], "primary": blk, "verdict": verdict,
                       "strata": {s: _arm_block(by_arm[a][s]) for s in STRATA if s != PRIMARY}}
    statuses = [out_arms[a]["verdict"]["status"] for a in ARMS]
    if "withheld" in statuses:
        overall = {"status": "withheld", "reason": "an arm's verdict is withheld; see its reason"}
    elif all(s == "INSUFFICIENT" for s in statuses):
        overall = {"status": "INSUFFICIENT", "reason": (
            f"below {FLOOR_OBSERVATIONS} observations an arm shows its count and nothing else; "
            "refusing to conclude is the correct outcome at this sample size")}
    else:
        overall = {"status": "reported", "reason": "see each arm's verdict"}
    return _clean({
        "protocol_hash": PROTOCOL_HASH, "venue": VENUE, "source": SOURCE, "price_basis": PRICE_BASIS,
        "sessions_registered": counts["registered"],
        "sessions_pre_registration": counts["pre_registration"],
        "sessions_excluded": counts["excluded"], "sessions_by_stratum": counts["strata"],
        "arms": out_arms, "verdict": overall,
        "pass_condition": PROTOCOL["statistic"]["pass_printed_never_applied"],
        "pass_applied": False})


def exit_code_for(summary: Mapping[str, Any]) -> int:
    """0 ran, 4 INSUFFICIENT, 5 verdict withheld."""
    status = summary["verdict"]["status"]
    return {"INSUFFICIENT": EXIT_INSUFFICIENT, "withheld": EXIT_WITHHELD}.get(status, 0)


def build_view(summary: Mapping[str, Any], doc: Mapping[str, Any], *, now: dt.datetime
               ) -> dict[str, Any]:
    """The block a page reads: counts against the floor, the frozen verdict, the newest night.

    It carries no field a trading path could act on: no price, size, limit or contract.
    """
    _aware(now, "now")
    dates = sorted(d for d, r in doc.get("sessions", {}).items()
                   if r.get("tier") == TIER_REGISTERED)
    arms = {}
    for a in ARMS:
        s = summary["arms"][a]
        n = s["primary"]["n"]
        arms[a] = {"scored": n, "needed": FLOOR_OBSERVATIONS,
                   "remaining": max(0, FLOOR_OBSERVATIONS - n),
                   "looks_taken": [lk["look"] for lk in s["primary"]["looks"]],
                   "verdict": s["verdict"]["status"], "verdict_reason": s["verdict"]["reason"],
                   "triggered": s["triggered"], "no_signal": s["no_signal"]}
    return {"label": WATCH_ONLY_LABEL, "protocol_hash": PROTOCOL_HASH, "venue": VENUE,
            "generated_at": _iso(now), "newest_session": dates[-1] if dates else None,
            "sessions_registered": summary["sessions_registered"],
            "sessions_excluded": summary["sessions_excluded"], "arms": arms}
