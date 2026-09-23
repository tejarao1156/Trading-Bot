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
let __responses={};
const __pending=new Promise(()=>{});
globalThis.fetch=(p)=>{
  const key=String(p).split("?")[0];
  if(!(key in __responses)) return __loaded ? Promise.resolve({ok:false, status:404,
      json: async()=>null}) : __pending;
  const body=__responses[key];
  if(body===undefined) return Promise.reject(new Error("network down"));
  if(body==="__HANG__") return __pending;
  return Promise.resolve({ok:true, status:200, json: async()=>body});
};
globalThis.setInterval=()=>0; globalThis.setTimeout=()=>0;
let __loaded=false;
"""


def run_page(body: str, *, tmp_path: Path, timeout: float = 60.0,
             tz: str = "Asia/Tokyo"):
    """Load the served script, then run ``body`` (an async JS block).

    ``body`` must end by assigning the value to report to ``__out``; it is
    printed as JSON. ``__els[id]`` gives any element the page wrote to, and
    ``__responses`` is the canned ``fetch`` table.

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
    prog = (_PRELUDE + "\n" + script_source() + "\n;__loaded=true;\n"
            + "(async()=>{ let __out=null;\n" + body
            + "\nconsole.log(JSON.stringify(__out));\n})()"
            + ".catch(e=>{console.error(e&&e.stack||e); process.exit(3);});\n")
    path = tmp_path / "page_harness.js"
    path.write_text(prog, encoding="utf-8")
    proc = subprocess.run([node, str(path)], capture_output=True, text=True,
                          timeout=timeout, env={**os.environ, "TZ": tz})
    assert proc.returncode == 0, proc.stderr[-4000:]
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, f"the page printed nothing; stderr: {proc.stderr[-2000:]}"
    return json.loads(lines[-1])


def js(value) -> str:
    """A Python value as a JS literal."""
    return json.dumps(value)
