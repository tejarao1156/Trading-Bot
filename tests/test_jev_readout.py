"""The Jev sidecar, as the dashboard shows it: read-only, and stale is visibly stale (LLM-JEV).

The page draws the board file's state in the model layer card (``/api/router``,
``renderRouter``). Every test is named after the mistake it prevents; the page's own
script runs in node against canned responses, so a drifted element id or a renderer
nobody calls fails here and not on the first live morning.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient
from test_jev_hook import DAY, NOW, intent, post, view
from test_risk_rules import account

from tbot.config import load_config
from tbot.risk.rules import RuleContext, r19_the_model_may_only_lower
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page


def served(tmp_path, **config) -> dict:
    cfg = {**load_config(env={}), "data_dir": str(tmp_path), **config}
    client = TestClient(create_app(DashboardState(config=cfg)))
    response = client.get("/api/router")
    assert response.status_code == 200
    return response.json()


def readout(tmp_path, now=NOW, **config) -> dict:
    """The model card's ``jev`` block at a fixed instant (the endpoint reads the wall
    clock; the date-sensitive facts are asserted through the function it calls)."""
    from tbot.web.api import _jev_readout

    cfg = {**load_config(env={}), "data_dir": str(tmp_path), **config}
    return _jev_readout(DashboardState(config=cfg), now)


def drawn(payload: dict, tmp_path) -> dict:
    return run_page(f"""
      renderRouter({js(payload)});
      __out={{rows:__els['router'].innerHTML, tag:__els['t-router'].textContent,
              note:__els['routernote'].textContent}};
    """, tmp_path=tmp_path)


def test_the_jev_board_had_no_reader_in_the_page(tmp_path):
    """`/api/router` serves `jev` whether or not the old layer is on, and the page
    draws it in both states; a field served and never drawn is not a feature."""
    post(tmp_path, view(word="no"), written_ago=0.5)
    body = served(tmp_path)
    assert body["available"] is False, "no key: the old layer is off"
    jev = body["jev"]
    assert jev["available"] is True and jev["state"] == "ARMED" and jev["entries"] == 1
    assert jev["lower_enabled"] is False and jev["raise_enabled"] is False
    html = drawn(body, tmp_path)["rows"]
    assert "jev sidecar" in html and "ARMED" in html
    assert "jev may refuse" in html and "off" in html
    assert "jev may raise" in html and "not built" in html
    assert "hook today" in html


def test_a_dead_sidecar_looked_healthy_on_the_page(tmp_path):
    post(tmp_path, view(word="yes"), written_ago=40)
    jev = readout(tmp_path)
    assert jev["board_age_s"] == 40 * 60
    html = drawn({"available": False, "jev": jev}, tmp_path)["rows"]
    assert "STALE" in html and "40 min" in html
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    post(fresh, view(word="yes"), written_ago=0.2)
    html = drawn({"available": False, "jev": readout(fresh)}, fresh)["rows"]
    assert "STALE" not in html and "ARMED" in html


def test_a_missing_board_was_drawn_as_a_quiet_one(tmp_path):
    body = served(tmp_path)
    assert body["jev"]["available"] is False
    html = drawn(body, tmp_path)["rows"]
    assert "jev sidecar" in html and "missing" in html, \
        "an absent board must say so, never be drawn as nothing happening"


def test_a_board_reason_reached_the_page_unescaped(tmp_path):
    post(tmp_path, view(word="no"))
    board = tmp_path / "llm_board.json"
    doc = json.loads(board.read_text())
    doc["reason"] = "<img src=x onerror=alert(1)>"
    board.write_text(json.dumps(doc))
    html = drawn(served(tmp_path), tmp_path)["rows"]
    assert "<img" not in html and "&lt;img" in html


def test_the_page_could_arm_the_hook(tmp_path):
    """Read-only: the served readout carries no control and the page draws none."""
    post(tmp_path, view(word="no"))
    html = drawn(served(tmp_path), tmp_path)["rows"].lower()
    for control in ("<button", "<input", "<form", "<select", "onclick", "fetch(", "post"):
        assert control not in html


def test_a_switch_that_arms_a_model_refusal_was_not_listed_with_its_meaning(tmp_path):
    from tbot.web import api as api_mod

    for key in ("llm_jev_lower_enabled", "llm_jev_raise_enabled"):
        assert key in api_mod._SWITCH_WHAT, f"{key} has no plain description"
    body = api_mod._switches_payload(
        DashboardState(config={**load_config(env={}), "data_dir": str(tmp_path)}),
        dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC))
    rows = {r["name"]: r for r in body["rows"]}
    assert rows["llm_jev_lower_enabled"]["state"] == "OFF"
    assert rows["llm_jev_lower_enabled"]["change_line"] == "TBOT_LLM_JEV_LOWER_ENABLED=true"
    assert "nothing reads" in rows["llm_jev_raise_enabled"]["what"], \
        "the page must say the raise switch does nothing"


def test_the_readout_called_the_rule_armed_when_the_host_switch_was_off(tmp_path):
    post(tmp_path, view(word="no"))
    assert readout(tmp_path)["lower_enabled"] is False
    assert readout(tmp_path, llm_jev_lower_enabled=True)["lower_enabled"] is True
    ctx = RuleContext(account=account(),
                      config={**load_config(env={}), "data_dir": str(tmp_path),
                              "llm_jev_lower_enabled": True}, now=NOW, asof=DAY)
    assert r19_the_model_may_only_lower(intent(right="C"), ctx).passed is False
    after = readout(tmp_path, llm_jev_lower_enabled=True)
    assert after["hook_today"] == {"REFUSED": 1} and after["latched_today"] is True
    html = drawn({"available": False, "jev": after}, tmp_path)["rows"]
    assert "REFUSED 1" in html and "latched" in html


@pytest.mark.parametrize("bad", ["{not json", "[]", "{}"])
def test_an_unreadable_board_took_the_card_down(tmp_path, bad):
    (tmp_path / "llm_board.json").write_text(bad)
    body = served(tmp_path)
    assert body["jev"]["available"] is False
    assert "jev sidecar" in drawn(body, tmp_path)["rows"]


# --------------------------------------------- the old layer, behind the L1 deny-all gate
LISTING_URL = "https://openrouter.ai/api/v1/models"


def _old_layer(tmp_path, monkeypatch):
    """The bot's own in-process free-model layer, built exactly as ``app`` builds it."""
    import respx
    from httpx import Response

    from tbot.app import _build_agents

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test-key-not-used")
    cfg = {**load_config(env={}), "data_dir": str(tmp_path)}
    with respx.mock(assert_all_called=False) as mock:
        mock.get(LISTING_URL).mock(return_value=Response(200, json={"data": []}))
        panel, closers = _build_agents(cfg)
    return cfg, panel, closers


