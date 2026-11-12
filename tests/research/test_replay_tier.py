"""Regression tests for the replay tier (``tbot.research.replay_tier``).

Every test is named after the mistake it guards, and each was shown RED with its
defect reinstated before it was called green (``HANDOFF-REPORT.md``). Fixtures are
small synthetic sessions generated here: there is no recorded bar in this clone.

The sessions are built from a price path ``p[k]`` (the price at the START of minute
``k``): bar ``k`` opens at ``p[k]`` and closes at ``p[k + 1]``, so a signal bar's close
and the next bar's open are the same number unless a test makes them differ.
"""

from __future__ import annotations

import ast
import csv
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from tbot.market_calendar import session_for
from tbot.research import replay_tier as rt

ET = ZoneInfo("America/New_York")
HERE = Path(__file__).resolve()
FIXTURES = HERE.parents[1] / "fixtures"
SRC_TBOT = HERE.parents[2] / "src" / "tbot"
EXAMPLE = FIXTURES / "replay_tier_registry_example.json"

NOW = dt.datetime(2026, 10, 14, 1, 30, tzinfo=ET)
"""An evaluation start in the small hours, so the in-session refusal cannot fire."""
REGISTERED_AT = dt.datetime(2026, 10, 13, 22, 0, tzinfo=ET)
CUTOFF = dt.date(2026, 6, 1)
BASE = 200.0


# ------------------------------------------------------------------ builders
def trading_days(n: int, start: dt.date = dt.date(2026, 1, 5)) -> list[dt.date]:
    out: list[dt.date] = []
    day = start
    while len(out) < n:
        if session_for(day) is not None:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def minutes_of(day: dt.date) -> int:
    sess = session_for(day)
    assert sess is not None
    return sess.minutes


def session_from_prices(day: dt.date, prices: np.ndarray) -> rt.SessionBars:
    """``prices[k]`` is the price at the start of minute ``k``; one more than the minutes."""
    sess = session_for(day)
    assert sess is not None
    p = np.asarray(prices, dtype=float)
    assert p.shape[0] == sess.minutes + 1, (p.shape, sess.minutes)
    return rt.SessionBars(day, int(sess.open.timestamp()), sess.minutes, p[:-1].copy(),
                          p[1:].copy(), 0, sess.open.hour * 60 + sess.open.minute)


def with_arrays(s: rt.SessionBars, *, open_: np.ndarray | None = None,
                close: np.ndarray | None = None) -> rt.SessionBars:
    return rt.SessionBars(s.day, s.open_epoch, s.minutes, s.open if open_ is None else open_,
                          s.close if close is None else close, s.carried, s.open_clock_min)


def follow_session(day: dt.date, ret_bp: float, *, first_move_pct: float = 0.4,
                   hold: int = 30) -> rt.SessionBars:
    """A first-minute move of ``first_move_pct``; the price then moves ``ret_bp`` over the hold."""
    fill = BASE * (1 + first_move_pct / 100.0)
    p = np.full(minutes_of(day) + 1, fill)
    p[0] = BASE
    p[1 + hold:] = fill * (1 + ret_bp / 1e4)
    return session_from_prices(day, p)


def standardised(n: int, mean: float, sd: float, seed: int) -> np.ndarray:
    """``n`` values with exactly this mean and sample sd, so a t statistic is a design choice."""
    z = np.random.RandomState(seed).standard_normal(n)
    z = (z - z.mean()) / z.std(ddof=1)
    return mean + sd * z


def scenario(train: tuple[int, float, float], hold: tuple[int, float, float]
             ) -> tuple[dict[dt.date, rt.SessionBars], dt.date]:
    """Sessions whose followed-move returns have the given (n, mean bp, sd bp) before and
    after the cutoff, and the cutoff (the first hold-out day)."""
    n_t, n_h = train[0], hold[0]
    days = trading_days(n_t + n_h)
    rets = np.concatenate([standardised(n_t, train[1], train[2], 1),
                           standardised(n_h, hold[1], hold[2], 2)])
    sessions = {d: follow_session(d, float(r)) for d, r in zip(days, rets, strict=True)}
    return sessions, days[n_t]


def load_of(sessions: dict[dt.date, rt.SessionBars],
            skipped: dict[str, int] | None = None) -> rt.BarLoad:
    days = sorted(sessions)
    return rt.BarLoad(sessions, skipped or {}, 0, {}, 0, 1,
                      days[0] if days else None, days[-1] if days else None)


FOLLOW = {"name": "follow_0931_30m",
          "entry": {"rule": "follow_move", "threshold": 0.30, "at_minute": "09:31"},
          "exit": {"rule": "fixed_minutes", "n": 30}, "direction": "both"}


def hyp(name: str = "h", *, rule: str = "follow_move", threshold: float = 0.30,
        at: str = "09:31", until: str | None = None, exit_rule: dict | None = None,
        direction: str = "both") -> dict:
    entry: dict = {"rule": rule, "threshold": threshold, "at_minute": at}
    if until is not None:
        entry["until_minute"] = until
    return {"name": name, "entry": entry,
            "exit": exit_rule or {"rule": "fixed_minutes", "n": 30}, "direction": direction}


def write_registry(directory: Path, hyps: list[dict], *, cutoff: dt.date = CUTOFF,
                   cost: float = 0.0, example: bool = False,
                   name: str = "registry.json") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    body = {"schema": 1, "example": example, "holdout_cutoff": cutoff.isoformat(),
            "round_trip_cost_bp": cost, "hypotheses": hyps}
    path = directory / name
    path.write_text(json.dumps(body))
    return path


def one(directory: Path, **kw) -> rt.Hypothesis:
    """One hypothesis, parsed and validated by the real registry loader."""
    return rt.load_registry(write_registry(directory, [hyp(**kw)])).hypotheses[0]


def add_other_registrations(log_path: Path, count: int, *, at: dt.datetime) -> None:
    """Hypotheses registered by earlier studies: in the family, never graded in this run."""
    with log_path.open("a") as fh:
        for i in range(count):
            fh.write(json.dumps({
                "kind": "registration", "name": f"earlier-study-{i}",
                "sha256": hashlib.sha256(f"earlier-{i}".encode()).hexdigest(),
                "registered_at": at.astimezone(dt.UTC).isoformat()}) + "\n")


def graded(directory: Path, hyps: list[dict], sessions: dict[dt.date, rt.SessionBars],
           cutoff: dt.date, *, cost: float = 0.0, others: int = 0,
           example: bool = False) -> dict:
    registry = rt.load_registry(write_registry(directory, hyps, cutoff=cutoff, cost=cost,
                                               example=example))
    log_path = directory / "log.jsonl"
    rt.register(registry, log_path, now=REGISTERED_AT)
    if others:
        add_other_registrations(log_path, others, at=REGISTERED_AT)
    return rt.grade(registry, rt.read_registry_log(log_path), lambda: load_of(sessions),
                    clock=lambda: NOW, bar_source="synthetic fixture")


def row(result: dict, name: str = "follow_0931_30m") -> dict:
    return next(r for r in result["hypotheses"] if r["name"] == name)


Row = tuple[str, float, float, float, float, float]


def write_csv(path: Path, rows: list[Row]) -> None:
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["ts_utc", "open", "high", "low", "close", "volume"])
        for r in rows:
            w.writerow(r)


