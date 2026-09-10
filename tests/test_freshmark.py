"""The delta-shifted mark, and every guard the measurement demanded.

Each guard exists because a number said so, and each test names the number. A
guard without a measurement behind it is a preference, and this file is where
the difference is enforced.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tbot.compute.freshmark import (
    MAX_SPOT_DISAGREEMENT,
    SHIFT_DELTA_MAX,
    SHIFT_DELTA_MIN,
    Mark,
    shift_marks,
)
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET

MIDDAY = dt.datetime(2026, 9, 9, 12, 0, tzinfo=ET)
OPENING = dt.datetime(2026, 9, 9, 9, 40, tzinfo=ET)


def _q(occ="TSLA260918C00380000", *, delta=0.45, bid=3.40, ask=3.50):
    return OptionQuote(
        occ_symbol=occ, root="TSLA", expiry=dt.date(2026, 9, 18), right="C",
        strike=380.0, bid=bid, ask=ask, bid_size=50, ask_size=50, last=3.45,
        volume=9000, open_interest=2000, iv=0.45, delta=delta, gamma=0.01,
        theta=-0.4, vega=0.2)


def _shift(quotes, **kw):
    base = dict(book_spot=368.00, live_spot=371.00, book_age_s=915.0,
                now=MIDDAY, spot_disagreement=0.01, live_spot_age_s=5.0)
    base.update(kw)
    return shift_marks(quotes, **base)


# --------------------------------------------------------- the correction
def test_the_mark_moves_by_delta_times_the_underlyings_move():
    """`mid + delta * (live - book)`, and nothing more elaborate.

    Measured against the market's own later print, this beats the stale mid on
    84.1% of in-band observations, taking the median error from $30.00 to
    $8.11. A 301-step binomial re-solve scores $10.96 -- worse -- and costs
    7.61ms per contract against this one's 0.49ms for the whole book.
    """
    marks = _shift([_q(delta=0.45)])
    m = marks["TSLA260918C00380000"]
    assert m.basis == "shifted"
    assert m.value == pytest.approx(3.45 + 0.45 * 3.00)
    assert m.shift == pytest.approx(1.35)


def test_a_shifted_mark_says_it_is_modelled_and_how_old_it_really_is():
    """A bare float cannot say where it came from.

    The same number feeds the exit rules, `equity` and the kill switch, so the
    basis has to travel with it or "provenance travels with every result" is
    unenforceable exactly where it matters. A shifted mark's age is the age of
    the SPOT it was corrected to, because that is what now sets its level.
    """
    m = _shift([_q()], live_spot_age_s=4.9)["TSLA260918C00380000"]
    assert m.is_modelled
    assert m.effective_age_s == 4.9

    recorded = _shift([_q(delta=0.05)])["TSLA260918C00380000"]
    assert not recorded.is_modelled
    assert recorded.basis == "recorded"
    assert recorded.effective_age_s == 915.0


# ------------------------------------------------------------- the guards
@pytest.mark.parametrize("delta", [0.05, 0.20, 0.29, 0.66, 0.85, 0.99])
def test_outside_the_delta_band_nothing_is_shifted(delta):
    """Across the whole book the correction wins on 46.3% -- a coin flip.

    Inside 0.30-0.65 it wins on 84.1%. This is why two independent passes
    disagreed about the method: one measured in the band, one across the book,
    and each was right about its own population.
    """
    m = _shift([_q(delta=delta)])["TSLA260918C00380000"]
    assert m.basis == "recorded", f"delta {delta} was shifted and must not be"


@pytest.mark.parametrize("delta", [SHIFT_DELTA_MIN, 0.45, SHIFT_DELTA_MAX])
def test_inside_the_delta_band_the_shift_applies_including_at_the_edges(delta):
    m = _shift([_q(delta=delta)])["TSLA260918C00380000"]
    assert m.basis == "shifted"


def test_a_put_is_shifted_on_the_magnitude_of_its_delta():
    """Puts carry a negative delta and a falling stock lifts them.

    Reading the band as a signed comparison would exclude every put, which is
    half the book and the side the bot buys when the chart reads down.
    """
    p = OptionQuote(
        occ_symbol="TSLA260918P00360000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="P", strike=360.0, bid=2.00,
        ask=2.10, bid_size=10, ask_size=10, last=2.05, volume=800,
        open_interest=500, iv=0.5, delta=-0.45, gamma=0.01, theta=-0.3,
        vega=0.2)
    m = _shift([p], book_spot=371.00, live_spot=368.00)["TSLA260918P00360000"]
    assert m.basis == "shifted"
    # the stock fell $3, so a -0.45 delta put gains $1.35
    assert m.value == pytest.approx(2.05 + 1.35)


def test_nothing_is_shifted_when_the_spot_sources_disagree():
    """Break-even is ~$0.75 of spot error, measured.

    At $0.50 the correction still beats the stale mid; at $1.00 it is WORSE
    than doing nothing; at $2.00 four times worse. A modelled mark on a broken
    spot feed is worse than a stale recorded one.
    """
    ok = _shift([_q()], spot_disagreement=0.50)["TSLA260918C00380000"]
    assert ok.basis == "shifted"
    for bad in (MAX_SPOT_DISAGREEMENT + 0.01, 1.00, 2.00):
        m = _shift([_q()], spot_disagreement=bad)["TSLA260918C00380000"]
        assert m.basis == "recorded", f"shifted on ${bad} of disagreement"


def test_an_uncorroborated_spot_is_refused_rather_than_assumed_good():
    """Unknown is not zero. No second source means no shift."""
    m = _shift([_q()], spot_disagreement=None)["TSLA260918C00380000"]
    assert m.basis == "recorded"


def test_nothing_is_shifted_in_the_first_thirty_minutes():
    """The book has not reached the session yet.

    Measured 2026-09-09: 136 usable contracts until 09:45:33 ET, then 2,196 at
    09:46:33 -- the book reaches the open exactly at open plus fifteen minutes.
    The opening quotes are also the widest of the day.
    """
    m = _shift([_q()], now=OPENING)["TSLA260918C00380000"]
    assert m.basis == "recorded"
    assert _shift([_q()], now=MIDDAY)["TSLA260918C00380000"].basis == "shifted"


def test_a_missing_spot_leaves_every_mark_recorded():
    for kw in ({"live_spot": None}, {"book_spot": None}):
        m = _shift([_q()], **kw)["TSLA260918C00380000"]
        assert m.basis == "recorded"


def test_a_shift_through_zero_falls_back_to_the_recorded_mid():
    """Below zero the first-order shift has left the range where it means
    anything. The recorded mid is wrong, but it is a price the market printed.
    """
    m = _shift([_q(delta=0.45, bid=0.30, ask=0.34)],
               book_spot=380.0, live_spot=350.0)["TSLA260918C00380000"]
    assert m.basis == "recorded"
    assert m.value == pytest.approx(0.32)


def test_only_restricts_the_shift_to_the_named_contracts():
    """In practice the held book: a wrong mark there is what fires a stop."""
    a, b = _q("TSLA260918C00380000"), _q("TSLA260918C00390000")
    marks = _shift([a, b], only={"TSLA260918C00380000"})
    assert marks["TSLA260918C00380000"].basis == "shifted"
    assert marks["TSLA260918C00390000"].basis == "recorded"


def test_every_quote_with_a_mid_comes_back_so_a_caller_never_guesses():
    """A refused shift returns a recorded mark, never a missing key.

    A gap in the mark map reads downstream as an unpriceable position, which
    drives the capability ladder to L1_FROZEN. A guard must not look like an
    outage.
    """
    quotes = [_q("TSLA260918C00380000", delta=0.45),
              _q("TSLA260918C00390000", delta=0.05)]
    marks = _shift(quotes, now=OPENING)
    assert set(marks) == {"TSLA260918C00380000", "TSLA260918C00390000"}
    assert all(m.basis == "recorded" for m in marks.values())


def test_a_quote_without_a_mid_is_absent_rather_than_invented():
    """A zero or crossed quote has no mid, and none is manufactured for it.

    `OptionQuote.mid` refuses rather than averaging a phantom price (EC-39), and
    this must not undo that by shifting something into existence.
    """
    for bid, ask in ((0.0, 0.0), (3.60, 3.40)):
        q = _q(bid=bid, ask=ask)
        assert q.mid is None, f"fixture {bid}/{ask} was expected to have no mid"
        assert shift_marks([q], book_spot=368.0, live_spot=371.0,
                           book_age_s=915.0, now=MIDDAY,
                           spot_disagreement=0.01) == {}


# ------------------------------------------------- the decision it changes
def test_the_correction_changes_a_stop_decision_the_stale_mark_gets_wrong():
    """The 13x, in one case.

    Reconstructed from 2026-09-09's own recorded prices: the book quoted the
    held contract at a $1.41 mid while pricing TSLA at $368.26, and the stock
    was really at $369.80. The stale mark reads -50.2% against a -50% stop and
    fires. Corrected, it reads about -41% and holds.

    Across six P&L levels and 5,663 scored observations, wrong stop decisions
    fall from 4.36% to 0.33%.
    """
    entry = 2.83
    held = OptionQuote(
        occ_symbol="TSLA260911C00382500", root="TSLA",
        expiry=dt.date(2026, 9, 11), right="C", strike=382.5, bid=1.40,
        ask=1.42, bid_size=20, ask_size=20, last=1.40, volume=5000,
        open_interest=3000, iv=0.52, delta=0.17, gamma=0.02, theta=-0.9,
        vega=0.05)

    stale_mid = held.mid
    assert stale_mid == pytest.approx(1.41)
    assert (stale_mid - entry) / entry < -0.50, "the stale mark fires the stop"

    # delta 0.17 sits outside the band, so this contract is deliberately NOT
    # shifted -- the guard is doing its job, and the honest answer for a wing
    # is the recorded price plus a stale-book warning, not a modelled one.
    m = _shift([held])["TSLA260911C00382500"]
    assert m.basis == "recorded"

    # In band, the same $1.54 move rescues the decision.
    in_band = _shift([_q(delta=0.45, bid=1.40, ask=1.42)],
                     book_spot=368.26, live_spot=369.80)
    v = in_band["TSLA260918C00380000"]
    assert v.basis == "shifted"
    assert (v.value - entry) / entry > -0.50, (
        "the corrected mark must not fire a -50% stop")


def test_a_shifted_mark_is_never_offered_as_a_recorded_price():
    """The rule, asserted structurally rather than by convention."""
    m = Mark(value=1.71, basis="shifted", effective_age_s=5.0, shift=0.30)
    assert m.is_modelled
    assert Mark(value=1.41, basis="recorded", effective_age_s=915.0).is_modelled is False


# ------------------------------------------ the repricer's put model bug
def test_repricing_a_put_at_its_own_spot_returns_its_own_mid():
    """The repricer priced puts with a model the volatility never came from.

    Every implied vol on the surface is produced by inverting the **European**
    `bs_price` -- `implied_vol` has no American branch. Pricing the put back
    through an American binomial adds an early-exercise premium that was never
    removed, so an identity operation returned a number the market never
    printed.

    Measured on a live chain, repricing every quote at its own spot (877 puts,
    919 calls):

        american_puts=True    puts median +$0.157  mean +$0.487  max +$3.63
        american_puts=False   puts median +$0.000  mean +$0.015
        calls, either way          median +$0.000

    That is +$15.65 per contract at the median and up to +$363 on deep ITM
    puts, in the direction that makes every put look dear to hold.
    """
    import datetime as dt

    from tbot.compute.repricer import SurfacePoint, VolSurface, reprice

    asof = dt.date(2026, 9, 9)
    now = dt.datetime(2026, 9, 9, 16, 0, tzinfo=dt.UTC)
    expiry = dt.date(2026, 10, 16)
    spot, strike, iv = 370.0, 400.0, 0.50   # deep ITM put: early exercise bites

    surface = VolSurface(
        [SurfacePoint(expiry=expiry, log_moneyness=lm, iv=iv, right=right)
         for lm in (-0.2, 0.0, 0.2) for right in ("C", "P")], asof)

    put = OptionQuote(
        occ_symbol="TSLA261016P00400000", root="TSLA", expiry=expiry,
        right="P", strike=strike, bid=33.00, ask=33.40, bid_size=5,
        ask_size=5, last=33.20, volume=100, open_interest=900, iv=iv,
        delta=-0.72, gamma=0.01, theta=-0.2, vega=0.4)

    european = reprice(put, surface=surface, live_spot=spot, asof=asof,
                       staleness_s=900.0, now=now)
    american = reprice(put, surface=surface, live_spot=spot, asof=asof,
                       staleness_s=900.0, now=now, american_puts=True)
    assert european is not None and american is not None

    # The American price is genuinely higher -- that is real option maths, and
    # the repo's greeks tests assert it. The defect is applying it to a
    # European-solved vol, so the default must be the consistent one.
    assert american.theo > european.theo, (
        "if these are equal the fixture is not exercising early exercise")
    import inspect
    sig = inspect.signature(reprice)
    assert sig.parameters["american_puts"].default is False, (
        "the default must match the model the surface was solved with")


def test_a_call_is_unaffected_by_the_put_model_choice():
    """Calls were always exact; the fix must not disturb them."""
    import datetime as dt

    from tbot.compute.repricer import SurfacePoint, VolSurface, reprice

    asof = dt.date(2026, 9, 9)
    now = dt.datetime(2026, 9, 9, 16, 0, tzinfo=dt.UTC)
    expiry = dt.date(2026, 10, 16)
    surface = VolSurface(
        [SurfacePoint(expiry=expiry, log_moneyness=lm, iv=0.5, right=r)
         for lm in (-0.2, 0.0, 0.2) for r in ("C", "P")], asof)
    call = _q(delta=0.45)
    a = reprice(call, surface=surface, live_spot=370.0, asof=asof,
                staleness_s=900.0, now=now, american_puts=True)
    b = reprice(call, surface=surface, live_spot=370.0, asof=asof,
                staleness_s=900.0, now=now, american_puts=False)
    assert a is not None and b is not None
    assert a.theo == pytest.approx(b.theo)


# ------------------------- guards the pre-deploy validation demanded
def test_a_mark_carries_the_recorded_price_whatever_the_value_holds():
    """The exit trigger and the exit fill must be able to use the same basis.

    `exit_limit` prices off the recorded bid and the simulator fills against
    the same 900s quote, so a trigger corrected while the fill is not makes the
    error one-sided: the stop fires exactly when `delta * move` is large and
    negative, which is when the stale bid is most flattering. Measured at the
    p90 fifteen-minute move, that flatters paper P&L by $99.59 per contract.
    """
    m = _shift([_q(delta=0.45)])["TSLA260918C00380000"]
    assert m.basis == "shifted"
    assert m.recorded == pytest.approx(3.45), "the book's own mid must survive"
    assert m.value != m.recorded
    r = _shift([_q(delta=0.05)])["TSLA260918C00380000"]
    assert r.recorded == r.value == pytest.approx(3.45)


def test_the_engine_acts_on_the_corrected_basis_and_the_fill_matches_it():
    """Shipped observable and inert, deliberately.

    Asserted on behaviour rather than on a comment: `get_marks` must return the
    recorded price while `marks_detail` keeps what the correction would have
    said. Switching this requires the simulator's fill to be made consistent
    with the trigger first.
    """
    import inspect

    from tbot.app import build

    src = inspect.getsource(build)
    assert "m.value for occ, m in detail.items()" in src, (
        "the engine acts on the corrected basis")
    assert "corrected_marks=lambda:" in src, (
        "the broker must price fills against the same view the decision used, "
        "or the error is one-sided")


def test_nothing_is_shifted_after_the_close():
    """Symmetric with the open, and it was missing.

    Options stop trading at 16:00 while the stock does not, so the book is
    frozen and the underlying keeps moving. Exposure before this guard: 16:00
    to midnight every weekday, roughly 480 cycles.
    """
    after = dt.datetime(2026, 9, 9, 16, 30, tzinfo=ET)
    assert _shift([_q()], now=after)["TSLA260918C00380000"].basis == "recorded"
    late = dt.datetime(2026, 9, 9, 23, 59, tzinfo=ET)
    assert _shift([_q()], now=late)["TSLA260918C00380000"].basis == "recorded"


def test_an_early_close_is_honoured_from_the_exchange_calendar():
    """2026-11-27 closes at 13:00, and the calendar already knows it."""
    from tbot.market_calendar import session_for

    session = session_for(dt.date(2026, 11, 27))
    assert session is not None and session.close.hour == 13, (
        "fixture assumes the 2026-11-27 half day")
    after = dt.datetime(2026, 11, 27, 13, 30, tzinfo=ET)
    assert _shift([_q()], now=after)["TSLA260918C00380000"].basis == "recorded"


def test_an_unknown_spot_age_refuses_rather_than_becoming_zero():
    """Unknown is not zero, inside the field added to carry provenance.

    Outside the session Nasdaq's line is date-only -- `LAST TRADE: $367.81 (AS
    OF SEP 9, 2026)` -- so the price has no clock. Stamping it zero seconds old
    reported a price whose only known property is "sometime today" as the
    freshest number in the system. Measured: 178 marks shifted with
    effective_age_s 0.0.
    """
    m = _shift([_q()], live_spot_age_s=None)["TSLA260918C00380000"]
    assert m.basis == "recorded"


def test_a_move_too_small_to_matter_is_not_dressed_up_as_a_correction():
    """Below $0.25 the correction improves only 38.4% of contracts and its p90
    error rises. Relabelling an unchanged mark "shifted" also inverts "stale
    data is always visibly stale" on the 18.7% of cycles that move less.
    """
    m = _shift([_q()], book_spot=370.00, live_spot=370.10)["TSLA260918C00380000"]
    assert m.basis == "recorded"
    assert m.shift == 0.0
    big = _shift([_q()], book_spot=370.00, live_spot=370.40)["TSLA260918C00380000"]
    assert big.basis == "shifted"


def test_a_non_positive_book_spot_cannot_manufacture_a_price():
    """Cboe's parser can yield exactly 0.0 from a missing `current_price`.

    Measured: book_spot 0.0 against a live 370 with delta 0.50 turns a $5.00
    mid into $190.00 -- $18,500 on one contract -- because the "move" it
    computes is the entire price of the stock.
    """
    for bad in (0.0, -1.0):
        m = _shift([_q(delta=0.50)], book_spot=bad)["TSLA260918C00380000"]
        assert m.basis == "recorded", f"book_spot {bad} was corrected against"


def test_a_non_finite_input_lands_on_the_refusing_side():
    """NaN defeats an ordinary comparison: `nan > 0.75` is False, so a guard
    written as a bare inequality lets it straight through.
    """
    nan = float("nan")
    for kw in ({"book_spot": nan}, {"live_spot": nan},
               {"spot_disagreement": nan}, {"live_spot_age_s": nan},
               {"live_spot": float("inf")}):
        m = _shift([_q()], **kw)["TSLA260918C00380000"]
        assert m.basis == "recorded", f"{kw} produced a modelled mark"


def test_the_liveness_signal_reads_a_field_chain_selection_actually_has():
    """`selection.source` does not exist; the field is `chosen`.

    The full suite passed 1,469 tests with this wrong, because every test stubs
    the chain path -- it only appeared on a live boot, where it raised inside
    the chain stage every cycle, published no snapshot, and left six dashboard
    panels blank. That is this repository's own rule: run it against live data
    before believing it works.
    """
    import dataclasses
    import inspect

    from tbot.app import build
    from tbot.data.chain_router import ChainSelection

    fields = {f.name for f in dataclasses.fields(ChainSelection)}
    assert "chosen" in fields and "source" not in fields
    src = inspect.getsource(build)
    assert "selection.chosen" in src
    assert "selection.source" not in src, (
        "app.py reads a ChainSelection field that does not exist")


# ------------------------------------------- the correction is observable
def test_the_freshness_endpoint_shows_the_book_against_the_live_underlying():
    """Until this existed the correction was a writer with no reader.

    "Stale data is always visibly stale" is a standing rule, and the chain was
    reporting itself as under a minute old while being fifteen minutes behind --
    so the dashboard was the last place an operator could have found out.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    state = DashboardState()
    client = TestClient(create_app(state))

    empty = client.get("/api/freshness").json()
    assert empty["available"] is False

    class Snap:
        spot = 368.00
        underlying_last = 371.00
        data_age_s = 900.0
        age_is_measured = False

    class Q:
        last = 371.02

    state.snapshot, state.quote = Snap(), Q()
    state.marks_detail = {
        "TSLA260918C00380000": Mark(value=4.80, basis="shifted",
                                    effective_age_s=6.0, shift=1.35,
                                    recorded=3.45),
        "TSLA260918C00400000": Mark(value=0.42, basis="recorded",
                                    effective_age_s=900.0, recorded=0.42),
    }
    body = client.get("/api/freshness").json()
    assert body["available"] is True
    assert body["book_age_s"] == 900.0
    assert body["book_age_is_measured"] is False
    assert body["spot_divergence"] == pytest.approx(3.00)
    assert body["spot_disagreement"] == pytest.approx(0.02)
    # The basis is reported from what happened, not from a constant: this
    # field was hardcoded and became a lie the moment the correction was
    # switched on.
    assert body["acting_on"] == "corrected"
    assert body["fill_basis"] == "worse of recorded and corrected"
    assert body["shifted_count"] == 1
    # $1.35 a share is $135 a contract -- the number that prices the decision.
    assert body["largest_divergence_dollars"] == pytest.approx(135.0)
    rows = {r["occ_symbol"]: r for r in body["marks"]}
    assert rows["TSLA260918C00380000"]["basis"] == "shifted"
    assert rows["TSLA260918C00400000"]["corrected"] == pytest.approx(0.42)


def test_the_freshness_endpoint_is_read_only():
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    client = TestClient(create_app(DashboardState()))
    for verb in (client.post, client.put, client.delete, client.patch):
        assert verb("/api/freshness").status_code in (404, 405)


# ------------------------------------- the refusal is said, not merely taken
def test_a_correction_that_cannot_fire_says_so_instead_of_returning_silently():
    """"Off" and "did not fire this cycle" were indistinguishable from outside.

    Every guard returned the same thing -- a full set of `basis="recorded"`
    marks, no log line, no field -- whether the source could never support the
    correction or the tape had simply not moved a quarter. Measured on the live
    bot: Cboe won 9 of 299 regular-session cycles on 2026-09-08 and 8 of 77 on
    2026-09-09, and on every one of them the correction was structurally inert
    and nothing anywhere said so.
    """
    from tbot.compute.freshmark import refusal_reason

    base = dict(book_spot=370.00, live_spot=372.00, spot_disagreement=0.02,
                live_spot_age_s=6.0, now=MIDDAY)
    assert refusal_reason(**base) is None

    cases = {
        "no usable spot": {**base, "book_spot": 0.0},
        "no live underlying": {**base, "live_spot": None},
        "uncorroborated": {**base, "spot_disagreement": None},
        "sources disagree": {**base, "spot_disagreement": 2.00},
        "no usable clock": {**base, "live_spot_age_s": float("nan")},
        "under the minimum move": {**base, "live_spot": 370.10},
        "warmup": {**base, "now": OPENING},
        "after the close": {**base, "now": dt.datetime(2026, 9, 9, 16, 30, tzinfo=ET)},
        "exchange closed": {**base, "now": dt.datetime(2026, 9, 12, 12, 0, tzinfo=ET)},
    }
    reasons = {}
    for label, kwargs in cases.items():
        reason = refusal_reason(**kwargs)
        assert reason is not None, label
        reasons[label] = reason
    # Distinct sentences, because an operator has to act differently on each.
    assert len(set(reasons.values())) == len(reasons)
    assert "$0.75" in reasons["sources disagree"]
    assert "$+0.10" in reasons["under the minimum move"]
    assert "$0.25" in reasons["under the minimum move"]


@pytest.mark.parametrize("kwargs", [
    dict(book_spot=None, live_spot=372.0, spot_disagreement=0.02, live_spot_age_s=6.0),
    dict(book_spot=370.0, live_spot=None, spot_disagreement=0.02, live_spot_age_s=6.0),
    dict(book_spot=370.0, live_spot=372.0, spot_disagreement=None, live_spot_age_s=6.0),
    dict(book_spot=370.0, live_spot=372.0, spot_disagreement=2.0, live_spot_age_s=6.0),
    dict(book_spot=370.0, live_spot=372.0, spot_disagreement=0.02, live_spot_age_s=None),
    dict(book_spot=370.0, live_spot=370.1, spot_disagreement=0.02, live_spot_age_s=6.0),
    dict(book_spot=370.0, live_spot=372.0, spot_disagreement=0.02, live_spot_age_s=6.0),
])
@pytest.mark.parametrize("now", [MIDDAY, OPENING])
def test_the_reason_and_the_refusal_are_one_computation(kwargs, now):
    """The dashboard reports what the loop decided, or it reports nothing.

    `shift_marks` computes its refusal by calling `refusal_reason`, so a panel
    that prints the reason cannot invent one the loop did not have. This is the
    property that makes that true, checked across every guard: a reason exists
    if and only if the marks come back recorded.
    """
    from tbot.compute.freshmark import refusal_reason

    reason = refusal_reason(now=now, **kwargs)
    marks = shift_marks([_q()], book_age_s=900.0, now=now, **kwargs)
    shifted = marks["TSLA260918C00380000"].basis == "shifted"
    assert shifted is (reason is None)


def test_the_freshness_endpoint_will_not_call_a_delayed_price_the_live_one():
    """The regression the parser change would otherwise have shipped.

    Filling `underlying_last` on Cboe -- correctly -- made this panel render a
    900-second-old number under the label "TSLA actually" beside "the book is
    behind by $+0.00". Both are false, and before the parser change both showed
    an honest dash. This panel's own docstring is "stale data is always visibly
    stale"; a confident falsehood there is worse than the gap it filled.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app
    from tests.conftest import SNAP_ASOF, SNAP_INGEST

    state = DashboardState()
    client = TestClient(create_app(state))

    payload = ('{"timestamp": "2026-09-03 13:48:11", "data": {'
               '"current_price": 372.805, "close": 372.805, '
               '"last_trade_time": "2026-09-03T09:33:11", "options": []}}')
    from tbot.data.chain import parse_cboe
    state.snapshot = parse_cboe(payload, ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)

    body = client.get("/api/freshness").json()
    assert body["underlying_last_is_realtime"] is False
    assert body["correction_available"] is False
    assert "as delayed as its own" in body["correction_refused_because"]
    # Not a divergence of $0.00, which reads as "the book is up to date".
    assert body["spot_divergence"] is None


def test_the_freshness_endpoint_says_why_a_live_source_did_not_correct():
    """The commoner case, which stayed silent when only the source was reported.

    Most refusals are not "this source cannot" but "not this cycle": the tape
    moved less than a quarter, or the warmup is still running, or the two spot
    feeds disagree. Reporting only the first kind leaves the panel silent on
    18.7% of cycles by the minimum-move guard alone.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    state = DashboardState()
    client = TestClient(create_app(state))

    class Snap:
        source = "nasdaq_chain"
        spot = 370.00
        underlying_last = 370.04          # four cents: under the $0.25 minimum
        underlying_last_ts = dt.datetime.now(dt.UTC)
        underlying_realtime = True
        data_age_s = 900.0
        age_is_measured = False
        correction_available = True
        correction_unavailable_reason = None

    class Q:
        last = 370.05

    state.snapshot, state.quote = Snap(), Q()
    body = client.get("/api/freshness").json()
    assert body["correction_available"] is True
    assert body["underlying_last_is_realtime"] is True
    assert "minimum move" in body["correction_refused_because"]


@pytest.mark.xfail(
    reason="app.py must read `snap.correction_spot` rather than "
           "`snap.underlying_last`, and `snap.liveness_ts` rather than "
           "`snap.underlying_last_ts`, or Cboe's 900s-delayed print reaches "
           "`live_spot` on any edit that breaks the spot/underlying assignment "
           "identity, and its overnight stamp reads DEAD on a critical source "
           "and pins the ladder to L2 through the open. app.py is owned by the "
           "orchestrator and this change may not edit it. Left non-strict on "
           "purpose: whoever applies the two edits should see an XPASS and "
           "delete this marker, not a red suite.",
)
def test_the_delayed_underlying_flag_has_a_reader_in_the_trading_loop():
    """A component that is built, tested and never called is not a feature."""
    import inspect

    from tbot.app import build

    src = inspect.getsource(build)
    assert "snap.correction_spot" in src
    assert "liveness_ts" in src
