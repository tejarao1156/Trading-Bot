"""Lot records on a position (EA-2, ``docs/audit/research/exits-replay.md`` 4.4).

``Position`` remembered one clock (the first purchase's) and one price (the
blend), so a second lot of a held contract was timed, trailed and priced as if it
were the first. A position now carries an immutable ``lots`` tuple built from
fills by ``Portfolio.apply_fill``, reduced first-in-first-out on a sell, and
restored after a restart by replaying the ledger. Every field the position had
before keeps its meaning.
"""
from __future__ import annotations

import datetime as dt
import random

from tbot.broker.base import Fill
from tbot.market_calendar import ET
from tbot.risk.portfolio import Lot, Portfolio, Position
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio

OCC = "TSLA261002P00335000"
OTHER = "TSLA261002C00380000"
T0 = dt.datetime(2026, 9, 28, 10, 0, tzinfo=ET)


def _fill(qty: int, price: float, at: dt.datetime, *, occ: str = OCC,
          venue: str = "webull") -> Fill:
    return Fill(occ_symbol=occ, quantity=qty, price=price, fees=0.05,
                filled_at=at, spread_at_fill=0.10, venue=venue)


def _book() -> Portfolio:
    return Portfolio(starting_cash=5_000.0)


def test_a_second_lot_inherited_the_first_lots_clock_in_the_book():
    """Two buys of one contract 34 minutes apart are two lots, each with its own
    fill time and price; the position's ``opened_at`` and blended ``avg_cost``
    stay exactly what they always were."""
    pf = _book()
    t1 = T0 + dt.timedelta(minutes=34)
    pf.apply_fill(_fill(1, 0.95, T0), fill_key="a")
    pf.apply_fill(_fill(1, 0.80, t1), fill_key="b")
    pos = pf.positions[OCC]
    assert pos.lots == (Lot(1, 0.95, T0, "webull"), Lot(1, 0.80, t1, "webull"))
    # The legacy fields are untouched: the position still reads as its first lot.
    assert pos.opened_at == T0
    assert pos.avg_cost == (0.95 + 0.80) / 2
    assert pos.quantity == 2


def test_a_lot_record_changed_a_legacy_position_field():
    """Requirement zero on the book: every non-lot field of every position is
    what it was before ``lots`` existed, over a seeded random fill stream."""
    rng = random.Random(7)
    pf = _book()
    held = 0
    cost = 0.0
    opened = None
    for i in range(300):
        at = T0 + dt.timedelta(minutes=i)
        if held == 0 or (held < 4 and rng.random() < 0.5):
            price = round(rng.uniform(0.3, 2.0), 2)
            pf.apply_fill(_fill(1, price, at), fill_key=f"f{i}")
            cost = price if held == 0 else (cost * held + price) / (held + 1)
            opened = at if held == 0 else opened
            held += 1
        else:
            n = rng.randint(1, held)
            pf.apply_fill(_fill(-n, round(rng.uniform(0.3, 2.0), 2), at), fill_key=f"f{i}")
            held -= n
            if held == 0:
                cost, opened = 0.0, opened
        pos = pf.positions[OCC]
        assert pos.quantity == held
        assert abs(pos.avg_cost - (cost if held else 0.0)) < 1e-9
        if held:
            assert pos.opened_at == opened
        assert sum(lot.quantity for lot in pos.lots) == held


def test_a_partial_sell_consumed_the_newest_lot_instead_of_the_oldest():
    """First in, first out: selling one of three takes the oldest purchase, and
    the survivors keep their own clocks and prices."""
    pf = _book()
    times = [T0 + dt.timedelta(minutes=10 * i) for i in range(3)]
    for i, (t, px) in enumerate(zip(times, (1.00, 1.10, 1.20), strict=True)):
        pf.apply_fill(_fill(1, px, t), fill_key=f"b{i}")
    pf.apply_fill(_fill(-1, 1.30, T0 + dt.timedelta(minutes=40)), fill_key="s0")
    pos = pf.positions[OCC]
    assert [(lot.filled_at, lot.price) for lot in pos.lots] == [
        (times[1], 1.10), (times[2], 1.20)]
    # The position's own clock is unchanged by a partial sell.
    assert pos.opened_at == times[0]


def test_a_sell_that_split_a_lot_kept_the_remainder_with_its_own_clock():
    pf = _book()
    pf.apply_fill(_fill(3, 1.00, T0), fill_key="b0")
    pf.apply_fill(_fill(1, 1.10, T0 + dt.timedelta(minutes=5)), fill_key="b1")
    pf.apply_fill(_fill(-2, 1.30, T0 + dt.timedelta(minutes=9)), fill_key="s0")
    lots = pf.positions[OCC].lots
    assert lots == (Lot(1, 1.00, T0, "webull"),
                    Lot(1, 1.10, T0 + dt.timedelta(minutes=5), "webull"))


