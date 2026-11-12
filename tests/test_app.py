"""Wiring, the proposer, and the safety defaults.

No network: every source is mocked, so this runs anywhere.
"""
import datetime as dt
import threading
import time
import types

import httpx
import pytest
import respx

from tbot.app import Application, _make_proposer, _print_status, build, main
from tbot.data.sources import NEWS_SOURCES
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401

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


def test_a_network_marked_test_does_not_run_unless_it_was_asked_for(request):
    """A suite that reaches a third party is a suite that reports the weather.

    The `network` marker was registered in `pyproject.toml` and honoured by
    nobody: `addopts` does not deselect it, so `pytest tests/` called a live
    vendor on every run. Measured here by patching `socket.connect` for the
    whole suite: exactly one test connected out,
    `test_bars.py::test_live_fetch_returns_a_readable_chart`, and it fails when
    the vendor is slow, rate-limits, or -- as its own docstring records for
    2026-09-08 -- simply publishes fewer bars than the regime reader needs.

    A live test is worth keeping; it is the only thing that proves the live
    path. It has to be asked for. `conftest.py` skips every `network` test
    unless `--network` is given, so this asserts the gate rather than the
    marker: a marker nothing acts on is what the defect was.
    """
    marked = [i for i in request.session.items
              if i.get_closest_marker("network")]
    if not marked:
        pytest.skip("no network-marked test was collected in this run")
    if request.config.getoption("--network"):
        pytest.skip("--network was given; the live tests were asked for")
    unguarded = [i.nodeid for i in marked if not i.get_closest_marker("skip")]
    assert not unguarded, (
        f"{unguarded} are marked `network` and will still run; the suite "
        "reaches a third party by default and its results depend on that "
        "third party's day")


def test_the_database_is_created_and_migrated(app, tmp_path):
    import sqlite3

    conn = sqlite3.connect(app.config["sqlite_path"])
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert "order_events" in names and "decision" in names


