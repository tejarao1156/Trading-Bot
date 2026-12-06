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
const first={{spot:__els['c-spot'].textContent}};
__responses={js(second)};
await refresh();
__out={{first, spot:__els['c-spot'].textContent,
        spotCls:__els['c-spot'].className,
        acct:__els['account'].innerHTML,
        friction:__els['frictiontext'].textContent,
        bar:__els['frictionbar'].style.width,
        acc:__els['c-acc'].textContent,
        accuracy:__els['accuracy'].innerHTML,
        paths:__els['learnpaths'].innerHTML}};
""", tmp_path=tmp_path)


def test_a_dead_feed_does_not_leave_the_last_spot_account_and_accuracy_on_screen(
        tmp_path):
    """The defect exactly: one good refresh, then the market, account,
    confidence, news and learning endpoints stop answering while status still
    does.

    UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the GEX map, the News
    tab's cards and the Market tab's contract tables (week/forward) along with the tabs that
    held them -- `renderPutCall`/`renderNewsFeed` and the gamma/week/forward rendering are no
    longer called from `paint()` at all, so there is nothing for a dead feed to leave stale on
    them any more (they are never drawn in the first place, on the good refresh or the dead
    one). The still-live panels this defect could still reach -- the header's spot chip, the
    account panel, the friction bar, the data-accuracy chip (now in Paper Trading's trust strip)
    and the per-strategy grading table (now on Shadow/Learning) -- are checked below exactly as
    before.
    """
    out = _two_refreshes(tmp_path, {"/api/status": GOOD["/api/status"]})
    assert "352.47" in out["first"]["spot"], "the harness drew nothing to begin with"
    assert "352.47" not in out["spot"], "the header kept a price nothing re-read"
    assert "dead" in out["spotCls"]
    assert "1,234.56" not in out["acct"] and "987.65" not in out["acct"], \
        "the account panel kept equity and cash from a refresh that is gone"
    assert "did not answer" in out["acct"]
    assert out["friction"] == "" and out["bar"] in ("0%", ""), \
        "the friction bar kept its last fill"
    assert "good" not in out["acc"], "the data-accuracy chip kept its grade"
    assert "good" not in out["accuracy"]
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


def test_a_failed_trades_health_refusals_or_cycles_read_is_not_an_empty_one(
        tmp_path):
    """``(cl||[])``, ``Object.entries(rj||{})``, ``(hp||[])`` and ``(cy||[])``
    each turned "did not answer" into "nothing there". (``/api/closed`` and
    ``/api/rejections`` are retired; the one list of closed trips is
    ``/api/trades`` and the durable refusal record is ``/api/refusals``.)"""
    out = _render(tmp_path, f"""
__responses={{'/api/status':{js(GOOD['/api/status'])}}};
await refresh();
__out={{closed:__els['trades'].innerHTML, rej:__els['refusals'].innerHTML,
        health:__els['health'].innerHTML, cycles:__els['cycles'].innerHTML}};
""")
    assert "no closed trades yet" not in out["closed"]
    assert "did not answer" in out["closed"]
    assert "nothing has been refused yet" not in out["rej"]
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
    refresh be overtaken by the next, so an older reading could land last.

    Through the page's OWN bootstrap and the timers it scheduled, not by
    calling ``tick()``: the guard is only in service if the load-time line
    starts the loop through it, and restoring ``refresh();setInterval(refresh,
    5000)`` there passed a test that called ``tick()`` directly."""
    out = _render(tmp_path, """
// The bootstrap started one refresh at load, and its reads hang.
const atLoad=__fetches['/api/status']||0;
for(let i=0;i<3;i++){ __fire('interval'); __fire('timeout'); await __settle(); }
__out={atLoad, after:__fetches['/api/status']||0};
""")
    assert out["atLoad"] == 1, "the page did not start a refresh when it loaded"
    assert out["after"] == 1, (
        f"the page's own timers started {out['after'] - 1} more refresh(es) while "
        f"the first was still in flight")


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
    and never aged on the client, so a frozen page kept saying ``live``.

    The page loads, its own first refresh lands, and then the loop stops -- the
    next scheduled tick never runs. Only the timers the page itself scheduled
    are fired, so a bootstrap that never starts the watchdog fails here."""
    out = run_page("""
await __settle();
const before=__els['c-live'].textContent;
const realNow=Date.now; Date.now=()=>realNow()+10*60*1000;
__fire('interval'); await __settle();
__out={before, after:__els['c-live'].textContent,
       cls:__els['c-live'].className};
""", tmp_path=tmp_path, boot=GOOD)
    # Layout C, step 7 (26 Nov 2026): the status chip says "running · ..." in plain words (was "live").
    assert out["before"].startswith("running"), "the bootstrap's refresh drew no header"
    assert "not refreshing" in out["after"], out
    assert "dead" in out["cls"]


def test_a_page_that_is_refreshing_is_not_called_frozen(tmp_path):
    """The other direction: the watchdog must not fire on a healthy page."""
    out = _render(tmp_path, f"""
__responses={js(GOOD)};
await refresh();
watchRefresh(Date.now());
__out=__els['c-live'].textContent;
""")
    assert out.startswith("running") and "not refreshing" not in out, out      # step 7: "running · ...", was "live"


# ------------------------------------ review of survivor 19: slow is not dead
def test_a_slow_api_was_headlined_unreachable(tmp_path):
    """An 8-second bound on every read, against a live process measured
    answering ``/api/status`` in 7.3-23.5 s and several endpoints in over 60 s
    on a loaded machine (read-only curl, 2026-09-23), threw every refresh
    away and headlined "api unreachable" over an API that was answering."""
    out = _render(tmp_path, """
let ms=null; const real=AbortSignal.timeout;
AbortSignal.timeout=(m)=>{ ms=m; return real.call(AbortSignal, m); };
__responses={'/api/status':{live:true}};
await get('/api/status');
AbortSignal.timeout=real;
__responses={'/api/status':'__TIMEOUT__'};
await refresh();
__out={ms, chip:__els['c-live'].textContent};
""")
    assert out["ms"] >= 60000, (
        f"a read is abandoned after {out['ms'] / 1000:g}s, inside the measured "
        f"latency of the live process")
    assert "unreachable" not in out["chip"], (
        "a read that timed out was headlined as an API that cannot be reached")
    assert "slow" in out["chip"], out["chip"]


def test_an_api_that_cannot_be_reached_still_says_unreachable(tmp_path):
    """The other direction: a refused connection keeps its word."""
    out = _render(tmp_path, """
__responses={'/api/status':undefined};
await refresh();
__out=__els['c-live'].textContent;
""")
    assert out == "api unreachable"


def test_a_slow_refresh_was_called_a_frozen_page(tmp_path):
    """A refresh still inside its own bound is the API being slow, not the
    page stopping. Thirty seconds into a hung read the chip said "page not
    refreshing" -- the same wrong alarm as "unreachable", one layer up."""
    out = run_page("""
await __settle();                                   // the first refresh lands
__responses={...__responses, '/api/status':'__HANG__'};
__fire('timeout');                                  // the next tick: it hangs
const realNow=Date.now;
Date.now=()=>realNow()+30*1000;
__fire('interval');
const slow={t:__els['c-live'].textContent, c:__els['c-live'].className};
Date.now=()=>realNow()+60*60*1000;                  // past every bound
__fire('interval');
__out={slow, stuck:__els['c-live'].textContent};
""", tmp_path=tmp_path, boot=GOOD)
    assert "not refreshing" not in out["slow"]["t"], out
    assert "waiting on the API" in out["slow"]["t"], out
    assert "warn" in out["slow"]["c"]
    # The other direction: a read held past every bound IS a stopped page.
    assert "not refreshing" in out["stuck"], out
