"""Measured staleness, per-field provenance, and the greek gap.

Every test here is named after a mistake, and every one of those mistakes is
either already in this repository's history or one line of code away from it.

The setting. Across every row of the live ``chain_summary`` -- 6,080 of them,
queried read-only 2026-09-19T19:35Z -- ``age_is_measured`` is 0, and
``nasdaq_chain``'s ``data_age_s`` is exactly 900 on all 5,339 of its own: an
assumption the system then reads back as though it had measured it. Separately,
about 27% of a live book carries no usable greeks, mostly because Nasdaq
publishes ``--`` for open interest on roughly a quarter of quoted rows (24.6%
of 2,293 on 2026-09-19; 28.9% on the 2026-09-09 capture that is no longer on
disk) and a zero open interest excludes a row from ``usable_for_gex``.

Webull's free tier answers both, for **twenty symbols a request**. That cap is
the whole shape of this feature: it can supplement the contracts under
consideration and it can never replace the book, so everything below is about
keeping a measurement of twenty rows from being read as a measurement of two
thousand.
"""
import datetime as dt

import pytest

from tbot.compute.confidence import assess_data
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.quote_overlay import Overlay, apply_overlay

ET_EXPIRY = dt.date(2026, 9, 25)
INGEST = dt.datetime(2026, 9, 18, 17, 30, tzinfo=dt.UTC)


def _quote(symbol: str = "TSLA260925C00370000", **kw) -> OptionQuote:
    """A Nasdaq-shaped row: no sizes, greeks solved here, open interest often
    unpublished. The defaults are what the live parser actually emits."""
    base = dict(
        occ_symbol=symbol, root="TSLA", expiry=ET_EXPIRY, right="C",
        strike=370.0, bid=1.40, ask=1.42,
        bid_size=None, ask_size=None,          # Nasdaq publishes no sizes
        last=1.41, volume=100.0, open_interest=3270.0,
        iv=0.26, delta=0.26, gamma=0.037, theta=-0.50, vega=0.0,
        volume_known=True, open_interest_known=True, vega_known=False,
    )
    base.update(kw)
    return OptionQuote(**base)


def _snap(quotes, **kw) -> ChainSnapshot:
    base = dict(
        source="nasdaq_chain", snapshot_ts=INGEST, ingest_ts=INGEST,
        spot=364.38, quotes=list(quotes),
        publisher_stamped=False, assumed_delay_s=900.0,
        greeks_source="solved",
    )
    base.update(kw)
    return ChainSnapshot(**base)


def _webull(**kw) -> Overlay:
    base = dict(source="webull_quotes", quoted_at=INGEST - dt.timedelta(minutes=15),
                bid=1.40, ask=1.42, bid_size=1.0, ask_size=2.0,
                iv=0.2663, delta=0.2627, gamma=0.037, theta=-0.5023, vega=0.1079,
                open_interest=3270.0)
    base.update(kw)
    return Overlay(**base)


# --------------------------------------------------------- unknown is not zero
def test_a_contract_the_vendor_did_not_answer_for_keeps_the_coverage_it_had():
    """The mistake: reading a silent vendor as a perfect one.

    If the overlay reported 100% coverage because it only counted the rows it
    was answered about, a Webull outage would read as the best data the bot had
    ever seen. Unknown is not zero, and it is not "fine" either.
    """
    filled = _quote("TSLA260925C00370000", open_interest=0.0,
                    open_interest_known=False, iv=0.0, delta=0.0, gamma=0.0)
    silent = _quote("TSLA260925C00380000", strike=380.0, open_interest=0.0,
                    open_interest_known=False, iv=0.0, delta=0.0, gamma=0.0)
    snap = _snap([filled, silent])
    assert len(snap.usable_for_gex()) == 0

    out, report = apply_overlay(snap, {"TSLA260925C00370000": _webull()},
                                asked=["TSLA260925C00370000",
                                       "TSLA260925C00380000"])
    assert report.asked == 2 and report.answered == 1
    after = {q.occ_symbol: q for q in out.quotes}
    assert after["TSLA260925C00380000"] == silent, (
        "a contract the vendor was silent about was changed anyway")
    assert len(out.usable_for_gex()) == 1, (
        "coverage claimed for a contract nobody answered about")
    assert out.measured_age_contracts == 1


