"""MONEY-FIGURES step 3 (plan row 30, INV-11 #164): the page drew a bare net where the payload had a count and no standard
error. Each test runs the SERVED script in node (``tests/page_harness.py``) against canned payloads, so the real renderers
draw. A money total is drawn with its n and an SE, or with the words "SE n/a (why)"; a server that sends neither key is an
older one and the page says "SE not served". Display only: no number here decides, colours or hides a figure.

Dashboard layout C, group 1 (26 Nov 2026): the header keeps ONE money chip (today). The week and all-time chips left the header; the money
line (`#home-today`, drawn by `renderHomeFigures`) holds both, with the same words: the n, the standard error, the bound with its method.
The tests below read the day chip where they read a chip, and the money line's cells where they read the week and all-time chips.
"""
from __future__ import annotations

from tests.page_harness import js, run_page

STATUS = {"live": True, "run_state": "live", "level": "L4", "market_open": True, "dry_run": False, "heartbeat_age_s": 3}


def _window(trades: int, net: float, **extra) -> dict:
    return {"trades": trades, "wins": trades // 2, "losses": trades - trades // 2, "net": net, "gross": net, "fees": 0.0,
            "tier": "recorded", "tiers": [{"tier": "recorded", "venues": ["webull"], "trades": trades, "net": net}],
            "held_apart": [], "book_total": {"net": net, "tiers": 1}, **extra}


ONE_SESSION = {"mean": -50.0, "se": None, "lower": None, "sessions": 1, "se_sessions": None, "lower_sessions": None,
               "se_why": "one session: the lots of one day are not independent"}
MANY_SESSIONS = {"mean": 3.06, "se": 10.77, "lower": -14.7, "sessions": 12, "se_sessions": 16.3, "lower_sessions": -25.9,
                 "se_why": None}


def _pnl(**windows) -> dict:
    empty = {"trades": 0, "net": None, "tier": None, "tiers": [], "held_apart": []}
    return {"available": True, "sample_floor": 30, "by_day": [], "orphan_orders": [],
            "today": windows.get("today", empty), "week": windows.get("week", empty),
            "all_time": windows.get("all_time", empty)}


def _chips(tmp_path, pnl: dict) -> dict:
    """The day chip (`renderPnl`) and the week and all-time CELLS of the money line (`renderHomeFigures`), each cell as its text (tags
    taken out) and its titles (every `title=` of the cell, joined)."""
    return run_page(f"""
renderPnl({js(pnl)});
renderHomeFigures({{pl:{js(pnl)}, pos:[]}});
const cells=[...String(__els['home-today'].innerHTML).split('<div class="hfig">')].slice(1);
const cell=name=>cells.find(c=>c.includes('>'+name+' '))||'';
const text=h=>h.replace(/<[^>]*>/g,' ').replace(/&amp;/g,'&').replace(/\\s+/g,' ').trim();
const titles=h=>[...h.matchAll(/title="([^"]*)"/g)].map(m=>m[1]).join(' | ');
__out={{day:__els['c-pnl-day'].textContent, dayTitle:__els['c-pnl-day'].title, week:text(cell('This week')), all:text(cell('All time')),
        weekTitle:titles(cell('This week')), allTitle:titles(cell('All time')),
        hasWeekChip:'c-pnl-week' in __els&&!!__els['c-pnl-week'].textContent, note:__els['daysnote'].textContent}};
""", tmp_path=tmp_path)


def test_the_page_drew_a_bare_net_where_the_payload_had_no_se(tmp_path):
    """A total whose SE is null says why; a total whose SE is served shows it; a payload with neither key is an older server and
    the page says so. None of the three is a bare net. The header holds today's chip (its face is the base text: a longer face wrapped
    the header to three rows); the week and all time are cells of the money line, which carry the words in their text and title."""
    one = _chips(tmp_path, _pnl(today=_window(3, -150.0, **ONE_SESSION)))
    assert one["day"] == "today: 3 closed -$150.00", one["day"]
    assert "SE n/a (one session)" in one["dayTitle"], one["dayTitle"]
    many = _chips(tmp_path, _pnl(all_time=_window(106, 324.26, **MANY_SESSIONS)))
    assert "+$324.26" in many["all"] and "106 trades" in many["all"], many["all"]
    assert "SE ±$10.77" in many["all"] and "12 sessions" in many["all"] and "by session ±$16.30" in many["all"], many["all"]
    t = many["allTitle"]
    assert "-$14.70 per lot" in t and "by session -$25.90 per lot" in t, t
    bare = _chips(tmp_path, _pnl(week=_window(6, -31.72)))
    assert "-$31.72" in bare["week"] and "6 trades" in bare["week"] and "SE not served" in bare["week"], bare["week"]
    assert many["hasWeekChip"] is False, "the week chip is back in the header"


