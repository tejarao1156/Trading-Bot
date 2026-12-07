"""W3 fix round 1, part (b) (27 Nov 2026, after the sibling build RL joined): the table's second reading is the live rule, not a copy of it; the change table lists RL's two
rules and R1 step 1, and says which rows are pending.

THE MISTAKES (each test below is named after one):
S1  the LIVE arm replayed a second-reading sale with a soft layer of its own and called it ``p2_confirm``; the bot records ``long_term_stop``, so the replay "did not
    match the bot" and every session in which the second reading sold a lot was dropped from the family read (the days with no stop sale were kept: a selection bias);
S2  the soft layer differed from the live ``decide`` on a restart between two readings (the live rule runs the plain stop for a lot opened before the process) and
    inside the flatten window (the live rule sells in the stop rung, before the same-day sale);
N4  the plain arms (REF15, REF20, P4) and the paired old side left the second reading on, and the live reader wrote an ERROR for a hard line that is not above the stop;
E1  the change table had no row for the two Monday rules, none for R1 step 1, and no way to say that a row is pending.

The decisive test drives the REAL ``Engine`` (the rig of the profit floor's tests) and the table's replay over one path and compares the exits.

No network, no write outside ``tmp_path``.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import logging
import pathlib

import pytest

from tbot.market_calendar import ET
from tbot.research.what_if_ladder import LONG_TERM_LADDER, dials_at
from tests._evening_arms_support import MON, at, ea, flat, lot, points
from tests.test_evening_arms_script import SETTINGS, _book, _inputs, _paths, _script, _trip
from tests.test_long_term_profit_floor_engine import DAY as ENGINE_DAY
from tests.test_long_term_profit_floor_engine import OCC as ENGINE_OCC
from tests.test_long_term_profit_floor_engine import Rig
from tests.test_long_term_profit_floor_engine import at as engine_at

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "research" / "evening_arms.py"
D1 = dt.date(2026, 11, 30)
PAID = 8.00
FIRST_TICK = (10, 1, 8.00)
OVERRIDES = {"long_term_stop_fraction": 0.10, "long_term_profit_floor_level": 0.05}
EXIT_KEYS = ("long_term_stop_fraction", "long_term_take_profit_fraction", "long_term_stop_second_reading", "long_term_stop_hard_fraction",
             "long_term_profit_floor_enabled", "long_term_profit_floor_arm", "long_term_profit_floor_level", "long_term_same_day_only",
             "long_term_event_flatten_lead_days", "long_term_max_hold_days")


def monday_dials():
    """The grader's row of Mon 30 Nov: the second reading on, the stop 0.10, the hard line 0.15."""
    dials = dials_at(LONG_TERM_LADDER, at("10:00", MON))
    assert dials is not None and dials.values["long_term_stop_second_reading"] is True
    return dials


def friday_dials():
    dials = dials_at(LONG_TERM_LADDER, dt.datetime(2026, 11, 27, 10, 0, tzinfo=ET))
    assert dials is not None and dials.values["long_term_stop_second_reading"] is False
    return dials


def _two_readings_lot(**kw):
    """A lot bought at 8.00; two fresh readings in a row at -11.25% (7.10, 7.05); the bot sold it at the second (``long_term_stop``). The book holds the contract at 7.05
    to the same-day sale, so every arm has a complete path."""
    held = points(("10:01", 7.9), ("10:02", 7.10), ("10:03", 7.05))
    return lot(held=held, after=flat(7.05, "10:04", "15:45"), closed="10:03", decided="10:03", reason="long_term_stop", **kw)


def m_point(when, bid):
    import tbot.research.stop_pair as sp

    return sp.PathPoint(when, bid, 3.0, None)


