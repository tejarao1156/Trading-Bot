"""Potential buys: the trades not yet justified, and what would justify them.

Measured 2026-09-04 at spot $351.55: of 31 affordable contracts inside the delta
band, 23 would clear the 75% threshold if a strong story broke, while live news
sat at 39% and those contracts needed 85%. The system was loaded, not idle, and
a blank screen could not show the difference.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.compute.contracts import ContractRow
from tbot.compute.decision import ContractSignal
from tbot.compute.gex import Walls
from tbot.compute.volatility import Richness, VolReading
from tbot.compute.watchlist import (
    MIN_SAMPLE,
    Trigger,
    build_watchlist,
    hold_horizon_years,
    touch_probability,
    trading_hours_in_year,
)
from tbot.risk.exits import ExitRules
from tbot.web.api import DashboardState, create_app

EXPIRY = dt.date(2026, 9, 11)
SPOT = 352.0
ASOF = dt.date(2026, 9, 4)
HOLD_HOURS = ExitRules().max_hold_hours


def row(strike=370.0, right="C", cost=125.0, iv=0.40, dte=7,
        spread_fraction=0.03, open_interest=5000):
    return ContractRow(
        occ_symbol=f"TSLA260911{right}{int(strike * 1000):08d}", strike=strike,
        right=right, expiry=EXPIRY, dte=dte, premium=cost / 100, cost=cost,
        bid=cost / 100 - 0.02, ask=cost / 100 + 0.02,
        spread_fraction=spread_fraction,
        volume=800, open_interest=open_interest, vol_oi=0.16, gex=1e6,
        delta=0.16, iv=iv, friction=3.0, unusual=False,
    )


def signal(confidence=0.34, *, r=None, blockers=(), action="hold", quantity=0,
           **factors):
    f = {"news_factor": 0.39, "flow_factor": 0.95, "precedent_factor": 1.0,
         "regime_factor": 1.05, "data_factor": 0.88}
    f.update(factors)
    return ContractSignal(
        row=r or row(), direction="up", confidence=confidence, action=action,
        quantity=quantity, blockers=list(blockers), **f)


# ------------------------------------------------------- the liquidity gate
def test_the_watchlist_listed_contracts_r3_rejects_at_any_confidence():
    """The module's own docstring said the input had passed the liquidity gate.
    It was a comment, not a check, and the dashboard filtered on cost alone.

    Measured on the captured chain, 2026-09-03: 9 of the 20 rows served by
    ``/api/watchlist`` were contracts R3 rejects unconditionally -- mid under
    the $0.50 premium floor, spread above 5% of mid, or open interest under 200.
    No headline at any confidence could make those tradeable, so the panel whose
    job is to name what the bot is waiting for was waiting on contracts it can
    never buy.
    """
    cheap = row(cost=25.0)                              # $0.25 mid, under the floor
    wide = row(strike=372.0, spread_fraction=0.30)      # 30% of mid
    thin = row(strike=374.0, open_interest=12)          # 12 lots outstanding
    good = row(strike=376.0)

    out = build_watchlist([signal(r=r) for r in (cheap, wide, thin, good)],
                          spot=SPOT)
    assert [w.row.occ_symbol for w in out] == [good.occ_symbol]


def test_a_row_with_no_two_sided_market_is_not_a_potential_buy():
    """Unknown is not zero and it is certainly not a spread of zero: a row with
    no spread fraction has no two-sided market to buy into."""
    assert build_watchlist([signal(r=row(spread_fraction=None))], spot=SPOT) == []


def test_the_callers_config_wins_over_the_loaded_default():
    """The gate reads the bot's own config keys, so the panel and R3 cannot
    disagree about what is liquid the way the proposer and R3 once did."""
    thin = row(open_interest=12)
    assert build_watchlist([signal(r=thin)], spot=SPOT) == []
    loose = build_watchlist([signal(r=thin)], spot=SPOT,
                            config={"min_open_interest": 10})
    assert len(loose) == 1


# ------------------------------------------------------------- probabilities
def test_a_level_at_spot_is_almost_certain_to_be_touched():
    assert touch_probability(352.0, 352.01, 0.40, 0.02) > 0.95


def test_a_distant_level_is_unlikely():
    """$400 from $352 in five days: measured at about 1%."""
    p = touch_probability(352.0, 400.0, 0.35, 5 / 365)
    assert p is not None and p < 0.10


def test_probability_comes_from_the_market_not_a_model():
    """Doubling implied volatility must raise the odds of touching.

    Taken from the contract's own implied volatility deliberately: it means the
    watchlist can never claim a move is likelier than the option's price says.
    """
    near = touch_probability(352.0, 380.0, 0.30, 0.05)
    far = touch_probability(352.0, 380.0, 0.60, 0.05)
    assert far > near


def test_an_uncomputable_probability_is_none_not_a_guess():
    """Unknown is not zero, and it is certainly not a confident 50%."""
    assert touch_probability(352.0, 380.0, 0.0, 0.05) is None
    assert touch_probability(0.0, 380.0, 0.4, 0.05) is None
    assert touch_probability(352.0, 380.0, 0.4, 0.0) is None


# ----------------------------------------------------------------- triggers
def test_a_rich_option_is_blocked_on_volatility_not_news():
    """Measured: the zero-day contract carried a 13.5-point premium over
    realised while everything from five days out was priced below it."""
    vol = VolReading(expiry=EXPIRY, dte=0, implied=0.64, realised=0.50, contracts=5)
    w = build_watchlist([signal()], spot=SPOT, vols={EXPIRY: vol})[0]
    assert w.trigger is Trigger.VOLATILITY


def test_a_thin_story_is_blocked_on_news_and_names_the_number():
    vol = VolReading(expiry=EXPIRY, dte=7, implied=0.35, realised=0.50, contracts=5)
    w = build_watchlist([signal()], spot=SPOT, vols={EXPIRY: vol})[0]
    assert w.trigger is Trigger.NEWS
    assert "85%" in w.detail or "%" in w.detail


def test_an_actionable_contract_is_marked_ready():
    s = signal(0.88, action="buy", quantity=1)
    assert build_watchlist([s], spot=SPOT)[0].trigger is Trigger.READY


def test_only_one_binding_constraint_is_named():
    """A watch listing three problems tells the operator nothing to wait for."""
    vol = VolReading(expiry=EXPIRY, dte=0, implied=0.70, realised=0.40, contracts=5)
    w = build_watchlist([signal()], spot=SPOT, vols={EXPIRY: vol},
                        regime_direction="unclear")[0]
    assert w.trigger is Trigger.VOLATILITY, "the richest constraint wins"


# -------------------------------------------------------------------- decay
def test_decay_is_reported_in_dollars_and_as_a_share_of_premium():
    """The operator asked for the money lost as expiry approaches."""
    w = build_watchlist([signal()], spot=SPOT,
                        thetas={row().occ_symbol: -0.36})[0]
    assert w.decay_per_day == pytest.approx(36.0)
    assert w.decay_fraction == pytest.approx(36.0 / 125.0)
    assert w.days_to_half == pytest.approx(0.5 / (36.0 / 125.0))
    assert "half gone in" in w.decay_note


def test_decay_is_charged_over_trading_hours_not_calendar_hours():
    w = build_watchlist([signal()], spot=SPOT,
                        thetas={row().occ_symbol: -0.65})[0]
    assert w.decay_per_hour == pytest.approx(65.0 / 6.5)


def test_a_fast_decaying_watch_is_flagged_as_a_countdown():
    """Measured: not one contract under the $150 cap decayed slower than 9% a
    day, and the median at 1-7 days was 27%."""
    w = build_watchlist([signal()], spot=SPOT,
                        thetas={row().occ_symbol: -0.36})[0]
    assert w.decay_beats_the_wait


def test_a_slow_decaying_watch_is_not_flagged():
    w = build_watchlist([signal()], spot=SPOT,
                        thetas={row().occ_symbol: -0.05})[0]
    assert not w.decay_beats_the_wait


def test_unknown_decay_says_so_rather_than_reporting_zero():
    w = build_watchlist([signal()], spot=SPOT)[0]
    assert w.decay_per_day is None
    assert w.decay_note == "decay unknown"


# ---------------------------------------------------------------- direction
def test_confidence_always_travels_with_a_direction():
    """80% confident of what? A call and a put at the same confidence are
    opposite trades."""
    call = build_watchlist([signal(r=row(right="C"))], spot=SPOT)[0]
    put = build_watchlist([signal(r=row(strike=330.0, right="P"))], spot=SPOT)[0]
    assert call.direction == "up" and put.direction == "down"
    assert "up" in call.describe() and "down" in put.describe()


# ----------------------------------------------------------------- targets
def test_the_price_target_comes_from_the_expiry_s_own_gamma_wall():
    """Pooled walls are degenerate: measured 2026-09-04 the pooled call wall and
    put wall were both $350."""
    walls = {EXPIRY: Walls(expiry=EXPIRY, spot=SPOT, call_wall=400.0,
                           put_wall=340.0, net=1e7)}
    w = build_watchlist([signal()], spot=SPOT, walls=walls)[0]
    assert w.wall == 400.0
    assert "$400" in w.target


def test_a_put_targets_the_put_wall():
    walls = {EXPIRY: Walls(expiry=EXPIRY, spot=SPOT, call_wall=400.0,
                           put_wall=340.0, net=1e7)}
    w = build_watchlist([signal(r=row(strike=330.0, right="P"))],
                        spot=SPOT, walls=walls)[0]
    assert w.wall == 340.0


def test_no_wall_in_the_expiry_says_so():
    assert "no gamma wall" in build_watchlist([signal()], spot=SPOT)[0].target


def test_a_call_target_is_never_a_decline():
    """A call profits on a rise. Live at spot $379.15, 3 of 12 call watches
    named a wall below spot as the release level -- CALL 425 target $360, and
    CALL 400 target $380, also below spot -- with a touch probability attached
    to getting there. The operator was shown a decline as the thing to wait
    for on a contract that only pays off on a rally.

    (BLIND-RUN-BCD-W3, survivor 29 / compute-market#3.)
    """
    below_spot = SPOT - 20.0
    walls = {EXPIRY: Walls(expiry=EXPIRY, spot=SPOT, call_wall=below_spot,
                           put_wall=SPOT * 0.90, net=1e7)}
    w = build_watchlist([signal(r=row(right="C"))], spot=SPOT, walls=walls)[0]
    assert w.wall is None
    assert "no gamma wall" in w.target


def test_a_put_target_is_never_a_rally():
    """A put profits on a decline, so a put wall above spot is not a release
    level for it either -- the mirror of the call defect above."""
    above_spot = SPOT + 20.0
    walls = {EXPIRY: Walls(expiry=EXPIRY, spot=SPOT, call_wall=SPOT * 1.10,
                           put_wall=above_spot, net=1e7)}
    w = build_watchlist([signal(r=row(strike=330.0, right="P"))],
                        spot=SPOT, walls=walls)[0]
    assert w.wall is None
    assert "no gamma wall" in w.target


def test_the_volatility_detail_names_the_price_richness_was_actually_judged_on():
    """Richness is judged on ``VolReading.paid``, the richer of the at-the-money
    and buyer-band readings, never the cheaper -- but the NEWS/VOLATILITY
    detail string printed ``vol.implied``, the at-the-money figure alone.

    Live, that produced a self-contradicting sentence: 'implied 42% ... to
    fall toward realised 45%' where 42% was already below 45%, because the
    verdict was actually driven by a 60%-ish buyer-band figure the operator
    never saw. (BLIND-RUN-BCD-W3, survivor 44 / compute-market#19.)
    """
    vol = VolReading(expiry=EXPIRY, dte=7, implied=0.42, realised=0.45,
                     contracts=5, buyer_implied=0.60, buyer_contracts=5)
    assert vol.paid == pytest.approx(0.60)
    assert vol.richness is Richness.RICH
    w = build_watchlist([signal()], spot=SPOT, vols={EXPIRY: vol})[0]
    assert w.trigger is Trigger.VOLATILITY
    assert "60%" in w.detail, "the figure judged rich, not the cheaper ATM one"
    assert "42%" not in w.detail


# ------------------------------------------------------------------ ranking
def test_an_unvalidated_watch_never_outranks_a_measured_one():
    """A hit rate from four watches is not a hit rate."""
    good = signal(0.50, r=row(strike=370.0))
    better = signal(0.90, r=row(strike=375.0))
    out = build_watchlist([better, good], spot=SPOT,
                          outcomes={"news": (MIN_SAMPLE + 5, 0.62)})
    assert all(w.is_validated for w in out)


def test_below_the_sample_floor_a_watch_is_labelled_unvalidated():
    w = build_watchlist([signal()], spot=SPOT, outcomes={"news": (4, 0.75)})[0]
    assert not w.is_validated
    assert "unvalidated" in w.describe()


def test_confidence_if_triggered_is_not_todays_confidence():
    """The whole point of a row is what the trade is worth if the thing it is
    waiting for happens."""
    vol = VolReading(expiry=EXPIRY, dte=7, implied=0.35, realised=0.50, contracts=5)
    w = build_watchlist([signal(0.34)], spot=SPOT, vols={EXPIRY: vol})[0]
    assert w.confidence_if_triggered > 0.34


def test_the_limit_is_respected():
    sigs = [signal(0.3 + i / 100, r=row(strike=350.0 + i)) for i in range(40)]
    assert len(build_watchlist(sigs, spot=SPOT, limit=5)) == 5


# ------------------------------------------------ the horizon behind the odds
def watch_at(years_to_expiry: float, *, iv: float = 0.40,
             level: float = SPOT * 1.03):
    """One watch on a call whose gamma wall sits at ``level``, with its odds."""
    r = row(iv=iv)
    walls = {EXPIRY: Walls(expiry=EXPIRY, spot=SPOT, call_wall=level,
                           put_wall=SPOT * 0.90, net=1e7)}
    return build_watchlist([signal(r=r)], spot=SPOT, walls=walls,
                           years_to={r.occ_symbol: years_to_expiry}, asof=ASOF)[0]


def test_the_probability_was_computed_to_expiry_not_to_the_hold_horizon():
    """The most flattering number on the dashboard, and the least honest.

    A 3% move at 40% implied is an 82% chance of being touched at some point
    before a 39-day expiry, and the panel printed that. The engine closes every
    position within ``ExitRules.max_hold_hours``, two trading hours, where the
    same move is a 3.5% chance: the displayed odds were 23 times the odds of the
    thing the bot would actually be holding for.
    """
    w = watch_at(39 / 365)
    assert w.probability is not None
    assert w.probability < 0.10, "single digit over the hold the engine allows"
    assert w.probability == pytest.approx(0.035, abs=0.005)
    assert w.probability_to_expiry == pytest.approx(0.82, abs=0.01)


def test_a_one_day_and_a_thirty_nine_day_contract_share_one_hold_window():
    """The same 3% move read 15% at 1 DTE and 82% at 39 DTE while the bot would
    have held either of them for the same two hours."""
    near, far = watch_at(1 / 365), watch_at(39 / 365)
    assert near.probability == pytest.approx(far.probability)
    assert near.probability_to_expiry == pytest.approx(0.158, abs=0.01)
    assert far.probability_to_expiry == pytest.approx(0.821, abs=0.01)


def test_an_expiry_inside_the_hold_window_shortens_the_horizon():
    """A contract with half an hour of life left cannot be held for two hours, so
    the shorter of the two is the horizon."""
    thirty_minutes = watch_at(0.5 / (24 * 365))
    assert thirty_minutes.probability < watch_at(39 / 365).probability


def test_the_odds_name_the_horizon_they_were_computed_over():
    """A probability with no horizon on it is what produced the 82%: the operator
    had no way to see which question it answered."""
    assert f"{HOLD_HOURS:.0f}h" in watch_at(39 / 365).target


def test_the_hold_horizon_is_the_one_the_exit_rules_enforce():
    """A horizon the exits do not enforce would be one the panel invented, and
    the two would drift apart the first time the limit moved."""
    assert hold_horizon_years(1.0, year=2026) == pytest.approx(
        ExitRules().max_hold_hours / trading_hours_in_year(2026))


def test_trading_hours_come_from_the_exchange_calendar_not_a_round_number():
    """2026 has 251 sessions and exactly two 13:00 closes: 1,625.5 hours, not the
    1,638 that 252 full sessions would give. At 40% implied that is a 0.99%
    one-sigma hourly move, $3.50 on a $353 underlying, which is the $3.49
    measured in risk/exits.py — the check that both modules keep one clock."""
    assert trading_hours_in_year(2026) == pytest.approx(1625.5)


# ------------------------------------------------------ served through the API
def dashboard(snapshot=None, **kw) -> DashboardState:
    return DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0,
                "max_position_fraction": 0.25, "max_cost_per_contract": 150.0,
                "max_chain_staleness_s": 1200},
        snapshot=snapshot, **kw)


def test_trigger_outcomes_were_read_by_the_watchlist_and_written_by_nothing(snapshot):
    """``DashboardState.trigger_outcomes`` was read on every request and assigned
    nowhere in the codebase, so every row reported sample 0 and no hit rate for
    as long as the panel has existed."""
    state = dashboard(snapshot)
    state.learning = {"triggers": {"chart": {"sample": 41, "hit_rate": 0.58}}}
    rows = TestClient(create_app(state)).get("/api/watchlist").json()["watches"]
    chart = [r for r in rows if r["trigger"] == "chart"]
    assert chart, "the capture has no chart read, so every row is chart-blocked"
    assert chart[0]["sample"] == 41
    assert chart[0]["hit_rate"] == 0.58
    assert chart[0]["validated"] is True


def test_a_trigger_below_the_sample_floor_keeps_its_count_and_loses_its_rate(snapshot):
    """Thirty observations is the standing floor. Twelve is a count, not a rate."""
    state = dashboard(snapshot)
    state.learning = {"triggers": {"chart": {"sample": 12, "hit_rate": 0.83}}}
    rows = TestClient(create_app(state)).get("/api/watchlist").json()["watches"]
    assert rows[0]["sample"] == 12
    assert rows[0]["hit_rate"] is None
    assert rows[0]["validated"] is False


def test_the_overall_win_rate_is_not_reported_as_a_per_trigger_hit_rate(snapshot):
    """The loop's aggregate is a real number about the bot and says nothing about
    watches waiting on volatility, so it contributes the count and no rate."""
    state = dashboard(snapshot)
    state.learning = {"usable": 44, "hit_rate": 0.61}
    rows = TestClient(create_app(state)).get("/api/watchlist").json()["watches"]
    assert rows[0]["sample"] == 44
    assert rows[0]["hit_rate"] is None
    assert rows[0]["validated"] is False


def test_the_odds_served_to_the_dashboard_carry_their_horizon(snapshot):
    """The panel renders ``probability``, so that field has to be the hold-window
    number and the expiry number has to travel beside it, named.

    ``probability`` is ``None`` whenever the nearest wall sits on the wrong side
    of spot for the contract's direction -- a decline is not a release level for
    a call, nor a rally for a put (BLIND-RUN-BCD-W3, survivor 29) -- so this only
    asserts the ordering on watches where a favourable wall actually produced
    odds. On this captured chain 8 of the 14 served rows have one; checking
    ``watches[0]`` alone is not a reliable guard against a swapped hold-window /
    to-expiry calculation, because which contract ranks first (and whether *it*
    has a favourable wall) is itself sensitive to the pricing inputs -- verified
    live, where the top-ranked row's own wall flips between favourable and not
    as the underlying's lazily-refreshed risk-free curve drifts with wall-clock
    time, independent of any defect in this module. Every row with a real wall
    is checked instead, so the assertion cannot be starved by which contract
    happens to sort first.
    """
    body = TestClient(create_app(dashboard(snapshot))).get("/api/watchlist").json()
    assert body["hold_horizon_hours"] == HOLD_HOURS
    checked = 0
    for w in body["watches"]:
        assert w["probability_horizon_hours"] == HOLD_HOURS
        if w["probability"] is not None:
            assert w["probability"] < w["probability_to_expiry"]
            checked += 1
    assert checked > 0, (
        "no served row had a favourable wall on this fixture -- the ordering "
        "invariant was not exercised at all")


def test_the_flow_factor_on_the_blockers_panel_was_a_hardcoded_constant(snapshot):
    """0.95 was a literal on the one panel whose job is to explain why the bot is
    not trading, so the fabricated number overstated the reachable ceiling.

    The measured answer is now 0.70 rather than the 0.85 this test first
    recorded, and the change is the point rather than a regression. Flow is
    measured against a contract's own tenor: this candidate expires in a day,
    where the median volume-to-open-interest is 3.0, so 1.8x is *below* its peers
    and reads as ordinary activity. Against the old fixed threshold the same
    contract read as "fresh positioning" -- which scored its expiry rather than
    its activity.
    """
    body = TestClient(create_app(dashboard(snapshot))).get("/api/blockers").json()
    flow = next(f for f in body["factors"] if f["name"] == "flow")
    assert flow["value"] == pytest.approx(0.70)
    assert "1.8x open interest" in flow["why"]
    assert "the usual at" in flow["why"], "the comparison must be visible"
    assert "TSLA260904C00402500" in flow["why"]


def test_an_unmeasurable_flow_factor_is_none_rather_than_an_optimistic_number():
    """Unknown is not 0.95, and with no chain there is nothing to measure."""
    body = TestClient(create_app(dashboard())).get("/api/blockers").json()
    flow = next(f for f in body["factors"] if f["name"] == "flow")
    assert flow["value"] is None
    assert "no chain" in flow["why"]
    assert body["binding_factor"] != "flow", "a factor with no value cannot bind"


def test_the_feature_registry_states_what_is_running(snapshot, tmp_path):
    """Every row carries a state the panel can render, and nothing is implied."""
    # The event-study row is read off ~/.trading-bot/event_study.json (EV-2): point it at an
    # empty directory so this test does not depend on whether the host has run the study.
    st = dashboard(snapshot)
    st.config = {**st.config, "data_dir": str(tmp_path)}
    body = TestClient(create_app(st)).get("/api/features").json()
    rows = body["features"]
    # OFF joined the vocabulary deliberately: the agent layer with no API key
    # is a supported configuration, and reporting that as BUILDING is the same
    # error as reporting unbuilt code as LIVE, pointing the other way.
    assert rows and all(r["state"] in {"LIVE", "OFF", "BUILDING", "PLANNED"}
                        for r in rows)
    assert all(r["name"] and "since" in r for r in rows)
    assert {"watchlist", "exits", "news ingestion"} <= {r["name"] for r in rows}
    # The roadmap still names what is not live. The historical event study is BUILDING until
    # its file exists (derived, EV-2), so "not live yet" is either state; a registry listing
    # only what works would leave the gap to silence.
    assert any(r["state"] in {"PLANNED", "BUILDING"} for r in rows)


def test_a_feature_with_no_call_site_is_not_reported_live(snapshot):
    """This repository's recurring defect is correct code that nothing calls: the
    reflection log had no writer and the LLM panel had zero call sites, and both
    had passing tests. Built is not live.

    (D12, 25 Nov 2026: the "LLM rotation" row this test first used went with the model
    layer. The strategy lab, its next stand-in, went with the removal of 5 Dec 2026, group G1. The
    Postgres storage row is the same kind of row: derived from the running process.)"""
    st = dashboard(snapshot)

    # No mirror status published: nothing is established. It must not read LIVE.
    st.mirror_status = None
    off = TestClient(create_app(st)).get("/api/features").json()
    assert {r["name"]: r for r in off["features"]}["Postgres storage"]["state"] != "LIVE"

    # A mirror that is enabled and connected: the row is DERIVED from the running process, so it
    # must follow reality rather than a hand-written constant.
    st.mirror_status = {"enabled": True, "connected": True, "tables": ["fill"], "behind_rows": 0,
                        "stalled": {}, "last_write_age_s": 5.0, "last_statement_ok": True}
    on = TestClient(create_app(st)).get("/api/features").json()
    assert {r["name"]: r for r in on["features"]}["Postgres storage"]["state"] == "LIVE"


def test_flow_is_measured_against_the_contracts_own_tenor():
    """Volume is one day's trading; open interest accumulates over a contract's
    whole life. So the ratio falls with tenor by construction, and steeply --
    measured on the live chain, a median of 2.10 at 2-7 days against 0.34 at
    22-45.

    A fixed threshold therefore scores expiry rather than activity, and the bias
    runs directly against the per-contract budget being raised to reach
    longer-dated contracts, whose whole appeal is a third of the decay rate.
    """
    import datetime as dt

    from tbot.compute.contracts import ContractRow
    from tbot.compute.decision import _flow_factor, typical_vol_oi

    def row(dte, vol_oi):
        return ContractRow(
            occ_symbol="TSLA260918C00370000", strike=370.0, right="C",
            expiry=dt.date(2026, 9, 18), dte=dte, premium=3.0, cost=300.0,
            bid=2.95, ask=3.05, spread_fraction=0.03, volume=vol_oi * 1000,
            open_interest=1000, vol_oi=vol_oi, gex=1e6, delta=0.35, iv=0.45,
            friction=12.0, unusual=False)

    # A 30-day contract at 0.60 is roughly twice as busy as its peers...
    long_busy, why_long = _flow_factor(row(30, 0.60), "up")
    # ...while a 3-day contract at 1.5 is below its own median of 2.10.
    short_quiet, _ = _flow_factor(row(3, 1.50), "up")

    assert long_busy > short_quiet, (
        "a raw ratio would rank these the other way round, on tenor alone"
    )
    assert "the usual at 30d" in why_long

    assert typical_vol_oi(3) > typical_vol_oi(30) > typical_vol_oi(200)


def test_a_contract_far_above_its_tenors_median_still_reads_as_heavy():
    import datetime as dt

    from tbot.compute.contracts import ContractRow
    from tbot.compute.decision import _flow_factor

    r = ContractRow(
        occ_symbol="TSLA261016C00400000", strike=400.0, right="C",
        expiry=dt.date(2026, 10, 16), dte=38, premium=3.0, cost=300.0,
        bid=2.95, ask=3.05, spread_fraction=0.03, volume=2000,
        open_interest=1000, vol_oi=2.0, gex=1e6, delta=0.3, iv=0.45,
        friction=12.0, unusual=True)
    value, why = _flow_factor(r, "up")
    assert value == 0.95
    assert "heavy fresh positioning" in why
