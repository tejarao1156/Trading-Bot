"""The quote overlay took numbers that did not belong to the row it wrote them on.

Two mistakes, both reproduced before the fix (blind audit W2, survivors 41
and 50), and both in :func:`tbot.data.quote_overlay.apply_overlay`:

1. **A greek set solved against another market was borrowed.** The module
   already judges whether the vendor is quoting *this* market, and refuses the
   vendor's sizes and its stamp when it is not -- "evidence about the vendor's
   row does not transfer to ours". But the judgement was made *after* the
   greek branch, so a vendor at 9.00/9.50 wrote an iv of 0.95 and a delta of
   0.81 onto a book row at 1.40/1.42, flagged ``iv_known=True`` and attributed
   to the vendor, and the row then passed ``usable_for_repricing`` and
   ``usable_for_gex``.

2. **Only finiteness was checked.** ``iv=-0.5, delta=7.0, gamma=-3.0`` left
   as a vendor measurement with ``iv_known=True``, and an open interest of
   ``-3.5`` left with ``open_interest_known=True``. No market produces any of
   those; each is a parse or vendor fault, and a fault must never become a
   measured number.

Every refusal test here carries its control in the same function: the guard
must refuse the garbage AND keep taking the legitimate value at the edge of
its domain, or it would pass by disabling the feature (requirement zero).
"""
import datetime as dt

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.quote_overlay import Overlay, apply_overlay

EXPIRY = dt.date(2026, 9, 25)
INGEST = dt.datetime(2026, 9, 18, 17, 30, tzinfo=dt.UTC)


def _gap(symbol: str = "TSLA260925C00370000", **kw) -> OptionQuote:
    """A Nasdaq row whose own solve failed and whose open interest is '--'."""
    base = dict(
        occ_symbol=symbol, root="TSLA", expiry=EXPIRY, right="C",
        strike=370.0, bid=1.40, ask=1.42, bid_size=None, ask_size=None,
        last=1.41, volume=100.0, open_interest=0.0,
        iv=0.0, delta=0.0, gamma=0.0, theta=0.0, vega=0.0,
        volume_known=True, open_interest_known=False, vega_known=False,
        iv_known=False,
    )
    base.update(kw)
    return OptionQuote(**base)


def _snap(quotes) -> ChainSnapshot:
    return ChainSnapshot(
        source="nasdaq_chain", snapshot_ts=INGEST, ingest_ts=INGEST,
        spot=364.38, quotes=list(quotes), publisher_stamped=False,
        assumed_delay_s=900.0, greeks_source="solved")


def _vendor(**kw) -> Overlay:
    base = dict(source="webull_quotes",
                quoted_at=INGEST - dt.timedelta(minutes=15),
                bid=1.40, ask=1.42, bid_size=1.0, ask_size=2.0,
                iv=0.2663, delta=0.2627, gamma=0.037, theta=-0.5023,
                vega=0.1079, open_interest=3270.0)
    base.update(kw)
    return Overlay(**base)


def _one(quote: OptionQuote, overlay: Overlay):
    out, report = apply_overlay(_snap([quote]), {quote.occ_symbol: overlay})
    return out, out.quotes[0], report


# ------------------------------------------------------------ survivor 41
def test_a_greek_set_solved_against_a_different_market_is_not_borrowed():
    """The mistake: greeks from a 9.25 mid written onto a 1.41 row.

    The vendor's delta and implied volatility are a solve against the vendor's
    own prices. At 9.00/9.50 against a book at 1.40/1.42 the two are not
    quoting the same thing, and the module refused that vendor's depth and
    clock while still taking its greeks -- the one half of the answer that
    makes an unpriceable row look priceable.
    """
    row = _gap()
    elsewhere = _vendor(bid=9.00, ask=9.50, iv=0.95, delta=0.81, gamma=0.02,
                        theta=-0.9, vega=0.3)
    out, q, report = _one(row, elsewhere)
    assert report.price_mismatch == 1
    assert report.greeks_filled == 0, (
        "a greek set solved against a different market was taken")
    assert (q.iv, q.delta, q.gamma, q.theta) == (0.0, 0.0, 0.0, 0.0)
    assert q.iv_known is False and q.vega_known is False
    for field in ("iv", "delta", "gamma", "theta", "vega"):
        assert q.source_of(field) is None, f"{field} attributed to the vendor"
    assert out.usable_for_repricing() == [], (
        "a row nobody priced on this market became repriceable")
    # Open interest is a count about the contract, not about a price level,
    # so a vendor quoting a different market still fills it.
    assert q.open_interest == 3270.0 and q.open_interest_known is True

    # The control: the SAME greek set from a vendor quoting THIS market is
    # still taken, or this test would pass by disabling the branch.
    here = _vendor(bid=1.40, ask=1.42, iv=0.95, delta=0.81, gamma=0.02,
                   theta=-0.9, vega=0.3)
    out2, q2, report2 = _one(row, here)
    assert report2.greeks_filled == 1 and report2.price_mismatch == 0
    assert (q2.iv, q2.delta) == (0.95, 0.81) and q2.iv_known is True
    assert q2.source_of("delta") == "webull_quotes"
    assert len(out2.usable_for_repricing()) == 1

    # And a vendor that quotes the same market written as "1.4" rather than
    # "1.40" is not a different market.
    same_level = _vendor(bid=1.4, ask=1.42 + 0.004)
    _, q3, report3 = _one(row, same_level)
    assert report3.greeks_filled == 1 and q3.iv_known is True


