"""The legs of a post-mortem add to the ledger's result, to the cent, or they say why not.

An attribution that "explains" a trade by quietly absorbing what it cannot
measure is worse than none: it teaches the bot a cause that was never there.
The method (average Greeks, calendar-day clock) was fixed on the 6 Monday trades
and reproduced to $0.00 on every leg of the research script, then checked out of
sample on 29 Sep; ``postmortem_golden_trades.json`` holds all 11 with every leg.

Each test names one way the split went wrong and fails when it is reinstated.
"""
import dataclasses
import math

import pytest

from tbot.learning import postmortem as pm
from tests.postmortem_support import LEGS, baseline, edge_cases, golden, run

CENT = 0.005


def _baseline_legs():
    return run(baseline())


# ------------------------------------------------------------ the real trades
@pytest.mark.parametrize("trade", golden(), ids=lambda t: f"trade{t['trip']}")
def test_the_golden_trades_still_split_the_way_the_research_split_them(trade):
    out = run(trade)
    want = trade["expected"]

    assert out.status == "complete", out.why
    for name, field in LEGS.items():
        assert getattr(out, field) == pytest.approx(want[name], abs=1e-9), (
            f"trade {trade['trip']} {field}")
    assert out.unexplained_usd == pytest.approx(want["greek_residual"], abs=1e-9)
    assert out.gross == pytest.approx(want["gross"], abs=1e-9)
    assert out.fees == pytest.approx(want["fees"], abs=1e-9)
    assert out.net == pytest.approx(want["net"], abs=1e-9)
    assert out.elapsed_book_s == pytest.approx(want["elapsed_book_s"], abs=1e-6)


def test_the_eleven_golden_trades_add_to_the_ledgers_minus_fifty_six_thirty_two():
    """The published totals: move +58.77, volatility -73.44, decay -28.78,
    spread -21.00, paper-venue price improvement +11.00, unexplained -1.53,
    fees -1.32, net -56.32."""
    outs = [run(t) for t in golden()]

    def total(field):
        # the published totals add the rows AS SHOWN, each rounded to the cent
        return round(sum(round(getattr(o, field), 2) for o in outs), 2)

    assert len(outs) == 11
    assert total("move_usd") == 58.77
    assert total("volatility_usd") == -73.44
    assert total("decay_usd") == -28.78
    assert total("spread_usd") == -21.00
    assert total("venue_fill_usd") == 11.00
    assert total("unexplained_usd") == -1.53
    assert total("fees") == 1.32
    assert total("net") == -56.32
    assert round(sum(round(o.net - o.venue_fill_usd, 2) for o in outs), 2) == -67.32


@pytest.mark.parametrize("trade", golden(), ids=lambda t: f"trade{t['trip']}")
def test_the_legs_do_not_add_to_the_ledger_gross(trade):
    out = run(trade)
    ledger_gross = (trade["exit_fill"]["price"] - trade["entry_fill"]["price"]) * 100.0

    legs = (out.move_usd + out.decay_usd + out.volatility_usd + out.spread_usd
            + out.venue_fill_usd + out.unexplained_usd)

    assert legs == pytest.approx(ledger_gross, abs=1e-9)
    assert legs - out.fees == pytest.approx(out.net, abs=1e-9)
    assert abs(out.identity_error) < 1e-9
    # to the cent, which is what a reader of the rounded rows will check
    shown = [round(v, 2) for v in (out.move_usd, out.decay_usd, out.volatility_usd,
                                   out.spread_usd, out.venue_fill_usd,
                                   out.unexplained_usd)]
    assert abs(sum(shown) - round(ledger_gross, 2)) < 0.035


# ------------------------------------------------------------ the clock
def test_the_trading_day_clock_double_counted_intraday_decay():
    """Theta is per CALENDAR day on this vendor: 0.81-1.14 times vendor theta
    measured on 24 (day x hold) cells. Dividing by a 6.5-hour session (23,400 s)
    counted the overnight twice and put +$21 of error on a five-hour hold."""
    case = baseline()
    out = run(case)
    theta_in, theta_out = case["entry_row"]["theta"], case["exit_row"]["theta"]
    elapsed = out.elapsed_book_s

    calendar = 0.5 * (theta_in + theta_out) * elapsed / 86_400.0 * 100.0
    trading = 0.5 * (theta_in + theta_out) * elapsed / 23_400.0 * 100.0

    assert out.decay_usd == pytest.approx(calendar, abs=1e-12)
    assert out.decay_usd == pytest.approx(-3.2183486, abs=1e-6)
    assert abs(trading - out.decay_usd) > 8.0, "the two clocks must differ for this test to mean anything"
    assert pm.CALENDAR_DAY_S == 86_400.0