def test_every_source_is_registered_for_health(app):
    """Design `docs/audit/DESIGN-webull-only-2026-09-27.md` §2.1/§7.1 (WO-C,
    operator-approved 2026-09-27): Cboe, Nasdaq and Yahoo's chain specs are
    gone from what `_register_sources` walks -- `webull_chain` is the only
    chain source now, registered unconditionally whether or not it is armed
    (§3.1)."""
    from tbot.data.webull_chain import SOURCE_NAME as WEBULL_CHAIN_SOURCE_NAME

    for spec in NEWS_SOURCES:
        assert spec.name in app.registry.sources
    assert WEBULL_CHAIN_SOURCE_NAME in app.registry.sources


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
        if "signal_desk" in f:
            # signal_desk (tbot.shadow_learning.compute.signal_desk) is a separate, independent
            # proposer from the market-view path this test otherwise exercises.
            # SENSITIVITY-1102's lower learning_act_threshold (0.40 -> 0.33) lets
            # it clear its own acting bar on this fixture now (sig.confidence
            # 0.3657, always between 0.33 and 0.40, just never visible before
            # this step). It tags its own intents with a single "signal_desk"
            # factor key (signal_desk.py:487), never the market-view path's
            # five-key shape below -- so it still needs SOME explaining
            # factors, just not that specific shape.
            assert f, "a decision that cannot be explained afterwards cannot be learned from"
            assert "confidence" in i.meta
            continue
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

    # No refresh: the catalogue is not reachable from a test, and a failed
    # refresh must leave the seed roster standing rather than empty the layer.
    monkeypatch.setattr("tbot.llm.catalog.fetch_free_models", lambda **kw: None)
    # The key travels in the `env` build is given. It used to be planted in
    # `os.environ` and found there, which is the defect
    # `test_a_practice_build_reached_openrouter` names: a build handed no key
    # reached OpenRouter with the process's.
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
               "OPENROUTER_API_KEY": "sk-or-v1-test-key-not-used"})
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

    What the veto reaches is the *news* thesis and nothing else. On this fixture
    there is no chart and no cheap front expiry, so the structural and chart
    paths have nothing to offer either and the proposer ends with no thesis at
    all -- and says which paths it asked. See the test below for the case where
    the chart does have a view and the veto must leave it standing.
    """
    panel, _, ledger = _panel(
        tmp_path, ['{"direction":"up","conviction":"high"}',
                   '{"direction":"up","conviction":"high","dissent":false}'])
    try:
        intents, result = _propose_with_agent(
            snapshot, [_strong_cluster(snapshot.snapshot_ts)], panel)
        assert any("agent contradicts" in e for e in result.errors)
        assert any("no structural thesis and no chart direction" in e
                   for e in result.errors), \
            "the thesis was dropped and nothing invented one to replace it"
        # The veto reaches the *news* thesis and nothing else (the docstring
        # above), so only the market-view path's own intents are asserted
        # away here; signal_desk (tbot.shadow_learning.compute.signal_desk) is a separate,
        # independent proposer this veto was never documented to reach, and
        # SENSITIVITY-1102's lower learning_act_threshold can legitimately let
        # it fire on this same fixture (see the sibling assertion in
        # test_every_intent_carries_the_factors_that_produced_it).
        assert [i for i in intents if "signal_desk" not in i.meta.get("factors", {})] == [], (
            "and no order came out of a vetoed read")
    finally:
        ledger.close()


def test_a_veto_on_the_news_leaves_the_chart_thesis_standing(snapshot, tmp_path,
                                                             monkeypatch):
    """The model is shown a headline. It is not shown the chart.

    `build_view` resolves three paths in order -- a corroborated story, then a
    structural thesis, then the chart alone -- and stops at the first that
    answers. So when the model withdraws the news read, the others have to be
    asked again rather than discarded along with it.

    Dropping straight to nothing would give an ungraded classifier a say over
    evidence it was never given, which is the exact inverse of the rule this
    layer is built on: a model may remove a thesis and may never originate one.

    The chart reading is injected rather than produced from the fixture. That
    chain's data accuracy is 0.591, under the 0.60 tradeable floor, so no
    chart thesis can exist on it whatever the veto does -- a test built on it
    would pass without exercising the fallback at all.
    """
    import tbot.app as app_mod
    from tbot.compute.confidence import explain

    panel, _, ledger = _panel(
        tmp_path, ['{"direction":"up","conviction":"high"}',
                   '{"direction":"up","conviction":"high","dissent":false}'])
    try:
        from tbot.config import load_config
        from tbot.web.api import DashboardState

        cfg = load_config(env={})
        state = DashboardState(config=cfg)
        state.agents = panel
        result = CycleResult(at=dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET),
                             level=Level.L4_FULL, market_open=True)

        consulted = []

        def _chart(chart, accuracy, **_ceiling_and_blackout):
            consulted.append("chart")
            return explain(0.20, direction="down", timing="unscheduled",
                           components={}, sources=["chart"], data=None)

        monkeypatch.setattr(app_mod, "chart_only_reading", _chart)
        monkeypatch.setattr(app_mod, "structural_reading",
                            lambda *a, **k: consulted.append("structure") or None)

        _make_proposer(cfg, state)(
            snapshot, [_strong_cluster(snapshot.snapshot_ts)], result)

        assert any("agent contradicts" in e for e in result.errors)
        assert consulted == ["structure", "chart"], \
            "the veto did not re-ask the paths the model was never shown"
        assert not any("no structural thesis and no chart direction" in e
                       for e in result.errors), \
            "the chart had a view and the veto took it away"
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


# --------------------------------------------------- the settings overlay
def _overlaid(tmp_path, monkeypatch, row, **env):
    """`build` with the settings table forced to return one row."""
    from tbot.storage.config_table import ConfigTable

    monkeypatch.setattr(ConfigTable, "load", lambda self, defaults: dict(row))
    return build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                  **env})


def test_a_settings_row_still_wins_but_can_no_longer_win_in_silence(
        tmp_path, monkeypatch):
    """A changed default reached nothing, and nothing anywhere said so.

    `ConfigTable.seed` writes rows ON CONFLICT DO NOTHING so an operator's edit
    survives a redeploy, which also means a row seeded from an *old* default is
    never revisited. Measured on the operator's own service 2026-09-14 from
    `~/.trading-bot/config_cache.json`: `llm_timeout_s` was 25 against a default
    of 10, lowered on 2026-09-08 because two free models answered in 60s and
    167s inside a 60-second loop. The live bot ran the old timeout for six days.

    The fix is not to make the table lose -- an editable settings table is
    supposed to win. It is that `build` merges through `apply_overlay`, which
    names every row that changes something and names the command that clears it.
    """
    import logging

    # A handler on the module's own logger rather than `caplog`. `configure_logging`
    # calls `basicConfig(force=True)`, which removes every root handler -- caplog's
    # included -- so a suite in which anything has called it captures nothing here
    # and the assertion would pass for the wrong reason.
    said = []
    handler = logging.Handler()
    handler.emit = lambda record: said.append(record.getMessage())
    log = logging.getLogger("tbot.storage.config_sync")
    log.addHandler(handler)
    try:
        a = _overlaid(tmp_path, monkeypatch, {"llm_timeout_s": 25})
    finally:
        log.removeHandler(handler)
    try:
        assert a.config["llm_timeout_s"] == 25, "the table is supposed to win"
        told = " ".join(said)
        assert "llm_timeout_s" in told and "25" in told and "10" in told
        assert "config_sync" in told, "a warning that names no remedy is read once"
    finally:
        a.close()


def test_a_variable_this_host_sets_is_not_overruled_by_a_shared_settings_row(
        tmp_path, monkeypatch):
    """A TBOT_* variable is this host speaking about this host.

    A row in a table shared between deployments cannot know that, so it is
    dropped rather than obeyed. Without this the one place the operator had
    deliberately spoken about this machine was silently outranked.
    """
    a = _overlaid(tmp_path, monkeypatch, {"llm_timeout_s": 25},
                  TBOT_LLM_TIMEOUT_S="7")
    try:
        assert a.config["llm_timeout_s"] == 7
    finally:
        a.close()


# ------------------------------------------------------------ the news stage
def test_the_news_stage_budget_never_reached_the_loop_that_has_to_keep_it(app):
    """A component that is built, tested and never called is not a feature.

    The concurrency and the stage cap are the operator's two levers over how
    much of a 15-second ingest budget sixteen feeds may spend. A closure would
    have hidden which numbers the trading loop was actually running on, and a
    default that merely exists in DEFAULTS is exactly the defect this project
    has paid for repeatedly -- `refresh_rates` merged with zero callers,
    `venue_status` served with nothing writing it. So the poller is an object,
    and this reads the numbers off the one the engine holds.
    """
    from tbot.data.sources import NewsPoller

    poller = app.engine.fetch_news
    assert isinstance(poller, NewsPoller), (
        "the engine must hold the poller itself, not a closure over it")
    assert poller.stage_deadline_s == float(app.config["news_stage_deadline_s"])
    assert poller.max_workers == int(app.config["news_max_concurrency"])
    assert poller.fetcher is app.fetcher, (
        "one fetcher, so the per-host floors and the breaker are shared")


@respx.mock
def test_the_news_stage_stopped_returning_anything_once_it_ran_on_threads(app):
    """The whole path, end to end, through the application's own poller."""
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))

    items = app.engine.fetch_news(dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC))
    assert items, "the concurrent stage must still deliver news to the engine"


