"""Multi-path conviction: news is evidence, not a gate."""
import pytest

from tbot.compute.conviction import (
    CHART_CAP_WHEN_LIVE,
    chart_path,
    combine_paths,
    news_path,
)
from tbot.compute.regime import Extension, Momentum, Regime


def _regime(momentum, extension, *, rsi=None, hist=None, crossed=None, bars=300):
    return Regime(momentum=momentum, extension=extension, rsi=rsi,
                  macd_line=None, macd_signal=None, macd_histogram=hist,
                  bars_used=bars, just_crossed=crossed)


# ------------------------------------------------------- news is no longer a gate
def test_a_strong_chart_can_act_without_any_news():
    """The defect this module exists to fix.

    News entered confidence as a multiplier, so a perfect technical setup with
    no headline scored 0.19 x 0.95 x 1.0 x 0.90 = 0.16 against a 0.75 threshold
    and could never trade. Tesla files an 8-K a median of 21 days apart, so on a
    median day the gate was shut and the bot did nothing -- which is exactly what
    four days of live running produced: zero orders.
    """
    quiet_news = news_path(0.19, "unclear", "watch")
    strong_chart = chart_path(_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82))

    c = combine_paths([quiet_news, strong_chart])
    assert c.direction == "up"
    assert c.carried_by == "chart"
    assert c.score > 0.60, "the chart must be able to carry a trade on its own"


def test_a_strong_story_still_acts_with_no_chart_at_all():
    """The reverse must keep working. Intraday bars have been unavailable for the
    whole life of this bot, and a missing chart must not veto a real headline."""
    c = combine_paths([news_path(0.88, "up", "act"), chart_path(None)])
    assert c.carried_by == "news"
    assert c.score == pytest.approx(0.88)
    assert c.agreement == "single"


def test_a_missing_chart_neither_passes_nor_vetoes():
    """Absent evidence is absent. Not 1.0, which passes silently; not 0.0, which
    vetoes silently. Both are claims about a thing we did not observe."""
    p = chart_path(None)
    assert not p.is_directional
    assert p.score == 0.0
    assert "no chart read" in p.why

    with_news = combine_paths([news_path(0.80, "up"), p])
    alone = combine_paths([news_path(0.80, "up")])
    assert with_news.score == pytest.approx(alone.score), (
        "an unobserved path changed the answer"
    )


def test_an_ambiguous_chart_supplies_no_direction():
    """Regime.direction is strict on purpose: momentum and extension must agree."""
    p = chart_path(_regime(Momentum.RISING, Extension.NEUTRAL, rsi=55))
    assert not p.is_directional


# ------------------------------------------------------------------- agreement
def test_two_agreeing_paths_are_worth_more_than_either_alone():
    """News and price action are independent observations of the same market."""
    news = news_path(0.60, "up")
    chart = chart_path(_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=78))
    c = combine_paths([news, chart])
    assert c.agreement == "agreed"
    assert c.direction == "up"
    assert c.score > max(news.score, chart.score)
    assert c.score <= 1.0


def test_agreement_can_never_exceed_certainty():
    c = combine_paths([news_path(0.95, "up"),
                       chart_path(_regime(Momentum.RISING, Extension.OVERBOUGHT,
                                          rsi=95))])
    assert c.score <= 1.0


# ------------------------------------------------------------------- conflict
def test_conflicting_paths_are_discounted_not_averaged():
    """If the chart says up while the news says down, something is unresolved.

    A penalty rather than a veto: disagreement is not proof the stronger evidence
    is wrong, but it is genuinely less informative than one clean signal.

    The fixture used to make the chart disagree with a FALLING + OVERSOLD
    regime. The chart no longer originates a "down" view at all -- that leg
    rested on the overlapping-window sample the bar study discards, while the
    independent sample says oversold goes *up* 56% of the time, so the chart was
    declaring a direction its own measurement contradicts. Conflict is now built
    the only way it can still occur: news down against an up chart.
    """
    c = combine_paths([news_path(0.80, "down"),
                       chart_path(_regime(Momentum.RISING, Extension.OVERBOUGHT,
                                          rsi=82))])
    assert c.agreement == "conflicted"
    assert c.direction == "down", "the stronger path still sets the direction"
    assert c.score < 0.80
    assert "conflicting" in c.why


