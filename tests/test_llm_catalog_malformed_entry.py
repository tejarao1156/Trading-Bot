"""A malformed catalogue entry must not crash the boot.

The mistake: ``parse_free_models`` built ``set(entry["supported_parameters"])``
and ``list(architecture["output_modalities"])`` straight from the provider's
JSON, and ``fetch_free_models`` -- documented "Never raises" -- caught only
``httpx.HTTPError`` and ``ValueError``. One ``:free`` zero-priced entry whose
parameters held a dict raised ``TypeError: unhashable type: 'dict'``, which
escaped ``ModelCatalog.refresh``, then ``_build_agents``, then ``build()``. The
payload persists, so every launchd relaunch would have died the same way and an
open position would have gone without reconcile or exits.

A malformed entry is unknown, so it is skipped; the well-formed entries beside
it are still the roster. Nothing here guesses what a malformed field meant.
"""
import datetime as dt

import httpx
import pytest
import respx

from tbot.llm import catalog as catalog_mod
from tbot.llm.catalog import (
    MODELS_URL,
    ModelCatalog,
    fetch_free_models,
    parse_free_models,
)
from tbot.llm.router import ModelSpec

T0 = dt.datetime(2026, 9, 23, 15, 0, tzinfo=dt.UTC)


def good(model_id="good/one:free", params=("max_tokens", "response_format")):
    return {
        "id": model_id,
        "context_length": 131_072,
        "pricing": {"prompt": "0", "completion": "0"},
        "architecture": {"output_modalities": ["text"]},
        "supported_parameters": list(params),
    }


def bad(**overrides):
    e = good("bad/one:free")
    e.update(overrides)
    return e


MALFORMED = {
    # The probe that reproduced it: a dict inside the parameter list.
    "unhashable parameter": bad(supported_parameters=[{"name": "tools"}]),
    "scalar parameters": bad(supported_parameters=5),
    "scalar output modalities": bad(architecture={"output_modalities": 7}),
}


@pytest.mark.parametrize("name", list(MALFORMED))
def test_an_unhashable_or_scalar_catalogue_field_raised_typeerror_instead_of_being_skipped(name):
    """The defect itself: parsing raised instead of skipping the entry."""
    out = parse_free_models({"data": [MALFORMED[name]]})
    # Unhashable/scalar parameters are unknown support, not a failed model:
    # the entry may be admitted, but it must never claim JSON support.
    assert all(not m.supports_json for m in out)
    if name == "scalar output modalities":
        # Output kind is unknown, so it cannot be confirmed text-only.
        assert out == []


def test_one_malformed_entry_took_down_the_whole_roster_including_the_good_ones():
    """Requirement zero in the other direction: the guard must not cost a
    legitimate model. Well-formed entries beside malformed ones survive, with
    their measured JSON support intact."""
    payload = {"data": [good("good/one:free"), *MALFORMED.values(),
                        good("good/two:free", params=("max_tokens",))]}
    by_id = {m.model_id: m for m in parse_free_models(payload)}
    assert by_id["good/one:free"].supports_json is True
    assert by_id["good/two:free"].supports_json is False
    assert by_id["good/one:free"].context == 131_072


@respx.mock
def test_fetch_free_models_documented_never_raises_but_raised_typeerror():
    """The exact probe from the audit, through the network function."""
    respx.get(MODELS_URL).mock(return_value=httpx.Response(200, json={"data": [
        {"id": "a/b:free", "pricing": {"prompt": "0"},
         "supported_parameters": [{"name": "tools"}]},
    ]}))
    models = fetch_free_models(api_key="k")
    assert models is not None
    assert [m.model_id for m in models] == ["a/b:free"]
    assert models[0].supports_json is False


@respx.mock
def test_a_parse_defect_escaped_fetch_free_models_instead_of_returning_none(monkeypatch):
    """Backstop: whatever shape a future payload takes, a parse defect is
    "catalogue unreadable" (None, previous roster stands), never a raise."""
    respx.get(MODELS_URL).mock(return_value=httpx.Response(200, json={"data": []}))

    def explode(_payload):
        raise TypeError("unhashable type: 'dict'")

    monkeypatch.setattr(catalog_mod, "parse_free_models", explode)
    assert fetch_free_models(api_key="k") is None


@respx.mock
def test_a_malformed_catalogue_crashed_the_boot_refresh_instead_of_keeping_the_seed(monkeypatch):
    """The boot path (_build_agents -> ModelCatalog.refresh) must survive even
    a payload the parser cannot handle: the seed stands and the error shows."""
    respx.get(MODELS_URL).mock(return_value=httpx.Response(200, json={"data": []}))

    def explode(_payload):
        raise AttributeError("'int' object has no attribute 'get'")

    monkeypatch.setattr(catalog_mod, "parse_free_models", explode)
    seed = [ModelSpec("seed/one:free", "openrouter")]
    cat = ModelCatalog(api_key="k", seed=seed)
    assert cat.refresh(T0) is False
    assert [m.model_id for m in cat.models] == ["seed/one:free"]
    assert cat.status(T0)["live"] is False
    assert cat.last_error == "catalogue unreachable"
