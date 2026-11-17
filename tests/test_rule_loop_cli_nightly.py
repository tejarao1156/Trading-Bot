"""``scripts/rule_loop.py`` nightly, approve and canary (LEARNING-LOOP T3.1, T3.2, T3.4).

The command line is a thin door over ``tbot.shadow_learning.rules.research``; these tests check the
door: what it prints, what it refuses and that a refusal writes nothing. Every test is named after
the mistake it guards.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.research import loop_db, stage_engine

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rule_loop.py"
EVENING = dt.datetime(2026, 11, 17, 17, 30, tzinfo=ET)


def _load_script():
    spec = importlib.util.spec_from_file_location("rule_loop_script_nightly_cli", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script = _load_script()


def run(tmp_path, *argv, now=EVENING, **kw):
    cache = tmp_path / "config_cache.json"
    cache.write_text("{}")
    out = io.StringIO()
    base = ["--rules-root", str(tmp_path / "rules"), "--config-cache", str(cache),
            "--trials-json", str(tmp_path / "trials.json")]
    code = script.main([*base, *argv], env={}, now=now, out=out, **kw)
    return code, out.getvalue()


def _promotion(tmp_path, *, run_status="complete", approved=0):
    conn = loop_db.open_db(tmp_path / "out")
    conn.execute("INSERT INTO run VALUES ('r1', '2027-05-03', 'a', 'b', 'abc', ?)", (run_status,))
    conn.execute("INSERT INTO promotion(rule_id, version, rule_hash, paper_setting_key, "
                 "paper_setting_value_json, s6_passed_at, run_id, approved) VALUES "
                 "('long_term@one_a_day', 1, 'h', 'long_term_max_fires_per_day', '1', "
                 "'2027-05-03T21:05:00+00:00', 'r1', ?)", (approved,))
    conn.commit()
    conn.close()


def test_the_nightly_command_ran_with_the_switch_missing(tmp_path):
    code, text = run(tmp_path, "nightly", "--data-dir", str(tmp_path / "data"),
                     "--out-dir", str(tmp_path / "out"), swap_free_mb=lambda: 8192.0)
    assert code == 0 and "OFF" in text and "not in the configuration" in text
    assert not (tmp_path / "out").exists()


def test_the_nightly_command_started_in_the_forbidden_hours(tmp_path):
    code, text = run(tmp_path, "nightly", "--data-dir", str(tmp_path / "data"),
                     "--out-dir", str(tmp_path / "out"),
                     now=dt.datetime(2026, 11, 18, 6, 0, tzinfo=ET))
    assert code == 1 and "REFUSED" in text and "compacted" in text
    assert not (tmp_path / "out").exists()


def test_the_nightly_command_defaulted_its_output_to_a_folder_it_did_not_name(tmp_path):
    args = script.build_parser().parse_args(["nightly"])
    assert args.out_dir is None and args.data_dir == str(script.DATA_DIR)
    assert args.swap_floor_mb == 1024.0 and args.budget_minutes == 45.0
    assert args.s6_resamples == stats.S6_RESAMPLES == 20_000


def test_the_nightly_command_took_a_malformed_rerun_date(tmp_path):
    code, text = run(tmp_path, "nightly", "--rerun", "yesterday")
    assert code == 2 and text.startswith("error:") and not (tmp_path / "out").exists()


# ------------------------------------------------------------------------------- approve
def test_approve_worked_without_a_loop_database(tmp_path):
    code, text = run(tmp_path, "approve", "long_term@one_a_day", "--words", "yes",
                     "--out-dir", str(tmp_path / "out"))
    assert code == 1 and "no loop database" in text
    assert not (tmp_path / "out").exists()                 # asking created nothing


def test_approve_worked_without_an_s6_pass(tmp_path):
    loop_db.open_db(tmp_path / "out").close()
    code, text = run(tmp_path, "approve", "long_term@one_a_day", "--words", "yes",
                     "--out-dir", str(tmp_path / "out"))
    assert code == 1 and "REFUSED" in text and "no S6 promotion row" in text


def test_approve_stored_the_words_changed_and_said_what_it_approved(tmp_path):
    _promotion(tmp_path)
    words = "Yes -- apply it,  but only this one."
    code, text = run(tmp_path, "approve", "long_term@one_a_day", "--words", words,
                     "--out-dir", str(tmp_path / "out"))
    assert code == 0 and "APPROVED long_term@one_a_day version 1" in text
    assert "long_term_max_fires_per_day = 1" in text
    conn = loop_db.open_db(tmp_path / "out")
    assert conn.execute("SELECT approved, approved_words FROM promotion").fetchone() == (1, words)
    again, text2 = run(tmp_path, "approve", "long_term@one_a_day", "--words", "other",
                       "--out-dir", str(tmp_path / "out"))
    assert again == 1 and "already approved" in text2


def test_approve_accepted_a_pass_from_a_run_that_never_completed(tmp_path):
    _promotion(tmp_path, run_status="failed")
    code, text = run(tmp_path, "approve", "long_term@one_a_day", "--words", "yes",
                     "--out-dir", str(tmp_path / "out"))
    assert code == 1 and "not complete" in text


def test_approve_took_no_words():
    with pytest.raises(SystemExit):
        script.build_parser().parse_args(["approve", "long_term@one_a_day"])


# -------------------------------------------------------------------------------- canary
def test_a_canary_of_a_few_series_passed(tmp_path):
    code, text = run(tmp_path, "canary", "--out-dir", str(tmp_path / "out"), "--series", "12",
                     "--resamples", "300")
    assert code == 1 and "NOT passed" in text and "not complete" in text
    conn = loop_db.open_db(tmp_path / "out")
    assert stage_engine.canary_passed(conn) is False
    body = json.loads(conn.execute("SELECT value FROM meta WHERE key='canary'").fetchone()[0])
    assert body["series_per_shape"] == 12 and body["passed"] is False and body["seed"] == 20261117


def test_a_canary_at_a_lower_resample_count_than_s6_passed(tmp_path, monkeypatch):
    # a stub that "passes" at the full 10,000 series, but with 300 resamples a decision: it does
    # not test the decision S6 makes, so it is kept and never counts
    passing = stats.CanaryResult(10_000, stats.S6_ALPHA_ONE_SIDED, 46, {}, {}, True, True, (),
                                 True)
    monkeypatch.setattr(script.stats, "canary", lambda **kw: passing)
    code, text = run(tmp_path, "canary", "--out-dir", str(tmp_path / "out"), "--resamples", "300")
    assert code == 1 and "NOT passed" in text
    conn = loop_db.open_db(tmp_path / "out")
    assert stage_engine.canary_passed(conn) is False
    body = json.loads(conn.execute("SELECT value FROM meta WHERE key='canary'").fetchone()[0])
    assert any("resamples" in r for r in body["incomplete_reasons"])


def test_a_canary_at_the_registered_level_did_not_pass(tmp_path, monkeypatch):
    passing = stats.CanaryResult(10_000, stats.S6_ALPHA_ONE_SIDED, 46, {}, {}, True, True, (),
                                 True)
    monkeypatch.setattr(script.stats, "canary", lambda **kw: passing)
    code, text = run(tmp_path, "canary", "--out-dir", str(tmp_path / "out"))
    assert code == 0 and "PASSED" in text
    assert stage_engine.canary_passed(loop_db.open_db(tmp_path / "out")) is True
