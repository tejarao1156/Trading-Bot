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

Review found two more of the same shape in the first fix, and both are guarded
here by name:

* The budget on the offered price was applied AFTER `select_contract` had
  ranked and returned its one contract -- "rank only what you can buy", one
  step later. On a shifted tape the drive refused the contract it ranked first
  and traded nothing while a cheaper one in the band fitted at its own shifted
  price. The offered price is now a hard constraint inside selection.
* `min(lab_budget, affordable_cap)` did not apply the lab fraction to live
  float equity, so in a drawdown the lab path was handed the desk's WHOLE live
  cap: $100 on a $400 float against a lab design of $50. `drive_budget` takes
  the same fraction of both.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.app import _make_proposer, build
from tbot.compute.freshmark import Mark
from tbot.compute.marketview import MarketView
from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.engine import CycleResult
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio, affordable_cap
from tbot.shadow_learning.compute.opening_drive import STRATEGY as OPENING_DRIVE
from tbot.shadow_learning.compute.opening_drive import (
    drive_budget,
    lab_budget,
    select_contract,
)
from tests.legacy_caps import LEGACY_CAPS
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.test_opening_drive import DAY, _quote, _reading, _snapshot

AT = dt.datetime(2026, 9, 3, 9, 47, tzinfo=ET)   # inside the drive's window
CHOSEN = "TSLA260909C00410000"                    # what the fixture picks at $1,000
# Measured on the fixture for CHOSEN: bid 1.04, ask 1.09, fair-value band top
# 1.4749. So a shifted mark can carry the limit anywhere up to $147 without the
# repricer refusing it, and the $125 budget is the only thing that can.


# Every number in this file ($125, $75, $50, $143 against $125) is the HALF-share
# geometry the defects were measured on. The shipped share became 1.0 on
# 2026-10-01 (the whole of R2's cap), at which `drive_budget` is simply
# `min(lab_budget, affordable_cap)` and the "fraction applies to the live cap
# too" defect cannot show: a share of 1.0 is the live cap. So the share is
# pinned to 0.5 here ON PURPOSE -- the mechanisms (one budget applied twice,
# the share taken of the live cap, rank-then-filter) are what these tests
# guard, and they only have teeth below 1.0. The shipped 1.0 is pinned in
# `test_the_drive_budget_followed_half_of_the_account_cap.py`.
HALF = 0.5


@pytest.fixture()
def app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    a.config["opening_drive_budget_share"] = HALF
    # The picks every test here was measured on are $4-$5-friction contracts on a recorded Cboe
    # chain. The shipped cost gate refuses them before the ranking now (QUICK-PROFIT-2), which
    # has its own tests; this file is about the BUDGET, so it judges the same chain at the gate
    # it was measured at. See tests/legacy_cost_gate.py.
    a.config.update(LEGACY_COST_GATE)
    # And at the 25% R2 share every dollar figure here ($100 on a $400 float, $75, $50) was
    # measured at: the shipped share became 0.40 on 13 Oct 2026 (paper only). The share is an
    # input of this file; tests/test_the_operator_caps.py covers what ships. tests/legacy_caps.py.
    a.config.update(LEGACY_CAPS)
    # And at the two-hour entry decay horizon the recorded chain's picks were measured under: the
    # shipped one became the ladder's one hour on 13 Oct 2026 (a 130% a day ceiling), which
    # admits faster contracts and moves the pick. This file's subject is the budget, not the
    # ceiling. tests/legacy_entry_horizon.py.
    a.config.update(LEGACY_ENTRY_HORIZON)
    yield a
    a.close()


