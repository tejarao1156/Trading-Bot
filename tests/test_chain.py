"""Chain parsing and the quote invariants that stop phantom prices."""
import datetime as dt
import math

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


# ============================================================================
# The Nasdaq parser. It is the source the live bot was actually running on --
# `/api/market` reported `source: nasdaq_chain`, 2,201 contracts, on every
# cycle of 2026-09-09 -- and it had no test of its own. Every row below is
# copied from a live capture of
# api.nasdaq.com/api/quote/TSLA/option-chain taken 2026-09-09, so the shapes
# asserted here are the vendor's rather than a guess at them.
# ============================================================================

NASDAQ_INGEST = dt.datetime(2026, 9, 9, 4, 31, tzinfo=dt.UTC)
NASDAQ_ASOF = dt.date(2026, 9, 9)
NASDAQ_SPOT = 368.23

# The capture's own AS OF line. Note that it carries a date and no time.
NASDAQ_LAST_TRADE = "LAST TRADE: $368.16 (AS OF SEP 8, 2026)"


def _nasdaq_row(**kw) -> dict:
    """One strike row, verbatim from the 2026-09-09 capture (Sep 18, 370)."""
    base = {
        "expirygroup": "", "expiryDate": "Sep 18",
        "c_Last": "9.70", "c_Change": "4.63", "c_Bid": "9.60", "c_Ask": "9.80",
        "c_Volume": "19315", "c_Openinterest": "10604", "c_colour": False,
        "strike": "370.00",
        "p_Last": "11.15", "p_Change": "-9.55", "p_Bid": "11.05",
        "p_Ask": "11.15", "p_Volume": "2390", "p_Openinterest": "4482",
        "p_colour": True,
        "drillDownURL": ("/market-activity/stocks/tsla/option-chain/"
                         "call-put-options/tsla--260918c00370000"),
    }
    base.update(kw)
    return base


def _nasdaq_payload(rows, last_trade: str = NASDAQ_LAST_TRADE) -> dict:
    return {"data": {"totalRecord": len(rows), "lastTrade": last_trade,
                     "table": {"rows": rows}}}


def _parse_nasdaq(rows, **kw):
    from tbot.data.nasdaq_chain import parse_nasdaq

    return parse_nasdaq(_nasdaq_payload(rows, **kw), symbol="TSLA",
                        ingest_ts=NASDAQ_INGEST, spot=NASDAQ_SPOT,
                        asof=NASDAQ_ASOF)


def test_nasdaq_reads_the_quote_the_vendor_published():
    """The baseline this parser never had: one real row in, two quotes out."""
    snap = _parse_nasdaq([_nasdaq_row()])
    assert snap.source == "nasdaq_chain"
    call = next(q for q in snap.quotes if q.right == "C")
    put = next(q for q in snap.quotes if q.right == "P")
    assert call.occ_symbol == "TSLA260918C00370000"
    assert (call.bid, call.ask) == (9.60, 9.80)
    assert put.strike == 370.0
    assert call.expiry == dt.date(2026, 9, 18)
    # Nasdaq publishes no sizes at all, and no source may claim otherwise.
    assert not call.sizes_known


def test_nasdaq_solves_greeks_locally_rather_than_taking_the_vendors():
    """This endpoint ships no IV and no greeks; they are solved from the mid.

    Asserted because the whole snapshot's usefulness depends on it: a zero IV
    excludes the row from repricing and a zero gamma excludes it from GEX.
    """
    snap = _parse_nasdaq([_nasdaq_row()])
    call = next(q for q in snap.quotes if q.right == "C")
    assert 0.2 < call.iv < 2.0
    assert 0.0 < call.delta < 1.0
    assert call.gamma > 0
    assert call.theta < 0, "a long option decays"
    # Vega too, since PRD T12. It used to assert `vega == 0.0, "not computed
    # here, and not invented either"`, which was honest while `greeks.py`
    # exported no vega at all -- the placeholder was then the truthful answer.
    # It is no longer: the same solve that produces delta, gamma and theta now
    # produces vega, on the vendor's per-point scale, and `vega_known` is what
    # keeps a computed one apart from the placeholder on the rows where the
    # implied-volatility solve fails.
    assert call.vega > 0.0
    assert call.vega_known is True


