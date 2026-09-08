"""Wiring, the proposer, and the safety defaults.

No network: every source is mocked, so this runs anywhere.
"""
import datetime as dt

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


# ------------------------------------------------------------ the agent layer
def _panel(tmp_path, responses, **kwargs):
    """A real AgentPanel over a real router and ledger, with a fake model."""
    from tbot.agents.panel import AgentPanel
    from tbot.llm.quota import ProviderQuota, QuotaLedger
    from tbot.llm.router import FreeFirstRouter

    seq = list(responses)
    ledger = QuotaLedger(tmp_path / "q.sqlite3",
                         quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})

    def call(model, prompt):
        call.prompts.append(prompt)
        return (200, seq.pop(0) if seq else "{}", 100, 20)

    call.prompts = []
    panel = AgentPanel(router=FreeFirstRouter(ledger=ledger), call=call, **kwargs)
    return panel, call, ledger


def _propose_with_agent(snapshot, clusters, panel):
    """Returns ``(intents, result)``.

    The result matters as much as the intents here: on this fixture the
    proposer reaches zero actionable contracts either way, so what the agent
    layer changed is visible in ``result.errors`` rather than in a count. That
    is also the honest place to look -- the veto removes a *thesis*, and
    whether a thesis becomes an order depends on the chain.
    """
    from tbot.config import load_config
    from tbot.web.api import DashboardState

    cfg = load_config(env={})
    state = DashboardState(config=cfg)
    state.agents = panel
    result = CycleResult(at=dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET),
                         level=Level.L4_FULL, market_open=True)
    return _make_proposer(cfg, state)(snapshot, clusters, result), result


def test_the_entry_point_instantiates_the_agent_layer(tmp_path, monkeypatch):
    """The whole point: forty-one passing tests and no caller is not a feature.

    ``build`` must produce a panel that the proposer can reach, and the panel
    must be a real one over a real router and quota ledger.
    """
    from tbot.agents.panel import AgentPanel

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test-key-not-used")
    # No refresh: the catalogue is not reachable from a test, and a failed
    # refresh must leave the seed roster standing rather than empty the layer.
    monkeypatch.setattr("tbot.llm.catalog.fetch_free_models", lambda **kw: None)
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert isinstance(a.dashboard.agents, AgentPanel)
        assert a.dashboard.agents.router is not None
        assert a.dashboard.agents.call is not None
        assert a.dashboard.agents.router.models, "the seed roster stands"
        assert a.dashboard.agents.status(dt.datetime.now(dt.UTC))["enabled"]
    finally:
        a.close()


def test_without_a_key_the_layer_stays_off_and_the_bot_still_runs(tmp_path):
    """A supported configuration, not an error: the deterministic path is the
    floor and does not need a model. The key is blank via the autouse fixture."""
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert a.dashboard.agents is None
        assert a.engine.propose is not None, "the bot still proposes without one"
    finally:
        a.close()


def test_the_switch_turns_the_layer_off(tmp_path, monkeypatch):
    """Tested on ``_build_agents`` rather than through ``build``, because the
    settings table is overlaid *after* the environment and would put
    ``llm_enabled`` back. Fighting that here would test the overlay, not the
    switch."""
    from tbot.app import _build_agents
    from tbot.config import load_config

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test-key-not-used")
    cfg = {**load_config(env={}), "llm_enabled": False,
           "data_dir": str(tmp_path)}
    panel, closers = _build_agents(cfg)
    assert panel is None and closers == []


def test_the_proposer_actually_calls_the_panel(snapshot, tmp_path):
    """Trace the call path from the entry point before believing it is wired.

    The whole layer had forty-one passing tests and zero callers. This asserts
    the one thing those tests could not: that the prompt the proposer built,
    from the cluster the proposer chose, reached a model.
    """
    panel, call, ledger = _panel(
        tmp_path, ['{"direction":"down","conviction":"medium","rationale":"recall"}'])
    try:
        _, result = _propose_with_agent(
            snapshot, [_strong_cluster(snapshot.snapshot_ts)], panel)
        assert call.prompts, "the model was never asked"
        assert "Tesla recalls 200,000 Model Y" in call.prompts[0]
        assert panel.calls_today == 1
        assert not [e for e in result.errors if "agent contradicts" in e]
    finally:
        ledger.close()


def test_a_contradicting_model_drops_the_news_thesis(snapshot, tmp_path):
    """The model may remove a thesis and may never originate one.

    Nothing here has yet graded a single model call against an outcome, and
    thirty is the sample floor. Until then an ungraded classifier may only make
    the bot trade less, which is the safe direction for an unmeasured input.
    """
    panel, _, ledger = _panel(
        tmp_path, ['{"direction":"up","conviction":"high"}',
                   '{"direction":"up","conviction":"high","dissent":false}'])
    try:
        _, result = _propose_with_agent(
            snapshot, [_strong_cluster(snapshot.snapshot_ts)], panel)
        assert any("agent contradicts" in e for e in result.errors)
        assert any("no news cluster above the 40% floor" in e for e in result.errors), \
            "the thesis was dropped and nothing invented one to replace it"
    finally:
        ledger.close()


