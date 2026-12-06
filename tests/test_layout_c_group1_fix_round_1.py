"""Dashboard layout C, group 1, fix round 1 (26 Nov 2026): what the review of the first build found, apart from the covered Sell
buttons (those are in ``tests/test_an_opened_side_section_covered_the_sell_buttons.py``).

S1 an unknown drawn as zero in the Held now cell and in the Trades line; S2 the lost "age not served" and "age unknown" words and a
Held now cell that does not age its marks; S3 a profile chip hidden for every profile but one; S4 the escape guard did not reach the
strategy tier names or the long-term gate; S5 section lines that say less than their panel; N1 dead tab CSS; N6 a one-pixel gap between
two breakpoints; N7 the old-API check of the all-time figure. Each test is named after the mistake it prevents. The node tests run the
SERVED script (``tests/page_harness.py``); the browser tests use the repository's fixture and skip only when Chromium cannot launch.
"""
from __future__ import annotations

import re

import pytest

from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.test_a_server_string_reached_the_page_as_markup import HOSTILE, hostile
from tests.test_a_server_string_reached_the_page_as_markup import routes as hostile_routes
from tests.test_dashboard_render import INDEX
from tests.test_the_header_of_six import normal, shown
from tests.test_the_section_lines import GOOD, _lines
from tests.test_the_tabbed_page_in_a_real_browser import open_page
from tests.ui7_support import load_pre_ui7_fixture, position, run, status

sync_api = pytest.importorskip("playwright.sync_api")

HTML = INDEX.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def _held(tmp_path, pos, acct):
    return run_page(f"__out=heldBlock({js(pos)}, {js(acct)});", tmp_path=tmp_path)


# ------------------------------------------------------------------------------------------------ S1
def test_the_held_cell_said_zero_lots_when_no_book_was_published(tmp_path):
    """`/api/positions` answers [] for "nothing is open" AND for "nothing is published to this page yet"; the account read says which.
    The Held now cell said "0 lots, nothing is open" for both, beside a table that said "not 'nothing open'"."""
    unpub = _held(tmp_path, [], {"available": False})
    assert "0 lots" not in unpub and "nothing is open" not in unpub and "not published" in unpub, unpub
    unknown = _held(tmp_path, [], None)
    assert "0 lots" not in unknown and "nothing is open" not in unknown and "unknown" in unknown, unknown
    flat = _held(tmp_path, [], {"available": True})
    assert "0 lots" in flat and "nothing is open" in flat, flat


def test_the_held_cell_drew_a_positions_read_that_did_not_answer_as_zero_lots(tmp_path):
    """M1 of the review: a failed `/api/positions` (null) is "no reading" in the cell, not "0 lots" and not "nothing is open". No test
    covered that branch, and a mutant that drew it as zero lots survived the first build."""
    for acct in (None, {"available": True}, {"available": False}):
        text = _held(tmp_path, None, acct)
        assert "no reading" in text and "0 lots" not in text and "nothing is open" not in text, (acct, text)
        assert "did not answer" in text, text


def test_the_held_cell_drew_a_missing_cost_as_zero_dollars(tmp_path):
    """A lot with no `cost_basis` made "$0.00 at cost"; an unknown cost is a dash, and the sum of the others is not drawn as the cost."""
    lots = [position(), position("TSLA261002C00360000")]
    for p in lots:
        p.pop("cost_basis", None)
    text = _held(tmp_path, lots, {"available": True})
    assert "$0.00 at cost" not in text, text
    assert "cost unknown" in text or "— at cost" in text, text
    known = _held(tmp_path, [position(cost_basis=250.0), position("TSLA261002C00360000", cost_basis=100.0)], {"available": True})
    assert "$350.00 at cost" in known, known


def test_the_trades_line_said_zero_held_when_no_book_was_published(tmp_path):
    """The Trades section line said "0 held now" for an empty list in the same two cases (unpublished, account unread)."""
    for acct, words in (({"available": False}, "not published"), (None, "unknown")):
        text, cls = _lines(tmp_path, {**GOOD, "pos": [], "acct": acct})["trades"]
        assert "0 held now" not in text and words in text and cls == "warn", (acct, text, cls)
    text, cls = _lines(tmp_path, {**GOOD, "pos": [], "acct": {"available": True}})["trades"]
    assert "0 held now" in text and cls == "", (text, cls)


