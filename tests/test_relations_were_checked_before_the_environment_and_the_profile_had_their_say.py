"""RELATIONS were judged on the rows, then the environment and the profile moved one half.

`validate_overlay` refuses a settings row that breaks an ordering in
`RELATIONS` -- the opening drive's `start <= local < end` above all, because an
end at or below the start is a window `read_drive` is never inside, and the
drive then never fires and logs nothing. It judges the rows against the
configuration in hand, and passes a *pair* of rows that are in order with each
other.

Then `config_sync.apply_overlay` did two things after that check had already
said yes:

* it dropped every row for a key the environment pins on this host, and
* it re-ran `enforce_profile`, which clamps `opening_drive_end_min` to 28.0 on a
  prod host.

Either one can move one half of an accepted pair so the pair is out of order.
Measured with the same composition `build` uses (``load_config(env)`` ->
``validate_overlay(rows, cfg)`` -> ``apply_overlay(cfg, accepted, env=env)``):

* ``TBOT_OPENING_DRIVE_START_MIN=50`` with rows start=20, end=40: no complaint,
  effective window 50.0 to 40.0.
* ``TBOT_OPENING_DRIVE_END_MIN=25`` with rows start=40, end=360: no complaint,
  effective window 40.0 to 25.0.
* ``TBOT_PROFILE=prod`` with rows start=30, end=40: no complaint, effective
  window 30.0 to 28.0, the only log line being prod's ceiling clamp.

Three empty windows, a strategy switched off by arithmetic, and nothing in any
log saying so -- the exact failure `RELATIONS` exists to refuse. The fix checks
the orderings once more on what the bot will actually run with, and a row that
breaks one there is refused and named, and the configuration standing before
the table spoke stands again.

Requirement zero is tested in the other direction too: a pair that is in order
after the environment and the profile have spoken is kept exactly as the rows
asked, in paper and in prod.
"""
from __future__ import annotations

import logging

from tbot.config import load_config
from tbot.storage import config_sync
from tbot.storage.config_table import RELATIONS, validate_overlay

START = "opening_drive_start_min"
END = "opening_drive_end_min"


def _as_build_does(rows: dict, env: dict) -> tuple[dict, list[str], dict]:
    """The composition `app.build` runs: load, validate, merge."""
    config = load_config(env=env)
    accepted, complaints = validate_overlay(dict(rows), config)
    return config, complaints, config_sync.apply_overlay(config, accepted, env=env)


def _window_is_open(merged: dict) -> bool:
    return merged[START] < merged[END]


# ------------------------------------------------------- the defect, three ways
def test_an_env_pinned_drive_start_above_a_row_end_was_merged_into_an_empty_window(caplog):
    env = {"TBOT_OPENING_DRIVE_START_MIN": "50"}
    with caplog.at_level(logging.WARNING, logger="tbot.storage.config_sync"):
        config, complaints, merged = _as_build_does({START: 20.0, END: 40.0}, env)

    assert complaints == [], "validate_overlay passes the pair as a pair"
    assert merged[START] == 50.0, "the environment still wins its own key"
    assert _window_is_open(merged), (
        f"window {merged[START]} to {merged[END]} is empty: read_drive can "
        f"never be inside it and nothing says so")
    assert merged[END] == config[END], (
        "the refused row gives way to the value standing before the table spoke")
    assert any(END in r.getMessage() and "refused" in r.getMessage()
               for r in caplog.records), "refused out loud, never in silence"


def test_an_env_pinned_drive_end_below_a_row_start_was_merged_into_an_empty_window(caplog):
    env = {"TBOT_OPENING_DRIVE_END_MIN": "25"}
    with caplog.at_level(logging.WARNING, logger="tbot.storage.config_sync"):
        config, complaints, merged = _as_build_does({START: 40.0, END: 360.0}, env)

    assert complaints == []
    assert merged[END] == 25.0
    assert _window_is_open(merged), f"window {merged[START]} to {merged[END]}"
    assert merged[START] == config[START]
    assert any(START in r.getMessage() and "refused" in r.getMessage()
               for r in caplog.records)


def test_prod_clamping_the_drive_end_below_a_row_start_was_merged_into_an_empty_window(caplog):
    env = {"TBOT_PROFILE": "prod"}
    with caplog.at_level(logging.WARNING, logger="tbot.storage.config_sync"):
        config, complaints, merged = _as_build_does({START: 30.0, END: 40.0}, env)

    assert complaints == []
    assert merged["profile"] == "prod"
    assert merged[END] <= 28.0, "prod's ceiling is never widened by this"
    assert _window_is_open(merged), f"window {merged[START]} to {merged[END]}"
    assert merged[START] == config[START]
    assert any("refused" in r.getMessage() for r in caplog.records)


def test_a_non_strict_relation_broken_by_an_env_pin_is_refused_too():
    """Not only the drive: every pair in RELATIONS is re-judged after the merge.

    Rows 0.1/0.3 are in order with each other, so `validate_overlay` passes
    them; the environment then throws the 0.1 away and pins 0.5 in its place.
    """
    lo, hi = "single_leg_delta_min", "single_leg_delta_max"
    assert any(r[:2] == (lo, hi) and not r[2] for r in RELATIONS)
    config, complaints, merged = _as_build_does(
        {lo: 0.1, hi: 0.3}, {f"TBOT_{lo.upper()}": "0.5"})
    assert complaints == []
    assert merged[lo] == 0.5
    assert merged[lo] <= merged[hi], f"{lo}={merged[lo]} {hi}={merged[hi]}"
    assert merged[hi] == config[hi]


# ------------------------------------------- requirement zero: the other direction
def test_a_drive_window_still_in_order_after_the_env_and_profile_is_kept_as_asked(caplog):
    rows = {START: 20.0, END: 40.0}
    with caplog.at_level(logging.WARNING, logger="tbot.storage.config_sync"):
        _, _, paper = _as_build_does(rows, {})
        _, _, pinned = _as_build_does({END: 40.0}, {"TBOT_OPENING_DRIVE_START_MIN": "25"})
        _, _, prod = _as_build_does(rows, {"TBOT_PROFILE": "prod"})

    assert (paper[START], paper[END]) == (20.0, 40.0)
    assert (pinned[START], pinned[END]) == (25.0, 40.0)
    assert (prod[START], prod[END]) == (20.0, 28.0), "clamped, and kept"
    assert not any("refused" in r.getMessage() for r in caplog.records), (
        "a legitimate window must not be refused")


def test_every_relation_holds_in_a_default_merge_with_no_rows_refused():
    """The defaults themselves and a no-op overlay are untouched in both profiles."""
    for env in ({}, {"TBOT_PROFILE": "prod"}):
        config = load_config(env=env)
        echo = {k: config[k] for rel in RELATIONS for k in rel[:2]}
        merged = config_sync.apply_overlay(config, echo, env=env)
        assert merged == config


def test_the_recheck_never_raises_on_a_value_it_cannot_compare():
    """A cycle never raises, and this runs inside `build` at every start."""
    config = load_config(env={})
    merged = config_sync.apply_overlay(config, {START: None, END: "x"})
    assert isinstance(merged, dict)
