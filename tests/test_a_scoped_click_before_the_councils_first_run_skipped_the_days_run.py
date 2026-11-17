"""The council's own day gate and a Run Council Now click (G11, 17 Nov 2026).

The council's day is the market date (Eastern). Its normal run is the first pass of that
date, with no wait for the close: it reviews the proposals the tuner wrote after the
PREVIOUS close. So a click can only land before the day's normal run if the sidecar has
not yet made it (down, no credential, no quota admission).

What these tests pin:

* a click on one market date never suppresses the next date's normal run (the day stamp
  moves with the date, not with the click);
* a click that names one strategy, arriving before the day's normal run, is not the
  day's only review: the pass widens to every pending proposal, because the stamp it
  writes would otherwise make the normal run read as already done.
"""
import datetime as dt
import json

from _jev_support import build_rig
from _llm_gate_support import MON, et

from tbot.llm.catalog import ModelCatalog
from tbot.llm.shadow import PassReport, Shadow, _read_council_outcome
from tbot.storage.db import connect
from tbot.storage.run_now_request import insert_run_now_request

FRIDAY_BEFORE = MON - dt.timedelta(days=3)


def _click(rig, at: dt.datetime, *, strategy: str | None = None) -> int:
    conn = connect(rig.ledger_path)
    try:
        row = insert_run_now_request(conn, requested_at=at, source="test", strategy=strategy)
        conn.commit()
    finally:
        conn.close()
    return row.id


def _mark_tuner_consumed(rig, request_id: int | None) -> None:
    path = rig.data_dir / "parameter_tuner_nightly.json"
    path.write_text(json.dumps({"last_run_date": None,
                                "last_run_now_request_id": request_id}))


def _insert_proposal(rig, *, strategy: str, key: str, proposed_at: dt.datetime) -> None:
    conn = connect(rig.ledger_path)
    try:
        conn.execute(
            "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
            "proposed_value, measured_target, independent_n, status, proposed_at, "
            "recorded_at, source) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (strategy, key, 30.0, 25.0, 25.0, 24, "proposed",
             proposed_at.isoformat(), proposed_at.isoformat(), "measured"))
        conn.commit()
    finally:
        conn.close()


def _ask(rig) -> None:
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)


def test_a_click_on_one_market_date_does_not_suppress_the_next_dates_normal_run(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(0, 5, day=FRIDAY_BEFORE))
    calls: list = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append((day, kw)))

    _ask(rig)                                                 # Friday's normal run
    request_id = _click(rig, et(23, 0, day=FRIDAY_BEFORE))
    _mark_tuner_consumed(rig, request_id)
    rig.at(23, 0, day=FRIDAY_BEFORE)
    _ask(rig)                                                 # the late click's own pass
    assert [day for day, _ in calls] == [FRIDAY_BEFORE, FRIDAY_BEFORE]

    rig.at(0, 5, day=MON)                                     # the next market date's first pass
    _ask(rig)
    assert [day for day, _ in calls] == [FRIDAY_BEFORE, FRIDAY_BEFORE, MON], (
        "Monday's normal run must still happen after a click stamped Friday")
    assert calls[-1][1]["scope"] is None and calls[-1][1]["force_fresh"] is False


def test_a_scoped_click_before_the_days_first_run_skipped_the_other_strategies(
        tmp_path, monkeypatch):
    monkeypatch.setattr(ModelCatalog, "refresh", lambda self, now, **kw: False)
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    _insert_proposal(rig, strategy="macd_rsi", key="macd_rsi_rsi_low", proposed_at=et(7, 0))
    _insert_proposal(rig, strategy="signal_desk",
                     key="signal_desk_mean_reversion_rsi_low", proposed_at=et(7, 0))
    reviewed: list[str] = []
    monkeypatch.setattr(Shadow, "_review_one",
                        lambda self, primary, backup, row, now, day: (
                            reviewed.append(row.strategy) or None))

    # No normal run has happened on this date: the state file does not exist yet.
    assert not (rig.data_dir / "council_nightly.json").exists()
    request_id = _click(rig, et(8, 0), strategy="macd_rsi")
    _mark_tuner_consumed(rig, request_id)
    _ask(rig)
    rig.at(8, 1)
    _ask(rig)                                                 # any later pass the same day

    assert sorted(reviewed) == ["macd_rsi", "signal_desk"], (
        "the click's pass is the day's first run, so it reviews every pending proposal; "
        "the stamp it writes ends the day's normal run")


