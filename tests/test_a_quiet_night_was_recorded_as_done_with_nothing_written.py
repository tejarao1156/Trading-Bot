"""CONSOLE-RELIABILITY's own gap (15 Nov 2026), named after the mistake: before this,
``Shadow._run_daily_review`` had two early exits -- no credential, and zero usable free
model candidates -- that returned normally, without raising. Since ``_ask_daily_review``'s
wrapper only distinguishes "ok" from "failed" by whether an exception was raised, both
quiet nights were recorded as a full success even though nothing was ever asked of a
model and nothing was ever written to either board.

Confirmed live on this host: ``daily_review_nightly.json`` claimed success through
2026-11-13 while ``llm_daily_review_board.json`` had not recorded a single new day since
2026-11-09 -- the gate and the board content had silently diverged for four straight
trading days, and nothing about those four nights distinguished them from a genuinely
boring one.

The fix: both early exits now raise instead of returning, so the existing per-day retry
budget (``MAX_DAILY_REVIEW_ATTEMPTS``, mirrored from ``_ask_council``'s own fix) actually
gets a chance to run, and the gate records ``status="failed"`` with a real, named reason
instead of a silent, false ``"ok"``.
"""
from __future__ import annotations

import datetime as dt

import httpx
import respx
from _jev_support import build_rig

from tbot.llm import shadow as llm_shadow
from tbot.llm.pinned import ENDPOINTS, Route
from tbot.llm.shadow import (
    NoDailyReviewCredential,
    NoUsableDailyReviewPanel,
    PassReport,
)

AFTER_CLOSE = dt.datetime(2026, 10, 5, 16, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
MON = dt.date(2026, 10, 5)
CHAT_URL = ENDPOINTS[Route.CHAT]


class _EmptyRouter:
    def __init__(self, **_kw):
        pass

    def candidates(self, now):
        return []


def test_no_credential_tonight_raises_instead_of_returning_quietly(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    rig.shadow._council_egress = None   # simulate "no egress tonight"

    report = PassReport(at=AFTER_CLOSE)
    try:
        rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)
        raised = None
    except NoDailyReviewCredential as exc:
        raised = exc
    assert raised is not None, "a missing credential must raise, never return quietly"
    assert any("no egress" in e for e in report.errors), report.errors


def test_zero_usable_free_models_raises_instead_of_returning_quietly(tmp_path, monkeypatch):
    """DAILY-REVIEW-PAID-FALLBACK (17 Nov 2026): an empty free pool no longer raises the
    moment it is seen -- the paid fallback is tried first
    (``tests/test_no_usable_free_panel_left_the_daily_review_failing_every_day.py``). The
    quiet-night guarantee this file names still holds for the night nothing answers at all:
    free pool empty AND the paid panel down raises, never a quiet return. Every HTTP reply
    here is a ``respx`` mock; no real model is called."""
    rig = build_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _EmptyRouter)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)

    report = PassReport(at=AFTER_CLOSE)
    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(503, json={"error": "down"}))
        try:
            rig.shadow._run_daily_review(report, AFTER_CLOSE, MON)
            raised = None
        except NoUsableDailyReviewPanel as exc:
            raised = exc
    assert raised is not None, "an empty free pool with a silent paid panel must raise"
    assert any("no usable free model" in e for e in report.errors), report.errors
