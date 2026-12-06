"""The all-trades view can read the record and can do nothing else (item 17, 18 Nov 2026).

CLAUDE.md section 7: "An interface that can act on the bot is a second path to trading that
bypasses the risk engine." The view reads the ledger on the dashboard's private read-only
connection and serves what it read. Two properties keep it that way, checked from the source:

* nothing on the order path imports it -- only the dashboard's own route does;
* its own source has no way to write: no `INSERT`, `UPDATE`, `DELETE`, `REPLACE`, `DROP`,
  `ALTER` or `CREATE` in any SQL string, no `commit`, `rollback`, `executescript` or
  `executemany`, no `write_lock`, and every statement it executes is a `SELECT`.

Not "its import closure has no live module": it imports `tbot.storage.roundtrips`' types through
the paper trips' shape and `tbot.learning.*`, and those import `tbot.risk`. The closure of any
read module reaches the risk layer; that is why the direction of the import is what is checked.
Mirrors `tests/test_parameter_tuner_cannot_reach_the_live_desk.py`, read from the real AST.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
VIEW = SRC / "web" / "trades_view.py"
MODULE = "tbot.web.trades_view"

ALLOWED_IMPORTERS = {"src/tbot/web/api.py"}
"""The one module that serves the view: the dashboard's own route."""

LIVE_DESK = ("src/tbot/engine.py", "src/tbot/app.py")
LIVE_DESK_PACKAGES = ("src/tbot/broker/", "src/tbot/risk/", "src/tbot/paper_trading/",
                      "src/tbot/shadow_learning/compute/")

WRITE_SQL = re.compile(r"\b(INSERT INTO|UPDATE \w+ SET|DELETE FROM|REPLACE INTO|DROP |ALTER |"
                      r"CREATE |PRAGMA )")
WRITE_CALLS = {"commit", "rollback", "executescript", "executemany", "write_lock"}


def _imports_view(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name == MODULE for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == MODULE:
                return True
            if mod == "tbot.web" and any(a.name == "trades_view" for a in node.names):
                return True
    return False


def importers() -> set[str]:
    return {str(p.relative_to(ROOT)) for p in SRC.rglob("*.py")
            if p != VIEW and _imports_view(p)}


def _docstrings(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                ids.add(id(body[0].value))
    return ids


def write_ways(source: str) -> list[str]:
    """Every way the source could write, or execute something that is not a SELECT."""
    tree = ast.parse(source)
    skip = _docstrings(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            text = node.value
            if WRITE_SQL.search(text):
                found.append(f"SQL that writes: {text[:50]!r}")
            if " FROM " in text and not text.lstrip().upper().startswith("SELECT"):
                found.append(f"SQL that is not a SELECT: {text[:50]!r}")
        if isinstance(node, ast.Attribute) and node.attr in WRITE_CALLS:
            found.append(f"attribute {node.attr}")
        if isinstance(node, ast.Name) and node.id in WRITE_CALLS:
            found.append(f"name {node.id}")
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "execute" and node.args):
            first = node.args[0]
            head = (first.value if isinstance(first, ast.Constant) and isinstance(first.value, str)
                    else first.values[0].value if isinstance(first, ast.JoinedStr) and first.values
                    and isinstance(first.values[0], ast.Constant) else None)
            if head is not None and not head.lstrip().upper().startswith("SELECT"):
                found.append(f"execute of a non-SELECT: {head[:40]!r}")
    return found


def test_all_trades_view_cannot_reach_the_live_desk():
    got = importers()
    assert got <= ALLOWED_IMPORTERS, f"something besides the dashboard route imports the view: {got}"
    assert got == ALLOWED_IMPORTERS, "the route that serves the view no longer imports it"
    for path in LIVE_DESK:
        assert path not in got, path
    for path in got:
        assert not path.startswith(LIVE_DESK_PACKAGES), path


def test_the_all_trades_view_has_no_way_to_write():
    assert write_ways(VIEW.read_text(encoding="utf-8")) == []


def test_the_guard_notices_each_way_the_view_could_write():
    """A guard that has never been seen to fail is a guard nobody knows works."""
    clean = VIEW.read_text(encoding="utf-8")
    mutations = {
        "an insert": clean + '\n_X = "INSERT INTO shadow_prediction (id) VALUES (1)"\n',
        "an update": clean + '\n_X = "UPDATE shadow_prediction SET resolved = 1"\n',
        "a delete": clean + '\n_X = "DELETE FROM rejection"\n',
        "a commit": clean + "\n\ndef _x(ro):\n    ro.commit()\n",
        "an executescript": clean + "\n\ndef _x(ro):\n    ro.executescript('')\n",
        "the write lock": clean + "\n\ndef _x():\n    with write_lock():\n        pass\n",
        "a non-select execute": clean + "\n\ndef _x(ro):\n    ro.execute('VACUUM')\n",
        "a pragma": clean + '\n_X = "PRAGMA journal_mode = WAL"\n',
    }
    for what, source in mutations.items():
        assert write_ways(source), f"the guard did not notice {what}"


def test_the_importer_scan_notices_an_importer_on_the_order_path(tmp_path):
    """The direction check reads imports from the real AST: both spellings are found."""
    for text in ("from tbot.web import trades_view\n", "from tbot.web.trades_view import build\n",
                 "import tbot.web.trades_view\n"):
        probe = tmp_path / "probe.py"
        probe.write_text(text, encoding="utf-8")
        assert _imports_view(probe), text
    probe.write_text("from tbot.web import api\n", encoding="utf-8")
    assert not _imports_view(probe)
