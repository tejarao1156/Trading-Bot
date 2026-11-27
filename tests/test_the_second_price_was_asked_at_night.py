"""The second TSLA price (the stockanalysis quote) was asked every minute of the night, on weekends and on market holidays (N1, 26 Nov 2026).

The bot asked ``stockanalysis.com`` for TSLA's quote once a cycle, all day and all night. From 14 Nov to 17:22 ET on 26 Nov 2026 the log holds 14,929
such requests; 7,973 of them (53.4%) fell outside the exchange calendar's extended session, where nothing reads the answer (the spot rotation ignores a
print the window has shut, the mark-correction veto is refused outside the regular session, and the pre-market recorder reads it only from 09:25 to
09:30 ET). The research brief counted 14,768 and 7,812 (52.9%) to 14:40 ET the same day. His
answer of Thu 26 Nov 2026, 13:52:25 ET, was "Yes, 04:00-20:00 only (Recommended)". The rule built is the exchange calendar's: asked when
``pre <= at < post`` of the cycle's EASTERN date, never on a weekend or a market holiday, and on a 13:00 half day until the calendar's 17:00.

These tests hold the gate (``tbot.data.quote.quote_ask``), the loop's use of it (``Application.run_once``), the field that carries the reason to the page
(``DashboardState.quote_not_asked`` and ``CycleView.quote_not_asked``), the route (``/api/quote``) and the chip (``renderQuote``). Each is named after the
mistake it prevents. Inside the window the old path runs exactly as before: ``test_the_mark_correction_decided_differently_with_the_night_gate``.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import logging
import pathlib
import re
import shutil
import subprocess

import pandas as pd
import pandas_market_calendars as mcal
import pytest
from fastapi.testclient import TestClient

from tbot.app import build
from tbot.data import quote as quote_mod
from tbot.data.quote import ExtendedQuote
from tbot.data.spot import RotatingSpot
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.web.api import CycleView, DashboardState, create_app
from tests.test_dashboard_render import script_code, script_source

ROOT = pathlib.Path(__file__).resolve().parents[1]
UTC = dt.UTC


def _et(y: int, m: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> dt.datetime:
    return dt.datetime(y, m, d, h, mi, s, tzinfo=ET)


def _ask(at):
    fn = getattr(quote_mod, "quote_ask", None)
    assert fn is not None, "tbot/data/quote.py has no quote_ask: nothing says when the second price is asked"
    return fn(at)


def _asked(at) -> bool:
    return _ask(at)[0]


# ------------------------------------------------------------------------------------------------ the rule, on its own
def test_the_second_price_was_asked_at_night():
    """From 20:00 to 04:00 ET the answer is the last close replayed (the vendor keeps its extended flag true and repeats the 19:59 print): not asked.
    Asked at 04:00:00 and at 19:59:59. The boundary seconds are the calendar's ``pre`` (inclusive) and ``post`` (exclusive)."""
    assert not _asked(_et(2026, 11, 30, 20, 0, 0))
    assert not _asked(_et(2026, 11, 30, 23, 59, 59))
    assert not _asked(_et(2026, 12, 1, 0, 0, 0))
    assert not _asked(_et(2026, 12, 1, 3, 59, 59))
    assert _asked(_et(2026, 12, 1, 4, 0, 0))
    assert _asked(_et(2026, 11, 30, 19, 59, 59))
    assert _asked(_et(2026, 11, 30, 12, 0, 0))


def test_the_second_price_was_asked_on_a_market_holiday():
    """A day the exchange calendar calls closed has no extended session at all: Thanksgiving, Christmas, New Year, Martin Luther King Day. Every hour
    of each is not asked, and the sentence says the exchange is closed (not that the clock is outside a window)."""
    for day in (dt.date(2026, 11, 26), dt.date(2026, 12, 25), dt.date(2027, 1, 1), dt.date(2027, 1, 18)):
        for hour in range(24):
            asked, why = _ask(_et(day.year, day.month, day.day, hour, 30))
            assert not asked, (day, hour, why)
            assert why.startswith("not asked: the exchange is closed on "), (day, hour, why)


def test_the_second_price_was_asked_on_a_weekend():
    """Saturday and Sunday are not trading days: not asked at any hour. Sun 29 Nov 23:30 ET is Mon 30 Nov 04:30 UTC, which must not make it a Monday."""
    for day in (dt.date(2026, 11, 28), dt.date(2026, 11, 29)):
        for hour in range(24):
            assert not _asked(_et(day.year, day.month, day.day, hour, 15)), (day, hour)
    late_sunday = _et(2026, 11, 29, 23, 30)
    assert late_sunday.astimezone(UTC).date() == dt.date(2026, 11, 30)
    assert not _asked(late_sunday)
    assert not _asked(late_sunday.astimezone(UTC))                 # the same instant, written in UTC


def test_the_window_was_read_on_the_utc_date_in_the_evening():
    """Mon 30 Nov 2026 19:30 ET is Tue 1 Dec 00:30 UTC. On the UTC date it would be "outside Tuesday's session" and the last half hour of every
    evening would be lost. The Eastern date decides, whatever zone the cycle's clock is written in (section 1 of CLAUDE.md)."""
    evening = _et(2026, 11, 30, 19, 30)
    assert evening.astimezone(UTC).date() == dt.date(2026, 12, 1)
    assert _asked(evening)
    assert _asked(evening.astimezone(UTC))
    assert _asked(_et(2026, 11, 30, 19, 59, 59).astimezone(UTC))
    assert not _asked(_et(2026, 11, 30, 20, 0, 0).astimezone(UTC))
    # The other direction: 00:30 ET on Tue 1 Dec is Tue 05:30 UTC (the same date), and Tue 04:00 UTC is Mon 23:00 ET, not asked.
    assert not _asked(dt.datetime(2026, 12, 1, 4, 0, tzinfo=UTC))


