"""`tbot.learning.reading_prior`: the bounded, refute-only study over the
hold-horizon reading record (J5.4, build group L2).

Every test here is named after the mistake it guards, per CLAUDE.md and the
design (`docs/audit/DESIGN-learning-speedup-2026-09-27.md` sections 4.2 and
6). `tests/_reading_prior_schema.py` carries the L1 table DDL this module is
built against -- see that file's own docstring for why it exists here rather
than in `storage/schema.sql`, which is a different build group's file.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import pathlib
import sqlite3

import pytest

import tbot.learning.reading_prior as rp
from tbot.learning.evidence import _z_for
from tbot.market_calendar import is_trading_day
from tests._reading_prior_schema import connect_with_hold_tables, insert_hold_row

TAG = "momentum"
H = 120.0
PROBE_TAG = "reference_probe"


# --------------------------------------------------------------- calendar
def _trading_days(start: dt.date, count: int) -> list[dt.date]:
    out: list[dt.date] = []
    d = start
    while len(out) < count:
        if is_trading_day(d):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _look_date(days: list[dt.date], study_start: dt.date, look_no: int) -> dt.date:
    for d in days:
        if rp.look_number_for(study_start, d) == look_no:
            return d
    raise AssertionError(f"look {look_no} not reachable within {len(days)} days")


def _ts(day: dt.date, minute_offset: float = 0.0) -> dt.datetime:
    return (dt.datetime(day.year, day.month, day.day, 13, 30, tzinfo=dt.UTC)
            + dt.timedelta(minutes=minute_offset))


def _as_of(day: dt.date) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, 20, 0, tzinfo=dt.UTC)


# ------------------------------------------------------------ DB fixtures
@pytest.fixture
def conn(tmp_path):
    c = connect_with_hold_tables(tmp_path / "t.sqlite3")
    yield c
    c.close()


def _seed_flat_base(conn, market_date: dt.date, horizon: float = H) -> None:
    """40 probe rows this session, split 20/20 -- pins the moved-up fraction
    close to 0.5. `_moved_up_fraction` pools EVERY tag's rows for a session
    (design section 4.2 step 4: the base is a fact about the session, not
    about any one tag), so the tag under test's own few readings that same
    session also count toward it. A large, evenly-split probe pool is what
    keeps that self-contribution too small to move the comparison -- 4 probes
    were tried first and were not enough: a 10-session, 3-reading-per-session
    study perturbed the base from 0.50 to 0.34, which flipped a case this
    module's own tests expect to be `refuted` back to `unsettled`.
    """
    for i in range(40):
        entry_at = _ts(market_date, i * (horizon + 5))
        insert_hold_row(conn, tag=PROBE_TAG, market_date=market_date,
                        entry_at=entry_at,
                        resolve_after=entry_at + dt.timedelta(minutes=horizon),
                        direction="up", correct=(i < 20), horizon_min=horizon)


def _seed_reading(conn, tag: str, market_date: dt.date, *, correct: bool,
                  horizon: float = H, offset_min: float = 1000.0,
                  direction: str = "up", **kw) -> None:
    """One counted reading for ``tag``, placed well clear of the flat-base
    probe rows' own window so the two never compete for independence."""
    entry_at = _ts(market_date, offset_min)
    insert_hold_row(conn, tag=tag, market_date=market_date, entry_at=entry_at,
                    resolve_after=entry_at + dt.timedelta(minutes=horizon),
                    direction=direction, correct=correct, horizon_min=horizon,
                    **kw)


def _seed_tag_over_sessions(conn, tag: str, days: list[dt.date],
                            wins: int, *, horizon: float = H) -> None:
    """``len(days)`` sessions, one flat-based (base 0.5) reading each for
    ``tag``, ``wins`` of them correct."""
    for i, d in enumerate(days):
        _seed_flat_base(conn, d, horizon=horizon)
        _seed_reading(conn, tag, d, correct=(i < wins), horizon=horizon)


