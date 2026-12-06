"""D12 fix round (25 Nov 2026): the six RETIRED settings no longer read their ``TBOT_*`` variable.

D12 removed the model layer and kept six settings as inert keys, because all eight registered rule files froze them and
``FrozenConfig`` raises for a stored key that ``DEFAULTS`` lacks: ``llm_enabled``, ``llm_daily_call_cap``,
``llm_spend_ceiling_usd``, ``llm_timeout_s``, ``llm_cycle_budget_s`` and ``run_now_trigger_enabled``. The brief and the CLAUDE.md
entry of D12 said the settings-source WARNING about them would stop. It did not: ``ENV_OVERRIDES`` is built from ``DEFAULTS``, so the
host's ``TBOT_LLM_ENABLED`` (set in the launchd environment) was still read, and ``apply_overlay`` wrote "settings row for
'llm_enabled' ignored: the environment sets it explicitly on this host" at WARNING on every settings read (1,554 lines in one day's
log). ``ENV_OVERRIDES`` is now built from ``DEFAULTS`` minus the six, so a retired key's environment name is ignored and its settings
row is accepted, read by nothing.

Every test is named after the mistake it guards. Nothing here reads a ``.env`` file or the real environment: each test passes its
own mapping.
"""
from __future__ import annotations

import json
import logging

import pytest

from tbot import config as cfgmod
from tbot.config import DEFAULTS, ENV_OVERRIDES, env_set_keys, load_config
from tbot.storage import config_sync
from tbot.storage.config_table import NEVER_SHARED

RETIRED = frozenset({
    "llm_enabled", "llm_daily_call_cap", "llm_spend_ceiling_usd", "llm_timeout_s",
    "llm_cycle_budget_s", "run_now_trigger_enabled",
})
RETIRED_ENV = {f"TBOT_{k.upper()}" for k in RETIRED}


def _rows_like_the_live_cache() -> dict:
    """The six rows as the live settings cache holds them on 25 Nov 2026: each equal to its built-in default."""
    return {k: DEFAULTS[k] for k in sorted(RETIRED)}


@pytest.fixture(autouse=True)
def _fresh_named_once():
    config_sync._NAMED_ONCE.clear()
    yield
    config_sync._NAMED_ONCE.clear()


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]


def test_the_retired_keys_list_in_config_is_the_six_the_registered_rules_froze():
    assert cfgmod.RETIRED_MODEL_KEYS == RETIRED
    assert isinstance(cfgmod.RETIRED_MODEL_KEYS, frozenset)
    assert set(DEFAULTS) >= RETIRED, "a retired key left DEFAULTS: FrozenConfig.from_record raises for the eight registered rules"
    assert not (RETIRED & NEVER_SHARED), "the six are frozen in the eight rule files, so they are not never-shared"


def test_a_retired_keys_environment_name_was_still_generated():
    """The mistake: ``ENV_OVERRIDES`` held ``TBOT_LLM_ENABLED`` and its five neighbours, so a variable set for a layer that is gone
    pinned a settings row and wrote a WARNING at every read."""
    assert not (RETIRED_ENV & set(ENV_OVERRIDES)), sorted(RETIRED_ENV & set(ENV_OVERRIDES))
    assert not (RETIRED & set(ENV_OVERRIDES.values()))


def test_every_other_environment_name_is_still_generated():
    """Nothing else moved: each key but the six keeps its ``TBOT_<KEY>`` name, and no new name appeared."""
    # S1 (25 Nov 2026): the removed market lane's switch is retired the same way (``RETIRED_MARKET_KEYS``), so it has no name either.
    left_out = RETIRED | cfgmod.RETIRED_MARKET_KEYS
    expected = {f"TBOT_{k.upper()}": k for k in DEFAULTS if k not in left_out}
    assert expected == ENV_OVERRIDES
    assert len(ENV_OVERRIDES) == len(DEFAULTS) - len(left_out)
    for name in ("TBOT_MAX_COST_PER_CONTRACT", "TBOT_PROFILE", "TBOT_LONG_TERM_STOP_FRACTION",
                 "TBOT_SHADOW_AUTO_PROMOTION_ENABLED", "TBOT_LEARNING_ARCHIVE_ENABLED", "TBOT_RULE_LOOP_ENABLED"):
        assert name in ENV_OVERRIDES, name


