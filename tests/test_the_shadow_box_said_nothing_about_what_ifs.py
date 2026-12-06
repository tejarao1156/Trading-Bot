"""N7 (20 Nov 2026): the shadow boxes read "no trades" while 90 what-if rows sat open.

**What the operator saw (19 Nov 10:13 ET: "I don't see any trades").** Every shadow box showed
its own last trade (``signal_desk`` 18 Sep, ``opening_drive`` 29 Oct), an own-trade ``Open (0)``,
a ``Day: 0W / 1L`` that was really the trailing 24 hours, and a glance block whose
``Open (not yet graded) 0`` counted only a strategy's own picks. Every row that day was a
**what-if** (a pick refused by a gate, or a desk view under the shared bar): graded one hour
later, counted in ``/api/all_trades`` and in no strategy's own record
(CLAUDE.md DESK-SHADOW-BAR). Nothing was out of sync; the page did not say which record each
number came from. Two things about the route stay as they are and are pinned elsewhere:
``/api/shadow_pnl`` ``open_by_signal`` counts own picks only
(``tests/test_all_trades_page_and_route.py``), and a box drawn with three arguments (no
``all_trades`` read) must not say ``warn`` or ``did not answer``
(``tests/test_a_captured_why_was_stored_and_never_shown.py``).

Each test runs the page's own function out of the served script, in node.
"""
from __future__ import annotations

import pytest

from tests.page_harness import js, run_page
from tests.ui7_routes import all_trades_payload


def _counts(rows=57, graded=5, open_=52, contracts=13, n=1, net=-86.0):
    return {"rows": rows, "graded": graded, "unknown": 0, "open": open_, "contracts": contracts,
            "independent_n": n, "independent_wins": 0, "independent_losses": n,
            "independent_net": net, "verdict": "insufficient", "win_rate": None, "floor": 30,
            "excluded_degraded": 0, "rows_collapsed": rows - contracts}


def atr_with(strategy="opening_drive", counts=None, *, ok=True, note=None, stale=False,
             blocked=None, others=None):
    """``/api/all_trades`` with today's row holding ``strategy``'s what-if block as given."""
    atr = all_trades_payload()
    today = atr["days"][0]
    strategies = {s["name"]: s for s in today["strategies"]}
    for name in ("opening_drive", "macd_rsi", "signal_desk"):
        strategies.setdefault(name, {"name": name, "kinds": {}})
    block = {"ok": ok, "note": note, "counts": counts if ok else None, "rows": [],
             "rows_omitted": 0}
    strategies[strategy]["kinds"]["what_if"] = block
    for name, (c, good) in (others or {}).items():
        strategies[name]["kinds"]["what_if"] = {
            "ok": good, "note": None if good else "unreadable", "counts": c if good else None,
            "rows": [], "rows_omitted": 0}
    if blocked is not None:
        strategies[strategy]["kinds"]["blocked"] = {
            "ok": True, "note": None, "counts": _counts(blocked, 0, blocked, 0, 0, None),
            "rows": [], "rows_omitted": 0}
    today["strategies"] = list(strategies.values())
    if stale:
        atr["cycle"] = {"at": atr["cycle"]["at"], "age_s": 900.0, "cycle_seconds": 60.0,
                        "stale": True}
    return atr


def box(**over):
    base = {"potential": None, "open": [], "closed": {"wins": [], "losses": []},
            "all": {"wins": [], "losses": []}, "last_trade_at": None, "trend": None,
            "features_note": None, "tier": "shadow",
            "summary": {"today": {"wins": 0, "losses": 0, "trades": 0},
                        "week": {"wins": 0, "losses": 0, "trades": 0},
                        "all_time": {"wins": 0, "losses": 0, "trades": 0}}}
    base.update(over)
    return base


def draw_box(tmp_path, name, b, atr, *, arity4=True):
    call = (f"strategyBoxHtml({js(name)}, {js(b)}, null, {js(atr)})" if arity4
            else f"strategyBoxHtml({js(name)}, {js(b)}, null)")
    return run_page(f"__out={call};", tmp_path=tmp_path)


