"""`long_term`'s real decision must never read a shadow strategy's decision (SEGREGATION
PLAN, 11 Nov 2026, Group A / step 1: ``docs/SEGREGATION-PLAN-2026-11-11.md``).

`long_term` is the one strategy that places real paper orders. ``opening_drive``,
``macd_rsi``, the Signal Desk, the strategy space and Strategy Lab are shadow: computed and
graded. A change made to a shadow strategy for its own reasons must never move what
`long_term` buys. Shared market data and shared pricing/risk mechanics are allowed; a
shadow strategy's own reading (a direction, a confidence, a signal) is not.

Two checks, because the coupling can take two forms:

1. **Module level** -- the import-boundary pattern of
   ``tests/test_shadow_auto_promotion_cannot_reach_long_term.py`` and
   ``tests/test_model_proposed_books_cannot_reach_the_live_desk.py``: `long_term`'s two
   decision modules must not import a shadow module, directly or by any number of hops.
   Three corrections to that pattern's import reader, each a form the sibling reader does
   not see: ``from tbot.shadow_learning.compute import opening_drive`` (it records only
   ``tbot.shadow_learning.compute``;
   ``tbot.engine`` and ``tbot.learning.promotion`` use this form today), a relative import
   (``from .opening_drive import x``, natural inside ``tbot/shadow_learning/compute/``), and the parent
   package ``__init__`` that every import runs first.

2. **Value level -- the wire.** As of 11 Nov 2026 the one real violation is NOT an import.
   ``tbot.paper_trading.compute.long_term`` imports nothing from ``tbot.shadow_learning.compute.opening_drive``;
   ``direction_from_drive`` duck-types ``.direction`` off whatever it is handed, and the
   orchestrator hands it the opening drive's own reading
   (``getattr(state, "opening_drive", None)`` in ``tbot.app._long_term_intents`` and in
   ``Application._build_long_term_candidate_context``). Check 1 cannot see that, so it
   passes today. Check 2 reads every call into `long_term`'s decision modules anywhere in
   ``src/tbot`` and fails when an argument is a shadow strategy's reading: an attribute or
   ``getattr`` name that is a shadow strategy's (``opening_drive``, ``macd_rsi``,
   ``signals``, ...), a name imported from a shadow module (``read_drive``), or a local
   variable assigned from either. It fails today on exactly that wire and passes once
   step 2 of the plan cuts it -- the failing-then-passing transition the plan names as
   this change's mutation test.

**Limits, stated.** Check 2 follows a value through local assignments inside one function,
not across a function boundary: a caller that reads the drive's direction and passes the
plain string to a helper that is not `long_term`'s own is not seen. A settings key that a
shadow mechanism tunes and `long_term` reads (``opening_drive_move_threshold``) is the
other, value-level class of leak; ``shadow_auto_promotion.CROSS_STRATEGY_READ_KEYS``
guards that one, not this file.
"""
from __future__ import annotations

import ast
import functools
import itertools
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

# `long_term`'s own decision-making code: the entry side and the exit side.
LONG_TERM_DECISION = ("tbot.paper_trading.compute.long_term", "tbot.paper_trading.risk.long_term_exits")

# The shadow-strategy modules (plan, "The shadow-learning files"). A prefix covers the
# module and anything under it (`tbot.shadow_learning.strategy_space` is a package).
SHADOW_MODULES = (
    "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi", "tbot.shadow_learning.compute.signal_desk",
    "tbot.shadow_learning.strategy_space", "tbot.shadow_learning.research.lab", "tbot.shadow_learning.research.lab_signals",
)

# Attribute names that hold a shadow strategy's own reading. Matched as the name itself or
# the name followed by "_" (so `opening_drive_log`, `_strategy_space_readings` and
# `signals_threshold` are covered), after leading underscores are stripped. `signals` is the
# Signal Desk's ranked output on `DashboardState`; `lab` is Strategy Lab.
SHADOW_READING_NAMES = (
    "opening_drive", "macd_rsi", "signal_desk", "strategy_space", "strategy_lab", "signals",
    "lab",
)


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _sources():
    for path in sorted(SRC.rglob("*.py")):
        yield _module_name(path), path


