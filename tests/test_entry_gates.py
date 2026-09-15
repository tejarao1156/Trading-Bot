"""The three gates that stand between an evidence path and a $250 position.

Every test here is named after a mistake that reached working code:

* the chart cap, which was applied to the function called ``chart_path`` rather
  than to the *instrument* the direction came from, so the identical chart read
  cleared the bar by being relabelled ``structure``;
* the realised-volatility baseline, which one large day owns for 21 sessions,
  so the whole book read CHEAP for a month after every move;
* the flow factor, whose baseline was a constant measured over whole prior
  sessions, so it scored the time of day rather than the contract.
"""
import dataclasses
import datetime as dt
import statistics as st

import pytest

from tbot.compute.confidence import Action, ConfidenceReading
from tbot.compute.contracts import ContractRow
from tbot.compute.conviction import chart_path, combine_paths, reading_path
from tbot.compute.decision import rank_contracts, score_contract
from tbot.compute.marketview import build_view, structural_reading
from tbot.compute.regime import Extension, Momentum, Regime
from tbot.compute.volatility import Richness, VolReading


def _row(**over) -> ContractRow:
    base = dict(
        occ_symbol="TSLA260918C00370000", strike=370.0, right="C",
        expiry=dt.date(2026, 9, 18), dte=10, premium=3.20, cost=320.0,
        bid=3.15, ask=3.25, spread_fraction=0.031, volume=9000.0,
        open_interest=4000.0, vol_oi=2.25, gex=1e6, delta=0.35, iv=0.45,
        friction=14.0, unusual=True)
    base.update(over)
    return ContractRow(**base)


def _hot_chart(rsi=72.0) -> Regime:
    """Rising and overbought: the one side `Regime.direction` still originates."""
    return Regime(momentum=Momentum.RISING, extension=Extension.OVERBOUGHT,
                  rsi=rsi, macd_line=0.5, macd_signal=0.3, macd_histogram=0.2,
                  bars_used=300)


def _cheap_front() -> dict[dt.date, VolReading]:
    """A front expiry priced 9 volatility points under realised."""
    e = dt.date(2026, 9, 18)
    return {e: VolReading(expiry=e, dte=10, implied=0.36, realised=0.45,
                          contracts=40)}


class _Data:
    """The live data score measured in config.py's own terms."""

    score = 0.841
    label = "good"
    is_tradeable = True


def _quiet_news() -> ConfidenceReading:
    return ConfidenceReading(
        confidence=0.19, band="watch", action=Action.WATCH, direction="unclear",
        timing="none", size_multiplier=1.0, meaning="", reasons=[], blockers=[],
        data=None, suggestion=None)


# --------------------------------------------- the cap belongs to the instrument
def test_a_structural_thesis_cannot_outrank_the_chart_cap_it_takes_its_direction_from():
    """docs/gaps.md 7.5 records the invariant as closed. It was not.

    The cap was applied to the *function* named ``chart_path`` and to nothing
    else, while ``structural_reading`` takes its direction from
    ``Regime.direction`` -- it returns None without one -- and enters
    ``score_contract`` under its own name at up to 0.80.
    ``_one_per_instrument`` then correctly recognises the two as one instrument
    and keeps the **stronger**, which is the uncapped one, and ``combine_paths``
    returns a lone path's score unchanged.

    Measured against the shipped live configuration -- act_threshold 0.44,
    chart_cap 0.35, dry_run False, data accuracy 0.841 -- on a chart at RSI 72
    with a front expiry priced 9 points under realised:

        via chart_only_reading -> conviction 0.35, confidence 0.2796, hold
        via structural_reading -> conviction 0.80, confidence 0.6392, BUY

    The same chart read was worth 2.3x more by taking the structural route, and
    the only extra condition on that route is a volatility comparison with no
    directional content at all.
    """
    from tbot.app import decision_levels
    from tbot.config import load_config

    cap, bar = decision_levels({**load_config(env={}), "dry_run": False})
    assert cap < bar, "the fixture for this test is the live pairing"

    chart = _hot_chart()
    reading = structural_reading(_cheap_front(), chart, _Data())
    assert reading is not None and reading.carried_by == "structure"
    assert reading.confidence == pytest.approx(0.80)

    s = score_contract(_row(), reading, regime=chart, data=_Data(),
                       chart_cap=cap, act_threshold=bar)
    assert s.conviction_factor <= cap + 1e-9, (
        f"a chart-derived thesis reached {s.conviction_factor} against a chart "
        f"cap of {cap}")
    assert s.action == "hold", (
        f"a chart-only cycle cleared {bar} at a cap of {cap}")