def test_the_half_day_window_was_a_typed_20_00():
    """On a 13:00 close the exchange calendar ends the extended session at 17:00, not 20:00 (Fri 27 Nov 2026 and Thu 24 Dec 2026; the module's own
    note quotes NYSE). A typed 20:00 would ask three hours of answers that the bot itself calls stale. This is the builder's reading of his
    "04:00-20:00 only" and it is said in the entry."""
    for day in (dt.date(2026, 11, 27), dt.date(2026, 12, 24)):
        assert _asked(_et(day.year, day.month, day.day, 4, 0, 0))
        assert _asked(_et(day.year, day.month, day.day, 12, 59, 59))
        assert _asked(_et(day.year, day.month, day.day, 16, 59, 59)), day
        asked, why = _ask(_et(day.year, day.month, day.day, 17, 0, 0))
        assert not asked and "04:00-17:00 ET" in why, (day, why)
        assert not _asked(_et(day.year, day.month, day.day, 19, 59, 59)), day
    _asked_at, sentence = _ask(_et(2026, 11, 27, 10, 0))
    assert "04:00-17:00 ET" in sentence and "Fri 27 Nov" in sentence


def test_the_window_was_a_typed_list_not_the_exchange_calendar():
    """For every day of 2026 to 2028, at six instants around its extended session, the answer equals the calendar's own ``pre`` and ``post`` read
    straight from the pinned exchange calendar (not from the module's helper). A closed day is never asked. A regular-session minute is never refused."""
    schedule = mcal.get_calendar("NYSE").schedule(start_date="2026-01-01", end_date="2028-12-31", start="pre", end="post")
    session = mcal.get_calendar("NYSE").schedule(start_date="2026-01-01", end_date="2028-12-31")
    one = dt.timedelta(seconds=1)
    walked = 0
    day = dt.date(2026, 1, 1)
    while day <= dt.date(2028, 12, 31):
        key = pd.Timestamp(day)
        if key not in schedule.index:
            for hour in (0, 4, 12, 19):
                assert not _asked(_et(day.year, day.month, day.day, hour, 0, 0)), (day, hour)
        else:
            pre = schedule.loc[key, "pre"].to_pydatetime()
            post = schedule.loc[key, "post"].to_pydatetime()
            opened = session.loc[key, "market_open"].to_pydatetime()
            closed = session.loc[key, "market_close"].to_pydatetime()
            assert not _asked(pre - one), (day, "pre - 1 s")
            assert _asked(pre), (day, "pre")
            assert _asked(opened), (day, "the regular open")
            assert _asked(closed - one), (day, "the regular close - 1 s")
            assert _asked(post - one), (day, "post - 1 s")
            assert not _asked(post), (day, "post")
            walked += 1
        day += dt.timedelta(days=1)
    assert walked > 740, f"only {walked} trading days were walked"


def test_a_daylight_saving_change_moved_the_window_an_hour():
    """04:00 local on both sides of a clock change: the window is the calendar's aware instants, so 03:59:59 local is refused and 04:00:00 local asked on
    Fri 12 Mar 2027 (EST) and Mon 15 Mar 2027 (EDT), and on Fri 5 Nov 2027 (EDT) and Mon 8 Nov 2027 (EST)."""
    for y, m, d in ((2027, 3, 12), (2027, 3, 15), (2027, 11, 5), (2027, 11, 8)):
        assert not _asked(_et(y, m, d, 3, 59, 59)), (y, m, d)
        assert _asked(_et(y, m, d, 4, 0, 0)), (y, m, d)
        assert _asked(_et(y, m, d, 19, 59, 59)), (y, m, d)
        assert not _asked(_et(y, m, d, 20, 0, 0)), (y, m, d)


def test_a_naive_cycle_clock_stopped_the_quote():
    """A naive time cannot be placed on the calendar (section 1: a naive time is an error, not a default). The gate does not guess a zone and does not
    raise: it keeps today's behaviour, asked, and says why. ``run_once`` never makes a naive clock; this pins the function."""
    asked, why = _ask(dt.datetime(2026, 11, 30, 23, 0))
    assert asked and "not an aware time" in why, why
    for not_a_time in (None, "2026-11-30", 12345):
        asked, why = _ask(not_a_time)
        assert asked and "not an aware time" in why, (not_a_time, why)


def test_a_calendar_that_raised_stopped_the_quote_in_session(monkeypatch, caplog):
    """A calendar that raises must not blind the in-session veto: the gate fails open (asked, today's behaviour), the sentence names the exception
    class, and the fault is one WARNING for the whole process, not one a cycle."""
    def boom(day):
        raise RuntimeError("calendar is broken")

    monkeypatch.setattr(quote_mod, "_extended_window", boom)
    monkeypatch.setattr(quote_mod, "_CALENDAR_FAULT_LOGGED", False, raising=False)
    caplog.set_level(logging.WARNING, logger="tbot.data.quote")
    for _ in range(100):
        asked, why = _ask(_et(2026, 11, 30, 23, 0))
        assert asked and "RuntimeError" in why and "could not answer" in why, why
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING and r.name == "tbot.data.quote"]
    assert len(warnings) == 1, f"{len(warnings)} warnings over 100 calls"


def test_the_reason_named_the_wrong_next_ask():
    """The sentence ends with when the quote is asked again, from the calendar: Wed 25 Nov 20:00 -> Fri 27 Nov (Thanksgiving skipped); Fri 27 Nov
    17:00 -> Mon 30 Nov (the weekend skipped); Mon 30 Nov 03:00 -> the same morning; Thu 26 Nov noon -> Fri 27 Nov."""
    cases = (
        (_et(2026, 11, 25, 20, 0), "asked again from 04:00 ET Fri 27 Nov"),
        (_et(2026, 11, 27, 17, 0), "asked again from 04:00 ET Mon 30 Nov"),
        (_et(2026, 11, 30, 3, 0), "asked again from 04:00 ET Mon 30 Nov"),
        (_et(2026, 11, 26, 12, 0), "asked again from 04:00 ET Fri 27 Nov"),
        (_et(2026, 12, 24, 17, 30), "asked again from 04:00 ET Mon 28 Dec"),
    )
    for at, tail in cases:
        asked, why = _ask(at)
        assert not asked and why.endswith(tail), (at, why)
    asked, why = _ask(_et(2026, 11, 26, 12, 0))
    assert why == ("not asked: the exchange is closed on Thu 26 Nov (exchange calendar); "
                   "asked again from 04:00 ET Fri 27 Nov"), why
    asked, why = _ask(_et(2026, 11, 27, 17, 0))
    assert why == ("not asked: outside the extended session of Fri 27 Nov, 04:00-17:00 ET (exchange calendar); "
                   "asked again from 04:00 ET Mon 30 Nov"), why
    asked, why = _ask(_et(2026, 11, 27, 10, 0))
    assert asked and why == "asked: inside the extended session of Fri 27 Nov, 04:00-17:00 ET (exchange calendar)", why


