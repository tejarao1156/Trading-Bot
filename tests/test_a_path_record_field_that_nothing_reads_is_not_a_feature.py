"""`venue_recovered`, `venue_disagreed`, `net_correction` — zero consumers.

`grep -rn` over `src/` and `scripts/` returned only their WRITERS. The API
forwards `path_performance` wholesale and the only renderer drew `n`, `wins`,
`needs`, `net_after_costs`, `verdict` and `net_source` — nothing else. So
after the restart this block asks for, the dashboard would have shown
`opening_drive 8/30 graded` with nothing anywhere saying that **5 of those 8
were tiered from the fill ledger** rather than recorded in their own lesson:
the sample grows 71% and the provenance that justifies the growth is visible
to nobody.

And `restate_path_performance()`'s return value was DISCARDED at its only call
site, with no log line on the branch that CHANGED something. On the live
record that branch rewrites `mean_reversion` from **$710.17 to $228.67** and
`opening_drive` from **-$56.32 to -$59.64** while its sample goes 3 -> 8, once,
at startup, in silence.

CLAUDE.md names `reconcile()`'s discarded return value and "GEX provenance
computed and read by nobody" as two of the five instances of this exact defect
found in a single day. Every one of them had passing tests.

These tests fail the build rather than asking anyone to remember, on the model
of `test_every_endpoint_the_api_serves_has_a_reader_in_the_page`.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import logging
import pathlib
import re

import pytest

from tbot.learning.calibration import SET_ASIDE_BUCKETS, grade_paths
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection
from tbot.storage.db import connect, migrate
from tests._ledger_support import FEES, OCC, _fill

ROOT = pathlib.Path(__file__).resolve().parents[1]
INDEX = ROOT / "src/tbot/web/static/index.html"
CALIBRATION = ROOT / "src/tbot/learning/calibration.py"
LOOP = ROOT / "src/tbot/learning/loop.py"

BASE = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)

# Fields the page deliberately does NOT draw, each with the reason. A reader is
# not always a renderer -- but "nothing draws it" has to be a decision somebody
# wrote down, not an oversight nobody noticed.
NOT_DRAWN = {
    # Kept so the contradiction between two stores is not deleted, NOT so the
    # page can quote a figure the ledger discredited. Pinned by
    # `test_the_discredited_figure_is_never_drawn`.
    "net_discredited": "on the record so the disagreement survives; quoting "
                       "it would republish the withdrawn number",
    # The idempotence key and its stamp. Read by the RESTATER, on the next
    # start, to decide whether a replay has anything to do -- which is a
    # reader, just not a human one. What it CHANGED is drawn, via
    # `/api/learning`'s `restatement`.
    "net_correction": "read by restate_path_performance as its natural key; "
                      "its effect is drawn through `restatement`",
    # Component counts behind `ledgered`/`priced`/`n`, drawn as the reason
    # string beside the set-aside total rather than as four separate numbers.
    # Removed with the shadow panels on 5 Dec 2026 (group G1): the glance table that drew the path's
    # win rate went, and the learning table draws the verdict and the windows graded of the one
    # long_term path. The interval fields travel with the record and are read by earned_confidence.
    "win_rate": "the path table draws the verdict and the windows graded; the rate is read by "
                "earned_confidence, not by a person",
    "ledgered": "folded into the net's provenance string",
    "priced": "folded into the net's provenance string",
    # `n` is the INDEPENDENT window count -- concurrent lots held over one
    # window are one trial repeated, not several, and `n` is what gates the
    # floor and feeds the Wilson bound through `earned_confidence`. `lots` is
    # the raw graded count behind it, kept so the two questions ("how much is
    # known" vs "how many fills produced it") stay answerable separately
    # rather than one silently standing in for the other -- but it is a
    # magnitude check on `n`, not a new claim, and drawing a second count
    # beside `n/needs graded` would read as a second sample size rather than
    # as what it is.
    "lots": "the raw lot count `n` (independent windows) is measured from; "
           "see `_independent` in calibration.py",
    # LEARN-1 (20 Nov 2026): the record-only counters of the lessons the usable filter dropped
    # as degraded. WRITTEN now (calibrate and the boot restatement); the reader is the page's own
    # item (G1's LEARN-1 text, "29 lessons, 13 dropped as degraded, 16 used"), built after this
    # writer joins. Until it lands the page does not draw them, and that is this decision; when it
    # does, an entry here that is drawn anyway fails nothing and can be deleted.
    "lessons": "LEARN-1: every resolved lesson of the path; drawn by the page's own LEARN-1 "
               "reader once that lands",
    "impaired": "LEARN-1: lessons dropped as degraded; drawn by the page's own LEARN-1 reader "
                "once that lands",
    "impaired_net": "LEARN-1: what the dropped lessons made (ledger), None when unknown; drawn "
                    "by the page's own LEARN-1 reader once that lands",
    # LEARN-4 (20 Nov 2026): the exit-cause counters of the graded lots, record only. Written now;
    # no reader is built tonight (the page, the tuner, the daily review and the rule review are
    # other groups' files and later items), and "nobody draws it yet" is this decision.
    "manual": "LEARN-4: graded lots a manual Sell closed; a lower bound while exit_unknown > 0; "
              "no reader yet",
    "manual_net": "LEARN-4: what the manual-Sell lots made (ledger), None when unknown; no "
                  "reader yet",
    "exit_unknown": "LEARN-4: graded lots whose exit cause the ledger does not carry; no reader "
                    "yet",
}


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _lesson(did, *, venue=None, path="mean_reversion"):
    return Reflection(
        decision_id=did, resolved_at=BASE + dt.timedelta(hours=2),
        direction="up", event_class="STRUCTURAL", sources=("chart",),
        venue=venue, lesson="", carried_by=path,
        outcome=Outcome(realised_pnl=79.0, friction=4.0, fees=FEES * 2,
                        holding_s=3600.0, benchmark_move=0.01))


def _emitted_fields() -> set[str]:
    """Every key `grade_paths` can put on a path entry, measured by running it."""
    rows = [_lesson("entry|2026-09-18|a:buy:1|1|1.96#0", venue="webull"),
            _lesson("entry|2026-09-09|b:buy:1|1|2.83#0", venue=None)]
    keys: set[str] = set()
    for net in (None, {"entry|2026-09-18|a:buy:1|1|1.96#0": 12.5}):
        graded = grade_paths(rows, round_trip_net=net, venue_of=None,
                             ledger_tier_of={})
        for entry in graded.values():
            keys |= set(entry)
    # `verdict`/`win_rate`/`ci_low`/`ci_high` come from the above-floor branch,
    # which n=1 never reaches; add them from the source so the scan is complete
    # rather than quietly partial.
    body = CALIBRATION.read_text()
    body = body[body.index("def grade_paths("):body.index("\ndef calibrate(")]
    keys |= set(re.findall(r'entry\["([a-z_]+)"\]\s*=', body))
    keys |= set(re.findall(r"entry\.update\(([a-z_]+)=", body))
    return keys


# ------------------------------------------------------------ the page reads
def test_every_field_the_path_record_emits_has_a_reader_in_the_page():
    """A provenance field nobody draws describes nothing.

    `venue_recovered` and `venue_disagreed` were written into `lessons.json`,
    forwarded verbatim by `/api/learning` and read by no renderer, so the one
    number that says whether a path's sample was recovered from the ledger or
    recorded in its own lessons reached nobody.
    """
    page = INDEX.read_text()
    orphans = sorted(f for f in _emitted_fields()
                     if f not in NOT_DRAWN and f"v.{f}" not in page)
    assert not orphans, (
        f"written into the learning record, served by /api/learning and drawn "
        f"by nothing: {orphans}. Either draw it or add it to NOT_DRAWN with "
        f"the reason, so 'nobody reads this' is a decision and not an "
        f"oversight")


def test_every_set_aside_reason_reaches_the_page_by_name():
    """A split nobody can see is the single number it replaced.

    The whole point of splitting `set_aside` is that ONE of its buckets is
    something an operator can act on. If the page prints only the total, the
    split exists in the code and nowhere a person looks.
    """
    page = INDEX.read_text()
    missing = [b for b in SET_ASIDE_BUCKETS if f"v.{b}" not in page]
    assert not missing, f"set-aside reasons computed and never drawn: {missing}"
    assert "no fills in the ledger" in page, (
        "the one set-aside reason an operator can supply is not named in "
        "words anywhere on the page")


def test_the_restatement_report_is_served_and_read_by_the_page(ledger,
                                                               tmp_path):
    """Its return value was thrown away at the only call site.

    End to end, the way the defect would be seen: `load()` restates, the loop
    keeps the report, `/api/learning` serves it, and the page has a reader for
    it. Any link missing and the $710.17 -> $228.67 rewrite happens in silence.
    """
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    from tbot.web.api import DashboardState, create_app

    did = f"entry|2026-09-18|{OCC}:buy:1|1|1.96#0"
    _fill(ledger, occ=OCC, key=did, qty=1, price=1.96, at=BASE, venue="webull")
    _fill(ledger, occ=OCC, key="exit|0", qty=-1, price=2.75,
          at=BASE + dt.timedelta(hours=1), venue="webull")
    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({
        "resolved": [{"decision_id": did,
                      "resolved_at": (BASE + dt.timedelta(hours=2)).isoformat(),
                      "direction": "up", "event_class": "STRUCTURAL",
                      "sources": ["chart"], "lesson": "", "impaired": False,
                      "provisional": False, "carried_by": "mean_reversion",
                      "venue": "webull",
                      "outcome": {"realised_pnl": 710.17, "friction": 6.0,
                                  "fees": FEES * 2, "holding_s": 3600.0,
                                  "benchmark_move": 0.01}}],
        "observations": [], "pending": [], "entry": {}, "attributed": {},
        "calibration": {
            "band_floors": {}, "source_weights": {}, "class_direction": {},
            "path_performance": {
                "mean_reversion": {"n": 1, "wins": 1,
                                   "net_after_costs": 710.17, "priced": 1,
                                   "verdict": "insufficient", "needs": 29}},
            "model_error_abs": None, "adjustments": [],
            "updated_at": BASE.isoformat(), "observations": 1,
            "refused_sources": {}}}))

    loop = LearningLoop(path=path, conn=ledger)
    loop.load()
    assert loop.last_restatement["restated"], "nothing was restated"

    state = DashboardState(config={"capital": 1000.0})
    state.learning_loop = loop
    state.calibration = loop.calibration
    client = fastapi_testclient.TestClient(create_app(state))
    body = client.get("/api/learning").json()

    rep = body.get("restatement")
    assert rep, "/api/learning does not serve the restatement report"
    assert rep["restated"][0]["was"] == 710.17
    assert rep["restated"][0]["now"] != 710.17
    assert rep["restated"][0]["source"] == "ledger"

    page = INDEX.read_text()
    assert "lr.restatement" in page, (
        "the restatement is served and the page has no reader for it; the "
        "figure moves under the operator in silence")
    for field in ("restated", "unmeasurable", "dropped_from_measurement"):
        assert field in page, f"the page never reads `{field}`"


# ---------------------------------------------------------- the log says so
def test_a_restatement_that_changes_a_figure_says_so_in_the_log(ledger,
                                                                tmp_path,
                                                                caplog):
    """`restate_path_performance()`'s return value was discarded at `load()`.

    There was a `log.warning` on the DROPPED branch and nothing at all on the
    branch that rewrote a number in the primary learning store.
    """
    did = f"entry|2026-09-18|{OCC}:buy:1|1|1.96#0"
    _fill(ledger, occ=OCC, key=did, qty=1, price=1.96, at=BASE, venue="webull")
    _fill(ledger, occ=OCC, key="exit|0", qty=-1, price=2.75,
          at=BASE + dt.timedelta(hours=1), venue="webull")
    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({
        "resolved": [{"decision_id": did,
                      "resolved_at": (BASE + dt.timedelta(hours=2)).isoformat(),
                      "direction": "up", "event_class": "STRUCTURAL",
                      "sources": ["chart"], "lesson": "", "impaired": False,
                      "provisional": False, "carried_by": "mean_reversion",
                      "venue": "webull",
                      "outcome": {"realised_pnl": 710.17, "friction": 6.0,
                                  "fees": FEES * 2, "holding_s": 3600.0,
                                  "benchmark_move": 0.01}}],
        "observations": [], "pending": [], "entry": {}, "attributed": {},
        "calibration": {
            "band_floors": {}, "source_weights": {}, "class_direction": {},
            "path_performance": {
                "mean_reversion": {"n": 1, "wins": 1,
                                   "net_after_costs": 710.17, "priced": 1,
                                   "verdict": "insufficient", "needs": 29}},
            "model_error_abs": None, "adjustments": [],
            "updated_at": BASE.isoformat(), "observations": 1,
            "refused_sources": {}}}))

    with caplog.at_level(logging.INFO, logger="tbot.learning.loop"):
        LearningLoop(path=path, conn=ledger).load()
    said = "\n".join(r.getMessage() for r in caplog.records)
    assert "restated from the ledger" in said, (
        "a figure in the primary learning store was rewritten with no log "
        "line at all")
    assert "710.17" in said, "the log does not say what the figure WAS"


def test_the_restatement_report_is_not_discarded_at_its_call_site():
    """Structural, because the defect is structural.

    `self.restate_path_performance()` as a bare expression statement is the
    shape of the defect CLAUDE.md names twice -- `reconcile()`'s return value
    discarded, GEX provenance computed and read by nobody. A test that only
    checks the log would pass again the day somebody adds a log line and
    throws the report away.
    """
    tree = ast.parse(LOOP.read_text())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
            and isinstance(n.value.func, ast.Attribute)
            and n.value.func.attr == "restate_path_performance"]
    assert not bare, (
        f"restate_path_performance() is called for its side effect at line(s) "
        f"{[n.lineno for n in bare]}; its report says what it changed and "
        f"nothing reads it")


# ------------------------------------ BLIND-RUN-BCD-W5, survivors 29, 30, 31
STATUS = {"live": True, "run_state": "live", "level": "L4",
          "market_open": True, "dry_run": True}


def _draw(tmp_path, lr: dict) -> dict:
    from tests.page_harness import js, run_page

    return run_page(f"""
