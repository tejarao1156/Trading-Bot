"""The dashboard must not contradict the gate it is reporting on.

Three panels describe the same book and they disagreed:

    header chip     `age_at_least_s`   "TSLA $364.37 (>=6.4h old)"
    chain chip      `data_age_s`       "chain 15m"
    freshness panel `book_age_s`       "384 min old (assumed)"

Two of those are the assumed 900-second constant that every source in this
project stamps whether the market is open or shut -- measured read-only at
2026-09-19T19:35Z, ``age_is_measured`` is 0 on all 6,080 rows of
``chain_summary`` and ``nasdaq_chain.data_age_s`` is exactly 900 on all 5,339
of its own -- and at 22:21 ET the true age was 6.4 hours. Understated 25x, on
the page whose rule is *"stale data is always visibly stale. A dashboard that
looks fine while the feed is dead is worse than one that is obviously broken."*

The same applies to Source health after the staleness clock became
session-aware: a row showing only the effective age would hide a silent feed
behind a frozen clock, and one showing only the wall clock could not explain
why a feed 13,681 seconds behind reads healthy.

``test_every_endpoint_the_api_serves_has_a_reader_in_the_page`` is the model
this follows: fail the build rather than ask anyone to remember.
"""
import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_dashboard_render import _node_eval, _without_comments, script_source


# ------------------------------------------------------- every field is read
def _served_keys(payload_fn, *keys) -> None:
    """Assert every named field is read by the script, comments excluded.

    **The comments are stripped, and that is the whole point of this helper.**
    The first spelling searched ``script_source()`` raw, which is the served
    ``<script>`` text including the comment block above ``healthRow`` -- and
    that block names ``effective_staleness_s`` and ``staleness_basis``
    verbatim, while line 935's comment names ``age_at_least_s``. Proved by
    mutation: with ``const eff=h.effective_staleness_s`` replaced by
    ``const eff=null`` and ``h.staleness_basis||""`` replaced by ``""`` -- both
    readers gone from the code -- this test passed. It guarded three of its four
    fields not at all, in the file whose subject is a panel that contradicts the
    gate it reports on.

    ``tests.test_dashboard_render._without_comments`` already existed for
    exactly this and was not used. A word-boundary match, too, so that
    ``staleness_s`` is not satisfied by ``effective_staleness_s``.
    """
    src = _without_comments(script_source())
    missing = [k for k in keys if not re.search(rf"\b{re.escape(k)}\b", src)]
    assert not missing, (
        f"{payload_fn} serves {missing} and no panel reads them; a field "
        f"nobody renders is a measurement nobody sees")


def _health_payload_keys() -> list[str]:
    """Every field ``/api/health`` serves, read off the endpoint itself.

    Enumerated from the route rather than listed here, because a hand-written
    list cannot see the field the *next* commit adds -- which is precisely what
    happened. ``unusable_limit`` was added to the payload in the same commit
    that wrote this file, this file named three other fields, and so the test
    whose entire job is catching an unrendered field passed straight over it.
    ``test_every_endpoint_the_api_serves_has_a_reader_in_the_page`` enumerates
    the app's own routes for the same reason; this is that idea one level down.
    """
    tree = ast.parse(Path("src/tbot/web/api.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        if not any(isinstance(d, ast.Call)
                   and getattr(d.func, "attr", "") == "get"
                   and d.args
                   and getattr(d.args[0], "value", None) == "/api/health"
                   for d in node.decorator_list):
            continue
        keys = [k.value
                for sub in ast.walk(node) if isinstance(sub, ast.Dict)
                for k in sub.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)]
        assert keys, "/api/health no longer builds its payload as a dict literal"
        return sorted(set(keys))
    raise AssertionError("no /api/health route found in src/tbot/web/api.py")


def test_every_session_aware_health_field_has_a_reader_in_the_page():
    """Computed every cycle, served every request, and rendered nowhere.

    ``effective_staleness_s`` is the number the *status* is decided on. Serving
    it while the page draws only the wall clock would leave an operator reading
    "healthy" beside 13,681 seconds with nothing anywhere joining them.

    Every field of the payload, not a list of three. ``unusable_limit``,
    ``consecutive_failures`` and ``sparse`` were all served with no reader; the
    first of those shipped in the very commit that added this test.
    """
    _served_keys("/api/health", *_health_payload_keys())


def test_the_floored_book_age_has_a_reader_in_the_page():
    _served_keys("/api/market and /api/freshness",
                 "age_at_least_s", "book_age_at_least_s")


def test_the_api_actually_serves_what_the_page_reads():
    """The other direction. A reader with no writer draws a permanent dash."""
    from pathlib import Path

    api = Path("src/tbot/web/api.py").read_text()
    for key in ("effective_staleness_s", "staleness_basis",
                "consecutive_unusable", "book_age_at_least_s"):
        assert f'"{key}"' in api, f"the page reads {key} and nothing serves it"


