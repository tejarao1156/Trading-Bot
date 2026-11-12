"""R2 capped the *order* and called it a position cap.

The mistake: :class:`AccountState` carried ``open_positions`` as a bare count
and nothing else about what the book held, and ``r2_max_position`` tested only
the arriving ``intent.net_debit`` against ``equity x max_position_fraction``.
Positions are keyed on the contract, so six lots of one symbol are *one*
position and the count never moved. Three separate one-lot orders for the same
contract each passed independently, and passed all eighteen rules with them.

Reproduced by execution before the fix, on a $1,000 float with the $142
contract this suite uses: lots 1-6 all ALLOWED, one contract reaching **$852.00
= 3.41x the $250 cap = 85.2% of the float**, and the first refusal coming from
R15's 95% portfolio ceiling rather than from the per-position cap that exists
for exactly this. On the live book ``TSLA260925C00397500`` reached a $294.00
basis against a $233.02 cap (126%) and ``TSLA260928C00390000`` $466.00 (200%).

Every test here fails with the defect reinstated. The mutations are recorded in
the group's report.
"""
import ast
import datetime as dt
import pathlib

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.order import AccountState, Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import RULES, RuleContext, evaluate, r2_max_position
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio, record_order
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import ASOF, TRADING_TS, quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)

# The contract the rest of the suite prices: $1.42 ask, so $142.00 a lot
# against a $250.00 cap on a $1,000 float. Two lots is $284.00 and over it.
LOT = 142.0
CAP = 250.0
FLOAT = 1000.0


# --------------------------------------------------------------- scaffolding
def _intent(qty: int = 1) -> OrderIntent:
    q = quote(bid=1.38, ask=1.42, last=1.40)
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=qty, limit_price=1.42,
        submitted_at=TRADING_TS, profit_target=q.round_trip_friction() * 10 * qty,
        quote_age_s=60.0, underlying_age_s=5.0,
    )


def _account(held: dict[str, float] | None, **kw) -> AccountState:
    base = dict(equity=FLOAT, cash=FLOAT, buying_power=FLOAT,
                account_type="margin", friction_spent_today=0.0,
                maintenance_excess=FLOAT, open_positions=0,
                held_cost_by_occ=held)
    base.update(kw)
    return AccountState(**base)


def _ctx(account: AccountState) -> RuleContext:
    cfg = load_config(env={}) | LEGACY_FRIDAY
    return RuleContext(account=account, config=cfg, now=TRADING_TS, asof=ASOF)


def _ladder() -> CapabilityLadder:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.get("chain").record_success(OPEN.astimezone(dt.UTC),
                                    content_ts=OPEN.astimezone(dt.UTC))
    lad = CapabilityLadder(reg)
    lad.evaluate(OPEN, market_open=True)
    lad.evaluate(OPEN, market_open=True)
    return lad


def _engine(portfolio: Portfolio, snapshot=None, **kw) -> Engine:
    defaults = dict(
        ladder=_ladder(), portfolio=portfolio, broker=SimulatedBroker(clock=OPEN),
        config=load_config(env={}) | LEGACY_FRIDAY, fetch_news=lambda now: [],
        fetch_chain=lambda now: snapshot, propose=lambda *a: [], dry_run=True,
    )
    defaults.update(kw)
    return Engine(**defaults)


def _fill(pf: Portfolio, occ: str, qty: int, price: float, key: str,
          at: dt.datetime = OPEN) -> None:
    pf.apply_fill(Fill(occ_symbol=occ, quantity=qty, price=price, fees=0.0,
                       filled_at=at, venue="simulator"), fill_key=key)