def session_csv(sess: rt.SessionBars, *, skip: frozenset[int] | set[int] = frozenset()
                ) -> list[Row]:
    out: list[Row] = []
    for k in range(sess.minutes):
        if k in skip:
            continue
        ts = dt.datetime.fromtimestamp(sess.open_epoch + 60 * k, tz=dt.UTC)
        o, c = float(sess.open[k]), float(sess.close[k])
        out.append((ts.strftime("%Y-%m-%dT%H:%M:%SZ"), o, max(o, c) + 0.01,
                    min(o, c) - 0.01, c, 100.0))
    return out


# ============================================================ 1. registration first
def test_a_hypothesis_was_graded_without_being_registered_first(tmp_path):
    """No log entry: refuse, and refuse BEFORE a single bar is read."""
    sessions, cutoff = scenario((40, 10.0, 30.0), (20, 10.0, 30.0))
    registry = rt.load_registry(write_registry(tmp_path, [FOLLOW], cutoff=cutoff))
    calls: list[int] = []

    def spy() -> rt.BarLoad:
        calls.append(1)
        return load_of(sessions)

    with pytest.raises(rt.NotRegisteredError, match="register first"):
        rt.grade(registry, rt.read_registry_log(tmp_path / "log.jsonl"), spy,
                 clock=lambda: NOW)
    assert calls == [], "a bar was read before the hypothesis was registered"


def test_a_hypothesis_registered_after_the_evaluation_began_was_graded(tmp_path):
    sessions, cutoff = scenario((40, 10.0, 30.0), (20, 10.0, 30.0))
    registry = rt.load_registry(write_registry(tmp_path, [FOLLOW], cutoff=cutoff))
    log_path = tmp_path / "log.jsonl"
    rt.register(registry, log_path, now=NOW + dt.timedelta(minutes=1))   # after the start
    calls: list[int] = []

    def spy() -> rt.BarLoad:
        calls.append(1)
        return load_of(sessions)

    with pytest.raises(rt.NotRegisteredError, match="not before the evaluation began"):
        rt.grade(registry, rt.read_registry_log(log_path), spy, clock=lambda: NOW)
    assert calls == []


def test_a_hypothesis_edited_after_it_was_registered_was_graded_under_its_old_name(tmp_path):
    """Name alone is not identity: the sha256 of the JSON is, so an edit is a new trial."""
    sessions, cutoff = scenario((40, 10.0, 30.0), (20, 10.0, 30.0))
    log_path = tmp_path / "log.jsonl"
    original = rt.load_registry(write_registry(tmp_path, [FOLLOW], cutoff=cutoff))
    rt.register(original, log_path, now=REGISTERED_AT)
    edited = dict(FOLLOW, entry={**FOLLOW["entry"], "threshold": 0.25})
    registry = rt.load_registry(write_registry(tmp_path, [edited], cutoff=cutoff,
                                               name="edited.json"))
    with pytest.raises(rt.NotRegisteredError, match="an edited hypothesis is a new one"):
        rt.grade(registry, rt.read_registry_log(log_path), lambda: load_of(sessions),
                 clock=lambda: NOW)


def test_a_cost_change_kept_the_same_registration(tmp_path):
    """The round-trip cost decides every net number, so it is part of what is registered."""
    sessions, cutoff = scenario((40, 10.0, 30.0), (20, 10.0, 30.0))
    log_path = tmp_path / "log.jsonl"
    cheap = rt.load_registry(write_registry(tmp_path, [FOLLOW], cutoff=cutoff, cost=1.0))
    rt.register(cheap, log_path, now=REGISTERED_AT)
    kind = rt.load_registry(write_registry(tmp_path, [FOLLOW], cutoff=cutoff, cost=0.0,
                                           name="kinder.json"))
    assert kind.hypotheses[0].sha256 != cheap.hypotheses[0].sha256
    with pytest.raises(rt.NotRegisteredError):
        rt.grade(kind, rt.read_registry_log(log_path), lambda: load_of(sessions),
                 clock=lambda: NOW)


def test_a_holdout_cutoff_moved_after_registration_was_graded(tmp_path):
    """The cutoff is part of what is registered: moving it is a new hypothesis."""
    sessions, cutoff = scenario((40, 10.0, 30.0), (20, 10.0, 30.0))
    log_path = tmp_path / "log.jsonl"
    rt.register(rt.load_registry(write_registry(tmp_path, [FOLLOW], cutoff=cutoff)),
                log_path, now=REGISTERED_AT)
    moved = rt.load_registry(write_registry(
        tmp_path, [FOLLOW], cutoff=cutoff + dt.timedelta(days=7), name="moved.json"))
    with pytest.raises(rt.NotRegisteredError):
        rt.grade(moved, rt.read_registry_log(log_path), lambda: load_of(sessions),
                 clock=lambda: NOW)


def test_a_naive_registration_time_was_read_as_utc(tmp_path):
    log_path = tmp_path / "log.jsonl"
    log_path.write_text(json.dumps({
        "kind": "registration", "name": "x", "sha256": "0" * 64,
        "registered_at": "2026-10-13T22:00:00"}) + "\n")
    with pytest.raises(rt.RegistryLogError, match="not timezone-aware"):
        rt.read_registry_log(log_path)
    with pytest.raises(rt.NaiveTimestampError):
        rt.register(rt.load_registry(EXAMPLE), tmp_path / "other.jsonl",
                    now=dt.datetime(2026, 10, 13, 22, 0))


def test_an_unreadable_log_line_was_skipped_and_the_family_shrank(tmp_path):
    log_path = tmp_path / "log.jsonl"
    log_path.write_text('{"kind": "registration", "name": "x"\n')
    with pytest.raises(rt.RegistryLogError, match="line 1"):
        rt.read_registry_log(log_path)


def test_a_duplicated_log_line_kept_the_later_stamp(tmp_path):
    """A hand-edited log may hold one hypothesis twice; the earlier stamp is the registration."""
    log_path = tmp_path / "log.jsonl"
    early, late = REGISTERED_AT - dt.timedelta(days=3), REGISTERED_AT
    sha = "a" * 64
    with log_path.open("w") as fh:
        for stamp in (late, early):
            fh.write(json.dumps({"kind": "registration", "name": "x", "sha256": sha,
                                 "registered_at": stamp.astimezone(dt.UTC).isoformat()}) + "\n")
    log = rt.read_registry_log(log_path)
    assert log.k == 1
    assert log.entries[("x", sha)] == early.astimezone(dt.UTC)


def test_the_default_clock_was_naive():
    stamp = rt._default_clock()
    assert stamp.tzinfo is not None and stamp.utcoffset() == dt.timedelta(0)


def test_registering_twice_wrote_the_hypothesis_twice(tmp_path):
    """A write is idempotent on (name, sha256): a retry cannot grow the family."""
    registry = rt.load_registry(EXAMPLE)
    log_path = tmp_path / "log.jsonl"
    assert len(rt.register(registry, log_path, now=REGISTERED_AT)) == 3
    assert rt.register(registry, log_path, now=NOW) == []
    log = rt.read_registry_log(log_path)
    assert log.k == 3
    assert set(log.entries.values()) == {REGISTERED_AT.astimezone(dt.UTC)}


