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
