"""Regressions for the model rotation (audit group W3-24, router side).

Each test is named after the mistake it catches. All offline: no provider is
ever called. The client-side half lives in
``test_the_llm_client_raised_on_bodies_it_did_not_expect.py``.
"""
import datetime as dt
import re
from pathlib import Path

import pytest

from tbot.llm.quota import ProviderQuota, QuotaLedger
from tbot.llm.router import (
    NO_VERDICT,
    NOT_SENT,
    FreeFirstRouter,
    ModelSpec,
    RouterError,
    classify_error,
    observed_reset,
)

T0 = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)
MIDNIGHT = dt.datetime(2026, 9, 5, 0, 0, tzinfo=dt.UTC)

QUOTAS = {
    "openrouter": ProviderQuota("openrouter", requests_per_minute=20, requests_per_day=5),
    "other": ProviderQuota("other", requests_per_minute=10, requests_per_day=10),
}

FOUR = [ModelSpec(f"m{i}:free", "openrouter") for i in range(4)]


@pytest.fixture()
def ledger(tmp_path):
    led = QuotaLedger(tmp_path / "q.sqlite3", quotas=QUOTAS)
    yield led
    led.close()


def recording(reply):
    """A call double that remembers which models it was sent to."""
    sent: list[str] = []

    def call(model, prompt):
        sent.append(model.model_id)
        return reply(model, len(sent))
    call.sent = sent
    return call


# ------------------------------------------------ 60: one stale snapshot
@pytest.mark.parametrize("status, message", [
    (429, "Rate limit exceeded: free-models-per-day"),
    (429, "Rate limit exceeded: free-models-per-min"),
    (402, "Payment Required"),
])
def test_an_account_wide_stop_mid_rotation_kept_calling_the_same_account(
        ledger, status, message):
    """OpenRouter said the account was out and the rotation sent three more.

    ``candidates(now)`` was computed once before the loop, so a provider marked
    exhausted by the first answer stayed in the list for the rest of it.
    Measured by the audit probe: four sends and four bookings after a daily 429.
    """
    call = recording(lambda m, n: (status, message, 0, 0))
    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=call)
    assert call.sent == ["m0:free"], call.sent
    assert ledger.usage("openrouter", T0)[0] == 1


def test_a_rotation_overran_the_daily_cap_from_a_stale_snapshot(ledger):
    """With the ledger one short of its cap, four transient failures booked
    four requests: 8 of 5 here, 53 of 50 in the audit probe."""
    for _ in range(4):
        ledger.record("openrouter", T0)
    call = recording(lambda m, n: (502, "bad gateway", 0, 0))
    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=call)
    assert ledger.usage("openrouter", T0)[0] == 5, "the local cap is a cap"
    assert len(call.sent) == 1


def test_an_exhausted_provider_still_leaves_the_other_provider_in_the_rotation(ledger):
    """Requirement zero: the re-check skips one provider, it does not end the
    rotation while another provider has budget."""
    models = [ModelSpec("a", "openrouter"), ModelSpec("b", "other")]

    def reply(model, n):
        if model.provider == "openrouter":
            return (429, "free-models-per-day", 0, 0)
        return (200, '{"direction":"up"}', 10, 5)

    call = recording(reply)
    r = FreeFirstRouter(ledger=ledger, models=models)
    result = r.complete("hi", now=T0, call=call)
    assert result.model.model_id == "b"
    assert call.sent == ["a", "b"]


# ---------------------------------------------- 61: sticky first place
def test_a_model_that_answered_once_then_always_failed_stayed_first(ledger):
    """One success at 2s, then ten timeouts, and it still led every rotation.

    The sort tested only ``successes``, and a failure never touched latency,
    so the first answer bought first place until restart.
    """
    r = FreeFirstRouter(ledger=ledger, models=[ModelSpec("m0", "openrouter"),
                                               ModelSpec("m1", "openrouter")])
    r.health("m0").record(True, 2.0)
    for _ in range(10):
        r.health("m0").record(False, 10.0)
    r.health("m1").record(True, 3.0)
    assert [m.model_id for m in r.candidates(T0)] == ["m1", "m0"]


