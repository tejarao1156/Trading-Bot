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

from _jev_support import build_rig
from _llm_gate_support import MON, et

from tbot.llm.budget import LlmSettings
from tbot.llm.shadow import (
    ENV_FILENAME,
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
                        lambda self, report, now, day: calls.append(day))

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
                        lambda self, report, now, day: calls.append(day))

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
                        lambda self, report, now, day: calls.append(day))
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
    assert calls == [MON]
    rig.shadow.close()

    rig.clock.set(et(9, 0))
    key, secrets, problem = load_key(rig.data_dir / ENV_FILENAME, environ={})
    shadow2 = Shadow(data_dir=rig.data_dir, ledger_path=rig.ledger_path,
                     settings_fn=lambda: LlmSettings.from_config(rig.cfg), key=key,
                     secrets=secrets, key_problem=problem)
    assert shadow2.start() == ""
    try:
        monkeypatch.setattr(Shadow, "_run_council",
                            lambda self, report, now, day: calls.append(day))
        shadow2._ask_council(PassReport(at=rig.clock.now), rig.clock.now)
        assert calls == [MON], "the restarted process must read the same nightly state"
    finally:
        shadow2.close()


def test_ask_council_never_runs_or_marks_the_day_done_without_a_credential(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0), key=None)   # no llm.env written
    calls: list[dt.date] = []
    monkeypatch.setattr(Shadow, "_run_council",
                        lambda self, report, now, day: calls.append(day))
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
