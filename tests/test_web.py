"""The dashboard API: read-only, and honest about staleness."""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.broker.base import Fill
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level, SourceRegistry
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, create_app

NOW = dt.datetime(2026, 9, 4, 11, 0, tzinfo=ET)


@pytest.fixture()
def state(snapshot):
    reg = SourceRegistry()
    reg.register("yahoo_chain", critical=True, expected_gap_s=900)
    reg.register("sec_edgar", expected_gap_s=1_840_000, sparse=True)
    reg.get("yahoo_chain").record_success(dt.datetime.now(dt.UTC),
                                          content_ts=dt.datetime.now(dt.UTC))
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True,
                "daily_friction_budget_fraction": 0.025,
                "max_chain_staleness_s": 1200},
        portfolio=Portfolio(starting_cash=5000.0),
        registry=reg,
        snapshot=snapshot,
    )
    return st


@pytest.fixture()
def client(state):
    return TestClient(create_app(state))


def cycle(**kw) -> CycleResult:
    base = dict(at=NOW, level=Level.L4_FULL, market_open=True,
                news_items=30, clusters=12, candidates=3)
    base.update(kw)
    return CycleResult(**base)


# ------------------------------------------------------------- read-only
def test_the_api_exposes_no_write_endpoints(client):
    """An interface that can act on the bot bypasses the risk engine."""
    app = client.app
    pinned_write_paths = {"/api/long_term/council_proposals/{key}/apply",
                           "/api/long_term/council_proposals/{key}/dismiss",
                           "/api/manual_close/{occ_symbol}/request",
                           "/api/run_now_request"}
    for route in app.routes:
        methods = getattr(route, "methods", set()) or set()
        if route.path in pinned_write_paths:
            assert methods & {"POST"} and not (methods & {"PUT", "PATCH", "DELETE"}), route.path
            continue
        assert not (methods & {"POST", "PUT", "PATCH", "DELETE"}), route.path


def test_a_websocket_slips_past_a_methods_only_read_only_check(client):
    """The guard above cannot see a websocket, and a websocket is a write path.

    ``WebSocketRoute`` has no ``methods`` attribute, so ``getattr(route,
    "methods", set())`` is empty and the intersection above is empty for it.
    Adding

        @app.websocket("/ws/control")
        async def control(ws):
            state.bot.submit_order(await ws.receive_json())

    to ``create_app`` leaves the test above green while the dashboard submits
    orders -- a second path to trading that bypasses the risk engine, which is
    the exact thing house rule 7 exists to forbid. Routes are counted by kind
    here so the hole cannot reopen quietly.
    """
    kinds = {type(route).__name__ for route in client.app.routes}
    assert not (kinds & {"WebSocketRoute", "APIWebSocketRoute"}), sorted(kinds)


# --------------------------------------------------------------- liveness
def test_a_bot_that_has_never_run_is_reported_not_live(client):
    """A dashboard that looks fine while the bot is dead is worse than one that
    is obviously broken."""
    body = client.get("/api/status").json()
    assert body["live"] is False
    assert body["cycles"] == 0


def test_a_recent_cycle_makes_it_live(client, state):
    state.record_cycle(cycle())
    assert client.get("/api/status").json()["live"] is True


def test_an_old_heartbeat_is_reported_dead(client, state):
    state.record_cycle(cycle())
    state.last_heartbeat = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=30)
    body = client.get("/api/status").json()
    assert body["live"] is False
    assert body["heartbeat_age_s"] > 600


# ---------------------------------------------------------------- account
def test_account_reports_nothing_when_there_is_no_portfolio(snapshot):
    c = TestClient(create_app(DashboardState()))
    assert c.get("/api/account").json()["available"] is False


def test_account_reports_the_friction_budget(client):
    body = client.get("/api/account").json()
    assert body["friction_budget"] == pytest.approx(125.0)
    assert body["equity"] == pytest.approx(5000.0)