# ============================================================================================ S1: the live arm and the bot's own label
def test_the_live_arm_labelled_a_second_reading_sale_p2_confirm_and_the_session_was_dropped():
    """The LIVE arm of a lot that entered with the second reading live replays the bot's own sale: reason ``long_term_stop``, at the second reading, and the row
    matches the bot (``model_ok``). The first build labelled it ``p2_confirm`` and the day was left out of the family read as "the replay does not match the bot"."""
    m = ea()
    lt = _two_readings_lot()
    assert lt.dials.values["long_term_stop_second_reading"] is True
    row = m.evaluate_lot(lt)
    live = row.arms["LIVE"].replay.exit
    assert live.reason == "long_term_stop" and live.decided_at == at("10:03") and live.decided_bid == 7.05
    assert row.model_ok is True, row.left_out_why
    plain = row.arms["P2"].replay.exit
    assert row.p2_live and row.arms["P2"].label.startswith("without P2") and plain.decided_at == at("10:02"), "'without P2' is the plain stop: the first reading sells"


def test_a_day_the_second_reading_sold_a_lot_was_left_out_of_the_family_read(tmp_path):
    """Through the review's own report: a Monday lot sold by the second reading (reason ``long_term_stop``) is a CLEAN session, counted by P2, and the text does not
    say the replay does not match the bot. Every day on which the live stop sold a lot was dropped before the fix: only the days with no stop sale were kept."""
    script = _script()
    trip = _trip(D1, reason="long_term_stop")
    report = script._arms_report(D1, trips=[trip], lot_paths=_paths(trip), settings=SETTINGS, data_dir=tmp_path, out_dir=tmp_path / "rd",
                                 book_for=lambda day, occs: (_book(day), None), inputs=_inputs([D1]))
    text = "\n".join(report.lines)
    assert "does not match the bot" not in text, text
    judged = report.json["judging"]["P2"]
    assert judged["excluded_sessions"] == 0, judged


def test_the_replay_gave_decide_no_memory_of_the_lot(monkeypatch):
    """``decide`` is the live function and it is handed the engine's memory: ``stop_memory`` True where the dials have the rule on, ``stop_previous_bid`` None at the
    first reading and the previous fresh bid after it. The first build passed neither, and carried a count of its own."""
    from tbot.paper_trading.risk import long_term_exits as lte

    m = ea()
    seen = []
    real = lte.decide

    def spy(**kw):
        seen.append((kw.get("stop_previous_bid"), kw.get("stop_memory")))
        return real(**kw)

    monkeypatch.setattr(lte, "decide", spy)
    m.replay(_two_readings_lot())
    assert seen[:3] == [(None, True), (7.9, True), (7.10, True)], seen


def test_the_live_arm_was_given_an_override(monkeypatch):
    """LIVE is the dials of the entry as they are: no override and no soft layer. The first build gave a live second reading a stop of 0.15 and a soft line."""
    import tbot.research.evening_arms as module

    real = module.replay
    calls = []

    def spy(lt, **kw):
        calls.append(kw)
        return real(lt, **kw)

    monkeypatch.setattr(module, "replay", spy)
    module.evaluate_lot(_two_readings_lot())
    assert calls[0] == {}, calls[0]


def test_the_table_kept_a_copy_of_the_second_reading_rule():
    """No ``p2_confirm`` label, no count of readings and no soft ``p2`` branch is in the module: the rule is ``decide`` with the memory, and a stale caller of the
    removed layer is refused, not read as plain."""
    text = MODULE.read_text()
    for old in ("p2_confirm", "P2_READINGS", "consecutive", 'soft == "p2"', "P2_SOFT_LINE", "live_plan"):
        assert old not in text, f"{old} is still in evening_arms.py"
    m = ea()
    with pytest.raises(ValueError):
        m.replay(_two_readings_lot(), overrides={"long_term_stop_fraction": 0.15}, soft="p2")
    assert not hasattr(m, "live_plan")