# -------------------------------------------------------------- the defect
def test_three_one_lot_orders_for_the_same_contract_each_passed_the_same_cap():
    """The defect itself: independence, one lot at a time.

    Each order is $142 against a $250 cap, so each passes on its own -- and
    that was all R2 ever asked. The position it leaves behind is $426, which is
    1.70x the cap and 42.6% of the float.
    """
    occ = _intent().legs[0].quote.occ_symbol
    held = 0.0
    allowed = []
    for _lot in range(3):
        v = r2_max_position(_intent(), _ctx(_account({occ: held})))
        allowed.append(v.passed)
        if not v.passed:
            break
        held += LOT

    assert allowed == [True, False], (
        f"the second lot of the same contract must be refused; got {allowed}")
    assert held == pytest.approx(LOT), "only one lot may be held"


def test_a_bare_open_position_count_could_not_see_concentration():
    """Why the count beside it was never going to catch this.

    Six lots of one symbol is one position, so ``open_positions`` reads 1 all
    the way up. Anything relying on that number to notice concentration is
    reading a field that cannot express it.
    """
    pf = Portfolio(starting_cash=FLOAT)
    occ = _intent().legs[0].quote.occ_symbol
    for lot in range(6):
        _fill(pf, occ, 1, 1.42, key=f"lots:{lot}")

    account = _engine(pf)._account_state(OPEN, {})
    assert account.open_positions == 1, "the count cannot express six lots"
    assert account.held_cost(occ) == pytest.approx(6 * LOT), (
        "the per-contract basis can, and must")


def test_the_whole_holding_is_what_the_cap_is_tested_against():
    """The fix, stated as the inequality it is: held + this order <= cap."""
    occ = _intent().legs[0].quote.occ_symbol

    inside = r2_max_position(_intent(), _ctx(_account({occ: CAP - LOT})))
    assert inside.passed, str(inside)

    over = r2_max_position(_intent(), _ctx(_account({occ: CAP - LOT + 0.01})))
    assert not over.passed
    assert "already" in over.detail and "$250" in over.detail, over.detail


def test_all_eighteen_rules_pass_on_a_second_lot_of_a_held_contract():
    """The headline: every gate, not only R2, used to wave the second lot past."""
    occ = _intent().legs[0].quote.occ_symbol
    d = evaluate(_intent(), _ctx(_account({occ: LOT})))
    assert len(d.verdicts) == len(RULES)
    assert not d.allowed, "a second lot must not clear the whole rule set"
    assert "R2" in d.reason_codes, d.reason_codes


# ------------------------------------------------------- unknown is not zero
def test_an_unsupplied_holding_is_never_read_as_a_flat_book():
    """``None`` means nobody asked the book, and the verdict has to say so.

    A silent fallback to zero would make "the book was never consulted"
    indistinguishable from "the book was consulted and is flat" -- and zero is
    the optimistic reading of the two, which is the direction this repository
    does not default in.
    """
    unsupplied = _account(None)
    assert unsupplied.held_cost("TSLA260918C00380000") is None

    v = r2_max_position(_intent(), _ctx(unsupplied))
    assert v.passed
    assert "not supplied" in v.detail, v.detail

    over = r2_max_position(_intent(qty=3), _ctx(unsupplied))
    assert not over.passed
    assert "this order alone" in over.detail, over.detail


def test_a_supplied_mapping_without_the_symbol_really_is_nothing_held():
    """The other half: a mapping that *was* supplied is complete."""
    account = _account({"TSLA260918C00400000": 500.0})
    assert account.held_cost("TSLA260918C00380000") == 0.0
    assert r2_max_position(_intent(), _ctx(account)).passed


