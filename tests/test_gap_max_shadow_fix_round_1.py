"""Fix round 1 of the gap-max practice copy (7 Dec 2026, after the adversarial review). Each test is named after the mistake it guards.

Tests first: the ones about a mistake that was in ``05289206`` fail there for the reason in their name; the ones that only close a gap in the tests (the review's surviving
mutants) pass there on purpose and fail with the mutant put back.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import importlib.util
import json
import types
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tests import _evening_arms_support as S
from tests import _multi_tf_support as H
from tests._evening_arms_support import lot as arm_lot
from tests._gap_max_support import D7, at, gm, lot, path_from
from tests.test_gap_max_shadow_rung import _good, _sbk

ROOT = Path(__file__).resolve().parents[1]


def _script():
    spec = importlib.util.spec_from_file_location("daily_rule_review_gm_fr1", ROOT / "scripts" / "daily_rule_review.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fixture_day():
    day = H.days()[30]
    o, c = H.fixture()[1][day]
    m = gm()
    finals = tuple(m.FinalBar(b, f) for b, f in H.fixture()[0][day])
    return day, o, c, finals, tuple(H.priors_at(day, o))


# ================================================================================================================ 2: a faulted evening is no information
def _write_day(path: Path, day: dt.date, payload: dict) -> None:
    (path / f"{day.isoformat()}.json").write_text(json.dumps(payload))


def test_one_faulted_evening_moved_the_start_of_the_count(tmp_path):
    """7-11 Dec: the 5e block faulted on 9 Dec (``"gap_max": null``). That evening says nothing about the version: the run that started on 7 Dec goes on."""
    s, cur = _script(), gm().gm_version()
    for d in (dt.date(2026, 12, 7), dt.date(2026, 12, 8), dt.date(2026, 12, 10)):
        _write_day(tmp_path, d, {"gap_max": {"version": cur}})
    _write_day(tmp_path, dt.date(2026, 12, 9), {"gap_max": None})
    gm_start, _tp_start = s._gap_max_starts(tmp_path, dt.date(2026, 12, 11))
    assert gm_start == dt.date(2026, 12, 7)


def test_a_day_file_with_no_gap_max_key_or_unreadable_is_no_information(tmp_path):
    s, cur = _script(), gm().gm_version()
    _write_day(tmp_path, dt.date(2026, 12, 7), {"gap_max": {"version": cur}})
    _write_day(tmp_path, dt.date(2026, 12, 8), {"arms": {}})                       # a day file from before this build
    (tmp_path / "2026-12-09.json").write_text("{not json")
    _write_day(tmp_path, dt.date(2026, 12, 10), {"gap_max": {"version": cur}})
    assert s._gap_max_starts(tmp_path, dt.date(2026, 12, 11))[0] == dt.date(2026, 12, 7)


def test_a_real_change_of_version_still_restarts_the_count(tmp_path):
    s, cur = _script(), gm().gm_version()
    _write_day(tmp_path, dt.date(2026, 12, 7), {"gap_max": {"version": "gmOLD"}})
    _write_day(tmp_path, dt.date(2026, 12, 8), {"gap_max": {"version": cur}})
    _write_day(tmp_path, dt.date(2026, 12, 9), {"gap_max": {"version": cur}})
    assert s._gap_max_starts(tmp_path, dt.date(2026, 12, 10))[0] == dt.date(2026, 12, 8)


def test_the_versions_written_on_a_faulted_evening_count_as_the_evenings_version(tmp_path):
    """The block faulted but the day file still names the versions it ran under (``gap_max_versions``): a changed version on that evening still ends the run."""
    s, m = _script(), gm()
    _write_day(tmp_path, dt.date(2026, 12, 7), {"gap_max": {"version": m.gm_version()}})
    _write_day(tmp_path, dt.date(2026, 12, 8), {"gap_max": None, "gap_max_versions": {"gm": "gmOLD", "tp": m.tp_version()}})
    _write_day(tmp_path, dt.date(2026, 12, 9), {"gap_max": {"version": m.gm_version()}})
    assert s._gap_max_starts(tmp_path, dt.date(2026, 12, 10))[0] == dt.date(2026, 12, 9)


def _base_record():
    from tbot.research import rule_review as rr
    from tbot.research import rule_review_record as rec
    from tests.test_daily_review_money_fix_round import DAY as RDAY
    from tests.test_daily_review_money_fix_round import WINDOW
    from tests.test_daily_review_money_fix_round import _row as drive_row

    practice = rr.window_practice([drive_row(RDAY, 10, 0, pnl=-20.0, rid=1)], WINDOW)
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    drive = rec.StrategyDay("opening_drive", practice[("opening_drive", RDAY)], (), rr.NoStep("opening_drive", "keep"), None,
                            rec.default_window(practice, "opening_drive", WINDOW), lock, lock.sample)
    return rec, rec.DayRecord(day=RDAY, generated_at=dt.datetime(2026, 11, 23, 17, 20, tzinfo=ET), finality=rr.Finality(True, ()),
                              quality_text="q", sessions=tuple(WINDOW), strategies=(drive,), ledger=(), verdicts={})


def test_a_faulted_block_left_no_versions_in_the_day_json():
    rec, base = _base_record()
    assert "gap_max_versions" in rec.DayRecord.__dataclass_fields__
    versions = {"gm": gm().gm_version(), "tp": gm().tp_version()}
    out = rec.record_json(dataclasses.replace(base, gap_max=None, gap_max_versions=versions))
    assert out["gap_max"] is None and out["gap_max_versions"] == versions
    assert rec.record_json(base)["gap_max_versions"] is None


def test_the_script_writes_the_versions_even_when_the_block_faults():
    src = (ROOT / "scripts" / "daily_rule_review.py").read_text(encoding="utf-8")
    assert "gap_max_versions=" in src


# ================================================================================================================ 4: Part E's count has its own start
def test_a_changed_target_constant_restarted_the_practice_count_or_none(tmp_path):
    """A changed TG constant (``tp_version``) restarts the TG count only; a changed GM constant restarts the GM count only."""
    s, m = _script(), gm()
    _write_day(tmp_path, dt.date(2026, 12, 7), {"gap_max": {"version": m.gm_version(), "tp_version": "tpOLD"}})
    _write_day(tmp_path, dt.date(2026, 12, 8), {"gap_max": {"version": m.gm_version(), "tp_version": "tpOLD"}})
    _write_day(tmp_path, dt.date(2026, 12, 9), {"gap_max": {"version": m.gm_version(), "tp_version": m.tp_version()}})
    gm_start, tp_start = s._gap_max_starts(tmp_path, dt.date(2026, 12, 10))
    assert gm_start == dt.date(2026, 12, 7) and tp_start == dt.date(2026, 12, 9)


def _target_lot(day: dt.date):
    m = gm()
    x = lot(day=day, held=S.minutes("10:21", "15:45", lambda i: 8.0, day=day))
    return m.TargetLot(x, {n: m.evaluate_target(x, m.target_spec(n), {"HG5": 0.9, "RG5": 0.9}) for n in m.TP_FAMILY}, True, None)


def test_the_target_count_never_used_its_own_start_day():
    m = gm()
    d8, d9 = dt.date(2026, 12, 8), dt.date(2026, 12, 9)
    rep = m.build_report({}, clean_days={d8, d9}, first_day=D7, version_start=D7, tp_version_start=d9, targets={d8: [_target_lot(d8)], d9: [_target_lot(d9)]})
    assert rep.json["tp_judging"]["TG_HG5"]["windows"] == 1
    again = m.build_report({}, clean_days={d8, d9}, first_day=D7, version_start=D7, tp_version_start=D7, targets={d8: [_target_lot(d8)], d9: [_target_lot(d9)]})
    assert again.json["tp_judging"]["TG_HG5"]["windows"] == 2
    assert rep.json["tp_version_start"] == "2026-12-09"


# ================================================================================================================ 5: the reviewer's surviving mutants
def test_a_lot_that_was_not_judged_entered_the_judging():
    """R08: ``paired_lots`` must leave out a lot with ``judged=False`` even when its rungs were computed."""
    m = gm()
    sbk = _sbk()
    x = lot(held=path_from(("10:21", "10:26", 8.0), ("10:27", "10:27", 8.4), ("10:28", "15:45", 8.2)))
    out = m.evaluate_lot(x, sbk, _good(sbk))
    assert out.judged is True and out.rungs["GM_5"].fired is True
    counted = m.build_report({D7: [out]}, clean_days={D7}, first_day=D7, version_start=D7).json["judging"]["GM_5"]["windows"]
    unjudged = dataclasses.replace(out, judged=False, left_out_why="made up for the test")
    rep = m.build_report({D7: [unjudged]}, clean_days={D7}, first_day=D7, version_start=D7)
    assert counted == 1 and rep.json["judging"]["GM_5"]["windows"] == 0


def test_an_unclean_day_entered_the_target_judging():
    """S15: the TG family drops an unclean day exactly as the GM family does, and says so."""
    m = gm()
    rep = m.build_report({}, clean_days=set(), first_day=D7, version_start=D7, targets={D7: [_target_lot(D7)]})
    j = rep.json["tp_judging"]["TG_HG5"]
    assert j["windows"] == 0 and j["excluded_sessions"] == 1


def test_a_puts_readings_kept_the_calls_sign():
    """S03: for a put the gap, the RSI and the gap over the price are side-signed; and TG_BOTH5 reads the put's own readings."""
    m = gm()
    _day, o, c, finals, prior = _fixture_day()
    fill = o + dt.timedelta(minutes=95)
    call, put = m.buy_readings(finals, prior, o, c, fill, 1), m.buy_readings(finals, prior, o, c, fill, -1)
    for name in ("HG5", "RG5", "HP5", "RG15", "HP15"):
        assert call[name] is not None and put[name] == pytest.approx(-call[name], rel=1e-12)
    spec = m.target_spec("TG_BOTH5")
    flipped = {k: (None if v is None else -v) for k, v in call.items()}
    assert m.target_for(spec, put) == m.target_for(spec, flipped)
    high = {"HG5": 5.0, "RG5": 50.0}
    low = {"HG5": -5.0, "RG5": -50.0}
    assert m.target_for(spec, high)[0] == 0.20 and m.target_for(spec, low)[0] == 0.10