# ------------------------------------------------------------ unknown is not zero
@pytest.mark.parametrize("flag", ["iv_known", "vega_known"])
@pytest.mark.parametrize("end", ["entry_row", "exit_row"])
def test_a_placeholder_zero_vega_was_attributed_as_a_zero_volatility_leg(flag, end):
    """The vendor writes a placeholder zero when it did not solve iv/vega. Reading
    it as a measured zero said 'volatility did nothing' about a trade whose
    volatility cost $25."""
    want = _baseline_legs()
    case = baseline()
    case[end][flag] = False

    out = run(case)

    assert out.status == pm.PARTIAL
    assert out.volatility_usd is None, "an unknown leg is None, never 0.0"
    assert "volatility leg is unknown" in " ".join(out.why)
    # the vega dollars are inside unexplained, to the cent
    assert out.unexplained_usd == pytest.approx(want.unexplained_usd + want.volatility_usd, abs=1e-9)
    assert out.unexplained_usd == pytest.approx(-26.12822638090273, abs=1e-9)
    assert abs(out.identity_error) < 1e-9


def test_a_missing_iv_is_unknown_not_a_zero_change():
    case = baseline()
    case["exit_row"]["iv"] = None
    out = run(case)
    assert out.volatility_usd is None and out.status == pm.PARTIAL


@pytest.mark.parametrize("missing,leg", [("theta", "decay_usd"), ("delta", "move_usd"),
                                          ("underlying_last", "move_usd")])
def test_a_missing_leg_was_spread_across_the_others(missing, leg):
    """The other legs are exactly what they are with everything known: an unknown
    leg is never rescaled across them, and its dollars sit in unexplained."""
    want = _baseline_legs()
    case = baseline()
    case["exit_row"][missing] = None

    out = run(case)

    assert out.status == pm.PARTIAL
    assert getattr(out, leg) is None
    for field in ("move_usd", "decay_usd", "volatility_usd"):
        if field != leg:
            assert getattr(out, field) == pytest.approx(getattr(want, field), abs=1e-12), (
                f"{field} changed because {leg} was unknown")
    assert out.spread_usd == pytest.approx(want.spread_usd, abs=1e-12)
    assert out.unexplained_usd == pytest.approx(
        want.unexplained_usd + getattr(want, leg), abs=1e-9)
    assert abs(out.identity_error) < 1e-9


@pytest.mark.parametrize("side", ["entry_row", "exit_row"])
@pytest.mark.parametrize("field", ["bid", "ask", "mid"])
@pytest.mark.parametrize("bad", [0.0, None])
def test_a_one_sided_quote_became_a_mid(side, field, bad):
    """A missing or zero price at EITHER end leaves no mid, so no split."""
    case = baseline()
    case[side][field] = bad
    out = run(case)
    assert out.status == pm.UNAVAILABLE, f"{side}.{field}={bad!r} was priced"
    assert "one-sided, crossed or zero quote" in out.why[0]
    assert out.move_usd is None and out.spread_usd is None and out.unexplained_usd is None


def test_a_crossed_quote_became_a_mid():
    case = baseline()
    case["entry_row"]["bid"], case["entry_row"]["ask"] = 0.96, 0.95
    assert run(case).status == pm.UNAVAILABLE


def test_an_iv_in_percent_points_was_read_as_a_decimal():
    """52.01 is 5,201%. Treated as a decimal it makes the vega leg 100x too big."""
    case = baseline()
    case["exit_row"]["iv"] = 52.01

    out = run(case)

    assert out.status == pm.PARTIAL
    assert out.volatility_usd is None
    assert "unit error is possible" in " ".join(out.why)
    assert out.unexplained_usd == pytest.approx(-26.12822638090273, abs=1e-9)


def test_two_contracts_were_priced_as_one():
    one = _baseline_legs()
    case = baseline()
    case["quantity"] = 2

    two = run(case)

    for field in (*LEGS.values(), "unexplained_usd", "gross"):
        assert getattr(two, field) == pytest.approx(2 * getattr(one, field), abs=1e-9), field
    # fees are the caller's totals for the whole position, not scaled again
    assert two.fees == one.fees


