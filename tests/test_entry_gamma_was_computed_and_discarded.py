"""RAW-GREEKS-DAILY-REVIEW (9 Nov 2026): the entry-time delta/gamma/theta/vega
reading, computed inside ``tbot.learning.postmortem.explain`` for the move/decay/
volatility legs, was discarded on its way out -- only ``iv_in``/``iv_out`` ever
left the function. Confirmed live: ``shadow_prediction`` already has a real
``gamma`` on 1795 of 1802 rows, but nothing downstream of a closed trade's own
post-mortem could ever see it. Each test here is named after the mistake and
fails when it is reinstated.
"""
from __future__ import annotations

import datetime as dt

from tbot.learning.postmortem import Fill, explain
from tbot.storage import postmortem as store
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.postmortem_support import baseline, golden, later_row, run, when, write_book
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import order


def test_the_entry_greeks_survive_explain_not_just_iv():
    case = baseline()
    out = run(case)
    assert out.status == "complete", out.why
    # The golden baseline's own entry row carries real delta/theta/vega -- explain
    # must hand them back, not just iv_in/iv_out as before this fix.
    assert out.delta_in == case["entry_row"]["delta"]
    assert out.theta_in == case["entry_row"]["theta"]
    assert out.vega_in == case["entry_row"]["vega"]


def test_gamma_in_is_the_entry_rows_own_gamma_reading():
    case = baseline()
    case["entry_row"] = dict(case["entry_row"], gamma=0.0231)
    out = run(case)
    assert out.status == "complete", out.why
    assert out.gamma_in == 0.0231


def test_gamma_in_is_none_not_a_fabricated_zero_when_the_entry_row_has_no_gamma():
    """Unknown is not zero (CLAUDE.md section 2): a book row recorded before this
    field existed, or from a source that never priced gamma, must read as a real
    unknown, never as a silent 0.0 that a reader cannot tell apart from a real
    zero gamma."""
    case = baseline()
    assert case["entry_row"].get("gamma") is None    # the golden fixture predates this field
    out = run(case)
    assert out.status == "complete", out.why
    assert out.gamma_in is None


def test_gamma_in_is_entry_only_the_exit_rows_gamma_never_leaks_into_it():
    """The one caller of this field (the daily review's open discussion) only ever
    asks "what made this fire" -- the reading AT ENTRY. A regression that read the
    exit row's gamma instead would silently answer a different question."""
    case = baseline()
    case["entry_row"] = dict(case["entry_row"], gamma=0.01)
    case["exit_row"] = dict(case["exit_row"], gamma=0.99)
    out = run(case)
    assert out.status == "complete", out.why
    assert out.gamma_in == 0.01


def test_an_unavailable_trade_carries_no_entry_greek_either():
    """A trade `explain` could not split at all (no usable book row) must not
    report a confident entry Greek either -- `unavailable()`'s own early return
    never populates the new fields, exactly like every other leg."""
    out = explain(
        quantity=1,
        entry=Fill(1.0, 0.0, dt.datetime(2026, 9, 29, 14, 0, tzinfo=dt.UTC)),
        exit=Fill(1.5, 0.0, dt.datetime(2026, 9, 29, 14, 5, tzinfo=dt.UTC)),
        e=None, x=None)
    assert out.status == "unavailable"
    assert out.gamma_in is None
    assert out.delta_in is None
    assert out.theta_in is None
    assert out.vega_in is None


# ---------------------------------------------------------------- end to end
TRADE = golden()[0]
OCC = TRADE["occ_symbol"]
AFTER = dt.datetime(2026, 9, 29, 14, 0, tzinfo=dt.UTC)      # the next morning: the book is complete


def test_the_real_writer_puts_gamma_in_on_the_stored_row(tmp_path):
    """End to end: ``tbot.storage.postmortem.settle_postmortems`` -- the real
    writer, not ``explain`` called directly -- must read gamma off the recorded
    option book and store it as ``trade_postmortem.gamma_in``. Before this fix
    ``BOOK_COLUMNS`` never asked the Parquet loader for a ``gamma`` column at
    all, so this would have stayed NULL even though the book held a real value."""
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    record_order(conn, order("e1", qty=1, price=TRADE["entry_fill"]["price"], limit=1.0,
                             venue="webull", at=when(TRADE["entry_fill"]["at"]), occ=OCC,
                             fees=TRADE["entry_fill"]["fees"], meta=TRADE["entry_meta"]))
    record_order(conn, order("x1", qty=-1, price=TRADE["exit_fill"]["price"], limit=0.5,
                             venue="webull", at=when(TRADE["exit_fill"]["at"]), occ=OCC,
                             fees=TRADE["exit_fill"]["fees"], meta=TRADE["exit_meta"]))
    entry_row = dict(TRADE["entry_row"], gamma=0.0199)
    exit_row = dict(TRADE["exit_row"])
    write_book(tmp_path, [entry_row, exit_row, later_row(exit_row)])

    out = store.settle_postmortems(conn, parquet_dir=tmp_path, now=AFTER)
    assert out.inserted == 1, out.describe()

    row = conn.execute(
        "SELECT gamma_in, delta_in, theta_in, vega_in FROM trade_postmortem "
        "WHERE trip_key = ?", ("webull-e1>webull-x1#0",)).fetchone()
    assert row is not None
    gamma_in, delta_in, theta_in, vega_in = row
    assert gamma_in == 0.0199
    assert delta_in is not None        # the trade's own existing entry delta, also threaded
    assert theta_in is not None
    assert vega_in is not None
    conn.close()
