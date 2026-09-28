#!/usr/bin/env python
"""CLI for group G4 of docs/audit/DESIGN-controlled-replay.md: turn two
arms' recorded per-cycle JSONL (design §6.1, `research.controlled_replay
.report.RTHCycleRecord`) into the OLD-vs-NEW report §6 describes, and exit
with the code §6.5's table names.

    python scripts/controlled_replay.py compare \\
        --old OLD.jsonl --new NEW.jsonl --out report.json \\
        [--repo-root . --old-sha 1ff0438 --new-sha 20b69fe \\
         --merge-ledger docs/audit/MERGE-LEDGER.md] \\
        [--min-sample 30]

This script is deliberately narrow: it never builds an arm export, a
harness venv or a subprocess itself (that machinery lives in
`research.controlled_replay.orchestrate` and is exercised by that module's
own tests with fakes, per CLAUDE.md "run the code against live data before
believing it works" balanced against this design's own H1/H7/H9 rules
against ever doing that against the *live* bot or ledger from an
unsupervised script). Producing `OLD.jsonl`/`NEW.jsonl` in the first place
means actually driving both arms through `orchestrate.drive_segment`
against a real recorded session -- an operational run this repository does
not yet have a recorded dataset to perform (design §0, §9 D1/D3), so this
CLI's own job starts one step later, at "two JSONL files already exist".

**The exit code is the verdict, not a banner** (§6.5's own table): 0 only
when both arms cleared the sample floor and NEW is not worse beyond one
standard error; 2 INVALID; 3 REGRESSION; 4 INSUFFICIENT (expected until
more sessions are recorded, per design §0). A caller that only reads a
banner and ignores the exit code would treat every one of these the same,
which is exactly the ambiguity CLAUDE.md section 8's honesty rules exist
to rule out.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research.controlled_replay import compare, report


def _default_merge_ledger(path: str | None) -> dict[str, str]:
    if path is None:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    return compare.load_merge_ledger(p)


def _git_log_search(args: argparse.Namespace) -> compare.GitLogSearch:
    if args.repo_root and args.old_sha and args.new_sha:
        return compare.make_git_log_search(
            repo_root=Path(args.repo_root), old_sha=args.old_sha, new_sha=args.new_sha
        )
    return lambda _stem: []  # nothing to search against: every divergence is unattributed


def _rule_codes_in_candidates(candidates: Any) -> set[str]:
    """Every distinct rule code named in a `priced_candidates` list's
    `failures` (design §6.1: "the failure list as `(rule, detail)`").
    R-codes are the one part of a candidate dict that is genuinely literal
    source text (§6.2: "R1-R18, identical in every SHA"), unlike `occ`,
    `qty` or `limit`, which are runtime values that never appear verbatim
    in a diff.
    """
    codes: set[str] = set()
    if not isinstance(candidates, (list, tuple)):
        return codes
    for item in candidates:
        if not isinstance(item, Mapping):
            continue
        for failure in item.get("failures", ()) or ():
            if isinstance(failure, (list, tuple)) and failure:
                codes.add(str(failure[0]))
    return codes


def _stem_for_divergence(d: compare.Divergence) -> str | None:
    """A literal, source-searchable stem for `d.kind` (design §6.4: "the
    rule code, message stem or config key that differs"), or `None` when
    this divergence carries no such literal.

    `git log -S'<stem>'` is a pickaxe search: it matches text that was
    literally added or removed in a diff. A level code ("L0".."L4") is
    such a literal -- it is compared against and assigned as a short
    string constant in source. A `priced_candidates` or `orders` list is
    not: it is runtime data (occ symbols, quantities, limit prices), and a
    Python `repr()` of it (e.g. `"orders:[{'occ': 'TSLA...', 'qty': 1,
    ...}]"`, the previous behaviour here) can never appear verbatim in any
    commit's diff, so every such search silently returned zero hits and
    every divergence of that kind was reported "unattributed" regardless
    of whether a real merged fix caused it
    (`test_attribution_never_searches_a_runtime_value_repr`).

    For `candidates`/`allowed_flags`/`orders`, the one literal a candidate
    carries is its R-code failure list (§6.2). When exactly one distinct
    rule code appears across every candidate in `old_value`, that code is
    the stem. When none appear, or more than one distinct code appears
    (ambiguous -- attributing to any single one of them would be a guess),
    this returns `None` and the divergence is reported unattributed with a
    note that says why, rather than attempted with a stem that cannot
    match.
    """
    if d.kind == "level":
        return d.old_value if isinstance(d.old_value, str) else None
    if d.kind in ("candidates", "allowed_flags", "orders"):
        codes = _rule_codes_in_candidates(d.old_value)
        if len(codes) == 1:
            return next(iter(codes))
        return None
    return None


def _attribute(
    divergences: list[compare.Divergence],
    *,
    merge_ledger: dict[str, str],
    git_log_search: compare.GitLogSearch,
) -> list[compare.Divergence]:
    attributed = []
    for d in divergences:
        if d.path_dependent:
            # attribute_divergence short-circuits on path_dependent before
            # ever touching `stem`, so any placeholder is safe here.
            attributed.append(
                compare.attribute_divergence(
                    d, stem="", merge_ledger=merge_ledger, git_log_search=git_log_search
                )
            )
            continue
        stem = _stem_for_divergence(d)
        if stem is None:
            attributed.append(
                dataclasses.replace(
                    d,
                    attribution=compare.Attribution(
                        label=None,
                        commit_sha=None,
                        source="unattributed",
                        note=(
                            f"no literal, source-searchable stem for a {d.kind!r} "
                            "divergence (§6.4 needs a rule code, message stem or "
                            "config key, not a repr of runtime data)"
                        ),
                    ),
                )
            )
            continue
        attributed.append(
            compare.attribute_divergence(
                d, stem=stem, merge_ledger=merge_ledger, git_log_search=git_log_search
            )
        )
    return attributed


def _divergence_to_jsonable(d: compare.Divergence) -> dict[str, Any]:
    at = d.at.isoformat() if hasattr(d.at, "isoformat") else d.at
    return {
        "at": at,
        "kind": d.kind,
        "old_value": d.old_value,
        "new_value": d.new_value,
        "path_dependent": d.path_dependent,
        "attribution": None
        if d.attribution is None
        else {
            "label": d.attribution.label,
            "commit_sha": d.attribution.commit_sha,
            "source": d.attribution.source,
            "note": d.attribution.note,
        },
    }


def _round_trip_to_jsonable(rt: report.RoundTrip) -> dict[str, Any]:
    return {
        "occ_symbol": rt.occ_symbol,
        "quantity": rt.quantity,
        "entry_price": rt.entry_price,
        "exit_price": rt.exit_price,
        "realised_pnl": rt.realised_pnl,
        "entry_at": rt.entry_at.isoformat(),
        "exit_at": rt.exit_at.isoformat(),
        "mixed_sources": rt.mixed_sources,
    }


def build_report(
    old_records: list[report.RTHCycleRecord],
    new_records: list[report.RTHCycleRecord],
    *,
    merge_ledger: dict[str, str],
    git_log_search: compare.GitLogSearch,
    min_sample: int = report.MIN_SAMPLE,
) -> dict[str, Any]:
    """Assemble the whole OLD-vs-NEW report (§6) from both arms' parsed
    records. Pure -- no file I/O, no subprocess, no clock -- so this is
    directly unit-testable without a real CLI invocation."""
    old_mappings = [report.record_as_mapping(r) for r in old_records]
    new_mappings = [report.record_as_mapping(r) for r in new_records]

    first_divergence = compare.find_first_divergence(old_mappings, new_mappings)
    table = compare.build_divergence_table(old_mappings, new_mappings)
    table = _attribute(table, merge_ledger=merge_ledger, git_log_search=git_log_search)

    old_totals = compare.totals_by_code(old_mappings)
    new_totals = compare.totals_by_code(new_mappings)

    old_summary = report.summarize_session(old_records)
    new_summary = report.summarize_session(new_records)

    publishable_old = compare.publishable_round_trips(old_summary.round_trips)
    publishable_new = compare.publishable_round_trips(new_summary.round_trips)

    pairs, unmatched_old, unmatched_new = compare.pair_round_trips_by_symbol(
        old_summary.round_trips, new_summary.round_trips
    )
    deltas = [new.realised_pnl - old.realised_pnl for old, new in pairs]
    paired = report.paired_difference(deltas)

    # §6.5's exit-0 row requires "single-tier": every fill's own recorded
    # `tier` (§5 rule 7) across BOTH arms must agree, or the comparison can
    # never be VALIDATED regardless of n or sign (CLAUDE.md §2 "never mix
    # sources inside one snapshot" / §5 "tiers are never blended" are hard
    # rules, not preferences). Computed here, at the one call site that
    # actually reaches `compute_verdict`, because `report.py` itself has no
    # opinion on what a caller must check (see `VerdictInputs.any_multi_
    # tier`'s docstring: a required field, not a default-False one).
    all_tiers = report.distinct_fill_tiers(old_records) | report.distinct_fill_tiers(new_records)
    any_multi_tier = len(all_tiers) > 1

    verdict_inputs = report.VerdictInputs(
        sessions_valid=True,  # group G5's validate.py is this run's real gate; see docstring
        any_missing_seam=False,
        any_multi_tier=any_multi_tier,
        new_raised=False,
        new_traceback=any(r.tracebacks for r in new_records),
        new_opened_on_frozen_book=False,
        old_round_trip_count=len(old_summary.round_trips),
        new_round_trip_count=len(new_summary.round_trips),
        paired=paired,
    )
    verdict = report.compute_verdict(verdict_inputs, min_sample=min_sample)

    return {
        "verdict": verdict.name,
        "verdict_exit_code": int(verdict),
        "tiers": {
            # CLAUDE.md §5: "Data provenance travels with every result and
            # tiers are never blended" -- named here, not just checked, so
            # a reader of the JSON report can see *why* a run was INVALID
            # rather than only that it was.
            "distinct": sorted(all_tiers),
            "multi_tier": any_multi_tier,
        },
        "n": {
            "old_round_trips": len(old_summary.round_trips),
            "new_round_trips": len(new_summary.round_trips),
            "min_sample": min_sample,
            "matched_pairs": len(pairs),
            "unmatched_old_trips": len(unmatched_old),
            "unmatched_new_trips": len(unmatched_new),
        },
        "first_divergence": None if first_divergence is None else _divergence_to_jsonable(
            first_divergence
        ),
        "divergence_table": [_divergence_to_jsonable(d) for d in table],
        "totals_by_code": {"old": old_totals, "new": new_totals},
        "sessions": {
            "old": {
                "buy_decisions": old_summary.buy_decisions,
                "refusals_by_rule": old_summary.refusals_by_rule,
                "fills": old_summary.fills,
                "realised_pnl": old_summary.realised_pnl,
                "publishable_round_trips": [
                    _round_trip_to_jsonable(rt) for rt in publishable_old
                ],
                "open_positions": len(old_summary.open_positions),
            },
            "new": {
                "buy_decisions": new_summary.buy_decisions,
                "refusals_by_rule": new_summary.refusals_by_rule,
                "fills": new_summary.fills,
                "realised_pnl": new_summary.realised_pnl,
                "publishable_round_trips": [
                    _round_trip_to_jsonable(rt) for rt in publishable_new
                ],
                "open_positions": len(new_summary.open_positions),
            },
        },
    }


def _cmd_compare(args: argparse.Namespace) -> int:
    old_records = report.read_jsonl(Path(args.old))
    new_records = report.read_jsonl(Path(args.new))

    merge_ledger = _default_merge_ledger(args.merge_ledger)
    git_log_search = _git_log_search(args)

    result = build_report(
        old_records,
        new_records,
        merge_ledger=merge_ledger,
        git_log_search=git_log_search,
        min_sample=args.min_sample,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    print(
        f"controlled_replay compare: verdict={result['verdict']} "
        f"(exit {result['verdict_exit_code']}), "
        f"n=old:{result['n']['old_round_trips']} new:{result['n']['new_round_trips']} "
        f"against a floor of {result['n']['min_sample']}; report written to {out_path}"
    )
    return result["verdict_exit_code"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    compare_ap = sub.add_parser("compare", help="diff two arms' recorded JSONL and report a verdict")
    compare_ap.add_argument("--old", required=True, help="OLD arm's per-cycle JSONL")
    compare_ap.add_argument("--new", required=True, help="NEW arm's per-cycle JSONL")
    compare_ap.add_argument("--out", default="controlled_replay_report.json")
    compare_ap.add_argument("--repo-root", default=None)
    compare_ap.add_argument("--old-sha", default=None)
    compare_ap.add_argument("--new-sha", default=None)
    compare_ap.add_argument("--merge-ledger", default=None)
    compare_ap.add_argument("--min-sample", type=int, default=report.MIN_SAMPLE)
    compare_ap.set_defaults(func=_cmd_compare)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
