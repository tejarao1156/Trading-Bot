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
    """If the chart says down while the news says up, something is unresolved.

    A penalty rather than a veto: disagreement is not proof the stronger evidence
    is wrong, but it is genuinely less informative than one clean signal.
    """
    c = combine_paths([news_path(0.80, "up"),
                       chart_path(_regime(Momentum.FALLING, Extension.OVERSOLD,
                                          rsi=18))])
    assert c.agreement == "conflicted"
    assert c.direction == "up", "the stronger path still sets the direction"
    assert c.score < 0.80
    assert "conflicting" in c.why


def test_a_conflict_records_both_sides():
    """A decision must be readable back to the evidence that made it."""
    c = combine_paths([news_path(0.80, "up"),
                       chart_path(_regime(Momentum.FALLING, Extension.OVERSOLD,
                                          rsi=18))])
    assert {p.name for p in c.paths} == {"news", "chart"}
    assert "down" in c.why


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
    assert combine_paths([
        chart_path(_regime(Momentum.FALLING, Extension.OVERSOLD, rsi=12))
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