@pytest.mark.parametrize("bad", [0, -1, None, "x"])
def test_a_quantity_that_is_not_a_count_was_priced_as_one_contract(bad):
    case = baseline()
    case["quantity"] = bad
    out = run(case)
    assert out.status == pm.UNAVAILABLE and "quantity" in out.why[0]


def test_entry_and_exit_in_one_snapshot_measured_a_change_of_nothing():
    case = next(c for c in edge_cases() if c["name"] == "same_snapshot")
    out = run(case)
    assert out.status == pm.PARTIAL and out.same_snapshot
    assert out.move_usd is None and out.decay_usd is None and out.volatility_usd is None


def test_a_hold_beyond_the_measured_range_was_vouched_for():
    case = next(c for c in edge_cases() if c["name"] == "outside_validated_hold")
    out = run(case)
    assert out.status == pm.PARTIAL
    assert "outside the validated hold range" in out.why[0]
    assert out.decay_usd is not None, "the legs are shown, only not vouched for"
    assert pm.bundles(out) is None


# ------------------------------------------------------------ the noise band
def _with_unexplained(value, quantity=1):
    out = run(baseline())
    return dataclasses.replace(out, unexplained_usd=value, quantity=quantity)


def test_the_unexplained_line_was_called_small_when_it_was_above_the_noise_band():
    assert pm.UNEXPLAINED_P90_USD == 3.5 and pm.NOISE_USD == 1.0
    loud = pm.reading(_with_unexplained(-3.51))
    quiet = pm.reading(_with_unexplained(-3.49))
    assert "above the usual noise" in loud
    assert "Unexplained $3.51" in loud
    assert "above the usual noise" not in quiet


def test_the_noise_band_scales_with_the_quantity():
    # $4.00 over two contracts is $2.00 each: inside the band
    assert "above the usual noise" not in pm.reading(_with_unexplained(-4.0, quantity=2))
    assert "above the usual noise" in pm.reading(_with_unexplained(-7.01, quantity=2))


# ------------------------------------------------------------ every edge case
@pytest.mark.parametrize("case", edge_cases(), ids=lambda c: c["name"])
def test_every_edge_case_answers_what_the_research_prototype_answered(case):
    want = case["expected"]
    if "raises" in want:
        with pytest.raises(ValueError) as caught:
            run(case)
        assert str(caught.value) == want["message"]
        return

    out = run(case)

    assert out.status == want["status"]
    assert list(out.why) == want["why"]
    assert out.gross == pytest.approx(want["gross"], abs=1e-9)
    assert out.net == pytest.approx(want["net"], abs=1e-9)
    for name, field in LEGS.items():
        expected = want[name]
        got = getattr(out, field)
        if expected is None:
            assert got is None, f"{field} must be unknown, got {got}"
        else:
            assert got == pytest.approx(expected, abs=1e-9), field
    if want["unexplained"] is None:
        assert out.unexplained_usd is None
        assert out.identity_error is None
    else:
        assert out.unexplained_usd == pytest.approx(want["unexplained"], abs=1e-9)
        assert abs(out.identity_error) < 1e-9
        assert math.isfinite(out.identity_error)


def test_the_edge_case_file_holds_the_thirteen_cases_the_research_ran():
    names = [c["name"] for c in edge_cases()]
    assert len(names) == 13
    assert "baseline" in names and "a_real_call_interim" in names


# ------------------------------------------------------------ what is said about it
def test_the_reading_is_the_sentence_the_design_shows_for_trade_one():
    out = run(golden()[0])
    assert pm.reading(out) == (
        "Lost $8.12: implied volatility fell 3.9 points, -$25.08; TSLA's move paid "
        "+$22.85; time decay took $3.22; spread and fees took $1.62.")


def test_a_trade_that_could_not_be_explained_is_never_given_a_cause():
    case = baseline()
    case["exit_row"]["source"] = "cboe_delayed"
    out = run(case)
    text = pm.reading(out)
    assert text.startswith("Not explained: ")
    assert "volatility" not in text and "$" not in text
    assert pm.bundles(out) is None


def test_the_three_bundles_that_do_not_depend_on_the_clock():
    out = run(golden()[0])
    b = pm.bundles(out)
    assert {k: round(v, 2) for k, v in b.items()} == {
        "move": 22.85, "time_and_volatility": -28.30, "costs": -1.62}
