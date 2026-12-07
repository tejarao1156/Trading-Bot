"""A module moved, and the tests that guard it kept checking the path it left (segregation
Group F, 11 Nov 2026: ``long_term``'s own files moved under ``tbot.paper_trading``).

The "cannot reach the live desk" tests do not import the modules they guard. They hold the
module path as a STRING (``LIVE_ORDER_PATH = ("tbot.engine", "tbot.risk", ...)``) and read
the import graph with ``ast``. A string that names a module which no longer exists matches
nothing, so the check can never fail again, and the test stays green while it protects
nothing. Two forms of that defect, both checked here:

1. A string that names the OLD path (``"tbot.compute.long_term"``): an exact or prefix
   match on a module that is gone.
2. A string that named the module's old PARENT package (``"tbot.risk"``) and so covered it
   without naming it. After the move ``tbot.risk`` no longer contains ``long_term_exits``,
   so the same tuple silently stops covering it. The tuple must now also name a prefix of
   the new path (``"tbot.paper_trading.risk"``).

A source file or a test that still imports, patches or reads the old path is the same
defect in a louder form, and is checked too.
"""
from __future__ import annotations

import ast
import functools
import importlib.util
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
THIS = pathlib.Path(__file__).resolve()

# old dotted path -> new dotted path. The six files the plan names as long_term's own
# (docs/SEGREGATION-PLAN-2026-11-11.md, "The exact 6 long_term-only files").
MOVED = {
    "tbot.storage.long_term_log": "tbot.paper_trading.storage.long_term_log",
    "tbot.web.long_term_view": "tbot.paper_trading.web.long_term_view",
    "tbot.learning.long_term_giveback_shadow":
        "tbot.paper_trading.learning.long_term_giveback_shadow",
    "tbot.learning.long_term_trend_shadow": "tbot.paper_trading.learning.long_term_trend_shadow",
    "tbot.risk.long_term_exits": "tbot.paper_trading.risk.long_term_exits",
    "tbot.compute.long_term": "tbot.paper_trading.compute.long_term",
}

# long_term's own files BORN under tbot.paper_trading after the move (no old path, so not in MOVED). One entry per
# file, with the plan row that added it. The two of wave 3, row 17 (LONG-TERM-GATE-FIRST-SHADOW, 21 Nov 2026): the
# pure walk and the recorder of the gate-first shadow, and the entry record's math (24 Nov 2026). A further file under tbot.paper_trading goes here, or the next
# test fails.
BORN_UNDER_PAPER_TRADING = (
    "tbot.paper_trading.risk.long_term_gate_first",
    "tbot.paper_trading.learning.long_term_gate_first",
    # LONG-TERM-ENTRY-RECORD (24 Nov 2026): the pure market math of the entry record (the tape, the needed move, the call
    # and put IV of one window). Market data only; it imports no shadow module (`tests/test_the_entry_record_reached_a_decision.py`).
    "tbot.paper_trading.compute.long_term_entry_record",
    # MULTI-TF-RULE (G-A, 6 Dec 2026): the pure multi-timeframe buy rule F2 for long_term (bars in, a verdict out). It imports no
    # shadow module and no order path (`tests/test_multi_tf_rule_cannot_reach_the_live_desk.py`).
    "tbot.paper_trading.compute.multi_tf_rule",
    # TSLA CHART (Part S, 7 Dec 2026): the payload of the Tesla chart (a display of what the F2 rule read). Read only; it imports no order path
    # (`tests/test_tsla_chart_cannot_reach_the_live_desk.py`); the ledger's round-trip reader is its one storage import, called inside a function.
    "tbot.paper_trading.web.tsla_chart_view",
    # MULTI-TF INPUTS (6 Dec 2026, G-B): the prior sessions and the D2 volatility label of the multi-timeframe rule.
    # Read only: it imports the bar book, the bar type and the calendar, never a shadow module or an order path
    # (`tests/test_multi_tf_inputs.py` pins its imports).
    "tbot.paper_trading.data.multi_tf_inputs",
    # LONG-TERM F2 GATE (G-W, 6 Dec 2026): the gate on long_term's own buy. It imports the two modules above, the calendar and the bar type;
    # no engine, broker, app, storage, web or shadow module (`tests/test_long_term_f2_gate_wiring.py` pins its imports).
    "tbot.paper_trading.compute.long_term_entry_gate",
)

