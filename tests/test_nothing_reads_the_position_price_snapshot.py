"""RECORD ONLY guard: nothing that trades reads ``position_price_snapshot``.

CLAUDE.md's working practice ("a component that is built, tested and never called is not a
feature", read the other way: a component built to be read by NOTHING must stay that way,
structurally, not by convention) -- this table exists purely so a future replay/research question
can be answered with real data; it must never become an input to any exit, entry or risk
decision.

Mirrors ``tests/test_llm_decision_client.py``'s ``test_a_model_probability_became_an_input``: an
AST import walk proves the writer module is imported by nothing but its one caller, and a text
scan proves no SQL statement anywhere else reads the table. Both are structural checks that fail
the build rather than relying on anyone remembering not to add a reader.
"""
from __future__ import annotations

import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

MODULE_PATH = SRC / "storage" / "position_price_snapshot.py"
MODULE_NAME = "tbot.storage.position_price_snapshot"
TABLE = "position_price_snapshot"
ENGINE_PATH = SRC / "engine.py"

# The one call site allowed to import the writer: the engine's own per-cycle exit loop
# (`Engine._record_position_price_snapshot`, called from `Engine._run_exits`).
ALLOWED_IMPORTERS = {MODULE_PATH, ENGINE_PATH}

_READ = re.compile(
    rf"\bSELECT\b[^;]*?\bFROM\s+[\"'`]?{TABLE}\b", re.IGNORECASE | re.DOTALL)


def _py_files():
    return sorted(p for p in SRC.rglob("*.py"))


# --------------------------------------------------------------- import boundary
def test_the_writer_module_is_imported_by_nothing_but_its_one_caller():
    offenders = []
    for path in _py_files():
        if path in ALLOWED_IMPORTERS:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module, *[f"{node.module}.{a.name}" for a in node.names]]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if any(n == MODULE_NAME or n.startswith(MODULE_NAME + ".") for n in names):
                offenders.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert not offenders, f"{MODULE_NAME} imported outside its one caller: {offenders}"


# --------------------------------------------------------------- the risk layer
def test_the_risk_layer_never_mentions_the_table_at_all():
    """Stricter than an import check: catches even a raw SQL string snuck into a risk module
    without importing the writer. Zero mentions, not just zero reads."""
    hits = []
    # ...and long_term's own exit module, moved under paper_trading/risk (segregation F).
    for path in sorted([*(SRC / "risk").rglob("*.py"),
                        *(SRC / "paper_trading" / "risk").rglob("*.py")]):
        if TABLE in path.read_text():
            hits.append(str(path.relative_to(SRC)))
    assert not hits, f"the risk layer mentions {TABLE}: {hits}"


def test_should_exit_takes_no_argument_shaped_like_this_table():
    """`should_exit` (tbot.risk.exits) is the one function that decides whether a held lot is
    sold. Its signature must carry no parameter naming this table or its columns as a group,
    which would be how a future PR wires a 'helpful' read into the decision without anyone
    noticing."""
    tree = ast.parse((SRC / "risk" / "exits.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "should_exit":
            arg_names = {a.arg for a in node.args.args} | {a.arg for a in node.args.kwonlyargs}
            assert not (arg_names & {"position_price_snapshot", "price_history", "price_snapshots"}), (
                f"should_exit gained a price-history argument: {sorted(arg_names)}")
            return
    raise AssertionError("should_exit not found in tbot.risk.exits")


# ------------------------------------------------------------------ no reader anywhere
def test_no_sql_select_against_the_table_exists_outside_its_own_module():
    hits = []
    for path in _py_files():
        if path == MODULE_PATH:
            continue
        if _READ.search(path.read_text()):
            hits.append(str(path.relative_to(SRC)))
    assert not hits, f"a SELECT against {TABLE} exists outside its writer module: {hits}"


def test_the_writer_module_itself_never_reads_the_table_back():
    """RECORD ONLY means no reader exists anywhere in src/, not even inside the writer's own
    file -- there is no `load_*`/`read_*` companion the way `exit_shadow` or `macd_rsi_bar`
    have one, on purpose."""
    text = MODULE_PATH.read_text()
    assert "SELECT" not in text.upper(), (
        "the writer module itself contains a SELECT; this table must have no reader at all")


def test_the_dashboard_never_mentions_the_table():
    """`/api/positions` and every other dashboard route live under `src/tbot/web/`. Section 7:
    the dashboard is read-only on the venue side, and it must stay just as uninvolved here --
    zero mentions, not merely zero SELECTs, so a future "helpful" dashboard field cannot be
    added without this test naming it first."""
    # ...and long_term's own page reader, moved under paper_trading/web (segregation F).
    web = [*(SRC / "web").rglob("*.py"), *(SRC / "paper_trading" / "web").rglob("*.py")]
    hits = [str(p.relative_to(SRC)) for p in sorted(web) if TABLE in p.read_text()]
    assert not hits, f"the dashboard/web layer mentions {TABLE}: {hits}"
