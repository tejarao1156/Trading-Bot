"""R17-SPAN-LIFT (plan item L1, 7 Dec 2026), through the real ``Engine.tick``: the lift reaches a real-tier ``long_term`` buy that passed the F2 gate and nothing else.

The producer of the flag is ``Engine._rule_context`` (the ``r7_enforced`` precedent): one place, one predicate, the tier read ONCE per candidate and handed to the
fresh-read judge, so the chain row's verdict and the fresh price's verdict cannot disagree about one candidate. Every test is named after the mistake it
prevents. The report date is read from the calendar; the morning is Wed 30 Dec 2026, 10:00 ET (inside the deliveries lead, before the report window).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import pathlib

import pytest

import tbot.engine as engine_module
from tbot.engine import Engine
from tbot.paper_trading.compute.long_term import event_flatten_skips_same_day_lots_from_config
from tbot.paper_trading.risk.long_term_gate_first import GateFirstAlternatives
from tbot.risk.order import Side
from tests import _entry_read_support as sup
from tests._r17_span_lift_support import (
    KEY,
    at,
    candidate,
    r17_verdicts,
    report_day,
    snapshot,
    spanning_expiry,
    with_record,
    world,
)

DEC30 = at(2026, 12, 30, 10)


def _tick(monkeypatch, intent=None, now=DEC30, **kw):
    eng, venue, pf, used = world(monkeypatch, now, intent, **kw)
    return eng, venue, pf, used, eng.tick(now)


def _r17_reasons(result) -> list[str]:
    return [v.detail for v in r17_verdicts(result) if not v.passed]


# ------------------------------------------------------------------------------------------------------ the buy
def test_his_rule_could_not_buy_its_28_day_contract_before_a_report(monkeypatch):
    """A call whose expiry is after the report, with the F2 gate's record, on a paper profile: R17 passes with the lift's words and one order goes out."""
    _eng, venue, pf, intent, result = _tick(monkeypatch)
    assert intent.legs[0].quote.expiry > report_day(DEC30)
    assert not _r17_reasons(result), _r17_reasons(result)
    (passed,) = r17_verdicts(result)
    assert passed.passed and KEY in passed.detail and "lives through" not in passed.detail
    assert len(sup.entries(result)) == 1 and pf.open_positions, (result.errors, [d.reason_codes for d in result.decisions])
    assert len(venue.submitted) == 1


def test_the_spanning_lift_reached_a_buy_that_did_not_pass_his_rule(monkeypatch):
    """No `rule` record in the intent's meta (the F2 gate did not pass, or the gate is `legacy_1m`): the spanning refusal stands. An empty record is no record."""
    for record in (None, {}):
        _eng, _venue, _pf, _i, result = _tick(monkeypatch, candidate(DEC30, spanning_expiry(DEC30), record=record))
        assert any("lives through" in text for text in _r17_reasons(result)), (record, result.errors)
        assert not sup.entries(result), record


def test_the_spanning_lift_survived_the_overnight_rollback(monkeypatch):
    _e, _v, _p, _i, result = _tick(monkeypatch, cfg_extra={"long_term_same_day_only": False})
    assert any("lives through" in text for text in _r17_reasons(result)) and not sup.entries(result)


def test_the_spanning_lift_survived_the_full_blackout_rollback(monkeypatch):
    _e, _v, _p, _i, result = _tick(monkeypatch, cfg_extra={"earnings_blackout_mode": "full"})
    assert _r17_reasons(result) and not sup.entries(result)


def test_the_lift_row_false_brought_the_block_back(monkeypatch):
    _e, _v, _p, _i, result = _tick(monkeypatch, cfg_extra={KEY: False})
    assert any("lives through" in text for text in _r17_reasons(result)) and not sup.entries(result)


def test_the_spanning_lift_reached_a_prod_profile_through_the_engine(monkeypatch):
    """A prod profile reaching the engine with the key still True (a hand-built config: the pin is the first lock) is refused by the reader: the second lock."""
    _e, _v, _p, _i, result = _tick(monkeypatch, cfg_extra={"profile": "prod"})
    assert any("lives through" in text or "blackout" in text for text in _r17_reasons(result)) and not sup.entries(result)


# ------------------------------------------------------------------------------------------------------ the predicate
def _ctx_flag(eng: Engine, intent, now=DEC30, **kw) -> bool:
    return eng._rule_context(now, {}, snapshot(now, candidate(now, spanning_expiry(now))), intent=intent, **kw).r17_span_lifted


