#!/usr/bin/env python3
"""Check every stated requirement against the code, not against memory.

This tool used to have the defect it hunts.

``has(mod, name)`` asked ``hasattr`` after importing the module, which answers
"does this symbol exist", not "does anything use it". ``data/rates.py`` passed
for days: ``TreasuryRates`` is defined, documented and tested, and no line
anywhere in ``src/`` imports it. The validator reported the requirement met
while every pricing call still used the ``r = 0.04`` placeholder the module was
written to replace. ``called(symbol, *files)`` was no better -- a substring
search over a file cannot tell a call from a docstring, a comment, a
``__all__`` entry or a variable that merely shares the name.

It also carried its own copy of the configuration -- ``daily_trading_budget ==
500.0`` and ``max_cost_per_contract == 150.0`` -- which the operator had since
raised to $1,600 and $800. Both checks passed on the day they were written and
were asserting fiction by the time anyone read them. A validator that keeps a
second copy of the truth drifts from it; this one reads the same table the bot
reads and prints the number it found.

What replaced them
------------------

**Wiring is decided by an AST walk from the entry point.** ``CallGraph`` parses
every module in ``src/tbot``, records what each function, method, class and
module body *references by name*, and computes what is reachable from
``tbot.app:main`` and ``tbot.app:build``. A symbol counts as wired only when
something reachable calls it, constructs it, or passes it as a value. An import
alone is not wiring: importing a module runs its body, so the module body is
reachable, but a class defined in it that nobody instantiates is not. Type
annotations are not wiring either -- they are skipped deliberately, because
``client: TreasuryRates | None = None`` names a class without ever creating one.

**Configuration is read from the config the bot runs on**, with provenance:
``tbot.config.DEFAULTS`` merged under the operator's live
``~/.trading-bot/config_cache.json`` (read-only, never written). Where the two
disagree the live value wins and the override is printed, because the live value
is what the bot enforced. Checks assert *relations* that must hold whatever the
numbers are -- the daily budget cannot be below the per-contract cap, or no
trade at the cap can ever be placed -- and assert that the key is actually read
on a reachable path. They no longer assert a remembered constant.

**Every check declares its evidence**, and the summary counts them separately:

    wired      reached from the entry point by a reference the resolver
               placed exactly  (strong)
    behaviour  the check ran the code and asserted on the result  (strong)
    config     read from the live config, relation asserted  (strong)
    ast        a structural property of the parse tree, not a call graph
    wired?     reached only because some reachable code used a method of that
               name  (weak -- it is not evidence about this class)
    text       a string appears in a non-Python asset (HTML/CSS)  (weak)
    file       a file exists  (weak)

A ``wired?``, ``text`` or ``file`` pass proves presence, not wiring, and the
footer says so rather than letting seventy PASS lines imply a working system.

What the second round fixed
---------------------------

An adversarial review took the version above apart and found that it had
reproduced its own defect in a new shape.

**The attribute-name fixpoint was ``hasattr`` in an AST costume.** A method
counted as reached when its class was reachable and anything reachable had used
that attribute name *anywhere*. Three methods injected into ``ExitRules`` that
nothing called came back WIRED -- vouched for by ``PostgresMirror.close``,
``OpenRouterClient.call`` and a single ``.describe()`` in ``_gamma_factor`` --
and none of them appeared in ``--dead``. On the real tree 138 of 1,197 reached
symbols rested on nothing else, and ``proven=True``, the opt-in that refused
this evidence, was used by exactly one of thirty-six checks. It is the default
now, the weak answer is opt-in and labelled ``wired?``, and the symbols that
have only the weak evidence are counted and listed by ``--dead``.

Making the strong answer the default cost one thing and gained another: the
resolver had to learn that a *declared* attribute type names a receiver.
``Application`` is a dataclass whose engine arrives as ``engine: Engine`` with
no default, so ``self.engine.tick()`` -- the trading loop's own heartbeat --
had no resolvable receiver and was matched on the word ``tick``. A declaration
is still not a construction and is never used as one; ``client: TreasuryRates |
None = None`` names the class this file was written about and does not
instantiate it.

**The read-only dashboard check was a coverage regression on a safety rule.**
It parsed decorators and filtered on the decorator's attribute name, so
``@app.api_route("/api/kill", methods=["POST"])`` and
``@app.websocket("/ws/control")`` were both invisible and it answered "1
read-only routes" to a module with a kill switch and a control socket in it.
The substring test it replaced would have caught the first. It now reads the
*built application's* routing table -- the one the server dispatches on, which
no registration form can hide from -- and also fails on a mutating handler that
sits in the module unregistered, because the rule is that the interface cannot
act on the bot, not that it does not happen to today. This is deliberately
stricter than ``tests/test_web.py``'s guard, which intersects ``route.methods``
with the write verbs and therefore cannot see a websocket at all: that guard
passes with a live order-submitting socket on the dashboard. A regression test
next to it now closes that.

**A renamed config key killed the whole tool.** ``build_checks`` had no
try/except and one ``why`` string was eager, so removing a key from
``DEFAULTS`` produced ``KeyError`` and exited by traceback: no table, no
partial result. That rename is precisely the drift this tool exists to catch.
Config access goes through an accessor that cannot raise, ``why`` may be
lazy, and the whole build is wrapped. A rename also used to be masked on the
operator's own machine, because the live cache layers over ``DEFAULTS`` and
still carried the key; a check now reports keys the cache carries that the code
no longer ships.

**The proposer entry point was a hard-coded private closure qualname** inside
``app.py``, the one file the orchestrator merges. Renaming ``_make_proposer``
turned five requirements red with a message about this tool's internals. It is
found by shape now, and where it was found is a row in the table.

Finally, ``--dead`` skipped every method by construction, so "22 unreached
public symbols" was a count over top-level defs only. Methods are included, and
sixteen more turned up.

Usage::

    python scripts/validate_requirements.py            # the table
    python scripts/validate_requirements.py --dead     # unreachable symbols
    python scripts/validate_requirements.py --json     # machine-readable
    python scripts/validate_requirements.py --why tbot.data.rates:TreasuryRates

Exit status is 0 when every check passes, 1 otherwise. ``--dead`` follows the
same contract (CAP-9, ``docs/specs/spec-supervision/SPEC.md``): 0 unless a
symbol is dead and *not* already listed in ``scripts/dead_symbols_baseline.txt``,
which is how a guard that just lost its only caller reddens the build without
every one of this tree's pre-existing, unrelated dead symbols doing the same.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import pathlib
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
PACKAGE = "tbot"


def _venue_halt_stops_everything() -> bool:
    """F4's whole point, asserted rather than described.

    Every other impairment in the ladder leaves closing available, because "a
    bot that loses a data feed and can therefore no longer sell what it already
    holds has the failure exactly backwards". A dead venue is the one case
    where the opposite is true: the position physically lives at the venue, so
    there is no other party to sell it to.

    Checked as a pair, because either half alone is satisfiable by accident: a
    level that refuses both, and an unreachable venue that actually targets it.
    """
    import datetime as _dt

    from tbot.broker.base import VenueHealth
    from tbot.ops.health import (
        CapabilityLadder,
        Level,
        SourceRegistry,
        venue_halt_reason,
    )

    if Level.L0_HALTED.may_close or Level.L0_HALTED.may_open:
        return False
    now = _dt.datetime.now(_dt.UTC)
    reason = venue_halt_reason(
        VenueHealth(connected=False, detail="no answer", checked_at=now), now)
    if not reason:
        return False
    ladder = CapabilityLadder(SourceRegistry())
    target, why = ladder._target(
        now, market_open=True, kill_switch=False,
        has_unpriceable_position=False, venue_halt=reason)
    # And it must be inert when nothing published a reading, which is what
    # every simulator desk looks like.
    if venue_halt_reason(None, now) is not None:
        return False
    return target is Level.L0_HALTED and "venue unreachable" in why

# The console script is ``tbot = tbot.app:main``; ``build`` is the wiring
# function every deployment and every end-to-end test goes through. A symbol
# unreachable from both of these is not in the running system.
ENTRY_POINTS = (f"{PACKAGE}.app:main", f"{PACKAGE}.app:build")

# CAP-9 (docs/specs/spec-supervision/SPEC.md): "a guard that nothing calls
# fails the build rather than passing quietly". ``--dead`` used to print
# exactly that finding and then ``return 0`` regardless, so nothing gating on
# its exit code -- a CI job, a shell ``if``, this repository's own test suite
# -- ever saw it fail. This tree already carries well over a hundred public
# symbols that were never reachable from ``tbot.app`` in the first place (CLI
# tools, research scripts, dataclasses another process reads), so failing on
# *any* dead symbol would redden every future PR for something it did not
# cause. The baseline is the line between "already true" and "just happened":
# a symbol in it is accepted history, one that is not is a regression.
DEAD_BASELINE_PATH = ROOT / "scripts" / "dead_symbols_baseline.txt"


def load_dead_baseline(path: pathlib.Path = DEAD_BASELINE_PATH) -> set[str]:
    """Node ids already accepted as dead, one per line.

    A whole line starting with ``#`` is a comment. A trailing ``# ...`` after
    a node id is also stripped -- REST3-25 round 2 needs a reason (and, for a
    symbol that is dead only until some group's wiring lands, ``pending
    G-<x>``) attached to the entry it explains, not floating on its own line
    where nothing ties it to the symbol it is about.

    A missing file is an empty baseline, not an error and not "nothing is
    dead" -- unknown is not zero. This never raises: it is read on the same
    path a shell script or a pytest collection would call it from, and a
    failing stage here should be a reported symbol, not a traceback.
    """
    try:
        text = path.read_text()
    except OSError:
        return set()
    out: set[str] = set()
    for line in text.splitlines():
        symbol = line.split("#", 1)[0].strip()
        if symbol:
            out.add(symbol)
    return out


_PENDING_RE = re.compile(r"pending\s+(G-\w+)", re.IGNORECASE)


def parse_pending_baseline(path: pathlib.Path = DEAD_BASELINE_PATH) -> dict[str, str]:
    """Baseline entries marked ``# pending G-<x>: ...`` and the group that owns them.

    Most baseline entries are permanent: the symbol is CLI tooling, a
    cross-process dataclass, or code a prior fix superseded -- it will never
    be wired from ``tbot.app`` and the entry never goes stale. A "pending"
    entry is different: it accepts a symbol as dead only until the named
    group's wiring lands, at which point the symbol gets a real caller and
    the baseline line has nothing left to suppress. Nothing in
    ``newly_dead_symbols`` would ever notice that on its own -- an unused
    baseline entry is silently harmless -- so a pending entry needs its own
    check (``test_a_pending_wiring_entry_outlived_its_owner``) that reads
    this map and asks whether the symbol is still actually dead.

    Read separately from ``load_dead_baseline`` so a missing or malformed
    file behaves the same way here: empty, never raising.
    """
    try:
        text = path.read_text()
    except OSError:
        return {}
    pending: dict[str, str] = {}
    for line in text.splitlines():
        if "#" not in line:
            continue
        symbol_part, _, comment = line.partition("#")
        symbol = symbol_part.strip()
        if not symbol:
            continue
        match = _PENDING_RE.search(comment)
        if match:
            pending[symbol] = match.group(1).upper()
    return pending


def newly_dead_symbols(reach: Reachability, baseline: set[str]) -> list[Symbol]:
    """Dead symbols the baseline has not already accepted.

    This is what actually answers CAP-9's success line -- "deleting the
    single call site of any guard in this spec turns the build red" -- for
    any guard, not a hard-coded list of today's: a symbol that was reachable
    yesterday and is not today was not in the baseline yesterday either, so
    it appears here the moment its caller disappears.
    """
    return [s for s in reach.dead_symbols() if s.node_id not in baseline]


# REST3-25 round 3: a script under ``scripts/`` is as real an operator entry
# point as ``tbot.app:main`` -- someone runs ``python scripts/replay_exits_v2.py``
# on purpose, the same way ``tbot`` (the console script) is run on purpose.
# ``CallGraph.build`` only ever parses ``src/<package>``, so a symbol whose
# *only* caller lives in a script had no path into ``reached`` at all, and
# ``--dead`` reported it dead the moment EX-R's replay tooling started calling
# ``single_source_snapshots``/``minute_closes_from_spot`` -- a false positive,
# not a regression (docs/audit/fix-REST3-25-round3-required.md). A symbol with
# *no* caller anywhere -- not in src/, not in scripts/ -- is still exactly as
# dead as before this exists; this only widens where a caller may live.
#
# A caller inside ``tests/`` deliberately does NOT count. A test imports a
# function to exercise it, which proves the function still parses and still
# does what its docstring says -- it does not prove any operator path ever
# reaches it the way running a script does. Counting a test as a caller would
# make "add a unit test" the same as "wire this in", which is the exact
# built-tested-never-called shape CLAUDE.md warns about. Only ``scripts/`` is
# scanned; ``tests/`` never is.
SCRIPTS = ROOT / "scripts"


def script_called_symbols(graph: CallGraph, scripts_dir: pathlib.Path = SCRIPTS,
                          base_entries: Iterable[str] = ENTRY_POINTS) -> tuple[str, ...]:
    """Package symbols any operator script under ``scripts/`` calls, directly
    or through a receiver the script's own import table cannot name.

    ``base_entries`` is taken as a parameter rather than read from the
    module-level ``ENTRY_POINTS`` global, for the same reason ``main()``
    passes ``ENTRY_POINTS`` to ``graph.reachable`` explicitly instead of
    relying on its default: this function's own internal reachability pass
    (below, for the receiver-fallback case) must walk from whatever entries
    the *caller* is actually using -- a caller that repoints
    ``validator.ENTRY_POINTS`` for a synthetic tree (as this file's own
    tests do) would otherwise still have this function silently walk from
    the real ``tbot.app``, which is either a ``KeyError`` against a
    synthetic graph that has no such symbol, or, worse on a graph that
    happens to share names, a silently wrong reachable set.

    Fed into ``CallGraph.reachable`` as *extra* entry points alongside
    ``base_entries``, so the existing reachability walk -- not a second one
    built here -- carries the transitive callees along for free: a script
    calling ``single_source_snapshots`` also makes ``dominant_session_source``
    reachable, because ``single_source_snapshots`` calls it from inside
    ``src/tbot`` exactly like any other call edge the graph already follows.

    Most calls resolve directly (``from tbot.x import y`` then ``y(...)``).
    Some do not: ``summary = replay_cached_sessions(...)`` then
    ``for session in summary.sessions: session.refusals_line()`` calls a real
    method through a receiver this file's own import-table resolution cannot
    type, the exact situation ``CallGraph.resolve`` is in for
    ``book.record(...)`` from inside src/tbot -- and its answer there is the
    same one used here: once a class is reachable, a method of that class
    matching the call's bare name is treated as reached too. That can only
    make a class *already* on the reachable path (from a direct call above)
    gain a method it plainly has a real call site for; it does not invent
    reachability for a class nothing calls in the first place. Iterated to a
    fixpoint because seeding one such method can itself reach a further
    class this same matching then also applies to -- bounded by the graph's
    own size, so this always terminates.

    A script is read for its calls only. Nothing here registers it as a
    module of ``graph`` -- ``graph.modules``/``graph.symbols`` are exactly
    the same object, with exactly the same keys, before and after this runs
    -- so ``--why`` and every other check in this file, which want the plain
    ``tbot.app``-only view, are unaffected.
    """
    if not scripts_dir.is_dir():
        return ()
    this_file = pathlib.Path(__file__).resolve()
    found: set[str] = set()
    fallback_attrs: set[str] = set()
    for path in sorted(scripts_dir.glob("*.py")):
        if path.resolve() == this_file:
            continue          # this file's own callers are not tbot.app's business
        direct, attrs = _direct_calls_from_script(graph, path)
        found |= direct
        fallback_attrs |= attrs
    if not fallback_attrs:
        return tuple(sorted(found))

    entries = frozenset(found)
    base = tuple(base_entries)
    while True:
        reach = graph.reachable(base + tuple(sorted(entries)))
        added: set[str] = set()
        for node_id in reach.reached:
            sym = graph.symbols[node_id]
            if sym.kind != "class":
                continue
            for name, method_id in sym.methods.items():
                if (name in fallback_attrs and method_id not in reach.reached
                        and method_id not in entries):
                    added.add(method_id)
        if not added:
            return tuple(sorted(entries))
        entries = entries | added


def _direct_calls_from_script(graph: CallGraph, path: pathlib.Path) -> tuple[set[str], set[str]]:
    """One script's calls: (directly-resolved node ids, bare fallback names).

    Reuses ``CallGraph._scan_imports`` to build the same local-name -> module
    table a real module in the graph would get -- it only ever writes into
    the throwaway ``ModuleInfo`` passed in, never into ``graph`` itself, so
    calling it here is read-only from the graph's point of view. The AST walk
    below deliberately does *not* use ``CallGraph._walk_body``/``_define``:
    those register every nested function and class they find as a permanent
    symbol of the graph, which would pollute ``graph.symbols`` with entries
    for the script's own local helpers (``_load_session`` and the like) on
    every call. A script's own defs are never what ``--dead`` is asking
    about, so this only needs the calls, found with a plain ``ast.walk``.
    """
    tree = ast.parse(path.read_text(), filename=str(path))
    info = ModuleInfo(name=f"<script:{path.name}>", path=path, tree=tree)
    graph._scan_imports(info)
    found: set[str] = set()
    fallback_attrs: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        dotted = _dotted(node.func)
        if dotted is None:
            continue
        node_id, attr = _resolve_script_dotted(graph, info.imports, dotted)
        if node_id is not None:
            found.add(node_id)
        if attr is not None:
            fallback_attrs.add(attr)
    return found, fallback_attrs


def _resolve_script_dotted(graph: CallGraph, imports: dict[str, str],
                           dotted: str) -> tuple[str | None, str | None]:
    """Resolve one dotted call target through a script's own import table.

    Returns ``(node_id, None)`` when the receiver is a plain, resolvable
    ``tbot`` import (``from tbot.x import y`` then ``y(...)``, or
    ``import tbot.x as m`` then ``m.y(...)``) -- resolved exactly the way it
    would be from inside ``src/tbot``, through the same
    ``CallGraph._from_import``.

    Returns ``(None, name)`` when the call's head is not a known import at
    all -- a local variable, a constructor's return value, a loop variable --
    so its type cannot be read from the script's own text, but ``name`` (the
    call's last dotted component) is still a real method name if the call
    has one. This is deliberately the same weak, name-only answer
    ``CallGraph.resolve`` already gives for ``book.record(...)`` from inside
    src/tbot: not proof of which class, but not silently dropped either.

    Returns ``(None, None)`` for a call proven to have nothing to do with
    ``tbot`` at all -- ``os.path.join(...)``, any import outside the package
    -- so a name like ``join`` is never offered as a fallback candidate for
    an unrelated method that happens to share it.
    """
    if dotted.startswith("."):
        return None, None            # an attribute on an expression -- no receiver to chase
    head, *rest = dotted.split(".")
    target = imports.get(head)
    if target is None:
        return None, (rest[-1] if rest else None)
    node = graph._from_import(target)
    if node is None:
        return None, None            # a non-tbot import: known irrelevant, not a fallback
    for part in rest:
        if node in graph.modules:
            submodule = f"{node}.{part}"
            if submodule in graph.modules:
                node = submodule
                continue
            candidate = f"{node}:{part}"
            if candidate not in graph.symbols:
                return None, rest[-1]
            node = candidate
            continue
        candidate = f"{node}.{part}"
        if candidate not in graph.symbols:
            return None, rest[-1]
        node = candidate
    return (node if node in graph.symbols else None), None


if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


# ==========================================================================
# 1. The call graph
# ==========================================================================

# Called by the interpreter rather than by name, so a class that is constructed
# reaches these without anybody writing the name.
IMPLICIT_METHODS = frozenset({
    "__init__", "__post_init__", "__call__", "__enter__", "__exit__",
    "__aenter__", "__aexit__", "__iter__", "__next__", "__aiter__",
    "__anext__", "__repr__", "__str__", "__eq__", "__hash__", "__len__",
    "__bool__", "__getitem__", "__setitem__", "__contains__", "__lt__",
    "__gt__", "__del__", "__getattr__", "__init_subclass__",
})


@dataclass(frozen=True)
class Site:
    """Where a reference was written, and what kind of reference it was."""

    node: str          # the reachable symbol that made the reference
    lineno: int
    kind: str          # call | reference | import | implicit | entry

    @property
    def module(self) -> str:
        return self.node.partition(":")[0]

    def __str__(self) -> str:
        if self.kind == "entry":
            return "entry point"
        mod, _, qual = self.node.partition(":")
        where = f"src/{mod.replace('.', '/')}.py:{self.lineno}"
        inside = f" in {qual}" if qual else " at import time"
        return f"{self.kind} from {where}{inside}"


@dataclass(frozen=True)
class Ref:
    """A dotted name referenced from inside one symbol."""

    dotted: str
    kind: str          # call | reference
    lineno: int


@dataclass
class Symbol:
    node_id: str
    module: str
    qualname: str      # "" for the module body itself
    kind: str          # module | function | class | method | constant
    lineno: int
    parent: str | None = None
    refs: list[Ref] = field(default_factory=list)
    methods: dict[str, str] = field(default_factory=dict)   # name -> node id
    bases: list[str] = field(default_factory=list)
    # Enough type inference to name the receiver of a method call: locals
    # assigned straight from a constructor, and ``self.x = C(...)`` attributes.
    # Without it ``book.record(...)`` can only be matched by the *name*
    # ``record``, which is how a call to one class's ``record`` would vouch for
    # every other class that happens to have one.
    var_assign: dict[str, str] = field(default_factory=dict)
    attr_assign: dict[str, str] = field(default_factory=dict)
    # Declared, not constructed: ``engine: Engine`` in a dataclass body. Used
    # *only* to give a receiver a type, never to reach the class itself --
    # otherwise ``client: TreasuryRates | None = None`` would report a class
    # nothing instantiates as wired, which is the original sin here.
    attr_annot: dict[str, str] = field(default_factory=dict)


@dataclass
class ModuleInfo:
    name: str
    path: pathlib.Path
    tree: ast.Module
    imports: dict[str, str] = field(default_factory=dict)   # local -> mod | mod:sym
    imported_modules: set[str] = field(default_factory=set)
    class_quals: set[str] = field(default_factory=set)


def _annotation_class(node: ast.AST | None) -> str | None:
    """The class named by an annotation: ``C``, ``C | None``, ``Optional[C]``, ``"C"``.

    Returns the name only. Nothing here treats it as a construction; the caller
    uses it to type a receiver, which is a strictly narrower claim than "this
    class is instantiated somewhere" and is the claim the annotation actually
    makes.
    """
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value                       # a forward reference
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _annotation_class(node.left) or _annotation_class(node.right)
    if isinstance(node, ast.Subscript):
        outer = _dotted(node.value)
        if outer and outer.split(".")[-1] in {"Optional", "Final", "ClassVar"}:
            return _annotation_class(node.slice)
        return None                             # list[C], dict[str, C]: not a receiver
    dotted = _dotted(node)
    if dotted in {"None", "object", "Any"}:
        return None
    return dotted


def _dotted(node: ast.AST) -> str | None:
    """Flatten ``a.b.c`` into ``"a.b.c"``; ``None`` when it is not a plain chain."""
    parts: list[str] = []
    cur: ast.AST = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


class CallGraph:
    """Which symbols in a package are reachable from its entry points.

    Names, not text. ``grep`` for ``TreasuryRates`` finds the class statement,
    the ``__all__`` entry, three mentions in the module docstring and every
    line of its test; the parse tree finds none of those, because none of them
    is a reference in executable code.
    """

    def __init__(self, package: str) -> None:
        self.package = package
        self.modules: dict[str, ModuleInfo] = {}
        self.symbols: dict[str, Symbol] = {}
        self._cache: dict[tuple[str, ...], Reachability] = {}

    # -- construction ------------------------------------------------------
    @classmethod
    def build(cls, src_root: pathlib.Path, package: str) -> CallGraph:
        graph = cls(package)
        pkg_dir = src_root / package.replace(".", "/")
        for path in sorted(pkg_dir.rglob("*.py")):
            rel = path.relative_to(src_root).with_suffix("")
            parts = list(rel.parts)
            if parts[-1] == "__init__":
                parts.pop()
            graph._add_module(".".join(parts), path)
        return graph

    def _add_module(self, name: str, path: pathlib.Path) -> None:
        tree = ast.parse(path.read_text(), filename=str(path))
        info = ModuleInfo(name=name, path=path, tree=tree)
        self.modules[name] = info
        body = Symbol(node_id=name, module=name, qualname="", kind="module", lineno=0)
        self.symbols[name] = body
        self._scan_imports(info)
        self._walk_body(tree.body, body, info)

    def _scan_imports(self, info: ModuleInfo) -> None:
        """Collect every import in the module, including function-local ones.

        Scoping is deliberately flattened: an import inside a function is
        recorded module-wide. That can only make resolution *more* generous,
        and the thing being guarded against -- a symbol nothing references --
        is unaffected by where the import sits.
        """
        for node in ast.walk(info.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        info.imports[alias.asname] = alias.name
                    else:
                        head = alias.name.split(".")[0]
                        info.imports[head] = head
                    if alias.name.split(".")[0] == self.package:
                        info.imported_modules.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level:                       # relative import
                    base = info.name.split(".")
                    base = base[: len(base) - node.level + 1]
                    module = ".".join(base + ([module] if module else []))
                if module.split(".")[0] == self.package:
                    info.imported_modules.add(module)
                for alias in node.names:
                    local = alias.asname or alias.name
                    info.imports[local] = f"{module}:{alias.name}"

    def _walk_body(self, body: list[ast.stmt], owner: Symbol, info: ModuleInfo) -> None:
        for stmt in body:
            self._walk_stmt(stmt, owner, info)

    def _walk_stmt(self, stmt: ast.stmt, owner: Symbol, info: ModuleInfo) -> None:
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            self._define(stmt, owner, info)
            return
        if isinstance(stmt, ast.Import | ast.ImportFrom):
            return                                   # handled by _scan_imports
        if isinstance(stmt, ast.AnnAssign):
            # The annotation is not a use. ``x: TreasuryRates | None = None``
            # names the class and constructs nothing, and reading it as wiring
            # is the exact false PASS this rewrite exists to remove.
            if stmt.value is not None:
                self._walk_expr(stmt.value, owner, info)
            if owner.kind == "module" and isinstance(stmt.target, ast.Name):
                self._declare_constant(stmt.target.id, owner, info, stmt.lineno)
            if owner.kind == "class" and isinstance(stmt.target, ast.Name):
                declared = _annotation_class(stmt.annotation)
                if declared:
                    owner.attr_annot.setdefault(stmt.target.id, declared)
                self._note_field(stmt, owner)
            return
        if isinstance(stmt, ast.Assign):
            self._note_assignment(stmt, owner, info)
            if owner.kind == "module":
                for target in stmt.targets:
                    if isinstance(target, ast.Name):
                        self._declare_constant(target.id, owner, info, stmt.lineno)
        for child in ast.iter_child_nodes(stmt):
            self._walk_expr(child, owner, info)

    def _note_assignment(self, stmt: ast.Assign, owner: Symbol, info: ModuleInfo) -> None:
        """Remember ``x = C(...)`` and ``self.x = C(...)`` so a receiver has a type."""
        if not isinstance(stmt.value, ast.Call):
            return
        dotted = _dotted(stmt.value.func)
        if dotted is None:
            return
        for target in stmt.targets:
            if isinstance(target, ast.Name):
                owner.var_assign.setdefault(target.id, dotted)
                if owner.kind == "class":
                    owner.attr_assign.setdefault(target.id, dotted)
            elif (isinstance(target, ast.Attribute)
                  and isinstance(target.value, ast.Name) and target.value.id == "self"):
                holder = self._enclosing_class(owner)
                if holder is not None:
                    holder.attr_assign.setdefault(target.attr, dotted)

    def _note_field(self, stmt: ast.AnnAssign, owner: Symbol) -> None:
        """``precedent: PrecedentBook = field(default_factory=PrecedentBook)``.

        The dataclass field is where ``LearningLoop`` gets its precedent book,
        so without this the only way to place ``self.precedent.record(...)`` is
        to match the name ``record`` -- and ``drive_log.record(...)`` in
        ``app.py`` then stands as the evidence, which is a call to a different
        class entirely. The *constructor* named in ``default_factory`` is used,
        never the annotation: the annotation would be a promise, and the
        factory is a construction.
        """
        if not isinstance(stmt.value, ast.Call):
            return
        func = _dotted(stmt.value.func)
        assert isinstance(stmt.target, ast.Name)
        if func in {"field", "dataclasses.field"}:
            for kw in stmt.value.keywords:
                if kw.arg == "default_factory":
                    factory = _dotted(kw.value)
                    if factory:
                        owner.attr_assign.setdefault(stmt.target.id, factory)
            return
        if func:
            owner.attr_assign.setdefault(stmt.target.id, func)

    def _enclosing_class(self, sym: Symbol) -> Symbol | None:
        node = sym
        while node.parent is not None:
            node = self.symbols[node.parent]
            if node.kind == "class":
                return node
        return None

    def _declare_constant(self, name: str, owner: Symbol, info: ModuleInfo,
                          lineno: int) -> None:
        node_id = f"{info.name}:{name}"
        if node_id in self.symbols:
            return
        self.symbols[node_id] = Symbol(node_id=node_id, module=info.name,
                                       qualname=name, kind="constant", lineno=lineno)

    def _define(self, stmt: ast.stmt, owner: Symbol, info: ModuleInfo) -> None:
        assert isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        qual = f"{owner.qualname}.{stmt.name}" if owner.qualname else stmt.name
        node_id = f"{info.name}:{qual}"
        if isinstance(stmt, ast.ClassDef):
            kind = "class"
            info.class_quals.add(qual)
        else:
            kind = "method" if owner.kind == "class" else "function"
        sym = Symbol(node_id=node_id, module=info.name, qualname=qual,
                     kind=kind, lineno=stmt.lineno, parent=owner.node_id)
        self.symbols[node_id] = sym
        if owner.kind == "class":
            owner.methods[stmt.name] = node_id

        # Decorators and default arguments are evaluated in the *enclosing*
        # scope, so they belong to the owner. A decorated definition is also
        # registered by the decorator -- ``@app.get("/api/watchlist")`` puts
        # the function on a router -- so the owner reaches it without naming
        # it anywhere else.
        for dec in stmt.decorator_list:
            self._walk_expr(dec, owner, info)
        if stmt.decorator_list:
            owner.refs.append(Ref(qual, "reference", stmt.lineno))

        if isinstance(stmt, ast.ClassDef):
            for base in stmt.bases:
                dotted = _dotted(base)
                if dotted:
                    sym.bases.append(dotted)
                else:
                    self._walk_expr(base, sym, info)
            for kw in stmt.keywords:
                self._walk_expr(kw.value, owner, info)
        else:
            args = stmt.args
            for default in [*args.defaults, *[d for d in args.kw_defaults if d]]:
                self._walk_expr(default, owner, info)

        self._walk_body(stmt.body, sym, info)

    def _walk_expr(self, node: ast.AST, owner: Symbol, info: ModuleInfo) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            self._define(node, owner, info)
            return
        if isinstance(node, ast.Call):
            dotted = _dotted(node.func)
            if dotted:
                owner.refs.append(Ref(dotted, "call", node.lineno))
            else:
                self._walk_expr(node.func, owner, info)
            for arg in node.args:
                self._walk_expr(arg, owner, info)
            for kw in node.keywords:
                self._walk_expr(kw.value, owner, info)
            return
        if isinstance(node, ast.Attribute):
            dotted = _dotted(node)
            if dotted:
                owner.refs.append(Ref(dotted, "reference", node.lineno))
            else:
                # ``Holder().save()`` -- the receiver is an expression, so there
                # is no chain to resolve, but ``save`` is still being called.
                # Dropping it here lost ``Engine.tick`` from the graph once.
                owner.refs.append(Ref(f".{node.attr}", "reference", node.lineno))
                self._walk_expr(node.value, owner, info)
            return
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                owner.refs.append(Ref(node.id, "reference", node.lineno))
            return
        if isinstance(node, ast.arg):
            return                                   # annotations only
        if isinstance(node, ast.AnnAssign):
            if node.value is not None:
                self._walk_expr(node.value, owner, info)
            return
        if isinstance(node, ast.arguments):
            for default in [*node.defaults, *[d for d in node.kw_defaults if d]]:
                self._walk_expr(default, owner, info)
            return
        for child in ast.iter_child_nodes(node):
            self._walk_expr(child, owner, info)

    # -- resolution --------------------------------------------------------
    def _lookup(self, sym: Symbol, name: str) -> str | None:
        """Resolve a bare name as Python would: enclosing scopes, module, imports.

        Class bodies are skipped, because a method does not see its class's
        namespace by bare name -- and treating it as if it did would invent
        wiring, which is the failure being fixed.
        """
        info = self.modules[sym.module]
        parts = sym.qualname.split(".") if sym.qualname else []
        for depth in range(len(parts), -1, -1):
            scope = ".".join(parts[:depth])
            if scope in info.class_quals:
                continue
            candidate = f"{sym.module}:{scope}.{name}" if scope else f"{sym.module}:{name}"
            if candidate in self.symbols:
                return candidate
        target = info.imports.get(name)
        if target is None:
            return None
        return self._from_import(target)

    def _from_import(self, target: str) -> str | None:
        module, sep, symbol = target.partition(":")
        if module.split(".")[0] != self.package:
            return None
        if not sep:
            return module if module in self.modules else None
        submodule = f"{module}.{symbol}"
        if submodule in self.modules:                # ``from tbot.data import rates``
            return submodule
        node_id = f"{module}:{symbol}"
        if node_id in self.symbols:
            return node_id
        return module if module in self.modules else None

    def _receiver_type(self, sym: Symbol, head: str) -> str | None:
        """The class a receiver name holds, when the assignment says so.

        ``self`` resolves to the enclosing class. A local resolves through the
        constructor it was assigned from, in this scope or an enclosing one.
        Anything else is unknown, and unknown is not a guess -- the caller
        falls back to matching the attribute name and the report says so.
        """
        if head == "self":
            holder = self._enclosing_class(sym)
            return holder.node_id if holder is not None else None
        parts = sym.qualname.split(".") if sym.qualname else []
        for depth in range(len(parts), -1, -1):
            scope = ".".join(parts[:depth])
            owner_id = f"{sym.module}:{scope}" if scope else sym.module
            owner = self.symbols.get(owner_id)
            if owner is None:
                continue
            dotted = owner.var_assign.get(head)
            if dotted is not None:
                return self._class_named(owner, dotted)
        return None

    def _class_named(self, sym: Symbol, dotted: str) -> str | None:
        """Resolve a dotted constructor name to a class node, or ``None``."""
        head, *rest = dotted.split(".")
        node = self._lookup(sym, head)
        if node is None:
            return None
        for part in rest:
            candidate = f"{node}:{part}" if node in self.modules else f"{node}.{part}"
            if candidate not in self.symbols:
                return None
            node = candidate
        found = self.symbols.get(node)
        return node if found is not None and found.kind == "class" else None

    def resolve(self, sym: Symbol, dotted: str) -> tuple[str | None, list[str]]:
        """Resolve a dotted reference to a node id, plus the attribute names used.

        The attribute names are the fallback: ``book.record(...)`` cannot be
        resolved without knowing what ``book`` is, so ``record`` is recorded as
        an attribute in use and any method of that name on a *reachable* class
        is treated as called. Approximate by name, never by file text.
        """
        if dotted.startswith("."):
            return None, [dotted[1:]]        # an attribute on an expression
        head, *rest = dotted.split(".")
        node = self._lookup(sym, head)
        if node is None and rest:
            node = self._receiver_type(sym, head)
        if node is None:
            return None, rest[-1:] if rest else []
        for part in rest:
            if node in self.modules:
                submodule = f"{node}.{part}"
                if submodule in self.modules:
                    node = submodule
                    continue
                candidate = f"{node}:{part}"
                if candidate in self.symbols:
                    node = candidate
                    continue
                return None, [rest[-1]]
            candidate = f"{node}.{part}"
            if candidate in self.symbols:
                node = candidate
                continue
            holder = self.symbols.get(node)
            if holder is not None and holder.kind == "class":
                # ``self._precedent`` where ``__init__`` assigned it from a
                # constructor: the receiver's type is known, so the next
                # attribute is a real method call and not a name that matched.
                # Failing that, the declared type: ``Application`` is a
                # dataclass whose engine arrives as ``engine: Engine`` with no
                # default, so ``self.engine.tick()`` -- the trading loop's own
                # heartbeat -- had no resolvable receiver at all and rested on
                # the name ``tick`` matching. A declaration is not a
                # construction, and it is not used as one; it is used here only
                # to say what type the attribute holds.
                source = holder.attr_assign.get(part) or holder.attr_annot.get(part)
                typed = self._class_named(holder, source) if source else None
                if typed is not None:
                    node = typed
                    continue
            # The chain broke. The name that matters is the *last* one --
            # ``self.engine.tick`` is a call to ``tick``, and recording the
            # intermediate ``engine`` instead loses the call entirely, which
            # is how ``Engine.tick`` briefly went missing from the graph while
            # this was being written.
            return node, [rest[-1]]
        return node, []

    # -- reachability ------------------------------------------------------
    def reachable(self, entries: Iterable[str] = ENTRY_POINTS) -> Reachability:
        key = tuple(entries)
        if key in self._cache:
            return self._cache[key]
        result = self._reachable(key)
        self._cache[key] = result
        return result

    def _reachable(self, entries: Iterable[str]) -> Reachability:
        reached: dict[str, Site] = {}
        attrs: dict[str, Site] = {}
        queue: list[str] = []

        def push(node_id: str, site: Site) -> None:
            if node_id in self.symbols and node_id not in reached:
                reached[node_id] = site
                queue.append(node_id)

        for entry in entries:
            if entry not in self.symbols:
                raise KeyError(f"entry point {entry!r} is not defined in {self.package}")
            push(entry, Site(entry, 0, "entry"))

        while True:
            while queue:
                node_id = queue.pop()
                sym = self.symbols[node_id]
                if sym.kind != "module":
                    push(sym.module, Site(node_id, sym.lineno, "import"))
                if sym.kind == "module":
                    info = self.modules[sym.module]
                    for imported in sorted(info.imported_modules):
                        push(imported, Site(node_id, 0, "import"))
                if sym.kind == "class":
                    for base in sym.bases:
                        node, _ = self.resolve(sym, base)
                        if node:
                            push(node, Site(node_id, sym.lineno, "reference"))
                    for name, method_id in sym.methods.items():
                        if name in IMPLICIT_METHODS:
                            push(method_id, Site(node_id, sym.lineno, "implicit"))
                for ref in sym.refs:
                    node, used = self.resolve(sym, ref.dotted)
                    site = Site(node_id, ref.lineno, ref.kind)
                    if node:
                        push(node, site)
                    for attr in used:
                        attrs.setdefault(attr, site)
            # Attribute-name fixpoint: a method is called when its class is
            # reachable and something reachable used that attribute name.
            grew = False
            for node_id in list(reached):
                sym = self.symbols[node_id]
                if sym.kind != "class":
                    continue
                for name, method_id in sym.methods.items():
                    if name in attrs and method_id not in reached:
                        site = attrs[name]
                        push(method_id, Site(site.node, site.lineno,
                                             f"{site.kind} (receiver type not proven)"))
                        grew = True
            if not grew and not queue:
                break

        incoming: dict[str, list[Site]] = {}
        for node_id in reached:
            sym = self.symbols[node_id]
            for ref in sym.refs:
                node, _ = self.resolve(sym, ref.dotted)
                if node:
                    incoming.setdefault(node, []).append(Site(node_id, ref.lineno, ref.kind))
        return Reachability(graph=self, reached=reached, incoming=incoming,
                            attrs=set(attrs))


@dataclass
class Reachability:
    graph: CallGraph
    reached: dict[str, Site]
    incoming: dict[str, list[Site]]
    attrs: set[str]

    def is_wired(self, target: str, *, site_in: Iterable[str] | None = None,
                 proven: bool = True) -> tuple[bool, str]:
        """Is ``target`` constructed or called on a path from the entry point?

        ``proven`` -- the default -- means the symbol was reached by a
        reference the resolver placed exactly. The alternative is the
        attribute-name fixpoint: a method is treated as reached when its class
        is reachable and *anything* reachable used that attribute name. That
        is generous on purpose, because refusing it would report most of a
        codebase dead, but it is not proof of anything and it used to be what
        the word "wired" meant here.

        An adversarial review injected ``close``, ``describe`` and ``submit``
        into ``ExitRules`` -- three methods nothing on earth called -- and all
        three came back WIRED, vouched for by ``PostgresMirror.close``,
        ``_gamma_factor``'s one ``.describe()`` and ``OpenRouterClient.call``.
        On the real tree 138 of 1,197 reached symbols rested on nothing else.
        That is ``hasattr`` in an AST costume: existence reported as wiring,
        which is the defect this whole file exists to remove.

        So the strong answer is the default and the weak one is opt-in, and a
        check that opts out is labelled ``wired?`` and counted with the passes
        that prove presence rather than wiring.
        """
        if target not in self.graph.symbols:
            return False, f"{target} is not defined anywhere in src/"
        site = self.reached.get(target)
        if site is None:
            return False, "defined but never called or constructed from the entry point"
        if proven and not self.incoming.get(target):
            return False, (f"reached only by matching the attribute name, at {site}; "
                           "no call site with a resolvable receiver")
        sites = self.incoming.get(target) or [site]
        if site_in is not None:
            wanted = set(site_in)
            inside = [s for s in sites if s.module in wanted]
            if not inside:
                where = ", ".join(sorted({s.module for s in sites})) or "nowhere"
                return False, f"reached, but not from {sorted(wanted)} -- only from {where}"
            sites = inside
        best = min(sites, key=lambda s: (s.kind != "call", s.module, s.lineno))
        extra = f" (+{len(sites) - 1} more)" if len(sites) > 1 else ""
        return True, f"{best}{extra}"

    def dead_symbols(self, *, include_methods: bool = True) -> list[Symbol]:
        """Public symbols nothing reachable ever uses.

        Methods used to be excluded by construction -- ``"." in qualname`` threw
        away every method and every nested function -- so "22 unreached public
        symbols" was a count over top-level defs and said nothing at all about
        the bodies below them. A method of a class that is itself dead is not
        listed separately: the class is the finding, and listing its eleven
        methods under it would bury the twenty-two.
        """
        out = []
        for node_id, sym in sorted(self.graph.symbols.items()):
            if sym.kind not in {"function", "class", "method"}:
                continue
            if any(part.startswith("_") for part in sym.qualname.split(".")):
                continue
            if sym.kind == "method":
                if not include_methods:
                    continue
                if sym.parent is not None and sym.parent not in self.reached:
                    continue          # its class is the finding, not the method
            elif "." in sym.qualname:
                continue              # a nested function; its owner is the finding
            if node_id not in self.reached:
                out.append(sym)
        return out

    def name_only_symbols(self) -> list[Symbol]:
        """Symbols reached by a matching attribute name and by nothing else.

        Neither wired nor dead: this tool cannot tell which. They never
        appeared in ``--dead``, so the report showed no proof and no warning --
        the quietest way to be wrong. They are a named category now.
        """
        out = []
        for node_id in sorted(self.reached):
            if self.incoming.get(node_id):
                continue
            if "receiver type not proven" not in self.reached[node_id].kind:
                continue
            out.append(self.graph.symbols[node_id])
        return out


# ==========================================================================
# 2. The configuration, from the config the bot runs on
# ==========================================================================

def live_config_path() -> pathlib.Path:
    data_dir = os.environ.get("TBOT_DATA_DIR") or "~/.trading-bot"
    return pathlib.Path(data_dir).expanduser() / "config_cache.json"


@dataclass(frozen=True)
class Setting:
    key: str
    value: object
    source: str
    default: object = None
    age_days: float | None = None      # of the file the value came from

    def __str__(self) -> str:
        return f"{self.key}={self.value!r} ({self.source})"


def _file_age_days(path: pathlib.Path) -> float | None:
    """How long ago the file was last written, or ``None`` if it cannot be read.

    Unknown is not zero: a stat that fails returns ``None`` and the caller says
    "age unknown", it does not report a fresh file.
    """
    import time

    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    return max(0.0, (time.time() - mtime) / 86400.0)


def _env_with_dotenv() -> dict[str, str]:
    """The environment ``app.build`` actually composes with -- read, not written.

    ``build`` calls ``tbot.storage.postgres.load_dotenv()`` before it reads a
    single ``TBOT_*`` variable, precisely because a key set only in ``.env`` --
    the way ``.env.example`` documents every one of them -- used to reach
    ``apply_overlay`` (which read ``os.environ`` after ``load_dotenv``) while
    never reaching ``load_config`` (which read it before), so the pin was
    invisible to the configuration yet still dropped the settings-table row
    for the same key. Measured by the audit ``app.py`` cites: ``.env``
    ``TBOT_MAX_POSITION_FRACTION=0.10`` ran the bot at 0.25. This tool used to
    skip ``load_dotenv`` entirely, so a ``TBOT_*`` pin that lived only in
    ``.env`` printed the stale cache row as live -- the identical defect this
    function's caller exists to remove, just for the undeclared-in-the-shell
    case instead of the exported one.

    ``load_dotenv`` has one contract worth keeping and one side effect worth
    not keeping: it never overwrites a variable already exported, and it
    mutates ``os.environ`` in place -- there is no way to ask what it would
    add without letting it act once. So it runs for real, against the real
    ``os.environ``, and every key it added is deleted again before this
    function returns, restored exactly rather than merely "close": the keys
    it can add are never ones already present, so removing them is not a
    guess. The process's environment is unchanged by the time the caller sees
    it; only the returned ``dict`` carries what ``.env`` would have supplied.
    """
    import contextlib
    import importlib

    postgres = importlib.import_module("tbot.storage.postgres")
    before = set(os.environ)
    with contextlib.suppress(Exception):                 # pragma: no cover - guard
        postgres.load_dotenv()
    added = [key for key in os.environ if key not in before]
    try:
        return dict(os.environ)
    finally:
        for key in added:
            del os.environ[key]


def effective_config(path: pathlib.Path | None = None) -> dict[str, Setting]:
    """``DEFAULTS`` with the operator's live cache layered on top.

    Provenance travels with the value. The live cache is what the running bot
    enforced, so where it disagrees with the shipped default the live value is
    the answer and the default is kept alongside it, not silently dropped.
    Read-only: this function never writes to the operator's data directory,
    and the transient ``.env`` merge in :func:`_env_with_dotenv` leaves
    ``os.environ`` exactly as it found it.

    The cache's *age* travels too. ``config_cache.json`` carries no timestamp
    field of its own -- thirty-eight keys, not one of them temporal -- so a
    cache the bot stopped writing three weeks ago read exactly like one written
    this cycle, and the word "live" was doing work the file could not support.
    The file's mtime is the only clock there is; it is now printed with every
    value that came from it, so a stale table is visibly stale. No threshold is
    invented here: a remembered constant is what the $500/$150 checks were.

    A cache row is not always what ran, and this used to say it was for every
    key. ``config_sync.apply_overlay`` -- what ``app.build`` actually merges
    with -- drops a row for a key the environment pins (a ``TBOT_*`` variable
    on this host outranks a shared settings table), refuses a row that breaks
    a ``RELATIONS`` ordering and reverts it to the value standing before the
    table spoke, and clamps a row that asks prod for more than
    ``PROD_CEILINGS`` allows. None of the three was visible from ``DEFAULTS``
    and the cache alone, so a cache row of 0.90 for ``drawdown_halt_fraction``
    on a prod host printed as "live" here while the bot ran clamped to 0.30.
    The same composition ``build`` runs -- ``.env``, the environment, the
    cache as the overlay, the orderings recheck, the profile clamp -- is run
    here too, read-only, and a key one of those three overruled is labelled
    with the reason rather than credited to the cache.

    The three reasons are told apart by calling the same functions that decide
    them, never by re-deriving the answer from a guess:

    * a pin is ``config.env_set_keys`` -- unchanged from before;
    * a ``RELATIONS`` refusal is found by handing the offered rows to the real
      ``config_table._check_relations`` and seeing which ones it removes,
      after running them through the real ``config.enforce_profile`` first so
      a key that is *both* a ``RELATIONS`` member and a ``PROD_CEILINGS`` key
      (``opening_drive_end_min`` is both) is judged on the value the ordering
      check would actually see, not the raw cache row;
    * a prod ceiling clamp is credited only when the key is even eligible for
      one -- the active profile is prod *and* the key is in
      ``PROD_CEILINGS`` -- because ``enforce_profile`` returns its input
      unchanged on every other profile and touches no other key, so a
      divergence elsewhere can never be this mechanism.

    A divergence that is none of the three is reported as exactly that,
    unspecified, rather than guessed at: crediting the wrong mechanism is the
    defect this function exists to stop repeating.
    """
    import importlib

    config_module = importlib.import_module("tbot.config")
    config_sync = importlib.import_module("tbot.storage.config_sync")
    config_table = importlib.import_module("tbot.storage.config_table")

    defaults = dict(config_module.DEFAULTS)
    settings = {k: Setting(k, v, "config.py DEFAULTS") for k, v in defaults.items()}
    path = path or live_config_path()
    try:
        live = json.loads(path.read_text())
    except (OSError, ValueError):
        return settings
    age = _file_age_days(path)
    stamp = f"written {age:.1f} days ago" if age is not None else "age unknown"

    # `.env` first, then the environment, exactly as `app.build` orders the
    # two reads -- see `_env_with_dotenv`.
    env = _env_with_dotenv()

    # What the bot actually runs with: the same composition `app.build` runs
    # (`load_config` then `apply_overlay` with the cache as the settings-table
    # overlay), computed read-only. `apply_overlay` never raises by its own
    # contract; the guard here is for a future violation of that contract, not
    # for today's -- a malformed cache or environment degrades to crediting
    # every row to the cache (today's behaviour) rather than stopping the tool.
    base_cfg = config_module.load_config(env)
    try:
        enforced = config_sync.apply_overlay(base_cfg, live, env=env)
    except Exception:                                    # pragma: no cover - guard
        enforced = dict(live)
    pinned = config_module.env_set_keys(env)
    profile = config_module.active_profile(env)

    # Which offered rows the settings table's own ordering check would refuse.
    # `enforce_profile` runs first, on a copy holding only the offered rows,
    # so a key that is also a `PROD_CEILINGS` member is judged post-clamp the
    # same way `config_sync._keep_orderings` judges it -- never reimplemented,
    # so this cannot silently drift from what the bot actually enforces. A key
    # not offered falls back to `enforced`, which for an unrefused key is
    # exactly the value `_keep_orderings` would have compared against.
    offered = {k: v for k, v in live.items() if k not in pinned}
    probe = dict(offered)
    try:
        config_module.enforce_profile(probe, env)
        config_table._check_relations(probe, enforced, [])
    except Exception:                                    # pragma: no cover - guard
        probe = dict(offered)
    relations_refused = set(offered) - set(probe)

    for key, value in live.items():
        default = defaults.get(key)
        actual = enforced.get(key, value)
        if key in pinned:
            settings[key] = Setting(
                key, actual,
                f"environment variable TBOT_{key.upper()} overrides the live "
                f"{path.name} value ({value!r}), {stamp} (default {default!r})",
                default, age)
        elif key in relations_refused and actual != value:
            settings[key] = Setting(
                key, actual,
                f"the settings table's own ordering check "
                f"(tbot.storage.config_table.RELATIONS) refused the live "
                f"{path.name} value ({value!r}) for {key} and kept {actual!r}, "
                f"{stamp} (default {default!r})",
                default, age)
        elif (key in defaults and actual != value
              and profile == config_module.PROD
              and key in config_module.PROD_CEILINGS):
            settings[key] = Setting(
                key, actual,
                f"prod ceiling clamps the live {path.name} value ({value!r}), "
                f"{stamp} (default {default!r})",
                default, age)
        elif key in defaults and actual != value:
            settings[key] = Setting(
                key, actual,
                f"the bot ran {actual!r}, not the live {path.name} value "
                f"({value!r}), for {key}, {stamp} (default {default!r}); "
                "not a pin, a RELATIONS refusal or a prod ceiling clamp -- "
                "the reason is unspecified, see config_sync.apply_overlay",
                default, age)
        elif key in defaults and value == default:
            settings[key] = Setting(key, value,
                                    f"config.py DEFAULTS = live cache, {stamp}",
                                    default, age)
        else:
            settings[key] = Setting(key, value,
                                    f"live {path.name}, {stamp} (default {default!r})",
                                    default, age)
    return settings


def orphaned_cache_keys(path: pathlib.Path | None = None) -> tuple[bool, str]:
    """Keys the operator's cache carries that the code no longer ships.

    The live cache layers *over* ``DEFAULTS``, so a key deleted or renamed in
    ``config.py`` goes on answering from the cache on this machine and
    disappears on a fresh install. Renaming ``max_cost_per_contract`` used to
    kill this tool with a ``KeyError``; it now fails a check -- but only where
    no cache masks it, which is not the operator's machine. This is the check
    that sees it there.
    """
    import importlib

    path = path or live_config_path()
    try:
        live = json.loads(path.read_text())
    except (OSError, ValueError):
        return True, (f"no readable live cache at {path}; every value is a shipped "
                      "default and there is nothing to compare")
    defaults = importlib.import_module("tbot.config").DEFAULTS
    orphans = sorted(set(live) - set(defaults))
    if orphans:
        return False, (f"{len(orphans)} key(s) in {path.name} are not in config.py "
                       f"DEFAULTS: {orphans}. They answer on this machine and vanish "
                       "on a fresh install.")
    age = _file_age_days(path)
    stamp = f"written {age:.1f} days ago" if age is not None else "age unknown"
    return True, (f"all {len(live)} keys in {path.name} ({stamp}) are still shipped "
                  "in config.py DEFAULTS")


def config_key_sites(graph: CallGraph, reach: Reachability, key: str) -> list[Site]:
    """Where a config key is actually read, on modules the entry point reaches.

    A key nobody reads is a setting the operator can change with no effect,
    which looks exactly like a working control.
    """
    sites: list[Site] = []
    for module in sorted(reach.reached):
        if module not in graph.modules:
            continue
        for node in ast.walk(graph.modules[module].tree):
            if isinstance(node, ast.Subscript):
                index = node.slice
                if isinstance(index, ast.Constant) and index.value == key:
                    sites.append(Site(module, node.lineno, "reads"))
            elif isinstance(node, ast.Call):
                func = node.func
                if (isinstance(func, ast.Attribute) and func.attr in {"get", "pop"}
                        and node.args and isinstance(node.args[0], ast.Constant)
                        and node.args[0].value == key):
                    sites.append(Site(module, node.lineno, "reads"))
    return sites


# ==========================================================================
# 3. Structural helpers for the assets a call graph cannot see
# ==========================================================================

WRITE_METHODS = frozenset({"post", "put", "patch", "delete"})

# A websocket has no method for ``methods & {"POST", ...}`` to intersect, which
# is how ``@app.websocket("/ws/control")`` taking an order off the socket passed
# both this tool and ``tests/test_web.py``. A bidirectional channel is a write
# path; it is listed here so it is treated as one.
MUTATING = WRITE_METHODS | frozenset({"websocket"})

# LLM-CONSOLE Features 7 and 7b (14 Nov 2026), plus RUN-NOW-TRIGGER (15 Nov 2026): the
# dashboard's deliberate, operator-authorized write routes -- CLAUDE.md section 7's own
# override, never a general loosening of this check. Pinned by exact (method, path) pair, the
# same discipline ``tests/test_no_control_exists_anywhere_on_the_page.py`` already holds the
# page's own markup/JS to for these same actions; a FIFTH write route anywhere, or any of
# these four under a different path or method, is still caught.
WRITE_ROUTES_EXCEPTED: frozenset[tuple[str, str]] = frozenset({
    ("post", "/api/long_term/council_proposals/{key}/apply"),
    ("post", "/api/long_term/council_proposals/{key}/dismiss"),
    ("post", "/api/manual_close/{occ_symbol}/request"),
    ("post", "/api/run_now_request"),
})

# Registrations that put a handler on the app without a method-named decorator.
# Each one was a hole: the first version filtered on the decorator's attribute
# name, so every form below was invisible to it.
OPAQUE_REGISTRARS = frozenset({
    "add_api_route", "add_route", "add_websocket_route", "add_api_websocket_route",
    "include_router", "mount", "add_middleware",
})


def attribute_reads(graph: CallGraph, module: str, attr: str) -> list[Site]:
    """Every place a module reads ``.attr``, from the parse tree.

    A refactor renames a line; it does not delete the attribute access. The
    text check this replaced looked for the literal
    ``ceiling = result.level.confidence_ceiling``, and reported the capability
    ceiling as unwired the day someone inlined it into a call.
    """
    sites: list[Site] = []
    for node in ast.walk(graph.modules[module].tree):
        if isinstance(node, ast.Attribute) and node.attr == attr:
            sites.append(Site(module, node.lineno, "reads"))
    return sites


def http_routes(graph: CallGraph, module: str) -> list[tuple[str, str, int]]:
    """(method, path, lineno) for every route decorator in a module.

    ``@app.get`` and friends name the method in the decorator. Two other forms
    do not, and both were invisible to the version of this function that
    filtered on the attribute name alone:

    * ``@app.api_route("/api/kill", methods=["POST"])`` -- the method is a
      keyword argument, and a POST kill switch declared this way was reported
      as "1 read-only routes, no POST/PUT/PATCH/DELETE decorator";
    * ``@app.websocket("/ws/control")`` -- there is no method at all, and the
      handler can take an order off the socket in either direction.
    """
    named = WRITE_METHODS | {"get", "head", "options"}
    routes: list[tuple[str, str, int]] = []
    tree = graph.modules[module].tree
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                continue
            attr = dec.func.attr.lower()
            path = ""
            if dec.args and isinstance(dec.args[0], ast.Constant):
                path = str(dec.args[0].value)
            if attr in named:
                routes.append((attr, path, dec.lineno))
            elif attr in {"websocket", "websocket_route"}:
                routes.append(("websocket", path, dec.lineno))
            elif attr in {"api_route", "route"}:
                declared = _declared_methods(dec)
                if declared is None:
                    # ``methods=`` built somewhere else. Unknown is not "GET".
                    routes.append(("unknown", path, dec.lineno))
                else:
                    routes.extend((m, path, dec.lineno) for m in declared)
    return routes


def _declared_methods(dec: ast.Call) -> list[str] | None:
    """The ``methods=["POST"]`` list off a decorator, or ``None`` when unreadable."""
    for kw in dec.keywords:
        if kw.arg != "methods":
            continue
        if not isinstance(kw.value, ast.List | ast.Tuple | ast.Set):
            return None
        out = []
        for element in kw.value.elts:
            if not isinstance(element, ast.Constant) or not isinstance(element.value, str):
                return None
            out.append(element.value.lower())
        return out
    return ["get"]          # FastAPI's default when ``methods`` is omitted


def opaque_registrations(graph: CallGraph, module: str) -> list[tuple[str, int]]:
    """Calls that mount a handler without a method-named decorator to read."""
    found: list[tuple[str, int]] = []
    for node in ast.walk(graph.modules[module].tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in OPAQUE_REGISTRARS):
            found.append((node.func.attr, node.lineno))
    return found


def live_routes(module: str) -> list[tuple[str, str, str]] | None:
    """(method, path, description) from the *built* application.

    The authority on what the dashboard exposes is the routing table, not the
    decorators: ``include_router``, ``mount`` and anything registered at
    runtime never pass through a decorator this file can parse. ``None`` when
    the application cannot be built, and the caller then says which weaker
    evidence it fell back to rather than reporting a clean pass.
    """
    import importlib

    try:
        api = importlib.import_module(module)
        app = api.create_app(api.DashboardState())
    except Exception:
        return None
    out: list[tuple[str, str, str]] = []
    for route in getattr(app, "routes", []):
        kind = type(route).__name__
        path = str(getattr(route, "path", getattr(route, "path_format", "?")))
        methods = getattr(route, "methods", None)
        if methods:
            out.extend((m.lower(), path, kind) for m in sorted(methods))
        elif kind in {"WebSocketRoute", "APIWebSocketRoute"}:
            out.append(("websocket", path, kind))
        elif kind == "Mount":
            inner = type(getattr(route, "app", None)).__name__
            # ``StaticFiles`` answers GET and HEAD and refuses everything else.
            method = "get" if inner == "StaticFiles" else "unknown"
            out.append((method, path, f"{kind}({inner})"))
        else:
            out.append(("unknown", path, kind))
    return out


def config_keys_in(graph: CallGraph, module: str, function: str) -> set[str]:
    """Every config key one top-level function reads.

    Used where two implementations of a gate have to stay in step. Comparing
    the keys is not the same as comparing the logic, and it is not claimed to
    be -- it is the part that can be checked mechanically, and it is the part
    that moved when the premium floor changed.
    """
    keys: set[str] = set()
    for node in ast.walk(graph.modules[module].tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if node.name != function:
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Subscript) and isinstance(inner.slice, ast.Constant):
                if isinstance(inner.slice.value, str):
                    keys.add(inner.slice.value)
            elif (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute)
                  and inner.func.attr == "get" and inner.args
                  and isinstance(inner.args[0], ast.Constant)
                  and isinstance(inner.args[0].value, str)):
                keys.add(inner.args[0].value)
    return keys


def returned_expressions(graph: CallGraph, module: str, function: str) -> list[str]:
    """The source of every ``return`` in one function, rebuilt from the tree.

    ``ast.unparse`` of the actual return expression, which is not the same as
    searching the file for a string: a return inside a comment does not exist,
    and a rename that keeps the structure still reads correctly.
    """
    out: list[str] = []
    for node in ast.walk(graph.modules[module].tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if node.name != function:
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Return) and inner.value is not None:
                out.append(ast.unparse(inner.value))
    return out


def asset_text(*paths: str) -> str:
    return "\n".join((ROOT / p).read_text() for p in paths if (ROOT / p).exists())


# ==========================================================================
# 4. The checks
# ==========================================================================

APP = f"{PACKAGE}.app"
API = f"{PACKAGE}.web.api"
ENGINE = f"{PACKAGE}.engine"
UI = "src/tbot/web/static/index.html"

# ``wired?`` is deliberately not in here: it is a symbol reached only because
# some reachable code used a method of that name, which proves presence and not
# wiring, and the footer counts it with the string matches.
STRONG = {"wired", "behaviour", "config", "ast"}

# The function that turns a snapshot into order intents. "Reaches the DECISION"
# is asked from here, not from ``main``, because reaching ``main`` is nearly
# free. The name used to be hard-coded as ``tbot.app:_make_proposer.propose``,
# a private closure qualname inside the one file the orchestrator merges;
# renaming ``_make_proposer`` to ``_build_proposer`` -- two occurrences, no
# behaviour change -- turned five requirements red with a message naming this
# tool's internals rather than the requirement. It is found by shape now.
PROPOSER_HINT = f"{PACKAGE}.app:_make_proposer.propose"


def proposer_entry(graph: CallGraph, package: str = PACKAGE) -> tuple[str | None, str]:
    """The proposer's node id and how it was found.

    Order: the exact name; then the only ``*.propose`` defined in ``app``; then
    nothing. ``Application.run_once`` is deliberately *not* a fallback -- it
    sits above the proposer, so asking "does volatility reach the decision"
    from there is a materially weaker question, and silently answering a weaker
    question is how a validator comes to agree with everything.
    """
    app_module = f"{package}.app"
    hint = f"{app_module}:_make_proposer.propose"
    if hint in graph.symbols:
        return hint, f"the named factory closure {hint}"
    candidates = sorted(
        node for node, sym in graph.symbols.items()
        if sym.module == app_module and sym.kind == "function"
        and sym.qualname.endswith(".propose"))
    if len(candidates) == 1:
        return candidates[0], (f"found by shape: the only *.propose in {app_module} "
                               f"is {candidates[0]}")
    if candidates:
        return candidates[0], (f"found by shape, ambiguously: {len(candidates)} "
                               f"*.propose in {app_module}, took {candidates[0]}")
    return None, (f"no proposer entry point: {app_module} defines no *.propose and "
                  f"{hint} is gone")


@dataclass
class Check:
    name: str
    evidence: str
    run: Callable[[], tuple[bool, str]]
    notable: bool = False
    """A pass whose *detail* carries a live choice, not just a verdict.

    The fresh-mark check passes either way and reports which basis the engine
    acts on in its detail line. Flipping ``get_marks`` from ``m.recorded`` to
    ``m.value`` changes what the bot trades on and moves no PASS/FAIL, and
    ``--quiet`` used to swallow the only line that said so. The operator's eye
    is on the status column, so a notable detail is never suppressed.
    """


@dataclass
class Result:
    name: str
    evidence: str
    ok: bool
    detail: str
    notable: bool = False


def _direction(title: str) -> str:
    """Run the real resolver on a real headline, rather than grep for its name."""
    import datetime as dt

    from tbot.compute.polarity import direction_for_cluster
    from tbot.data.news import EventClass, NewsCluster, NewsItem

    now = dt.datetime.now(dt.UTC)
    event = EventClass.RECALL if "recall" in title.lower() else EventClass.DELIVERIES
    cluster = NewsCluster(
        cluster_id="v", event_class=event,
        items=[NewsItem(news_id="1", source="cnbc", title=title,
                        published_ts=now, origin_domain="cnbc.com")])
    return direction_for_cluster(cluster)


class CheckBuilder:
    """Accumulates checks, and owns what each kind of evidence is allowed to mean.

    These used to be closures inside ``build_checks``, which made them
    unreachable from a test: the only way to exercise ``wired`` was to run the
    whole table against the real repository, so *dropping* ``proven=True`` from
    a check left all thirty-two tests green. A helper nothing can test is the
    same "built, tested, never called" shape the tool hunts for, one level up.
    """

    def __init__(self, reach: Reachability, config: dict[str, Setting],
                 graph: CallGraph | None = None) -> None:
        self.reach = reach
        self.config = config
        self.graph = graph if graph is not None else reach.graph
        self.checks: list[Check] = []

    # -- configuration access ---------------------------------------------
    def setting(self, key: str) -> Setting:
        """Never raises. A key that is gone is a finding, not a stack trace.

        ``build_checks`` had no try/except and this f-string was eager::

            f"below max_cost_per_contract={config['max_cost_per_contract'].value!r}"

        so renaming the key in ``DEFAULTS`` produced ``KeyError`` out of
        ``build_checks`` -- no table, no partial result, exit by traceback.
        That rename is exactly the drift this tool exists to catch and it died
        instead of reporting it.
        """
        found = self.config.get(key)
        if found is not None:
            return found
        return Setting(key, None, "absent from config.py DEFAULTS and the live cache")

    # -- the kinds of evidence --------------------------------------------
    def wired(self, name: str, target: str, *, site_in: Iterable[str] | None = None,
              proven: bool = True) -> None:
        """Reachable from the entry point by a reference the resolver placed.

        ``proven=False`` accepts the attribute-name fixpoint instead, and the
        check is labelled ``wired?`` so nobody reads it as the strong answer.
        """
        evidence = "wired" if proven else "wired?"
        self.checks.append(Check(
            name, evidence,
            lambda t=target, s=site_in, pr=proven: self.reach.is_wired(
                t, site_in=s, proven=pr)))

    def path(self, name: str, source: str | None, target: str) -> None:
        """``target`` must be reachable from ``source``, not merely from main().

        This is what "reaches the DECISION" has to mean. The old check for it
        was ``"read_gamma_regime" in src(APP)`` and it passed on a *comment* in
        ``app.py`` that mentions the function by name -- the call itself is two
        modules away, in ``marketview.build_view``.

        ``source=None`` means the proposer could not be located at all. That is
        one diagnostic about this tool, not five silent failures about the
        trading loop.
        """
        def run(source=source, target=target) -> tuple[bool, str]:
            if source is None:
                return False, ("the proposer entry point could not be located, so "
                               "this requirement was not checked -- see 'The "
                               "proposer entry point is where this tool looks'")
            try:
                sub = self.graph.reachable((source,))
            except KeyError as exc:
                return False, str(exc)
            ok, detail = sub.is_wired(target)
            return ok, f"from {source}: {detail}"
        self.checks.append(Check(name, "wired", run))

    def shared(self, name: str, target: str,
               sources: tuple[str | None, ...]) -> None:
        """One implementation, reached from every path that must agree.

        "Engine and dashboard share one direction resolver" was
        ``"direction_for_cluster" in src(APP) and ... in src(API)``, and
        ``app.py`` does not contain the name at all -- the engine reaches the
        resolver two modules away, through ``marketview.build_view``. The check
        failed while the property it names held, which is the same failure as
        passing while it does not: the answer does not depend on the code.
        """
        def run(target=target, sources=sources) -> tuple[bool, str]:
            if any(source is None for source in sources):
                return False, "the proposer entry point could not be located"
            simple = target.partition(":")[2]
            twins = sorted(node for node, sym in self.graph.symbols.items()
                           if sym.qualname == simple and sym.kind in {"function", "class"})
            if len(twins) > 1:
                return False, f"{len(twins)} definitions of {simple}: {', '.join(twins)}"
            details = []
            for source in sources:
                try:
                    sub = self.graph.reachable((source,))
                except KeyError as exc:
                    return False, str(exc)
                ok, detail = sub.is_wired(target)
                if not ok:
                    return False, f"not reachable from {source}: {detail}"
                details.append(f"{source} -> {detail}")
            return True, "one definition; " + "; ".join(details)
        self.checks.append(Check(name, "wired", run))

    def reads_attr(self, name: str, module: str, attr: str) -> None:
        def run(module=module, attr=attr) -> tuple[bool, str]:
            sites = attribute_reads(self.graph, module, attr)
            if not sites:
                return False, f"{module} never reads .{attr}"
            first = sites[0]
            return True, (f".{attr} read at src/{module.replace('.', '/')}.py:"
                          f"{first.lineno} (+{len(sites) - 1} more)")
        self.checks.append(Check(name, "ast", run))

    def behaviour(self, name: str, fn: Callable[[], object], detail: str = "") -> None:
        def run(fn=fn, detail=detail) -> tuple[bool, str]:
            try:
                value = fn()
            except Exception as exc:
                return False, f"raised {type(exc).__name__}: {exc}"
            return bool(value), detail or f"evaluated to {value!r}"
        self.checks.append(Check(name, "behaviour", run))

    def text(self, name: str, needle: str, *paths: str) -> None:
        def run(needle=needle, paths=paths) -> tuple[bool, str]:
            body = asset_text(*paths)
            found = needle in body
            where = ", ".join(paths)
            return found, (f"{needle!r} present in {where}" if found
                           else f"{needle!r} absent from {where}")
        self.checks.append(Check(name, "text", run))

    def file_exists(self, name: str, path: str) -> None:
        def run(path=path) -> tuple[bool, str]:
            exists = (ROOT / path).exists()
            return exists, f"{path} {'exists' if exists else 'is missing'}"
        self.checks.append(Check(name, "file", run))

    def raw(self, name: str, evidence: str,
            fn: Callable[[], tuple[bool, str]], *, notable: bool = False) -> None:
        self.checks.append(Check(name, evidence, fn, notable))

    def config_read(self, name: str, key: str,
                    predicate: Callable[[object], bool] | None = None,
                    why: str | Callable[[], str] = "", *,
                    against: str | None = None) -> None:
        """A live setting, read on a reachable path, satisfying a relation.

        ``why`` may be a callable, because the eager version of it is what
        killed the whole tool when a key was renamed.

        ``against`` names the other key a relation compares to. Rule 2 says
        never mix sources inside one snapshot: ``daily_trading_budget >=
        max_cost_per_contract`` can put a live operator value on one side and a
        shipped default on the other, and the verdict said so about the
        left-hand side only. Both provenances travel now, and when they differ
        the detail says the comparison spans two sources.
        """
        def run(key=key, predicate=predicate, why=why, against=against) -> tuple[bool, str]:
            setting = self.config.get(key)
            if setting is None:
                return False, f"{key} is not in config.py DEFAULTS or the live cache"
            other = self.setting(against) if against else None
            if other is not None and other.value is None:
                return False, (f"{setting} -- cannot be compared: {other.source}")
            sites = config_key_sites(self.graph, self.reach, key)
            if not sites:
                # A setting nothing reads is a dial connected to nothing, which
                # looks exactly like a working control. Deleting this guard used
                # to leave every test green.
                return False, f"{setting} -- but no reachable module reads the key"
            if predicate is not None and not predicate(setting.value):
                reason = why() if callable(why) else why
                return False, f"{setting} -- {reason}"
            first = sites[0]
            where = (f"read at src/{first.module.replace('.', '/')}.py:{first.lineno} "
                     f"(+{len(sites) - 1} more)")
            if other is None:
                return True, f"{setting}, {where}"
            spans = ("; the two sides of this relation come from two sources"
                     if other.source != setting.source else "")
            return True, f"{setting} vs {other}, {where}{spans}"
        self.checks.append(Check(name, "config", run))


def build_checks(reach: Reachability, config: dict[str, Setting]) -> list[Check]:
    graph = reach.graph
    builder = CheckBuilder(reach, config, graph)
    checks = builder.checks
    wired = builder.wired
    path = builder.path
    shared = builder.shared
    reads_attr = builder.reads_attr
    behaviour = builder.behaviour
    text = builder.text
    file_exists = builder.file_exists
    config_read = builder.config_read
    cfg = builder.setting

    PROPOSER, proposer_how = proposer_entry(graph)
    builder.raw(
        "The proposer entry point is where this tool looks", "ast",
        lambda: (PROPOSER is not None, proposer_how))

    # -- news --------------------------------------------------------------
    wired("Options only, no stock", f"{PACKAGE}.risk.rules:r12_defined_risk_only")
    wired("News: multi-source scraping", f"{PACKAGE}.data.sources:NEWS_SOURCES")
    behaviour("News: at least ten sources configured",
              lambda: len(__import__("tbot.data.sources", fromlist=["x"]).NEWS_SOURCES) >= 10)
    wired("News: confidence from reliability+corroboration",
          f"{PACKAGE}.data.news:score_cluster")
    wired("News: scheduled vs unscheduled", f"{PACKAGE}.data.events:classify_timing")
    path("News: reaches the DECISION", PROPOSER, f"{PACKAGE}.data.news:score_cluster")

    # -- gamma and flow ----------------------------------------------------
    wired("GEX computed", f"{PACKAGE}.compute.gex:compute_gex")
    wired("GEX: gamma flip level", f"{PACKAGE}.compute.gex:zero_gamma_level")
    wired("GEX: per-expiry walls (not pooled)", f"{PACKAGE}.compute.gex:walls_for_expiry")
    path("GEX: reaches the DECISION", PROPOSER, f"{PACKAGE}.compute.gex:read_gamma_regime")
    wired("Flow table with premium/best buy/sell", f"{PACKAGE}.compute.flow:compute_flow")
    wired("Forward view per-expiry", f"{PACKAGE}.compute.contracts:forward_table")

    # -- chart -------------------------------------------------------------
    wired("Candles: 5-minute bars", f"{PACKAGE}.data.bars:YahooBarClient")
    wired("Candles: Webull 1-minute bars",
          f"{PACKAGE}.data.webull_bars:WebullBarBook")
    wired("MACD implemented", f"{PACKAGE}.compute.indicators:macd")
    wired("RSI implemented", f"{PACKAGE}.compute.indicators:rsi")
    wired("MACD/RSI reach the DECISION", f"{PACKAGE}.compute.regime:read_regime",
          site_in={APP, ENGINE})
    file_exists("Indicator edge MEASURED not assumed",
                "docs/research/indicator-edge-measured.md")
    wired("Volatility: implied vs realised",
          f"{PACKAGE}.compute.volatility:assess_volatility")
    path("Volatility reaches the DECISION", PROPOSER,
         f"{PACKAGE}.compute.volatility:assess_volatility")

    # -- the operator's limits, read from the config the bot runs on --------
    config_read("Capital, as configured", "capital",
                lambda v: isinstance(v, int | float) and v > 0, "must be a positive number")
    config_read("Daily budget covers one contract at the cap", "daily_trading_budget",
                lambda v: v >= (cfg("max_cost_per_contract").value or 0),
                lambda: f"below {cfg('max_cost_per_contract')}: no trade at the cap "
                        "could ever be placed",
                against="max_cost_per_contract")
    config_read("Max trades/day, as configured", "max_trades_per_day",
                lambda v: isinstance(v, int) and v > 0, "must be a positive whole number")
    config_read("Per-contract cap fits the per-position cap", "max_cost_per_contract",
                lambda v: v <= (cfg("capital").value or 0)
                * (cfg("max_position_fraction").value or 0),
                lambda: f"exceeds {cfg('max_position_fraction')} of {cfg('capital')}",
                against="capital")
    behaviour("Act threshold is the operator's 0.75 outside learning mode",
              lambda: __import__("tbot.compute.decision", fromlist=["x"]).ACT_THRESHOLD
              == 0.75)
    config_read("Learning-mode threshold sits below the act threshold",
                "learning_act_threshold",
                lambda v: v < __import__("tbot.compute.decision",
                                         fromlist=["x"]).ACT_THRESHOLD,
                "is not below ACT_THRESHOLD, so learning mode is not the lower bar")
    wired("Act threshold reaches the ranker", f"{PACKAGE}.compute.decision:ACT_THRESHOLD",
          site_in={APP, API, f"{PACKAGE}.compute.watchlist"})
    builder.raw("Live cache keys are all still shipped in DEFAULTS",
                "config", orphaned_cache_keys)

    # -- direction ---------------------------------------------------------
    wired("Confidence is DIRECTIONAL", f"{PACKAGE}.compute.watchlist:Watch")
    behaviour("Can buy CALLS (was impossible)",
              lambda: _direction("Tesla beats delivery estimates with record volume") == "up")
    behaviour("Can buy PUTS",
              lambda: _direction("Tesla recalls 200,000 Model Y over brake defect") == "down")
    shared("Engine and dashboard share one direction resolver",
           f"{PACKAGE}.compute.polarity:direction_for_cluster",
           (PROPOSER, f"{API}:create_app"))

    # -- exits -------------------------------------------------------------
    wired("EXIT logic exists", f"{PACKAGE}.risk.exits:should_exit")
    wired("Exits wired into the engine", f"{PACKAGE}.engine:Engine._run_exits")
    reads_attr("Exits run on may_close not may_open", ENGINE, "may_close")
    wired("Time decay computed", f"{PACKAGE}.compute.watchlist:Watch.decay_per_day")

    # -- learning ----------------------------------------------------------
    wired("Learning loop: records decisions", f"{PACKAGE}.learning.loop:LearningLoop")
    wired("Learning loop wired to the cycle", f"{PACKAGE}.app:Application._learn")
    text("Learning persists across restart", "lessons.json", "src/tbot/app.py")
    # ``proven``: three classes in this repository have a ``record`` method, and
    # ``drive_log.record(...)`` in app.py was standing as the evidence that the
    # precedent book gets written. The receiver has to be resolvable.
    wired("Precedent book written, not just read",
          f"{PACKAGE}.learning.precedent:PrecedentBook.record", proven=True)
    wired("Calibration has a caller", f"{PACKAGE}.learning.calibration:calibrate")

    # -- potential buys ----------------------------------------------------
    wired("Potential buys module", f"{PACKAGE}.compute.watchlist:build_watchlist")
    builder.raw("Potential buys API endpoint", "ast",
                lambda: route_check(graph, "/api/watchlist"))
    text("Potential buys UI panel", "renderWatchlist", UI)
    text("Potential buys shows decay", "decay_fraction", UI)
    wired("Potential buys two-sided",
          f"{PACKAGE}.compute.watchlist:build_two_sided_watchlist")

    # -- resilience --------------------------------------------------------
    wired("Resilience: supervisor", f"{PACKAGE}.ops.supervisor:Supervisor")
    wired("Resilience: watchdog", f"{PACKAGE}.ops.supervisor:Watchdog")
    wired("Resilience: checkpoint", f"{PACKAGE}.ops.supervisor:Checkpoint")
    wired("Resilience: auto-restart at OS level", f"{PACKAGE}.ops.service:install")
    wired("Resilience wired into serve", f"{PACKAGE}.ops.supervisor:Supervisor",
          site_in={APP})

    # -- storage and dashboard --------------------------------------------
    wired("Storage: history writers exist", f"{PACKAGE}.storage.history:record_snapshot")
    wired("Storage writers CALLED", f"{PACKAGE}.storage.history:record_snapshot",
          site_in={APP, ENGINE})
    text("Dashboard: black/orange HUD", "#ff9d3d", UI)
    builder.raw("Dashboard read-only (no order path)", "behaviour",
                lambda: read_only(graph))

    # -- models, docs ------------------------------------------------------
    wired("Free models only / no paid", f"{PACKAGE}.llm.router:FreeFirstRouter")
    file_exists("CLAUDE.md rules file", "CLAUDE.md")
    file_exists("PRD: decision loop", "docs/PRD-decision-loop.md")
    file_exists("PRD: potential buys", "docs/PRD-potential-buys.md")
    file_exists("PRD: feature integration", "docs/PRD-feature-integration.md")

    # -- free sources added 2026-09-04 -------------------------------------
    # This row used to check for a third, independent chain source
    # (Nasdaq's), which was the "no single point of failure" answer for
    # option prices. The operator's 2026-09-27 decision (design
    # docs/audit/DESIGN-webull-only-2026-09-27.md §0) knowingly overrides
    # that: Cboe's delayed chain, the Nasdaq chain and the Yahoo chain are
    # removed entirely, and Webull is the only option-chain source. The
    # check below states what is now true instead of failing on what
    # deliberately no longer is -- checking for the deleted client here
    # would print a FAIL the moment app.py stops wiring it (WO-C), even
    # though every test is green, which is exactly the drift this tool
    # exists to catch stated backwards.
    wired("Option chain: Webull only, by recorded override "
          "(design §0 -- no single point of failure knowingly waived for "
          "option prices; the degraded mode is the capped entry freshness "
          "and the bounded ladder escalation the same design specifies)",
          f"{PACKAGE}.data.webull_chain:WebullChainBuilder")
    wired("Daily bars from a ToS-clean source",
          f"{PACKAGE}.data.bars:StockAnalysisBarClient")
    wired("Risk-free rate from the Treasury, not a constant",
          f"{PACKAGE}.data.rates:TreasuryRates")
    behaviour("Yahoo gated behind an explicit operator decision",
              lambda: not __import__("tbot.data.bars", fromlist=["x"]).yahoo_allowed())
    text("A 304 no longer deletes a feed's news", "_LAST_ITEMS", "src/tbot/data/sources.py")

    # -- the venue halt (F4) -----------------------------------------------
    # The operator's decision: if the venue goes down mid-session, halt
    # everything until it returns. Two things have to hold, and neither is
    # provable by reading one file.
    wired("Venue halt reaches the trading decision",
          f"{PACKAGE}.ops.health:venue_halt_reason", site_in={ENGINE})
    behaviour(
        "A venue halt stops EXITS as well as entries",
        lambda: _venue_halt_stops_everything(),
        "L0_HALTED refuses may_close as well as may_open, and an unreachable "
        "venue targets L0 -- every other impairment leaves closing available")

    # -- decision-path invariants -----------------------------------------
    reads_attr("Capability ceiling reaches the decision", APP, "confidence_ceiling")
    text("Structural (no-news) path cannot crash",
         "if best_cluster and best_cluster.items", "src/tbot/app.py")
    def liquidity_gate() -> tuple[bool, str]:
        """The proposer must use R3's predicate, and R3 must not drift from it.

        ``r3_liquidity_gate`` does not call ``passes_liquidity`` -- it applies
        the same three limits inline on a fully-formed intent -- so this cannot
        be a reachability question alone. What can be checked mechanically is
        that there is one predicate, that the proposer path reaches it, and
        that R3 reads exactly the same config keys. It does not claim the two
        bodies are equivalent, and says so.
        """
        target = f"{PACKAGE}.risk.rules:passes_liquidity"
        twins = sorted(node for node, sym in graph.symbols.items()
                       if sym.qualname == "passes_liquidity" and sym.kind == "function")
        if len(twins) != 1:
            return False, f"{len(twins)} definitions of passes_liquidity: {twins}"
        if PROPOSER is None:
            return False, "the proposer entry point could not be located"
        ok, detail = graph.reachable((PROPOSER,)).is_wired(target)
        if not ok:
            return False, f"the proposer does not reach the shared predicate: {detail}"
        gate = config_keys_in(graph, f"{PACKAGE}.risk.rules", "passes_liquidity")
        rule = config_keys_in(graph, f"{PACKAGE}.risk.rules", "r3_liquidity_gate")
        if gate != rule:
            return False, (f"R3 reads {sorted(rule)} and the shared predicate reads "
                           f"{sorted(gate)}; they can now disagree")
        return True, (f"one predicate, reached from the proposer ({detail}); R3 enforces "
                      f"the same keys {sorted(gate)} (keys, not bodies, are compared)")

    builder.raw("Proposer and R3 share ONE liquidity gate", "ast", liquidity_gate)
    behaviour("Exit target and stop are symmetric",
              lambda: (lambda r: r.target_fraction == r.stop_fraction)(
                  __import__("tbot.risk.exits", fromlist=["x"]).ExitRules()))
    text("Negative data age is clamped", "max(0.0, age)", "src/tbot/data/chain.py")
    behaviour("Headline polarity handles negation",
              lambda: __import__("tbot.compute.polarity", fromlist=["x"]).read_polarity(
                  "Tesla does not miss estimates").direction == "up")
    behaviour("Gamma regime admits UNKNOWN",
              lambda: str(__import__("tbot.compute.gex", fromlist=["x"])
                          .GammaRegime.UNKNOWN) == "unknown")

    # -- the delayed chain, corrected to the live underlying ---------------
    def fresh_marks() -> tuple[bool, str]:
        """The correction is computed; which basis the engine acts on is *reported*.

        Not asserted. The chain is 15 minutes delayed and ``shift_marks``
        corrects a mark to the live underlying, but ``get_marks`` returns
        ``m.recorded`` on purpose -- correcting the exit trigger while the fill
        still prices off the stale bid flatters the paper result and would not
        fill on a venue. So the check requires the correction to be computed
        and then states which basis is live, because a validator that failed
        when the flag was flipped would be asserting a decision rather than
        checking one.
        """
        ok, detail = reach.is_wired(f"{PACKAGE}.compute.freshmark:shift_marks",
                                    site_in={APP})
        if not ok:
            return False, f"the delayed book is never corrected: {detail}"
        returns = returned_expressions(graph, APP, "get_marks")
        basis = "a basis this check could not read"
        for expr in returns:
            if ".recorded" in expr:
                basis = "the recorded basis -- the correction is observable and inert"
            elif ".value" in expr:
                basis = "the corrected basis -- the shift is live"
        return True, f"{detail}; get_marks returns {basis}"

    builder.raw("Fresh-mark correction computed on the delayed book", "ast",
                fresh_marks, notable=True)

    # -- the suite and this tool ------------------------------------------
    file_exists("End-to-end test exists", "tests/test_end_to_end.py")
    text("End-to-end test is hermetic", "regime_reader = None", "tests/test_end_to_end.py")
    file_exists("Requirement validator in repo", "scripts/validate_requirements.py")
    file_exists("Requirement validator has tests", "tests/test_validate_requirements.py")

    return checks


def route_check(graph: CallGraph, path: str, module: str = API) -> tuple[bool, str]:
    """A route exists when a decorator registers it, not when the path is a string."""
    routes = http_routes(graph, module)
    hits = [r for r in routes if r[1] == path]
    if not hits:
        return False, f"no route decorator for {path} in {module}"
    method, _, lineno = hits[0]
    return True, f"{method.upper()} {path} at src/{module.replace('.', '/')}.py:{lineno}"


def read_only(graph: CallGraph, module: str = API) -> tuple[bool, str]:
    """No route may mutate, and no channel may carry an instruction inward.

    House rule 7: an interface that can act on the bot is a second path to
    trading that bypasses the risk engine.

    This has now been wrong twice in opposite directions. The original was
    ``"POST" not in src(API).upper()``, which a docstring could fail and
    ``add_api_route`` could pass. The replacement parsed decorators and
    filtered on the decorator's *attribute name*, so it waved through both

        @app.api_route("/api/kill", methods=["POST"])
        @app.websocket("/ws/control")

    and said "1 read-only routes" while doing it -- a coverage regression on a
    safety rule, worded more confidently than the thing it replaced.

    So the primary evidence is now the built application's routing table, the
    same table the ASGI server dispatches on, which no registration form can
    hide from. The parse tree is the degraded mode for when the app cannot be
    built, and it says so instead of reporting a clean pass. It is deliberately
    stricter than ``tests/test_web.py``'s guard, which intersects
    ``route.methods`` with the write verbs and therefore cannot see a
    websocket, because a ``WebSocketRoute`` has no ``methods`` at all.
    """
    # The exception is scoped to the REAL api module by name, never bare (method, path):
    # a synthetic test module reusing these exact strings to probe for a bypass must still
    # be caught, so it is, here.
    excepted = WRITE_ROUTES_EXCEPTED if module == API else frozenset()
    routes = live_routes(module)
    declared = http_routes(graph, module)
    handlers = [r for r in declared if (r[0] in MUTATING or r[0] == "unknown")
               and (r[0], r[1]) not in excepted]
    if routes is not None:
        bad = [(m, path, kind) for m, path, kind in routes
              if m in MUTATING and (m, path) not in excepted]
        unknown = [(m, path, kind) for m, path, kind in routes if m == "unknown"]
        if bad:
            listed = ", ".join(f"{m.upper()} {path} [{kind}]" for m, path, kind in bad)
            return False, f"the built application exposes a write path: {listed}"
        if unknown:
            listed = ", ".join(f"{path} [{kind}]" for _, path, kind in unknown)
            return False, (f"the built application mounts something this check cannot "
                           f"read the methods of: {listed}")
        if handlers:
            # The routing table is authoritative about what is exposed *today*
            # and blind to what is one call away. A mutating handler sitting in
            # an unregistered helper, or behind ``if os.environ.get(...)``, is a
            # second path to trading with the wiring left out, and the rule is
            # that the interface cannot act on the bot -- not that it does not
            # happen to today.
            listed = ", ".join(f"{m.upper()} {path or '?'} (line {ln})"
                               for m, path, ln in handlers)
            return False, (f"the built routing table is clean, but {module} defines a "
                           f"mutating handler: {listed}")
        return True, (f"{len(routes)} method/path pairs on the built application, "
                      "every one of them GET/HEAD/OPTIONS or one of the "
                      f"{len(excepted)} pinned, operator-authorized write routes; no "
                      "websocket, no mount that answers anything else, and the module "
                      "declares no OTHER mutating handler even unregistered")

    # -- degraded mode: the parse tree ------------------------------------
    declared = http_routes(graph, module)
    writes = [r for r in declared
             if r[0] in MUTATING and (r[0], r[1]) not in excepted]
    if writes:
        listed = ", ".join(f"{m.upper()} {path} (line {ln})" for m, path, ln in writes)
        return False, (f"{module} could not be built; from the parse tree, "
                       f"mutating routes present: {listed}")
    opaque = opaque_registrations(graph, module)
    if opaque:
        listed = ", ".join(f"{name} (line {ln})" for name, ln in opaque)
        return False, (f"{module} could not be built; {listed} registers a handler "
                       "without a decorator this check can read")
    unreadable = [r for r in declared if r[0] == "unknown"]
    if unreadable:
        listed = ", ".join(f"{path} (line {ln})" for _, path, ln in unreadable)
        return False, (f"{module} could not be built, and its methods= is not a "
                       f"literal list: {listed}")
    return True, (f"{module} could not be built -- from the parse tree only, "
                  f"{len(declared)} read-only routes and no opaque registration. "
                  "This is the weaker evidence: a route added at runtime is "
                  "invisible to it.")


# ==========================================================================
# 5. Report
# ==========================================================================

def checks_or_the_reason_there_are_none(reach: Reachability,
                                        config: dict[str, Setting]) -> list[Check]:
    """Build the table, or one loud FAIL saying why it could not be built.

    ``build_checks`` is defensive now -- a missing config key is a finding, not
    a ``KeyError`` -- but the belt is worth a brace: a tool whose job is to
    report drift must never answer a drifting repository with a traceback and
    no table.
    """
    try:
        return build_checks(reach, config)
    except Exception as exc:
        reason = f"build_checks raised {type(exc).__name__}: {exc}"
        return [Check("The validator can build its own checks", "meta",
                      lambda reason=reason: (False, reason))]


def run_checks(checks: list[Check]) -> list[Result]:
    results = []
    for check in checks:
        try:
            ok, detail = check.run()
        except Exception as exc:
            ok, detail = False, f"check itself raised {type(exc).__name__}: {exc}"
        results.append(Result(check.name, check.evidence, bool(ok), detail,
                              check.notable))
    return results


def render(results: list[Result], *, verbose: bool = True) -> str:
    lines = [f"{'REQUIREMENT':<56}{'EVIDENCE':<11}STATUS", "-" * 82]
    for result in results:
        status = "PASS" if result.ok else "** FAIL **"
        lines.append(f"{result.name:<56}{result.evidence:<11}{status}")
        # A failure's reason and a notable pass's detail survive --quiet. The
        # reason a check failed is the only useful thing about it, and --quiet
        # used to drop it, leaving a bare "** FAIL **" with nothing to act on.
        if (not result.ok or result.notable
                or (verbose and result.evidence in {"wired", "config", "ast", "wired?"})):
            lines.append(f"    {result.detail}")
    ok = sum(r.ok for r in results)
    bad = len(results) - ok
    weak = sum(1 for r in results if r.ok and r.evidence not in STRONG)
    lines.append("-" * 82)
    lines.append(f"{ok} pass, {bad} fail out of {len(results)}")
    lines.append(f"{weak} of the {ok} passes rest on a string match or a file existing, "
                 "which proves presence and not wiring.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--dead", action="store_true",
                        help="list public symbols the entry point never reaches")
    parser.add_argument("--why", metavar="MODULE:SYMBOL",
                        help="explain the wiring verdict for one symbol")
    parser.add_argument("--quiet", action="store_true", help="table only, no details")
    args = parser.parse_args(argv)

    graph = CallGraph.build(SRC, PACKAGE)
    # Passed explicitly rather than relying on ``reachable``'s default: a
    # default argument is bound once, at class-definition time, so a caller
    # that repoints the module-level ``ENTRY_POINTS`` (as the CAP-9 tests do,
    # to run this same ``main()`` against a synthetic tree) would otherwise
    # silently keep reaching from ``tbot.app`` no matter what it set.
    reach = graph.reachable(ENTRY_POINTS)

    if args.why:
        ok, detail = reach.is_wired(args.why)
        print(f"{args.why}: {'WIRED' if ok else 'NOT WIRED'} -- {detail}")
        if not ok:
            weak_ok, weak_detail = reach.is_wired(args.why, proven=False)
            if weak_ok:
                print(f"  reached, but only by name: {weak_detail}")
        return 0 if ok else 1

    if args.dead:
        # REST3-25 round 3: a script under scripts/ is an operator entry point
        # too, so it is added to the graph's entries here rather than reusing
        # the plain ``reach`` above -- ``--why`` and every other check in this
        # file keep the ``tbot.app``-only view, on purpose (see
        # ``script_called_symbols``'s docstring).
        op_entries = tuple(ENTRY_POINTS) + script_called_symbols(graph, SCRIPTS, ENTRY_POINTS)
        dead_reach = graph.reachable(op_entries)
        dead = dead_reach.dead_symbols()
        where = " or ".join(ENTRY_POINTS) + ", or a script under scripts/"
        top = [s for s in dead if s.kind != "method"]
        methods = [s for s in dead if s.kind == "method"]
        print(f"{len(top)} public top-level symbols are never reached from {where}:")
        for sym in top:
            print(f"  {sym.node_id:<58} src/{sym.module.replace('.', '/')}.py:{sym.lineno}")
        print(f"\n{len(methods)} public methods of reachable classes are never reached:")
        for sym in methods:
            print(f"  {sym.node_id:<58} src/{sym.module.replace('.', '/')}.py:{sym.lineno}")
        unproven = dead_reach.name_only_symbols()
        print(f"\n{len(unproven)} symbols are reached only because some reachable code "
              "used a method of that name.\nThey are neither wired nor dead: this tool "
              "cannot tell which.")
        for sym in unproven:
            site = dead_reach.reached[sym.node_id]
            print(f"  {sym.node_id:<58} {site}")

        # CAP-9: report is not enough, the exit code has to move. A symbol
        # already in the baseline is accepted history (this tree's own 127+
        # pre-existing dead symbols); anything else here just lost its only
        # caller, which is the "guard nothing calls" defect this flag exists
        # to catch.
        # Passed explicitly for the same reason ``ENTRY_POINTS`` is above: a
        # default argument is bound once, at def time, and would otherwise
        # ignore a repointed ``DEAD_BASELINE_PATH``.
        baseline = load_dead_baseline(DEAD_BASELINE_PATH)
        new_dead = newly_dead_symbols(dead_reach, baseline)
        if new_dead:
            rel_baseline = (DEAD_BASELINE_PATH.relative_to(ROOT)
                             if DEAD_BASELINE_PATH.is_relative_to(ROOT)
                             else DEAD_BASELINE_PATH)
            print(f"\n{len(new_dead)} symbol(s) are dead and NOT in {rel_baseline}: "
                  "something reachable lost its only caller.")
            for sym in new_dead:
                print(f"  {sym.node_id:<58} src/{sym.module.replace('.', '/')}.py:{sym.lineno}")
            print("\nIf this was on purpose, add the symbol(s) to the baseline. If it "
                  "was not, restore the call site -- this is CAP-9: a guard with no "
                  "caller must fail the build, not pass quietly.")
        return 1 if new_dead else 0

    config = effective_config()
    results = run_checks(checks_or_the_reason_there_are_none(reach, config))
    if args.json:
        print(json.dumps([r.__dict__ for r in results], indent=2))
    else:
        print(render(results, verbose=not args.quiet))
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
