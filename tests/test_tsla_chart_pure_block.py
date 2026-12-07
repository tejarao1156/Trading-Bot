"""The Tesla chart, part P1 (7 Dec 2026): one marked block of PURE functions in the page and one marked CSS block.

The block draws a payload (the route `tsla_chart`: see `tests/_tsla_chart_fixture.py`) as strings. It builds no element, reads no
address, sends no request, adds no listener and builds no link: the wiring is part P2. The tests run the page's own script in node
(``tests/page_harness.run_page``), so the block uses the page's own `esc`, `chN`, `chDomain`, `chFrame` and `ET_PARTS`, and one test
runs the block alone in a bare context to show that it needs no DOM.

Each test is named after the mistake it guards, and each was shown to fail with the defect put back (the mutants of the hand-off).
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from tests._tsla_chart_fixture import GOLDEN, HAND, build_payload, load_payload
from tests.page_harness import js, run_page

INDEX = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"
JS_BEGIN = "// ===== tsla chart (pure functions) ====="
JS_END = "// ===== end of tsla chart ====="
CSS_BEGIN = "/* ===== tsla chart (css) ===== */"
CSS_END = "/* ===== end of tsla chart (css) ===== */"


def page() -> str:
    return INDEX.read_text(encoding="utf-8")


def block() -> str:
    t = page()
    assert t.count(JS_BEGIN) == 1 and t.count(JS_END) == 1, "the chart block's markers must each appear once"
    a, b = t.index(JS_BEGIN), t.index(JS_END)
    assert a < b
    return t[a:b + len(JS_END)]


def css_block() -> str:
    t = page()
    assert t.count(CSS_BEGIN) == 1 and t.count(CSS_END) == 1, "the chart CSS block's markers must each appear once"
    return t[t.index(CSS_BEGIN):t.index(CSS_END) + len(CSS_END)]


def hand() -> dict:
    """The hand fixture, always (the tests with counts in them are written for it)."""
    return copy.deepcopy(json.loads(HAND.read_text(encoding="utf-8")))


def run(body: str, tmp_path, payload=None, tz: str = "Asia/Tokyo"):
    """Run ``body`` in the page's script with ``P`` (the payload) in scope. ``__out`` is the result."""
    p = hand() if payload is None else payload
    return run_page(f"__responses={js({})};\nconst P={js(p)};\n{body}", tmp_path=tmp_path, tz=tz)


def svg_of(out_html: str) -> str:
    m = re.search(r"<svg.*?</svg>", out_html, re.S)
    assert m, "no <svg> in the section's html"
    return m.group(0)


# ----------------------------------------------------------------------------- where the block sits, and what it may not do
def test_the_chart_block_sat_in_the_wrong_place():
    t = page()
    assert t.index(JS_END) < t.index("function renderGraphs("), "the block belongs right before function renderGraphs("
    between = t[t.index(JS_END) + len(JS_END):t.index("function renderGraphs(")]
    assert between.strip() == "", "nothing may sit between the block and renderGraphs"
    assert t.index(CSS_BEGIN) < t.index(CSS_END) < t.index("</style>")


def test_the_chart_block_touched_the_dom_or_sent_a_request():
    b = block()
    code = re.sub(r"//.*$", "", b, flags=re.M)
    for pat, what in ((r"\bdocument\b", "document"), (r"(?<![.\w])window\b", "window"), (r"\bfetch\(", "fetch("),
                      (r"addEventListener", "addEventListener"), (r"\.innerHTML\s*=", "an innerHTML assignment"),
                      (r"querySelector", "querySelector"), (r"\.on[a-z]+\s*=", "an on-handler"), (r"\blocation\b", "location"),
                      (r"localStorage|sessionStorage", "storage"), (r"setInterval|setTimeout", "a timer"),
                      (r"XMLHttpRequest|sendBeacon|WebSocket|EventSource", "a transport"),
                      (r"scrollTo|scrollIntoView|history\.", "a scroll or history call"), (r"navLink|applyTab|keepOpen", "page wiring"),
                      (r"<a[\s>]", "a link"), (r"<button|<form|<input|<select|<textarea", "a control"),
                      (r"\bmethod\s*:|\bbody\s*:|\bheaders\s*:", "a request option")):
        assert not re.search(pat, code), f"the pure chart block contains {what}"


def test_the_chart_block_needed_a_dom_to_run(tmp_path):
    """The block alone, in a bare vm context that has NO document, window or fetch, given only the page's own pure helpers,
    gives the same html as the page does. A touch of the DOM would throw a ReferenceError."""
    src = block()
    body = f"""
const vm=require('vm');
const sandbox={{esc,chN,chR,chDomain,chScaleY,chYAxis,chSvg,chFrame,ET_PARTS,money,Date,Intl,Math,Number,String,Array,Map,Object,JSON,RegExp,isFinite}};
vm.createContext(sandbox);
vm.runInContext({js(src)}+"\\n;globalThis.__tc={{tcSectionHtml,tcSectionLine,tcValuesBox,tcRedrawKey}};",sandbox);
const o={{tf:"5c",narrow:false,readAt:1000,nowMs:2000}};
const bare=sandbox.__tc.tcSectionHtml(P,o), inPage=tcSectionHtml(P,o);
__out={{same:bare===inPage,len:bare.length,line:JSON.stringify(sandbox.__tc.tcSectionLine(P))===JSON.stringify(tcSectionLine(P)),
        noDocument:typeof sandbox.document==="undefined"&&typeof sandbox.window==="undefined"&&typeof sandbox.fetch==="undefined"}};"""
    out = run(body, tmp_path)
    assert out["noDocument"] and out["same"] and out["line"] and out["len"] > 2000, out


def test_the_chart_css_used_a_colour_that_is_not_a_token():
    css = css_block()
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", css), "the chart CSS may use var(--token) colours only"
    for sel, decl in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if re.search(r"var\(--good\)", decl):
            assert re.search(r"\.tc-mk\.pos", sel), f"green outside a round-trip net mark: {sel.strip()}"
        if re.search(r"var\(--(bad|alarm)\)", decl):   # red also means "act": the strip's fault tick may use it, nothing else may
            assert re.search(r"\.tc-mk\.neg|\.tc-g-fault", sel), f"red outside a net mark or a fault tick: {sel.strip()}"


def test_the_macd_histogram_was_drawn_in_money_colours(tmp_path):
    css = css_block()
    for cls in ("tc-h-up", "tc-h-dn", "tc-macd", "tc-sig", "tc-rsi", "tc-g-pass", "tc-g-no", "tc-g-data", "tc-fill", "tc-px", "tc-def"):
        rules = [d for s, d in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if cls in s]
        assert rules, f"no CSS rule for .{cls}"
        assert all("--good" not in d and "--bad" not in d and "--alarm" not in d for d in rules), cls
    out = run("""
const svg=tcSectionHtml(P,{tf:"1"});
const cls=[...svg.matchAll(/<rect class="(tc-h-[a-z]+)"/g)].map(m=>m[1]);
__out={cls:[...new Set(cls)],n:cls.length,anyMoney:/(good|bad|pos|neg)/.test(cls.join(" "))};""", tmp_path)
    assert set(out["cls"]) <= {"tc-h-up", "tc-h-dn"} and out["n"] > 20 and not out["anyMoney"], out


