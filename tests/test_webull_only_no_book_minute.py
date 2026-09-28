"""Webull as the only option-chain source: wiring, the no-book minute, D3.

DESIGN-webull-only-2026-09-27.md, build group WO-C (section 7.1), operator
decisions 2026-09-27: Cboe removed before Monday's open (overrides §9-D5),
D3 approved (clamp to 300s), D1 (exits keep running on the last Webull book).

This overrides CLAUDE.md §6's "no single point of failure" for OPTION PRICES
only, on the operator's recorded instruction (design §0). The degraded mode
is not "there is none" -- it is specified here and in engine.py/api.py (WO-D,
WO-G): no entries on an absent or stale book, exits keep running on the last
book however old it is, a bounded ladder escalation, and a hard entry-age
clamp that a settings row can no longer loosen. Every test below is named
after the mistake it guards and is mutation-proven: reinstate the defect
named in its docstring, confirm the test fails, then restore.
"""
from __future__ import annotations

import datetime as dt
import logging

import pytest

from tbot.app import (
    CHAIN_GROUP,
    WEBULL_CHAIN_EXPECTED_GAP_S,
    WEBULL_ENTRY_MAX_AGE_S,
    build,
)
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.chain_router import ChainAttempt, ChainSelection
from tbot.data.webull_chain import SOURCE_NAME as WEBULL_CHAIN_SOURCE_NAME
from tbot.ops.health import CapabilityLadder, Level, Status
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RuleContext, r9_quote_freshness
from tests.test_risk_rules import account, quote


def _env(data_dir, **extra) -> dict[str, str]:
    return {"TBOT_DATA_DIR": str(data_dir), "TBOT_DRY_RUN": "true", **extra}


class _FakeReader:
    """A ``ChainReader`` that answers nothing -- for wiring tests, never for
    testing the chain builder's own logic (`test_webull_chain_builder.py`)."""

    def snapshot(self, symbols):
        return {}

    def list_contracts(self, underlying, pagination_key=None):
        return None

    def stock_snapshot(self, symbol):
        return None

    def breaker_reason(self):
        return None


def _quote(occ: str = "TSLA260925C00370000", strike: float = 370.0,
          quoted_at: dt.datetime | None = None) -> OptionQuote:
    return OptionQuote(
        occ_symbol=occ, root="TSLA", expiry=dt.date(2026, 9, 25), right="C",
        strike=strike, bid=1.00, ask=1.05, bid_size=None, ask_size=None,
        last=1.02, volume=100.0, open_interest=4000.0, iv=0.45, delta=0.45,
        gamma=0.012, theta=-0.2, vega=0.3, quoted_at=quoted_at,
    )


def _logged_during(build_call):
    """A handler on ``tbot``'s own logger, not ``caplog``: ``configure_logging``
    (called inside ``build``) runs ``basicConfig(force=True)``, which removes
    every root handler including caplog's. Same pattern as
    ``tests/test_paper_trading_reads_only_paper_names.py``."""
    said: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: said.append(record.getMessage())
    log = logging.getLogger("tbot")
    log.addHandler(handler)
    try:
        app = build_call()
    finally:
        log.removeHandler(handler)
    return app, said


