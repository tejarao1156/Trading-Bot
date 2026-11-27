"""LEARNING-LOOP T1.4 part A: R20 and R21 never bound in the replay.

``risk.rules`` R16's carve-out, R20 and R21 act only on an order whose
``meta["strategy"]`` is ``"long_term"``. The replay's ``_intent`` built an
``OrderIntent`` with no meta, so a ``long_term``-sized lot ($500 to $1,000) met
R2's and R16's general caps and was refused, and the two long-term rules
answered "ok" to everything. ``_ReplayBook.account_state`` also had no
long-term counters and no per-contract held cost, so even a tagged order would
have been judged against zeros.

Every test here is named after the mistake. Each fails before the change with
``TypeError: _intent() got an unexpected keyword argument 'meta'`` (or the same
for ``account_state``), and passes after it.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tbot.config import DEFAULTS
from tbot.research.intraday_exit_replay import (
    ReplayConfig,
    _intent,
    _recorded_quote,
    _ReplayBook,
    _risk_verdict,
)
from tbot.research.opra_cache import MinuteQuote
from tbot.research.opra_symbols import ContractIdentity
from tbot.risk.exits import ExitRules
from tbot.risk.rules import RuleContext

NOW = dt.datetime(2026, 9, 22, 15, 0, tzinfo=dt.UTC)          # 11:00 ET, a Tuesday
ASOF = dt.date(2026, 9, 22)
EXPIRY = dt.date(2026, 10, 9)
LONG_OCC = "TSLA261009C00400000"
LONG_TERM = {"strategy": "long_term"}


def _cfg(**live) -> ReplayConfig:
    """The shipped defaults plus the dials a test names, never the host's settings."""
    config = {
        **DEFAULTS, "capital": 5000.0, "max_cost_per_contract": 250.0,
        "max_position_fraction": 0.40, "daily_trading_budget": 1500.0,
        "max_trades_per_day": 15, "long_term_max_fires_per_day": 2,
        "long_term_capital_dollars": 2000.0,
        "long_term_max_cost_per_contract": 1000.0, **live}
    return ReplayConfig(
        max_cost_per_contract=float(config["max_cost_per_contract"]),
        min_premium=float(config["min_premium"]),
        max_spread_fraction=float(config["max_spread_fraction"]),
        min_open_interest=int(config["min_open_interest"]),
        max_concurrent_positions=int(config["max_concurrent_positions"]),
        max_dte=int(config.get("max_dte", 45)), profile="test", live=config)


def _quote(ask: float, occ: str = LONG_OCC):
    identity = ContractIdentity(
        instrument_id=1, occ_symbol=occ, expiry=EXPIRY, right="C",
        strike=400.0, provenance="fixture")
    minute = MinuteQuote(instrument_id=1, minute_close=NOW, bid=round(ask - 0.05, 2),
                         ask=ask, bid_size=50, ask_size=50)
    return _recorded_quote(minute, identity)


def _verdict(cfg: ReplayConfig, ask: float, *, meta=None, occ: str = LONG_OCC,
             **account):
    book = _ReplayBook.opened(cfg)
    intent_kw = {} if meta is None else {"meta": meta}
    intent = _intent(_quote(ask, occ), now=NOW, cfg=cfg, rules=ExitRules(),
                     **intent_kw)
    state = book.account_state(NOW, {}, **account)
    return _risk_verdict(intent, RuleContext(
        account=state, config=cfg.rule_config(), now=NOW, asof=ASOF))


def test_r20_and_r21_never_bound_in_the_replay_because_no_intent_carried_the_strategy_tag():
    """A tagged lot at the daily cap is refused by R20; an untagged one is not."""
    cfg = _cfg()
    capped = _verdict(cfg, 5.00, meta=LONG_TERM, long_term_trades_today=2)
    assert "R20" in capped.reason_codes, capped.reason_codes
    room = _verdict(cfg, 5.00, meta=LONG_TERM, long_term_trades_today=1)
    assert "R20" not in room.reason_codes, room.reason_codes
    other = _verdict(cfg, 5.00, long_term_trades_today=2)
    assert "R20" not in other.reason_codes, (
        "R20 acts only on the long_term tag; another proposer's order is not its")

    over = _verdict(cfg, 5.00, meta=LONG_TERM, long_term_open_cost=1800.0)
    assert "R21" in over.reason_codes, over.reason_codes
    inside = _verdict(cfg, 5.00, meta=LONG_TERM, long_term_open_cost=1000.0)
    assert "R21" not in inside.reason_codes, inside.reason_codes


