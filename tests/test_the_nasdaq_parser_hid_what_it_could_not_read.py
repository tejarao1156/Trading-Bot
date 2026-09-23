"""Five ways ``nasdaq_chain`` hid a fact it had been handed. W2-4, 2026-09-23.

Each test is named after the mistake and was watched failing on the code before
the fix, then failing again with the defect reinstated.

* A published zero bid, and a crossed quote, were dropped before the snapshot
  was built, so ``quotable()`` equalled ``quotes`` by construction. Read-only
  on the recorded book at 2026-09-23T11:08Z: **0 of 1,544,847** Nasdaq rows
  carry a bid of zero or a crossed quote, against Cboe, whose parser keeps
  them and is measured on them. The router's ``quotable_share`` and
  ``assess_data``'s two-sided term therefore always read 100% for Nasdaq -- the
  usability metric defined away -- and a held contract whose Nasdaq bid went to
  zero vanished from the book, so ``get_marks`` back-filled a stale mid from an
  older snapshot instead of seeing that nobody is bidding.
* ``c_Last = '--'`` (never traded) was stored as the quoted mid. Same instant:
  **122,840 of 1,544,847** recorded Nasdaq rows (7.95%) carry a ``last``
  exactly equal to their mid -- an upper bound on the substitution, since a
  real trade can print at the mid.
* ``_num`` returned ``nan`` and ``inf``, which reached ``volume`` and
  ``open_interest`` with the ``*_known`` flags True and put ``inf`` open
  interest through ``usable_for_gex``.
* ``data.totalRecord`` was never read, so a book cut off at the request's
  ``limit`` parsed as though it were whole.
* A 200 whose JSON body is not an object raised ``AttributeError`` out of a
  ``fetch`` documented as never raising.

Nothing here reaches a network: every fetch goes through ``httpx.MockTransport``
with the module's import-time flag patched, exactly as
``test_the_book_was_priced_at_the_instant_it_arrived.nasdaq_armed`` does.
"""

from __future__ import annotations

import datetime as dt
import logging
import math

import httpx
import pytest

from tbot.data import nasdaq_chain
from tbot.data.nasdaq_chain import NasdaqChainClient, parse_nasdaq

ASOF = dt.date(2026, 9, 9)
INGEST = dt.datetime(2026, 9, 9, 15, 0, tzinfo=dt.UTC)     # 11:00 ET, in session
SPOT = 368.16
LAST_TRADE = "LAST TRADE: $368.16 (AS OF SEP 9, 2026 10:45 AM ET)"


def _row(**kw) -> dict:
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


def _payload(rows, *, total=None) -> dict:
    data = {"lastTrade": LAST_TRADE, "table": {"rows": rows}}
    data["totalRecord"] = len(rows) if total is None else total
    return {"data": data}


def _parse(rows, **kw):
    return parse_nasdaq(_payload(rows, **kw), symbol="TSLA", ingest_ts=INGEST,
                        spot=SPOT, asof=ASOF, r=0.04)


def _by_right(snap):
    return {q.right: q for q in snap.quotes}


@pytest.fixture
def armed(monkeypatch):
    monkeypatch.setattr(nasdaq_chain, "_ARMED_AT_IMPORT", True)


def _fetch(body, *, json_body: bool = True):
    def handler(request: httpx.Request) -> httpx.Response:
        if json_body:
            return httpx.Response(200, json=body)
        return httpx.Response(200, content=body,
                              headers={"content-type": "application/json"})

    client = NasdaqChainClient(
        client=httpx.Client(transport=httpx.MockTransport(handler)))
    try:
        return client.fetch("TSLA", spot=SPOT, asof=ASOF, ingest_ts=INGEST)
    finally:
        client.close()


# ------------------------------------------------------------ finding 20
def test_a_zero_bid_nasdaq_contract_was_dropped_so_the_book_always_read_fully_two_sided():
    """The vendor published a bid of zero; the parser threw the row away.

    Kept now, exactly as ``parse_cboe`` keeps it: the published prices stand,
    ``mid`` is ``None`` so nothing can price off it, and ``quotable()`` counts
    it against the book instead of never seeing it.

    The put is the **300 strike, out of the money** against a 368.16 spot. An
    earlier revision used the 370 put, which is in the money: a phantom mid of
    0.025 sits below its intrinsic value, ``implied_vol`` refuses it, and the
    no-volatility checks passed whether or not ``_build`` solved from a mid
    that does not exist. Out of the money, 0.025 is solvable, so those checks
    now fail if the phantom mid is ever computed.
    """
    snap = _parse([_row(strike="300.00", c_Bid="68.00", c_Ask="69.00",
                        c_Last="68.50", p_Bid="0.00", p_Ask="0.05",
                        p_Last="0.03")])
    rights = _by_right(snap)
    assert set(rights) == {"C", "P"}, (
        "a published zero bid was dropped, so quotable() equals quotes by "
        "construction and the two-sided share cannot fall below 100%")
    put = rights["P"]
    assert put.strike == 300.0 and put.strike < SPOT, "the put must be OTM"
    assert (put.bid, put.ask) == (0.0, 0.05)
    assert put.mid is None, "a zero bid must never produce a price"
    assert len(snap.quotable()) == 1 and len(snap.quotes) == 2

    # Nothing was solved from a mid that does not exist, and the flags say so
    # rather than letting a zero read as a market-priced volatility.
    assert put.iv == 0.0 and put.iv_known is False, (
        "an implied volatility was solved from the phantom mid of a zero bid")
    assert put.vega_known is False
    assert put.delta == 0.0 and put.gamma == 0.0 and put.vega == 0.0
    # Excluded from everything that prices. Open interest is published and
    # positive, so it is the zero gamma, not a missing OI, that excludes it.
    assert put.open_interest > 0
    assert put not in snap.usable_for_gex(), (
        "an invented gamma from a zero-bid row entered the GEX sums")
    assert put not in snap.usable_for_repricing()