def test_a_conflict_records_both_sides():
    """A decision must be readable back to the evidence that made it."""
    c = combine_paths([news_path(0.80, "down"),
                       chart_path(_regime(Momentum.RISING, Extension.OVERBOUGHT,
                                          rsi=82))])
    assert {p.name for p in c.paths} == {"news", "chart"}
    assert "up" in c.why, "the losing side must still be readable in the why"


# --------------------------------------------------------------------- the cap
def test_the_chart_alone_cannot_open_a_position_once_money_is_real():
    """The chart has no measured standalone edge and this must not pretend it does.

    Over 4,626 five-minute and 5,085 hourly bars, 42 rules were tested; with
    overlapping windows removed exactly one survived, which is what chance
    predicts. Buying oversold measured *inverse*, 40% against a 50% base.

    So outside learning mode the chart is capped below the 0.75 action threshold:
    it can raise a trade the news path was already close on -- the tiebreaker
    role its own measurement supports -- and it cannot open one alone until the
    readiness gate promotes it.
    """
    hot = _regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=95)
    capped = chart_path(hot, cap=CHART_CAP_WHEN_LIVE)
    assert capped.score <= CHART_CAP_WHEN_LIVE
    assert CHART_CAP_WHEN_LIVE < 0.75, "the cap must sit below the act threshold"

    alone = combine_paths([capped])
    assert alone.score < 0.75, "capped chart must not clear the threshold alone"


def test_learning_mode_leaves_the_cap_off_so_the_path_can_be_measured():
    """Refusing to measure it would be as dishonest as trusting it.

    Learning mode risks no money and records every outcome, which is the only
    way the readiness gate can ever have thirty observations to rule on.
    """
    hot = _regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=95)
    assert chart_path(hot).score > CHART_CAP_WHEN_LIVE


# -------------------------------------------------------------------- provenance
def test_the_carrying_path_is_always_recorded():
    """Without this the paths average into one number and a path that never works
    is indistinguishable from one that always does."""
    assert combine_paths([news_path(0.9, "up")]).carried_by == "news"
    # Rising + overbought, because that is the one side the chart still
    # originates: the oversold leg rested on the sample the bar study discards.
    assert combine_paths([
        chart_path(_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=88))
    ]).carried_by == "chart"
    both = combine_paths([news_path(0.5, "up"),
                          chart_path(_regime(Momentum.RISING,
                                             Extension.OVERBOUGHT, rsi=80))])
    assert both.carried_by == "news+chart"


def test_no_evidence_at_all_is_not_a_trade():
    c = combine_paths([news_path(0.0, "unclear"), chart_path(None)])
    assert not c.is_actionable
    assert c.direction == "unclear"
    assert c.carried_by == "none"


def test_a_fresh_crossover_adds_a_little_and_only_a_little():
    """Confirmation, not independent evidence."""
    plain = chart_path(_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=75))
    crossed = chart_path(_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=75,
                                 hist=0.4, crossed="up"))
    assert 0 < crossed.score - plain.score <= 0.06


# ------------------------------------- the chart must not be counted twice
def _row():
    import datetime as dt

    from tbot.compute.contracts import ContractRow
    return ContractRow(
        occ_symbol="TSLA260918C00370000", strike=370.0, right="C",
        expiry=dt.date(2026, 9, 18), dte=10, premium=3.20, cost=320.0,
        bid=3.15, ask=3.25, spread_fraction=0.031, volume=9000,
        open_interest=4000, vol_oi=2.25, gex=1e6, delta=0.35, iv=0.45,
        friction=14.0, unusual=True)


def _quiet_news():
    from tbot.compute.confidence import Action, ConfidenceReading
    return ConfidenceReading(
        confidence=0.19, band="watch", action=Action.WATCH, direction="unclear",
        timing="none", size_multiplier=1.0, meaning="", reasons=[], blockers=[],
        data=None, suggestion=None)


class _Data:
    score = 0.90
    label = "good"
    is_tradeable = True


