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
import ast
import datetime as dt
import json
import re
from pathlib import Path

import pytest

from tbot.learning.calibration import (
    MEASURED_NET_SOURCES,
    STALE_PRECORRECTION,
    Calibration,
    grade_paths,
)
from tbot.learning.loop import LearningLoop
from tbot.learning.reflection import Outcome, Reflection

STATIC = Path(__file__).resolve().parents[1] / "src/tbot/web/static/index.html"


def _tiered_lesson(did: str = "entry|2026-09-18|x:buy:1|1|1.96#0") -> Reflection:
    """One resolved lesson the tier filter admits, so a path row exists."""
    return Reflection(
        decision_id=did,
        resolved_at=dt.datetime(2026, 9, 18, 16, 0, tzinfo=dt.UTC),
        direction="up", event_class="STRUCTURAL", sources=("chart",),
        venue="webull", lesson="", carried_by="mean_reversion",
        outcome=Outcome(realised_pnl=79.0, friction=4.0, fees=0.10,
                        holding_s=3600.0, benchmark_move=0.01))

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


def _learning_loop_calls() -> list[ast.Call]:
    """Every `LearningLoop(...)` construction in `app.py`, as syntax."""
    tree = ast.parse(APP.read_text())
    return [n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            and n.func.id == "LearningLoop"]


def test_a_text_window_cannot_see_a_wiring_a_comment_pushed_out_of_it():
    """The guard that was supposed to fail the build was blind, and green.

    Both wiring checks here used to read a 200-character TEXT WINDOW from the
    `LearningLoop(` call site. The wiring landed with a nine-line explanatory
    comment above it, which pushed `conn=conn` to offset 822 -- so
    `"conn=conn" in body[start:start + 200]` measured **False** while the app
    was wired, the strict xfail went on "failing" for a reason that had
    nothing to do with the code, and its sibling pin asserting
    `"conn=conn" not in ...` passed GREEN while asserting the opposite of the
    truth. Deleting the wiring outright changed neither verdict.

    A guard must fail the build rather than ask anyone to remember, and a
    character window is not a guard: a comment, a line wrap or a renamed
    local moves the thing it is looking for out of sight. Both checks are now
    AST, which is what the comment cannot move.
    """
    body = APP.read_text()
    start = body.index("LearningLoop(")
    window = body[start:start + 200]
    assert "conn=conn" not in window, (
        "the window happens to contain the wiring today; that is luck, not a "
        "guard -- this test exists because it did not")
    # And the AST sees it regardless of where the comment put it.
    assert any("conn" in {k.arg for k in c.keywords}
               for c in _learning_loop_calls()), (
        "the AST check must see the wiring the text window cannot")


def test_the_calibrator_is_handed_the_trade_ledger_at_both_sites(
        tmp_path, monkeypatch):
    """A component that is built, tested and never called is not a feature.

    Both sites, because wiring one and not the other is a half-delivery that
    looks finished: `build()` decides what the loop can read after a RESTART,
    and `Service._learn` decides what it reads on the cycle that resolves a
    lesson.

    This used to check, on the AST, that each call carried a keyword NAMED
    `conn` -- and never what it carried. Reviewed 2026-09-23: it stayed green
    with `build()`'s `conn=conn` set to `conn=None`, with `_learn`'s
    `conn=self.conn` set to `conn=None`, with both, and with `_learn` handing
    `conn=loop.conn` (the fallback in disguise). It failed only when the
    keyword was deleted outright. A guard that reads the name of an argument
    and not its value is decoration.

    So it now asks the running application WHICH OBJECT each site handed on,
    and demands it be the very ledger `build()` opened -- `Application.conn`,
    the connection every fill is recorded to:

    * site one, after a real `build()`: the loop's own `conn`;
    * site two, through a real `_learn`: the `conn` handed to `recalibrate`,
      on a loop built with `conn=None`, so neither the `self.conn` fallback
      nor a `loop.conn` at the call site can rescue an unwired call.

    `settle` is stubbed to report one lesson so `_learn` reaches the call;
    the grading of a real lesson against the ledger is
    `test_learn_hands_recalibrate_a_ledger_not_a_keyword_set_to_none`.
    """
    from tbot.app import build
    from tbot.engine import CycleResult
    from tbot.ops.health import Level

    sqlite_path = tmp_path / "tbot.sqlite3"
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                 "TBOT_SQLITE_PATH": str(sqlite_path)})
    try:
        ledger = app.conn
        assert ledger is not None, "build() opened no trade ledger"

        # Site one: what build() put on the loop it restores after a restart.
        assert app.learning is not None, (
            "build() no longer constructs a LearningLoop")
        assert app.learning.conn is ledger, (
            "LearningLoop must be handed the trade ledger: build() gave it "
            f"{app.learning.conn!r}, so round_trip_net and recorded_venues "
            "both return None and the whole ledger join is a subsystem with "
            "no caller")

        # Site two: what _learn hands recalibrate on the cycle that resolves.
        loop = LearningLoop(path=tmp_path / "lessons-unwired.json", conn=None)
        app.learning = loop
        handed: list[object] = []
        real = loop.recalibrate

        def spy(*args, **kwargs):
            handed.append(kwargs.get("conn"))
            return real(*args, **kwargs)

        monkeypatch.setattr(loop, "recalibrate", spy)
        monkeypatch.setattr(loop, "settle", lambda *a, **k: [object()])
        now = dt.datetime(2026, 9, 18, 20, 0, tzinfo=dt.UTC)
        app._learn(now, CycleResult(at=now, level=Level.L4_FULL,
                                    market_open=True))

        assert handed, "_learn resolved a lesson and never called recalibrate"
        assert all(c is ledger for c in handed), (
            "recalibrate() must be handed the ledger at the call site: _learn "
            f"passed {handed!r}, and the `self.conn` fallback makes an "
            "unwired call look identical to a wired one")
    finally:
        app.close()


def test_the_calibrator_reports_unknown_and_never_a_number_with_no_ledger():
    """With no ledger, a path's net is unknown -- never zero, never a figure.

    This used to also assert `"conn=conn" not in body[start:start + 200]`,
    i.e. that `build()` does NOT hand the loop a ledger. That claim was false
    the moment the wiring landed and the test stayed green anyway, because
    the author's own comment pushed `conn=conn` out of the window it read.
    A green test asserting the opposite of the truth is worse than no test,
    so the app-state half is gone -- it is now
    `test_the_calibrator_is_handed_the_trade_ledger_at_both_sites`, on the
    running application -- and what is left is the claim that is actually about this module:
    handed no ledger, the calibrator refuses rather than invents.
    """
    from tbot.learning.calibration import calibrate

    cal = calibrate([], prior_band_floors={}, prior_source_weights={},
                    prior_class_direction={},
                    now=dt.datetime(2026, 9, 19, tzinfo=dt.UTC),
                    round_trip_net=None)
    assert cal.path_performance == {}, "no lessons is no path record"

    # And with lessons but no ledger: a row, with the net withheld and the
    # reason on it. Unknown is not zero.
    graded = grade_paths([_tiered_lesson()], round_trip_net=None)
    row = graded["mean_reversion"]
    assert row["n"] == 1
    assert row["net_after_costs"] is None, (
        "a path with no ledger published a number nothing measured")
    assert row["net_source"] == "no_ledger"
    assert row["verdict"] != "positive"
