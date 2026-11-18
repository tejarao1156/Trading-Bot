"""The learner on a world with no edge at all (LEARNING-LOOP T3.3, review fix F1, 18 Nov 2026).

The mistake: the first version tested lots as if they were independent. Lots opened in one session
share a price path, so a lot-level test saw dozens of independent observations where there were a
few sessions, and a world of pure noise made a false finding in 27 of 300 runs at 5 lots a session
and 55 of 300 at 10 (the reviewer's simulation, ``l8a_review/real_null.py``). The unit of evidence is
now the session (``learner.clustered_p``). These tests drive the real analyser, end to end, on a
fabricated loop database whose P&L is pure noise with a shared session shock.
"""
from __future__ import annotations

import datetime as dt
import math
import os
import random
from pathlib import Path

from tbot.shadow_learning.rules.research import learner
from tests._learner_support import TIER, World, sessions_from

FIRST = dt.date(2026, 9, 14)
SEEDS = int(os.environ.get("LEARNER_NULL_SEEDS", "300"))
"""300 runs by default (the reviewer's own count). A shorter run scales the allowance."""


DESIGN_BOUND = 0.05 * 0.05
"""The most a look may falsely find by design: a Holm-adjusted fit at 5% over every split tried, then
a one-sided confirmation at 5% on sessions the fit never saw."""