# =========================================================================
# End-to-end, through evaluate()
# =========================================================================
def test_a_signal_and_its_mirror_were_counted_as_two_findings(conn):
    """I2: a parent and its mirror grade the same cycle's move with opposite
    called directions, so pooling -- or independently re-testing -- the
    mirror's own rows double-counts one claim as two."""
    days = _trading_days(dt.date(2026, 9, 14), 50)
    study_start = days[0]
    _seed_tag_over_sessions(conn, TAG, days, wins=4)     # clearly refuted
    # The mirror's OWN fabricated rows are made to look refuted too -- if the
    # code wrongly re-tested them independently, it would report "refuted"
    # for the mirror as well, which is the bug this test exists to catch.
    for i, d in enumerate(days):
        _seed_reading(conn, f"{TAG}_inverted", d, correct=(i < 4),
                     offset_min=2000.0, direction="down")

    look_date = _look_date(days, study_start, look_no=7)   # 40 completed
    pv = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look_date,
                     as_of=_as_of(look_date), armed=True)
    assert pv is not None and pv.verdict == "refuted"

    with pytest.raises(ValueError):
        rp.evaluate(conn, tag=f"{TAG}_inverted", horizon_min=H,
                   market_date=look_date, as_of=_as_of(look_date), armed=True)

    mirror = rp.latest_verdict(conn, tag=f"{TAG}_inverted", horizon_min=H)
    assert mirror is not None
    # The correct answer is the PARENT's verdict, reflected -- not whatever
    # the mirror's own (fabricated, misleading) rows would say on their own.
    assert mirror.verdict == "supported"
    assert mirror.underlying_direction_hold_wins == pv.underlying_direction_hold_wins


def test_one_trend_day_supplied_the_whole_floor(conn):
    """The 10-session requirement, separate from the 30-observation one:
    one calendar date supplying 35 well-spaced readings must not pass the
    floor on its own."""
    days = _trading_days(dt.date(2026, 9, 14), 20)
    only_day = days[0]
    _seed_flat_base(conn, only_day)
    for i in range(35):
        _seed_reading(conn, TAG, only_day, correct=True,
                     offset_min=1000.0 + i * (H + 10))

    look_date = _look_date(days, only_day, look_no=1)
    pv = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look_date,
                     as_of=_as_of(look_date), armed=True)
    assert pv is not None
    assert pv.underlying_direction_hold_n >= 30
    assert pv.underlying_direction_hold_sessions == 1
    assert pv.verdict == "insufficient"


def test_below_the_floor_the_prior_moved_nothing(conn):
    """Ten sessions, one perfect reading each: 10 observations, 10 sessions,
    100% correct -- and still below the 30-observation floor, so the verdict
    must stay `insufficient` and status must never become `refuted` or
    `supported` on this record."""
    days = _trading_days(dt.date(2026, 9, 14), 40)
    study_start = days[0]
    _seed_tag_over_sessions(conn, TAG, days[:10], wins=10)

    look1 = _look_date(days, study_start, look_no=1)
    pv1 = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look1,
                      as_of=_as_of(look1), armed=True)
    assert pv1.verdict == "insufficient"
    assert pv1.status == "insufficient"

    look2 = _look_date(days, study_start, look_no=2)
    pv2 = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look2,
                      as_of=_as_of(look2), armed=True)
    assert pv2.verdict == "insufficient"
    assert pv2.status == "insufficient"


def test_the_prior_re_tested_daily_and_stopped_at_the_first_crossing(conn):
    """A bounded study, not a rolling window re-tested every session: no row
    on an off-schedule date, and `z` (hence `k_total`) is fixed by the WHOLE
    study up front, not derived from how many looks have happened so far."""
    days = _trading_days(dt.date(2026, 9, 14), 60)
    study_start = days[0]
    _seed_tag_over_sessions(conn, TAG, days[:10], wins=10)

    look1 = _look_date(days, study_start, look_no=1)
    off_schedule = days[days.index(look1) + 1]
    assert rp.look_number_for(study_start, off_schedule) is None
    assert rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=off_schedule,
                       as_of=_as_of(off_schedule), armed=True) is None

    pv1 = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look1,
                      as_of=_as_of(look1), armed=True)
    _seed_tag_over_sessions(conn, TAG, days[10:40], wins=4)
    look7 = _look_date(days, study_start, look_no=7)
    pv7 = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look7,
                      as_of=_as_of(look7), armed=True)

    assert pv1.z == pv7.z == _z_for(rp.k_claims() * rp.MAX_LOOKS)
    assert pv1.k_total == pv7.k_total == rp.k_claims() * rp.MAX_LOOKS


