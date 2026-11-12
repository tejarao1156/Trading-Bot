"""QUICK-PROFIT-2, F3: rank only what you can buy -- R6's friction line before the ranking.

With the operator's override R6 refuses a contract whose round-trip friction is over the smaller
of the $12 tier and the ladder's +50% of the premium, over the multiple: $3.00 at the shipped
values. That binds on 14 to 53 percent of the contracts that clear R3, and it was applied in one
place, the last: the risk engine. The opening drive ranks by HIGHEST DELTA, which is the widest
dollar spread in the band, so it picked the contract R6 then refused and proposed the same
refusal on every cycle while a contract that passes sat unexamined (21 percent of drive cycles at
a $130 budget and 61 percent at $250). CLAUDE.md: "Rank only what you can buy. Apply hard
constraints before scoring, never after."

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_conviction import _regime
from test_strategy_lab import _quote as lab_quote

from tbot.app import _no_contract_reason, build
from tbot.compute.contracts import ContractRow
from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.compute.watchlist import _is_buyable, build_watchlist
from tbot.config import DEFAULTS, load_config
from tbot.data.chain import ChainSnapshot
from tbot.ops.health import Level
from tbot.risk.cost_gate import passes_cost_gate
from tbot.risk.rules import passes_liquidity, r6_profit_target
from tbot.shadow_learning.compute.opening_drive import drive_budget, select_contract
from tbot.shadow_learning.compute.signal_desk import propose_signal_desk
from tbot.web.api import DashboardState, create_app
from tbot.web.buystate import buy_state
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.test_an_unknown_was_served_as_a_definite_answer import (
    CFG as PAGE_CFG,
)
from tests.test_an_unknown_was_served_as_a_definite_answer import (
    _publish,
    _signal,
    _snap,
)
from tests.test_opening_drive import DAY, _et, _quote, _reading, _snapshot
from tests.test_risk_rules import ctx, single_leg
from tests.test_the_drive_refusal_reason_reached_the_panel import (
    AT,
    _drive_lines,
    _propose,
)
from tests.test_watchlist import SPOT as WATCH_SPOT
from tests.test_watchlist import row as watch_row
from tests.test_watchlist import signal as watch_signal

CFG = load_config({})
EXPIRY = DAY + dt.timedelta(days=2)
SRC = Path(__file__).resolve().parents[1] / "src" / "tbot"


def _r6(q, cfg=CFG) -> bool:
    """R6's own verdict for a bought contract, the way every producer builds the intent."""
    intent = single_leg(quote=q, limit_price=q.ask,
                        profit_target=q.round_trip_friction() * cfg["target_friction_multiple"])
    return r6_profit_target(intent, ctx(config=cfg)).passed


# ------------------------------------------------------------------- the drive
def test_the_drive_picked_a_contract_the_cost_gate_then_refused():
    """The reviewer's fixture. The nearest expiry holds A, delta .30, bid 1.15 / ask 1.20 ($5.00
    of friction) and B, delta .20, bid 0.78 / ask 0.80 ($2.00). Highest delta wins the ranking, so
    the drive took A -- and R6 refuses A on every cycle. B clears R6; the drive must take B."""
    a = _quote(402.0, "C", EXPIRY, bid=1.15, ask=1.20, delta=0.30)
    b = _quote(410.0, "C", EXPIRY, bid=0.78, ask=0.80, delta=0.20)
    snap = _snapshot([a, b])
    assert not _r6(a) and _r6(b), "premise: R6 refuses A and admits B"

    chosen = select_contract(snap, _reading(), asof=DAY, config=CFG)
    assert chosen is not None and chosen.occ_symbol == b.occ_symbol, chosen
    assert _r6(chosen), "the contract the drive proposes is one R6 will refuse"

    # The counter-case, so this is not a test of a drive that never picks A: at the gate this
    # book was written against, the highest delta is still A.
    old = select_contract(snap, _reading(), asof=DAY, config={**CFG, **LEGACY_COST_GATE})
    assert old is not None and old.occ_symbol == a.occ_symbol


def test_the_drive_that_could_buy_nothing_cheap_enough_proposed_the_refused_pick_anyway():
    """Nothing passes: the drive proposes NOTHING and says why, with the real numbers. The old
    behaviour proposed the refused contract on every cycle for as long as the window was open."""
    a = _quote(402.0, "C", EXPIRY, bid=1.15, ask=1.20, delta=0.30)
    a2 = _quote(408.0, "C", EXPIRY, bid=1.00, ask=1.05, delta=0.25)
    snap = _snapshot([a, a2])
    priced: list = []

    def offered(q):
        priced.append(q)
        return q.ask

    assert select_contract(snap, _reading(), asof=DAY, config=CFG, budget=drive_budget(CFG),
                           offered=offered) is None
    assert len(priced) == 2, "both contracts must reach the price test, so the reason can be told"
    line = _no_contract_reason(
        _reading(), snap, priced=priced, budget=drive_budget(CFG), config=CFG,
        offer=lambda q: SimpleNamespace(basis="recorded", price=q.ask))
    assert "cost gate" in line, line
    assert a.occ_symbol in line, "it must name the contract it would have taken"
    assert "$5.00" in line and "$3.00" in line, line      # its friction, and the ceiling
    assert "over the drive's" not in line, line