def test_the_overlay_never_overwrites_a_number_the_source_published():
    """The mistake: blending two vendors' greeks on one row.

    Two providers disagreed on the same day's volume by a factor of three. The
    overlay fills gaps; it never holds an opinion about a number the chosen
    source already published, because then the row is neither source's.
    """
    solved = _quote(iv=0.26, delta=0.26, gamma=0.037, theta=-0.50,
                    open_interest=3270.0, open_interest_known=True)
    out, report = apply_overlay(_snap([solved]), {solved.occ_symbol: _webull()})
    q = out.quotes[0]
    assert (q.iv, q.delta, q.gamma, q.theta) == (0.26, 0.26, 0.037, -0.50)
    assert q.source_of("delta") is None, "a solved delta was relabelled"
    assert q.source_of("open_interest") is None
    assert report.greeks_filled == 0 and report.open_interest_filled == 0


def test_a_filled_greek_carries_its_own_provenance_and_not_the_snapshots():
    """The mistake: a modelled number read back as a recorded one.

    ``ChainSnapshot.greeks_source`` says "solved" for the whole Nasdaq book.
    Five rows whose greeks are Webull's are not solved, and a study a year from
    now has only the row to tell it so.
    """
    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0,
                 open_interest=0.0, open_interest_known=False)
    out, report = apply_overlay(_snap([gap]), {gap.occ_symbol: _webull()})
    q = out.quotes[0]
    assert out.greeks_source == "solved", "the snapshot's own label was rewritten"
    for field in ("iv", "delta", "gamma", "theta", "vega"):
        assert q.source_of(field) == "webull_quotes", f"{field} lost its source"
    assert q.source_of("open_interest") == "webull_quotes"
    assert q.source_of("bid") is None, "the price is still the snapshot's"
    assert q.vega_known is True and q.open_interest_known is True
    assert report.greeks_filled == 1 and report.open_interest_filled == 1


def test_greeks_are_filled_as_one_set_or_not_at_all():
    """The mistake: a delta from one model and a gamma from another.

    A greek set is internally consistent because one solve produced it. Half a
    set from each of two sources is a row that neither source would recognise,
    and it is the "never mix sources" rule broken inside a single contract.
    """
    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    partial = _webull(gamma=None)          # the vendor did not send a gamma
    out, report = apply_overlay(_snap([gap]), {gap.occ_symbol: partial})
    q = out.quotes[0]
    assert (q.iv, q.delta, q.gamma, q.theta) == (0.0, 0.0, 0.0, 0.0)
    assert q.source_of("delta") is None
    assert report.greeks_filled == 0


def test_a_size_is_never_attached_to_a_price_level_the_book_does_not_quote():
    """The mistake: depth at a price nobody showed.

    ``bid_size`` describes the size resting at ``bid``. Carrying Webull's size
    onto Nasdaq's bid when the two bids differ invents liquidity at a level
    that was never quoted, and the simulator would then cap a fill at it.
    """
    q = _quote(bid=1.40, ask=1.42)
    moved = _webull(bid=1.35, ask=1.45)
    out, report = apply_overlay(_snap([q]), {q.occ_symbol: moved})
    assert out.quotes[0].bid_size is None and out.quotes[0].ask_size is None
    assert report.price_mismatch == 1 and report.sizes_filled == 0

    agreeing = _webull(bid=1.40, ask=1.42, bid_size=1.0, ask_size=2.0)
    out2, report2 = apply_overlay(_snap([q]), {q.occ_symbol: agreeing})
    assert (out2.quotes[0].bid_size, out2.quotes[0].ask_size) == (1.0, 2.0)
    assert out2.quotes[0].source_of("bid_size") == "webull_quotes"
    assert report2.sizes_filled == 1


def test_a_published_size_is_never_replaced_by_the_overlays():
    """Cboe publishes sizes. Filling is for gaps; a source that answered keeps
    its answer, or the snapshot stops being one source's book."""
    q = _quote(bid_size=7.0, ask_size=9.0)
    out, report = apply_overlay(_snap([q]), {q.occ_symbol: _webull()})
    assert (out.quotes[0].bid_size, out.quotes[0].ask_size) == (7.0, 9.0)
    assert report.sizes_filled == 0


