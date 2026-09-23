"""A vendor that publishes no volume must not remove a contract from the book.

``week_table`` kept only ``q.volume > 0``, and ``build_view`` builds the whole
entry universe, ``MarketView.rows``, from it. Nasdaq writes ``--`` for volume on
36.8% of quoted rows (measured 2026-09-09) and ``nasdaq_chain`` substitutes
``0.0`` with ``volume_known=False``. So a blank in one vendor column became a
hard constraint that no rule states: R3 (``passes_liquidity``) never reads
volume, and ``decision.flow_baselines`` documents such rows as reaching the
ranker. They did not. Measured on the 2026-09-03 Cboe fixture at a $800 cap:
blanking the volume of the 74 affordable, liquid, in-band contracts took the
candidate set from 74 to 0.

The fix admits an unknown volume to the engine's universe and nothing else. A
volume the vendor *published* as zero is still left out, as before, and the
dashboard's "busiest" table still ranks only what traded.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

from tbot.compute.confidence import Action, ConfidenceReading
from tbot.compute.contracts import week_table
from tbot.compute.decision import rank_contracts
from tbot.compute.marketview import build_view
from tbot.config import load_config

AT = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)


class _Data:
    score = 0.841
    label = "good"
    is_tradeable = True


def _strong_news() -> ConfidenceReading:
    return ConfidenceReading(
        confidence=0.62, band="act", action=Action.NORMAL, direction="up",
        timing="unscheduled", size_multiplier=1.0, meaning="", reasons=[],
        blockers=[], data=None, suggestion=None)


def _candidates(snap) -> list:
    view = build_view(snap, [], now=AT)
    return view.affordable(config=load_config(env={}), max_cost=800.0,
                           dte_max=45, limit=400)


def _with_volume(snap, symbols: set[str], *, known: bool):
    return dataclasses.replace(snap, quotes=[
        dataclasses.replace(q, volume=0.0, volume_known=known)
        if q.occ_symbol in symbols else q
        for q in snap.quotes
    ])


def test_an_unknown_volume_contract_reaches_the_ranker(snapshot):
    baseline = {r.occ_symbol for r in _candidates(snapshot)}
    assert len(baseline) == 74, "the fixture the docstring figure was measured on"

    blanked = _with_volume(snapshot, baseline, known=False)
    rows = _candidates(blanked)
    assert {r.occ_symbol for r in rows} == baseline, (
        f"{len(baseline) - len(rows)} of {len(baseline)} quotable, liquid "
        f"contracts vanished because the vendor left their volume blank")

    signals = rank_contracts(rows, _strong_news(), data=_Data(),
                             show_threshold=0.0, act_threshold=0.44)
    assert {s.row.occ_symbol for s in signals} == baseline


def test_a_published_zero_volume_is_still_left_out_of_the_book(snapshot):
    """The other direction: the fix widens nothing but the unknown.

    A contract whose vendor *published* zero volume has not traded today, and
    leaving it out is the behaviour the engine had and was measured under
    (1 of 12,589 candidate rows on the live Cboe book of 2026-09-21). This fix
    is about the unknown only, so that population must not move.
    """
    baseline = {r.occ_symbol for r in _candidates(snapshot)}
    zeroed = _with_volume(snapshot, baseline, known=True)
    assert _candidates(zeroed) == []


def test_the_busiest_table_still_ranks_only_what_traded(snapshot):
    """The dashboard's "busiest" table sorts by volume, which an unknown lacks.

    Its default call is unchanged: an unknown-volume row would sort last and
    print a volume of 0 that nobody measured, so it stays out of that table.
    Unbounded here, because under the default limit of 14 a row sorted last is
    cut by the limit whether or not the filter admitted it.
    """
    asof = dt.date(2026, 9, 3)
    before = {r.occ_symbol for r in week_table(snapshot, asof)}
    blanked = _with_volume(snapshot, before, known=False)
    after = {r.occ_symbol
             for r in week_table(blanked, asof, limit=len(snapshot.quotes))}
    assert after, "the rest of the book still trades"
    assert not after & before


def test_a_fully_published_book_yields_the_same_universe_as_before(snapshot):
    """Requirement zero: on a book with every volume known nothing changes."""
    asof = dt.date(2026, 9, 3)
    assert all(q.volume_known for q in snapshot.quotes)
    view = build_view(snapshot, [], now=AT)
    legacy = week_table(snapshot, asof, max_dte=45, near_spot=0.25,
                        limit=len(snapshot.quotes))
    assert [r.occ_symbol for r in view.rows] == [r.occ_symbol for r in legacy]
