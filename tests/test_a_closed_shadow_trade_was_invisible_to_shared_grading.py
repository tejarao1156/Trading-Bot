"""RESOLVED-SHADOW-BRIDGE (8 Nov 2026): each test is named after the mistake it catches.

The strategy space's own shadow book (``tbot.shadow_learning.strategy_space.shadow.ShadowBook``) grades every
fire through a DYNAMIC, cycle-by-cycle simulation of the real exit ladder and never wrote a row
into the shared ``shadow_prediction`` table every other proposer's own learning/grading
machinery reads (``tbot.learning.tier_promotion``, ``tbot.learning.parameter_tuner``) --
``tier_promotion``'s own docstring already named this as a known, deferred gap.

The obvious fix -- write the OPEN candidate the way ``record_shadow_candidate`` does, and let it
fall due -- would race ``tbot.learning.shadow.resolve_due``'s shared sweep (``WHERE resolved = 0
AND resolve_after <= now``): that sweep assumes a FIXED horizon (hold exactly ``hold_hours``,
grade off one snapshot) and could grade, with a contradictory fixed-horizon number, a trade the
dynamic book is still actively managing.

``tbot.storage.shadow.record_resolved_shadow_prediction`` avoids the race structurally rather
than by timing: it is called only once ``ShadowBook`` has already closed a trade, and bakes
``resolved = 1`` into the ``INSERT`` itself, so the row is never observable at ``resolved = 0``
for the sweep to find. ``tbot.app._strategy_space_shadow_prediction_fields`` maps a closed
``ShadowTrade`` onto that writer's own keyword arguments, and
``Application._record_strategy_space_shadow_predictions`` is the per-cycle call site.
"""

from __future__ import annotations

import ast
import datetime as dt
from dataclasses import replace
from pathlib import Path

import pytest

import tbot.app as app_module
from tbot.app import Application, _strategy_space_shadow_prediction_fields
from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.learning.shadow import resolve_due
from tbot.market_calendar import ET
from tbot.shadow_learning.strategy_space import shadow as ss_shadow
from tbot.shadow_learning.strategy_space.types import Fire
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

OCC = "TSLA261120C00450000"
EXPIRY = dt.date(2026, 11, 20)
T0 = dt.datetime(2026, 11, 3, 10, 0, tzinfo=ET)
BAR = dt.datetime(2026, 11, 3, 9, 55, tzinfo=ET)
MIN = dt.timedelta(minutes=1)
CFG = load_config(env={})


def _quote(bid: float, ask: float, *, at: dt.datetime, occ: str = OCC) -> OptionQuote:
    return OptionQuote(
        occ_symbol=occ, root="TSLA", expiry=EXPIRY, right="C", strike=450.0, bid=bid, ask=ask,
        bid_size=50, ask_size=50, last=(bid + ask) / 2, volume=1000, open_interest=3000, iv=0.45,
        delta=0.30, gamma=0.01, theta=-0.6, vega=0.3, quoted_at=at)


def _closed_trade(tmp_path: Path, *, ask: float = 1.00, exit_bid: float = 1.30,
                  at: dt.datetime = T0, book: ss_shadow.ShadowBook | None = None):
    """One REAL closed ``ShadowTrade``, through the actual ``ShadowBook`` and the real exit
    ladder (``ss_shadow.exit_decision``) -- never hand-built, so these tests exercise exactly
    the object ``tbot.app._strategy_space_shadow_prediction_fields`` receives in production.
    ``ask=1.00``, ``exit_bid=1.30`` one minute later clears the default ``quick_profit`` rung
    ($30 a contract over a $12 floor), the same recipe
    ``tests/test_strategy_space_shadow.py::test_a_closed_shadow_trade_was_reopened_by_its_own_
    signal`` uses to close a trade deterministically.
    """
    book = book if book is not None else ss_shadow.ShadowBook(tmp_path / "shadow.jsonl")
    fire = Fire(strategy_id="S-RSI30M5", side="call", bar_end=BAR)
    opened = book.open_for(fire, contract=OCC, ask=ask, at=at, blocked_by=None)
    assert opened is not None, "the fixture itself did not open a trade"
    close_at = at + MIN
    closed = book.step(at=close_at, decide=lambda trade, now: ss_shadow.exit_decision(
        trade, quote=replace(_quote(exit_bid, exit_bid + 0.02, at=now), occ_symbol=trade.contract),
        at=now, config=CFG, state=book.state_for(trade)))
    assert closed, "the fixture itself did not close a trade; these tests would assert nothing real"
    return closed[0], book


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