# ----------------------------------------------------------------------------- one x scale, gaps, time
def test_the_panels_drew_one_bar_at_two_times(tmp_path):
    """Every bar sits at ONE x on all four panels: the hover crosshair, the price, MACD and RSI dots, the histogram bar and the
    gate tick of a bar share the x the one scale gives its end."""
    out = run("""
const geo=tcGeo(false), xf=tcXFn(P.session,geo), tfo=P.timeframes["1"];
const html=tcSectionHtml(P,{tf:"1"});
const hv=[...html.matchAll(/<g class="tc-hv" data-i="(\\d+)">(.*?)<\\/g><title>/gs)];
const rows=[];
for(const m of hv){
  const j=Number(m[1]), x=chR(xf(Date.parse(tfo.end[j])));
  const cross=Number(/class="tc-cross" x1="([\\d.]+)"/.exec(m[2])[1]);
  const dots=[...m[2].matchAll(/<circle cx="([\\d.]+)"/g)].map(d=>Number(d[1]));
  rows.push({j,x,cross,dots});
}
const hist=[...html.matchAll(/<rect class="tc-h-(?:up|dn)" x="([\\d.]+)" y="[\\d.]+" width="([\\d.]+)"/g)].map(m=>Number(m[1])+Number(m[2])/2);
__out={rows:rows.slice(0,72),nHist:hist.length,histEq:hist.slice(0,5),first:rows.slice(0,5)};""", tmp_path)
    assert len(out["rows"]) == 72
    for r in out["rows"]:
        assert abs(r["cross"] - r["x"]) < 0.011, r
        assert r["dots"], r
        assert all(abs(d - r["x"]) < 0.011 for d in r["dots"]), r
    xs = {r["j"]: r["x"] for r in out["rows"]}
    # the histogram bar's centre is the bar's x (bars start after the warm-up of the fixture, none of the first 5 is a gap)
    for h, j in zip(out["histEq"], range(5), strict=False):
        assert abs(h - xs[j]) < 0.02, (h, xs[j])


def test_the_gate_tick_and_the_axis_used_another_x_scale(tmp_path):
    out = run("""
const geo=tcGeo(false), xf=tcXFn(P.session,geo);
const html=tcSectionHtml(P,{tf:"5"});
const ticks=[...html.matchAll(/<rect class="tc-g tc-g-([a-z]+)" x="([\\d.]+)"/g)].map(m=>({kind:m[1],x:Number(m[2])+1}));
const ends=P.timeframes["5"].end.map(e=>chR(xf(Date.parse(e))));
const ax=[...html.matchAll(/<text class="ch-xtick" x="([\\d.]+)"[^>]*>([^<]*)<\\/text>/g)].map(m=>({x:Number(m[1]),t:m[2]}));
__out={ticks,ends,ax,x1000:chR(xf(Date.parse("2026-12-07T10:00:00-05:00")))};""", tmp_path)
    assert out["ticks"], "no gate ticks"
    for t in out["ticks"]:
        assert any(abs(t["x"] - e) < 0.011 for e in out["ends"]) or t["x"] > out["ends"][-1], t   # on a candle end, or after the newest bar
    assert [a["t"] for a in out["ax"]][:3] == ["09:30", "10:30", "11:30"], out["ax"]
    # the 10:30 hour tick is where the one scale puts 10:30 (09:30 is the left edge, 10:30 is 60 of 390 minutes in)
    assert abs(out["ax"][1]["x"] - (62 + 60 / 390 * (1000 - 62 - 16))) < 0.011, out["ax"]
    assert out["x1000"] > out["ax"][0]["x"]


def test_a_gap_was_drawn_as_a_zero(tmp_path):
    p = hand()
    t1 = p["timeframes"]["1"]
    t1["macd"][30] = None
    t1["signal"][30] = None
    t1["rsi"][31] = None
    t1["c"][20] = None
    out = run("""
const geo=tcGeo(false), xf=tcXFn(P.session,geo), tfo=P.timeframes["1"];
const pts=tcPoints(tfo,"macd",xf), sy=chScaleY(chDomain(-1,1,{zero:true}),282,392);
const d=tcPath(pts,sy);
const html=tcSectionHtml(P,{tf:"1"});
const hv=m=>[...html.matchAll(/<g class="tc-hv" data-i="(\\d+)">(.*?)<\\/g><title>/gs)].find(x=>Number(x[1])===m);
const circles=j=>[...hv(j)[2].matchAll(/<circle/g)].length;
const rsiPath=/<path class="tc-rsi" d="([^"]*)"/.exec(html)[1];
__out={movesMacd:(d.match(/M/g)||[]).length,zeroY:chR(sy.px(0)),hasZeroPoint:new RegExp("L[\\\\d.]+ "+chR(sy.px(0))+"(?!\\\\d)").test(d),
 circ29:circles(29),circ30:circles(30),circ20:circles(20),rsiM:(rsiPath.match(/M/g)||[]).length,
 box:tcValuesBox(Object.assign({},P,{timeframes:Object.assign({},P.timeframes,{"1":Object.assign({},tfo,{now:Object.assign({},tfo.now,{rsi:null,macd:null})})})}))};""", tmp_path, p)
    assert out["movesMacd"] >= 2, "the MACD line was joined across a missing value"
    assert not out["hasZeroPoint"], "a missing MACD value was drawn at the zero line"
    assert out["circ30"] == 2 and out["circ29"] == 3, out   # bar 30 has no MACD dot (price and RSI only), bar 29 has all three
    assert out["circ20"] == 2, "a bar with no close got a price dot"
    assert out["rsiM"] >= 2
    assert "—" in out["box"]


def test_a_value_of_zero_was_taken_for_a_gap(tmp_path):
    p = hand()
    p["timeframes"]["1"]["hist"][33] = 0
    p["timeframes"]["1"]["macd"][33] = 0.0
    out = run("""
const html=tcSectionHtml(P,{tf:"1"});
const hv=[...html.matchAll(/<g class="tc-hv" data-i="(\\d+)">(.*?)<\\/g><title>/gs)].find(x=>Number(x[1])===33);
const bars=[...html.matchAll(/<rect class="tc-h-(?:up|dn)"/g)].length;
__out={macdDot:(hv[2].match(/<circle/g)||[]).length,bars,n:P.timeframes["1"].hist.filter(v=>v!==null).length};""", tmp_path, p)
    assert out["macdDot"] == 3, "a MACD value of exactly zero is a value, not a gap"
    assert out["bars"] == out["n"], out


