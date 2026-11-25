"""Every reader that reads `long_term`'s own prediction rows BY NAME follows them into
`long_term_prediction` (SEGREGATION Group E, 11 Nov 2026).

After the split, `shadow_prediction` holds no `long_term` row. A reader still pointed only at
that table would not raise -- it would report `long_term` as having done nothing: an empty
funnel to the daily review, no candidates to Jev, zero trades to the promotion gate and the
parameter tuner. "Found nothing" and "looked in the wrong table" must never read the same, so
each reader that names `long_term` is held here to the table its rows now live in, and every
other strategy's reader is held to `shadow_prediction`.

Mutation-test: point any one of these readers back at `shadow_prediction` for `long_term`
and its test fails.
"""
from __future__ import annotations

import ast
import datetime as dt
import re
from collections import Counter
from pathlib import Path

import pytest
from _entry_order_support import record_entry_order

from tbot.learning import tier_promotion
from tbot.llm import daily_review_inputs, jev_trade_inputs, param_council_inputs
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

DAY = dt.date(2026, 11, 4)
OPENED = dt.datetime(2026, 11, 4, 15, 0, tzinfo=dt.UTC)


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    c = connect(path)
    migrate(c)
    yield c, path
    c.close()


def _resolved(conn, *, signal: str, occ: str, minute: int, pnl: float = 25.0,
              allowed: bool = True) -> None:
    at = OPENED + dt.timedelta(minutes=minute)
    assert shadow_db.record_resolved_shadow_prediction(
        conn, cycle_at=at, market_date=DAY, rank=1, occ_symbol=occ, root="TSLA", right="C",
        strike=420.0, expiry=dt.date(2026, 12, 4), dte=30, entry_price=9.05, bid=8.95,
        ask=9.05, mid=9.0, delta=0.4, gamma=0.01, theta=-0.2, vega=0.5, iv=0.55, spot=433.0,
        spot_source="test", signal=signal, confidence=0.6, hold_hours=1.0,
        risk_allowed=allowed, refusing_rule=None if allowed else "R6", quantity=1,
        resolve_after=at + dt.timedelta(hours=1), exit_at=at + dt.timedelta(hours=1),
        exit_price=9.30, exit_source="snap", pnl_dollars=pnl, pnl_pct=pnl / 905.0,
        resolution="WIN" if pnl > 0 else "LOSS")
    if signal == "long_term" and allowed:
        record_entry_order(conn, occ=occ, at=at)    # LEARN-3: a filled entry order makes it a trade


def _seed(conn) -> None:
    _resolved(conn, signal="long_term", occ="TSLA261204C00420000", minute=0)
    _resolved(conn, signal="long_term", occ="TSLA261204C00425000", minute=1, pnl=-10.0)
    _resolved(conn, signal="long_term", occ="TSLA261204C00430000", minute=2, allowed=False)
    _resolved(conn, signal="opening_drive", occ="TSLA261106C00435000", minute=0)
    assert conn.execute("SELECT count(*) FROM shadow_prediction WHERE signal = 'long_term'"
                        ).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM long_term_prediction").fetchone()[0] == 3


def test_the_storage_layer_routes_every_signal_to_exactly_one_table():
    assert shadow_db.prediction_table_for("long_term") == "long_term_prediction"
    for signal in ("opening_drive", "macd_rsi", "strategy_space", "momentum", "mean_reversion",
                   "opening_drive_rich_lifted", "opening_drive_confidence_refused", "", None):
        assert shadow_db.prediction_table_for(signal) == "shadow_prediction", signal


def test_the_routing_literal_is_the_proposers_own_name():
    """`tbot.storage.shadow` spells `"long_term"` itself rather than importing
    `tbot.paper_trading.compute.long_term` -- that import would put the live proposer into the import
    closure of every shadow-learning module that reads this storage (and
    `test_shadow_auto_promotion_cannot_reach_long_term` forbids exactly that)."""
    from tbot.paper_trading.compute.long_term import LONG_TERM

    assert shadow_db.LONG_TERM_SIGNAL == LONG_TERM


