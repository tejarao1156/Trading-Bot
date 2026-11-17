"""A shadow-learning module moved, and the tests that guard it kept checking the path it left
(segregation Group G, 12 Nov 2026: the shadow strategies' own files moved under
``tbot.shadow_learning``, the mirror of Group F's ``tbot.paper_trading``).

The "cannot reach the live desk" tests do not import the modules they guard. They hold module
paths as STRINGS and read the import graph with ``ast``. A string that names a module which no
longer exists matches nothing, so the check can never fail again: the test stays green while
it protects nothing. Group F found four spellings of that defect
(``test_a_boundary_test_kept_guarding_a_module_path_after_the_module_moved.py``). This file
checks the same four for every module Group G moved, plus two that only a package move or a
file that locates itself can have:

1. a string that names the OLD dotted path (``"tbot.compute.opening_drive"``);
2. a tuple that covered the module through its old PARENT package (``"tbot.compute"``) and
   so must now also name a prefix of the new path (``"tbot.shadow_learning.compute"``);
3. the same as directories under ``src/tbot`` (``("engine.py", "compute", "learning")``);
4. the same as a folder walk (``(SRC / "compute").rglob("*.py")``);
5. a whole package that moved as a directory: its old directory and a committed data file
   that moved with it. ``PACKAGES``/``DATA_FILES`` are empty today -- the one package Group G
   moved whole, ``tbot.strategy_space``, was itself removed entirely on 12 Nov 2026
   (CLAUDE.md section 4, STRATEGY-SPACE) before this file's own checks below it ever ran
   against it, so this case has no live example until another whole package moves;
6. a moved file that finds the repository from its own location
   (``Path(__file__).resolve().parents[3]``) is one folder deeper now;
7. a path built from parts ACROSS LINES (``ROOT / "src" / "tbot" / "research"`` on one line,
   ``/ "entry_arms.py"`` on the next), which no line-based search sees. During the migration
   it silently read the alias left at the old path; it is checked on the parsed tree;
8. a path a test builds from a moved module's OWN file (``Path(ls.__file__).parent.parent /
   "compute" / "decision.py"``) lands one folder off now that the module is one folder deeper;
9. a parent package compared as a bare string in code, not in a tuple:
   ``_under(n, "tbot.learning")`` (which covered the earn-back module) and
   ``node.module == "tbot.compute"`` beside ``a.name == "opening_drive"`` (which found the
   drive's module by its parent and its name, as two strings). Both were found by comparing
   which tests read which moved file before and after the move.

A source file or a test that still imports, patches or reads the old path is the same defect
in a louder form, and is checked too.
"""
from __future__ import annotations

import ast
import functools
import importlib
import importlib.util
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
THIS = pathlib.Path(__file__).resolve()
NEW_HOME = SRC / "tbot" / "shadow_learning"

# old dotted path -> new dotted path, in the order they moved
# (docs/SEGREGATION-PLAN-2026-11-11.md, "The folder move";
# docs/audit/research/segregation-prep-G-2026-11-11.md, the batch order).
MOVED: dict[str, str] = {
    "tbot.learning.drive_earn_back":
        "tbot.shadow_learning.learning.drive_earn_back",
    "tbot.learning.model_proposed_books":
        "tbot.shadow_learning.learning.model_proposed_books",
    "tbot.learning.shadow_auto_promotion":
        "tbot.shadow_learning.learning.shadow_auto_promotion",
    "tbot.compute.macd_rsi":
        "tbot.shadow_learning.compute.macd_rsi",
    "tbot.compute.macd_rsi_watch":
        "tbot.shadow_learning.compute.macd_rsi_watch",
    "tbot.storage.macd_rsi":
        "tbot.shadow_learning.storage.macd_rsi",
    "tbot.storage.macd_rsi_log":
        "tbot.shadow_learning.storage.macd_rsi_log",
    "tbot.research.macd_rsi_watcher":
        "tbot.shadow_learning.research.macd_rsi_watcher",
    "tbot.research.lab":
        "tbot.shadow_learning.research.lab",
    "tbot.research.lab_signals":
        "tbot.shadow_learning.research.lab_signals",
    "tbot.research.lab_gates":
        "tbot.shadow_learning.research.lab_gates",
    "tbot.research.lab_heartbeat":
        "tbot.shadow_learning.research.lab_heartbeat",
    "tbot.research.lab_journal":
        "tbot.shadow_learning.research.lab_journal",
    "tbot.research.lab_schedule":
        "tbot.shadow_learning.research.lab_schedule",
    "tbot.research.vrp_shadow":
        "tbot.shadow_learning.research.vrp_shadow",
    "tbot.storage.vrp_shadow":
        "tbot.shadow_learning.storage.vrp_shadow",
    "tbot.compute.signal_desk":
        "tbot.shadow_learning.compute.signal_desk",
    "tbot.research.entry_arms":
        "tbot.shadow_learning.research.entry_arms",
    "tbot.research.flip_shadow":
        "tbot.shadow_learning.research.flip_shadow",
    "tbot.compute.opening_drive":
        "tbot.shadow_learning.compute.opening_drive",
}