# ----------------------------------------------------------------- (a) the what-if line
def test_the_shadow_box_read_no_trades_while_what_ifs_were_open(tmp_path):
    html = draw_box(tmp_path, "opening_drive", box(), atr_with("opening_drive", _counts()))
    assert "what-if today: 57 rows, 5 graded, 52 open" in html, html
    assert "independent net -$86.00 on 1 trade" in html
    assert "not this strategy" in html and "own record" in html
    assert "13 contracts" in html
    assert "as of " in html, "stale data must be visibly dated (CLAUDE.md section 7)"
    assert "warn" not in html and "did not answer" not in html


def test_the_box_named_the_wrong_cause_for_its_zero_own_trades(tmp_path):
    """P9b: 'shows 0 own trades today because every row is a what-if' named a cause that is not the
    cause (the strategy placed no own trade). It says what is true: 0 own trades, rows are what-ifs."""
    html = draw_box(tmp_path, "opening_drive", box(), atr_with("opening_drive", _counts()))
    assert "0 own trades today: these rows are what-ifs, not trades" in html, html
    assert "because every row is a what-if" not in html
    with_own = box(summary={"today": {"wins": 1, "losses": 0, "trades": 1},
                            "week": {"wins": 1, "losses": 0, "trades": 1},
                            "all_time": {"wins": 1, "losses": 0, "trades": 1}})
    html = draw_box(tmp_path, "opening_drive", with_own, atr_with("opening_drive", _counts()))
    assert "0 own trades today" not in html, "the box had an own trade today and said it had none"


def test_a_what_if_with_no_result_was_shown_as_zero_dollars(tmp_path):
    html = draw_box(tmp_path, "signal_desk", box(),
                    atr_with("signal_desk", _counts(41, 0, 41, 11, 0, None)))
    assert "what-if today: 41 rows, 0 graded, 41 open" in html
    assert "no result yet" in html and "$0.00" not in html and "-$0" not in html, html


def test_a_what_if_line_with_no_rows_said_zero_instead_of_none(tmp_path):
    html = draw_box(tmp_path, "macd_rsi", box(), atr_with("macd_rsi", _counts(0, 0, 0, 0, 0, None)))
    assert "what-if today: none recorded" in html and "not this strategy" in html


def test_a_counts_object_with_no_rows_read_as_none_recorded(tmp_path):
    """P8: ``Number(undefined)||0`` drew unknown as zero. A counts object that carries no ``rows``
    is not read; only a served ``rows: 0`` is "none recorded"."""
    for counts in ({}, {"rows": None}, {"graded": 3, "open": 2}):
        html = draw_box(tmp_path, "opening_drive", box(), atr_with("opening_drive", counts))
        assert "what-if today: not read — not zero" in html, (counts, html)
        assert "none recorded" not in html and " rows, " not in html, counts
    zero = draw_box(tmp_path, "opening_drive", box(), atr_with("opening_drive", _counts(0, 0, 0, 0, 0, None)))
    assert "what-if today: none recorded" in zero


def test_a_what_if_dollar_figure_under_the_floor_said_nothing_about_the_sample(tmp_path):
    """P8 (CLAUDE.md section 5): under 30 independent observations a figure is 'insufficient', and
    under 10 'noisy'. The line printed 'independent net -$86.00 on 1 trade' with no such word."""
    one = draw_box(tmp_path, "opening_drive", box(), atr_with("opening_drive", _counts(n=1)))
    assert "independent net -$86.00 on 1 trade, before fees" in one
    assert "noisy and insufficient: 1 of 30 independent trades" in one, one
    twelve = draw_box(tmp_path, "opening_drive", box(), atr_with("opening_drive", _counts(n=12)))
    assert "insufficient: 12 of 30 independent trades" in twelve and "noisy" not in twelve, twelve
    enough = _counts(n=30)
    enough["verdict"] = "measured"
    ok = draw_box(tmp_path, "opening_drive", box(), atr_with("opening_drive", enough))
    assert "insufficient" not in ok and "noisy" not in ok, ok


