"""The whole pipeline, in one pass, with nothing mocked but the network.

Every other test here checks a unit. This one checks that the units are
*connected*, which is the failure this repository keeps having: the reflection
log had no writer, the calibrator had no caller, gamma exposure was computed
only for the dashboard, and the proposer received news clusters and ignored
them. Every one of those had passing unit tests.

So this walks the full path — ingest, decide, buy, exit, learn, display — and
asserts at each seam that what one stage produced is what the next stage read.
"""
import datetime as dt

import pytest

from tbot.app import build
from tbot.data.news import EventClass, NewsCluster, NewsItem
from tests.conftest import SNAP_INGEST

# Aligned to the captured fixture (2026-09-03 13:48 UTC), mid-session Eastern.
# A NOW on a later date would make every contract in the fixture expired, and the
# test would then pass by skipping rather than by working.
NOW = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)


@pytest.fixture()
def tradeable_chain():
    """A small chain built to be tradeable, rather than a captured one.

    The real 2026-09-03 capture produces no fill under the current rules — the
    $150 per-contract cap, the 0.08-0.65 delta band and R3's liquidity gate
    leave nothing that clears 75% that day — which is an honest fact about that
    session and useless as an end-to-end fixture, because the test would pass by
    doing nothing.

    So this is deliberately constructed: liquid, affordable, inside the delta
    band, with a tight spread. It proves the wiring, not the strategy.
    """
    from tbot.data.chain import ChainSnapshot, OptionQuote

    spot = 372.81
    quotes = []
    for strike, right, bid, ask, delta in (
        (390.0, "C", 1.20, 1.24, 0.22),
        (395.0, "C", 0.90, 0.93, 0.17),
        (400.0, "C", 0.70, 0.72, 0.13),
        (355.0, "P", 1.10, 1.14, -0.20),
        (350.0, "P", 0.85, 0.88, -0.16),
    ):
        quotes.append(OptionQuote(
            occ_symbol=f"TSLA260911{right}{int(strike * 1000):08d}", root="TSLA",
            expiry=dt.date(2026, 9, 11), right=right, strike=strike,
            bid=bid, ask=ask, bid_size=50, ask_size=50, last=(bid + ask) / 2,
            # Volume above open interest is the public unusual-activity rule
            # (vol/OI >= 1.25). Below it the flow factor is 0.70, which caps the
            # whole product at 68% and nothing can ever clear the 75% threshold.
            volume=12000, open_interest=9000, iv=0.44, delta=delta,
            gamma=0.012, theta=-0.06, vega=0.18,
        ))
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=SNAP_INGEST,
                         ingest_ts=SNAP_INGEST, spot=spot, quotes=quotes,
                         publisher_stamped=True)


@pytest.fixture()
def app(tmp_path, tradeable_chain, monkeypatch, offline_world):
    snapshot = tradeable_chain
    """A whole application with the network replaced, and nothing else.

    ``offline_world`` is what makes that true of the quote reader: the built
    application's reader dials stockanalysis.com from inside ``run_once``, and
    sixteen tests here did, passing because a failed request reads as an outage.
    """
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false"})
    a.engine.fetch_chain = lambda now: snapshot
    a.engine.fetch_news = lambda now: []
    a.engine.marks = lambda: {q.occ_symbol: q.mid for q in snapshot.quotable()}
    a.engine.reconciled = True
    # No live market data. The regime reader fetches bars from Yahoo on every
    # cycle, so without this the test's result depends on what TSLA happens to
    # be doing right now: a bearish fixture was being vetoed by today's rising
    # momentum. A test that consults the live market is not a test.
    a.dashboard.regime_reader = None
    a.dashboard.regime = None
    # No realised-volatility baseline, so every expiry reads UNKNOWN and the
    # volatility factor is neutral at 1.0. A synthetic price series would have
    # its own variance, and an unrealistically calm one makes every option look
    # rich and silently cuts 30% off the score.
    a.dashboard.daily_closes = []

    # The capability ladder starts at L0_HALTED and requires two consecutive
    # confirmations before it will upgrade, so the bot cannot trade on its first
    # cycle after a start. That is deliberate — health is confirmed before risk
    # is taken — but it means a one-tick test would pass by never trading.
    for i in range(3):
        a.engine.tick(NOW - dt.timedelta(minutes=3 - i))
    yield a
    a.close()


def _cluster(event_class, title, at=None):
    """A four-source cluster, timestamped against the snapshot's own clock.

    The story is bullish because the captured fixture's own flow is 91% calls.
    A bearish story on it correctly fails to clear the threshold — the flow
    factor disagrees — and a test built on that would be asserting that the
    system does nothing.

    The proposer takes its `now` from `snapshot.ingest_ts`, not from the engine's
    tick time, so news published later than the snapshot is news from the
    proposer's future and scores as though it had not happened yet.
    """
    ts = at or SNAP_INGEST
    return NewsCluster(
        cluster_id="e2e", event_class=event_class,
        items=[NewsItem(news_id=f"e{i}", source=s, title=title,
                        published_ts=ts, origin_domain=f"{s}.com")
               for i, s in enumerate(
                   ("sec_edgar", "cnbc", "marketwatch", "reuters_business"))])


