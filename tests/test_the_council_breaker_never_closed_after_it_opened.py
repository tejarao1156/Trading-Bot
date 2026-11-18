"""The council circuit breaker never closed again once it opened (found 17 Nov 2026 by the
DAILY-REVIEW-PAID-FALLBACK fix round, named after the mistake).

Three consecutive failures (5xx or 429) open ``COUNCIL_KEY`` for 300 s. After the cooldown,
``HostBreaker.allow`` lets exactly one request through as the half-open probe and refuses
every other caller until that probe's outcome is recorded; it recognises the probe by the
``probe_id`` the caller passes. The pinned path passes ``req.call_key`` at admission and
``ticket.call_key`` at the recheck, so admit and recheck agree. ``LiveGate.admit_council_call``
and ``LiveGate._recheck_council`` passed NO probe id:

* admit let the probe through and marked the key "probing";
* the recheck, which the egress runs on the same ticket right before the socket, asked again
  with no probe id and was refused (BREAKER_OPEN), so the request was never sent;
* nothing recorded a success or a failure, so the key stayed "probing" for good and every
  later council-class call was refused, hours later, until the sidecar restarted.

The parameter council, the per-trade advisory and the daily review all send through this
one key (``admit_council_call`` via ``Egress.execute``), so one failed minute at 04:00 shut
all three for the rest of the process's life.

The fix gives every council ticket one named probe id. It must be shared, not per ticket:
each ``_ask_*`` pass first takes its own pass-level ``admit_council_call()`` ticket (released
with no outcome) and then every call admits and rechecks again, so a per-ticket id would let
the pass-level ticket hold the probe.

No network: every HTTP reply is a ``respx`` mock.
"""
from __future__ import annotations

import datetime as dt
import json

import httpx
import pytest
import respx
from _jev_support import MON, drive_log
from _jev_support import build_rig as shadow_rig
from _llm_gate_support import build_rig as gate_rig

from tbot.llm import shadow as llm_shadow
from tbot.llm.council_client import build_egress, post_council
from tbot.llm.council_paid_models import PAID_COUNCIL_MODELS
from tbot.llm.daily_review_board import STATE_FILENAME, read_review_outcome
from tbot.llm.daily_review_client import post_review
from tbot.llm.gate import COUNCIL_KEY, Disposition, ReleaseWhy, SettleInfo
from tbot.llm.pinned import ENDPOINTS, Route
from tbot.llm.router import ModelSpec
from tbot.llm.shadow import PassReport

