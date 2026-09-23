"""`_parse_rfc822` gave every zone-less timestamp the UTC zone.

``parsed.replace(tzinfo=dt.UTC)`` ran on any naive result: a bare RFC-822 date,
an ISO string without an offset, an SEC ``acceptanceDateTime`` that had lost its
``Z``, and a named zone the standard library does not know (``CEST``). CLAUDE.md
section 1: *"A naive datetime is an error, not a default-to-UTC. Guessing a zone
is how sessions end up an hour wrong."* A pubDate in Eastern time without its
offset read four hours early.

**Two cases are not guesses, and removing them would have broken a live feed.**

* ``-0000`` is Universal Time by definition. RFC 5322 section 3.3, read
  2026-09-23 from rfc-editor.org: *"Though "-0000" also indicates Universal
  Time, it is used to indicate that the time was generated on a system that may
  be in a local time zone other than Universal Time."* The standard library
  returns it naive to carry that nuance; the instant is UTC.
* ``investing_com`` writes every pubDate with no zone at all -- 10 of 10 on
  2026-09-23, e.g. ``'2026-09-23 10:48:49'`` -- and its 745 rows are in the
  live store. The zone is measured, not assumed: that item's own article page
  carries ``"datePublished": "2026-09-23T10:48:49.000+00:00"``, the same wall
  time with an explicit UTC offset. Refusing every naive stamp would have
  stripped the time from every investing_com item, dropped all of them out of
  clustering and walked a working feed to DEGRADED through the empty-body path.

So a zone-less stamp is ``None`` unless the source's zone has been measured and
declared, and the declaration names its evidence.
"""
import datetime as dt
import json

from tbot.data.sources import (
    NEWS_SOURCES,
    _parse_rfc822,
    parse_rss,
    parse_sec_submissions,
    parse_stocktwits,
)

TEN = dt.datetime(2026, 9, 22, 10, 0, tzinfo=dt.UTC)


def _rss(stamp: str) -> bytes:
    return (f'<?xml version="1.0"?><rss version="2.0"><channel><item>'
            f"<title>Tesla story</title><pubDate>{stamp}</pubDate>"
            f"<link>https://example.org/a</link><guid>a</guid></item>"
            f"</channel></rss>").encode()


def test_a_timestamp_with_no_zone_was_read_as_utc():
    for naive in ("Tue, 22 Sep 2026 10:00:00",
                  "2026-09-22T10:00:00",
                  "2026-09-22 10:00:00",
                  "Tue, 22 Sep 2026 10:00:00 CEST"):
        assert _parse_rfc822(naive) is None, (
            f"{naive!r} carries no zone and was given UTC")


def test_a_zone_less_pubdate_from_an_undeclared_feed_has_no_time():
    [item] = parse_rss(_rss("Tue, 22 Sep 2026 10:00:00"), "cnbc")
    assert item.published_ts is None


def test_minus_zero_zero_zero_zero_is_utc_by_rfc_5322():
    assert _parse_rfc822("Tue, 22 Sep 2026 10:00:00 -0000") == TEN


def test_an_explicit_zone_is_still_read():
    assert _parse_rfc822("Tue, 22 Sep 2026 06:00:00 -0400") == TEN
    assert _parse_rfc822("Tue, 22 Sep 2026 10:00:00 GMT") == TEN
    assert _parse_rfc822("2026-09-22T10:00:00Z") == TEN
    assert _parse_rfc822("2026-09-22T06:00:00-04:00") == TEN


def test_investing_com_keeps_the_zone_it_was_measured_to_use():
    """The other direction: the one live feed that writes naive stamps."""
    from tbot.data.sources import NAIVE_STAMPS_ARE_UTC

    assert "investing_com" in NAIVE_STAMPS_ARE_UTC
    assert any(s.name == "investing_com" and s.parser is parse_rss
               for s in NEWS_SOURCES), (
        "the declaration is keyed by the spec name parse_rss is called with")
    [item] = parse_rss(_rss("2026-09-23 10:48:49"), "investing_com")
    assert item.published_ts == dt.datetime(2026, 9, 23, 10, 48, 49,
                                            tzinfo=dt.UTC)


def test_an_sec_acceptance_stamp_that_lost_its_z_is_not_placed_in_time():
    payload = {"cik": "1318605", "name": "Tesla, Inc.", "tickers": ["TSLA"],
               "filings": {"recent": {
                   "accessionNumber": ["0001628280-26-000001",
                                       "0001628280-26-000002"],
                   "form": ["8-K", "8-K"],
                   "acceptanceDateTime": ["2026-09-22T10:00:00.000",
                                          "2026-09-22T11:00:00.000Z"],
                   "primaryDocument": ["a.htm", "b.htm"],
                   "items": ["8.01", "8.01"]}}}
    items = parse_sec_submissions(json.dumps(payload).encode())
    assert [i.published_ts for i in items] == [
        dt.datetime(2026, 9, 22, 11, 0, tzinfo=dt.UTC)]


def test_a_stocktwits_message_without_a_zone_has_no_time():
    body = json.dumps({"messages": [
        {"id": 1, "body": "TSLA up", "created_at": "2026-09-22T10:00:00"},
        {"id": 2, "body": "TSLA down", "created_at": "2026-09-22T10:00:00Z"},
    ]}).encode()
    assert [i.published_ts for i in parse_stocktwits(body)] == [None, TEN]
