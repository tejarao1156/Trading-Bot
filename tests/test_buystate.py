"""The buy-intent scale must never claim something the engine would not do."""
import datetime as dt

import pytest

from tbot.compute.contracts import ContractRow
from tbot.compute.decision import ContractSignal
from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.web.buystate import ORDER, VOLATILITY_CEILING, buy_state, index_signals

EXPIRY = dt.date(2026, 9, 18)
OCC = "TSLA260918C00380000"
CFG = load_config(env={})


def _quote(**kw):
    base = dict(
        occ_symbol=OCC, root="TSLA", expiry=EXPIRY, right="C", strike=380.0,
        bid=3.40, ask=3.50, bid_size=50, ask_size=50, last=3.45, volume=9000,
        open_interest=2000, iv=0.45, delta=0.30, gamma=0.01, theta=-0.4,
        vega=0.2)
    base.update(kw)
    return OptionQuote(**base)


def _row(**kw):
    base = dict(occ_symbol=OCC, expiry=EXPIRY, dte=10, strike=380.0, right="C",
                premium=3.45, cost=345.0, bid=3.40, ask=3.50,
                spread_fraction=0.029, volume=9000, open_interest=2000,
                vol_oi=4.5, gex=0.0, delta=0.30, iv=0.45, friction=12.0,
                unusual=False)
    base.update(kw)
    return ContractRow(**{k: v for k, v in base.items()
                          if k in ContractRow.__dataclass_fields__})


def _signal(confidence=0.60, blockers=(), action="buy", quantity=1, **kw):
    return ContractSignal(
        row=_row(**kw), direction="up", confidence=confidence,
        news_factor=1.0, flow_factor=0.95, precedent_factor=1.0,
        regime_factor=1.0, data_factor=0.9, action=action, quantity=quantity,
        reasons=[], blockers=list(blockers))


def _state(**kw):
    args = dict(
        occ_symbol=OCC, dte=10, cost=345.0, ask_cost=350.0, friction=12.0,
        quote=_quote(), signal=None, watch=None, held_quantity=0,
        threshold=0.44, cap=800.0, config=CFG, dry_run=False, may_open=True)
    args.update(kw)
    return buy_state(**args)


# ------------------------------------------------------------------ the ramp
def test_a_signal_over_the_bar_reads_as_buying():
    s = _state(signal=_signal(0.60))
    assert s.state == "BUYING" and s.label == "BUYING"
    assert "60%" in s.why and "44%" in s.why


def test_dry_run_says_would_buy_because_no_order_will_exist():
    """The label tracks reality rather than the legend apologising for it.

    With dry run on, nothing is submitted at all. "BUYING" would be the single
    most misleading word on the page.
    """
    s = _state(signal=_signal(0.60), dry_run=True)
    assert s.state == "BUYING" and s.label == "WOULD BUY"


def test_just_under_the_bar_reads_as_close_not_as_no():
    """CLOSE has a fixed width: a score of at least ``threshold / 1.10``.

    The 1.10 is `VOLATILITY_CEILING`, borrowed as a scale for "near" and
    nothing more. It is not a route over the bar: the published score is
    already post-volatility, and a re-weight never turns a hold into an order.
    """
    just_reachable = 0.44 / VOLATILITY_CEILING + 1e-6
    assert _state(signal=_signal(just_reachable)).state == "CLOSE"
    assert _state(signal=_signal(0.44 / VOLATILITY_CEILING - 0.01)).state == "NO"


def test_a_blocked_signal_is_never_coloured_as_a_buy():
    s = _state(signal=_signal(0.95, blockers=("data is not tradeable",)))
    assert s.state == "NO"
    assert s.why == "data is not tradeable"


