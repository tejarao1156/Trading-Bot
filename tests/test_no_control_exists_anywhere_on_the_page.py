"""The dashboard has no control anywhere on it (CLAUDE.md section 7, UI-7).

"An interface that can act on the bot is a second path to trading that bypasses
the risk engine." ``tests/test_protection_panel.py`` checks every route, every API
call and every page request -- but its fourth lock, on MARKUP, scans only the
standing-sell section. UI-7 adds a large new region and moves that section, so
the lock is now page-wide.

The check is a function over a page's text, `violations()`, so it can be run on
the real page (which must have none) and on mutated copies of it (each of which
must have one): a lock that has never been seen to fail is a lock nobody knows
works.

UI-3 (tabs) -- the lock was widened CONSCIOUSLY, by exactly one thing and nothing
else: NAVIGATION. A tab is an `<a data-tab="x" href="#x">`: a link whose whole
effect is the URL hash, which chooses which pane is visible. The widening is:

* an element carrying a `data-tab` attribute is allowed, but only as an `<a>`
  whose `href` is `#` plus the very same tab name (never a path, never a URL);
  any other `<a>` is still a violation, and so is any other element carrying one;
* ONE `addEventListener`, the browser's own `hashchange` on `window`, whose
  handler (`onHashChange`) does nothing but re-choose the tab and repaint from
  reads already in hand. No `click` listener, no second `.on<event>=`.

Nothing else was relaxed: no button, form, input, select or textarea, no
`method`/`body`/`headers`, exactly one `fetch` and it a plain GET. A new test
(`test_the_page_gained_a_control_that_acts_on_the_bot`) shows that each way a
control could be smuggled in under the cover of "navigation" is still caught.
"""
import re

from tests.test_dashboard_render import INDEX, SCRIPT_RE, strip_comments

FORBIDDEN_TAGS = ("<button", "<form", "<input", "<select", "<textarea")

# LLM-CONSOLE Feature 7b (14 Nov 2026): the first real control this page ever had, the Sell button,
# pinned to this EXACT markup, built only inside manualCloseButtonHtml, never in static markup. A
# widening of this lock, not a removal of it: every OTHER forbidden tag, every other `<button>`
# occurrence, and every other way to act on the page stay fully banned, proven by the mutation tests
# below exactly as the UI-3 widening (navigation) was proven.
#
# D12 (25 Nov 2026): the model layer's other three controls (long_term's Apply and Reject, and
# Run Council Now) went with that layer, so Sell is the ONE control left and the ONE fetch beyond the
# page's own original GET. The handler `lcActClick` and its wiring `lcWireButtons` keep their old
# names: they served Sell from the start.
MC_SELL_BUTTON = '<button class="lc-act" data-action="sell" data-key="${s}">Sell</button>'
MC_FETCH_ARGS = '`/api/manual_close/${key}/request`,{method:"POST"}'


def _split(html: str) -> tuple[str, str]:
    """(markup without comments, script without comments)."""
    no_html_comments = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    scripts = SCRIPT_RE.findall(no_html_comments)
    markup = SCRIPT_RE.sub("", no_html_comments)
    return markup, strip_comments("\n".join(scripts))


TAB_NAMES = ("paper", "shadow", "data")
# UI-8 step 1 (2026-11-05): twelve tabs down to two; 8 Nov 2026 added two more, deliberately,
# on top of that cut (LLM Council, Data) -- not a regrowth of the twelve it removed. D12 (25 Nov
# 2026): the LLM Council tab went with the model layer; three tabs are left.


