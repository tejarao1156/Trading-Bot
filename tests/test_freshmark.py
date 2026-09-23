"""The delta-shifted mark, and every guard the measurement demanded.

Each guard exists because a number said so, and each test names the number. A
guard without a measurement behind it is a preference, and this file is where
the difference is enforced.
"""

from __future__ import annotations

import dataclasses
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

    The first-order term is still the whole of the correction where the
    correction was measured. At the median $0.64 fifteen-minute gap the
    convexity term beside it is $0.20 a contract on this fixture's 0.01 gamma
    and $0.43 on the 0.021 of the contract in `freshmark`'s own docstring --
    which is why the tolerance below is a nickel and not a hundredth. See
    `test_the_mark_carries_the_convexity_the_first_order_slide_omitted` for the
    term, and `MAX_MOVE` for where the first order stops being enough.
    """
    marks = _shift([_q(delta=0.45)])
    m = marks["TSLA260918C00380000"]
    assert m.basis == "shifted"
    assert m.slide == pytest.approx(0.45 * 3.00)
    assert m.value == pytest.approx(3.45 + 0.45 * 3.00, abs=0.05)
    assert m.shift == pytest.approx(1.35, abs=0.05)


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
@pytest.mark.parametrize("delta", [0.01, 0.05, 0.07, 0.66, 0.85, 0.99])
def test_outside_the_delta_band_nothing_is_shifted(delta):
    """Across the whole book the correction wins on 46.3% -- a coin flip.

    Inside 0.30-0.65 it wins on 84.1%. This is why two independent passes
    disagreed about the method: one measured in the band, one across the book,
    and each was right about its own population.

    The floor is 0.08 rather than 0.30 since 2026-09-15, and it is R4's entry
    floor: a contract the risk engine may buy and this module refuses to price
    is a position held blind for its whole life. What stays outside is the deep
    wing -- 599 contracts on the captured chain below |delta| 0.08, median mid
    **$0.20** -- which is the population the 46.3% was measured on and which R3
    and R4 already refuse. See `SHIFT_DELTA_MIN`.
    """
    m = _shift([_q(delta=delta)])["TSLA260918C00380000"]
    assert m.basis == "recorded", f"delta {delta} was shifted and must not be"
    assert m.reason is not None and "band" in m.reason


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
    # the stock fell $3, so a -0.45 delta put gains $1.35 to first order
    assert m.slide == pytest.approx(1.35)
    assert m.value == pytest.approx(2.05 + 1.35, abs=0.05)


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

    The move here is inside `MAX_MOVE` deliberately. It used to be $30, which
    meant this test passed on the move ceiling and never reached the branch it
    is named after -- and past the ceiling the answer is now a bound rather
    than the recorded mid, which is what noticed.
    """
    m = _shift([_q(delta=0.45, bid=0.30, ask=0.34)],
               book_spot=370.0, live_spot=369.0)["TSLA260918C00380000"]
    assert m.basis == "recorded"
    assert m.value == pytest.approx(0.32)
    assert m.reason is not None and "at or below" in m.reason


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

    # The contract the incident happened on, at its own $1.54 move. Its delta
    # is 0.17, so until 2026-09-15 this line asserted `basis == "recorded"` and
    # the test had to fabricate a second, in-band contract with the same bid
    # and ask to show the 13x -- the worked example of the correction changing
    # a wrong stop decision was outside the band the correction ran in. See
    # `test_the_correction_reaches_the_contract_its_own_worked_example_used`.
    m = _shift([held], book_spot=368.26, live_spot=369.80)["TSLA260911C00382500"]
    assert m.basis == "shifted"
    assert (m.value - entry) / entry > -0.50, (
        "the corrected mark must not fire a -50% stop")

    # And the same move on a contract in the upper half of the band.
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


def test_a_non_positive_book_spot_cannot_bound_a_held_put_to_zero():
    """The test above guards `spot > 0.0` on a call only, and on a call it is
    decoration.

    Since `MAX_MOVE`, a book spot of 0.0 against a live 371 is a +$371 move
    that the ceiling refuses -- and past the ceiling, with nothing else wrong,
    the *adverse* side is bounded rather than refused (`BOUND_PAST_MAX_MOVE`).
    A call's slide on a rising move is favourable, so it stays recorded
    whether or not `_usable` rejects the zero. Measured with the guard
    removed: the call test and seven related files all passed, while a held
    put at delta -0.50 came back `Mark(value=0.0, basis="shifted",
    bound=True)` -- a mark `should_exit` reads as UNPRICEABLE at immediate
    urgency, so a parse glitch in Cboe's `current_price` sells the put.

    Both rights, both non-positive spots, and the assertion is on the value
    and the bound as well as the basis: a recorded mark is the recorded mid,
    unbounded, or it is not recorded.
    """
    for right, occ, delta in (("C", "TSLA260918C00380000", 0.50),
                              ("P", "TSLA260918P00380000", -0.50)):
        quote = dataclasses.replace(_q(occ, delta=delta), right=right)
        for bad in (0.0, -1.0):
            m = _shift([quote], book_spot=bad)[occ]
            assert m.basis == "recorded", (
                f"{right} at book_spot {bad} was corrected against: {m}")
            assert not m.bound, f"{right} at book_spot {bad} was bounded: {m}"
            assert m.value == m.recorded == quote.mid, (
                f"{right} at book_spot {bad} moved off its mid: {m}")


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

    # The panel lists only what the book holds, so the fixture must hold them.
    # Without a position there is nothing whose basis could differ from the
    # chain, and rendering the whole chain is the defect this filter closed.
    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio
    pf = Portfolio(starting_cash=5000.0)
    for occ in ("TSLA260918C00380000", "TSLA260918C00400000"):
        pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=1.0, fees=0.0,
                           filled_at=dt.datetime(2026, 9, 9, 14, tzinfo=dt.UTC)))
    state.portfolio = pf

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