# Group A's own test places a SYNTHETIC module at the old name to unit-test its import
# reader (a relative import is resolved against it). That string is not a reference to the
# real module and must stay as written.
GROUP_A = ROOT / "tests" / "test_long_term_cannot_read_a_shadow_strategys_decision.py"
SYNTHETIC_OLD_NAME = "tbot.compute.long_term"


def _file_of(dotted: str) -> pathlib.Path:
    return SRC.joinpath(*dotted.split(".")).with_suffix(".py")


def _is_module(dotted: str) -> bool:
    path = SRC.joinpath(*dotted.split("."))
    return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


@functools.cache
def _sources() -> list[pathlib.Path]:
    out = [p for d in ("src", "tests", "scripts") for p in (ROOT / d).rglob("*.py")
           if "__pycache__" not in p.parts]
    out += sorted((ROOT / "scripts").glob("*.txt"))
    out += sorted((SRC / "tbot").rglob("*.sql"))
    return sorted(p for p in out if p.resolve() != THIS)


def _old_spellings(old: str) -> list[re.Pattern[str]]:
    parts = old.split(".")
    parent, base = ".".join(parts[:-1]), parts[-1]
    sub = "/".join(parts[1:])
    return [
        re.compile(r"(?<![\w.])" + re.escape(old) + r"(?!\w)"),                 # dotted
        re.compile(r"\bfrom\s+" + re.escape(parent) + r"\s+import\b[^\n]*\b"
                   + re.escape(base) + r"\b"),                                   # from-import
        re.compile(r"(?<!paper_trading/)(?<!\w)" + re.escape(sub) + r"\.py\b"),  # file path
        re.compile(r"(?<![\w.])" + re.escape(".".join(parts[1:])) + r"(?!\w)"),  # compute.long_term
        re.compile(r"""["']""" + re.escape(parts[-2]) + r"""["']\s*/\s*["']"""
                   + re.escape(base) + r"""\.py["']"""),                         # path parts
    ]


def _without_new_spellings(line: str) -> str:
    """The new path-parts spelling (``"paper_trading" / "learning" / "x.py"``) contains the
    old one as a tail; drop every new spelling before looking for an old one."""
    for new in MOVED.values():
        parts = new.split(".")
        line = re.sub(r"""["']""" + r"""["']\s*/\s*["']""".join(map(re.escape, parts[1:-1]))
                      + r"""["']\s*/\s*["']""" + re.escape(parts[-1]) + r"""\.py["']""",
                      "", line)
    return line


@functools.cache
def _text(path: pathlib.Path) -> str:
    return path.read_text()


@functools.cache
def _tree(path: pathlib.Path) -> ast.Module:
    return ast.parse(_text(path))


def _synthetic(path: pathlib.Path, line: str) -> bool:
    """Group A's synthetic module: the reader is handed ``module="tbot.compute.long_term"``
    (and its docstring says so). Only those two spellings, only in that one file."""
    if path.resolve() != GROUP_A.resolve():
        return False
    return (f'module="{SYNTHETIC_OLD_NAME}"' in line
            or f"synthetic module placed at ``{SYNTHETIC_OLD_NAME}``" in line)


# ------------------------------------------------------------- the move itself happened


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_each_moved_module_is_at_its_new_path(old, new):
    assert _file_of(new).is_file(), f"{new} is not at {_file_of(new).relative_to(ROOT)}"
    assert (_file_of(new).parent / "__init__.py").is_file()
    assert importlib.util.find_spec(new) is not None


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_each_moved_module_is_gone_from_its_old_path(old, new):
    """No alias is left at the old path. A forgotten import of it then fails when it is
    imported, loudly, instead of working through a shim that hides that it was missed."""
    assert not _file_of(old).exists(), f"{_file_of(old).relative_to(ROOT)} is still there"
    assert importlib.util.find_spec(old) is None, f"{old} still imports"


