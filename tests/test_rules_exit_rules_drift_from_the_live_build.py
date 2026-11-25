"""The rule loop's exit rules must be the rules the bot builds, from the config alone.

LEARNING-LOOP T1.4 part B, ``exit_rules_from_config`` (review findings R2a-F3(b), R3a-F13).

The mistake this file guards. Today the live exit rules exist only inside the bot. They are
built inline in ``tbot.app.build`` (``ExitRules(...)``), then adjusted per cycle by
``event_aware_rules`` (``Engine._rules_at``) and per lot by ``profit_target_rules``
(``Engine._rules_for_position``). The research replay fell back to a bare ``ExitRules()``, and
that call reads ``load_config()`` for two of its fields. So a replay ran today's live config, not
the config a rule had frozen, and nothing said so.

``tbot.shadow_learning.rules.exit_rules`` is a copy of the three layers that reads only the
mapping it is given. A copy drifts. These tests build the live object the way the bot does
(``app.build``, then ``app.engine.exit_rules``, ``_rules_at`` and ``_rules_for_position``) and
compare it, field by field, with the copy on the same config.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import math
import os
import pathlib
import subprocess
import sys
from types import SimpleNamespace

import pytest

import tbot
import tbot.app as app_module
import tbot.config as config_module
import tbot.risk.exits as exits_module
from tbot.config import DEFAULTS, PROD, load_config
from tbot.data.events import TSLA_SCHEDULE
from tbot.market_calendar import ET
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Lot, Position
from tbot.shadow_learning.compute.macd_rsi import STRATEGY as MACD_RSI
from tbot.shadow_learning.rules import exit_rules as er

SRC_TBOT = pathlib.Path(tbot.__file__).resolve().parent
APP_PY = SRC_TBOT / "app.py"

# Every key the copy reads, in the three non-default environments below. Each key must take a
# non-default value in at least one of them, or a wrong key mapping could not show.
ENV_A = {
    "TBOT_EXPIRY_CLOSE_BEFORE_END_MIN": "25",
    "TBOT_CYCLE_SECONDS": "30",
    "TBOT_EXIT_TRAILING_ENABLED": "false",
    "TBOT_QUICK_PROFIT_ENABLED": "false",
    "TBOT_QUICK_PROFIT_DOLLARS": "20",
    "TBOT_QUICK_PROFIT_FRACTION": "0.02",
    "TBOT_MAX_HOLD_HOURS": "1.5",
    "TBOT_STOP_FRACTION": "0.3",
}
ENV_B = {
    "TBOT_LOSER_CUT_ENABLED": "true",
    "TBOT_LOSER_CUT_MINUTES": "7",
    "TBOT_LOSER_CUT_REACH_DOLLARS": "8",
    "TBOT_GIVEBACK_ENABLED": "false",
    "TBOT_GIVEBACK_GATE_DOLLARS": "8",
    "TBOT_GIVEBACK_FRACTION": "0.4",
    "TBOT_EXIT_TREND_MODE": "shadow",
    "TBOT_EXIT_FIRST_CONCESSION_TICKS": "1",
    "TBOT_EXIT_RETRY_MAX_IN_CYCLE": "0",
    "TBOT_MACD_RSI_ENABLED": "false",
}
ENV_C = {
    "TBOT_MACD_RSI_ENABLED": "true",
    "TBOT_MACD_RSI_INDICATOR_EXIT_ENABLED": "false",
    "TBOT_EXIT_TREND_MODE": "off",
    "TBOT_EXIT_FIRST_CONCESSION_TICKS": "2",
    "TBOT_EXIT_RETRY_MAX_IN_CYCLE": "2",
    "TBOT_STOP_FRACTION": "0.2",
    "TBOT_MACD_RSI_TAKE_PROFIT_DOLLARS": "25",
}
ENVIRONMENTS = {"defaults": {}, "a": ENV_A, "b": ENV_B, "c": ENV_C}

# A weekday that no scheduled release touches (the calendar's releases are far from it).
CLEAR_DAY = dt.datetime(2026, 11, 18, 11, 0, tzinfo=ET)


@pytest.fixture()
def quiet_build(monkeypatch, tmp_path):
    """``app.build`` with every dial-out replaced, on a scratch directory.

    Returns ``build(env) -> Application``. ``.env`` is never read, no mirror connects and no
    model list is fetched, so the build uses no network and touches only ``tmp_path``.
    """
    from tbot.storage.postgres import PostgresMirror

    monkeypatch.setattr(app_module, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(PostgresMirror, "connect", lambda self: False)
    # D12 (25 Nov 2026): the model-list request (``tbot.llm.catalog.fetch_free_models``) went with the model layer.
    built: list = []

    def build(env: dict[str, str]):
        number = len(built)
        data = tmp_path / f"data{number}"
        data.mkdir()
        app = app_module.build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true",
                                "TBOT_SQLITE_PATH": str(data / "tbot.sqlite3"), **env})
        built.append(app)
        return app

    yield build
    for app in built:
        app.close()


def _default_config() -> dict:
    """A full config with no environment at all (``load_config`` given an empty one)."""
    return dict(load_config({}))


# ======================================================================== layer 1: the build
@pytest.mark.parametrize("name", list(ENVIRONMENTS))
def test_the_replay_exit_rules_drifted_from_the_exit_rules_the_bot_builds(quiet_build, name):
    """Layer 1, field by field, on the defaults and on three configs that move every exit key.

    The live object is ``app.engine.exit_rules`` after ``app.build``. The copy gets the same
    ``app.config`` (the one the bot passed to its own construction)."""
    app = quiet_build(ENVIRONMENTS[name])
    live = app.engine.exit_rules
    mine = er.exit_rules_from_config(app.config)
    differing = {f.name: (getattr(live, f.name), getattr(mine, f.name))
                 for f in dataclasses.fields(ExitRules)
                 if getattr(live, f.name) != getattr(mine, f.name)}
    assert differing == {}, f"the copy differs from the live build on {differing}"
    assert mine == live


def test_the_environments_left_an_exit_key_at_its_default(quiet_build):
    """The test above proves nothing about a key that never leaves its default.

    Every key the copy reads must differ from the default in at least one environment, as the
    live build saw it (``app.config``), not as this file asked for it."""
    moved: set[str] = set()
    defaults = _default_config()
    for name, env in ENVIRONMENTS.items():
        if name == "defaults":
            continue
        config = quiet_build(env).config
        moved |= {key for key in er.EXIT_RULES_CONFIG_KEYS if config[key] != defaults[key]}
    assert moved == set(er.EXIT_RULES_CONFIG_KEYS), \
        f"never moved off the default: {sorted(set(er.EXIT_RULES_CONFIG_KEYS) - moved)}"


def test_the_defaults_config_without_a_build_builds_the_same_rules(quiet_build):
    """No application at all: ``load_config({})`` gives what the bot builds on a bare host."""
    app = quiet_build({})
    assert er.exit_rules_from_config(_default_config()) == app.engine.exit_rules


def _live_exit_rules_call() -> ast.Call:
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"))
    builds = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "build"]
    assert len(builds) == 1, "app.py must hold exactly one function named build"
    calls = [n.value for n in ast.walk(builds[0])
             if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
             and isinstance(n.value.func, ast.Name) and n.value.func.id == "ExitRules"
             and any(isinstance(t, ast.Name) and t.id == "exit_rules" for t in n.targets)]
    assert len(calls) == 1, "app.build must hold exactly one `exit_rules = ExitRules(...)`"
    return calls[0]


def _config_keys_read_by(expression: ast.AST) -> set[str]:
    """String keys read from a name called ``config``: ``config["k"]`` and ``config.get("k")``."""
    keys: set[str] = set()
    for node in ast.walk(expression):
        if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                and node.value.id == "config" and isinstance(node.slice, ast.Constant)):
            keys.add(node.slice.value)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get" and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "config" and node.args
                and isinstance(node.args[0], ast.Constant)):
            keys.add(node.args[0].value)
    return keys


def test_the_live_build_set_an_exit_field_the_replay_build_does_not_know():
    """A field the bot sets from a key, which no environment above moved, would drift unseen.

    Read from the source of ``app.build``: the fields it passes to ``ExitRules(...)`` and the
    config keys each one reads must be exactly the copy's table, field for field."""
    live = {kw.arg: _config_keys_read_by(kw.value) for kw in _live_exit_rules_call().keywords}
    mine = er.exit_rules_field_sources()
    assert live == mine, (
        f"only in the live build: {sorted(set(live) - set(mine))}; "
        f"only in the copy: {sorted(set(mine) - set(live))}; "
        f"different keys: {sorted(f for f in set(live) & set(mine) if live[f] != mine[f])}")


