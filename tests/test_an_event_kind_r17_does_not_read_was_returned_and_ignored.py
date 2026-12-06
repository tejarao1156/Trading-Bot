"""W3-CAL C3-3 (F-R7): an event kind R17 does not read is a build failure.

``is_in_event_window`` returns the first scheduled event whose window holds ``now``, of ANY kind.
R17 then branches on the kind: ``earnings`` and ``deliveries`` refuse inside their window,
``macro`` refuses inside its release window, and every other kind falls through to the coverage
check and is IGNORED. So a ``corporate_action`` row (the possible Tesla-SpaceX merger) or a
``product`` row added to a schedule would be returned by the window function and then refuse
nothing, with every test still green. The wave-3 brief
(``docs/audit/research/calendar-refresh-2026-11-21.md`` section 2) found that fact; the merger has
no public date, so no corporate-action rule is built and this test is only the guard.

This is inert: no source file changes. It reads, with ``ast``, the kinds R17 compares in
``src/tbot/risk/rules.py`` (the strings come from the producing code, not from this file) and the
kinds that exist in every schedule ``is_in_event_window`` reads (also found from its own body), and
fails the build when a shipped row has a kind R17 does not read.

The limit, said plainly: this makes silence impossible at BUILD time, for shipped rows. A row
built at run time, or a later change to ``is_in_event_window`` that reads a schedule this test does
not find, is still ignored. Reporting it at run time would need a log line or a verdict note in
``is_in_event_window`` or in R17, a risk-rule file (review and a verifier): not built.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import pathlib

import pytest

from tbot.data import events as events_module
from tbot.data.events import ScheduledEvent, is_in_event_window
from tbot.market_calendar import ET
from tbot.risk.rules import r17_no_premium_across_earnings
from tests.test_risk_rules import ctx, quote, single_leg

ROOT = pathlib.Path(__file__).resolve().parents[1]
RULES = ROOT / "src" / "tbot" / "risk" / "rules.py"
EVENTS = ROOT / "src" / "tbot" / "data" / "events.py"
R17 = "r17_no_premium_across_earnings"
WINDOW_FN = "is_in_event_window"


def _function(source: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    found = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(found) == 1, f"{name} appears {len(found)} times"
    return found[0]


def kinds_a_rule_reads(source: str, rule: str = R17) -> set[str]:
    """The event kinds the named function compares ``.kind`` against: ``event.kind == "macro"``,
    ``event.kind in ("earnings", "deliveries")``, in either order. Read from the parse tree."""
    kinds: set[str] = set()
    for node in ast.walk(_function(source, rule)):
        if not isinstance(node, ast.Compare):
            continue
        sides = [node.left, *node.comparators]
        if not any(isinstance(s, ast.Attribute) and s.attr == "kind" for s in sides):
            continue
        for side in sides:
            for const in ast.walk(side):
                if isinstance(const, ast.Constant) and isinstance(const.value, str):
                    kinds.add(const.value)
    return kinds


def schedules_the_window_function_reads(source: str, module=events_module) -> dict[str, list]:
    """Every module-level list of ``ScheduledEvent`` that the window function's own body names,
    found from its AST (today ``TSLA_SCHEDULE`` and ``MACRO_SCHEDULE``)."""
    out: dict[str, list] = {}
    for node in ast.walk(_function(source, WINDOW_FN)):
        if isinstance(node, ast.Name):
            value = getattr(module, node.id, None)
            if isinstance(value, list) and value \
                    and all(isinstance(e, ScheduledEvent) for e in value):
                out[node.id] = value
    return out


def shipped_kinds(source: str, module=events_module) -> dict[str, set[str]]:
    """The kind of every shipped row, by the schedule it is in."""
    return {name: {e.kind for e in rows}
            for name, rows in schedules_the_window_function_reads(source, module).items()}


def kinds_without_a_branch(rules_source: str, events_source: str, module=events_module) -> dict:
    """The shipped kinds R17 does not read, by schedule. Empty means the guard passes."""
    read = kinds_a_rule_reads(rules_source)
    return {name: sorted(kinds - read)
            for name, kinds in shipped_kinds(events_source, module).items() if kinds - read}


RULES_SOURCE = RULES.read_text(encoding="utf-8")
EVENTS_SOURCE = EVENTS.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------- the guard
def test_a_new_event_kind_was_added_to_a_schedule_with_no_r17_branch():
    """THE GUARD. Every kind in a shipped schedule is a kind R17 reads."""
    schedules = schedules_the_window_function_reads(EVENTS_SOURCE)
    assert {"TSLA_SCHEDULE", "MACRO_SCHEDULE"} <= set(schedules), (
        f"the window function reads {sorted(schedules)}: a schedule moved and this guard found "
        f"no rows to check")
    read = kinds_a_rule_reads(RULES_SOURCE)
    assert read, "no kind found in R17: the rule was refactored and this guard reads nothing"
    unread = kinds_without_a_branch(RULES_SOURCE, EVENTS_SOURCE)
    assert not unread, (
        f"a shipped event row has a kind R17 does not read ({unread}; R17 reads {sorted(read)}). "
        f"is_in_event_window returns such a row and R17 then refuses nothing for it. Add the "
        f"branch to R17 (a risk-rule change: review and a verifier) before shipping the row")


def test_the_r17_kinds_were_typed_into_the_guard():
    """The kinds R17 reads come out of the rule's own source. Shown by changing that source:
    adding a branch adds the kind, removing one removes it, and a shipped kind whose branch is
    removed fails the guard. (A guard with the three kinds typed into it would pass all three
    of these for the wrong reason.)"""
    base = kinds_a_rule_reads(RULES_SOURCE)
    assert {"earnings", "deliveries", "macro"} <= base, base

    with_new_branch = RULES_SOURCE.replace(
        '    if event is not None and event.kind == "macro":',
        '    if event is not None and event.kind == "corporate_action":\n'
        '        return Verdict.fail("R17", "synthetic")\n'
        '    if event is not None and event.kind == "macro":', 1)
    assert with_new_branch != RULES_SOURCE, "the macro branch of R17 moved; update this test"
    assert kinds_a_rule_reads(with_new_branch) == base | {"corporate_action"}

    without_macro = RULES_SOURCE.replace(
        '    if event is not None and event.kind == "macro":',
        '    if event is not None and event.kind == "macro_removed_by_the_test":', 1)
    assert without_macro != RULES_SOURCE
    assert "macro" not in kinds_a_rule_reads(without_macro)
    assert kinds_without_a_branch(without_macro, EVENTS_SOURCE) == {
        "MACRO_SCHEDULE": ["macro"]}, kinds_without_a_branch(without_macro, EVENTS_SOURCE)

    # `==` against a constant on the left, and a set or a list of kinds, are read too.
    synthetic = (
        "def r17_no_premium_across_earnings(intent, ctx):\n"
        "    if 'product' == event.kind or event.kind in ['merger', 'split']:\n"
        "        return 1\n"
        "    return event.confirmed in ('yes', 'no')\n")
    assert kinds_a_rule_reads(synthetic) == {"product", "merger", "split"}


def test_the_guard_finds_the_schedules_from_the_window_functions_own_body():
    """The schedules are not named in this file. A schedule added to the window function's default
    is read; one that is not a list of events is not."""
    found = schedules_the_window_function_reads(EVENTS_SOURCE)
    assert found["TSLA_SCHEDULE"] is events_module.TSLA_SCHEDULE
    assert found["MACRO_SCHEDULE"] is events_module.MACRO_SCHEDULE

    fake = type("fake", (), {})()
    fake.A = [ScheduledEvent("a", dt.datetime(2027, 1, 1, tzinfo=ET), "product", source="t")]
    fake.B = [1, 2, 3]
    source = ("def is_in_event_window(now, schedule=None):\n"
              "    schedule = (A + B) if schedule is None else schedule\n"
              "    return None\n")
    assert schedules_the_window_function_reads(source, fake) == {"A": fake.A}
    assert kinds_without_a_branch(RULES_SOURCE, source, fake) == {"A": ["product"]}


# ------------------------------------------------------- the gap, pinned and not hidden
def test_an_event_kind_r17_does_not_read_was_returned_and_ignored():
    """The fact the guard exists for, on a calendar built here. A row of an unread kind inside its
    window is RETURNED by ``is_in_event_window``, and R17 then lets a position through that the
    same window would have refused had the row been an earnings row. The shipped schedules hold no
    such row (the guard above); a run-time row would be silent. If R17 gains a branch for the
    kind, this test goes red and says to move the kind into the guard's expectation."""
    now = dt.datetime(2027, 3, 3, 10, 0, tzinfo=ET)
    odd = ScheduledEvent("synthetic corporate action", now + dt.timedelta(days=1),
                         "corporate_action", source="test fixture", confirmed=True,
                         blackout_days_before=2)
    assert odd.kind not in kinds_a_rule_reads(RULES_SOURCE)
    assert is_in_event_window(now, schedule=[odd]) is odd, "the window function returned it"

    far = dt.datetime(2027, 6, 30, 16, 5, tzinfo=ET)
    covered = ScheduledEvent("synthetic earnings", far, "earnings", source="test fixture",
                             confirmed=True, blackout_days_before=3)
    intent = single_leg(quote=quote(expiry=dt.date(2027, 3, 5)), submitted_at=now)
    context = ctx(now=now, asof=now.date(),
                  config={**ctx().config, "earnings_blackout_mode": "full"})
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(events_module, "TSLA_SCHEDULE", [covered, odd])
        ignored = r17_no_premium_across_earnings(intent, context)
        # Control: the SAME row as an earnings row refuses, so the window is what is being ignored.
        as_earnings = dataclasses.replace(odd, kind="earnings")
        mp.setattr(events_module, "TSLA_SCHEDULE", [covered, as_earnings])
        refused = r17_no_premium_across_earnings(intent, context)
    assert ignored.passed, f"R17 refused for an unread kind: {ignored.detail}"
    assert not refused.passed and "inside the blackout" in refused.detail, refused.detail
