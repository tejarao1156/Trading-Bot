"""The seed rules in ``rules/seed/`` (LEARNING-LOOP T1.2, plan T3.7).

Each is a file the schema can express, with its stated reason. They are NOT registered by
anyone yet: this test validates every one and registers them all into an empty store to
prove the nine controls, two candidates and thirteen observed rules fit together (no
duplicate hash, no cap exceeded). ``long_term@stop25`` and ``long_term@dte21`` were added on 21 Nov 2026
(L3-2) and ``long_term@floor_ride`` (L3-3, vocabulary 2): the shadow arms of plan rows 41, 64 and 65.
``long_term@stop20`` and ``long_term@one_lot`` were added on 24 Nov 2026 (brief B-REG), and every ``long_term`` seed that
copied the old control now says the stop of 10% (the settings row of Thu 26 Nov 2026, from his answer "10%" of 20:40:38 ET; it was 15%
from 24 Nov 03:05:51 ET): a control is the strategy as the freeze runs it, and an arm must differ from it in one field. The
value in the tests below is read from ``tbot.config.OPERATOR_SET_ROWS`` (``LIVE_STOP``), never typed. ``long_term@flat1540`` was deleted on 18 Nov 2026 (it equals the
base once the same-day rule is the live rule) and ``long_term@overnight``, the rule paper ran
before, was added as an observed rule. The nine controls are the three strategy copies and the
``signal_desk@base`` control's six streams (the desk's three bar-only signals, each as itself and
as its ``_inverted`` mirror: the format names one signal per base, so one file a stream; G12).
``signal_desk@trendhold`` is three observed files for the same reason (L8a, T3.7). Not seeded: the
operator's own rule (set when he writes it) and candidates 5-7 (S3 fills them). The kill rules, the
S4-directly note and the left-out list are in ``tests/test_rule_seed_notes.py``.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from tbot.config import OPERATOR_SET_ROWS
from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import schema as sc
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    live_seed_rows,
    real_dead_families,
    write_trials,
)

SAME_DAY = {"long_term_same_day_only": True}
"""The paper default. The loop's own tests freeze the rollback row (``tests/_rule_loop_support``); the live
seeds are held against this one."""

SEED_DIR = pathlib.Path(__file__).resolve().parents[1] / "rules" / "seed"
SEEDS = sorted(SEED_DIR.glob("*.json"))
DEAD = real_dead_families()
LIVE_STOP = OPERATOR_SET_ROWS["long_term_stop_fraction"][0]
"""The stop the bot runs (the operator list, the one truth source): 0.10 since 26 Nov 2026 (LONG-TERM-STOP-10); 0.15 before."""


def test_the_seed_folder_holds_the_twenty_four_files_the_schema_can_express():
    assert [p.stem for p in SEEDS] == sorted([
        "opening_drive@adx20",
        "long_term@base", "opening_drive@base", "macd_rsi@base", "long_term@overnight",
        "long_term@target20", "long_term@stop25", "long_term@dte21", "long_term@floor_ride",
        "long_term@stop20", "long_term@one_lot",
        "long_term@one_a_day", "long_term@trendhold", "opening_drive@trendhold",
        "macd_rsi@trendhold", "signal_desk_momentum@trendhold",
        "signal_desk_mean_reversion@trendhold", "signal_desk_macd_cross@trendhold",
        "signal_desk_momentum@base", "signal_desk_mean_reversion@base",
        "signal_desk_macd_cross@base", "signal_desk_momentum_inverted@base",
        "signal_desk_mean_reversion_inverted@base", "signal_desk_macd_cross_inverted@base"])


@pytest.mark.parametrize("path", SEEDS, ids=lambda p: p.stem)
def test_a_seed_rule_was_refused_by_the_validator(path, tmp_path):
    raw = intake.read_rule_file(path)
    assert isinstance(raw, dict), raw
    rule = sc.validate_rule(raw, frozen=frozen_for_tests(tmp_path, live_seed_rows()),
                            dead_families=DEAD)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    assert rule.rule_id == path.stem and rule.version == 1 and rule.data["parent"] is None
    assert rule.origin == "claude" and "frozen_config" not in raw


@pytest.mark.parametrize("path", SEEDS, ids=lambda p: p.stem)
def test_a_seed_rule_that_is_not_a_control_shipped_without_a_stated_reason(path):
    raw = json.loads(path.read_text())
    if raw["status_wanted"] == "control":
        assert raw["stated_reason"] is None
    else:
        assert raw["stated_reason"] and len(raw["stated_reason"]) > 40
    assert raw["hypothesis"] and not raw["hypothesis"].lower().startswith("todo")


def test_only_the_one_a_day_seed_names_a_paper_setting():
    named = {p.stem: json.loads(p.read_text())["paper_setting"] for p in SEEDS}
    assert named.pop("long_term@one_a_day") == {"key": "long_term_max_fires_per_day", "value": 1}
    assert all(v is None for v in named.values())


def test_the_seed_statuses_are_nine_controls_two_candidates_thirteen_observed():
    from collections import Counter
    counts = Counter(json.loads(p.read_text())["status_wanted"] for p in SEEDS)
    assert counts == {"control": 9, "candidate": 2, "observed": 13}


def test_every_seed_registers_into_an_empty_store(tmp_path):
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    frozen = frozen_for_tests(tmp_path, live_seed_rows())
    for path in SEEDS:
        done = intake.submit_file(path, root=root, frozen=frozen, dead_families=DEAD,
                                  trials_json=trials, now=NOW)
        assert isinstance(done, store.Registration), (path.stem, getattr(done, "reason", ""))
    status = store.status(root, trials_json=trials)
    assert (status.candidates, status.observed, status.controls) == (2, 13, 9)
    assert status.trial_count.loop_trials == 15, "nine controls are not trials"
    assert status.problems == () and status.orphans == ()
    assert len(store.registered_rules(root)) == 24


def test_the_trendhold_seeds_hold_while_the_trend_holds():
    for name in ("long_term", "opening_drive", "macd_rsi"):
        raw = json.loads((SEED_DIR / f"{name}@trendhold.json").read_text())
        assert raw["exit"]["on_target"] == "hold_while(trend5_with_position == true)"
        assert any(r["kind"] == "target" for r in raw["exit"]["rungs"])


def test_the_flat1540_seed_equalled_the_base_and_was_left_in_the_folder():
    """``long_term@flat1540`` described the live rule once paper sold every lot the same day
    (LONG-TERM-SAME-DAY, 18 Nov 2026): its blocks became the base's. A seed that equals the control
    is a duplicate hash the store refuses, so its file is deleted, not kept."""
    assert not (SEED_DIR / "long_term@flat1540.json").exists()
    assert "long_term@flat1540" not in [p.stem for p in SEEDS]


def test_the_base_is_flat_by_the_flatten_time_and_the_overnight_seed_is_not():
    """The base follows ``long_term_same_day_only`` (true on paper): flat, 370 minutes after the
    open. ``long_term@overnight`` is the rule paper ran before, an OBSERVED rule that carries a lot
    overnight, so the operator's overnight question stays testable, with the same entry,
    instrument and risk as the base."""
    base = json.loads((SEED_DIR / "long_term@base.json").read_text())
    overnight = json.loads((SEED_DIR / "long_term@overnight.json").read_text())
    assert base["exit"]["overnight"] is False and base["exit"]["max_hold_minutes"] == 370
    assert overnight["status_wanted"] == "observed" and overnight["paper_setting"] is None
    assert overnight["exit"]["overnight"] is True
    assert overnight["exit"]["max_hold_minutes"] == 45 * 1440
    for block in ("entry", "instrument", "risk"):
        assert overnight[block] == base[block], block
    assert {k: v for k, v in overnight["exit"].items() if k not in ("overnight", "max_hold_minutes")} \
        == {k: v for k, v in base["exit"].items() if k not in ("overnight", "max_hold_minutes")}


def test_a_long_term_seed_still_wrote_the_overnight_hold_as_the_strategy():
    """The one_a_day candidate carries a paper_setting, so the schema compares it with the base
    written from the freeze: its exit block must be the base's, which is now the same-day one."""
    base = json.loads((SEED_DIR / "long_term@base.json").read_text())
    one_a_day = json.loads((SEED_DIR / "long_term@one_a_day.json").read_text())
    assert one_a_day["exit"] == base["exit"]