def _drive(app, snapshot, monkeypatch, *, mark_value: float | None = None,
           spot_move: float | None = None):
    """Run the real proposer at 09:47 on a +0.50% open; return (intent, errors).

    ``mark_value`` replaces the view's mark for every contract with a SHIFTED
    one at that value -- what `shift_marks` produces on a tape that has moved
    since the 900-second-old book was printed.

    ``spot_move`` shifts every contract by its own ``|delta| * move`` instead,
    which is the shape a real move since the print has: a higher-delta contract
    moves further than a lower-delta one.
    """
    if mark_value is not None or spot_move is not None:
        real_mark = MarketView.mark
        deltas = {q.occ_symbol: abs(q.delta or 0.0) for q in snapshot.quotes}

        def shifted(self, occ_symbol):
            m = real_mark(self, occ_symbol)
            if m is None:
                return None
            value = (mark_value if mark_value is not None
                     else m.recorded + deltas.get(occ_symbol, 0.0) * spot_move)
            return Mark(value=value, basis="shifted", effective_age_s=0.0,
                        shift=value - m.recorded, recorded=m.recorded)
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
    """The shipped defaults at the HALF share this file was measured on: a $1,000
    float, so a $125 lab budget. See `HALF` above for why it is pinned. At the 25% R2 share too
    (tests/legacy_caps.py): a $600 float's live cap is $150 here, not the shipped 40%'s $240."""
    return (load_config({}) | {"opening_drive_budget_share": HALF} | LEGACY_CAPS
            | LEGACY_ENTRY_HORIZON)


def test_a_drawn_down_float_still_buys_the_contract_its_lab_fraction_affords(
        config):
    """Requirement zero for the live-equity bound: it must move the choice to
    what the lab's share of the account can buy, not refuse into silence.

    Three calls in the band: delta 0.45 at $110, 0.30 at $90, 0.20 at $70. On a
    $600 float R2's live cap is $150 and the lab's half of it is $75, so the
    0.20 is offered. The first fix bound the drive by `min(lab_budget,
    affordable_cap)` = $125 here, and took the $110 contract -- 73% of the
    desk's live cap for a path built never to reach full size.
    """
    expiry = DAY + dt.timedelta(days=2)
    dear = _quote(404.0, "C", expiry, bid=1.08, ask=1.10, delta=0.45)
    mid = _quote(408.0, "C", expiry, bid=0.88, ask=0.90, delta=0.30)
    cheap = _quote(412.0, "C", expiry, bid=0.68, ask=0.70, delta=0.20)
    book = _snapshot([dear, mid, cheap])

    live_cap = affordable_cap(config, Portfolio(starting_cash=600.0))
    assert live_cap == pytest.approx(150.0)
    budget = drive_budget(config, live_cap)
    assert budget == pytest.approx(75.0)

    assert select_contract(book, _reading(), asof=DAY, config=config) is dear
    assert select_contract(book, _reading(), asof=DAY, config=config,
                           budget=budget) is cheap


def test_the_drive_budget_takes_the_lab_fraction_of_the_live_cap_too(config):
    """`drive_budget` is `lab_budget` at the declared float and the same
    fraction of the live cap below it -- never the live cap itself, and never
    more than `lab_budget` however the book grows or the equity read fails."""
    lab = lab_budget(config)
    assert lab == pytest.approx(125.0)
    assert drive_budget(config) == pytest.approx(lab)
    assert drive_budget(config, 250.0) == pytest.approx(125.0)   # full float
    assert drive_budget(config, 100.0) == pytest.approx(50.0)    # $400 float
    assert drive_budget(config, 150.0) == pytest.approx(75.0)    # $600 float
    assert drive_budget(config, 0.0) == 0.0                      # nothing left
    for loose in (500.0, 1e9, float("inf"), float("nan")):
        assert drive_budget(config, loose) == pytest.approx(lab), loose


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


def test_a_drawn_down_float_handed_the_lab_the_desks_whole_live_cap(
        app, snapshot, monkeypatch):
    """$600 of float equity: R2's live cap is $150, the lab's half of it $75.

    The first fix's `min(lab_budget, affordable_cap)` = $125 here, so on the
    real fixture the drive bought CHOSEN at $109 -- 73% of the desk's live cap,
    in a drawdown, on the path whose budget "cannot reach full size by
    construction". With the same fraction applied to both, CHOSEN is out and
    the drive moves to what $75 buys.

    The delta floor is lowered to 0.05 so the fixture has a liquid call under
    $75 in CHOSEN's expiry (TSLA260909C00420000, 0.65/0.68, delta 0.0587); the
    shipped band has none, and at the shipped band this float trades nothing,
    which `test_a_drawn_down_float_picked_the_drive_contract_r2_would_refuse`
    already holds at $400.
    """
    app.config["single_leg_delta_min"] = 0.05
    app.dashboard.portfolio = Portfolio(starting_cash=600.0)
    budget = drive_budget(app.config, affordable_cap(app.config,
                                                     app.dashboard.portfolio))
    assert budget == pytest.approx(75.0)

    intent, errors = _drive(app, snapshot, monkeypatch)

    assert intent is not None, errors
    assert intent.legs[0].quote.occ_symbol != CHOSEN, (
        f"the drive bought ${intent.limit_price * 100.0:.2f} on a $600 float "
        f"-- the desk's live cap, not the lab's ${budget:.2f} share of it")
    assert intent.legs[0].quote.occ_symbol == "TSLA260909C00420000"
    assert intent.limit_price * 100.0 <= budget


