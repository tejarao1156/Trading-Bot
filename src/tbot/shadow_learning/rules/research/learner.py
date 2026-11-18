"""The learn-from-mistakes analyser of the rule loop (LEARNING-LOOP T3.3, 17 Nov 2026).

**Code, never a model.** It reads the closed lots the nightly stored in ``rule_loop.sqlite3`` and
asks one question of each rule version: does one reading of the contract at entry (its delta, its
implied volatility, its days to expiry, its cost) split the lots into a better and a worse half,
on sessions the analyser fitted, AND again on later sessions it had not looked at? Only a split
that does both becomes a finding, and a finding is a new version of the rule, never a setting.

**Two jobs.**

* *Every night, a mistake report* (:func:`mistake_text`): per rule, a description of the closed
  lots. Below 30 closed lots it reads ``insufficient``. It is a description (a valuation), not a
  lesson (CLAUDE.md section 5: only this analyser draws lessons, only from closed lots).
* *Once a month, a fit and a confirmation* (:func:`run_monthly`). Below the floors it writes the
  word ``insufficient`` to its own state file and nothing else.

**The frozen split** (register R3c-N, "define terms"). For each rule version the closed lots are
ordered by the session they were OPENED in. The oldest 60% of those sessions are the *fit*
window and the newest 40% the *confirm* window. The boundary depends on session dates only, never
on an outcome; it is written into the state file with a digest of the lots read, and a second run
in the same month returns the first run's result unchanged. A fit lot whose outcome window had
not ended when the first confirm session opened is purged (a position still open into the confirm
window shares its price path with it).

**Outcome window.** A lot's realised P&L is final when it closes, so for the entry-side splits the
window runs from the fill to the close, and the lot must be closed, counted (opened in a judged
session), closed at a recorded bid (never a modelled close) and have a P&L. An exit-grid replay
needs the lot's whole hold window and is not built (see ``EXIT_GRID`` below).

**What is tested** (the hypothesis space is closed and small). Variables: ``delta`` and ``iv`` (the
first priced reading after the fill, from the exit value record), ``dte`` (days from the fill
to expiry) and ``cost`` (the ask times 100). Thresholds are a fixed grid per variable. Each
(variable, threshold) split has two groups, at or below the threshold and above it; the test is
a studentised permutation test of the difference of the groups' mean P&L, two-sided on the fit
window. **A split is tested only if each of its four cells (low or high side, fit or confirm
window) holds at least 30 lots**, so no split exists below about 150 closed lots. The
variables of a dead family (``vocabulary.DEAD_FAMILY_MATCH``) are excluded.

**Multiplicity.** Holm's step-down adjustment is applied over EVERY split tried, on every run so
far: the state file keeps the number tried, and the earlier runs' splits stay in the family as
p-values of 1 (``holm_adjust`` keeps a ``None`` in the family). Only a split with an adjusted
p under 0.05 is a candidate. **Only the best candidate is confirmed** (one confirmation a run), so
the confirmation's 5% is spent once.

**Confirmation.** On the confirm window: the same sign as the fit, a one-sided permutation p under
0.05 in that direction, and an effect of at least half the fit's.

**A finding** becomes a new version of the rule: ``origin: learner``, ``status_wanted: observed``,
no ``paper_setting``, the parent's frozen config (so the only change is the one parameter), the
parameter moved **one third of the way** from its value to the evidence, as
``parameter_tuner.propose_nudge`` does (``current + (target - current) / 3``, with the grid snap
new here), then validated by the same validator as any rule and checked replayable. At most one a
month. It is judged only on later sessions: the rule's S5 and S6 clock starts after it fills a slot
(register R3c-B1). A version registered after :func:`last_judgeable_registration` cannot reach its
first S6 look before the period ends; the finding says so.

**What is NOT built and says so.** ``EXIT_GRID`` (exit-parameter replays: stop, target, give-back)
has no replay behind it: a rule would need the exit value record walked under each alternative, and
exit tuning is a dead family that needs a ``stated_reason`` first. :func:`exit_grid_status` returns
that sentence; the analyser proposes no exit change.

**Not claimed: any edge.** A fitted and confirmed split on a few hundred virtual lots is a
hypothesis to watch forward, never a measured improvement. The new version is registered as
observed and must earn its own record. Said plainly: lots opened in one session share a price
path, and the permutation test treats lots as exchangeable, so its p-values are kinder than
independent sessions would give (a rule that opens several lots a day is the worst case). The
guards are the confirm window the fit never saw, the family that never shrinks, the 30-lot cells
and the rule that the new version is judged only on later sessions at S5 and S6, whose statistic
is taken on session nets and not on lots.

**The four things (CLAUDE.md).** *Writer:* the nightly runner's monthly step (and nothing else).
*Reader:* the nightly report (``mistakes`` and the ``learner`` key) and the registry. *Restart:* the
state file holds the family count and every run; a damaged state file stops the analyser (never
resets the count). *Venue:* none; nothing here reads the live ledger or places an order.

Nothing here reads the clock (``now`` is passed in), opens a socket or writes outside the folder
it is given.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import math
import os
import re
import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.shadow_learning.rules import interpret, stats, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.shadow_learning.rules.frozen import FrozenConfig

__all__ = [
    "CONFIRM_ALPHA", "CONFIRM_MIN_SHARE", "EXIT_GRID", "FIT_ALPHA", "FIT_SHARE",
    "LOTS_PER_SIDE", "NUDGE_FRACTION", "STATE_NAME", "STATE_SCHEMA", "VARIABLES",
    "ClosedLot", "LearnerOutcome", "LearnerStateDamaged", "closed_lots", "dead_features",
    "exit_grid_status", "last_judgeable_registration", "load_state", "mistake_text",
    "nudge_toward", "run_monthly", "state_path", "summary",
]

FIT_SHARE = 0.60
"""The oldest 60% of a rule's sessions are the fit window; the newest 40% confirm."""
LOTS_PER_SIDE = stats.MIN_INDEPENDENT
"""Every cell of a split (side x window) needs this many closed lots (30)."""
MIN_LOTS_TO_TRY = 4 * LOTS_PER_SIDE
"""Fewer closed lots than this cannot fill four cells. A finding needs about 150 in practice,
because a confirm window of 40% must hold 60."""
FIT_ALPHA = 0.05
"""Holm-adjusted, over every split tried on every run so far."""
CONFIRM_ALPHA = 0.05
"""One-sided, on the confirm window."""
CONFIRM_MIN_SHARE = 0.5
"""The confirmed effect must be at least this share of the fitted effect."""
NUDGE_FRACTION = 1.0 / 3.0
"""A finding moves a parameter this share of the way to the evidence
(``parameter_tuner.propose_nudge``: ``current + (target - current) / 3``)."""
RESAMPLES = 20_000
"""Permutation resamples a test (at least; raised so the smallest p can clear the family)."""
MAX_RESAMPLES = 200_000
STATE_SCHEMA = "rule_loop_learner/1"
STATE_NAME = "learner_state.json"
ORIGIN = "learner"
PERIOD_END = dt.date(2027, 12, 31)
FIRST_LOOK_EXPOSURE_SESSIONS = 100

