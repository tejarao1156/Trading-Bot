"""Design DESIGN-webull-primary-chain.md §2 (G3, "data score fix").

A warm-sweep wing row -- far outside the delta band the engine may buy -- can
carry its own vendor stamp up to five minutes older than the hot rows the
book prices from (``WARM_REQUESTS_PER_CYCLE`` sweeps stalest first, and
``WARM_MAX_AGE_S`` is 900s). ``assess_data``'s freshness term used to take
the OLDEST stamp across the whole book (F11), so a stale wing stamp could age
a book whose tradeable rows were current -- exactly the "rank only what you
can buy" mistake, applied to freshness instead of to greek coverage.

Follows the same helper shapes as
``tests/test_the_data_score_is_read_over_the_band_the_bot_can_buy.py``,
which fixed the sibling greek-coverage term this same design paragraph
names as the precedent ("as the greek term already is").
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.compute.confidence import DEFAULT_BAND, assess_data
from tbot.data.chain import ChainSnapshot, OptionQuote

ASOF = dt.date(2026, 9, 18)
TS = dt.datetime(2026, 9, 18, 17, 30, tzinfo=dt.UTC)   # 13:30 Eastern
SPOT = 372.80


def _q(*, strike=370.0, dte=10, delta=0.45, gamma=0.012, right="C",
       bid=5.0, ask=5.2, quoted_at=None) -> OptionQuote:
    expiry = ASOF + dt.timedelta(days=dte)
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=bid, ask=ask, bid_size=None, ask_size=None, last=(bid + ask) / 2,
        volume=100.0, open_interest=4000.0, iv=0.45, delta=delta,
        gamma=gamma, theta=-0.2, vega=0.3, quoted_at=quoted_at,
    )


def _snap(*quotes, age: float = 900.0) -> ChainSnapshot:
    # `publisher_stamped=False` and `assumed_delay_s=age`: an unstamped
    # BOOK (Cboe's shape), so `data_age_s` is exactly `age`. Individual
    # rows below still carry their own `quoted_at` -- a second source's
    # per-contract stamp, same as the Webull overlay produces today.
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=TS, ingest_ts=TS,
                         spot=SPOT, quotes=list(quotes),
                         publisher_stamped=False, assumed_delay_s=age)


def test_a_wing_row_nobody_can_buy_aged_the_whole_book():
    """The mistake, reproduced: a fresh in-band stamp beside a stale wing
    one. Only the in-band stamp may move the score."""
    in_band = _q(strike=370.0, delta=0.45, gamma=0.012,
                quoted_at=TS - dt.timedelta(seconds=5))
    wing = _q(strike=600.0, delta=0.01, gamma=0.0,
             quoted_at=TS - dt.timedelta(seconds=1_000))
    snap = _snap(in_band, wing, age=900.0)

    # Sanity on the fixture itself: the wing really is outside the band, and
    # its stamp really is the older of the two -- and the book-level figure
    # (read by other consumers, e.g. R9) is untouched by this fix.
    assert not DEFAULT_BAND.holds(wing, ASOF)
    assert DEFAULT_BAND.holds(in_band, ASOF)
    assert snap.measured_age_s == pytest.approx(1_000.0), (
        "the whole-book figure must still report the oldest stamp for R9 "
        "and the research record -- this fix is about what assess_data "
        "SCORES, not about what the snapshot itself carries")

    acc = assess_data(snap)
    assert acc.staleness_s == pytest.approx(900.0), (
        "a stamp on a wing row nobody can buy aged the whole book's score "
        f"to {acc.staleness_s}s; only the in-band 5s stamp -- fresher than "
        "the 900s assumed -- should have been read, and it does not bind")
    assert acc.staleness_is_measured is False, (
        "the in-band stamp is BETTER than the assumed age, so it is recorded "
        "but must not bind (assess_data's asymmetric rule: a measurement "
        "may only ever raise the age, never lower it)")
    assert acc.measured_age_contracts == 1, (
        "the wing row's stamp was counted into the band's measurement")
    assert acc.measured_age_s == pytest.approx(5.0)


def test_a_stale_stamp_inside_the_band_still_binds():
    """The fix narrows WHICH rows can move the score; it must not stop a
    genuinely stale IN-BAND stamp from raising the age, which is the
    contradiction-is-conservative rule this whole mechanism exists for."""
    stale_in_band = _q(strike=370.0, delta=0.45, gamma=0.012,
                       quoted_at=TS - dt.timedelta(seconds=1_500))
    snap = _snap(stale_in_band, age=900.0)

    acc = assess_data(snap)
    assert acc.staleness_s == pytest.approx(1_500.0), (
        "a second source contradicting the assumed 900s with a worse, "
        "IN-BAND measurement must still raise the age")
    assert acc.staleness_is_measured is True
    assert acc.measured_age_contracts == 1


def test_an_empty_band_falls_back_to_the_whole_books_oldest_stamp():
    """The conservative direction, stated as the fallback: a book with
    nothing inside the band -- a test stand-in, a book of wings, a calendar
    that cannot answer -- must not silently stop scoring vendor stamps at
    all. It falls back to the metric that existed before the band-scoped fix
    did, which can only read the SAME age or an OLDER one, never fresher."""
    only_wings = _q(strike=600.0, delta=0.01, gamma=0.0,
                    quoted_at=TS - dt.timedelta(seconds=1_000))
    snap = _snap(only_wings, age=900.0)

    acc = assess_data(snap)
    assert acc.band_contracts == 0
    assert acc.staleness_s == pytest.approx(1_000.0), (
        "an empty band must still read SOME vendor stamp rather than none "
        "at all, via the whole-book fallback")
    assert acc.staleness_is_measured is True
    assert acc.measured_age_contracts == 1


def test_the_oldest_in_band_stamp_is_read_not_the_freshest():
    """The same conservative choice `ChainSnapshot.measured_age_s` makes for
    the whole book, now made for the band: the OLDEST stamp, never the
    median or the freshest, because a sample cannot claim the band is
    fresher than its worst-stamped row."""
    fresher = _q(strike=370.0, delta=0.45, gamma=0.012,
                quoted_at=TS - dt.timedelta(seconds=1_100))
    staler = _q(strike=380.0, delta=0.40, gamma=0.010,
               quoted_at=TS - dt.timedelta(seconds=1_400))
    snap = _snap(fresher, staler, age=900.0)

    acc = assess_data(snap)
    assert acc.staleness_s == pytest.approx(1_400.0)
    assert acc.measured_age_contracts == 2