# ------------------------------------------------------ the rotating spot
def test_the_spot_rotation_is_wired_into_the_application(app):
    """A component that is built, tested and never called is not a feature."""
    from tbot.data.spot import RotatingSpot

    assert isinstance(app.spot_rotation, RotatingSpot)
    assert app.spot_rotation.min_interval_s == app.config[
        "spot_poll_min_interval_s"], \
        "the operator's request budget must reach the object that honours it"


class _Recorder:
    """A spot rotation that answers nothing and counts every ask."""

    def __init__(self):
        self.polls = 0
        self.notes = []

    def poll(self, now):
        self.polls += 1
        return None

    def note(self, name, price, now, **kw):
        self.notes.append(name)
        return None

    def gap_against(self, price, now):
        return None

    def describe(self, now):
        return "recorder"


@respx.mock
def test_the_spot_is_asked_once_a_cycle_and_never_from_get_marks(app):
    """`get_marks` runs twice a cycle, so polling there doubles the rate.

    The engine reads it for the exit rules and the dashboard reads it for its
    panel. A poll inside it would ask every source twice a minute for no more
    information -- the behaviour that got this project 429'd off Yahoo on
    2026-09-04 and has kept it off since.
    """
    rec = _Recorder()
    app.spot_rotation = rec
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))
    assert rec.polls == 1, "one cycle, one ask"

    before = rec.polls
    app.engine.marks()
    app.engine.marks()
    assert rec.polls == before, "get_marks must read the readings, never take them"


@respx.mock
def test_a_spot_source_that_raises_does_not_stop_the_cycle(app):
    """A cycle never raises. A failing stage is recorded and the loop goes on."""
    class _Boom:
        def poll(self, now):
            raise RuntimeError("vendor down")

    app.spot_rotation = _Boom()
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    assert app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC)) is not None


# ------------------------------------------------------- the standing sell
@respx.mock
def test_the_protection_panel_reads_a_state_the_loop_writes(app):
    """`/api/protection` served a field nothing anywhere assigned.

    The endpoint was merged with its shape declared, its reasoning written out,
    the panel rendering it and the page polling it every five seconds -- and no
    writer. Every request took the "nothing has published" path, for ever, and
    the panel's own docstring named the edit that was missing without anything
    failing when it stayed missing. That is the signature defect of this
    repository: a component that is built, tested and never called is not a
    feature, and `venue_status` was served and rendered with nothing writing it
    on the same day.

    So this asserts the loop, not the engine: `Application.run_once` publishes
    `engine.protection_readings()` into `DashboardState.protection` on every
    cycle, including the ones with nothing to say. `None` and `{}` are different
    answers -- "nothing has ever published" against "this cycle asked and there
    is nothing standing" -- and a panel that cannot tell them apart looks
    healthy while the stage is not running at all.
    """
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    assert app.dashboard is not None
    assert app.dashboard.protection is None, (
        "the fixture has already published; the test would prove nothing")

    app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))

    assert app.dashboard.protection is not None, (
        "the cycle ran and published no protection reading, so /api/protection "
        "serves 'nothing has published' for ever while the panel looks fine")
    assert app.dashboard.protection == app.engine.protection_readings()
    assert app.dashboard.protection is not app.engine.protection, (
        "the dashboard was handed the engine's live map; the loop rebuilds it "
        "on the next cycle while the server thread reads it, so a request can "
        "land mid-rebuild on a book that never existed")