def test_a_calendar_with_no_next_day_made_a_reason_that_raised(monkeypatch):
    """A calendar that knows no later window in the ten days searched still gives a sentence (and never raises)."""
    monkeypatch.setattr(quote_mod, "_extended_window", lambda day: None)
    asked, why = _ask(_et(2026, 11, 26, 12, 0))
    assert not asked and why.endswith("asked again from the next trading day's 04:00 ET"), why


def test_the_rollback_constant_did_not_bring_the_night_asks_back(monkeypatch):
    """``ASK_ONLY_IN_EXTENDED_SESSION = False`` is the rollback: asked at 23:00, on a holiday and on a weekend, as before N1, with a sentence that says
    why. The constant must be the REAL boolean True to gate (``is not True`` reads as off)."""
    assert quote_mod.ASK_ONLY_IN_EXTENDED_SESSION is True
    monkeypatch.setattr(quote_mod, "ASK_ONLY_IN_EXTENDED_SESSION", False)
    for at in (_et(2026, 11, 30, 23, 0), _et(2026, 11, 26, 12, 0), _et(2026, 11, 28, 12, 0)):
        asked, why = _ask(at)
        assert asked and why == "asked: ASK_ONLY_IN_EXTENDED_SESSION is False", (at, why)
    for odd in (1, "yes", None):
        monkeypatch.setattr(quote_mod, "ASK_ONLY_IN_EXTENDED_SESSION", odd)
        assert _asked(_et(2026, 11, 30, 23, 0)), f"a switch of {odd!r} gated the quote: only the boolean True does"


# ------------------------------------------------------------------------------------------------ the loop's use of it
@pytest.fixture()
def app(tmp_path, offline_world):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def _quote(at: dt.datetime, *, extended: float | None = None, session: str = "Pre-market") -> ExtendedQuote:
    return ExtendedQuote(symbol="TSLA", close=380.0, session=session, extended=extended,
                         extended_at=at if extended is not None else None, fetched_at=at, price_at=at)


class _Reader:
    """A quote reader that counts its calls and answers what it is told to."""

    def __init__(self, answer=None, *, raises: bool = False):
        self.calls: list[dt.datetime] = []
        self.answer = answer
        self.raises = raises
        self.clock: dt.datetime | None = None

    def __call__(self):
        self.calls.append(self.clock)
        if self.raises:
            raise RuntimeError("the vendor fell over")
        return self.answer(self.clock) if callable(self.answer) else self.answer


def _cycle(app, reader: _Reader, at: dt.datetime):
    reader.clock = at
    app.quote_reader = reader
    return app.run_once(at)


def test_the_loop_asked_the_second_price_at_night(app):
    """A real ``build()`` application and a counting reader, ``run_once`` at four clocks of the same night: asked at 19:59 and at 04:00 only."""
    reader = _Reader(lambda at: _quote(at, extended=383.0, session="After-hours"))
    for at in (_et(2026, 11, 30, 19, 59), _et(2026, 11, 30, 20, 0), _et(2026, 12, 1, 3, 59), _et(2026, 12, 1, 4, 0)):
        _cycle(app, reader, at)
    assert reader.calls == [_et(2026, 11, 30, 19, 59), _et(2026, 12, 1, 4, 0)], (
        f"the quote was asked at {[c.astimezone(ET).strftime('%a %H:%M') for c in reader.calls]}: the night's cycles asked it")


def test_the_1959_quote_stood_all_night(app):
    """The 19:59 quote is judged against its OWN fetch time, so held all night it would read "one minute old". After a 19:59 cycle with a quote, the
    20:00 cycle clears it: ``dashboard.quote`` is None and the published view carries the reason."""
    reader = _Reader(lambda at: _quote(at, extended=383.0, session="After-hours"))
    _cycle(app, reader, _et(2026, 11, 30, 19, 59))
    assert app.dashboard.quote is not None and app.dashboard.quote_not_asked is None
    _cycle(app, reader, _et(2026, 11, 30, 20, 0))
    assert app.dashboard.quote is None, "the 19:59 quote stood all night"
    view = app.dashboard.view
    assert view.quote is None
    assert isinstance(view.quote_not_asked, str) and view.quote_not_asked.startswith("not asked: outside the extended session of Mon 30 Nov")
    _cycle(app, reader, _et(2026, 12, 1, 4, 0))
    assert app.dashboard.quote is not None and app.dashboard.quote_not_asked is None
    assert app.dashboard.view.quote_not_asked is None


def test_a_skipped_cycle_was_noted_as_a_price(app):
    """Unknown is not zero and an old price is not a fresh one: a cycle that does not ask notes NOTHING into the spot rotation (no reading, never a
    zero and never the last quote carried), even on a quote that would vote if it were asked."""
    app.spot_rotation = RotatingSpot()
    in_session = _et(2026, 11, 30, 10, 30)
    reader = _Reader(lambda at: _quote(at, extended=None, session="Market open"))
    _cycle(app, reader, in_session)
    assert [r.source for r in app.spot_rotation.fresh(in_session)] == ["stockanalysis"], "the in-session quote must still vote"
    night = _et(2026, 11, 30, 23, 0)
    app.spot_rotation = RotatingSpot()
    _cycle(app, reader, night)
    assert app.spot_rotation.fresh(night) == []
    assert reader.calls == [in_session], "the night cycle asked the quote"
    assert app.dashboard.quote is None


def test_a_failed_first_ask_at_four_said_not_asked(app):
    """The 03:59 cycle wrote a reason. At 04:00 the reader raises: the state must say "asked, no reading" (None), not "not asked". Writing the flag AFTER
    the call leaves the night's reason standing and the page says "closed" at 04:00 when the bot is open and failing."""
    reader = _Reader(None)
    _cycle(app, reader, _et(2026, 12, 1, 3, 59))
    assert isinstance(app.dashboard.quote_not_asked, str)
    reader.raises = True
    _cycle(app, reader, _et(2026, 12, 1, 4, 0))
    assert reader.calls == [_et(2026, 12, 1, 4, 0)]
    assert app.dashboard.quote_not_asked is None, "the night's reason stood after the 04:00 ask failed"
    body = TestClient(create_app(app.dashboard)).get("/api/quote").json()
    assert body.get("asked") is not False and body == {
        "available": False, "note": "no quote yet; the quote is asked each cycle inside the exchange's extended session"}, body


