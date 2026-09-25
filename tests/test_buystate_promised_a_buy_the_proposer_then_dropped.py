"""Regression for BLIND-RUN-REST3 api-2#1.

An actionable signal under the cap on the ask can still be one the proposer
drops in the very same candidate loop, on three gates that run AFTER
`is_actionable` and the ask-vs-cap check `buy_state` already applies:

    * `reprice()` finds no volatility to price the quote from -- "unrepriceable"
      (app.py, the `dropped["unrepriceable"]` branch).
    * `entry_limit()` finds the ask above what that repricing considers fair --
      "asking above fair value" (`dropped["asking above fair value"]`).
    * the capability level's own sizing (`sized_for_level`) rounds the order to
      zero contracts -- "sized to zero" (`dropped["sized to zero"]`).

Before this fix `buy_state` had no parameter through which a caller could tell
it any of the three had already happened, so a contract already refused for
one of them still painted BUYING / WOULD BUY -- exactly the failure this
module's own docstring warns about: "a colour that overstates an order is
worse than no colour at all -- it is specific, plausible and wrong".
"""
import datetime as dt

from tbot.compute.contracts import ContractRow
from tbot.compute.decision import ContractSignal
from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.web.buystate import buy_state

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


def _signal(confidence=0.60, quantity=1, **kw):
    return ContractSignal(
        row=_row(**kw), direction="up", confidence=confidence,
        news_factor=1.0, flow_factor=0.95, precedent_factor=1.0,
        regime_factor=1.0, data_factor=0.9, action="buy", quantity=quantity,
        reasons=[], blockers=[])


def _state(**kw):
    args = dict(
        occ_symbol=OCC, dte=10, cost=345.0, ask_cost=350.0, friction=12.0,
        quote=_quote(), signal=_signal(0.60), watch=None, held_quantity=0,
        threshold=0.44, cap=800.0, config=CFG, dry_run=False, may_open=True)
    args.update(kw)
    return buy_state(**args)


# --------------------------------------------------------- the three drops


def test_an_unrepriceable_signal_no_longer_renders_as_buying():
    """The proposer's repricer found no volatility to price this quote from.

    Before the fix `buy_state` had no `repriceable` parameter at all -- this
    call raised `TypeError`, proving the module could not even represent the
    proposer's own refusal, let alone honour it.
    """
    s = _state(repriceable=False)
    assert s.state == "CLOSE", (
        f"an unrepriceable signal must not render as BUYING, got {s.state}")
    assert "repric" in s.why.lower()


def test_an_ask_above_fair_value_no_longer_renders_as_buying():
    """entry_limit() found the ask above what the model considers fair.

    Distinct from the existing ask-vs-CAP check: this contract is under the
    cap on both mid and ask, and still not one the proposer would buy.
    """
    s = _state(fair_value_ok=False)
    assert s.state == "CLOSE", (
        f"an ask above fair value must not render as BUYING, got {s.state}")
    assert "fair value" in s.why.lower()


def test_a_signal_sized_to_zero_by_the_level_no_longer_renders_as_buying():
    """sized_for_level rounded the order down to nothing at this capability
    level. The row must not paint BUYING for zero contracts."""
    s = _state(sized_quantity=0)
    assert s.state == "CLOSE", (
        f"a signal sized to zero must not render as BUYING, got {s.state}")
    assert "zero" in s.why.lower()


def test_a_negative_sized_quantity_is_treated_the_same_as_zero():
    """`sized_for_level` never returns negative in practice, but the check is
    `<= 0`, matching `app.py`'s own `if qty <= 0: dropped["sized to zero"]`."""
    assert _state(sized_quantity=-1).state == "CLOSE"


# ------------------------------------------------------- requirement zero
#
# The new parameters must never manufacture a rejection out of a caller's
# absence of data. A guard that could refuse a legitimate trade -- or, here,
# mislabel a legitimate BUYING row -- must be proven not to when the caller
# simply has not computed the extra gates.


