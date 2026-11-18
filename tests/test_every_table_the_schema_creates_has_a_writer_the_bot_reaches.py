"""WIRING-A3-GUARD: a table the schema creates and nothing writes must redden the build.

The mistake, found by the 13 Oct 2026 wiring audit
(``docs/audit/research/wiring-audit-2026-10-13.md``, DEAD item 3): the
``reflection`` table has sat in ``schema.sql`` since the first commit with no
INSERT, UPDATE or SELECT anywhere in the repository, and eight more tables are
in the same state (``flow_interval``, ``strategy``, ``strategy_version``,
``position``, ``source_reliability``, ``model_call``, ``quota_ledger``,
``heartbeat``). Nothing in the build noticed. A table that exists, is mirrored
to Postgres empty and is read as "nothing has happened" is the same defect as
every other component here that was "built, tested and never called"
(CLAUDE.md, working practice). ``test_every_endpoint_the_api_serves_has_a_
reader_in_the_page`` is the model: it fails the build rather than asking anyone
to remember.

What the guard does
-------------------

1. **Inventory.** Every ``CREATE TABLE`` in every ``*.sql`` file under ``src/``
   (today only ``storage/schema.sql``), plus every ``CREATE TABLE`` written in a
   Python string under ``src/`` (the LLM spend ledger, the quota ledger, the
   promotion store, the Postgres queue and ``bot_config`` all create their own).
   **Except the tables of a database of its own** (:data:`OWN_DATABASES`, G12
   repair, 17 Nov 2026): the rule loop's nightly keeps 12 tables in
   ``rule_loop.sqlite3``, a file the bot never opens and whose writers run from
   ``scripts/rule_loop.py``. They were read as tables of the LIVE database and
   reported as 12 dead ones. A declared module's tables are listed apart
   (``Analysis.own_tables``) and are never dead tables of the live database;
   the guard still fails when a declared module's file name is the live file's,
   when its path function does not use that name, when it makes no table, or
   when one of its table names is also a table of the live database. A table
   created anywhere else is a live table, declared or not.
2. **Writers.** An AST walk of ``src/`` (never ``tests/``, never ``scripts/``)
   finds every string that is an ``INSERT``, ``INSERT OR ...``, ``REPLACE INTO``
   or ``UPDATE ... SET`` naming a table, folding f-strings, ``+`` and ``%``
   concatenations first, and every ``X.write(<table>, <row>)`` call (the Postgres
   mirror's one generic writer). Docstrings and bare strings are not statements.
3. **Reached.** Each statement is attributed to the function (or module-level
   constant) that holds it, and that symbol must be reachable from
   ``tbot.app:main`` / ``tbot.app:build`` by a reference the validator's
   resolver placed. The reachability is ``scripts/validate_requirements.py``'s
   own ``CallGraph`` -- this file does not carry a second copy of it. A symbol
   reached only because some reachable code used a method of the same name is
   NOT reached (the validator's own "receiver type not proven" rule).
4. **Created rows.** Only a statement that can create a row counts (INSERT,
   REPLACE, upsert, the mirror's ``write``). An ``UPDATE`` of rows nobody ever
   inserts leaves the table empty.

The baseline, and why it can only shrink
----------------------------------------

``scripts/dead_tables_baseline.txt`` lists the tables already known to have no
writer the bot reaches, one per line, each with a tagged reason::

    reflection  # no-writer: the reflection LOG lives in lessons.json ...
    capital_event  # writer-not-reached: written by `python -m tbot.capital` ...

The guard fails when (a) a table has no reachable writer and is not listed (a
new dead table), (b) a listed table now has a reachable writer (a stale line:
the baseline shrinks as tables get wired), (c) a listed table no longer exists,
(d) the tag no longer says what the code says (``no-writer`` beside a statement
that now exists but nobody calls is a writer *built and never called*, which is
exactly the thing to notice), and (e) a line has no reason.

What this does not prove
------------------------

It proves a reachable statement names the table. It does not prove the
statement runs on every cycle, that its rows are read by anyone, or that a
value written is right. SQL assembled at run time (a table name held in a
variable) is invisible to it; those sites are listed (``Analysis.dynamic``) and
can only make a table look dead (loud), never wired (silent). A writer reached
through ``getattr`` or a string-keyed dispatch is not seen either, for the same
reason. A table created by a tool outside ``src/`` is not in the inventory.
The tables of a declared own database are not checked for a writer here at
all: the loop writes them through ``loop_db.insert_rows(conn, "<table>", ...)``,
a name held in a variable, which this scan cannot see. Their own tests
(``tests/test_rule_loop_db.py``, ``tests/test_rule_loop_nightly.py``) pin the
tables and prove the nightly writes rows to them.
"""

from __future__ import annotations

import ast
import dataclasses
import functools
import importlib.util
import pathlib
import re
import shutil
import sys
import textwrap
from collections.abc import Iterable, Sequence

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
PACKAGE = "tbot"
SCRIPTS = ROOT / "scripts"
VALIDATOR_PATH = SCRIPTS / "validate_requirements.py"
BASELINE_PATH = SCRIPTS / "dead_tables_baseline.txt"

LIVE_DATABASE_FILE = "tbot.sqlite3"
"""The live database's file name (``config.load_config`` joins it to ``data_dir``)."""


@dataclasses.dataclass(frozen=True)
class OwnDatabase:
    """A module whose ``CREATE TABLE`` string makes the tables of a database file of its own.

    ``module`` is the repository path (``src/...py``) of the module that holds the DDL string.
    ``file_constant`` names the module-level string constant that holds the database's file
    name, and ``path_function`` the function that builds the path from it: the declaration is
    true only while that file is not the live one."""

    module: str
    file_constant: str
    path_function: str
    reason: str


OWN_DATABASES = (
    OwnDatabase(
        module="src/tbot/shadow_learning/rules/research/loop_db.py",
        file_constant="DB_NAME", path_function="db_path",
        reason=("the rule loop's nightly keeps its results in <out_dir>/rule_loop.sqlite3 "
                "(plan section 7, rule 7). It is opened by scripts/rule_loop.py, never by "
                "tbot.app, so no table there has a writer the bot reaches, and none is a "
                "table of the live database")),
)
"""The databases the live-table guard does not read as the live one. Declared here, in the
test, never read from the source under test: a module cannot declare itself out of the guard."""


def _load_validator():
    """Import ``scripts/validate_requirements.py`` by path (it is not a package).

    ``sys.modules`` is populated before ``exec_module`` because the script
    defines dataclasses, whose annotations resolve through
    ``sys.modules[cls.__module__]``. The same loader
    ``tests/test_a_guard_with_no_caller_did_not_fail_the_build.py`` uses.
    """
    spec = importlib.util.spec_from_file_location(
        "validate_requirements_wiring_a3", VALIDATOR_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


validator = _load_validator()


@pytest.fixture(autouse=True)
def _no_home_directory(tmp_path_factory, monkeypatch):
    """Nothing here may read the operator's real ``~/.trading-bot``."""
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path_factory.mktemp("no-home")))


# --------------------------------------------------------------------------
# What a SQL statement looks like
# --------------------------------------------------------------------------

# A table name: bare, or quoted, or the placeholder an f-string, a ``.format``
# or a ``%`` left in its place. A placeholder is a *dynamic* target.
_TARGET = r"""["`\[]?(?P<t>[A-Za-z_][A-Za-z0-9_$]*|\{[^{}]*\}|%s)["`\]]?"""
# What may follow the target of an INSERT. Requiring it keeps a log sentence
# ("could not insert into reflection") from being read as a statement.
_TAIL = r"""\s*(?:\(|\bVALUES\b|\bSELECT\b|\bDEFAULT\b|\bWITH\b|\{|%s)"""
_CONFLICT = r"(?:OR\s+(?:ROLLBACK|ABORT|REPLACE|FAIL|IGNORE)\s+)?"

