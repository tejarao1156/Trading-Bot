"""The paired reader of the opening-drive shadow arms (22 Nov 2026).

The nightly learning loop replays each registered rule and judges it against matched random arms. It does not compare a
rule with its own control copy, and for the opening-drive arms that comparison IS the question: does one change to the
drive's entry make more money per judged session than the unchanged drive (``opening_drive@base``)? This module reads the
loop's own database, **read only** (``mode=ro`` and ``query_only``), and computes the pre-registered test of
``docs/research/opening-drive-arms-preregistration-2026-11-22.md`` for each arm: the paired difference ``D_t`` per judged
session, the studentised bootstrap-t p of the loop's own statistic (``stats.decision_p``), Holm over the family fixed at the
commit, and the five-part pass rule and the kill rules.

**It judges nothing live.** Under 30 paired judged sessions every figure reads ``INSUFFICIENT`` and no p or verdict word is
printed. At 30 or more the label is ``PASS`` (a hypothesis of kind S, never SUPPORTED: no reviewed always-valid p-value
exists), ``UNDECIDED``, or ``STOPPED`` by a kill rule. It writes nothing: no file, no row, no setting. It is not loaded by
the bot (``tests/test_od_arms_cannot_reach_the_live_desk.py``).

**The unit** is a paired judged session: ``session_result.judged = 1`` for the arm AND for the control, the same tier and the
same ``session_date``, on the newest version of each rule. A session that is not judged for both is out for both. Tiers are
never blended: only the loop's judging tier is evaluated, and any other tier present is named and left out. **The net of a
session** is ``session_result.net``. A judged session where the rule opened no lot and carried nothing counts as **0.00**
(the arm made no money on a day the control may have traded: dropping it would hide exactly that). A judged row with no
stored net and a lot or a carry is unknown, not zero: the session is left out and counted.

Not claimed: any edge. A pass here changes nothing live; the next step is a second look on new sessions and the operator's own
decision.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.adapters import JUDGING_TIER

__all__ = [
    "ALLOWED_DIFFERENCE_PATHS", "ARM_IDS", "CONTROL_ID", "FAMILY_K", "HEADER_FIELDS", "HOLM_ALPHA",
    "INACTIVE_LOTS", "KILL_PAIRED_SESSIONS", "MIN_ARM_LOTS", "MIN_PAIRED_SESSIONS", "RESAMPLES", "SEED_PREFIX",
    "ArmResult", "Pair", "arm_results", "field_differences", "freeze_difference", "one_field_problem",
    "report_lines", "seed_for",
]

CONTROL_ID = "opening_drive@base"
"""The unchanged drive every arm is read against."""
ARM_IDS: tuple[str, ...] = ("opening_drive@adx20", "opening_drive@inverse")
"""The family fixed in the pre-registration: the ADX arm and the fade arm (registered 19 Nov 2026). **K = 2.** A third arm is a
new pre-registration with a new trial (section 7.4 of the brief)."""
FAMILY_K = len(ARM_IDS)

MIN_PAIRED_SESSIONS = 30
"""The floor of the pass rule and of every figure: under it, "insufficient" (CLAUDE.md section 5)."""
MIN_ARM_LOTS = 30
"""Closed lots of the arm in the paired sessions, the second half of the first pass test."""
HOLM_ALPHA = 0.05
RESAMPLES = 20_000
"""The loop's own S6 count (``stats.S6_RESAMPLES``); a test holds the two equal."""
SEED_PREFIX = "od-arms-v1|"
KILL_PAIRED_SESSIONS = 60
"""Kill (c): 60 paired sessions without a pass."""
INACTIVE_LOTS = 15
"""Kill (d): fewer than this many lots of the arm in the 60 paired sessions."""