# ============================================================ 2. timing
def test_a_signal_fired_and_filled_on_the_same_bar(tmp_path):
    """The signal bar closes at 200.80; the next bar opens at 201.60. The fill is 201.60."""
    day = trading_days(1)[0]
    base = follow_session(day, 0.0)           # bar 0 closes 200.80, then flat
    open_ = base.open.copy()
    open_[1] = 201.60                         # the bar after the signal opens higher
    open_[31] = 202.00                        # the print a 30 minute hold exits at
    sess = with_arrays(base, open_=open_)
    (w,) = rt.windows_for_session(one(tmp_path), sess, cost_bp=0.0)
    assert w.signal_t == 1 and w.fill_k == 1
    assert w.fill_price == pytest.approx(201.60), "filled on the signal bar's own close"
    assert w.exit_price == pytest.approx(202.00)
    assert w.gross_bp == pytest.approx((202.00 / 201.60 - 1) * 1e4)


def test_an_exit_filled_on_the_bar_that_fired_it(tmp_path):
    """Take-profit fires on a CLOSE at +25 bp; the next open is +22 bp and that is the fill."""
    day = trading_days(1)[0]
    fill = BASE * 1.004
    base = follow_session(day, 0.0)
    open_, close = base.open.copy(), base.close.copy()
    close[5] = fill * (1 + 25e-4)             # bar 5 closes through the 20 bp target
    open_[6:] = fill * (1 + 22e-4)            # bar 6 opens a little lower
    close[6:] = fill * (1 + 22e-4)
    h = one(tmp_path, exit_rule={"rule": "take_profit_bp", "x": 20})
    (w,) = rt.windows_for_session(h, with_arrays(base, open_=open_, close=close), cost_bp=0.0)
    assert w.exit_kind == "take_profit_bp" and w.exit_k == 6
    assert w.exit_price == pytest.approx(fill * (1 + 22e-4)), "filled on the firing close"
    assert w.gross_bp == pytest.approx(22.0)


def test_a_profit_lock_fired_before_it_was_armed(tmp_path):
    """A path that peaks at +10 bp never arms a 20 bp lock; it runs to the close."""
    day = trading_days(1)[0]
    fill = BASE * 1.004
    h = one(tmp_path, exit_rule={"rule": "profit_lock", "arm": 20, "drag": 15})
    p = np.full(minutes_of(day) + 1, fill)
    p[0] = BASE
    p[5:9] = fill * (1 + 10e-4)
    p[9:] = fill * (1 - 5e-4)                 # 15 under its peak, but the peak never armed it
    (w,) = rt.windows_for_session(h, session_from_prices(day, p), cost_bp=0.0)
    assert w.exit_kind == "session_end" and w.exit_k == minutes_of(day)
    # and an armed lock does fire: +30 bp peak, then a give-back past 15 bp
    p2 = np.full(minutes_of(day) + 1, fill)
    p2[0] = BASE
    p2[5:7] = fill * (1 + 30e-4)
    p2[7:] = fill * (1 + 14e-4)
    (w2,) = rt.windows_for_session(h, session_from_prices(day, p2), cost_bp=0.0)
    assert w2.exit_kind == "profit_lock"
    assert w2.exit_price == pytest.approx(fill * (1 + 14e-4))


def test_a_short_trade_was_credited_the_long_return(tmp_path):
    """A down move followed short earns when the price keeps falling."""
    day = trading_days(1)[0]
    sess = follow_session(day, -50.0, first_move_pct=-0.4)
    (w,) = rt.windows_for_session(one(tmp_path), sess, cost_bp=0.0)
    assert w.side == -1
    assert w.gross_bp == pytest.approx(50.0), "a short was credited the long return"


def test_a_long_only_hypothesis_took_the_short_side(tmp_path):
    day = trading_days(1)[0]
    h = one(tmp_path, direction="long")
    down = follow_session(day, 10.0, first_move_pct=-0.4)
    assert rt.windows_for_session(h, down, cost_bp=0.0) == []
    (w,) = rt.windows_for_session(h, follow_session(day, 10.0), cost_bp=0.0)
    assert w.side == 1


def test_a_short_only_hypothesis_took_the_long_side(tmp_path):
    day = trading_days(1)[0]
    h = one(tmp_path, direction="short")
    assert rt.windows_for_session(h, follow_session(day, 10.0), cost_bp=0.0) == []
    down = follow_session(day, 10.0, first_move_pct=-0.4)
    (w,) = rt.windows_for_session(h, down, cost_bp=0.0)
    assert w.side == -1


def test_a_modelled_round_trip_cost_was_left_out_of_the_replay_return(tmp_path):
    sessions, cutoff = scenario((40, 12.0, 30.0), (20, 12.0, 30.0))
    result = graded(tmp_path, [FOLLOW], sessions, cutoff, cost=7.0)
    r = row(result)
    assert r["train"]["mean_bp_gross"] == pytest.approx(12.0, abs=1e-6)
    assert r["train"]["mean_bp_net"] == pytest.approx(5.0, abs=1e-6)
    assert result["registry"]["round_trip_cost_bp"] == 7.0


def test_a_hold_that_crossed_the_close_was_carried_overnight(tmp_path):
    """A 30 minute hold from 15:50 is flattened at the close, and the window says so."""
    day = trading_days(1)[0]
    m = minutes_of(day)
    p = np.full(m + 1, BASE * 1.004)
    p[0] = BASE
    (w,) = rt.windows_for_session(one(tmp_path, at="15:50"), session_from_prices(day, p),
                                  cost_bp=0.0)
    assert w.exit_kind == "session_end" and w.exit_k == m


def test_a_signal_on_the_last_bar_filled_past_the_close(tmp_path):
    """A signal known at 15:59 fills at the last bar's open and flattens at its close."""
    day = trading_days(1)[0]
    m = minutes_of(day)
    p = np.full(m + 1, BASE * 1.004)
    p[0] = BASE
    (w,) = rt.windows_for_session(one(tmp_path, at="15:59"), session_from_prices(day, p),
                                  cost_bp=0.0)
    assert w.fill_k == m - 1 and w.exit_k == m


# ============================================================ 3. independence
def test_a_same_day_cluster_counted_as_independent_windows(tmp_path):
    """Every minute of the day clears the threshold and every 5 minute hold is disjoint.

    Counting each signal would give hundreds of windows a session; the rule is one.
    """
    days = trading_days(40)
    spec = hyp("cluster", until="15:59", exit_rule={"rule": "fixed_minutes", "n": 5})
    sessions = {}
    for d in days:
        p = np.full(minutes_of(d) + 1, BASE * 1.004)
        p[0] = BASE
        sessions[d] = session_from_prices(d, p)
    h = rt.load_registry(write_registry(tmp_path, [spec])).hypotheses[0]
    assert len(list(rt._signals(h, sessions[days[0]]))) > 100, "the fixture is not a cluster"
    r = row(graded(tmp_path / "run", [spec], sessions, days[-1]), "cluster")
    assert r["sessions_graded"] == len(days)
    assert r["train"]["n_windows"] == len(days) - 1      # one per session, before the cutoff
    assert r["holdout"]["n_windows"] == 1                 # and one on the last day


def test_the_last_signal_of_the_day_was_graded_instead_of_the_first(tmp_path):
    """Every minute of the day is a signal, at two different prices. The window is the
    FIRST: nobody can know at 09:31 that a signal at 15:59 is the last of the day."""
    day = trading_days(1)[0]
    p = np.full(minutes_of(day) + 1, BASE * 1.004)
    p[0] = BASE
    p[100:] = BASE * 1.0055
    h = one(tmp_path, until="15:59", exit_rule={"rule": "fixed_minutes", "n": 5})
    sess = session_from_prices(day, p)
    signals = list(rt._signals(h, sess))
    assert signals[0][0] == 1 and signals[-1][0] == 389 and len(signals) > 300
    (w,) = rt.windows_for_session(h, sess, cost_bp=0.0)
    assert w.signal_t == 1, "the last signal of the day was graded"
    assert w.fill_price == pytest.approx(BASE * 1.004)