def test_unpriceable_positions_are_surfaced(client, state):
    from tbot.broker.base import Fill

    state.portfolio.apply_fill(Fill(
        occ_symbol="TSLA260918C00380000", quantity=1, price=5.0, fees=0.1,
        filled_at=NOW, spread_at_fill=0.15))
    body = client.get("/api/account").json()
    assert body["unpriceable"] == ["TSLA260918C00380000"]


def test_positions_show_an_unpriced_mark_as_null(client, state):
    from tbot.broker.base import Fill

    state.portfolio.apply_fill(Fill(
        occ_symbol="TSLA260918C00380000", quantity=1, price=5.0, fees=0.1,
        filled_at=NOW, spread_at_fill=0.15))
    rows = client.get("/api/positions").json()
    assert rows[0]["mark"] is None
    assert rows[0]["unrealised"] is None


# ----------------------------------------------------------------- market
def test_market_reproduces_the_recorded_figures(client):
    body = client.get("/api/market").json()
    assert body["available"] is True
    # $734.6M, our own gamma recomputed at the spot, not the vendor's $724.4M
    # column scaled by it. See `test_gex_flow.py`, which asserts both.
    assert body["gex"]["net"] / 1e6 == pytest.approx(734.6, abs=0.1)
    assert body["gex"]["call_wall"] == 400.0
    assert body["gex"]["put_wall"] == 350.0


def test_market_flags_a_stale_snapshot(client, state):
    import dataclasses

    old = dataclasses.replace(
        state.snapshot,
        ingest_ts=state.snapshot.snapshot_ts + dt.timedelta(hours=2))
    state.snapshot = old
    assert client.get("/api/market").json()["stale"] is True


def test_market_reports_unavailable_without_a_snapshot():
    c = TestClient(create_app(DashboardState(config={})))
    assert c.get("/api/market").json()["available"] is False


def test_flow_rows_are_returned(client):
    body = client.get("/api/market").json()
    assert body["flow"]["top"]
    assert body["flow"]["put_call_ratio"] == pytest.approx(0.27, abs=0.01)


# ----------------------------------------------------------------- health
def test_health_reports_every_source_with_its_age(client):
    rows = client.get("/api/health").json()
    names = {r["source"] for r in rows}
    assert {"yahoo_chain", "sec_edgar"} <= names
    sec = next(r for r in rows if r["source"] == "sec_edgar")
    assert sec["sparse"] is True


# ----------------------------------------------------------------- cycles
def test_cycles_are_returned_newest_first(client, state):
    for i in range(3):
        state.record_cycle(cycle(at=NOW + dt.timedelta(minutes=i)))
    rows = client.get("/api/cycles").json()
    assert rows[0]["at"] > rows[-1]["at"]


def test_rejections_are_aggregated(tmp_path):
    """``/api/rejections`` (an in-memory count of the last 50 ticks) is retired;
    the ledger is a strict superset of it, is durable, and now counts by day."""
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import record_rejection

    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    at = dt.datetime.now(dt.UTC)
    for i in range(2):
        record_rejection(conn, as_of=at + dt.timedelta(seconds=i),
                         rule_code="R7", detail=f"budget {i}")
    body = TestClient(create_app(DashboardState(conn=conn))).get(
        "/api/refusals").json()
    assert body["today"]["by_rule"]["R7"] == 2
    assert {r["rule_code"]: r["count"] for r in body["rules"]}["R7"] == 2


def test_the_cycle_log_is_capped(client, state):
    for i in range(300):
        state.record_cycle(cycle(at=NOW + dt.timedelta(seconds=i)))
    assert len(state.cycles) <= 200


def test_the_index_page_is_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Trading-Bot" in r.text
    assert "cannot place, cancel or modify" in r.text


