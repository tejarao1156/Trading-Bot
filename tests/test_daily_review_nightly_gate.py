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
from tbot.llm.daily_review_board import read_review_state, write_review_state
from tbot.llm.shadow import PassReport, Shadow, load_key

TUE = MON + dt.timedelta(days=1)
# MON 2026-10-05 is a Monday; a regular session closes 16:00 ET.
AFTER_CLOSE = et(16, 1)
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

    rig.at(16, 1)
    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]


def test_ask_daily_review_is_due_again_on_a_later_trading_day(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_daily_review",
                        lambda self, report, now, day: calls.append(day))

    rig.shadow._ask_daily_review(PassReport(at=rig.clock.now), rig.clock.now)
    rig.at(16, 1, day=TUE)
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


def test_nightly_state_round_trips_and_an_unreadable_file_reads_as_never_run(tmp_path):
    path = tmp_path / "daily_review_nightly.json"
    assert read_review_state(path) is None
    write_review_state(path, MON)
    assert read_review_state(path) == MON

    path.write_text("not json")
    assert read_review_state(path) is None

    path.write_text('{"last_review_date": "not-a-date"}')
    assert read_review_state(path) is None
