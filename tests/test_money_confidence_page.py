"""Money confidence on the page (MC-1): the banner, the chips, the lock.

Every check runs the served script in node (``tests/page_harness.py``); none
greps the page for a phrase it merely contains.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

from tests.page_harness import js, run_page
from tests.test_no_control_exists_anywhere_on_the_page import violations

AS_OF = "2026-09-29T09:00:00-04:00"
AS_OF_MS = 1790686800000     # 2026-09-29T13:00:00Z, checked in banner()


def entry(n, p, status, total=0.0):
    return {"n_days": n, "days_needed": max(0, 30 - n), "floor_days": 30,
            "mean_per_day": (total / n if n else None), "total": total,
            "p": p, "status": status}


def payload(**kw):
    base = {
        "available": True, "as_of": AS_OF, "bar": 0.7, "floor_days": 30,
        "skipped": 0,
        "strategies": {"opening_drive": entry(8, 0.04, "insufficient", -329.6),
                       "mean_reversion": entry(1, None, "insufficient", 228.0)},
        "all": entry(8, 0.04, "insufficient", -101.6),
    }
    base.update(kw)
    return base


def banner(tmp_path, d, *, now_offset_s=5, cycle_s=60):
    out = run_page(f"""
      const d={js(d)};
      const now=Date.parse({js(AS_OF)})+{now_offset_s}*1000;
      renderMoneyConfidence(d, now, {cycle_s});
      __out={{html:__els["mcbanner"].innerHTML, cls:__els["mcbanner"].className,
              ms:Date.parse({js(AS_OF)})}};
    """, tmp_path=tmp_path)
    assert out["ms"] == AS_OF_MS
    return out


def test_the_banner_showed_one_lucky_day_as_a_finding(tmp_path):
    out = banner(tmp_path, payload())
    assert "not enough days yet (1 of 30)" in out["html"]
    assert "not enough days yet (8 of 30)" in out["html"]
    assert "mc-muted" in out["cls"]
    assert "· eligible for your review" not in out["html"]


def test_the_banner_coloured_a_thin_sample_by_its_probability(tmp_path):
    # 96% on 8 days is grey, never green.
    hi = payload(all=entry(8, 0.96, "insufficient", 400.0))
    assert "mc-muted" in banner(tmp_path, hi)["cls"]
    assert "mc-good" not in banner(tmp_path, hi)["html"]


def test_the_colours_follow_the_state(tmp_path):
    red = payload(all=entry(30, 0.31, "below_bar", -90.0))
    amber = payload(all=entry(30, 0.55, "below_bar", 10.0))
    green = payload(all=entry(30, 0.83, "eligible_for_review", 90.0))
    assert "mc-bad" in banner(tmp_path, red)["cls"]
    assert "mc-warn" in banner(tmp_path, amber)["cls"]
    g = banner(tmp_path, green)
    assert "mc-good" in g["cls"]
    assert "30 of 30 days · eligible for your review" in g["html"]


def test_the_page_armed_real_money_when_the_bar_was_crossed(tmp_path):
    """The page has no control. Eligibility is text -- and crossing the bar does
    not add a button, a form, an input or a handler to what the page draws."""
    green = payload(strategies={"opening_drive": entry(31, 0.91,
                                                       "eligible_for_review", 500.0)},
                    all=entry(31, 0.91, "eligible_for_review", 500.0))
    html = banner(tmp_path, green)["html"]
    assert "eligible for your review" in html
    assert not re.search(r"<(button|form|input|select|textarea|a)\b", html, re.I)
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)
    assert "the real-money switch stays yours" in html
    # And the whole served page, markup and script, still carries no control.
    from tests.test_dashboard_render import INDEX
    assert violations(INDEX.read_text(encoding="utf-8")) == []


class _Tree(HTMLParser):
    """Just enough of a DOM: each element with its parent and attributes."""

    VOID = ("meta", "link", "br", "hr", "img", "input")

    def __init__(self):
        super().__init__()
        self.root: dict = {"tag": "#root", "attrs": {}, "parent": None,
                           "children": []}
        self.stack: list[dict] = [self.root]
        self.by_id: dict[str, dict] = {}
        self.order: list[dict] = []

    def handle_starttag(self, tag, attrs):
        node = {"tag": tag, "attrs": dict(attrs), "parent": self.stack[-1],
                "children": []}
        self.stack[-1]["children"].append(node)
        self.order.append(node)
        if "id" in node["attrs"]:
            self.by_id[node["attrs"]["id"]] = node
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                return


def _tree(html: str) -> _Tree:
    # Only the markup: script and style bodies are not elements.
    html = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", html)
    t = _Tree()
    t.feed(html)
    return t


def _within(node: dict, ident: str) -> bool:
    return node["attrs"].get("id") == ident or any(
        _within(c, ident) for c in node["children"])


_HIDES = ("display:none", "visibility:hidden", "height:0", "opacity:0",
          "max-height:0", "position:absolute", "position:fixed", "clip:",
          "left:-", "top:-")


def _hiding_rules(html: str, names: list[str]) -> list[str]:
    """CSS declarations in the page that would hide an element carrying one of
    these class names."""
    css = "\n".join(re.findall(r"(?is)<style\b[^>]*>(.*?)</style>", html))
    found = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if not any(re.search(rf"\.{re.escape(n)}\b", sel) for n in names):
            continue
        if any(x in re.sub(r"\s+", "", body).lower() for x in _HIDES):
            found.append(f"{sel.strip()} {{{body.strip()}}}")
    return found


def test_the_money_banner_sat_below_the_panels_it_should_lead():
    """The banner leads its section and nothing hides it. LAYOUT C, group 1 (26 Nov 2026): the Paper Trading pane is gone; the banner is the
    first panel of the section "Money and risk" (`sec-money`), which is shut on a first visit, and the line under that section's title says
    the money-confidence reading while the section is shut (`SEC_LINE.money`; the section line says "money confidence: no reading" and goes
    amber when there is none: stale data is visibly stale). Read off the parsed page, not off where a string sits in the source: ``hidden``
    on the wrapper leaves the source order untouched.

    The one thing that hides the banner is the `<details>` being shut, on purpose, and that is the reader's to open; every OTHER ancestor is
    checked for a hiding class, a hiding style and ``hidden``."""
    from tests.test_dashboard_render import INDEX
    html = INDEX.read_text(encoding="utf-8")
    t = _tree(html)
    banner = t.by_id["mcbanner"]
    header = next(n for n in t.order if n["tag"] == "header")
    section = t.by_id["sec-money"]
    assert section["tag"] == "details" and "open" not in section["attrs"], "the section is not a shut <details> on a first visit"
    # The banner's chain of ancestors, up to (not including) <body>.
    chain, node = [], banner
    while node["tag"] != "body":
        chain.append(node)
        node = node["parent"]
    body, top = node, chain[-1]
    kids = body["children"]
    assert header in kids and top in kids
    assert kids.index(header) < kids.index(top)
    assert section in chain, "the banner is not inside the section Money and risk"
    # The first panel of the section: `summary`, then the body that holds the banner first.
    body_div = chain[chain.index(section) - 1]
    assert body_div["children"][0] is chain[chain.index(body_div) - 1], "the banner is not the first panel of its section"
    summary = next(c for c in section["children"] if c["tag"] == "summary")
    assert _within(summary, "sum-money"), "the section's title has no line under it to say the money-confidence reading while it is shut"
    classes: list[str] = []
    for n in chain:
        a = n["attrs"]
        assert "hidden" not in a, f"<{n['tag']}> is hidden"
        assert a.get("aria-hidden") != "true"
        style = re.sub(r"\s+", "", a.get("style") or "").lower()
        assert not any(x in style for x in _HIDES), style
        classes += [c for c in (a.get("class") or "").split() if c not in ("sec", "cside")]
    assert _hiding_rules(html, classes) == []
    assert _within(section, "ddkv") or _within(section, "ddhalt"), "the float left the section Money and risk"
    paper = t.by_id["sec-trades"]
    assert _within(paper, "paper-stats"), "the stats panel left the section Trades and results"
    assert _within(t.by_id["attention"], "home-today"), "the money line left the always-visible block"


def test_a_stale_money_confidence_looked_current(tmp_path):
    fresh = banner(tmp_path, payload(), now_offset_s=170)      # < 3 x 60 s
    stale = banner(tmp_path, payload(), now_offset_s=190)      # > 3 x 60 s
    assert "Not current" not in fresh["html"]
    assert "Not current" in stale["html"]
    assert "mc-warn" in stale["cls"]
    # Three of THIS cadence: a 300-second check makes 190 s still current.
    assert "Not current" not in banner(tmp_path, payload(), now_offset_s=190,
                                       cycle_s=300)["html"]


def test_a_missing_as_of_looked_current(tmp_path):
    d = payload()
    del d["as_of"]
    assert "Not current" in banner(tmp_path, d)["html"]


def test_a_dead_endpoint_kept_the_last_banner(tmp_path):
    dead = run_page("""
      renderMoneyConfidence(null, Date.now(), 60);
      const a=__els["mcbanner"].innerHTML;
      renderMoneyConfidence({available:false, note:"the trade ledger could not be read"},
                            Date.now(), 60);
      __out={a, b:__els["mcbanner"].innerHTML};
    """, tmp_path=tmp_path)
    assert "did not answer" in dead["a"] and "nothing here is current" in dead["a"]
    assert "could not be read" in dead["b"] and "not \"no days yet\"" in dead["b"]


def test_the_chip_on_a_trade_used_another_strategys_confidence(tmp_path):
    out = run_page(f"""
      moneyConf={js(payload(as_of=None))};
      moneyConf.as_of=new Date().toISOString();
      __out={{
        a:mcChip(mcStrategyOf({{strategy:"opening_drive",carried_by:"x"}})),
        b:mcChip(mcStrategyOf({{strategy:null,carried_by:"mean_reversion"}})),
        c:mcChip(mcStrategyOf({{strategy:null,carried_by:"unknown"}})),
        s:[mcStrategyOf({{strategy:null,carried_by:"unknown"}}),
           mcStrategyOf({{strategy:"opening_drive"}}), mcStrategyOf(null)],
      }};
    """, tmp_path=tmp_path)
    assert "conf 4%" in out["a"] and "opening_drive" in out["a"]
    assert "confidence now (not at entry): opening_drive" in out["a"].replace("&#39;", "'")
    assert "conf —" in out["b"] and "mean_reversion" in out["b"]
    assert out["s"] == ["unattributed", "opening_drive", "unattributed"]
    assert "conf n/a" in out["c"]           # unattributed has no counted days


def test_a_chip_looked_current_beside_a_stale_banner(tmp_path):
    out = run_page(f"""
      moneyConf={js(payload(as_of="2026-01-05T09:00:00-05:00"))};  // long past
      __out={{c:mcChip("opening_drive"), p:mcAllChip()}};
    """, tmp_path=tmp_path)
    for k in ("c", "p"):
        assert "mc-muted" in out[k] and "not current" in out[k]
        assert "conf 4% ?" in out[k]


def test_an_unanswered_read_drew_a_chip_that_looked_like_a_number(tmp_path):
    out = run_page("""
      moneyConf=null;
      const a=mcChip("opening_drive"), b=mcAllChip();
      moneyConf={available:false, note:"x"};
      __out={a, b, c:mcChip("opening_drive"), d:mcAllChip()};
    """, tmp_path=tmp_path)
    for k in ("a", "b", "c", "d"):
        assert "conf —" in out[k] and "%" not in out[k]


def test_the_position_chip_says_it_is_the_overall_reading(tmp_path):
    out = run_page(f"""
      moneyConf={js(payload())}; moneyConf.as_of=new Date().toISOString();
      __out=mcAllChip();
    """, tmp_path=tmp_path)
    assert "all strategies" in out and "conf 4%" in out
    assert "not at entry" in out


def test_the_trades_and_positions_panels_drew_no_chip(tmp_path):
    """The chips are in the rows the page actually draws, not just defined."""
    trip_row = {
        "occ_symbol": "TSLA260918C00380000", "quantity": 1,
        "entry_price": 1.0, "exit_price": 1.2, "held_minutes": 30,
        "gross": 20.0, "fees": 0.1, "net": 19.9, "venue": "webull",
        "opened_at": "2026-09-18T10:00:00-04:00",
        "closed_at": "2026-09-18T10:30:00-04:00",
        "why_bought": {"strategy": "mean_reversion"}, "why_sold": {"reason": "target"}}
    pos = {"symbol": "TSLA260918C00380000", "quantity": 1, "dte": 0,
           "cost_basis": 100.0, "bought_at": 1.0, "mark": 1.1, "unrealised": 10.0,
           "venue": "webull", "hours_held": 0.5, "max_hold_hours": 2}
    out = run_page(f"""
      moneyConf={js(payload())}; moneyConf.as_of=new Date().toISOString();
      renderTrades({{available:true, trades:[{js(trip_row)}], count:1}}, null);
      renderPositions([{js(pos)}], {{available:true}}, null, null, null);
      __out={{t:__els["trades"].innerHTML, p:__els["positions"].innerHTML}};
    """, tmp_path=tmp_path)
    assert 'class="mcchip' in out["t"] and "mean_reversion" in out["t"]
    assert 'class="mcchip' in out["p"]


def test_the_refresh_never_asked_for_money_confidence(tmp_path):
    """Written and read: the page fetches the endpoint and draws the banner."""
    body = payload()
    body["as_of"] = "2099-01-01T00:00:00+00:00"       # never stale in the test
    out = run_page("""
      await refresh();
      __out={fetched:(__fetches["/api/money_confidence"]||0),
             banner:__els["mcbanner"].innerHTML};
    """, tmp_path=tmp_path, boot={"/api/money_confidence": body,
                                  "/api/status": {"live": True, "run_state": "live",
                                                  "level": "L4", "market_open": False,
                                                  "heartbeat_age_s": 1}})
    assert out["fetched"] >= 1
    assert "not enough days yet (1 of 30)" in out["banner"]


def test_a_replayed_money_confidence_looked_current_after_a_real_refresh(tmp_path):
    """The stale branch is reachable in production: ``as_of`` is stamped when the
    server answers, but the page is served through a public tunnel, so a cache
    that replays an old body, or a viewer whose clock is minutes off, hands the
    page an ``as_of`` far from its own ``Date.now()``. Driven through the page's
    own ``refresh()``, not by calling the renderer with a chosen clock: the
    banner and the chips both have to say so."""
    body = payload(as_of="2026-01-05T09:00:00-05:00")         # a replayed answer
    out = run_page("""
      await refresh();
      __out={banner:__els["mcbanner"].innerHTML, cls:__els["mcbanner"].className,
             chip:mcChip("opening_drive"), all:mcAllChip()};
    """, tmp_path=tmp_path, boot={"/api/money_confidence": body,
                                  "/api/status": {"live": True, "run_state": "live",
                                                  "level": "L4", "market_open": False,
                                                  "heartbeat_age_s": 1}})
    assert "Not current" in out["banner"] and "mc-warn" in out["cls"]
    for k in ("chip", "all"):
        assert "not current" in out[k] and "mc-muted" in out[k]
