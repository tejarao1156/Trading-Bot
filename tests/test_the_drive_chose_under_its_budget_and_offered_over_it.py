"""The opening drive chose a contract under its budget and offered over it.

`select_contract` admits a contract only when its recorded ask is inside
`lab_budget(config)` -- $125 on a $1,000 float, half the desk's $250 cap, a
number whose docstring says this path "cannot reach full size by
construction". `_opening_drive_intents` then priced the order with
`entry_limit(..., max_cost=config["max_cost_per_contract"])`: the DESK's $250.
On a modelled mark `entry_limit` raises the limit to mark + half-spread, and the
only per-contract cap that raised price ever met was $250.

It filled. Live ledger, 2026-09-17T15:59:44: opening_drive order 34a17251...,
`limit_basis` "shifted", recorded limit 1.22 raised to 1.48, filled 1 at $1.46
-- $146 paid against a $125 budget, 17% over. The cycle before it offered 1.39.
Nothing downstream reads `lab_budget`; R2 and R16 both check the $250.

The second half is the same shape one level up. `lab_budget` is built from the
DECLARED capital, and R2 sizes off live float equity, so on a drawn-down book
the drive picked its one candidate against a budget R2 then refused -- and
because the drive offers exactly one contract, it traded nothing while a
contract the account could buy sat in the band. `affordable_cap` is the number
the desk already ranks against for exactly that reason.

The tests run the whole proposer the entry point builds, on the real Cboe
fixture, so they exercise the line in `app.py` rather than `entry_limit` in
isolation -- the existing live-path assertion in `test_app.py` checked the same
inequality and passed throughout, because its fixture's mark is never shifted.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.app import _make_proposer, build
from tbot.compute.freshmark import Mark
from tbot.compute.marketview import MarketView
from tbot.compute.opening_drive import STRATEGY as OPENING_DRIVE
from tbot.compute.opening_drive import lab_budget, select_contract
from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.engine import CycleResult
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio, affordable_cap
from tests.test_opening_drive import DAY, _quote, _reading, _snapshot

AT = dt.datetime(2026, 9, 3, 9, 47, tzinfo=ET)   # inside the drive's window
CHOSEN = "TSLA260909C00410000"                    # what the fixture picks at $1,000
# Measured on the fixture for CHOSEN: bid 1.04, ask 1.09, fair-value band top
# 1.4749. So a shifted mark can carry the limit anywhere up to $147 without the
# repricer refusing it, and the $125 budget is the only thing that can.


@pytest.fixture()
def app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def _drive(app, snapshot, monkeypatch, *, mark_value: float | None = None):
    """Run the real proposer at 09:47 on a +0.50% open; return (intent, errors).

    ``mark_value`` replaces the view's mark for every contract with a SHIFTED
    one at that value -- what `shift_marks` produces on a tape that has moved
    since the 900-second-old book was printed.
    """
    if mark_value is not None:
        real_mark = MarketView.mark

        def shifted(self, occ_symbol):
            m = real_mark(self, occ_symbol)
            if m is None:
                return None
            return Mark(value=mark_value, basis="shifted", effective_age_s=0.0,
                        shift=mark_value - m.recorded, recorded=m.recorded)
        monkeypatch.setattr(MarketView, "mark", shifted)

    session = session_for(AT.date())
    assert session is not None
    bars = [Bar(ts=session.open + dt.timedelta(minutes=m), open=400.0,
                high=402.0, low=400.0,
                close=402.0 if m == 15 else 400.0, volume=500_000)
            for m in (0, 5, 10, 15)]
    app.dashboard.intraday = BarSeries("TSLA", "5m", bars)
    app.dashboard.regime = None
    book = dataclasses.replace(snapshot, ingest_ts=AT.astimezone(dt.UTC))
    propose = _make_proposer(app.config, app.dashboard,
                             app.dashboard.opening_drive_log)
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    drive = [i for i in propose(book, [], result)
             if (i.meta or {}).get("strategy") == OPENING_DRIVE]
    assert len(drive) <= 1
    return (drive[0] if drive else None), result.errors


def test_a_shifted_drive_limit_cannot_exceed_the_lab_budget(
        app, snapshot, monkeypatch):
    """Mark 1.40 + half-spread 0.025 -> limit 1.43: $143 against $125.

    Inside the fair-value band and inside the desk's $250, so before the fix
    nothing refused it. The drive must not offer it: a clamped limit would
    rest below the live ask and never fill, so the honest outcome is no order,
    said in the cycle's errors as a budget refusal and not as "above fair
    value", which it is not.
    """
    budget = lab_budget(app.config)
    assert budget == 125.0, "the shipped $1,000 float this was measured on"

    intent, errors = _drive(app, snapshot, monkeypatch, mark_value=1.40)

    assert intent is None or intent.limit_price * 100.0 <= budget, (
        f"the drive offered ${intent.limit_price * 100.0:.2f} "
        f"({intent.meta['limit_basis']}, recorded "
        f"{intent.meta['limit_recorded']}) against its own ${budget:.2f} "
        f"budget -- the 2026-09-17 $146 fill")
    assert intent is None
    assert any("budget" in e and CHOSEN in e for e in errors), errors


def test_a_shifted_drive_limit_inside_the_lab_budget_still_trades(
        app, snapshot, monkeypatch):
    """The other direction: the fix must not refuse what the budget allows.

    Mark 1.18 -> limit 1.21, $121, shifted and inside $125. The correction
    exists so a limit reaches a market that has moved; binding the budget on the
    offered price must leave every such limit that fits exactly as it was.
    """
    intent, errors = _drive(app, snapshot, monkeypatch, mark_value=1.18)

    assert intent is not None, errors
    assert intent.legs[0].quote.occ_symbol == CHOSEN
    assert intent.meta["limit_basis"] == "shifted"
    assert intent.limit_price == pytest.approx(1.21)
    assert intent.limit_price * 100.0 <= lab_budget(app.config)


def test_an_unshifted_drive_is_untouched_by_the_budget_fix(app, snapshot,
                                                           monkeypatch):
    """The case that has always traded still trades, at the same price."""
    intent, errors = _drive(app, snapshot, monkeypatch)

    assert intent is not None, errors
    assert intent.legs[0].quote.occ_symbol == CHOSEN
    assert intent.limit_price == pytest.approx(1.09)


def test_a_drawn_down_float_picked_the_drive_contract_r2_would_refuse(
        app, snapshot, monkeypatch):
    """$1,000 declared, $400 of float equity left: R2 allows $100, not $125.

    The drive used to pick CHOSEN at $109 -- inside the declared-capital budget,
    outside what this account can pay -- and R2 then refused its only
    candidate. Picking against `affordable_cap` instead offers only what the
    book can buy, the rule the desk path already follows.
    """
    app.dashboard.portfolio = Portfolio(starting_cash=400.0)
    cap = affordable_cap(app.config, app.dashboard.portfolio)
    assert cap == pytest.approx(100.0)

    intent, errors = _drive(app, snapshot, monkeypatch)

    assert intent is None or intent.limit_price * 100.0 <= cap, (
        f"the drive offered ${intent.limit_price * 100.0:.2f} "
        f"({intent.legs[0].quote.occ_symbol}) to a book that can pay "
        f"${cap:.2f}")
    # Measured on this fixture: CHOSEN (delta 0.0914) is the only call inside
    # the band under $125 -- anything cheaper is below the 0.08 delta floor --
    # so the honest answer at $100 is no contract, said at selection rather
    # than as an R2 rejection of something that should never have been offered.
    # The direction in which a cheaper contract exists and IS now offered is
    # `test_a_drawn_down_float_still_buys_the_contract_it_can_afford`.
    assert intent is None
    assert any("no contract" in e and "budget" in e for e in errors), errors


@pytest.fixture()
def config():
    """The shipped defaults: $1,000 float, so a $125 lab budget."""
    return load_config({})


def test_a_drawn_down_float_still_buys_the_contract_it_can_afford(config):
    """Requirement zero for the live-equity bound: it must move the choice to
    what the account can buy, not refuse into silence.

    Two calls in the band: delta 0.45 at $110, delta 0.30 at $90. At the
    declared $1,000 the drive takes the 0.45 -- and on a $400 float R2 allows
    $100 and refuses it. Bound by what the book can pay, the 0.30 is offered.
    """
    expiry = DAY + dt.timedelta(days=2)
    dear = _quote(404.0, "C", expiry, bid=1.08, ask=1.10, delta=0.45)
    cheap = _quote(408.0, "C", expiry, bid=0.88, ask=0.90, delta=0.30)
    book = _snapshot([dear, cheap])

    assert select_contract(book, _reading(), asof=DAY,
                           config=config) is dear
    assert select_contract(book, _reading(), asof=DAY, config=config,
                           budget=100.0) is cheap


def test_the_drive_budget_argument_can_only_tighten_the_lab_budget(config):
    """A caller cannot loosen the lab budget, and a NaN from a broken equity
    read cannot either: `ask * 100 > nan` is False for every ask, so a NaN
    budget that reached the filter would admit the whole chain."""
    expiry = DAY + dt.timedelta(days=2)
    over = lab_budget(config) / 100.0 + 0.10
    dear = _quote(404.0, "C", expiry, bid=over - 0.02, ask=over, delta=0.45)
    book = _snapshot([dear])

    for loose in (1e9, float("nan"), float("inf")):
        assert select_contract(book, _reading(), asof=DAY, config=config,
                               budget=loose) is None, loose


def test_a_full_float_drive_is_unchanged_by_the_live_equity_bound(
        app, snapshot, monkeypatch):
    """A book at its declared float ranks exactly as before: the tighter of
    the two is still the lab budget, so the same contract at the same limit."""
    app.dashboard.portfolio = Portfolio(starting_cash=1000.0)
    intent, errors = _drive(app, snapshot, monkeypatch)

    assert intent is not None, errors
    assert intent.legs[0].quote.occ_symbol == CHOSEN
    assert intent.limit_price == pytest.approx(1.09)