# ============================================================ 4. floors and multiplicity
def test_a_hypothesis_below_thirty_windows_was_reported_as_a_finding(tmp_path):
    """Twenty-nine perfect windows carry no mean, no t, no interval and no verdict stronger
    than INSUFFICIENT; the thirtieth is the first that does."""
    sessions, cutoff = scenario((29, 50.0, 10.0), (20, 50.0, 10.0))
    r = row(graded(tmp_path / "n29", [FOLLOW], sessions, cutoff))
    assert r["verdict"] == rt.INSUFFICIENT
    for key in ("mean_bp_net", "mean_bp_gross", "t", "p_two_sided"):
        assert r["train"][key] is None, key
    assert r["train"]["bootstrap"]["interval_bp"] is None
    assert r["bar"]["clears_bar"] is False

    sessions30, cutoff30 = scenario((30, 50.0, 10.0), (30, 50.0, 10.0))
    r30 = row(graded(tmp_path / "n30", [FOLLOW], sessions30, cutoff30))
    assert r30["train"]["insufficient"] is False
    assert r30["train"]["mean_bp_net"] == pytest.approx(50.0)
    assert r30["verdict"] == rt.CANDIDATE


def test_the_significance_bar_ignored_how_many_hypotheses_were_tried(tmp_path):
    """The same data clears alone and does not clear as one of twenty tried."""
    sessions, cutoff = scenario((60, 10.0, 30.0), (30, 10.0, 30.0))
    alone = row(graded(tmp_path / "one", [FOLLOW], sessions, cutoff))
    assert alone["bar"]["k_registered"] == 1
    assert alone["train"]["p_two_sided"] < rt.ALPHA
    assert alone["verdict"] == rt.CANDIDATE

    many = row(graded(tmp_path / "twenty", [FOLLOW], sessions, cutoff, others=19))
    assert many["bar"]["k_registered"] == 20
    assert many["train"]["p_two_sided"] == pytest.approx(alone["train"]["p_two_sided"])
    assert many["train"]["p_two_sided"] < rt.ALPHA, "the unadjusted p still clears 0.05"
    assert many["bar"]["holm_adjusted_p"] == pytest.approx(
        min(1.0, 20 * many["train"]["p_two_sided"]))
    assert many["verdict"] == rt.NO_DIFFERENCE
    assert many["bar"]["clears_bar"] is False
    assert many["bar"]["bonferroni_p_bar"] == pytest.approx(0.05 / 20)
    assert many["bar"]["bonferroni_abs_t_bar"] > alone["bar"]["bonferroni_abs_t_bar"]


def test_the_normal_approximation_was_used_for_thirty_windows():
    """At df=29 the 5 percent two-sided bar is 2.045, not 1.96: the normal reading calls
    t = 2.045 a p of 0.041. Pinned against scipy and against the published table."""
    from scipy import stats

    assert rt.student_t_two_sided_p(2.045230, 29) == pytest.approx(0.05, abs=2e-6)
    assert rt.student_t_abs_bar(0.05, 29) == pytest.approx(2.045230, abs=1e-5)
    for t, df in [(0.0, 5), (0.5, 3), (1.7, 12), (2.4, 29), (3.3, 59), (5.0, 199), (8.0, 1999)]:
        want = 2.0 * stats.t.sf(t, df)
        assert rt.student_t_two_sided_p(t, df) == pytest.approx(want, rel=1e-7, abs=1e-15)
    for p, df in [(0.05 / 3, 59), (0.05 / 20, 59), (0.05 / 100, 1500)]:
        assert rt.student_t_abs_bar(p, df) == pytest.approx(stats.t.isf(p / 2, df), rel=1e-7)


def test_a_bootstrap_resampled_fewer_windows_than_it_had():
    """A percentile interval of the mean of n windows has a width of about 2 x 1.96 x sd / sqrt(n).
    Resampling half as many windows widens it by sqrt(2): 41 percent."""
    n, sd = 100, 30.0
    lo, hi = rt.bootstrap_interval(standardised(n, 10.0, sd, 5))
    assert hi - lo == pytest.approx(2 * 1.96 * sd / np.sqrt(n), rel=0.12)


def test_the_degrees_of_freedom_were_n_not_n_minus_one(tmp_path):
    """Thirty windows have 29 degrees of freedom, and the p-value is read at 29."""
    from scipy import stats

    sessions, cutoff = scenario((30, 20.0, 30.0), (30, 20.0, 30.0))
    train = row(graded(tmp_path, [FOLLOW], sessions, cutoff))["train"]
    t = 20.0 / (30.0 / np.sqrt(30))
    assert train["df"] == 29
    assert train["t"] == pytest.approx(t)
    assert train["p_two_sided"] == pytest.approx(2 * stats.t.sf(t, 29), rel=1e-6)


def test_the_standard_deviation_divided_by_n_instead_of_n_minus_one(tmp_path):
    """The sample sd (ddof=1) of the planted returns is 30; ddof=0 would give 29.49 and
    inflate t by about 1.7 percent at thirty windows."""
    sessions, cutoff = scenario((30, 20.0, 30.0), (30, 20.0, 30.0))
    train = row(graded(tmp_path, [FOLLOW], sessions, cutoff))["train"]
    assert train["sd_bp"] == pytest.approx(30.0, abs=1e-6)
    assert train["t"] == pytest.approx(20.0 / (30.0 / np.sqrt(30)), rel=1e-9)


def test_a_bootstrap_interval_could_not_be_reproduced_from_its_seed(tmp_path):
    x = standardised(60, 10.0, 30.0, 3)
    a = rt.bootstrap_interval(x)
    assert rt.bootstrap_interval(x) == a
    assert rt.bootstrap_interval(x, seed=rt.BOOTSTRAP_SEED + 1) != a
    lo, hi = a
    assert lo < 10.0 < hi
    sessions, cutoff = scenario((60, 10.0, 30.0), (30, 10.0, 30.0))
    boot = row(graded(tmp_path, [FOLLOW], sessions, cutoff))["train"]["bootstrap"]
    assert boot["draws"] == 2000 and boot["seed"] == rt.BOOTSTRAP_SEED and boot["level"] == 0.95
    want = rt.bootstrap_interval(standardised(60, 10.0, 30.0, 1))
    assert boot["interval_bp"] == pytest.approx(list(want), abs=1e-6)