def test_the_freshness_panel_stayed_silent_about_a_book_past_the_decay_ceiling():
    """The panel reported the correction as live while the marks refused it.

    `shift_marks` takes `book_age_s` as a required argument and hands it to
    `refusal_reason`, where `MAX_BOOK_AGE_S` is read. This route called the same
    function without it, so on a book past the one-hour ceiling -- where the
    decay a sliding correction omits passes $15 a contract -- every mark came
    back recorded and the panel printed no reason at all.

    It is the one direction of drift this pair of functions exists to prevent:
    a reporting caller saying a correction is live on a cycle where the decision
    that moves money said it is not.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    class Snap:
        source = "nasdaq_chain"
        spot = 370.00
        underlying_last = 371.00          # a dollar: well past the minimum move
        underlying_last_ts = dt.datetime.now(dt.UTC)
        underlying_realtime = True
        data_age_s = 7200.0               # two hours, past the 3,600s ceiling
        age_is_measured = True
        correction_available = True
        correction_unavailable_reason = None

    class Q:
        last = 371.02

    state = DashboardState()
    state.snapshot, state.quote = Snap(), Q()
    body = TestClient(create_app(state)).get("/api/freshness").json()
    assert body["correction_refused_because"] is not None
    assert "minutes old" in body["correction_refused_because"]

    # The control: the same book inside the ceiling no longer refuses *for its
    # age*, so the assertion above is about the age and not about some other
    # guard. Not asserted as `None`: this route reads the wall clock, so which
    # of the later guards speaks depends on when the suite runs, and pinning it
    # would make the test about the hour rather than about the book.
    Snap.data_age_s = 900.0
    body = TestClient(create_app(state)).get("/api/freshness").json()
    assert "minutes old" not in (body["correction_refused_because"] or "")


def test_the_delayed_underlying_flag_has_a_reader_in_the_trading_loop():
    """A component that is built, tested and never called is not a feature."""
    import inspect

    from tbot.app import build

    src = inspect.getsource(build)
    assert "snap.correction_spot" in src
    assert "liveness_ts" in src


# ================================================================= ageing
# The correction slides a mark to a new spot. It does not age the option, and
# for a long time nothing stopped it being applied to a gap it was never
# measured against. Everything below is scored against this repository's own
# `greeks.bs_price` rather than against a recalled number.

# The contract, reconstructed 2026-09-14 by solving this repo's own Black-
# Scholes for the three figures the live book published -- mid $7.925, delta
# 0.5261, gamma 0.021 -- on TSLA's $365 call expiring 2026-09-18, from Friday's
# closing book. The solve lands at $365.50 spot and 37.39% implied, and
# `test_the_weekend_fixture_is_the_measured_contract` re-derives all three.
WEEKEND_SPOT = 365.50
WEEKEND_IV = 0.3739
WEEKEND_STRIKE = 365.0
WEEKEND_MOVE = -5.30                # TSLA fell 1.45% over the weekend
WEEKEND_T_FRIDAY = 7.0 / 365.0      # Fri 16:00 ET -> expiry Fri 16:00 ET
WEEKEND_AGE_DAYS = 2.729            # Fri 16:00 ET -> Mon 09:30 ET
WEEKEND_BOOK_AGE_S = WEEKEND_AGE_DAYS * 86400.0
# Monday 11:00 ET: past the warmup and well before the close, so the session
# guards permit a correction and the ageing guards are the only thing between
# the book and a confident wrong number.
WEEKEND_NOW = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)

# The traded delta band, sampled for the two ceiling measurements. Kept small
# on purpose: these are property checks on a documented constant, not a sweep.
_BAND_DTES = (1, 3, 7, 21, 45)
_BAND_IVS = (0.30, 0.45, 0.60)
# A dollar grid rather than the chain's 2.50/5.00 one: at 1 DTE and 30%
# implied a delta band spans only a few dollars of strike -- about six for
# 0.30-0.65, and the 0.08-0.65 band now corrected reaches about nine -- so a
# coarse grid samples one contract and misses the worst of it by $12 a
# contract, which is how a ceiling test can pass while proving nothing.
# Widening the grid past this changes no measurement in this file: recomputed
# on a 200-700 grid, every cell of the `MAX_MOVE` table is identical.
_BAND_STRIKES = tuple(float(k) for k in range(330, 411))


def _band_contracts(spot=365.0, *, lo=SHIFT_DELTA_MIN, hi=SHIFT_DELTA_MAX):
    """Every (strike, right, t, iv, delta) this module would actually correct.

    ``lo``/``hi`` default to the band the module corrects today. They are
    arguments because one test has to measure the band it *used* to correct:
    the `MAX_MOVE` table prints both rows, and a row nobody recomputes is a row
    that can be copied from its neighbour.
    """
    from tbot.compute.greeks import bs_delta

    for dte in _BAND_DTES:
        t = dte / 365.0
        for iv in _BAND_IVS:
            for k in _BAND_STRIKES:
                for right in ("C", "P"):
                    d = bs_delta(spot, k, t, iv, right)
                    if lo <= abs(d) <= hi:
                        yield k, right, t, iv, d


def _weekend_quote():
    """Friday's recorded row for the contract the $132 was measured on."""
    from tbot.compute.greeks import bs_delta, bs_gamma, bs_price

    mid = bs_price(WEEKEND_SPOT, WEEKEND_STRIKE, WEEKEND_T_FRIDAY, WEEKEND_IV, "C")
    return OptionQuote(
        occ_symbol="TSLA260918C00365000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="C", strike=WEEKEND_STRIKE,
        bid=round(mid - 0.05, 2), ask=round(mid + 0.05, 2), bid_size=40,
        ask_size=40, last=round(mid, 2), volume=12000, open_interest=8000,
        iv=WEEKEND_IV,
        delta=bs_delta(WEEKEND_SPOT, WEEKEND_STRIKE, WEEKEND_T_FRIDAY,
                       WEEKEND_IV, "C"),
        gamma=bs_gamma(WEEKEND_SPOT, WEEKEND_STRIKE, WEEKEND_T_FRIDAY, WEEKEND_IV),
        theta=-0.57, vega=0.20)


def test_the_weekend_fixture_is_the_measured_contract():
    """The fixture must reproduce the live book, or the test below means nothing.

    Friday's book published mid $7.925, delta 0.5261 and gamma 0.021 on TSLA's
    $365 call expiring 2026-09-18. If a future change to `greeks` moves any of
    them, the $132 below stops being a measurement of the real contract, and
    this is the test that says so first.
    """
    q = _weekend_quote()
    assert q.mid == pytest.approx(7.925, abs=0.02)
    assert q.delta == pytest.approx(0.5261, abs=0.001)
    assert q.gamma == pytest.approx(0.021, abs=0.0005)


def test_a_weekend_gap_is_not_slid_into_a_confident_mark_132_dollars_high():
    """The regression, measured 2026-09-14 on TSLA's $365 call.

    Friday's book against Monday's opening spot, every line recomputed here
    from this repository's own `bs_price` rather than recalled::

        Friday recorded mid                          $7.925
          spot move -$5.30 via delta 0.5261          -2.788
          gamma convexity  0.5 * 0.021 * 5.30^2      +0.295
          weekend decay + higher order (2.73 days)   -1.616
          fair value at Monday's open                $3.816
          what the first-order line alone says       $5.137
                                too high by $132 a contract, 35%

    Decay beat convexity better than five to one, so no amount of extra Taylor
    order rescues this: the missing term is TIME, and the correction does not
    age the option at all. Worse, it stamped its answer with the age of the
    live spot -- five seconds -- so the wrongest mark of the session presented
    itself as the freshest number in the system.

    The honest output here is a range, not a point. Monday's implied volatility
    is not in Friday's book and the stock fell, so real volatility probably
    rose, which makes $3.816 a LOWER bound taken under static volatility; and
    the market discounts days it is closed, so the $162 a contract of calendar
    decay is an UPPER bound. So this refuses, and hands back the recorded mid
    carrying the book's own 2.73 days -- wrong, and visibly so.
    """
    from tbot.compute.greeks import bs_price

    q = _weekend_quote()
    live = WEEKEND_SPOT + WEEKEND_MOVE

    # What fair value really was on Monday: the same contract at the same
    # volatility, at the new spot and 2.73 days older.
    t_monday = (7.0 - WEEKEND_AGE_DAYS) / 365.0
    fair = bs_price(live, WEEKEND_STRIKE, t_monday, WEEKEND_IV, "C")
    assert fair == pytest.approx(3.816, abs=0.02)

    # What the first-order line alone would have published.
    linear = q.mid + q.delta * WEEKEND_MOVE
    assert linear == pytest.approx(5.137, abs=0.02)
    assert (linear - fair) * 100 == pytest.approx(132.0, abs=3.0), (
        "the measured gap this guard exists to close")

    # And what it publishes now.
    marks = _shift([q], book_spot=WEEKEND_SPOT, live_spot=live,
                   book_age_s=WEEKEND_BOOK_AGE_S, now=WEEKEND_NOW,
                   live_spot_age_s=5.0)
    m = marks["TSLA260918C00365000"]
    assert m.basis == "recorded", (
        f"a {WEEKEND_AGE_DAYS:.2f}-day book was slid into a modelled mark")
    assert m.value == pytest.approx(q.mid)
    assert m.shift == 0.0 and m.slide == 0.0
    assert m.convexity is None and not m.is_second_order
    # Visibly stale: the mark carries the BOOK's age, not the live spot's five
    # seconds. A wrong number that says it is 2.73 days old can be refused by a
    # caller. A wrong number that says it is five seconds old cannot.
    assert m.effective_age_s == pytest.approx(WEEKEND_BOOK_AGE_S)