def test_a_chart_read_under_another_name_is_still_held_under_the_chart_cap():
    """The cap is a statement about the *instrument*, not about a function name.

    ``INSTRUMENT_READ_BY`` already says ``structure`` reads the chart, and says
    why -- "that is where its direction comes from". Any future path that takes
    a direction from ``Regime.direction`` and is given a new name must be held
    by the same ceiling without anyone remembering to add it.
    """
    from tbot.compute.conviction import INSTRUMENT_READ_BY

    cap = 0.35
    for name, reads in INSTRUMENT_READ_BY.items():
        if reads != "chart":
            continue
        c = combine_paths([reading_path(0.80, "up", name=name)], chart_cap=cap)
        assert c.score <= cap + 1e-9, (
            f"path {name!r} reads the chart and cleared the chart cap")
        assert c.direction == "up", "the cap must hold the score, not the view"

    # And the news path is untouched: it is a different instrument.
    news = combine_paths([reading_path(0.80, "up", name="news")], chart_cap=cap)
    assert news.score == pytest.approx(0.80)


def test_the_capped_chart_still_loses_to_a_stronger_independent_witness():
    """The cap must not turn into a veto on the news path beside it.

    The chart may raise a trade another path was already close on -- the
    tiebreaker role its own measurement supports -- so capping it must leave
    the corroboration arithmetic intact.
    """
    capped = combine_paths(
        [reading_path(0.60, "up", name="news"),
         chart_path(_hot_chart(88.0))], chart_cap=0.35)
    assert capped.direction == "up"
    assert capped.agreement == "agreed"
    assert capped.score > 0.60, "corroboration still adds something"
    assert capped.score < 1.0


# ------------------------------------------ one day must not own the whole book
def _without_the_front_expiry(snapshot):
    """The capture minus its 1-day expiry.

    Dropped deliberately and with the repository's own measurement as the
    reason: on 2026-09-04 the zero-day contract carried a **19.4-point**
    volatility premium over realised while every expiry from five days out was
    priced *below* it, and this capture's 1-day expiry is the same animal at a
    72.6% implied. The ordinary case -- and the one the structural thesis is
    built on -- is the 6-day expiry at 44.6%.
    """
    front = min(q.expiry for q in snapshot.quotes)
    return dataclasses.replace(
        snapshot, quotes=[q for q in snapshot.quotes if q.expiry != front])


def _closes(daily: float, shock: float | None = None) -> list[float]:
    """21 alternating daily moves, optionally with one event day on the end."""
    out = [300.0]
    for i in range(21):
        out.append(out[-1] * (1 + (daily if i % 2 else -daily)))
    if shock is not None:
        out.append(out[-1] * (1 + shock))
    return out


def test_one_event_day_does_not_make_the_whole_book_read_cheap(snapshot):
    """`realised_vol` is a 21-observation close-to-close standard deviation with
    no outlier handling, and it is the denominator of the only volatility
    judgement this system makes.

    One large day enters the window and stays for 21 sessions. It is a single
    scalar shared by every expiry, so the entire term structure flips at once,
    and CHEAP is the sole volatility precondition of ``structural_reading`` and
    the only multiplier above 1.0 anywhere in the pipeline.

    Computed with the repository's own ``realised_vol`` on this capture's 6-day
    expiry, implied 44.57%:

        21 ordinary 2.0% days            realised 31.7%  premium +12.8  RICH
        the same window, one -12% day    realised 53.1%  premium  -8.6  CHEAP

    So the thesis that was refused as overpriced fires at 0.80 the day after a
    move, which is exactly when implied is falling because the event has passed.
    Remove that one day and the window says 31.8% -- the verdict rests entirely
    on the outlier, and a verdict that does not survive its own trimming is not
    a verdict.
    """
    from tbot.compute.volatility import realised_vol

    snap = _without_the_front_expiry(snapshot)
    at = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)

    quiet, shocked = _closes(0.020), _closes(0.020, shock=-0.12)
    assert realised_vol(quiet, 21) == pytest.approx(0.317, abs=0.005)
    assert realised_vol(shocked, 21) == pytest.approx(0.531, abs=0.005)

    calm = build_view(snap, [], now=at, chart=_hot_chart(), sources_agreeing=2,
                      daily_closes=quiet)
    assert calm.carried_by != "structure", (
        "the fixture is wrong: an ordinary window must not already be cheap")

    after = build_view(snap, [], now=at, chart=_hot_chart(), sources_agreeing=2,
                       daily_closes=shocked)
    front = next(iter(after.vols.values()))
    assert front.richness is not Richness.CHEAP, (
        f"one -12% day made the {front.dte}d expiry read {front.richness}")
    assert after.carried_by != "structure", (
        "the structural thesis fired on a baseline one day owns")
    assert any("one day" in n for n in after.notes), (
        "and nothing recorded why the baseline was refused")


