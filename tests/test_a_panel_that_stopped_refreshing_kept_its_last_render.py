"""A panel whose endpoint stopped answering kept drawing its last answer.

BLIND-RUN-BCD-W5 survivors 17, 18 and 19. Every block below was
``if(x&&x.available){...}`` with no ``else``, so after one good refresh a dead
``/api/market``, ``/api/account``, ``/api/confidence``, ``/api/contracts``,
``/api/news`` or ``/api/learning`` left the header's spot price, the account's
equity and friction bar, the GEX map, the contract tables, the data-accuracy
chip, the news cards and the per-strategy grading table exactly as they were --
under a ``live`` chip and a clock that kept advancing. CLAUDE.md section 7:
"a dashboard that looks fine while the feed is dead is worse than one that is
obviously broken."

The same page drew a FAILED read as a positive claim -- "no closed trades yet",
"nothing was proposed, so nothing was rejected" -- and let refreshes overlap
with no timeout, so one hung request froze every panel on its last render
while the header still said ``live``.

Every check runs the served script in node (``tests/page_harness.py``); none
greps the page.
"""
from tests.page_harness import js, run_page

GOOD = {
    "/api/status": {"live": True, "run_state": "live", "level": "L4",
                    "market_open": True, "dry_run": True, "heartbeat_age_s": 3},
    "/api/market": {"available": True, "spot": 351.11, "realtime_spot": 352.47,
                    "realtime_sources": ["pyth"], "data_age_s": 900,
                    "age_at_least_s": 900, "age_is_measured": False,
                    "assumed_delay_s": 900, "stale": False,
                    "gex": {"by_strike": [{"strike": 350, "net": 5e6}],
                            "spot_used": 351.11, "basis": "vendor",
                            "coverage": 0.9, "vendor_iv": 10, "fitted_iv": 0,
                            "oi_asof": "2026-09-22", "is_floor": False,
                            "assumptions": []}},
    "/api/account": {"available": True, "equity": 1234.56, "cash": 987.65,
                     "realised_pnl": 12.0, "fees_paid": 1.0,
                     "realised_by_venue": [], "open_positions": 0,
                     "unpriceable": [], "friction_today": 30.0,
                     "friction_budget": 100.0},
    "/api/confidence": {"bands": [], "formula": "R x C x D",
                        "data_accuracy": {
                            "score": 0.9, "label": "good", "staleness_s": 900,
                            "staleness_is_measured": False,
                            "measured_age_contracts": 0, "greek_coverage": 1,
                            "quotable_share": 1, "sources_agreeing": 1,
                            "tradeable": True, "notes": [],
                            "greeks_from_overlay": 0}},
    "/api/news": {"fresh_clusters": 1, "window_hours": 24, "filtered_as_old": 0,
                  "social_count": 0, "confidence_ceiling": 1.0,
                  "unscheduled": [{"headline": "OLD HEADLINE", "band": "lean",
                                   "confidence": 0.5,
                                   "confidence_after_ceiling": 0.5,
                                   "event_class": "X", "source_count": 1,
                                   "age_s": 60, "action": "hold",
                                   "blockers": [], "history": None}],
                  "scheduled": [], "unknown": [], "social": [], "upcoming": []},
    "/api/contracts": {"available": True, "spot": 351.11, "asof": "2026-09-22",
                       "limits": {}, "summary": None, "forward_contracts": [],
                       "forward": [{"expiry": "2026-09-25", "dte": 3,
                                    "top_symbol": None, "top_note": "OLD FORWARD",
                                    "call_volume": 1, "put_volume": 1,
                                    "put_call_volume": 1.0, "net_gex": 0,
                                    "atm_iv": 0.5, "lean": "even"}],
                       "week": [{"strike": 350, "right": "C",
                                 "expiry": "2026-09-25", "dte": 3, "premium": 2.0,
                                 "cost": 200.0, "volume": 777, "open_interest": 1,
                                 "vol_oi": 1.0, "gex": 0, "iv": 0.5,
                                 "bias": "OLDWEEK", "buy": None}]},
    "/api/learning": {"available": True, "adjustments": [], "summary": "",
                      "path_performance": {"opening_drive": {
                          "n": 8, "wins": 3, "needs": 22,
                          "net_after_costs": -59.64,
                          "verdict": "insufficient", "venue_recovered": 5}}},
}


def _two_refreshes(tmp_path, second: dict) -> dict:
    return run_page(f"""
__responses={js(GOOD)};
await refresh();
const first={{spot:__els['c-spot'].textContent,
             acct:__els['account'].innerHTML, week:__els['week'].innerHTML}};
__responses={js(second)};
await refresh();
__out={{first, spot:__els['c-spot'].textContent,
        spotCls:__els['c-spot'].className,
        acct:__els['account'].innerHTML,
        friction:__els['frictiontext'].textContent,
        bar:__els['frictionbar'].style.width,
        gex:__els['gex'].innerHTML, acc:__els['c-acc'].textContent,
        accuracy:__els['accuracy'].innerHTML,
        news:__els['news-unsched'].innerHTML,
        week:__els['week'].innerHTML, forward:__els['forward'].innerHTML,
        paths:__els['learnpaths'].innerHTML}};
""", tmp_path=tmp_path)