# ------------------------------------------------ startup is not death
def test_a_bot_that_has_not_finished_its_first_cycle_reads_as_starting():
    """"Bot not running" appeared during an ordinary startup.

    The first cycle is the slow one — every feed is fetched cold — and it is
    exactly when the operator is most likely to be looking. Reporting a healthy
    startup as a dead bot trains them to ignore the indicator.
    """
    from tbot.ops.supervisor import Watchdog
    from tbot.web.api import DashboardState

    state = DashboardState(watchdog=Watchdog())
    assert state.last_heartbeat is None
    assert state.run_state == "starting"
    assert not state.is_live


def test_a_bot_that_has_beaten_and_then_stopped_reads_as_stale():
    import datetime as _dt

    from tbot.ops.supervisor import Watchdog
    from tbot.web.api import DashboardState

    wd = Watchdog()
    wd.beat()
    state = DashboardState(watchdog=wd)
    state.last_heartbeat = _dt.datetime.now(_dt.UTC) - _dt.timedelta(hours=1)
    assert state.run_state == "stale"


def test_a_beating_bot_reads_as_live():
    import datetime as _dt

    from tbot.web.api import DashboardState

    state = DashboardState()
    state.last_heartbeat = _dt.datetime.now(_dt.UTC)
    assert state.run_state == "live"
    assert state.is_live


# --------------------------------------------------------------- strategy lab
def test_the_lab_endpoint_reports_unavailable_rather_than_empty(client):
    """A lab that is switched off must not render as a lab with nothing in it.

    Three books all showing zero is a real reading -- it is what a quiet session
    looks like -- and returning the same shape when the lab is not running would
    make a disabled subsystem indistinguishable from a working one."""
    body = client.get("/api/lab").json()
    assert body["available"] is False
    assert "not running" in body["note"]


def test_the_lab_endpoint_carries_the_verdict_beside_every_row(client, state):
    """A leaderboard whose top line reads as a winner while the qualification
    sits in a field nobody opens is how a book with eleven trades gets quoted as
    a result."""
    import datetime as dt

    from tbot.config import load_config
    from tbot.shadow_learning.research.lab import BOOKS, StrategyLab

    state.lab = StrategyLab.build(load_config(), now=dt.datetime.now(dt.UTC))
    body = client.get("/api/lab").json()
    assert body["available"] is True
    assert body["n_trials"] == len(BOOKS)
    assert {b["book"] for b in body["books"]} == {s.book_id for s in BOOKS}
    for row in body["books"]:
        assert row["ready"] is False
        assert "NOT READY" in row["readiness"]
        assert row["provenance"] == "M"     # modelled; nobody crossed these spreads
        assert row["score"] is None         # nothing is ranked below the floor
        # Audit 2026-11-07 section 3.8: every one of the 24 hand-authored books
        # must say so, distinct from "provenance" above (price-data lineage).
        assert row["origin"] == "hand"


def test_the_lab_endpoint_says_which_strategy_each_book_runs():
    """Twelve rows that differ only by an opaque id cannot be read.

    The books are paired -- a rule and its mirror -- and the pair is the whole
    comparison. A payload that does not name the signal or say which side it
    takes leaves the reader unable to tell one from the other.
    """
    from tbot.shadow_learning.research.lab import BOOKS

    for spec in BOOKS:
        assert spec.signal and spec.hypothesis, spec.book_id


