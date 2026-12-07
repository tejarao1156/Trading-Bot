"""The all-trades route and its page (item 17, 18 Nov 2026), each test named after a mistake.

The route is `GET /api/all_trades` (also `/api/data/all_trades`); the page reads it ONCE, as
`D.atr`, and draws it twice: long_term on Paper Trading, every other strategy on
Shadow/Learning. The page's lock (`tests/test_no_control_exists_anywhere_on_the_page.py`) and its
escaping scan (`tests/test_dashboard_render.py`) cover the new script text; these tests check that
the numbers on the wire reach the page, and that the read-only rules hold.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.storage.db import connect, migrate
from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL
from tbot.web import api as web_api
from tbot.web import trades_view
from tbot.web.api import DashboardState, create_app
from tests.all_trades_support import BASE, CLOSE, bar, occ, predict, read_only, trip
from tests.offline_support import load_tolerant_timeout
from tests.test_dashboard_render import INDEX, script_source
from tests.test_no_control_exists_anywhere_on_the_page import PAGE, violations
from tests.ui7_routes import all_trades_payload, in_session_routes

DAY = "2026-11-18"
CFG = {"symbol": "TSLA", "capital": 1000.0, "shadow_confidence_refusal_max_rows_per_day": 100,
       "macd_rsi_first_signal_min": 5.0, "macd_rsi_last_signal_min": 330.0}


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    yield conn, path
    conn.close()


def _client(conn, **state_kwargs):
    state = DashboardState(config=dict(CFG), conn=conn, **state_kwargs)
    client = TestClient(create_app(state))
    return state, client


def _seed(conn):
    """One row from every source, each with an OCC that names it."""
    predict(conn, at=BASE, occ=occ(401), signal="macd_rsi")                                   # shadow
    predict(conn, at=BASE, occ=occ(402), signal=CONFIDENCE_REFUSAL_SIGNAL, risk_allowed=False,
            rule="CONFIDENCE_BELOW_THRESHOLD", resolution="LOSS", pnl=-22.5)                   # what-if
    predict(conn, at=BASE, occ=occ(403), signal="long_term", risk_allowed=False, rule="R7",
            resolution="LOSS", pnl=-18.0)                                                     # lt what-if
    bar(conn, day=DAY, bar_ts="2026-11-18T15:30:00+00:00", outcome="no-contract",
        occ_symbol=occ(404))                                                                  # blocked


PAPER_TRIP = trip(occ_symbol=occ(405), closed=BASE + dt.timedelta(hours=3))                    # paper


# ------------------------------------------------------------------------------- the route

def test_no_ledger_was_an_error_and_not_an_unavailable_answer():
    state = DashboardState(config=dict(CFG))
    client = TestClient(create_app(state))
    for path in ("/api/all_trades", "/api/data/all_trades"):
        response = client.get(path)
        assert response.status_code == 200, path
        body = response.json()
        assert body["available"] is False and body["days"] == [] and body["note"], path


def test_the_route_is_read_only_bounded_and_answers_at_both_paths(ledger):
    conn, _ = ledger
    _seed(conn)
    _state, client = _client(conn)
    before = conn.execute("SELECT (SELECT count(*) FROM shadow_prediction), "
                          "(SELECT count(*) FROM long_term_prediction), "
                          "(SELECT count(*) FROM macd_rsi_bar)").fetchone()[:]
    with freeze_time(CLOSE.astimezone(dt.UTC)):
        old = client.get("/api/all_trades?days=1")
        new = client.get("/api/data/all_trades?days=1")
        assert old.status_code == new.status_code == 200
        assert old.json() == new.json()
        assert client.get("/api/all_trades?days=0").status_code == 422
        assert client.get("/api/all_trades?days=11").status_code == 422
        assert client.post("/api/all_trades").status_code in (404, 405)
    after = conn.execute("SELECT (SELECT count(*) FROM shadow_prediction), "
                         "(SELECT count(*) FROM long_term_prediction), "
                         "(SELECT count(*) FROM macd_rsi_bar)").fetchone()[:]
    assert tuple(before) == tuple(after)


def test_the_paper_trips_were_read_inside_the_read_only_block(ledger, monkeypatch):
    """`read_round_trips` takes `write_lock()`. Inside `_ro_read` it holds the dashboard's private
    lock while it waits for the trading loop, and every other panel queues behind it."""
    conn, _ = ledger
    _seed(conn)
    state, client = _client(conn)
    seen = {}

    def fake(connection):
        seen["held"] = state._ro_lock.locked()
        seen["conn"] = connection
        return [PAPER_TRIP], []

    monkeypatch.setattr(web_api, "read_round_trips", fake)
    with freeze_time(CLOSE.astimezone(dt.UTC)):
        body = client.get("/api/all_trades?days=1").json()
    assert seen["held"] is False, "the paper trips were read while the private lock was held"
    assert seen["conn"] is state.conn, "and on the shared connection, as /api/trades reads it"
    paper = next(x for x in body["days"][0]["strategies"]
                 if x["name"] == "long_term")["kinds"]["paper"]
    assert paper["counts"]["rows"] == 1 and paper["rows"][0]["contract"] == occ(405)


def test_an_unreadable_ledger_showed_zero_paper_trades(ledger, monkeypatch):
    conn, _ = ledger
    _seed(conn)
    _state, client = _client(conn)
    monkeypatch.setattr(web_api, "read_round_trips", lambda connection: None)
    with freeze_time(CLOSE.astimezone(dt.UTC)):
        body = client.get("/api/all_trades?days=1").json()
    assert body["available"] is True
    for strategy in body["days"][0]["strategies"]:
        paper = strategy["kinds"]["paper"]
        assert paper["ok"] is False and paper["counts"] is None and paper["rows"] == []
    assert body["sources"][-1]["table"] == "fill" and body["sources"][-1]["ok"] is False


def test_the_cycle_age_is_computed_per_request_and_a_stalled_loop_is_stale(ledger):
    conn, _ = ledger
    _state, client = _client(conn)
    with freeze_time(CLOSE.astimezone(dt.UTC)):
        body = client.get("/api/all_trades?days=1").json()
    assert body["cycle"]["at"] is None and body["cycle"]["stale"] is True, (
        "no published cycle is not a fresh one")
    assert body["cycle"]["cycle_seconds"] == 60.0


def test_the_fixture_the_browser_tests_serve_has_the_real_shape(ledger):
    """`tests/ui7_routes.all_trades_payload` stands in for the route in every real-browser test.
    If its keys drift from what the route serves, those tests pass on a page nobody gets."""
    conn, _ = ledger
    _seed(conn)
    _state, client = _client(conn)
    with freeze_time(CLOSE.astimezone(dt.UTC)):
        real = client.get("/api/all_trades?days=1").json()
    fake = all_trades_payload()
    assert set(fake) == set(real)
    assert set(fake["days"][0]) == set(real["days"][0])
    for key in ("ceilings", "desk", "refusals"):
        real_value, fake_value = real["days"][0][key], fake["days"][0][key]
        if isinstance(real_value, list):
            assert set(fake_value[0]) == set(real_value[0]), key
        else:
            assert set(fake_value) == set(real_value), key
    assert set(fake["degraded"]) == set(real["degraded"])
    assert set(fake["sources"][0]) == set(real["sources"][0])
    assert set(fake["cycle"]) == set(real["cycle"])
    real_s = {s["name"]: s for s in real["days"][0]["strategies"]}
    fake_s = {s["name"]: s for s in fake["days"][0]["strategies"]}
    real_row = real_s["opening_drive"]["kinds"]["what_if"]["rows"][0]
    fake_row = fake_s["opening_drive"]["kinds"]["what_if"]["rows"][0]
    assert set(fake_row) == set(real_row)
    for name in ("opening_drive", "long_term"):
        for kind, block in fake_s[name]["kinds"].items():
            assert set(block) <= set(real_s[name]["kinds"][kind]) | {"other_venue"}, (name, kind)
            assert set(block["counts"]) == set(real_s[name]["kinds"][kind]["counts"]), (name, kind)


# --------------------------------------------------------------------------------- the page

def _extract(src: str, names: list[str]) -> str:
    """Top-level helpers lifted from the served page, in order (functions and consts)."""
    parts = []
    for name in names:
        if name == "ET_PARTS":                       # a multi-line arrow function
            m = re.search(r"^const ET_PARTS=.*?\n\};\n", src, re.S | re.M)
        elif name == "AT_KIND_ORDER":                # a two-line array of pairs
            m = re.search(r"^const AT_KIND_ORDER=\[\[.*?\]\];", src, re.S | re.M)
        else:
            m = (re.search(rf"^function {name}\(.*?\n\}}\n", src, re.S | re.M)
                 or re.search(rf"^const {name}=.*$", src, re.M))
        assert m, f"{name} is not a top-level helper in the dashboard script"
        parts.append(m.group(0))
    return "\n".join(parts)


# MONEY-FIGURES (25 Nov 2026): atCountsLine draws each block's SE (or why it has none) through sumWords, which calls signed, seWhyShort and the
# constant SE_TOO_FEW_SESSIONS; the four are lifted with it.
PAGE_NAMES = ["ET_PARTS", "esc", "money", "pct", "n", "ago", "etStamp", "AT_KIND_ORDER", "atWord", "signed", "seWhyShort",
              "SE_TOO_FEW_SESSIONS", "sumWords", "atCountsLine", "atRowHtml", "atBlockHtml", "atPaperLots", "atStrangerHtml",
              "atStrategyHtml", "atDayHtml", "allTradesHtml"]


def _render(payload: dict, which: str | None = None) -> str:
    """``which`` is kept so older callers read; the page has one trades panel since the removal of 5 Dec 2026 (G1)."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served helpers cannot be run here")
    prog = (_extract(script_source(), PAGE_NAMES)
            + f"\nconst P={json.dumps(payload)};\n"
            + "console.log(JSON.stringify(allTradesHtml(P)));\n")
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=load_tolerant_timeout(60))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _seeded_payload(ledger):
    conn, path = ledger
    _seed(conn)
    ro = read_only(path)
    try:
        return trades_view.build(ro, [PAPER_TRIP], now=CLOSE, days=1, stale_cycles=3, config=CFG)
    finally:
        ro.close()


