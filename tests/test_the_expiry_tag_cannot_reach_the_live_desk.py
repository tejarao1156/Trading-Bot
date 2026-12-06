"""W3-CAL C3-2 (DATA-7): the monthly-expiry label is record only, and this fails the build if
anything on the trading path comes to read it.

The four functions of ``tbot.market_calendar`` (``is_monthly_opex``, ``is_quad_witching``,
``days_to_monthly_opex``, ``expiry_is_monthly``) are labels for a look-back. A rule that refuses,
sizes or exits differently on an expiry day, or that avoids monthly contracts, would change paper
trading on a sample of n = 3 third Fridays against a floor of 30 (INSUFFICIENT). That needs the
operator's word and its own CLAUDE.md entry. Until then:

1. no module of the live desk (the engine, the risk rules, ``tbot.paper_trading``, the shadow
   strategies' compute, the broker, the shared compute, the app) names any of the four;
2. the only modules that name them are on ``REVIEWED_READERS`` below, which is empty until the
   daily-review line (W3-LEARN, item L3-6 (e)) lands and adds its module in the same commit that
   makes the call;
3. no reviewed reader is on the live desk, and none of them is imported, directly or through
   other modules, by the engine, the risk rules, ``tbot.paper_trading``, the shadow compute or
   the broker.

Read from the parse tree, in the pattern of ``tests/test_parameter_tuner_cannot_reach_the_live_
desk.py``. The detector covers a name import, a star import of the module (``__all__`` carries the
names), a module-attribute access and a ``getattr`` with the name as a string. It cannot see a
name built at run time; a reviewer reads for that.
"""
from __future__ import annotations

import ast
import functools
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PKG = SRC / "tbot"

TAG_NAMES = frozenset({"is_monthly_opex", "is_quad_witching", "days_to_monthly_opex",
                       "expiry_is_monthly"})
CALENDAR_MODULE = "tbot.market_calendar"

# Dotted names of the modules reviewed to READ the tags. Add a module here in the commit that
# makes it call one, and say in the commit what it reads them for. It must be a module that is
# not on the live desk (the tests below fail if it is, or if the closure of the live desk
# reaches it). Today: none. The daily-review line of W3-LEARN (L3-6 (e)) is the first expected.
REVIEWED_READERS: frozenset[str] = frozenset({
    # L3-6 (W3-LEARN, 21 Nov 2026): the daily-review line, the one reader. It prints the label for the day and for each
    # real long_term lot, as a label only. Not on the live desk; nothing on the desk imports it.
    "tbot.research.eod_review_entry_rows",
})

# The live desk, as paths under src/tbot. A directory covers every .py file below it. The
# directories name BOTH homes a module can be in: `risk` and `paper_trading/risk`
# (`test_a_boundary_test_kept_guarding_a_module_path_after_the_module_moved`).
LIVE_DESK_FILES = ("engine.py", "app.py")
LIVE_DESK_DIRS = ("risk", "paper_trading", "shadow_learning/compute", "broker", "compute")
# The roots whose import closure must not reach a reviewed reader. The app is left out of the
# closure on purpose: it wires everything, so its closure is the whole package; the direct-use
# ban above still covers it.
CLOSURE_ROOTS_DIRS = ("risk", "paper_trading", "shadow_learning/compute", "broker")
CLOSURE_ROOTS_FILES = ("engine.py",)


def _module_name(path: pathlib.Path) -> str:
    rel = path.resolve().relative_to(SRC.resolve()).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


@functools.cache
def _all_src() -> dict[str, pathlib.Path]:
    return {_module_name(p): p for p in sorted(PKG.rglob("*.py")) if "__pycache__" not in p.parts}


def _desk_modules() -> dict[str, pathlib.Path]:
    out: dict[str, pathlib.Path] = {}
    for name, path in _all_src().items():
        rel = path.relative_to(PKG).as_posix()
        if rel in LIVE_DESK_FILES or any(rel.startswith(d + "/") for d in LIVE_DESK_DIRS):
            out[name] = path
    return out