def test_the_chart_is_not_counted_both_as_conviction_and_as_a_multiplier():
    """One reading must not both raise and lower the same score.

    Measured on a live example: the chart supplied "RSI 82, momentum and
    extension agree" for a conviction of 0.776, and then `regime.factor` applied
    0.85 for "already overbought, so the move may be late" -- the same evidence
    used twice, in opposite directions.

    `regime.factor` asks "the direction came from somewhere else, does the chart
    agree?". That question has no meaning when the chart is where the direction
    came from.
    """
    from tbot.compute.decision import score_contract
    from tbot.compute.regime import Extension, Momentum, Regime

    hot = Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                 rsi=82, macd_line=0.5, macd_signal=0.3, macd_histogram=0.2,
                 bars_used=300)
    s = score_contract(_row(), _quiet_news(), regime=hot, data=_Data(),
                       chart_cap=1.0)
    assert s.carried_by == "chart"
    assert s.regime_factor == 1.0, "the chart was applied a second time"
    assert "already counted" in " ".join(s.reasons)


def test_the_chart_still_modifies_a_direction_that_came_from_the_news():
    """The tiebreaker role is the one its measurement supports, and it stays."""
    from tbot.compute.confidence import Action, ConfidenceReading
    from tbot.compute.decision import score_contract
    from tbot.compute.regime import Extension, Momentum, Regime

    strong_news = ConfidenceReading(
        confidence=0.92, band="act", action=Action.NORMAL, direction="up",
        timing="now", size_multiplier=1.0, meaning="", reasons=[], blockers=[],
        data=None, suggestion=None)
    against = Regime(momentum=Momentum.FALLING, extension=Extension.NEUTRAL,
                     rsi=44, macd_line=-0.2, macd_signal=0.1,
                     macd_histogram=-0.3, bars_used=300)
    s = score_contract(_row(), strong_news, regime=against, data=_Data())
    assert s.carried_by == "news"
    assert s.regime_factor < 1.0, "a disagreeing chart must still count against"


def test_the_chart_alone_needs_an_extreme_reading_to_open_a_position():
    """Measured response curve, quiet news and good data throughout:

        RSI 72 -> conviction 0.596, confidence 0.510, hold
        RSI 82 -> conviction 0.776, confidence 0.663, hold
        RSI 88 -> conviction 0.884, confidence 0.756, BUY
    """
    from tbot.compute.decision import score_contract
    from tbot.compute.regime import Extension, Momentum, Regime

    def at(rsi):
        r = Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                   rsi=rsi, macd_line=0.5, macd_signal=0.3, macd_histogram=0.2,
                   bars_used=300)
        return score_contract(_row(), _quiet_news(), regime=r, data=_Data(),
                              chart_cap=1.0)

    assert at(72).action == "hold"
    assert at(82).action == "hold"
    assert at(88).action == "buy", "an extreme chart must be able to act"
    assert at(88).direction == "up"


def test_under_the_live_cap_the_chart_can_never_open_a_position_alone():
    from tbot.compute.conviction import CHART_CAP_WHEN_LIVE
    from tbot.compute.decision import score_contract
    from tbot.compute.regime import Extension, Momentum, Regime

    extreme = Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                     rsi=99, macd_line=0.9, macd_signal=0.1,
                     macd_histogram=0.8, bars_used=300)
    s = score_contract(_row(), _quiet_news(), regime=extreme, data=_Data(),
                       chart_cap=CHART_CAP_WHEN_LIVE)
    assert s.action == "hold"


