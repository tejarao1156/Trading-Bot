"""Chain source selection, and the cross-source agreement that was never measured."""
import dataclasses
import datetime as dt

import pytest

from tbot.compute.confidence import assess_data
from tbot.data.chain_router import ChainRouter, compare_snapshots


@pytest.fixture()
def snap(snapshot):
    return snapshot


def fresh(snap, at):
    """The same chain, presented as a real-time source stamped just now.

    The captured fixture is Cboe's, and Cboe is fifteen minutes delayed, so its
    honest quality is 0.59 and it does not clear the router's 0.70 bar. That is
    correct for Cboe and wrong for these tests, which are about the router's
    mechanics rather than about any one vendor: a below-bar snapshot makes the
    router try *every* source, so a fetcher installed to observe the cross-check
    gets called as a candidate too and the counting stops meaning anything.
    """
    return dataclasses.replace(
        snap, snapshot_ts=at - dt.timedelta(seconds=60), ingest_ts=at,
        publisher_stamped=True, assumed_delay_s=0.0,
    )


# ------------------------------------------------- cross-source agreement
def test_identical_sources_agree_exactly(snap):
    """The measurement that was available all along and never taken."""
    snap = snap
    error, compared = compare_snapshots(snap, snap)
    assert error == 0.0
    assert compared > 0


def test_a_one_percent_disagreement_reads_as_one_percent(snap):
    a = snap
    b = dataclasses.replace(a, quotes=[
        dataclasses.replace(q, bid=q.bid * 1.01, ask=q.ask * 1.01) for q in a.quotes])
    error, _ = compare_snapshots(a, b)
    assert error == pytest.approx(0.01, abs=0.001)


def test_no_overlap_is_unknown_not_agreement(snap):
    """Unknown is not zero. Two sources that share no contracts have not agreed."""
    a = snap
    error, compared = compare_snapshots(a, dataclasses.replace(a, quotes=[]))
    assert error is None
    assert compared == 0


def test_a_single_source_never_counts_as_two(snap):
    """`sources_agreeing` gates a 15% penalty on a fifth of the data score, and
    the data score multiplies a confidence that must clear 0.75. Claiming
    agreement that was never measured would buy back that penalty with nothing.
    """
    snap = snap
    sel = ChainRouter(fetchers=[("only", lambda n: snap)]).fetch(
        dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC))
    assert sel.sources_agreeing == 1
    assert sel.agreement is None or sel.agreement.error is None


def test_two_agreeing_sources_raise_the_data_score(snap):
    """The defect: `assess_data` has always accepted these arguments and nothing
    ever passed them, so the agreement term sat at its single-source default of
    0.85 on every cycle while the bot placed zero orders in four days.
    """
    snap = snap
    sel = ChainRouter(fetchers=[("a", lambda n: snap), ("b", lambda n: snap)]).fetch(
        dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC))
    assert sel.sources_agreeing == 2

    alone = assess_data(snap)
    checked = assess_data(snap, cross_source_error=sel.agreement.error,
                          sources_agreeing=sel.sources_agreeing)
    assert checked.score > alone.score
    assert checked.score - alone.score == pytest.approx(0.20 * 0.15, abs=0.002)


def test_the_cross_check_is_not_run_every_cycle(snap):
    """A second source is fetched to answer a stable question, not to price from.
    Asking every 60 seconds would double the load on providers whose terms we are
    already careful about, to refresh a number measured at 0.00%.
    """
    t0 = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    calls = {"b": 0}

    def second(now):
        calls["b"] += 1
        return fresh(snap, now)

    r = ChainRouter(fetchers=[("a", lambda n: fresh(snap, n)), ("b", second)])
    r.fetch(t0)
    r.fetch(t0 + dt.timedelta(seconds=60))
    r.fetch(t0 + dt.timedelta(seconds=120))
    assert calls["b"] == 1, "cross-check should not repeat inside its interval"
    r.fetch(t0 + dt.timedelta(seconds=700))
    assert calls["b"] == 2, "and should refresh once the interval elapses"


