"""P-16 (W2-PAGE, 21 Nov 2026): the page polled 55 routes every 5 seconds, from every tab, hidden or not.

Measured on the live bot (Sat 21 Nov, market closed, one pass of every route the page polls, median of 3; the table is in
the commit message): the whole poll is about 7.3 s of server time, and the routes drawn on the Shadow and LLM Council
tabs only are 3.7 s of it: `/api/lab` 2.1 s, `/api/llm_console` 0.65 s, `/api/drive_earn_back` 0.51 s,
`/api/shadow_pnl` 0.46 s. The bot's own process serves the API, and a poll that outlasts its interval piles up on it.

F3 (as built): a tab's own routes are read every poll only while that tab is shown. While it is not, they are read once a
minute and the last answer is kept. Opening a tab still sends nothing and draws at once from what is on hand (the page's
lock: `test_the_navigation_changed_more_than_visibility`), and the shown tab says how old its figures are until the next
poll reads them again (stale data is always visibly stale, CLAUDE.md section 7). The first design (fetch only on the shown
tab, "loading" on open) sent a request on a tab link and needed a second listener: both are pinned by the page lock.

F2: a hidden tab polls every 60 s, not every 5 s. The watchdog (every second) restarts the poll the moment the tab is visible
again; no listener is added (the lock allows one `addEventListener`).

F1 (a server cache of `lab` and `strategy_boxes`) is NOT built: F2 and F3 take the load away for a viewer who is not on those
tabs, and a cache is a new staleness the page would have to show.
"""
from __future__ import annotations

import re
from pathlib import Path

from tests.page_harness import js, run_page

STATUS = {"live": True, "run_state": "live", "level": "L4", "market_open": True, "dry_run": False,
          "heartbeat_age_s": 3}
PAGE = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"
SHADOW_ONLY = ("/api/shadow_learning/lab", "/api/shadow_learning/drive_earn_back", "/api/shadow_learning/shadow_pnl",
               "/api/shadow_learning/model_proposed_books", "/api/shadow_learning/shadow_auto_promotions",
               "/api/shadow_learning/watch_macd_rsi", "/api/shadow_learning/signals", "/api/shadow_learning/shadow",
               "/api/shadow_learning/exit_arms", "/api/data/premarket", "/api/data/strategy_status")
COUNCIL_ONLY = ("/api/data/llm_council", "/api/data/daily_review", "/api/data/llm_console")
ALWAYS = ("/api/data/status", "/api/data/account", "/api/data/positions", "/api/data/market",
          "/api/data/parameter_proposals", "/api/shadow_learning/strategy_boxes", "/api/data/learning")


def _counts_after(tmp_path, tab: str | None, refreshes: int, paths, *, age_between_ms: float = 0.0) -> dict[str, int]:
    return run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
currentTab={js(tab)};
for(let i=0;i<{refreshes};i++){{
  await refresh();
  for(const c of TAB_READS.values()) c.readAt-={age_between_ms};
}}
__out=Object.fromEntries({js(list(paths))}.map(p=>[p, __fetches[__legacyOf[p]||p]||0]));""", tmp_path=tmp_path)


# ============================================================ F3: a tab not shown is read once a minute
def test_a_page_on_home_read_the_shadow_and_council_routes_every_poll(tmp_path):
    counts = _counts_after(tmp_path, "paper", 4, SHADOW_ONLY + COUNCIL_ONLY + ALWAYS)
    for path in SHADOW_ONLY + COUNCIL_ONLY:
        assert counts[path] == 1, f"{path}: {counts[path]} reads in 4 polls with another tab shown (once a minute)"
    for path in ALWAYS:
        assert counts[path] >= 4, f"{path} (Home or the header reads it) was not read every poll"


def test_the_shadow_tab_read_its_own_routes_every_poll_and_not_the_councils(tmp_path):
    counts = _counts_after(tmp_path, "shadow", 4, SHADOW_ONLY + COUNCIL_ONLY)
    assert all(counts[p] == 4 for p in SHADOW_ONLY), counts
    assert all(counts[p] == 1 for p in COUNCIL_ONLY), counts


def test_the_council_tab_read_its_own_routes_every_poll_and_not_the_shadows(tmp_path):
    counts = _counts_after(tmp_path, "llm-council", 4, SHADOW_ONLY + COUNCIL_ONLY)
    assert all(counts[p] == 4 for p in COUNCIL_ONLY), counts
    assert all(counts[p] == 1 for p in SHADOW_ONLY), counts


def test_a_tab_not_shown_was_never_read_again(tmp_path):
    """Once a minute, not never: a minute later the routes are read again."""
    counts = _counts_after(tmp_path, "paper", 3, SHADOW_ONLY[:3], age_between_ms=61000)
    assert all(c == 3 for c in counts.values()), counts


def test_a_page_with_no_tab_still_read_every_route(tmp_path):
    """No window, no tab (the harness, a bare page): nothing is slowed: the old behaviour."""
    counts = _counts_after(tmp_path, None, 3, SHADOW_ONLY + COUNCIL_ONLY)
    assert all(v == 3 for v in counts.values()), counts


def test_a_failed_read_of_a_tab_not_shown_was_drawn_as_a_good_one(tmp_path):
    """A read that failed (null) is kept as the failure it was: the tab, opened, draws what the page draws for a read that
    did not answer. It does not invent a good answer."""
    out = run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
currentTab="paper";
await refresh();
currentTab="shadow";
paint(lastD);
const opened=__els['lab'].innerHTML;
renderLab(null,null,null);
__out={{opened, direct:__els['lab'].innerHTML, kept:TAB_READS.get("lab").value}};""", tmp_path=tmp_path)
    assert out["kept"] is None, "the failed read was kept as something else"
    assert out["opened"] == out["direct"], out


