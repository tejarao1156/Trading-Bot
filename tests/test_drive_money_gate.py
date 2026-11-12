"""The drive's money gate: whose money, not which network.

The gate asked `venue_is_remote`, and the module docstring says what it was
really protecting -- "the ceiling that exists for real money was off at exactly
the moment real money could move". Remoteness was a PROXY for real money.

Measured 2026-09-16, the proxy was wrong in both directions, and each test here
is named after one of them.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.config import load_config
from tbot.market_calendar import ET
from tbot.shadow_learning.compute.opening_drive import read_drive

IN_WINDOW = dt.datetime(2026, 9, 17, 9, 50, tzinfo=ET)   # Thursday, inside 09:46-09:58


def _why(env, remote, **over):
    cfg = load_config(env) | {"dry_run": False} | over
    return read_drive(now=IN_WINDOW, series=None, config=cfg,
                      drive_log=None, venue_is_remote=remote).why or ""


def _money_gated(why):
    return "lab strategy" in why or "whose money" in why


def test_a_paper_sandbox_no_longer_bars_the_only_strategy_that_trades():
    """TOO STRICT. Webull's account is a sandbox on the far side of a network.

    Paper money, remote, and therefore barred -- so the strategy that has
    produced every decision this bot has ever made (9 of 9) could not place one,
    and the learning loop sat at 5 observations with nothing arriving. Zero
    trades on 2026-09-16 for exactly this reason. The operator's goal is "buy
    sell so that you can learn", and this gate made that impossible.
    """
    assert not _money_gated(_why({}, True)), \
        "a remote PAPER venue is still barring the drive"


def test_real_money_through_an_in_process_adapter_is_barred():
    """TOO LOOSE, and the more dangerous half.

    Remoteness reads False for anything held inside this process, so real money
    reached that way would have passed the old gate. The profile does not care
    where the socket is -- it cares whose money it is.
    """
    assert _money_gated(_why({"HOOD_TOKEN": "t"}, False)), \
        "real-money credentials did not bar the drive on an in-process venue"
    assert _money_gated(_why({"IBKR_ACCOUNT": "U1"}, False))


@pytest.mark.parametrize("env", [
    {"TBOT_PROFILE": "prod"},
    {"HOOD_TOKEN": "t"},
    {"ROBINHOOD_USERNAME": "u"},
    {"IBKR_ACCOUNT": "U1"},
    {"TBOT_PROFILE": "paper", "HOOD_TOKEN": "t"},     # credentials overrule the flag
    {"TBOT_PROFILE": "production"},                    # a typo reads as prod
])
def test_the_drive_never_runs_where_the_operators_own_money_can_move(env):
    """The sentence the docstring was always trying to write.

    Parametrised over every route to prod, because the protection is only worth
    anything if none of them can be walked around -- including the one where
    somebody writes `TBOT_PROFILE=paper` beside live credentials.
    """
    assert _money_gated(_why(env, True)), f"{env} did not bar the drive"
    assert _money_gated(_why(env, False)), f"{env} did not bar the drive in-process"


def test_an_unknown_venue_on_paper_still_refuses():
    """The backstop the profile cannot see.

    Orders leaving the process, a paper profile, and no reading of where they
    go. Unknown is not "safe": it refuses.
    """
    assert "no reading of where" in _why({}, None)


def test_dry_run_needs_no_venue_reading():
    """Nothing fills in dry run, so the once-a-day record would never be written
    by anything -- which is why the old gate deliberately did not read `dry_run`
    alone. Preserved: with dry_run ON, an unknown venue is not a refusal."""
    cfg = load_config({}) | {"dry_run": True}
    why = read_drive(now=IN_WINDOW, series=None, config=cfg,
                     drive_log=None, venue_is_remote=None).why or ""
    assert "no reading of where" not in why


def test_the_profile_is_read_off_config_not_taken_from_a_caller():
    """No caller may hand the drive a friendlier profile than the bot is running.

    `enforce_profile` sets `config["profile"]` from the environment on every
    construction, and `read_drive` has no profile parameter to override it.
    """
    import inspect
    sig = inspect.signature(read_drive)
    assert "profile" not in sig.parameters, \
        "read_drive takes a profile argument; a caller could soften the gate"
    src = inspect.getsource(read_drive)
    assert 'config.get("profile"' in src


def test_an_absent_profile_reads_as_prod():
    """Unknown is not the favourable value. A config with no profile at all --
    a hand-built dict in a test, a stale cache -- must bar the drive, not run it.
    """
    cfg = {k: v for k, v in load_config({}).items() if k != "profile"}
    cfg["dry_run"] = False
    why = read_drive(now=IN_WINDOW, series=None, config=cfg,
                     drive_log=None, venue_is_remote=True).why or ""
    assert _money_gated(why), "a missing profile did not read as prod"
