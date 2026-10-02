"""Open positions beside what the bot is looking at (UI-7, DASH-SIDE-BY-SIDE).

The operator: "we have open positions and we have what it is looking at ... can
I have them side by side ... I can scroll to see all the values". They sat
5,556 to 6,481 px apart, the first had no scroll area, and a failed positions
read was drawn as an empty book.

Every test below is named after the mistake it catches. The page ones run the
SERVED script in node (``tests/page_harness.py``); the markup ones read the
served file; the API ones use the real handlers.
"""
import dataclasses
import datetime as dt
import re

from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.broker.base import Fill
from tbot.market_calendar import ET
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX
from tests.ui7_support import (
    account,
    market,
    position,
    potential,
    potential_row,
    run,
    status,
)


def _html() -> str:
    """The served markup with HTML comments removed (one of them names the
    forbidden tags in prose, and another says "this section")."""
    return re.sub(r"<!--.*?-->", "", INDEX.read_text(encoding="utf-8"), flags=re.S)


def _sections() -> list[str]:
    """The sections of the MARKET pane (UI-3): the pair region lives there, first.

    Open positions and what the bot is looking at stay in ONE region, side by
    side, because the operator asked for exactly that (UI-7); the tabs moved the
    region to the Market pane, they did not split it. Home carries its own
    compact current-trades table from the same /api/positions read.
    """
    pane = _html().split('<div class="pane" id="pane-market"', 1)[1].split(
        '<div class="pane" id="pane-learning"', 1)[0]
    return ["<section" + part for part in pane.split("<section")[1:]]


def test_open_positions_and_what_it_is_looking_at_sat_six_thousand_pixels_apart():
    sections = _sections()
    pair = [s for s in sections if 'id="positions"' in s]
    assert len(pair) == 1, "the positions table is drawn in more than one place"
    region = pair[0]
    assert 'id="potential"' in region, (
        "open positions and what it is looking at are not in one region")
    # The first section of the Market pane (UI-3; it was the second section of
    # the old single page, directly after the float, which now heads Home).
    assert sections[0] is region, (
        "the pair region is not the first section of the Market pane")
    home = _html().split('<div class="pane" id="pane-home"', 1)[1].split(
        '<div class="pane" id="pane-trades"', 1)[0]
    assert 'id="ddkv"' in home and 'id="homepos"' in home, (
        "the float and the current trades are no longer on Home")
    # Two distinct scroll containers, one per table.
    for scroll_id, tbody in (("positions-scroll", "positions"),
                             ("potential-scroll", "potential")):
        m = re.search(rf'<div class="scroll[^"]*" id="{scroll_id}">(.*?)</div>',
                      region, re.S)
        assert m, f"no .scroll container #{scroll_id}"
        assert f'id="{tbody}"' in m.group(1), (
            f"#{tbody} does not sit inside #{scroll_id}")
    css = re.search(r"<style>(.*?)</style>", INDEX.read_text(encoding="utf-8"),
                    re.S).group(1)
    compact = re.sub(r"\s+", "", css)
    # `minmax(0,1fr)` in BOTH grid rules, never a bare `1fr`: a bare track has
    # an automatic minimum of its content, and a 697px table pushed the page to
    # 734px wide at a 390px viewport.
    assert compact.count("grid-template-columns:minmax(0,1fr)minmax(0,1fr)") == 1
    # Stacked BELOW 1100 px, so the inclusive query is 1099px (the browser test
    # measures 1099 stacked and 1100 side by side).
    assert re.search(r"@media\(max-width:1099px\)\{\.pair\{"
                     r"grid-template-columns:minmax\(0,1fr\)\}", compact)
    assert ".pair>div{min-width:0}" in compact
    assert re.search(r"\.scrollthead\s*th\{position:sticky;top:0", compact)
    assert re.search(r"\.stickth:first-child,\.sticktd:first-child\{"
                     r"position:sticky;left:0", compact)


