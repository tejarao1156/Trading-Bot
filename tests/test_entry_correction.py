"""Entry candidates are priced against a corrected book, and scored without one.

``shift_marks`` was called with ``only=set(held)``. The freshness correction
therefore reached the book the bot already owned and never the book it was about
to buy: every candidate was ranked, capped and limited against a mid struck
fifteen minutes ago. On 2026-09-09 that bought a contract for $2.83 that was
worth $3.085 -- $25.50 a contract in the bot's favour, which is luck and would
have reversed just as easily.

Measured on the live Nasdaq chain on 2026-09-10, book $365.3975 against a live
$366.05, 185 candidates under the $800 cap:

    ranking                largest change in confidence   0.000000
    tradeable set          removed 2, would admit 4       ~1% either way
    entry limit, in band   median $25.08  p90 $34.18  max $40.76
    round-trip friction    median $10.00 on the same contracts

So the score is left alone -- deliberately, and held there by test -- and the
correction goes where the error is, on the price. Every guard freshmark measured
still decides whether it fires, and both new uses take the **worse** of the two
views, which is the same direction ``SimulatedBroker._fill_price`` takes.

Each test below is named after the mistake it stops coming back.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.compute.decision import rank_contracts, score_contract
from tbot.compute.freshmark import Mark
from tbot.compute.marketview import EntryLimit, build_view, entry_limit
from tbot.compute.repricer import RepricedQuote
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot

# 2026-09-03 was a Thursday; 11:00 Eastern is past the thirty-minute warmup and
# well before the close, so the session guards permit a correction. Read from
# the exchange calendar's own session by `_window_reason`, never asserted here.
MIDDAY = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)   # 11:00 ET

LIVE_LAST = 373.455
"""The live underlying, $0.65 above the captured book's $372.805.