def test_the_target20_seed_differs_from_the_base_in_the_target_only():
    """``long_term@target20`` (18 Nov 2026) is the live same-day rule with a +20% take-profit: an
    OBSERVED rule (a shadow test, plan section 6.8), no ``paper_setting``, not a control. Every
    block but ``exit.rungs`` equals ``long_term@base``'s."""
    base = json.loads((SEED_DIR / "long_term@base.json").read_text())
    raw = json.loads((SEED_DIR / "long_term@target20.json").read_text())
    assert raw["status_wanted"] == "observed" and raw["paper_setting"] is None
    assert raw["exit"]["rungs"] == [{"kind": "target", "fraction": 0.2}]
    for block in ("entry", "instrument", "risk"):
        assert raw[block] == base[block], block
    assert {k: v for k, v in raw["exit"].items() if k != "rungs"} == \
        {k: v for k, v in base["exit"].items() if k != "rungs"}
    assert "Kill rule (S5, gates.py)" in raw["stated_reason"]


def test_the_stop25_arm_differs_from_the_base_in_the_stop_only():
    """``long_term@stop25`` (21 Nov 2026, L3-2) is the live same-day rule with a -25% stop instead of
    -20%: an OBSERVED rule, no ``paper_setting``, not a control. Every block but
    ``exit.stop_fraction`` equals ``long_term@base``'s."""
    base = json.loads((SEED_DIR / "long_term@base.json").read_text())
    raw = json.loads((SEED_DIR / "long_term@stop25.json").read_text())
    assert raw["status_wanted"] == "observed" and raw["paper_setting"] is None
    assert raw["exit"]["stop_fraction"] == 0.25 and base["exit"]["stop_fraction"] == LIVE_STOP
    for block in ("entry", "instrument", "risk"):
        assert raw[block] == base[block], block
    assert {k: v for k, v in raw["exit"].items() if k != "stop_fraction"} == \
        {k: v for k, v in base["exit"].items() if k != "stop_fraction"}
    assert "exit_tuning_on_current_entries" in raw["stated_reason"], "the dead family is said"
    assert "Kill rule (S5, gates.py)" in raw["stated_reason"]