# ============================================================================================ S1 and S2 against the live engine
def _rig_ticks(ticks, *, restart_before=None, stale=()):
    """The REAL engine over the lot of the profit floor's rig (8.00 paid at 10:00 ET, the stop 0.10, the second reading on): the first tick at which the lot is gone,
    ``(reason, instant)``, or ``None``. A tick in ``stale`` carries a quote 120 s old."""
    rig = Rig(config_extra=dict(OVERRIDES))
    rig.eng.process_started_at = engine_at(9, 0)                      # a process that started before the lot was bought: the memory applies
    ticks = [FIRST_TICK, *ticks]                                       # the first reading, a minute after the fill (the table's path may start at most START_GAP_S after it)
    if restart_before is not None:
        restart_before += 1
    for index, (hour, minute, bid) in enumerate(ticks):
        if restart_before == index:
            rig.restart()                                              # a new process: the engine forgets every lot's reading
        rig.stale_by_s = 120.0 if (hour, minute) in stale else 0.0
        rig.tick(hour, minute, bid)
        if not rig.held:
            return rig.look[0], engine_at(hour, minute)
    return None


def _table_exit(ticks, *, restarts=(), stale=()):
    """The table's replay (LIVE: no override) of the same path: the fresh ticks only, a restart where the engine restarted. ``(reason, instant)`` of a decision at or
    before the last tick, else ``None``."""
    m = ea()
    held = tuple(m_point(engine_at(h, mi), bid) for h, mi, bid in [FIRST_TICK, *ticks] if (h, mi) not in stale)
    dials = monday_dials()
    lt = lot(day=ENGINE_DAY, opened="10:00", held=held, after=(), closed="15:50", paid=PAID, occ=ENGINE_OCC, dials=dials, restarts=tuple(restarts),
             reason="long_term_stop", decided="10:00")
    r = m.replay(lt)
    last = engine_at(*ticks[-1][:2])
    if r.exit is None or r.exit.decided_at > last:
        return None
    return r.exit.reason, r.exit.decided_at


SCENARIOS = {
    "the second reading sells": ([(11, 0, 7.10), (11, 1, 7.05)], {}),
    "a recovery above the line resets the count": ([(11, 0, 7.10), (11, 1, 7.70), (11, 2, 7.10), (11, 3, 7.05)], {}),
    "the hard line sells at once": ([(11, 0, 6.80)], {}),
    "a restart between two readings gives the plain stop": ([(11, 0, 7.70), (11, 1, 7.70), (11, 2, 7.10)], {"restart_before": 2}),
    "a second reading inside the flatten window sells in the stop rung": ([(15, 38, 8.00), (15, 39, 7.10), (15, 40, 7.05)], {}),
    "a first reading inside the flatten window is the same-day sale": ([(15, 39, 8.00), (15, 40, 7.10)], {}),
    "a stale cycle under the line neither counts nor resets": ([(11, 0, 7.10), (11, 1, 7.05), (11, 2, 7.05)], {"stale": ((11, 1),)}),
    "a stale cycle above the line neither counts nor resets": ([(11, 0, 7.10), (11, 1, 7.90), (11, 2, 7.05)], {"stale": ((11, 1),)}),
    "a lot that never reaches the line": ([(11, 0, 7.70), (11, 1, 7.60), (11, 2, 7.50)], {}),
}


def test_the_rigs_configuration_was_not_the_dials_row_it_was_compared_with():
    """The comparison is fair only if the engine and the table read the same dials: every key that decides an exit is equal."""
    rig = Rig(config_extra=dict(OVERRIDES))
    dials = monday_dials()
    for key in EXIT_KEYS:
        assert rig.config[key] == dials.values[key], (key, rig.config[key], dials.values[key])
    assert rig.config["profile"] == dials.values["profile"] == "paper"
    assert ENGINE_DAY.weekday() < 5 and ENGINE_DAY.year == 2026


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_the_p2_arm_and_the_live_engine_gave_different_exits_on_one_path(name):
    """One path, two walkers: the REAL ``Engine`` (its memory, its restart rule, its stale-cycle rule) and the table's LIVE arm. They sell on the same tick with the same
    reason, or neither sells. The soft layer of the first build failed the restart case (it kept counting, the engine runs the plain stop) and the flatten case (it
    sold as the same-day sale, the engine sells in the stop rung)."""
    ticks, extra = SCENARIOS[name]
    engine = _rig_ticks(ticks, **extra)
    restarts = ()
    if "restart_before" in extra:
        before = ticks[extra["restart_before"] - 1]
        restarts = (engine_at(before[0], before[1]) + dt.timedelta(seconds=1),)       # the rig's process starts one second after its last tick
    table = _table_exit(ticks, restarts=restarts, stale=extra.get("stale", ()))
    assert engine == table, f"{name}: the engine says {engine}, the table says {table}"


