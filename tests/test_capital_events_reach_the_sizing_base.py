"""Capital events must reach the number every cap is sized from (CAPITAL-CORE).

``docs/audit/research/capital-ledger.md`` sections 3, 4.3 and 4.8. The risk is a
money bug in either direction: a withdrawal that never reaches the sizing base
overstates every cap, and a deposit that reaches it twice does the same. Both
are guarded here at the one place the rules read the account,
``Engine._account_state``, and at the two caps built from it, R2 and the
proposer's ``affordable_cap``.

Each test is named after the mistake it prevents and was watched to fail with
that mistake reinstated.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.app import affordable_cap
from tbot.config import load_config
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import RuleContext, r2_max_position
from tbot.storage.capital import record_capital_events
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio
from tests._capital_support import (
    ACCOUNT_AT,
    OCC_A,
    OCC_B,
    SUNDAY_NOON,
    applied,
    engine_for,
    fill,
    fixture_fill_rows,
    round_trip,
    stored_event,
)
from tests.test_risk_rules import ASOF, TRADING_TS, quote, single_leg

MON = dt.date(2026, 9, 28)


def _cfg(capital: float = 500.0, **over) -> dict:
    cfg = load_config(env={})
    cfg.update(capital=capital, max_position_fraction=0.25,
               max_cost_per_contract=250.0)
    cfg.update(over)
    return cfg


def _account(pf: Portfolio, cfg: dict | None = None):
    return engine_for(pf, config=cfg or _cfg())._account_state(ACCOUNT_AT, {})


def _r2(pf: Portfolio, ask: float, cfg: dict | None = None):
    cfg = cfg or _cfg()
    q = quote(bid=round(ask * 0.97, 2), ask=ask, last=ask)
    ctx = RuleContext(account=_account(pf, cfg), config=cfg, now=TRADING_TS, asof=ASOF)
    return r2_max_position(single_leg(quote=q, limit_price=ask, quantity=1), ctx)


def test_a_deposit_never_reached_the_sizing_base():
    pf = Portfolio(starting_cash=500.0)
    before = _account(pf)
    cap_before = affordable_cap(_cfg(), pf, None)
    assert (before.equity, before.cash, before.buying_power) == (500.0, 500.0, 500.0)
    assert cap_before == pytest.approx(125.0)

    pf.apply_capital_event(applied("deposit", 20000, recorded_at=SUNDAY_NOON))
    after = _account(pf)

    assert after.equity == pytest.approx(700.0)
    assert after.cash == pytest.approx(700.0)
    assert after.buying_power == pytest.approx(700.0)
    assert after.maintenance_excess == pytest.approx(700.0)
    assert affordable_cap(_cfg(), pf, None) == pytest.approx(175.0), (
        "the proposer still ranks against the old base")
    assert _r2(pf, 1.70).passed and not _r2(pf, 1.80).passed, (
        "R2's cap did not move to 25% of $700")


def test_a_released_reserve_was_still_held_back_from_sizing():
    pf = Portfolio(starting_cash=500.0)
    round_trip(pf, OCC_A, paid=1.00, sold=3.50, day=MON)            # +$250, swept
    assert pf.reserve == pytest.approx(250.0)
    assert _account(pf).equity == pytest.approx(500.0)
    assert affordable_cap(_cfg(), pf, None) == pytest.approx(125.0)

    pf.apply_capital_event(applied("reserve_release", 25000, recorded_at=SUNDAY_NOON))
    after = _account(pf)

    assert pf.reserve == pytest.approx(0.0, abs=1e-9)
    assert after.equity == pytest.approx(750.0)
    assert after.cash == pytest.approx(750.0)
    assert affordable_cap(_cfg(), pf, None) == pytest.approx(187.5)
    assert pf.cash == pytest.approx(750.0), "a release must not add a dollar to the book"


def test_a_withdrawal_left_the_sizing_base_where_it_was():
    pf = Portfolio(starting_cash=500.0)
    pf.apply_capital_event(applied("withdrawal", 10000, recorded_at=SUNDAY_NOON))
    after = _account(pf)
    assert after.equity == pytest.approx(400.0)
    assert after.cash == pytest.approx(400.0)
    assert after.buying_power == pytest.approx(400.0)
    assert affordable_cap(_cfg(), pf, None) == pytest.approx(100.0)
    assert _r2(pf, 1.00).passed and not _r2(pf, 1.10).passed


def test_a_deposit_raised_the_per_trade_cap_past_250():
    """The 250 ceiling is per POSITION as well as per order (design 4.8).

    A deposit beyond $1,000 must buy more positions, not bigger ones. Without
    the dollar ceiling R2's cap on a $2,000 base is $500 and a second $150 lot
    of a held $150 contract (a $300 position) passes.
    """
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_capital_event(applied("deposit", 100000, recorded_at=SUNDAY_NOON))
    assert pf.float_equity(None) == pytest.approx(2000.0)
    # 25% of 2,000 is 500, but the operator's ceiling is $250 per contract.
    assert affordable_cap(_cfg(capital=1000.0), pf, None) == pytest.approx(250.0)
    assert _r2(pf, 2.50, _cfg(capital=1000.0)).passed
    assert not _r2(pf, 2.60, _cfg(capital=1000.0)).passed, (
        "the dollar ceiling was removed from R2: a deposit made a position bigger")


def test_a_second_lot_passed_r2_above_the_dollar_ceiling():
    """One held $150 contract, a $2,000 base, a second $150 lot: a $300 position.

    25% of the base is $500, so only the per-position dollar ceiling ($250, the
    operator's "max 250") can refuse it. Without the ceiling this is the
    stacking R2 was fixed for, arriving through a deposit instead of a winner.
    """
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_capital_event(applied("deposit", 100000, recorded_at=SUNDAY_NOON))
    pf.apply_fill(fill(OCC_A, 1, 1.50, dt.datetime(2026, 10, 5, 10, 0, tzinfo=dt.UTC)),
                  fill_key="held")
    cfg = _cfg(capital=1000.0)
    held_q = quote(occ_symbol=OCC_A, bid=1.45, ask=1.50, last=1.50)
    ctx = RuleContext(account=_account(pf, cfg), config=cfg, now=TRADING_TS, asof=ASOF)

    refused = r2_max_position(single_leg(quote=held_q, limit_price=1.50, quantity=1), ctx)

    assert not refused.passed, refused
    assert "$250" in refused.detail, refused.detail
    other = quote(occ_symbol=OCC_B, bid=1.45, ask=1.50, last=1.50)
    assert r2_max_position(single_leg(quote=other, limit_price=1.50, quantity=1), ctx).passed, (
        "a fresh contract at $150 is a new position inside the ceiling")


def test_a_zero_per_contract_limit_refused_every_entry_at_r2():
    """R16 reads ``max_cost_per_contract`` of 0 as NO limit (``if max_contract:``).

    A naive ``min(cap, max_cost_per_contract)`` turns that into a cap of $0 and
    refuses every entry at R2 while R16 would have allowed them.
    """
    pf = Portfolio(starting_cash=1000.0)
    cfg = _cfg(capital=1000.0, max_cost_per_contract=0.0)
    assert _r2(pf, 2.40, cfg).passed
    assert affordable_cap(cfg, pf, None) == pytest.approx(250.0), (
        "the proposer cap fell to $0 where R2 and R16 mean 'no per-contract limit'")


def test_the_proposer_cap_stopped_mirroring_r2_at_the_dollar_ceiling():
    """``app.py`` used to remove the ceiling from the position cap on purpose.

    It mirrored an R2 that had no ceiling. R2 has one now, so the filter must
    too, or the proposer ranks a $400 contract that R2 then refuses every cycle
    ("rank only what you can buy").
    """
    pf = Portfolio(starting_cash=1000.0)
    pf.apply_capital_event(applied("deposit", 100000, recorded_at=SUNDAY_NOON))
    cfg = _cfg(capital=1000.0)
    cap = affordable_cap(cfg, pf, None)
    assert _r2(pf, cap / 100.0, cfg).passed
    assert not _r2(pf, cap / 100.0 + 0.05, cfg).passed


def test_the_book_was_reset_to_a_cap_that_refuses_a_250_order(tmp_path):
    """The whole-cent pitfall, measured on the recorded ledger.

    ``release-reserve 175.11`` + ``add 135.81`` leaves the trading base at
    999.999158, so R2's cap is $249.9998 and a $250.00 order is refused by a
    strict ``>``. ``add 135.82`` leaves 1000.009158 and the order passes.
    """
    rows = fixture_fill_rows()
    release = stored_event(kind="reserve_release", cents=17511, recorded_at=SUNDAY_NOON,
                           capital_cents=100000)

    def base_after(add_cents: int) -> Portfolio:
        conn = connect(tmp_path / f"reset-{add_cents}.sqlite3")
        migrate(conn)
        record_capital_events(conn, [
            release, stored_event(kind="deposit", cents=add_cents,
                                  recorded_at=SUNDAY_NOON, capital_cents=100000)])
        return rebuild_portfolio(conn, 1000.0, fills=rows)

    short = base_after(13581)
    ok = base_after(13582)
    assert short.float_equity(None) == pytest.approx(999.999158, abs=1e-6)
    assert ok.float_equity(None) == pytest.approx(1000.009158, abs=1e-6)
    cfg = _cfg(capital=1000.0)
    assert not _r2(short, 2.50, cfg).passed, "a $250.00 order cleared a cap of $249.9998"
    assert _r2(ok, 2.50, cfg).passed
    assert round(affordable_cap(cfg, ok, None), 2) == 250.00


def test_the_candidate_filter_removed_the_dollar_ceiling_r2_now_has():
    """``app.py`` used to hand ``affordable_cap`` a config with the ceiling REMOVED.

    That mirrored an R2 that had no ceiling. R2 has one now (design 4.8), so any
    ``affordable_cap`` call in ``app.py`` that builds its own config dict with a
    ``max_cost_per_contract`` key is the proposer ranking a contract R2 will
    refuse every cycle. Structural, because the path is the ranking loop of a
    live cycle and no unit fixture reaches it cheaply.
    """
    import ast
    from pathlib import Path

    tree = ast.parse((Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py").read_text())
    offenders = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "affordable_cap" and node.args
                and isinstance(node.args[0], ast.Dict)):
            keys = [k.value for k in node.args[0].keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)]
            if "max_cost_per_contract" in keys:
                offenders.append(node.lineno)
    assert not offenders, f"app.py line(s) {offenders} override max_cost_per_contract"
