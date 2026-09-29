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
    def __init__(self, cost, friction, premium=None):
        self.cost = cost
        self.friction = friction
        # A round trip is spread PLUS decay. The first version of this fixture
        # had no premium because the code it tested charged only the spread,
        # which understated the bar by 36.6 points on a live contract.
        self.premium = premium if premium is not None else (cost or 0) / 100.0


class _Quote:
    def __init__(self, theta):
        self.theta = theta


def test_every_contract_gets_a_number_even_with_no_strategy_view():
    """The whole point: it depends on the contract, not on a signal."""
    got = _break_even_for(_Row(160.5, 3.0), _Quote(-0.05))
    assert got is not None and 0.5 < got < 1.0


def test_decay_is_charged_not_only_the_spread():
    """The bug this file shipped, pinned as a number.

    `app._hit_rate_needed` has always charged spread AND the decay of the hold.
    This panel charged only the spread, so it showed 51.2% where the ranker said
    87.7% for the same contract -- the smaller of two numbers for the one figure
    an operator was told meant "what this needs before it pays".
    """
    spread_only = 0.5 + 3.0 / 160.5                 # the old, wrong arithmetic
    with_decay = _break_even_for(_Row(160.5, 3.0), _Quote(-0.40))
    assert with_decay > spread_only + 0.05, (
        f"decay is not being charged: {with_decay:.4f} vs {spread_only:.4f}")


def test_an_absent_theta_is_charged_at_the_measured_worst_case():
    """Unknown is not zero. Reading an absent theta as free is how a hold
    becomes unmanaged, which `ExitRules.assumed_daily_decay` exists to prevent."""
    no_theta = _break_even_for(_Row(160.5, 3.0), None)
    assert no_theta is not None
    assert no_theta > 0.5 + 3.0 / 160.5


def test_it_varies_by_contract_which_is_why_it_is_worth_showing():
    """A cheap contract with the same spread needs a higher hit rate.

    Live values: $160.50 premium / $3.00 friction needs 51.9%, while
    $73.50 / $2.00 needs 52.7%. Same book, same instant, different bar.
    """
    rich = _break_even_for(_Row(160.5, 3.0), _Quote(-0.05))
    cheap = _break_even_for(_Row(73.5, 2.0), _Quote(-0.05))
    assert cheap != rich, "the bar must depend on the contract"


def test_it_reproduces_the_exit_rules_own_geometry():
    """0.5 + c/P, where c is the FULL round trip: spread plus decay.

    `ExitRules.target_fraction`'s docstring gives the geometry; `_hit_rate_needed`
    gives the cost. Reused from `readiness.breakeven_win_rate` rather than
    reimplemented -- a second copy of a decision is a second decision.
    """
    from tbot.risk.exits import SESSION_HOURS, ExitRules

    rules = ExitRules()
    for premium, friction, theta in ((160.5, 3.0, -0.05), (73.5, 2.0, -0.02)):
        decay = abs(theta) * (rules.max_hold_hours / SESSION_HOURS) * 100.0
        want = 0.5 + (friction + decay) / premium
        got = _break_even_for(_Row(premium, friction), _Quote(theta))
        assert got == pytest.approx(want, abs=1e-9)


def test_an_unmeasured_cost_is_a_dash_not_a_confident_number():
    """Unknown is not zero, and a made-up bar is worse than an empty cell."""
    assert _break_even_for(_Row(160.5, None)) is None
    assert _break_even_for(_Row(0.0, 3.0)) is None
    assert _break_even_for(_Row(None, 3.0)) is None


def test_the_row_carries_it_and_the_page_reads_it():
    """Writer, carrier, reader -- the rule this repository is named after."""
    import tbot.web.api as api_mod

    src = pathlib.Path(api_mod.__file__).read_text()
    # `ctx.get("exit_rules")` joined the call (api-1#17: the engine's own
    # published exit rules, when published, rather than a hardcoded
    # `ExitRules()` every time) -- still one call, still one per-contract
    # number.
    assert '"break_even": _break_even_for(r, quote, ctx.get("exit_rules")),' in src, (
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
    # UI-7 dropped the word "conviction" from the tag (the column heading now
    # says "Buy score (bar 40%)"), but the bar is still stated twice: in the
    # tag and in the heading of the column it is the bar for.
    assert "bar ${bar}% · " in page, (
        "the header chip does not state the bar")
    assert "Buy score (bar ${bar}%)" in page, (
        "the Buy score column does not name the bar it is judged against")
    assert "learning —" in page or "learning \u2014" in page, (
        "the header does not lead with the learned state")
    assert "A contract is bought when a strategy reads" in page, (
        "the note does not spell out what the bar means")


def test_a_reading_is_shown_against_the_bar_not_on_its_own():
    """A bare 31% beside a 40% bar is two numbers the reader must subtract."""
    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    # UI-7: the Buy score cell says "31% · 9 short" or "43% · clears" instead
    # of a bare "+9"/"-9" suffix. The reading is still stated against the bar,
    # and both directions still say how far.
    assert "barPct-confPct" in page, "the gap to the bar is not computed"
    i = page.index("barPct-confPct")
    window = page[i - 300:i + 300]
    assert "clears" in window and "short" in window, (
        "a reading does not say whether it clears the bar, or by how much it falls short")


def test_the_threshold_is_actually_served_by_the_endpoint():
    """The page can only render what it is given."""
    import inspect

    import tbot.web.api as api_mod

    src = inspect.getsource(api_mod)
    assert '"threshold": threshold' in src or '"threshold":' in src, (
        "/api/potential no longer serves the acting threshold")
