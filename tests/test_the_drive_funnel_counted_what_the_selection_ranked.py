"""The funnel that explains an empty selection is the selection's own arithmetic.

``DriveFilter`` holds the drive's ten hard constraints as named pure tests. The selection
asks it with ``limit=1`` (stop at the first refusal, exactly the loop it always was) and
:func:`tbot.shadow_learning.compute.opening_drive.drive_funnel` asks it with ``limit=2`` (judge a contract until
two rules have refused it, which is what finds the rule that refused it ALONE). One definition,
two readers -- and a test, because a funnel that counts something the selection does not rank is
a sentence that lies in a confident voice.

``test_the_funnel_disagreed_with_select_contract`` is the model: it reads the selection's own
candidate set back out of it (pick, remove, ask again) and holds the funnel's survivors to it.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from tbot.risk.rules import passes_liquidity
from tbot.shadow_learning.compute.opening_drive import (
    RULE_OF,
    STAGES,
    drive_funnel,
    liquidity_shortfall,
    select_contract,
)
from tests._recorded_drive_chains import BASE, recorded_chains, scenarios, select_kwargs

LIVE_CAP = 137.95
"""The drive's budget on 13 Oct 2026: 40% of the $344.88 trading base."""

PEEL = 4
"""How many picks are peeled off a book, one ``select_contract`` call each, to read the
selection's own candidate set back out of it."""


def _ranked(quotes):
    """The selection's order: nearest expiry, then highest |delta|, then the symbol."""
    by_symbol = sorted(quotes, key=lambda q: q.occ_symbol, reverse=True)
    return sorted(by_symbol, key=lambda q: (q.expiry, -abs(q.delta)))


def _peel(snapshot, reading, limit, **kwargs):
    """``select_contract``'s candidate set, in its own order, read back out of it.

    Not a second implementation of anything: the function is asked, the contract it picks is
    removed from the book, and it is asked again. What it returns, in order, IS its candidate
    set -- which is what the funnel claims to be counting.
    """
    quotes = list(snapshot.quotes)
    picks = []
    for _ in range(limit):
        book = dataclasses.replace(snapshot, quotes=quotes)
        got = select_contract(book, reading, **kwargs)
        if got is None:
            break
        picks.append(got)
        quotes = [q for q in quotes if q.occ_symbol != got.occ_symbol]
    return picks


def test_the_funnel_disagreed_with_select_contract():
    """The funnel's survivors are the candidate set ``select_contract`` ranked.

    1,200 books: fifteen recorded chains (the 3 Sep Cboe capture, the twelve ``webull_chain``
    books the real drive entries were decided on, two full alternatives chains), calls and
    puts, ten variants that each make a different stage the one that binds, with and without
    a budget, priced at the recorded ask and ten cents above it. For each, the selection is
    asked for its whole candidate set the only way it can be -- pick, remove, ask again -- and
    that is held to the funnel's survivors, in order, and to the funnel's own accounting.

    A mutation that reimplements the loop in the funnel and forgets a stage (the quote-after-
    open check, the offered price, the cost gate) leaves a survivor the selection refuses, and
    this fails on the book that binds at that stage.
    """
    first_zeros: set[str] = set()
    n = n_picked = 0
    for s in scenarios():
        n += 1
        funnel = drive_funnel(s.rec.snapshot, s.reading, **select_kwargs(s))
        assert funnel is not None, s.key
        ranked = _ranked(funnel.survivors)
        peeled = _peel(s.rec.snapshot, s.reading, PEEL, **select_kwargs(s))
        assert [q.occ_symbol for q in peeled] == [q.occ_symbol for q in ranked[:PEEL]], (
            s.key, "the selection ranks a different candidate set than the funnel counts")

        picked = peeled[0] if peeled else None
        assert (picked is None) == (not funnel.survivors), s.key
        assert (funnel.first_zero is None) == bool(funnel.survivors), s.key

        # the funnel's own accounting: nothing is counted twice or lost
        assert funnel.stages[-1].left == len(funnel.survivors), s.key
        assert (sum(st.removed for st in funnel.stages) + len(funnel.survivors)
                + funnel.unreadable) == funnel.rows == len(s.rec.snapshot.quotes), s.key
        for a, b in zip(funnel.stages, funnel.stages[1:], strict=False):
            assert a.left == b.reached, (s.key, a.stage)
        assert [st.stage for st in funnel.stages] == list(STAGES)

        if picked is None:
            first_zeros.add(funnel.first_zero)
            expected = s.variant.expect
            if s.vname == "calls-only-book" and s.right == "P":
                expected = "side"
            if expected is not None:
                assert funnel.first_zero == expected, (s.key, funnel.first_zero)
        else:
            n_picked += 1
    assert n == 1200 and 300 <= n_picked < 1200

    # a stage that never binds anywhere in the grid is a stage this test cannot see drift in.
    # `held` and `cooloff` (DRIVE-NEXT-BEST) cannot bind here: nothing in these books is held
    # or cooling off. `held` has its own grid, with a held contract, in
    # `tests/test_drive_next_best.py` (`test_the_funnel_counted_a_held_contract_the_selection_
    # did_not_rank`), and `cooloff` its own tests there.
    never_here = {"held", "cooloff"}
    assert first_zeros >= set(STAGES) - never_here, (
        f"no scenario had {sorted(set(STAGES) - never_here - first_zeros)} as the stage that "
        f"emptied the funnel, so a funnel that forgot it would pass")