def test_a_timestamp_was_drawn_in_utc(tmp_path):
    """The viewer's zone is Tokyo and the payload is written in UTC: every time drawn is still Eastern."""
    p = hand()
    s = json.dumps(p)
    s = s.replace("-05:00", "Z")
    # shift each offset-free instant by five hours so it is the same moment written in UTC
    def to_utc(m):
        import datetime as dt
        t = dt.datetime.fromisoformat(m.group(0)) + dt.timedelta(hours=5)
        return t.strftime("%Y-%m-%dT%H:%M:%S")
    s = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?=Z)", to_utc, s)
    pz = json.loads(s)
    out = run("""
const html=tcSectionHtml(P,{tf:"5"});
const ax=[...html.matchAll(/class="ch-xtick"[^>]*>([^<]*)<\\/text>/g)].map(m=>m[1]);
__out={ax,evening:tcHM(Date.parse("2026-12-08T01:30:00Z")),midnight:tcHM(Date.parse("2026-12-07T05:00:00Z")),
 asof:/newest final 1-minute bar ([\\d:]+) ET/.exec(html)[1],hov:/<title>(\\d\\d:\\d\\d) ET · O /.exec(html)[1]};""", tmp_path, pz, tz="Asia/Tokyo")
    # the WHOLE axis is the Eastern hour ticks of the session (09:30 to 16:00, the close as the last label). A UTC drawing of the same payload would read 14:30 ... 21:00
    # and a Tokyo one 23:30 ...; a single tick such as "14:30" is a real Eastern tick (the first build asserted its absence and failed for that), so the list is compared whole.
    assert out["ax"] == ["09:30", "10:30", "11:30", "12:30", "13:30", "14:30", "15:30", "16:00"], out["ax"]
    assert out["evening"] == "20:30" and out["midnight"] == "00:00"
    assert out["asof"] == "10:42"
    assert "09:30" <= out["hov"] < "16:00", out["hov"]        # a UTC hover would read 14:30 or later


def test_a_half_day_chart_ran_to_1600(tmp_path):
    p = hand()
    p["session"]["close"] = "2026-11-27T13:00:00-05:00"
    p["session"]["open"] = "2026-11-27T09:30:00-05:00"
    out = run("""
const geo=tcGeo(false), xf=tcXFn(P.session,geo);
const html=tcSectionHtml(P,{tf:"5"});
const ax=[...html.matchAll(/class="ch-xtick"[^>]*>([^<]*)<\\/text>/g)].map(m=>m[1]);
__out={ax,xClose:chR(xf(xf.close)),right:geo.w-geo.r,late:xf(Date.parse("2026-11-27T13:00:01-05:00"))};""", tmp_path, p)
    assert out["ax"][-1] == "13:00" and "16:00" not in out["ax"], out["ax"]
    assert abs(out["xClose"] - out["right"]) < 0.011 and out["late"] is None


def test_the_x_scale_gave_a_time_outside_the_session_a_place(tmp_path):
    out = run("""
const xf=tcXFn(P.session,tcGeo(false));
__out={before:xf(Date.parse("2026-12-07T09:29:59-05:00")),after:xf(Date.parse("2026-12-07T16:00:01-05:00")),nul:xf(null),open:xf(xf.open),
 bad:tcXFn({open:"x",close:"y"},tcGeo(false)),none:tcXFn(null,tcGeo(false)),inverted:tcXFn({open:"2026-12-07T16:00:00-05:00",close:"2026-12-07T09:30:00-05:00"},tcGeo(false))};""", tmp_path)
    assert out["before"] is None and out["after"] is None and out["nul"] is None and out["open"] == 62
    assert out["bad"] is None and out["none"] is None and out["inverted"] is None


# ----------------------------------------------------------------------------- display only, labels, colours of money
def test_the_10_and_30_minute_views_were_called_part_of_the_rule(tmp_path):
    out = run("""
const box=tcValuesBox(P);
const rows=[...box.matchAll(/<tr><td>(\\d+)-minute( <span class="tc-disp">[^<]*<\\/span>)?<\\/td>/g)].map(m=>({k:m[1],disp:!!m[2],text:m[2]||""}));
const forced=JSON.parse(JSON.stringify(P)); forced.timeframes["10"].in_rule=true; forced.timeframes["30"].in_rule=true;
const box2=tcValuesBox(forced);
__out={rows,still:[...box2.matchAll(/(\\d+)-minute <span class="tc-disp">/g)].map(m=>m[1])};""", tmp_path)
    got = {r["k"]: r["disp"] for r in out["rows"]}
    assert got == {"1": False, "5": False, "10": True, "15": False, "30": True}, got
    assert all(r["text"] == ' <span class="tc-disp">display only, not used by the F2 rule</span>' for r in out["rows"] if r["disp"])
    assert out["still"] == ["10", "30"], "10 and 30 minutes are display only whatever a payload says about the rule"


def test_a_net_mark_used_money_colours_without_a_served_net(tmp_path):
    out = run("""
const mk=(net)=>{ const q=JSON.parse(JSON.stringify(P)); q.fills.marks=[{at:"2026-12-07T10:30:00-05:00",side:"sell",price:4.9,occ:"X",contract_words:"w",reason:"r",rule:null,net}];
  const html=tcSectionHtml(q,{tf:"5"}); const m=/<text class="(tc-mk[^"]*)"/.exec(html); return m?m[1]:null; };
const buy=(()=>{ const q=JSON.parse(JSON.stringify(P)); q.fills.marks=[{at:"2026-12-07T10:00:00-05:00",side:"buy",price:4,occ:"X",contract_words:"w",reason:null,rule:null,net:12}];
  return /<text class="(tc-mk[^"]*)"/.exec(tcSectionHtml(q,{tf:"5"}))[1]; })();
__out={win:mk(12.5),loss:mk(-3),flat:mk(0),none:mk(null),missing:mk(undefined),buy};""", tmp_path)
    assert "pos" in out["win"].split() and "neg" in out["loss"].split()
    for k in ("flat", "none", "missing"):
        assert not ({"pos", "neg"} & set(out[k].split())), f"{k}: {out[k]}"
    assert not ({"pos", "neg"} & set(out["buy"].split())), "a buy mark carries no money colour"


def test_a_filled_minute_was_drawn_as_a_real_bar(tmp_path):
    out = run("""
const html=tcSectionHtml(P,{tf:"1"});
const fill=(html.match(/class="tc-fill"/g)||[]).length;
const table=html.slice(html.indexOf('<details class="tc-bars"'));
const rowsFilled=(table.match(/<tr class="tc-filled/g)||[]).length, rowsNoRule=(table.match(/ tc-norule/g)||[]).length;
const t10=/<title>([^<]*flat-filled[^<]*)<\\/title>/.exec(html);
const t55=[...html.matchAll(/<title>([^<]*the rule had no bar at this instant[^<]*)<\\/title>/g)].length;
__out={fill,rowsFilled,rowsNoRule,t10:t10&&t10[1],t55};""", tmp_path)
    assert out["fill"] == 1 and out["rowsFilled"] == 1, out         # one flat-filled minute: one axis tick, one marked table row
    assert out["rowsNoRule"] == 2 and out["t55"] == 2, out           # two bars the rule had no bar for
    assert "1 minute(s) flat-filled" in out["t10"]


