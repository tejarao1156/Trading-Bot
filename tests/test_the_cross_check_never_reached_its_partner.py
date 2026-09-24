"""The cross-check asked a source it had already asked, and got refused by itself.

**The defect, measured on the live bot at 2026-09-19 00:18 ET.** ``/api/blockers``
reported, in one cycle::

    cboe_delayed: 4958 contracts, 93% two-sided, 73 tradeable, quality 52%
    nasdaq_chain: 2293 contracts, 100% two-sided, 73 tradeable, quality 64%
    yahoo_chain:  not asked (not due yet)

    data: "using nasdaq_chain at 64% quality (below the quality bar, used anyway)"

``ChainSelection.summary`` appends ``"; {agreement.describe()}"`` whenever an
agreement exists -- even an expired one, which says so in words. There is no
such clause, so ``selection.agreement`` was ``None`` while **both sources had
answered in that very cycle**.

Not a one-off. ``nasdaq_chain`` has won **410 of the last 410 cycles** (the
whole life of the running process, 1h47m) and the panel carried no agreement
clause on any of them. The store's 6,058 snapshots split 5,318 Nasdaq to 740
Cboe, and on every Nasdaq cycle -- 88% of the record -- the cross-check's first
partner is the source the same cycle asked first, so it cannot happen at all.

The reason is a collision between two correct behaviours:

1. ``ChainRouter.fetch`` asks every source in turn and keeps only the winner.
   The loser's snapshot -- a whole parsed book from an independent vendor,
   fetched seconds ago -- is dropped on the floor.
2. ``ChainRouter._cross_check`` then asks that same loser again, and
   ``Fetcher`` politely refuses: ``cboe_delayed`` declares
   ``min_interval_s=60`` and the cycle is 60 seconds, so the slot claimed at
   step 1 has not come round again. ``_claim_slot`` returns ``None``,
   ``fetch_chain`` raises ``SourceNotDue``, and ``_cross_check`` swallows it.

Neither half is wrong on its own. The consequence is: ``assess_data``'s
agreement term sits on its single-source default of 0.85 forever, which is
0.20 x 0.15 = **0.030 off a data score that multiplies every rating** and must
clear 0.75 to act. On the fixture below it is exactly that: 0.894 alone, 0.924
cross-checked.

**What was actually broken, and it is in the fetch layer.** ``_claim_slot``'s
own docstring already states the contract::

    A polite client that is not yet due **skips the request**; anything above
    the threshold is skipped and the caller replays what that source last
    returned, exactly as it already does for a 304.

That was true of the news path, which keeps its parsed items in ``_LAST_ITEMS``,
and false of the chain path: ``Fetcher.get`` threw the cached body away on a
not-due skip and handed back ``None``, so no caller *could* replay. The standing
rule says the same thing twice -- "honour a crawl delay by not asking, never by
waiting: skip the source and replay what it last returned", and "a conditional
request that returns 304 means unchanged, not empty".

Replaying costs the host nothing, adds no request, and re-parses the held body
at a measured 63 ms for Cboe's whole 2.1 MB / 4,720-contract book. It does not
make stale data look fresh: ``ingest_ts`` is *now*, ``snapshot_ts`` is the
payload's own stamp, so ``data_age_s`` grows every cycle a body is replayed and
the staleness gates bind on it exactly as they would on a live fetch.
"""
import datetime as dt
from dataclasses import replace

import httpx
import pytest
import respx

from tbot.compute.confidence import assess_data
from tbot.data.chain import ChainSnapshot, parse_cboe
from tbot.data.chain_router import ChainRouter, SourceNotDue, compare_snapshots
from tbot.data.fetch import Fetcher
from tbot.data.sources import CHAIN_SOURCES, fetch_chain
from tbot.ops.health import SourceRegistry

CBOE = next(s for s in CHAIN_SOURCES if s.name == "cboe_delayed")
CBOE_HOST = "cdn.cboe.com"

# The wall clock the whole cycle is run at. The fixture is a real Cboe capture
# from 2026-09-03 13:33:11 ET, so at this instant the book is 1,609 seconds old
# -- which is what makes it lose the routing to the fresher partner below, and
# therefore what makes it the source the cross-check has to reach.
T0 = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)
ASOF = dt.date(2026, 9, 3)


@pytest.fixture()
def fetcher():
    registry = SourceRegistry()
    for spec in CHAIN_SOURCES:
        registry.register(spec.name, critical=spec.critical,
                          expected_gap_s=spec.expected_gap_s)
    f = Fetcher(registry=registry, max_retries=0)
    # The real floor from the spec, applied the way app.py applies it.
    f.set_rate_limit(CBOE_HOST, CBOE.min_interval_s)
    yield f
    f.close()