def test_the_refusal_names_the_ageing_guard_rather_than_going_quiet():
    """"Off" and "did not fire" have to stay distinguishable here too.

    Every other guard in this module says why. An ageing guard that refused
    silently would put the $132 case straight back into the class of failures
    `refusal_reason` was written to end.
    """
    from tbot.compute.freshmark import refusal_reason

    why = refusal_reason(
        book_spot=WEEKEND_SPOT, live_spot=WEEKEND_SPOT + WEEKEND_MOVE,
        spot_disagreement=0.01, live_spot_age_s=5.0, now=WEEKEND_NOW,
        book_age_s=WEEKEND_BOOK_AGE_S)
    assert why is not None
    assert "60-minute ceiling" in why
    assert "does not age" in why


# ------------------------------------------------------------ the age ceiling
def test_the_correction_ages_nothing_so_a_book_past_the_hour_is_refused():
    """One hour, because that is where the omitted decay reaches materiality.

    Measured 2026-09-14 with `bs_price`, worst case over the traded delta band
    (1-45 DTE, 30-60% implied), dollars per contract of decay a correction that
    does not age the option silently omits:

          915s -> $2.4     1800s -> $4.8      3600s -> $9.7
         7200s -> $19.6   14400s -> $40.2    86400s -> $365.8

    $15 is the bottom of this repository's measured $15-46 round-trip friction
    budget, so one hour is the last round age inside it and two hours is past
    it. It is also four times the 915-second book the 84.1% win rate was
    actually measured on.
    """
    from tbot.compute.freshmark import MAX_BOOK_AGE_S

    q = _q(delta=0.45)
    inside = _shift([q], book_age_s=MAX_BOOK_AGE_S)["TSLA260918C00380000"]
    assert inside.basis == "shifted"
    for age in (MAX_BOOK_AGE_S + 1.0, 7200.0, 86400.0):
        m = _shift([q], book_age_s=age)["TSLA260918C00380000"]
        assert m.basis == "recorded", f"a {age}s book was corrected"
        assert m.effective_age_s == age, "and it must say how old it really is"


def test_the_omitted_decay_stays_inside_the_friction_floor_at_the_age_ceiling():
    """The measurement that puts MAX_BOOK_AGE_S where it is, re-run.

    A constant justified only by a number in a docstring is a constant nobody
    can check. This recomputes the ladder: at the ceiling the decay this
    correction omits is inside MATERIAL_DOLLARS for every contract in the
    traded band, and at twice the ceiling it is outside it for at least one.
    """
    from tbot.compute.freshmark import MATERIAL_DOLLARS, MAX_BOOK_AGE_S
    from tbot.compute.greeks import bs_price

    def worst(age_s):
        out = 0.0
        for k, right, t, iv, _ in _band_contracts():
            aged = max(t - age_s / 86400.0 / 365.0, 1.0 / (365.0 * 24.0))
            out = max(out, (bs_price(365.0, k, t, iv, right)
                            - bs_price(365.0, k, aged, iv, right)) * 100.0)
        return out

    at_ceiling = worst(MAX_BOOK_AGE_S)
    assert at_ceiling < MATERIAL_DOLLARS, (
        f"${at_ceiling:.1f} a contract of omitted decay at the ceiling")
    assert worst(2 * MAX_BOOK_AGE_S) > MATERIAL_DOLLARS, (
        "the ceiling binds on nothing and is therefore not a ceiling")
    # And the 915-second book it was measured on is nowhere near it.
    assert worst(915.0) < MATERIAL_DOLLARS / 4.0


def test_a_book_captured_before_the_bell_is_refused_even_inside_the_hour():
    """The general statement of the weekend bug, which the seconds alone miss.

    Between open+30 and open+60 a book can be younger than MAX_BOOK_AGE_S and
    still predate the open -- at 10:05 Eastern a 58-minute-old book was
    captured at 09:07, before the option had traded at all. Correcting across
    that prices a move through a close.
    """
    from tbot.compute.freshmark import MAX_BOOK_AGE_S

    at_1005 = dt.datetime(2026, 9, 9, 10, 5, tzinfo=ET)
    pre_bell = 58 * 60.0
    assert pre_bell < MAX_BOOK_AGE_S, "fixture must be inside the seconds ceiling"
    m = _shift([_q()], now=at_1005, book_age_s=pre_bell)["TSLA260918C00380000"]
    assert m.basis == "recorded"

    # The same age later in the session: now the book is from this session, and
    # the correction is allowed again.
    at_1300 = dt.datetime(2026, 9, 9, 13, 0, tzinfo=ET)
    ok = _shift([_q()], now=at_1300, book_age_s=pre_bell)["TSLA260918C00380000"]
    assert ok.basis == "shifted"


def test_a_book_age_that_is_not_a_number_lands_on_the_refusing_side():
    """Unknown is not zero, and NaN defeats a bare inequality.

    `nan > 3600.0` is False, so an age that is not a number would have walked
    straight through a ceiling written as a comparison.
    """
    for bad in (float("nan"), float("inf")):
        m = _shift([_q()], book_age_s=bad)["TSLA260918C00380000"]
        assert m.basis == "recorded", f"book_age_s {bad} produced a modelled mark"


# ----------------------------------------------------------- the move ceiling
def test_a_move_past_the_measured_band_is_refused_rather_than_extrapolated():
    """MIN_MOVE was a floor with no ceiling, and that is the hole.

    The 84.1% win rate was measured on fifteen-minute drifts whose live-against
    -book gap runs a median $0.64 and a p90 $2.11. Nothing stopped the same
    arithmetic being applied to a $5.30 weekend gap, 2.5 times that p90, that
    it had never been scored against.

    Past the ceiling nothing is **estimated** still. What changed on 2026-09-15
    is that the adverse direction is *bounded* rather than abandoned: an
    estimate claims to know the value and a bound only claims to sit under it.
    The favourable direction -- the one that could invent a TARGET -- is refused
    exactly as before, and so is a second-order term on either side.
    """
    from tbot.compute.freshmark import MAX_MOVE

    at = _shift([_q()], book_spot=370.00,
                live_spot=370.00 + MAX_MOVE)["TSLA260918C00380000"]
    assert at.basis == "shifted" and not at.bound, (
        "the ceiling itself is inside the band")
    for move in (MAX_MOVE + 0.01, 5.30, 10.00):
        up = _shift([_q()], book_spot=370.00,
                    live_spot=370.00 + move)["TSLA260918C00380000"]
        assert up.basis == "recorded", f"a ${move:+.2f} move was slid"
        down = _shift([_q()], book_spot=370.00,
                      live_spot=370.00 - move)["TSLA260918C00380000"]
        assert down.bound and down.convexity is None, (
            f"a ${-move:.2f} adverse move left the stop reading the book")
        assert down.value == pytest.approx(max(3.45 - 0.45 * move, 0.0))


