"""R17-SAME-DAY (19 Oct 2026): R17's earnings blackout, opened for same-day trades on paper.

The operator, 19 Oct 2026 (Tesla reports Wed 21 Oct after the close; the blackout covered
Sun 18 Oct 16:05 to Thu 22 Oct 16:05): "Open R17 on paper, same-day only". The option text he
chose: "Paper only (prod stays blocked). New trades allowed Tue and Wed until 14:00 and Thu; every
position closes by 15:40 the same day, so nothing is held through Wednesday's report."

This file holds the RULE: what R17 allows and refuses in each mode, and that every reader of the
event window agrees with it. The configuration doors are in ``test_r17_same_day_config.py`` and
the proof that nothing is held through the report is in ``test_r17_same_day_nothing_held.py``.

Every test is named after the mistake it guards and was proved red by reinstating that mistake
(``docs/r17-same-day.md`` has the table).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

import tbot
from tbot.config import load_config
from tbot.data import events as ev
from tbot.data.events import (
    MACRO_SCHEDULE,
    TSLA_SCHEDULE,
    ScheduledEvent,
    earnings_blackout_mode,
    is_in_event_window,
    same_day_cutoff,
)
from tbot.market_calendar import ET
from tbot.risk.rules import RuleContext, r17_no_premium_across_earnings
from tests.test_risk_rules import account, quote, single_leg

SRC = Path(__file__).resolve().parents[1] / "src"
PROD = {"TBOT_PROFILE": "prod"}

REPORT = next(e for e in TSLA_SCHEDULE if e.name == "Q3 2026 earnings")   # Wed 21 Oct 16:05 ET
TUE = dt.datetime(2026, 10, 20, 10, 0, tzinfo=ET)
WED_MORNING = dt.datetime(2026, 10, 21, 10, 0, tzinfo=ET)
THU = dt.datetime(2026, 10, 22, 10, 0, tzinfo=ET)
# A contract that lives through the report: the only kind there is while 0DTE is R18's.
AFTER_REPORT = dt.date(2026, 10, 23)


def paper(mode: str | None = None) -> dict:
    cfg = load_config(env={})
    if mode is not None:
        cfg = cfg | {"earnings_blackout_mode": mode}
    return cfg


def r17(now: dt.datetime, *, config: dict | None = None, expiry: dt.date = AFTER_REPORT):
    ctx = RuleContext(account=account(), config=paper() if config is None else config,
                      now=now, asof=now.astimezone(ET).date())
    return r17_no_premium_across_earnings(single_leg(quote=quote(expiry=expiry)), ctx)


def test_the_code_under_test_is_this_checkout():
    """pytest's ``pythonpath`` puts this worktree's ``src`` first; the venv's editable install
    points at another checkout, so say which one answered."""
    print("tbot.__file__ =", tbot.__file__)
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve()), tbot.__file__


def test_the_fixture_is_the_report_the_operator_named():
    """Tesla reports Wed 21 Oct 16:05 ET, after the close; the window is Sun 18 to Thu 22 16:05."""
    assert REPORT.kind == "earnings" and REPORT.confirmed
    assert REPORT.when == dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET)
    assert REPORT.window() == (dt.datetime(2026, 10, 18, 16, 5, tzinfo=ET),
                               dt.datetime(2026, 10, 22, 16, 5, tzinfo=ET))
    assert TUE.weekday() == 1 and WED_MORNING.weekday() == 2 and THU.weekday() == 3


# ------------------------------------------------------------------------ the allowance
def test_the_earnings_window_refused_a_tuesday_entry_that_the_flatten_closes_the_same_day():
    """Tuesday is inside the blackout. In same-day mode a lot opened then is flat by 15:30."""
    verdict = r17(TUE)
    assert verdict.passed, verdict.detail
    assert r17(TUE, config=paper("full")).passed is False, "full mode is today's R17"


def test_the_earnings_window_refused_a_thursday_entry_after_the_report():
    verdict = r17(THU)
    assert verdict.passed, verdict.detail
    assert r17(THU, config=paper("full")).passed is False


def test_the_earnings_window_refused_a_wednesday_morning_entry():
    verdict = r17(WED_MORNING)
    assert verdict.passed, verdict.detail
    assert r17(WED_MORNING, config=paper("full")).passed is False


def test_the_report_day_cutoff_was_not_at_14_00_sharp():
    """13:59:59 is allowed; 14:00:00 and 14:05 are refused; so is every minute up to the report."""
    day = dt.datetime(2026, 10, 21, tzinfo=ET)
    allowed = [day.replace(hour=13, minute=59, second=59), day.replace(hour=13, minute=59),
               day.replace(hour=9, minute=31)]
    refused = [day.replace(hour=14), day.replace(hour=14, minute=5), day.replace(hour=15, minute=39),
               day.replace(hour=16), REPORT.when]
    for at in allowed:
        assert r17(at).passed, f"{at:%H:%M:%S} was refused: {r17(at).detail}"
    for at in refused:
        verdict = r17(at)
        assert not verdict.passed, f"{at:%H:%M:%S} was allowed"
        assert "14:00 ET" in verdict.detail


def test_the_cutoff_was_read_on_the_utc_clock():
    """14:00 EDT is 18:00 UTC. The market's clock decides, not the host's."""
    before = dt.datetime(2026, 10, 21, 17, 59, 59, tzinfo=dt.UTC)
    at = dt.datetime(2026, 10, 21, 18, 0, 0, tzinfo=dt.UTC)
    assert r17(before).passed
    assert not r17(at).passed
    # a stamp in another zone for the same instant gives the same answer
    plus_two = dt.timezone(dt.timedelta(hours=2))
    assert r17(before.astimezone(plus_two)).passed
    assert not r17(at.astimezone(plus_two)).passed


def test_the_cutoff_reason_did_not_say_why_the_entry_was_refused():
    """The operator reads the refusal log: it names the cut-off, the event and the mode."""
    verdict = r17(dt.datetime(2026, 10, 21, 14, 0, tzinfo=ET))
    assert not verdict.passed and verdict.rule == "R17"
    assert verdict.detail == (
        "no new position after 14:00 ET on the day of Q3 2026 earnings "
        "(same-day mode; nothing is held through the report)")
    assert "measured -11%" not in verdict.detail, "the full-mode sentence is for full mode"
    full = r17(dt.datetime(2026, 10, 21, 14, 0, tzinfo=ET), config=paper("full"))
    assert "inside the blackout for Q3 2026 earnings" in full.detail


# ------------------------------------------------------------------ the spanning half
def test_the_window_opened_but_the_spanning_half_still_refused_every_contract():
    """A contract that expires on or after the report is the only kind that can be bought on
    Tue and Wed (0DTE is R18's). The window must not open on paper and leave that refused."""
    for expiry in (dt.date(2026, 10, 21), dt.date(2026, 10, 23), dt.date(2026, 11, 20)):
        for at in (TUE, WED_MORNING):
            verdict = r17(at, expiry=expiry)
            assert verdict.passed, (expiry, at, verdict.detail)
            assert "same-day mode" in verdict.detail
            assert r17(at, config=paper("full"), expiry=expiry).passed is False


def test_the_spanning_half_was_lifted_before_the_window_opened():
    """Only inside the window: on Friday 16 Oct a contract through the report is refused, as ever."""
    friday = dt.datetime(2026, 10, 16, 11, 0, tzinfo=ET)
    assert not REPORT.contains(friday)
    for mode in ("same_day", "full"):
        verdict = r17(friday, config=paper(mode), expiry=AFTER_REPORT)
        assert not verdict.passed and "lives through" in verdict.detail, mode
    # and a contract that ends before the report is allowed on Friday in both modes
    assert r17(friday, expiry=dt.date(2026, 10, 20)).passed


def test_a_report_inside_the_session_got_a_cutoff_it_cannot_honour():
    """A report inside the session has no cut-off to offer: the window stays shut, both halves."""
    morning = ScheduledEvent("synthetic earnings", dt.datetime(2026, 10, 21, 11, 0, tzinfo=ET),
                             "earnings", source="test fixture", confirmed=True)
    assert same_day_cutoff(morning) is None
    for at in (dt.datetime(2026, 10, 20, 10, 0, tzinfo=ET),
               dt.datetime(2026, 10, 21, 9, 45, tzinfo=ET)):
        assert is_in_event_window(at, [morning], earnings_mode="same_day") is morning


# ---------------------------------------------------------------- what the mode must not open
@pytest.mark.parametrize("config", [
    pytest.param(load_config(env=PROD), id="a prod profile through the loader"),
    pytest.param(load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "x"}),
                 id="real-money credentials beside TBOT_PROFILE=paper"),
    pytest.param({**load_config(env={}), "profile": "prod"}, id="same_day on a prod profile"),
    pytest.param({k: v for k, v in load_config(env={}).items() if k != "profile"},
                 id="a configuration that names no profile"),
    pytest.param({k: v for k, v in load_config(env={}).items() if k != "earnings_blackout_mode"},
                 id="a configuration that names no mode"),
    pytest.param({**load_config(env={}), "earnings_blackout_mode": "Same_Day"}, id="Same_Day"),
    pytest.param({**load_config(env={}), "earnings_blackout_mode": True}, id="True"),
    pytest.param({**load_config(env={}), "earnings_blackout_mode": None}, id="None"),
    pytest.param({**load_config(env={}), "earnings_blackout_mode": "full"}, id="full"),
])
def test_a_prod_profile_opened_the_earnings_window(config):
    """Every config that cannot PROVE it is paper and same_day gets the full blackout."""
    assert earnings_blackout_mode(config) == "full"
    for at in (TUE, WED_MORNING, THU, dt.datetime(2026, 10, 21, 13, 59, 59, tzinfo=ET)):
        verdict = r17(at, config=config)
        assert not verdict.passed, f"{at:%a %H:%M:%S} was allowed"
        assert "inside the blackout for Q3 2026 earnings" in verdict.detail