def test_the_dte21_arm_differs_from_the_base_in_dte_max_only():
    """``long_term@dte21`` (21 Nov 2026, L3-2) is a 14 to 21 day window, NOT 'target 21': vocabulary 1
    has no target-days field (plan row 64). Every block but ``instrument.dte_max`` equals the base's,
    and the reason says the arm is not the replay that gave -$456."""
    base = json.loads((SEED_DIR / "long_term@base.json").read_text())
    raw = json.loads((SEED_DIR / "long_term@dte21.json").read_text())
    assert raw["status_wanted"] == "observed" and raw["paper_setting"] is None
    assert raw["instrument"]["dte_min"] == 14 and raw["instrument"]["dte_max"] == 21
    for block in ("entry", "exit", "risk"):
        assert raw[block] == base[block], block
    assert {k: v for k, v in raw["instrument"].items() if k != "dte_max"} == \
        {k: v for k, v in base["instrument"].items() if k != "dte_max"}
    assert "not 'target 21'" in raw["stated_reason"]
    assert "cannot credit the stated benefit" in raw["stated_reason"]


@pytest.mark.parametrize("name", ["long_term@stop25", "long_term@dte21", "long_term@stop20", "long_term@one_lot"])
@pytest.mark.parametrize("rows", ["defaults", "live"])
def test_a_new_arm_seed_was_refused_by_validate(name, rows, tmp_path):
    """An arm differs from the base in one field and is not a control, so neither the shipped defaults
    nor the live shadow rows refuse it."""
    freeze = frozen_for_tests(tmp_path, SAME_DAY if rows == "defaults" else live_seed_rows())
    out = sc.validate_rule(intake.read_rule_file(SEED_DIR / f"{name}.json"), frozen=freeze,
                           dead_families=DEAD)
    assert isinstance(out, sc.Rule), getattr(out, "reason", "")
    assert out.status_wanted == "observed" and out.origin == "claude"