# --------------------------------------------------------------------- C1
def test_a_host_with_no_option_source_read_healthy(tmp_path):
    """C1: armed but no reader could be built (no data credentials): the
    first cycle must leave `webull_chain` DEAD with an 'armed' detail naming
    it unarmed/unbuilt, and the ladder at L2 -- never 'all observed sources
    healthy' with no option source at all.

    Mutation: `_webull_chain` raising `SourceNotDue` instead of returning
    `None` when the builder is `None` makes this fail (the attempt is
    skipped, so nothing is recorded, and health stays UNKNOWN forever)."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"))
    try:
        now = dt.datetime(2026, 9, 28, 15, 0, tzinfo=dt.UTC)
        snap = app.engine.fetch_chain(now)
        assert snap is None

        health = app.registry.sources[WEBULL_CHAIN_SOURCE_NAME]
        assert health.status(now) == Status.DEAD, health.status(now)
        assert "armed" in health.detail.lower(), health.detail

        ladder = CapabilityLadder(app.registry)
        level, reason = ladder._target(now, market_open=True, kill_switch=False,
                                       has_unpriceable_position=False)
        assert level == Level.L2_DEFENSIVE, (level, reason)
        assert reason != "all observed sources healthy", reason
    finally:
        app.close()


# --------------------------------------------------------------------- C2
def test_a_no_book_minute_opened_a_position():
    """C2: a refused chain (`fetch_chain` returns `None`) must never reach
    the proposer, and the refusal must name 'no chain snapshot this cycle'.

    Mutation: dropping `or snapshot is None` from the entry gate at
    engine.py (`Engine.tick`) makes this fail by calling `propose` anyway."""
    from tbot.risk.portfolio import Portfolio
    from tests.test_exits_and_marks import NOW, _engine

    calls: list[int] = []

    def spy_propose(*a, **k):
        calls.append(1)
        return []

    eng = _engine(Portfolio(starting_cash=500.0), None, propose=spy_propose)
    result = eng.tick(NOW)
    assert not calls, "propose was called on a cycle with no chain snapshot"
    assert any("no chain snapshot this cycle" in e for e in result.errors), (
        result.errors)


# --------------------------------------------------------------------- C3
def test_a_no_book_minute_took_away_an_exit(tmp_path, monkeypatch):
    """C3: `get_held_quotes` (app.py) must never gain an age ceiling.
    Design D1/F10: freshness may only ever ADD an exit, never remove one --
    refusing to act on a stale mark cost -$54,470 over 139,000 replayed
    positions. A held position's exit quote must survive an outage of any
    length.

    Mutation: making `get_held_quotes` drop a contract from `latest["recent"]`
    once it is older than some bound makes this fail."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"), quotes_source=_FakeReader())
    try:
        occ = "TSLA260925C00370000"
        # The snapshot's own `ingest_ts` is set relative to the REAL wall
        # clock, not the simulated `now` passed to `fetch_chain` below: a
        # ceiling added to `get_held_quotes` (it takes no `now` at all today)
        # could only ever be implemented against `datetime.now()`, so that is
        # what this proves against.
        real_now = dt.datetime.now(dt.UTC)
        old_ingest = real_now - dt.timedelta(minutes=45)
        now0 = old_ingest
        snap = ChainSnapshot(source=WEBULL_CHAIN_SOURCE_NAME, snapshot_ts=now0,
                             ingest_ts=old_ingest, spot=372.8, quotes=[_quote(occ)],
                             publisher_stamped=True, assumed_delay_s=0.0)
        good = ChainSelection(
            snapshot=snap, chosen=WEBULL_CHAIN_SOURCE_NAME, quality=0.9,
            attempts=[ChainAttempt(name=WEBULL_CHAIN_SOURCE_NAME, ok=True,
                                   contracts=1, quotable=1, quality=0.9,
                                   age_s=1.0, age_measured=True)])
        monkeypatch.setattr(app.dashboard.chain_router, "fetch", lambda now_: good)
        published = app.engine.fetch_chain(now0)
        assert published is not None

        # A long outage: refused every cycle, well past any plausible bound.
        refused = ChainSelection(
            snapshot=None, chosen=None, quality=0.0,
            attempts=[ChainAttempt(name=WEBULL_CHAIN_SOURCE_NAME, ok=False,
                                   error="no data")])
        monkeypatch.setattr(app.dashboard.chain_router, "fetch",
                            lambda now_: refused)
        far = now0 + dt.timedelta(minutes=45)
        assert app.engine.fetch_chain(far) is None

        held = app.engine.held_quotes([occ])
        assert occ in held, (
            f"a no-book minute took the exit's own quote away: held={held}")
        assert held[occ].occ_symbol == occ
    finally:
        app.close()


