"""The multi-lot fix shipped, and no row already on disk ever received it.

`_pool_shares` divides a contract's realised pool by the number of lots sharing
it, with the denominator fixed when the lot is RECORDED. Every one of the
sixteen entry records in the live `~/.trading-bot/lessons.json` predates the
field (**MEASURED**: `Counter({'None': 16})` over `pool_lots`), so
`int(entry.get("pool_lots", qty) or qty)` yields 1 and every share is 1.0.
Resolved reflections are terminal and are never re-graded, so the three
`TSLA260928C00390000` rows stay at $241.00 each -- $723.00 of a $240.75 pool.

Two halves are tested here.

**The live path**, which must never book one pool twice again.

**The repair**, which re-prices the rows already on disk. It joins the LEDGER
rather than dividing by a lot count, and the PRD's recipe for it is wrong on
this exact file: grouping the persisted entries by `(occ, realised_at_entry)`
cannot tell three simultaneous lots from two sequential re-entries that share a
baseline, and the live file holds both. `TSLA260921P00355000` appears at
14:54:28 and at 17:41:47 -- two hours and forty-seven minutes apart on a
sixty-minute horizon -- with the same `realised_at_entry` of 108.999..., and
the second is already correct to the cent against the ledger (-$6.08). The
recipe would halve it to -$3.04.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.learning.loop import LearningLoop
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.test_risk_rules import TRADING_TS, quote

NOW = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)
OCC = "TSLA260928C00390000"
LOTS = (1.96, 2.07, 2.04)
EXITS = (2.75, 3.00, 2.85)


def _did(px: float) -> str:
    return f"entry|2026-09-18|{OCC}:buy:1|1|{px:.2f}#0"


# --------------------------------------------------------------- the live path
def test_one_contracts_realised_pool_is_never_booked_twice():
    """Three lots bought before any is sold must share one pool, not copy it.

    Measured on the live book 2026-09-18: three decisions bought
    TSLA260928C00390000 one minute apart, each recorded
    ``realised_at_entry: 0.0`` because nothing had been sold yet, and each
    settled to the position's FULL $241.00.
    """
    loop = LearningLoop(horizon_min=60)
    pf = Portfolio(starting_cash=25_000.0)
    for i, px in enumerate(LOTS):
        at = NOW + dt.timedelta(minutes=i)
        pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=px, fees=0.05,
                           filled_at=at))
        assert loop.record(decision_id=_did(px), now=at, occ_symbol=OCC,
                           direction="up", confidence=0.55,
                           event_class="STRUCTURAL", sources=("chart",),
                           level="L4", entry_price=px, spot=400.0,
                           quantity=1, entry_friction=2.0, portfolio=pf,
                           carried_by="mean_reversion", venue="webull")

    for i, px in enumerate(EXITS):
        pf.apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=px, fees=0.05,
                           filled_at=NOW + dt.timedelta(hours=1, minutes=i)))
    pool = pf.positions[OCC].realised
    assert pool > 0

    out = loop.settle(NOW + dt.timedelta(minutes=70),
                      marks={OCC: 2.85}, spot=405.0, portfolio=pf)
    assert len(out) == 3
    booked = sum(r.outcome.realised_pnl for r in out)
    assert booked == pytest.approx(pool), (
        f"the contract made {pool:.2f} and the lessons booked {booked:.2f}")
    assert booked < pool * 2
    # And the mechanism that gets it right: every lot knows how many lots share
    # the pool, because they were all still pending when the last one arrived.
    assert [loop._entry[_did(p)]["pool_lots"] for p in LOTS] == [3, 3, 3]


def test_a_sequential_re_entry_is_not_grouped_with_an_earlier_lot():
    """The case the PRD's repair key gets wrong, and the live path gets right.

    `_claim_pool_lot` only groups decisions still in `pending`, so a contract
    re-entered after the first lesson has settled forms its own pool of one --
    even when the realised baseline happens to be identical, which it is on the
    live file for `TSLA260921P00355000`.
    """
    loop = LearningLoop(horizon_min=60)
    pf = Portfolio(starting_cash=25_000.0)
    first, second = _did(1.04), _did(1.01)

    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=1.04, fees=0.05,
                       filled_at=NOW))
    loop.record(decision_id=first, now=NOW, occ_symbol=OCC, direction="up",
                confidence=0.55, event_class="STRUCTURAL", sources=("chart",),
                level="L4", entry_price=1.04, spot=400.0, quantity=1,
                entry_friction=2.0, portfolio=pf, venue="webull")
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=-1, price=1.04, fees=0.05,
                       filled_at=NOW + dt.timedelta(minutes=30)))
    loop.settle(NOW + dt.timedelta(minutes=61), marks={OCC: 1.04}, spot=400.0,
                portfolio=pf)
    assert first not in loop.reflections.pending

    later = NOW + dt.timedelta(hours=2, minutes=47)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=1.01, fees=0.05,
                       filled_at=later))
    loop.record(decision_id=second, now=later, occ_symbol=OCC, direction="up",
                confidence=0.55, event_class="STRUCTURAL", sources=("chart",),
                level="L4", entry_price=1.01, spot=400.0, quantity=1,
                entry_friction=2.0, portfolio=pf, venue="webull")

    assert loop._entry[first]["realised_at_entry"] == (
        loop._entry[second]["realised_at_entry"]), (
        "the fixture no longer reproduces the ambiguous key")
    assert loop._entry[second]["pool_lots"] == 1, (
        "a sequential re-entry was grouped with a settled lot and would have "
        "had its result halved")


# ------------------------------------------------------------------ the repair
@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    base = NOW
    for i, px in enumerate(LOTS):
        _order(conn, _did(px), 1, px, base + dt.timedelta(minutes=i))
    for i, px in enumerate(EXITS):
        _order(conn, f"exit|{i}", -1, px,
               base + dt.timedelta(hours=1, minutes=i))
    return conn


def _order(conn, key, qty, px, at):
    record_order(conn, PlacedOrder(
        order_id=f"webull-{key}", idempotency_key=key,
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                           quantity=1, limit_price=px,
                           submitted_at=TRADING_TS, profit_target=1000.0),
        submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=OCC, quantity=qty, price=px, fees=0.05,
                    filled_at=at, venue="webull")],
        venue="webull"))


def _inflated_loop(path=None):
    """The live shape: three lessons, each carrying the contract's whole pool."""
    from tbot.learning.reflection import Outcome, Reflection

    loop = LearningLoop(horizon_min=60, path=path)
    for px in LOTS:
        loop.reflections.resolved.append(Reflection(
            decision_id=_did(px), resolved_at=NOW + dt.timedelta(minutes=70),
            direction="up", event_class="STRUCTURAL", sources=("chart",),
            venue="webull",
            outcome=Outcome(realised_pnl=240.75, friction=6.0, fees=0.2494,
                            holding_s=3600.0, benchmark_move=0.01),
            lesson="", carried_by="mean_reversion"))
        loop._entry[_did(px)] = {"at": NOW, "confidence": 0.55, "occ": OCC,
                                 "quantity": 1, "realised_at_entry": 0.0}
    return loop