def test_the_drive_ranked_a_contract_it_would_refuse_at_its_offered_price(
        app, snapshot, monkeypatch):
    """Rank only what you can buy -- at the price it would be offered.

    A $3.665 spot move since the print, each contract shifted by its own
    delta. CHOSEN (delta 0.0914) moves to 1.40 and its limit to $143, over
    the $125 budget; TSLA260909C00420000 (delta 0.0587, the other liquid call
    in the expiry once the floor is 0.05) moves to about 0.88 and fits. The
    first fix checked the recorded asks when ranking, took CHOSEN, refused it
    once priced, and traded nothing.
    """
    app.config["single_leg_delta_min"] = 0.05
    unshifted, errors = _drive(app, snapshot, monkeypatch)
    assert unshifted is not None, errors
    assert unshifted.legs[0].quote.occ_symbol == CHOSEN   # the ranking prefers it

    intent, errors = _drive(app, snapshot, monkeypatch, spot_move=3.665)

    assert intent is not None, (
        f"the drive refused its first-ranked contract once priced and never "
        f"looked at the cheaper one in the band: {errors}")
    assert intent.legs[0].quote.occ_symbol == "TSLA260909C00420000"
    assert intent.meta["limit_basis"] == "shifted"
    assert intent.limit_price * 100.0 <= lab_budget(app.config)


def test_select_contract_ranks_on_the_offered_price_not_the_recorded_ask(
        config):
    """The reviewer's case, on synthetic quotes: a +$0.60 move since the print.

    dear (ask 1.10, delta 0.45) is offered at 1.37 -- $137 over $125; cheap
    (ask 0.90, delta 0.30) at 1.08. Judged on the recorded ask, dear is
    ranked first and refused afterwards. Judged on the offered price, cheap is
    chosen. And both directions of the fallback: a contract that cannot be
    priced (``None``) is judged on its ask as before, and a non-finite price
    never slips through `nan * 100 > budget` being False.
    """
    expiry = DAY + dt.timedelta(days=2)
    dear = _quote(404.0, "C", expiry, bid=1.08, ask=1.10, delta=0.45)
    cheap = _quote(408.0, "C", expiry, bid=0.88, ask=0.90, delta=0.30)
    book = _snapshot([dear, cheap])
    shifted = {dear.occ_symbol: 1.37, cheap.occ_symbol: 1.08}

    assert select_contract(book, _reading(), asof=DAY, config=config) is dear
    assert select_contract(book, _reading(), asof=DAY, config=config,
                           offered=lambda q: shifted[q.occ_symbol]) is cheap
    # Requirement zero: a price inside the budget leaves the ranking alone.
    assert select_contract(book, _reading(), asof=DAY, config=config,
                           offered=lambda q: q.ask) is dear
    assert select_contract(book, _reading(), asof=DAY, config=config,
                           offered=lambda q: None) is dear
    assert select_contract(
        book, _reading(), asof=DAY, config=config,
        offered=lambda q: float("nan") if q is dear else q.ask) is cheap


def test_the_offered_price_is_still_capped_when_selection_could_not_price_it(
        app, snapshot, monkeypatch):
    """The backstop: a contract selection judged on its recorded ask alone --
    because `_offer` could not price it -- still meets the budget on the limit
    actually offered, and is refused with the budget named."""
    import tbot.app as tapp

    real = tapp.select_contract

    def unpriced(*args, offered=None, **kwargs):
        return real(*args, **kwargs)
    monkeypatch.setattr(tapp, "select_contract", unpriced)

    intent, errors = _drive(app, snapshot, monkeypatch, mark_value=1.40)

    assert intent is None, (
        f"offered ${intent.limit_price * 100.0:.2f} against the drive's "
        f"${lab_budget(app.config):.2f} budget")
    assert any("budget" in e and CHOSEN in e for e in errors), errors