def test_a_held_contract_nobody_bids_for_vanished_from_the_nasdaq_book():
    """``get_marks`` tells "not carried" from "carried and nobody bids".

    It does so with ``occ in {q.occ_symbol for q in snap.quotes}``. A row that
    never reached ``quotes`` read as "not carried", and a stale mid from an
    older snapshot was resurrected for a position the chosen book says is
    unsellable.
    """
    snap = _parse([_row(c_Bid="0.00", c_Ask="0.10")])
    carried = {q.occ_symbol for q in snap.quotes}
    assert "TSLA260918C00370000" in carried
    assert _by_right(snap)["C"].mid is None


def test_a_crossed_nasdaq_quote_was_dropped_instead_of_counted_against_the_book():
    """A crossed pair is a published quote: kept, counted, and never solved.

    9.90/9.80 has a midpoint of 9.85 that the 370 call would happily solve to
    a volatility, so the checks below fail if ``_build`` ever computes a mid
    without the ``ask >= bid`` test -- an invented gamma would then reach
    ``usable_for_gex`` and the recorded book.
    """
    snap = _parse([_row(c_Bid="9.90", c_Ask="9.80")])
    call = _by_right(snap).get("C")
    assert call is not None, "a crossed quote vanished instead of being measured"
    assert (call.bid, call.ask) == (9.90, 9.80)
    assert call.mid is None
    assert len(snap.quotable()) == 1

    assert call.iv == 0.0 and call.iv_known is False, (
        "an implied volatility was solved from the mid of a crossed quote")
    assert call.vega_known is False
    assert call.delta == 0.0 and call.gamma == 0.0 and call.vega == 0.0
    assert call.open_interest > 0
    assert call not in snap.usable_for_gex(), (
        "an invented gamma from a crossed row entered the GEX sums")
    assert call not in snap.usable_for_repricing()
    # The put on the same strike row is two-sided and priced exactly as before.
    put = _by_right(snap)["P"]
    assert put.iv_known and put.gamma > 0 and put in snap.usable_for_gex()


def test_a_two_sided_nasdaq_row_is_priced_exactly_as_before():
    """Requirement zero: keeping the one-sided rows moves nothing on the others."""
    snap = _parse([_row()])
    assert len(snap.quotes) == 2 and len(snap.quotable()) == 2
    for q in snap.quotes:
        assert q.iv_known and q.iv > 0
        assert q.gamma > 0 and q.vega_known
    call = _by_right(snap)["C"]
    assert (call.bid, call.ask, call.last) == (9.60, 9.80, 9.70)


def test_an_unpublished_nasdaq_side_is_still_not_read_as_a_zero_bid():
    """The other direction. ``--`` is unknown, and unknown is not zero.

    A published ``0.00`` is a measurement -- nobody is bidding. A ``--`` is the
    absence of one, and inventing a zero bid for it would be the mistake this
    repository's first rule exists for. Those rows stay dropped, as
    ``test_chain.test_nasdaq_one_sided_row_is_dropped_rather_than_priced`` pins.
    """
    snap = _parse([_row(p_Bid="--", c_Ask="--")])
    assert snap.quotes == []


def test_a_nasdaq_book_with_nothing_two_sided_is_still_refused_as_no_data(armed):
    """``fetch`` used ``not snap.quotes`` as its "no data" test.

    With zero-bid rows now kept, that test would pass a book in which nothing
    can be priced. It is judged on ``quotable()`` so the router sees the same
    "no data" it always did, and a mixed book still comes through whole.
    """
    dead = [_row(c_Bid="0.00", c_Ask="0.05", p_Bid="0.00", p_Ask="0.05")]
    assert _fetch(_payload(dead)) is None

    live = [_row(strike=f"{k:.2f}",
                 drillDownURL=f"/x/call-put-options/tsla--260918c{int(k * 1000):08d}")
            for k in (365.0, 370.0)]
    live.append(_row(strike="500.00", c_Bid="0.00", c_Ask="0.02",
                     drillDownURL="/x/call-put-options/tsla--260918c00500000"))
    snap = _fetch(_payload(live))
    assert snap is not None
    assert len(snap.quotes) == 6 and len(snap.quotable()) == 5


