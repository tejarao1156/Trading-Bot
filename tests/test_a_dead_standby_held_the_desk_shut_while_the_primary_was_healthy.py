"""Design DESIGN-webull-primary-chain.md §2 / §9-D1 (the capability ladder group).

MEASURED live (F1, read-only ``GET /api/health`` and ``/api/blockers``):
``cboe_delayed`` sat DEAD and critical for ``staleness_s`` 135,949
(36,802s of market time), ``consecutive_failures`` 0 -- it answers 200 with
frozen content. The ladder held L2_DEFENSIVE, whose ``may_open`` is False, for
the whole stretch, and nothing in the registry could say "this is a STANDBY
for the chain, not the only way to get one". A dead standby therefore read
exactly like a dead only-source, and the desk stayed shut even on a cycle
where an equally good primary would have answered every request.

``SourceHealth.group`` and the registry rules it feeds -- ``critical_dead``
and ``group_impaired`` -- exist to say that two sources can be one
requirement. The operator's decision (§9-D1) is that ``cboe_delayed`` and
``webull_chain`` share ``group="option_chain"`` and the rule is symmetric:
whichever one is down, a live peer in the same group covers it.
"""
from __future__ import annotations

import datetime as dt

from tbot.ops.health import CapabilityLadder, Level, SourceRegistry, Status

T0 = dt.datetime(2026, 9, 24, 14, 0, tzinfo=dt.UTC)


def _put(h, status: Status) -> None:
    if status is Status.HEALTHY:
        h.record_success(T0, content_ts=T0)
    elif status is Status.DEGRADED:
        h.record_success(T0, content_ts=T0)
        h.record_failure(T0, "one bad poll")
    elif status is Status.DEAD:
        for _ in range(3):
            h.record_failure(T0, "dead")
    # Status.UNKNOWN: nothing recorded.


def _grouped_registry(cboe_status: Status, webull_status: Status) -> SourceRegistry:
    reg = SourceRegistry()
    cboe = reg.register("cboe_delayed", critical=True, expected_gap_s=900,
                        group="option_chain")
    webull = reg.register("webull_chain", critical=True, expected_gap_s=900,
                          group="option_chain")
    _put(cboe, cboe_status)
    _put(webull, webull_status)
    return reg


def test_a_dead_standby_did_not_hold_the_desk_shut_while_the_primary_was_healthy():
    """The mistake, reproduced: F1's exact shape with `webull_chain` grouped in."""
    reg = _grouped_registry(Status.DEAD, Status.HEALTHY)
    assert reg.statuses(T0)["cboe_delayed"] is Status.DEAD

    assert "cboe_delayed" not in reg.critical_dead(T0), (
        "a dead standby with a healthy peer must not read as the GROUP being "
        "dead -- this is what held the desk shut for 36,802s of market time")

    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L4_FULL, (
        f"a dead standby held the desk at {level} while its healthy peer "
        f"answered every cycle: {reason!r}")


def test_a_degraded_standby_also_does_not_hold_the_desk_shut():
    """DEGRADED, not only DEAD: the group rule for `critical_dead` is about
    dead specifically, but a degraded standby with a healthy peer must not
    even reach L3 -- `group_impaired` is the rule that covers this rung."""
    reg = _grouped_registry(Status.DEGRADED, Status.HEALTHY)
    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L4_FULL, (
        f"a degraded standby with a healthy peer still capped the ladder: "
        f"{level} ({reason!r})")


def test_the_group_rule_is_symmetric_a_dead_primary_is_covered_too():
    """The design states the rule symmetrically: whichever member answers,
    the other's death does not shut the desk. Webull down, Cboe healthy."""
    reg = _grouped_registry(Status.HEALTHY, Status.DEAD)
    assert "webull_chain" not in reg.critical_dead(T0)
    level, _reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L4_FULL