def test_the_stop25_arm_equalled_the_base_after_a_paper_stop_change(tmp_path):
    """If paper's ``long_term_stop_fraction`` becomes 0.25 the strategy IS the arm: the control seed is refused
    (it still says 0.15), and the arm's exit block equals the strategy's own. The arm must then be retired and
    rewritten, not registered: it would measure nothing the control does not."""
    from tbot.shadow_learning.rules import bases

    freeze = frozen_for_tests(tmp_path, {**live_seed_rows(), "long_term_stop_fraction": 0.25})
    arm = sc.validate_rule(intake.read_rule_file(SEED_DIR / "long_term@stop25.json"), frozen=freeze,
                           dead_families=DEAD)
    control = sc.validate_rule(intake.read_rule_file(SEED_DIR / "long_term@base.json"), frozen=freeze,
                               dead_families=DEAD)
    assert isinstance(arm, sc.Rule)
    assert isinstance(control, sc.Refusal) and "stop_fraction" in control.reason
    assert arm.data["exit"] == bases.base_blocks("long_term", freeze)["exit"]


def test_the_floor_ride_arm_differs_from_the_base_in_the_rung_only():
    """``long_term@floor_ride`` (L3-3) is the live same-day rule with the G1 floor and ride: vocabulary 2, a
    ``floor_ride`` rung beside the ``target`` rung. Every block but ``exit.rungs`` equals the base's."""
    base = json.loads((SEED_DIR / "long_term@base.json").read_text())
    raw = json.loads((SEED_DIR / "long_term@floor_ride.json").read_text())
    assert raw["vocabulary"] == 2 and raw["status_wanted"] == "observed" and raw["paper_setting"] is None
    assert raw["exit"]["rungs"] == [{"kind": "target", "fraction": "base"}, {"kind": "floor_ride", "profile": "g1"}]
    for block in ("entry", "instrument", "risk"):
        assert raw[block] == base[block], block
    assert {k: v for k, v in raw["exit"].items() if k != "rungs"} == \
        {k: v for k, v in base["exit"].items() if k != "rungs"}
    assert "post hoc" in raw["stated_reason"] and "Kill rule (S5, gates.py)" in raw["stated_reason"]


@pytest.mark.parametrize("rows", ["defaults", "live"])
def test_the_floor_ride_arm_was_refused_by_the_validator(rows, tmp_path):
    freeze = frozen_for_tests(tmp_path, SAME_DAY if rows == "defaults" else live_seed_rows())
    out = sc.validate_rule(intake.read_rule_file(SEED_DIR / "long_term@floor_ride.json"), frozen=freeze,
                           dead_families=DEAD)
    assert isinstance(out, sc.Rule), getattr(out, "reason", "")
    assert out.data["vocabulary"] == 2


def test_the_v1_seeds_all_kept_vocabulary_1():
    """Every seed names the oldest vocabulary that can say it: 2 for the one file that uses the ``floor_ride`` rung, 3 for the
    one that uses ``drive_adx5`` (22 Nov 2026), 1 for the rest."""
    newer = {"long_term@floor_ride": 2, "opening_drive@adx20": 3}
    for path in SEEDS:
        raw = json.loads(path.read_text())
        assert raw["vocabulary"] == newer.get(path.stem, 1), path.stem


def test_no_arm_was_given_a_paper_setting():
    for name in ("long_term@stop25", "long_term@dte21", "long_term@floor_ride", "opening_drive@adx20",
                 "long_term@stop20", "long_term@one_lot"):
        raw = json.loads((SEED_DIR / f"{name}.json").read_text())
        assert raw["paper_setting"] is None, name