def test_candles_were_drawn_thinner_than_a_pixel(tmp_path):
    out = run("""
const wide=tcGeo(false), nar=tcGeo(true);
const px=g=>tcBarPx(tcXFn(P.session,g),1);
const c1n=tcSectionHtml(P,{tf:"1c",narrow:true}), c1w=tcSectionHtml(P,{tf:"1c",narrow:false}), c5n=tcSectionHtml(P,{tf:"5c",narrow:true});
const l5=tcSectionHtml(P,{tf:"5",narrow:false});
__out={pxN:px(nar),pxW:px(wide),thin1:tcDrawStyle("candles",1.99),edge:tcDrawStyle("candles",2),line:tcDrawStyle("line",50),
 c1nCandles:(c1n.match(/class="tc-cup"|class="tc-cdn"/g)||[]).length,c1nNote:c1n.includes("Drawn as a line: a bar is under 2 px wide"),c1nPath:c1n.includes('class="tc-px"'),
 c1wCandles:(c1w.match(/class="tc-cup"|class="tc-cdn"/g)||[]).length,c1wNote:c1w.includes("Drawn as a line"),
 c5nCandles:(c5n.match(/class="tc-cup"|class="tc-cdn"/g)||[]).length,l5Candles:(l5.match(/class="tc-cup"|class="tc-cdn"/g)||[]).length,l5Note:l5.includes("Drawn as a line")};""", tmp_path)
    assert out["pxN"] < 2 <= out["pxW"]
    assert out["thin1"] == "line" and out["edge"] == "candles" and out["line"] == "line"
    assert out["c1nCandles"] == 0 and out["c1nNote"] and out["c1nPath"], "a bar under 2 px wide must be a line, with the caption"
    assert out["c1wCandles"] == 72 and not out["c1wNote"]
    assert out["c5nCandles"] == 14 and out["l5Candles"] == 0 and not out["l5Note"]


def test_up_and_down_candles_were_not_told_apart(tmp_path):
    out = run("""
const html=tcSectionHtml(P,{tf:"5c"});
const up=(html.match(/class="tc-cup"/g)||[]).length, dn=(html.match(/class="tc-cdn"/g)||[]).length;
const t=P.timeframes["5"]; let eu=0,ed=0; for(let j=0;j<t.c.length;j++){ if(t.c[j]>=t.o[j]) eu++; else ed++; }
__out={up,dn,eu,ed,wicks:(html.match(/class="tc-wick"/g)||[]).length};""", tmp_path)
    assert out["up"] == out["eu"] and out["dn"] == out["ed"] and out["wicks"] == 14 and out["up"] and out["dn"]
    css = css_block()
    assert re.search(r"\.tc-cup\{[^}]*fill:var\(--bg\)", css), "up candles are hollow"
    assert re.search(r"\.tc-cdn\{[^}]*fill:var\(--dim\)", css), "down candles are filled"


# ----------------------------------------------------------------------------- the section line, the key, the choices
def test_the_chart_section_line_drew_a_dollar_figure(tmp_path):
    out = run("""
const a=tcSectionLine(P);
const s=JSON.parse(JSON.stringify(P)); s.stale=true; s.stale_why="the newest bar is 300 s old";
const cl=JSON.parse(JSON.stringify(P)); cl.session.in_session=false;
const un=JSON.parse(JSON.stringify(P)); un.available=false; un.why="the rule prepares its inputs at the open";
const lines=[a,tcSectionLine(s),tcSectionLine(cl),tcSectionLine(un),tcSectionLine(null),tcSectionLine(undefined),tcSectionLine({}),tcSectionLine(7)];
__out={lines};""", tmp_path)
    for ln in out["lines"]:
        assert "$" not in ln["text"], ln
        assert ln["cls"] in ("", "warn"), f"no green or red in a section line: {ln}"
    a, stale, closed, unavail, none = out["lines"][:5]
    assert a["text"].startswith("TSLA +") and "from the 09:30 open" in a["text"] and "newest 1-min bar 10:42 (38 s old)" in a["text"]
    assert "F2 today: 1 pass" in a["text"] and "last: no bars at the last cycle" in a["text"]   # chart fix round 1, S2: the section line shows the gate's own last record, not the recomputed verdict and a["cls"] == ""
    assert stale["cls"] == "warn" and closed["text"].startswith("market closed: the session of 2026-12-07") and closed["cls"] == ""
    assert "inputs at the open" in unavail["text"] and none["cls"] == "warn" and "does not serve the chart" in none["text"]


def test_a_money_word_reached_the_section_line_from_the_payload():
    css = css_block()
    assert not re.search(r"\.tc-(hd|head)[^{]*\{[^}]*var\(--(good|bad)\)", css)


def test_the_chart_was_redrawn_on_every_poll(tmp_path):
    out = run("""
const k=(p,tf,n)=>tcRedrawKey(p,tcParseTf(tf),n);
const base=k(P,null,false);
const poll=JSON.parse(JSON.stringify(P)); poll.tape_age_s=44; poll.newest_bar_age_s=44; poll.cycle_age_s=42;    // a poll with nothing new: ages only
const newBar=JSON.parse(JSON.stringify(P)); newBar.newest_bar_end="2026-12-07T10:43:00-05:00";
const newCycle=JSON.parse(JSON.stringify(P)); newCycle.cycle_at="2026-12-07T10:44:00-05:00";
const stale=JSON.parse(JSON.stringify(P)); stale.stale=true; stale.stale_why="x";
const off=JSON.parse(JSON.stringify(P)); off.available=false;
__out={same:k(poll,null,false)===base,again:k(P,null,false)===base,bar:k(newBar,null,false)!==base,cycle:k(newCycle,null,false)!==base,
 tf:k(P,"1",false)!==base,style:k(P,"5c",false)!==base,narrow:k(P,null,true)!==base,stale:k(stale,null,false)!==base,off:k(off,null,false)!==base,
 none:typeof k(null,null,false)==="string",undef:typeof k(undefined,"15c",true)==="string",
 parsedForm:tcRedrawKey(P,"15c",false)===k(P,"15c",false)};""", tmp_path)
    assert all(out.values()), out


def test_the_default_timeframe_had_two_addresses(tmp_path):
    out = run("""
const ids=v=>JSON.stringify(tcParseTf(v));
const ch=cur=>tcChoices(cur).map(c=>[c.group,c.text,c.patch,c.on]);
__out={nul:ids(null),empty:ids(""),und:ids(undefined),five:ids("5"),m5:ids("5m"),two:ids("2"),tsla:ids("tsla=5"),list:ids("1,5"),c15:ids("15c"),c30:ids("30c"),one:ids("1"),
 def:ch(null),from15c:ch("15c"),from1:ch("1"),from5c:ch("5c")};""", tmp_path)
    assert out["nul"] == out["empty"] == out["und"] == '{"tf":"5","style":"line","known":true}'
    for bad in ("five", "m5", "two", "tsla", "list"):
        assert out[bad] == '{"tf":"5","style":"line","known":false}', f"{bad}: {out[bad]} (tf=5 is refused: the 5-minute line has no address)"
    assert out["c15"] == '{"tf":"15","style":"candles","known":true}' and out["c30"] == '{"tf":"30","style":"candles","known":true}'
    # the default has NO value: "5m" with "line" is the absent key, "5m" from candles is "5c"
    assert ["timeframe", "5m", None, True] in out["def"] and ["style", "line", None, True] in out["def"]
    assert ["timeframe", "5m", "5c", False] in out["from15c"] and ["style", "line", "15", False] in out["from15c"] and ["style", "candles", "15c", True] in out["from15c"]
    assert ["timeframe", "10m", "10", False] in out["from1"] and ["timeframe", "1m", "1", True] in out["from1"]
    assert ["timeframe", "5m", "5c", True] in out["from5c"] and ["style", "line", None, False] in out["from5c"]
    patches = {c[2] for c in out["def"] + out["from15c"] + out["from1"] + out["from5c"]} - {None}
    allowed = {"1", "10", "15", "30", "1c", "5c", "10c", "15c", "30c"}
    assert patches <= allowed, f"a choice named an address outside the grammar: {patches - allowed}"


