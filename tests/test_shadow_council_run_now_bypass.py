"""``Shadow._ask_council``'s on-demand bypass (RUN-NOW-TRIGGER, 15 Nov 2026,
``docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md`` Part B) -- and the cross-process race condition
found and fixed while building it: the sidecar polls independently of the main bot's own
per-cycle timing, so without a sequencing rule the council could consume a pending request's
id and review whatever proposals already exist -- possibly stale, pre-click ones -- before
the main bot's own tuner pass has written the fresh proposal that click was meant to produce.
The fix: the council's bypass additionally requires that ``parameter_tuner_nightly.json``'s
own ``last_run_now_request_id`` has ALREADY reached the same id, read via a plain file read
(never an import -- the sidecar may not import `tbot.learning`).
"""
import datetime as dt
import json

from _jev_support import build_rig
from _llm_gate_support import MON, et

from tbot.llm.shadow import PassReport, Shadow, _read_council_outcome
from tbot.storage.db import connect
from tbot.storage.run_now_request import insert_run_now_request

SATURDAY = MON - dt.timedelta(days=2)


def _click(rig, at: dt.datetime, *, strategy: str | None = None) -> int:
    conn = connect(rig.ledger_path)
    try:
        row = insert_run_now_request(conn, requested_at=at, source="test", strategy=strategy)
        conn.commit()
    finally:
        conn.close()
    return row.id


def _mark_tuner_consumed(rig, request_id: int | None) -> None:
    """Simulates the main bot's own tuner gate having already consumed this id (or not)."""
    path = rig.data_dir / "parameter_tuner_nightly.json"
    path.write_text(json.dumps({"last_run_date": MON.isoformat(),
                                "last_run_now_request_id": request_id}))


