"""The daily review must never reach a real order (CLAUDE.md section 3, 9 Nov 2026).

The design is "log, never apply": no function in ``tbot.llm.daily_review``,
``tbot.llm.daily_review_inputs``, ``tbot.llm.daily_review_board``,
``tbot.llm.daily_review_client`` or ``tbot.llm.daily_review_paid_spend`` writes a
live settings row, and nothing in the real/paper order path may import any of them.
Structural, in the exact pattern of
``tests/test_parameter_tuner_cannot_reach_the_live_desk.py`` (itself mirroring
``tests/test_model_proposed_books_cannot_reach_the_live_desk.py``): checked by reading
imports, not by trusting a docstring.

``tbot.llm.daily_review_paid_spend`` (DAILY-REVIEW-GAPS, 9 Nov 2026) is the daily
review's own paid-model fallback ledger, added to this file's own list rather than
a new, separate test file: it is one more module in the SAME daily-review family
this file already guards, booking real dollars exactly like
``tbot.llm.council_paid_spend`` does for the parameter council -- not a reason for
a parallel import-closure test, the same judgement
``test_daily_review_discussion_cannot_reach_the_live_desk.py``'s own docstring
explains for why THAT feature got a separate file instead (a different, larger
family of new modules landing the same night, picked for lower collision risk
during a file-disjoint parallel build -- not applicable here).
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

NEW_MODULES = (
    "tbot.llm.daily_review",
    "tbot.llm.daily_review_inputs",
    "tbot.llm.daily_review_board",
    "tbot.llm.daily_review_client",
    "tbot.llm.daily_review_paid_spend",
)

# The real/paper order path. A module here reaching a daily-review module would mean
# the review's own closed verdict could influence an actual fill, not just a
# reviewable dashboard row.
LIVE_ORDER_PATH = (
    "tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital", "tbot.money",
    "tbot.paper_trading.compute.long_term", "tbot.compute.decision", "tbot.compute.money_gate",
    "tbot.shadow_learning.compute.signal_desk", "tbot.shadow_learning.compute.opening_drive", "tbot.shadow_learning.compute.macd_rsi",
    "tbot.shadow_learning.strategy_space",
    "tbot.compute.contract_selection",  # the drive's contract pick, shared (11 Nov 2026)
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


def test_the_new_modules_exist_and_are_under_tbot_llm():
    for module in NEW_MODULES:
        path = SRC / "llm" / f"{module.rsplit('.', 1)[-1]}.py"
        assert path.exists(), f"{module} is not where this test expects it"


def test_no_live_order_module_imports_a_daily_review_module_directly():
    offenders = []
    for name, path in _sources():
        if not any(_under(name, prefix) for prefix in LIVE_ORDER_PATH):
            continue
        for module, line in _imports(path):
            if any(module == new or _under(module, new) for new in NEW_MODULES):
                offenders.append(f"{name}:{line} imports {module}")
    assert not offenders, "\n".join(offenders)


def test_no_live_order_module_transitively_imports_a_daily_review_module():
    """The transitive closure, not just the direct one -- a module one hop away (e.g.
    something `tbot.risk` imports, which itself imports a daily-review module) would
    be the same defect wearing an extra layer of indirection."""
    graph: dict[str, set[str]] = {}
    for name, path in _sources():
        graph[name] = {m for m, _ in _imports(path) if m.startswith("tbot")}

    def reaches(start: str, targets: tuple[str, ...]) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in graph.get(cur, ()):
                if any(nxt == t or _under(nxt, t) for t in targets):
                    return True
                stack.append(nxt)
        return False

    offenders = [name for name, _ in _sources()
                if any(_under(name, p) for p in LIVE_ORDER_PATH)
                and reaches(name, NEW_MODULES)]
    assert not offenders, offenders


def test_daily_review_writes_no_settings_row_and_no_order_table_anywhere():
    """Each module may write only its own board/state files -- never a settings row,
    never the live engine's own trading tables. Checked two ways, neither trusting the
    docstring's claim alone: no import of the settings-write module, and no literal
    SQL write to `settings`, `position`, `fill` or `order_events` anywhere in the
    source text (a docstring mentioning one of those in prose is not an offence; an
    actual import or a literal SQL write is)."""
    forbidden_sql = (
        "UPDATE settings", "INSERT INTO settings", "DELETE FROM settings",
        "INSERT INTO position", "UPDATE position", "INSERT INTO fill",
        "INSERT INTO order_events",
    )
    offenders = []
    for module in NEW_MODULES:
        path = SRC / "llm" / f"{module.rsplit('.', 1)[-1]}.py"
        for mod, line in _imports(path):
            if _under(mod, "tbot.storage.config_sync"):
                offenders.append(f"{module}:{line} imports {mod}")
        text = path.read_text()
        for sql in forbidden_sql:
            if sql in text:
                offenders.append(f"{module}: contains {sql!r}")
    assert not offenders, offenders


def test_daily_review_modules_only_select_from_the_ledger():
    """``tbot.llm.daily_review_inputs`` is the one module here that talks to sqlite;
    it may only ever SELECT from the trading ledger -- a mutating verb anywhere in its
    source is a defect in a module documented as read-only."""
    path = SRC / "llm" / "daily_review_inputs.py"
    text = path.read_text()
    for verb in ("UPDATE ", "INSERT ", "DELETE ", "DROP ", "ALTER ", "CREATE "):
        assert verb not in text, verb