def test_a_config_sourced_exit_rules_field_was_left_to_load_config():
    """``ExitRules`` fields with a ``default_factory`` are the ones that read ``load_config()``.

    The copy must pass each of them itself. A third such field, added later and not passed,
    would put today's live config back into every replay."""
    factories = {f.name for f in dataclasses.fields(ExitRules)
                 if f.default_factory is not dataclasses.MISSING}
    assert factories >= {"expiry_close_before_end_min", "cycle_seconds"}
    assert factories <= set(er.exit_rules_field_sources()), \
        f"left to the dataclass default: {sorted(factories - set(er.exit_rules_field_sources()))}"


# =============================================== the replay must not call the live config loader
def test_a_bare_exit_rules_read_the_live_config_inside_a_replay(monkeypatch):
    """The mistake: ``ExitRules()`` in a replay silently reads today's live config.

    ``load_config`` is made to raise everywhere it could be reached. A bare ``ExitRules()`` then
    raises (the control, so the patch is proved to sit on the real call path); the copy, and
    both layers above it, do not."""
    config = _default_config()

    def boom(*args, **kwargs):
        raise AssertionError("load_config was called inside a replay")

    monkeypatch.setattr(config_module, "load_config", boom)
    monkeypatch.setattr(exits_module, "load_config", boom)
    with pytest.raises(AssertionError, match="load_config was called"):
        ExitRules()
    rules = er.exit_rules_from_config(config)
    assert rules.expiry_close_before_end_min == config["expiry_close_before_end_min"]
    assert rules.cycle_seconds == float(config["cycle_seconds"])
    er.exit_rules_at(CLEAR_DAY, config, schedule=[])
    er.exit_rules_for_position(rules, er.LotFields(strategy=MACD_RSI, ask=1.0), config)


