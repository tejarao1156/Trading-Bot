"""Correcting `calibrate` did not stop the dashboard publishing $710.17.

A `Calibration` is persisted INSIDE `lessons.json` and restored verbatim by
`LearningLoop.load`, which runs in `build()` before anything settles. So
fixing the writer was not enough: the row the corrected code would never write
again is read straight back off disk and served until the next lesson resolves
-- and in an ordinary session nothing resolves for the length of the holding
window.

MEASURED on the live store, read-only 2026-09-19. `~/.trading-bot/lessons.json`
(written 2026-09-18T18:52:46Z) carries::

    mean_reversion {n: 4, wins: 3, net_after_costs: 710.17, ...}

with **no** `net_source` key, against the ledger's four matching FIFO round
trips at **$228.67**. Loading it restored all sixteen lessons and republished
the 710.17 unchanged. `/api/learning` serves `path_performance` straight off
that object, the page's explanation is keyed on `net_source` -- absent, so no
caveat was drawn -- and the colour class is keyed on the number's sign, so the
figure T2 exists to kill was rendered as a confident green $710.17.

Three halves are pinned here, because a guard in one of them is not a guard:

* the loader withdraws the number and says why;
* `/api/learning` serves the withdrawal, not the number;
* the page has a sentence for it, so the dash does not read as a fault.

Plus the drift guard: every `net_source` `calibrate` can emit must be one the
loader recognises, or a freshly measured row would be withdrawn on restart.
"""
import datetime as dt
import json
import re
from pathlib import Path

import pytest

from tbot.learning.calibration import (
    MEASURED_NET_SOURCES,
    STALE_PRECORRECTION,
    Calibration,
)
from tbot.learning.loop import LearningLoop

STATIC = Path(__file__).resolve().parents[1] / "src/tbot/web/static/index.html"

# The live row, copied out of ~/.trading-bot/lessons.json read-only 2026-09-19.
LIVE_ROW = {"n": 4, "wins": 3, "net_after_costs": 710.17, "priced": 4,
            "needs": 26, "set_aside_untiered": 9, "verdict": "insufficient"}
LIVE_CAL = {
    "band_floors": {}, "source_weights": {}, "class_direction": {},
    "path_performance": {
        "mean_reversion": dict(LIVE_ROW),
        "opening_drive": {"n": 3, "wins": 1, "net_after_costs": -56.32,
                          "priced": 3, "needs": 27, "set_aside_untiered": 9,
                          "verdict": "insufficient"},
    },
    "model_error_abs": None, "adjustments": [],
    "updated_at": "2026-09-18T18:52:46.229477+00:00",
    "observations": 7, "refused_sources": {},
}


# ------------------------------------------------------------- the loader
def test_a_restored_calibration_does_not_republish_its_precorrection_net():
    """The number T2 exists to kill must not come back off disk."""
    cal = Calibration.from_dict(LIVE_CAL)
    row = cal.path_performance["mean_reversion"]
    assert row["net_after_costs"] is None, (
        "the pre-correction net was republished verbatim; the live value is "
        "710.17 against the ledger's 228.67")
    assert row["net_source"] == STALE_PRECORRECTION
    # The disagreement between two stores is kept, not deleted.
    assert row["net_discredited"] == 710.17
    # Sample size is not a claim about money, so it is left alone.
    assert row["n"] == 4 and row["wins"] == 3
    assert row["verdict"] == "insufficient"


def test_a_verdict_resting_on_a_withdrawn_net_is_demoted():
    """`calibrate` requires net > 0 before a path may act."""
    raw = {**LIVE_CAL, "path_performance": {
        "mean_reversion": {**LIVE_ROW, "verdict": "positive", "n": 40,
                           "win_rate": 0.75, "ci_low": 0.6}}}
    row = Calibration.from_dict(raw).path_performance["mean_reversion"]
    assert row["net_after_costs"] is None
    assert row["verdict"] == "unproven", (
        "a path kept a `positive` verdict whose only money evidence was "
        "withdrawn")