def test_the_reader_opened_the_window_for_the_one_config_that_asks_for_it():
    assert earnings_blackout_mode(paper()) == "same_day"
    assert earnings_blackout_mode(paper("same_day")) == "same_day"
    assert earnings_blackout_mode(None) == "full"
    assert earnings_blackout_mode({}) == "full"


def test_the_mode_opened_the_deliveries_and_macro_windows_too():
    """The mode is for EARNINGS only: the deliveries release and an FOMC statement still refuse."""
    deliveries = next(e for e in TSLA_SCHEDULE if e.kind == "deliveries")
    inside = deliveries.when + dt.timedelta(minutes=10)
    verdict = r17(inside, expiry=dt.date(2026, 10, 9))
    assert not verdict.passed and "inside the blackout for Q3 2026 deliveries" in verdict.detail
    fomc = next(e for e in MACRO_SCHEDULE if e.name == "FOMC statement Oct 28")
    verdict = r17(fomc.when, expiry=dt.date(2026, 10, 30))
    assert not verdict.passed and "release window" in verdict.detail


def test_an_overlapping_macro_window_was_hidden_by_the_open_earnings_window():
    """The search goes on past an earnings window the mode has opened: a macro window that overlaps
    it still answers."""
    earnings = ScheduledEvent("synthetic earnings", dt.datetime(2026, 10, 21, 16, 5, tzinfo=ET),
                              "earnings", source="test fixture", confirmed=True)
    macro = ScheduledEvent("synthetic FOMC", dt.datetime(2026, 10, 20, 14, 0, tzinfo=ET),
                           "macro", source="test fixture", confirmed=True,
                           blackout_before=dt.timedelta(minutes=30),
                           blackout_after=dt.timedelta(minutes=90))
    at = dt.datetime(2026, 10, 20, 14, 10, tzinfo=ET)
    assert is_in_event_window(at, [earnings, macro], earnings_mode="same_day") is macro
    assert is_in_event_window(at, [earnings, macro]) is earnings
    quiet = dt.datetime(2026, 10, 20, 11, 0, tzinfo=ET)
    assert is_in_event_window(quiet, [earnings, macro], earnings_mode="same_day") is None


