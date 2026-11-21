"""RULES-3 (gap hunt, 20 Nov 2026), named after the mistake: the nightly learning loop replayed R9
(the quote-freshness rule) at the settings row's 1,200 s, while the live bot refuses a chain older
than 300 s. ``app.build`` clamps ``max_chain_staleness_s`` to ``WEBULL_ENTRY_MAX_AGE_S`` after the
overlay (design D3) and derives ``exit_arms_enabled`` from ``exit_arms_shadow_enabled``; the frozen
chain copied neither, so a virtual ``long_term`` entry could use a quote 300 to 1,200 s old that the
live bot refuses. All 8 registered rule files carried 1,200.

The numbers come from the producing code: ``tbot.app.WEBULL_ENTRY_MAX_AGE_S``, ``DEFAULTS`` and the
real rule R9.
"""
from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest
from _rule_replay_support import make_frozen, make_rule

from tbot import app as app_module
from tbot.config import DEFAULTS
from tbot.risk.rules import r9_quote_freshness
from tbot.shadow_learning.rules import frozen as fz
from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules.research import replay
from tests.test_long_term_capital_envelope import _candidate
from tests.test_risk_rules import ctx

LIVE = app_module.WEBULL_ENTRY_MAX_AGE_S


def test_the_clamp_this_package_restates_is_the_one_the_bot_applies():
    assert fz.LIVE_ENTRY_MAX_AGE_S == LIVE


def test_app_build_still_applies_the_two_changes_the_frozen_chain_copies():
    """If ``app.build`` stops applying them (or changes how), this copy is wrong."""
    source = Path(app_module.__file__).read_text(encoding="utf-8")
    assert re.search(
        r'config\["max_chain_staleness_s"\]\s*=\s*min\(\s*_staleness_before_clamp,\s*'
        r'WEBULL_ENTRY_MAX_AGE_S\)', source), "app.build's staleness clamp moved"
    assert ('config["exit_arms_enabled"] = bool(config["exit_arms_shadow_enabled"])'
            in source), "app.build's exit_arms_enabled derivation moved"


def test_the_shipped_default_is_above_the_clamp():
    """The premise: the code default is 1,200, so an unclamped freeze runs R9 at 1,200."""
    assert DEFAULTS["max_chain_staleness_s"] > LIVE


def test_the_loop_replayed_r9_at_1200_seconds_for_a_new_freeze():
    merged = fz.resolve_config({}, {"max_chain_staleness_s": 1200}).merged
    assert merged["max_chain_staleness_s"] == LIVE
    resolved = fz.resolve_config({}, {})
    assert resolved.merged["max_chain_staleness_s"] == LIVE
    assert resolved.key_sources["max_chain_staleness_s"] == "staleness clamp (design D3)"


def test_a_row_below_the_clamp_is_left_alone():
    merged = fz.resolve_config({}, {"max_chain_staleness_s": 120}).merged
    assert merged["max_chain_staleness_s"] == 120, "the clamp only ever lowers"


@pytest.mark.parametrize("shadow", [True, False])
def test_exit_arms_enabled_followed_the_default_not_the_shadow_switch(shadow):
    merged = fz.resolve_config({}, {"exit_arms_shadow_enabled": shadow,
                                    "exit_arms_enabled": not shadow}).merged
    assert merged["exit_arms_enabled"] is shadow


def test_the_clamp_keeps_the_type_the_freeze_checks():
    """DEFAULTS holds an int; the stored value stays an int so ``FrozenConfig`` still accepts it."""
    values = {k: v for k, v in fz.resolve_config({}, {}).merged.items()
              if k not in fz.NEVER_SHARED}
    frozen = fz.FrozenConfig(values)
    assert frozen["max_chain_staleness_s"] == LIVE
    assert type(frozen["max_chain_staleness_s"]) is type(DEFAULTS["max_chain_staleness_s"])


def test_apply_boot_derivations_is_idempotent_and_changes_nothing_else():
    once = fz.apply_boot_derivations(DEFAULTS)
    assert fz.apply_boot_derivations(once) == once
    changed = {k for k in once if once[k] != DEFAULTS.get(k)}
    assert changed <= {"max_chain_staleness_s", "exit_arms_enabled"}


def test_a_nonnumber_staleness_is_not_made_into_a_number():
    assert fz.apply_boot_derivations({"max_chain_staleness_s": "x"})["max_chain_staleness_s"] == "x"
    nan = float("nan")
    assert fz.apply_boot_derivations({"max_chain_staleness_s": nan})[
        "max_chain_staleness_s"] != 1  # min() leaves a NaN alone, as app.build's does


# ----------------------------------------------------- the replay of a rule frozen BEFORE the fix
def test_a_rule_frozen_at_1200_was_replayed_at_1200():
    """The 8 registered rule files carry 1,200: the replay must still read the live 300."""
    old_freeze = make_frozen(max_chain_staleness_s=1200)
    assert old_freeze["max_chain_staleness_s"] == 1200
    plan = interpret.plan_for(make_rule("long_term@base", frozen=old_freeze))
    cfg = replay._replay_config(plan)
    assert cfg.rule_config()["max_chain_staleness_s"] == LIVE


def test_r9_refused_a_600_second_old_quote_in_the_replay_as_live():
    """End to end through the real rule: a quote 600 s old passes at 1,200 and is refused at 300."""
    plan = interpret.plan_for(make_rule("long_term@base",
                                        frozen=make_frozen(max_chain_staleness_s=1200)))
    config = replay._replay_config(plan).rule_config()
    intent = dataclasses.replace(_candidate("TSLA260925C00440000", 440.0),
                                 quote_age_s=600.0, underlying_age_s=600.0)
    verdict = r9_quote_freshness(intent, ctx(config=config))
    assert not verdict.passed, "a 600 s old quote was accepted by the replay's R9"
    assert verdict.rule == "R9"
    assert r9_quote_freshness(intent, ctx(config={**config, "max_chain_staleness_s": 1200})).passed