def test_the_table_agreed_with_the_engine_on_a_restart_only_because_it_forgot_the_lot():
    """The control of the restart case: the same path replayed WITHOUT the restart does not agree with the engine (it keeps waiting for a second reading under the
    line), so the case above can fail."""
    ticks, extra = SCENARIOS["a restart between two readings gives the plain stop"]
    engine = _rig_ticks(ticks, **extra)
    assert engine is not None and engine[0] == "long_term_stop"
    assert _table_exit(ticks, restarts=()) != engine, "the case does not tell a forgotten lot from a remembered one"


def test_a_stale_point_handed_to_the_walk_reset_the_stops_memory(monkeypatch):
    """``merged_path`` drops stale points, so today the walk meets none and ``next_stop_reading`` returns each point's own bid. If a looser path or a changed bound ever hands
    the walk a stale point, the memory must stay as it was (a stale cycle neither counts nor resets, as the engine's does): with a plain ``stop_prev = bid`` a stale
    reading above the line would reset the count and the second fresh reading under the line would not sell."""
    import tbot.research.stop_pair as sp

    m = ea()
    items = ((10, 1, 8.00, 3.0), (11, 0, 7.10, 3.0), (11, 1, 7.90, 120.0), (11, 2, 7.05, 3.0))
    held = tuple(sp.PathPoint(engine_at(h, mi), bid, age, None) for h, mi, bid, age in items)
    lt = lot(day=ENGINE_DAY, opened="10:00", held=held, after=(), closed="15:50", paid=PAID, occ=ENGINE_OCC, dials=monday_dials(), reason="long_term_stop", decided="10:00")
    monkeypatch.setattr(m, "_path", lambda one: sorted(one.held, key=lambda point: point.at))
    got = m.replay(lt)
    assert got.exit is not None and got.exit.reason == "long_term_stop" and got.exit.decided_at == engine_at(11, 2), got.exit


# ============================================================================================ P2 before the dials row
def test_the_p2_arm_before_the_dials_row_was_the_first_builds_soft_layer():
    """A lot that entered before the Monday row has the second reading off: its P2 arm is the live rule at its own line, ``replay`` under ``P2_ON_OVERRIDES`` (the stop
    0.10, the second reading on, the hard line 0.15), and it sells at the second reading like the live rule will."""
    m = ea()
    lt = _two_readings_lot(dials=friday_dials())
    row = m.evaluate_lot(lt)
    assert row.p2_live is False and row.arms["P2"].label.startswith("with P2")
    got = row.arms["P2"].replay.exit
    assert got.reason == "long_term_stop" and got.decided_at == at("10:03")
    assert got == m.replay(lt, overrides=dict(m.P2_ON_OVERRIDES)).exit
    live = row.arms["LIVE"].replay.exit
    assert live.decided_at == at("10:02"), "the live row of that day was the plain stop: the first reading sold"


def test_a_p2_arm_with_a_stop_of_its_own_entry_was_replayed_at_that_stop():
    """The P2 arm is the rule's own line, whatever stop the lot entered under: a lot that entered at a 0.20 stop is replayed at the line 0.10 with the hard line 0.15."""
    m = ea()
    base = friday_dials()
    twenty = dataclasses.replace(base, values={**base.values, "long_term_stop_fraction": 0.20})
    held = points(("10:01", 7.9), ("10:02", 7.10), ("10:03", 7.05))
    lt = lot(held=held, after=(), closed="10:03", decided="10:03", dials=twenty)
    assert m.replay(lt, overrides=dict(m.P2_ON_OVERRIDES)).exit.decided_at == at("10:03")
    assert m.replay(lt).exit is None, "the plain 0.20 stop did not sell, so the arm is not the entry's stop"


