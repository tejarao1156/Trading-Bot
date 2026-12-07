"""The F2 entry gate of ``long_term`` (G-W, 6 Dec 2026): the gate's own behaviour, driven the way the bot drives it.

The inputs are the recorded fixture (``tests/fixtures/multi_tf``) through the REAL ``PriorSessionLoader`` over a fake book
(``tests/_long_term_f2_gate_support.py``). Every test is named after a mistake the gate must not make: a buy without a passing verdict, a
side the rule did not say, a fault that let a buy through, a refusal without a reason, a record that cannot be stored.
"""
from __future__ import annotations

import datetime as dt
import json
import logging

import pytest

from tbot.market_calendar import ET, session_for
from tbot.paper_trading.compute import long_term_entry_gate as gate
from tbot.paper_trading.compute import multi_tf_rule as rule
from tbot.paper_trading.data import multi_tf_inputs as inputs
from tests import _long_term_f2_gate_support as sup

PASS_DAY = dt.date(2026, 11, 24)      # the pinned fire of F2-d: 10:15, a put
PASS_SIDE = "down"
CFG = sup.CONFIG


@pytest.fixture(scope="module")
def passing():
    """(runtime, fin, tape) of the first passing cycle of PASS_DAY, with the side the rule said."""
    rt, loader = sup.runtime_for(PASS_DAY)
    hits = sup.run_day(PASS_DAY, rt=rt, loader=loader, direction_for=(PASS_SIDE,))
    assert hits, "the pinned fire of 24 Nov was not found by the gate"
    t, _decision, direction, fin, tape = hits[0]
    assert t == "10:15" and direction == PASS_SIDE
    return rt, fin, tape


def _call(rt, tape, fin, direction, *, config=CFG, bar_mode="on", fires=lambda: 0):
    return gate.entry_gate_verdict(config, rt, bar_mode=bar_mode, series=tape, at=fin, direction=direction, fires_today=fires)


# ------------------------------------------------------------------------------------------ a pass
def test_a_long_term_buy_was_made_without_a_passing_verdict(passing):
    """``buy`` is True only for a full pass with the side the rule said; a pass says why and carries the record."""
    rt, fin, tape = passing
    d = _call(rt, tape, fin, PASS_SIDE)
    assert d.buy is True and d.reason == "candidate"
    assert d.note.startswith(gate.NOTE_PREFIX + "passed")
    assert d.record["passed"] is True and d.record["side"] == "put"
    assert d.record["version"] == rule.RULE_VERSION == "F2-v1" and d.record["d5a_variant"] == rule.D5A_VARIANT == "F2-d"


def test_the_gate_passed_a_put_and_long_term_bought_a_call(passing):
    """The rule says put; ``long_term``'s own direction read says up: no buy, and the note names both."""
    rt, fin, tape = passing
    d = _call(rt, tape, fin, "up")
    assert d.buy is False and d.reason == "side_mismatch" and d.record is None
    assert "the rule says down" in d.note and "says up" in d.note
    d_none = _call(rt, tape, fin, None)
    assert d_none.buy is False and d_none.reason == "side_mismatch"


def test_the_rule_record_put_a_nan_or_a_datetime_into_the_order_payload(passing):
    """The record goes into ``order_events.payload_json``: strictly JSON, no NaN, no infinity, no datetime object."""
    rt, fin, tape = passing
    record = _call(rt, tape, fin, PASS_SIDE).record
    text = json.dumps(record, allow_nan=False)             # raises on NaN or infinity
    assert json.loads(text) == record

    def walk(v):
        assert not isinstance(v, (dt.datetime, dt.date)), v
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)

    walk(record)
    nasty = gate._safe({"a": float("nan"), "b": float("inf"), "c": dt.datetime(2026, 12, 7, 9, 50, tzinfo=ET), "d": (dt.date(2026, 12, 7), 1.5)})
    assert nasty == {"a": None, "b": None, "c": "2026-12-07T09:50:00-05:00", "d": ["2026-12-07", 1.5]}


def test_the_rule_bought_twice_in_a_day(passing):
    """F2's one buy a day lives in the gate and not only in a settings row: with a fill today the gate says no, and says why."""
    rt, fin, tape = passing
    d = _call(rt, tape, fin, PASS_SIDE, fires=lambda: 1)
    assert d.buy is False and d.reason == "already_bought_today" and "1 fill" in d.note
    assert _call(rt, tape, fin, PASS_SIDE, fires=lambda: 0).buy is True


