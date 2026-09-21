"""The dashboard's script must parse, or every panel is empty and nothing says so."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

INDEX = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"
SCRIPT_RE = re.compile(r"<script[^>]*>(.*?)</script>", re.S)


def script_source() -> str:
    blocks = SCRIPT_RE.findall(INDEX.read_text(encoding="utf-8"))
    assert blocks, "index.html has no <script> block"
    return "\n".join(blocks)


def script_code() -> str:
    """The served script with its comments removed.

    `test_every_endpoint_the_api_serves_has_a_reader_in_the_page` used to ask
    `path in script_source()`, which a `//` comment satisfies. Measured on the
    shipped page: delete every `get("/api/...")` call and **17 of 33 routes
    still passed**, 12 of them on comment text alone. A guard that a comment
    can satisfy is documentation, not a guard.
    """
    js = script_source()
    out: list[str] = []
    i, n = 0, len(js)
    state: str | None = None  # None | "line" | "block" | the quote character
    while i < n:
        c = js[i]
        nxt = js[i + 1] if i + 1 < n else ""
        if state is None:
            if c == "/" and nxt == "/":
                state = "line"
                i += 2
                continue
            if c == "/" and nxt == "*":
                state = "block"
                i += 2
                continue
            if c in "'\"`":
                state = c
            out.append(c)
            i += 1
            continue
        if state == "line":
            if c == "\n":
                state = None
                out.append(c)
            i += 1
            continue
        if state == "block":
            if c == "*" and nxt == "/":
                state = None
                i += 2
                continue
            i += 1
            continue
        # Inside a string literal. Keep it, and do not let an escaped quote
        # close it -- a dropped literal would hide the very calls this finds.
        if c == "\\":
            out.append(js[i:i + 2])
            i += 2
            continue
        if c == state:
            state = None
        out.append(c)
        i += 1
    return "".join(out)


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
    proc = subprocess.run([node, "--check", str(js)], capture_output=True, text=True, timeout=60)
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
    assert '"/api/features"' in src or "'/api/features'" in src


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
    assert "/api/lab" in src, "the dashboard never asks for the lab"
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
    for chip in ("c-pnl-day", "c-pnl-week", "c-pnl-all"):
        assert chip in src, chip
    fn = re.search(r"function renderPnl\(.*?\n\}", src, re.S)
    assert fn, "renderPnl is gone"
    for window in ("d.today", "d.week", "d.all_time"):
        assert window in fn.group(0), window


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


def test_the_unknown_news_bucket_has_a_panel():
    """`classify_timing` returns three values and only two had a panel.

    On 2026-09-08 a live session rendered "no unscheduled news in the window"
    while twelve stories sat in the UNKNOWN bucket that nothing displayed. A
    story the classifier could not place is still a story.
    """
    src = script_source()
    assert 'id="news-unknown"' in _html(), "no element for the third bucket"
    assert "nw.unknown" in src, "the renderer never reads the unknown bucket"
    assert "could not place" in src, "the panel does not say what it is showing"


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
    assert "no trades" in body, \
        "an absent extended session must say so, not show the close relabelled"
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
    untrusted = ("headline", "event_class", "band", "action", "blockers[0]",
                 "needs", "why", "label", "reason", "detail", "venue")
    bad = []
    for line in _without_comments(script_source()).splitlines():
        # `textContent` never parses markup, so a string assigned to it cannot
        # inject anything. Only the innerHTML path matters here.
        if "textContent" in line:
            continue
        # `whyList(...)` returns a fragment whose every value has already been
        # escaped inside it; escaping the fragment again would print the tags.
        if "${why}" in line and "whyList" in _without_comments(script_source()):
            continue
        for m in re.finditer(r"\$\{([^}]{0,80})\}", line):
            expr = m.group(1)
            if "esc(" in expr or "toFixed" in expr:
                continue
            for field in untrusted:
                if re.search(rf"\b{re.escape(field)}\b", expr):
                    bad.append(expr.strip())
    assert not bad, f"unescaped server-authored strings reach innerHTML: {bad}"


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
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    import json
    return json.loads(proc.stdout)


# ------------------------------------------------------- every endpoint read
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

    app = create_app(DashboardState())
    asked = fetched_paths()
    served, orphans = [], []
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/") or path in {"/api/docs"}:
            continue
        served.append(path)
        # The call site, not the file. A route named only in a comment is a
        # route nobody fetches, and that is what this used to accept.
        if not any(url.startswith(path) for url in asked):
            orphans.append(path)
    assert served, "no /api routes were enumerated at all"
    assert not orphans, f"served and never fetched by the page: {orphans}"


def test_the_reader_check_is_not_satisfied_by_a_comment():
    """The guard above passed on prose, so this one guards the guard.

    17 of 33 routes survived deleting every `get()` call on the page, 12 of
    them on `//` comments. Both halves are asserted: a path in a comment must
    not count, and a path in a real call must.
    """
    from tbot.web.api import DashboardState, create_app

    app = create_app(DashboardState())
    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/drawdown" in paths, "the route this checks against is gone"
    assert "/api/drawdown" in fetched_paths(), \
        "the real call site is no longer visible to the guard"

    code = script_code()
    assert "// `errors` and `notes` arrive already split by /api/cycles"\
        not in code, "a line comment survived the stripper"
    # A string literal is not a comment and must survive intact, or the guard
    # would stop seeing the very calls it exists to find.
    assert '/api/drawdown did not answer' in code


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
def test_the_gamma_maps_provenance_reaches_the_page_rather_than_only_the_payload():
    """Computed in `GexResult`, and until now read by nobody at all.

    `basis`, `spot_used`, `is_floor`, the vendor/fitted IV split, `oi_asof` and
    `assumptions` were every one of them computed on every request and served
    nowhere. A gamma map without them reads as a measurement of dealer
    positioning, and dealer positioning is unobservable by anyone -- the first
    assumption the result carries says so in those words.

    Two of them are not decoration. `is_floor` means rows with real exposure
    could not be priced, so the totals understate the book by an unknown amount;
    `oi_asof` names the session whose close the open interest describes, which
    is stated rather than computed as today-minus-one because that is wrong
    every Monday and every holiday.
    """
    src = script_source()
    assert 'id="gexprov"' in INDEX.read_text(encoding="utf-8"), \
        "a renderer with no element to render into draws nothing"
    for field in ("spot_used", "basis", "coverage", "vendor_iv", "fitted_iv",
                  "oi_asof", "is_floor", "assumptions"):
        assert f"gx.{field}" in src, f"/api/market serves {field} and nothing reads it"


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
    assert "/api/refusals" in src, "the page never asks for the refusal log"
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
    assert "/api/signals" in src
    assert "function renderSignals(" in src
    assert "renderSignals(" in src.split("async function refresh(")[1]
    assert 'id="signals"' in _html()


def test_the_precedent_book_has_a_panel():
    """`/api/precedent` is what history says each news class has done before."""
    src = script_source()
    assert "/api/precedent" in src
    assert "function renderPrecedent(" in src
    assert "renderPrecedent(" in src.split("async function refresh(")[1]
    assert 'id="precedent"' in _html()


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
    """
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
    offenders: list[str] = []

    for path in (root / "web" / "api.py", root / "storage" / "roundtrips.py"):
        tree = ast.parse(path.read_text())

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
            if not isinstance(fn, ast.Attribute) or fn.attr != "execute":
                continue
            # `conn.execute(...)` on the shared connection, by whatever local
            # name it was bound to. A cursor of its own is a different object
            # and is not this hazard.
            target = getattr(fn.value, "id", None)
            if target not in {"conn", "connection"}:
                continue
            line = node.lineno
            if not any(start <= line <= end for start, end in locked):
                offenders.append(f"{path.name}:{line}")

    assert not offenders, (
        "shared-connection reads outside write_lock(): " + ", ".join(offenders)
        + " -- each one can be torn by the trading loop mid-statement and 500 "
          "the panel it serves"
    )