def _nav_violations(tag: str, attrs: str, template: bool = False) -> list[str]:
    """A navigation link is `<a data-tab="x" href="#x">` and nothing more."""
    out: list[str] = []
    a = " " + attrs
    tab = re.search(r"\sdata-tab\s*=\s*\"([^\"]*)\"", a)
    href = re.search(r"\shref\s*=\s*\"([^\"]*)\"", a)
    if tag != "a":
        return [f"<{tag}> carries data-tab (only <a> may)"]
    if not tab:
        return [f"an <a> without data-tab: {attrs.strip()[:50]!r}"]
    if not href or not href.group(1).startswith("#"):
        return [f"a tab link whose href is not a hash: {attrs.strip()[:60]!r}"]
    name, target = tab.group(1), href.group(1)[1:]
    if name != target:
        out.append(f"data-tab {name!r} and href #{target} disagree")
    if not template and name not in TAB_NAMES:
        out.append(f"data-tab {name!r} is not a tab")
    if re.search(r"\s(target|download|ping|rel)\s*=", a):
        out.append("a tab link with target/download/ping/rel")
    return out


def violations(html: str) -> list[str]:
    markup, script = _split(html)
    whole = markup + "\n" + script
    found: list[str] = []
    low = whole.lower()
    # `<button` is narrowly allowed, exactly once: the Sell button -- script-built only, never in
    # static markup, and never a second one.
    button_count = low.count("<button")
    if "<button" in markup.lower():
        found.append("<button appears in static markup, never allowed there")
    elif button_count != 1:
        found.append(f"<button appears {button_count} time(s) in the page (exactly 1 allowed)")
    elif script.count(MC_SELL_BUTTON) != 1:
        found.append("a <button> exists that is not exactly the pinned lc-act markup")
    for tag in FORBIDDEN_TAGS[1:]:
        if tag in low:
            found.append(f"{tag} appears in the page")
    if "contenteditable" in low:
        found.append("contenteditable appears in the page")
    # An `on*=` attribute, in markup or in a template literal.
    for m in re.finditer(r"<[a-zA-Z][^<>]*?\son[a-z]+\s*=", whole):
        found.append(f"an event-handler attribute: {m.group(0)[-40:]!r}")
    # The ONE listener the page may have: the browser's `hashchange` on window,
    # handled by `onHashChange`. Anything else (a click, a submit, a second one)
    # is a second way to act on the page.
    allowed_listener = re.compile(
        r'window\.addEventListener\(\s*"hashchange"\s*,\s*onHashChange\s*\)')
    n_listeners = script.count("addEventListener(")
    n_allowed = len(allowed_listener.findall(script))
    if n_listeners != n_allowed or n_allowed > 1:
        found.append(f"addEventListener( appears {n_listeners} times in the script; "
                     f"only window.addEventListener(\"hashchange\", onHashChange) is allowed")
    hc = re.search(r"function onHashChange\(\)\{(.*?)\n\}", script, re.S)
    if n_allowed and not (hc and re.fullmatch(
            r"\s*applyTab\(\);\s*if\(lastD\)\s*paint\(lastD\);\s*", hc.group(1))):
        found.append("onHashChange does more than applyTab() and a repaint from lastD")
    # Navigation is links to a place on THIS page and nothing else.
    for m in re.finditer(r"<([a-zA-Z][\w-]*)\b([^<>]*?)>", markup):
        tag, attrs = m.group(1).lower(), m.group(2)
        has_tab = re.search(r"\sdata-tab\s*=", " " + attrs)
        if tag == "a" or has_tab:
            found.extend(_nav_violations(tag, attrs))
    # The same in markup the script builds (a template literal).
    for m in re.finditer(r"<(a)\b([^<>]*?)>", script):
        found.extend(_nav_violations("a", m.group(2), template=True))
    for m in re.finditer(r"<([a-zA-Z][\w-]*)\b([^<>]*?\sdata-tab\s*=[^<>]*)>", script):
        if m.group(1).lower() != "a":
            found.append(f"<{m.group(1)}> carries data-tab (only <a> may)")
    # No other way off the page, and no other transport.
    for pat, what in ((r"location\.(href|pathname|search)\s*=(?!=)", "a location assignment"),
                      (r"location\.(assign|replace)\(", "location.assign/replace"),
                      (r"window\.open\(", "window.open"),
                      (r"\.submit\(", ".submit("),
                      (r"XMLHttpRequest|sendBeacon|WebSocket|EventSource", "a second transport")):
        if re.search(pat, script):
            found.append(f"{what} appears in the script")
    for m in re.finditer(r"createElement\(\s*[\"'](button|form|input|select|textarea)[\"']",
                         script):
        found.append(f"createElement({m.group(1)})")
    # `fetch` is the page's only network call: the original plain GET, plus (LLM-CONSOLE
    # Feature 7b) exactly the one pinned POST, the Sell button's -- never a second, and never
    # that one changed.
    fetches = re.findall(r"\bfetch\(([^)]*)\)", script)
    if fetches != ["p,{signal}", MC_FETCH_ARGS]:
        found.append(f"fetch calls are not exactly the two allowed: {fetches}")
    for key in ("body", "headers"):
        if re.search(rf"[{{,]\s*{key}\s*:", script):
            found.append(f"an object key named {key}: in the script")
    # `method:` is allowed exactly once, and only as the pinned POST above.
    method_matches = re.findall(r"[{,]\s*method\s*:", script)
    if len(method_matches) > 1:
        found.append(f"method: appears {len(method_matches)} times (at most 1 allowed)")
    elif method_matches and script.count('{method:"POST"}') != len(method_matches):
        found.append("a method: key is not the pinned {method:\"POST\"}")
    # Exactly TWO `.on<event>=` assignments: the original click-to-expand in renderTrades,
    # and (LLM-CONSOLE Feature 7) the lc-act wiring inside lcWireButtons (the Sell button's).
    handlers = [m for m in re.finditer(r"\.(on[a-z]+)\s*=(?!=)", script)]
    if len(handlers) != 2:
        found.append(f"{len(handlers)} .on<event>= assignments (exactly two allowed)")
    else:
        m = handlers[0]
        render = re.search(r"function renderTrades\(.*?\n\}\n", script, re.S)
        if not (render and render.start() < m.start() < render.end()):
            found.append("the first handler is not inside renderTrades")
        elif m.group(1) != "onclick":
            found.append(f"the first handler is {m.group(1)}, not onclick")
        else:
            body = script[m.end():script.index("};", m.end()) + 2]
            if re.search(r"\b(get|fetch)\(", body):
                found.append("renderTrades' click handler makes a network call")
            assigned = set(re.findall(r"\.(\w+)\s*=(?!=)", body))
            if not assigned <= {"hidden", "textContent"}:
                found.append(
                    f"renderTrades' click handler assigns "
                    f"{sorted(assigned - {'hidden', 'textContent'})}")
        m2 = handlers[1]
        wiring = re.search(r"function lcWireButtons\(\)\{.*?\n\}\n", script, re.S)
        if not (wiring and wiring.start() < m2.start() < wiring.end()):
            found.append("the second handler is not inside lcWireButtons")
        elif m2.group(1) != "onclick":
            found.append(f"the second handler is {m2.group(1)}, not onclick")
        elif not script[m2.start():m2.start() + 20].startswith(".onclick=lcActClick"):
            found.append("the second handler is not a plain reference to lcActClick")
        else:
            act = re.search(r"function lcActClick\(\)\{(.*?)\n\}\n", script, re.S)
            if not act:
                found.append("lcActClick is not defined")
            else:
                act_body = act.group(1)
                act_fetches = re.findall(r"\bfetch\(([^)]*)\)", act_body)
                if act_fetches != [MC_FETCH_ARGS]:
                    found.append(
                        f"lcActClick's own fetches are not exactly the one pinned one: "
                        f"{act_fetches}")
                assigned2 = set(re.findall(r"\.(\w+)\s*=(?!=)", act_body))
                if not assigned2 <= {"disabled", "textContent"}:
                    found.append(
                        f"lcActClick assigns {sorted(assigned2 - {'disabled', 'textContent'})}")
                for pat, what in ((r"location\.", "a location access"),
                                  (r"window\.open\(", "window.open"),
                                  (r"XMLHttpRequest|sendBeacon|WebSocket|EventSource",
                                   "a second transport")):
                    if re.search(pat, act_body):
                        found.append(f"lcActClick: {what} appears in the handler")
    return found


