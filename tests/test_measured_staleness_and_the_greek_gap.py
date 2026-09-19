"""Measured staleness, per-field provenance, and the greek gap.

Every test here is named after a mistake, and every one of those mistakes is
either already in this repository's history or one line of code away from it.

The setting. Across all 6,069 chain snapshots this bot has ever taken,
``age_is_measured`` is 0 and ``nasdaq_chain``'s ``data_age_s`` is the literal
constant 900.0 on all 5,329 of its rows -- an assumption the system then reads
back as though it had measured it. Separately, 31% of the book carries no
usable greeks, mostly because Nasdaq publishes ``--`` for open interest on 28.9%
of quoted rows and a zero open interest excludes a row from
``usable_for_gex``.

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


# ------------------------------------------------------------ measured age
def test_a_naive_quote_time_is_refused_rather_than_read_as_utc():
    """Guessing a zone is how sessions end up an hour wrong. A naive stamp is
    an error at construction, so it cannot reach a quote and be believed."""
    with pytest.raises(ValueError):
        Overlay(source="webull_quotes",
                quoted_at=dt.datetime(2026, 9, 18, 17, 15))   # no tzinfo


def test_the_stamp_dates_the_overlaid_fields_and_not_the_price():
    """The mistake this repository has already paid for once, in Cboe's costume.

    The file header was honest about when the *file* was written and was read
    as when the *prices* were true, which understated the age by exactly 900
    seconds on every cycle. A Webull stamp is honest about Webull's numbers. The
    bid and ask on the row are still Nasdaq's and are still assumed-old.
    """
    gap = _quote(iv=0.0, delta=0.0, gamma=0.0, theta=0.0)
    out, _ = apply_overlay(_snap([gap]), {gap.occ_symbol: _webull()})
    q = out.quotes[0]
    assert q.age_is_measured is True
    assert q.source_of("quoted_at") == "webull_quotes"
    assert q.source_of("bid") is None and q.source_of("ask") is None
    assert out.age_is_measured is False, (
        "twenty stamped contracts were read as a stamp on the whole book")


def test_a_stamp_is_not_attached_when_the_overlay_contributed_nothing():
    """A stamp with nothing under it dates the snapshot's own numbers, which is
    precisely the claim it must never make."""
    complete = _quote()          # nothing to fill; sizes disagree below anyway
    out, report = apply_overlay(_snap([complete]),
                                {complete.occ_symbol: _webull(bid=9.0, ask=9.5)})
    assert out.quotes[0].quoted_at is None
    assert report.stamped == 0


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
    assert acc.age_is_measured is False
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
    assert after.age_is_measured is True
    assert before.age_is_measured is False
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
