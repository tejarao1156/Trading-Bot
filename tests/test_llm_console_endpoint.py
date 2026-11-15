"""GET /api/llm_console (LLM-CONSOLE, 13 Nov 2026): the per-strategy, per-day merge of the
daily review board, the day-chained discussion board, the parameter tuner's live proposals,
the demotion verdict, and shadow auto-promotion history -- read-only, like every other panel
in this file. Nothing here computes or writes anything; it only re-reads files and tables
every other endpoint already reads on its own (``_llm_council_payload``/``_daily_review_
payload`` above, ``/api/parameter_proposals``, ``/api/shadow_auto_promotions``).

**Deliberately out of scope for this first cut, stated rather than silently missing:** a
zero-trade day's labelled reason (quiet/refused/outage) needs ``ReviewInputsDoor``-level
data, which lives under ``tbot.llm`` -- off limits to this reader by the same import
boundary this whole aggregation already respects -- so a zero-trade day here shows the bare
count only. The 20-trade propose-floor's own progress count is likewise not separately
surfaced; ``demotion`` already carries the 30-trade/5-day PROMOTE-floor's own count.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient

from tbot.learning import parameter_tuner as pt
from tbot.market_calendar import ET
from tbot.shadow_learning.learning import shadow_auto_promotion as sap
from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, create_app
from tbot.web.api import _llm_console_payload as llm_console_payload

MON = dt.date(2026, 11, 9)
TUE = dt.date(2026, 11, 10)
AFTER_CLOSE = dt.datetime(2026, 11, 9, 16, 30, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _state(ledger, tmp_path, *, conn=True) -> DashboardState:
    return DashboardState(conn=ledger if conn else None, config={"data_dir": str(tmp_path)})


def _write_review_board(tmp_path, days: list[dict]) -> None:
    doc = {"schema": 1, "written_at": "2026-11-09T21:00:00+00:00", "days": days}
    (tmp_path / "llm_daily_review_board.json").write_text(json.dumps(doc))


def _write_discussion_board(tmp_path, days: list[dict]) -> None:
    doc = {"schema": 1, "written_at": "2026-11-09T21:00:00+00:00", "days": days}
    (tmp_path / "llm_daily_discussion_board.json").write_text(json.dumps(doc))


def _write_review_gate(tmp_path, *, day: dt.date, status: str, attempts: int,
                       last_error: str | None = None) -> None:
    doc = {"schema": 2, "last_review_date": day.isoformat(), "status": status,
           "attempts": attempts, "last_error": last_error}
    (tmp_path / "daily_review_nightly.json").write_text(json.dumps(doc))


def _write_council_board(tmp_path, entries: list[dict]) -> None:
    doc = {"schema": 1, "written_at": "2026-11-09T21:00:00+00:00", "entries": entries}
    (tmp_path / "llm_council_board.json").write_text(json.dumps(doc))


def _council_entry(*, review_id: str, strategy: str, key: str, current_value: float,
                   proposed_value: float, verdict: str = "NO_OBJECTION") -> dict:
    return {"review_id": review_id, "strategy": strategy, "key": key,
            "current_value": current_value, "proposed_value": proposed_value,
            "proposed_at": "2026-11-09T21:00:00+00:00", "verdict": verdict,
            "panel_asked": 3, "panel_answered": 3, "objections": [], "all_answers": [],
            "reviewed_at": "2026-11-09T21:05:00+00:00"}


def _review_day(*, market_date: dt.date, strategy: str, trades_today: int,
                trades_verdict: str | None = "ok") -> dict:
    return {
        "market_date": market_date.isoformat(), "reviewed_at": "2026-11-09T21:00:00-05:00",
        "strategies": [{
            "strategy": strategy, "trades_today": trades_today,
            "trades_question": {"asked": trades_verdict is not None, "verdict": trades_verdict,
                                "panel_asked": 3, "panel_answered": 3, "all_answers": []},
            "funnel_question": {"asked": False, "verdict": None, "panel_asked": 0,
                               "panel_answered": 0, "all_answers": []},
        }],
        "tokens": {"input_tokens": 100, "output_tokens": 50, "calls": 1},
    }


def _discussion_day(*, market_date: dt.date, strategy: str, trades_today: int,
                    replies: list[dict]) -> dict:
    return {
        "market_date": market_date.isoformat(), "reviewed_at": "2026-11-09T21:00:00-05:00",
        "strategies": [{
            "strategy": strategy, "trades_today": trades_today, "fires_today": trades_today,
            "panel_asked": 3, "panel_answered": len(replies), "replies": replies,
            "rounds_run": 1,
        }],
    }


def test_the_route_is_available_and_read_only(ledger):
    client = TestClient(create_app(DashboardState(conn=ledger)))
    assert client.get("/api/llm_console").status_code == 200
    assert client.post("/api/llm_console").status_code in (404, 405)


def test_no_ledger_is_available_false(ledger, tmp_path):
    body = TestClient(create_app(_state(ledger, tmp_path, conn=False))).get(
        "/api/llm_console").json()
    assert body["available"] is False


def test_every_live_strategy_is_listed_even_with_no_data_anywhere(ledger, tmp_path):
    client = TestClient(create_app(_state(ledger, tmp_path)))
    body = client.get("/api/llm_console").json()
    assert body["available"] is True
    assert set(body["strategies"]) == {"opening_drive", "macd_rsi", "long_term", "signal_desk"}
    for row in body["strategies"].values():
        assert row["days"] == []
        assert row["proposals"] == []
        assert row["auto_promotions"] == []


def test_a_days_review_and_discussion_merge_under_one_entry_for_the_right_strategy(
        ledger, tmp_path):
    _write_review_board(tmp_path, [_review_day(market_date=MON, strategy="macd_rsi",
                                               trades_today=2)])
    _write_discussion_board(tmp_path, [_discussion_day(
        market_date=MON, strategy="macd_rsi", trades_today=2,
        replies=[{"model_id": "free/alpha:free", "text": "looked reasonable today"}])])
    client = TestClient(create_app(_state(ledger, tmp_path)))
    body = client.get("/api/llm_console").json()
    (day,) = body["strategies"]["macd_rsi"]["days"]
    assert day["market_date"] == MON.isoformat()
    assert day["trades_today"] == 2
    assert day["review"]["trades_question"]["verdict"] == "ok"
    assert day["discussion"]["replies"][0]["text"] == "looked reasonable today"
    assert day["discussion"]["prior_note"] is None, "no earlier day exists to chain from"
    # A different strategy's own day list must stay empty -- the merge must not cross-wire.
    assert body["strategies"]["opening_drive"]["days"] == []


def test_a_second_days_discussion_shows_it_chained_off_the_first(ledger, tmp_path):
    _write_discussion_board(tmp_path, [
        _discussion_day(market_date=MON, strategy="macd_rsi", trades_today=1,
                        replies=[{"model_id": "free/alpha:free", "text": "Monday's note"}]),
        _discussion_day(market_date=TUE, strategy="macd_rsi", trades_today=0, replies=[]),
    ])
    client = TestClient(create_app(_state(ledger, tmp_path)))
    body = client.get("/api/llm_console").json()
    days = {d["market_date"]: d for d in body["strategies"]["macd_rsi"]["days"]}
    assert days[TUE.isoformat()]["discussion"]["prior_note"] == "Monday's note"
    assert days[MON.isoformat()]["discussion"]["prior_note"] is None


def test_a_strategys_live_proposal_and_demotion_verdict_are_attached(ledger, tmp_path):
    proposal = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                           current_value=0.20, proposed_value=0.25,
                           measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, proposal, now=AFTER_CLOSE)
    client = TestClient(create_app(_state(ledger, tmp_path)))
    body = client.get("/api/llm_console").json()
    (row,) = body["strategies"]["long_term"]["proposals"]
    assert row["key"] == "long_term_stop_fraction"
    assert row["proposed_value"] == 0.25
    assert body["strategies"]["long_term"]["demotion"]["independent_n"] == 0
    # A proposal for ONE strategy must not leak into another's list.
    assert body["strategies"]["macd_rsi"]["proposals"] == []


def test_a_proposal_carries_the_councils_own_verdict_when_it_matches_exactly(ledger, tmp_path):
    """LLM-CONSOLE Feature 7's own display requirement: the Apply/Reject button only
    renders when a real council verdict backs the EXACT proposal shown, never a stale one
    left over from a different `current_value`/`proposed_value` pairing."""
    proposal = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                           current_value=0.20, proposed_value=0.25,
                           measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, proposal, now=AFTER_CLOSE)
    _write_council_board(tmp_path, [_council_entry(
        review_id="r1", strategy="long_term", key="long_term_stop_fraction",
        current_value=0.20, proposed_value=0.25, verdict="NO_OBJECTION")])
    client = TestClient(create_app(_state(ledger, tmp_path)))
    body = client.get("/api/llm_console").json()
    (row,) = body["strategies"]["long_term"]["proposals"]
    assert row["council_verdict"] == "NO_OBJECTION"


def test_a_proposal_carries_no_council_verdict_when_none_matches(ledger, tmp_path):
    proposal = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                           current_value=0.20, proposed_value=0.25,
                           measured_target=0.35, independent_n=24)
    pt.record_proposal(ledger, proposal, now=AFTER_CLOSE)
    # A stale council entry against a DIFFERENT proposed_value -- must not be matched.
    _write_council_board(tmp_path, [_council_entry(
        review_id="r1", strategy="long_term", key="long_term_stop_fraction",
        current_value=0.20, proposed_value=0.30, verdict="NO_OBJECTION")])
    client = TestClient(create_app(_state(ledger, tmp_path)))
    body = client.get("/api/llm_console").json()
    (row,) = body["strategies"]["long_term"]["proposals"]
    assert row["council_verdict"] is None


def test_an_auto_promotion_is_attached_to_its_own_days_entry(ledger, tmp_path):
    applied_at = dt.datetime(2026, 11, 9, 16, 5, tzinfo=ET)
    applied = sap.Applied(strategy="macd_rsi", key="macd_rsi_adx_flat", old_value=18.0,
                          new_value=16.5, independent_n=5, reasons=(), applied_at=applied_at)
    sap._record_auto_promotion(ledger, applied, note="shadow-auto-promote: fixture",
                               now=applied_at)
    client = TestClient(create_app(_state(ledger, tmp_path)))
    body = client.get("/api/llm_console").json()
    promos = body["strategies"]["macd_rsi"]["auto_promotions"]
    assert len(promos) == 1
    assert promos[0]["key"] == "macd_rsi_adx_flat"
    assert promos[0]["new_value"] == 16.5


def test_a_day_that_failed_out_its_retries_is_marked_failed_not_done(ledger, tmp_path):
    """``now`` is an explicit parameter of ``_llm_console_payload`` itself -- mirroring
    ``_llm_council_payload(state, now)``/``_daily_review_payload(state, now)`` just above
    it -- so this is tested by calling the payload function directly with a fixed instant,
    never by injecting ``now`` through the live route (which always uses the real wall
    clock, matching every other panel in this file)."""
    _write_review_gate(tmp_path, day=MON, status="failed", attempts=3,
                       last_error="OSError")
    now = dt.datetime(2026, 11, 9, 22, 0, tzinfo=dt.UTC)
    body = llm_console_payload(_state(ledger, tmp_path), now)
    assert body["gate"]["market_date"] == MON.isoformat()
    assert body["gate"]["step"] == "failed_out"
    assert body["gate"]["last_error"] == "OSError"


def test_a_day_still_within_its_retry_budget_is_marked_retrying(ledger, tmp_path):
    _write_review_gate(tmp_path, day=MON, status="failed", attempts=1)
    now = dt.datetime(2026, 11, 9, 22, 0, tzinfo=dt.UTC)
    body = llm_console_payload(_state(ledger, tmp_path), now)
    assert body["gate"]["step"] == "retrying"


def test_a_successful_days_gate_reads_as_done(ledger, tmp_path):
    _write_review_gate(tmp_path, day=MON, status="ok", attempts=1)
    now = dt.datetime(2026, 11, 9, 22, 0, tzinfo=dt.UTC)
    body = llm_console_payload(_state(ledger, tmp_path), now)
    assert body["gate"]["step"] == "done"


def test_no_gate_state_at_all_and_the_session_is_still_open_reads_as_before_close(
        ledger, tmp_path):
    now = dt.datetime(2026, 11, 9, 14, 0, tzinfo=ET)       # 14:00 ET, mid-session
    body = llm_console_payload(_state(ledger, tmp_path), now)
    assert body["gate"]["step"] == "before_close"


def test_no_gate_state_after_close_reads_as_pending(ledger, tmp_path):
    now = dt.datetime(2026, 11, 9, 16, 10, tzinfo=ET)      # just after the 16:00 close
    body = llm_console_payload(_state(ledger, tmp_path), now)
    assert body["gate"]["step"] == "pending"


def test_llm_console_history_covers_only_trading_days_newest_first_with_no_data_for_gaps(
        tmp_path):
    """LLM-CONSOLE-HISTORY (15 Nov 2026): Nov 7-8, 2026 are a real weekend (Sat/Sun) --
    they must never appear in the history at all, never confused with "no_data"
    (reserved for an actual trading day nothing was recorded for)."""
    from tbot.llm.console_history import record_outcome
    from tbot.web.api import _llm_console_history

    history_path = tmp_path / "llm_console_history.json"
    record_outcome(history_path, dt.date(2026, 11, 9), field="daily_review_status",
                   status="ok", now=AFTER_CLOSE)
    record_outcome(history_path, dt.date(2026, 11, 9), field="council_status",
                   status="failed", now=AFTER_CLOSE)
    record_outcome(history_path, dt.date(2026, 11, 6), field="council_status",
                   status="ok", now=AFTER_CLOSE)
    # 2026-11-05 deliberately left with no entry at all -- a real trading day, no_data.

    history = _llm_console_history(tmp_path, dt.date(2026, 11, 9), trading_days_back=3)
    assert history == [
        {"market_date": "2026-11-09", "daily_review_status": "ok",
         "council_status": "failed"},
        {"market_date": "2026-11-06", "daily_review_status": "no_data",
         "council_status": "ok"},
        {"market_date": "2026-11-05", "daily_review_status": "no_data",
         "council_status": "no_data"},
    ]


def test_llm_console_history_with_no_log_at_all_reads_as_all_no_data_never_raises(tmp_path):
    from tbot.web.api import _llm_console_history

    history = _llm_console_history(tmp_path, dt.date(2026, 11, 9), trading_days_back=3)
    assert len(history) == 3
    assert all(d["daily_review_status"] == "no_data" and d["council_status"] == "no_data"
              for d in history)


def test_the_full_payload_carries_a_history_field_reflecting_todays_recorded_outcome(
        ledger, tmp_path):
    from tbot.llm.console_history import record_outcome

    record_outcome(tmp_path / "llm_console_history.json", MON, field="daily_review_status",
                   status="ok", now=AFTER_CLOSE)
    now = dt.datetime(2026, 11, 9, 22, 0, tzinfo=dt.UTC)
    body = llm_console_payload(_state(ledger, tmp_path), now)
    assert "history" in body
    today_row = next(d for d in body["history"] if d["market_date"] == MON.isoformat())
    assert today_row["daily_review_status"] == "ok"
