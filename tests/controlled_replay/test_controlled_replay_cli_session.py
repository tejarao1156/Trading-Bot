"""CR-6-FOLLOW: `scripts/controlled_replay.py validate` -- the one caller the CR-6
loader (`inputs.load_session`) had, and the writer the `compare --validation-report`
input had.

Before this subcommand, `load_session` was called by its own `main()` and by tests,
and `validate.write_validation_report` by tests alone: the script's docstring said it
"starts at: two JSONL files already exist". A recorded day could be loaded and
described, and nothing in the replay tool consumed it. A component that is built,
tested and never called is not a feature.

The chain these tests pin, each link named:

    stores (book parquet, ledger COPY, log)  -> inputs.load_session
    arm's per-cycle JSONL + the loaded day   -> validate V1, V2, V3, V5
    -> validate.write_validation_report      -> `compare --validation-report`

What `validate` does NOT run is as load-bearing as what it does: V4, V6, V7, V8 and V9
need inputs a recorded day and one arm's JSONL do not contain, and V4 and V7 are
gating, so a session this subcommand judged can never be called valid yet. That is
the honest answer (design §7: "not measurable from what was recorded" is a valid
result), and it is the exit code, not a banner.

Every session here is the miniature built in the real stores' shapes
(`_session_fixture.py`); nothing reads `~/.trading-bot`.
"""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path

import pytest

from research.controlled_replay import inputs as m
from research.controlled_replay import validate
from research.controlled_replay.report import RTHCycleRecord, VerdictExit, write_jsonl
from tests.controlled_replay import _session_fixture as fx

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "controlled_replay.py"
TOLERANCES_PATH = REPO / "research" / "controlled_replay" / "tolerances.json"
DAY = fx.DAY


