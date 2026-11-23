"""The paired reader of the opening-drive shadow arms (22 Nov 2026; fix round 1 the same day).

The nightly learning loop replays each registered rule and judges it against matched random arms. It does not compare a
rule with its own control copy, and for the opening-drive arms that comparison IS the question: does one change to the
drive's entry make more money per judged session than the unchanged drive (``opening_drive@base``)? This module reads the
loop's own database, **read only** (``mode=ro`` and ``query_only``), and computes the pre-registered test of
``docs/research/opening-drive-arms-preregistration-2026-11-22.md`` for each arm: the paired difference ``D_t`` per judged
session, the studentised bootstrap-t p of the loop's own statistic (``stats.decision_p``), Holm over the family fixed at the
commit, the five-part pass rule and the kill rules.

**Exactly two looks.** The rule is read at the 30th and at the 60th paired judged session and at no other time. Each look reads the
FIRST 30 (or 60) paired sessions, so a later session cannot change a look. The one-sided p must be at most 0.025 at each look
(Holm over the K arms at that look); two looks at 0.025 keep the family error under 0.05. Under 30 sessions every figure reads
``INSUFFICIENT``; between the looks the reader prints the look-1 figures and "between looks: not judged"; after the 60th session
the later sessions are not read for a verdict. Kill (c) is judged at the looks only: no pass at look 1 and none at look 2. A pass
is a hypothesis of kind S, never SUPPORTED (no reviewed always-valid p-value exists).

**It refuses what it cannot identify.** It prints the version and the rule hash it read for each arm and for the control and
compares them with the pre-registered ones (:data:`PREREGISTERED`): a version or a hash that differs is REFUSED, and so are rows
that carry no hash or two. There is no fallback seed. It checks ``meta.schema_version`` of the loop database. With the registry
(read only) it checks that the control and the arm were registered under ONE freeze, that the registered blocks are the
pre-registered ones, and that the registered arm differs from the registered control in one field (the freeze stripped first); the
same one-field check runs on the files in the repository. With no registry every label says ``UNCHECKED FREEZE``.

**The unit** is a paired judged session: ``session_result.judged = 1`` for the arm AND for the control, the same tier and the
same ``session_date``, on the newest version of each rule. A session that is not judged for both is out for both. Tiers are
never blended: only the loop's judging tier is evaluated, and any other tier present is named and left out. **The net of a
session** is ``session_result.net``. A judged session where the rule opened no lot and carried nothing counts as **0.00**
(the arm made no money on a day the control may have traded: dropping it would hide exactly that). A judged row with no
stored net and a lot or a carry is unknown, not zero: the session is left out and counted.

It writes nothing: no file, no row, no setting. It is not loaded by the bot (``tests/test_od_arms_cannot_reach_the_live_desk.py``).
Not claimed: any edge. A pass here changes nothing live; the next step is the operator's own decision.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from tbot.shadow_learning.rules import schema, stats
from tbot.shadow_learning.rules.adapters import JUDGING_TIER
from tbot.shadow_learning.rules.research.loop_db import SCHEMA_VERSION as LOOP_DB_SCHEMA_VERSION

__all__ = [
    "ALLOWED_DIFFERENCE_PATHS", "ARM_IDS", "CONTROL_ID", "FAMILY_K", "HEADER_FIELDS", "INACTIVE_LOTS",
    "KILL_PAIRED_SESSIONS", "LOOK_ALPHA", "LOOK_SESSIONS", "MIN_ARM_LOTS", "MIN_PAIRED_SESSIONS", "PREREGISTERED",
    "RESAMPLES", "RULE_FILES", "SEED_PREFIX", "ArmResult", "Expected", "Identity", "LookResult", "Pair", "arm_results",
    "blocks_sha256", "field_differences", "freeze_difference", "one_field_problem", "report_lines", "seed_for",
    "strip_freeze",
]

CONTROL_ID = "opening_drive@base"
"""The unchanged drive every arm is read against."""
ARM_IDS: tuple[str, ...] = ("opening_drive@adx20", "opening_drive@inverse")
"""The family fixed in the pre-registration: the ADX arm and the fade arm (NEW version 2 of ``opening_drive@inverse``,
registered with the control and the ADX arm under one freeze). **K = 2.** A third arm is a new pre-registration with a new
trial."""
FAMILY_K = len(ARM_IDS)

LOOK_SESSIONS = (30, 60)
"""The two looks: the 30th and the 60th paired judged session, and no other time."""
LOOK_ALPHA = 0.025
"""The one-sided level at each look (Holm over the K arms at that look): two looks of 0.025 keep the family error under 0.05."""
MIN_PAIRED_SESSIONS = LOOK_SESSIONS[0]
"""The floor of every figure: under it, "insufficient" (CLAUDE.md section 5)."""
KILL_PAIRED_SESSIONS = LOOK_SESSIONS[1]
"""The second look, and the last session read for a verdict."""
MIN_ARM_LOTS = 30
"""Closed lots of the arm in the paired sessions of a look, the second half of the first pass test."""
INACTIVE_LOTS = 15
"""Kill (d): fewer than this many lots of the arm in the 60 paired sessions."""
RESAMPLES = 20_000
"""The loop's own S6 count (``stats.S6_RESAMPLES``); a test holds the two equal."""
SEED_PREFIX = "od-arms-v1|"

