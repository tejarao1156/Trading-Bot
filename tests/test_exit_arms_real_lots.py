"""The per-lot clocks of the 11 real lots, derived from FILLS (EA-2).

``tests/fixtures/exit_arms_eleven_paths.json`` holds the closed Webull round trips
of 28 and 29 Sep 2026. Here each one is replayed into a ``Portfolio`` as a buy
fill and a sell fill, in time order; the lot clocks the book derives are the ones
fed to the arm replay, and the research's figures come out of them:
ledger -56.32, replayed actual -59.32, HOLD60 -37.32.

Four of the eleven are second lots of a held contract (bought 34, 77, 68 and 37
minutes after the first), the shape the position's single clock mis-timed.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from tbot.broker.base import Fill
from tbot.risk.portfolio import Portfolio

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "exit_arms_eleven_paths.json"
SCRIPT = ROOT / "scripts" / "replay_exit_arms.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("replay_exit_arms_ea2", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.modules.pop(spec.name, None)


def _events(lots):
    ev = []
    for r in lots:
        ev.append((r.entry_at, 0, r, +1))
        ev.append((r.exit_at, 1, r, -1))
    return sorted(ev, key=lambda e: (e[0], e[1]))


def _derive(lots):
    """Replay every real buy and sell through ``Portfolio.apply_fill`` and return
    ``{lot_id: (lot as the book holds it, the position's own clock at that moment)}``."""
    pf = Portfolio(starting_cash=50_000.0)
    held: dict[str, tuple] = {}
    for i, (at, _kind, rec, sign) in enumerate(_events(lots)):
        price = rec.entry_price if sign > 0 else rec.exit_price
        pf.apply_fill(Fill(occ_symbol=rec.occ, quantity=sign * rec.qty, price=price,
                           fees=0.05 if sign > 0 else 0.07, filled_at=at,
                           spread_at_fill=0.04, venue=rec.venue),
                      fill_key=f"{rec.lot_id}:{sign}:{i}")
        if sign > 0:
            pos = pf.positions[rec.occ]
            held[rec.lot_id] = (pos.lots[-1], pos.opened_at)
    assert not pf.open_positions, "every real lot was closed"
    return held


@pytest.fixture(scope="module")
def recorded(script):
    return script.lots_from_fixture(json.loads(FIXTURE.read_text()))


def test_the_eleven_real_lots_kept_their_own_clock_and_price_in_the_book(recorded):
    lots, _ = recorded
    held = _derive(lots)
    assert len(held) == 11
    for rec in lots:
        lot, _position_clock = held[rec.lot_id]
        assert lot.filled_at == rec.entry_at and lot.price == rec.entry_price, rec.lot_id
        assert lot.venue == "webull" and lot.quantity == 1


def test_four_of_the_eleven_real_lots_were_second_lots_timed_by_the_first(recorded):
    """The mislabelling the lot record exists to end: in 4 of 11 the position's
    clock (``opened_at``) was an earlier lot's, 34, 37, 68 and 77 minutes back."""
    lots, _ = recorded
    held = _derive(lots)
    gaps = sorted(round((lot.filled_at - clock).total_seconds() / 60)
                  for lot, clock in held.values() if lot.filled_at != clock)
    assert gaps == [34, 37, 68, 77]


def test_the_arm_replay_on_book_derived_lot_clocks_reproduces_the_research(script, recorded):
    """Feed the replay the (clock, price) the BOOK derived for each lot -- not the
    fixture's own entry fields -- and the section-2.3 totals come out."""
    lots, degraded = recorded
    held = _derive(lots)
    derived = []
    for rec in lots:
        lot, _ = held[rec.lot_id]
        derived.append(script.RecordedLot(**{**vars(rec), "entry_at": lot.filled_at,
                                             "entry_price": lot.price}))
    res = script.run(derived, degraded)
    assert res.lots == 11
    assert res.ledger_net == pytest.approx(-56.32)
    assert res.actual_s0 == pytest.approx(-59.32)
    assert res.standalone["HOLD60"]["total_s0"] == pytest.approx(-37.32)
    assert res.standalone["HOLD30"]["total_s0"] == pytest.approx(-52.32)
    assert res.ledger_windows == 5


def test_a_second_lots_clock_was_the_positions_in_the_real_record(script, recorded):
    """The counter-case: timed by the POSITION's clock (the first lot's), the
    second lots' HOLD60 verdicts move, and the total is no longer the research's."""
    lots, degraded = recorded
    held = _derive(lots)
    mistimed = []
    for rec in lots:
        _lot, position_clock = held[rec.lot_id]
        mistimed.append(script.RecordedLot(**{**vars(rec), "entry_at": position_clock}))
    res = script.run(mistimed, degraded)
    assert res.standalone["HOLD60"]["total_s0"] != pytest.approx(-37.32)


def test_the_book_rebuilt_the_same_lots_after_a_restart(recorded, tmp_path):
    """The fills of the whole record, replayed through ``rebuild_portfolio`` the way
    a restart does, give the same per-lot clocks as the live book had mid-session."""
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import rebuild_portfolio

    lots, _ = recorded
    fills = []
    live = Portfolio(starting_cash=50_000.0)
    snapshots: dict[int, tuple] = {}
    for i, (at, _k, rec, sign) in enumerate(_events(lots)):
        f = Fill(occ_symbol=rec.occ, quantity=sign * rec.qty,
                 price=rec.entry_price if sign > 0 else rec.exit_price,
                 fees=0.05 if sign > 0 else 0.07, filled_at=at, spread_at_fill=0.04,
                 venue=rec.venue)
        key = f"o{i}:0:1"
        fills.append((f"o{i}", key, f))
        live.apply_fill(f, fill_key=key)
        snapshots[i] = tuple(sorted((p.occ_symbol, p.lots) for p in live.open_positions))
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    for n in (3, 8, 13, len(fills)):
        rebuilt = rebuild_portfolio(conn, 50_000.0, fills=fills[:n])
        assert tuple(sorted((p.occ_symbol, p.lots) for p in rebuilt.open_positions)) == snapshots[n - 1]
