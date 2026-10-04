"""Quota ledger and model routing. All offline: no provider is ever called."""
import datetime as dt
import time

import pytest

from tbot.llm.quota import ProviderQuota, QuotaLedger
from tbot.llm.router import (
    DEFAULT_MODELS,
    FreeFirstRouter,
    ModelSpec,
    RouterError,
    classify_error,
)

T0 = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)

QUOTAS = {
    "openrouter": ProviderQuota("openrouter", requests_per_minute=3, requests_per_day=5),
    "other": ProviderQuota("other", requests_per_minute=10, requests_per_day=10),
}


@pytest.fixture()
def ledger(tmp_path):
    led = QuotaLedger(tmp_path / "q.sqlite3", quotas=QUOTAS)
    yield led
    led.close()


def ok_call(model, prompt):
    return (200, '{"ok":true}', 100, 20)


def failing(status, message):
    def call(model, prompt):
        return (status, message, 10, 0)
    return call


# ------------------------------------------------------------------ ledger
def test_a_fresh_provider_has_budget(ledger):
    assert ledger.available("openrouter", T0)[0]


def test_the_daily_cap_is_enforced(ledger):
    for _ in range(5):
        ledger.record("openrouter", T0)
    ok, why = ledger.available("openrouter", T0)
    assert not ok and "daily cap" in why


def test_the_per_minute_cap_is_enforced(ledger):
    for i in range(3):
        ledger.record("openrouter", T0 + dt.timedelta(seconds=i))
    ok, why = ledger.available("openrouter", T0 + dt.timedelta(seconds=4))
    assert not ok and "per-minute" in why


def test_the_per_minute_window_rolls_forward(ledger):
    for i in range(3):
        ledger.record("openrouter", T0 + dt.timedelta(seconds=i))
    assert ledger.available("openrouter", T0 + dt.timedelta(seconds=90))[0]


def test_the_ledger_survives_a_restart(tmp_path):
    """A restart mid-session must not reset a rolling daily window."""
    path = tmp_path / "q.sqlite3"
    first = QuotaLedger(path, quotas=QUOTAS)
    for _ in range(5):
        first.record("openrouter", T0)
    first.close()

    second = QuotaLedger(path, quotas=QUOTAS)
    assert not second.available("openrouter", T0)[0]
    second.close()


def test_failures_are_counted_too(ledger):
    """A rejected request still consumes budget on some providers."""
    for _ in range(5):
        ledger.record("openrouter", T0, tokens=0)
    assert ledger.usage("openrouter", T0)[0] == 5


def test_an_observed_reset_is_honoured_over_an_assumption(ledger):
    """The window may be rolling rather than midnight."""
    later = T0 + dt.timedelta(minutes=30)
    ledger.mark_exhausted("openrouter", T0, until=later)
    assert not ledger.available("openrouter", T0)[0]
    assert ledger.available("openrouter", later + dt.timedelta(seconds=1))[0]


def test_providers_are_tracked_independently(ledger):
    for _ in range(5):
        ledger.record("openrouter", T0)
    assert not ledger.available("openrouter", T0)[0]
    assert ledger.available("other", T0)[0]


def test_an_unknown_provider_is_refused(ledger):
    assert not ledger.available("nonexistent", T0)[0]


# ------------------------------------------------------------------ routing
def test_free_models_are_tried_before_paid(ledger):
    r = FreeFirstRouter(ledger=ledger)
    assert r.candidates(T0)[0].free


def test_a_successful_call_costs_nothing_on_a_free_model(ledger):
    r = FreeFirstRouter(ledger=ledger)
    result = r.complete("hi", now=T0, call=ok_call)
    assert result.model.free
    assert result.cost_usd == 0.0


def test_a_daily_limit_stops_the_whole_provider(ledger):
    """Rotating between free models buys nothing: the cap is account-wide."""
    r = FreeFirstRouter(ledger=ledger)
    with pytest.raises(RouterError):
        r.complete("hi", now=T0,
                   call=failing(429, "Rate limit exceeded: free-models-per-day"))
    assert not ledger.available("openrouter", T0)[0]


def test_a_per_minute_limit_only_pauses_briefly(ledger):
    r = FreeFirstRouter(ledger=ledger)
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=failing(429, "free-models-per-min"))
    assert not ledger.available("openrouter", T0)[0]
    assert ledger.available("openrouter", T0 + dt.timedelta(minutes=2))[0]