def test_a_blind_calendar_refused_nothing_in_same_day_mode():
    """The mode never lifts the calendar guard: when the list cannot answer, R17 refuses."""
    blind = dt.datetime(2027, 2, 3, 11, 0, tzinfo=ET)       # past the last (unconfirmed) entry
    verdict = r17(blind, expiry=dt.date(2027, 2, 5))
    assert not verdict.passed and "earnings calendar cannot answer" in verdict.detail


def test_a_naive_clock_was_guessed_by_the_window():
    """A naive datetime is an error, not a default-to-UTC (CLAUDE.md section 1)."""
    with pytest.raises(TypeError):
        is_in_event_window(dt.datetime(2026, 10, 20, 10, 0), earnings_mode="same_day")


def test_the_cutoff_was_a_hard_coded_clock_on_a_half_day():
    """A report after the close of a 13:00 session still gets a 14:00 cut-off that is after the
    close: harmless, and the close is the calendar's, not a literal 16:00. (Until 21 Nov 2026
    this test moved the one-report approval date for the synthetic reports; the allowance has no
    end date now, so there is nothing to move.)"""
    # Fri 27 Nov 2026 closes at 13:00. A 13:05 report is after that day's close.
    after_early_close = ScheduledEvent("synthetic earnings",
                                       dt.datetime(2026, 11, 27, 13, 5, tzinfo=ET),
                                       "earnings", source="test fixture", confirmed=True)
    assert same_day_cutoff(after_early_close) == dt.datetime(2026, 11, 27, 14, 0, tzinfo=ET)
    # the same wall-clock time on a normal day is INSIDE the session: no cut-off
    inside = ScheduledEvent("synthetic earnings", dt.datetime(2026, 11, 25, 13, 5, tzinfo=ET),
                            "earnings", source="test fixture", confirmed=True)
    assert same_day_cutoff(inside) is None
    # deliveries and macro never get one
    assert same_day_cutoff(next(e for e in TSLA_SCHEDULE if e.kind == "deliveries")) is None
    assert same_day_cutoff(MACRO_SCHEDULE[0]) is None