EXIT_GRID = ("exit-grid replays (stop, target, give-back) are not built: they need the exit value "
             "record walked under each alternative exit, and exit tuning is a dead family that "
             "needs a stated_reason first")


def exit_grid_status(rule_has_stated_reason: bool) -> str:
    """Why this analyser proposes no exit change, in words. A rule with no ``stated_reason`` may not
    be exit-tuned at all (the dead family ``exit_tuning_on_current_entries``); one that has a reason
    still has no replay behind it."""
    if not rule_has_stated_reason:
        return ("exit parameters are not analysed: exit tuning is a dead family and this rule "
                "has no stated_reason; " + EXIT_GRID)
    return "exit parameters are not analysed: " + EXIT_GRID


# ------------------------------------------------------------------------------ the variables
@dataclass(frozen=True)
class Variable:
    """One reading of the lot at entry a split may use, and the rule parameter it can move.

    ``lower`` is the parameter raised when the LOW side of a split is the worse one, ``upper`` the
    parameter lowered when the HIGH side is. ``None`` means the format has no such parameter.
    A parameter is ``("instrument", field)`` or ``("condition", op)`` (an ``iv`` entry condition).
    """

    name: str
    grid: tuple[float, ...]
    step: float | None
    """Snap step for a moved bound, or ``None`` to snap onto ``grid`` (the vocabulary's own)."""
    whole: bool
    lower: tuple[str, str] | None
    upper: tuple[str, str] | None
    vocabulary_feature: str | None = None


VARIABLES: Mapping[str, Variable] = {
    "delta": Variable("delta", tuple(float(g) for g in vocab.FEATURES["delta"].grid), 0.05, False,
                      ("instrument", "delta_min"), ("instrument", "delta_max"),
                      vocabulary_feature="delta"),
    "iv": Variable("iv", tuple(float(g) for g in vocab.FEATURES["iv"].grid), None, False,
                   ("condition", ">="), ("condition", "<="), vocabulary_feature="iv"),
    "dte": Variable("dte", (7.0, 14.0, 21.0, 28.0, 35.0, 45.0, 60.0), 1.0, True,
                    ("instrument", "dte_min"), ("instrument", "dte_max")),
    "cost": Variable("cost", (100.0, 200.0, 300.0, 400.0, 500.0, 750.0, 1000.0, 1500.0), 25.0,
                     False, None, ("instrument", "cost_cap")),
}
"""The closed hypothesis space. ``delta`` and ``iv`` are vocabulary features; ``dte`` and ``cost``
are the instrument block's own bands."""


def dead_features() -> frozenset[str]:
    """The vocabulary features that fall in a dead family, read from the dead-family predicates
    themselves (``vocabulary.DEAD_FAMILY_MATCH``) by asking each one about a rule that reads only
    that feature. A new dead family or a new feature is picked up without editing this module."""
    dead: set[str] = set()
    for name, feature in vocab.FEATURES.items():
        if feature.scope == "hold":
            continue
        probe = {"entry": {"base": "none", "conditions": [{"feature": name, "op": "==",
                                                          "value": feature.default}]}}
        if any(match(probe) for match in vocab.DEAD_FAMILY_MATCH.values()):
            dead.add(name)
    return frozenset(dead)


def allowed_variables() -> list[Variable]:
    """The variables the analyser may split on: none whose vocabulary feature is in a dead family."""
    dead = dead_features()
    return [v for v in VARIABLES.values() if v.vocabulary_feature not in dead]


# ------------------------------------------------------------------------------- the lots
@dataclass(frozen=True)
class ClosedLot:
    """One closed lot of one rule version, with the readings a split may use."""

    lot_no: int
    opened_session: dt.date
    opened_at: dt.datetime
    closed_at: dt.datetime
    pnl: float
    values: Mapping[str, float | None]
    exit_reason: str | None = None
    best_gain: float | None = None
    """The best open gain in dollars the exit value record saw while the lot was held, or ``None``."""