def test_an_untagged_long_term_sized_lot_was_refused_by_the_general_caps():
    """Without the tag R2 and R16 read the $250 general cap; with it, long_term's own.

    A $500 lot is inside ``long_term_max_cost_per_contract`` ($1,000) and far
    over ``max_cost_per_contract`` ($250). Before the tag could be carried the
    replay refused every long_term-sized lot, so it could never open one.
    """
    cfg = _cfg()
    untagged = _verdict(cfg, 5.00)
    assert "R16" in untagged.reason_codes and "R2" in untagged.reason_codes
    tagged = _verdict(cfg, 5.00, meta=LONG_TERM)
    assert "R16" not in tagged.reason_codes, tagged.reason_codes
    assert "R2" not in tagged.reason_codes, tagged.reason_codes


def test_the_intent_copies_its_meta_instead_of_sharing_the_callers_mapping():
    """The caller's mapping is never held, so a later edit cannot re-tag an order."""
    cfg = _cfg()
    given = {"strategy": "long_term"}
    intent = _intent(_quote(5.00), now=NOW, cfg=cfg, rules=ExitRules(), meta=given)
    assert intent.meta == given and intent.meta is not given
    given["strategy"] = "opening_drive"
    assert intent.meta == {"strategy": "long_term"}


def test_the_replay_account_state_dropped_the_per_contract_held_cost():
    """R2 must see what the book already holds in this contract.

    Two lots of one contract are one position to the count; only the held cost
    shows the second lot is over the cap. ``None`` is "not supplied", never
    "holds nothing", and stays the default so every old caller is unchanged.
    """
    cfg = _cfg()
    book = _ReplayBook.opened(cfg)
    held = {LONG_OCC: 200.0}
    state = book.account_state(NOW, {}, held_cost_by_occ=held)
    assert state.held_cost_by_occ == held
    assert book.account_state(NOW, {}).held_cost_by_occ is None

    blind = _verdict(cfg, 1.50)
    assert "R2" not in blind.reason_codes, "one $150 lot is inside the $250 cap"
    seen = _verdict(cfg, 1.50, held_cost_by_occ=held)
    assert "R2" in seen.reason_codes, (
        "$200 already held plus $150 more is over the $250 cap")


def test_the_replay_account_state_carries_the_long_term_counters_into_account_state():
    cfg = _cfg()
    book = _ReplayBook.opened(cfg)
    state = book.account_state(NOW, {}, long_term_trades_today=2,
                               long_term_open_cost=1800.0)
    assert state.long_term_trades_today == 2
    assert state.long_term_open_cost == pytest.approx(1800.0)


def test_the_old_call_shapes_give_the_old_intent_and_the_old_account_state():
    """Defaults reproduce today's objects field for field."""
    cfg = _cfg()
    book = _ReplayBook.opened(cfg)
    intent = _intent(_quote(5.00), now=NOW, cfg=cfg, rules=ExitRules())
    assert intent.meta == {}
    state = book.account_state(NOW, {})
    assert state.long_term_trades_today == 0
    assert state.long_term_open_cost == 0.0
    assert state.held_cost_by_occ is None


def test_the_replay_account_state_kept_the_callers_own_mapping_of_held_costs():
    """A mapping the caller goes on editing must not move a state already built.

    The loop that carries lots keeps one dict of held cost and updates it as lots
    fill; a state that shared it would read a later candidate's cost.
    """
    cfg = _cfg()
    book = _ReplayBook.opened(cfg)
    held = {LONG_OCC: 200.0}
    state = book.account_state(NOW, {}, held_cost_by_occ=held)
    held[LONG_OCC] = 999.0
    held["TSLA261009P00300000"] = 50.0
    assert state.held_cost_by_occ == {LONG_OCC: 200.0}