def test_a_dead_feed_does_not_leave_the_last_spot_account_and_accuracy_on_screen(
        tmp_path):
    """The defect exactly: one good refresh, then the market, account,
    confidence, news and learning endpoints stop answering while status still
    does."""
    out = _two_refreshes(tmp_path, {"/api/status": GOOD["/api/status"]})
    assert "352.47" in out["first"]["spot"], "the harness drew nothing to begin with"
    assert "OLDWEEK" in out["first"]["week"], "the harness drew no contracts to begin with"
    assert "352.47" not in out["spot"], "the header kept a price nothing re-read"
    assert "dead" in out["spotCls"]
    assert "1,234.56" not in out["acct"] and "987.65" not in out["acct"], \
        "the account panel kept equity and cash from a refresh that is gone"
    assert "did not answer" in out["acct"]
    assert out["friction"] == "" and out["bar"] in ("0%", ""), \
        "the friction bar kept its last fill"
    assert "350" not in out["gex"], "the GEX map kept its last strikes"
    assert "good" not in out["acc"], "the data-accuracy chip kept its grade"
    assert "good" not in out["accuracy"]
    assert "OLD HEADLINE" not in out["news"], "the news cards kept their stories"
    assert "did not answer" in out["news"]
    assert "OLDWEEK" not in out["week"] and "OLD FORWARD" not in out["forward"], \
        "the contract tables kept the last refresh's rows"
    assert "opening_drive" not in out["paths"], \
        "the grading table kept the last paths it drew"


def test_an_endpoint_that_answers_unavailable_is_not_left_showing_the_old_answer(
        tmp_path):
    """``available: false`` is an answer too, and it is not the previous one."""
    second = {**GOOD, "/api/market": {"available": False},
              "/api/account": {"available": False},
              "/api/confidence": {"bands": [], "formula": "", "data_accuracy": None}}
    out = _two_refreshes(tmp_path, second)
    assert "352.47" not in out["spot"]
    assert "1,234.56" not in out["acct"]
    assert "good" not in out["acc"]


def _render(tmp_path, body: str) -> dict:
    return run_page(body, tmp_path=tmp_path)


def test_a_failed_trades_read_is_not_drawn_as_no_closed_trades(tmp_path):
    """``/api/trades`` answering ``{available:false, note:'no ledger'}`` or not
    at all was rendered "no closed trades yet" -- a statement about the account
    made from a read that never happened."""
    out = _render(tmp_path, """
renderTrades(null); const dead=__els['trades'].innerHTML;
renderTrades({available:false, trades:[], note:'no ledger'});
const off=__els['trades'].innerHTML;
renderTrades({available:true, trades:[]});
__out={dead, off, empty:__els['trades'].innerHTML};
""")
    assert "no closed trades yet" not in out["dead"]
    assert "did not answer" in out["dead"]
    assert "no ledger" in out["off"] and "no closed trades yet" not in out["off"]
    assert "no closed trades yet" in out["empty"], "the true empty case changed"


def test_a_failed_closed_health_rejections_or_cycles_read_is_not_an_empty_one(
        tmp_path):
    """``(cl||[])``, ``Object.entries(rj||{})``, ``(hp||[])`` and ``(cy||[])``
    each turned "did not answer" into "nothing there"."""
    out = _render(tmp_path, f"""
__responses={{'/api/status':{js(GOOD['/api/status'])}}};
await refresh();
__out={{closed:__els['closed'].innerHTML, rej:__els['rejections'].innerHTML,
        health:__els['health'].innerHTML, cycles:__els['cycles'].innerHTML}};
""")
    assert "nothing closed yet" not in out["closed"]
    assert "did not answer" in out["closed"]
    assert "nothing was proposed" not in out["rej"]
    assert "nothing rejected" not in out["rej"]
    assert "did not answer" in out["rej"]
    assert "did not answer" in out["health"], "a dead health read drew an empty table"
    assert "no cycles yet" not in out["cycles"]
    assert "did not answer" in out["cycles"]


def test_an_empty_health_list_says_there_is_no_registry_rather_than_nothing(
        tmp_path):
    out = _render(tmp_path, f"""
__responses={{'/api/status':{js(GOOD['/api/status'])}, '/api/health':[]}};
await refresh();
__out=__els['health'].innerHTML;
""")
    assert "no source" in out


def test_refreshes_cannot_overlap(tmp_path):
    """``setInterval(refresh, 5000)`` with no in-flight guard let a slow
    refresh be overtaken by the next, so an older reading could land last."""
    # `refreshing=false` first: the page's own load-time tick is still in
    # flight in the harness, whose fetch never answers before `__loaded`.
    out = _render(tmp_path, """
let calls=0;
refresh=async()=>{ calls++; await new Promise(()=>{}); };
refreshing=false;
tick(); tick(); tick();
await Promise.resolve();
__out=calls;
""")
    assert out == 1, "a second refresh started while the first was still in flight"


def test_every_read_carries_a_timeout(tmp_path):
    """A fetch with no timeout that hangs holds the whole refresh for ever."""
    out = _render(tmp_path, """
let seen=null;
fetch=(p,o)=>{ seen=o||null; return Promise.resolve({ok:true, json:async()=>1}); };
await get('/api/status');
__out=!!(seen&&seen.signal);
""")
    assert out is True, "get() passes no abort signal to fetch"


def test_a_page_that_has_stopped_refreshing_says_so_in_the_header(tmp_path):
    """The live chip was computed once per refresh from the server's heartbeat
    and never aged on the client, so a frozen page kept saying ``live``."""
    out = _render(tmp_path, f"""
__responses={js(GOOD)};
await refresh();
const before=__els['c-live'].textContent;
watchRefresh(Date.now()+10*60*1000);
__out={{before, after:__els['c-live'].textContent,
        cls:__els['c-live'].className}};
""")
    assert out["before"] == "live"
    assert "not refreshing" in out["after"]
    assert "dead" in out["cls"]


def test_a_page_that_is_refreshing_is_not_called_frozen(tmp_path):
    """The other direction: the watchdog must not fire on a healthy page."""
    out = _render(tmp_path, f"""
__responses={js(GOOD)};
await refresh();
watchRefresh(Date.now());
__out=__els['c-live'].textContent;
""")
    assert out == "live"
