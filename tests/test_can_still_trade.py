"""A test that fails if the bot silently stops being able to trade.

Four separate defects in series each prevented any position being opened, and
none raised, logged an error, or failed a test. Every one looked like
discipline: a health check, a risk limit, a compliance decision, a guard clause.
The register calls this out -- "a clean exit is a failure" -- and the same shape
keeps recurring, so it needs a test that asks the question directly rather than
one that checks any particular cause.
"""
import datetime as dt

import pytest

from tbot.data.chain import ChainSnapshot
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry


def test_a_disabled_source_never_counts_as_a_dead_critical_one(monkeypatch):
    """The one that cost the most. `yahoo_chain` was marked critical and
    deliberately switched off, because Yahoo publishes a blanket
    `User-agent: * / Disallow: /`. The registry reported a dead critical source
    on every cycle, the ladder read that as degradation and held at
    L2_DEFENSIVE, and `L2.may_open` is False.

    So a compliance decision silently disabled trading, through a health check,
    for the life of the project. A source we chose not to use is not evidence
    that the system is degraded: its absence is a decision, not a failure.

    Design `docs/audit/DESIGN-webull-only-2026-09-27.md` §0/§2.1 (WO-C,
    operator-approved 2026-09-27) removes the chain specs (`CHAIN_SOURCES`,
    including the `yahoo_chain` example above) entirely, and the only chain
    source left, `webull_chain`, is critical unconditionally by design
    (§3.1) -- "no option source at all" is meant to read as degraded now, so
    it is deliberately exempt from this test's principle, which is checked
    over `NEWS_SOURCES` only.

    None of today's disabled `NEWS_SOURCES` rows happen to be `critical=True`
    (a mutation of `_register_sources`'s `critical=spec.critical and
    spec.enabled` back to plain `spec.critical` passes against them, which a
    principle-guarding test must never do), so a synthetic disabled-and-
    critical spec is injected to keep the check meaningful regardless of
    which rows are disabled today."""
    import tbot.app as app_module
    from tbot.app import _register_sources
    from tbot.data.sources import NEWS_SOURCES, SourceSpec

    synthetic = SourceSpec(
        name="_test_disabled_critical_source", url="https://example.invalid/",
        parser=lambda body, src: [], expected_gap_s=60.0,
        enabled=False, critical=True)
    monkeypatch.setattr(app_module, "NEWS_SOURCES", [*NEWS_SOURCES, synthetic])

    registry = SourceRegistry()
    _register_sources(registry)
    for spec in [*NEWS_SOURCES, synthetic]:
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
    # FRIDAY-MODE (19 Oct 2026): the paper cap is $1,500 and the declared $1,000 float no longer
    # reaches it (40% of it is $400, 95% of it $950), by decision: the cap bites once the $5,000
    # the operator named is on the capital ledger. So the two reach tests are asked of that float;
    # a prod profile keeps the cap at $250, which the declared float reaches as it always did.
    assert 5000.0 * cfg["max_position_fraction"] >= cfg["max_cost_per_contract"]
    assert 5000.0 * cfg["max_total_exposure_fraction"] >= cfg["max_cost_per_contract"]
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    assert prod["daily_trading_budget"] >= prod["max_cost_per_contract"]
    assert prod["capital"] * prod["max_position_fraction"] >= prod["max_cost_per_contract"]
    assert prod["capital"] * prod["max_total_exposure_fraction"] >= prod["max_cost_per_contract"]


