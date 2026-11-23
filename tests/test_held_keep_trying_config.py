"""HELD-READ-EVERY-5S (22 Nov 2026): the configuration side of ``held_read_keep_trying``.

The key turns on four things together: the held gate that ignores the shared pause and the held path's
own ladder, the 429 wait of 60 s (then 120, 300, 900), the one retry of the in-cycle read and the idle
loop's own gate. It sends requests to the market-data host and no order, but it is the paper account's
own decision and rests on no measured edge, so it is paper only and enforced at every door (the
pattern of ``tests/test_manual_close_fast_lane_config.py``).

The operator's words, Sun 22 Nov 2026, 13:37:36 ET: "it have to keep on trying never stop trying it
have to try every 5 sec for holding items", and, about 13:4x ET, "yes and next item" (a short wait,
about a minute, after "too many requests", then back to every 5 seconds).

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import logging
import os

import pytest

from tbot.config import (
    DEFAULTS,
    HELD_READ_KEEP_TRYING_PINNED,
    HELD_READ_KEEP_TRYING_ROLLBACK,
    HELD_READ_PINNED,
    PROD_PINNED,
    enforce_profile,
    held_keep_trying_on,
    load_config,
    standing_rollback_rows,
)
from tbot.ops.held_keep_trying import apply_held_keep_trying, report_held_keep_trying
from tests.test_held_read_through_timeout_pause import _scan_fail, _three_timeouts
from tests.test_the_open_time_breaker import _Api, _Clock, _reader, _symbols

KEY = "held_read_keep_trying"
PROD = {"TBOT_PROFILE": "prod"}


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_key_ships_on_for_paper():
    """He asked for it (13:37:36 ET and "yes and next item"): paper reads it ON."""
    assert DEFAULTS[KEY] is True
    assert load_config(env={})[KEY] is True


def test_the_pin_and_rollback_are_false_and_apart_from_the_other_pins():
    assert HELD_READ_KEEP_TRYING_PINNED == {KEY: False}
    assert HELD_READ_KEEP_TRYING_ROLLBACK == {KEY: False}
    assert set(HELD_READ_KEEP_TRYING_PINNED).isdisjoint(PROD_PINNED)
    assert set(HELD_READ_KEEP_TRYING_PINNED).isdisjoint(HELD_READ_PINNED)


@pytest.mark.parametrize("asked", [True, False])
def test_the_prod_profile_kept_trying_through_a_pause(asked):
    """A prod profile -- ``TBOT_PROFILE=prod``, a mistyped profile, or any real-money venue's credentials,
    which force it -- runs the key OFF at every door, whatever a row or a line says: the environment, the
    settings table and ``enforce_profile`` called again (the boot's own path). Judged with ``is not``: a
    ``1``, a string or ``None`` is replaced by the real boolean."""
    for env in (dict(PROD), {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
               {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}):
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[KEY] is False, env
        line = {**env, "TBOT_HELD_READ_KEEP_TRYING": str(asked).lower()}
        assert load_config(env=line)[KEY] is False, line
    paper = load_config(env={})
    for odd in (True, 1, 0, "true", "false", 1.0, None):
        assert enforce_profile({**paper, KEY: odd}, dict(PROD))[KEY] is False, odd
    # a settings row is read after the environment, and enforce_profile runs over it again
    assert enforce_profile({**load_config(env=dict(PROD)), KEY: True}, dict(PROD))[KEY] is False


def test_the_paper_profile_lost_the_key_to_the_pin():
    paper = load_config(env={})
    assert enforce_profile({**paper, KEY: True}, {})[KEY] is True
    assert enforce_profile({**paper, KEY: False}, {})[KEY] is False
    assert load_config(env={"TBOT_HELD_READ_KEEP_TRYING": "false"})[KEY] is False


def test_the_rollback_row_did_not_survive_a_bare_config_sync_apply():
    """``held_read_keep_trying`` false is a row to KEEP, not clear: the key is new, so no old default
    can have seeded a stale False, and deleting it would re-seed True under the operator's rollback."""
    assert KEY in standing_rollback_rows(DEFAULTS, {KEY: False})


def test_a_non_bool_row_was_read_as_the_rollback():
    """Judged with ``is``: a ``0`` is not the operator going back."""
    assert KEY not in standing_rollback_rows(DEFAULTS, {KEY: 0})
    assert KEY not in standing_rollback_rows(DEFAULTS, {KEY: True})


@pytest.mark.parametrize(("cfg", "want"), [
    ({KEY: True, "profile": "paper"}, True),
    ({KEY: False, "profile": "paper"}, False),
    ({KEY: True, "profile": "prod"}, False),
    ({KEY: True, "profile": "papr"}, False),
    ({KEY: True}, False),
    ({KEY: 1, "profile": "paper"}, False),
    ({KEY: "true", "profile": "paper"}, False),
    ({"profile": "paper"}, False),
], ids=["on", "off", "prod", "typo", "no-profile", "int", "string", "no-key"])
def test_the_reader_read_a_loose_value_as_on(cfg, want):
    """Fail closed, like ``paper_loss_halts_off``: only an exact ``True`` on exactly the paper profile."""
    assert held_keep_trying_on(cfg) is want


# ============================================================ the wiring (the second lock)
class _Quotes:
    def __init__(self):
        self.flag = None

    def set_held_keep_trying(self, on):
        self.flag = on


def test_the_wiring_switched_a_prod_reader_on():
    """``apply_held_keep_trying`` is a second lock behind the pin: it turns the reader's flag on only
    for an exact ``True`` on exactly the paper profile, in a process that is not a reporting one."""
    for cfg, read_only, want in (
            ({KEY: True, "profile": "paper"}, False, True),
            ({KEY: True, "profile": "prod"}, False, False),
            ({KEY: True, "profile": "paper"}, True, False),
            ({KEY: False, "profile": "paper"}, False, False),
            ({KEY: 1, "profile": "paper"}, False, False),
            ({KEY: True}, False, False)):
        q = _Quotes()
        assert apply_held_keep_trying(cfg, q, read_only=read_only) is want, (cfg, read_only)
        assert q.flag is want, (cfg, read_only)
    assert apply_held_keep_trying({KEY: True, "profile": "paper"}, None, read_only=False) is False
    assert apply_held_keep_trying({KEY: True, "profile": "paper"}, object(), read_only=False) is False


def test_a_prod_reader_kept_trying_through_a_timeout_pause():
    """With a REAL reader: the prod profile leaves it off, so a timeout pause shuts the idle-gap read
    as before; the paper profile sends through it."""
    for profile, sends in (("prod", 0), ("paper", 1)):
        clock = _Clock(t=100.0)
        api = _Api(clock, lambda n, c: None)
        q = _reader(api, clock)
        apply_held_keep_trying({KEY: True, "profile": profile}, q, read_only=False)
        _three_timeouts(q)
        clock.t += 5.0
        q.watch_snapshot(_symbols(1))
        assert len(api.times) == sends, profile
        # and a 429 holds the read for the whole 900 s on prod and 60 s on paper
        q2 = _reader(_Api(clock, lambda n, c: None), clock)
        apply_held_keep_trying({KEY: True, "profile": profile}, q2, read_only=False)
        from tests.test_the_open_time_breaker import _rate_limited
        _scan_fail(q2, _rate_limited())
        clock.t += 61.0
        assert (q2.held_hold_reason() is None) == (profile == "paper"), profile


# ============================================================ the boot line
def _say(cfg, **kw):
    kw.setdefault("applied", True)
    kw.setdefault("read_only", False)
    kw.setdefault("quotes_present", True)
    return report_held_keep_trying(cfg, dict(cfg), {}, {}, **kw)


def test_the_boot_never_reported_held_read_keep_trying(caplog):
    cfg = {**load_config(env={}), "held_read_mode": "act"}
    with caplog.at_level(logging.INFO, logger="tbot.ops.held_keep_trying"):
        line = _say(cfg)
    assert line.startswith("held_read_keep_trying ON"), line
    for part in ("60 s", "120", "300", "900", "401 or 403", "request in flight", "Rollback: set "
                 "held_read_keep_trying to false", f"{KEY}=True [default]", "NOT claimed",
                 "one thread"):
        assert part in line, (part, line)
    assert [r.getMessage() for r in caplog.records] == [line]
    assert not line.startswith("held read:") and "breaker" not in line.lower()


def test_the_boot_line_named_the_reason_when_off():
    cfg = load_config(env={})
    cases = [
        ({KEY: False}, {"applied": False}, "held_read_keep_trying is not true"),
        ({"profile": "prod", KEY: False}, {"applied": False}, "prod profile"),
        ({"profile": "papr"}, {"applied": False}, "not the paper profile"),
        ({}, {"read_only": True, "applied": False}, "reporting process"),
        ({}, {"quotes_present": False, "applied": False}, "no Webull data reader"),
    ]
    for over, kw, expect in cases:
        line = _say({**cfg, **over}, **kw)
        assert line.startswith("held_read_keep_trying OFF ("), (over, kw, line)
        assert expect in line, (over, kw, line)
        assert "as in row 19" in line and "To start it, set held_read_keep_trying to true" in line


def test_the_boot_line_said_a_prod_pin_was_obeyed():
    prod = {**load_config(env=dict(PROD))}
    built_in = {**prod, KEY: True}
    line = report_held_keep_trying(prod, built_in, {}, {}, applied=False, read_only=False,
                                   quotes_present=True)
    assert "asked True, held to False by the prod profile" in line, line


def test_the_boot_report_raised():
    assert report_held_keep_trying(None, None, None, None, applied=True,  # type: ignore[arg-type]
                                   read_only=False, quotes_present=True) == ""