# --------------------------------------------------------------------- C4
def test_a_breaker_open_outage_held_the_desk_at_full_level(tmp_path):
    """C4: a breaker-open outage (`SourceNotDue` every cycle -- nothing is
    recorded, design outcome D) must still move the ladder off L4 purely
    from the clock, at `WEBULL_CHAIN_EXPECTED_GAP_S`'s cadence: L3 past 2x
    (120s), L2 past 5x (300s).

    Mutation: registering `webull_chain` with the old `expected_gap_s=900`
    sandbox cadence makes this fail -- the desk would read L4 the whole way
    through both checks."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"), quotes_source=_FakeReader())
    try:
        t0 = dt.datetime(2026, 9, 28, 14, 30, tzinfo=dt.UTC)  # Monday, mid-session
        health = app.registry.sources[WEBULL_CHAIN_SOURCE_NAME]
        health.record_success(t0, content_ts=t0)
        ladder = CapabilityLadder(app.registry)

        under = t0 + dt.timedelta(seconds=100)
        level, reason = ladder._target(under, market_open=True, kill_switch=False,
                                       has_unpriceable_position=False)
        assert level == Level.L4_FULL, (under, level, reason)

        past_2x = t0 + dt.timedelta(seconds=2 * WEBULL_CHAIN_EXPECTED_GAP_S + 10)
        level, reason = ladder._target(past_2x, market_open=True, kill_switch=False,
                                       has_unpriceable_position=False)
        assert level == Level.L3_REDUCED, (past_2x, level, reason)

        past_5x = t0 + dt.timedelta(seconds=5 * WEBULL_CHAIN_EXPECTED_GAP_S + 10)
        level, reason = ladder._target(past_5x, market_open=True, kill_switch=False,
                                       has_unpriceable_position=False)
        assert level == Level.L2_DEFENSIVE, (past_5x, level, reason)
    finally:
        app.close()


# --------------------------------------------------------------------- C5
def test_three_refused_cycles_left_the_desk_open(tmp_path):
    """C5: three consecutive refused (not skipped) cycles must make the only
    chain source DEAD and pin the ladder at L2, whatever the content age.

    Mutation: a health threshold of 4 instead of 3, or a refused cycle
    recorded as a skip rather than a failure, makes this fail."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"), quotes_source=_FakeReader())
    try:
        t0 = dt.datetime(2026, 9, 28, 14, 30, tzinfo=dt.UTC)
        health = app.registry.sources[WEBULL_CHAIN_SOURCE_NAME]
        health.record_success(t0, content_ts=t0)
        for i in range(3):
            health.record_failure(t0 + dt.timedelta(seconds=i + 1), "no data")

        ladder = CapabilityLadder(app.registry)
        level, reason = ladder._target(
            t0 + dt.timedelta(seconds=3), market_open=True, kill_switch=False,
            has_unpriceable_position=False)
        assert level == Level.L2_DEFENSIVE, (level, reason)
    finally:
        app.close()


# --------------------------------------------------------------------- C6
def test_the_refusal_reason_never_reached_the_board(tmp_path, monkeypatch):
    """C6: `/api/health`'s `webull_chain.detail` must carry the BUILDER's own
    refusal reason ("hot coverage N% (a/b)"), not the router's generic
    constant.

    Mutation: recording `attempt.error` ("no data") unconditionally, instead
    of preferring `webull_chain_builder.last_refusal`, makes this fail."""
    import tbot.app as app_module

    class _RefusingBuilder:
        def __init__(self, *a, **k):
            self.last_refusal: str | None = None

        def fetch(self, now):
            self.last_refusal = "hot coverage 31% (200/640)"
            return None

    monkeypatch.setattr(app_module, "WebullChainBuilder", _RefusingBuilder)
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"), quotes_source=_FakeReader())
    try:
        now = dt.datetime(2026, 9, 28, 14, 30, tzinfo=dt.UTC)
        snap = app.engine.fetch_chain(now)
        assert snap is None
        health = app.registry.sources[WEBULL_CHAIN_SOURCE_NAME]
        assert "hot coverage 31%" in health.detail, health.detail
    finally:
        app.close()


# --------------------------------------------------------------------- C7
def test_a_leftover_cboe_standby_switch_still_built_a_chain_source(tmp_path):
    """C7: with `TBOT_STANDBY_CBOE=1`, `TBOT_ALLOW_NASDAQ=1` and
    `TBOT_ALLOW_YAHOO=1` all set, the fetchers must be exactly
    `["webull_chain"]`, no removed name may appear in the registry, and there
    must be one ignore WARNING for each of the two REMOVED switches
    (`TBOT_ALLOW_YAHOO` is not removed -- it still gates the Yahoo bar
    fallback -- so it must log no such warning).

    Mutation: reinstating `_cboe` behind `TBOT_STANDBY_CBOE` makes this fail."""
    app, said = _logged_during(lambda: build(_env(
        tmp_path, TBOT_STANDBY_CBOE="1", TBOT_ALLOW_NASDAQ="1",
        TBOT_ALLOW_YAHOO="1")))
    try:
        names = [name for name, _ in app.dashboard.chain_router.fetchers]
        assert names == [WEBULL_CHAIN_SOURCE_NAME], names
        for removed in ("cboe_delayed", "nasdaq_chain", "yahoo_chain"):
            assert removed not in app.registry.sources, removed

        msg = " ".join(said)
        assert msg.count("TBOT_STANDBY_CBOE") == 1, said
        assert msg.count("TBOT_ALLOW_NASDAQ") == 1, said
        assert "TBOT_ALLOW_YAHOO" not in msg, (
            "TBOT_ALLOW_YAHOO still gates the Yahoo bar fallback; it must "
            f"not be reported as an ignored, removed switch: {said}")
    finally:
        app.close()