def test_the_moved_modules_are_long_terms_own_and_nothing_else_is_under_paper_trading():
    """``tbot.paper_trading`` holds long_term's own files and package markers, nothing a
    shadow strategy owns. A file added there later must be added to ``MOVED`` (or here)."""
    expected = {_file_of(new).resolve() for new in (*MOVED.values(), *BORN_UNDER_PAPER_TRADING)}
    found = {p.resolve() for p in (SRC / "tbot" / "paper_trading").rglob("*.py")
             if p.name != "__init__.py" and "__pycache__" not in p.parts}
    assert found == expected, sorted(str(p.relative_to(SRC)) for p in found ^ expected)


# ------------------------------------------- 1. nothing names a moved module's old path


@pytest.mark.parametrize("old", sorted(MOVED))
def test_no_source_test_or_script_names_a_moved_module_by_its_old_path(old):
    """Imports, monkeypatch targets, boundary-test strings, AST path reads, docstrings and
    comments alike: a stale spelling in prose is how the next reader copies it into code."""
    patterns = _old_spellings(old)
    base = old.rsplit(".", 1)[1]
    hits = []
    for path in _sources():
        text = _text(path)
        if base not in text:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if base not in line:
                continue
            if (any(p.search(_without_new_spellings(line)) for p in patterns)
                    and not _synthetic(path, line)):
                hits.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:140]}")
    assert not hits, f"{old} moved to {MOVED[old]}; still named by its old path:\n" + (
        "\n".join(hits))


def _boundary_tests() -> list[pathlib.Path]:
    rx = re.compile(r"cannot_reach|cannot_read|import_boundary|order_boundary")
    return sorted(p for p in (ROOT / "tests").glob("test_*.py") if rx.search(p.name))


def _dotted_tbot_strings(tree: ast.AST) -> list[tuple[int, str]]:
    rx = re.compile(r"^tbot(\.[A-Za-z_][A-Za-z_0-9]*)+$")
    return [(node.lineno, node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and rx.match(node.value)]


# Named by a boundary test before this move, and not a module today: the model layer's
# sidecar, which the test lists so that it is covered the day it is written. Not part of
# this move; listed so this check can be strict about everything else.
NOT_YET_A_MODULE = {("test_model_layer_import_boundary.py", "tbot.ops.llm_service")}


def test_every_module_a_boundary_test_names_exists():
    """The general form of check 1: in a boundary test, a dotted ``tbot.*`` string is a
    module the test guards or guards against, and one that matches no module makes the
    check vacuous. (Group A's synthetic module name is the one exception.) A string whose
    first part is not a tbot package at all (``"tbot.sqlite3"``, a file name) is not a
    module reference and is skipped."""
    files = _boundary_tests()
    assert len(files) >= 14, [p.name for p in files]  # the 13 the prep pass named, plus A's
    missing = []
    for path in files:
        for line, value in _dotted_tbot_strings(_tree(path)):
            if path.resolve() == GROUP_A.resolve() and value == SYNTHETIC_OLD_NAME:
                continue
            if (path.name, value) in NOT_YET_A_MODULE:
                continue
            if not _is_module(".".join(value.split(".")[:2])):
                continue
            if not _is_module(value):
                missing.append(f"{path.name}:{line}: {value}")
    assert not missing, "boundary tests name modules that do not exist:\n" + "\n".join(missing)


# ------------------------------- 2. a tuple that covered it by its old parent still does


def _string_collections(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and node.elts and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts):
            values = [e.value for e in node.elts]
            if any(v.startswith("tbot.") or v == "tbot" for v in values):
                yield node.lineno, values


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_a_module_list_that_covered_a_moved_module_by_its_old_package_still_covers_it(old, new):
    """``("tbot.engine", "tbot.risk", ...)`` covered ``tbot.risk.long_term_exits`` without
    naming it. After the move the same tuple must also hold a prefix of the new path, or
    the module silently falls out of the check. The old path itself must not be listed."""
    gaps = []
    for path in sorted((ROOT / "tests").rglob("*.py")):
        if path.resolve() == THIS or "__pycache__" in path.parts:
            continue
        for line, values in _string_collections(_tree(path)):
            covered_old = any(_under(old, v) for v in values)
            covers_new = any(_under(new, v) for v in values)
            stale = [v for v in values if _under(v, old)]
            if stale:
                gaps.append(f"{path.relative_to(ROOT)}:{line}: lists {stale}")
            elif covered_old and not covers_new:
                gaps.append(f"{path.relative_to(ROOT)}:{line}: covers {old} through "
                            f"{[v for v in values if _under(old, v)]} but nothing covers {new}")
    assert not gaps, "\n".join(gaps)


# --------------------- 3. the same, spelled as directories under src/tbot ("risk", "compute")


# A model of an EARLIER guard, kept verbatim to show what it used to miss; not a live guard.
HISTORICAL_SCANS = {
    ("test_the_capability_ladder_left_no_trace.py",
     ("engine.py", "risk", "compute", "agents", "broker", "data", "learning", "ops")),
}


def _directory_collections(tree: ast.AST):
    """A tuple of at least two names that are directories (or files) directly under
    ``src/tbot`` -- ``("engine.py", "risk", "compute", "learning")`` -- is a list of places a
    test scans by relative path (``str(rel).startswith(trading_path)``)."""
    top = {p.name for p in (SRC / "tbot").iterdir() if p.name != "__pycache__"}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and node.elts and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts):
            values = [e.value for e in node.elts]
            if sum(v.split("/")[0] in top for v in values) >= 2:
                yield node.lineno, values


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_a_directory_list_that_covered_a_moved_module_by_its_old_folder_still_covers_it(old,
                                                                                        new):
    """``trading_path = ("engine.py", "risk", "compute", ..., "learning")`` read
    ``learning/long_term_giveback_shadow.py`` as part of the trading path. After the move the
    same tuple must also hold ``paper_trading/learning`` (or ``paper_trading``)."""
    old_dir = "/".join(old.split(".")[1:-1])          # learning
    new_dir = "/".join(new.split(".")[1:-1])          # paper_trading/learning
    gaps = []
    for path in sorted((ROOT / "tests").rglob("*.py")):
        if path.resolve() == THIS or "__pycache__" in path.parts:
            continue
        for line, values in _directory_collections(_tree(path)):
            if (path.name, tuple(values)) in HISTORICAL_SCANS:
                continue
            stripped = [v.rstrip("/") for v in values]
            if old_dir in stripped and not any(
                    new_dir == v or new_dir.startswith(v + "/") for v in stripped):
                gaps.append(f"{path.relative_to(ROOT)}:{line}: lists {old_dir!r} "
                            f"but not {new_dir!r}")
    assert not gaps, "\n".join(gaps)