def test_the_spanning_lift_reached_another_strategy(monkeypatch):
    eng, *_ = world(monkeypatch, DEC30)
    base = candidate(DEC30, spanning_expiry(DEC30))
    assert _ctx_flag(eng, base, tier_blocked=False) is True
    for strategy in ("opening_drive", "macd_rsi", "signal_desk", None):
        meta = {k: v for k, v in base.meta.items() if k != "strategy"}
        if strategy is not None:
            meta["strategy"] = strategy
        assert _ctx_flag(eng, dataclasses.replace(base, meta=meta), tier_blocked=False) is False, strategy
    assert _ctx_flag(eng, dataclasses.replace(base, meta=None), tier_blocked=False) is False


def test_the_spanning_lift_reached_a_sell_or_a_shadow_tier_row(monkeypatch):
    eng, *_ = world(monkeypatch, DEC30)
    base = candidate(DEC30, spanning_expiry(DEC30))
    sell = dataclasses.replace(base, legs=[dataclasses.replace(base.legs[0], side=Side.SELL)])
    assert _ctx_flag(eng, sell, tier_blocked=False) is False
    assert _ctx_flag(eng, dataclasses.replace(base, legs=[]), tier_blocked=False) is False
    assert _ctx_flag(eng, base, tier_blocked=True) is False, "a shadow-tier row was lifted"
    assert _ctx_flag(eng, base, tier_blocked=None) is True, "the tier was not read when the caller did not hand it"
    shadow, *_ = world(monkeypatch, DEC30, cfg_extra={"long_term_mode": "shadow"})
    assert _ctx_flag(shadow, base, tier_blocked=None) is False


def test_the_spanning_lift_reached_an_order_with_one_buy_leg_and_one_sell_leg(monkeypatch):
    """Review note 1 (7 Dec 2026): `all` read as `any` on the legs survived every test. A mixed order is not a buy-only order, so R17 keeps its block."""
    eng, *_ = world(monkeypatch, DEC30)
    base = candidate(DEC30, spanning_expiry(DEC30))
    sell_leg = dataclasses.replace(base.legs[0], side=Side.SELL)
    mixed = dataclasses.replace(base, legs=[base.legs[0], sell_leg])
    assert _ctx_flag(eng, mixed, tier_blocked=False) is False, "an order with a SELL leg beside a BUY leg was lifted"
    reversed_ = dataclasses.replace(base, legs=[sell_leg, base.legs[0]])
    assert _ctx_flag(eng, reversed_, tier_blocked=False) is False
    assert _ctx_flag(eng, base, tier_blocked=False) is True


def test_the_spanning_lift_needed_a_dict_record_and_not_any_value(monkeypatch):
    eng, *_ = world(monkeypatch, DEC30)
    base = candidate(DEC30, spanning_expiry(DEC30))
    for bad in (None, "", 0, 1, True, [], {}, "multi_tf"):
        lt = {**base.meta["long_term"], "rule": bad}
        assert _ctx_flag(eng, dataclasses.replace(base, meta={**base.meta, "long_term": lt}), tier_blocked=False) is False, bad
    assert _ctx_flag(eng, dataclasses.replace(base, meta={**base.meta, "long_term": "not a table"}), tier_blocked=False) is False
    assert _ctx_flag(eng, with_record(base, {"gate": "multi_tf"}), tier_blocked=False) is True


def test_a_context_built_for_no_candidate_carried_the_lift(monkeypatch):
    eng, *_ = world(monkeypatch, DEC30)
    ctx = eng._rule_context(DEC30, {}, snapshot(DEC30, candidate(DEC30, spanning_expiry(DEC30))))
    assert ctx.r17_span_lifted is False and ctx.r7_enforced is True


# ------------------------------------------------------------------------------------------------------ the tier and the fresh read
@pytest.mark.parametrize("friction_switch", [False, True])
def test_the_tier_was_read_twice_for_one_candidate(monkeypatch, friction_switch):
    """The tier is read ONCE per candidate and handed to the fresh-read judge, whether R7's exemption holds too (the paper default) or only the spanning lift
    does (`paper_friction_budget_enabled` true): a second read can disagree with the first when the settings table moves between them."""
    wall = DEC30.astimezone(dt.UTC) + dt.timedelta(seconds=20)
    entry_reads = sup.Reads([sup.result_of(sup.read_of(bid=5.10, ask=5.20, received=wall))])
    tier_reads: list[object] = []
    real = Engine._tier_blocks_submission

    def counting(self, intent):
        tier_reads.append(intent)
        return real(self, intent)

    monkeypatch.setattr(Engine, "_tier_blocks_submission", counting)
    _e, _v, pf, _i, result = _tick(monkeypatch, reads=entry_reads, cfg_extra={"paper_friction_budget_enabled": friction_switch})
    assert result.orders and pf.open_positions and entry_reads.calls, result.errors
    assert len(tier_reads) == 1, f"the tier was read {len(tier_reads)} times for one allowed candidate (friction switch {friction_switch})"


