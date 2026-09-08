"""Quota ledger and model routing. All offline: no provider is ever called."""
import datetime as dt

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
    r = FreeFirstRouter(ledger=ledger)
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


def test_json_capability_can_be_required(ledger):
    r = FreeFirstRouter(
        ledger=ledger,
        models=[ModelSpec("plain", "openrouter", supports_json=False),
                ModelSpec("structured", "openrouter", supports_json=True)],
    )
    assert [m.model_id for m in r.candidates(T0, need_json=True)] == ["structured"]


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
        (402, "Payment Required", "payment"),
        (404, "No endpoints found matching your data policy", "model"),
        (500, "internal error", "transient"),
        (0, "connection reset", "transient"),
    ],
)
def test_errors_are_classified_by_message_not_status(status, message, expected):
    """The same status code can mean opposite things."""
    assert classify_error(status, message) == expected


def test_the_default_roster_puts_the_paid_model_last():
    assert DEFAULT_MODELS[-1].free is False
    assert all(m.free for m in DEFAULT_MODELS[:-1])


def test_the_paid_fallback_is_the_cheap_one():
    paid = DEFAULT_MODELS[-1]
    assert "flash" in paid.model_id
    assert paid.cost(1000, 250) < 0.001
