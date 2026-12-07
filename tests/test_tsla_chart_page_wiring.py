"""The Tesla chart's section on the page, Part P2 (7 Dec 2026): the section, the switch, the read, the repaint and the lock.

Part P1 wrote the pure block (the SVG, the head lines, the stale rule, the redraw key). This file tests what P2 adds around it, by running the page's own script
in node against a fake DOM (``tests/page_harness.run_page``): the ten sections, the one switch function (`tslaLinkHtml`), the read of the route (each poll while
the section is open, once a minute while it is closed), the repaint that happens only when the key changes, the 404 of a bot that does not serve the chart yet, and
the page lock (no control, no new listener, one link template).
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from tests._tsla_chart_fixture import load_payload
from tests.page_harness import js, run_page
from tests.test_dashboard_render import script_source

PAGE = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html").read_text(encoding="utf-8")
SCRIPT = script_source()
NAMES = ["tsla=1", "tsla=5", "tsla=10", "tsla=15", "tsla=30", "tsla=1c", "tsla=5c", "tsla=10c", "tsla=15c", "tsla=30c"]


def golden() -> dict:
    return copy.deepcopy(load_payload())


def run(body: str, tmp_path, responses=None):
    r = {} if responses is None else responses
    return run_page(f"__responses={js(r)};\nconst P={js(golden())};\n{body}", tmp_path=tmp_path)


# ------------------------------------------------------------------------------------------------------------------------------- the ten sections
def test_the_chart_section_was_not_in_the_section_list(tmp_path):
    out = run("""__out={s:SECTIONS,t:SEC_TITLES,l:Object.keys(SEC_LINE)};""", tmp_path)
    assert out["s"][0] == "sec-chart" and len(out["s"]) == 10 and len(set(out["s"])) == 10
    assert out["t"]["sec-chart"] == "Tesla chart (price, MACD, RSI)"
    assert set(out["s"]) == set(out["t"])
    assert {"chart", "trades", "strategies", "why", "money", "learning", "health", "market", "switches", "logs"} <= set(out["l"])


def test_the_chart_section_was_first_in_the_wide_area_and_open_on_a_first_visit():
    wide = PAGE[PAGE.index('<div class="cwide" id="cwide">'):]
    first = re.search(r'<details class="sec" id="([a-z-]+)"', wide)
    assert first.group(1) == "sec-chart", "the chart is the first section of the wide area"
    tag = re.search(r'<details class="sec" id="sec-chart"[^>]*>', wide).group(0)
    assert " open" not in tag, "every section starts closed on a first visit"
    for eid in ("sum-chart", "sec-age-chart", "tsla-chart-body"):
        assert f'id="{eid}"' in wide, eid
    assert re.search(r'<h2 class="big">Tesla chart \(price, MACD, RSI\)</h2>', wide)


def test_every_section_in_the_list_had_an_element_a_line_and_a_title():
    ids = re.search(r"const SECTIONS=\[([^\]]*)\]", PAGE).group(1)
    secs = re.findall(r'"([a-z-]+)"', ids)
    assert len(secs) == 10
    for sid in secs:
        assert f'id="{sid}"' in PAGE, sid
        assert f'id="sum-{sid[4:]}"' in PAGE, f"no section line for {sid}"


# ------------------------------------------------------------------------------------------------------------------------------- the switch
def test_the_switch_link_had_a_name_the_chart_does_not_have(tmp_path):
    """`tslaLinkHtml` is the ONE place a chart link is built: over every input it gives nothing or one of the ten names, and the name equals the target."""
    out = run("""