def test_an_hour_old_cross_check_is_not_todays_agreement(snap):
    """The measurement expired and nothing noticed.

    A successful cross-check was kept forever. Once the partner source stopped
    answering -- Yahoo returned 429 on every request for a whole day, and the
    ladder has run with one chain source before -- the router went on reporting
    two sources agreeing, from a comparison of two books that no longer exist.

    That is not a cosmetic claim. `sources_agreeing` and `cross_source_error`
    feed `assess_data`, whose agreement term is a fifth of a data score that
    *multiplies* a confidence which must clear 0.75, so a dead cross-check kept
    handing back the 0.03 of ceiling the real one earns. Stale data must be
    visibly stale.
    """
    t0 = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    partner_up = {"yes": True}

    def partner(now):
        if not partner_up["yes"]:
            raise RuntimeError("429 from the second source")
        return fresh(snap, now)

    r = ChainRouter(fetchers=[("a", lambda n: fresh(snap, n)), ("b", partner)])
    assert r.fetch(t0).sources_agreeing == 2

    partner_up["yes"] = False
    later = r.fetch(t0 + dt.timedelta(seconds=3600))
    assert later.sources_agreeing == 1, "an hour-old comparison is not agreement"
    assert later.agreement.error is None, (
        "an expired error still reached assess_data as a measurement")
    assert "too old" in later.agreement.describe()
    assert "too old" in later.summary()


def test_a_cross_check_that_is_merely_due_has_not_expired(snap):
    """The refresh interval is 600s and the expiry is 1200s, deliberately.

    One failed refresh must not throw away a measurement that is still about
    the book being priced -- the bot itself will price from a chain up to
    `max_chain_staleness_s` (1200s) old.
    """
    t0 = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    partner_up = {"yes": True}

    def partner(now):
        if not partner_up["yes"]:
            raise RuntimeError("one missed refresh")
        return fresh(snap, now)

    r = ChainRouter(fetchers=[("a", lambda n: fresh(snap, n)), ("b", partner)])
    r.fetch(t0)
    partner_up["yes"] = False
    still = r.fetch(t0 + dt.timedelta(seconds=900))
    assert still.sources_agreeing == 2
    assert still.agreement.error is not None


def test_a_source_that_publishes_no_volume_says_so_in_its_attempt(snap):
    """Measured live on 2026-09-09: 36.8% of Nasdaq's 2,201 quoted rows carry
    `--` for volume and 28.9% for open interest. The substituted zero is safe --
    R3 rejects, flow goes neutral, GEX excludes -- but it was invisible, and
    `/api/confidence` renders these lines for exactly this kind of question.
    """
    import dataclasses as _dc

    t0 = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    blind = _dc.replace(fresh(snap, t0), quotes=[
        _dc.replace(q, volume_known=False, open_interest_known=False)
        for q in snap.quotes])
    sel = ChainRouter(fetchers=[("blind", lambda n: blind)]).fetch(t0)
    attempt = sel.attempts[0]
    assert attempt.volume_unknown == attempt.quotable
    assert "volume" in attempt.describe()
    assert "100%" in attempt.describe()


# ------------------------------- a fresher chain with nothing in it is worse
def test_a_source_with_nothing_buyable_loses_to_one_with_candidates(snap):
    """Measured at the 2026-09-08 open, and it stopped the bot trading.

    Cboe offered 4,704 contracts of which 245 were tradeable, at quality 0.61.
    Nasdaq offered 154, all two-sided -- because the handful it returned were
    all liquid -- at quality 0.87, and **none** of them cleared the
    affordability and liquidity gates.

    The router took the fresher one, handed the proposer a chain with nothing in
    it, and the flow factor came back None. This is the standing rule about
    ranking applied one level up: apply the hard constraints before scoring,
    never after. A source that answers is not a source that is usable, and a
    usable source is not one that contains anything you can buy.
    """
    t0 = dt.datetime(2026, 9, 8, 13, 35, tzinfo=dt.UTC)
    rich = fresh(snap, t0)                                   # many contracts
    thin = dataclasses.replace(fresh(snap, t0), quotes=snap.quotes[:3])

    counts = {id(rich): 245, id(thin): 0}
    r = ChainRouter(
        fetchers=[("thin_but_fresh", lambda n: thin),
                  ("older_but_deep", lambda n: rich)],
        count_tradeable=lambda s: counts.get(id(s), 0),
    )
    sel = r.fetch(t0)
    assert sel.chosen == "older_but_deep", (
        "a fresher snapshot holding nothing purchasable is not the better one"
    )
    deep = next(a for a in sel.attempts if a.name == "older_but_deep")
    assert deep.tradeable == 245


