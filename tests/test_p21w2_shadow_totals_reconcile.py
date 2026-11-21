"""P-8 (W2-PAGE, UI-N24, 21 Nov 2026): the Shadow tab's two totals disagreed (478 against 473) with nothing saying why.

The strategy table counts every graded row of each strategy it lists (`strategy_window_counts`), rows that resolved
inside an outage window included (CLAUDE.md section 5 excludes them from a result, and the table does not). The block
below it ("All time, modelled picks") is `graded_by_signal`'s own statistic: it removes the rows that resolved inside
an outage window and, until now, counted the removed strategy_space (12 Nov 2026), which the table never lists. 478 - 12
outage rows + 7 strategy_space rows = 473, exactly.

Counts do not change in the table. `/api/shadow_pnl` stops counting a removed strategy in its totals (it names what it
left out: `removed_strategies`), and serves how many outage rows it removed (`outage_rows_removed`). The page says in
words what each total counts, prints the removed count beside the block, and the two reconcile.
"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import record_shadow_candidate, resolve_prediction
from tbot.storage.trades import record_rejection
from tbot.web.api import _REMOVED_SIGNALS, DashboardState, create_app
from tests.page_harness import js, run_page

BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)
BLOCKED = "EXIT NOT SENT: TSLA260925C00402500 has had its exit held back"        # the marker the detector reads
REMOVED = next(iter(_REMOVED_SIGNALS))                                          # "strategy_space"


def _predict(conn, *, at, occ, signal, resolution="WIN", pnl=40.0):
    due = at + dt.timedelta(hours=2)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1, occ_symbol=occ, root="TSLA", right="C",
        strike=400.0, expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10, ask=1.30, mid=1.20,
        delta=0.3, gamma=0.01, theta=-0.5, vega=0.1, iv=0.5, spot=400.0, spot_source="t", signal=signal,
        confidence=0.55, hold_hours=2.0, risk_allowed=True, refusing_rule=None, quantity=1, resolve_after=due)
    row = conn.execute("SELECT id FROM shadow_prediction WHERE cycle_at = ? AND occ_symbol = ?",
                       (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0, exit_source="book", pnl_dollars=pnl,
                       pnl_pct=0.25, resolution=resolution, table="shadow_prediction")


def _serve(tmp_path, extra_outage_signals=()):
    """opening_drive: 3 rows clean, 2 resolving inside one outage window; strategy_space: 2 clean rows. Each signal in
    `extra_outage_signals` adds one more row resolving inside the same window (a what-if row, a long_term row)."""
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    outage_from = BASE + dt.timedelta(days=1, hours=4)
    for i in range(30):
        record_rejection(conn, as_of=outage_from + dt.timedelta(seconds=60 * i), rule_code="NO_CANDIDATE",
                         detail=f"{BLOCKED} #{i}")
    for k in range(3):
        _predict(conn, at=BASE + dt.timedelta(minutes=10 * k), occ=f"TSLA261120C004{k:02d}000", signal="opening_drive",
                 resolution="WIN" if k == 0 else "LOSS")
    for k in range(2):                       # entered 2 h before the window; resolve a few minutes into it
        at = outage_from - dt.timedelta(hours=2) + dt.timedelta(minutes=5 * k + 2)
        due = at + dt.timedelta(hours=2)
        assert outage_from <= due <= outage_from + dt.timedelta(minutes=29), "the premise: inside the window"
        _predict(conn, at=at, occ=f"TSLA261120C005{k:02d}000", signal="opening_drive", resolution="LOSS", pnl=-30.0)
    for k, signal in enumerate(extra_outage_signals):
        at = outage_from - dt.timedelta(hours=2) + dt.timedelta(minutes=5 * k + 12)
        assert outage_from <= at + dt.timedelta(hours=2) <= outage_from + dt.timedelta(minutes=29)
        occ = f"TSLA261120C007{k:02d}000"
        # `record_shadow_candidate` routes a long_term candidate to its own table (SEGREGATION Group E); a row the
        # shadow table still holds from before that is written as another signal and renamed, as the old rows were.
        _predict(conn, at=at, occ=occ, signal="opening_drive" if signal == "long_term" else signal,
                 resolution="LOSS", pnl=-20.0)
        if signal == "long_term":
            conn.execute("UPDATE shadow_prediction SET signal = 'long_term' WHERE occ_symbol = ?", (occ,))
    for k in range(2):
        _predict(conn, at=BASE + dt.timedelta(hours=1, minutes=10 * k), occ=f"TSLA261120C006{k:02d}000",
                 signal=REMOVED)
    conn.commit()
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, conn=conn)
    client = TestClient(create_app(state))
    from freezegun import freeze_time
    with freeze_time((BASE + dt.timedelta(days=3)).astimezone(dt.UTC)):
        pnl = client.get("/api/shadow_pnl").json()
        boxes = client.get("/api/strategy_boxes").json()
    return pnl, boxes, conn


@pytest.fixture()
def served(tmp_path):
    pnl, boxes, conn = _serve(tmp_path)
    yield pnl, boxes
    conn.close()


def _table_total(boxes) -> int:
    return sum(boxes["shadow"][n]["summary"]["all_time"]["trades"] for n in ("opening_drive", "macd_rsi", "signal_desk"))


def _block_total(pnl) -> int:
    return sum(r["n"] for r in pnl["all_time"]["by_signal"])


# ============================================================ the mistake: two totals, no words
def test_the_all_time_block_counted_a_removed_strategy(served):
    pnl, _ = served
    assert REMOVED not in [r["signal"] for r in pnl["all_time"]["by_signal"]], \
        "the removed strategy_space is still counted in the all-time block"
    hidden = pnl["all_time"]["removed_strategies"]
    assert [(h["signal"], h["n"]) for h in hidden] == [(REMOVED, 2)], hidden
    assert hidden[0]["removed"] == _REMOVED_SIGNALS[REMOVED]


def test_the_two_shadow_totals_reconcile_to_the_removed_and_the_excluded_rows(served):
    pnl, boxes = served
    table, block = _table_total(boxes), _block_total(pnl)
    removed_outage = pnl["all_time"]["outage_rows_removed"]
    hidden = sum(h["n"] for h in pnl["all_time"]["removed_strategies"])
    assert removed_outage == 2, "the premise: two rows resolved inside the outage window"
    assert table == block + removed_outage, (table, block, removed_outage)
    # and the old gap (473 against 478) is exactly the two things named: the block used to count the removed
    # strategy's rows and not the outage rows
    assert block + hidden == table - removed_outage + hidden


def test_the_served_window_carries_the_removed_count_for_every_window(served):
    pnl, _ = served
    for window in ("today", "week", "all_time"):
        assert "outage_rows_removed" in pnl[window] and "removed_strategies" in pnl[window], window


def _draw(tmp_path, pnl, atr=None):
    return run_page(f"__out=shadowPnlBlockHtml({js(pnl)}, {js(atr)});", tmp_path=tmp_path)


def test_the_shadow_table_and_the_all_time_block_counted_different_rows(tmp_path, served):
    pnl, boxes = served
    block = _draw(tmp_path, pnl)
    assert "outage" in block and "2 rows" in block.replace("row(s)", "rows"), block
    assert "removed" in block
    table = run_page(f"""__out=strategySummaryTableHtml(["opening_drive","macd_rsi","signal_desk"], {js(boxes)});""",
                     tmp_path=tmp_path)
    assert "outage" in table and "every graded row" in table, table


def test_the_page_named_the_removed_strategy_it_no_longer_counts(tmp_path, served):
    pnl, _ = served
    block = _draw(tmp_path, pnl)
    assert REMOVED in block and "not counted" in block, block


def _every_window(pnl, change):
    return {**pnl, **{w: change(pnl[w]) for w in ("today", "week", "all_time")}}


def test_a_block_without_removed_rows_drew_a_removed_note(tmp_path, served):
    pnl, _ = served
    clean = _every_window(pnl, lambda w: {**w, "removed_strategies": [], "outage_rows_removed": 0})
    block = _draw(tmp_path, clean)
    assert REMOVED not in block
    assert "outage window removed" not in block and "0 rows" not in block, \
        "no outage rows were removed, so none is claimed"


def test_an_older_server_answer_without_the_removed_keys_claimed_none_removed(tmp_path, served):
    pnl, _ = served
    old = _every_window(pnl, lambda w: {k: v for k, v in w.items()
                                        if k not in ("outage_rows_removed", "removed_strategies")})
    block = _draw(tmp_path, old)
    assert "outage window removed" not in block and REMOVED not in block, block


def test_a_removed_strategy_text_was_drawn_as_markup(tmp_path, served):
    pnl, _ = served
    hostile = _every_window(pnl, lambda w: {**w, "removed_strategies": [
        {"signal": "<img src=x onerror=alert(1)>", "removed": "<b>x</b>", "n": 1, "wins": 0}]})
    block = _draw(tmp_path, hostile)
    assert "<img" not in block and "<b>x</b>" not in block


def test_the_outage_count_was_the_whole_ledgers_and_not_the_signals_shown(tmp_path):
    """W7 (REVIEW.md): `outage_rows_removed` counted `record.excluded_degraded`, the ledger-wide total, in a mutant that
    survived because the fixture held outage rows of the shown signals only. A what-if row and a `long_term` row that
    resolve inside the same window are removed from the ledger-wide count and belong to no shown signal: the page says how
    many rows of the signals it shows were removed, which is the number that reconciles with the strategy table."""
    from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL

    pnl, boxes, conn = _serve(tmp_path, extra_outage_signals=(CONFIDENCE_REFUSAL_SIGNAL, "long_term"))
    try:
        window = pnl["all_time"]
        assert window["excluded_degraded"] == 4, \
            f"the premise: four rows resolved inside the window, ledger-wide ({window['excluded_degraded']})"
        assert window["outage_rows_removed"] == 2, \
            "the count of removed rows included rows of a what-if or long_term signal the block never shows"
        assert _table_total(boxes) == _block_total(pnl) + window["outage_rows_removed"]
    finally:
        conn.close()
