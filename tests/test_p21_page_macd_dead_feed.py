"""Night build 20-21 Nov 2026, group G1 PAGE: DEAD FEED (N24) and the MACD/RSI blocks (UI-N11).

The page said "traded on the paper account" and "on paper money" for macd_rsi, a shadow strategy by
`macd_rsi_mode`; mixed the watcher's pre-open look with today's bars under one clock; and its DEAD
FEED strip said a chain was old without saying why or what that stops.
"""
import datetime as dt

from tbot.web import api as api_mod
from tbot.web import macd_rsi_watch_view as view
from tests.page_harness import js, run_page


def _run(tmp_path, body, **kw):
    return run_page(body, tmp_path=tmp_path, **kw)


# ------------------------------------------------------------------ N24: DEAD FEED
def _alerts(tmp_path, mk, pos=None):
    return _run(tmp_path, f"""
const D={{st:{{market_open:true, run_state:"live", live:true}}, dd:{{available:true}},
         wb:{{halted:false}}, mk:{js(mk)}, pos:{js(pos or [])}}};
__out=globalAlerts(D).filter(a=>a.head==="DEAD FEED").map(a=>a.text);
""")


def test_dead_feed_did_not_say_what_it_stops(tmp_path):
    stale = {"available": True, "stale": True, "data_age_s": 1770.0, "age_at_least_s": 2459.0,
             "age_is_measured": True, "age_reason": "held since the last fetch",
             "assumed_delay_s": 900}
    (text,) = _alerts(tmp_path, stale)
    assert "Why:" in text and "held since the last fetch" in text, text
    assert "new entries" in text and "R9" in text, "what a stale book stops was not said"
    assert "held long_term lot" in text, "what it means for a held lot was not said"
    (gone,) = _alerts(tmp_path, {"available": False})
    assert "no option chain" in gone and "new entries" in gone and "Why:" in gone
    # a reason the API did not serve is said to be unserved, never invented
    (no_reason,) = _alerts(tmp_path, {**stale, "age_reason": None})
    assert "reason not served" in no_reason


# ------------------------------------------------------------------ UI-N11: the Paper-tab block
def _macd_state(**kw):
    return {"available": True, "stale": False, "market_closed": False, "age_s": 5.0, "day": "2026-11-20",
            "rows": [], "strategy_mode": kw.pop("strategy_mode", "shadow"),
            "state": {"enabled": True, "bars_mode": "on", "as_of": "2026-11-20T10:00:00-05:00",
                      "params": {"window": "09:35-15:55"}, "fires_today": 0, "fires_cap": 15, **kw}}


def test_the_api_served_the_macd_rsi_mode(tmp_path):
    shadow = api_mod._macd_rsi_payload(api_mod.DashboardState(config={"macd_rsi_mode": "shadow"}),
                                       dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC))
    act = api_mod._macd_rsi_payload(api_mod.DashboardState(config={"macd_rsi_mode": "act"}),
                                    dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC))
    odd = api_mod._macd_rsi_payload(api_mod.DashboardState(config={"macd_rsi_mode": "typo"}),
                                    dt.datetime(2026, 11, 20, 15, 0, tzinfo=dt.UTC))
    assert (shadow["strategy_mode"], act["strategy_mode"], odd["strategy_mode"]) == ("shadow", "act", None)