def test_a_failed_positions_read_was_drawn_as_no_open_positions(tmp_path):
    routes = {"/api/status": status(), "/api/account": account(),
              "/api/market": market(), "/api/potential": potential([])}
    out = run(tmp_path, routes,
              "{pos:__els['positions'].innerHTML, tag:__els['t-pos'].textContent,"
              " pot:__els['potential'].innerHTML}")
    assert "did not answer" in out["pos"]
    assert "nothing open" not in out["pos"].lower(), (
        "a failed positions read was drawn as an empty book")
    assert out["tag"] == "no reading"
    # And the same for a candidates read that did not answer.
    routes = {"/api/status": status(), "/api/account": account(),
              "/api/positions": [], "/api/market": market()}
    out = run(tmp_path, routes,
              "{pot:__els['potential'].innerHTML, tag:__els['t-pot'].textContent}")
    assert "did not answer" in out["pot"]
    assert "nothing is under consideration" not in out["pot"]
    assert out["tag"] == "no reading"


def test_a_positions_failure_did_not_hide_the_candidates_or_the_held_rows(tmp_path):
    """Counter-case (a): positions fail, candidates answer. The right column
    renders, and the HELD rows are shown THERE (with the reason), because hiding
    them from both columns would leave the operator no view of what is held."""
    rows = [potential_row("TSLA261002P00335000", state="HELD"),
            potential_row("TSLA261009C00360000", state="WAITING")]
    routes = {"/api/status": status(), "/api/account": account(),
              "/api/market": market(),
              "/api/potential": potential(rows, counts={"HELD": 1, "WAITING": 1})}
    out = run(tmp_path, routes,
              "{pos:__els['positions'].innerHTML, pot:__els['potential'].innerHTML}")
    assert "did not answer" in out["pos"] and "nothing open" not in out["pos"].lower()
    assert out["pot"].count("<tr") == 2, "the candidate rows were not both drawn"
    assert "shown here because Open positions did not answer" in out["pot"]


def test_an_empty_book_and_an_unpublished_book_are_different_sentences(tmp_path):
    base = {"/api/status": status(), "/api/market": market(),
            "/api/positions": [], "/api/potential": potential([])}
    empty = run(tmp_path, {**base, "/api/account": account()},
                "__els['positions'].innerHTML")
    unpublished = run(tmp_path, {**base, "/api/account": {"available": False}},
                      "__els['positions'].innerHTML")
    assert "Nothing is open right now." in empty
    assert "nothing is published to this page yet" in unpublished
    assert "Nothing is open right now." not in unpublished


def test_a_held_contract_was_listed_twice_side_by_side(tmp_path):
    held = "TSLA261002P00335000"
    rows = [potential_row(held, state="HELD"),
            potential_row("TSLA261009C00360000", state="WAITING")]
    routes = {"/api/status": status(), "/api/account": account(open_positions=1),
              "/api/market": market(), "/api/positions": [position(held)],
              "/api/potential": potential(rows, counts={"HELD": 1, "WAITING": 1})}
    out = run(tmp_path, routes,
              "{pot:__els['potential'].innerHTML, pos:__els['positions'].innerHTML,"
              " tag:__els['t-pot'].textContent}")
    assert out["pot"].count("<tr") == 1, "the held contract is listed on the right too"
    assert "bs-HELD" not in out["pot"]
    assert "bs-HELD" in out["pos"], "the held contract is missing from its home"
    assert "1 held (listed under Open positions)" in out["tag"]
    # And it is present again when /api/positions did not answer (see the test
    # above): hiding it is only right while the left column can show it.


def test_the_pair_caption_said_current_over_a_seventy_minute_old_book(tmp_path):
    """Revision 1 built the caption from the loop's clock alone: the check was
    56 s old and the caption read as current over a chain 71 minutes old and past
    the bot's own limit."""
    now = dt.datetime(2026, 9, 28, 17, 0, 10, tzinfo=ET)
    cycle_at = (now - dt.timedelta(seconds=56)).isoformat()
    chain_ts = dt.datetime(2026, 9, 28, 15, 59, 59, tzinfo=ET).astimezone(
        dt.UTC).isoformat()
    st = {"view": {"cycle_at": cycle_at, "snapshot_is_current": True},
          "session": {"open": "2026-09-28T09:30:00-04:00",
                      "close": "2026-09-28T16:00:00-04:00"}}
    stale = {"available": True, "stale": True, "age_at_least_s": 4261,
             "age_is_measured": True, "snapshot_ts": chain_ts}
    fresh = {"available": True, "stale": False, "age_at_least_s": 4,
             "age_is_measured": True,
             "snapshot_ts": (now - dt.timedelta(seconds=4)).isoformat()}
    out = run_page(
        f"const n=Date.parse({js(now.isoformat())});"
        f"__out={{stale:pairCaption({js(st)},{js(stale)},null,n,60),"
        f"fresh:pairCaption({js(st)},{js(fresh)},null,n,60)}};",
        tmp_path=tmp_path)
    assert out["stale"]["cls"] == "dead"
    assert "NOT current" in out["stale"]["text"]
    assert "15:59:59 ET" in out["stale"]["text"], "the chain's own time is not named"
    assert "the market closed at 16:00" in out["stale"]["text"]
    assert out["fresh"]["cls"] == "" and "NOT current" not in out["fresh"]["text"]
    assert "read-only" in out["fresh"]["text"]


