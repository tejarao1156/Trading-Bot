"""A NaN or negative halt fraction switched the drawdown halt off, silently.

``config._coerce`` turned ``TBOT_DRAWDOWN_HALT_FRACTION`` into whatever
``float()`` would accept, and ``float()`` accepts ``nan``, ``inf`` and any
negative number. ``float_state`` then checked only ``fraction > 0``, so every
one of those put the halt level at ``-inf``: ``breached`` was false for ever and
``/api/drawdown`` said so. The prod clamp did not help, because it asked
``asked > ceiling`` and ``nan > 0.30`` is False -- a NaN walked under the one
ceiling prod exists to impose, and a negative is below it by definition.

A fraction of zero is the documented off switch and stays one (the operator's
own ``.env`` is trusted to say "off" about its own host). What this closes is a
*typo* reaching the same off state with no word said: ``nan``, ``-0.5``, ``8``
for ``0.8``. Each now falls back to the shipped default -- which prod then
clamps as it clamps any value -- and says so at ERROR, naming the variable.

Never raises. ``load_config`` runs inside ``build`` at every boot, and a raise
there on a value that booted yesterday would be a launchd restart loop with
open positions and no exits running.
"""
from __future__ import annotations

import logging
import math

import pytest

from tbot.config import (
    DEFAULTS,
    NAN_REFUSED_DOWNSTREAM,
    PROD_CEILINGS,
    RETIRED_MODEL_KEYS,
    enforce_profile,
    load_config,
)
from tbot.risk.drawdown import float_state

PROD = {"TBOT_PROFILE": "prod"}
FRACTION = "TBOT_DRAWDOWN_HALT_FRACTION"
TYPOS = ["nan", "NaN", "-0.5", "-inf", "inf", "1.5", "8"]


class _Book:
    """A float that has lost down to ``equity``, all of it realised.

    The three attributes and the one method ``float_state`` reads, and nothing
    else, so the number under test is the fraction and not the ledger.
    """

    def __init__(self, equity: float, float_amount: float = 500.0):
        self.float_amount = self.starting_cash = float_amount
        self.reserve = 0.0
        self._equity = equity

    def equity(self, marks=None) -> float:
        return self._equity


def _book(equity: float, float_amount: float = 500.0) -> _Book:
    return _Book(equity, float_amount)


@pytest.mark.parametrize("raw", TYPOS)
def test_a_nan_or_negative_halt_fraction_switched_the_drawdown_halt_off(raw,
                                                                         caplog):
    """Paper: the typo falls back to the shipped default and says so."""
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config({FRACTION: raw})
    assert cfg["drawdown_halt_fraction"] == DEFAULTS["drawdown_halt_fraction"], (
        f"{FRACTION}={raw} reached the halt as "
        f"{cfg['drawdown_halt_fraction']!r}")
    assert FRACTION in caplog.text, "the fallback was silent"

    state = float_state(_book(90.0), cfg, {})
    assert math.isfinite(state.halt_level)
    assert state.breached, f"{FRACTION}={raw}: a $500 float at $90 is not halted"


@pytest.mark.parametrize("raw", TYPOS)
def test_a_nan_or_negative_halt_fraction_walked_under_the_prod_ceiling(raw):
    """Prod: whatever was typed, the halt is at most the prod ceiling."""
    cfg = load_config({FRACTION: raw, **PROD})
    assert cfg["drawdown_halt_fraction"] == PROD_CEILINGS["drawdown_halt_fraction"]
    # A $1,000 float; 0.30 of it is the $300 the operator named.
    state = float_state(_book(650.0, 1000.0), cfg, {})
    assert state.halt_level == pytest.approx(700.0)
    assert state.breached, f"prod, {FRACTION}={raw}: $1,000 at $650 not halted"


@pytest.mark.parametrize("key", sorted(PROD_CEILINGS))
def test_a_nan_ceiling_key_slipped_under_the_prod_clamp(key):
    """The clamp itself, independent of how a NaN got there: ``nan > ceiling``
    is False, so the clamp read a NaN as tighter than the ceiling."""
    cfg = enforce_profile({key: float("nan")}, PROD)
    assert cfg[key] == PROD_CEILINGS[key], f"prod kept {key}={cfg[key]!r}"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"),
                                 -0.5, 1.5])
