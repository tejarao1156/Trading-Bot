"""The one switch (NEWS-SWITCH): ``news_widened_direction_enabled``, False by default,
read by the polarity reader the way the reader actually reads configuration.

The shape is ``tests/test_premarket_recorder_enabled_config.py``'s, with one
difference that is the point of this file. ``direction_for_cluster`` is called by the
engine's view, the dashboard and the premarket recorder with no configuration in
hand, so its flag cannot arrive as an argument; ``compute/polarity.py`` asks
``load_config()`` itself, once per process. That makes the key HOST-ONLY
(``config_table.HOST_ONLY``): a settings-table row is merged, logged as the table
winning, and reaches nobody -- the exact defect ``commission_per_contract`` had.

A NEW key on purpose: a settings-table row outranks a changed default (the R17D-A
lesson), and a key nobody has seen has no stale row. Arming is one ``.env`` line,
``TBOT_NEWS_WIDENED_DIRECTION_ENABLED=true``, plus a restart while flat; rollback is
the line removed. The behaviour the switch selects is pinned by
``tests/test_a_widened_direction_reading_reached_a_score_while_the_switch_was_off.py``.
"""
from __future__ import annotations

import ast
import json
import logging
import pathlib

import pytest

import tbot
from tbot.app import build
from tbot.compute import polarity
from tbot.config import DEFAULTS, ENV_OVERRIDES, ConfigError, load_config
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import HOST_ONLY, ConfigTable, validate_overlay

KEY = "news_widened_direction_enabled"
ENV = "TBOT_NEWS_WIDENED_DIRECTION_ENABLED"


@pytest.fixture(autouse=True)
def _read_the_switch_afresh(monkeypatch):
    """The reader keeps its answer for the life of the process; each test starts with
    none and with the variable EMPTY, whatever this machine's environment holds. Empty,
    not absent: ``build`` merges ``.env`` into every key that is absent, so an absent
    variable lets an operator's armed line in. An empty one is ignored by the loader and
    kept by ``load_dotenv``."""
    monkeypatch.setattr(polarity, "_widened_switch", None)
    monkeypatch.setenv(ENV, "")


def _reread(monkeypatch) -> bool:
    monkeypatch.setattr(polarity, "_widened_switch", None)
    return polarity.widened_direction_enabled()


def test_the_widened_direction_switch_defaults_off():
    assert DEFAULTS[KEY] is False
    assert type(DEFAULTS[KEY]) is bool          # its bound: a row and the host must be a bool
    assert load_config(env={})[KEY] is False


def test_the_env_override_name_is_tbot_news_widened_direction_enabled():
    assert ENV_OVERRIDES[ENV] == KEY
    assert load_config(env={ENV: "true"})[KEY] is True
    assert load_config(env={ENV: "off"})[KEY] is False


def test_an_unreadable_widened_direction_override_armed_the_widening(monkeypatch, caplog):
    """A typo must be refused at boot, never read as 'on' -- and the reader, which runs
    inside a cycle that never raises, must keep the OLD rules when it meets one."""
    for bad in ("sort-of", "2", "enabled", "tru"):
        with pytest.raises(ConfigError):
            load_config(env={ENV: bad})
        monkeypatch.setenv(ENV, bad)
        with caplog.at_level(logging.ERROR, logger="tbot.compute.polarity"):
            assert _reread(monkeypatch) is False, bad
    assert len([r for r in caplog.records if "switch could not be read" in r.getMessage()]) == 4


def test_a_configuration_that_raised_turned_the_widening_on(monkeypatch, caplog):
    """The reader never raises and never guesses 'on'. A configuration that cannot be
    loaded leaves the old rules in force, says so once, and is not asked again for
    every cluster of every cycle."""
    calls = []

    def broken():
        calls.append(1)
        raise RuntimeError("config unreadable")

    monkeypatch.setattr(polarity, "load_config", broken)
    with caplog.at_level(logging.ERROR, logger="tbot.compute.polarity"):
        assert all(polarity.widened_direction_enabled() is False for _ in range(200))
    assert len(calls) == 1
    assert len([r for r in caplog.records if r.levelno == logging.ERROR]) == 1


@pytest.mark.parametrize("value", ["true", "TRUE", " True ", "1", "yes", "on",
                                   "false", "FALSE", "0", "no", "off"])
def test_the_switch_was_read_from_the_wrong_source(monkeypatch, value):
    """The reader sees what the bot's own loader sees on the same environment: the
    process environment, through ``load_config``, under the key's derived name. Not a
    constant, not another key, not the settings table."""
    expected = load_config(env={ENV: value})[KEY]
    monkeypatch.setenv(ENV, value)
    assert _reread(monkeypatch) is expected
    assert expected is (value.strip().lower() in {"true", "1", "yes", "on"})