# ============================================================ 5. the hold-out split
def test_a_hypothesis_that_flipped_sign_on_the_holdout_was_called_a_pass(tmp_path):
    """Strong on train, negative on the hold-out: not a candidate. The near miss (same sign,
    under half the size) and the pass sit beside it."""
    train = (60, 20.0, 30.0)
    flipped, cutoff = scenario(train, (30, -15.0, 30.0))
    r = row(graded(tmp_path / "flip", [FOLLOW], flipped, cutoff))
    assert r["train"]["p_two_sided"] < rt.ALPHA and r["train"]["mean_bp_net"] > 0
    assert r["holdout"]["mean_bp_net"] < 0
    assert r["holdout_check"]["same_sign"] is False
    assert r["verdict"] == rt.NO_DIFFERENCE

    shrunk, cutoff = scenario(train, (30, 5.0, 30.0))
    r = row(graded(tmp_path / "small", [FOLLOW], shrunk, cutoff))
    assert r["holdout_check"]["same_sign"] is True
    assert r["holdout_check"]["size_ratio"] == pytest.approx(0.25)
    assert r["verdict"] == rt.NO_DIFFERENCE

    held, cutoff = scenario(train, (30, 12.0, 30.0))
    r = row(graded(tmp_path / "held", [FOLLOW], held, cutoff))
    assert r["holdout_check"]["passed"] is True
    assert r["verdict"] == rt.CANDIDATE


def test_a_holdout_of_a_few_windows_confirmed_a_train_result(tmp_path):
    """Twenty-nine hold-out windows cannot confirm a train result; the thirtieth can."""
    sessions, cutoff = scenario((60, 20.0, 30.0), (29, 20.0, 30.0))
    r = row(graded(tmp_path / "n29", [FOLLOW], sessions, cutoff))
    assert r["verdict"] == rt.INSUFFICIENT
    assert "hold-out has 29 windows" in r["reason"]
    assert r["holdout"]["mean_bp_net"] is None

    sessions30, cutoff30 = scenario((60, 20.0, 30.0), (30, 20.0, 30.0))
    r30 = row(graded(tmp_path / "n30", [FOLLOW], sessions30, cutoff30))
    assert r30["holdout"]["insufficient"] is False
    assert r30["verdict"] == rt.CANDIDATE


def test_a_holdout_below_the_floor_was_printed_as_a_number(tmp_path):
    """Twenty hold-out windows are above half the floor and below the floor: the row
    carries their count and no mean, no t, no p and no interval (CLAUDE.md section 5)."""
    sessions, cutoff = scenario((60, 20.0, 30.0), (20, 20.0, 30.0))
    r = row(graded(tmp_path, [FOLLOW], sessions, cutoff))
    hold = r["holdout"]
    assert hold["n_windows"] == 20 and hold["insufficient"] is True
    for key in ("mean_bp_net", "mean_bp_gross", "sd_bp", "t", "df", "p_two_sided", "hit_rate"):
        assert hold[key] is None, key
    assert hold["bootstrap"]["interval_bp"] is None
    assert r["holdout_check"]["size_ratio"] is None and r["holdout_check"]["passed"] is False
    assert r["verdict"] == rt.INSUFFICIENT
    assert r["bar"]["clears_bar"] is True, "the train result itself cleared the bar"
    assert rt.HOLDOUT_FLOOR_WINDOWS == rt.FLOOR_WINDOWS


# ============================================================ 6. provenance
def test_a_losing_rule_was_called_a_candidate_for_a_shadow_arm(tmp_path):
    """The example's fade rule loses what the follow rule makes: significant the wrong way,
    with a hold-out of the same sign and size. A train mean at or below zero, net of cost,
    is never a candidate, however well it replicates."""
    sessions, cutoff = scenario((60, 20.0, 30.0), (30, 20.0, 30.0))
    result = graded(tmp_path, [FOLLOW, hyp("fade_0931_30m", rule="fade_move")], sessions, cutoff)
    follow, fade = row(result), row(result, "fade_0931_30m")
    assert follow["verdict"] == rt.CANDIDATE
    assert fade["train"]["mean_bp_net"] < 0 and fade["holdout"]["mean_bp_net"] < 0
    assert fade["bar"]["clears_bar"] is True, "significant, the wrong way"
    assert fade["holdout_check"]["passed"] is True, "and it replicates"
    assert fade["verdict"] == rt.NO_DIFFERENCE
    assert "below zero" in fade["reason"]


def test_the_table_printed_the_bonferroni_bar_as_if_it_were_the_pass_bar(tmp_path):
    """Holm decides, and the second-best of two clears 2.17 under a Bonferroni |t| of 2.30.
    The row carries both bars, labelled, and the table says what a pass needs."""
    days = trading_days(90)
    ra = np.concatenate([standardised(60, 20.0, 30.0, 11), standardised(30, 20.0, 30.0, 13)])
    rb = np.concatenate([standardised(60, 7.0, 25.0, 12), standardised(30, 7.0, 25.0, 14)])
    fill = BASE * 1.004
    sessions = {}
    for d, a, b in zip(days, ra, rb, strict=True):
        p = np.full(minutes_of(d) + 1, fill)
        p[0] = BASE
        p[31:46] = fill * (1 + a / 1e4)      # the 30 minute hold exits here
        p[46:] = fill * (1 + b / 1e4)        # and the 45 minute hold here
        sessions[d] = session_from_prices(d, p)
    slow = hyp("slow_follow", exit_rule={"rule": "fixed_minutes", "n": 45})
    result = graded(tmp_path, [FOLLOW, slow], sessions, days[60])
    first, second = row(result), row(result, "slow_follow")
    assert first["verdict"] == rt.CANDIDATE and second["verdict"] == rt.CANDIDATE
    bar = second["bar"]
    assert abs(second["train"]["t"]) < bar["bonferroni_abs_t_bar"], "under the Bonferroni bar"
    assert abs(second["train"]["t"]) > bar["holm_step_abs_t_bar"], "over its own Holm step"
    assert bar["holm_step_p_bar"] == pytest.approx(rt.ALPHA / 1)
    assert first["bar"]["holm_step_p_bar"] == pytest.approx(rt.ALPHA / 2)
    table = rt.render_table(result)
    header = next(ln for ln in table.splitlines() if ln.startswith("hypothesis"))
    assert "Bonf |t|" in header and "Holm |t|" in header
    assert "needs every better-ranked row" in table
    assert "is not detected" in table, "the log's limits are on the page"


def test_replay_output_claimed_option_dollars_it_never_priced(tmp_path):
    """Basis points of the underlying only: no key or value names a currency figure, and
    every row says in words that it is a modelled replay of the underlying."""
    sessions, cutoff = scenario((60, 10.0, 30.0), (30, 10.0, 30.0))
    hyps = [FOLLOW, hyp("fade", rule="fade_move")]
    result = graded(tmp_path, hyps, sessions, cutoff, cost=2.0, example=True)
    banned_keys = ("usd", "dollar", "pnl", "profit", "premium", "price_paid", "contract")

    def walk(node, path=""):
        if isinstance(node, dict):
            for key, value in node.items():
                low = str(key).lower()
                assert not any(b in low for b in banned_keys), f"{path}/{key} names money"
                walk(value, f"{path}/{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{path}[{i}]")
        elif isinstance(node, str):
            assert "$" not in node, f"{path} prints a currency symbol: {node!r}"

    walk(result)
    table = rt.render_table(result)
    assert "$" not in table
    assert result["tier"] == "replay_underlying"
    assert result["example_registry"] is True
    assert "EXAMPLE REGISTRY" in table
    assert len(result["hypotheses"]) == 2
    for r in result["hypotheses"]:
        assert r["tier"] == "replay_underlying"
        assert r["bar_source"] == "synthetic fixture"
        assert r["date_span"]["first"] and r["date_span"]["last"]
        assert set(r["sessions_skipped"]) == {"count", "reasons"}
        assert "MODELLED" in r["statement"]
        assert "No option was priced" in r["statement"]
        assert "option P&L" in r["statement"]
        assert r["verdict"] in rt.VERDICTS


