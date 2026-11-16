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

# LLM-CONSOLE Features 7 and 7b (14 Nov 2026): the first three real controls this page has
# ever had -- long_term's own Apply/Reject, and the Sell button -- each pinned to this EXACT
# markup, built only inside lcProposalRowHtml/manualCloseButtonHtml, never in static markup.
# A widening of this lock, not a removal of it: every OTHER forbidden tag, every other
# `<button>` occurrence, and every other way to act on the page stay fully banned, proven by
# the mutation tests below exactly as the UI-3 widening (navigation) was proven.
#
# RUN-COUNCIL-NOW (15 Nov 2026): a FOURTH control, the SAME widening pattern again --
# "Run Council Now", built only inside lcRunNowButtonHtml, never in static markup, pinned
# byte-for-byte exactly like the first three. Not per-row like the other three (it has no
# `data-key` driven by server data -- `data-key="run_now"` is a hardcoded literal, reusing
# lcActClick's existing key-based status-span lookup for its own dedicated span rather than
# adding a special case).
LC_APPLY_BUTTON = '<button class="lc-act" data-action="apply" data-key="${k}">Apply</button>'
LC_DISMISS_BUTTON = '<button class="lc-act" data-action="dismiss" data-key="${k}">Reject</button>'
MC_SELL_BUTTON = '<button class="lc-act" data-action="sell" data-key="${s}">Sell</button>'
# RUN-NOW-TRIGGER-PER-STRATEGY (16 Nov 2026): the single "Run Council Now" button above is
# now ONE parameterised template (``lcRunNowButtonHtml(strategy,label)``), called once for
# the original global button and once per strategy for the two new sections ("Paper
# Trading"/"Shadow Trading") -- still ONE literal `<button>` occurrence in the SOURCE text
# (the thing this lock counts), exactly like `LC_APPLY_BUTTON`/`LC_DISMISS_BUTTON` are
# already one template reused per proposal row.
LC_RUN_COUNCIL_BUTTON = (
    '<button class="lc-act" data-action="run_now" data-key="${key}"${attr}>'
    '${buttonText}</button>')
# The three fetches this feature may make beyond the page's own original GET: a POST to
# run_now_request (no interpolation -- a single, global action, not per-row), a POST to the
# manual-close route (key an OCC symbol already shown on the position row the button sits
# on), and a POST to the long_term council-proposal route (key/verb both this page's own
# data -- `key` one of long_term's whitelisted settings keys, `verb` the clicked button's own
# hardcoded "apply"/"dismiss" attribute, never free text) -- nothing else. Source order:
# lcActClick's own ternary checks run_now first, then sell, then the long_term branch.
RUN_NOW_FETCH_ARGS = (
    '`/api/run_now_request${scopedStrategy?`?strategy=${scopedStrategy}`:""}`,'
    '{method:"POST"}')
LC_FETCH_ARGS = '`/api/long_term/council_proposals/${key}/${verb}`,{method:"POST"}'
MC_FETCH_ARGS = '`/api/manual_close/${key}/request`,{method:"POST"}'


def _split(html: str) -> tuple[str, str]:
    """(markup without comments, script without comments)."""
    no_html_comments = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    scripts = SCRIPT_RE.findall(no_html_comments)
    markup = SCRIPT_RE.sub("", no_html_comments)
    return markup, strip_comments("\n".join(scripts))