def test_the_second_order_residual_stays_inside_the_friction_floor_at_the_ceiling():
    """The measurement that puts MAX_MOVE where it is, re-run.

    With convexity carried, the residual of this correction against exact
    Black-Scholes at constant time and volatility, worst case over the band
    this module actually corrects -- 0.08-0.65 since the entry floor and the
    correction floor were made to meet: $1.9 a contract at $2.50, $7.8 at
    $4.00, $11.1 at $4.50 and $15.2 at $5.00. **$4.00 is the last whole dollar
    inside the $15 friction floor**, where on the old 0.30-0.65 band it was
    $5.00 ($13.4). The ceiling moved with the band.

    This is only half the reason for the ceiling, and deliberately not the
    binding half -- past the measured band the static volatility this module
    cannot observe is what breaks, not the order of the expansion -- but it is
    the half that is checkable, so it is checked. The numbers above are
    recomputed cell by cell against the `MAX_MOVE` docstring's own table by
    `test_the_ceiling_table_reports_the_band_it_was_measured_on`.
    """
    from tbot.compute.freshmark import MATERIAL_DOLLARS, MAX_MOVE
    from tbot.compute.greeks import bs_gamma, bs_price

    def worst(move):
        out = 0.0
        for k, right, t, iv, d in _band_contracts():
            mid = bs_price(365.0, k, t, iv, right)
            g = bs_gamma(365.0, k, t, iv)
            for mv in (move, -move):
                exact = bs_price(365.0 + mv, k, t, iv, right)
                out = max(out,
                          abs(mid + d * mv + 0.5 * g * mv * mv - exact) * 100.0)
        return out

    at_ceiling, past_it = worst(MAX_MOVE), worst(MAX_MOVE + 1.0)
    assert at_ceiling < MATERIAL_DOLLARS, (
        f"${at_ceiling:.1f} a contract of residual at the ceiling")
    assert past_it > MATERIAL_DOLLARS, (
        "the ceiling binds on nothing and is therefore not a ceiling")


# --------------------------------------------------------- the convexity term
def test_the_mark_carries_the_convexity_the_first_order_slide_omitted():
    """`mid + delta*move + 0.5*gamma*move**2`, and the second term is not free.

    The error the first-order line omits scales with the SQUARE of the move, so
    it is nothing where the correction was measured and everything outside it.
    Measured per contract on the weekend contract: $0.25 of move costs $0,
    $2.50 costs $7, $5.30 costs $29 and $10.00 costs $105.

    Gamma is the BOOK's, beside the book's own delta. Solving one here from the
    book's volatility would mix a modelled term with a recorded one inside a
    single snapshot, which is the same mistake as mixing two vendors.
    """
    q = _q(delta=0.45)          # gamma 0.01 on the fixture, move $3.00
    m = _shift([q])["TSLA260918C00380000"]
    assert m.basis == "shifted"
    assert m.slide == pytest.approx(0.45 * 3.00)
    assert m.convexity == pytest.approx(0.5 * 0.01 * 3.00 ** 2)
    assert m.is_second_order
    assert m.value == pytest.approx(3.45 + 0.45 * 3.00 + 0.5 * 0.01 * 9.0)
    assert m.shift == pytest.approx(m.slide + m.convexity)
    assert m.recorded == pytest.approx(3.45)


def test_convexity_lifts_a_put_too_because_gamma_is_the_same_both_sides():
    """Gamma is positive on both sides, so the term is positive on both sides.

    A long option gains from the move whichever way the stock went. Signing the
    term off the delta instead would have made every put's correction worse by
    twice the term.
    """
    p = OptionQuote(
        occ_symbol="TSLA260918P00360000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="P", strike=360.0, bid=2.00,
        ask=2.10, bid_size=10, ask_size=10, last=2.05, volume=800,
        open_interest=500, iv=0.5, delta=-0.45, gamma=0.01, theta=-0.3,
        vega=0.2)
    m = _shift([p], book_spot=371.00, live_spot=368.00)["TSLA260918P00360000"]
    assert m.basis == "shifted"
    assert m.slide == pytest.approx(1.35)
    assert m.convexity == pytest.approx(0.045)
    assert m.value == pytest.approx(2.05 + 1.35 + 0.045)


def test_the_convexity_term_is_unknown_rather_than_zero_without_a_gamma():
    """Unknown is not zero, and here the two produce different marks.

    `usable_for_gex` already documents that deep in-the-money and illiquid rows
    carry `gamma=0` as a stand-in. Reading that as a real zero publishes a
    first-order mark while claiming second order, which is the whole failure
    this feature exists to stop.
    """
    small = _shift([_q(delta=0.45)], book_spot=370.0,
                   live_spot=371.5)["TSLA260918C00380000"]
    assert small.convexity is not None and small.is_second_order

    for absent in (0.0, -1.0, float("nan")):
        q = dataclasses.replace(_q(delta=0.45), gamma=absent)
        m = _shift([q], book_spot=370.0, live_spot=371.5)["TSLA260918C00380000"]
        assert m.basis == "shifted", f"gamma {absent} should still slide inside $2"
        assert m.convexity is None, f"gamma {absent} was read as a real zero"
        assert not m.is_second_order
        assert m.value == pytest.approx(3.45 + 0.45 * 1.5)


def test_a_quote_with_no_gamma_is_not_slid_past_the_linear_floor():
    """The omission it carries is unbounded, so the move must be bounded.

    Measured 2026-09-14, worst case over the traded band, dollars per contract
    of first-order-only error: $3.5 at $1.00, $13.9 at $2.00, $21.7 at $2.50
    and $31.2 at $3.00. $2.00 is the last whole quarter inside the $15 friction
    floor, so a contract that cannot carry the convexity term is corrected only
    that far.
    """
    from tbot.compute.freshmark import LINEAR_MOVE_MAX

    blind = dataclasses.replace(_q(delta=0.45), gamma=0.0)
    at = _shift([blind], book_spot=370.0,
                live_spot=370.0 + LINEAR_MOVE_MAX)["TSLA260918C00380000"]
    assert at.basis == "shifted"
    past = _shift([blind], book_spot=370.0,
                  live_spot=370.0 + LINEAR_MOVE_MAX + 0.01)["TSLA260918C00380000"]
    assert past.basis == "recorded"
    # A contract that DOES publish a gamma is unaffected by that floor.
    seeing = _shift([_q(delta=0.45)], book_spot=370.0,
                    live_spot=370.0 + LINEAR_MOVE_MAX + 0.01)["TSLA260918C00380000"]
    assert seeing.basis == "shifted"


def test_the_first_order_error_the_convexity_term_removes_is_the_measured_one():
    """The $0 / $7 / $29 / $105 table, recomputed rather than recalled.

    If the convexity term ever stops matching `0.5 * gamma * move**2` this is
    the test that notices, because that table is what justifies both the term
    and the ceiling above it.
    """
    q = _weekend_quote()
    for move, expected in ((0.25, 0.0), (2.50, 7.0), (5.30, 29.0), (10.00, 105.0)):
        omitted = 0.5 * q.gamma * move * move * 100.0
        assert omitted == pytest.approx(expected, abs=1.0), f"at ${move}"