def test_two_hold_lengths_were_graded_as_one_claim(conn):
    """A 90-minute and a 120-minute claim must never be pooled."""
    days = _trading_days(dt.date(2026, 9, 14), 50)
    study_start = days[0]
    _seed_tag_over_sessions(conn, TAG, days, wins=4, horizon=120.0)
    _seed_tag_over_sessions(conn, TAG, days, wins=36, horizon=90.0)

    look_date = _look_date(days, study_start, look_no=7)
    as_of = _as_of(look_date)
    pv120 = rp.evaluate(conn, tag=TAG, horizon_min=120.0, market_date=look_date,
                        as_of=as_of, armed=True)
    rows120 = rp._rows_for(conn, tag=TAG, horizon_min=120.0,
                           study_start_date=study_start, as_of=as_of)
    rows90 = rp._rows_for(conn, tag=TAG, horizon_min=90.0,
                          study_start_date=study_start, as_of=as_of)
    assert pv120.underlying_direction_hold_n == len(rows120)
    assert len(rows90) == len(rows120), "both pools were seeded the same size"
    # If the 90-minute pool (wins=36, mostly right) had leaked into the
    # 120-minute one (wins=4, mostly wrong), the combined rate would not
    # refute against a coin.
    assert pv120.verdict == "refuted"


def test_k_was_copied_from_the_display_instead_of_counted(conn, monkeypatch):
    """`k_claims` must be counted from `LIVE_SIGNALS`, never a hard-coded 5,
    so a signal added or removed there is reflected automatically."""
    days = _trading_days(dt.date(2026, 9, 14), 20)
    study_start = days[0]
    _seed_tag_over_sessions(conn, TAG, days[:5], wins=5)

    monkeypatch.setattr(rp, "LIVE_SIGNALS", ("a", "b", "c"))
    assert rp.k_claims() == 3

    look1 = _look_date(days, study_start, look_no=1)
    pv = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look1,
                     as_of=_as_of(look1), armed=True)
    assert pv.k_claims == 3
    assert pv.k_total == 3 * rp.MAX_LOOKS
    assert pv.z == _z_for(3 * rp.MAX_LOOKS)


def test_one_unusual_session_flipped_a_status(conn):
    """Redefined per revision 2: one extreme session, present in BOTH looks,
    must not change status -- because leave-one-session-out fails. At the
    floor a single session supplies 3 of 30 (10%) of the evidence
    (`n=30, wins<=5 -> refuted`, from the design's own published table)."""
    days = _trading_days(dt.date(2026, 9, 14), 40)
    study_start = days[0]
    for i, d in enumerate(days[:10]):
        _seed_flat_base(conn, d)
        for j in range(3):
            # 30 readings total, 4 correct, spread one-flat-base-session
            # each -- any ONE session removed drops n to 27, below the floor.
            idx = i * 3 + j
            _seed_reading(conn, TAG, d, correct=(idx < 4),
                         offset_min=1000.0 + j * (H + 10))

    look1 = _look_date(days, study_start, look_no=1)
    pv1 = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look1,
                      as_of=_as_of(look1), armed=True)
    assert pv1.underlying_direction_hold_n == 30
    assert pv1.underlying_direction_hold_sessions == 10
    assert pv1.verdict == "refuted"
    assert pv1.loso_holds is False
    assert pv1.status == "insufficient"

    look2 = _look_date(days, study_start, look_no=2)
    pv2 = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look2,
                      as_of=_as_of(look2), armed=True)
    # Two consecutive looks BOTH returned "refuted" -- and status must still
    # not have moved, because neither look's leave-one-session-out held.
    assert pv2.verdict == "refuted"
    assert pv2.loso_holds is False
    assert pv2.status == "insufficient"


# =========================================================================
# Point-in-time, degradation and the drift-removed base -- lower level
# =========================================================================
def test_a_reading_resolved_after_the_decision_instant_informed_that_decision(conn):
    day = _trading_days(dt.date(2026, 9, 14), 1)[0]
    as_of = _as_of(day)
    in_time = _ts(day, 100.0)
    insert_hold_row(conn, tag=TAG, market_date=day, entry_at=in_time,
                    resolve_after=in_time + dt.timedelta(minutes=H),
                    direction="up", correct=True, horizon_min=H,
                    resolved_at=in_time + dt.timedelta(minutes=H))
    late = _ts(day, 5000.0)
    insert_hold_row(conn, tag=TAG, market_date=day, entry_at=late,
                    resolve_after=late + dt.timedelta(minutes=H),
                    direction="up", correct=False, horizon_min=H,
                    resolved_at=as_of + dt.timedelta(days=1))

    rows = rp._rows_for(conn, tag=TAG, horizon_min=H, study_start_date=day,
                        as_of=as_of)
    assert len(rows) == 1
    assert rows[0].cycle_at == in_time