def test_d_at_stayed_the_refresh_clock():
    """`D.at` is a number: the header's clock and about 25 stamps read it. The trades read is
    `D.atr`, drawn into two panels, and nothing assigns `D.at` after the object is built."""
    src = script_source()
    assert len(re.findall(r"\bat:Date\.now\(\)", src)) == 1
    assert not re.search(r"\bD\.at\s*=(?!=)", src), "something assigned D.at"
    assert len(re.findall(r'D\.atr=await get\("/api/data/all_trades\?days=5"\)', src)) == 1
    assert len(re.findall(r'\bget\("/api/data/all_trades', src)) == 1, (
        "one read: two panels draw from it")


def test_the_trades_panel_was_blank_in_the_synthetic_session():
    """The real-browser tests serve `in_session_routes()`; the trades read must be one of them."""
    assert in_session_routes()["/api/all_trades"]["available"] is True


def test_a_trade_recorded_today_did_not_show_on_the_page(ledger):
    """One row per source is seeded. Since the removal of 5 Dec 2026 (G1) the page lists long_term alone: its real fill and its what-if.
    Another strategy's own pick, its what-if, its blocked bar and the confidence refusals are in the payload and not on the page."""
    page = _render(_seeded_payload(ledger))
    assert occ(405) in page and "Paper fills" in page               # the real fill
    assert occ(403) in page and "What-ifs" in page                  # its what-if
    assert occ(401) not in page and occ(402) not in page, "another strategy's rows were drawn"
    assert "no-contract" not in page and "Blocked signals" not in page and "Shadow trades" not in page
    assert "CONFIDENCE_BELOW_THRESHOLD" not in page
    assert "(today)" in page
    assert '<span class="pos">WIN</span>' in page and '<span class="neg">LOSS</span>' in page