def test_nasdaq_expiry_group_header_rows_are_not_contracts():
    """Every expiry is preceded by a header row with a null strike."""
    header = {"expirygroup": "September 18, 2026", "expiryDate": None,
              "strike": None, "drillDownURL": None}
    snap = _parse_nasdaq([header, _nasdaq_row()])
    assert len(snap.quotes) == 2, "the header row produced a contract"


def test_nasdaq_expiry_without_a_year_rolls_into_the_next_one():
    """`expiryDate` is "Jan 15" -- the year is ours to supply, not the vendor's."""
    snap = _parse_nasdaq([_nasdaq_row(
        expiryDate="Jan 15",
        drillDownURL="/x/call-put-options/tsla--270115c00370000")])
    assert snap.quotes, "a January expiry was dropped as though it had passed"
    assert all(q.expiry == dt.date(2027, 1, 15) for q in snap.quotes)


def test_nasdaq_expired_rows_are_dropped():
    """EC-28: vendor files keep expired rows until the next-day roll."""
    snap = _parse_nasdaq([_nasdaq_row(
        expiryDate="Sep 4",
        drillDownURL="/x/call-put-options/tsla--260904c00370000")])
    assert snap.quotes == []


def test_nasdaq_one_sided_row_is_dropped_rather_than_priced():
    """EC-39 again, at the parser: a missing bid is not a bid of zero."""
    snap = _parse_nasdaq([_nasdaq_row(p_Bid="--", c_Ask="--")])
    assert [q.right for q in snap.quotes] == []


def test_nasdaq_unknown_volume_is_not_published_as_a_known_zero():
    """`--` marks a strike Nasdaq published no figure for. It is not zero.

    Measured on the live chain of 2026-09-09: of the 2,201 rows with a usable
    two-sided quote, **36.8% carry `--` for volume and 28.9% for open
    interest**. Every consumer reads the substituted zero conservatively -- R3
    rejects, the flow factor goes neutral, GEX excludes the row -- so the money
    was never at risk; what was wrong is that nothing anywhere recorded that the
    number was a stand-in. Unknown is never zero, even when the zero is safe.
    """
    snap = _parse_nasdaq([_nasdaq_row(p_Volume="--", p_Openinterest="--")])
    call = next(q for q in snap.quotes if q.right == "C")
    put = next(q for q in snap.quotes if q.right == "P")

    assert call.volume == 19315.0 and call.volume_known
    assert call.open_interest == 10604.0 and call.open_interest_known

    assert put.volume == 0.0, "the conservative substitution stays"
    assert not put.volume_known, "but it must not be reported as a measurement"
    assert put.open_interest == 0.0
    assert not put.open_interest_known


def test_nasdaq_root_is_the_vendors_own_not_the_symbol_we_asked_for():
    """EC-20: `is_standard` could never be False on this path.

    The root was synthesised from the symbol in the request, so an adjusted
    series -- `TSLA1`, whose deliverable is not 100 shares -- would have been
    renamed `TSLA` and passed every caller that refuses a non-standard root:
    the repricer, the opening drive and the volatility surface all gate on
    `is_standard`. Nasdaq does publish the root: `drillDownURL` ends in the OCC
    contract with the root padded to six characters with hyphens
    (`tsla--260918c00370000`), and all 1,201 strike rows of the 2026-09-09
    capture carry one.
    """
    ordinary = _parse_nasdaq([_nasdaq_row()])
    assert all(q.root == "TSLA" and q.is_standard for q in ordinary.quotes)

    adjusted = _parse_nasdaq([_nasdaq_row(
        drillDownURL=("/market-activity/stocks/tsla/option-chain/"
                      "call-put-options/tsla1-260918c00370000"))])
    assert adjusted.quotes, "the adjusted series vanished instead of being flagged"
    assert all(q.root == "TSLA1" for q in adjusted.quotes)
    assert not any(q.is_standard for q in adjusted.quotes), (
        "an adjusted series read as standard and would have been traded as one")
    assert all(q.occ_symbol.startswith("TSLA1") for q in adjusted.quotes)


