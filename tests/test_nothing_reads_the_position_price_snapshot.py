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

# ONE offline research reader is allowed (RD20-3, 21 Nov 2026): the end-of-day review reads a lot's own
# recorded bids, read-only and after the close, to report each lot's excursion. This is the "future
# research question" the table exists for. It never feeds a decision: its own guard proves that no live
# order module imports it (directly or transitively) and that it imports no order submit or settings write.
# A reader is allowed ONLY with such a guard, pinned by
# `test_every_allowed_research_reader_is_cut_off_from_the_desk` below.
RESEARCH_READERS = {
    SRC / "research" / "eod_review.py": ROOT / "tests" / "test_eod_review_cannot_reach_the_live_desk.py",
}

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
        if path == MODULE_PATH or path in RESEARCH_READERS:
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


def test_every_allowed_research_reader_is_cut_off_from_the_desk():
    """An allowed reader must keep the guard that proves it cannot reach an order, a risk decision or a
    settings write; removing that guard (or the reader's import checks) fails here, so the allowance
    cannot outlive its reason."""
    for reader, guard in RESEARCH_READERS.items():
        assert reader.exists(), f"allowed reader is gone: {reader}"
        assert guard.exists(), f"{reader.name} is allowed to read {TABLE} only with its isolation guard {guard.name}"
        text = guard.read_text()
        for needle in ("def test_no_live_order_module_imports_the_eod_review_directly",
                       "def test_no_live_order_module_transitively_imports_the_eod_review",
                       "def test_the_review_imports_no_order_submit_and_no_settings_write"):
            assert needle in text, f"{guard.name} lost {needle}"
        risk_files = [*(SRC / "risk").rglob("*.py"), *(SRC / "paper_trading" / "risk").rglob("*.py")]
        assert TABLE not in "".join(p.read_text() for p in risk_files), "the risk layer reads it"