def test_a_proven_model_leaves_the_front_on_its_first_failure(ledger):
    """catalog.py promises exactly this, and the router now keeps the promise."""
    r = FreeFirstRouter(ledger=ledger, models=[ModelSpec("fast", "openrouter"),
                                               ModelSpec("slow", "openrouter")])
    r.health("fast").record(True, 1.0)
    r.health("slow").record(True, 6.0)
    r.health("fast").record(False, 10.0)
    assert [m.model_id for m in r.candidates(T0)] == ["slow", "fast"]


def test_one_blip_does_not_put_a_proven_model_behind_an_untried_one(ledger):
    """Requirement zero: a single transient failure must not hand the rotation
    to models that have never answered."""
    r = FreeFirstRouter(ledger=ledger, models=[ModelSpec("untried", "openrouter"),
                                               ModelSpec("proven", "openrouter")])
    r.health("proven").record(True, 2.0)
    r.health("proven").record(False, 10.0)
    assert [m.model_id for m in r.candidates(T0)] == ["proven", "untried"]


def test_a_success_clears_the_failure_streak(ledger):
    r = FreeFirstRouter(ledger=ledger, models=[ModelSpec("m0", "openrouter"),
                                               ModelSpec("m1", "openrouter")])
    r.health("m0").record(True, 1.0)
    r.health("m0").record(False, 10.0)
    r.health("m0").record(False, 10.0)
    r.health("m0").record(True, 1.0)
    r.health("m1").record(True, 3.0)
    assert r.health("m0").consecutive_failures == 0
    assert [m.model_id for m in r.candidates(T0)] == ["m0", "m1"]


# ------------------------------------------- 62: a call that raised
def test_a_call_that_raised_left_the_request_unbooked_and_the_model_first(ledger):
    """The client's malformed-body crash escaped ``complete`` before
    ``ledger.record`` and ``health.record``: nothing booked, nothing demoted, no
    other model tried, and the same model led the next rotation."""
    def reply(model, n):
        if model.model_id == "m0:free":
            raise AttributeError("'str' object has no attribute 'get'")
        return (200, '{"direction":"up"}', 10, 5)

    call = recording(reply)
    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    result = r.complete("hi", now=T0, call=call)
    assert result.model.model_id == "m1:free"
    assert ledger.usage("openrouter", T0)[0] == 2, "the raised attempt is booked"
    assert r.health("m0:free").failures == 1


def test_a_list_content_crashed_the_router_on_strip(ledger):
    """``content.strip()`` on a list of parts raised AttributeError."""
    def reply(model, n):
        if n == 1:
            return (200, [{"type": "text", "text": "x"}], 10, 5)
        return (200, '{"direction":"up"}', 10, 5)

    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    result = r.complete("hi", now=T0, call=recording(reply))
    assert result.model.model_id == "m1:free"
    assert "m0:free" in r.demoted


# -------------------------------------- 66: booked but never sent
def test_a_request_that_never_left_the_machine_was_booked_against_the_quota(ledger):
    """Measured by the audit probe: 4 requests reached the transport and 12
    were booked, because a request cancelled in the pool's queue came back as
    status 0 like a real timeout."""
    call = recording(lambda m, n: (NOT_SENT, "not sent: llm pool saturated", 0, 0))
    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    with pytest.raises(RouterError, match="not sent"):
        r.complete("hi", now=T0, call=call)
    assert ledger.usage("openrouter", T0)[0] == 0
    assert r.observed == {}, "no model is blamed for a request it never saw"
    assert len(call.sent) == 1, "a saturated pool refuses the next one too"


# ------------------------------------------ 67: prose booked as proven
def test_a_fast_refusal_was_booked_as_the_best_model(ledger):
    """A 200 "I'm sorry, I can't help." served three rotations in a row and was
    recorded as proven and fastest, so it led every one of them."""
    def reply(model, n):
        if model.model_id == "m0:free":
            return (NO_VERDICT, "I'm sorry, I can't help.", 10, 5)
        return (200, '{"direction":"up"}', 10, 5)

    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    result = r.complete("hi", now=T0, call=recording(reply))
    assert result.model.model_id == "m1:free"
    assert r.health("m0:free").successes == 0
    assert "m0:free" in r.demoted
    assert ledger.usage("openrouter", T0)[0] == 2, "the refusal was sent and is booked"