def test_nasdaq_without_a_drilldown_url_keeps_the_requested_root_and_says_so(caplog):
    """A schema change must not empty the chain silently.

    The other half of the same lesson as the space-padded OCC symbol: dropping
    every row we cannot name would turn a renamed vendor field into an outage
    that looks like a quiet market. The requested symbol is used and the
    substitution is recorded, so the degraded mode is visible.
    """
    import logging

    with caplog.at_level(logging.WARNING):
        snap = _parse_nasdaq([_nasdaq_row(drillDownURL=None)])
    assert len(snap.quotes) == 2
    assert all(q.root == "TSLA" for q in snap.quotes)
    assert "drillDownURL" in caplog.text or "root" in caplog.text


def test_the_stocks_clock_is_never_read_as_the_option_books_age():
    """This test asserted the defect, so it is replaced rather than adjusted.

    It required `age_is_measured` to be True whenever Nasdaq's "AS OF" line
    carried a clock time. That line is the **underlying stock's** last trade,
    not an option's: `data.table.asOf` is null and not one of the 1,214 contract
    rows carries a timestamp. Measured against Nasdaq's own real-time equity
    feed over 7 paired polls, `lastTrade` tracks it minute by minute (mean
    absolute difference $0.272) while the option book behind it is a quarter of
    an hour old.

    So the stamp always parsed during a session, `ASSUMED_DELAY_S` became dead
    code exactly when it was needed, and the live service reported a 947s-old
    book as 25.6s old -- a 37x understatement that defeated R9, inflated the
    data-quality factor from 0.636 to 0.879, and priced every mark the exit
    rules read. It cost a real stop: on 2026-09-09 a position was sold at $1.40
    on a stale mark while it was worth about $1.88 and was down 33%, not the
    50% the mark showed.

    Two independent measurements put the true delay at 15 minutes: a lag fit
    against the tape with a sharp minimum at 15 min (MAE $0.37 vs $1.42 at zero
    lag), and Cboe -- which declares its 900s delay honestly -- carrying the
    same book, median mid difference $0.000000 over ~1,879 common contracts.
    """
    snap = _parse_nasdaq(
        [_nasdaq_row()],
        last_trade="LAST TRADE: $368.16 (AS OF SEP 9, 2026 10:03 AM)")
    assert not snap.age_is_measured, (
        "a parsed equity stamp must not mark the option book as measured")
    assert snap.assumed_delay_s == 900.0
    assert snap.data_age_s >= 900.0, (
        f"the book reported {snap.data_age_s:.0f}s; the assumed delay must be "
        f"applied, not skipped")


def test_the_option_books_age_does_not_depend_on_the_stamp_parsing():
    """Whether the equity line parses or not, the book's age is the same.

    The old code produced two wildly different ages from the same book
    depending on a regex matching a *different instrument's* timestamp. That
    made staleness a property of Nasdaq's string formatting.
    """
    with_stamp = _parse_nasdaq(
        [_nasdaq_row()],
        last_trade="LAST TRADE: $368.16 (AS OF SEP 9, 2026 10:03 AM)")
    without = _parse_nasdaq([_nasdaq_row()], last_trade="LAST TRADE: $368.16")
    assert with_stamp.data_age_s == without.data_age_s
    assert with_stamp.age_is_measured is without.age_is_measured is False


# ------------------------------------------------- the same rule, at Cboe
def test_cboe_publishes_a_figure_on_every_row_of_the_capture(snapshot):
    """The measurement behind the default: Cboe's zeros are real zeros.

    All 4,720 rows of the captured chain carry a number for volume and open
    interest -- 3,592 of them zero and meaning zero -- so this source's quotes
    are marked known, and a source that publishes nothing is the exception.
    """
    assert all(q.volume_known and q.open_interest_known for q in snapshot.quotes)


