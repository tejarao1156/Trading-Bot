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


def _cfg(tmp_path, cache, **extra):
    return n.NightlyConfig(out_dir=tmp_path, data_dir=tmp_path, book_root=tmp_path,
                           rules_root=tmp_path, trials_json=tmp_path / "t.json",
                           config_cache=cache, **extra)


def test_the_switch_was_not_resolved_through_the_bots_own_configuration(monkeypatch, tmp_path):
    """The switch is resolved the way the bot resolves a key: a built-in default, then a cached
    settings row over it. ``tbot.config`` now carries the default (``rule_loop_enabled`` True on
    a paper profile, LEARNING-LOOP T3.4), so three cases are held apart: no default row at all (a
    checkout before the key existed), a default of False with a cached True, and the real default
    with a cached False, which is how the operator's rollback row reaches this runner."""
    cache = tmp_path / "config_cache.json"
    cache.write_text('{"rule_loop_enabled": true}')
    cfg = _cfg(tmp_path, cache)
    with monkeypatch.context() as no_default:
        no_default.delitem(tconfig.DEFAULTS, "rule_loop_enabled")
        values, _notes = n._resolved_values(cfg)
        assert n.read_switch(values).on is False           # no DEFAULTS row: the key is missing
    with monkeypatch.context() as false_default:
        false_default.setitem(tconfig.DEFAULTS, "rule_loop_enabled", False)
        values, _notes = n._resolved_values(cfg)
        assert n.read_switch(values).on is True            # a cached row wins over the default
    cache.write_text('{"rule_loop_enabled": false}')
    values, _notes = n._resolved_values(cfg)
    assert tconfig.DEFAULTS["rule_loop_enabled"] is True   # the shipped paper default
    assert n.read_switch(values).on is False               # the operator's rollback row wins


def test_a_missing_settings_cache_stopped_the_switch_from_being_read(tmp_path):
    """With no settings cache the nightly cannot see the operator's rollback row, so the switch
    reads OFF (a rollback row must always win), and the note says so. The environment line still
    works: an explicit false turns it off, and (see the next tests) an explicit true turns it on."""
    absent = tmp_path / "absent.json"
    values, notes = n._resolved_values(_cfg(tmp_path, absent))
    assert any("settings cache not read" in x for x in notes)
    assert any("the defaults and the environment only" in x for x in notes)
    assert any("stays off until it can read the operator's settings" in x for x in notes)
    assert tconfig.DEFAULTS["rule_loop_enabled"] is True        # the shipped paper default is ON
    assert n.read_switch(values).on is False                    # ... and still reads OFF here
    values, _notes = n._resolved_values(
        _cfg(tmp_path, absent, env={"TBOT_RULE_LOOP_ENABLED": "false"}))
    assert n.read_switch(values).on is False


def test_a_missing_settings_cache_turned_the_nightly_on_over_the_operators_rollback_row(
        tmp_path):
    """The operator's rollback row (``rule_loop_enabled`` false) lives in the settings cache. When
    the cache is not there the default ON used to run the nightly anyway. Now the run says why it
    stays off, writes no row and exits 0."""
    absent = tmp_path / "absent.json"
    result = n.run_nightly(_cfg(tmp_path, absent), now=et("2026-11-17", "18:00"),
                           swap_free_mb=lambda: 8192.0)
    assert result.exit_code == 0 and result.sessions == []
    text = "\n".join(result.lines)
    assert "settings cache not read" in text and "absent.json" in text
    assert "the nightly stays off until it can read the operator's settings" in text
    assert any(line.startswith("OFF:") for line in result.lines), result.lines
    assert "Nothing was replayed and nothing was written" in text
    assert sorted(p.name for p in tmp_path.iterdir()) == []          # no database, no report, no lock


@pytest.mark.parametrize("text", ["{not json", "[]", '"on"', "", "null"])
def test_an_unreadable_settings_cache_turned_the_nightly_on(tmp_path, text):
    """A cache that exists and cannot be read (bad JSON, empty, not an object) hides the rollback
    row exactly as a missing one does: OFF, with the reason."""
    cache = tmp_path / "config_cache.json"
    cache.write_text(text)
    values, notes = n._resolved_values(_cfg(tmp_path, cache))
    assert n.read_switch(values).on is False
    assert any("settings cache not read" in x and "stays off" in x for x in notes)


