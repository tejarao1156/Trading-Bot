"""R22 in the rule loop's session replay (L3-5 of W3-LEARN, wave 3): no opposite-side ``long_term`` lot while one is held.

The mistake it guards: R22 (``risk.rules.r22_long_term_one_side``) reads ``AccountState.long_term_open_rights``,
and the rule loop's replay never filled that field. R22 is in the live rule list, so the replay ran it, and it
passed every candidate because it saw an empty set. A replayed ``long_term`` rule bought a put beside its own open
call (the same session, and the night after), where the live bot refuses: the nightly loop would grade a rule on
trades the bot cannot make. The same silent-parity gap R20 and R21 had until T1.4 (17 Nov 2026).

Every test is named after the mistake. The end-to-end tests run one synthetic session through
``replay.replay_session`` (the chain of ``tests/_rule_replay_support``: calls and puts at two expiries, a recorded
book every third minute) on a path built to flip the direction while a call lot is open.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import inspect
import re
import textwrap

import pytest

import tbot.risk.rules as live_rules
from tbot.config import DEFAULTS, load_config
from tbot.data.chain import ChainSnapshot, parse_occ_symbol
from tbot.engine import _open_lot_right
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.order import UNKNOWN_RIGHT, Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import RULES, RuleContext
from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.shadow_learning.rules.research import controls, replay
from tbot.storage.config_table import NEVER_SHARED
from tests._rule_replay_support import history_end, make_frozen, make_rule, rising_open
from tests.test_long_term_capital_envelope import OPEN, OPENED_EARLIER, _cfg, _engine
from tests.test_long_term_exit_isolation import bought
from tests.test_risk_rules import quote
from tests.test_rule_replay_session import D1, D2, EVERY, FLOAT, World

SWITCH = "long_term_one_side_only"
CALL = "TSLA260925C00440000"
CALL_B = "TSLA260925C00450000"
PUT = "TSLA260925P00340000"


# ------------------------------------------------------------------------------ the synthetic sessions
def _flip_path() -> list[float]:
    """A session whose direction flips in nine minutes: up 0.28% from the open at minute 7 (a call), then down
    through the open to 0.4% under it (a put). One bar a minute, 390 bars."""
    start = history_end()
    return [start * (1 + 0.0004 * (i + 1)) if i < 7
            else max(start * 0.996, start * (1 + 0.0028 - 0.0015 * (i - 6)))
            for i in range(390)]


def _envelope_frozen(*, drop: str | None = None, **over) -> FrozenConfig:
    """The shipped defaults with an envelope wide enough for a call and a put ($4,000), so R21 is not what
    refuses the put; ``drop`` removes a key, as a freeze made before that key existed has none."""
    values = {k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED}
    values["long_term_same_day_only"] = False
    values["long_term_capital_dollars"] = 4000.0
    values["long_term_first_entry_min"] = 1.0      # 27 Nov 2026 (R23): these buys are at 09:3x ET, before the 09:50 cut; the old rule (1.0) is what they test
    values.update(over)
    if drop is not None:
        values.pop(drop)
    return FrozenConfig(values)


def _plan(frozen: FrozenConfig) -> interpret.Plan:
    rule = make_rule("long_term@base", frozen, risk={"entries_per_day": 5})
    return interpret.plan_for(rule, float_dollars=FLOAT)


def _same_day(tmp_path, frozen: FrozenConfig):
    """One session: a call at 09:40 ET, then the flip. Returns the rule's session result."""
    world = World(tmp_path)
    world.path(D2, _flip_path())
    world.book(D2, EVERY)
    world.write()
    plan = _plan(frozen)
    result = replay.replay_session(world.freeze(D2), [plan], replay.CarryState())
    return result.rules[replay.rule_key(plan)]


def _two_nights(tmp_path, frozen: FrozenConfig):
    """Night one: a rising open buys calls that the rule carries. Night two: a falling open of the same size."""
    world = World(tmp_path)
    up = rising_open() + [rising_open()[-1]] * 330
    last = up[-1]
    world.path(D1, up)
    world.path(D2, [last * (1 - 0.006 * min(i + 1, 20) / 20) for i in range(60)] + [last * 0.994] * 330)
    world.book(D1, EVERY)
    world.book(D2, EVERY)
    world.write()
    plan = _plan(frozen)
    state = replay.CarryState()
    one = replay.replay_session(world.freeze(D1), [plan], state).rules[replay.rule_key(plan)]
    two = replay.replay_session(world.freeze(D2), [plan], state).rules[replay.rule_key(plan)]
    return one, two


def _rights(rs) -> list[str]:
    return [lot["right"] for lot in rs.lots_opened]


# ------------------------------------------------------------------------ the mistake, end to end
def test_the_replay_bought_a_put_beside_a_call(tmp_path):
    rs = _same_day(tmp_path, _envelope_frozen())
    assert rs.judged
    assert _rights(rs) == ["C"], f"a put was bought beside the call: {_rights(rs)}"
    assert rs.refusals.get("R22", 0) > 0, dict(rs.refusals)
    assert not rs.refusals.get("R21"), "the fixture is wrong: the envelope refused it, not R22"