def test_a_missing_cboe_volume_is_unknown_rather_than_a_measured_zero():
    """`_f` maps an absent field to a conservative zero, which is right; what
    was missing is any record that the zero was a substitution."""
    import json
    payload = {
        "timestamp": "2026-09-03 13:48:11",
        "data": {"current_price": 350.0, "options": [{
            "option": "TSLA260904C00380000", "bid": 1.40, "ask": 1.42,
            "volume": "--", "open_interest": None, "iv": 0.45, "delta": 0.4,
            "gamma": 0.01, "theta": -0.5, "vega": 0.1,
        }]},
    }
    q = parse_cboe(json.dumps(payload), ingest_ts=SNAP_INGEST,
                   asof=dt.date(2026, 9, 3)).quotes[0]
    assert q.volume == 0.0 and not q.volume_known
    assert q.open_interest == 0.0 and not q.open_interest_known


# ============================================================================
# Cboe's underlying print: parsed, dated, and measured to be as delayed as the
# book it ships with.
#
# `parse_cboe` never set `underlying_last`, so `shift_marks` refused on every
# Cboe cycle and 100% of marks came back recorded with no log line, no field
# and nothing `/api/freshness` could show. Cboe won 9 of 299 regular-session
# cycles on 2026-09-08 (3.0%) and 8 of 77 on 2026-09-09 (10.4%), and would win
# 100% of them the moment Nasdaq is unavailable.
# ============================================================================

def _cboe_payload(**data) -> str:
    """A minimal well-formed Cboe file, so one field can be varied at a time."""
    import json
    base = {
        "current_price": 372.805,
        "close": 372.805,
        "last_trade_time": "2026-09-03T09:33:11",
        "options": [{
            "option": "TSLA260904C00380000", "bid": 1.40, "ask": 1.42,
            "volume": 10, "open_interest": 100, "iv": 0.45, "delta": 0.4,
            "gamma": 0.01, "theta": -0.5, "vega": 0.1,
        }],
    }
    base.update(data)
    return json.dumps({"timestamp": "2026-09-03 13:48:11", "data": base})


def _parse(**data):
    return parse_cboe(_cboe_payload(**data), ingest_ts=SNAP_INGEST,
                      asof=SNAP_ASOF)


def test_cboe_underlying_print_is_read_rather_than_left_empty(snapshot):
    """The defect itself: the field the correction needs was never filled in."""
    assert snapshot.underlying_last == pytest.approx(372.805)
    assert snapshot.underlying_last_ts is not None
    assert snapshot.underlying_last_ts.tzinfo is not None, "naive is an error"