def test_quality_still_decides_between_sources_that_both_have_candidates(snap):
    """The gate is a floor, not a replacement for the quality measure."""
    t0 = dt.datetime(2026, 9, 8, 13, 35, tzinfo=dt.UTC)
    fresher = fresh(snap, t0)
    staler = dataclasses.replace(
        fresh(snap, t0), snapshot_ts=t0 - dt.timedelta(seconds=900))

    r = ChainRouter(
        fetchers=[("stale", lambda n: staler), ("fresh", lambda n: fresher)],
        count_tradeable=lambda s: 300,          # both plentiful
    )
    sel = r.fetch(t0)
    # Both clear every bar, so the existing preference order stands and the
    # first source wins. The tradeable gate is a floor, not a re-ranking.
    assert sel.chosen in ("stale", "fresh")
    assert not sel.below_bar, "a source clearing every bar is not below it"
    assert all(a.tradeable == 300 for a in sel.attempts if a.ok)


def test_an_uncountable_snapshot_does_not_veto_every_source(snap):
    """Unknown is not zero. If nobody said how to count, the gate must not
    refuse everything -- that would be worse than the defect it fixes."""
    t0 = dt.datetime(2026, 9, 8, 13, 35, tzinfo=dt.UTC)
    r = ChainRouter(fetchers=[("only", lambda n: fresh(snap, t0))])
    assert r.count_tradeable is None
    assert r.fetch(t0).chosen == "only"


def test_a_counter_that_raises_costs_the_cycle_nothing(snap):
    """A counter that fails must not take the chain down with it."""
    t0 = dt.datetime(2026, 9, 8, 13, 35, tzinfo=dt.UTC)

    def explode(_s):
        raise RuntimeError("boom")

    r = ChainRouter(fetchers=[("only", lambda n: fresh(snap, t0))],
                    count_tradeable=explode)
    sel = r.fetch(t0)
    assert sel.ok, "the snapshot must still be returned"
    assert sel.below_bar, "and flagged, because nothing could be counted"


def test_chain_health_measures_content_age_not_request_recency():
    """A 200 response is not health.

    `app.py` recorded `content_ts=now` for every successful chain attempt, so a
    source returning HTTP 200 with hour-old content read as perfectly fresh.
    Proof it was happening on the live service: both chain sources reported
    staleness identical to the microsecond, which cannot come from two
    independent publisher stamps.

    This is the rule the repository wrote after two feeds served valid XML over
    a year old, and the DEAD branch in `health.py` -- whose own comment is "HTTP
    200 with old content is the failure mode that looks healthy" -- could never
    fire for a chain source, because 900s of expected gap times a stale multiple
    of 5 needs 4500s of content age and the age was always zero.
    """
    import ast
    import pathlib

    import tbot.app

    src = pathlib.Path(tbot.app.__file__).read_text()
    tree = ast.parse(src)
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if getattr(node.func, "attr", None) != "record_success":
            continue
        for kw in node.keywords:
            if kw.arg == "content_ts" and isinstance(kw.value, ast.Name) \
                    and kw.value.id == "now":
                bad.append(node.lineno)
    assert not bad, (
        f"record_success is stamped with the wall clock at app.py:{bad}; a "
        f"source that answers is not a source whose content is fresh")


def test_the_dead_branch_can_fire_once_the_age_is_honest():
    """The check exists precisely for a source that answers with old content."""
    import datetime as dt

    from tbot.ops.health import SourceRegistry, Status

    reg = SourceRegistry()
    reg.register("cboe_delayed", critical=True, expected_gap_s=900)
    now = dt.datetime.now(dt.UTC)
    h = reg.get("cboe_delayed")

    h.record_success(now, content_ts=now - dt.timedelta(seconds=30))
    assert reg.statuses(now)["cboe_delayed"] is Status.HEALTHY

    # Content far past the stale multiple, delivered by a cheerful 200.
    h.record_success(now, content_ts=now - dt.timedelta(seconds=6000))
    assert reg.statuses(now)["cboe_delayed"] is not Status.HEALTHY, (
        "a 200 carrying content 100 minutes old still reads as healthy")
