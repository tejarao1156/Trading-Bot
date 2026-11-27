"""The watchlist's Odds column never said what window the number covers.

`build_two_sided_watchlist` scores `probability` as the chance of touching the
target within the SHORTER of `hold_horizon_hours` (the exit rules' own hold)
and the contract's own time to expiry -- never the chance of touching it by
expiry. `/api/watchlist` has always served `hold_horizon_hours`,
`probability_note` (which spells the window out: "...within the 2 trading
hours the exit rules allow a position to be held, not by expiry") and
`outcomes_note`. The column header printed the bare word "Odds" and the
caption under it was a FIXED string that never mentioned the window at all, so
a 2-hour touch probability read exactly like a probability to expiry -- the
live payload carried `probability` 0.688 (2h) beside `probability_to_expiry`
0.912 for the same contract, and the page showed only the first number under
an unqualified label (docs/audit/UI-LINE-BY-LINE.md, finding 1).

Both new readers are pure, so this exercises them directly rather than only
grepping for a field name -- reinstating the old fixed caption or the bare
"Odds" header fails these on behaviour, not merely on a missing string.
"""
import re

from test_dashboard_render import INDEX, _node_eval, fetched_paths, script_source


def test_the_odds_header_names_the_hold_horizon_when_the_endpoint_serves_one():
    assert _node_eval(
        ["oddsHeader"], "oddsHeader({hold_horizon_hours:2})") == "Odds (2h)"


def test_the_odds_header_falls_back_to_the_bare_word_when_the_horizon_is_unknown():
    assert _node_eval(["oddsHeader"], "oddsHeader({hold_horizon_hours:null})") == "Odds"
    assert _node_eval(["oddsHeader"], "oddsHeader(null)") == "Odds"
    assert _node_eval(["oddsHeader"], "oddsHeader({})") == "Odds"


def test_the_watchnote_states_the_served_horizon_rather_than_a_fixed_caption():
    live = (
        '{probability_note:"odds of touching the target within the 2 trading '
        'hours the exit rules allow a position to be held, not by expiry",'
        'outcomes_note:"sample and hit_rate come from the learning loop"}'
    )
    note = _node_eval(["watchNote"], f"watchNote({live})")
    assert "within the 2 trading hours" in note, (
        "/api/watchlist served probability_note and the page never read it")
    assert "sample and hit_rate come from the learning loop" in note, (
        "/api/watchlist served outcomes_note and the page never read it")


def test_the_watchnote_degrades_when_an_older_payload_carries_neither_note():
    note = _node_eval(["watchNote"], "watchNote({})")
    assert "not a forecast" in note, \
        "the graceful fallback caption is gone; a payload with no notes " \
        "would render nothing at all"
    assert "within the" not in note, \
        "a fabricated horizon appeared where none was served"


def test_the_watchlist_table_actually_has_an_element_the_header_reader_can_rename():
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the "Potential
    buys" (watchlist) panel along with the rest of the Market tab's contract-table detail (only
    "open positions" survives, folded into Paper Trading); its <th id="th-odds"> markup is gone
    with it. `renderWatchlist`, `oddsHeader` and `watchNote` are left defined -- the call-site
    checks below still prove the wiring between them is intact, which is what this test is
    actually named after -- but `renderWatchlist` is no longer called from `paint()`."""
    assert 'id="th-odds"' not in INDEX.read_text(encoding="utf-8"), \
        "the cut watchlist panel's <th> should be gone"
    src = script_source()
    # Not a bare substring check: `function oddsHeader(w){` / `function
    # watchNote(w){` each contain their own name once, so that alone would
    # pass with the function defined and never called from renderWatchlist.
    assert src.count("oddsHeader(") >= 2, \
        "oddsHeader is defined but renderWatchlist never calls it"
    assert src.count("watchNote(") >= 2, \
        "watchNote is defined but renderWatchlist never calls it"
    fn = re.search(r"function renderWatchlist\(.*?\n\}", src, re.S)
    assert fn, "renderWatchlist is gone"
    assert "oddsHeader(w)" in fn.group(0) and "watchNote(w)" in fn.group(0), \
        "the pure readers exist but renderWatchlist itself never calls them"
    # Layout C, group 1, step 8 (26 Nov 2026, his answer 9): the page stopped reading /api/watchlist (nothing draws it).
    assert "/api/data/watchlist" not in fetched_paths()