# ------------------------------------------------------------------------------------------------ S2
def _row(**kw):
    row = {"symbol": "TSLA261218P00300000", "quantity": 1, "dte": 28, "cost_basis": 500.0, "bought_at": 5.0, "mark": 5.1,
           "unrealised": 10.0, "venue": "webull", "hours_held": 1.5, "max_hold_hours": None, "target_price": 5.75,
           "target_fraction": 0.15, "stop_price": 4.0, "stop_fraction": 0.2, "progress": 0.1, "strategy": "long_term",
           "mark_age_s": 3.0, "mark_stale": False, "mark_source": "cycle", "marked_at": "2026-11-26T15:00:00-05:00"}
    row.update(kw)
    return row


def _positions(tmp_path, rows):
    return run_page(f"renderPositions({js(rows)}, {{available:true}}, null, null, null);\n__out=__els['positions'].innerHTML;", tmp_path=tmp_path)


def test_a_mark_with_no_age_served_was_drawn_with_no_word_about_it(tmp_path):
    """An API that does not serve `mark_age_s` at all drew a bare price. It says "age not served"; a null age says "age unknown"
    (the words the deleted Current trades table had: UIS-4 of the G1 PAGE entry)."""
    absent = {k: v for k, v in _row().items() if not k.startswith("mark_") and k != "marked_at"}
    assert "age not served" in _positions(tmp_path, [absent])
    unknown = _positions(tmp_path, [_row(mark_age_s=None, mark_stale=False)])
    assert "age unknown" in unknown, unknown
    no_price = _positions(tmp_path, [_row(mark=None, mark_age_s=None, mark_stale=None)])
    assert "no price" in no_price and "age not served" not in no_price and "age unknown" not in no_price, no_price
    fresh = _positions(tmp_path, [_row()])
    assert "age not served" not in fresh and "age unknown" not in fresh, fresh


def test_the_held_cell_said_nothing_of_a_stale_or_unaged_mark(tmp_path):
    """A mark 30 minutes old made "unrealised -$12.50" with no word about its age. Held now says how many marks are old, and how many
    have no known age."""
    stale = _held(tmp_path, [_row(mark_age_s=1800.0, mark_stale=True, unrealised=-12.5)], {"available": True})
    assert "old" in stale and "1 mark" in stale, stale
    unaged = _held(tmp_path, [_row(mark_age_s=None, mark_stale=False)], {"available": True})
    assert "age unknown" in unaged, unaged
    unserved = _held(tmp_path, [{k: v for k, v in _row().items() if not k.startswith("mark_") and k != "marked_at"}], {"available": True})
    assert "age not served" in unserved, unserved
    clean = _held(tmp_path, [_row(), _row(symbol="TSLA261002C00360000")], {"available": True})
    assert " old" not in clean and "age unknown" not in clean and "age not served" not in clean, clean


# ------------------------------------------------------------------------------------------------ S3
@pytest.mark.parametrize("profile", [None, "", "PROD", "production", "staging"])
def test_a_profile_the_page_did_not_know_hid_its_chip(browser, profile):
    """`p=st.profile||"paper"` hid the chip for every profile but exactly "prod" and drew the invented "paper money". Only "paper"
    hides it; any other value, or none, shows an amber chip and the status chip says the profile is unknown."""
    routes = normal(**{"/api/status": status(level="L4", profile=profile, market_open=True)})
    page, errors, _ = open_page(browser, routes=routes)
    now = shown(page)
    assert "c-profile" in now, f"profile {profile!r}: the chip is hidden"
    assert "unknown" in now["c-profile"]["text"].lower() and now["c-profile"]["cls"].replace("chip", "").strip() == "warn", now["c-profile"]
    assert "paper money" not in now["c-live"]["text"] and "profile unknown" in now["c-live"]["text"], now["c-live"]
    page.close()
    assert not errors, errors


def test_a_paper_profile_showed_a_chip(browser):
    page, errors, _ = open_page(browser, routes=normal())
    now = shown(page)
    assert "c-profile" not in now and "paper money" in now["c-live"]["text"], now
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("why,over,words", [
    ("the venue is unknown", {"/api/webull": None}, "venue unknown"),
    ("the venue is not confirmed", {"/api/webull": S.webull_ok(connection="connecting")}, "venue not confirmed"),
])
def test_a_not_normal_venue_state_hid_its_chip(browser, why, over, words):
    """The cases the header test lacked: a venue the page could not read, and a venue that is not confirmed."""
    routes = normal()
    if over["/api/webull"] is None:
        routes.pop("/api/webull", None)
    else:
        routes.update(over)
    page, errors, _ = open_page(browser, routes=routes)
    now = shown(page)
    assert "c-mode" in now and words in now["c-mode"]["text"], (why, now.get("c-mode"))
    page.close()
    assert not [e for e in errors if "Failed to load resource" not in e], errors