# A whole package that moved as a directory. Every one of its modules is in MOVED too.
# Empty: the one package Group G moved whole (``tbot.strategy_space``) was itself removed
# entirely on 12 Nov 2026 (CLAUDE.md section 4, STRATEGY-SPACE), so there is no longer a
# new path for this file's "it moved whole" checks to hold it to.
PACKAGES: dict[str, str] = {}

# Files that are not Python modules and moved with their package (old -> new, under src/tbot).
# Empty for the same reason: strategy_space's own evidence file was removed with the package.
DATA_FILES: dict[str, str] = {}

# Packages BUILT inside ``tbot.shadow_learning`` from the start, never moved there
# (LEARNING-LOOP, 17 Nov 2026: the rule loop, docs/LEARNING-LOOP-PLAN-2026-11-16.md). They
# hold no moved module, so ``MOVED`` cannot list them and must not: every entry of ``MOVED``
# is also checked to be gone from an old path. Every file under one of these is shadow
# learning's own by construction, so the "nothing else is under it" check skips them.
OWN_NEW_PACKAGES: tuple[str, ...] = ("rules",)


def _in_own_new_package(path: pathlib.Path) -> bool:
    """True for a file under a top-level package named in ``OWN_NEW_PACKAGES``."""
    parts = path.resolve().relative_to(NEW_HOME.resolve()).parts
    return len(parts) > 1 and parts[0] in OWN_NEW_PACKAGES

# Old paths that are, for now, a ``sys.modules`` alias of the new module (the migration's
# temporary shim). Emptied by the last step; an alias left behind hides a missed importer.
SHIMMED: frozenset[str] = frozenset()

# Group A's own test places a SYNTHETIC module at long_term's pre-Group-F path to unit-test its
# import reader. That name is Group F's, not a reference to a module Group G moved. Built from
# its parts, so that this file does not spell Group F's old path for Group F's own check.
GROUP_A = ROOT / "tests" / "test_long_term_cannot_read_a_shadow_strategys_decision.py"
SYNTHETIC = ".".join(("tbot", "compute", "long_term"))
# FROZEN text: flip_shadow's pre-registered protocol (``PROTOCOL_JSON``, copied verbatim from its
# registration) names the function the session's open came from by the path it had on the day
# it was frozen. Its exact bytes are hashed into ``PROTOCOL_HASH``; a changed byte is a new trial
# and the replay refuses to append to the old record. So that one label keeps the old path, on
# purpose, and the hash is pinned below.
FROZEN = {("flip_shadow.py", '"official_open": "tbot.research.entry_arms.official_open_from_bars"')}
FLIP_PROTOCOL_HASH = "581781d1f326c1e58575d34bd5e30248531ad77e6072dc8769dd0c2ef7e39891"

# Group F's regression test names no Group G path; skipped only where it holds a historical
# scan verbatim.
GROUP_F = ROOT / "tests" / "test_a_boundary_test_kept_guarding_a_module_path_after_the_module_moved.py"

# A model of an EARLIER guard, kept verbatim to show what it used to miss; not a live guard
# (Group F's test keeps a copy of it). Spelled as a split string, so that this file holds no
# such tuple itself for Group F's own directory check to read.
_OLD_SCAN = "engine.py risk compute agents broker data learning ops"
HISTORICAL_SCANS = {
    ("test_the_capability_ladder_left_no_trace.py", tuple(_OLD_SCAN.split())),
    (GROUP_F.name, tuple(_OLD_SCAN.split())),
}


def _is_package(dotted: str) -> bool:
    return dotted in PACKAGES or dotted in PACKAGES.values()


