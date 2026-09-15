"""Why a trade won or lost, not merely whether it did."""
import pytest

from tbot.learning.attribution import attribute


def _t(**kw):
    base = dict(
        net=0.0, entry_price=3.00, exit_price=3.00, quantity=1,
        spot_in=350.0, spot_out=350.0, delta_at_entry=0.35,
        theta_at_entry=0.26, iv_in=0.45, iv_out=0.45, vega_at_entry=0.20,
        holding_days=0.25, friction=9.0)
    base.update(kw)
    return attribute(**base)


def test_right_on_direction_and_still_losing_is_named_as_such():
    """The case this module exists for, and the one a win rate cannot express.

    Measured on the live chain, median decay is 8.61% of premium per day against
    a 2.8% round-trip spread -- a single day of theta costs three times the whole
    bid-ask. So "I was right and lost anyway" is the common outcome, not the
    exotic one, and it implies a completely different fix from being wrong:
    hold for less time, do not stop taking the setup.
    """
    a = _t(spot_out=352.0, holding_days=2.0, net=-30.0,
           entry_price=3.00, exit_price=2.61)
    assert a.direction_was_right
    assert a.primary_cause.startswith("cost:")
    assert "RIGHT" in a.lesson
    assert "holding cost" in a.lesson


def test_theta_is_named_ahead_of_friction_when_it_is_the_bigger_cost():
    """Blaming the spread without checking the clock blames the smaller number."""
    a = _t(spot_out=352.0, holding_days=3.0, net=-50.0, friction=9.0)
    assert a.primary_cause == "cost:theta"
    assert abs(a.theta_pnl) > a.friction


def test_friction_is_named_when_the_trade_was_closed_almost_at_once():
    """On a very short hold the spread really is the dominant cost, and the
    lesson then is about entering at all rather than about holding."""
    a = _t(spot_out=350.5, holding_days=0.01, net=-8.0, friction=9.0,
           theta_at_entry=0.26)
    assert a.primary_cause == "cost:friction"


def test_being_wrong_about_direction_is_not_blamed_on_the_holding_time():
    """The opposite error, and just as costly: if the setup was wrong, holding
    for less time would not have saved it."""
    a = _t(spot_out=344.0, net=-210.0)
    assert a.direction_was_right is False
    assert a.primary_cause == "direction"
    assert "wrong on direction" in a.lesson
    assert "setup" in a.lesson


def test_a_volatility_collapse_is_distinguished_from_a_bad_call():
    """Right after an event and still losing, because the premium deflated with
    it. Indistinguishable from being wrong unless it is decomposed."""
    a = _t(spot_out=349.0, iv_in=0.80, iv_out=0.40, vega_at_entry=0.25,
           net=-190.0)
    assert a.primary_cause == "volatility"
    assert "volatility collapsed" in a.lesson


def test_a_win_reports_what_share_of_the_move_the_costs_took():
    """Winning is not the end of the lesson: a trade that kept a tenth of its
    move is a warning even though it made money."""
    a = _t(spot_out=360.0, net=290.0, holding_days=0.25)
    assert a.primary_cause == "direction"
    assert a.direction_was_right
    assert "right on direction" in a.lesson


def test_profit_while_the_underlying_went_the_wrong_way_is_not_credited_to_the_view():
    """Otherwise a lucky volatility expansion teaches the bot that a bad setup
    works, which is the most expensive kind of wrong lesson."""
    a = _t(spot_out=346.0, iv_in=0.40, iv_out=0.75, vega_at_entry=0.30,
           net=140.0)
    assert a.direction_was_right is False
    assert "Do not read this as the view being right" in a.lesson


def test_a_missing_greek_makes_the_trade_unexplained_rather_than_guessed():
    """A confident explanation of a trade nobody measured is worse than none.

    The standing rule is that unknown is not zero, and it applies to the reason
    for a loss exactly as it applies to a bid size.
    """
    a = _t(delta_at_entry=None, net=-40.0)
    assert a.delta_pnl is None
    assert a.direction_was_right is None
    assert a.primary_cause == "unmeasured"
    assert "cannot be explained" in a.lesson