# --------------------------------------------------- every reader of the window agrees with R17
def test_the_window_reader_default_was_the_open_window():
    """A caller that passes nothing sees the wide window it always saw."""
    assert is_in_event_window(TUE) is REPORT
    assert is_in_event_window(TUE, earnings_mode="full") is REPORT
    assert is_in_event_window(TUE, earnings_mode="Same_Day") is REPORT
    assert is_in_event_window(TUE, earnings_mode="same_day") is None
    assert is_in_event_window(dt.datetime(2026, 10, 21, 14, 0, tzinfo=ET),
                              earnings_mode="same_day") is REPORT


def test_the_thesis_paths_blackout_disagreed_with_r17(snapshot, monkeypatch):
    """``build_view`` blocks the structure and chart readings on the window. With the window open
    for R17 and shut for the view, Tue and Wed would trade only on the proposers that never read
    the view -- a half-open door. The structural reading is replaced by one that asks ``explain``
    exactly as the real one does, so the blocker (or its absence) is the real code's."""
    import tbot.compute.marketview as mv
    from tbot.compute.confidence import Action, explain
    from tbot.data.events import Timing

    def structural(vols, chart, accuracy, *, ceiling=1.0, in_event_window=None):
        return explain(0.9, direction="up", timing=Timing.UNSCHEDULED,
                       in_event_window=in_event_window, carried_by="structure", ceiling=ceiling)

    monkeypatch.setattr(mv, "structural_reading", structural)
    tue = dt.datetime(2026, 10, 20, 10, 0, tzinfo=ET)
    wed_after_cutoff = dt.datetime(2026, 10, 21, 14, 30, tzinfo=ET)

    wide = mv.build_view(snapshot, [], now=tue)
    assert wide.reading.action is Action.BLOCKED, "the default is the wide window"
    opened = mv.build_view(snapshot, [], now=tue, earnings_mode="same_day")
    assert opened.reading.action is not Action.BLOCKED, opened.reading.blockers
    shut = mv.build_view(snapshot, [], now=wed_after_cutoff, earnings_mode="same_day")
    assert shut.reading.action is Action.BLOCKED
    assert any("Q3 2026 earnings" in b for b in shut.reading.blockers)