def test_a_replay_row_was_missing_the_skipped_sessions_and_their_reason(tmp_path):
    day = trading_days(1)[0]
    reg = rt.load_registry(write_registry(tmp_path, [FOLLOW], cutoff=day))
    rt.register(reg, tmp_path / "log.jsonl", now=REGISTERED_AT)
    load = load_of({day: follow_session(day, 5.0)},
                   skipped={rt.SKIP_NO_OPEN_PRINT: 3, rt.SKIP_TOO_MANY_MISSING: 1})
    result = rt.grade(reg, rt.read_registry_log(tmp_path / "log.jsonl"), lambda: load,
                      clock=lambda: NOW, bar_source="b")
    skipped = row(result)["sessions_skipped"]
    assert skipped == {"count": 4, "reasons": {rt.SKIP_NO_OPEN_PRINT: 3,
                                               rt.SKIP_TOO_MANY_MISSING: 1}}
    assert "4 skipped" in rt.render_table(result)


# ============================================================ 7. isolation
def _module_name(path: Path) -> str:
    parts = list(path.relative_to(SRC_TBOT.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imports(path: Path, *, strings: bool = True) -> list[str]:
    """Every absolute module a file imports, at any depth, relative imports resolved,
    plus (``strings``) the replay tier's own dotted name spelled as a string constant."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    me = _module_name(path)
    package = me if path.name == "__init__.py" else me.rsplit(".", 1)[0]
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".")
                parts = parts[: len(parts) - (node.level - 1)]
                base = ".".join([*parts, *([node.module] if node.module else [])])
            found.append(base)
            found.extend(f"{base}.{a.name}" for a in node.names)
        elif strings and isinstance(node, ast.Constant) \
                and node.value == "tbot.research.replay_tier":
            found.append(node.value)
    return found


def test_nothing_in_the_trading_path_imports_the_replay_tier():
    """No module under src/tbot imports it, by name, by relative path or as a string.

    The spec exempts research/ from the walk; nothing there should import it either,
    since the only entry is ``python -m``, so the stricter reading is the test."""
    target = "tbot.research.replay_tier"
    offenders = []
    for path in sorted(SRC_TBOT.rglob("*.py")):
        if path.name == "replay_tier.py" and path.parent.name == "research":
            continue
        if target in _imports(path):
            offenders.append(str(path.relative_to(SRC_TBOT)))
    assert offenders == [], f"imported by the running system: {offenders}"


FORBIDDEN = ("tbot.broker", "tbot.engine", "tbot.app", "tbot.loop", "tbot.web",
             "tbot.paper_trading.web")
ALLOWED_TBOT = (
    "tbot.compute.timeto",         # market_date
    "tbot.market_calendar",        # session_for: the exchange calendar, never a list
    "tbot.learning.evidence",      # MIN_INDEPENDENT
    "tbot.research.readiness",     # MIN_TRADING_DAYS
    "tbot.research.event_study",   # holm_adjust
)


def test_the_replay_tier_imports_nothing_that_can_place_an_order():
    """Static: every import is stdlib, numpy or an allow-listed pure helper.
    Dynamic: importing it in a fresh interpreter loads none of the forbidden packages."""
    source = SRC_TBOT / "research" / "replay_tier.py"
    for name in _imports(source, strings=False):
        top = name.split(".")[0]
        if top in sys.stdlib_module_names or top == "numpy":
            continue
        assert top == "tbot", f"third-party import {name}"
        assert not any(name == f or name.startswith(f + ".") for f in FORBIDDEN), name
        assert name in {"tbot", "tbot.research", "tbot.compute", "tbot.learning"} \
            or any(name == a or name.startswith(a + ".") for a in ALLOWED_TBOT), \
            f"{name} is not on the allow-list"

    code = (
        "import sys, importlib, pathlib\n"
        "import tbot\n"
        "importlib.import_module('tbot.research.replay_tier')\n"
        f"forbidden = {FORBIDDEN!r}\n"
        "bad = sorted(m for m in sys.modules if any(m == f or m.startswith(f + '.') "
        "for f in forbidden))\n"
        "print(pathlib.Path(tbot.__file__).resolve().parent)\n"
        "print(bad)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env=dict(os.environ), timeout=180, check=False)
    assert done.returncode == 0, done.stderr
    where, bad = done.stdout.strip().splitlines()[-2:]
    assert Path(where) == SRC_TBOT.resolve(), "the child imported another checkout's tbot"
    assert bad == "[]", f"importing the replay tier loaded {bad}"


# ============================================================ 8. bars, time and the registry
def test_a_naive_bar_timestamp_was_read_as_utc(tmp_path):
    day = trading_days(1)[0]
    rows = session_csv(session_from_prices(day, np.full(minutes_of(day) + 1, BASE)))
    rows[0] = (rows[0][0].replace("Z", ""), *rows[0][1:])
    write_csv(tmp_path / "bars.csv", rows)
    with pytest.raises(rt.NaiveTimestampError, match="naive timestamp is an error"):
        rt.load_bars_dir(tmp_path)


def test_a_winter_session_was_read_on_the_summer_utc_clock(tmp_path):
    """09:30 ET is 14:30Z in January and 13:30Z in July; both are the same session."""
    winter, summer = dt.date(2026, 1, 12), dt.date(2026, 7, 13)
    bars = tmp_path / "bars"
    bars.mkdir()
    sessions = {d: follow_session(d, 10.0) for d in (winter, summer)}
    write_csv(bars / "winter.csv", session_csv(sessions[winter]))
    write_csv(bars / "summer.csv", session_csv(sessions[summer]))
    assert session_csv(sessions[winter])[0][0] == "2026-01-12T14:30:00Z"
    assert session_csv(sessions[summer])[0][0] == "2026-07-13T13:30:00Z"
    load = rt.load_bars_dir(bars)
    assert load.skipped == {} and set(load.sessions) == {winter, summer}
    h = one(tmp_path)
    for d in (winter, summer):
        (w,) = rt.windows_for_session(h, load.sessions[d], cost_bp=0.0)
        assert w.gross_bp == pytest.approx(10.0)


def test_the_market_date_was_the_utc_date(tmp_path):
    """Friday 21:34 ET is Saturday 02:34Z. It belongs to Friday, not to a closed Saturday."""
    stamp = dt.datetime(2026, 1, 9, 21, 34, tzinfo=ET)
    assert stamp.astimezone(dt.UTC).date() == dt.date(2026, 1, 10)
    write_csv(tmp_path / "late.csv", [(stamp.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                       200.0, 200.1, 199.9, 200.0, 10.0)])
    load = rt.load_bars_dir(tmp_path)
    assert load.last_day == dt.date(2026, 1, 9)
    assert load.skipped == {rt.SKIP_NO_REGULAR_BARS: 1}
    assert load.bars_outside_regular == 1


def test_a_half_day_hold_ran_past_the_early_close(tmp_path):
    """27 Nov 2026 closes at 13:00. After-hours prints at another price are not the
    session, and a hold that would cross the bell is flattened at the 12:59 bar's close."""
    day = dt.date(2026, 11, 27)
    sess = session_for(day)
    assert sess is not None and sess.minutes == 210
    p = np.full(210 + 1, BASE * 1.004)
    p[0] = BASE
    regular = session_from_prices(day, p)
    after = [(dt.datetime.fromtimestamp(regular.open_epoch + 60 * (210 + k), tz=dt.UTC)
              .strftime("%Y-%m-%dT%H:%M:%SZ"), 230.0, 230.1, 229.9, 230.0, 10.0)
             for k in range(5)]
    bars = tmp_path / "bars"
    bars.mkdir()
    write_csv(bars / "half.csv", session_csv(regular) + after)
    load = rt.load_bars_dir(bars)
    assert load.bars_outside_regular == 5
    s = load.sessions[day]
    assert s.minutes == 210
    h = one(tmp_path, at="12:30", exit_rule={"rule": "fixed_minutes", "n": 60})
    (w,) = rt.windows_for_session(h, s, cost_bp=0.0)
    assert w.exit_kind == "session_end" and w.exit_k == 210
    assert w.exit_price == pytest.approx(BASE * 1.004), "after-hours prints leaked in"
    assert rt.windows_for_session(one(tmp_path, at="13:05"), s, cost_bp=0.0) == []


def test_a_session_with_no_opening_print_used_the_first_bar_it_had_as_the_open(tmp_path):
    day = trading_days(1)[0]
    write_csv(tmp_path / "late_open.csv", session_csv(follow_session(day, 5.0), skip={0}))
    load = rt.load_bars_dir(tmp_path)
    assert day not in load.sessions
    assert load.skipped == {rt.SKIP_NO_OPEN_PRINT: 1}


def test_a_minute_with_no_print_was_filled_with_a_move(tmp_path):
    """A few missing minutes repeat the last print and are counted; too many skip."""
    day, day2 = trading_days(2)
    write_csv(tmp_path / "a.csv", session_csv(follow_session(day, 5.0),
                                              skip={10, 11, 100, 200, 201}))
    write_csv(tmp_path / "b.csv", session_csv(follow_session(day2, 5.0),
                                              skip=set(range(100, 160))))
    load = rt.load_bars_dir(tmp_path)
    assert set(load.sessions) == {day}
    s = load.sessions[day]
    assert s.carried == 5
    assert s.open[10] == s.close[10] == s.close[9]
    assert load.skipped == {rt.SKIP_TOO_MANY_MISSING: 1}


def test_two_providers_disagreeing_on_one_minute_were_mixed_in_one_session(tmp_path):
    day = trading_days(1)[0]
    rows = session_csv(follow_session(day, 5.0))
    write_csv(tmp_path / "a.csv", rows)
    write_csv(tmp_path / "same.csv", rows[50:60])     # an identical overlap is harmless
    load = rt.load_bars_dir(tmp_path)
    assert day in load.sessions and load.skipped == {}
    bad = list(rows[60])
    bad[4] = bad[4] * 1.01
    bad[2] = max(bad[2], bad[4])
    write_csv(tmp_path / "other_provider.csv", [tuple(bad)])
    load = rt.load_bars_dir(tmp_path)
    assert day not in load.sessions
    assert load.skipped == {rt.SKIP_CONFLICTING: 1}


def test_a_window_filled_on_a_carried_minute_looked_like_a_real_fill(tmp_path):
    """Three sessions, one minute missing in each: the fill bar, the exit bar, and one in
    the middle of the hold that nothing depends on. The first two are flagged."""
    d0, d1, d2 = trading_days(3)
    bars = tmp_path / "bars"
    bars.mkdir()
    for day, gone in ((d0, {1}), (d1, {31}), (d2, {100})):
        write_csv(bars / f"{day}.csv", session_csv(follow_session(day, 10.0), skip=gone))
    load = rt.load_bars_dir(bars)
    assert load.skipped == {} and sum(s.carried for s in load.sessions.values()) == 3
    h = one(tmp_path)
    flags = {d: rt.windows_for_session(h, load.sessions[d], cost_bp=0.0)[0].on_carried_minute
             for d in (d0, d1, d2)}
    assert flags == {d0: True, d1: True, d2: False}
    reg = rt.load_registry(write_registry(tmp_path, [FOLLOW], cutoff=d2))
    rt.register(reg, tmp_path / "log.jsonl", now=REGISTERED_AT)
    result = rt.grade(reg, rt.read_registry_log(tmp_path / "log.jsonl"), lambda: load,
                      clock=lambda: NOW, bar_source="b")
    assert row(result)["windows_on_carried_minutes"] == 2
    assert "2 on a carried minute" in rt.render_table(result)


def test_a_bar_stamped_off_the_minute_was_filed_under_the_minute_below(tmp_path):
    day = trading_days(1)[0]
    rows = session_csv(follow_session(day, 5.0))
    rows[20] = (rows[20][0].replace(":00Z", ":30Z"), *rows[20][1:])
    write_csv(tmp_path / "bars.csv", rows)
    load = rt.load_bars_dir(tmp_path)
    assert load.bars_rejected == {"not_on_a_minute": 1}
    assert load.sessions[day].carried == 1


def test_the_operator_script_did_not_reach_the_module():
    """``scripts/replay_tier.py`` is the dead-symbol guard's caller for this module; it
    must actually run the module's ``main`` (``--help`` is its argparse, not the script's)."""
    script = HERE.parents[2] / "scripts" / "replay_tier.py"
    done = subprocess.run([sys.executable, str(script), "--help"], capture_output=True,
                          text=True, env=dict(os.environ), timeout=180, check=False)
    assert done.returncode == 0, done.stderr
    assert "--register" in done.stdout and "MODELLED-fill replay" in done.stdout


def test_a_bar_with_an_impossible_price_was_kept(tmp_path):
    day = trading_days(1)[0]
    rows = session_csv(follow_session(day, 5.0))
    rows[5] = (rows[5][0], 0.0, 0.0, 0.0, 0.0, 1.0)          # a zero price
    rows[6] = (rows[6][0], 200.0, 190.0, 195.0, 200.0, 1.0)  # a high below the open
    write_csv(tmp_path / "bars.csv", rows)
    load = rt.load_bars_dir(tmp_path)
    assert load.bars_rejected == {"bad_price": 1, "inconsistent_ohlc": 1}
    assert load.sessions[day].carried == 2


@pytest.mark.parametrize("mutate, message", [
    (lambda h: h["entry"].update(rule="buy_the_dip"), "closed set"),
    (lambda h: h["entry"].update(rule=["follow_move"]), "closed set"),
    (lambda h: h["entry"].update(treshold=0.3), "unknown entry key"),
    (lambda h: h["entry"].update(threshold=0.003), "PERCENT"),
    (lambda h: h["entry"].update(at_minute="09:30"), "09:31"),
    (lambda h: h["entry"].update(at_minute="9:31"), "HH:MM"),
    (lambda h: h["entry"].update(until_minute="09:00"), "09:31"),
    (lambda h: h["exit"].update(rule="trailing_stop"), "closed set"),
    (lambda h: h["exit"].update(n=0), "exit.n"),
    (lambda h: h["exit"].update(n=2.5), "whole number"),
    (lambda h: h["exit"].update(bonus=1), "unknown exit key"),
    (lambda h: h.pop("direction"), "direction"),
    (lambda h: h.update(direction="up"), "direction"),
    (lambda h: h.update(price=100.0), "unknown key"),
])
def test_a_misspelt_registry_key_was_ignored_silently(tmp_path, mutate, message):
    h = json.loads(json.dumps(FOLLOW))
    mutate(h)
    with pytest.raises(rt.RegistryError, match=message):
        rt.load_registry(write_registry(tmp_path, [h]))


def test_a_key_written_twice_in_the_registry_kept_the_last(tmp_path):
    path = write_registry(tmp_path, [FOLLOW])
    text = path.read_text()
    assert '"threshold": 0.3' in text
    path.write_text(text.replace('"threshold": 0.3', '"threshold": 0.9, "threshold": 0.3'))
    with pytest.raises(rt.RegistryError, match="written twice"):
        rt.load_registry(path)


def test_a_registry_without_a_stated_cost_or_cutoff_was_given_defaults(tmp_path):
    for drop in ("holdout_cutoff", "round_trip_cost_bp"):
        body = {"schema": 1, "holdout_cutoff": "2026-06-01", "round_trip_cost_bp": 1.0,
                "hypotheses": [FOLLOW]}
        del body[drop]
        path = tmp_path / f"no_{drop}.json"
        path.write_text(json.dumps(body))
        with pytest.raises(rt.RegistryError, match=drop):
            rt.load_registry(path)
    twice = write_registry(tmp_path, [FOLLOW, FOLLOW], name="d.json")
    with pytest.raises(rt.RegistryError, match="appears twice"):
        rt.load_registry(twice)


def test_the_example_registry_says_it_is_an_example_and_parses():
    reg = rt.load_registry(EXAMPLE)
    assert reg.example is True
    assert "EXAMPLE ONLY" in reg.note and "not a finding" in reg.note
    assert [h.entry["rule"] for h in reg.hypotheses] == [
        "follow_move", "fade_move", "follow_after_quiet"]
    assert [h.exit["n"] for h in reg.hypotheses] == [30, 30, 60]
    assert [h.entry["at_minute"] for h in reg.hypotheses] == ["09:31", "09:31", "10:01"]
    assert reg.hypotheses[0].entry["threshold"] == 0.3
    assert reg.hypotheses[2].entry["threshold"] == 1.5


# ============================================================ 9. the rules themselves
def test_a_morning_that_spiked_and_came_back_was_called_quiet():
    open0 = 200.0
    spiked = np.array([200.10, 203.50, 200.20])       # +1.75 percent, then back inside 1.5
    assert rt.follow_move(open0, spiked, 1.5) == 0     # the last close alone is under 1.5
    assert rt.follow_after_quiet(open0, spiked, 1.5) == 0
    assert rt.follow_after_quiet(open0, np.array([200.10, 200.40, 200.20]), 1.5) == 1
    assert rt.follow_after_quiet(open0, np.array([199.80]), 1.5) == -1
    assert rt.follow_after_quiet(open0, np.array([200.00]), 1.5) == 0, "a zero move has no side"


def test_the_threshold_sat_on_the_wrong_side_of_its_own_boundary():
    open0 = 200.0
    assert rt.follow_move(open0, np.array([200.60]), 0.30) == 1     # exactly 0.30 percent
    assert rt.follow_move(open0, np.array([200.59]), 0.30) == 0
    assert rt.follow_move(open0, np.array([199.40]), 0.30) == -1
    assert rt.fade_move(open0, np.array([200.60]), 0.30) == -1
    assert rt.fade_move(open0, np.array([199.40]), 0.30) == 1
    assert rt.fade_move(open0, np.array([200.59]), 0.30) == 0


@pytest.mark.parametrize("rule", sorted(rt.ENTRY_RULES))
def test_an_entry_rule_read_a_bar_after_the_one_that_closed(rule):
    """For every rule in the closed set: scramble every price after the signal bar's close
    and the first signal does not move. A rule added later is covered by this loop."""
    day = trading_days(1)[0]
    h = rt.Hypothesis("probe", {"rule": rule, "threshold": 0.2, "at_minute": "09:31",
                                "until_minute": "15:59"},
                      {"rule": "fixed_minutes", "n": 5}, "both", "0" * 64)
    rng = np.random.RandomState(11)
    m = minutes_of(day)
    checked = 0
    for _ in range(25):
        p = np.empty(m + 1)
        p[0] = BASE
        p[1:] = BASE * np.exp(np.cumsum(rng.normal(0.0, 6e-4, size=m)))
        first = next(rt._signals(h, session_from_prices(day, p)), None)
        if first is None:
            continue
        t, side = first
        p2 = p.copy()
        p2[t + 1:] = BASE * np.exp(rng.normal(0.0, 0.05, size=p2[t + 1:].shape[0]))
        got = next(rt._signals(h, session_from_prices(day, p2)), None)
        assert got == (t, side), f"{rule} read past the bar that closed at minute {t}"
        checked += 1
    assert checked >= 5, "the probe sessions produced too few signals to mean anything"


# ============================================================ 10. the command line
def _write_session_dir(directory: Path, sessions: dict[dt.date, rt.SessionBars]) -> None:
    directory.mkdir()
    for day, s in sessions.items():
        write_csv(directory / f"{day.isoformat()}.csv", session_csv(s))


def test_the_command_line_wrote_a_result_for_a_registry_it_refused(tmp_path, capsys):
    sessions, cutoff = scenario((40, 15.0, 30.0), (20, 15.0, 30.0))
    bars = tmp_path / "bars"
    _write_session_dir(bars, sessions)
    registry = write_registry(tmp_path, [FOLLOW], cutoff=cutoff, cost=1.0)
    out = tmp_path / "result.json"
    common = ["--registry", str(registry), "--registry-log", str(tmp_path / "log.jsonl")]

    def clock() -> dt.datetime:
        return NOW

    # 1. not registered: refused, exit 2, no output file
    code = rt.main([*common, "--bars-dir", str(bars), "--out", str(out)], clock=clock)
    assert code == 2 and not out.exists()
    assert "register first" in capsys.readouterr().err

    # 2. register an hour earlier, then grade
    assert rt.main([*common, "--register"], clock=lambda: NOW - dt.timedelta(hours=1)) == 0
    code = rt.main([*common, "--bars-dir", str(bars), "--out", str(out),
                    "--bar-source", "synthetic fixture"], clock=clock)
    assert code == 0
    result = json.loads(out.read_text())
    assert result["tier"] == "replay_underlying"
    assert result["family"]["k_registered"] == 1
    r = result["hypotheses"][0]
    assert r["train"]["n_windows"] == 40 and r["holdout"]["n_windows"] == 20
    assert r["bar_source"] == "synthetic fixture"
    assert r["train"]["mean_bp_net"] == pytest.approx(14.0, abs=1e-4)
    text = out.with_suffix(".table.txt").read_text()
    assert text.startswith("REPLAY TIER") and "no dollar figure" in text


def test_a_replay_ran_through_the_session_on_the_live_bots_cpu(tmp_path, capsys):
    sessions, cutoff = scenario((40, 15.0, 30.0), (20, 15.0, 30.0))
    bars = tmp_path / "bars"
    _write_session_dir(bars, sessions)
    registry = write_registry(tmp_path, [FOLLOW], cutoff=cutoff)
    log = tmp_path / "log.jsonl"
    rt.register(rt.load_registry(registry), log, now=REGISTERED_AT)
    tuesday_ten = dt.datetime(2026, 10, 13, 10, 0, tzinfo=ET)
    out = tmp_path / "r.json"
    code = rt.main(["--registry", str(registry), "--registry-log", str(log),
                    "--bars-dir", str(bars), "--out", str(out)], clock=lambda: tuesday_ten)
    assert code == 3 and not out.exists()
    assert "market is open" in capsys.readouterr().err
