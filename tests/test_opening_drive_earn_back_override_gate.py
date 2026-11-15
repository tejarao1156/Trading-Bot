"""DRIVE-EARN-BACK (11 Nov 2026): `opening_drive_earn_back_override` is the ONE flip that can
let `_opening_drive_intents` build a real order again below its own earned confidence --
never auto-applied, never True by default, pinned False on a prod profile.

Reuses `tests/test_opening_drive.py`'s own end-to-end fixtures directly (`_application`,
`drive_chain`, `_series`, `DAY`, `WINDOW`, `_drive_orders`) -- the same whole-application
harness `test_the_drive_confidence_is_compared_to_the_acting_threshold` already uses to force
a confidence refusal via a raised `TBOT_LEARNING_ACT_THRESHOLD`.
"""
from tbot.config import OPENING_DRIVE_EARN_BACK_PINNED, enforce_profile
from tests.test_opening_drive import (
    DAY,
    WINDOW,
    _application,
    _drive_orders,
    _series,
    drive_chain,
)

__all__ = ["drive_chain"]  # re-exported as a fixture pytest must see in THIS module


def test_the_override_lets_a_refused_cycle_build_a_real_order(tmp_path, drive_chain):
    """Mutation this guards: revert the `not earn_back_override` clause in
    `_opening_drive_intents` and this fails -- the raised threshold alone would still refuse."""
    series = _series(DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain, series,
                       env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60",
                            "TBOT_OPENING_DRIVE_EARN_BACK_OVERRIDE": "true"})
    try:
        result = app.run_once(WINDOW)
        assert _drive_orders(result), (
            "the override is set; a confidence refusal alone must not stop the order")
    finally:
        app.close()


def test_without_the_override_the_same_cycle_still_refuses(tmp_path, drive_chain):
    """The baseline this file's own test above is contrasted against -- same raised
    threshold, override left at its False default."""
    series = _series(DAY, open_px=400.0, last_px=402.40)
    app = _application(tmp_path, drive_chain, series,
                       env={"TBOT_LEARNING_ACT_THRESHOLD": "0.60"})
    try:
        result = app.run_once(WINDOW)
        assert not _drive_orders(result)
    finally:
        app.close()


def test_the_override_is_pinned_off_on_a_prod_profile():
    """A prod profile, or any real-money venue's credentials, runs this OFF at every door
    -- a settings row saying otherwise does not change it."""
    enforced = enforce_profile({"opening_drive_earn_back_override": True},
                               {"TBOT_PROFILE": "prod"})
    assert enforced["opening_drive_earn_back_override"] is OPENING_DRIVE_EARN_BACK_PINNED[
        "opening_drive_earn_back_override"] is False