def _file_of(dotted: str) -> pathlib.Path:
    path = SRC.joinpath(*dotted.split("."))
    return path / "__init__.py" if _is_package(dotted) else path.with_suffix(".py")


def _is_module(dotted: str) -> bool:
    path = SRC.joinpath(*dotted.split("."))
    return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _spec(name: str):
    """``find_spec``, or ``None`` when the name (or its parent package) is not there. An
    empty leftover directory imports as a namespace package with nothing in it: also ``None``."""
    try:
        spec = importlib.util.find_spec(name)
    except ModuleNotFoundError:
        return None
    if spec is not None and spec.origin in (None, "namespace"):
        return None
    return spec


@functools.cache
def _sources() -> list[pathlib.Path]:
    out = [p for d in ("src", "tests", "scripts") for p in (ROOT / d).rglob("*.py")
           if "__pycache__" not in p.parts]
    out += sorted((ROOT / "scripts").glob("*.txt"))
    out += sorted((SRC / "tbot").rglob("*.sql"))
    out += sorted((SRC / "tbot").rglob("*.html"))
    shims = {_file_of(old).resolve() for old in SHIMMED}
    return sorted(p for p in out if p.resolve() != THIS and p.resolve() not in shims)


@functools.cache
def _text(path: pathlib.Path) -> str:
    return path.read_text()


@functools.cache
def _tree(path: pathlib.Path) -> ast.Module:
    return ast.parse(_text(path))


# ------------------------------------------------------------ the move itself happened


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_each_moved_module_is_at_its_new_path(old, new):
    assert _file_of(new).is_file(), f"{new} is not at {_file_of(new).relative_to(ROOT)}"
    assert (_file_of(new).parent / "__init__.py").is_file()
    assert importlib.util.find_spec(new) is not None


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_each_moved_module_is_gone_from_its_old_path(old, new):
    """No file is left at the old path, except, during the migration only, an alias that IS
    the new module (so a patch through either name hits one object). After the migration a
    forgotten import of the old path fails when it runs, loudly."""
    if old in SHIMMED:
        assert importlib.import_module(old) is importlib.import_module(new), (
            f"{old} is not an alias of {new}")
        return
    assert not _file_of(old).exists(), f"{_file_of(old).relative_to(ROOT)} is still there"
    assert _spec(old) is None, f"{old} still imports"


@pytest.mark.parametrize(("old", "new"), sorted(PACKAGES.items()))
def test_a_moved_package_left_no_file_behind(old, new):
    """``src/tbot/strategy_space/`` holds nothing once the package moved: no module, and not
    its committed evidence file either. A leftover directory with no ``__init__.py`` would
    still import, as an empty namespace package."""
    old_dir = SRC.joinpath(*old.split("."))
    if old in SHIMMED:
        left = sorted(p.relative_to(SRC) for p in old_dir.rglob("*")
                      if p.is_file() and "__pycache__" not in p.parts and p.name != "__init__.py")
        assert not left, f"only the alias may be left in {old_dir.relative_to(ROOT)}: {left}"
        return
    left = sorted(p.relative_to(SRC) for p in old_dir.rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts) if old_dir.exists() else []
    assert not left, f"{old_dir.relative_to(ROOT)} still holds {left}"
    assert _spec(old) is None, f"{old} still imports"


@pytest.mark.parametrize(("old", "new"), sorted(DATA_FILES.items()))
def test_a_packages_data_file_moved_with_it(old, new):
    assert (SRC / "tbot" / new).is_file(), f"{new} is not under src/tbot"
    assert not (SRC / "tbot" / old).exists(), f"{old} is still under src/tbot"


def test_the_moved_modules_are_shadow_learnings_own_and_nothing_else_is_under_it():
    """``tbot.shadow_learning`` holds the moved modules and the package markers of the
    folders they moved into, nothing paper trading owns. A file added there later must be
    added to ``MOVED``, or live under a package named in ``OWN_NEW_PACKAGES`` (built there,
    never moved)."""
    expected = {_file_of(new).resolve() for new in MOVED.values()}
    dirs = [NEW_HOME, *NEW_HOME.iterdir()] if NEW_HOME.is_dir() else []
    markers = {(d / "__init__.py").resolve() for d in dirs
               if d.is_dir() and d.name != "__pycache__"
               and ".".join(d.relative_to(SRC).parts) not in PACKAGES.values()}
    found = {p.resolve() for p in NEW_HOME.rglob("*.py")
             if "__pycache__" not in p.parts and not _in_own_new_package(p)}
    assert found == expected | (markers & found), sorted(
        str(p.relative_to(SRC)) for p in found ^ (expected | (markers & found)))
    assert not any(_under(new, "tbot.paper_trading") for new in MOVED.values())


