"""Hunk H9 of the wave-2 build: the once-a-day call of the PD-2 big-move record after the close
(``Application._run_big_moves_nightly``). Group W2-RECORDS wrote it as text (``hunks/H9.patch``); ``src/tbot/app.py``
belongs to group W2-MONEY, so these tests are RED in the records worktree and turn green when the integrator applies the
hunk after W2-MONEY merges. They were run green with the hunk applied to this tree and the hunk reverted again.

``tbot.research.big_moves.maybe_run_nightly`` is the only writer of ``big_move_record``; without this call the table has
no writer the bot reaches (``tests/test_every_table_the_schema_creates_has_a_writer_the_bot_reaches.py`` and the
dead-symbol guard are red for the same reason until the hunk is applied).
"""
import ast
import datetime as dt
import json
import logging
from pathlib import Path

from tbot import app as app_module
from tbot.market_calendar import session_for
from tbot.research import big_moves
from tbot.storage import big_moves as store
from tbot.storage.db import connect, migrate

APP = Path(app_module.__file__)
DAY = dt.date(2026, 11, 18)


def _method(name: str) -> ast.FunctionDef:
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Application")
    return next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)


def test_the_big_move_record_had_no_caller_in_the_application():
    names = {n.name for n in ast.walk(ast.parse(APP.read_text(encoding="utf-8"))) if isinstance(n, ast.FunctionDef)}
    assert "_run_big_moves_nightly" in names, "hunk H9 is not applied: nothing calls the PD-2 pass"
    calls = [n for n in ast.walk(_method("_run_big_moves_nightly")) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "_maybe_run_big_moves"]
    assert len(calls) == 1
    assert app_module._maybe_run_big_moves is big_moves.maybe_run_nightly


def test_the_big_move_pass_ran_on_the_loop_threads_hot_path():
    """The call sits in the tail of ``run_once``, behind the room check (a skipped pass is retried by a later cycle),
    inside its own try so a fault cannot cost the cycle, and after the close only (the pass's own gate)."""
    run_once = _method("run_once")
    guarded = False
    for node in ast.walk(run_once):
        if isinstance(node, ast.Try) and any(isinstance(h, ast.ExceptHandler) for h in node.handlers):
            body = ast.unparse(ast.Module(body=node.body, type_ignores=[]))
            if "_run_big_moves_nightly" in body:
                guarded = True
                assert "_tail_may_run('big_moves_nightly'" in body and "resumable=True" in body, body
                assert "TAIL_LOCAL_MIN_ROOM_S" in body
    assert guarded, "the call is not inside its own try/except in run_once"


def _tape(path: Path, closes) -> None:
    lines = []
    for i, (when, close) in enumerate(closes):
        h = f"h{i}"
        lines.append(json.dumps({"kind": "version", "symbol": "TSLA", "interval": "1m", "source": "webull",
                                 "delay_minutes": 0.0, "bar_ts": when.isoformat(), "o": close, "h": close, "l": close,
                                 "c": close, "content_hash": h}))
        lines.append(json.dumps({"kind": "final", "symbol": "TSLA", "interval": "1m", "source": "webull",
                                 "delay_minutes": 0.0, "bar_ts": when.isoformat(), "content_hash": h}))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_the_application_wrote_a_big_move_after_the_close_and_none_before(tmp_path, caplog):
    session = session_for(DAY)
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    price = 400.0
    closes = []
    for i in range(390):
        price *= 1.06 ** (1 / 25) if 100 <= i < 125 else (1.0004 if i % 2 else 0.9996)
        closes.append((session.open + dt.timedelta(minutes=i), price))
    _tape(data / "bars" / f"webull-{DAY.isoformat()}.jsonl", closes)
    app = app_module.Application.__new__(app_module.Application)
    app.conn = conn
    app.config = {"data_dir": str(data)}
    app._run_big_moves_nightly(session.close - dt.timedelta(minutes=5))
    assert store.load_day(conn, DAY) == []
    with caplog.at_level(logging.INFO):
        app._run_big_moves_nightly(session.close + dt.timedelta(minutes=5))
    assert store.load_day(conn, DAY), "the application did not record the day's big move"
    assert "big moves:" in caplog.text
    app.conn = None
    app._run_big_moves_nightly(session.close + dt.timedelta(minutes=9))          # no ledger: nothing, and no raise
