"""Design §7 V9: "two runs byte-identical; OLD-vs-OLD self-diff empty" --
**both**, not either.

The self-diff (`compare.build_divergence_table`) only compares level, the
priced-candidate set, allowed flags and orders (§6.3) -- it was built for
the OLD-vs-NEW diff, not for catching every way a harness could be
non-deterministic. Two runs of the very same segment could agree on all
four of those fields while still disagreeing on how many times the
monotonic budget's sleep-on-decision-path guard fired, or how many network
attempts were recorded -- a real harness bug (a shared mutable default, an
unseeded `random`, a race in the fake clock) that the self-diff was never
built to see. `check_v9_determinism` must fail on that case; a version
that checks only the self-diff and skips the byte comparison would
wrongly call it deterministic.
"""

from __future__ import annotations

import datetime as dt

from research.controlled_replay import validate as v
from research.controlled_replay.report import RTHCycleRecord

UTC = dt.UTC
AT1 = dt.datetime(2026, 9, 21, 9, 30, tzinfo=UTC)
TOLERANCES_PATH = "research/controlled_replay/tolerances.json"


def _cycle(*, network_attempts: int, sleeps: int) -> RTHCycleRecord:
    return RTHCycleRecord(
        at=AT1, segment_sha="deadbee", level="L4", acting_level="L4", market_open=True,
        news_items=0, clusters=0, chain_contracts=0, candidates=0,
        network_attempts=network_attempts, sleeps=sleeps,
    )


def test_the_harness_is_not_deterministic():
    tolerances = v.load_tolerances(TOLERANCES_PATH)

    # Identical on every field `build_divergence_table` compares (level,
    # candidates, allowed flags, orders -- all empty/equal here), but one
    # run recorded a sleep on the decision path the other did not: a real
    # non-determinism the self-diff alone cannot see.
    run_a = [_cycle(network_attempts=0, sleeps=0)]
    run_b = [_cycle(network_attempts=0, sleeps=1)]

    result = v.check_v9_determinism(run_a, run_b, tolerances=tolerances)

    assert result.measured["self_diff_count"] == 0  # the self-diff alone misses it
    assert result.measured["byte_identical"] is False  # the byte comparison catches it
    assert not result.passed


def test_two_genuinely_identical_runs_pass_v9():
    """The check must not become "always fails" either."""
    tolerances = v.load_tolerances(TOLERANCES_PATH)
    run_a = [_cycle(network_attempts=0, sleeps=0)]
    run_b = [_cycle(network_attempts=0, sleeps=0)]

    result = v.check_v9_determinism(run_a, run_b, tolerances=tolerances)

    assert result.passed
    assert result.measured["byte_identical"] is True
    assert result.measured["self_diff_count"] == 0