def test_the_prepared_inputs_were_read_again_for_every_cycle(passing):
    """The prior sessions are read ONCE per Eastern date (the loader's own count), not once per cycle."""
    rt, loader = sup.runtime_for(PASS_DAY)
    s = session_for(PASS_DAY)
    for k in range(5):
        rt.prepare(s.open + dt.timedelta(minutes=k))
    assert loader.book.reads == 1
    assert rt.inputs_for(PASS_DAY) is not None and rt.inputs_for(PASS_DAY + dt.timedelta(days=1)) is None


def test_a_restart_in_session_changed_the_prior_sessions():
    """A restart at 11:30 prepares the SAME sets as the 09:30 boot (``as_of`` is the session's open, fixed): same dates, same bars."""
    early, _ = sup.runtime_for(PASS_DAY)
    late, _ = sup.runtime_for(PASS_DAY)
    s = session_for(PASS_DAY)
    early.prepare(s.open + dt.timedelta(seconds=5))
    late.prepare(s.open + dt.timedelta(hours=2))
    a, b = early.inputs_for(PASS_DAY), late.inputs_for(PASS_DAY)
    assert a.prior == b.prior and a.info["usable_dates"] == b.info["usable_dates"] and a.info["first20_dates"] == b.info["first20_dates"]


# ------------------------------------------------------------------------------------------ fail closed
def test_the_gate_was_bypassed_when_its_inputs_were_not_wired(passing):
    _, fin, tape = passing
    d = _call(None, tape, fin, PASS_SIDE)
    assert d.buy is False and d.reason == "inputs_not_wired" and d.note.startswith(gate.NOTE_PREFIX + "inputs_not_wired")


def test_the_gate_read_bars_in_shadow_mode(passing):
    """Only the bar book in mode ``on`` may decide (the rule of every strategy that reads it): ``shadow``, ``off`` and no mode refuse."""
    rt, fin, tape = passing
    for mode in ("shadow", "off", None, "ON", ""):
        d = _call(rt, tape, fin, PASS_SIDE, bar_mode=mode)
        assert d.buy is False and d.reason == "bars_off", mode


def test_the_gate_used_a_second_tape(passing):
    """The gate reads the series it is handed (the one ``long_term``'s own direction read was made from) and nothing else: no tape, an empty
    tape, a series with no ``bars``: refused, with a reason."""
    rt, fin, _tape = passing
    for bad in (None, sup.series_of([]), object()):
        d = _call(rt, bad, fin, PASS_SIDE)
        assert d.buy is False and d.reason == "bars_unusable"


def test_the_gate_passed_on_inputs_for_another_day(passing):
    """S3: a runtime prepared for one Eastern date does not decide another (a step that never ran today is not today's inputs)."""
    rt, _fin, _tape = passing
    tomorrow = sup.sup.days()[sup.sup.days().index(PASS_DAY) + 1]
    s = session_for(tomorrow)
    at = s.open + dt.timedelta(hours=1)
    d = _call(rt, sup.cycle_at(tomorrow, at), at, "up")
    assert d.buy is False and d.reason == "inputs_stale" and "not for today" in d.note


def test_the_gate_said_nothing_outside_the_session(passing):
    rt, _fin, tape = passing
    s = session_for(PASS_DAY)
    for at in (s.open - dt.timedelta(hours=2), s.open - dt.timedelta(seconds=1), s.close, s.close + dt.timedelta(hours=1)):
        d = _call(rt, tape, at, PASS_SIDE)
        assert d.buy is False and d.reason == "outside_session" and d.note is None and d.record is None, at
    saturday = dt.datetime(2026, 11, 28, 11, 0, tzinfo=ET)
    assert _call(rt, tape, saturday, PASS_SIDE).reason == "outside_session"