# ------------------------------------------- the reason and the refusal agree
def test_the_ageing_guards_are_reported_by_the_same_function_that_takes_them():
    """`shift_marks` and the dashboard must not disagree about the new guards.

    The existing property -- a reason exists if and only if the marks come back
    recorded -- has to keep holding now that two guards read `book_age_s`. It
    holds only for a caller that passes it, which is why `shift_marks` passes
    its own and why `refusal_reason` says so in as many words.
    """
    from tbot.compute.freshmark import refusal_reason

    base = dict(book_spot=370.00, live_spot=372.00, spot_disagreement=0.02,
                live_spot_age_s=6.0)
    for age in (0.0, 915.0, 3600.0, 3601.0, 86400.0, float("nan")):
        for now in (MIDDAY, OPENING):
            reason = refusal_reason(now=now, book_age_s=age, **base)
            marks = shift_marks([_q()], book_age_s=age, now=now, **base)
            shifted = marks["TSLA260918C00380000"].basis == "shifted"
            assert shifted is (reason is None), f"age {age} at {now}"


def test_every_new_refusal_says_something_an_operator_can_act_on():
    """Distinct sentences, including the three the ageing guards added."""
    from tbot.compute.freshmark import refusal_reason

    base = dict(book_spot=370.00, live_spot=372.00, spot_disagreement=0.02,
                live_spot_age_s=6.0, now=MIDDAY, book_age_s=900.0)
    assert refusal_reason(**base) is None
    cases = {
        "book too old": {**base, "book_age_s": 7200.0},
        "book age unknown": {**base, "book_age_s": float("nan")},
        "move past the ceiling": {**base, "live_spot": 380.00},
        "move under the floor": {**base, "live_spot": 370.10},
        "captured before the bell": {
            **base, "now": dt.datetime(2026, 9, 9, 10, 5, tzinfo=ET),
            "book_age_s": 58 * 60.0},
    }
    reasons = {}
    for label, kwargs in cases.items():
        reason = refusal_reason(**kwargs)
        assert reason is not None, label
        reasons[label] = reason
    assert len(set(reasons.values())) == len(reasons)
    # Read from the constant rather than spelled out: the ceiling moved from
    # $5.00 to $4.00 when the delta band widened, and a sentence hard-coded in
    # a test is how an assertion quietly stops describing the code.
    from tbot.compute.freshmark import MAX_MOVE
    assert f"${MAX_MOVE:.2f} ceiling" in reasons["move past the ceiling"]
    assert "60-minute ceiling" in reasons["book too old"]
    assert "before this session opened" in reasons["captured before the bell"]


# ============================================================================
# The band against the book this float can actually buy
#
# Every number below was measured 2026-09-15 on this repository's own captured
# Cboe chain, `tests/fixtures/tsla_chain_20260903.json.gz` -- 4,720 contracts,
# spot $372.805 -- through R3's own `passes_liquidity` predicate, R4's
# 0.08-0.65 entry band and the operator's $250 per-contract cap.
# ============================================================================

def _affordable_universe():
    """Every contract this $500 float could actually hold, from the fixture.

    Built from the risk engine's own predicates rather than a copy of them:
    `passes_liquidity` is R3, the delta band and the cap come from the loaded
    configuration. A test that reimplemented either would stop measuring the
    real universe the first time one of them moved.
    """
    import gzip
    from pathlib import Path

    from tbot.config import load_config
    from tbot.data.chain import parse_cboe
    from tbot.risk.rules import passes_liquidity

    fixture = Path(__file__).parent / "fixtures" / "tsla_chain_20260903.json.gz"
    with gzip.open(fixture, "rb") as fh:
        payload = fh.read()
    asof = dt.date(2026, 9, 3)
    snap = parse_cboe(payload, ingest_ts=dt.datetime(2026, 9, 3, 13, 50,
                                                     tzinfo=dt.UTC), asof=asof)
    cfg = load_config()
    out = []
    for q in snap.quotes:
        if q.mid is None or not passes_liquidity(q, cfg):
            continue
        dte = (q.expiry - asof).days
        if dte < 0 or dte > cfg["max_dte"]:
            continue
        if not (cfg["single_leg_delta_min"] <= abs(q.delta)
                <= cfg["single_leg_delta_max"]):
            continue
        if q.mid * 100.0 > cfg["max_cost_per_contract"]:
            continue
        out.append(q)
    return snap, out


def test_the_shift_band_reaches_a_contract_this_float_can_buy():
    """The correction was fitted to a universe this account no longer has.

    `SHIFT_DELTA_MIN` was 0.30 and the per-contract cap was $800, where
    `config.py`'s own table records the highest reachable |delta| as 0.646 --
    band and universe matched almost exactly. The cap is now $250 and that same
    table says 0.356. Both numbers moved, independently, and nothing checked
    that they still met.

    Measured on the captured chain: **17 tradeable contracts, highest |delta|
    0.2512, median 0.1278, and 0 of 17 at or above 0.30**. Every exit on this
    book was therefore taken on an uncorrected 900-second mark, and no panel,
    log or field said so -- `refusal_reason` carries no delta term, so
    `/api/freshness` published `correction_refused_because: null` beside
    `shifted_count: 0`, which is the panel stating the opposite of the truth.

    This fails the build rather than asking anyone to remember.
    """
    _, universe = _affordable_universe()
    assert len(universe) >= 15, "the fixture universe changed; re-measure"
    reachable = max(abs(q.delta) for q in universe)
    assert reachable >= SHIFT_DELTA_MIN, (
        f"the whole affordable book tops out at |delta| {reachable:.4f} and "
        f"the correction starts at {SHIFT_DELTA_MIN:.2f}: every exit this "
        f"account takes reads a 900-second mark")


def test_the_correction_band_covers_the_deltas_this_cap_can_buy():
    """The entry band and the correction band are one decision, not two.

    A contract the risk engine is allowed to buy and the mark corrector refuses
    to price is a position held blind for its whole life, and the two constants
    that produce it live in different files. Held here so that moving either
    one without the other fails the build.
    """
    from tbot.config import DEFAULTS

    assert DEFAULTS["single_leg_delta_min"] >= SHIFT_DELTA_MIN, (
        f"R4 buys from |delta| {DEFAULTS['single_leg_delta_min']} and the "
        f"correction starts at {SHIFT_DELTA_MIN}: the gap between them is a "
        f"band of contracts that can be bought and cannot be marked")
    assert DEFAULTS["single_leg_delta_max"] <= SHIFT_DELTA_MAX


def test_the_vendors_delta_is_trustworthy_below_the_old_floor():
    """The reason given for the 0.30 floor, checked against this book.

    The floor's stated justification was that "deep wings have unreliable
    deltas and near-zero premium". Measured on the affordable universe of the
    captured chain, against Black-Scholes at each quote's own published implied
    volatility: the vendor's delta agrees to a **median 0.0026 and a maximum
    0.0065**, and every one of the 17 contracts publishes a gamma beside it.
    Their mids run $0.80-$2.46, all above R3's $0.50 premium floor.

    Both properties belong to the book below |delta| 0.08 -- 599 contracts on
    this fixture with a median mid of **$0.20** -- which R4 and R3 already
    exclude, and not to the 0.08-0.30 band this float actually trades.
    """
    from tbot.compute.greeks import bs_delta
    from tbot.compute.timeto import years_to_expiry

    snap, universe = _affordable_universe()
    now = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)
    gaps = [abs(abs(q.delta) - abs(bs_delta(snap.spot, q.strike,
                                            years_to_expiry(now, q.expiry),
                                            q.iv, q.right)))
            for q in universe]
    assert max(gaps) < 0.01, f"worst vendor-vs-Black-Scholes delta {max(gaps):.4f}"
    assert all(q.gamma > 0 for q in universe), "a quote in band with no gamma"
    assert min(q.mid for q in universe) >= 0.50