# --------------------------------------------------------------------- C8
def test_the_bar_fallback_lost_its_yahoo_permission_with_the_chain_spec(
        tmp_path, monkeypatch):
    """C8: `bars_allowed` must equal the FROZEN `sources.YAHOO_ALLOWED`,
    never a live re-read of `_yahoo_allowed()`, which would arm bars from a
    host whose robots.txt is a blanket disallow while every other reader of
    the same decision says disabled.

    Mutation: reading `_yahoo_allowed()` live (after `load_dotenv`) instead
    of the frozen import-time constant makes this fail, because it would
    follow this test's `setenv` instead of staying at the frozen value."""
    import tbot.app as app_module

    frozen = app_module.YAHOO_ALLOWED
    # The opposite of the frozen value: if `bars_allowed` re-read the
    # environment live, it would now see the opposite decision.
    monkeypatch.setenv("TBOT_ALLOW_YAHOO", "0" if frozen else "1")
    monkeypatch.setattr(app_module.StockAnalysisIntradayClient, "fetch",
                        lambda self, *a, **k: None)
    monkeypatch.setattr(app_module.StockAnalysisBarClient, "closes",
                        lambda self, *a, **k: [])
    calls: list[int] = []
    monkeypatch.setattr(
        app_module.YahooBarClient, "fetch",
        lambda self, *a, **k: (calls.append(1), None)[1])

    app = build(_env(tmp_path))
    try:
        app.dashboard.regime_reader()
        assert bool(calls) == frozen, (
            f"bars_allowed followed a live re-read of the environment "
            f"instead of the frozen sources.YAHOO_ALLOWED={frozen}: Yahoo "
            f"bars called={bool(calls)}")
    finally:
        app.close()