def test_a_chart_link_was_built_outside_navlink(tmp_path):
    """The block builds no link at all: the choices are data (group, text, address value), and P2 turns them into links through
    navLink, the one builder the lock allows."""
    out = run("""
const html=tcSectionHtml(P,{tf:"5c"})+tcValuesBox(P)+tcSectionLine(P).text;
__out={a:/<a[\\s>]/.test(html),href:/href=/.test(html),dt:/data-tab/.test(html),choices:tcChoices("5c").every(c=>typeof c.patch==="string"||c.patch===null)};""", tmp_path)
    assert out == {"a": False, "href": False, "dt": False, "choices": True}


def test_an_unknown_timeframe_address_drew_a_chart_in_silence(tmp_path):
    out = run("""
const html=tcSectionHtml(P,{tf:"7"});
__out={svg:html.includes("<svg"),note:html.includes("The address names a timeframe this chart does not have; the default is drawn."),five:html.includes("5-minute line")};""", tmp_path)
    assert out["svg"] and out["note"] and out["five"]


# ----------------------------------------------------------------------------- not served, not available, stale
def test_a_chart_route_that_answered_404_was_drawn_as_an_empty_chart(tmp_path):
    out = run("""
const outs=[tcSectionHtml(null,{}),tcSectionHtml(undefined,{tf:"5"}),tcSectionHtml(7,{}),tcSectionHtml("x",{})];
const bad=[{},{timeframes:{}},{session:{open:"2026-12-07T09:30:00-05:00",close:"2026-12-07T16:00:00-05:00"}},{available:true,timeframes:{"5":{end:[]}}}].map(q=>tcSectionHtml(q,{tf:"5"}));
const off=tcSectionHtml({available:false,why:"the rule prepares its inputs at the open, 09:30 ET",session:{in_session:false,date:"2026-12-07"}},{tf:"5"});
__out={outs,bad,off};""", tmp_path)
    for h in out["outs"]:
        assert "does not serve the chart yet; it appears after the next restart" in h and "<svg" not in h and "ch-ytick" not in h
    assert 'class="tc-ns"' in out["outs"][0]
    for h in out["bad"]:
        assert "<svg" not in h and "ch-ytick" not in h and 'class="chempty"' in h, "a payload with nothing to draw must be a sentence, not axes"
    assert "the rule prepares its inputs at the open, 09:30 ET" in out["off"] and "<svg" not in out["off"]


def test_a_stale_chart_was_drawn_as_current(tmp_path):
    out = run("""
const f=(mut,o)=>{ const q=JSON.parse(JSON.stringify(P)); mut(q); return tcSectionHtml(q,o||{tf:"5",readAt:1234}); };
const s1=f(q=>{ q.stale=true; q.stale_why="not current: the newest bar is 130 s old; the F2 gate refuses on it (stale_bar)"; });
const s2=f(q=>{ q.cycle_age_s=400; });
const s3=f(q=>{ q.cycle_age_s=170; });
const closed=f(q=>{ q.session.in_session=false; q.stale=true; q.stale_why="old"; });
const fresh=f(q=>{});
__out={s1:s1.includes('class="chstale"')&&s1.includes("stale_bar"),s2:s2.includes('class="chstale"')&&s2.includes("the bot&#39;s last cycle was 7 min ago"),
 s3:s3.includes("chstale"),closed:closed.includes("chstale"),closedWords:closed.includes("market closed: the session of 2026-12-07"),fresh:fresh.includes("chstale"),
 readAt:fresh.includes('data-read-at="1234"'),caption:fresh.includes("This is not a live tick chart")};""", tmp_path)
    assert out["s1"] and out["s2"], out
    assert not out["s3"] and not out["fresh"], "a current chart must not be marked stale"
    assert not out["closed"] and out["closedWords"], "out of session is 'market closed', grey, never 'not current'"
    assert out["readAt"] and out["caption"]


# ----------------------------------------------------------------------------- the values, the strip, the table
def test_the_values_box_and_the_chart_disagreed(tmp_path):
    out = run("""
const box=tcValuesBox(P);
const html=tcSectionHtml(P,{tf:"5"});
const t=P.timeframes["5"], n=t.now;
const lastHover=[...html.matchAll(/<title>([^<]*)<\\/title>/g)].map(m=>m[1]).filter(x=>x.indexOf("10:40 ET")===0);
const row5=/<tr><td>5-minute<\\/td>(.*?)<\\/tr>/s.exec(box)[1];
__out={lastHover,row5,close:n.close.toFixed(2),rsi:n.rsi.toFixed(1),vwap:n.vwap.toFixed(2),hist:n.hist.toFixed(3),last:t.end.length-1,def:/<text class="tc-def"[^>]*>([^<]*)</.exec(html)[1]};""", tmp_path)
    ht = out["lastHover"][0]
    for v in (f"C {out['close']}", f"VWAP {out['vwap']}", f"hist {out['hist']}", f"RSI {out['rsi']}"):
        assert v in ht, (v, ht)
    for v in (out["close"], out["vwap"], out["hist"], out["rsi"]):
        assert v in out["row5"], (v, out["row5"])
    assert f"TSLA {out['close']}" in out["def"] and "10:40 ET" in out["def"]


def test_the_hover_readout_disagreed_with_the_served_values(tmp_path):
    out = run("""
const html=tcSectionHtml(P,{tf:"1"});
const t=P.timeframes["1"];
const ro=[...html.matchAll(/<text class="tc-ro"[^>]*>([^<]*)<\\/text>/g)].map(m=>m[1]);
const tt=[...html.matchAll(/<g class="tc-hv" data-i="(\\d+)">.*?<title>([^<]*)<\\/title><\\/g>/gs)].map(m=>[Number(m[1]),m[2]]);
const bad=[];
for(const [j,title] of tt){
  const f=(a,d)=>t[a][j]==null?"—":Number(t[a][j]).toFixed(d);
  for(const s of ["O "+f("o",2),"H "+f("h",2),"L "+f("l",2),"C "+f("c",2),"VWAP "+f("vwap",2),"MACD "+f("macd",3),"signal "+f("signal",3),"hist "+f("hist",3),"RSI "+f("rsi",1)])
    if(!title.includes(s)) bad.push([j,s,title]);
  if(!ro[j].includes("C "+f("c",2))||!ro[j].includes("RSI "+f("rsi",1))||!ro[j].includes("hist "+f("hist",3))) bad.push([j,"readout",ro[j]]);
}
__out={n:tt.length,nro:ro.length,bad:bad.slice(0,3)};""", tmp_path)
    assert out["n"] == 72 and out["nro"] == 72 and out["bad"] == [], out


def test_the_hover_used_a_listener(tmp_path):
    out = run("""
const html=tcSectionHtml(P,{tf:"1"});
__out={handlers:/\\son[a-z]+\\s*=/.test(html),script:/<script/i.test(html),hv:(html.match(/class="tc-hv"/g)||[]).length};""", tmp_path)
    assert out["handlers"] is False and out["script"] is False and out["hv"] == 72
    css = css_block()
    assert re.search(r"\.tc-hv:hover\s+\.tc-hx\{[^}]*display:block", css), "the hover is CSS only"
    assert re.search(r"\.tc-hx\{[^}]*display:none", css)
    assert re.search(r"\.tc-col\{[^}]*pointer-events:all", css)


