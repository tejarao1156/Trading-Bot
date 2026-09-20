"""An omitted field is not a published zero, in every parser at once.

Every test here is named after a mistake, and each was proved by reinstating
that mistake and watching the named test fail.

``yahoo_chain`` wrote ``float(row.get("volume") or 0.0)`` and left
``volume_known`` at its ``True`` default, so a strike Yahoo published nothing
for was stored claiming Yahoo had published a zero. The same line did it for
``openInterest``. The tell that it was an oversight rather than a decision is
four lines above it: ``bid_size=None,  # Yahoo publishes no sizes; None, never
zero``, with a comment explaining exactly the distinction the two lines below
it were not making.

**The structural guard is the point of this file.** Three parsers write these
flags and the defect was in one of them, which is what a per-parser test can
never catch: :func:`test_no_parser_reports_an_absent_figure_as_a_published_one`
builds a row from each with one optional field removed at a time, and fails the
build rather than asking anyone to remember. Yahoo is switched off today -- its
robots.txt is a blanket disallow and the store holds zero yahoo rows -- so this
is not a live corruption; it is the one that was waiting for the source to be
turned back on.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tbot.data.chain import parse_cboe
from tbot.data.nasdaq_chain import parse_nasdaq
from tbot.data.webull_quotes import quote_from_snapshot
from tbot.data.yahoo_chain import build_quote

ASOF = dt.date(2026, 9, 18)
INGEST = dt.datetime(2026, 9, 18, 15, 0, tzinfo=dt.UTC)
SPOT = 368.23
EXPIRY = dt.date(2026, 9, 25)
EXPIRY_EPOCH = int(dt.datetime(2026, 9, 25, tzinfo=dt.UTC).timestamp())


# ------------------------------------------------------------------- yahoo
def _yahoo_row(**kw) -> dict:
    base = {
        "contractSymbol": "TSLA260925C00370000", "strike": 370.0,
        "expiration": EXPIRY_EPOCH, "bid": 9.6, "ask": 9.8, "lastPrice": 9.7,
        "volume": 19315, "openInterest": 10604, "impliedVolatility": 0.45,
    }
    base.update(kw)
    return base


def test_an_absent_yahoo_volume_was_stored_as_a_volume_yahoo_published():
    """``row.get("volume") or 0.0`` cannot tell absent from zero.

    Both distinctions matter and they are different: a strike that traded
    nothing today is a real, published zero and stays ``volume_known``; a
    strike Yahoo said nothing about is a substitution and must say so.
    """
    absent = _yahoo_row()
    del absent["volume"]
    q = build_quote(absent, spot=SPOT, asof=ASOF, right="C", now=INGEST)
    assert q is not None
    assert q.volume == 0.0, "the conservative substitution stays"
    assert q.volume_known is False, (
        "a volume Yahoo never published was stored as one it did")

    # A published zero is a measurement and keeps its flag.
    traded_nothing = build_quote(_yahoo_row(volume=0), spot=SPOT, asof=ASOF,
                                 right="C", now=INGEST)
    assert traded_nothing.volume == 0.0 and traded_nothing.volume_known is True

    # An explicit null is absent, not zero -- Yahoo sends both shapes.
    nulled = build_quote(_yahoo_row(volume=None), spot=SPOT, asof=ASOF,
                         right="C", now=INGEST)
    assert nulled.volume_known is False


def test_an_absent_yahoo_open_interest_was_stored_as_a_published_zero():
    """The same line, the same mistake, the field the liquidity gate reads."""
    absent = _yahoo_row()
    del absent["openInterest"]
    q = build_quote(absent, spot=SPOT, asof=ASOF, right="C", now=INGEST)
    assert q.open_interest == 0.0 and q.open_interest_known is False
    kept = build_quote(_yahoo_row(openInterest=0), spot=SPOT, asof=ASOF,
                       right="C", now=INGEST)
    assert kept.open_interest_known is True


def test_a_yahoo_row_with_no_implied_volatility_is_not_a_priced_zero():
    """Yahoo's implied volatility is the vendor's; its absence is not a zero.

    Without a flag the 0.0 reads, on disk a year later, as a contract the
    market priced at no volatility -- and the four greeks derived from it are
    already flagged by ``vega_known`` on exactly this branch.
    """
    absent = _yahoo_row()
    del absent["impliedVolatility"]
    q = build_quote(absent, spot=SPOT, asof=ASOF, right="C", now=INGEST)
    assert q.iv == 0.0
    assert q.iv_known is False and q.vega_known is False
    priced = build_quote(_yahoo_row(), spot=SPOT, asof=ASOF, right="C",
                         now=INGEST)
    assert priced.iv_known is True and priced.vega_known is True


def test_the_instant_yahoos_greeks_were_priced_at_is_recorded_not_assumed():
    """Four of the five numbers are ours, so the tenor used is provenance.

    Recorded rather than clamped, and the difference is stated where it is
    made: this source is off by default and the store holds no yahoo rows, so
    there is nothing to measure a correction against, and a change measured
    only in tests has not been measured.
    """
    from tbot.data.yahoo_chain import YahooChainClient

    payload = {"optionChain": {"result": [{
        "quote": {"regularMarketPrice": SPOT},
        "expirationDates": [EXPIRY_EPOCH],
        "options": [{"calls": [_yahoo_row()], "puts": []}]}]}}

    client = YahooChainClient()
    client._get = lambda symbol, epoch: payload
    snap = client.fetch("TSLA", asof=ASOF, now=INGEST)
    assert snap is not None and snap.quotes
    assert snap.greeks_source == "vendor_iv_solved_greeks"
    assert snap.greeks_solved_at == INGEST, (
        "nothing records which tenor the four derived greeks were priced at")
    assert snap.greeks_solved_at.tzinfo is not None


# ------------------------------------------------------------------ nasdaq
def _nasdaq_row(**kw) -> dict:
    base = {
        "expirygroup": "", "expiryDate": "Sep 25",
        "c_Last": "9.70", "c_Bid": "9.60", "c_Ask": "9.80",
        "c_Volume": "19315", "c_Openinterest": "10604",
        "strike": "370.00",
        "p_Last": "11.15", "p_Bid": "11.05", "p_Ask": "11.15",
        "p_Volume": "2390", "p_Openinterest": "4482",
        "drillDownURL": ("/market-activity/stocks/tsla/option-chain/"
                         "call-put-options/tsla--260925c00370000"),
    }
    base.update(kw)
    return base


def _parse_nasdaq(rows, asof=ASOF):
    payload = {"data": {"lastTrade": "LAST TRADE: $368.16 (AS OF SEP 18, 2026)",
                        "table": {"rows": rows}}}
    return parse_nasdaq(payload, symbol="TSLA", ingest_ts=INGEST, spot=SPOT,
                        asof=asof)


def test_the_expiry_year_was_guessed_while_the_vendor_published_it():
    """``expiryDate`` is "Sep 25" and the year came from a +/-180-day rule.

    The vendor states the year in the OCC contract at the tail of the same
    ``drillDownURL`` this parser already reads the root out of --
    ``tsla--260925c00370000``, whose first six digits are YYMMDD -- and all
    1,201 strike rows of the 2026-09-09 capture carry one. Two failure modes
    follow from guessing: a contract more than 180 days out is kept dated a
    year early, and one a day behind the as-of date is dropped as expired.
    """
    # A LEAP: December of NEXT year, 456 days out. The heuristic reads "Dec 17"
    # as this December, 90 days out, and would date it a whole year early.
    leap = _nasdaq_row(
        expiryDate="Dec 17",
        drillDownURL="/x/call-put-options/tsla--271217c00370000")
    snap = _parse_nasdaq([leap])
    assert snap.quotes, "the LEAP was dropped"
    assert all(q.expiry == dt.date(2027, 12, 17) for q in snap.quotes), (
        "a contract the vendor dated 2027 was stored as 2026")
    assert all(q.occ_symbol.startswith("TSLA271217") for q in snap.quotes), (
        "the OCC symbol names a contract a year away from the vendor's")

    # And the ordinary case is unchanged.
    plain = _parse_nasdaq([_nasdaq_row()])
    assert all(q.expiry == EXPIRY for q in plain.quotes)


def test_a_row_with_no_drilldown_url_still_gets_a_year_and_says_it_guessed(
        caplog):
    """A renamed vendor field must degrade, not empty the chain in silence.

    The same degraded mode the root already has, counted the same way: the
    heuristic supplies the year, and the fact that it had to is a log line
    rather than an assumption nobody can see.
    """
    import logging

    with caplog.at_level(logging.WARNING):
        snap = _parse_nasdaq([_nasdaq_row(drillDownURL=None)])
    assert len(snap.quotes) == 2
    assert all(q.expiry == EXPIRY for q in snap.quotes)
    assert "expiry year" in caplog.text


def test_a_row_that_contradicts_its_own_url_is_counted_not_settled_silently(
        caplog):
    """If a source contradicts itself, record the contradiction."""
    import logging

    with caplog.at_level(logging.WARNING):
        snap = _parse_nasdaq([_nasdaq_row(expiryDate="Sep 18")])
    assert all(q.expiry == EXPIRY for q in snap.quotes), (
        "the OCC identifier the symbol is built from must win")
    assert "drillDownURL" in caplog.text


# ------------------------------------------------- the structural guard
def _cboe_payload(row: dict) -> dict:
    return {"timestamp": "2026-09-18T11:00:00",
            "data": {"current_price": SPOT, "close": SPOT, "options": [row]}}


def _cboe_row(**kw) -> dict:
    base = {"option": "TSLA260925C00370000", "bid": 9.6, "ask": 9.8,
            "bid_size": 10, "ask_size": 12, "last_trade_price": 9.7,
            "volume": 19315, "open_interest": 10604, "iv": 0.45,
            "delta": 0.5, "gamma": 0.01, "theta": -0.4, "vega": 0.30}
    base.update(kw)
    return base


def _from_cboe(row: dict):
    snap = parse_cboe(_cboe_payload(row), ingest_ts=INGEST, asof=ASOF)
    return snap.quotes[0] if snap.quotes else None


def _from_yahoo(row: dict):
    return build_quote(row, spot=SPOT, asof=ASOF, right="C", now=INGEST)


def _from_nasdaq(row: dict):
    snap = _parse_nasdaq([row])
    return next((q for q in snap.quotes if q.right == "C"), None)


# `webull_quotes.quote_from_snapshot` is the fifth producer of these flags and
# was NOT in this list, so a reviewer's mutation of `iv_known=iv is not None`
# to a hard-wired `True` passed the whole suite. It is a parser by every test
# this file applies; it was left out because it lives under a different name.
def _webull_row(**kw) -> dict:
    base = {"symbol": "TSLA260925C00370000", "bid": 9.6, "ask": 9.8,
            "bid_size": 10, "ask_size": 12, "price": 9.7,
            "volume": 19315, "open_interest": 10604, "imp_vol": 0.45,
            "delta": 0.5, "gamma": 0.01, "theta": -0.4, "vega": 0.30}
    base.update(kw)
    return base


def _from_webull(row: dict):
    snap = quote_from_snapshot(row)
    return snap.quote if snap is not None else None


# (parser name, builder, row factory, {flag: the key to delete})
_PARSERS = [
    ("cboe", _from_cboe, _cboe_row, {
        "volume_known": "volume",
        "open_interest_known": "open_interest",
        "iv_known": "iv",
        "vega_known": "vega",
    }),
    ("yahoo", _from_yahoo, _yahoo_row, {
        "volume_known": "volume",
        "open_interest_known": "openInterest",
        "iv_known": "impliedVolatility",
        "vega_known": "impliedVolatility",
    }),
    # Nasdaq publishes neither an implied volatility nor a vega, so there is no
    # field to remove: on that parser both flags answer whether the local SOLVE
    # produced anything, which
    # `test_the_book_was_priced_at_the_instant_it_arrived` pins instead.
    ("nasdaq", _from_nasdaq, _nasdaq_row, {
        "volume_known": "c_Volume",
        "open_interest_known": "c_Openinterest",
    }),
    ("webull", _from_webull, _webull_row, {
        "volume_known": "volume",
        "open_interest_known": "open_interest",
        "iv_known": "imp_vol",
        "vega_known": "vega",
    }),
]


@pytest.mark.parametrize(
    ("parser", "flag", "key"),
    [(name, flag, key) for name, _, _, flags in _PARSERS
     for flag, key in flags.items()],
    ids=[f"{name}-{flag}" for name, _, _, flags in _PARSERS for flag in flags])
def test_no_parser_reports_an_absent_figure_as_a_published_one(
        parser, flag, key):
    """The guard. One parser had this wrong and two did not, which is the shape.

    Each parser is built from a row with one optional field removed, and the
    flag that qualifies that field must be False. It fails the build rather
    than asking anyone to remember, which is what
    ``test_every_endpoint_the_api_serves_has_a_reader_in_the_page`` does for
    the same class of defect.
    """
    build, factory = next((b, f) for name, b, f, _ in _PARSERS
                          if name == parser)
    present = build(factory())
    assert present is not None, f"{parser} could not build a complete row"
    assert getattr(present, flag) is True, (
        f"{parser} does not report {flag} even when the field is published")

    row = factory()
    del row[key]
    absent = build(row)
    assert absent is not None, (
        f"{parser} dropped the whole row when {key} was missing")
    assert getattr(absent, flag) is False, (
        f"{parser} stored an absent {key} as a figure the vendor published")


# ------------------------------- the two builders that are not parsers
def test_a_quote_rebuilt_with_no_market_data_does_not_claim_a_volatility():
    """Two constructors are not chain parsers and the guard above cannot see them.

    ``intraday_exit_replay._recorded_quote`` builds a quote from a cbbo-1m
    minute, which publishes no greeks at all, and ``webull._legs_from_row``
    rebuilds a leg from a venue order, which carries no market data whatever.
    Both already said ``volume_known=False``; both left ``iv_known`` -- and one
    of them ``vega_known`` -- riding the True default beside a NaN. A NaN that
    reads as a measurement is the same defect as a zero that does.

    This docstring used to claim it covered BOTH and the body exercised only
    the first, so deleting ``iv_known=False, vega_known=False`` from
    ``broker/webull.py`` passed the entire suite. The second half is now
    actually here, and the method is ``_legs_from_row`` -- the name in the old
    docstring did not exist either.
    """
    import math

    from tbot.research.intraday_exit_replay import _recorded_quote
    from tbot.research.opra_cache import MinuteQuote
    from tbot.research.opra_symbols import ContractIdentity

    identity = ContractIdentity.from_symbol(
        1, "TSLA260925C00370000", provenance="fixture")
    minute = MinuteQuote(instrument_id=1, minute_close=INGEST, bid=9.6,
                         ask=9.8, bid_size=10, ask_size=12,
                         last_trade_price=9.7)
    q = _recorded_quote(minute, identity)
    assert math.isnan(q.iv)
    assert q.iv_known is False and q.vega_known is False, (
        "a recorded minute with no greeks claimed a volatility it never had")

    # The second half, which the docstring claimed and the body never ran.
    from tbot.broker.webull import WebullBroker

    broker = WebullBroker(app_key="k", app_secret="s", account_id="A",
                          orders=object(), clock=lambda: INGEST)
    legs = broker._legs_from_row({"legs": [{
        "side": "BUY", "quantity": "1", "symbol": "TSLA",
        "strike_price": "370", "option_expire_date": "2026-09-25",
        "option_type": "CALL", "instrument_type": "OPTION"}]})
    assert len(legs) == 1
    rebuilt = legs[0].quote
    assert math.isnan(rebuilt.iv) and math.isnan(rebuilt.vega)
    assert rebuilt.iv_known is False and rebuilt.vega_known is False, (
        "a leg rebuilt from a venue order, which carries no market data at "
        "all, claimed a volatility and a vega the venue never sent")
    assert rebuilt.volume_known is False and rebuilt.open_interest_known is False