def test_the_cboe_trade_time_is_eastern_not_utc(snapshot):
    """EC-33: `last_trade_time` is Eastern, the file `timestamp` beside it UTC.

    Relabelling the Eastern stamp as UTC would date the print four hours early
    and report the underlying as 15,300 seconds old instead of 900.
    """
    assert snapshot.underlying_last_ts == dt.datetime(
        2026, 9, 3, 9, 33, 11, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


def test_the_cboe_underlying_is_exactly_as_delayed_as_its_own_book(snapshot):
    """The measurement that decides whether the correction may use this price.

    File stamp 09:48:11 ET, underlying print 09:33:11 ET: 900 seconds, the
    book's own delay to the second.
    """
    from tbot.data.chain import CBOE_DELAY_S
    gap = (snapshot.snapshot_ts - snapshot.underlying_last_ts).total_seconds()
    assert gap == pytest.approx(CBOE_DELAY_S)


def test_the_cboe_underlying_shares_the_books_own_trade_cutoff(chain_payload):
    """Second measurement, independent of the file header.

    The stock's `last_trade_time` is byte-identical to the newest of the 4,216
    stamped contract trade times in the same file. One cutoff covers the whole
    payload; there is no fresher clock hiding in it.
    """
    stamps = [row["last_trade_time"] for row in chain_payload["data"]["options"]
              if row.get("last_trade_time")]
    assert len(stamps) == 4216
    assert max(stamps) == chain_payload["data"]["last_trade_time"] == \
        "2026-09-03T09:33:11"


def test_cboe_current_price_agrees_with_the_delayed_books_own_parity(snapshot):
    """Third measurement, using no clock at all.

    Put-call parity reads a spot back out of the option quotes themselves, so it
    dates to the book's instant by construction. It implies 372.8061 against a
    `current_price` of 372.805. A price fifteen minutes ahead of that book could
    not agree with it to a tenth of a cent on a session that moved $7.82.
    """
    from tbot.compute.parity import implied_spot
    implied = implied_spot(snapshot.quotes, snapshot.snapshot_ts,
                           reference=snapshot.spot)
    assert implied is not None
    gap = abs(implied - snapshot.underlying_last)

    # Asserted against the alternative hypothesis rather than a fixed
    # tolerance. An absolute threshold here was calibrated on parity's old
    # hardcoded r=0.0383; wiring the real Treasury curve moved the implied spot
    # by a few cents and broke a test whose conclusion was untouched. The
    # inference does not depend on the rate: if `current_price` were fifteen
    # minutes AHEAD of this book it would sit a fifteen-minute move away, and
    # TSLA's median fifteen-minute move that session was $0.66 against a $7.82
    # range. Anything an order of magnitude inside that is the same instant.
    fifteen_minute_move = 0.66
    assert gap < fifteen_minute_move / 10.0, (
        f"current_price is ${gap:.4f} from the book's own parity spot; a price "
        f"fifteen minutes ahead would be nearer ${fifteen_minute_move:.2f} away")


def test_cboe_declares_its_underlying_delayed_rather_than_staying_silent(snapshot):
    """The signal. A feature that is off must say so and say why."""
    assert snapshot.underlying_realtime is False
    assert snapshot.correction_available is False
    reason = snapshot.correction_unavailable_reason
    assert reason is not None
    assert "cboe_delayed" in reason
    # Not `"delayed" in reason` -- that clause cannot fail independently, since
    # the source name contains the word. The sentence has to say what is wrong.
    assert "as delayed as its own" in reason and "no live price" in reason


def test_a_source_with_no_underlying_print_says_that_instead():
    """The other unavailable case, and it must not read as the same one."""
    snap = _parse(current_price=None)
    assert snap.underlying_last is None
    assert snap.correction_available is False
    assert "publishes no underlying print" in snap.correction_unavailable_reason


def test_an_unstated_underlying_is_not_read_as_a_delayed_one():
    """Unstated is neither measurement.

    Nasdaq leaves this field alone and its print was measured real-time to a
    median $0.012, so refusing on silence would switch the correction off on the
    only source it was ever measured to help.
    """
    from tbot.data.chain import ChainSnapshot
    snap = ChainSnapshot(source="somewhere", snapshot_ts=SNAP_INGEST,
                         ingest_ts=SNAP_INGEST, spot=370.0,
                         underlying_last=370.5)
    assert snap.underlying_realtime is None
    assert snap.correction_available is True
    assert snap.correction_unavailable_reason is None


# ------------------------------------------- unknown is not zero, field by field
@pytest.mark.parametrize("value", [None, "", "--", "n/a", 0, 0.0, -5.0,
                                   float("nan"), float("inf"), [], {}])
def test_an_unusable_current_price_is_unknown_not_an_underlying_of_zero(value):
    """Every shape of missing, and the one shape that is worst.

    `freshmark._usable` records what a zero underlying costs: a book spot of
    zero against a live 370 turns a $5.00 mid into $190.00, $18,500 on one
    contract, because the move it computes is the entire price of the stock.
    """
    snap = _parse(current_price=value)
    assert snap.underlying_last is None
    assert snap.correction_available is False


def test_a_nan_current_price_is_not_a_nan_spot():
    """`float(current_price or close or 0.0)` let NaN through.

    NaN is truthy, so the fallback to `close` never fired and the snapshot
    carried `spot=nan`. Every guard written as a comparison passes a NaN.
    """
    snap = _parse(current_price=float("nan"), close=372.805)
    assert math.isfinite(snap.spot) and snap.spot == pytest.approx(372.805)
    assert snap.underlying_last is None, "close is not a print"


def test_a_missing_current_price_falls_back_to_close_for_spot_only():
    """`close` still answers "where is the stock"; it is not a last trade.

    Measured overnight at 2026-09-10 04:48:24 UTC, Cboe's `close` was 367.81 and
    its `prev_day_close` was 367.81 -- the same number -- while `current_price`
    stood at 367.2242. Reading `close` as a print copies yesterday's.
    """
    snap = _parse(current_price=None, close=366.5)
    assert snap.spot == pytest.approx(366.5)
    assert snap.underlying_last is None


@pytest.mark.parametrize("raw", [None, "", "2026-09-09", "not a time", 17,
                                 "2026-13-45T99:99:99"])
def test_an_unusable_trade_time_leaves_the_print_undated(raw):
    """A date with no time is not a moment.

    Nasdaq's line goes date-only outside the session and stamping it midnight
    produced 178 marks reporting an effective age of 0.0 seconds -- "unknown is
    not zero" broken inside the field added to carry provenance. A bare
    `2026-09-09` read as 00:00 Eastern invents sixteen hours of precision.
    """
    snap = _parse(last_trade_time=raw)
    assert snap.underlying_last_ts is None
    assert snap.underlying_last == pytest.approx(372.805), (
        "the price is still published; only its clock is unknown")


def test_a_zoned_cboe_trade_time_is_converted_not_relabelled():
    """The same trap the file `timestamp` already fell into.

    `.replace(tzinfo=)` on a stamp that already carries -04:00 rewrites the
    instant by four hours; the print would be dated 15,300 seconds old instead
    of 900 and its provenance would be wrong in the safe-looking direction.
    """
    snap = _parse(last_trade_time="2026-09-03T09:33:11-04:00")
    assert snap.underlying_last_ts == dt.datetime(
        2026, 9, 3, 13, 33, 11, tzinfo=dt.UTC)


def test_the_eastern_zone_is_the_calendars_not_a_fixed_four_hours():
    """A fixed -04:00 is right for September and wrong from November.

    A hard-coded offset would date a January print an hour early, which is the
    "guessing a zone is how sessions end up an hour wrong" rule in its own file.
    """
    import json
    payload = json.loads(_cboe_payload(last_trade_time="2026-01-15T09:33:11"))
    payload["timestamp"] = "2026-01-15 14:48:11"
    snap = parse_cboe(json.dumps(payload), ingest_ts=dt.datetime(
        2026, 1, 15, 14, 50, tzinfo=dt.UTC), asof=dt.date(2026, 1, 15))
    assert snap.underlying_last_ts == dt.datetime(
        2026, 1, 15, 14, 33, 11, tzinfo=dt.UTC), "EST is -05:00, not -04:00"


# --------------------------------------------------------- the safety property
def test_the_cboe_spot_is_the_underlying_print_even_when_close_disagrees():
    """The invariant the whole inertness argument rests on, tested where it can fail.

    The first version of this asserted `spot == underlying_last` on the real
    capture, where `close` and `current_price` are both 372.805 -- so it passed
    for the wrong reason and a mutation that read `spot` from `close` instead
    left the entire 1,505-test suite green. The two fields genuinely diverge:
    measured overnight at 2026-09-10 04:48 UTC, Cboe's `close` was 367.81 (the
    prior official close, identical to `prev_day_close`) while `current_price`
    stood at 367.2242, $0.59 apart.

    So the payload here makes them disagree by $12.81. `spot` must follow the
    print, and `close` must remain what it is: a fallback for when there is no
    print at all, never a second source of one.
    """
    snap = _parse(current_price=372.805, close=360.0)
    assert snap.underlying_last == pytest.approx(372.805)
    assert snap.spot == pytest.approx(372.805), (
        "spot must be the same read as the underlying print, not `close`")
    assert snap.spot == snap.underlying_last


def test_the_correction_is_inert_on_cboe_because_the_two_spots_are_one_number(
        chain_payload):
    """Why parsing a delayed underlying cannot hurt: there is nothing to move by.

    `spot` and `underlying_last` are the same field of the same payload, so
    freshmark's `move = live_spot - book_spot` is identically zero and its $0.25
    minimum-move guard refuses before anything else is considered.

    The real book is used, because the delta band has to be populated for the
    refusal to mean anything -- but `close` is moved $12.81 away from
    `current_price` first, so that the identity being proved is the parser's
    and not the capture's.
    """
    import copy
    import json

    from tbot.compute.freshmark import shift_marks

    payload = copy.deepcopy(chain_payload)
    payload["data"]["close"] = 360.0
    snapshot = parse_cboe(json.dumps(payload), ingest_ts=SNAP_INGEST,
                          asof=SNAP_ASOF)

    assert snapshot.spot == snapshot.underlying_last
    tradeable = [q for q in snapshot.quotable() if 0.30 <= abs(q.delta) <= 0.65]
    assert len(tradeable) > 50, "the delta band has to be populated to prove this"

    marks = shift_marks(
        tradeable, book_spot=snapshot.spot, live_spot=snapshot.underlying_last,
        book_age_s=snapshot.data_age_s,
        now=dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC),   # 11:00 ET, no warmup
        spot_disagreement=0.0)
    assert marks and all(m.basis == "recorded" for m in marks.values())
    assert all(m.shift == 0.0 for m in marks.values())