def test_the_overnight_move_took_a_quote_after_the_open():
    """S01: only a quote at or before the open counts; one after it is not the overnight move."""
    m = gm()
    after = m.parse_spot_lines("2026-12-07 09:31:00 ET INFO    spot: stockanalysis $400.00 (uncorroborated, one source)")
    assert m.overnight_move(after, prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("09:30")).pct is None
    both = m.parse_spot_lines("2026-12-07 09:29:30 ET INFO    spot: stockanalysis $361.25 (uncorroborated, one source)\n"
                              "2026-12-07 09:31:00 ET INFO    spot: stockanalysis $400.00 (uncorroborated, one source)")
    move = m.overnight_move(both, prev_close_at=at("16:00", dt.date(2026, 12, 4)), prev_close=355.0, until=at("09:30"))
    assert move.pct == pytest.approx(100 * (361.25 / 355.0 - 1))


# ================================================================================================================ 3: bars that stop after the buy
def test_a_lot_whose_bars_stopped_after_the_buy_was_judged_as_no_change():
    """The bar record ends at 10:25 and the live exit is the same-day sale at 15:40: 'the rung did not fire' is not known, so the lot is NOT judged (d is never 0.00)."""
    m = gm()
    sbk = _sbk()
    x = lot(held=path_from(("10:21", "15:45", 8.0)))
    stopped = m.evaluate_lot(x, sbk, _good(sbk), coverage_end=at("10:25"), session_close=at("16:00"))
    assert stopped.judged is False and "bars" in stopped.left_out_why and "after the fill" in stopped.left_out_why
    assert m.paired_lots([stopped], "GM_5") == []
    covered = m.evaluate_lot(x, sbk, _good(sbk), coverage_end=at("15:59"), session_close=at("16:00"))
    assert covered.judged is True
    unchecked = m.evaluate_lot(x, sbk, _good(sbk))
    assert unchecked.judged is True


