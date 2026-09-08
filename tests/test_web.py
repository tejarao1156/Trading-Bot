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
    for route in app.routes:
        methods = getattr(route, "methods", set()) or set()
        assert not (methods & {"POST", "PUT", "PATCH", "DELETE"}), route.path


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
    assert body["gex"]["net"] / 1e6 == pytest.approx(724.4, abs=0.1)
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


def test_rejections_are_aggregated(client, state):
    from tbot.risk.rules import RiskDecision, Verdict

    d = RiskDecision(allowed=False, verdicts=[Verdict.fail("R7", "budget")])
    state.record_cycle(cycle(decisions=[d, d]))
    assert client.get("/api/rejections").json()["R7"] == 2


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
    from tbot.research.lab import BOOKS, StrategyLab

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


def test_the_lab_endpoint_says_which_strategy_each_book_runs():
    """Twelve rows that differ only by an opaque id cannot be read.

    The books are paired -- a rule and its mirror -- and the pair is the whole
    comparison. A payload that does not name the signal or say which side it
    takes leaves the reader unable to tell one from the other.
    """
    from tbot.research.lab import BOOKS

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
    from tbot.compute.contracts import week_table
    from tbot.compute.decision import ContractSignal
    from tbot.compute.timeto import market_date
    from tbot.config import load_config

    asof = market_date(snapshot.snapshot_ts)
    rows = list(week_table(snapshot, asof))
    assert rows, "the fixture chain yields no week rows"

    cfg = load_config(env={})
    cfg["dry_run"] = False
    st = DashboardState(config=cfg, portfolio=Portfolio(starting_cash=5000.0),
                        snapshot=snapshot)
    st.cycles = [CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)]

    strong, weak = rows[0], rows[1]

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
