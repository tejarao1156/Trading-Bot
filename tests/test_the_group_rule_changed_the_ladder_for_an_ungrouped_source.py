"""Regression: the capability-ladder group rule (§2/§9-D1) must change
NOTHING for a source that is not actually sharing a group with anything.

Requirement zero: "off by default behind the design's switch; with the
switch off the bot must behave exactly as before" -- and the switch here is
registration. A source with ``group=None`` (every source registered before
this field existed, and every source in the live registry until
``webull_chain`` is armed) must be judged exactly as it was before
``SourceHealth.group`` existed. So must a source whose ``group`` names a
capability nobody else was registered for -- the disarmed case, where only
``cboe_delayed`` carries ``group="option_chain"`` because ``webull_chain``
was never armed.

This is the same registry shape ``tests/test_health.py`` builds (``chain``
and ``underlying`` critical, two ungrouped news feeds), so a defect here
would also have shown up as a changed level in that file's own ladder tests
-- this file names the mistake directly rather than leaving it to be
inferred from an unrelated assertion failing.
"""
from __future__ import annotations

import datetime as dt

from tbot.ops.health import CapabilityLadder, Level, SourceRegistry

T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)


def _registry_no_group() -> SourceRegistry:
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("underlying", critical=True, expected_gap_s=60)
    r.register("news_yahoo", expected_gap_s=1080)
    r.register("news_google", expected_gap_s=1080)
    for name in r.sources:
        r.get(name).record_success(T0, content_ts=T0)
    return r


def test_an_ungrouped_critical_source_still_shuts_the_desk_alone():
    """`group=None` is the default, and it must go on being judged alone:
    no peer means no cover, exactly as before this field existed."""
    reg = _registry_no_group()
    for _ in range(3):
        reg.get("chain").record_failure(T0, "blocked")
    assert reg.critical_dead(T0) == ["chain"], (
        "the group machinery invented or dropped a critical-dead source "
        "with no group in play at all")

    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L2_DEFENSIVE
    assert "chain" in reason


def test_an_ungrouped_non_critical_source_still_caps_the_ladder_at_reduced():
    reg = _registry_no_group()
    for _ in range(3):
        reg.get("news_google").record_failure(T0, "403")
    assert reg.group_impaired(T0) == ["news_google"]

    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L3_REDUCED
    assert "news_google" in reason


def test_a_group_with_no_other_member_registered_behaves_as_ungrouped():
    """The disarmed case: `cboe_delayed` alone carries `group="option_chain"`
    because `webull_chain` is never registered when the switch is off. A
    group of one is not a group -- `group_members` returns no peers -- so
    this must be indistinguishable from an ungrouped source."""
    reg = SourceRegistry()
    solo = reg.register("cboe_delayed", critical=True, expected_gap_s=900,
                        group="option_chain")
    assert reg.group_members("cboe_delayed") == []

    for _ in range(3):
        solo.record_failure(T0, "blocked")
    assert reg.critical_dead(T0) == ["cboe_delayed"], (
        "a lone member of a group must be judged exactly as a dead critical "
        "source always was")

    level, reason = CapabilityLadder(reg)._target(
        T0, market_open=True, kill_switch=False, has_unpriceable_position=False)
    assert level is Level.L2_DEFENSIVE
    assert "cboe_delayed" in reason


def test_a_healthy_source_with_no_group_cannot_be_covered_out_of_the_impaired_list():
    """The other failure direction: a group-aware `impaired` check must not
    start excusing an UNGROUPED degraded source just because something else
    in the registry happens to be healthy. Coverage is peer-in-the-SAME-
    group only."""
    reg = _registry_no_group()
    reg.get("news_google").record_failure(T0, "timeout")   # DEGRADED, no group
    assert "news_google" in reg.group_impaired(T0), (
        "an unrelated healthy source in the registry covered a source it "
        "shares no group with")