def test_the_promotion_gate_and_the_tuner_read_long_term_from_its_own_table(ledger):
    conn, _ = ledger
    _seed(conn)
    rows = tier_promotion.strategy_outcomes_since_version(conn, "long_term")
    assert sorted(r.occ_symbol for r in rows) == ["TSLA261204C00420000", "TSLA261204C00425000"]
    assert all(r.table == "long_term_prediction" for r in rows)
    snap = tier_promotion.compute_eligibility(conn, "long_term", now=OPENED + dt.timedelta(days=1))
    assert (snap.trades, snap.wins, snap.losses) == (2, 1, 1)
    od = tier_promotion.strategy_outcomes_since_version(conn, "opening_drive")
    assert [r.occ_symbol for r in od] == ["TSLA261106C00435000"]


def test_jev_reads_long_term_candidates_from_its_own_table(ledger):
    conn, path = ledger
    _seed(conn)
    assert jev_trade_inputs.LONG_TERM_TABLE == shadow_db.LONG_TERM_PREDICTION_TABLE
    out = jev_trade_inputs.JevTradeDoor(path).candidates(as_of=OPENED + dt.timedelta(days=1))
    assert not isinstance(out, jev_trade_inputs.Unreadable), out
    assert sorted((r.strategy, r.occ_symbol) for r in out) == [
        ("long_term", "TSLA261204C00420000"), ("long_term", "TSLA261204C00425000"),
        ("long_term", "TSLA261204C00430000"), ("opening_drive", "TSLA261106C00435000")]


def test_jev_still_reads_a_ledger_that_has_no_long_term_table_yet(tmp_path):
    """A store opened before the migration ran: the shadow table is read as before, and the
    missing long_term table is not an error."""
    import sqlite3

    path = tmp_path / "old.sqlite3"
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE shadow_prediction (cycle_at TEXT, rank INTEGER, occ_symbol TEXT, "
              "right TEXT, dte INTEGER, signal TEXT, confidence REAL, strike REAL, spot REAL)")
    c.execute("INSERT INTO shadow_prediction VALUES (?,?,?,?,?,?,?,?,?)",
              (OPENED.isoformat(), 1, "TSLA261106C00435000", "C", 2, "opening_drive", 0.5,
               435.0, 433.0))
    c.commit()
    c.close()
    out = jev_trade_inputs.JevTradeDoor(path).candidates(as_of=OPENED + dt.timedelta(days=1))
    assert [r.strategy for r in out] == ["opening_drive"]


def test_the_daily_review_reads_long_terms_funnel_and_fires_from_its_own_table(ledger):
    conn, path = ledger
    _seed(conn)
    assert (daily_review_inputs.FUNNEL_SIGNAL_TABLES["long_term"]
            == shadow_db.LONG_TERM_PREDICTION_TABLE)
    for strategy in ("opening_drive", "macd_rsi"):
        assert (daily_review_inputs.FUNNEL_SIGNAL_TABLES[strategy]
                == shadow_db.SHADOW_PREDICTION_TABLE)
    door = daily_review_inputs.ReviewInputsDoor(path)
    funnel = door.funnel(DAY, "long_term")
    assert (funnel.candidates_seen, funnel.risk_passed, funnel.top_refusing_rule) == (3, 2, "R6")
    fires = door.shadow_fires(DAY, "long_term")
    assert sorted(f.occ_symbol for f in fires) == [
        "TSLA261204C00420000", "TSLA261204C00425000", "TSLA261204C00430000"]
    od = door.funnel(DAY, "opening_drive")
    assert (od.candidates_seen, od.risk_passed) == (1, 1)


def test_the_parameter_council_counts_long_terms_days_from_its_own_table(ledger):
    conn, path = ledger
    _seed(conn)
    assert param_council_inputs.LONG_TERM_SHADOW_TABLE == shadow_db.LONG_TERM_PREDICTION_TABLE
    door = param_council_inputs.ProposalDoor(path)
    rows = door._shadow_rows_by_strategy({"long_term", "opening_drive"})
    assert len(rows["long_term"]) == 2          # resolved AND risk-allowed only
    assert len(rows["opening_drive"]) == 1


def test_the_parameter_council_says_unread_not_zero_without_the_long_term_table(tmp_path):
    """A ledger not yet migrated has no `long_term_prediction`: `long_term` is ABSENT from the
    answer (unknown), never an empty list (a measured zero), and the shadow strategies are
    still read."""
    import sqlite3

    path = tmp_path / "old.sqlite3"
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE shadow_prediction (signal TEXT, resolved INTEGER, "
              "risk_allowed INTEGER, cycle_at TEXT, market_date TEXT)")
    c.execute("INSERT INTO shadow_prediction VALUES ('opening_drive', 1, 1, ?, '2026-11-04')",
              (OPENED.isoformat(),))
    c.commit()
    c.close()
    rows = param_council_inputs.ProposalDoor(path)._shadow_rows_by_strategy(
        {"long_term", "opening_drive"})
    assert "long_term" not in rows
    assert len(rows["opening_drive"]) == 1


