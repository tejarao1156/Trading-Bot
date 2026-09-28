"""Group G5 (design docs/audit/DESIGN-controlled-replay.md, §7 and the
"G5 validation" row of §8's build table): validating the harness itself.

"It is trusted only if it reproduces reality" (§7 heading). This module
implements the nine checks V1-V9, the pre-registered tolerances they are
judged against (`tolerances.json`, committed before the first validation
run -- see `load_tolerances`), the fail-closed session gate ("A session
that fails V1-V5 or V7 is INVALID for comparison"), and the run-level gate
("If every session fails, the harness exits 2").

Like every other module in this package (`fill_oracle.py`'s docstring is
the canonical statement of the rule), this one never imports `tbot`: the
harness venv that runs the orchestrator has no `tbot` installed at all
(design H7). Comparisons against "what the live system recorded" -- the
ledger's `decision`/`fill` tables for V3/V5/V6, and the R-code/classifier
counts for V4 -- are therefore taken as plain, already-extracted values
(`inputs.LedgerRow`, or bare mappings), never read from a live connection
by this module. Building the reader that turns a `mode=ro` ledger copy
into those values is a different group's job; this module only judges
what it is handed, the same separation `compare.py` keeps between
`git log -S` (injected as `GitLogSearch`) and the attribution logic that
consumes its answer.

Each `check_v*` function returns one `CheckResult`: whether it passed, the
threshold it was judged against, and enough of the measured numbers to
explain why -- never a bare bool, because a report that only says PASS or
FAIL to a check this consequential is the shape of claim CLAUDE.md §8
("report what was measured") rules out.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from research.controlled_replay import compare, report, seams
from research.controlled_replay.fill_oracle import ReplayFill
from research.controlled_replay.inputs import DriveReading, LedgerRow, SummaryReading
from research.controlled_replay.report import RTHCycleRecord

__all__ = [
    "GATING_CHECKS",
    "CheckResult",
    "SessionValidation",
    "Tolerances",
    "TolerancesChangedAfterRun",
    "any_seam_missing",
    "assert_tolerances_unchanged",
    "check_result_from_jsonable",
    "check_result_to_jsonable",
    "check_v1_level_match",
    "check_v2_candidate_count",
    "check_v3_buy_match",
    "check_v4_refusal_counts",
    "check_v5_exit_match",
    "check_v6_fill_realism",
    "check_v7_drive_match",
    "check_v8_isolation",
    "check_v9_determinism",
    "harness_validated",
    "load_tolerances",
    "load_validation_report",
    "session_is_valid",
    "session_validation_from_jsonable",
    "session_validation_to_jsonable",
    "tolerances_hash",
    "write_validation_report",
]


# ---------------------------------------------------------------------------
# Tolerances: pre-registered, hashed, and immutable once a run has started
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Tolerances:
    """The parsed contents of `tolerances.json`, plus the hash of the exact
    bytes it was parsed from.

    `raw` keeps the whole parsed document (including the `gating_checks`
    list and every check's own sub-mapping) so a check function that needs
    a threshold this dataclass does not name explicitly still has
    somewhere to read it from, without this module having to grow a new
    typed field for every knob §7's table might one day add.
    """

    raw: Mapping[str, Any]
    source_hash: str
    gating_checks: tuple[str, ...]

    def __getitem__(self, check_id: str) -> Mapping[str, Any]:
        return self.raw[check_id]


def tolerances_hash(path: Path | str) -> str:
    """The sha256 of `tolerances.json`'s exact bytes -- what §7 means by
    "its hash is written into every report". Hashing the raw bytes, not a
    re-serialisation of the parsed JSON, so any change at all (including
    one that would round-trip to the same Python value, such as reordered
    keys or different whitespace) is caught.
    """
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_tolerances(path: Path | str) -> Tolerances:
    """Parse `tolerances.json` at `path` into a `Tolerances`, recording the
    hash of the bytes it was loaded from."""
    raw_bytes = Path(path).read_bytes()
    payload = json.loads(raw_bytes)
    gating = tuple(payload.get("gating_checks", ()))
    if not gating:
        raise ValueError(
            f"load_tolerances: {path!s} declares no gating_checks; "
            "a validation run with no fail-closed checks cannot be trusted"
        )
    return Tolerances(
        raw=payload,
        source_hash=hashlib.sha256(raw_bytes).hexdigest(),
        gating_checks=gating,
    )


class TolerancesChangedAfterRun(RuntimeError):
    """§7: "A change after a run voids the run
    (`test_the_tolerances_were_changed_after_the_run`)." Raised by
    `assert_tolerances_unchanged` when the file on disk no longer hashes to
    the value a report recorded when the run started.
    """


def assert_tolerances_unchanged(path: Path | str, recorded_hash: str) -> None:
    """Fail closed if `tolerances.json` was edited after `recorded_hash`
    was captured (typically at the start of a validation run, via
    `load_tolerances(path).source_hash`).

    This is deliberately a hash comparison against the file **on disk now**,
    not a comparison of two in-memory `Tolerances` objects: the whole point
    is to catch an edit that happened on disk between the run starting and
    this being called, which two objects already loaded into memory could
    never observe on their own.
    """
    current = tolerances_hash(path)
    if current != recorded_hash:
        raise TolerancesChangedAfterRun(
            f"tolerances.json changed after the run started: recorded "
            f"{recorded_hash!r}, now {current!r}. The run this hash came "
            f"from is void; rerun validation against the current file."
        )


# ---------------------------------------------------------------------------
# One check's answer
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One of V1-V9's verdicts, self-contained enough to explain itself in
    a report without the reader having to re-derive the arithmetic.

    `measured` is a plain, JSON-shaped mapping of whatever numbers the
    check computed (a pass rate, a recall/precision pair, a mean
    difference, ...); `threshold` is the sub-mapping of `tolerances.json`
    the check was judged against, so the two travel together and a report
    never has to say "it failed" without saying what it failed against.
    """

    check_id: str
    passed: bool
    measured: Mapping[str, Any]
    threshold: Mapping[str, Any]
    detail: str = ""


def _rate(numerator: int, denominator: int) -> float | None:
    """`None` when there is nothing to rate -- CLAUDE.md §2 "unknown is
    not zero": zero cycles compared is not the same claim as a 0% or a
    100% pass rate, and reporting either would be inventing a number this
    session never measured."""
    if denominator <= 0:
        return None
    return numerator / denominator


# ---------------------------------------------------------------------------
# V1: level per RTH cycle equals the logged level
# ---------------------------------------------------------------------------


def check_v1_level_match(
    replayed: Sequence[RTHCycleRecord],
    logged: Sequence[SummaryReading],
    *,
    tolerances: Tolerances,
) -> CheckResult:
    """§7 V1: "level per RTH cycle equals the logged level", ≥ 95% of
    cycles. Cycles are paired by stamp (§6.3's own pairing rule, applied
    here to a log comparison instead of an OLD-vs-NEW diff); a stamp only
    one side has contributes nothing to either the numerator or the
    denominator -- there is nothing to compare it against.
    """
    threshold = tolerances["V1_level_match"]
    logged_by_at = {s.at: s.level for s in logged}
    total = 0
    matched = 0
    for record in replayed:
        expected = logged_by_at.get(record.at)
        if expected is None:
            continue
        total += 1
        if str(record.level) == str(expected):
            matched += 1
    rate = _rate(matched, total)
    passed = rate is not None and rate >= threshold["min_pass_rate"]
    return CheckResult(
        check_id="V1_level_match",
        passed=passed,
        measured={"matched": matched, "total": total, "rate": rate},
        threshold=threshold,
        detail=f"{matched}/{total} cycles matched the logged level" if total else "no paired cycles",
    )


# ---------------------------------------------------------------------------
# V2: `cand N` per cycle equals the logged count
# ---------------------------------------------------------------------------


def check_v2_candidate_count(
    replayed: Sequence[RTHCycleRecord],
    logged: Sequence[SummaryReading],
    *,
    tolerances: Tolerances,
) -> CheckResult:
    """§7 V2: "`cand N` per cycle equals the logged count", ≥ 90% exact."""
    threshold = tolerances["V2_candidate_count"]
    logged_by_at = {s.at: s.cand for s in logged}
    total = 0
    matched = 0
    for record in replayed:
        expected = logged_by_at.get(record.at)
        if expected is None:
            continue
        total += 1
        if int(record.candidates) == int(expected):
            matched += 1
    rate = _rate(matched, total)
    passed = rate is not None and rate >= threshold["min_exact_rate"]
    return CheckResult(
        check_id="V2_candidate_count",
        passed=passed,
        measured={"matched": matched, "total": total, "rate": rate},
        threshold=threshold,
        detail=f"{matched}/{total} cycles matched the logged candidate count" if total else "no paired cycles",
    )


# ---------------------------------------------------------------------------
# Shared event-matching used by V3 and V5
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Event:
    at: dt.datetime
    occ_symbol: str
    limit: float | None = None


def _match_events(
    live: Sequence[_Event],
    replay: Sequence[_Event],
    *,
    cycle_tolerance_s: float,
    limit_tolerance_usd: float | None,
) -> tuple[int, int, int]:
    """Greedy nearest-time matching, one live event to at most one replay
    event and vice versa, on the same `occ_symbol`, within
    `cycle_tolerance_s` of each other and (when `limit_tolerance_usd` is
    given) within that of each other's `limit`.

    Greedy-by-time rather than an optimal assignment: §6's own pairing
    (`compare.pair_round_trips_by_symbol`) is deliberately simple for the
    same reason its docstring gives -- a stronger claim about "the same
    decision" belongs to the divergence table, not a same-contract
    same-window count. Returns `(matched_pairs, len(live), len(replay))`.
    """
    live_by_symbol: dict[str, list[_Event]] = {}
    for e in live:
        live_by_symbol.setdefault(e.occ_symbol, []).append(e)
    replay_by_symbol: dict[str, list[_Event]] = {}
    for e in replay:
        replay_by_symbol.setdefault(e.occ_symbol, []).append(e)

    matched = 0
    for symbol, live_events in live_by_symbol.items():
        candidates = list(replay_by_symbol.get(symbol, ()))
        used = [False] * len(candidates)
        for live_event in sorted(live_events, key=lambda e: e.at):
            best_idx: int | None = None
            best_gap: float | None = None
            for idx, cand in enumerate(candidates):
                if used[idx]:
                    continue
                gap = abs((cand.at - live_event.at).total_seconds())
                if gap > cycle_tolerance_s:
                    continue
                if limit_tolerance_usd is not None:
                    if live_event.limit is None or cand.limit is None:
                        continue
                    if abs(cand.limit - live_event.limit) > limit_tolerance_usd:
                        continue
                if best_gap is None or gap < best_gap:
                    best_idx, best_gap = idx, gap
            if best_idx is not None:
                used[best_idx] = True
                matched += 1

    return matched, len(live), len(replay)


# ---------------------------------------------------------------------------
# V3: live buy decisions matched by a replayed buy, and the reverse
# ---------------------------------------------------------------------------


def _decision_rows_to_events(rows: Sequence[LedgerRow]) -> list[_Event]:
    """`rows` are expected to be the ledger's `decision` table, each
    `fields` carrying at least `occ_symbol` and `limit` -- the shape this
    function assumes but has not itself verified against the live schema
    (the same "not verified by me" caveat `compare.py`'s
    `_LEDGER_LINE_RE` docstring makes about `MERGE-LEDGER.md`'s format;
    whoever wires a real ledger reader to this module should re-check it).
    """
    events = []
    for row in rows:
        if row.table != "decision":
            continue
        occ = row.fields.get("occ_symbol")
        limit = row.fields.get("limit")
        if occ is None or limit is None:
            continue
        events.append(_Event(at=row.at, occ_symbol=str(occ), limit=float(limit)))
    return events


def _replayed_buys_to_events(replayed: Sequence[RTHCycleRecord]) -> list[_Event]:
    events = []
    for record in replayed:
        for order in record.orders:
            if str(order.get("side", "")).lower() != "buy":
                continue
            occ = order.get("occ")
            limit = order.get("limit")
            if occ is None or limit is None:
                continue
            events.append(_Event(at=record.at, occ_symbol=str(occ), limit=float(limit)))
    return events


def check_v3_buy_match(
    replayed: Sequence[RTHCycleRecord],
    live_decisions: Sequence[LedgerRow],
    *,
    tolerances: Tolerances,
    exclude: Callable[[LedgerRow], bool] = lambda row: False,
) -> CheckResult:
    """§7 V3: live buy decisions matched by a replayed buy on the same
    contract within ±1 cycle and ±$0.02 of limit, and the reverse;
    recall ≥ 90% and precision ≥ 90%.

    `exclude` applies §7's pre-declared exclusions ("excluded from V3
    and V5 only") to the live side before matching -- the simulator-venue
    period, the unsettled 9/21-9/22 order, truncated/discovery-skipped
    cycles, F2-staleness no-chain cycles and the two-key 9/18 cycles.
    """
    threshold = tolerances["V3_buy_match"]
    # `_decision_rows_to_events` drops rows lacking `occ_symbol`/`limit`,
    # which would desynchronise a `zip` against the original rows; filter
    # the original rows the same way first so `exclude` (applied per
    # original `LedgerRow`, since only it carries whatever `exclude` needs
    # to recognise an excluded cycle) stays paired with the right event.
    filtered_rows = [
        row for row in live_decisions
        if row.table == "decision" and row.fields.get("occ_symbol") is not None
        and row.fields.get("limit") is not None
    ]
    live_events = [e for row, e in zip(filtered_rows, _decision_rows_to_events(filtered_rows), strict=True)
                   if not exclude(row)]
    replay_events = _replayed_buys_to_events(replayed)

    matched, live_n, replay_n = _match_events(
        live_events, replay_events,
        cycle_tolerance_s=threshold["cycle_tolerance_s"],
        limit_tolerance_usd=threshold["limit_tolerance_usd"],
    )
    recall = _rate(matched, live_n)
    precision = _rate(matched, replay_n)
    passed = (
        recall is not None and precision is not None
        and recall >= threshold["min_recall"] and precision >= threshold["min_precision"]
    )
    return CheckResult(
        check_id="V3_buy_match",
        passed=passed,
        measured={
            "matched": matched, "live_total": live_n, "replay_total": replay_n,
            "recall": recall, "precision": precision,
        },
        threshold=threshold,
        detail=f"{matched} matched of {live_n} live / {replay_n} replayed buys",
    )


# ---------------------------------------------------------------------------
# V4: refusal counts, by rule code (exact) and classifier code (±10%)
# ---------------------------------------------------------------------------


def _within_pct(measured: int, expected: int, pct: float) -> bool:
    if expected == 0:
        return measured == 0
    return abs(measured - expected) / expected <= pct


def check_v4_refusal_counts(
    replayed: Sequence[RTHCycleRecord],
    live_rule_counts: Mapping[str, int],
    live_classifier_counts: Mapping[str, int],
    *,
    tolerances: Tolerances,
) -> CheckResult:
    """§7 V4: "per-session R-code counts equal live's [exactly]; classifier
    code counts within ±10%." Uses this package's own `compare.py`
    functions (`totals_by_rule_code`, `totals_by_code`) so the classifier
    is the same one §6.2 requires elsewhere -- never a second, drifting
    copy (`test_a_refusal_was_compared_by_its_arm_specific_label`'s
    mistake, re-appearing here if this function grew its own tally).
    """
    threshold = tolerances["V4_refusal_counts"]
    mapped = [report.record_as_mapping(r) for r in replayed]
    replay_rule_counts = compare.totals_by_rule_code(mapped)
    replay_classifier_counts = compare.totals_by_code(mapped)

    rule_keys = set(replay_rule_counts) | set(live_rule_counts)
    rule_exact = all(
        replay_rule_counts.get(k, 0) == live_rule_counts.get(k, 0) for k in rule_keys
    )

    classifier_keys = set(replay_classifier_counts) | set(live_classifier_counts)
    classifier_within = all(
        _within_pct(
            replay_classifier_counts.get(k, 0),
            live_classifier_counts.get(k, 0),
            threshold["classifier_code_tolerance_pct"],
        )
        for k in classifier_keys
    )

    passed = rule_exact and classifier_within
    return CheckResult(
        check_id="V4_refusal_counts",
        passed=passed,
        measured={
            "replay_rule_counts": replay_rule_counts,
            "live_rule_counts": dict(live_rule_counts),
            "replay_classifier_counts": replay_classifier_counts,
            "live_classifier_counts": dict(live_classifier_counts),
            "rule_exact": rule_exact,
            "classifier_within_tolerance": classifier_within,
        },
        threshold=threshold,
        detail="rule codes exact" if rule_exact else "rule code counts differ from live",
    )


# ---------------------------------------------------------------------------
# V5: live exits (sell fills) matched by a replayed exit decision
# ---------------------------------------------------------------------------


def _sell_fill_rows_to_events(rows: Sequence[LedgerRow]) -> list[_Event]:
    """The ledger's `fill` rows where `side == "sell"` -- §7's "live exits
    (sell fills)". Same not-yet-verified-against-the-real-schema caveat as
    `_decision_rows_to_events`."""
    events = []
    for row in rows:
        if row.table != "fill":
            continue
        if str(row.fields.get("side", "")).lower() != "sell":
            continue
        occ = row.fields.get("occ_symbol")
        if occ is None:
            continue
        events.append(_Event(at=row.at, occ_symbol=str(occ)))
    return events


def _replayed_exits_to_events(replayed: Sequence[RTHCycleRecord]) -> list[_Event]:
    events = []
    for record in replayed:
        for exit_decision in record.exits:
            occ = exit_decision.get("occ")
            if occ is None:
                continue
            events.append(_Event(at=record.at, occ_symbol=str(occ)))
    return events


def check_v5_exit_match(
    replayed: Sequence[RTHCycleRecord],
    live_fills: Sequence[LedgerRow],
    *,
    tolerances: Tolerances,
    exclude: Callable[[LedgerRow], bool] = lambda row: False,
) -> CheckResult:
    """§7 V5: live exits matched by a replayed exit decision on the
    contract within ±1 cycle, ≥ 90%. Design's exclusion list applies to
    V3 and V5 only (§7's own words), hence the `exclude` hook shared with
    `check_v3_buy_match`."""
    threshold = tolerances["V5_exit_match"]
    filtered_rows = [
        row for row in live_fills
        if row.table == "fill" and str(row.fields.get("side", "")).lower() == "sell"
        and row.fields.get("occ_symbol") is not None
    ]
    live_events = [e for row, e in zip(filtered_rows, _sell_fill_rows_to_events(filtered_rows), strict=True)
                   if not exclude(row)]
    replay_events = _replayed_exits_to_events(replayed)

    matched, live_n, replay_n = _match_events(
        live_events, replay_events,
        cycle_tolerance_s=threshold["cycle_tolerance_s"],
        limit_tolerance_usd=None,
    )
    recall = _rate(matched, live_n)
    passed = recall is not None and recall >= threshold["min_recall"]
    return CheckResult(
        check_id="V5_exit_match",
        passed=passed,
        measured={"matched": matched, "live_total": live_n, "replay_total": replay_n, "recall": recall},
        threshold=threshold,
        detail=f"{matched} matched of {live_n} live exits",
    )


# ---------------------------------------------------------------------------
# V6: fill realism against the live Webull fills (reported, not gating)
# ---------------------------------------------------------------------------


def check_v6_fill_realism(
    replayed_fills: Sequence[ReplayFill],
    live_fills: Sequence[LedgerRow],
    *,
    tolerances: Tolerances,
) -> CheckResult:
    """§7 V6: model price minus live price, per side, against the live
    Webull fills; mean ≥ 0 for buys and ≤ 0 for sells (pessimistic).

    Not one of §7's fail-closed checks (§7's own list is "V1-V5 or V7");
    this is reported for its own sake, the way §5's sensitivity settings
    are "reported, not tuned". A side with no matched pairs reports `None`
    for that side's mean rather than 0.0 -- CLAUDE.md §2's "unknown is
    not zero" applies to a missing comparison exactly as it does to a
    missing quote.
    """
    threshold = tolerances["V6_fill_realism"]

    def _events(fills: Sequence[ReplayFill], side_positive: bool) -> list[_Event]:
        return [
            _Event(at=f.filled_at, occ_symbol=f.occ_symbol, limit=f.price)
            for f in fills
            if (f.quantity > 0) == side_positive
        ]

    def _live_events(rows: Sequence[LedgerRow], side: str) -> list[_Event]:
        out = []
        for row in rows:
            if row.table != "fill":
                continue
            if str(row.fields.get("side", "")).lower() != side:
                continue
            occ = row.fields.get("occ_symbol")
            price = row.fields.get("price")
            if occ is None or price is None:
                continue
            out.append(_Event(at=row.at, occ_symbol=str(occ), limit=float(price)))
        return out

    def _mean_diff(replay_side: list[_Event], live_side: list[_Event]) -> float | None:
        live_by_symbol: dict[str, list[_Event]] = {}
        for e in live_side:
            live_by_symbol.setdefault(e.occ_symbol, []).append(e)
        diffs: list[float] = []
        used: dict[str, set[int]] = {}
        for r in sorted(replay_side, key=lambda e: e.at):
            candidates = live_by_symbol.get(r.occ_symbol, ())
            taken = used.setdefault(r.occ_symbol, set())
            best_idx = None
            best_gap = None
            for idx, live_event in enumerate(candidates):
                if idx in taken:
                    continue
                gap = abs((live_event.at - r.at).total_seconds())
                if best_gap is None or gap < best_gap:
                    best_idx, best_gap = idx, gap
            if best_idx is not None:
                taken.add(best_idx)
                diffs.append(r.limit - candidates[best_idx].limit)
        return statistics.fmean(diffs) if diffs else None

    buy_mean = _mean_diff(_events(replayed_fills, True), _live_events(live_fills, "buy"))
    sell_mean = _mean_diff(_events(replayed_fills, False), _live_events(live_fills, "sell"))

    buy_ok = buy_mean is None or buy_mean >= threshold["buy_mean_min_usd"]
    sell_ok = sell_mean is None or sell_mean <= threshold["sell_mean_max_usd"]
    passed = buy_ok and sell_ok
    return CheckResult(
        check_id="V6_fill_realism",
        passed=passed,
        measured={"buy_mean_usd": buy_mean, "sell_mean_usd": sell_mean},
        threshold=threshold,
        detail=f"buy mean {buy_mean!r}, sell mean {sell_mean!r}",
    )


# ---------------------------------------------------------------------------
# V7: replayed opening drive equals the logged reading
# ---------------------------------------------------------------------------


def check_v7_drive_match(
    replayed_drive: Sequence[DriveReading],
    logged_drive: Sequence[DriveReading],
    *,
    tolerances: Tolerances,
) -> CheckResult:
    """§7 V7: replayed `opening drive ±X% from the open` equals the
    logged reading, |Δ| ≤ 0.02pp on ≥ 95% of cycles. This is the check
    §0's "one input blocks everything else" line is about: §3.3's bars
    fallback chain is only trustworthy once this check passes."""
    threshold = tolerances["V7_drive_match"]
    logged_by_at = {d.at: d.pct_from_open for d in logged_drive}
    total = 0
    within = 0
    for reading in replayed_drive:
        expected = logged_by_at.get(reading.at)
        if expected is None:
            continue
        total += 1
        if abs(reading.pct_from_open - expected) <= threshold["max_abs_delta_pp"]:
            within += 1
    rate = _rate(within, total)
    passed = rate is not None and rate >= threshold["min_pass_rate"]
    return CheckResult(
        check_id="V7_drive_match",
        passed=passed,
        measured={"within_tolerance": within, "total": total, "rate": rate},
        threshold=threshold,
        detail=f"{within}/{total} drive readings within {threshold['max_abs_delta_pp']}pp" if total else "no paired readings",
    )


# ---------------------------------------------------------------------------
# V8: isolation -- network attempts, sleeps, writes outside scratch, foreign
# tbot.__file__ -- all zero
# ---------------------------------------------------------------------------


def check_v8_isolation(
    replayed: Sequence[RTHCycleRecord],
    *,
    writes_outside_scratch: int,
    foreign_tbot_imports: int,
    tolerances: Tolerances,
) -> CheckResult:
    """§7 V8: "network attempts, sleeps, writes outside scratch, foreign
    `tbot.__file__` -- all 0." `network_attempts` and `sleeps` are summed
    directly off the per-cycle records this package already produces
    (`RTHCycleRecord`, design §6.1); `writes_outside_scratch` and
    `foreign_tbot_imports` are supplied by the caller, since they are
    properties of the whole run (`isolation.ScratchWriteGuard`,
    `isolation.assert_tbot_imported_from`) rather than of any one cycle.
    """
    threshold = tolerances["V8_isolation"]
    network_attempts_total = sum(r.network_attempts for r in replayed)
    sleeps_total = sum(r.sleeps for r in replayed)
    passed = (
        network_attempts_total <= threshold["max_network_attempts"]
        and sleeps_total <= threshold["max_sleeps"]
        and writes_outside_scratch <= threshold["max_writes_outside_scratch"]
        and foreign_tbot_imports <= threshold["max_foreign_tbot_imports"]
    )
    return CheckResult(
        check_id="V8_isolation",
        passed=passed,
        measured={
            "network_attempts": network_attempts_total,
            "sleeps": sleeps_total,
            "writes_outside_scratch": writes_outside_scratch,
            "foreign_tbot_imports": foreign_tbot_imports,
        },
        threshold=threshold,
    )


# ---------------------------------------------------------------------------
# V9: two runs byte-identical; OLD-vs-OLD self-diff empty
# ---------------------------------------------------------------------------


def check_v9_determinism(
    run_a: Sequence[RTHCycleRecord],
    run_b: Sequence[RTHCycleRecord],
    *,
    tolerances: Tolerances,
) -> CheckResult:
    """§7 V9: "two runs byte-identical; OLD-vs-OLD self-diff empty" --
    **both**, not either.

    The self-diff alone (`compare.build_divergence_table`) only compares
    level, the priced-candidate set, allowed flags and orders (§6.3); two
    runs could agree on all four while still disagreeing on, say, how many
    times the monotonic budget's `sleeps` counter fired -- a real harness
    non-determinism the self-diff was never built to see. The byte
    comparison is what catches that; dropping it and trusting the self-diff
    alone is exactly the mistake `test_the_harness_is_not_deterministic`
    guards against.
    """
    threshold = tolerances["V9_determinism"]
    bytes_a = "\n".join(report.to_jsonl(r) for r in run_a)
    bytes_b = "\n".join(report.to_jsonl(r) for r in run_b)
    byte_identical = bytes_a == bytes_b

    mapped_a = [report.record_as_mapping(r) for r in run_a]
    mapped_b = [report.record_as_mapping(r) for r in run_b]
    self_diff = compare.build_divergence_table(mapped_a, mapped_b)
    empty_self_diff = not self_diff

    passed = True
    if threshold.get("require_byte_identical", True):
        passed = passed and byte_identical
    if threshold.get("require_empty_self_diff", True):
        passed = passed and empty_self_diff

    return CheckResult(
        check_id="V9_determinism",
        passed=passed,
        measured={
            "byte_identical": byte_identical,
            "self_diff_count": len(self_diff),
        },
        threshold=threshold,
        detail="deterministic" if passed else "two runs of the same segment produced different output",
    )


# ---------------------------------------------------------------------------
# Seam integrity: fail closed across EVERY segment, not just the last one
# probed (design §4.2's "never replaced by a guess")
# ---------------------------------------------------------------------------


def any_seam_missing(probe_results: Sequence[seams.SeamProbeResult]) -> bool:
    """True if **any** segment's seam probe reported a missing seam.

    Every segment must be checked, not only the most recently booted one:
    a run that inspected only the last segment's probe would let an
    earlier segment's missing seam go unnoticed, silently running whatever
    the un-adapted client actually did for that segment's whole span --
    the shape of mistake `test_a_missing_seam_was_replaced_by_a_live_
    client` exists to catch. `ArmRunner.boot` already raises
    `seams.MissingSeamError` the instant a probe fails (design §4.2), so
    in a real run this function should always see an empty list for the
    segments that got this far; it exists for the caller building a
    session-level report from several segments' probe results, and as the
    thing that regression test exercises directly.
    """
    return any(not probe.all_present for probe in probe_results)


# ---------------------------------------------------------------------------
# Session-level and run-level gates
# ---------------------------------------------------------------------------

GATING_CHECKS: tuple[str, ...] = (
    "V1_level_match",
    "V2_candidate_count",
    "V3_buy_match",
    "V4_refusal_counts",
    "V5_exit_match",
    "V7_drive_match",
)
"""§7: "A session that fails V1-V5 or V7 is INVALID for comparison."
Mirrors `tolerances.json`'s own `gating_checks` list; `session_is_valid`
takes a `Tolerances` and reads `tolerances.gating_checks` rather than this
constant directly, so the pre-registered file stays the single source of
truth an edit to it would actually change. This tuple exists only as the
literal §7 quotes, for a reader (or a test) checking the file matches the
design without having to load it first.
"""


@dataclass(frozen=True, slots=True)
class SessionValidation:
    """Every check this module ran for one session, plus whether any of
    that session's segments reported a missing seam."""

    session: str
    checks: Mapping[str, CheckResult]
    seam_missing: bool = False


def session_is_valid(validation: SessionValidation, tolerances: Tolerances) -> bool:
    """§7's fail-closed gate: INVALID if any segment's seam was missing,
    or if any of `tolerances.gating_checks` (V1-V5 and V7 by default) is
    either absent from `validation.checks` or did not pass.

    A gating check that was never run at all counts as a failure, not as a
    pass -- `test_an_unvalidated_session_reached_the_verdict` is the guard
    for exactly the "assume valid when nothing said otherwise" mistake this
    function exists to rule out (mirroring `report.VerdictInputs.sessions_
    valid` having no default, for the same reason, one layer up).
    """
    if validation.seam_missing:
        return False
    for check_id in tolerances.gating_checks:
        result = validation.checks.get(check_id)
        if result is None or not result.passed:
            return False
    return True


def harness_validated(sessions: Sequence[SessionValidation], tolerances: Tolerances) -> bool:
    """§7: "If every session fails, the harness exits 2 and the answer to
    the question is 'not measurable from what was recorded'. That is a
    valid result." At least one session must validate for the run to be
    usable for any OLD-vs-NEW comparison at all.
    """
    return any(session_is_valid(s, tolerances) for s in sessions)


# ---------------------------------------------------------------------------
# Serialising a validation run to and from disk.
#
# A real V1-V9 run reads the live ledger and per-cycle logs (§7's "Compare
# the output with the recorded ledger and the per-cycle log") -- inputs
# `scripts/controlled_replay.py compare` never touches, since that CLI's own
# docstring is explicit that it starts one step later, at "two arms' JSONL
# already exist". Validation is therefore necessarily a separate run in a
# separate process, on a fixed historical fact (whether *this harness code*
# reproduces reality), reusable across every later OLD-vs-NEW comparison.
# These functions are the file format that carries that run's verdict across
# that process boundary, so a caller can gate `report.VerdictInputs
# .sessions_valid` on `harness_validated` actually having been called against
# real checks -- instead of a literal `True`, which is the defect
# `test_the_cli_validated_a_comparison_with_no_validation_evidence` guards
# against, one layer up in `scripts/controlled_replay.py`.
# ---------------------------------------------------------------------------


def check_result_to_jsonable(result: CheckResult) -> dict[str, Any]:
    """`result` as a plain JSON-shaped mapping. `measured`/`threshold` are
    already JSON-shaped by `CheckResult`'s own contract (every check builds
    them from plain numbers, strings and nested mappings -- see each
    `check_v*` function above), so this only has to convert the mappings
    themselves, not walk their contents."""
    return {
        "check_id": result.check_id,
        "passed": bool(result.passed),
        "measured": dict(result.measured),
        "threshold": dict(result.threshold),
        "detail": result.detail,
    }


def check_result_from_jsonable(payload: Mapping[str, Any]) -> CheckResult:
    """The inverse of `check_result_to_jsonable`."""
    return CheckResult(
        check_id=payload["check_id"],
        passed=bool(payload["passed"]),
        measured=dict(payload.get("measured", {})),
        threshold=dict(payload.get("threshold", {})),
        detail=payload.get("detail", ""),
    )


def session_validation_to_jsonable(validation: SessionValidation) -> dict[str, Any]:
    """`validation` as a plain JSON-shaped mapping."""
    return {
        "session": validation.session,
        "seam_missing": bool(validation.seam_missing),
        "checks": {
            check_id: check_result_to_jsonable(result)
            for check_id, result in validation.checks.items()
        },
    }


def session_validation_from_jsonable(payload: Mapping[str, Any]) -> SessionValidation:
    """The inverse of `session_validation_to_jsonable`."""
    return SessionValidation(
        session=payload["session"],
        seam_missing=bool(payload.get("seam_missing", False)),
        checks={
            check_id: check_result_from_jsonable(result)
            for check_id, result in payload.get("checks", {}).items()
        },
    )


def write_validation_report(
    sessions: Sequence[SessionValidation], tolerances: Tolerances, path: Path | str
) -> None:
    """Write every session's V1-V9 results, plus the hash of the
    `tolerances.json` they were judged against (§7: "its hash is written
    into every report"), to `path`. This is the one artifact
    `load_validation_report` -- and, through it,
    `scripts/controlled_replay.py compare --validation-report` -- reads back
    to gate a verdict on real checks instead of an assumption.
    """
    payload = {
        "tolerances_hash": tolerances.source_hash,
        "sessions": [session_validation_to_jsonable(s) for s in sessions],
    }
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def load_validation_report(
    path: Path | str, *, tolerances: Tolerances
) -> list[SessionValidation]:
    """The inverse of `write_validation_report`.

    Fails closed exactly like `assert_tolerances_unchanged`: if the hash
    recorded in `path` does not match `tolerances.source_hash`, the
    tolerances changed between that validation run and now, so the run is
    void (§7: "A change after a run voids the run") and this raises
    `TolerancesChangedAfterRun` rather than silently returning whatever
    sessions the stale report happened to record.
    """
    payload = json.loads(Path(path).read_text())
    recorded_hash = payload.get("tolerances_hash")
    if recorded_hash != tolerances.source_hash:
        raise TolerancesChangedAfterRun(
            f"{path!s} was written against tolerances hash {recorded_hash!r}, "
            f"but the tolerances now loaded hash to {tolerances.source_hash!r}: "
            "the validation run this report came from is void; rerun "
            "validation before trusting sessions_valid computed from it."
        )
    return [session_validation_from_jsonable(s) for s in payload.get("sessions", ())]