def test_a_fault_in_the_gate_let_a_long_term_buy_through(passing, monkeypatch, caplog):
    """Any exception is ``buy=False``, with the fault note (NOT a routine note), whichever part raised."""
    rt, fin, tape = passing

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(gate.rule, "evaluate", boom)
    with caplog.at_level(logging.ERROR):
        d = _call(rt, tape, fin, PASS_SIDE)
    assert d.buy is False and d.reason == "fault:RuntimeError" and d.record is None
    assert d.note.startswith(gate.FAILED_PREFIX) and not d.note.startswith(gate.NOTE_PREFIX)
    assert any("the gate raised" in r.message for r in caplog.records)
    monkeypatch.undo()
    d2 = _call(rt, tape, fin, PASS_SIDE, fires=lambda: (_ for _ in ()).throw(OSError("ledger")))
    assert d2.buy is False and d2.reason == "fault:OSError" and d2.note.startswith(gate.FAILED_PREFIX)
    naive = _call(rt, tape, dt.datetime(2026, 11, 24, 10, 15), PASS_SIDE)
    assert naive.buy is False and naive.reason == "fault:ValueError"


def test_a_fault_reason_from_the_rule_was_filed_as_a_routine_note(passing, monkeypatch):
    """The rule never raises (it says ``fault:<Class>``); the gate files that as the red fault text, not as a quiet refusal."""
    rt, fin, tape = passing
    real = rule.evaluate

    def faulting(*a, **k):
        v = real(*a, **k)
        import dataclasses
        return dataclasses.replace(v, passed=False, reason="fault:KeyError")

    monkeypatch.setattr(gate.rule, "evaluate", faulting)
    d = _call(rt, tape, fin, PASS_SIDE)
    assert d.buy is False and d.reason == "fault:KeyError" and d.note.startswith(gate.FAILED_PREFIX)


def test_the_gate_off_did_not_give_todays_exact_behaviour(passing):
    """``legacy_1m``: the gate answers None, evaluates nothing, calls nothing (not the runtime, not the ledger count)."""
    class Trap:
        def __getattr__(self, name):
            raise AssertionError(f"the legacy path touched the runtime: {name}")

    _, fin, tape = passing
    boom = lambda: (_ for _ in ()).throw(AssertionError("fires_today was called"))       # noqa: E731
    assert gate.entry_gate_verdict({"long_term_entry_gate": "legacy_1m"}, Trap(), bar_mode="on", series=tape, at=fin, direction="down",
                                   fires_today=boom) is None


def test_the_gate_refusal_reasons_come_from_the_rule(passing):
    """A cycle that does not pass says the RULE's own reason (a stale bar, a failed check, the window), with the readings in the note."""
    rt, fin, tape = passing
    s = session_for(PASS_DAY)
    early = s.open + dt.timedelta(minutes=10)
    d = _call(rt, sup.cycle_at(PASS_DAY, early), early, PASS_SIDE)
    assert d.buy is False and d.reason == "before_0950" and d.note.startswith(gate.NOTE_PREFIX + "before_0950")
    stale_at = fin + dt.timedelta(seconds=rule.STALE_S + 30)
    d = _call(rt, tape, stale_at, PASS_SIDE)
    assert d.buy is False and d.reason == "stale_bar" and d.note.startswith(gate.NOTE_PREFIX + "stale_bar")
    assert len(d.note) <= gate.NOTE_MAX_CHARS


def test_a_gate_refusal_was_clipped_below_the_refusal_rows_cut():
    text = gate._clip("x" * 5000)
    assert len(text) == gate.NOTE_MAX_CHARS < 1000


# ------------------------------------------------------------------------------------------ the setting
@pytest.mark.parametrize("value", [None, "", "LEGACY_1M", " legacy_1m", "legacy", "multi-tf", "off", 1, 0, True, False, ["legacy_1m"], {"x": 1}, 1.5])
def test_an_unreadable_entry_gate_value_was_read_as_legacy(value):
    """Unknown restrains: only the exact word ``legacy_1m`` reads the old rule; any other value reads ``multi_tf`` (the gate only refuses)."""
    assert gate.entry_gate_mode({gate.ENTRY_GATE_KEY: value}) == gate.GATE_MULTI_TF


def test_the_entry_gate_key_reads_legacy_only_for_its_exact_word():
    assert gate.entry_gate_mode({gate.ENTRY_GATE_KEY: "legacy_1m"}) == "legacy_1m"
    assert gate.entry_gate_mode({gate.ENTRY_GATE_KEY: "multi_tf"}) == "multi_tf"
    assert gate.entry_gate_mode({}) == "multi_tf" and gate.entry_gate_mode(None) == "multi_tf"

    class Raising(dict):
        def __contains__(self, k):
            raise RuntimeError("broken mapping")

    assert gate.entry_gate_mode(Raising()) == "multi_tf"