def test_a_quiet_news_day_still_produces_a_direction_when_the_chart_has_one():
    """`propose` returned before reaching the conviction model whenever there
    was no news cluster and no structural thesis -- which is most sessions -- so
    the chart path was unreachable from the entry point."""
    from tbot.compute.marketview import chart_only_reading
    from tbot.compute.regime import Extension, Momentum, Regime

    class _Acc:
        score = 0.90
        label = "good"
        is_tradeable = True

    hot = Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                 rsi=84, macd_line=0.6, macd_signal=0.3, macd_histogram=0.3,
                 bars_used=390)
    reading = chart_only_reading(hot, _Acc())
    assert reading is not None
    assert reading.direction == "up"

    # And nothing at all when the chart has no view, which is the common case.
    dull = Regime(momentum=Momentum.RISING, extension=Extension.NEUTRAL, rsi=51,
                  macd_line=0.1, macd_signal=0.1, macd_histogram=0.0,
                  bars_used=390)
    assert chart_only_reading(dull, _Acc()) is None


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


def test_one_unpriceable_contract_does_not_freeze_exits_on_the_whole_book():
    """A deadlock, and the rule written for the case could not reach it.

    L1_FROZEN is entered when *one* open position cannot be priced, and
    `_run_exits` is gated on `may_close` -- which excluded L1. So a single
    contract losing its mark froze exits on every other position, and
    `ExitReason.UNPRICEABLE`, written precisely to close an unpriceable
    position, was unreachable from the state that produces one.

    Allowing the close creates no unpriced order: the exit path needs a quote to
    build a limit and skips with "no quote to sell against" when there is none.
    """
    assert Level.L1_FROZEN.may_close, (
        "losing a mark on one contract must not trap every other position"
    )
    assert not Level.L1_FROZEN.may_open, "but no new risk is taken there"

    # The market being shut is the one case where nothing can be done at all.
    assert not Level.L0_HALTED.may_close
    assert not Level.L0_HALTED.may_open


def test_every_reason_the_exit_rules_can_give_is_reachable():
    """Measured by firing each one rather than by reading the code: a guard that
    cannot fire is indistinguishable from one that never needed to."""
    from tbot.market_calendar import ET
    from tbot.risk.exits import ExitRules, should_exit

    r = ExitRules()
    opened = dt.datetime(2026, 9, 8, 10, 0, tzinfo=ET)
    at = dt.datetime(2026, 9, 8, 11, 0, tzinfo=ET)
    later = dt.date(2026, 9, 18)

    def fire(**kw):
        return should_exit(
            now=kw.pop("now", at), entry_price=1.20, mark=kw.pop("mark"),
            opened_at=opened, expiry=kw.pop("expiry", later),
            theta=kw.pop("theta", -0.05), rules=r).reason.name

    assert fire(mark=1.20 * (1 + r.target_fraction + 0.02)) == "TARGET"
    assert fire(mark=1.20 * (1 - r.stop_fraction - 0.02)) == "STOP"
    assert fire(mark=1.21,
                now=opened + dt.timedelta(hours=r.max_hold_hours + 0.5)) == "TIME"
    assert fire(mark=1.10, theta=-1.30,
                now=opened + dt.timedelta(hours=1.6)) == "THETA"
    assert fire(mark=1.21,
                now=dt.datetime(2026, 9, 8, 15, 45, tzinfo=ET)) == "SESSION_END"
    assert fire(mark=1.21, expiry=dt.date(2026, 9, 8),
                now=dt.datetime(2026, 9, 8, 15, 31, tzinfo=ET)) == "EXPIRY"
    assert fire(mark=None) == "UNPRICEABLE"


def test_the_log_is_stamped_in_eastern_like_everything_else():
    """The default stamps the machine's local zone, so on a CDT machine the log
    read 08:21 beside a cycle summary saying 09:21 -- the same instant, an hour
    apart, on adjacent lines. It cost real minutes to diagnose a "stopped" log
    that was perfectly current.

    The standing rule is that the market's clock is Eastern and never the
    machine's, and the log is where that rule is read most often.
    """
    import logging
    import time

    from tbot.app import configure_logging
    from tbot.market_calendar import ET

    before = logging.Formatter.converter
    try:
        configure_logging()
        stamped = logging.Formatter.converter(time.time())
        eastern = dt.datetime.now(ET)
        assert stamped.tm_hour == eastern.hour, (
            "the log clock is not the market's clock"
        )
    finally:
        logging.Formatter.converter = before