def test_the_environment_line_turned_the_nightly_on_without_a_settings_cache(tmp_path):
    """``TBOT_RULE_LOOP_ENABLED`` is the operator's own word on the command line: an explicit true
    may turn the nightly on with no cache, an explicit false turns it off, and an empty value is no
    instruction (the same rule the bot's own ``env_set_keys`` applies)."""
    absent = tmp_path / "absent.json"
    on, notes = n._resolved_values(_cfg(tmp_path, absent, env={"TBOT_RULE_LOOP_ENABLED": "true"}))
    assert n.read_switch(on).on is True
    assert any("settings cache not read" in x and "TBOT_RULE_LOOP_ENABLED" in x for x in notes)
    assert not any("stays off" in x for x in notes)
    off, _ = n._resolved_values(_cfg(tmp_path, absent, env={"TBOT_RULE_LOOP_ENABLED": "false"}))
    assert n.read_switch(off).on is False
    blank, _ = n._resolved_values(_cfg(tmp_path, absent, env={"TBOT_RULE_LOOP_ENABLED": ""}))
    assert n.read_switch(blank).on is False


def test_the_environment_line_beat_a_rollback_row_it_could_see(tmp_path):
    """With a readable cache the order is the bot's own: the environment outranks the row. The
    unreadable-cache rule changes nothing for a cache that is there."""
    cache = tmp_path / "config_cache.json"
    cache.write_text('{"rule_loop_enabled": false}')
    values, notes = n._resolved_values(_cfg(tmp_path, cache))
    assert n.read_switch(values).on is False and notes == []
    values, _ = n._resolved_values(_cfg(tmp_path, cache, env={"TBOT_RULE_LOOP_ENABLED": "true"}))
    assert n.read_switch(values).on is True


def test_a_readable_settings_cache_with_no_switch_row_stopped_the_nightly(tmp_path):
    """Over-correction guard: an empty but readable cache holds no rollback row, so the shipped
    default (ON on a paper profile) applies and no note is made."""
    cache = tmp_path / "config_cache.json"
    cache.write_text("{}")
    values, notes = n._resolved_values(_cfg(tmp_path, cache))
    assert n.read_switch(values).on is True and notes == []


# ------------------------------------------------- real-money credentials (F1, G12 review)
_SECRET = "never-print-this-value"


@pytest.mark.parametrize("cache_text,env,venue", [
    (None, {"TBOT_RULE_LOOP_ENABLED": "true", "HOOD_USERNAME": _SECRET}, "robinhood"),
    ("{}", {"IBKR_ACCOUNT": _SECRET}, "ibkr"),
    ('{"rule_loop_enabled": true}', {"ROBINHOOD_PASSWORD": _SECRET}, "robinhood"),
    ("{}", {"TBOT_RULE_LOOP_ENABLED": "true", "TBOT_PROFILE": "paper",
            "IB_GATEWAY_PORT": _SECRET}, "ibkr"),
])
def test_a_real_money_credential_left_the_nightly_switch_on(tmp_path, cache_text, env, venue):
    """The bot runs as prod, and prod runs the loop OFF, when credentials for a real-money venue
    are in its environment (``config.active_profile``). The nightly passed only the ``TBOT_*``
    names to the resolver (``frozen.tbot_environment``), so ``enforce_profile`` never saw them and
    the nightly read ON on a host the bot would call prod. The note names the venue, never the
    value."""
    cache = tmp_path / "config_cache.json"
    if cache_text is not None:
        cache.write_text(cache_text)
    values, notes = n._resolved_values(_cfg(tmp_path, cache, env=env))
    assert n.read_switch(values).on is False
    assert values["profile"] == "prod"
    text = " | ".join(notes)
    assert venue in text and "present in the environment" in text and "OFF" in text
    assert "only the names were looked at" in text
    assert _SECRET not in text