def _drive(app, monkeypatch, cluster):
    import tbot.engine as engine_mod
    monkeypatch.setattr(engine_mod, "cluster_items", lambda items: [cluster])


# ----------------------------------------------------- ingest reaches decision
def test_a_cycle_runs_the_whole_pipeline_without_raising(app):
    """A cycle never raises, whatever fails inside it."""
    result = app.run_once(NOW)
    assert isinstance(result.summary(), str)
    assert result.chain_contracts > 0


def test_the_chain_snapshot_reaches_the_dashboard(app):
    app.run_once(NOW)
    assert app.dashboard.snapshot is not None
    assert app.dashboard.snapshot.spot > 0


def test_market_structure_history_is_written_every_cycle(app):
    """gex_levels and chain_summary had no writer at all, so nothing could ever
    be learned about gamma or flow."""
    import sqlite3

    app.run_once(NOW)
    conn = sqlite3.connect(app.config["sqlite_path"])
    try:
        assert conn.execute("SELECT COUNT(*) FROM chain_summary").fetchone()[0] >= 1
        assert conn.execute("SELECT COUNT(*) FROM gex_levels").fetchone()[0] >= 1
    finally:
        conn.close()


# --------------------------------------------------------- decision uses all
def test_a_strong_story_produces_an_order_carrying_every_factor(app, monkeypatch):
    _drive(app, monkeypatch, _cluster(
        EventClass.ANALYST_RATING,
        "Morgan Stanley upgrades Tesla, raises price target to $500"))
    result = app.run_once(NOW)
    assert result.orders, "the tradeable_chain fixture is built to trade"
    meta = result.orders[0].intent.meta
    assert set(meta["factors"]) == {"news", "flow", "precedent", "chart", "data"}
    assert meta["confidence"] >= 0.75
    assert meta["event_class"]


def test_no_news_does_not_produce_a_news_driven_order(app):
    """News stopped being a hard gate, but silence is still not a reason to buy."""
    result = app.run_once(NOW)
    for order in result.orders:
        assert order.intent.meta.get("confidence", 0) >= 0.75


# --------------------------------------------------------------- exits close
def test_a_position_is_eventually_closed_rather_than_held_to_zero(app, monkeypatch):
    """The engine only ever bought. Every position rode to expiry, and since the
    affordable universe is entirely out of the money, expiry means zero."""
    _drive(app, monkeypatch, _cluster(
        EventClass.ANALYST_RATING,
        "Morgan Stanley upgrades Tesla, raises price target to $500"))
    app.run_once(NOW)
    opened = len(app.engine.portfolio.open_positions)
    assert opened, "the tradeable_chain fixture is built to open a position"

    import tbot.engine as engine_mod
    monkeypatch.setattr(engine_mod, "cluster_items", lambda items: [])
    result = app.run_once(NOW + dt.timedelta(hours=3))
    assert result.exits, "a position held past its window must be closed"
    assert len(app.engine.portfolio.open_positions) < opened


def test_exits_are_attempted_even_when_the_bot_may_not_open(app, monkeypatch):
    """`may_open` gates new risk. Closing *reduces* risk, so it is gated on
    `may_close`. A bot that loses a feed and can therefore no longer sell what
    it holds has the failure exactly backwards."""
    from tbot.ops.health import Level

    _drive(app, monkeypatch, _cluster(
        EventClass.ANALYST_RATING,
        "Morgan Stanley upgrades Tesla, raises price target to $500"))
    app.run_once(NOW)
    assert app.engine.portfolio.open_positions, \
        "the tradeable_chain fixture is built to open a position"

    monkeypatch.setattr(app.engine.ladder, "evaluate",
                        lambda *a, **k: Level.L2_DEFENSIVE)
    assert not Level.L2_DEFENSIVE.may_open
    assert Level.L2_DEFENSIVE.may_close
    result = app.run_once(NOW + dt.timedelta(hours=3))
    assert result.exits, "a degraded bot must still be able to close"


# ------------------------------------------------------------- learning loop
def test_a_fill_becomes_a_recorded_belief(app, monkeypatch):
    """Recorded before the outcome is known, which is the entire point."""
    _drive(app, monkeypatch, _cluster(
        EventClass.ANALYST_RATING,
        "Morgan Stanley upgrades Tesla, raises price target to $500"))
    result = app.run_once(NOW)
    filled = [o for o in result.orders if o.fills]
    assert filled, "the tradeable_chain fixture is built to fill"
    # A *fill* is the belief, not a submission. These counts were only ever
    # equal because the simulator filled every order it was handed; on this
    # fixture the 1.20/1.24 contract is proposed at 1.23 and rests, which is a
    # correct outcome and must not be recorded as a decision with an entry price.
    assert len(app.learning.reflections.pending) == len(filled)


