"""The three gates that stand between an evidence path and a $250 position.

Every test here is named after a mistake that reached working code:

* the chart cap, which was applied to the function called ``chart_path`` rather
  than to the *instrument* the direction came from, so the identical chart read
  cleared the bar by being relabelled ``structure``;
* the realised-volatility baseline, which one large day owns for 21 sessions,
  so the whole book read CHEAP for a month after every move -- and the guard
  written for it, which demanded one more close than the estimate it checks and
  so did not run at the history its own control test supplied;
* the flow factor, measured against one basis that is pro-cyclical and one that
  has no absolute anchor, where taking the cross-section *instead of* the table
  rather than as a second opinion widened the actionable book 16-fold at the
  open.

The property several of these share, and the one worth reading first: a change
to any of them is an entry-gate change, so the arithmetic has to make "this
cannot let more through" checkable rather than arguable.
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
    exists for, and it must still fire. Measured on this capture's 6-day expiry
    at 44.57% implied against a 6.0%-a-day window: realised **95.25% raw
    against 94.88% trimmed**, a 0.37-point difference that moves no verdict.

    The first assertion is the load-bearing one. This test passed vacuously
    once: ``_closes`` returns 22 closes, ``trimmed_realised_vol`` demanded 23,
    it returned None, ``_cheap_survives_trimming`` returned at its first branch
    without checking anything, and the one test guarding against *over*-refusal
    proved nothing at all. A guard that cannot run is not a guard, and a
    control that cannot see it run is not a control.
    """
    from tbot.compute.marketview import trimmed_realised_vol

    closes = _closes(0.060)
    assert trimmed_realised_vol(closes, 21) is not None, (
        "the guard this test exists to exercise did not run")

    snap = _without_the_front_expiry(snapshot)
    at = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)
    view = build_view(snap, [], now=at, chart=_hot_chart(), sources_agreeing=2,
                      daily_closes=closes)
    assert view.carried_by == "structure"
    assert next(iter(view.vols.values())).richness is Richness.CHEAP
    assert not any("one day" in n for n in view.notes), (
        "a window many ordinary days built was refused as one day's work")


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


def test_the_flow_factor_still_reads_the_clock_and_may_not_be_widened_quietly(
        snapshot):
    """A defect this branch measured, did **not** fix, and must not hide.

    ``ContractRow.volume`` is cumulative-to-now; ``TYPICAL_VOL_OI_BY_DTE`` --
    3.00 at 1 DTE, 2.10 at 7, 0.59 at 21, 0.34 at 45 -- was measured at 04:30
    ET, before the bell, so every figure in it is a whole prior session.
    Dividing a same-day numerator by a full-day denominator makes the ratio
    scale with the fraction of the day's volume that has printed. Measured on
    this capture, stamped 2026-09-03 **09:48:11 ET**, over the 74 affordable
    R3-liquid candidates under an $800 cap with each side scored under its own
    direction: **67 of 74 sit on the 0.55 floor**, 6 read 0.70 and 1 reads
    0.85, and the top rung is unreachable before mid-afternoon.

    The branch's first attempt at this replaced the table with the snapshot
    median, which does remove the clock -- and takes the actionable set from 2
    of 74 to 32 on a 0.80 news reading at a 0.44 bar. Correcting a refusal is a
    loosening of entry however good the reason, and there is no measurement in
    this repository that says the morning book is worth buying. So the clock
    stands, written down where the table is defined, and this test is here so
    that the next attempt is a deliberate one with a measurement attached
    rather than a side effect of a baseline change.

    If this test fails, the flow factor got looser. That is allowed, once
    somebody measures the morning book's outcomes and says so here.
    """
    from tbot.config import load_config

    at = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)
    view = build_view(snapshot, [], now=at)
    rows = view.affordable(config=load_config(env={}), max_cost=800.0,
                           dte_max=45, limit=400)
    assert len(rows) == 74, "the fixture the figures above were measured on"

    signals = rank_contracts(rows, _strong_news(), data=_Data(),
                             show_threshold=0.0, act_threshold=0.44)
    actionable = sum(1 for s in signals if s.is_actionable)
    assert actionable <= 2, (
        f"{actionable} of {len(rows)} candidates cleared a 0.44 bar at 09:48 "
        f"ET against the 2 this book has been measured at")