def test_the_repair_is_a_dry_run_unless_it_is_told_otherwise(ledger):
    """A maintenance pass that writes by default is one nobody can inspect."""
    loop = _inflated_loop()
    before = [r.outcome.realised_pnl for r in loop.reflections.resolved]
    report = loop.repair_from_ledger(ledger)
    assert report["applied"] is False
    assert len(report["changed"]) == 3
    assert [r.outcome.realised_pnl for r in loop.reflections.resolved] == before


def test_the_repair_takes_each_lots_own_fifo_result_not_an_equal_share(ledger):
    """FIFO is exact per lot; an equal split is an approximation of it.

    1.96 -> 2.75, 2.07 -> 3.00 and 2.04 -> 2.85 are +$79, +$93 and +$81 gross.
    An equal division of the $253 pool would have put $84.33 on all three.
    """
    loop = _inflated_loop()
    loop.repair_from_ledger(ledger, apply=True)
    nets = [r.outcome.realised_pnl - r.outcome.fees
            for r in loop.reflections.resolved]
    assert nets == pytest.approx([78.90, 92.90, 80.90], abs=0.01)
    assert len(set(round(n, 2) for n in nets)) == 3, (
        "every lot got the same share, so this is a division and not a join")
    assert sum(nets) == pytest.approx(252.70, abs=0.01)