def test_a_degraded_session_counted_toward_a_prior(conn):
    day = _trading_days(dt.date(2026, 9, 14), 1)[0]
    clean = _ts(day, 100.0)
    insert_hold_row(conn, tag=TAG, market_date=day, entry_at=clean,
                    resolve_after=clean + dt.timedelta(minutes=H),
                    direction="up", correct=True, horizon_min=H)
    degraded = _ts(day, 5000.0)
    insert_hold_row(conn, tag=TAG, market_date=day, entry_at=degraded,
                    resolve_after=degraded + dt.timedelta(minutes=H),
                    direction="down", correct=True, horizon_min=H,
                    excluded_reason="degraded")

    as_of = _as_of(day)
    rows = rp._rows_for(conn, tag=TAG, horizon_min=H, study_start_date=day,
                        as_of=as_of)
    assert len(rows) == 1
    assert rows[0].cycle_at == clean

    # If the degraded row leaked into the session's own base, a session with
    # a single clean up-move would stop reading as 100% up.
    frac = rp._moved_up_fraction(conn, horizon_min=H, market_date=day)
    assert frac == 1.0


def test_a_down_week_made_every_down_call_look_like_skill(conn):
    """I4: a naive flat-0.50 bar calls a trend-following tag's calls
    "skill"; the drift-removed base correctly calls the same record
    unsettled, because it does no better than the day's own bias."""
    z = _z_for(60)
    n = 40
    days = [dt.date(2026, 9, 14) + dt.timedelta(days=i) for i in range(n)]
    base_cache = {(d, None): 0.2 for d in days}
    readings = [
        rp._Reading(market_date=d, cycle_at=_ts(d), resolve_after=_ts(d, H),
                   correct=(i < 32), direction="down")
        for i, d in enumerate(days)
    ]
    base = rp._weighted_base(readings, base_cache)
    assert base == pytest.approx(0.8)

    wins = sum(1 for r in readings if r.correct)
    verdict, *_ = rp._verdict_from(n, n, wins, base, z)
    assert verdict == "unsettled"

    # What the OLD, flat-0.50 bar would have wrongly concluded from the same
    # exact record -- stated so the fix is a comparison, not an assertion in
    # a vacuum.
    naive_verdict, *_ = rp._verdict_from(n, n, wins, 0.50, z)
    assert naive_verdict == "supported"


def test_a_busy_trend_day_counted_once_in_the_base_and_three_times_in_the_wins(conn):
    """Guards the REJECTED session-weighted alternative (design section 4.2
    step 4, critique C1-5): the base is the mean over READINGS, not over
    SESSIONS."""
    quiet_day = dt.date(2026, 9, 14)
    busy_day = dt.date(2026, 9, 21)
    base_cache = {(quiet_day, None): 0.9, (busy_day, None): 0.1}
    readings = [
        rp._Reading(market_date=quiet_day, cycle_at=_ts(quiet_day),
                   resolve_after=_ts(quiet_day, H), correct=True,
                   direction="up"),
    ] + [
        rp._Reading(market_date=busy_day, cycle_at=_ts(busy_day, i * (H + 10)),
                   resolve_after=_ts(busy_day, i * (H + 10) + H), correct=True,
                   direction="up")
        for i in range(3)
    ]

    reading_weighted = rp._weighted_base(readings, base_cache)
    session_weighted_rejected = (base_cache[(quiet_day, None)]
                                 + base_cache[(busy_day, None)]) / 2

    assert reading_weighted == pytest.approx((0.9 * 1 + 0.1 * 3) / 4)
    assert reading_weighted != pytest.approx(session_weighted_rejected)


