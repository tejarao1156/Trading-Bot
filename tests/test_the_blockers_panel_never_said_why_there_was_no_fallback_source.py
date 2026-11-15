"""`/api/blockers` served every source's own attempt, and none of it was shown.

`chain_attempts` is a `ChainAttempt.describe()` string per source, this cycle
only, and it is the one place a skipped source names *why* it was skipped --
"nasdaq_chain: not asked (robots.txt disallows this path)". The `data` factor's
own `why` (drawn in #blockers and the n2t header) already said which source
was CHOSEN and how stale it was; it never said why the others were not tried,
so "no fallback exists" and "the chosen book is stale" looked like the same
fact (docs/audit/UI-LINE-BY-LINE.md, finding 4).

`chain_source_wins`/`chain_refusals` (VAL-4) already have a reader
(`chainCounterLine`); this file also pins that so a future edit to this panel
cannot silently drop it again.
"""
from test_dashboard_render import _node_eval, fetched_paths, script_source

NAMES = ["chainAttemptsLine", "esc"]


def test_a_skipped_sources_own_reason_reaches_the_page():
    payload = (
        '{chain_attempts:["cboe_delayed: 4704 contracts, 61% two-sided, 245 '
        'tradeable, quality 69%","nasdaq_chain: not asked (robots.txt '
        'disallows this path)","yahoo_chain: not asked (robots.txt disallows '
        'this path)"]}'
    )
    html = _node_eval(NAMES, f"chainAttemptsLine({payload})")
    assert "not asked (robots.txt disallows this path)" in html, (
        "the served reason a source was skipped never reaches the page")
    assert "nasdaq_chain" in html and "yahoo_chain" in html


def test_no_attempts_renders_nothing_rather_than_an_empty_box():
    assert _node_eval(NAMES, "chainAttemptsLine({chain_attempts:[]})") == ""
    assert _node_eval(NAMES, "chainAttemptsLine({})") == ""
    assert _node_eval(NAMES, "chainAttemptsLine(null)") == ""


def test_a_sources_own_error_text_is_escaped_before_reaching_innerhtml():
    html = _node_eval(
        NAMES, 'chainAttemptsLine({chain_attempts:["x: <img onerror=1>"]})')
    assert "<img" not in html and "&lt;img" in html


def test_renderblockers_actually_calls_the_attempts_reader():
    fn = None
    import re
    src = script_source()
    fn = re.search(r"function renderBlockers\(.*?\n\}", src, re.S)
    assert fn, "renderBlockers is gone"
    assert "chainAttemptsLine(" in fn.group(0), \
        "the pure reader exists but renderBlockers never calls it"
    # VAL-4's counters must not regress while this panel is touched.
    assert "chainCounterLine(" in fn.group(0)
    assert "/api/data/blockers" in fetched_paths()