def test_a_real_money_credential_was_not_seen_by_the_nightly_run(tmp_path):
    """The same, through ``run_nightly``: it says OFF, writes nothing and exits 0, and the line
    carries no secret."""
    cache = tmp_path / "config_cache.json"
    cache.write_text("{}")
    result = n.run_nightly(_cfg(tmp_path, cache, env={"HOOD_USERNAME": _SECRET}),
                           now=et("2026-11-17", "18:00"), swap_free_mb=lambda: 8192.0)
    text = "\n".join(result.lines)
    assert result.exit_code == 0 and result.sessions == []
    assert any(line.startswith("OFF:") for line in result.lines), result.lines
    assert "robinhood" in text and _SECRET not in text
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config_cache.json"]


def test_an_empty_credential_name_switched_the_nightly_off(tmp_path):
    """Over-correction guard: an unset variable arrives from a ``.env`` file as an empty string
    and is absence (``config.real_money_venues``). It must not switch the nightly off."""
    cache = tmp_path / "config_cache.json"
    cache.write_text("{}")
    values, notes = n._resolved_values(_cfg(tmp_path, cache, env={"HOOD_USERNAME": ""}))
    assert n.read_switch(values).on is True and notes == []


# -------------------------------------------- a refused rollback row (F8, G12 review)
@pytest.mark.parametrize("row", ["false", "off", 0, None, "true", 1])
def test_a_rollback_row_written_as_text_was_refused_and_the_switch_read_on(tmp_path, row):
    """``rule_loop_enabled`` takes a real boolean. A row of the text ``"false"`` is refused by
    ``validate_overlay``, the bot then runs its default (ON), and the nightly followed it: a
    rollback row the operator wrote did not stop the nightly. A rollback row must always win: when
    the refused rows name the switch, it reads OFF, with a note that says which row and why."""
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"rule_loop_enabled": row}))
    values, notes = n._resolved_values(_cfg(tmp_path, cache))
    assert n.read_switch(values).on is False
    text = " | ".join(notes)
    assert "rule_loop_enabled" in text and "refused" in text and "stays off" in text
    assert "expected a boolean" in text


def test_a_refused_rollback_row_lost_to_an_environment_line(tmp_path):
    """The operator's environment line outranks a row the bot can read. A row it REFUSED is not
    one it can read: the nightly cannot tell what the operator meant, so it stays off."""
    cache = tmp_path / "config_cache.json"
    cache.write_text('{"rule_loop_enabled": "false"}')
    values, notes = n._resolved_values(_cfg(tmp_path, cache,
                                            env={"TBOT_RULE_LOOP_ENABLED": "true"}))
    assert n.read_switch(values).on is False
    assert any("refused" in x for x in notes)


def test_a_row_for_another_key_switched_the_nightly_off(tmp_path):
    """Over-correction guard: a refused row for a key that is not the switch changes nothing
    here. The bot's own boot reports it; this reading stays ON by the default."""
    cache = tmp_path / "config_cache.json"
    cache.write_text('{"max_dte": "ninety", "rule_promotion_gate_enabled": "yes"}')
    values, notes = n._resolved_values(_cfg(tmp_path, cache))
    assert n.read_switch(values).on is True and notes == []


# ---------------------------------------------- a bad environment value (F9, G12 review)
@pytest.mark.parametrize("env", [
    {"TBOT_RULE_LOOP_ENABLED": "garbage"},
    {"TBOT_CAPITAL": "abc"},
    {"TBOT_RULE_LOOP_ENABLED": 1},
])
def test_a_bad_environment_value_crashed_the_nightly(tmp_path, env):
    """A ``TBOT_*`` value the bot cannot parse raised ``ConfigError`` (or ``FrozenConfigError`` for
    a value that is not text) out of ``run_nightly``. The run now says OFF and why, writes nothing
    and exits 0: the bot's own boot is where that value is repaired."""
    cache = tmp_path / "config_cache.json"
    cache.write_text("{}")
    result = n.run_nightly(_cfg(tmp_path, cache, env=env), now=et("2026-11-17", "18:00"),
                           swap_free_mb=lambda: 8192.0)
    text = "\n".join(result.lines)
    assert result.exit_code == 0 and result.sessions == []
    assert any(line.startswith("OFF:") for line in result.lines), result.lines
    assert "configuration could not be resolved" in text and "TBOT_" in text
    assert "Nothing was replayed and nothing was written" in text
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config_cache.json"]


