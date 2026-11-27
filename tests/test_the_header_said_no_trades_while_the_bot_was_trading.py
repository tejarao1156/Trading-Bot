"""The header chip said "open · no trades" all through the session (UI-7).

DASH-1: `c-ext` printed `${q.session} · no trades` whenever the vendor sent no
extended-hours print -- which is every regular-session minute, because the
vendor's overnight flag never drops. The operator read it as "the bot has no
trades". It was also FALSE overnight: TSLA trades on Blue Ocean ATS; this
vendor simply does not quote it.

DASH-2: nothing in the header counted open positions, and the day chip read
"day -" until the first sale, as it did from 09:47 to 11:47 ET while one to
three contracts were open.
"""
import json
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import script_code, script_source
from tests.ui7_support import account, run, status


def _chip(payload: dict) -> dict:
    """Run the served `renderQuote`, lifted with exactly `$` and `ago`, against a
    bare fake element. It is lifted this way by three other tests, so it must
    stay self-contained and take ONE argument."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    src = script_source()
    fn = re.search(r"function renderQuote\(.*?\n\}", src, re.S)
    assert fn, "renderQuote is gone from the page"
    ago = re.search(r"^const ago=.*$", src, re.M)
    prog = f"""
const els = {{"c-ext": {{textContent:"", className:"", title:""}}}};
const $ = (id) => els[id];
{ago.group(0)}
{fn.group(0)}
renderQuote({json.dumps(payload)});
console.log(JSON.stringify(els["c-ext"]));
"""
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_extended_hours_chip_never_says_no_trades_in_the_regular_session():
    in_session = {"available": True, "session": "open", "extended": None,
                  "close": 362.39, "regular_session_now": True}
    out = _chip(in_session)
    assert out.get("hidden") is True, "the chip is showing during the regular session"

    # A lingering print does not bring it back: the vendor's flag never drops.
    out = _chip({**in_session, "session": "After-hours", "extended": 357.2,
                 "extended_change": 0.1, "extended_change_pct": 0.03,
                 "age_s": 30, "is_stale": False})
    assert out.get("hidden") is True

    # After the close, with no print: it says "no quote" and does not put the
    # close on its face.
    out = _chip({**in_session, "regular_session_now": False})
    assert out["hidden"] is False
    assert "no quote" in out["textContent"]
    assert "362.39" not in out["textContent"]
    assert "no trades" not in out["textContent"]

    # A process that does not serve the flag is never hidden.
    without = {k: v for k, v in in_session.items() if k != "regular_session_now"}
    assert _chip(without)["hidden"] is False

    # After the close, with a print: named by the session, not by the vendor.
    out = _chip({**in_session, "regular_session_now": False,
                 "session": "After-hours", "extended": 357.57,
                 "extended_change": 0.1, "extended_change_pct": 0.03,
                 "age_s": 30, "is_stale": False})
    assert out["textContent"].startswith("after-hours $357.57")

    # Not answered: said, never hidden.
    out = _chip({"available": False})
    assert out["hidden"] is False and "no reading" in out["textContent"]

    # The literal is gone from renderQuote's OWN code -- not the whole script:
    # renderTrades' ledger-unavailable branch legitimately says `not "no
    # trades"`, and that survives comment stripping.
    body = re.search(r"function renderQuote\(.*?\n\}", script_code(), re.S).group(0)
    assert "no trades" not in body


def _quote_state(*, market_open: bool | None):
    """A dashboard whose published check says `market_open`, and whose quote
    is whatever the vendor sent."""
    import datetime as dt
    from types import SimpleNamespace

    from tbot.engine import CycleResult
    from tbot.market_calendar import ET
    from tbot.ops.health import Level

    st = DashboardState(config={"symbol": "TSLA"})
    st.quote = SimpleNamespace(as_dict=lambda: {
        "symbol": "TSLA", "close": 362.39, "session": "open", "extended": None})
    if market_open is not None:
        st.record_cycle(CycleResult(at=dt.datetime(2026, 9, 28, 12, 0, tzinfo=ET),
                                    level=Level.L4_FULL, market_open=market_open))
    return st


def test_the_session_flag_came_from_the_last_check_not_the_calendar():
    """`regular_session_now` is the EXCHANGE CALENDAR's, per request. A loop that
    died at 15:59 would keep a last-check flag true all evening and the chip
    hidden with it."""
    client = TestClient(create_app(_quote_state(market_open=True)))
    client.get("/api/quote")                    # warm every lazy import
    for when, expected in (
            ("2026-09-28 16:00:00", True),      # 12:00 ET on a trading day
            ("2026-09-28 21:00:00", False),     # 17:00 ET, after the close
            ("2026-09-28 12:30:00", False),     # 08:30 ET, before the open
            ("2026-07-03 16:00:00", False),     # 12:00 ET, a full closure
            ("2026-11-27 18:30:00", False),     # 13:30 ET, the 13:00 close
            ("2026-11-27 16:30:00", True),      # 11:30 ET the same day
    ):
        with freeze_time(when):
            body = client.get("/api/quote").json()
        assert body["regular_session_now"] is expected, (when, body)

    # And it does not move with the published check's own flag.
    for flag in (True, False, None):
        c = TestClient(create_app(_quote_state(market_open=flag)))
        with freeze_time("2026-09-28 21:00:00"):
            assert c.get("/api/quote").json()["regular_session_now"] is False
        with freeze_time("2026-09-28 16:00:00"):
            assert c.get("/api/quote").json()["regular_session_now"] is True


# ---------------------------------------------------------------- DASH-2
def test_header_counts_open_positions_before_the_first_trade_closes(tmp_path):
    routes = {"/api/status": status(),
              "/api/account": account(open_positions=2),
              "/api/pnl": {"available": True, "sample_floor": 30, "by_day": [],
                           "today": {"trades": 0, "net": None, "tier": None,
                                     "tiers": [], "held_apart": []},
                           "week": {"trades": 0, "net": None, "tier": None,
                                    "tiers": [], "held_apart": []},
                           "all_time": {"trades": 0, "net": None, "tier": None,
                                        "tiers": [], "held_apart": []}}}
    out = run(tmp_path, routes,
              "{open:__els['c-open'].textContent, cls:__els['c-open'].className,"
              " day:__els['c-pnl-day'].textContent}")
    assert "2" in out["open"] and out["open"].startswith("open positions")
    # layout C, step 7 (his answer 8: grey is normal): the held chip is grey, not the accent colour; amber says a lot has no price
    assert "held" not in out["cls"] and "warn" not in out["cls"] and "dead" not in out["cls"], "the held chip is not grey"
    assert "none closed" in out["day"]
    assert "—" not in out["day"] and "day -" not in out["day"]

    # The account read failing is "no reading", and NEVER "0".
    routes.pop("/api/account")
    out = run(tmp_path, routes,
              "{open:__els['c-open'].textContent, cls:__els['c-open'].className}")
    assert "no reading" in out["open"]
    assert "0" not in out["open"]
    assert "dead" in out["cls"]

    # Unpublished is its own state, and unpriced positions turn it amber.
    out = run(tmp_path, {**routes, "/api/account": {"available": False}},
              "__els['c-open'].textContent")
    assert "not published yet" in out
    out = run(tmp_path, {**routes, "/api/account": account(
        open_positions=2, unpriceable=["TSLA261002P00335000"])},
        "{t:__els['c-open'].textContent, c:__els['c-open'].className}")
    assert "2 · 1 no price" in out["t"] and "warn" in out["c"]
    out = run(tmp_path, {**routes, "/api/account": account(open_positions=0)},
              "__els['c-open'].textContent")
    assert out == "open positions: none"


def test_a_simulated_only_week_hid_its_tier(tmp_path):
    window = {"trades": 1, "net": -65.08, "tier": "simulated",
              "tiers": [{"tier": "simulated", "venues": ["simulator"], "trades": 1,
                         "net": -65.08}],
              "held_apart": [], "book_total": {"net": -65.08, "tiers": 1}}
    empty = {"trades": 0, "net": None, "tier": None, "tiers": [], "held_apart": []}
    pnl = {"available": True, "sample_floor": 30, "by_day": [], "today": empty,
           "week": window, "all_time": window}
    # layout C, group 1: the week is a cell of the money line (the header keeps one money chip, today's)
    out = run(tmp_path, {"/api/status": status(), "/api/pnl": pnl},
              "String(__els['home-today'].innerHTML)")
    week = out[out.index("This week"):out.index("All time")]
    assert "(simulated tier)" in week and "1 trade" in week, "a simulator-only week wore the real-venue face"

    # The real-venue tier is the ONE tier whose word is left off the face.
    real = {"trades": 6, "net": -31.72, "tier": "recorded",
            "tiers": [{"tier": "recorded", "venues": ["webull"], "trades": 6,
                       "net": -31.72}],
            "held_apart": [], "book_total": {"net": -31.72, "tiers": 1}}
    out = run(tmp_path, {"/api/status": status(), "/api/pnl": {**pnl, "today": real}},
              "{t:__els['c-pnl-day'].textContent, title:__els['c-pnl-day'].title}")
    # MONEY-FIGURES (25 Nov 2026, INV-11): the face is the base text (a longer face wrapped the header to three rows); the title
    # says the SE was not served (this payload is an older server's).
    assert out["t"] == "today: 6 closed -$31.72"
    assert "SE not served" in out["title"]
    assert "6 recorded round trips at webull" in out["title"]

    # No single-tier headline: a count, and NEVER a sum.
    mixed = {"trades": 0, "net": None, "tier": None,
             "tiers": [{"tier": "simulated", "venues": ["simulator"], "trades": 2,
                        "net": 10.0},
                       {"tier": "mixed", "venues": ["webull->simulator"],
                        "trades": 1, "net": 5.0}],
             "held_apart": ["mixed", "simulated"]}
    # layout C, group 1: the week is a cell of the money line; it says "no single total" and the count, and never a sum
    out = run(tmp_path, {"/api/status": status(), "/api/pnl": {**pnl, "week": mixed}},
              "String(__els['home-today'].innerHTML)")
    week = out[out.index("This week"):out.index("All time")]
    assert "no single total" in week and "3 closed trades across tiers that are never added into one number" in week, week
    assert "$" not in week, "a week with no single-tier headline was drawn with a dollar figure"


def test_a_failed_pnl_read_left_yesterdays_days_table_up(tmp_path):
    real = {"trades": 6, "net": -31.72, "tier": "recorded",
            "tiers": [{"tier": "recorded", "venues": ["webull"], "trades": 6,
                       "net": -31.72}], "held_apart": []}
    good = {"available": True, "sample_floor": 30, "today": real, "week": real,
            "all_time": real, "orphan_orders": [],
            "by_day": [{"day": "2026-09-28", "trades": 6, "wins": 2, "gross": -28.0,
                        "fees": 3.72, "net": -31.72, "tier": "recorded",
                        "tiers": ["recorded"]}]}
    out = run_page(f"""
renderPnl({js(good)});
const first=__els['days'].innerHTML;
renderPnl(null);
renderHomeFigures({{pl:null, pos:[]}});
__out={{first:first, days:__els['days'].innerHTML, day:__els['c-pnl-day'].textContent,
        home:String(__els['home-today'].innerHTML),
        note:__els['daysnote'].textContent, orph:__els['daysorphans'].innerHTML}};
""", tmp_path=tmp_path)
    assert "2026-09-28" in out["first"]
    assert "2026-09-28" not in out["days"], "yesterday's table stayed on screen"
    assert "did not answer" in out["days"]
    assert "no reading" in out["day"]
    assert out["home"].count("no reading") >= 3, "a window of the money line that did not answer was drawn as something else"
    assert out["note"] == "" and out["orph"] == ""
