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


def test_no_identifier_is_declared_twice_in_the_refresh_scope():
    """The blank page came from `rs` naming two different things. `const` and
    `let` are block-scoped, so a second declaration is caught at parse time and
    kills the file rather than the line. This is the cheap check that runs even
    where node is absent: the resilience payload keeps `rs`, the run-state
    string is `runState`, and neither name is reused."""
    src = script_source()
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
    assert 'class="muted"' in src[table.end() : table.end() + 1200]