def test_a_side_the_book_published_is_not_overwritten_because_the_other_was_absent():
    """The mistake: reading "sizes_known" as "this side is missing".

    ``OptionQuote.sizes_known`` is ``bid_size is not None AND ask_size is not
    None``. The size branch gated on ``not quote.sizes_known`` and then wrote
    **both** sides from the vendor, so a row where the chosen source published
    one side and not the other had its published side replaced: a ``bid_size``
    of 55 came back as the vendor's 1, with ``source_of("bid_size")`` then
    claiming the vendor had supplied a number the book itself answered.

    Not reachable on today's three sources -- 0 of the captured Cboe book's
    4,720 rows publish one side only, and Nasdaq and Yahoo publish neither --
    so it was latent rather than live. It is still a documented invariant the
    code did not hold, in the one module whose whole justification is "Fill,
    never overwrite."
    """
    half = _quote(bid_size=55.0, ask_size=None)
    out, report = apply_overlay(_snap([half]),
                                {half.occ_symbol: _webull(bid_size=1.0, ask_size=2.0)})
    q = out.quotes[0]
    assert q.bid_size == 55.0, "a published size was replaced by the vendor's"
    assert q.source_of("bid_size") is None, (
        "the book's own number was labelled as the vendor's")
    assert q.ask_size == 2.0, "the genuine gap went unfilled"
    assert q.source_of("ask_size") == "webull_quotes"
    assert report.sizes_filled == 1

    # And the mirror case, so neither side is special.
    other = _quote(bid_size=None, ask_size=9.0)
    out2, _ = apply_overlay(_snap([other]),
                            {other.occ_symbol: _webull(bid_size=1.0, ask_size=2.0)})
    assert (out2.quotes[0].bid_size, out2.quotes[0].ask_size) == (1.0, 9.0)
    assert out2.quotes[0].source_of("ask_size") is None


def test_depth_is_not_attached_to_a_zero_bid_two_sources_agree_nobody_is_making():
    """The mistake: a same-market test that passes on a market nobody showed.

    A bid of 0.00 is nobody bidding. Two vendors both writing 0.00 pass the
    +/-$0.005 same-price test, so the vendor's ``bid_size`` transferred onto a
    level with no market behind it -- and the simulator caps fills at displayed
    size, so the invented depth would read as somewhere an exit could go.

    The ask side of the same row is a real level and is still filled: this
    refuses a price nobody quoted, not a row.
    """
    dead = _quote(bid=0.0, ask=0.05)
    out, report = apply_overlay(
        _snap([dead]),
        {dead.occ_symbol: _webull(bid=0.0, ask=0.05, bid_size=7.0, ask_size=9.0)})
    q = out.quotes[0]
    assert q.bid_size is None, "depth was hung on a price nobody showed"
    assert q.ask_size == 9.0
    assert report.sizes_filled == 1


# ------------------------------------------------------------ measured age
def test_a_naive_quote_time_is_refused_rather_than_read_as_utc():
    """Guessing a zone is how sessions end up an hour wrong. A naive stamp is
    an error at construction, so it cannot reach a quote and be believed."""
    with pytest.raises(ValueError):
        Overlay(source="webull_quotes",
                quoted_at=dt.datetime(2026, 9, 18, 17, 15))   # no tzinfo


def test_a_venue_stamp_never_makes_the_books_own_bid_and_ask_look_younger():
    """The mistake this repository has already paid for once, in Cboe's costume.

    The file header was honest about when the *file* was written and was read
    as when the *prices* were true, which understated the age by exactly 900
    seconds on every cycle. A Webull stamp is honest about Webull's numbers.
    The bid and ask on the row are still Nasdaq's, still assumed-old, and no
    second venue's clock may make them younger -- which is why the stamp is
    read in one direction only, by both ``assess_data`` and ``quote_age_for``.
    """
    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    fresh = INGEST - dt.timedelta(seconds=60)
    out, _ = apply_overlay(_snap([gap]), {gap.occ_symbol: _webull(quoted_at=fresh)})
    q = out.quotes[0]
    assert q.has_vendor_stamp is True
    assert q.source_of("quoted_at") == "webull_quotes"
    assert q.source_of("bid") is None and q.source_of("ask") is None
    assert out.age_is_measured is False, (
        "twenty stamped contracts were read as a stamp on the whole book")
    # The one-directional rule, on both readers of the stamp.
    assert assess_data(out).staleness_s == pytest.approx(900.0)
    assert out.quote_age_for(q) == pytest.approx(900.0), (
        "a 60-second vendor stamp refreshed a bid and ask it did not supply")


