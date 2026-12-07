"""G-W fix round 1 (6 Dec 2026), the review's items F5 and F6 and the F7 text.

F5 (B2, D2 on a morning): the hook writes ONE INFO line for each change of the daily-closes state; and while D2 is unknown only because the
newest daily row is older than the previous session, the next daily-history fetch is due 5 minutes later instead of an hour, at most 12 extra
fetches a day. F6 (S1): if the first build of the prior sessions raises, ``prepare`` tries again after 5 minutes, at most 6 times a day.
Every test is named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt
import logging
import re

import pytest

from tbot import app as app_module
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute import long_term_entry_gate as gate
from tests import _long_term_f2_gate_support as sup
from tests import test_operator_set_rows as opset

MON = dt.date(2026, 12, 7)                    # a full trading day; the previous session is Fri 4 Dec
FRI = dt.date(2026, 12, 4)
CFG_ON = {"long_term_enabled": True, "long_term_entry_gate": "multi_tf"}
CFG_LEGACY = {"long_term_enabled": True, "long_term_entry_gate": "legacy_1m"}


def at(h: int, m: int = 0, s: int = 0, day: dt.date = MON) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, h, m, s, tzinfo=ET)


def stale_rows(day: dt.date = MON):
    """The 271 closes ending the session BEFORE the previous one (the vendor has not published the previous session's close yet)."""
    rows = sup.middle_closes(day)
    prev = gate._previous_session_close(day).astimezone(ET).date()
    out = [r for r in rows if r[0] < prev]
    assert out and out[-1][0] < prev
    return out


def fresh_rows(day: dt.date = MON):
    return sup.middle_closes(day)


def runtime(rows, fetched_at):
    rt = gate.EntryGateRuntime(None)
    if rows is not None:
        rt.note_daily_closes(rows, fetched_at=fetched_at)
    return rt


def gate_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == gate.__name__ and "daily closes" in r.getMessage()]


# ---------------------------------------------------------------------------------------------- F5 (a): the hook line
def test_the_daily_closes_hook_said_nothing_about_what_it_kept(caplog):
    rt = gate.EntryGateRuntime(None)
    with caplog.at_level(logging.INFO, logger=gate.__name__):
        rt.note_daily_closes(stale_rows(), fetched_at=at(6, 1))
    lines = gate_lines(caplog)
    assert len(lines) == 1, lines
    line = lines[0]
    assert line.startswith("multi_tf gate: daily closes")
    rows = stale_rows()
    assert rows[-1][0].isoformat() in line, "the newest row's date"
    assert f"{len(rows)} rows" in line, "the row count"
    assert "2026-12-04" in line, "the previous session the gate expects"
    assert "unknown" in line and "previous session" in line, "the D2 reason"


def test_the_hook_line_was_written_every_hour_and_not_once_per_change(caplog):
    rt = gate.EntryGateRuntime(None)
    with caplog.at_level(logging.INFO, logger=gate.__name__):
        rt.note_daily_closes(stale_rows(), fetched_at=at(6, 1))
        rt.note_daily_closes(stale_rows(), fetched_at=at(7, 1))          # the same state an hour later: no new line
        rt.note_daily_closes(stale_rows(), fetched_at=at(8, 1))
        assert len(gate_lines(caplog)) == 1
        rt.note_daily_closes(fresh_rows(), fetched_at=at(8, 6))          # the newest row arrived: a new state, a new line
        lines = gate_lines(caplog)
        assert len(lines) == 2
        assert "D2 middle" in lines[1] or "middle" in lines[1]
        rt.note_daily_closes(fresh_rows(), fetched_at=at(9, 6))
        assert len(gate_lines(caplog)) == 2