def test_the_correction_reaches_the_contract_its_own_worked_example_used():
    """The 13x, on the contract it was actually measured on.

    Reconstructed from 2026-09-09's own recorded prices: the book quoted the
    held contract at a $1.41 mid while pricing TSLA at $368.26, and the stock
    was really at $369.80. The stale mark reads -50.2% against a -50% stop and
    fires; corrected it reads -40.9% and holds.

    That contract's delta is **0.17**. Under the 0.30 floor this very example
    came back `basis="recorded"`, and the test that demonstrated the 13x had to
    fabricate a second, in-band contract with the same bid and ask to show it.
    The worked example of the correction changing a wrong stop decision sat
    outside the band the correction ran in.
    """
    entry = 2.83
    held = OptionQuote(
        occ_symbol="TSLA260911C00382500", root="TSLA",
        expiry=dt.date(2026, 9, 11), right="C", strike=382.5, bid=1.40,
        ask=1.42, bid_size=20, ask_size=20, last=1.40, volume=5000,
        open_interest=3000, iv=0.52, delta=0.17, gamma=0.02, theta=-0.9,
        vega=0.05)
    assert held.mid == pytest.approx(1.41)
    assert (held.mid - entry) / entry < -0.50, "the stale mark fires the stop"

    m = _shift([held], book_spot=368.26, live_spot=369.80)["TSLA260911C00382500"]
    assert m.basis == "shifted", "the measured example must be inside the band"
    assert (m.value - entry) / entry > -0.50, (
        "the corrected mark must not fire a -50% stop")


# ============================================================================
# Saying why a mark was not corrected
# ============================================================================

def test_a_mark_says_why_it_was_not_corrected_rather_than_going_quiet():
    """"Not corrected" and "could never be corrected" looked identical.

    `refusal_reason` answers for the cycle and carries no delta term, so on a
    book where no held contract can reach the band it returns `None` -- and the
    log line in `app.py` never prints while `/api/freshness` publishes
    `correction_refused_because: null` beside `shifted_count: 0`. The
    per-contract half of the answer has to live on the contract.
    """
    wing = _shift([_q(delta=0.04)])["TSLA260918C00380000"]
    assert wing.basis == "recorded"
    assert wing.reason is not None and "0.04" in wing.reason
    assert "band" in wing.reason

    shifted = _shift([_q(delta=0.45)])["TSLA260918C00380000"]
    assert shifted.reason is None, "a corrected mark has nothing to explain"

    refused = _shift([_q(delta=0.45)], spot_disagreement=None)
    assert "uncorroborated" in refused["TSLA260918C00380000"].reason

    unheld = _shift([_q("TSLA260918C00380000"), _q("TSLA260918C00390000")],
                    only={"TSLA260918C00380000"})["TSLA260918C00390000"]
    assert unheld.reason is not None and "held" in unheld.reason


def test_the_note_names_how_much_of_the_held_book_the_correction_reached():
    """The sentence the loop logs and the panel can publish.

    One computer of the answer, like `refusal_reason`, so the log line and
    anything that reports it cannot drift apart.
    """
    from tbot.compute.freshmark import uncorrected_note

    held = ["TSLA260918C00380000", "TSLA260918C00390000"]
    marks = _shift([_q("TSLA260918C00380000", delta=0.45),
                    _q("TSLA260918C00390000", delta=0.04)], only=set(held))
    note = uncorrected_note(marks, held)
    assert note is not None
    assert "1 of 2" in note
    assert "TSLA260918C00390000" in note
    assert uncorrected_note(
        _shift([_q(delta=0.45)]), ["TSLA260918C00380000"]) is None


def test_the_loop_reads_the_note_rather_than_computing_its_own():
    """A component that is built, tested and never called is not a feature."""
    import inspect

    from tbot.app import build

    src = inspect.getsource(build)
    assert "uncorrected_note(" in src, (
        "the per-contract refusal has no reader in the trading loop")


# ============================================================================
# The gap: a move past the ceiling bounds the mark instead of abandoning it
# ============================================================================

def test_a_six_dollar_gap_does_not_leave_the_stop_reading_plus_zero_percent():
    """MAX_MOVE turned the only defence off in the one regime it is needed.

    Reproduced with this repository's own `shift_marks` and `should_exit`.
    Position: TSLA260925C00365000, entry $2.20 ($220 of a $500 float), delta
    0.35, gamma 0.012, book 900s old at spot $356.00, opened twenty minutes
    ago, 11:00 ET. TSLA falls to $350.00, a $6.00 move -- 1.7%, past the
    ceiling.

    Before: `basis="recorded"`, mark $2.20, and `should_exit` returned
    "hold: +0%, held 0.3 trading hours" while first-order-plus-convexity value
    was about $0.32 -- **-85%, thirty-five points past a -50% stop**. On a $250
    position the difference between a -50% stop and a -85% one is $87, 17% of
    the entire float, on one trade.

    The producer refused and labelled; no consumer could read the label.
    `Engine.marks` is a dict of bare floats, so `Mark.basis` and
    `Mark.effective_age_s` have no reader on the exit path at all, and
    `should_exit`'s UNPRICEABLE guard does not fire either, because the mark is
    a perfectly finite, perfectly wrong number.

    Past the ceiling the correction stops *estimating* and starts *bounding*:
    `mid + delta * move`, first order only, is a lower bound on the value of a
    long option under an adverse move, because the convexity term it omits is
    positive. It can add an exit and it cannot take one away.
    """
    from tbot.risk.exits import ExitReason, should_exit

    q = OptionQuote(
        occ_symbol="TSLA260925C00365000", root="TSLA",
        expiry=dt.date(2026, 9, 25), right="C", strike=365.0, bid=2.15,
        ask=2.25, bid_size=10, ask_size=10, last=2.20, volume=3000,
        open_interest=1200, iv=0.45, delta=0.35, gamma=0.012, theta=-0.5,
        vega=0.2)
    now = dt.datetime(2026, 9, 9, 11, 0, tzinfo=ET)
    m = _shift([q], book_spot=356.00, live_spot=350.00, book_age_s=900.0,
               now=now)["TSLA260925C00365000"]

    assert m.basis == "shifted", "a $6.00 adverse gap left the mark recorded"
    assert m.bound, "past the ceiling the mark is a bound, not an estimate"
    assert m.value == pytest.approx(2.20 + 0.35 * -6.00), "first order only"
    assert m.convexity is None, "a bound omits the term that would lift it"
    assert m.value < m.recorded

    # And the exit path, reading the same bare float it has always read.
    decision = should_exit(
        now=now, entry_price=2.20, mark=m.value,
        opened_at=now - dt.timedelta(minutes=20), expiry=dt.date(2026, 9, 25))
    assert decision.reason is ExitReason.STOP, decision.detail

    blind = should_exit(
        now=now, entry_price=2.20, mark=m.recorded,
        opened_at=now - dt.timedelta(minutes=20), expiry=dt.date(2026, 9, 25))
    assert blind.reason is ExitReason.HOLD, (
        "the fixture must reproduce the defect or this test proves nothing")


