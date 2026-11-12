"""A model-proposed Strategy Lab book must never reach a real order (CLAUDE.md
section 3, the shadow-only override of 6 Nov 2026).

``tbot.shadow_learning.learning.model_proposed_books`` lets a model write a book's declarative rules
(dte band, cost cap, hold hours, target fraction, which signal, which gate profile),
the same shape as the 24 hand-authored books in ``tbot.shadow_learning.research.lab.BOOKS``. The
override is "the model writes rules", never "the model places or sizes an order" --
so this module, and any object it produces, must stay unreachable from the real/paper
order path. Structural, in the pattern of ``tests/test_model_layer_import_boundary.py``:
checked by reading imports, not by trusting a docstring.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

NEW_MODULE = "tbot.shadow_learning.learning.model_proposed_books"

# The real/paper order path. A module here reaching the new module would mean a
# model-proposed book's values could influence an actual fill, not just a lab one.
LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive",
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


def test_the_new_module_exists_and_is_under_tbot_shadow_learning():
    path = SRC / "shadow_learning" / "learning" / "model_proposed_books.py"
    assert path.exists(), f"{NEW_MODULE} is not where this test expects it"


def test_no_live_order_module_imports_model_proposed_books_directly():
    """Direct imports only -- the same first check
    ``test_a_trading_module_imported_the_model_layer`` makes for the model layer
    itself, applied here to this new, narrower surface."""
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module, line in _imports(path):
            if module == NEW_MODULE or _under(module, NEW_MODULE):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_model_proposed_books():
    """The transitive closure, not just the direct one -- a module one hop away
    (e.g. something ``tbot.risk`` imports, which itself imports the new module)
    would be the same defect wearing an extra layer of indirection."""
    graph: dict[str, set[str]] = {}
    for name, path in _sources():
        graph[name] = {m for m, _ in _imports(path) if m.startswith("tbot")}

    def reaches(start: str, target: str) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in graph.get(cur, ()):
                if nxt == target or _under(nxt, target):
                    return True
                stack.append(nxt)
        return False

    offenders = [name for name, _ in _sources()
                if any(_under(name, p) for p in LIVE_ORDER_PATH)
                and reaches(name, NEW_MODULE)]
    assert not offenders, offenders


def test_model_proposed_books_imports_no_part_of_the_model_layer():
    """The forward direction: this module must not import ``tbot.llm`` or
    ``tbot.agents`` either -- it takes plain values from whatever already
    extracted them from a model's typed answer, never a model-layer type
    itself (mirrors ``test_a_model_view_fed_the_calibrator``'s check, scoped to
    this one file so this test fails even if that broader one is ever loosened)."""
    path = SRC / "shadow_learning" / "learning" / "model_proposed_books.py"
    for module, line in _imports(path):
        assert not (_under(module, "tbot.llm") or _under(module, "tbot.agents")), (
            f"{NEW_MODULE}:{line} imports {module}")


def test_book_spec_produced_here_is_the_same_type_the_hand_authored_books_use():
    """The model-authored path and the hand-authored one must produce the
    identical type, or "the model writes rules, the engine computes results"
    (BookSpec's own docstring) is not actually true of this path."""
    from tbot.shadow_learning.learning.model_proposed_books import BookProposal, validate_proposal
    from tbot.shadow_learning.research.lab import BOOKS, BookSpec

    proposal = BookProposal(
        book_id="model_test_book", name="test", dte_min=5, dte_max=10,
        max_cost_per_contract=500.0, max_hold_hours=3.0, target_fraction=0.30,
        signal="momentum", gates="live", hypothesis="a test hypothesis")
    result = validate_proposal(proposal)
    assert isinstance(result, BookSpec)
    assert type(result) is type(BOOKS[0])