def test_a_scoped_click_after_the_days_normal_run_stays_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(ModelCatalog, "refresh", lambda self, now, **kw: False)
    rig = build_rig(tmp_path, monkeypatch, now=et(0, 5))
    _insert_proposal(rig, strategy="macd_rsi", key="macd_rsi_rsi_low", proposed_at=et(0, 1))
    _insert_proposal(rig, strategy="signal_desk",
                     key="signal_desk_mean_reversion_rsi_low", proposed_at=et(0, 1))
    reviewed: list[str] = []
    monkeypatch.setattr(Shadow, "_review_one",
                        lambda self, primary, backup, row, now, day: (
                            reviewed.append(row.strategy) or None))

    _ask(rig)                                                 # the normal run: both
    assert sorted(reviewed) == ["macd_rsi", "signal_desk"]
    reviewed.clear()

    request_id = _click(rig, et(9, 0), strategy="macd_rsi")
    _mark_tuner_consumed(rig, request_id)
    rig.at(9, 0)
    _ask(rig)
    assert reviewed == ["macd_rsi"], "once the normal run is done, a named click stays narrow"


def test_the_council_state_file_keeps_its_consumed_cursor_after_a_widened_pass(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    monkeypatch.setattr(Shadow, "_run_council", lambda self, report, now, day, **kw: None)
    request_id = _click(rig, et(8, 0), strategy="macd_rsi")
    _mark_tuner_consumed(rig, request_id)
    _ask(rig)
    outcome = _read_council_outcome(rig.data_dir / "council_nightly.json")
    assert outcome is not None
    assert outcome.last_run_now_request_id == request_id
    assert outcome.date == MON


# ------------------------------------------------ a failed attempt that still has retries


def _failing_then_recording(calls: list, *, fail_times: int):
    def run(self, report, now, day, **kw):
        calls.append(kw)
        if len(calls) <= fail_times:
            raise RuntimeError("boom")
    return run


def test_a_scoped_click_after_a_failed_attempt_with_retries_left_ended_the_retries(
        tmp_path, monkeypatch):
    """G11 review F4. The day's normal run failed once and still has retries. A named click
    that reviews one strategy and stamps the day `ok` ends those retries, so every other
    strategy's proposal goes unreviewed that day. The click's pass must cover everything,
    the same as a click before any run."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list[dict] = []
    monkeypatch.setattr(Shadow, "_run_council", _failing_then_recording(calls, fail_times=1))

    _ask(rig)                                                 # attempt 1 fails
    outcome = _read_council_outcome(rig.data_dir / "council_nightly.json")
    assert outcome is not None and outcome.status == "failed" and outcome.attempts == 1

    request_id = _click(rig, et(9, 0), strategy="macd_rsi")
    _mark_tuner_consumed(rig, request_id)
    rig.at(9, 0)
    _ask(rig)

    assert len(calls) == 2
    assert calls[1]["scope"] is None, (
        "the retry-pending day has had no successful run: a named click widens to every "
        "proposal, because the `ok` it writes ends the retries")
    outcome = _read_council_outcome(rig.data_dir / "council_nightly.json")
    assert outcome is not None and outcome.status == "ok"


def test_a_scoped_click_after_the_retries_are_spent_stays_narrow(tmp_path, monkeypatch):
    """The ordinary rule already gave up for the day (every attempt failed): a named click is
    then the operator's own request for that strategy and stays narrow."""
    from tbot.llm.shadow import MAX_COUNCIL_ATTEMPTS

    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list[dict] = []
    monkeypatch.setattr(Shadow, "_run_council",
                        _failing_then_recording(calls, fail_times=MAX_COUNCIL_ATTEMPTS))
    for hh in range(8, 8 + MAX_COUNCIL_ATTEMPTS):
        rig.at(hh, 0)
        _ask(rig)
    assert len(calls) == MAX_COUNCIL_ATTEMPTS

    request_id = _click(rig, et(12, 0), strategy="macd_rsi")
    _mark_tuner_consumed(rig, request_id)
    rig.at(12, 0)
    _ask(rig)
    assert len(calls) == MAX_COUNCIL_ATTEMPTS + 1
    assert calls[-1]["scope"] == "macd_rsi"
