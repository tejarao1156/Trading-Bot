"""The halt filter admitted any issue whose NAME contained "tesla".

``if symbol not in HALT_SYMBOLS and "tesla" not in name.lower()`` kept a halt
in any product named after Tesla -- the leveraged and inverse single-stock
ETFs are named exactly that way -- while `HALT_SYMBOLS` says TSLA is the only
symbol that is this bot's business. `nasdaq_halts` is in `data.news.TIER1`, so
such an item arrives with ``C = 1.0`` from a single origin: a volatility pause
in someone else's product, scored as Tesla being halted.

Measured by the audit (BLIND-RUN-BCD-W2 DS-13): ``IssueSymbol`` TSLT,
``IssueName`` "T-Rex 2X Long Tesla Daily Target ETF", reason LUDP, came back as
``nasdaq_halts:TSLT:20260922T181500``. Not verified, and stated: whether the
live feed ever names those ETFs that way. The live feed on 2026-09-23 carried 14
halts and none had "tesla" in its name, which is also the measurement that the
name clause was never needed to admit a real TSLA halt.

The symbol is the identity. A TSLA row without an ``IssueSymbol`` still falls
back to its ``<title>``, which in this feed is the bare ticker.
"""
import datetime as dt

from tbot.data.news import TIER1
from tbot.data.sources import parse_nasdaq_halts

NOW = dt.datetime(2026, 9, 22, 18, 20, tzinfo=dt.UTC)


def _feed(symbol_tag: str, title: str, name: str) -> bytes:
    return ('<?xml version="1.0"?><rss version="2.0" '
            'xmlns:ndaq="http://www.nasdaqtrader.com/"><channel>'
            f"<item><title>{title}</title>"
            "<ndaq:HaltDate>09/22/2026</ndaq:HaltDate>"
            "<ndaq:HaltTime>14:15:00</ndaq:HaltTime>"
            f"{symbol_tag}"
            f"<ndaq:IssueName>{name}</ndaq:IssueName>"
            "<ndaq:ReasonCode>LUDP</ndaq:ReasonCode></item>"
            "</channel></rss>").encode()


def test_a_leveraged_tesla_etf_pause_became_a_tier_one_tesla_halt():
    assert "nasdaq_halts" in TIER1
    for symbol, name in (("TSLT", "T-Rex 2X Long Tesla Daily Target ETF"),
                         ("TSLZ", "T-Rex 2X Inverse Tesla Daily Target ETF"),
                         ("TSLL", "Direxion Daily TSLA Bull 2X Shares Tesla")):
        body = _feed(f"<ndaq:IssueSymbol>{symbol}</ndaq:IssueSymbol>",
                     symbol, name)
        assert parse_nasdaq_halts(body, "nasdaq_halts", now=NOW) == [], (
            f"a pause in {symbol} ({name}) reached tier one as a Tesla halt")


def test_a_tsla_halt_is_still_admitted():
    """The other direction: the symbol alone admits Tesla."""
    body = _feed("<ndaq:IssueSymbol>TSLA</ndaq:IssueSymbol>", "TSLA",
                 "Tesla, Inc. Common Stock")
    [item] = parse_nasdaq_halts(body, "nasdaq_halts", now=NOW)
    assert str(item.news_id) == "nasdaq_halts:TSLA:20260922T181500"


def test_a_tsla_halt_without_an_issue_symbol_is_read_from_its_title():
    body = _feed("", "TSLA", "Tesla, Inc. Common Stock")
    [item] = parse_nasdaq_halts(body, "nasdaq_halts", now=NOW)
    assert "TSLA" in item.title
