"""W3-REVIEW (21 Nov 2026): the daily rule review must never reach an order, the settings writer or the sealed tape.

CLAUDE.md sections 3, 4 and 7. `tbot.research.rule_review`, `rule_review_record`, the change ledger's writer and its read door are
pure or read-only: none imports the settings writer (`tbot.storage.config_sync`), the capital module, the engine, a broker, the
risk layer, the app or the dashboard; and no module of the order path imports the review or the ledger's WRITER. The sealed tape
(`LESSONS.md`, 19 Nov: every row after 2025-09-16 of the 8-year Databento tape is reserved for one out-of-sample test) is never
read: none of them imports a tape loader. Checked by reading imports, in the pattern of `test_eod_review_cannot_reach_the_live_desk.py`.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
NEW = ("tbot.research.rule_review", "tbot.research.rule_review_record", "tbot.ops.change_ledger", "tbot.learning.change_ledger_door",
       "tbot.research.practice_splits", "tbot.research.trade_book", "tbot.research.promotion_freeze", "tbot.research.fair_price_null", "tbot.research.stop_pair",
       "tbot.research.target_record", "tbot.research.paper_changes", "tbot.research.change_response", "tbot.research.cycle_spots")
WRITER = "tbot.ops.change_ledger"
REVIEW = ("tbot.research.rule_review", "tbot.research.rule_review_record", "tbot.research.practice_splits", "tbot.research.trade_book",
          "tbot.research.promotion_freeze", "tbot.research.fair_price_null", "tbot.research.stop_pair",
          "tbot.research.target_record", "tbot.research.paper_changes", "tbot.research.change_response", "tbot.research.cycle_spots",
          "tbot.research.gap_max_shadow")
"""DR-LEARN (22 Nov 2026) added the splits, the trade book and the freeze read door: pure or read-only too. F12 (24 Nov 2026) adds the
fair-price null and F14 the stop pair: pure, no I/O, no clock, no random numbers. W3 (27 Nov 2026) adds his target, the paper-change log, the
before-and-after per change and the chain-rows reader (one SELECT): none imports an order path directly. The arms engine (``evening_arms``) is NOT
listed in NEW: it imports the live exit function to replay a decision, so it has its own guard, ``tests/test_evening_arms_cannot_reach_the_live_desk.py``. The gap-max practice copy (7 Dec 2026) is in REVIEW and not in NEW for the same reason (it replays the live exit and the gate's readings); its own guard is ``tests/test_gap_max_shadow_cannot_reach_the_live_desk.py``."""
FORBIDDEN_FOR_THE_NEW = (
    "tbot.storage.config_sync", "tbot.capital", "tbot.money", "tbot.engine", "tbot.broker", "tbot.risk", "tbot.paper_trading",
    "tbot.app", "tbot.web",
)
TAPE = ("tbot.data.databento", "tbot.data.databento_cli", "tbot.research.opra_cache", "tbot.research.opra_symbols",
        "tbot.research.event_study", "tbot.shadow_learning.rules.research")
RESEARCH_PACKAGES = ("tbot.research", "tbot.shadow_learning.research")
LIVE_ORDER_PATH = ("tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.broker", "tbot.capital", "tbot.money", "tbot.app", "tbot.web",
                   "tbot.storage.config_sync", "tbot.storage.config_table")


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _module(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _imports(path: pathlib.Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.extend((a.name, node.lineno) for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
            out.extend((f"{node.module}.{a.name}", node.lineno) for a in node.names)
    return out


def _files(module: str) -> pathlib.Path:
    return SRC.parent / (module.replace(".", "/") + ".py")


def test_the_review_and_the_ledger_import_no_order_path_and_no_settings_writer():
    for module in NEW:
        for name, line in _imports(_files(module)):
            assert not any(_under(name, f) for f in FORBIDDEN_FOR_THE_NEW), f"{module}:{line} imports {name}"


def test_the_review_read_the_sealed_tape():
    """DIRECT imports only: the package `tbot.shadow_learning.rules.research` imports the OPRA cache in its `__init__`, so a
    transitive check through `eod_review` would always reach it and prove nothing. The new modules name no tape loader, and read
    no file of the Databento cache: they read the ledger, the option book and the bar record of this bot (Sep 2026 on)."""
    for module in (*REVIEW, WRITER, "tbot.learning.change_ledger_door"):
        names = [n for n, _ in _imports(_files(module))]
        tape = sorted(n for n in names if any(_under(n, t) for t in TAPE))
        assert not tape, f"{module} imports the tape loaders {tape}"
        text = _files(module).read_text()
        assert "databento_cache" not in text and "prereg" not in text, module


def test_no_order_path_module_imports_the_review_or_the_ledger_writer():
    offenders = []
    for path in SRC.rglob("*.py"):
        name = _module(path)
        if any(_under(name, p) for p in RESEARCH_PACKAGES) or _under(name, WRITER):
            continue
        if not any(_under(name, p) for p in LIVE_ORDER_PATH):
            continue
        for imported, line in _imports(path):
            if any(_under(imported, n) for n in (*REVIEW, WRITER)):
                offenders.append(f"{name}:{line} imports {imported}")
    assert not offenders, "\n".join(offenders)


def test_only_the_review_scripts_import_the_ledger_writer():
    users = []
    for path in SRC.rglob("*.py"):
        name = _module(path)
        if name == WRITER:
            continue
        if any(_under(n, WRITER) for n, _ in _imports(path)):
            users.append(name)
    assert users == [], f"the bot's own code imports the ledger writer: {users}"


def test_the_ledger_door_is_read_only():
    text = (SRC / "learning" / "change_ledger_door.py").read_text()
    for forbidden in ("write_text", "os.open", "open(", ".write(", "os.replace", "mkdir", "unlink"):
        assert forbidden not in text.replace("``", ""), forbidden