def build_null_world(root: Path, seed: int, *, per_day: int = 5, rho: float = 0.6,
                     lots: int = 300) -> tuple[World, object]:
    """A loop database of ``lots`` closed lots, ``per_day`` a session, whose P&L is pure noise with a
    shock shared by the lots of a session (``rho`` of the variance), and whose iv and expiry
    readings are session-level too, as in the reviewer's simulation."""
    rng = random.Random(seed)
    world = World(root)
    rule = world.register()
    days = sessions_from(FIRST, lots // per_day)
    world.sessions(days)
    shock = {d: rng.gauss(0, 1) for d in days}
    iv_day = {d: rng.uniform(0.3, 1.3) for d in days}
    dte_day = {d: rng.randint(14, 60) for d in days}
    for d in days:
        world.lots(
            rule, [d], per_day=per_day, seed=rng.randint(0, 10 ** 9),
            pnl=lambda _i, _delta, day, r: 60 * (rho ** 0.5 * shock[day]
                                                 + (1 - rho) ** 0.5 * r.gauss(0, 1)),
            iv=lambda r, d=d: iv_day[d] + r.gauss(0, 0.01), dte=lambda _i, _r, d=d: dte_day[d])
    return world, rule


def null_world_makes_a_finding(root: Path, seed: int, *, per_day: int = 5, rho: float = 0.6,
                               lots: int = 300) -> tuple[bool, bool, bool]:
    """One run. Returns ``(the statistic was reached, a candidate passed the fit, a finding was
    made)``. A run that reads ``insufficient`` never reaches the statistic: counting it as "no false
    finding" is how a test of the statistic comes to test nothing."""
    world, _rule = build_null_world(root, seed, per_day=per_day, rho=rho, lots=lots)
    try:
        out = world.run()
        runs = world.state()["runs"]
        return bool(runs), bool(runs and runs[-1]["candidates"]), out.status == "finding"
    finally:
        world.close()


def tally(tmp_path: Path, seeds: range, **kw) -> tuple[int, int, int]:
    reached = fit_passes = findings = 0
    for seed in seeds:
        r, f, g = null_world_makes_a_finding(tmp_path / f"w{kw.get('per_day', 5)}_{seed}", seed,
                                             **kw)
        reached += r
        fit_passes += f
        findings += g
    return reached, fit_passes, findings


def test_a_world_of_pure_noise_with_a_shared_session_shock_made_false_findings(tmp_path):
    """5 lots a session, rho 0.6: at most 3 false findings in 300 runs (it was 27 with the lot-level
    permutation test). The allowance scales when fewer runs are asked for. Most runs must reach the
    statistic: a run that reads insufficient is not a run of the test."""
    reached, fit_passes, findings = tally(tmp_path, range(SEEDS))
    allowed = math.ceil(3 * SEEDS / 300)
    assert reached >= 0.8 * SEEDS, f"only {reached} of {SEEDS} runs reached the statistic"
    assert findings <= allowed, (
        f"{findings} false findings in {SEEDS} runs of a world with no edge "
        f"({fit_passes} passed the fit), more than {allowed}")


def test_ten_lots_a_session_made_more_false_findings_than_the_design_allows(tmp_path):
    """10 lots a session, 600 lots (60 sessions): the worst case for a lot-level test (55 of 300 at
    300 lots). At 300 lots and 10 a session there are 30 sessions and every run is insufficient, which
    tests nothing; at 600 the statistic is reached. The rate must stay at or under the design bound
    (a Holm-adjusted 5% fit and a one-sided 5% confirm)."""
    runs = 100
    reached, _fit, findings = tally(tmp_path, range(2000, 2000 + runs), per_day=10, lots=600)
    assert reached >= 0.8 * runs, f"only {reached} of {runs} runs reached the statistic"
    assert findings <= math.ceil(DESIGN_BOUND * runs), findings


def test_a_world_where_whole_session_splits_are_testable_made_false_findings(tmp_path):
    """100 sessions of 5 lots: the confirm window (40 sessions) can hold two cells of 15 whole
    sessions, so a split on the session-level iv or expiry is testable. This is the world where a
    lot-level statistic (the first version's mistake) falsely finds most often; the clustered test
    must stay at the design bound."""
    world, _rule = build_null_world(tmp_path / "probe", 777, lots=500)
    try:
        lots, _ = learner.closed_lots(world.conn, "long_term@one_a_day", 1, TIER,
                                      as_of=learner.as_of_cutoff(world.conn))
        names = {v.name for v, _t in learner.testable_splits(
            learner.split_windows(lots), learner.allowed_variables())}
    finally:
        world.close()
    assert names & {"iv", "dte"}, f"no whole-session split is testable here: {sorted(names)}"
    runs = 60
    reached, _fit, findings = tally(tmp_path, range(3000, 3000 + runs), lots=500)
    assert reached >= 0.9 * runs, f"only {reached} of {runs} runs reached the statistic"
    assert findings <= math.ceil(DESIGN_BOUND * runs), findings


def test_a_noise_split_of_whole_sessions_was_rejected_far_above_its_nominal_rate():
    """The statistic alone, fast: 30 sessions of 5 lots with a shared shock (rho 0.6) and a split
    that means nothing but puts whole sessions on one side (a session-level reading such as iv or
    days to expiry). At a nominal two-sided 5% a test that counts lots as independent rejects far
    more often (about a quarter of the time); the clustered one rejects about 5%."""
    rng = random.Random(4)
    rejected = rejected_by_lots = done = 0
    for _ in range(1500):
        low: learner.Group = []
        high: learner.Group = []
        for session in range(30):
            shock = rng.gauss(0, 1)
            side = low if rng.random() < 0.5 else high
            for _lot in range(5):
                side.append((60 * (0.6 ** 0.5 * shock + 0.4 ** 0.5 * rng.gauss(0, 1)),
                             str(session)))
        if min(len(low), len(high)) < 30 or len({c for _y, c in (*low, *high)}) < 30:
            continue
        done += 1
        _t, p, _df = learner.clustered_p(low, high)
        rejected += p < 0.05
        rejected_by_lots += _lot_level_p(low, high) < 0.05
    assert done > 1000
    assert rejected / done < 0.09, rejected / done
    assert rejected_by_lots / done > 0.12, "the stand-in lot-level test is not the one it replaces"


def _lot_level_p(low: learner.Group, high: learner.Group) -> float:
    """A plain Welch test on lots (the mistake), for the comparison above."""
    from tbot.shadow_learning.rules import stats
    a, b = [y for y, _c in low], [y for y, _c in high]
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    va = sum((y - ma) ** 2 for y in a) / (len(a) - 1)
    vb = sum((y - mb) ** 2 for y in b) / (len(b) - 1)
    t = (ma - mb) / math.sqrt(va / len(a) + vb / len(b))
    return min(1.0, 2.0 * stats.student_t_sf(abs(t), len(a) + len(b) - 2))