def test_missing_price_data_hid_its_chip(browser):
    """No `/api/confidence` reading: the price-data chip says "no reading", it is not hidden as if the data were good."""
    routes = normal()
    routes.pop("/api/confidence", None)
    page, errors, _ = open_page(browser, routes=routes)
    now = shown(page)
    assert "c-acc" in now and "no reading" in now["c-acc"]["text"], now.get("c-acc")
    page.close()
    assert not [e for e in errors if "Failed to load resource" not in e], errors


# ------------------------------------------------------------------------------------------------ S4
def _run_hostile(tmp_path, routes_, ids):
    body = f"""__responses={js(routes_)};
await refresh();
await __settle();
__out=Object.fromEntries({js(list(ids))}.map(id=>[id,String((__els[id]||{{}}).innerHTML||"")]));"""
    return run_page(body, tmp_path=tmp_path)


def test_a_tier_name_or_a_gate_string_reached_a_section_line_as_markup(tmp_path):
    """The section lines draw the strategy tier names (the KEYS of `strategy_tiers.tiers`) and the long-term gate's strings through
    `innerHTML`. The hostile-leaf guard puts its prefix on values, not on keys, and its fixture had no `long_term_gate`, so a removed
    `esc()` there passed every test (mutant M15 of the review)."""
    # The prefix goes on every VALUE first, and then on the tier KEYS, whose values stay "paper" and "shadow": the line draws two lists, the
    # strategies that place paper orders and the ones that only record, and each list draws the names through esc() (the first form of this
    # test hostiled the tier values too, so no name was ever in the paper list and a removed esc() there survived: mutant M15).
    routes_ = hostile(hostile_routes())
    st = dict(routes_["/api/status"])
    tiers = dict(st["strategy_tiers"])
    # 5 Dec 2026 (removal, group G1): long_term is the only strategy; the Strategies line says only its fixed words.
    tiers["tiers"] = {"long_term": "paper", HOSTILE + "macd_rsi": "shadow"}
    st["strategy_tiers"] = tiers
    routes_["/api/status"] = st
    # The gate keeps a valid time (the prefix on `as_of` makes it unreadable and the line then names no refusal at all, so `plain` and
    # `rule_code` were never drawn: mutants M4 and F24 survived the first form of this test).
    bl = dict(routes_["/api/blockers"])
    bl["long_term_gate"] = {"available": True, "rules": [
        {"rule_code": HOSTILE + "R14", "plain": HOSTILE + "buying power", "today": 4,
         "newest": {"as_of": "2026-11-26T15:28:00-05:00", "names_long_term": True}}]}
    routes_["/api/blockers"] = bl
    out = _run_hostile(tmp_path, routes_, ("sum-strategies", "sum-why"))
    assert "long_term: paper orders" in out["sum-strategies"], out["sum-strategies"]
    for id_, html in out.items():
        assert "<img src=x" not in html.lower(), f"#{id_} holds a server string as markup: {html[:200]}"
    assert "img" not in out["sum-strategies"].lower(), "a server string reached the Strategies line"
    assert "&lt;img src=x" in out["sum-why"].lower() and "newest refusal" in out["sum-why"], "the canary: the gate's strings were not drawn at all"


def test_the_hostile_fixture_had_no_long_term_gate_and_no_hostile_tier_key():
    """The shared fixture of the hostile-leaf guard serves a `long_term_gate` now, so the guard reaches the Why line."""
    r = hostile_routes()
    assert (r.get("/api/blockers") or {}).get("long_term_gate"), "the hostile-leaf fixture has no long_term_gate"


# ------------------------------------------------------------------------------------------------ S5
def test_the_money_line_ignored_an_armed_halt(tmp_path):
    """An armed drawdown halt that is not breached, and an armed losing-streak halt, read grey "halt at 80%". The strip shows them red;
    the line says them too. With the halts off on paper an armed file is said in grey and not obeyed."""
    dd = {**GOOD["dd"], "armed": True, "breached": False}
    text, cls = _lines(tmp_path, {**GOOD, "dd": dd})["money"]
    assert cls == "bad" and "HALT" in text and "armed" in text.lower(), (text, cls)
    streak = {**GOOD["dd"], "armed": False, "consecutive_losses": {"armed": True, "days": [1, 2], "required": 2}}
    text, cls = _lines(tmp_path, {**GOOD, "dd": streak})["money"]
    assert cls == "bad" and "LOSING-STREAK HALT" in text, (text, cls)
    off = {**GOOD["dd"], "armed": True, "paper_halts_off": True}
    text, cls = _lines(tmp_path, {**GOOD, "dd": off})["money"]
    assert cls == "" and "armed" in text.lower() and "off on paper" in text, (text, cls)
    quiet = _lines(tmp_path, GOOD)["money"]
    assert quiet[1] == "" and "armed" not in quiet[0].lower(), quiet