# ---------------------------------------------------------------- R22 (LONG-TERM-ONE-SIDE, wave 3)
PUT_OCC = "TSLA261009P00300000"


def _put_quote(ask: float):
    identity = ContractIdentity(
        instrument_id=2, occ_symbol=PUT_OCC, expiry=EXPIRY, right="P",
        strike=300.0, provenance="fixture")
    minute = MinuteQuote(instrument_id=2, minute_close=NOW, bid=round(ask - 0.05, 2),
                         ask=ask, bid_size=50, ask_size=50)
    return _recorded_quote(minute, identity)


def _side_verdict(cfg: ReplayConfig, quote, rights, *, meta=LONG_TERM):
    book = _ReplayBook.opened(cfg)
    intent = _intent(quote, now=NOW, cfg=cfg, rules=ExitRules(), meta=meta)
    state = book.account_state(NOW, {}, long_term_open_rights=rights)
    return _risk_verdict(intent, RuleContext(
        account=state, config=cfg.rule_config(), now=NOW, asof=ASOF))


def test_the_replay_bought_a_put_beside_a_call():
    """R22 binds in the replay when the caller hands over the rights of the rule's open lots: a replayed
    call lot, then a put candidate, is refused; a call beside the call is not."""
    cfg = _cfg()
    put = _side_verdict(cfg, _put_quote(5.00), frozenset({"C"}))
    assert "R22" in put.reason_codes, put.reason_codes
    call = _side_verdict(cfg, _quote(5.00), frozenset({"C"}))
    assert "R22" not in call.reason_codes, call.reason_codes
    none_held = _side_verdict(cfg, _put_quote(5.00), frozenset())
    assert "R22" not in none_held.reason_codes, none_held.reason_codes
    untagged = _side_verdict(cfg, _put_quote(5.00), frozenset({"C"}), meta=None)
    assert "R22" not in untagged.reason_codes, "R22 acts only on the long_term tag"


def test_the_intraday_replay_skipped_r22_without_saying_so():
    from tbot.research.intraday_exit_replay import _RULES_RUN, RULES_APPLIED

    assert "r22_long_term_one_side" in RULES_APPLIED
    assert "r22_long_term_one_side" in {f.__name__ for f in _RULES_RUN}
    # R23 (LONG-TERM-FIRST-ENTRY, 27 Nov 2026): classified too, a no-op for the untagged candidates this replay builds.
    assert "r23_long_term_first_entry" in RULES_APPLIED
    assert "r23_long_term_first_entry" in {f.__name__ for f in _RULES_RUN}


def test_a_replay_and_the_live_engine_disagreed_about_r22():
    """Parity: the rule this replay runs is the live function, so for the same intent, rights and
    configuration the replay's verdict and a direct call to the live rule agree, in every case."""
    import tbot.risk.rules as live

    cfg = _cfg()
    for quote in (_quote(5.00), _put_quote(5.00)):
        for rights in (frozenset(), frozenset({"C"}), frozenset({"P"}), frozenset({"C", "P"}),
                       frozenset({"?"})):
            book = _ReplayBook.opened(cfg)
            intent = _intent(quote, now=NOW, cfg=cfg, rules=ExitRules(), meta=LONG_TERM)
            state = book.account_state(NOW, {}, long_term_open_rights=rights)
            ctx = RuleContext(account=state, config=cfg.rule_config(), now=NOW, asof=ASOF)
            direct = live.r22_long_term_one_side(intent, ctx)
            replayed = _risk_verdict(intent, ctx)
            assert ("R22" in replayed.reason_codes) is (not direct.passed), (quote.right, rights)


def test_the_replay_account_state_kept_the_callers_own_set_of_rights():
    cfg = _cfg()
    book = _ReplayBook.opened(cfg)
    rights = {"C"}
    state = book.account_state(NOW, {}, long_term_open_rights=rights)
    rights.add("P")
    assert state.long_term_open_rights == frozenset({"C"})
    assert isinstance(state.long_term_open_rights, frozenset)
    assert book.account_state(NOW, {}).long_term_open_rights == frozenset(), (
        "the old call shape holds no side")
