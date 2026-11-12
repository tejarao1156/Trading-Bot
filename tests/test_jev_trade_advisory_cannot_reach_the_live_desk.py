"""Jev's trade-advisory opinion must never reach a real order (CLAUDE.md
section 3; the operator's 8 Nov 2026 ask -- see
``tbot.llm.jev_trade_inputs``'s docstring for his own words).

``tbot.llm.jev_trade_inputs``/``jev_trade_view``/``jev_trade_board`` let the
sidecar read an already-produced candidate from a real proposer, ask Jev a
closed question about it, and log the answer. The ask is "logged only, never
gating" -- so this module, and any object it produces, must stay unreachable
from the real/paper order path. Structural, in the pattern of
``tests/test_model_layer_import_boundary.py``,
``tests/test_model_proposed_books_cannot_reach_the_live_desk.py`` and
``tests/test_parameter_candidates_cannot_reach_the_live_desk.py`` (whose exact
pattern this file mirrors): checked by reading imports from the real AST, not
by trusting a docstring.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

NEW_MODULES = (
    "tbot.llm.jev_trade_inputs",
    "tbot.llm.jev_trade_view",
    "tbot.llm.jev_trade_board",
)

# The real/paper order path. A module here reaching a new module above would mean
# the trade-advisory feature's reads or its board could influence an actual fill,
# not just a reviewable dashboard row. Includes tbot.shadow_learning.strategy_space beside the
# modules the two sibling tests of this pattern already name, because it is one
# of the four real proposers this feature itself was asked to cover and places
# real paper orders of its own (STRATEGY-SPACE, CLAUDE.md section 4).
LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
    "tbot.shadow_learning.strategy_space",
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


def test_the_three_new_modules_exist_where_expected():
    for name in ("jev_trade_inputs", "jev_trade_view", "jev_trade_board"):
        path = SRC / "llm" / f"{name}.py"
        assert path.exists(), f"tbot.llm.{name} is not where this test expects it"


def test_no_live_order_module_imports_a_trade_advisory_module_directly():
    """Direct imports only -- the same first check the model-proposed-books and
    parameter-candidates siblings of this test make for their own new surface."""
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module, line in _imports(path):
            if any(module == new or _under(module, new) for new in NEW_MODULES):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_a_trade_advisory_module():
    """The transitive closure, not just the direct one -- a module one hop away
    (e.g. something tbot.risk imports, which itself imports a new module) would
    be the same defect wearing an extra layer of indirection."""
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

    offenders = [f"{name} -> {new}" for name, _ in _sources()
                if any(_under(name, p) for p in LIVE_ORDER_PATH)
                for new in NEW_MODULES if reaches(name, new)]
    assert not offenders, offenders


def test_the_trade_advisory_modules_write_no_settings_or_ledger_row():
    """Read-only by construction: no literal SQL write and no import of the
    settings-write path (tbot.storage.config_sync), mirroring
    tests/test_parameter_candidates_cannot_reach_the_live_desk.py's own
    ``test_parameter_candidates_writes_no_settings_row_anywhere``."""
    offenders = []
    forbidden_sql = ("INSERT INTO", "UPDATE ", "DELETE FROM", "INSERT OR")
    for new in NEW_MODULES:
        path = SRC / "llm" / f"{new.rsplit('.', 1)[-1]}.py"
        text = path.read_text()
        for module, line in _imports(path):
            if _under(module, "tbot.storage.config_sync"):
                offenders.append(f"{new}:{line} imports {module}")
        for sql in forbidden_sql:
            if sql in text:
                offenders.append(f"{new}: contains the literal {sql!r}")
    assert not offenders, offenders


def test_the_candidate_type_has_no_field_for_a_price_a_size_or_a_contract():
    """The same check CLAUDE.md section 3 demands of every model-answer type in
    this codebase, applied to the new one: there is nowhere in it to write a
    price, a size, a limit or a contract."""
    from tbot.learning.reading_prior import tradeable_field_names
    from tbot.llm.jev_trade_view import TradeCandidateIn

    assert tradeable_field_names(TradeCandidateIn) == ()


def test_the_panel_answer_type_has_no_field_for_a_price_a_size_or_a_contract():
    """TRADE-ADVISORY-PANEL, 9 Nov 2026: the panel path's own per-model answer
    type (``PanelAnswer`` -- verdict and conviction, both closed enums) gets
    the exact same introspection check as the single-opinion version's
    ``TradeCandidateIn`` above, rather than being trusted because it lives in
    an already-covered module."""
    from tbot.learning.reading_prior import tradeable_field_names
    from tbot.llm.jev_trade_view import PanelAnswer

    assert tradeable_field_names(PanelAnswer) == ()


def test_the_panel_aggregate_verdict_is_never_a_live_order_module_import():
    """``PanelVerdict`` (the panel's own aggregate state) is defined in one of
    the three covered modules, so the transitive-closure check above already
    covers it; this names that fact explicitly rather than leaving it
    implicit, the same way the candidate-type test above does for
    ``TradeCandidateIn``."""
    from tbot.llm.jev_trade_view import PanelVerdict

    assert PanelVerdict.__module__ == "tbot.llm.jev_trade_view"