def test_a_drive_refusal_by_the_cost_gate_was_filed_as_a_budget_problem(snapshot):
    """Through the real proposer, over a recorded chain: with the tier at $5 the ceiling is
    $1.25 and nothing on the Cboe capture clears it. Two cycles, no drive order on either, ONE
    drive line each that names the cost gate -- not a budget -- and no refused contract
    proposed again."""
    app = build({"TBOT_DATA_DIR": tempfile.mkdtemp(), "TBOT_DRY_RUN": "true"})
    try:
        app.config["opening_drive_budget_share"] = 0.5
        app.config["quick_profit_dollars"] = 5.0
        # "Nothing on the Cboe capture clears $1.25" was measured under the two-hour entry decay
        # horizon (65% a day); the shipped one is the ladder's one hour (13 Oct 2026), whose 130%
        # ceiling brings faster, narrower-spread contracts into the set. The subject here is the
        # wording of a cost-gate refusal, so the capture is judged where it was measured.
        app.config.update(LEGACY_ENTRY_HORIZON)
        fresh = AT + dt.timedelta(minutes=15)
        for cycle in range(2):
            app.dashboard.opening_drive_log.days.clear()
            intents, errors = _propose(app, snapshot, ingest=fresh)
            assert intents == [], f"cycle {cycle}: the drive proposed a refused contract"
            lines = _drive_lines(errors)
            assert len(lines) == 1, (cycle, errors)
            assert "cost gate" in lines[0] and "$1.25" in lines[0], lines
            assert "over the drive's" not in lines[0], lines
        # the counter-case on the same chain and clock: the shipped tier, and the drive trades
        app.config["quick_profit_dollars"] = 12.0
        app.dashboard.opening_drive_log.days.clear()
        intents, errors = _propose(app, snapshot, ingest=fresh)
        assert len(intents) == 1, errors
        q = intents[0].legs[0].quote
        assert r6_profit_target(intents[0], ctx(config=app.config)).passed, (
            f"{q.occ_symbol} was proposed and R6 refuses it")
    finally:
        app.close()


# --------------------------------------------------- one line, five places
def _grid():
    """Single-contract books across the premiums and spreads either side of every line, kept
    to what R3 admits: a contract R3 refuses never reaches R6."""
    out = []
    for mid in (0.55, 0.80, 1.00, 1.40, 2.20, 2.40):
        for spread in (0.01, 0.02, 0.03, 0.04, 0.05, 0.08):
            bid, ask = round(mid - spread / 2, 3), round(mid + spread / 2, 3)
            q = _quote(402.0, "C", EXPIRY, bid=bid, ask=ask, delta=0.30)
            if passes_liquidity(q, CFG):
                out.append(q)
    return out


def _view_and_row(q, cfg) -> tuple:
    """The view the proposer builds over one contract, and the week table's row for it."""
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=_et(DAY, 9, 46),
                         ingest_ts=_et(DAY, 9, 46), spot=400.0, quotes=[q],
                         publisher_stamped=True, underlying_last=400.0,
                         underlying_realtime=True)
    view = build_view(snap, [], now=_et(DAY, 9, 46))
    rows, _funnel = view.affordable_funnel(
        config=cfg, max_cost=10_000.0, dte_min=1, dte_max=45, delta_min=0.0, delta_max=1.0)
    assert len(rows) == 1, rows
    return view, rows[0]


# Three configurations, so that every term of the line is the binding one somewhere: the shipped
# one (the $12 tier over a multiple of 4: $3.00), a ladder-only one (the +50% ladder over a
# multiple of 20: 2.5 times the premium) and one where the ladder is under the tier for a cheap premium.
_LINES = {
    "shipped": CFG,
    "ladder only": {**CFG, "quick_profit_enabled": False, "target_friction_multiple": 20.0},
    "ladder under the tier": {**CFG, "target_friction_multiple": 15.0,
                              "quick_profit_dollars": 40.0},
}