def test_the_hook_line_matched_a_pattern_of_the_quality_monitor(caplog):
    """N13: the line must match none of the data-quality monitor's patterns (for example the cycle head ``HH:MM:SS L<n>``, 'market closed',
    'HTTP Status', the chain, held-watch and pause lines). The patterns are copied here on purpose."""
    rt = gate.EntryGateRuntime(None)
    with caplog.at_level(logging.INFO, logger=gate.__name__):
        rt.note_daily_closes(stale_rows(), fetched_at=at(6, 1))
        rt.note_daily_closes(fresh_rows(), fetched_at=at(8, 6))
    patterns = [
        r"^(\d\d):(\d\d):(\d\d) L(\d)\b", r"^\d\d:\d\d:\d\d L\d: market closed\b", r"^webull quotes: ", r"not asking again for (\d+)s",
        r"webull_chain: hot coverage", r"^webull_chain: hot (\d+)/(\d+) warm", r"^held watch: ", r"HTTP Status: (401|403)",
        r"a snapshot batch of \d+ raised", r"option snapshots at boot", r"\bchain (\d+)\b", r"Traceback", r"\b(?:ImportError|ModuleNotFoundError)\b",
    ]
    lines = gate_lines(caplog)
    assert lines
    for line in lines:
        for p in patterns:
            assert not re.search(p, line), (p, line)


def test_the_hook_raised_into_the_daily_fetch_when_the_line_failed(monkeypatch):
    """The hook must keep the closes even if its own line cannot be built; ``note_daily_closes`` never raises for a bad row."""
    rt = gate.EntryGateRuntime(None)
    monkeypatch.setattr(gate.EntryGateRuntime, "_d2_from", lambda self, day: (_ for _ in ()).throw(RuntimeError("boom")))
    rt.note_daily_closes(stale_rows(), fetched_at=at(6, 1))
    assert rt._closes is not None and rt._closes_version == 1


# ---------------------------------------------------------------------------------------------- F5 (b): the early retry
def test_a_stale_newest_row_waited_an_hour_for_the_next_fetch():
    rt = runtime(stale_rows(), at(6, 1))
    assert rt.daily_retry_wanted(at(7, 0)) is True


@pytest.mark.parametrize("now", [at(5, 59, 59), at(15, 30), at(18, 0), at(23, 0)])
def test_the_early_retry_ran_outside_its_hours(now):
    rt = runtime(stale_rows(), at(5, 0))
    assert rt.daily_retry_wanted(now) is False


@pytest.mark.parametrize("now", [at(6, 0), at(9, 30), at(15, 29, 59)])
def test_the_early_retry_did_not_run_inside_its_hours(now):
    rt = runtime(stale_rows(), now - dt.timedelta(minutes=10))
    assert rt.daily_retry_wanted(now) is True


def test_the_early_retry_window_ended_at_the_typed_1530_on_a_half_day():
    """The end is the gate's own buy window (close minus 30 minutes), from the exchange calendar: 12:30 on the 13:00 close of Fri 27 Nov."""
    day = dt.date(2026, 11, 27)
    assert session_for(day).close.astimezone(ET).hour == 13
    rt = runtime(stale_rows(day), at(6, 1, day=day))
    assert rt.daily_retry_wanted(at(12, 29, 59, day)) is True
    assert rt.daily_retry_wanted(at(12, 30, 0, day)) is False
    assert rt.daily_retry_wanted(at(14, 0, 0, day)) is False


def test_the_early_retry_ran_when_the_newest_row_was_fresh():
    rt = runtime(fresh_rows(), at(6, 1))
    assert rt.daily_retry_wanted(at(7, 0)) is False


def test_the_early_retry_ran_on_a_closed_day():
    sat = dt.date(2026, 12, 5)
    assert session_for(sat) is None
    rt = runtime(stale_rows(sat), at(6, 1, day=sat))
    assert rt.daily_retry_wanted(at(10, 0, day=sat)) is False
    thanksgiving = dt.date(2026, 11, 26)
    assert session_for(thanksgiving) is None
    rt2 = runtime(stale_rows(thanksgiving), at(6, 1, day=thanksgiving))
    assert rt2.daily_retry_wanted(at(10, 0, day=thanksgiving)) is False


def test_the_early_retry_ran_with_no_closes_at_all():
    """Before the first fetch the normal cadence already fetches (there is no last success): the gate asks for nothing extra."""
    assert gate.EntryGateRuntime(None).daily_retry_wanted(at(7, 0)) is False


