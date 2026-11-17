"""The frozen config of a rule (LEARNING-LOOP T1.1; registers R2a-F19, R2b-S6, R3a-F7, R3a-F8).

A rule is judged against the configuration the bot really runs, frozen at registration:
``DEFAULTS``, then the ``TBOT_*`` values of the bot's environment, then the cached settings
rows (validated, minus the keys the environment sets), then the profile clamp last. These
tests hold that chain, the read-only mapping and the things that must never reach the stored
copy. The parity of the chain with ``config_sync.apply_overlay`` is its own file
(``test_rule_frozen_config_parity.py``).
"""
from __future__ import annotations

import datetime as dt
import json
import math

import pytest

from tbot.config import DEFAULTS
from tbot.shadow_learning.rules import frozen as fz
from tbot.storage.config_table import NEVER_SHARED

NOW = dt.datetime(2026, 11, 17, 12, 0, tzinfo=dt.UTC)


def cache(tmp_path, rows):
    path = tmp_path / "config_cache.json"
    path.write_text(json.dumps(rows))
    return path


def build(tmp_path, rows=None, env=None):
    return fz.build_frozen(env or {}, cache(tmp_path, rows or {}), now=NOW)


# ------------------------------------------------------------------ the mapping
def test_a_missing_key_read_was_answered_with_none(tmp_path):
    """``Mapping.get`` swallows a missing key; the frozen mapping must raise instead (R3a-F8)."""
    frozen = build(tmp_path)
    with pytest.raises(fz.MissingConfigKey, match="no_such_key"):
        frozen["no_such_key"]
    with pytest.raises(fz.MissingConfigKey):
        frozen.get("no_such_key")
    with pytest.raises(fz.MissingConfigKey):
        frozen.get("no_such_key", 0.0)
    assert "no_such_key" not in frozen
    assert "profile" in frozen
    assert not issubclass(fz.MissingConfigKey, KeyError)


def test_a_frozen_config_could_be_written_to(tmp_path):
    frozen = build(tmp_path)
    with pytest.raises(TypeError):
        frozen["capital"] = 1.0           # type: ignore[index]
    with pytest.raises(AttributeError):
        frozen.update({"capital": 1.0})   # type: ignore[attr-defined]
    copy = frozen.record()                # a copy: writing to it must not reach the freeze
    copy["values"]["capital"] = -1.0
    assert frozen["capital"] == DEFAULTS["capital"]


def test_the_frozen_mapping_reads_like_a_mapping(tmp_path):
    frozen = build(tmp_path)
    assert dict(frozen)["profile"] == "paper"
    assert len(frozen) == len(list(frozen))
    assert frozen["stop_fraction"] == DEFAULTS["stop_fraction"]


def test_the_declared_constants_are_in_the_mapping(tmp_path):
    """Two rules read keys outside DEFAULTS; the replay's host values are declared (R3a-F8, R2a-F19)."""
    frozen = build(tmp_path)
    assert frozen["capital_record_unknown"] is False
    assert frozen["event_iv_kink_threshold"] == 0.15
    assert frozen["venue_is_remote"] is True
    assert fz.VENUE_IS_REMOTE is True
    assert frozen["dry_run"] is True and frozen["learning_mode"] is True
    assert frozen["profile"] == "paper"
    assert set(fz.DECLARED_CONSTANTS).isdisjoint(DEFAULTS), \
        "a declared constant shadows a real setting"


# ------------------------------------------------------------- what is stored
def test_a_never_shared_key_reached_the_stored_copy_or_the_hash(tmp_path):
    env = {"TBOT_DATA_DIR": "/somewhere/else", "TBOT_DRY_RUN": "false",
           "TBOT_LEARNING_MODE": "false", "TBOT_SYMBOL": "SPY",
           "TBOT_OPENROUTER_API_KEY": "sk-not-for-the-file"}
    frozen = build(tmp_path, env=env)
    record = frozen.record()
    assert not (set(record["values"]) & NEVER_SHARED)
    text = json.dumps(record)
    assert "sk-not-for-the-file" not in text and "/somewhere/else" not in text
    assert not (set(frozen.hashed_part()["values"]) & NEVER_SHARED)
    # the host's own dry_run / learning_mode are NOT carried: the replay declares its own.
    assert frozen["dry_run"] is True and frozen["learning_mode"] is True


def test_a_secret_in_the_environment_reached_the_frozen_config(tmp_path):
    env = {"TBOT_SUPABASE_DB_URL": "postgres://u:pw@h/db", "SUPABASE_DB_URL": "postgres://x",
           "OPENROUTER_API_KEY": "sk-nothing", "PATH": "/bin"}
    frozen = build(tmp_path, env=env)
    text = json.dumps(frozen.record())
    for secret in ("postgres://", "sk-nothing"):
        assert secret not in text
    assert frozen["profile"] == "paper"