def test_a_source_switch_mid_session_pooled_two_disagreeing_bases_into_one(conn):
    """Design section 4.2 step 4: the base is the share of H-windows in
    session s ON THE SAME SOURCE as the reading being graded, never every
    source in the session pooled together. This system fails over between
    real-time sources by measured quality every cycle (design F17), and
    CLAUDE.md's own precedent is two providers disagreeing on one day's
    volume by a factor of three -- so a session with two disagreeing
    real-time sources is an expected event, not a corner case.

    Seeds one session where source A moved up 90% of its windows and source
    B moved up only 10% of its own -- a real disagreement, not noise. Pooled
    together (the bug), the two cancel to a base near a flat 0.50 coin,
    exactly the naive bar the drift-removed base exists to replace (I4). Kept
    apart (the fix), each source's own base is recovered."""
    day = _trading_days(dt.date(2026, 9, 14), 1)[0]

    for i in range(20):
        entry_at = _ts(day, i * (H + 5))
        insert_hold_row(conn, tag=PROBE_TAG, market_date=day,
                        entry_at=entry_at,
                        resolve_after=entry_at + dt.timedelta(minutes=H),
                        direction="up", correct=(i < 18), horizon_min=H,
                        spot_source="source_a")
    for i in range(20):
        entry_at = _ts(day, 3000.0 + i * (H + 5))
        insert_hold_row(conn, tag=PROBE_TAG, market_date=day,
                        entry_at=entry_at,
                        resolve_after=entry_at + dt.timedelta(minutes=H),
                        direction="down", correct=(i < 18), horizon_min=H,
                        spot_source="source_b")

    frac_a = rp._moved_up_fraction(conn, horizon_min=H, market_date=day,
                                   spot_source="source_a")
    frac_b = rp._moved_up_fraction(conn, horizon_min=H, market_date=day,
                                   spot_source="source_b")
    assert frac_a == pytest.approx(0.9)
    assert frac_b == pytest.approx(0.1)
    # Same session, same horizon, opposite drifts -- the two sources must
    # never collapse to one shared number. Reinstate the defect (drop the
    # `spot_source` filter from the SQL) and both calls above return the
    # SAME pooled figure -- (18 + 2) / 40 = 0.5 -- erasing the disagreement
    # this test exists to catch.
    assert frac_a != pytest.approx(frac_b)

    # A call naming no source matches only rows recorded with NO source at
    # all (there are none here) -- it must never silently mean "any source"
    # and blend the two tapes into a guess. Unknown is not zero, and it is
    # not a blend either.
    assert rp._moved_up_fraction(conn, horizon_min=H, market_date=day) is None


def test_a_tag_riding_its_own_sources_drift_was_called_supported(conn):
    """End-to-end through `evaluate()`. A tag whose readings are ALL graded
    on ONE real-time source that itself drifts up 90% of the time, and whose
    own win rate simply matches that drift, is trend-following (I4) -- not
    skill, and must not come out `supported`. A second, disagreeing source
    present in the very same sessions must not dilute the base toward 0.50
    and manufacture a false edge out of the tag doing nothing but following
    its own source's own drift."""
    days = _trading_days(dt.date(2026, 9, 14), 40)
    study_start = days[0]
    wrong_indices = {0, 10, 20}  # 27 of 30 correct, spread across sessions

    idx = 0
    for d in days[:10]:
        for i in range(9):
            entry_at = _ts(d, i * (H + 5))
            insert_hold_row(conn, tag=PROBE_TAG, market_date=d,
                            entry_at=entry_at,
                            resolve_after=entry_at + dt.timedelta(minutes=H),
                            direction="up", correct=(i < 8), horizon_min=H,
                            spot_source="source_a")
            insert_hold_row(conn, tag=PROBE_TAG, market_date=d,
                            entry_at=entry_at + dt.timedelta(minutes=1),
                            resolve_after=entry_at
                            + dt.timedelta(minutes=1 + H),
                            direction="down", correct=(i < 8), horizon_min=H,
                            spot_source="source_b")
        for j in range(3):
            _seed_reading(conn, TAG, d, correct=(idx not in wrong_indices),
                         direction="up", offset_min=1000.0 + j * (H + 10),
                         spot_source="source_a")
            idx += 1

    look1 = _look_date(days, study_start, look_no=1)
    pv = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=look1,
                     as_of=_as_of(look1), armed=True)
    assert pv is not None
    assert pv.underlying_direction_hold_n == 30
    assert pv.underlying_direction_hold_wins == 27
    # The same-source base must track source A's own drift, nowhere near the
    # flat 0.50 a blend with source B (which itself drifts down) would give.
    assert pv.underlying_direction_hold_base > 0.7
    # 27/30 barely exceeds -- or matches -- its own source's ~0.89 drift, so
    # it is riding the tape, never a finding this refute-only study may act
    # on as an edge.
    assert pv.verdict != "supported"