def _aware(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    when = dt.datetime.fromisoformat(text)
    return when if when.tzinfo is not None else when.replace(tzinfo=dt.UTC)


def _first_reading(points_json: str | None) -> tuple[float | None, float | None]:
    """``(delta, iv)`` of the first point of a held record: absolute delta, and an IV only if the
    point carries one. An unreadable or absent point is ``(None, None)``: unknown is not zero."""
    try:
        points = json.loads(points_json or "[]")
        first = points[0] if points else None
    except (ValueError, TypeError, IndexError, KeyError):
        return None, None
    if not isinstance(first, dict):
        return None, None

    def num(key: str) -> float | None:
        value = first.get(key)
        if value is None or isinstance(value, bool):
            return None
        try:
            out = float(value)
        except (TypeError, ValueError):
            return None
        return out if math.isfinite(out) else None

    delta = num("delta")
    return (None if delta is None else abs(delta)), num("iv")


def _best_gain(best_json: str | None) -> float | None:
    try:
        best = json.loads(best_json) if best_json else None
    except (ValueError, TypeError):
        return None
    if not isinstance(best, dict) or best.get("gain") is None:
        return None
    try:
        gain = float(best["gain"])
    except (TypeError, ValueError):
        return None
    return gain if math.isfinite(gain) else None


def closed_lots(conn, rule_id: str, version: int, tier: str, *, as_of: dt.datetime
                ) -> tuple[list[ClosedLot], dict[str, int]]:
    """The closed lots of one rule version a lesson may be drawn from, and how many were left out.

    A lot is eligible when it is closed and counted (opened in a judged session), closed at a
    recorded bid (a modelled close is a valuation, never a fill), has a P&L, and its close is at or
    before ``as_of``. The returned counts say what was left out and why. A lot appears in the table
    once for each session it was alive in; its closed row is the one used."""
    left: Counter[str] = Counter()
    rows = conn.execute(
        "SELECT lot_no, session_date, opened_session, opened_at, closed_at, expiry, entry_ask, "
        "pnl, exit_reason, price_basis, counted FROM lot WHERE rule_id = ? AND version = ? AND "
        "tier = ? AND status = 'closed' AND kind = 'rule' ORDER BY session_date, lot_no",
        (rule_id, version, tier)).fetchall()
    by_no = {row[0]: row for row in rows}
    readings: dict[int, tuple[float | None, float | None]] = {}
    best: dict[int, float] = {}
    for lot_no, points_json, best_json in conn.execute(
            "SELECT lot_no, points_json, best_json FROM exit_value WHERE rule_id = ? AND "
            "version = ? AND tier = ? AND phase = 'held' ORDER BY lot_no, session_date",
            (rule_id, version, tier)).fetchall():
        readings.setdefault(lot_no, _first_reading(points_json))
        gain = _best_gain(best_json)
        if gain is not None:
            best[lot_no] = gain if lot_no not in best else max(best[lot_no], gain)
    out: list[ClosedLot] = []
    for lot_no, row in sorted(by_no.items()):
        (_no, _day, opened_session, opened_at, closed_at, expiry, entry_ask, pnl, reason,
         basis, counted) = row
        if not counted:
            left["opened in a degraded session (not counted)"] += 1
            continue
        if basis != "recorded":
            left["closed at a modelled price"] += 1
            continue
        if pnl is None or not math.isfinite(pnl):
            left["no P&L"] += 1
            continue
        opened, closed = _aware(opened_at), _aware(closed_at)
        if opened is None or closed is None or entry_ask is None or expiry is None:
            left["a field of the lot is missing"] += 1
            continue
        if closed > as_of:
            left["closed after the analysis cut-off"] += 1
            continue
        session = dt.date.fromisoformat(opened_session)
        delta, iv = readings.get(lot_no, (None, None))
        out.append(ClosedLot(
            lot_no=lot_no, opened_session=session, opened_at=opened, closed_at=closed,
            pnl=float(pnl), exit_reason=reason, best_gain=best.get(lot_no),
            values={"delta": delta, "iv": iv,
                    "dte": float((dt.date.fromisoformat(expiry) - session).days),
                    "cost": float(entry_ask) * 100.0}))
    return out, dict(left)


def as_of_cutoff(conn) -> dt.datetime | None:
    """The newest recorded session's frozen-input cutoff: nothing after it is read. ``None`` when
    no session has been replayed."""
    newest: dt.datetime | None = None
    for (notes,) in conn.execute("SELECT notes_json FROM session WHERE recorded = 1").fetchall():
        try:
            stamp = json.loads(notes or "{}").get("cutoff_utc")
        except (ValueError, AttributeError):
            continue
        when = _aware(stamp) if isinstance(stamp, str) else None
        if when is not None and (newest is None or when > newest):
            newest = when
    return newest


# ------------------------------------------------------------------------ the mistake report
def mistake_text(conn, rule_id: str, version: int, tier: str) -> str:
    """The nightly mistake report of one rule version, as one line.

    Below 30 closed lots: ``insufficient: N closed lots, floor 30``. Otherwise a description of the
    lots (wins and losses, net, the exits, the lots that were well in profit and closed under the
    price paid). It is a description, never a finding: only :func:`run_monthly` draws one, and only
    on a split it fitted and confirmed."""
    as_of = as_of_cutoff(conn)
    if as_of is None:
        return (f"insufficient: 0 closed lots, floor {stats.MIN_INDEPENDENT} (no session has "
                "been replayed yet)")
    lots, left = closed_lots(conn, rule_id, version, tier, as_of=as_of)
    n = len(lots)
    if n < stats.MIN_INDEPENDENT:
        extra = "" if not left else " (left out: " + "; ".join(
            f"{count} {why}" for why, count in sorted(left.items())) + ")"
        return f"insufficient: {n} closed lots, floor {stats.MIN_INDEPENDENT}{extra}"
    wins = sum(1 for lot in lots if lot.pnl > 0.0)
    net = sum(lot.pnl for lot in lots)
    exits = Counter(lot.exit_reason or "unknown" for lot in lots)
    gave_back = sum(1 for lot in lots if lot.best_gain is not None and lot.best_gain >= 25.0
                    and lot.pnl < 0.0)
    known = sum(1 for lot in lots if lot.best_gain is not None)
    reasons = ", ".join(f"{name} {count}" for name, count in exits.most_common(4))
    return (f"{n} closed lots (descriptive, not a finding): {wins} wins, {n - wins} not; net "
            f"${net:,.2f} after fees; exits {reasons}; {gave_back} of {known} lots with an "
            "exit record were up $25 or more and closed under the price paid; the monthly "
            f"analyser draws a finding only on a split with {LOTS_PER_SIDE} lots a side in both "
            "a fit and a confirm window")


# -------------------------------------------------------------------------------- the state
class LearnerStateDamaged(RuntimeError):
    """The state file exists and cannot be read. The analyser stops: a count reset to zero would
    shrink the family the multiplicity correction is made over."""


def state_path(out_dir: str | Path) -> Path:
    return Path(out_dir) / "rule_loop" / STATE_NAME


def _empty_state() -> dict[str, Any]:
    return {"schema": STATE_SCHEMA, "tested_total": 0, "runs": [], "last_check": None}


def load_state(out_dir: str | Path) -> dict[str, Any]:
    """The state file, or an empty state when there is none. A file that is there and unreadable,
    of another schema, or with a count that does not match its runs raises
    :class:`LearnerStateDamaged`."""
    path = state_path(out_dir)
    if not path.exists():
        return _empty_state()
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LearnerStateDamaged(f"{path} cannot be read ({exc})") from exc
    if not isinstance(state, dict) or state.get("schema") != STATE_SCHEMA \
            or not isinstance(state.get("runs"), list) \
            or not isinstance(state.get("tested_total"), int) or state["tested_total"] < 0:
        raise LearnerStateDamaged(f"{path} is not a {STATE_SCHEMA} file")
    counted = sum(int(run.get("tested", 0)) for run in state["runs"] if isinstance(run, dict))
    if counted != state["tested_total"]:
        raise LearnerStateDamaged(
            f"{path} says {state['tested_total']} splits were tried but its runs add up to "
            f"{counted}")
    return state


def _write_state(out_dir: str | Path, state: Mapping[str, Any]) -> None:
    path = state_path(out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(state, sort_keys=True, indent=2, default=str) + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".learner-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def summary(out_dir: str | Path) -> dict[str, Any] | None:
    """What the report shows of the analyser: the last check, the newest run and the family size,
    or ``None`` when there is no state. A damaged state is reported as damaged, never hidden."""
    try:
        state = load_state(out_dir)
    except LearnerStateDamaged as exc:
        return {"status": "damaged", "reads": f"the learner state is damaged: {exc}"}
    if not state["runs"] and state["last_check"] is None:
        return None
    last = state["runs"][-1] if state["runs"] else None
    return {"splits_tried_total": state["tested_total"], "last_check": state["last_check"],
            "last_run": None if last is None else {
                k: last.get(k) for k in ("month", "at", "status", "tested", "finding")},
            "label": "virtual replay, not paper; a finding is a hypothesis to watch forward"}


# ---------------------------------------------------------------------------- the statistics
def nudge_toward(current: float, target: float, *, fraction: float = NUDGE_FRACTION) -> float:
    """``current + fraction * (target - current)``: part of the way to the evidence, as
    ``parameter_tuner.propose_nudge`` does with a third. Not snapped to a grid (see :func:`snap`)."""
    return current + fraction * (target - current)


def snap(value: float, variable: Variable, current: float) -> float:
    """``value`` on the variable's grid: its step (``delta`` 0.05, ``cost`` $25, ``dte`` a whole
    day) or the vocabulary's own grid (``iv``). The nearest point wins; a tie goes to the point
    nearer ``current``, so a snap never moves a parameter further than the nudge asked."""
    if variable.step is None:
        candidates = list(variable.grid)
    else:
        base = math.floor(value / variable.step + 1e-9) * variable.step
        candidates = [round(base, 6), round(base + variable.step, 6)]
    best = min(candidates, key=lambda c: (round(abs(c - value), 9), abs(c - current)))
    return float(round(best)) if variable.whole else float(best)


def _seed(*parts: object) -> int:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:4], "big")