# ---------------------------------------------------------------- the session to replay
# A session D is FINAL only when BOTH hold: (1) it is 06:15 Eastern or later on the next TRADING day
# after D (the exchange calendar), and (2) the bot has restarted since D's cutoff (its lock file is
# newer than the cutoff): the recorder compacts a session's snapshots into one book file at the bot's
# next restart (each snapshot is on disk at its own cycle: corrected 21 Nov 2026, W3-REVIEW), which on
# this host has been the next weekday morning, a Monday for every Friday, or a later day still. A missing lock means nothing can be called final.
def restart(day, hm="06:00"):
    return et(day, hm)


def test_a_friday_session_was_frozen_before_the_monday_restart_wrote_its_tail():
    # Saturday 16:25: Friday's tail does not exist yet (it is written at Monday's restart)
    assert n.latest_completed_session(et("2026-11-14", "16:25"),
                                      last_restart=restart("2026-11-13")) == dt.date(2026, 11, 12)
    assert n.latest_completed_session(et("2026-11-15", "20:00"),
                                      last_restart=restart("2026-11-13")) == dt.date(2026, 11, 12)
    # Monday: the restart has happened, but the next trading day's 06:15 has not
    assert n.latest_completed_session(et("2026-11-16", "06:10"),
                                      last_restart=restart("2026-11-16")) == dt.date(2026, 11, 12)
    assert n.latest_completed_session(et("2026-11-16", "06:15"),
                                      last_restart=restart("2026-11-16")) == dt.date(2026, 11, 13)
    assert n.latest_completed_session(et("2026-11-16", "17:30"),
                                      last_restart=restart("2026-11-16")) == dt.date(2026, 11, 13)


def test_a_session_was_frozen_before_the_bot_restarted_after_its_close():
    # Tuesday evening, but the bot's last start was Monday 06:00, before Monday's close: Monday's
    # tail has not been written, so Monday is not final; Friday's is
    assert n.latest_completed_session(et("2026-11-17", "17:30"),
                                      last_restart=restart("2026-11-16")) == dt.date(2026, 11, 13)
    assert n.latest_completed_session(et("2026-11-17", "17:30"),
                                      last_restart=restart("2026-11-17")) == dt.date(2026, 11, 16)
    # the edge is the cutoff (close plus five minutes): a start at 16:04 is before it, 16:05 is not
    assert n.latest_completed_session(
        et("2026-11-17", "17:30"), last_restart=restart("2026-11-16", "16:04")) == dt.date(
        2026, 11, 13)
    assert n.latest_completed_session(
        et("2026-11-17", "17:30"), last_restart=restart("2026-11-16", "16:05")) == dt.date(
        2026, 11, 16)


def test_a_session_was_called_final_with_no_lock_file_to_say_the_bot_restarted():
    assert n.latest_completed_session(et("2026-11-17", "17:30"), last_restart=None) is None


def test_a_session_was_final_before_the_restart_had_finished():
    assert n.latest_completed_session(et("2026-11-18", "06:14"),
                                      last_restart=restart("2026-11-18")) == dt.date(2026, 11, 16)
    assert n.latest_completed_session(et("2026-11-18", "06:15"),
                                      last_restart=restart("2026-11-18")) == dt.date(2026, 11, 17)


def test_the_session_after_midnight_was_the_one_before_last():
    assert n.latest_completed_session(et("2026-11-18", "02:00"),
                                      last_restart=restart("2026-11-17")) == dt.date(2026, 11, 16)


def test_a_holiday_was_replayed_as_a_session_the_next_trading_day_and_not_the_next_calendar_day():
    # Thursday 26 Nov 2026 is Thanksgiving: Wednesday's next TRADING day is Friday 27 Nov
    assert n.latest_completed_session(et("2026-11-26", "20:00"),
                                      last_restart=restart("2026-11-26")) == dt.date(2026, 11, 24)
    assert n.latest_completed_session(et("2026-11-27", "06:14"),
                                      last_restart=restart("2026-11-27")) == dt.date(2026, 11, 24)
    assert n.latest_completed_session(et("2026-11-27", "06:15"),
                                      last_restart=restart("2026-11-27")) == dt.date(2026, 11, 25)


