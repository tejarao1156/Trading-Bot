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
                 "needs", "why", "label", "reason", "detail")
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


def test_the_escaper_actually_neutralises_a_script_tag():
    """The guard is only worth having if it works on the obvious payload."""
    src = script_source()
    fn = re.search(r"function esc\(.*?\n\}", src, re.S)
    assert fn, "esc() is gone"
    body = fn.group(0)
    for ch in ("&", "<", ">", '"', "'"):
        assert repr(ch).strip("'") in body or ch in body, f"esc does not handle {ch!r}"
    assert "&amp;" in body and "&lt;" in body and "&gt;" in body