def test_a_delayed_underlying_that_did_move_is_caught_by_the_spot_veto(snapshot):
    """The second layer, for the case where the two spots are not identical.

    If a Cboe-shaped delayed print ever reached `live_spot` beside a different
    book spot, the 900 seconds of stale would show up as disagreement with the
    independent real-time quote. The $0.75 break-even veto is what stops it:
    measured, $0.50 of spot error still beats doing nothing and $1.00 is worse
    than doing nothing.

    Both halves are asserted, because a test that only shows the refusal cannot
    tell a working veto from a correction that was never going to fire.
    """
    from tbot.compute.freshmark import MAX_SPOT_DISAGREEMENT, shift_marks

    q = next(q for q in snapshot.quotable() if 0.30 <= abs(q.delta) <= 0.65)
    now = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)      # 11:00 ET
    args = dict(book_spot=370.00, live_spot=372.00,          # $2.00 of "move"
                book_age_s=900.0, now=now)

    agreeing = shift_marks([q], spot_disagreement=0.10, **args)
    assert agreeing[q.occ_symbol].basis == "shifted", (
        "the correction must be live, or the refusal below proves nothing")

    stale = shift_marks([q], spot_disagreement=2.00, **args)
    assert MAX_SPOT_DISAGREEMENT < 2.00
    assert stale[q.occ_symbol].basis == "recorded"
    assert stale[q.occ_symbol].value == pytest.approx(q.mid)


