"""Two ways to wire the halt feed wrong, and both of them trade on a microcap.

``nasdaq_halts`` is tier one at reliability 1.00, so every item it produces
reaches ``C = 1.0`` from a single origin. The feed is **market-wide**: on
2026-09-20 it carried 13 halts, none of them Tesla, most of them microcaps
under T12 suspensions going back to 2019.

**Trap one: the title is a bare ticker.** Every ``<title>`` in this feed is the
halted symbol alone -- "UZX", "HCHL". Parsed by `parse_rss`, a Tesla halt
arrives titled "TSLA", which the relevance filter drops. The obvious fix is to
add the feed to `SYMBOL_SPECIFIC_SOURCES`, which exempts it from the relevance
filter -- and then every microcap pause in the file becomes a tier-one Tesla
signal at ``R x C x D`` of about 1.0.

**Trap two: the RSS timestamp is midnight.** ``pubDate`` is the halt *date* at
00:00 Eastern. The instant is in ``ndaq:HaltDate`` and ``ndaq:HaltTime``. A
10:15 halt read from ``pubDate`` is ten hours old on arrival, and against the
90-minute HALT half-life that is ``D = 0.009``: the one tier-one route that
fires inside a session by construction would have scored 0.9% and never traded.

The fixture is the live feed's exact shape, including the ``ndaq:`` namespace,
the ``HH:MM:SS.mmm`` time on some rows and ``HH:MM:SS`` on others, and the
absence of any ``<link>`` or ``<guid>`` element.
"""
import datetime as dt

import pytest

from tbot.data.news import (
    SYMBOL_SPECIFIC_SOURCES,
    TIER1,
    EventClass,
    cluster_items,
    score_cluster,
)
from tbot.data.sources import (
    NEWS_SOURCES,
    parse_nasdaq_halts,
    parse_rss,
    records_in_feed,
)

SPECS = {spec.name: spec for spec in NEWS_SOURCES}
NOW = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)   # 10:16 Eastern


def _feed(*items: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<rss version="2.0" xmlns:ndaq="http://www.nasdaqtrader.com/">'
        "<channel><title>NASDAQTrader.com</title>"
        "<description>NASDAQ Trade Halts</description>"
        f"{''.join(items)}</channel></rss>"
    ).encode()


def _item(symbol, name, date, clock, reason="T1", market="NASDAQ", resumed=""):
    return (
        f"<item><title>{symbol}</title>"
        f"<pubDate>Fri, 18 Sep 2026 04:00:00 GMT</pubDate>"
        f"<ndaq:HaltDate>{date}</ndaq:HaltDate>"
        f"<ndaq:HaltTime>{clock}</ndaq:HaltTime>"
        f"<ndaq:IssueSymbol>{symbol}</ndaq:IssueSymbol>"
        f"<ndaq:IssueName>{name}</ndaq:IssueName>"
        f"<ndaq:Market>{market}</ndaq:Market>"
        f"<ndaq:ReasonCode>{reason}</ndaq:ReasonCode>"
        f"<ndaq:ResumptionTradeTime>{resumed}</ndaq:ResumptionTradeTime>"
        f"</item>")


OTHERS = _feed(
    _item("UZX", "Linkage Global Inc Cl A Ord Sh", "09/18/2026", "19:50:00.000"),
    _item("HCHL", "Happy City Holdings Limited", "06/11/2026", "19:50:00", "T12"),
)
TSLA_HALT = _feed(
    _item("UZX", "Linkage Global Inc Cl A Ord Sh", "09/18/2026", "19:50:00.000"),
    _item("TSLA", "Tesla, Inc. Common Stock", "09/18/2026", "10:15:00", "T1"),
)


# ------------------------------------------------- trap one: the symbol filter
def test_a_halt_in_another_company_is_never_a_tesla_signal():
    assert parse_nasdaq_halts(OTHERS, "nasdaq_halts", now=NOW) == [], (
        "a microcap trading halt reached the news list from a tier-one source")


def test_the_halt_feed_is_not_exempt_from_the_relevance_filter():
    """`SYMBOL_SPECIFIC_SOURCES` is the shortcut that must stay shut."""
    assert "nasdaq_halts" in TIER1
    assert "nasdaq_halts" not in SYMBOL_SPECIFIC_SOURCES, (
        "the halt feed is market-wide; exempting it from the relevance filter "
        "makes every microcap pause a Tesla story at reliability 1.00")


def test_a_tesla_halt_survives_the_relevance_filter_on_its_own_title():
    """Which is why the exemption is not needed: the title names TSLA."""
    items = parse_nasdaq_halts(TSLA_HALT, "nasdaq_halts", now=NOW)
    assert len(items) == 1
    assert items[0].is_relevant, (
        "the synthesised title must carry the symbol, or the item is dropped "
        "and the only in-session tier-one route is silent")
    assert "TSLA" in items[0].title
    assert "news pending" in items[0].title, (
        "T1 is Nasdaq's own code for a news-pending halt and an operator "
        "should not have to look it up")