def test_the_two_columns_came_from_two_checks_and_the_caption_said_one(tmp_path):
    now = dt.datetime(2026, 9, 28, 12, 31, 20, tzinfo=ET)
    st = {"view": {"cycle_at": (now - dt.timedelta(seconds=10)).isoformat(),
                   "snapshot_is_current": True}}
    mk = {"available": True, "stale": False, "age_at_least_s": 4,
          "age_is_measured": True,
          "snapshot_ts": (now - dt.timedelta(seconds=14)).isoformat()}
    same = {"cycle_at": st["view"]["cycle_at"]}
    other = {"cycle_at": (now - dt.timedelta(seconds=70)).isoformat()}
    out = run_page(
        f"const n=Date.parse({js(now.isoformat())});"
        f"__out={{same:pairCaption({js(st)},{js(mk)},{js(same)},n,60),"
        f"other:pairCaption({js(st)},{js(mk)},{js(other)},n,60)}};",
        tmp_path=tmp_path)
    assert out["same"]["cls"] == ""
    assert out["other"]["cls"] == "warn"
    assert "different checks" in out["other"]["text"]


def test_the_caption_says_so_when_the_bot_has_stopped_checking_or_prices_are_carried(
        tmp_path):
    now = dt.datetime(2026, 9, 28, 12, 31, 20, tzinfo=ET)
    mk = {"available": True, "stale": False, "age_at_least_s": 4,
          "age_is_measured": True, "snapshot_ts": now.isoformat()}
    quiet = {"view": {"cycle_at": (now - dt.timedelta(minutes=4)).isoformat(),
                      "snapshot_is_current": True}}
    carried = {"view": {"cycle_at": (now - dt.timedelta(seconds=5)).isoformat(),
                        "snapshot_is_current": False}}
    out = run_page(
        f"const n=Date.parse({js(now.isoformat())});"
        f"__out={{quiet:pairCaption({js(quiet)},{js(mk)},null,n,60),"
        f"carried:pairCaption({js(carried)},{js(mk)},null,n,60),"
        f"nomarket:pairCaption({js(carried)},null,null,n,60),"
        f"nostatus:pairCaption(null,{js(mk)},null,n,60)}};",
        tmp_path=tmp_path)
    assert out["quiet"]["cls"] == "warn"
    assert "has not checked for 4 min" in out["quiet"]["text"]
    assert out["carried"]["cls"] == "warn"
    assert "prices not refreshed at the last check" in out["carried"]["text"]
    assert "/api/market did not answer" in out["nomarket"]["text"]
    assert out["nomarket"]["cls"] == "warn"
    assert "bot check time: no reading" in out["nostatus"]["text"]
    assert out["nostatus"]["cls"] == "warn"


def test_a_position_expiring_today_read_one_day_left_before_the_open(snapshot):
    """Counter-case (d). At 08:00 ET on the expiry day, with the chain from
    15:59:59 the day before, the exit rule's own count is ZERO days left (it
    closes a same-day expiry by 15:30). Counting from the chain's date said 1."""
    occ = "TSLA261002P00335000"
    book_ts = dt.datetime(2026, 10, 1, 15, 59, 59, tzinfo=ET)
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=0.95, fees=0.02,
                       filled_at=dt.datetime(2026, 10, 1, 10, 0, tzinfo=ET),
                       spread_at_fill=0.07))
    st = DashboardState(config={"symbol": "TSLA", "capital": 1000.0},
                        portfolio=pf,
                        snapshot=dataclasses.replace(snapshot, snapshot_ts=book_ts))
    # The client is built OUTSIDE the frozen clock: freezegun and pydantic's
    # first lazy import collide (a metaclass conflict) if the app is first
    # touched inside it.
    client = TestClient(create_app(st))
    with freeze_time("2026-10-02 12:00:00"):            # 08:00 ET
        rows = client.get("/api/positions").json()
    assert rows[0]["dte"] == 0, (
        f"dte counted from the chain's date, not the wall clock: {rows[0]['dte']}")
    with freeze_time("2026-10-01 14:00:00"):            # 10:00 ET the day before
        rows = client.get("/api/positions").json()
    assert rows[0]["dte"] == 1


