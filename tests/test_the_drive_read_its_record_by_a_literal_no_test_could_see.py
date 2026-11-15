"""The drive looked up its own graded record by a hand-typed string.

`_opening_drive_intents` asked `path_performance.get("opening_drive")` while the
writer keys that record by `carried_by`, which the drive stamps from
`opening_drive.STRATEGY`. The two strings are equal today. The only guard,
`test_the_drive_is_actually_wired_to_this`, checks that the substring
"path_performance" appears near the call -- so a refuter changed the literal to
"opening_drive_x", ran the whole suite, and every test stayed green. Had the key
ever drifted, `earned_confidence` would have been handed `None`, the drive would
have acted on its 0.55 prior for ever, winning or losing, with nothing failing.

This asserts the behaviour instead of the text: a record past the sample floor
changes what the drive does, in both directions.
"""
from tbot.config import load_config
from tbot.learning.calibration import Calibration
from tbot.shadow_learning.compute.opening_drive import STRATEGY, OpeningDriveLog
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.test_opening_drive import (  # noqa: F401  (drive_chain is a fixture)
    DAY,
    _drive_surface,
    _DriveView,
    _et,
    _series,
    drive_chain,
)


def _drive(tmp_path, chain, perf: dict | None, tag: str):
    from tbot.app import _opening_drive_intents
    from tbot.engine import CycleResult
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState

    state = DashboardState()
    state.intraday = _series(DAY, open_px=400.0, last_px=402.40)
    if perf is not None:
        state.calibration = Calibration(path_performance={STRATEGY: perf})
    result = CycleResult(at=_et(DAY, 9, 46), level=Level.L4_FULL,
                         market_open=True)
    intents = _opening_drive_intents(
        chain, result, config=load_config({}), state=state,
        drive_log=OpeningDriveLog(path=tmp_path / f"drive-{tag}.json"),
        surface=_drive_surface(chain), asof=DAY, view=_DriveView())
    return intents, result


def test_the_drive_read_its_record_by_a_literal_no_test_could_see(
        tmp_path, drive_chain):  # noqa: F811
    # The control: no record, the prior stands, and the drive proposes.
    prior, _ = _drive(tmp_path, drive_chain, None, "prior")
    assert prior, "the control proposed nothing; the fixture proves nothing"
    prior_conf = prior[0].meta["confidence"]

    # Past the floor and losing: 20 wins in 200. The drive must believe less.
    losing, result = _drive(tmp_path, drive_chain, {"n": 200, "wins": 20},
                            "losing")
    if losing:
        assert losing[0].meta["confidence"] < prior_conf, (
            "a 10% record past the sample floor left the drive on its prior: "
            "it did not read its own graded record")
    else:
        assert any("opening drive" in e for e in result.errors), result.errors


def test_a_winning_record_raises_the_drive_above_its_prior(
        tmp_path, drive_chain):  # noqa: F811
    prior, _ = _drive(tmp_path, drive_chain, None, "prior")
    winning, _ = _drive(tmp_path, drive_chain, {"n": 400, "wins": 380},
                        "winning")
    assert prior and winning
    assert winning[0].meta["confidence"] > prior[0].meta["confidence"], (
        "a 95% record past the sample floor did not move the drive off its "
        "prior")
