"""``Shadow._ask_daily_review`` runs its real work at most once per trading day,
AFTER that day's own session close.

Mirrors ``tests/test_param_council_nightly_gate.py``'s own pattern exactly: the same
real ``Shadow``-over-real-``LiveGate`` rig (``tests/_jev_support.py``), ``_run_daily_
review`` stubbed in most of these tests on purpose -- the gating behaviour (due / not
due / due again a new day / durable across a restart / not due until after the close)
is what this file is about, not the panel's own HTTP calls (covered by
``tests/test_daily_review_client.py``) or its question logic
(``tests/test_daily_review.py``).
"""
from __future__ import annotations

import datetime as dt

from _jev_support import KEY, build_rig
from _llm_gate_support import MON, et

from tbot.llm.budget import LlmSettings
from tbot.llm.shadow import DAILY_REVIEW_DELAY_AFTER_CLOSE, PassReport, Shadow, load_key
from tbot.market_calendar import session_for

TUE = MON + dt.timedelta(days=1)
# MON 2026-10-05 is a Monday; a regular session closes 16:00 ET. The gate now
# waits DAILY_REVIEW_DELAY_AFTER_CLOSE (15 minutes, DAILY-REVIEW-GAPS) past
# that, so "after close" here means after 16:15, not merely after 16:00.
AFTER_CLOSE = et(16, 16)
BEFORE_CLOSE = et(15, 0)


def test_ask_daily_review_does_the_real_work_once_then_skips_the_rest_of_the_day(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_daily_review",
                        lambda self, report, now, day: calls.append(day))

    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]

    rig.at(16, 30)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON], "a second pass the same day must not run again"


def test_ask_daily_review_is_not_due_before_the_sessions_own_close(tmp_path, monkeypatch):
    """Unlike the parameter council, this feature is explicitly an END-OF-SESSION
    review -- a pass before the close must not run it, and must not mark the day
    done either, so a later pass the same day still gets its chance."""
    rig = build_rig(tmp_path, monkeypatch, now=BEFORE_CLOSE)
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_daily_review",
                        lambda self, report, now, day: calls.append(day))

    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == []
    state_path = rig.data_dir / "daily_review_nightly.json"
    assert not state_path.exists()

    # Still inside the close's own 15-minute delay -- must not run yet either.
    rig.at(16, 10)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == []
    assert not state_path.exists()

    rig.at(16, 16)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]


def test_ask_daily_review_is_due_again_on_a_later_trading_day(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_daily_review",
                        lambda self, report, now, day: calls.append(day))

    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    rig.at(16, 16, day=TUE)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, TUE]


def test_the_nightly_state_survives_a_restart(tmp_path, monkeypatch):
    """A fresh ``Shadow``, built straight from the constructor on the SAME data
    directory and ledger (as a restart would build one), reads the SAME state file
    and does not re-run the same day."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_daily_review",
                        lambda self, report, now, day: calls.append(day))
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]
    rig.shadow.close()

    rig.clock.set(et(16, 10))
    key, problem = load_key(environ={"OPENROUTER_SHADOW_KEY": KEY})
    shadow2 = Shadow(data_dir=rig.data_dir, ledger_path=rig.ledger_path,
                     settings_fn=lambda: LlmSettings.from_config(rig.cfg), key=key,
                     key_problem=problem)
    assert shadow2.start() == ""
    try:
        monkeypatch.setattr(Shadow, "_run_daily_review",
                            lambda self, report, now, day: calls.append(day))
        shadow2._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
        assert calls == [MON], "the restarted process must read the same nightly state"
    finally:
        shadow2.close()


def test_ask_daily_review_never_runs_or_marks_the_day_done_without_a_credential(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE, key=None)
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_daily_review",
                        lambda self, report, now, day: calls.append(day))
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == []
    state_path = rig.data_dir / "daily_review_nightly.json"
    assert not state_path.exists()


def test_ask_daily_review_does_not_run_on_a_weekend_and_marks_nothing_done(
        tmp_path, monkeypatch):
    """No session that day means nothing to review -- never silently marked done,
    so the next real trading day still gets its own real attempt."""
    saturday = MON - dt.timedelta(days=2)
    rig = build_rig(tmp_path, monkeypatch, now=et(16, 1, day=saturday))
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_daily_review",
                        lambda self, report, now, day: calls.append(day))
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == []
    state_path = rig.data_dir / "daily_review_nightly.json"
    assert not state_path.exists()


def test_ask_daily_review_waits_the_full_15_minutes_past_the_close(tmp_path, monkeypatch):
    """DAILY-REVIEW-GAPS (9 Nov 2026): the operator's own words, "it has to run
    automatically once the market closes, 15 minutes after market closes." A pass
    at close + 10 minutes must not fire; a pass at close + 15 minutes (or later)
    must. Computed directly from :data:`DAILY_REVIEW_DELAY_AFTER_CLOSE` and the
    real session close, not from a hand-typed clock time, so this test would catch
    the constant itself silently changing."""
    assert dt.timedelta(minutes=15) == DAILY_REVIEW_DELAY_AFTER_CLOSE
    close = session_for(MON).close
    rig = build_rig(tmp_path, monkeypatch, now=close + dt.timedelta(minutes=10))
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_daily_review",
                        lambda self, report, now, day: calls.append(day))

    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [], "close + 10 minutes is still inside the 15-minute delay"
    state_path = rig.data_dir / "daily_review_nightly.json"
    assert not state_path.exists()

    rig.clock.set(close + DAILY_REVIEW_DELAY_AFTER_CLOSE)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON], "close + 15 minutes is due"


def test_a_failed_daily_review_pass_retries_before_giving_up_for_the_day(tmp_path, monkeypatch):
    """CONSOLE-RELIABILITY (13 Nov 2026): before this fix, ANY exception from
    ``_run_daily_review`` -- a disk-full board write, anything -- was marked done for the
    day regardless, in the ``finally:`` block, with zero retry and zero visible trace of
    why. A real disk-full incident on this host left `param_council`/`daily_review`
    silently failing every day for 4 trading days straight before this was noticed. Now:
    up to 3 real attempts the same day before giving up, and the day is still marked
    done (failed) rather than retried forever, to respect the free-tier quota this shares
    with other callers.
    """
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    calls: list[dt.date] = []

    def always_raises(self, report, now, day):
        calls.append(day)
        raise RuntimeError("board write failed: disk full")

    monkeypatch.setattr(Shadow, "_run_daily_review", always_raises)

    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON], "first pass: one real attempt, then recorded as failed"

    rig.at(16, 30)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON], "second pass same day: retries, since under the cap"

    rig.at(16, 45)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON, MON], "third pass same day: still under the cap, retries"

    rig.at(17, 0)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON, MON], (
        "fourth pass same day: 3 attempts already failed, must NOT retry a 4th time "
        "-- the day is given up on, not retried forever")


def test_a_failed_then_succeeding_daily_review_pass_is_marked_done_on_the_real_success(
        tmp_path, monkeypatch):
    """A transient failure followed by a real success must not keep retrying -- the
    moment a real attempt succeeds, the day is done, exactly like a first-try success."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    calls: list[dt.date] = []
    attempt = {"n": 0}

    def fails_once_then_succeeds(self, report, now, day):
        attempt["n"] += 1
        calls.append(day)
        if attempt["n"] == 1:
            raise RuntimeError("transient")

    monkeypatch.setattr(Shadow, "_run_daily_review", fails_once_then_succeeds)

    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]

    rig.at(16, 30)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON], "retried once and succeeded"

    rig.at(16, 45)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON], "already succeeded -- a third pass must not run again"