def test_the_all_time_chip_pooled_four_strategies_and_did_not_say_so(tmp_path):
    """`pnl_summary(trips)["all_time"]` on the live ledger is 106 lots across four strategies (62 opening_drive, 39 long_term,
    4 mean_reversion, 1 macd_rsi). An SE beside that figure is the SE of a pool: the all-time cell says "every strategy that closed a lot"
    and the days note says "all strategies" (the day chip is not relabelled)."""
    pnl = _pnl(today=_window(3, -150.0, **ONE_SESSION), all_time=_window(106, 324.26, **MANY_SESSIONS))
    pnl["by_day"] = [{"day": "2026-11-24", "trades": 3, "wins": 1, "gross": -150.0, "fees": 0.0, "net": -150.0, "tier": "recorded",
                      "tiers": ["recorded"], "se": None, "se_why": ONE_SESSION["se_why"]}]
    out = _chips(tmp_path, pnl)
    assert "every strategy that closed a lot" in out["all"] and "all strategies" in out["note"], (out["all"], out["note"])
    assert "all strategies" not in out["dayTitle"], "the day chip was relabelled"
    assert "every strategy" not in out["week"], "the week cell was relabelled"


def test_a_chip_title_drew_a_bound_with_no_method(tmp_path):
    """The title names the method of every bound it shows, so the page never carries two lower bounds that look alike, and it
    says the figure is a reading, not a finding. (The bounds of the week and all time are titles of the money line's cells.)"""
    out = _chips(tmp_path, _pnl(all_time=_window(106, 324.26, **MANY_SESSIONS)))
    t = out["allTitle"]
    assert "-$14.70 per lot (one-sided 95%, t, 105 df" in t, t
    assert "by session -$25.90 per lot (one-sided 95%, t, 11 df" in t, t
    assert "a reading, not a finding" in t, t
    sess = _chips(tmp_path, _pnl(today=_window(3, -150.0, **ONE_SESSION)))
    assert "one session" in sess["dayTitle"], sess["dayTitle"]


def test_the_days_table_note_said_nothing_about_a_days_own_se(tmp_path):
    pnl = _pnl(all_time=_window(106, 324.26, **MANY_SESSIONS))
    pnl["by_day"] = [{"day": "2026-11-24", "trades": 6, "wins": 1, "gross": -425.0, "fees": 0.7, "net": -425.78,
                      "tier": "recorded", "tiers": ["recorded"], "se": None,
                      "se_why": "one session: the lots of one day are not independent"}]
    out = _chips(tmp_path, pnl)
    assert "Each row above is one session" in out["note"] and "no standard error of its own" in out["note"], out["note"]
    assert "mean +$3.06 a lot, SE ±$10.77" in out["note"], out["note"]


def test_the_home_figures_drew_a_net_without_its_n_and_se(tmp_path):
    out = run_page(f"""
__out={{one: figBlock("Today","2026-11-24",{js(_window(3, -150.0, **ONE_SESSION))},true),
        many: figBlock("This week","since 2026-11-23",{js(_window(6, 30.0, **MANY_SESSIONS))},true),
        bare: figBlock("Today","x",{js(_window(2, 5.0))},true)}};
""", tmp_path=tmp_path)
    assert "3 trades" in out["one"] and "mean -$50.00 a lot, SE n/a (one session)" in out["one"], out["one"]
    assert "mean +$3.06 a lot, SE ±$10.77" in out["many"], out["many"]
    assert "SE not served" in out["bare"], out["bare"]
    nothing = run_page(f"__out=figBlock('Today','x',{js({'trades': 0, 'net': None, 'tiers': []})},true);", tmp_path=tmp_path)
    assert "0 trades" in nothing and "SE" not in nothing, "a window with no trade has no net to give an SE"


