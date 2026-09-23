"""One bad record took every good record in the same body with it.

Nothing in the parsers isolated a record from its neighbours, and three
helpers raised types they did not catch:

* `_parse_rfc822` caught ``TypeError``/``ValueError`` from the parse and then
  called ``astimezone`` outside the ``try``. A stamp near ``datetime.max`` with
  a negative offset raises ``OverflowError`` there. A non-string raised
  ``AttributeError`` from ``str.replace``.
* `_halt_instant` caught ``ValueError``/``TypeError`` and not the
  ``OverflowError`` that ``12/31/9999 23:30`` Eastern raises converting to UTC.
* `parse_sec_submissions` tested ``form not in SEC_FORMS`` with whatever the
  column held -- a list is unhashable, ``TypeError`` -- and `_sec_items_phrase`
  called ``.split`` on the ``items`` value, ``AttributeError`` for a float.

Measured by the audit (BLIND-RUN-BCD-W2 DS-9): ``parse_sec_submissions`` with
``items = [2.02, "2.02"]`` raised ``'float' object has no attribute 'split'``,
and the same body with ``["2.02", "2.02"]`` parsed two filings. One row
discarded the other.
"""
import datetime as dt
import json

from tbot.data.sources import (
    _halt_instant,
    _parse_rfc822,
    parse_nasdaq_halts,
    parse_rss,
    parse_sec_submissions,
)

NOW = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)


# ------------------------------------------------------------- the date helpers
def test_a_stamp_at_the_end_of_time_is_unreadable_not_an_overflow():
    assert _parse_rfc822("9999-12-31T23:30:00-05:00") is None


def test_a_stamp_that_is_not_text_is_unreadable_not_an_attribute_error():
    assert _parse_rfc822(20260922) is None


def test_a_halt_at_the_end_of_time_is_unreadable_not_an_overflow():
    assert _halt_instant("12/31/9999", "23:30:00") is None


# ------------------------------------------------------------------ RSS
def test_one_malformed_record_discarded_every_good_record_in_the_feed():
    body = (b'<?xml version="1.0"?><rss version="2.0"><channel>'
            b"<item><title>Tesla bad stamp</title>"
            b"<pubDate>9999-12-31T23:30:00-05:00</pubDate><guid>a</guid></item>"
            b"<item><title>Tesla good stamp</title>"
            b"<pubDate>Fri, 18 Sep 2026 13:00:00 GMT</pubDate><guid>b</guid></item>"
            b"</channel></rss>")
    items = {i.title: i.published_ts for i in parse_rss(body, "cnbc")}
    assert items == {
        "Tesla bad stamp": None,
        "Tesla good stamp": dt.datetime(2026, 9, 18, 13, 0, tzinfo=dt.UTC),
    }


# ------------------------------------------------------------------ halts
def _halt(date: str, clock: str) -> str:
    return (f"<item><title>TSLA</title>"
            f"<ndaq:HaltDate>{date}</ndaq:HaltDate>"
            f"<ndaq:HaltTime>{clock}</ndaq:HaltTime>"
            f"<ndaq:IssueSymbol>TSLA</ndaq:IssueSymbol>"
            f"<ndaq:IssueName>Tesla, Inc. Common Stock</ndaq:IssueName>"
            f"<ndaq:ReasonCode>LUDP</ndaq:ReasonCode></item>")


def test_one_unreadable_halt_does_not_hide_a_readable_one():
    body = ('<?xml version="1.0"?><rss version="2.0" '
            'xmlns:ndaq="http://www.nasdaqtrader.com/"><channel>'
            + _halt("12/31/9999", "23:30:00")
            + _halt("09/18/2026", "10:15:00")
            + "</channel></rss>").encode()
    [item] = parse_nasdaq_halts(body, "nasdaq_halts", now=NOW)
    assert item.published_ts == dt.datetime(2026, 9, 18, 14, 15, tzinfo=dt.UTC)


# ------------------------------------------------------------------ SEC
def _sec(**columns) -> bytes:
    recent = {
        "accessionNumber": ["0001628280-26-000001", "0001628280-26-000002"],
        "form": ["8-K", "8-K"],
        "acceptanceDateTime": ["2026-09-18T12:00:00.000Z",
                               "2026-09-18T13:00:00.000Z"],
        "primaryDocument": ["a.htm", "b.htm"],
        "items": ["2.02", "2.02"],
    }
    recent.update(columns)
    return json.dumps({"cik": "1318605", "name": "Tesla, Inc.",
                       "tickers": ["TSLA"],
                       "filings": {"recent": recent}}).encode()


def test_a_numeric_items_value_did_not_discard_the_other_filing():
    items = parse_sec_submissions(_sec(items=[2.02, "2.02"]))
    assert len(items) == 2, "one float in the items column discarded both 8-Ks"
    by_id = {i.news_id.rsplit("=", 1)[1]: i.title for i in items}
    assert "Results of Operations" in by_id["0001628280-26-000002"]


def test_a_form_that_is_not_text_is_skipped_not_raised():
    items = parse_sec_submissions(_sec(form=[["8-K"], "8-K"]))
    assert [i.news_id.rsplit("=", 1)[1] for i in items] == [
        "0001628280-26-000002"]


def test_an_acceptance_stamp_that_is_not_text_is_skipped_not_raised():
    items = parse_sec_submissions(
        _sec(acceptanceDateTime=[20260918, "2026-09-18T13:00:00.000Z"]))
    assert [i.news_id.rsplit("=", 1)[1] for i in items] == [
        "0001628280-26-000002"]
