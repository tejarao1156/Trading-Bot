"""No model client exists without a gate, and the bot's own is built with DenyAll.

Build group L1 LLM-GATE, red-team finding RT-B2: "turns every rule into structure"
is only true if no caller can send a prompt around the gate. A mandatory gate with
a test-only opt-out is a default-open convention, so the gate is a REQUIRED
constructor argument with no default, production constructs a client at exactly
two places, and a permissive gate lives in ``tests/`` and cannot be imported from
``src``. Every test is named after the mistake it prevents and was mutation-proven.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect
import pathlib

import httpx
import pytest
import respx
from _llm_gate_support import CHAT_URL, DECISION_URL
from _permissive_gate import PermissiveTestGate

from tbot.data.news import EventClass, NewsCluster, NewsItem
from tbot.llm.client import OpenRouterClient
from tbot.llm.decision import DecisionClient
from tbot.llm.gate import DenyAll, Refusal
from tbot.llm.router import NOT_SENT, ModelSpec

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
SCRIPTS = ROOT / "scripts"

# Where each client may be constructed. The sidecar's files do not exist yet and are
# allowed in advance, so that landing them does not need this list edited.
ALLOWED = {
    "OpenRouterClient": {"app.py", "llm/shadow.py", "../../scripts/llm_shadow.py"},
    "DecisionClient": {"llm/shadow.py", "../../scripts/llm_shadow.py"},
}
LISTING_URL = "https://openrouter.ai/api/v1/models"


def _python_files():
    yield from sorted(SRC.rglob("*.py"))
    yield from sorted(SCRIPTS.glob("*.py"))


def _relative(path: pathlib.Path) -> str:
    return (str(path.relative_to(SRC)) if SRC in path.parents
            else f"../../scripts/{path.name}")


def _constructions_in_file(path: pathlib.Path, name: str) -> list[ast.Call]:
    tree = ast.parse(path.read_text())
    aliases = {name}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == name:
                    aliases.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases.add(f"{alias.asname}.{name}")
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            called = ""
            if isinstance(node.func, ast.Name):
                called = node.func.id
            elif isinstance(node.func, ast.Attribute):
                if isinstance(node.func.value, ast.Name):
                    called = f"{node.func.value.id}.{node.func.attr}"
                else:
                    called = getattr(node.func, "attr", "")
            if called in aliases or getattr(node.func, "attr", "") == name:
                found.append(node)
    return found


def _constructions(name: str) -> list[tuple[str, ast.Call]]:
    found = []
    for path in _python_files():
        for call in _constructions_in_file(path, name):
            found.append((_relative(path), call))
    return found


def test_a_client_was_built_without_a_gate():
    for cls in (OpenRouterClient, DecisionClient):
        parameter = inspect.signature(cls).parameters["gate"]
        assert parameter.default is inspect.Parameter.empty, \
            f"{cls.__name__} gives its gate a default"
        with pytest.raises(TypeError):
            cls("key")                                  # type: ignore[call-arg]
        with pytest.raises(TypeError):
            cls(api_key="key")                          # type: ignore[call-arg]
        with pytest.raises(TypeError):
            cls("key", None)                            # type: ignore[arg-type]
        cls("key", PermissiveTestGate()).close()
        cls(api_key="key", gate=DenyAll()).close()

    for name, allowed in ALLOWED.items():
        sites = {path for path, _ in _constructions(name)}
        assert sites <= allowed, f"{name} is constructed outside {allowed}: {sorted(sites)}"
    assert {p for p, _ in _constructions("OpenRouterClient")} == {"app.py"}, \
        "today the only production construction is the bot's own"
    for name in ("OpenRouterClient", "DecisionClient"):
        for path, call in _constructions(name):
            gate = next((kw.value for kw in call.keywords if kw.arg == "gate"), None)
            if gate is None and len(call.args) > 1:
                gate = call.args[1]
            assert gate is not None, f"{path}:{call.lineno} must pass a gate"
            gate_name = ""
            if isinstance(gate, ast.Call):
                gate_name = gate.func.id if isinstance(gate.func, ast.Name) else getattr(gate.func, "attr", "")
            elif isinstance(gate, ast.Name):
                gate_name = gate.id
            if path == "app.py":
                assert gate_name == "DenyAll", f"{path}:{call.lineno} must pass gate=DenyAll()"
            else:
                assert gate_name in ("LiveGate", "gate"), f"{path}:{call.lineno} sidecar site must pass LiveGate"
    assert {path for path, _ in _constructions("DecisionClient")} == {"llm/shadow.py"}, \
        "the Jev view's sidecar is the one place a decision client is constructed"


def test_no_permissive_gate_can_be_reached_from_src():
    offenders = []
    gate_classes = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module, *[a.name for a in node.names]]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            for name in names:
                head = name.split(".")[0]
                if head in ("tests", "_permissive_gate", "_llm_gate_support", "conftest"):
                    offenders.append(f"{_relative(path)}:{node.lineno}: imports {name}")
            if isinstance(node, ast.ClassDef):
                if "permissive" in node.name.lower():
                    offenders.append(f"{_relative(path)}:{node.lineno}: class {node.name}")
                methods = {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
                is_protocol = any(ast.unparse(b).split(".")[-1] == "Protocol"
                                  for b in node.bases)
                if {"admit", "settle"} <= methods and not is_protocol:
                    gate_classes.append(node.name)
    assert not offenders, offenders
    assert sorted(gate_classes) == ["DenyAll", "LiveGate"], \
        "a third class that admits and settles is a third way through the gate"


def test_app_imports_only_the_model_modules_it_is_allowed():
    tree = ast.parse((SRC / "app.py").read_text())
    imported: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(
                ("tbot.llm", "tbot.agents")):
            imported.setdefault(node.module, set()).update(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(("tbot.llm", "tbot.agents")), alias.name
    assert set(imported) <= {"tbot.llm.catalog", "tbot.llm.client", "tbot.llm.gate",
                             "tbot.llm.quota", "tbot.llm.router", "tbot.agents.panel"}
    assert imported["tbot.llm.gate"] == {"DenyAll"}, \
        "the live gate belongs to the sidecar, not to the bot"


def _strong_cluster(now: dt.datetime) -> NewsCluster:
    return NewsCluster(
        cluster_id="c1",
        items=[NewsItem(news_id=f"sec_edgar:{i}", source="sec_edgar",
                        title="Tesla recalls 12,000 vehicles", published_ts=now,
                        origin_domain=f"origin{i}.com") for i in range(3)],
        event_class=EventClass.RECALL)


@respx.mock
def test_the_bot_booted_with_a_client_that_had_no_gate(tmp_path, monkeypatch):
    from tbot.app import _build_agents
    from tbot.config import load_config

    chat = respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json={}))
    decision = respx.post(DECISION_URL).mock(return_value=httpx.Response(200, json={}))
    listing = respx.get(LISTING_URL).mock(return_value=httpx.Response(200, json={"data": []}))
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test-key-not-used")
    cfg = {**load_config(env={}), "data_dir": str(tmp_path)}
    panel, closers = _build_agents(cfg)
    try:
        assert panel is not None, "the agent layer did not build"
        client = closers[0].__self__
        assert isinstance(client, OpenRouterClient) and isinstance(client.gate, DenyAll)

        # The old layer is built and cannot send: every call is refused at the door.
        out = client.call(ModelSpec("inclusionai/ling-3.0-flash-fin:free", "openrouter"), "hi")
        assert out == (NOT_SENT, f"gate: {Refusal.DENY_ALL}", 0, 0)
        assert client.as_callable()(ModelSpec("m/x:free", "openrouter"), "hi")[0] == NOT_SENT
        now = dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC)
        result = panel.evaluate(_strong_cluster(now), now)
        assert result.degraded and result.model_calls == 0, \
            "a refused call is 'no model available': the deterministic view decides"
    finally:
        for close in closers:
            close()
    assert chat.call_count == 0 and decision.call_count == 0
    assert listing.call_count == 1, "the roster fetch at boot still happens, keyless"
    assert "authorization" not in {k.lower() for k in listing.calls[0].request.headers}


@respx.mock
def test_a_boot_check_spends_no_model_call(tmp_path):
    from tbot.app import build

    chat = respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json={}))
    decision = respx.post(DECISION_URL).mock(return_value=httpx.Response(200, json={}))
    respx.get(LISTING_URL).mock(return_value=httpx.Response(200, json={"data": []}))
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
               "OPENROUTER_API_KEY": "sk-or-v1-test-key-not-used"})
    try:
        assert a.dashboard.agents is not None
        assert a.dashboard.agents.status(dt.datetime.now(dt.UTC))["enabled"]
    finally:
        a.close()
    assert chat.call_count == 0 and decision.call_count == 0
    assert not (tmp_path / "llm.sqlite3").exists(), \
        "the boot does not create the sidecar's file: the bot has no spend ledger of its own"


def test_deny_all_refuses_everything():
    gate = DenyAll()
    assert gate.admit(None).refusal is Refusal.DENY_ALL            # type: ignore[arg-type]
    assert gate.recheck(None).refusal is Refusal.DENY_ALL          # type: ignore[arg-type]
    assert gate.admit_listing().refusal is Refusal.DENY_ALL
    assert gate.settle(None, None) is None and gate.release(None, None) is None  # type: ignore[arg-type]
    assert gate.status()["gate"] == "DenyAll"


def test_egress_was_constructed_outside_client_or_decision():
    """A third site, added for the parameter-tuning council
    (``llm/council_client.py``): a rotating free-model panel cannot be pinned,
    so it is not forced through ``admit``, the abstraction built for 1-2
    hand-reviewed, dated, pinned models -- but it is still a request admitted,
    sent and settled through the SAME ``Egress``/``LiveGate`` pair, via
    ``EgressRequest.council``/``Ticket.council`` and
    ``LiveGate.admit_council_call``, not a second socket."""
    sites = {path for path, _ in _constructions("Egress")}
    assert sites == {"llm/client.py", "llm/decision.py", "llm/council_client.py"}, \
        (f"Egress may only be constructed inside client.py, decision.py and "
         f"council_client.py: {sorted(sites)}")


def test_an_aliased_client_or_egress_construction_was_hidden_from_the_guard(tmp_path):
    code = (
        "from tbot.llm.client import OpenRouterClient as AliasClient\n"
        "from tbot.llm.egress import Egress as AliasEgress\n"
        "c = AliasClient('k', None)\n"
        "e = AliasEgress(None, 'k')\n"
    )
    fake_file = tmp_path / "fake.py"
    fake_file.write_text(code)
    client_calls = _constructions_in_file(fake_file, "OpenRouterClient")
    assert len(client_calls) == 1, "aliased OpenRouterClient must be detected"
    egress_calls = _constructions_in_file(fake_file, "Egress")
    assert len(egress_calls) == 1, "aliased Egress must be detected"
