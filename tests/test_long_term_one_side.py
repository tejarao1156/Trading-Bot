"""LONG-TERM-ONE-SIDE (row 18 of the 20-21 Nov plan, wave 3, M3-1): R22, no opposite-side
``long_term`` lot while one is held.

The mistake it guards: nothing in ``risk.rules`` knew about sides. The live book never held a call
beside a put (0 of 29 real entries), but only the float and the cost gate stopped it: the 19 Nov
replay with a gate-first picker opened a call beside a put. R22 only refuses: it is a no-op for
every intent that is not ``long_term``'s own BUY, and it reads one input, the rights of every open
``long_term`` lot (``AccountState.long_term_open_rights``), which ``Engine._account_state`` fills
in the same pass as R21's cost sum.

Every refusal text in these tests comes from the rule function, never typed here (LESSONS,
20 Nov 2026); the one exact-text pin is the frozen contract's own example.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import logging
import pathlib

import pytest

import tbot.risk.rules as rules
from tbot.config import DEFAULTS, load_config
from tbot.data.chain import ChainSnapshot
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Fill, Portfolio
from tbot.risk.rules import LONG_TERM, RULES, evaluate
from tests.test_long_term_capital_envelope import OPEN, OPENED_EARLIER, _cfg, _engine
from tests.test_long_term_exit_isolation import bought
from tests.test_risk_rules import account, ctx, quote

KEY = "long_term_one_side_only"
CALL = "TSLA260925C00440000"
PUT = "TSLA260925P00340000"
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"


def _candidate(right: str, *, strategy: str | None = LONG_TERM, side: Side = Side.BUY,
               occ: str | None = None) -> OrderIntent:
    occ = occ or (CALL if right == "C" else PUT)
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 9, 25), strike=440.0 if right == "C" else 340.0,
              right=right, bid=4.90, ask=5.00, last=4.95, delta=0.35 if right == "C" else -0.35,
              open_interest=500)
    meta = None if strategy is None else {"strategy": strategy}
    return OrderIntent(legs=[Leg(quote=q, side=side)], quantity=1, limit_price=5.00,
                       submitted_at=OPEN, profit_target=75.0, quote_age_s=10.0,
                       underlying_age_s=5.0, meta=meta)


def _r22(intent, rights, **config):
    return rules.r22_long_term_one_side(
        intent, ctx(account=account(long_term_open_rights=frozenset(rights)),
                    config={**load_config(env={}), **config}))


# ---------------------------------------------------------------------------- the rule itself
def test_r22_is_in_the_live_rule_list_right_after_r21():
    names = [f.__name__ for f in RULES]
    assert "r22_long_term_one_side" in names, "R22 is declared but never evaluated"
    assert names.index("r22_long_term_one_side") == names.index(
        "r21_long_term_capital_envelope") + 1
    # R19 (the model's lower-only rule) was removed on 25 Nov 2026 (D12); R22 was then the last rule. 27 Nov 2026 (LONG-TERM-FIRST-ENTRY):
    # R23 follows it, so R22 is the one before the last.
    assert names.index("r22_long_term_one_side") == len(names) - 2 and names[-1] == "r23_long_term_first_entry"


@pytest.mark.parametrize("held, cand", [("C", "P"), ("P", "C")])
def test_a_put_was_bought_beside_a_held_call(held, cand):
    """Both sides, both orders: the other right is held, so the candidate is refused, by R22."""
    intent = _candidate(cand)
    verdict = _r22(intent, {held})
    assert not verdict.passed and verdict.rule == "R22", verdict
    decision = evaluate(intent, ctx(account=account(long_term_open_rights=frozenset({held})),
                                    config=load_config(env={})))
    assert "R22" in decision.reason_codes, decision


def test_the_r22_refusal_names_long_term():
    """The blockers panel labels a refusal with no "long-term" or "long_term" as "does not say
    which strategy" (web/api.py, _refusal_names_long_term). Every shape of R22's text names it, and
    the switch."""
    for intent, rights in ((_candidate("P"), {"C"}),            # opposite side
                           (_candidate("P"), {"?"}),            # a held lot's side unreadable
                           (_candidate("X"), {"C"})):           # the candidate's side unreadable
        verdict = _r22(intent, rights)
        assert not verdict.passed, (rights, verdict)
        text = verdict.detail.lower()
        assert "long-term" in text, verdict.detail
        assert KEY in verdict.detail, verdict.detail
        assert len(verdict.detail) < 400, "the refusal log cuts a detail at 400 characters"


def test_the_r22_refusal_text_was_changed_without_the_contract():
    """The frozen contract's example (docs/audit/research/w3-rows17-18-picker-r22-2026-11-21.md,
    4.7 (1)); the page and its tests rely on these words."""
    assert _r22(_candidate("C"), {"P"}).detail == (
        "a long-term put lot is already open, so a long-term call is not bought beside it "
        "(long_term_one_side_only)")
    assert _r22(_candidate("P"), {"C"}).detail == (
        "a long-term call lot is already open, so a long-term put is not bought beside it "
        "(long_term_one_side_only)")
    assert _r22(_candidate("C"), {"?"}).detail == (
        "a long-term lot is open and its side could not be read, so no long-term buy is made "
        "beside it (long_term_one_side_only)")
    assert _r22(_candidate("X"), {"C"}).detail == (
        "this long-term buy has no readable side and a long-term lot is open, so it is not "
        "bought beside it (long_term_one_side_only)")


@pytest.mark.parametrize("held, cand", [("C", "C"), ("P", "P")])
def test_r22_refused_a_second_lot_on_the_same_side(held, cand):
    """R20 and R21 allow several same-side lots (the live book held two or three puts together);
    R22 must not make that a refusal."""
    assert _r22(_candidate(cand), {held}).passed


def test_r22_refused_with_nothing_held():
    assert _r22(_candidate("P"), set()).passed
    assert _r22(_candidate("C"), set()).passed


def test_r22_refused_a_buy_when_both_sides_were_somehow_held():
    verdict = _r22(_candidate("C"), {"C", "P"})
    assert not verdict.passed
    assert "put" in verdict.detail and "call lot" not in verdict.detail, (
        "the text names the lot on the OTHER side, the one that conflicts")


def test_r22_judged_an_intent_that_is_not_long_terms():
    """The shape of R20 and R21: a no-op, answered `ok`, for every other proposer and for an exit."""
    for strategy in (None, "opening_drive", "macd_rsi", "signal_desk"):
        assert _r22(_candidate("P", strategy=strategy), {"C"}).passed, strategy
    sell = _candidate("P", side=Side.SELL)
    assert _r22(sell, {"C"}).passed, "a SELL is an exit, not an entry beside a lot"


def test_a_legless_long_term_intent_raised_out_of_r22():
    """`test_no_rule_raises_on_a_legless_intent` runs every rule on an untagged intent; this one is
    tagged. With nothing held there is nothing to be beside; with a lot held the side cannot be read,
    so it is refused: never a raise."""
    legless = dataclasses.replace(_candidate("P"), legs=[])
    assert _r22(legless, set()).passed
    refused = _r22(legless, {"C"})
    assert not refused.passed and "no readable side" in refused.detail


def test_a_candidate_with_an_unreadable_right_was_called_the_same_side():
    for bad in ("X", "", None):
        q = dataclasses.replace(_candidate("C").legs[0].quote, right=bad)
        intent = dataclasses.replace(_candidate("C"), legs=[Leg(quote=q, side=Side.BUY)])
        assert not _r22(intent, {"C"}).passed, bad
        assert _r22(intent, set()).passed, bad


def test_the_switch_off_passes_and_anything_but_false_keeps_the_rule_on():
    """Only the real boolean False switches R22 off. A `0`, a string or None is read as ON (the
    safe direction for a rule that only refuses); a missing key is ON too."""
    intent = _candidate("P")
    assert _r22(intent, {"C"}, **{KEY: False}).passed
    for not_off in (True, 0, "false", None, 1.0):
        assert not _r22(intent, {"C"}, **{KEY: not_off}).passed, not_off
    c = ctx(account=account(long_term_open_rights=frozenset({"C"})), config={})
    assert not rules.r22_long_term_one_side(intent, c).passed, "a config without the key is ON"


def test_r22_read_the_switch_through_a_frozen_config_and_raised():
    """`FrozenConfig.get` RAISES `MissingConfigKey` for a key the freeze did not record (the rule
    loop's frozen values of a rule registered before this key existed). R22 reads the key with `in`
    first, so a frozen configuration without it means ON, and nothing raises."""
    from tbot.shadow_learning.rules.frozen import FrozenConfig, MissingConfigKey

    frozen = FrozenConfig({"capital": 1000.0})
    with pytest.raises(MissingConfigKey):
        frozen.get(KEY, True)                                   # the premise
    c = ctx(account=account(long_term_open_rights=frozenset({"C"})), config=frozen)
    verdict = rules.r22_long_term_one_side(_candidate("P"), c)
    assert not verdict.passed and verdict.rule == "R22"


def test_the_rule_default_differs_from_the_shipped_default():
    assert DEFAULTS[KEY] is True
    assert rules.LONG_TERM_ONE_SIDE_KEY == KEY
    assert rules.LONG_TERM_ONE_SIDE_DEFAULT is DEFAULTS[KEY]


def test_the_unknown_right_sentinel_is_one_literal_everywhere():
    from tbot.risk.order import UNKNOWN_RIGHT

    assert UNKNOWN_RIGHT == "?"
    assert rules.UNKNOWN_RIGHT == UNKNOWN_RIGHT


# --------------------------------------------------------------- the account state: the producer
def _lot_engine(*, held: dict[str, str], cfg: dict | None = None, hook=None, propose=None,
                ltlog: LongTermLog | None = None):
    """An engine with real open lots (`held`: occ -> "call"/"put"), the long_term log noting each,
    and the chain carrying only the candidate (so no held lot is quoted and none can be sold)."""
    pf = Portfolio(starting_cash=10_000.0)
    ltlog = ltlog if ltlog is not None else LongTermLog(path=None)
    marks: dict[str, float] = {}
    for occ, side in held.items():
        bought(pf, occ, 5.00, OPENED_EARLIER)
        ltlog.note_entry(dt.date(2026, 8, 20), occ=occ, filled_at=OPENED_EARLIER, side=side, qty=1)
        marks[occ] = 5.00
    cand = _candidate("P")
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[cand.legs[0].quote])
    eng = _engine(pf, snap, ltlog, cfg or _cfg(), marks,
                  propose=propose or (lambda *_: [cand]))
    if hook is not None:
        eng.long_term_lot = hook
    return eng, pf, ltlog, marks


def test_a_flip_of_direction_while_a_lot_was_held_bought_the_other_side():
    """End to end through a real `Engine.tick`: a long_term CALL is open (real `Portfolio`, real
    `LongTermLog`), the direction has flipped, and a long_term PUT is proposed. It is refused by R22
    and nothing is bought. The control below proves it is R22 and not a blanket refusal."""
    eng, _pf, _log, _marks = _lot_engine(held={CALL: "call"})
    result = eng.tick(OPEN)
    bought_now = [o for o in result.orders if not (o.intent.meta or {}).get("exit")]
    assert not bought_now, "a put was bought beside a held call"
    codes = {c for d in result.decisions for c in d.reason_codes}
    assert "R22" in codes, codes
    assert not any(c in codes for c in ("R15", "R14", "R21", "R20")), (
        f"the fixture is wrong: another rule refused it: {codes}")


def test_control_a_second_put_beside_a_held_put_still_filled():
    eng, _pf, _log, _marks = _lot_engine(held={"TSLA260925P00350000": "put"})
    result = eng.tick(OPEN)
    assert [o for o in result.orders if not (o.intent.meta or {}).get("exit")], (
        result.errors, [d.reason_codes for d in result.decisions])


def test_the_rollback_row_let_a_put_be_bought_beside_a_held_call():
    eng, *_ = _lot_engine(held={CALL: "call"}, cfg={**_cfg(), KEY: False})
    result = eng.tick(OPEN)
    assert [o for o in result.orders if not (o.intent.meta or {}).get("exit")], (
        "with long_term_one_side_only false the rule must not refuse")


def test_an_unclassified_open_lot_was_counted_as_no_lot():
    """The hook that says which lots are long_term's RAISES for the held call. Unknown is not
    "no lot": the lot is counted (PAPER-5's rule for R21) and its right is read from its OCC, so the
    put is still refused."""
    def raising(_pos):
        raise RuntimeError("the long_term log is unreadable")

    eng, *_ = _lot_engine(held={CALL: "call"}, hook=raising)
    state = eng._account_state(OPEN, {})
    assert state.long_term_open_rights == frozenset({"C"})
    result = eng.tick(OPEN)
    assert "R22" in {c for d in result.decisions for c in d.reason_codes}


def test_a_lot_with_an_unreadable_right_was_counted_as_no_lot():
    """A held lot whose OCC symbol cannot be parsed is not a lot on no side: it is a lot on an
    unknown side, `"?"`, and every long_term buy is refused beside it."""
    eng, *_ = _lot_engine(held={"NOT-AN-OCC-SYMBOL": "call"})
    state = eng._account_state(OPEN, {})
    assert state.long_term_open_rights == frozenset({"?"})
    for right in ("C", "P"):
        assert not rules.r22_long_term_one_side(
            _candidate(right), ctx(account=state, config=_cfg())).passed


def test_another_strategys_lot_blocked_a_long_term_entry():
    """The hook answers False (another strategy's lot, or a hand-bought one): not counted, so a
    long_term put is allowed beside it (scope: long_term lots only; the operator question's
    default)."""
    eng, *_ = _lot_engine(held={CALL: "call"}, hook=lambda _pos: False)
    assert eng._account_state(OPEN, {}).long_term_open_rights == frozenset()
    result = eng.tick(OPEN)
    assert "R22" not in {c for d in result.decisions for c in d.reason_codes}


def test_the_hook_was_asked_twice_per_lot():
    """One pass in `_account_state` fills R21's cost and R22's rights: the envelope's own classification
    (`_counts_in_the_long_term_envelope`) is asked ONCE per lot. Two passes would ask it twice per lot, and a
    hook that raises would log twice. (Other readers of the hook, such as the day's trade count, are not this
    pass and are not changed.)"""
    eng, *_ = _lot_engine(held={CALL: "call", "TSLA260925P00350000": "put"})
    asked: list[str] = []
    real = eng._counts_in_the_long_term_envelope

    def counting(pos):
        asked.append(pos.occ_symbol)
        return real(pos)

    eng._counts_in_the_long_term_envelope = counting
    state = eng._account_state(OPEN, {})
    assert sorted(asked) == sorted([CALL, "TSLA260925P00350000"]), asked
    assert state.long_term_open_cost == 1000.0
    assert state.long_term_open_rights == frozenset({"C", "P"})


def test_the_held_sides_were_computed_once_per_tick_not_per_candidate():
    """Account state is recomputed for every candidate (CLAUDE.md section 4). A lot that is sold
    between two reads leaves the rights at once: a lot sold in this cycle's exit stage does not
    block the opposite entry that follows it in the same tick."""
    eng, pf, _log, _marks = _lot_engine(held={CALL: "call"})
    assert eng._account_state(OPEN, {}).long_term_open_rights == frozenset({"C"})
    pf.apply_fill(Fill(occ_symbol=CALL, quantity=-1, price=5.75, fees=0.0, filled_at=OPEN,
                       spread_at_fill=0.04), fill_key="sell-this-cycle")
    assert eng._account_state(OPEN, {}).long_term_open_rights == frozenset()


def test_a_restart_forgot_the_held_side(tmp_path):
    """The log is a file and the book is rebuilt from the ledger: a new process holding the same
    lots reads the same rights."""
    path = tmp_path / "long_term.json"
    eng, *_ = _lot_engine(held={CALL: "call"}, ltlog=LongTermLog(path=path))
    before = eng._account_state(OPEN, {}).long_term_open_rights
    eng2, *_ = _lot_engine(held={}, ltlog=LongTermLog(path=path))        # the new process's log
    pf2 = Portfolio(starting_cash=10_000.0)
    bought(pf2, CALL, 5.00, OPENED_EARLIER)                              # the rebuilt book
    eng2.portfolio = pf2
    assert before == frozenset({"C"})
    assert eng2._account_state(OPEN, {}).long_term_open_rights == before


def test_no_account_state_producer_on_the_trading_path_leaves_r22_blind():
    """The twin of the R2 guard: `Engine._account_state`, the one producer on the trading path,
    must name `long_term_open_rights` when it builds the `AccountState`."""
    tree = ast.parse((SRC / "engine.py").read_text())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_account_state")
    builds = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
              and isinstance(n.func, ast.Name) and n.func.id == "AccountState"]
    assert builds, "the premise: _account_state builds an AccountState"
    for call in builds:
        assert "long_term_open_rights" in {k.arg for k in call.keywords}, (
            "a producer that forgets the field leaves R22 blind (empty means 'no lot')")


def test_exits_run_before_the_entry_loop_so_a_lot_sold_this_cycle_is_not_held():
    src = (SRC / "engine.py").read_text()
    tick = src[src.index("    def tick("):src.index("    def _clear_to_send(")]
    assert tick.index("self._run_exits(now, marks, snapshot, started)") < tick.index(
        "decision = evaluate(intent, ctx)")


# ---------------------------------------------------------------- the three guards on the wiring
def test_the_one_side_rule_changed_a_hand_built_state_with_no_rights_field(caplog):
    """An `AccountState` built the old way (no `long_term_open_rights`) means no held side: R22
    passes. Every old producer (the Lab, the replays) is unchanged until it is given the field."""
    with caplog.at_level(logging.ERROR):
        verdict = rules.r22_long_term_one_side(_candidate("P"),
                                               ctx(account=account(), config=_cfg()))
    assert verdict.passed
    assert not caplog.records
