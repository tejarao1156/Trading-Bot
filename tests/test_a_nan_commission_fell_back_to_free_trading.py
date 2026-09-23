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

import datetime as dt
import logging
import math

import pytest

from tbot.broker import fees
from tbot.config import DEFAULTS, NAN_REFUSED_DOWNSTREAM, load_config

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
    left for its consumer to refuse, not quietly zeroed."""
    zero_defaults = {k for k, v in DEFAULTS.items()
                     if isinstance(v, float) and v == 0.0}
    assert zero_defaults <= NAN_REFUSED_DOWNSTREAM, (
        f"NaN in {sorted(zero_defaults - NAN_REFUSED_DOWNSTREAM)} would fall "
        "back to a default of zero")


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