def test_a_blocked_macd_rsi_signal_was_not_counted_anywhere(tmp_path):
    html = draw_box(tmp_path, "macd_rsi", box(),
                    atr_with("macd_rsi", _counts(0, 0, 0, 0, 0, None), blocked=1))
    assert "1 blocked signal" in html and "no priced row, so no dollars" in html, html


@pytest.mark.parametrize("name, atr", [
    ("a missing read", None),
    ("an unavailable read", {"available": False, "note": "x"}),
    ("no day marked today", {"available": True, "days": [{"date": "2026-11-19", "strategies": []}]}),
])
def test_an_unread_what_if_count_was_drawn_as_zero_or_as_an_error(tmp_path, name, atr):
    """Three arguments (no read at all) and every other unusable read say 'not read', in the muted
    style: never zero, never ``warn``, never ``did not answer`` (trap 1 of the brief)."""
    for arity4 in (True, False):
        html = draw_box(tmp_path, "signal_desk", box(), atr, arity4=arity4)
        assert "what-if today: not read — not zero" in html, (name, arity4, html)
        assert "warn" not in html and "did not answer" not in html, (name, arity4)
        assert " 0 rows" not in html


def test_a_strategy_missing_from_todays_read_was_drawn_as_zero(tmp_path):
    atr = all_trades_payload()                   # opening_drive and long_term only
    html = draw_box(tmp_path, "signal_desk", box(), atr)
    assert "what-if today: not read — not zero" in html


def test_an_unreadable_what_if_block_was_drawn_as_none(tmp_path):
    html = draw_box(tmp_path, "opening_drive", box(),
                    atr_with("opening_drive", None, ok=False, note="the table could not be opened"))
    assert "what-if today: could not be read (the table could not be opened) — not zero" in html


def test_a_stale_all_trades_read_was_not_marked_not_current(tmp_path):
    html = draw_box(tmp_path, "opening_drive", box(),
                    atr_with("opening_drive", _counts(), stale=True))
    assert "NOT CURRENT" in html and "the bot's last check was 15m ago" in html, html
    fresh = draw_box(tmp_path, "opening_drive", box(), atr_with("opening_drive", _counts()))
    assert "NOT CURRENT" not in fresh


def test_a_what_if_line_with_a_hostile_note_reached_the_page_as_markup(tmp_path):
    evil = "<img src=x onerror=alert(1)>"
    html = draw_box(tmp_path, "opening_drive", box(),
                    atr_with("opening_drive", None, ok=False, note=evil))
    assert evil not in html and "&lt;img" in html, html


def test_the_paper_box_drew_a_what_if_line(tmp_path):
    """Shadow only, as asked: the long_term paper box has what-if rows too (59 against 2 fills) but
    its record is the paper fills, so it carries no what-if line (verifier survivor N7-v)."""
    atr = atr_with("opening_drive", _counts())
    paper = draw_box(tmp_path, "long_term", box(tier="paper"), atr)
    assert "what-if today" not in paper, paper
    shadow = draw_box(tmp_path, "opening_drive", box(), atr)
    assert "what-if today" in shadow


def test_the_what_if_line_did_not_replace_the_boxes_own_numbers(tmp_path):
    """The own-record lines keep their numbers and gain 'own' in their labels."""
    own = box(open=[{"occ_symbol": "TSLA261120C00400000", "opened_at": "2026-11-20T15:00:00+00:00",
                     "features": None}], last_trade_at="2026-10-29T15:00:00+00:00")
    html = draw_box(tmp_path, "opening_drive", own, atr_with("opening_drive", _counts()))
    assert "Own open (1)" in html and "Own closed trades (last 30 days)" in html
    assert "last own trade" in html and "last trade" not in html.replace("last own trade", "")
    assert "Open (" not in html.replace("Own open (", "")


