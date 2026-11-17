"""The nightly's clock, switch and memory guards (LEARNING-LOOP T3.4, P23; T1.0).

No replay runs here. Every test is named after the mistake it guards: a nightly that ran while the
bot restarted, read a missing switch as on, or ran the machine out of swap would cost the live bot.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess

import pytest

from tbot import config as tconfig
from tbot.market_calendar import ET
from tbot.shadow_learning.rules.research import nightly as n


def et(day: str, hm: str) -> dt.datetime:
    hour, minute = (int(x) for x in hm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hour, minute), tzinfo=ET)


# ------------------------------------------------------------------------------ the window
@pytest.mark.parametrize("hm", ["05:45", "06:00", "06:14"])
def test_the_nightly_ran_while_the_files_were_being_compacted(hm):
    why = n.refuse_start(et("2026-11-18", hm))
    assert why is not None and "compacted" in why


@pytest.mark.parametrize("hm", ["05:30", "05:44", "06:15", "09:00", "12:00", "16:19"])
def test_the_nightly_started_outside_sixteen_twenty_to_five_thirty(hm):
    assert n.refuse_start(et("2026-11-18", hm)) is not None


@pytest.mark.parametrize("hm", ["16:20", "18:00", "23:59", "00:00", "03:00", "05:29"])
def test_the_nightly_was_refused_inside_its_window(hm):
    assert n.refuse_start(et("2026-11-18", hm)) is None


def test_the_nightly_took_a_naive_clock_for_eastern_time():
    with pytest.raises(ValueError, match="timezone"):
        n.refuse_start(dt.datetime(2026, 11, 18, 18, 0))


def test_the_window_was_read_in_utc():
    # 21:34 Eastern is already tomorrow in UTC; the window is the market's clock
    utc = dt.datetime(2026, 11, 18, 2, 34, tzinfo=dt.UTC)        # 21:34 ET on 17 Nov
    assert n.refuse_start(utc) is None
    midday = dt.datetime(2026, 11, 17, 17, 0, tzinfo=dt.UTC)     # 12:00 ET
    assert n.refuse_start(midday) is not None


# ---------------------------------------------------------------------------- the deadline
def test_the_deadline_of_an_evening_run_was_this_mornings_nine():
    start = et("2026-11-17", "17:00")
    assert n.deadline_for(start) == et("2026-11-18", "09:00")


def test_the_deadline_of_a_run_after_midnight_was_tomorrows_nine():
    start = et("2026-11-18", "02:00")
    assert n.deadline_for(start) == et("2026-11-18", "09:00")


def _stop(now, started, **over):
    kw = dict(budget_minutes=45.0, swap_mb=4096.0, swap_floor_mb=1024.0)
    kw.update(over)
    return n.stop_reason(now, started=started, **kw)


def test_the_nightly_went_on_past_nine_in_the_morning():
    started = et("2026-11-17", "17:00")
    assert _stop(et("2026-11-18", "08:59"), started, budget_minutes=10_000) is None
    why = _stop(et("2026-11-18", "09:00"), started, budget_minutes=10_000)
    assert why is not None and "09:00" in why


def test_the_nightly_went_into_the_restart_window_between_steps():
    started = et("2026-11-17", "23:00")
    why = _stop(et("2026-11-18", "05:45"), started, budget_minutes=10_000)
    assert why is not None and "compacted" in why


def test_the_nightly_ran_past_its_45_minute_budget():
    started = et("2026-11-17", "17:00")
    assert _stop(et("2026-11-17", "17:44"), started) is None
    assert "45-minute budget" in _stop(et("2026-11-17", "17:45"), started)


def test_the_nightly_ran_with_under_a_gigabyte_of_swap_free():
    started = et("2026-11-17", "17:00")
    why = _stop(et("2026-11-17", "17:01"), started, swap_mb=829.5)
    assert why is not None and "830 MB" in why and "1024 MB floor" in why
    assert _stop(et("2026-11-17", "17:01"), started, swap_mb=1024.0) is None


def test_the_nightly_took_an_unreadable_swap_figure_for_plenty():
    why = _stop(et("2026-11-17", "17:01"), et("2026-11-17", "17:00"), swap_mb=None)
    assert why is not None and "could not be read" in why


class _Done:
    def __init__(self, text, code=0):
        self.stdout, self.returncode = text, code


def test_the_swap_reading_missed_the_free_figure(monkeypatch):
    sample = "total = 21504.00M  used = 20674.50M  free = 829.50M  (encrypted)\n"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _Done(sample))
    assert n.free_swap_mb() == pytest.approx(829.5)
    monkeypatch.setattr(subprocess, "run",
                        lambda *a, **k: _Done("total = 4.00G  used = 1.00G  free = 3.00G\n"))
    assert n.free_swap_mb() == pytest.approx(3072.0)


def test_the_swap_reading_guessed_when_sysctl_failed(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _Done("", 1))
    assert n.free_swap_mb() is None
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _Done("nonsense"))
    assert n.free_swap_mb() is None

    def boom(*a, **k):
        raise FileNotFoundError("sysctl")
    monkeypatch.setattr(subprocess, "run", boom)
    assert n.free_swap_mb() is None


# ------------------------------------------------------------------------------ the switch
def test_the_nightly_read_a_missing_switch_as_on():
    reading = n.read_switch({"profile": "paper"})
    assert reading.on is False and "not in the configuration" in reading.detail
    assert "OFF" in reading.detail


@pytest.mark.parametrize("value", [False, None, "true", 1, "on"])
def test_the_nightly_read_something_that_is_not_true_as_on(value):
    assert n.read_switch({"rule_loop_enabled": value}).on is False


def test_the_nightly_read_a_true_switch_as_off():
    assert n.read_switch({"rule_loop_enabled": True}).on is True


def test_the_switch_was_not_resolved_through_the_bots_own_configuration(monkeypatch, tmp_path):
    # the key is a DEFAULTS row added by another group; until then it is missing and the nightly
    # is off. Once it is there, a cached settings row turns it on, as it would for the bot.
    cache = tmp_path / "config_cache.json"
    cache.write_text('{"rule_loop_enabled": true}')
    cfg = n.NightlyConfig(out_dir=tmp_path, data_dir=tmp_path, book_root=tmp_path,
                          rules_root=tmp_path, trials_json=tmp_path / "t.json", config_cache=cache)
    values, _notes = n._resolved_values(cfg)
    assert n.read_switch(values).on is False               # no DEFAULTS row in this checkout
    monkeypatch.setitem(tconfig.DEFAULTS, "rule_loop_enabled", False)
    values, _notes = n._resolved_values(cfg)
    assert n.read_switch(values).on is True


def test_a_missing_settings_cache_stopped_the_switch_from_being_read(tmp_path):
    cfg = n.NightlyConfig(out_dir=tmp_path, data_dir=tmp_path, book_root=tmp_path,
                          rules_root=tmp_path, trials_json=tmp_path / "t.json",
                          config_cache=tmp_path / "absent.json")
    values, notes = n._resolved_values(cfg)
    assert any("settings cache not read" in x for x in notes)
    assert n.read_switch(values).on is False


# ---------------------------------------------------------------- the session to replay
# A session is final only after the bot's 06:00 restart of the NEXT day: the recorder writes a
# session's last few snapshots, and the whole book of a thin day, at that restart. So a session D is
# replayed from the evening of D+1 (06:15 Eastern of the calendar day after D, the restart's end).
def test_the_nightly_froze_a_session_before_the_bot_wrote_its_last_minutes():
    # 17:30 on Tue 17 Nov: Tuesday's session is not final (its book is completed at 06:00 on the
    # 18th); the newest final one is Monday's
    assert n.latest_completed_session(et("2026-11-17", "17:30")) == dt.date(2026, 11, 16)
    assert n.latest_completed_session(et("2026-11-17", "20:00")) == dt.date(2026, 11, 16)
    assert n.latest_completed_session(et("2026-11-17", "16:05")) == dt.date(2026, 11, 16)


def test_a_session_was_final_before_the_restart_had_finished():
    assert n.latest_completed_session(et("2026-11-18", "06:14")) == dt.date(2026, 11, 16)
    assert n.latest_completed_session(et("2026-11-18", "06:15")) == dt.date(2026, 11, 17)
    assert n.latest_completed_session(et("2026-11-18", "17:30")) == dt.date(2026, 11, 17)


def test_the_session_after_midnight_was_the_one_before_last():
    # 02:00 on Wed 18 Nov: Tuesday's book is still open until 06:00; Monday's is final
    assert n.latest_completed_session(et("2026-11-18", "02:00")) == dt.date(2026, 11, 16)


def test_a_friday_session_was_final_on_saturday_morning_and_a_monday_run_replayed_it():
    assert n.latest_completed_session(et("2026-11-14", "06:14")) == dt.date(2026, 11, 12)
    assert n.latest_completed_session(et("2026-11-14", "06:15")) == dt.date(2026, 11, 13)
    assert n.latest_completed_session(et("2026-11-16", "03:00")) == dt.date(2026, 11, 13)
    assert n.latest_completed_session(et("2026-11-15", "20:00")) == dt.date(2026, 11, 13)


def test_a_holiday_was_replayed_as_a_session():
    # Thursday 26 Nov 2026 is Thanksgiving: Wednesday's session is final from 06:15 that morning
    assert n.latest_completed_session(et("2026-11-26", "20:00")) == dt.date(2026, 11, 25)
    assert n.latest_completed_session(et("2026-11-27", "20:00")) == dt.date(2026, 11, 25)


def test_the_cutoff_close_plus_five_minutes_was_the_edge_of_a_final_session():
    # the old edge: 16:05 on the day itself. It is not the edge any more
    assert n.latest_completed_session(et("2026-11-17", "16:04")) == dt.date(2026, 11, 16)


# ------------------------------------------------------------------- rules in force
def _registered(rule_id, version, at, *, status="candidate"):
    class _Rule:
        pass
    rule = _Rule()
    rule.rule_id, rule.version, rule.status_wanted = rule_id, version, status
    return n.Registered(rule, at)    # type: ignore[arg-type]


def test_a_rule_registered_after_the_open_was_replayed_in_that_session():
    opens = et("2026-11-17", "09:30")
    reg = [_registered("old", 1, et("2026-11-16", "20:00")),
           _registered("new", 1, et("2026-11-17", "09:31"))]
    assert [r.rule.rule_id for r in n.active_at(reg, opens, set())] == ["old"]


def test_an_older_version_was_replayed_beside_the_newer_one():
    opens = et("2026-11-17", "09:30")
    reg = [_registered("r", 1, et("2026-11-10", "20:00")),
           _registered("r", 2, et("2026-11-16", "20:00"))]
    got = n.active_at(reg, opens, set())
    assert [(r.rule.rule_id, r.rule.version) for r in got] == [("r", 2)]
    before_v2 = n.active_at(reg, et("2026-11-12", "09:30"), set())
    assert [(r.rule.rule_id, r.rule.version) for r in before_v2] == [("r", 1)]


def test_a_retired_rule_kept_taking_entries():
    opens = et("2026-11-17", "09:30")
    reg = [_registered("gone", 1, et("2026-11-10", "20:00")),
           _registered("kept", 1, et("2026-11-10", "20:00"))]
    assert [r.rule.rule_id for r in n.active_at(reg, opens, {"gone"})] == ["kept"]


# ----------------------------------------------------------------- what a session row says
def _row_for(rs, *session_reasons):
    from types import SimpleNamespace
    rule = SimpleNamespace(rule_id="r", version=1, rule_hash="h" * 64, status_wanted="candidate")
    item = n.Registered(rule, et("2026-11-10", "20:00"))    # type: ignore[arg-type]
    return n._result_row(item, rs, "webull_chain", session_reasons)


def _session(**over):
    from tbot.shadow_learning.rules.research import replay
    base = dict(rule_key="r.v1.hhhhhhhhhhhh", rule_id="r", session=dt.date(2026, 11, 17),
                judged=True)
    base.update(over)
    return replay.RuleSession(**base)


def test_a_degraded_sessions_carried_pnl_was_dropped_from_the_series():
    # the next judged session holds no lot, but the lot that closed in the degraded session before
    # it is counted in THIS session's net: it is a session of exposure, or the P&L never reaches S5
    row = _row_for(_session(carried_in_net=-85.0, session_net=-85.0, exposure=False))
    assert row["exposure"] == 1 and row["net"] == -85.0 and row["carried_net"] == -85.0


def test_a_judged_session_with_no_lot_and_nothing_carried_was_exposure():
    row = _row_for(_session(carried_in_net=0.0, session_net=0.0, exposure=False,
                            reason_for_no_trade="no signal"))
    assert row["exposure"] == 0 and row["net"] == 0.0 and row["reason_none"] == "no signal"


def test_a_degraded_session_was_given_a_net_or_a_carried_figure():
    row = _row_for(_session(judged=False, raw_net=-40.0, session_net=None, exposure=True,
                            carried_in_net=0.0,
                            degraded_reasons=["the judging tier covers 20% of the session"]))
    assert row["judged"] == 0 and row["exposure"] == 0
    assert row["net"] is None and row["closed_net"] is None and row["carried_net"] is None
    assert row["raw_net"] == -40.0                  # kept, to be carried: never dropped
    assert row["reason_none"].startswith("degraded: ") and "20%" in row["reason_none"]


def test_a_late_final_session_was_not_labelled_on_its_rows():
    row = _row_for(_session(not_point_in_time=True))
    assert any("NOT POINT-IN-TIME" in label for label in json.loads(row["labels_json"]))


def test_the_s2_one_sided_level_was_not_the_registered_one():
    from tbot.shadow_learning.rules.research import gates
    assert gates.S2_Z == 1.83


def test_a_degraded_row_lost_the_coverage_that_degraded_it():
    row = _row_for(_session(judged=False, raw_net=0.0, session_net=None),
                   "the judging tier covers 43% of the session's minutes, under the 90% floor")
    assert row["reason_none"] == ("degraded: the judging tier covers 43% of the session's "
                                  "minutes, under the 90% floor")
