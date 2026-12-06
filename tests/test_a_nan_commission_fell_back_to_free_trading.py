"""A NaN commission fell back to commission-free trading, silently optimistic.

Two merged fixes disagreed about ``TBOT_COMMISSION_PER_CONTRACT=nan``:

* ``c3bfecd`` (survivor 31): a NaN cost is **refused**. ``fees._cost`` raises
  on a non-finite value, because a NaN fee turns cash into NaN and a guessed
  one flatters the simulator.
* ``a256b06`` (survivor 36): a NaN in any float setting falls back to the
  shipped default, at ERROR, so ``load_config`` never raises at boot.

For almost every key the default is a real, conservative value and the
fallback is right. For the commission the default is ``0.0`` -- "this account
pays nothing" -- so the fallback turned an operator's unreadable commission
into free trading, and every simulated round trip priced $1.30 cheaper than a
$0.65 account pays. CLAUDE.md s2: unknown is not zero, and never an optimistic
assumption that is silent. The config layer now leaves NaN alone for a key
whose consumer refuses it (``config.NAN_REFUSED_DOWNSTREAM``), says so at
ERROR at boot, and the fee module refuses it where it is priced -- exactly as
survivor 31 decided. ``load_config`` still never raises.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import math

import pytest

from tbot.broker import fees
from tbot.config import (
    DEFAULTS,
    MACD_RSI_RANGES,
    NAN_REFUSED_DOWNSTREAM,
    ZERO_MEANS_TSLA_DIAL,
    load_config,
)

ENV = "TBOT_COMMISSION_PER_CONTRACT"
DAY = dt.date(2026, 9, 23)


@pytest.fixture(autouse=True)
def _fresh_commission(monkeypatch):
    """The module caches the first commission it reads; start each test cold."""
    monkeypatch.setattr(fees, "_commission_per_contract", None)


def test_a_nan_commission_fell_back_to_free_trading(caplog):
    """Config: a NaN commission is not turned into the 0.0 default."""
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config({ENV: "nan"})       # never raises at boot
    assert math.isnan(cfg["commission_per_contract"]), (
        f"{ENV}=nan reached the fee model as "
        f"{cfg['commission_per_contract']!r}, an assumed cost")
    assert ENV in caplog.text, "the boot said nothing about a NaN commission"


def test_a_nan_commission_is_refused_where_it_is_priced(monkeypatch):
    """End to end through the process environment: refused, never priced."""
    monkeypatch.setenv(ENV, "nan")
    with pytest.raises(ValueError):
        fees.commission_per_contract()
    with pytest.raises(ValueError):
        fees.schedule_for(DAY)


def test_every_zero_cost_default_is_refused_rather_than_assumed():
    """The structural guard: a float key whose default is 0.0 is a key where
    "fall back to the default" means "assume it is free". Any such key must be
    left for its consumer to refuse, not quietly zeroed -- unless 0.0 is a
    declared sentinel whose meaning a test proves (``ZERO_MEANS_TSLA_DIAL``,
    below)."""
    zero_defaults = {k for k, v in DEFAULTS.items()
                     if isinstance(v, float) and v == 0.0}
    allowed = NAN_REFUSED_DOWNSTREAM | ZERO_MEANS_TSLA_DIAL | ZERO_IS_A_PRICE_LEVEL_NOT_A_COST
    assert zero_defaults <= allowed, (
        f"NaN in {sorted(zero_defaults - allowed)} would fall "
        "back to a default of zero")


ZERO_IS_A_PRICE_LEVEL_NOT_A_COST = frozenset({"long_term_profit_floor_level", "long_term_pause_after_stop_min"})
"""Float keys whose 0.0 default is a price level the operator chose, or a restraint that is not applied, and not a cost.

``long_term_profit_floor_level`` (wave 5, 24 Nov 2026): 0.0 is break-even: an armed lot is sold at its price paid. It prices no fee, so a
fallback to it assumes nothing free, and a NaN never reaches the floor: the range check refuses it with an ERROR and keeps the shipped
0.0 (the test below proves both).

