"""The Webull bar modules can read bars and record them, and can do nothing else.

CLAUDE.md, the model boundary and the safety rule for this group: nothing built
from Webull DATA keys may be able to trade. The bar book, the aggregator, the
recorder and the measurement script therefore must not import an order path,
the Webull SDK, or even the reader's own module (the book is built against a
Protocol and joined to the reader by a test, not by a shared file).

Two independent checks per module, because each catches what the other misses:

* the **import statements**, read as an AST, each spelt out as a dotted name
  (``from tbot.data import webull_quotes`` becomes ``tbot.data.webull_quotes``,
  which a check on the module part alone would read as the harmless
  ``tbot.data``);
* the **import closure** of a fresh interpreter, which sees an import made
  three modules down that no statement in the file shows.
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

_COMMON = ("__future__", "datetime", "logging", "math", "threading", "dataclasses",
           "typing", "collections", "hashlib", "os", "pathlib",
           "tbot.data.bars", "tbot.market_calendar")
ALLOWED: dict[str, tuple[str, ...]] = {
    "src/tbot/data/bar_aggregate.py": _COMMON,
    "src/tbot/data/webull_bars.py": (*_COMMON, "tbot.data.bar_aggregate",
                                     "tbot.storage.bar_book"),
    "src/tbot/storage/bar_book.py": (*_COMMON, "json"),
    "scripts/measure_webull_bars.py": (*_COMMON, "argparse", "json", "re", "sqlite3",
                                       "sys", "tbot.compute.regime",
                                       "tbot.data.bar_aggregate", "tbot.storage.bar_book"),
}
FORBIDDEN_FRAGMENTS = ("webull_quotes", "webull_chain", "webull.trade", "TradeClient",
                       "tbot.broker")
MODULES = {
    "src/tbot/data/bar_aggregate.py": "tbot.data.bar_aggregate",
    "src/tbot/data/webull_bars.py": "tbot.data.webull_bars",
    "src/tbot/storage/bar_book.py": "tbot.storage.bar_book",
}


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = ("." * node.level) + (node.module or "")
            out += [f"{base}.{a.name}" for a in node.names]
    return out


def _allowed(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == p or name.startswith(p + ".") for p in prefixes)


@pytest.mark.parametrize("rel", sorted(ALLOWED))
def test_the_bar_book_reached_past_its_own_contract(rel):
    names = _imports(ROOT / rel)
    assert names, rel
    strays = [n for n in names if not _allowed(n, ALLOWED[rel])]
    assert strays == [], (rel, strays)
    banned = [n for n in names if n.split(".")[0] == "webull"
              or any(f in n for f in FORBIDDEN_FRAGMENTS)]
    assert banned == [], (rel, banned)


@pytest.mark.parametrize("rel", sorted(ALLOWED))
def test_a_bar_module_named_an_order_call_or_a_trade_client(rel):
    """No name that places, cancels or previews an order appears in the source,
    whether or not it is imported (an attribute reached off another object)."""
    tree = ast.parse((ROOT / rel).read_text())
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.name for n in ast.walk(tree)
              if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))}
    hit = sorted(x for x in names if x in {
        "TradeClient", "place_order", "cancel_order", "replace_order",
        "preview_order", "submit_order", "OrderApi", "TradeApi"})
    assert hit == [], (rel, hit)


_PROBE = """
import importlib.util, json, sys
kind, target, src = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, src)
sys.meta_path[:] = [f for f in sys.meta_path if "editable" not in type(f).__module__
                    and "editable" not in getattr(f, "__name__", "")]
if kind == "module":
    importlib.import_module(target)
else:
    spec = importlib.util.spec_from_file_location("probe_script", target)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
bad = sorted(m for m in sys.modules
             if m.split(".")[0] == "webull"
             or m.startswith(("tbot.broker", "tbot.data.webull_quotes",
                              "tbot.data.webull_chain")))
print(json.dumps(bad))
"""


def _closure(kind: str, target: str) -> list[str]:
    done = subprocess.run([sys.executable, "-c", _PROBE, kind, target, str(SRC)],
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("rel,dotted", sorted(MODULES.items()))
def test_importing_a_bar_module_loaded_an_order_path(rel, dotted):
    assert _closure("module", dotted) == [], rel


def test_importing_the_measure_script_loaded_an_order_path():
    assert _closure("script", str(ROOT / "scripts" / "measure_webull_bars.py")) == []
