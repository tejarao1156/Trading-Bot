"""PAPER-5 / M-7 (P21 wave 2, 21 Nov 2026): the exit-side snapshot held ONE lot.

``Engine._run_exits`` kept the real exit inputs of a ``long_term`` lot "for the candidate test to read
back" in one dict that each lot overwrote, under a comment that said "at most one long_term lot is
ever open at a time". It is not true: 5 of the 15 entries on 19 and 20 Nov were bought while another
``long_term`` lot was open (open cost reached $1,550). With two lots only the one processed last was
ever tested, and the first lot's inputs were lost for the cycle.

Now one snapshot per open lot, keyed by OCC (``Engine.long_term_exit_snapshots``); the singular
accessor stays for callers that want one lot and returns a coherent lot (its own numbers, never a
mix of two).
"""
import datetime as dt

from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.portfolio import Portfolio
from tests.test_engine_long_term_exit_snapshot import (
    OPEN,
    bought,
    engine_for,
    snapshot_of,
)
from tests.test_risk_rules import quote

OCC_A = "TSLA261030C00400000"
OCC_B = "TSLA261030C00420000"


def _two_lots(*, hook=True):
    """Two long_term lots open at once, at different prices paid and with different marks."""
    qa = quote(occ_symbol=OCC_A, expiry=dt.date(2026, 10, 30), strike=400.0,
               bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    qb = quote(occ_symbol=OCC_B, expiry=dt.date(2026, 10, 30), strike=420.0,
               bid=4.00, ask=4.10, last=4.05, delta=0.30, open_interest=500)
    pf = Portfolio(starting_cash=5000.0)
    opened_a = OPEN - dt.timedelta(days=5)
    opened_b = OPEN - dt.timedelta(days=2)
    bought(pf, OCC_A, 9.00, opened_a)
    bought(pf, OCC_B, 4.80, opened_b)
    log = LongTermLog(path=None)
    log.note_entry(opened_a.date(), occ=OCC_A, filled_at=opened_a, side="call", qty=1)
    log.note_entry(opened_b.date(), occ=OCC_B, filled_at=opened_b, side="call", qty=1)
    eng = engine_for(pf, snapshot_of(qa, qb), marks=lambda: {OCC_A: 10.05, OCC_B: 4.05},
                     long_term_lot=(lambda pos: log.lot_side(pos) is not None) if hook else None)
    return eng, opened_a, opened_b


def test_a_second_long_term_lot_overwrote_the_first_ones_exit_snapshot():
    eng, opened_a, opened_b = _two_lots()
    eng.tick(OPEN)

    snaps = eng.long_term_exit_snapshots()

    assert set(snaps) == {OCC_A, OCC_B}, f"only {sorted(snaps)} kept: the other lot was overwritten"
    a, b = snaps[OCC_A], snaps[OCC_B]
    assert (a["occ_symbol"], a["entry_price"], a["mark"], a["opened_at"], a["printed_bid"]) == (
        OCC_A, 9.00, 10.05, opened_a, 10.00)
    assert (b["occ_symbol"], b["entry_price"], b["mark"], b["opened_at"], b["printed_bid"]) == (
        OCC_B, 4.80, 4.05, opened_b, 4.00)
    assert a["real_exit_reason"] is not None and b["real_exit_reason"] is not None


def test_the_singular_accessor_served_one_coherent_lot_never_a_mix():
    """With several lots open ``long_term_exit_snapshot`` is the lot processed last (as before),
    and every field is that lot's own."""
    eng, _a, _b = _two_lots()
    eng.tick(OPEN)
    one = eng.long_term_exit_snapshot()
    assert one is not None
    assert one == eng.long_term_exit_snapshots()[one["occ_symbol"]]


def test_the_snapshots_do_not_survive_a_cycle_where_run_exits_is_skipped():
    eng, *_ = _two_lots()
    eng.tick(OPEN)
    assert len(eng.long_term_exit_snapshots()) == 2
    eng.tick(OPEN.replace(hour=21, minute=0))            # after the close: `_run_exits` is skipped
    assert eng.long_term_exit_snapshots() == {}
    assert eng.long_term_exit_snapshot() is None


def test_no_long_term_hook_left_no_snapshots():
    eng, *_ = _two_lots(hook=False)
    eng.tick(OPEN)
    assert eng.long_term_exit_snapshots() == {}


def test_a_reader_that_changed_a_snapshot_changed_the_engines():
    """The accessor hands out copies: nothing outside the engine writes to what it keeps."""
    eng, *_ = _two_lots()
    eng.tick(OPEN)
    got = eng.long_term_exit_snapshots()
    got[OCC_A]["entry_price"] = 0.01
    got.pop(OCC_B)
    assert eng.long_term_exit_snapshots()[OCC_A]["entry_price"] == 9.00
    assert set(eng.long_term_exit_snapshots()) == {OCC_A, OCC_B}
