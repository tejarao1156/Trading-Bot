"""The port to data.sec.gov silently re-keyed the whole SEC archive.

``news_item.news_id`` is a TEXT PRIMARY KEY and ``news_store.record_cycle``
upserts ``ON CONFLICT(news_id)``. A parser that changes the key does not update
the rows it has written before -- it writes a second copy beside every one of
them, on the first cycle after the change, silently, for ever.

**Read out of the live store read-only on 2026-09-20**, before anything was
changed: 40 ``sec_edgar`` rows, **40 of 40** of the form

    sec_edgar:urn:tag:sec.gov,2008:accession-number=0001628280-26-049213

and all 40 referenced by a ``news_cluster_member`` row. The ported parser wrote
``sec_edgar:0001628280-26-049213``. Same filing, same acceptance instant, same
clock -- different row.

**Why no existing evidence could have caught it.** The idempotency check that
was offered for this change was "two ``run_once`` cycles produce 495
``news_item`` rows, not 990". That compares the new code against itself. Every
key-change bug passes it. The only thing that can see this is a comparison
against what is *already on disk*, which is what the constant below is: a
string copied out of the live store, not a string this test generated.

The same file guards the second half of the same rule. ``parse_nhtsa_recalls``
prefixes ``nhtsa`` rather than its spec name, which is a deliberate departure
from the shape ``schema.sql`` describes and is now written down in both places:
three specs are three QUERIES against one API, and one recall campaign must be
one row rather than three announcements of the same recall.
"""
import datetime as dt
import json
import re

from tbot.data.sources import (
    NHTSA_VEHICLES,
    parse_nhtsa_recalls,
    parse_sec_submissions,
    sec_news_id,
)

# Copied verbatim out of ~/.trading-bot/tbot.sqlite3 on 2026-09-20, read-only:
#   select news_id from news_item where source='sec_edgar' order by published_ts
#   desc limit 1;
# Its accession is byte-identical to `accessionNumber` in the JSON the parser
# now reads, verified live against data.sec.gov the same day.
KEY_ALREADY_ON_DISK = (
    "sec_edgar:urn:tag:sec.gov,2008:accession-number=0001628280-26-049213")
ACCESSION_ON_DISK = "0001628280-26-049213"

SUBMISSIONS = json.dumps({
    "cik": 1318605,
    "name": "Tesla, Inc.",
    "tickers": ["TSLA"],
    "filings": {"recent": {
        "accessionNumber": [ACCESSION_ON_DISK],
        "form": ["8-K"],
        "acceptanceDateTime": ["2026-07-22T20:35:52.000Z"],
        "primaryDocument": ["tsla-20260722.htm"],
        "items": ["2.02,9.01"],
    }},
}).encode()

RECALL = json.dumps({
    "Count": 1,
    "Message": "Results returned successfully",
    "results": [{
        "Manufacturer": "Tesla, Inc.",
        "NHTSACampaignNumber": "26V123000",
        "ReportReceivedDate": "18/09/2026",
        "Component": "STEERING",
        "Make": "TESLA",
        "Model": "MODEL Y",
        "ModelYear": "2026",
        "Summary": "A paragraph.",
    }],
}).encode()


def test_the_sec_key_is_the_one_the_store_already_holds():
    """The whole finding, in one assertion against a string from the disk."""
    items = parse_sec_submissions(SUBMISSIONS, "sec_edgar")
    assert len(items) == 1
    assert items[0].news_id == KEY_ALREADY_ON_DISK, (
        f"the parser writes {items[0].news_id!r} and the live store holds "
        f"{KEY_ALREADY_ON_DISK!r}; news_id is a PRIMARY KEY upserted ON "
        f"CONFLICT, so this adds a second copy of all 40 filings rather than "
        f"updating them")
    # The timestamp is the other half of "same filing": both must agree, and
    # agreeing on one is not agreeing on the other.
    assert items[0].published_ts == dt.datetime(
        2026, 7, 22, 20, 35, 52, tzinfo=dt.UTC)