_CREATE = re.compile(
    rf"\bCREATE\s+(?:TEMP(?:ORARY)?\s+|VIRTUAL\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    rf"{_TARGET}\s*(?:\(|\bAS\b|\bUSING\b)", re.IGNORECASE)
_INSERT = re.compile(rf"\bINSERT\s+{_CONFLICT}INTO\s+{_TARGET}{_TAIL}", re.IGNORECASE)
_REPLACE = re.compile(rf"\bREPLACE\s+INTO\s+{_TARGET}{_TAIL}", re.IGNORECASE)
_UPDATE = re.compile(rf"\bUPDATE\s+{_CONFLICT}{_TARGET}\s+SET\b", re.IGNORECASE)

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*\Z")

ROW_VERBS = frozenset({"INSERT", "REPLACE", "WRITE"})
"""The verbs that can bring a row into being. ``UPDATE`` cannot: a table whose
only writer is an UPDATE has no row for it to change."""

# The generic ``mirror.write(table, row, conflict_key=...)``: the table is the
# first positional argument (or ``table=``). Two arguments are required, which a
# file object's ``write(text)`` and ``os.write(fd, bytes)`` (an int first) never
# meet, so ``fh.write("position")`` is not a write to the ``position`` table.
_WRITE_CALL_NAMES = frozenset({"write"})


def _strip_sql_comments(text: str) -> str:
    """Blank ``--`` and ``/* */`` comments, keeping every character position."""
    def blank(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    text = re.sub(r"/\*.*?\*/", blank, text, flags=re.S)
    return re.sub(r"--[^\n]*", blank, text)


def _fold(node: ast.AST) -> str | None:
    """The text a string-building expression yields, ``{}`` where it is not literal.

    ``f"INSERT INTO {t} (a) VALUES (?)"``, ``"INSERT INTO t " + "(a) VALUES (?)"``,
    ``"INSERT INTO %s (a)" % t`` and ``"INSERT INTO {} (a)".format(t)`` are each
    one statement; reading their pieces separately would miss the target or lose
    the tail that makes it a statement. ``None`` when the node is not text.
    """
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(
            v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "{}"
            for v in node.values)
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Add):
            left, right = _fold(node.left), _fold(node.right)
            if left is None and right is None:
                return None
            return (left if left is not None else "{}") + (right if right is not None else "{}")
        if isinstance(node.op, ast.Mod):
            return _fold(node.left)
        return None
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "format"):
        return _fold(node.func.value)
    return None


def _is_main_guard(test: ast.AST) -> bool:
    """``if __name__ == "__main__":`` -- code that does not run on import."""
    return (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
            and test.left.id == "__name__" and len(test.comparators) == 1
            and isinstance(test.comparators[0], ast.Constant)
            and test.comparators[0].value == "__main__")


MAIN_GUARD = "<main-guard>"
UNRESOLVED = "<unresolved-assignment>"
"""Owner markers for code the call graph has no symbol for and that must not be
read as reached: a string under a main guard, and one bound to a tuple or an
attribute at module level (``A, B = "INSERT ...", "UPDATE ..."``), whose users
cannot be named. Both are *loud* when wrong -- a table looks dead -- never silent."""


class _Finder(ast.NodeVisitor):
    """Every statement, DDL and generic write in one module, with its owner.

    The owner is the call-graph node id the validator would give the code that
    holds the string: ``mod:func``, ``mod:Class.method``, or -- for a string
    assigned to a module-level name -- ``mod:NAME``, which is reached exactly when
    something reachable references ``NAME``. A string at module level that is
    not assigned is the module's own body (it runs on import). A string under
    ``if __name__ == "__main__"`` runs on import never.
    """

    def __init__(self, module: str) -> None:
        self.module = module
        self.scope: list[str] = []
        self.constant_owner: str | None = None
        self.in_main_guard = False
        self.statements: list[tuple[str, str, str, int]] = []   # table, verb, owner, line
        self.ddl: list[tuple[str, int]] = []                    # table, line
        self.dynamic: list[tuple[str, str, int]] = []           # verb, owner, line
        self.write_calls: list[tuple[frozenset[str], str, int]] = []
        self._literals: dict[str, set[str]] = {}
        self._pending_calls: list[tuple[ast.AST, str, int]] = []

    # -- ownership ---------------------------------------------------------
    def _owner(self) -> str:
        if self.in_main_guard:
            return f"{self.module}:{MAIN_GUARD}"
        if self.scope:
            return f"{self.module}:" + ".".join(self.scope)
        return self.constant_owner or self.module

    # -- structure ---------------------------------------------------------
    def run(self, tree: ast.Module) -> None:
        for stmt in tree.body:
            self.constant_owner = None
            names: list[str] = []
            if isinstance(stmt, ast.Assign):
                names = [t.id for t in stmt.targets if isinstance(t, ast.Name)]
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                names = [stmt.target.id]
            if names:
                self.constant_owner = f"{self.module}:{names[0]}"
            elif isinstance(stmt, ast.Assign | ast.AnnAssign | ast.AugAssign):
                self.constant_owner = f"{self.module}:{UNRESOLVED}"
            self.visit(stmt)
        self.constant_owner = None
        for target, owner, line in self._pending_calls:
            names = self._resolve(target)
            if names:
                self.write_calls.append((frozenset(names), owner, line))

    def _enter(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        if not isinstance(node, ast.ClassDef):
            for default in [*node.args.defaults, *[d for d in node.args.kw_defaults if d]]:
                self.visit(default)
        self.scope.append(node.name)
        for stmt in node.body:
            self.visit(stmt)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._enter(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._enter(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._enter(node)

    def visit_If(self, node: ast.If) -> None:
        if _is_main_guard(node.test):
            was, self.in_main_guard = self.in_main_guard, True
            for stmt in node.body:
                self.visit(stmt)
            self.in_main_guard = was
            for stmt in node.orelse:
                self.visit(stmt)
            return
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        if (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            self._literals.setdefault(node.targets[0].id, set()).add(node.value.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if (isinstance(node.target, ast.Name) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            self._literals.setdefault(node.target.id, set()).add(node.value.value)
        self.generic_visit(node)

    # -- strings -----------------------------------------------------------
    def visit_Expr(self, node: ast.Expr) -> None:
        # A bare string is a docstring or a note, never a statement that runs.
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return
        self.generic_visit(node)

    def _text(self, node: ast.AST) -> bool:
        text = _fold(node)
        if text is None:
            return False
        self._sql(text, getattr(node, "lineno", 0))
        return True

    def visit_Constant(self, node: ast.Constant) -> None:
        self._text(node)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        self._text(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if not self._text(node):
            self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in _WRITE_CALL_NAMES:
            table_arg: ast.AST | None = None
            if len(node.args) >= 2:
                table_arg = node.args[0]
            elif node.args == [] and len(node.keywords) >= 2:
                table_arg = next((k.value for k in node.keywords if k.arg == "table"), None)
            if table_arg is not None:
                self._pending_calls.append((table_arg, self._owner(), node.lineno))
        if self._text(node):
            return
        self.generic_visit(node)

    def _resolve(self, arg: ast.AST) -> set[str]:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return {arg.value.lower()}
        if isinstance(arg, ast.Name):
            return {v.lower() for v in self._literals.get(arg.id, set())}
        if isinstance(arg, ast.Attribute):          # ``self.TABLE``, ``ConfigTable.TABLE``
            return {v.lower() for v in self._literals.get(arg.attr, set())}
        return set()

    def _sql(self, text: str, lineno: int) -> None:
        clean = _strip_sql_comments(text)
        owner = self._owner()
        for match in _CREATE.finditer(clean):
            name = match.group("t")
            if _IDENT.match(name):
                self.ddl.append((name.lower(), lineno))
        for pattern, verb in ((_INSERT, "INSERT"), (_REPLACE, "REPLACE"), (_UPDATE, "UPDATE")):
            for match in pattern.finditer(clean):
                if verb == "REPLACE" and clean[:match.start()].rstrip().upper().endswith("OR"):
                    continue                     # ``INSERT OR REPLACE INTO``: counted as INSERT
                name = match.group("t")
                if _IDENT.match(name):
                    self.statements.append((name.lower(), verb, owner, lineno))
                else:
                    self.dynamic.append((verb, owner, lineno))


# --------------------------------------------------------------------------
# The scan: strings + the validator's call graph
# --------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Statement:
    """One statement (or generic write) that names a table."""

    table: str
    verb: str            # INSERT | REPLACE | UPDATE | WRITE
    owner: str           # the call-graph node that holds it
    where: str           # src/tbot/...py:LINE
    standing: str        # reached | name-only | unreached

    @property
    def creates_rows(self) -> bool:
        return self.verb in ROW_VERBS

    def __str__(self) -> str:
        return f"{self.verb:<7} {self.where}  {self.owner}  [{self.standing}]"


@dataclasses.dataclass
class SourceScan:
    """Everything read out of one ``src/`` tree, before any table is named."""

    root: pathlib.Path
    package: str
    entries: tuple[str, ...]
    graph: object                                   # validator.CallGraph
    reach: object                                   # validator.Reachability
    name_only: frozenset[str]
    statements: list[Statement]
    ddl: list[tuple[str, str]]                      # table, where
    dynamic: list[str]
    write_calls: list[tuple[frozenset[str], str, str]]   # tables named, owner, where


def _standing(scan_graph, reach, name_only: frozenset[str], owner: str) -> str:
    """``reached`` | ``name-only`` | ``unreached`` for the symbol holding a statement."""
    if owner.rpartition(":")[2].startswith("<"):
        return "unreached"
    node = owner
    while node not in scan_graph.symbols:
        head, dot, _ = node.rpartition(".")
        if not dot:
            module = node.partition(":")[0]
            node = module if module in scan_graph.symbols else ""
            break
        node = head
    if not node:
        return "unreached"
    if node in name_only:
        return "name-only"
    return "reached" if node in reach.reached else "unreached"


def scan_source(src_root: pathlib.Path, package: str = PACKAGE,
                entries: Sequence[str] | None = None) -> SourceScan:
    """Parse ``src_root/package`` once: its call graph, reachability and strings.

    ``entries`` defaults to the validator's own ``ENTRY_POINTS``
    (``tbot.app:main`` and ``tbot.app:build``). A script under ``scripts/`` is
    NOT an entry here: the question is what the *bot* reaches.
    """
    chosen = tuple(entries) if entries is not None else tuple(validator.ENTRY_POINTS)
    graph = validator.CallGraph.build(src_root, package)
    reach = graph.reachable(chosen)
    name_only = frozenset(s.node_id for s in reach.name_only_symbols())

    statements: list[Statement] = []
    ddl: list[tuple[str, str]] = []
    dynamic: list[str] = []
    write_calls: list[tuple[frozenset[str], str, str]] = []
    for path in sorted((src_root / package.replace(".", "/")).rglob("*.py")):
        parts = list(path.relative_to(src_root).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        module = ".".join(parts)
        rel = path.relative_to(src_root.parent).as_posix()
        finder = _Finder(module)
        finder.run(ast.parse(path.read_text(), filename=str(path)))
        for table, verb, owner, line in finder.statements:
            statements.append(Statement(
                table, verb, owner, f"{rel}:{line}",
                _standing(graph, reach, name_only, owner)))
        ddl.extend((table, f"{rel}:{line}") for table, line in finder.ddl)
        dynamic.extend(f"{verb} {rel}:{line} in {owner}"
                       for verb, owner, line in finder.dynamic)
        write_calls.extend((names, owner, f"{rel}:{line}")
                           for names, owner, line in finder.write_calls)
    return SourceScan(root=src_root, package=package, entries=chosen, graph=graph,
                      reach=reach, name_only=name_only, statements=statements,
                      ddl=ddl, dynamic=dynamic, write_calls=write_calls)


@dataclasses.dataclass
class Analysis:
    """The tables, and what writes each of them."""

    scan: SourceScan
    tables: dict[str, list[str]]                    # table -> where it is created
    schema_tables: frozenset[str]                   # those created by a .sql file
    statements: list[Statement]                     # every one naming an inventoried table
    by_table: dict[str, list[Statement]] = dataclasses.field(default_factory=dict)
    own_tables: dict[str, list[str]] = dataclasses.field(default_factory=dict)
    """Tables a declared own-database module creates (table -> where). Not in ``tables``:
    they are not tables of the live database."""
    own_databases: tuple[OwnDatabase, ...] = ()

    @property
    def dynamic(self) -> list[str]:
        return self.scan.dynamic

    def category(self, table: str) -> str:
        """``wired`` | ``writer-not-reached`` | ``no-writer``."""
        makers = [s for s in self.by_table.get(table, []) if s.creates_rows]
        if any(s.standing == "reached" for s in makers):
            return "wired"
        return "writer-not-reached" if makers else "no-writer"

    def wired(self) -> list[str]:
        return sorted(t for t in self.tables if self.category(t) == "wired")


def discover_schema_files(src_root: pathlib.Path) -> list[pathlib.Path]:
    """Every ``*.sql`` under ``src/``: discovered, so a second schema file is seen."""
    return sorted(src_root.rglob("*.sql"))


def analyse(scan: SourceScan, schema_files: Iterable[pathlib.Path] | None = None,
            own_databases: Iterable[OwnDatabase] | None = None) -> Analysis:
    files = list(schema_files) if schema_files is not None else discover_schema_files(scan.root)
    declared = tuple(OWN_DATABASES if own_databases is None else own_databases)
    own_modules = {d.module for d in declared}
    own_tables: dict[str, list[str]] = {}
    tables: dict[str, list[str]] = {}
    schema_tables: set[str] = set()
    for path in files:
        text = _strip_sql_comments(path.read_text())
        try:
            shown = path.relative_to(scan.root.parent).as_posix()
        except ValueError:
            shown = path.name
        for match in _CREATE.finditer(text):
            name = match.group("t")
            if not _IDENT.match(name):
                continue
            line = text.count("\n", 0, match.start()) + 1
            tables.setdefault(name.lower(), []).append(f"{shown}:{line}")
            schema_tables.add(name.lower())
    for name, where in scan.ddl:
        if where.rpartition(":")[0] in own_modules:
            own_tables.setdefault(name, []).append(where)
            continue
        tables.setdefault(name, []).append(where)

    statements = [s for s in scan.statements if s.table in tables]
    for names, owner, where in scan.write_calls:
        for table in sorted(names & tables.keys()):
            statements.append(Statement(
                table, "WRITE", owner, where,
                _standing(scan.graph, scan.reach, scan.name_only, owner)))
    by_table: dict[str, list[Statement]] = {}
    for statement in statements:
        by_table.setdefault(statement.table, []).append(statement)
    return Analysis(scan=scan, tables=tables, schema_tables=frozenset(schema_tables),
                    statements=statements, by_table=by_table, own_tables=own_tables,
                    own_databases=declared)


# --------------------------------------------------------------------------
# The baseline
# --------------------------------------------------------------------------

CATEGORIES = ("no-writer", "writer-not-reached")
MIN_REASON_CHARS = 25
_REASON = re.compile(r"^(?P<cat>[a-z][a-z-]*)\s*:\s*(?P<why>\S.*)$")


@dataclasses.dataclass(frozen=True)
class Entry:
    table: str
    category: str
    reason: str
    lineno: int


def load_baseline(path: pathlib.Path = BASELINE_PATH) -> tuple[dict[str, Entry], list[str]]:
    """``(entries, problems)``. A missing file is an empty baseline, not "nothing is dead"."""
    try:
        text = path.read_text()
    except OSError:
        return {}, []
    entries: dict[str, Entry] = {}
    problems: list[str] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, hash_, why = line.partition("#")
        name = name.strip().lower()
        here = f"{path.name}:{lineno}"
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
            problems.append(f"{here}: {name!r} is not a table name")
            continue
        match = _REASON.match(why.strip()) if hash_ else None
        if match is None:
            problems.append(
                f"{here}: `{name}` has no reason. One line per table, written "
                f"`{name}  # no-writer: <why it may stay empty>` or "
                f"`{name}  # writer-not-reached: <why nothing the bot runs calls it>`.")
            continue
        category, reason = match.group("cat"), match.group("why").strip()
        if category not in CATEGORIES:
            problems.append(f"{here}: `{name}` is tagged {category!r}; the tags are "
                            f"{' and '.join(CATEGORIES)}")
            continue
        if len(reason) < MIN_REASON_CHARS:
            problems.append(f"{here}: `{name}`'s reason is {len(reason)} characters; "
                            f"say what the table is for and why it is allowed to be dead")
            continue
        if name in entries:
            problems.append(f"{here}: `{name}` is listed twice (first at line "
                            f"{entries[name].lineno})")
            continue
        entries[name] = Entry(name, category, reason, lineno)
    return entries, problems


# --------------------------------------------------------------------------
# The verdict
# --------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Floors:
    """A scan that finds less than this is a broken scan, not a clean tree."""

    schema_tables: int
    tables: int
    statements: int
    wired: int


# Measured on the tree this guard was written against (13 Oct 2026): 34 tables in
# schema.sql, 50 with the Python-embedded DDL, 80 named statements, 30 wired.
# The floors sit well under that so a deletion does not trip them; a parser that
# stops seeing strings, or a graph that stops reaching, cannot clear them.
REAL_FLOORS = Floors(schema_tables=28, tables=40, statements=55, wired=20)
NO_FLOORS = Floors(0, 0, 0, 0)


def _where_it_is_written(analysis: Analysis, table: str) -> list[str]:
    return [f"      {s}" for s in analysis.by_table.get(table, [])]


def _module_string_constant(tree: ast.Module, name: str) -> str | None:
    """The text of a module-level ``NAME = "text"``, or ``None``."""
    for stmt in tree.body:
        if (isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
                and any(isinstance(t, ast.Name) and t.id == name for t in stmt.targets)):
            return stmt.value.value
    return None


def _own_database_problems(analysis: Analysis) -> list[str]:
    """Why a declared own database is not what it says. A table of such a database is not a
    dead table of the live one only while all of this holds: the declared module makes tables,
    its file is not the live file, the path function it names builds the path from that file
    name, and no table of it shares a name with a table of the live database (the writers the
    scan finds are matched by table NAME, so a shared name would let one hide the other)."""
    problems: list[str] = []
    for decl in analysis.own_databases:
        made = [t for t, places in analysis.own_tables.items()
                if any(w.rpartition(":")[0] == decl.module for w in places)]
        if not made:
            problems.append(
                f"STALE OWN-DATABASE DECLARATION `{decl.module}`: it makes no table, so the "
                f"declaration exempts nothing it names. Delete it from OWN_DATABASES.")
        path = analysis.scan.root.parent / decl.module
        try:
            tree = ast.parse(path.read_text(), filename=str(path))
        except (OSError, SyntaxError) as exc:
            problems.append(f"UNREADABLE OWN-DATABASE MODULE `{decl.module}`: {exc}")
            continue
        file_name = _module_string_constant(tree, decl.file_constant)
        if file_name is None:
            problems.append(
                f"OWN DATABASE WITHOUT A FILE NAME `{decl.module}` has no module-level string "
                f"{decl.file_constant}: nothing says which file its tables are in.")
        elif file_name == LIVE_DATABASE_FILE or not file_name.endswith(".sqlite3"):
            problems.append(
                f"OWN DATABASE IS THE LIVE ONE `{decl.module}`: {decl.file_constant} is "
                f"{file_name!r}. Its tables are tables of the live database "
                f"({LIVE_DATABASE_FILE}) and need a writer the bot reaches.")
        else:
            builders = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                        and n.name == decl.path_function]
            if not any(isinstance(x, ast.Name) and x.id == decl.file_constant
                       for fn in builders for x in ast.walk(fn)):
                problems.append(
                    f"OWN DATABASE PATH NOT BUILT FROM ITS FILE NAME `{decl.module}`: "
                    f"{decl.path_function}() does not use {decl.file_constant}, so the file "
                    f"it opens is not known to be {file_name!r}.")
    for table in sorted(set(analysis.own_tables) & set(analysis.tables)):
        problems.append(
            f"OWN-DATABASE TABLE SHARES A LIVE NAME `{table}`: created for an own database at "
            f"{', '.join(analysis.own_tables[table])} and for the live database at "
            f"{', '.join(analysis.tables[table])}. Rename one: a statement naming `{table}` "
            f"cannot be told apart.")
    return problems


_MENTION = re.compile(r"\b(?:INSERT|UPDATE|REPLACE|INTO|FROM|JOIN|TABLE)\b", re.IGNORECASE)


def _mentions(analysis: Analysis, table: str, limit: int = 4) -> str:
    """Lines under ``src/`` that name the table beside an SQL keyword: a second,
    textual opinion for a human reading a failure ("did the scan miss it?").
    Failure messages only; never an input to the verdict."""
    root = analysis.scan.root
    pattern = re.compile(rf"\b{re.escape(table)}\b", re.IGNORECASE)
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if pattern.search(line) and _MENTION.search(line):
                shown = path.relative_to(root.parent).as_posix()
                found.append(f"      {shown}:{number}: {line.strip()[:90]}")
                if len(found) >= limit:
                    return "\n".join(found)
    return "\n".join(found)


@functools.cache
def _script_reach():
    """The real tree's reachability with every ``scripts/`` caller added as an entry,
    exactly as ``validate_requirements.py --dead`` widens it. Built on first use,
    and used only to annotate a failure message: whether a script reaches a
    writer never makes a table "wired" here -- the question is what the bot runs."""
    scan = _real_scan()
    extra = validator.script_called_symbols(scan.graph, SCRIPTS, scan.entries)
    return scan.graph.reachable(scan.entries + extra)


def _script_note(analysis: Analysis, statement: Statement) -> str:
    if analysis.scan is not _real_scan() or statement.standing == "reached":
        return ""
    if statement.owner in _script_reach().reached:
        return " -- a script under scripts/ calls it; the bot does not"
    return ""


def verdict(analysis: Analysis, baseline: dict[str, Entry],
            floors: Floors = REAL_FLOORS) -> list[str]:
    """Every reason this tree should fail the build. ``[]`` means it passes."""
    problems: list[str] = []
    wired = analysis.wired()
    if len(analysis.schema_tables) < floors.schema_tables:
        problems.append(
            f"VACUOUS SCAN: {len(analysis.schema_tables)} tables found in the .sql files "
            f"(at least {floors.schema_tables} expected). The parser is broken or the "
            f"schema moved; a guard that finds nothing passes by default.")
    if len(analysis.tables) < floors.tables:
        problems.append(f"VACUOUS SCAN: {len(analysis.tables)} tables in the inventory "
                        f"(at least {floors.tables} expected).")
    if len(analysis.statements) < floors.statements:
        problems.append(f"VACUOUS SCAN: {len(analysis.statements)} statements name a table "
                        f"(at least {floors.statements} expected). The string scan or the "
                        f"table inventory is broken.")
    if len(wired) < floors.wired:
        problems.append(f"VACUOUS SCAN: {len(wired)} tables reached from "
                        f"{' / '.join(analysis.scan.entries)} (at least {floors.wired} "
                        f"expected). The call graph or the entry points are broken.")
    if problems:
        return problems
    problems.extend(_own_database_problems(analysis))

    for table in sorted(analysis.tables):
        category = analysis.category(table)
        entry = baseline.get(table)
        made_at = ", ".join(analysis.tables[table])
        if category == "wired":
            if entry is not None:
                reached = [s for s in analysis.by_table[table]
                           if s.creates_rows and s.standing == "reached"]
                problems.append(
                    f"STALE BASELINE `{table}`: listed in scripts/dead_tables_baseline.txt:"
                    f"{entry.lineno} as {entry.category}, but it now has a writer the bot "
                    f"reaches ({reached[0].where} in {reached[0].owner}). Delete the line; "
                    f"the baseline only shrinks.")
            continue
        if entry is None:
            if category == "no-writer":
                detail = ("no INSERT, REPLACE, upsert or generic write in src/ can create "
                          "a row in it.")
                updates = [s for s in analysis.by_table.get(table, []) if s.verb == "UPDATE"]
                if updates:
                    detail = (f"its only statements are UPDATEs ({updates[0].where}), which "
                              f"change no row nobody inserted.")
            else:
                makers = [s for s in analysis.by_table[table] if s.creates_rows]
                detail = ("a statement that creates rows exists, but nothing the bot runs "
                          "calls it:\n" + "\n".join(
                              f"      {s}{_script_note(analysis, s)}" for s in makers))
            mentions = _mentions(analysis, table) if category == "no-writer" else ""
            seen_in_text = (f"    the name beside an SQL keyword in src/ (a second opinion, "
                            f"not a statement):\n{mentions}\n" if mentions else "")
            problems.append(
                f"NEW DEAD TABLE `{table}` (created at {made_at})\n"
                f"    {detail}\n{seen_in_text}"
                f"    Wire a writer from tbot.app so a row can exist, or -- if it may "
                f"stay empty -- add\n"
                f"    `{table}  # {category}: <why>` to scripts/dead_tables_baseline.txt.")
        elif entry.category != category:
            where = _where_it_is_written(analysis, table)
            if category == "writer-not-reached":
                why = ("a statement that creates rows now exists but nothing the bot "
                       "runs calls it -- a writer built and never called:\n"
                       + "\n".join(where))
            else:
                why = "no statement in src/ creates a row in it any more."
            problems.append(
                f"BASELINE TAG OUT OF DATE `{table}`: scripts/dead_tables_baseline.txt:"
                f"{entry.lineno} says {entry.category}, but\n"
                f"    {why}\n"
                f"    Retag it `{category}` with a reason that says why, or wire it.")

    for table, entry in sorted(baseline.items()):
        if table not in analysis.tables:
            problems.append(
                f"UNKNOWN TABLE `{table}`: scripts/dead_tables_baseline.txt:{entry.lineno} "
                f"names a table no CREATE TABLE in src/ defines. Delete the line.")
    return problems


def _flagged(problems: Iterable[str]) -> set[str]:
    """The table each problem is about: the first backticked name in it."""
    out: set[str] = set()
    for problem in problems:
        found = re.search(r"`([a-z_][a-z0-9_]*)`", problem)
        if found:
            out.add(found.group(1))
    return out


# --------------------------------------------------------------------------
# The real tree
# --------------------------------------------------------------------------

@functools.cache
def _real_scan() -> SourceScan:
    return scan_source(SRC)


def test_every_table_the_schema_creates_has_a_writer_the_bot_reaches():
    """The guard. (a) a table with no writer the bot reaches must be baselined with
    a reason; (b) a baselined table that now has one must leave the baseline.

    Mutations proved in ``HANDOFF-REPORT.md`` and, permanently, by
    ``test_a_table_with_no_writer_passed_the_build`` and
    ``test_the_dead_table_baseline_lists_a_table_that_was_wired``:

    * add ``CREATE TABLE IF NOT EXISTS zz_orphan_probe (...)`` to ``schema.sql`` and
      give it no writer: this fails with ``NEW DEAD TABLE``;
    * add a reachable ``INSERT INTO reflection`` anywhere under ``src/`` wired from
      ``tbot.app``: this fails with ``STALE BASELINE``;
    * add an ``INSERT INTO reflection`` that nothing calls: this fails with
      ``BASELINE TAG OUT OF DATE`` -- a writer built and never called.
    """
    analysis = analyse(_real_scan())
    baseline, malformed = load_baseline()
    problems = [*malformed, *verdict(analysis, baseline)]
    assert not problems, (
        f"{len(problems)} table(s) outside the dead-table baseline's account:\n\n"
        + "\n\n".join(problems))


def test_the_table_scan_is_not_a_scan_that_found_nothing():
    """The vacuity guard, stated on the real tree as well as inside ``verdict``.

    A parser that matched no string would pass every other test here. These are
    the numbers it must clear, and the measured values sit well above them.
    """
    analysis = analyse(_real_scan())
    assert "src/tbot/storage/schema.sql" in {
        w.rpartition(":")[0] for places in analysis.tables.values() for w in places}, \
        "storage/schema.sql was not read"
    assert len(analysis.schema_tables) >= REAL_FLOORS.schema_tables
    assert len(analysis.tables) >= REAL_FLOORS.tables
    assert len(analysis.statements) >= REAL_FLOORS.statements
    assert len(analysis.wired()) >= REAL_FLOORS.wired
    # Spot checks that cannot hold by accident: the trade record's own tables, a
    # table written through a module-level SQL constant (``source_health``), one
    # through the mirror's generic ``write`` (``bot_config``: no INSERT names it),
    # and the schema-owned tables of two newer stores.
    for table in ("fill", "order_events", "decision", "news_item", "bot_config",
                  "source_health", "premarket_call", "exit_shadow"):
        assert analysis.category(table) == "wired", f"{table} is not seen as written"


def _copy_src(dest: pathlib.Path) -> pathlib.Path:
    """A scratch copy of ``src/`` (Python and the schema; no dashboard assets)."""
    target = dest / "src"
    shutil.copytree(SRC, target,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "static"))
    return target


def test_a_table_with_no_writer_passed_the_build(tmp_path):
    """The named mistake: ``reflection`` and eight more tables were created and
    nothing noticed. Mutation, on a scratch copy of ``schema.sql``: a throwaway
    table with no writer must turn the real guard red -- and the same copy
    without it must not.
    """
    scan = _real_scan()
    baseline, _ = load_baseline()
    real_schema = SRC.joinpath("tbot", "storage", "schema.sql").read_text()

    control = tmp_path / "control.sql"
    control.write_text(real_schema)
    before = _flagged(verdict(analyse(scan, schema_files=[control]), baseline))

    mutated = tmp_path / "schema.sql"
    mutated.write_text(real_schema + "\nCREATE TABLE IF NOT EXISTS zz_orphan_probe (\n"
                                     "    probe_id INTEGER PRIMARY KEY,\n"
                                     "    seen_at  TEXT NOT NULL\n);\n")
    problems = verdict(analyse(scan, schema_files=[mutated]), baseline)

    assert _flagged(problems) - before == {"zz_orphan_probe"}, (
        f"a table nothing writes did not redden the guard: {problems}")
    message = next(p for p in problems if "`zz_orphan_probe`" in p)
    assert message.startswith("NEW DEAD TABLE"), message
    assert "scripts/dead_tables_baseline.txt" in message, \
        "the failure does not say where the way out is"

    # The only quiet way out is an entry with a reason -- not a code edit here.
    accepted = {**baseline, "zz_orphan_probe": Entry(
        "zz_orphan_probe", "no-writer", "a probe table that exists only in this test", 9999)}
    assert "zz_orphan_probe" not in _flagged(
        verdict(analyse(scan, schema_files=[mutated]), accepted))


@pytest.fixture(scope="module")
def _wired_and_unwired(tmp_path_factory):
    """A scratch copy of ``src/`` in which one baselined ``no-writer`` table has a
    writer ``tbot.app`` calls, and another has one nothing calls.

    Returns ``(analysis, baseline, wired_table, unwired_table)`` or skips when the
    baseline has fewer than two ``no-writer`` tables left to mutate -- which is
    the outcome the baseline exists to reach, and the synthetic-tree tests below
    carry the same logic.
    """
    baseline, _ = load_baseline()
    victims = sorted(t for t, e in baseline.items()
                     if e.category == "no-writer" and t in analyse(_real_scan()).tables)
    if len(victims) < 2:
        pytest.skip("fewer than two no-writer tables are left in the baseline")
    wired, unwired = victims[0], victims[1]
    src = _copy_src(tmp_path_factory.mktemp("scratch-src"))
    app = src / "tbot" / "app.py"
    app.write_text(app.read_text() + textwrap.dedent(f"""

        # --- scratch mutation (test_every_table_the_schema_creates_has_a_writer) ---
        def _scratch_write_{wired}(conn):
            conn.execute("INSERT INTO {wired} (probe) VALUES (?)", (1,))


        def _scratch_never_called_{unwired}(conn):
            conn.execute("INSERT INTO {unwired} (probe) VALUES (?)", (1,))


        _scratch_write_{wired}(None)
        """))
    return analyse(scan_source(src)), baseline, wired, unwired


def test_the_dead_table_baseline_lists_a_table_that_was_wired(_wired_and_unwired):
    """The named mistake: the baseline kept a table after somebody wired a writer.

    Nothing else would notice -- an unused baseline line suppresses nothing and
    stays silent, which is how ``dead_symbols_baseline.txt`` grew a "pending"
    line for every group that never came back to delete it. Mutation, on a
    scratch copy of ``src/``: ``tbot/app.py`` gains a reachable
    ``INSERT INTO <baselined table>``.
    """
    analysis, baseline, wired, _ = _wired_and_unwired
    assert analysis.category(wired) == "wired", \
        "the fixture's writer is not reached from tbot.app, so this proves nothing"
    problems = verdict(analysis, baseline)
    stale = [p for p in problems if p.startswith(f"STALE BASELINE `{wired}`")]
    assert len(stale) == 1, f"a wired table stayed in the baseline unnoticed: {problems}"
    assert f"dead_tables_baseline.txt:{baseline[wired].lineno}" in stale[0]

    # Shrinking the baseline is the whole remedy.
    shrunk = {t: e for t, e in baseline.items() if t != wired}
    assert not [p for p in verdict(analysis, shrunk) if f"`{wired}`" in p]


def test_a_writer_built_and_never_called_hid_behind_a_no_writer_baseline(_wired_and_unwired):
    """"Built, tested and never called" is not a feature -- and a baseline that
    says ``no-writer`` beside a writer nobody calls is how it would stay one.
    Mutation, on the same scratch copy: ``tbot/app.py`` gains a function with an
    ``INSERT INTO <baselined table>`` that no entry point reaches.
    """
    analysis, baseline, _, unwired = _wired_and_unwired
    assert analysis.category(unwired) == "writer-not-reached", \
        "the fixture's writer is reached (or not seen), so this proves nothing"
    problems = verdict(analysis, baseline)
    out_of_date = [p for p in problems if p.startswith(f"BASELINE TAG OUT OF DATE `{unwired}`")]
    assert len(out_of_date) == 1, (
        f"a writer built and never called went unremarked: {problems}")
    assert "writer-not-reached" in out_of_date[0]
    assert "_scratch_never_called_" in out_of_date[0]


# --------------------------------------------------------------------------
# The logic, on synthetic trees: each test names the mistake it would let through
# --------------------------------------------------------------------------

DEMO_ENTRIES = ("demo.app:main", "demo.app:build")
DEMO_APP = """
    from demo.store import record_thing


    def main():
        return record_thing()


    def build():
        return main()
    """


UNCALLING_APP = """
    def main():
        return 1


    def build():
        return 2
    """
"""An entry point that imports nothing: whatever ``store.py`` holds is unreached."""


def _demo(tmp_path: pathlib.Path, files: dict[str, str], *, schema: str,
          app: str = DEMO_APP, name: str = "t",
          own: Sequence[OwnDatabase] = ()) -> Analysis:
    """A one-package tree under ``tmp_path/<name>/src`` with the given modules. ``own`` declares
    databases of their own in it (none by default: the real declaration names real paths)."""
    pkg = tmp_path / name / "src" / "demo"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    for rel, body in {"app.py": app, **files}.items():
        (pkg / rel).write_text(textwrap.dedent(body))
    (pkg / "schema.sql").write_text(textwrap.dedent(schema))
    return analyse(scan_source(tmp_path / name / "src", package="demo", entries=DEMO_ENTRIES),
                   own_databases=own)


def _verdict(analysis: Analysis, baseline: dict[str, Entry] | None = None) -> list[str]:
    return verdict(analysis, baseline or {}, NO_FLOORS)


def _entry(table: str, category: str = "no-writer") -> Entry:
    return Entry(table, category, "a reason long enough to be a reason", 1)


THING = "CREATE TABLE IF NOT EXISTS thing (id INTEGER PRIMARY KEY, note TEXT);"


def test_a_writer_the_bot_calls_makes_the_table_wired(tmp_path):
    """The control for everything below: a function with an INSERT, called from
    ``main``, is a writer the bot reaches -- and the guard is quiet about it."""
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing():
            conn.execute("INSERT INTO thing (note) VALUES (?)", ("x",))
        """}, schema=THING)
    assert analysis.category("thing") == "wired"
    assert _verdict(analysis) == []


def test_a_writer_nothing_calls_did_not_make_the_table_written(tmp_path):
    """The central mistake: a ``record_*`` function exists, is tested, and nothing
    the bot runs calls it. The table is as empty as ``reflection`` was."""
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing():
            conn.execute("INSERT INTO thing (note) VALUES (?)", ("x",))
        """}, schema=THING, app=UNCALLING_APP)
    assert analysis.category("thing") == "writer-not-reached"
    problems = _verdict(analysis)
    assert len(problems) == 1 and "NEW DEAD TABLE `thing`" in problems[0]
    assert "demo.store:record_thing" in problems[0]


def test_a_writer_only_a_test_calls_did_not_make_the_table_written(tmp_path):
    """A test imports a writer to exercise it; that proves it works, not that the
    bot runs it. ``tests/`` is never scanned and never an entry point."""
    tests = tmp_path / "t" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_store.py").write_text(
        "from demo.store import record_thing\n\n\ndef test_it():\n    record_thing()\n")
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing():
            conn.execute("INSERT INTO thing (note) VALUES (?)", ("x",))
        """}, schema=THING, app=UNCALLING_APP)
    assert analysis.category("thing") == "writer-not-reached"


def test_a_table_named_only_in_a_docstring_was_called_written(tmp_path):
    """``news_store.py``'s own docstring says ``INSERT INTO news_item``. Prose is
    not a statement: the first scan read it as a writer."""
    analysis = _demo(tmp_path, {"store.py": '''
        """Written by ``INSERT INTO thing (note) VALUES (?)`` -- see record_thing."""


        def record_thing():
            """Runs ``INSERT INTO thing (note) VALUES (?)`` one day."""
            return None
        '''}, schema=THING)
    assert analysis.category("thing") == "no-writer"
    assert len(_verdict(analysis)) == 1


def test_a_sql_constant_nothing_references_was_called_a_writer(tmp_path):
    """A module-level ``_SQL = "INSERT INTO ..."`` is a writer only through the
    function that uses it. The constant sitting in a reached module is not."""
    unused = _demo(tmp_path, {"store.py": """
        _SQL = "INSERT INTO thing (note) VALUES (?)"


        def record_thing():
            return None
        """}, schema=THING, name="unused")
    assert unused.category("thing") == "writer-not-reached"

    used = _demo(tmp_path, {"store.py": """
        _SQL = \"\"\"INSERT INTO thing
                      (note) VALUES (?)\"\"\"


        def record_thing():
            conn.execute(_SQL, ("x",))
        """}, schema=THING, name="used")
    assert used.category("thing") == "wired"


def test_a_table_only_ever_updated_was_called_written(tmp_path):
    """An UPDATE changes rows somebody inserted. With no INSERT anywhere it
    changes nothing, and the table is as empty as one with no writer."""
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing():
            conn.execute("UPDATE thing SET note = ? WHERE id = ?", ("x", 1))
        """}, schema=THING)
    assert analysis.category("thing") == "no-writer"
    problems = _verdict(analysis)
    assert len(problems) == 1 and "only statements are UPDATEs" in problems[0]


def test_an_upsert_and_a_replace_count_as_writers(tmp_path):
    """``INSERT OR REPLACE``, ``REPLACE INTO`` and ``INSERT ... ON CONFLICT`` all
    create rows; none of them may be missed by a keyword list that stops at INSERT."""
    schema = "\n".join(f"CREATE TABLE IF NOT EXISTS {t} (id INTEGER PRIMARY KEY);"
                       for t in ("t_or_replace", "t_replace", "t_upsert", "t_ignore"))
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing():
            conn.execute("INSERT OR REPLACE INTO t_or_replace (id) VALUES (1)")
            conn.execute("REPLACE INTO t_replace (id) VALUES (1)")
            conn.execute("INSERT INTO t_upsert (id) VALUES (1) "
                         "ON CONFLICT (id) DO UPDATE SET id = excluded.id")
            conn.execute("INSERT OR IGNORE INTO t_ignore (id) VALUES (1)")
        """}, schema=schema)
    assert analysis.wired() == ["t_ignore", "t_or_replace", "t_replace", "t_upsert"]


def test_a_statement_built_by_concatenation_or_an_fstring_was_missed(tmp_path):
    """``capital.py`` builds ``f"INSERT INTO capital_event ({cols}) VALUES ..."``.
    A scan of each string piece alone sees no table, or no tail, and calls the
    table dead."""
    schema = "\n".join(f"CREATE TABLE IF NOT EXISTS {t} (id INTEGER PRIMARY KEY);"
                       for t in ("t_fstring", "t_concat", "t_percent"))
    analysis = _demo(tmp_path, {"store.py": """
        COLS = "id"


        def record_thing(conn, cols=COLS):
            conn.execute(f"INSERT INTO t_fstring ({cols}) VALUES (?)")
            conn.execute("INSERT INTO t_concat " + "(id) VALUES (?)")
            conn.execute("INSERT INTO t_percent (%s) VALUES (?)" % cols)
        """}, schema=schema)
    assert analysis.wired() == ["t_concat", "t_fstring", "t_percent"]


def test_a_generic_mirror_write_by_table_name_counts_as_a_writer(tmp_path):
    """``bot_config`` has no INSERT in this repository: ``ConfigTable.seed`` hands
    ``self.TABLE`` to the Postgres mirror's ``write``. A one-argument ``write``
    (a file) naming a table is not a table write."""
    analysis = _demo(tmp_path, {"store.py": """
        class Cfg:
            TABLE = "thing"

            def seed(self, mirror, fh):
                fh.write("thing")
                return mirror.write(self.TABLE, {"id": 1}, conflict_key="id")


        def record_thing(mirror, fh):
            cfg = Cfg()
            return cfg.seed(mirror, fh)
        """}, schema=THING)
    assert analysis.category("thing") == "wired"
    assert [s.verb for s in analysis.by_table["thing"]] == ["WRITE"]

    one_arg = _demo(tmp_path, {"store.py": """
        def record_thing(fh):
            fh.write("thing")
        """}, schema=THING, name="one-arg")
    assert one_arg.category("thing") == "no-writer"


def test_a_dynamic_table_name_vouched_for_every_table(tmp_path):
    """``PostgresMirror._insert`` is ``INSERT INTO "{table}"`` for all of them. If
    that vouched for every table, nothing would ever be dead. It is recorded as a
    dynamic site, attributed to no table."""
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing(conn, table):
            conn.execute(f'INSERT INTO "{table}" (id) VALUES (?)', (1,))
        """}, schema=THING)
    assert analysis.category("thing") == "no-writer"
    assert len(analysis.dynamic) == 1 and "INSERT" in analysis.dynamic[0]


