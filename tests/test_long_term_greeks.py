"""LONG-TERM-GREEKS (9 Nov 2026): the long-term strategy's own trade record carried no greeks
at all.

Every other proposer (opening_drive, macd_rsi, signal_desk, strategy_space) builds a
``"greeks": {"delta": ..., "theta": ..., "vega": ..., "iv": ...}`` entry in the ``OrderIntent``
``meta`` it hands to the engine, read back into every trade's own postmortem. `_long_term_intents`
never did -- confirmed by grep against that exact pattern, this session -- despite the quote it
already holds carrying all four values. This is the regression test named after that gap:
mutation-test it by deleting the ``"greeks"`` key from `_long_term_intents`'s own `meta` dict
and confirming this fails.
"""
import datetime as dt

from tbot.app import _long_term_intents
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.web.api import DashboardState
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import tape
from tests.test_risk_rules import quote

ASOF = dt.date(2026, 9, 8)
AT = dt.datetime(2026, 9, 8, 15, 30, tzinfo=dt.UTC)


def _snapshot(*quotes) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=AT, ingest_ts=AT, spot=405.0,
                         quotes=list(quotes))


def _state() -> DashboardState:
    # SEGREGATION Group B (11 Nov 2026): `long_term` no longer reads `state.opening_drive`; its
    # direction comes from its own read of the one-minute tape (`_up_tape` below).
    return DashboardState()


def _up_tape():
    """A one-minute tape from 09:30 ET to the bar that closed at ``AT`` (11:30 ET), its newest
    close +0.5% from the official open: `long_term`'s own read says "up"."""
    return tape(ASOF, AT, 402.0)


def test_long_term_intents_carries_real_greeks_in_its_own_trade_meta():
    config = load_config({"TBOT_LONG_TERM_ENABLED": "true"})
    q = quote(occ_symbol="TSLA261006C00410000", expiry=ASOF + dt.timedelta(days=28),
             strike=410.0, right="C", delta=0.35, theta=-0.42, vega=0.21, iv=0.47,
             bid=4.00, ask=4.10)
    snapshot = _snapshot(q)
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)

    intents = _long_term_intents(snapshot, result, config=config, state=_state(),
                                 log=LongTermLog(path=None), asof=ASOF, bar_stage=_up_tape())

    assert len(intents) == 1, result.errors
    greeks = intents[0].meta.get("greeks")
    assert greeks is not None, "long_term proposed no greeks at all"
    assert greeks["delta"] == q.delta
    assert greeks["theta"] == q.theta
    assert greeks["vega"] == q.vega
    assert greeks["iv"] == q.iv


def test_long_term_intents_writes_none_not_a_placeholder_zero_for_an_unsolved_greek():
    """Unknown is not zero (CLAUDE.md section 2): the same `vega_known`/`iv_known` guard the
    opening drive and MACD/RSI already apply to their own `greeks`."""
    config = load_config({"TBOT_LONG_TERM_ENABLED": "true"})
    q = quote(occ_symbol="TSLA261006C00410000", expiry=ASOF + dt.timedelta(days=28),
             strike=410.0, right="C", delta=0.35, theta=-0.42,
             vega=0.0, vega_known=False, iv=0.0, iv_known=False, bid=4.00, ask=4.10)
    snapshot = _snapshot(q)
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)

    intents = _long_term_intents(snapshot, result, config=config, state=_state(),
                                 log=LongTermLog(path=None), asof=ASOF, bar_stage=_up_tape())

    assert len(intents) == 1, result.errors
    greeks = intents[0].meta["greeks"]
    assert greeks["vega"] is None
    assert greeks["iv"] is None
