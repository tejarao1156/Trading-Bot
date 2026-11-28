"""MONEY-FIGURES step 6 (plan row 30): the standard error and the lower bound are READINGS. Nothing refuses, sizes, exits or switches
a strategy by them: the profit lock and the money verdict still read sums (making them read a bound is H4, #105, and needs the
operator's word), and Kill 3 is a report that stops nothing.

This is a tripwire, not a proof: a bound that travels through a payload key, a file or a string is not seen here. It fails the build
when (a) a module of the decision path imports or names the summary, (b) a fresh interpreter that imports the engine, the risk rules,
the paper strategy and the broker loads it, (c) the sources of the review's decision functions change (their digests are pinned from
the commit before this build), (d) a new module reads it without a review, or (e) the leaf itself grows I/O, a clock or a random number.
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import subprocess
import sys
from pathlib import Path

from tbot.research import pnl_summary as ps
from tbot.research import rule_review as rr

SRC = Path(__file__).resolve().parents[1] / "src" / "tbot"
DECISION_PATHS = ("engine.py", "capital.py", "risk", "paper_trading", "shadow_learning", "broker")
NAMES = {"pnl_summary", "PnlSummary", "clustered_se", "se_text", "summary_text", "summary_json"}
"""The leaf's names. ``usd`` is left out: it is a plain formatter and ``storage/trades.py`` has a local of that name."""

REVIEWED_READERS = {
    "research/eod_review.py": "the end-of-day review's streams, paper line, break-even lines and the Kill-3 report (a report)",
    # W3 (27 Nov 2026): the evening arm table's pre-registered family read takes the session-clustered SE and the one-sided t bound of a paired effect from the one formula (offline research, a report: nothing decides from it)
    "research/evening_arms.py": "the evening arm table's family read: the session-clustered SE and t bound of a paired effect (offline; proposes nothing live)",
    "research/rule_review.py": "the daily review's money text (display); profit_lock, judge_money and losing_streak do not read it",
    "research/rule_review_record.py": "the day file and its JSON",
    "research/take_profit_shadow.py": "the take-profit shadow's report lines only (`_reading`); `decision`, `bootstrap_bound`, `build_day` and `to_json` do not read it",
    "storage/roundtrips.py": "the /api/pnl windows (display)",
    "web/api.py": "the exit-arms report's clustered SE (one formula) and the page's payloads",
    "web/trades_view.py": "the /api/all_trades blocks (display)",
}


def _python_files(*parts: str):
    for part in parts:
        target = SRC / part
        yield from ([target] if target.is_file() else sorted(target.rglob("*.py")))


def _reads(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if (node.module or "").endswith("pnl_summary") or any(a.name == "pnl_summary" for a in node.names):
                found.append(f"line {node.lineno}: from {node.module} import ...")
        elif isinstance(node, ast.Import):
            found.extend(f"line {node.lineno}: import {a.name}" for a in node.names if a.name.endswith("pnl_summary"))
        elif isinstance(node, ast.Name) and node.id in NAMES:
            found.append(f"line {node.lineno}: the name {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in NAMES:
            found.append(f"line {node.lineno}: the attribute {node.attr}")
    return found


def test_the_money_summary_reached_a_decision():
    leaked = {str(p.relative_to(SRC)): hits for p in _python_files(*DECISION_PATHS) if (hits := _reads(p))}
    assert not leaked, f"a decision module reads the money summary: {leaked}"


def test_the_decision_modules_loaded_the_money_summary_in_a_fresh_interpreter():
    """The engine, the risk rules, the paper strategy and the broker are imported in a child process: the summary is not loaded.
    The source folder goes in through ``sys.path`` and not ``PYTHONPATH``: the main checkout's path holds a colon, which splits it."""
    code = (
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import tbot.engine, tbot.risk.rules, tbot.risk.exits, tbot.paper_trading.compute.long_term, "
        "tbot.paper_trading.risk.long_term_exits, tbot.broker.webull\n"
        "print('tbot.research.pnl_summary' in sys.modules)\n")
    proc = subprocess.run([sys.executable, "-c", code, str(SRC.parent)], capture_output=True, text=True, timeout=120,
                          env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())})
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert proc.stdout.strip().splitlines()[-1] == "False", "importing the engine path loaded the money summary"


PINNED_SOURCES = {
    # sha256 (first 16 hex) of inspect.getsource, taken at 20529576, the commit before this build. A change here is a change of how the
    # review decides: it needs a new brief, his word (H4, #105) and a new digest with its reason.
    "profit_lock": "cbcd8bedd9c64b47",
    "judge_money": "630fe22ff4eb2e7d",
    "losing_streak": "ef48c5cd47380cce",
    "choose_step": "927a0e545459347a",
    "decide": "f5457c1b07125a1e",
    "_evidence_candidate": "c474b10267d62a37",
    "_failed_in_window": "0169e73844c81760",
    "worst_group": "67b9b77d5bd049b9",
    "judge_changes": "85417de566be9425",
    "_money_window": "2fb566a3924296a7",
}


def test_the_profit_lock_and_the_money_verdict_read_the_bound():
    """The decision functions of the daily review are byte for byte the ones before this build: they read sums, never the SE."""
    now = {name: hashlib.sha256(inspect.getsource(getattr(rr, name)).encode()).hexdigest()[:16] for name in PINNED_SOURCES}
    assert now == PINNED_SOURCES, {k: (PINNED_SOURCES[k], now[k]) for k in now if now[k] != PINNED_SOURCES[k]}
    for name in PINNED_SOURCES:
        names = {n.id for n in ast.walk(ast.parse(inspect.getsource(getattr(rr, name)))) if isinstance(n, ast.Name)}
        names |= {n.attr for n in ast.walk(ast.parse(inspect.getsource(getattr(rr, name)))) if isinstance(n, ast.Attribute)}
        assert not names & ({"own_values", "what_if_values", "se_text", "summarize", "summary", "pnl"} | NAMES), name


def test_a_new_module_read_the_money_summary_unreviewed():
    """Every module of ``src`` that names the summary is listed with what it does with it; a new reader fails the build until it is."""
    readers = {str(p.relative_to(SRC)) for p in sorted(SRC.rglob("*.py")) if p.name != "pnl_summary.py" and _reads(p)}
    assert readers == set(REVIEWED_READERS), (sorted(readers - set(REVIEWED_READERS)), sorted(set(REVIEWED_READERS) - readers))


def test_the_money_summary_grew_a_clock_a_file_or_a_random_number():
    tree = ast.parse(Path(ps.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0] if node.level == 0 else "relative")
    assert imported <= {"__future__", "math", "collections", "dataclasses", "functools", "typing", "tbot", "scipy"}, imported
    tbot_imports = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("tbot")}
    assert tbot_imports == {"tbot.research.metrics"}, tbot_imports
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
              for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not called & {"open", "now", "today", "time", "random", "connect", "execute", "sleep"}, called
