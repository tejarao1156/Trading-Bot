"""The MACD/RSI page: ``GET /api/watch_macd_rsi`` and the dashboard's MACD/RSI tab.

Each test is named after the way it goes wrong and was mutation-proven (the list of mutants is in
``docs/macd-rsi-pages.md``). The page half runs the REAL ``renderMacdWatch`` out of the served
script in node, on the REAL payload the view builds from files the watcher's recorder writes.

The mistakes: a stale bar drawn as live; one symbol's page showing another's trades; the page
calling the rule profitable; an average shown under the sample floor; yesterday's reading drawn as
today's.
"""
from __future__ import annotations

import datetime as dt
import html as htmllib
import json
import re

from fastapi.testclient import TestClient
from freezegun import freeze_time
from macd_rsi_watch_support import MON, et

from tbot.shadow_learning.compute.macd_rsi_watch import EVIDENCE_DOC, PAPER_EXPERIMENT_LINE
from tbot.storage.watch_log import WatchLog
from tbot.web import macd_rsi_watch_view as view
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page

NOW = et(MON, 11, 0, 30)
DAY = MON


# S12 (P-15, 21 Nov 2026): the view's shadow-symbol layout for SPY and QQQ (the shadow trades, the 30-session tally,
# `shadow_params`) was deleted with the tests that monkeypatched `SHADOW_SYMBOLS` back to it. TSLA is the only watched
# symbol and its page is the trading path's own record; what is left here is generic over that.


def _reading(bar_ts=None, **over):
    bar_ts = bar_ts or et(MON, 10, 50)
    base = {"state": "ok", "why": "", "bar_ts": bar_ts.isoformat(),
            "closes_at": (bar_ts + dt.timedelta(minutes=5)).isoformat(), "age_s": 330.0,
            "n_bars": 200, "holes": 0, "close": 500.2, "rsi": 47.3, "rsi_prev": 46.1,
            "macd": 0.12, "signal": 0.10, "hist": 0.02, "hist_prev": 0.01, "hist_prev2": 0.0,
            "adx": 24.0}
    base.update(over)
    return base


def _latest(symbol="TSLA", **over):
    out = {"symbol": symbol, "phase": "session", "day": DAY.isoformat(),
           "cycle_at": (NOW - dt.timedelta(seconds=20)).isoformat(),
           "newest_final_1m": et(MON, 10, 59).isoformat(), "n_final_1m": 300,
           "bars_usable": True, "bars_why": None, "bars_delay_minutes": 0.0,
           "bars_source": "webull-" + symbol, "cycle": {"asked": True, "skipped": None},
           "decision": {"status": "no-signal", "side": None, "reason": "RSI 47.3 is between 30 and 70",
                        "in_window": True, "slot_ts": et(MON, 10, 50).isoformat(),
                        "reading": _reading()},
           "profile": {"rsi_low": 30.0, "rsi_high": 70.0, "adx_flat": 20.0},
           "premarket": None, "breaker": None}
    out.update(over)
    return out


def _put(tmp_path, symbol, latest=None, rows=(), day=DAY):
    log = WatchLog(tmp_path)
    if latest is not None:
        assert log.write_latest(symbol, latest)
    for kind, key, payload in rows:
        assert log.append(symbol, day, kind, key, payload)
    return log


def _trade_rows(symbol_px=500.30, key="2026-10-19T09:55:00-04:00|call", ret=12.0):
    return [
        ("bar", f"bar|{key}|signal", {"bar_ts": et(MON, 9, 55).isoformat(), "status": "signal",
                                       "side": "call", "rsi": 28.0, "hist": -0.1, "adx": 25.0,
                                       "close": 500.0, "reason": "scripted"}),
        ("shadow_signal", f"sig|{key}", {"signal_key": key, "side": "call"}),
        ("shadow_open", f"open|{key}", {"signal_key": key, "side": "call", "status": "opened",
                                         "entry_ts": et(MON, 10, 0).isoformat(),
                                         "entry_px": symbol_px, "target_bp": 15.0, "stop_bp": 15.0,
                                         "option_estimate": None}),
        ("shadow_exit", f"exit|{key}", {"signal_key": key, "exit_reason": "target",
                                         "exit_ts": et(MON, 10, 20).isoformat(),
                                         "exit_px": symbol_px * 1.002, "ret_bp": ret,
                                         "mfe_bp": 16.0, "mae_bp": -2.0}),
        ("shadow_grade", f"grade|{key}|30", {"signal_key": key, "horizon_min": 30,
                                              "grade": "done", "ret_bp": 11.0}),
    ]


