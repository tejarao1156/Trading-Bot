"""PRD T6: the data score charged for greeks on contracts the engine may not buy.

``assess_data`` computed ``len(snap.usable_for_gex()) / total`` -- gamma AND
open interest, over the **whole** chain, deep-in-the-money and far-wing rows
included. "Rank only what you can buy" applied to scoring instead of to
ranking: the score was charged for gaps that could never reach a decision, and
a third of what it reported as a missing *greek* was a missing *open interest*
wearing a greek's name.

**This is a trading-path change**, and it was measured before it was called
done, on the operator's own stored data. Every figure quoted in these tests was
produced read-only from ``~/.trading-bot`` on 2026-09-19; the measurement
script lives in the commit message, not in the tree.
"""

from __future__ import annotations

import ast
import datetime as dt
import pathlib

from tbot.compute.confidence import (
    DEFAULT_BAND,
    TENOR_FLOOR_DTE,
    TradeableBand,
    assess_data,
)
from tbot.config import DEFAULTS
from tbot.data.chain import ChainSnapshot, OptionQuote

ASOF = dt.date(2026, 9, 18)
TS = dt.datetime(2026, 9, 18, 17, 30, tzinfo=dt.UTC)   # 13:30 Eastern
SPOT = 372.80


def _q(*, strike=370.0, dte=10, delta=0.45, gamma=0.012, oi=4000.0,
       oi_known=True, right="C", bid=5.0, ask=5.2) -> OptionQuote:
    expiry = ASOF + dt.timedelta(days=dte)
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=bid, ask=ask, bid_size=None, ask_size=None, last=(bid + ask) / 2,
        volume=100.0, open_interest=oi, open_interest_known=oi_known,
        iv=0.45, delta=delta, gamma=gamma, theta=-0.2, vega=0.3,
    )


def _snap(*quotes, age: float = 900.0) -> ChainSnapshot:
    return ChainSnapshot(source="nasdaq_chain", snapshot_ts=TS, ingest_ts=TS,
                         spot=SPOT, quotes=list(quotes),
                         publisher_stamped=False, assumed_delay_s=age)


# ------------------------------------------------------------------ the split
def test_an_unknown_open_interest_is_not_reported_as_a_missing_greek():
    """`usable_for_gex` is gamma AND open interest, and the score called it greeks.

    MEASURED on the live 2,293-contract book of 2026-09-19: `gamma>0` 82.60%,
    `open_interest>0` 75.40%, both together 73.22% -- so about a third of the
    reported greek shortfall was open interest, and the dashboard blamed the
    wrong input. They are separate questions with separate repairs: a missing
    gamma is a feed that ships no greeks, and a missing open interest is T-1 by
    OPRA's design and unfixable by anyone.
    """
    snap = _snap(_q(strike=370.0), _q(strike=375.0, oi=0.0, oi_known=False))
    acc = assess_data(snap)

    assert acc.band_contracts == 2
    assert acc.greek_coverage == 1.0, (
        "a row whose open interest nobody published carries a perfectly good "
        "gamma; it is not a missing greek")
    assert acc.positionable_share == 0.5
    assert any("open interest is published and positive on 50%" in n
               for n in acc.notes), acc.notes


def test_a_published_zero_open_interest_is_not_the_same_as_an_unpublished_one():
    """Unknown is not zero, and zero is not unknown either.

    Nasdaq ships `--` on 28.9% of quoted rows; Cboe ships a real 0 on rows
    nobody holds. `positionable_share` counts neither, and that is right --
    but only one of them is a data defect, so the flag has to keep them apart
    somewhere. Recorded here so the next reader does not merge the branches.
    """
    unpublished = assess_data(_snap(_q(oi=0.0, oi_known=False)))
    published = assess_data(_snap(_q(oi=0.0, oi_known=True)))
    assert unpublished.positionable_share == 0.0
    assert published.positionable_share == 0.0
    # The distinction survives on the quote, which is where a study reads it.
    assert _q(oi=0.0, oi_known=False).open_interest_known is False