def test_the_chart_cap_sat_above_the_act_threshold_and_could_open_a_position_alone():
    """The invariant, asserted as a relationship rather than as two numbers.

    `CHART_CAP_WHEN_LIVE` is documented as sitting "below the 0.75 action
    threshold on purpose: the chart cannot open a position on its own". Two
    things broke that and neither raised anything.

    First, the cap was read off `learning_mode`: `1.0 if learning else
    CHART_CAP_WHEN_LIVE`. Learning mode is on permanently at the operator's
    request, so the ceiling that exists for real money was lifted to 1.0 at
    exactly the moment real money could move.

    Second, the threshold moved and the cap did not. 0.44 is the only workable
    one -- the six real trades in the ledger scored 0.5264-0.5500 against a
    ceiling of 0.621 with perfect news, so 0.60 or 0.75 makes trading
    arithmetically impossible -- and against 0.44 the 0.60 cap is *above* the
    bar. `combine_paths` returns a lone directional path's score unchanged, so
    on a chart-only cycle the chart's score is the conviction, and a cap above
    the bar means it can clear it by itself.

    So the check is not "is the cap 0.35". It is: whenever `dry_run` is False,
    for whatever threshold that configuration ends up acting on, the chart's
    ceiling is strictly below it.
    """
    from tbot.app import decision_levels
    from tbot.compute.decision import ACT_THRESHOLD
    from tbot.config import load_config

    # Every combination that can put money at risk, including a settings row
    # that tries to raise the ceiling past the bar by hand.
    for learning in (True, False):
        for configured in (0.35, 0.60, 0.95, 0.001):
            for threshold in (0.30, 0.44, 0.55, 0.75, 0.99):
                cfg = {"dry_run": False, "learning_mode": learning,
                       "chart_cap": configured,
                       "learning_act_threshold": threshold}
                cap, bar = decision_levels(cfg)
                assert bar == (threshold if learning else ACT_THRESHOLD)
                assert cap < bar, (
                    f"learning={learning} chart_cap={configured} "
                    f"threshold={threshold}: a cap of {cap} against a bar of "
                    f"{bar} lets the chart act alone")

    # The shipped configuration, named so the regression is legible: the exact
    # pair that was live when this was found.
    shipped = load_config(env={})
    cap, bar = decision_levels({**shipped, "dry_run": False})
    # 0.40 since 2026-09-17 (operator: act at 40-50% during learning so the
    # readiness gate actually receives observations); 0.33 since 2026-11-02
    # (SENSITIVITY-1102, a further bounded ~0.07 step -- see config.py; not
    # 0.30, which would sit exactly on config_table.BOUNDS's own floor for
    # this key and on lab_gates.EXPLORE's bar). The property under test is
    # unchanged: the cap must stay strictly below whatever bar is in force,
    # so a chart-only cycle cannot open a position by itself.
    # The cap is DERIVED from the bar (min(chart_cap, 0.80 * bar)), so moving
    # the threshold moves the cap on its own -- 0.40 -> 0.32, now 0.33 ->
    # 0.264 -- the mechanism working, not a regression. Asserting the literal
    # 0.35 pinned a number that is downstream of another number, which is how
    # this test would break every time the bar moves while the property it
    # guards holds fine.
    assert bar == 0.33
    assert cap < bar, "the chart alone can clear the bar"
    assert cap == pytest.approx(min(0.35, 0.80 * bar))
    assert cap < bar

    # And learning mode keeps its other effects. With no money at risk the cap
    # is lifted, because collecting the thirty graded outcomes the readiness
    # gate needs is the entire point of running uncapped.
    assert decision_levels({**shipped, "dry_run": True}) == (1.0, 0.33)


def test_under_the_live_cap_the_chart_cannot_act_alone_at_the_learning_threshold():
    """The same invariant at the level that actually places the order.

    The test above is arithmetic on two floats. This one runs the scorer at the
    threshold the bot really acts on, with a chart pinned at RSI 99 -- the
    strongest reading the path can produce -- and no other path holding a view.
    """
    from tbot.app import decision_levels
    from tbot.compute.decision import score_contract
    from tbot.config import load_config

    extreme = Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                     rsi=99, macd_line=0.9, macd_signal=0.1,
                     macd_histogram=0.8, bars_used=300)
    cfg = {**load_config(env={}), "dry_run": False}
    cap, bar = decision_levels(cfg)
    s = score_contract(_row(), _quiet_news(), regime=extreme, data=_Data(),
                       chart_cap=cap, act_threshold=bar)
    assert s.action == "hold", (
        f"a chart-only cycle cleared {bar} at a cap of {cap}")


# ------------------------------------ the volatility re-weight and its threshold
def _signal(confidence, action, *, expiry):
    from tbot.compute.contracts import ContractRow
    from tbot.compute.decision import ContractSignal

    row = ContractRow(
        occ_symbol="TSLA260911C00360000", strike=360.0, right="C", expiry=expiry,
        dte=3, premium=3.0, cost=300.0, bid=2.95, ask=3.05, spread_fraction=0.033,
        volume=9000.0, open_interest=2000.0, vol_oi=4.5, gex=0.0, delta=0.45,
        iv=0.44, friction=10.0, unusual=True)
    return ContractSignal(
        row=row, direction="up", confidence=confidence, news_factor=0.2,
        flow_factor=0.95, precedent_factor=1.0, regime_factor=1.0,
        data_factor=0.9, action=action, quantity=1 if action == "buy" else 0)