def test_the_old_layer_said_available_while_its_gate_denied_every_call(tmp_path, monkeypatch):
    """With the merged L1 gate the old in-process layer is built with ``DenyAll`` and can
    never send, yet ``/api/router`` kept saying ``enabled: true, available: true`` for it
    (the verifier's 'one difference'). It now says it is not available, and why, and
    the page draws that plainly. A layer built with a gate that can send is unchanged."""
    from _permissive_gate import PermissiveTestGate

    from tbot.llm.client import OpenRouterClient

    cfg, panel, closers = _old_layer(tmp_path, monkeypatch)
    try:
        assert panel is not None
        client = TestClient(create_app(DashboardState(config=cfg, agents=panel)))
        body = client.get("/api/router").json()
        assert body["available"] is False, "a layer that can never send was called available"
        assert body["enabled"] is False and body["gate"] == "DenyAll"
        assert "denied by the L1 gate" in body["why"]
        assert "jev" in body, "the board's line is still served beside it"
        html = drawn(body, tmp_path)
        assert "denied by the L1 gate" in html["rows"] and html["tag"] == "denied"
        assert "denied by the L1 gate" in html["note"]
        assert ">yes<" not in html["rows"] and "live" not in html["tag"]

        # the counter-case: the same panel whose client could send is still reported live
        permissive = OpenRouterClient(api_key="k", gate=PermissiveTestGate())
        try:
            panel.call = permissive.as_callable(need_json=True)
            live = client.get("/api/router").json()
            assert live["available"] is True and live["enabled"] is True
            assert live.get("gate") == "PermissiveTestGate" and "why" not in live
            assert drawn(live, tmp_path)["tag"] == "live"
        finally:
            permissive.close()
    finally:
        for close in closers:
            close()
