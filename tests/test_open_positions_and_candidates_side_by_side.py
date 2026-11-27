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
    """The sections of the always-visible block (UI-8 step 1, 2026-11-05: the pair region's "open positions" half folded into Paper
    Trading when the Market tab was cut down to just that; "what it is looking at" did not survive the fold -- see
    test_what_it_is_looking_at_no_longer_sits_beside_open_positions below).

    LAYOUT C, group 1 (26 Nov 2026, step 3): the Paper Trading pane is gone and the block of what needs you now is the main column,
    `<main class="content">`: Open positions, the standing-sell head and the money line."""
    pane = _html().split('<main class="content">', 1)[1].split("</main>", 1)[0]
    return ["<section" + part for part in pane.split("<section")[1:]]


def test_what_it_is_looking_at_no_longer_sits_beside_open_positions():
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the Market tab down
    to just "open positions", folded into Paper Trading (plan section 5: the contract-table
    detail, including the candidate/potential column this file's tests were named after,
    "belongs in the weeds, not the main view"). This replaces
    test_open_positions_and_what_it_is_looking_at_sat_six_thousand_pixels_apart, which asserted
    the two were in ONE region, side by side -- there is only one of them now."""
    sections = _sections()
    pair = [s for s in sections if 'id="positions"' in s]
    assert len(pair) == 1, "the positions table is drawn in more than one place"
    region = pair[0]
    assert 'id="potential"' not in region, "the candidates column should be gone"
    assert 'id="potential"' not in _html(), "the candidates column's markup should be gone entirely"
    assert 'class="pair"' not in _html(), "the two-column side-by-side wrapper should be gone"
    # Open positions leads the main column (layout C, step 3), above the money line. The float moved to the section "Money and risk"
    # (the always-visible block holds what needs you now and nothing else), and the old "current trades" mini table (`homepos`) went
    # because Open positions already is that table, now first on the page.
    assert region in sections, "the open-positions section is not in the main column"
    assert sections.index(region) == 0, "Open positions is not the first section of the main column"
    assert 'id="home-today"' in "".join(sections), "the money line left the main column"
    assert 'id="ddkv"' in _html().split('id="sec-money"', 1)[1].split('id="sec-why"', 1)[0], "the float left the section Money and risk"
    assert 'id="homepos"' not in _html(), "the old current-trades mini table is back beside Open positions"
    # One scroll container, for the one table that is left.
    m = re.search(r'<div class="scroll[^"]*" id="positions-scroll">(.*?)</div>', region, re.S)
    assert m, "no .scroll container #positions-scroll"
    assert 'id="positions"' in m.group(1), "#positions does not sit inside #positions-scroll"
    css = re.search(r"<style>(.*?)</style>", INDEX.read_text(encoding="utf-8"),
                    re.S).group(1)
    compact = re.sub(r"\s+", "", css)
    assert re.search(r"\.scrollthead\s*th\{position:sticky;top:0", compact)
    assert re.search(r"\.stickth:first-child,\.sticktd:first-child\{"
                     r"position:sticky;left:0", compact)


def test_a_failed_positions_read_was_drawn_as_no_open_positions(tmp_path):
    """UI-8 step 1 (2026-11-05) cut the candidates column (`renderPotential` is no longer
    called from `paint()`; `#potential` is never drawn into any more, by any read), so only the
    positions half of this test's original premise still applies."""
    routes = {"/api/status": status(), "/api/account": account(),
              "/api/market": market(), "/api/potential": potential([])}
    out = run(tmp_path, routes,
              "{pos:__els['positions'].innerHTML, tag:__els['t-pos'].textContent}")
    assert "did not answer" in out["pos"]
    assert "nothing open" not in out["pos"].lower(), (
        "a failed positions read was drawn as an empty book")
    assert out["tag"] == "no reading"


def test_the_candidates_column_and_its_held_row_exception_are_cut(tmp_path):
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the "what it is
    looking at" (candidates) column entirely -- the contract-table detail the plan (section 5)
    says "belongs in the weeds, not the main view". This replaces two tests that were about that
    column's own behaviour (a positions failure not hiding its candidates, and a held contract
    exception rule the column needed because it duplicated Open positions): `renderPotential`
    is left defined (it has its own direct unit tests, e.g.
    test_the_potential_box_states_what_it_did_not_list in test_dashboard_render.py) but
    `#potential` and `#t-pot` are never written to by a real refresh any more, whatever
    /api/positions or /api/potential answer."""
    rows = [potential_row("TSLA261002P00335000", state="HELD"),
            potential_row("TSLA261009C00360000", state="WAITING")]
    routes = {"/api/status": status(), "/api/account": account(open_positions=1),
              "/api/market": market(), "/api/positions": [position("TSLA261002P00335000")],
              "/api/potential": potential(rows, counts={"HELD": 1, "WAITING": 1})}
    out = run(tmp_path, routes,
              "{pot:__els['potential'].innerHTML, tag:__els['t-pot'].textContent,"
              " pos:__els['positions'].innerHTML}")
    assert out["pot"] == "" and out["tag"] == "", "nothing should draw into the cut column"
    assert "bs-HELD" in out["pos"], "the held contract still shows under Open positions"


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


def test_the_depth_request_survives_the_candidates_column_being_cut(tmp_path):
    """10 rows served of a total of 12, three of them HELD: the tag that used to say how many
    of the listable nine were actually drawn is gone with the candidates column it labelled
    (UI-8 step 1, 2026-11-05), but the request itself -- the harness counts by path -- still
    carries the depth, because `/api/potential` is still fetched unconditionally (other reads
    do not depend on this one specifically, but the dashboard's own "every route is fetched"
    guard, test_every_endpoint_the_api_serves_has_a_reader_in_the_page, does)."""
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
    assert out["tag"] == "", "nothing should draw into the cut column's tag"
    src = INDEX.read_text(encoding="utf-8")
    assert 'get("/api/data/potential?limit=400")' in src


def test_the_webull_trades_table_grew_seven_thousand_pixels_tall():
    html = _html()
    at = html.index('id="webulltrades"')
    scroll = html.rfind('<div class="scroll', 0, at)
    assert scroll != -1, "the Webull trades table has no scroll area"
    assert "</div>" not in html[scroll:at], (
        "the Webull trades table is outside the scroll container")
    assert re.search(r'<div class="scroll" style="max-height:360px', html[scroll:at + 20])