def test_the_quote_gate_wrote_a_line_every_cycle(app, caplog):
    """Ten cycles from 19:00 to 05:00 ET: exactly three ``stockanalysis quote:`` lines, at the first cycle, at 20:00 and at 04:00. A line is written
    when the state FLIPS, on the boolean and not on the sentence (the sentence changes at midnight), and never starts with ``premarket: ``."""
    reader = _Reader(lambda at: _quote(at, extended=383.0, session="After-hours"))
    caplog.set_level(logging.INFO, logger="tbot.app")
    clocks = [_et(2026, 11, 30, 19, 0), _et(2026, 11, 30, 19, 30), _et(2026, 11, 30, 19, 59), _et(2026, 11, 30, 20, 0),
              _et(2026, 11, 30, 20, 1), _et(2026, 11, 30, 23, 0), _et(2026, 12, 1, 0, 30), _et(2026, 12, 1, 3, 59),
              _et(2026, 12, 1, 4, 0), _et(2026, 12, 1, 5, 0)]
    for at in clocks:
        _cycle(app, reader, at)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("stockanalysis quote:")]
    assert len(lines) == 3, lines
    assert lines[0].startswith("stockanalysis quote: asked: inside the extended session of Mon 30 Nov, 04:00-20:00 ET")
    assert lines[1].startswith("stockanalysis quote: not asked: outside the extended session of Mon 30 Nov, 04:00-20:00 ET")
    assert lines[2].startswith("stockanalysis quote: asked: inside the extended session of Tue 1 Dec, 04:00-20:00 ET")
    assert not any(r.getMessage().startswith("premarket: ") and "stockanalysis quote" in r.getMessage() for r in caplog.records)


def test_the_boot_never_said_when_the_quote_is_asked(tmp_path, offline_world, capsys):
    """``build()`` writes the rule once, with the state now and the way back; the line is not the state line of a cycle. Read from the console stream,
    not from ``caplog``: ``build`` calls ``configure_logging``, whose ``basicConfig(force=True)`` removes the handlers already on the root logger."""
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
    finally:
        a.close()
    marker = "stockanalysis quote: asked once a cycle only inside the exchange calendar's extended session"
    boot = [m for m in lines if marker in m]
    assert len(boot) == 1, boot
    line = boot[0]
    for needle in ("04:00-20:00 ET on a full trading day", "04:00-17:00 ET on a 13:00 half day", "never on a weekend or a market holiday",
                   "now: ", "Rollback: set ASK_ONLY_IN_EXTENDED_SESSION to False in src/tbot/data/quote.py, then restart."):
        assert needle in line, f"the boot line does not say {needle!r}: {line}"


def test_the_boot_line_with_the_rollback_constant_said_the_old_rule(monkeypatch):
    """With the constant False the boot line says the quote is asked day and night, and does not promise a window."""
    line_fn = getattr(quote_mod, "quote_hours_boot_line", None)
    assert line_fn is not None, "quote.py has no quote_hours_boot_line"
    monkeypatch.setattr(quote_mod, "ASK_ONLY_IN_EXTENDED_SESSION", False)
    off = line_fn(_et(2026, 11, 30, 12, 0))
    assert off == "stockanalysis quote: asked once a cycle, day and night (ASK_ONLY_IN_EXTENDED_SESSION is False).", off
    monkeypatch.setattr(quote_mod, "ASK_ONLY_IN_EXTENDED_SESSION", True)
    on = line_fn(_et(2026, 11, 26, 12, 0))
    assert "the exchange is closed on Thu 26 Nov" in on and on.count("\n") == 0


def test_a_restart_at_six_on_a_holiday_asked_the_second_price(tmp_path, offline_world):
    """A process started on Thanksgiving: the first cycle at 06:00 ET does not ask (the boot asks nothing, the gate has no memory). A start on Mon 30 Nov:
    the first cycle at 06:00 asks once."""
    reader = _Reader(lambda at: _quote(at, extended=383.0))
    for at, expected in ((_et(2026, 11, 26, 6, 0), 0), (_et(2026, 11, 30, 6, 0), 1)):
        a = build({"TBOT_DATA_DIR": str(tmp_path / f"d{expected}"), "TBOT_DRY_RUN": "true"})
        try:
            reader.calls.clear()
            _cycle(a, reader, at)
            assert len(reader.calls) == expected, (at, len(reader.calls))
        finally:
            a.close()


def test_a_second_caller_asked_the_quote_outside_the_gate():
    """``self.quote_reader(`` is called once in ``app.py``, inside ``Application.run_once``, with no argument (``fetch`` must not be handed ``now=``: its
    ``fetched_at`` is the request's own start, the pre-market clock rule). ``quote_client.fetch(`` is called once, inside the ``quote_reader`` closure of
    ``build``. No other module of ``src``, ``scripts`` or ``research`` makes a ``StockAnalysisQuoteClient`` or calls a quote client's ``fetch`` or a
    ``quote_reader`` (N6 of the review: the scan read ``src`` and ``scripts`` only, and the entry said ``research`` too). A name built at run time is
    not seen by this scan.
    It pins what STAYS: it passes on the base too."""
    tree = ast.parse((ROOT / "src/tbot/app.py").read_text())
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def owner(node: ast.AST) -> list[str]:
        names = []
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(node.name)
        return names[::-1]

    readers, fetches = [], []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr == "quote_reader" and isinstance(f.value, ast.Name) and f.value.id == "self":
            readers.append(node)
        if isinstance(f, ast.Attribute) and f.attr == "fetch" and isinstance(f.value, ast.Name) and f.value.id == "quote_client":
            fetches.append(node)
    assert len(readers) == 1 and owner(readers[0])[-2:] == ["Application", "run_once"], [owner(r) for r in readers]
    assert not readers[0].args and not readers[0].keywords, "the reader was handed an argument"
    assert len(fetches) == 1 and owner(fetches[0])[-2:] == ["build", "quote_reader"], [owner(f) for f in fetches]
    assert [k.arg for k in fetches[0].keywords] == [], "fetch was handed now=: fetched_at must stay the request's own start"
    makers, callers = [], []
    # ``src`` and ``scripts`` whole, and the repository's top-level ``research`` folder (N6 of the review). The moved-module folder-walk guard
    # (``test_a_folder_walk_that_read_a_moved_module_still_reads_it``) reads a walk that ends in ``"research"`` by its name, so the walk also names
    # ``src/tbot/shadow_learning/research``, which the walk of ``src`` already covers; the set holds each file once.
    trees = (ROOT / "src", ROOT / "scripts", ROOT / "research", ROOT / "src" / "tbot" / "shadow_learning" / "research")
    for path in sorted({found for tree in trees for found in tree.rglob("*.py")}):
        if path.name == "quote.py" and path.parent.name == "data":
            continue
        text = path.read_text()
        if "StockAnalysisQuoteClient(" in text:
            makers.append(str(path.relative_to(ROOT)))
        if path.name == "app.py" and path.parent.name == "tbot":
            continue
        # a CALL of a quote client's ``fetch`` or of a ``quote_reader`` outside ``app.py``. ``research/controlled_replay/seams.py`` ASSIGNS
        # ``quote_client.fetch`` (an attribute store, not a call) and makes no client: it is not a caller.
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            owner = node.func.value
            name = owner.id if isinstance(owner, ast.Name) else owner.attr if isinstance(owner, ast.Attribute) else ""
            if (node.func.attr == "fetch" and "quote" in name) or node.func.attr == "quote_reader":
                callers.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert makers == ["src/tbot/app.py"], makers
    assert callers == [], f"a second caller asked the quote: {callers} (the scan covers src, scripts and research)"