def test_the_test_suite_can_never_write_into_the_live_book():
    """A verification run polluted the live ledger, and it cost real cleanup.

    Driving `build()` with `TBOT_DRY_RUN=false` to prove the bot could trade
    wrote three fills into the *shared* SQLite ledger at
    ~/.trading-bot/tbot.sqlite3. The live service replayed them on its next
    restart and opened the session holding three positions it had never decided
    to take, stamped an hour in the future, which would have written fabricated
    profit and loss into the learning record from the first cycle.

    The suite already isolates itself with `TBOT_DATA_DIR`, and this pins that
    it must: a test that can reach the operator's real book is a test that can
    destroy the thing the run exists to produce.
    """
    import os
    from pathlib import Path

    from tbot.config import load_config

    live = os.path.expanduser("~/.trading-bot")
    cfg = load_config(env={"TBOT_DATA_DIR": "/tmp/tbot-isolated-check"})

    # Every path, not just the ledger. Checking `sqlite_path` alone was how the
    # *second* half of this leaked: the same run left three resolved lessons in
    # ~/.trading-bot/lessons.json, from contracts the venue never filled, and
    # they sat there teaching the calibrator from a test process for most of a
    # session while the ledger itself was already clean.
    paths = {k: v for k, v in cfg.items()
             if isinstance(v, (str, Path)) and ("path" in k or "dir" in k)
             and str(v).startswith("/")}
    assert paths, "no paths in the config to check"
    for key, value in paths.items():
        assert not str(value).startswith(live), (
            f"{key} resolved to the live data directory despite an explicit "
            f"TBOT_DATA_DIR; a test that can reach the operator's real book is "
            f"a test that can destroy the thing the run exists to produce")
    assert "/tmp/tbot-isolated-check" in str(cfg["sqlite_path"])


def test_the_no_candidates_message_names_the_filter_that_actually_bit():
    """"Why not trading" is the one panel whose entire job is naming the true
    constraint, and it was naming the wrong one.

    The message was a flat "no contract at or under $X" whatever the cause.
    Measured at the 2026-09-08 open there were 115 contracts in the window and
    **51 under the cap** -- affordability was not binding at all. The liquidity
    gate and the volume filter had removed the rest, and the message sent the
    reader to the single constraint that was fine. On this panel that is worse
    than saying nothing: it is specific, plausible and wrong.
    """
    from tbot.app import describe_empty_universe
    from tbot.config import load_config

    cfg = load_config(env={})
    call = lambda **kw: describe_empty_universe(cap=800.0, config=cfg, **kw)  # noqa: E731

    assert "near spot" in call(near=0, affordable=0, quoted=0)
    assert "none at or under $800" in call(near=115, affordable=0, quoted=0)
    assert "usable quote" in call(near=115, affordable=51, quoted=0)

    # The case that actually occurred, and the one the old message misreported.
    liquidity = call(near=115, affordable=51, quoted=51)
    assert "liquidity gate" in liquidity
    assert "51 affordable" in liquidity
    assert "min premium" in liquidity, "quote the thresholds so it can be checked"
    assert "none at or under" not in liquidity, (
        "affordability was not the binding constraint and must not be blamed"
    )


# `test_the_realtime_chain_is_available_on_the_first_cycle_after_a_restart`
# and `test_no_spot_still_means_no_snapshot_rather_than_a_guess` are deleted
# here: both inspected `_nasdaq`'s bars-then-prior-chain spot-fallback (the
# workaround for Nasdaq publishing no underlying price with its chain), which
# design `docs/audit/DESIGN-webull-only-2026-09-27.md` §2.1 (WO-C, operator-
# approved 2026-09-27) deletes along with `_nasdaq` itself -- `series.
# bars[-1].close` no longer appears in `build` at all. Their principle does
# not need a Webull successor: `WebullChainBuilder.fetch` gets its own spot
# directly from `ChainReader.stock_snapshot` (webull_chain.py:1171), never
# from `app.py`'s bar/prior-chain history, so the restart circularity and the
# "no spot, no snapshot" guard this pair tested cannot recur for the one
# chain source left.