def test_the_all_trades_view_reads_long_term_from_its_own_table(ledger):
    """The all-trades view (item 17, 18 Nov 2026) reads `long_term`'s what-ifs from
    `long_term_prediction` and every other strategy from `shadow_prediction`. Pointed at the shared
    table alone it would show `long_term` as having done nothing: "looked in the wrong table"."""
    import sqlite3

    from tbot.web import trades_view

    conn, path = ledger
    _seed(conn)
    ro = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    try:
        out = trades_view.build(ro, [], now=OPENED + dt.timedelta(hours=6), days=1,
                                stale_cycles=3, config={})
    finally:
        ro.close()
    blocks = {s["name"]: s["kinds"] for s in out["days"][0]["strategies"]}
    lt = blocks["long_term"]["what_if"]
    assert sorted(r["contract"] for r in lt["rows"]) == [
        "TSLA261204C00420000", "TSLA261204C00425000", "TSLA261204C00430000"]
    assert {r["source_table"] for r in lt["rows"]} == {"long_term_prediction"}
    od = blocks["opening_drive"]["shadow"]
    assert [r["contract"] for r in od["rows"]] == ["TSLA261106C00435000"]
    assert {r["source_table"] for r in od["rows"]} == {"shadow_prediction"}
    sources = {(s["table"], s["kind"]): s for s in out["sources"]}
    assert sources[("long_term_prediction", "what_if")]["rows_read"] == 3


# --------------------------------------------------------------------------------------------------
# GR-5 option C (21 Nov 2026): a reviewed list of every reader, so a new one cannot arrive unread.
#
# `long_term_prediction.risk_allowed` changed meaning at the 19 Nov 2026 restart (06:18:23 ET: R7 off
# for a real-tier `long_term` buy; the same-day sale). CLAUDE.md says every reader of `long_term`
# outcomes "must treat 19 Nov 2026 as a break", and no code said which readers there were. A module
# that reads the table, or reads the strategy's outcomes through a shared function, is found below by
# the syntax tree (never by a grep that a docstring or a comment can fool) and must be in
# `REVIEWED_READERS` with a stated treatment of the break. A reader added later fails the build until
# someone has decided what it does with 19 Nov: until now that question was asked of each reader by
# hand, in a research brief (GR-5), and nothing made the next reader answer it.
#
# WHAT THE SCAN SEES: in every `.py` file under `src/` and `scripts/`, a string constant in code that holds
# the table's name in any letter case (SQL text, a copy of the name, `"LONG_TERM_PREDICTION_TABLE"` in a
# `getattr`), a name built from constants by `+` or by `"sep".join([...])`, an import, definition or use of
# one of the four table constants, a call or definition of a shared outcome function; and the table's name
# in any `.sql` or `.sh` file under the same two folders. A docstring, a bare string statement and a comment
# are prose and do not count.
# WHAT IT CANNOT SEE, said plainly: a name built at run time (an f-string such as
# `f"... FROM {name}_prediction"`, a `%` or `.format` template, a value read from a file or a setting); a
# `getattr` or `importlib` call whose argument is not a constant; a loop over `sqlite_master` that picks the
# table by a pattern; a reader written in any other file type or outside `src/` and `scripts/`; and a read
# through a function that is not in OUTCOME_ACCESSORS. The scan is a tripwire for the next honest reader, not
# a proof that none exists.
# --------------------------------------------------------------------------------------------------

REPO = Path(__file__).resolve().parents[1]

TABLE_NAME = "long_term_prediction"
TABLE_CONSTANTS = frozenset({"LONG_TERM_PREDICTION_TABLE", "LONG_TERM_SHADOW_TABLE",
                             "LONG_TERM_TABLE", "PREDICTION_TABLES"})
"""Every spelling of the table's name a module may import or define. A copy defined in a module that
may not import the storage layer (``tbot.llm``) is found by its string, not its name."""
OUTCOME_ACCESSORS = frozenset({"strategy_outcomes_since_version", "compute_eligibility",
                               "demotion_verdict", "propose_nudge", "prediction_table_for",
                               "strategy_unfilled_what_if_since_version",
                               "_graded_rows", "_split_graded_rows"})