def _welch(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = a.size, b.size
    se = math.sqrt(float(a.var(ddof=1)) / na + float(b.var(ddof=1)) / nb)
    diff = float(a.mean() - b.mean())
    if se == 0.0:
        return 0.0 if diff == 0.0 else math.copysign(math.inf, diff)
    return diff / se


def permutation_p(low: Sequence[float], high: Sequence[float], *, resamples: int, seed: int,
                  sign: int = 0) -> tuple[float, float]:
    """``(t, p)`` for the difference of two groups' mean P&L by a studentised permutation test.

    ``sign`` 0 is two-sided; +1 asks whether the LOW group is above the high one; -1 whether it
    is below. ``p = (1 + #{permuted statistic at least as extreme}) / (resamples + 1)``, so p is never
    zero and its least value is ``1 / (resamples + 1)``. The same seed gives the same p."""
    a, b = np.asarray(low, dtype=float), np.asarray(high, dtype=float)
    if a.size < 2 or b.size < 2:
        raise ValueError("each group needs at least 2 lots")
    if not (np.isfinite(a).all() and np.isfinite(b).all()):
        raise ValueError("a P&L is not finite")
    observed = _welch(a, b)
    pool = np.concatenate([a, b])
    na, n = a.size, pool.size
    rng = np.random.RandomState(seed)
    beyond, done = 0, 0
    while done < resamples:
        chunk = min(2_000, resamples - done)
        order = rng.random_sample((chunk, n)).argsort(axis=1)
        x = pool[order]
        left, right = x[:, :na], x[:, na:]
        se = np.sqrt(left.var(axis=1, ddof=1) / na + right.var(axis=1, ddof=1) / (n - na))
        diff = left.mean(axis=1) - right.mean(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(se == 0.0, 0.0, diff / se)
        if sign == 0:
            beyond += int(np.count_nonzero(np.abs(t) >= abs(observed)))
        else:
            beyond += int(np.count_nonzero(sign * t >= sign * observed))
        done += chunk
    return observed, (1 + beyond) / (resamples + 1)


# ------------------------------------------------------------------------------- the windows
@dataclass
class Windows:
    """One rule version's lots split into the fit and the confirm window."""

    fit: list[ClosedLot]
    confirm: list[ClosedLot]
    boundary: dt.date | None
    fit_sessions: int
    confirm_sessions: int
    purged: int
    digest: str


def split_windows(lots: Sequence[ClosedLot]) -> Windows:
    """The frozen split: sessions ordered by opening date, the oldest 60% fit, the newest 40%
    confirm. The boundary reads session dates only. A fit lot that closed after the first
    confirm session opened is purged."""
    days = sorted({lot.opened_session for lot in lots})
    digest = hashlib.sha256(json.dumps(
        [[lot.lot_no, lot.opened_session.isoformat(), round(lot.pnl, 6)] for lot in
         sorted(lots, key=lambda x: x.lot_no)], separators=(",", ":")).encode()).hexdigest()
    if len(days) < 2:
        return Windows([], list(lots), None, 0, len(days), 0, digest)
    n_fit = max(1, min(len(days) - 1, math.floor(len(days) * FIT_SHARE + 1e-9)))
    fit_days, confirm_days = set(days[:n_fit]), set(days[n_fit:])
    first_confirm = days[n_fit]
    opens = session_for(first_confirm)
    fit, purged = [], 0
    for lot in lots:
        if lot.opened_session in fit_days:
            if opens is not None and lot.closed_at >= opens.open:
                purged += 1
            else:
                fit.append(lot)
    confirm = [lot for lot in lots if lot.opened_session in confirm_days]
    return Windows(fit, confirm, days[n_fit - 1], len(fit_days), len(confirm_days), purged, digest)


def _groups(lots: Sequence[ClosedLot], name: str, threshold: float
            ) -> tuple[list[float], list[float]]:
    low, high = [], []
    for lot in lots:
        value = lot.values.get(name)
        if value is None:
            continue
        (low if value <= threshold else high).append(lot.pnl)
    return low, high


def testable_splits(windows: Windows, variables: Sequence[Variable]) -> list[tuple[Variable, float]]:
    """The (variable, threshold) splits whose four cells each hold at least 30 lots."""
    out = []
    for variable in variables:
        for threshold in variable.grid:
            cells = [len(g) for g in (*_groups(windows.fit, variable.name, threshold),
                                      *_groups(windows.confirm, variable.name, threshold))]
            if min(cells) >= LOTS_PER_SIDE:
                out.append((variable, threshold))
    return out


# ------------------------------------------------------------------------------- the finding
@dataclass
class Candidate:
    rule: sc.Rule
    variable: Variable
    threshold: float
    effect_fit: float
    t_fit: float
    p_fit: float
    p_adjusted: float | None
    cells: dict[str, int]
    means_fit: tuple[float, float]


def _jsonable(candidate: Candidate) -> dict[str, Any]:
    return {"rule_id": candidate.rule.rule_id, "version": candidate.rule.version,
            "variable": candidate.variable.name, "threshold": candidate.threshold,
            "effect_fit": round(candidate.effect_fit, 4), "t_fit": round(candidate.t_fit, 4),
            "p_fit": candidate.p_fit, "p_adjusted": candidate.p_adjusted,
            "cells": candidate.cells,
            "mean_low_fit": round(candidate.means_fit[0], 4),
            "mean_high_fit": round(candidate.means_fit[1], 4)}


def last_judgeable_registration(period_end: dt.date = PERIOD_END,
                                exposure_sessions: int = FIRST_LOOK_EXPOSURE_SESSIONS) -> dt.date:
    """The latest session date a rule can be registered on and still reach its first S6 look
    (``exposure_sessions`` exposure sessions after its clock starts) by ``period_end``, at best,
    with an exposure session every trading day. Plan T3.3 says "about 10 Aug 2027"; this reads the
    exchange calendar."""
    day, counted = period_end, 0
    while counted < exposure_sessions:
        if is_trading_day(day):
            counted += 1
        day -= dt.timedelta(days=1)
    while not is_trading_day(day):
        day -= dt.timedelta(days=1)
    return day


def _condition_index(conditions: Sequence[Mapping[str, Any]], op: str) -> int | None:
    for i, cond in enumerate(conditions):
        if cond.get("feature") == "iv" and cond.get("op") == op:
            return i
    return None


def build_version(parent: sc.Rule, variable: Variable, threshold: float, effect_sign: int,
                  lots: Sequence[ClosedLot], *, dead_families: vocab.DeadFamilies,
                  effects: tuple[float, float]) -> tuple[sc.Rule | None, dict[str, Any], str | None]:
    """The new version of ``parent`` for a split, or ``(None, detail, reason)``.

    ``effect_sign`` is -1 when the LOW side was the worse one (raise the lower bound) and +1 when
    the HIGH side was (lower the upper bound). ``effects`` is the fit and the confirm effect in
    dollars a lot, written into the new version's hypothesis. The parameter moves one third of the way from its
    value to ``threshold`` and is snapped to the variable's grid; a move that snaps to nothing, a
    side the rule already excludes, a format with no such parameter and a rule the validator
    refuses are each a stated reason, never a clamp."""
    slot = variable.lower if effect_sign < 0 else variable.upper
    detail: dict[str, Any] = {"variable": variable.name, "threshold": threshold,
                              "worse_side": "low" if effect_sign < 0 else "high"}
    if slot is None:
        return None, detail, (f"the rule format has no {'lower' if effect_sign < 0 else 'upper'} "
                              f"bound for {variable.name}: the finding cannot be written")
    raw = json.loads(json.dumps(parent.data))
    raw.pop("frozen_config", None)
    kind, where = slot
    if kind == "instrument":
        block = raw.get("instrument")
        if not isinstance(block, dict) or where not in block:
            return None, detail, f"the rule has no instrument.{where} to move"
        current = float(block[where])
    else:
        conditions = raw["entry"]["conditions"]
        index = _condition_index(conditions, where)
        if index is not None:
            current = float(conditions[index]["value"])
        else:
            values = [lot.values.get("iv") for lot in lots if lot.values.get("iv") is not None]
            if not values:
                return None, detail, "no lot carries an iv reading to start the condition from"
            current = max(values) if where == "<=" else min(values)
        if index is None and len(conditions) >= 3:
            return None, detail, "the rule already has 3 entry conditions: no room for a 4th"
    if effect_sign < 0 and not threshold > current:
        return None, detail, (f"the rule already excludes the low side: {where} is {current} and "
                              f"the split is at {threshold}")
    if effect_sign > 0 and not threshold < current:
        return None, detail, (f"the rule already excludes the high side: {where} is {current} and "
                              f"the split is at {threshold}")
    moved = snap(nudge_toward(current, threshold), variable, current)
    detail.update({"parameter": f"{kind}.{where}", "current": current, "target": threshold,
                   "proposed": moved})
    if moved == current:
        return None, detail, (f"the move of a third ({current} toward {threshold}) is under one "
                              f"grid step of {variable.name}: no change to make")
    if kind == "instrument":
        raw["instrument"][where] = moved if not variable.whole else int(moved)
    else:
        if index is None:
            raw["entry"]["conditions"].append({"feature": "iv", "op": where, "value": moved})
        else:
            raw["entry"]["conditions"][index]["value"] = moved
    raw["version"] = parent.version + 1
    raw["parent"] = parent.rule_hash
    raw["origin"] = ORIGIN
    raw["status_wanted"] = "observed"
    raw["paper_setting"] = None
    raw["operator_words"] = None
    raw["stated_reason"] = _child_reason(raw.get("stated_reason"))
    raw["hypothesis"] = _hypothesis(parent, variable, threshold, effect_sign, effects,
                                    detail)[:sc.MAX_TEXT["hypothesis"]]
    frozen = parent.frozen
    if not isinstance(frozen, FrozenConfig):
        return None, detail, "the parent rule carries no frozen config"
    result = sc.validate_rule(raw, frozen=frozen, dead_families=dead_families)
    if isinstance(result, sc.Refusal):
        return None, detail, "the validator refused the new version: " + result.reason
    try:
        interpret.plan_for(result)
    except interpret.NotReplayable as exc:
        return None, detail, f"the new version cannot be replayed: {exc}"
    return result, detail, None


_S4_SENTENCE = re.compile(r"\s*Copy of a live rule, so it enters S4 directly.*?correlated\.")
_OBSERVED_SENTENCE = re.compile(r"\s*Observed: it waits for a free forward slot.*?after it fills one\.")


def _child_reason(parent_reason: str | None) -> str | None:
    """The new version's ``stated_reason``: the parent's (a dead-family reason must stay), without
    the sentences that describe the parent's own path into S4 (a learner version is a different
    rule: observed, never a copy of a live one), and with its own."""
    if parent_reason is None:
        return None
    kept = _OBSERVED_SENTENCE.sub("", _S4_SENTENCE.sub("", parent_reason)).strip()
    note = (" Learner version: observed; it waits for a forward slot (S3) and its S5 and S6 clock "
            "starts with the session after it fills one.")
    return (kept + note)[:sc.MAX_TEXT["stated_reason"]]


def _hypothesis(rule: sc.Rule, variable: Variable, threshold: float, effect_sign: int,
                effects: tuple[float, float], moved: Mapping[str, Any]) -> str:
    worse = "at or below" if effect_sign < 0 else "above"
    return (f"Learner finding: {rule.rule_id} v{rule.version} lots with {variable.name} "
            f"{worse} {threshold:g} did worse (fit ${effects[0]:+.0f} a lot, confirm "
            f"${effects[1]:+.0f}, low side minus high side). {moved['parameter']} moved a third "
            f"of the way, {moved['current']:g} to {moved['proposed']:g}. A hypothesis to watch "
            "forward, not a measured improvement.")


# ----------------------------------------------------------------------------------- the run
@dataclass
class LearnerOutcome:
    """What a call of :func:`run_monthly` did."""

    status: str
    """``insufficient``, ``no_finding``, ``finding``, ``already_ran`` or ``stopped``."""
    month: str
    reads: list[str] = field(default_factory=list)
    finding: dict[str, Any] | None = None
    registered: bool = False
    tested: int = 0
    family_size: int = 0

    def lines(self) -> list[str]:
        return [f"learner {self.month}: {self.status}"] + [f"  {line}" for line in self.reads]


def _month_key(now: dt.datetime) -> str:
    return now.astimezone(ET).strftime("%Y-%m")


def _resamples(base: int, family: int) -> int:
    """At least ``base``, and enough that the smallest p (1 / (R + 1)) can clear a Holm family of
    ``family`` splits at 0.05."""
    return min(MAX_RESAMPLES, max(base, 40 * max(family, 1)))


def _latest_open_rules(registry: Sequence[sc.Rule], retired: set[str]) -> list[sc.Rule]:
    latest: dict[str, sc.Rule] = {}
    for rule in registry:
        if rule.status_wanted == "control" or rule.rule_id in retired:
            continue
        have = latest.get(rule.rule_id)
        if have is None or rule.version > have.version:
            latest[rule.rule_id] = rule
    return sorted(latest.values(), key=lambda r: r.rule_id)


def run_monthly(conn, *, out_dir: str | Path, rules_root: str | Path,
                trials_json: str | Path, registry: Sequence[sc.Rule], retired: set[str],
                dead_families: vocab.DeadFamilies | None, tier: str, now: dt.datetime,
                resamples: int = RESAMPLES) -> LearnerOutcome:
    """The monthly analysis. Call once a night; it acts at most once a calendar month.

    Below the floors it writes ``insufficient`` (the state's ``last_check``) and nothing else, and
    the month stays open, so the check is repeated until the floors are met. A real run is a
    month's one run, whatever it finds. A second call in the same month returns the first's
    result (and finishes a registration a crash left undone). Raises
    :class:`LearnerStateDamaged` for a state file it cannot trust, before anything is written."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    month = _month_key(now)
    state = load_state(out_dir)
    done = next((run for run in state["runs"] if run.get("month") == month), None)
    if done is not None:
        return _already(state, done, out_dir=out_dir, rules_root=rules_root,
                        trials_json=trials_json, registry=registry, dead_families=dead_families,
                        now=now, month=month)
    as_of = as_of_cutoff(conn)
    if as_of is None:
        return _insufficient(state, out_dir, month, now, ["no session has been replayed yet"])
    rules = _latest_open_rules(registry, retired)
    variables = allowed_variables()
    analysable: list[tuple[sc.Rule, Windows, list[ClosedLot]]] = []
    reads: list[str] = []
    for rule in rules:
        lots, _left = closed_lots(conn, rule.rule_id, rule.version, tier, as_of=as_of)
        if len(lots) < MIN_LOTS_TO_TRY:
            reads.append(f"{rule.rule_id} v{rule.version}: insufficient: {len(lots)} closed "
                         f"lots; four cells of {LOTS_PER_SIDE} need at least {MIN_LOTS_TO_TRY} "
                         "(about 150 in practice)")
            continue
        windows = split_windows(lots)
        if not testable_splits(windows, variables):
            reads.append(f"{rule.rule_id} v{rule.version}: insufficient: {len(lots)} closed "
                         f"lots, but no split holds {LOTS_PER_SIDE} on each side in both the fit "
                         f"({len(windows.fit)} lots) and the confirm ({len(windows.confirm)}) "
                         "window")
            continue
        analysable.append((rule, windows, lots))
    if not analysable:
        return _insufficient(state, out_dir, month, now, reads or ["no rule has closed lots"])
    if dead_families is None or not dead_families.loaded:
        return _insufficient(state, out_dir, month, now, [
            *reads, "the dead-family list is not loaded, so no finding can be checked against "
            "it and none is made (an unknown list is never read as an empty one)"])
    return _full_run(conn, state, analysable, variables, out_dir=out_dir, rules_root=rules_root,
                     trials_json=trials_json, dead_families=dead_families, now=now,
                     month=month, resamples=resamples, notes=reads)


def _insufficient(state: dict[str, Any], out_dir: str | Path, month: str, now: dt.datetime,
                  reads: list[str]) -> LearnerOutcome:
    state = dict(state)
    state["last_check"] = {"at": now.astimezone(dt.UTC).isoformat(), "month": month,
                           "status": "insufficient", "reads": reads}
    _write_state(out_dir, state)
    return LearnerOutcome("insufficient", month, reads, family_size=state["tested_total"])


def _already(state: dict[str, Any], run: dict[str, Any], *, out_dir: str | Path,
             rules_root: str | Path, trials_json: str | Path, registry: Sequence[sc.Rule],
             dead_families: vocab.DeadFamilies | None, now: dt.datetime, month: str
             ) -> LearnerOutcome:
    finding = run.get("finding")
    reads = [f"already ran this month ({run.get('at')}): {run.get('status')}"]
    if finding is not None and not finding.get("registered") and finding.get("raw") is not None:
        reads.append(_finish_registration(state, run, out_dir=out_dir, rules_root=rules_root,
                                          trials_json=trials_json, registry=registry,
                                          dead_families=dead_families, now=now))
    return LearnerOutcome("already_ran", month, reads, finding=run.get("finding"),
                          registered=bool((run.get("finding") or {}).get("registered")),
                          tested=int(run.get("tested", 0)), family_size=state["tested_total"])


def _full_run(conn, state: dict[str, Any],
              analysable: Sequence[tuple[sc.Rule, Windows, list[ClosedLot]]],
              variables: Sequence[Variable], *, out_dir: str | Path, rules_root: str | Path,
              trials_json: str | Path, dead_families: vocab.DeadFamilies, now: dt.datetime,
              month: str, resamples: int, notes: list[str]) -> LearnerOutcome:
    prior = state["tested_total"]
    plan = [(rule, windows, split) for rule, windows, _lots in analysable
            for split in testable_splits(windows, variables)]
    family = prior + len(plan)
    runs = _resamples(resamples, family)
    results: dict[str, Candidate] = {}
    p_values: dict[str, float | None] = {f"prior-{i}": None for i in range(prior)}
    for rule, windows, (variable, threshold) in plan:
        low, high = _groups(windows.fit, variable.name, threshold)
        key = f"{rule.rule_id}.v{rule.version}|{variable.name}|{threshold:g}"
        t, p = permutation_p(low, high, resamples=runs,
                             seed=_seed(rule.rule_hash, variable.name, threshold, "fit"))
        p_values[key] = p
        cells = {"fit_low": len(low), "fit_high": len(high)}
        low_c, high_c = _groups(windows.confirm, variable.name, threshold)
        cells.update({"confirm_low": len(low_c), "confirm_high": len(high_c)})
        results[key] = Candidate(
            rule=rule, variable=variable, threshold=threshold,
            effect_fit=float(np.mean(low) - np.mean(high)), t_fit=t, p_fit=p, p_adjusted=None,
            cells=cells, means_fit=(float(np.mean(low)), float(np.mean(high))))
    adjusted = stats.holm_adjust(p_values)
    for key, cand in results.items():
        cand.p_adjusted = adjusted[key]
    candidates = sorted((c for c in results.values()
                         if c.p_adjusted is not None and c.p_adjusted < FIT_ALPHA
                         and c.effect_fit != 0.0),
                        key=lambda c: (c.p_adjusted, -abs(c.effect_fit), c.rule.rule_id,
                                       c.variable.name, c.threshold))
    run: dict[str, Any] = {
        "month": month, "at": now.astimezone(dt.UTC).isoformat(), "tested": len(plan),
        "family_after": family, "family_before": prior, "resamples": runs,
        "windows": {f"{rule.rule_id}.v{rule.version}": {
            "boundary": None if w.boundary is None else w.boundary.isoformat(),
            "fit_sessions": w.fit_sessions, "confirm_sessions": w.confirm_sessions,
            "fit_lots": len(w.fit), "confirm_lots": len(w.confirm), "purged": w.purged,
            "digest": w.digest,
            "exit_grid": exit_grid_status(bool(rule.data.get("stated_reason")))}
            for rule, w, _ in analysable},
        "candidates": [_jsonable(c) for c in candidates[:5]],
        "best_fit": _jsonable(min(results.values(), key=lambda c: c.p_fit)) if results else None,
        "status": "no_finding", "finding": None, "exit_grid": EXIT_GRID}
    reads = list(notes)
    reads.append(f"{len(plan)} splits tried this run; {family} in the family so far "
                 f"({prior} on earlier runs); {len(candidates)} passed the fit at Holm-adjusted "
                 f"p under {FIT_ALPHA}")
    outcome = LearnerOutcome("no_finding", month, reads, tested=len(plan), family_size=family)
    # The one confirmation of a run goes to the best candidate whose finding CAN be written: a
    # candidate the format cannot express (a side the rule already excludes, a move under one grid
    # step, a rule the validator refuses) is skipped BEFORE the confirm window is read, so the
    # decision never depends on it. Each skipped candidate is kept with its reason.
    skipped: list[dict[str, Any]] = []
    writable: list[Candidate] = []
    for cand in candidates:
        _version, _detail, why = build_version(
            cand.rule, cand.variable, cand.threshold, -1 if cand.effect_fit < 0 else 1,
            next(ls for rule, _w, ls in analysable if rule is cand.rule),
            dead_families=dead_families, effects=(cand.effect_fit, cand.effect_fit))
        if why is None:
            writable.append(cand)
        else:
            skipped.append({**_jsonable(cand), "cannot_be_written": why})
    if skipped:
        run["skipped_candidates"] = skipped[:5]
        reads.append(f"{len(skipped)} candidate(s) skipped before the confirm window was read: "
                     "the finding cannot be written (" + "; ".join(
                         sorted({str(c['cannot_be_written']) for c in skipped})[:2]) + ")")
    if writable:
        best = writable[0]
        windows = next(w for rule, w, _ in analysable if rule is best.rule)
        lots = next(ls for rule, _w, ls in analysable if rule is best.rule)
        verdict = _confirm(best, windows, lots, runs, dead_families, now, reads)
        run["confirmation"] = verdict["confirmation"]
        if verdict["version"] is not None:
            run["status"] = "finding"
            run["finding"] = verdict["finding"]
            outcome.status, outcome.finding = "finding", run["finding"]
        elif verdict["finding"] is None:
            run["status"] = "not_confirmed"
        else:
            run["status"] = "not_registrable"
            run["unregistrable"] = verdict["finding"]
    state = dict(state)
    state["runs"] = [*state["runs"], run]
    state["tested_total"] = family
    state["last_check"] = None
    _write_state(out_dir, state)
    if run["finding"] is not None:
        reads.append(_finish_registration(state, run, out_dir=out_dir, rules_root=rules_root,
                                          trials_json=trials_json,
                                          registry=[rule for rule, _w, _l in analysable],
                                          dead_families=dead_families, now=now))
        outcome.registered = bool(run["finding"].get("registered"))
    return outcome


def _confirm(best: Candidate, windows: Windows, lots: Sequence[ClosedLot], resamples: int,
             dead_families: vocab.DeadFamilies, now: dt.datetime, reads: list[str]
             ) -> dict[str, Any]:
    low_c, high_c = _groups(windows.confirm, best.variable.name, best.threshold)
    effect_c = float(np.mean(low_c) - np.mean(high_c))
    sign_fit = -1 if best.effect_fit < 0 else 1
    # one-sided in the fit's direction: sign +1 asks "is the low group above", so a worse LOW
    # side (fit effect below zero) asks sign -1
    t_c, p_c = permutation_p(low_c, high_c, resamples=resamples,
                             seed=_seed(best.rule.rule_hash, best.variable.name, best.threshold,
                                        "confirm"), sign=sign_fit)
    same_sign = effect_c * best.effect_fit > 0.0
    big_enough = abs(effect_c) >= CONFIRM_MIN_SHARE * abs(best.effect_fit)
    confirmation = {"effect": round(effect_c, 4), "t": round(t_c, 4), "p_one_sided": p_c,
                    "same_sign": same_sign, "at_least_half_the_size": big_enough,
                    "passed": bool(same_sign and big_enough and p_c < CONFIRM_ALPHA)}
    spot = (f"best fit {best.rule.rule_id} {best.variable.name} at {best.threshold:g}: adjusted p "
           f"{best.p_adjusted:.4g}, fit effect ${best.effect_fit:+.2f} a lot")
    if not confirmation["passed"]:
        reads.append(f"not confirmed: {spot}; confirm effect ${effect_c:+.2f} a lot, one-sided p "
                     f"{p_c:.4g}, same sign {same_sign}, at least half the size {big_enough}")
        return {"confirmation": confirmation, "finding": None, "version": None}
    version, detail, why = build_version(
        best.rule, best.variable, best.threshold, sign_fit, lots, dead_families=dead_families,
        effects=(best.effect_fit, effect_c))
    if version is None:
        reads.append(f"confirmed but not registrable: {spot}; {why}")
        return {"confirmation": confirmation, "finding": {"registered": False, "raw": None,
                                                          "refused": why, **detail},
                "version": None}
    raw = json.loads(json.dumps(version.data))
    raw.pop("frozen_config", None)
    judgeable_to = last_judgeable_registration()
    when = now.astimezone(ET).date()
    reads.append(f"FINDING: {spot}; confirm effect ${effect_c:+.2f}, one-sided p {p_c:.4g}")
    finding = {"registered": False, "raw": raw, **detail, "rule_id": best.rule.rule_id,
               "from_version": best.rule.version, "to_version": version.version,
               "parent_hash": best.rule.rule_hash,
               "effect_fit": round(best.effect_fit, 4), "effect_confirm": round(effect_c, 4),
               "judgeable_in_period": when <= judgeable_to,
               "last_judgeable_registration": judgeable_to.isoformat()}
    return {"confirmation": confirmation, "finding": finding, "version": version}


def _finish_registration(state: dict[str, Any], run: dict[str, Any], *, out_dir: str | Path,
                         rules_root: str | Path, trials_json: str | Path,
                         registry: Sequence[sc.Rule], dead_families: vocab.DeadFamilies | None,
                         now: dt.datetime) -> str:
    """Validate the stored finding afresh and register it, then write the result into the state.
    Safe to repeat: a duplicate is refused by the store and recorded, never registered twice."""
    finding = run["finding"]
    if dead_families is None or not dead_families.loaded:
        return "registration waits: the dead-family list is not loaded"
    parent = next((r for r in registry if r.rule_id == finding["rule_id"]
                   and r.version == finding["from_version"]), None)
    frozen = parent.frozen if parent is not None else None
    if parent is None or not isinstance(frozen, FrozenConfig):
        finding["refused"] = "the parent rule is not in the registry any more"
        _write_state(out_dir, state)
        return f"not registered: {finding['refused']}"
    checked = sc.validate_rule(finding["raw"], frozen=frozen, dead_families=dead_families)
    if isinstance(checked, sc.Refusal):
        finding["refused"] = "the validator refused it at registration: " + checked.reason
        _write_state(out_dir, state)
        return f"not registered: {finding['refused']}"
    done = store.register(rules_root, checked, trials_json=trials_json, now=now)
    if isinstance(done, sc.Refusal):
        finding["refused"] = done.reason
        _write_state(out_dir, state)
        return f"not registered: {done.reason}"
    finding["registered"], finding["registered_hash"] = True, done.rule_hash
    finding["registered_at"] = now.astimezone(dt.UTC).isoformat()
    finding.pop("refused", None)
    _write_state(out_dir, state)
    return (f"registered {done.rule_id} v{done.version} as observed (origin learner, no "
            "paper_setting); it is judged only on sessions after it fills a slot")