def _partner_of(snap: ChainSnapshot, *, at: dt.datetime,
                age_s: float = 0.0) -> ChainSnapshot:
    """An independent vendor's book: same instrument, two cents wide, and
    ``age_s`` old as of ``at`` -- 0.0, perfectly fresh, unless a caller needs
    otherwise (see the two cross-check tests below, which do).

    Two cents rather than identical, so the comparison below is a measurement
    of two books rather than an accident of comparing one book with itself.
    """
    quotes = [replace(q, bid=q.bid + 0.02, ask=q.ask + 0.02) for q in snap.quotes]
    return replace(snap, source="partner_chain", quotes=quotes,
                   snapshot_ts=at - dt.timedelta(seconds=age_s), ingest_ts=at,
                   publisher_stamped=True, assumed_delay_s=0.0)


# --------------------------------------------------------------- the fetch layer
@respx.mock
def test_a_not_due_chain_source_replays_its_last_body_instead_of_vanishing(fetcher):
    """The 304 lesson, applied to the skip that is not a 304.

    Cboe answered once and the body is still held. Asking again inside the
    60-second floor is correctly refused -- and that must mean "nothing new",
    not "this source does not exist this cycle".
    """
    import gzip
    import pathlib

    body = gzip.decompress(
        (pathlib.Path("tests/fixtures/tsla_chain_20260903.json.gz")).read_bytes())
    route = respx.get(CBOE.url).mock(
        return_value=httpx.Response(200, content=body))

    first = fetch_chain(fetcher, CBOE, asof=ASOF, now=T0)
    assert first is not None and len(first.quotes) == 4720

    again = fetch_chain(fetcher, CBOE, asof=ASOF, now=T0 + dt.timedelta(seconds=3))
    assert again is not None, (
        "the held body was dropped, so a source that answered this minute read "
        "as a source that does not exist")
    assert len(again.quotes) == 4720
    assert len(route.calls) == 1, (
        "a replay must cost the host nothing: the whole point of not asking is "
        "not asking")


@respx.mock
def test_a_replayed_chain_body_ages_rather_than_freezing_its_staleness(fetcher):
    """Replaying is not the same as pretending. "A 200 response is not health."

    The body is re-parsed at the *current* ingest time against the payload's own
    stamp, so every replay reports the book as older than the last one did. That
    is what keeps the staleness gates -- R9's ``max_chain_staleness_s`` of 1,200
    and the router's own quality score -- binding on a replayed book exactly as
    they bind on a fetched one.
    """
    import gzip
    import pathlib

    body = gzip.decompress(
        (pathlib.Path("tests/fixtures/tsla_chain_20260903.json.gz")).read_bytes())
    respx.get(CBOE.url).mock(return_value=httpx.Response(200, content=body))

    first = fetch_chain(fetcher, CBOE, asof=ASOF, now=T0)
    later = fetch_chain(fetcher, CBOE, asof=ASOF, now=T0 + dt.timedelta(seconds=45))
    assert first is not None and later is not None
    assert later.data_age_s == pytest.approx(first.data_age_s + 45.0), (
        "a replayed book that reports the same age every cycle is a frozen feed "
        "wearing a fresh timestamp")
    assert later.data_age_s > first.data_age_s


@respx.mock
def test_a_replay_records_no_health_success_because_nothing_was_asked(fetcher):
    """A skipped host must not acquire a *history* for requests nobody made.

    The repository has already paid for the mirror image of this -- a breaker
    that was skipping Cboe still accrued two failures a cycle, three failures
    make a critical source DEAD, and a dead critical source pins the capability
    ladder at L2_DEFENSIVE whose ``may_open`` is False. A success recorded for a
    request that was never sent is the same error with the sign flipped.
    """
    import gzip
    import pathlib

    body = gzip.decompress(
        (pathlib.Path("tests/fixtures/tsla_chain_20260903.json.gz")).read_bytes())
    respx.get(CBOE.url).mock(return_value=httpx.Response(200, content=body))

    fetch_chain(fetcher, CBOE, asof=ASOF, now=T0)
    health = fetcher.registry.get("cboe_delayed")
    after_fetch = health.last_success

    fetch_chain(fetcher, CBOE, asof=ASOF, now=T0 + dt.timedelta(seconds=45))
    assert health.last_success == after_fetch, (
        "the replay told the health record a request happened")