@functools.cache
def _trees() -> dict[str, tuple[ast.Module, bool]]:
    """Every module under ``src/tbot``: its parsed tree and whether it is a package."""
    return {name: (ast.parse(path.read_text()), path.name == "__init__.py")
            for name, path in _sources()}


def _parents(name: str) -> list[str]:
    parts = name.split(".")
    return [".".join(parts[:i]) for i in range(1, len(parts))]


def _imports(tree: ast.Module, *, module: str, is_package: bool,
             known: frozenset[str]) -> list[tuple[str, int]]:
    """Every module this tree imports, at any depth (a function-level import counts).

    The sibling tests' reader, plus: a ``from X import Y`` where ``X.Y`` is itself a module
    also yields ``X.Y``, and a relative import is resolved against ``module``."""
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = node.module or ""
            else:
                package = module.split(".") if is_package else module.split(".")[:-1]
                package = package[:len(package) - (node.level - 1)]
                base = ".".join([*package, *([node.module] if node.module else [])])
            if not base:
                continue
            out.append((base, node.lineno))
            out.extend((f"{base}.{alias.name}", node.lineno) for alias in node.names
                       if f"{base}.{alias.name}" in known)
    return out


@functools.cache
def _graph() -> dict[str, frozenset[str]]:
    """Module -> every ``tbot`` module importing it makes Python load, including the
    parent packages each import runs first."""
    trees = _trees()
    known = frozenset(trees)
    graph: dict[str, frozenset[str]] = {}
    for name, (tree, is_package) in trees.items():
        edges = set(_parents(name))
        for imported, _ in _imports(tree, module=name, is_package=is_package, known=known):
            if _under(imported, "tbot"):
                edges.add(imported)
                edges.update(_parents(imported))
        edges.discard(name)
        graph[name] = frozenset(edges)
    return graph


def _reaches(graph: dict[str, frozenset[str]], start: str,
             target_prefixes: tuple[str, ...]) -> list[str]:
    """A path (list of module names) from `start` to any module under one of
    `target_prefixes`, or `[]` if none exists."""
    seen: set[str] = set()
    stack: list[list[str]] = [[start]]
    while stack:
        path = stack.pop()
        cur = path[-1]
        if cur in seen:
            continue
        seen.add(cur)
        for nxt in graph.get(cur, ()):
            if any(_under(nxt, p) for p in target_prefixes):
                return [*path, nxt]
            stack.append([*path, nxt])
    return []


# ------------------------------------------------- the two lists must name real modules


@pytest.mark.parametrize("module", LONG_TERM_DECISION)
def test_long_terms_decision_module_is_where_this_test_expects_it(module):
    """If the plan's folder move (Group F) relocates this module, update
    ``LONG_TERM_DECISION`` -- never delete this check. Without it every other test here
    would pass against a module that no longer exists."""
    assert module in _graph(), f"{module} is not under src/tbot any more"


@pytest.mark.parametrize("prefix", SHADOW_MODULES)
def test_every_shadow_module_this_test_guards_against_still_exists(prefix):
    """The same, for the other side (the plan's Group G moves these): a prefix that matches
    nothing makes the boundary below pass vacuously."""
    assert any(_under(name, prefix) for name in _graph()), (
        f"no module under src/tbot matches {prefix}")


# ------------------------------------------------------------ 1. module level (imports)


@pytest.mark.parametrize("module", LONG_TERM_DECISION)
def test_long_terms_decision_module_imports_no_shadow_module_directly(module):
    tree, is_package = _trees()[module]
    offenders = [f"{module}:{line} imports {imported}"
                 for imported, line in _imports(tree, module=module, is_package=is_package,
                                                known=frozenset(_trees()))
                 if any(_under(imported, p) for p in SHADOW_MODULES)]
    assert not offenders, "\n".join(offenders)


@pytest.mark.parametrize(("module", "prefix"),
                         list(itertools.product(LONG_TERM_DECISION, SHADOW_MODULES)))