def test_a_carried_call_lot_blocked_a_put_the_next_night(tmp_path):
    one, two = _two_nights(tmp_path, _envelope_frozen())
    assert one.lots_open_at_end and {lot["right"] for lot in one.lots_open_at_end} == {"C"}
    assert two.lots_opened == [], f"a put was bought beside the carried call: {_rights(two)}"
    assert two.refusals.get("R22", 0) > 0, dict(two.refusals)
    assert not two.refusals.get("R21"), "the fixture is wrong: the envelope refused it, not R22"


def test_a_frozen_config_without_the_r22_switch_turned_the_rule_off(tmp_path):
    """The 8 rules registered on 19 Nov carry a freeze made before ``long_term_one_side_only`` existed. A freeze
    that does not say is the shipped default, ON (the rule only refuses): not "off", and not a crash."""
    frozen = _envelope_frozen(drop=SWITCH)
    assert SWITCH not in frozen
    rs = _same_day(tmp_path, frozen)
    assert _rights(rs) == ["C"] and rs.refusals.get("R22", 0) > 0, (_rights(rs), dict(rs.refusals))


def test_the_replay_ignored_the_freezes_own_r22_switch(tmp_path):
    """A freeze that says ``False`` (a host row cannot: the pin holds it True) is obeyed, as the live rule obeys
    its config, so the put is bought; this is the control that makes the two tests above mean R22."""
    rs = _same_day(tmp_path, _envelope_frozen(**{SWITCH: False}))
    assert _rights(rs) == ["C", "P"], _rights(rs)
    assert not rs.refusals.get("R22")


# --------------------------------------------------------------------- parity with the live engine
def _live_state(held: dict[str, str]):
    pf = Portfolio(starting_cash=10_000.0)
    ltlog = LongTermLog(path=None)
    marks: dict[str, float] = {}
    for occ, side in held.items():
        bought(pf, occ, 5.00, OPENED_EARLIER)
        ltlog.note_entry(dt.date(2026, 8, 20), occ=occ, filled_at=OPENED_EARLIER, side=side, qty=1)
        marks[occ] = 5.00
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80, quotes=[])
    eng = _engine(pf, snap, ltlog, _cfg(), marks, propose=lambda *_: [])
    return eng._account_state(OPEN, {})


def _lot(occ: str, n: int, **over) -> replay.Lot:
    """An open lot of ``occ`` bought at $5.00; ``over`` replaces a field (``right=None`` is a lot with no right)."""
    try:
        _root, expiry, parsed, strike = parse_occ_symbol(occ)
    except ValueError:
        expiry, parsed, strike = dt.date(2026, 9, 25), "", 0.0
    lot = replay.Lot(
        rule_key="k", lot_no=n, occ=occ, right=parsed, strike=strike, expiry=expiry, opened_at=OPENED_EARLIER,
        opened_session=OPENED_EARLIER.date(), entry_ask=5.00, entry_mid=None, entry_spread=None, buy_fees=0.0)
    return dataclasses.replace(lot, **over)


def _replay_state(held: list[replay.Lot]):
    plan = _plan(_envelope_frozen())
    cfg = replay._replay_config(plan)
    run = replay._Run(plan=plan, key="k", cfg=cfg, book=replay._ReplayBook.opened(cfg),
                      state=replay.RuleState(), session=OPEN.date(), open_lots=list(held))
    return replay._account(run, OPEN, {}, plan), plan


def _candidate(right: str) -> OrderIntent:
    occ = CALL if right == "C" else PUT
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 9, 25), strike=440.0 if right == "C" else 340.0,
              right=right, bid=4.90, ask=5.00, last=4.95, delta=0.35 if right == "C" else -0.35,
              open_interest=500)
    return OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=5.00, submitted_at=OPEN,
                       profit_target=75.0, quote_age_s=10.0, underlying_age_s=5.0,
                       meta={"strategy": "long_term"})


HELD_CASES = {
    "nothing": {},
    "a call": {CALL: "call"},
    "a put": {PUT: "put"},
    "a call and a put": {CALL: "call", PUT: "put"},
    "two calls": {CALL: "call", CALL_B: "call"},
    "an unreadable symbol": {"NOT-AN-OCC-SYMBOL": "call"},
}