def test_the_proposer_hands_the_view_the_mode_r17_reads():
    """The wiring, read off the source: the one caller of ``build_view`` passes the effective
    mode of the SAME config the engine's rules read (a reader nobody calls is not a feature)."""
    app_src = (SRC / "tbot" / "app.py").read_text()
    assert "earnings_mode=earnings_blackout_mode(config)" in app_src
    # D12 (25 Nov 2026): the news-thesis veto's fallback (the second caller) went with the model layer.
    assert app_src.count("earnings_mode=earnings_blackout_mode(config)") >= 1, (
        "the proposer must hand the view the mode R17 reads")
    api_src = (SRC / "tbot" / "web" / "api.py").read_text()
    assert "earnings_mode=earnings_blackout_mode(state.config)" in api_src
    mv_src = (SRC / "tbot" / "compute" / "marketview.py").read_text()
    assert "is_in_event_window(at, earnings_mode=earnings_mode)" in mv_src


def test_every_reader_of_the_event_window_passes_the_mode():
    """No source file asks ``is_in_event_window`` bare: a bare call is the wide window, and a
    reader that disagrees with R17 about whether a day is blacked out is the defect the
    function's docstring names."""
    import ast

    bare: list[str] = []
    for path in sorted((SRC / "tbot").rglob("*.py")):
        if path.name == "events.py":
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and getattr(node.func, "id", getattr(node.func, "attr", "")) == "is_in_event_window"
                    and "earnings_mode" not in {k.arg for k in node.keywords}):
                bare.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert not bare, f"is_in_event_window called without earnings_mode: {bare}"


def test_the_module_keeps_one_reader_of_the_mode():
    """``earnings_blackout_mode`` is the one reader; nothing re-implements the comparison."""
    offenders = []
    for path in sorted((SRC / "tbot").rglob("*.py")):
        if path.name in ("events.py", "config.py", "config_table.py"):
            continue
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            if "earnings_blackout_mode" in line and "==" in line and "same_day" in line:
                offenders.append(f"{path.relative_to(SRC)}:{lineno}")
    assert not offenders, offenders
    assert ev.earnings_blackout_mode is earnings_blackout_mode


def test_the_same_day_allowance_opens_every_later_report_since_21_nov_2026():
    """The operator approved same-day trading for ONE report on 19 Oct 2026, Tesla's Q3 2026
    (Wed 21 Oct): "New trades allowed Tue and Wed until 14:00 and Thu". The allowance then had an
    end date, because the verifier found it also opened the next report's window (Tue 26 Jan 2027
    10:00 passed) and a later report got the full blackout. On 21 Nov 2026 he renewed it for every
    report ("anyway we look at all the values right it shouldnt stop trading it have to trade
    whateevr it is", 19:47:11 ET): a later report has the same 14:00 cut-off, and the days before
    and after it are open on paper. R17-EVERY-REPORT: `tests/test_r17_every_report.py`."""
    from dataclasses import replace

    q3 = next(e for e in ev.TSLA_SCHEDULE if e.kind == "earnings"
              and e.when.astimezone(ev.ET).date() == dt.date(2026, 10, 21))
    assert ev.same_day_cutoff(q3) == dt.datetime(2026, 10, 21, 14, 0, tzinfo=ev.ET)
    tue = dt.datetime(2026, 10, 20, 10, 0, tzinfo=ev.ET)
    assert ev.is_in_event_window(tue, [q3], earnings_mode="same_day") is None
    later = replace(q3, name="a later report (test)",
                    when=dt.datetime(2027, 1, 27, 16, 5, tzinfo=ev.ET))
    assert ev.same_day_cutoff(later) == dt.datetime(2027, 1, 27, 14, 0, tzinfo=ev.ET)
    jan_tue = dt.datetime(2027, 1, 26, 10, 0, tzinfo=ev.ET)
    assert ev.is_in_event_window(jan_tue, [later], earnings_mode="same_day") is None
    assert ev.is_in_event_window(dt.datetime(2027, 1, 27, 14, 0, tzinfo=ev.ET), [later],
                                 earnings_mode="same_day") is later
    assert ev.is_in_event_window(jan_tue, [later], earnings_mode="full") is later