def test_selling_a_contract_the_book_holds_is_not_refused_by_its_own_basis():
    """A short leg reduces a holding; counting its basis would refuse the relief.

    Only legs that *add* to a holding are counted. The rule is a concentration
    cap, and an order that makes the position smaller cannot breach one.
    """
    long_q = quote(strike=380.0, occ_symbol="TSLA260918C00380000",
                   bid=1.38, ask=1.42)
    short_q = quote(strike=400.0, occ_symbol="TSLA260918C00400000",
                    bid=0.60, ask=0.62, delta=0.06, last=0.61)
    spread = OrderIntent(
        legs=[Leg(quote=long_q, side=Side.BUY), Leg(quote=short_q, side=Side.SELL)],
        quantity=1, limit_price=0.82, submitted_at=TRADING_TS,
        profit_target=3000.0, quote_age_s=60.0, underlying_age_s=5.0)

    # The book is already long the leg being sold, and deeply. If that basis
    # were added the spread would be refused for relieving the very
    # concentration the rule is about.
    account = _account({"TSLA260918C00400000": 900.0})
    v = r2_max_position(spread, _ctx(account))
    assert v.passed, v.detail

    # The leg being *bought* still counts.
    account = _account({"TSLA260918C00380000": 200.0})
    v = r2_max_position(spread, _ctx(account))
    assert not v.passed, "a long leg added to an existing holding is the case"


# ------------------------------------------------------ upstream and downstream
def test_the_engine_account_state_supplies_what_each_contract_already_cost():
    """The writer. One producer on the trading path, and it fills the field."""
    pf = Portfolio(starting_cash=FLOAT)
    _fill(pf, "TSLA260918C00380000", 2, 1.42, key="w:1")
    _fill(pf, "TSLA260918C00400000", 1, 0.61, key="w:2")

    account = _engine(pf)._account_state(OPEN, {})
    assert account.held_cost_by_occ is not None, (
        "the only producer that can reach a venue must not leave R2 blind")
    assert account.held_cost("TSLA260918C00380000") == pytest.approx(284.0)
    assert account.held_cost("TSLA260918C00400000") == pytest.approx(61.0)


def test_the_basis_is_what_was_paid_and_not_what_it_is_marked_at():
    """A losing position must not hand back room to buy more of itself.

    ``cost_basis()`` is the same unit as ``intent.net_debit``, which is what R2
    adds it to. Marking it would make a drawdown loosen a concentration cap.
    """
    pf = Portfolio(starting_cash=FLOAT)
    occ = "TSLA260918C00380000"
    _fill(pf, occ, 1, 1.42, key="m:1")

    halved = _engine(pf)._account_state(OPEN, {occ: 0.71})
    assert halved.held_cost(occ) == pytest.approx(LOT), (
        "the mark moved; what the account paid did not")


def test_the_cap_reads_the_same_instant_as_the_count_beside_it():
    """Three figures, one read of the published book.

    ``Portfolio.open_positions`` is a fresh read on every access, so the count,
    the maintenance excess and the per-contract basis must come from one list
    or a fill landing between them leaves them describing different instants.
    """
    src = pathlib.Path(__file__).resolve().parents[1] / "src/tbot/engine.py"
    tree = ast.parse(src.read_text())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_account_state")
    reads = sum(1 for n in ast.walk(fn)
                if isinstance(n, ast.Attribute) and n.attr == "open_positions"
                and isinstance(n.value, ast.Attribute)
                and n.value.attr == "portfolio")
    assert reads == 1, (
        f"_account_state reads portfolio.open_positions {reads} times; "
        f"two reads are two instants")


def test_a_lot_that_fills_mid_cycle_binds_the_next_candidate_not_the_next_tick():
    """Recomputed for every candidate, never once per tick.

    CLAUDE.md's rule, and the fix depends on it entirely: the basis R2 tests
    against has to include a lot that filled earlier in this same cycle.
    """
    pf = Portfolio(starting_cash=FLOAT)
    occ = _intent().legs[0].quote.occ_symbol
    eng = _engine(pf)

    before = eng._account_state(OPEN, {}).held_cost(occ)
    _fill(pf, occ, 1, 1.42, key="mid:1")
    after = eng._account_state(OPEN, {}).held_cost(occ)

    assert before == 0.0 and after == pytest.approx(LOT), (
        "the same engine must see the fill without a new tick")
    assert not r2_max_position(_intent(), _ctx(_account({occ: after}))).passed


