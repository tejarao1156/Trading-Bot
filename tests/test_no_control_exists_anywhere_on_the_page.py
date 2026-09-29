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
"""
import re

from tests.test_dashboard_render import INDEX, SCRIPT_RE, strip_comments

FORBIDDEN_TAGS = ("<button", "<form", "<input", "<select", "<textarea")


def _split(html: str) -> tuple[str, str]:
    """(markup without comments, script without comments)."""
    no_html_comments = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    scripts = SCRIPT_RE.findall(no_html_comments)
    markup = SCRIPT_RE.sub("", no_html_comments)
    return markup, strip_comments("\n".join(scripts))


def violations(html: str) -> list[str]:
    markup, script = _split(html)
    whole = markup + "\n" + script
    found: list[str] = []
    low = whole.lower()
    for tag in FORBIDDEN_TAGS:
        if tag in low:
            found.append(f"{tag} appears in the page")
    if "contenteditable" in low:
        found.append("contenteditable appears in the page")
    # An `on*=` attribute, in markup or in a template literal.
    for m in re.finditer(r"<[a-zA-Z][^<>]*?\son[a-z]+\s*=", whole):
        found.append(f"an event-handler attribute: {m.group(0)[-40:]!r}")
    if "addEventListener(" in script:
        found.append("addEventListener( appears in the script")
    for m in re.finditer(r"createElement\(\s*[\"'](button|form|input|select|textarea)[\"']",
                         script):
        found.append(f"createElement({m.group(1)})")
    # `fetch` is the page's only network call, and it is a plain GET.
    fetches = re.findall(r"\bfetch\(([^)]*)\)", script)
    if fetches != ["p,{signal}"]:
        found.append(f"fetch is not exactly one GET of a path: {fetches}")
    for key in ("method", "body", "headers"):
        if re.search(rf"[{{,]\s*{key}\s*:", script):
            found.append(f"an object key named {key}: in the script")
    # Exactly ONE `.on<event>=` assignment: the click-to-expand in renderTrades.
    handlers = [m for m in re.finditer(r"\.(on[a-z]+)\s*=(?!=)", script)]
    if len(handlers) != 1:
        found.append(f"{len(handlers)} .on<event>= assignments (exactly one allowed)")
    else:
        m = handlers[0]
        render = re.search(r"function renderTrades\(.*?\n\}\n", script, re.S)
        if not (render and render.start() < m.start() < render.end()):
            found.append("the one handler is not inside renderTrades")
        elif m.group(1) != "onclick":
            found.append(f"the one handler is {m.group(1)}, not onclick")
        else:
            body = script[m.end():script.index("};", m.end()) + 2]
            if re.search(r"\b(get|fetch)\(", body):
                found.append("the click handler makes a network call")
            assigned = set(re.findall(r"\.(\w+)\s*=(?!=)", body))
            if not assigned <= {"hidden", "textContent"}:
                found.append(f"the click handler assigns {sorted(assigned - {'hidden', 'textContent'})}")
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