PAGE = INDEX.read_text(encoding="utf-8")


def test_no_control_exists_anywhere_on_the_page():
    assert violations(PAGE) == []


def test_the_lock_notices_a_button_in_the_pair_region():
    mutated = PAGE.replace('<div class="cap" id="pairasof">',
                           '<div class="cap" id="pairasof"><button>buy</button>', 1)
    assert mutated != PAGE
    assert any("<button" in v for v in violations(mutated))


def test_the_lock_notices_a_button_built_by_the_script():
    mutated = PAGE.replace("function renderOpenChip(acct){",
                           "function renderOpenChip(acct){ document.createElement(\"button\");", 1)
    assert mutated != PAGE
    assert any("createElement(button)" in v for v in violations(mutated))


def test_the_lock_notices_a_listener():
    mutated = PAGE.replace("function renderOpenChip(acct){",
                           "function renderOpenChip(acct){ $(\"c-open\")"
                           ".addEventListener(\"click\", ()=>fetch(\"/x\")); ", 1)
    assert mutated != PAGE
    assert any("addEventListener" in v for v in violations(mutated))


def test_the_lock_notices_a_second_click_handler():
    mutated = PAGE.replace("function renderOpenChip(acct){",
                           "function renderOpenChip(acct){ $(\"c-open\").onclick=()=>1; ", 1)
    assert mutated != PAGE
    assert any(".on<event>=" in v for v in violations(mutated))