def _payload(tmp_path, symbol="TSLA", now=NOW, **kw):
    return view.payload({"cycle_seconds": 60}, tmp_path, symbol, now, **kw)


# ------------------------------------------------------------------------------ stale is stale
def test_a_stale_bar_was_shown_as_live():
    """A watcher that runs on time over a feed that stopped is STALE. The state must follow the NEWEST BAR's age, not
    the cycle's: the cycle was written 20 s ago, the newest final minute is half an hour old. (In session TSLA's live
    reading belongs to the trading path, so the judgement is exercised on `_live` itself; it still decides the
    pre-open look and the closed state.)"""
    cfg = {"cycle_seconds": 60}
    stale = view._live(_latest(newest_final_1m=et(MON, 10, 30).isoformat()), NOW, cfg, True)
    assert stale["state"] == "STALE" and stale["live"] is False
    assert "one-minute bar" in stale["why"] and stale["bar_age_s"] > 1700
    assert stale["cycle_age_s"] < 60                       # the cycle was fresh: that is the trap

    assert view._live(None, NOW, cfg, True)["state"] == "NO DATA"
    assert view._live(_latest(), NOW, cfg, True)["state"] == "LIVE"

    dead = _latest(cycle_at=(NOW - dt.timedelta(minutes=10)).isoformat())
    state = view._live(dead, NOW, cfg, True)
    assert state["state"] == "STALE" and "may not be running" in state["why"]

    unusable = _latest(bars_usable=False, bars_why="the feed is delayed 15 min")
    assert view._live(unusable, NOW, cfg, True)["state"] == "STALE"


def test_a_closed_market_was_shown_as_stale_or_live(tmp_path):
    _put(tmp_path, "TSLA", _latest(newest_final_1m=et(MON, 15, 59).isoformat(),
                                   cycle_at=et(MON, 16, 4).isoformat()))
    after = _payload(tmp_path, now=et(MON, 18, 0))
    assert after["live"]["state"] == "CLOSED" and after["live"]["live"] is False
    weekend = _payload(tmp_path, now=et(dt.date(2026, 10, 24), 11, 0))     # a Saturday
    assert weekend["market_open_today"] is False and weekend["live"]["state"] == "CLOSED"
    assert weekend["session_date"] == "2026-10-23" and weekend["watching"] is False


def test_a_premarket_look_was_shown_as_fresh_after_the_watcher_stopped(tmp_path):
    """Before the open the look is refreshed every five minutes, so three of those is the limit.
    A look 20 minutes old is STALE and one 4 minutes old is PRE-MARKET. (After the bell TSLA's live reading is the
    trading path's, so the "premarket reading is not a session reading" case lives on `_live` itself.)"""
    pre = _latest(phase="premarket", decision=None, newest_final_1m=None,
                  cycle_at=et(MON, 9, 10).isoformat())
    _put(tmp_path, "TSLA", pre)
    assert _payload(tmp_path, now=et(MON, 9, 14))["live"]["state"] == "PRE-MARKET"
    quiet = _payload(tmp_path, now=et(MON, 9, 28))["live"]
    assert quiet["state"] == "STALE" and "may not be running" in quiet["why"]
    stale = view._live(pre, et(MON, 9, 31), {"cycle_seconds": 60}, True)
    assert stale["state"] == "STALE" and "pre-market look" in stale["why"]


def test_the_tsla_page_drew_a_premarket_reading_as_its_session_reading(tmp_path):
    """TSLA's live reading belongs to the trading path. In session, with that path not attached,
    the page says NO DATA and why; it does not draw the watcher's old pre-market stamp as stale
    session data, and it does not call a trading symbol shadow."""
    _put(tmp_path, "TSLA", _latest("TSLA", phase="premarket", decision=None,
                                   cycle_at=et(MON, 9, 25).isoformat()))
    out = _payload(tmp_path, "TSLA")
    assert out["mode"] == "traded"
    assert out["live"]["state"] == "NO DATA" and "trading path" in out["live"]["why"]
    own = {"available": True, "rows": [], "live": {"state": "LIVE", "live": True, "why": "core"},
           "signals": [{"signal_key": "k", "side": "call", "status": "signal", "outcome": "filled"}],
           "recent_bars": [{"bar_ts": "t", "status": "signal"}]}
    attached = _payload(tmp_path, "TSLA", traded_provider=lambda sym, day: own)
    assert attached["live"]["state"] == "LIVE"
    assert attached["signals"][0]["outcome"] == "filled"          # the trading path's own record
    assert attached["recent_bars"] == [{"bar_ts": "t", "status": "signal"}]
    assert "live" not in attached["traded"] and attached["traded"]["rows"] == []
    broken = _payload(tmp_path, "TSLA", traded_provider=lambda sym, day: 1 / 0)
    assert broken["available"] is True and broken["live"]["state"] == "NO DATA"
    assert "ZeroDivisionError" in broken["traded"]["note"]
    early = _payload(tmp_path, "TSLA", now=et(MON, 9, 26))
    assert early["live"]["state"] == "PRE-MARKET"