# ------------- 4. the same, as a directory walk: ``(SRC / "learning").rglob("*.py")``


def _scans_of(tree: ast.AST, folder: str):
    """Every path that ENDS in ``/ "<folder>"`` (``SRC / "risk"``, not ``SRC / "risk" /
    "exits.py"``) inside a function that walks a directory (``.glob``/``.rglob``/
    ``.iterdir``), with that function: ``(SRC / "risk").rglob("*.py")`` and
    ``for p in (SRC / "risk", SRC / "broker"): ... p.rglob(...)`` alike."""
    walks = ("glob", "rglob", "iterdir")
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                   and n.func.attr in walks for n in ast.walk(fn)):
            continue
        inner = {id(n.left) for n in ast.walk(fn)
                 if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)}
        for node in ast.walk(fn):
            if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
                    and id(node) not in inner
                    and isinstance(node.right, ast.Constant) and node.right.value == folder):
                yield fn, node.lineno


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_a_folder_walk_that_read_a_moved_module_still_reads_it(old, new):
    """``(SRC / "risk").rglob("*.py")`` read ``risk/long_term_exits.py``. After the move the
    walk must also cover ``paper_trading/risk`` -- the enclosing test names it -- or the module
    silently falls out of whatever that walk asserts."""
    folder = old.split(".")[-2]
    gaps = []
    for path in sorted((ROOT / "tests").rglob("*.py")):
        if path.resolve() == THIS or "__pycache__" in path.parts:
            continue
        tree = _tree(path)
        for fn, line in _scans_of(tree, folder):
            if "paper_trading" not in ast.get_source_segment(_text(path), fn):
                gaps.append(f"{path.relative_to(ROOT)}:{line}: walks {folder!r} in "
                            f"{fn.name}() and never paper_trading/{folder}")
    assert not gaps, "\n".join(sorted(set(gaps)))