def test_a_tab_opened_on_old_figures_said_nothing_of_their_age(tmp_path):
    out = run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
currentTab="paper";
await refresh();
for(const c of TAB_READS.values()) c.readAt-=40000;       // read 40 s ago
await refresh();                                       // a poll that did not read the tab again
currentTab="shadow";
paint(lastD);
const shown={{text:__els['tab-age-shadow'].textContent, hidden:__els['tab-age-shadow'].hidden,
              council:__els['tab-age-llm-council'].hidden}};
await refresh();                                       // the shown tab is read again by the next poll
paint(lastD);
__out={{shown, after:{{hidden:__els['tab-age-shadow'].hidden}}, age:lastD.tabAgeMs}};""", tmp_path=tmp_path)
    shown = out["shown"]
    assert shown["hidden"] is False and "read 4" in shown["text"] and "ago" in shown["text"], shown
    assert shown["council"] is True, "the council tab is not shown: its banner is not drawn"
    assert out["after"]["hidden"] is True, "the banner stayed after the tab was read again"


def test_the_navigation_sent_a_request(tmp_path):
    """Opening a tab (a paint from what is on hand) makes no request: the page's own lock."""
    out = run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
currentTab="paper";
await refresh();
const before=Object.values(__fetches).reduce((a,b)=>a+b,0);
currentTab="shadow"; paint(lastD); currentTab="llm-council"; paint(lastD); currentTab="paper"; paint(lastD);
__out={{before, after:Object.values(__fetches).reduce((a,b)=>a+b,0)}};""", tmp_path=tmp_path)
    assert out["after"] == out["before"], out


# ============================================================ F2: a hidden tab
def test_a_hidden_tab_polled_55_routes_every_5_seconds(tmp_path):
    out = run_page("""
document.hidden=true;
const hidden=nextRefreshDelay();
document.hidden=false;
const shown=nextRefreshDelay();
__out={hidden, shown, every:REFRESH_EVERY_MS, hiddenEvery:HIDDEN_REFRESH_EVERY_MS};""", tmp_path=tmp_path)
    assert out["shown"] == out["every"] == 5000, out
    assert out["hidden"] == out["hiddenEvery"] == 60000, out


def test_the_tick_scheduled_the_hidden_delay(tmp_path):
    out = run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
await __settle(); await __settle();                                  // the page's own load-time refresh ends
document.hidden=true;
__timers.length=0;
await tick();
const delays=__timers.filter(t=>t.kind==="timeout").map(t=>t.ms);
__out={{delays}};""", tmp_path=tmp_path, boot={"/api/status": STATUS})
    assert 60000 in out["delays"] and 5000 not in out["delays"], out


def test_a_tab_that_became_visible_waited_for_the_next_poll(tmp_path):
    """No listener (the lock allows one): the watchdog that runs every second restarts the poll once the tab is
    visible, because the last delay was the hidden one."""
    out = run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
await __settle(); await __settle();                                  // the page's own load-time refresh ends
document.hidden=true;
await tick();                                                        // a refresh that chose the hidden delay
const key=__legacyOf["/api/data/status"]||"/api/data/status";
const before=__fetches[key]||0;
watchRefresh(Date.now());                                            // still hidden: nothing is restarted
const stillHidden=__fetches[key]||0;
document.hidden=false;
watchRefresh(Date.now());
await __settle(); await __settle(); await __settle();
const after=__fetches[key]||0;
__out={{before, stillHidden, after}};""", tmp_path=tmp_path, boot={"/api/status": STATUS})
    assert out["stillHidden"] == out["before"], out
    assert out["after"] > out["before"], out


def test_a_visible_tab_was_restarted_by_the_watchdog(tmp_path):
    """The watchdog restarts the poll only after a HIDDEN delay: a page whose scheduler stopped is still "not
    refreshing" (the frozen-page signal is unchanged)."""
    out = run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