# --------------------------------------------------- the chain chip, run
def test_the_chain_chip_shows_the_floor_and_not_the_vendors_fifteen_minutes():
    """22:21 ET: the chip read "chain 15m" about a book frozen since 16:00."""
    payload = ('{available:true,stale:false,data_age_s:900,age_is_measured:false,'
               'assumed_delay_s:900,age_at_least_s:23100}')
    chip = _node_eval(["chainChip", "ago"], f"chainChip({payload})")
    assert "15m" not in chip["text"], (
        "the chip still prints the vendor's assumed quarter of an hour")
    assert "6h" in chip["text"], "6.4 hours is not rendered in hours"
    assert chip["text"].startswith("chain ≥"), (
        "a floor is drawn as though it were a measurement")
    assert chip["cls"] == "dead", "a six-hour-old book is not visibly stale"
    assert "shut" in chip["title"], "the chip does not say why it is that old"
    assert "15m" in chip["title"], (
        "the vendor's own claim vanished; both numbers must be visible")


def test_the_chain_chip_is_unchanged_on_an_ordinary_in_session_cycle():
    """The floor is inert in session -- measured: 0 of 1,902 rows change."""
    payload = ('{available:true,stale:false,data_age_s:900,age_is_measured:false,'
               'assumed_delay_s:900,age_at_least_s:900}')
    chip = _node_eval(["chainChip", "ago"], f"chainChip({payload})")
    assert chip["cls"] != "dead"
    assert "15m" in chip["text"]
    assert "shut" not in chip["title"]


def test_an_absent_floor_falls_back_to_the_claim_rather_than_to_nothing():
    """Unknown is not zero, and it is not "fresh" either."""
    payload = ('{available:true,stale:false,data_age_s:900,age_is_measured:false,'
               'assumed_delay_s:900}')
    chip = _node_eval(["chainChip", "ago"], f"chainChip({payload})")
    assert "15m" in chip["text"]


# ------------------------------------------------------ the freshness panel
def test_the_freshness_panel_leads_with_the_real_age_in_real_units():
    """It printed "384 min old (assumed)". Both halves were wrong."""
    payload = ('{available:true,book_age_s:900,book_age_at_least_s:23100,'
               'book_age_is_measured:false,book_spot:364.37,underlying_last:null,'
               'independent_quote:null,spot_disagreement:null,spot_divergence:null,'
               'underlying_last_is_realtime:null,correction_available:true,'
               'correction_refused_because:null,acting_on:"recorded",marks:[],'
               'shifted_count:0}')
    html = _node_eval(["esc", "ago", "freshSummary"], f"freshSummary({payload})")
    assert "384 min" not in html, "hours are still being printed as minutes"
    assert "at least 6h" in html, "the floor is not shown, or not in hours"
    assert "assumed)" not in html, (
        "a calendar-proved floor is still labelled as the vendor's assumption")
    assert "calendar" in html, "nothing says where the floor came from"
    assert "15m" in html, "the vendor's own claim is no longer visible"


def test_the_freshness_panel_is_unchanged_in_session():
    payload = ('{available:true,book_age_s:900,book_age_at_least_s:900,'
               'book_age_is_measured:false,book_spot:364.37,underlying_last:null,'
               'independent_quote:null,spot_disagreement:null,spot_divergence:null,'
               'underlying_last_is_realtime:null,correction_available:true,'
               'correction_refused_because:null,acting_on:"recorded",marks:[],'
               'shifted_count:0}')
    html = _node_eval(["esc", "ago", "freshSummary"], f"freshSummary({payload})")
    assert "(assumed)" in html
    assert "at least" not in html