def test_the_funnel_priced_more_contracts_than_it_may():
    """The funnel judges a contract until two rules have refused it, so it asks ``offered``
    about contracts the selection never reached -- every one the selection priced, and no
    more than the contracts that have failed at most one rule: not the whole book.

    That is why the app hands it a pricing function with no record: the selection's own
    ``offered`` writes down what it was asked, and the refusal sentence reads that record."""
    rec = recorded_chains()[1]
    reading = rec.reading("P")
    seen_select: list[str] = []
    seen_funnel: list[str] = []

    def record(into):
        def offered(q):
            into.append(q.occ_symbol)
            return round(q.ask + 0.01, 2)
        return offered

    select_contract(rec.snapshot, reading, asof=rec.asof, config=dict(BASE),
                    budget=LIVE_CAP, offered=record(seen_select))
    drive_funnel(rec.snapshot, reading, asof=rec.asof, config=dict(BASE),
                 budget=LIVE_CAP, offered=record(seen_funnel))
    assert set(seen_select) <= set(seen_funnel)
    assert 0 < len(seen_funnel) < len(rec.snapshot.quotes) / 2, (
        len(seen_funnel), len(rec.snapshot.quotes))


def test_the_selection_changed_after_the_funnel_had_been_asked_first():
    """The funnel holds no state the selection reads: asked first, on the same book, the
    selection returns the same contract and prices the same contracts."""
    rec = recorded_chains()[2]
    for right in ("C", "P"):
        reading = rec.reading(right)
        kw = dict(asof=rec.asof, config=dict(BASE), budget=250.0)
        before: list[str] = []
        after: list[str] = []

        def rec_into(into):
            def offered(q):
                into.append(q.occ_symbol)
                return round(q.ask + 0.02, 2)
            return offered

        a = select_contract(rec.snapshot, reading, offered=rec_into(before), **kw)
        drive_funnel(rec.snapshot, reading, offered=rec_into([]), **kw)
        b = select_contract(rec.snapshot, reading, offered=rec_into(after), **kw)
        assert (a and a.occ_symbol) == (b and b.occ_symbol)
        assert before == after


