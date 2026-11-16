"""``Shadow._ask_council`` runs its real work at most once per trading day.

Uses the same real ``Shadow``-over-real-``LiveGate`` rig
(``tests/_jev_support.py``) the sidecar's own tests already build, so the
admission path exercised here (``LiveGate.admit_council_call``) is the real one,
not a stub. ``_run_council`` itself is stubbed in most of these tests, on
purpose: the gating behaviour -- due / not due / due again a new day / durable
across a restart -- is what this file is about, not the panel's own HTTP calls
(covered by ``tests/test_param_council_client.py``) or its decision rule
(``tests/test_param_council_aggregate.py``).
"""
from __future__ import annotations

import datetime as dt

from _jev_support import KEY, build_rig
from _llm_gate_support import MON, et

from tbot.llm.budget import LlmSettings
from tbot.llm.shadow import (
    PassReport,
    Shadow,
    _read_council_state,
    _write_council_state,
    load_key,
)

TUE = MON + dt.timedelta(days=1)


def test_ask_council_does_the_real_work_once_then_skips_the_rest_of_the_day(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append(day))

    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]

    rig.at(9, 30)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON], "a second pass the same day must not run again"

    rig.at(15, 55)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]


def test_ask_council_is_due_again_on_a_later_trading_day(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append(day))

    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    rig.at(8, 0, day=TUE)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, TUE]


def test_the_nightly_state_survives_a_restart(tmp_path, monkeypatch):
    """A fresh ``Shadow``, built straight from the constructor on the SAME data
    directory and ledger (as a restart would build one -- ``_jev_support.
    build_rig`` always makes a brand new ``tmp_path/"data"``, so it cannot
    itself stand in for "the same process restarted"), reads the SAME state
    file and does not re-run the same day."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append(day))
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]
    rig.shadow.close()

    rig.clock.set(et(9, 0))
    key, problem = load_key(environ={"OPENROUTER_SHADOW_KEY": KEY})
    shadow2 = Shadow(data_dir=rig.data_dir, ledger_path=rig.ledger_path,
                     settings_fn=lambda: LlmSettings.from_config(rig.cfg), key=key,
                     key_problem=problem)
    assert shadow2.start() == ""
    try:
        monkeypatch.setattr(Shadow, "_run_council",
                            lambda self, report, now, day, **kw: calls.append(day))
        shadow2._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
        assert calls == [MON], "the restarted process must read the same nightly state"
    finally:
        shadow2.close()


def test_ask_council_never_runs_or_marks_the_day_done_without_a_credential(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0), key=None)   # no shadow key in environ
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append(day))
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == []
    state_path = rig.data_dir / "council_nightly.json"
    assert not state_path.exists()


def test_ask_council_does_not_run_on_a_weekend_and_marks_nothing_done(tmp_path, monkeypatch):
    """No session that day means nothing to review -- never silently marked done, so the
    next real trading day still gets its own real attempt. This module's own docstring
    (and shadow.py's) already claim "once a trading day"; before this test, nothing
    enforced it -- confirmed live: council_nightly.json advanced into a real Saturday on
    this host while every sibling nightly gate correctly stopped at Friday. Mirrors
    tests/test_daily_review_nightly_gate.py's own weekend test exactly.
    """
    saturday = MON - dt.timedelta(days=2)
    rig = build_rig(tmp_path, monkeypatch, now=et(16, 1, day=saturday))
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day, **kw: calls.append(day))

    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == []
    state_path = rig.data_dir / "council_nightly.json"
    assert not state_path.exists()


def test_nightly_state_round_trips_and_an_unreadable_file_reads_as_never_run(tmp_path):
    path = tmp_path / "council_nightly.json"
    assert _read_council_state(path) is None       # never written
    _write_council_state(path, MON)
    assert _read_council_state(path) == MON

    path.write_text("not json")
    assert _read_council_state(path) is None

    path.write_text('{"last_nightly_run_date": "not-a-date"}')
    assert _read_council_state(path) is None


def test_a_failed_council_pass_retries_before_giving_up_for_the_day(tmp_path, monkeypatch):
    """CONSOLE-RELIABILITY (13 Nov 2026): mirrors ``test_daily_review_nightly_gate.py``'s
    own fix exactly. Before this, ANY exception from ``_run_council`` was marked done for
    the day regardless, in the ``finally:`` block, with zero retry -- confirmed live:
    ``llm_council_board.json`` had never once been created on this host, because every
    single day's one real attempt had failed silently, forever. Now: up to 3 real
    attempts the same day before giving up.
    """
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list[dt.date] = []

    def always_raises(self, report, now, day, **kw):
        calls.append(day)
        raise RuntimeError("board write failed: disk full")

    monkeypatch.setattr(Shadow, "_run_council", always_raises)

    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]

    rig.at(9, 30)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON], "second pass same day: retries, since under the cap"

    rig.at(10, 0)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON, MON], "third pass same day: still under the cap, retries"

    rig.at(10, 30)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON, MON], (
        "fourth pass same day: 3 attempts already failed, must NOT retry a 4th time")


def test_a_failed_then_succeeding_council_pass_is_marked_done_on_the_real_success(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls: list[dt.date] = []
    attempt = {"n": 0}

    def fails_once_then_succeeds(self, report, now, day, **kw):
        attempt["n"] += 1
        calls.append(day)
        if attempt["n"] == 1:
            raise RuntimeError("transient")

    monkeypatch.setattr(Shadow, "_run_council", fails_once_then_succeeds)

    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]

    rig.at(9, 30)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON], "retried once and succeeded"

    rig.at(10, 0)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON, MON], "already succeeded -- a third pass must not run again"


def test_a_failed_council_pass_records_the_real_error_not_silence(tmp_path, monkeypatch):
    from tbot.llm.shadow import _read_council_outcome

    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))

    def always_raises(self, report, now, day, **kw):
        raise ValueError("chain data unreadable")

    monkeypatch.setattr(Shadow, "_run_council", always_raises)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)

    state_path = rig.data_dir / "council_nightly.json"
    outcome = _read_council_outcome(state_path)
    assert outcome is not None
    assert outcome.date == MON
    assert outcome.status == "failed"
    assert outcome.attempts == 1
    assert outcome.last_error == "ValueError"


def test_a_real_attempt_records_its_outcome_in_the_console_history_log(tmp_path, monkeypatch):
    """LLM-CONSOLE-HISTORY (15 Nov 2026): council's board stays silent on a zero-proposal
    night, so this durable log is the only place "council ran today" has any history at
    all. Confirms it gets the right field, independent of daily_review's own."""
    from tbot.llm.console_history import read_history

    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    monkeypatch.setattr(Shadow, "_run_council", lambda self, report, now, day, **kw: None)
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)

    days = read_history(rig.data_dir / "llm_console_history.json")
    assert days == [{"market_date": MON.isoformat(), "daily_review_status": None,
                     "council_status": "ok"}]


def test_a_skipped_weekend_writes_nothing_to_the_console_history_log(tmp_path, monkeypatch):
    saturday = MON - dt.timedelta(days=2)
    rig = build_rig(tmp_path, monkeypatch, now=et(16, 1, day=saturday))
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)

    from tbot.llm.console_history import read_history
    assert read_history(rig.data_dir / "llm_console_history.json") == []
