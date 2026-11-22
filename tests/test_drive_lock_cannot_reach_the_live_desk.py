"""DRIVE-LOCK (21 Nov 2026) can only REFUSE: its code reaches no order, no broker, no risk rule, no settings write.

``tbot.learning.earned`` (the hold) and ``tbot.learning.drive_lock_boot`` (the boot line) import neither the engine,
the broker, the risk layer nor the settings table, directly or through any module they import. Structural,
mirroring ``tests/test_drive_earn_back_cannot_reach_the_live_desk.py``'s import-closure pattern.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
MODULES = {"tbot.learning.earned": SRC / "learning" / "earned.py",
           "tbot.learning.drive_lock_boot": SRC / "learning" / "drive_lock_boot.py"}
FORBIDDEN = (
    "tbot.broker", "tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.capital", "tbot.money",
    "tbot.storage.config_sync", "tbot.storage.config_table", "tbot.compute.decision",
    "tbot.shadow_learning.compute", "tbot.app",
)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _imports(path: pathlib.Path) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module)
    return {m for m in out if m.startswith("tbot")}


def _path_of(module: str) -> pathlib.Path | None:
    base = SRC.parent / pathlib.Path(*module.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.exists():
            return candidate
    return None


def _closure(start: str) -> dict[str, list[str]]:
    """module -> the chain that reaches it from ``start``."""
    seen: dict[str, list[str]] = {start: [start]}
    stack = [start]
    while stack:
        mod = stack.pop()
        path = _path_of(mod)
        if path is None:
            continue
        for dep in _imports(path):
            if dep not in seen:
                seen[dep] = [*seen[mod], dep]
                stack.append(dep)
    return seen


def test_the_new_module_exists():
    assert MODULES["tbot.learning.drive_lock_boot"].exists(), "drive_lock_boot.py is not built"


def test_the_drive_lock_reaches_no_order_or_settings_path():
    for name, path in MODULES.items():
        reached = _closure(name)
        bad = {m: chain for m, chain in reached.items() if any(_under(m, p) for p in FORBIDDEN)}
        assert not bad, f"{name} reaches the live desk: {bad}"
        assert path.exists()


def test_the_drive_lock_writes_no_file_and_no_sql():
    for path in MODULES.values():
        text = path.read_text(encoding="utf-8")
        for forbidden in ("open(", ".write_text(", ".execute(", "sqlite3", "os.replace", "tempfile"):
            assert forbidden not in text, f"{path.name} contains {forbidden!r}"
