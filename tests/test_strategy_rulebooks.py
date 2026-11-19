"""``tbot.llm.strategy_rulebooks``: shape, the data-honesty accessor, and spot checks that
each rulebook's claims are not contradicted by the real strategy code it describes.

The last group is the point of this file. A short, prompt-ready paragraph is easy to write
and easy to get subtly wrong -- a number that drifted, a condition that is almost but not
quite what the code says. These tests cross-check specific, falsifiable claims in each
rulebook (a config default, a direction-to-side mapping, an exact boolean condition) against
the live source of the strategy it describes, imported and inspected directly rather than
trusted from memory.
"""
from __future__ import annotations

import inspect

import pytest

from tbot.config import DEFAULTS
from tbot.llm.strategy_rulebooks import STRATEGY_RULEBOOKS, rulebook_for
from tbot.paper_trading.compute import long_term
from tbot.shadow_learning.compute import macd_rsi, opening_drive, signal_desk

STRATEGIES = ("opening_drive", "macd_rsi", "long_term", "signal_desk")

# A rulebook is "a few sentences, prompt-sized" per the task that created this module. The
# longest of the four as shipped runs to about 1,450 characters (signal_desk, which has five
# sub-signals to name). 1,600 leaves headroom for small future wording changes while still
# being far short of a full docstring (the opening_drive module docstring alone runs past
# 7,000 characters) and comfortably under a third of `tbot.llm.param_council.MAX_PROMPT_CHARS`
# (3,600) -- the one other prompt-budget figure already in this codebase -- so a council
# prompt built from one rulebook plus its own question text still has most of that budget
# left.
MAX_RULEBOOK_CHARS = 1600


# --------------------------------------------------------------------------- shape / coverage
def test_all_four_live_strategies_have_a_rulebook():
    for strategy in STRATEGIES:
        assert strategy in STRATEGY_RULEBOOKS


def test_no_rulebook_is_empty_or_blank():
    for strategy in STRATEGIES:
        text = STRATEGY_RULEBOOKS[strategy]
        assert isinstance(text, str)
        assert text.strip() != ""


def test_every_rulebook_is_under_the_prompt_budget():
    for strategy, text in STRATEGY_RULEBOOKS.items():
        assert len(text) <= MAX_RULEBOOK_CHARS, (
            f"{strategy}'s rulebook is {len(text)} chars, over the {MAX_RULEBOOK_CHARS} "
            "prompt budget")


def test_the_map_holds_exactly_the_four_live_strategies():
    """Not a strategy the council will never see, and not one short of the four named in the
    task this module was built for (``tier_promotion.STRATEGIES`` carries the same four keys
    elsewhere in this codebase)."""
    assert set(STRATEGY_RULEBOOKS) == set(STRATEGIES)


def test_the_map_is_read_only():
    with pytest.raises(TypeError):
        STRATEGY_RULEBOOKS["opening_drive"] = "rewritten"  # type: ignore[index]


# --------------------------------------------------------------------------- rulebook_for
def test_rulebook_for_returns_the_same_text_as_the_map():
    for strategy in STRATEGIES:
        assert rulebook_for(strategy) == STRATEGY_RULEBOOKS[strategy]


@pytest.mark.parametrize("bad_name", [
    "", "OPENING_DRIVE", "opening-drive", "news", "strategy_space", "jev", "unknown_strategy"])
def test_rulebook_for_returns_none_for_an_unknown_name_never_empty_string(bad_name):
    """CLAUDE.md section 2: unknown is not zero. A caller must see ``None``, not a value that
    reads like a (vacuous) answer -- ``""`` would pass a careless ``if rulebook_for(x):`` check
    exactly the same way a real rulebook does, and ``strategy_space`` is a strategy that was
    actually removed from this codebase (2026-11-12), so it is a realistic, not a contrived,
    wrong name to probe."""
    result = rulebook_for(bad_name)
    assert result is None


def test_rulebook_for_does_not_raise_on_a_non_string():
    """``.get`` on a ``MappingProxyType`` is used rather than ``[...]``, so an unhashable or
    merely-wrong-typed argument from a sloppy caller gets ``None``, not a ``TypeError`` out of
    a module whose whole job is to never hand back a confusing non-answer."""
    assert rulebook_for(None) is None  # type: ignore[arg-type]