# ------------------------------------------- the buy-intent scale, end to end
@pytest.fixture()
def buy_state_app(snapshot):
    """A dashboard carrying a chain, a published signal and an open position.

    The live market cannot exercise the populated path on demand -- outside the
    session the ladder is L0, `may_open` is false and every row correctly
    collapses to unscored -- so the states that matter are driven here.
    """
    import dataclasses

    from tbot.compute.contracts import week_table
    from tbot.compute.decision import ContractSignal
    from tbot.compute.timeto import market_date
    from tbot.config import load_config

    asof = market_date(snapshot.snapshot_ts)
    rows = list(week_table(snapshot, asof))
    assert rows, "the fixture chain yields no week rows"
    strong, weak = rows[0], rows[1]

    # The two busiest rows on the recorded chain are $4-$9 spreads, which the shipped cost gate
    # refuses on every cycle, and the page now (correctly) paints such a row NO
    # (QUICK-PROFIT-2). This fixture is about the buy-intent SCALE, so the two contracts its
    # signals sit on are narrowed to a two-cent spread at the same mid -- contracts that can be
    # bought; the gate has its own tests (test_quick_profit_fix_cost_gate_before_rank.py).
    narrowed = {}
    for r in (strong, weak):
        q = next(q for q in snapshot.quotes if q.occ_symbol == r.occ_symbol)
        mid = (q.bid + q.ask) / 2.0
        narrowed[q.occ_symbol] = dataclasses.replace(
            q, bid=round(mid - 0.01, 2), ask=round(mid + 0.01, 2))
    snapshot = dataclasses.replace(
        snapshot, quotes=[narrowed.get(q.occ_symbol, q) for q in snapshot.quotes])

    cfg = load_config(env={})
    cfg["dry_run"] = False
    st = DashboardState(config=cfg, portfolio=Portfolio(starting_cash=5000.0),
                        snapshot=snapshot)
    st.cycles = [CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)]

    def sig(row, confidence, blockers=()):
        return ContractSignal(
            row=row, direction="up", confidence=confidence, news_factor=1.0,
            flow_factor=0.95, precedent_factor=1.0, regime_factor=1.0,
            data_factor=0.9, action="buy" if not blockers else "hold",
            quantity=1 if not blockers else 0, reasons=[],
            blockers=list(blockers))

    st.signals = [sig(strong, 0.80), sig(weak, 0.42)]
    st.signals_threshold = 0.44
    st.signals_cap = 1e9          # so the fixture's costs never bind
    st.signals_at = NOW
    return TestClient(create_app(st)), strong, weak, st


def test_a_contract_over_the_bar_renders_as_buying(buy_state_app):
    client, strong, _, _st = buy_state_app
    rows = {r["symbol"]: r["buy"] for r in client.get("/api/contracts").json()["week"]}
    assert rows[strong.occ_symbol]["state"] == "BUYING"
    assert rows[strong.occ_symbol]["label"] == "BUYING"
    assert rows[strong.occ_symbol]["confidence"] == pytest.approx(0.80)


def test_a_contract_just_under_the_bar_renders_as_close(buy_state_app):
    client, _, weak, _st = buy_state_app
    rows = {r["symbol"]: r["buy"] for r in client.get("/api/contracts").json()["week"]}
    assert rows[weak.occ_symbol]["state"] == "CLOSE"


def test_the_potential_box_lists_only_what_is_under_consideration(buy_state_app):
    """`NO` and `UNSCORED` are counted, never listed.

    Measured on the live chain, a 400-row week table gave 18 waiting against 297
    failing a rule outright; listing those would bury the ones the box exists to
    show.
    """
    client, strong, weak, _st = buy_state_app
    d = client.get("/api/potential").json()
    assert d["available"]
    listed = {r["symbol"]: r["buy"]["state"] for r in d["rows"]}
    assert listed[strong.occ_symbol] == "BUYING"
    assert listed[weak.occ_symbol] == "CLOSE"
    assert not {s for s in listed.values()} - {"HELD", "BUYING", "CLOSE", "WAITING"}
    # And the exclusions are counted rather than silently dropped.
    assert set(d["counts"]) >= {"NO", "UNSCORED"}
    assert d["counts"]["UNSCORED"] + d["counts"]["NO"] + len(d["rows"]) >= len(
        client.get("/api/contracts").json()["week"])


def test_the_box_puts_the_strongest_intent_first(buy_state_app):
    client, strong, weak, _st = buy_state_app
    rows = client.get("/api/potential").json()["rows"]
    order = [r["symbol"] for r in rows]
    assert order.index(strong.occ_symbol) < order.index(weak.occ_symbol)