def test_a_write_under_a_main_guard_was_reached_by_import(tmp_path):
    """``if __name__ == "__main__":`` does not run when ``tbot.app`` imports the
    module. A statement there sat in a reached module body and passed."""
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing():
            return None


        if __name__ == "__main__":
            conn.execute("INSERT INTO thing (note) VALUES (?)", ("x",))
        """}, schema=THING)
    assert analysis.category("thing") == "writer-not-reached"


def test_a_method_reached_only_by_its_name_did_not_vouch_for_a_table(tmp_path):
    """The validator's own "receiver type not proven" rule, kept: ``x.record(...)``
    on an object of unknown type reaches every reachable class's ``record`` by
    name. That is not evidence about THIS class."""
    analysis = _demo(tmp_path, {
        "store.py": """
            class Journal:
                def record(self):
                    conn.execute("INSERT INTO thing (note) VALUES (?)", ("x",))


            def record_thing():
                return None
            """,
        "other.py": """
            class Other:
                def record(self):
                    return 1
            """,
    }, schema=THING, app="""
        from demo.other import Other
        from demo.store import Journal, record_thing


        def main(box=None):
            Other().record()
            Journal                 # the class is referenced, never constructed here
            return record_thing()


        def build():
            return main()
        """)
    standings = {s.standing for s in analysis.by_table["thing"]}
    assert "reached" not in standings, (
        "a name match on `record` was accepted as a call to Journal.record")


def test_a_table_created_by_python_ddl_is_held_to_the_same_rule(tmp_path):
    """The LLM spend ledger, the quota ledger and ``bot_config`` create their own
    tables in Python strings, outside schema.sql. A guard that read only the
    ``.sql`` file would never see them."""
    analysis = _demo(tmp_path, {"store.py": '''
        DDL = """
            CREATE TABLE IF NOT EXISTS py_made (id INTEGER PRIMARY KEY);
        """


        def record_thing(conn):
            conn.executescript(DDL)
        '''}, schema=THING)
    assert "py_made" in analysis.tables and "py_made" not in analysis.schema_tables
    assert analysis.category("py_made") == "no-writer"
    assert any("py_made" in p for p in _verdict(analysis))


def test_a_scan_that_found_nothing_passed_the_build(tmp_path):
    """A parser that cannot read the schema finds no tables, so there is nothing
    to be dead. Pointed at a file with no ``CREATE TABLE``, the real floors must
    refuse it rather than report a clean tree."""
    empty = tmp_path / "empty.sql"
    empty.write_text("-- the schema moved\n")
    analysis = analyse(_real_scan(), schema_files=[empty])
    problems = verdict(analysis, {})
    assert problems and all(p.startswith("VACUOUS SCAN") for p in problems), problems

    # The same refusal when the string scan is the broken half: every table is
    # found, no statement is, and "no writer anywhere" must not read as a result.
    blind = dataclasses.replace(_real_scan(), statements=[], write_calls=[], ddl=[])
    problems = verdict(analyse(blind), {})
    assert problems and all(p.startswith("VACUOUS SCAN") for p in problems), problems


def test_a_baseline_line_without_a_reason_was_accepted(tmp_path):
    """One line per table WITH a reason. The dead-symbol baseline took bare ids for
    a hundred entries and then needed a second round to ask for why."""
    path = tmp_path / "dead_tables_baseline.txt"
    path.write_text(
        "# comment\n"
        "\n"
        "bare_table\n"
        "shrug  # no-writer: meh\n"
        "mistagged  # nobody-calls-it: this tag does not exist in the vocabulary\n"
        "good  # no-writer: nothing was ever going to read this table\n"
        "good  # no-writer: and the same table listed a second time\n"
        "Fine_Table  # writer-not-reached: an operator CLI is the only writer, on purpose\n"
        "two words  # no-writer: not a table name at all, so it is refused\n")
    entries, problems = load_baseline(path)
    assert sorted(entries) == ["fine_table", "good"]
    text = "\n".join(problems)
    assert "`bare_table` has no reason" in text
    assert "`shrug`'s reason is" in text
    assert "'nobody-calls-it'" in text
    assert "`good` is listed twice" in text
    assert "'two words' is not a table name" in text
    assert len(problems) == 5

    assert load_baseline(tmp_path / "does-not-exist.txt") == ({}, [])


def test_a_baseline_entry_for_a_table_that_no_longer_exists_rots_silently(tmp_path):
    """Deleting a table (or renaming it) leaves its baseline line suppressing
    nothing. The line is noise at best and, if the name comes back, a free pass."""
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing():
            conn.execute("INSERT INTO thing (note) VALUES (?)", ("x",))
        """}, schema=THING)
    problems = _verdict(analysis, {"long_gone": _entry("long_gone")})
    assert len(problems) == 1 and problems[0].startswith("UNKNOWN TABLE `long_gone`")