def test_a_reading_from_an_earlier_day_was_shown_as_todays(tmp_path):
    _put(tmp_path, "TSLA", _latest(day="2026-10-16"))
    out = _payload(tmp_path, now=et(MON, 9, 10))
    assert out["live"]["state"] == "NO DATA"
    assert "2026-10-16" in out["live"]["why"] and "not 2026-10-19" in out["live"]["why"]
    assert out["live"]["live"] is False


# ------------------------------------------------------------------------- one symbol, one page
class _Ledger:
    def __init__(self):
        self.asked: list[str] = []

    def __call__(self, symbol, day):
        self.asked.append(symbol)
        return {"available": True, "rows": [{"contract": "TSLA261023C00450000", "side": "call",
                                              "qty": 1, "entry": 1.2, "exit": 1.6, "pnl": 40.0,
                                              "exit_reason": "macd_rsi"}]}


def test_the_tsla_page_was_built_from_the_wrong_ledger_view(tmp_path):
    """TSLA's page asks the trading path's ledger view for TSLA and only TSLA, and a symbol the watcher no longer
    reads (SPY, QQQ) is refused without ever asking it."""
    _put(tmp_path, "TSLA", _latest("TSLA"))
    ledger = _Ledger()
    tsla = _payload(tmp_path, "TSLA", traded_provider=ledger)
    assert tsla["mode"] == "traded" and ledger.asked == ["TSLA"]
    assert tsla["traded"]["rows"][0]["contract"] == "TSLA261023C00450000"
    assert not {"trades", "totals", "shadow_params"} & set(tsla)

    for gone in ("SPY", "QQQ"):
        out = _payload(tmp_path, gone, traded_provider=ledger)
        assert out["available"] is False and "not a watched symbol" in out["note"], gone
    assert ledger.asked == ["TSLA"], "the TSLA ledger view was consulted for a symbol nobody watches"


def test_the_symbol_on_the_url_was_taken_as_a_path_or_a_symbol_nobody_watches(tmp_path):
    for bad in ("AAPL", "SPY", "QQQ", "../../etc/passwd", "spy/../tsla", "", None, "TSLA ", "A" * 40, "TS LA"):
        out = _payload(tmp_path, bad)
        if bad == "TSLA ":                      # whitespace is trimmed, the symbol is TSLA
            assert out["symbol"] == "TSLA"
            continue
        assert out["available"] is False and "not a watched symbol" in out["note"], bad
    naive = view.payload({}, tmp_path, "TSLA", dt.datetime(2026, 10, 19, 11, 0))
    assert naive["available"] is False and "timezone" in naive["note"]


# --------------------------------------------------------------------------- honesty on the page
_FORBIDDEN = re.compile(
    r"profitable|makes? money|is profitable|edge (is )?(found|confirmed|proven)|proven|"
    r"guaranteed|will (profit|rise|fall|go up|go down)|winning (strategy|rule)|beats the market",
    re.I)


def test_the_page_called_the_rule_profitable(tmp_path):
    """The paper-experiment line is on every payload and on the page before any data loads, and no
    sentence the page or the endpoint can say calls the rule profitable or promises a profit."""
    _put(tmp_path, "TSLA", _latest(), _trade_rows())
    body = _payload(tmp_path)
    assert body["paper_experiment"] == PAPER_EXPERIMENT_LINE
    assert "NOT A MEASURED EDGE" in body["paper_experiment"]
    assert body["evidence"]["doc"] == EVIDENCE_DOC == "docs/audit/research/macd-rsi-2026-10-18.md"
    assert not _FORBIDDEN.search(json.dumps(body)), _FORBIDDEN.search(json.dumps(body))
    for symbol in ("TSLA", "SPY"):
        assert _payload(tmp_path, symbol)["paper_experiment"] == PAPER_EXPERIMENT_LINE
    refused = _payload(tmp_path, "AAPL")
    assert refused["paper_experiment"] == PAPER_EXPERIMENT_LINE


