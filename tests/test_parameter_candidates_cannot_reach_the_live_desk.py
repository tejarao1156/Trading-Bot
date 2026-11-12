"""A parameter candidate's test fire must never reach a real order (CLAUDE.md section 3,
TRADE-LEARNING-LOOP Phase 4, 8 Nov 2026).

``tbot.learning.parameter_candidates`` builds a SECOND, counterfactual copy of a strategy's
own decision to test a parameter-tuner proposal against real market data -- zero risk, never
applied, recorded to its own table. The design is "test, never apply", exactly the same
structural guarantee ``tbot.learning.parameter_tuner`` already has
(``tests/test_parameter_tuner_cannot_reach_the_live_desk.py``, whose exact pattern this file
mirrors): no function in this module writes a live settings row, and nothing in the real/paper
order path may import it.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

NEW_MODULE = "tbot.learning.parameter_candidates"

# The real/paper order path. A module here reaching the new module would mean a candidate's
# test fire could influence an actual fill, not just a reviewable dashboard row.
LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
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


def test_the_new_module_exists_and_is_under_tbot_learning():
    path = SRC / "learning" / "parameter_candidates.py"
    assert path.exists(), f"{NEW_MODULE} is not where this test expects it"


def test_no_live_order_module_imports_parameter_candidates_directly():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module, line in _imports(path):
            if module == NEW_MODULE or _under(module, NEW_MODULE):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_parameter_candidates():
    """The transitive closure, not just the direct one -- a module one hop away (e.g.
    something `tbot.risk` imports, which itself imports the new module) would be the same
    defect wearing an extra layer of indirection."""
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


def test_parameter_candidates_writes_no_settings_row_anywhere():
    """The module may only ever write to `strategy_parameter_candidate` -- never to the
    settings table a live strategy actually reads its tunable key from. Checked two ways,
    neither trusting the docstring's claim alone: it must not IMPORT the settings-write
    module, and its own source text must contain no literal write to the `settings` table
    (a docstring mentioning `config_sync` in prose -- describing how a HUMAN applies an
    override elsewhere -- is not an offence; an actual import or a literal SQL write is)."""
    path = SRC / "learning" / "parameter_candidates.py"
    for module, line in _imports(path):
        assert not _under(module, "tbot.storage.config_sync"), (
            f"{NEW_MODULE}:{line} imports {module}")
    text = path.read_text()
    forbidden_sql = ("UPDATE settings", "INSERT INTO settings", "DELETE FROM settings")
    offenders = [sql for sql in forbidden_sql if sql in text]
    assert not offenders, offenders