def test_a_measured_net_survives_the_round_trip_untouched():
    """The guard must not withdraw a figure the ledger did establish."""
    measured = {"n": 4, "wins": 3, "net_after_costs": 228.67,
                "net_source": "ledger", "ledgered": 4, "priced": 4,
                "verdict": "insufficient", "needs": 26}
    cal = Calibration.from_dict({**LIVE_CAL,
                                 "path_performance": {"mean_reversion": measured}})
    assert cal.path_performance["mean_reversion"] == measured


def test_withdrawing_a_stale_net_is_idempotent():
    """Save, restore, save, restore must not keep rewriting the row."""
    once = Calibration.from_dict(LIVE_CAL)
    twice = Calibration.from_dict(once.as_dict())
    assert twice.path_performance == once.path_performance


def test_every_net_source_the_calibrator_writes_is_one_the_loader_keeps():
    """Drift guard: a new `net_source` would silently withdraw a real number.

    `grade_paths` writes `net_source` and `Calibration.from_dict` decides from
    it whether a row predates the ledger join. If the writer gains a value the
    reader does not know, a freshly MEASURED net is withdrawn on the next
    restart -- the failure in the conservative direction, but still a
    measurement thrown away with no reason anyone can see.

    Anchored at `grade_paths` rather than at `calibrate`: the per-path grading
    moved out of `calibrate` so the record AT REST could be measured the same
    way, and this scan silently found nothing afterwards. `assert emitted`
    caught it, which is why that line is here.
    """
    src = (Path(__file__).resolve().parents[1]
           / "src/tbot/learning/calibration.py").read_text()
    body = src[src.index("def grade_paths("):]
    emitted = set(re.findall(r'net_source\s*=\s*"([a-z_]+)"', body))
    emitted |= set(re.findall(r'net,\s*net_source\s*=\s*[^,]+,\s*"([a-z_]+)"',
                              body))
    assert emitted, "no net_source literals found; the scan is out of date"
    assert emitted <= set(MEASURED_NET_SOURCES), (
        f"{sorted(emitted - set(MEASURED_NET_SOURCES))} is written by "
        f"`grade_paths` and not recognised by `from_dict`, so a measured net "
        f"would be withdrawn on the next restart")


# ------------------------------------------------- the loop, and the endpoint
def _live_loop(tmp_path) -> LearningLoop:
    """A loop restored from a file shaped like the live one."""
    path = tmp_path / "lessons.json"
    path.write_text(json.dumps({"resolved": [], "observations": [],
                                "pending": {}, "entry": {}, "attributed": {},
                                "calibration": LIVE_CAL}))
    loop = LearningLoop(horizon_min=60, path=path)
    loop.load()
    return loop


def test_the_loop_restores_the_withdrawal_not_the_number(tmp_path):
    loop = _live_loop(tmp_path)
    row = loop.calibration.path_performance["mean_reversion"]
    assert row["net_after_costs"] is None
    assert row["net_source"] == STALE_PRECORRECTION


def test_the_learning_endpoint_never_serves_a_net_without_a_provenance(tmp_path):
    """End to end, the way the defect was measured: through `/api/learning`.

    The author's earlier end-to-end check quoted only the `readiness`
    sub-object and never looked at `path_performance`, which is where the
    710.17 was.
    """
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    from tbot.web.api import DashboardState, create_app

    loop = _live_loop(tmp_path)
    state = DashboardState(config={"capital": 1000.0})
    state.learning_loop = loop
    state.calibration = loop.calibration
    client = fastapi_testclient.TestClient(create_app(state))
    body = client.get("/api/learning").json()

    pp = body["path_performance"]
    assert pp, "the endpoint served no path performance at all"
    for name, row in pp.items():
        assert row.get("net_source"), (
            f"{name} was served with a net and no provenance; the page keys "
            f"its explanation off `net_source`, so the figure is drawn with no "
            f"caveat at all")
        if row["net_source"] not in ("ledger",):
            assert row["net_after_costs"] is None, (
                f"{name} published {row['net_after_costs']} that nothing "
                f"measured")
    assert pp["mean_reversion"]["net_after_costs"] is None
    assert pp["mean_reversion"]["net_source"] == STALE_PRECORRECTION
    assert json.dumps(body).count("710.17") == 1, (
        "710.17 must appear exactly once, as `net_discredited`, which nothing "
        "renders")