def test_the_cap_still_sees_a_lot_the_book_replayed_after_a_restart(tmp_path):
    """Across a restart. The book is a projection of the fill log, so the basis is.

    Nothing about the holding lives in engine memory: ``rebuild_portfolio`` --
    the path boot runs -- rebuilds it from the ledger and ``_account_state``
    reads it fresh, so a restarted process refuses the second lot exactly as
    the first would have. This used ``Portfolio.replay``, which no process ever
    called and which is gone; see tests/test_blind_w1_portfolio.py.
    """
    occ = _intent().legs[0].quote.occ_symbol
    order = PlacedOrder(
        order_id="restart-1", idempotency_key="restart-1",
        status=OrderStatus.FILLED, intent=_intent(), submitted_at=OPEN,
        fills=[Fill(occ_symbol=occ, quantity=1, price=1.42, fees=0.0,
                    filled_at=OPEN, venue="simulator")])

    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    record_order(conn, order)
    restarted = rebuild_portfolio(conn, FLOAT)
    conn.close()
    account = _engine(restarted)._account_state(OPEN, {})
    assert account.held_cost(occ) == pytest.approx(LOT)

    v = r2_max_position(_intent(), _ctx(_account({occ: account.held_cost(occ)})))
    assert not v.passed, "a restart must not hand back the cap"


def test_no_account_state_producer_on_the_trading_path_leaves_r2_blind():
    """The guard that fails the build rather than asking anyone to remember.

    Every construction of :class:`AccountState` under ``src/`` either supplies
    ``held_cost_by_occ`` or is named here with the reason it does not. The two
    research producers cannot reach a venue -- ``LabRunner`` books are invented
    money against the internal simulator, and ``ExitReplay`` is a recording --
    and both are outside the file set this fix was allowed to touch, which is
    recorded in the group's report as the follow-up it is.

    A new producer is the thing this catches: adding one that forgets the field
    silently restores the defect on whichever path it feeds.
    """
    unwired = {
        "src/tbot/shadow_learning/research/lab.py": "LabRunner._account_state: invented money, "
                                    "internal simulator, no venue",
        "src/tbot/research/intraday_exit_replay.py":
            "ExitReplay.account_state: a recording, no venue",
    }
    root = pathlib.Path(__file__).resolve().parents[1]
    missing = []
    for path in sorted((root / "src").rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name != "AccountState":
                continue
            if any(kw.arg == "held_cost_by_occ" for kw in node.keywords):
                continue
            rel = str(path.relative_to(root))
            if rel not in unwired:
                missing.append(f"{rel}:{node.lineno}")
    assert not missing, (
        "these AccountState producers leave R2 measuring the order alone and "
        f"are not declared: {missing}")


def test_the_rule_context_is_built_inside_the_candidate_loop_not_before_it():
    """The fix is worth nothing if the account state is hoisted out of the loop.

    ``_account_state`` is what carries the per-contract basis, and it reaches
    the rules only through ``_rule_context``. Built once before the loop, every
    candidate in a tick would be judged against the book as it stood before any
    of them filled -- the same defect wearing a different hat, and the one
    CLAUDE.md already paid for when a single snapshot let six orders through on
    a budget with room for fewer.
    """
    src = pathlib.Path(__file__).resolve().parents[1] / "src/tbot/engine.py"
    tree = ast.parse(src.read_text())

    def context_calls(node) -> list[ast.Call]:
        return [n for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "_rule_context"]

    everywhere = context_calls(tree)
    assert everywhere, "nothing builds a rule context at all"

    in_a_loop = {id(c) for loop in ast.walk(tree) if isinstance(loop, ast.For)
                 for c in context_calls(loop)}
    outside = [c.lineno for c in everywhere if id(c) not in in_a_loop]
    assert not outside, (
        f"engine.py builds a rule context outside any loop at line(s) "
        f"{outside}: that is one snapshot of the account for a whole tick, so "
        f"R2 cannot see a lot that filled earlier in the same cycle")
