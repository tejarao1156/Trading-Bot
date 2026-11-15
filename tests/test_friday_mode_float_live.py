"""FRIDAY-MODE item 4 through the live entry point: the drive reads the float in force.

``tests/test_friday_mode_capital.py`` proves ``lab_budget``, ``DriveFilter.build`` and
``select_contract`` take the float, and that ``app.py`` passes an argument at every call. These
prove the VALUE: the proposer's own function, handed a state whose book carries a deposit, buys a
$1,115 contract that the same function refuses on the declared $1,000 float.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from tbot import app as app_mod
from tbot.app import _float_in_force, _opening_drive_intents
from tbot.config import load_config
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio
from tbot.shadow_learning.compute.opening_drive import OpeningDriveLog
from tbot.web.api import DashboardState
from tests.test_opening_drive import (
    DAY,
    _drive_surface,
    _DriveView,
    _et,
    _quote,
    _series,
    _snapshot,
    _vol,
)

FAR = DAY + dt.timedelta(days=12)


def _big_chain():
    """Calls $915 to $1,345 a contract, twelve days out and priced at the
    surface's own fair value (so the repricer does not call them "offered above fair value"):
    inside every gate of the drive but the budget."""
    return _snapshot([
        _quote(400.0, "C", FAR, bid=13.40, ask=13.45, delta=0.40, theta=-0.20),
        _quote(405.0, "C", FAR, bid=11.10, ask=11.15, delta=0.48, theta=-0.20),
        _quote(410.0, "C", FAR, bid=9.10, ask=9.15, delta=0.36, theta=-0.20),
    ])


def _propose(tmp_path, portfolio, name):
    chain = _big_chain()
    state = DashboardState()
    state.intraday = _series(DAY, open_px=400.0, last_px=402.40)
    state.portfolio = portfolio
    result = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL, market_open=True)
    intents = _opening_drive_intents(
        chain, result, config=load_config({}), state=state,
        drive_log=OpeningDriveLog(path=tmp_path / f"{name}.json"),
        surface=_drive_surface(chain), asof=DAY,
        view=_DriveView(0.90, vols={FAR: _vol(FAR, implied=0.42)}))
    return intents, result


def test_the_live_drive_ignored_a_deposit_that_raised_r2s_cap(tmp_path):
    """The whole point of item 4, from the entry point. $5,000 on the book: R2's cap is $1,500
    and the drive buys the $1,115 contract. $1,000: the cap is $400 and it does not."""
    funded, result = _propose(tmp_path, Portfolio(starting_cash=5000.0), "funded")
    assert funded and funded[0].legs[0].quote.ask == 11.15, result.errors
    thin, result = _propose(tmp_path, Portfolio(starting_cash=1000.0), "thin")
    assert not thin, "the $1,115 contract was bought on a $1,000 float"
    assert any("budget" in e for e in result.errors), result.errors


def test_the_float_in_force_was_read_from_something_that_is_not_the_book(monkeypatch):
    """``_float_in_force`` is the portfolio's own ``float_amount``, and anything else is None."""
    assert _float_in_force(SimpleNamespace(portfolio=Portfolio(starting_cash=5000.0))) == 5000.0
    assert _float_in_force(SimpleNamespace(portfolio=None)) is None
    assert _float_in_force(SimpleNamespace()) is None
    for junk in (float("nan"), float("inf"), True, "5000"):
        assert _float_in_force(SimpleNamespace(portfolio=SimpleNamespace(float_amount=junk))) \
            is None, junk

    class Broken:
        @property
        def float_amount(self):
            raise RuntimeError("the book could not answer")

    assert _float_in_force(SimpleNamespace(portfolio=Broken())) is None
    assert callable(app_mod._float_in_force)


@pytest.mark.parametrize("deposit_float", [1000.0, 1520.25, 5520.25])
def test_the_budget_grows_with_the_float_and_never_past_the_cap(deposit_float):
    """400 at the declared float, then 0.40 of the float, then the $1,500 cap."""
    from tbot.shadow_learning.compute.opening_drive import lab_budget

    cfg = load_config({})
    expected = min(max(1000.0, deposit_float) * 0.40, 1500.0)
    assert lab_budget(cfg, deposit_float) == pytest.approx(expected)