@pytest.mark.parametrize("env, venue", [
    ({"HOOD_USERNAME": "someone"}, "robinhood"),
    ({"ROBINHOOD_TOKEN": "t"}, "robinhood"),
    ({"IBKR_ACCOUNT": "DU123"}, "ibkr"),
    ({"IB_GATEWAY_HOST": "localhost", "TBOT_PROFILE": "paper"}, "ibkr"),
])
def test_real_money_credentials_in_the_environment_froze_a_paper_profile(tmp_path, env, venue):
    """The bot would run as prod with those credentials present; the loop is not told it is
    paper. It refuses, naming the venue and never the value."""
    with pytest.raises(fz.FrozenConfigError, match=venue) as raised:
        build(tmp_path, env=env)
    for value in env.values():
        assert len(value) < 4 or value == "paper" or value not in str(raised.value)


def test_an_empty_real_money_variable_refused_the_freeze(tmp_path):
    """An unset variable in a .env file arrives as an empty string and is not a credential."""
    assert build(tmp_path, env={"HOOD_USERNAME": ""})["profile"] == "paper"


# ----------------------------------------------------------------- the environment file
def test_an_environment_file_was_read_like_load_dotenv(tmp_path):
    path = tmp_path / "fixture.env"
    path.write_text("# a comment\n\nTBOT_STOP_FRACTION=0.3\nTBOT_PROFILE=\"paper\"\n"
                    "OPENROUTER_API_KEY='sk-in-the-file'\nno equals sign\n  TBOT_MAX_DTE = 60 \n"
                    "TBOT_STOP_FRACTION=0.4\n")
    parsed = fz.parse_env_file(path)
    assert parsed == {"TBOT_STOP_FRACTION": "0.3", "TBOT_PROFILE": "paper",
                      "OPENROUTER_API_KEY": "sk-in-the-file", "TBOT_MAX_DTE": "60"}
    frozen = fz.build_frozen(parsed, cache(tmp_path, {}), now=NOW)
    assert frozen["stop_fraction"] == 0.3 and frozen["max_dte"] == 60
    assert "sk-in-the-file" not in json.dumps(frozen.record())


