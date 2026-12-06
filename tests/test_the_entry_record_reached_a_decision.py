"""Nothing that decides reads the entry record of a ``long_term`` buy (LONG-TERM-ENTRY-RECORD, 24 Nov 2026).

The record is record only, and the rule is structural: a module may name the key ``"entry_record"`` only if it is the
proposer that writes it or one of the review readers (the trade card, the end-of-day review and, from 25 Nov 2026, the daily
invariants, which read the record back after the close to check that it is present and whole). A risk rule, the engine, the picker, the exit or a learner that
named it would be deciding on a copy of three shadow readings (SEGREGATION, 11 Nov 2026) and an IV rank under its sample
floor. Adding a reader means adding it HERE, with a reviewer's eyes on it.

**What this cannot see, said plainly:** a key assembled at run time (an f-string, a concatenation, a value read from a
file or a setting) and a reader outside ``src/tbot``. It is a tripwire, not a proof.
"""
from __future__ import annotations

import ast
import pathlib

from tests.test_long_term_cannot_read_a_shadow_strategys_decision import (
    LONG_TERM_DECISION,
    _graph,
    _reaches,
    _trees,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

KEY = "entry_record"

WRITER = "tbot.app"
READERS = ("tbot.research.trade_book", "tbot.research.eod_review", "tbot.research.daily_invariants", "tbot.research.reach_lines")
ALLOWED = {WRITER, *READERS}
"""The proposer writes the key (and drops it from the gate-first alternatives); the trade card, the end-of-day review and the
daily invariants (INV-04, 25 Nov 2026: offline, after the close, it checks that the record is on the order and whole) read it
back for a human. From 26 Nov 2026 the reach lines (``tbot.research.reach_lines``: the reach clause of the card and one line for each
entry order in the evening review, option B) read the record's ``reach`` group the same way. Nothing else."""

NEW_MODULES = (
    "tbot.paper_trading.compute.long_term_entry_record",
    "tbot.learning.long_term_entry_readings",
    "tbot.storage.chain_iv_history",
)

DECIDERS = (*LONG_TERM_DECISION, "tbot.engine", "tbot.risk.rules", "tbot.risk.order", "tbot.risk.exits",
            "tbot.broker.base", "tbot.broker.simulator", "tbot.broker.webull")


def _naming() -> dict[str, list[int]]:
    """Module -> the lines where a string constant equals the key (a docstring that merely mentions it is not a key)."""
    found: dict[str, list[int]] = {}
    for name, (tree, _is_package) in _trees().items():
        lines = [node.lineno for node in ast.walk(tree)
                 if isinstance(node, ast.Constant) and node.value == KEY]
        if lines:
            found[name] = lines
    return found


def test_the_entry_record_reached_a_decision():
    offenders = {m: lines for m, lines in _naming().items() if m not in ALLOWED}
    assert not offenders, f"a module outside the proposer and the readers names the entry record: {offenders}"


def test_the_writer_and_the_readers_still_name_the_key():
    """If a rename makes the check above vacuous, this fails first."""
    naming = _naming()
    assert WRITER in naming, "the proposer no longer writes the key by that name"
    for reader in READERS:
        assert reader in naming, f"{reader} no longer reads the key by that name"


def test_the_decision_modules_cannot_reach_the_entry_record_code():
    """No decider imports, directly or by any number of hops, the three modules that build the record: it can be
    read only through the order's meta, and only by a person."""
    graph = _graph()
    for module in DECIDERS:
        assert module in graph, f"{module} is not under src/tbot any more"
        for target in NEW_MODULES:
            path = _reaches(graph, module, (target,))
            assert not path, f"{module} reaches {target} via: {' -> '.join(path)}"


def test_the_entry_record_imported_a_shadow_module():
    """The three modules (and anything they import) load no shadow module: the copy of three readings is made from plain
    duck-typed objects, so a change to a shadow strategy cannot reach it by an import either."""
    graph = _graph()
    shadow = ("tbot.shadow_learning",)
    for module in NEW_MODULES:
        assert module in graph, f"{module} is not under src/tbot any more"
        path = _reaches(graph, module, shadow)
        assert not path, f"{module} reaches a shadow module via: {' -> '.join(path)}"


def test_the_new_modules_are_imported_only_by_the_proposer_and_each_other():
    """Who imports the record code: ``tbot.app`` (and the readings module, which uses the other two). A new importer is a
    new reader and needs a reviewer."""
    graph = _graph()
    allowed = {WRITER, "tbot.learning.long_term_entry_readings"}
    for target in NEW_MODULES:
        importers = {m for m, edges in graph.items() if target in edges and m != target}
        # a package's own `__init__` (a parent) is not an importer
        importers = {m for m in importers if not target.startswith(m + ".")}
        assert importers <= allowed, f"{target} is imported by {sorted(importers - allowed)}"