def test_a_watchlist_row_is_potential_and_can_never_be_buying():
    """`confidence_if_triggered` is conditional, not current.

    It replaces the binding factor with the best it could reach. Rendering it as
    a live score is the 40x-optimistic mistake this dashboard already made once
    with `touch_probability`.
    """
    s = _state(signal=None, watch={"trigger": "news",
                                   "needs": "news at 86% (now 21%)",
                                   "confidence_if_triggered": 0.99})
    assert s.state == "WAITING"
    assert s.confidence is None, "a conditional score must not become a live one"
    assert "86%" in s.why


def test_a_held_contract_never_also_renders_a_buy_state():
    """Owning something is not a stronger form of wanting it."""
    s = _state(signal=_signal(0.99), held_quantity=2)
    assert s.state == "HELD" and s.label == "HELD x2"


def test_an_unscored_contract_is_not_rendered_as_rejected():
    """Unknown is not zero.

    Most of a chain is never ranked. A blank column must not read as a bot that
    rejected everything.
    """
    s = _state(signal=None, watch=None)
    assert s.state == "UNSCORED" and s.label == "—"
    assert s.confidence is None


# --------------------------------------------------- the certain rejections
def test_a_contract_expiring_today_is_refused_whatever_it_scores():
    assert _state(dte=0, signal=_signal(0.99)).state == "NO"


def test_an_uncomputable_friction_is_refused_rather_than_assumed_cheap():
    assert _state(friction=None, signal=_signal(0.99)).state == "NO"


def test_a_contract_over_the_cap_is_refused():
    s = _state(cost=900.0, signal=_signal(0.99))
    assert s.state == "NO" and "900" in s.why


def test_a_contract_failing_the_liquidity_gate_is_refused():
    """R3's own predicate, imported rather than reimplemented."""
    thin = _quote(bid=0.20, ask=0.30, open_interest=5)
    assert _state(quote=thin, signal=_signal(0.99)).state == "NO"


def test_an_ask_over_the_cap_downgrades_a_buy_to_close():
    """The proposer's second affordability test is on the ASK, not the mid.

    A contract at mid $7.90 and ask $8.20 clears the funnel and is dropped by
    `app.py`'s own check. Rendering it BUYING would promise an order that is
    never proposed.
    """
    s = _state(cost=790.0, ask_cost=820.0, cap=800.0, signal=_signal(0.60))
    assert s.state == "CLOSE"
    assert "ask" in s.why


def test_a_level_that_forbids_opening_collapses_every_candidate():
    """At L2 and below the engine proposes nothing at all.

    A green row while the ladder forbids opening would be the most misleading
    state on the page.
    """
    assert _state(signal=_signal(0.99), may_open=False).state == "UNSCORED"


def test_a_held_position_survives_a_level_that_forbids_opening():
    """It is still held, and exits still run at every level but L0."""
    s = _state(held_quantity=1, may_open=False)
    assert s.state == "HELD"


# ------------------------------------------------------------------ ordering
def test_the_states_sort_strongest_intent_first():
    assert ORDER[0] == "HELD" and ORDER[1] == "BUYING"
    assert ORDER[-1] == "UNSCORED", "unknown sorts last, never among the noes"
    assert _state(signal=_signal(0.60)).rank < _state(signal=_signal(0.20)).rank


def test_one_contract_yields_one_row_at_its_highest_confidence():
    """`/api/signals` once emitted one row per news cluster x top-3 contracts.

    One symbol appeared several times with a different confidence each, and any
    join picked whichever came first in an order nobody controlled.
    """
    idx = index_signals([_signal(0.31), _signal(0.72), _signal(0.55)])
    assert len(idx) == 1
    assert idx[OCC].confidence == pytest.approx(0.72)


def test_the_state_never_reads_the_action_field():
    """`action` is decided against whatever threshold the caller passed.

    The endpoint that used to feed this called `rank_contracts` with none at
    all, so every action was judged at the module default of 0.75 while the
    response reported a 0.44 bar. The state is computed from `confidence`
    against the threshold actually in force.
    """
    import inspect

    import tbot.web.buystate as mod

    src = inspect.getsource(mod.buy_state)
    assert ".action" not in src, \
        "buy_state reads `action`, which encodes a threshold it did not choose"