def test_long_terms_decision_module_does_not_transitively_reach_a_shadow_module(module, prefix):
    """The transitive closure, not just the direct one -- a module one hop away (something
    `long_term` imports, which itself imports a shadow module) is the same coupling with an
    extra layer of indirection."""
    path = _reaches(_graph(), module, (prefix,))
    assert not path, f"{module} reaches {prefix} via: {' -> '.join(path)}"


def test_the_import_reader_sees_every_form_a_coupling_could_take():
    """The three forms the sibling reader misses, plus the ones it sees -- checked on a
    synthetic module placed at ``tbot.compute.long_term``, so a regression in the reader
    cannot turn the checks above into checks that can never fail."""
    source = (
        "import tbot.shadow_learning.compute.signal_desk as desk\n"
        "from tbot.shadow_learning.compute import opening_drive\n"
        "from ..shadow_learning.compute.macd_rsi import evaluate_bars\n"
        "def f():\n"
        "    from tbot.shadow_learning.strategy_space.live import x\n")
    known = frozenset(_trees())
    found = {m for m, _ in _imports(ast.parse(source), module="tbot.compute.long_term",
                                    is_package=False, known=known)}
    assert {"tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
            "tbot.shadow_learning.strategy_space.live"} <= found, found


# ----------------------------------------------------------- 2. value level (the wire)


def _dotted(expr: ast.expr) -> str | None:
    parts: list[str] = []
    while isinstance(expr, ast.Attribute):
        parts.append(expr.attr)
        expr = expr.value
    if not isinstance(expr, ast.Name):
        return None
    parts.append(expr.id)
    return ".".join(reversed(parts))


def _bindings(tree: ast.Module, *, module: str, is_package: bool,
              known: frozenset[str]) -> dict[str, str]:
    """Local name -> the fully qualified thing it was imported as, for every import in the
    module (function-level ones too)."""
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bound[alias.asname] = alias.name
                else:
                    head = alias.name.split(".")[0]
                    bound[head] = head
        elif isinstance(node, ast.ImportFrom):
            resolved = _imports(ast.Module(body=[node], type_ignores=[]), module=module,
                                is_package=is_package, known=known)
            base = resolved[0][0] if resolved else None
            if base is None:
                continue
            for alias in node.names:
                bound[alias.asname or alias.name] = f"{base}.{alias.name}"
    return bound


def _qualified(expr: ast.expr, bound: dict[str, str]) -> str | None:
    dotted = _dotted(expr)
    if dotted is None:
        return None
    head, _, rest = dotted.partition(".")
    if head not in bound:
        return None
    return bound[head] + (f".{rest}" if rest else "")


def _is_shadow_reading_name(name: str) -> bool:
    bare = name.lstrip("_")
    return any(bare == n or bare.startswith(n + "_") for n in SHADOW_READING_NAMES)


def _shadow_source(expr: ast.expr, bound: dict[str, str]) -> str | None:
    """Why `expr` carries a shadow strategy's reading, or ``None``."""
    for node in ast.walk(expr):
        if isinstance(node, ast.Attribute) and _is_shadow_reading_name(node.attr):
            return f".{node.attr} (line {node.lineno})"
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("getattr", "hasattr") and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
                and _is_shadow_reading_name(node.args[1].value)):
            return f"{node.func.id}(..., {node.args[1].value!r}) (line {node.lineno})"
        if isinstance(node, (ast.Name, ast.Attribute)):
            qualified = _qualified(node, bound)
            if qualified and any(_under(qualified, p) for p in SHADOW_MODULES):
                return f"{qualified} (line {node.lineno})"
    return None