HEADER_FIELDS = ("rule_id", "hypothesis", "stated_reason", "status_wanted", "vocabulary", "version", "parent")
"""The fields of a rule file that may differ between an arm and its control. ``vocabulary`` follows the feature an arm uses;
``version`` and ``parent`` say which version of a registered rule a file is."""
ALLOWED_DIFFERENCE_PATHS = ("entry.conditions", "instrument.side", "entry.direction")
"""The one field an arm may change: an added entry condition, the side, or the direction. Never two, never an exit, a
window, a band or a risk number (every past change to the drive was a bundle, and a bundle teaches nothing)."""

_EPS = 1e-12
_MISSING = object()


# ---------------------------------------------------------------- what the pre-registration pins
@dataclass(frozen=True)
class Expected:
    """What the pre-registration says the registered rule is.

    ``rule_hash`` is the registered rule hash the tool computes from the pre-registered file under the freeze of 22 Nov 2026
    (``tests/fixtures/od_arms_freeze_2026_11_22.json``); ``blocks_sha256`` is the hash of the rule's blocks alone, which does not
    move with the freeze."""

    version: int
    rule_hash: str
    blocks_sha256: str


PREREGISTERED: Mapping[str, Expected] = MappingProxyType({
    "opening_drive@base": Expected(
        1, "d4241b6e12d42ae86fdc4b42e48ffa87cb0d143b6035d01e35d47a7a8cb79f96",
        "1c945c34a231cec30e4220c91a236b32ce77e639d2011615ea2cb6c68ffc5670"),
    "opening_drive@adx20": Expected(
        1, "96260d771aef5eb9a7f37bd13a21e3668da95b1950344b77c9e2831cc96a7efc",
        "9c394d9e5b5caee01df9baa3a2947af65b04779f627b16f749cdb7faf6866a06"),
    "opening_drive@inverse": Expected(
        2, "9f9caa003352918d6ee4d1087f45a9b7c15aa57d16777bf1ae2b5b36e6bfff23",
        "8012c02fcce0a3596a93a6013bf1ff0f58c11059418c786b302041b9d3526f5f"),
})
"""The registered identity of the three rules (the pre-registration's JSON block holds the same values; a test holds the two
equal and recomputes each from the files). If the freeze at registration differs from the one of 22 Nov the registered hashes
differ and the reader refuses them: the pins are then replaced by a visible, tested addendum, not by this reader."""

RULE_FILES: Mapping[str, str] = MappingProxyType({
    "opening_drive@base": "rules/seed/opening_drive@base.json",
    "opening_drive@adx20": "rules/seed/opening_drive@adx20.json",
    "opening_drive@inverse": "rules/versions/opening_drive@inverse.json",
})
"""The files in the repository that are registered, relative to the repository root."""