def test_the_residual_is_reported_rather_than_hidden_in_the_terms():
    """A first-order split does not close exactly, and a remainder that grows is
    information: it says the move was large enough that the entry greeks no
    longer describe it."""
    a = _t(spot_out=420.0, net=1000.0)
    assert a.unexplained is not None
    total = ((a.delta_pnl or 0) + (a.theta_pnl or 0) + (a.vega_pnl or 0)
             - (a.friction or 0) + a.unexplained)
    assert total == pytest.approx(a.net, abs=1e-6), "the split must reconcile"


def test_size_scales_every_term_together():
    one = _t(spot_out=356.0, quantity=1, net=100.0)
    four = _t(spot_out=356.0, quantity=4, net=400.0)
    assert four.delta_pnl == pytest.approx(one.delta_pnl * 4)
    assert four.theta_pnl == pytest.approx(one.theta_pnl * 4)


def test_a_winning_lesson_never_states_arithmetic_that_does_not_add_up():
    """The sentence asserted an identity the numbers do not satisfy.

    "the move earned $181 and costs took $1 of it (1%), leaving $196" is what
    the live loop wrote on 2026-09-08. It reads as $181 - $1 = $196, which is
    false, because `net` is the realised profit and loss while the delta term is
    only one component of it: vega, the second-order remainder and anything the
    recorded greeks do not explain all sit between them.

    A lesson is the record the learning loop is judged on. One whose own numbers
    contradict each other is worse than no lesson, because it is specific,
    plausible and wrong -- and it teaches a reader that the delta term explains
    the outcome when it does not.
    """
    import re

    # A trade that made money on direction and rather more overall, because
    # implied volatility rose while it was held.
    a = _t(spot_out=356.0, iv_out=0.52, net=196.0, entry_price=1.94,
           exit_price=3.90, holding_days=0.04)
    assert a.primary_cause == "direction"

    figures = [float(x.replace(",", ""))
               for x in re.findall(r"\$(-?[\d,]+)", a.lesson)]
    assert len(figures) >= 3, a.lesson
    earned, costs, net = figures[0], figures[1], figures[-1]
    if abs(round(earned - costs) - round(net)) >= 1.0:
        # They do not reconcile, so the lesson must say so rather than imply
        # a subtraction the reader can check and find wrong.
        assert "unexplained" in a.lesson or "residual" in a.lesson, (
            f"the lesson implies {earned} - {costs} = {net}, which is false, "
            f"and names no residual: {a.lesson!r}")


def test_a_lesson_that_does_reconcile_stays_plain():
    """No residual clause where there is no residual to report."""
    # Chosen so the components actually sum: delta $70.00, theta -$0.26,
    # friction $1.00, no volatility change, so net is exactly $68.74 and there
    # is nothing left over to report.
    a = _t(spot_out=352.0, net=68.74, entry_price=3.00, exit_price=3.6874,
           holding_days=0.01, friction=1.0, iv_out=0.45)
    assert a.primary_cause == "direction"
    assert abs(a.unexplained) < 0.01, a.unexplained
    assert "residual" not in a.lesson, a.lesson


# ------------------------------------------- a cost nobody measured is not $0
def test_an_unmeasured_spread_is_never_written_up_as_a_free_trade():
    """EC: `friction=None` was read as a $0 cost and the lesson stated a total.

    Measured on the live loop: `lessons.json.bak` from 2026-09-08 carries
    `"friction": null` on every one of the three decisions it recorded, because
    the caller never measures the entry leg. The ledger can price exactly one
    of those round trips -- entry spread $0.15 and exit spread $0.10 on
    TSLA260916C00380000, so $7.50 + $5.00 = $12.50 against a $115 move, 11% of
    it -- and the lesson accounted for none of it, reporting the theta term
    alone as though it were the whole cost.

    "Nobody measured the spread" and "the spread was free" are opposite claims
    and only one of them is ever true. A cost total that silently omits the
    dominant cost is worse than one that admits it is incomplete.
    """
    a = _t(spot_out=360.0, net=290.0, holding_days=0.25, friction=None)
    assert a.friction is None
    assert "not measured" in a.lesson, a.lesson