def test_the_repair_leaves_a_lesson_it_cannot_join_exactly_as_it_was(ledger):
    """Three live lessons have no round trip in the current ledger.

    They are real simulator trades from a store replaced on 2026-09-14.
    Rewriting them from a ledger that does not contain them would be inventing
    data; dropping them would hide a disagreement between two stores.
    """
    from tbot.learning.reflection import Outcome, Reflection

    loop = _inflated_loop()
    ghost = "entry|2026-09-09|TSLA260911C00382500:buy:1|1|2.83#0"
    loop.reflections.resolved.append(Reflection(
        decision_id=ghost, resolved_at=NOW, direction="up",
        event_class="STRUCTURAL", sources=("chart",), venue="simulator",
        outcome=Outcome(realised_pnl=-143.0, friction=11.0, fees=0.0812,
                        holding_s=3600.0, benchmark_move=-0.01),
        lesson="", carried_by="opening_drive"))

    report = loop.repair_from_ledger(ledger, apply=True)
    assert report["unjoinable"] == [ghost]
    kept = next(r for r in loop.reflections.resolved
                if r.decision_id == ghost)
    assert kept.outcome.realised_pnl == -143.0
    assert kept.outcome.fees == 0.0812


def test_the_repair_never_rewrites_a_friction_the_ledger_does_not_record(ledger):
    """The spread a decision crossed is measured by the caller, not by the fill."""
    loop = _inflated_loop()
    loop.repair_from_ledger(ledger, apply=True)
    assert all(r.outcome.friction == 6.0 for r in loop.reflections.resolved)


def test_a_second_repair_pass_changes_nothing(ledger):
    """Idempotent on a deterministic key, like every other write here."""
    loop = _inflated_loop()
    loop.repair_from_ledger(ledger, apply=True)
    again = loop.repair_from_ledger(ledger, apply=True)
    assert again["changed"] == []
    assert again["already_correct"] == 3


def test_the_repair_survives_a_restart(tmp_path, ledger):
    """A repair that dies with the process is not a repair."""
    path = tmp_path / "lessons.json"
    loop = _inflated_loop(path=path)
    loop.repair_from_ledger(ledger, apply=True)
    assert loop.save()

    back = LearningLoop(horizon_min=60, path=path)
    assert back.load() == 3
    nets = sorted(r.outcome.realised_pnl - r.outcome.fees
                  for r in back.reflections.resolved)
    assert nets == pytest.approx([78.90, 80.90, 92.90], abs=0.01)
    # Named, not `all(...)` over every entry. `all()` was true whether the
    # repair stamped only the rows it reconciled or every row it could join,
    # including lots still inside their holding window -- so it locked the
    # over-broad stamp in rather than pinning the behaviour that is correct.
    # See `test_the_repair_does_not_clobber_a_pending_lots_pool_count`.
    assert [back._entry[_did(p)]["pool_lots"] for p in LOTS] == [1, 1, 1]
    assert not back.reflections.pending, (
        "this fixture must hold no pending lot; the pending case is pinned in "
        "test_the_repair_does_not_clobber_a_pending_lots_pool_count")


def test_the_repair_says_so_when_the_ledger_cannot_be_read():
    """A cycle never raises, and neither does an offline maintenance pass."""

    class Exploding:
        def execute(self, *_a, **_k):
            raise RuntimeError("torn row")

    loop = _inflated_loop()
    report = loop.repair_from_ledger(Exploding())
    assert report["available"] is False
    assert report["changed"] == []
    assert loop.reflections.resolved[0].outcome.realised_pnl == 240.75