class _Cheap:
    """A cheap expiry: the 1.10x case, and the only one that reaches the bug."""

    richness = "cheap"
    buyer_factor = 1.10


def test_the_volatility_re_weight_does_not_re_impose_the_live_threshold():
    """The mistake: ranked at 0.55 in learning mode, re-thresholded at 0.75.

    `action` is a stored field, so it has to be recomputed when the volatility
    factor changes the confidence -- but the recompute was hardcoded to the live
    ACT_THRESHOLD of 0.75 while `rank_contracts` had been called at the learning
    threshold of 0.55. A signal scored 0.60, ranked "buy", re-weighted upward by
    a cheap expiry to 0.66, and silently turned back to "hold": the two
    disagreed by exactly the range the learning run exists to explore. It bit
    only where a volatility factor applied, which is precisely the CHEAP front
    expiry the structural thesis is built around.
    """
    import datetime as dt

    from tbot.compute.decision import ACT_THRESHOLD, apply_volatility

    expiry = dt.date(2026, 9, 11)
    sig = _signal(0.60, "buy", expiry=expiry)
    out = apply_volatility([sig], {expiry: _Cheap()}, act_threshold=0.55)
    assert out[0].confidence == pytest.approx(0.66)
    assert out[0].action == "buy", "the learning threshold was overridden"
    assert out[0].quantity == 1

    # And the live threshold still governs when that is the one in force.
    live = apply_volatility([sig], {expiry: _Cheap()}, act_threshold=ACT_THRESHOLD)
    assert live[0].action == "hold"


def test_the_re_weight_can_withdraw_an_action_but_never_create_one():
    """Deliberate asymmetry: a signal that failed its own threshold on the
    evidence is not lifted over it by a relative-value multiplier capped at
    1.10."""
    import datetime as dt

    from tbot.compute.decision import apply_volatility

    expiry = dt.date(2026, 9, 11)
    held = _signal(0.52, "hold", expiry=expiry)
    out = apply_volatility([held], {expiry: _Cheap()}, act_threshold=0.55)
    assert out[0].confidence > 0.55
    assert out[0].action == "hold"


# ------------------------------ the chart is one instrument, not two paths
def _hot_chart(rsi=82.0):
    from tbot.compute.regime import Extension, Momentum, Regime
    return Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                  rsi=rsi, macd_line=0.5, macd_signal=0.3, macd_histogram=0.2,
                  bars_used=300)


def _cheap_front():
    import datetime as dt

    from tbot.compute.volatility import VolReading
    return {dt.date(2026, 9, 11): VolReading(
        expiry=dt.date(2026, 9, 11), dte=3, implied=0.30, realised=0.50,
        contracts=40)}


def test_a_structural_reading_was_scored_as_news_and_the_chart_counted_twice():
    """The structural thesis takes its direction from the chart, then the chart
    was appended beside it as an *independent* corroborating path.

    Measured through `structural_reading` at RSI 82 on a cheap front expiry: the
    reading is 0.80 and `chart_path` is 0.776, and the noisy-OR combination
    returned 0.955 -- one instrument read twice and treated as two witnesses.
    The trade was then recorded as ``carried_by="news+chart"`` on a cycle where
    no news cleared the 40% floor at all, so the learning loop was crediting the
    news path for trades news had no part in.
    """
    from tbot.compute.decision import score_contract
    from tbot.compute.marketview import structural_reading

    chart = _hot_chart()
    reading = structural_reading(_cheap_front(), chart, _Data())
    assert reading is not None
    s = score_contract(_row(), reading, regime=chart, data=_Data(), chart_cap=1.0)
    assert "news" not in s.carried_by, (
        "a structural trade recorded as news when news carried nothing")
    assert s.conviction_factor <= round(reading.confidence, 4) + 1e-9, (
        "the chart supplied the direction and then corroborated itself")