# ============================================================ the storage writer itself
def test_a_closed_strategy_space_trade_was_never_observable_unresolved(tmp_path, conn):
    """The row must be ``resolved = 1`` from the very first instant it exists -- never written at
    ``resolved = 0`` and updated afterwards, which is exactly the two-step shape that would let
    the shared sweep (``pending_predictions``/``resolve_due``) see it mid-flight."""
    trade, _ = _closed_trade(tmp_path)
    fields = _strategy_space_shadow_prediction_fields(trade)
    ok = shadow_db.record_resolved_shadow_prediction(conn, **fields)
    assert ok is True

    row = conn.execute(
        "SELECT resolved, resolution, signal FROM shadow_prediction WHERE occ_symbol = ?",
        (OCC,)).fetchone()
    assert row is not None
    assert row["resolved"] == 1 and row["resolution"] == "WIN" and row["signal"] == "strategy_space"
    # The shared "what is still waiting" reader must never have seen this key at resolved = 0.
    assert shadow_db.pending_predictions(conn, trade.exit_at + MIN) == []


# ============================================================ the shared sweep
def test_resolve_due_never_double_resolved_a_dynamically_closed_trade(tmp_path, conn):
    """``resolve_due`` is the shared, FIXED-HORIZON sweep every other proposer's own open
    candidate falls due into. It must never touch, and never contradict, a row this writer
    already resolved -- the exact race this bridge exists to avoid."""
    trade, _ = _closed_trade(tmp_path)
    fields = _strategy_space_shadow_prediction_fields(trade)
    assert shadow_db.record_resolved_shadow_prediction(conn, **fields) is True

    before = conn.execute(
        "SELECT resolved, resolution, exit_price, pnl_dollars FROM shadow_prediction "
        "WHERE occ_symbol = ?", (OCC,)).fetchone()

    # A second, perfectly normal fixed-horizon candidate (what the opening drive/MACD-RSI write)
    # whose hold has ALSO fallen due, so the sweep has real work to do in the same pass.
    other_cycle = T0 + dt.timedelta(hours=1)
    assert shadow_db.record_shadow_candidate(
        conn, cycle_at=other_cycle, market_date=dt.date(2026, 11, 3), rank=1,
        occ_symbol="TSLA261120C00460000", root="TSLA", right="C", strike=460.0, expiry=EXPIRY,
        dte=17, entry_price=1.00, bid=0.99, ask=1.01, mid=1.00, delta=0.25, gamma=0.01,
        theta=-0.5, vega=0.3, iv=0.4, spot=448.0, spot_source="cboe", signal="opening_drive",
        confidence=0.6, hold_hours=2.0, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=other_cycle + dt.timedelta(hours=2)) is True

    # 5 hours past the OTHER row's own resolve_after (2h): past `LATE_BOOK_GRACE_S` (4h), so
    # that row scores UNKNOWN rather than DEFERRED -- the sweep had unambiguous work to do.
    summary = resolve_due(conn, str(tmp_path / "no_option_book"),
                          now=other_cycle + dt.timedelta(hours=7))
    # The strategy-space row is untouched; only the fixed-horizon row (resolved UNKNOWN, since no
    # option book exists at this path) was the sweep's to grade.
    assert summary.resolved == 1 and summary.unknown == 1

    after = conn.execute(
        "SELECT resolved, resolution, exit_price, pnl_dollars FROM shadow_prediction "
        "WHERE occ_symbol = ?", (OCC,)).fetchone()
    assert tuple(after) == tuple(before)

    other = conn.execute(
        "SELECT resolution FROM shadow_prediction WHERE occ_symbol = ?",
        ("TSLA261120C00460000",)).fetchone()
    assert other["resolution"] == "UNKNOWN"


# ============================================================ idempotency
def test_a_retried_write_of_the_same_closed_trade_did_not_duplicate_the_row(tmp_path, conn):
    """A restart, or a second cycle that still sees the same key in ``closed_trades()`` (the
    book never forgets a close), must write the row exactly once -- ``ON CONFLICT DO NOTHING``,
    never ``DO UPDATE``: a resolved row is evidence, and evidence is not overwritten."""
    trade, _ = _closed_trade(tmp_path)
    fields = _strategy_space_shadow_prediction_fields(trade)
    assert shadow_db.record_resolved_shadow_prediction(conn, **fields) is True
    # A second attempt, with a deliberately DIFFERENT (wrong) result, must still be refused.
    tampered = dict(fields, pnl_dollars=-999.0, resolution="LOSS", exit_price=0.01)
    assert shadow_db.record_resolved_shadow_prediction(conn, **tampered) is False

    rows = conn.execute(
        "SELECT resolution, pnl_dollars, exit_price FROM shadow_prediction "
        "WHERE occ_symbol = ?", (OCC,)).fetchall()
    assert len(rows) == 1
    assert rows[0]["resolution"] == "WIN" and rows[0]["pnl_dollars"] == fields["pnl_dollars"]