# ============================================================================================ N4: the plain arms switch the second reading off
def test_a_plain_arm_left_the_second_reading_on_and_the_live_reader_wrote_an_error(caplog, monkeypatch):
    """REF15, REF20 and P4 run a stop of 0.15 or 0.20 with a hard line of 0.15: with the second reading ON the live reader says "not above the stop" at ERROR. Each
    arm says OFF itself, so the reader is not asked the question and writes nothing."""
    from tbot.paper_trading.compute import long_term as lt_compute

    monkeypatch.setattr(lt_compute, "_REPORTED", set())
    m = ea()
    lt = _two_readings_lot()
    with caplog.at_level(logging.ERROR, logger=lt_compute.log.name):
        m.evaluate_lot(lt)
    said = [r.getMessage() for r in caplog.records if "not above" in r.getMessage()]
    assert not said, said


def test_the_arms_that_are_plain_asked_for_no_second_reading(monkeypatch):
    """The overrides REF15, REF20 and P4 hand to ``replay``: the stop of the arm and ``long_term_stop_second_reading`` False."""
    import tbot.research.evening_arms as module

    real = module.replay
    seen = []

    def spy(lt, **kw):
        seen.append(kw)
        return real(lt, **kw)

    monkeypatch.setattr(module, "replay", spy)
    module.evaluate_lot(_two_readings_lot())
    plain = [kw for kw in seen if kw.get("overrides") and kw["overrides"].get("long_term_stop_fraction") in (0.15, 0.20)]
    assert len(plain) == 3, seen                                       # REF15, REF20, P4
    assert all(kw["overrides"].get("long_term_stop_second_reading") is False for kw in plain), plain


def test_the_old_side_of_a_changed_stop_left_the_second_reading_on(caplog, monkeypatch):
    """The paired effect of a changed stop replays the old side at the previous stop. Under a live second reading with the previous stop at the hard line the live reader
    would say "not above" at ERROR; the old side says OFF itself (it is the plain stop at that value, which is what the bot would run)."""
    from tbot.paper_trading.compute import long_term as lt_compute
    from tbot.research import change_response as cr
    from tbot.research.paper_changes import PAPER_CHANGES

    monkeypatch.setattr(lt_compute, "_REPORTED", set())
    stop10 = next(c for c in PAPER_CHANGES if c.id.startswith("stop-10"))
    lt = _two_readings_lot()
    with caplog.at_level(logging.ERROR, logger=lt_compute.log.name):
        got = cr.paired_effect([lt], stop10, "next")
    assert not [r for r in caplog.records if "not above" in r.getMessage()]
    assert got.replayable and got.lots == 1


def test_the_rules_tag_was_not_bumped_for_a_change_of_the_walk():
    """A logic fix does not move ``arms_version`` by itself: the tag moves it. The walk's second reading changed from a soft layer to the live rule, so the tag is
    ``wa-rules-3``, and a changed tag is a changed version."""
    m = ea()
    assert m.RULES_TAG == "wa-rules-3"
    first = m.arms_version()
    saved = m.RULES_TAG
    m.RULES_TAG = "wa-rules-x"
    try:
        assert m.arms_version() != first
    finally:
        m.RULES_TAG = saved


# ============================================================================================ E1: the change table, the pending rows
def _pc():
    import tbot.research.paper_changes as module

    return module


PENDING_IDS = ("stop-2readings", "first-entry-20", "build-id-token")
GO_LIVE_COMMIT = "c0865b7b"   # the join head before the J28 go-live commit: the commit the three rows now carry


