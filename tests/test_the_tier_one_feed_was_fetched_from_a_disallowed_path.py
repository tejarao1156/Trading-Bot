"""The one working tier-one feed was a standing terms-of-service violation.

``sec.gov/robots.txt`` line 85 reads ``Disallow: /cgi-bin`` (fetched live
2026-09-20). ``NEWS_SOURCES`` fetched
``https://www.sec.gov/cgi-bin/browse-edgar?...&output=atom`` every cycle.

The replacement is ``https://data.sec.gov/submissions/CIK0001318605.json``,
which serves no robots.txt at all (404, same day), and whose own host the SEC
documents as the machine-readable path. The same robots.txt carries
``Allow: /Archives/edgar/data``, which is where the article URLs this parser
assembles point.

**The trap in the fix is that it looks like a URL swap and is not.**
``parse_rss`` is ``ET.fromstring`` over RSS or Atom; the submissions endpoint is
columnar JSON. Changing only the URL leaves a parser that returns zero items,
so the single tier-one feed that actually worked would have gone silent while
every status check stayed green -- and with the 200-is-not-health rule in place
it would have gone silent *and* read DEAD, on a source whose absence pins the
news score at the floor.

The payload below is the shape of the live one, trimmed: the real response is
162,409 bytes and 1,003 filings, and the columnar layout, the ``Z``-suffixed
``acceptanceDateTime`` and the field names are copied from it exactly.
"""
import datetime as dt

import pytest

from tbot.data.news import TIER1, cluster_items, score_cluster
from tbot.data.sources import (
    NEWS_SOURCES,
    SEC_FORMS,
    SEC_RECENT_FILINGS,
    parse_rss,
    parse_sec_submissions,
    sec_news_id,
)

SPECS = {spec.name: spec for spec in NEWS_SOURCES}

SUBMISSIONS = b"""{
 "cik":"0001318605","name":"Tesla, Inc.","tickers":["TSLA"],
 "exchanges":["Nasdaq"],
 "filings":{"recent":{
  "accessionNumber":["0001628280-26-049213","0001628280-26-049270"],
  "filingDate":["2026-07-22","2026-07-23"],
  "reportDate":["2026-07-22","2026-06-30"],
  "acceptanceDateTime":["2026-07-22T20:35:52.000Z","2026-07-23T01:02:31.000Z"],
  "form":["8-K","10-Q"],
  "items":["2.02,9.01",""],
  "primaryDocument":["tsla-20260722.htm","tsla-20260630.htm"],
  "primaryDocDescription":["8-K","10-Q"]}}}"""


def test_no_source_is_fetched_from_a_robots_disallowed_sec_path():
    """`Disallow: /cgi-bin`, and this repo respects terms of service."""
    offenders = [s.name for s in NEWS_SOURCES
                 if s.enabled and "sec.gov/cgi-bin" in s.url]
    assert not offenders, (
        f"{offenders} fetch sec.gov/cgi-bin, which sec.gov/robots.txt "
        f"disallows. data.sec.gov/submissions is the permitted path.")


def test_the_sec_feed_is_not_read_by_the_rss_parser():
    """A URL-only change would have zeroed the only working tier-one feed."""
    assert "sec_edgar" in TIER1
    spec = SPECS["sec_edgar"]
    assert spec.url.startswith("https://data.sec.gov/submissions/")
    assert spec.parser is parse_sec_submissions, (
        "the submissions endpoint is JSON; `parse_rss` returns nothing from it")

    # Proved rather than asserted: the old parser really does read nothing here.
    assert parse_rss(SUBMISSIONS, "sec_edgar") == []
    assert len(parse_sec_submissions(SUBMISSIONS, "sec_edgar")) == 2


def test_the_sec_user_agent_is_declared_but_carries_no_contact():
    """sec.gov asks automated tools to declare a contact; CLAUDE.md forbids it.

    The rule outranks the request: no personal identifier in any outbound
    request. The header names the product, data.sec.gov answered it with 200 on
    2026-10-03, and if it ever refuses the source degrades visibly.
    """
    agent = SPECS["sec_edgar"].headers.get("User-Agent", "")
    assert "TSLA-PaperBot" in agent, "an undeclared tool is blocked by sec.gov"
    assert "@" not in agent, "a contact address is an identity (CLAUDE.md)"