def test_the_lock_notices_a_handler_attribute_in_markup_and_in_a_template():
    in_markup = PAGE.replace('<span class="chip" id="c-open">',
                             '<span onclick="go()" class="chip" id="c-open">', 1)
    assert any("event-handler attribute" in v for v in violations(in_markup))
    in_template = PAGE.replace("function renderOpenChip(acct){",
                               "function renderOpenChip(acct){ const t=`<td onclick=\"x()\">`; ", 1)
    assert any("event-handler attribute" in v for v in violations(in_template))


def test_the_lock_notices_a_post_and_a_click_handler_that_reaches_the_network():
    posts = PAGE.replace("const r=await fetch(p,{signal});",
                         "const r=await fetch(p,{signal,method:\"POST\"});", 1)
    assert posts != PAGE and violations(posts)
    grows = PAGE.replace("panel.hidden=!panel.hidden;",
                         "panel.hidden=!panel.hidden; get(\"/api/x\");", 1)
    assert grows != PAGE
    assert any("network call" in v for v in violations(grows))
    writes = PAGE.replace("panel.hidden=!panel.hidden;",
                          "panel.hidden=!panel.hidden; panel.title=\"x\";", 1)
    assert any("assigns" in v for v in violations(writes))


def test_a_comment_naming_the_forbidden_tags_is_not_a_control():
    """The standing-sell comment names `<button>`, `<form>` and friends in prose;
    a lock that a comment can trip is a lock somebody deletes."""
    assert "<button" in PAGE.lower(), "premise: the comment is still there"
    assert violations(PAGE) == []


# ---- UI-3: navigation is allowed, and ONLY navigation --------------------------
def test_the_tabs_are_navigation_links_and_nothing_acts():
    """LAYOUT C, group 1 (26 Nov 2026): there are no tabs. The page holds no `<nav class="tabs">` and no tab link in its markup; the only
    links left are the ones the script builds for the global strip ("see <section>"), each an `<a data-tab="open=sec-x"
    href="#open=sec-x">` that the lock's own navigation rule already accepts (the target is the name), and the lock is unchanged: it is
    not widened and it is not narrowed. The widening of UI-3 (navigation, and nothing else) stands as written above."""
    markup, script = _split(PAGE)
    assert not re.search(r'<nav class="tabs"', markup) and not re.search(r"\sdata-tab\s*=", markup), "a tab link is back in the markup"
    links = re.findall(r'<a data-tab="\$\{esc\(i\.link\)\}" href="#\$\{esc\(i\.link\)\}">', script)
    assert len(links) == 1, "the strip's link is not the one the lock was shown"
    assert violations(PAGE) == []