# ------------------------------------------- 1. nothing names a moved module's old path


def _old_spellings(old: str) -> list[re.Pattern[str]]:
    parts = old.split(".")
    parent, base = ".".join(parts[:-1]), parts[-1]
    sub = "/".join(parts[1:])
    out = [
        re.compile(r"(?<![\w.])" + re.escape(old) + r"(?!\w)"),                   # dotted
        re.compile(r"\bfrom\s+" + re.escape(parent) + r"\s+import\b[^\n]*\b"
                   + re.escape(base) + r"\b"),                                     # from-import
    ]
    if _is_package(old):
        # the directory itself: src/tbot/strategy_space/..., and SRC / "strategy_space"
        out += [
            re.compile(r"(?<![\w/])(?:src/)?tbot/" + re.escape(sub) + r"(?![\w])"),
            re.compile(r"""(?:\btbot["']\s*\)?|\bSRC)\s*/\s*["']""" + re.escape(base)
                       + r"""["']"""),
        ]
    else:
        out += [
            re.compile(r"(?<!shadow_learning/)(?<!\w)" + re.escape(sub) + r"\.py\b"),  # file path
            re.compile(r"""["']""" + re.escape(parts[-2]) + r"""["']\s*/\s*["']"""
                       + re.escape(base) + r"""\.py["']"""),                       # path parts
        ]
        if len(parts) > 2:
            out.append(re.compile(r"(?<![\w.])" + re.escape(".".join(parts[1:]))
                                  + r"(?!\w)"))                                    # compute.macd_rsi
    return out


def _without_new_spellings(line: str) -> str:
    """A new spelling (``"shadow_learning" / "compute" / "x.py"``, ``SRC / "shadow_learning" /
    "strategy_space"``) contains an old one as its tail; drop every new spelling before looking
    for an old one."""
    line = re.sub(r"""["']shadow_learning["']\s*/\s*["'][\w.]+["'](\s*/\s*["'][\w.]+["'])*""",
                  "", line)
    return line


def _frozen(path: pathlib.Path, line: str) -> bool:
    return any(path.name == name and text in line for name, text in FROZEN)


def _synthetic(path: pathlib.Path, line: str) -> bool:
    """Group A's synthetic module name (``module=SYNTHETIC``), only there."""
    return (path.resolve() == GROUP_A.resolve()
            and (f'module="{SYNTHETIC}"' in line
                 or f"synthetic module placed at ``{SYNTHETIC}``" in line))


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
                    and not _synthetic(path, line) and not _frozen(path, line)):
                hits.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:140]}")
    assert not hits, f"{old} moved to {MOVED[old]}; still named by its old path:\n" + (
        "\n".join(hits))


def _path_chains(tree: ast.AST) -> list[tuple[int, list[str | None]]]:
    """Every ``a / b / c`` chain, outermost only, as its parts left to right: a string constant
    is kept, anything else is ``None``."""
    inner = {id(n.left) for n in ast.walk(tree)
             if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)}
    out = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)) or id(node) in inner:
            continue
        parts: list[str | None] = []
        cur: ast.expr = node
        while isinstance(cur, ast.BinOp) and isinstance(cur.op, ast.Div):
            right = cur.right
            parts.append(right.value if isinstance(right, ast.Constant)
                         and isinstance(right.value, str) else None)
            cur = cur.left
        parts.append(cur.value if isinstance(cur, ast.Constant) and isinstance(cur.value, str)
                     else None)
        out.append((node.lineno, parts[::-1]))
    return out


@functools.cache
def _chains(path: pathlib.Path) -> tuple[tuple[int, tuple[str | None, ...]], ...]:
    return tuple((line, tuple(parts)) for line, parts in _path_chains(_tree(path)))


