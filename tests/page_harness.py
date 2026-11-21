"""Run the SERVED dashboard script in node, against a fake DOM, and read back
what it drew.

Grepping the page for a substring proved nothing twice in this repository: a
renderer whose element id drifted, and a provenance cell replaced by a
constant, both passed 537 page-reading tests (BLIND-RUN-BCD-W5, survivors 30
and 31). So the regressions in this group run the real functions, out of the
real ``<script>`` block, and assert on the markup they produce.

The whole script is loaded, not a slice of it, so every helper a renderer
calls (``money``, ``esc``, ``ago``, ``kv``, ``chip`` ...) is the page's own.
``fetch`` is replaced by a table of canned responses, keyed by path without its
query string; a path with no entry answers like a dead endpoint (``null``
after ``get``), which is exactly the case half these tests are about.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.offline_support import load_tolerant_timeout
from tests.test_dashboard_render import script_source

_PRELUDE = r"""
class Node {}
class El extends Node {
  constructor(tag, id){
    super(); this.tagName=(tag||"div").toUpperCase(); this.id=id||"";
    this.innerHTML=""; this.textContent=""; this.className=""; this.title="";
    this.hidden=false; this.style={}; this.dataset={}; this.onclick=null;
  }
  _html(){ return this.innerHTML || String(this.textContent||""); }
  appendChild(c){
    const t=c.tagName.toLowerCase();
    this.innerHTML += `<${t} class="${c.className||""}">${c._html()}</${t}>`;
    return c;
  }
  append(...cs){ for(const c of cs) this.appendChild(c); }
  querySelector(){ return null; }
  closest(){ return null; }
}
// Every id exists, and reading one the page never touched gives an empty
// element rather than a TypeError: "the page drew nothing here" is an answer.
const __els=new Proxy({}, {get:(t,k)=> (typeof k==="string" ? (t[k] ||= new El("div", k)) : t[k])});
const document={
  getElementById:(id)=> __els[id],
  createElement:(t)=> new El(t),
};
const window={};
globalThis.document=document; globalThis.window=window; globalThis.Node=Node;
let __responses=__BOOT__;
const __answerBoot=__BOOT_ANSWERS__;
const __pending=new Promise(()=>{});
// Every fetch the page makes, by path, including the ones its own load-time
// bootstrap makes -- which is how a test sees whether the page's scheduler
// starts overlapping refreshes.
const __fetches={};
// The page reads /api/<bucket>/<name>, and the API answers it from the same handler as
// the old /api/<name> (tbot.web.api_namespace). So a table keyed by the old path answers
// both, as the API does, and a fetch is counted under the old path. A namespaced path the
// API does not serve is not in this map, so it still misses.
const __legacyOf=__LEGACY__;
globalThis.fetch=(p)=>{
  const raw=String(p).split("?")[0];
  const key=__legacyOf[raw]||raw;
  __fetches[key]=(__fetches[key]||0)+1;
  if(!(key in __responses)) return (__loaded||__answerBoot) ? Promise.resolve({ok:false,
      status:404, json: async()=>null}) : __pending;
  const body=__responses[key];
  if(body===undefined) return Promise.reject(new Error("network down"));
  if(body==="__HANG__") return __pending;
  if(body==="__TIMEOUT__"){
    const e=new Error("The operation was aborted due to timeout");
    e.name="TimeoutError"; return Promise.reject(e);
  }
  return Promise.resolve({ok:true, status:200, json: async()=>body});
};
// Timers are recorded, never run on their own. `__fire(kind)` runs the ones
// the page scheduled, so the page's OWN bootstrap is what a test exercises.
const __realSetTimeout=globalThis.setTimeout;
const __timers=[];
let __timerSeq=0;
globalThis.setInterval=(f,ms)=>{ const id=++__timerSeq; __timers.push({kind:"interval", f, ms, id}); return id; };
globalThis.setTimeout=(f,ms)=>{ const id=++__timerSeq; __timers.push({kind:"timeout", f, ms, id}); return id; };
// A cleared timer is no longer pending: a test counts what is still scheduled (P-16 W5).
globalThis.clearTimeout=(id)=>{ const i=__timers.findIndex(t=>t.kind==="timeout"&&t.id===id); if(i>=0) __timers.splice(i,1); };
globalThis.clearInterval=(id)=>{ const i=__timers.findIndex(t=>t.kind==="interval"&&t.id===id); if(i>=0) __timers.splice(i,1); };
function __fire(kind){
  const due=__timers.filter(t=>t.kind===kind);
  if(kind==="timeout") for(const t of due) __timers.splice(__timers.indexOf(t),1);
  for(const t of due) t.f();
  return due.length;
}
const __settle=()=>new Promise(r=>__realSetTimeout(r,20));
let __loaded=false;
"""


def run_page(body: str, *, tmp_path: Path, timeout: float | None = None,
             tz: str = "Asia/Tokyo", boot: dict | None = None):
    """Load the served script, then run ``body`` (an async JS block).

    ``body`` must end by assigning the value to report to ``__out``; it is
    printed as JSON. ``__els[id]`` gives any element the page wrote to, and
    ``__responses`` is the canned ``fetch`` table.

    ``boot`` is the table the page's own load-time refresh is answered from.
    Without it, every fetch made while the script loads hangs, as before, so
    a test that calls ``refresh()`` itself is not raced by the bootstrap.
    ``__fetches`` counts every fetch by path, ``__fire("interval")`` and
    ``__fire("timeout")`` run the timers the page scheduled, and
    ``await __settle()`` lets pending reads land.

    ``tz`` is the VIEWER's zone, deliberately far from Eastern. The page is
    reachable through a public tunnel, so a time drawn in the browser's zone is
    a time drawn in a zone nobody chose; running the suite in the machine's own
    zone would hide exactly that defect on a machine that happens to sit near
    New York.
    """
    import os
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served script cannot be run here")
    prelude = (_PRELUDE.replace("__BOOT__", json.dumps(boot or {}))
               .replace("__BOOT_ANSWERS__", "true" if boot is not None else "false")
               .replace("__LEGACY__", json.dumps(legacy_aliases())))
    prog = (prelude + "\n" + script_source() + "\n;__loaded=true;\n"
            + "(async()=>{ let __out=null;\n" + body
            + "\nconsole.log(JSON.stringify(__out));\n})()"
            + ".catch(e=>{console.error(e&&e.stack||e); process.exit(3);});\n")
    path = tmp_path / "page_harness.js"
    path.write_text(prog, encoding="utf-8")
    proc = subprocess.run([node, str(path)], capture_output=True, text=True,
                          timeout=load_tolerant_timeout(60.0 if timeout is None else timeout),
                          env={**os.environ, "TZ": tz})
    assert proc.returncode == 0, proc.stderr[-4000:]
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, f"the page printed nothing; stderr: {proc.stderr[-2000:]}"
    return json.loads(lines[-1])


def js(value) -> str:
    """A Python value as a JS literal."""
    return json.dumps(value)


def legacy_aliases() -> dict[str, str]:
    """``{"/api/<bucket>/<name>": "/api/<name>"}`` for every namespaced route.

    Built from the API's own table, so the harness answers exactly the paths the API
    aliases. The Playwright tests use the same table through ``legacy_path``.
    """
    from tbot.web.api_namespace import API_NAMESPACE, namespaced_path
    return {namespaced_path(p): p for p in API_NAMESPACE}


def legacy_path(path: str) -> str:
    """The old path a namespaced one aliases. Any other path is returned unchanged.

    Test support only: the API never needs the reverse direction, it registers both.
    """
    return legacy_aliases().get(path, path)