@pytest.mark.usefixtures("offline_world")
def test_the_reasons_for_not_trading_are_written_down():
    """`record_decision` and `record_rejection` existed from the first version
    with **no caller**, so the `decision` and `rejection` tables stayed empty
    while the bot declined to trade on every cycle of every session.

    Their own module says why that matters: "The refusals matter as much as the
    trades. A dry run's most informative artefact is the record of what it would
    have done and what stopped it." On a run whose product is the collected
    data, and on a morning that produced no fills at all, the refusals are not
    merely informative -- they are the entire dataset.
    """
    import sqlite3
    import tempfile

    from tbot.app import build
    from tbot.market_calendar import ET

    # A fixed mid-session instant, not the wall clock. This asserted against
    # `datetime.now()`, so it only passed while the market happened to be open:
    # after 16:00 the ladder is L0_HALTED, the engine returns before the
    # proposer, and there is correctly nothing to refuse. A test that passes all
    # day and fails every night is measuring the clock, not the code -- and it
    # would have failed in CI or on any overnight run.
    at = dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET)     # a Tuesday, mid-session

    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp()})
    try:
        # Several cycles, because the capability ladder climbs from L0 and
        # nothing is considered until it can open. A first cycle recording
        # nothing is correct, not a gap: there was no candidate to refuse.
        for i in range(6):
            app.run_once(at + dt.timedelta(seconds=60 * i))
        conn = sqlite3.connect(app.config["sqlite_path"])
        n = conn.execute("SELECT count(*) FROM rejection").fetchone()[0]
        codes = [r[0] for r in conn.execute(
            "SELECT DISTINCT rule_code FROM rejection")]
        conn.close()
    finally:
        app.close()

    assert n > 0, (
        "cycles that declined to trade recorded no reason for declining"
    )
    assert codes, "a refusal must carry the rule that caused it"


def test_a_narrower_chain_source_cannot_strand_an_open_position():
    """Marks came only from the winning snapshot, and the winner is not always
    the wide one.

    Measured on 2026-09-08 within the same minute: Cboe returned 4,704
    contracts and Nasdaq 154, and the router rightly prefers Nasdaq on
    freshness. A position opened from the wide source and marked only from the
    narrow one becomes unpriceable, which drives the ladder to L1_FROZEN.

    Not a blend: a price still comes from exactly one source and the chosen one
    always wins where it has a quote. The fallback prevents a *missing* mark,
    which is a different thing from a disagreeing one.
    """
    import inspect

    from tbot.app import build

    src = inspect.getsource(build)
    assert 'latest.get("recent"' in src, "no history for the fallback to read"
    assert "del recent[:-4]" in src, "the history must be bounded"

    # Asserted on the structure, not on one expression's exact text. This test
    # previously searched for the literal line that built the mark dictionary,
    # so renaming a local broke it while the behaviour was untouched -- the
    # brittle-substring mistake this repository has already paid for twice.
    #
    # The invariant that actually matters: the chosen snapshot is consumed
    # first, and the history is consulted only for what is still missing.
    chosen_at = src.find("shift_marks(")
    missing_at = src.find("missing = [occ for occ in held if occ not in detail]")
    fallback_at = src.find('for older in reversed(latest.get("recent"')
    assert chosen_at != -1, "the chosen snapshot is no longer consumed first"
    assert missing_at != -1, "nothing computes what the chosen source lacks"
    assert fallback_at != -1, "the history fallback is gone"
    assert chosen_at < missing_at < fallback_at, (
        "the chosen source must win where it quotes, and the history may only "
        "fill what is left")