def test_the_sec_key_still_carries_the_accession_and_nothing_invented():
    """Kept spelling, not kept magic. It must be derivable from the accession."""
    assert sec_news_id("sec_edgar", ACCESSION_ON_DISK) == KEY_ALREADY_ON_DISK
    # And it is a pure function of its two arguments -- no clock, no feed.
    assert sec_news_id("sec_edgar", "0001628280-26-000001").endswith(
        "accession-number=0001628280-26-000001")
    assert re.fullmatch(
        r"sec_edgar:urn:tag:sec\.gov,2008:accession-number=\d{10}-\d{2}-\d{6}",
        sec_news_id("sec_edgar", ACCESSION_ON_DISK))


def test_one_recall_seen_through_three_feeds_is_one_row():
    """The key is the publisher's campaign number, not the query that found it.

    All three specs are `make=tesla` against one API; a campaign that names
    several models comes back from more than one of them on the same cycle.
    """
    ids = {parse_nhtsa_recalls(RECALL, name)[0].news_id
           for name in NHTSA_VEHICLES}
    assert len(NHTSA_VEHICLES) == 3
    assert ids == {"nhtsa:26V123000"}, (
        f"three queries produced {ids}; one recall campaign must be one row, "
        f"or the dashboard reads three recalls where NHTSA announced one")


def test_the_recall_key_names_a_publisher_that_is_not_a_spec_name():
    """The departure from `source:native_id` is deliberate and written down.

    If someone "fixes" this to use the spec name, the assertion above already
    fails -- this one says why, so the next reader finds the reason rather than
    the symptom.
    """
    item = parse_nhtsa_recalls(RECALL, "nhtsa_model_y")[0]
    prefix = item.news_id.split(":", 1)[0]
    assert prefix == "nhtsa"
    assert prefix not in NHTSA_VEHICLES, (
        "the prefix must be the publisher, not one of the three vehicle "
        "queries; see schema.sql at news_item.news_id")
    # The spec that fetched it is still carried, because data.news.TIER1 and
    # RELIABILITY are keyed on the three spec names.
    assert item.source == "nhtsa_model_y"


def test_three_feeds_returning_one_campaign_produce_one_item_not_three():
    """One key, one row -- and one item in the list a person reads.

    MEASURED live 2026-09-21, the three recall feeds in one pass: 8 + 11 + 12
    = 31 items for 29 distinct campaigns, 2 of them returned by more than one
    feed. Without the collapse a cluster holding one recall reports
    ``item_count`` 2 or 3: three announcements where NHTSA made one. The scorer
    is not inflated by it -- a tier-one item forces ``C`` to 1.0 from a single
    origin however many copies there are -- but the count is read by a person.
    """
    import datetime as dt

    import httpx
    import respx

    from tbot.data.fetch import Fetcher
    from tbot.data.sources import (
        _EMPTY_STREAK,
        _LAST_ITEMS,
        _PENDING,
        _SLOTS_TAKEN,
        SourceSpec,
        fetch_news,
    )
    from tbot.ops.health import SourceRegistry

    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK, _SLOTS_TAKEN):
        store.clear()
    # Distinct hosts, so every feed answers on this stage and the collapse is
    # the only thing that can reduce the count.
    specs = [SourceSpec(name, f"https://{name}.test/recalls",
                        parse_nhtsa_recalls, expected_gap_s=19_094_400,
                        sparse=True, min_interval_s=0.0)
             for name in NHTSA_VEHICLES]
    registry = SourceRegistry()
    for spec in specs:
        registry.register(spec.name, expected_gap_s=spec.expected_gap_s,
                          sparse=True)
    fetcher = Fetcher(registry=registry, max_retries=0)
    try:
        with respx.mock:
            for spec in specs:
                respx.get(spec.url).mock(
                    return_value=httpx.Response(200, content=RECALL))
            items, _ = fetch_news(
                fetcher, specs,
                now=dt.datetime(2026, 9, 21, 14, 0, tzinfo=dt.UTC),
                stage_deadline_s=5.0)
    finally:
        fetcher.close()
        for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK, _SLOTS_TAKEN):
            store.clear()

    assert [i.news_id for i in items] == ["nhtsa:26V123000"], (
        f"three queries of one API produced {len(items)} items for one recall; "
        f"the dashboard would read that as {len(items)} recalls")
    # Deterministic, and it is the first in `enabled` order rather than
    # whichever feed answered first.
    assert items[0].source == next(iter(NHTSA_VEHICLES))