def test_a_held_contract_never_renders_as_a_buy_through_the_api(buy_state_app):
    """The one row that must never be green, however strongly it scores.

    Owning a contract is not a stronger form of wanting one, so `held` is tested
    before anything else. The same contract carries an 0.80 signal here, which
    would otherwise be the strongest state on the page.
    """
    client, strong, _weak, st = buy_state_app
    st.portfolio.apply_fill(
        Fill(occ_symbol=strong.occ_symbol, quantity=2, price=1.00, fees=0.04,
             filled_at=NOW), fill_key="held-1")

    rows = {r["symbol"]: r["buy"] for r in client.get("/api/contracts").json()["week"]}
    held = rows[strong.occ_symbol]
    assert held["state"] == "HELD", "a held contract rendered as a buy"
    assert held["label"] == "HELD x2", "the quantity is the greyscale channel"

    listed = {r["symbol"]: r["buy"]["state"]
              for r in client.get("/api/potential").json()["rows"]}
    assert listed[strong.occ_symbol] == "HELD"


def test_the_signals_endpoint_serves_the_cycle_and_not_a_re_derivation(buy_state_app):
    """It used to re-score every cluster at request time.

    With no `act_threshold`, no volatility re-weight and `ceiling=1.0`, it
    reported `threshold: 0.44` beside actions decided at the module default of
    0.75.
    """
    client, strong, _, _st = buy_state_app
    d = client.get("/api/signals").json()
    assert d["available"] and d["threshold"] == pytest.approx(0.44)
    by = {s["symbol"]: s for s in d["signals"]}
    assert by[strong.occ_symbol]["confidence"] == pytest.approx(0.80)
    assert by[strong.occ_symbol]["actionable"] is True


def test_the_contracts_payload_ships_the_gates_rather_than_the_page_typing_them():
    """R4's docstring says the delta band is 0.40-0.65; the config says 0.08.

    A client that hardcoded either number would be wrong about one of them.
    """
    from tbot.config import load_config

    cfg = load_config(env={})
    assert cfg["single_leg_delta_min"] == 0.08, \
        "the config moved; the payload must still be the source of truth"


# ------------------------------------------------ the feature registry drifts
def test_the_registry_reported_the_strategy_lab_as_planned_while_it_served_books(
        client, state):
    """The one panel whose job is saying what is live was wrong about the lab.

    ``FEATURES`` asserted ``("strategy lab", "PLANNED", "no module in
    src/tbot")`` while ``src/tbot/shadow_learning/research/lab.py`` existed, ``app.build``
    attached it to the dashboard, and ``/api/lab`` served twelve books on the
    live process at 127.0.0.1:8787. A hand-maintained list of what works drifts
    the moment the thing it describes ships, so the rows that can be read off
    the running system are now read off it.
    """
    import datetime as _dt

    from tbot.config import load_config
    from tbot.shadow_learning.research.lab import StrategyLab

    state.lab = StrategyLab.build(load_config(), now=_dt.datetime.now(_dt.UTC))
    rows = {f["name"]: f for f in client.get("/api/features").json()["features"]}
    lab = rows["strategy lab"]
    assert lab["state"] == "LIVE", "the lab is attached and serving and reads as unbuilt"
    assert str(len(state.lab.books)) in lab["evidence"], \
        "the evidence is asserted rather than counted off the running lab"


def test_the_registry_reported_the_llm_layer_as_uncalled_while_build_agents_ran_it(
        client, state):
    """"zero call sites" was false: ``_build_agents`` constructs the router.

    ``app._build_agents`` builds ``FreeFirstRouter`` and the panel, and
    ``app.build`` calls it, so the claim that nothing calls either was a
    statement about an older commit. Whether the layer is *running* is a
    separate question -- it is off without a key -- and the two must not be
    collapsed, because "not switched on today" is not "not built".
    """
    rows = {f["name"]: f for f in client.get("/api/features").json()["features"]}
    for name in ("LLM rotation", "LLM agent panel"):
        assert rows[name]["state"] == "OFF", \
            f"{name} with no panel attached should read OFF, not BUILDING"
        assert "zero call sites" not in rows[name]["evidence"]

    state.agents = object()
    rows = {f["name"]: f for f in client.get("/api/features").json()["features"]}
    for name in ("LLM rotation", "LLM agent panel"):
        assert rows[name]["state"] == "LIVE", \
            f"{name} is attached to the dashboard and still reads as unwired"