# ------------------------------------------------------------ Source health
def _health_row(payload: str) -> str:
    """`healthRow` returns markup, so it is run rather than JSON-compared."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    src = script_source()
    parts = []
    for name in ("esc", "healthRow"):
        m = (re.search(rf"function {name}\(.*?\n\}}", src, re.S)
             or re.search(rf"^const {name}=.*$", src, re.M))
        assert m, f"{name} is not a top-level helper"
        parts.append(m.group(0))
    parts.append(re.search(r"^const ago=.*$", src, re.M).group(0))
    prog = "\n".join(parts) + f"\nconsole.log(JSON.stringify(healthRow({payload})));\n"
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_a_feed_held_healthy_by_a_shut_market_says_so_on_the_page():
    """Both clocks, or the row cannot be read in either direction.

    The live Sunday reading: cboe_delayed, healthy, 13,681s behind, of which
    zero seconds were market time.
    """
    row = _health_row(
        '{source:"cboe_delayed",status:"healthy",critical:true,sparse:false,'
        'staleness_s:13681,effective_staleness_s:0,expected_gap_s:900,'
        'consecutive_failures:0,consecutive_unusable:0,detail:"",'
        'staleness_basis:"market hours only: 0s of the 13,681s elapsed fell '
        'inside a session; the rest was a shut market"}')
    assert "4h" in row, "the real wall-clock age is no longer shown"
    assert "market time" in row, (
        "nothing says the status was decided on a different clock")
    assert "shut market" in row, "the basis never reaches the operator"


def test_an_ordinary_in_session_row_is_drawn_exactly_as_it_was():
    row = _health_row(
        '{source:"nasdaq_chain",status:"healthy",critical:false,sparse:false,'
        'staleness_s:900,effective_staleness_s:900,expected_gap_s:900,'
        'consecutive_failures:0,consecutive_unusable:0,detail:"",'
        'staleness_basis:"market hours only: the market has been open throughout"}')
    assert "market time" not in row
    assert "15m" in row


def test_a_feed_answering_200_with_nothing_in_it_is_visible_before_it_bites():
    """bing_news supplied 90.5% of the corpus while returning zero items."""
    row = _health_row(
        '{source:"bing_news",status:"healthy",critical:false,sparse:false,'
        'staleness_s:28753,effective_staleness_s:28753,expected_gap_s:30600,'
        'consecutive_failures:0,consecutive_unusable:2,unusable_limit:3,'
        'detail:"",staleness_basis:"wall clock"}')
    assert "2x empty" in row, (
        "a feed two polls from degrading shows nothing at all")
    assert "2x empty of 3" in row, (
        "the counter is drawn without the limit it is counting towards, so "
        "'2x empty' says nothing about how close to degrading this is -- and "
        "`unusable_limit` was served to the page and read by nothing")
    clean = _health_row(
        '{source:"bing_news",status:"healthy",critical:false,sparse:false,'
        'staleness_s:60,effective_staleness_s:60,expected_gap_s:30600,'
        'consecutive_failures:0,consecutive_unusable:0,unusable_limit:3,'
        'detail:"",staleness_basis:"wall clock"}')
    assert "empty" not in clean


def test_a_sparse_row_says_its_age_is_not_being_judged():
    """A 60-day age on `sec_edgar` is normal, and the row must say why.

    Tesla files 8-Ks a median of 21 days apart. Without the marker the operator
    reads a two-month-old content age beside `healthy` and has no way to tell
    a source that is quiet by nature from one that has silently stopped.
    """
    row = _health_row(
        '{source:"sec_edgar",status:"healthy",critical:false,sparse:true,'
        'staleness_s:5184000,effective_staleness_s:5184000,'
        'expected_gap_s:1840000,consecutive_failures:0,consecutive_unusable:0,'
        'unusable_limit:3,detail:"",'
        'staleness_basis:"sparse: judged on request success, not content age"}')
    assert "·sparse" in row, "nothing on the row says the age is not evidence"
    dense = _health_row(
        '{source:"cnbc",status:"healthy",critical:false,sparse:false,'
        'staleness_s:60,effective_staleness_s:60,expected_gap_s:6480,'
        'consecutive_failures:0,consecutive_unusable:0,unusable_limit:3,'
        'detail:"",staleness_basis:"wall clock"}')
    assert "sparse" not in dense


def test_a_source_failing_over_and_over_does_not_look_like_one_that_failed_once():
    """`consecutive_failures` was served every request and rendered nowhere.

    `detail` carries only the *last* error string, so one 404 and nine in a row
    drew the identical row. Three consecutive failures is the DEAD threshold, so
    this is the one counter an operator most needs to watch climb.
    """
    row = _health_row(
        '{source:"pr_newswire",status:"degraded",critical:false,sparse:false,'
        'staleness_s:900,effective_staleness_s:900,expected_gap_s:1800,'
        'consecutive_failures:2,consecutive_unusable:0,unusable_limit:3,'
        'detail:"HTTP 404",staleness_basis:"wall clock"}')
    assert "2x failed" in row, "the failure counter reaches the page nowhere"
    once = _health_row(
        '{source:"pr_newswire",status:"healthy",critical:false,sparse:false,'
        'staleness_s:900,effective_staleness_s:900,expected_gap_s:1800,'
        'consecutive_failures:0,consecutive_unusable:0,unusable_limit:3,'
        'detail:"",staleness_basis:"wall clock"}')
    assert "failed" not in once


def test_the_health_row_escapes_what_the_source_gave_it():
    """The dashboard is read-only, and a feed name is not trusted markup."""
    row = _health_row(
        '{source:"<img src=x onerror=1>",status:"dead",critical:false,'
        'sparse:false,staleness_s:10,effective_staleness_s:10,expected_gap_s:60,'
        'consecutive_failures:3,consecutive_unusable:0,detail:"<b>boom</b>",'
        'staleness_basis:"wall clock"}')
    assert "<img" not in row and "<b>boom</b>" not in row