def test_the_mark_correction_decided_differently_with_the_night_gate(app, monkeypatch):
    """In session the gate says asked, so the old path runs: the same ``dashboard.quote``, the same rotation readings, the same gap against the book's
    spot, with the gate on and off. A change here would be a trading effect, and none is claimed. It pins what STAYS: it passes on the base too
    (the constant is created by ``raising=False`` there)."""
    at = _et(2026, 11, 30, 10, 30)
    results = []
    for constant in (True, False):
        monkeypatch.setattr(quote_mod, "ASK_ONLY_IN_EXTENDED_SESSION", constant, raising=False)
        app.spot_rotation = RotatingSpot()
        reader = _Reader(lambda t: _quote(t, extended=None, session="Market open"))
        _cycle(app, reader, at)
        results.append((app.dashboard.quote, [(r.source, r.price) for r in app.spot_rotation.fresh(at)],
                        app.spot_rotation.gap_against(380.2, at), len(reader.calls),
                        getattr(app.dashboard, "quote_not_asked", None)))
    assert results[0] == results[1], results
    assert results[0][3] == 1 and results[0][1] == [("stockanalysis", 380.0)]


def test_the_night_gate_changed_what_a_cycle_decided(tmp_path, offline_world, monkeypatch):
    """The whole cycle, not only the quote: a fresh application per run, one cycle inside the regular session and one at night, the gate on and off. The
    result of the cycle (level, counts, decisions, orders, exits, discoveries, errors, halt) is the same in both: nothing that decides reads the quote.
    The reader's calls are the new part: one in session, none at night. On the base the result is the same and the night cycle asks, so the test fails
    there on the call count alone (the constant is created by ``raising=False`` there)."""
    def run(clock: dt.datetime, constant: bool, label: str):
        monkeypatch.setattr(quote_mod, "ASK_ONLY_IN_EXTENDED_SESSION", constant, raising=False)
        a = build({"TBOT_DATA_DIR": str(tmp_path / label), "TBOT_DRY_RUN": "true"})
        try:
            reader = _Reader(lambda t: _quote(t, extended=383.0, session="After-hours"))
            result = _cycle(a, reader, clock)
            return ((result.level, result.market_open, result.news_items, result.clusters, result.top_confidence, result.chain_contracts,
                     result.candidates, len(result.decisions), [str(o) for o in result.orders], list(result.exits), list(result.discovered),
                     list(result.venue_mismatches), list(result.errors), result.truncated, result.venue_halt), len(reader.calls))
        finally:
            a.close()

    for name, clock in (("session", _et(2026, 11, 30, 10, 30)), ("night", _et(2026, 11, 30, 23, 0))):
        gated, gated_calls = run(clock, True, f"{name}-on")
        old, old_calls = run(clock, False, f"{name}-off")
        assert gated == old, f"a cycle at the {name} decided differently with the quote gate on: {gated} against {old}"
        assert old_calls == 1
        assert gated_calls == (1 if name == "session" else 0)


def test_a_quote_not_asked_at_night_turned_its_health_row_dead(app, monkeypatch):
    """The quote is not a source-health row (it uses its own client, not the Fetcher that records health), so a night with no asks cannot make any row
    stale, DEGRADED or DEAD and cannot move the capability level. No registry name is the quote; night cycles with the gate on and off leave the same
    statuses and the same level. It pins what STAYS: it passes on the base too."""
    names = [n for n in app.registry.statuses(_et(2026, 11, 30, 23, 0))]
    assert names and not [n for n in names if "quote" in n.lower() or "stockanalysis" in n.lower()], names
    outcomes = []
    for constant in (True, False):
        monkeypatch.setattr(quote_mod, "ASK_ONLY_IN_EXTENDED_SESSION", constant, raising=False)
        at = _et(2026, 11, 30, 23, 0)
        result = _cycle(app, _Reader(None), at)
        outcomes.append((result.level, {n: s for n, s in app.registry.statuses(at).items()}))
    assert outcomes[0] == outcomes[1], outcomes


# ------------------------------------------------------------------------------------------------ the field and the route
def test_the_not_asked_field_was_written_and_never_declared():
    """An undeclared attribute is fine to write and an AttributeError to read (tests/test_merge_gaps.py). ``quote_not_asked`` is a field of the
    dashboard state and of the cycle view, defaults to None, and ``_capture_view`` copies it onto the view."""
    state_fields = DashboardState.__dataclass_fields__
    view_fields = CycleView.__dataclass_fields__
    assert "quote_not_asked" in state_fields and state_fields["quote_not_asked"].default is None
    assert "quote_not_asked" in view_fields and view_fields["quote_not_asked"].default is None
    state = DashboardState(config={"symbol": "TSLA"})
    assert state.quote_not_asked is None
    state.quote_not_asked = "not asked: for a test"
    assert state.view.quote_not_asked == "not asked: for a test"