def test_a_reopened_contract_inherited_the_closed_lots_clock():
    pf = _book()
    pf.apply_fill(_fill(1, 1.00, T0), fill_key="b0")
    pf.apply_fill(_fill(-1, 1.10, T0 + dt.timedelta(minutes=9)), fill_key="s0")
    assert pf.positions[OCC].lots == ()
    # Bought again: a new position with a new lot, not the old one's clock.
    again = T0 + dt.timedelta(hours=2)
    pf.apply_fill(_fill(1, 0.90, again), fill_key="b1")
    assert pf.positions[OCC].lots == (Lot(1, 0.90, again, "webull"),)


def test_two_contracts_kept_separate_lots():
    pf = _book()
    pf.apply_fill(_fill(1, 1.00, T0), fill_key="a")
    pf.apply_fill(_fill(1, 2.00, T0 + dt.timedelta(minutes=1), occ=OTHER), fill_key="b")
    assert len(pf.positions[OCC].lots) == 1
    assert pf.positions[OTHER].lots[0].price == 2.00


def test_a_duplicate_fill_added_a_lot_twice():
    """Idempotent on the fill key: a replayed fill books nothing, lots included."""
    pf = _book()
    pf.apply_fill(_fill(1, 1.00, T0), fill_key="same")
    assert pf.apply_fill(_fill(1, 1.00, T0), fill_key="same") is False
    pf.apply_fill(_fill(1, 1.10, T0 + dt.timedelta(minutes=3)), fill_key="two")
    pf.apply_fill(_fill(1, 1.10, T0 + dt.timedelta(minutes=3)), fill_key="two")
    assert len(pf.positions[OCC].lots) == 2
    assert pf.positions[OCC].quantity == 2


def test_a_lot_with_no_fill_time_was_given_one():
    """A position built without lots (a legacy caller) and then added to: its
    contracts become one lot whose time is the position's own ``opened_at``
    (``None`` here), never ``now`` and never the new fill's time."""
    pf = _book()
    legacy = Position(occ_symbol=OCC, quantity=1, avg_cost=1.00, opened_at=None,
                      venue="webull")
    pf.positions[OCC] = legacy
    later = T0 + dt.timedelta(minutes=5)
    pf.apply_fill(_fill(1, 1.20, later), fill_key="add")
    lots = pf.positions[OCC].lots
    assert lots[0] == Lot(1, 1.00, None, "webull"), "an unknown time was invented"
    assert lots[1] == Lot(1, 1.20, later, "webull")
    assert sum(lot.quantity for lot in lots) == 2


def test_a_legacy_position_with_a_known_open_time_kept_it_for_its_lot():
    pf = _book()
    legacy = Position(occ_symbol=OCC, quantity=2, avg_cost=1.00, opened_at=T0,
                      venue="webull")
    pf.positions[OCC] = legacy
    pf.apply_fill(_fill(-1, 1.10, T0 + dt.timedelta(minutes=5)), fill_key="sell")
    assert pf.positions[OCC].lots == (Lot(1, 1.00, T0, "webull"),)


def test_an_oversell_that_flipped_the_side_started_one_new_lot():
    pf = _book()
    pf.apply_fill(_fill(1, 1.00, T0), fill_key="b")
    at = T0 + dt.timedelta(minutes=5)
    pf.apply_fill(_fill(-3, 1.10, at), fill_key="s")
    pos = pf.positions[OCC]
    assert pos.quantity == -2
    assert pos.lots == (Lot(-2, 1.10, at, "webull"),)


def test_a_restart_replay_rebuilt_different_lots(tmp_path):
    """The per-lot clock derives from fills, so the ledger replay restores it:
    the book a restart rebuilds has the same lots the live book had."""
    fills = []
    pf = _book()
    stream = [(1, 0.95, 0), (1, 0.80, 34), (-1, 1.00, 60), (1, 0.70, 75), (-2, 0.90, 90)]
    for i, (qty, px, minute) in enumerate(stream):
        f = _fill(qty, px, T0 + dt.timedelta(minutes=minute))
        key = f"order{i}:0:{abs(qty):g}"
        pf.apply_fill(f, fill_key=key)
        fills.append((f"order{i}", key, f))
        if i == 2:
            mid = pf.positions[OCC].lots
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    rebuilt = rebuild_portfolio(conn, 5_000.0, fills=fills)
    assert rebuilt.positions[OCC].lots == pf.positions[OCC].lots == ()
    # And part-way through the stream, with a lot still open:
    partial = rebuild_portfolio(conn, 5_000.0, fills=fills[:3])
    live = _book()
    for _o, key, f in fills[:3]:
        live.apply_fill(f, fill_key=key)
    assert partial.positions[OCC].lots == live.positions[OCC].lots == mid
    assert partial.positions[OCC].lots == (Lot(1, 0.80, T0 + dt.timedelta(minutes=34), "webull"),)


def test_the_replay_of_a_ledger_with_a_duplicate_row_counted_a_lot_twice(tmp_path):
    f = _fill(1, 1.00, T0)
    rows = [("o1", "k1:0:1", f), ("o1", "k1:0:1", f)]
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    pf = rebuild_portfolio(conn, 5_000.0, fills=rows)
    assert pf.positions[OCC].lots == (Lot(1, 1.00, T0, "webull"),)
