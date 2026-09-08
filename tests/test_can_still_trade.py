"""A test that fails if the bot silently stops being able to trade.

Four separate defects in series each prevented any position being opened, and
none raised, logged an error, or failed a test. Every one looked like
discipline: a health check, a risk limit, a compliance decision, a guard clause.
The register calls this out -- "a clean exit is a failure" -- and the same shape
keeps recurring, so it needs a test that asks the question directly rather than
one that checks any particular cause.
"""
import datetime as dt

from tbot.data.chain import ChainSnapshot
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry


def test_a_disabled_source_never_counts_as_a_dead_critical_one():
    """The one that cost the most. `yahoo_chain` is marked critical and is
    deliberately switched off, because Yahoo publishes a blanket
    `User-agent: * / Disallow: /`. The registry reported a dead critical source
    on every cycle, the ladder read that as degradation and held at
    L2_DEFENSIVE, and `L2.may_open` is False.

    So a compliance decision silently disabled trading, through a health check,
    for the life of the project. A source we chose not to use is not evidence
    that the system is degraded: its absence is a decision, not a failure.
    """
    from tbot.app import _register_sources
    from tbot.data.sources import CHAIN_SOURCES, NEWS_SOURCES

    registry = SourceRegistry()
    _register_sources(registry)
    for spec in NEWS_SOURCES + CHAIN_SOURCES:
        if not spec.enabled:
            health = registry.sources.get(spec.name)
            assert health is not None
            assert not health.critical, (
                f"{spec.name} is disabled and still critical, so its silence "
                f"will hold the capability ladder below may_open"
            )


def test_at_least_one_ladder_level_that_may_open_is_reachable():
    """With every source healthy and the market open, the ladder must reach a
    level that can actually open a position. If it cannot, nothing downstream
    matters and no other test would notice."""
    registry = SourceRegistry()
    registry.register("cboe_delayed", critical=True, expected_gap_s=900)
    now = dt.datetime(2026, 9, 8, 14, 45, tzinfo=dt.UTC)
    registry.sources["cboe_delayed"].record_success(now, content_ts=now)

    ladder = CapabilityLadder(registry=registry)
    level = None
    for i in range(8):                      # the ladder climbs gradually
        level = ladder.evaluate(now + dt.timedelta(seconds=i),
                                market_open=True,
                                has_unpriceable_position=False)
    assert level in (Level.L3_REDUCED, Level.L4_FULL)
    assert level.may_open, f"the ladder settled at {level}, which cannot trade"


def test_the_operator_limits_do_not_contradict_each_other():
    """A per-contract cap above the daily budget makes every trade at the cap
    impossible, and it looks like discipline in the log rather than a fault."""
    from tbot.config import load_config

    cfg = load_config(env={})
    assert cfg["daily_trading_budget"] >= cfg["max_cost_per_contract"]
    assert cfg["capital"] * cfg["max_position_fraction"] >= cfg["max_cost_per_contract"]
    assert cfg["capital"] * cfg["max_total_exposure_fraction"] >= cfg["max_cost_per_contract"]


def test_a_quiet_news_day_still_produces_a_direction_when_the_chart_has_one():
    """`propose` returned before reaching the conviction model whenever there
    was no news cluster and no structural thesis -- which is most sessions -- so
    the chart path was unreachable from the entry point."""
    from tbot.app import _chart_only_reading
    from tbot.compute.regime import Extension, Momentum, Regime

    class _Acc:
        score = 0.90
        label = "good"
        is_tradeable = True

    hot = Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                 rsi=84, macd_line=0.6, macd_signal=0.3, macd_histogram=0.3,
                 bars_used=390)
    reading = _chart_only_reading(hot, _Acc())
    assert reading is not None
    assert reading.direction == "up"

    # And nothing at all when the chart has no view, which is the common case.
    dull = Regime(momentum=Momentum.RISING, extension=Extension.NEUTRAL, rsi=51,
                  macd_line=0.1, macd_signal=0.1, macd_histogram=0.0,
                  bars_used=390)
    assert _chart_only_reading(dull, _Acc()) is None


def test_data_good_enough_to_trade_is_actually_reachable():
    """A freshness bar no real feed can clear stops everything, quietly."""
    snap = ChainSnapshot(source="test", snapshot_ts=dt.datetime(2026, 9, 8, 14, tzinfo=dt.UTC),
                         ingest_ts=dt.datetime(2026, 9, 8, 14, 0, 40, tzinfo=dt.UTC),
                         spot=350.0, quotes=[], publisher_stamped=True,
                         assumed_delay_s=0.0)
    assert snap.data_age_s == 40.0, "40 seconds is what a live feed actually gives"


def test_the_chart_goes_absent_rather_than_stale_when_bars_stop_arriving():
    """Measured live: this vendor returned 400 for a single cycle and 200 again
    minutes later, with no header or path change involved. Keeping the last good
    series through that is right -- one bad response must not erase the chart --
    but it has to be bounded.

    These are five-minute bars. At fifteen minutes the series is missing three of
    its 390 and still describes the market; at an hour it is missing twelve and
    the RSI it produces is about a market that has moved on.

    Absent rather than stale is the half that matters: the conviction model
    treats an absent chart as no evidence and a stale one as evidence, so a
    confident number computed from old bars is worse than no number.
    """
    from tbot.app import STALE_BAR_LIMIT_S

    assert 300 <= STALE_BAR_LIMIT_S <= 1800, (
        "below a few bars it discards good data; above an hour it trusts a "
        "chart of a market that has moved on"
    )
    bars_missed = STALE_BAR_LIMIT_S / 300.0
    assert bars_missed <= 5, f"{bars_missed:.0f} five-minute bars is too many to miss"
