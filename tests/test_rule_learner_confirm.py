"""The confirmation and the first-look floor of the learner (LEARNING-LOOP T3.3, verifier notes 3-4).

The confirmation is the learner's one test on sessions the fit never saw, so its level and its
direction are pinned here: one-sided in the fit's direction, strictly under 5%. Each case builds a
confirm window whose clustered t is set exactly (a shift of one group moves the difference of means
and leaves the cluster-robust spread alone), so the p is the one asked for, not a lucky draw.
"""
from __future__ import annotations

import datetime as dt
import random

import pytest

from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.research import learner
from tests._learner_support import NOW, World, no_effect, sessions_from
from tests._rule_loop_support import real_dead_families

FIRST = dt.date(2026, 9, 14)
SESSIONS = 20
"""Confirm sessions: 20 clusters, so 19 degrees of freedom."""


def confirm_case(world: World, one_sided_p: float):
    """``(candidate, windows, lots)`` whose confirm window has a LOW side worse than the high side by
    an amount that gives a one-sided clustered p of exactly ``one_sided_p`` in the fit's direction.

    The fit effect is set to 1.9 times the confirm effect, so the confirm effect is more than half
    of it and the size check is not what decides. 20 sessions of 3 low and 3 high lots."""
    rule = world.register()
    rng = random.Random(5)
    days = sessions_from(FIRST, SESSIONS)
    rows = []
    for k, day in enumerate(days):
        opened = session_for(day).open + dt.timedelta(minutes=30)
        for j in range(6):
            rows.append((k * 6 + j, day, opened, rng.gauss(0.0, 60.0), 0.2 if j < 3 else 0.5))

    def lots(shift: float) -> list[learner.ClosedLot]:
        return [learner.ClosedLot(no, day, opened, opened + dt.timedelta(hours=1),
                                  pnl + (shift if delta <= 0.30 else 0.0), {"delta": delta},
                                  cluster=day.isoformat()) for no, day, opened, pnl, delta in rows]

    low, high = learner._groups(lots(0.0), "delta", 0.30)
    t0, _p, df = learner.clustered_p(low, high)
    assert df == SESSIONS - 1 and t0 != 0.0
    spread = (learner._mean(low) - learner._mean(high)) / t0
    target_t = -stats.student_t_quantile(1.0 - one_sided_p, df)       # low worse: a negative t
    shift = target_t * spread - (learner._mean(low) - learner._mean(high))
    confirm = lots(shift)
    low, high = learner._groups(confirm, "delta", 0.30)
    effect = learner._mean(low) - learner._mean(high)
    best = learner.Candidate(
        rule=rule, variable=learner.VARIABLES["delta"], threshold=0.30, effect_fit=1.9 * effect,
        t_fit=-9.0, p_fit=1e-7, p_adjusted=1e-5, cells={}, means_fit=(0.0, 0.0))
    windows = learner.Windows(fit=[], confirm=confirm, boundary=None, fit_sessions=0,
                              confirm_sessions=SESSIONS, purged=0, digest="x")
    return best, windows, confirm


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()


def confirm(world: World, p: float) -> dict:
    best, windows, lots = confirm_case(world, p)
    return learner._confirm(best, windows, lots, real_dead_families(), NOW, [])


def test_the_confirmation_levels_were_not_five_percent():
    assert learner.CONFIRM_ALPHA == 0.05 and learner.FIT_ALPHA == 0.05
    assert learner.CONFIRM_MIN_SHARE == 0.5


def test_a_confirm_effect_over_half_the_fits_at_a_p_of_a_tenth_was_confirmed(world):
    """Same sign, more than half the size, one-sided p about 0.10: not confirmed. The p is what
    refuses it."""
    got = confirm(world, 0.10)["confirmation"]
    assert got["same_sign"] is True and got["at_least_half_the_size"] is True
    assert got["p_one_sided"] == pytest.approx(0.10, abs=1e-6)
    assert got["passed"] is False


