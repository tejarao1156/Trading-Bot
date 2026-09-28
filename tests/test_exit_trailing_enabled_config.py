"""The one switch, and reaching the component that acts on it.

DESIGN-live-trail-2026-09-28.md section S1: ``exit_trailing_enabled`` is a
config key, DEFAULT ``True`` by the operator's own decision, overridable by
``TBOT_EXIT_TRAILING_ENABLED``, and it reaches the live engine through
exactly one place -- ``app.build``'s ``ExitRules(...)`` construction. The
dataclass field it sets, ``ExitRules.trailing_enabled``, keeps its own
default of ``False`` so every other construction of ``ExitRules`` in this
repository -- every existing test, the research replay, the Strategy Lab --
is unaffected by this key existing at all.
"""
from __future__ import annotations

import pathlib
import tempfile

from tbot.app import build
from tbot.config import DEFAULTS, ENV_OVERRIDES, load_config
from tbot.risk.exits import ExitRules


def test_the_config_default_is_true_but_the_dataclass_default_stays_false():
    """The operator's decision is a config default, never a code default.

    Flipping ``ExitRules.trailing_enabled``'s own default to ``True`` would
    turn on the trail for every caller that builds a bare ``ExitRules()`` --
    every test in ``tests/test_exits_v2_switch_off.py`` and everywhere else
    that never reads config -- which is exactly the "changes what an old
    caller gets back" Requirement Zero forbids.
    """
    assert DEFAULTS["exit_trailing_enabled"] is True
    assert ExitRules().trailing_enabled is False


def test_the_env_override_name_is_tbot_exit_trailing_enabled():
    assert ENV_OVERRIDES["TBOT_EXIT_TRAILING_ENABLED"] == "exit_trailing_enabled"


def test_load_config_honours_the_environment_override():
    assert load_config(env={})["exit_trailing_enabled"] is True
    assert load_config(env={"TBOT_EXIT_TRAILING_ENABLED": "false"}
                       )["exit_trailing_enabled"] is False
    assert load_config(env={"TBOT_EXIT_TRAILING_ENABLED": "true"}
                       )["exit_trailing_enabled"] is True


def test_an_unreadable_override_is_refused_rather_than_silently_armed():
    """A boolean that cannot be parsed raises, at boot, rather than the
    trail silently landing on or off from a typo the operator never sees.
    """
    import pytest

    from tbot.config import ConfigError

    with pytest.raises(ConfigError):
        load_config(env={"TBOT_EXIT_TRAILING_ENABLED": "sort-of"})


def test_app_build_wires_the_config_default_into_the_engines_exit_rules():
    """The default (True) actually reaches ``Engine.exit_rules`` through a
    real ``app.build`` boot, not merely through ``load_config``.
    """
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp()})
    try:
        assert app.config["exit_trailing_enabled"] is True
        assert app.engine.exit_rules.trailing_enabled is True
    finally:
        app.close()


def test_app_build_wires_an_explicit_false_into_the_engines_exit_rules():
    """The disarm path (S1): one environment line, no code change."""
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp(),
                 "TBOT_EXIT_TRAILING_ENABLED": "false"})
    try:
        assert app.engine.exit_rules.trailing_enabled is False
    finally:
        app.close()


def test_the_exit_rules_construction_in_app_py_is_one_hunk():
    """WO-C is editing ``app.py`` elsewhere in the same build; this section
    owns exactly one hunk there, at the ``ExitRules(...)`` construction, and
    nothing else in ``app.py``. A source check rather than a diff, so it
    keeps holding after this change is committed: the construction reads
    ``config["exit_trailing_enabled"]`` and nothing else in the file
    constructs an ``ExitRules`` off a bare config lookup for this key.
    """
    import tbot.app as app_mod

    src = pathlib.Path(app_mod.__file__).read_text()
    assert 'trailing_enabled=bool(config["exit_trailing_enabled"])' in src
    assert src.count('config["exit_trailing_enabled"]') == 1