# ------------------------------------------------------ the risk-free curve
@respx.mock
def test_the_rate_curve_is_refreshed_once_a_cycle_not_lazily_by_a_pricing_call(
        app, monkeypatch):
    """`rates.py` was built, tested and imported by nobody.

    Every option in the system was priced off a curve refreshed by whichever
    pricing call happened to touch it first, and the module said so on every
    cycle: "nothing has called refresh_rates()". It is the signature defect of
    this repository -- a component that is built, tested and never called is
    not a feature -- and it was sitting in the service log in plain sight.
    """
    calls = []
    monkeypatch.setattr("tbot.app.refresh_rates",
                        lambda **kw: calls.append(kw) or True)
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))

    at = dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC)
    app.run_once(at)

    assert len(calls) == 1, "one cycle, one refresh"
    assert calls[0].get("now") == at, \
        "the cycle's own instant, never the wall clock: the market's date is Eastern"


@respx.mock
def test_a_failing_rate_refresh_does_not_stop_the_cycle(app, monkeypatch):
    """A cycle never raises. The Treasury host was measured at 19.4 seconds."""
    def _boom(**kw):
        raise RuntimeError("treasury unreachable")

    monkeypatch.setattr("tbot.app.refresh_rates", _boom)
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    assert app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC)) is not None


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


# Deliberately positioned after the two cycle tests above: they are what fills
# the cache, and a test for a leak has to run downstream of the leak.
@respx.mock
def test_a_403_feed_delivers_nothing_from_an_earlier_tests_cache(app):
    """`_LAST_ITEMS` in `data/sources.py` is one dict for the whole process.

    That is right in production -- one bot, one memory of what each feed last
    said, replayed while the feed answers 304 -- and wrong in a suite, where
    the previous test's items are still sitting in it. `test_a_single_cycle_
    runs_with_every_feed_mocked`, nine lines up, leaves one story cached under
    every one of the fifteen enabled feeds, including `marketwatch`.

    The failure this reproduces was found in `test_fetch.py`: a feed mocked to
    403 "delivered" stories, because the not-ok branch replays the cache rather
    than dropping the feed's news for the cycle. The assertion under test is
    then not measuring the mock at all -- it is measuring which test ran first.

    `test_fetch.py` contains its own copy of this cleanup; the durable home is
    `conftest.py`, so that every test file is isolated and not only that one.
    """
    from tbot.data.sources import _LAST_ITEMS, fetch_news

    dead = next(s for s in NEWS_SOURCES if s.name == "marketwatch")
    respx.get(dead.url).mock(return_value=httpx.Response(403))

    assert not _LAST_ITEMS, (
        "an earlier test's news is still cached process-wide; whatever this "
        f"test asserts next is really about test order: {sorted(_LAST_ITEMS)}")

    items, results = fetch_news(
        app.fetcher, [dead], now=dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC))

    assert not results["marketwatch"].ok, "the feed really did refuse"
    assert items == [], "a feed that has never answered has no news to replay"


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


def test_status_reports_the_hosts_arming_decision_not_mere_registration(
        tmp_path, capsys):
    """N8 (named regression): with `webull_chain` registered unconditionally
    (WO-C), `--status` used to print "enabled" purely from registration, so an
    unarmed host with no reader and no book read exactly like an armed one.

    Mutation: printing off registration (`WEBULL_CHAIN_SOURCE_NAME in
    registry.sources`) instead of `app.webull_chain_armed` makes the unarmed
    case say "armed" too, and this test fails."""
    env = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"}
    unarmed = build(env)
    try:
        _print_status(unarmed)
        out = capsys.readouterr().out
        assert "unarmed  webull_chain" in out, out
        assert "armed    webull_chain" not in out, out
    finally:
        unarmed.close()

    armed_env = {**env, "TBOT_WEBULL_CHAIN": "1"}
    armed = build(armed_env)
    try:
        _print_status(armed)
        out = capsys.readouterr().out
        assert "armed    webull_chain" in out, out
    finally:
        armed.close()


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
    # The double takes `capability_level` because the real `run_cycle` does.
    # It recorded `(view, now)` only, so when the real signature grew the
    # parameter this test went on passing while the live caller was still
    # omitting it -- every lab round trip stamped "" and the readiness gate
    # grading zero trades. A double that is kinder than the thing it stands in
    # for is how that stays invisible, so this one records the level and
    # `test_the_lab_is_told_which_capability_level_it_ran_at` asserts on it.
    ran: list = []
    levels: list = []

    def _run_cycle(self, view, now=None, capability_level=None):
        ran.append(view)
        levels.append(capability_level)

    app.lab = type("L", (), {"run_cycle": _run_cycle})()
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
    # The double takes `capability_level` because the real `run_cycle` does.
    # It recorded `(view, now)` only, so when the real signature grew the
    # parameter this test went on passing while the live caller was still
    # omitting it -- every lab round trip stamped "" and the readiness gate
    # grading zero trades. A double that is kinder than the thing it stands in
    # for is how that stays invisible, so this one records the level and
    # `test_the_lab_is_told_which_capability_level_it_ran_at` asserts on it.
    ran: list = []
    levels: list = []

    def _run_cycle(self, view, now=None, capability_level=None):
        ran.append(view)
        levels.append(capability_level)

    app.lab = type("L", (), {"run_cycle": _run_cycle})()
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


