"""A model is called only while the exchange is in its regular session.

Build group L1 LLM-GATE, the hours half. The operator's first constraint is that a
model works only during regular trading hours, and these tests hold the gate to
it by construction. Every test is named after the mistake it prevents, and was
mutation-proven: the defect reinstated, the named test watched failing.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect
import logging
import os
import pathlib
import re

import httpx
import pytest
import respx
from _llm_gate_support import (
    CHAT_URL,
    MIMO,
    build_rig,
    chat_reply_body,
    chat_request,
    egress_request,
    et,
    settings,
)

from tbot.llm import hours
from tbot.llm.client import OpenRouterClient, ReplyStatus
from tbot.llm.gate import Admission, LiveGate, Refusal, Ticket
from tbot.llm.hours import HoursReason, Use
from tbot.llm.pinned import Route

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
FRIDAY_3_JUL = dt.date(2026, 7, 3)          # a full closure, not a half day
THANKSGIVING_FRIDAY = dt.date(2026, 11, 27)  # 13:00 close
CHRISTMAS_EVE = dt.date(2026, 12, 24)        # 13:00 close


def _ticket(when: dt.datetime, use: Use = Use.NEWS) -> Ticket:
    return Ticket(call_key="t", market_date=when.date(), model_id=MIMO, route=Route.CHAT,
                  use=use, sent_at_utc=when.astimezone(dt.UTC))


# ----------------------------------------------------------------- the outer wall
@pytest.mark.parametrize("when, refusal", [
    (et(3, 59, 59), Refusal.NOT_RTH),                                   # the 06:00 boot
    (et(3, 59, 59, micro=900_000), Refusal.NOT_RTH),               # a tenth of a second early
    (et(10, 0, day=dt.date(2026, 10, 10)), Refusal.NO_SESSION),    # a Saturday
    (et(10, 0, day=FRIDAY_3_JUL), Refusal.NO_SESSION),             # Independence Day observed
    (et(10, 0, day=dt.date(2026, 11, 26)), Refusal.NO_SESSION),    # Thanksgiving
])
def test_a_model_call_before_the_open_was_sent(tmp_path, monkeypatch, when, refusal):
    rig = build_rig(tmp_path, monkeypatch, now=when, day=when.date())
    assert hours.rth_open(when) is False

    admission = rig.gate.admit(egress_request())
    assert (admission.ok, admission.refusal) == (False, refusal)
    assert rig.rows("state='RESERVED'") == [], "nothing was reserved for a closed market"
    # The send-time check refuses it too: a ticket that outlived its window is not sent.
    assert rig.gate.recheck(_ticket(when)).refusal in (Refusal.NOT_RTH, Refusal.NO_SESSION)


def test_a_model_call_in_the_session_is_admitted(tmp_path, monkeypatch):
    """The control for the test above: the same request, ten minutes into a normal
    session, goes through. Without it a gate that refused everything would pass."""
    rig = build_rig(tmp_path, monkeypatch, now=et(9, 40))
    admission = rig.gate.admit(egress_request())
    assert admission.ok, admission
    assert rig.rows("state='RESERVED'")


def test_a_model_call_at_the_closing_second_was_sent():
    assert hours.rth_open(et(15, 59, 59, micro=999_000)) is True
    assert hours.rth_open(et(16, 0, 0)) is False, "the session is half-open: 16:00:00 is shut"
    assert hours.check(et(16, 0, 0), Use.NEWS, 30.0).reason is HoursReason.NOT_RTH
    # The last instant of the session is inside the wall and outside every window.
    inside_wall = hours.check(et(15, 59, 59, micro=999_000), Use.NEWS, 30.0)
    assert inside_wall.reason is HoursReason.OUTSIDE_USE_WINDOW


@pytest.mark.parametrize("day", [THANKSGIVING_FRIDAY, CHRISTMAS_EVE])
def test_the_model_window_used_sixteen_hundred_on_an_early_close(day):
    assert hours.rth_open(et(12, 59, 59, day=day)) is True
    assert hours.rth_open(et(13, 0, 0, day=day)) is False
    # 12:45 is inside the session and after the news window, which ends at 12:30.
    late = hours.check(et(12, 45, day=day), Use.NEWS, 30.0)
    assert (late.ok, late.reason) == (False, HoursReason.OUTSIDE_USE_WINDOW)
    assert hours.check(et(12, 29, 59, day=day), Use.NEWS, 30.0).ok
    assert hours.check(et(12, 30, day=day), Use.DRIVE, 30.0).reason is \
        HoursReason.OUTSIDE_USE_WINDOW


def test_the_model_gate_used_a_fixed_utc_offset():
    # The clock changed on 1 Nov 2026: 04:00 ET is 08:00Z before it and 09:00Z after.
    after = dt.date(2026, 11, 2)
    utc = dt.UTC
    assert hours.rth_open(dt.datetime(2026, 11, 2, 9, 0, tzinfo=utc)) is True
    assert hours.rth_open(dt.datetime(2026, 11, 2, 8, 59, tzinfo=utc)) is False
    assert hours.rth_open(dt.datetime(2026, 10, 30, 8, 0, tzinfo=utc)) is True
    assert hours.rth_open(dt.datetime(2026, 10, 30, 7, 59, tzinfo=utc)) is False
    # 16:00 ET is 21:00Z after the change and 20:00Z before it.
    assert hours.rth_open(dt.datetime(2026, 11, 2, 20, 59, 59, tzinfo=utc)) is True
    assert hours.rth_open(dt.datetime(2026, 11, 2, 21, 0, tzinfo=utc)) is False
    assert hours.rth_open(dt.datetime(2026, 10, 30, 19, 59, 59, tzinfo=utc)) is True
    assert hours.rth_open(dt.datetime(2026, 10, 30, 20, 0, tzinfo=utc)) is False
    assert after.isoformat() == "2026-11-02"


def test_no_fixed_utc_offset_appears_anywhere_in_the_model_layer():
    """The structural half: a source scan, because a hard-coded offset is right for
    half of the year and nothing about it looks wrong in a test written in June."""
    offenders = []
    for path in sorted((SRC / "llm").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call):
                name = (node.func.attr if isinstance(node.func, ast.Attribute)
                        else getattr(node.func, "id", ""))
                if name == "timezone" and any(
                        isinstance(a, ast.Call) for a in node.args):
                    offenders.append(f"{path.name}:{node.lineno}: timezone(timedelta(...))")
                if name == "timedelta":
                    for kw in node.keywords:
                        if kw.arg == "hours":
                            try:
                                value = ast.literal_eval(kw.value)
                            except ValueError:
                                continue
                            if value in (4, 5, -4, -5):
                                offenders.append(f"{path.name}:{node.lineno}: hours={value}")
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and re.search(r"[+-]0[45]:?00", node.value)):
                offenders.append(f"{path.name}:{node.lineno}: {node.value[:30]!r}")
    assert not offenders, offenders


# --------------------------------------------------------------- a bad timestamp
def test_a_naive_timestamp_opened_the_model_gate(tmp_path, monkeypatch, caplog):
    rig = build_rig(tmp_path, monkeypatch)
    naive = dt.datetime(2026, 10, 5, 10, 0)           # 10:00, in no zone at all
    monkeypatch.setattr(hours, "wall_now", lambda: naive)
    with caplog.at_level(logging.ERROR, logger="tbot.llm.hours"):
        admission = rig.gate.admit(egress_request())
    assert (admission.ok, admission.refusal) == (False, Refusal.NAIVE_TIMESTAMP)
    assert any("naive" in r.message for r in caplog.records if r.levelno >= logging.ERROR)
    assert rig.rows() == [], "a refusal for a naive timestamp writes no row"
    assert hours.rth_open(naive) is False
    assert hours.check(naive, Use.NEWS, 30.0).reason is HoursReason.NAIVE_TIMESTAMP


def test_an_unreadable_calendar_opened_the_model_gate(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)

    def broken(_day):
        raise RuntimeError("the calendar has no data for this year")

    monkeypatch.setattr(hours, "session_for", broken)
    admission = rig.gate.admit(egress_request())
    assert (admission.ok, admission.refusal) == (False, Refusal.CALENDAR_UNREADABLE)
    assert hours.rth_open(et(10, 0)) is False
    assert hours.check(et(10, 0), Use.NEWS, 30.0).reason is HoursReason.CALENDAR_UNREADABLE


def test_the_hours_gate_read_the_snapshot_clock_not_the_wall_clock(tmp_path, monkeypatch):
    """Nothing a caller holds -- the snapshot's ingest time above all -- can open the
    gate, because the gate takes no time from a caller at all."""
    assert list(inspect.signature(LiveGate.admit).parameters) == ["self", "req"]
    assert list(inspect.signature(LiveGate.recheck).parameters) == ["self", "ticket"]
    # A request built from an in-session snapshot is still refused by a 06:00 wall clock.
    rig = build_rig(tmp_path, monkeypatch, now=et(3, 59, 59))
    request = egress_request()
    assert not hasattr(request, "now") and "snapshot" not in str(request.body)
    assert rig.gate.admit(request).refusal is Refusal.NOT_RTH


# ------------------------------------------------- send-time re-check and retries
class _AdvanceAfterAdmit:
    """A gate that admits as the real one does and then lets time pass, as a request
    does while it waits in a pool behind four slow ones."""

    def __init__(self, gate, clock, to):
        self._gate, self._clock, self._to = gate, clock, to

    def admit(self, req):
        admission = self._gate.admit(req)
        self._clock.set(self._to)
        return admission

    def __getattr__(self, name):
        return getattr(self._gate, name)


@respx.mock
def test_a_request_queued_before_the_close_was_sent_after_it(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(15, 29, 58))
    route = respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=chat_reply_body()))
    client = OpenRouterClient("k", _AdvanceAfterAdmit(rig.gate, rig.clock, et(15, 30, 1)),
                              timeout_s=5.0)
    try:
        reply = client.send(chat_request(call_key="queued"))
    finally:
        client.close()
    assert route.call_count == 0, "a request that outlived its window went to the wire"
    assert (reply.status, reply.refusal) == (ReplyStatus.REFUSED, Refusal.OUTSIDE_USE_WINDOW)
    row = rig.rows("call_key='queued'")[0]
    assert row["state"] == "RELEASED", "the reservation was left standing"


@respx.mock
def test_a_retry_that_began_inside_the_window_was_sent_outside_it(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(15, 29, 58))
    route = respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=chat_reply_body()))
    client = OpenRouterClient("k", rig.gate, timeout_s=5.0)
    try:
        first = client.send(chat_request(call_key="s#1", attempt=1))
        assert first.status is ReplyStatus.OK
        rig.clock.set(et(15, 30, 1))
        second = client.send(chat_request(call_key="s#2", attempt=2))
    finally:
        client.close()
    assert route.call_count == 1, "the second attempt was sent although it began after the window"
    assert second.refusal is Refusal.OUTSIDE_USE_WINDOW


# ------------------------------------------------------ the flatten and the clock
def test_a_model_call_was_bought_for_an_answer_the_flatten_made_ungradable():
    from tbot.config import DEFAULTS
    from tbot.risk.exits import ExitRules

    rules = ExitRules()
    flatten = rules.close_before_end_min + rules.pre_release_extra_flatten_min
    assert flatten <= hours.MIN_WINDOW_END_MARGIN_MIN
    assert DEFAULTS["llm_window_end_margin_min"] >= flatten

    # News and drive reads stop at close - 30: 15:30 on a normal day, 12:30 on a 13:00 close.
    for use in (Use.NEWS, Use.DRIVE):
        assert hours.check(et(15, 29, 59), use, 30.0).ok
        assert hours.check(et(15, 30, 0), use, 30.0).reason is HoursReason.OUTSIDE_USE_WINDOW
        assert hours.check(et(12, 29, 59, day=CHRISTMAS_EVE), use, 30.0).ok
        assert hours.check(et(12, 30, 0, day=CHRISTMAS_EVE), use, 30.0).reason is \
            HoursReason.OUTSIDE_USE_WINDOW
    # A margin of zero is not a setting: the layer is OFF with the reason.
    for bad in (0.0, 10.0, 29.9):
        cfg = settings(llm_window_end_margin_min=bad)
        assert not cfg.armed and "llm_window_end_margin_min" in cfg.off_reason


def test_the_canary_window_is_the_first_half_hour_only():
    assert hours.check(et(9, 30), Use.CANARY, 30.0).ok
    assert hours.check(et(9, 59, 59), Use.CANARY, 30.0).ok
    assert hours.check(et(10, 0, 0), Use.CANARY, 30.0).reason is HoursReason.OUTSIDE_USE_WINDOW
    assert hours.check(et(10, 0), Use.LEGACY, 30.0).reason is HoursReason.OUTSIDE_USE_WINDOW


def test_a_clock_an_hour_off_kept_the_model_gate_open(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    # Within a minute of the wall clock: ignored.
    rig.gate.observe_server_date("Mon, 05 Oct 2026 14:00:30 GMT", et(10, 0))
    assert rig.gate.admit(egress_request(call_key="a")).ok

    # An unparseable or absent header says nothing, and is counted.
    rig.gate.observe_server_date("not a date", et(10, 0))
    rig.gate.observe_server_date(None, et(10, 0))
    assert rig.gate.status()["date_header_ignored"] == 2
    assert rig.gate.admit(egress_request(call_key="b")).ok

    # An hour off closes the account for the market date.
    rig.gate.observe_server_date("Mon, 05 Oct 2026 15:00:00 GMT", et(10, 0))
    admission = rig.gate.admit(egress_request(call_key="c"))
    assert (admission.ok, admission.refusal) == (False, Refusal.ACCOUNT_PAUSED)
    assert "CLOCK_SKEW" in admission.detail
    assert rig.states()["account/account/CLOCK_SKEW"]


# --------------------------------------------------------- the owner and the kill file
def test_a_process_that_was_not_the_owner_called_the_model(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, owner=False)
    assert rig.gate.admit(egress_request()).refusal is Refusal.NOT_OWNER
    assert rig.gate.recheck(_ticket(et(10, 0))).refusal is Refusal.NOT_OWNER
    # The proof is required: a gate that could be built without one would default open.
    parameter = inspect.signature(LiveGate).parameters["owner_proof"]
    assert parameter.default is inspect.Parameter.empty
    rig.owner["ok"] = True
    assert rig.gate.admit(egress_request()).ok

    def raising():
        raise OSError("the lock file vanished")

    rig.gate._owner = raising
    assert rig.gate.admit(egress_request(call_key="x")).refusal is Refusal.NOT_OWNER


@respx.mock
def test_the_llm_off_file_stopped_the_next_call_without_a_restart(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    route = respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=chat_reply_body()))

    class Touch(_AdvanceAfterAdmit):
        def admit(self, req):
            admission = self._gate.admit(req)
            rig.kill_file.touch()           # the operator creates it while the call waits
            return admission

    client = OpenRouterClient("k", Touch(rig.gate, rig.clock, rig.clock.now), timeout_s=5.0)
    try:
        reply = client.send(chat_request(call_key="k-1"))
    finally:
        client.close()
    assert route.call_count == 0
    assert (reply.status, reply.refusal) == (ReplyStatus.REFUSED, Refusal.KILL_FILE)
    assert rig.rows("call_key='k-1'")[0]["state"] == "RELEASED"

    # The next admit refuses at the door, with no restart.
    assert rig.gate.admit(egress_request(call_key="k-2")).refusal is Refusal.KILL_FILE
    rig.kill_file.unlink()
    assert rig.gate.admit(egress_request(call_key="k-3")).ok


def test_an_unreadable_kill_file_counts_as_a_present_one(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    real_stat = os.stat

    def refusing(path, *args, **kwargs):
        if str(path) == str(rig.kill_file):
            raise PermissionError("denied")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refusing)
    assert rig.gate.admit(egress_request()).refusal is Refusal.KILL_FILE


def test_the_gate_clock_was_injected_in_production():
    """``clock=`` exists so a test can drive time. No call in ``src`` may pass it,
    or a production gate could be given a clock that is not the wall clock."""
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(
                    node.func, "attr", "")) == "LiveGate"
                    and any(kw.arg == "clock" for kw in node.keywords)):
                offenders.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert not offenders, offenders


def test_a_decision_call_reached_the_wire_without_the_gate():
    """Only the egress posts a prompt. Any other module under ``src`` that talks to a
    model host or sits in the model layer and calls ``.post``, ``.stream`` or
    ``.request`` is a second door with no gate on it."""
    from tbot.llm.decision import DecisionClient

    egress = SRC / "llm" / "egress.py"
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text()
        if path == egress or not (
                "llm" in path.parts or "openrouter.ai" in text or "typesafe.ai" in text):
            continue
        for node in ast.walk(ast.parse(text)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("post", "stream", "request", "put", "patch")):
                offenders.append(f"{path.relative_to(SRC)}:{node.lineno}: .{node.func.attr}(")
    assert not offenders, offenders
    sockets = [n for n in ast.walk(ast.parse(egress.read_text()))
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr in ("post", "stream")]
    assert len(sockets) == 1, "the egress has exactly one socket call"
    # And the decision client cannot be built without a gate.
    assert inspect.signature(DecisionClient).parameters["gate"].default is \
        inspect.Parameter.empty
    with pytest.raises(TypeError):
        DecisionClient("key")           # type: ignore[call-arg]


def test_a_closed_gate_admission_is_an_admission_with_a_refusal_and_no_ticket(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(3, 59, 59))
    admission = rig.gate.admit(egress_request())
    assert isinstance(admission, Admission)
    assert admission.ticket is None and admission.refusal is Refusal.NOT_RTH