# ---------------------------------------------------------------------------- 24 Nov 2026 (brief B-REG)
def test_the_stop20_arm_differs_from_the_base_in_the_stop_only():
    """``long_term@stop20`` (24 Nov 2026) is the live same-day rule with the old -20% stop instead of the live stop (-15% on 24 to 26
    Nov, the operator's trial; -10% from 27 Nov, his answer of 26 Nov 20:40:38 ET): an OBSERVED rule, no ``paper_setting``, not a control. Every block but
    ``exit.stop_fraction`` equals ``long_term@base``'s, and the dead family is named."""
    base = json.loads((SEED_DIR / "long_term@base.json").read_text())
    raw = json.loads((SEED_DIR / "long_term@stop20.json").read_text())
    assert raw["status_wanted"] == "observed" and raw["paper_setting"] is None and raw["vocabulary"] == 1
    assert raw["exit"]["stop_fraction"] == 0.20 and base["exit"]["stop_fraction"] == LIVE_STOP
    for block in ("entry", "instrument", "risk"):
        assert raw[block] == base[block], block
    assert {k: v for k, v in raw["exit"].items() if k != "stop_fraction"} == \
        {k: v for k, v in base["exit"].items() if k != "stop_fraction"}
    assert "exit_tuning_on_current_entries" in raw["stated_reason"], "the dead family is said"
    assert "Kill rule (S5, gates.py)" in raw["stated_reason"]


def test_the_one_lot_arm_differs_from_the_base_in_max_open_lots_only():
    """``long_term@one_lot`` (24 Nov 2026) holds at most ONE lot at a time; the control may hold five."""
    base = json.loads((SEED_DIR / "long_term@base.json").read_text())
    raw = json.loads((SEED_DIR / "long_term@one_lot.json").read_text())
    assert raw["status_wanted"] == "observed" and raw["paper_setting"] is None and raw["vocabulary"] == 1
    assert raw["risk"]["max_open_lots"] == 1 and base["risk"]["max_open_lots"] == 5
    for block in ("entry", "instrument", "exit"):
        assert raw[block] == base[block], block
    assert {k: v for k, v in raw["risk"].items() if k != "max_open_lots"} == \
        {k: v for k, v in base["risk"].items() if k != "max_open_lots"}
    assert "Kill rule (S5, gates.py)" in raw["stated_reason"]


def test_a_long_term_seed_kept_the_stop_of_the_old_control():
    """The mistake of 24 Nov 2026 03:05:51 ET: the stop row moved to 15% and nine files still said 20%. The control
    was refused by ``validate``, and ``@dte21`` and ``@floor_ride`` differed from the new control in two or three fields. It
    came back on 26 Nov 2026 (LONG-TERM-STOP-10): the row moved to 10% and eight files still said 15%. Every ``long_term`` seed
    says the live stop (0.10), except the two that test another stop (20% and 25%)."""
    for path in SEEDS:
        if not path.stem.startswith("long_term@"):
            continue
        raw = json.loads(path.read_text())
        want = {"long_term@stop20": 0.20, "long_term@stop25": 0.25}.get(path.stem, LIVE_STOP)
        assert raw["exit"]["stop_fraction"] == want, path.stem


def test_the_long_term_control_was_refused_under_the_live_stop_row(tmp_path):
    """The control is accepted under the live rows (stop 10%) and refused under the built-in 20% and under the 15% of 24 to 26 Nov,
    naming the field."""
    raw = intake.read_rule_file(SEED_DIR / "long_term@base.json")
    ok = sc.validate_rule(raw, frozen=frozen_for_tests(tmp_path, live_seed_rows()), dead_families=DEAD)
    assert isinstance(ok, sc.Rule), getattr(ok, "reason", "")
    (tmp_path / "old").mkdir()
    old = frozen_for_tests(tmp_path / "old", {**live_seed_rows(), "long_term_stop_fraction": 0.20})
    refused = sc.validate_rule(raw, frozen=old, dead_families=DEAD)
    assert isinstance(refused, sc.Refusal) and "stop_fraction" in refused.reason
    (tmp_path / "trial").mkdir()
    trial = frozen_for_tests(tmp_path / "trial", {**live_seed_rows(), "long_term_stop_fraction": 0.15})
    refused = sc.validate_rule(raw, frozen=trial, dead_families=DEAD)
    assert isinstance(refused, sc.Refusal) and "stop_fraction" in refused.reason, "a control still at the 15% trial was accepted"
    assert LIVE_STOP == 0.10 and raw["exit"]["stop_fraction"] == 0.1