# ============================================================ data honesty
def test_a_field_the_closed_trade_does_not_carry_was_not_invented(tmp_path, conn):
    """CLAUDE.md section 2: unknown is not zero. A ``ShadowTrade`` keeps no entry greeks, no
    entry bid/ask/mid, no spot, no confidence and no fixed hold horizon (its hold was dynamic);
    every one of those columns must come through ``None``, on the mapping AND on disk -- never a
    placeholder number that looks like a measurement."""
    trade, _ = _closed_trade(tmp_path)
    fields = _strategy_space_shadow_prediction_fields(trade)
    for key in ("bid", "ask", "mid", "delta", "gamma", "theta", "vega", "iv", "spot",
               "spot_source", "confidence", "hold_hours", "exit_source"):
        assert fields[key] is None, f"{key} was invented: {fields[key]!r}"

    assert shadow_db.record_resolved_shadow_prediction(conn, **fields) is True
    row = conn.execute(
        "SELECT bid, ask, mid, delta, gamma, theta, vega, iv, spot, spot_source, confidence, "
        "hold_hours, exit_source FROM shadow_prediction WHERE occ_symbol = ?", (OCC,)).fetchone()
    assert all(v is None for v in tuple(row)), dict(row)


def test_the_mapping_did_not_swap_entry_and_exit_price(tmp_path, conn):
    """``entry_price`` must be the ask the trade was BOUGHT at and ``exit_price`` the bid it was
    SOLD at -- never the other way around, and never the same value read twice. Written and
    read back from disk, not just checked on the in-memory mapping, since a column swap in the
    ``INSERT`` itself would not show up on the dict alone."""
    trade, _ = _closed_trade(tmp_path, ask=1.00, exit_bid=1.30)
    fields = _strategy_space_shadow_prediction_fields(trade)
    assert fields["entry_price"] == 1.00 == trade.entry_ask
    assert fields["exit_price"] == 1.30 == trade.exit_bid
    assert fields["entry_price"] != fields["exit_price"]

    assert shadow_db.record_resolved_shadow_prediction(conn, **fields) is True
    row = conn.execute(
        "SELECT entry_price, exit_price FROM shadow_prediction WHERE occ_symbol = ?",
        (OCC,)).fetchone()
    assert row["entry_price"] == 1.00
    assert row["exit_price"] == 1.30


def test_the_mapping_read_risk_allowed_from_the_rule_that_would_have_blocked_it(tmp_path, conn):
    """``tier_promotion._graded_rows`` excludes a fire the risk rules would have refused, win or
    lose (finding #10). A shadow trade's own ``would_be_blocked_by`` is the only honest source
    for that: a flagged trade must carry ``risk_allowed = 0`` and the rule's own name."""
    book = ss_shadow.ShadowBook(tmp_path / "shadow.jsonl")
    trade, _ = _closed_trade(tmp_path, book=book)
    blocked = Fire(strategy_id="S-OTHER", side="put", bar_end=BAR)
    put_occ = "TSLA261120P00450000"
    opened = book.open_for(blocked, contract=put_occ, ask=1.00, at=T0,
                           blocked_by="R16_DAILY_TRADE_CAP")
    assert opened is not None
    closed = book.step(at=T0 + MIN, decide=lambda t, now: ss_shadow.exit_decision(
        t, quote=replace(_quote(1.30, 1.32, at=now), occ_symbol=t.contract), at=now, config=CFG,
        state=book.state_for(t)))
    (blocked_trade,) = [t for t in closed if t.contract == put_occ]

    allowed_fields = _strategy_space_shadow_prediction_fields(trade)
    blocked_fields = _strategy_space_shadow_prediction_fields(blocked_trade)
    assert allowed_fields["risk_allowed"] is True and allowed_fields["refusing_rule"] is None
    assert blocked_fields["risk_allowed"] is False
    assert blocked_fields["refusing_rule"] == "R16_DAILY_TRADE_CAP"


# ============================================================ the call path (wiring)
def _method(name: str, cls: str = "Application"):
    tree = ast.parse(Path(app_module.__file__).read_text())
    holder = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == cls)
    return next(n for n in holder.body if isinstance(n, ast.FunctionDef) and n.name == name)