def test_a_cheap_reading_that_survives_its_own_trimming_is_still_cheap(snapshot):
    """The guard must refuse a verdict that rests on one day and nothing else.

    A genuinely cheap front -- implied far under a realised built from many
    ordinary days rather than from one -- is the case the structural thesis
    exists for, and it must still fire. Measured on this capture's 6-day
    expiry at 44.57% implied against a 6.0%-a-day window: realised 92.5% raw
    and 92.5% trimmed, so there is no contradiction to settle.
    """
    snap = _without_the_front_expiry(snapshot)
    at = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)
    view = build_view(snap, [], now=at, chart=_hot_chart(), sources_agreeing=2,
                      daily_closes=_closes(0.060))
    assert view.carried_by == "structure"
    assert next(iter(view.vols.values())).richness is Richness.CHEAP


# --------------------------------------------- flow must measure the contract
def _busy_book(scale: float = 1.0) -> list[ContractRow]:
    """Twelve 10-day calls whose volumes span the range a real chain spans."""
    out = []
    for i, vol_oi in enumerate((0.02, 0.05, 0.08, 0.12, 0.20, 0.30,
                                0.45, 0.60, 0.90, 1.40, 2.20, 3.50)):
        oi = 2000.0
        out.append(_row(
            occ_symbol=f"TSLA26091{i % 10}C0037{i:04d}", strike=370.0 + i,
            volume=vol_oi * scale * oi, open_interest=oi,
            vol_oi=vol_oi * scale))
    return out


def _strong_news() -> ConfidenceReading:
    return ConfidenceReading(
        confidence=0.62, band="act", action=Action.NORMAL, direction="up",
        timing="unscheduled", size_multiplier=1.0, meaning="", reasons=[],
        blockers=[], data=None, suggestion=None)


def test_a_market_wide_volume_surge_does_not_move_the_flow_factor():
    """The one factor whose job is to discriminate *between* contracts stopped
    discriminating exactly when the tape was most chaotic.

    ``relative = row.vol_oi / typical_vol_oi(row.dte)`` divides today's volume
    by a T-1 open interest -- OCC publishes once daily, before the open -- and
    then by a constant measured on one chain on one day. So on a session when
    market-wide option volume trebles, every ``vol_oi`` in the book rises
    together against a denominator that cannot move until tomorrow, and the
    whole book's confidence rises with it.

    Measured on the real scorer: the same contract, the same story, the same
    chart, with every contract's volume multiplied by three, moved from
    flow 0.70 "ordinary activity" to flow 0.95 "heavy fresh positioning" and
    from hold to buy. Nothing about the contract changed; the market simply
    traded three times as many options.
    """
    ordinary = rank_contracts(_busy_book(1.0), _strong_news(), data=_Data(),
                              show_threshold=0.0, act_threshold=0.44)
    panic = rank_contracts(_busy_book(3.0), _strong_news(), data=_Data(),
                           show_threshold=0.0, act_threshold=0.44)

    by_sym = {s.row.occ_symbol: s for s in ordinary}
    assert len(by_sym) == 12
    for s in panic:
        was = by_sym[s.row.occ_symbol]
        assert s.flow_factor == was.flow_factor, (
            f"{s.row.occ_symbol}: flow moved {was.flow_factor} -> "
            f"{s.flow_factor} on a market-wide surge")
        assert s.confidence == was.confidence
        assert s.action == was.action