@pytest.mark.parametrize("old", sorted(MOVED))
def test_no_path_built_from_parts_names_a_moved_module_by_its_old_path(old):
    """Spelling 7: ``ROOT / "src" / "tbot" / "research"`` then ``/ "entry_arms.py"`` on the next
    line is one path, read from the parsed tree, not from a line. The old folder and file (or,
    for a package, ``"tbot"`` then the package's folder) must not follow each other unless
    ``"shadow_learning"`` comes first."""
    parts = old.split(".")
    if _is_package(old):
        pair: tuple[str, str] = ("tbot", parts[-1])
    else:
        pair = (parts[-2], parts[-1] + ".py")
    shims = {_file_of(o).resolve() for o in SHIMMED}
    hits = []
    for path in [p for p in _sources() if p.suffix == ".py"]:
        if path.resolve() in shims:
            continue
        if pair[1] not in _text(path):
            continue
        for line, chain in _chains(path):
            for i in range(len(chain) - 1):
                if (chain[i], chain[i + 1]) == pair and (i == 0 or chain[i - 1] != "shadow_learning"):
                    hits.append(f"{path.relative_to(ROOT)}:{line}: "
                                + " / ".join(repr(c) if c is not None else "..." for c in chain))
    assert not hits, f"{old} moved to {MOVED[old]}; a path built from parts still names it:\n" + (
        "\n".join(hits))


def _boundary_tests() -> list[pathlib.Path]:
    rx = re.compile(r"cannot_reach|cannot_read|import_boundary|order_boundary")
    return sorted(p for p in (ROOT / "tests").glob("test_*.py") if rx.search(p.name))


def _dotted_tbot_strings(tree: ast.AST) -> list[tuple[int, str]]:
    rx = re.compile(r"^tbot(\.[A-Za-z_][A-Za-z_0-9]*)+$")
    return [(node.lineno, node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and rx.match(node.value)]


# Named by a boundary test, and not a module today: the model layer's sidecar, which the test
# lists so that it is covered the day it is written. Group A's synthetic name is Group F's.
NOT_A_MODULE = {("test_model_layer_import_boundary.py", "tbot.ops.llm_service"),
                (GROUP_A.name, SYNTHETIC)}


def test_every_module_a_boundary_test_names_exists():
    """In a boundary test a dotted ``tbot.*`` string is a module the test guards or guards
    against; one that matches no module makes the check vacuous. A string whose first part is
    not a tbot package at all (``"tbot.sqlite3"``) is not a module reference and is skipped."""
    files = _boundary_tests()
    assert len(files) >= 15, [p.name for p in files]
    missing = []
    for path in files:
        for line, value in _dotted_tbot_strings(_tree(path)):
            if (path.name, value) in NOT_A_MODULE:
                continue
            if not _is_module(".".join(value.split(".")[:2])):
                continue
            if not _is_module(value):
                missing.append(f"{path.name}:{line}: {value}")
    assert not missing, "boundary tests name modules that do not exist:\n" + "\n".join(missing)


# ------------------------------- 2. a tuple that covered it by its old parent still does


@functools.cache
def _string_collections(path: pathlib.Path) -> tuple[tuple[int, tuple[str, ...]], ...]:
    out = []
    for node in ast.walk(_tree(path)):
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and node.elts and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts):
            values = tuple(e.value for e in node.elts)
            if any(v.startswith("tbot.") or v == "tbot" for v in values):
                out.append((node.lineno, values))
    return tuple(out)


@functools.cache
def _test_files() -> tuple[pathlib.Path, ...]:
    return tuple(p for p in sorted((ROOT / "tests").rglob("*.py"))
                 if p.resolve() != THIS and "__pycache__" not in p.parts)


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_a_module_list_that_covered_a_moved_module_by_its_old_package_still_covers_it(old, new):
    """``("tbot.engine", "tbot.compute", ...)`` covered ``tbot.compute.opening_drive`` without
    naming it. After the move the same tuple must also hold a prefix of the new path, or the
    module silently falls out of the check. The old path itself must not be listed."""
    gaps = []
    for path in _test_files():
        for line, values in _string_collections(path):
            covered_old = any(_under(old, v) for v in values)
            covers_new = any(_under(new, v) for v in values)
            stale = [v for v in values if _under(v, old)]
            if stale:
                gaps.append(f"{path.relative_to(ROOT)}:{line}: lists {stale}")
            elif covered_old and not covers_new:
                gaps.append(f"{path.relative_to(ROOT)}:{line}: covers {old} through "
                            f"{[v for v in values if _under(old, v)]} but nothing covers {new}")
    assert not gaps, "\n".join(gaps)


