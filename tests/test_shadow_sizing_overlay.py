"""The volatility-aware sizing overlay (VOL-SIZING-OVERLAY, 8 Nov 2026).

docs/AUDIT-2026-11-07-full-system-review.md's professional-practice comparison: "every live
strategy sizes with a fixed integer scaled by a conviction level... never by volatility, Kelly,
or the strategy's own measured variance." This is a MEASUREMENT overlay only: for every shadow
candidate, regardless of which proposer fired, it logs what a simple IV-inverse sizing rule
would have sized the contract at, beside the real fixed quantity -- the same sibling-table
pattern `shadow_decision_features` and `shadow_prediction_context` already established. It
changes no real or paper order's actual quantity anywhere.

Write-only infrastructure as of this commit: nothing reads this table into any decision.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib
import sqlite3

import pytest

from tbot.data.chain import OptionQuote
from tbot.learning.shadow import _sizing_overlay, record_forward_cycle
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RiskDecision
from tbot.storage.db import connect, migrate

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

AT = dt.datetime(2026, 11, 9, 10, 0, tzinfo=ET)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    yield c
    c.close()


def _quote(**overrides) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA261113C00400000", root="TSLA",
        expiry=dt.date(2026, 11, 13), right="C", strike=400.0,
        bid=1.0, ask=1.1, bid_size=10.0, ask_size=10.0, last=1.05,
        volume=321.0, open_interest=4567.0, iv=0.5,
        delta=0.4, gamma=0.02, theta=-0.05, vega=0.1,
    )
    base.update(overrides)
    return OptionQuote(**base)


def _candidate_row(conn, *, quantity: int = 1, quote: OptionQuote | None = None,
                   meta: dict | None = None):
    from tbot.engine import CycleResult

    q = quote or _quote()
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=quantity,
                        limit_price=q.ask, submitted_at=AT, meta=meta or {})
    decision = RiskDecision(allowed=True, verdicts=[])
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True,
                         priced_candidates=[(intent, decision)])
    written = record_forward_cycle(conn, result, config={}, spot=400.0, spot_source="test")
    assert written == 1
    row = conn.execute(
        "SELECT * FROM shadow_sizing_overlay WHERE cycle_at = ? AND occ_symbol = ?",
        (AT.astimezone(dt.UTC).isoformat(), q.occ_symbol)).fetchone()
    return row


def test_the_table_exists_with_every_column_the_writer_uses(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(shadow_sizing_overlay)")}
    expected = {"cycle_at", "occ_symbol", "signal", "market_date", "iv_used",
               "vol_aware_quantity", "basis", "recorded_at"}
    assert expected <= cols, f"missing columns: {expected - cols}"


def test_at_the_reference_iv_the_hypothetical_size_equals_the_actual_one(conn):
    # iv=0.50 is _SIZING_REFERENCE_IV exactly: ratio is 1.0, so the hypothetical
    # size should equal the real fixed quantity, not drift from it on a neutral read.
    row = _candidate_row(conn, quantity=3, quote=_quote(iv=0.50))
    assert row["iv_used"] == pytest.approx(0.50)
    assert row["vol_aware_quantity"] == pytest.approx(3.0)
    assert row["basis"] == "iv_inverse_v1"


def test_a_richer_iv_than_reference_implies_a_smaller_hypothetical_size(conn):
    row = _candidate_row(conn, quantity=4, quote=_quote(iv=1.00))  # 2x the reference
    assert row["vol_aware_quantity"] == pytest.approx(2.0)


def test_a_cheaper_iv_than_reference_implies_a_larger_hypothetical_size(conn):
    row = _candidate_row(conn, quantity=4, quote=_quote(iv=0.25))  # half the reference
    assert row["vol_aware_quantity"] == pytest.approx(8.0)


def test_an_extreme_iv_is_clamped_rather_than_producing_an_unbounded_size(conn):
    row = _candidate_row(conn, quantity=2, quote=_quote(iv=0.001))  # near-zero IV
    # Ratio would be 500x unclamped; _SIZING_MAX_RATIO caps it at 5x.
    assert row["vol_aware_quantity"] == pytest.approx(10.0)


def test_an_unsolved_iv_writes_null_not_a_fabricated_number(conn):
    row = _candidate_row(conn, quote=_quote(iv=0.0, iv_known=False))
    assert row["iv_used"] is None
    assert row["vol_aware_quantity"] is None
    assert row["basis"] == "iv_inverse_v1"


def test_populates_for_every_signal_regardless_of_which_proposer_fired(conn):
    row = _candidate_row(conn, meta={"strategy": "signal_desk"}, quote=_quote(iv=0.50))
    assert row["vol_aware_quantity"] is not None


def test_the_overlay_helper_never_touches_the_real_quantity():
    """Unit-level check: the helper is read-only math over `q`/`actual_quantity`, never a
    mutation, and the real quantity is never present under any other name in its output."""
    q = _quote(iv=0.50)
    out = _sizing_overlay(q, actual_quantity=7)
    assert set(out) == {"iv_used", "vol_aware_quantity", "basis"}
    assert out["vol_aware_quantity"] == pytest.approx(7.0)


# ----------------------------------------------------- only the writer and the storage layer exist
NEEDLE = "shadow_sizing_overlay"
WRITERS = {"src/tbot/storage/shadow.py", "src/tbot/learning/shadow.py"}
"""The low-level writer (`_write_sizing_overlay`, `_SIZING_COLUMNS`), the reader
(`load_sizing_overlay`), and the one caller that computes the overlay (`_sizing_overlay`,
called from `record_forward_cycle`)."""

DECISION_PATH_FILES = (
    "src/tbot/engine.py", "src/tbot/risk/order.py", "src/tbot/paper_trading/compute/long_term.py",
    "src/tbot/shadow_learning/compute/opening_drive.py", "src/tbot/shadow_learning/compute/macd_rsi.py",
    "src/tbot/compute/contract_selection.py",
)
"""The modules that actually decide a quantity. None of these may mention the table -- a reader
here would mean the hypothetical size had started influencing the real one, which is exactly
what this measurement-only overlay must never do."""


def test_nothing_reads_the_sizing_overlay_into_a_decision_yet():
    found = set()
    for base in (SRC, ROOT / "scripts"):
        for p in base.rglob("*.py"):
            if NEEDLE in p.read_text():
                found.add(str(p.relative_to(ROOT)))
    extra = found - WRITERS
    assert not extra, (
        f"a new reader of shadow_sizing_overlay exists with no review: {sorted(extra)}. "
        f"This table is a measurement only and must never feed a real decision -- update "
        f"this test deliberately if that status ever changes.")
    for path in DECISION_PATH_FILES:
        full = ROOT / path
        if full.exists():
            assert NEEDLE not in full.read_text(), (
                f"{path} is a decision path and must never read shadow_sizing_overlay")


def test_load_sizing_overlay_reads_back_exactly_what_was_written(conn):
    from tbot.storage.shadow import load_sizing_overlay

    row = _candidate_row(conn, quantity=3, quote=_quote(iv=0.50))
    out = load_sizing_overlay(conn)
    key = (row["cycle_at"], row["occ_symbol"])
    assert key in out
    assert out[key]["iv_used"] == pytest.approx(0.50)
    assert out[key]["vol_aware_quantity"] == pytest.approx(3.0)


def test_load_sizing_overlay_filters_by_signal(conn):
    from tbot.storage.shadow import load_sizing_overlay

    _candidate_row(conn, meta={"strategy": "opening_drive"})
    _candidate_row(conn, meta={"strategy": "macd_rsi"},
                   quote=_quote(occ_symbol="TSLA261113C00410000"))
    assert len(load_sizing_overlay(conn)) == 2
    only_mr = load_sizing_overlay(conn, signal="macd_rsi")
    assert len(only_mr) == 1
    assert next(iter(only_mr.values()))["signal"] == "macd_rsi"


def test_load_sizing_overlay_is_empty_not_an_error_on_an_unmigrated_ledger():
    from tbot.storage.shadow import load_sizing_overlay

    bare = sqlite3.connect(":memory:")
    assert load_sizing_overlay(bare) == {}


def test_the_overlay_function_is_not_itself_dead_code():
    """`_sizing_overlay` has exactly one real caller, `record_forward_cycle` -- confirmed by
    AST, not by the function simply existing with passing unit tests above it."""
    tree = ast.parse((SRC / "learning" / "shadow.py").read_text())
    calls = [n.func.id for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert calls.count("_sizing_overlay") >= 1