def test_the_macd_rsi_block_said_paper_for_a_shadow_strategy(tmp_path):
    out = _run(tmp_path, f"""
renderMacdRsi({js(_macd_state())});
const shadow={{head: __els['macdrsi-head'].textContent, note: __els['macdrsi-note'].textContent,
              tag: __els['t-macdrsi'].textContent, rows: __els['macdrsi'].innerHTML}};
renderMacdRsi({js(_macd_state(strategy_mode="act"))});
const act={{head: __els['macdrsi-head'].textContent, note: __els['macdrsi-note'].textContent}};
renderMacdRsi({js(_macd_state(strategy_mode=None))});
__out={{shadow, act, unknown: {{head: __els['macdrsi-head'].textContent}}}};
""")
    shadow = out["shadow"]
    assert "SHADOW" in shadow["head"] and "no order" in shadow["head"], shadow["head"]
    assert "paper money" not in shadow["head"] + shadow["note"], "a shadow rule was said to trade"
    assert "mode shadow" in shadow["tag"], shadow["tag"]
    assert "Switch (paper only)" not in shadow["rows"]
    assert "run this rule on paper money" in out["act"]["head"]
    assert "macd_rsi_mode is not known" in out["unknown"]["head"]


def test_the_macd_rsi_block_heading_claimed_paper_before_any_data_loaded():
    """The static markup is read before the first refresh: it must not say what the mode is."""
    import re

    from tests.test_dashboard_render import INDEX

    html = INDEX.read_text(encoding="utf-8")
    section = re.search(r'<section class="s12" id="macdrsi-sec">.*?</section>', html, re.S).group(0)
    assert "(paper)" not in section and "paper money" not in section


# ------------------------------------------------------------------ UI-N11: the TSLA page
def _tsla_payload(**kw):
    p = {"available": True, "symbol": "TSLA", "now": "2026-11-20T16:40:00-05:00",
         "session_date": "2026-11-20", "mode": "traded", "strategy_mode": "shadow",
         "mode_note": "n", "paper_experiment": "PAPER EXPERIMENT, NOT A MEASURED EDGE.",
         "live": {"state": "CLOSED", "why": "the market is closed",
                  "cycle_at": "2026-11-20T09:26:19-05:00", "cycle_age_s": 26000,
                  "newest_final_1m": None, "bar_age_s": None, "reading": None},
         "recent_bars": [{"bar_ts": "2026-11-20T15:55:00-05:00", "status": "no-signal", "side": None,
                          "rsi": 45.0, "hist": 0.1, "adx": 20.0, "close": 345.8}],
         "signals": [], "traded": {"available": True, "rows": []}, "requests": {}, "evidence": {}}
    p.update(kw)
    return p


def test_the_tsla_page_said_traded_on_the_paper_account_for_a_shadow_strategy(tmp_path):
    drawn = _run(tmp_path, f"""
renderMacdWatch({{symbols:{{TSLA:{js(_tsla_payload())}}}}}, "TSLA");
const shadow={{tag: __els['t-mw-tsla'].textContent, body: __els['mw-body-tsla'].innerHTML}};
renderMacdWatch({{symbols:{{TSLA:{js(_tsla_payload(strategy_mode="act"))}}}}}, "TSLA");
const act={{tag: __els['t-mw-tsla'].textContent}};
renderMacdWatch({{symbols:{{TSLA:{js(_tsla_payload(strategy_mode=None))}}}}}, "TSLA");
__out={{shadow, act, unknown: __els['t-mw-tsla'].textContent}};
""")
    assert "traded on the paper account" not in drawn["shadow"]["tag"]
    assert "shadow" in drawn["shadow"]["tag"] and "no order" in drawn["shadow"]["tag"]
    assert "Trades today (paper account)" not in drawn["shadow"]["body"]
    assert "none are expected" in drawn["shadow"]["body"]
    assert "traded on the paper account" in drawn["act"]["tag"]
    assert "macd_rsi_mode not served" in drawn["unknown"]


def test_the_api_served_the_tsla_page_mode_and_a_note_that_matches_it(tmp_path):
    now = dt.datetime(2026, 11, 20, 16, 40, tzinfo=dt.UTC)
    for mode, word in (("shadow", "shadow strategy"), ("act", "trades on the paper account")):
        out = view.payload({"macd_rsi_mode": mode}, tmp_path, "TSLA", now)
        assert out["available"] is True and out["strategy_mode"] == mode, out
        assert word in out["mode_note"], out["mode_note"]
    shadow = view.payload({"macd_rsi_mode": "shadow"}, tmp_path, "TSLA", now)
    assert "trades on the paper account" not in shadow["mode_note"]
    assert view.payload({}, tmp_path, "TSLA", now)["strategy_mode"] == "shadow", \
        "the shipped default (shadow) was not read"


