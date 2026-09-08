"""No single point of failure: every failure degrades, none stops the system.

These are the chaos tests. Each kills something and asserts the bot keeps
running at a defined, lower capability rather than halting.
"""
import datetime as dt

import pytest

from tbot.ops.health import (
    CapabilityLadder,
    CircuitBreaker,
    Level,
    SourceRegistry,
    Status,
)

T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)


@pytest.fixture()
def registry():
    r = SourceRegistry()
    r.register("chain", critical=True, expected_gap_s=120)
    r.register("underlying", critical=True, expected_gap_s=60)
    r.register("news_yahoo", expected_gap_s=1080)
    r.register("news_google", expected_gap_s=1080)
    for name in r.sources:
        r.get(name).record_success(T0, content_ts=T0)
    return r


@pytest.fixture()
def ladder(registry):
    lad = CapabilityLadder(registry)
    # Two evaluations to confirm the upgrade to full.
    lad.evaluate(T0, market_open=True)
    lad.evaluate(T0, market_open=True)
    return lad


# ------------------------------------------------------------------- health
def test_a_feed_returning_200_with_stale_content_is_dead(registry):
    """EC-25: two feeds were observed live returning valid XML over a year old."""
    h = registry.get("news_yahoo")
    later = T0 + dt.timedelta(seconds=1080 * 6)
    h.record_success(later, content_ts=T0)      # request succeeded, content did not move
    assert h.status(later) is Status.DEAD


def test_mild_staleness_is_degraded_not_dead(registry):
    h = registry.get("news_yahoo")
    later = T0 + dt.timedelta(seconds=1080 * 3)
    h.record_success(later, content_ts=T0)
    assert h.status(later) is Status.DEGRADED


def test_repeated_failures_kill_a_source(registry):
    h = registry.get("news_google")
    for _ in range(3):
        h.record_failure(T0, "403")
    assert h.status(T0) is Status.DEAD


def test_one_failure_is_degraded_not_dead(registry):
    h = registry.get("news_google")
    h.record_failure(T0, "timeout")
    assert h.status(T0) is Status.DEGRADED


def test_high_error_rate_degrades(registry):
    h = registry.get("news_google")
    for _ in range(8):
        h.record_success(T0, content_ts=T0)
    for _ in range(3):
        h.record_failure(T0, "429")
    h.record_success(T0, content_ts=T0)          # clears consecutive, not the rate
    assert h.status(T0) is Status.DEGRADED


def test_healthy_when_fresh_and_erroring_rarely(registry):
    assert registry.get("chain").status(T0) is Status.HEALTHY


# ------------------------------------------------------------------- ladder
def test_all_healthy_reaches_full(ladder):
    assert ladder.level is Level.L4_FULL
    assert ladder.level.may_open
    assert ladder.level.size_multiplier == 1.0


def test_a_dead_news_feed_reduces_but_does_not_stop(ladder, registry):
    """The whole point: one source dying must not stop trading."""
    for _ in range(3):
        registry.get("news_google").record_failure(T0, "403")
    assert ladder.evaluate(T0) is Level.L3_REDUCED
    assert ladder.level.may_open, "must still trade"
    assert ladder.level.size_multiplier == 0.5, "but smaller"
    assert ladder.level.confidence_ceiling < 1.0


def test_all_news_feeds_dead_still_trades_on_flow(ladder, registry):
    for name in ("news_google", "news_yahoo"):
        for _ in range(3):
            registry.get(name).record_failure(T0, "dead")
    assert ladder.evaluate(T0) is Level.L3_REDUCED
    assert ladder.level.may_open


def test_a_dead_chain_goes_defensive_not_dark(ladder, registry):
    for _ in range(3):
        registry.get("chain").record_failure(T0, "blocked")
    assert ladder.evaluate(T0) is Level.L2_DEFENSIVE
    assert not ladder.level.may_open, "no new positions"
    assert ladder.level.may_close, "but existing ones can still be managed"


def test_an_unpriceable_position_stops_new_risk_but_not_exits(ladder):
    """It froze *both* until now, and that was a deadlock.

    L1 is entered when one open position cannot be priced, and the engine gates
    `_run_exits` on `may_close` -- so a single contract losing its mark froze
    exits on the whole book, and `ExitReason.UNPRICEABLE`, written precisely for
    that case, could never fire.

    Allowing the close creates no unpriced order: the exit path needs a quote to
    build a limit and skips with "no quote to sell against" when there is none.
    What changes is that every *other* position can still be exited.
    """
    lvl = ladder.evaluate(T0, has_unpriceable_position=True)
    assert lvl is Level.L1_FROZEN
    assert not lvl.may_open, "no new risk while something cannot be priced"
    assert lvl.may_close, "but the book must not be trapped"