def _client(*, quote=None, not_asked=None) -> TestClient:
    state = DashboardState(config={"symbol": "TSLA"})
    state.quote = quote
    state.quote_not_asked = not_asked
    return TestClient(create_app(state))


def test_the_route_said_nothing_about_a_quote_not_asked_by_design():
    """With no quote and a reason, ``/api/quote`` serves ``asked: false`` with the reason and the calendar's regular-session flag, and no price key at
    all: nothing a reader could draw as a close, an extended print or a last price."""
    why = "not asked: the exchange is closed on Thu 26 Nov (exchange calendar); asked again from 04:00 ET Fri 27 Nov"
    body = _client(not_asked=why).get("/api/quote").json()
    assert body["available"] is False and body["asked"] is False and body["why"] == why, body
    assert isinstance(body["regular_session_now"], bool)
    for key in ("close", "extended", "last", "session", "extended_at", "age_s"):
        assert key not in body, f"a not-asked payload carries {key!r}"


def test_the_route_said_the_quote_is_fetched_each_cycle_at_night():
    """The "no quote yet" note said the underlying "is fetched each cycle": false at night since N1. It names the window, and carries no ``asked``
    key: before the first cycle nobody knows whether it was asked."""
    body = _client().get("/api/quote").json()
    assert body == {"available": False,
                    "note": "no quote yet; the quote is asked each cycle inside the exchange's extended session"}, body
    for bad in ("", None, 5, []):
        again = _client(not_asked=bad).get("/api/quote").json()
        assert "asked" not in again, (bad, again)


def test_a_quote_that_exists_was_overruled_by_a_stale_reason():
    """A real quote wins over a reason left in the field: ``asked: false`` is served only when there is NO quote. It pins what STAYS: it passes on the
    base too."""
    q = _quote(_et(2026, 11, 30, 10, 30), extended=383.0)
    body = _client(quote=q, not_asked="not asked: left over").get("/api/quote").json()
    assert body["available"] is True and "asked" not in body and body["extended"] == 383.0, body


def test_a_route_that_read_the_state_flag_beside_the_views_quote_said_no_reading():
    """At 04:00:05 the loop has cleared the flag for the 04:00 cycle but the published view is still the 03:59 one (quote None, not asked). A route that
    read the STATE's flag beside the VIEW's quote would pair the two and draw "no reading" for a minute. The reason travels on the view."""
    state = DashboardState(config={"symbol": "TSLA"})
    state.quote = None
    state.quote_not_asked = "not asked: outside the extended session"
    state.publish_cycle(CycleResult(at=_et(2026, 12, 1, 3, 59), level=Level.L4_FULL, market_open=False),
                        marks={}, snapshot=None, clusters=[])
    state.quote_not_asked = None                      # the 04:00 cycle has begun; its view is not published yet
    body = TestClient(create_app(state)).get("/api/quote").json()
    assert body.get("asked") is False and body["why"] == "not asked: outside the extended session", body


# ------------------------------------------------------------------------------------------------ the chip
def _chip(payload: dict) -> dict:
    from tests.test_the_header_said_no_trades_while_the_bot_was_trading import _chip as chip
    return chip(payload)


NOT_ASKED = {"available": False, "asked": False, "regular_session_now": False,
             "why": "not asked: the exchange is closed on Thu 26 Nov (exchange calendar); asked again from 04:00 ET Fri 27 Nov"}


def test_the_page_drew_the_overnight_close_as_a_live_price():
    """A not-asked payload draws a plain grey chip, no price and no dollar sign: the last price asked is not current. The title carries the reason and
    says what the TSLA chip shows at night: the book's last price and its age (N10 of the review: it said "the live price", and at night no live source
    answers)."""
    out = _chip(NOT_ASKED)
    assert out["textContent"] == "extended hours: closed, not asked", out
    assert out["className"] == "chip" and out["hidden"] is False, out
    assert "$" not in out["textContent"]
    assert out["title"].startswith(NOT_ASKED["why"]) and out["title"].endswith("The TSLA chip to the left shows the book's last price and its age."), out["title"]


def test_the_page_called_a_quote_not_asked_by_design_a_failure():
    """"Not asked" is a state, not a fault: never the amber "no reading", never ``warn`` or ``dead``. The old payload with no ``asked`` key is still the
    amber "no reading" (before the first cycle, or a failed ask)."""
    for payload in (NOT_ASKED, {**NOT_ASKED, "why": ""}, {k: v for k, v in NOT_ASKED.items() if k != "why"}):
        out = _chip(payload)
        assert "no reading" not in out["textContent"], out
        assert "warn" not in out["className"] and "dead" not in out["className"], out
        assert out["textContent"] == "extended hours: closed, not asked"
    blank = {k: v for k, v in NOT_ASKED.items() if k != "why"}
    assert _chip(blank)["title"].startswith("not asked by design"), _chip(blank)["title"]
    still = _chip({"available": False, "note": "no quote yet"})
    assert still["textContent"] == "extended hours: no reading" and "warn" in still["className"], still
    assert _chip(None)["textContent"] == "extended hours: no reading"
    # an ordinary price is drawn as before: a quote with an extended print is not touched by the new branch
    drawn = _chip({"available": True, "session": "Pre-market", "extended": 383.2, "extended_change": 0.2, "extended_change_pct": 0.05,
                   "age_s": 20, "is_stale": False, "regular_session_now": False, "close": 380.0})
    assert drawn["textContent"].startswith("pre-market $383.20")


def _chip_strict(payload: dict) -> dict:
    """``renderQuote`` lifted with ``$`` and ``ago`` only, against an element whose ``innerHTML`` throws when assigned: a chip that puts a server string
    through markup fails here whatever it escapes."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    src = script_source()
    fn = re.search(r"function renderQuote\(.*?\n\}", src, re.S)
    ago = re.search(r"^const ago=.*$", src, re.M)
    assert fn and ago
    prog = f"""
