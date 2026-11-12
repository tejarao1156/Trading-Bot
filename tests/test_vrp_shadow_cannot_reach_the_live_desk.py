"""The standing VRP shadow arm must never reach a real order (CLAUDE.md section 3; S4, 8 Nov
2026 backlog item).

``tbot.shadow_learning.research.vrp_shadow`` builds hypothetical multi-leg option-SELLING structures and
``tbot.shadow_learning.storage.vrp_shadow`` records their hypothetical mark-to-market. Neither module builds
an ``OrderIntent``, prices a real trade, or may reach the real/paper order path -- structural,
in the pattern of ``tests/test_parameter_candidates_cannot_reach_the_live_desk.py`` and
``tests/test_model_proposed_books_cannot_reach_the_live_desk.py``, whose exact AST-based
import-closure pattern this file mirrors: checked by reading imports, never by trusting a
docstring.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

COMPUTE_MODULE = "tbot.shadow_learning.research.vrp_shadow"
STORAGE_MODULE = "tbot.shadow_learning.storage.vrp_shadow"
NEW_MODULES = (COMPUTE_MODULE, STORAGE_MODULE)

# The real/paper order path. A module here reaching either new module would mean a
# hypothetical premium-selling structure could influence an actual fill, not just a
# reviewable, record-only row.
LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
    "tbot.shadow_learning.strategy_space.live",
    "tbot.compute.contract_selection",  # the drive's contract pick, shared (11 Nov 2026)
)


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _imports(path: pathlib.Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
    return out


def _sources():
    for path in sorted(SRC.rglob("*.py")):
        yield _module_name(path), path


def test_both_new_modules_exist_where_this_file_expects_them():
    assert (SRC / "shadow_learning" / "research" / "vrp_shadow.py").exists(), f"{COMPUTE_MODULE} is missing"
    assert (SRC / "shadow_learning" / "storage" / "vrp_shadow.py").exists(), f"{STORAGE_MODULE} is missing"


def test_no_live_order_module_imports_either_new_module_directly():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module, line in _imports(path):
            if any(module == target or _under(module, target) for target in NEW_MODULES):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_either_new_module():
    """The transitive closure, not just the direct one -- a module one hop away (e.g.
    something `tbot.risk` imports, which itself imports a new module) would be the same
    defect wearing an extra layer of indirection."""
    graph: dict[str, set[str]] = {}
    for name, path in _sources():
        graph[name] = {m for m, _ in _imports(path) if m.startswith("tbot")}

    def reaches(start: str, targets: tuple[str, ...]) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in graph.get(cur, ()):
                if any(nxt == t or _under(nxt, t) for t in targets):
                    return True
                stack.append(nxt)
        return False

    offenders = [name for name, _ in _sources()
                if any(_under(name, p) for p in LIVE_ORDER_PATH)
                and reaches(name, NEW_MODULES)]
    assert not offenders, offenders


def test_the_compute_module_imports_no_part_of_the_order_or_engine_path():
    """The forward direction, the one the task actually needs: this is PURE compute over a
    chain snapshot, and it must not import `tbot.engine`/`tbot.risk`/`tbot.broker`/
    `tbot.capital`/`tbot.money`/`tbot.app`/any live proposer, or anything under them --
    mirrors `test_model_proposed_books_imports_no_part_of_the_model_layer`'s own pattern,
    applied to the order/engine path instead of the model layer."""
    forbidden = (*LIVE_ORDER_PATH, "tbot.app")
    path = SRC / "shadow_learning" / "research" / "vrp_shadow.py"
    for module, line in _imports(path):
        assert not any(_under(module, prefix) for prefix in forbidden), (
            f"{COMPUTE_MODULE}:{line} imports {module}")


def test_the_storage_module_imports_no_part_of_the_order_or_engine_path():
    forbidden = (*LIVE_ORDER_PATH, "tbot.app")
    path = SRC / "shadow_learning" / "storage" / "vrp_shadow.py"
    for module, line in _imports(path):
        assert not any(_under(module, prefix) for prefix in forbidden), (
            f"{STORAGE_MODULE}:{line} imports {module}")


_FORBIDDEN_IDENTIFIERS = ("OrderIntent", "submit_order", "place_order")
"""Belt and suspenders beside the import check: the one type that could carry a decision to
the venue (`OrderIntent`) and the venue-facing verbs this repository's order path uses must
never be USED as code in either new module -- checked by AST identifier (`ast.Name`/
`ast.Attribute`), never by a plain substring search, so a docstring or comment that explains
this very guarantee in prose (which necessarily names these identifiers) cannot trip the
test it is describing."""


def _code_identifiers(path: pathlib.Path) -> set[str]:
    """Every `ast.Name` and `ast.Attribute.attr` identifier actually used as code -- never a
    string literal, a docstring or a comment."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
    return found


def test_the_compute_module_never_uses_order_intent_or_places_an_order():
    used = _code_identifiers(SRC / "shadow_learning" / "research" / "vrp_shadow.py")
    offenders = used & set(_FORBIDDEN_IDENTIFIERS)
    assert not offenders, f"tbot.shadow_learning.research.vrp_shadow uses {sorted(offenders)} as code"


def test_the_storage_module_never_uses_order_intent_or_places_an_order():
    used = _code_identifiers(SRC / "shadow_learning" / "storage" / "vrp_shadow.py")
    offenders = used & set(_FORBIDDEN_IDENTIFIERS)
    assert not offenders, f"tbot.shadow_learning.storage.vrp_shadow uses {sorted(offenders)} as code"
