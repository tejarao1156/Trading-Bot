"""`/api/blockers` named its constraint off inputs the desk never uses.

BLIND-RUN-BCD-W5 survivors 1, 32, 50 and 51. The one panel whose job is naming
why the bot is not trading:

* took its flow factor from a 0DTE or out-of-band contract the desk will never
  buy, capped at mid rather than ask, sized off an unmarked book, and scored
  with no peer baseline -- which can only lower the factor, so it read
  optimistic (survivor 1);
* served a skipped news poll as a measured 0.0 and an unread chart as a
  measured 100% (survivor 32);
* always read the chart for an UP view, so a bearish story was multiplied by
  the bullish chart factor (survivor 50);
* turned "no chain has been read" into a data factor of 0.0, tied it with news
  at 0.0, and blamed the news (survivor 51).
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio
from tbot.web.api import CycleView, DashboardState, _blocker_flow, create_app

SPOT = 350.0
TS = dt.datetime(2026, 9, 15, 14, 0, tzinfo=dt.UTC)
ASOF = dt.date(2026, 9, 15)
CFG = {"symbol": "TSLA", "capital": 5000.0, "max_position_fraction": 0.25,
       "max_cost_per_contract": 400.0, "single_leg_delta_min": 0.30,
       "single_leg_delta_max": 0.65, "min_premium": 0.5,
       "max_spread_fraction": 0.10, "min_open_interest": 100, "max_dte": 45,
       "dry_run": True}


def _q(occ, *, expiry, strike, right="C", bid=2.0, ask=2.1, volume=500.0,
       oi=1000.0, delta=0.45, **kw) -> OptionQuote:
    return OptionQuote(occ_symbol=occ, root="TSLA", expiry=expiry, right=right,
                       strike=strike, bid=bid, ask=ask, bid_size=10.0,
                       ask_size=10.0, last=(bid + ask) / 2, volume=volume,
                       open_interest=oi, iv=0.5, delta=delta, gamma=0.01,
                       theta=-0.1, vega=0.1, **kw)


def _snap(*quotes) -> ChainSnapshot:
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=TS, ingest_ts=TS,
                         spot=SPOT, quotes=list(quotes))


def _view(snap) -> CycleView:
    return CycleView(snapshot=snap)


# --------------------------------------------------------------- survivor 1
def test_the_flow_factor_was_read_off_a_zero_day_contract_the_desk_refuses():
    """R18 never buys an option expiring today. A 0DTE contract with volume
    eight times its open interest scored 0.95 and set the panel's flow factor,
    while the only contract the desk could buy reads ordinary activity."""
    today = _q("TSLA260915C00350000", expiry=ASOF, strike=350, volume=8000.0)
    tomorrow = _q("TSLA260916C00350000", expiry=dt.date(2026, 9, 16),
                  strike=350, volume=600.0)
    factor, why = _blocker_flow(_view(_snap(today, tomorrow)), CFG)
    assert "TSLA260915" not in why, "a 0DTE contract set the flow factor"
    assert "TSLA260916" in why
    assert factor is not None and factor < 0.95


@pytest.mark.xfail(strict=True, reason=(
    "NOT FIXED in this change: R4's delta band is not yet applied to the "
    "panel's candidates. tests/test_watchlist.py and tests/test_the_blockers_"
    "panel_names_the_source_list_not_the_story.py pin the flow factor to "
    "TSLA260904C00402500, delta 0.0791 against the 0.08 floor, which the band "
    "removes; those files are outside this change. Strict, so it fails the day "
    "the band lands and this marker must come off."))
def test_the_flow_factor_was_read_off_a_contract_outside_the_delta_band():
    far = _q("TSLA260918C00420000", expiry=dt.date(2026, 9, 18), strike=420,
             volume=9000.0, delta=0.05, bid=0.6, ask=0.64)
    inband = _q("TSLA260918C00350000", expiry=dt.date(2026, 9, 18), strike=350,
                volume=600.0)
    _factor, why = _blocker_flow(_view(_snap(far, inband)), CFG)
    assert "C00420000" not in why, "a 0.05-delta wing the desk refuses set the factor"
    assert "C00350000" in why


def test_the_flow_candidate_was_capped_at_mid_where_the_proposer_caps_at_ask():
    """Mid $3.95 clears a $400 cap and the $4.05 ask does not; the proposer
    tests the ask, so that contract is never bought."""
    over = _q("TSLA260918C00345000", expiry=dt.date(2026, 9, 18), strike=345,
              bid=3.85, ask=4.05, volume=9000.0)
    under = _q("TSLA260918C00355000", expiry=dt.date(2026, 9, 18), strike=355,
               volume=600.0)
    _factor, why = _blocker_flow(_view(_snap(over, under)), CFG)
    assert "C00345000" not in why, "a contract whose ask is over the cap set the factor"
    assert "C00355000" in why


def test_the_flow_cap_was_taken_off_an_unmarked_book():
    """``affordable_cap`` without marks values a held contract at cost; the
    proposer passes the cycle's marks, so a book that has lost money is offered
    less. The panel measured a contract the drawn-down book cannot pay for."""
    from types import MappingProxyType

    from tbot.risk.portfolio import Position, affordable_cap

    held = "TSLA260918C00300000"
    pf = Portfolio(starting_cash=1000.0)
    pf.positions[held] = Position(occ_symbol=held, quantity=1, avg_cost=6.0,
                                  opened_at=TS, venue="webull")
    cfg = {**CFG, "capital": 1000.0}
    marks = MappingProxyType({held: 0.10})
    unmarked, marked = affordable_cap(cfg, pf), affordable_cap(cfg, pf, marks)
    assert marked < 256.0 < unmarked, (unmarked, marked)
    q = _q("TSLA260918C00350000", expiry=dt.date(2026, 9, 18), strike=350,
           bid=2.56, ask=2.60)
    view = CycleView(snapshot=_snap(q), marks=marks)
    factor, _why = _blocker_flow(view, cfg, pf)
    assert factor is None, "a $260 contract measured against a book that can pay less"


def test_a_contract_the_desk_would_buy_still_sets_the_flow_factor():
    """The other direction: tightening the set must not leave it empty."""
    ok = _q("TSLA260918C00350000", expiry=dt.date(2026, 9, 18), strike=350)
    factor, why = _blocker_flow(_view(_snap(ok)), CFG)
    assert factor is not None and "TSLA260918C00350000" in why


def test_the_flow_factor_is_scored_against_its_peers_as_the_ranker_does():
    """``rank_contracts`` passes the snapshot's own tenor median; without it the
    factor can only read higher than the one the ranker computes.

    Nine contracts all trading 8x their open interest: against the absolute
    table each is "heavy fresh positioning" (0.95); against its own tenor's
    median it is ordinary (0.70). The ranker takes the refusing one."""
    rows_q = [_q(f"TSLA260918C00{340 + i}000", expiry=dt.date(2026, 9, 18),
                 strike=340 + i, volume=8000.0, oi=1000.0) for i in range(9)]
    factor, _why = _blocker_flow(_view(_snap(*rows_q)), CFG)
    assert factor == 0.70, "the panel's flow factor ignored the snapshot's peers"


# -------------------------------------------------------- survivors 32/50/51
def _state(snap=None, *, errors=(), regime=None, clusters=()) -> DashboardState:
    st = DashboardState(config=dict(CFG), portfolio=Portfolio(starting_cash=5000.0),
                        snapshot=snap)
    if errors is not None:
        st.record_cycle(CycleResult(at=dt.datetime(2026, 9, 15, 10, 0, tzinfo=ET),
                                    level=Level.L4_FULL, market_open=True,
                                    errors=list(errors)))
    st.regime = regime
    st.clusters = list(clusters)
    return st


def _factors(body):
    return {f["name"]: f for f in body["factors"]}


def test_a_skipped_news_poll_was_served_as_a_measured_zero():
    snap = _snap(_q("TSLA260918C00350000", expiry=dt.date(2026, 9, 18), strike=350))
    st = _state(snap, errors=[
        "ingest over budget: the chain took 41.0s against a 30s ingest budget, "
        "so news was not polled this cycle"])
    body = TestClient(create_app(st)).get("/api/blockers").json()
    news = _factors(body)["news"]
    assert news["value"] is None, "a poll that never happened scored 0%"
    assert "not polled" in news["why"]
    assert body["binding_factor"] != "news"


def test_a_polled_cycle_with_no_story_is_still_a_measured_zero():
    """The other direction: news that was read and found nothing IS a zero."""
    snap = _snap(_q("TSLA260918C00350000", expiry=dt.date(2026, 9, 18), strike=350))
    body = TestClient(create_app(_state(snap))).get("/api/blockers").json()
    assert _factors(body)["news"]["value"] == 0.0


def test_an_unread_chart_was_drawn_as_a_full_bar():
    snap = _snap(_q("TSLA260918C00350000", expiry=dt.date(2026, 9, 18), strike=350))
    body = TestClient(create_app(_state(snap))).get("/api/blockers").json()
    chart = _factors(body)["chart"]
    assert chart["value"] is None, "no chart read was served as a measured 100%"
    assert chart["assumed_for_product"] == 1.0


class _Regime:
    direction = "down"

    def factor(self, direction):
        return ((1.10, "momentum is falling, with a down view")
                if direction == "down" else
                (0.88, "momentum is falling, against a up view"))


def _bear_cluster():
    from tbot.data.news import EventClass, NewsCluster, NewsItem

    now = dt.datetime.now(dt.UTC)
    item = NewsItem(news_id="n1", source="reuters",
                    title="Tesla recalls every Model Y",
                    published_ts=now - dt.timedelta(minutes=5),
                    origin_domain="reuters.com")
    return NewsCluster(cluster_id="c1", items=[item],
                       event_class=EventClass.RECALL)


def test_a_bearish_story_was_multiplied_by_the_bullish_chart_factor():
    from tbot.compute.polarity import direction_for_cluster

    cl = _bear_cluster()
    assert direction_for_cluster(cl) == "down", "the fixture is not bearish"
    snap = _snap(_q("TSLA260918P00350000", expiry=dt.date(2026, 9, 18),
                    strike=350, right="P", delta=-0.45))
    body = TestClient(create_app(_state(snap, regime=_Regime(),
                                        clusters=[cl]))).get("/api/blockers").json()
    chart = _factors(body)["chart"]
    assert chart["value"] == 1.1, "the chart was read for an up view"
    assert "down view" in chart["why"]


def test_no_chain_is_not_a_data_factor_of_zero_that_blames_the_news():
    body = TestClient(create_app(_state(None))).get("/api/blockers").json()
    data = _factors(body)["data"]
    assert data["value"] is None, "no chain read was served as a measured 0%"
    assert "news factor is the constraint" not in body["verdict"]
    assert "chain" in body["verdict"].lower()
    assert body["current_best"] is None


def test_a_chain_that_was_read_still_carries_its_data_factor():
    snap = _snap(_q("TSLA260918C00350000", expiry=dt.date(2026, 9, 18), strike=350))
    body = TestClient(create_app(_state(snap))).get("/api/blockers").json()
    assert _factors(body)["data"]["value"] is not None
    assert body["current_best"] is not None