def test_a_conflicting_chart_was_priced_once_in_the_conviction_and_again_as_a_factor():
    """One observation, two deductions.

    Measured: news at 0.90 against a directional chart at RSI 18. `combine_paths`
    discounted the news path to 0.63 for the conflict, and `regime.factor` then
    multiplied by 0.88 again for "momentum is falling, against a up view" --
    0.616 of the news score charged for a single disagreement, because the
    guard on `regime.factor` tested the carrying path's *name* and a conflicted
    conviction is still carried by news.
    """
    from tbot.compute.confidence import Action, ConfidenceReading
    from tbot.compute.decision import score_contract
    from tbot.compute.regime import Extension, Momentum, Regime

    # News down against an up chart. The sides used to be the other way round,
    # with a FALLING + OVERSOLD chart supplying "down" -- a leg the chart no
    # longer has, because it rested on the overlapping-window sample the bar
    # study discards while the independent sample says oversold goes *up*.
    news = ConfidenceReading(
        confidence=0.90, band="strong", action=Action.NORMAL, direction="down",
        timing="unscheduled", size_multiplier=1.0, meaning="", reasons=[],
        blockers=[], data=None, suggestion=None)
    against = Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                     rsi=82, macd_line=0.5, macd_signal=0.3,
                     macd_histogram=0.2, bars_used=300)
    s = score_contract(_row(), news, regime=against, data=_Data(), chart_cap=1.0)

    assert s.agreement == "conflicted"
    assert s.conviction_factor == pytest.approx(0.63), "the conflict is priced here"
    assert s.regime_factor == 1.0, "and it was priced a second time"


def test_the_capability_ceiling_stopped_at_the_news_path():
    """The ladder's ceiling is its statement that the system is unfit to be
    confident, and it bound one of the three paths that can open a position.

    It was applied inside `score_cluster`, which scores news. On an L3_REDUCED
    cycle -- ceiling 0.75 -- the chart path was uncapped and still reached 0.884
    at RSI 88, which clears the 0.75 act threshold on its own.
    """
    from tbot.compute.decision import score_contract
    from tbot.compute.marketview import chart_only_reading

    chart = _hot_chart(88.0)
    reading = chart_only_reading(chart, _Data(), ceiling=0.75)
    assert reading is not None
    s = score_contract(_row(), reading, regime=chart, data=_Data(), chart_cap=1.0)
    assert s.conviction_factor <= 0.75, (
        "a degraded cycle reached a conviction the ladder had ruled out")
    assert s.action == "hold"


def test_the_structural_reading_ignored_the_ceiling_it_was_built_under(snapshot):
    """`build_view` took `confidence_ceiling` and spent it on `score_cluster`.

    Measured through `build_view` with `confidence_ceiling=0.60`: the structural
    reading came back at 0.80, above the ceiling and inside the ACT band, on a
    cycle the ladder had declared degraded.
    """
    import datetime as dt

    from tbot.compute.marketview import build_view

    closes = [300.0]
    for i in range(29):
        closes.append(closes[-1] * (1.06 if i % 2 else 1 / 1.06))
    view = build_view(snapshot, [], now=dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC),
                      chart=_hot_chart(), sources_agreeing=2,
                      daily_closes=closes, confidence_ceiling=0.60)

    assert view.carried_by == "structure"
    assert view.reading.confidence <= 0.60
    assert view.reading.ceiling == 0.60, "and it travels on to the scoring"


# ------------------------------- blockers must reach every path, not just news
def test_a_scheduled_event_under_the_lean_floor_was_never_blocked():
    """The blocker was raised only when the band's own action was already SMALL
    or NORMAL, so it existed from 0.60 up and nowhere below.

    A scheduled cluster at 0.45 is above the 0.40 news floor `build_view`
    applies, so it is selected, and it produced a reading whose `blockers` list
    was empty. `score_contract` copies that list, the chart then carried the
    conviction over the threshold, and the bot bought into a foreseeable event
    -- the exact thing the blocker exists to prevent.
    """
    from tbot.compute.confidence import explain
    from tbot.compute.decision import score_contract
    from tbot.data.events import Timing

    reading = explain(0.45, direction="up", timing=Timing.SCHEDULED,
                      components={}, sources=["x"], data=None)
    assert reading.blockers, "a scheduled event is priced at every confidence"

    s = score_contract(_row(), reading, regime=_hot_chart(88.0), data=_Data(),
                       chart_cap=1.0)
    assert s.confidence >= 0.75, "the chart really does carry it over the bar"
    assert not s.is_actionable
    assert s.action == "hold"