def test_an_absent_or_empty_variable_armed_the_widening(monkeypatch):
    assert _reread(monkeypatch) is False
    monkeypatch.setenv(ENV, "")             # an unset line in .env arrives as ""
    assert _reread(monkeypatch) is False


def test_the_reader_read_the_whole_configuration_for_every_cluster(monkeypatch):
    """``load_config`` costs about 180 microseconds. The answer is kept for the life of
    the process, like the fee schedule's commission: it changes at a restart."""
    calls = []
    real = polarity.load_config
    monkeypatch.setattr(polarity, "load_config", lambda: calls.append(1) or real())
    for _ in range(1000):
        polarity.widened_direction_enabled()
    assert len(calls) == 1


def test_a_stored_settings_row_was_accepted_for_a_switch_its_reader_never_sees(tmp_path):
    """With the variable unset a row would normally arm a switch, which is what an
    editable table is for -- but this reader calls ``load_config()`` itself and never
    sees the overlay, so a row would be merged, logged as winning, and change nothing.
    It is refused, and the complaint names the host variable that does reach it. Checked
    on the row check itself and on the path the bot takes: the table's local copy,
    loaded and merged."""
    assert KEY in HOST_ONLY
    accepted, complaints = validate_overlay({KEY: True}, DEFAULTS)
    assert accepted == {}
    assert len(complaints) == 1 and ENV in complaints[0], complaints

    cache = tmp_path / "settings.json"
    cache.write_text(json.dumps({KEY: True}))
    table = ConfigTable(cache_path=cache)
    overlay = table.load(DEFAULTS)
    assert overlay == {} and any(ENV in c for c in table.complaints), table.complaints
    assert apply_overlay(load_config(env={}), overlay, env={})[KEY] is False


def _config_reads(key: str) -> dict[str, list[str]]:
    """Every ``x[key]`` and ``x.get(key)`` in ``src/tbot``, by file, with the source of ``x``."""
    root = pathlib.Path(tbot.__file__).parent
    found: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            target = None
            if (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
                    and node.slice.value == key):
                target = node.value
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get" and node.args
                    and isinstance(node.args[0], ast.Constant) and node.args[0].value == key):
                target = node.func.value
            if target is not None:
                found.setdefault(path.relative_to(root).as_posix(), []).append(ast.unparse(target))
    return found


def test_a_host_only_switch_was_read_from_the_overlaid_configuration():
    """The refusal above is true only while every read of the key takes the host's
    configuration. Wiring a reader to the overlaid config anywhere fails here and means
    deleting the key from HOST_ONLY in the same change. And a key nothing reads is a
    promise not kept (``test_every_config_key_is_either_read_or_listed_as_pending``)."""
    reads = _config_reads(KEY)
    assert reads == {"compute/polarity.py": ["load_config()"]}, reads


@pytest.mark.parametrize("value, expected", [("true", True), ("false", False)])
def test_the_build_and_the_reader_read_one_value(monkeypatch, value, expected, tmp_path):
    """``build`` loads the configuration the app runs on; the polarity reader loads its
    own. Both come from the same environment, so the dashboard and the loop cannot
    show and trade different directions for one cluster."""
    monkeypatch.setenv(ENV, value)
    monkeypatch.setattr(polarity, "_widened_switch", None)
    monkeypatch.chdir(tmp_path)
    app = build({"TBOT_DATA_DIR": str(tmp_path), ENV: value})
    try:
        assert app.config[KEY] is expected
        assert polarity.widened_direction_enabled() is expected
    finally:
        app.close()


def test_the_shipped_default_build_left_the_widening_off(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    app = build({"TBOT_DATA_DIR": str(tmp_path)})
    try:
        assert app.config[KEY] is False
        assert polarity.widened_direction_enabled() is False
    finally:
        app.close()


def test_arming_the_news_switch_in_env_failed_the_default_off_tests(monkeypatch, tmp_path):
    """``build`` calls ``load_dotenv()``, which merges ``.env`` into ``os.environ`` for
    every key not already there. The autouse fixture used to ``delenv`` the switch, which
    left it absent, so on the day the operator armed the switch in ``.env`` the build
    merged that line in and the default-off tests read an armed switch. The fixture now
    ``setenv``s it to the empty string, which ``load_dotenv`` leaves alone and the loader
    ignores, and monkeypatch restores the original (absent) state afterwards.

    Reinstating ``delenv`` in the fixture makes this test fail on the polarity reader."""
    (tmp_path / ".env").write_text(f"{ENV}=true")
    monkeypatch.chdir(tmp_path)

    app = build({"TBOT_DATA_DIR": str(tmp_path)})
    try:
        assert app.config[KEY] is False
        assert polarity.widened_direction_enabled() is False
    finally:
        app.close()