# ------------------------------------------------- a skip is not a failure
# `test_a_source_we_chose_not_to_call_is_recorded_as_a_failure` and
# `test_an_open_breaker_is_recorded_as_a_source_failure` (the Cboe chain's
# two "a skip is not a failure" tests) are deleted here: design
# `docs/audit/DESIGN-webull-only-2026-09-27.md` §6.1 (WO-C, operator-approved
# 2026-09-27) removes `cboe_delayed` and its live fetcher entirely, and their
# principle -- a source we chose not to call must record a skip, never a
# failure -- has a Webull-chain equivalent already in the tree:
# `test_webull_chain_builder.py::test_an_open_breaker_was_recorded_as_a_
# failure` for the breaker case, and C3
# (`test_a_no_book_minute_took_away_an_exit`,
# `tests/test_webull_only_no_book_minute.py`) for the "not asked" case, which
# is inverted for the only remaining chain source: §3.1's "why an unarmed
# chain now records a failure" means "not asked" and "failed" are the same
# fact once Webull is the only source, so there is no longer a Cboe-shaped
# "skip is not a failure" case for the chain to test here.


# ------------------------------------------------------------- the chart read
@respx.mock
def test_a_failed_chart_read_leaves_the_previous_regime_standing(app):
    """The read is guarded, and the guard kept the last good answer.

    `run_once` reads the chart before the cycle because the proposer decides on
    `state.regime`. When the read raises, the previous cycle's regime stays in
    place and the proposer treats it as this cycle's, so a vendor outage does
    not read as an outage -- it reads as a market that has stopped moving.
    Measured live: this vendor returned 400 for a single cycle at 04:19 and 200
    again minutes later.

    `get_regime` already gets this right on its own paths, setting `intraday`
    to None when the bars are absent or past the staleness bound, "because the
    conviction model treats an absent chart as no evidence and a stale one as
    evidence". An exception has to land in the same place.
    """
    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))

    sentinel = object()
    app.dashboard.regime = sentinel
    app.dashboard.intraday = sentinel

    def boom():
        raise RuntimeError("chart vendor returned 400")

    app.dashboard.regime_reader = boom
    app.run_once(dt.datetime(2026, 9, 3, 20, 0, tzinfo=dt.UTC))

    assert app.dashboard.regime is None, \
        "a chart that could not be read is absent, never last cycle's"
    assert app.dashboard.intraday is None, \
        "the drive measures its move off this series; stale is worse than none"