# --------------------------------------------------------------------------- the seed
def seed_for(rule_hash: str, look: int) -> int:
    """The bootstrap seed of one arm at one look: the first FOUR bytes of SHA-256 of
    ``"od-arms-v1|" + the arm's registered rule hash + "|" + the look``.

    The brief said "first 8 bytes"; ``stats.decision_p`` refuses a seed of 2**32 or more (``stats._MAX_SEED``), and the
    loop's own ``gates.seed_for`` takes four bytes, so this does too. The same series always gets the same p. There is no
    fallback: a reader that has no hash has no seed and no p."""
    digest = hashlib.sha256(f"{SEED_PREFIX}{rule_hash}|{look}".encode()).digest()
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


def strip_freeze(rule: Mapping[str, Any]) -> dict[str, Any]:
    """A copy of a rule without its ``frozen_config``. A registered file carries the freeze the seed does not; the freeze is the
    freeze check's business and is not a field of the arm."""
    return {key: value for key, value in rule.items() if key != "frozen_config"}


def blocks_sha256(rule: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON of the vocabulary, the entry, the instrument, the exit and the risk of a rule: the part of
    ``schema.rule_hash`` that does not depend on the freeze."""
    body = {key: rule.get(key) for key in ("vocabulary", "entry", "instrument", "exit", "risk")}
    return hashlib.sha256(schema.canonical_json(body).encode("utf-8")).hexdigest()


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


# ------------------------------------------------------------------------- identity
@dataclass(frozen=True)
class Identity:
    """Which rule, version and hash the reader read, and whether that is the pre-registered one.

    ``problems`` is empty when the identity is as pre-registered (or when there is no pre-registration to compare with:
    ``expected`` is ``None`` then and the label says ``UNCHECKED IDENTITY``)."""

    rule_id: str
    version: int | None
    rule_hash: str | None
    expected: Expected | None
    problems: tuple[str, ...] = ()

    def describe(self) -> str:
        read = f"version {self.version}, rule hash {self.rule_hash or 'unknown'}"
        if self.expected is None:
            return f"{read}; no pre-registered identity for this rule: UNCHECKED IDENTITY"
        pinned = f"version {self.expected.version}, rule hash {self.expected.rule_hash}"
        if self.problems:
            return f"{read}; pre-registered: {pinned}; " + "; ".join(self.problems)
        return f"{read}; pre-registered: {pinned}: identity as pre-registered"


def _identity(rule_id: str, version: int | None, rows: Mapping[tuple[str, str], _Row], expected: Expected | None) -> Identity:
    hashes = {r.rule_hash for r in rows.values() if r.rule_hash}
    problems: list[str] = []
    if not hashes:
        problems.append("the rows carry no rule hash")
    elif len(hashes) > 1:
        problems.append("the rows of this version carry more than one rule hash")
    read_hash = next(iter(hashes)) if len(hashes) == 1 else None
    if expected is not None and version is not None:
        if version != expected.version:
            problems.append(f"the newest version in the database is {version}; the pre-registration names version "
                            f"{expected.version}")
        elif read_hash is not None and read_hash != expected.rule_hash:
            problems.append("rule hash differs from the pre-registered hash")
    return Identity(rule_id, version, read_hash, expected, tuple(problems))


# ------------------------------------------------------------------------- the registry
@dataclass(frozen=True)
class _Registry:
    rules: Mapping[tuple[str, int, str], dict[str, Any]]
    error: str | None = None

    def pick(self, rule_id: str, version: int | None, rule_hash: str | None) -> dict[str, Any] | None:
        """The registered rule: the exact ``(id, version, hash)``, or, with no version asked, the newest version of the id."""
        if version is not None and rule_hash is not None:
            return self.rules.get((rule_id, version, rule_hash))
        found = [(v, h) for (i, v, h) in self.rules if i == rule_id and (version is None or v == version)]
        return self.rules[(rule_id, *max(found))] if found else None


def _load_registry(root: str | Path | None) -> _Registry:
    """The registered rules under ``root`` (read only), or why they cannot be read."""
    if root is None:
        return _Registry({}, "no registry was given")
    path = Path(root)
    if not path.is_dir():
        return _Registry({}, f"no registry at {path}")
    from tbot.shadow_learning.rules import store

    try:
        rules = {(r.rule.rule_id, r.rule.version, r.rule.rule_hash): dict(r.rule.data) for r in store.registered_rules(path)}
    except Exception as exc:                                  # a damaged registry is a finding, not a crash
        return _Registry({}, f"the registry could not be read ({type(exc).__name__})")
    return _Registry(rules)


def _freeze_text(arm: Mapping[str, Any], control: Mapping[str, Any]) -> str | None:
    """``None`` when the hashed part of both freezes (``values`` and ``declared``) is equal, else the keys that differ."""
    a, c = arm.get("frozen_config") or {}, control.get("frozen_config") or {}
    diff: list[str] = []
    for part in ("values", "declared"):
        left, right = a.get(part) or {}, c.get(part) or {}
        diff += [f"{part}.{key}" for key in sorted(set(left) | set(right)) if left.get(key, _MISSING) != right.get(key, _MISSING)]
    if not diff:
        return None
    shown = ", ".join(diff[:8]) + (f" and {len(diff) - 8} more" if len(diff) > 8 else "")
    return f"the arm and the control were registered under different freezes ({shown}): it is not a one-field test"


def freeze_difference(root: str | Path, arm_id: str, control_id: str = CONTROL_ID, *, arm_version: int | None = None,
                      control_version: int | None = None) -> str | None:
    """Whether the arm and the control were registered under the same frozen configuration, read from the registry.

    ``None`` when the hashed part of both freezes (``values`` and ``declared``) is equal. Otherwise a sentence naming the keys
    that differ, or saying a file is missing or the registry unreadable: registered on different days, the arm and the control
    can differ in more than one field. With no version asked, the newest version of each id is read. Read only."""
    registry = _load_registry(root)
    if registry.error:
        return f"{registry.error}; the freezes were not compared"
    arm, control = registry.pick(arm_id, arm_version, None), registry.pick(control_id, control_version, None)
    missing = [i for i, found in ((arm_id, arm), (control_id, control)) if found is None]
    if missing:
        return f"not registered: {', '.join(missing)}; the freezes were not compared"
    return _freeze_text(arm, control)


# --------------------------------------------------------------------------- results
@dataclass
class LookResult:
    """The pre-registered reading of one arm at one look (the first ``look`` paired judged sessions)."""

    look: int
    paired: int
    arm_mean_net: float | None = None
    control_mean_net: float | None = None
    mean_difference: float | None = None
    without_best: float | None = None
    arm_lots: int | None = None
    mean_paired_s: float | None = None
    mean_paired_r: float | None = None
    p: float | None = None
    p_note: str | None = None
    holm_p: float | None = None
    tests: dict[str, bool] = field(default_factory=dict)
    passed: bool = False
    kill: str | None = None


@dataclass
class ArmResult:
    """The pre-registered reading of one arm against the control, in one tier."""

    arm_id: str
    control_id: str
    tier: str
    registered: bool
    identity: Identity | None = None
    control_identity: Identity | None = None
    check_lines: list[str] = field(default_factory=list)
    refused: bool = False
    unchecked_freeze: bool = False
    paired: int = 0
    not_paired: int = 0
    unknown_net: int = 0
    arm_mean_net: float | None = None
    control_mean_net: float | None = None
    mean_difference: float | None = None
    without_best: float | None = None
    looks: list[LookResult] = field(default_factory=list)
    label: str = ""
    kill: str | None = None
    other_tiers: tuple[str, ...] = ()
    pairs: list[Pair] = field(default_factory=list, repr=False)


def _pass_tests(look: LookResult) -> dict[str, bool]:
    """The five parts of the pass rule at a look, in the pre-registration's order. An unknown figure fails its test."""
    return {
        "at least 30 paired sessions and 30 closed lots": (
            look.paired >= look.look and look.arm_lots is not None and look.arm_lots >= MIN_ARM_LOTS),
        "Holm-adjusted p at most 0.025 at this look": look.holm_p is not None and look.holm_p <= LOOK_ALPHA,
        "arm's own mean net above 0": look.arm_mean_net is not None and look.arm_mean_net > _EPS,
        "vs arm S and vs arm R above 0": (
            look.mean_paired_s is not None and look.mean_paired_s > _EPS
            and look.mean_paired_r is not None and look.mean_paired_r > _EPS),
        "mean difference above 0 without the best session": look.without_best is not None and look.without_best > _EPS,
    }


def _kill_look_one(pairs: Sequence[Pair]) -> str | None:
    """Kill (a), judged at the 30th paired session on the first 30: the mean difference or the arm's own mean net at or below
    zero."""
    first = pairs[:LOOK_SESSIONS[0]]
    mean_d = _mean([p.difference for p in first])
    mean_a = _mean([p.arm_net for p in first])
    if mean_d is not None and mean_d <= _EPS:
        return "(a) at the 30th paired session the mean difference was at or below zero"
    if mean_a is not None and mean_a <= _EPS:
        return "(a) at the 30th paired session the arm's own mean net was at or below zero"
    return None


def _kill_look_two(pairs: Sequence[Pair], *, passed_before: bool) -> str | None:
    """Kills (d) and (c), judged at the 60th paired session on the first 60. (d): fewer than 15 lots in them. (c): no pass at
    look 1 and none at look 2 (``passed_before`` says look 1 passed; the caller says look 2 did not)."""
    if sum(p.arm_lots for p in pairs[:LOOK_SESSIONS[1]]) < INACTIVE_LOTS:
        return f"(d) fewer than {INACTIVE_LOTS} lots in the first {LOOK_SESSIONS[1]} paired sessions"
    if not passed_before:
        return f"(c) no pass at the {LOOK_SESSIONS[0]}th or at the {LOOK_SESSIONS[1]}th paired session"
    return None


def _figures(conn: sqlite3.Connection, arm_id: str, version: int | None, tier: str, pairs: Sequence[Pair], look: int,
             rule_hash: str | None) -> LookResult:
    """Everything about one arm at one look that needs no other arm. The Holm test comes after, in :func:`arm_results`."""
    first = list(pairs[:look])
    diffs = [p.difference for p in first]
    figures = LookResult(
        look=look, paired=len(first),
        arm_mean_net=_mean([p.arm_net for p in first]), control_mean_net=_mean([p.control_net for p in first]),
        mean_difference=_mean(diffs), without_best=_mean(sorted(diffs)[:-1]) if len(diffs) > 1 else None,
        mean_paired_s=_mean([p.paired_s for p in first if p.paired_s is not None]),
        mean_paired_r=_mean([p.paired_r for p in first if p.paired_r is not None]),
        arm_lots=_closed_lots(conn, arm_id, version, tier, [p.day for p in first]))
    if rule_hash is None:
        figures.p_note = "no p: the arm has no single rule hash to seed the bootstrap with"
        return figures
    try:
        figures.p = stats.decision_p(diffs, resamples=RESAMPLES, seed=seed_for(rule_hash, look)).p
    except stats.StatsRefused as exc:
        figures.p_note = f"no p: {exc}"
    return figures


def _check_files(arm: Identity, control: Identity, registry: _Registry, rules_root: str | Path | None,
                 repo_root: Path | None) -> tuple[list[str], list[str], bool]:
    """The lines of the freeze, blocks and one-field checks of one arm, the problems that refuse it, and whether the freeze was
    left unchecked."""
    lines: list[str] = []
    problems: list[str] = []
    unchecked = False
    arm_file = registry.pick(arm.rule_id, arm.version, arm.rule_hash) if arm.rule_hash else None
    control_file = registry.pick(control.rule_id, control.version, control.rule_hash) if control.rule_hash else None
    if registry.error:
        unchecked = True
        lines.append(f"  - UNCHECKED FREEZE: {registry.error}; the freeze, the blocks and the registered files were not checked.")
    elif arm_file is None or control_file is None:
        unchecked = True
        lines.append("  - UNCHECKED FREEZE: the rule read is not in the registry (the rule hash of the rows is not a registered "
                     "file); the freeze, the blocks and the registered files were not checked.")
    else:
        said = freeze_difference(rules_root, arm.rule_id, control.rule_id, arm_version=arm.version,
                                 control_version=control.version) if rules_root is not None else None
        if said is None:
            lines.append("  - Freeze: registered under the same freeze as the control.")
        else:
            lines.append(f"  - FREEZE DIFFERS: {said}.")
            problems.append("the arm was registered under another freeze than the control: it is not a one-field test")
        if arm.expected is not None:
            have = blocks_sha256(arm_file)
            if have == arm.expected.blocks_sha256:
                lines.append("  - Blocks: the registered blocks are the pre-registered ones.")
            else:
                lines.append(f"  - Blocks DIFFER from the pre-registered ones (registered {have}, pre-registered "
                             f"{arm.expected.blocks_sha256}).")
                problems.append("the registered blocks differ from the pre-registered ones")
        said = one_field_problem(strip_freeze(arm_file), strip_freeze(control_file))
        if said is None:
            lines.append("  - One field (registered files): ok.")
        else:
            lines.append(f"  - One field (registered files): {said}.")
            problems.append(said)
    named = RULE_FILES.get(arm.rule_id)
    if repo_root is None or named is None:
        lines.append("  - One field (repository files): not checked.")
    else:
        try:
            repo_arm = json.loads((Path(repo_root) / named).read_text(encoding="utf-8"))
            repo_control = json.loads((Path(repo_root) / RULE_FILES[control.rule_id]).read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            lines.append("  - One field (repository files): not checked (a file could not be read).")
        else:
            said = one_field_problem(repo_arm, repo_control)
            if said is None:
                lines.append("  - One field (repository files): ok.")
            else:
                lines.append(f"  - One field (repository files): {said}.")
                problems.append(said)
    return lines, problems, unchecked


def _label(result: ArmResult, retired: str | None) -> str:
    n = result.paired
    if n < MIN_PAIRED_SESSIONS:
        return f"INSUFFICIENT ({n} of {MIN_PAIRED_SESSIONS} paired judged sessions)"
    first = result.looks[0]
    if result.kill:
        return "STOPPED"
    if n < LOOK_SESSIONS[1]:
        state = ("PASS (a hypothesis of kind S; changes nothing live)" if first.passed else "NOT PASSED")
        return f"LOOK 1: {state}. Between looks: not judged."
    if first.passed:
        return "PASS at look 1 (a hypothesis of kind S; changes nothing live)"
    if result.looks[1].passed:
        return "PASS at look 2 (a hypothesis of kind S; changes nothing live)"
    return "NOT PASSED"


def arm_results(db_path: str | Path | None, arms: Sequence[str] = ARM_IDS, control: str = CONTROL_ID, *,
                tier: str = JUDGING_TIER, family_k: int = FAMILY_K, expected: Mapping[str, Expected] | None = None,
                rules_root: str | Path | None = None, repo_root: str | Path | None = None) -> list[ArmResult] | str:
    """The reading of each arm, or one sentence when the database cannot be read (never raises).

    ``expected`` is the pre-registered identity of each rule (default :data:`PREREGISTERED`); a rule it does not name is read with
    the label ``UNCHECKED IDENTITY``. ``rules_root`` is the registry (read only): without it every label says ``UNCHECKED
    FREEZE``. ``repo_root`` is the repository, for the one-field check of the files in it. Holm is taken over the FIXED family of
    ``family_k`` arms at each look: an arm with no p stays in it as a p of 1."""
    pinned = PREREGISTERED if expected is None else expected
    if db_path is None or not Path(db_path).is_file():
        return "no loop database, so no arm result (the nightly loop has not run, or is not installed)"
    try:
        conn = sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        return f"the loop database could not be read ({type(exc).__name__})"
    try:
        conn.execute("PRAGMA query_only=ON")
        meta = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        found = None if meta is None else meta[0]
        if found != LOOP_DB_SCHEMA_VERSION:
            return (f"the loop database is schema version {found!r}, and this reader reads {LOOP_DB_SCHEMA_VERSION!r}: "
                    "no arm result")
        registry = _load_registry(rules_root)
        repo = None if repo_root is None else Path(repo_root)
        control_version, control_rows = _rows(conn, control)
        control_identity = (_identity(control, control_version, control_rows, pinned.get(control))
                            if control_version is not None else None)
        results = [_start_one(conn, arm, control, tier, control_rows, control_identity, pinned, registry, rules_root, repo)
                   for arm in arms]
        _holm_at_each_look(results, family_k)
        for r in results:
            _finish_one(conn, r)
        return results
    except sqlite3.Error as exc:
        return f"the loop database could not be read ({type(exc).__name__})"
    finally:
        conn.close()


def _start_one(conn: sqlite3.Connection, arm_id: str, control_id: str, tier: str,
               control_rows: Mapping[tuple[str, str], _Row], control_identity: Identity | None,
               pinned: Mapping[str, Expected], registry: _Registry, rules_root: str | Path | None,
               repo_root: Path | None) -> ArmResult:
    """The identity, the checks, the pairs and the figures of each look of one arm. The Holm test and the label come after."""
    version, arm_rows = _rows(conn, arm_id)
    if version is None:
        return ArmResult(arm_id, control_id, tier, registered=False,
                         label=f"no session of {arm_id} in the loop database (not registered, or not yet replayed)")
    identity = _identity(arm_id, version, arm_rows, pinned.get(arm_id))
    result = ArmResult(arm_id, control_id, tier, registered=True, identity=identity, control_identity=control_identity,
                       other_tiers=tuple(sorted({t for t, _day in arm_rows} - {tier})))
    refusals = list(identity.problems)
    if control_identity is not None:
        if control_identity.problems:
            refusals.append(f"the control {control_id} is not the pre-registered one ({'; '.join(control_identity.problems)})")
        result.check_lines, problems, result.unchecked_freeze = _check_files(identity, control_identity, registry,
                                                                              rules_root, repo_root)
        refusals += problems
    if refusals:
        result.refused = True
        result.label = "REFUSED: " + "; ".join(refusals)
        return result
    result.pairs, result.not_paired, result.unknown_net = _pairs(arm_rows, control_rows, tier)
    result.paired = len(result.pairs)
    if result.pairs:
        diffs = [p.difference for p in result.pairs]
        result.arm_mean_net = _mean([p.arm_net for p in result.pairs])
        result.control_mean_net = _mean([p.control_net for p in result.pairs])
        result.mean_difference = _mean(diffs)
        result.without_best = _mean(sorted(diffs)[:-1]) if len(diffs) > 1 else None
    for look in LOOK_SESSIONS:
        if result.paired >= look:
            result.looks.append(_figures(conn, arm_id, version, tier, result.pairs, look, identity.rule_hash))
    return result


def _holm_at_each_look(results: Sequence[ArmResult], family_k: int) -> None:
    """Holm over the fixed family of ``family_k`` arms at each look: an arm with no p at that look stays in the family as a
    p of 1."""
    for index in range(len(LOOK_SESSIONS)):
        family: dict[str, float | None] = {}
        for r in results:
            read = r.registered and not r.refused and index < len(r.looks)
            family[r.arm_id] = r.looks[index].p if read else None
        for pad in range(max(0, family_k - len(family))):      # the family size is never reduced
            family[f"(arm {len(family) + pad + 1} of the family, not read)"] = None
        adjusted = stats.holm_adjust(family)
        for r in results:
            if r.registered and not r.refused and index < len(r.looks):
                r.looks[index].holm_p = adjusted.get(r.arm_id)


def _finish_one(conn: sqlite3.Connection, r: ArmResult) -> None:
    """The pass rule, the kills and the label of one arm, from the figures of its looks."""
    if not r.registered or r.refused:
        return
    assert r.identity is not None
    for look in r.looks:
        look.tests = _pass_tests(look)
        look.passed = all(look.tests.values())
    if r.looks:
        r.looks[0].kill = _kill_look_one(r.pairs)
    if len(r.looks) == 2 and not r.looks[1].passed:
        r.looks[1].kill = _kill_look_two(r.pairs, passed_before=r.looks[0].passed)
    retired = _retired_by_the_loop(conn, r.arm_id, r.identity.version)
    if r.looks and r.looks[0].kill:
        r.kill = r.looks[0].kill
    elif retired is not None:
        r.kill = f"(b) the loop retired the rule ({retired})"
    elif len(r.looks) == 2:
        r.kill = r.looks[1].kill
    suffix = (" [UNCHECKED FREEZE]" if r.unchecked_freeze else "") + (
        " [UNCHECKED IDENTITY]" if r.identity.expected is None else "")
    r.label = _label(r) + suffix


def _label(r: ArmResult) -> str:
    n = r.paired
    if n < MIN_PAIRED_SESSIONS:
        return f"INSUFFICIENT ({n} of {MIN_PAIRED_SESSIONS} paired judged sessions)"
    if r.kill:
        return "STOPPED"
    if n < LOOK_SESSIONS[1]:
        state = "PASS (a hypothesis of kind S; changes nothing live)" if r.looks[0].passed else "NOT PASSED"
        return f"LOOK 1: {state}. Between looks: not judged."
    if r.looks[0].passed:
        return "PASS at look 1 (a hypothesis of kind S; changes nothing live)"
    if r.looks[1].passed:
        return "PASS at look 2 (a hypothesis of kind S; changes nothing live)"
    return "NOT PASSED"


# -------------------------------------------------------------------------- the text
def _money(value: float | None) -> str:
    return "unknown" if value is None else f"{'+' if value >= 0 else '-'}${abs(value):,.2f}"


def _yes(ok: bool) -> str:
    return "yes" if ok else "no"


def _look_lines(look: LookResult, index: int) -> list[str]:
    out = [f"  - Look {index} (the first {look.look} paired judged sessions): mean net a session: arm "
           f"{_money(look.arm_mean_net)}, control {_money(look.control_mean_net)}; mean difference "
           f"{_money(look.mean_difference)}; without the best session {_money(look.without_best)}.",
           f"    Closed lots of the arm on those sessions: {'unknown' if look.arm_lots is None else look.arm_lots}; "
           f"vs arm S {_money(look.mean_paired_s)}, vs arm R {_money(look.mean_paired_r)} (the loop's matched random arms)."]
    if look.p is None:
        out.append(f"    p: {look.p_note or 'not computed'}.")
    else:
        out.append(f"    One-sided bootstrap-t p {look.p:.5f}; Holm-adjusted over K = {FAMILY_K}: "
                   f"{'unknown' if look.holm_p is None else f'{look.holm_p:.5f}'}.")
    out.append("    Pass rule (all five): " + "; ".join(f"{name}: {_yes(ok)}" for name, ok in look.tests.items()) + ".")
    if look.kill:
        out.append(f"    Kill rule: {look.kill}.")
    return out


def report_lines(db_path: str | Path | None, arms: Sequence[str] = ARM_IDS, control: str = CONTROL_ID, *,
                 tier: str = JUDGING_TIER, expected: Mapping[str, Expected] | None = None,
                 rules_root: str | Path | None = None, repo_root: str | Path | None = None) -> list[str]:
    """The text of the reader: the identity read, then one block per arm. Under 30 paired sessions only the count is shown."""
    head = "Opening-drive arms against opening_drive@base (pre-registered rule, label only)"
    got = arm_results(db_path, arms, control, tier=tier, expected=expected, rules_root=rules_root, repo_root=repo_root)
    if isinstance(got, str):
        return [f"{head}: {got}."]
    out = [f"{head} [{tier}]; family K = {FAMILY_K}; exactly two looks, at the {LOOK_SESSIONS[0]}th and the "
           f"{LOOK_SESSIONS[1]}th paired judged session, one-sided p at most {LOOK_ALPHA} at each look (Holm over the arms at each look)."]
    seen_control = next((r.control_identity for r in got if r.control_identity is not None), None)
    if seen_control is not None:
        out.append(f"Control {control}: {seen_control.describe()}.")
    for r in got:
        if not r.registered:
            out.append(f"{r.arm_id}: {r.label}.")
            continue
        out.append(f"{r.arm_id} against {r.control_id}: {r.label}.")
        if r.identity is not None:
            out.append(f"  - Read: {r.arm_id} {r.identity.describe()}.")
        out += r.check_lines
        if r.label.startswith("REFUSED"):
            out.append("  - Refused: no figure is judged.")
            continue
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
        for index, look in enumerate(r.looks, start=1):
            out += _look_lines(look, index)
        if r.paired < LOOK_SESSIONS[1]:
            out.append(f"  - Between looks: not judged ({r.paired} paired sessions so far; the next look is the "
                       f"{LOOK_SESSIONS[1]}th). The figures above are the first look's and cannot change.")
        elif r.paired > LOOK_SESSIONS[1]:
            out.append(f"  - Sessions after the {LOOK_SESSIONS[1]}th are not read for a verdict ({r.paired} paired so far).")
        if r.kill:
            out.append(f"  - Kill rule: {r.kill}. Stop reading this arm; write \"not shown\".")
    out.append("A pass is a hypothesis of kind S, never SUPPORTED. Nothing here changes a setting or an order.")
    return out