def test_a_frozen_config_was_replaced_by_the_live_one_for_two_exit_fields(monkeypatch):
    """The two fields a bare ``ExitRules()`` fills from the live config take the FROZEN value.

    The live loader is made to answer something else; the rules still carry the frozen config's
    numbers, so a replay of a rule is a replay of that rule's own config."""
    other = {**_default_config(), "expiry_close_before_end_min": 5.0, "cycle_seconds": 7}
    monkeypatch.setattr(exits_module, "load_config", lambda *a, **k: other)
    frozen = {**_default_config(), "expiry_close_before_end_min": 40.0, "cycle_seconds": 90}
    rules = er.exit_rules_from_config(frozen)
    assert (rules.expiry_close_before_end_min, rules.cycle_seconds) == (40.0, 90.0)
    assert ExitRules().expiry_close_before_end_min == 5.0, "the control: a bare one reads it"


# ============================================================ a missing or unreadable key
@pytest.mark.parametrize("key", sorted(er.EXIT_RULES_CONFIG_KEYS))
def test_a_missing_exit_key_was_filled_with_a_default(key):
    """A key absent from the mapping is an error naming the key, never a silent default."""
    config = _default_config()
    del config[key]
    with pytest.raises(er.ExitConfigError, match=key):
        er.exit_rules_from_config(config)


def test_every_missing_exit_key_is_named_in_one_refusal():
    config = _default_config()
    del config["stop_fraction"], config["giveback_fraction"]
    with pytest.raises(er.ExitConfigError) as caught:
        er.exit_rules_from_config(config)
    assert "stop_fraction" in str(caught.value) and "giveback_fraction" in str(caught.value)


@pytest.mark.parametrize("key, bad", [
    ("quick_profit_enabled", "false"),          # bool("false") is True
    ("giveback_enabled", 1),
    ("stop_fraction", True),                    # float(True) is 1.0
    ("stop_fraction", float("nan")),
    ("quick_profit_dollars", "12"),
    ("max_hold_hours", None),
    ("exit_first_concession_ticks", 2.5),       # int(2.5) is 2
    ("exit_retry_max_in_cycle", "1"),
    ("exit_trend_mode", "Act"),                 # the config loader lower-cases; a raw one is a typo
    ("exit_trend_mode", 1),
])
def test_an_unreadable_exit_value_was_coerced_instead_of_refused(key, bad):
    """The live build calls ``bool()``, ``float()`` and ``int()`` on values the config loader
    already made safe. A frozen config has no such guarantee, so the copy refuses what those
    calls would turn into a different meaning."""
    config = {**_default_config(), key: bad}
    with pytest.raises(er.ExitConfigError, match=key):
        er.exit_rules_from_config(config)


