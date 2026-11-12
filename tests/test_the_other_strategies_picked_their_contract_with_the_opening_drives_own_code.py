"""The other strategies picked their contract with the opening drive's own code.

SEGREGATION-PLAN step 3 (``docs/SEGREGATION-PLAN-2026-11-11.md``, bucket 1c), 11 Nov 2026.

The mistake. ``strategy_space`` (``tbot.shadow_learning.strategy_space.live``) and MACD/RSI
(``tbot.app._macd_rsi_intents``) pick a contract with ``select_contract``, size it with
``drive_budget``, explain an empty pick with ``drive_funnel``, and hand all three a
``DriveReading``. All four lived in ``tbot/shadow_learning/compute/opening_drive.py``, the opening drive's own
module. So a change made there for the opening drive's own reasons also changed what the other
two strategies buy. Nobody had to decide that for it to happen.

The fix. The selection code now lives in ``tbot.compute.contract_selection``, a module that no
strategy owns. It moved unchanged. ``opening_drive`` imports the names back, so every old import
still works: the same objects, never a second copy (the re-export pattern of
``storage.ledger_join`` and ``learning.parameter_tuner``).

What each test holds:

1. The code is defined in the neutral module, and ``opening_drive.py`` defines none of it.
2. ``opening_drive`` hands out the SAME objects, so there is one selection, not two.
3. The neutral module imports no strategy, at runtime or by its source.
4. ``strategy_space``, MACD/RSI and the shadow tools that pick like the drive import the
   selection from the neutral module, not from ``opening_drive``.
5. The neutral module picks exactly what ``select_contract`` picked at 43f05cf on the 1,200
   recorded books (``fixtures/no_contract_funnel_golden_43f05cf.json``), and sizes exactly as
   the drive's budget always did.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import pathlib
import subprocess
import sys

import pytest

import tbot
from tbot.compute import contract_selection as cs
from tbot.shadow_learning.compute import opening_drive as od
from tests._recorded_drive_chains import GOLDEN, scenarios, select_kwargs

SRC = pathlib.Path(tbot.__file__).parent
NEUTRAL = SRC / "compute" / "contract_selection.py"
DRIVE = SRC / "shadow_learning" / "compute" / "opening_drive.py"

MOVED_CODE = ("DriveReading", "DriveFilter", "DriveFunnel", "FunnelStage",
              "select_contract", "drive_budget", "drive_funnel", "lab_budget",
              "book_refusal", "book_captured_at", "liquidity_shortfall")
"""The functions and classes that moved: the three the other strategies call, the reading they
build, and what those three are made of."""

MOVED_VALUES = ("MIN_DTE", "STAGES", "RULE_OF", "BUDGET_SHARE_KEY", "DEFAULT_BUDGET_SHARE",
                "ASSUMED_BOOK_DELAY_S")
"""The module-level values the selection reads, which moved with it."""

REEXPORTED = (*MOVED_CODE, "MIN_DTE", "STAGES", "RULE_OF", "ASSUMED_BOOK_DELAY_S")
"""The moved names that were in ``opening_drive.__all__``: an old import of any of them must
still work. ``BUDGET_SHARE_KEY`` and ``DEFAULT_BUDGET_SHARE`` were never in it; their one outside
reader (``shadow_learning.research.entry_arms``) now reads them from the neutral module."""

STRATEGIES = ("tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi", "tbot.shadow_learning.compute.signal_desk",
              "tbot.paper_trading.compute.long_term", "tbot.paper_trading.risk.long_term_exits", "tbot.shadow_learning.strategy_space")
"""Modules a strategy owns. The neutral module may import none of them."""

CALLERS = ("shadow_learning/strategy_space/live.py", "shadow_learning/strategy_space/backtest.py", "app.py",
           "research/cost_alternatives.py", "shadow_learning/research/entry_arms.py",
           "learning/parameter_candidates.py")
"""Every module outside ``opening_drive`` that picks, sizes or explains a contract the way the
drive does: the strategy space (live and its backtest), MACD/RSI (in ``app.py``) and the shadow
tools that replay the drive's pick."""


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _is_type_checking(node: ast.AST) -> bool:
    test = getattr(node, "test", None)
    return isinstance(node, ast.If) and (
        (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING")
        or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"))


def _runtime_imports(tree: ast.AST) -> list[tuple[str, int]]:
    """Every module an import statement names, skipping ``if TYPE_CHECKING:`` blocks (those are
    read by a type checker only; test 3 proves the runtime half by starting a fresh Python)."""
    out: list[tuple[str, int]] = []

    def visit(node: ast.AST) -> None:
        if _is_type_checking(node):
            for child in node.orelse:          # an ``else`` branch does run
                visit(child)
            return
        if isinstance(node, ast.Import):
            out.extend((a.name, node.lineno) for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return out


def _top_level_definitions(path: pathlib.Path) -> set[str]:
    names: set[str] = set()
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names.update(t.id for t in targets if isinstance(t, ast.Name))
    return names


# ---------------------------------------------------------------------- 1. where it lives
def test_the_selection_code_was_defined_in_the_opening_drives_module():
    """Every moved function and class is defined in the neutral module, and every moved value is
    assigned there. ``opening_drive.py`` defines none of them, so an edit to that file cannot
    reach them."""
    for name in MOVED_CODE:
        assert getattr(cs, name).__module__ == cs.__name__, (
            f"{name} is defined in {getattr(cs, name).__module__}, not the neutral module")
    neutral = _top_level_definitions(NEUTRAL)
    assert set(MOVED_CODE) <= neutral, sorted(set(MOVED_CODE) - neutral)
    assert set(MOVED_VALUES) - {"ASSUMED_BOOK_DELAY_S"} <= neutral, (
        sorted(set(MOVED_VALUES) - neutral))
    drive = _top_level_definitions(DRIVE)
    assert not drive & (set(MOVED_CODE) | set(MOVED_VALUES)), sorted(
        drive & (set(MOVED_CODE) | set(MOVED_VALUES)))


# ------------------------------------------------------------------ 2. one copy, not two
def test_the_opening_drive_kept_a_second_copy_of_the_selection():
    """``opening_drive`` re-exports the neutral module's own objects. A copy would pass test 1's
    name check only if renamed, and would split the selection in two the first time either copy
    was edited; identity is the only proof there is one."""
    for name in REEXPORTED:
        assert getattr(od, name) is getattr(cs, name), (
            f"opening_drive.{name} is not the neutral module's {name}")
        assert name in od.__all__, f"{name} left opening_drive's public names: an old import breaks"
    for name in set(MOVED_VALUES) - set(REEXPORTED):
        mine = getattr(cs, name)
        assert getattr(od, name, mine) is mine, f"opening_drive holds its own {name}"


# --------------------------------------------------------- 3. the neutral module is neutral
def test_the_neutral_module_imported_a_strategy():
    """By source: no import statement in ``contract_selection.py`` names a strategy's module
    (``if TYPE_CHECKING:`` is read by a type checker, never run). By a fresh Python: importing the
    neutral module loads no strategy module, so nothing a strategy's file does at import time,
    and nothing it defines, can reach the selection."""
    tree = ast.parse(NEUTRAL.read_text())
    offenders = [f"{NEUTRAL.name}:{line} imports {mod}" for mod, line in _runtime_imports(tree)
                 if any(_under(mod, s) for s in STRATEGIES)]
    assert not offenders, offenders

    probe = ("import json, os, sys, tbot, tbot.compute.contract_selection;"
             "print(json.dumps([os.path.realpath(tbot.__file__),"
             " sorted(m for m in sys.modules if m.startswith('tbot.'))]))")
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                         timeout=120, check=True)
    where, loaded = json.loads(out.stdout.strip().splitlines()[-1])
    assert where == os.path.realpath(tbot.__file__), (
        f"the child imported {where}, not the code under test")
    reached = [m for m in loaded if any(_under(m, s) for s in STRATEGIES)]
    assert not reached, f"importing the neutral module loaded {reached}"


def test_the_type_only_import_carries_annotations_and_nothing_else():
    """The one ``if TYPE_CHECKING:`` import names the two payload types ``DriveReading`` can
    carry for the opening drive (its chart verdict and trend reading; every other strategy leaves
    both ``None``). Anything more there would be a way back in for a strategy's code."""
    tree = ast.parse(NEUTRAL.read_text())
    blocks = [n for n in ast.walk(tree) if _is_type_checking(n)]
    assert len(blocks) <= 1, "more than one type-only block"
    for block in blocks:
        assert not block.orelse
        for stmt in block.body:
            assert isinstance(stmt, ast.ImportFrom), ast.dump(stmt)
            assert stmt.module == "tbot.shadow_learning.compute.opening_drive", stmt.module
            assert {a.name for a in stmt.names} <= {"ChartVerdict", "TrendStrengthReading"}


# ------------------------------------------------------------------- 4. who imports it
def _drive_aliases(tree: ast.AST) -> set[str]:
    """Names a module binds to the ``opening_drive`` module object itself."""
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "tbot.shadow_learning.compute":
            out.update(a.asname or a.name for a in node.names if a.name == "opening_drive")
        elif isinstance(node, ast.Import):
            out.update(a.asname for a in node.names
                       if a.name == "tbot.shadow_learning.compute.opening_drive" and a.asname)
    return out


def test_strategy_space_and_macd_rsi_still_imported_the_selection_from_the_opening_drive():
    """No caller outside ``opening_drive`` takes a moved name from it: not by ``from ... import``
    and not as an attribute of the module (``od.MIN_DTE``). Then the counter-case: the strategy
    space and ``app.py`` (MACD/RSI) really do import the selection from the neutral module, so
    this cannot pass because a caller stopped calling it."""
    moved = set(MOVED_CODE) | set(MOVED_VALUES)
    offenders = []
    for rel in CALLERS:
        tree = ast.parse((SRC / rel).read_text())
        aliases = _drive_aliases(tree)
        for node in ast.walk(tree):
            if (isinstance(node, ast.ImportFrom) and node.module == "tbot.shadow_learning.compute.opening_drive"):
                offenders += [f"{rel}:{node.lineno} imports {a.name} from opening_drive"
                              for a in node.names if a.name in moved]
            elif (isinstance(node, ast.Attribute) and node.attr in moved
                  and isinstance(node.value, ast.Name) and node.value.id in aliases):
                offenders.append(f"{rel}:{node.lineno} reads {node.value.id}.{node.attr}")
    assert not offenders, "\n".join(offenders)

    wanted = {"select_contract", "drive_budget", "drive_funnel", "DriveReading"}
    for rel in ("shadow_learning/strategy_space/live.py", "app.py"):
        tree = ast.parse((SRC / rel).read_text())
        taken = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                 and n.module == "tbot.compute.contract_selection" for a in n.names}
        assert wanted <= taken, f"{rel} does not import {sorted(wanted - taken)} from the neutral module"


# --------------------------------------------------------- 5. it picks what it always picked
def test_the_neutral_module_picked_differently_from_the_opening_drive():
    """``contract_selection.select_contract`` returns what ``select_contract`` returned at 43f05cf
    on every one of the 1,200 recorded books, with the same contracts asked ``offered`` in the
    same order -- the fixture ``test_the_drive_selection_was_unchanged_by_the_funnel`` holds the
    opening drive's path to, asked of the new path. ``drive_funnel`` agrees with it: an empty pick
    is a funnel with no survivors, and a pick is one of the survivors."""
    golden = json.loads(GOLDEN.read_text())["scenarios"]
    assert len(golden) == 1200
    differ, n, picks, funnels = [], 0, 0, 0
    for s in scenarios():
        seen: list[str] = []
        fn = None
        if s.offer is not None:
            def fn(q, seen=seen, offer=s.offer):
                seen.append(q.occ_symbol)
                return offer(q)
        got = cs.select_contract(s.rec.snapshot, s.reading, **select_kwargs(s, offered=fn))
        now = [got.occ_symbol if got else None, len(seen),
               hashlib.sha1("|".join(seen).encode()).hexdigest()[:12]]
        n += 1
        picks += got is not None
        if golden[s.key] != now:
            differ.append((s.key, golden[s.key], now))
        funnel = cs.drive_funnel(s.rec.snapshot, s.reading, **select_kwargs(s))
        if funnel is not None:
            funnels += 1
            survivors = {q.occ_symbol for q in funnel.survivors}
            assert (got is None) == (not survivors), s.key
            assert got is None or got.occ_symbol in survivors, s.key
    assert n == 1200 and funnels > 0
    assert not differ, f"{len(differ)} of 1200 selections changed: {differ[:3]}"
    assert picks == sum(1 for v in golden.values() if v[0]) >= 300


def test_the_drives_evidence_fingerprint_lost_the_selections_keys():
    """``learning.promotion`` builds the opening drive's evidence fingerprint from the config keys
    its source reads. The selection's reads (the capital, the delta band, the tenor cap, the
    liquidity floors, the decay budget) moved with it, and the first build scanned
    ``opening_drive.py`` alone: the fingerprint dropped them, its value moved for the same
    configuration, and a change to the delta band would no longer have reset the drive's
    evidence. The neutral module is scanned for the drive's path, and is a strategy module."""
    from tbot.learning import promotion as p

    moved = p._literal_config_keys(cs) - p.EXCLUDED_CLAMP_KEYS
    assert {"capital", "single_leg_delta_min", "single_leg_delta_max", "max_dte",
            "min_premium", "theta_budget"} <= moved, sorted(moved)
    assert moved <= p.PATH_KEYS[p.OPENING_DRIVE], sorted(moved - p.PATH_KEYS[p.OPENING_DRIVE])
    assert cs in p._strategy_modules()


@pytest.mark.parametrize(("capital", "live_cap", "share", "want"), [
    (1000.0, None, 1.0, 250.0),          # R2's cap on the declared $1,000 float
    (1000.0, 764.44 * 0.25, 1.0, 191.11),  # the drawn-down float: the live cap binds
    (1000.0, 100.0, 0.5, 50.0),          # a half share applies to the live cap too
    (1000.0, float("nan"), 1.0, 250.0),  # a NaN live cap falls back to the lab budget
])
def test_the_neutral_budget_sized_differently_from_the_drives(capital, live_cap, share, want):
    """The budget the other strategies size from is the drive's own rule, unchanged: the share
    of the tighter of the declared desk cap and the live one (the numbers in ``drive_budget``'s
    own docstring)."""
    cfg = {"capital": capital, "max_position_fraction": 0.25, "max_cost_per_contract": 1e9,
           cs.BUDGET_SHARE_KEY: share}
    assert cs.drive_budget(cfg, live_cap) == pytest.approx(want, abs=0.005)
    assert od.drive_budget is cs.drive_budget