def test_a_baselined_table_a_writer_now_reaches_is_named_stale(tmp_path):
    """The logic of (b) on a synthetic tree: the baseline still says ``no-writer``
    after somebody wired ``record_thing`` from ``main``. Remove the line and the
    table is quiet; leave it and the build says which line to delete."""
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing():
            conn.execute("INSERT INTO thing (note) VALUES (?)", ("x",))
        """}, schema=THING)
    problems = _verdict(analysis, {"thing": _entry("thing", "no-writer")})
    assert len(problems) == 1 and problems[0].startswith("STALE BASELINE `thing`")
    assert "Delete the line" in problems[0]
    assert _verdict(analysis) == []


def test_a_tag_that_no_longer_matches_the_code_is_named(tmp_path):
    """The baseline says ``no-writer``; somebody then builds ``record_thing`` and
    wires nothing to it. The table is still empty, so (a) and (b) are both quiet --
    which is exactly how a writer built and never called goes unremarked."""
    analysis = _demo(tmp_path, {"store.py": """
        def record_thing():
            conn.execute("INSERT INTO thing (note) VALUES (?)", ("x",))
        """}, schema=THING, app=UNCALLING_APP)
    problems = _verdict(analysis, {"thing": _entry("thing", "no-writer")})
    assert len(problems) == 1 and problems[0].startswith("BASELINE TAG OUT OF DATE `thing`")
    assert _verdict(analysis, {"thing": _entry("thing", "writer-not-reached")}) == []


# --------------------------------------------------------------------------
# A database of its own (G12 repair, 17 Nov 2026)
# --------------------------------------------------------------------------

THING_WRITER = """
    def record_thing():
        conn.execute("INSERT INTO thing (note) VALUES (?)", ("x",))
    """

OWN_MODULE = '''
    DB_NAME = "own.sqlite3"
    _DDL = """
    CREATE TABLE IF NOT EXISTS own_thing (id INTEGER PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS own_other (id INTEGER PRIMARY KEY);
    """


    def db_path(folder):
        return folder / DB_NAME
    '''

OWN = OwnDatabase(module="src/demo/own.py", file_constant="DB_NAME", path_function="db_path",
                  reason="a database file of its own, opened by a script and never by the bot")


def _own_demo(tmp_path: pathlib.Path, own_source: str = OWN_MODULE, *,
              schema: str = THING, extra: dict[str, str] | None = None,
              declared: Sequence[OwnDatabase] = (OWN,), name: str = "o") -> Analysis:
    return _demo(tmp_path, {"store.py": THING_WRITER, "own.py": own_source, **(extra or {})},
                 schema=schema, own=declared, name=name)


def test_the_rule_loops_tables_were_read_as_dead_tables_of_the_live_database():
    """The named mistake (G12 repair): the nightly keeps 12 tables in ``rule_loop.sqlite3``. The
    guard read the DDL string in ``loop_db.py`` as tables of the live database and reported all
    12 as dead, which the bot never could have wired. They are listed apart, none is a table of
    the live database, and the declaration is true of the real module."""
    from tbot.shadow_learning.rules.research import loop_db

    analysis = analyse(_real_scan())
    loop_tables = {"meta", "run", "lot", "session_result", "session", "stage", "judgement",
                   "promotion", "slot", "exit_value", "exit_watch", "daily_close"}
    assert loop_tables <= set(analysis.own_tables), sorted(loop_tables - set(analysis.own_tables))
    assert not loop_tables & set(analysis.tables), sorted(loop_tables & set(analysis.tables))
    assert _own_database_problems(analysis) == []
    assert not loop_tables & _flagged(verdict(analysis, load_baseline()[0]))
    assert loop_db.DB_NAME == "rule_loop.sqlite3" != LIVE_DATABASE_FILE
    assert f'"{LIVE_DATABASE_FILE}"' in SRC.joinpath("tbot", "config.py").read_text(), \
        "the live file name this guard compares with is not the one the bot builds"
    assert [d.module for d in analysis.own_databases] == [
        "src/tbot/shadow_learning/rules/research/loop_db.py"]


def test_a_table_of_an_own_database_was_read_as_a_dead_table_of_the_live_one(tmp_path):
    """The logic on a synthetic tree. Without the declaration the two tables made by ``own.py``
    are two dead live tables (the control: the guard sees them). With it they are listed apart,
    and the live table, which has a writer the bot reaches, stays quiet."""
    undeclared = _own_demo(tmp_path, declared=(), name="undeclared")
    flagged = _flagged(_verdict(undeclared))
    assert {"own_thing", "own_other"} <= flagged

    declared = _own_demo(tmp_path, name="declared")
    assert sorted(declared.own_tables) == ["own_other", "own_thing"]
    assert sorted(declared.tables) == ["thing"] and declared.category("thing") == "wired"
    assert _verdict(declared) == []


def test_an_own_database_that_was_the_live_file_passed_the_build(tmp_path):
    """A declaration is true only while the module's file is not the live one. A module that
    names ``tbot.sqlite3`` (or a file that is no sqlite file) makes live tables, and the guard
    says so."""
    for bad in (LIVE_DATABASE_FILE, "own.txt"):
        source = OWN_MODULE.replace('"own.sqlite3"', f'"{bad}"')
        analysis = _own_demo(tmp_path, source, name=f"live-{bad[:3]}")
        problems = _verdict(analysis)
        assert any(p.startswith("OWN DATABASE IS THE LIVE ONE") and repr(bad) in p
                   for p in problems), problems


def test_an_own_database_path_not_built_from_its_file_name_passed_the_build(tmp_path):
    """The constant says ``own.sqlite3`` and the function that opens the file names another."""
    source = OWN_MODULE.replace("return folder / DB_NAME", 'return folder / "tbot.sqlite3"')
    problems = _verdict(_own_demo(tmp_path, source))
    assert len(problems) == 1 and problems[0].startswith(
        "OWN DATABASE PATH NOT BUILT FROM ITS FILE NAME"), problems


def test_an_own_database_without_a_file_name_passed_the_build(tmp_path):
    source = OWN_MODULE.replace('DB_NAME = "own.sqlite3"', "DB_NAME = compute_it()")
    problems = _verdict(_own_demo(tmp_path, source))
    assert len(problems) == 1 and problems[0].startswith("OWN DATABASE WITHOUT A FILE NAME")


def test_an_own_table_name_hid_a_dead_live_table_of_the_same_name(tmp_path):
    """A statement is matched to a table by its NAME. If an own-database table and a live table
    share one, a writer of either would mark both wired, and a dead live table would hide
    behind it. The guard refuses the shared name and still calls the live table dead."""
    analysis = _own_demo(
        tmp_path, schema=THING + "\nCREATE TABLE IF NOT EXISTS own_thing (id INTEGER);")
    problems = _verdict(analysis)
    assert any(p.startswith("OWN-DATABASE TABLE SHARES A LIVE NAME `own_thing`")
               for p in problems), problems
    assert any(p.startswith("NEW DEAD TABLE `own_thing`") for p in problems), problems


def test_a_dead_table_made_outside_the_declared_module_was_exempted(tmp_path):
    """The exemption is the declared module's tables and nothing else: a dead table made by any
    other module's DDL string, or by the schema file, is a dead live table."""
    other = '''
        DDL = "CREATE TABLE IF NOT EXISTS other_dead (id INTEGER PRIMARY KEY);"


        def make(conn):
            conn.executescript(DDL)
        '''
    analysis = _own_demo(
        tmp_path, extra={"other.py": other},
        schema=THING + "\nCREATE TABLE IF NOT EXISTS schema_dead (id INTEGER);")
    flagged = _flagged(_verdict(analysis))
    assert {"other_dead", "schema_dead"} <= flagged
    assert not {"own_thing", "own_other"} & flagged, flagged


def test_a_declaration_for_a_module_that_makes_no_table_was_kept(tmp_path):
    """A declaration that exempts nothing is a line nobody will ever delete."""
    source = OWN_MODULE.replace("CREATE TABLE", "-- CREATE TABLE")
    problems = _verdict(_own_demo(tmp_path, source))
    assert any(p.startswith("STALE OWN-DATABASE DECLARATION") for p in problems), problems