"""The shared functions that return a strategy's graded rows, or a number made from them, so a module
that calls one reads ``long_term_prediction`` without naming it (``tier_promotion`` routes each
strategy's tags to its table with ``prediction_table_for``)."""

OWNER = "owner of the table"
CUT = "cut by the strategy's parameter version"
CUT_OWN = "cut by its own read of the strategy's parameter version"
ONE_DAY = "reads one market date at a time"
DISPLAY = "display only"
OPEN = "pools both regimes today (open)"
OTHER = "reads another strategy only"
NO_OUTCOME = "reads no outcome and no risk_allowed"
TREATMENTS = frozenset({OWNER, CUT, CUT_OWN, ONE_DAY, DISPLAY, OPEN, OTHER, NO_OUTCOME})

REVIEWED_READERS: dict[str, tuple[str, str, dict[str, int]]] = {
    "src/tbot/storage/schema.sql": (
        OWNER,
        "Creates the table and its indexes. DDL only: it reads no row and gives no row a meaning, and "
        "the column risk_allowed is where the 19 Nov 2026 break shows. Two more mentions since schema v24 "
        "(W3-SCHEMA S3-0, joined 22 Nov 2026): comments of the new table long_term_gate_first say its "
        "cycle_at is the same text as long_term_prediction.cycle_at, so the two tables join; still DDL, no read.",
        {"names 'long_term_prediction' in a text file": 7},
    ),
    "src/tbot/storage/shadow.py": (
        OWNER,
        "Writes and loads the rows and routes each signal to its table. It applies no meaning of its "
        "own: every row keeps its own cycle_at, so each reader below decides what it does across "
        "19 Nov 2026.",
        {
            "names 'long_term_prediction' in code": 5,
            "uses LONG_TERM_PREDICTION_TABLE": 10,
            "uses PREDICTION_TABLES": 6,
            "uses prediction_table_for": 6,
        },
    ),
    "src/tbot/learning/tier_promotion.py": (
        CUT,
        "_graded_rows drops risk_allowed false rows, and every count made through it starts at the "
        "strategy's current parameter version. long_term has no version row until the go-live step "
        "writes one at 2026-11-19T11:18:23Z (GR-5 option A: one ledger write, by the integrator, "
        "flat, once); before it the count pools both regimes "
        "(tests/test_long_term_outcomes_pooled_across_the_19_nov_break.py).",
        {
            "uses _graded_rows": 2,
            "uses _split_graded_rows": 5,
            "uses compute_eligibility": 1,
            "uses prediction_table_for": 2,
            "uses strategy_outcomes_since_version": 1,
            "uses strategy_unfilled_what_if_since_version": 1,
        },
    ),
    "src/tbot/learning/parameter_tuner.py": (
        CUT,
        "propose_nudge and demotion_verdict take strategy_outcomes_since_version, so the 20-trade "
        "floor and the verdict follow the same cut. Apply still refuses every long_term proposal "
        "(decision P27).",
        {
            "uses demotion_verdict": 1,
            "uses propose_nudge": 2,
            "uses strategy_outcomes_since_version": 3,
            "uses strategy_unfilled_what_if_since_version": 2,
        },
    ),
    "src/tbot/learning/model_proposed_nudges.py": (
        CUT,
        "Checks a model's nudge against strategy_outcomes_since_version: the same cut. A model never "
        "writes the number (CLAUDE.md section 3).",
        {"uses strategy_outcomes_since_version": 3},
    ),
    "src/tbot/web/api.py": (
        CUT,
        "Shows demotion_verdict and independent_n per strategy, the numbers the tuner reads, so the "
        "panels follow the cut. Display only. It also calls compute_eligibility for opening_drive.",
        {"uses compute_eligibility": 2, "uses demotion_verdict": 4},
    ),
    "src/tbot/shadow_learning/learning/drive_earn_back.py": (
        OTHER,
        "Calls compute_eligibility for opening_drive only, so long_term rows are never asked for "
        "and 19 Nov 2026 does not matter to it.",
        {"uses compute_eligibility": 2},
    ),
    "src/tbot/llm/param_council_inputs.py": (
        CUT_OWN,
        "Counts the distinct days of long_term rows before a council proposal: only rows whose entry "
        "order filled (LEARN-3), and only from the strategy's current parameter version on, read by "
        "its own SQL because tbot.llm may not import the learner (L-5 (b); GR-5 row 6). Until the "
        "go-live step writes the long_term version row, a day before 19 Nov 2026 and a day after it "
        "count alike. Advisory input only: the council never gates a trade.",
        {"names 'long_term_prediction' in code": 1, "uses LONG_TERM_SHADOW_TABLE": 3},
    ),
    "src/tbot/llm/daily_review_inputs.py": (
        ONE_DAY,
        "funnel, confidence_refusals and shadow_fires read one market_date. The break matters only "
        "for a multi-day look-back, which must carry the 19 Nov 2026 date (GR-5 row 7; the DR-6a "
        "look-back is not built).",
        {"names 'long_term_prediction' in code": 1, "uses LONG_TERM_PREDICTION_TABLE": 2},
    ),
    "src/tbot/llm/jev_trade_inputs.py": (
        NO_OUTCOME,
        "Reads rank-1 candidate rows for the advisory panel: no risk_allowed and no outcome.",
        {"names 'long_term_prediction' in code": 1, "uses LONG_TERM_TABLE": 3},
    ),
    "src/tbot/research/eod_review.py": (
        ONE_DAY,
        "Labels the table's rows per day. Its tuning lines are for the three shadow strategies only "
        "(SHADOW_STRATEGIES), so long_term is never tuned from them (GR-5 row 9).",
        {"names 'long_term_prediction' in code": 1, "uses LONG_TERM_PREDICTION_TABLE": 4},
    ),
    "scripts/daily_rule_review.py": (
        OTHER,
        "The daily review's command (DR-LEARN, 22 Nov 2026) calls compute_eligibility for each of the three shadow strategies "
        "(`er.SHADOW_STRATEGIES`) to print its promotion progress, and for no other: long_term is never asked. The progress line "
        "is display only and decides nothing; the review's `long_term` section reads its own lots from the round trips since the "
        "same-day regime began on 19 Nov 2026 and names no outcome from this table.",
        {"uses compute_eligibility": 2},
    ),
    "scripts/review_freeze.py": (
        OTHER,
        "The freeze command (DR-LEARN, 22 Nov 2026) calls compute_eligibility for the ONE shadow strategy it is asked to freeze, "
        "to print its promotion progress and to record the parameter version found. It refuses long_term before it asks. Display "
        "and a recorded version number only; it decides nothing from any outcome.",
        {"uses compute_eligibility": 2},
    ),
    "scripts/what_if_regrade.py": (
        DISPLAY,
        "The what-if re-grade command (25 Nov 2026) reads the table's risk-allowed rows from 19 Nov 2026 on (its default "
        "--from is the same-day regime's boot) to print a second grade (wl1, the strategy's own exit replayed on the "
        "recorded book) beside the one-hour grade (wl0) and, only when asked, to write it to a side file that nothing "
        "reads yet. It never adds the two grades, decides nothing, and grades no row of the overnight regime.",
        {"uses LONG_TERM_PREDICTION_TABLE": 2, "uses PREDICTION_TABLES": 1},
    ),
    "src/tbot/research/what_if_ladder.py": (
        DISPLAY,
        "The grader behind that command: it routes a row to the long_term ladder by the table it came from and returns "
        "'unknown, another regime' for a long_term row from before the 19 Nov 2026 06:18 ET boot (the overnight hold), so "
        "no row across the break is graded by the same-day exit. Its stream summary and its filled-entry count (LEARN-3's own "
        "rule) also name the table: a long_term row stands for an entry order, a shadow row does not. Record only; nothing on "
        "the trading path reads it.",
        {"uses LONG_TERM_PREDICTION_TABLE": 3},
    ),
    "src/tbot/web/trades_view.py": (
        DISPLAY,
        "Shows every row with its own gate. A window that spans 19 Nov 2026 mixes the two meanings "
        "in one total, and no label says so yet (GR-5 row 8; no wave-2 item builds it).",
        {"names 'long_term_prediction' in code": 3, "uses LONG_TERM_PREDICTION_TABLE": 12},
    ),
}
"""``{path from the repository root: (treatment, what it does across 19 Nov 2026, the evidence)}``. The evidence
is the exact count of each kind of read the scan finds in the module (a copy of what the scan returns, pinned by
equality: a new read in a listed module changes it and fails ``test_a_listed_reader_gained_a_read_nobody_reviewed``).

Modules GR-5 names that the scan does not (and so are not listed): ``shadow_auto_promotion`` excludes
``long_term`` three ways and names neither the table nor an accessor; ``learning/shadow.py``
(``resolve_due``) and the storage loaders write an outcome through ``storage/shadow.py`` and read
nothing across days. Other ``long_term`` OUTCOME readers that do not touch this table
(``recent_closed_trades`` over ``trade_postmortem``, the replay of the nightly rule loop) are GR-5
section 4.2's, not this list's."""