await __settle(); await __settle();
document.hidden=false;
await tick();
const key=__legacyOf["/api/data/status"]||"/api/data/status";
const before=__fetches[key]||0;
refreshEnded=Date.now()-600000;
watchRefresh(Date.now());
await __settle(); await __settle();
__out={{before, after:__fetches[key]||0}};""", tmp_path=tmp_path, boot={"/api/status": STATUS})
    assert out["after"] == out["before"], out


def test_the_watchdog_said_the_page_stopped_while_the_tab_was_hidden(tmp_path):
    """Nobody sees a hidden tab: the watchdog does not repaint the strip every second for it. The moment the tab is
    visible again it speaks (the data is older than 20 s)."""
    out = run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
await refresh(); lastOk=Date.now()-60000;
document.hidden=true;
stripWatch=null; watchRefresh(Date.now());
const hiddenWatch=stripWatch;
document.hidden=false;
watchRefresh(Date.now());
__out={{hiddenWatch, shownHead:stripWatch&&stripWatch.head}};""", tmp_path=tmp_path)
    assert out["hiddenWatch"] is None, "the watchdog repainted the strip of a hidden tab"
    assert out["shownHead"] in ("PAGE NOT CURRENT", "PAGE REFRESH SLOW"), out


def test_the_poll_load_code_added_a_control():
    page = PAGE.read_text(encoding="utf-8")
    start = page.index("const HIDDEN_REFRESH_EVERY_MS")
    block = page[start:page.index("function watchRefresh", start)]
    for forbidden in ("<button", "<form", "<input", "method:", "body:", "headers:", "addEventListener", ".onclick="):
        assert forbidden not in block, forbidden
    assert len(re.findall(r"addEventListener\(", page)) == 1, "the page lock allows exactly one listener"


# ============================================================ W5: one poll timer, however often the tab is hidden and shown
POLLING = "__timers.filter(t=>t.kind==='timeout'&&t.f===tick).length"


def test_every_hide_and_show_left_another_poll_timer_running(tmp_path):
    """W5 (REVIEW.md): a hidden poll arms a 60 s timer; the watchdog restarts the poll with a direct `tick()` when the tab
    is shown, and that tick arms a 5 s timer beside the 60 s one that was never cleared. Each hide and show left one more
    chain polling the bot's own process. The page now keeps ONE handle and clears it before every arm and every direct
    restart, so the count of pending poll timers is one after any number of cycles."""
    out = run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
await __settle(); await __settle();                                  // the page's own load-time refresh ends
const counts=[];
for(let i=0;i<5;i++){{
  document.hidden=true;  await tick();                               // a hidden poll arms the 60 s timer
  document.hidden=false; watchRefresh(Date.now());                   // the watchdog restarts the poll
  await __settle(); await __settle(); await __settle();
  counts.push({POLLING});
}}
__out={{counts}};""", tmp_path=tmp_path, boot={"/api/status": STATUS})
    assert out["counts"] == [1, 1, 1, 1, 1], f"pending poll timers after each hide/show cycle: {out['counts']}"


def test_a_stale_timer_started_a_second_poll_chain(tmp_path):
    """The timer the watchdog's direct restart replaced cannot fire later. Each pending poll timer is fired in turn, with the
    refresh it starts allowed to finish: one timer is pending, one poll is made, one timer is left. (With a second chain
    alive, the stale 60 s timer starts a poll of its own and re-arms.)"""
    out = run_page(f"""
__responses={{'/api/status':{js(STATUS)}}};
await __settle(); await __settle();
for(let i=0;i<3;i++){{
  document.hidden=true;  await tick();
  document.hidden=false; watchRefresh(Date.now());
  await __settle(); await __settle(); await __settle();
}}
const key=__legacyOf["/api/data/status"]||"/api/data/status";
const before=__fetches[key]||0;
const due=__timers.filter(t=>t.kind==="timeout"&&t.f===tick);
let fired=0;
for(const t of due){{
  if(!__timers.includes(t)) continue;
  __timers.splice(__timers.indexOf(t),1); t.f(); fired++;
  await __settle(); await __settle(); await __settle();
}}
__out={{due:due.length, fired, polls:(__fetches[key]||0)-before, pending:{POLLING}}};""", tmp_path=tmp_path, boot={"/api/status": STATUS})
    assert out["due"] == 1 and out["fired"] == 1 and out["polls"] == 1 and out["pending"] == 1, out


def test_the_page_never_started_a_poll_it_could_not_cancel():
    """Every `setTimeout(tick` is preceded by a `clearTimeout(pollTimer)` and its result kept in `pollTimer`."""
    page = PAGE.read_text(encoding="utf-8")
    assert re.findall(r"setTimeout\(tick", page) == ["setTimeout(tick"], "the page arms the poll in more than one place"
    assert "pollTimer=setTimeout(tick" in page and page.count("clearTimeout(pollTimer)") >= 2, \
        "the poll timer handle is not kept and cleared"
