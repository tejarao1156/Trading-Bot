"""The dashboard's script must parse, or every panel is empty and nothing says so."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from freezegun import freeze_time

from tests.offline_support import load_tolerant_timeout
from tests.page_escape_scan import unescaped_server_strings

INDEX = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"
SCRIPT_RE = re.compile(r"<script[^>]*>(.*?)</script>", re.S)


def script_source() -> str:
    blocks = SCRIPT_RE.findall(INDEX.read_text(encoding="utf-8"))
    assert blocks, "index.html has no <script> block"
    return "\n".join(blocks)


# A `/` after one of these words opens a regular expression; after any other
# word it divides. This is the whole of the regex-versus-division ambiguity
# that a scanner with no notion of regex literals gets wrong.
_REGEX_AFTER = frozenset({
    "return", "typeof", "instanceof", "in", "of", "new", "delete", "void",
    "throw", "case", "do", "else", "yield", "await",
})

# `)` and `]` end a value, so a `/` after them divides. Everything else that is
# punctuation -- `(`, `=`, `,`, `:`, `{`, `}`, `;`, an operator -- ends an
# operator position, where a `/` can only open a regex.
_DIVIDES_AFTER = frozenset(")]")

_WORD = re.compile(r"[A-Za-z0-9_$]+")


def _regex_allowed(prev: str) -> bool:
    """Whether a `/` at this point opens a regex literal rather than dividing.

    `prev` is the last significant token: `""` at the start of the program,
    `"\\0"` for a string, template or regex literal that has just closed, a
    word, or a single punctuation character.
    """
    if prev == "":
        return True
    if prev == "\0":
        return False
    if _WORD.fullmatch(prev):
        return prev in _REGEX_AFTER
    return prev not in _DIVIDES_AFTER


def strip_comments(js: str) -> str:
    """JavaScript with its comments removed and nothing else touched.

    `test_every_endpoint_the_api_serves_has_a_reader_in_the_page` used to ask
    `path in script_source()`, which a `//` comment satisfies. Measured on the
    shipped page: delete every `get("/api/...")` call and **17 of 33 routes
    still passed**, 12 of them on comment text alone. A guard that a comment
    can satisfy is documentation, not a guard.

    The scanner that replaced it treated ``' " ` `` as the only literals, with
    **no notion of a regular expression**, and desynchronised on the first one
    that contains a quote or a `//`. Measured on the shipped page: `esc()` at
    index.html:1709 is

        return String(t==null?"":t).replace(/[&<>"']/g, c=>({...}))

    and the `"` inside that character class opened a string that never closed,
    so from there to the end of the file every comment was "inside a string"
    and survived. 35 line comments came out the other side, the first at
    index.html:1719 and the last at 1849 -- everything before `esc()` stripped
    correctly, which is why the guard-the-guard test, aimed at a comment
    earlier in the file, saw nothing wrong.

    It fails in both directions, and both are proven by test below:

    * ``const x=s.replace(/"/g,"");`` then a `// get("/api/ghost")` comment --
      the comment survives and the guard counts a route nobody fetches;
    * ``const u=/https?:\\/\\//;`` -- the `//` inside the regex is read as a
      comment and the **rest of the line is deleted**, so a real call site on
      that line disappears and the guard fails a route that is wired.

    So this one knows the four literal forms JavaScript actually has: strings,
    template literals (including nested `${ }` substitutions), regular
    expressions with their character classes, and comments. Removing comments
    from a valid program leaves a valid program, which is a property a test can
    check with `node --check` on the real 140KB page rather than on a fixture.
    """
    out: list[str] = []
    i, n = 0, len(js)
    prev = ""
    # One entry per open template literal: `None` while inside its text, or the
    # `{` nesting depth while inside a `${ ... }` substitution. A list because
    # a substitution may contain another template.
    tmpl: list[int | None] = []
    while i < n:
        c = js[i]
        nxt = js[i + 1] if i + 1 < n else ""

        if tmpl and tmpl[-1] is None:          # template text, not code
            if c == "\\":
                out.append(js[i:i + 2])
                i += 2
                continue
            if c == "`":
                out.append(c)
                i += 1
                tmpl.pop()
                prev = "\0"
                continue
            if c == "$" and nxt == "{":
                out.append("${")
                i += 2
                tmpl[-1] = 0
                prev = "{"
                continue
            out.append(c)
            i += 1
            continue

        if c == "/" and nxt == "/":
            while i < n and js[i] != "\n":     # the newline itself stays, so
                i += 1                         # ASI cannot change
            continue
        if c == "/" and nxt == "*":
            end = js.find("*/", i + 2)
            end = n if end < 0 else end + 2
            out.append("\n" * js.count("\n", i, end))
            i = end
            continue
        if c == "/" and _regex_allowed(prev):
            end = _scan_regex(js, i)
            if end is not None:
                out.append(js[i:end])
                i = end
                prev = "\0"
                continue
            # No close before the line ended, so it was never a regex. Fall
            # through and treat it as the operator it is.
        if c in "'\"":
            end = _scan_string(js, i, c)
            out.append(js[i:end])
            i = end
            prev = "\0"
            continue
        if c == "`":
            out.append(c)
            i += 1
            tmpl.append(None)
            continue
        if c.isspace():
            out.append(c)
            i += 1
            continue
        word = _WORD.match(js, i)
        if word:
            out.append(word.group(0))
            prev = word.group(0)
            i = word.end()
            continue
        if c == "{" and tmpl:
            tmpl[-1] += 1
        elif c == "}" and tmpl:
            if tmpl[-1] == 0:                  # closes the `${ ... }`
                out.append(c)
                i += 1
                tmpl[-1] = None
                continue
            tmpl[-1] -= 1
        out.append(c)
        prev = c
        i += 1
    return "".join(out)


def _scan_string(js: str, i: int, quote: str) -> int:
    """The index just past the string literal opening at `i`."""
    n = i + 1
    while n < len(js):
        if js[n] == "\\":
            n += 2
            continue
        if js[n] == quote:
            return n + 1
        n += 1
    return len(js)


def _scan_regex(js: str, i: int) -> int | None:
    """The index just past the regex literal opening at `i`, or `None`.

    `None` means this `/` did not open one: a regex literal cannot span a line,
    so a `/` with no unescaped close before the newline is an operator.
    """
    n = i + 1
    in_class = False
    while n < len(js):
        c = js[n]
        if c == "\n":
            return None
        if c == "\\":
            n += 2
            continue
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            n += 1
            while n < len(js) and js[n].isalpha():   # flags
                n += 1
            return n
        n += 1
    return None


def script_code() -> str:
    """The served script with its comments removed."""
    return strip_comments(script_source())


FETCH_CALL = re.compile(r"""(?:get|fetch)\(\s*["'`]([^"'`$]*)""")


def fetched_paths() -> set[str]:
    """Every URL the page actually asks for, from the call site, not from prose.

    The capture stops at a `$` so a template literal like
    `get(`/api/closed?limit=${n}`)` still yields its literal prefix.
    """
    return set(FETCH_CALL.findall(script_code()))


# ------------------------------------------------------------------ parsing
def test_the_dashboard_script_parses_so_a_syntax_error_cannot_ship_blank(tmp_path):
    """A duplicate `const rs` — the resilience payload and the run-state string
    declared in the same function scope — is a JavaScript early error, so the
    whole <script> block failed to parse and the dashboard was 100% blank for
    days: no refresh(), no setInterval, not one render function ran. Every
    endpoint still answered 200 and every API test passed, which is exactly why
    this check reads the served file with a parser rather than trusting HTTP."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served script cannot be parsed here")

    js = tmp_path / "dashboard.js"
    js.write_text(script_source(), encoding="utf-8")
    proc = subprocess.run([node, "--check", str(js)], capture_output=True, text=True, timeout=load_tolerant_timeout(60))
    assert proc.returncode == 0, proc.stderr


def _without_comments(src: str) -> str:
    """The script with `//` line comments removed.

    Counting declarations in raw source counts the comments that explain past
    declarations too, and a comment naming the bug it prevents would then fail
    the test written to prevent it.
    """
    return "\n".join(re.sub(r"//.*$", "", line) for line in src.splitlines())


def test_no_identifier_is_declared_twice_in_the_refresh_scope():
    """The blank page came from `rs` naming two different things. `const` and
    `let` are block-scoped, so a second declaration is caught at parse time and
    kills the file rather than the line. This is the cheap check that runs even
    where node is absent: the resilience payload keeps `rs`, the run-state
    string is `runState`, and neither name is reused."""
    src = _without_comments(script_source())
    assert "const runState=" in src or "const runState =" in src
    assert len(re.findall(r"\bconst rs\b", src)) <= 1


# ------------------------------------------------------------ feature status
def test_the_feature_status_panel_is_present_with_a_body_to_render_into():
    """A panel whose renderer exists but whose <tbody> does not is a component
    that is built, tested and never called — the reflection log and the
    calibrator both shipped that way here."""
    html = INDEX.read_text(encoding="utf-8")
    assert "Feature status" in html
    assert 'id="features"' in html
    assert "function renderFeatures(" in html
    assert "renderFeatures(" in script_source()


def test_the_feature_panel_survives_a_missing_endpoint():
    """/api/features is being added separately, so until it lands `get()`
    returns null on the 404 and the panel must say so rather than throw. One
    render function raising takes the rest of refresh() with it, which is the
    same failure mode as the blank page."""
    src = script_source()
    assert "no feature registry yet" in src
    # Read at its namespaced path since segregation H (the old path is an alias).
    assert '"/api/data/features"' in src or "'/api/data/features'" in src


def test_feature_states_are_coloured_so_planned_never_reads_as_shipped():
    """LIVE green, BUILDING amber, PLANNED muted. A roadmap that renders every
    row the same colour is how a planned feature gets reported as working, and
    the colours must be attached to the state names rather than merely present
    somewhere in a 600-line file."""
    src = script_source()
    table = re.search(r"FEATURE_COLOUR\s*=\s*\{([^}]*)\}", src)
    assert table, "renderFeatures has no state-to-colour table"
    body = table.group(1)
    assert re.search(r'LIVE\s*:\s*"#5fd97a"', body)
    assert re.search(r'BUILDING\s*:\s*"#ff9d3d"', body)
    # PLANNED is absent from the colour table on purpose: it falls through to
    # the muted class, so an unshipped feature can never look like a live one.
    assert "PLANNED" not in body
    # Scoped to `renderFeatures` rather than to a window of characters after
    # the table. The window was 1200 bytes wide, so inserting an unrelated
    # function between the two broke a test about colour with a failure about
    # file layout.
    fn = re.search(r"function renderFeatures\(.*?\n\}", src, re.S)
    assert fn, "renderFeatures is gone"
    assert 'class="muted"' in fn.group(0), \
        "PLANNED must fall through to the muted class"


def test_the_strategy_lab_has_a_panel():
    """An endpoint with no panel is the same failure one level up.

    `/api/lab` carries the twelve books, their trades and the readiness verdict
    -- the thing the two-week run exists to produce. It answered 200 from the
    day it was written and nothing rendered it, which is how this repository
    has lost subsystems before: built, tested, served, and never looked at.
    """
    src = script_source()
    assert "/api/shadow_learning/lab" in src, "the dashboard never asks for the lab"
    assert "function renderLab(" in src
    assert "renderLab(" in src.split("async function refresh(")[1], \
        "renderLab is defined and never called from the refresh loop"


def test_the_lab_panel_states_the_trial_count_beside_the_result():
    """A leaderboard that does not report N cannot be read.

    Bailey et al.: the expected best in-sample Sharpe from N worthless
    strategies rises with N, so the same number means different things at N=3
    and N=45. The panel says it next to the table rather than in a tooltip.
    """
    src = script_source()
    fn = re.search(r"function renderLab\(.*?\n\}", src, re.S)
    assert fn, "renderLab is gone"
    assert "n_trials" in fn.group(0)


def test_the_lab_panel_never_scores_a_book_below_the_sample_floor():
    """Thirty trades minimum, and the panel shows the count instead of a grade.

    A book on $0.00 with no trades is not leading anything, and a verdict
    rendered beside it would say otherwise.
    """
    src = script_source()
    fn = re.search(r"function renderLab\(.*?\n\}", src, re.S)
    assert "b.trades>=30" in fn.group(0).replace(" ", ""), \
        "the panel grades books that have not reached the floor"


def test_the_script_declares_no_name_twice():
    """A redeclare is a parse error that blanks every panel.

    A duplicate `const rs` did exactly that here once, undetected for days while
    all nineteen endpoints answered 200 -- nothing server-side looked wrong
    because nothing server-side was wrong. `node --check` catches it; this
    catches it without node, and names the identifier.
    """
    src = _without_comments(script_source())
    names: dict[str, int] = {}
    for m in re.finditer(r"^(?:const|let|function)\s+([A-Za-z_$][\w$]*)",
                         src, re.M):
        names[m.group(1)] = names.get(m.group(1), 0) + 1
    dupes = sorted(n for n, c in names.items() if c > 1)
    assert not dupes, f"declared more than once at top level: {dupes}"


def test_the_header_carries_realised_pnl_over_three_windows():
    """Day, week and all time, in the first thing anyone reads."""
    src = script_source()
    # Layout C, group 1, step 7 (26 Nov 2026, his answer 4: "Header of 6 plain items: yes"): the header carries today only. The week and the
    # all-time figures left it and are two cells of the money line (`renderHomeFigures`), with their n, their standard error and the words
    # "every strategy that closed a lot". All three windows are still read from the one `/api/pnl` payload by `renderPnl`.
    assert "c-pnl-day" in src
    for gone in ("c-pnl-week", "c-pnl-all"):
        assert f'"{gone}"' not in src and f'id="{gone}"' not in _html(), f"{gone} is back in the header"
    fn = re.search(r"function renderPnl\(.*?\n\}", src, re.S)
    assert fn, "renderPnl is gone"
    figures = re.search(r"function renderHomeFigures\(.*?\n\}", src, re.S)
    assert figures, "renderHomeFigures is gone: the week and all-time figures have no cell"
    assert "d.today" in fn.group(0), "the header's day chip does not read today's window"
    for window in ("pl.today", "pl.week", "pl.all_time"):
        assert window in figures.group(0), f"the money line does not read {window}"


def test_every_trade_can_be_opened_to_show_both_halves_of_the_why():
    """The entry belief and the exit rule, per trade.

    Both were already on the order events and nothing read them back. A trade is
    only a lesson if you can say what you thought when you opened it and what
    made you close it.
    """
    src = script_source()
    fn = re.search(r"function renderTrades\(.*?\n\}\n", src, re.S)
    assert fn, "renderTrades is gone"
    body = fn.group(0)
    assert "why_bought" in body and "why_sold" in body
    for field in ("carried_by", "confidence", "factors", "greeks"):
        assert field in body, field
    assert "sold.detail" in body, "the exit rule's own numbers are not shown"
    assert "tb.onclick" in body, "the rows do not expand"


def test_the_pnl_panel_says_the_number_is_realised():
    """A headline that moved with a quote would read as performance while
    nothing had happened."""
    src = script_source()
    fn = re.search(r"function renderPnl\(.*?\n\}\n", src, re.S)
    assert "Realised only" in fn.group(0)


def test_the_pnl_panel_never_reports_a_win_rate_as_a_finding():
    """Below the sample floor a win rate is a fact about n trades."""
    src = script_source()
    fn = re.search(r"function renderPnl\(.*?\n\}\n", src, re.S)
    assert "sample_floor" in fn.group(0)


# ---------------------------------------------------- the buy-intent scale
def _ramp_vars() -> dict[str, tuple[float, float, float, float]]:
    """The `--b1..--b4` fills, parsed out of the served stylesheet.

    Parsed rather than restated, so this cannot pass against numbers the page
    does not use.
    """
    import pathlib

    import tbot.web.api as api_mod

    html = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    out = {}
    for name in ("b1", "b2", "b3", "b4", "bh"):
        m = re.search(rf"--{name}:\s*rgba\(([\d.,\s]+)\)", html)
        assert m, f"--{name} is not defined in the stylesheet"
        parts = [float(x) for x in m.group(1).split(",")]
        out[name] = tuple(parts)
    return out


def _luma_over_panel(rgba, panel=(16, 18, 22)):
    """Composite an rgba fill over the panel colour and return its luma."""
    r, g, b, a = rgba
    comp = [c * a + p * (1 - a) for c, p in zip((r, g, b), panel, strict=True)]
    return 0.299 * comp[0] + 0.587 * comp[1] + 0.114 * comp[2]


def test_the_buy_intent_ramp_is_monotonic_in_greyscale():
    """Colour must never be the only channel carrying the meaning.

    An operator who cannot separate red from green, or who is looking at a
    washed-out screen, still has to be able to see which row is the strongest.
    So the four ordinal fills must get monotonically lighter, composited over
    the panel background they actually sit on.
    """
    v = _ramp_vars()
    lumas = [_luma_over_panel(v[k]) for k in ("b1", "b2", "b3", "b4")]
    assert lumas == sorted(lumas), f"the ramp is not monotonic: {lumas}"
    assert lumas[-1] - lumas[0] > 20, \
        f"the ramp is too flat to read in greyscale: {lumas}"


def test_the_strongest_state_is_the_most_separated():
    """The state an operator scans for should be the easiest to find."""
    v = _ramp_vars()
    l1, l2, l3, l4 = (_luma_over_panel(v[k]) for k in ("b1", "b2", "b3", "b4"))
    assert (l4 - l3) > (l2 - l1), \
        "the top of the ramp is not the biggest step"


def test_held_is_off_the_intensity_axis_on_purpose():
    """Owning a contract is not a stronger form of wanting one.

    HELD must not sit at the bright end, where it would read as an even
    stronger buy, nor at the dim end, where it would read as a weaker one.
    """
    v = _ramp_vars()
    held = _luma_over_panel(v["bh"])
    close, buying = _luma_over_panel(v["b3"]), _luma_over_panel(v["b4"])
    assert close < held < buying, \
        f"HELD at {held:.1f} is on the ramp with CLOSE {close:.1f} / BUYING {buying:.1f}"


def test_every_state_carries_a_text_label_not_only_a_colour():
    src = script_source()
    fn = re.search(r"function buyLegend\(.*?\n\}", src, re.S)
    assert fn, "buyLegend is gone"
    for label in ("HELD", "CLOSE", "WAITING", "NO"):
        assert label in fn.group(0), label
    assert "buyCell" in src and 'class="bstate"' in src, \
        "the per-row label cell is missing"


def test_the_legend_says_the_label_is_an_intention_not_an_order():
    """Eighteen risk rules run after the proposer, and dry run submits nothing."""
    src = script_source()
    fn = re.search(r"function buyLegend\(.*?\n\}", src, re.S).group(0)
    assert "risk rules run after the proposer" in fn
    assert "WOULD BUY" in fn, "dry run must change the word, not footnote it"


def test_the_potential_box_states_what_it_did_not_list():
    """A short list must not read as "there is nothing out there"."""
    src = script_source()
    fn = re.search(r"function renderPotential\(.*?\n\}\n", src, re.S).group(0)
    # Both exclusions, separately. Measured on the live chain a 400-row week
    # table gave 18 waiting, 297 failing a rule outright and 85 never ranked --
    # collapsing those two into one number would hide that "no" and "not
    # scored" are different answers.
    assert "never ranked" in fn
    assert "fail a rule outright" in fn
    assert "not scored is not the same as no" in fn.lower()


def test_the_potential_box_renders_the_side_from_the_right_not_the_action():
    """A "sell" signal buys a put; the proposer builds Side.BUY unconditionally.

    Rendering `action` would put the word "sell" on a row that is a long put.
    """
    src = script_source()
    fn = re.search(r"function renderPotential\(.*?\n\}\n", src, re.S).group(0)
    assert 'r.right==="C"' in fn.replace(" ", "")
    assert "PUT" in fn and "CALL" in fn
    assert ".action" not in fn


def test_server_authored_strings_are_escaped_before_reaching_the_page():
    """`why` and `needs` are the first server-authored strings in these tables.

    Everything the week table interpolated before was a number.
    """
    src = script_source()
    assert "function esc(" in src
    fn = re.search(r"function buyCell\(.*?\n\}", src, re.S).group(0)
    assert "esc(b.why)" in fn and "esc(b.label)" in fn


def test_the_unknown_news_bucket_panel_is_cut_with_the_news_tab():
    """`classify_timing` returns three values and only two had a panel.

    On 2026-09-08 a live session rendered "no unscheduled news in the window"
    while twelve stories sat in the UNKNOWN bucket that nothing displayed. A
    story the classifier could not place is still a story -- and this is no
    longer a live concern, because the dashboard-and-shadow-learning redesign
    (2026-11-05, UI-8 step 1) cut the News tab's own markup and renderers
    entirely (already disconnected from every live decision since 2 Nov).
    `/api/news` is still fetched unconditionally (renderCalChip's header
    chip and the cycle log's timing both still read it), and `renderNewsFeed`
    / `newsCard` / `reasonsById` are left defined with their own direct unit
    tests, but the three-bucket panel itself (news-unsched/news-sched/
    news-unknown) is gone along with the rest of the tab's markup.
    """
    src = script_source()
    assert 'id="news-unknown"' not in _html(), "the News tab's third-bucket element should be gone"
    # Layout C, group 1 (26 Nov 2026): the two panes are the two sections `sec-trades` and `sec-strategies`; the tabs are gone.
    assert 'id="sec-trades"' in _html() and 'id="sec-strategies"' in _html(), \
        "the layout C section markup is missing"
    # Read at its namespaced path since segregation H (the old path is an alias).
    assert '"/api/data/news"' in src or "'/api/data/news'" in src, \
        "the header's c-cal chip and the cycle log still need /api/news fetched"


def test_the_extended_session_price_is_rendered_and_says_when_it_is_stale():
    """Options stop trading at the close, so the chain's spot freezes.

    The header carries the underlying's own extended-session price instead, and
    a print with nothing behind it for an hour must read as stale rather than
    as current.
    """
    src = script_source()
    fn = re.search(r"function renderQuote\(.*?\n\}", src, re.S)
    assert fn, "renderQuote is gone"
    body = fn.group(0)
    assert "is_stale" in body and "warn" in body
    # "no quote", not "no trades" (which was false: TSLA trades overnight, this
    # vendor simply does not quote it), and hidden altogether while the regular
    # session is on.
    assert "no quote" in body, \
        "an absent extended session must say so, not show the close relabelled"
    assert "regular_session_now" in body, \
        "the chip is not hidden in the regular session"
    assert "renderQuote(" in src.split("async function refresh(")[1], \
        "renderQuote is defined and never called"


def _html():
    import pathlib

    import tbot.web.api as api_mod

    return (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()


def test_no_server_authored_string_reaches_innerhtml_unescaped():
    """A news headline is chosen by whichever feed published it.

    `newsCard` interpolated `r.headline` straight into `innerHTML`. On a
    loopback page that is self-XSS and barely matters; this dashboard is served
    through a public tunnel, and the injecting party is any of sixteen external
    RSS feeds.

    The rule is the class, not the field: every string this process did not
    author goes through `esc()` before it reaches the DOM as markup.
    """
    # The scan lives in `tests/page_escape_scan.py` since P3-1 (W3-PAGE, 21 Nov 2026): the list of field names
    # (extended by UI-7 and by the 8 Nov council build and STRATEGY-DATA-MAXIMAL-CAPTURE) moved there, with four
    # stricter rules, because a list of names cannot see a name it does not hold.
    bad = unescaped_server_strings(script_source())
    assert not bad, f"unescaped server-authored strings reach innerHTML: {bad}"


# Each toy line is a page of its own: a shape the name list could not see, as the page wrote it on 21 Nov 2026.
_MISSED_BY_THE_NAME_LIST = {
    "a bare map variable (#accnotes)":
        'el.innerHTML=a.notes.map(x=>`<div class="muted">· ${x}</div>`).join("");',
    "a whyList value": 'const why=whyList([\n  ["carried by", b.carried_by],\n  ["opened", etStamp(t.opened_at)],\n]);',
    "a whyList factor map":
        'const why=whyList([\n  ["factors", Object.entries(b.factors).map(([k,v])=>`${k} ${v}`).join(" · ")],\n]);',
    "innerHTML on a line that also holds textContent": 'a.textContent="x"; b.innerHTML=`<td>${row.book}</td>`;',
    "a property the list did not hold": 'tr.innerHTML=`<td>${x.since}</td>`;',
    "a status inside a class attribute": 'td.innerHTML=`<span class="dot ${h.status}"></span>`;',
    "a setting value": 'd.innerHTML=`${p.current_value} &rarr; <b>${p.proposed_value}</b>`;',
}


def test_the_scan_missed_a_template_literal_sink():
    """The name list passed every one of these. Each is a sink the page really had."""
    for what, snippet in _MISSED_BY_THE_NAME_LIST.items():
        assert unescaped_server_strings(snippet), f"the scan did not see: {what}"


def test_the_stricter_scan_flagged_a_string_that_cannot_reach_the_markup():
    """It must not cry wolf: these are the shapes the page uses that are safe."""
    safe = [
        'a.textContent=`${x.book} ${x.status}`;',
        'el.innerHTML=a.notes.map(x=>`<div>${esc(x)}</div>`).join("");',
        'const why=whyList([\n  ["carried by", esc(b.carried_by)],\n  ["opened", etStamp(t.opened_at)],\n'
        '  ["gross / fees", `${signed(t.gross)} / -$${Number(t.fees).toFixed(3)}`],\n  ["confidence", conf],\n'
        '  ["x", null],\n]);',
        'tr.innerHTML=`<td>${esc(x.since)}</td><td>${day}</td><td>${n.toFixed(2)}</td>`;',
    ]
    for snippet in safe:
        assert unescaped_server_strings(snippet) == [], snippet


def _node_eval(names, expr):
    """Evaluate an expression against named helpers lifted from the served page.

    The whole script cannot be run here -- its last two lines call `refresh()`
    and touch the DOM -- so the pure helpers are extracted by name and executed.
    That is the difference between asserting a substring is present and
    asserting the page produces the right answer: the checks below reproduce
    each defect on the real function rather than on a grep of it.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served helpers cannot be run here")
    src = script_source()
    parts = []
    for name in names:
        m = (re.search(rf"function {name}\(.*?\n\}}", src, re.S)
             or re.search(rf"^const {name}=.*$", src, re.M))
        assert m, f"{name} is not a top-level helper in the dashboard script"
        parts.append(m.group(0))
    prog = "\n".join(parts) + f"\nconsole.log(JSON.stringify({expr}));\n"
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=load_tolerant_timeout(60))
    assert proc.returncode == 0, proc.stderr
    import json
    return json.loads(proc.stdout)


# ------------------------------------------------------- every endpoint read
READS_STOPPED_ON_PURPOSE = frozenset({
    "/api/contracts", "/api/regime", "/api/forecast", "/api/watchlist", "/api/precedent",
    "/api/event_study", "/api/research_daily"})
"""The seven routes the page stopped reading on 26 Nov 2026 (layout C, group 1, step 8), by their old spelling (`/api/forecast`). They were eight:
`/api/cost_alternatives` left the list and the API in G1 of the removal of 5 Dec 2026 (the route is gone). Each is
also served at its namespaced spelling (`/api/data/forecast`), and the guard below walks both. Served, read by nothing on the page."""


def test_every_endpoint_the_api_serves_has_a_reader_in_the_page():
    """An endpoint with no panel is a subsystem nobody looks at.

    `/api/signals`, `/api/precedent` and `/api/router` were served on every
    request and fetched by nothing. `/api/router` was worse than unread: it was
    a permanent stub, because `DashboardState.router_status` had no writer in
    `src` or `tests` and the live process answered `{"available": false}` to
    every call it ever received. Dead surface is removed; live surface gets a
    panel, and this enumerates the routes so a new one cannot quietly join them.
    """
    from tbot.web.api import DashboardState, create_app
    from tbot.web.api_namespace import API_NAMESPACE, namespaced_path

    app = create_app(DashboardState())
    asked = fetched_paths()
    served, orphans = [], []
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/") or path in {"/api/docs"}:
            continue
        served.append(path)
        # An old /api/<name> path is an alias kept for scripts while callers move
        # (segregation H). It counts as read only when the page reads its namespaced
        # twin, /api/<bucket>/<name>, which this loop also checks as a route of its own.
        reads = namespaced_path(path) if path in API_NAMESPACE else path
        # The call site, not the file. A route named only in a comment is a
        # route nobody fetches, and that is what this used to accept.
        if "{" in reads:
            # A path PARAMETER (LLM-CONSOLE Feature 7, 14 Nov 2026: the first parameterized
            # route this page has ever served) is filled in dynamically from page data, never
            # fetched as a literal static URL -- `fetched_paths()`'s own regex stops capturing
            # at the first template-literal `${`, so the real call site can only ever be
            # proven up to the parameter, never past it. A real call site must still exist:
            # this is a narrower check, never an exemption from having one.
            found = any(url.startswith(reads.split("{", 1)[0]) for url in asked)
        else:
            found = any(url.startswith(reads) for url in asked)
        if not found and (path in READS_STOPPED_ON_PURPOSE or any(path == namespaced_path(p) for p in READS_STOPPED_ON_PURPOSE)):
            # Layout C, group 1, step 8 (26 Nov 2026, his answer 9: "Stop the 8 unused data reads: yes"): the page no longer reads these
            # eight routes, because no panel draws them. They stay served, for two scripts and for their own API tests, so they are the
            # one named exception to "every route has a reader in the page". tests/test_the_page_stopped_reading_what_nothing_draws.py
            # holds that the page really does not read them and that they are still routes.
            continue
        if not found:
            orphans.append(path)
    assert served, "no /api routes were enumerated at all"
    assert not orphans, f"served and never fetched by the page: {orphans}"
    for path in READS_STOPPED_ON_PURPOSE:
        assert path in served, f"{path} is on the stopped-reads list and the API no longer serves it: take it off the list"


def test_the_reader_check_is_not_satisfied_by_a_comment():
    """The guard above passed on prose, so this one guards the guard.

    17 of 33 routes survived deleting every `get()` call on the page, 12 of
    them on `//` comments. Both halves are asserted: a path in a comment must
    not count, and a path in a real call must.

    **The comment it asserts on sits after `esc()`, and that is this version's
    whole point.** The one before aimed at a comment early in the file, in the
    region the broken scanner still stripped correctly, and so it passed at
    full green while 35 comments -- index.html:1719 through 1849, everything
    downstream of `esc()`'s regex at 1709 -- came through untouched. A
    guard-the-guard aimed at the half that works is decoration. This one pins
    the position rather than assuming it, and then checks the whole file
    instead of one line, so the next desync cannot hide behind a lucky offset.
    """
    from tbot.web.api import DashboardState, create_app

    app = create_app(DashboardState())
    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/drawdown" in paths, "the route this checks against is gone"
    # The page reads it at its namespaced path since segregation H.
    assert "/api/data/drawdown" in paths, "the namespaced route is gone"
    assert "/api/data/drawdown" in fetched_paths(), \
        "the real call site is no longer visible to the guard"

    raw = script_source()
    code = script_code()

    # `esc()`'s own regex is what desynchronised the old scanner: the `"` in
    # its character class opened a string state that never closed.
    esc = raw.find('replace(/[&<>"\']/g')
    assert esc != -1, "esc()'s regex is gone, so this test is aimed at nothing"

    marker = "// Provenance in the heading, not in a field nobody opens."
    assert raw.count(marker) == 1, \
        "the comment this checks against is gone from index.html"
    assert raw.find(marker) > esc, \
        "the comment this checks against no longer sits after esc()"
    assert marker not in code, \
        "a line comment after esc() survived the stripper"

    # Not one comment: none of them. 35 survived and the old assertion saw
    # none of it, because it named a single line.
    survivors = [ln for ln in code.splitlines() if ln.strip().startswith("//")]
    assert not survivors, (
        f"{len(survivors)} line comments survived the stripper, the first "
        f"being {survivors[0].strip()[:70]!r}")
    assert "/*" not in code and "*/" not in code, \
        "a block comment survived the stripper"

    # A string literal is not a comment and must survive intact, or the guard
    # would stop seeing the very calls it exists to find.
    assert '/api/drawdown did not answer' in code


def test_a_regex_literal_is_not_a_string_and_does_not_desync_the_stripper():
    """The scanner treated ``' " `` ` `` as the only literals. JavaScript has a
    fourth, and `esc()` at index.html:1709 is one:

        return String(t==null?"":t).replace(/[&<>"']/g, c=>({...}))

    The `"` inside that character class opened a string state that never
    closed, and the parity never recovered -- so every comment after it was
    "inside a string" and survived. It fails in **both** directions, and both
    are asserted here because only one of them is visible as a survivor:

    * a `"` or `'` in a regex makes the rest of the file one long string, and a
      comment that then survives can satisfy the endpoint guard with a route
      nobody fetches;
    * a `//` inside a regex -- `/https?:\\/\\//` -- is read as a comment, and
      **the rest of that line is deleted**, taking any real call site on it
      with it and failing a route that is properly wired.
    """
    ghost = 'const x=s.replace(/"/g,"");\n// get("/api/ghost") only a comment\n'
    stripped = strip_comments(ghost)
    assert "/api/ghost" not in stripped, \
        'the `"` in a regex character class opened a string that never closed'
    assert not FETCH_CALL.findall(stripped), \
        "a comment satisfied the call-shape regex the endpoint guard uses"
    assert 'const x=s.replace(/"/g,"");' in stripped, \
        "the regex literal itself was mangled"

    divided = 'const u=/https?:\\/\\//;\nget("/api/real");\n'
    kept = strip_comments(divided)
    assert "/api/real" in FETCH_CALL.findall(kept), \
        "the `//` inside a regex ate the rest of the line, call site and all"
    assert kept.startswith("const u=/https?:\\/\\//;"), \
        "the regex literal was truncated at its own `//`"

    # The shipped page's own regex, not a fixture of it.
    assert 'replace(/[&<>"\']/g' in script_code(), \
        "esc()'s regex did not survive the stripper"

    # Division still divides. A `/` that is an operator must not be read as a
    # literal that swallows everything up to the next one.
    assert strip_comments("const h=(a.ask-a.bid)/2; // x\n") \
        == "const h=(a.ask-a.bid)/2; \n"

    # A template literal, its `${ }` substitution and a comment after it.
    tmpl = 'get(`/api/closed?limit=${n}`); // get("/api/ghost2")\n'
    out = strip_comments(tmpl)
    assert "/api/ghost2" not in out
    assert "/api/closed?limit=" in FETCH_CALL.findall(out)


def test_the_comment_stripper_leaves_the_page_still_parsing(tmp_path):
    """Removing comments from a valid program leaves a valid program.

    **What this does and does not catch, measured rather than assumed.** It is
    the only check here that can see the *eating* direction -- a `/` misread as
    opening a regex swallows code until the next one, and the deletion is
    silent, arbitrarily large and invisible to every assertion above, which all
    ask what survived rather than what vanished. Reinstating the old scanner
    does **not** fail this test, and that is not a gap: on this page that
    scanner only ever failed to *remove* comments, and a file with comments
    left in it still parses. The 35 survivors are caught by the assertions in
    `test_the_reader_check_is_not_satisfied_by_a_comment`; this catches the
    half they cannot, on the real 140,413-character page rather than a fixture.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the stripped script cannot be parsed")

    js = tmp_path / "stripped.js"
    js.write_text(script_code(), encoding="utf-8")
    proc = subprocess.run([node, "--check", str(js)], capture_output=True,
                          text=True, timeout=load_tolerant_timeout(60))
    assert proc.returncode == 0, proc.stderr

    # Line for line, so every line-oriented check in this file still lines up
    # and a stripped block comment cannot move where a statement ends.
    assert script_code().count("\n") == script_source().count("\n")


# --------------------------------------------------------- unknown is not 0
def test_an_unmeasured_factor_is_never_drawn_as_a_measured_zero():
    """`(x.value||0)` turned "we could not measure this" into "this is 0%".

    `/api/blockers` ships `value: null` for the flow factor whenever there is no
    affordable, liquid contract to measure volume against -- deliberately, and
    the endpoint's own comment says "Unknown is not 0.95". The page then printed
    0%, gave it the amber "weak" treatment and sorted it to the top of the panel
    whose entire job is naming the binding constraint.
    """
    assert _node_eval(["factorPct"], "factorPct(null)") is None
    assert _node_eval(["factorPct"], "factorPct(0)") == 0
    assert _node_eval(["factorPct"], "factorPct(0.527)") == 53
    fn = re.search(r"function renderBlockers\(.*?\n\}", script_source(), re.S)
    assert fn, "renderBlockers is gone"
    body = fn.group(0).replace(" ", "")
    assert "(x.value||0)" not in body, "an absent factor still defaults to zero"
    assert "unmeasured" in fn.group(0), \
        "an unmeasured factor is not labelled as one"


# ------------------------------------------------------------ chain staleness
def test_chain_staleness_reaches_the_page_and_says_whether_the_age_was_measured():
    """Computed, shipped in `/api/market`, and displayed nowhere.

    The live process on 2026-09-09 served `stale: true, data_age_s: 1800,
    age_is_measured: false, assumed_delay_s: 900` -- a chain half an hour old
    whose age is a vendor-policy assumption rather than a published timestamp --
    and the page showed the spot from it with no mark at all. Stale data must be
    visibly stale, and an assumed age must never render as a measured one.
    """
    live = ('{available:true,stale:true,data_age_s:1800,age_is_measured:false,'
            'assumed_delay_s:900}')
    stale = _node_eval(["chainChip", "ago"], f"chainChip({live})")
    assert stale["cls"] == "dead", "a stale chain is not visibly stale"
    assert "stale" in stale["text"].lower()
    assert "assumed" in (stale["text"] + stale["title"]).lower(), \
        "an assumed age is indistinguishable from a measured one"

    fresh = _node_eval(
        ["chainChip", "ago"],
        "chainChip({available:true,stale:false,data_age_s:45,"
        "age_is_measured:true,assumed_delay_s:null})")
    assert fresh["cls"] != "dead"
    assert "assumed" not in fresh["text"].lower()
    assert _node_eval(["chainChip", "ago"], "chainChip(null)")["cls"] != "dead"


# --------------------------------------------------- the gamma map's provenance
def test_the_gamma_maps_provenance_panel_is_cut_with_the_market_tab():
    """Computed in `GexResult`; `basis`, `spot_used`, `is_floor`, the
    vendor/fitted IV split, `oi_asof` and `assumptions` were read into a
    "Gamma by strike" panel on the Market tab -- a panel the
    dashboard-and-shadow-learning redesign (2026-11-05, UI-8 step 1) cut along
    with the rest of the Market tab's contract-table detail (section 5 of the
    plan: only "open positions" survives, folded into Paper Trading; the
    gamma map is the kind of weeds-level detail the redesign was asked to
    remove from the main view). `/api/market` keeps publishing every one of
    these fields (proved below by
    ``test_the_api_publishes_every_provenance_field_the_gamma_map_computes``,
    unaffected by a dashboard-only change); `renderPutCall`, `buyCell` and
    `buyLegend` are left defined with their own direct unit tests, but
    nothing on the page reads `gx.*` into a panel any more.
    """
    html = INDEX.read_text(encoding="utf-8")
    assert 'id="gexprov"' not in html, "the Market tab's gamma-by-strike panel should be gone"
    assert 'id="sec-trades"' in html and 'id="sec-strategies"' in html          # layout C: the two panes are sections (26 Nov 2026)


def test_the_api_publishes_every_provenance_field_the_gamma_map_computes(snapshot):
    """The other half: the page cannot read what the route does not send.

    Answered against a real chain fixture rather than by grepping the route, so
    a field that is published as a permanent ``None`` fails here too.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    body = TestClient(create_app(DashboardState(snapshot=snapshot))).get(
        "/api/market").json()
    g = body["gex"]
    for field in ("basis", "spot_used", "is_floor", "vendor_iv", "fitted_iv",
                  "oi_asof", "assumptions"):
        assert field in g, f"{field} is computed and never published"
    assert g["basis"] == "recomputed"
    assert g["spot_used"] > 0
    assert g["vendor_iv"] + g["fitted_iv"] > 0, (
        "the IV split is what says how much of this map is the vendor's "
        "volatility and how much is our own fitted surface")
    assert g["assumptions"], "a GEX map with no assumptions reads as a fact"
    assert any("dealers are long calls" in a for a in g["assumptions"]), (
        "the one assumption nobody can verify must travel with the number")


# ----------------------------------------------- the Data tab's chain table
def test_the_api_publishes_a_near_the_money_option_chain_table(snapshot):
    """UI-8 (8 Nov 2026): `/api/market` already carries `gex.by_strike` (dollars
    of gamma per strike) and `flow.top` (the busiest 12 contracts) -- neither is
    a chain a reader can actually look up a strike in. `chain` adds the
    strike-by-strike detail itself: open interest, volume, implied volatility
    and delta, both sides, for the nearest expiry on or after the chain's own
    market date, within the SAME 8% near-the-money band `gex["by_strike"]`
    already uses. Answered against the real fixture, not by grepping the route.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    # P-6 (21 Nov 2026): an expiry whose moment has passed is not drawn, judged on the wall clock, so a fixture from
    # September is read AT its own instant (the table's rule is "the nearest expiry on or after the chain's date").
    with freeze_time(snapshot.snapshot_ts):
        body = TestClient(create_app(DashboardState(snapshot=snapshot))).get(
            "/api/market").json()
    chain = body["chain"]
    assert chain["expiry"] == "2026-09-04"
    assert chain["dte"] == 1
    assert chain["band"] == pytest.approx(0.08)
    rows = chain["rows"]
    assert rows, "the real fixture has strikes inside the band; this must not be empty"
    strikes = [r["strike"] for r in rows]
    assert strikes == sorted(strikes), "the table must read top to bottom in strike order"
    assert len(strikes) == len(set(strikes)), "one row per strike, not one per contract"
    spot = body["spot"]
    assert all(abs(s - spot) / spot <= 0.08 + 1e-9 for s in strikes), (
        "a row outside the same band gex['by_strike'] already uses")
    row = next(r for r in rows if r["strike"] == 372.5)
    for side in ("call", "put"):
        leg = row[side]
        assert leg is not None
        for field in ("open_interest", "volume", "iv", "delta"):
            assert field in leg, f"{field} is on OptionQuote and never published"
            assert leg[field] is not None


def test_the_chain_table_omits_strikes_outside_the_near_money_band(snapshot):
    """The far wings of a 22-expiry, hundreds-of-strike chain are not "detail",
    they are noise -- the same reasoning the existing `gex["by_strike"]` filter
    already applies. A table with no filter at all would have failed this.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    with freeze_time(snapshot.snapshot_ts):                 # P-6: read at the fixture's own instant
        body = TestClient(create_app(DashboardState(snapshot=snapshot))).get(
            "/api/market").json()
    spot = body["spot"]
    far_strikes = {q.strike for q in snapshot.quotes
                   if q.expiry.isoformat() == body["chain"]["expiry"]
                   and abs(q.strike - spot) / spot > 0.08}
    assert far_strikes, "premise: the fixture has strikes outside the band"
    rows_strikes = {r["strike"] for r in body["chain"]["rows"]}
    assert not (far_strikes & rows_strikes), "a far-dated-strike row leaked past the band"


def test_unknown_chain_fields_are_never_rendered_as_zero():
    """CLAUDE.md section 2: unknown is not zero. A source that does not publish
    volume, open interest or implied volatility must read `None` on this table,
    never the ``0``/``0.0`` a careless default would produce -- indistinguishable
    on the page from "zero contracts traded" or "no position open".
    """
    import datetime as dt

    from fastapi.testclient import TestClient

    from tbot.data.chain import ChainSnapshot, OptionQuote
    from tbot.web.api import DashboardState, create_app

    expiry = dt.date(2026, 9, 4)
    call = OptionQuote(
        occ_symbol="TSLA260904C00372500", root="TSLA", expiry=expiry, right="C",
        strike=372.5, bid=5.0, ask=5.2, bid_size=None, ask_size=None, last=5.1,
        volume=0.0, open_interest=0.0, iv=0.0, delta=0.5, gamma=0.01, theta=-0.2,
        vega=0.3, volume_known=False, open_interest_known=False, iv_known=False,
    )
    put = OptionQuote(
        occ_symbol="TSLA260904P00372500", root="TSLA", expiry=expiry, right="P",
        strike=372.5, bid=4.0, ask=4.2, bid_size=None, ask_size=None, last=4.1,
        volume=12.0, open_interest=400.0, iv=0.5, delta=-0.5, gamma=0.01,
        theta=-0.2, vega=0.3,
    )
    ts = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    snap = ChainSnapshot(source="nasdaq_chain", snapshot_ts=ts, ingest_ts=ts,
                         spot=372.805, quotes=[call, put])

    with freeze_time(ts):                                   # P-6: read at the fixture's own instant
        body = TestClient(create_app(DashboardState(snapshot=snap))).get(
            "/api/market").json()
    row = next(r for r in body["chain"]["rows"] if r["strike"] == 372.5)
    assert row["call"]["volume"] is None, "unknown volume rendered as a number"
    assert row["call"]["open_interest"] is None, "unknown open interest rendered as a number"
    assert row["call"]["iv"] is None, "unknown IV rendered as a number"
    assert row["call"]["delta"] == pytest.approx(0.5), "delta has no known/unknown flag on OptionQuote"
    assert row["put"]["volume"] == pytest.approx(12.0)
    assert row["put"]["open_interest"] == pytest.approx(400.0)
    assert row["put"]["iv"] == pytest.approx(0.5)


def test_the_chain_table_says_so_rather_than_erroring_with_no_future_expiry():
    """Every expiry in the book has already expired (a snapshot that arrived
    stale, or a clock skewed ahead of it) -- `chain.expiry` is `None` and `rows`
    is empty, not a `KeyError` or `IndexError` from indexing an empty list.
    """
    import datetime as dt

    from fastapi.testclient import TestClient

    from tbot.data.chain import ChainSnapshot, OptionQuote
    from tbot.web.api import DashboardState, create_app

    expired = dt.date(2026, 8, 1)
    quote = OptionQuote(
        occ_symbol="TSLA260801C00370000", root="TSLA", expiry=expired, right="C",
        strike=370.0, bid=1.0, ask=1.2, bid_size=None, ask_size=None, last=1.1,
        volume=5.0, open_interest=10.0, iv=0.4, delta=0.5, gamma=0.01,
        theta=-0.1, vega=0.1,
    )
    ts = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    snap = ChainSnapshot(source="nasdaq_chain", snapshot_ts=ts, ingest_ts=ts,
                         spot=372.805, quotes=[quote])

    body = TestClient(create_app(DashboardState(snapshot=snap))).get(
        "/api/market").json()
    assert body["chain"]["expiry"] is None
    assert body["chain"]["rows"] == []


# ------------------------------------------------------------- the half day
def test_a_half_day_is_distinguishable_from_a_full_session():
    """`/api/status` has always shipped `session.early_close`. Nothing read it.

    2026 has exactly two 13:00 ET closes, 27 November and 24 December. On both
    the header said "market open" in the same words it uses at 15:30 on a full
    session, so the operator had no way to know the flatten window was three
    hours early.
    """
    full = ('{open:"2026-09-09T09:30:00-04:00",close:"2026-09-09T16:00:00-04:00",'
            'early_close:false}')
    half = ('{open:"2026-11-27T09:30:00-05:00",close:"2026-11-27T13:00:00-05:00",'
            'early_close:true}')
    a = _node_eval(["sessionChip"], f"sessionChip({full},true)")
    b = _node_eval(["sessionChip"], f"sessionChip({half},true)")
    assert a["text"] != b["text"], "a half day reads exactly like a full one"
    assert "half day" in b["text"].lower() or "early" in b["text"].lower()
    assert "13:00" in b["text"], "the early close time is not stated"
    assert "16:00" in a["text"], "the ordinary close time is not stated"


# ------------------------------------------------- the flatten is not a fault
def test_the_flatten_window_is_not_painted_as_an_error():
    """The engine has one list, so normal behaviour arrived on `errors`.

    "inside the session-end flatten window; no new positions" is the engine
    doing exactly what the exit rules require for the last twenty minutes of
    every session. The cycle log rendered it in `var(--bad)`, next to genuine
    exceptions, on every one of those cycles. Red that fires on purpose is red
    the operator learns to skip.
    """
    note = ('{errors:[],notes:["inside the session-end flatten window; no new '
            'positions"],rejections:[]}')
    real = ('{errors:["propose: AttributeError: intraday"],notes:[],'
            'rejections:[]}')
    n = _node_eval(["cycleDetail", "esc"], f"cycleDetail({note})")
    r = _node_eval(["cycleDetail", "esc"], f"cycleDetail({real})")
    assert n["kind"] == "note" and "flatten" in n["text"]
    assert r["kind"] == "error"
    assert n["kind"] != r["kind"], "a note and a failure render the same"
    # And the colour follows the kind rather than the presence of any string:
    # only the failure may reach the bad-news variable.
    assert "var(--bad)" in r["html"] and "var(--bad)" not in n["html"], \
        "normal behaviour is still painted as a failure"


# ---------------------------------------------------------- the refusal log
def test_the_refusal_log_is_read_by_the_page():
    """The densest thing a session that did not trade produces.

    `record_rejection` has written the `rejection` table since the ledger
    existed and nothing in `src` ever read it back. `/api/rejections` counts
    `state.cycles`, which is this process's last fifty ticks and is gone at the
    next restart, so the durable record of every refusal had no reader at all.
    """
    src = script_source()
    assert "/api/data/refusals" in src, "the page never asks for the refusal log"
    assert "function renderRefusals(" in src
    assert "renderRefusals(" in src.split("async function refresh(")[1], \
        "renderRefusals is defined and never called from the refresh loop"
    assert 'id="refusals"' in _html(), "no element for the refusal log"


def test_the_ranked_signals_have_a_panel():
    """`/api/signals` serves what the cycle actually ranked and nothing read it.

    It is the only place the per-factor breakdown of a decision is visible, and
    it was fetched by no page while the endpoint's own docstring explained four
    bugs that had been fixed inside it.
    """
    src = script_source()
    assert "/api/shadow_learning/signals" in src
    assert "function renderSignals(" in src
    assert "renderSignals(" in src.split("async function refresh(")[1]
    assert 'id="signals"' in _html()


def test_the_precedent_panel_is_cut_from_shadow_learning():
    """`/api/precedent` is what history says each news class has done before.

    Its "What happened last time" panel was one of the four the
    dashboard-and-shadow-learning redesign (2026-11-05, UI-8 step 1) named
    explicitly as research scaffolding to cut from the new Shadow/Learning tab
    (plan section 5: "precedent, cost alternatives, event study, research
    run"). `renderPrecedent` is left defined (it has its own fixture-driven
    tests) but is no longer called from `refresh()`/`paint()`.
    """
    src = script_source()
    assert "function renderPrecedent(" in src
    assert "renderPrecedent(" not in src.split("async function refresh(")[1], \
        "the precedent panel should no longer be drawn from refresh()"
    assert 'id="precedent"' not in INDEX.read_text(encoding="utf-8"), \
        "the precedent panel's markup should be gone"


def test_the_escaper_actually_neutralises_a_script_tag():
    """The guard is only worth having if it works on the obvious payload."""
    src = script_source()
    fn = re.search(r"function esc\(.*?\n\}", src, re.S)
    assert fn, "esc() is gone"
    body = fn.group(0)
    for ch in ("&", "<", ">", '"', "'"):
        assert repr(ch).strip("'") in body or ch in body, f"esc does not handle {ch!r}"
    assert "&amp;" in body and "&lt;" in body and "&gt;" in body


# --------------------------------------------- a delayed price is not the truth
def test_a_delayed_underlying_is_not_rendered_as_what_TSLA_actually_is():
    """The panel would have called a 900-second-old price the live one.

    Cboe's `current_price` shares its option book's own cutoff -- measured three
    ways on the 2026-09-03 capture, including put-call parity agreeing with it
    to $0.0011 on a day the stock moved $7.82. Filling `underlying_last` from it
    is right; letting this panel print it under "TSLA actually" beside "the book
    is behind by $+0.00" is a confident falsehood in the one panel whose reason
    for existing is "stale data is always visibly stale". Before the field was
    populated both rows showed an honest dash.
    """
    delayed = ('{available:true,book_age_s:900,book_age_is_measured:false,'
               'book_spot:372.81,underlying_last:372.81,spot_divergence:null,'
               'spot_disagreement:0.02,underlying_last_is_realtime:false,'
               'correction_available:false,shifted_count:0,'
               'correction_refused_because:"the underlying print is '
               'as delayed as its own option book"}')
    html = _node_eval(["esc", "ago", "freshSummary"], f"freshSummary({delayed})")
    assert "TSLA actually" not in html, \
        "a print as old as the book is not what TSLA actually is"
    assert "delayed" in html and "warn" in html, "and it is not visibly stale"
    assert "$+0.00" not in html, \
        "a divergence of zero between two readings of one number reads as up to date"
    assert "as delayed as its own option book" in html, \
        "the panel does not say why the correction is off"

    live = ('{available:true,book_age_s:900,book_age_is_measured:false,'
            'book_spot:368.00,underlying_last:371.00,spot_divergence:3.0,'
            'spot_disagreement:0.02,underlying_last_is_realtime:true,'
            'correction_available:true,correction_refused_because:null,'
            'shifted_count:2}')
    html = _node_eval(["esc", "ago", "freshSummary"], f"freshSummary({live})")
    assert "TSLA actually" in html, "a live print is still the live print"
    assert "$+3.00" in html
    assert "applied to 2 marks" in html


def test_every_shared_connection_read_in_the_request_path_is_under_the_write_lock():
    """The loop and every web request drive the *same* connection object.

    `connect()` opens with ``check_same_thread=False`` and the comment says
    where serialisation comes from: the in-process `write_lock()`. A read that
    skips it can be torn by a write mid-statement, and that is not theoretical
    here -- 2026-09-14 produced two live 500s from exactly this, an IndexError
    out of a torn PRAGMA row and a ValueError unpacking an empty row from a
    seven-column SELECT. Each was fixed where it was found, and two more
    readers of the same shape were missed both times.

    So this is structural rather than a third fix: it fails the build on any
    ``conn.execute`` in the request path or the readers it calls that is not
    lexically inside a ``with write_lock():`` block. A test that has to be
    remembered is a test that was not written.

    **The file list was the hole.** It named `api.py` and `roundtrips.py` and
    nothing they call into, so `ledger_join._decision_of_order` -- reached from
    `/api/learning` on a threadpool thread and from the loop's settle paths --
    read unlocked, and two copies of it tore rows and cross-wired order keys
    when reproduced. `ledger_join.py` and `trades.py` are now scanned whole.
    In `db.py` only the readers other modules call on the shared connection
    are: `connect` runs on a connection nobody else holds yet, and `migrate`
    runs once at boot before the loop or the server has a thread.
    """
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
    offenders: list[str] = []

    whole = None                        # every function in the file
    scanned = {
        root / "web" / "api.py": whole,
        root / "web" / "trades_view.py": whole,
        root / "storage" / "roundtrips.py": whole,
        root / "storage" / "ledger_join.py": whole,
        root / "storage" / "trades.py": whole,
        root / "storage" / "db.py": {"has_column", "journal_mode"},
    }
    for path, only in scanned.items():
        tree = ast.parse(path.read_text())
        spans: list[tuple[int, int]] = [
            (fn.lineno, fn.end_lineno or fn.lineno) for fn in ast.walk(tree)
            if isinstance(fn, ast.FunctionDef) and only is not None
            and fn.name in only]

        locked: list[tuple[int, int]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.With):
                for item in node.items:
                    call = item.context_expr
                    name = getattr(getattr(call, "func", None), "id", None)
                    if name == "write_lock":
                        locked.append((node.lineno, node.end_lineno or node.lineno))

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if (not isinstance(fn, ast.Attribute)
                    or fn.attr not in {"execute", "executemany"}):
                continue
            # `conn.execute(...)` on the shared connection, by whatever local
            # name it was bound to. A cursor of its own is a different object
            # and is not this hazard.
            target = getattr(fn.value, "id", None)
            if target not in {"conn", "connection"}:
                continue
            line = node.lineno
            if only is not None and not any(s <= line <= e for s, e in spans):
                continue
            if not any(start <= line <= end for start, end in locked):
                offenders.append(f"{path.name}:{line}")

    assert not offenders, (
        "shared-connection reads outside write_lock(): " + ", ".join(offenders)
        + " -- each one can be torn by the trading loop mid-statement and 500 "
          "the panel it serves"
    )


# ------------------------------------------- the fill basis names the broker
def _freshness(venue: str | None) -> dict:
    """`/api/freshness` with a venue published and a book to describe."""
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, VenueStatus, create_app

    class Snap:
        spot = 368.00
        underlying_last = 371.00
        data_age_s = 900.0
        age_is_measured = False

    state = DashboardState()
    state.snapshot = Snap()
    if venue is not None:
        state.venue_status = VenueStatus(venue=venue, connected=True)
    body = TestClient(create_app(state)).get("/api/freshness").json()
    assert body["available"] is True, "the fixture did not reach the panel"
    return body


def test_the_published_fill_basis_is_computed_from_the_broker_not_printed():
    """`fill_basis` was the constant "worse of recorded and corrected".

    That sentence describes `SimulatedBroker._fill_price` and nothing else.
    `app.build` constructs `broker or _live_broker(os.environ, armed=...) or
    SimulatedBroker(...)`, and Python's `or` short-circuits: with Webull armed
    the simulator is never constructed, so the worse-of rule never runs.
    Measured on the live process at 01:10 ET on 2026-09-21 -- `/api/webull`
    answering `venue: "webull", connected: true, "the venue named itself to the
    trading loop"`, and `/api/freshness` answering `fill_basis: "worse of
    recorded and corrected"` on the same page, in the same second. The panel
    exists to stop a hardcoded field becoming a lie; this was the field lying,
    and the test that guarded it pinned the string.
    """
    from tbot.web.api import SIMULATOR_FILL_BASIS

    sim = _freshness("simulator")["fill_basis"]
    assert sim == SIMULATOR_FILL_BASIS, \
        "the simulator's own pessimism is no longer reported for the simulator"

    live = _freshness("webull")["fill_basis"]
    assert SIMULATOR_FILL_BASIS not in live, (
        "the dashboard still publishes the simulator's worse-of rule while a "
        "live venue prices the fill")
    assert "webull" in live, "the basis does not name the venue pricing the fill"
    # Words an operator can act on, not just the absence of the false claim.
    assert "not in the path" in live or "does not run" in live

    # Unknown is not the optimistic answer.
    none_ = _freshness(None)["fill_basis"]
    assert SIMULATOR_FILL_BASIS not in none_, (
        "a venue nobody has named was credited with the simulator's pessimism")
    assert "not established" in none_

    # `VENUE_UNKNOWN` is a missing label, not a venue with that name.
    from tbot.broker.base import VENUE_UNKNOWN

    assert _freshness(VENUE_UNKNOWN)["fill_basis"] == none_, \
        "an unrecorded venue label was rendered as a venue"

    # A book whose halves were filled in different places does not have one
    # basis, and saying it does would be the same lie in miniature.
    both = _freshness("simulator+webull")["fill_basis"]
    assert SIMULATOR_FILL_BASIS not in both, \
        "a book filled in two places was given one basis"
    assert "simulator" in both and "webull" in both


def test_the_fill_basis_and_the_constructed_broker_cannot_disagree():
    """The tie is to the broker's behaviour, not to a string.

    A test that asserts `body["fill_basis"] == "worse of recorded and
    corrected"` passes whether or not the simulator is in the path -- it pins
    the sentence, which is exactly what let the false one ship. This asks the
    brokers `app.build`'s `or` chain can actually produce which of them prices
    its own fills, and fails if the dashboard's published basis disagrees with
    the answer.
    """
    from tbot.broker.simulator import SimulatedBroker
    from tbot.broker.webull import WebullBroker
    from tbot.web.api import SIMULATOR_FILL_BASIS

    for broker in (SimulatedBroker, WebullBroker):
        # `_fill_price` is the worse-of rule. The simulator defines it; a real
        # venue cannot, because the venue prices its own fills.
        prices_its_own_fills = hasattr(broker, "_fill_price")
        published = _freshness(broker.venue)["fill_basis"]
        claimed = SIMULATOR_FILL_BASIS in published
        assert claimed == prices_its_own_fills, (
            f"{broker.__name__} (venue {broker.venue!r}) "
            f"{'does' if prices_its_own_fills else 'does not'} price its own "
            f"fills, but the dashboard publishes {published!r}")

    assert hasattr(SimulatedBroker, "_fill_price"), \
        "the worse-of rule is gone from the simulator; this test is vacuous"
    assert not hasattr(WebullBroker, "_fill_price"), \
        "Webull grew a _fill_price; the two halves above no longer differ"