# --------------------------------------------------------------------------- (b) the windows
def test_the_trailing_24_hours_were_labelled_day(tmp_path):
    trend = {"day": {"wins": 0, "losses": 1, "win_change_pct": None, "loss_change_pct": None},
             "week": {"wins": 2, "losses": 3, "win_change_pct": 10, "loss_change_pct": None},
             "two_weeks": {"wins": 2, "losses": 3, "win_change_pct": None, "loss_change_pct": None},
             "four_weeks": {"wins": 2, "losses": 3, "win_change_pct": None, "loss_change_pct": None}}
    html = run_page(f"__out=trendLineHtml({js(trend)});", tmp_path=tmp_path)
    assert "Last 24 h:" in html and "Day:" not in html, html
    for label in ("Last 7 d:", "Last 14 d:", "Last 28 d:"):
        assert label in html, label
    assert "own trades only" in html and "not the calendar day" in html
    caption = html.index("own trades only")
    assert caption < html.index("grid-template-columns"), "the caption sits above the grid"
    assert 'class="neg">1L' in html and 'class="pos">0W' in html, "the counts are unchanged"


# ------------------------------------------------------------------- (c) own, on every count
def test_own_trade_counts_did_not_say_they_were_own_trades_only(tmp_path):
    sbx = {"available": True, "shadow": {"opening_drive": box()}, "paper": {}}
    html = run_page(f"__out=strategySummaryTableHtml(['opening_drive'], {js(sbx)});",
                    tmp_path=tmp_path)
    for header in ("Today, own W/L", "This week, own W/L", "All time, own W/L"):
        assert header in html, header
    assert "never counted here" in html and "own = this strategy" in html, html


SHADOW_TITLE = "Every shadow trade, what-if and blocked signal"
PAPER_TITLE = "long_term: every paper fill and what-if"


def test_the_caption_named_a_section_that_does_not_exist(tmp_path):
    """P9c: the caption pointed at 'All trades'; no section has that title. It names the real
    section of the tab it is drawn on, and the titles are pinned against the page's own headings."""
    from tests.test_dashboard_render import INDEX

    page = INDEX.read_text(encoding="utf-8")
    assert f"<h2 class=\"big\">{SHADOW_TITLE} " in page and f"<h2>{PAPER_TITLE} " in page, (
        "a section was renamed: the captions that name it must follow")
    shadow = {"available": True, "shadow": {"opening_drive": box()}, "paper": {}}
    paper = {"available": True, "paper": {"long_term": box(tier="paper")}, "shadow": {}}
    on_shadow = run_page(f"__out=strategySummaryTableHtml(['opening_drive'], {js(shadow)});", tmp_path=tmp_path)
    on_paper = run_page(f"__out=strategySummaryTableHtml(['long_term'], {js(paper)});", tmp_path=tmp_path)
    assert SHADOW_TITLE in on_shadow and PAPER_TITLE not in on_shadow
    assert PAPER_TITLE in on_paper and SHADOW_TITLE not in on_paper
    assert "All trades" not in on_shadow and "All trades" not in on_paper


# -------------------------------------------------------------------- (d) 36 against 472
LR = {"path_performance": {"opening_drive": {"n": 31, "wins": 9}, "mean_reversion": {"n": 1, "wins": 0},
                           "macd_rsi": {"n": 1, "wins": 0}, "long_term": {"n": 3, "wins": 2}}}
SPNL = {"available": True, "strategy_tiers": {"opening_drive": "shadow"},
        "strategy_groups": {"opening_drive": ["opening_drive"], "macd_rsi": ["macd_rsi"],
                            "signal_desk": ["momentum"]},
        "open_by_signal": {"opening_drive": 0, "macd_rsi": 0, "momentum": 0},
        "no_data_strategies": [],
        "today": {"by_signal": []},
        "week": {"by_signal": [{"n": 100, "wins": 8, "net_dollars": -90.0}]},
        "all_time": {"by_signal": [{"n": 472, "wins": 37, "net_dollars": -1200.5}]}}


def _stats(tmp_path, spnl=SPNL, atr=None):
    sbx = {"available": True, "shadow": {"opening_drive": box(), "macd_rsi": box(),
                                         "signal_desk": box()}, "paper": {}}
    return run_page(f"""
      renderShadowStats({js(LR)}, {js(spnl)}, {js(sbx)}, {js(atr)});
      __out={{html: __els['shadow-stats'].innerHTML, tag: __els['t-shadow-stats'].textContent}};
    """, tmp_path=tmp_path)