# ---- LLM-CONSOLE Feature 7b: the lock widened by exactly one control, nothing else -------
def test_the_lock_notices_a_second_button():
    """D12: the real page has ONE pinned button, the Sell button -- a second must be caught."""
    mutated = PAGE.replace(MC_SELL_BUTTON, MC_SELL_BUTTON + "<button>extra</button>", 1)
    assert mutated != PAGE
    assert any("1 allowed" in v or "not exactly the pinned" in v for v in violations(mutated))


def test_the_lock_notices_a_removed_control_coming_back():
    """The three buttons of the removed model tab (Apply, Reject, Run Council Now) must stay out,
    each in the exact markup it had."""
    for action in ("apply", "dismiss", "run_now"):
        back = f'<button class="lc-act" data-action="{action}" data-key="${{k}}">x</button>'
        mutated = PAGE.replace(MC_SELL_BUTTON, MC_SELL_BUTTON + back, 1)
        assert mutated != PAGE
        assert any("1 allowed" in v or "not exactly the pinned" in v
                   for v in violations(mutated)), action


def test_the_lock_notices_a_button_moved_into_static_markup():
    mutated = PAGE.replace('<div class="cap" id="pairasof">',
                           '<div class="cap" id="pairasof"><button class="lc-act" '
                           'data-action="sell" data-key="x">Sell</button>', 1)
    assert mutated != PAGE
    assert any("static markup" in v for v in violations(mutated))


def test_the_lock_notices_a_changed_sell_button():
    mutated = PAGE.replace(MC_SELL_BUTTON, MC_SELL_BUTTON.replace("Sell", "Sell now"), 1)
    assert mutated != PAGE
    assert any("not exactly the pinned" in v for v in violations(mutated))


def test_the_lock_notices_a_second_fetch():
    """D12: the real page has 2 fetches (the plain GET and the Sell POST) -- a third must be caught."""
    mutated = PAGE.replace("function lcActClick(){",
                           'function lcActClick(){ fetch("/api/x"); ', 1)
    assert mutated != PAGE
    assert any("not exactly the two allowed" in v
              or "not exactly the one pinned one" in v for v in violations(mutated))


def test_the_lock_notices_a_removed_post_coming_back():
    for url in ("/api/run_now_request", "/api/long_term/council_proposals/${key}/apply"):
        mutated = PAGE.replace("function lcActClick(){",
                               'function lcActClick(){ fetch(`' + url + '`,{method:"POST"}); ', 1)
        assert mutated != PAGE
        assert violations(mutated), url


def test_the_lock_notices_the_post_turned_into_a_get_elsewhere():
    """`method:` is pinned to appear exactly once and only as `{method:"POST"}` -- a second
    occurrence anywhere, even a harmless-looking one, is caught."""
    mutated = PAGE.replace("function lcWireButtons(){",
                           'function lcWireButtons(){ const z={method:"GET"}; ', 1)
    assert mutated != PAGE
    assert any("method:" in v for v in violations(mutated))


def test_the_lock_notices_a_body_or_headers_key():
    for key in ("body", "headers"):
        mutated = PAGE.replace("function lcActClick(){",
                               f'function lcActClick(){{ const z={{{key}:"x"}}; ', 1)
        assert mutated != PAGE
        assert any(f"an object key named {key}" in v for v in violations(mutated)), key


def test_the_lock_notices_a_third_onclick_assignment():
    mutated = PAGE.replace("function lcWireButtons(){",
                           'function lcWireButtons(){ $("c-open").onclick=()=>1; ', 1)
    assert mutated != PAGE
    assert any("exactly two allowed" in v for v in violations(mutated))