@pytest.mark.parametrize("line", list(_LINES))
def test_the_cost_gate_line_was_computed_in_two_places(line):
    """R6 and every site that ranks before it must refuse the SAME contracts. A grid of books on
    both sides of the line, in three configurations that make the ladder's term, the tier and
    the stated target each the binding one; the five sites against R6."""
    cfg = _LINES[line]
    grid = _grid()
    assert len(grid) >= 20, "the grid shrank until it proves nothing"
    assert {_r6(q, cfg) for q in grid} == {True, False}, "the grid must straddle the line"
    disagreements = []
    for q in grid:
        want = _r6(q, cfg)
        view, row = _view_and_row(q, cfg)
        funnel_rows, _funnel = view.affordable_funnel(
            config=cfg, max_cost=10_000.0, dte_min=1, dte_max=45, delta_min=0.0,
            delta_max=1.0, apply_cost_gate=True)
        sig = SimpleNamespace(blockers=[], confidence=0.6, is_actionable=True, quantity=1)
        state = buy_state(
            occ_symbol=q.occ_symbol, dte=2, cost=row.cost, ask_cost=row.ask * 100.0,
            friction=row.friction, quote=q, signal=sig, watch=None, held_quantity=0,
            threshold=0.44, cap=10_000.0, config=cfg, dry_run=False, may_open=True)
        seen = {
            "drive": select_contract(_snapshot([q]), _reading(), asof=DAY,
                                     config=cfg) is not None,
            "funnel": bool(funnel_rows),
            "watchlist": _is_buyable(row, cfg),
            "week table": state.state == "BUYING",
            "helper": passes_cost_gate(row.friction, row.ask, cfg),
        }
        disagreements += [(site, q.bid, q.ask, "R6 says", want)
                          for site, got in seen.items() if got != want]
    assert not disagreements, disagreements[:6]


def test_a_pre_ranking_site_wrote_its_own_cost_gate_arithmetic():
    """The structural half: none of the five reads the tier, the ladder's fraction or the
    multiple itself. They import the one function; a site that needs those keys is writing a
    copy, and the grid above is how it would be caught drifting."""
    sites = ("compute/contract_selection.py", "shadow_learning/compute/signal_desk.py", "compute/marketview.py",
             "compute/watchlist.py", "web/buystate.py")
    keys = {"quick_profit_dollars", "quick_profit_enabled"}   # the tier terms of the line
    for rel in sites:
        tree = ast.parse((SRC / rel).read_text())
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                    and n.module == "tbot.risk.cost_gate" for a in n.names}
        assert imported & {"passes_cost_gate", "cost_gate"}, f"{rel} does not import the helper"
        reads = [n for n in ast.walk(tree) if isinstance(n, ast.Subscript)
                 and isinstance(n.slice, ast.Constant) and n.slice.value in keys]
        gets = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute) and n.func.attr == "get"
                and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value in keys]
        assert not reads and not gets, f"{rel} reads a cost-gate key itself"
    rules = ast.parse((SRC / "risk/rules.py").read_text())
    r6 = next(n for n in ast.walk(rules)
              if isinstance(n, ast.FunctionDef) and n.name == "r6_profit_target")
    assert any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "cost_gate"
               for n in ast.walk(r6)), "R6 stopped calling the shared helper"


# -------------------------------------------------- the universe both rankers read
def test_the_candidate_universe_kept_a_contract_the_cost_gate_refuses():
    """``_candidate_universe`` is the one set the news path and the signal desk both score. It
    must be cut on R6's line before either ranks, and it must count what it cut so the panel can
    say so (``funnel['cost_gated']``) instead of calling the empty list a liquidity problem."""
    from tbot.app import _candidate_universe, describe_empty_universe
    from tbot.risk.exits import ExitRules

    expiry = dt.date(2026, 9, 18)
    quotes = [
        lab_quote(expiry, 370.0, "C", 1.75, 1.80, delta=0.35, theta=-0.05),    # $5.00
        lab_quote(expiry, 372.5, "C", 1.77, 1.79, delta=0.30, theta=-0.05),    # $2.00
    ]
    now = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=now, ingest_ts=now, spot=356.55,
                         quotes=quotes, publisher_stamped=True, underlying_last=356.55,
                         underlying_realtime=True)
    view = build_view(snap, [], now=now)
    cu = _candidate_universe(view, config=CFG, cap=250.0, exit_rules=ExitRules(),
                             session=dt.date(2026, 9, 8))
    assert [r.occ_symbol for r in cu["rows"]] == [quotes[1].occ_symbol], cu["rows"]
    assert cu["funnel"]["cost_gated"] == 1, cu["funnel"]

    # nothing passes: the sentence names the cost gate and the ceiling, not liquidity
    tight = {**CFG, "quick_profit_dollars": 5.0}
    empty = _candidate_universe(view, config=tight, cap=250.0, exit_rules=ExitRules(),
                                session=dt.date(2026, 9, 8))
    assert empty["rows"] == [] and empty["funnel"]["cost_gated"] == 2
    said = describe_empty_universe(
        near=empty["funnel"]["in_tenor"], affordable=empty["funnel"]["affordable"],
        quoted=empty["funnel"]["quoted"], cap=250.0, config=tight,
        cost_gated=empty["funnel"]["cost_gated"])
    assert "cost gate" in said and "$1.25" in said and "liquidity" not in said, said
    # and the counter-case: nothing cost-gated is still a liquidity sentence
    plain = describe_empty_universe(near=4, affordable=4, quoted=4, cap=250.0, config=CFG)
    assert "liquidity gate" in plain


