"""The cycle log had no column for how long a cycle took.

`/api/cycles` has always served `elapsed_s`, `news_items` and `top_confidence`
per row, and the row renderer drew only `at`, `level`, `clusters`,
`candidates`, `orders` and the error/note/rejection detail -- so how long a
cycle ran was not visible anywhere on the page. This is the exact failure that
happened live: the Crawl-delay incident ran 8 of 22 cycles at 601s against a
60s budget, and the dashboard had no way to show it (heartbeat idle time shows
whether the loop is alive, not how slow one cycle was)
(docs/audit/UI-LINE-BY-LINE.md, finding 2).
"""
from test_dashboard_render import _node_eval, fetched_paths, script_source


def test_a_slow_cycle_is_coloured_as_an_overrun_against_the_served_budget():
    fast = _node_eval(
        ["cycleTimingCell"],
        '(function(){return cycleTimingCell({elapsed_s:1.46,news_items:516,'
        'top_confidence:0.0},60);})()')
    assert "var(--warn)" not in fast, "an ordinary cycle is painted as an overrun"
    assert "1.5s" in fast, "elapsed_s never reaches the cell"
    assert "516" in fast, "news_items never reaches the cell"

    slow = _node_eval(
        ["cycleTimingCell"],
        '(function(){return cycleTimingCell({elapsed_s:601.0,news_items:12,'
        'top_confidence:0.4},60);})()')
    assert "var(--warn)" in slow, \
        "a 601s cycle against a 60s budget is not visibly an overrun -- the " \
        "exact shape of the Crawl-delay incident"
    assert "601.0s" in slow


def test_a_cycle_with_no_elapsed_reading_shows_unknown_not_zero():
    cell = _node_eval(
        ["cycleTimingCell"],
        '(function(){return cycleTimingCell({elapsed_s:null,news_items:null,'
        'top_confidence:null},60);})()')
    assert "0.0s" not in cell, "an absent elapsed reading rendered as a measured zero"
    assert "—" in cell


def test_the_cycle_row_actually_calls_the_timing_reader():
    src = script_source()
    # Not a bare substring check: `function cycleTimingCell(c, ...)` itself
    # contains "cycleTimingCell(", so that alone would pass even with the
    # function defined and never called from the row loop.
    calls = src.count("cycleTimingCell(")
    assert calls >= 2, (
        "the pure reader is defined but no row in the cycle log ever calls "
        f"it (found {calls} occurrence(s), expected the declaration plus at "
        "least one call site)")
    assert "cycleTimingCell(c," in src.split("function cycleTimingCell", 1)[1], \
        "no call site passes this cycle's own row to the timing reader"
    assert any(p.startswith("/api/data/cycles") for p in fetched_paths())