def test_the_lock_notices_lc_wire_buttons_doing_more_than_wiring():
    """Caught by the pre-existing, whole-script `window.open` ban -- not by anything new
    this feature added, which is itself worth proving: the widening did not have to (and
    did not) narrow any existing, unrelated protection."""
    mutated = PAGE.replace("function lcWireButtons(){",
                           'function lcWireButtons(){ window.open("/api/x"); ', 1)
    assert mutated != PAGE
    assert any("window.open" in v for v in violations(mutated))


def test_the_lock_notices_lc_act_click_navigating():
    mutated = PAGE.replace("function lcActClick(){",
                           'function lcActClick(){ window.open("/x"); ', 1)
    assert mutated != PAGE
    assert any("window.open" in v for v in violations(mutated))


def test_the_lock_notices_lc_act_click_using_a_second_transport():
    mutated = PAGE.replace("function lcActClick(){",
                           'function lcActClick(){ new WebSocket("ws://x"); ', 1)
    assert mutated != PAGE
    assert any("second transport" in v for v in violations(mutated))


def test_the_lock_notices_lc_act_click_assigning_something_else():
    mutated = PAGE.replace('if(status) status.textContent="request failed";',
                           'if(status) status.textContent="request failed"; '
                           'status.title="x";', 1)
    assert mutated != PAGE
    assert any("lcActClick assigns" in v for v in violations(mutated))


def test_the_lock_notices_lc_act_click_fetching_a_different_manual_close_path():
    mutated = PAGE.replace(
        '`/api/manual_close/${key}/request`,{method:"POST"}',
        '`/api/manual_close/${key}/request2`,{method:"POST"}', 1)
    assert mutated != PAGE
    assert any("lcActClick's own fetches are not exactly the one pinned one" in v
              for v in violations(mutated))


def test_the_lock_notices_the_second_handler_detached_from_lc_act_click():
    mutated = PAGE.replace("b.onclick=lcActClick;", "b.onclick=function(){};", 1)
    assert mutated != PAGE
    assert any("not a plain reference to lcActClick" in v for v in violations(mutated))