def test_a_single_disagreeing_side_is_enough_to_refuse_the_greek_set():
    """A vendor that sent only a bid, and that bid is another market's."""
    row = _gap()
    _, q, report = _one(row, _vendor(bid=9.00, ask=None))
    assert report.greeks_filled == 0 and q.iv_known is False

    _, q2, report2 = _one(row, _vendor(bid=None, ask=9.50))
    assert report2.greeks_filled == 0 and q2.iv_known is False


# ------------------------------------------------------------ survivor 50
@pytest.mark.parametrize("garbage", [
    {"iv": -0.5},
    {"gamma": -3.0},
    {"delta": 7.0},
    {"delta": -1.2},
    {"delta": -0.4},            # a CALL with a put's delta
])
def test_a_vendor_greek_outside_its_domain_is_not_recorded_as_a_measurement(
        garbage):
    """The mistake: iv=-0.5 left the overlay as a vendor measurement.

    No solve produces a negative volatility, a negative gamma, a delta beyond
    +/-1 or a call delta below zero. A set carrying any of them is a fault,
    and the whole set goes -- the module's own rule is whole or not at all.
    """
    row = _gap()
    _, q, report = _one(row, _vendor(**garbage))
    assert report.greeks_filled == 0, f"{garbage} was taken as a measurement"
    assert (q.iv, q.delta, q.gamma, q.theta) == (0.0, 0.0, 0.0, 0.0)
    assert q.iv_known is False
    assert q.source_of("iv") is None


def test_a_put_delta_must_be_a_put_delta():
    put = _gap("TSLA260925P00370000", right="P")
    _, q, report = _one(put, _vendor(delta=0.4))
    assert report.greeks_filled == 0 and q.iv_known is False

    _, q2, report2 = _one(put, _vendor(delta=-0.4))
    assert report2.greeks_filled == 1 and q2.delta == -0.4


def test_legitimate_greeks_at_the_edge_of_their_domain_are_still_taken():
    """Requirement zero: the domain guard refuses faults, never markets.

    A deep in-the-money call has delta 1.0; a deep in-the-money put has
    delta -1.0 and, being European-priced, can carry a POSITIVE theta. A
    far-wing gamma rounds to a very small positive number. Every one of these
    is a real contract and every one must still fill.
    """
    call = _gap()
    _, q, report = _one(call, _vendor(delta=1.0, gamma=1e-6, theta=0.01))
    assert report.greeks_filled == 1
    assert (q.delta, q.gamma, q.theta) == (1.0, 1e-6, 0.01)

    put = _gap("TSLA260925P00370000", right="P")
    _, q2, report2 = _one(put, _vendor(delta=-1.0, theta=0.02))
    assert report2.greeks_filled == 1 and q2.delta == -1.0 and q2.theta == 0.02


def test_a_negative_vega_is_dropped_without_refusing_the_set():
    """Vega is optional in the set; a faulty one is treated as unsent.

    Requiring it would refuse an otherwise sound set (see ``_REQUIRED_GREEKS``),
    so an out-of-domain vega must not take the four good greeks with it -- but
    it must not be recorded as a vendor measurement either.
    """
    row = _gap()
    _, q, report = _one(row, _vendor(vega=-0.1))
    assert report.greeks_filled == 1 and q.iv_known is True
    assert q.vega == 0.0 and q.vega_known is False
    assert q.source_of("vega") is None

    _, q2, _ = _one(row, _vendor(vega=0.1079))
    assert q2.vega == 0.1079 and q2.vega_known is True


@pytest.mark.parametrize("oi", [-3.5, -1.0, 3.5])
def test_a_negative_or_fractional_open_interest_is_not_recorded_as_a_count(oi):
    """The mistake: an open interest of -3.5 left with ``open_interest_known``.

    Open interest is a count of contracts outstanding. A negative one or a
    fraction of one is a fault, and ``usable_for_gex`` reads the known flag as
    a published figure.
    """
    row = _gap()
    _, q, report = _one(row, _vendor(open_interest=oi))
    assert report.open_interest_filled == 0, f"OI {oi} was taken as a count"
    assert q.open_interest_known is False and q.open_interest == 0.0
    assert q.source_of("open_interest") is None


@pytest.mark.parametrize("oi", [0.0, 1.0, 3270.0])
def test_a_genuine_open_interest_including_zero_is_still_filled(oi):
    """Requirement zero: a published zero is a real contract with no
    exposure, and whole-number counts arrive as floats from a decimal string."""
    row = _gap()
    _, q, report = _one(row, _vendor(open_interest=oi))
    assert report.open_interest_filled == 1
    assert q.open_interest == oi and q.open_interest_known is True
    assert q.source_of("open_interest") == "webull_quotes"
