"""CADENCE-GUARD: the guard's three thresholds are bounded keys, and a typo cannot silence it.

**The mistake this prevents.** A limit that a settings row of ``0``, ``1e9`` or ``true``
can move to "never fires" is not a limit. The thresholds are read from the measured
record (healthy gaps since 21 Sep: p99.9 63.6 s, maximum 72 s, none over 90 s), so the
ranges are the ones that keep the guard meaningful: the warn line cannot go under 1.5
periods (an ordinary slow cycle would raise it and an operator would learn to ignore
it), and none can go so high the guard speaks after the session is gone. Outside a
range a row is refused and logged, never clamped; the environment loader and the
guard's own reader both fall back to the measured default.
"""
import pytest

from tbot.config import DEFAULTS, ENV_RANGES, load_config
from tbot.ops.cadence import (
    ACT_FACTOR_DEFAULT,
    ASLEEP_S_DEFAULT,
    LATE_FACTOR_DEFAULT,
    thresholds,
)
from tbot.storage.config_table import BOUNDS, validate_overlay

KEYS = ("cadence_late_factor", "cadence_act_factor", "cadence_asleep_s")


def test_the_three_thresholds_are_bounded_keys_with_the_measured_defaults():
    assert DEFAULTS["cadence_late_factor"] == LATE_FACTOR_DEFAULT == 1.5
    assert DEFAULTS["cadence_act_factor"] == ACT_FACTOR_DEFAULT == 2.0
    assert DEFAULTS["cadence_asleep_s"] == ASLEEP_S_DEFAULT == 180.0
    for key in KEYS:
        assert key in BOUNDS, f"{key} has no settings bound: a row could switch the guard off"
        assert key in ENV_RANGES, f"{key} has no environment range"
        lo, hi = BOUNDS[key]
        assert lo <= DEFAULTS[key] <= hi
    # the floor is above the worst healthy gap on record (72 s on a 60 s cadence)
    assert BOUNDS["cadence_late_factor"][0] * 60.0 > 72.0


@pytest.mark.parametrize("key,bad", [
    ("cadence_late_factor", 0), ("cadence_late_factor", 0.5), ("cadence_late_factor", 1.2),
    ("cadence_late_factor", 1e9), ("cadence_act_factor", 0), ("cadence_act_factor", 99),
    ("cadence_asleep_s", 0), ("cadence_asleep_s", 30), ("cadence_asleep_s", 86_400),
])
def test_a_settings_row_outside_the_range_is_refused_not_clamped(key, bad):
    accepted, complaints = validate_overlay({key: float(bad)}, dict(DEFAULTS))
    assert key not in accepted, f"{key}={bad} was accepted"
    assert any(key in c and "refused rather than clamped" in c for c in complaints), complaints


@pytest.mark.parametrize("key,good", [
    ("cadence_late_factor", 1.5), ("cadence_late_factor", 3.0), ("cadence_act_factor", 2.0),
    ("cadence_asleep_s", 120.0), ("cadence_asleep_s", 300.0), ("cadence_asleep_s", 3600.0),
])
def test_a_settings_row_inside_the_range_is_taken(key, good):
    accepted, complaints = validate_overlay({key: good}, dict(DEFAULTS))
    assert accepted.get(key) == good, complaints


def test_a_row_of_the_wrong_type_is_refused():
    accepted, complaints = validate_overlay({"cadence_late_factor": "fast"}, dict(DEFAULTS))
    assert "cadence_late_factor" not in accepted and complaints


def test_an_environment_value_outside_the_range_is_ignored_and_the_default_kept():
    cfg = load_config(env={"TBOT_CADENCE_LATE_FACTOR": "0.1",
                           "TBOT_CADENCE_ASLEEP_S": "99999"})
    assert cfg["cadence_late_factor"] == DEFAULTS["cadence_late_factor"]
    assert cfg["cadence_asleep_s"] == DEFAULTS["cadence_asleep_s"]
    ok = load_config(env={"TBOT_CADENCE_LATE_FACTOR": "2.0"})
    assert ok["cadence_late_factor"] == 2.0


@pytest.mark.parametrize("bad", [True, False, None, "1.5", float("nan"), float("inf"), -3, 0])
def test_the_guards_own_reader_falls_back_to_the_measured_default(bad):
    th = thresholds({"cycle_seconds": 60, "cadence_late_factor": bad,
                     "cadence_act_factor": bad, "cadence_asleep_s": bad})
    assert (th.late_after_s, th.act_after_s, th.asleep_after_s) == (90.0, 120.0, 180.0)


def test_the_classes_can_never_overlap_or_invert_whatever_the_settings_say():
    for late, act, asleep, period in [(5.0, 1.5, 120.0, 60), (1.5, 1.5, 120.0, 60),
                                      (1.5, 2.0, 180.0, 300), (10.0, 1.5, 120.0, 30),
                                      (1.5, 10.0, 3600.0, 3600)]:
        th = thresholds({"cycle_seconds": period, "cadence_late_factor": late,
                         "cadence_act_factor": act, "cadence_asleep_s": asleep})
        assert th.late_after_s <= th.act_after_s < th.asleep_after_s, th
        assert th.asleep_after_s >= th.act_after_s + period


def test_a_slow_cadence_scales_the_lines_with_it():
    th = thresholds({"cycle_seconds": 300})
    assert (th.late_after_s, th.act_after_s) == (450.0, 600.0)
    assert th.asleep_after_s >= 900.0, "a 180 s asleep line inside a 300 s cadence would fire every cycle"
    assert thresholds(None).period_s == 60.0 and thresholds({"cycle_seconds": "x"}).period_s == 60.0