def test_council_waits_for_the_tuner_to_consume_the_same_request_first(tmp_path, monkeypatch):
    """Isolates the race specifically: the ordinary first-of-the-day run must already have
    happened (today_outcome.status == "ok"), so the ONLY possible reason for a second run
    is the bypass -- proving the tuner-not-caught-up case really defers, not just that a
    fresh day runs anyway."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append(day))

    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]                           # the ordinary first-of-the-day run

    request_id = _click(rig, et(9, 0))
    rig.at(9, 0)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON], "the tuner has not consumed this id yet -- must not review stale data"

    _mark_tuner_consumed(rig, request_id)
    rig.at(9, 30)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON], "once the tuner has caught up, the deferred click now runs"


def test_a_pending_request_is_asked_even_after_todays_attempt_already_succeeded(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append(day))

    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]

    request_id = _click(rig, et(10, 0))
    _mark_tuner_consumed(rig, request_id)
    rig.at(10, 0)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON], "a pending, tuner-caught-up click runs again the same day"


def test_a_pending_request_is_asked_even_after_the_attempt_cap_is_exhausted(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list = []

    def always_raises(self, report, now, day, **kw):
        calls.append(day)
        raise RuntimeError("boom")

    monkeypatch.setattr(Shadow, "_run_council", always_raises)
    for hh in (8, 9, 10):
        rig.at(hh, 0)
        rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert len(calls) == 3                          # MAX_COUNCIL_ATTEMPTS exhausted

    request_id = _click(rig, et(11, 0))
    _mark_tuner_consumed(rig, request_id)
    rig.at(11, 0)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert len(calls) == 4, "a tuner-caught-up click runs even past the ordinary attempt cap"


def test_the_same_run_now_request_is_never_consumed_twice_by_the_council(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append(day))

    request_id = _click(rig, et(8, 0))
    _mark_tuner_consumed(rig, request_id)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]

    rig.at(9, 0)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON], "already done today, and the same id already consumed -- no rerun"


def test_a_run_now_request_does_not_bypass_the_weekend_gate(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(16, 1, day=SATURDAY))
    calls: list = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append(day))

    request_id = _click(rig, et(16, 1, day=SATURDAY))
    _mark_tuner_consumed(rig, request_id)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [], "no session that day means nothing to review, click or not"


def _insert_proposal(rig, *, strategy: str, key: str, current_value: float,
                     proposed_value: float, proposed_at: dt.datetime) -> None:
    conn = connect(rig.ledger_path)
    try:
        conn.execute(
            "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
            "proposed_value, measured_target, independent_n, status, proposed_at, "
            "recorded_at, source) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (strategy, key, current_value, proposed_value, proposed_value, 24, "proposed",
             proposed_at.isoformat(), proposed_at.isoformat(), "measured"))
        conn.commit()
    finally:
        conn.close()


def test_a_run_now_click_always_gets_a_fresh_review_even_when_unchanged(tmp_path, monkeypatch):
    """`_run_council`'s own dedup (`matches_reviewed_proposal`) skips calling any model for
    a proposal unchanged since its last review -- left as-is, a click for an unchanged key
    would silently do nothing: no fresh call, just the stale cached verdict re-served. A
    run-now-triggered pass must bypass this dedup for that one pass; the ordinary nightly
    cadence keeps it.

    ``_review_one`` is stubbed (the actual panel-calling code, already covered by other
    tests), but ``_run_council`` itself runs for real to exercise its own dedup branch --
    its one real network-shaped seam, the catalogue refresh, is stubbed too, since nothing
    here is testing that."""
    from tbot.llm.catalog import ModelCatalog
    from tbot.llm.param_council import AggregateVerdict
    from tbot.llm.param_council_board import BOARD_FILENAME, council_entry, write_board

    monkeypatch.setattr(ModelCatalog, "refresh", lambda self, now, **kw: False)
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    _insert_proposal(rig, strategy="macd_rsi", key="macd_rsi_rsi_low",
                     current_value=30.0, proposed_value=25.0, proposed_at=et(7, 0))
    board_path = rig.data_dir / BOARD_FILENAME
    prior = council_entry(
        review_id="macd_rsi/macd_rsi_rsi_low/2026-10-05", strategy="macd_rsi",
        key="macd_rsi_rsi_low", current_value=30.0, proposed_value=25.0,
        proposed_at=et(7, 0), verdict=AggregateVerdict.NO_OBJECTION, panel_asked=3,
        all_answers=[], reviewed_at=et(7, 30))
    write_board(board_path, [prior], now=et(7, 30))

    reviewed: list[str] = []
    monkeypatch.setattr(Shadow, "_review_one",
                        lambda self, primary, backup, row, now, day: (
                            reviewed.append(row.key) or prior))

    # Ordinary pass: unchanged proposal, no click -- dedup reuses the existing entry
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert reviewed == [], "an unchanged proposal must not be re-asked on an ordinary pass"

    # Run-now click, tuner caught up: must review fresh even though the value is unchanged
    request_id = _click(rig, et(9, 0))
    _mark_tuner_consumed(rig, request_id)
    rig.at(9, 0)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert reviewed == ["macd_rsi_rsi_low"], "a run-now click must force a fresh review"


def test_a_click_naming_one_strategy_only_reviews_that_strategys_own_proposals(
        tmp_path, monkeypatch):
    from tbot.llm.catalog import ModelCatalog

    monkeypatch.setattr(ModelCatalog, "refresh", lambda self, now, **kw: False)
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    _insert_proposal(rig, strategy="macd_rsi", key="macd_rsi_rsi_low",
                     current_value=30.0, proposed_value=25.0, proposed_at=et(7, 0))
    _insert_proposal(rig, strategy="signal_desk", key="signal_desk_mean_reversion_rsi_low",
                     current_value=30.0, proposed_value=25.0, proposed_at=et(7, 0))

    reviewed: list[str] = []
    monkeypatch.setattr(Shadow, "_review_one",
                        lambda self, primary, backup, row, now, day: (
                            reviewed.append(row.strategy) or None))

    # The day's normal run comes first (G11, 17 Nov 2026): a named click that arrives before
    # it widens to every proposal, see
    # tests/test_a_scoped_click_before_the_councils_first_run_skipped_the_days_run.py.
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert sorted(reviewed) == ["macd_rsi", "signal_desk"]
    reviewed.clear()

    request_id = _click(rig, et(9, 0), strategy="macd_rsi")
    _mark_tuner_consumed(rig, request_id)
    rig.at(9, 0)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert reviewed == ["macd_rsi"]


def test_a_click_naming_no_strategy_still_reviews_every_pending_proposal(
        tmp_path, monkeypatch):
    from tbot.llm.catalog import ModelCatalog

    monkeypatch.setattr(ModelCatalog, "refresh", lambda self, now, **kw: False)
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    _insert_proposal(rig, strategy="macd_rsi", key="macd_rsi_rsi_low",
                     current_value=30.0, proposed_value=25.0, proposed_at=et(7, 0))
    _insert_proposal(rig, strategy="signal_desk", key="signal_desk_mean_reversion_rsi_low",
                     current_value=30.0, proposed_value=25.0, proposed_at=et(7, 0))

    reviewed: list[str] = []
    monkeypatch.setattr(Shadow, "_review_one",
                        lambda self, primary, backup, row, now, day: (
                            reviewed.append(row.strategy) or None))

    request_id = _click(rig, et(9, 0))
    _mark_tuner_consumed(rig, request_id)
    rig.at(9, 0)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert sorted(reviewed) == ["macd_rsi", "signal_desk"]


def test_an_old_schema_2_council_state_file_reads_as_never_consumed(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    state_path = rig.data_dir / "council_nightly.json"
    state_path.write_text(json.dumps({"schema": 2, "last_nightly_run_date": MON.isoformat(),
                                      "status": "ok", "attempts": 1, "last_error": None}))
    outcome = _read_council_outcome(state_path)
    assert outcome is not None
    assert outcome.last_run_now_request_id is None
