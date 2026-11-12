"""FRIDAY-MODE item 6: the rich-expiry skip could not see past 45 days, and read that as "not rich".

The mistake (CLAUDE.md section 2, "unknown is not zero"). ``assess_volatility`` has a default
``max_dte`` of 45. The market view and R10 called it without the configured ``max_dte``, so an
expiry past 45 days had no volatility reading, and the drive's ``_is_rich`` answered False for an
expiry with no reading. An expiry that nobody measured passed the rich-expiry skip. With the
window at 90 days the drive could buy a 60-day expiry priced 11 points over realised and the
funnel would not have said a word (``docs/audit/research/friday-mode-expiries.md`` section 3.3,
reproduced there on the recorded books of 8 and 19 Oct 2026).

Two repairs, one test each, plus the R10 reader:

* the reading reaches the configured window (``reading_dte``), so a far expiry is MEASURED;
* an in-window expiry that still has no reading is a named refusal, never a pass.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math

import pytest

from tbot.compute.marketview import build_view
from tbot.compute.volatility import Richness, assess_volatility
from tbot.config import load_config
from tbot.shadow_learning.compute.opening_drive import drive_funnel, select_contract
from tests._capital_support import engine_for
from tests.test_opening_drive import DAY, _at, _quote, _reading, _snapshot

FAR = DAY + dt.timedelta(days=52)          # 52 days out: past the old 45-day reading window
NEAR = DAY + dt.timedelta(days=9)


def _config() -> dict:
    """Paper defaults with the window the Friday mode asks for, in stated numbers."""
    return load_config({}) | {"max_dte": 90, "opening_drive_budget_share": 1.0}


def _closes_for_about_30_percent() -> list[float]:
    """31 closes whose 21-day realised volatility is about 30%."""
    closes = [100.0]
    for i in range(30):
        closes.append(closes[-1] * math.exp(0.0189 if i % 2 else -0.0189))
    return closes


def _far_book(config: dict, *, iv: float):
    """One call 52 days out, at the money, inside every other gate of the drive."""
    quote = dataclasses.replace(
        _quote(402.0, "C", FAR, delta=0.45, **_at(0.6, config, spread=0.005)), iv=iv)
    return _snapshot([quote]), quote


def test_an_expiry_past_45_days_had_no_volatility_reading_and_passed_as_not_rich():
    """The 60-day expiry the operator asked for, priced 30 points over realised, was bought.

    The view is built the way the live cycle builds it (``max_dte`` from the configuration). On
    the base code it had no reading for a 52-day expiry, ``_is_rich`` read that as False, and the
    drive's pick was this very contract.
    """
    config = _config()
    snap, _ = _far_book(config, iv=0.60)
    view = build_view(snap, [], max_dte=config["max_dte"],
                      daily_closes=_closes_for_about_30_percent())

    assert FAR in view.vols, "no volatility reading for an expiry inside the configured window"
    assert view.vols[FAR].richness is Richness.RICH
    assert select_contract(snap, _reading(), asof=DAY, config=config, vols=view.vols) is None, (
        "the drive bought an expiry the surface calls rich because the view could not see it")
    funnel = drive_funnel(snap, _reading(), asof=DAY, config=config, vols=view.vols)
    assert funnel.first_zero == "rich", funnel.sentence()


def test_the_far_expiry_is_still_bought_when_it_is_measured_and_fair():
    """The control: the refusal above is the volatility, not the fixture."""
    config = _config()
    snap, quote = _far_book(config, iv=0.31)
    view = build_view(snap, [], max_dte=config["max_dte"],
                      daily_closes=_closes_for_about_30_percent())
    assert view.vols[FAR].richness is not Richness.RICH
    picked = select_contract(snap, _reading(), asof=DAY, config=config, vols=view.vols)
    assert picked is not None and picked.occ_symbol == quote.occ_symbol


def test_an_expiry_with_no_volatility_reading_was_a_pass_not_a_refusal():
    """A surface that exists and has nothing for this expiry is "unknown", and unknown is refused.

    Formerly ``test_an_expiry_with_no_volatility_reading_is_not_treated_as_rich`` (tests/
    test_opening_drive.py), whose premise was that refusing "would stop the strategy on every
    session the surface is thin". The premise changed on 19 Oct 2026: that reading let a 52-day
    expiry nobody measured through the skip. The refusal is named, so a thin surface is a
    visible reason and not a silent buy.
    """
    config = _config()
    snap, _ = _far_book(config, iv=0.31)
    near = DAY + dt.timedelta(days=3)
    other_expiry_only = {near: assess_volatility(
        _snapshot([dataclasses.replace(_quote(402.0, "C", near, delta=0.45,
                                              **_at(0.6, config, spread=0.005)), iv=0.31)]),
        DAY, daily_closes=_closes_for_about_30_percent())[near]}

    for surface in ({}, other_expiry_only):
        assert select_contract(snap, _reading(), asof=DAY, config=config, vols=surface) is None
        funnel = drive_funnel(snap, _reading(), asof=DAY, config=config, vols=surface)
        assert funnel.first_zero == "rich"
        assert f"no volatility reading for {FAR:%d %b}" in funnel.sentence(), funnel.sentence()


def test_no_surface_at_all_is_not_a_judgement_the_caller_asked_for():
    """``vols=None`` is a caller that supplied no surface (a replay, a research tool).

    Pinned so that the refusal above cannot grow into "every research caller is refused". The live
    call sites hand a mapping, ``{}`` when the cycle has no view.
    """
    config = _config()
    snap, _ = _far_book(config, iv=0.31)
    assert select_contract(snap, _reading(), asof=DAY, config=config, vols=None) is not None


def test_the_reading_window_is_never_narrower_than_it_was():
    """``reading_dte`` is the larger of 45 and the configured ``max_dte``.

    A ``max_dte`` of 14 must not shrink the surface the other readers (the desk's
    ``apply_volatility``, R10's curve, the front-expiry test) have always had.
    """
    from tbot.compute.volatility import DEFAULT_READING_DTE, reading_dte

    assert DEFAULT_READING_DTE == 45
    assert reading_dte(14) == 45
    assert reading_dte(45) == 45
    assert reading_dte(90) == 90
    assert reading_dte(None) == 45
    assert reading_dte("junk") == 45
    assert reading_dte(float("nan")) == 45


def test_r10_curve_stopped_at_45_days_whatever_max_dte_was():
    """R10 reads the same surface; at ``max_dte`` 90 its curve must contain the 52-day expiry."""
    from tbot.risk.portfolio import Portfolio

    config = _config()
    near = DAY + dt.timedelta(days=3)
    quotes = [
        dataclasses.replace(_quote(402.0, "C", near, delta=0.45, **_at(0.6, config, spread=0.005)), iv=0.40),
        dataclasses.replace(_quote(402.0, "C", FAR, delta=0.45, **_at(0.6, config, spread=0.005)), iv=0.42),
    ]
    snap = _snapshot(quotes)
    eng = engine_for(Portfolio(starting_cash=1000.0), config=config)
    _front, _baseline, curve = eng._term_structure(snap, DAY)
    assert curve is not None and FAR in {e for e, _iv in curve}

    narrow = engine_for(Portfolio(starting_cash=1000.0),
                        config=load_config({}) | {"max_dte": 45})
    _f, _b, narrow_curve = narrow._term_structure(snap, DAY)
    assert narrow_curve is None or FAR not in {e for e, _iv in narrow_curve}, (
        "at max_dte 45 the curve is what it always was")


def test_a_far_expiry_with_a_reading_but_no_baseline_is_not_the_missed_reading():
    """Scope, stated: a reading with no realised baseline is a different unknown.

    ``realised`` is None when the daily closes are missing. That is a property of the baseline,
    not of the expiry, and it stays as it was (richness UNKNOWN, not rich); refusing it would stop
    the drive at every start before the daily bars load. Said here so nobody reads item 6 as
    having closed it.
    """
    config = _config()
    snap, _ = _far_book(config, iv=0.60)
    view = build_view(snap, [], max_dte=config["max_dte"], daily_closes=None)
    assert FAR in view.vols and view.vols[FAR].richness is Richness.UNKNOWN
    assert select_contract(snap, _reading(), asof=DAY, config=config,
                           vols=view.vols) is not None


@pytest.mark.parametrize("band", [0.05, 0.09])
def test_the_far_expiry_obeys_the_drives_own_band(band):
    """The band the operator kept (0.09) is applied to the far expiry exactly as to a near one."""
    config = _config() | {"opening_drive_rich_premium_max": band}
    snap, _ = _far_book(config, iv=0.60)
    view = build_view(snap, [], max_dte=config["max_dte"],
                      daily_closes=_closes_for_about_30_percent())
    assert select_contract(snap, _reading(), asof=DAY, config=config, vols=view.vols) is None