Not a round number chosen for convenience: $0.65 is the **median** absolute
fifteen-minute move measured over 724 regular-session pairs from 2026-09-07,
and it is what the live Nasdaq chain actually showed at 2026-09-10 18:24 UTC.
A test written on a $3.00 move would be a test about a day that happens about
once a session.
"""


def _live(snapshot, *, last: float, realtime: bool | None = True):
    """The same book, from a source that also publishes a live underlying.

    Cboe's own underlying is measured to be exactly as delayed as its book, so
    the captured fixture cannot support a correction at all -- which is itself
    one of the tests below. This replaces the underlying print, and nothing
    else, to stand in for Nasdaq, the one in-tree source whose print was
    measured real-time (median $0.012 against an independent feed).
    """
    return dataclasses.replace(
        snapshot, underlying_last=last, underlying_realtime=realtime,
        underlying_last_ts=MIDDAY - dt.timedelta(seconds=5))


def _view(snapshot, **kw):
    kw.setdefault("correction_now", MIDDAY)
    return build_view(snapshot, [], max_dte=45, **kw)


@pytest.fixture
def config():
    return load_config({})


@pytest.fixture
def cap(config):
    """$800: the cap the measurement in this module's docstring was taken under.

    It used to be derived from `config`, and that is the wrong source for a
    regression against a particular book. When the account became $1,000 the
    derived cap fell to $250, the affordable set on the captured fixture no
    longer contained a single contract the freshness correction had touched,
    and two tests failed with "no candidate was corrected, so the comparison
    proves nothing" -- which was true, and had nothing to do with the defect
    they are named for.

    The tests that are about the cap *as a rule* -- that a correction may not
    relax it, and must bite when a price moves past it -- pass their own
    figures and do not read this.
    """
    del config
    return 800.0


def _repriced(*, bid=3.40, ask=3.60, theo=3.50, buffer=1.00):
    return RepricedQuote(
        occ_symbol="TSLA260918C00380000", theo=theo, delta=0.45, gamma=0.01,
        iv_used=0.45, spot_used=372.805, stale_bid=bid, stale_ask=ask,
        staleness_s=900.0, buffer=buffer)


def _mark(value, *, recorded, basis="shifted"):
    return Mark(value=value, basis=basis, effective_age_s=5.0,
                shift=round(value - recorded, 4), recorded=recorded)


# ------------------------------------------------- the candidates are corrected
def test_candidates_were_ranked_on_a_book_only_the_held_names_had_corrected(
        snapshot):
    """`shift_marks(only=set(held))` never reached a candidate.

    The exit path got a corrected mark and the entry path got a fifteen-minute
    old one, on the same cycle, from the same snapshot. This asserts the view
    corrects the *whole* book, because a candidate is not held by definition.
    """
    view = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=0.01)
    shifted = [m for m in view.marks.values() if m.is_modelled]
    assert view.correction_refused_because is None
    assert shifted, "no candidate was corrected at all"
    # Nothing held: every one of these is a candidate, not a position.
    assert all(m.recorded > 0 for m in shifted)
    assert all(m.basis == "shifted" for m in shifted)


def test_an_uncorroborated_live_spot_must_not_correct_a_single_candidate(
        snapshot):
    """A modelled mark on an unchecked spot is worse than a stale recorded one.

    Measured: at $0.50 of injected spot error the correction still beats the
    stale mid, at $1.00 it is worse than doing nothing, at $2.00 four times
    worse. Break-even is ~$0.75, so an uncorroborated spot -- no second
    real-time source agreeing -- is refused rather than assumed good.
    """
    view = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=None)
    assert all(not m.is_modelled for m in view.marks.values())
    assert "uncorroborated" in (view.correction_refused_because or "")


def test_a_spot_disagreement_past_the_measured_break_even_refuses(snapshot):
    """$0.75 is the measured break-even, and it binds on the candidate path too."""
    view = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=2.00)
    assert all(not m.is_modelled for m in view.marks.values())
    assert "$2.00" in (view.correction_refused_because or "")


def test_a_source_as_delayed_as_its_own_book_must_not_correct_a_candidate(
        snapshot):
    """Cboe's underlying shares its book's cutoff, so there is nothing to correct to.

    The captured fixture is Cboe's own, and `correction_spot` is None on it.
    Safety by coincidence -- `spot` and `underlying_last` happening to be the
    same number, so the move came out zero -- is not safety, and the candidate
    path must refuse structurally for the same reason the exit path does.
    """
    assert snapshot.correction_spot is None
    view = _view(snapshot, spot_disagreement=0.01)
    assert all(not m.is_modelled for m in view.marks.values())
    assert "as delayed as its own" in (view.correction_refused_because or "")


def test_a_view_built_without_correction_inputs_behaves_exactly_as_before(
        snapshot, config, cap):
    """The default is the old behaviour, to the contract.

    Every existing caller -- the Strategy Lab, the dashboard, every test in this
    suite -- passes no correction inputs. They must get the recorded book and
    the identical candidate set they got before this feature existed.
    """
    from tbot.risk.rules import passes_liquidity

    view = build_view(snapshot, [], max_dte=45)
    assert view.marks and all(not m.is_modelled for m in view.marks.values())
    # The cap decides on the recorded cost, unshifted, exactly as `row.cost > cap`
    # did before `entry_cost` existed.
    assert all(view.entry_cost(r) == r.cost for r in view.rows)
    rows = view.affordable(config=config, max_cost=cap, dte_max=45)
    expected = [r.occ_symbol for r in view.rows
                if 0 <= r.dte <= 45 and r.cost <= cap
                and (q := view.quotes.get(r.occ_symbol)) is not None
                and passes_liquidity(q, config)]
    assert [r.occ_symbol for r in rows] == expected
    assert rows, "the fixture must produce candidates for this to mean anything"


def test_an_unquoted_contract_has_no_mark_rather_than_a_zero_one(snapshot):
    """Unknown is not zero, and it is not a recorded price either."""
    view = _view(snapshot)
    assert view.mark("TSLA991231C00001000") is None


# ------------------------------------------------------------ the cost gate
def test_a_correction_that_makes_a_contract_look_cheap_must_not_relax_the_cap(
        snapshot, config):
    """The cap binds on the worse of the two views, never the better.

    Measured on the live chain: the correction would re-admit 4 contracts the
    recorded $800 cap excluded. It must not. The fill is priced against the
    worse of the same two views by `SimulatedBroker`, and on a venue it is
    priced by the venue, so a cap relaxed on a modelled price is a cap relaxed
    on a price nothing has to honour.
    """
    view = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=0.01)
    dear = [r for r in view.rows
            if (m := view.marks.get(r.occ_symbol)) is not None and m.is_modelled
            and m.value * 100.0 < r.cost]
    assert dear, "no contract was corrected downwards on this book"
    for row in dear:
        assert view.entry_cost(row) == row.cost


def test_a_correction_that_makes_a_contract_dearer_must_remove_it_from_the_cap(
        snapshot, config):
    """The other half: the cap has to bite on a price that has moved past it.

    Measured on the live chain, 2 of 185 candidates had passed the $800 cap by
    the time the bot could act on them, and both were still being ranked.
    """
    view = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=0.01)
    risen = [r for r in view.rows
             if (m := view.marks.get(r.occ_symbol)) is not None and m.is_modelled
             and m.value * 100.0 > r.cost]
    assert risen, "no contract was corrected upwards on this book"
    row = max(risen, key=lambda r: view.marks[r.occ_symbol].shift)
    # A cap between the two views must exclude it on the corrected one.
    between = (row.cost + view.marks[row.occ_symbol].value * 100.0) / 2.0
    kept = view.affordable(config=config, max_cost=between, dte_max=45)
    assert row.occ_symbol not in {r.occ_symbol for r in kept}


def test_correcting_the_mid_must_not_loosen_the_friction_gate(snapshot):
    """R6 rejects a trade whose friction exceeds a tenth of its target, and the
    target is derived from the same friction -- so a correction that changed
    the friction would move both sides of the gate at once.

    It cannot. The correction moves the *level* of the book; the width is a
    recorded fact about it and is untouched. Measured across every in-band
    candidate on the live chain, the largest change in round-trip friction was
    $0.0000000000. Asserted here on the arithmetic rather than on the comment.
    """
    view = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=0.01)
    checked = 0
    for row in view.rows:
        mark = view.marks.get(row.occ_symbol)
        if mark is None or not mark.is_modelled or row.friction is None:
            continue
        quote = view.quotes[row.occ_symbol]
        moved = dataclasses.replace(quote, bid=quote.bid + mark.shift,
                                    ask=quote.ask + mark.shift)
        assert moved.round_trip_friction() == pytest.approx(row.friction, abs=1e-9)
        checked += 1
    assert checked, "nothing was corrected, so nothing was checked"


# --------------------------------------------------------- the entry limit
def test_a_stale_entry_limit_rested_a_quarter_short_of_the_market():
    """The limit derived from a fifteen-minute-old ask, and the market had moved.

    Measured on the live chain, 19 of 185 candidates carried a limit *below* the
    true live ask by a median of $25.29 -- 253% of the $10.00 median round-trip
    friction on the same contracts. On a venue that order never fills; in the
    simulator it filled at the stale ask, which books an entry the market would
    not have given.
    """
    rp = _repriced(bid=3.40, ask=3.60)
    limit = entry_limit(rp, _mark(3.80, recorded=3.50))
    assert limit is not None
    assert limit.basis == "shifted"
    # the corrected ask: corrected mid 3.80 plus the same $0.10 half-spread
    assert limit.price == pytest.approx(3.90)
    assert limit.recorded == pytest.approx(3.60)
    assert limit.shift == pytest.approx(0.30)


def test_a_correction_must_never_lower_a_buy_limit_below_what_the_fill_costs():
    """Worse of the two views, exactly as `SimulatedBroker._fill_price` takes it.

    A correction saying the contract has become cheaper cannot lower the limit:
    the simulator would still charge the recorded ask, so a lowered limit only
    makes the order rest for a price nothing will fill at -- "orders rested
    forever while the strategy believed it was in the market". Measured: 166 of
    185 limits untouched for this reason.
    """
    rp = _repriced(bid=3.40, ask=3.60)
    limit = entry_limit(rp, _mark(3.20, recorded=3.50))
    assert limit is not None
    assert limit.basis == "recorded"
    assert limit.price == pytest.approx(3.60)
    assert limit.shift == 0.0


def test_a_raised_entry_limit_must_still_obey_the_per_contract_cap():
    """Cost gates everything, and it has to gate the price actually offered.

    The cap was checked against the recorded ask while the order went out at a
    raised limit, which is the cap loosened by a model. Measured on the live
    chain: the 2 contracts whose raised limit breached the $800 cap are exactly
    the 2 the worse-of cost rule drops from the candidate set, so the two guards
    agree rather than overlapping by luck.
    """
    rp = _repriced(bid=7.60, ask=7.90, theo=7.75, buffer=1.00)
    assert entry_limit(rp, _mark(8.20, recorded=7.75), max_cost=800.0) is None
    # and the same contract is allowed when the cap has room for the real price
    ok = entry_limit(rp, _mark(8.20, recorded=7.75), max_cost=900.0)
    assert ok is not None and ok.price * 100.0 <= 900.0


def test_the_repricers_own_refusals_must_survive_the_correction():
    """"The market is asking above fair value" still means do not trade.

    `marketable_limit` is asked first and its `None` is returned unchanged. A
    correction that reissued a limit the repricer had refused would be a model
    overruling a price gate, which is the direction nothing here moves.
    """
    # buffer wider than the premium: unpriceable, refused before any correction
    assert entry_limit(_repriced(theo=0.50, buffer=2.00),
                       _mark(4.00, recorded=3.50)) is None
    # the ask sits above the band's top: the market wants more than it is worth
    assert entry_limit(_repriced(bid=3.40, ask=9.00, theo=3.50, buffer=0.50),
                       _mark(4.00, recorded=3.50)) is None


def test_a_limit_from_a_modelled_price_must_be_recorded_as_modelled():
    """Provenance travels with the number, into the order and the ledger.

    A bare float cannot say whether the limit came from a price the market
    printed or from arithmetic, and this one is written into an `OrderIntent`
    and from there into the record the learning loop reads.
    """
    modelled = entry_limit(_repriced(), _mark(3.80, recorded=3.50))
    plain = entry_limit(_repriced(), None)
    assert isinstance(modelled, EntryLimit) and modelled.is_modelled
    assert plain is not None and not plain.is_modelled
    # the recorded limit is carried whatever the basis, so a consumer can pick
    assert modelled.recorded == pytest.approx(plain.price)


def test_a_recorded_mark_leaves_the_limit_exactly_where_it_was():
    """The guards refuse far more often than they fire -- 80.2% of cycles clear
    the $0.25 minimum move, so about one in five does not, and every cycle on a
    Cboe-won snapshot refuses outright. Those must be byte-identical to today.
    """
    rp = _repriced()
    recorded = Mark(value=3.50, basis="recorded", effective_age_s=900.0,
                    recorded=3.50)
    assert entry_limit(rp, recorded).price == rp.marketable_limit("buy")
    assert entry_limit(rp, None).price == rp.marketable_limit("buy")


def test_a_raised_buy_limit_rounds_up_so_that_it_still_reaches_the_market():
    """Rounding a buy limit to the nearest tick left it a cent short.

    The repository has paid for this once already. A corrected limit is a limit,
    and it rounds the same way.
    """
    rp = _repriced(bid=1.00, ask=1.10, theo=1.05, buffer=0.60)
    limit = entry_limit(rp, _mark(1.183, recorded=1.05))
    assert limit is not None
    assert limit.price == pytest.approx(1.24)   # 1.233 rounded up to the cent


# ------------------------------------------------------------- the ranker
def test_the_freshness_correction_must_not_move_a_single_score(snapshot, config,
                                                               cap):
    """Measured, and then held: the largest change in confidence was 0.000000.

    This is the test that makes the measurement a guarantee rather than an
    observation. `score_contract` reads volume, open interest, tenor, side, the
    evidence paths and the data score -- never a premium, a mid or a cost -- so
    the correction is arithmetically invisible to it. The day someone adds a
    premium term to the product, the correction silently becomes a scoring
    input and the score stops being independent of a modelled number. This
    fails on that day.
    """
    from tbot.compute.confidence import explain

    view = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=0.01)
    reading = explain(0.80, direction="up", timing="unscheduled", components={},
                      sources=["fixture"], data=view.accuracy, carried_by="news")
    rows = view.affordable(config=config, max_cost=cap, dte_max=45)
    assert rows, "no candidates to compare"

    # `show_threshold=0.0` so the comparison covers every candidate, including
    # the in-band ones the default 0.35 would drop -- those are precisely the
    # ones a correction touches.
    plain = rank_contracts(rows, reading, data=view.accuracy, gamma=view.gamma,
                           show_threshold=0.0)
    with_marks = rank_contracts(rows, reading, data=view.accuracy,
                                gamma=view.gamma, marks=view.marks,
                                show_threshold=0.0)
    assert any(view.marks[s.row.occ_symbol].is_modelled for s in with_marks), \
        "no candidate was corrected, so the comparison proves nothing"
    assert [s.row.occ_symbol for s in plain] == \
           [s.row.occ_symbol for s in with_marks]
    for a, b in zip(plain, with_marks, strict=True):
        assert a.confidence == b.confidence
        assert (a.news_factor, a.flow_factor, a.precedent_factor,
                a.regime_factor, a.gamma_factor, a.data_factor) == \
               (b.news_factor, b.flow_factor, b.precedent_factor,
                b.regime_factor, b.gamma_factor, b.data_factor)
        assert (a.action, a.quantity) == (b.action, b.quantity)


def test_a_signal_must_say_which_view_of_the_book_it_was_priced_against(
        snapshot, config, cap):
    """The dashboard's signals panel and the decision record are where "why did
    it buy that" is answered, and neither could say whether the price behind a
    candidate was one the market printed.
    """
    from tbot.compute.confidence import explain

    view = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=0.01)
    reading = explain(0.80, direction="up", timing="unscheduled", components={},
                      sources=["fixture"], data=view.accuracy, carried_by="news")
    rows = view.affordable(config=config, max_cost=cap, dte_max=45)
    # `show_threshold=0.0`: the point here is provenance on every scored
    # candidate, and the default 0.35 drops the ones that will not be shown --
    # which on this fixture is where the in-band contracts live.
    signals = rank_contracts(rows, reading, data=view.accuracy, gamma=view.gamma,
                             marks=view.marks, show_threshold=0.0)
    by_occ = {s.row.occ_symbol: s for s in signals}
    for occ, sig in by_occ.items():
        assert sig.mark_basis == view.marks[occ].basis
        assert sig.mark_shift == pytest.approx(view.marks[occ].shift)
    shifted = [s for s in signals if s.mark_basis == "shifted"]
    assert shifted, "nothing in the candidate set was corrected"
    assert any("modelled, not recorded" in r for r in shifted[0].reasons)


def test_a_signal_scored_without_marks_still_says_recorded(snapshot):
    """Absent provenance must not read as an assertion of freshness.

    The default is the honest one: a caller that supplies no marks gets
    `"recorded"`, which is what the book gave it.
    """
    from tbot.compute.confidence import explain

    view = build_view(snapshot, [], max_dte=45)
    reading = explain(0.80, direction="up", timing="unscheduled", components={},
                      sources=["fixture"], data=view.accuracy, carried_by="news")
    sig = score_contract(view.rows[0], reading, data=view.accuracy)
    assert sig.mark_basis == "recorded"
    assert sig.mark_shift == 0.0


# ---------------------------------------------- the fair-value ceiling holds
def test_a_corrected_limit_must_not_be_offered_above_the_repricers_fair_value():
    """`entry_limit` raised a limit past the gate `marketable_limit` had applied.

    `marketable_limit` refuses a buy above `theo + buffer` and re-checks after
    rounding, in its own words "rounding up must not push a buy above fair
    value". `entry_limit` took that number, made it **larger**, rounded it up
    again and returned it -- with no re-check, in the only direction this
    feature ever moves a price.

    It is not covered by the buffer. The buffer is
    `max(half_spread, floor) + |delta| * sigma_move + model_error`, whose middle
    term is one standard deviation of underlying move over the age of the book:
    a correction inside one sigma lands inside the band the buffer already
    allowed for. Past it, the only thing carrying the limit is a first-order
    delta shift against a `theo` struck at the book's own spot on a
    fifteen-minute-old surface.

    Measured on the 2026-09-03 capture at 900s staleness, through the real
    proposer pricing block: at the p25, median, p75 and p90 fifteen-minute moves
    ($0.33/$0.65/$1.23/$2.11) this refuses **nothing**; at a $5.00 gap it
    refuses 5 limits that would each have been offered $57-$92 a contract above
    fair value, and at the day's $12.32 maximum, one at $312 -- 1.2x to 6.8x an
    entire $15-46 round trip, on exactly the gap-open and halt-reopen days when
    the stale surface behind `theo` is least trustworthy.
    """
    # A tight band: theo $3.50 +/- $0.10, so the recorded ask $3.60 is the
    # ceiling itself and any correction upward breaches it.
    rp = _repriced(bid=3.40, ask=3.60, theo=3.50, buffer=0.10)
    assert rp.marketable_limit("buy") == pytest.approx(3.60)
    assert rp.band[1] == pytest.approx(3.60)
    assert entry_limit(rp, _mark(3.80, recorded=3.50)) is None


def test_the_fair_value_ceiling_must_not_swallow_an_ordinary_correction():
    """The other half, and the reason the guard is a re-check and not a veto.

    A move the repricer's own staleness term already carries has to go through,
    or the feature would be switched off on the 80.2% of cycles it exists for.
    Same contract, same $0.30 correction, a buffer sized for a 900-second-old
    book instead of a $0.10 one: the limit is issued, raised and marked
    modelled.
    """
    rp = _repriced(bid=3.40, ask=3.60, theo=3.50, buffer=0.55)
    limit = entry_limit(rp, _mark(3.80, recorded=3.50))
    assert limit is not None
    assert limit.basis == "shifted"
    assert limit.price == pytest.approx(3.90)
    assert limit.price <= rp.band[1]


def test_the_ceiling_must_bind_on_the_rounded_price_not_the_raw_one():
    """Rounding up is what pushed the last one over, so the check runs after it.

    `marketable_limit` learned this on its own numbers -- a buy that fits under
    the ceiling before rounding and not after -- and a limit this function
    raises rounds up too.
    """
    # Band top $2.115, on the penny tick. The corrected ask lands *on* the
    # ceiling at $2.115 and only the round up to $2.12 breaches it -- so a
    # check placed before the rounding would let this one through.
    rp = _repriced(bid=2.00, ask=2.10, theo=2.08, buffer=0.035)
    assert rp.band[1] == pytest.approx(2.115)
    assert rp.marketable_limit("buy") == pytest.approx(2.10)
    corrected = _mark(2.065, recorded=2.05)
    assert corrected.value + (rp.stale_ask - rp.stale_bid) / 2.0 <= rp.band[1]
    assert entry_limit(rp, corrected) is None, \
        "the rounded-up limit cleared the ceiling unchecked"


# -------------------------------------- the correction reads the right fields
def test_a_source_that_withholds_a_live_price_must_refuse_even_though_it_prints_one(
        snapshot):
    """Structural refusal, not refusal by coincidence.

    `correction_spot` exists because "the only thing keeping Cboe's
    900-second-old price out of `live_spot` was that on this one source `spot`
    and `underlying_last` happen to be assigned from the same expression".
    `test_a_source_as_delayed_as_its_own_book_must_not_correct_a_candidate`
    asserts the *outcome* on that fixture and passes either way, because there
    the two numbers are equal and the move comes out at zero.

    So this one breaks the coincidence: a source that declines to publish a
    correction spot while still printing an underlying $5.00 away from its book,
    with a liveness clock five seconds old and every other guard satisfied.
    Reading `underlying_last` here models **653** of this book's marks against a
    price as old as the marks themselves. Reading `correction_spot` models none.
    """
    class _WithheldLiveSpot(ChainSnapshot):
        """Declines a correction spot, and keeps a fresh liveness clock.

        Two properties that today happen to be driven by the same flag. This
        subclass separates them, which is the whole point: the refusal must not
        depend on `liveness_ts` also returning None.
        """

        @property
        def correction_spot(self) -> float | None:
            return None

        @property
        def liveness_ts(self) -> dt.datetime | None:
            return self.underlying_last_ts

    fields = {f.name: getattr(snapshot, f.name)
              for f in dataclasses.fields(snapshot)}
    withheld = dataclasses.replace(
        _WithheldLiveSpot(**fields),
        underlying_last=snapshot.spot + 5.00,
        underlying_last_ts=MIDDAY - dt.timedelta(seconds=5))
    assert withheld.correction_spot is None
    assert abs(withheld.underlying_last - withheld.spot) > 0.25
    assert withheld.liveness_ts is not None

    view = _view(withheld, spot_disagreement=0.01)
    assert not any(m.is_modelled for m in view.marks.values())


def test_a_refusal_that_is_reported_must_also_be_a_refusal_that_happened(
        snapshot):
    """The sentence and the marks are one decision, so they cannot disagree.

    `correction_refused_because` reads the snapshot's own unavailability reason
    first and freshmark's second, while the marks are computed inside
    `shift_marks`. Two computations of one decision is how a dashboard ends up
    printing "the correction is off" over a book that was corrected -- which is
    exactly what a wrong `live_spot` produces: the refusal sentence stays
    truthful and 653 marks are modelled behind it.
    """
    for kwargs in ({"spot_disagreement": 0.01},
                   {"spot_disagreement": None},
                   {"spot_disagreement": 2.00}):
        view = _view(_live(snapshot, last=LIVE_LAST), **kwargs)
        if view.correction_refused_because is not None:
            assert not any(m.is_modelled for m in view.marks.values()), \
                f"marks were modelled while reporting: {view.correction_refused_because}"
    # ...and the fixture's own source, which refuses on the snapshot's field
    view = _view(snapshot, spot_disagreement=0.01)
    assert view.correction_refused_because is not None
    assert not any(m.is_modelled for m in view.marks.values())


def test_a_book_past_the_decay_ceiling_was_refused_in_the_marks_and_not_in_the_sentence(
        snapshot):
    """The other direction of the same drift, and the one nothing tested.

    The test above proves a *reported* refusal is a real one. This proves a real
    refusal is a reported one. `shift_marks` takes `book_age_s` as a required
    argument and always passes it to `refusal_reason`; `build_view` called the
    same function without it, so for a book past `MAX_BOOK_AGE_S` the marks were
    correctly left recorded while `correction_refused_because` said nothing at
    all -- a feature silently off, which is the defect rather than the silence
    around it.

    Measured with the captured book aged to 8,100 seconds, past the 3,600-second
    ceiling where the decay a sliding correction omits passes $15 a contract.
    """
    live = _live(snapshot, last=LIVE_LAST)
    fresh = _view(live, spot_disagreement=0.01)
    assert fresh.correction_refused_because is None
    assert any(m.is_modelled for m in fresh.marks.values()), \
        "the control must actually correct, or the comparison proves nothing"

    aged = dataclasses.replace(
        live, ingest_ts=live.snapshot_ts + dt.timedelta(hours=2, minutes=15))
    assert aged.data_age_s > 3600.0
    view = _view(aged, spot_disagreement=0.01)
    assert not any(m.is_modelled for m in view.marks.values())
    assert view.correction_refused_because is not None, \
        "the marks refused for the book's age and the sentence stayed silent"
    assert "minutes old" in view.correction_refused_because


def test_the_gamma_map_was_struck_at_the_book_spot_while_the_marks_used_the_live_one(
        snapshot):
    """One view, two spots, and nothing said which number the map belonged to.

    `read_gamma_regime` was called with no spot, so every gamma was struck at
    the snapshot's own delayed underlying while the marks beside it in the same
    `MarketView` had been slid to the live print. Two prices in one reading is
    the never-mix-sources rule broken inside a single object.

    The guard is the same one, not a second one: whatever lets freshmark shift a
    mark is what lets the map be struck live, so the two cannot diverge. When it
    refuses -- here, an uncorroborated spot with no second source agreeing -- the
    map falls back to the book's own spot rather than to a number nobody
    checked.
    """
    live = _live(snapshot, last=LIVE_LAST)
    assert live.correction_spot == pytest.approx(LIVE_LAST)
    assert live.spot != pytest.approx(LIVE_LAST)

    corroborated = _view(live, spot_disagreement=0.01)
    assert corroborated.gamma.spot == pytest.approx(LIVE_LAST), \
        "the marks moved to the live print and the gamma map did not"

    # No second source agreed, so freshmark refuses -- and so does the map.
    alone = _view(live)
    assert alone.correction_refused_because is not None
    assert alone.gamma.spot == pytest.approx(live.spot), \
        "an uncorroborated spot must not strike the gamma map either"

    # And a source whose own underlying is as delayed as its book contributes
    # no live price at all, so there is nothing to strike at but the book's.
    assert _view(snapshot, spot_disagreement=0.01).gamma.spot == pytest.approx(
        snapshot.spot)


def test_the_session_guards_must_read_the_replayed_instant_not_the_wall_clock(
        snapshot):
    """Replay is pure, and the warmup and close guards are questions about a date.

    `correction_now` defaults to the instant the view is being built for, never
    to `now()`. A backtest, the Strategy Lab and any replay hand this module a
    past instant; a wall-clock default would ask "is the market open *now*" of
    a snapshot from three weeks ago, and answer it with today's session.

    Written as a comparison of two replayed instants rather than as an assertion
    about one, so that it does not depend on when the suite is run: a wall-clock
    default returns the same answer to both, whatever hour it is.
    """
    live = _live(snapshot, last=LIVE_LAST)
    thursday = build_view(live, [], max_dte=45, now=MIDDAY,
                          spot_disagreement=0.01)          # 2026-09-03, 11:00 ET
    saturday = build_view(live, [], max_dte=45,
                          now=MIDDAY + dt.timedelta(days=2),
                          spot_disagreement=0.01)          # no session at all
    assert thursday.correction_refused_because is None
    assert any(m.is_modelled for m in thursday.marks.values())
    assert "no session to correct into" in (saturday.correction_refused_because or "")
    assert not any(m.is_modelled for m in saturday.marks.values())


def test_a_mark_must_exist_for_every_quote_so_none_can_only_mean_unquoted(
        snapshot):
    """`mark()` returns whatever `marks` holds, with no fallback behind it.

    It had one -- a recorded `Mark` rebuilt from `quotes` -- and nothing could
    reach it, because `build_view` corrects the whole book and `shift_marks`
    returns a `Mark` for every quote that has a mid. This is the invariant that
    made the fallback dead, so it is asserted rather than assumed: a second,
    untested way to produce a mark is a second answer to what a contract is
    worth.
    """
    priced = {q.occ_symbol for q in snapshot.quotes if q.mid is not None}
    assert priced, "the fixture must quote something"
    corrected = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=0.01)
    refused = build_view(snapshot, [], max_dte=45)
    for view in (corrected, refused):
        assert priced <= set(view.marks)
        assert all(view.mark(occ) is not None for occ in priced)
        assert view.mark("TSLA991231C00001000") is None


def test_the_funnel_must_say_when_a_modelled_price_removed_a_candidate(
        snapshot, config):
    """"Why is it not trading" has to name the true constraint, and now a model
    can be the constraint.

    A contract the book prints at $780 against an $800 cap, corrected to $820,
    is removed by `entry_cost` and counted nowhere: the panel then says "no
    contract at or under $800" about a contract the book itself prints under it.
    A specific, plausible and wrong answer on that panel is worse than none --
    this funnel exists because it once gave one.
    """
    view = _view(_live(snapshot, last=LIVE_LAST), spot_disagreement=0.01)
    risen = [r for r in view.rows
             if (m := view.marks.get(r.occ_symbol)) is not None and m.is_modelled
             and m.value * 100.0 > r.cost]
    assert risen, "no contract was corrected upwards on this book"
    row = max(risen, key=lambda r: view.marks[r.occ_symbol].shift)
    between = (row.cost + view.marks[row.occ_symbol].value * 100.0) / 2.0
    _rows, funnel = view.affordable_funnel(config=config, max_cost=between,
                                           dte_max=45)
    assert funnel["priced_out_by_correction"] >= 1
    # and it counts only the ones the recorded book could afford: a contract the
    # book itself prints over the cap is plain unaffordable, not priced out by a
    # model.
    _rows, none_shifted = view.affordable_funnel(config=config, max_cost=0.01,
                                                 dte_max=45)
    assert none_shifted["priced_out_by_correction"] == 0


def test_the_view_is_told_whether_the_live_spot_was_corroborated():
    """`build_view` takes `spot_disagreement` and the one caller never passed it.

    Its own docstring says what that means: "a caller that passes nothing gets
    recorded marks for the whole book and the behaviour that existed before
    this argument did". So on every live cycle no mark was shifted, `entry_cost`
    fell back to the stale recorded cost and the gamma regime was struck at the
    book's 900-second spot -- while the corroboration was being computed in the
    same process, inside the `get_marks` closure, where the view could not
    reach it.

    Worse than the miss: `refusal_reason` then published "the live spot is
    uncorroborated", which is a reason the loop never had.

    Wiring, not arithmetic: this asserts the production caller reads the
    rotation and hands both arguments on.
    """
    import inspect

    from tbot import app as app_module
    from tbot.web.api import DashboardState

    assert hasattr(DashboardState, "spot_rotation"), (
        "the view's state cannot reach the rotation, so it cannot be asked")

    src = inspect.getsource(app_module.publish_view)
    assert "spot_disagreement=" in src, (
        "publish_view does not pass spot_disagreement, so build_view takes the "
        "documented do-nothing path and no mark in the book is corrected")
    assert "gap_against" in src, (
        "the disagreement must be the rotation's own widest gap -- a check "
        "that quotes its friendliest source is not a check")
    assert "correction_now=" in src

    # And the writer exists: a field nothing assigns is the venue_status bug.
    build_src = inspect.getsource(app_module.build)
    assert "dashboard.spot_rotation = spot_rotation" in build_src, (
        "nothing writes DashboardState.spot_rotation, so it is always None")