def test_a_measurement_is_not_discarded_because_the_row_had_no_gap():
    """The mistake: letting an unrelated fill decide whether a measurement lives.

    ``apply_overlay`` attached ``quoted_at`` inside the ``if not taken:
    continue`` guard, so a vendor stamp survived only when the vendor *also*
    happened to fill a greek, an open interest or a size. Completeness has
    nothing to do with age, and the discard was always in the optimistic
    direction: a measured 23,400 seconds thrown away in favour of the assumed
    900, silently -- no note, no log, nothing on the panel.

    Measured on the captured Cboe book of 4,720 contracts, which publishes
    every field: ``stamped`` was 0 at every age from 60s to 23,400s, so on the
    source that often wins the router the feature was **permanently inert** and
    could never report a book older than assumed. That is the Cboe
    header-stamp bug wearing this module's own cautionary tale as a costume.

    The two rows below differ ONLY in whether the book published sizes. They
    must reach the same age.
    """
    stale = INGEST - dt.timedelta(seconds=23_400)
    ov = {"TSLA260925C00370000": _webull(quoted_at=stale)}

    complete = _quote(bid_size=7.0, ask_size=9.0)       # nothing to fill
    has_a_gap = _quote()                                 # Nasdaq publishes no sizes

    whole, whole_rep = apply_overlay(_snap([complete]), ov)
    gappy, gappy_rep = apply_overlay(_snap([has_a_gap]), ov)

    assert whole_rep.stamped == 1, (
        "a complete row dropped the vendor's measurement on the floor")
    assert whole.quotes[0].quoted_at == stale
    assert whole.measured_age_s == pytest.approx(23_400.0)
    assert whole.quotes[0].source_of("quoted_at") == "webull_quotes"

    a, b = assess_data(whole), assess_data(gappy)
    assert a.staleness_s == b.staleness_s == pytest.approx(23_400.0)
    assert a.staleness_is_measured is b.staleness_is_measured is True
    assert whole_rep.stamped == gappy_rep.stamped == 1

    # And the same, in the one place it costs money: the hard gate.
    assert whole.quote_age_for(whole.quotes[0]) == pytest.approx(23_400.0)


def test_a_stamp_the_vendor_did_not_send_is_not_invented():
    """Unknown is not zero, and it is not ``ingest_ts`` either. A vendor that
    answers with numbers and no ``quote_time`` leaves the row's age assumed."""
    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    out, report = apply_overlay(_snap([gap]),
                                {gap.occ_symbol: _webull(quoted_at=None)})
    assert out.quotes[0].quoted_at is None
    assert out.quotes[0].has_vendor_stamp is False
    assert report.stamped == 0
    assert out.measured_age_s is None
    assert assess_data(out).measured_age_s is None


def test_a_partial_measurement_may_only_make_the_book_look_older():
    """The mistake: importing optimism from a sample.

    ``assess_data``'s freshness term is 35% of a score that multiplies every
    rating. Twenty stamped rows saying "fresh" cannot speak for 2,273 unstamped
    ones, so a measurement better than the assumption is recorded and not used;
    one worse than the assumption binds.
    """
    fresh = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    out, _ = apply_overlay(
        _snap([fresh]),
        {fresh.occ_symbol: _webull(quoted_at=INGEST - dt.timedelta(seconds=60))})
    acc = assess_data(out)
    assert acc.staleness_s == pytest.approx(900.0), (
        "a 60-second sample was allowed to speak for an assumed-900s book")
    assert acc.staleness_is_measured is False
    assert acc.measured_age_s == pytest.approx(60.0), (
        "the measurement was discarded rather than recorded")
    assert any("60" in n for n in acc.notes)