def test_a_bucket_too_thin_to_take_a_median_from_says_it_had_only_one_basis():
    """A median of two contracts is not a median.

    With two contracts in a bucket the median is half the contract being
    scored, so it reads 1.0x by construction. Below ``MIN_FLOW_PEERS`` there is
    simply no second reading and the measured table stands alone -- which is
    what this system did before the cross-section existed, so the thin branch
    is exactly as loose as the incumbent and no looser. Either way the reason
    line names the bases that were available, so a decision can be read back to
    the population it was ranked against.
    """
    from tbot.compute.decision import MIN_FLOW_PEERS

    thin = _busy_book()[:2]
    assert len(thin) < MIN_FLOW_PEERS
    signals = rank_contracts(thin, _strong_news(), data=_Data(),
                             show_threshold=0.0, act_threshold=0.44)
    assert all(any("the usual at" in r for r in s.reasons) for s in signals)
    assert not any("comparable contracts" in r
                   for s in signals for r in s.reasons), (
        "two contracts were presented as a population")

    thick = rank_contracts(_busy_book(), _strong_news(), data=_Data(),
                           show_threshold=0.0, act_threshold=0.44)
    assert all(any("comparable contracts" in r for r in s.reasons)
               for s in thick)
    assert all(any("the usual at" in r for r in s.reasons) for s in thick), (
        "both bases must be readable on the signal, not only the binding one")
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


# ------------------------------------ a cross-section must not widen the gate
def _dead_book(n: int = 16) -> list[ContractRow]:
    """A 43-day book where nothing has traded: every contract under 10% of OI.

    The shape of the 22-45 day bucket on the 2026-09-03 capture at 09:48 ET,
    whose median vol/OI is 0.0177. The busiest contract here is 2.3x the median
    of its own book and 0.28x what the tenor usually does in a whole session --
    busiest of the dead, which is not the statement "heavy fresh positioning".
    """
    out = []
    for i in range(n):
        vol_oi = 0.004 + i * 0.006
        oi = 3000.0
        out.append(_row(
            occ_symbol=f"TSLA261016C004{i:05d}", strike=400.0 + i, dte=43,
            expiry=dt.date(2026, 10, 16), volume=vol_oi * oi,
            open_interest=oi, vol_oi=vol_oi))
    return out


def test_a_volume_the_vendor_never_published_is_not_a_zero_in_the_baseline():
    """``vol_oi`` is 0.0, not None, when the source published no volume.

    Nasdaq writes ``--`` for the volume of **36.8% of quoted rows** (measured
    2026-09-09, recorded on ``OptionQuote.volume_known``), and ``_row`` turns
    that substituted zero into ``vol_oi = 0.0 / open_interest = 0.0``. It is
    not ``None``, so it passed the ``flow_baselines`` filter and entered the
    median as a zero -- the exact "unknown is not zero" mistake, inside the
    function whose docstring claims it does not make it. R3 tests mid, premium,
    spread and open interest and never volume, so those rows reach the ranker.

    Measured on the capture's 74 affordable rows with 36.8% of volumes blanked:
    the 8-21 day median falls 0.0459 -> 0.0077, a factor of six, which divides
    into every surviving contract in the bucket.

    ``ContractRow`` carries no ``volume_known``, so the honest test inside this
    module is the absolute one: a zero contributes nothing to a median whose
    job is to say what is *usual*. A genuinely quiet contract says nothing
    about what is usual either, and a blanked one is not data at all.
    """
    from tbot.compute.decision import flow_baselines, tenor_bucket

    published = _busy_book()
    blanked = [dataclasses.replace(r, volume=0.0, vol_oi=0.0)
               for r in _busy_book()[:6]]
    bucket = tenor_bucket(published[0].dte)

    clean = flow_baselines(published)[bucket]
    dirty = flow_baselines(published + blanked)[bucket]
    assert dirty[0] == pytest.approx(clean[0]), (
        f"{len(blanked)} unpublished volumes moved the baseline "
        f"{clean[0]:.3f} -> {dirty[0]:.3f}, so every contract in the bucket "
        f"was judged against how much the vendor blanked")
    assert dirty[1] == clean[1], "a blanked row must not count toward the peers"


def test_the_busiest_quartile_of_a_dead_book_is_not_heavy_fresh_positioning():
    """A ratio against today's median has no absolute anchor.

    Divide by the median of the book being ranked and roughly a quarter of any
    book clears 2.0x it, however dead the book is -- so the top rung, whose
    words are "heavy fresh positioning", is reached by the busiest contracts of
    a session where nothing has traded. Measured on the 2026-09-03 capture:
    TSLA261016C00420000, 43 days out, volume 4.0% of open interest, scored
    0.95 and read "volume is 0.0x open interest, 2.3x the 0.02 median of 16
    comparable contracts in this snapshot -- heavy fresh positioning". The
    sentence contradicts itself in its own words.

    ``_flow_factor``'s own docstring defines the quantity: "volume above open
    interest means fresh positioning rather than existing positions changing
    hands". Nothing in this book is near its open interest, so nothing in it is
    fresh positioning at any rung.
    """
    signals = rank_contracts(_dead_book(), _strong_news(), data=_Data(),
                             show_threshold=0.0, act_threshold=0.44)
    assert len(signals) == 16
    for s in signals:
        assert s.flow_factor <= 0.70, (
            f"{s.row.occ_symbol} traded {s.row.vol_oi:.1%} of its open "
            f"interest and scored {s.flow_factor}")
    joined = " ".join(r for s in signals for r in s.reasons)
    assert "fresh positioning" not in joined, (
        "a book where nothing traded was recorded as fresh positioning")


