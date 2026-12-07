"""The practice copy of "sell at the gap's maximum": its pre-registered judging rule and family are fixed here, before any session they judge (7 Dec 2026).

These tests pin the CONSTANTS only (the second commit of the build holds every behaviour test). A constant is a pre-registration: moving one is a new
``RULE_TAG`` and a new ``gm_version()`` with its own entry, never a silent edit. Each test says what it pins and why; the literals below are the ones the
research report R-G section 6.3 and the coordinator's defaults fixed on 6-7 Dec 2026.

They pass on the first commit by design: the first commit holds the constants and these pins together, so the judging rule has a commit time before the
open of Mon 7 Dec 2026 (the tests that fail first are the behaviour tests of the second commit).
"""
from __future__ import annotations

import datetime as dt

import tbot.research.gap_max_shadow as gm


def test_the_judging_constants_are_the_pre_registered_ones():
    """30 and 60 windows, 15 clean sessions, one-sided 0.025, counted from Mon 7 Dec 2026: R-G section 6.3."""
    assert gm.LOOKS == (30, 60)
    assert gm.MIN_CLEAN_SESSIONS == 15
    assert gm.ALPHA == 0.025
    assert dt.date(2026, 12, 7) == gm.FIRST_COUNTED_DAY
    assert gm.FIRST_COUNTED_DAY.weekday() == 0     # a Monday


def test_the_judged_family_is_exactly_two_members():
    """K = 2: GM_ALL ("everything": a peak on 1, 5 and 15) and GM_5. Every other rung is descriptive and never judged."""
    assert gm.FAMILY == ("GM_ALL", "GM_5")
    assert set(gm.DESCRIPTIVE) == {"GM_1", "GM_10", "GM_15", "GM_30", "GM_5P"}
    assert not set(gm.FAMILY) & set(gm.DESCRIPTIVE)
    assert [r.name for r in gm.RUNGS if r.judged] == list(gm.FAMILY)


def test_the_rungs_are_defined_as_the_report_says():
    """GM_ALL waits for the latest first peak of 1, 5 and 15; GM_5 is the first peak on 5; ``GM_5P`` fires only in profit; nothing else changes."""
    all_, five = gm.rung("GM_ALL"), gm.rung("GM_5")
    assert (all_.kind, all_.ks, all_.require_profit) == ("all", (1, 5, 15), False)
    assert (five.kind, five.ks, five.require_profit) == ("one", (5,), False)
    assert gm.rung("GM_5P").require_profit is True
    assert [gm.rung(n).ks for n in ("GM_1", "GM_10", "GM_15", "GM_30")] == [(1,), (10,), (15,), (30,)]
    assert gm.GATE_TIMEFRAMES == (1, 5, 15)
    assert gm.TIMEFRAMES == (1, 5, 10, 15, 30)


def test_the_reason_of_the_practice_rung_never_looks_like_a_real_exit():
    """A reason that started ``long_term_`` would be taken by the ledger views for a real sale of the strategy."""
    assert gm.REASON_PREFIX == "gm_gap_peak_"
    assert not gm.REASON_PREFIX.startswith("long_term")


def test_a_rung_that_is_not_in_the_family_is_an_error():
    try:
        gm.rung("GM_7")
    except KeyError:
        return
    raise AssertionError("an unknown rung name must raise KeyError, never answer")


def test_the_version_moves_with_any_constant():
    """The version hashes the rule: a changed constant must change it (so the count restarts). Here: the version is a stable literal for these constants."""
    assert gm.gm_version() == "gm83fef9f7"
    assert gm.RULE_TAG == "gm-rules-1"


def test_the_version_changes_when_a_judging_constant_changes(monkeypatch):
    """The mistake: a looser look slipped in with the same version, so a count of an older rule was pooled with a newer one."""
    before = gm.gm_version()
    monkeypatch.setattr(gm, "LOOKS", (20, 60))
    assert gm.gm_version() != before
    monkeypatch.undo()
    monkeypatch.setattr(gm, "ALPHA", 0.05)
    assert gm.gm_version() != before
    monkeypatch.undo()
    monkeypatch.setattr(gm, "MIN_CLEAN_SESSIONS", 10)
    assert gm.gm_version() != before
    monkeypatch.undo()
    monkeypatch.setattr(gm, "FIRST_COUNTED_DAY", dt.date(2026, 12, 8))
    assert gm.gm_version() != before
