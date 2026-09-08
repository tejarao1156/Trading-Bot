"""The live free-model roster.

The payloads here are trimmed copies of what https://openrouter.ai/api/v1/models
actually returned on 2026-09-08, including the entries that made the naive
filters wrong.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.llm.catalog import (
    MODELS_URL,
    ModelCatalog,
    fetch_free_models,
    parse_free_models,
)
from tbot.llm.router import ModelSpec

T0 = dt.datetime(2026, 9, 8, 15, 32, tzinfo=dt.UTC)


def entry(model_id, *, prompt="0", completion="0", outputs=("text",),
          params=("max_tokens",), context=262_144, extra_pricing=None):
    pricing = {"prompt": prompt, "completion": completion}
    pricing.update(extra_pricing or {})
    return {
        "id": model_id,
        "context_length": context,
        "pricing": pricing,
        "architecture": {"modality": "text->text",
                         "input_modalities": ["text"],
                         "output_modalities": list(outputs)},
        "supported_parameters": list(params),
    }


LIVE = {"data": [
    entry("inclusionai/ling-3.0-flash-fin:free"),
    entry("google/gemma-4-31b-it:free",
          params=("max_tokens", "response_format")),
    # Zero-priced and emits audio: a wasted call, not a text model.
    entry("google/lyria-3-pro-preview", outputs=("text", "audio"),
          context=1_048_576),
    # Zero-priced, no :free suffix: a routing alias whose destination is chosen
    # server-side, so a misbehaving call cannot be demoted by id.
    entry("openrouter/free", context=200_000),
    entry("deepseek/deepseek-v4-flash", prompt="0.000000088606",
          completion="0.000000177212"),
]}


# ----------------------------------------------------------------- parsing
def test_only_free_text_models_survive_the_filter():
    ids = [m.model_id for m in parse_free_models(LIVE)]
    assert ids == ["inclusionai/ling-3.0-flash-fin:free", "google/gemma-4-31b-it:free"]


def test_every_parsed_model_is_free():
    assert all(m.free for m in parse_free_models(LIVE))
    assert all(m.cost(1_000_000, 1_000_000) == 0.0 for m in parse_free_models(LIVE))


def test_a_per_request_charge_is_not_free():
    """Cost gates everything, and prompt+completion is not the whole price."""
    payload = {"data": [entry("vendor/x:free",
                              extra_pricing={"request": "0.002"})]}
    assert parse_free_models(payload) == []


def test_an_unparseable_price_is_unknown_not_zero():
    payload = {"data": [entry("vendor/x:free", prompt="ask")]}
    assert parse_free_models(payload) == []


def test_structured_output_support_is_read_from_the_provider():
    by_id = {m.model_id: m for m in parse_free_models(LIVE)}
    assert by_id["google/gemma-4-31b-it:free"].supports_json
    assert not by_id["inclusionai/ling-3.0-flash-fin:free"].supports_json


def test_rubbish_parses_to_nothing_rather_than_raising():
    for payload in (None, {}, {"data": "nope"}, {"data": [None, 3, "x"]}):
        assert parse_free_models(payload) == []


# ----------------------------------------------------------------- fetching
@respx.mock
def test_a_successful_fetch_returns_the_roster():
    respx.get(MODELS_URL).mock(return_value=httpx.Response(200, json=LIVE))
    models = fetch_free_models(api_key="k")
    assert [m.model_id for m in models] == [
        "inclusionai/ling-3.0-flash-fin:free", "google/gemma-4-31b-it:free"]


@respx.mock
@pytest.mark.parametrize("response", [
    httpx.Response(500, text="boom"),
    httpx.Response(200, text="not json"),
    httpx.Response(200, json={"data": []}),
])
def test_a_failed_fetch_is_none_not_an_empty_roster(response):
    """Unknown is not zero. An empty list would claim there are no free models
    today, which is a different statement and would take the layer offline."""
    respx.get(MODELS_URL).mock(return_value=response)
    assert fetch_free_models(api_key="k") is None


@respx.mock
def test_a_transport_failure_is_none_not_a_raise():
    respx.get(MODELS_URL).mock(side_effect=httpx.ConnectError("no route"))
    assert fetch_free_models(api_key="k") is None


# ----------------------------------------------------------------- catalog
SEED = [ModelSpec("seed/one:free", "openrouter")]


@respx.mock
def test_the_catalog_starts_on_the_seed_and_says_so():
    cat = ModelCatalog(api_key="k", seed=SEED)
    assert [m.model_id for m in cat.models] == ["seed/one:free"]
    status = cat.status(T0)
    assert status["live"] is False
    assert status["age_s"] is None, "never refreshed is not zero seconds old"


@respx.mock
def test_a_refresh_replaces_the_seed():
    respx.get(MODELS_URL).mock(return_value=httpx.Response(200, json=LIVE))
    cat = ModelCatalog(api_key="k", seed=SEED)
    assert cat.refresh(T0) is True
    assert "seed/one:free" not in [m.model_id for m in cat.models]
    assert cat.status(T0)["live"] is True


@respx.mock
def test_the_measured_order_survives_the_refresh():
    """The live list says what exists; the seed says what answered.

    Measured on the first live run: the four models tried were the first four
    the API happened to list, all four failed -- two empty bodies, two upstream
    429s -- and the four that had answered in under seven seconds an hour
    earlier were never reached. The API's order is not a ranking.
    """
    respx.get(MODELS_URL).mock(return_value=httpx.Response(200, json=LIVE))
    cat = ModelCatalog(api_key="k",
                       seed=[ModelSpec("google/gemma-4-31b-it:free", "openrouter")])
    cat.refresh(T0)
    assert [m.model_id for m in cat.models] == [
        "google/gemma-4-31b-it:free", "inclusionai/ling-3.0-flash-fin:free"]


@respx.mock
def test_a_failed_refresh_keeps_the_last_good_roster():
    respx.get(MODELS_URL).mock(return_value=httpx.Response(200, json=LIVE))
    cat = ModelCatalog(api_key="k", seed=SEED)
    cat.refresh(T0)
    good = [m.model_id for m in cat.models]

    respx.get(MODELS_URL).mock(return_value=httpx.Response(503, text="down"))
    later = T0 + dt.timedelta(hours=7)
    assert cat.refresh(later) is False
    assert [m.model_id for m in cat.models] == good
    assert cat.status(later)["error"] == "catalogue unreachable"


@respx.mock
def test_the_roster_is_not_refetched_every_cycle():
    """A list that changes a few times a month does not need a 60-second poll."""
    route = respx.get(MODELS_URL).mock(
        return_value=httpx.Response(200, json=LIVE))
    cat = ModelCatalog(api_key="k", seed=SEED)
    cat.refresh(T0)
    cat.refresh(T0 + dt.timedelta(minutes=1))
    cat.refresh(T0 + dt.timedelta(hours=1))
    assert route.call_count == 1
    cat.refresh(T0 + dt.timedelta(hours=7))
    assert route.call_count == 2


@respx.mock
def test_without_a_key_nothing_is_fetched_and_the_seed_stands():
    route = respx.get(MODELS_URL).mock(
        return_value=httpx.Response(200, json=LIVE))
    cat = ModelCatalog(api_key="", seed=SEED)
    assert cat.refresh(T0) is False
    assert route.call_count == 0
    assert [m.model_id for m in cat.models] == ["seed/one:free"]
    assert cat.status(T0)["error"] == "no api key"