def _pending_table(pc):
    """The real table with the three rows turned back into PENDING rows (no commit, the placeholder instant): the pending machinery stays tested after the go-live
    commit (29 Nov 2026) cleared the flag on the real rows."""
    placeholder = dt.datetime(2026, 11, 30, 0, 0, 0, tzinfo=ET)
    return tuple(
        dataclasses.replace(c, pending="PENDING: built, live only after its gates and the go-live record", commit=None, written_at=placeholder,
                            written_source="PENDING: no go-live record yet (placeholder)")
        if c.id in PENDING_IDS else c for c in pc.PAPER_CHANGES)


def test_the_two_monday_rules_had_no_row_in_the_change_table():
    """RL's two rules and W3's own E2 are rows of the table, PENDING: the go-live record does not exist. R1 step 1 is a row too (live since the join of 27 Nov)."""
    pc = _pc()
    rows = {c.id: c for c in pc.PAPER_CHANGES}
    for name in (*PENDING_IDS, "more-warm-batches"):
        assert name in rows, f"no row {name}"
    for name in PENDING_IDS:   # after the J28 go-live commit (29 Nov 2026) none is pending: each carries the join head and an instant after the last real start
        assert not rows[name].pending and rows[name].commit == GO_LIVE_COMMIT, f"{name} is still pending or has no commit"
        assert dt.datetime(2026, 11, 29, 7, 5, 4, tzinfo=ET) < rows[name].written_at < dt.datetime(2026, 11, 30, 9, 30, 0, tzinfo=ET), name
    assert not rows["more-warm-batches"].pending and rows["more-warm-batches"].commit == "9c22ab19"
    assert all(c.pending for c in _pending_table(pc) if c.id in PENDING_IDS)
    assert rows["stop-2readings"].keys == {"long_term_stop_second_reading": (False, True)}
    assert rows["stop-2readings"].replay == {"long_term_stop_second_reading": False}
    assert rows["first-entry-20"].keys == {"long_term_first_entry_min": (1.0, 20.0)}
    assert rows["first-entry-20"].replay is None
    assert rows["build-id-token"].replay is None and "record" in rows["build-id-token"].aim.lower()


def test_a_pending_change_was_called_live_by_a_start_row():
    """A start row after a pending row's placeholder instant does not make it live: the table has no go-live record for it, and it is in no period."""
    pc = _pc()
    starts = [dt.datetime(2026, 12, 1, 6, 0, 0, tzinfo=ET)]
    table = _pending_table(pc)
    pending = [c for c in table if c.pending]
    # 7 Dec 2026: the F2 gate row is live in the real table (its go-live commit); the R17 spanning lift's row is PENDING there until its own go-live commit
    assert {c.id for c in pending} == set(PENDING_IDS) | {"long-term-r17-span-lift"}
    for change in pending:
        assert pc.derive_live_from(change, starts) is None, change.id
    periods = pc.group_periods(table, starts)
    assert not [p for p in periods for c in p.changes if c.pending]
    assert any("more-warm-batches" in p.ids for p in periods), "R1 step 1 was loaded by the first start after it was on disk"


def test_a_setting_of_a_pending_rule_was_called_listed():
    """While the rows are pending, a setting at the new value is an UNLISTED PAPER CHANGE: the table has not said that the value is meant. The check reads the last
    LISTED value of each key, and a pending row lists nothing."""
    pc = _pc()
    values = {"long_term_first_entry_min": 20.0, "long_term_stop_second_reading": True}
    defaults = {"long_term_first_entry_min": 1.0, "long_term_stop_second_reading": False}
    assert not pc.unlisted_findings(values, defaults=defaults, changed_files=[]), "after the go-live commit the new values are LISTED"
    found = pc.unlisted_findings(values, defaults=defaults, changed_files=[], changes=_pending_table(pc))
    assert any("long_term_first_entry_min" in line for line in found) and any("long_term_stop_second_reading" in line for line in found), found
    live = dataclasses.replace(next(c for c in _pending_table(pc) if c.id == "first-entry-20"), pending="", commit=GO_LIVE_COMMIT)
    rest = [c for c in _pending_table(pc) if c.id != "first-entry-20"]
    assert not any("long_term_first_entry_min" in line for line in pc.unlisted_findings(
        {"long_term_first_entry_min": 20.0}, defaults={"long_term_first_entry_min": 1.0}, changed_files=[], changes=[*rest, live]))