@pytest.mark.parametrize("name,value", [
    ("TBOT_LLM_ENABLED", "0"), ("TBOT_LLM_ENABLED", "1"), ("TBOT_LLM_DAILY_CALL_CAP", "7"),
    ("TBOT_LLM_SPEND_CEILING_USD", "0.5"), ("TBOT_LLM_TIMEOUT_S", "99"), ("TBOT_LLM_CYCLE_BUDGET_S", "3.0"),
    ("TBOT_RUN_NOW_TRIGGER_ENABLED", "0"),
])
def test_load_config_read_a_retired_environment_name(name, value):
    """A retired key keeps its built-in value whatever the host's environment says: nothing reads it, and the freeze must not
    record a value that nothing chose."""
    cfg = load_config(env={name: value})
    key = name.removeprefix("TBOT_").lower()
    assert cfg[key] == DEFAULTS[key], (name, cfg[key])
    assert cfg == load_config(env={}), "an environment name for a retired key changed another value"


def test_env_set_keys_named_a_retired_key():
    assert not (env_set_keys({n: "1" for n in RETIRED_ENV}) & RETIRED)
    assert env_set_keys({"TBOT_MAX_COST_PER_CONTRACT": "500", "TBOT_LLM_ENABLED": "1"}) == {"max_cost_per_contract"}


def test_a_settings_row_for_a_retired_key_was_warned_about_at_every_read(caplog):
    """The mistake as it ran live: the host sets ``TBOT_LLM_ENABLED``, the table holds the six rows at their defaults, and every
    settings read wrote one WARNING per key the environment set. The six rows now load without a word, and nothing else about
    the merge changes."""
    env = {"TBOT_LLM_ENABLED": "1", "TBOT_LLM_TIMEOUT_S": "10", "TBOT_RUN_NOW_TRIGGER_ENABLED": "1"}
    rows = _rows_like_the_live_cache()
    base = load_config(env=env)
    with caplog.at_level(logging.INFO, logger="tbot.storage.config_sync"):
        merged = config_sync.apply_overlay(base, rows, env=env)
        again = config_sync.apply_overlay(base, rows, env=env)
    said = [m for m in (r.getMessage() for r in caplog.records) if "llm_" in m or "run_now" in m or "explicitly" in m]
    assert said == [], said
    assert _warnings(caplog) == [], _warnings(caplog)
    assert merged == again == config_sync.apply_overlay(load_config(env={}), rows, env={})


def test_a_retired_rows_value_was_dropped_for_an_environment_name_nothing_reads(caplog):
    """A row for a retired key is accepted now (nothing reads it): the table's 25 stands where the host's variable used to win. The
    one new line is the ordinary stale-row WARNING for any row that differs from its default, which the old code never reached
    because the environment dropped the row first. No line says the environment set the key."""
    env = {"TBOT_LLM_TIMEOUT_S": "7"}
    base = load_config(env=env)
    assert base["llm_timeout_s"] == DEFAULTS["llm_timeout_s"], "the variable was read"
    with caplog.at_level(logging.INFO, logger="tbot.storage.config_sync"):
        merged = config_sync.apply_overlay(base, {"llm_timeout_s": 25}, env=env)
    assert merged["llm_timeout_s"] == 25
    text = " ".join(_warnings(caplog))
    assert "explicitly" not in text, text


def test_the_other_environment_names_still_pin_a_settings_row(caplog):
    """The pin is still there for every key that has an environment name."""
    env = {"TBOT_MAX_COST_PER_CONTRACT": "500", "TBOT_LLM_ENABLED": "1"}
    base = load_config(env=env)
    with caplog.at_level(logging.INFO, logger="tbot.storage.config_sync"):
        merged = config_sync.apply_overlay(base, {"max_cost_per_contract": 100.0, "llm_enabled": True}, env=env)
    assert merged["max_cost_per_contract"] == 500.0
    said = _warnings(caplog)
    assert any("max_cost_per_contract" in m and "explicitly" in m for m in said), said
    assert not any("llm_enabled" in m for m in said), said