def test_the_latest_session_was_asked_of_a_naive_clock():
    with pytest.raises(ValueError, match="timezone"):
        n.latest_completed_session(dt.datetime(2026, 11, 17, 17, 30), last_restart=None)


def test_the_bots_restart_time_was_read_from_the_wrong_file_or_in_the_wrong_zone(tmp_path):
    import os
    lock = tmp_path / "tbot.lock"
    lock.write_text("")
    stamp = et("2026-11-17", "06:00").timestamp()
    os.utime(lock, (stamp, stamp))
    got = n.bot_restart_time(lock)
    assert got == et("2026-11-17", "06:00") and got.tzinfo is not None
    assert n.bot_restart_time(tmp_path / "absent.lock") is None
    assert n.bot_restart_time(None) is None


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


# ------------------------------------------- the bot's lock (G8 review notes, G12, 17 Nov 2026)
def test_a_lock_stamped_after_now_was_called_a_restart():
    """A modified time in the future is clock skew or a file restored from a backup: it is no
    restart, and nothing can be called final from it. (It used to mark every session final.)"""
    now = et("2026-11-17", "17:30")
    later = et("2026-11-18", "06:00")
    assert n.latest_completed_session(now, last_restart=later) is None
    assert n.latest_completed_session(now, last_restart=now + dt.timedelta(seconds=1)) is None
    # a restart at the very instant is not in the future
    assert n.latest_completed_session(
        et("2026-11-17", "17:30"), last_restart=et("2026-11-17", "17:30")) == dt.date(2026, 11, 16)


def _config(tmp_path, **over):
    kw = dict(out_dir=tmp_path / "out", data_dir=tmp_path / "data", book_root=tmp_path / "book",
              rules_root=tmp_path / "rules", trials_json=tmp_path / "trials.json",
              config_cache=tmp_path / "cache.json")
    kw.update(over)
    return n.NightlyConfig(**kw)


def test_the_bots_lock_was_looked_for_in_data_dir_when_sqlite_path_said_otherwise(tmp_path):
    """The bot locks the folder of its resolved sqlite_path (``instance_lock.lock_dir_for``), which
    is not ``data_dir`` when TBOT_SQLITE_PATH is set on its own."""
    from tbot.ops.instance_lock import lock_dir_for, lock_path_for
    elsewhere = tmp_path / "ledger_here" / "tbot.sqlite3"
    cfg = _config(tmp_path, env={"TBOT_SQLITE_PATH": str(elsewhere)})
    got = n.bot_lock_path(cfg)
    assert got == lock_path_for(lock_dir_for({"sqlite_path": str(elsewhere)}))
    assert got.parent == (tmp_path / "ledger_here").resolve() and got.name == "tbot.lock"
    assert got.parent != (tmp_path / "data").resolve()


def test_the_bots_lock_default_moved_when_nothing_said_otherwise(tmp_path):
    from tbot.ops.instance_lock import lock_path_for
    cfg = _config(tmp_path)
    assert n.bot_lock_path(cfg) == lock_path_for(tmp_path / "data")      # the bot's own default
    empty = _config(tmp_path, env={"TBOT_SQLITE_PATH": ""})
    assert n.bot_lock_path(empty) == lock_path_for(tmp_path / "data")    # empty is not set


def test_the_sqlite_path_of_the_run_lost_to_the_environment(tmp_path):
    from tbot.ops.instance_lock import lock_path_for
    given = tmp_path / "given" / "tbot.sqlite3"
    cfg = _config(tmp_path, sqlite_path=given,
                  env={"TBOT_SQLITE_PATH": str(tmp_path / "env" / "tbot.sqlite3")})
    assert n.bot_lock_path(cfg) == lock_path_for(tmp_path / "given")


def test_an_explicit_lock_was_overridden_by_a_derived_one(tmp_path):
    cfg = _config(tmp_path, bot_lock=tmp_path / "mine" / "x.lock",
                  env={"TBOT_SQLITE_PATH": str(tmp_path / "e" / "tbot.sqlite3")})
    assert n.bot_lock_path(cfg) == tmp_path / "mine" / "x.lock"