def test_market_closed_is_halted(ladder):
    assert ladder.evaluate(T0, market_open=False) is Level.L0_HALTED


def test_kill_switch_halts_regardless_of_health(ladder):
    assert ladder.evaluate(T0, kill_switch=True) is Level.L0_HALTED


def test_downgrade_is_immediate(ladder, registry):
    for _ in range(3):
        registry.get("chain").record_failure(T0, "dead")
    assert ladder.evaluate(T0) is Level.L2_DEFENSIVE   # one evaluation, not two


def test_upgrade_requires_confirmation_so_a_flapping_feed_cannot_oscillate(
    ladder, registry
):
    for _ in range(3):
        registry.get("chain").record_failure(T0, "dead")
    ladder.evaluate(T0)
    assert ladder.level is Level.L2_DEFENSIVE

    registry.get("chain").record_success(T0, content_ts=T0)
    assert ladder.evaluate(T0) is Level.L2_DEFENSIVE, "one good tick is not enough"
    assert ladder.evaluate(T0) is Level.L3_REDUCED, "two consecutive ticks confirm one step"

    # Recovery is gradual by design. After a burst of failures the source's
    # hourly error rate still marks it degraded, so the ladder reaches reduced
    # before full. A source that has just been failing does not get to resume
    # full-size trading on the strength of two good ticks.
    for _ in range(30):
        registry.get("chain").record_success(T0, content_ts=T0)
    ladder.evaluate(T0)
    assert ladder.evaluate(T0) is Level.L4_FULL, "sustained health restores full"


def test_every_transition_is_recorded_with_a_reason(ladder, registry):
    for _ in range(3):
        registry.get("chain").record_failure(T0, "dead")
    ladder.evaluate(T0)
    assert ladder.history
    _ts, level, reason = ladder.history[-1]
    assert level is Level.L2_DEFENSIVE
    assert "chain" in reason


def test_degraded_periods_are_identifiable_for_the_learning_loop(ladder, registry):
    """EC-118: the bot must not learn from periods when it was impaired."""
    for _ in range(3):
        registry.get("news_google").record_failure(T0, "dead")
    ladder.evaluate(T0)
    impaired = [h for h in ladder.history if h[1] is not Level.L4_FULL]
    assert impaired


# --------------------------------------------------------------- breakers
def test_circuit_breaker_opens_after_repeated_failures():
    cb = CircuitBreaker(threshold=3, cooldown_s=900)
    for _ in range(3):
        cb.record_failure("cboe.com", T0)
    assert cb.is_open("cboe.com", T0)


def test_circuit_breaker_leaves_other_hosts_alone():
    cb = CircuitBreaker(threshold=3)
    for _ in range(3):
        cb.record_failure("cboe.com", T0)
    assert not cb.is_open("alpaca.markets", T0)


def test_circuit_breaker_probes_again_after_cooldown():
    cb = CircuitBreaker(threshold=3, cooldown_s=900)
    for _ in range(3):
        cb.record_failure("cboe.com", T0)
    assert not cb.is_open("cboe.com", T0 + dt.timedelta(seconds=901))


def test_success_closes_the_breaker():
    cb = CircuitBreaker(threshold=3)
    for _ in range(3):
        cb.record_failure("cboe.com", T0)
    cb.record_success("cboe.com")
    assert not cb.is_open("cboe.com", T0)


# ------------------------------------------------------- sparse sources
def test_a_sparse_source_is_not_killed_by_normal_quiet(registry):
    """Regression: measured live, Tesla's median gap between 8-K filings is 21
    days and the newest was 43 days old. Treating that as staleness marked a
    working tier-1 feed dead and pushed the whole system into a degraded state.
    """
    h = registry.register("sec_edgar", expected_gap_s=1_840_000, sparse=True)
    much_later = T0 + dt.timedelta(days=60)
    h.record_success(much_later, content_ts=T0)
    assert h.status(much_later) is Status.HEALTHY


def test_a_sparse_source_still_dies_when_requests_fail(registry):
    """Sparse means content age is ignored, not that failure is ignored."""
    h = registry.register("sec_edgar", expected_gap_s=1_840_000, sparse=True)
    for _ in range(3):
        h.record_failure(T0, "403")
    assert h.status(T0) is Status.DEAD


def test_a_dense_source_is_still_judged_on_content_age(registry):
    h = registry.register("busy_feed", expected_gap_s=600, sparse=False)
    later = T0 + dt.timedelta(hours=2)
    h.record_success(later, content_ts=T0)
    assert h.status(later) is Status.DEAD
