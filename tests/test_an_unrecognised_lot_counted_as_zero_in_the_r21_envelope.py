"""PAPER-5 / M-7, the R21 line (P21 wave 2, 21 Nov 2026): an unrecognised lot counted as zero.

R21 caps the cost of every open ``long_term`` lot TOGETHER at ``long_term_capital_dollars`` (the
operator's "$2,000 at place"). ``Engine._account_state`` sums ``cost_basis()`` over the lots the
``long_term_lot`` hook recognises, and ``_is_long_term_lot`` answers False when the hook RAISES (the
right answer for the exit dispatch: "cannot tell" is the ordinary ladder). For the envelope that reads
a lot the engine could not classify as ZERO cost: unknown read as zero, and R15 still counts it (the
gap hunt's "also seen" line under PAPER-5).

A lot the hook answers False for (another strategy's) is known not to be long_term's and stays out. A
lot the hook could not answer for is counted: the stricter reading, only on a fault.
"""
import datetime as dt
import logging

from tbot.risk.portfolio import Portfolio
from tests.test_engine_long_term_exit_snapshot import OPEN, bought, engine_for, snapshot_of
from tests.test_risk_rules import quote

OCC_LT = "TSLA261030C00400000"          # the hook says: long_term's
OCC_OTHER = "TSLA261030C00410000"       # the hook says: not long_term's
OCC_UNKNOWN = "TSLA261030C00420000"     # the hook raises


def _engine(hook):
    qs = [quote(occ_symbol=o, expiry=dt.date(2026, 10, 30), strike=float(o[-8:]) / 1000.0,
                bid=5.00, ask=5.10, last=5.05, delta=0.35, open_interest=500)
          for o in (OCC_LT, OCC_OTHER, OCC_UNKNOWN)]
    pf = Portfolio(starting_cash=20_000.0)
    opened = OPEN - dt.timedelta(days=1)
    bought(pf, OCC_LT, 5.00, opened)            # $500 each
    bought(pf, OCC_OTHER, 5.00, opened)
    bought(pf, OCC_UNKNOWN, 5.00, opened)
    return engine_for(pf, snapshot_of(*qs), marks=lambda: {}, long_term_lot=hook), pf


def _hook(pos):
    if pos.occ_symbol == OCC_UNKNOWN:
        raise RuntimeError("the long-term log could not be read")
    return pos.occ_symbol == OCC_LT


def test_an_unrecognised_lot_counted_as_zero_in_the_r21_envelope(caplog):
    eng, pf = _engine(_hook)
    with caplog.at_level(logging.ERROR, logger="tbot.engine"):
        state = eng._account_state(OPEN, {})
    cost = lambda occ: pf.positions[occ].cost_basis()      # noqa: E731
    assert state.long_term_open_cost == cost(OCC_LT) + cost(OCC_UNKNOWN), (
        f"the lot the hook could not classify was read as zero: {state.long_term_open_cost}")


def test_a_lot_the_hook_answered_false_for_stays_out_of_the_envelope():
    """Known not to be long_term's: only the recognised lot counts."""
    eng, pf = _engine(lambda pos: pos.occ_symbol == OCC_LT)
    assert eng._account_state(OPEN, {}).long_term_open_cost == pf.positions[OCC_LT].cost_basis()


def test_no_long_term_hook_leaves_the_envelope_empty():
    """The strategy off (no hook): nothing is long_term's, and nothing is 'unknown'."""
    eng, _pf = _engine(None)
    assert eng._account_state(OPEN, {}).long_term_open_cost == 0.0


def test_the_exit_dispatch_still_reads_a_raising_hook_as_not_long_term():
    """The other reader of the hook is unchanged: for the EXIT ladder 'cannot tell' is the ordinary
    path (``_is_long_term_lot`` is False), exactly as before."""
    eng, pf = _engine(_hook)
    assert eng._is_long_term_lot(pf.positions[OCC_UNKNOWN]) is False