def test_float_state_read_an_invalid_fraction_as_no_halt(bad, caplog):
    """The reader, for a config dict that did not come through ``load_config``.

    ``float_state`` is what the engine gates on and what ``/api/drawdown``
    serves, and it turned every one of these into a level of ``-inf``.
    """
    with caplog.at_level(logging.ERROR, logger="tbot.risk.drawdown"):
        state = float_state(_book(90.0), {"drawdown_halt_fraction": bad}, {})
    assert state.halt_fraction == DEFAULTS["drawdown_halt_fraction"]
    assert state.breached, f"fraction {bad!r} read as no halt"
    assert "drawdown_halt_fraction" in caplog.text

    # $340 on a $500 float: halted at prod's 0.30 (level $350), and NOT at the
    # paper default's 0.80 (level $100), so this tells the two fallbacks apart.
    prod = float_state(_book(340.0), {"drawdown_halt_fraction": bad,
                                      "profile": "prod"}, {})
    assert prod.halt_fraction == PROD_CEILINGS["drawdown_halt_fraction"]
    assert prod.breached, "a prod reader fell back to the looser paper default"


# D12 fix round (25 Nov 2026): the six RETIRED model-layer keys have no `TBOT_*` name any more (`ENV_OVERRIDES` leaves them out), so
# a NaN in `TBOT_LLM_SPEND_CEILING_USD` or `TBOT_LLM_CYCLE_BUDGET_S` reaches nothing and logs nothing. Their value cannot become NaN
# through the environment, which is the property this test guards; `tests/test_retired_model_keys_ignore_the_environment.py` pins it.
@pytest.mark.parametrize("key", sorted(
    k for k, v in DEFAULTS.items()
    if isinstance(v, float) and k not in NAN_REFUSED_DOWNSTREAM and k not in RETIRED_MODEL_KEYS))
def test_a_nan_in_any_float_setting_reached_the_bot_as_a_number(key, caplog):
    """The shared root cause. Every comparison against NaN is False, so a NaN
    limit is a limit nothing ever exceeds; no key has a use for one.

    ``NAN_REFUSED_DOWNSTREAM`` is excluded: its default is a zero cost, so its
    NaN is left for the fee module to refuse rather than read as free. See
    ``test_a_nan_commission_fell_back_to_free_trading``."""
    env = f"TBOT_{key.upper()}"
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config({env: "nan"})
    assert not math.isnan(cfg[key]), f"{env}=nan reached the bot as NaN"
    assert env in caplog.text


# ------------------------------------------------ requirement zero: no harm
@pytest.mark.parametrize("raw, expected", [
    ("0", 0.0),        # the documented off switch is still an off switch
    ("0.0", 0.0),
    ("0.05", 0.05),
    ("0.5", 0.5),
    ("0.95", 0.95),
    ("1", 1.0),        # "the whole float, then stop" is a limit, not a typo
])
def test_every_legitimate_halt_fraction_is_left_exactly_as_the_operator_set_it(
        raw, expected, caplog):
    with caplog.at_level(logging.ERROR):
        cfg = load_config({FRACTION: raw})
    assert cfg["drawdown_halt_fraction"] == expected
    assert FRACTION not in caplog.text, "a legitimate value was complained about"
    state = float_state(_book(500.0), cfg, {})
    assert state.halt_fraction == expected
    if expected == 0.0:
        assert not state.breached and state.halt_level == float("-inf")


@pytest.mark.parametrize("raw, expected", [("0", 0.0), ("0.1", 0.1),
                                           ("0.3", 0.3), ("0.9", 0.30)])
def test_prod_still_takes_a_tighter_value_and_the_off_switch(raw, expected):
    assert load_config({FRACTION: raw, **PROD})["drawdown_halt_fraction"] == \
        expected


def test_a_whole_book_does_not_halt_under_any_valid_fraction():
    """The other half of requirement zero: no fallback may shut an undrawn
    desk. A $500 float at $500 is never breached, whatever valid value or
    fallback is in force."""
    for fraction in (0.0, 0.05, 0.3, 0.5, 0.8, 1.0, float("nan"), -1.0):
        for profile in ("paper", "prod"):
            state = float_state(_book(500.0), {"drawdown_halt_fraction": fraction,
                                               "profile": profile}, {})
            assert not state.breached, (fraction, profile)
