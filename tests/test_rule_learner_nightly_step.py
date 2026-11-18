"""The monthly learner step inside the nightly runner (LEARNING-LOOP T3.3, 17 Nov 2026).

``tests/test_rule_loop_nightly.py`` runs the whole nightly and reads the state file and the report.
These tests call the step on a fabricated loop database (``tests/_learner_support.py``) so a finding
can be made: the step registers it, says so, and never fails the night.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.shadow_learning.rules.research import learner
from tbot.shadow_learning.rules.research import nightly as n
from tests._learner_support import NOW, World, low_delta_loses, sessions_from
from tests._rule_loop_support import REAL_FORMAT_DEAD_FAMILIES

FIRST = dt.date(2026, 9, 14)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    rule = w.register()
    days = sessions_from(FIRST, 50)
    w.sessions(days)
    w.lots(rule, days, per_day=6, pnl=low_delta_loses)
    yield w
    w.close()


def config(world: World, **over) -> n.NightlyConfig:
    kw = dict(out_dir=world.out_dir, data_dir=world.root / "data", book_root=world.root / "book",
              rules_root=world.rules_root, trials_json=world.trials,
              config_cache=world.root / "config_cache.json",
              dead_families_path=REAL_FORMAT_DEAD_FAMILIES, learner_resamples=2000)
    kw.update(over)
    return n.NightlyConfig(**kw)


def step(world: World, cfg, *, now=NOW, clock=None, swap=lambda: 8192.0):
    result = n.NightlyResult()
    notes = n._learner_step(world.conn, cfg, n.load_registry(world.rules_root), now=now,
                            clock=clock or (lambda: now), swap_free_mb=swap, result=result)
    return result, notes


def test_a_finding_was_made_but_not_registered_or_not_said(world):
    result, notes = step(world, config(world))
    assert any(line.startswith("learner 2026-12: finding") for line in result.lines), result.lines
    assert any("registered long_term@one_a_day v2 as observed" in line for line in result.lines)
    assert notes and "registered as observed" in notes[0]
    new = [r for r in world.registry() if r.origin == "learner"]
    assert [(r.rule_id, r.version, r.status_wanted) for r in new] == [
        ("long_term@one_a_day", 2, "observed")]
    assert result.exit_code == 0


def test_the_step_ran_after_nine_in_the_morning(world):
    """The deadline is read before the step: after 09:00 Eastern the step waits for a later night
    and writes nothing."""
    late = dt.datetime(2026, 12, 4, 9, 30, tzinfo=ET)
    result, notes = step(world, config(world), now=NOW, clock=lambda: late)
    assert any("not run tonight" in line for line in result.lines)
    assert notes and "did not run" in notes[0]
    assert not learner.state_path(world.out_dir).exists()
    assert len(world.registry()) == 1


def test_the_step_ran_when_swap_ran_out(world):
    result, _ = step(world, config(world), swap=lambda: 100.0)
    assert any("not run tonight" in line and "swap" in line for line in result.lines)
    assert not learner.state_path(world.out_dir).exists()


def test_a_rerun_of_one_session_ran_the_monthly_step(world):
    result, notes = step(world, config(world, rerun_session=dt.date(2026, 11, 17)))
    assert result.lines == [] and notes == []
    assert not learner.state_path(world.out_dir).exists()


def test_a_damaged_learner_state_failed_the_night_or_was_reset(world):
    path = learner.state_path(world.out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken")
    result, notes = step(world, config(world))
    assert result.exit_code == 0, "the learner never fails the night"
    assert any("STOPPED" in line and "not reset" in line for line in result.lines)
    assert notes and "damaged" in notes[0]
    assert path.read_text() == "{broken"
    assert len(world.registry()) == 1


def test_a_missing_dead_family_file_let_the_step_make_a_finding(world, tmp_path):
    result, _ = step(world, config(world, dead_families_path=tmp_path / "absent.json"))
    assert any("dead-family list is not loaded" in line for line in result.lines), result.lines
    assert len(world.registry()) == 1


def test_an_unreadable_dead_family_file_failed_the_night(world, tmp_path):
    bad = tmp_path / "dead.json"
    bad.write_text("[]")
    result, _ = step(world, config(world, dead_families_path=bad))
    assert any("could not be read" in line for line in result.lines)
    assert result.exit_code == 0 and len(world.registry()) == 1


@pytest.mark.parametrize("error", [OSError("disk full"), TypeError("a bug in the step")])
def test_a_failure_inside_the_step_failed_the_night(world, monkeypatch, error):
    """An add-on step that fails, for a known reason or a bug, is said and the night goes on."""
    def boom(*a, **k):
        raise error
    monkeypatch.setattr(learner, "run_monthly", boom)
    result, notes = step(world, config(world))
    assert result.exit_code == 0
    assert any(line.startswith(f"learner: FAILED ({type(error).__name__}: {error}")
               for line in result.lines)
    assert notes and "FAILED" in notes[0]


def test_a_failing_drift_check_stopped_the_report(world, monkeypatch):
    def boom(**k):
        raise RuntimeError("a bug in the drift check")
    monkeypatch.setattr(n.drift, "check", boom)
    out = n._tier_drift(world.conn, config(world), {}, "no cache")
    assert out["status"] == "insufficient" and out["sessions"] == 0
    assert out["reads"].startswith("insufficient (0 sessions): the drift check failed")
    assert "RuntimeError" in out["reads"]


def test_the_nightly_with_the_switch_off_wrote_the_learner_state(tmp_path):
    out = tmp_path / "out"
    cfg = n.NightlyConfig(out_dir=out, data_dir=tmp_path / "d", book_root=tmp_path / "b",
                          rules_root=out / "rules", trials_json=tmp_path / "t.json",
                          config_cache=tmp_path / "c.json",
                          switch_values={"rule_loop_enabled": False})
    result = n.run_nightly(cfg, now=dt.datetime(2026, 11, 18, 17, 30, tzinfo=ET),
                           swap_free_mb=lambda: 8192.0)
    assert result.lines[0].startswith("OFF:")
    assert not (out / "rule_loop" / "learner_state.json").exists()