def _names_in_code(path: Path, needle: str) -> bool:
    """Whether ``needle`` is in a non-prose string constant of the module (the syntax tree again)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    prose = {id(n.value) for n in ast.walk(tree)
             if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
             and isinstance(n.value.value, str)}
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in prose
               and needle in n.value for n in ast.walk(tree))


KEY_CODE = f"names {TABLE_NAME!r} in code"
KEY_TEXT = f"names {TABLE_NAME!r} in a text file"
TABLE_RE = re.compile(re.escape(TABLE_NAME), re.IGNORECASE)
TEXT_SUFFIXES = (".sql", ".sh")


def _fold(node: ast.AST) -> str | None:
    """The string a node evaluates to when it is built from constants alone: a constant, ``a + b``, an
    f-string with no replacement field, ``"sep".join([...])`` of such strings. ``None`` otherwise."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _fold(node.left), _fold(node.right)
        return left + right if left is not None and right is not None else None
    if isinstance(node, ast.JoinedStr):
        parts = [_fold(v) for v in node.values]
        return "".join(parts) if all(p is not None for p in parts) else None
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"
            and len(node.args) == 1 and isinstance(node.args[0], (ast.List, ast.Tuple))):
        sep = _fold(node.func.value)
        items = [_fold(e) for e in node.args[0].elts]
        return sep.join(items) if sep is not None and all(i is not None for i in items) else None
    return None