def _scope(fn: ast.AST):
    """Every node of one function (or the module), not descending into nested functions
    or classes -- each of those is its own scope."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))


def _target_names(target: ast.expr) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [n for element in target.elts for n in _target_names(element)]
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    return []


def _is_long_terms(call: ast.Call, bound: dict[str, str]) -> bool:
    """A call into `long_term`'s decision modules, or into a function whose own name says
    it is `long_term`'s (the orchestrator's ``_long_term_intents``)."""
    qualified = _qualified(call.func, bound)
    if qualified and any(_under(qualified, m) for m in LONG_TERM_DECISION):
        return True
    dotted = _dotted(call.func)
    return dotted is not None and "long_term" in dotted.rsplit(".", 1)[-1]


def _wire_findings(tree: ast.Module, *, module: str, is_package: bool,
                   known: frozenset[str]) -> list[str]:
    bound = _bindings(tree, module=module, is_package=is_package, known=known)
    scopes = [tree, *(n for n in ast.walk(tree)
                      if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))]
    findings: list[tuple[int, str]] = []
    for scope in scopes:
        nodes = list(_scope(scope))
        assignments = [(n.targets, n.value) for n in nodes if isinstance(n, ast.Assign)]
        assignments += [([n.target], n.value) for n in nodes
                        if isinstance(n, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr))
                        and n.value is not None]
        tainted: dict[str, str] = {}

        def why(expr: ast.expr, tainted: dict[str, str] = tainted) -> str | None:
            direct = _shadow_source(expr, bound)
            if direct:
                return direct
            for node in ast.walk(expr):
                if isinstance(node, ast.Name) and node.id in tainted:
                    return f"{node.id!r}, from {tainted[node.id]}"
            return None

        changed = True
        while changed:
            changed = False
            for targets, value in assignments:
                reason = why(value)
                if reason is None:
                    continue
                for target in targets:
                    for name in _target_names(target):
                        if name not in tainted:
                            tainted[name] = reason
                            changed = True
        where = getattr(scope, "name", "<module>")
        for node in nodes:
            if not (isinstance(node, ast.Call) and _is_long_terms(node, bound)):
                continue
            for arg in [*node.args, *(k.value for k in node.keywords)]:
                reason = why(arg)
                if reason:
                    findings.append((node.lineno, f"{module}:{node.lineno} in {where}: "
                                                  f"{_dotted(node.func)}(...) is handed {reason}"))
                    break
    return [text for _, text in sorted(findings)]


def test_no_caller_hands_long_terms_decision_a_shadow_strategys_reading():
    """The real violation (plan, "The one real violation, and only one"): `long_term` buys
    in whatever direction the opening drive's own reading says, read live every cycle.
    Cutting it (plan step 2) is what makes this pass."""
    trees = _trees()
    known = frozenset(trees)
    findings = [line for name, (tree, is_package) in trees.items()
                for line in _wire_findings(tree, module=name, is_package=is_package,
                                           known=known)]
    assert not findings, (
        "long_term's real decision is handed a shadow strategy's reading:\n"
        + "\n".join(findings))


def test_the_wire_reader_flags_a_hand_off_and_ignores_shared_inputs():
    """The reader itself, on synthetic code -- so the test above still could fail after
    step 2 makes it pass. Each hand-off form must be flagged; shared market data, config
    and a plain local must not be."""
    known = frozenset(_trees())

    def findings(body: str) -> list[str]:
        source = (
            "from tbot.paper_trading.compute.long_term import direction_from_drive as lt_direction\n"
            "from tbot.paper_trading.compute.long_term import pick_contract\n"
            "from tbot.shadow_learning.compute.opening_drive import read_drive\n"
            f"def cycle(state, snapshot, config, now):\n{body}")
        return _wire_findings(ast.parse(source), module="tbot.app", is_package=False,
                              known=known)

    flagged = (
        "    lt_direction(getattr(state, 'opening_drive', None))\n",
        "    lt_direction(state.opening_drive)\n",
        "    reading = state.opening_drive\n    lt_direction(reading)\n",
        "    d = lt_direction(state._macd_rsi_state)\n    pick_contract(snapshot.quotes, d)\n",
        "    lt_direction(read_drive(now=now))\n",
        "    _long_term_intents(snapshot, drive=state.opening_drive)\n",
    )
    for body in flagged:
        assert findings(body), f"not flagged:\n{body}"

    clean = (
        "    lt_direction(snapshot)\n",
        "    pick_contract(snapshot.quotes, 'up', config=config)\n",
        "    _long_term_intents(snapshot, config=config, state=state)\n",
        "    other = state.opening_drive\n    pick_contract(snapshot.quotes, 'up')\n",
    )
    for body in clean:
        assert not findings(body), f"flagged a shared input:\n{body}"