@respx.mock
def test_a_not_due_source_with_nothing_held_is_still_not_due(fetcher):
    """Replay is only possible with something to replay.

    A first cycle that finds the host not due has no body, and the honest answer
    is still ``SourceNotDue`` -- nothing was asked and nothing is known, which is
    not a verdict on the source and must not be recorded as one.
    """
    import time as _time

    respx.get(CBOE.url).mock(return_value=httpx.Response(200, content=b"{}"))
    fetcher._last_call[CBOE_HOST] = _time.monotonic()

    with pytest.raises(SourceNotDue):
        fetch_chain(fetcher, CBOE, asof=ASOF, now=T0)


# ------------------------------------------------------- the cross-check itself
@respx.mock
def test_the_cross_check_never_reached_a_partner_the_same_cycle_had_asked(fetcher):
    """The whole defect, end to end, through the real router.

    Cboe is asked first and loses on freshness, exactly as it does live. The
    router then cross-checks the winner against it -- and before the fix the
    second request was refused by the 60-second floor the first request had just
    claimed, so ``agreement`` stayed ``None`` on every such cycle.
    """
    import gzip
    import pathlib

    body = gzip.decompress(
        (pathlib.Path("tests/fixtures/tsla_chain_20260903.json.gz")).read_bytes())
    route = respx.get(CBOE.url).mock(
        return_value=httpx.Response(200, content=body))

    # `now` is moved 359s earlier than `T0` (giving Cboe a 1,250s claim
    # instead of 1,609s) and the partner is built 1,180s old rather than
    # perfectly fresh. Both are deliberate, for two DIFFERENT gates this
    # fixture must clear at once, neither of them the subject under test:
    #
    #   * Cboe must still fail `min_quality` (0.70) on its own, with no
    #     dependence on exact tie-breaking. 1,250s is well past
    #     `assess_data`'s 1,200s freshness clamp, so its freshness term is
    #     exactly zero and its quality cannot reach 0.70 even if every other
    #     term were perfect (0.25 + 0.20 + 0.20 = 0.65 at most).
    #   * The two books' CEILING AGES must be within
    #     `CROSS_CHECK_MAX_AGE_GAP_S` (120s) of each other, design §2 (G3),
    #     or the cross-check now correctly refuses to compare them as a
    #     source disagreement -- a fresh, real-time partner against a
    #     fifteen-minutes-stale Cboe book measures the market moving, not
    #     the sources. 70s apart (1,250s vs 1,180s) clears that with room.
    #     The partner is still the strictly fresher (and so strictly
    #     higher-quality) of the two, so it still wins the selection
    #     outright.
    now = T0 - dt.timedelta(seconds=359)
    partner = _partner_of(parse_cboe(body, ingest_ts=now, asof=ASOF), at=now,
                          age_s=1_180.0)

    router = ChainRouter(fetchers=[
        ("cboe_delayed", lambda when: fetch_chain(fetcher, CBOE, asof=ASOF, now=when)),
        ("partner_chain", lambda when: partner),
    ], max_age_s=1800.0)
    # The ceiling is raised for THIS fixture only, and it is not a weakening.
    #
    # `_cross_check` refuses a partner past `max_age_s`, deliberately: comparing
    # a day-old book against a fresh one measures the hours between them, not
    # the two sources, and that error is carried forward for ten minutes. That
    # gate is correct and has its own tests.
    #
    # So the ceiling is set above both books' own age to keep the subject
    # under test the FETCH-LAYER REPLAY -- whether a not-due source hands back
    # its last body -- rather than the staleness ceiling, which is a different
    # fix with its own coverage.
    selection = router.fetch(now)

    assert selection.chosen == "partner_chain", (
        "the fixture is wrong: the fresher source must win so the stale one is "
        "the cross-check target")
    assert selection.agreement is not None, (
        "no cross-check was produced, and the partner had already answered this "
        "very cycle")
    assert selection.agreement.against == "cboe_delayed"
    assert selection.agreement.compared > 1000, (
        f"only {selection.agreement.compared} shared contracts were compared")
    assert selection.sources_agreeing == 2
    assert len(route.calls) == 1, (
        "the cross-check must reuse what the host already sent, not ask twice")