def test_a_session_end_before_the_exit_is_the_limit_of_the_bars_needed():
    """A lot held past the close needs bars to the end of its session only, never to a next day's exit instant. (Under the same-day sale a lot is sold on its opening day, so this
    only pins that a fully covered session is judged: the overnight branch of the cap cannot be reached with the shipped dials and is NOT tested; said in HANDOFF-GM.md.)"""
    m = gm()
    sbk = _sbk()
    x = lot(held=path_from(("10:21", "15:45", 8.0)))
    out = m.evaluate_lot(x, sbk, _good(sbk), coverage_end=at("15:59"), session_close=at("16:00"))
    assert out.judged is True


def test_a_recorded_session_with_bars_that_stopped_was_judged():
    day, o, c, finals, prior = _fixture_day()
    m = gm()
    x = arm_lot(day=day, opened="10:20", closed="15:41", held=S.minutes("10:21", "15:45", lambda i: 8.0, day=day), dials=arm_lot(day=D7).dials)
    cut = tuple(f for f in finals if f.bar.ts <= o + dt.timedelta(minutes=60))
    rec = {"readings": [{"k": 5, "bar_end": (o + dt.timedelta(minutes=45)).isoformat(), "macd_hist": None, "rsi": None}]}
    practice, _ = m.evaluate_day([(x, "order")], cut, prior, o, c, {"order": rec})
    assert practice[0].live.complete is True
    assert practice[0].judged is False and "bars missing after the fill" in practice[0].left_out_why