# --------------------------------------------- trap two: the halt instant
def test_a_halt_is_not_stamped_at_midnight_from_the_rss_pubdate():
    halt = parse_nasdaq_halts(TSLA_HALT, "nasdaq_halts", now=NOW)[0]
    assert halt.published_ts == dt.datetime(2026, 9, 18, 14, 15, tzinfo=dt.UTC), (
        "10:15 Eastern. Reading pubDate instead gives 04:00 UTC -- midnight "
        "Eastern -- and ten hours of decay that never happened.")

    # And prove what the shortcut would have cost, through the real scorer.
    from_rss = parse_rss(TSLA_HALT, "nasdaq_halts")
    midnight = [i for i in from_rss if i.title == "TSLA"]
    assert midnight, "the fixture must still contain what parse_rss would read"
    assert midnight[0].published_ts == dt.datetime(
        2026, 9, 18, 4, 0, tzinfo=dt.UTC)


def test_the_halt_route_clears_the_bar_and_the_midnight_reading_does_not():
    """The whole point of the second trap, priced through `score_cluster`."""
    halt = parse_nasdaq_halts(TSLA_HALT, "nasdaq_halts", now=NOW)[0]
    cluster = cluster_items([halt])[0]
    assert cluster.event_class is EventClass.HALT, (
        "the title must say 'halt' or the 90-minute clock is not applied")
    score = score_cluster(cluster, NOW, ceiling=1.0)
    assert score.r == pytest.approx(1.0)
    assert score.c == pytest.approx(1.0), "tier one, one origin"
    assert score.confidence > 0.98, (
        f"a one-minute-old halt scores {score.confidence:.4f}")

    # The same halt, stamped from pubDate as parse_rss would.
    import dataclasses
    stale = dataclasses.replace(
        halt, published_ts=dt.datetime(2026, 9, 18, 4, 0, tzinfo=dt.UTC))
    stale_score = score_cluster(cluster_items([stale])[0], NOW, ceiling=1.0)
    assert stale_score.confidence < 0.02, (
        f"the midnight reading scores {stale_score.confidence:.4f}, which is "
        f"why a URL-and-parser swap was not optional")


def test_a_future_dated_halt_is_refused_rather_than_scored():
    """The experiment that tests the Eastern assumption, rather than asserting it.

    Nasdaq documents neither HaltDate nor HaltTime with a timezone. If Eastern
    is wrong and the field is UTC, a fresh halt read as Eastern lands hours in
    the future -- which is impossible, and is refused here instead of being
    scored as the freshest news the bot has ever seen.
    """
    early = dt.datetime(2026, 9, 18, 13, 0, tzinfo=dt.UTC)      # 09:00 Eastern
    assert parse_nasdaq_halts(TSLA_HALT, "nasdaq_halts", now=early) == [], (
        "a halt an hour and a quarter in the future was accepted")


def test_a_halt_with_an_unreadable_instant_is_dropped_not_guessed():
    broken = _feed(_item("TSLA", "Tesla, Inc.", "", ""))
    assert parse_nasdaq_halts(broken, "nasdaq_halts", now=NOW) == []


def test_the_same_halt_read_twice_is_one_row():
    """Every write is idempotent on a deterministic natural key."""
    first = parse_nasdaq_halts(TSLA_HALT, "nasdaq_halts", now=NOW)[0]
    again = parse_nasdaq_halts(TSLA_HALT, "nasdaq_halts",
                               now=NOW + dt.timedelta(minutes=5))[0]
    assert first.news_id == again.news_id == "nasdaq_halts:TSLA:20260918T141500"


# ------------------------------------------- health: the filter is not the body
def test_an_empty_filter_is_not_an_empty_feed():
    """`records_in` exists so a working market-wide feed does not read DEAD.

    This parser returns nothing on nearly every poll, by design. Judging its
    health on its own output would mark the source failed on every cycle
    Tesla was not halted -- which is all of them.
    """
    assert SPECS["nasdaq_halts"].records_in is records_in_feed
    assert records_in_feed(OTHERS) == 2
    assert parse_nasdaq_halts(OTHERS, "nasdaq_halts", now=NOW) == []

    # But a body carrying nothing at all is still a failure, which is the case
    # that matters: one request in 35 on 2026-09-20 answered 200 with 212 bytes.
    assert records_in_feed(b"<html><body>Page Not Available</body></html>") == 0
    assert records_in_feed(b"") == 0