def test_the_fresh_entry_read_judged_the_spanning_half_differently(monkeypatch):
    """The fresh price is judged with the same flag and the same tier as the chain row: both contexts carry the lift, and the order goes out at the fresh ask."""
    wall = DEC30.astimezone(dt.UTC) + dt.timedelta(seconds=20)
    reads = sup.Reads([sup.result_of(sup.read_of(bid=5.10, ask=5.20, received=wall))])
    flags: list[bool] = []
    real = Engine._rule_context

    def spy(self, *args, **kwargs):
        ctx = real(self, *args, **kwargs)
        flags.append(ctx.r17_span_lifted)
        return ctx

    monkeypatch.setattr(Engine, "_rule_context", spy)
    _e, _venue, _pf, _i, result = _tick(monkeypatch, reads=reads)
    assert flags[:2] == [True, True], flags
    (order,) = sup.entries(result)
    assert order.intent.limit_price == pytest.approx(5.20) and sup.entry_read_meta(order.intent)["used"] is True, (result.errors, flags)
    assert reads.calls, "the fresh read was never asked"


# ------------------------------------------------------------------------------------------------------ the gate-first record
def test_the_gate_first_walk_judged_alternatives_without_the_lift(monkeypatch):
    """The record-only alternatives are judged on the live candidate's own context, so they share its flag: the live pick is refused by R6 (a wide spread),
    and the alternative, which also lives through the report, is the first the rules allow."""
    live = candidate(DEC30, spanning_expiry(DEC30), bid=3.00, ask=5.00)
    alt = candidate(DEC30, spanning_expiry(DEC30), occ_symbol="TSLA270129C00460000", strike=460.0, bid=2.95, ask=3.00)

    def propose(_s, _c, result):
        result.long_term_alternatives = GateFirstAlternatives(intents=(alt,), ranked_total=2)
        return [live]

    eng, _venue, _pf, _used = world(monkeypatch, DEC30, live, propose=propose, cfg_extra={"long_term_gate_first_shadow_enabled": True})
    eng.fetch_chain = lambda _now: dataclasses.replace(snapshot(DEC30, live), quotes=[live.legs[0].quote, alt.legs[0].quote])
    result = eng.tick(DEC30)
    look = result.long_term_gate_first
    assert look is not None and look.live_allowed is False, (result.errors, look)
    assert "R6" in look.live_refusing and "R17" not in look.live_refusing, look.live_refusing
    assert look.walk_end == "found" and look.first_allowed_occ == alt.legs[0].quote.occ_symbol, look


# ------------------------------------------------------------------------------------------------------ the exit side stays as it is
def test_the_deliveries_lead_flattened_a_lot_bought_today_after_the_lift():
    """30 Dec is inside the three-day lead of the Jan 2 deliveries row: a lot opened TODAY is not event-flattened (the same-day sale sells it), an earlier-day
    lot is. The lift makes this the first time it matters; it changes neither."""
    from tbot.config import load_config
    from tbot.paper_trading.compute.long_term import profile_from_config
    from tbot.paper_trading.risk import long_term_exits as lte
    from tests.test_long_term_same_day import CFG_ON, PAID

    config = {**load_config(env={}), **CFG_ON}
    assert event_flatten_skips_same_day_lots_from_config(config) is True
    event = (DEC30 + dt.timedelta(days=2)).date()
    expiry = (DEC30 + dt.timedelta(days=30)).date()

    def decide(opened_at):
        return lte.decide(now=DEC30 + dt.timedelta(minutes=5), entry_price=PAID, mark=PAID, sellable=PAID, opened_at=opened_at, expiry=expiry, config=config,
                          next_event_date=event, printed_bid=PAID, quote_age_s=5.0, profile=profile_from_config(config), close_before_end_min=20.0)

    today = decide(DEC30)
    assert today.reason is not lte.LongTermExitReason.EVENT_FLATTEN, (today.reason, today.detail)
    earlier = decide(DEC30 - dt.timedelta(days=1))
    assert earlier.reason is lte.LongTermExitReason.EVENT_FLATTEN, (earlier.reason, earlier.detail)


def test_the_lift_added_an_order_site():
    """`broker.submit(` and `OrderIntent(` are 3 and 2 in engine.py and 0 and 4 in app.py, as before the lift."""
    engine_path = pathlib.Path(engine_module.__file__)
    engine_text = engine_path.read_text()
    app_text = engine_path.with_name("app.py").read_text()
    assert (engine_text.count("broker.submit("), engine_text.count("OrderIntent(")) == (3, 2)
    assert (app_text.count("broker.submit("), app_text.count("OrderIntent(")) == (0, 4)