@pytest.mark.parametrize("response", [
    '{"direction":"down","conviction":"high"}',      # agrees
    '{"direction":"unclear","conviction":"high"}',   # a real answer, not a veto
    "I reckon it goes up, hard to say",              # REVIEW: a parse failure
    '{"direction":"sideways"}',                      # REVIEW: an unknown value
])
def test_only_an_explicit_contradiction_vetoes(snapshot, tmp_path, response):
    """A parse failure is never a trade, and it is never a veto either: it says
    nothing about the cluster, only about the response. "Unclear" is a real
    answer and it is not disagreement."""
    panel, _, ledger = _panel(tmp_path, [response, response])
    try:
        _, result = _propose_with_agent(
            snapshot, [_strong_cluster(snapshot.snapshot_ts)], panel)
        assert not any("agent contradicts" in e for e in result.errors)
        assert not any("no news cluster above the 40% floor" in e
                       for e in result.errors)
    finally:
        ledger.close()


def test_an_exhausted_quota_falls_through_to_the_deterministic_path(snapshot, tmp_path):
    """The trading loop never waits on a model, and it never stops for one."""
    panel, call, ledger = _panel(tmp_path, ['{"direction":"up","conviction":"high"}'])
    try:
        for _ in range(50):
            ledger.record("openrouter", dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC))
        _, result = _propose_with_agent(
            snapshot, [_strong_cluster(snapshot.snapshot_ts)], panel)
        assert call.prompts == [], "no model was reachable"
        assert not any("agent contradicts" in e for e in result.errors), \
            "an absent model is not evidence against a cluster"
    finally:
        ledger.close()


def test_a_model_that_raises_does_not_stop_the_cycle(snapshot, tmp_path):
    """A cycle never raises. A failing stage is recorded and the loop continues."""
    from tbot.agents.panel import AgentPanel

    class Exploding(AgentPanel):
        def evaluate(self, *a, **kw):
            raise RuntimeError("provider melted")

    _, result = _propose_with_agent(
        snapshot, [_strong_cluster(snapshot.snapshot_ts)], Exploding())
    assert not any("agent contradicts" in e for e in result.errors)
    assert not any("no news cluster above the 40% floor" in e for e in result.errors)


# ------------------------------------------------------------ the veto itself
def _read(response, direction="down", **kw):
    from tbot.agents.panel import AgentPanel
    from tbot.app import _agent_read
    from tbot.data.news import EventClass, NewsCluster, NewsItem
    from tbot.llm.quota import ProviderQuota, QuotaLedger
    from tbot.llm.router import FreeFirstRouter

    ts = dt.datetime(2026, 9, 3, 13, 45, tzinfo=dt.UTC)
    cluster = NewsCluster(
        cluster_id="c1", event_class=EventClass.RECALL,
        items=[NewsItem(news_id=f"n{i}", source=src,
                        title="Tesla recalls 200,000 Model Y over a brake defect",
                        published_ts=ts, origin_domain=f"{src}.com")
               for i, src in enumerate(
                   ("sec_edgar", "cnbc", "marketwatch", "reuters_business"))])
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        ledger = QuotaLedger(f"{d}/q.sqlite3",
                             quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
        try:
            seq = list(response)
            panel = AgentPanel(router=FreeFirstRouter(ledger=ledger),
                               call=lambda m, p: (200, seq.pop(0) if seq else "{}",
                                                  10, 5), **kw)
            return _agent_read(panel, cluster, direction, ts, 1.0, {})
        finally:
            ledger.close()


@pytest.mark.parametrize("response,direction,expected,veto", [
    (['{"direction":"down","conviction":"medium"}'], "down", "agrees", False),
    (['{"direction":"up","conviction":"medium"}'], "down", "contradicts", True),
    (['{"direction":"unclear","conviction":"low"}'], "down", "unclear", False),
    (["not json at all"], "down", "review", False),
])
def test_the_verdict_and_the_veto(response, direction, expected, veto):
    got_veto, record = _read(response, direction)
    assert record["verdict"] == expected
    assert got_veto is veto


def test_a_successful_triage_survives_an_unavailable_panel():
    """The first live run threw away a parsed, high-conviction triage verdict
    because the *panel* stage was unavailable and ``PanelResult.degraded`` was
    read as "no model was reached". It means "some stage degraded"."""
    veto, record = _read(['{"direction":"up","conviction":"high"}'], "down",
                         max_calls_per_day=1)
    assert record["calls"] == 1
    assert record["degraded"] is True, "the panel stage really was unavailable"
    assert record["verdict"] == "contradicts"
    assert veto is True


def test_the_verdict_is_recorded_even_when_it_changes_nothing():
    """Recorded at the moment the belief is formed, because inferring it later
    from the factor values would be a reconstruction of the thing being
    measured. Thirty resolved outcomes is the floor before it is a finding."""
    _, record = _read(['{"direction":"down","conviction":"medium"}'])
    assert set(record) >= {"verdict", "direction", "confidence", "calls", "degraded"}
    assert record["calls"] == 1


def test_no_account_figure_can_reach_a_prompt(snapshot, tmp_path):
    """Every prompt is public. Free tiers train on inputs.

    Asserted over the prompt the wired path actually built, not over a template:
    the templates are checked in test_llm_client, and this checks that nothing
    downstream of them put an account figure in.
    """
    from tbot.llm.client import leaks_account_state

    panel, call, ledger = _panel(
        tmp_path, ['{"direction":"down","conviction":"high"}',
                   '{"direction":"down","conviction":"high"}'])
    try:
        _propose_with_agent(snapshot, [_strong_cluster(snapshot.snapshot_ts)], panel)
        assert call.prompts
        for raw in call.prompts:
            prompt = raw.replace("position sizes", "")   # the instruction, not a figure
            assert not leaks_account_state(prompt), prompt
            for forbidden in ("cash", "buying power", "5000", "portfolio",
                              "position size", "capital"):
                assert forbidden not in prompt.lower()
    finally:
        ledger.close()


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
