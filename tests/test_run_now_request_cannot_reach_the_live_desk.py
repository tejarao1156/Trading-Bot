"""A run-now click must never reach a real order or a settings write (CLAUDE.md section 3,
RUN-NOW-TRIGGER, 15 Nov 2026). ``tbot.storage.run_now_request`` records that an operator
clicked a button -- nothing else. Structural, in the pattern of
``tests/test_parameter_tuner_cannot_reach_the_live_desk.py`` and
``tests/test_shadow_auto_promotion_cannot_reach_long_term.py``: checked by reading imports
and source text, never by trusting a docstring.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

NEW_MODULE = "tbot.storage.run_now_request"

LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital",
    "tbot.money", "tbot.paper_trading.compute.long_term", "tbot.compute.decision",
    "tbot.compute.money_gate", "tbot.shadow_learning.compute.signal_desk",
    "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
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


def test_the_new_module_exists_and_is_under_tbot_storage():
    path = SRC / "storage" / "run_now_request.py"
    assert path.exists(), f"{NEW_MODULE} is not where this test expects it"


def test_no_live_order_module_imports_run_now_request_directly():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module, line in _imports(path):
            if module == NEW_MODULE or _under(module, NEW_MODULE):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_run_now_request():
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


def test_run_now_request_writes_no_settings_row_or_proposal_anywhere():
    """May only ever write to `run_now_request` itself -- never a settings row, never a
    proposal, never an order. Checked by import (the module must not import config_sync or
    parameter_tuner) and by literal SQL text."""
    path = SRC / "storage" / "run_now_request.py"
    for module, line in _imports(path):
        assert not _under(module, "tbot.storage.config_sync"), (
            f"{NEW_MODULE}:{line} imports {module}")
        assert not _under(module, "tbot.learning.parameter_tuner"), (
            f"{NEW_MODULE}:{line} imports {module}")
    text = path.read_text()
    forbidden_sql = ("UPDATE settings", "INSERT INTO settings", "DELETE FROM settings",
                     "INSERT INTO strategy_parameter_proposal",
                     "UPDATE strategy_parameter_proposal")
    offenders = [sql for sql in forbidden_sql if sql in text]
    assert not offenders, offenders


def _function_source(path: pathlib.Path, name: str) -> str:
    """The exact source text of one top-level function, by slicing between its own
    ``def`` line and the next same-indent ``def``/``@app.`` line -- good enough for this
    file's own flat, unindented function layout, never a general-purpose extractor."""
    lines = path.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"def {name}("))
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("def ") or lines[i].startswith("    @app."):
            end = i
            break
    return "\n".join(lines[start:end])


def test_resolve_run_now_request_never_imports_config_sync():
    """`_resolve_run_now_request` lives in `src/tbot/web/api.py`, which DOES import
    `config_sync` for the Apply/Reject route -- this test scopes to the one function's own
    body, confirming it never grows that capability by accident."""
    api_path = SRC / "web" / "api.py"
    body = _function_source(api_path, "_resolve_run_now_request")
    assert "config_sync" not in body
    assert "strategy_parameter_proposal" not in body