def test_the_page_gained_a_control_that_acts_on_the_bot():
    """Each way a control could be smuggled in under the cover of 'navigation'.

    The tab links were allowed because following one only changes the URL hash.
    A link that goes to a path (``/api/...``), a link with no ``data-tab`` that
    looks like a normal anchor, a ``data-tab`` on a button or a div, a click
    listener, a second ``hashchange`` handler that does a little more, a tab link
    that opens a window -- each is exactly what the widening must not have let
    through. Every one must produce a violation.
    """
    # LAYOUT C (26 Nov 2026): the page has no tab links any more, so each mutant is a link put into the markup at a place that exists
    # (the pair region's caption), where the tab links used to be replaced. The good link is not a violation (the lock is unchanged);
    # every bad one is.
    nav_link = '<a class="tab" data-tab="paper" href="#paper">Paper Trading</a>'
    anchor = '<div class="cap" id="pairasof">'
    assert anchor in PAGE, "premise: the markup the mutations are put into is still there"
    assert violations(PAGE.replace(anchor, anchor + nav_link, 1)) == [], "the lock's rule for a navigation link changed"
    mutants = {
        "a tab link to a path": nav_link.replace('href="#paper"', 'href="/api/halt/clear"'),
        "a tab link to another site": nav_link.replace('href="#paper"', 'href="https://x.test/#paper"'),
        "an anchor with no data-tab": '<a class="tab" href="#paper">Paper Trading</a>',
        "an anchor to a path with no data-tab": '<a href="/api/halt/clear">halt</a>',
        "data-tab on a div": '<div class="tab" data-tab="paper">Paper Trading</div>',
        "data-tab on a button": '<button class="tab" data-tab="paper">Paper Trading</button>',
        "data-tab and href that disagree": nav_link.replace('href="#paper"', 'href="#shadow"'),
        "a tab that is not a tab": nav_link.replace('data-tab="paper" href="#paper"',
                                                    'data-tab="halt" href="#halt"'),
        "a tab link with a click handler": nav_link.replace("<a ", '<a onclick="go()" '),
        "a tab link that opens a window": nav_link.replace("<a ", '<a target="_blank" '),
    }
    for what, tag in mutants.items():
        mutated = PAGE.replace(anchor, anchor + tag, 1)
        assert mutated != PAGE, what
        assert violations(mutated), f"the lock let this through: {what}"
    # And in the script: a second listener, a hashchange handler that does more,
    # a navigation by assignment, a second transport.
    hook = "function renderOpenChip(acct){"
    scripted = {
        "a click listener": hook + ' window.addEventListener("click", ()=>1); ',
        "a second hashchange listener": hook + ' window.addEventListener("hashchange", onHashChange); ',
        "a location assignment": hook + ' window.location.href="/api/x"; ',
        "a beacon": hook + ' navigator.sendBeacon("/api/x"); ',
        "a window.open": hook + ' window.open("/api/x"); ',
    }
    for what, code in scripted.items():
        mutated = PAGE.replace(hook, code, 1)
        assert mutated != PAGE, what
        assert violations(mutated), f"the lock let this through: {what}"
    grows = PAGE.replace("  applyTab();\n  if(lastD) paint(lastD);",
                         "  applyTab();\n  get(\"/api/x\");\n  if(lastD) paint(lastD);", 1)
    assert grows != PAGE and any("onHashChange" in v for v in violations(grows))
    template = PAGE.replace(' <a data-tab="${esc(i.link)}" href="#${esc(i.link)}">',
                            ' <a data-tab="${esc(i.link)}" href="/api/${esc(i.link)}">', 1)
    assert template != PAGE and violations(template), "a script-built tab link to a path"


# ---- The Tesla chart's switch (TSLA-CHART, part P2, 7 Dec 2026): one more script-built link template, pinned exactly once ---------------------------------
def test_the_chart_switch_is_one_link_template_and_the_lock_is_not_widened():
    """The chart's timeframe and style switch is `<a class="tcl..." data-tab="${esc(h)}" href="#${esc(h)}">`, built by ONE function (`tslaLinkHtml`) and
    nowhere else. The lock's own navigation rule accepts it (the name equals the target, the target is a hash), so the lock is not widened and not narrowed; this
    test pins the template exactly once and shows that the lock still catches it going wrong. It rests on his answer of Thu 26 Nov 2026, 13:40:02 ET, "5. Filters
    as address links (page-lock test change): yes"; that this covers the chart's switch is a reading (the page-lock change of that answer is not made: no rule of the
    lock changed)."""
    _markup, script = _split(PAGE)
    template = r'<a class="tcl\$\{on\?" on":""\}" data-tab="\$\{esc\(h\)\}" href="#\$\{esc\(h\)\}">'
    assert len(re.findall(template, script)) == 1
    assert violations(PAGE) == []
    good = '<a class="tcl${on?" on":""}" data-tab="${esc(h)}" href="#${esc(h)}">'
    assert good in PAGE
    for what, bad in {
        "a path": good.replace('href="#${esc(h)}"', 'href="/api/${esc(h)}"'),
        "another site": good.replace('href="#${esc(h)}"', 'href="https://x.test/#${esc(h)}"'),
        "a name that is not the target": good.replace('href="#${esc(h)}"', 'href="#${esc(h)}x"'),
        "no data-tab": good.replace(' data-tab="${esc(h)}"', ""),
        "a target attribute": good.replace(">", ' target="_blank">'),
    }.items():
        mutated = PAGE.replace(good, bad, 1)
        assert mutated != PAGE, what
        assert violations(mutated), f"the lock let this chart link through: {what}"