def test_two_different_records_sat_under_similar_words(tmp_path):
    out = _stats(tmp_path)
    # P-9 (21 Nov 2026): `n` counts independent windows, so the tag says windows, never trades
    assert out["tag"].startswith("36 live-fill windows graded, across 4 paths"), out["tag"]
    assert "strateg" not in out["tag"] and "not the modelled record below" in out["tag"]
    html = out["html"]
    assert "Live-fill windows" in html, "the glance table's windows header (P-9: windows are not trades)"
    for row in ("Today, modelled picks", "This week, modelled picks", "All time, modelled picks"):
        assert row in html, row
    assert "472 graded, 37 wins" in html and "from the recorded book; not fills" in html
    assert "Two records, not one" in html
    assert html.index("Two records, not one") < html.index("Today, modelled picks")


def test_a_single_path_was_called_a_strategy_in_the_tag(tmp_path):
    lr = {"path_performance": {"opening_drive": {"n": 1, "wins": 0}}}
    out = run_page(f"""
      renderShadowStats({js(lr)}, {js(SPNL)}, null, null);
      __out=__els['t-shadow-stats'].textContent;""", tmp_path=tmp_path)
    assert out == "1 live-fill window graded, across 1 path (not the modelled record below)", out


# -------------------------------------------------------------------- (e) open, own and what-if
def test_the_glance_block_read_open_zero_while_what_ifs_were_open(tmp_path):
    others = {"macd_rsi": (_counts(0, 0, 0, 0, 0, None), True),
              "signal_desk": (_counts(41, 1, 40, 11, 1, -101.0), True)}
    atr = atr_with("opening_drive", _counts(), others=others)
    html = _stats(tmp_path, atr=atr)["html"]
    assert "Own picks open (not yet graded)</dt><dd>0</dd>" in html, (
        "the own-picks number is pinned to /api/shadow_pnl open_by_signal and stays 0")
    assert "What-if rows open today</dt><dd>92 " in html, html
    assert "not counted above" in html
    assert SHADOW_TITLE in html and "next section" not in html, "the glance block must name the section"
    assert "<th>Own open</th>" in html and "<th>Open</th>" not in html


@pytest.mark.parametrize("atr", [None, {"available": False}, "partial", "no open count"])
def test_the_glance_block_drew_an_unread_what_if_count_as_zero(tmp_path, atr):
    if atr == "partial":
        atr = atr_with("opening_drive", _counts(),
                       others={"macd_rsi": (None, False),
                               "signal_desk": (_counts(41, 1, 40, 11, 1, -101.0), True)})
    elif atr == "no open count":                  # P8: a null count is not a zero count
        no_open = _counts(41, 1, 40, 11, 1, -101.0)
        no_open["open"] = None
        atr = atr_with("opening_drive", _counts(),
                       others={"macd_rsi": (_counts(0, 0, 0, 0, 0, None), True),
                               "signal_desk": (no_open, True)})
    html = _stats(tmp_path, atr=atr)["html"]
    assert "What-if rows open today</dt><dd>not read" in html, html
    assert "<dd>0 (listed" not in html


def test_a_stale_read_gave_the_glance_block_a_current_looking_count(tmp_path):
    others = {"macd_rsi": (_counts(0, 0, 0, 0, 0, None), True),
              "signal_desk": (_counts(41, 1, 40, 11, 1, -101.0), True)}
    atr = atr_with("opening_drive", _counts(), stale=True, others=others)
    html = _stats(tmp_path, atr=atr)["html"]
    assert "What-if rows open today</dt><dd>92 " in html and "NOT CURRENT" in html


def test_the_page_took_no_new_route_or_control_for_the_labels():
    """N7 adds text only: the lock tests are the proof, this names the promise."""
    from tests.test_dashboard_render import INDEX

    page = INDEX.read_text(encoding="utf-8")
    seg = page[page.index("function whatIfTodayHtml"):page.index("function strategyBoxHtml")]
    assert "<button" not in seg and "fetch(" not in seg and "<input" not in seg
