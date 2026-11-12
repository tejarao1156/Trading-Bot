"""The trading path cannot reach the model layer, and the model layer cannot reach it.

Build group L1 LLM-GATE (red team RT-B1 and E-046, E-124, E-125, E-126, E-128,
E-132). These tests are structural: they fail the build rather than asking anyone
to remember, in the pattern of ``tests/test_premarket_watch_only.py``.

They check DIRECT imports. The TRANSITIVE closure of ``tbot.learning.promotion``
and ``tbot.learning.reading_prior`` does reach ``tbot.llm.client``, through
``compute/polarity.py``'s lazy import of one constant from ``agents.panel``
(measured by ``docs/audit/research/llm-build_scratch/L1/closure.py``). A
transitive test would fail at HEAD; moving that constant out of ``agents/panel.py``
is a follow-up for the group that owns ``compute/polarity.py``, and the exception
is recorded by name below. Every test is named after the mistake it prevents and
was mutation-proven.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
SCRIPTS = ROOT / "scripts"

MODEL_LAYER = ("tbot.llm", "tbot.agents")

# Direct imports of the model layer are forbidden from all of these.
TRADING_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.compute.decision", "tbot.compute.money_gate", "tbot.shadow_learning.compute.signal_desk",
    "tbot.shadow_learning.research.lab_signals", "tbot.learning", "tbot.shadow_learning.learning", "tbot.storage", "tbot.shadow_learning.storage",
    "tbot.paper_trading.storage", "tbot.paper_trading.learning",
)

# The only modules outside the model layer that may import it, and what each may take.
ALLOWED_IMPORTERS: dict[str, dict[str, set[str] | None]] = {
    "tbot.app": {
        "tbot.llm.catalog": None, "tbot.llm.client": None, "tbot.llm.quota": None,
        "tbot.llm.router": None, "tbot.llm.gate": {"DenyAll"}, "tbot.agents.panel": None,
    },
    "tbot.web.api": {"tbot.agents.panel": None},
    # The one lazy import from the trading path, recorded by name until L5 moves it.
    "tbot.compute.polarity": {"tbot.agents.panel": {"DIRECTIONAL_PRIOR"}},
}
SIDECAR = ("tbot.ops.llm_service",)

# Types that exist for the model layer alone.
MODEL_ONLY_NAMES = {"NewsView2", "DriveView", "Subject", "DecisionAnswer", "ParseOutcome",
                    "ChatReply", "DecisionReply", "ChatRequest", "DecisionRequest",
                    "ParamCouncilAnswer"}
MODELISH = ("llm", "model", "mimo", "jev", "openrouter", "agent")

# Vendored third-party code kept byte-identical to its upstream source
# (src/tbot/research/kronos_vendor/NOTICE.md: github.com/shiyu-coder/Kronos,
# commit 67b630e67f6a18c9e9be918d9b4337c960db1e9a, MIT, sha256-checked). Its
# own internal relative import (``model/__init__.py``'s ``from .kronos import
# ...``) is the correct, unmodified upstream style, not a modularity boundary
# question this scanner exists to police -- and the file is not edited to
# satisfy this scanner, which would break the byte-identical-to-upstream
# guarantee the vendoring depends on.
VENDORED_DIR = SRC / "research" / "kronos_vendor"


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _is_vendored_path(path: pathlib.Path) -> bool:
    return VENDORED_DIR in path.parents


def _imports(path: pathlib.Path) -> list[tuple[str, set[str], int]]:
    """``(module, names taken from it, line)`` for every import in a file."""
    out: list[tuple[str, set[str], int]] = []
    vendored = _is_vendored_path(path)
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.extend((alias.name, set(), node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0:
                assert vendored, f"{path}: a relative import"
                continue
            if node.module:
                out.append((node.module, {a.name for a in node.names}, node.lineno))
    return out


def _is_model_layer(module: str) -> bool:
    return any(_under(module, prefix) for prefix in MODEL_LAYER)


def _sources():
    for path in sorted(SRC.rglob("*.py")):
        yield _module_name(path), path


def _outside_the_model_layer():
    for name, path in _sources():
        if _is_model_layer(name):
            continue
        yield name, path


def _is_sidecar(name: str) -> bool:
    return name in SIDECAR or (name.startswith("tbot.llm.shadow"))


# --------------------------------------------------------------------- forward
def test_a_trading_module_imported_the_model_layer():
    offenders = []
    for name, path in _outside_the_model_layer():
        if not any(_under(name, prefix) for prefix in TRADING_PATH):
            continue
        for module, _, line in _imports(path):
            if _is_model_layer(module):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_only_the_named_modules_import_the_model_layer():
    offenders = []
    for name, path in _outside_the_model_layer():
        if _is_sidecar(name):
            continue
        for module, taken, line in _imports(path):
            if not _is_model_layer(module):
                continue
            allowed = ALLOWED_IMPORTERS.get(name)
            if allowed is None or module not in allowed:
                offenders.append(f"{name}:{line} imports {module}")
            elif allowed[module] is not None and (taken - allowed[module]):
                offenders.append(f"{name}:{line} takes {sorted(taken - allowed[module])} "
                                 f"from {module}; only {sorted(allowed[module])} is allowed")
    assert not offenders, "\n".join(offenders)
    # Operator scripts may import it only if they are the sidecar's own.
    for path in sorted(SCRIPTS.glob("*.py")):
        for module, _, line in _imports(path):
            if _is_model_layer(module):
                assert path.name.startswith("llm_"), f"{path.name}:{line} imports {module}"


def test_a_model_label_changed_a_cluster_direction():
    """``compute/polarity.py`` decides a cluster's direction. It takes ONE constant
    from the agents module (the keyword prior) and nothing a model produced."""
    taken: set[str] = set()
    for module, names, _ in _imports(SRC / "compute" / "polarity.py"):
        if _is_model_layer(module):
            assert module == "tbot.agents.panel", module
            taken |= names
    assert taken == {"DIRECTIONAL_PRIOR"}
    source = (SRC / "compute" / "polarity.py").read_text()
    for banned in ("NewsView", "DriveView", "PanelView", "DecisionAnswer", "parse_news_view",
                   "claimed_"):
        assert banned not in source, banned


def test_a_model_fee_reached_the_trading_books():
    """Model cost is an operating cost outside the books: nothing the books are
    built from can import the spend ledger, the budget or the pinned prices."""
    spend_modules = ("tbot.llm.spend", "tbot.llm.budget", "tbot.llm.pinned", "tbot.llm.gate")
    offenders = []
    for name, path in _outside_the_model_layer():
        if not any(_under(name, prefix) for prefix in
                   ("tbot.risk", "tbot.paper_trading.risk", "tbot.engine", "tbot.broker", "tbot.capital", "tbot.money",
                    "tbot.storage", "tbot.shadow_learning.storage", "tbot.paper_trading.storage", "tbot.learning", "tbot.shadow_learning.learning",
                    "tbot.paper_trading.learning")):
            continue
        for module, _, line in _imports(path):
            if any(_under(module, s) for s in spend_modules):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, offenders
    # And the model layer's tables are not in the trading ledger or its Postgres mirror.
    schema = (SRC / "storage" / "schema.sql").read_text()
    from tbot.storage.postgres import LEDGER_TABLES

    for table in ("llm_call", "llm_budget_day", "llm_gate_state", "llm_refusal_tally"):
        assert table not in schema, table
        assert table not in LEDGER_TABLES, table


def test_a_model_view_fed_the_calibrator():
    learning = [(n, p) for n, p in _outside_the_model_layer() if _under(n, "tbot.learning")
                or _under(n, "tbot.paper_trading.learning")
                or _under(n, "tbot.shadow_learning.learning")]
    assert learning, "no learning modules found"
    for name, path in learning:
        for module, taken, line in _imports(path):
            assert not _is_model_layer(module), f"{name}:{line} imports {module}"
            assert not (taken & MODEL_ONLY_NAMES), f"{name}:{line} takes {taken}"
    for name in ("calibration", "promotion", "earned", "reading_prior", "precedent"):
        assert (SRC / "learning" / f"{name}.py").exists(), name


def test_the_model_only_types_are_imported_by_nothing_outside_the_model_layer():
    offenders = []
    for name, path in _outside_the_model_layer():
        if _is_sidecar(name):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names: set[str] = set()
            if isinstance(node, ast.ImportFrom):
                names = {a.name for a in node.names}
            elif isinstance(node, ast.Name):
                names = {node.id}
            elif isinstance(node, ast.Attribute):
                names = {node.attr}
            if names & MODEL_ONLY_NAMES:
                offenders.append(f"{name}:{node.lineno}: {sorted(names & MODEL_ONLY_NAMES)}")
    assert not offenders, offenders


# -------------------------------------------------------------------- backward
def test_the_model_layer_imports_only_what_it_may():
    allowed_third_party = {"httpx"}
    allowed_tbot = ("tbot.market_calendar", "tbot.compute.timeto", "tbot.agents.schemas",
                    "tbot.llm")
    stdlib = set(__import__("sys").stdlib_module_names)
    offenders = []
    for path in sorted((SRC / "llm").glob("*.py")):
        for module, _, line in _imports(path):
            head = module.split(".")[0]
            if head == "tbot":
                if not any(_under(module, prefix) for prefix in allowed_tbot):
                    offenders.append(f"{path.name}:{line} imports {module}")
            elif head not in stdlib and head not in allowed_third_party:
                offenders.append(f"{path.name}:{line} imports {module}")
            if module in ("tbot.ops.health", "tbot.config") or module.startswith(
                    ("tbot.storage", "tbot.shadow_learning.storage", "tbot.paper_trading.storage", "tbot.broker", "tbot.risk", "tbot.paper_trading.risk",
                     "tbot.engine", "tbot.learning", "tbot.shadow_learning.learning", "tbot.paper_trading.learning",
                     "tbot.data", "tbot.web", "tbot.paper_trading.web", "tbot.app")):
                offenders.append(f"{path.name}:{line} imports {module}")
    assert not offenders, "\n".join(sorted(set(offenders)))


# ------------------------------------------------------------ the capability ladder
def test_a_model_outage_moved_the_capability_ladder():
    """Any impaired registered source sets L3, and L3 halves the bot's size. Model
    health has its own states and is never registered there."""
    offenders = []
    for name, path in _sources():
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("register", "register_source")):
                continue
            strings = [a.value for a in node.args if isinstance(a, ast.Constant)
                       and isinstance(a.value, str)]
            strings += [kw.value.value for kw in node.keywords
                        if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str)]
            for text in strings:
                if any(word in text.lower() for word in MODELISH):
                    offenders.append(f"{name}:{node.lineno} registers {text!r}")
    assert not offenders, offenders
    for path in sorted((SRC / "llm").glob("*.py")):
        assert all(m != "tbot.ops.health" for m, _, _ in _imports(path)), path.name


def test_a_model_signal_was_registered_as_a_live_signal():
    from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS
    from tbot.shadow_learning.research.lab_signals import SIGNALS

    def names(collection) -> list[str]:
        out = []
        for item in collection:
            out.append(str(getattr(item, "name", getattr(item, "tag", item))))
        return out

    for collection in (LIVE_SIGNALS, SIGNALS):
        members = names(collection.values() if isinstance(collection, dict) else collection)
        keys = list(collection) if isinstance(collection, dict) else []
        for text in members + [str(k) for k in keys]:
            assert not any(word in text.lower() for word in MODELISH), text


def test_a_source_registry_holds_no_model_named_source():
    from tbot.data.sources import NEWS_SOURCES

    for spec in NEWS_SOURCES:
        assert not any(word in spec.name.lower() for word in ("llm", "mimo", "jev", "openrouter",
                                                               "agent")), spec.name