# ----------------------------------------------------------- spot checks against the real code
def test_opening_drive_direction_to_side_matches_the_real_contract_selector():
    """The rulebook says 'a call on an up move, a put on a down move'. The opening drive's own
    contract selection (`tbot.compute.contract_selection.DriveFilter.build`, shared by
    `select_contract`) is where that mapping actually lives."""
    from tbot.compute import contract_selection
    source = inspect.getsource(contract_selection)
    assert 'right = "C" if reading.direction == "up" else "P"' in source


def test_opening_drive_move_thresholds_match_the_shipped_defaults():
    """The rulebook states 0.15% on paper and 0.30% on prod."""
    assert DEFAULTS["opening_drive_move_threshold"] == pytest.approx(0.0015)
    from tbot.config import DRIVE_TRIGGER_PROD
    assert pytest.approx(0.0030) == DRIVE_TRIGGER_PROD


def test_opening_drive_fires_once_a_day_by_default():
    """The rulebook says 'once a day by default'. `blocked`'s own `limit` parameter defaults
    to 1, and its docstring says the same thing in its own words."""
    sig = inspect.signature(opening_drive.OpeningDriveLog.blocked)
    assert sig.parameters["limit"].default == 1


def test_opening_drive_rich_expiry_skip_is_a_refusal_not_a_substitution():
    """The rulebook says a 'rich' target expiry is refused rather than swapped for a cheaper
    tenor. The module's own docstring makes the identical claim about `select_contract`."""
    assert "refuses" in opening_drive.__doc__ and "rather than dropping to a cheaper tenor" in opening_drive.__doc__
    assert "RICH" in opening_drive.__doc__


def test_macd_rsi_call_condition_matches_the_real_boolean_exactly():
    """The rulebook's CALL description (RSI at/under the low line AND histogram below zero AND
    just turned up, where 'just turned up' means it was not already rising) is checked against
    `evaluate_bars`'s own literal condition, not against the docstring restating it."""
    source = inspect.getsource(macd_rsi.evaluate_bars)
    assert ("call = (r.rsi <= profile.rsi_low and r.hist < 0.0 and r.hist > r.hist_prev\n"
            "            and r.hist_prev <= r.hist_prev2)") in source
    assert ("put = (r.rsi >= profile.rsi_high and r.hist > 0.0 and r.hist < r.hist_prev\n"
            "           and r.hist_prev >= r.hist_prev2)") in source


def test_macd_rsi_flat_market_is_ignored_not_silently_dropped():
    """The rulebook says a flat (low-ADX) market gets the signal thrown out as
    'flat-ignored'. That literal status string is what `evaluate_bars` actually returns."""
    source = inspect.getsource(macd_rsi.evaluate_bars)
    assert '"flat-ignored"' in source
    assert "r.adx < profile.adx_flat" in source


def test_macd_rsi_lines_and_flat_floor_match_the_shipped_defaults():
    assert DEFAULTS["macd_rsi_rsi_low"] == pytest.approx(30.0)
    assert DEFAULTS["macd_rsi_rsi_high"] == pytest.approx(70.0)
    assert DEFAULTS["macd_rsi_rsi_exit"] == pytest.approx(50.0)
    assert DEFAULTS["macd_rsi_adx_flat"] == pytest.approx(20.0)


def test_macd_rsi_exit_reading_sells_only_on_a_bar_after_the_fill():
    """The rulebook's exit paragraph (RSI crosses back through the exit line, or the histogram
    turns, on a bar that closed AFTER the fill) is checked against `exit_reading`'s own guard."""
    source = inspect.getsource(macd_rsi.exit_reading)
    assert "reading.closes_at <= opened_at" in source
    assert "no five-minute bar has closed since the fill" in source


def test_long_term_direction_to_side_matches_pick_contract():
    """The rulebook says an up move buys a call, a down move a put -- `pick_contract`'s own
    mapping."""
    source = inspect.getsource(long_term.pick_contract)
    assert 'right = "C" if direction == "up" else "P"' in source


def test_long_term_direction_threshold_is_its_own_constant_not_the_drives():
    """The rulebook calls out that long_term reads its OWN 0.15% threshold, copied from (but
    decoupled from) the opening drive's -- not a live read of the drive's own setting."""
    assert pytest.approx(0.0015) == long_term.DIRECTION_MOVE_THRESHOLD
    source = inspect.getsource(long_term.read_direction)
    assert "DIRECTION_MOVE_THRESHOLD" in source
    assert "opening_drive_move_threshold" not in source


