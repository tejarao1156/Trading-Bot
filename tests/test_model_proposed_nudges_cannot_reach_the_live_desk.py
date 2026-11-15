"""A model-sourced parameter nudge must never reach a real order (CLAUDE.md section 3,
MODEL-SOURCED-NUDGE, 9 Nov 2026).

``tbot.learning.model_proposed_nudges`` lets a model propose a bounded nudge for an
already-whitelisted tunable key, validated structurally and written through the exact same
``parameter_tuner.record_proposal`` path a measured nudge already uses -- never applied by
this module or any other. Structural, in the pattern of
``tests/test_model_proposed_books_cannot_reach_the_live_desk.py`` and
``tests/test_parameter_tuner_cannot_reach_the_live_desk.py``: checked by reading imports,
not by trusting a docstring.

This module deals with ``long_term`` as a valid STRATEGY NAME (a model may propose a nudge
for one of its three whitelisted keys, per this build's own scope) without ever importing
any part of its actual order path -- the forward check below mirrors
``tests/test_shadow_auto_promotion_cannot_reach_long_term.py``'s own pattern, applied here
even though (unlike ``shadow_auto_promotion``) this module never writes a live settings row
at all; the long-term exclusion that matters for THIS module is "never import long_term's
code", not "never write its settings", since the write path is a downstream module's
concern (``shadow_auto_promotion``), not this one's.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

NEW_MODULE = "tbot.learning.model_proposed_nudges"

# The real/paper order path -- mirrors every other "cannot reach the live desk" test here.
LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
    "tbot.compute.contract_selection",  # the drive's contract pick, shared (11 Nov 2026)
)

# long_term's own order path specifically -- this module must never reach it by any
# number of import hops, mirroring test_shadow_auto_promotion_cannot_reach_long_term.py.
LONG_TERM_PATH = (
    "tbot.paper_trading.compute.long_term", "tbot.paper_trading.risk.long_term_exits", "tbot.paper_trading.storage.long_term_log",
    "tbot.paper_trading.web.long_term_view",
)


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _imports(path: pathlib.Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
    return out


def _sources():
    for path in sorted(SRC.rglob("*.py")):
        yield _module_name(path), path


def _graph() -> dict[str, set[str]]:
    return {name: {m for m, _ in _imports(path) if m.startswith("tbot")}
           for name, path in _sources()}


def _reaches(graph: dict[str, set[str]], start: str,
            target_prefixes: tuple[str, ...]) -> list[str]:
    seen: set[str] = set()
    stack: list[list[str]] = [[start]]
    while stack:
        path = stack.pop()
        cur = path[-1]
        if cur in seen:
            continue
        seen.add(cur)
        for nxt in graph.get(cur, ()):
            if any(_under(nxt, p) for p in target_prefixes):
                return [*path, nxt]
            stack.append([*path, nxt])
    return []


def test_the_new_module_exists_and_is_under_tbot_learning():
    path = SRC / "learning" / "model_proposed_nudges.py"
    assert path.exists(), f"{NEW_MODULE} is not where this test expects it"


# ---------------------------------------------------------- forward: long_term unreachable
#
# Not a full-LIVE_ORDER_PATH forward check: this module deliberately reuses
# `tbot.learning.shadow.independent_rows` (the exact same, already-reviewed grading
# primitive `parameter_tuner.py` and `shadow_auto_promotion.py` already reuse), which itself
# transitively reaches `tbot.risk.exits` for shared type/overlap logic -- a read-only grading
# dependency, never a write path, the identical property `shadow_auto_promotion.py`'s own
# test file already accepts by scoping ITS forward check to `LONG_TERM_PATH` specifically
# rather than the full live-order tuple. This module follows that same, established scope.


def test_model_proposed_nudges_does_not_directly_import_anything_under_long_term():
    path = SRC / "learning" / "model_proposed_nudges.py"
    offenders = [f"{NEW_MODULE}:{line} imports {module}"
                for module, line in _imports(path)
                if any(_under(module, p) for p in LONG_TERM_PATH)]
    assert not offenders, "\n".join(offenders)


def test_model_proposed_nudges_does_not_transitively_reach_long_term():
    graph = _graph()
    path = _reaches(graph, NEW_MODULE, LONG_TERM_PATH)
    assert not path, (
        f"{NEW_MODULE} transitively reaches long_term's own order path via: "
        f"{' -> '.join(path)}")


# ---------------------------------------------------------- backward: live order path cannot
# reach this module either


def test_no_live_order_module_imports_model_proposed_nudges_directly():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module, line in _imports(path):
            if module == NEW_MODULE or _under(module, NEW_MODULE):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_model_proposed_nudges():
    graph = _graph()

    def reaches(start: str, target: str) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in graph.get(cur, ()):
                if nxt == target or _under(nxt, target):
                    return True
                stack.append(nxt)
        return False

    offenders = [name for name, _ in _sources()
                if any(_under(name, p) for p in LIVE_ORDER_PATH)
                and reaches(name, NEW_MODULE)]
    assert not offenders, offenders


# ---------------------------------------------------------------------- model layer boundary


def test_model_proposed_nudges_imports_no_part_of_the_model_layer():
    """This module takes plain values from whatever already extracted them from a model's
    typed answer, never a model-layer type itself -- mirrors
    test_model_proposed_books_imports_no_part_of_the_model_layer exactly."""
    path = SRC / "learning" / "model_proposed_nudges.py"
    for module, line in _imports(path):
        assert not (_under(module, "tbot.llm") or _under(module, "tbot.agents")), (
            f"{NEW_MODULE}:{line} imports {module}")


def test_model_proposed_nudges_never_writes_a_settings_row_itself():
    """This module's only write path is `parameter_tuner.record_proposal` -- it must never
    import `tbot.storage.config_sync` (the one module that CAN write a settings row) and
    must never contain a literal UPDATE/INSERT/DELETE against `settings` anywhere in its
    source text."""
    path = SRC / "learning" / "model_proposed_nudges.py"
    for module, line in _imports(path):
        assert not _under(module, "tbot.storage.config_sync"), (
            f"{NEW_MODULE}:{line} imports {module}")
    text = path.read_text()
    for sql in ("UPDATE settings", "INSERT INTO settings", "DELETE FROM settings"):
        assert sql not in text, sql


# ------------------------------------------------------------------------- the type produced


def test_a_valid_model_nudge_produces_the_identical_proposal_type_a_measured_nudge_uses(
        tmp_path):
    """"the model proposes, the engine validates" is not actually true of this path unless
    the two produce the identical type."""
    import datetime as dt

    from tbot.learning import model_proposed_nudges as mpn
    from tbot.learning import parameter_tuner as pt
    from tbot.market_calendar import ET
    from tbot.storage.db import connect, migrate
    from tbot.storage.shadow import record_shadow_candidate, resolve_prediction

    conn = connect(tmp_path / "tbot.sqlite3")
    try:
        migrate(conn)
        base = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)
        for i in range(20):
            at = base + dt.timedelta(hours=2 * i)
            due = at + dt.timedelta(hours=1)
            occ = f"TSLA261120C004{i:02d}000"
            record_shadow_candidate(
                conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
                occ_symbol=occ, root="TSLA", right="C", strike=400.0,
                expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
                ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
                iv=0.5, spot=400.0, spot_source="t", signal="macd_rsi", confidence=0.55,
                hold_hours=1.0, risk_allowed=True, refusing_rule=None, quantity=1,
                resolve_after=due)
            row = conn.execute(
                "SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
                (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
            resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                              exit_source="book", pnl_dollars=10.0, pnl_pct=0.25,
                              resolution="WIN")
        from tbot.storage.config_table import BOUNDS
        lo, hi = BOUNDS["macd_rsi_adx_flat"]
        proposal = mpn.NudgeProposal(
            strategy="macd_rsi", key="macd_rsi_adx_flat",
            proposed_value=lo + (hi - lo) * 0.8, reasoning="test")
        outcome = mpn.validate_model_nudge(conn, proposal, current_value=lo)
        assert isinstance(outcome, pt.Proposal)
    finally:
        conn.close()