def test_the_blackout_window_reached_only_the_news_path(snapshot):
    """Inside the Q3 2026 deliveries blackout, a structural thesis was unblocked.

    `build_view` passed `in_event_window` to the news `explain` and to nothing
    else, so on the days the blackout exists for -- when the premium is building
    into a known event -- the structural and chart paths were free to open a
    position. Measured through `build_view` at 2026-10-01 14:00 UTC, inside the
    2026-09-30/2026-10-03 window: the reading came back at 0.80 with an empty
    blockers list and `is_actionable` True.

    Updated 2026-10-01 (R17D-A): the deliveries blackout is now the half hour
    from the release minute, so the instant moved from the day before the
    release (no longer a blackout) to 09:15 ET on release day, 13:15 UTC,
    inside 09:01-09:31. The defect it guards is unchanged.
    """
    import datetime as dt

    from tbot.compute.marketview import build_view

    closes = [300.0]
    for i in range(29):                       # ~92% realised: the front is CHEAP
        closes.append(closes[-1] * (1.06 if i % 2 else 1 / 1.06))
    view = build_view(
        snapshot, [], now=dt.datetime(2026, 10, 2, 13, 15, tzinfo=dt.UTC),
        chart=_hot_chart(), sources_agreeing=2, daily_closes=closes)

    assert view.carried_by == "structure"
    assert view.reading is not None
    assert any("blackout" in b for b in view.reading.blockers)
    assert not view.reading.is_actionable


# ---------------------------------- the gamma read reached no live decision
def _gamma(regime="positive", *, spot=368.23, flip=350.62, net_gex=411_134_041.0):
    """A gamma read shaped like the live one.

    The numbers are the live bot's own, read from ``/api/market`` at
    2026-09-09 06:36 UTC: spot $368.23, flip $350.62, net GEX +$411.1M. Both
    measures therefore say POSITIVE and the read is certain.
    """
    from tbot.compute.gex import GammaRegime, RegimeRead

    return RegimeRead(regime=GammaRegime(regime), spot=spot, flip=flip,
                      flip_low=flip - 0.85, flip_high=flip + 0.85,
                      net_gex=net_gex, coverage=0.63)


def test_the_gamma_read_reached_no_live_trading_decision():
    """`read_gamma_regime` ran every cycle and nothing traded on it.

    Its only consumers were two paper lab books and one line of an LLM prompt.
    `score_contract`'s product was conviction x flow x precedent x chart x data
    -- gamma entered no factor and no gate, so a book sitting 7.8% above its
    flip with dealers damping every move scored exactly the same as one below
    it.

    Wired where the reading's own docstring says it belongs: whether buying
    premium makes sense. Every order this engine writes is `Side.BUY` (see the
    proposer in `app.py`), so damped realised movement bears on all of them
    equally and on none of them directionally.

    Measured on the chart-alone response curve this file already pins: RSI 88
    scores 0.756 and buys; under a certain positive-gamma read it is 0.680 and
    holds.
    """
    from tbot.compute.decision import score_contract

    chart = _hot_chart(88.0)
    base = score_contract(_row(), _quiet_news(), regime=chart, data=_Data(),
                          chart_cap=1.0)
    assert base.action == "buy" and base.gamma_factor == 1.0

    damped = score_contract(_row(), _quiet_news(), regime=chart, data=_Data(),
                            chart_cap=1.0, gamma=_gamma("positive"))
    assert damped.gamma_factor == 0.90
    assert damped.confidence == pytest.approx(round(base.confidence * 0.90, 4))
    assert damped.action == "hold", "the gamma read still reaches no decision"
    assert any("dampen" in r for r in damped.reasons), "and no record of why"


def test_gamma_can_never_supply_a_direction():
    """It is a volatility reading. Enforced structurally, not by convention.

    `_gamma_factor` is given the regime read and nothing else -- no direction,
    no contract -- so there is no argument through which it could express a
    view on which way the stock goes, and the same number is charged to a call
    bought on an up view and a put bought on a down one.
    """
    import dataclasses
    import inspect

    from tbot.compute.confidence import Action, ConfidenceReading
    from tbot.compute.decision import _gamma_factor, score_contract

    assert list(inspect.signature(_gamma_factor).parameters) == ["gamma"], (
        "gamma must not be able to see the direction it is being applied to")

    down = ConfidenceReading(
        confidence=0.92, band="act", action=Action.NORMAL, direction="down",
        timing="now", size_multiplier=1.0, meaning="", reasons=[], blockers=[],
        data=None, suggestion=None)
    up = dataclasses.replace(down, direction="up")

    for regime in ("positive", "negative", "unknown"):
        g = _gamma(regime)
        a = score_contract(_row(), up, data=_Data(), gamma=g)
        b = score_contract(_row(), down, data=_Data(), gamma=g)
        assert a.gamma_factor == b.gamma_factor
        assert a.direction == "up" and b.direction == "down", (
            "gamma moved the direction")