def test_the_gate_strip_hid_a_fault_or_drew_it_as_a_refusal(tmp_path):
    out = run("""
const html=tcSectionHtml(P,{tf:"5"});
const g=tcGateGroups(P,P.timeframes["5"],5);
const mk=(kinds,t)=>{ const q=JSON.parse(JSON.stringify(P)); q.gate.marks=kinds.map((kd,i)=>({at:"2026-12-07T10:0"+i+":05-05:00",t:t,code:kd+"_c",kind:kd,words:kd+" words",side:"call"})); return tcGateGroups(q,q.timeframes["5"],5); };
const same=mk(["check","pass","fault","calm"],"10:05");   // one 5-minute candle (10:00-10:05]
const kindOf=k=>mk([k],"10:05")[0].kind;
const tail=mk(["check"],"10:44");                           // after the newest bar (10:40)
const noT=(()=>{ const q=JSON.parse(JSON.stringify(P)); q.gate.marks=[{at:"2026-12-07T10:02:00-05:00",t:null,code:"c",kind:"pass",words:"w",side:null}]; return tcGateGroups(q,q.timeframes["5"],5); })();
__out={n:g.length,kinds:[...new Set(g.map(x=>x.kind))],same:same.map(x=>[x.kind,x.n]),kindOf:Object.fromEntries(["pass","fault","data","unknown","check","calm","no_side","window","bought","weird",null].map(k=>[String(k),kindOf(k)])),
 tail:tail.map(x=>[x.kind,x.ms]),noT:noT.map(x=>[x.kind,x.ms]),titleHasBoth:same[0].lines.length,end1005:Date.parse("2026-12-07T10:05:00-05:00"),end1000:Date.parse("2026-12-07T10:00:00-05:00"),
 faultRect:/class="tc-g tc-g-fault"/.test(html),passRect:/class="tc-g tc-g-pass"/.test(html),dataRect:/class="tc-g tc-g-data"/.test(html),noRect:/class="tc-g tc-g-no"/.test(html)};""", tmp_path)
    assert out["same"] == [["fault", 4]], "one candle, four decisions: one tick, the fault shows, every decision is in the title"
    assert out["titleHasBoth"] == 4
    assert out["kindOf"] == {"pass": "pass", "fault": "fault", "data": "data", "unknown": "data", "check": "no", "calm": "no", "no_side": "no",
                             "window": "no", "bought": "no", "weird": "no", "null": "no"}
    assert out["faultRect"] and out["passRect"] and out["dataRect"] and out["noRect"]
    assert len(out["tail"]) == 1 and out["tail"][0][1] > out["end1005"], "a decision after the newest bar is its own tick"
    assert out["noT"][0][1] == out["end1000"], "a decision with no judged bar is placed by its cycle at 10:02: the last candle that was final then ends at 10:00 (chart fix round 1, S1)"


def test_a_gate_mark_at_a_candle_edge_went_into_the_wrong_candle(tmp_path):
    # 7 Dec 2026 (chart fix round 1, S1): a decision belongs to the last candle that was FINAL when it judged its bar, i.e. the last
    # candle whose end is at or before the judged bar's end `t`. The first build put it in the candle that CONTAINS t (the unfinished one).
    out = run("""
const q=JSON.parse(JSON.stringify(P));
q.gate.marks=[{at:"2026-12-07T10:05:00-05:00",t:"10:05",code:"a",kind:"pass",words:"w",side:null},{at:"2026-12-07T10:07:30-05:00",t:"10:07",code:"b",kind:"check",words:"w",side:null},
              {at:"2026-12-07T10:10:30-05:00",t:"10:10",code:"c",kind:"fault",words:"w",side:null}];
const g5=tcGateGroups(q,q.timeframes["5"],5);
const g1=tcGateGroups(q,q.timeframes["1"],1);
__out={g5:g5.map(x=>[x.ms,x.kind,x.n]),g1:g1.map(x=>[x.ms,x.kind,x.n])};""", tmp_path)
    e1005 = 1796655900000   # 2026-12-07T10:05:00-05:00
    min1 = 60000
    # 10:05 and 10:07 both go to the 10:05 candle (the 10:10 candle was not final at 10:07); 10:10 goes to the 10:10 candle
    assert out["g5"] == [[e1005, "pass", 2], [e1005 + 5 * 60000, "fault", 1]], out["g5"]
    # on the 1-minute chart each mark sits on its own bar
    assert [x[0] for x in out["g1"]] == [e1005, e1005 + 2 * min1, e1005 + 5 * min1], out["g1"]


def test_the_values_box_drew_an_unknown_as_zero(tmp_path):
    out = run("""
const box=tcValuesBox(P);
const r30=/<tr><td>30-minute[^]*?<\\/tr>/.exec(box)[0];
const r15=/<tr><td>15-minute<\\/td>(.*?)<\\/tr>/s.exec(box)[1];
const q=JSON.parse(JSON.stringify(P)); q.timeframes["5"].now.macd=null; q.timeframes["5"].now.rsi=null; q.timeframes["5"].now.change={hist:null,rsi:null}; q.timeframes["5"].now.checks=null;
const box5=/<tr><td>5-minute<\\/td>(.*?)<\\/tr>/s.exec(tcValuesBox(q))[1];
__out={r30,r15,box5,arrows:tcArrow(0.2)+tcArrow(-1)+tcArrow(0)+tcArrow(null)+tcArrow(undefined)+tcArrow("x")};""", tmp_path)
    assert "warm-up: 8 of 180 bars" in out["r30"] and 'colspan="7"' in out["r30"] and "0.000" not in out["r30"]
    assert out["arrows"] == "↑↓→———"
    assert "0.000" not in out["box5"] and "0.0 " not in out["box5"] and out["box5"].count("—") >= 4, out["box5"]
    assert "display only" not in out["r15"]


def test_the_box_checks_were_shown_for_a_timeframe_the_rule_does_not_read(tmp_path):
    out = run("""
const q=JSON.parse(JSON.stringify(P));
for(const k of ["10"]) q.timeframes[k].now.checks={above_open:true,above_vwap:true,macd:true,rsi_ok:true};
const box=tcValuesBox(q);
const cell=k=>/<tr><td>(\\d+)-minute(?: <span[^>]*>[^<]*<\\/span>)?<\\/td>(.*?)<\\/tr>/gs;
const rows=Object.fromEntries([...box.matchAll(/<tr><td>(\\d+)-minute(?: <span[^>]*>[^<]*<\\/span>)?<\\/td>(.*?)<\\/tr>/gs)].map(m=>[m[1],m[2].split("<td>").pop().replace("</td>","")]));
__out={rows,t:tcCheckText({above_open:true,above_vwap:false,macd:null,rsi_ok:true}),n:tcCheckText(null)};""", tmp_path)
    assert out["rows"]["10"] == "—", "10 minutes is display only: no checks"
    assert out["rows"]["1"].startswith("✓ open") and out["rows"]["5"].startswith("✓ open")
    assert out["t"] == "✓ open ✗ vwap ? macd ✓ rsi" and out["n"] == "—"