def test_a_measured_age_worse_than_the_assumption_is_reported_as_worse():
    """The point of measuring at all.

    Webull's ``quote_time`` and ``last_trade_time`` were byte-identical in the
    one row captured live from the venue, so a stamp may well date a trade
    rather than a quote -- and an illiquid contract's last trade can be days
    old. If that is what the venue says, the score must fall.
    """
    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    # The two books differ in the stamp and in nothing else, so the greek fill
    # cannot flatter the comparison. Isolating it that way is the point: the
    # first version of this test compared an overlaid book against a bare one
    # and the coverage lift swamped a freshness loss four times its size.
    fresh, _ = apply_overlay(
        _snap([gap]),
        {gap.occ_symbol: _webull(quoted_at=INGEST - dt.timedelta(seconds=60))})
    stale, _ = apply_overlay(
        _snap([gap]),
        {gap.occ_symbol: _webull(quoted_at=INGEST - dt.timedelta(seconds=3600))})
    before, after = assess_data(fresh), assess_data(stale)
    assert before.staleness_s == pytest.approx(900.0)      # the assumption held
    assert after.staleness_s == pytest.approx(3600.0)      # the measurement bound
    assert after.staleness_is_measured is True
    assert before.staleness_is_measured is False
    assert after.score < before.score, "a worse measurement did not cost anything"
    assert after.score == pytest.approx(before.score - 0.35 * 0.25, abs=1e-3), (
        "the whole freshness term should have gone: 3,600s is past the "
        "1,200s ceiling, where the term clamps at zero")


def test_the_book_level_age_stays_assumed_because_twenty_rows_are_not_a_book():
    """``age_is_measured`` is written to ``chain_summary`` and to the dashboard
    header, where it means "this book's age was measured". Flipping it on the
    strength of an overlay would understate staleness on 99% of the rows."""
    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    out, _ = apply_overlay(_snap([gap]), {gap.occ_symbol: _webull()})
    assert out.age_is_measured is False
    assert out.publisher_stamped is False
    assert out.data_age_s == pytest.approx(900.0)
    assert out.measured_age_s == pytest.approx(900.0)
    assert out.measured_age_contracts == 1


def test_the_oldest_stamp_wins_so_a_sample_cannot_claim_freshness():
    """A median over twenty rows would let nineteen fresh ones hide one that is
    an hour old. The conservative summary is the only one a sample supports."""
    a = _quote("TSLA260925C00370000", iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    b = _quote("TSLA260925C00380000", strike=380.0, iv=0.0, delta=0.0,
               gamma=0.0, theta=0.0)
    out, _ = apply_overlay(_snap([a, b]), {
        a.occ_symbol: _webull(quoted_at=INGEST - dt.timedelta(seconds=60)),
        b.occ_symbol: _webull(quoted_at=INGEST - dt.timedelta(seconds=3600)),
    })
    assert out.measured_age_s == pytest.approx(3600.0)


def test_a_vendor_clock_ahead_of_ours_is_not_evidence_of_fresher_data():
    """Measured once already: Cboe returned a snapshot stamp 26 seconds ahead
    of this machine's clock, which produced an age of -26s. A negative age
    would *reward* a stale quote in every freshness term."""
    q = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    out, _ = apply_overlay(
        _snap([q]), {q.occ_symbol: _webull(quoted_at=INGEST + dt.timedelta(seconds=26))})
    assert out.measured_age_s == pytest.approx(0.0)
    assert out.quotes[0].measured_age_s(INGEST) == pytest.approx(0.0)


# ------------------------------------------------------------------ degrading
def test_a_silent_vendor_leaves_the_snapshot_exactly_as_it_was():
    """A vendor failure degrades, never fails. The degraded mode is "no sizes
    this cycle", never "no chain"."""
    snap = _snap([_quote()])
    out, report = apply_overlay(snap, {}, asked=["TSLA260925C00370000"])
    assert out is snap, "an empty answer rebuilt the book for no reason"
    assert report.answered == 0 and report.asked == 1


def test_an_unreadable_overlay_row_cannot_take_the_cycle_with_it():
    """A cycle never raises. A source that can fail the cycle is a new way to
    stop trading, so a nonsensical row is dropped and counted."""
    q = _quote()
    out, report = apply_overlay(_snap([q]), {q.occ_symbol: "not an overlay"})
    assert out.quotes[0] == q
    assert report.unreadable == 1


def test_an_overlay_for_a_contract_the_book_does_not_hold_is_ignored():
    """The overlay supplements a book; it never adds rows to it. A contract the
    chosen source did not quote has no price here, and inventing a row from a
    second vendor is the blend the snapshot promises never to be."""
    q = _quote()
    out, report = apply_overlay(_snap([q]), {"TSLA260925P00300000": _webull()})
    assert len(out.quotes) == 1 and out.quotes[0] == q
    assert report.unmatched == 1


def test_the_report_says_what_was_filled_so_a_silent_no_op_is_visible():
    """A component that runs and changes nothing looks identical to one that is
    not wired in. The report is how the difference is seen from the log."""
    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0,
                 open_interest=0.0, open_interest_known=False)
    _, report = apply_overlay(_snap([gap]), {gap.occ_symbol: _webull()},
                              asked=[gap.occ_symbol])
    text = report.describe()
    assert "webull_quotes" in text and "1" in text
    assert report.changed == 1