def _load_cli():
    spec = importlib.util.spec_from_file_location("controlled_replay_cli_session", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cli = _load_cli()


def _arm(*, buy: bool = True, exit_: bool = True, level: str = "L3") -> list[RTHCycleRecord]:
    """The arm's per-cycle record for the miniature day: what the bot logged and did.
    Identity replay: the same level, candidate count and chain the log carries, the buy
    at the cycle the decision row names and the exit where the sell fill belongs."""
    out = []
    for i in range(fx.N_CYCLES):
        out.append(
            RTHCycleRecord(
                at=fx.cycle_clock(i), segment_sha="arm", level=level, acting_level=level,
                market_open=True, news_items=516, clusters=0, chain_contracts=5142,
                candidates=0,
                orders=(
                    [{"side": "buy", "occ": fx.OCC, "limit": 0.90}]
                    if buy and i == fx.BUY_CYCLE else []
                ),
                exits=([{"occ": fx.OCC}] if exit_ and i == fx.SELL_CYCLE else []),
            )
        )
    return out


def _args(session: fx.MiniSession, arm_path: Path, out: Path, *extra: str) -> list[str]:
    return [
        "validate", "--session", DAY.isoformat(), "--arm", str(arm_path),
        "--book-root", str(session.book_root), "--ledger-copy", str(session.ledger),
        "--log", str(session.log), "--out", str(out), "--tolerances", str(TOLERANCES_PATH),
        *extra,
    ]


@pytest.fixture
def day(tmp_path):
    s = fx.build_session(tmp_path / "stores", ledger_hook=fx.seed_one_round_trip)
    arm_path = tmp_path / "arm.jsonl"
    write_jsonl(_arm(), arm_path)
    return s, arm_path, tmp_path / "validation.json"


# ---------------------------------------------------------------------------
# the loader has a caller, and the caller is reachable from the entry point
# ---------------------------------------------------------------------------


def test_the_recorded_session_loader_had_no_caller_in_the_replay_script():
    """Structural, like `test_every_endpoint_the_api_serves_has_a_reader_in_the_page`:
    the script must contain a call to `load_session`, inside a function an argparse
    subcommand actually dispatches to. A loader nobody reaches from `main` is the
    defect; a test that calls it directly proves only that it works."""
    tree = ast.parse(SCRIPT.read_text())
    callers = {
        fn.name
        for fn in ast.walk(tree)
        if isinstance(fn, ast.FunctionDef)
        for node in ast.walk(fn)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "load_session"
    }
    dispatched = {
        kw.value.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "set_defaults"
        for kw in node.keywords
        if kw.arg == "func" and isinstance(kw.value, ast.Name)
    }
    assert callers, "scripts/controlled_replay.py never calls load_session"
    assert callers & dispatched, (
        f"{sorted(callers)} call load_session but no subcommand dispatches to them "
        f"(dispatched: {sorted(dispatched)})"
    )


def test_the_replay_script_could_not_load_a_recorded_day(day, monkeypatch, capsys):
    """Behavioural, end to end: `validate` loads the recorded day THROUGH
    `inputs.load_session` (spied), judges the arm against it, and writes the evidence
    `compare` reads. V1/V2/V3/V5 ran on a NON-EMPTY live side -- zero live events would
    'pass' vacuously -- and the book's source and tier travel in what it prints."""
    s, arm_path, out = day
    real_load = m.load_session
    calls: list[tuple] = []

    def spy(session_date, **kwargs):
        calls.append((session_date, kwargs))
        return real_load(session_date, **kwargs)

    monkeypatch.setattr(cli.inputs, "load_session", spy)
    code = cli.main(_args(s, arm_path, out))

    assert len(calls) == 1
    assert calls[0][0] == DAY
    assert Path(calls[0][1]["ledger_copy"]) == s.ledger
    assert Path(calls[0][1]["book_root"]) == s.book_root
    assert Path(calls[0][1]["log_path"]) == s.log
    assert calls[0][1]["book_visibility"] == m.BOOK_VISIBILITY_STRICT

    payload = json.loads(out.read_text())
    (session,) = payload["sessions"]
    assert session["session"] == DAY.isoformat() and session["seam_missing"] is False
    checks = session["checks"]
    assert sorted(checks) == [
        "V1_level_match", "V2_candidate_count", "V3_buy_match", "V5_exit_match"
    ]
    assert all(c["passed"] for c in checks.values()), checks
    assert checks["V1_level_match"]["measured"]["total"] == fx.N_CYCLES
    assert checks["V2_candidate_count"]["measured"]["total"] == fx.N_CYCLES
    assert checks["V3_buy_match"]["measured"]["live_total"] == 1
    assert checks["V3_buy_match"]["measured"]["matched"] == 1
    assert checks["V5_exit_match"]["measured"]["live_total"] == 1
    assert checks["V5_exit_match"]["measured"]["matched"] == 1

    printed = capsys.readouterr().out
    assert "cboe_delayed" in printed and "recorded_delayed" in printed  # provenance travels
    assert code == VerdictExit.INVALID.value


def test_a_gating_check_that_never_ran_counted_as_passed(day, capsys):
    """V4 and V7 are gating (tolerances.json) and `validate` cannot compute them from a
    recorded day and one arm's JSONL. Four checks passed; the session is still INVALID,
    the exit code says so, and the output names every check it did not run and why."""
    s, arm_path, out = day
    code = cli.main(_args(s, arm_path, out))
    printed = capsys.readouterr().out
    assert code == VerdictExit.INVALID.value
    assert "INVALID" in printed
    for check_id in ("V4_refusal_counts", "V7_drive_match"):
        assert f"not run: {check_id}" in printed, printed
    tolerances = validate.load_tolerances(TOLERANCES_PATH)
    (session,) = validate.load_validation_report(out, tolerances=tolerances)
    assert not validate.session_is_valid(session, tolerances)


# ---------------------------------------------------------------------------
# the writer has a reader: compare consumes what validate wrote
# ---------------------------------------------------------------------------


def test_a_validation_report_nothing_wrote_was_the_only_input_to_compare(day, tmp_path):
    """`compare --validation-report` had a reader (`load_validation_report`) and no
    writer outside tests. Here the file `validate` wrote is the one `compare` reads:
    the verdict is INVALID, and the note names exactly the two gating checks nothing
    ran -- V1, V2, V3 and V5 are not in it, because they passed."""
    s, arm_path, out = day
    cli.main(_args(s, arm_path, out))
    report_path = tmp_path / "report.json"
    code = cli.main([
        "compare", "--old", str(arm_path), "--new", str(arm_path), "--out", str(report_path),
        "--validation-report", str(out), "--tolerances", str(TOLERANCES_PATH),
    ])
    payload = json.loads(report_path.read_text())
    assert code == VerdictExit.INVALID.value
    assert payload["validation"]["sessions_valid"] is False
    note = payload["validation"]["note"]
    assert DAY.isoformat() in note
    assert "failed V4_refusal_counts, V7_drive_match" in note, note


def test_an_arm_that_missed_a_buy_was_validated(day, tmp_path):
    """The negative control: the same recorded day judges a WRONG arm wrong. A check
    that passes both ways is decoration."""
    s, _, out = day
    broken = tmp_path / "broken.jsonl"
    write_jsonl(_arm(buy=False), broken)
    cli.main(_args(s, broken, out))
    (session,) = json.loads(out.read_text())["sessions"]
    assert session["checks"]["V3_buy_match"]["passed"] is False
    assert session["checks"]["V3_buy_match"]["measured"]["live_total"] == 1
    assert session["checks"]["V3_buy_match"]["measured"]["matched"] == 0
    assert session["checks"]["V1_level_match"]["passed"] is True  # nothing else moved

    wrong_level = tmp_path / "wrong_level.jsonl"
    write_jsonl(_arm(level="L1"), wrong_level)
    cli.main(_args(s, wrong_level, out))
    (session,) = json.loads(out.read_text())["sessions"]
    assert session["checks"]["V1_level_match"]["passed"] is False

    no_exit = tmp_path / "no_exit.jsonl"
    write_jsonl(_arm(exit_=False), no_exit)
    cli.main(_args(s, no_exit, out))
    (session,) = json.loads(out.read_text())["sessions"]
    assert session["checks"]["V5_exit_match"]["passed"] is False


# ---------------------------------------------------------------------------
# what the loader refuses, the script refuses -- and writes nothing
# ---------------------------------------------------------------------------


def test_a_session_with_a_recording_gap_was_validated_anyway(tmp_path, capsys):
    """Twenty minutes with a chain in the log and no recorded book: the loader raises
    `SessionRecordingGap` rather than serve the last book as current. The script must
    not turn that into a validation, and must not leave a report behind that a later
    `compare` could read."""
    s = fx.build_session(
        tmp_path / "stores", ledger_hook=fx.seed_one_round_trip, no_book_for=range(100, 121)
    )
    arm_path, out = tmp_path / "arm.jsonl", tmp_path / "validation.json"
    write_jsonl(_arm(), arm_path)
    code = cli.main(_args(s, arm_path, out))
    printed = capsys.readouterr().out
    assert code == VerdictExit.INVALID.value
    assert "REFUSED" in printed and "book_stale" in printed
    assert not out.exists()


def test_the_live_ledger_reached_the_replay_script(day, monkeypatch, capsys):
    """The loader refuses the live ledger's own path (a replay reads a COPY). The script
    passes `--ledger-copy` straight through, so that refusal is what the operator sees:
    exit 2, the cause named, no report."""
    s, arm_path, out = day
    monkeypatch.setattr(m, "live_ledger_paths", lambda: (s.ledger,))
    code = cli.main(_args(s, arm_path, out))
    printed = capsys.readouterr().out
    assert code == VerdictExit.INVALID.value
    assert "REFUSED" in printed and "live ledger" in printed
    assert not out.exists()


def test_a_missing_ledger_copy_was_a_traceback_not_a_refusal(day, capsys):
    s, arm_path, out = day
    s.ledger.unlink()
    code = cli.main(_args(s, arm_path, out))
    printed = capsys.readouterr().out
    assert code == VerdictExit.INVALID.value
    assert "REFUSED" in printed and "ledger copy not found" in printed
    assert not out.exists()


def test_the_book_visibility_choice_never_reached_the_loader(tmp_path, capsys):
    """The Webull chain is read seconds AFTER its cycle's stamp, so the strict rule
    (visible only from `ingest_ts`) leaves a cycle with no book and the day is refused,
    with the opt-in named. `--book-visibility ingesting_cycle` is that opt-in; if the
    flag were parsed and dropped, the same day would still be refused."""
    s = fx.build_session(tmp_path / "stores", ledger_hook=fx.seed_one_round_trip, book_lag_s=5.0)
    arm_path, out = tmp_path / "arm.jsonl", tmp_path / "validation.json"
    write_jsonl(_arm(), arm_path)

    strict = cli.main(_args(s, arm_path, out))
    assert strict == VerdictExit.INVALID.value and not out.exists()
    assert "ingesting_cycle" in capsys.readouterr().out

    code = cli.main(_args(s, arm_path, out, "--book-visibility", "ingesting_cycle"))
    assert out.exists()
    (session,) = json.loads(out.read_text())["sessions"]
    assert session["checks"]["V1_level_match"]["measured"]["total"] == fx.N_CYCLES
    assert code == VerdictExit.INVALID.value  # still: V4 and V7 were not run