def test_the_bars_table_was_not_every_bar_newest_first(tmp_path):
    out = run("""
const t1=P.timeframes["1"], t5=P.timeframes["5"];
const h1=tcBarsHtml(P,t1,1), h5=tcBarsHtml(P,t5,5);
const times=h=>[...h.matchAll(/<tr class="[^"]*"><td>([\\d:]+)<\\/td>/g)].map(m=>m[1]);
__out={t1:times(h1),t5:times(h5),cells1:(/<tr class="[^"]*">(.*?)<\\/tr>/s.exec(h1)[1].match(/<td>/g)||[]).length,cells5:(/<tr class="[^"]*">(.*?)<\\/tr>/s.exec(h5)[1].match(/<td>/g)||[]).length,g1:h1.includes("<th>gate</th>"),g5:h5.includes("<th>gate</th>"),keep:h1.includes('data-keep="tsla:bars"')&&h1.includes('data-keep-scroll="tsla:bars"'),
 sum:/<summary>([^<]*)<\\/summary>/.exec(h5)[1],gateCell:/<tr class="[^"]*"><td>10:42<\\/td>.*?<td>([^<]*)<\\/td><\\/tr>/s.exec(h1)[1],empty:tcBarsHtml(P,{end:[]},5).includes("<tbody></tbody>")};""", tmp_path)
    assert len(out["t1"]) == 72 and out["t1"][0] == "10:42" and out["t1"][-1] == "09:31"
    assert out["t5"] == sorted(out["t5"], reverse=True) and len(out["t5"]) == 14 and out["t5"][0] == "10:40"
    assert out["cells1"] == 12 and out["cells5"] == 11, out   # the gate cell is a 1-minute column only
    assert out["g1"] and not out["g5"] and out["keep"] and "14 5-minute bars" in out["sum"] and out["empty"] is True


def test_the_chart_dropped_a_panel(tmp_path):
    out = run("""
const html=tcSectionHtml(P,{tf:"5"});
__out={macd:html.includes("MACD(12,26,9)"),rsi:html.includes("RSI(14, Wilder)")&&html.includes("50: the F2 line"),gate:html.includes('class="tc-pl"')&&html.includes(">F2</text>"),
 price:html.includes('class="tc-px"'),vwap:html.includes('class="tc-vwap"'),open:html.includes("the 09:30 open"),call:html.includes("call side +0.15%"),put:html.includes("put side -0.15%"),
 win:(html.match(/class="tc-win"/g)||[]).length,winText:html.includes("F2 buys only between these lines"),r50:html.includes('class="tc-r50"'),
 buy:html.includes("▲"),sell:html.includes("▼"),figure:html.includes('id="ch-tsla-f2"')&&html.includes('data-chart="tsla-chart"'),
 rsiPath:html.includes('class="tc-rsi" d="M'),yRsi:["0","30","50","70","100"].every(v=>html.includes('data-v="'+v+'"'))};""", tmp_path)
    assert all(v is True or v == 2 for v in out.values()), out


def test_a_second_copy_of_macd_or_rsi_was_written():
    """The page computes no indicator: the block holds no EMA, no Wilder smoothing, no 12/26/9 arithmetic."""
    code = re.sub(r"//.*$", "", block(), flags=re.M)
    for pat in (r"\bema\b", r"\bwilder\b(?!\))", r"\*\s*\(?\s*2\s*/\s*\(", r"alpha", r"avgGain|avgLoss|gains?\b.*losses?\b", r"Math\.(exp|log)\b"):
        assert not re.search(pat, code, re.I), f"the chart block computes an indicator ({pat})"