# ------------------------------------- the measurement reaches the hard gate
def test_r9_reads_the_measured_age_rather_than_the_books_declared_constant():
    """The mistake: claiming a gate was fixed while it still read the constant.

    The docstring justifying this whole feature said "R9's freshness gate has
    fired zero times in 1,512 cycles because it has never had a true number to
    read. That is the gain -- a real stamp, not a newer price." It was not
    true. ``OrderIntent.quote_age_s`` was ``snapshot.data_age_s`` at every one
    of its four construction sites, ``apply_overlay`` returns
    ``replace(snap, quotes=quotes)`` and touches none of ``snapshot_ts``,
    ``ingest_ts`` or ``assumed_delay_s``, so ``data_age_s`` stayed the literal
    900.0 and the measured stamp reached only ``assess_data``'s soft 0.35 term.
    A component built, tested and never called is not a feature.

    ``ChainSnapshot.quote_age_for`` is what the four sites read now. Worse-of,
    per contract, so an unstamped row is unchanged and a stamped one can only
    ever tighten the gate.
    """
    from tbot.data.chain import ChainSnapshot

    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    bare = _snap([gap])
    assert bare.data_age_s == pytest.approx(900.0)
    assert bare.quote_age_for(bare.quotes[0]) == pytest.approx(900.0), (
        "an unstamped row moved a gate that had no measurement to read")

    past_the_ceiling = INGEST - dt.timedelta(seconds=1_500)   # limit is 1,200
    out, _ = apply_overlay(bare, {gap.occ_symbol: _webull(quoted_at=past_the_ceiling)})
    assert out.data_age_s == pytest.approx(900.0), (
        "the overlay moved the BOOK's age; it may only speak per contract")
    assert out.quote_age_for(out.quotes[0]) == pytest.approx(1_500.0)

    # A fresher stamp may not buy anything: the bid and ask are still the
    # chosen source's and are still as old as that source says.
    fresher, _ = apply_overlay(
        bare, {gap.occ_symbol: _webull(quoted_at=INGEST - dt.timedelta(seconds=30))})
    assert fresher.quote_age_for(fresher.quotes[0]) == pytest.approx(900.0)

    # And a book that stamped nothing is byte-for-byte the old behaviour.
    assert isinstance(out, ChainSnapshot)
    assert bare.quote_age_for(*bare.quotes) == bare.data_age_s


def test_r9_actually_refuses_a_contract_a_venue_stamped_past_the_ceiling():
    """The gate, evaluated -- not the number that feeds it.

    ``r9_quote_freshness`` fails on ``quote_age_s > max_chain_staleness_s``
    (1,200). On the constant it could never fire; on a measured 1,500 it must.
    """
    from tbot.config import load_config
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.risk.rules import RuleContext, r9_quote_freshness

    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    book = _snap([gap])
    stamped, _ = apply_overlay(
        book, {gap.occ_symbol: _webull(quoted_at=INGEST - dt.timedelta(seconds=1_500))})
    q = stamped.quotes[0]

    ctx = RuleContext(account=None, config=load_config(env={}),
                      now=INGEST, asof=INGEST.date())

    def intent(age: float) -> OrderIntent:
        return OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.41,
            submitted_at=INGEST, profit_target=1000.0,
            quote_age_s=age, underlying_age_s=age)

    assert r9_quote_freshness(intent(book.data_age_s), ctx).passed, (
        "the pre-existing behaviour on the declared constant changed")
    verdict = r9_quote_freshness(intent(stamped.quote_age_for(q)), ctx)
    assert not verdict.passed
    assert "1500s old" in verdict.detail