def test_a_whole_number_written_as_a_float_is_accepted():
    config = {**_default_config(), "exit_first_concession_ticks": 3.0, "cycle_seconds": 60.0}
    rules = er.exit_rules_from_config(config)
    assert rules.first_concession_ticks == 3 and isinstance(rules.first_concession_ticks, int)


def test_the_fields_the_bot_leaves_at_their_dataclass_defaults_are_listed():
    """Every field the live build does not set keeps ``ExitRules``'s own default, in the copy too
    (the module docstring names them). A change to one of those defaults moves both together."""
    set_from_config = set(er.exit_rules_field_sources())
    rest = {f.name for f in dataclasses.fields(ExitRules)} - set_from_config
    assert rest == set(er.FIELDS_LEFT_AT_DATACLASS_DEFAULT)
    mine = er.exit_rules_from_config(_default_config())
    bare_defaults = {name: getattr(ExitRules(expiry_close_before_end_min=0.0, cycle_seconds=0.0),
                                   name) for name in rest}
    assert {name: getattr(mine, name) for name in rest} == bare_defaults


# ==================================================================== layer 2: the release flatten
def test_the_release_flatten_lead_ignored_the_injected_schedule():
    """Two days before an injected earnings release the flatten starts ``pre_release_extra``
    minutes earlier; on a clear day the rules are the plain build."""
    config = _default_config()
    release = SimpleNamespace(kind="earnings", when=dt.datetime(2026, 12, 9, 16, 5, tzinfo=ET))
    base = er.exit_rules_from_config(config)
    near = er.exit_rules_at(dt.datetime(2026, 12, 7, 11, 0, tzinfo=ET), config,
                            schedule=[release])
    assert near.close_before_end_min == (base.close_before_end_min
                                         + base.pre_release_extra_flatten_min)
    assert dataclasses.replace(near, close_before_end_min=base.close_before_end_min) == base
    far = er.exit_rules_at(dt.datetime(2026, 12, 1, 11, 0, tzinfo=ET), config, schedule=[release])
    assert far == base


def test_a_naive_clock_was_read_as_utc_by_the_release_flatten():
    with pytest.raises(ValueError, match="timezone-aware"):
        er.exit_rules_at(dt.datetime(2026, 11, 18, 11, 0), _default_config(), schedule=[])


@pytest.mark.parametrize("day", [
    dt.datetime(2026, 9, 30, 11, 0, tzinfo=ET),     # two days before the 2 Oct deliveries
    dt.datetime(2026, 10, 1, 11, 0, tzinfo=ET),     # one day before
    dt.datetime(2026, 10, 2, 11, 0, tzinfo=ET),     # the day itself, released before the open
    dt.datetime(2026, 10, 19, 11, 0, tzinfo=ET),    # two days before the 21 Oct earnings
    dt.datetime(2026, 10, 21, 11, 0, tzinfo=ET),    # the day itself, released after the close
    dt.datetime(2026, 10, 22, 11, 0, tzinfo=ET),    # the day after
    CLEAR_DAY,
])
def test_the_replay_release_flatten_drifted_from_the_engines(quiet_build, day):
    """Layer 2 against ``Engine._rules_at`` on the same clock and the bot's own schedule."""
    app = quiet_build({})
    assert er.exit_rules_at(day, app.config) == app.engine._rules_at(day)
    assert er.exit_rules_at(day, app.config, schedule=list(TSLA_SCHEDULE)) \
        == app.engine._rules_at(day)


# ==================================================================== layer 3: the lot's target
def _macd_lot(occ: str, at: dt.datetime) -> Position:
    return Position(occ_symbol=occ, quantity=1, avg_cost=1.0, opened_at=at,
                    lots=(Lot(quantity=1, price=1.0, filled_at=at, venue="sim"),))


def _engine_rules(app, pos, quote):
    return app.engine._rules_for_position(pos, now=CLEAR_DAY, quote=quote)