def test_the_early_retry_ran_more_than_twelve_times_a_day():
    rt = runtime(stale_rows(), at(6, 1))
    for i in range(gate.EARLY_RETRY_MAX_PER_DAY):
        assert rt.daily_retry_wanted(at(7, 0) + dt.timedelta(minutes=5 * i)) is True
        rt.note_extra_daily_fetch(at(7, 0) + dt.timedelta(minutes=5 * i))
    assert rt.daily_retry_wanted(at(9, 0)) is False
    assert gate.EARLY_RETRY_MAX_PER_DAY == 12


def test_the_early_retry_count_was_not_kept_per_eastern_date():
    rt = runtime(stale_rows(), at(6, 1))
    for i in range(12):
        rt.note_extra_daily_fetch(at(7, 0) + dt.timedelta(minutes=i))
    assert rt.daily_retry_wanted(at(9, 0)) is False
    tue = dt.date(2026, 12, 8)
    rt.note_daily_closes(stale_rows(tue), fetched_at=at(6, 1, day=tue))
    assert rt.daily_retry_wanted(at(7, 0, day=tue)) is True, "a new Eastern date starts a new count"
    rt.note_extra_daily_fetch(at(7, 0, day=tue))
    assert rt._extra == {tue: 1}, "the count of the new date does not carry the old date's twelve"
    assert rt.daily_retry_wanted(at(7, 5, day=tue)) is True


def test_the_extra_fetch_was_counted_on_the_utc_date_in_the_evening():
    """At 19:30 ET the UTC date is already the next day; the count follows the Eastern date."""
    rt = runtime(stale_rows(), at(6, 1))
    assert rt.daily_retry_wanted(at(19, 30)) is False        # past the window: no retry
    rt.note_extra_daily_fetch(at(19, 30))
    assert rt._extra == {MON: 1}, rt._extra


def test_the_hook_read_its_date_on_the_utc_clock_the_app_hands_it(caplog):
    """``get_regime`` hands the hook a UTC stamp. At 19:30 ET on Monday that stamp is already Tuesday: the line and the state belong to Monday."""
    rt = gate.EntryGateRuntime(None)
    stamp = at(19, 30).astimezone(dt.UTC)
    assert stamp.date() != MON
    with caplog.at_level(logging.INFO, logger=gate.__name__):
        rt.note_daily_closes(stale_rows(), fetched_at=stamp)
    line = gate_lines(caplog)[0]
    assert "previous session 2026-12-04" in line, line


def test_the_extra_fetch_was_counted_on_the_utc_clock_the_app_hands_it():
    rt = runtime(stale_rows(), at(6, 1))
    rt.note_extra_daily_fetch(at(19, 30).astimezone(dt.UTC))
    assert rt._extra == {MON: 1}, rt._extra


def test_an_unreadable_row_made_the_early_retry_raise_or_run():
    rt = gate.EntryGateRuntime(None)
    rt.note_daily_closes([("not a date", 1.0), (None, None), (MON, 5.0)], fetched_at=at(6, 1))
    assert rt.daily_retry_wanted(at(7, 0)) is True or rt.daily_retry_wanted(at(7, 0)) is False       # never raises
    rt._closes = "garbage"
    assert rt.daily_retry_wanted(at(7, 0)) is False


# the app's cadence helper: the normal hour stays, the extra fetch is due 5 minutes after the last attempt
def _due(rt, cfg, now, last_success, last_failure=None):
    return app_module._gate_daily_retry_due(rt, cfg, now=now, last_success=last_success, last_failure=last_failure)


def test_the_next_fetch_was_not_due_five_minutes_after_a_stale_row():
    rt = runtime(stale_rows(), at(6, 1))
    last = at(6, 1)
    assert _due(rt, CFG_ON, at(6, 5, 59), last) is False
    assert _due(rt, CFG_ON, at(6, 6, 1), last) is True


def test_a_fresh_row_changed_the_normal_hourly_cadence():
    rt = runtime(fresh_rows(), at(6, 1))
    assert _due(rt, CFG_ON, at(6, 7), at(6, 1)) is False
    assert app_module._daily_closes_due(last_success=at(6, 1), last_failure=None, now=at(6, 7)) is False
    assert app_module._daily_closes_due(last_success=at(6, 1), last_failure=None, now=at(7, 2)) is True