# ------------------------------------------------------------------ the band
def test_the_greek_term_is_not_charged_for_contracts_the_engine_may_not_buy():
    """Deep-ITM and far-wing rows carry no gamma and can never be bought.

    The option book refuses anything outside `single_leg_delta_min` to
    `single_leg_delta_max`, so a gamma-less 0.97-delta row is not a gap in the
    data the bot uses; it is a row the bot structurally ignores. MEASURED on
    the live book: whole-book gamma 82.60%, inside the band 533/533 = 100.00%.
    """
    in_band = _q(strike=370.0, delta=0.45, gamma=0.012)
    deep_itm = _q(strike=250.0, delta=0.97, gamma=0.0)
    far_wing = _q(strike=600.0, delta=0.004, gamma=0.0)
    acc = assess_data(_snap(in_band, deep_itm, far_wing))

    assert acc.band_contracts == 1
    assert acc.greek_coverage == 1.0
    assert acc.greek_coverage_book == round(1 / 3, 3), (
        "the whole-book figure must still be reported, or the old question "
        "loses its answer")
    assert acc.band == DEFAULT_BAND.describe()

    # And the old, whole-book scoring is what it replaced: the same book under
    # `usable_for_gex` scores a third of the greek term.
    assert len(_snap(in_band, deep_itm, far_wing).usable_for_gex()) == 1


def test_an_empty_band_falls_back_to_the_whole_book_and_says_so():
    """The share of nothing is not 100%.

    A book with nothing inside the band -- a test stand-in, a book of wings, a
    calendar that cannot answer -- must not score a perfect greek term off an
    empty numerator. It falls back to the metric that existed before the band
    did, which is the conservative direction: the whole book always scores at
    or below the band.
    """
    acc = assess_data(_snap(_q(strike=600.0, delta=0.004, gamma=0.0)))
    assert acc.band_contracts == 0
    assert acc.greek_coverage == 0.0
    assert acc.positionable_share is None, "the share of nothing is unknown"
    assert acc.band == ""
    assert any("no contract is inside the tradeable band" in n for n in acc.notes)


def test_a_zero_dte_contract_is_outside_the_band_the_engine_buys():
    """R18: never buy an option expiring today, so it is not scored either."""
    acc = assess_data(_snap(_q(dte=0), _q(dte=TENOR_FLOOR_DTE)))
    assert acc.band_contracts == 1


def test_the_band_is_read_from_the_config_the_engine_filters_on():
    """Never copied as literals. `_candidate_universe` reads the same two keys.

    An operator who narrows `single_leg_delta_min` must not leave the data
    score measuring a band the engine stopped trading -- that is the parallel
    predicate this repository has already paid for twice.
    """
    band = TradeableBand.from_config(DEFAULTS)
    assert band.abs_delta_min == DEFAULTS["single_leg_delta_min"]
    assert band.abs_delta_max == DEFAULTS["single_leg_delta_max"]
    assert band.dte_max == DEFAULTS["max_dte"]
    assert band == DEFAULT_BAND

    tuned = TradeableBand.from_config({**DEFAULTS, "single_leg_delta_min": 0.30})
    assert tuned.abs_delta_min == 0.30
    # A 0.20-delta row is inside the shipped band and outside the tuned one.
    assert band.holds(_q(delta=0.20), ASOF) is True
    assert tuned.holds(_q(delta=0.20), ASOF) is False


