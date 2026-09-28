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