# =========================================================================
# Structural / source
# =========================================================================
def _non_docstring_string_constants(tree: ast.AST):
    """Every string literal in ``tree`` that is not a module/class/function
    docstring -- i.e. the SQL and other literals the code actually runs,
    never the prose explaining it."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            body = getattr(node, "body", None)
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in docstrings):
            yield node.value


def test_a_five_minute_rate_retired_a_two_hour_strategy():
    """This module must read `signal_reading_hold` only -- never the
    five-minute `signal_reading` table, which section 3 shows cannot admit
    OR retire a strategy at the hold horizon. Scanned over the code's own
    string literals, never its prose: the module docstring legitimately
    NAMES `signal_reading` when explaining why `learned_rate.py` is a
    separate module."""
    src = pathlib.Path(rp.__file__).read_text()
    tree = ast.parse(src)
    saw_hold = False
    for s in _non_docstring_string_constants(tree):
        # "signal_reading" is a substring of "signal_reading_hold", so every
        # occurrence of the bare table name in a real SQL literal must be
        # part of the longer, correct one.
        idx = 0
        while True:
            idx = s.find("signal_reading", idx)
            if idx == -1:
                break
            after = s[idx: idx + len("signal_reading_hold")]
            assert after == "signal_reading_hold", (
                f"a bare 'signal_reading' reference in a code literal does "
                f"not belong to 'signal_reading_hold': {s!r}")
            saw_hold = True
            idx += len("signal_reading")
    assert saw_hold, "the module never references signal_reading_hold at all"


def test_the_model_confidence_moved_a_prior():
    """Structural: this module never reads a model-asserted belief number at
    all -- checked by its source never naming that field, not by convention.
    """
    src = pathlib.Path(rp.__file__).read_text()
    assert "confidence" not in src.lower()


def test_a_reading_prior_carried_a_number_a_caller_could_trade_on():
    """No field on `PriorVerdict` may express a price, a size, a limit or a
    contract -- the same structural rule `TagEligibility` documents for the
    five-minute gate."""
    assert rp.tradeable_field_names() == ()


# =========================================================================
# SIG5-C: hysteresis is judged within ONE study, never across studies
# (design DESIGN-SIG5-macd-strength-2026-09-28.md section 6.3, F18)
# =========================================================================
READINGS_PER_SESSION = 4


def _seed_refuting_sessions(conn, tag: str, days: list[dt.date]) -> None:
    """``READINGS_PER_SESSION`` flat-based readings per session, one in ten
    correct: clearly `refuted`, and no single session carries enough of the
    evidence for leave-one-session-out to fail."""
    for i, d in enumerate(days):
        _seed_flat_base(conn, d)
        for j in range(READINGS_PER_SESSION):
            _seed_reading(conn, tag, d,
                          correct=((i * READINGS_PER_SESSION + j) % 10 == 0),
                          offset_min=1000.0 + j * (H + 10))


def _look(conn, days, study_start, look_no):
    day = _look_date(days, study_start, look_no=look_no)
    pv = rp.evaluate(conn, tag=TAG, horizon_min=H, market_date=day,
                     as_of=_as_of(day), armed=True)
    assert pv is not None
    return pv


def test_two_agreeing_looks_in_one_study_still_confirm_a_status(conn):
    """The same-study counter-case to F18: scoping `_previous` to one study
    must not stop a study confirming itself. Two consecutive looks of the
    SAME study that agree, with leave-one-session-out holding, are exactly
    what moves a status; the first look alone never does."""
    days = _trading_days(dt.date(2026, 9, 14), 40)
    start = days[0]
    _seed_refuting_sessions(conn, TAG, days[:20])

    pv1 = _look(conn, days, start, 1)
    assert pv1.study_start == start
    assert pv1.verdict == "refuted" and pv1.loso_holds is True
    assert pv1.status == "insufficient"          # one look is not two

    pv2 = _look(conn, days, start, 2)
    assert pv2.study_start == start
    assert pv2.verdict == "refuted" and pv2.loso_holds is True
    assert pv2.status == "refuted"                # the second agreeing look


def test_a_new_study_inherited_the_old_studys_verdict(conn):
    """F18 / CC-C1. ``reading_prior._previous`` found the last verdict by tag
    and horizon only. ``study_start`` is derived from the earliest countable
    row, so it moves when those rows are later excluded (a degraded period
    found after the fact) -- and the first look of the NEW study then saw
    the OLD study's last verdict as its 'previous look', and confirmed or
    inherited a status the new study never earned. One agreeing look became
    two, the repeated-looks error the bounded study exists to prevent."""
    days = _trading_days(dt.date(2026, 9, 14), 80)

    # Study 1: two agreeing looks -> a confirmed `refuted` status.
    _seed_refuting_sessions(conn, TAG, days[:20])
    start_before = rp.study_start(conn, tag=TAG, horizon_min=H)
    assert start_before == days[0]
    _look(conn, days, start_before, 1)
    old = _look(conn, days, start_before, 2)
    assert old.status == "refuted" and old.study_start == start_before

    # Every study-1 reading is later found to be from a degraded period.
    conn.execute(
        "UPDATE signal_reading_hold SET excluded_reason = 'degraded'"
        " WHERE tag = ? AND market_date < ?",
        (TAG, days[20].isoformat()))

    # Study 2 begins after study 1's last look, on the same tag and horizon.
    s2_days = days[22:36]
    _seed_refuting_sessions(conn, TAG, s2_days)
    start_after = rp.study_start(conn, tag=TAG, horizon_min=H)
    assert start_after == s2_days[0]
    assert start_before != start_after          # the fixture really moved it
    first_look_day = _look_date(days, start_after, look_no=1)
    assert first_look_day > old.look_date       # so the old row IS "earlier"

    first = _look(conn, days, start_after, 1)
    assert first.study_start == start_after
    assert first.look_no == 1
    assert first.verdict == "refuted" and first.loso_holds is True
    # One look of a new study is one look: the old study's status is not
    # this study's to inherit, and the old verdict is not its first vote.
    assert first.status == "insufficient"


def test_a_new_study_inherited_the_old_studys_status_when_the_verdicts_differ(conn):
    """The `prev.status` carry-forward half of F18: even where the new
    study's first look does NOT agree with the old verdict, the old status
    must not be carried forward into it."""
    days = _trading_days(dt.date(2026, 9, 14), 80)
    _seed_refuting_sessions(conn, TAG, days[:20])
    start_before = rp.study_start(conn, tag=TAG, horizon_min=H)
    _look(conn, days, start_before, 1)
    old = _look(conn, days, start_before, 2)
    assert old.status == "refuted"

    conn.execute(
        "UPDATE signal_reading_hold SET excluded_reason = 'degraded'"
        " WHERE tag = ? AND market_date < ?",
        (TAG, days[20].isoformat()))
    # Study 2 is below the sample floor: its own verdict is `insufficient`.
    _seed_tag_over_sessions(conn, TAG, days[22:32], wins=5)
    start_after = rp.study_start(conn, tag=TAG, horizon_min=H)
    assert start_before != start_after

    first = _look(conn, days, start_after, 1)
    assert first.study_start == start_after
    assert first.verdict == "insufficient"
    assert first.status == "insufficient"       # not the old study's "refuted"


def test_the_oldest_look_of_a_study_was_taken_as_its_previous_look(conn):
    """Ordering guard on `_previous`: with three looks in one study the
    'previous look' of look 3 is look 2 (the latest), never look 1. Look 1
    here is below the floor (`insufficient`); looks 2 and 3 both refute. If
    the OLDEST earlier look were taken, look 3 would compare against look 1's
    `insufficient` and fail to confirm the status that looks 2 and 3 agree
    on."""
    days = _trading_days(dt.date(2026, 9, 14), 60)
    start = days[0]
    for i, d in enumerate(days[:30]):
        _seed_flat_base(conn, d)
        per_session = 2 if i < 10 else READINGS_PER_SESSION
        for j in range(per_session):
            _seed_reading(conn, TAG, d, correct=((i * 4 + j) % 10 == 0),
                          offset_min=1000.0 + j * (H + 10))

    pv1 = _look(conn, days, start, 1)
    assert pv1.verdict == "insufficient"
    pv2 = _look(conn, days, start, 2)
    assert pv2.verdict == "refuted" and pv2.loso_holds is True
    assert pv2.status == "insufficient"          # look 1 did not agree
    pv3 = _look(conn, days, start, 3)
    assert pv3.verdict == "refuted" and pv3.loso_holds is True
    assert pv3.status == "refuted"               # looks 2 and 3 agree


def test_a_look_re_run_confirmed_itself(conn):
    """Ordering guard on `_previous`: a retried cycle re-evaluates the same
    look date, and that look must never be its own 'previous look'. If the
    `look_date < ?` bound is lost, look 1 re-run sees its own `refuted` row
    and promotes itself to a status on one look."""
    days = _trading_days(dt.date(2026, 9, 14), 40)
    start = days[0]
    _seed_refuting_sessions(conn, TAG, days[:20])
    first = _look(conn, days, start, 1)
    again = _look(conn, days, start, 1)
    assert first.status == again.status == "insufficient"
    assert again.verdict == "refuted"


# Column names a future change might plausibly add to `signal_reading_hold`
# to carry a rule's stated strength. The guard below does not depend on any
# of them being the one that is used: it adds all of them, with values that
# differ between the two runs AND run against the outcome, so a reader that
# filters, weights, orders or thresholds on ANY column changes the result.
_STRENGTH_LIKE_COLUMNS = ("macd_strength", "strength", "confidence", "conf",
                          "score", "weight", "magnitude", "rule_rev")


def _prior_fingerprint(c, days, start):
    return [dataclasses.asdict(_look(c, days, start, look_no))
            for look_no in (1, 2)]


def test_the_macd_strength_moved_the_prior(tmp_path):
    """CC-C2: identical verdicts whether the hold rows came from revision 1
    of the MACD strength (0.21) or revision 2 (0.50). The defect guarded is
    a FUTURE hold column that carries a strength into the prior, under ANY
    name. Built by giving the table every plausible strength-like column on
    both connections, with different values per run; in run 2 the value is
    HIGH on a wrong reading and LOW on a right one, so a reader that
    filters, weights or thresholds on any of them changes a count. The whole
    verdict is compared, not a chosen subset of its fields."""
    days = _trading_days(dt.date(2026, 9, 14), 40)
    start = days[0]
    out = []
    for name, high, low in (("rev1", 0.21, 0.21), ("rev2", 0.90, 0.10)):
        c = connect_with_hold_tables(tmp_path / f"{name}.sqlite3")
        try:
            for col in _STRENGTH_LIKE_COLUMNS:
                c.execute(f"ALTER TABLE signal_reading_hold ADD COLUMN {col} REAL")
            _seed_refuting_sessions(c, TAG, days[:20])
            for col in _STRENGTH_LIKE_COLUMNS:
                c.execute(f"UPDATE signal_reading_hold SET {col} ="
                          " CASE WHEN correct = 1 THEN ? ELSE ? END"
                          " WHERE tag = ?", (low, high, TAG))
            out.append(_prior_fingerprint(c, days, start))
        finally:
            c.close()
    assert out[0] == out[1]
    assert out[0][1]["verdict"] == "refuted"     # the comparison was not vacuous
    assert out[0][1]["status"] == "refuted"
    assert out[0][1]["underlying_direction_hold_n"] >= 30


# The columns of `signal_reading_hold` the prior is allowed to read. A column
# is added here only by a design that says what the prior may do with it.
_PRIOR_MAY_READ = frozenset({
    "tag", "horizon_min", "market_date", "entry_at", "resolve_after",
    "resolved", "resolved_at", "correct", "direction", "spot_source",
    "excluded_reason"})


def test_a_reading_prior_read_a_hold_column_it_was_not_reviewed_for(tmp_path):
    """CC-C2, the name-independent half. The invariance test above is only as
    wide as the column names it tries; this one is not. It asks SQLite itself
    (the authorizer sees every column a statement reads, in a SELECT list,
    a WHERE, an ORDER BY or through ``SELECT *``) and fails on ANY read
    outside the reviewed set, whatever the column is called and whatever the
    data in it happens to be. Adding a column for a future rule's strength,
    then reading it here, fails this build rather than relying on someone to
    notice (F12: the prior must not be able to see strength)."""
    days = _trading_days(dt.date(2026, 9, 14), 40)
    start = days[0]
    c = connect_with_hold_tables(tmp_path / "auth.sqlite3")
    try:
        c.execute("ALTER TABLE signal_reading_hold ADD COLUMN a_future_column REAL")
        _seed_refuting_sessions(c, TAG, days[:20])
        day = _look_date(days, start, look_no=1)
        read: set[tuple[str, str]] = set()

        def authorizer(action, arg1, arg2, dbname, source):
            if action == sqlite3.SQLITE_READ:
                read.add((arg1, arg2))
            return sqlite3.SQLITE_OK

        c.set_authorizer(authorizer)
        try:
            pv = rp.evaluate(c, tag=TAG, horizon_min=H, market_date=day,
                             as_of=_as_of(day), armed=True)
        finally:
            c.set_authorizer(None)
        assert pv is not None and pv.underlying_direction_hold_n >= 30
    finally:
        c.close()
    hold_read = {col for table, col in read if table == "signal_reading_hold"}
    assert hold_read, "the authorizer saw no read: the guard is vacuous"
    assert hold_read <= _PRIOR_MAY_READ, sorted(hold_read - _PRIOR_MAY_READ)
