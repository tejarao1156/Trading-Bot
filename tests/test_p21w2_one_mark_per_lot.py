"""P-5 (W2-PAGE, UIS-3, 21 Nov 2026): one mark per lot.

`/api/positions` and `/api/account` price the book with `_marks_with_watch` (the fresher DATED mark per contract,
the cycle's or the held watch's). The Webull held table (`_positions_where`) and the mandate's equity
(`_webull_mandate`) read `state.view.marks`, the cycle's alone, so one lot carried two prices on one page.

The Drawdown panel is deliberately NOT repriced: the engine's drawdown and kill-switch gates read the cycle's
marks, and a panel drawn off the watch beside a gate that reads the cycle would show a number the gate does not
use. It draws the marks' source and age instead.
"""
from __future__ import annotations

import pytest

from tbot.risk.drawdown import float_state
from tests.page_harness import js, run_page
from tests.test_held_watch_dashboard import OCC, _client, _now, _publish_cycle, _state, _watch


def _stale_cycle_fresh_watch():
    """The cycle priced the lot at 1.00 fifty seconds ago; the watch read it two seconds ago at 1.30."""
    state = _state()
    _publish_cycle(state, age_s=50.0, marks={OCC: 1.00})
    _watch(state, age_s=2.0, marks={OCC: 1.30})
    return state, _client(state)


# ====================================================== the mistake: two prices for one lot
def test_the_webull_held_table_priced_a_lot_off_the_cycle_while_positions_used_the_watch():
    _, c = _stale_cycle_fresh_watch()
    position = c.get("/api/positions").json()[0]
    assert position["mark"] == pytest.approx(1.30), "the premise: Positions prices the lot off the watch"
    webull = c.get("/api/webull").json()
    row = webull["positions"][0]
    assert row["mark"] == pytest.approx(position["mark"]), f"the Webull table priced the lot at {row['mark']}"
    assert row["unrealised"] == pytest.approx(position["unrealised"])
    assert row["mark_source"] == "watch" and 1.0 <= row["mark_age_s"] <= 8.0, row
    assert row["mark_stale"] is False and row["marked_at"]


def test_the_mandate_equity_priced_the_book_off_the_cycle_while_the_account_used_the_watch():
    _, c = _stale_cycle_fresh_watch()
    acct = c.get("/api/account").json()
    mandate = c.get("/api/webull").json()["mandate"]
    assert mandate["equity"] == pytest.approx(acct["equity"]), (mandate["equity"], acct["equity"])
    assert mandate["float_equity"] == pytest.approx(acct["float_equity"])


def test_a_stranded_lot_was_priced_off_the_cycle():
    """The stranded list (a venue halt) is built from the same rows; it takes the same mark."""
    _, c = _stale_cycle_fresh_watch()
    rows = c.get("/api/webull").json()["positions"]
    assert all(r["mark"] == pytest.approx(1.30) for r in rows)


def test_a_cycle_priced_webull_row_was_dated_as_fresh():
    """With no watch the row is the cycle's and says how old its mark is: a book 600 s old is 650 s old."""
    state = _state()
    _publish_cycle(state, age_s=50.0, marks={OCC: 1.00}, book_age_s=600.0)
    row = _client(state).get("/api/webull").json()["positions"][0]
    assert row["mark"] == pytest.approx(1.00)
    assert row["mark_source"] == "cycle" and row["mark_age_s"] >= 600.0, row
    assert row["mark_stale"] is True


# ====================================================== the Drawdown panel keeps the gate's marks
def test_the_drawdown_panel_changed_the_mark_the_gate_reads():
    state, c = _stale_cycle_fresh_watch()
    served = c.get("/api/drawdown").json()
    gate = float_state(state.portfolio, state.config, state.view.marks)
    assert served["float_equity"] == pytest.approx(round(gate.float_equity, 2)), \
        "the panel's marked float equity is no longer what the gate reads"
    acct = c.get("/api/account").json()
    assert acct["float_equity"] != pytest.approx(served["float_equity"]), \
        "the premise: the watch-priced account differs from the cycle-priced gate"


def test_the_drawdown_panel_drew_no_source_or_age_for_its_marks():
    _, c = _stale_cycle_fresh_watch()
    marks = c.get("/api/drawdown").json()["marks"]
    assert marks["basis"] == "cycle" and marks["held"] == 1
    assert 45.0 <= marks["oldest_age_s"] <= 60.0, marks
    assert marks["watch_newer"] == [OCC], "the watch holds a newer mark that the gate does not use"
    assert marks["unknown_age"] == []


def test_a_mark_of_unknown_age_was_drawn_as_fresh_on_the_drawdown_panel():
    from tbot.engine import CycleResult
    from tbot.ops.health import Level
    state = _state()
    state.marks_detail, state.marks_detail_at = {}, None       # no record of what book the mark came from
    state.publish_cycle(CycleResult(at=_now(), level=Level.L4_FULL, market_open=True, news_items=0, clusters=0,
                                    candidates=0), marks={OCC: 1.00}, snapshot=None, clusters=[])
    marks = _client(state).get("/api/drawdown").json()["marks"]
    assert marks["oldest_age_s"] is None and marks["unknown_age"] == [OCC], marks


def _draw(tmp_path, d):
    return run_page(f"renderDrawdown({js(d)}); __out=__els['ddkv'].innerHTML;", tmp_path=tmp_path)


def _real_drawdown_payload():
    _, c = _stale_cycle_fresh_watch()
    return c.get("/api/drawdown").json()


def test_the_page_drew_the_drawdown_marks_as_if_they_were_the_watchs(tmp_path):
    d = _real_drawdown_payload()
    html = _draw(tmp_path, d)
    assert "Marked from" in html and "cycle" in html
    import re
    assert re.search(r"\b(4[5-9]|5[0-9]) s old", html), html
    assert "not used" in html, "the page must say the watch's newer prices are not what the halt reads"


def test_the_page_drew_an_unknown_mark_age_as_a_number(tmp_path):
    d = _real_drawdown_payload()
    d["marks"] = {**d["marks"], "oldest_age_s": None, "unknown_age": [OCC], "watch_newer": []}
    html = _draw(tmp_path, d)
    assert "age unknown" in html


def test_an_older_server_answer_without_marks_changed_the_drawdown_panel(tmp_path):
    d = _real_drawdown_payload()
    del d["marks"]
    html = _draw(tmp_path, d)
    assert "Marked from" not in html, "no marks note was served, so none is drawn"


def _draw_webull(tmp_path, w):
    return run_page(f"renderWebull({js(w)}); __out=__els['webullpos'].innerHTML;", tmp_path=tmp_path)


def test_the_webull_table_drew_no_mark_age(tmp_path):
    _, c = _stale_cycle_fresh_watch()
    html = _draw_webull(tmp_path, c.get("/api/webull").json())
    assert "live" in html and " s" in html, "the Webull table must say the mark is the watch's and how old it is"
