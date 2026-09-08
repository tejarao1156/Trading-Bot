"""Wiring, the proposer, and the safety defaults.

No network: every source is mocked, so this runs anywhere.
"""
import datetime as dt
import time

import httpx
import pytest
import respx

from tbot.app import _make_proposer, _print_status, build, main
from tbot.data.sources import CHAIN_SOURCES, NEWS_SOURCES
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla news</title><pubDate>Thu, 03 Sep 2026 13:45:00 GMT</pubDate>
<guid>g1</guid></item></channel></rss>"""


@pytest.fixture()
def app(tmp_path):
    env = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"}
    a = build(env)
    yield a
    a.close()


# ------------------------------------------------------------------ defaults
def test_dry_run_is_on_by_default(app):
    """Nothing is placed until the operator turns this off explicitly."""
    assert app.config["dry_run"] is True
    assert app.engine.dry_run is True


def test_google_news_stays_disabled_by_default():
    """Its robots.txt disallows crawling, so it is opt-in only."""
    assert not next(s for s in NEWS_SOURCES if s.name == "google_news").enabled


def test_cboe_is_enabled_by_operator_decision_and_switchable():
    """Enabled 2026-09-04 after a live comparison: Yahoo gave 52 usable quotes
    out of 1,005 while Cboe gave 4,516 out of 4,854, and Cboe publishes a real
    timestamp. The operator accepted the terms risk; the switch remains.
    """
    from tbot.config import load_config

    spec = next(s for s in CHAIN_SOURCES if s.name == "cboe_delayed")
    assert spec.enabled
    assert "TBOT_SOURCE_CBOE_ENABLED" in {
        k for k in load_config(env={}) if False
    } or "source_cboe_enabled" in load_config(env={})


def test_the_database_is_created_and_migrated(app, tmp_path):
    import sqlite3

    conn = sqlite3.connect(app.config["sqlite_path"])
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert "order_events" in names and "decision" in names


def test_every_source_is_registered_for_health(app):
    for spec in NEWS_SOURCES + CHAIN_SOURCES:
        assert spec.name in app.registry.sources


def test_starting_capital_matches_configuration(app):
    assert app.engine.portfolio.starting_cash == app.config["capital"]


# ------------------------------------------------------------------ proposer
def _strong_cluster(ts):
    """Four independent outlets on one story: the case that should trade."""
    from tbot.data.news import EventClass, NewsCluster, NewsItem

    return NewsCluster(
        cluster_id="c1",
        items=[NewsItem(news_id=f"n{i}", source=src,
                        title="Tesla recalls 200,000 Model Y over a brake defect",
                        published_ts=ts, origin_domain=f"{src}.com")
               for i, src in enumerate(
                   ("sec_edgar", "cnbc", "marketwatch", "reuters_business"))],
        event_class=EventClass.RECALL)


def _propose(snapshot, clusters, *, cfg=None):
    from tbot.config import load_config
    from tbot.web.api import DashboardState

    cfg = cfg or load_config(env={})
    return _make_proposer(cfg, DashboardState(config=cfg))(
        snapshot, clusters, CycleResult(
            at=dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET), level=Level.L4_FULL,
            market_open=True))


# ---------------------------------------------------- what makes it not trade
def test_no_news_means_no_trade(snapshot):
    """The bug this replaced: the engine filtered on liquidity alone.

    A liquid contract is not a reason to buy anything. Before this, the proposer
    received the news clusters and ignored them, so it would have traded with no
    view at all and produced a record that looked like a strategy.
    """
    assert _propose(snapshot, []) == []


def test_news_below_the_floor_means_no_trade(snapshot):
    """One blog is not corroboration."""
    from tbot.data.news import EventClass, NewsCluster, NewsItem

    ts = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    weak = NewsCluster(cluster_id="w", event_class=EventClass.UNCLASSIFIED,
                       items=[NewsItem(news_id="w1", source="unknown_blog",
                                       title="Tesla rumour", published_ts=ts,
                                       origin_domain="unknown.example")])
    assert _propose(snapshot, [weak]) == []


def test_an_empty_chain_produces_nothing(snapshot):
    import dataclasses

    assert _propose(dataclasses.replace(snapshot, quotes=[]),
                    [_strong_cluster(snapshot.snapshot_ts)]) == []


# ------------------------------------------------------- what it does trade
def test_the_proposer_respects_every_gate(snapshot):
    from tbot.config import load_config

    cfg = load_config(env={})
    intents = _propose(snapshot, [_strong_cluster(snapshot.snapshot_ts)], cfg=cfg)
    cap = min(cfg["capital"] * cfg["max_position_fraction"],
              cfg["max_cost_per_contract"])
    for i in intents:
        q = i.legs[0].quote
        assert q.is_standard
        assert q.mid >= cfg["min_premium"]
        assert q.spread_fraction <= cfg["max_spread_fraction"]
        assert q.open_interest >= cfg["min_open_interest"]
        assert q.ask * 100 <= cap
        assert cfg["single_leg_delta_min"] <= abs(q.delta) <= cfg["single_leg_delta_max"]


def test_every_intent_carries_the_factors_that_produced_it(snapshot):
    """A decision that cannot be explained afterwards cannot be learned from."""
    intents = _propose(snapshot, [_strong_cluster(snapshot.snapshot_ts)])
    for i in intents:
        f = i.meta["factors"]
        assert set(f) == {"news", "flow", "precedent", "chart", "data"}
        assert i.meta["confidence"] >= 0.75, "below the act threshold"
        assert i.meta["event_class"]
        assert i.meta["repriced"], "the model value it accepted"


def test_the_proposer_sets_a_target_from_measured_friction(snapshot):
    from tbot.config import load_config

    cfg = load_config(env={})
    for i in _propose(snapshot, [_strong_cluster(snapshot.snapshot_ts)], cfg=cfg):
        assert i.profit_target >= (
            i.round_trip_friction() * cfg["target_friction_multiple"] - 1e-6)


def test_the_proposer_orders_by_cheapest_friction(snapshot):
    """The daily budget is finite, so what is considered first gets it."""
    frictions = [i.round_trip_friction()
                 for i in _propose(snapshot, [_strong_cluster(snapshot.snapshot_ts)])]
    assert frictions == sorted(frictions)


def test_affordability_is_decided_before_ranking_not_after(snapshot):
    """The bug that stopped every trade for a full session.

    Ranking first and filtering second put the best-scoring contracts, all of
    them near the money at $300-500 on a $356 underlying, at the top of a list
    the $150 cap then rejected entirely. Twenty-three affordable contracts in
    the delta band were never examined. Everything ranked must be buyable.
    """
    from tbot.config import load_config

    cfg = load_config(env={})
    cap = min(cfg["capital"] * cfg["max_position_fraction"],
              cfg["max_cost_per_contract"])
    intents = _propose(snapshot, [_strong_cluster(snapshot.snapshot_ts)], cfg=cfg)
    assert all(i.legs[0].quote.ask * 100 <= cap for i in intents)


# --------------------------------------------------------------------- loop
@respx.mock
def test_a_single_cycle_runs_with_every_feed_mocked(app):
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    result = app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))
    assert isinstance(result.summary(), str)


@respx.mock
def test_a_cycle_survives_every_feed_failing(app):
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(503))
    result = app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))
    assert result is not None, "a total ingest failure must not stop the cycle"


@respx.mock
def test_the_loop_stops_after_the_requested_cycles(app):
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    app.config["cycle_seconds"] = 0
    results = app.run(max_cycles=2)
    assert len(results) == 2


@respx.mock
def test_a_stop_request_ends_the_loop_cleanly(app):
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    app.config["cycle_seconds"] = 0
    app.request_stop()
    assert app.run(max_cycles=5) == []


# ---------------------------------------------------------------------- cli
def test_status_prints_the_operating_configuration(app, capsys):
    _print_status(app)
    out = capsys.readouterr().out
    assert "TSLA" in out
    assert "dry run" in out
    assert "friction budget" in out
    assert "disabled google_news" in out


def test_the_cli_status_command_exits_zero(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    assert main(["--status"]) == 0
    assert "Trading-Bot status" in capsys.readouterr().out


# ------------------------------------------------------ stop, and come back
def test_a_stop_inside_the_loop_restart_window_is_not_silently_cancelled(app):
    """``request_stop_loop`` shared ``_stop`` with ``request_stop`` and had a
    thread clear it half a second later.

    A SIGTERM landing in that window was therefore undone: the signal handler
    set the flag, the timer thread cleared it, the loop went on trading, and
    because nothing raised there was nothing in the log to say the operator's
    stop had been thrown away. The window opens every time the watchdog forces
    a restart, which is exactly when an operator is most likely to be reaching
    for the kill.
    """
    app.request_stop_loop()          # the watchdog asking the loop to come back
    app.request_stop()               # SIGTERM, inside the window
    time.sleep(0.7)                  # longer than the window ever was

    assert app._stop is True, "a shutdown, once asked for, is never withdrawn"
    app.config["cycle_seconds"] = 0
    assert app.run(max_cycles=5) == [], "and the loop must not run again"


def test_a_stop_also_stops_the_supervisor_that_would_restart_the_loop(app):
    """Found by running the fix above against live feeds.

    Once the stop flag stops being cleared, ``run`` returns as soon as it is
    asked to -- and the supervisor exists to restart anything that returns. A
    20-second live run produced 26 restarts of a loop that had been told to shut
    down, one per backoff, and every one of them would have gone on for as long
    as the process lived. The old behaviour hid it: the flag was withdrawn and
    the loop simply kept trading.
    """
    from tbot.ops.supervisor import Supervisor

    app.config["cycle_seconds"] = 0
    app.supervisor = Supervisor(run=lambda: app.run(max_cycles=1),
                                sleep=lambda _s: None, max_restarts=5)
    app.request_stop()

    assert app.supervisor.stop_requested is True
    assert app.supervisor.supervise() == 0, \
        "a loop that was told to stop must not be restarted"


def test_asking_the_loop_to_come_back_is_not_asking_the_process_to_stop(app):
    """The two requests mean opposite things and must not share a flag.

    ``_stop`` is also what the watchdog thread and the supervisor read to decide
    whether the process is shutting down, so a restart request that raised it
    told every one of them the wrong thing for half a second.
    """
    app.request_stop_loop()
    assert app._stop is False


@respx.mock
def test_a_restart_request_is_consumed_by_the_loop_it_was_aimed_at(app):
    """The flag is cleared by the loop that acts on it, not by a timer.

    A timer that cleared it 0.5s later could clear it before the loop noticed --
    a stuck cycle is the case the watchdog exists for, and a stuck cycle is
    precisely the one that cannot check a flag within half a second -- so the
    forced restart was dropped and the stall went on.
    """
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    app.config["cycle_seconds"] = 0
    app.request_stop_loop()

    assert app.run(max_cycles=3) == [], "the request breaks the loop"
    assert app._restart_loop is False, "and is spent, so the next run proceeds"
    assert len(app.run(max_cycles=1)) == 1


# ------------------------------------- the lab must be able to close a book
def test_the_lab_still_sees_the_market_inside_the_flatten_window(app,
                                                                monkeypatch):
    """The lab's data source was a side effect of the desk's proposer.

    ``Engine.tick`` returns before ``propose`` inside the session-end flatten
    window, and ``propose`` is the only thing that publishes ``market_view``.
    ``_run_lab`` reads that view and returns when there is none -- so for the
    last twenty minutes of every session no book ran at all.

    Those are the only twenty minutes in which a book can fire ``SESSION_END``.
    Every lab position would therefore be carried overnight, in books whose own
    rule is "never hold this universe overnight", and every trade the two-week
    run recorded would carry an overnight gap its rules forbid. Nothing raised:
    the lab simply had nothing to do, once a day, silently.

    The same gap opens below ``may_open`` -- L2_DEFENSIVE has a chain and
    ``may_close`` but never proposes -- which is the standing rule the wrong way
    round: closing is how risk is reduced, so it is never gated on the
    permission to take new risk.
    """
    import datetime as dt

    from tbot.market_calendar import ET

    ran: list = []
    app.lab = type("L", (), {"run_cycle": lambda self, view, now=None:
                             ran.append(view)})()
    app.engine.last_snapshot = _chain_for_lab()
    app.engine.last_clusters = []
    # Mid-session with a chain in hand: the desk is at full capability and is
    # refusing to open only because of the clock.
    app.engine.ladder._level = Level.L4_FULL

    # 15:50 ET: inside the 20-minute flatten window, where the desk proposes
    # nothing and the books must still be able to sell.
    at = dt.datetime(2026, 9, 8, 15, 50, tzinfo=ET)
    app._run_lab(at)

    assert ran, "no book ran on the one cycle that can close a position"
    assert ran[0].snapshot is app.engine.last_snapshot


def test_the_lab_never_runs_the_same_view_twice(app):
    """A repeat would date the decision to a market that has moved on."""
    import datetime as dt

    from tbot.market_calendar import ET

    ran: list = []
    app.lab = type("L", (), {"run_cycle": lambda self, view, now=None:
                             ran.append(view)})()
    app.engine.last_snapshot = _chain_for_lab()
    app.engine.last_clusters = []
    app.engine.ladder._level = Level.L4_FULL
    at = dt.datetime(2026, 9, 8, 15, 50, tzinfo=ET)

    app._run_lab(at)
    app._run_lab(at)      # same snapshot, same instant

    assert len(ran) == 1


def _chain_for_lab():
    """One tradeable chain, built rather than captured.

    The end-to-end capture yields nothing tradeable under the current rules, so
    a lab test on it would pass by doing nothing.
    """
    import datetime as dt

    from tbot.data.chain import ChainSnapshot, OptionQuote
    from tbot.market_calendar import ET

    ts = dt.datetime(2026, 9, 8, 15, 50, tzinfo=ET)
    expiry = dt.date(2026, 9, 18)
    quotes = [
        OptionQuote(
            occ_symbol=f"TSLA260918{r}00{int(k * 1000):06d}", root="TSLA",
            expiry=expiry, right=r, strike=k, bid=3.00, ask=3.05,
            bid_size=50, ask_size=50, last=3.02, volume=9000.0,
            open_interest=2000.0, iv=0.44,
            delta=0.45 if r == "C" else -0.45,
            gamma=0.010, theta=-0.20, vega=0.20)
        for r, k in (("C", 360.0), ("P", 352.5))
    ]
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=ts, ingest_ts=ts,
                         spot=356.55, quotes=quotes, publisher_stamped=True)


def test_the_proposer_reads_only_fields_the_dashboard_state_declares(app):
    """The Opening Drive read `state.intraday`, which did not exist.

    That is an AttributeError raised inside `propose` on every cycle. `tick`
    catches it -- a cycle never raises, deliberately -- and records one line in
    `result.errors`, so the desk proposed nothing while the dashboard went on
    reporting a healthy L4 with a fresh chain and 485 news items. 26 consecutive
    live cycles were lost to it, and nothing in the suite, the log level or the
    status endpoint said anything was wrong.

    The whole class of defect is "the proposer reaches for a field the state
    does not have", so the test is against the class rather than the one field:
    every attribute the proposer reads off `DashboardState` must be declared on
    it.
    """
    import ast
    import pathlib

    import tbot.app
    from tbot.web.api import DashboardState

    # The whole module, not one function: the field that broke this was read by
    # `_opening_drive_intents`, which `propose` calls, so a test that looked
    # only at the proposer's own source found nothing and passed.
    tree = ast.parse(pathlib.Path(tbot.app.__file__).read_text())
    reads = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in ("state", "dashboard")
        and not isinstance(node.ctx, ast.Store)
    }
    declared = set(DashboardState.__dataclass_fields__) | {
        n for n in dir(DashboardState) if not n.startswith("__")}
    missing = sorted(reads - declared)
    assert not missing, (
        f"app.py reads {missing} off DashboardState, which does not declare "
        f"them; propose() raises on every cycle and the failure is recorded "
        f"rather than raised")


def test_the_drive_reads_no_series_rather_than_a_stale_one(app):
    """`intraday` is cleared on exactly the paths that make the chart absent.

    A confident number computed from old bars is worse than no number, and the
    drive measures a move from the official open: bars past the staleness bound
    would have it reading a move the market has already given back.
    """
    from tbot.web.api import DashboardState

    assert DashboardState().intraday is None, \
        "absent, not an empty series that reads as 'no move'"