# ============================================================================
# The two readers. A flag that says "never correct against this price" is worth
# nothing while nothing reads it, and this repository has a name for that:
# "a component that is built, tested and never called is not a feature".
# ============================================================================

def test_a_midnight_stamp_is_a_date_in_disguise_and_not_a_moment():
    """`":" not in raw` refused a bare date and accepted the same date formatted.

    `2026-09-09` was refused, `2026-09-09T00:00:00` was stamped as the exact
    midnight-Eastern moment the guard exists to reject -- and midnight is the
    one instant no US equity prints at, since the session runs 04:00 to 20:00.
    The cost is the one already measured for the bare date: 178 marks reporting
    an effective age of 0.0 seconds against a print sixteen hours old.
    """
    for raw in ("2026-09-09T00:00:00", "2026-09-09T00:00:00-04:00",
                "2026-09-09 00:00:00"):
        assert _parse(last_trade_time=raw).underlying_last_ts is None, raw
    # One second either side is a real print and is kept.
    assert _parse(last_trade_time="2026-09-03T00:00:01").underlying_last_ts \
        is not None


def test_a_delayed_underlying_is_not_offered_as_a_price_to_correct_towards(
        snapshot):
    """The reader for the flag: `correction_spot`, not `underlying_last`.

    Before this, the only thing keeping Cboe's 900-second-old price out of
    `shift_marks`'s `live_spot` was that `spot` and `underlying_last` are
    assigned from one expression, so the move came out at exactly zero. That is
    safety by coincidence of two lines, and a mutation of either restores a
    correction against a price as stale as the book it corrects.
    """
    from tbot.compute.freshmark import shift_marks
    from tbot.data.chain import ChainSnapshot

    assert snapshot.underlying_last is not None
    assert snapshot.correction_spot is None, "a delayed print is not a live spot"

    # And it is refused at the point of use, not merely reported: even against
    # a book spot $2.00 away -- past the $0.25 minimum move -- nothing shifts.
    q = next(q for q in snapshot.quotable() if 0.30 <= abs(q.delta) <= 0.65)
    marks = shift_marks([q], book_spot=370.00,
                        live_spot=snapshot.correction_spot,
                        book_age_s=900.0,
                        now=dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC),
                        spot_disagreement=0.01)
    assert marks[q.occ_symbol].basis == "recorded"

    # A source that says its print is live still gets to contribute one.
    live = ChainSnapshot(source="nasdaq_chain", snapshot_ts=SNAP_INGEST,
                         ingest_ts=SNAP_INGEST, spot=370.0,
                         underlying_last=372.0, underlying_realtime=True)
    assert live.correction_spot == pytest.approx(372.0)


