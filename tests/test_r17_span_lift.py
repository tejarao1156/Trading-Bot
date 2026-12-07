"""R17-SPAN-LIFT (plan item L1, Mon 7 Dec 2026): the spanning half of R17 is lifted for a buy-only, real-tier ``long_term`` intent that passed the F2 gate, on
a paper profile, while the same-day sale is on and ``earnings_blackout_mode`` is ``same_day``.

The mistake it guards: R17's spanning half refused any contract whose expiry is on or after the next Tesla earnings date, and ``long_term``'s normal 28-day
pick spans the report from Tue 29 Dec 2026 to Fri 22 Jan (17 sessions, from the exchange calendar). He asked for no blocking (Sun 6 Dec 2026, 19:32:13 ET and 19:33:01 ET). What must
NOT change: the 14:00 ET cut-off of the report day, the deliveries and FOMC windows, the blind-calendar refusal, every other strategy, every prod profile.

The report date is read from the calendar at call time, never typed (the January edit replaces the Tesla guess in place). Every test is named after the mistake
it prevents; each fails with that mistake put back.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import logging
import os
import pathlib

import pytest

from tbot.config import (
    DEFAULTS,
    LONG_TERM_PINNED,
    PROD_PINNED,
    R17_PINNED,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.data import events as ev
from tbot.data.events import earnings_coverage, is_in_event_window, r17_span_lift_on
from tbot.risk.order import Side
from tbot.risk.rules import RuleContext, r17_no_premium_across_earnings
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.storage.config_table import BOUNDS, FORMATS, NEVER_SHARED, validate_overlay
from tests._r17_span_lift_support import (
    KEY,
    at,
    report_after,
    report_day,
    short_expiry,
    spanning_expiry,
)
from tests.test_risk_rules import account, quote, single_leg

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
PROD = {"TBOT_PROFILE": "prod"}
REAL_MONEY = ({"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"}, {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"},
              {"TBOT_PROFILE": "production"}, dict(PROD))
DEC29, DEC30 = at(2026, 12, 29, 10), at(2026, 12, 30, 10)


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def _paper(**extra) -> dict:
    return {**load_config(env={}), **extra}


def _r17(now: dt.datetime, expiry: dt.date, *, lifted: bool, config: dict | None = None):
    """The real R17 on one buy of a call expiring ``expiry`` at ``now``; ``lifted`` is the flag the engine alone may set."""
    intent = single_leg(quote=quote(expiry=expiry), submitted_at=now)
    ctx = RuleContext(account=account(), config=config if config is not None else _paper(), now=now, asof=now.date(), r17_span_lifted=lifted)
    return r17_no_premium_across_earnings(intent, ctx)


# ------------------------------------------------------------------------------------------------------ the rule
def test_a_contract_that_lives_through_the_report_was_refused_for_his_rule():
    """The first binding day is Tue 29 Dec 2026 (a 31-day pick, Fri after the report, is what the picker takes when no 22 Jan contract survives): refused today
    ("lives through"), allowed with the flag. The words name the report and its date."""
    for now in (DEC29, DEC30):
        expiry = spanning_expiry(now)
        before = _r17(now, expiry, lifted=False)
        assert not before.passed and "lives through" in before.detail, before
        after = _r17(now, expiry, lifted=True)
        assert after.passed and after.rule == "R17", after
        name, day = report_after(now).name, report_day(now)
        assert name in after.detail and f"{day}" in after.detail, after.detail


def test_the_lifted_verdict_used_the_refusal_words():
    """A counter of spanning refusals reads the phrase "lives through"; the pass must not carry it."""
    after = _r17(DEC30, spanning_expiry(DEC30), lifted=True)
    assert after.passed and "lives through" not in after.detail and "premium held across" not in after.detail, after.detail
    assert "same-day" in after.detail and KEY in after.detail, after.detail


def test_the_lift_changed_a_verdict_that_did_not_span():
    """A contract that ends before the report is judged exactly as before whatever the flag says (plain ok, no words)."""
    expiry = short_expiry(DEC30)
    assert expiry < report_day(DEC30)
    assert _r17(DEC30, expiry, lifted=True) == _r17(DEC30, expiry, lifted=False)
    assert _r17(DEC30, expiry, lifted=False).passed and _r17(DEC30, expiry, lifted=False).detail == ""


def test_the_spanning_lift_removed_the_report_day_cutoff():
    """On the report's own day, from 14:00 ET until the report, no new position, flag or no flag, with the cut-off's own words."""
    day = report_day(DEC30)
    expiry = spanning_expiry(DEC30)
    for hh, mm in ((14, 0), (15, 0), (15, 59)):
        now = at(day.year, day.month, day.day, hh, mm)
        for lifted in (False, True):
            verdict = _r17(now, expiry, lifted=lifted)
            assert not verdict.passed and "no new position after 14:00 ET" in verdict.detail, (hh, mm, lifted, verdict)


def test_the_spanning_lift_removed_the_deliveries_window():
    """A deliveries release keeps its intraday window: refused with the blackout words, flag or no flag."""
    rows = [e for e in ev.TSLA_SCHEDULE if e.kind == "deliveries" and e.when > DEC30]
    seen = 0
    for row in rows:
        now = row.when + dt.timedelta(minutes=5)
        window = is_in_event_window(now, deliveries_intraday=True, earnings_mode="same_day")
        if window is None or window.kind != "deliveries":
            continue
        seen += 1
        for lifted in (False, True):
            verdict = _r17(now, spanning_expiry(DEC30), lifted=lifted)
            assert not verdict.passed and "inside the blackout" in verdict.detail, (row.name, lifted, verdict)
        if seen >= 2:
            break
    assert seen >= 1, "the calendar holds no deliveries window to test"


def test_the_spanning_lift_removed_the_fomc_window():
    """An FOMC release keeps its 13:30 to 15:30 ET window: refused with the macro words, flag or no flag."""
    rows = [e for e in ev.MACRO_SCHEDULE if "FOMC" in e.name and e.when > DEC30]
    assert rows
    seen = 0
    for row in rows:
        now = row.when - dt.timedelta(minutes=10)
        window = is_in_event_window(now, deliveries_intraday=True, earnings_mode="same_day")
        if window is None or window.kind != "macro":
            continue
        seen += 1
        for lifted in (False, True):
            verdict = _r17(now, spanning_expiry(DEC30), lifted=lifted)
            assert not verdict.passed and "macro" in verdict.detail, (row.name, lifted, verdict)
        if seen >= 2:
            break
    assert seen >= 1


def test_the_spanning_lift_hid_a_blind_calendar(monkeypatch):
    """With the report row still an unconfirmed guess, the first session after it has no calendar: every new position is refused, flag or no flag."""
    row = report_after(DEC30)
    guess = [dataclasses.replace(e, confirmed=False) if e is row else e for e in ev.TSLA_SCHEDULE]
    monkeypatch.setattr(ev, "TSLA_SCHEDULE", guess)
    day = report_day(DEC30) + dt.timedelta(days=3)
    while not ev.is_trading_day(day) or day.weekday() >= 5:
        day += dt.timedelta(days=1)
    now = at(day.year, day.month, day.day, 10)
    assert not earnings_coverage(now, quiet=True).covered
    for lifted in (False, True):
        verdict = _r17(now, day + dt.timedelta(days=40), lifted=lifted)
        assert not verdict.passed and "the earnings calendar cannot answer" in verdict.detail, (lifted, verdict)


def test_the_lift_survived_a_full_blackout_config():
    """The rule itself keeps the full blackout when the mode is not `same_day`, even if a flag reached it (a second lock behind the reader)."""
    for config in (_paper(earnings_blackout_mode="full"), load_config(env=dict(PROD))):
        verdict = _r17(DEC30, spanning_expiry(DEC30), lifted=True, config=config)
        assert not verdict.passed, (config["profile"], config["earnings_blackout_mode"], verdict)


# ------------------------------------------------------------------------------------------------------ the reader
@pytest.mark.parametrize("asked", [1, 1.0, "true", "True", "on", None, "", 0, "false"])
def test_a_non_bool_lift_value_read_as_on(asked):
    assert r17_span_lift_on(_paper(**{KEY: asked})) is False, asked


def test_the_reader_needs_every_condition():
    assert r17_span_lift_on(_paper()) is True
    assert r17_span_lift_on(_paper(**{KEY: False})) is False
    assert r17_span_lift_on(_paper(long_term_same_day_only=False)) is False, "the overnight rollback must bring the block back"
    assert r17_span_lift_on(_paper(long_term_same_day_only=1)) is False
    assert r17_span_lift_on(_paper(earnings_blackout_mode="full")) is False, "the full-blackout rollback must bring the block back"
    assert r17_span_lift_on(_paper(profile="prod")) is False
    assert r17_span_lift_on(_paper(profile=None)) is False
    assert r17_span_lift_on({k: v for k, v in _paper().items() if k != "profile"}) is False
    assert r17_span_lift_on(None) is False and r17_span_lift_on({}) is False


def test_the_reader_leaned_on_the_mode_readers_profile_check(monkeypatch):
    """The reader has its own profile lock: with the mode reader patched to say ``same_day`` (as if it had lost its own profile check), a prod profile, a missing
    profile and a mistyped one still read no lift."""
    from tbot.data import events

    monkeypatch.setattr(events, "earnings_blackout_mode", lambda config: "same_day")
    assert r17_span_lift_on(_paper()) is True
    for profile in ("prod", "live", "PAPER", " paper", None, 1):
        assert r17_span_lift_on(_paper(profile=profile)) is False, profile


def test_the_spanning_lift_reached_a_prod_profile():
    """Every door: the key is False on a prod profile and on real-money credentials, whatever a row, a line or the pin dictionary of another switch says."""
    assert enforce_profile({**_paper(), KEY: True}, dict(PROD))[KEY] is False
    for env in REAL_MONEY:
        cfg = load_config(env=env)
        assert cfg[KEY] is False and r17_span_lift_on(cfg) is False, env
        assert load_config(env={**env, "TBOT_LONG_TERM_R17_SPAN_LIFT": "true"})[KEY] is False, env
    for asked in (True, "true", 1, 1.0, "on", None, "", 0, 0.0):
        assert enforce_profile({**_paper(), KEY: asked}, dict(PROD))[KEY] is False, asked
    cfg = load_config(env=dict(PROD))
    assert cfg["earnings_blackout_mode"] == R17_PINNED["earnings_blackout_mode"] == "full"


def test_a_paper_profile_left_the_lift_row_alone():
    paper = _paper()
    assert enforce_profile({**paper, KEY: False}, {})[KEY] is False
    assert enforce_profile({**paper, KEY: True}, {})[KEY] is True
    assert load_config(env={"TBOT_LONG_TERM_R17_SPAN_LIFT": "false"})[KEY] is False
    assert load_config(env={"TBOT_LONG_TERM_R17_SPAN_LIFT": "true"})[KEY] is True


def test_a_frozen_config_from_before_the_lift_raised_on_the_missing_key(caplog):
    """A rule registered before this key existed froze every DEFAULTS key of that day: the key is missing, and a frozen configuration RAISES on a missing key.
    The reader asks with `in` first and reads OFF."""
    old = {k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED and k != KEY}
    frozen = FrozenConfig(old)
    assert KEY not in frozen
    with caplog.at_level(logging.ERROR):
        assert r17_span_lift_on(frozen) is False
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], "a missing key was read with `.get` and the raise was swallowed and logged"
    full = {k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED}
    assert r17_span_lift_on(FrozenConfig({**full, "profile": "paper"})) is True


# ------------------------------------------------------------------------------------------------------ the key
def test_the_lift_ships_on_for_paper_and_off_for_prod_in_the_pin():
    from tbot import config as c

    assert DEFAULTS[KEY] is True and load_config(env={})[KEY] is True
    assert c.LONG_TERM_R17_SPAN_LIFT_PINNED == {KEY: False}
    assert c.LONG_TERM_R17_SPAN_LIFT_ROLLBACK == {KEY: False}
    assert KEY not in PROD_PINNED and KEY not in LONG_TERM_PINNED
    assert KEY not in BOUNDS and KEY not in FORMATS and KEY not in NEVER_SHARED
    assert ev.R17_SPAN_LIFT_KEY == KEY, "the reader spells the key a second time and the two drifted"
    assert {"LONG_TERM_R17_SPAN_LIFT_PINNED", "LONG_TERM_R17_SPAN_LIFT_ROLLBACK"} <= set(c.__all__)


def test_the_lift_rollback_row_was_deleted_by_a_bare_apply():
    """The built-in default (True) IS the paper decision, so a bare `config_sync --apply` would delete the False row and re-seed True under the rollback."""
    assert KEY in standing_rollback_rows(DEFAULTS, {KEY: False})


@pytest.mark.parametrize("row", [0, "false", None, True])
def test_a_row_that_is_not_the_lift_rollback_value_fooled_the_rollback_check(row):
    assert KEY not in standing_rollback_rows(DEFAULTS, {KEY: row})


def test_the_settings_table_accepted_a_lift_row_the_reader_could_not_use():
    config = load_config(env={})
    for good in (True, False):
        accepted, complaints = validate_overlay({KEY: good}, dict(config))
        assert accepted == {KEY: good} and not complaints, (good, complaints)
    for bad in ("false", 0, 1, None, 0.5):
        accepted, _ = validate_overlay({KEY: bad}, dict(config))
        assert KEY not in accepted, bad


def test_the_lift_was_a_new_key_with_a_second_unlisted_dial():
    """One key only: no lead, no list of days, no second switch for the same rule."""
    assert [k for k in DEFAULTS if "r17" in k.lower()] == [KEY]


# ------------------------------------------------------------------------------------------------------ the producer
def _setters() -> list[tuple[str, str]]:
    """Every place in ``src`` that passes or assigns ``r17_span_lifted``, with the function it sits in."""
    found = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        for node in ast.walk(tree):
            hit = (isinstance(node, ast.keyword) and node.arg == "r17_span_lifted") or (
                isinstance(node, ast.Attribute) and node.attr == "r17_span_lifted" and isinstance(node.ctx, ast.Store))
            if not hit:
                continue
            up = node
            while up in parents and not isinstance(up, ast.FunctionDef):
                up = parents[up]
            found.append((str(path.relative_to(SRC)), up.name if isinstance(up, ast.FunctionDef) else "<module>"))
    return found


def test_a_rule_context_producer_other_than_the_engine_set_the_lift():
    """One producer: `Engine._rule_context`. The Strategy Lab, the older exit replay, the nightly rule loop's replay and every hand-built context keep the
    default False (the replay cannot see the F2 record and its gate table says it keeps the block)."""
    assert _setters() == [("engine.py", "_rule_context")], _setters()
    assert RuleContext.__dataclass_fields__["r17_span_lifted"].default is False


def test_the_rule_loop_replay_lifted_the_block_it_cannot_see_the_record_for():
    from tbot.shadow_learning.rules.interpret import GATE_TABLES

    rows = [g for g in GATE_TABLES["long_term"] if "R17" in g.gate and "lift" in g.gate]
    assert len(rows) == 1 and rows[0].status == "dropped", rows
    assert "F2" in rows[0].note and KEY in rows[0].note


# ------------------------------------------------------------------------------------------------------ the walk
def _trading_minutes():
    day = dt.date(2026, 12, 21)
    while day <= dt.date(2027, 4, 30):
        if ev.is_trading_day(day):
            for hh, mm in ((9, 30), (10, 0), (11, 30), (13, 0), (13, 45), (14, 0), (15, 0), (15, 40)):
                yield at(day.year, day.month, day.day, hh, mm)
        day += dt.timedelta(days=1)


def test_the_differential_walk_changed_a_verdict_outside_the_lift():
    """Every trading day from 21 Dec 2026 to 30 Apr 2027 at eight times of day, expiries 14 to 90 days out, a paper and a prod configuration, the flag off and
    on: the only verdicts that differ are a PAPER `same_day` spanning refusal that became the lifted pass. Prod never differs (the rule's own mode check)."""
    paper, prod = _paper(), load_config(env=dict(PROD))
    differing = 0
    for now in _trading_minutes():
        for dte in (14, 21, 28, 31, 35, 45, 60, 90):
            expiry = now.date() + dt.timedelta(days=dte)
            for name, cfg in (("paper", paper), ("prod", prod)):
                off, on = _r17(now, expiry, lifted=False, config=cfg), _r17(now, expiry, lifted=True, config=cfg)
                if off == on:
                    continue
                differing += 1
                assert name == "paper", (now, expiry, name)
                assert not off.passed and "lives through" in off.detail, (now, expiry, off)
                assert on.passed and "lives through" not in on.detail and KEY in on.detail, (now, expiry, on)
    assert differing > 100, "the walk never reached the spanning half"


def test_the_first_binding_day_of_the_lift_was_the_wrong_day():
    """Wed 23 Dec to Mon 28 Dec: a Friday contract before the report is not touched; Tue 29 Dec: the Friday after it is refused today and lifted."""
    day = report_day(DEC29)
    assert _r17(at(2026, 12, 28, 10), spanning_expiry(DEC29) - dt.timedelta(days=7), lifted=False).passed
    assert not _r17(DEC29, day, lifted=False).passed and _r17(DEC29, day, lifted=True).passed


def test_a_sell_leg_or_a_shadow_tier_row_kept_the_block_through_the_rule(monkeypatch):
    """The rule never reads a leg's side: the engine's predicate decides (tested through the engine). This guards the other direction: a SELL intent
    with the flag set is judged by the same spanning half (the engine never sets it for one)."""
    intent = single_leg(quote=quote(expiry=spanning_expiry(DEC30)), submitted_at=DEC30)
    sell = dataclasses.replace(intent, legs=[dataclasses.replace(intent.legs[0], side=Side.SELL)])
    ctx = RuleContext(account=account(), config=_paper(), now=DEC30, asof=DEC30.date(), r17_span_lifted=False)
    assert not r17_no_premium_across_earnings(sell, ctx).passed


def _blind_in_a_fresh_patch():
    with pytest.MonkeyPatch.context() as mp:
        test_the_spanning_lift_hid_a_blind_calendar(mp)


def test_the_january_edit_turned_a_lift_test_red():
    """Plant the in-place January edit (the Tesla row confirmed) and run the report-date tests of this file: none may go red (the dates are read from the
    calendar, never typed)."""
    from tests.test_the_tesla_calendar_past_28_jan_2027 import _failures, _the_january_edit_planted

    mine = [(name, fn) for name, fn in (
        ("rule", test_a_contract_that_lives_through_the_report_was_refused_for_his_rule),
        ("words", test_the_lifted_verdict_used_the_refusal_words),
        ("cutoff", test_the_spanning_lift_removed_the_report_day_cutoff),
        ("blind", _blind_in_a_fresh_patch),
        ("nospan", test_the_lift_changed_a_verdict_that_did_not_span),
    )]
    with _the_january_edit_planted():
        failed = _failures(mine)
    assert not failed, f"the January edit turns these red: {failed}"


def test_the_lift_logged_an_error_for_a_reader_it_never_builds(caplog):
    """A well-formed read writes nothing at ERROR (the reader is called every candidate of every cycle)."""
    with caplog.at_level(logging.ERROR):
        for cfg in (_paper(), _paper(**{KEY: False}), load_config(env=dict(PROD)), {}, None):
            r17_span_lift_on(cfg)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
