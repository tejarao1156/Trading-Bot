"""A number on every contract, every cycle.

The operator asked for "a conference rate on each and every contract... so I'll
understand which what is a conference rate", and then reported seeing none. The
reason: `buy.confidence` exists only once a contract has been RANKED, which
needs a strategy to have formed a view. On every cycle where nothing had a view
-- most of them -- the column was a dash on all fourteen rows.

`break_even` is the honest always-available replacement: what this specific
contract needs to hit before it pays. It is NOT a claim about direction, which
was measured at ~50% over 1,492 out-of-sample sessions and is not predictable.
"""
from __future__ import annotations

import pathlib

import pytest

from tbot.web.api import _break_even_for


class _Row:
    def __init__(self, cost, friction):
        self.cost = cost
        self.friction = friction


def test_every_contract_gets_a_number_even_with_no_strategy_view():
    """The whole point: it depends on the contract, not on a signal."""
    assert _break_even_for(_Row(160.5, 3.0)) == pytest.approx(0.5187, abs=1e-4)


def test_it_varies_by_contract_which_is_why_it_is_worth_showing():
    """A cheap contract with the same spread needs a higher hit rate.

    Live values: $160.50 premium / $3.00 friction needs 51.9%, while
    $73.50 / $2.00 needs 52.7%. Same book, same instant, different bar.
    """
    rich = _break_even_for(_Row(160.5, 3.0))
    cheap = _break_even_for(_Row(73.5, 2.0))
    assert cheap > rich, "the cheaper contract should need a higher hit rate"


def test_it_reproduces_the_exit_rules_own_geometry():
    """0.5 + c/P, from ExitRules.target_fraction's docstring.

    Reused from `readiness.breakeven_win_rate` rather than reimplemented: the
    same geometry lives in `app._hit_rate_needed`, and a second copy of a
    decision is a second decision.
    """
    for premium, friction in ((160.5, 3.0), (73.5, 2.0), (243.5, 6.0)):
        assert _break_even_for(_Row(premium, friction)) == pytest.approx(
            0.5 + friction / premium, abs=1e-9)


def test_an_unmeasured_cost_is_a_dash_not_a_confident_number():
    """Unknown is not zero, and a made-up bar is worse than an empty cell."""
    assert _break_even_for(_Row(160.5, None)) is None
    assert _break_even_for(_Row(0.0, 3.0)) is None
    assert _break_even_for(_Row(None, 3.0)) is None


def test_the_row_carries_it_and_the_page_reads_it():
    """Writer, carrier, reader -- the rule this repository is named after."""
    import tbot.web.api as api_mod

    src = pathlib.Path(api_mod.__file__).read_text()
    assert '"break_even": _break_even_for(r),' in src, (
        "the potential row no longer carries a per-contract number")

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert "r.break_even" in page, "the Conf column does not read it"
    assert "b.confidence!=null" in page, (
        "the strategy's own confidence must still win when it exists")


def test_it_is_never_presented_as_a_direction_call():
    """Direction is ~50% and unpredictable; this number is a COST, not a view.

    The label must say what the contract needs, never what it will do.
    """
    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert "needs " in page, "the fallback must be labelled as a requirement"
    i = page.index("r.break_even")
    window = page[i - 400:i + 400]
    for banned in ("chance it goes", "probability up", "will rise"):
        assert banned not in window


# ---------------------------------------------------------------------------
# "on the top can i have what confidence it havt to reach to buy that order"
# ---------------------------------------------------------------------------
def test_the_buy_threshold_is_shown_at_the_top_of_the_panel():
    """The bar was served by this endpoint and rendered nowhere.

    So the Conf column showed numbers with nothing to compare them against: a
    reader seeing "31%" had no way to know whether that was close to buying or
    nowhere near it.
    """
    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert "d.threshold" in page, "the page still ignores the threshold it is sent"
    assert "buys at ${bar}%+" in page, (
        "the header chip does not state the bar")
    assert "A contract is bought when a strategy reads" in page, (
        "the note does not spell out what the bar means")


def test_a_reading_is_shown_against_the_bar_not_on_its_own():
    """A bare 31% beside a 40% bar is two numbers the reader must subtract."""
    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert "confPct-barPct" in page, "the gap to the bar is not computed"
    i = page.index("confPct-barPct")
    window = page[i:i + 600]
    assert "+${Math.round(gap)}" in window, "a clearing reading shows no margin"


def test_the_threshold_is_actually_served_by_the_endpoint():
    """The page can only render what it is given."""
    import inspect

    import tbot.web.api as api_mod

    src = inspect.getsource(api_mod)
    assert '"threshold": threshold' in src or '"threshold":' in src, (
        "/api/potential no longer serves the acting threshold")
