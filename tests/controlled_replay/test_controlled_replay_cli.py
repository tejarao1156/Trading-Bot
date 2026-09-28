"""Group G4 (§8) of docs/audit/DESIGN-controlled-replay.md:
`scripts/controlled_replay.py` -- the CLI that turns two arms' recorded
JSONL into the OLD-vs-NEW report and exits with §6.5's verdict code.

Loaded by file path, exactly as `tests/test_backfill_reads_its_own_outcome
.py` already loads `scripts/backfill_opening_drive.py` -- `scripts/` is not
a package.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest

from research.controlled_replay.fill_oracle import ReplayFill
from research.controlled_replay.report import RTHCycleRecord, VerdictExit, write_jsonl

REPO = Path(__file__).resolve().parents[2]
UTC = dt.UTC
OCC = "TSLA260925C00400000"


def _load_cli():
    script = REPO / "scripts" / "controlled_replay.py"
    spec = importlib.util.spec_from_file_location("controlled_replay_cli", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cli = _load_cli()


def _fill(qty, price, at):
    return ReplayFill(
        occ_symbol=OCC, quantity=qty, price=price, fees=0.05, filled_at=at,
        spread_at_fill=0.04, tier="modelled_mark", fill_source="cboe_delayed",
        decision_source="cboe_delayed", delay_assumption_s=900.0, oracle_hash="h",
    )


def _record(at, *, level="L4", fills=(), errors=()):
    return RTHCycleRecord(
        at=at, segment_sha="x", level=level, acting_level=level, market_open=True,
        news_items=0, clusters=0, chain_contracts=0, candidates=0,
        fills=list(fills), errors=list(errors),
    )


def test_build_report_is_insufficient_below_the_sample_floor():
    at = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    old_records = [_record(at, fills=[_fill(1, 1.40, at)])]
    new_records = [_record(at, fills=[_fill(1, 1.40, at)])]

    result = cli.build_report(
        old_records, new_records, merge_ledger={}, git_log_search=lambda _s: []
    )
    assert result["verdict"] == "INSUFFICIENT"
    assert result["verdict_exit_code"] == 4


def test_build_report_flags_regression_when_new_has_a_traceback():
    at = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    new = RTHCycleRecord(
        at=at, segment_sha="x", level="L4", acting_level="L4", market_open=True,
        news_items=0, clusters=0, chain_contracts=0, candidates=0,
        tracebacks=["Traceback (most recent call last): ..."],
    )
    result = cli.build_report([], [new], merge_ledger={}, git_log_search=lambda _s: [])
    assert result["verdict"] == "REGRESSION"
    assert result["verdict_exit_code"] == 3


def test_build_report_excludes_mixed_source_trips_from_publishable_findings():
    at1 = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    at2 = dt.datetime(2026, 9, 21, 10, 0, tzinfo=UTC)
    mixed_buy = ReplayFill(
        occ_symbol=OCC, quantity=1, price=1.40, fees=0.05, filled_at=at1,
        spread_at_fill=0.04, tier="modelled_mark", fill_source="cboe_delayed",
        decision_source="nasdaq_chain", delay_assumption_s=900.0, oracle_hash="h",
        mixed_sources=True,
    )
    sell = _fill(-1, 1.60, at2)
    old_records = [_record(at1, fills=[mixed_buy, sell])]

    result = cli.build_report(old_records, [], merge_ledger={}, git_log_search=lambda _s: [])
    assert result["sessions"]["old"]["publishable_round_trips"] == []
    # Still priced and counted, just not published as a finding.
    assert result["sessions"]["old"]["realised_pnl"] != 0.0


def test_cmd_compare_writes_a_report_and_exits_with_the_verdict_code(tmp_path):
    at = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    old_path = tmp_path / "old.jsonl"
    new_path = tmp_path / "new.jsonl"
    write_jsonl([_record(at, fills=[_fill(1, 1.40, at)])], old_path)
    write_jsonl([_record(at, fills=[_fill(1, 1.40, at)])], new_path)
    out_path = tmp_path / "report.json"

    exit_code = cli.main(["compare", "--old", str(old_path), "--new", str(new_path),
                          "--out", str(out_path)])

    assert exit_code == VerdictExit.INSUFFICIENT.value
    assert out_path.exists()
    payload = json.loads(out_path.read_text())
    assert payload["verdict"] == "INSUFFICIENT"


def test_cli_requires_a_subcommand():
    with pytest.raises(SystemExit):
        cli.main([])


# ---------------------------------------------------------------------------
# §6.4 attribution: the search stem must be a literal, not a runtime repr
# ---------------------------------------------------------------------------


def _divergence(*, kind, old_value, new_value=None, path_dependent=False):
    at = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    return cli.compare.Divergence(
        at=at, kind=kind, old_value=old_value, new_value=new_value,
        old_inputs_digest="d1", new_inputs_digest="d2", path_dependent=path_dependent,
    )


def test_attribute_never_searches_a_runtime_value_repr():
    """BLOCKING regression: `stem = f"{d.kind}:{d.old_value!r}"` produced
    strings like `"orders:[{'occ': 'TSLA...', 'qty': 1, ...}]"` that can
    never appear verbatim in a commit's diff, so `git log -S` was searched
    with text guaranteed to return zero hits -- every such divergence was
    silently reported 'unattributed' whether or not a real merged fix
    caused it. A candidate/order dict with no rule-code failures carries no
    literal at all, so it must never reach `git_log_search`.
    """
    d = _divergence(
        kind="orders",
        old_value=[{"occ": OCC, "side": "buy", "qty": 1, "limit": 1.40}],
    )
    calls: list[str] = []
    result = cli._attribute([d], merge_ledger={}, git_log_search=lambda s: calls.append(s) or [])

    assert calls == []  # never searched with nothing literal to find
    assert result[0].attribution.source == "unattributed"
    assert "runtime data" in result[0].attribution.note


def test_attribute_searches_the_literal_rule_code_when_unambiguous():
    """A candidate's own R-code failure (§6.2: "R1-R18, identical in every
    SHA") *is* literal source text, unlike its occ/qty/limit -- when
    exactly one appears, it is the stem searched.
    """
    d = _divergence(
        kind="candidates",
        old_value=[{"occ": OCC, "qty": 1, "limit": 1.40, "failures": [["R9", "quote too old"]]}],
    )
    calls: list[str] = []
    cli._attribute([d], merge_ledger={}, git_log_search=lambda s: calls.append(s) or [])
    assert calls == ["R9"]


def test_attribute_level_divergence_searches_the_level_literal():
    d = _divergence(kind="level", old_value="L4", new_value="L3")
    calls: list[str] = []
    cli._attribute([d], merge_ledger={}, git_log_search=lambda s: calls.append(s) or [])
    assert calls == ["L4"]


def test_attribute_ambiguous_rule_codes_are_unattributed_not_guessed():
    """Two candidates failing on two different rules give no single literal
    to search -- attributing to either one would be a guess, not a search
    result, so this must stay unattributed rather than pick arbitrarily.
    """
    d = _divergence(
        kind="candidates",
        old_value=[
            {"occ": OCC, "failures": [["R9", "quote too old"]]},
            {"occ": OCC + "B", "failures": [["R2", "cost gate"]]},
        ],
    )
    calls: list[str] = []
    result = cli._attribute([d], merge_ledger={}, git_log_search=lambda s: calls.append(s) or [])
    assert calls == []
    assert result[0].attribution.source == "unattributed"


def test_attribute_path_dependent_divergence_is_never_searched_with_no_stem():
    """`path_dependent` divergences already refuse attribution inside
    `compare.attribute_divergence` (§6.3) -- confirm the CLI's own
    stem-selection wrapper does not break that by requiring a stem first.
    """
    d = _divergence(kind="orders", old_value=[{"occ": OCC}], path_dependent=True)
    result = cli._attribute([d], merge_ledger={}, git_log_search=lambda _s: [])
    assert result[0].attribution.source == "path_dependent"


# ---------------------------------------------------------------------------
# §6.5 exit-0 "single-tier": build_report must never validate a comparison
# that blends provenance tiers
# ---------------------------------------------------------------------------


def test_build_report_never_validates_a_multi_tier_comparison():
    """MAJOR regression: design §6.5's exit-0 row requires 'single-tier'
    alongside n>=30 and 'not worse', but `VerdictInputs` had no field for
    it and `build_report` hardcoded nothing that checked it -- a comparison
    whose fills blend, say, `recorded_delayed` and `backfilled_same_vendor`
    provenance could reach VALIDATED. CLAUDE.md is explicit that this is a
    hard rule, not a preference: "never mix sources inside one snapshot"
    (§2) / "tiers are never blended" (§5).
    """
    old_records = []
    new_records = []
    base = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    for i in range(30):
        at = base + dt.timedelta(minutes=i)
        exit_at = at + dt.timedelta(minutes=5)
        occ = f"{OCC}{i}"
        buy = ReplayFill(
            occ_symbol=occ, quantity=1, price=1.00, fees=0.0, filled_at=at,
            spread_at_fill=0.04, tier="recorded_delayed", fill_source="cboe_delayed",
            decision_source="cboe_delayed", delay_assumption_s=900.0, oracle_hash="h",
        )
        sell = ReplayFill(
            occ_symbol=occ, quantity=-1, price=2.00, fees=0.0, filled_at=exit_at,
            spread_at_fill=0.04, tier="backfilled_same_vendor", fill_source="cboe_delayed",
            decision_source="cboe_delayed", delay_assumption_s=900.0, oracle_hash="h",
        )
        old_records.append(_record(at, fills=[buy, sell]))
        new_records.append(_record(at, fills=[buy, sell]))

    result = cli.build_report(
        old_records, new_records, merge_ledger={}, git_log_search=lambda _s: []
    )

    assert result["tiers"]["multi_tier"] is True
    assert sorted(result["tiers"]["distinct"]) == ["backfilled_same_vendor", "recorded_delayed"]
    assert result["verdict"] == "INVALID"
    assert result["verdict_exit_code"] == 2


def test_build_report_single_tier_comparison_can_still_validate():
    """The multi-tier guard must not become "always INVALID": an otherwise
    identical comparison whose fills all carry the same tier must still be
    able to reach VALIDATED.
    """
    old_records = []
    new_records = []
    base = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    for i in range(30):
        at = base + dt.timedelta(minutes=i)
        exit_at = at + dt.timedelta(minutes=5)
        occ = f"{OCC}{i}"
        buy = ReplayFill(
            occ_symbol=occ, quantity=1, price=1.00, fees=0.0, filled_at=at,
            spread_at_fill=0.04, tier="recorded_delayed", fill_source="cboe_delayed",
            decision_source="cboe_delayed", delay_assumption_s=900.0, oracle_hash="h",
        )
        sell = ReplayFill(
            occ_symbol=occ, quantity=-1, price=2.00, fees=0.0, filled_at=exit_at,
            spread_at_fill=0.04, tier="recorded_delayed", fill_source="cboe_delayed",
            decision_source="cboe_delayed", delay_assumption_s=900.0, oracle_hash="h",
        )
        old_records.append(_record(at, fills=[buy, sell]))
        new_records.append(_record(at, fills=[buy, sell]))

    result = cli.build_report(
        old_records, new_records, merge_ledger={}, git_log_search=lambda _s: []
    )

    assert result["tiers"]["multi_tier"] is False
    assert result["verdict"] == "VALIDATED"
    assert result["verdict_exit_code"] == 0