HEADER_FIELDS = ("rule_id", "hypothesis", "stated_reason", "status_wanted", "vocabulary")
"""The fields of a rule file that may differ between an arm and its control. ``vocabulary`` follows the feature an arm uses."""
ALLOWED_DIFFERENCE_PATHS = ("entry.conditions", "instrument.side", "entry.direction")
"""The one field an arm may change: an added entry condition, the side, or the direction. Never two, never an exit, a
window, a band or a risk number (every past change to the drive was a bundle, and a bundle teaches nothing)."""

_EPS = 1e-12
_MISSING = object()


# --------------------------------------------------------------------------- the seed
def seed_for(rule_hash: str) -> int:
    """The bootstrap seed of one arm: the first FOUR bytes of SHA-256 of ``"od-arms-v1|" + the arm's registered rule hash``.

    The brief said "first 8 bytes"; ``stats.decision_p`` refuses a seed of 2**32 or more (``stats._MAX_SEED``), and the
    loop's own ``gates.seed_for`` takes four bytes, so this does too. The same series always gets the same p."""
    digest = hashlib.sha256(f"{SEED_PREFIX}{rule_hash}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


# ------------------------------------------------------------------ one field differs
def _differences(arm: Any, control: Any, prefix: str = "") -> list[str]:
    """The shallowest dotted paths at which two values differ. Two objects are compared key by key; anything else (a list, a
    number, an object against ``None``) is one leaf, so a whole window or a whole list of conditions is ONE field."""
    if isinstance(arm, Mapping) and isinstance(control, Mapping):
        out: list[str] = []
        for key in sorted(set(arm) | set(control), key=str):
            path = f"{prefix}.{key}" if prefix else str(key)
            if not prefix and path in HEADER_FIELDS:
                continue
            if key not in arm or key not in control:
                out.append(path)
            else:
                out += _differences(arm[key], control[key], path)
        return out
    return [prefix] if arm != control else []


def field_differences(arm: Mapping[str, Any], control: Mapping[str, Any]) -> list[str]:
    """The dotted paths at which two rule files differ, leaving out the header fields (:data:`HEADER_FIELDS`). A key present
    in one file only is a difference. A list (the entry conditions, the rungs) or a window is one field."""
    return _differences(arm, control)


def one_field_problem(arm: Mapping[str, Any], control: Mapping[str, Any]) -> str | None:
    """``None`` when the arm differs from the control in exactly one allowed field, else why not.

    An added condition means the arm's list is the control's list with ONE condition more (never a replaced or a removed
    one). A changed side or direction is one field by itself."""
    diffs = field_differences(arm, control)
    if not diffs:
        return "the arm equals the control in every field but the header: it tests nothing"
    if len(diffs) > 1:
        return f"the arm differs from the control in {len(diffs)} fields ({', '.join(diffs)}); an arm changes one"
    path = diffs[0]
    if path not in ALLOWED_DIFFERENCE_PATHS:
        return f"the arm changes {path}, which is not one of {list(ALLOWED_DIFFERENCE_PATHS)}"
    if path == "entry.conditions":
        have = (control.get("entry") or {}).get("conditions") or []
        got = (arm.get("entry") or {}).get("conditions") or []
        if len(got) != len(have) + 1 or list(got[:len(have)]) != list(have):
            return "entry.conditions must be the control's list plus ONE condition"
    return None


# ----------------------------------------------------------------------- the rows
@dataclass(frozen=True)
class _Row:
    judged: int
    exposure: int
    lots: int
    net: float | None
    rule_hash: str | None
    paired_json: str | None


def _newest_version(conn: sqlite3.Connection, rule_id: str) -> int | None:
    row = conn.execute("SELECT max(version) FROM session_result WHERE rule_id = ?", (rule_id,)).fetchone()
    return None if row is None or row[0] is None else int(row[0])


def _rows(conn: sqlite3.Connection, rule_id: str) -> tuple[int | None, dict[tuple[str, str], _Row]]:
    """``(version, {(tier, session_date): row})`` of the newest version of ``rule_id``."""
    version = _newest_version(conn, rule_id)
    if version is None:
        return None, {}
    cur = conn.execute(
        "SELECT tier, session_date, judged, exposure, lots, net, rule_hash, paired_json FROM session_result "
        "WHERE rule_id = ? AND version = ?", (rule_id, version))
    return version, {
        (tier, day): _Row(int(judged), int(exposure), int(lots or 0), None if net is None else float(net),
                          rule_hash, paired_json)
        for tier, day, judged, exposure, lots, net, rule_hash, paired_json in cur.fetchall()}


def _net(row: _Row) -> float | None:
    """The net of a judged session: the stored net, else 0.00 for a rule that opened no lot and carried nothing, else
    unknown (``None``)."""
    if row.net is not None:
        return row.net
    return 0.0 if row.lots == 0 and row.exposure == 0 else None


def _arm_part(row: _Row, name: str) -> float | None:
    """The loop's paired score of one matched random arm (``S`` or ``R``) for this session, or ``None`` when no lot was
    paired (the loop's own reading: ``part["paired"] if part["lots_paired"] else None``)."""
    if not row.paired_json:
        return None
    try:
        part = (json.loads(row.paired_json) or {}).get(name) or {}
    except (ValueError, AttributeError):
        return None
    if not part.get("lots_paired"):
        return None
    value = part.get("paired")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


@dataclass(frozen=True)
class Pair:
    """One paired judged session."""

    day: str
    arm_net: float
    control_net: float
    arm_lots: int
    paired_s: float | None
    paired_r: float | None

    @property
    def difference(self) -> float:
        return self.arm_net - self.control_net


def _pairs(arm: Mapping[tuple[str, str], _Row], control: Mapping[tuple[str, str], _Row], tier: str
           ) -> tuple[list[Pair], int, int]:
    """``(pairs, not_paired, unknown_net)`` for one tier, oldest session first."""
    pairs: list[Pair] = []
    not_paired = unknown = 0
    for day in sorted(day for t, day in arm if t == tier):
        a, c = arm[(tier, day)], control.get((tier, day))
        if c is None or not (a.judged and c.judged):
            not_paired += 1
            continue
        a_net, c_net = _net(a), _net(c)
        if a_net is None or c_net is None:
            unknown += 1
            continue
        pairs.append(Pair(day, a_net, c_net, a.lots, _arm_part(a, "S"), _arm_part(a, "R")))
    return pairs, not_paired, unknown


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _closed_lots(conn: sqlite3.Connection, rule_id: str, version: int | None, tier: str, days: Sequence[str]) -> int | None:
    """Closed, counted lots of the arm on the paired sessions, or ``None`` when the table cannot be read."""
    if version is None:
        return None
    try:
        total = 0
        for day in days:
            (n,) = conn.execute(
                "SELECT count(*) FROM lot WHERE rule_id = ? AND version = ? AND tier = ? AND session_date = ? "
                "AND status = 'closed' AND counted = 1", (rule_id, version, tier, day)).fetchone()
            total += int(n)
        return total
    except sqlite3.Error:
        return None


def _retired_by_the_loop(conn: sqlite3.Connection, rule_id: str, version: int | None) -> str | None:
    if version is None:
        return None
    try:
        row = conn.execute("SELECT reason FROM stage WHERE rule_id = ? AND version = ? AND stage = 'RETIRED' "
                           "ORDER BY entered_at DESC LIMIT 1", (rule_id, version)).fetchone()
    except sqlite3.Error:
        return None
    return None if row is None else str(row[0] or "retired")


# --------------------------------------------------------------------------- results
@dataclass
class ArmResult:
    """The pre-registered reading of one arm against the control, in one tier."""

    arm_id: str
    control_id: str
    tier: str
    registered: bool
    rule_hash: str | None = None
    paired: int = 0
    not_paired: int = 0
    unknown_net: int = 0
    arm_mean_net: float | None = None
    control_mean_net: float | None = None
    mean_difference: float | None = None
    without_best: float | None = None
    arm_lots: int | None = None
    mean_paired_s: float | None = None
    mean_paired_r: float | None = None
    p: float | None = None
    holm_p: float | None = None
    p_note: str | None = None
    tests: dict[str, bool] = field(default_factory=dict)
    label: str = ""
    kill: str | None = None
    other_tiers: tuple[str, ...] = ()
    pairs: list[Pair] = field(default_factory=list, repr=False)


def _kill(pairs: Sequence[Pair], lots: int | None, retired: str | None, passed: bool) -> str | None:
    """The kill rules of the pre-registration, or ``None``.

    (a) At the 30th paired session (the first 30 are read, not the latest): the mean difference or the arm's own mean net at
    or below zero. (b) The loop retired the rule (S5). (c) 60 paired sessions without a pass. (d) Fewer than 15 lots of the arm
    in the first 60 paired sessions."""
    if len(pairs) >= MIN_PAIRED_SESSIONS:
        first = pairs[:MIN_PAIRED_SESSIONS]
        mean_d = _mean([p.difference for p in first])
        mean_a = _mean([p.arm_net for p in first])
        if mean_d is not None and mean_d <= _EPS:
            return "(a) at the 30th paired session the mean difference was at or below zero"
        if mean_a is not None and mean_a <= _EPS:
            return "(a) at the 30th paired session the arm's own mean net was at or below zero"
    if retired is not None:
        return f"(b) the loop retired the rule ({retired})"
    if len(pairs) >= KILL_PAIRED_SESSIONS:
        if sum(p.arm_lots for p in pairs[:KILL_PAIRED_SESSIONS]) < INACTIVE_LOTS:
            return f"(d) fewer than {INACTIVE_LOTS} lots in the first {KILL_PAIRED_SESSIONS} paired sessions"
        if not passed:
            return f"(c) {KILL_PAIRED_SESSIONS} paired sessions without a pass"
    return None


def _evaluate_one(conn: sqlite3.Connection, arm_id: str, control_id: str, tier: str,
                  control_rows: Mapping[tuple[str, str], _Row]) -> ArmResult:
    """Everything about one arm that needs no other arm. The Holm test and the label come after, in :func:`arm_results`."""
    version, arm_rows = _rows(conn, arm_id)
    if version is None:
        return ArmResult(arm_id, control_id, tier, registered=False,
                         label=f"no session of {arm_id} in the loop database (not registered, or not yet replayed)")
    tiers = sorted({t for t, _day in arm_rows})
    hashes = {r.rule_hash for r in arm_rows.values() if r.rule_hash}
    result = ArmResult(arm_id, control_id, tier, registered=True,
                       rule_hash=next(iter(hashes)) if len(hashes) == 1 else None,
                       other_tiers=tuple(t for t in tiers if t != tier))
    result.pairs, result.not_paired, result.unknown_net = _pairs(arm_rows, control_rows, tier)
    result.paired = len(result.pairs)
    if not result.pairs:
        return result
    diffs = [p.difference for p in result.pairs]
    result.arm_mean_net = _mean([p.arm_net for p in result.pairs])
    result.control_mean_net = _mean([p.control_net for p in result.pairs])
    result.mean_difference = _mean(diffs)
    result.without_best = _mean(sorted(diffs)[:-1]) if len(diffs) > 1 else None
    result.mean_paired_s = _mean([p.paired_s for p in result.pairs if p.paired_s is not None])
    result.mean_paired_r = _mean([p.paired_r for p in result.pairs if p.paired_r is not None])
    result.arm_lots = _closed_lots(conn, arm_id, version, tier, [p.day for p in result.pairs])
    if result.paired >= MIN_PAIRED_SESSIONS:
        try:
            result.p = stats.decision_p(diffs, resamples=RESAMPLES, seed=seed_for(result.rule_hash or arm_id)).p
        except stats.StatsRefused as exc:
            result.p_note = f"no p: {exc}"
    return result


def _pass_tests(r: ArmResult) -> dict[str, bool]:
    """The five parts of the pass rule, in the pre-registration's order. An unknown figure fails its test."""
    return {
        "at least 30 paired sessions and 30 closed lots": (
            r.paired >= MIN_PAIRED_SESSIONS and r.arm_lots is not None and r.arm_lots >= MIN_ARM_LOTS),
        "Holm-adjusted p at most 0.05": r.holm_p is not None and r.holm_p <= HOLM_ALPHA,
        "arm's own mean net above 0": r.arm_mean_net is not None and r.arm_mean_net > _EPS,
        "vs arm S and vs arm R above 0": (
            r.mean_paired_s is not None and r.mean_paired_s > _EPS
            and r.mean_paired_r is not None and r.mean_paired_r > _EPS),
        "mean difference above 0 without the best session": r.without_best is not None and r.without_best > _EPS,
    }


def arm_results(db_path: str | Path | None, arms: Sequence[str] = ARM_IDS, control: str = CONTROL_ID, *,
                tier: str = JUDGING_TIER, family_k: int = FAMILY_K) -> list[ArmResult] | str:
    """The reading of each arm, or one sentence when the database cannot be read (never raises).

    Holm is taken over the FIXED family of ``family_k`` arms: an arm with no p stays in it as a p of 1, so a family of
    two never reads as a family of one."""
    if db_path is None or not Path(db_path).is_file():
        return "no loop database, so no arm result (the nightly loop has not run, or is not installed)"
    try:
        conn = sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        return f"the loop database could not be read ({type(exc).__name__})"
    try:
        conn.execute("PRAGMA query_only=ON")
        _control_version, control_rows = _rows(conn, control)
        results = [_evaluate_one(conn, arm, control, tier, control_rows) for arm in arms]
        family: dict[str, float | None] = {r.arm_id: r.p for r in results}
        for pad in range(max(0, family_k - len(family))):     # the family size is never reduced
            family[f"(arm {len(family) + pad + 1} of the family, not read)"] = None
        adjusted = stats.holm_adjust(family)
        for r in results:
            if not r.registered:
                continue
            r.holm_p = adjusted.get(r.arm_id)
            retired = _retired_by_the_loop(conn, r.arm_id, _newest_version(conn, r.arm_id))
            if r.paired < MIN_PAIRED_SESSIONS:
                r.label = f"INSUFFICIENT ({r.paired} of {MIN_PAIRED_SESSIONS} paired judged sessions)"
                r.kill = _kill([], None, retired, False) if retired else None
                continue
            r.tests = _pass_tests(r)
            passed = all(r.tests.values())
            r.kill = _kill(r.pairs, r.arm_lots, retired, passed)
            r.label = ("STOPPED" if r.kill else "PASS (a hypothesis of kind S; changes nothing live)" if passed
                       else "UNDECIDED")
        return results
    except sqlite3.Error as exc:
        return f"the loop database could not be read ({type(exc).__name__})"
    finally:
        conn.close()


# -------------------------------------------------------------------------- the text
def _money(value: float | None) -> str:
    return "unknown" if value is None else f"{'+' if value >= 0 else '-'}${abs(value):,.2f}"


def _yes(ok: bool) -> str:
    return "yes" if ok else "no"


def report_lines(db_path: str | Path | None, arms: Sequence[str] = ARM_IDS, control: str = CONTROL_ID, *,
                 tier: str = JUDGING_TIER) -> list[str]:
    """The text of the reader: one block per arm. Under 30 paired sessions only the count is shown."""
    head = "Opening-drive arms against opening_drive@base (pre-registered rule, label only)"
    got = arm_results(db_path, arms, control, tier=tier)
    if isinstance(got, str):
        return [f"{head}: {got}."]
    out = [f"{head} [{tier}]; family K = {FAMILY_K}, Holm."]
    for r in got:
        if not r.registered:
            out.append(f"{r.arm_id}: {r.label}.")
            continue
        out.append(f"{r.arm_id} against {r.control_id}: {r.label}.")
        out.append(f"  - {r.paired} paired judged session(s); {r.not_paired} not paired (one of the two not judged or "
                   f"absent); {r.unknown_net} left out for an unknown net (not zero).")
        if r.other_tiers:
            out.append(f"  - other tiers present and not read here (tiers are never blended): {', '.join(r.other_tiers)}.")
        if r.paired < MIN_PAIRED_SESSIONS:
            out.append(f"  - Under {MIN_PAIRED_SESSIONS} paired sessions every figure is insufficient: no p, no test, no "
                       "verdict word.")
            if r.kill:
                out.append(f"  - Kill rule: {r.kill}. Stop reading this arm; write \"not shown\".")
            continue
        out.append(f"  - Mean net a judged session: arm {_money(r.arm_mean_net)}, control {_money(r.control_mean_net)}; "
                   f"mean difference {_money(r.mean_difference)}; without the best session {_money(r.without_best)}.")
        out.append(f"  - Closed lots of the arm on those sessions: {'unknown' if r.arm_lots is None else r.arm_lots}; "
                   f"vs arm S {_money(r.mean_paired_s)}, vs arm R {_money(r.mean_paired_r)} (the loop's matched random arms).")
        if r.p is None:
            out.append(f"  - p: {r.p_note or 'not computed'}.")
        else:
            out.append(f"  - One-sided bootstrap-t p {r.p:.5f}; Holm-adjusted over K = {FAMILY_K}: "
                       f"{'unknown' if r.holm_p is None else f'{r.holm_p:.5f}'}.")
        out.append("  - Pass rule (all five): " + "; ".join(f"{name}: {_yes(ok)}" for name, ok in r.tests.items()) + ".")
        if r.kill:
            out.append(f"  - Kill rule: {r.kill}. Stop reading this arm; write \"not shown\".")
    out.append("A pass is a hypothesis of kind S, never SUPPORTED. Nothing here changes a setting or an order.")
    return out


# ------------------------------------------------------------------- the freeze
def freeze_difference(root: str | Path, arm_id: str, control_id: str = CONTROL_ID) -> str | None:
    """Whether the arm and the control were registered under the same frozen configuration, read from the registry.

    ``None`` when the hashed part of both freezes (``values`` and ``declared``) is equal. Otherwise a sentence naming the keys
    that differ, or saying a file is missing: registered on different days, the arm and the control can differ in more than
    one field (brief, risk 5). Read only."""
    from tbot.shadow_learning.rules import store

    try:
        found = {r.rule.rule_id: r.rule for r in store.registered_rules(root)}
    except Exception as exc:                                  # a damaged registry is a finding, not a crash
        return f"the registry could not be read ({type(exc).__name__}); the freezes were not compared"
    missing = [i for i in (arm_id, control_id) if i not in found]
    if missing:
        return f"not registered: {', '.join(missing)}; the freezes were not compared"
    a, c = found[arm_id].data.get("frozen_config") or {}, found[control_id].data.get("frozen_config") or {}
    diff: list[str] = []
    for part in ("values", "declared"):
        left, right = a.get(part) or {}, c.get(part) or {}
        diff += [f"{part}.{key}" for key in sorted(set(left) | set(right)) if left.get(key, _MISSING) != right.get(key, _MISSING)]
    if not diff:
        return None
    shown = ", ".join(diff[:8]) + (f" and {len(diff) - 8} more" if len(diff) > 8 else "")
    return f"the arm and the control were registered under different freezes ({shown}): it is not a one-field test"