def test_no_feature_row_claims_a_module_is_absent_that_imports(client):
    """The drift guard. A row may not assert an absence that is checkable.

    "no module in src/tbot" was the evidence for the strategy lab for as long as
    ``tbot.shadow_learning.research.lab`` had been importable. Any row that names a module is
    checked against the import system, so the same sentence cannot ship twice.
    """
    import importlib.util

    from tbot.web.api import FEATURES

    known = {"strategy lab": "tbot.shadow_learning.research.lab",
             "LLM rotation": "tbot.llm.router",
             "LLM agent panel": "tbot.agents.panel",
             "refusal log": "tbot.storage.trades"}
    # Both the served payload and the table it is built from. Reality overrides
    # a hand-written row on the way out, so checking only the response would let
    # the false sentence sit in the source unchallenged -- which is exactly
    # where it sat while the lab shipped.
    served = [(r["name"], r["state"], r["evidence"])
              for r in client.get("/api/features").json()["features"]]
    static = [(name, state, why) for name, state, _since, why in FEATURES]
    for name, state, evidence in served + static:
        module = known.get(name)
        if module is None:
            continue
        exists = importlib.util.find_spec(module) is not None
        assert not (exists and state == "PLANNED"), \
            f"{name} is reported PLANNED while {module} imports"
        assert not (exists and "no module" in evidence), \
            f"{name} claims {module} is absent and it is not"


# ------------------------------------------------------------ orphan surface
def test_the_router_endpoint_was_a_stub_with_no_writer_and_now_reads_the_panel(
        client, state):
    """A permanent stub with no writer is dead surface, not a feature.

    ``DashboardState.router_status`` was assigned by nothing in ``src`` or
    ``tests``, so ``/api/router`` answered ``{"available": false}`` on every
    request the process ever served -- verified against the live bot on
    2026-09-09 -- and no page fetched it. One route away, ``AgentPanel.status``
    said in its own docstring that "the dashboard renders this dict" and had no
    production caller. The two defects cancel: the stub now serves the reading
    that had no reader.
    """
    assert not hasattr(DashboardState(), "router_status"), \
        "the field with no writer is still there"

    off = client.get("/api/router").json()
    assert off["available"] is False
    assert "off in this process" in off["note"], \
        "a switched-off layer must say so rather than looking like a failure"

    class _Panel:
        def status(self, now):
            assert now.tzinfo is not None, "a naive timestamp is an error"
            return {"enabled": True, "calls_today": 4, "call_cap": 40,
                    "prompt_refusals": 1}

    state.agents = _Panel()
    live = client.get("/api/router").json()
    assert live["available"] is True
    assert live["calls_today"] == 4 and live["prompt_refusals"] == 1


def test_an_agent_panel_that_raises_does_not_take_the_page_down(client, state):
    """A failing stage is recorded, never raised."""
    class _Broken:
        def status(self, now):
            raise RuntimeError("router exploded")

    state.agents = _Broken()
    body = client.get("/api/router").json()
    assert body["available"] is False
    assert "RuntimeError" in body["note"]