def test_the_live_config_band_reaches_assess_data_from_the_cycle():
    """A component built, tested and never called is not a feature.

    The band is plumbed `publish_view` -> `build_view` -> `assess_data`. Walked
    from the source rather than exercised, because the failure being guarded
    against is a caller quietly dropping the argument and falling back to the
    shipped default -- which would still pass every behavioural test in this
    file while the engine traded a band nobody scored.
    """
    src = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
    tree = ast.parse((src / "app.py").read_text())
    publish = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == "publish_view")
    call = next(n for n in ast.walk(publish)
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name) and n.func.id == "build_view")
    band_kw = next((k for k in call.keywords if k.arg == "band"), None)
    assert band_kw is not None, "publish_view stopped passing the tradeable band"
    assert "from_config(config)" in ast.unparse(band_kw.value), (
        "the band must come from the live config, not from a literal")

    view = ast.parse((src / "compute" / "marketview.py").read_text())
    build = next(n for n in ast.walk(view)
                 if isinstance(n, ast.FunctionDef) and n.name == "build_view")
    assessed = next(n for n in ast.walk(build)
                    if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Name) and n.func.id == "assess_data")
    assert any(k.arg == "band" for k in assessed.keywords), (
        "build_view stopped forwarding the band to assess_data")


# ------------------------------------------- what the change actually does
def test_correcting_the_greek_term_does_not_become_a_freshness_pass():
    """MEASURED, and it is a LOOSENING: say so rather than discover it later.

    Replayed over the 2,963 chain snapshots the bot recorded between
    2026-09-16 and 2026-09-19 (`~/.trading-bot/parquet/option_book` joined to
    `chain_summary`, read-only): the data score's median goes 0.640 -> 0.708,
    a ratio of 1.1062, and band gamma coverage is 1.0000 on **every one** of
    those 2,963 snapshots on both feeds.

    The consequence that matters is not the median. **36 snapshots cross the
    0.60 `is_tradeable` floor**, where `explain` and `score_contract` raise
    "data accuracy is too low to price a trade" -- all 36 `cboe_delayed`, and
    they were below the floor because they were STALE: ages 989s to 28,148s,
    median 1,358s. Twenty-seven of the 36 are older than R9's
    `max_chain_staleness_s` of 1,200s, so the risk engine refuses any order off
    them whatever this score says. **Nine of 2,963 -- 0.30% -- are snapshots
    where this change removes a blocker and R9 does not replace it**, at ages
    989s to 1,191s.

    That is the honest size of it, and this test pins the mechanism: the
    freshness term is the staleness guard, it is untouched, and a book past
    `max_staleness_s` still scores zero on it and still says so.
    """
    fresh = assess_data(_snap(_q(), age=900.0))
    stale = assess_data(_snap(_q(), age=28148.0))

    assert fresh.greek_coverage == stale.greek_coverage == 1.0
    assert stale.staleness_s == 28148.0
    assert any("minutes old" in n for n in stale.notes)
    # The freshness term is fully spent, so the greek correction cannot buy
    # back any part of it: 0.35 of the score is gone and stays gone.
    assert stale.score == round(0.25 + 0.20 * stale.quotable_share + 0.20 * 0.85, 3)
    assert stale.score < fresh.score


def test_the_band_scored_term_is_near_tautological_on_a_solved_book():
    """0.25 of the score rests on this, so the caveat is a test, not a comment.

    On a book this repository solves itself, delta and gamma come from the same
    implied-volatility solve: a row whose solve failed carries `delta = 0.0`
    and is therefore already outside the band's delta floor. MEASURED: band
    gamma coverage was 1.0000 on all 2,963 recorded snapshots, minimum equal to
    maximum, on `nasdaq_chain` and `cboe_delayed` alike.

    So this term reads ~1.00 nearly always and is not evidence the feed is
    good. It still moves where it can differ -- a vendor that ships a gamma
    column independent of its delta column, and the empty-band fallback above.
    """
    solved = _q(delta=0.45, gamma=0.012)
    unsolved = _q(strike=380.0, delta=0.0, gamma=0.0)   # the IV solve failed
    acc = assess_data(_snap(solved, unsolved))
    assert acc.band_contracts == 1, (
        "a row with no greeks cannot be inside a delta band, which is why "
        "this term reads 1.00 on a solved book")

    # A vendor book CAN disagree: delta published, gamma not.
    vendor = _snap(solved, _q(strike=380.0, delta=0.30, gamma=0.0))
    assert assess_data(vendor).greek_coverage == 0.5