# ------------------------------------------------------------ finding 21
def test_an_untraded_nasdaq_contract_recorded_its_quoted_mid_as_a_traded_last():
    """``--`` for last means no trade. The mid is a quote, not a print.

    ``option_book`` writes ``last`` to the research record, where Cboe and Yahoo
    store 0.0 for the same absence. Storing the mid made a modelled price read
    as a recorded one, on up to 7.95% of the recorded Nasdaq rows.
    """
    snap = _parse([_row(c_Last="--")])
    call = _by_right(snap)["C"]
    assert call.mid == pytest.approx(9.70)
    assert call.last == 0.0, "the quoted mid was stored as a traded last price"
    # The published figure is untouched.
    assert _by_right(snap)["P"].last == 11.15


# ------------------------------------------------------------ finding 22
@pytest.mark.parametrize("bad", ["NaN", "nan", "inf", "Infinity", "-inf",
                                 float("nan"), float("inf")])
def test_a_nan_or_infinite_nasdaq_figure_was_recorded_as_a_known_volume_and_open_interest(bad):
    snap = _parse([_row(c_Volume=bad, c_Openinterest=bad)])
    call = _by_right(snap)["C"]
    assert math.isfinite(call.volume) and math.isfinite(call.open_interest)
    assert call.volume_known is False, "a NaN was recorded as a published volume"
    assert call.open_interest_known is False
    assert call not in snap.usable_for_gex(), (
        "infinite open interest passed the GEX filter")
    # The put on the same row was published properly and is unaffected.
    put = _by_right(snap)["P"]
    assert put.volume == 2390.0 and put.volume_known


def test_a_non_finite_nasdaq_bid_is_unpublished_and_a_formatted_figure_still_reads():
    snap = _parse([_row(c_Bid="NaN", p_Volume="1,234", p_Openinterest="$4,482")])
    assert set(_by_right(snap)) == {"P"}
    put = _by_right(snap)["P"]
    assert put.volume == 1234.0 and put.volume_known
    assert put.open_interest == 4482.0 and put.open_interest_known


# ------------------------------------------------------------ finding 23
def test_a_truncated_nasdaq_book_was_parsed_as_if_it_were_whole(caplog):
    """``totalRecord`` counts every row, headers included.

    ``docs/research/free-us-option-chain-data-sources...md`` item 14: "totalRecord
    2352 rows = 2331 strike rows + 21 expiry-group header rows". So it compares
    directly with ``len(rows)``, and fewer rows than it says means the request's
    ``limit`` cut the book.
    """
    with caplog.at_level(logging.WARNING, logger=nasdaq_chain.log.name):
        snap = _parse([_row()], total=5000)
    assert snap.quotes, "a partial book is still a book; it is not refused"
    assert any("5000" in r.getMessage() and "truncat" in r.getMessage()
               for r in caplog.records), "a truncated book parsed silently"


@pytest.mark.parametrize("total", [1, 2, None, "--", "garbage"])
def test_a_whole_nasdaq_book_raises_no_truncation_warning(caplog, total):
    header = {"expirygroup": "September 18, 2026", "expiryDate": None,
              "strike": None, "drillDownURL": None}
    payload = _payload([header, _row()])
    if total is None:
        del payload["data"]["totalRecord"]
    elif total != 2:
        payload["data"]["totalRecord"] = total
    with caplog.at_level(logging.WARNING, logger=nasdaq_chain.log.name):
        parse_nasdaq(payload, symbol="TSLA", ingest_ts=INGEST, spot=SPOT,
                     asof=ASOF, r=0.04)
    assert not any("truncat" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------------ finding 24
@pytest.mark.parametrize("body", [b"null", b"[]", b'"x"', b"1", b"true"])
def test_a_nasdaq_200_whose_body_is_not_an_object_raised_from_a_fetch_that_never_raises(
        armed, body):
    assert _fetch(body, json_body=False) is None


@pytest.mark.parametrize("payload", [
    {"data": []},
    {"data": "x"},
    {"data": {"table": []}},
    {"data": {"table": {"rows": {}}}},
    {"data": {"table": {"rows": "x"}}},
    {"data": {"table": {"rows": [None, 3, "row"]}}},
])
def test_a_nasdaq_payload_of_the_wrong_shape_is_no_data_rather_than_a_traceback(
        armed, payload):
    assert _fetch(payload) is None
    snap = parse_nasdaq(payload, symbol="TSLA", ingest_ts=INGEST, spot=SPOT,
                        asof=ASOF, r=0.04)
    assert snap.quotes == []