def test_when_no_model_gives_a_verdict_the_prose_still_comes_back_for_review(ledger):
    """Requirement zero: before the fix prose ended as REVIEW, which neither
    trades nor vetoes. It must still end there, not as an unavailable stage
    that lets a triage contradiction stand as a veto."""
    call = recording(lambda m, n: (NO_VERDICT, f"prose {n}", 10, 5))
    r = FreeFirstRouter(ledger=ledger, models=list(FOUR[:2]))
    result = r.complete("hi", now=T0, call=call)
    assert result.content == "prose 1"
    assert result.degraded is True
    assert call.sent == ["m0:free", "m1:free"]


# ---------------------------------------------- 69: a dead key
def test_a_rejected_api_key_was_read_as_a_transient_blip(ledger):
    """A 401 "User not found." classified as transient, so every rotation
    booked four failures until the daily cap and then looked like a busy day."""
    assert classify_error(401, '{"error":{"message":"User not found.","code":401}}') \
        == "auth"
    call = recording(lambda m, n: (401, "User not found.", 0, 0))
    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    with pytest.raises(RouterError, match="auth"):
        r.complete("hi", now=T0, call=call)
    assert call.sent == ["m0:free"]
    assert not ledger.available("openrouter", T0)[0]
    assert ledger.available("openrouter", T0 + dt.timedelta(minutes=61))[0], \
        "retried hourly, so a restored key is picked up without a restart"
    assert r.status(T0)["key_rejected_at"] == T0.isoformat()


# ------------------------------------------ 70: the unread spend key
def test_the_dashboard_read_spend_usd_and_the_router_published_spend_today(ledger):
    """Every key ``renderRouter`` reads off ``d.router`` must be one the router
    publishes. ``r.spend_usd`` met ``spend_today`` and rendered a dash forever."""
    page = (Path(__file__).resolve().parents[1]
            / "src/tbot/web/static/index.html").read_text()
    body = page[page.index("function renderRouter"):]
    body = body[: body.index("\n}\n")]
    read = set(re.findall(r"\br\.([A-Za-z_]+)", body))
    assert read, "renderRouter reads nothing off the router: the test is stale"
    published = set(FreeFirstRouter(ledger=ledger).status(T0))
    assert read <= published, f"read but never written: {sorted(read - published)}"


# ------------------------------------ 72: the reset header nobody read
def test_an_observed_rate_limit_reset_was_never_read(ledger):
    """The quota module promises an observed reset beats the midnight guess,
    and no caller ever passed one. OpenRouter's docs name X-RateLimit-Reset
    but not its unit, so both seconds and milliseconds are accepted."""
    reset = T0 + dt.timedelta(hours=3)
    ms = int(reset.timestamp() * 1000)
    call = recording(lambda m, n: (
        429, f"Rate limit exceeded: free-models-per-day X-RateLimit-Reset: {ms}", 0, 0))
    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=call)
    assert ledger.reset_at("openrouter", T0) == reset


@pytest.mark.parametrize("raw, expected", [
    (str(int((T0 + dt.timedelta(hours=2)).timestamp())), T0 + dt.timedelta(hours=2)),
    (str(int((T0 + dt.timedelta(hours=2)).timestamp() * 1000)),
     T0 + dt.timedelta(hours=2)),
    (str(int((T0 - dt.timedelta(hours=1)).timestamp())), None),      # already past
    (str(int((T0 + dt.timedelta(days=5)).timestamp())), None),       # implausible
    ("soon", None),
])
def test_a_reset_is_trusted_only_when_it_is_plausible(raw, expected):
    """Requirement zero: a garbled header falls back to the midnight default
    rather than unblocking the account now or blocking it for a week."""
    assert observed_reset(f"x-ratelimit-reset: {raw}", T0) == expected


def test_without_a_header_a_daily_429_still_waits_for_midnight(ledger):
    call = recording(lambda m, n: (429, "free-models-per-day", 0, 0))
    r = FreeFirstRouter(ledger=ledger, models=list(FOUR))
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=call)
    assert ledger.reset_at("openrouter", T0) == MIDNIGHT
