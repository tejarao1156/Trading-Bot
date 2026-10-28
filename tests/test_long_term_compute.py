"""LONG-TERM (27 Oct 2026): the entry side's pure functions (direction, picker, config)."""
import datetime as dt

import pytest

from tbot.compute.long_term import (
    LONG_TERM,
    DIRECTION_SOURCE_CAVEAT,
    NO_BACKTEST_CAVEAT,
    PAPER_EXPERIMENT_LINE,
    LongTermProfile,
    contract_cost,
    direction_from_drive,
    long_term_budget,
    passes_long_term_liquidity,
    pick_contract,
    profile_from_config,
)
from tbot.config import DEFAULTS, LONG_TERM_RANGES
from tests.test_risk_rules import quote


def test_the_long_term_strategy_tag_is_the_same_string_everywhere():
    from tbot.risk.rules import LONG_TERM as RULES_LONG_TERM

    assert LONG_TERM == RULES_LONG_TERM == "long_term"


# ========================================================================== direction
class _OnlyDirection:
    """An object that HAS only `.direction` -- no budget, no contract picker, nothing else.

    If `direction_from_drive` ever read anything beyond `.direction` off its argument, this
    fixture would raise `AttributeError` before any assertion runs: it is deliberately a
    narrower surface than the real `DriveReading`, not a spy that records touches.
    """

    __slots__ = ("direction",)

    def __init__(self, direction):
        self.direction = direction


def test_the_opening_drives_direction_field_was_the_only_thing_long_term_read_from_it():
    """B2.1's coupling guard: only `.direction` is ever read off the drive's reading -- proven
    by handing it an object that HAS nothing else to read (`__slots__ = ("direction",)`); any
    access to `.lab_budget`, `.select_contract` or any other field would raise `AttributeError`.
    """
    reading = _OnlyDirection("up")
    assert direction_from_drive(reading) == "up"
    reading2 = _OnlyDirection("down")
    assert direction_from_drive(reading2) == "down"
    reading3 = _OnlyDirection("none")
    assert direction_from_drive(reading3) is None


@pytest.mark.parametrize("direction,expected", [
    ("up", "up"), ("down", "down"), ("none", None), ("sideways", None),
])
def test_direction_from_drive_passes_through_only_up_or_down(direction, expected):
    assert direction_from_drive(_OnlyDirection(direction)) == expected


def test_direction_from_drive_on_an_object_with_no_direction_attribute_at_all():
    assert direction_from_drive(object()) is None
    assert direction_from_drive(None) is None


# ============================================================================ profile
def test_profile_from_config_reads_every_default():
    prof = profile_from_config({})
    assert prof.capital_dollars == DEFAULTS["long_term_capital_dollars"]
    assert prof.max_cost_per_contract == DEFAULTS["long_term_max_cost_per_contract"]
    assert prof.min_dte == DEFAULTS["long_term_min_dte"]
    assert prof.target_dte == DEFAULTS["long_term_target_dte"]
    assert prof.max_dte == DEFAULTS["long_term_max_dte"]
    assert prof.take_profit_fraction == DEFAULTS["long_term_take_profit_fraction"]
    assert prof.stop_fraction == DEFAULTS["long_term_stop_fraction"]
    assert prof.max_hold_days == DEFAULTS["long_term_max_hold_days"]
    assert prof.max_fires_per_day == DEFAULTS["long_term_max_fires_per_day"]
    assert prof.event_flatten_lead_days == DEFAULTS["long_term_event_flatten_lead_days"]


def test_a_bad_dial_falls_back_to_the_shipped_default_not_the_bad_value():
    prof = profile_from_config({"long_term_take_profit_fraction": 999.0,
                                "long_term_stop_fraction": "nope",
                                "long_term_min_dte": float("nan")})
    assert prof.take_profit_fraction == DEFAULTS["long_term_take_profit_fraction"]
    assert prof.stop_fraction == DEFAULTS["long_term_stop_fraction"]
    assert prof.min_dte == DEFAULTS["long_term_min_dte"]


def test_a_bad_fires_cap_refuses_rather_than_loosens():
    assert profile_from_config({"long_term_max_fires_per_day": -1}).max_fires_per_day == 0
    assert profile_from_config({"long_term_max_fires_per_day": "x"}).max_fires_per_day == 0
    assert profile_from_config({"long_term_max_fires_per_day": 2.5}).max_fires_per_day == 0
    # Over the bound is held AT the bound, never loosened past it.
    assert profile_from_config({"long_term_max_fires_per_day": 999}).max_fires_per_day == 5


def test_long_term_ranges_match_the_doors(monkeypatch=None):
    from tbot.compute.long_term import _RANGES

    assert _RANGES == LONG_TERM_RANGES