def test_the_page_markup_carries_the_experiment_line_before_any_data():
    """UI-8 step 1 (2026-11-05): the SPY and QQQ pages are cut (dashboard-only; the backend,
    macd_rsi_watch.py, is untouched and keeps computing both). TSLA's own page survives, folded
    into the Shadow/Learning tab with no tab of its own any more -- it is the record-only
    "learned_15m" profile, not the real strategy's own panel (which stays on Paper Trading)."""
    from tests.test_dashboard_render import INDEX

    page = INDEX.read_text(encoding="utf-8")
    for low in ("spy", "qqq"):
        assert f'id="mw-sec-{low}"' not in page, f"the {low} MACD/RSI page should be gone"
        assert f'data-tab="mw{low}"' not in page
    sec = re.search(r'<section class="s12" id="mw-sec-tsla">.*?</section>', page,
                    re.S).group(0)
    text = " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", sec)).split())
    assert "PAPER EXPERIMENT, NOT A MEASURED EDGE" in text
    assert "No profit is promised" in text and "none of 12 pre-registered forms" in text
    assert not _FORBIDDEN.search(text)
    assert not re.search(r"<(button|form|input|select)\b|onclick", sec, re.I), \
        "the MACD/RSI panel carries a control"
    for ident in ("mw-body", "mw-asof", "t-mw", "mw-note"):
        assert f'id="{ident}-tsla"' in sec, ident
    # Layout C (26 Nov 2026): the tabs and their links are gone; the panel sits in the section "Strategies" (`sec-strategies`).
    # (The strip's link to a section, `<a data-tab="open=sec-...">`, is built by the page's script and is not a tab link.)
    assert not re.search(r'data-tab="(?:paper|shadow|data|mw[a-z]*)"', page) and '<a class="tab"' not in page, "a tab link is back on the page"
    assert 'id="mw-sec-tsla"' in page.split('id="sec-strategies"')[1], "the MACD/RSI panel is not in the Strategies section"


# ------------------------------------------------------------ the endpoint and the page code
def test_the_macd_rsi_endpoint_is_get_only_and_never_raises(tmp_path, monkeypatch):
    app = create_app(DashboardState(config={"data_dir": str(tmp_path)}))
    methods = {m for r in app.routes if getattr(r, "path", "") == "/api/watch_macd_rsi"
               for m in (getattr(r, "methods", None) or ())}
    assert methods == {"GET", "HEAD"} or methods == {"GET"}, methods
    client = TestClient(app)
    assert client.post("/api/watch_macd_rsi").status_code == 405

    _put(tmp_path, "TSLA", _latest(), _trade_rows())
    # the route reads the clock itself: freeze it inside the session the rows belong to
    with freeze_time(NOW.astimezone(dt.UTC)):
        got = client.get("/api/watch_macd_rsi", params={"symbol": "TSLA"})
        assert got.status_code == 200 and got.json()["symbol"] == "TSLA"
        assert client.get("/api/watch_macd_rsi", params={"symbol": "NOPE"}).json()["available"] is False
        assert client.get("/api/watch_macd_rsi", params={"symbol": "SPY"}).json()["available"] is False
        assert client.get("/api/watch_macd_rsi").json()["symbol"] == "TSLA"     # the default (N13)

        every = client.get("/api/watch_macd_rsi", params={"symbol": "all"}).json()
        assert set(every["symbols"]) == {"TSLA"} and every["available"] is True
        assert every["paper_experiment"] == PAPER_EXPERIMENT_LINE

        def boom(*a, **k):
            raise RuntimeError("the view raised")

        monkeypatch.setattr(view, "payload", boom)
        r = client.get("/api/watch_macd_rsi", params={"symbol": "TSLA"})
        assert r.status_code == 200 and r.json()["available"] is False and "RuntimeError" in r.json()["note"]


