"""A strategy with enough good, independent, ledgered evidence gets promoted.

The positive case, without which every OTHER regression test in this file's
siblings would be vacuous: a gate that refuses everything cannot be told from
one that correctly refuses everything. `evaluate` must say READY on a book
that earns it, `fingerprint_of` must match itself, and `PromotionBook.
from_verdicts` must actually admit the path.

Round-2 review (decorative, B1): this file used to be named
`test_a_strategy_was_promoted_on_in_sample_trades`, but its body only ever
asserted the POSITIVE case -- promotion happens -- and could never fail for
the in-sample mistake its name describes, because `evaluate` had no notion of
a per-path evidence cutoff at all. That name and its regression test now live
in `test_a_strategy_was_promoted_on_in_sample_trades.py`; this file keeps the
same assertions under the name that actually describes what they check.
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


def _in_sample_book(path: str, n: int = 40):
    """40 independent, priced, ledgered round trips, one a day, 65% winners at
    a payoff that clears breakeven with room."""
    refs, rtn, opened = [], {}, {}
    for i in range(n):
        did = f"{path}-{i}"
        day = dt.date(2026, 1, 1) + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        net = -20.0 if i % 3 == 0 else 30.0
        outcome = Outcome(realised_pnl=net, friction=5.0, fees=1.0,
                          holding_s=600.0)
        refs.append(Reflection(
            decision_id=did, resolved_at=at + dt.timedelta(seconds=600),
            direction="up", event_class="x", sources=(path,), outcome=outcome,
            lesson="", venue="webull", carried_by=path))
        rtn[did] = net
        opened[did] = at.date()
    return refs, rtn, opened


def test_a_ready_path_with_a_matching_fingerprint_is_admitted():
    refs, rtn, opened = _in_sample_book(p.OPENING_DRIVE)

    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened,
                          paths=frozenset({p.OPENING_DRIVE}))
    verdict = verdicts[p.OPENING_DRIVE]
    assert verdict.ready, verdict.summary()
    assert verdict.trades == 40
    assert verdict.trading_days == 40

    config = {"capital": 1000.0}
    fingerprint = p.fingerprint_of(p.OPENING_DRIVE, config)
    fps = {p.OPENING_DRIVE: fingerprint}
    book = p.PromotionBook.from_verdicts(
        verdicts, running_fingerprint_of=fps, frozen_fingerprint_of=fps)

    assert book.admits(p.OPENING_DRIVE)
    assert book.reason(p.OPENING_DRIVE) is None