def test_the_group_still_shuts_the_desk_when_every_member_is_dead():
    """Requirement zero, the other direction: the rule NARROWS the dead case;
    it must not remove the ladder's protection when the whole capability --
    every member of the group -- is actually gone."""
    reg = _grouped_registry(Status.DEAD, Status.DEAD)
    assert set(reg.critical_dead(T0)) == {"cboe_delayed", "webull_chain"}

    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L2_DEFENSIVE
    assert "cboe_delayed" in reason and "webull_chain" in reason


def test_a_dead_standby_still_names_itself_in_the_l4_reason_string():
    """B3 (verifier round1). The group rule keeps the desk open -- that half
    was already proven above -- but design §2 also requires the dead standby
    to stay VISIBLE: "a dead standby ... appears in the L4 reason string
    ('standby down: cboe_delayed'). It does not lower the level while a peer
    is healthy." Probed before this fix: Cboe DEAD, critical, grouped,
    Webull HEALTHY still produced ``(L4_FULL, 'all observed sources
    healthy')`` -- a false statement on the operator's view, CLAUDE.md §7."""
    reg = _grouped_registry(Status.DEAD, Status.HEALTHY)
    assert reg.dead_but_covered(T0) == ["cboe_delayed"]

    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L4_FULL
    assert "standby down: cboe_delayed" in reason, (
        f"a dead standby covered by a healthy peer left no trace in the "
        f"reason string: {reason!r}")


def test_a_healthy_group_names_no_standby_as_down():
    """The other direction of B3: when nothing in the group is dead, the L4
    reason must not claim a standby is down -- the string is generated from
    `dead_but_covered`, not hard-coded, and this pins that it stays empty."""
    reg = _grouped_registry(Status.HEALTHY, Status.HEALTHY)
    assert reg.dead_but_covered(T0) == []

    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L4_FULL
    assert "standby down" not in reason
    assert reason == "all observed sources healthy"


def test_a_degraded_peer_does_not_excuse_a_source_from_the_impaired_list():
    """M3b (verifier round1). Design §2: a grouped source is impaired only
    when NO member of its group is HEALTHY -- a merely DEGRADED peer must
    not cover it. `group_impaired` already reads `is Status.HEALTHY` alone;
    this pins that reading against the mutant that widens it to (HEALTHY,
    DEGRADED), the same widening `critical_dead` correctly uses one rung
    further down, but which `group_impaired` must NOT reuse."""
    reg = _grouped_registry(Status.DEGRADED, Status.DEGRADED)
    assert reg.statuses(T0)["cboe_delayed"] is Status.DEGRADED
    assert reg.statuses(T0)["webull_chain"] is Status.DEGRADED

    assert reg.group_impaired(T0) == ["cboe_delayed", "webull_chain"], (
        "a DEGRADED peer excused a source from the impaired list -- design "
        "§2 says only a HEALTHY peer may")

    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L3_REDUCED
    assert "cboe_delayed" in reason and "webull_chain" in reason


def test_an_unknown_peer_does_not_cover_a_dead_critical_source():
    """M3c (verifier round1). A registered-but-never-answered peer (UNKNOWN)
    must not count as "alive" for `critical_dead`: a `webull_chain` that has
    never once been asked must not open the desk while `cboe_delayed` sits
    DEAD. Only HEALTHY or DEGRADED cover a dead peer; UNKNOWN is no evidence
    either way, which is precisely why it must not read as evidence of
    life. The code already reads `(HEALTHY, DEGRADED)` only; this pins that
    against the mutant that widens it to include UNKNOWN."""
    reg = _grouped_registry(Status.DEAD, Status.UNKNOWN)
    assert reg.statuses(T0)["webull_chain"] is Status.UNKNOWN

    assert reg.critical_dead(T0) == ["cboe_delayed"], (
        "an UNKNOWN, never-asked peer wrongly covered a DEAD critical source")

    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L2_DEFENSIVE
    assert "cboe_delayed" in reason