# ================================================================================================================ 8: parity with nothing to compare
def test_a_parity_with_nothing_compared_was_ok():
    m = gm()
    sbk = _sbk()
    only_rsi = {"readings": [{"k": 5, "bar_end": sbk[5].point(3).bar_end.isoformat(), "macd_hist": None, "rsi": None}]}
    out = m.check_parity(sbk, only_rsi)
    assert out.ok is None and out.checked == 0 and "no reading to compare" in out.why
    x = lot(held=path_from(("10:21", "10:26", 8.0), ("10:27", "10:27", 8.4), ("10:28", "15:45", 8.2)))
    judged = m.evaluate_lot(x, sbk, only_rsi)
    assert judged.judged is False and "no reading to compare" in judged.left_out_why


# ================================================================================================================ 9: the lot's own day
def _spy_env(monkeypatch, finals_by_day):
    m = gm()
    seen = []
    monkeypatch.setattr(m, "load_finals", lambda data_dir, last_day, **kw: finals_by_day)
    monkeypatch.setattr(m, "load_prior", lambda data_dir, d, open_: ("prior", d))

    def spy(lots, finals, prior, o, c, rules):
        seen.append({"open": o, "finals": finals, "prior": prior, "lots": [x.occ_symbol for x, _ in lots]})
        return [], []

    monkeypatch.setattr(m, "evaluate_day", spy)
    return seen


def test_a_lot_opened_on_friday_and_closed_on_monday_was_read_on_mondays_bars(monkeypatch, tmp_path):
    fri, mon = dt.date(2026, 12, 11), dt.date(2026, 12, 14)
    seen = _spy_env(monkeypatch, {fri: ("FRI",), mon: ("MON",)})
    x = dataclasses.replace(arm_lot(day=mon, opened="10:00", closed="10:30"), opened_at=at("15:30", fri))
    arms = types.SimpleNamespace(arm_lots={mon: ((x, "o1"),)}, clean_days=frozenset({mon}))
    _script()._gap_max_report(mon, arms, {"rules": {}, "fills": {}}, data_dir=tmp_path, out_dir=tmp_path)
    assert [(s["open"].astimezone(ET).date(), s["finals"], s["prior"]) for s in seen] == [(fri, ("FRI",), ("prior", fri))]