def test_a_delayed_print_is_not_a_liveness_clock_and_must_not_kill_the_source():
    """The stamp fix, applied to the wrong source, blanks the opening drive.

    The router reads the underlying's print time as a source-health *content*
    clock, because a constant assumed age cannot detect a frozen feed. That
    holds only for a print struck now. Cboe's shares the book's cutoff and it
    stamps no extended-hours trade at all -- its live payload at 2026-09-10
    04:48 UTC carried `last_trade_time` 2026-09-09T15:59:59 -- so from 16:00 ET
    until the delayed clock clears the open at 09:45 ET the stamp is the prior
    session's close.

    `cboe_delayed` is critical, a dead critical source pins the ladder to
    L2_DEFENSIVE, and L2 refuses `may_open`. So the bot could not open a
    position in the first fifteen minutes of the session -- which is exactly
    when Cboe wins the router, 4,704 contracts against Nasdaq's 154.
    """
    from tbot.market_calendar import ET
    from tbot.ops.health import Level, SourceHealth, Status

    snap = _parse()                      # print stamped 09:33:11 ET, delayed
    assert snap.underlying_last_ts is not None, "the stamp is still parsed"
    assert snap.liveness_ts is None, "but it measures nothing about liveness"

    at_the_open = dt.datetime(2026, 9, 4, 9, 31, tzinfo=ET)
    stamp_clock = SourceHealth("cboe_delayed", critical=True, expected_gap_s=900)
    stamp_clock.record_success(at_the_open, content_ts=snap.underlying_last_ts)
    assert stamp_clock.status(at_the_open) is Status.DEAD, (
        "the raw stamp is 86,269s old at the open -- this is the regression")
    assert not Level.L2_DEFENSIVE.may_open, (
        "and a dead critical source is what L2 is computed from")

    # What the router must record instead: no content clock from this source,
    # so its request-age fallback -- the conservative reading -- applies.
    age_clock = SourceHealth("cboe_delayed", critical=True, expected_gap_s=900)
    age_clock.record_success(
        at_the_open,
        content_ts=snap.liveness_ts or at_the_open - dt.timedelta(seconds=60))
    assert age_clock.status(at_the_open) is Status.HEALTHY


def test_a_real_time_print_is_still_a_liveness_clock():
    """The property must not switch the signal off for the source it was written for.

    Nasdaq's underlying print is stamped on 291 of 300 in-session polls and it
    moves when the vendor is alive; that is the frozen-feed detector, and a
    blanket `return None` here would delete it and restore the six-hour-old
    payload reading healthy.
    """
    from tbot.data.chain import ChainSnapshot

    ts = dt.datetime(2026, 9, 3, 13, 48, tzinfo=dt.UTC)
    for realtime in (True, None):
        snap = ChainSnapshot(source="nasdaq_chain", snapshot_ts=SNAP_INGEST,
                             ingest_ts=SNAP_INGEST, spot=370.0,
                             underlying_last=370.0, underlying_last_ts=ts,
                             underlying_realtime=realtime)
        assert snap.liveness_ts == ts, realtime