# ----------------------------------------------------------------- the desk
def test_the_signal_desk_ranked_a_contract_the_cost_gate_then_refused(monkeypatch):
    """The desk takes the first actionable signal in rank order. With a wide contract and a
    narrow one in the rows it was handed, every intent it returns is one R6 admits."""
    now = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)
    expiry = dt.date(2026, 9, 18)
    quotes = [
        lab_quote(expiry, 370.0, "C", 1.75, 1.80, delta=0.35, theta=-0.05),    # $5.00: refused
        lab_quote(expiry, 372.5, "C", 1.77, 1.79, delta=0.30, theta=-0.05),    # $2.00: passes
    ]
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=now, ingest_ts=now, spot=356.55,
                         quotes=quotes, publisher_stamped=True, underlying_last=356.55,
                         underlying_realtime=True)
    view = build_view(snap, [], now=now,
                      chart=_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82))
    cfg = load_config({}) | {"learning_act_threshold": 0.20}
    rows = view.affordable(config=cfg, max_cost=250.0, dte_min=1, dte_max=45,
                           delta_min=cfg["single_leg_delta_min"],
                           delta_max=cfg["single_leg_delta_max"])
    assert {r.occ_symbol for r in rows} == {q.occ_symbol for q in quotes}, (
        "premise: the universe handed to the desk holds both")
    import tbot.shadow_learning.compute.signal_desk as desk

    handed: list[set[str]] = []
    real_rank = desk.rank_contracts

    def spying_rank(rows_, *a, **k):
        handed.append({r.occ_symbol for r in rows_})
        return real_rank(rows_, *a, **k)

    monkeypatch.setattr(desk, "rank_contracts", spying_rank)
    intents, _note = propose_signal_desk(
        view=view, rows=rows, snapshot=snap, config=cfg, cap=250.0, act_threshold=0.20,
        chart_cap=1.0, level=Level.L4_FULL, venue_is_remote=None)
    assert handed, "the desk never ranked anything"
    assert all(quotes[0].occ_symbol not in seen for seen in handed), (
        "the wide contract was RANKED and refused afterwards: not a hard constraint")
    assert intents, "the desk proposed nothing; the narrow contract should be proposed"
    for intent in intents:
        q = intent.legs[0].quote
        assert q.occ_symbol == quotes[1].occ_symbol, f"the desk proposed {q.occ_symbol}"
        assert r6_profit_target(intent, ctx(config=cfg)).passed, (
            f"{q.occ_symbol} was proposed and R6 refuses it")


# ----------------------------------------------------- the page and the table
def test_the_week_table_painted_buying_for_a_contract_the_cost_gate_refuses():
    """A signal over the bar on a contract with $10 of friction at a $2.10 premium. R6 refuses
    it on every cycle, so the row may not read BUYING."""
    narrow = _snap()
    wide = dataclasses.replace(
        narrow, quotes=[dataclasses.replace(narrow.quotes[0], bid=2.00, ask=2.10)])

    def painted(snapshot):
        st = DashboardState(config={**DEFAULTS, **PAGE_CFG}, snapshot=snapshot)
        _publish(st, propose=True)
        st.signals = [_signal(occ=snapshot.quotes[0].occ_symbol)]
        rows = TestClient(create_app(st)).get("/api/contracts").json()["week"]
        return next(r for r in rows if r["symbol"] == snapshot.quotes[0].occ_symbol)

    assert painted(narrow)["buy"]["state"] == "BUYING", "premise: the narrow contract is bought"
    refused = painted(wide)["buy"]
    assert refused["state"] == "NO", refused
    assert "cost gate" in refused["why"], refused


def test_the_watchlist_waited_on_a_contract_the_cost_gate_refuses():
    """A watch on a contract R6 refuses on every cycle is a panel waiting on a trade nothing
    can release: the predicate R3 already got, extended to R6's line."""
    clears = watch_row(strike=376.0)                          # friction $3.00, on the line
    assert isinstance(clears, ContractRow)
    wide = dataclasses.replace(watch_row(strike=372.0), friction=5.0)
    out = build_watchlist([watch_signal(r=wide), watch_signal(r=clears)], spot=WATCH_SPOT)
    assert [w.row.occ_symbol for w in out] == [clears.occ_symbol], [w.row.friction for w in out]