def test_the_flow_factor_is_not_a_clock(snapshot):
    """``volume`` is cumulative-to-now; the baseline table is a whole session.

    ``TYPICAL_VOL_OI_BY_DTE`` -- 3.00 at 1 DTE, 2.10 at 7, 0.59 at 21, 0.34 at
    45 -- was measured before the bell, so those medians are whole prior
    sessions. Dividing a same-day numerator by a full-day denominator makes
    ``relative`` scale with the fraction of the day's volume that has printed.

    Measured on this capture, stamped 2026-09-03 **09:48:11 ET** -- the time of
    day this desk's only working strategy fires -- over the affordable,
    R3-liquid candidates under an $800 cap: 67 of 74 scored the 0.55 floor and
    read "quiet", on a book where the same contracts will read 1.0x their
    baseline by the close. The 0.85 and 0.95 rungs were unreachable before
    mid-afternoon, and ``/api/blockers`` named flow as the binding factor every
    morning because of it.
    """
    from tbot.config import load_config

    at = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)
    view = build_view(snapshot, [], now=at)
    rows = view.affordable(config=load_config(env={}), max_cost=800.0,
                           dte_max=45, limit=400)
    calls = [r for r in rows if r.right == "C" and r.vol_oi is not None]
    assert len(calls) >= 20, "the fixture must have a book to rank"

    signals = rank_contracts(calls, _strong_news(), data=_Data(),
                             show_threshold=0.0, act_threshold=0.44)
    rungs = {s.flow_factor for s in signals}
    floored = sum(1 for s in signals if s.flow_factor == 0.55)
    assert len(rungs) >= 3, (
        f"at 09:48 ET the whole book scored {rungs}: the factor is reading the "
        f"clock, not the contract")
    assert floored < len(signals) / 2, (
        f"{floored} of {len(signals)} candidates read 'quiet' before 10am")

    # And the same book with a tenth of the day's volume printed must rank
    # identically: 09:50 and 15:30 are the same contracts, not different ones.
    early = [dataclasses.replace(r, volume=r.volume * 0.1,
                                 vol_oi=r.vol_oi * 0.1) for r in calls]
    then = rank_contracts(early, _strong_news(), data=_Data(),
                          show_threshold=0.0, act_threshold=0.44)
    was = {s.row.occ_symbol: s.flow_factor for s in signals}
    for s in then:
        assert s.flow_factor == was[s.row.occ_symbol], (
            f"{s.row.occ_symbol} changed rung between 09:50 and 15:30")


def test_a_bucket_too_thin_to_take_a_median_from_falls_back_and_says_so():
    """Unknown is not zero, and a median of two contracts is not a median.

    The same-day comparison needs peers. Below the floor the measured table is
    used instead -- the conservative answer, since it reads quiet early in the
    session -- and the reason line says which basis was used, so a decision can
    be read back to the population it was ranked against.
    """
    from tbot.compute.decision import MIN_FLOW_PEERS

    thin = _busy_book()[:2]
    assert len(thin) < MIN_FLOW_PEERS
    signals = rank_contracts(thin, _strong_news(), data=_Data(),
                             show_threshold=0.0, act_threshold=0.44)
    assert all(any("the usual at" in r for r in s.reasons) for s in signals)

    thick = rank_contracts(_busy_book(), _strong_news(), data=_Data(),
                           show_threshold=0.0, act_threshold=0.44)
    assert all(any("comparable contracts" in r for r in s.reasons)
               for s in thick)
    median = st.median(r.vol_oi for r in _busy_book())
    assert any(f"{median:.2f}" in r for s in thick for r in s.reasons), (
        "the baseline a contract was judged against must be readable")


# ------------------------------------------- the chart has only one direction
def test_the_chart_can_only_ever_originate_an_up_view_and_the_record_must_say_so():
    """`Regime.direction` returns "up" or "unclear" and nothing else.

    That is deliberate and it is measured: the "down" leg rested on the
    ``RSI < 25, 5m, overlapping`` row, which is exactly the sample the bar study
    discards, while the independent sample says oversold goes *up* 56.0% of the
    time over 50 observations against a 48.7% base. Adding a down leg back would
    be trading a number its own measurement contradicts, so this test asserts
    the absence rather than asking for it to be filled.

    What was never recorded is the consequence. Two of the three evidence paths
    -- structure and chart -- take their direction from here, so both are
    structurally long-only: an up view has three routes to the threshold and a
    down view has exactly one, a clustered headline above the 0.40 news floor.
    docs/gaps.md 6 records "every one a call, no put has ever been bought" and
    concludes it "cannot be bought or coded -- only traded". It is coded, and
    the readiness gate will otherwise promote a book that has never been tested
    against a falling tape and call it validated.
    """
    for momentum in Momentum:
        for extension in Extension:
            for rsi in (5.0, 18.0, 29.0, 50.0, 71.0, 95.0):
                r = Regime(momentum=momentum, extension=extension, rsi=rsi,
                           macd_line=0.0, macd_signal=0.0, macd_histogram=-0.9,
                           bars_used=300)
                assert r.direction in ("up", "unclear"), (
                    f"{momentum}/{extension} at RSI {rsi} originated "
                    f"{r.direction}")

    chart = _hot_chart(88.0)
    s = score_contract(_row(), _quiet_news(), regime=chart, data=_Data(),
                       chart_cap=1.0)
    assert s.carried_by == "chart"
    assert any("only ever" in r or "up-chart" in r for r in s.reasons), (
        "a chart-carried trade was recorded without the one-sidedness that "
        "conditions it")

    # A news-carried trade is not conditioned this way and must not say so.
    n = score_contract(_row(), _strong_news(), data=_Data())
    assert n.carried_by == "news"
    assert not any("up-chart" in r for r in n.reasons)