TAB_NAMES = ("paper", "shadow", "llm-council", "data")
# UI-8 step 1 (2026-11-05): twelve tabs down to two; 8 Nov 2026 added two more, deliberately,
# on top of that cut (LLM Council, Data) -- not a regrowth of the twelve it removed.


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
    # `<button` is narrowly allowed, exactly four times: long_term's own Apply/Reject, the
    # Sell button, and (RUN-COUNCIL-NOW) Run Council Now -- script-built only, never in
    # static markup, and never a fifth one.
    button_count = low.count("<button")
    if "<button" in markup.lower():
        found.append("<button appears in static markup, never allowed there")
    elif button_count != 4:
        found.append(f"<button appears {button_count} time(s) in the page (exactly 4 allowed)")
    elif (script.count(LC_APPLY_BUTTON) != 1 or script.count(LC_DISMISS_BUTTON) != 1
          or script.count(MC_SELL_BUTTON) != 1 or script.count(LC_RUN_COUNCIL_BUTTON) != 1):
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
    # Features 7/7b, and RUN-COUNCIL-NOW) exactly the three pinned POSTs -- never a fifth,
    # and never any of these four changed. Source order, not sorted: `lcActClick`'s own
    # ternary checks run_now first, then the manual-close branch, then the long_term one.
    fetches = re.findall(r"\bfetch\(([^)]*)\)", script)
    if fetches != ["p,{signal}", RUN_NOW_FETCH_ARGS, MC_FETCH_ARGS, LC_FETCH_ARGS]:
        found.append(f"fetch calls are not exactly the four allowed: {fetches}")
    for key in ("body", "headers"):
        if re.search(rf"[{{,]\s*{key}\s*:", script):
            found.append(f"an object key named {key}: in the script")
    # `method:` is allowed exactly three times, and only as the three pinned POSTs above.
    method_matches = re.findall(r"[{,]\s*method\s*:", script)
    if len(method_matches) > 3:
        found.append(f"method: appears {len(method_matches)} times (at most 3 allowed)")
    elif method_matches and script.count('{method:"POST"}') != len(method_matches):
        found.append("a method: key is not the pinned {method:\"POST\"}")
    # Exactly TWO `.on<event>=` assignments: the original click-to-expand in renderTrades,
    # and (LLM-CONSOLE Feature 7) the lc-act wiring inside lcWireButtons.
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
                if act_fetches != [RUN_NOW_FETCH_ARGS, MC_FETCH_ARGS, LC_FETCH_ARGS]:
                    found.append(
                        f"lcActClick's own fetches are not exactly the three pinned ones: "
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
    """The seven tab links are the whole of what the widened lock lets in."""
    markup, _ = _split(PAGE)
    nav = re.search(r'<nav class="tabs".*?</nav>', markup, re.S).group(0)
    tabs = re.findall(r'<a class="tab" data-tab="([\w-]+)" href="#([\w-]+)">', nav)
    assert [t for t, _h in tabs] == list(TAB_NAMES)
    assert all(t == h for t, h in tabs)
    assert violations(PAGE) == []


# ---- LLM-CONSOLE Feature 7: the lock widened by exactly two controls, nothing else -------
def test_the_lock_notices_a_fifth_button():
    """RUN-COUNCIL-NOW: the real page now has 4 pinned buttons, not 3 -- a 5th must still
    be caught, exactly as a 4th was before this widening."""
    mutated = PAGE.replace(LC_APPLY_BUTTON, LC_APPLY_BUTTON + "<button>extra</button>", 1)
    assert mutated != PAGE
    assert any("4 allowed" in v or "not exactly the pinned" in v for v in violations(mutated))


def test_the_lock_notices_a_button_moved_into_static_markup():
    mutated = PAGE.replace('<div class="cap" id="pairasof">',
                           '<div class="cap" id="pairasof"><button class="lc-act" '
                           'data-action="apply" data-key="x">Apply</button>', 1)
    assert mutated != PAGE
    assert any("static markup" in v for v in violations(mutated))


def test_the_lock_notices_a_changed_lc_act_button():
    mutated = PAGE.replace(LC_DISMISS_BUTTON,
                           LC_DISMISS_BUTTON.replace("Reject", "Reject now"), 1)
    assert mutated != PAGE
    assert any("not exactly the pinned" in v for v in violations(mutated))


def test_the_lock_notices_a_changed_sell_button():
    mutated = PAGE.replace(MC_SELL_BUTTON, MC_SELL_BUTTON.replace("Sell", "Sell now"), 1)
    assert mutated != PAGE
    assert any("not exactly the pinned" in v for v in violations(mutated))


def test_the_lock_notices_a_changed_run_council_now_button():
    """The label is now `${label}` (RUN-NOW-TRIGGER-PER-STRATEGY), so there is no English
    word left in the pinned template to mutate -- mutate the action verb instead, the same
    proof `LC_APPLY_BUTTON`'s own sibling check would use."""
    mutated = PAGE.replace(LC_RUN_COUNCIL_BUTTON,
                           LC_RUN_COUNCIL_BUTTON.replace('data-action="run_now"',
                                                         'data-action="run_soon"'), 1)
    assert mutated != PAGE
    assert any("not exactly the pinned" in v for v in violations(mutated))


def test_the_lock_notices_a_fifth_fetch():
    """RUN-COUNCIL-NOW: the real page now has 4 pinned fetches, not 3 -- a 5th must still
    be caught, exactly as a 4th was before this widening."""
    mutated = PAGE.replace("function lcActClick(){",
                           'function lcActClick(){ fetch("/api/x"); ', 1)
    assert mutated != PAGE
    assert any("not exactly the four allowed" in v
              or "not exactly the three pinned ones" in v for v in violations(mutated))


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


def test_the_lock_notices_lc_act_click_fetching_a_different_path():
    mutated = PAGE.replace(
        '`/api/long_term/council_proposals/${key}/${verb}`,{method:"POST"}',
        '`/api/long_term/council_proposals/${key}/${verb}2`,{method:"POST"}', 1)
    assert mutated != PAGE
    assert any("lcActClick's own fetches are not exactly the three pinned ones" in v
              for v in violations(mutated))


def test_the_lock_notices_lc_act_click_fetching_a_different_manual_close_path():
    mutated = PAGE.replace(
        '`/api/manual_close/${key}/request`,{method:"POST"}',
        '`/api/manual_close/${key}/request2`,{method:"POST"}', 1)
    assert mutated != PAGE
    assert any("lcActClick's own fetches are not exactly the three pinned ones" in v
              for v in violations(mutated))


def test_the_lock_notices_lc_act_click_fetching_a_different_run_now_path():
    mutated = PAGE.replace(
        RUN_NOW_FETCH_ARGS,
        RUN_NOW_FETCH_ARGS.replace("run_now_request", "run_now_request2"), 1)
    assert mutated != PAGE
    assert any("lcActClick's own fetches are not exactly the three pinned ones" in v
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
    nav_link = '<a class="tab" data-tab="paper" href="#paper">Paper Trading</a>'
    assert nav_link in PAGE, "premise: the markup the mutations replace is still there"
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
        mutated = PAGE.replace(nav_link, tag, 1)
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