# ------------------------------------------------------------------------------------------------ the freeze
@pytest.fixture()
def cache(tmp_path):
    path = tmp_path / "config_cache.json"
    path.write_text(json.dumps(_rows_like_the_live_cache()))
    return path


def _hashed(env, cache, **kw):
    import datetime as dt

    from tbot.shadow_learning.rules.frozen import build_frozen

    frozen = build_frozen(env, cache, now=dt.datetime(2026, 11, 25, 22, 0, tzinfo=dt.UTC), **kw)
    return frozen, json.dumps(frozen.hashed_part(), sort_keys=True)


@pytest.mark.parametrize("env", [
    {"TBOT_LLM_ENABLED": "1"},
    {"TBOT_LLM_ENABLED": "0"},
    {"TBOT_LLM_ENABLED": "0", "TBOT_LLM_DAILY_CALL_CAP": "7", "TBOT_LLM_SPEND_CEILING_USD": "0.5",
     "TBOT_LLM_TIMEOUT_S": "99", "TBOT_LLM_CYCLE_BUDGET_S": "3.0", "TBOT_RUN_NOW_TRIGGER_ENABLED": "0"},
], ids=["equal-to-default", "different-from-default", "all-six-different"])
def test_a_retired_environment_name_moved_the_freeze_or_its_provenance(env, cache):
    """The registered rules froze the six keys at their built-in values and recorded no environment name. A freeze made on a host
    that still sets one of the old variables must not differ from a freeze made on a clean host: not in the hashed part (the rule
    hash covers it), and not in the names the provenance lists."""
    _clean, clean_text = _hashed({}, cache)
    frozen, text = _hashed(env, cache)
    assert text == clean_text, "the hashed part of the freeze moved"
    assert frozen.record()["provenance"]["environment_names"] == []
    assert {k: frozen[k] for k in RETIRED} == {k: DEFAULTS[k] for k in RETIRED}


def test_another_environment_name_still_reaches_the_freeze(cache):
    """The control: the freeze still records a variable it knows."""
    frozen, text = _hashed({"TBOT_MAX_COST_PER_CONTRACT": "500", "TBOT_LLM_ENABLED": "0"}, cache)
    assert frozen["max_cost_per_contract"] == 500.0
    assert frozen.record()["provenance"]["environment_names"] == ["TBOT_MAX_COST_PER_CONTRACT"]
    _clean, clean_text = _hashed({}, cache)
    assert text != clean_text


def test_the_environment_the_freeze_keeps_did_not_name_a_retired_key():
    from tbot.shadow_learning.rules.frozen import tbot_environment

    kept = tbot_environment({**{n: "1" for n in RETIRED_ENV}, "TBOT_MAX_COST_PER_CONTRACT": "500"})
    assert kept == {"TBOT_MAX_COST_PER_CONTRACT": "500"}


def test_the_eight_registered_rules_still_hash_the_same_on_a_host_that_sets_a_retired_variable(monkeypatch):
    """The eight rule files carry their own frozen config: loading one reads no environment. Run with the six variables set in
    the process environment, as on the live host, each file still loads and keeps the hash its file name carries."""
    import pathlib

    from tbot.shadow_learning.rules import schema as sc
    from tbot.shadow_learning.rules.frozen import FrozenConfig

    folder = pathlib.Path(__file__).resolve().parent / "fixtures" / "registered_rules_25_nov"
    files = sorted(folder.glob("*.json"))
    assert len(files) == 8, [f.name for f in files]
    for name in RETIRED_ENV:
        monkeypatch.setenv(name, "0")
    for path in files:
        raw = sc.parse_rule_text(path.read_text(encoding="utf-8"))
        values = raw["frozen_config"]["values"]
        assert set(values) >= RETIRED, path.name
        assert {k: values[k] for k in RETIRED} == {k: DEFAULTS[k] for k in RETIRED}, path.name
        FrozenConfig.from_record(raw["frozen_config"])
        rule = sc.validate_rule(raw, registered=True)
        assert isinstance(rule, sc.Rule), (path.name, getattr(rule, "reasons", rule))
        assert sc.rule_hash(raw) in path.name
