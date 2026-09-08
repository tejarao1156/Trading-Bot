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
    """The stamp is read correctly; the age adds the delay the stamp hides.

    This test asserted 109 seconds, which was the defect written down as an
    expectation: 109 is the gap between the header stamp and our ingest, and the
    prices in the file were already 900 seconds old when it was written. The
    stamp assertion was right and stays; the age assertion was measuring the
    wrong quantity.
    """
    assert snapshot.snapshot_ts == dt.datetime(2026, 9, 3, 13, 48, 11, tzinfo=dt.UTC)
    assert snapshot.data_age_s == pytest.approx(109.0 + 900.0)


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


# ============================================================================
# Six defects found by an adversarial audit of this parser. Each test is named
# after the mistake and each number below was recomputed from the real capture.
# ============================================================================

def test_the_fifteen_minutes_cboe_is_behind_are_counted(chain_bytes):
    """The header stamp says when the file was written, not when prices were true.

    `parse_cboe` used ChainSnapshot's defaults -- `publisher_stamped=True`,
    `assumed_delay_s=0.0` -- so the age of a delayed feed was understated by
    exactly its delay on every cycle.
    """
    snap = parse_cboe(chain_bytes, ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)
    measured = (SNAP_INGEST - snap.snapshot_ts).total_seconds()
    assert snap.data_age_s == pytest.approx(measured + 900.0)
    assert not snap.age_is_measured, "we time the file, not the prices in it"


def test_the_delay_is_the_gap_the_capture_actually_shows(chain_bytes):
    """900 seconds is measured, not a round number someone liked.

    The newest per-contract trade time in the file is exactly fifteen minutes
    before the file's own header stamp, and the cutoff is hard: hundreds of
    trades in each of the four minutes up to it, and none in any minute after.
    """
    import json
    payload = json.loads(chain_bytes)
    stamp = dt.datetime.fromisoformat(payload["timestamp"])          # UTC, 13:48:11
    times = [r["last_trade_time"] for r in payload["data"]["options"]
             if r.get("last_trade_time")]
    newest = max(dt.datetime.fromisoformat(t) for t in times)        # ET, 09:33:11
    gap = (stamp.replace(tzinfo=dt.UTC)
           - newest.replace(tzinfo=dt.timezone(dt.timedelta(hours=-4)))).total_seconds()
    assert gap == pytest.approx(900.0), "the fixture's own delay"

    from tbot.data.chain import CBOE_DELAY_S
    assert gap == CBOE_DELAY_S


def test_an_evening_snapshot_does_not_delete_todays_expiry(chain_bytes):
    """`asof` defaulted to the UTC date, and after 20:00 ET that is tomorrow.

    The expiry filter then drops every contract expiring today -- silently, with
    a full and plausible-looking chain returned. This is the exact failure the
    standing rule about Eastern dates exists to prevent.
    """
    import json
    payload = json.loads(chain_bytes)
    payload["timestamp"] = "2026-09-05 00:05:00"        # 20:05 ET on the 4th
    ingest = dt.datetime(2026, 9, 5, 0, 6, tzinfo=dt.UTC)

    snap = parse_cboe(json.dumps(payload), ingest_ts=ingest)
    assert any(q.expiry == dt.date(2026, 9, 4) for q in snap.quotes), (
        "the 0DTE expiry vanished because the UTC date had already rolled"
    )


def test_a_space_padded_occ_symbol_is_not_an_empty_chain(chain_bytes):
    """The canonical OCC form pads the root to six characters with spaces.

    The pattern could not match a space, and the caller's `except ValueError:
    continue` swallowed every row. A vendor switching to canonical OCC would
    have produced an empty chain with no exception and no log line -- an outage
    indistinguishable from a quiet market.
    """
    import json
    payload = json.loads(chain_bytes)
    for row in payload["data"]["options"]:
        sym = row["option"]
        row["option"] = sym[:4].ljust(6) + sym[4:]      # canonical 21 characters
        assert len(row["option"]) == 21

    snap = parse_cboe(json.dumps(payload), ingest_ts=SNAP_INGEST, asof=SNAP_ASOF)
    assert len(snap.quotes) > 4000, "padding emptied the chain"
    assert all(q.root == "TSLA" for q in snap.quotes)


def test_a_nan_quote_cannot_pass_a_guard_written_as_a_comparison():
    """Every comparison against NaN is False, so NaN passes every gate.

    `nan <= 0`, `nan > ask`, `nan < min_premium` and `nan > max_spread_fraction`
    are all False. A NaN bid therefore cleared the phantom-mid guard, the
    premium floor, the spread cap and the position cap, and reached an order
    intent. `json.loads` parses a bare `NaN` token by default, so nothing
    unusual is needed to produce one.
    """
    assert not (float("nan") <= 0) and not (float("nan") > 0.05)   # the trap itself
    assert _q(bid=float("nan")).mid is None
    assert _q(ask=float("inf")).mid is None
    assert _q(bid=1.0, ask=1.1).mid == pytest.approx(1.05)


def test_a_nan_in_the_payload_is_read_as_zero_not_as_a_number():
    """The other half: `_f` passed float('nan') straight through."""
    payload = {
        "timestamp": "2026-09-03 13:48:11",
        "data": {"current_price": 350.0, "options": [{
            "option": "TSLA260904C00380000", "bid": float("nan"), "ask": 1.42,
            "volume": 10, "open_interest": 100, "iv": 0.45, "delta": 0.4,
            "gamma": 0.01, "theta": -0.5, "vega": 0.1,
        }]},
    }
    import json
    snap = parse_cboe(json.dumps(payload), ingest_ts=SNAP_INGEST,
                      asof=dt.date(2026, 9, 3))
    assert snap.quotes[0].bid == 0.0
    assert snap.quotes[0].mid is None, "unquotable, not a phantom price"


def test_an_explicit_offset_is_converted_not_relabelled(chain_bytes):
    """`.replace(tzinfo=)` relabels a timestamp; it does not convert it.

    Cboe sends a zone-less stamp today, so the two agree. The moment it sends
    an offset for the same instant, a replace reports the age four hours too
    large -- 14,509 seconds against a 1,200-second tolerance, discarding the
    chain every cycle for a reason nothing surfaces.
    """
    import json
    payload = json.loads(chain_bytes)
    payload["timestamp"] = "2026-09-03T09:48:11-04:00"   # same instant, stated
    ingest = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)

    snap = parse_cboe(json.dumps(payload), ingest_ts=ingest, asof=SNAP_ASOF)
    assert snap.snapshot_ts == dt.datetime(2026, 9, 3, 13, 48, 11, tzinfo=dt.UTC)
    assert snap.data_age_s == pytest.approx(109.0 + 900.0)


def test_a_naive_ingest_ts_is_refused_where_it_is_supplied(chain_bytes):
    """It used to parse 4,720 quotes happily, then raise TypeError on first use.

    The error surfaced at a property access far from the caller that supplied
    the bad value. A naive datetime is an error, not a default-to-UTC.
    """
    with pytest.raises(ValueError, match="timezone-aware"):
        parse_cboe(chain_bytes, ingest_ts=dt.datetime(2026, 9, 3, 13, 50),
                   asof=SNAP_ASOF)