def test_a_missing_model_is_demoted_not_the_provider(ledger):
    """Free models have one endpoint each, so failover is across models."""
    calls = []

    def call(model, prompt):
        calls.append(model.model_id)
        if len(calls) == 1:
            return (404, "No endpoints found for this model", 0, 0)
        return (200, "ok", 10, 5)

    r = FreeFirstRouter(ledger=ledger)
    result = r.complete("hi", now=T0, call=call)
    assert len(calls) == 2
    assert calls[0] in r.demoted
    assert result.content == "ok"


def test_a_payment_error_stops_paid_calls_and_alerts(ledger):
    """Balance went negative: every call fails, free ones included."""
    r = FreeFirstRouter(ledger=ledger, allow_paid=True)
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=failing(402, "Payment Required"))
    assert r.allow_paid is False


def test_the_spend_ceiling_blocks_paid_models(ledger):
    """A free-tier outage must not quietly run up a bill."""
    ledger.record("openrouter", T0, spend_usd=10.0)
    for _ in range(5):
        ledger.record("openrouter", T0)
    r = FreeFirstRouter(ledger=ledger, spend_ceiling_usd=5.0)
    assert r.candidates(T0) == []


def test_paid_can_be_disabled_entirely(ledger):
    r = FreeFirstRouter(ledger=ledger, allow_paid=False)
    assert all(m.free for m in r.candidates(T0))


def test_json_capability_neither_filters_nor_ranks(ledger):
    """Measured 2026-09-08, twice, and it cost a whole rotation the second time.

    Only 2 of the 16 free models OpenRouter listed advertise ``response_format``
    and neither answered; three that do not advertise it returned clean JSON
    because the prompt asks for it. Filtering on the flag left nothing to call.
    *Ranking* on it was worse: it put the two that fail at the head of the
    rotation, ahead of four with measured sub-seven-second answers, and the
    stage degraded on every attempt. The flag is not evidence about whether a
    model responds, so it decides nothing here.
    """
    r = FreeFirstRouter(
        ledger=ledger,
        models=[ModelSpec("plain", "openrouter", supports_json=False),
                ModelSpec("structured", "openrouter", supports_json=True)],
    )
    assert [m.model_id for m in r.candidates(T0)] == ["plain", "structured"]


def test_exhaustion_raises_so_the_caller_can_degrade(ledger):
    """The trading loop must never wait on a model."""
    for _ in range(5):
        ledger.record("openrouter", T0)
    r = FreeFirstRouter(ledger=ledger, allow_paid=False)
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=ok_call)


def test_status_reports_what_is_usable(ledger):
    r = FreeFirstRouter(ledger=ledger)
    s = r.status(T0)
    assert s["free_available"]
    assert s["spend_ceiling"] == 5.0


# ------------------------------------------------------------ classification
@pytest.mark.parametrize(
    "status,message,expected",
    [
        (429, "Rate limit exceeded: free-models-per-day", "daily"),
        (429, "free-models-per-min", "minute"),
        (429, "too many requests", "minute"),
        # Both bodies are real, captured from OpenRouter on 2026-09-08.
        (429, "google/gemma-4-31b-it:free is temporarily rate-limited upstream",
         "model_rate"),
        (429, "Provider returned error limit_source: upstream_provider_shared_pool",
         "model_rate"),
        (403, "thinkingmachines/inkling:free is only available on agentic harnesses.",
         "forbidden"),
        (402, "Payment Required", "payment"),
        # Read as "the model was removed" until E-053: it is the data-collection
        # preference leaving no endpoint, its own class, and it is never relaxed.
        (404, "No endpoints found matching your data policy", "policy"),
        (404, "No endpoints found for some/model", "model"),
        (500, "internal error", "transient"),
        (0, "connection reset", "transient"),
    ],
)
def test_errors_are_classified_by_message_not_status(status, message, expected):
    """The same status code can mean opposite things."""
    assert classify_error(status, message) == expected


def test_the_default_roster_holds_no_paid_model():
    """The paid tier is off, not last. The operator asked for free models only."""
    assert all(m.free for m in DEFAULT_MODELS)
    assert all(m.cost(1_000_000, 1_000_000) == 0.0 for m in DEFAULT_MODELS)


def test_paid_is_off_by_default(ledger):
    r = FreeFirstRouter(ledger=ledger)
    assert r.allow_paid is False
    assert r.status(T0)["paid_enabled"] is False


def test_a_paid_model_cannot_be_reached_with_the_default_switch(ledger):
    """Even added by hand, a paid model is unreachable while the switch is off."""
    r = FreeFirstRouter(
        ledger=ledger,
        models=[*DEFAULT_MODELS,
                ModelSpec("vendor/expensive", "openrouter", free=False,
                          cost_per_million_input=10.0)],
    )
    assert all(m.free for m in r.candidates(T0))


