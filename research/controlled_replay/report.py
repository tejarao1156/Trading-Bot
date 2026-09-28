"""Group G4 (§8) of docs/audit/DESIGN-controlled-replay.md: outputs, round
trips and the statistical verdict.

This module implements the "Outputs" half of §6 that is not `compare.py`'s
job (diff, classifier, attribution -- §6.2-§6.4 belong there):

  §6.1  the per-cycle JSONL record and the per-session summary
  §6.5  statistics and the verdict (the round-trip is the unit; `n` is
        always printed against the floor; the exit codes)

It never imports `tbot` (design §8 "Layout": "It never imports tbot at
module import time, because the orchestrator must not be pinned to either
arm"). It re-derives the two things it would otherwise reach into `tbot`
for -- FIFO round-trip pairing (`tbot.storage.roundtrips`, ~line 519-748)
and the paired-difference statistic (`tbot.research.option_book_replay
.paired_difference`, ~line 1974) -- each pointing back at its source of
truth in a docstring, exactly as `fill_oracle.py` (group G3) already does
for the fee schedule, so drift is something a reviewer can see.

It imports `compare.classify_refusal` (this package's own module, not
`tbot`) so a session summary's refusal tally uses the one harness-owned
classifier rather than an arm's own drifting label text -- the same
`test_a_refusal_was_compared_by_its_arm_specific_label` mistake `compare.py`
guards against, applied here to a summary count instead of a diff.
"""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Any

from research.controlled_replay import compare
from research.controlled_replay.fill_oracle import ReplayFill

__all__ = [
    "MIN_SAMPLE",
    "OpenPosition",
    "PairedDifference",
    "RTHCycleRecord",
    "RoundTrip",
    "SessionSummary",
    "VerdictExit",
    "VerdictInputs",
    "compute_verdict",
    "distinct_fill_tiers",
    "pair_round_trips_fifo",
    "paired_difference",
    "read_jsonl",
    "record_as_mapping",
    "record_from_jsonable",
    "summarize_session",
    "to_jsonl",
    "write_jsonl",
]

MIN_SAMPLE = 30
"""Mirrors `tbot.research.metrics.MIN_SAMPLE` (30). CLAUDE.md §5: "Nothing
adapts below its sample floor. Thirty observations minimum." Re-derived
rather than imported for the reason the module docstring gives."""


# ---------------------------------------------------------------------------
# §6.1: the per-cycle record
# ---------------------------------------------------------------------------


def _require_aware(name: str, ts: dt.datetime) -> dt.datetime:
    if ts.tzinfo is None or ts.tzinfo.utcoffset(ts) is None:
        raise ValueError(f"report: {name} is naive; every timestamp must be timezone-aware")
    return ts