# ----------------------------------------------------------------------------- strings, sizes, fixtures
def hostile(v, key=""):
    bad = "<img src=x onerror=alert(1)>"
    if isinstance(v, dict):
        return {k: hostile(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [hostile(x, key) for x in v]
    if isinstance(v, str) and not re.match(r"^(\d{4}-\d\d-\d\dT|\d\d:\d\d$)", v):
        return bad + v
    return v


def test_a_server_string_in_the_chart_reached_the_page_as_markup(tmp_path):
    q = hostile(hand())
    q["session"]["date"] = "<b>d</b>2026-12-07"
    q["gate"]["why"] = "<img src=x onerror=alert(1)>gate why"
    q["timeframes"]["30"]["warmup"] = None  # the values box then draws the served 'why', which must be escaped
    out = run("""
const outs=[tcSectionHtml(P,{tf:"1",narrow:false}),tcSectionHtml(P,{tf:"15c",narrow:true}),tcSectionHtml(P,{tf:"30"}),tcValuesBox(P),
  tcBarsHtml(P,P.timeframes["1"],1),tcHeadLines(P),tcSectionLine(P).text];
const closed=JSON.parse(JSON.stringify(P)); closed.session.in_session=false; closed.stale=true;
outs.push(tcSectionHtml(closed,{tf:"5"})); const off=JSON.parse(JSON.stringify(P)); off.available=false; outs.push(tcSectionHtml(off,{tf:"5"}));
const gap=JSON.parse(JSON.stringify(P)); gap.gate.read=false; outs.push(tcSectionLine(gap).text);
outs.push(tcValuesBox(gap));
const un=JSON.parse(JSON.stringify(P)); un.inputs.available=false; outs.push(tcHeadLines(un));
const lines=[tcSectionLine(P).text,tcSectionLine(gap).text,tcSectionLine(closed).text,tcSectionLine(off).text].join("\\n");
__out={joined:outs.join("\\n"),lines,escaped:outs.join("\\n").includes("&lt;img src=x")};""", tmp_path, q)
    j = out["joined"]
    assert "<img" not in j and "onerror=" not in j.replace("&lt;img src=x onerror=", ""), "a served string reached the chart as markup"
    assert "<img" not in out["lines"], "a section line is drawn with innerHTML: its served pieces must be escaped"
    assert "<b>d" not in j and out["escaped"], "the hostile strings must be drawn, escaped"
    assert "<script" not in j.lower()


def test_the_chart_svg_was_too_big_or_too_small(tmp_path):
    out = run("""
const h1=tcSectionHtml(P,{tf:"1"}), h5=tcSectionHtml(P,{tf:"5"});
const svg=h=>/<svg.*?<\\/svg>/s.exec(h)[0];
__out={s1:svg(h1).length,s5:svg(h5).length,vb:/viewBox="0 0 (\\d+) (\\d+)"/.exec(h1).slice(1).map(Number),vbN:/viewBox="0 0 (\\d+) (\\d+)"/.exec(tcSectionHtml(P,{tf:"5",narrow:true})).slice(1).map(Number),
 mw:/style="max-width:(\\d+)px"/.exec(h1)[1]};""", tmp_path)
    assert 20_000 < out["s1"] < 120_000, out    # 72 one-minute bars here; at 390 bars the plan expects roughly 150 to 300 KB
    assert out["s5"] < out["s1"]
    assert out["vb"] == [1000, 520] and out["vbN"] == [360, 346] and out["mw"] == "1000"


def test_the_hand_fixture_drifted_from_its_builder():
    assert json.loads(HAND.read_text(encoding="utf-8")) == json.loads(json.dumps(build_payload())), \
        "tests/fixtures/tsla_chart_payload_hand_2026_12_07.json is not what tests/_tsla_chart_fixture.py builds"


def test_the_payload_fixture_lost_a_key_the_plan_names():
    p = hand()
    plan = ["available", "why", "note", "session", "tape_at", "tape_age_s", "newest_bar_end", "newest_bar_age_s", "stale", "stale_why", "cycle_at", "cycle_age_s", "cycle_seconds", "open_px", "trigger_up", "trigger_down", "window", "a_signal", "inputs", "verdict_now", "timeframes", "gate", "fills"]
    assert set(plan) <= set(p), set(plan) - set(p)
    assert set(p["session"]) >= {"date", "open", "close", "in_session"}
    tf_keys = ["k", "in_rule", "available", "why", "warmup", "end", "o", "h", "l", "c", "filled", "vwap", "macd", "signal", "hist", "rsi", "rule_had_bar", "now"]
    for k, t in p["timeframes"].items():
        assert set(tf_keys) <= set(t), (k, set(tf_keys) - set(t))
    assert set(p["timeframes"]) == {"1", "5", "10", "15", "30"}
    assert set(p["gate"]) >= {"read", "why", "marks", "counts", "last"} and set(p["fills"]) >= {"read", "why", "marks"}
    for m in p["gate"]["marks"]:
        assert set(m) >= {"at", "t", "code", "kind", "words", "side"}
    for m in p["fills"]["marks"]:
        assert set(m) >= {"at", "side", "price", "occ", "contract_words", "reason", "rule", "net"}


def test_the_golden_fixture_was_not_the_one_the_tests_ran_on():
    """Builder A's golden fixture is preferred the day it exists (and then these same tests run on the server's own output)."""
    assert (GOLDEN.exists() and load_payload() == json.loads(GOLDEN.read_text(encoding="utf-8"))) or \
           (not GOLDEN.exists() and load_payload() == json.loads(HAND.read_text(encoding="utf-8")))


def test_the_chart_did_not_draw_the_servers_own_payload(tmp_path):
    """Generic invariants on the payload the tests prefer (builder A's golden fixture when it exists): every available timeframe
    draws four panels on one scale, with no zero for a gap, and a section line with no dollar sign."""
    p = load_payload()
    out = run("""
const res={};
for(const k of Object.keys(P.timeframes)){
  const t=P.timeframes[k];
  const html=tcSectionHtml(P,{tf:k==="5"?null:k});
  res[k]={avail:t.available!==false&&t.end.length>0,svg:html.includes("<svg"),panels:html.includes("MACD(12,26,9)")&&html.includes("RSI(14, Wilder)"),
    bars:(html.match(/class="tc-hv"/g)||[]).length,n:t.end.length,sentence:html.includes('class="chempty"')};
}
__out={res,line:tcSectionLine(P)};""", tmp_path, p)
    for k, r in out["res"].items():
        if r["avail"]:
            assert r["svg"] and r["panels"] and r["bars"] == r["n"], (k, r)
        else:
            assert not r["svg"] and r["sentence"], (k, r)
    assert "$" not in out["line"]["text"] and out["line"]["cls"] in ("", "warn")


def test_the_page_said_buy_as_the_gates_last_reading_while_the_gate_refused(tmp_path):
    """Chart fix round 1, S2. ``verdict_now`` is the rule recomputed on the chart's bars; it knows nothing of ``fires_today`` or ``side_mismatch``.
    The page called it "The gate's last reading", so a day on which the gate had already bought (or refused for a side mismatch) could read
    "buy" beside the gate's own refusal. The gate's own last record (``gate.last``) is the only thing the page may call the gate's reading; the
    recomputed verdict is labelled "the rule on these bars"."""
    out = run("""
const q=JSON.parse(JSON.stringify(P));
q.gate.last={at:"2026-12-07T10:20:30-05:00",code:"already_bought_today",kind:"no",side:"call",t:null,words:"GATE-OWN-WORD one buy a day: the day's buy was made"};
q.gate.counts={pass:1,no:3};
q.verdict_now={kind:"pass",reason:"pass",side:"call",words:"RECOMPUTED-WORD every check agrees: the rule says buy"};
const head=tcHeadLines(q);
const line=tcSectionLine(q);
const none=JSON.parse(JSON.stringify(q)); none.gate.last=null;
const headNone=tcHeadLines(none), lineNone=tcSectionLine(none);
const unread=JSON.parse(JSON.stringify(q)); unread.gate={read:false,why:"the ledger was not read",marks:[],counts:{},last:null};
__out={head,line,headNone,lineNone,lineUnread:tcSectionLine(unread)};""", tmp_path)
    head, line = out["head"], out["line"]
    assert re.search(r"The gate's last reading:[^<]*GATE-OWN-WORD", head), head
    assert not re.search(r"The gate's last reading:[^<]*RECOMPUTED-WORD", head), "the recomputed verdict was called the gate's reading"
    assert re.search(r"The rule on these bars[^<]*RECOMPUTED-WORD", head), "the recomputed verdict must be labelled as such"
    assert "GATE-OWN-WORD" in line["text"] and "RECOMPUTED-WORD" not in line["text"], line
    # no gate record: the page says nothing is known of the gate's reading and shows only the labelled recomputation
    assert "The gate's last reading" not in out["headNone"] and "RECOMPUTED-WORD" in out["headNone"]
    assert "last:" not in out["lineNone"]["text"] and "RECOMPUTED-WORD" not in out["lineNone"]["text"], out["lineNone"]
    assert "F2 record not read" in out["lineUnread"]["text"]


def test_a_timeframe_with_no_indicators_drew_no_price_at_all(tmp_path):
    """Chart fix round 1, note 4(a). A warm-up timeframe, or a day on which the gate prepared no inputs (``long_term_enabled`` false, the gate mode not
    ``multi_tf``, no inputs yet), is served with its bars and with MACD, RSI and VWAP unknown and ``available: false`` plus a reason. The first build drew
    nothing but the reason: no price either, though the price is known. The price is drawn; the panels that are unknown say so; the reason is a line above
    the figure. Nothing unknown is drawn as zero."""
    out = run("""
const q=JSON.parse(JSON.stringify(P));
for(const k of ["1","5","15"]){ const t=q.timeframes[k]; t.available=false; t.why="the gate prepares no history: long_term is off, so the indicators are not shown";
  for(const f of ["macd","signal","hist","rsi","vwap"]) t[f]=t[f].map(()=>null); t.warmup=null; t.now.macd=null; t.now.rsi=null; t.now.checks=null; }
const res={};
for(const tf of ["1","5","15c"]) res[tf]=tcSectionHtml(q,{tf,narrow:false});
const lone=JSON.parse(JSON.stringify(q)); lone.timeframes["5"].end=[];
__out={res,none:tcSectionHtml(lone,{tf:"5"})};""", tmp_path)
    for tf, html in out["res"].items():
        assert "<svg" in html and any(c in html for c in ('class="tc-px"', 'class="tc-cup"', 'class="tc-cdn"')), (tf, "the price was not drawn")
        assert "Indicators not shown: the gate prepares no history: long_term is off" in html, (tf, "no stated reason")
        assert "MACD: unknown" in html and "RSI: unknown" in html, (tf, "the unknown panels were not labelled")
        assert 'class="tc-macd"' not in html and 'class="tc-h-up"' not in html and 'class="tc-h-dn"' not in html, (tf, "an unknown MACD was drawn")
    assert "<svg" not in out["none"] and "the gate prepares no history" in out["none"], "a timeframe with no bars at all still draws nothing but its reason"