@respx.mock
def test_the_missing_cross_check_cost_three_points_of_every_rating(fetcher):
    """What it was worth, measured on this fixture rather than asserted.

    ``assess_data``'s agreement term is a fifth of the score and sits at 0.85
    with one source. A measured cross-check that agrees to 0.03% takes it to
    1.00, which is 0.20 x 0.15 = 0.030 of a number that multiplies every rating
    and must clear 0.75 for the bot to act at all.
    """
    import gzip
    import pathlib

    body = gzip.decompress(
        (pathlib.Path("tests/fixtures/tsla_chain_20260903.json.gz")).read_bytes())
    respx.get(CBOE.url).mock(return_value=httpx.Response(200, content=body))

    # See `test_the_cross_check_never_reached_a_partner_the_same_cycle_had_
    # asked` for why these two ages: Cboe must still fail `min_quality` on
    # its own (1,250s is well past `assess_data`'s 1,200s freshness clamp),
    # and the gap to the partner (70s) must clear `CROSS_CHECK_MAX_AGE_GAP_S`
    # (120s, design §2/G3) so the cross-check still compares them.
    now = T0 - dt.timedelta(seconds=359)
    partner = _partner_of(parse_cboe(body, ingest_ts=now, asof=ASOF), at=now,
                          age_s=1_180.0)
    router = ChainRouter(fetchers=[
        ("cboe_delayed", lambda when: fetch_chain(fetcher, CBOE, asof=ASOF, now=when)),
        ("partner_chain", lambda when: partner),
    ], max_age_s=1800.0)
    # The ceiling is raised for THIS fixture only, and it is not a weakening.
    #
    # `_cross_check` refuses a partner past `max_age_s`, deliberately: comparing
    # a day-old book against a fresh one measures the hours between them, not
    # the two sources, and that error is carried forward for ten minutes. That
    # gate is correct and has its own tests.
    #
    # So the ceiling is set above both books' own age to keep the subject
    # under test the FETCH-LAYER REPLAY -- whether a not-due source hands back
    # its last body -- rather than the staleness ceiling, which is a different
    # fix with its own coverage.
    selection = router.fetch(now)
    assert selection.snapshot is not None and selection.agreement is not None

    alone = assess_data(selection.snapshot)
    checked = assess_data(selection.snapshot,
                          cross_source_error=selection.agreement.error,
                          sources_agreeing=selection.sources_agreeing)
    assert alone.sources_agreeing == 1
    assert "only one source; no cross-check available" in alone.notes
    # `notes` carries provenance as well as complaints since PRD T6: the greek
    # term is measured over the tradeable band, and a coverage figure with no
    # "of what" beside it is how 350 rows get read as 4,720. So the assertion
    # is that no COMPLAINT survives the cross-check, which is what this test is
    # about; it used to be `notes == []` and that stopped meaning the same
    # thing the moment the list gained a line that is always true.
    complaints = [n for n in checked.notes if not n.startswith("greek coverage")]
    assert complaints == [], "two books agreeing to 0.03% is not a complaint"
    assert any(n.startswith("greek coverage") for n in checked.notes)
    assert checked.score - alone.score == pytest.approx(0.030, abs=0.002)

    # And the comparison is a real one rather than a book against itself.
    error, compared = compare_snapshots(selection.snapshot, partner)
    assert compared > 1000 and error is not None


def test_a_replayed_book_does_not_earn_the_source_a_health_record():
    """The replay fix said it in words and the plumbing did not carry it.

    `fetch_chain`'s not-due branch states plainly: *"Health is deliberately
    untouched on this path: a skipped host must not acquire a history, success
    or failure, for a request nobody sent."* But the replayed snapshot arrived
    at the router indistinguishable from a fetched one, so `ChainAttempt.ok`
    was True and `Application.get_chain` recorded a health SUCCESS — giving a
    host a healthy history for a request nobody sent.

    "A 200 response is not health", and a replay is not even a 200.
    """
    import dataclasses

    from tbot.data.chain_router import ChainAttempt

    assert "replayed" in {f.name for f in dataclasses.fields(ChainAttempt)}, (
        "ChainAttempt cannot express that a body was replayed")


def test_the_health_loop_treats_a_replay_like_a_skip():
    """Checked structurally: the guard that skips health must name `replayed`
    alongside `skipped`, or a replay silently becomes a success again."""
    import ast
    import pathlib

    src = pathlib.Path("src/tbot/app.py").read_text()
    tree = ast.parse(src)
    guards = [ast.unparse(n.test) for n in ast.walk(tree)
              if isinstance(n, ast.If) and "attempt.skipped" in ast.unparse(n.test)]
    assert guards, "the health loop no longer skips un-asked sources at all"
    assert any("replayed" in g for g in guards), (
        f"the health guard is {guards}; a replayed book will be recorded as a "
        "healthy answer")


def test_a_replayed_snapshot_is_marked_at_the_fetch_layer():
    """End of the chain: the mark has to start where the replay happens."""
    import dataclasses

    from tbot.data.chain import ChainSnapshot

    field = {f.name: f for f in dataclasses.fields(ChainSnapshot)}.get("replayed")
    assert field is not None, "a replayed book cannot be distinguished at all"
    assert field.default is False, (
        "the default must be False: a freshly fetched book is not a replay, and "
        "defaulting the other way would silence health for every source")
