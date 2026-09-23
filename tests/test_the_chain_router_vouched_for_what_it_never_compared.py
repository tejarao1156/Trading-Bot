"""Five ways the chain router said more than it had measured, or spent more than it had.

Found by the W2 blind audit (survivors 16, 17, 18, 19 and 30) and each one
reproduced before it was fixed. Every test is named after the mistake.

    16  the cross-check asked partners with no deadline, so one hung partner
        brought back the 139-second chain fetch the 12s budget exists to stop
    17  an Agreement measured between two OTHER books was reported for whichever
        source was chosen next -- "using yahoo; nasdaq agrees to 0.00%"
    18  a median over ONE shared contract became sources_agreeing = 2
    19  the ceiling read 900s on a Nasdaq book R9 refuses as 17.6 hours old
    30  every SourceNotDue read "not due yet", including "switched off:
        robots.txt" and "breaker open" -- measured live on /api/blockers

All five are latent while Cboe is the only armed chain source, and every one
arms itself the moment TBOT_ALLOW_NASDAQ does. That is why they are fixed now.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import time

import pytest

from tbot.data.chain import ChainSnapshot
from tbot.data.chain_router import ChainRouter, SourceNotDue, compare_snapshots
from tbot.market_calendar import ET

T0 = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)       # 11:00 ET, in session


def fresh(snap: ChainSnapshot, at: dt.datetime, *, source: str | None = None,
          scale: float = 1.0) -> ChainSnapshot:
    """The captured book, presented as a publisher-stamped one a minute old.

    Stamped so it clears the router's quality bar: a below-bar snapshot makes
    the router try every source as a CANDIDATE, and then a fetcher installed to
    observe the cross-check is counted for the wrong reason.
    """
    quotes = snap.quotes if scale == 1.0 else [
        dataclasses.replace(q, bid=q.bid * scale, ask=q.ask * scale)
        for q in snap.quotes]
    return dataclasses.replace(
        snap, source=source or snap.source, quotes=quotes,
        snapshot_ts=at - dt.timedelta(seconds=60), ingest_ts=at,
        publisher_stamped=True, assumed_delay_s=0.0)


def _comparable(snap: ChainSnapshot) -> list:
    """Rows compare_snapshots will actually compare: two-sided, mid >= $0.20."""
    return [q for q in snap.quotable() if q.mid is not None and q.mid >= 0.20]


# ============================================================ 16: the deadline
def test_the_cross_check_asked_a_partner_after_the_router_was_out_of_time(snapshot):
    """The fetch loop checked ``deadline_s`` before every source; the cross-check,
    run after it inside the same ``fetch``, checked nothing.

    So a cycle whose winning source had already spent the whole 12s budget went
    on to ask a partner anyway, and that partner ran to its own client timeout
    -- Nasdaq's is 40s. A failed cross-check leaves no agreement, so the cost
    repeated every cycle.

    This is the SLOW-winner half only: the budget is already spent when the
    cross-check starts. Triage's own measurement (deadline 0.1s, router.fetch
    0.50s) was taken with a FAST winner, where a check-before-asking cannot
    bind because nothing has been spent yet; that case is
    ``test_a_hung_partner_was_asked_again_on_every_cycle`` below.
    """
    asked: list[str] = []

    def slow_winner(now):
        time.sleep(0.15)
        return fresh(snapshot, now)

    def partner(now):
        asked.append("partner")
        return fresh(snapshot, now)

    router = ChainRouter(fetchers=[("winner", slow_winner), ("partner", partner)],
                         deadline_s=0.10)
    sel = router.fetch(T0)
    assert sel.chosen == "winner", "the fixture no longer clears the bar"
    assert asked == [], (
        "the cross-check asked a partner after the router's budget was spent")


def test_one_slow_partner_let_the_cross_check_ask_the_next_one_too(snapshot):
    """The loop inside the cross-check is the same shape as the fetch loop: a
    partner that hangs must stop the partners after it, not only the first."""
    asked: list[str] = []

    def hung(now):
        asked.append("hung")
        time.sleep(0.20)
        return None

    def after(now):
        asked.append("after")
        return fresh(snapshot, now)

    router = ChainRouter(
        fetchers=[("winner", lambda n: fresh(snapshot, n)),
                  ("hung", hung), ("after", after)],
        deadline_s=0.10)
    router.fetch(T0)
    assert asked == ["hung"], f"partners asked past the deadline: {asked}"

    # The first cycle's overrun is one partner call and no more: nothing in
    # this module can cut a fetcher off mid-request (the fetchers take no
    # timeout, and abandoning one on a thread would leave it running into the
    # next cycle against the same client). What IS in reach is not asking it
    # again, so the NEXT cycle must be inside its budget, not merely "under
    # 0.40s".
    asked.clear()
    t = time.monotonic()
    router.fetch(T0 + dt.timedelta(seconds=60))
    spent = time.monotonic() - t
    assert "hung" not in asked, f"the partner that overran was asked again: {asked}"
    assert spent < router.deadline_s, (
        f"a cycle after the overrun took {spent:.2f}s against "
        f"{router.deadline_s:.2f}s")


def test_a_hung_partner_was_asked_again_on_every_cycle(snapshot):
    """Triage's probe, exactly as it was run: a FAST winner, a partner that
    sleeps 0.5s and returns nothing, ``deadline_s=0.1``.

    The check-before-asking cannot bind here -- the winner answered in
    milliseconds, so the budget is untouched when the cross-check starts -- and
    the partner runs its full 0.5s, five times the deadline. A failed check
    stores nothing, so the next cycle asked it again: measured 2 asks in 2
    cycles. Live that is TBOT_ALLOW_NASDAQ armed, Cboe clearing the bar in
    ~50ms, api.nasdaq.com hanging to its 40s client timeout on EVERY cycle
    against a 15s ingest budget, and the news poll dropped every cycle.

    "Honour a delay by not asking, never by waiting": a partner that overran is
    benched from the cross-check for a cooldown, as ``app._measure_quotes``
    benches the quote overlay.
    """
    asked: list[dt.datetime] = []

    def hung(now):
        asked.append(now)
        time.sleep(0.5)
        return None

    router = ChainRouter(fetchers=[("winner", lambda n: fresh(snapshot, n)),
                                   ("hung", hung)],
                         deadline_s=0.10)
    router.fetch(T0)
    t = time.monotonic()
    sel = router.fetch(T0 + dt.timedelta(seconds=60))
    spent = time.monotonic() - t

    assert sel.chosen == "winner"
    assert asked == [T0], (
        f"the partner that overran was asked on {len(asked)} consecutive cycles")
    assert spent < router.deadline_s, (
        f"the cycle after the overrun took {spent:.2f}s against "
        f"{router.deadline_s:.2f}s")


def test_a_benched_partner_is_asked_again_once_its_cooldown_has_passed(snapshot):
    """Requirement zero, the other direction. The bench is a cooldown, not a
    verdict: a partner that overran once and then recovers must get its
    agreement back, or one slow minute costs the agreement term forever."""
    slow = {"on": True}
    asked: list[dt.datetime] = []

    def partner(now):
        asked.append(now)
        if slow["on"]:
            time.sleep(0.2)
            return None
        return fresh(snapshot, now)

    router = ChainRouter(fetchers=[("winner", lambda n: fresh(snapshot, n)),
                                   ("partner", partner)],
                         deadline_s=0.10)
    router.fetch(T0)                                  # overruns, benched
    cooldown = router.partner_cooldown_s
    inside = T0 + dt.timedelta(seconds=cooldown - 1)
    assert router.fetch(inside).sources_agreeing == 1
    assert asked == [T0], "asked while benched"

    slow["on"] = False
    after = T0 + dt.timedelta(seconds=cooldown + 1)
    sel = router.fetch(after)
    assert asked == [T0, after], "a recovered partner was never asked again"
    assert sel.sources_agreeing == 2 and sel.agreement.against == "partner"
    assert "partner" not in router.partner_benched_until, (
        "an answer inside the budget must clear the bench")


def test_a_partner_that_overruns_again_is_benched_for_longer(snapshot):
    """A host that hangs on every ask would still cost one full client timeout
    per cooldown. Each consecutive overrun doubles the bench, capped, so a dead
    partner converges on one overrun an hour rather than one every ten
    minutes."""
    asked: list[dt.datetime] = []

    def hung(now):
        asked.append(now)
        time.sleep(0.15)
        return None

    router = ChainRouter(fetchers=[("winner", lambda n: fresh(snapshot, n)),
                                   ("hung", hung)],
                         deadline_s=0.10)
    base = router.partner_cooldown_s
    router.fetch(T0)
    second = T0 + dt.timedelta(seconds=base + 1)
    router.fetch(second)                               # overruns again
    assert asked == [T0, second]
    router.fetch(second + dt.timedelta(seconds=base + 1))
    assert asked == [T0, second], "the second bench was no longer than the first"
    third = second + dt.timedelta(seconds=2 * base + 1)
    router.fetch(third)
    assert asked == [T0, second, third]
    assert (router.partner_benched_until["hung"] - third).total_seconds() <= (
        router.partner_cooldown_max_s)


def test_a_partner_that_answers_inside_the_budget_is_never_benched(snapshot):
    """Requirement zero: a partner that fails FAST is retried on the next
    cycle exactly as before (a failed check stores nothing), and a benched
    partner is still a candidate SOURCE -- the bench is the cross-check's
    alone, so it can never cost the cycle its chain."""
    asked: list[str] = []
    up = {"winner": True}

    def quick_fail(now):
        asked.append("quick")
        return None

    router = ChainRouter(fetchers=[("winner", lambda n: fresh(snapshot, n)),
                                   ("quick", quick_fail)],
                         deadline_s=5.0)
    router.fetch(T0)
    router.fetch(T0 + dt.timedelta(seconds=60))
    assert asked == ["quick", "quick"], "a partner inside its budget was benched"
    assert router.partner_benched_until == {}

    def hung(now):
        time.sleep(0.2)
        return fresh(snapshot, now, source="hung")

    def winner(now):
        return fresh(snapshot, now) if up["winner"] else None

    router = ChainRouter(fetchers=[("winner", winner), ("hung", hung)],
                         deadline_s=0.10)
    router.fetch(T0)
    assert "hung" in router.partner_benched_until
    up["winner"] = False
    sel = router.fetch(T0 + dt.timedelta(seconds=60))
    assert sel.chosen == "hung", "a benched partner was refused as a source"


def test_a_cycle_inside_its_budget_still_cross_checks(snapshot):
    """Requirement zero: the deadline must not cost an ordinary cycle its
    agreement term, which is 0.03 of a data score that multiplies every rating."""
    router = ChainRouter(
        fetchers=[("winner", lambda n: fresh(snapshot, n)),
                  ("partner", lambda n: fresh(snapshot, n))],
        deadline_s=12.0)
    sel = router.fetch(T0)
    assert sel.sources_agreeing == 2
    assert sel.agreement.against == "partner"


# ================================================ 17: whose agreement is this
def test_an_agreement_between_two_other_books_was_reported_for_the_one_now_chosen(
        snapshot):
    """The triage probe, replayed. Cycle 1 chose cboe and nasdaq agreed with it.
    Cycle 2, sixty seconds later, cboe and nasdaq were both silent and yahoo --
    mids nearly double -- was chosen, and the router printed
    "using yahoo at 96% quality; nasdaq agrees to 0.00%", sources_agreeing=2.
    Nobody had compared yahoo with anything.
    """
    up = {"cboe": True, "nasdaq": True}

    def src(name, scale=1.0):
        def f(now):
            return fresh(snapshot, now, source=name, scale=scale) if up.get(
                name, True) else None
        return f

    router = ChainRouter(fetchers=[("cboe", src("cboe")),
                                   ("nasdaq", src("nasdaq")),
                                   ("yahoo", src("yahoo", scale=1.9))])
    first = router.fetch(T0)
    assert first.chosen == "cboe" and first.sources_agreeing == 2

    up["cboe"] = up["nasdaq"] = False
    second = router.fetch(T0 + dt.timedelta(seconds=60))
    assert second.chosen == "yahoo"
    assert second.sources_agreeing == 1, (
        "a comparison of cboe with nasdaq was credited to yahoo")
    assert "nasdaq agrees" not in second.summary()


def test_the_chosen_source_was_reported_as_its_own_cross_check_partner(snapshot):
    """The two-source variant: cboe drops, nasdaq is chosen, and the summary
    read "using nasdaq ...; nasdaq agrees to 0.00%"."""
    up = {"cboe": True}

    def cboe(now):
        return fresh(snapshot, now, source="cboe") if up["cboe"] else None

    router = ChainRouter(fetchers=[("cboe", cboe),
                                   ("nasdaq", lambda n: fresh(snapshot, n))])
    assert router.fetch(T0).agreement.against == "nasdaq"

    up["cboe"] = False
    sel = router.fetch(T0 + dt.timedelta(seconds=60))
    assert sel.chosen == "nasdaq"
    assert sel.sources_agreeing == 1, "a source was counted as agreeing with itself"
    assert "nasdaq agrees" not in sel.summary()


def test_a_switch_whose_old_winner_still_answers_is_rechecked_not_orphaned(snapshot):
    """Requirement zero, the other direction. When the choice changes and the
    previous winner is still answering, the new pair is measured on the same
    cycle -- so keying the agreement to its chosen source costs no agreement
    that actually exists."""
    tradeable = {"a": 245, "b": 245}
    router = ChainRouter(
        fetchers=[("a", lambda n: fresh(snapshot, n, source="a")),
                  ("b", lambda n: fresh(snapshot, n, source="b"))],
        count_tradeable=lambda s: tradeable[s.source])
    assert router.fetch(T0).agreement.against == "b"

    tradeable["a"] = 5          # a now fails the tradeable bar, so b is chosen
    later = T0 + dt.timedelta(seconds=60)
    sel = router.fetch(later)
    assert sel.chosen == "b"
    assert sel.sources_agreeing == 2
    assert sel.agreement.against == "a" and sel.agreement.at == later


# =============================================== 18: the thirty-row floor
def test_one_shared_contract_was_reported_as_two_sources_agreeing(snapshot):
    """compare_snapshots returned (0.0, 1) for a partner with one quotable row,
    and the router turned that into Agreement(compared=1), sources_agreeing=2 --
    a median of one observation certifying a 4,720-contract book. Yahoo was
    measured at 52 quotable rows of 1,005, so this is the partner that does it.
    Nothing adapts below its sample floor, and thirty is that floor.
    """
    chosen = fresh(snapshot, T0)
    one = dataclasses.replace(chosen, quotes=_comparable(chosen)[:1])
    error, compared = compare_snapshots(chosen, one)
    assert error is None, "a single shared contract was reported as a finding"
    assert compared == 1, "the count is provenance and must survive the refusal"

    router = ChainRouter(fetchers=[
        ("cboe", lambda n: fresh(snapshot, n)),
        ("yahoo", lambda n: dataclasses.replace(
            fresh(snapshot, n), quotes=_comparable(fresh(snapshot, n))[:1]))])
    sel = router.fetch(T0)
    assert sel.chosen == "cboe"
    assert sel.sources_agreeing == 1, "one observation certified the book"


def test_an_overlap_at_the_sample_floor_still_counts_as_agreement(snapshot):
    """Requirement zero: the live Cboe/Nasdaq overlap was 2,348 contracts, and
    the floor must bind only below thirty. Both sides of the line, exactly."""
    from tbot.data.chain_router import MIN_AGREEMENT_OVERLAP

    chosen = fresh(snapshot, T0)
    rows = _comparable(chosen)
    assert len(rows) > MIN_AGREEMENT_OVERLAP
    at_floor = dataclasses.replace(chosen, quotes=rows[:MIN_AGREEMENT_OVERLAP])
    below = dataclasses.replace(chosen, quotes=rows[:MIN_AGREEMENT_OVERLAP - 1])

    assert compare_snapshots(chosen, at_floor) == (0.0, MIN_AGREEMENT_OVERLAP)
    assert compare_snapshots(chosen, below) == (None, MIN_AGREEMENT_OVERLAP - 1)
    assert MIN_AGREEMENT_OVERLAP == 30


# ================================================ 19: the ceiling and R9
def _nasdaq_at_the_open(ingest: dt.datetime, struck: dt.datetime) -> ChainSnapshot:
    """A Nasdaq book as parse_nasdaq builds one: unstamped, a declared 900s delay,
    and greeks solved at the instant ``quotes_struck_at`` dated the quotes to."""
    from tests.test_the_ceiling_and_the_gate_read_one_age import _quote
    return ChainSnapshot(
        source="nasdaq_chain", snapshot_ts=ingest, ingest_ts=ingest, spot=400.0,
        quotes=[_quote(380.0 + i) for i in range(40)],
        publisher_stamped=False, assumed_delay_s=900.0,
        greeks_source="locally_solved", greeks_solved_at=struck)


OPEN_PLUS_5 = dt.datetime(2026, 9, 9, 9, 35, tzinfo=ET)
PRIOR_CLOSE = dt.datetime(2026, 9, 8, 16, 0, tzinfo=ET)


def test_the_ceiling_read_900s_on_a_book_r9_refuses_as_17_hours_old():
    """Triage probe: at 09:35 ET a Nasdaq book has data_age_s 900 and
    priced_age_s 63,300 -- its quotes were struck at yesterday's close -- and
    ``quote_age_for``, which R9 gates on, takes the worse of the two. The
    router's ceiling read only the 900, so it PREFERRED, as within the ceiling
    and with no staleness clause, a book R9 then refused every entry on.
    """
    snap = _nasdaq_at_the_open(OPEN_PLUS_5, PRIOR_CLOSE)
    assert snap.data_age_s == pytest.approx(900.0)
    assert snap.priced_age_s == pytest.approx(63_300.0)

    gate = snap.quote_age_for(*snap.quotes)
    assert ChainRouter._ceiling_age(snap, OPEN_PLUS_5) >= gate, (
        "the router's ceiling is looser than the gate it claims to mirror")

    router = ChainRouter(
        fetchers=[("nasdaq_chain", lambda n: _nasdaq_at_the_open(n, PRIOR_CLOSE))],
        max_age_s=1200.0, min_tradeable=1)
    sel = router.fetch(OPEN_PLUS_5)
    attempt = sel.attempts[0]
    assert attempt.beyond_ceiling and sel.beyond_ceiling, (
        "a 17.6-hour book was reported as inside the 20-minute ceiling")
    assert attempt.age_s == pytest.approx(900.0), (
        "the source's own claim moved; app.py writes it into the health record "
        "as a publisher content timestamp")


def test_the_pricing_instant_changes_nothing_once_the_opening_window_has_passed():
    """Requirement zero: in session past open+15m the struck instant is the
    declared delay, so priced_age_s is 900 and not a single ordinary cycle's
    choice moves. And a book with no solve instant -- Cboe -- is untouched."""
    midday = dt.datetime(2026, 9, 9, 11, 0, tzinfo=ET)
    snap = _nasdaq_at_the_open(midday, midday - dt.timedelta(seconds=900))
    assert ChainRouter._ceiling_age(snap, midday) == pytest.approx(900.0)

    unsolved = dataclasses.replace(snap, greeks_solved_at=None)
    assert ChainRouter._ceiling_age(unsolved, midday) == pytest.approx(900.0)

    sel = ChainRouter(
        fetchers=[("nasdaq_chain", lambda n: snap)], max_age_s=1200.0,
        min_tradeable=1, min_quality=0.0, min_quotable_share=0.0).fetch(midday)
    assert sel.ok and not sel.beyond_ceiling and sel.age_s == pytest.approx(900.0)


# ======================================= 30: why a source was not asked
@pytest.mark.parametrize("reason", [
    "switched off: api.nasdaq.com/robots.txt is User-agent: * / Disallow: / , "
    "so it is never asked. TBOT_ALLOW_NASDAQ=true to override",
    "cdn.cboe.com: breaker open",
])
def test_a_switched_off_source_was_described_as_waiting_its_turn(snapshot, reason):
    """Measured live on /api/blockers: "nasdaq_chain: not asked (not due yet)"
    while app._nasdaq raised "switched off: api.nasdaq.com/robots.txt ...". And
    if Cboe's breaker opened, the only live chain source would read "not due
    yet" too -- a degraded state that is not visibly degraded."""
    def off(_now):
        raise SourceNotDue(reason)

    sel = ChainRouter(fetchers=[("nasdaq_chain", off),
                                ("cboe", lambda n: fresh(snapshot, n))]).fetch(T0)
    attempt = sel.attempts[0]
    assert attempt.skipped, "a source nobody asked must stay out of the health record"
    assert reason in attempt.describe(), (
        f"the reason was replaced by a generic one: {attempt.describe()!r}")
    assert "not due yet" not in attempt.describe()


@pytest.mark.parametrize("raised", [SourceNotDue(), SourceNotDue("cboe_delayed")])
def test_a_crawl_delay_skip_still_reads_as_not_due_yet(snapshot, raised):
    """The other direction. ``fetch_chain`` raises ``SourceNotDue(spec.name)``
    for a genuine not-due, and a bare name is not a reason: "not asked
    (cboe_delayed)" would say less than the text it replaced."""
    def not_due(_now):
        raise raised

    sel = ChainRouter(fetchers=[("cboe_delayed", not_due),
                                ("nasdaq", lambda n: fresh(snapshot, n))]).fetch(T0)
    assert sel.attempts[0].describe() == "cboe_delayed: not asked (not due yet)"