def test_the_budget_could_never_be_the_only_rule_that_refused_a_contract():
    """The lab budget is tested against the ask and again against the offered price, so a
    contract over it at its ask is over it at its offer too. Counted as two refusals it could
    never be the one rule that refused a contract, and "lifting only the budget leaves
    candidates" -- the answer that tells the operator the account is simply too small -- would
    be unsayable.

    One contract, over budget at its ask and its offer, passing everything else."""
    from tests.test_opening_drive import DAY, _quote, _reading, _snapshot

    expiry = DAY + dt.timedelta(days=2)
    pricey = _quote(402.0, "C", expiry, bid=2.58, ask=2.60, delta=0.40, theta=-0.20)
    cfg = {**BASE, "opening_drive_budget_share": 1.0}

    funnel = drive_funnel(_snapshot([pricey]), _reading(), asof=DAY, config=cfg,
                          budget=250.0, offered=lambda q: q.ask + 0.05)

    by_stage = {s.stage: s for s in funnel.stages}
    assert by_stage["budget"].removed == 1 and by_stage["offered"].removed == 0
    assert by_stage["budget"].alone == 1 and by_stage["offered"].alone == 0
    assert [name for name, _, _ in funnel.alone_items] == ["lab budget"]
    assert funnel.first_zero == "budget"
    assert RULE_OF == {"offered": "budget"}


def test_the_liquidity_reason_drifted_from_the_gate():
    """``liquidity_shortfall`` explains R3's ``passes_liquidity`` and must agree with it on
    every quote: a reason that disagrees with the gate it explains is worse than none."""
    from tests.test_opening_drive import DAY, _quote

    expiry = DAY + dt.timedelta(days=2)
    nan = float("nan")
    cases = []
    for bid, ask in ((0.0, 0.0), (0.10, 0.12), (0.45, 0.47), (0.50, 0.52), (0.98, 1.00),
                     (0.95, 1.05), (1.00, 1.04), (1.00, 1.06), (1.10, 1.00), (nan, 1.0),
                     (1.0, nan), (0.49, 0.51), (2.00, 2.10)):
        for oi in (0.0, 199.0, 200.0, 5000.0, nan):
            cases.append(_quote(400.0, "C", expiry, bid=bid, ask=ask, delta=0.3, oi=oi))
    assert len(cases) == 65
    cfg = dict(BASE)
    kinds = set()
    for q in cases:
        why = liquidity_shortfall(q, cfg)
        assert (why is None) == passes_liquidity(q, cfg), (q.bid, q.ask, q.open_interest,
                                                          why)
        kinds.add(why)
    assert kinds >= {None, "no two-sided quote", "premium under the floor",
                     "spread over the limit", "open interest under the floor"}, kinds


def test_a_quote_that_raised_took_the_funnel_down():
    """A cycle never raises: a row the stages cannot read is counted, not fatal."""
    rec = recorded_chains()[2]
    good = rec.snapshot.quotes
    bad = dataclasses.replace(good[0], ask=None)
    snap = dataclasses.replace(rec.snapshot, quotes=[bad, *good[1:]])

    funnel = drive_funnel(snap, rec.reading("P"), asof=rec.asof, config=dict(BASE),
                          budget=LIVE_CAP)

    assert funnel is not None and funnel.unreadable == 1
    assert funnel.rows == len(good)
    assert "1 unreadable" in funnel.sentence(), funnel.sentence()


def test_a_funnel_is_not_a_question_when_the_drive_does_not_fire_or_the_book_is_refused():
    """Neither is the funnel's to answer: the caller has its own sentence for each."""
    from tbot.market_calendar import ET

    rec = recorded_chains()[2]
    quiet = dataclasses.replace(rec.reading("C"), fires=False)
    assert drive_funnel(rec.snapshot, quiet, asof=rec.asof, config=dict(BASE)) is None
    # a book captured before the official open is refused whole (`book_refusal`)
    before = dt.datetime.combine(rec.asof, dt.time(9, 16), tzinfo=ET)
    pre_bell = dataclasses.replace(rec.snapshot, snapshot_ts=before, ingest_ts=before)
    assert drive_funnel(pre_bell, rec.reading("C"), asof=rec.asof,
                        config=dict(BASE)) is None
    assert drive_funnel(rec.snapshot, rec.reading("C"), asof=rec.asof,
                        config=dict(BASE)) is not None