def test_a_block_under_the_floor_showed_a_win_rate(ledger):
    """Below 30 independent trades the page says "insufficient" and draws no win rate."""
    payload = _seeded_payload(ledger)
    page = _render(payload)
    assert re.search(r"insufficient: \d+ of 30 independent", page)
    assert not re.search(r"win rate \d", page), "a win rate was drawn under the floor"
    measured = json.loads(json.dumps(payload))
    lt = next(s for s in measured["days"][0]["strategies"] if s["name"] == "long_term")
    lt["kinds"]["what_if"]["counts"].update({"verdict": "measured", "win_rate": 0.4, "independent_n": 31,
                                             "rows": 31})
    assert "win rate 40%" in _render(measured)


def test_a_hostile_string_in_the_record_reached_the_page_as_markup(ledger):
    """The record holds text this process did not author (a rule's detail, an outcome note). Every
    one of them goes through esc() before it becomes markup."""
    payload = _seeded_payload(ledger)
    evil = '<img src=x onerror="alert(1)">'
    day = payload["days"][0]
    twin = json.loads(json.dumps(next(x for x in day["strategies"] if x["name"] == "long_term")))
    twin["name"] = evil                       # a strategy name this process did not author, with real paper lots: the red line draws it
    day["strategies"].append(twin)
    for strategy in day["strategies"]:
        for block in strategy["kinds"].values():
            for row in block.get("rows") or []:
                row.update({"gate": evil, "contract": evil, "right": evil, "expiry": evil,
                            "side": evil})
    payload["sources"][0].update({"label": evil, "table": evil, "kind": evil, "ok": False,
                                  "note": evil})
    html = _render(payload)
    assert "<img" not in html and 'onerror="' not in html
    assert "&lt;img" in html
    assert "real lot" in html, "the stranger's red line was not drawn, so its name was not tested"