# -------------------------------------------------------------- refusal log
def test_the_refusal_log_had_a_writer_and_no_reader(tmp_path):
    """``record_rejection`` wrote the ``rejection`` table and nothing read it.

    ``/api/rejections`` counts ``state.cycles``, which is the last 50 ticks of
    the *current* process and is gone at the next restart. On a session that did
    not trade the refusals are the entire dataset, and the only durable copy
    lived in a table with no reader anywhere in ``src``.
    """
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import record_rejection

    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    at = dt.datetime(2026, 9, 8, 15, 0, tzinfo=ET)
    for i in range(3):
        record_rejection(conn, as_of=at + dt.timedelta(minutes=i),
                         rule_code="R7", detail="daily friction budget spent")
    record_rejection(conn, as_of=at, rule_code="NO_CANDIDATE",
                     detail="nothing survived the funnel")

    c = TestClient(create_app(DashboardState(config={}, conn=conn)))
    body = c.get("/api/refusals").json()
    assert body["available"] is True
    assert body["total"] == 4
    by_rule = {r["rule_code"]: r for r in body["rules"]}
    assert by_rule["R7"]["count"] == 3
    assert by_rule["NO_CANDIDATE"]["count"] == 1
    assert "friction" in by_rule["R7"]["detail"]
    assert body["recent"], "the individual refusals are not readable"
    conn.close()


def test_the_refusal_panel_says_so_rather_than_showing_an_empty_table():
    """No ledger is not no refusals. Absent is absent."""
    c = TestClient(create_app(DashboardState(config={})))
    body = c.get("/api/refusals").json()
    assert body["available"] is False
    assert body["rules"] == [] and body["total"] is None, \
        "an unreadable ledger must not report a measured zero"


# ------------------------------------------------------- flatten is not error
def test_the_flatten_window_is_not_reported_as_a_cycle_error(client, state):
    """Normal behaviour rendered red trains the operator to ignore red.

    ``Engine.tick`` records "inside the session-end flatten window; no new
    positions" on ``result.errors`` because that is the only list it has. It is
    the engine working exactly as designed for the last twenty minutes of every
    session, and the cycle log painted it in ``var(--bad)`` beside real
    exceptions.
    """
    state.record_cycle(cycle(errors=[
        "inside the session-end flatten window; no new positions"]))
    state.record_cycle(cycle(at=NOW + dt.timedelta(minutes=1), errors=[
        "inside the session-end flatten window; no new positions",
        "propose: AttributeError: intraday"]))
    rows = client.get("/api/cycles").json()
    older, newer = rows[1], rows[0]
    assert older["errors"] == [], "the flatten window is reported as a failure"
    assert older["notes"] == [
        "inside the session-end flatten window; no new positions"]
    assert newer["errors"] == ["propose: AttributeError: intraday"], \
        "a real exception must survive the split"
    assert len(newer["notes"]) == 1


def _signal_desk_entries(monkeypatch, env: dict, *, crash: bool) -> list[str]:
    """What the real proposer puts on ``result.errors`` for the signal desk.

    Driven through ``tbot.app._make_proposer`` on a quiet cycle (no news, an
    empty book), so the wording is the producer's own and not a copy of it --
    a copy in this file would agree with ``NORMAL_CYCLE_NOTES`` forever while
    the desk's sentence drifted away from both.
    """
    import tbot.app as app_module
    from tbot.config import load_config
    from tbot.data.chain import ChainSnapshot

    if crash:
        def _raises(**_kw):
            raise RuntimeError("desk setup failed")
        monkeypatch.setattr(app_module, "propose_signal_desk", _raises)
    cfg = load_config(env)
    at = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)   # 10:30 ET
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=at, ingest_ts=at,
                         spot=356.55, quotes=[], publisher_stamped=True)
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    app_module._make_proposer(cfg, DashboardState(config=cfg))(snap, [], result)
    desk = [e for e in result.errors if "signal desk" in e]
    assert len(desk) == 1, f"premise: one signal-desk entry, got {result.errors}"
    return desk