``long_term_pause_after_stop_min`` (LONG-TERM-STOP-COUNT, 24 Nov 2026): 0.0 is OFF, a pause after a stop that is not applied. It prices
no fee, no fee module reads it, and a NaN in the environment falls back to the shipped OFF at ERROR (the same fall-back every float key
has; ``tests/test_long_term_stop_gate_config.py::test_a_nan_pause_line_was_read_as_a_free_cost`` proves both)."""


def test_a_nan_floor_level_was_read_as_a_free_cost(caplog):
    """A NaN level in the environment is refused by its range check, said at ERROR, and the floor runs at the shipped break-even;
    the key is read by no fee module."""
    from tbot.paper_trading.compute.long_term import profit_floor_from_config

    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config({"TBOT_LONG_TERM_PROFIT_FLOOR_LEVEL": "nan"})
    assert cfg["long_term_profit_floor_level"] == 0.0
    assert "TBOT_LONG_TERM_PROFIT_FLOOR_LEVEL" in caplog.text
    assert profit_floor_from_config(cfg) == (True, 0.10, 0.0)
    with open(fees.__file__, encoding="utf-8") as source:
        assert "long_term_profit_floor_level" not in source.read()


def _without_symbol(profile) -> dict:
    out = dataclasses.asdict(profile)
    out.pop("symbol")
    return out


def test_a_per_symbol_dial_whose_zero_means_tslas_value_was_called_a_free_cost():
    """The mistake (19 Oct 2026): twelve SPY/QQQ dials shipped with a default of
    0.0, which MEANS "use TSLA's dial", and the guard above failed the full suite
    because nothing declared that meaning. They are declared in
    ``ZERO_MEANS_TSLA_DIAL``; this proves the meaning. At a NaN (which falls back
    to the 0.0 default) each symbol's profile equals TSLA's, so no number is
    assumed free; a real value inside the TSLA dial's range is taken, so the key
    is read at all. None of them is a cost, and none is in the refused set."""
    from tbot.shadow_learning.compute.macd_rsi_watch import SYMBOL_DIAL_KEYS, profile_for

    declared = {k for keys in SYMBOL_DIAL_KEYS.values() for k in keys.values()}
    assert declared == ZERO_MEANS_TSLA_DIAL
    assert not ZERO_MEANS_TSLA_DIAL & NAN_REFUSED_DOWNSTREAM
    assert all(DEFAULTS[k] == 0.0 for k in ZERO_MEANS_TSLA_DIAL)
    tsla = _without_symbol(profile_for("TSLA", load_config({})))
    for sym, keys in SYMBOL_DIAL_KEYS.items():
        for base_key, key in keys.items():
            cfg = load_config({"TBOT_" + key.upper(): "nan"})
            assert cfg[key] == 0.0, key
            assert _without_symbol(profile_for(sym, cfg)) == tsla, key
            low, high = MACD_RSI_RANGES[base_key]
            real = low if DEFAULTS[base_key] != low else high
            cfg = load_config({"TBOT_" + key.upper(): str(real)})
            assert _without_symbol(profile_for(sym, cfg)) != tsla, key


# ------------------------------------------------ requirement zero: no harm
@pytest.mark.parametrize("raw, expected", [("0", 0.0), ("0.65", 0.65),
                                            ("", 0.0)])
def test_a_real_commission_is_still_charged_exactly(raw, expected,
                                                    monkeypatch, caplog):
    """A legitimate commission, or none set, loads and prices unchanged."""
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config({ENV: raw})
    assert cfg["commission_per_contract"] == expected
    assert ENV not in caplog.text
    monkeypatch.setenv(ENV, raw)
    assert fees.commission_per_contract() == expected
    assert fees.schedule_for(DAY).commission_per_contract == expected


def test_a_nan_in_another_float_key_still_falls_back(caplog):
    """The survivor-36 fallback is kept for every key not in the refused set."""
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config({"TBOT_FEE_OCC_PER_CONTRACT": "nan"})
    assert cfg["fee_occ_per_contract"] == DEFAULTS["fee_occ_per_contract"]
    assert "TBOT_FEE_OCC_PER_CONTRACT" in caplog.text