def test_a_failed_daily_review_pass_records_the_real_error_not_silence(tmp_path, monkeypatch):
    """The whole point of this fix: a failure must be VISIBLE, not just retried. Confirm
    the state file actually records what went wrong, readable by a future Console."""
    from tbot.llm.daily_review_board import read_review_outcome

    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)

    def always_raises(self, report, now, day):
        raise ValueError("chain data unreadable")

    monkeypatch.setattr(Shadow, "_run_daily_review", always_raises)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)

    state_path = rig.data_dir / "daily_review_nightly.json"
    outcome = read_review_outcome(state_path)
    assert outcome is not None
    assert outcome.date == MON
    assert outcome.status == "failed"
    assert outcome.attempts == 1
    assert outcome.last_error == "ValueError"


def test_a_quiet_night_with_no_usable_panel_is_recorded_failed_not_silently_ok(
        tmp_path, monkeypatch):
    """QUIET-NIGHT-FIX (15 Nov 2026): before this, a real ``_run_daily_review`` that hit
    its own "no usable free model tonight" early exit returned normally, so this gate
    recorded a full "ok" with nothing ever asked or written. Confirmed live on this host:
    the gate claimed success through 2026-11-13 while the board had no new day since
    2026-11-09. Mirrors the two tests just above, with the REAL exception
    ``_run_daily_review`` now actually raises for this exact case, not a generic stub."""
    from tbot.llm.daily_review_board import read_review_outcome
    from tbot.llm.shadow import NoUsableDailyReviewPanel

    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)

    def quiet_no_panel(self, report, now, day):
        raise NoUsableDailyReviewPanel("no usable free model tonight")

    monkeypatch.setattr(Shadow, "_run_daily_review", quiet_no_panel)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)

    outcome = read_review_outcome(rig.data_dir / "daily_review_nightly.json")
    assert outcome is not None
    assert outcome.status == "failed", "a quiet night must never read back as done"
    assert outcome.last_error == "NoUsableDailyReviewPanel"


def test_a_real_attempt_records_its_outcome_in_the_console_history_log(tmp_path, monkeypatch):
    """LLM-CONSOLE-HISTORY (15 Nov 2026): the gate file only ever remembers "today" --
    this confirms the durable, multi-day log actually gets the right field set."""
    from tbot.llm.console_history import read_history

    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    monkeypatch.setattr(Shadow, "_run_daily_review", lambda self, report, now, day: None)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)

    days = read_history(rig.data_dir / "llm_console_history.json")
    assert days == [{"market_date": MON.isoformat(), "daily_review_status": "ok",
                     "council_status": None}]


def test_a_skipped_weekend_writes_nothing_to_the_console_history_log(tmp_path, monkeypatch):
    """A day that was never attempted (no session) must leave no trace -- the absence of
    an entry is itself the honest signal, never confused with a real "ok"."""
    from tbot.llm.console_history import read_history

    saturday = MON - dt.timedelta(days=2)
    rig = build_rig(tmp_path, monkeypatch, now=et(16, 30, day=saturday))
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)

    assert read_history(rig.data_dir / "llm_console_history.json") == []