def test_the_logs_line_drew_an_unknown_refusal_total_as_zero(tmp_path):
    """`today.total` missing made "0 refusals today"; an unreadable refusal ledger (`today: null`) was grey "not served"."""
    text, cls = _lines(tmp_path, {**GOOD, "rf": {"available": True, "today": {}}})["logs"]
    assert "0 refusals" not in text and "unknown" in text and cls == "warn", (text, cls)
    text, cls = _lines(tmp_path, {**GOOD, "rf": {"available": True, "today": None}})["logs"]
    assert "could not be read" in text and cls == "warn", (text, cls)
    text, cls = _lines(tmp_path, {**GOOD, "rf": {"available": True, "today": {"total": 0}}})["logs"]
    assert "0 refusals today" in text and cls == "", (text, cls)


def test_the_health_line_read_nothing_of_the_resilience_rows(tmp_path):
    """"BOOTED ON THE LOCAL COPY", "NO SETTINGS SOURCE", a host clock that is FAST or SLOW and a stalled loop left the line grey and
    "all healthy". The line reads the resilience rows and says so; a read that did not answer is said."""
    base = {**GOOD, "rs": {"running": True, "stalled": False, "settings": {"source": "postgres", "needs_restart": False},
                           "host_clock": {"state": "ok"}, "mirror": {"enabled": True, "connected": True}}}
    ok = _lines(tmp_path, {**base, "hp": [{"status": "healthy"}, {"status": "healthy"}]})["health"]
    assert ok[1] == "" and "all healthy" in ok[0], ok
    for rs, words, cls in (
        ({**base["rs"], "settings": {"source": "local cache", "booted_on_copy": True, "needs_restart": True}}, "settings", "bad"),
        ({**base["rs"], "settings": {"source": "none"}}, "settings", "bad"),
        ({**base["rs"], "host_clock": {"state": "fast"}}, "clock", "bad"),
        ({**base["rs"], "host_clock": {"state": "suspect"}}, "clock", "warn"),
        ({**base["rs"], "stalled": True}, "loop", "bad"),
        ({**base["rs"], "mirror": {"enabled": True, "connected": False}}, "mirror", "warn"),
    ):
        text, c = _lines(tmp_path, {**base, "hp": [{"status": "healthy"}], "rs": rs})["health"]
        assert words in text.lower() and c == cls, (rs, text, c)
    text, c = _lines(tmp_path, {**base, "hp": [{"status": "healthy"}], "rs": None})["health"]
    assert "no reading" in text and c == "warn", (text, c)


def test_the_health_line_did_not_say_which_rows_it_does_not_read():
    """The entry names what the line reads and what it leaves to the panel."""
    src = HTML[HTML.index("SEC_LINE.health="):HTML.index("SEC_LINE.market=")]
    assert "D.rs" in src or "rs=" in src or "const rs" in src, "the health line never reads the resilience payload"


# ------------------------------------------------------------------------------------------------ N1, N6, N7
def test_the_tab_style_rules_survived_the_tabs():
    """The tabs are gone (step 4a) and the 900 px media rule still styled `.tabs`, `.tab` and `.tab.on`."""
    css = HTML[HTML.index("<style>"):HTML.index("</style>")]
    assert not re.search(r"(^|[\s,{}])\.tabs?\b", css), "a rule for the removed tabs is still in the style sheet"


def test_two_breakpoints_met_one_pixel_apart():
    """`.pairscroll` switched at max-width 1099 px and the one-column rule at 1100 px, so at exactly 1100 px the page was one column
    with the roomy list. One value everywhere."""
    css = HTML[HTML.index("<style>"):HTML.index("</style>")]
    assert "max-width:1099px" not in css, "a 1099 px breakpoint is still in the style sheet"
    assert "max-width:1100px" in css


def test_the_money_line_all_time_cell_met_the_old_api(tmp_path):
    """The old-API check had `c-pnl-all` in its "never a bare 0" list; the cell moved into the money line and the check was dropped.
    On the old API (no /api/pnl totals the page knows) the All time cell is not a bare zero."""
    out = run(tmp_path, load_pre_ui7_fixture(), "__els['home-today'].innerHTML")
    all_time = out.split("All time", 1)[1] if "All time" in out else ""
    assert all_time, "the money line has no All time cell on the old API"
    cell = all_time.split('<div class="hfig">', 1)[0]
    assert "$0.00" not in cell and not re.search(r">\s*0\s*<", cell), cell