def test_the_tsla_page_mixed_the_pre_open_look_and_todays_bars(tmp_path):
    drawn = _run(tmp_path, f"""
renderMacdWatch({{symbols:{{TSLA:{js(_tsla_payload())}}}}}, "TSLA");
__out=__els['mw-body-tsla'].innerHTML;
""")
    assert "No five-minute reading yet" not in drawn, "bars existed and the page said it had no reading"
    assert "pre-open look" in drawn and "Today's bars" in drawn
    assert "watcher cycle 09:26:19 ET" in drawn
    bare = _run(tmp_path, f"""
renderMacdWatch({{symbols:{{TSLA:{js(_tsla_payload(recent_bars=[]))}}}}}, "TSLA");
__out=__els['mw-body-tsla'].innerHTML;
""")
    assert "No five-minute reading yet" in bare, "with no bars the old words must stay"


# ------------------------------------------------------------------ UIS-13: the mirror cell
REAL_STALL = {
    "enabled": True, "connected": True, "dropped": 0, "last_error": None,
    "last_write_at": "2026-11-20T22:05:38+00:00", "behind_rows": 15094,
    "behind": {"option_contract": 19, "fill": 0, "gex_levels": 15075},
    "unkeyed": {"gex_levels": "no unique index on snapshot_key"},
    "stalled": {"option_contract": "OperationalError: Can't assign requested address",
                "fill": "waiting on option_contract"}}


def _mirror(tmp_path, m, now_iso="2026-11-21T03:20:00+00:00"):
    return _run(tmp_path, f"""
const realNow=Date.now; Date.now=()=>Date.parse({js(now_iso)});
__out=mirrorCell({js(m)});
Date.now=realNow;
""")


def test_the_mirror_cell_hid_a_stall_behind_a_permanent_behind_count(tmp_path):
    """The cell read "connected, 15094 behind" amber, as it had for days: 15,075 of those rows are a
    table with no unique key (never copied), and the real stall since 17:05 ET was not drawn."""
    out = _mirror(tmp_path, REAL_STALL)
    assert "STALLED" in out and "option_contract" in out and "fill" in out, out
    assert "15094" not in out and "15,094" not in out, "the permanent count was still the headline"
    assert "19 behind" in out, "the keyed tables' own count was not drawn"
    assert "gex_levels" in out and "15,075" in out and "no unique key" in out, \
        "the unkeyed table was not named"
    assert "last write 5 h 14 min ago" in out, out        # 22:05:38 UTC to 03:20 UTC
    healthy = _mirror(tmp_path, {**REAL_STALL, "stalled": {}, "behind": {"option_contract": 0,
                                                                         "gex_levels": 15075}})
    assert "STALLED" not in healthy and "0 behind" in healthy
    assert "color:#5fd97a" in healthy, "a mirror with nothing behind was not green"
    assert "gex_levels" in healthy, "the unkeyed table vanished from a healthy cell"


def test_the_mirror_cell_used_the_age_the_status_served_and_never_a_silent_zero(tmp_path):
    served = _mirror(tmp_path, {**REAL_STALL, "stalled": {}, "behind": {"option_contract": 0},
                                "last_write_age_s": 95.0})
    assert "last write 1 min ago" in served, served
    unknown = _mirror(tmp_path, {**REAL_STALL, "stalled": {}, "last_write_at": None})
    assert "last write unknown" in unknown
    old_api = _mirror(tmp_path, {"enabled": True, "connected": True, "behind_rows": 4, "dropped": 0})
    assert "4 behind" in old_api and "STALLED" not in old_api