def test_a_snapshot_median_can_only_lower_a_flow_rung_never_raise_one():
    """The measured table is an absolute claim; today's median is a relative one.

    Both are defensible readings of "is this contract busy", and this
    repository's rule where two readings of one thing disagree is that the
    refusing one binds -- the same rule ``_cheap_survives_trimming`` applies to
    the two volatility estimates above. Applied to flow it also makes the
    property that matters on a $500 float checkable: adding the cross-section
    can withdraw confidence and can never grant it.

    Measured on the 2026-09-03 capture, 74 affordable R3-liquid candidates
    under an $800 cap, each side scored under its own direction: the median
    basis alone rates 27/18/10/19 across 0.55/0.70/0.85/0.95 against the
    table's 67/6/1/0, and 32 of 74 clear a 0.44 bar on a 0.80 news reading
    against the table's 2. That is a 16x widening of the actionable set at the
    open, on a strategy with no validated edge.
    """
    from tbot.compute.decision import _flow_factor, flow_baselines, tenor_bucket

    for book in (_busy_book(), _busy_book(8.0), _dead_book()):
        baselines = flow_baselines(book)
        for r in book:
            alone, _why = _flow_factor(r, "up")
            with_peers, why = _flow_factor(
                r, "up", peers=baselines.get(tenor_bucket(r.dte)))
            assert with_peers <= alone, (
                f"{r.occ_symbol} at {r.vol_oi:.3f}x open interest rose "
                f"{alone} -> {with_peers} on the snapshot median: {why}")


def test_the_flow_baseline_cannot_widen_what_the_book_may_buy(snapshot):
    """The end-to-end form of the same property, on the real capture.

    A flow factor is a multiplier on a product that must clear the bar, so a
    baseline change is an entry-gate change whatever else it is. This counts
    what the engine would actually buy, at the DEFAULTS pairing a live restart
    runs on.
    """
    from tbot.compute import decision
    from tbot.config import load_config

    at = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)
    view = build_view(snapshot, [], now=at)
    rows = view.affordable(config=load_config(env={}), max_cost=800.0,
                           dte_max=45, limit=400)
    assert len(rows) >= 50, "the fixture must have a book to rank"

    def actionable(baselines):
        real = decision.flow_baselines
        decision.flow_baselines = baselines
        try:
            signals = rank_contracts(rows, _strong_news(), data=_Data(),
                                     show_threshold=0.0, act_threshold=0.44)
            return sum(1 for s in signals if s.is_actionable)
        finally:
            decision.flow_baselines = real

    # `flow_baselines` returning {} hands every row `flow_peers=None`, which is
    # exactly the measured table this branch found in place.
    table_only = actionable(lambda _rows: {})
    with_median = actionable(decision.flow_baselines)
    assert with_median <= table_only, (
        f"the snapshot baseline took the actionable set from {table_only} to "
        f"{with_median} of {len(rows)} contracts")


def test_a_market_wide_surge_cannot_lift_a_contract_past_its_own_book():
    """The pro-cyclical half, which is the half that loosens.

    The numerator is today's volume and the denominator, open interest, is T-1
    and unfixable: OCC publishes once daily before the open. So against a
    constant table every ``vol_oi`` in the book rises together on a chaotic
    session and the whole book's confidence rises with it. Measured on the
    2026-09-03 capture with every volume multiplied by twenty, table basis
    alone: 38 of 74 contracts on the top rung and 39 actionable, against 0 and
    2 at the real volumes.

    A contract that is quiet *relative to its own book* must stay quiet however
    much the market trades, because that ratio is what a market-wide factor
    divides out of.
    """
    book = _busy_book()
    quietest = min(book, key=lambda r: r.vol_oi).occ_symbol
    for scale in (1.0, 3.0, 20.0, 100.0):
        signals = rank_contracts(_busy_book(scale), _strong_news(),
                                 data=_Data(), show_threshold=0.0,
                                 act_threshold=0.44)
        got = {s.row.occ_symbol: s for s in signals}[quietest]
        assert got.flow_factor == 0.55, (
            f"the quietest contract in its own book read {got.flow_factor} "
            f"when the whole market traded {scale}x as much")