__responses={{'/api/status':{js(STATUS)}, '/api/learning':{js(lr)}}};
await refresh();
__out={{restate:__els['learnrestate'].innerHTML,
        paths:__els['learnpaths'].innerHTML}};
""", tmp_path=tmp_path)


def test_a_restatement_that_never_ran_was_drawn_as_already_matching(ledger,
                                                                    tmp_path):
    """``restate_path_performance`` returns the same all-empty report from its
    two early returns and from its ``except`` branch, with nothing marking it,
    and the page reads an empty report as "the stored record already matches
    the ledger" -- a verification claim made from a comparison that never
    happened."""
    loop = LearningLoop(path=tmp_path / "lessons.json", conn=ledger)
    report = loop.restate_path_performance()
    assert report["ran"] is False, "a restatement that could not run did not say so"
    assert report["why"]

    out = _draw(tmp_path, {"available": True, "adjustments": [], "summary": "",
                           "restatement": report})
    assert "already matches" not in out["restate"]
    assert "did not run" in out["restate"]


def test_a_restatement_that_ran_and_found_nothing_still_says_it_matches(
        ledger, tmp_path):
    """The other direction: an empty report from a run that happened IS the
    finding "the stored record already matches".

    The report is the one ``restate_path_performance`` actually returns on a
    real run -- the second pass over a record the first pass already restated,
    which is exactly what every restart after the first produces. A
    hand-written ``ran: True`` passed with the loop never setting it.
    """
    did = f"entry|2026-09-18|{OCC}:buy:1|1|1.96#0"
    _fill(ledger, occ=OCC, key=did, qty=1, price=1.96, at=BASE, venue="webull")
    _fill(ledger, occ=OCC, key="exit|0", qty=-1, price=2.75,
          at=BASE + dt.timedelta(hours=1), venue="webull")
    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({
        "resolved": [{"decision_id": did,
                      "resolved_at": (BASE + dt.timedelta(hours=2)).isoformat(),
                      "direction": "up", "event_class": "STRUCTURAL",
                      "sources": ["chart"], "lesson": "", "impaired": False,
                      "provisional": False, "carried_by": "mean_reversion",
                      "venue": "webull",
                      "outcome": {"realised_pnl": 710.17, "friction": 6.0,
                                  "fees": FEES * 2, "holding_s": 3600.0,
                                  "benchmark_move": 0.01}}],
        "observations": [], "pending": [], "entry": {}, "attributed": {},
        "calibration": {
            "band_floors": {}, "source_weights": {}, "class_direction": {},
            "path_performance": {
                "mean_reversion": {"n": 1, "wins": 1,
                                   "net_after_costs": 710.17, "priced": 1,
                                   "verdict": "insufficient", "needs": 29}},
            "model_error_abs": None, "adjustments": [],
            "updated_at": BASE.isoformat(), "observations": 1,
            "refused_sources": {}}}))
    loop = LearningLoop(path=path, conn=ledger)
    loop.load()                                  # the first pass restates
    assert loop.last_restatement["restated"], "the fixture restated nothing"
    rep = loop.restate_path_performance()        # the second finds it matching
    assert not rep["restated"], rep
    assert rep["ran"] is True, "a comparison that ran did not say it ran"

    out = _draw(tmp_path, {"available": True, "adjustments": [], "summary": "",
                           "restatement": rep})
    assert "already matches" in out["restate"]
    assert "did not run" not in out["restate"]


def test_the_restatement_renderer_was_guarded_by_a_substring_only(tmp_path):
    """Survivor 30: renaming the element the renderer writes into passed all
    537 page-reading tests. This one draws the $710.17 -> $228.67 rewrite and
    reads it back off the element."""
    rep = {"restated": [{"path": "mean_reversion", "was": 710.17, "now": 228.67,
                         "source": "ledger", "n_was": 3, "n_now": 8}],
           "unchanged": [], "unmeasurable": [], "dropped_from_measurement": [],
           "saved": True, "ran": True, "why": None}
    out = _draw(tmp_path, {"available": True, "adjustments": [], "summary": "",
                           "restatement": rep})
    assert "$710.17" in out["restate"] and "$228.67" in out["restate"]
    assert "mean_reversion" in out["restate"]


def test_the_provenance_cell_was_guarded_by_a_substring_only(tmp_path):
    """Survivor 31: replacing the provenance cell with a constant passed every
    page test. The cell is drawn here and read back."""
    pp = {"long_term": {"n": 8, "wins": 3, "needs": 22,
                            "net_after_costs": -59.64, "verdict": "insufficient",
                            "venue_recovered": 5, "venue_disagreed": 1,
                            "set_aside": 2, "set_aside_no_fills": 2}}
    out = _draw(tmp_path, {"available": True, "adjustments": [], "summary": "",
                           "path_performance": pp})
    assert "5 tiered from the ledger" in out["paths"]
    assert "2 no fills in the ledger" in out["paths"]
    assert "venue disagreement" in out["paths"]


def test_a_row_with_no_provenance_fields_claimed_all_recorded_in_its_lesson(
        tmp_path):
    """``Number(undefined)||0`` turned a legacy row's unknown provenance into
    zero recovered, which the cell then drew as the positive claim "all
    recorded in their own lesson"."""
    pp = {"long_term": {"n": 3, "wins": 2, "needs": 27,
                        "net_after_costs": 228.67, "verdict": "insufficient"}}
    out = _draw(tmp_path, {"available": True, "adjustments": [], "summary": "",
                           "path_performance": pp})
    assert "all recorded in their own lesson" not in out["paths"]
    assert "provenance not recorded" in out["paths"]


def test_a_row_that_recorded_zero_recovered_still_says_all_recorded(tmp_path):
    """The other direction: a measured zero is a finding and keeps its words."""
    pp = {"long_term": {"n": 3, "wins": 2, "needs": 27,
                        "net_after_costs": 228.67, "verdict": "insufficient",
                        "venue_recovered": 0, "set_aside": 0}}
    out = _draw(tmp_path, {"available": True, "adjustments": [], "summary": "",
                           "path_performance": pp})
    assert "all recorded in their own lesson" in out["paths"]