def test_lessons_survive_a_restart(app, monkeypatch, tmp_path):
    _drive(app, monkeypatch, _cluster(
        EventClass.ANALYST_RATING,
        "Morgan Stanley upgrades Tesla, raises price target to $500"))
    app.run_once(NOW)
    app.run_once(NOW + dt.timedelta(hours=3))
    resolved = len(app.learning.reflections.resolved)
    assert resolved, "the tradeable_chain fixture is built to open and settle"
    app.close()

    revived = build({"TBOT_DATA_DIR": str(tmp_path)})
    try:
        assert len(revived.learning.reflections.resolved) == resolved
    finally:
        revived.close()


# ------------------------------------------------------------- the dashboard
def test_every_endpoint_answers_after_a_real_cycle(app):
    """A panel that renders from a stub is not connected to anything."""
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    app.run_once(NOW)
    client = TestClient(create_app(app.dashboard))
    for path in ("/api/status", "/api/account", "/api/positions", "/api/health",
                 "/api/market", "/api/news", "/api/contracts", "/api/signals",
                 "/api/confidence", "/api/learning", "/api/regime",
                 "/api/blockers", "/api/cycles", "/api/refusals",
                 "/api/shadow", "/api/router", "/api/resilience",
                 "/api/watchlist"):
        assert client.get(path).status_code == 200, path


def test_the_watchlist_reads_the_live_snapshot_not_a_stub(app):
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    app.run_once(NOW)
    body = TestClient(create_app(app.dashboard)).get("/api/watchlist").json()
    if not body.get("available"):
        pytest.skip(body.get("note", "watchlist unavailable on this fixture"))
    assert body["spot"] == pytest.approx(app.dashboard.snapshot.spot)
    for w in body["watches"]:
        assert w["direction"] in ("up", "down"), "confidence needs a direction"
        assert w["cost"] <= app.config["max_cost_per_contract"]


def test_the_dashboard_cannot_place_an_order(app):
    """An interface that can act on the bot is a second path to trading that
    bypasses the risk engine."""
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    client = TestClient(create_app(app.dashboard))
    routes = create_app(app.dashboard).routes
    pinned_write_paths = {"/api/long_term/council_proposals/{key}/apply",
                           "/api/long_term/council_proposals/{key}/dismiss",
                           "/api/manual_close/{occ_symbol}/request",
                           "/api/run_now_request"}
    for r in routes:
        methods = getattr(r, "methods", set()) or set()
        if r.path in pinned_write_paths:
            assert methods - {"GET", "HEAD", "OPTIONS"} == {"POST"}, f"{r.path} accepts {methods}"
            continue
        assert methods <= {"GET", "HEAD", "OPTIONS"}, f"{r.path} accepts {methods}"
    assert client.post("/api/status").status_code in (404, 405)


# ------------------------------------------- the seams cannot go silent
# The exit, degraded-close, learning and restart seams above all start from a
# position the tradeable fixture is built to open. They used to `pytest.skip`
# when nothing opened, so any change that stopped *this fixture* from trading
# turned five seam tests into five skips and a green file (measured: with the
# risk evaluation forced to refuse every intent, 5 SKIPPED, exit code 0). The
# one file that proves the pipeline is connected went silent exactly when the
# pipeline stopped. A fixture that is built to trade and does not is a failure.
_SEAMS_BUILT_ON_AN_OPEN_POSITION = (
    "test_a_strong_story_produces_an_order_carrying_every_factor",
    "test_a_position_is_eventually_closed_rather_than_held_to_zero",
    "test_exits_are_attempted_even_when_the_bot_may_not_open",
    "test_a_fill_becomes_a_recorded_belief",
    "test_lessons_survive_a_restart",
)


@pytest.mark.parametrize("seam", _SEAMS_BUILT_ON_AN_OPEN_POSITION)
def test_seam_tests_skip_instead_of_failing_when_the_fixture_opens_nothing(
        seam, app, monkeypatch, tmp_path):
    """Refuse every intent at the risk engine and each seam must FAIL.

    `pytest.skip` raises an OutcomeException, a BaseException rather than an
    AssertionError, so it is caught by name here: a seam that skips would
    otherwise make this guard skip as well, which is the defect it guards.
    """
    import inspect

    import tbot.engine as engine_mod
    from tbot.risk.rules import RiskDecision, Verdict

    monkeypatch.setattr(engine_mod, "evaluate", lambda intent, ctx, **k: RiskDecision(
        allowed=False, verdicts=[Verdict.fail("TEST", "every intent refused")]))

    fn = globals()[seam]
    available = {"app": app, "monkeypatch": monkeypatch, "tmp_path": tmp_path}
    kwargs = {p: available[p] for p in inspect.signature(fn).parameters}
    try:
        fn(**kwargs)
    except AssertionError:
        return
    except pytest.skip.Exception as e:
        pytest.fail(f"{seam} SKIPPED when the fixture opened nothing ({e.msg!r}); "
                    "a fixture built to trade that does not trade is a failure")
    pytest.fail(f"{seam} PASSED with every intent refused, so it is not "
                "exercising the seam it names")
