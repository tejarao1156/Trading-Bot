"""A real desk's own fills must never be summed into the paper evidence that
promotes a path for it.

DESIGN-real-money-switch.md sec 3.2: "Source. The real desk reads the paper
desk's store read-only... Real-money outcomes are recorded in the real store
under `webull-live`, shown, and never blended."

Neither `SIMULATED_VENUES` nor `calibration.tier_by_path` sees this
distinction -- both `webull` (paper) and `webull-live` (real) are real,
non-simulated venues to them. Without `evaluate`'s own `disallowed_venues`
filter, concatenating both stores' reflections into one call would silently
blend two tiers that must never blend -- the exact failure CLAUDE.md names:
"Never mix sources inside one snapshot."
"""

from __future__ import annotations

import datetime as dt

from tbot.learning import promotion as p
from tbot.learning.reflection import Outcome, Reflection

ET = dt.timezone(dt.timedelta(hours=-4))


SINCE_BEFORE_EVERY_TRADE = {path: dt.date(2025, 12, 1) for path in p.ALL_PATHS}
"""Round-3 (RB2): a path with no evidence cutoff is judged on NO evidence, so
a test about some other filter names a cutoff that predates every trade it
builds -- otherwise its "nothing changed" comparison would compare zero with
zero and could never fail."""


def _reflection(decision_id, *, at, net, venue, carried_by="opening_drive"):
    outcome = Outcome(realised_pnl=net, friction=5.0, fees=1.0, holding_s=600.0)
    return Reflection(
        decision_id=decision_id, resolved_at=at + dt.timedelta(seconds=600),
        direction="up", event_class="x", sources=(carried_by,),
        outcome=outcome, lesson="", venue=venue, carried_by=carried_by)


def _paper_book(n=32):
    refs, rtn, opened = [], {}, {}
    for i in range(n):
        did = f"paper-{i}"
        day = dt.date(2026, 1, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        net = -20.0 if i % 3 == 0 else 30.0
        refs.append(_reflection(did, at=at, net=net, venue="webull"))
        rtn[did] = net
        opened[did] = at.date()
    return refs, rtn, opened


def test_real_money_outcomes_were_blended_into_paper_evidence():
    paper_refs, rtn, opened = _paper_book()

    paper_only = p.evaluate(
        paper_refs, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
        opened_of=opened, disallowed_venues=frozenset({"webull-live"}),
        paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    # A batch of REAL-MONEY losses from the live desk's own store. If these
    # were allowed to blend, a marginal paper verdict would be dragged down
    # (or, on a lucky live run, propped up) by evidence from a different
    # tier entirely.
    real_refs = []
    for i in range(40):
        day = dt.date(2026, 6, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        did = f"live-{i}"
        real_refs.append(_reflection(did, at=at, net=-999.0,
                                     venue="webull-live"))
        rtn[did] = -999.0
        opened[did] = at.date()

    mixed = p.evaluate(
        paper_refs + real_refs, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
        opened_of=opened, disallowed_venues=frozenset({"webull-live"}),
        paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]

    assert mixed.trades == paper_only.trades
    assert mixed.net_after_costs == paper_only.net_after_costs
    assert mixed.ready == paper_only.ready


def test_a_venue_named_in_disallowed_venues_is_matched_case_and_space_insensitively():
    at = dt.datetime(2026, 1, 5, 10, 0, tzinfo=ET)
    refs = [_reflection("d1", at=at, net=500.0, venue="  WEBULL-LIVE  ")]
    verdicts = p.evaluate(
        refs, starting_capital=1000.0,
        evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net={"d1": 500.0},
        opened_of={"d1": at.date()},
        disallowed_venues=frozenset({"webull-live"}),
        paths=frozenset({p.OPENING_DRIVE}))
    assert verdicts[p.OPENING_DRIVE].trades == 0