def _first_lines(fn):
    lines: dict[str, int] = {}
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if name:
                lines.setdefault(name, node.lineno)
    return lines


def _guarded(fn, call_name: str) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Try):
            inside = {c.func.attr for body in node.body for c in ast.walk(body)
                      if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}
            if call_name in inside and any(
                    isinstance(h.type, ast.Name) and h.type.id == "Exception"
                    for h in node.handlers):
                return True
    return False


def test_the_cycle_never_called_the_shadow_prediction_bridge():
    """Tests prove a component works; they do not prove anyone calls it (CLAUDE.md, working
    practice). ``run_once`` must call the bridge right after ``_record_strategy_space`` (whose
    ``after()`` is what actually closes a trade) and before ``_record_history``, in its own
    ``try``/``except Exception`` -- and the method itself must actually reach
    ``closed_trades()``, not merely exist."""
    run_once = _method("run_once")
    lines = _first_lines(run_once)
    for name in ("_record_strategy_space", "_record_strategy_space_shadow_predictions",
                "_record_history"):
        assert name in lines, f"run_once no longer calls {name}"
    assert lines["_record_strategy_space"] < lines["_record_strategy_space_shadow_predictions"] \
        < lines["_record_history"], lines
    assert _guarded(run_once, "_record_strategy_space_shadow_predictions")
    assert "closed_trades" in _first_lines(_method("_record_strategy_space_shadow_predictions"))


# ============================================================ the method, end to end
def _bare_application(conn, strategy_space) -> Application:
    """The smallest ``Application`` that can run ``_record_strategy_space_shadow_predictions``:
    the method only ever reads ``self.strategy_space`` and ``self.conn``, so every other
    mandatory field is a placeholder never touched by this call."""
    return Application(config={}, engine=object(), fetcher=object(), registry=object(),
                       conn=conn, strategy_space=strategy_space)


def test_the_method_did_nothing_with_no_runtime_or_no_connection(conn):
    assert Application(config={}, engine=object(), fetcher=object(), registry=object(),
                       conn=conn, strategy_space=None
                       )._record_strategy_space_shadow_predictions() is None
    from tbot.shadow_learning.strategy_space.live import StrategySpaceRuntime
    rt = StrategySpaceRuntime("does-not-matter")
    assert Application(config={}, engine=object(), fetcher=object(), registry=object(),
                       conn=None, strategy_space=rt
                       )._record_strategy_space_shadow_predictions() is None


def test_the_bridge_wrote_a_closed_trade_into_the_shared_table(tmp_path, conn):
    """End to end: a real closed trade sitting in a real ``StrategySpaceRuntime``'s shadow book
    reaches ``shadow_prediction`` through nothing but the Application method that ``run_once``
    calls every cycle."""
    from tbot.shadow_learning.strategy_space.live import StrategySpaceRuntime

    trade, book = _closed_trade(tmp_path)
    rt = StrategySpaceRuntime(tmp_path, shadow_book=book)
    app = _bare_application(conn, rt)

    app._record_strategy_space_shadow_predictions()
    row = conn.execute(
        "SELECT resolved, signal, resolution, occ_symbol FROM shadow_prediction").fetchone()
    assert row is not None
    assert row["occ_symbol"] == trade.contract and row["signal"] == "strategy_space"
    assert row["resolved"] == 1 and row["resolution"] == "WIN"

    # Calling it again (the next cycle, the book still remembers the same closed trade) must not
    # duplicate the row.
    app._record_strategy_space_shadow_predictions()
    count = conn.execute("SELECT count(*) AS n FROM shadow_prediction").fetchone()["n"]
    assert count == 1


def test_an_unparseable_contract_was_skipped_rather_than_raised(tmp_path, conn, monkeypatch):
    """``ShadowBook.open_for`` already refuses a contract that is not a valid, side-matching OCC
    symbol, so a closed trade should never carry one -- but the bridge must fail SAFE (skip and
    log) rather than take the whole cycle stage down if that guarantee is ever broken elsewhere.
    """
    trade, book = _closed_trade(tmp_path)
    broken = replace(trade, contract="NOT-AN-OCC-SYMBOL")
    monkeypatch.setattr(book, "closed_trades", lambda: [broken])
    rt = app_module.StrategySpaceRuntime(tmp_path, shadow_book=book)
    app = _bare_application(conn, rt)
    app._record_strategy_space_shadow_predictions()          # must not raise
    assert conn.execute("SELECT count(*) AS n FROM shadow_prediction").fetchone()["n"] == 0
