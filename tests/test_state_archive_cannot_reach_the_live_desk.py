"""LEARNING-ARCHIVE (22 Nov 2026) can only COPY files: its code reaches no order, no broker, no risk rule, no settings write, no
ledger write, no model, no network, and never the home folder.

``tbot.ops.state_archive`` and ``tbot.learning.state_archive_boot`` import neither the engine, the broker, the risk layer, the settings
table, the storage layer, the app, the model layer nor the web layer, directly or through any module they import (the CLI's two lazy
imports, ``tbot.config`` and ``tbot.ops.instance_lock``, are leaf modules and are counted). The model sidecar does not import the
archive. Structural, in the pattern of ``tests/test_drive_lock_cannot_reach_the_live_desk.py``.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
MODULES = {"tbot.ops.state_archive": SRC / "ops" / "state_archive.py",
           "tbot.learning.state_archive_boot": SRC / "learning" / "state_archive_boot.py"}
FORBIDDEN = (
    "tbot.broker", "tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.shadow_learning", "tbot.capital", "tbot.money",
    "tbot.storage", "tbot.compute.decision", "tbot.app", "tbot.llm", "tbot.agents", "tbot.web", "tbot.data", "tbot.research",
    "tbot.learning",
)
NETWORK = ("socket", "http", "urllib", "requests", "httpx", "ssl", "smtplib", "subprocess", "psycopg", "psycopg2")


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _imports(path: pathlib.Path) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module)
    return out


def _path_of(module: str) -> pathlib.Path | None:
    base = SRC.parent / pathlib.Path(*module.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.exists():
            return candidate
    return None


def _closure(start: str) -> dict[str, list[str]]:
    seen: dict[str, list[str]] = {start: [start]}
    stack = [start]
    while stack:
        mod = stack.pop()
        path = _path_of(mod)
        if path is None:
            continue
        for dep in _imports(path):
            if dep.startswith("tbot") and dep not in seen:
                seen[dep] = [*seen[mod], dep]
                stack.append(dep)
    return seen


def test_the_new_modules_exist():
    for path in MODULES.values():
        assert path.exists(), f"{path} is not built"


def test_the_archive_reaches_no_order_settings_storage_or_model_path():
    for name in MODULES:
        reached = _closure(name)
        bad = {m: chain for m, chain in reached.items() if m != name and any(_under(m, p) for p in FORBIDDEN)}
        assert not bad, f"{name} reaches the live desk: {bad}"


def test_the_archive_imports_only_what_it_says():
    allowed = {"tbot.compute.timeto", "tbot.market_calendar", "tbot.config", "tbot.ops.instance_lock"}
    got = {m for m in _imports(MODULES["tbot.ops.state_archive"]) if m.startswith("tbot")}
    assert got == allowed, got
    assert not {m for m in _imports(MODULES["tbot.learning.state_archive_boot"]) if m.startswith("tbot")}


def test_the_archive_reaches_no_network_and_starts_no_process():
    for path in MODULES.values():
        for each in _imports(path):
            assert each.split(".")[0] not in NETWORK, f"{path.name} imports {each}"


def test_the_archive_runs_no_sql_but_a_read_and_two_pragmas():
    """The only SQL is the backup of a SQLite file (opened ``mode=ro``, ``query_only``) and an integrity check on the COPY."""
    tree = ast.parse(MODULES["tbot.ops.state_archive"].read_text(encoding="utf-8"))
    sql: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("execute", "executescript", "executemany"):
            sql.append(ast.unparse(node.args[0]) if node.args else "")
    assert sql, "the module reads SQLite files through the backup API and checks the copy"
    assert all(s.strip("'\"").upper().startswith("PRAGMA") for s in sql), sql
    text = MODULES["tbot.ops.state_archive"].read_text(encoding="utf-8")
    assert "mode=ro" in text and "query_only" in text
    for word in ("INSERT ", "UPDATE ", "DELETE FROM", "ATTACH ", "DROP ", "CREATE TABLE", "VACUUM"):
        assert word not in text, f"the archive's source names {word!r}"


def test_an_archive_with_no_data_dir_fell_back_to_the_real_home():
    """N5 (21 Nov 2026): a module that fell back to the live folder put a file there from a test. The archive path comes from
    ``data_dir`` only: no ``.trading-bot`` literal, no ``Path.home``, no ``expanduser``, in either module."""
    for path in MODULES.values():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert ".trading-bot" not in node.value, f"{path.name} names the live folder: {node.value[:60]!r}"
            if isinstance(node, ast.Attribute):
                assert node.attr not in ("home", "expanduser"), f"{path.name} reads the home folder (line {node.lineno})"
    app_text = (SRC / "app.py").read_text(encoding="utf-8")
    block = app_text[app_text.index("def _make_state_archive("):][:1800]
    assert 'config["data_dir"]' in block and "Path.home" not in block and "expanduser" not in block


def test_the_model_sidecar_imported_the_archive():
    """D12 (25 Nov 2026): the model layer, the sidecar included, is gone, so nothing in it can name the archive.
    The folder staying away is pinned by ``tests/test_the_model_layer_is_gone.py``; this keeps the old name."""
    assert not (SRC / "llm").exists()


def test_the_loop_imports_nothing_of_the_archive():
    """The loop holds a duck-typed ``archive``: it must not reach anything it did not reach before."""
    imported = {m for m in _imports(SRC / "learning" / "loop.py") if m.startswith("tbot")}
    assert not [m for m in imported if "state_archive" in m or m.startswith("tbot.ops")], imported


def test_the_archive_module_reached_the_order_path():
    """Only these modules import it: the application (the writer), its boot line, and the CLI entry."""
    holders = sorted(p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py")
                     if p.name != "state_archive.py" and "tbot.ops.state_archive" in _imports(p))
    assert holders == ["app.py"], holders