# ----------------------------------------------------- the opening drive (F23)
def test_the_opening_drive_can_reach_an_order_the_risk_engine_allows(app, snapshot):
    """F23 has produced no position on any session since it was built.

    `~/.trading-bot/opening_drive.json` does not exist, and every order in the
    ledger is `carried_by: news+chart`. That is consistent with two very
    different stories -- the tape never cleared 0.30% inside the window, or the
    path is unreachable -- and a strategy built, tested and never called is not
    a feature. So this walks the whole call path from the proposer the entry
    point actually builds, on the real Cboe chain fixture, at 09:47 Eastern,
    and requires an intent the risk engine then allows.

    Every gate on the way is real: the twelve-minute window off the calendar's
    own open, the once-a-day log, the bar-age bound, the delta band, the
    liquidity gate, the lab budget (half the desk's per-contract cap) and the
    marketable limit from the repriced surface.
    """
    import dataclasses

    from tbot.config import DEFAULTS
    from tbot.data.bars import Bar, BarSeries
    from tbot.data.webull_chain import SOURCE_NAME as WEBULL_CHAIN_SOURCE_NAME
    from tbot.market_calendar import session_for
    from tbot.risk.rules import RuleContext, evaluate
    from tbot.shadow_learning.compute.opening_drive import STRATEGY as OPENING_DRIVE
    from tests.legacy_cost_gate import LEGACY_COST_GATE
    from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON

    day = dt.date(2026, 9, 3)                 # the day the chain fixture is from
    session = session_for(day)
    assert session is not None
    at = dt.datetime(2026, 9, 3, 9, 47, tzinfo=ET)

    # Bars stamped at their open, vendor convention. 400.00 at the official
    # open, 402.00 newest: +0.50%, comfortably past the 0.30% threshold and
    # two minutes old against the 13-minute bound.
    bars = [Bar(ts=session.open + dt.timedelta(minutes=m), open=400.0,
                high=402.0, low=400.0,
                close=402.0 if m == 15 else 400.0, volume=500_000)
            for m in (0, 5, 10, 15)]
    app.dashboard.intraday = BarSeries("TSLA", "5m", bars)
    app.dashboard.regime = None

    # The book this cycle could actually be holding. The shared fixture is a
    # captured Cboe file, parsed with `publisher_stamped=False` and the
    # 900-second `assumed_delay_s` Cboe's own docstring says stacks on top of
    # `snapshot_ts` no matter how fresh that header stamp is re-dated to --
    # exactly the 15-minute-delayed world design `docs/audit/DESIGN-webull-
    # only-2026-09-27.md` §0/§9-D3 (operator-approved 2026-09-27) retires:
    # with Webull the only chain source, R9 now refuses ANY chain older than
    # `WEBULL_ENTRY_MAX_AGE_S` (300s), so this fixture's real ~829s-old stamp
    # -- once "what an ordinary live cycle against this feed looks like" --
    # would now be refused by design, not by a defect. This walk of the
    # opening drive's call path stands in for a real-time Webull book
    # instead: re-stamped a few seconds old (design F4: a real Webull book's
    # content age at success measured 6-13s), `publisher_stamped=True` and
    # `assumed_delay_s=0.0` (Webull's own reader stamps every row it answers
    # about, chain.py:778-779), and relabelled `source` so the book's
    # provenance is not quoted as a feed it no longer models (CLAUDE.md §5).
    fresh_quote = at - dt.timedelta(seconds=6)
    book = dataclasses.replace(
        snapshot, source=WEBULL_CHAIN_SOURCE_NAME,
        ingest_ts=at.astimezone(dt.UTC),
        snapshot_ts=fresh_quote.astimezone(dt.UTC),
        publisher_stamped=True, assumed_delay_s=0.0)
    app.config.update(LEGACY_COST_GATE)       # see the end of this test
    # The capture's nearest-expiry pick ($5 of friction, asserted below) was measured under the
    # two-hour entry decay horizon; the shipped one-hour horizon (13 Oct 2026) admits faster
    # contracts and takes a different one. This walk's subject is the call path, not the pick.
    app.config.update(LEGACY_ENTRY_HORIZON)
    propose = _make_proposer(app.config, app.dashboard,
                             app.dashboard.opening_drive_log)
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    intents = propose(book, [], result)

    drive = [i for i in intents
             if (i.meta or {}).get("strategy") == OPENING_DRIVE]
    assert drive, ("the drive produced no intent inside its own window; "
                   f"the cycle said: {result.errors}")

    intent = drive[0]
    assert intent.quantity == 1
    assert intent.limit_price * 100.0 <= (
        min(app.config["capital"] * app.config["max_position_fraction"],
            app.config["max_cost_per_contract"])
        * app.config["opening_drive_budget_share"]), \
        "the drive offered more than its share of the desk's per-contract cap"
    # Updated 2026-10-01: the share is 1.0 by operator decision, so the drive
    # may spend up to the desk's cap -- and never above it, which is what R2
    # (asked just below) enforces independently of the drive's own budget.
    assert app.config["opening_drive_budget_share"] <= 1.0
    assert intent.limit_price * 100.0 <= min(
        app.config["capital"] * app.config["max_position_fraction"],
        app.config["max_cost_per_contract"])

    # QUICK-PROFIT (2026-10-05). The captured chain's nearest-expiry pick carries $5 of round-trip
    # friction, over the $3.00 line the operator's multiple (4) and $12 tier draw, so the SHIPPED
    # gate refuses it -- by design, and for R6 alone. This walk's subject is that the drive's call
    # path reaches an order every OTHER rule allows, so the intent above was produced, and is
    # judged, at the gate the capture was measured under; the shipped gate's answer to the same
    # contract is pinned beside it rather than lost.
    account = app.engine._account_state(at, {})
    decision = evaluate(intent, RuleContext(
        account=account, config=app.config, now=at, asof=day))
    assert decision.allowed, f"the risk engine refused the drive: {decision}"

    friction = intent.round_trip_friction()
    assert friction == pytest.approx(5.0), friction
    shipped_config = {**app.config, **{k: DEFAULTS[k] for k in LEGACY_COST_GATE}}
    shipped_intent = dataclasses.replace(
        intent, profit_target=friction * shipped_config["target_friction_multiple"])
    shipped = evaluate(shipped_intent, RuleContext(
        account=account, config=shipped_config, now=at, asof=day))
    assert shipped.reason_codes == ["R6"], (
        f"the shipped gate should refuse this $5-friction pick on R6 alone: {shipped}")


# ------------------------------------------------------- the entry point's flags
def test_once_trades_the_live_account_with_no_flag_to_stop_it(tmp_path, monkeypatch):
    """`tbot --once` ran a full cycle at whatever `dry_run` the config said.

    The live bot reports `"dry_run": false` on /api/status, so an operator
    typing `tbot --once` to see what the bot would do placed real orders
    instead -- one cycle, unsupervised, straight into the market. There was no
    flag in either direction: nothing to force a dry cycle, and nothing to say
    a live one was intended.

    The module's own header states the standard: "Safety defaults, all of which
    must be turned off explicitly." A one-shot manual cycle is exactly where
    that applies, so `--once` is dry unless `--live` is given, and `--dry-run`
    forces it on any path.
    """
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TBOT_DRY_RUN", "false")

    seen: list[bool] = []

    def spy(self, now=None):
        seen.append(self.engine.dry_run)
        return CycleResult(at=dt.datetime(2026, 9, 3, 20, 0, tzinfo=ET),
                           level=Level.L0_HALTED, market_open=False)

    monkeypatch.setattr(Application, "run_once", spy)

    assert main(["--once"]) == 0
    assert seen == [True], \
        "a single manual cycle places nothing unless the operator asks"

    seen.clear()
    assert main(["--once", "--live"]) == 0
    assert seen == [False], "--live is the explicit opt-in, and it still works"

    seen.clear()
    with pytest.raises(SystemExit) as exit_code:
        main(["--once", "--live", "--dry-run"])
    assert exit_code.value.code != 0, \
        "two flags that contradict each other are an error, not a coin toss"
    assert seen == [], "and the contradiction is caught before a cycle runs"