# --------------------- 3. the same, spelled as directories under src/tbot ("compute")


@functools.cache
def _directory_collections(path: pathlib.Path) -> tuple[tuple[int, tuple[str, ...]], ...]:
    """A tuple of at least two names that are directories (or files) directly under
    ``src/tbot`` -- ``("engine.py", "risk", "compute", "learning")`` -- is a list of places a
    test scans by relative path (``str(rel).startswith(trading_path)``). ``strategy_space``
    counts too: it was such a directory until it moved."""
    top = {p.name for p in (SRC / "tbot").iterdir() if p.name != "__pycache__"}
    top |= {old.split(".")[1] for old in PACKAGES}
    out = []
    for node in ast.walk(_tree(path)):
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and node.elts and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts):
            values = tuple(e.value for e in node.elts)
            if sum(v.split("/")[0] in top for v in values) >= 2:
                out.append((node.lineno, values))
    return tuple(out)


@pytest.mark.parametrize(("old", "new"), sorted(MOVED.items()))
def test_a_directory_list_that_covered_a_moved_module_by_its_old_folder_still_covers_it(old,
                                                                                        new):
    """``trading_path = ("engine.py", "risk", "compute", ...)`` read
    ``compute/opening_drive.py`` as part of the trading path. After the move the same tuple
    must also hold ``shadow_learning/compute`` (or ``shadow_learning``). A folder that moved
    whole (``strategy_space``) must not be listed at all."""
    old_dir = "/".join(old.split(".")[1:-1]) if not _is_package(old) else "/".join(
        old.split(".")[1:])
    new_dir = "/".join(new.split(".")[1:-1]) if not _is_package(new) else "/".join(
        new.split(".")[1:])
    gone = any(_under(old, pkg) for pkg in PACKAGES)
    gaps = []
    for path in _test_files():
        for line, values in _directory_collections(path):
            if (path.name, tuple(values)) in HISTORICAL_SCANS:
                continue
            stripped = [v.rstrip("/") for v in values]
            if old_dir not in stripped:
                continue
            if gone:
                gaps.append(f"{path.relative_to(ROOT)}:{line}: lists {old_dir!r}, which moved "
                            f"whole to {new_dir!r}")
            elif not any(new_dir == v or new_dir.startswith(v + "/") for v in stripped):
                gaps.append(f"{path.relative_to(ROOT)}:{line}: lists {old_dir!r} "
                            f"but not {new_dir!r}")
    assert not gaps, "\n".join(gaps)


# ------------- 4. the same, as a directory walk: ``(SRC / "compute").rglob("*.py")``


@functools.cache
def _walking_functions(path: pathlib.Path) -> tuple[tuple[ast.AST, frozenset[tuple[str, int]]], ...]:
    """Each function in ``path`` that walks a directory (``.glob``/``.rglob``/``.iterdir``),
    with every ``(folder, line)`` that ends a path in it."""
    walks = ("glob", "rglob", "iterdir")
    out = []
    for fn in ast.walk(_tree(path)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                   and n.func.attr in walks for n in ast.walk(fn)):
            continue
        inner = {id(n.left) for n in ast.walk(fn)
                 if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)}
        ends = frozenset((node.right.value, node.lineno) for node in ast.walk(fn)
                         if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
                         and id(node) not in inner and isinstance(node.right, ast.Constant)
                         and isinstance(node.right.value, str))
        out.append((fn, ends))
    return tuple(out)


def _scans_of(path: pathlib.Path, folder: str):
    """Every path that ENDS in ``/ "<folder>"`` (``SRC / "compute"``, not ``SRC / "compute" /
    "x.py"``) inside a function that walks a directory (``.glob``/``.rglob``/``.iterdir``),
    with that function."""
    for fn, ends in _walking_functions(path):
        for value, line in ends:
            if value == folder:
                yield fn, line


def _walks_the_new_folder(fn: ast.AST, folder: str) -> bool:
    """The function builds a path to ``shadow_learning/<folder>`` (or to all of
    ``shadow_learning``). A comment or a docstring that merely NAMES it is not a walk: only a
    path expression counts."""
    for _line, chain in _path_chains(fn):
        if any(chain[i:i + 2] == ["shadow_learning", folder] for i in range(len(chain) - 1)):
            return True
        if chain and chain[-1] == "shadow_learning":
            return True
    return any(isinstance(n, ast.Constant) and n.value == f"shadow_learning/{folder}"
               for n in ast.walk(fn))