# ------------------------------------------------- failures measured live
def test_a_200_with_an_empty_body_is_not_an_answer(ledger):
    """Measured 2026-09-08: two free models returned HTTP 200 with
    ``content: null`` and ``finish_reason: "length"``, having spent the whole
    completion budget on hidden reasoning. Booking that as served ended the
    rotation on a model that answered nothing."""
    calls = []

    def call(model, prompt):
        calls.append(model.model_id)
        if len(calls) == 1:
            return (200, "", 240, 800)
        return (200, '{"direction":"down"}', 200, 60)

    r = FreeFirstRouter(ledger=ledger)
    result = r.complete("hi", now=T0, call=call)
    assert len(calls) == 2
    assert calls[0] in r.demoted
    assert result.content == '{"direction":"down"}'


def test_whitespace_is_as_empty_as_nothing(ledger):
    r = FreeFirstRouter(ledger=ledger, models=[ModelSpec("only", "openrouter")])
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=failing(200, "  \n "))


def test_an_upstream_429_demotes_the_model_not_the_account(ledger):
    """Measured 2026-09-08: four of sixteen free models answered

        "<id> is temporarily rate-limited upstream ...
         limit_source: upstream_provider_shared_pool"

    Reading that as the account's own free-tier cap stopped every other free
    model for a minute because one vendor's shared pool was busy."""
    r = FreeFirstRouter(ledger=ledger, models=[ModelSpec("busy", "openrouter")])
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=failing(
            429, "busy is temporarily rate-limited upstream. Please retry shortly"))
    assert "busy" in r.demoted
    assert ledger.available("openrouter", T0)[0], "the account keeps its budget"


def test_a_403_takes_the_model_out_for_the_session(ledger):
    """Measured: both thinkingmachines free models answer 403 "only available
    on agentic harnesses", which is a property of the model, not the budget."""
    r = FreeFirstRouter(ledger=ledger, models=[ModelSpec("gated", "openrouter")])
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=failing(
            403, "gated is only available on agentic harnesses."))
    assert ledger.available("openrouter", T0)[0]
    assert not r.candidates(T0 + dt.timedelta(hours=5))
    assert r.candidates(T0 + dt.timedelta(hours=7))


def test_the_rotation_stops_at_its_deadline(ledger):
    """One free model took 167 seconds inside a 60-second loop, so a
    per-request timeout is not a bound on the stage."""
    calls = []

    def slow(model, prompt):
        calls.append(model.model_id)
        time.sleep(0.05)
        return (500, "overloaded", 0, 0)

    r = FreeFirstRouter(ledger=ledger)
    with pytest.raises(RouterError, match="deadline"):
        r.complete("hi", now=T0, call=slow, deadline_s=0.06)
    assert len(calls) < len(DEFAULT_MODELS)


def test_the_remaining_budget_is_handed_to_the_call(ledger):
    """A deadline that only decides whether to *start* an attempt is not a bound.

    Measured live: a 15-second stage ran 22.8 seconds because the last attempt
    began at 14.9s and carried its own 10s timeout.
    """
    seen = []

    def timed(model, prompt, timeout_s=None):
        seen.append(timeout_s)
        return (500, "overloaded", 0, 0)

    r = FreeFirstRouter(ledger=ledger)
    with pytest.raises(RouterError):
        r.complete("hi", now=T0, call=timed, deadline_s=5.0)
    assert seen and all(t is not None and t <= 5.0 for t in seen)
    assert seen == sorted(seen, reverse=True), "the budget only shrinks"


def test_a_two_argument_call_still_works(ledger):
    """Test doubles take two arguments and are not made to grow a parameter."""
    r = FreeFirstRouter(ledger=ledger)
    assert r.complete("hi", now=T0, call=ok_call, deadline_s=5.0).content


def test_a_proven_model_is_tried_before_an_untried_one(ledger):
    """A source that answers is not a source that is usable: order by measured
    quality, never by position in a list."""
    models = [ModelSpec("first", "openrouter"), ModelSpec("second", "openrouter")]
    r = FreeFirstRouter(ledger=ledger, models=models)
    r.health("second").record(True, 1.5)
    r.health("first").record(False, 0.1)
    assert [m.model_id for m in r.candidates(T0)] == ["second", "first"]


def test_the_faster_of_two_proven_models_goes_first(ledger):
    models = [ModelSpec("slow", "openrouter"), ModelSpec("quick", "openrouter")]
    r = FreeFirstRouter(ledger=ledger, models=models)
    r.health("slow").record(True, 60.0)
    r.health("quick").record(True, 2.0)
    assert [m.model_id for m in r.candidates(T0)] == ["quick", "slow"]