def test_long_term_target_dte_and_delta_and_caps_match_the_shipped_defaults():
    assert DEFAULTS["long_term_target_dte"] == 28
    assert DEFAULTS["long_term_max_cost_per_contract"] == pytest.approx(1000.0)
    assert DEFAULTS["long_term_capital_dollars"] == pytest.approx(2000.0)
    source = inspect.getsource(long_term.pick_contract)
    assert "abs(t[2] - 0.35)" in source


def test_long_term_exit_defaults_match_the_rulebooks_broad_summary():
    """The rulebook's one-line note on long_term's exits (15% take-profit, 20% stop, 45-day
    max hold) names the real, shipped default dials this module's own `LongTermProfile`
    reads -- checked here rather than by reading the separate exits module, per the task's own
    scope instruction not to chase exits across the codebase."""
    assert DEFAULTS["long_term_take_profit_fraction"] == pytest.approx(0.15)
    assert DEFAULTS["long_term_stop_fraction"] == pytest.approx(0.20)
    assert DEFAULTS["long_term_max_hold_days"] == 45


def test_long_term_rulebook_said_nothing_of_the_same_day_sale():
    """LONG-TERM-SAME-DAY (18 Nov 2026): the rulebook the council reads must say paper sells every
    lot the day it is bought, name the switch, and agree with the shipped default and the reason
    enum; the 45-day hold stays named, as the backstop it now is."""
    from tbot.paper_trading.risk.long_term_exits import (
        LONG_TERM_LAST_ENTRY_BUFFER_MIN,
        LongTermExitReason,
    )
    text = STRATEGY_RULEBOOKS["long_term"]
    assert DEFAULTS["long_term_same_day_only"] is True
    assert "long_term_same_day_only" in text and "sold the day it is bought" in text
    assert f"last {LONG_TERM_LAST_ENTRY_BUFFER_MIN} minutes" in text
    assert "45-day max hold" in text and "backstops" in text
    assert LongTermExitReason.SESSION_END.value == "long_term_session_end"


def test_signal_desk_excludes_clock_and_names_the_five_it_runs():
    """The rulebook names five generators and says nothing about a sixth. `LIVE_SIGNALS` is
    the module's own list of what it actually runs."""
    assert set(signal_desk.LIVE_SIGNALS) == {
        "conviction", "momentum", "mean_reversion", "macd_cross", "negative_gamma"}
    assert "clock" not in signal_desk.LIVE_SIGNALS


def test_signal_desk_every_signal_also_runs_inverted():
    """The rulebook says each of the five is also run as its exact opposite, ten tags total.
    `propose_signal_desk`'s own loop is where that pairing happens."""
    source = inspect.getsource(signal_desk.propose_signal_desk)
    assert 'for tag, invert in ((name, False), (f"{name}_inverted", True)):' in source


def test_signal_desk_mean_reversion_is_the_textbook_contrarian():
    """The rulebook says mean_reversion reads RSI<=30 as up and RSI>=70 as down -- the exact
    opposite sense from momentum/macd_cross (which read a chart extension/cross directly).

    CONSOLE-RELIABILITY (13 Nov 2026): 30.0/70.0 are now `rsi_low`/`rsi_high` keyword
    defaults, not inline literals in the comparison, so signal_desk's own call site can
    tune them via config -- the defaults themselves still carry the rulebook's numbers.
    """
    from tbot.shadow_learning.research import lab_signals
    source = inspect.getsource(lab_signals.mean_reversion)
    assert "rsi_low: float = 30.0" in source
    assert "rsi_high: float = 70.0" in source
    assert "r <= rsi_low" in source and 'direction = "up"' in source
    assert "r >= rsi_high" in source and 'direction = "down"' in source


def test_signal_desk_money_gate_is_paper_only():
    """The rulebook says the shared money gate refuses on a prod/real-money profile. This is
    the exact function the module calls to decide that, shared with the opening drive."""
    source = inspect.getsource(signal_desk.propose_signal_desk)
    assert "real_money_refusal(" in source


def test_signal_desk_selling_is_not_in_this_module():
    """The rulebook says selling is handled elsewhere (the shared exit ladder). `signal_desk`
    itself should define no exit/should_exit logic of its own."""
    assert not hasattr(signal_desk, "exit_reading")
    assert not hasattr(signal_desk, "should_exit")
