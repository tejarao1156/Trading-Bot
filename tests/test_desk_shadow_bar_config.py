"""DESK-SHADOW-BAR (item 19, 18 Nov 2026): the configuration side of the three new keys.

``signal_desk_shadow_bar_enabled`` (ON on paper; a record-only feature), ``signal_desk_shadow_act_threshold``
(0.08, range 0.05 to 0.33) and ``shadow_signal_desk_max_rows_per_day`` (400). Paper only, and
enforced: a prod profile, or any real-money venue's credentials, runs the switch OFF through every
door (``SIGNAL_DESK_SHADOW_BAR_PINNED``), and ``desk_shadow_bar`` reads no bar there either.

Each test is named after the mistake it prevents, in the pattern of
``tests/test_rule_loop_config.py``.
"""
from __future__ import annotations

import ast
import os
import pathlib

import pytest

import tbot.config as config_module
from tbot.config import (
    DEFAULTS,
    ENV_OVERRIDES,
    PROD_PINNED,
    SIGNAL_DESK_SHADOW_BAR_PINNED,
    SIGNAL_DESK_SHADOW_BAR_ROLLBACK,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.learning import shadow as shadow_loop
from tbot.learning import tier_promotion
from tbot.storage.config_table import BOUNDS, validate_overlay

ENABLED = "signal_desk_shadow_bar_enabled"
BAR = "signal_desk_shadow_act_threshold"
CEILING = "shadow_signal_desk_max_rows_per_day"
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
PROD = {"TBOT_PROFILE": "prod"}
REAL_MONEY_ENVS = (
    dict(PROD),
    {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
    {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"},
    {"TBOT_PROFILE": "production"},
)


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_three_keys_ship_with_the_documented_values():
    assert DEFAULTS[ENABLED] is True
    assert DEFAULTS[BAR] == 0.08 and type(DEFAULTS[BAR]) is float
    assert DEFAULTS[CEILING] == 400 and type(DEFAULTS[CEILING]) is int
    assert shadow_loop.DESK_SHADOW_ENABLED_KEY == ENABLED
    assert shadow_loop.DESK_SHADOW_BAR_KEY == BAR
    assert shadow_loop.DESK_SHADOW_DAILY_CEILING_KEY == CEILING
    paper = load_config(env={})
    assert paper[ENABLED] is True and paper[BAR] == 0.08 and paper[CEILING] == 400


def test_the_pin_and_the_rollback_have_the_documented_shape():
    assert SIGNAL_DESK_SHADOW_BAR_PINNED == {ENABLED: False}
    assert SIGNAL_DESK_SHADOW_BAR_ROLLBACK == {ENABLED: False}
    assert set(SIGNAL_DESK_SHADOW_BAR_PINNED).isdisjoint(PROD_PINNED)
    for name in ("SIGNAL_DESK_SHADOW_BAR_PINNED", "SIGNAL_DESK_SHADOW_BAR_ROLLBACK"):
        assert name in config_module.__all__, name


def test_the_bar_has_a_range_at_both_doors():
    """0.05 to 0.33: the same range from a settings row and from a TBOT_* line, so a row of 0.0
    (or one at or above the shared 0.33) is refused, not stored."""
    assert BOUNDS[BAR] == (0.05, 0.33)
    assert ENV_OVERRIDES["TBOT_SIGNAL_DESK_SHADOW_ACT_THRESHOLD"] == BAR
    for bad in (0.0, 0.04, 0.34, 1.0, -0.1, float("nan")):
        accepted, complaints = validate_overlay({BAR: bad}, dict(DEFAULTS))
        assert accepted == {} and complaints, bad
    accepted, complaints = validate_overlay({BAR: 0.10, CEILING: 50}, dict(DEFAULTS))
    assert accepted == {BAR: 0.10, CEILING: 50}, complaints
    cfg = load_config(env={"TBOT_SIGNAL_DESK_SHADOW_ACT_THRESHOLD": "0.1"})
    assert cfg[BAR] == 0.1
    assert load_config(env={"TBOT_SIGNAL_DESK_SHADOW_ACT_THRESHOLD": "0.9"})[BAR] == 0.08


def test_the_switch_is_type_checked_against_the_defaults():
    for odd in (1, 0, "false", None):
        accepted, complaints = validate_overlay({ENABLED: odd}, dict(DEFAULTS))
        assert accepted == {} and complaints, odd
    accepted, _ = validate_overlay({ENABLED: False}, dict(DEFAULTS))
    assert accepted == {ENABLED: False}


def test_the_keys_were_added_to_the_tunable_keys():
    """Not tunable: `config_sync --set` bumps a strategy's parameter version for a tunable key,
    and that would reset signal_desk's learning window for a record-only dial."""
    flat = {k for keys in tier_promotion.TUNABLE_KEYS.values() for k in keys}
    assert not ({ENABLED, BAR, CEILING} & flat)


@pytest.mark.parametrize("asked", [True, False])
def test_a_prod_profile_read_the_desk_shadow_bar(asked):
    """A prod profile -- ``TBOT_PROFILE=prod``, a mistyped profile, or any real-money venue's
    credentials, which force it -- runs the switch OFF through every door, and
    `desk_shadow_bar` reads no bar from it, whatever a row or a line says."""
    for env in REAL_MONEY_ENVS:
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[ENABLED] is False, env
        line = {**env, "TBOT_SIGNAL_DESK_SHADOW_BAR_ENABLED": str(asked).lower()}
        got = load_config(env=line)
        assert got[ENABLED] is False, line
        assert shadow_loop.desk_shadow_bar(got, 0.33) is None
    paper = load_config(env={})
    for odd in (True, 1, 0, "true", "false", 1.0, None):
        enforced = enforce_profile({**paper, ENABLED: odd}, dict(PROD))
        assert enforced[ENABLED] is False, odd
        assert shadow_loop.desk_shadow_bar(enforced, 0.33) is None, odd


def test_a_settings_row_put_the_switch_back_on_for_prod():
    """`enforce_profile` runs after the table: a row of True does not survive it."""
    prod = load_config(env=PROD)
    assert enforce_profile({**prod, ENABLED: True}, dict(PROD))[ENABLED] is False
    # And the recorder's own second lock: a config that says paper-off-pin but profile prod.
    assert shadow_loop.desk_shadow_bar({**load_config(env={}), "profile": "prod"}, 0.33) is None


def test_desk_shadow_bar_reads_a_bar_on_paper_only_when_it_is_under_the_shared_bar():
    paper = load_config(env={})
    assert shadow_loop.desk_shadow_bar(paper, 0.33) == 0.08
    assert shadow_loop.desk_shadow_bar(paper, 0.08) is None, "a bar equal to the shared bar"
    assert shadow_loop.desk_shadow_bar(paper, 0.05) is None, "a bar above the shared bar"
    assert shadow_loop.desk_shadow_bar({**paper, ENABLED: False}, 0.33) is None
    for odd in (None, "0.08", True, float("nan"), float("inf"), 0.0, -0.1):
        assert shadow_loop.desk_shadow_bar({**paper, BAR: odd}, 0.33) is None, odd
    for shared in (float("nan"), None, "0.33"):
        assert shadow_loop.desk_shadow_bar(paper, shared) is None, shared
    assert shadow_loop.desk_shadow_bar({k: v for k, v in paper.items() if k != "profile"},
                                       0.33) is None, "cannot prove paper: off"


@pytest.mark.parametrize("odd", [1, 1.0, "true", "True", "1", "yes", [True]])
def test_a_one_or_the_word_true_read_the_recorder_switch_as_on(odd):
    """Mutant M18 of item 19's verifier (18 Nov 2026) survived: `_is_paper_and_on` read the switch
    by truth, so a `1` or the string `"true"` on a PAPER profile turned the recorder on. The switch
    must be the real boolean `True`. (The prod side is pinned in
    `test_a_prod_profile_read_the_desk_shadow_bar`; this is the paper side, where nothing pins the
    value and the reader is the only lock.)"""
    paper = load_config(env={})
    assert paper["profile"] == "paper" and paper[ENABLED] is True, "the control: paper default is on"
    assert shadow_loop.desk_shadow_bar({**paper, ENABLED: odd}, 0.33) is None, repr(odd)
    assert shadow_loop._is_paper_and_on({**paper, ENABLED: odd}) is False, repr(odd)
    assert shadow_loop._is_paper_and_on(paper) is True


def test_paper_can_turn_the_switch_off_by_line_and_by_row():
    assert load_config(env={"TBOT_SIGNAL_DESK_SHADOW_BAR_ENABLED": "false"})[ENABLED] is False
    paper = load_config(env={})
    assert enforce_profile({**paper, ENABLED: False}, {})[ENABLED] is False


def test_the_rollback_row_survives_a_bare_config_sync_apply():
    """The rollback is a row of False to KEEP, not clear: the key is NEW, so no old default can
    have seeded a stale False, and deleting the row would re-seed True under the rollback."""
    assert ENABLED in standing_rollback_rows(dict(DEFAULTS), {ENABLED: False})
    assert ENABLED not in standing_rollback_rows(dict(DEFAULTS), {ENABLED: True})
    assert ENABLED not in standing_rollback_rows(dict(DEFAULTS), {ENABLED: 0})


def _literal_strings(path: pathlib.Path) -> set[str]:
    return {n.value for n in ast.walk(ast.parse(path.read_text()))
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def test_the_shadow_bar_moved_the_desk_fingerprint():
    """The bar key is read in `app.py` and `learning/shadow.py`, never in `signal_desk.py` or the
    scoring modules: a key literal inside them would join the strategy fingerprints
    (`promotion.PATH_KEYS`) and move the evidence window of news, chart and structure too."""
    keys = {ENABLED, BAR, CEILING}
    for rel in ("shadow_learning/compute/signal_desk.py", "compute/conviction.py",
                "compute/decision.py", "compute/decision_levels.py"):
        path = SRC / rel
        if path.exists():
            assert not (keys & _literal_strings(path)), rel
    app_tree = ast.parse((SRC / "app.py").read_text())
    levels = next(n for n in app_tree.body
                  if isinstance(n, ast.FunctionDef) and n.name == "decision_levels")
    assert not (keys & {n.value for n in ast.walk(levels)
                        if isinstance(n, ast.Constant) and isinstance(n.value, str)}), (
        "decision_levels reads a shadow key: the chart cap and the shared bar would move")


def test_the_key_is_read_only_where_it_is_meant_to_be():
    """The key names appear as literals only in config, the settings bounds, the recorder, the
    boot report, the Switches page text and (since the wave-4 join) the offline daily review's
    why-no-trade line: not in the news path, the drive, macd_rsi or long_term."""
    allowed = {"config.py", "storage/config_table.py", "learning/shadow.py", "app.py",
               "learning/desk_shadow_bar_boot.py", "web/api.py",
               # The offline daily review (not loaded by the bot; checked by the DR-LEARN verifier) prints the desk's
               # shadow bar in the day file's why-no-trade line. Added deliberately at the wave-4 join (join fix E,
               # 23 Nov 2026).
               "research/rule_review_record.py"}
    found = set()
    for path in SRC.rglob("*.py"):
        text = path.read_text()
        if any(key in text for key in (ENABLED, BAR, CEILING)):
            found.add(str(path.relative_to(SRC)))
    assert found <= allowed, sorted(found - allowed)
