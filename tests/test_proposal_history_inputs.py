"""``tbot.llm.proposal_history_inputs.ProposalHistoryDoor`` -- the sidecar's own read-only
door onto ``strategy_parameter_proposal_history`` (RUN-COUNCIL-NOW, Part C, 15 Nov 2026).
"""
import ast
import datetime as dt
from pathlib import Path

import pytest

from tbot.learning import parameter_tuner as pt
from tbot.llm.proposal_history_inputs import ProposalHistoryDoor
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate

SRC = Path(__file__).resolve().parents[1] / "src" / "tbot" / "llm" / "proposal_history_inputs.py"
BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    yield conn, path
    conn.close()


def test_recent_returns_empty_with_no_history(ledger):
    _, path = ledger
    assert ProposalHistoryDoor(path).recent("long_term", "long_term_stop_fraction") == []


def test_recent_reads_real_values_newest_first(ledger):
    conn, path = ledger
    first = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                        current_value=0.20, proposed_value=0.25,
                        measured_target=0.35, independent_n=24)
    pt.record_proposal(conn, first, now=BASE)
    second = pt.Proposal(strategy="long_term", key="long_term_stop_fraction",
                         current_value=0.20, proposed_value=0.30,
                         measured_target=0.40, independent_n=28)
    pt.record_proposal(conn, second, now=BASE + dt.timedelta(hours=1))

    assert ProposalHistoryDoor(path).recent("long_term", "long_term_stop_fraction") == [
        0.30, 0.25]


def test_recent_respects_the_limit(ledger):
    conn, path = ledger
    for i in range(10):
        p = pt.Proposal(strategy="opening_drive", key="opening_drive_move_threshold",
                        current_value=0.003, proposed_value=0.003 + i * 0.0001,
                        measured_target=0.004, independent_n=20 + i)
        pt.record_proposal(conn, p, now=BASE + dt.timedelta(hours=i))

    assert len(ProposalHistoryDoor(path).recent(
        "opening_drive", "opening_drive_move_threshold", limit=3)) == 3


def test_fails_open_on_a_missing_file(tmp_path):
    door = ProposalHistoryDoor(tmp_path / "does_not_exist.sqlite3")
    assert door.recent("long_term", "long_term_stop_fraction") == []


def test_proposal_history_inputs_imports_only_stdlib():
    tree = ast.parse(SRC.read_text())
    forbidden = ("tbot.storage", "tbot.shadow_learning.storage", "tbot.paper_trading.storage",
                 "tbot.learning", "tbot.shadow_learning.learning", "tbot.paper_trading.learning",
                 "tbot.config", "tbot.web", "tbot.paper_trading.web")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [n.name for n in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        else:
            continue
        for name in names:
            assert not any(name == f or name.startswith(f + ".") for f in forbidden), name


def test_proposal_history_door_never_writes():
    text = SRC.read_text().upper()
    for verb in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER "):
        assert verb not in text, verb