def _summary(n=3, mean=-50.0, **kw) -> dict:
    base = {"unit": "window", "n": n, "skipped": 0, "total": mean * n, "mean": mean, "sd": 10.0, "se": None, "lower": None,
            "df": n - 1, "sessions": 1, "se_sessions": None, "lower_sessions": None, "df_sessions": None,
            "label": "insufficient", "floor": 30, "se_why": "one session: the lots of one day are not independent",
            "se_sessions_why": "one session: the lots of one day are not independent", "method": "one-sided 95%, t"}
    return {**base, **kw}


def test_the_counts_line_drew_a_net_without_its_se(tmp_path):
    paper = {"rows": 8, "contracts": 8, "lots": 8, "lots_wins": 3, "lots_losses": 5, "lots_net": -120.5,
             "independent_n": 5, "independent_wins": 2, "independent_losses": 3, "independent_net": -60.25,
             "verdict": "insufficient", "floor": 30, "open": 0, "unknown": 0,
             "summary": _summary(5, -12.05), "lots_summary": _summary(8, -15.06, unit="lot")}
    shadow = {k: v for k, v in paper.items() if not k.startswith("lots")}
    old = {k: v for k, v in paper.items() if k not in ("summary", "lots_summary")}
    out = run_page(f"__out={{paper: atCountsLine('paper', {js(paper)}), shadow: atCountsLine('shadow', {js(shadow)}), "
                   f"old: atCountsLine('paper', {js(old)})}};", tmp_path=tmp_path)
    assert "SE n/a (one session)" in out["paper"] and out["paper"].count("SE n/a (one session)") == 2, out["paper"]
    assert "mean -$12.05 a window" in out["paper"] and "mean -$15.06 a lot" in out["paper"], out["paper"]
    assert "SE n/a (one session)" in out["shadow"], out["shadow"]
    assert "SE not served" in out["old"], out["old"]
    assert "8 lot(s) (3 won, 5 lost, net -$120.50)" in out["paper"], "the old sentence was reworded"
    blocked = run_page("__out=atCountsLine('blocked', {rows:2, signals:3, bars:4});", tmp_path=tmp_path)
    assert "SE" not in blocked, "a blocked block has no dollars"


def test_the_what_if_line_drew_a_net_without_its_se(tmp_path):
    # 5 Dec 2026 (removal, group G1): the line is long_term's own what-if block in the one trades panel
    # (`whatIfTodayHtml` and the other strategies' blocks are gone).
    atr = {"available": True, "floor": 30, "as_of": "2026-11-24T15:00:00-05:00", "sources": [],
           "days": [{"date": "2026-11-24", "is_today": True, "strategies": [{"name": "long_term", "kinds": {"what_if": {
               "ok": True, "counts": {"rows": 6, "graded": 5, "open": 1, "unknown": 0, "contracts": 3, "independent_n": 4,
                                      "independent_net": -90.0, "verdict": "insufficient", "floor": 30,
                                      "summary": _summary(4, -22.5)}, "rows": []}}}]}]}
    out = run_page(f"__out=allTradesHtml({js(atr)});", tmp_path=tmp_path)
    assert "net -$90.00" in out, out
    assert "SE n/a (one session)" in out, out


def test_a_server_string_in_the_se_reason_reached_the_page_as_markup(tmp_path):
    hostile = "<img src=x onerror=alert(1)>"
    paper = {"rows": 2, "contracts": 2, "lots": 2, "lots_wins": 1, "lots_losses": 1, "lots_net": 5.0, "independent_n": 2,
             "independent_wins": 1, "independent_losses": 1, "independent_net": 5.0, "verdict": "insufficient", "floor": 30,
             "summary": _summary(2, 2.5, se_why=hostile), "lots_summary": _summary(2, 2.5, unit="lot", se_why=hostile)}
    out = run_page(f"__out=atCountsLine('paper', {js(paper)});", tmp_path=tmp_path)
    assert "<img" not in out and "&lt;img" in out, out