def test_only_the_serve_path_watches_the_loop_for_a_stall(tmp_path, monkeypatch):
    """The watchdog observer thread was built inside `_serve` and nowhere else.

    So `tbot` and `tbot --cycles N` -- the plain loop -- ran with no observer
    and no supervisor at all. A stuck cycle raises nothing, which is the whole
    reason `Watchdog` is a separate object with its own clock: "only something
    outside the loop can notice that". And a loop that returns without being
    asked is this repository's stated failure mode -- "a clean exit is a
    failure" -- with nothing there to catch it.

    Both now come from one place, so the plain loop and the served loop cannot
    drift apart again.
    """
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    captured: dict = {}

    def fake_run(self, *, max_cycles=None):
        captured["supervisor"] = self.supervisor
        captured["threads"] = {t.name for t in threading.enumerate()}
        captured["max_cycles"] = max_cycles
        self.engine.cycles = 1
        return []

    monkeypatch.setattr(Application, "run", fake_run)
    assert main(["--cycles", "1"]) == 0

    assert captured["supervisor"] is not None, \
        "a loop that returns without being asked must be seen by something"
    assert "tbot-watchdog" in captured["threads"], \
        "a stalled cycle raises nothing; only an outside observer sees it"
    assert captured["max_cycles"] == 1


# ------------------------------------- process-global state between tests
def test_build_writes_the_operators_dotenv_into_the_process_environment(
        tmp_path, monkeypatch):
    """The polluter, stated plainly so the victim below is readable.

    `build` calls `load_dotenv()`, which reads `.env` from the working
    directory and fills in every key that is *absent* from `os.environ`. That
    is correct for the bot -- it is how the operator's credentials reach a
    process started from a launchd plist -- and it is a write to a global that
    no `monkeypatch` undoes, because monkeypatch never saw it happen.

    `ENV_OVERRIDES` is derived from every key in `DEFAULTS`, so a `.env` line
    can set any config value at all. One test whose working directory happens
    to hold a `.env` therefore reconfigures every later test in the session,
    and `commission_per_contract` -- read lazily from `os.environ`, once, and
    then cached in a module global -- is the sharpest edge of it: $0.65 a
    contract is $1.30 a simulated round trip, a third of the $4.00 of bid-ask
    on a 1.38/1.42 quote.
    """
    import os

    from tbot.broker.fees import commission_per_contract

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("TBOT_COMMISSION_PER_CONTRACT=0.65\n")
    build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"}).close()

    assert os.environ.get("TBOT_COMMISSION_PER_CONTRACT") == "0.65", \
        "build really does write .env into the process environment"
    assert commission_per_contract() == 0.65, \
        "and the fee model stamps it into a module global on first read"


def test_the_previous_tests_dotenv_does_not_reprice_this_ones_fees():
    """The victim. It runs immediately after the polluter, deliberately.

    Two globals have to be put back for this to pass, and each is its own
    fixture in `conftest.py`: `os.environ`, which `load_dotenv` wrote to behind
    monkeypatch's back, and `tbot.broker.fees._commission_per_contract`, which
    is `None` until the first fee is priced and is never re-read afterwards.
    Restoring only the environment leaves the stamped $0.65 standing.

    Nothing raises either way. The suite simply prices every simulated round
    trip $1.30 differently depending on which test ran first, which is the same
    class of defect as a kind simulator: a result that flatters or punishes for
    a reason that is not the market.
    """
    import os

    from tbot.broker.fees import commission_per_contract
    from tbot.config import DEFAULTS

    assert "TBOT_COMMISSION_PER_CONTRACT" not in os.environ, \
        "an earlier test's .env is still in this process's environment"
    assert commission_per_contract() == DEFAULTS["commission_per_contract"], \
        ("fees are priced at the configured commission, not at whatever value "
         "some earlier test happened to stamp into the module")


# ------------------------------------------------- the venue's self-report
def test_the_venue_status_has_a_writer_and_the_panel_stops_saying_never_checked(app):
    """`venue_status` shipped with no writer, so the panel read "never checked".

    Its own docstring said the edit belonged beside the other per-cycle
    publishes. A field declared, served, rendered and never written is the
    defect this repository keeps paying for.
    """
    at = dt.datetime(2026, 9, 14, 14, 0, tzinfo=dt.UTC)
    status = app._venue_status(at)

    assert status is not None, "the loop must publish a reading"
    assert status.venue == "simulator"
    assert status.connected is True
    assert status.checked_at == at, "the cycle's instant, not the wall clock"
    assert status.balance is None, \
        "the simulator has no venue-side balance, and None is not zero"


