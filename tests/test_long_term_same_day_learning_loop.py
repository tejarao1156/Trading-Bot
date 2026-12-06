"""LONG-TERM-SAME-DAY (18 Nov 2026): the learning loop follows the key.

The shadow loop measures rules against ``long_term@base``, a copy of the strategy as paper runs
it. Once paper sells every lot the day it is bought, a base that still says "overnight, 45 days"
makes every nightly comparison measure a rule the bot no longer runs. Each test is named after the
mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib

import pytest

from tbot.config import DEFAULTS
from tbot.market_calendar import ET
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.risk.exits import ExitReason
from tbot.shadow_learning.rules import bases, intake, interpret
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.storage.config_table import NEVER_SHARED
from tests._rule_loop_support import frozen_for_tests, real_dead_families, trial_rows

SAME_DAY = {"long_term_same_day_only": True, **trial_rows()}
"""The paper default and the stop trial of 24 Nov 2026 (``tbot.config.OPERATOR_SET_ROWS``): the control seed is the strategy as the freeze
runs it, stop included. The loop's own tests freeze the rollback row (``tests/_rule_loop_support``); the live seeds are held
against this one."""

KEY = "long_term_same_day_only"
SEED_DIR = pathlib.Path(__file__).resolve().parents[1] / "rules" / "seed"


def _config(same_day: bool) -> FrozenConfig:
    return FrozenConfig({**{k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED},
                         KEY: same_day})


def test_the_shadow_base_rule_said_overnight_while_paper_flattened():
    """``base_blocks("long_term", cfg)`` follows the key: same-day is flat, 370 minutes after the
    open (15:40), overnight false; the rollback is the old 45-day overnight hold. A freeze that
    never recorded the key cannot say, and an unreadable value cannot either: None is "unknown,
    never equal" (the module's own rule), not a guess in either direction."""
    same_day = bases.base_blocks("long_term", _config(True))["exit"]
    assert same_day["overnight"] is False and same_day["max_hold_minutes"] == 370
    assert same_day["max_hold_minutes"] == sc.FLATTEN_MINUTES == bases.SAME_DAY_HOLD_MINUTES
    overnight = bases.base_blocks("long_term", _config(False))["exit"]
    assert overnight["overnight"] is True and overnight["max_hold_minutes"] == 45 * 1440
    for key in ("stop_fraction", "rungs", "agree", "on_target"):
        assert same_day[key] == overnight[key], key
    older = FrozenConfig({k: v for k, v in DEFAULTS.items()
                          if k not in NEVER_SHARED and k != KEY})
    assert bases.base_blocks("long_term", older) is None
    assert bases.base_blocks("long_term", {**_config(True), KEY: "true"}) is None
    # the instrument and risk blocks do not move with the key
    assert (bases.base_blocks("long_term", _config(True))["instrument"]
            == bases.base_blocks("long_term", _config(False))["instrument"])


def test_the_base_control_followed_the_old_overnight_hold_after_the_switch_was_on(tmp_path):
    """The seed control ``long_term@base`` is accepted by the validator against the freeze paper
    runs under (same-day), and refused against a freeze with the rollback row: the control is the
    strategy as the freeze runs it, never a fixed text."""
    raw = json.loads((SEED_DIR / "long_term@base.json").read_text())
    ok = sc.validate_rule(raw, frozen=frozen_for_tests(tmp_path, SAME_DAY), dead_families=real_dead_families())
    assert isinstance(ok, sc.Rule), getattr(ok, "reason", "")
    (tmp_path / "rolled").mkdir()
    rolled = frozen_for_tests(tmp_path / "rolled", rows={KEY: False, **trial_rows()})
    refused = sc.validate_rule(raw, frozen=rolled, dead_families=real_dead_families())
    assert isinstance(refused, sc.Refusal), "the same-day control was accepted for an overnight freeze"
    assert "overnight" in " ".join(refused.reasons) or "max_hold" in " ".join(refused.reasons)


def test_a_rule_with_overnight_true_replayed_with_the_frozen_same_day_rule(tmp_path):
    """``long_term_profile_for`` takes ``same_day_only`` from ``not plan.exit.overnight``, never
    from the frozen config: ``long_term@overnight`` and ``long_term@trendhold`` still replay
    overnight whatever paper runs, and the same-day base replays the same-day rule."""
    frozen = frozen_for_tests(tmp_path, SAME_DAY)
    assert frozen[KEY] is True, "the freeze is the paper configuration, same-day"
    profiles = {}
    for name in ("long_term@base", "long_term@overnight", "long_term@trendhold",
                 "long_term@one_a_day"):
        raw = json.loads((SEED_DIR / f"{name}.json").read_text())
        rule = sc.validate_rule(raw, frozen=frozen, dead_families=real_dead_families())
        assert isinstance(rule, sc.Rule), (name, getattr(rule, "reason", ""))
        plan = interpret.plan_for(rule)
        assert isinstance(plan, interpret.Plan), (name, plan)
        profiles[name] = interpret.long_term_profile_for(plan)
    assert profiles["long_term@base"].same_day_only is True
    assert profiles["long_term@one_a_day"].same_day_only is True
    assert profiles["long_term@overnight"].same_day_only is False
    assert profiles["long_term@trendhold"].same_day_only is False
    # and the exit that results: a lot from yesterday is sold by one and carried by the other
    yesterday = dt.datetime(2026, 11, 17, 10, 0, tzinfo=ET)
    now = dt.datetime(2026, 11, 18, 9, 31, tzinfo=ET)
    verdicts = {name: lte.decide(
        now=now, entry_price=10.0, mark=10.0, sellable=10.0, opened_at=yesterday,
        expiry=dt.date(2026, 12, 18), config=frozen, next_event_date=None, printed_bid=10.0,
        quote_age_s=5.0, profile=prof).reason for name, prof in profiles.items()}
    # The same-day base replays with a 370-minute ceiling (``max_hold_minutes``), so a lot a night
    # old is sold by whichever of the two rungs reads first: the sale is the same, the label is not
    # the point. The overnight rules carry it.
    sold = {lte.LongTermExitReason.SESSION_END, lte.LongTermExitReason.MAX_HOLD}
    assert verdicts["long_term@base"] in sold
    assert verdicts["long_term@one_a_day"] in sold
    assert verdicts["long_term@overnight"] is ExitReason.HOLD
    assert verdicts["long_term@trendhold"] is ExitReason.HOLD


@pytest.mark.parametrize("name", ["long_term@base", "long_term@one_a_day", "long_term@overnight",
                                  "long_term@target20"])
def test_a_seed_rule_that_follows_the_key_was_refused_by_the_validator(name, tmp_path):
    raw = intake.read_rule_file(SEED_DIR / f"{name}.json")
    rule = sc.validate_rule(raw, frozen=frozen_for_tests(tmp_path, SAME_DAY), dead_families=real_dead_families())
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")


def test_the_overnight_seed_was_a_control_or_carried_a_paper_setting():
    """``long_term@overnight`` is an OBSERVED rule: not a control (it is not the live rule), no
    ``paper_setting`` (paper does not become it by a switch), a stated reason with the kill rule."""
    raw = json.loads((SEED_DIR / "long_term@overnight.json").read_text())
    assert raw["status_wanted"] == "observed" and raw["paper_setting"] is None
    assert raw["exit"]["overnight"] is True and "Kill rule (S5, gates.py)" in raw["stated_reason"]
    assert raw["origin"] == "claude" and raw["operator_words"] is None