def test_an_unreadable_entry_gate_value_was_read_as_legacy_at_the_environment_door(real_long_term_entry_gate):
    """The environment door: a typo is refused at ERROR and the default stands (multi_tf), never read as the old rule."""
    from tbot.config import LONG_TERM_ENTRY_GATES, load_config

    assert LONG_TERM_ENTRY_GATES == gate.ENTRY_GATE_VALUES
    assert load_config({"TBOT_LONG_TERM_ENTRY_GATE": "legacy_1m"})["long_term_entry_gate"] == "legacy_1m"
    for bad in ("legacy", "multi-tf", "off", "", "0"):
        try:
            got = load_config({"TBOT_LONG_TERM_ENTRY_GATE": bad})["long_term_entry_gate"]
        except Exception:
            continue                                         # a refused boot is also not the old rule
        assert got != "legacy_1m", bad


def test_an_unreadable_entry_gate_value_was_read_as_legacy_at_the_settings_door():
    """The settings-table door: a row of any other spelling is refused by the table's own format check."""
    from tbot.storage import config_table as ct

    check, _words = ct.FORMATS["long_term_entry_gate"]
    assert check("multi_tf") and check("legacy_1m")
    for bad in ("LEGACY_1M", "legacy", "off", "", None, 1, True):
        assert not check(bad), bad


def test_the_entry_gate_key_gained_a_pin_or_a_rollback_row_it_must_not_have(real_long_term_entry_gate):
    """No prod pin (``long_term`` is pinned off on prod) and NO rollback row: a row for ``legacy_1m`` would be a rollback to the rule he stopped."""
    import tbot.config as cfg

    key = gate.ENTRY_GATE_KEY
    for name in dir(cfg):
        if name.endswith(("_PINNED", "_ROLLBACK", "_CEILINGS", "_FLOORS")) or name in ("PROD_PINNED", "PROD_CEILINGS", "LONG_TERM_ROLLBACK"):
            value = getattr(cfg, name)
            if isinstance(value, dict):
                assert key not in value, f"{key} is in {name}"
    assert key in cfg.DEFAULTS and cfg.DEFAULTS[key] == "multi_tf"
    assert key not in cfg.standing_rollback_rows({key: "legacy_1m"}, {key: "multi_tf"}) if callable(getattr(cfg, "standing_rollback_rows", None)) else True


# ------------------------------------------------------------------------------------------ D2 and the daily closes
def test_the_d2_label_changed_within_the_day(caplog):
    """The first known D2 label is kept for the day: a later hourly fetch that reads another label is warned about and not used."""
    rt, _ = sup.runtime_for(PASS_DAY)
    s = session_for(PASS_DAY)
    rt.prepare(s.open + dt.timedelta(seconds=5))
    first = rt._state.d2
    assert first.known and first.label == "middle"
    rows = sup.middle_closes(PASS_DAY)
    shifted = [(d, c * (1.0 if i < len(rows) - 5 else (3.0 if i % 2 else 0.4))) for i, (d, c) in enumerate(rows)]
    assert inputs.d2_label(shifted, PASS_DAY).label != "middle"
    rt.note_daily_closes(shifted, fetched_at=s.open + dt.timedelta(hours=1))
    with caplog.at_level(logging.WARNING):
        rt.prepare(s.open + dt.timedelta(hours=1, seconds=5))
    assert rt._state.d2.label == "middle"
    assert any("first label is kept" in r.message for r in caplog.records)


def test_d2_unknown_until_the_closes_arrive_and_never_low_on_a_stale_fetch(passing):
    """No daily closes yet, or closes fetched BEFORE the previous session's close (a forming bar may be the newest row): D2 is unknown and the
    rule refuses (unknown is never 'not calm')."""
    rt, _ = sup.runtime_for(PASS_DAY, with_closes=False)
    s = session_for(PASS_DAY)
    rt.prepare(s.open + dt.timedelta(seconds=5))
    assert rt._state.d2.label == "unknown" and "no daily closes" in rt._state.d2.reason
    rt2, _ = sup.runtime_for(PASS_DAY, with_closes=False)
    prev = gate._previous_session_close(PASS_DAY)
    rt2.note_daily_closes(sup.middle_closes(PASS_DAY), fetched_at=prev - dt.timedelta(hours=2))
    rt2.prepare(s.open + dt.timedelta(seconds=5))
    assert rt2._state.d2.label == "unknown" and "before the previous session's close" in rt2._state.d2.reason
    _, fin, tape = passing
    d = _call(rt2, tape, fin, PASS_SIDE)
    assert d.buy is False
    with pytest.raises(ValueError):
        rt2.note_daily_closes([], fetched_at=dt.datetime(2026, 11, 24, 8, 0))