@pytest.mark.parametrize("p,passes", [(0.048, True), (0.0499, True), (0.0501, False),
                                      (0.06, False), (0.01, True)])
def test_the_confirmation_level_was_not_strictly_under_five_percent(world, p, passes):
    verdict = confirm(world, p)
    assert verdict["confirmation"]["passed"] is passes
    assert (verdict["version"] is not None) is passes


def test_a_two_sided_confirmation_passed_what_a_one_sided_one_fails(world):
    """A one-sided p of 0.048 is a two-sided 0.096. The confirmation asks one question in the fit's
    direction: it passes here, and a two-sided one would not."""
    best, windows, lots = confirm_case(world, 0.048)
    low, high = learner._groups(lots, "delta", 0.30)
    _t, two_sided, _df = learner.clustered_p(low, high)
    assert two_sided == pytest.approx(0.096, abs=1e-3) and two_sided > learner.CONFIRM_ALPHA
    verdict = learner._confirm(best, windows, lots, real_dead_families(), NOW, [])
    assert verdict["confirmation"]["passed"] is True
    assert verdict["confirmation"]["p_one_sided"] == pytest.approx(0.048, abs=1e-6)
    assert verdict["version"] is not None


def test_a_confirm_of_the_wrong_direction_was_confirmed_by_a_two_sided_p(world):
    """A big effect on the OTHER side must fail: the one-sided p in the fit's direction is near 1."""
    best, windows, lots = confirm_case(world, 0.048)
    best = learner.Candidate(**{**best.__dict__, "effect_fit": -best.effect_fit})
    verdict = learner._confirm(best, windows, lots, real_dead_families(), NOW, [])
    assert verdict["confirmation"]["same_sign"] is False
    assert verdict["confirmation"]["passed"] is False


# ---------------------------------------------------------------- the first look needs sessions
def test_the_first_look_floor_was_stated_as_150_lots_not_38_sessions():
    """The binding floor is 38 sessions (15 in each confirm cell of a 40% window), not 150 lots."""
    assert learner.MIN_SESSIONS_TO_TRY == 38
    doc = learner.__doc__
    for phrase in ("about 38 sessions", "about 190 lots at 5 a session and 380 at 10",
                   "at least about 38 weeks", "no first look for months",
                   "binding floor is the 15 clusters in each CONFIRM cell"):
        assert phrase in doc, phrase
    assert "below about 150" not in doc


def test_thirty_sessions_of_ten_lots_reached_a_look_that_needs_thirty_eight(tmp_path):
    """300 lots in 30 sessions are more than 120 lots and far under 38 sessions of evidence: the
    confirm window holds 12 sessions, under 15 a cell, so the run reads insufficient and says the
    sessions are what is short. 45 sessions of the same lots reach the statistic."""
    short = World(tmp_path / "short")
    long_ = World(tmp_path / "long")
    try:
        for world, sessions in ((short, 30), (long_, 45)):
            rule = world.register()
            days = sessions_from(FIRST, sessions)
            world.sessions(days)
            world.lots(rule, days, per_day=10, pnl=no_effect, seed=2)
        out = short.run(now=dt.datetime(2026, 12, 3, 18, 0, tzinfo=ET))
        assert out.status == "insufficient" and short.state()["runs"] == []
        assert any(f"{learner.CLUSTERS_PER_CELL} sessions" in line for line in out.reads)
        long_.run(now=dt.datetime(2026, 12, 3, 18, 0, tzinfo=ET))
        assert long_.state()["runs"], "45 sessions of 10 lots reach the statistic"
    finally:
        short.close()
        long_.close()


def test_a_short_rule_read_as_having_enough_lots_said_so(world):
    rule = world.register()
    days = sessions_from(FIRST, 12)
    world.sessions(days)
    world.lots(rule, days, per_day=2, pnl=no_effect)
    out = world.run()
    assert any("38 sessions" in line and "weeks, for held lots" in line for line in out.reads)