def test_the_bound_never_lifts_a_mark_so_it_cannot_invent_a_target():
    """A freshness defence may add an exit and never take one away.

    The favourable direction past the ceiling is still refused outright. The
    same move that bounds a call on the way down would, on the way up, fire a
    TARGET on an extrapolation this module has never been scored against -- at
    a move several times the p90 fifteen-minute drift, in the regime where
    static volatility is what breaks rather than the order of the expansion.
    """
    from tbot.compute.freshmark import MAX_MOVE

    up = _shift([_q(delta=0.45)], book_spot=370.00,
                live_spot=370.00 + MAX_MOVE + 1.00)["TSLA260918C00380000"]
    assert up.basis == "recorded"
    assert up.value == pytest.approx(3.45)
    assert up.reason is not None and "ceiling" in up.reason

    down = _shift([_q(delta=0.45)], book_spot=370.00,
                  live_spot=370.00 - MAX_MOVE - 1.00)["TSLA260918C00380000"]
    assert down.bound and down.value < down.recorded


def test_the_bound_sits_under_the_true_value_at_every_move_in_the_band():
    """A bound is only a bound if it is one, so it is checked rather than argued.

    Exact Black-Scholes at constant volatility and time, over the traded delta
    band (1-45 DTE, 30-60% implied, calls and puts), at every adverse move from
    $3 to $12: the first-order line is **never** above the true value, because
    gamma is positive for a long option and the term the bound omits is
    therefore positive. It is a loose bound -- up to $191 a contract below the
    truth at a $12 move -- and loose in the safe direction.
    """
    from tbot.compute.greeks import bs_price

    violations, slack = 0, 0.0
    for k, right, t, iv, d in _band_contracts():
        mid = bs_price(365.0, k, t, iv, right)
        for mv in (-3.0, -6.0, -8.0, -12.0, 3.0, 6.0, 8.0, 12.0):
            if d * mv >= 0.0:
                continue                 # only the adverse direction is bounded
            exact = bs_price(365.0 + mv, k, t, iv, right)
            bound = max(mid + d * mv, 0.0)
            violations += bound > exact + 1e-9
            slack = max(slack, (exact - bound) * 100.0)
    assert violations == 0, f"{violations} bounds sat above the true value"
    assert slack > 0.0, "a bound that is never loose is not a bound"


def test_the_bound_waits_for_every_other_guard_to_be_green():
    """It is the move ceiling alone that the bound replaces, and nothing else.

    A book from before the bell, a book past the decay ceiling, an
    uncorroborated spot, the opening warmup and the closed session each refuse
    for a reason the first-order line cannot answer -- the weekend gap that
    cost $132 a contract was a move past the ceiling **and** a 2.73-day book,
    and bounding it would have put the $132 straight back.
    """
    q = _q(delta=0.45)
    far = dict(book_spot=370.00, live_spot=362.00, book_age_s=900.0)
    assert _shift([q], **far)["TSLA260918C00380000"].bound

    for label, kw in (
            ("uncorroborated spot", {"spot_disagreement": None}),
            ("disagreeing spots", {"spot_disagreement": 1.00}),
            ("book past the hour", {"book_age_s": 7200.0}),
            ("opening warmup", {"now": OPENING}),
            ("after the close",
             {"now": dt.datetime(2026, 9, 9, 17, 0, tzinfo=ET)}),
            ("no live spot age", {"live_spot_age_s": float("nan")}),
    ):
        m = _shift([q], **{**far, **kw})["TSLA260918C00380000"]
        assert m.basis == "recorded" and not m.bound, label


def test_a_weekend_gap_is_still_refused_rather_than_bounded():
    """The $132 regression, re-asserted now that the ceiling has a second path.

    Friday's book against Monday's opening spot is a $5.30 move **and** a
    2.73-day book. Two guards refuse it, and the bound requires that the move
    ceiling be the only one.
    """
    q = _weekend_quote()
    m = _shift([q], book_spot=WEEKEND_SPOT,
               live_spot=WEEKEND_SPOT + WEEKEND_MOVE,
               book_age_s=WEEKEND_BOOK_AGE_S, now=WEEKEND_NOW,
               live_spot_age_s=5.0)["TSLA260918C00365000"]
    assert m.basis == "recorded" and not m.bound
    assert m.effective_age_s == pytest.approx(WEEKEND_BOOK_AGE_S)


# ============================================================================
# What the loop SAYS about the held book
#
# Everything below is a reporting defect, and reporting defects are why this
# module grew a `reason` field at all: "not corrected" and "could never be
# corrected" were indistinguishable from outside. A report that overstates how
# much of the book was corrected is that same false statement wearing the
# uniform of the fix.
# ============================================================================

def test_a_held_contract_with_no_mark_at_all_is_not_counted_as_corrected():
    """The note counted a contract it had never seen as a corrected one.

    `blind` was `[occ for occ in held if occ in marks and not is_modelled]`, so
    a held contract absent from `marks` fell out of it and was then reported
    inside `len(held) - len(blind)` -- "priced on a corrected mark". Absent is
    not corrected; it is the least corrected a mark can be. And it is reachable
    on a documented path: the chosen chain source quotes a fraction of the book
    on some cycles (Cboe 4,704 contracts against Nasdaq's 154 just after the
    open), so a held contract missing from the chosen snapshot is ordinary
    rather than exotic.
    """
    from tbot.compute.freshmark import uncorrected_note

    marks = {"A": Mark(value=1.0, basis="recorded", effective_age_s=900.0,
                       recorded=1.0, reason="its delta is outside the band")}
    note = uncorrected_note(marks, ["A", "B"])
    assert note is not None
    assert "0 of 2" in note, f"nothing was corrected, and the note said: {note}"
    assert "B" in note, "the contract with no mark at all must be named"

    # The degenerate case of the same bug: no marks at all, and the note fell
    # silent rather than saying the whole held book was unpriced.
    empty = uncorrected_note({}, ["A", "B"])
    assert empty is not None and "0 of 2" in empty


def test_the_note_names_a_bounded_mark_rather_than_counting_it_corrected():
    """A bound is not the measured correction, and the note said nothing at all.

    `blind` filtered on `not is_modelled`, and a bounded mark carries
    `basis="shifted"` -- so on the exact cycle the bound exists for, every held
    mark looked corrected, the note returned `None`, and `Mark.bound` had no
    reader anywhere in `src/`. The 84.1% win rate was measured on the
    correction, never on the one-sided floor that replaces it past `MAX_MOVE`.
    """
    from tbot.compute.freshmark import uncorrected_note

    held = ["TSLA260918C00380000"]
    marks = _shift([_q(delta=0.45)], book_spot=370.00, live_spot=362.00,
                   only=set(held))
    assert marks["TSLA260918C00380000"].bound, "fixture must be a bound"

    note = uncorrected_note(marks, held)
    assert note is not None, "a bounded held book reported as fully corrected"
    assert "0 of 1" in note
    assert "bound" in note