@dataclass(frozen=True, slots=True)
class RTHCycleRecord:
    """One line of the per-session, per-arm JSONL output (design §6.1).

    Field names follow the design's own bulleted list exactly, so a reader
    checking the report against §6.1 can match them one for one. Every
    collection defaults to empty rather than `None`: an arm that saw no
    news this cycle recorded that fact (an empty list), which is different
    from "the field was never populated" (CLAUDE.md §2 "unknown is not
    zero" applies here too -- an absent count is not the same claim as a
    zero one, so callers that built this record are expected to have
    already made that distinction before it reaches here).
    """

    at: dt.datetime
    segment_sha: str
    level: str | int
    acting_level: str | int
    market_open: bool
    news_items: int
    clusters: int
    chain_contracts: int
    candidates: int
    priced_candidates: list[Mapping[str, Any]] = field(default_factory=list)
    orders: list[Mapping[str, Any]] = field(default_factory=list)
    fills: list[ReplayFill] = field(default_factory=list)
    exits: list[Mapping[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    stage_errors: list[str] = field(default_factory=list)
    tracebacks: list[str] = field(default_factory=list)
    network_attempts: int = 0
    sleeps: int = 0
    inputs_digest: str | None = None

    def __post_init__(self) -> None:
        _require_aware("at", self.at)


def _fill_to_jsonable(fill: ReplayFill) -> dict[str, Any]:
    return {
        "occ_symbol": fill.occ_symbol,
        "quantity": fill.quantity,
        "price": fill.price,
        "fees": fill.fees,
        "filled_at": fill.filled_at.isoformat(),
        "spread_at_fill": fill.spread_at_fill,
        "tier": fill.tier,
        "fill_source": fill.fill_source,
        "decision_source": fill.decision_source,
        "delay_assumption_s": fill.delay_assumption_s,
        "oracle_hash": fill.oracle_hash,
        "mixed_sources": fill.mixed_sources,
    }


def to_jsonl(record: RTHCycleRecord) -> str:
    """One JSON line for `record` (design §6.1: "JSONL, one line per cycle")."""
    payload = {
        "at": record.at.isoformat(),
        "segment_sha": record.segment_sha,
        "level": record.level,
        "acting_level": record.acting_level,
        "market_open": record.market_open,
        "news_items": record.news_items,
        "clusters": record.clusters,
        "chain_contracts": record.chain_contracts,
        "candidates": record.candidates,
        "priced_candidates": list(record.priced_candidates),
        "orders": list(record.orders),
        "fills": [_fill_to_jsonable(f) for f in record.fills],
        "exits": list(record.exits),
        "errors": list(record.errors),
        "stage_errors": list(record.stage_errors),
        "tracebacks": list(record.tracebacks),
        "network_attempts": record.network_attempts,
        "sleeps": record.sleeps,
        "inputs_digest": record.inputs_digest,
    }
    return json.dumps(payload, sort_keys=True)


def _fill_from_jsonable(payload: Mapping[str, Any]) -> ReplayFill:
    return ReplayFill(
        occ_symbol=payload["occ_symbol"],
        quantity=int(payload["quantity"]),
        price=float(payload["price"]),
        fees=float(payload["fees"]),
        filled_at=dt.datetime.fromisoformat(payload["filled_at"]),
        spread_at_fill=payload.get("spread_at_fill"),
        tier=payload["tier"],
        fill_source=payload["fill_source"],
        decision_source=payload.get("decision_source"),
        delay_assumption_s=float(payload["delay_assumption_s"]),
        oracle_hash=payload["oracle_hash"],
        mixed_sources=bool(payload.get("mixed_sources", False)),
    )


def record_from_jsonable(payload: Mapping[str, Any]) -> RTHCycleRecord:
    """The inverse of `to_jsonl`: one parsed JSON object back into an
    `RTHCycleRecord`, with its `fills` rebuilt as real `ReplayFill`
    instances (everything else in a record is already plain JSON shape,
    which is what `compare.py`'s diff functions read directly)."""
    return RTHCycleRecord(
        at=dt.datetime.fromisoformat(payload["at"]),
        segment_sha=payload["segment_sha"],
        level=payload["level"],
        acting_level=payload["acting_level"],
        market_open=payload["market_open"],
        news_items=payload["news_items"],
        clusters=payload["clusters"],
        chain_contracts=payload["chain_contracts"],
        candidates=payload["candidates"],
        priced_candidates=list(payload.get("priced_candidates", ())),
        orders=list(payload.get("orders", ())),
        fills=[_fill_from_jsonable(f) for f in payload.get("fills", ())],
        exits=list(payload.get("exits", ())),
        errors=list(payload.get("errors", ())),
        stage_errors=list(payload.get("stage_errors", ())),
        tracebacks=list(payload.get("tracebacks", ())),
        network_attempts=payload.get("network_attempts", 0),
        sleeps=payload.get("sleeps", 0),
        inputs_digest=payload.get("inputs_digest"),
    )


def record_as_mapping(record: RTHCycleRecord) -> dict[str, Any]:
    """`record` as a plain mapping, for `compare.py`'s diff functions,
    which read a cycle duck-typed (`.get(...)`) and pair cycles by `at`
    (§6.3). `at` is kept as the real `datetime` here -- not the ISO string
    `to_jsonl` would give it -- so pairing and ordering behave exactly as
    `compare.py`'s own functions expect.
    """
    return {
        "at": record.at,
        "segment_sha": record.segment_sha,
        "level": record.level,
        "acting_level": record.acting_level,
        "priced_candidates": record.priced_candidates,
        "orders": record.orders,
        "errors": record.errors,
        "inputs_digest": record.inputs_digest,
    }


def read_jsonl(path: Path) -> list[RTHCycleRecord]:
    """The inverse of `write_jsonl`."""
    text = Path(path).read_text()
    return [record_from_jsonable(json.loads(line)) for line in text.splitlines() if line.strip()]


def write_jsonl(records: Sequence[RTHCycleRecord], path: Path) -> None:
    """Write `records` as one JSON object per line, in cycle order.

    Never appends: a partially-written prior report left on disk from a
    crashed run must not silently grow into a mixed report (§7's "fail
    closed" spirit applied to the output file itself).
    """
    path = Path(path)
    path.write_text("\n".join(to_jsonl(r) for r in records) + ("\n" if records else ""))


# ---------------------------------------------------------------------------
# §6.1 session summary: FIFO round trips, open positions
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RoundTrip:
    """One closed lot: one bought contract (or a run of identically-priced
    ones), closed by one sell fill, paired FIFO (design §6.1: "round trips,
    paired FIFO per contract with every bought contract its own lot", after
    `tbot.storage.roundtrips` ~line 519-748, reimplemented rather than
    imported for the reason this module's docstring gives).
    """

    occ_symbol: str
    quantity: int
    entry_price: float
    exit_price: float
    entry_fees: float
    """This trip's share of the entry fill's total fees (fees divided
    evenly per contract across that fill)."""
    exit_fees: float
    entry_at: dt.datetime
    exit_at: dt.datetime
    realised_pnl: float
    mixed_sources: bool
    """§5 rule 7 / §6.1: true when the entry and exit fills came from
    different provenance. `compare.publishable_round_trips` is where this
    flag is enforced into "never published as a finding" -- this dataclass
    only carries the fact."""


@dataclass(frozen=True, slots=True)
class OpenPosition:
    """A lot still open at session end (16:15 ET), marked but never
    realised (design §6.1: "open positions at 16:15, marked at the
    effective-time bid, tier `modelled_mark` and **never added to
    realised**").

    This is a *separate* type from `RoundTrip` on purpose: the only way
    `summarize_session.realised_pnl` could ever include an open position's
    mark is if some caller went out of its way to add
    `OpenPosition.unrealised_pnl` into a realised total by hand, which is
    exactly the mistake `test_an_open_position_was_added_to_realised_pnl`
    exists to catch -- there is no code path here that does it.
    """

    occ_symbol: str
    quantity: int
    entry_price: float
    entry_fees: float
    entry_at: dt.datetime
    mark_price: float | None
    """`None` when no mark was available at session end -- unknown is not
    zero (CLAUDE.md §2); a missing mark is reported as such, not as a $0
    position."""
    tier: str = "modelled_mark"

    @property
    def unrealised_pnl(self) -> float | None:
        """Informational only. Never read by `summarize_session` into
        `realised_pnl` -- see this class's own docstring."""
        if self.mark_price is None:
            return None
        return (self.mark_price - self.entry_price) * 100.0 * self.quantity - self.entry_fees


@dataclass
class _OpenLot:
    price: float
    fee_per_contract: float
    at: dt.datetime
    source: str | None
    mixed_sources: bool
    remaining: int


def pair_round_trips_fifo(
    fills: Sequence[ReplayFill],
) -> tuple[list[RoundTrip], list[OpenPosition]]:
    """FIFO-pair every buy against the sells that close it, per contract,
    per `occ_symbol`.

    Fills are processed in `filled_at` order regardless of the order they
    arrive in `fills` (a defensive sort, not a trust that the caller
    already sorted them -- CLAUDE.md's working practice: nothing here
    should depend on an undocumented caller convention). A negative
    `quantity` is a sell leg (mirrors `ReplayFill.quantity`'s own
    docstring: "negative for a sell leg").

    Returns `(round_trips, open_positions)`. Every contract bought and
    never sold becomes exactly one `OpenPosition` per remaining lot slice
    (one per distinct entry fill, since different entries may have
    different prices/fees); nothing here marks it -- that is the caller's
    job (report.py has no wall clock and no market data of its own).
    """
    by_symbol: dict[str, list[ReplayFill]] = defaultdict(list)
    for f in fills:
        by_symbol[f.occ_symbol].append(f)

    round_trips: list[RoundTrip] = []
    open_positions: list[OpenPosition] = []

    for occ_symbol, symbol_fills in by_symbol.items():
        ordered = sorted(symbol_fills, key=lambda f: f.filled_at)
        open_lots: list[_OpenLot] = []
        for f in ordered:
            if f.quantity > 0:
                fee_per_contract = f.fees / f.quantity if f.quantity else 0.0
                open_lots.append(
                    _OpenLot(
                        price=f.price,
                        fee_per_contract=fee_per_contract,
                        at=f.filled_at,
                        source=f.fill_source,
                        mixed_sources=f.mixed_sources,
                        remaining=f.quantity,
                    )
                )
            elif f.quantity < 0:
                to_close = -f.quantity
                exit_fee_per_contract = f.fees / to_close if to_close else 0.0
                while to_close > 0:
                    if not open_lots:
                        # A sell with no recorded matching buy (e.g. a
                        # seeded starting position, §3.10). Nothing to
                        # pair; not this function's job to invent an entry.
                        break
                    lot = open_lots[0]
                    take = min(lot.remaining, to_close)
                    entry_fees = lot.fee_per_contract * take
                    exit_fees = exit_fee_per_contract * take
                    realised = (f.price - lot.price) * 100.0 * take - entry_fees - exit_fees
                    round_trips.append(
                        RoundTrip(
                            occ_symbol=occ_symbol,
                            quantity=take,
                            entry_price=lot.price,
                            exit_price=f.price,
                            entry_fees=entry_fees,
                            exit_fees=exit_fees,
                            entry_at=lot.at,
                            exit_at=f.filled_at,
                            realised_pnl=realised,
                            mixed_sources=lot.mixed_sources or f.mixed_sources,
                        )
                    )
                    lot.remaining -= take
                    to_close -= take
                    if lot.remaining == 0:
                        open_lots.pop(0)
        for lot in open_lots:
            open_positions.append(
                OpenPosition(
                    occ_symbol=occ_symbol,
                    quantity=lot.remaining,
                    entry_price=lot.price,
                    entry_fees=lot.fee_per_contract * lot.remaining,
                    entry_at=lot.at,
                    mark_price=None,
                )
            )

    return round_trips, open_positions


def mark_open_positions(
    open_positions: Sequence[OpenPosition],
    mark_fn: Callable[[str], float | None],
) -> list[OpenPosition]:
    """Apply `mark_fn` (the effective-time bid, per §6.1) to every open
    position. `mark_fn` returning `None` is kept as `None` -- an unmarkable
    position is reported unmarked, never priced at 0 (CLAUDE.md §2).
    """
    marked = []
    for op in open_positions:
        marked.append(
            OpenPosition(
                occ_symbol=op.occ_symbol,
                quantity=op.quantity,
                entry_price=op.entry_price,
                entry_fees=op.entry_fees,
                entry_at=op.entry_at,
                mark_price=mark_fn(op.occ_symbol),
                tier=op.tier,
            )
        )
    return marked


@dataclass(frozen=True, slots=True)
class SessionSummary:
    """§6.1's "Session summary" bullets, one instance per arm per session."""

    buy_decisions: int
    refusals_by_rule: Mapping[str, int]
    fills: int
    round_trips: list[RoundTrip]
    realised_pnl: float
    open_positions: list[OpenPosition]
    error_counts: Mapping[str, int]


def summarize_session(
    records: Sequence[RTHCycleRecord],
    *,
    mark_fn: Callable[[str], float | None] | None = None,
    classify: Callable[[str], str] = compare.classify_refusal,
) -> SessionSummary:
    """Build one arm's session summary from its per-cycle records.

    `realised_pnl` is, and only ever is, `sum(rt.realised_pnl for rt in
    round_trips)` -- see `OpenPosition`'s own docstring for why an open
    position can never contribute to it here.
    """
    buy_decisions = sum(
        1 for r in records for o in r.orders if str(o.get("side", "")).lower() == "buy"
    )
    refusal_counts: Counter[str] = Counter()
    for r in records:
        for err in r.errors:
            refusal_counts[classify(err)] += 1

    all_fills = [f for r in records for f in r.fills]
    round_trips, open_positions = pair_round_trips_fifo(all_fills)
    if mark_fn is not None:
        open_positions = mark_open_positions(open_positions, mark_fn)

    error_counts: Counter[str] = Counter()
    for r in records:
        for _e in r.stage_errors:
            error_counts["stage_error"] += 1
        for _t in r.tracebacks:
            error_counts["traceback"] += 1

    realised_pnl = sum(rt.realised_pnl for rt in round_trips)

    return SessionSummary(
        buy_decisions=buy_decisions,
        refusals_by_rule=dict(refusal_counts),
        fills=len(all_fills),
        round_trips=round_trips,
        realised_pnl=realised_pnl,
        open_positions=open_positions,
        error_counts=dict(error_counts),
    )


# ---------------------------------------------------------------------------
# §6.5: statistics and the verdict
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PairedDifference:
    """The per-trip NEW-minus-OLD statistic (design §6.5's `paired_difference`,
    after `tbot.research.option_book_replay.paired_difference` ~line 1974,
    reimplemented for the reason this module's docstring gives -- same
    formulas, same leave-one-out range, same "no SE below n=2" rule, but
    signed NEW minus OLD rather than "ladder minus bot" since this harness
    has no ladder).

    Positive `mean`/`total` means NEW booked more than OLD on the same
    entries; that sign convention is `compute_verdict`'s "NEW is not worse"
    check.
    """

    n: int
    mean: float
    sd: float
    standard_error: float
    total: float
    t: float | None
    leave_one_out_low: float
    leave_one_out_high: float

    @property
    def sign_survives_one_trip(self) -> bool:
        if self.total == 0:
            return False
        sign = 1.0 if self.total > 0 else -1.0
        return self.leave_one_out_low * sign > 0 and self.leave_one_out_high * sign > 0


def paired_difference(deltas: Sequence[float]) -> PairedDifference | None:
    """`None` below n=2: one observation has no spread, and reporting it
    with an error bar of nothing is the shape of claim CLAUDE.md §5/§8
    exists to rule out (see `PairedDifference`'s own docstring)."""
    n = len(deltas)
    if n < 2:
        return None
    total = sum(deltas)
    mean = total / n
    var = sum((d - mean) ** 2 for d in deltas) / (n - 1)
    sd = var**0.5
    se = sd / (n**0.5)
    outs = [total - d for d in deltas]
    return PairedDifference(
        n=n,
        mean=mean,
        sd=sd,
        standard_error=se,
        total=total,
        t=(mean / se if se > 0 else None),
        leave_one_out_low=min(outs),
        leave_one_out_high=max(outs),
    )


def distinct_fill_tiers(records: Sequence[RTHCycleRecord]) -> set[str]:
    """Every distinct `ReplayFill.tier` across `records` (design §5 rule 7 /
    §6.1: "Every fill carries `tier`..."). Used to decide `VerdictInputs
    .any_multi_tier`: design §6.5's exit-0 row requires "single-tier", and
    this is the one piece of provenance every fill already carries, so it
    is what that check is built from -- see `compute_verdict`'s own
    docstring for why the field exists at all.
    """
    return {f.tier for r in records for f in r.fills}


class VerdictExit(IntEnum):
    """Design §6.5's exit-code table."""

    VALIDATED = 0
    INVALID = 2
    REGRESSION = 3
    INSUFFICIENT = 4


@dataclass(frozen=True, slots=True)
class VerdictInputs:
    """Every fact `compute_verdict` needs, gathered by the caller.

    `sessions_valid` and `any_missing_seam` are hooks for group G5's
    `validate.py` (§7) -- this module never runs the V1-V9 checks itself,
    it only refuses to call a run VALIDATED when the caller has not
    affirmatively said validation passed. `sessions_valid` therefore has no
    default: a caller that forgets to set it gets a `TypeError`, never a
    silent "assume valid" (the exact shape of
    `test_an_unvalidated_session_reached_the_verdict`, which is group G5's
    test to write against `validate.py`, but the hook exists here so it
    has somewhere to attach).
    """

    sessions_valid: bool
    any_missing_seam: bool
    any_multi_tier: bool
    new_raised: bool
    new_traceback: bool
    new_opened_on_frozen_book: bool
    old_round_trip_count: int
    new_round_trip_count: int
    paired: PairedDifference | None


def compute_verdict(v: VerdictInputs, *, min_sample: int = MIN_SAMPLE) -> VerdictExit:
    """Design §6.5's exit-code decision, in the precedence the design's own
    prose implies: a structural REGRESSION is a fact regardless of sample
    size or validation status, so it is checked first; next, a run that
    never validated, is missing a seam, or blends provenance tiers cannot
    be scored at all (INVALID -- CLAUDE.md §2 "never mix sources inside
    one snapshot" / §5 "tiers are never blended" are hard rules, and §6.5's
    own exit-0 row lists "single-tier" as a precondition alongside n>=30);
    only once all of those are clear does the sample floor apply.

    **`any_multi_tier` is a required field, not a default-False one.** A
    caller that forgets to check tier homogeneity gets a `TypeError`
    building `VerdictInputs`, never a silent "assume single-tier" --
    exactly the shape `test_a_multi_tier_comparison_validated` guards
    against: before this field existed, a comparison that blended, say,
    `recorded_delayed` and `backfilled_same_vendor` fills had no way to
    stop `compute_verdict` from reaching VALIDATED once n>=30 and the mean
    was not worse.

    **The sample floor is checked before anything about the sign of the
    difference.** "n is always printed against the floor... Below it the
    verdict is INSUFFICIENT, whatever the sign" (§6.5) -- a comparison
    below 30 round trips per arm must never reach VALIDATED (exit 0) just
    because the numbers happened to look good; that is
    `test_a_below_floor_comparison_exited_zero`'s whole subject.

    **"Not worse beyond one SE" compares like units.** `PairedDifference
    .mean` is the per-trip statistic and `.standard_error` is that same
    per-trip statistic's uncertainty (`sd / sqrt(n)`); `.total` is `mean *
    n` and scales with sample size, so comparing it against a per-trip SE
    is a unit mismatch that gets *harder* to pass as more sessions are
    recorded, the opposite of what more evidence should do.
    `test_the_verdict_compares_the_mean_to_its_own_standard_error` is the
    regression guard.
    """
    if v.new_raised or v.new_traceback or v.new_opened_on_frozen_book:
        return VerdictExit.REGRESSION
    if not v.sessions_valid or v.any_missing_seam or v.any_multi_tier:
        return VerdictExit.INVALID

    n = min(v.old_round_trip_count, v.new_round_trip_count)
    if n < min_sample or v.paired is None:
        return VerdictExit.INSUFFICIENT

    not_worse = v.paired.mean >= -v.paired.standard_error
    if not_worse:
        return VerdictExit.VALIDATED
    return VerdictExit.INSUFFICIENT