def test_a_lot_that_is_not_long_terms_was_drawn_like_any_other(ledger):
    """Only long_term may place a paper order. A name that is not long_term is listed ONLY when its paper block holds real lots, and it
    is drawn with a red line saying so (the removal of 5 Dec 2026, G1)."""
    payload = _seeded_payload(ledger)
    day = payload["days"][0]
    stranger = json.loads(json.dumps(next(x for x in day["strategies"] if x["name"] == "long_term")))
    stranger["name"] = "(unlabelled)"
    day["strategies"].append(stranger)
    page = _render(payload)
    assert "not tagged long_term:</b> (unlabelled)" in page and "Only long_term may place a paper order" in page
    assert '<div class="cap" style="color:var(--bad)"><b>' in page      # the red line, not a muted one
    # a strategy with NO paper lots is not listed at all
    quiet = json.loads(json.dumps(payload))
    for s in quiet["days"][0]["strategies"]:
        if s["name"] == "macd_rsi":
            assert atpaper(s) == 0
    assert ">macd_rsi</div>" not in _render(quiet)      # (the sources list below names the tables, not the strategy)


def atpaper(strategy: dict) -> int:
    block = strategy.get("kinds", {}).get("paper")
    counts = block.get("counts") if block and block.get("ok") is not False else None
    return int(counts.get("rows") or 0) if counts else 0


def test_the_trades_panel_had_a_control():
    """The lock holds for the real page, and the lock notices a control added to the new panel."""
    assert violations(PAGE) == []
    for smuggled in ("<select><option>5</option></select>", '<input type="text">',
                     "<button>refresh</button>", '<a href="/api/trades">trades</a>'):
        mutated = PAGE.replace('<div id="all-trades-paper"></div>',
                               f'<div id="all-trades-paper">{smuggled}</div>', 1)
        assert mutated != PAGE
        assert violations(mutated), f"the lock did not notice {smuggled!r} in the trades panel"