def test_the_lots_are_grouped_by_the_day_they_were_opened():
    m = gm()
    fri, mon = dt.date(2026, 12, 11), dt.date(2026, 12, 14)
    over = dataclasses.replace(arm_lot(day=mon, opened="10:00", closed="10:30"), opened_at=at("15:30", fri))
    same = arm_lot(day=mon, opened="10:00", closed="10:30")
    grouped = m.group_by_opening_day({mon: ((over, "a"), (same, "b"))})
    assert sorted(grouped) == [fri, mon]
    assert [o for _, o in grouped[fri]] == ["a"] and [o for _, o in grouped[mon]] == ["b"]


# ================================================================================================================ 10: only counted days are computed
def test_the_judged_families_were_computed_for_days_before_the_first_counted_day(monkeypatch, tmp_path):
    early, late = dt.date(2026, 11, 25), dt.date(2026, 12, 8)
    seen = _spy_env(monkeypatch, {early: ("E",), late: ("L",)})
    xe, xl = arm_lot(day=early, opened="10:00", closed="10:30"), arm_lot(day=late, opened="10:00", closed="10:30")
    arms = types.SimpleNamespace(arm_lots={early: ((xe, "e"),), late: ((xl, "l"),)}, clean_days=frozenset({early, late}))
    _script()._gap_max_report(late, arms, {"rules": {}, "fills": {}}, data_dir=tmp_path, out_dir=tmp_path)
    assert [s["open"].astimezone(ET).date() for s in seen] == [late]


def test_a_catch_up_run_before_the_first_counted_day_prints_that_nothing_counts_yet(monkeypatch, tmp_path):
    early = dt.date(2026, 12, 4)
    seen = _spy_env(monkeypatch, {early: ("E",)})
    arms = types.SimpleNamespace(arm_lots={early: ((arm_lot(day=early, opened="10:00", closed="10:30"), "e"),)}, clean_days=frozenset({early}))
    rep = _script()._gap_max_report(early, arms, {"rules": {}, "fills": {}}, data_dir=tmp_path, out_dir=tmp_path)
    assert seen == [] and rep.json["lots"] == []
    assert "counted from" in "\n".join(rep.lines)


def test_the_inputs_are_read_from_the_first_counted_day_only(tmp_path):
    from tests._gap_max_support import add_fill, add_order, ledger

    conn = ledger(tmp_path)
    try:
        add_order(conn, "old", {"strategy": "long_term", "long_term": {"rule": {"readings": []}}}, recorded_at="2026-11-25T15:20:00+00:00")
        add_fill(conn, "old", filled_at="2026-11-25T15:20:05+00:00")
        add_order(conn, "new", {"strategy": "long_term", "long_term": {"rule": {"readings": [1]}}})
        add_fill(conn, "new")
        got = _script()._gap_max_inputs(conn, dt.date(2026, 12, 8))
    finally:
        conn.close()
    assert set(got["rules"]) == {"new"}
    assert set(got["fills"]) == {D7, dt.date(2026, 12, 8)}
    assert [f["order_id"] for f in got["fills"][D7]] == ["new"]


def test_the_sums_over_unclean_days_stay_descriptive_and_labelled():
    """Left as it is (said in HANDOFF-GM.md): the descriptive table sums every judged lot, unclean days too, and says it is practice dollars apart from real dollars."""
    m = gm()
    text = "\n".join(m.build_report({}, clean_days=set(), first_day=D7, version_start=D7).lines)
    assert "practice dollars" in text.lower() and "apart from real" in text.lower()
