"""Volatility nobody measured was written up as "$0 of volatility".

The live learning loop passes ``iv_out=g.get("iv_now")`` and nothing in the
repository writes ``iv_now``, so the volatility leg of every live attribution
is ``None``. The winning-on-a-wrong-move verdict formatted that as
``(v or 0)`` and published, as a measured fact:

    "... $30 lost on direction, offset by $0 of volatility. Do not read this
     as the view being right."

The live ``~/.trading-bot/lessons.json`` carried three copies of that
sentence. It says volatility contributed nothing, when volatility was simply
never observed at the exit, and the lesson then implies the gain came from
somewhere that is not volatility. Unknown is not zero.

The losing verdicts had the mirror problem: with the leg unmeasured the
"volatility collapsed" branch can never fire, so a loss to falling implied
volatility is filed as a wrong call or as decay with no word that the one term
that would have told them apart was missing.

Both directions are pinned, because requirement zero applies to a lesson as
much as to an order: a volatility leg that WAS measured must still be
reported with its figure, and the collapse verdict must still fire.
"""

from tbot.learning.attribution import attribute


def _t(**kw):
    base = dict(
        net=0.0, entry_price=3.00, exit_price=3.00, quantity=1,
        spot_in=400.0, spot_out=400.0, delta_at_entry=0.30,
        theta_at_entry=0.26, iv_in=0.45, iv_out=0.45, vega_at_entry=0.20,
        holding_days=0.25, friction=9.0)
    base.update(kw)
    return attribute(**base)


# --- the defect: an unmeasured volatility leg --------------------------------

def test_unmeasured_volatility_is_not_written_up_as_zero_dollars_of_volatility():
    """The exact live probe: a winner on a wrong move, no exit IV recorded."""
    a = _t(net=20.0, spot_out=399.0, iv_out=None)
    assert a.vega_pnl is None
    assert a.direction_was_right is False
    assert "$0 of volatility" not in a.lesson, a.lesson
    assert "volatility was not measured" in a.lesson, a.lesson
    # Still the honest half of the verdict: the view was not right.
    assert "Do not read this as the view being right" in a.lesson
    # And the gain is not credited to volatility nobody observed.
    assert a.primary_cause != "volatility"


def test_unmeasured_volatility_is_named_when_a_wrong_call_loses():
    """A loss with the volatility leg unmeasured cannot rule out a collapse."""
    a = _t(net=-150.0, spot_out=394.0, iv_out=None)
    assert a.vega_pnl is None
    assert a.primary_cause == "direction"
    assert "volatility was not measured" in a.lesson, a.lesson


def test_unmeasured_volatility_is_named_when_decay_is_blamed():
    a = _t(net=-60.0, spot_out=400.0, holding_days=2.0, iv_out=None)
    assert a.vega_pnl is None
    assert a.primary_cause == "decay"
    assert "volatility was not measured" in a.lesson, a.lesson


def test_unmeasured_volatility_is_named_when_a_right_view_still_loses():
    a = _t(net=-40.0, spot_out=401.0, holding_days=2.0, iv_out=None)
    assert a.vega_pnl is None
    assert a.primary_cause.startswith("cost:")
    assert "volatility was not measured" in a.lesson, a.lesson


# --- requirement zero: a measured leg is still reported ----------------------

def test_measured_volatility_is_still_credited_with_its_figure():
    a = _t(net=140.0, spot_out=396.0, iv_in=0.40, iv_out=0.75,
           vega_at_entry=0.30)
    assert a.vega_pnl is not None and a.vega_pnl > 0
    assert a.primary_cause == "volatility"
    assert f"offset by ${a.vega_pnl:,.0f} of volatility" in a.lesson
    assert "not measured" not in a.lesson


def test_a_measured_zero_volatility_move_is_still_reported_as_zero():
    """IV unchanged between entry and exit is a measured $0, not an unknown."""
    a = _t(net=20.0, spot_out=399.0, iv_in=0.45, iv_out=0.45)
    assert a.vega_pnl == 0.0
    assert "offset by $0 of volatility" in a.lesson
    assert "not measured" not in a.lesson
    assert a.primary_cause == "other"


def test_a_measured_volatility_collapse_still_fires_and_carries_no_caveat():
    a = _t(spot_out=399.0, iv_in=0.80, iv_out=0.40, vega_at_entry=0.25,
           net=-190.0)
    assert a.primary_cause == "volatility"
    assert "volatility collapsed" in a.lesson
    assert "not measured" not in a.lesson


def test_measured_volatility_adds_no_caveat_to_the_losing_verdicts():
    for kw in (dict(net=-150.0, spot_out=394.0),
               dict(net=-60.0, spot_out=400.0, holding_days=2.0),
               dict(net=-40.0, spot_out=401.0, holding_days=2.0)):
        a = _t(**kw)
        assert a.vega_pnl is not None
        assert "not measured" not in a.lesson, (kw, a.lesson)