def test_gamma_can_withdraw_a_trade_but_never_create_one():
    """The same asymmetry `apply_volatility` already has, and for the reason.

    A signal that failed its threshold on the evidence must not be lifted over
    it by a market-structure multiplier. So the factor is bounded on both
    sides and its ceiling is exactly 1.0: negative gamma is recorded in the
    reasons and priced at neutral, because a bonus for it would be an invented
    edge and there are no resolved trades to measure one from.
    """
    from tbot.compute.decision import GAMMA_DAMPED_FACTOR, _gamma_factor

    for regime in ("positive", "negative", "unknown"):
        for net in (411_134_041.0, -411_134_041.0):
            f, why = _gamma_factor(_gamma(regime, net_gex=net))
            assert GAMMA_DAMPED_FACTOR <= f <= 1.0, f"{regime}/{net} broke the bound"
            assert why
    assert _gamma_factor(None)[0] <= 1.0


def test_a_contradicted_gamma_read_is_recorded_and_not_priced():
    """The two measures of the regime can disagree, and then neither is used.

    The flip level and the net GEX sign are independent. Measured 2026-09-04:
    spot sat 0.7% above the flip while net GEX was -$101.8M. `RegimeRead`
    already refuses to resolve that by preference; the factor must not resolve
    it either, so it charges nothing and says the two disagree.
    """
    from tbot.compute.decision import _gamma_factor

    contradicted = _gamma("positive", net_gex=-101_800_000.0)
    assert not contradicted.is_certain
    f, why = _gamma_factor(contradicted)
    assert f == 1.0, "a contradiction was resolved by preference"
    assert "disagree" in why

    f, why = _gamma_factor(_gamma("unknown"))
    assert f == 1.0
    assert "undetermined" in why


def test_an_absent_gamma_read_is_stated_rather_than_silently_neutral():
    """Unknown is not zero, and it is not silence either.

    A caller that does not supply the read gets 1.0 -- an unobserved volatility
    regime is not evidence against a trade -- but the absence is written into
    the reasons, so a live signal reading "no gamma regime read supplied" is
    the visible symptom of the wiring having gone again.
    """
    from tbot.compute.decision import score_contract

    s = score_contract(_row(), _quiet_news(), regime=_hot_chart(88.0),
                       data=_Data(), chart_cap=1.0)
    assert s.gamma_factor == 1.0
    assert any("no gamma regime read" in r for r in s.reasons)


def test_rank_contracts_carries_the_gamma_read_down_to_every_contract():
    """The proposer ranks; a parameter that stops at `rank_contracts` leaves
    the read as unwired as it was before."""
    from tbot.compute.decision import rank_contracts

    signals = rank_contracts([_row()], _quiet_news(), regime=_hot_chart(88.0),
                             data=_Data(), chart_cap=1.0, show_threshold=0.0,
                             gamma=_gamma("positive"))
    assert signals and signals[0].gamma_factor == 0.90


def test_the_live_book_is_in_a_certain_positive_gamma_regime(snapshot):
    """Not a hypothetical: both books measured are the case that now bites.

    The 2026-09-03 fixture: spot $372.81, flip $343.53 [$341.88-$343.53], net
    GEX +$734.6M -- 7.9% above the flip with both measures agreeing. (Those
    three figures were $343.78, $342.08-$343.78 and +$724.4M until gamma was
    recomputed at the spot rather than read off the vendor's column; the reading
    they produce is the same one.) The live
    bot on 2026-09-09: spot $368.23, flip $350.62, net GEX +$411.1M. On a book
    like either of these the factor is charged rather than skipped, which is
    why the wiring is worth having at all.
    """
    import datetime as dt

    from tbot.compute.decision import _gamma_factor
    from tbot.compute.gex import GammaRegime, read_gamma_regime

    read = read_gamma_regime(snapshot, dt.date(2026, 9, 3))
    assert read.regime is GammaRegime.POSITIVE
    assert read.is_certain
    f, why = _gamma_factor(read)
    assert f == 0.90
    assert "dampen" in why