CHAT_URL = ENDPOINTS[Route.CHAT]
MODEL = ModelSpec("free/alpha:free", "openrouter", supports_json=True)
COOLDOWN_S = 300          # HostBreaker: three failures open a key for 300 s, then 600, 1200
AFTER_CLOSE = dt.datetime(2026, 10, 5, 16, 30, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


def _secs(rig, seconds: float) -> None:
    rig.clock.set(rig.clock.now + dt.timedelta(seconds=seconds))


def _open_the_breaker(rig) -> None:
    """Three failures in a row, the way three 503s settle."""
    for _ in range(3):
        rig.breaker.record_failure(COUNCIL_KEY)
    assert rig.breaker.until(COUNCIL_KEY) is not None, "the key did not open"


def _ok() -> SettleInfo:
    return SettleInfo(Disposition.SETTLED, http_status=200, outcome="OK")


def _503() -> SettleInfo:
    return SettleInfo(Disposition.UNKNOWN, http_status=503, outcome="HTTP_503")


# --------------------------------------------------------------------- the gate itself
def test_the_council_breaker_never_closed_after_it_opened(tmp_path, monkeypatch):
    rig = gate_rig(tmp_path, monkeypatch, plan=False)
    _open_the_breaker(rig)
    assert not rig.gate.admit_council_call().ok, "open, inside the cooldown"

    _secs(rig, COOLDOWN_S + 1)
    admission = rig.gate.admit_council_call()
    assert admission.ok, "the half-open probe must be admitted after the cooldown"
    recheck = rig.gate.recheck(admission.ticket)
    assert recheck.ok, (
        "admit let the probe through but the recheck refused it, so it was never sent",
        recheck.refusal, recheck.detail)

    rig.gate.settle(admission.ticket, _ok())
    assert rig.breaker.until(COUNCIL_KEY) is None, "a successful probe must close the breaker"
    for _ in range(3):                       # closed: later calls need no probe
        nxt = rig.gate.admit_council_call()
        assert nxt.ok and rig.gate.recheck(nxt.ticket).ok


def test_a_failed_council_probe_reopens_the_breaker_with_the_normal_backoff(
        tmp_path, monkeypatch):
    rig = gate_rig(tmp_path, monkeypatch, plan=False)
    _open_the_breaker(rig)

    _secs(rig, COOLDOWN_S + 1)
    admission = rig.gate.admit_council_call()
    assert admission.ok and rig.gate.recheck(admission.ticket).ok
    rig.gate.settle(admission.ticket, _503())

    failed_at = rig.clock.now
    assert rig.breaker.until(COUNCIL_KEY) == failed_at + dt.timedelta(seconds=2 * COOLDOWN_S), (
        "the second opening lasts 600 s (base 300 s doubled), exactly as on the pinned path")
    assert not rig.gate.admit_council_call().ok
    rig.clock.set(failed_at + dt.timedelta(seconds=2 * COOLDOWN_S - 1))
    assert not rig.gate.admit_council_call().ok, "still inside the 600 s"
    rig.clock.set(failed_at + dt.timedelta(seconds=2 * COOLDOWN_S + 1))
    probe = rig.gate.admit_council_call()
    assert probe.ok and rig.gate.recheck(probe.ticket).ok, "the next probe, after the backoff"


def test_a_council_probe_that_never_reported_still_wedged_the_key_hours_later(
        tmp_path, monkeypatch):
    """Today's defect, stated by its symptom: admit True, recheck False, then still refused
    hours later. A probe whose request never reports an outcome must not wedge the key."""
    rig = gate_rig(tmp_path, monkeypatch, plan=False)
    _open_the_breaker(rig)

    _secs(rig, COOLDOWN_S + 1)
    admission = rig.gate.admit_council_call()
    assert admission.ok
    recheck = rig.gate.recheck(admission.ticket)
    if not recheck.ok:                       # what the egress does with a refused recheck
        rig.gate.release(admission.ticket, ReleaseWhy.RECHECK_REFUSED)
    # no success, no failure is ever recorded for this probe

    _secs(rig, 5 * 3600)
    later = rig.gate.admit_council_call()
    assert later.ok, "five hours on, the council key was still refused"
    assert rig.gate.recheck(later.ticket).ok


# -------------------------------------------- the three consumers, through the real egress
def _healthy(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={
        "model": json.loads(request.content)["model"],
        "choices": [{"message": {"role": "assistant", "content": "a usable reply"},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 20, "completion_tokens": 5}})


def _status_of(consumer: str, egress, call_key: str) -> int:
    if consumer == "daily_review":
        return post_review(egress, MODEL, "a short redacted prompt", call_key=call_key,
                           max_out_tokens=50).status
    status, _content = post_council(egress, MODEL, "a short redacted prompt",
                                    call_key=call_key, max_out_tokens=50)
    return status


@pytest.mark.parametrize("consumer", ["council", "advisory", "daily_review"])
def test_each_council_class_consumer_recovered_after_the_breaker_opened(
        tmp_path, monkeypatch, consumer):
    """``council`` and ``advisory`` are both ``post_council`` (the advisory on its own
    egress, as ``Shadow._trade_panel_egress`` is); ``daily_review`` is ``post_review``. All
    share one gate and one breaker key. The pass-level admission every ``_ask_*`` takes
    first is reproduced here, because a probe held by that ticket was the second way this
    could still deadlock."""
    rig = gate_rig(tmp_path, monkeypatch, plan=False)
    egress = build_egress(rig.gate, "shadow-key", timeout_s=5.0)
    try:
        with respx.mock(assert_all_called=False) as mock:
            mock.post(CHAT_URL).mock(return_value=httpx.Response(503, json={"error": "x"}))
            assert [_status_of(consumer, egress, f"{consumer}-open-{i}")
                    for i in range(3)] == [503, 503, 503]
        assert rig.breaker.until(COUNCIL_KEY) is not None, "three 503s did not open the key"

        with respx.mock(assert_all_called=False) as mock:
            route = mock.post(CHAT_URL).mock(side_effect=_healthy)
            assert _status_of(consumer, egress, f"{consumer}-during") != 200
            assert route.call_count == 0, "a call was sent while the breaker was open"

            _secs(rig, COOLDOWN_S + 1)
            pass_admission = rig.gate.admit_council_call()      # the pass-level ticket
            assert pass_admission.ok
            try:
                assert _status_of(consumer, egress, f"{consumer}-probe") == 200, (
                    "the half-open probe was never sent")
            finally:
                rig.gate.settle(pass_admission.ticket, SettleInfo(Disposition.RELEASED))
            assert rig.breaker.until(COUNCIL_KEY) is None, "the probe's 200 did not close it"
            assert _status_of(consumer, egress, f"{consumer}-after") == 200
            assert route.call_count == 2
    finally:
        egress.close()


# ------------------------------------------------------ the daily review, end to end
def test_a_5xx_outage_failed_the_daily_review_until_the_sidecar_restarted(
        tmp_path, monkeypatch):
    """Pass 1: the provider answers 503, the breaker opens, the day fails (attempt 1 of 3).
    Six minutes later the provider is healthy. The retry pass must reach it and answer;
    before the fix it was refused by the breaker for good."""
    rig = shadow_rig(tmp_path, monkeypatch, now=AFTER_CLOSE)
    drive_log(rig.data_dir, MON, fires=1)

    class _EmptyRouter:
        def __init__(self, **_kw):
            pass

        def candidates(self, now):
            return []

    monkeypatch.setattr(llm_shadow, "FreeFirstRouter", _EmptyRouter)
    monkeypatch.setattr(rig.shadow.catalog, "refresh", lambda now: None)
    paid_ids = {m.model_id for m in PAID_COUNCIL_MODELS}

    with respx.mock(assert_all_called=False) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(503, json={"error": "x"}))
        rig.shadow._ask_daily_review(PassReport(at=AFTER_CLOSE), AFTER_CLOSE)
    state = read_review_outcome(rig.data_dir / STATE_FILENAME)
    assert state is not None and state.status == "failed" and state.attempts == 1
    assert rig.shadow.client.gate.breaker.until(COUNCIL_KEY, AFTER_CLOSE) is not None

    later = AFTER_CLOSE + dt.timedelta(minutes=6)
    rig.clock.set(later)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(side_effect=_healthy)
        rig.shadow._ask_daily_review(PassReport(at=later), later)

    assert route.call_count > 0, "the retry pass never reached the provider"
    assert {json.loads(c.request.content)["model"] for c in route.calls} <= paid_ids
    state = read_review_outcome(rig.data_dir / STATE_FILENAME)
    assert state is not None and state.status == "ok" and state.attempts == 2, state
