"""The report file ``rule_loop_report/1`` (CONTRACT-wave3 section 3; LEARNING-LOOP T3.1, T3.5).

G9's route and panel read this file; every key and its meaning is a contract. Every test is named
after the mistake it guards: a zero where nothing was measured, a half-written file, a file over the
cap that said nothing about what it cut, a control counted as a rule.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.market_calendar import session_for
from tbot.shadow_learning.rules.research import loop_db, report
from tests.test_rule_loop_stages import (
    START,
    TIER,
    conn,  # noqa: F401  (the fixture)
    days,
    facts,
    gate,
    put_row,
    put_sessions,
)

NOW = dt.datetime(2026, 12, 4, 23, 0, tzinfo=dt.UTC)

CONTRACT_KEYS = {"schema", "session_date", "written_at", "run_id", "run_complete", "coverage",
                 "registry", "funnel", "rules", "retirements", "mistakes", "spend",
                 "failure_check", "notes"}
RULE_KEYS = {"rule_id", "version", "origin", "kind", "stage", "exposure_sessions",
             "judged_sessions", "lots_today", "net_today", "net_total", "vs_arm_s", "vs_arm_r",
             "next_judgement", "reason_none", "labels"}


def build(conn, rules, controls=(), *, day, **over):  # noqa: F811
    inputs = report.ReportInputs(
        session=day, run_id=f"{day}#x", run_complete=True, rules=rules, controls=controls,
        trials_total=101, canary_ok=False, coverage={"tier": TIER, "minutes": 312, "share": 0.8,
                                                      "judged": False, "reason": "under the line"},
        spend={"counted_dollars": 33.0, "guard_dollars": 100.0}, **over)
    return report.build_report(conn, inputs, now=NOW)


def test_the_report_dropped_a_key_the_contract_promised(conn):  # noqa: F811
    rule = facts()
    cal = put_sessions(conn, rule, [10.0, -4.0, 6.0])
    gate(conn, [rule], cal[-1])
    body = build(conn, [rule], day=cal[-1])
    assert set(body) >= CONTRACT_KEYS
    assert body["schema"] == "rule_loop_report/1" and body["session_date"] == cal[-1].isoformat()
    assert set(body["rules"][0]) >= RULE_KEYS
    assert set(body["funnel"]) == {f"S{i}" for i in range(8)}
    assert {"registered", "candidates", "observed", "controls", "trials_total",
            "judgements_spent", "judgements_cap"} <= set(body["registry"])
    assert body["registry"]["judgements_cap"] == 14 and body["registry"]["trials_total"] == 101
    assert body["coverage"]["share"] == 0.8 and body["spend"]["counted_dollars"] == 33.0
    json.dumps(body)                                  # a plain document: nothing to repair on read


def test_the_failure_check_was_claimed_before_it_was_built(conn):  # noqa: F811
    body = build(conn, [facts()], day=START)
    assert body["failure_check"] == {"status": "not_run", "detail": "T5.6 not built"}


def test_a_session_with_no_judged_net_was_reported_as_zero(conn):  # noqa: F811
    rule = facts("quiet")
    cal = put_sessions(conn, rule, [None, None], judged=False, exposure=False, lots_closed=False)
    gate(conn, [rule], cal[-1])
    row = build(conn, [rule], day=cal[-1])["rules"][0]
    assert row["net_today"] is None and row["net_total"] is None
    assert row["vs_arm_s"] is None and row["vs_arm_r"] is None
    assert row["exposure_sessions"] == 0 and row["judged_sessions"] == 0


def test_the_rule_row_said_the_wrong_things_about_a_rule_with_a_record(conn):  # noqa: F811
    rule = facts()
    cal = put_sessions(conn, rule, [10.0, -4.0, 6.0, 20.0])
    gate(conn, [rule], cal[-1])
    row = build(conn, [rule], day=cal[-1])["rules"][0]
    assert row["stage"] == "S4" and row["kind"] == "rule" and row["origin"] == "claude"
    assert row["net_today"] == 20.0 and row["lots_today"] == 1
    assert row["net_total"] == pytest.approx(32.0)
    assert row["exposure_sessions"] == 4 and row["judged_sessions"] == 4
    assert row["next_judgement"] == "at 100 exposure sessions (4 so far)"
    assert "virtual replay, not paper" in row["labels"]


def test_a_control_was_counted_as_a_rule(conn):  # noqa: F811
    rule, control = facts(), facts("long_term@base", status="control")
    cal = put_sessions(conn, rule, [1.0, 2.0])
    gate(conn, [rule], cal[-1])
    body = build(conn, [rule], [control], day=cal[-1])
    kinds = {r["rule_id"]: r["kind"] for r in body["rules"]}
    assert kinds == {"rule_a": "rule", "long_term@base": "control"}
    assert body["registry"]["controls"] == 1 and body["registry"]["registered"] == 2
    assert body["registry"]["candidates"] == 1
    ctl = next(r for r in body["rules"] if r["kind"] == "control")
    assert ctl["stage"] == "control" and "not counted as a rule" in " ".join(ctl["labels"])
    assert "never judged" in ctl["next_judgement"]
    assert all(m["rule_id"] != "long_term@base" for m in body["mistakes"])
    assert body["funnel"]["S0"] == 1                          # a control is not a funnel entry


def test_the_watched_record_was_pooled_with_the_forward_record(conn):  # noqa: F811
    rule = facts("watched", status="observed")
    winners = put_sessions(conn, rule, [400.0] * 5, first=START)
    gate(conn, [rule], winners[-1])                           # S3 fills a slot tonight
    later = days(2, winners[-1] + dt.timedelta(days=1))
    loop_db.insert_rows(conn, "session_result", [{
        "rule_id": "watched", "version": 1, "tier": TIER, "session_date": d.isoformat(),
        "judged": 1, "exposure": 1, "lots": 1, "net": -7.0, "rule_hash": rule.rule_hash,
        "kind": "rule"} for d in later])
    row = build(conn, [rule], day=later[-1])["rules"][0]
    assert row["net_total"] == pytest.approx(-14.0) and row["exposure_sessions"] == 2
    assert row["watched_net"] == pytest.approx(2000.0) and row["watched_exposure_sessions"] == 5


def test_the_share_of_net_from_modelled_and_stale_prices_was_not_shown(conn):  # noqa: F811
    rule = facts()
    cal = put_sessions(conn, rule, [100.0, 100.0])
    conn.execute("UPDATE session_result SET modelled_net = 40.0, carried_net = 25.0, "
                 "stale_marks = 2 WHERE session_date = ?", (cal[-1].isoformat(),))
    gate(conn, [rule], cal[-1])
    row = build(conn, [rule], day=cal[-1])["rules"][0]
    assert row["modelled_net"] == 40.0 and row["carried_net"] == 25.0 and row["stale_marks"] == 2
    assert row["modelled_share"] == pytest.approx(40.0 / 200.0)
    assert row["carried_share"] == pytest.approx(25.0 / 200.0)


def test_a_retirement_of_another_night_was_listed_tonight(conn):  # noqa: F811
    rule = facts()
    cal = put_sessions(conn, rule, [-400.0 + 3.0 * ((-1) ** i) for i in range(60)])
    ev = gate(conn, [rule], cal[-1])                          # retired tonight, at the cutoff
    assert ev.retired
    cutoff = loop_db.utc_iso(session_for(cal[-1]).close + dt.timedelta(minutes=5))
    conn.execute("UPDATE session SET notes_json = ? WHERE session_date = ?",
                 (json.dumps({"cutoff_utc": cutoff}), cal[-1].isoformat()))
    body = build(conn, [rule], day=cal[-1])
    assert [r["rule_id"] for r in body["retirements"]] == ["rule_a"]
    assert "safety net" in body["retirements"][0]["reason"]
    assert body["rules"][0]["stage"] == "RETIRED"
    conn.execute("UPDATE session SET notes_json = ? WHERE session_date = ?",
                 (json.dumps({"cutoff_utc": "2000-01-01T00:00:00+00:00"}), cal[-1].isoformat()))
    assert build(conn, [rule], day=cal[-1])["retirements"] == []


def test_a_failed_runs_report_claimed_to_be_complete(conn):  # noqa: F811
    inputs = report.ReportInputs(session=START, run_id=None, run_complete=False, rules=[],
                                 controls=[], trials_total=None, canary_ok=False,
                                 notes=["the run for 2026-12-01 FAILED: x"])
    body = report.build_report(conn, inputs, now=NOW)
    assert body["run_complete"] is False and body["run_id"] is None
    assert body["coverage"]["share"] is None and "no coverage" in body["coverage"]["reason"]
    assert body["spend"] is None and body["registry"]["trials_total"] is None


def test_a_naive_clock_stamped_the_report(conn):  # noqa: F811
    inputs = report.ReportInputs(session=START, run_id=None, run_complete=False, rules=[],
                                 controls=[], trials_total=None, canary_ok=False)
    with pytest.raises(ValueError, match="timezone"):
        report.build_report(conn, inputs, now=dt.datetime(2026, 12, 4, 23, 0))


def test_the_written_at_stamp_was_not_in_eastern_time(conn):  # noqa: F811
    body = build(conn, [facts()], day=START)
    assert body["written_at"].endswith("-05:00")             # 18:00 EST


# --------------------------------------------------------------------------- the file
def _body(session="2026-12-04", **over):
    body = {"schema": report.REPORT_SCHEMA, "session_date": session, "written_at": "x",
            "run_id": "r", "run_complete": True, "coverage": {}, "registry": {}, "funnel": {},
            "rules": [], "retirements": [], "mistakes": [], "spend": None,
            "failure_check": {"status": "not_run", "detail": "T5.6 not built"}, "notes": []}
    body.update(over)
    return body


def test_the_report_file_was_not_written_in_both_places(tmp_path):
    dated, latest, trimmed = report.write_report(tmp_path, _body())
    assert dated == tmp_path / "rule_loop" / "2026-12-04.json" and trimmed == []
    assert latest == tmp_path / "rule_loop" / "latest.json"
    assert dated.read_bytes() == latest.read_bytes()
    assert json.loads(dated.read_text())["schema"] == "rule_loop_report/1"


def test_a_newer_report_left_an_older_one_as_latest(tmp_path):
    report.write_report(tmp_path, _body("2026-12-03"))
    report.write_report(tmp_path, _body("2026-12-04"))
    assert json.loads((tmp_path / "rule_loop" / "latest.json").read_text())["session_date"] == \
        "2026-12-04"
    assert (tmp_path / "rule_loop" / "2026-12-03.json").exists()


def test_a_report_over_the_cap_was_written_whole_and_said_nothing(tmp_path):
    big = _body(notes=["a" * 200] * 4000, mistakes=[{"rule_id": f"r{i}", "text": "b" * 200}
                                                  for i in range(3000)])
    dated, latest, trimmed = report.write_report(tmp_path, big)
    assert dated.stat().st_size <= report.SIZE_CAP_BYTES
    assert dated.read_bytes() == latest.read_bytes()
    body = json.loads(dated.read_text())
    assert any(n.startswith("trimmed:") for n in body["notes"]) and trimmed
    assert "lost" in body["notes"][-1] and "512 KB" in body["notes"][-1]
    assert body["schema"] == "rule_loop_report/1" and body["failure_check"]["status"] == "not_run"


def test_a_report_under_the_cap_was_trimmed(tmp_path):
    _d, _l, trimmed = report.write_report(tmp_path, _body(notes=["x"] * 10))
    assert trimmed == []


def test_a_reader_saw_half_a_report_when_the_write_failed(tmp_path, monkeypatch):
    report.write_report(tmp_path, _body("2026-12-03"))
    before = (tmp_path / "rule_loop" / "latest.json").read_bytes()
    import os
    real = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:                                   # the second file of the pair
            raise OSError("disk full")
        return real(src, dst)
    monkeypatch.setattr(os, "replace", flaky)
    with pytest.raises(OSError):
        report.write_report(tmp_path, _body("2026-12-04"))
    leftovers = [p.name for p in (tmp_path / "rule_loop").iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []                                    # no temp file left behind
    assert (tmp_path / "rule_loop" / "latest.json").read_bytes() == before   # not half of the new


def test_the_net_carried_from_before_the_clock_was_shown_as_part_of_the_forward_record(conn):  # noqa: F811
    rule = facts("watched", status="observed")
    d = days(5)
    put_row(conn, rule, d[1], judged=0, exposure=0, lots=0, net=None, carried_net=None,
            closed_net=None, raw_net=-85.0)
    gate(conn, [rule], d[1])
    put_row(conn, rule, d[2], net=-55.0, carried_net=-85.0, raw_net=30.0)
    row = build(conn, [rule], day=d[2])["rules"][0]
    assert row["net_total"] == 30.0 and row["carried_net"] == 0.0     # forward record: its own
    assert row["watched_carried_in_net"] == -85.0                      # the rest is watched record


def test_a_measured_zero_carry_before_the_clock_was_reported_as_no_value(conn):  # noqa: F811
    rule = facts()
    cal = put_sessions(conn, rule, [10.0, -4.0])          # clock at registration: nothing before it
    gate(conn, [rule], cal[-1])
    row = build(conn, [rule], day=cal[-1])["rules"][0]
    assert row["watched_carried_in_net"] == 0.0 and row["watched_carried_in_net"] is not None
    watched = facts("watched", status="observed")           # no clock yet: no figure at all
    row_w = build(conn, [watched], day=cal[-1])["rules"][0]
    assert row_w["watched_carried_in_net"] is None


# ------------------------------------------------------ the MACD-cross record (LEARNING-LOOP T1.5, G12)
def test_the_macd_cross_record_changed_the_contracts_keys(conn):  # noqa: F811
    """The record is one more key. Every key the contract promised stays, with its meaning, and the
    record is left out of the file when nothing was given (a reader sees no key, not a zero)."""
    rule = facts()
    cal = put_sessions(conn, rule, [10.0, -4.0, 6.0])
    gate(conn, [rule], cal[-1])
    plain = build(conn, [rule], day=cal[-1])
    assert "macd_cross_record" not in plain
    record = {"label": "record only", "status": "insufficient", "windows": 3}
    with_record = build(conn, [rule], day=cal[-1], macd_cross_record=record)
    assert with_record["macd_cross_record"] == record
    assert set(with_record) - {"macd_cross_record"} == set(plain)
    assert set(with_record) >= CONTRACT_KEYS
    for key in plain:
        if key not in ("written_at",):
            assert with_record[key] == plain[key], key
    json.dumps(with_record)


def test_the_macd_cross_record_was_counted_as_a_rule_or_a_stage(conn):  # noqa: F811
    """The record is no row of ``rules``, no funnel stage and no registry count."""
    rule = facts()
    cal = put_sessions(conn, rule, [10.0, -4.0, 6.0])
    gate(conn, [rule], cal[-1])
    a = build(conn, [rule], day=cal[-1])
    b = build(conn, [rule], day=cal[-1], macd_cross_record={"status": "undecided"})
    assert a["rules"] == b["rules"] and a["funnel"] == b["funnel"]
    assert a["registry"] == b["registry"] and a["mistakes"] == b["mistakes"]


def test_the_macd_cross_record_was_a_reference_into_the_caller(conn):  # noqa: F811
    rule = facts()
    cal = put_sessions(conn, rule, [10.0])
    record = {"status": "insufficient"}
    body = build(conn, [rule], day=cal[-1], macd_cross_record=record)
    body["macd_cross_record"]["status"] = "changed"
    assert record["status"] == "insufficient"