def test_the_replay_lot_target_drifted_from_the_engines(quiet_build):
    """Layer 3 against ``Engine._rules_for_position`` for the five cases the engine knows:
    the strategy's lot on a two-sided book, on a one-sided book, on no quote, another strategy's
    lot, and (below) a prod profile or a switched-off strategy."""
    app = quiet_build({})
    config = app.config
    at = CLEAR_DAY - dt.timedelta(minutes=5)
    mine_occ, other_occ = "TSLA261120C00402000", "TSLA261120P00398000"
    macd, other = _macd_lot(mine_occ, at), _macd_lot(other_occ, at)
    app.macd_rsi.log.note_entry(CLEAR_DAY.date(), signal_key="k|call", occ=mine_occ,
                                filled_at=at, side="call", qty=1)
    base = er.exit_rules_at(CLEAR_DAY, config)
    cases = [
        (macd, MACD_RSI, SimpleNamespace(ask=1.5)),
        (macd, MACD_RSI, SimpleNamespace(ask=0.0)),
        (macd, MACD_RSI, SimpleNamespace(ask=float("nan"))),
        (macd, MACD_RSI, SimpleNamespace(ask=None)),
        (macd, MACD_RSI, None),
        (other, "opening_drive", SimpleNamespace(ask=1.5)),
        (other, None, SimpleNamespace(ask=1.5)),
    ]
    for pos, strategy, quote in cases:
        ask = None if quote is None else quote.ask
        mine = er.exit_rules_for_position(base, er.LotFields(strategy=strategy, ask=ask), config)
        live = _engine_rules(app, pos, quote)
        assert mine == live, (strategy, ask, mine, live)
    two_sided = er.exit_rules_for_position(
        base, er.LotFields(strategy=MACD_RSI, ask=1.5), config)
    assert two_sided.quick_profit_enabled is True
    assert two_sided.quick_profit_dollars == config["macd_rsi_take_profit_dollars"]
    unnamed = er.exit_rules_for_position(
        base, er.LotFields(strategy="opening_drive", ask=1.5), config)
    assert unnamed is base, "another strategy's lot must keep the very same rules"


def test_the_replay_lot_target_ignored_a_non_default_target_dollars(quiet_build):
    """The target comes from ``macd_rsi_take_profit_dollars`` of the config given, 25 here."""
    app = quiet_build(ENV_C)
    assert app.config["macd_rsi_take_profit_dollars"] == 25.0
    at = CLEAR_DAY - dt.timedelta(minutes=5)
    occ = "TSLA261120C00402000"
    app.macd_rsi.log.note_entry(CLEAR_DAY.date(), signal_key="k|call", occ=occ, filled_at=at,
                                side="call", qty=1)
    base = er.exit_rules_at(CLEAR_DAY, app.config)
    mine = er.exit_rules_for_position(base, er.LotFields(strategy=MACD_RSI, ask=1.5), app.config)
    assert mine.quick_profit_dollars == 25.0
    assert mine == _engine_rules(app, _macd_lot(occ, at), SimpleNamespace(ask=1.5))


def test_a_switched_off_strategy_still_got_its_own_take_profit(quiet_build):
    """With ``macd_rsi_enabled`` false the bot wires no hook, so no lot has a target of its own."""
    app = quiet_build(ENV_B)
    assert app.engine.macd_rsi_take_profit is None
    at = CLEAR_DAY - dt.timedelta(minutes=5)
    base = er.exit_rules_at(CLEAR_DAY, app.config)
    lot = er.LotFields(strategy=MACD_RSI, ask=1.5)
    assert er.exit_rules_for_position(base, lot, app.config) is base
    assert base == _engine_rules(app, _macd_lot("TSLA261120C00402000", at), SimpleNamespace(ask=1.5))


def test_a_prod_profile_took_the_paper_only_take_profit(quiet_build):
    """The target is paper only (CLAUDE.md section 4). On a prod profile the rules stay as built."""
    app = quiet_build({})
    at = CLEAR_DAY - dt.timedelta(minutes=5)
    occ = "TSLA261120C00402000"
    app.macd_rsi.log.note_entry(CLEAR_DAY.date(), signal_key="k|call", occ=occ, filled_at=at,
                                side="call", qty=1)
    app.engine.config = {**app.engine.config, "profile": PROD}
    base = er.exit_rules_at(CLEAR_DAY, app.config)
    lot = er.LotFields(strategy=MACD_RSI, ask=1.5)
    assert er.exit_rules_for_position(base, lot, {**app.config, "profile": PROD}) is base
    assert _engine_rules(app, _macd_lot(occ, at), SimpleNamespace(ask=1.5)) \
        == app.engine._rules_at(CLEAR_DAY)


