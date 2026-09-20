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
import json
import re
import shutil
import subprocess

import pytest

from tests.test_dashboard_render import _node_eval, script_source


# ------------------------------------------------------- every field is read
def _served_keys(payload_fn, *keys) -> None:
    src = script_source()
    missing = [k for k in keys if k not in src]
    assert not missing, (
        f"{payload_fn} serves {missing} and no panel reads them; a field "
        f"nobody renders is a measurement nobody sees")


def test_every_session_aware_health_field_has_a_reader_in_the_page():
    """Computed every cycle, served every request, and rendered nowhere.

    ``effective_staleness_s`` is the number the *status* is decided on. Serving
    it while the page draws only the wall clock would leave an operator reading
    "healthy" beside 13,681 seconds with nothing anywhere joining them.
    """
    _served_keys("/api/health", "effective_staleness_s", "staleness_basis",
                 "consecutive_unusable")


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
    clean = _health_row(
        '{source:"bing_news",status:"healthy",critical:false,sparse:false,'
        'staleness_s:60,effective_staleness_s:60,expected_gap_s:30600,'
        'consecutive_failures:0,consecutive_unusable:0,unusable_limit:3,'
        'detail:"",staleness_basis:"wall clock"}')
    assert "empty" not in clean


def test_the_health_row_escapes_what_the_source_gave_it():
    """The dashboard is read-only, and a feed name is not trusted markup."""
    row = _health_row(
        '{source:"<img src=x onerror=1>",status:"dead",critical:false,'
        'sparse:false,staleness_s:10,effective_staleness_s:10,expected_gap_s:60,'
        'consecutive_failures:3,consecutive_unusable:0,detail:"<b>boom</b>",'
        'staleness_basis:"wall clock"}')
    assert "<img" not in row and "<b>boom</b>" not in row