const el = {{textContent:"", className:"", title:"", hidden:true}};
Object.defineProperty(el, "innerHTML", {{set(v){{ throw new Error("innerHTML assigned: " + v); }}}});
const $ = (id) => el;
{ago.group(0)}
{fn.group(0)}
renderQuote({json.dumps(payload)});
console.log(JSON.stringify({{textContent: el.textContent, className: el.className, title: el.title, hidden: el.hidden}}));
"""
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_a_server_string_in_the_not_asked_reason_reached_the_page_as_markup():
    """The reason is a server string. It is set with ``title`` (an attribute) and ``textContent``, never through ``innerHTML``: a hostile reason is
    drawn as text. ``renderQuote`` stays self-contained (three tests lift it with ``$`` and ``ago`` only), so it has no ``esc`` to call; the DOM
    properties never parse markup, and escaping here would double-escape a real ampersand."""
    hostile = '<img src=x onerror="alert(1)"><script>alert(2)</script> & "quoted"'
    out = _chip_strict({**NOT_ASKED, "why": hostile})
    assert out["textContent"] == "extended hours: closed, not asked"
    assert out["title"].startswith(hostile), out["title"]
    body = re.search(r"function renderQuote\(.*?\n\}", script_code(), re.S).group(0)
    assert ".innerHTML" not in body and "insertAdjacentHTML" not in body, "renderQuote draws through markup"
    for bad in (None, 7, ["a"], {"a": 1}):
        assert _chip_strict({**NOT_ASKED, "why": bad})["title"].startswith("not asked by design"), bad


def test_the_page_read_the_new_keys_of_the_quote_route():
    """Each key the route serves for the not-asked state is READ by ``renderQuote`` (the guard of ``test_the_new_page_against_the_old_api``
    keeps ``regular_session_now``; this holds the two new ones positively): ``.asked`` and ``.why``."""
    body = re.search(r"function renderQuote\(.*?\n\}", script_code(), re.S).group(0)
    assert re.search(r"\bq\.asked\b", body) and re.search(r"\bq\.why\b", body), body[:400]


def test_the_stale_comment_on_the_chip_still_said_the_vendor_quotes_nothing_at_night():
    """The comment of the ``q.extended==null`` branch said "between about 20:00 and 04:00 ET this vendor quotes nothing": since N1 the bot does not ask
    then, and the branch no longer describes the night. The sentence is gone; the branch stays for an answer with no extended print inside the window."""
    body = re.search(r"function renderQuote\(.*?\n\}", script_source(), re.S).group(0)
    flat = " ".join(body.replace("//", " ").split())
    assert "between about 20:00 and 04:00 ET this vendor quotes nothing" not in flat
    assert "N1" in flat and "extended session" in flat, "the branch comment does not say why the night has its own state"


def test_the_route_docstring_said_the_vendors_flag_goes_false_overnight():
    """``/api/quote``'s docstring said the vendor's own flag goes false overnight; ``quote.py`` measured on 9 Sep 2026 that it never drops. The
    docstring says the quote is asked only inside the extended session and that a night has no quote at all."""
    text = (ROOT / "src/tbot/web/api.py").read_text()
    start = text.index('    @app.get("/api/quote")')
    doc = text[start:start + 2200]
    assert "the vendor's own flag goes false" not in doc
    assert "only inside the exchange" in doc and "extended session" in doc


# ------------------------------------------------------------------------------------------------ fix round 1 (26 Nov 2026, after the review)
def test_a_gate_that_raised_refused_the_quote_in_session(app, monkeypatch, caplog):
    """The gate's own ``except`` ("A fault in the gate asks (today's behaviour)") had no test: a build whose ``except`` returned "not asked" passed every
    other test (mutant M13 of the review). In session the quote is the one check on Webull's TSLA price, so a fault in the gate must leave it ASKED.
    ``quote_ask`` never raises, so this makes it raise: the cycle asks the reader, leaves no reason on the dashboard, writes one INFO line that says the
    gate failed, and the same holds at night (fail open)."""
    def broken(_at):
        raise RuntimeError("the calendar fell over")

    monkeypatch.setattr("tbot.app.quote_ask", broken)
    caplog.set_level(logging.INFO, logger="tbot.app")
    reader = _Reader(lambda at: _quote(at, extended=None, session="Market open"))
    _cycle(app, reader, _et(2026, 11, 30, 10, 30))
    assert reader.calls == [_et(2026, 11, 30, 10, 30)], "a gate that raised refused the quote in session"
    assert app.dashboard.quote is not None and app.dashboard.quote_not_asked is None
    _cycle(app, reader, _et(2026, 11, 30, 23, 0))
    assert len(reader.calls) == 2, "a gate that raised refused the quote at night: it must fail open"
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("stockanalysis quote:")]
    assert lines == ["stockanalysis quote: asked: the quote gate failed"], lines


def test_a_first_cycle_at_night_wrote_no_state_line(app, caplog):
    """The state line is written at the first cycle of a process and at each flip. A process that starts at night (a restart, a boot on a holiday) must
    say "not asked" at its first cycle: go-live check (2) of the entry relies on it, and tonight's restart is such a cycle. A field that starts at
    ``False`` writes nothing there (mutant M34 of the review), and the first line would come at 04:00. The second night cycle writes nothing."""
    caplog.set_level(logging.INFO, logger="tbot.app")
    reader = _Reader(lambda at: _quote(at, extended=383.0, session="After-hours"))
    _cycle(app, reader, _et(2026, 11, 30, 23, 0))
    _cycle(app, reader, _et(2026, 11, 30, 23, 1))
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("stockanalysis quote:")]
    assert len(lines) == 1, lines
    assert lines[0].startswith("stockanalysis quote: not asked: outside the extended session of Mon 30 Nov, 04:00-20:00 ET (exchange calendar); "
                               "asked again from 04:00 ET Tue 1 Dec"), lines[0]
    assert reader.calls == []


def test_a_night_cycle_left_the_last_quote_read_time_standing(app):
    """``_quote_read_s`` is the last cycle's measured read time, and it is ``None`` in a cycle that did not ask the quote (the field's docstring says so).
    A step that does not reset it at its top leaves the previous cycle's number standing (mutant M15 of the review); the pre-market clock then adds a
    read time to a quote that was not read."""
    reader = _Reader(lambda at: _quote(at, extended=None, session="Market open"))
    _cycle(app, reader, _et(2026, 11, 30, 10, 30))
    assert app._quote_read_s is not None, "an asked cycle must record its read time"
    _cycle(app, reader, _et(2026, 11, 30, 23, 0))
    assert app._quote_read_s is None, "a cycle that did not ask the quote left the last read time standing"


def test_the_route_dropped_the_session_flag_of_a_not_asked_payload():
    """``regular_session_now`` of the not-asked payload is the exchange calendar's, per request, and the chip reads it (the in-session old view, F2 of
    the review). A route that served a constant (mutant M40: false) hid that from the page and every other test passed: the key had no reader in the
    branch. Frozen at 12:00 ET on a trading day it is true; at 17:00 ET the same day, and on the 13:00 half day at 13:30 ET, it is false."""
    from freezegun import freeze_time

    client = _client(not_asked="not asked: outside the extended session of Mon 28 Sep, 04:00-20:00 ET (exchange calendar); asked again from 04:00 ET Tue 29 Sep")
    client.get("/api/quote")                      # warm every lazy import
    for when, expected in (("2026-09-28 16:00:00", True), ("2026-09-28 21:00:00", False), ("2026-11-27 18:30:00", False), ("2026-11-27 16:30:00", True)):
        with freeze_time(when):
            body = client.get("/api/quote").json()
        assert body["available"] is False and body["asked"] is False, body
        assert body["regular_session_now"] is expected, (when, body)


def test_the_page_drew_closed_in_the_regular_session_for_an_old_view():
    """A loop that stopped at night keeps the night's view: ``/api/quote`` then says ``asked: false`` while the regular session is ON. The chip said
    "extended hours: closed, not asked" in plain grey, and its title promised an ask at a 04:00 that had passed. In the regular session a not-asked
    answer is an OLD view (the bot should be asking every cycle): the chip is amber and says so, never "closed" and never hidden (CLAUDE.md section 7:
    stale data is always visibly stale). The reason stays in the title, with the words that the view is old."""
    out = _chip({**NOT_ASKED, "regular_session_now": True})
    assert out["hidden"] is False, out
    assert out["className"] == "chip warn", out
    assert "closed" not in out["textContent"] and "not asked" in out["textContent"] and "old" in out["textContent"], out["textContent"]
    assert "$" not in out["textContent"]
    assert out["title"].startswith(NOT_ASKED["why"]), out["title"]
    assert "regular session is on" in out["title"] and "old" in out["title"], out["title"]
    # the night is unchanged: a flag that is false, absent or not a boolean draws the grey "closed" chip
    for flag in (False, None, "yes", 1):
        night = _chip({**NOT_ASKED, "regular_session_now": flag})
        assert night["className"] == "chip" and night["textContent"] == "extended hours: closed, not asked", (flag, night)
    gone = _chip({k: v for k, v in NOT_ASKED.items() if k != "regular_session_now"})
    assert gone["className"] == "chip" and gone["textContent"] == "extended hours: closed, not asked", gone


def test_a_server_string_in_the_old_view_reason_reached_the_page_as_markup():
    """The old-view branch (the regular session is on and the answer says not asked) sets the reason as a ``title`` property and fixed words as
    ``textContent``, never through ``innerHTML``: against an element whose ``innerHTML`` throws, a hostile reason is drawn as text."""
    hostile = '<img src=x onerror="alert(1)"><script>alert(2)</script> & "quoted"'
    out = _chip_strict({**NOT_ASKED, "regular_session_now": True, "why": hostile})
    assert out["className"] == "chip warn" and out["title"].startswith(hostile), out
    for bad in (None, 7, ["a"], {"a": 1}):
        assert _chip_strict({**NOT_ASKED, "regular_session_now": True, "why": bad})["title"].startswith("not asked by design"), bad


def test_the_night_title_called_the_tsla_chip_the_live_price():
    """At night no live source answers (``/api/market`` serves ``realtime_spot: null``), so the TSLA chip shows the BOOK's last price in amber with its
    age. The not-asked title said "The live price is the TSLA chip to the left" (a sentence the old stale branch also carried, which was shown now and then
    and is shown every night and weekend since N1). It says what the chip shows."""
    body = re.search(r"function renderQuote\(.*?\n\}", script_source(), re.S).group(0)
    branch = body[:body.index("// A quote that did not answer")]
    flat = " ".join(branch.replace("//", " ").split())
    assert "The live price is the TSLA chip to the left" not in flat, "the not-asked branch still calls the TSLA chip the live price"
    assert flat.count("The TSLA chip to the left shows the book's last price and its age.") >= 2, flat


def test_a_text_said_the_quote_is_read_every_cycle_after_n1():
    """Two sentences of ``app.py`` still said the quote is read "every cycle": in ``build`` ("the quote reader is the very one the loop calls every
    cycle, so the recorder adds no request") and in the ``premarket`` field ("writers that already run every cycle (the quote the cycle fetched ...)").
    Both stay true inside the call window and are false at night; the builder had changed the same words in ``config.py`` and ``spot.py``."""
    text = " ".join((ROOT / "src/tbot/app.py").read_text().replace("# ", " ").split())
    assert "the very one the loop calls every cycle" not in text
    assert "the quote the cycle fetched, the engine's clusters" not in text, "the docstring still lists the quote with no word on the window"
    assert "the very one the loop calls once a cycle inside the exchange's extended session" in text
    assert "writers that already run every cycle (the quote the cycle fetched inside the extended session" in text


def test_the_count_of_the_night_asks_had_no_cutoff_in_the_docstrings():
    """Two docstrings gave "7,812 of the 14,768" with no cutoff, beside an entry that says 7,973 of 14,929 to 17:22 ET: one claim, two sets of numbers,
    and no word on where the count stops (N5 of the review). Both docstrings carry the entry's figures and the cutoff, and name the brief's figures as the
    brief's."""
    quote_doc = ast.get_docstring(ast.parse((ROOT / "src/tbot/data/quote.py").read_text())) or ""
    this_doc = ast.get_docstring(ast.parse(pathlib.Path(__file__).read_text())) or ""
    for name, doc in (("quote.py", " ".join(quote_doc.split())), ("this test file", " ".join(this_doc.split()))):
        assert "7,973" in doc and "14,929" in doc and "17:22 ET" in doc and "53.4%" in doc, f"the docstring of {name} does not carry the cutoff count"
        assert "7,812 of the 14,768" not in doc, f"the docstring of {name} still gives the count with no cutoff"