# --------------------------------------------------------------------- C9
def test_the_only_option_source_was_judged_on_a_fifteen_minute_cadence(tmp_path):
    """C9: `webull_chain` must be registered critical, with
    `expected_gap_s == WEBULL_CHAIN_EXPECTED_GAP_S`, alone in `CHAIN_GROUP`.

    Mutation: the old hardcoded `900.0` makes this fail. A `group=None`
    registration also leaves `group_members(...) == []` (the check that was
    here before), so that assertion alone cannot tell "alone in CHAIN_GROUP"
    from "not grouped at all" -- `health.group` must be pinned too."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"), quotes_source=_FakeReader())
    try:
        health = app.registry.sources[WEBULL_CHAIN_SOURCE_NAME]
        assert health.critical is True
        assert health.expected_gap_s == WEBULL_CHAIN_EXPECTED_GAP_S, (
            health.expected_gap_s)
        assert health.group == CHAIN_GROUP, health.group
        assert app.registry.group_members(WEBULL_CHAIN_SOURCE_NAME) == []
    finally:
        app.close()


# -------------------------------------------------------------------- C10
def test_a_recovered_book_reopened_the_desk_in_one_cycle(tmp_path):
    """C10: after an outage, L4 must return only on the SECOND consecutive
    good cycle, never the first -- `CapabilityLadder`'s own upgrade
    confirmation, wired unchanged from `app.py`'s
    `ladder=CapabilityLadder(registry)` call.

    Mutation: passing `upgrade_confirmations=1` at that call site makes this
    fail by reopening on the very first good reading."""
    app = build(_env(tmp_path, TBOT_WEBULL_CHAIN="1"), quotes_source=_FakeReader())
    try:
        t0 = dt.datetime(2026, 9, 28, 14, 30, tzinfo=dt.UTC)
        health = app.registry.sources[WEBULL_CHAIN_SOURCE_NAME]
        ladder = app.engine.ladder

        # Warm up to L4 first: from the ladder's initial L0_HALTED, moving to
        # ANY better level is itself an "upgrade" needing confirmation, so two
        # healthy reads are needed before the outage below is a genuine
        # DOWNGRADE (which applies at once, unlike the recovery this test is
        # really about).
        health.record_success(t0 - dt.timedelta(minutes=2),
                              content_ts=t0 - dt.timedelta(minutes=2))
        ladder.evaluate(t0 - dt.timedelta(minutes=2), market_open=True)
        warm = ladder.evaluate(t0 - dt.timedelta(minutes=1), market_open=True)
        assert warm == Level.L4_FULL, warm

        # Outage: pure clock staleness past the DEAD horizon (5x
        # WEBULL_CHAIN_EXPECTED_GAP_S), with no `record_failure` calls at all
        # -- design outcome D, a breaker-open/not-due cycle records nothing.
        # This is a genuine DOWNGRADE from L4, so it applies at once, and it
        # leaves the error-rate counters untouched for the recovery below.
        stale = t0 + dt.timedelta(seconds=5 * WEBULL_CHAIN_EXPECTED_GAP_S + 10)
        level = ladder.evaluate(stale, market_open=True)
        assert level == Level.L2_DEFENSIVE, level

        # Recovery: a good book arrives.
        good = t0 + dt.timedelta(minutes=10)
        health.record_success(good, content_ts=good)
        level1 = ladder.evaluate(good, market_open=True)
        assert level1 != Level.L4_FULL, (
            "the desk reopened on the very first good cycle after an "
            "outage, skipping the upgrade confirmation")

        good2 = good + dt.timedelta(seconds=60)
        health.record_success(good2, content_ts=good2)
        level2 = ladder.evaluate(good2, market_open=True)
        assert level2 == Level.L4_FULL, level2
    finally:
        app.close()


# -------------------------------------------------------------------- C11
def test_the_only_real_time_source_was_gated_on_a_delayed_feeds_twenty_minutes(
        tmp_path):
    """C11: the D3 clamp. A settings ROW (not merely the shipped default) of
    1200s must yield an effective `max_chain_staleness_s` of 300, with
    EXACTLY one boot WARNING naming the lowered value; an overlay of 120 must
    stay at 120 (the clamp only ever lowers); `WEBULL_ENTRY_MAX_AGE_S` must be
    at most `5 * WEBULL_CHAIN_EXPECTED_GAP_S` (the ladder's own DEAD
    horizon); and an order intent quoted 301s old must fail R9 in the built
    app.

    Mutation: removing the clamp fails the first two assertions. Applying the
    clamp BEFORE `apply_overlay` (so a settings row overrides it again) also
    fails them -- but only when a real settings row is present. The shipped
    default of 1200 (`config.DEFAULTS`) is not enough to catch that mutant:
    with no row, `apply_overlay` has nothing to restore, so "clamped before
    the overlay" and "clamped after" produce the same number and this test
    could not tell them apart. Design F21: this host's 1200 comes from a
    seeded row in `config_cache.json`, and a row beats a default -- that is
    exactly the case the clamp's placement exists to protect, so the test
    must build one."""
    assert WEBULL_ENTRY_MAX_AGE_S <= 5 * WEBULL_CHAIN_EXPECTED_GAP_S

    # A real settings row (design F21), not the shipped default: `_from_cache`
    # reads this before `apply_overlay` runs, so only a clamp placed AFTER the
    # overlay can still lower it.
    (tmp_path / "config_cache.json").write_text(
        '{"max_chain_staleness_s": 1200}')

    app, said = _logged_during(lambda: build(_env(tmp_path)))
    try:
        assert any("settings loaded from local cache" in m for m in said), said
        assert app.config["max_chain_staleness_s"] == pytest.approx(
            WEBULL_ENTRY_MAX_AGE_S)
        clamp_lines = [m for m in said if "max_chain_staleness_s clamped" in m]
        assert len(clamp_lines) == 1, said
        assert "1200" in clamp_lines[0] and "300" in clamp_lines[0], clamp_lines
    finally:
        app.close()

    app2, said2 = _logged_during(
        lambda: build(_env(tmp_path, TBOT_MAX_CHAIN_STALENESS_S="120")))
    try:
        assert app2.config["max_chain_staleness_s"] == pytest.approx(120.0)
        assert not any("max_chain_staleness_s clamped" in m for m in said2), said2
    finally:
        app2.close()

    # R9, in the built app: an order intent quoted 301s old must fail.
    app3 = build(_env(tmp_path))
    try:
        now = dt.datetime(2026, 9, 28, 14, 30, tzinfo=dt.UTC)
        intent = OrderIntent(
            legs=[Leg(quote=quote(), side=Side.BUY)], quantity=1,
            limit_price=1.42, submitted_at=now, profit_target=1000.0,
            quote_age_s=301.0, underlying_age_s=0.0)
        rc = RuleContext(account=account(), config=app3.config, now=now,
                         asof=now.date())
        verdict = r9_quote_freshness(intent, rc)
        assert not verdict.passed, verdict
    finally:
        app3.close()