def test_a_pending_row_took_the_last_listed_commit():
    """The guard compares the build with the last LISTED commit: a pending row carries none, so the files of RL and of E2 are an UNLISTED PAPER CHANGE until the go-live
    commit gives the rows their commit and clears the flag."""
    pc = _pc()
    table = _pending_table(pc)
    # 7 Dec 2026: the F2 gate row (live, after the three) carries its own commit; this test is about the three, so it reads the rows before it.
    last = next(c.commit for c in reversed(table) if c.commit and not c.id.startswith("long-term-"))
    assert last == "9c22ab19", last
    assert all(c.commit is None for c in table if c.pending)
    assert next(c.commit for c in reversed(pc.PAPER_CHANGES) if c.commit and not c.id.startswith("long-term-")) == GO_LIVE_COMMIT   # the real table after the go-live commit
    assert next(c.commit for c in reversed(pc.PAPER_CHANGES) if c.commit) == "0b1c048f"   # 7 Dec 2026: the F2 gate is the last listed build


def test_a_pending_row_was_printed_as_a_period():
    """The log prints the pending rows apart, with the word PENDING and the reason, and prints no start for them."""
    pc = _pc()
    # 7 Dec 2026: the go-live commit of the F2 gate cleared the last pending row of the real table.
    real = pc.pending_lines()
    assert all("long-term-r17-span-lift" in line for line in real), real   # R17-SPAN-LIFT's row is the only pending one until its go-live commit
    text = "\n".join(pc.pending_lines(_pending_table(pc)))
    assert text.count("PENDING") >= 3 and "stop-2readings" in text and "first-entry-20" in text and "build-id-token" in text
    assert "go-live" in text.lower()
    assert not pc.pending_lines([c for c in _pending_table(pc) if not c.pending])


def test_the_pending_rows_reached_the_day_file(tmp_path, monkeypatch):
    """The day file's change section says which changes are pending, and the JSON marks them."""
    script = _script()
    monkeypatch.setattr(_pc(), "PAPER_CHANGES", _pending_table(_pc()))   # the real rows are no longer pending (29 Nov 2026): the day file's pending path is run on the pending table
    trip = _trip(D1, reason="long_term_stop")
    report = script._arms_report(D1, trips=[trip], lot_paths=_paths(trip), settings=SETTINGS, data_dir=tmp_path, out_dir=tmp_path / "rd",
                                 book_for=lambda day, occs: (_book(day), None), inputs=_inputs([D1]))
    text = "\n".join(report.change_lines)
    assert "PENDING" in text and "stop-2readings" in text, text
    rows = {c["id"]: c for c in report.json["paper_changes"]["changes"]}
    assert rows["stop-2readings"]["pending"] and not rows["more-warm-batches"]["pending"]


def test_the_readme_called_the_change_table_every_paper_change():
    """The README says the table is not every paper change, which rows are missing and why, and that two rows are pending."""
    text = (ROOT / "docs" / "rules-daily" / "README.md").read_text()
    flat = " ".join(text.split())
    assert "not every paper change" in flat, "the README does not say the table is incomplete"
    for needle in ("pending", "stop-2readings", "first-entry-20", "more-warm-batches"):
        assert needle in flat, f"the README does not mention {needle}"


def test_option_a_and_the_stamp_fix_were_listed_as_paper_changes():
    """Option A (the take-profit shadow) and T-STAMP (tests) touch no file of the paper path: no row. The module says so, so the next reader does not add one."""
    tree = ast.parse((ROOT / "src" / "tbot" / "research" / "paper_changes.py").read_text())
    doc = ast.get_docstring(tree) or ""
    assert "option A" in doc and "T-STAMP" in doc and "no row" in doc
    pc = _pc()
    assert not [c for c in pc.PAPER_CHANGES if "take-profit-shadow" in c.id or "t-stamp" in c.id.lower()]
