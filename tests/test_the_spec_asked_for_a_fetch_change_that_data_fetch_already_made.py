"""A measured claim that was false, and a hand-off that asked for finished work.

The ir_tesla spec note shipped this::

    CONDITIONAL REQUESTS HALF WORK and this bot gets the half that does not:
    ... `Fetcher` prefers the ETag when it has one, so every poll pays 12 KB
    and the 60s floor costs 17.3 MB a day. Sending If-Modified-Since as well,
    or instead where an ETag keeps answering 200, would make that free; it is
    a change in `data.fetch` and is NOT made here.

`Fetcher` does not prefer the ETag. It sends **both** conditional headers
whenever it holds both -- `data.fetch` sets ``If-None-Match`` from
``entry.etag`` and ``If-Modified-Since`` from ``entry.last_modified`` in
consecutive, independent ``if`` statements. The change the note handed to the
operator was already made, before the note was written.

What the host does with them, measured against the live feed on 2026-09-21::

    baseline                       200  251,793 bytes
    If-None-Match only             200  251,793 bytes   the weak ETag is ignored
    If-Modified-Since only         304        0 bytes
    BOTH -- what this bot sends    304        0 bytes

So the operational number was wrong in the direction that matters. A poll in
production costs one request and an empty body. It does not cost 12 KB, and the
60s floor does not cost 17.3 MB a day.

**Why this is worth a test rather than an edit.** Two costs, and the smaller
one is the bandwidth. A note that says "this is broken, go and fix it in
another file" sends the next person to rewrite working code, and `data.fetch`
is shared by every source in this repository: an edit there to "fix" ir_tesla
would have been made against a claim that had never been checked. The guard
below is behavioural, so it fails if anyone ever does narrow the fetcher to one
header, and the prose guard fails if the retracted claim comes back.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import NEWS_SOURCES
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 9, 21, 2, 0, tzinfo=dt.UTC)

URL = "https://ir.tesla.com/rss.xml"
ETAG = 'W/"1789941653"'
LAST_MODIFIED = "Sun, 20 Sep 2026 22:00:53 GMT"

BODY = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Tesla Third Quarter 2026 Production and Deliveries</title>
<pubDate>Thu, 02 Oct 2026 12:51:00 GMT</pubDate>
<link>https://ir.tesla.com/press-release/tesla-q3-2026</link>
<guid>2600 at https://ir.tesla.com</guid></item>
</channel></rss>"""


@pytest.fixture()
def fetcher():
    registry = SourceRegistry()
    registry.register("ir_tesla", critical=False, expected_gap_s=5_620_053)
    f = Fetcher(registry=registry, max_retries=0)
    yield f
    f.close()


@respx.mock
def test_the_spec_asked_for_a_fetch_change_that_data_fetch_already_made(fetcher):
    """Both conditional headers go out. Neither is preferred over the other."""
    sent: list[httpx.Headers] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers)
        if request.headers.get("If-Modified-Since") == LAST_MODIFIED:
            # ir.tesla.com's measured behaviour: Last-Modified decides.
            return httpx.Response(304)
        return httpx.Response(200, content=BODY,
                              headers={"ETag": ETAG,
                                       "Last-Modified": LAST_MODIFIED})

    respx.get(URL).mock(side_effect=handler)

    first = fetcher.get(URL, source="ir_tesla", now=T0)
    assert first.status == 200 and first.body == BODY
    assert "If-None-Match" not in sent[0] and "If-Modified-Since" not in sent[0]

    second = fetcher.get(URL, source="ir_tesla", now=T0)

    assert sent[1].get("If-None-Match") == ETAG, (
        "the fetcher stopped sending If-None-Match")
    assert sent[1].get("If-Modified-Since") == LAST_MODIFIED, (
        "the fetcher sent only the ETag. ir.tesla.com ignores its own weak "
        "ETag and answers 200 with 251,793 bytes; it honours Last-Modified "
        "and answers 304 with nothing. Narrowing to one header turns every "
        "poll of a 60s source into a quarter of a megabyte.")

    assert second.status == 304 and second.body == BODY, (
        "a 304 must replay what was already held -- unchanged is not empty")


def test_the_note_no_longer_ships_the_claim_that_was_false():
    """The retracted sentence must not come back.

    Asserting on prose is usually decoration. It is not here: the defect WAS
    the prose. The code was correct the whole time and the note told the next
    reader it was broken.
    """
    note = (next(s for s in NEWS_SOURCES if s.name == "ir_tesla").note or "")

    assert "prefers the ETag" not in note
    assert "17.3 MB" not in note or "does not cost 17.3 MB" in note, (
        "the 17.3 MB/day figure is back as a cost; it was measured against a "
        "fetcher that sends only the ETag, which this one never did")
    assert "HALF WORK" not in note, (
        "the note claims conditional requests half work. Both headers are "
        "sent and the host answers 304.")
    assert "If-None-Match AND If-Modified-Since" in note, (
        "the note no longer states what the fetcher actually sends")


def test_no_source_note_hands_data_fetch_a_job_it_has_done():
    """The same mistake, stated once for every source rather than one.

    A note that tells an operator to change a shared module is a hand-off, and
    a hand-off that describes finished work is worse than none: it costs a
    reader the time to find that out, and it invites an edit to a file sixteen
    other sources depend on.
    """
    import inspect

    from tbot.data import fetch as fetch_mod

    src = inspect.getsource(fetch_mod.Fetcher.get)
    assert 'req_headers["If-None-Match"] = entry.etag' in src
    assert 'req_headers["If-Modified-Since"] = entry.last_modified' in src

    for spec in NEWS_SOURCES:
        note = spec.note or ""
        assert "Sending If-Modified-Since as well" not in note, (
            f"{spec.name}'s note asks for a change in data.fetch that "
            f"data.fetch already makes")


@pytest.mark.network
def test_the_live_host_still_answers_304_to_what_this_bot_sends():
    """The measurement, kept re-runnable. Run with ``--network``.

    This is the assertion the shipped note got backwards, so it is the one
    worth being able to re-run rather than re-read.
    """
    from tbot.data.sources import IR_TESLA_USER_AGENT

    head = {"User-Agent": IR_TESLA_USER_AGENT}
    base = httpx.get(URL, headers=head, timeout=25.0)
    assert base.status_code == 200
    etag = base.headers.get("ETag")
    last_modified = base.headers.get("Last-Modified")
    assert etag and last_modified, "the host stopped sending validators"

    both = httpx.get(URL, timeout=25.0,
                     headers={**head, "If-None-Match": etag,
                              "If-Modified-Since": last_modified})
    assert both.status_code == 304, (
        f"ir.tesla.com answered {both.status_code} to the pair of headers "
        f"this bot sends; the note's cost figure needs re-measuring")
    assert not both.content
