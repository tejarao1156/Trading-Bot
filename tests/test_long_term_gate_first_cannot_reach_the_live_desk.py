"""The gate-first SHADOW must never reach an order, a settings write or a learner (CLAUDE.md sections 3, 4, 5;
LONG-TERM-GATE-FIRST-SHADOW, wave 3). Structural, in the pattern of
``tests/test_long_term_giveback_shadow_cannot_reach_the_live_desk.py``: read from the parse tree.

Two modules: the pure one (``tbot.paper_trading.risk.long_term_gate_first``: the record's dataclasses and the
walk) and the writer (``tbot.paper_trading.learning.long_term_gate_first``). Which modules of the live desk may
import them is closed: the engine (the one call) and the application (the proposer's carrier and the recorder).
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
PURE = "tbot.paper_trading.risk.long_term_gate_first"
WRITER = "tbot.paper_trading.learning.long_term_gate_first"
PURE_PATH = SRC / "paper_trading" / "risk" / "long_term_gate_first.py"
WRITER_PATH = SRC / "paper_trading" / "learning" / "long_term_gate_first.py"

LIVE_ORDER_OR_SETTINGS_PATH = (
    "tbot.broker", "tbot.capital", "tbot.money", "tbot.storage.config_sync", "tbot.storage.config_table",
    "tbot.risk", "tbot.paper_trading.compute", "tbot.paper_trading.risk.long_term_exits", "tbot.compute",
    "tbot.shadow_learning", "tbot.engine", "tbot.app", "tbot.learning", "tbot.llm",
    # `tbot.learning` covered these two by their old parent package; the guard of the module move
    # (test_a_boundary_test_kept_guarding_a_module_path_after_the_module_moved) wants the new paths named
    "tbot.paper_trading.learning.long_term_giveback_shadow", "tbot.paper_trading.learning.long_term_trend_shadow",
)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imports(path: pathlib.Path) -> set[str]:
    """Every module a file imports, as an ABSOLUTE dotted name: a relative import is resolved against the
    file's own package (and `from . import x` names the submodule `x`), so it cannot hide what it reaches."""
    parts = _module_name(path).split(".")
    package = parts if path.name == "__init__.py" else parts[:-1]
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[:len(package) - (node.level - 1)]
                module = ".".join([*base, *([node.module] if node.module else [])])
            else:
                module = node.module or ""
            if module:
                out.add(module)
                out.update(f"{module}.{alias.name}" for alias in node.names)
    return out


def test_the_pure_module_imports_nothing_of_tbot_at_all():
    """It is stdlib only: it can reach nothing, because it imports nothing."""
    assert not {m for m in _imports(PURE_PATH) if m.startswith("tbot")}, _imports(PURE_PATH)


def test_the_writer_imports_only_the_pure_module_of_tbot():
    tbot = {m for m in _imports(WRITER_PATH) if m.startswith("tbot")}
    assert tbot and all(_under(m, PURE) for m in tbot), tbot
    assert not [m for m in tbot if any(_under(m, p) for p in LIVE_ORDER_OR_SETTINGS_PATH)]


def test_only_the_engine_and_the_application_import_the_gate_first_modules():
    allowed_pure = {"tbot.engine", "tbot.app", WRITER}
    allowed_writer = {"tbot.app"}
    for path in sorted(SRC.rglob("*.py")):
        name = _module_name(path)
        if name in (PURE, WRITER):
            continue
        imported = _imports(path)
        if any(_under(m, PURE) for m in imported):
            assert name in allowed_pure, f"{name} imports the gate-first pure module"
        if any(_under(m, WRITER) for m in imported):
            assert name in allowed_writer, f"{name} imports the gate-first writer"


def test_a_learner_read_the_gate_first_table():
    """Record only. The table is read by the end-of-day review (a script, `research/`), and by nothing that
    could feed a decision or a learner: not the live desk, the learning packages, the model layer, the
    risk rules, the compute packages or the web layer."""
    import re

    pattern = re.compile(r"(?<![A-Za-z_])long_term_gate_first(?![A-Za-z_])")   # the TABLE and the module, not the key
    forbidden = ("learning", "llm", "shadow_learning", "compute", "risk", "web", "broker",
                 "paper_trading/compute", "paper_trading/learning", "paper_trading/risk", "paper_trading/storage",
                 "paper_trading/web")
    mentions = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC)
        if path in (PURE_PATH, WRITER_PATH):
            continue
        covered = any(rel.as_posix() == d or rel.as_posix().startswith(d + "/") for d in forbidden)
        if covered and pattern.search(path.read_text()):
            mentions.append(str(rel))
    # the pure module's package (`paper_trading/risk`) holds the module itself and nothing else may name it
    # except the engine (a top-level file, checked in the import test above)
    assert not mentions, f"these modules name the gate-first record: {mentions}"


def test_nothing_the_shadow_builds_reaches_a_submit_or_an_order_object():
    for path in (PURE_PATH, WRITER_PATH):
        text = path.read_text()
        for needle in ("broker", ".submit(", "OrderIntent(", "OrderType"):
            assert needle not in text.replace("tbot.paper_trading", ""), f"{path.name} mentions {needle}"