@pytest.mark.parametrize(("old", "new"), sorted(
    (old, new) for old, new in MOVED.items() if old not in PACKAGES))
def test_a_folder_walk_that_read_a_moved_module_still_reads_it(old, new):
    """``(SRC / "compute").rglob("*.py")`` read ``compute/opening_drive.py``. After the move
    the walk must also cover ``shadow_learning/compute`` -- a path the enclosing function
    builds, not a comment that names it -- or the module silently falls out of whatever that
    walk asserts."""
    folder = old.split(".")[-2]
    gaps = []
    for path in _test_files():
        for fn, line in _scans_of(path, folder):
            if not _walks_the_new_folder(fn, folder):
                gaps.append(f"{path.relative_to(ROOT)}:{line}: walks {folder!r} in "
                            f"{fn.name}() and never shadow_learning/{folder}")
    assert not gaps, "\n".join(sorted(set(gaps)))


# ------------------ 6. a moved file that finds the repository from its own location


def _parents_indexes(tree: ast.AST) -> list[tuple[int, int]]:
    """``<x>.parents[N]`` with a literal N."""
    return [(node.lineno, node.slice.value) for node in ast.walk(tree)
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute)
            and node.value.attr == "parents" and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, int)]


@pytest.mark.parametrize("new", sorted(MOVED.values()))
def test_a_moved_module_that_finds_the_repository_from_its_own_file_still_finds_it(new):
    """``Path(__file__).resolve().parents[3]`` was the repository root from
    ``src/tbot/strategy_space/backtest.py``; from one folder deeper it is ``src``. Every
    ``parents[N]`` in a moved module must still land on the repository root, the only
    directory any of them meant."""
    path = _file_of(new)
    wrong = [f"{path.relative_to(ROOT)}:{line}: parents[{n}] is "
             f"{path.resolve().parents[n].relative_to(ROOT.parent)}"
             for line, n in _parents_indexes(_tree(path))
             if path.resolve().parents[n] != ROOT]
    assert not wrong, "\n".join(wrong)


# ------------------------- a frozen protocol kept the path it was registered under


@pytest.mark.skipif("tbot.research.entry_arms" not in MOVED, reason="entry_arms has not moved")
def test_a_frozen_protocol_kept_the_path_it_was_registered_under():
    """The move must not rewrite a pre-registered protocol: ``PROTOCOL_HASH`` is the trial's
    identity, and the FLIP-A record on disk is keyed by it. The label it holds is the path the
    function had when the protocol was frozen; the function itself moved and still exists."""
    fs = importlib.import_module(MOVED["tbot.research.flip_shadow"])
    ea = importlib.import_module(MOVED["tbot.research.entry_arms"])
    assert fs.PROTOCOL_HASH == FLIP_PROTOCOL_HASH
    assert fs.PROTOCOL["bars"]["official_open"] == "tbot.research.entry_arms.official_open_from_bars"
    assert callable(ea.official_open_from_bars)
    (name, text), = FROZEN
    assert text in _text(_file_of(MOVED["tbot.research.flip_shadow"])), (
        f"{name} no longer holds its frozen label; drop it from FROZEN")


# ------------------- 8. a path built from a moved module's own file still lands on a file


def _moved_aliases(tree: ast.AST) -> dict[str, str]:
    """Names bound, in one file, to a moved module: ``import tbot.shadow_learning.x as y`` and
    ``from tbot.shadow_learning.pkg import x [as y]``."""
    new = set(MOVED.values())
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in new and a.asname:
                    out[a.asname] = a.name
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for a in node.names:
                full = f"{node.module}.{a.name}"
                if full in new:
                    out[a.asname or a.name] = full
    return out