def _closure_roots() -> dict[str, pathlib.Path]:
    out: dict[str, pathlib.Path] = {}
    for name, path in _all_src().items():
        rel = path.relative_to(PKG).as_posix()
        if rel in CLOSURE_ROOTS_FILES or any(rel.startswith(d + "/") for d in CLOSURE_ROOTS_DIRS):
            out[name] = path
    return out


def references_a_tag(tree: ast.AST) -> set[str]:
    """The tag names a parsed module reads, by any of the spellings listed in the docstring."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            from_calendar = (node.module in (CALENDAR_MODULE, "market_calendar")
                             or (node.level and (node.module or "").endswith("market_calendar")))
            for alias in node.names:
                if alias.name in TAG_NAMES:
                    found.add(alias.name)
                if alias.name == "*" and from_calendar:
                    found |= TAG_NAMES              # `__all__` carries all four
        elif isinstance(node, ast.alias):
            if node.name.split(".")[-1] in TAG_NAMES:
                found.add(node.name.split(".")[-1])
        elif isinstance(node, ast.Attribute) and node.attr in TAG_NAMES:
            found.add(node.attr)
        elif isinstance(node, ast.Name) and node.id in TAG_NAMES:
            found.add(node.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value in TAG_NAMES:
            found.add(node.value)                    # getattr(module, "is_monthly_opex")
    return found


def _readers() -> dict[str, set[str]]:
    """Every module under src/tbot except the calendar itself that names a tag, and every script."""
    out: dict[str, set[str]] = {}
    for name, path in _all_src().items():
        if name == CALENDAR_MODULE:
            continue
        found = references_a_tag(ast.parse(path.read_text(encoding="utf-8")))
        if found:
            out[name] = found
    for path in sorted((ROOT / "scripts").glob("*.py")):
        found = references_a_tag(ast.parse(path.read_text(encoding="utf-8")))
        if found:
            out[f"scripts/{path.name}"] = found
    return out


# ------------------------------------------------------------------ the import graph
def _imports_of(name: str, path: pathlib.Path) -> set[str]:
    """The tbot modules a module imports, at any depth of the file (a lazy import inside a
    function counts), as dotted names that exist under src/tbot."""
    known = _all_src()
    is_pkg = path.name == "__init__.py"
    base = name.split(".") if is_pkg else name.split(".")[:-1]
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                for i in range(1, len(parts) + 1):
                    if ".".join(parts[:i]) in known:
                        out.add(".".join(parts[:i]))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                anchor = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                target = ".".join([*anchor, *(node.module.split(".") if node.module else [])])
            else:
                target = node.module or ""
            if not target.startswith("tbot"):
                continue
            parts = target.split(".")
            for i in range(1, len(parts) + 1):
                if ".".join(parts[:i]) in known:
                    out.add(".".join(parts[:i]))
            for alias in node.names:
                if f"{target}.{alias.name}" in known:
                    out.add(f"{target}.{alias.name}")
    out.discard(name)
    return out


def closure(roots: dict[str, pathlib.Path]) -> set[str]:
    seen: set[str] = set()
    todo = list(roots)
    known = _all_src()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        todo.extend(_imports_of(name, known[name]) - seen)
    return seen


# ---------------------------------------------------------------------------- the guards
def test_the_expiry_tag_reached_the_live_desk():
    """No module of the live desk names a tag, in any spelling the detector reads."""
    desk = _desk_modules()
    # Not vacuous: the guarded set is the real one (a folder that moved leaves it empty).
    for must in ("tbot.engine", "tbot.app", "tbot.risk.rules", "tbot.broker.base"):
        assert must in desk, f"{must} is not in the guarded set: a folder moved"
    assert any(n.startswith("tbot.paper_trading.risk") for n in desk)
    assert any(n.startswith("tbot.shadow_learning.compute") for n in desk)
    assert len(desk) > 30, len(desk)
    hits = {n: sorted(references_a_tag(ast.parse(p.read_text(encoding="utf-8"))))
            for n, p in desk.items()}
    hits = {n: tags for n, tags in hits.items() if tags}
    assert not hits, (
        f"the live desk reads the monthly-expiry label: {hits}. It is record only; a rule that "
        f"uses it needs the operator's word and a CLAUDE.md entry")


def test_a_module_read_the_expiry_tag_that_nobody_reviewed():
    """The reviewed list is the whole list: a module (or script) that names a tag and is not on
    it fails the build, and a listed module that no longer names one is a stale pin."""
    readers = set(_readers())
    unreviewed = readers - set(REVIEWED_READERS)
    assert not unreviewed, (
        f"{sorted(unreviewed)} read the monthly-expiry label and are not on REVIEWED_READERS "
        f"in {pathlib.Path(__file__).name}. Add the module in the commit that makes the call, "
        f"after a review that it is not on the trading path")
    stale = set(REVIEWED_READERS) - readers
    assert not stale, f"{sorted(stale)} are listed as readers and read nothing"
    for name in REVIEWED_READERS:
        assert name in _all_src(), f"{name} is listed and does not exist"


def test_a_reviewed_reader_was_on_the_live_desk_or_reachable_from_it():
    """A reader of the label may not be a module of the live desk, and the engine, the risk
    rules, ``tbot.paper_trading``, the shadow compute and the broker may not import it, directly
    or through other modules. (Vacuous while the list is empty; the synthetic cases below show the
    check works.)"""
    desk = set(_desk_modules())
    assert not (set(REVIEWED_READERS) & desk), sorted(set(REVIEWED_READERS) & desk)
    reachable = closure(_closure_roots())
    assert not (set(REVIEWED_READERS) & reachable), sorted(set(REVIEWED_READERS) & reachable)


# ------------------------------------------------------- the guard is not decoration
def _refs(source: str) -> set[str]:
    return references_a_tag(ast.parse(source))


def test_the_detector_reads_every_spelling_of_a_tag():
    """Each way a module can name a tag is found; a bystander is not."""
    cases = {
        "from tbot.market_calendar import is_monthly_opex": {"is_monthly_opex"},
        "from tbot.market_calendar import expiry_is_monthly as e": {"expiry_is_monthly"},
        "from tbot import market_calendar as mc\nmc.is_quad_witching(d)": {"is_quad_witching"},
        "import tbot.market_calendar\ntbot.market_calendar.days_to_monthly_opex(d)":
            {"days_to_monthly_opex"},
        "getattr(mc, 'is_monthly_opex')(d)": {"is_monthly_opex"},
        "from tbot.market_calendar import *": set(TAG_NAMES),
        "from .market_calendar import *": set(TAG_NAMES),
        "from tbot.market_calendar import is_trading_day, session_for": set(),
        "from tbot.market_calendar import *\n": set(TAG_NAMES),
        "from other import *": set(),
        "x = 'is_monthly_opex_not_a_tag'": set(),
    }
    for source, expected in cases.items():
        assert _refs(source) == expected, (source, _refs(source))


def test_the_closure_follows_a_lazy_and_a_relative_import(tmp_path, monkeypatch):
    """The closure walk reads an import inside a function and a relative import, so a reader
    reached through either would be found. Built on a synthetic package under tmp_path."""
    pkg = tmp_path / "src" / "tbot"
    (pkg / "risk").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "risk" / "__init__.py").write_text("")
    (pkg / "risk" / "rules.py").write_text("def f():\n    from . import helper\n")
    (pkg / "risk" / "helper.py").write_text("from tbot.reader import line\n")
    (pkg / "reader.py").write_text("from tbot.market_calendar import is_monthly_opex\n")
    (pkg / "market_calendar.py").write_text("")
    me = sys.modules[__name__]
    monkeypatch.setattr(me, "SRC", tmp_path / "src")
    monkeypatch.setattr(me, "PKG", pkg)
    _all_src.cache_clear()
    try:
        # The names are computed from the synthetic files, not typed: a typed dotted name of a
        # module that is not in the real tree is flagged by the moved-module guard
        # (`test_every_module_a_boundary_test_names_exists`).
        rules = pkg / "risk" / "rules.py"
        roots = {_module_name(rules): rules}
        reached = closure(roots)
        helper, reader = _module_name(pkg / "risk" / "helper.py"), _module_name(pkg / "reader.py")
        assert {helper, reader} <= reached, reached
        assert references_a_tag(ast.parse((pkg / "reader.py").read_text())) == {"is_monthly_opex"}
    finally:
        _all_src.cache_clear()