const ks=["1","5","10","15","30",1,5,10,15,30,"2","60","0","","1c","5c",null,undefined,"<img src=x onerror=alert(1)>","1\\"><a",NaN,{},[]];
const ss=["line","candles","","c","LINE",null,undefined,"candles\\"><b>",1];
const res=[];
for(const k of ks) for(const s of ss) res.push({k:String(k),s:String(s),html:tslaLinkHtml(k,s,"x",true)});
__out=res;""", tmp_path)
    good = 0
    for r in out:
        html = r["html"]
        if html == "":
            continue
        good += 1
        m = re.fullmatch(r'<a class="tcl( on)?" data-tab="([^"]*)" href="#([^"]*)">[^<]*</a>', html)
        assert m, html
        assert m.group(2) == m.group(3) and m.group(2) in NAMES, html
    assert good > 0
    names = {re.search(r'data-tab="([^"]*)"', r["html"]).group(1) for r in out if r["html"]}
    assert names == set(NAMES), "every one of the ten names is reachable, and no other"


def test_the_switch_label_reached_the_page_as_markup(tmp_path):
    out = run("""__out=tslaLinkHtml("5","line","<img src=x onerror=alert(1)>",false);""", tmp_path)
    assert "<img" not in out and "&lt;img" in out


def test_the_switch_link_template_was_built_in_two_places():
    """One template, exactly once; it is the template the lock test is shown (`tests/test_no_control_exists_anywhere_on_the_page.py`)."""
    script = SCRIPT
    templates = re.findall(r'<a class="tcl\$\{on\?" on":""\}" data-tab="\$\{esc\(h\)\}" href="#\$\{esc\(h\)\}">', script)
    assert len(templates) == 1
    assert len(re.findall(r"tslaLinkHtml\(", script)) >= 3, "defined once, called by the switch row"
    assert "data-tab" not in PAGE[:PAGE.index("<script")], "no link in the static markup"


def test_the_address_read_a_key_it_does_not_own(tmp_path):
    out = run("""
const cases=["#tsla=5c","#tsla=5","#tsla=15","#open=sec-chart&tsla=30c","#tsla=<img>","#tsla=","#tslax=5c","#xtsla=5c","","#open=sec-chart","#tsla=1c&tsla=5c","#paper"];
const res={};
for(const h of cases){ window.location={hash:h,pathname:"/",search:""}; res[h]=tslaAddress(); }
__out=res;""", tmp_path)
    assert out["#tsla=5c"] == "5c" and out["#tsla=15"] == "15" and out["#open=sec-chart&tsla=30c"] == "30c"
    assert out["#tsla=5"] is None, "5 as a link is the default"
    assert out["#tsla=<img>"] is None and out["#tslax=5c"] is None and out["#xtsla=5c"] is None
    assert out[""] is None and out["#open=sec-chart"] is None and out["#paper"] is None
    assert out["#tsla=1c&tsla=5c"] == "1c", "the first pair wins"


def test_the_address_pair_was_stripped_by_the_open_handler(tmp_path):
    """`applyTab` removes only `open=` and the three old tab names: `#tsla=5c` survives, with or without an `open` pair beside it."""
    out = run("""
const calls=[]; window.history={replaceState:(a,b,u)=>calls.push(u),scrollRestoration:"auto"};
window.location={hash:"#tsla=5c",pathname:"/p",search:""}; applyTab();
const a=calls.slice(); calls.length=0;
window.location={hash:"#open=sec-chart&tsla=5c",pathname:"/p",search:""}; applyTab();
const b=calls.slice(); calls.length=0;
window.location={hash:"#open=sec-chart",pathname:"/p",search:""}; applyTab();
__out={a,b,c:calls,open:__els["sec-chart"].open,hash:window.location.hash};""", tmp_path)
    assert out["a"] == [], "an address that holds only the chart's pair is left as it is"
    assert out["b"] == ["/p#tsla=5c"], "the `open` pair is taken out and the chart's pair stays"
    assert out["c"] == ["/p"]
    assert out["open"] is True


def test_the_hash_change_handler_did_more_than_repaint():
    m = re.search(r"function onHashChange\(\)\{(.*?)\n\}", PAGE, re.S)
    assert re.fullmatch(r"\s*applyTab\(\);\s*if\(lastD\)\s*paint\(lastD\);\s*", m.group(1)), m.group(1)


# ------------------------------------------------------------------------------------------------------------------------------- the read and the draw
def test_the_page_never_read_the_chart_route(tmp_path):
    out = run("""await refresh(); await __settle();
__out={n:__fetches["/api/tsla_chart"],body:__els["tsla-chart-body"].innerHTML,line:__els["sum-chart"].innerHTML,cls:__els["sum-chart"].className};""",
              tmp_path, {"/api/tsla_chart": golden()})
    assert out["n"] == 1
    assert "tc-grid" in out["body"] and "<svg" in out["body"] and "tc-sw" in out["body"], out["body"][:300]
    assert "TSLA" in out["line"] and "$" not in out["line"], out["line"]
    assert "good" not in out["cls"] and "green" not in out["cls"]


def test_the_page_read_the_old_path_of_the_route():
    script = SCRIPT
    assert script.count('get("/api/paper_trading/tsla_chart")') == 1, "one read, with the path as a literal (the page-read guards count literals)"
    assert re.search(r'const TSLA_PATH="/api/paper_trading/tsla_chart";', script), "the failed-read lookup uses the same path"
    assert "/api/tsla_chart" not in script.replace("/api/paper_trading/tsla_chart", ""), "the page reads the namespaced path only"


def test_a_closed_section_was_read_at_every_poll_and_an_open_one_not_at_all(tmp_path):
    """A route drawn in one section is read each poll while the section is open and once a minute while it is closed (the rule of every section of this page)."""
    out = run("""
document.querySelectorAll=()=>[];
__els["sec-chart"].open=false;
await refresh(); const n1=__fetches["/api/tsla_chart"];
await refresh(); const n2=__fetches["/api/tsla_chart"];
__els["sec-chart"].open=true;
await refresh(); const n3=__fetches["/api/tsla_chart"];
await refresh(); const n4=__fetches["/api/tsla_chart"];
__out={n1,n2,n3,n4};""", tmp_path, {"/api/tsla_chart": golden()})
    assert out == {"n1": 1, "n2": 1, "n3": 2, "n4": 3}, out


def test_a_bot_that_does_not_serve_the_chart_drew_empty_axes(tmp_path):
    """A page served before the restart that loads the route gets a 404: the section says so, in amber, and draws no axes."""
    out = run("""await refresh(); await __settle();
__out={body:__els["tsla-chart-body"].innerHTML,line:__els["sum-chart"].innerHTML,cls:__els["sum-chart"].className,fail:readFail["/api/paper_trading/tsla_chart"]};""", tmp_path, {})
    assert out["fail"] == "http 404"
    assert "does not serve the chart yet" in out["body"] and "next restart" in out["body"]
    assert "<svg" not in out["body"] and "tc-sw" not in out["body"]
    assert "does not serve the chart yet" in out["line"] and "warn" in out["cls"]


def test_a_failed_read_was_called_not_served_yet(tmp_path):
    """A timeout or a server error is said as the failure it was; only a 404 says "not served yet"."""
    for mode, word in (("__TIMEOUT__", "timeout"), ("UNDEFINED", "error")):
        out = run(f"""if({json.dumps(mode)}==="UNDEFINED") __responses["/api/tsla_chart"]=undefined;
await refresh(); await __settle();
__out={{body:__els["tsla-chart-body"].innerHTML,line:__els["sum-chart"].innerHTML,cls:__els["sum-chart"].className}};""", tmp_path,
                  {"/api/tsla_chart": mode})
        assert f"could not be read ({word})" in out["body"], out["body"]
        assert "does not serve the chart yet" not in out["body"] and "does not serve the chart yet" not in out["line"]
        assert "warn" in out["cls"]


def test_the_chart_was_rebuilt_at_every_poll(tmp_path):
    """The body is rebuilt only when the key changes: a poll that brings the same cycle leaves it alone (the hover and the folds stay); a new cycle, a new
    timeframe in the address, a stale flag and a narrow screen each rebuild it."""
    out = run("""
window.location={hash:"",pathname:"/",search:""};
const D0={tsla:P,at:Date.now()}; renderTslaChart(D0);
const el=__els["tsla-chart-body"]; const first=el.innerHTML;
el.innerHTML="SENTINEL"; renderTslaChart({tsla:JSON.parse(JSON.stringify(P)),at:Date.now()});
const same=el.innerHTML;
window.location={hash:"#tsla=15c",pathname:"/",search:""}; renderTslaChart(D0);
const tf=el.innerHTML; el.innerHTML="SENTINEL"; window.location={hash:"#tsla=15c",pathname:"/",search:""};
const P2=JSON.parse(JSON.stringify(P)); P2.cycle_at="2026-11-24T10:16:21-05:00"; renderTslaChart({tsla:P2,at:Date.now()});
const cyc=el.innerHTML; el.innerHTML="SENTINEL";
const P3=JSON.parse(JSON.stringify(P2)); P3.stale=true; P3.stale_why="test"; renderTslaChart({tsla:P3,at:Date.now()});
const stale=el.innerHTML;
__out={first:first.length>1000,same,tf15:tf.indexOf("15-minute")>=0,cyc:cyc!=="SENTINEL",stale:stale!=="SENTINEL"&&stale.indexOf("not current")>=0};""", tmp_path)
    assert out["first"] and out["same"] == "SENTINEL", "the same cycle repainted the chart"
    assert out["tf15"] and out["cyc"] and out["stale"], out


def test_a_repaint_from_the_address_sent_a_request(tmp_path):
    """A click on a switch link changes the address; the `hashchange` repaint redraws from the reads in hand and sends nothing."""
    out = run("""
await refresh(); await __settle();
const n0=__fetches["/api/tsla_chart"], total0=Object.values(__fetches).reduce((a,b)=>a+b,0);
window.location={hash:"#tsla=30c",pathname:"/",search:""};
onHashChange();
const total1=Object.values(__fetches).reduce((a,b)=>a+b,0);
__out={n0,n1:__fetches["/api/tsla_chart"],total0,total1,body:__els["tsla-chart-body"].innerHTML};""", tmp_path, {"/api/tsla_chart": golden()})
    assert out["total1"] == out["total0"] and out["n1"] == out["n0"] == 1
    assert "30-minute" in out["body"]


def test_the_switch_marked_a_link_that_was_not_the_chosen_one(tmp_path):
    out = run("""
window.location={hash:"#tsla=10c",pathname:"/",search:""};
const parsed=tcParseTf(tslaAddress());
__out={html:tslaSwitchHtml(parsed)};""", tmp_path)
    html = out["html"]
    on = re.findall(r'<a class="tcl on" data-tab="([^"]*)"', html)
    assert sorted(on) == ["tsla=10c", "tsla=10c"], on          # the 10-minute link keeps the style; the "candles" link keeps the timeframe
    assert all(f'data-tab="{n}"' in html for n in ("tsla=1c", "tsla=5c", "tsla=15c", "tsla=30c", "tsla=10"))


def test_the_default_marked_no_link(tmp_path):
    out = run("""window.location={hash:"",pathname:"/",search:""};__out=tslaSwitchHtml(tcParseTf(tslaAddress()));""", tmp_path)
    on = re.findall(r'<a class="tcl on" data-tab="([^"]*)"', out)
    assert sorted(on) == ["tsla=5", "tsla=5"], "the default is the 5-minute line: the 5m link and the line link are chosen"


def test_an_unknown_address_drew_nothing_and_said_nothing(tmp_path):
    out = run("""
window.location={hash:"#tsla=77c",pathname:"/",search:""};
renderTslaChart({tsla:P,at:Date.now()});
__out=__els["tsla-chart-body"].innerHTML;""", tmp_path)
    assert "does not have" in out and "tc-grid" in out, "the default is drawn and the page says the address named a timeframe the chart does not have"


def test_an_odd_payload_stopped_the_repaint(tmp_path):
    """Whatever the route returns, the repaint goes on: a string, a number, a list, an unavailable payload with a hostile reason."""
    out = run("""
const res={};
for(const [name,v] of Object.entries({str:"x",num:7,arr:[1],empty:{},off:{available:false,why:"<img src=x onerror=alert(1)>"},nulls:{available:true,session:null,timeframes:null,gate:null}})){
  tslaKey=null;
  try{ renderTslaChart({tsla:v,at:Date.now()}); const l=SEC_LINE.chart({tsla:v}); res[name]={ok:true,html:__els["tsla-chart-body"].innerHTML,line:l[0]}; }
  catch(e){ res[name]={ok:false,err:String(e)}; }
}
__out=res;""", tmp_path)
    for name, r in out.items():
        assert r["ok"], f"{name}: {r.get('err')}"
        assert "<img" not in r["html"] and "<img" not in r["line"], name


def test_a_hostile_string_of_the_payload_reached_the_section_as_markup(tmp_path):
    out = run("""
const bad="<img src=x onerror=alert(1)>";
const p=JSON.parse(JSON.stringify(P));
p.gate.marks[0].words=bad; p.gate.marks[0].code=bad; p.verdict_now.words=bad; p.inputs.d2=bad; p.session.date=bad; p.fills.marks[0].contract_words=bad;
p.fills.marks[0].reason=bad; p.stale=true; p.stale_why=bad; p.note=bad;
renderTslaChart({tsla:p,at:Date.now()});
__out={body:__els["tsla-chart-body"].innerHTML,line:SEC_LINE.chart({tsla:p})[0]};""", tmp_path)
    assert "<img" not in out["body"] and "<img" not in out["line"]


def test_the_chart_section_line_drew_a_dollar_or_green(tmp_path):
    out = run("""
const mk=(f)=>{ const p=JSON.parse(JSON.stringify(P)); f(p); return SEC_LINE.chart({tsla:p}); };
__out={ok:mk(()=>{}), stale:mk(p=>{p.stale=true;p.stale_why="x";}), off:mk(p=>{p.available=false;p.why="no tape";}), none:SEC_LINE.chart({tsla:null})};""", tmp_path)
    for k, (text, cls) in out.items():
        assert "$" not in text, k
        assert "good" not in cls and "green" not in cls, k
    assert out["stale"][1] == "warn" and out["off"][1] == "warn" and out["none"][1] == "warn"
    assert out["ok"][1] == ""


def test_a_chart_that_drew_stale_kept_a_fresh_read_time(tmp_path):
    """The figure's `data-read-at` is moved forward at a poll that leaves the chart as it is, so the one-second watchdog does not call a refreshing page stopped."""
    out = run("""
class Fig{ constructor(){ this.attrs={}; } setAttribute(k,v){ this.attrs[k]=v; } }
const fig=new Fig(); const el=__els["tsla-chart-body"]; el.querySelector=(s)=>s==="figure.chart"?fig:null;
renderTslaChart({tsla:P,at:1000});
renderTslaChart({tsla:P,at:Date.now()});
__out=fig.attrs;""", tmp_path)
    assert "data-read-at" in out and int(out["data-read-at"]) > 0


# ------------------------------------------------------------------------------------------------------------------------------- the lock
def test_the_chart_added_a_control_a_listener_or_a_transport():
    script = SCRIPT
    wiring = script[script.index("// ===== tsla chart (wiring) ====="):script.index("// ===== end of tsla chart (wiring) =====")]
    for bad in ("addEventListener", "onclick", "onchange", "<button", "<form", "<input", "<select", "fetch(", "XMLHttpRequest", "location.href", "location.assign",
                "window.open", "createElement", "sendBeacon", "method:", "body:"):
        assert bad not in wiring, f"the chart's wiring holds {bad!r}"
    assert wiring.count("<a ") == 1


# ------------------------------------------------------------------------------------------------------------------------------- the load of the page
def test_a_full_session_of_one_minute_bars_made_a_huge_svg(tmp_path):
    """390 one-minute bars (a whole session) as candles: the size of the SVG and the time to build it. Printed for the report (`-rP`)."""
    import datetime as dt

    import tests._tsla_chart_fixture as F

    saved = F.NEWEST
    F.NEWEST = dt.datetime(2026, 12, 7, 16, 0, tzinfo=F.ET)
    try:
        p = F.build_payload()
    finally:
        F.NEWEST = saved
    assert len(p["timeframes"]["1"]["end"]) == 390
    out = run_page(f"__responses={{}};\nconst P={js(p)};\n" + """
const t0=Date.now();
const res={};
for(const tf of ["1","1c","5c","15c"]){ const t=Date.now(); const h=tcSectionHtml(P,{tf:tf==="5"?null:tf,narrow:false,readAt:Date.now(),nowMs:Date.now()}); res[tf]={bytes:h.length,ms:Date.now()-t}; }
const nh=tcSectionHtml(P,{tf:"1c",narrow:true,readAt:Date.now(),nowMs:Date.now()}); res.narrow1c={bytes:nh.length};
__out=res;""", tmp_path=tmp_path)
    print("TSLA_CHART_SVG_390", json.dumps(out))
    assert out["1"]["bytes"] < 800_000 and out["1c"]["bytes"] < 800_000, out
    assert out["1"]["ms"] < 3000 and out["1c"]["ms"] < 3000, out


def test_a_hostile_string_in_the_chart_route_reached_the_page_through_a_refresh(tmp_path):
    """The class-wide guard (`tests/test_a_server_string_reached_the_page_as_markup.py`) prefixes every string leaf, which also breaks the timestamps, so the chart is not drawn
    in it. This prefixes the chart's free-text leaves only (words, reasons, codes, labels, contracts), keeps its times and numbers, and lets a real `refresh()` draw it."""
    from tests.test_a_server_string_reached_the_page_as_markup import HOSTILE, _run, routes

    free = {"words", "why", "reason", "code", "contract_words", "stale_why", "note", "d2", "d5a", "d2_reason", "occ", "kind", "side", "rule", "label"}

    def tag(v, key=None):
        if isinstance(v, str):
            return HOSTILE + v if key in free else v
        if isinstance(v, list):
            return [tag(x, key) for x in v]
        if isinstance(v, dict):
            return {k: tag(x, k) for k, x in v.items()}
        return v

    p = golden()
    p["stale"], p["stale_why"], p["note"] = True, "the newest bar is old", "a note"
    p["fills"]["marks"][0]["rule"] = "t 10:09 call"
    r = routes()
    r["/api/tsla_chart"] = tag(p)
    out = _run(tmp_path, r, want_html=("tsla-chart-body", "sum-chart"))
    found = out["found"]
    assert not [i for i, n in found.items() if n["tag"]], f"a server string reached the page as markup: {[i for i, n in found.items() if n['tag']]}"
    assert found.get("tsla-chart-body", {}).get("text", 0) >= 1, "the chart's free text was not drawn at all, so the guard saw nothing"
    assert "tc-grid" in out["html"]["tsla-chart-body"], "the chart itself was not drawn in this run"


def test_a_chart_with_no_bars_was_drawn_as_empty_axes(tmp_path):
    """Planted defect `no_bars_drawn_as_empty_axes` (Part P1's re-run, 7 Dec 2026): a payload whose timeframes hold no bars, but which still carries the open, the
    trigger lines and the session, must be a stated reason and nothing else. The first form of the test fed a payload with no open price, so the price domain was
    empty and no axes were drawn whether or not the block guarded the empty bar list; here the domain exists (the 09:30 open and the two trigger prices) and a block
    that forgets to check the bars draws a price axis, a time axis, the panels and the legend around nothing."""
    out = run("""
const empty=(P0)=>{ const q=JSON.parse(JSON.stringify(P0));
  for(const k of Object.keys(q.timeframes)){ const t=q.timeframes[k]; for(const f of Object.keys(t)) if(Array.isArray(t[f])) t[f]=[]; t.why=null; }
  return q; };
const E=empty(P), res=[];
for(const tf of ["1","5","15","1c","5c","15c","10","30"]) for(const narrow of [false,true]) res.push([tf,narrow,tcSectionHtml(E,{tf,narrow})]);
// the same payload through the page's own repaint of the section
window.location={hash:"",pathname:"/",search:""}; renderTslaChart({tsla:E,at:Date.now()});
__out={res,open:E.open_px,up:E.trigger_up,dn:E.trigger_down,body:__els["tsla-chart-body"].innerHTML,line:__els["sum-chart"].innerHTML};""", tmp_path, {"/api/tsla_chart": golden()})
    assert out["open"] and out["up"] and out["dn"], "the payload must keep its price lines, or the test cannot tell a guard from a missing domain"
    for tf, narrow, html in out["res"]:
        assert "<svg" not in html and "ch-ytick" not in html and "ch-xtick" not in html and "tc-vg" not in html, (tf, narrow, "axes were drawn around no bars")
        assert 'class="chempty"' in html and "no final" in html and "-minute bars yet" in html, (tf, narrow, html[:300])
        assert "tc-grid" not in html
    assert "<svg" not in out["body"] and "ch-ytick" not in out["body"] and "no final" in out["body"], out["body"][:300]


def test_the_switch_was_drawn_above_a_chart_that_was_not_available(tmp_path):
    """Mutant M19 of the first run: `available: false` (the loop has no tape, the rule has not prepared its inputs) must draw the stated reason and NO switch: a row of
    timeframe links above a sentence that says there is no chart invites a click that changes nothing."""
    out = run("""
window.location={hash:"",pathname:"/",search:""};
const off=JSON.parse(JSON.stringify(P)); off.available=false; off.why="the loop has not published the one-minute tape yet";
renderTslaChart({tsla:off,at:Date.now()});
const bad=__els["tsla-chart-body"].innerHTML;
renderTslaChart({tsla:JSON.parse(JSON.stringify(P)),at:Date.now()});
__out={bad,good:__els["tsla-chart-body"].innerHTML};""", tmp_path, {"/api/tsla_chart": golden()})
    assert "the loop has not published the one-minute tape yet" in out["bad"]
    assert "tc-sw" not in out["bad"] and 'class="tcl' not in out["bad"], "a switch row was drawn above a chart that is not there"
    assert "tc-sw" in out["good"] and out["good"].count('class="tcl') >= 7, "the control: an available chart draws the switch"


def test_the_browser_check_never_visited_the_chart_section():
    """The first mutant run's survivor M16: `scripts/verify_ui.py` visits the groups it lists in `TABS`; a list without `sec-chart` opens no chart section and
    checks none of its rows. The list must be the page's own section list, in the page's order, and the chart's rows must be in `PANELS`."""
    import ast

    tree = ast.parse(Path("scripts/verify_ui.py").read_text(encoding="utf-8"))
    consts = {t.id: ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name) and t.id in ("TABS", "PANELS")}
    sections = re.findall(r'"(sec-[a-z]+)"', re.search(r"const SECTIONS=\[([^\]]*)\]", PAGE).group(1))
    assert list(consts["TABS"]) == sections, "TABS is not the page's SECTIONS"
    assert "sec-chart" in consts["TABS"]
    ids = {row[1] for row in consts["PANELS"]}
    assert {"sum-chart", "sec-age-chart", "tsla-chart-body"} <= ids, ids