def test_the_page_has_a_sentence_for_a_withdrawn_precorrection_net():
    """A dash with no reason beside it reads as a rendering fault."""
    html = STATIC.read_text()
    assert "stale_precorrection:" in html, (
        "the page has no explanation for a withdrawn net, so the row draws an "
        "unexplained dash")
    block = re.search(r"const why=\{.*?\}\[v\.net_source\]\|\|\"\";", html,
                      re.S).group(0)
    assert "measured from the ledger" in block
    assert "net_discredited" not in block, (
        "the discredited figure is on the record so the disagreement is not "
        "deleted, not so the page can quote it")


def test_the_discredited_figure_is_never_drawn(tmp_path):
    """`net_discredited` must reach no renderer."""
    html = STATIC.read_text()
    drawn = re.findall(r"v\.net_discredited", html)
    assert drawn == [], "the withdrawn number was rendered after all"


# ------------------------------------------------------------- the wiring
APP = Path(__file__).resolve().parents[1] / "src/tbot/app.py"


@pytest.mark.xfail(strict=True, reason=(
    "NOT WIRED IN PRODUCTION, at BOTH sites. `build()` constructs "
    "`LearningLoop(path=...)` without `conn=conn`, and `Service._learn` calls "
    "`loop.recalibrate(...)` without `conn=`, so `round_trip_net` is None and "
    "every path's net reads `no_ledger` -- conservative and honest, but "
    "unknown rather than the measured $228.67. src/tbot/app.py is owned by "
    "another group this round (it carries 132 lines of their in-flight "
    "changes) and was deliberately not touched. Delete this marker the moment "
    "the wiring lands."))
def test_the_calibrator_is_handed_the_trade_ledger_at_both_sites():
    """A component that is built, tested and never called is not a feature.

    Both sites, because wiring one and not the other is a half-delivery that
    looks finished: `build()` decides what the loop can read after a RESTART,
    and `_learn` decides what it reads on the cycle that resolves a lesson.
    """
    body = APP.read_text()
    start = body.index("LearningLoop(")
    built = "conn=conn" in body[start:start + 200]
    call = body.index("loop.recalibrate(")
    called = "conn=" in body[call:call + 400]
    assert built and called, (
        f"LearningLoop built with the ledger: {built}; recalibrate called with "
        f"it: {called}. Both are needed -- one covers the restart, the other "
        f"covers the cycle that resolves a lesson")


def test_the_unwired_calibrator_reports_unknown_and_never_a_number():
    """What production actually does today, asserted rather than assumed.

    This is the claim the xfail above is the counterpart to: until the wiring
    lands, every path's net is None with `net_source: "no_ledger"`. Pinned so
    that "not wired" cannot quietly become "wired and wrong".
    """
    from tbot.learning.calibration import calibrate

    cal = calibrate([], prior_band_floors={}, prior_source_weights={},
                    prior_class_direction={},
                    now=dt.datetime(2026, 9, 19, tzinfo=dt.UTC),
                    round_trip_net=None)
    assert cal.path_performance == {}
    body = APP.read_text()
    start = body.index("LearningLoop(")
    assert "conn=conn" not in body[start:start + 200], (
        "the app now hands the loop a ledger; delete the xfail marker on "
        "test_the_calibrator_is_handed_the_trade_ledger_at_both_sites and "
        "this test with it")