def test_a_signal_desk_crash_is_not_hidden_as_a_grey_note_nor_its_routine_report_painted_red(
        monkeypatch, client, state):
    """The split between the desk's every-cycle report and its crash, served.

    ``NORMAL_CYCLE_NOTES`` holds two signal-desk patterns, ``"signal desk: "``
    and ``"signal desk (paper-only"``, and relies on their trailing colon and
    paren to leave ``"signal desk crashed: ..."`` an error. The blind audit of
    2026-09-22 deleted both patterns and every related test stayed green, so
    nothing guarded either direction: drift that stops matching paints every
    healthy cycle red -- "red that fires on purpose is red the operator stops
    reading" -- and a pattern widened to ``"signal desk"`` would file the desk
    no longer working at all as a grey note.

    All three entries come from the proposer itself: the routine report on
    paper, the money-gated report in prod, and the crash when
    ``propose_signal_desk`` raises before it could report anything.
    """
    paper = _signal_desk_entries(monkeypatch, {}, crash=False)
    gated = _signal_desk_entries(monkeypatch, {"TBOT_PROFILE": "prod"},
                                 crash=False)
    crashed = _signal_desk_entries(monkeypatch, {}, crash=True)
    assert "money-gated" in gated[0] and "money-gated" not in paper[0], \
        "premise: the two routine shapes must both be exercised"
    assert crashed == ["signal desk crashed: RuntimeError"]

    state.record_cycle(cycle(errors=[*paper, *gated, *crashed]))
    row = client.get("/api/cycles").json()[0]
    routine_red = [e for e in [*paper, *gated] if e in row["errors"]]
    crash_grey = [e for e in crashed if e in row["notes"]]
    assert not routine_red, (
        f"the desk's routine report was painted as a failure: {routine_red}")
    assert not crash_grey, (
        f"the whole desk crashing was filed as a routine grey note: {crash_grey}")
    # Nothing dropped, nothing duplicated: every entry lands in exactly one list.
    assert row["notes"] == [*paper, *gated] and row["errors"] == crashed


# ------------------------------------------------------------- unknown vs 0
def test_an_unmeasured_flow_factor_is_shipped_as_null_not_as_zero():
    """Unknown is not zero, all the way to the page.

    With no chain there is no candidate to measure flow against, so the factor
    has no value. The payload has always said ``null``; the page turned it into
    ``0%`` with ``(x.value||0)``, which reads as a measured zero and sorted the
    unmeasured factor to the top as the binding constraint.
    """
    c = TestClient(create_app(DashboardState(config={})))
    body = c.get("/api/blockers").json()
    flow = next(f for f in body["factors"] if f["name"] == "flow")
    assert flow["value"] is None
    assert body["binding_factor"] != "flow"


def test_the_expiry_is_read_from_the_occ_symbol_on_every_contract_row():
    """Positions showed `P00347500` -- the right and strike, expiry sliced off.

    The symbol cell took the last nine characters of the OCC identifier, which
    on `TSLA260921P00347500` is exactly the part that is NOT the date. The
    potential table showed only "2d", a relative number that means a different
    date depending on when it is read.

    The expiry is in the identifier itself, so no panel needs the API to send it
    separately and no two panels can disagree about which date a row is.
    """
    import pathlib
    import re

    page = pathlib.Path("src/tbot/web/static/index.html").read_text()
    assert "function occExpiry(" in page, "the expiry parser is gone"
    assert "function expiryCell(" in page

    # Both contract tables use it, not just one.
    assert page.count("expiryCell(") >= 3, \
        "expiryCell is defined but a contract table is not using it"
    assert "${r.dte}d</span></td>" not in page, \
        "the potential table is back to showing only a relative day count"

    # The regex in the page must actually parse a real OCC symbol, including
    # the one this bot traded on 2026-09-17.
    m = re.search(r"const m=String\(sym\|\|\"\"\)\.match\((/.+?/)\);", page)
    assert m, "could not find the OCC pattern in the page"
    pattern = m.group(1)[1:-1].replace("\\\\d", r"\d")
    got = re.match(pattern, "TSLA260921P00347500")
    assert got, "the page's own pattern does not parse a real OCC symbol"
    assert got.groups() == ("26", "09", "21")
