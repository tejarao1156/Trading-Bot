"""Chain parsing and the quote invariants that stop phantom prices."""
import datetime as dt

import pytest

from tbot.data.chain import OptionQuote, parse_cboe, parse_occ_symbol
from tests.conftest import SNAP_ASOF, SNAP_INGEST


def _q(**kw) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260904C00380000", root="TSLA", expiry=dt.date(2026, 9, 4),
        right="C", strike=380.0, bid=1.0, ask=1.1, bid_size=10, ask_size=10,
        last=1.05, volume=100, open_interest=500, iv=0.45, delta=0.4,
        gamma=0.01, theta=-0.5, vega=0.1,
    )
    base.update(kw)
    return OptionQuote(**base)


def test_occ_symbol_parses():
    root, expiry, right, strike = parse_occ_symbol("TSLA261120P00435000")
    assert root == "TSLA"
    assert expiry == dt.date(2026, 11, 20)
    assert right == "P"
    assert strike == 435.0


def test_occ_symbol_handles_fractional_strike():
    _, _, _, strike = parse_occ_symbol("TSLA260904C00322500")
    assert strike == 322.5


def test_occ_symbol_exposes_nonstandard_root():
    """EC-20: an adjusted series must be visible, then refused by callers."""
    root, *_ = parse_occ_symbol("TSLA1260904C00380000")
    assert root == "TSLA1"
    assert not _q(root="TSLA1").is_standard
    assert _q(root="TSLA").is_standard


def test_bad_symbol_raises_rather_than_guessing():
    with pytest.raises(ValueError):
        parse_occ_symbol("NONSENSE")


def test_mid_is_none_for_one_sided_quote():
    """EC-39: a mid built from a zero quote is a phantom price."""
    assert _q(bid=0.0).mid is None
    assert _q(ask=0.0).mid is None
    assert _q(bid=0.0, ask=0.0).mid is None


def test_mid_is_none_for_crossed_quote():
    """EC-39: bid above ask is a broken quote, not a tight one."""
    assert _q(bid=2.0, ask=1.0).mid is None


def test_spread_metrics_follow_mid():
    q = _q(bid=5.0, ask=5.2)
    assert q.mid == pytest.approx(5.1)
    assert q.spread == pytest.approx(0.2)
    assert q.spread_fraction == pytest.approx(0.2 / 5.1)
    assert q.round_trip_friction() == pytest.approx(20.0)
    assert q.round_trip_friction(crossing=2.0) == pytest.approx(40.0)


def test_friction_is_none_when_quote_unusable():
    assert _q(bid=0.0).round_trip_friction() is None


def test_snapshot_carries_exactly_one_source(snapshot):
    """EC-31: Cboe and Nasdaq disagreed on volume by 3x on the same day."""
    assert snapshot.source == "cboe_delayed"


def test_expired_contracts_are_dropped(chain_bytes):
    """EC-28: vendor files keep expired rows until the next-day roll."""
    snap = parse_cboe(chain_bytes, ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)
    assert all(q.expiry >= SNAP_ASOF for q in snap.quotes)


def test_asof_filter_actually_bites(chain_bytes):
    """Parsing as of a later date must drop the expiries in between."""
    early = parse_cboe(chain_bytes, ingest_ts=SNAP_INGEST, asof=dt.date(2026, 9, 3))
    later = parse_cboe(chain_bytes, ingest_ts=SNAP_INGEST, asof=dt.date(2026, 10, 1))
    assert len(later.quotes) < len(early.quotes)
    assert all(q.expiry >= dt.date(2026, 10, 1) for q in later.quotes)


def test_data_age_is_computed_from_source_stamp(snapshot):
    assert snapshot.snapshot_ts == dt.datetime(2026, 9, 3, 13, 48, 11, tzinfo=dt.UTC)
    assert snapshot.data_age_s == pytest.approx(109.0)


def test_fixture_shape_matches_the_recorded_probe(snapshot):
    """The captured response: 4,720 contracts, 4,505 quotable, 22 expiries."""
    assert len(snapshot.quotes) == 4720
    assert len(snapshot.quotable()) == 4505
    assert len(snapshot.expiries()) == 22
    assert snapshot.spot == pytest.approx(372.805)


def test_zero_iv_rows_excluded_from_repricing(snapshot):
    """EC-29: recomputing gamma from a zero implied volatility divides by zero."""
    assert all(q.iv > 0 for q in snapshot.usable_for_repricing())


# ------------------------------------------------- honest age reporting
def test_an_unstamped_snapshot_reports_its_assumed_delay():
    """Regression, found live. Yahoo publishes no timestamp on its option
    chain. Using our ingest time made the age report zero, which claims a
    freshness nobody verified.
    """
    import datetime as dt

    from tbot.data.chain import ChainSnapshot

    now = dt.datetime(2026, 9, 4, 3, 55, tzinfo=dt.UTC)
    snap = ChainSnapshot(source="yahoo_chain", snapshot_ts=now, ingest_ts=now,
                         spot=376.0, quotes=[], publisher_stamped=False,
                         assumed_delay_s=900.0)
    assert snap.data_age_s == 900.0
    assert not snap.age_is_measured


def test_a_stamped_snapshot_reports_its_measured_age():
    import datetime as dt

    from tbot.data.chain import ChainSnapshot

    stamped = dt.datetime(2026, 9, 4, 3, 40, tzinfo=dt.UTC)
    got = dt.datetime(2026, 9, 4, 3, 55, tzinfo=dt.UTC)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=stamped, ingest_ts=got,
                         spot=376.0, quotes=[])
    assert snap.data_age_s == 900.0
    assert snap.age_is_measured


def test_a_vendor_clock_ahead_of_ours_does_not_make_data_negatively_old(chain_bytes):
    """Measured 2026-09-04: Cboe stamped a snapshot 26s ahead of this machine.

    A negative age is not merely odd. The repricer scales its staleness penalty
    by age, so a negative one would *narrow* the band on stale data, and a
    freshness gate would pass a quote whose real age is unknown. Vendor clock
    skew is normal; it is never evidence that data is fresher than now.
    """
    import dataclasses
    import datetime as _dt

    snap = parse_cboe(chain_bytes, ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)
    skewed = dataclasses.replace(
        snap, ingest_ts=SNAP_INGEST,
        snapshot_ts=SNAP_INGEST + _dt.timedelta(seconds=26),
        publisher_stamped=True,
    )
    assert skewed.data_age_s == 0.0