# ============================================================================ picker
def _profile(**kw) -> LongTermProfile:
    base = dict(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14,
               target_dte=28, max_dte=90, take_profit_fraction=0.15, stop_fraction=0.25,
               max_hold_days=45, max_fires_per_day=2, event_flatten_lead_days=3)
    base.update(kw)
    return LongTermProfile(**base)


CFG = {"max_spread_fraction": 0.05, "min_open_interest": 200, "delta_min": 0.08,
      "delta_max": 0.65}
ASOF = dt.date(2026, 10, 27)


def test_pick_contract_refuses_a_contract_outside_the_dte_band_before_ranking():
    too_short = quote(occ_symbol="TSLA261103C00400000", expiry=dt.date(2026, 11, 3),
                      right="C", delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    too_long = quote(occ_symbol="TSLA270301C00400000", expiry=dt.date(2027, 3, 1),
                     right="C", delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    in_band = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24),
                    right="C", delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    picked = pick_contract([too_short, too_long, in_band], "up", asof=ASOF, config=CFG,
                           profile=_profile())
    assert picked is in_band


def test_pick_contract_refuses_the_wrong_side_before_ranking():
    call = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    put = quote(occ_symbol="TSLA261124P00400000", expiry=dt.date(2026, 11, 24), right="P",
               delta=-0.35, ask=9.00, bid=8.90, open_interest=500)
    assert pick_contract([call, put], "up", asof=ASOF, config=CFG, profile=_profile()) is call
    assert pick_contract([call, put], "down", asof=ASOF, config=CFG, profile=_profile()) is put


def test_pick_contract_refuses_a_contract_over_the_cost_cap_before_ranking():
    cheap = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                 delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    expensive = quote(occ_symbol="TSLA261124C00300000", expiry=dt.date(2026, 11, 24), right="C",
                      delta=0.33, ask=12.00, bid=11.80, open_interest=500)
    picked = pick_contract([expensive, cheap], "up", asof=ASOF, config=CFG,
                           profile=_profile(max_cost_per_contract=1000.0))
    assert picked is cheap, "a contract over the per-contract cap was ranked ahead of one under it"


def test_pick_contract_refuses_illiquid_contracts_before_ranking():
    illiquid = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                     delta=0.35, ask=9.00, bid=8.90, open_interest=50)
    liquid = quote(occ_symbol="TSLA261124C00390000", expiry=dt.date(2026, 11, 24), right="C",
                  delta=0.38, ask=9.10, bid=9.00, open_interest=500)
    picked = pick_contract([illiquid, liquid], "up", asof=ASOF, config=CFG, profile=_profile())
    assert picked is liquid


def test_pick_contract_among_survivors_prefers_the_nearest_target_dte_then_delta():
    near = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                delta=0.35, ask=9.00, bid=8.90, open_interest=500)       # ~28 DTE
    far = quote(occ_symbol="TSLA270101C00400000", expiry=dt.date(2027, 1, 1), right="C",
               delta=0.35, ask=9.00, bid=8.90, open_interest=500)        # ~66 DTE
    assert pick_contract([far, near], "up", asof=ASOF, config=CFG, profile=_profile()) is near


def test_pick_contract_returns_none_with_no_survivors():
    assert pick_contract([], "up", asof=ASOF, config=CFG, profile=_profile()) is None


def test_pick_contract_returns_none_for_an_unreadable_direction():
    call = quote(occ_symbol="TSLA261124C00400000", expiry=dt.date(2026, 11, 24), right="C",
                delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    assert pick_contract([call], "none", asof=ASOF, config=CFG, profile=_profile()) is None
    assert pick_contract([call], None, asof=ASOF, config=CFG, profile=_profile()) is None


def test_contract_cost_is_none_for_a_non_finite_or_non_positive_ask():
    bad = quote(occ_symbol="X", ask=float("nan"))
    assert contract_cost(bad) is None
    zero = quote(occ_symbol="X", ask=0.0)
    assert contract_cost(zero) is None


def test_long_term_budget_is_the_smaller_of_the_cap_and_what_is_affordable():
    cfg = {"long_term_max_cost_per_contract": 1000.0}
    assert long_term_budget(cfg) == 1000.0
    assert long_term_budget(cfg, affordable=500.0) == 500.0
    assert long_term_budget(cfg, affordable=5000.0) == 1000.0
    assert long_term_budget(cfg, affordable=None) == 1000.0
    assert long_term_budget(cfg, affordable=float("nan")) == 1000.0


def test_the_house_line_carries_both_caveats_verbatim():
    assert DIRECTION_SOURCE_CAVEAT in PAPER_EXPERIMENT_LINE
    assert NO_BACKTEST_CAVEAT in PAPER_EXPERIMENT_LINE
    assert "UNPROVEN" in DIRECTION_SOURCE_CAVEAT
    assert "clean null" in DIRECTION_SOURCE_CAVEAT
    assert "never validated by replay" in NO_BACKTEST_CAVEAT