def _python_evidence(tree: ast.AST) -> Counter:
    """Counts of what one module does with the table, from its syntax tree (see the header above)."""
    prose = {id(n.value) for n in ast.walk(tree)
             if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
             and isinstance(n.value.value, str)}
    evidence: Counter = Counter()

    def visit(node: ast.AST) -> None:
        if id(node) in prose:
            return
        if isinstance(node, (ast.Constant, ast.BinOp, ast.JoinedStr, ast.Call)):
            text = _fold(node)
            if text is not None:                  # built from constants: judged once, as a whole
                if TABLE_RE.search(text):
                    evidence[KEY_CODE] += 1
                return
        name = None
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, (ast.alias, ast.FunctionDef, ast.AsyncFunctionDef)):
            name = node.name
        if name in TABLE_CONSTANTS or name in OUTCOME_ACCESSORS:
            evidence[f"uses {name}"] += 1
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return evidence


def find_long_term_prediction_readers(root: Path) -> dict[str, dict[str, int]]:
    """``{path relative to root: {evidence: how many times}}`` for every file under ``src`` and ``scripts``
    that names the ``long_term_prediction`` table or reaches its rows through an outcome accessor. What
    the scan sees and what it cannot see is written in the header above this section."""
    found: dict[str, dict[str, int]] = {}
    for base in ("src", "scripts"):
        for path in sorted((root / base).rglob("*")):
            if not path.is_file():
                continue
            evidence: Counter = Counter()
            if path.suffix == ".py":
                evidence = _python_evidence(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
            elif path.suffix in TEXT_SUFFIXES:
                hits = len(TABLE_RE.findall(path.read_text(encoding="utf-8", errors="replace")))
                if hits:
                    evidence[KEY_TEXT] = hits
            if evidence:
                found[path.relative_to(root).as_posix()] = dict(evidence)
    return found


def test_a_new_long_term_prediction_reader_was_not_reviewed():
    """A module that reads ``long_term_prediction`` (or a strategy's graded outcomes) and is not in
    ``REVIEWED_READERS`` fails the build. Add it with what it does across 19 Nov 2026."""
    found = find_long_term_prediction_readers(REPO)
    unreviewed = {path: why for path, why in found.items() if path not in REVIEWED_READERS}
    assert not unreviewed, (
        "these modules read `long_term_prediction` rows and nobody has said how they treat the "
        "19 Nov 2026 break (R7 off, same-day sale): add each to REVIEWED_READERS with a treatment "
        f"and a sentence: {unreviewed}")


def test_a_reviewed_long_term_prediction_reader_no_longer_reads_it():
    """A listed module that no longer reads the table is a stale entry: the list would say a reviewed
    reader exists where none does, and a later reader of the same name would inherit the review."""
    found = find_long_term_prediction_readers(REPO)
    stale = sorted(path for path in REVIEWED_READERS if path not in found)
    assert not stale, f"listed, but the scan finds no read of the table or its outcomes in: {stale}"


def test_every_reviewed_long_term_prediction_reader_says_how_it_treats_the_19_nov_break():
    for path, entry in REVIEWED_READERS.items():
        assert (REPO / path).is_file(), f"{path} is not a file of this repository"
        treatment, sentence, _evidence = entry
        assert treatment in TREATMENTS, (path, treatment)
        assert len(sentence.split()) >= 10, f"{path}: say what it does across 19 Nov 2026"


def test_a_reader_called_cut_by_the_version_did_not_go_through_the_version_cut():
    """``CUT`` is a claim about structure: the module takes its counts through one of the functions that
    start at the strategy's parameter version. A module that reads the rows with its own SQL cannot be
    called cut, and one that goes through the cut cannot be called open."""
    cutting = {"strategy_outcomes_since_version", "compute_eligibility", "demotion_verdict",
               "propose_nudge", "strategy_unfilled_what_if_since_version", "_graded_rows",
               "_split_graded_rows"}
    found = find_long_term_prediction_readers(REPO)
    for path, (treatment, _sentence, _evidence) in REVIEWED_READERS.items():
        used = {why.removeprefix("uses ") for why in found.get(path, {})}
        if treatment == CUT:
            assert used & cutting, f"{path} is called CUT but calls no function that cuts: {used}"
        if treatment == OPEN:
            assert not used & cutting, f"{path} goes through the cut but is called OPEN: {used}"
        if treatment == CUT_OWN:
            assert not used & cutting, f"{path} is called CUT_OWN but imports the learner's cut"
            assert _names_in_code(REPO / path, "strategy_parameter_version"), (
                f"{path} is called CUT_OWN but never names the version table in code")


def test_the_readers_that_still_pool_both_regimes_are_the_known_ones():
    """The open list, pinned: empty since L-5 (b) closed GR-5 row 6 (the council's day count). A reader
    added as OPEN, or one that stops cutting, changes this list in the same commit."""
    open_ones = sorted(path for path, (treatment, *_rest) in REVIEWED_READERS.items() if treatment == OPEN)
    assert open_ones == []


def test_the_reader_scan_reads_code_not_prose(tmp_path):
    """The scan is the guard's eyes. A planted tree: SQL text, an imported constant and a call are
    found; a docstring, a bare string statement and a comment that only talk about the table are not."""
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (tmp_path / "scripts").mkdir()
    (src / "sql.py").write_text('ROWS = "SELECT * FROM long_term_prediction"\n')
    (src / "constant.py").write_text("from tbot.storage.shadow import LONG_TERM_PREDICTION_TABLE\n")
    (src / "call.py").write_text(
        "def f(c):\n    return strategy_outcomes_since_version(c, 'long_term')\n")
    (src / "prose.py").write_text(
        '"""Reads long_term_prediction."""\n'
        "# long_term_prediction, in a comment\n"
        "X = 1\n"
        '"""long_term_prediction, a bare string under X"""\n'
        "def g():\n"
        '    """strategy_outcomes_since_version in a docstring"""\n')
    (tmp_path / "scripts" / "tool.py").write_text("t = 'long_term_prediction'\n")
    found = find_long_term_prediction_readers(tmp_path)
    assert sorted(found) == ["scripts/tool.py", "src/pkg/call.py", "src/pkg/constant.py",
                             "src/pkg/sql.py"]


# ---------------------------------------------- the scan, broadened (review L3, 21 Nov 2026)
def _planted(tmp_path, files: dict[str, str]) -> dict:
    for rel, text in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return find_long_term_prediction_readers(tmp_path)


@pytest.mark.parametrize("label, text", [
    ("concatenation", 'T = "long_term_" + "prediction"\n'),
    ("a three-part concatenation", 'T = "long" + "_term_" + "prediction"\n'),
    ("a join of constants", 'T = "_".join(["long_term", "prediction"])\n'),
    ("a join of a tuple", 'T = "".join(("long_term_", "prediction"))\n'),
    ("upper case SQL", 'Q = "SELECT * FROM LONG_TERM_PREDICTION WHERE risk_allowed = 1"\n'),
    ("a getattr of the constant's name", 'T = getattr(shadow, "LONG_TERM_PREDICTION_TABLE")\n'),
    ("an f-string with a constant table", 'Q = f"SELECT * FROM long_term_prediction WHERE id = {i}"\n'),
])
def test_the_reader_scan_found_a_read_the_first_scan_missed(tmp_path, label, text):
    found = _planted(tmp_path, {"src/pkg/reader.py": text})
    assert list(found) == ["src/pkg/reader.py"], f"the scan did not see {label}"


def test_the_reader_scan_found_a_read_in_a_sql_or_shell_file(tmp_path):
    found = _planted(tmp_path, {
        "src/pkg/view.sql": "CREATE VIEW v AS SELECT * FROM long_term_prediction;\n",
        "scripts/report.sh": 'sqlite3 "$DB" "select count(*) from LONG_TERM_PREDICTION"\n',
        "scripts/notes.txt": "long_term_prediction is mentioned in a text file the scan does not read\n",
        "scripts/other.sql": "SELECT 1;\n"})
    assert sorted(found) == ["scripts/report.sh", "src/pkg/view.sql"]


def test_a_folded_name_is_counted_once_not_once_per_part(tmp_path):
    found = _planted(tmp_path, {"src/pkg/reader.py": 'T = "long_term_" + "pre" + "diction"\nU = "long_term_prediction"\n'})
    assert found["src/pkg/reader.py"] == {KEY_CODE: 2}


def test_the_reader_scan_still_reads_prose_as_prose(tmp_path):
    """Folding and case-insensitivity must not turn a docstring, a comment or a bare string into a read."""
    found = _planted(tmp_path, {"src/pkg/prose.py": (
        '"""Reads LONG_TERM_PREDICTION."""\n'
        "# long_term_prediction in a comment\n"
        "X = 1\n"
        '"long_term_prediction, a bare string under X"\n'
        "def g():\n"
        '    """long_term_prediction in a docstring"""\n')})
    assert found == {}


# --------------------------- each listed module's reads, pinned by equality (review L2, 21 Nov 2026)
def test_a_listed_reader_gained_a_read_nobody_reviewed():
    """The list says not only WHICH modules read ``long_term_prediction`` but what each one may do: the
    third element of every entry is the exact evidence the scan finds in it, with counts. A module that
    gains a raw SQL read, a use of a table constant or a call of an outcome function (the review planted a
    string constant at the end of five listed modules, and the
    list stayed green) now fails until its entry is changed, by someone who has said what the new read does
    across 19 Nov 2026."""
    found = find_long_term_prediction_readers(REPO)
    drift = {path: {"reviewed": evidence, "found": found.get(path, {})}
             for path, (_t, _s, evidence) in REVIEWED_READERS.items() if found.get(path) != evidence}
    assert not drift, (
        "a listed module reads the table or its outcomes differently from what was reviewed; if the new "
        f"read is right, say so in its entry (evidence and sentence): {drift}")


def test_a_second_raw_read_in_a_module_that_already_names_the_table_changed_its_evidence(tmp_path):
    """The planted-tree proof of the count: a module that already holds one raw read and gains a second is
    not the same module to the guard (a set of kinds would have passed it)."""
    one = _planted(tmp_path / "one", {"src/pkg/m.py": 'Q = "SELECT * FROM long_term_prediction"\n'})
    two = _planted(tmp_path / "two", {"src/pkg/m.py": (
        'Q = "SELECT * FROM long_term_prediction"\n'
        'R = "SELECT * FROM long_term_prediction WHERE risk_allowed = 1"\n')})
    assert one["src/pkg/m.py"] == {KEY_CODE: 1} and two["src/pkg/m.py"] == {KEY_CODE: 2}
    uses_one = _planted(tmp_path / "u1", {"src/pkg/m.py": "x = LONG_TERM_PREDICTION_TABLE\n"})
    uses_two = _planted(tmp_path / "u2", {"src/pkg/m.py": (
        "x = LONG_TERM_PREDICTION_TABLE\ny = f'SELECT * FROM {LONG_TERM_PREDICTION_TABLE}'\n")})
    assert uses_one != uses_two
