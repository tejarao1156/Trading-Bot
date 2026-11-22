"""LONG-TERM-GATE-FIRST-SHADOW (wave 3, row 17), proposer side: ``app._long_term_gate_first_carrier``.

Driven through the REAL ``_long_term_intents`` (the harness of
``tests/test_long_term_bought_whatever_direction_the_opening_drive_read.py``). The mistakes they guard:
the shadow changing the live intent or the cycle's texts, a fault while building the alternatives costing
the live intent, a result object with no such field costing it, an alternative that is not priced and
tagged as the live intent is, and the carrier built on a prod profile or with the switch off.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging

import pytest

import tbot.app as app_module
from tbot.app import _long_term_intents
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.paper_trading.risk.long_term_gate_first import (
    GATE_FIRST_MAX_EXAMINED,
    GateFirstAlternatives,
)
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.web.api import DashboardState
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import AT, DAY, tape
from tests.test_risk_rules import quote

GF = "long_term_gate_first_shadow_enabled"
EXPIRY = DAY + dt.timedelta(days=28)
# five calls close to the 28-day, 0.35-delta target, best first in the picker's own order
CALLS = [quote(occ_symbol=f"TSLA261208C00{410 + 5 * n}000", expiry=EXPIRY, strike=410.0 + 5 * n, right="C",
               delta=round(0.35 - 0.02 * n, 2), bid=4.00 - 0.1 * n, ask=4.10 - 0.1 * n, open_interest=500)
         for n in range(5)]


def _snapshot(quotes=None) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=AT, ingest_ts=AT, spot=400.0, quotes=list(quotes or CALLS))


def _run(*, overrides=None, result=None, quotes=None):
    config = {**load_config({"TBOT_LONG_TERM_ENABLED": "true"}), **(overrides or {})}
    result = result if result is not None else CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    intents = _long_term_intents(_snapshot(quotes), result, config=config, state=DashboardState(),
                                 log=LongTermLog(path=None), asof=DAY, bar_stage=tape(DAY, AT, 401.0))
    return intents, result


def test_the_gate_first_carrier_changed_the_live_intent():
    on, on_result = _run(overrides={GF: True})
    off, off_result = _run(overrides={GF: False})
    assert len(on) == 1 and on == off, "the live intent differs with the shadow on"
    assert on_result.errors == off_result.errors
    assert on_result.long_term_alternatives is not None and off_result.long_term_alternatives is None


def test_the_alternatives_are_the_pickers_next_choices_priced_and_tagged_like_the_live_intent():
    intents, result = _run(overrides={GF: True})
    live = intents[0]
    carrier = result.long_term_alternatives
    assert isinstance(carrier, GateFirstAlternatives) and carrier.ranked_total == 5
    assert live.legs[0].quote.occ_symbol == CALLS[0].occ_symbol
    assert [i.legs[0].quote.occ_symbol for i in carrier.intents] == [q.occ_symbol for q in CALLS[1:]]
    for alt in carrier.intents:
        q = alt.legs[0].quote
        assert alt.limit_price == q.ask and alt.quantity == live.quantity
        assert alt.profit_target == pytest.approx(0.15 * q.ask * 100.0)
        assert alt.underlying_age_s == live.underlying_age_s
        assert alt.meta["strategy"] == "long_term" and alt.meta["gate_first_shadow"] is True
        assert q.occ_symbol in alt.meta["headline"]
        assert alt.meta["long_term"]["delta"] == q.delta and alt.meta["long_term"]["direction"] == "up"
        assert alt.meta["long_term"]["cost"] == pytest.approx(q.ask * 100.0)
        assert alt.meta["greeks"]["delta"] == q.delta
    assert "gate_first_shadow" not in live.meta, "the live intent's own meta was marked"
    assert live.meta["long_term"]["delta"] == CALLS[0].delta, "the live meta was overwritten by an alternative"


def test_the_gate_first_carrier_was_cut_at_the_cap():
    many = [quote(occ_symbol=f"TSLA261208C00{300 + n}000", expiry=EXPIRY, strike=300.0 + n, right="C",
                  delta=0.35, bid=2.00, ask=2.05, open_interest=500) for n in range(60)]
    intents, result = _run(overrides={GF: True}, quotes=many)
    assert len(result.long_term_alternatives.intents) == GATE_FIRST_MAX_EXAMINED + 1
    assert result.long_term_alternatives.ranked_total == GATE_FIRST_MAX_EXAMINED + 2
    names = [i.legs[0].quote.occ_symbol for i in result.long_term_alternatives.intents]
    assert len(set(names)) == len(names) and intents[0].legs[0].quote.occ_symbol not in names


def test_the_carrier_kept_a_cooled_off_contract():
    cooled = {CALLS[1].occ_symbol: object()}
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    result.cooled_off = cooled
    _, result = _run(overrides={GF: True}, result=result)
    names = [i.legs[0].quote.occ_symbol for i in result.long_term_alternatives.intents]
    assert CALLS[1].occ_symbol not in names and len(names) == 3


@pytest.mark.parametrize("overrides", [{GF: False}, {GF: 1}, {GF: "true"}, {GF: None}])
def test_the_carrier_was_built_with_the_switch_off(overrides):
    """Only the real True builds it."""
    intents, result = _run(overrides=overrides)
    assert len(intents) == 1
    assert result.long_term_alternatives is None, overrides


@pytest.mark.parametrize("profile", ["prod", "production", None, "", "Paper"])
def test_the_carrier_was_built_on_a_prod_profile(profile):
    """The second lock behind the pin, called directly (a prod profile reads no direction, so the proposer
    never gets this far there): anything but the exact profile `paper` builds nothing."""
    intents, _ = _run(overrides={GF: True})
    live = intents[0]
    config = {**load_config({"TBOT_LONG_TERM_ENABLED": "true"}), GF: True, "profile": profile}
    from tbot.paper_trading.compute.long_term import profile_from_config

    carrier = app_module._long_term_gate_first_carrier(
        live, _snapshot(), config=config, direction="up", asof=DAY, profile=profile_from_config(config),
        held=(), cooled={})
    assert carrier is None, profile


def test_a_fault_while_building_the_alternatives_cost_the_live_intent(monkeypatch, caplog):
    monkeypatch.setattr(app_module, "_GATE_FIRST_CARRIER_FAULTS", set())
    clean, _ = _run(overrides={GF: False})

    def boom(*_a, **_k):
        raise RuntimeError("ranking fault")

    monkeypatch.setattr(app_module, "long_term_rank_contracts", boom)
    with caplog.at_level(logging.ERROR):
        hit, result = _run(overrides={GF: True})
        again, _ = _run(overrides={GF: True})
    assert hit == clean and again == clean
    assert result.long_term_alternatives is None
    assert len([r for r in caplog.records if "gate-first" in r.getMessage()]) == 1, "once per cause"


def test_a_result_with_no_alternatives_field_cost_the_live_intent():
    class Bare:
        """A result object with only the attributes the proposer's older callers gave it."""

        __slots__ = ("at", "cooled_off", "errors")

        def __init__(self):
            self.at, self.errors, self.cooled_off = AT, [], {}

    clean, _ = _run(overrides={GF: False}, result=Bare())
    hit, _ = _run(overrides={GF: True}, result=Bare())
    assert len(hit) == 1 and hit == clean


def test_the_live_pick_call_stayed_in_the_proposer(monkeypatch):
    """The live intent is still picked by `pick_contract` itself: a ranking that disagrees with it moves nothing."""
    real = app_module.long_term_pick_contract
    calls = []

    def spy(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(app_module, "long_term_pick_contract", spy)
    monkeypatch.setattr(app_module, "long_term_rank_contracts", lambda *a, **k: list(reversed(CALLS)))
    intents, _ = _run(overrides={GF: True})
    assert calls and intents[0].legs[0].quote.occ_symbol == CALLS[0].occ_symbol


def test_the_alternatives_dataclass_is_what_the_engine_reads():
    assert {f.name for f in dataclasses.fields(GateFirstAlternatives)} == {"intents", "ranked_total"}