def test_the_endpoint_served_a_nan_or_a_field_a_trading_path_could_act_on(tmp_path):
    """TSLA's live reading comes from the trading path in session: a NaN or an infinity in it is served as null, and
    no key of the payload names a limit, a quantity, an order, a contract, an OCC or an armed flag."""
    reading = _reading(rsi=float("nan"), adx=float("inf"))
    own = {"available": True, "rows": [], "live": {"state": "LIVE", "live": True, "why": "core", "reading": reading},
           "signals": [], "recent_bars": []}
    _put(tmp_path, "TSLA", _latest(), _trade_rows())
    body = _payload(tmp_path, "TSLA", traded_provider=lambda sym, day: own)
    json.dumps(body, allow_nan=False)
    assert body["live"]["reading"]["rsi"] is None and body["live"]["reading"]["adx"] is None

    def keys(node, path=""):
        if isinstance(node, dict):
            for k, v in node.items():
                yield f"{path}.{k}"
                yield from keys(v, f"{path}.{k}")
        elif isinstance(node, list):
            for v in node:
                yield from keys(v, path)

    bad = [k for k in keys({k: v for k, v in body.items() if k != "traded"}) if any(
        w in k.lower() for w in ("limit", "quantity", "order", "contract", "occ", "armed"))]
    assert not bad, bad


def _draw(payloads, tmp_path, sym="TSLA"):
    """The REAL ``renderMacdWatch`` for ``sym``'s own pane, on the answer the endpoint serves."""
    if isinstance(payloads, dict) and payloads.get("symbol") and not isinstance(payloads.get("symbols"), dict):
        payloads = {"available": True, "symbols": {payloads["symbol"]: payloads}}   # one payload, as served
    low = sym.lower()
    return run_page(f"""
      renderMacdWatch({js(payloads)}, {js(sym)});
      __out = {{html: __els['mw-body-{low}'].innerHTML, asof: __els['mw-asof-{low}'].textContent,
                tag: __els['t-mw-{low}'].textContent, note: __els['mw-note-{low}'].textContent}};
    """, tmp_path=tmp_path)