def test_the_filing_instant_is_acceptance_and_survives_the_port():
    """The Atom feed and the JSON agree, so the store stays on one clock.

    Accession 0001628280-26-049213 is ``2026-07-22T20:35:52+00:00`` in the 40
    rows already on disk, written by the Atom parser, and must be the same
    instant here or the archive and the new rows describe different moments.

    The KEY is the other half of "the same row", and this file asserted the
    wrong one until 2026-09-20 -- see
    tests/test_a_ported_parser_changed_the_natural_key_of_every_row.py, which
    is where that mistake is written down and guarded.
    """
    by_id = {i.news_id: i for i in parse_sec_submissions(SUBMISSIONS)}
    filing = by_id[sec_news_id("sec_edgar", "0001628280-26-049213")]
    assert filing.published_ts == dt.datetime(
        2026, 7, 22, 20, 35, 52, tzinfo=dt.UTC)
    assert filing.published_ts.tzinfo is not None, "a naive datetime is an error"
    assert filing.ts_kind == "accepted"


def _eight_k():
    """The 8-K, by accession. `[0]` is the 10-Q: the list is newest first."""
    return next(i for i in parse_sec_submissions(SUBMISSIONS)
                if i.news_id.endswith("0001628280-26-049213"))


def test_the_filing_url_is_assembled_onto_the_allowed_archives_path():
    filing = _eight_k()
    assert filing.url == (
        "https://www.sec.gov/Archives/edgar/data/1318605/"
        "000162828026049213/tsla-20260722.htm"), (
        "the accession number loses its dashes in an Archives path, and the "
        "CIK loses its leading zeros")
    assert "/cgi-bin" not in filing.url


def test_a_filing_with_no_acceptance_time_is_dropped_not_stamped_now():
    """Missing data must never become invented data.

    Stamping an unreadable acceptance time with the current instant would make
    every archive filing look like it had just been filed, and the archive is
    the whole payload.
    """
    broken = SUBMISSIONS.replace(b'"2026-07-22T20:35:52.000Z"', b'""')
    items = parse_sec_submissions(broken)
    assert [i.news_id for i in items] == [
        sec_news_id("sec_edgar", "0001628280-26-049270")]


def test_a_fresh_filing_still_clears_the_bar_through_the_new_parser():
    """End to end on the real scorer: the route the port exists to protect."""
    now = dt.datetime(2026, 7, 22, 20, 45, tzinfo=dt.UTC)
    filing = _eight_k()
    clusters = cluster_items([filing])
    assert len(clusters) == 1, (
        "the synthesised title was dropped by the relevance filter")
    score = score_cluster(clusters[0], now, ceiling=1.0)
    assert score.r == pytest.approx(1.0)
    assert score.c == pytest.approx(1.0), "tier one, from a single origin"
    assert score.confidence > 0.85, (
        f"the only route to the acting bar scores {score.confidence:.4f}")


def test_the_archive_is_bounded_by_a_count_not_by_a_date():
    """A date window would walk a healthy tier-one source to DEAD.

    Tesla's p90 gap between these forms is 63.5 days and the longest measured
    is 73.9, so "the last 90 days" returns nothing during an ordinary quiet
    spell -- and an empty parse is now a health failure.
    """
    assert SEC_RECENT_FILINGS == 40
    many = SUBMISSIONS.replace(
        b'"accessionNumber":["0001628280-26-049213","0001628280-26-049270"]',
        b'"accessionNumber":[' + b",".join(
            b'"0001628280-26-%06d"' % n for n in range(100)) + b"]")
    many = many.replace(
        b'"acceptanceDateTime":["2026-07-22T20:35:52.000Z",'
        b'"2026-07-23T01:02:31.000Z"]',
        b'"acceptanceDateTime":[' + b",".join(
            b'"2026-07-22T20:%02d:00.000Z"' % (n % 60) for n in range(100))
        + b"]")
    many = many.replace(b'"form":["8-K","10-Q"]',
                        b'"form":[' + b",".join([b'"8-K"'] * 100) + b"]")
    parsed = parse_sec_submissions(many)
    assert len(parsed) == SEC_RECENT_FILINGS, (
        "an unbounded archive writes a single-item cluster per historical "
        "filing on every cycle for ever")
    assert parsed == sorted(parsed, key=lambda i: i.published_ts, reverse=True)


def test_the_form_allowlist_is_still_the_registrants_own_reports():
    assert set(SEC_FORMS) == {"8-K", "10-Q", "10-K", "10-K/A"}