def test_the_page_drew_the_trades_from_one_read_into_one_panel():
    """One read and one draw, in its own `draw`, into the one panel of the section "Trades and results" (`sec-trades`). The shadow panel that
    used to be drawn from the same read went with the removal of 5 Dec 2026 (G1)."""
    src = script_source()
    assert re.search(r'draw\("all-trades-paper",\(\)=>\{\s*'
                     r'\$\("all-trades-paper"\)\.innerHTML=allTradesHtml\(D\.atr\);', src)
    assert "all-trades-shadow" not in src and 'allTradesHtml(D.atr,"' not in src
    html = INDEX.read_text(encoding="utf-8")
    trades_section = html.split('id="sec-trades"')[1].split('id="sec-strategies"')[0]
    assert 'id="all-trades-paper"' in trades_section and 'id="all-trades-shadow"' not in html
    # the strings the lock forbids in script text never appear in the new functions
    new = _extract(src, PAGE_NAMES[7:])
    for banned in ("<a ", "<a>", "body:", "headers:", "<select", "<input", "<button", "fetch("):
        assert banned not in new, banned


def test_a_strategy_whose_rows_were_all_excluded_as_degraded_looked_like_no_trade(ledger):
    """Every long_term what-if row of the day fell in a degraded window: the page says rows were left out
    for degraded data, and does not say "no trade ... recorded" (item 17 review, S5)."""
    from tests.all_trades_support import host_gap

    conn, path = ledger
    predict(conn, at=BASE, occ=occ(401), signal="long_term", hold_h=1.0, resolution="LOSS", pnl=-9.0)
    host_gap(conn, start=BASE + dt.timedelta(minutes=30), end=BASE + dt.timedelta(minutes=100))
    ro = read_only(path)
    try:
        payload = trades_view.build(ro, [], now=CLOSE, days=1, stale_cycles=3, config=CFG)
    finally:
        ro.close()
    html = _render(payload)
    section = html.split('>long_term</div>')[1]
    assert "1 row(s) left out for degraded data" in section, section[:400]
    assert "no trade, what-if or blocked signal recorded" not in section


def test_a_stale_loop_and_an_unread_source_were_drawn_as_current(ledger):
    payload = _seeded_payload(ledger)
    payload["cycle"] = {"at": None, "age_s": 400.0, "cycle_seconds": 60.0, "stale": True}
    payload["sources"][3].update({"stale": True})
    payload["sources"][4].update({"ok": False, "note": "the desk table could not be read"})
    shadow = _render(payload, "shadow")
    assert "Not current: the bot's last check was 7m ago" in shadow
    assert "NOT CURRENT" in shadow
    assert "the desk table could not be read" in shadow
    payload["degraded"] = {"ok": False, "note": "no rejection table", "excluded_rows": 0,
                           "windows": []}
    assert "nothing was left out as degraded" in _render(payload, "shadow")


def test_a_transient_failure_was_cached_for_the_whole_cycle(ledger, tmp_path, monkeypatch):
    """A source that came back ok:false must be read again on the next request, not held for the
    cycle; a complete read is held (item 17 review, S3)."""
    from tbot.web.api import CycleView

    conn, _ = ledger
    _seed(conn)
    good = connect(tmp_path / "good.sqlite3")
    migrate(good)
    _seed(good)
    reads = []
    real = trades_view.read_facts

    def counting(ro, days):
        reads.append(1)
        return real(ro, days)

    monkeypatch.setattr(trades_view, "read_facts", counting)
    view = CycleView(published=True)
    try:
        healthy = DashboardState(config=dict(CFG), conn=good)
        for _ in range(2):
            assert web_api._all_trades_payload(healthy, view, CLOSE, 1)["available"] is True
        assert len(reads) == 1, "a complete read should be held for the published view"
        del reads[:]
        conn.execute("DROP TABLE long_term_prediction")
        conn.commit()
        failing = DashboardState(config=dict(CFG), conn=conn)
        for _ in range(2):
            body = web_api._all_trades_payload(failing, view, CLOSE, 1)
            assert any(s["ok"] is False for s in body["sources"])
        assert len(reads) == 2, "a read with a failed source was held, so the failure would stay"
    finally:
        good.close()
