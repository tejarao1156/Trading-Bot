"""An upgrade target that alternates between two levels above L0 never
confirmed, so the ladder stuck at the overnight L0_HALTED for the rest of a
live session -- reproduced from survivors[51] (id ``ops-time-config#0``) of
docs/audit/BLIND-RUN-REST3.json.

Also guards the mistake the first fix for that bug introduced: confirming
with whichever cycle's ``reason`` happened to push the count over the line,
rather than the reason belonging to the level actually applied
(docs/audit/review-REST3-12.json, both MAJOR findings). A flap between
L1_FROZEN (unpriceable position) and L4_FULL (all sources healthy) confirms
to L1_FROZEN -- the more conservative rung -- but the confirming cycle's own
``_target`` reading can be the L4 one, so stamping that cycle's bare
``reason`` onto the confirmed level told an operator "all observed sources
healthy" at the exact moment the desk was frozen for an unpriceable
position. Reproduced independently through the real engine
(``Engine.tick``) on this same flap: ``result.errors`` read ``"L1 forbids
opening: all observed sources healthy (confirmed 2x)"`` while
``result.level`` was ``L1_FROZEN``.

``CapabilityLadder`` starts every day at ``L0_HALTED`` (``health.py:518``,
``__init__`` above). ``evaluate``'s upgrade path requires the SAME target on
``upgrade_confirmations`` consecutive cycles before it applies: ``self._pending
= target, self._pending_count = 1`` restarts the count from scratch whenever
``target`` differs from the previous cycle's target, even when both targets
are above the level currently held.

Two real inputs flap this way while the desk is otherwise fine: one held
contract's mark coming and going toggles ``has_unpriceable_position`` between
``L1_FROZEN`` and (once priced again) whatever the rest of health computes,
and a non-critical feed flipping DEGRADED/HEALTHY toggles ``L3_REDUCED`` and
``L4_FULL``. Either flap holds the exact-match count at 1 forever, so the
ladder never leaves L0_HALTED: no entries AND no exits, for a source of
degradation the ladder's own five levels exist to price as something less
than a full halt.
"""
import datetime as dt

from tbot.ops.health import CapabilityLadder, Level, SourceRegistry


def _healthy_registry(now: dt.datetime) -> SourceRegistry:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.get("chain").record_success(now, content_ts=now)
    return reg


def test_an_alternating_upgrade_target_never_confirmed():
    """A held mark that comes and goes toggles the target between L1_FROZEN
    and L4_FULL every cycle. That must not hold the ladder at L0_HALTED for
    the rest of the session: once the flap has been observed
    ``upgrade_confirmations`` times, the ladder must rise at least to the
    lower (more conservative) of the two rungs actually offered, which still
    lets exits run -- L0_HALTED blocks exits too, and an open position that
    cannot be closed while the desk is otherwise healthy is the exact failure
    the ladder's L1_FROZEN rung exists to avoid.
    """
    now = dt.datetime(2026, 9, 24, 14, 45, tzinfo=dt.UTC)
    ladder = CapabilityLadder(_healthy_registry(now), upgrade_confirmations=2)
    assert ladder.level is Level.L0_HALTED

    level = None
    for i in range(20):
        unpriceable = (i % 2 == 0)   # flaps every single cycle, never twice running
        level = ladder.evaluate(
            now + dt.timedelta(seconds=i),
            market_open=True,
            has_unpriceable_position=unpriceable,
        )

    assert level is not Level.L0_HALTED, (
        "20 cycles of a live, market-open desk with a healthy critical source "
        "left the ladder at L0_HALTED -- no entries and no exits -- because "
        "the upgrade target kept flapping between L1_FROZEN and L4_FULL and "
        "an exact-match confirmation count never reaches 2"
    )
    assert level.is_halted is False, (
        f"the ladder settled at {level}, which is still a full halt: an open "
        f"position on a healthy, market-open desk cannot be closed"
    )


def test_confirmed_reason_describes_the_level_actually_applied():
    """The recorded reason must belong to the level that was confirmed, not
    to whichever cycle's ``_target`` reading happened to push the streak's
    count over ``upgrade_confirmations``.

    A held mark that is unpriceable on cycle 0 and priced again on cycle 1
    confirms the streak to L1_FROZEN, the more conservative of the two
    targets seen -- but cycle 1's own ``_target`` reading is L4_FULL ("all
    observed sources healthy"). If ``evaluate`` stamps that cycle's bare
    ``reason`` onto the confirmation instead of the reason that belongs to
    L1_FROZEN, the ladder's history (and every ``_why_not_opening`` /
    hysteresis-hold message that reads it verbatim) tells an operator the
    desk is fully healthy at the exact moment it is frozen for an
    unpriceable position -- CLAUDE.md §7, "stale data is always visibly
    stale," applies to this reason string as much as to the level.
    """
    now = dt.datetime(2026, 9, 24, 14, 45, tzinfo=dt.UTC)
    ladder = CapabilityLadder(_healthy_registry(now), upgrade_confirmations=2)

    ladder.evaluate(now, market_open=True, has_unpriceable_position=True)
    level = ladder.evaluate(
        now + dt.timedelta(seconds=1), market_open=True,
        has_unpriceable_position=False,
    )

    assert level is Level.L1_FROZEN, (
        f"premise: the flap should confirm to the more conservative rung, "
        f"got {level}"
    )
    reason = ladder.history[-1][2]
    assert "healthy" not in reason, (
        f"L1_FROZEN was confirmed with a reason claiming health: {reason!r} "
        f"-- the reason belongs to L4_FULL (this cycle's reading), not to "
        f"the L1_FROZEN level actually applied"
    )
    assert "cannot be priced" in reason, (
        f"the confirmed reason should describe why L1_FROZEN was applied "
        f"(an unpriceable position), got {reason!r}"
    )