def test_an_unmeasured_spread_is_flagged_on_a_losing_lesson_too():
    """The branch this module exists for: right on direction and losing anyway.

    Naming theta as the cost that beat the trade is only defensible when the
    other cost was actually measured. With the spread unmeasured, theta is the
    largest *known* cost, which is a weaker and different statement.
    """
    a = _t(spot_out=352.0, holding_days=2.0, net=-30.0, friction=None,
           entry_price=3.00, exit_price=2.61)
    assert a.direction_was_right
    assert "not measured" in a.lesson, a.lesson


def test_an_unmeasured_spread_is_flagged_on_a_wrong_call_too():
    """"Costs were the smaller part" is a claim, and it needs the costs."""
    a = _t(spot_out=344.0, net=-210.0, friction=None)
    assert a.primary_cause == "direction"
    assert "not measured" in a.lesson, a.lesson


def test_a_term_larger_than_the_position_blames_the_wrong_thing():
    """First order is unbounded; the contract is not.

    ``theta_pnl`` is ``-|theta| * days * 100 * qty``, a first-order expansion
    with nothing in it that knows what the position cost. A $100 long call held
    two days against a $1.00/day theta computes **-$200 of decay** -- more than
    the contract can lose, since a long option's floor is zero.

    The wrong figure is not the damage. Reproduced on this module before the
    fix:

        theta_pnl     -$200.00      (the stake is $100.00)
        unexplained   +$102.00      a phantom gain, to balance the impossible
        primary_cause  direction
        lesson        "wrong on direction: $0 lost on the move itself"

    The underlying did not move at all -- ``spot_out == spot_in`` -- and the
    verdict blames direction, because the unexplained residual the bound would
    have caught is instead absorbed as evidence. **The learning loop eats
    these.** A lesson that mis-attributes its cause is worse than no lesson:
    the calibrator moves the wrong weight, and the module's own rule is that a
    confident explanation of a trade nobody measured "is worse than admitting
    the trade is unexplained".

    So every term is clipped at what the position can actually lose, and the
    clipping is REPORTED rather than silent -- a term that had to be overruled
    is a term the model got wrong, and the reader has to be told which.
    """
    a = attribute(net=-100.0, entry_price=1.00, exit_price=0.00, quantity=1,
                  holding_days=2.0, spot_in=360.0, spot_out=360.0,
                  delta_at_entry=0.40, theta_at_entry=-1.00,
                  vega_at_entry=None, iv_in=None, iv_out=None, friction=2.0)

    stake = 1.00 * 100.0
    assert a.theta_pnl is not None and a.theta_pnl >= -stake, (
        f"decay of ${a.theta_pnl:,.2f} on a ${stake:,.2f} position is more "
        f"than the contract can lose")
    assert a.primary_cause != "direction", (
        "the underlying did not move and the verdict blamed direction")
    assert "$200" not in a.lesson and "$202" not in a.lesson


def test_a_bound_that_had_to_fire_is_stated_rather_than_hidden():
    """A clipped term is the model being overruled, and it has to say so.

    Silently clipping would swap one confident wrong number for another. The
    lesson names the figure the bound refused, so a reader can tell a term the
    market produced from one the arithmetic did.
    """
    a = attribute(net=-100.0, entry_price=1.00, exit_price=0.00, quantity=1,
                  holding_days=2.0, spot_in=360.0, spot_out=360.0,
                  delta_at_entry=0.40, theta_at_entry=-1.00,
                  vega_at_entry=None, iv_in=None, iv_out=None, friction=2.0)
    assert "bound" in a.lesson.lower() or "overrul" in a.lesson.lower(), (
        f"the bound fired and the lesson does not say so: {a.lesson}")


def test_an_ordinary_trade_is_untouched_by_the_bound():
    """The control. A term inside the stake must pass through unchanged.

    A guard that fires on ordinary trades is a guard nobody keeps, and this one
    would quietly rewrite every attribution if its floor were wrong.
    """
    a = attribute(net=-30.0, entry_price=2.00, exit_price=1.70, quantity=1,
                  holding_days=0.3, spot_in=360.0, spot_out=359.0,
                  delta_at_entry=0.40, theta_at_entry=-0.20,
                  vega_at_entry=None, iv_in=None, iv_out=None, friction=2.0)
    assert a.delta_pnl == pytest.approx(0.40 * -1.0 * 100.0)
    assert a.theta_pnl == pytest.approx(-0.20 * 0.3 * 100.0)
    assert "bound" not in a.lesson.lower()