def test_a_d2_that_became_known_later_in_the_morning_was_used(caplog):
    """The hourly fetch at 09:35 gives the closes the 06:00 boot fetch missed: D2 becomes known and the gate may then pass."""
    rt, _ = sup.runtime_for(PASS_DAY, with_closes=False)
    s = session_for(PASS_DAY)
    rt.prepare(s.open + dt.timedelta(seconds=5))
    assert not rt._state.d2.known
    rt.note_daily_closes(sup.middle_closes(PASS_DAY), fetched_at=s.open + dt.timedelta(minutes=5))
    with caplog.at_level(logging.INFO):
        rt.prepare(s.open + dt.timedelta(minutes=5, seconds=5))
    assert rt._state.d2.label == "middle"
    assert any("became known" in r.message for r in caplog.records)


def test_the_prior_sessions_were_chosen_by_the_loader_and_not_by_the_rule():
    """B1: the rule and the loader chose different prior days. With a hole on 4 Dec (44 minutes missing at 15:06) a Monday 7 Dec reads the
    indicators from sessions WITHOUT 4 Dec and D5a from sessions WITH it; the verdict reports the same dates the loader chose, and the tuple the
    gate builds is the one object reused every cycle (the rule's memo is keyed by identity)."""
    monday = dt.date(2026, 12, 7)
    rt, _loader = sup.runtime_for(monday)
    s = session_for(monday)
    rt.prepare(s.open + dt.timedelta(seconds=5))
    inp = rt.inputs_for(monday)
    usable, first20 = inp.info["usable_dates"], inp.info["first20_dates"]
    hole = dt.date(2026, 12, 4)
    assert hole not in usable and hole in first20 and len(usable) == len(first20) == 20
    # today = 3 Dec's bars moved to Monday (wall clock kept): a full session to evaluate on
    src = sup.sup.final_bars(dt.date(2026, 12, 3))
    from tbot.data.bars import Bar
    today = [Bar(ts=b.ts + dt.timedelta(days=4), open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume) for b in src]
    at = s.open + dt.timedelta(minutes=75)
    seen = [b for b in today if b.ts + dt.timedelta(minutes=1) <= at]
    v = rule.evaluate(seen, inp.prior, s.open, s.close, at, "middle")
    assert tuple(v.indicator_dates) == tuple(usable), (v.indicator_dates, usable)
    assert tuple(v.prior_dates) == tuple(first20), (v.prior_dates, first20)
    assert rt.inputs_for(monday).prior is rt.inputs_for(monday).prior          # the one tuple, not rebuilt each call


def test_the_prior_sessions_were_read_as_of_now_and_not_of_the_open():
    """A hole the bot refills later in the day (bars that became final after the open) must not change today's prior sets: the gate reads them ONCE per
    Eastern date with as_of = the session's open. A restart at 14:00 reads the same sets as the 09:30 boot. On 22 Oct 2026 an as_of of 'now' gives
    17 usable sessions where the open gives 15."""
    for day in (dt.date(2026, 10, 22), dt.date(2026, 11, 3)):
        s = session_for(day)
        at_open, _ = sup.runtime_for(day)
        late, _ = sup.runtime_for(day)
        at_open.prepare(s.open + dt.timedelta(seconds=5))
        late.prepare(s.close - dt.timedelta(minutes=60))
        a, b = at_open.inputs_for(day), late.inputs_for(day)
        assert a is not None and b is not None
        assert a.info["usable_dates"] == b.info["usable_dates"], (day, a.info["usable_dates"], b.info["usable_dates"])
        assert a.info["first20_dates"] == b.info["first20_dates"], (day, a.info["first20_dates"], b.info["first20_dates"])
