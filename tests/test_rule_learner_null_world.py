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
from tests._learner_support import World, sessions_from

FIRST = dt.date(2026, 9, 14)
SEEDS = int(os.environ.get("LEARNER_NULL_SEEDS", "300"))
"""300 runs by default (the reviewer's own count). A shorter run scales the allowance."""


def null_world_makes_a_finding(root: Path, seed: int, *, per_day: int = 5, rho: float = 0.6
                               ) -> tuple[bool, bool]:
    """One run on a world where lots of a session share a price shock (``rho`` of the variance) and
    the iv and expiry readings are session-level too, as in the reviewer's simulation. Returns
    ``(a candidate passed the fit, a finding was registered)``."""
    rng = random.Random(seed)
    world = World(root)
    try:
        rule = world.register()
        days = sessions_from(FIRST, 300 // per_day)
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
        out = world.run()
        runs = world.state()["runs"]
        return bool(runs and runs[-1]["candidates"]), out.status == "finding"
    finally:
        world.close()


def test_a_world_of_pure_noise_with_a_shared_session_shock_made_false_findings(tmp_path):
    """5 lots a session, rho 0.6: at most 3 false findings in 300 runs (it was 27 with the lot-level
    permutation test). The allowance scales when fewer runs are asked for."""
    findings = fit_passes = 0
    for seed in range(SEEDS):
        passed, found = null_world_makes_a_finding(tmp_path / f"w{seed}", seed)
        fit_passes += passed
        findings += found
    allowed = math.ceil(3 * SEEDS / 300)
    assert findings <= allowed, (
        f"{findings} false findings in {SEEDS} runs of a world with no edge "
        f"({fit_passes} passed the fit), more than {allowed}")


def test_ten_lots_a_session_made_more_false_findings_than_five(tmp_path):
    """The worst case for a lot-level test (55 of 300 at 10 lots a session). A shorter run here:
    the clustered test makes none or nearly none."""
    runs = max(40, SEEDS // 5)
    found = sum(null_world_makes_a_finding(tmp_path / f"t{seed}", 1000 + seed, per_day=10)[1]
                for seed in range(runs))
    assert found <= math.ceil(3 * runs / 300) + 1, found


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