def _text(markup: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _own(state, **live):
    return {"available": True, "rows": [], "live": {"state": state, "live": state == "LIVE", "why": "core", **live},
            "signals": [], "recent_bars": []}


def test_the_macd_rsi_panel_drew_a_stale_bar_as_stale(tmp_path):
    _put(tmp_path, "TSLA", _latest())
    stale = _payload(tmp_path, "TSLA", traded_provider=lambda sym, day: _own("STALE", why="the feed stopped"))
    drawn = _draw(stale, tmp_path)
    text = _text(drawn["html"])
    assert re.search(r"STALE\b", text) and "NOT LIVE" in drawn["asof"]
    assert "Live data" not in drawn["asof"]
    quiet = _draw(_payload(tmp_path / "none", "TSLA"), tmp_path)        # nothing written: NO DATA, not zeros
    assert "NO DATA" in _text(quiet["html"]) and "NOT LIVE" in quiet["asof"]

    live = _draw(_payload(tmp_path, "TSLA", traded_provider=lambda sym, day: _own("LIVE")), tmp_path)
    assert "Live data" in live["asof"] and "NOT LIVE" not in live["asof"]


def test_the_macd_rsi_panel_drew_a_dead_endpoint_as_an_empty_one(tmp_path):
    drawn = _draw(None, tmp_path)
    assert "did not answer" in drawn["html"] and "no reading" in drawn["tag"]
    assert "No reading" in drawn["asof"]
    unreadable = _draw({"available": True, "symbols": {"TSLA": {"available": False, "symbol": "TSLA",
                                                                  "note": "boom"}}}, tmp_path)
    assert "Could not be read" in unreadable["html"] and "not a day with no signals" in unreadable["html"]


def test_the_macd_rsi_panel_drew_the_trading_paths_fills(tmp_path):
    """TSLA's pane draws the ledger view's fills and calls them real paper fills; it never draws a shadow-trade
    table (that layout was a symbol that is not traded, deleted in S12)."""
    _put(tmp_path, "TSLA", _latest("TSLA"))
    tsla = _draw(_payload(tmp_path, "TSLA", traded_provider=_Ledger()), tmp_path)
    assert "TSLA261023C00450000" in tsla["html"] and "real paper fills" in tsla["html"]
    assert "Shadow trades today" not in tsla["html"] and "no order exists" not in tsla["html"]


def test_the_macd_rsi_panel_drew_a_server_string_unescaped(tmp_path):
    evil = "<script>alert(1)</script>"
    _put(tmp_path, "TSLA", _latest())
    body = _payload(tmp_path, "TSLA", traded_provider=lambda sym, day: _own("STALE", why=evil))
    drawn = _draw(body, tmp_path)
    assert evil not in drawn["html"] and "&lt;script&gt;" in drawn["html"]


def test_the_page_called_the_rule_profitable_on_the_drawn_panel(tmp_path):
    _put(tmp_path, "TSLA", _latest(), _trade_rows())
    drawn = _draw(_payload(tmp_path, "TSLA"), tmp_path)
    text = _text(drawn["html"])
    assert "PAPER EXPERIMENT, NOT A MEASURED EDGE" in text
    assert not _FORBIDDEN.search(text) and not _FORBIDDEN.search(drawn["note"])
    assert EVIDENCE_DOC in text or EVIDENCE_DOC in drawn["note"]


def test_the_macd_rsi_panel_is_drawn_from_the_page_refresh():
    """Upstream and downstream: the page makes ONE read for all three symbols in refresh() (every
    extra read is one more request a refresh and one more route a stub server must serve), keeps
    the answer on D, and paint() draws TSLA's on the Shadow/Learning tab.

    UI-8 step 1 (2026-11-05): SPY and QQQ are no longer drawn anywhere on the dashboard (their
    pages are cut; the backend still computes and serves both in the one /api/watch_macd_rsi
    read, proved by the `D.mw` assertion below, which this file's own backend-level tests
    exercise directly). TSLA's panel moved from its own "mwtsla" tab to "shadow" -- it is the
    record-only "learned_15m" watcher profile, not the real strategy's own panel on Paper
    Trading.
    """
    from tests.test_dashboard_render import script_code

    code = script_code()
    refresh = code.split("async function refresh(")[1].split("function paint(")[0]
    assert refresh.count("/api/shadow_learning/watch_macd_rsi") == 1
    # P-16 (21 Nov 2026): the Shadow tab's own read is made through `getOn` (once a minute while that tab is not shown).
    # LAYOUT C, group 1 (26 Nov 2026): by section, not by tab: it is read at each poll while "Strategies" is open and once a minute while it is shut.
    assert 'D.mw=await getOn(["sec-strategies"],"watch_macd_rsi",()=>get("/api/shadow_learning/watch_macd_rsi?symbol=all"))' in refresh
    paint = code.split("function paint(")[1]
    assert re.search(r'draw\("mw-body-tsla",\(\)=>renderMacdWatch\(D\.mw,"TSLA"\)\)', paint)
    for low in ("spy", "qqq"):
        assert f'mw-body-{low}' not in paint, f"{low} should no longer be drawn"
    # UI-8's own two-tab cut stood; layout C (26 Nov 2026) took the tabs out altogether: no `TABS` list is left on the page.
    assert "const TABS=" not in code


# ------------------------------------------------------------------ N13 (20 Nov 2026): TSLA only
def _tsla_only_payload():
    """``/api/watch_macd_rsi?symbol=all`` as it is served after the SPY and QQQ removal: the same
    dict keyed by symbol, with TSLA the only key."""
    from tests.ui7_routes import watch_macd_rsi_payload

    body = watch_macd_rsi_payload()
    body["symbols"] = {"TSLA": body["symbols"]["TSLA"]}
    return body


def test_the_page_said_spy_and_qqq_are_shadow_only_after_they_left_the_watcher(tmp_path):
    """N13: the watcher asks for TSLA only. The page may not say two symbols are 'shadow only', say
    a note found no form of the rule surviving 'on SPY and QQQ either', or tell the reader that
    'SPY and QQQ equal TSLA' in the profile caption. It must still be a dict keyed by symbol."""
    from tests.test_dashboard_render import INDEX, script_code

    page = INDEX.read_text(encoding="utf-8")
    markup = re.sub(r"<!--.*?-->", "", page, flags=re.S)
    sec = re.search(r'<section class="s12" id="mw-sec-tsla">.*?</section>', markup, re.S).group(0)
    assert not re.search(r"\b(SPY|QQQ)\b", sec), "the TSLA MACD/RSI section still names SPY or QQQ"
    assert "shadow only" not in _text(sec)
    assert "PAPER EXPERIMENT, NOT A MEASURED EDGE" in _text(sec) and "No profit is promised" in _text(sec)

    code = script_code()
    renderers = code[code.index("function mwLiveHtml"):code.index("async function lcActClick")]
    assert not re.search(r"\b(SPY|QQQ)\b", renderers), "a MACD/RSI renderer still names SPY or QQQ"

    drawn = _draw(_tsla_only_payload(), tmp_path, "TSLA")
    text = _text(drawn["html"] + " " + drawn["note"] + " " + drawn["asof"])
    assert not re.search(r"\b(SPY|QQQ)\b", text), text
    assert "Profile values in force for TSLA" in text
    assert "TSLA" in drawn["tag"] and "no reading" not in drawn["tag"]