def _resolve(node: ast.AST, aliases: dict[str, str]) -> pathlib.Path | None:
    """Evaluate ``Path(<alias>.__file__)`` and what is built on it -- ``.resolve()``,
    ``.parent``, ``.parents[N]``, ``/ "part"``, ``.with_name("x")`` -- or ``None``."""
    if (isinstance(node, ast.Attribute) and node.attr == "__file__"
            and isinstance(node.value, ast.Name) and node.value.id in aliases):
        return _file_of(aliases[node.value.id]).resolve()
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "resolve" and not node.args:
            return _resolve(func.value, aliases)
        if isinstance(func, ast.Attribute) and func.attr == "with_name" and len(node.args) == 1 \
                and isinstance(node.args[0], ast.Constant):
            base = _resolve(func.value, aliases)
            return base.with_name(node.args[0].value) if base else None
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name in ("Path", "PurePath") and len(node.args) == 1:
            return _resolve(node.args[0], aliases)
        return None
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        base = _resolve(node.value, aliases)
        return base.parent if base else None
    if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute)
            and node.value.attr == "parents" and isinstance(node.slice, ast.Constant)):
        base = _resolve(node.value.value, aliases)
        return base.parents[node.slice.value] if base else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) \
            and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
        base = _resolve(node.left, aliases)
        return base / node.right.value if base else None
    return None


def test_a_path_built_from_a_moved_modules_own_file_still_lands_on_a_file():
    """``Path(ls.__file__).parent.parent / "compute" / "decision.py"`` found the desk from
    ``research/lab_signals.py``; from ``shadow_learning/research/`` it finds nothing (the test
    that held it failed with FileNotFoundError the moment the lab moved). Every path a test,
    script or module builds from a moved module's own ``__file__`` must still exist."""
    bad = []
    for path in [p for p in _sources() if p.suffix == ".py"]:
        if "__file__" not in _text(path):
            continue
        tree = _tree(path)
        aliases = _moved_aliases(tree)
        if not aliases:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.BinOp, ast.Attribute, ast.Call, ast.Subscript)):
                continue
            target = _resolve(node, aliases)
            if target is not None and not target.exists():
                bad.append(f"{path.relative_to(ROOT)}:{node.lineno}: "
                           f"{ast.get_source_segment(_text(path), node)} -> "
                           f"{target.relative_to(ROOT.parent) if ROOT.parent in target.parents else target}")
    assert not bad, "\n".join(sorted(set(bad)))


# ---------- 9. a parent package compared as a bare string still covers the moved module


def _old_parents() -> dict[str, str]:
    """Each old parent package that held a moved module -> the mirror that holds it now."""
    out = {}
    for old, new in MOVED.items():
        if old in PACKAGES:
            continue
        out[old.rsplit(".", 1)[0]] = new.rsplit(".", 1)[0]
    return out


def _collection_elements(tree: ast.AST) -> set[int]:
    return {id(e) for n in ast.walk(tree) if isinstance(n, (ast.Tuple, ast.List, ast.Set))
            for e in n.elts}


def test_a_parent_package_compared_as_a_bare_string_still_covers_the_moved_module():
    """Spelling 9. A test function that names an old parent package as a bare string (not in
    a tuple, which check 2 reads) -- ``_under(n, "tbot.learning")``,
    ``name.startswith("tbot.compute.")``, ``node.module == "tbot.compute"`` -- covered the
    modules that lived there. It must now also name the mirror (``tbot.shadow_learning.
    learning``), or, where it pairs the parent with a moved module's own name (``a.name ==
    "opening_drive"``), compare against the mirror itself."""
    parents = _old_parents()
    bases = {old.rsplit(".", 1)[0]: set() for old in MOVED}
    for old in MOVED:
        bases[old.rsplit(".", 1)[0]].add(old.rsplit(".", 1)[1])
    gaps = []
    for path in _test_files():
        text = _text(path)
        if not any(f'"{p}' in text or f"'{p}" in text for p in parents):
            continue
        tree = _tree(path)
        listed = _collection_elements(tree)
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            consts = [n for n in ast.walk(fn) if isinstance(n, ast.Constant)
                      and isinstance(n.value, str)]
            values = {n.value for n in consts}
            for n in consts:
                parent = n.value.rstrip(".")
                if parent not in parents or id(n) in listed:
                    continue
                mirror = parents[parent]
                names_mirror = any(v.rstrip(".") == mirror or v.startswith(mirror + ".")
                                   or v == "tbot.shadow_learning" for v in values)
                pairs_a_moved_name = bool(values & bases.get(parent, set()))
                compares_mirror = mirror in values or mirror + "." in values
                if not names_mirror or (pairs_a_moved_name and not compares_mirror):
                    gaps.append(f"{path.relative_to(ROOT)}:{n.lineno}: {fn.name}() names "
                                f"{n.value!r} but not {mirror!r}")
    assert not gaps, "\n".join(sorted(set(gaps)))