def test_a_position_that_will_not_parse_carries_no_dte_and_does_not_raise():
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(Fill(occ_symbol="NOTANOPTION", quantity=1, price=1.0, fees=0.0,
                       filled_at=dt.datetime(2026, 10, 1, 10, 0, tzinfo=ET),
                       spread_at_fill=0.05))
    st = DashboardState(config={"symbol": "TSLA", "capital": 1000.0}, portfolio=pf)
    rows = TestClient(create_app(st)).get("/api/positions").json()
    assert rows[0]["dte"] is None


def test_the_page_says_expires_today_at_dte_zero_and_expired_below(tmp_path):
    routes = {"/api/status": status(), "/api/account": account(open_positions=2),
              "/api/market": market(),
              "/api/positions": [position("TSLA261002P00335000", dte=0),
                                 position("TSLA260925P00335000", dte=-1)],
              "/api/potential": potential([])}
    html = run(tmp_path, routes, "__els['positions'].innerHTML")
    assert "expires today" in html
    assert "expired" in html
    assert "$335 put" in html and "10/02" in html
    # The full OCC symbol stays available: it is what is typed at the venue.
    assert "TSLA261002P00335000" in html


def test_a_mark_age_was_served_and_never_drawn(tmp_path):
    held = "TSLA261002P00335000"
    freshness = {"available": True, "marks": [
        {"occ_symbol": held, "recorded": 0.95, "corrected": 0.95,
         "basis": "recorded", "shift": 0.0, "effective_age_s": 5734.0,
         "divergence_dollars": 0.0}]}
    routes = {"/api/status": status(), "/api/account": account(open_positions=1),
              "/api/market": market(), "/api/positions": [position(held)],
              "/api/freshness": freshness, "/api/potential": potential([])}
    html = run(tmp_path, routes, "__els['positions'].innerHTML")
    assert "1 h 35 min old" in html, "the mark's age never reached the Now cell"
    assert "recorded mid" in html
    routes["/api/freshness"] = {"available": True, "marks": []}
    html = run(tmp_path, routes, "__els['positions'].innerHTML")
    assert "no mark detail served" in html


def test_showing_sixty_of_eighty_five_counted_rows_nobody_could_see(tmp_path):
    """10 rows served of a total of 12, three of them HELD: the tag says how many
    of the listable nine are actually drawn, and the page asks for the depth."""
    rows = ([potential_row(f"TSLA2610091{i:02d}", state="HELD") for i in range(3)]
            + [potential_row(f"TSLA2610092{i:02d}", state="WAITING")
               for i in range(7)])
    pot = potential(rows, counts={"HELD": 3, "WAITING": 9})
    pot["total"] = 12
    routes = {"/api/status": status(), "/api/account": account(open_positions=3),
              "/api/market": market(), "/api/positions": [position()],
              "/api/potential": pot}
    out = run(tmp_path, routes,
              "{tag:__els['t-pot'].textContent, seen:Object.keys(__fetches)}")
    assert "showing 7 of 9" in out["tag"]
    # The request itself carries the depth (the harness counts by path).
    src = INDEX.read_text(encoding="utf-8")
    assert 'get("/api/potential?limit=400")' in src


def test_the_webull_trades_table_grew_seven_thousand_pixels_tall():
    html = _html()
    at = html.index('id="webulltrades"')
    scroll = html.rfind('<div class="scroll', 0, at)
    assert scroll != -1, "the Webull trades table has no scroll area"
    assert "</div>" not in html[scroll:at], (
        "the Webull trades table is outside the scroll container")
    assert re.search(r'<div class="scroll" style="max-height:360px', html[scroll:at + 20])