@pytest.mark.parametrize("held", HELD_CASES.values(), ids=HELD_CASES.keys())
def test_the_rule_loop_replay_and_the_live_engine_disagreed_about_r22(held):
    """The same open lots, read by the live engine's account state and by the replay's: the same sides, the
    same cost (so a lot is in both numbers or in neither), and so the same verdict for either candidate."""
    live = _live_state(held)
    lots = [_lot(occ, n) for n, occ in enumerate(held, start=1)]
    replayed, _p = _replay_state(lots)
    assert replayed.long_term_open_rights == live.long_term_open_rights, (
        replayed.long_term_open_rights, live.long_term_open_rights)
    assert replayed.long_term_open_cost == pytest.approx(live.long_term_open_cost)
    assert live.long_term_open_rights == frozenset(_open_lot_right(occ) for occ in held)
    config = dict(load_config(env={}))
    for right in ("C", "P"):
        intent = _candidate(right)
        verdicts = [live_rules.r22_long_term_one_side(
            intent, RuleContext(account=state, config=config, now=OPEN, asof=OPEN.date())).passed
            for state in (live, replayed)]
        assert verdicts[0] is verdicts[1], (right, verdicts)


def test_a_lot_with_no_readable_side_was_called_no_lot():
    """Unknown is not "no lot": a lot whose right is neither C nor P is the live engine's ``UNKNOWN_RIGHT``,
    which makes R22 refuse every long_term buy beside it."""
    for bad in ("", "X", None, "call"):
        state, _p = _replay_state([_lot(CALL, 1, right=bad)])
        assert state.long_term_open_rights == frozenset({UNKNOWN_RIGHT}), (bad, state.long_term_open_rights)
    lower, _p = _replay_state([_lot(CALL, 1, right="c")])
    assert lower.long_term_open_rights == frozenset({"C"}), "a lower-case right is read, not called unknown"


def test_a_closed_lot_still_held_the_side():
    """The set follows the lots OPEN now: once the call is sold the put is allowed again, read fresh for every
    candidate (CLAUDE.md section 4), as the live producer reads the book."""
    held, _p = _replay_state([_lot(CALL, 1)])
    assert held.long_term_open_rights == frozenset({"C"})
    gone, _p = _replay_state([])
    assert gone.long_term_open_rights == frozenset()


def test_a_plan_that_is_not_long_term_was_given_a_side_to_hold():
    """R22 acts only on a long_term order. Another base's replay hands the book no side, so a stray lot of
    another plan cannot refuse anything through this field."""
    rule = make_rule("macd_rsi@base", make_frozen())
    plan = interpret.plan_for(rule, float_dollars=FLOAT)
    assert not plan.is_long_term
    cfg = replay._replay_config(plan)
    run = replay._Run(plan=plan, key="k", cfg=cfg, book=replay._ReplayBook.opened(cfg),
                      state=replay.RuleState(), session=OPEN.date(), open_lots=[_lot(CALL, 1)])
    assert replay._account(run, OPEN, {}, plan).long_term_open_rights == frozenset()


# ----------------------------------------------------------------------- controls bypass the engine
def test_a_random_control_was_refused_by_r22(tmp_path):
    """Matched random controls are not orders the rule placed: no risk engine, no book limit. Arm R draws both
    sides beside the rule's own call lot, and R22 must not touch them (it would shrink the control's sample and
    bias the paired score). Structure and behaviour."""
    world = World(tmp_path)
    world.path(D2, rising_open() + [rising_open()[-1]] * 330)
    world.book(D2, EVERY)
    world.write()
    rule = make_rule("long_term@one_a_day", make_frozen())
    plan = interpret.plan_for(rule, float_dollars=FLOAT)
    state = replay.CarryState()
    rs = replay.replay_session(world.freeze(D2), [plan], state).rules[replay.rule_key(plan)]
    held = state.rule(replay.rule_key(plan)).open_lots
    assert len(held) == 1 and held[0].right == "C", "the fixture is wrong: the rule holds one call"
    ctl = state.rule(f"{replay.rule_key(plan)}#controls").open_lots
    assert {lot.right for lot in ctl if lot.arm == "R"} == {"C", "P"}, (
        "arm R opened a put beside the rule's call: no R22 on a control")
    assert not rs.refusals.get("R22")
    for fn in (replay._fill_control, replay._observe_controls, replay._plan_controls, controls.draw):
        names = {n.id for n in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(fn))))
                 if isinstance(n, ast.Name)}
        assert not names & {"_account", "_risk_verdict", "evaluate", "RULES"}, (fn.__name__, names)


# ----------------------------------------------------------------------------------- the gate note
def test_the_interpret_note_said_r21_was_the_last_rule():
    """The gate table the report prints said "R1-R21" and "R20/R21" after R22 joined the live rule list: it
    said the replay stopped one rule short. The range is held to the live list, so R23 will fail it too."""
    top = max(int(m.group(1)) for fn in RULES if (m := re.match(r"r(\d+)_", fn.__name__)))
    assert top >= 22
    names = [g.gate for g in interpret._COMMON_GATES]
    assert f"R1-R{top} risk engine" in names, names
    long_term = {g.gate: g for g in interpret.GATE_TABLES["long_term"]}
    assert "R20/R21" not in long_term, "the long_term note still stops at R21"
    row = long_term["R20/R21/R22"]
    assert row.status == "replayed" and "one side" in row.note, row
    assert "R22" in inspect.getsource(interpret.Plan.order_tag.fget), (
        "the order_tag docstring still says R20 and R21 are the only long_term rules")