def test_an_environment_file_was_looked_for_by_itself(tmp_path, monkeypatch):
    """There is no default path: a missing or unnamed file is an error or not read at all."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("TBOT_STOP_FRACTION=0.4\n")
    with pytest.raises(fz.FrozenConfigError, match="not found"):
        fz.parse_env_file(tmp_path / "absent.env")
    assert build(tmp_path)["stop_fraction"] == DEFAULTS["stop_fraction"]


def test_an_environment_file_that_is_not_text_was_read(tmp_path):
    path = tmp_path / "bad.env"
    path.write_bytes(b"TBOT_X=\xff\xfe")
    with pytest.raises(fz.FrozenConfigError, match="unreadable"):
        fz.parse_env_file(path)


def test_a_prod_profile_was_frozen_for_a_paper_loop(tmp_path):
    with pytest.raises(fz.FrozenConfigError, match="paper"):
        build(tmp_path, env={"TBOT_PROFILE": "prod"})


def test_a_missing_settings_cache_froze_the_defaults_silently(tmp_path):
    with pytest.raises(fz.FrozenConfigError, match="not found"):
        fz.build_frozen({}, tmp_path / "absent.json", now=NOW)


def test_a_settings_cache_of_the_wrong_shape_was_believed(tmp_path):
    path = tmp_path / "config_cache.json"
    path.write_text("[1, 2, 3]")
    with pytest.raises(fz.FrozenConfigError, match="object"):
        fz.build_frozen({}, path, now=NOW)
    path.write_text("{not json")
    with pytest.raises(fz.FrozenConfigError, match="unreadable"):
        fz.build_frozen({}, path, now=NOW)


def test_a_naive_freeze_time_was_accepted(tmp_path):
    with pytest.raises(ValueError, match="timezone"):
        fz.build_frozen({}, cache(tmp_path, {}), now=dt.datetime(2026, 11, 17, 12, 0))


def test_a_non_finite_value_reached_the_hash(tmp_path):
    """NaN is kept on purpose for the commission (``NAN_REFUSED_DOWNSTREAM``); a freeze refuses it."""
    with pytest.raises(fz.FrozenConfigError, match="commission_per_contract"):
        build(tmp_path, env={"TBOT_COMMISSION_PER_CONTRACT": "nan"})


# --------------------------------------------------------------- the chain's order
def test_a_settings_row_did_not_overrule_the_default(tmp_path):
    frozen = build(tmp_path, rows={"stop_fraction": 0.30})
    assert frozen["stop_fraction"] == 0.30
    assert frozen.record()["provenance"]["key_sources"]["stop_fraction"] == "settings row"


def test_a_row_overruled_the_environment(tmp_path):
    """The environment is this host speaking about this host; a shared row must not win."""
    frozen = build(tmp_path, rows={"stop_fraction": 0.30}, env={"TBOT_STOP_FRACTION": "0.40"})
    assert frozen["stop_fraction"] == 0.40
    prov = frozen.record()["provenance"]
    assert prov["key_sources"]["stop_fraction"] == "environment"
    assert "stop_fraction" in prov["rows_dropped_for_environment"]


def test_an_out_of_bounds_row_was_clamped_instead_of_refused(tmp_path):
    frozen = build(tmp_path, rows={"stop_fraction": 9.0})
    assert frozen["stop_fraction"] == DEFAULTS["stop_fraction"]
    refused = frozen.record()["provenance"]["rows_refused"]
    assert any("stop_fraction" in line for line in refused)


def test_a_never_shared_row_changed_the_frozen_config(tmp_path):
    frozen = build(tmp_path, rows={"dry_run": False, "symbol": "SPY"})
    assert frozen["dry_run"] is True
    assert "symbol" not in frozen


def test_the_profile_clamp_ran_before_the_rows_instead_of_after(tmp_path):
    """A row cannot widen a prod ceiling. (``build_frozen`` refuses prod, so use the chain.)"""
    env = {"TBOT_PROFILE": "prod"}
    resolved = fz.resolve_config(env, {"drawdown_halt_fraction": 0.80})
    assert resolved.merged["profile"] == "prod"
    assert resolved.merged["drawdown_halt_fraction"] <= 0.30


def test_a_row_set_the_profile(tmp_path):
    frozen = build(tmp_path, rows={"profile": "prod"})
    assert frozen["profile"] == "paper"


def test_an_ordering_the_environment_broke_was_kept(tmp_path):
    """TBOT start=50 over rows 20/40 ran a window of 50 to 40; the row is refused instead."""
    env = {"TBOT_OPENING_DRIVE_FIRST_ENTRY_MIN": "50"}
    resolved = fz.resolve_config(env, {"opening_drive_first_entry_min": 20,
                                       "opening_drive_end_min": 40})
    assert resolved.merged["opening_drive_first_entry_min"] == 50
    assert resolved.merged["opening_drive_end_min"] == DEFAULTS["opening_drive_end_min"]
    assert resolved.orderings_refused


# ---------------------------------------------------------------- record, hash part
def test_a_frozen_record_did_not_read_back_equal(tmp_path):
    frozen = build(tmp_path, rows={"stop_fraction": 0.30})
    again = fz.FrozenConfig.from_record(json.loads(json.dumps(frozen.record())))
    assert again.hashed_part() == frozen.hashed_part()
    assert dict(again) == dict(frozen)


def test_building_twice_gave_two_different_hashed_parts(tmp_path):
    a = build(tmp_path, rows={"stop_fraction": 0.30})
    b = fz.build_frozen({}, tmp_path / "config_cache.json",
                        now=NOW + dt.timedelta(hours=5))
    assert a.hashed_part() == b.hashed_part()
    assert a.record()["provenance"] != b.record()["provenance"]


def test_the_hashed_part_leaves_out_where_it_came_from(tmp_path):
    part = build(tmp_path).hashed_part()
    assert set(part) == {"schema", "values", "declared"}


def test_the_stored_values_hold_only_json_numbers(tmp_path):
    values = build(tmp_path).record()["values"]
    for key, value in values.items():
        assert isinstance(value, (bool, int, float, str)), key
        if isinstance(value, float):
            assert math.isfinite(value), key


@pytest.mark.parametrize("mutate, message", [
    (lambda r: r["values"].update(no_such_setting=1), "no such setting"),
    (lambda r: r["values"].update(dry_run=True), "never shared"),
    (lambda r: r["values"].update(stop_fraction="0.3"), "stop_fraction"),
    (lambda r: r["values"].update(stop_fraction=float("nan")), "finite"),
    (lambda r: r["declared"].update(profile="prod"), "declared"),
    (lambda r: r.update(schema=99), "schema"),
    (lambda r: r.pop("values"), "values"),
])
def test_a_tampered_frozen_record_was_accepted(tmp_path, mutate, message):
    record = json.loads(json.dumps(build(tmp_path).record()))
    mutate(record)
    with pytest.raises(fz.FrozenConfigError, match=message):
        fz.FrozenConfig.from_record(record)


def test_the_environment_filter_dropped_what_it_should(tmp_path):
    kept = fz.tbot_environment({
        "TBOT_STOP_FRACTION": "0.3", "TBOT_PROFILE": "paper", "TBOT_DATA_DIR": "/x",
        "TBOT_DRY_RUN": "false", "TBOT_OPENROUTER_API_KEY": "k", "PATH": "/bin",
        "HOOD_TOKEN": "t", "TBOT_UNKNOWN_THING": "1", "TBOT_EMPTY": ""})
    assert kept == {"TBOT_STOP_FRACTION": "0.3", "TBOT_PROFILE": "paper"}