def test_a_venue_whose_health_check_raises_reads_disconnected_not_healthy(app):
    """Keeping the last good reading is how a dead venue looks alive.

    A venue that raises did not answer, and not answering is evidence of
    disconnection. The panel must say so on the cycle it happened.
    """
    class _Dead:
        venue = "webull"

        def health(self):
            raise RuntimeError("token expired")

    app.engine.broker = _Dead()
    status = app._venue_status(dt.datetime(2026, 9, 14, 14, 0, tzinfo=dt.UTC))

    assert status is not None
    assert status.connected is False
    assert "token expired" in status.detail


def test_a_venues_own_balance_never_becomes_the_mandate(app):
    """The paper account holds about $1,000,000 against a $500 float.

    A figure that crossed from the venue into a risk cap would be wrong by a
    factor of two thousand, so it travels in its own field and is never folded
    in. The gap has doubled since this was written, which is the direction that
    makes the confusion more expensive, not less.
    """
    class _Rich:
        venue = "webull"

        def health(self):
            return types.SimpleNamespace(connected=True, detail="ok",
                                         balance=1_000_000.0, account="PGIK")

    app.engine.broker = _Rich()
    status = app._venue_status(dt.datetime(2026, 9, 14, 14, 0, tzinfo=dt.UTC))

    assert status.balance == 1_000_000.0
    assert app.config["capital"] == 1000.0, "the mandate is untouched by it"


# ------------------------------------------------- the loop must be visible
def test_restored_learning_was_invisible_until_something_new_settled(tmp_path):
    """`/api/learning` said "no calibration yet" with lessons on disk.

    `learning.load()` restores the lessons and the calibration into the loop --
    `_restore_calibration` exists for exactly that -- but the only code that
    hands them to the dashboard runs inside `if lessons:` in `_learn`, and in
    an ordinary session nothing settles for the length of the holding window.
    So every restart reported "NOT READY: no resolved trades yet" while four
    graded lessons sat in the file beside it.

    The learning was never lost. It was only ever invisible, which on a bot
    that restarted six times in four days is the difference between an operator
    who can see the loop working and one who concludes it is not.
    """
    import json

    from tbot.app import build

    data = tmp_path / "lessons.json"
    data.write_text(json.dumps({
        "resolved": [{
            "decision_id": "entry|2026-09-14|TSLA260916C00385000:buy:1|1|1.22#0",
            "resolved_at": "2026-09-14T14:47:47.640847+00:00",
            "direction": "up", "event_class": "opening_drive",
            "sources": ["opening_drive"], "lesson": "wrong on direction",
            "impaired": False, "provisional": False,
            "carried_by": "opening_drive",
            "outcome": {"realised_pnl": -65.0, "friction": 4.0, "fees": 0.08,
                        "holding_s": 300.9, "benchmark_move": -0.0259},
        }],
        "observations": [],
    }))

    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert a.learning is not None
        assert a.dashboard.learning_loop is a.learning, \
            "the readiness gate reads the loop; without it every restart says zero trades"
        assert a.dashboard.learning is not None, \
            "the summary must survive a restart, not wait for the next settle"
    finally:
        a.close()


# ------------------------ TRADE-LEARNING-LOOP Phase 3: the nightly proposal pass
def test_the_nightly_tuner_pass_runs_once_after_close_through_the_real_cycle_wiring(app):
    """`_run_parameter_tuner_nightly` is the live cycle's own call, not a bypass of it --
    this exercises the exact method `run()` calls, through the app fixture's real `conn`
    and `config`, the same way `test_the_lab_still_sees_the_market_inside_the_flatten_
    window` exercises `_run_lab` directly."""
    import datetime as dt

    from tbot.learning.parameter_tuner import (
        TUNABLE_KEYS,
        last_nightly_run_date,
        proposal_rows,
    )
    from tbot.market_calendar import ET

    total_keys = sum(len(keys) for keys in TUNABLE_KEYS.values())
    in_session = dt.datetime(2026, 11, 2, 12, 0, tzinfo=ET)
    after_close = dt.datetime(2026, 11, 2, 16, 1, tzinfo=ET)

    app._run_parameter_tuner_nightly(in_session)
    assert proposal_rows(app.conn) == [], "must not run inside the trading day"
    assert last_nightly_run_date(app.config["data_dir"]) is None

    app._run_parameter_tuner_nightly(after_close)
    rows = proposal_rows(app.conn)
    assert len(rows) == total_keys
    recorded_at_first = {(r["strategy"], r["key"]): r["recorded_at"] for r in rows}
    assert last_nightly_run_date(app.config["data_dir"]) == after_close.date(), \
        "the once-a-day gate must be marked through the SAME data_dir the cycle uses"

    app._run_parameter_tuner_nightly(after_close)       # same instant again
    rows_again = proposal_rows(app.conn)
    assert len(rows_again) == total_keys, \
        "a second call the same day must not duplicate the rows"
    recorded_at_second = {(r["strategy"], r["key"]): r["recorded_at"] for r in rows_again}
    assert recorded_at_second == recorded_at_first, \
        "a second call the same day must not re-run the pass at all -- not even an " \
        "idempotent re-write, which would hide behind an unchanged row count alone"