@pytest.mark.parametrize("key", ["profile", "macd_rsi_enabled", "macd_rsi_take_profit_dollars"])
def test_a_missing_lot_target_key_was_filled_with_a_default(key):
    config = _default_config()
    del config[key]
    base = er.exit_rules_from_config(_default_config())
    with pytest.raises(er.ExitConfigError, match=key):
        er.exit_rules_for_position(base, er.LotFields(strategy=MACD_RSI, ask=1.0), config)


@pytest.mark.parametrize("dollars", [100.0, 35.0, 5.0])
def test_a_hand_built_take_profit_was_read_differently_from_the_engine(quiet_build, dollars):
    """Layer 3 reads ``macd_rsi_take_profit_dollars`` through ``profile_from_config``, as the
    app's own hook does. The paper config pins the key to 30, so a config built by hand is the
    only way to see the reader's own rule: a dial outside 20 to 40 is the shipped 30.0, never
    the number given (100 and 5 here); a dial inside the range is used as it is (35)."""
    app = quiet_build({})
    at = CLEAR_DAY - dt.timedelta(minutes=5)
    occ = "TSLA261120C00402000"
    app.macd_rsi.log.note_entry(CLEAR_DAY.date(), signal_key="k|call", occ=occ, filled_at=at,
                                side="call", qty=1)
    hand_built = {**app.config, "macd_rsi_take_profit_dollars": dollars}
    _exit_hook, take_profit_hook = app_module._macd_rsi_hooks(
        hand_built, app.bar_stage, app.macd_rsi)
    engine_target = take_profit_hook(_macd_lot(occ, at))
    expected = dollars if 20.0 <= dollars <= 40.0 else DEFAULTS["macd_rsi_take_profit_dollars"]
    assert engine_target == expected, "the engine's reader changed; this test must follow it"
    base = er.exit_rules_at(CLEAR_DAY, hand_built)
    mine = er.exit_rules_for_position(base, er.LotFields(strategy=MACD_RSI, ask=1.5), hand_built)
    assert mine.quick_profit_enabled is True
    assert mine.quick_profit_dollars == engine_target