# ------------------------------------ a ceiling must never raise what it holds
def test_a_chart_cap_of_zero_cannot_raise_the_conviction_it_holds():
    """Capping harder made the conviction larger, and flipped its direction.

    At cap 0.0 the chart path's score becomes 0.0,
    ``EvidencePath.is_directional`` requires ``score > 0.0``, so the path drops
    out of ``live`` entirely and ``CONFLICT_PENALTY`` is never applied -- the
    disagreeing witness is not discounted, it is deleted. Measured with news
    0.60 up against a chart-instrument path at 0.80 down:

        cap 1.00   conviction 0.5600 down, conflicted
        cap 0.35   conviction 0.4200 up,   conflicted
        cap 0.00   conviction 0.6000 up,   single

    ``effective_chart_cap`` returns 0.0 only for a non-finite or non-positive
    acting threshold under live money, which is the fail-safe branch written to
    "land on the refusing side". It landed on the permissive one.
    """
    paths = [reading_path(0.60, "up", name="news"),
             reading_path(0.80, "down", name="structure")]
    loose = combine_paths(list(paths), chart_cap=1.0)
    middle = combine_paths(list(paths), chart_cap=0.35)
    zero = combine_paths(list(paths), chart_cap=0.0)

    assert middle.score <= loose.score
    assert zero.score <= middle.score, (
        f"a 0% chart cap scored {zero.score} against {middle.score} at 35%")
    assert not zero.is_actionable, (
        f"a chart that may contribute nothing carried a {zero.direction} view "
        f"at {zero.score}")


# ---------------------------------- a guard that cannot run is not a guard
def test_the_trimming_guard_runs_wherever_the_estimate_it_checks_does():
    """``trimmed_realised_vol`` needed one more close than ``realised_vol``.

    ``realised_vol`` returns a number at ``window + 1`` closes; the trimmed
    estimate demanded ``window + 2``, so at exactly the minimum history the
    CHEAP verdict was computed and the guard on it silently did not run. The
    stated reason -- "a window that has only just enough returns has none to
    spare" -- does not hold: at 22 closes there are 21 returns, dropping one
    leaves 20, and the function's own floor accepts anything above
    ``window // 2``.

    It also made ``test_a_cheap_reading_that_survives_its_own_trimming_is_still
    _cheap`` vacuous: ``_closes`` returns 22 closes, the guard returned None,
    and the one test protecting against over-refusal returned at its first
    branch without checking anything.
    """
    from tbot.compute.marketview import trimmed_realised_vol
    from tbot.compute.volatility import realised_vol

    closes = _closes(0.060)
    assert len(closes) == 22
    assert realised_vol(closes, 21) is not None
    assert trimmed_realised_vol(closes, 21) is not None, (
        "the raw estimate is computable and the check on it is not")


def test_the_contamination_note_claims_only_the_gap_it_measured(snapshot):
    """The note asserted a gap "wider than the 5% fair band". The code does not.

    The guard fires whenever raw clears the band and trimmed does not, so
    ``raw - trimmed`` is positive and can be arbitrarily small. The note then
    reaches the cycle result, and a sentence that states a comparison the code
    never made is the class of defect gaps.md 4.5 already records.
    """
    from tbot.compute.marketview import _cheap_survives_trimming
    from tbot.compute.volatility import FAIR_BAND, Richness, VolReading

    closes = _closes(0.020)
    raw = realised_vol_of(closes)
    trimmed = trimmed_of(closes)
    assert trimmed is not None and 0.0 < raw - trimmed < FAIR_BAND, (
        f"the fixture must produce a narrow gap: {raw:.4f} vs {trimmed}")

    # An implied that reads CHEAP against raw and FAIR against trimmed.
    # `premium` is an absolute difference in volatility points, so the window is
    # [trimmed - band, raw - band) -- exactly as wide as the gap the note used
    # to claim was wider than the band.
    implied = (raw + trimmed) / 2.0 - FAIR_BAND
    assert trimmed - FAIR_BAND <= implied < raw - FAIR_BAND
    e = dt.date(2026, 9, 18)
    vols = {e: VolReading(expiry=e, dte=10, implied=implied, realised=raw,
                          contracts=40)}
    assert vols[e].richness is Richness.CHEAP
    out, note = _cheap_survives_trimming(vols, closes)
    assert note is not None and out[e].realised is None
    assert "fair band" not in note, (
        f"the note claimed a band comparison on a {raw - trimmed:+.2%} gap: "
        f"{note}")


def realised_vol_of(closes):
    from tbot.compute.volatility import realised_vol

    return realised_vol(closes, 21)


def trimmed_of(closes):
    from tbot.compute.marketview import trimmed_realised_vol

    return trimmed_realised_vol(closes, 21)
