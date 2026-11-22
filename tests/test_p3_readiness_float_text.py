"""P3-5 (W3-PAGE, 21 Nov 2026): the readiness note named the capital SETTING as "the float".

His words (19:13:40 ET, line 2): R7 stays as it is ($50 a day for the shadow strategies, 5% of the $1,000 `capital`
setting), and "only the dashboard's readiness text shows the $2,000 float". The float in force is $2,000 (the 4 Nov
ledger event); the `capital` setting is $1,000. The note said "judged against the $1,000.00 float".

The plan said the silent result changes only the text. It does not: `starting_capital` is the DENOMINATOR of the
maximum-drawdown figure the page draws (`research/readiness.py`: the curve starts at `float(starting_capital)`, and
`dd > max_dd` is a failure). A $2,000 base about halves that figure. So "judged against the $2,000 float" over a number
computed on $1,000 would be a false statement. The note now says both numbers and what each is used for, and the
verdict does not move: no base, number or verdict changes (the coordinator's decision, Q-1 default).
"""
from __future__ import annotations

from types import SimpleNamespace

from tbot.web.api import DashboardState, _readiness_view
from tests.test_readiness import _desk, _sixty_sessions

# Everything the verdict is made of. `notes` is the only key that may differ between a float of 1,000 and of 2,000.
VERDICT_KEYS = ("ready", "trades", "trading_days", "win_rate", "wilson_low", "wilson_z", "breakeven", "margin",
                "net_after_costs", "net_after_haircut", "max_drawdown", "n_trials", "graded", "unusable", "unpriced",
                "starting_capital", "failures", "summary", "tier", "money_source")


def _with_float(state: DashboardState, float_in_force) -> DashboardState:
    """A portfolio whose book carries a capital event and the given float, the shape `_effective_float` reads."""
    state.portfolio = SimpleNamespace(book=SimpleNamespace(capital=("deposit",), float_amount=float_in_force))
    return state


def _served(capital: float, float_in_force=None) -> dict:
    refl, entries = _sixty_sessions()
    state = _desk(refl, entries, capital=capital, n_trials=1)
    if float_in_force is not None:
        _with_float(state, float_in_force)
    return _readiness_view(state)


def _base_note(view: dict) -> str:
    notes = [n for n in view["notes"] if "capital setting" in n or "float" in n]
    assert notes, view["notes"]
    return " ".join(notes)


def test_the_readiness_text_named_the_capital_setting_as_the_float():
    text = _base_note(_served(1000.0, 2000.0))
    assert "judged against the $1,000.00 float" not in text, "the capital setting was called the float"
    assert "$1,000.00 capital setting" in text, text
    assert "float in force is $2,000.00" in text, text
    assert "does not use it" in text, "it must say which number the drawdown is measured against"


def test_the_readiness_verdict_moved_with_the_base():
    """A differential guard: the same record under a float of $1,000 and of $2,000. The text may differ; no
    figure of the verdict, no failure and no word of the summary may."""
    small, large = _served(1000.0, 1000.0), _served(1000.0, 2000.0)
    for key in VERDICT_KEYS:
        assert small[key] == large[key], f"{key} moved with the float in force: {small[key]!r} -> {large[key]!r}"
    assert small["starting_capital"] == 1000.0, "the base of the drawdown is still the capital setting"


def test_the_readiness_text_said_a_float_it_did_not_use():
    """The figure the note gives as the drawdown's base is the one the drawdown was computed on: the served
    `max_drawdown` is the one `assess_readiness` returns at that base, and it is not the one at the float in force."""
    view = _served(1000.0, 2000.0)
    assert view["starting_capital"] == 1000.0
    at_float = _served(2000.0)["max_drawdown"]            # what a $2,000 base WOULD have drawn
    assert view["max_drawdown"] != at_float, "the premise: the base moves the figure the page draws"
    assert view["max_drawdown"] > at_float, (view["max_drawdown"], at_float)
    assert "$1,000.00 capital setting" in _base_note(view)


def test_an_equal_float_was_drawn_as_a_second_number():
    text = _base_note(_served(1000.0, 1000.0))
    assert "$1,000.00 capital setting" in text and "also the float in force" in text, text
    assert "does not use it" not in text, text


def test_an_unreadable_float_was_drawn_as_a_number():
    """Unknown is not zero and not the setting: the note says it could not be read."""
    for broken in ("not a number", float("nan")):
        text = _base_note(_served(1000.0, broken))
        assert "float in force could not be read" in text, (broken, text)
        assert "$0.00" not in text and "nan" not in text.lower(), text


def test_a_book_with_no_capital_event_said_the_setting_was_the_float():
    """No ledger event applied: `_effective_float` IS the configured capital, so the two numbers are one."""
    text = _base_note(_served(1000.0))
    assert "$1,000.00 capital setting" in text and "also the float in force" in text, text


def test_the_deflation_note_survived_the_rewrite():
    """`tests/test_readiness_n_trials.py` reads these words; the base sentence must not have eaten them."""
    from tbot.learning import promotion

    text = " ".join(_served(1000.0, 2000.0)["notes"])
    assert f"{len(promotion.ALL_PATHS)} trials" in text and "not corrected for the rule changes" in text, text


# ================================================================================ F3 of the review
def test_an_unknown_capital_record_was_called_the_float_in_force():
    """`capital_record_unknown` is set at boot when the capital table could not be read: the book was built WITHOUT its
    events, so a deposit may be missing. `_effective_float` then falls back to the setting, the two numbers are equal,
    and the note said "which is also the float in force": a claim nobody checked. It says the float could not be
    confirmed."""
    refl, entries = _sixty_sessions()
    state = _desk(refl, entries, capital=1000.0, n_trials=1)
    state.config["capital_record_unknown"] = True
    text = _base_note(_readiness_view(state))
    assert "also the float in force" not in text, text
    assert "$1,000.00 capital setting" in text and "float in force could not be confirmed" in text, text
    # with a ledger float served beside the unknown flag it is still not confirmed: the book was built without events
    text = _base_note(_readiness_view(_with_float(state, 2000.0)))
    assert "float in force could not be confirmed" in text and "$2,000.00" not in text, text


def test_a_book_with_capital_events_and_no_float_was_called_the_float_in_force():
    """Events on the book but no `float_amount`: `_effective_float` falls back to the setting. Not a float read."""
    refl, entries = _sixty_sessions()
    state = _with_float(_desk(refl, entries, capital=1000.0, n_trials=1), None)
    text = _base_note(_readiness_view(state))
    assert "also the float in force" not in text, text
    assert "float in force could not be read" in text, text


def test_a_zero_or_negative_float_was_printed_as_a_float():
    """A float is a sum of money somebody sized against. Zero or below is not one: it is not drawn as `$0.00` or
    `$-5.00`."""
    for broken in (0.0, -5.0):
        text = _base_note(_served(1000.0, broken))
        assert "float in force could not be read" in text, (broken, text)
        assert "$0.00" not in text and "$-5.00" not in text and "-$5.00" not in text, text