def test_every_order_intent_in_the_tree_reads_the_per_contract_age():
    """Fails the build rather than asking anyone to remember.

    Five instances of "built, tested, never called" landed in this repository
    in a single day, every one with passing tests, because a call site was
    changed in one place and not the other three.
    ``test_every_endpoint_the_api_serves_has_a_reader_in_the_page`` is the
    model for this: assert the wiring, not only the unit.

    ``quote_age_s=<something>.data_age_s`` is the exact spelling that made R9
    blind. If it comes back anywhere under ``src/``, this fails.
    """
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[1] / "src"
    offenders = []
    for path in root.rglob("*.py"):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if re.search(r"quote_age_s\s*=\s*[\w.]*\bdata_age_s\b", line):
                offenders.append(f"{path.relative_to(root)}:{n}: {line.strip()}")
    assert not offenders, (
        "an OrderIntent gates R9 on the book's declared constant again; use "
        "`snapshot.quote_age_for(quote)`:\n  " + "\n  ".join(offenders))

    # And the sites exist at all, so deleting them cannot make this pass.
    wired = [p for p in root.rglob("*.py") if "quote_age_for(" in p.read_text()]
    assert {p.name for p in wired} >= {"app.py", "signal_desk.py", "lab.py"}, (
        f"a construction site stopped reading the measured age: {wired}")


def test_the_measured_age_cannot_loosen_r9s_relative_lag_half():
    """The mistake: "the gate only tightens" asserted over a rule with two halves.

    ``r9_quote_freshness`` fails on ``underlying_age_s - quote_age_s >
    max_underlying_staleness_s`` *before* it looks at the absolute age. Raising
    ``quote_age_s`` alone shrinks that difference, so a claim that the change
    can only ever refuse MORE is a claim about both halves and was made after
    looking at one.

    It holds, and this pins why rather than taking it on trust:
    ``tbot.app.underlying_age_s`` returns ``snapshot.data_age_s`` and nothing
    else, ``quote_age_for`` never returns less than ``data_age_s``, so the lag
    is 0 before the overlay and at most 0 after. A lag that is never positive
    cannot exceed a positive limit, in either direction, so the relative half's
    verdict is identical before and after. If either premise changes -- a real
    underlying clock, or a ``quote_age_for`` that can lower the age -- this
    fails and the comment in ``_opening_drive_intents`` has to be rewritten.
    """
    from tbot.app import underlying_age_s
    from tbot.config import load_config
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.risk.rules import RuleContext, r9_quote_freshness

    # `state` is declared and unused -- its own docstring says it is kept in
    # the signature so a spot whose provenance diverges from the quotes has
    # somewhere to come from. `None` here is the assertion that it is still
    # unused: the day it is not, this raises.
    state = None

    config = load_config(env={})
    assert config["max_underlying_staleness_s"] > 0, (
        "a non-positive limit would let a zero lag fail and this reasoning "
        "would not hold")

    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    book = _snap([gap])
    # Premise one: the underlying's age IS the book's declared age.
    assert underlying_age_s(book, state, INGEST) == book.data_age_s

    ctx = RuleContext(account=None, config=config, now=INGEST,
                      asof=INGEST.date())
    for age_s in (30.0, 900.0, 1_500.0, 23_400.0):
        stamped, _ = apply_overlay(
            book, {gap.occ_symbol: _webull(
                quoted_at=INGEST - dt.timedelta(seconds=age_s))})
        q = stamped.quotes[0]
        measured = stamped.quote_age_for(q)
        # Premise two: never below the declared age.
        assert measured >= book.data_age_s

        under = underlying_age_s(stamped, state, INGEST)
        assert under - measured <= 0.0, (
            "the spot-versus-book lag went positive; the relative half of R9 "
            "can now move and 'only ever tightens' is no longer true")

        before = r9_quote_freshness(
            OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                        limit_price=1.41, submitted_at=INGEST,
                        profit_target=1000.0, quote_age_s=book.data_age_s,
                        underlying_age_s=under), ctx)
        after = r9_quote_freshness(
            OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                        limit_price=1.41, submitted_at=INGEST,
                        profit_target=1000.0, quote_age_s=measured,
                        underlying_age_s=under), ctx)
        # Refusals may appear; they may never disappear.
        assert before.passed or not after.passed, (
            f"a {age_s:.0f}s stamp turned an R9 refusal into a pass")
        if before.passed and not after.passed:
            assert "chain" in after.detail, (
                "the RELATIVE half started failing; only the absolute half "
                "may move")


