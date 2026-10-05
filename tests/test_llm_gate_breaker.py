"""A dead or slow model host cannot consume the cycle's budget.

Build group L1 LLM-GATE, the breaker half (CLAUDE.md section 6: every network call
has a timeout and a per-host breaker). Three failures open a (host, route) key for
five minutes, then ten, twenty and thirty; open means no HTTP call and no booking.
A 429 never sleeps; it opens the breaker to the provider's own instant.
Every test is named after the mistake it prevents and was mutation-proven.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib
import sys
import threading
import time

import httpx
import pytest
import respx
from _llm_gate_support import (
    CHAT_URL,
    MIMO,
    build_rig,
    chat_reply_body,
    chat_request,
    et,
)

from tbot.llm import hours
from tbot.llm.breaker import BreakerEffect, HostBreaker, breaker_effect
from tbot.llm.catalog import LISTING_BREAKER, LISTING_KEY, ModelCatalog, fetch_free_models
from tbot.llm.client import OpenRouterClient, ReplyStatus
from tbot.llm.gate import Refusal
from tbot.llm.quota import ProviderQuota, QuotaLedger
from tbot.llm.router import FreeFirstRouter, ModelSpec
from tbot.llm.spend import read_day_totals

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
LISTING_URL = "https://openrouter.ai/api/v1/models"
KEY = ("openrouter.ai", "chat")
T0 = dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC)


def _seconds(delta: dt.timedelta | None) -> float | None:
    return None if delta is None else delta.total_seconds()


# ------------------------------------------------------------------ the policy
def test_a_dead_model_host_cost_every_cycle_its_whole_budget():
    b = HostBreaker()
    for _ in range(2):
        b.record_failure(KEY, now=T0)
        assert b.allow(KEY, T0), "two failures do not open it"
    b.record_failure(KEY, now=T0)
    assert not b.allow(KEY, T0) and b.until(KEY, T0) == T0 + dt.timedelta(seconds=300)
    assert b.allow(("openrouter.ai", "decision"), T0), "the other route is its own key"
    assert b.allow(("openrouter.ai", "listing"), T0)

    # Each open period doubles and is capped at thirty minutes. After a period the next
    # request is a probe; a failure re-opens for the next, longer one.
    at = T0
    for expected in (600, 1200, 1800, 1800):
        at = b.until(KEY, at)
        assert b.allow(KEY, at), "the probe is let through at the end of the period"
        b.record_failure(KEY, now=at)
        assert _seconds(b.until(KEY, at) - at) == expected
    b.record_failure(KEY, now=at + dt.timedelta(seconds=5))        # a late reply while open
    assert _seconds(b.until(KEY, at) - at) == 1800, "a failure while open does not escalate"

    b.record_success(KEY)
    assert b.allow(KEY, at) and b.until(KEY, at) is None and b.snapshot(at) == {}
    for _ in range(3):
        b.record_failure(KEY, now=at)
    assert _seconds(b.until(KEY, at) - at) == 300, "a success reset the ladder to its start"


def test_a_provider_reset_opens_the_breaker_at_once_and_is_capped():
    b = HostBreaker()
    b.record_failure(KEY, until=T0 + dt.timedelta(seconds=120), now=T0)
    assert not b.allow(KEY, T0) and b.until(KEY, T0) == T0 + dt.timedelta(seconds=120)
    assert b.allow(KEY, T0 + dt.timedelta(seconds=120))
    b2 = HostBreaker()
    b2.record_failure(KEY, until=T0 + dt.timedelta(hours=2), now=T0)
    assert b2.until(KEY, T0) == T0 + dt.timedelta(seconds=1800), "capped at 30 minutes"


def test_what_counts_as_a_failure_for_the_breaker():
    assert breaker_effect(200, None) is BreakerEffect.SUCCESS
    for status in (429, 500, 502, 503, 529):
        assert breaker_effect(status, None) is BreakerEffect.FAILURE, status
    for status in (400, 401, 402, 403, 404, 422):
        assert breaker_effect(status, None) is BreakerEffect.NEUTRAL, status
    for error in ("connect", "read_timeout", "write", "protocol", "other"):
        assert breaker_effect(None, error) is BreakerEffect.FAILURE
        assert breaker_effect(200, error) is BreakerEffect.FAILURE
    assert breaker_effect(None, None) is BreakerEffect.NEUTRAL


def test_the_host_breaker_corrupted_under_four_threads(monkeypatch):
    from tbot.llm import breaker as breaker_module

    class Yielding(breaker_module._State):
        """A state that lets another thread run between a read and the write that
        follows it, which is where an unlocked ``consecutive += 1`` loses updates."""

        def __setattr__(self, name, value):
            if name == "consecutive":
                time.sleep(0)
            object.__setattr__(self, name, value)

    monkeypatch.setattr(breaker_module, "_State", Yielding)
    b = HostBreaker()
    errors: list[BaseException] = []
    per_thread = 400
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)

    def hammer() -> None:
        try:
            for _ in range(per_thread):
                b.record_failure(KEY, now=T0)
                b.allow(KEY, T0)
                b.snapshot(T0)
        except BaseException as exc:          # pragma: no cover - the failure being tested
            errors.append(exc)

    threads = [threading.Thread(target=hammer) for _ in range(4)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        sys.setswitchinterval(old)
    assert not errors, errors
    snapshot = b.snapshot(T0)["openrouter.ai/chat"]
    assert snapshot["consecutive_failures"] == 4 * per_thread, "failures were lost"
    assert snapshot["level"] == 1 and not b.allow(KEY, T0)


# ------------------------------------------------------------------ end to end
@respx.mock
def test_three_connect_failures_open_the_breaker_and_the_fourth_sends_nothing(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    route = respx.post(CHAT_URL).mock(side_effect=httpx.ConnectError("no route"))
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        replies = [client.send(chat_request(call_key=f"c{i}")) for i in range(4)]
    finally:
        client.close()
    assert [r.status for r in replies[:3]] == [ReplyStatus.TRANSPORT] * 3
    assert (replies[3].status, replies[3].refusal) == (ReplyStatus.REFUSED, Refusal.BREAKER_OPEN)
    assert route.call_count == 3, "an open breaker makes no HTTP call"
    assert rig.rows("state='RESERVED'") == [], "and books nothing"
    assert read_day_totals(rig.path, rig.day).by_model[MIMO].calls == 0
    assert "open until" in rig.gate.admit(
        __import__("_llm_gate_support").egress_request(call_key="x")).detail
    assert rig.gate.status()["breaker"]["openrouter.ai/chat"]["open_until"] is not None
    # Five minutes later the host is probed again.
    rig.clock.set(et(10, 5, 1))
    route.mock(return_value=httpx.Response(200, json=chat_reply_body()))
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        assert client.send(chat_request(call_key="probe")).status is ReplyStatus.OK
    finally:
        client.close()
    assert rig.breaker.snapshot() == {}, "a success closed it"


@respx.mock
def test_the_listing_fetch_has_its_own_breaker():
    route = respx.get(LISTING_URL).mock(return_value=httpx.Response(503))
    for _ in range(5):
        assert fetch_free_models(api_key="k", timeout_s=2.0) is None
    assert route.call_count == 3, "the fourth and fifth attempts made no request"
    assert LISTING_BREAKER.until(LISTING_KEY) is not None


# ------------------------------------------------------------------ never sleep
@respx.mock
def test_a_retry_after_header_made_the_gate_sleep(tmp_path, monkeypatch):
    def forbidden(seconds):
        raise AssertionError(f"the model path slept for {seconds}s")

    rig = build_rig(tmp_path, monkeypatch)
    monkeypatch.setattr(time, "sleep", forbidden)
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        cases = [
            ({"Retry-After": "120"}, 120),
            ({"x-ratelimit-reset": str(int((rig.clock.now.timestamp() + 300) * 1000))}, 300),
            ({"x-ratelimit-reset": str(int(rig.clock.now.timestamp() + 90))}, 90),
            ({"Retry-After": "7200"}, 1800),                       # capped at thirty minutes
            ({"Retry-After": "Mon, 05 Oct 2026 14:03:00 GMT"}, 180),    # the HTTP-date form
        ]
        for i, (headers, expected) in enumerate(cases):
            rig.breaker.record_success(KEY)
            respx.post(CHAT_URL).mock(return_value=httpx.Response(
                429, json={"error": {"message": "rate limited"}}, headers=headers))
            reply = client.send(chat_request(call_key=f"r{i}"))
            assert reply.status is ReplyStatus.HTTP_ERROR and reply.http_status == 429
            until = rig.breaker.until(KEY)
            assert until is not None
            assert abs((until - rig.clock.now).total_seconds() - expected) < 2, headers
            assert rig.rows(f"call_key='r{i}'")[0]["state"] == "RELEASED"
    finally:
        client.close()

    offenders = []
    for name in ("egress", "client", "decision", "gate", "spend", "breaker", "budget",
                 "hours", "parse", "pinned", "prompt_shape"):
        for node in ast.walk(ast.parse((SRC / "llm" / f"{name}.py").read_text())):
            if isinstance(node, ast.Call):
                called = (node.func.attr if isinstance(node.func, ast.Attribute)
                          else getattr(node.func, "id", ""))
                if called == "sleep":
                    offenders.append(f"{name}.py:{node.lineno}")
    assert not offenders, offenders


# ----------------------------------------------------- the old router's status
class _Live(dict):
    """A dict that lets another thread write while it is being read: the mistake
    ``status()`` made, made deterministic."""

    started: threading.Event
    done: threading.Event

    def _walk(self, view):
        first = True
        for item in view(self):
            yield item
            if first:
                first = False
                self.started.set()
                self.done.wait(0.4)          # the writer gets its chance, or times out

    def keys(self):
        return self._walk(dict.keys)

    def items(self):
        return self._walk(dict.items)

    def __iter__(self):
        return self._walk(dict.keys)


@pytest.mark.parametrize("attribute", ["observed", "demoted"])
def test_status_during_a_rotation_raised(tmp_path, attribute):
    ledger = QuotaLedger(tmp_path / "q.sqlite3",
                         quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    router = FreeFirstRouter(ledger=ledger, models=[ModelSpec("m0:free", "openrouter")])
    live = _Live()
    live.started, live.done = threading.Event(), threading.Event()
    now = dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC)
    router.health("m0:free")
    router.demote("m0:free", now)
    live.update(getattr(router, attribute))
    setattr(router, attribute, live)
    written: list[str] = []

    def rotate() -> None:
        live.started.wait(2.0)
        if attribute == "observed":
            router.health("m-new")
        else:
            router.demote("m-new", now)
        written.append("m-new")
        live.done.set()

    writer = threading.Thread(target=rotate)
    writer.start()
    try:
        status = router.status(now)           # must not raise "changed size during iteration"
    finally:
        writer.join()
    assert written == ["m-new"]
    assert "m0:free" in status["demoted"] or "m0:free" in status["measured"]
    ledger.close()


# ------------------------------------------------------------------ the listing GET
@respx.mock
def test_the_boot_sent_the_key_to_a_listing_it_did_not_need():
    secret = "sk-or-v1-0123456789abcdef-the-bots-own-key"
    route = respx.get(LISTING_URL).mock(return_value=httpx.Response(200, json={"data": [{
        "id": "vendor/free-one:free", "pricing": {"prompt": "0", "completion": "0"},
        "architecture": {"output_modalities": ["text"]}}]}))
    assert fetch_free_models(api_key=secret, timeout_s=2.0) is not None
    catalog = ModelCatalog(api_key=secret, seed=[ModelSpec("vendor/old:free", "openrouter")])
    assert catalog.refresh(T0, force=True) is True
    assert route.call_count == 2
    for call in route.calls:
        sent = {k.lower(): v for k, v in call.request.headers.items()}
        assert "authorization" not in sent
        assert secret not in str(call.request.url) and secret not in str(sent)
    assert secret not in repr(catalog), "the catalogue's key is out of its repr"


@respx.mock
def test_the_boot_catalogue_fetch_was_deferred_into_the_first_trading_cycle(monkeypatch):
    """The legacy listing is deliberately NOT hour-gated: it carries no prompt and
    reads a public page. Gating it would leave the roster stale out of hours."""
    free = {"data": [{"id": "vendor/free-one:free", "pricing": {"prompt": "0", "completion": "0"},
                      "architecture": {"output_modalities": ["text"]}}]}
    route = respx.get(LISTING_URL).mock(return_value=httpx.Response(200, json=free))
    for when in (et(3, 0), et(10, 0), et(17, 0), et(10, 0, day=dt.date(2026, 10, 10))):
        monkeypatch.setattr(hours, "wall_now", lambda w=when: w)
        before = route.call_count
        catalog = ModelCatalog(api_key="k", seed=[ModelSpec("vendor/old:free", "openrouter")])
        assert catalog.refresh(when.astimezone(dt.UTC)) is True
        assert route.call_count == before + 1, f"no fetch at {when}"
    assert LISTING_URL.endswith("/models")


def test_the_breaker_admitted_concurrent_requests_instead_of_a_single_probe():
    b = HostBreaker()
    for _ in range(3):
        b.record_failure(KEY, now=T0)
    assert not b.allow(KEY, T0)
    open_until = b.until(KEY, T0)
    assert open_until == T0 + dt.timedelta(seconds=300)

    # First caller at/after open_until is the half-open probe and is admitted.
    assert b.allow(KEY, open_until) is True

    # A concurrent second caller while the probe is in flight MUST be refused.
    assert b.allow(KEY, open_until) is False
    assert b.allow(KEY, open_until + dt.timedelta(seconds=1)) is False

    # Failure of the probe re-opens the breaker for the next escalation period (600s).
    b.record_failure(KEY, now=open_until)
    assert not b.allow(KEY, open_until)
    assert b.until(KEY, open_until) == open_until + dt.timedelta(seconds=600)

    # After the 600s period, the next probe is admitted and concurrent callers are blocked.
    next_at = open_until + dt.timedelta(seconds=600)
    assert b.allow(KEY, next_at) is True
    assert b.allow(KEY, next_at) is False

    # Success of the probe resets the breaker completely.
    b.record_success(KEY)
    assert b.allow(KEY, next_at) is True
    assert b.allow(KEY, next_at) is True


def test_the_gate_admitted_concurrent_requests_instead_of_a_single_probe(tmp_path, monkeypatch):
    from _llm_gate_support import egress_request
    rig = build_rig(tmp_path, monkeypatch)
    for _ in range(3):
        rig.breaker.record_failure(("openrouter.ai", "chat"), now=et(10, 0))

    rig.clock.set(et(10, 5, 1))
    req1 = egress_request(call_key="probe-1")
    req2 = egress_request(call_key="probe-2")
    admit1 = rig.gate.admit(req1)
    assert admit1.ok is True, "first caller is the probe"

    admit2 = rig.gate.admit(req2)
    assert admit2.ok is False and admit2.refusal is Refusal.BREAKER_OPEN, (
        "concurrent caller must be refused while half-open probe is in flight"
    )

    # Recheck for the admitted probe ticket still passes before socket
    assert rig.gate.recheck(admit1.ticket).ok is True

    # Settling probe failure re-opens the breaker
    from tbot.llm.gate import Disposition, SettleInfo
    rig.gate.settle(admit1.ticket, SettleInfo(Disposition.SETTLED, transport_error="connect"))
    admit3 = rig.gate.admit(egress_request(call_key="probe-3"))
    assert admit3.ok is False and admit3.refusal is Refusal.BREAKER_OPEN