class _RecordingConfig(dict):
    """A config that records every key anyone looks up, by subscript, ``get`` or ``in``."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.seen: set[str] = set()

    def __getitem__(self, key):
        self.seen.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.seen.add(key)
        return super().get(key, default)

    def __contains__(self, key):
        self.seen.add(key)
        return super().__contains__(key)


def test_a_key_the_exit_layers_read_was_missing_from_the_declared_keys():
    """The declared key lists are what a rule freezer will copy into a frozen config. A key a
    layer reads that is not on them would be missing from that config (a refusal at replay time,
    or worse a silent default in a reader that has one). Each layer is run on a config that
    records its reads; the keys it read must be exactly the ones it declares, and the layers
    together exactly the union."""
    base = _default_config()
    layer1 = _RecordingConfig(base)
    rules = er.exit_rules_from_config(layer1)
    assert layer1.seen == set(er.EXIT_RULES_CONFIG_KEYS)

    layer2 = _RecordingConfig(base)
    er.exit_rules_at(CLEAR_DAY, layer2, schedule=[])
    assert layer2.seen == set(er.EXIT_RULES_CONFIG_KEYS), "the release flatten reads the build's keys"

    layer3 = _RecordingConfig(base)
    er.exit_rules_for_position(rules, er.LotFields(strategy=MACD_RSI, ask=1.0), layer3)
    assert layer3.seen == set(er.EXIT_RULES_LAYER3_CONFIG_KEYS)

    assert set(er.EXIT_RULES_ALL_CONFIG_KEYS) \
        == layer1.seen | layer2.seen | layer3.seen
    assert set(er.EXIT_RULES_ALL_CONFIG_KEYS) <= set(base), "a declared key the config lacks"


def test_an_ask_that_is_not_a_number_was_read_as_a_two_sided_book():
    """``ask`` is unknown when it is missing; it is never read as a price (profit_target_rules)."""
    config = _default_config()
    base = er.exit_rules_from_config(config)
    for ask in (None, 0.0, -1.0, math.nan):
        got = er.exit_rules_for_position(base, er.LotFields(strategy=MACD_RSI, ask=ask), config)
        assert got.quick_profit_enabled is False, ask


# ========================================================================= isolation
FORBIDDEN_PREFIXES = ("tbot.engine", "tbot.app", "tbot.capital", "tbot.storage.config_sync",
                      "tbot.web", "tbot.paper_trading.web", "tbot.llm")
"""Module prefixes the exit rules copy must never load (T1.0's list, plus the model layer)."""
ALLOWED_BROKER_MODULES = ("tbot.broker", "tbot.broker.base", "tbot.broker.fees")
"""The only broker modules it may load: the package, the order types and the fee schedule."""


def _modules_the_copy_must_not_load(extra_import: str = "") -> list[str]:
    """Run the three layers in a fresh interpreter and list every forbidden module it loaded.

    ``extra_import`` is a line of code run first, so a test can plant an import and prove the
    check sees it. Run from this checkout's own source."""
    code = (
        "import sys, datetime as dt\n"
        "import tbot\n"
        f"{extra_import}\n"
        "from tbot.config import load_config\n"
        "from tbot.market_calendar import ET\n"
        "from tbot.shadow_learning.rules import exit_rules as er\n"
        "c = dict(load_config({}))\n"
        "r = er.exit_rules_at(dt.datetime(2026, 11, 18, 11, 0, tzinfo=ET), c)\n"
        "er.exit_rules_for_position(r, er.LotFields(strategy='macd_rsi', ask=1.0), c)\n"
        f"forbidden = {FORBIDDEN_PREFIXES!r}\n"
        f"allowed_broker = {ALLOWED_BROKER_MODULES!r}\n"
        "bad = sorted(m for m in sys.modules\n"
        "             if any(m == f or m.startswith(f + '.') for f in forbidden)\n"
        "             or (m.startswith('tbot.broker.') and m not in allowed_broker))\n"
        "print(tbot.__file__)\n"
        "print(bad)\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(SRC_TBOT.parent), *filter(None, [env.get("PYTHONPATH")])])
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env=env, timeout=180, check=False)
    assert done.returncode == 0, done.stderr
    where, bad = done.stdout.strip().splitlines()[-2:]
    assert pathlib.Path(where).resolve() == (SRC_TBOT / "__init__.py").resolve()
    return ast.literal_eval(bad)


def test_importing_the_exit_rules_copy_loaded_the_order_path():
    """A fresh interpreter: the copy, and all three layers run, load no engine, app, capital
    module, settings writer, web module or model layer, and no broker module other than the
    order types and the fee schedule (T1.0's list)."""
    assert _modules_the_copy_must_not_load() == []


@pytest.mark.parametrize("planted, expected", [
    ("import tbot.broker.webull", "tbot.broker.webull"),        # the venue adapter
    ("import tbot.broker.simulator", "tbot.broker.simulator"),
    # D12 (25 Nov 2026): ("import tbot.llm.client", ...) was the model layer's case; the package is gone,
    # so a planted import of it cannot load (``tests/test_the_model_layer_is_gone.py`` pins that it is gone).
])
def test_an_isolation_check_missed_a_broker_or_model_import(planted, expected):   # the model case was removed (D12)
    """The check above is only worth its name if a planted import fails it. A broker module
    other than ``base`` and ``fees``, or anything under ``tbot.llm``, is seen by name."""
    assert expected in _modules_the_copy_must_not_load(planted)


def test_the_allowed_broker_modules_are_not_flagged():
    """The two broker modules the order types and the fee schedule live in stay allowed."""
    assert _modules_the_copy_must_not_load("import tbot.broker.base, tbot.broker.fees") == []


def test_the_exit_rules_copy_names_no_default_where_the_live_build_reads_a_key():
    """The copy never falls back on ``DEFAULTS`` for an exit key (only for the symbol, which the
    take-profit does not depend on): a default there is the silent fill-in this file forbids."""
    source = pathlib.Path(er.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    uses = [n for n in ast.walk(tree) if isinstance(n, ast.Subscript)
            and isinstance(n.value, ast.Name) and n.value.id == "DEFAULTS"]
    keys = {n.slice.value for n in uses if isinstance(n.slice, ast.Constant)}
    assert keys <= {"symbol"}, keys
    assert DEFAULTS["symbol"]