def test_the_legacy_gate_or_no_gate_changed_the_daily_cadence():
    rt = runtime(stale_rows(), at(6, 1))
    assert _due(rt, CFG_LEGACY, at(6, 7), at(6, 1)) is False
    assert _due(None, CFG_ON, at(6, 7), at(6, 1)) is False
    assert _due(rt, {"long_term_enabled": False, "long_term_entry_gate": "multi_tf"}, at(6, 7), at(6, 1)) is False


def test_a_failed_fetch_was_retried_faster_than_its_own_backoff():
    rt = runtime(stale_rows(), at(6, 1))
    # a failure 2 minutes ago holds the retry for DAILY_CLOSES_RETRY_BACKOFF_S (300 s), early retry or not
    assert _due(rt, CFG_ON, at(6, 20), at(6, 1), last_failure=at(6, 18)) is False
    assert _due(rt, CFG_ON, at(6, 24), at(6, 1), last_failure=at(6, 18)) is True


def test_the_early_retry_was_counted_when_it_was_not_asked_for():
    rt = runtime(stale_rows(), at(6, 1))
    assert _due(rt, CFG_ON, at(6, 3), at(6, 1)) is False
    assert rt._extra == {} or sum(rt._extra.values()) == 0, "a decision 'not due' counted as an extra fetch"
    assert _due(rt, CFG_ON, at(6, 7), at(6, 1)) is True
    assert sum(rt._extra.values()) == 1


def test_a_fault_in_the_early_retry_stopped_the_chart_step_or_the_hourly_cadence():
    class Bad:
        def daily_retry_wanted(self, now):
            raise RuntimeError("boom")

    assert _due(Bad(), CFG_ON, at(6, 7), at(6, 1)) is False        # never raises, and says "not due": the hourly cadence stays
    assert app_module._daily_closes_due(last_success=at(6, 1), last_failure=None, now=at(6, 7)) is False