def test_a_caller_with_no_pricing_gates_to_report_still_sees_buying():
    """Today's only caller (`api.py`'s week table) has no vol surface or
    capability level at hand and never passes these parameters. Unknown is
    not a rejection: it must see exactly the BUYING it saw before this fix.
    """
    s = _state()
    assert s.state == "BUYING" and s.label == "BUYING"
    assert "60%" in s.why and "44%" in s.why


def test_a_caller_that_confirms_every_gate_gets_the_unqualified_wording():
    """When all three are explicitly known-good, the row is exactly as
    certain as the old wording claimed -- so it may say so."""
    s = _state(repriceable=True, fair_value_ok=True, sized_quantity=1)
    assert s.state == "BUYING"
    assert "nothing blocking" in s.why


def test_a_caller_with_no_pricing_gates_gets_the_qualified_wording():
    """`nothing blocking` is a claim about gates this function actually
    checked. When the caller has not run reprice()/entry_limit(), the module
    must not claim certainty it does not have."""
    s = _state()
    assert "nothing blocking" not in s.why
    assert "clears every gate this page can check" in s.why


def test_the_shown_quantity_is_the_level_adjusted_size_when_the_caller_has_it():
    """`sized_quantity`, not the raw `signal.quantity`, is what actually
    reaches the venue once the caller supplies it."""
    s = _state(signal=_signal(0.60, quantity=3), sized_quantity=1)
    assert s.state == "BUYING"
    assert s.quantity == 1


def test_dry_run_still_says_would_buy_after_every_gate_clears():
    s = _state(repriceable=True, fair_value_ok=True, sized_quantity=1,
               dry_run=True)
    assert s.state == "BUYING" and s.label == "WOULD BUY"


# ---------------------------------------------------- ordering against the
# existing certain rejections and the ask-vs-cap check


def test_an_ask_over_the_cap_still_wins_over_the_new_checks():
    """The existing ask-vs-cap gate runs first in the proposer's own loop
    (`app.py`: quote/cap, then reprice, then entry_limit, then sizing), so it
    must still be the reason given even when the new gates would also fail."""
    s = _state(cost=790.0, ask_cost=820.0, cap=800.0, repriceable=False)
    assert s.state == "CLOSE"
    assert "ask" in s.why and "$820" in s.why


def test_a_held_contract_ignores_the_new_gates_entirely():
    s = _state(held_quantity=2, repriceable=False, fair_value_ok=False,
               sized_quantity=0)
    assert s.state == "HELD"


# --------------------------- "nothing blocking" requires all three, not two
#
# Regression for the reviewer's second finding on REST3-10: `checked` used to
# be `repriceable is not None and fair_value_ok is not None`, silently
# omitting `sized_quantity`. A caller that confirmed only the first two gates
# still got the unqualified "nothing blocking" claim even though sizing was
# never checked -- the exact overstatement this module's own docstring warns
# against ("a colour that overstates an order is worse than no colour at
# all").


def test_confirming_only_two_of_three_gates_does_not_earn_nothing_blocking():
    """`sized_quantity` left at `None` (not checked) must keep the qualified
    wording even when `repriceable` and `fair_value_ok` are both confirmed
    True -- sizing was never verified, so the row cannot claim certainty
    about it."""
    s = _state(repriceable=True, fair_value_ok=True)
    assert s.state == "BUYING"
    assert "nothing blocking" not in s.why, (
        "sized_quantity was never checked; the row must not claim nothing "
        "is blocking it")
    assert "clears every gate this page can check" in s.why


def test_confirming_only_repriceable_does_not_earn_nothing_blocking():
    s = _state(repriceable=True)
    assert "nothing blocking" not in s.why


def test_confirming_only_fair_value_does_not_earn_nothing_blocking():
    s = _state(fair_value_ok=True)
    assert "nothing blocking" not in s.why


def test_confirming_only_sized_quantity_does_not_earn_nothing_blocking():
    s = _state(sized_quantity=1)
    assert "nothing blocking" not in s.why