def test_the_greek_set_branch_is_documented_as_having_no_live_traffic():
    """Not a defect -- a claim that has to keep being true or keep being said.

    ``apply_overlay``'s greek-set branch fires on ``quote.iv <= 0``. Measured
    on 2026-09-19 against both real books -- the live Nasdaq chain of 2,293
    contracts and the captured Cboe response of 4,720 -- it fired **zero**
    times: 391 and 450 rows respectively carry ``iv <= 0`` and not one clears
    ``max_dte``, ``min_premium``, the affordable cap and
    ``max_spread_fraction``, so none can enter the twenty asked about. All of
    the measured 0.732 -> 0.736 greek coverage and all nine extra R3-liquid
    contracts came from open interest.

    "A component that is built, tested and never called is not a feature." The
    branch is kept as a guard -- a partial greek set is a contract nobody
    priced -- but the docstring must SAY it has no live traffic, and
    ``scripts/measure_quote_overlay_effect.py`` must keep printing its reach.
    This test fails if either statement is quietly dropped.
    """
    import pathlib

    from tbot.data import quote_overlay

    doc = quote_overlay.__doc__ or ""
    assert "no live traffic" in doc, (
        "the module stopped saying its greek branch is never exercised live")
    assert "zero" in doc.lower() and "2026-09-19" in doc, (
        "the measurement behind that statement lost its figure or its date")

    script = (pathlib.Path(__file__).resolve().parents[1]
              / "scripts" / "measure_quote_overlay_effect.py").read_text()
    assert "_report_greek_branch_reach" in script, (
        "the run-time reach report was removed; the claim above is now "
        "unchecked between reviews")

    # And the branch still does its job when something does reach it.
    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    out, rep = apply_overlay(_snap([gap]), {gap.occ_symbol: _webull()})
    assert rep.greeks_filled == 1
    assert out.quotes[0].source_of("gamma") == "webull_quotes"

def test_a_stamp_from_a_vendor_quoting_a_different_market_is_not_borrowed():
    """The mistake: letting a supplementary source stop trading.

    The stamp only ever *raises* the age, and a raised age can make
    ``r9_quote_freshness`` refuse the contract. So a stamp taken from a vendor
    this module has already judged to be quoting a different market is a
    supplementary source halting a trade -- which ``apply_overlay``'s own
    contract forbids: "the degraded mode here is 'no sizes this cycle', never
    'no chain'".

    A vendor at 9.00/9.50 against a book at 1.40/1.42 is not *late*. It is
    quoting something else, and its clock is a fact about that other market.
    Refusing its depth while believing its timestamp takes the one half of its
    answer that can cost a trade.
    """
    stale = INGEST - dt.timedelta(seconds=23_400)
    q = _quote(bid=1.40, ask=1.42)

    elsewhere = _webull(bid=9.00, ask=9.50, quoted_at=stale)
    out, report = apply_overlay(_snap([q]), {q.occ_symbol: elsewhere})
    assert report.price_mismatch == 1
    assert report.stamped == 0, "a different market's clock was borrowed"
    assert out.quotes[0].quoted_at is None
    assert out.quotes[0].source_of("quoted_at") is None
    # and the book is therefore still tradeable on its own assumed age
    assert out.quote_age_for(out.quotes[0]) == out.data_age_s

    # The control: the SAME stale stamp, from a vendor quoting THIS market, is
    # kept -- otherwise this test would pass by disabling the feature.
    here = _webull(bid=1.40, ask=1.42, quoted_at=stale)
    out2, report2 = apply_overlay(_snap([q]), {q.occ_symbol: here})
    assert report2.stamped == 1
    assert out2.quotes[0].quoted_at == stale
    assert out2.quote_age_for(out2.quotes[0]) == pytest.approx(23_400.0)
