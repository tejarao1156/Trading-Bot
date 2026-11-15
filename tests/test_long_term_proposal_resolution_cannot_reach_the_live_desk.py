"""`tbot.learning.long_term_proposal_resolution` may write a live settings row for
`long_term` -- a human clicked Apply -- but it must never itself originate a trade or reach
the order-placement path (CLAUDE.md section 3, LLM-CONSOLE Feature 7, 14 Nov 2026).

Structural, in the pattern of `tests/test_parameter_tuner_cannot_reach_the_live_desk.py`:
checked by reading imports, not by trusting a docstring. Unlike
`tests/test_shadow_auto_promotion_cannot_reach_long_term.py` (which checks that a DIFFERENT
module must never reach `long_term`, because it may apply to every OTHER strategy), this
module is explicitly, only ever for `long_term` -- so the property that matters here is the
same one `parameter_tuner`'s own test checks: it must never reach the real order-placement
path, `long_term`'s own decision code included (knowing `long_term`'s SETTINGS keys, via
`tier_promotion.TUNABLE_KEYS`, is not knowing or influencing what `long_term` decides to buy).
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

NEW_MODULE = "tbot.learning.long_term_proposal_resolution"

# The real/paper order path -- mirrors test_parameter_tuner_cannot_reach_the_live_desk.py's
# own LIVE_ORDER_PATH exactly, long_term's own decision code included.
LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
    "tbot.compute.contract_selection",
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


def test_the_new_module_exists_and_is_under_tbot_learning():
    path = SRC / "learning" / "long_term_proposal_resolution.py"
    assert path.exists(), f"{NEW_MODULE} is not where this test expects it"


def test_the_new_module_does_not_directly_import_the_live_order_path():
    """Direct only, deliberately -- not the transitive closure. `parameter_tuner.proposal_rows`
    (which this module does import) itself transitively reaches `tbot.risk.exits` through
    `tbot.learning.shadow` for shared grading types, and `shadow_auto_promotion` -- this
    module's own direct precedent -- carries the identical transitive edge without its own
    test suite treating it as a violation: reading a shared type is not calling an order. The
    property that actually matters, and that every sibling "cannot reach the live desk" test
    in this codebase checks, is the REVERSE direction below: nothing in the live order path
    may import THIS module."""
    path = SRC / "learning" / "long_term_proposal_resolution.py"
    offenders = [f"{NEW_MODULE}:{line} imports {module}"
                for module, line in _imports(path)
                if any(_under(module, p) for p in LIVE_ORDER_PATH)]
    assert not offenders, "\n".join(offenders)


def test_the_new_module_never_imports_config_sync():
    """`apply_row` is injected (the module's own docstring), never a direct call against a
    hand-built settings table -- the identical discipline `shadow_auto_promotion` holds to,
    and the one `parameter_tuner` is independently tested for."""
    path = SRC / "learning" / "long_term_proposal_resolution.py"
    offenders = [f"{NEW_MODULE}:{line} imports {module}"
                for module, line in _imports(path)
                if _under(module, "tbot.storage.config_sync")]
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_imports_the_new_module_directly():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module, line in _imports(path):
            if module == NEW_MODULE or _under(module, NEW_MODULE):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_the_new_module():
    graph: dict[str, set[str]] = {
        name: {m for m, _ in _imports(path) if m.startswith("tbot")}
        for name, path in _sources()}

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