def test_the_daily_fetch_hook_in_get_regime_is_its_own_try():
    """The early-retry decision sits in ``get_regime`` beside ``_daily_closes_due`` and its fault cannot reach the chart step's except."""
    import ast
    import pathlib
    src = pathlib.Path(app_module.__file__).read_text()
    assert "_gate_daily_retry_due(" in src
    tree = ast.parse(src)
    build = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")
    get_regime = next(n for n in ast.walk(build) if isinstance(n, ast.FunctionDef) and n.name == "get_regime")
    calls = [n for n in ast.walk(get_regime) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_gate_daily_retry_due"]
    assert len(calls) == 1
    # its answer is assigned to the flag that decides the fetch, and nothing wraps it (`False and ...` would never ask)
    assigned = [n for n in ast.walk(get_regime) if isinstance(n, ast.Assign) and n.value is calls[0]]
    assert len(assigned) == 1 and assigned[0].targets[0].id == "daily_due"
    ifs = [n for n in ast.walk(get_regime) if isinstance(n, ast.If) and isinstance(n.test, ast.Name) and n.test.id == "daily_due"]
    assert len(ifs) == 1, "the fetch is gated by the flag"


# ---------------------------------------------------------------------------------------------- F6: the prior sessions retry
class _Raising:
    """A loader that raises ``fail`` times, then gives the real fixture sets."""

    def __init__(self, day, fail):
        self.real = sup.FakeLoader(day)
        self.fail = fail
        self.calls = 0

    def prior_sessions(self, at_, *, as_of):
        self.calls += 1
        if self.calls <= self.fail:
            raise OSError("the bar files could not be read")
        return self.real.prior_sessions(at_, as_of=as_of)


def _runtime_with(loader, day):
    rt = gate.EntryGateRuntime(loader)
    s = session_for(day)
    rt.note_daily_closes(sup.middle_closes(day), fetched_at=s.open - dt.timedelta(hours=3))
    return rt, s


def test_a_failed_prior_build_was_tried_again_every_cycle(caplog):
    day = dt.date(2026, 11, 24)
    loader = _Raising(day, fail=99)
    rt, s = _runtime_with(loader, day)
    t0 = s.open + dt.timedelta(minutes=1)
    rt.prepare(t0)
    assert loader.calls == 1
    for minute in (1, 2, 3, 4):
        rt.prepare(t0 + dt.timedelta(minutes=minute))
    assert loader.calls == 1, "a failed build was retried inside the 5 minutes"
    rt.prepare(t0 + dt.timedelta(minutes=5))
    assert loader.calls == 2


def test_a_failed_prior_build_left_the_gate_without_inputs_for_the_whole_day():
    day = dt.date(2026, 11, 24)
    loader = _Raising(day, fail=1)
    rt, s = _runtime_with(loader, day)
    t0 = s.open + dt.timedelta(minutes=1)
    rt.prepare(t0)
    assert rt.inputs_for(day) is None, "fail closed while there are no inputs"
    rt.prepare(t0 + dt.timedelta(minutes=5))
    inp = rt.inputs_for(day)
    assert inp is not None and inp.prior, "the retry built the prior sessions"
    calls = loader.calls
    for k in range(1, 30):
        rt.prepare(t0 + dt.timedelta(minutes=5 + k))
    assert loader.calls == calls, "after a success the prior sessions are read once for the date"


def test_a_failing_prior_build_was_tried_more_than_six_more_times_in_a_day():
    day = dt.date(2026, 11, 24)
    loader = _Raising(day, fail=999)
    rt, s = _runtime_with(loader, day)
    t0 = s.open + dt.timedelta(minutes=1)
    for k in range(0, 120):
        rt.prepare(t0 + dt.timedelta(minutes=k))
    assert loader.calls == 1 + gate.PRIOR_RETRY_MAX_PER_DAY == 7
    assert gate.PRIOR_RETRY_MAX_PER_DAY == 6
    assert rt.inputs_for(day) is None


def test_a_new_eastern_date_kept_the_failure_count_of_the_old_one():
    d1, d2 = dt.date(2026, 11, 24), dt.date(2026, 11, 25)
    loader = _Raising(d1, fail=999)
    rt, s = _runtime_with(loader, d1)
    for k in range(0, 60):
        rt.prepare(s.open + dt.timedelta(minutes=1 + k))
    assert loader.calls == 7
    s2 = session_for(d2)
    rt.prepare(s2.open + dt.timedelta(minutes=1))
    assert loader.calls == 8, "a new date builds again (its first try), with a new count"


def test_a_loader_that_answered_with_no_usable_days_was_read_as_a_fault():
    """A loader that ANSWERS (even with no usable days) is not a fault: the prior is built once for the date, as before."""
    day = dt.date(2026, 11, 24)

    class Empty:
        calls = 0

        def prior_sessions(self, at_, *, as_of):
            Empty.calls += 1
            real = sup.FakeLoader(day).prior_sessions(at_, as_of=as_of)
            return real

    rt, s = _runtime_with(Empty(), day)
    for k in range(10):
        rt.prepare(s.open + dt.timedelta(minutes=1 + k))
    assert Empty.calls == 1


# ---------------------------------------------------------------------------------------------- F3: the transcript search
def test_the_transcript_search_stopped_at_one_file(monkeypatch, tmp_path):
    """The search must not stop at ``TBOT_TRANSCRIPT``: it adds the named session files that exist, once each."""
    home = tmp_path / "home"
    proj = home / ".claude" / "projects" / "p"
    proj.mkdir(parents=True)
    for name in opset.TRANSCRIPT_NAMES:
        (proj / name).write_text("{}\n")
    env_file = tmp_path / "other.jsonl"
    env_file.write_text("{}\n")
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(env_file))
    assert [p.name for p in opset._transcripts(home)] == ["other.jsonl", *opset.TRANSCRIPT_NAMES]
    monkeypatch.setenv("TBOT_TRANSCRIPT", str(proj / opset.TRANSCRIPT_NAMES[0]))
    assert [p.name for p in opset._transcripts(home)] == list(opset.TRANSCRIPT_NAMES)
    monkeypatch.delenv("TBOT_TRANSCRIPT")
    (proj / opset.TRANSCRIPT_NAMES[1]).unlink()
    assert [p.name for p in opset._transcripts(home)] == [opset.TRANSCRIPT_NAMES[0]]
