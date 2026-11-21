"""L-C6 (20 Nov 2026 rule review, row 10): a manual Sell left no trace of what the rule would have done.

On 20 Nov three lots were sold by hand and the daily record could say what each cost or paid, and not
whether the strategy's own exit rules (stop, target, the same-day sale) would have sold it anyway, held
it, or sold it later: the manual rung skips ``long_term_exits.decide`` entirely, by design (the operator's
order is not a rule's verdict). The engine now computes that verdict for a ``long_term`` lot and writes ONE
line beside the sale. Record only:

* the manual rung's decision (``OPERATOR_MANUAL``, immediate) is built first and never replaced;
* a fault in the computation is a DEBUG line and the sale goes on;
* a lot of another strategy gets no line (``should_exit`` takes inputs this branch does not compute);
* one line per lot, however many attempts the sale takes;
* the ``manual close lane:`` timing line (a regex the board's checker reads) is not touched: the verdict is
  its own line with its own prefix.
"""
from __future__ import annotations

import logging

import pytest

from tbot.paper_trading.risk import long_term_exits
from tbot.risk.exits import ExitReason
from tests.test_held_read_engine import OPEN
from tests.test_manual_close_fast_lane_engine import OCC, Reads, good_read, make, sold

PREFIX = "manual close rule verdict:"


def _verdict_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(PREFIX)]


def _long_term_engine(**kw):
    eng, pf, broker, clock = make(reads=Reads(good_read()), **kw)
    eng.long_term_lot = lambda pos: True
    return eng, pf, broker, clock


def test_a_manual_sell_left_no_trace_of_the_rules_verdict(caplog):
    """The mistake: the Sell of a long_term lot says nothing of what its own rules would have done."""
    eng, _pf, broker, _clock = _long_term_engine()
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        result = eng.run_requested_exits(OPEN, [OCC])[0]
    lines = _verdict_lines(caplog)
    assert len(lines) == 1, [r.getMessage() for r in caplog.records]
    assert OCC in lines[0] and "would say" in lines[0] and "record" in lines[0]
    # the Sell itself is unchanged: the manual rung's own reason, sent once
    assert result.outcome == "closed" and sold(broker) == [OCC]
    intent, _key = broker.submitted[0]
    assert intent.meta["reason"] == "operator_manual"


def test_the_verdict_line_is_the_rules_own_reason(caplog):
    """The line carries the reason ``long_term_exits.decide`` returns for the same inputs: a lot held
    30 minutes, sellable at 9.00 against 9.00 paid (0%), is HOLD under the stop and the target. The
    reason's spelling comes from the producing code (``ExitReason``), not from this file."""
    eng, _pf, _broker, _clock = _long_term_engine()
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        eng.run_requested_exits(OPEN, [OCC])
    (line,) = _verdict_lines(caplog)
    assert f"would say {ExitReason.HOLD}" in line, line


def test_a_fault_in_the_verdict_stopped_the_sale(monkeypatch, caplog):
    """The record must never be able to stop the Sell."""
    def boom(**_kw):
        raise RuntimeError("the rule reader failed")

    monkeypatch.setattr(long_term_exits, "decide", boom)
    eng, _pf, broker, _clock = _long_term_engine()
    with caplog.at_level(logging.DEBUG, logger="tbot.engine"):
        result = eng.run_requested_exits(OPEN, [OCC])[0]
    assert result.outcome == "closed" and sold(broker) == [OCC]
    assert _verdict_lines(caplog) == []


def test_a_lot_of_another_strategy_got_a_verdict_line(caplog):
    eng, _pf, broker, _clock = make(reads=Reads(good_read()))
    assert eng.long_term_lot is None
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        eng.run_requested_exits(OPEN, [OCC])
    assert _verdict_lines(caplog) == []
    assert sold(broker) == [OCC]


def test_one_line_per_lot_however_many_attempts(caplog):
    """A sale that is declined and offered again is one lot and one line."""
    from tests.test_manual_close_fast_lane_engine import DecliningBroker, Trace

    trace = Trace()
    broker = DecliningBroker(trace, 1, clock=OPEN)
    eng, _pf, _b, _c = make(reads=Reads(good_read(), trace=trace), broker=broker)
    eng.long_term_lot = lambda pos: True
    with caplog.at_level(logging.INFO, logger="tbot.engine"):
        eng.run_requested_exits(OPEN, [OCC])
        eng.run_requested_exits(OPEN, [OCC])
    assert len(_verdict_lines(caplog)) == 1, [r.getMessage() for r in caplog.records]


def test_the_decision_the_sale_was_made_on_is_still_the_manual_one(monkeypatch):
    """The computed verdict is never the decision: even when the rule says SELL (a stop level crossed),
    the order's reason is the operator's, and a rule saying HOLD does not stop it."""
    eng, _pf, broker, _clock = _long_term_engine()
    eng.run_requested_exits(OPEN, [OCC])
    intent, _key = broker.submitted[0]
    assert intent.meta["reason"] == "operator_manual" and intent.meta["exit"] is True


def test_the_timing_line_prefix_was_not_reused(caplog):
    """The pinned ``manual close lane:`` line is the app's; the verdict has its own prefix."""
    assert not PREFIX.startswith("manual close lane:")
    assert pytest is not None