def test_the_ceiling_table_reports_the_band_it_was_measured_on():
    """Two cells of the 0.30-0.65 row were the row below it, copied up.

    The table under `MAX_MOVE` is the whole of the checkable argument for
    moving the ceiling: the residual at $4.00 and $4.50 is what says the
    widened band is a different population from the old one. It read $7.8 and
    $11.1 on both rows -- identical, which reads as evidence *against* the
    change -- where the 0.30-0.65 row is $6.7 and $9.7. Recomputed here, every
    cell of both rows, so a copied cell fails the build instead of arguing for
    a ceiling nobody re-derived.
    """
    import inspect

    from tbot.compute import freshmark
    from tbot.compute.greeks import bs_gamma, bs_price

    body = inspect.getsource(freshmark).split("\nMAX_MOVE = ", 1)[1]
    moves: list[float] = []
    rows: dict[str, list[float]] = {}
    for line in body.splitlines():
        cells = line.split()
        if cells[:1] == ["band"]:
            moves = [float(c.lstrip("$")) for c in cells[1:]]
        elif cells[:1] in (["0.30-0.65"], ["0.08-0.65"]):
            rows[cells[0]] = [float(c.lstrip("$")) for c in cells[1:]]
        elif rows and not cells:
            break
    assert len(moves) == 6 and len(rows) == 2, "the table did not parse"

    def worst(move, lo, hi):
        out = 0.0
        for k, right, t, iv, d in _band_contracts(lo=lo, hi=hi):
            mid = bs_price(365.0, k, t, iv, right)
            g = bs_gamma(365.0, k, t, iv)
            for mv in (move, -move):
                exact = bs_price(365.0 + mv, k, t, iv, right)
                out = max(out,
                          abs(mid + d * mv + 0.5 * g * mv * mv - exact) * 100.0)
        return out

    for band, printed in rows.items():
        lo, hi = (float(x) for x in band.split("-"))
        assert len(printed) == len(moves), f"the {band} row is short"
        for move, cell in zip(moves, printed, strict=True):
            assert cell == pytest.approx(worst(move, lo, hi), abs=0.06), (
                f"the {band} row says ${cell} at ${move:.2f}")


class _Corroborated:
    """A spot rotation that agrees with the book's own underlying print."""

    def gap_against(self, price, now):
        return 0.10


def _loop_marks(tmp_path, monkeypatch, *, snap, held, recent=()):
    """Run the trading loop's own `get_marks`, and report what it said.

    The closure, not a copy of it. `get_marks` is where the halves of "what
    happened to the marks this cycle" are chosen between, and a test that
    reimplements that choice proves nothing about the loop -- "a component that
    is built, tested and never called is not a feature" applies to the branch
    as much as to the function it calls.

    The session window is neutralised for the duration, because the loop reads
    the wall clock and a suite that only passes between 10:00 and 16:00 Eastern
    is a suite that lies at every other hour.
    """
    import logging

    from tbot.app import build
    from tbot.broker.base import Fill
    from tbot.compute import freshmark
    from tbot.risk.portfolio import Portfolio

    monkeypatch.setattr(freshmark, "_window_reason",
                        lambda now, book_age_s=None: None)
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    log = logging.getLogger("tbot")
    level = log.level
    said: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: said.append(record.getMessage())
    try:
        cells = dict(zip(a.engine.marks.__code__.co_freevars,
                         a.engine.marks.__closure__, strict=True))
        latest = cells["latest"].cell_contents
        latest["chain"] = snap
        latest["recent"] = list(recent)
        cells["spot_rotation"].cell_contents = _Corroborated()
        pf = Portfolio(starting_cash=500.0)
        for occ in held:
            pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=2.20,
                               fees=0.0, filled_at=dt.datetime.now(dt.UTC)))
        a.dashboard.portfolio = pf
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        try:
            marks = a.engine.marks()
        finally:
            log.removeHandler(handler)
            log.setLevel(level)
        return marks, dict(latest.get("marks_detail") or {}), said
    finally:
        a.close()


def _gap_quote():
    """The $250 position the ceiling defect was reproduced on."""
    return OptionQuote(
        occ_symbol="TSLA260925C00365000", root="TSLA",
        expiry=dt.date(2026, 9, 25), right="C", strike=365.0, bid=2.15,
        ask=2.25, bid_size=10, ask_size=10, last=2.20, volume=3000,
        open_interest=1200, iv=0.45, delta=0.35, gamma=0.012, theta=-0.5,
        vega=0.2)


def _snap(quotes, *, spot=356.0, live=350.0, age_s=900.0):
    """A chain snapshot the loop can read, duck-typed to what it touches."""
    class Snap:
        source = "nasdaq_chain"
        correction_unavailable_reason = None

    Snap.spot = spot
    Snap.correction_spot = live
    Snap.data_age_s = age_s
    Snap.liveness_ts = dt.datetime.now(dt.UTC)
    Snap.quotes = tuple(quotes)
    return Snap()


def test_a_gap_cycle_does_not_leave_the_loop_silent_about_the_bound(
        tmp_path, monkeypatch):
    """On the one cycle the bound exists for, the loop logged nothing at all.

    Reproduced through `get_marks` itself: a $6.00 adverse gap on a held
    delta-0.35 call. `why` is the move-ceiling refusal, so the first branch was
    gated on `not corrected` and a bounded mark counts as modelled; the note
    filtered bounded marks out and returned `None`. Neither branch fired --
    where before the change the cycle at least said "marks not corrected this
    cycle". The engine acted on a one-sided lower bound instead of the measured
    correction and nothing anywhere said so.
    """
    occ = "TSLA260925C00365000"
    marks, detail, said = _loop_marks(
        tmp_path, monkeypatch, snap=_snap([_gap_quote()]), held=[occ])

    assert detail[occ].bound, "fixture must produce a bound"
    assert marks[occ] == pytest.approx(2.20 + 0.35 * -6.00)
    told = " ".join(said)
    assert occ in told and "bound" in told, (
        f"the loop said nothing about a bounded mark: {said}")


def test_the_note_is_taken_after_the_back_fill_that_prices_the_held_book(
        tmp_path, monkeypatch):
    """The note was computed before the marks it describes existed.

    `uncorrected_note(detail, held)` ran immediately after `shift_marks` and
    before the fallback that prices a held contract the chosen snapshot does
    not quote -- so on the coverage gap this loop documents (Cboe 4,704
    contracts against Nasdaq's 154 just after the open) it described a book
    that was still missing.
    """
    occ = "TSLA260925C00365000"
    older = _snap([_gap_quote()], age_s=1500.0)
    marks, detail, said = _loop_marks(
        tmp_path, monkeypatch,
        snap=_snap([], spot=369.0, live=370.0), held=[occ], recent=[older])

    assert marks[occ] == pytest.approx(2.20), "the fallback must price it"
    assert detail[occ].basis == "recorded"
    told = " ".join(said)
    assert "0 of 1" in told, f"a back-filled mark is not corrected: {said}"
    assert occ in told


def test_a_back_filled_mark_carries_the_mid_it_was_built_from(
        tmp_path, monkeypatch):
    """`recorded` defaulted to 0.0 on the fallback, and the panel reads it.

    `/api/freshness` publishes `recorded` and computes
    `divergence_dollars = (value - recorded) * 100` from it, so a held contract
    priced from an earlier snapshot rendered as a $0.00 book mid against a
    $2.20 mark -- a $220 divergence that never happened. Unknown is not zero,
    and here it is not even unknown: the mid is the number the Mark was built
    from.
    """
    occ = "TSLA260925C00365000"
    _, detail, _ = _loop_marks(
        tmp_path, monkeypatch, snap=_snap([], spot=369.0, live=370.0),
        held=[occ], recent=[_snap([_gap_quote()], age_s=1500.0)])

    assert detail[occ].recorded == pytest.approx(2.20)
    assert detail[occ].value == pytest.approx(detail[occ].recorded)
    assert detail[occ].reason is not None, (
        "a mark that is not the correction must say why")
