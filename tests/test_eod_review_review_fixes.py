"""The 18 Nov 2026 review of the end-of-day review: what the report said that its own rule did not allow.

Each test is named after the mistake. Blocking: B1 (degraded rows counted in the funnel and the risk-rule
counts), B2 (a same-day re-run dropped the recorded change). Then S1 (an open trade read as no trade), S2
(a failed read became zero data), S3 (a switched-off strategy and an act-mode strategy), S6 (the tuning key
did not follow what stopped or lost), S7 (a step was a leap), S8 (a value off its grid raised), S4/S5 (the
"left out" sentence), S9 (the off streak kept an earlier day's bad minutes) and the mutants that survived.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import os
import sqlite3
from pathlib import Path

import pytest

from tbot.config import DEFAULTS
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tests.eod_review_fixture import (
    AFTER_CLOSE,
    DAY,
    OPEN,
    add_capability,
    add_prediction,
    add_rejection,
    fixture_log,
    make_ledger,
    prediction,
    seed,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "eod_review.py"
PREV = dt.date(2026, 11, 17)
ALL_MINUTES = [OPEN + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
GOOD = er.DayQuality(False, (), 390, 0)
SETTINGS = dict(DEFAULTS)


def _at(minutes: float) -> dt.datetime:
    return OPEN + dt.timedelta(minutes=minutes)


def _review(db, *, snapshots=ALL_MINUTES, settings=None):
    ro = er.open_readonly(db)
    try:
        return er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=snapshots, bar_set=None,
                               settings=settings)
    finally:
        ro.close()


def _script():
    spec = importlib.util.spec_from_file_location("eod_review_script_reviewfix", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _funnels(**stages):
    funnels = {s: er.Funnel(s) for s in er.STRATEGIES}
    for name, counts in stages.items():
        funnels[name].stages.update(counts)
        funnels[name].cycles = sum(counts.values())
    return funnels


def _sample(strategy, *, n=0, wins=0, net=0.0, sessions=1, recent=(), pending=0, worst=None,
            what_if=(0, 0, 0.0)):
    return er.DaySample(strategy, n, wins, net, *what_if, sessions, tuple(recent), 0, pending, worst)


def _samples(**overrides):
    base = {s: _sample(s) for s in er.SHADOW_STRATEGIES}
    base.update(overrides)
    return base


def _lines(samples, funnels=None, streams=(), settings=None, quality=GOOD):
    out = er.hypothesis_lines(samples, funnels or _funnels(), list(streams), quality,
                              settings=SETTINGS if settings is None else settings)
    return {h.strategy: h for h in out}


# --------------------------------------------------------------------------------------- B1
def _b1_review(tmp_path):
    """L2 from 10:30 to 11:00. Two long_term proposals stopped by R7 alone, one decided and graded inside the
    window, and the same for the engine's own refusal rows."""
    def fill(conn):
        add_capability(conn, at=_at(-60), level="L3")
        add_capability(conn, at=_at(60), level="L2")
        add_capability(conn, at=_at(90), level="L3")
        add_prediction(conn, at=_at(70), signal="long_term", refusing_rule="R7", occ="TSLA261218P00350000",
                       hold_h=0.1)
        add_prediction(conn, at=_at(200), signal="long_term", refusing_rule="R7", occ="TSLA261218P00355000")
        for minute, contract in ((70, 1), (200, 2)):
            add_rejection(conn, at=_at(minute), code="R7", detail="friction", contract_id=contract)
        for minute in (75, 205):
            add_rejection(conn, at=_at(minute), code="R9", detail="chain old", contract_id=minute)
        for minute in (80, 210):
            add_rejection(conn, at=_at(minute), code="INGEST_SLOW", detail="over budget")

    return _review(seed(make_ledger(tmp_path / "t.sqlite3"), fill))


def test_a_degraded_window_row_was_counted_in_the_funnel(tmp_path):
    """The sentence "left out of every count" must be true of the funnel and the sole-blocker count: the
    proposal decided inside the window is not a blocker of the day."""
    long_term = _b1_review(tmp_path).funnels["long_term"]
    assert long_term.refusing == {"R7": 1} and long_term.sole == {"R7": 1}


def test_a_degraded_window_risk_row_was_counted_market_wide(tmp_path):
    any_rules, sole = _b1_review(tmp_path).market_wide
    assert dict(any_rules) == {"R7": 1, "R9": 1} and dict(sole) == {"R7": 1, "R9": 1}


def test_a_degraded_window_cycle_was_counted_as_an_r9_cycle(tmp_path):
    review = _b1_review(tmp_path)
    assert (review.cycles_with_r9, review.cycles_with_r9_all) == (1, 2)
    assert (review.cycles_ingest_slow, review.cycles_ingest_slow_all) == (1, 2)
    assert "1 in the usable part (2 in the whole session)" in er.render_markdown(review)


def test_a_row_decided_in_a_window_but_graded_after_it_was_counted():
    """A decision made while the system was degraded is as suspect as an outcome it could not grade: a row is
    left out when EITHER its decision time or its outcome time sits inside an excluded window."""
    window = er.UnusableWindow(_at(60), _at(90), "capability L2")
    decided_inside = prediction(at=_at(70), hold_h=2.0, rid=1)                      # outcome at 190: outside
    graded_inside = prediction(at=_at(30), hold_h=0.75, rid=2)                      # decided at 30, outcome at 75
    outside = prediction(at=_at(120), hold_h=1.0, rid=3)
    assert er.row_excluded(decided_inside, [window]) and er.row_excluded(graded_inside, [window])
    assert not er.row_excluded(outside, [window])
    assert [r.id for r in er.drop_degraded([decided_inside, graded_inside, outside], [window])] == [3]
    assert er.stream_stats("opening_drive", "shadow", "x", [decided_inside, outside], [window]).excluded_degraded == 1


# --------------------------------------------------------------------------------------- B2
def test_a_same_day_rerun_dropped_the_recorded_change(tmp_path):
    script = _script()
    data = tmp_path / "data"
    data.mkdir()
    make_ledger(data / "tbot.sqlite3")
    out = tmp_path / "out"
    base = ["--date", "2026-11-18", "--data-dir", str(data), "--out-dir", str(out),
            "--log", str(fixture_log(tmp_path))]
    when = dt.datetime(2026, 11, 18, 17, 30, tzinfo=ET)
    wanted = er.Change("macd_rsi", "macd_rsi_rsi_low", when, "revert if net is below zero")
    assert script.main([*base, "--record-change", "macd_rsi", "macd_rsi_rsi_low", when.isoformat(),
                        wanted.retire_rule], now=AFTER_CLOSE) == 0
    report = out / "2026-11-18.md"
    assert er.parse_changes(report.read_text(encoding="utf-8")) == [wanted]
    # the same evening again, with no flag: the change recorded an hour ago is still recorded
    assert script.main(base, now=AFTER_CLOSE + dt.timedelta(hours=1)) == 0
    assert er.parse_changes(report.read_text(encoding="utf-8")) == [wanted]


def test_a_previous_days_change_was_not_carried_and_retire_did_not_remove_it(tmp_path):
    script = _script()
    data = tmp_path / "data"
    data.mkdir()
    make_ledger(data / "tbot.sqlite3")
    out = tmp_path / "out"
    out.mkdir()
    earlier = er.Change("signal_desk", "signal_desk_macd_cross_floor", dt.datetime(2026, 11, 17, 17, 30, tzinfo=ET),
                        "revert if net is below zero")
    (out / "2026-11-17.md").write_text("# earlier\n\n" + er.render_changes([earlier]) + "\n", encoding="utf-8")
    base = ["--date", "2026-11-18", "--data-dir", str(data), "--out-dir", str(out),
            "--log", str(fixture_log(tmp_path))]
    assert script.main(base, now=AFTER_CLOSE) == 0
    assert er.parse_changes((out / "2026-11-18.md").read_text(encoding="utf-8")) == [earlier]
    assert "signal_desk_macd_cross_floor" in (out / "2026-11-18.md").read_text(encoding="utf-8")
    assert script.main([*base, "--retire", "signal_desk", "signal_desk_macd_cross_floor"], now=AFTER_CLOSE) == 0
    assert er.parse_changes((out / "2026-11-18.md").read_text(encoding="utf-8")) == []
    # a change the script refuses (a denied key) writes nothing
    before = (out / "2026-11-18.md").read_text(encoding="utf-8")
    assert script.main([*base, "--record-change", "long_term", "long_term_stop_fraction",
                        "2026-11-18T17:30:00-05:00", "x"], now=AFTER_CLOSE) == script.EXIT_ERROR
    assert (out / "2026-11-18.md").read_text(encoding="utf-8") == before


# --------------------------------------------------------------------------------------- S1
def test_a_strategy_whose_only_trades_were_open_was_loosened_on_n_zero():
    rows = [prediction(at=_at(60), signal="macd_rsi", resolved=False, rid=1),
            prediction(at=_at(120), signal="macd_rsi", resolution="UNKNOWN", pnl=None, rid=2)]
    sample = er.strategy_samples(rows, DAY)["macd_rsi"]
    assert (sample.n, sample.pending) == (0, 2)
    h = _lines(_samples(macd_rsi=sample), _funnels(macd_rsi={"no-signal": 77}))["macd_rsi"]
    assert h.action == "keep" and h.pending == 2
    text = er.Hypothesis.line(h)
    assert "2 trade(s) still open or not yet graded" in text and "LOOSEN" not in text


# --------------------------------------------------------------------------------------- S2
def _ledger_without(tmp_path, table):
    def fill(conn):
        add_capability(conn, at=_at(-60), level="L3")
        for minute in range(0, 120, 5):
            add_rejection(conn, at=_at(minute), code="NO_CANDIDATE",
                          detail="opening drive -0.00% from the open: -0.00% is inside the +/-0.15% threshold")
    db = seed(make_ledger(tmp_path / "t.sqlite3"), fill)
    plain = sqlite3.connect(db)
    plain.execute(f"DROP TABLE {table}")
    plain.commit()
    plain.close()
    return db


@pytest.mark.parametrize("table", ["rejection", "capability_event", "shadow_prediction",
                                   "long_term_prediction"])
def test_a_failed_ledger_read_became_zero_data(tmp_path, table):
    """A table that cannot be read is "could not be read" and no tuning line, never an empty table that reads
    as a quiet day (CLAUDE.md section 2: unknown is not zero)."""
    review = _review(_ledger_without(tmp_path, table))
    assert table in review.failed_reads
    assert review.hypotheses == [] and review.quality.degraded
    text = er.render_markdown(review)
    assert "could not be read" in text and table in text
    assert "FACTS ONLY" in text


def test_a_failed_bar_table_read_took_the_other_strategies_lines_with_it(tmp_path):
    review = _review(_ledger_without(tmp_path, "macd_rsi_bar"))
    assert "macd_rsi_bar" in review.failed_reads
    assert [h.strategy for h in review.hypotheses] == ["opening_drive", "signal_desk"]
    text = er.render_markdown(review)
    assert "[macd_rsi]: no tuning line" in text and "macd_rsi_bar could not be read" in text


def test_a_failed_postmortem_read_became_no_paper_trades(tmp_path):
    review = _review(_ledger_without(tmp_path, "trade_postmortem"))
    assert "trade_postmortem" in review.failed_reads
    assert len(review.hypotheses) == 3
    text = er.render_markdown(review)
    assert "Paper: the closed trades could not be read" in text
    assert "[long_term] paper: needs your word. Today: the closed trades could not be read" in text


# --------------------------------------------------------------------------------------- S3
def test_a_switched_off_strategy_was_switched_off_again():
    losing = _sample("macd_rsi", n=2, net=-9.0, sessions=3, recent=(-4.0, -5.0, -9.0))
    lines = _lines(_samples(macd_rsi=losing), settings={**SETTINGS, "macd_rsi_enabled": False})
    h = lines["macd_rsi"]
    assert h.action == "already_off" and h.key is None and h.value is None
    text = er.Hypothesis.line(h)
    assert "already OFF" in text and "SWITCH OFF" not in text and "set `" not in text
    assert lines["opening_drive"].action != "already_off"
    # still on: no off line is written any more (21 Nov 2026, 19:44:20 ET); three losing sessions give a step aimed at the
    # losses (or a keep that says why no side could be read: this sample has no `worst`), never an off line
    on = _lines(_samples(macd_rsi=losing))["macd_rsi"]
    assert on.action in ("tighten", "keep") and "last 3 traded sessions" in on.reason


def test_a_strategy_in_act_mode_was_tuned_as_shadow():
    lines = _lines(_samples(), settings={**SETTINGS, "opening_drive_mode": "act"})
    h = lines["opening_drive"]
    assert h.action == "paper" and h.key is None and h.value is None
    text = er.Hypothesis.line(h)
    assert "needs your word" in text and "act mode" in text and "`" not in text and "LOOSEN" not in text
    assert lines["macd_rsi"].action != "paper"


# --------------------------------------------------------------------------------------- S6
def _lost(strategy, worst):
    return _lines(_samples(**{strategy: _sample(strategy, n=2, net=-30.0, worst=worst)}))[strategy]


def test_the_tighten_key_ignored_the_losing_side():
    def desk(worst):
        return _lost("signal_desk", worst)

    def macd(worst):
        return _lost("macd_rsi", worst)

    put = desk(("mean_reversion", "P"))
    assert put.action == "tighten" and put.key == "signal_desk_mean_reversion_rsi_high" and put.value > 70.0
    call = desk(("mean_reversion", "C"))
    assert call.key == "signal_desk_mean_reversion_rsi_low" and call.value < 30.0
    cross = desk(("macd_cross", "C"))
    assert cross.key == "signal_desk_macd_cross_floor" and cross.value < 0.20
    none = desk(("momentum", "C"))
    assert none.action == "keep" and "no tunable key" in none.reason and "momentum" in none.reason
    assert macd(("macd_rsi", "P")).key == "macd_rsi_rsi_high" and macd(("macd_rsi", "P")).value > 70.0
    assert macd(("macd_rsi", "C")).key == "macd_rsi_rsi_low" and macd(("macd_rsi", "C")).value < 30.0
    assert macd(None).action == "keep"
    rows = [prediction(at=_at(60), signal="mean_reversion", right="P", resolution="LOSS", pnl=-20.0, rid=1),
            prediction(at=_at(180), signal="macd_cross", right="C", resolution="LOSS", pnl=-5.0, rid=2),
            prediction(at=_at(300), signal="macd_cross", right="C", resolution="WIN", pnl=3.0, rid=3)]
    sample = er.strategy_samples(rows, DAY)["signal_desk"]
    assert sample.worst == ("mean_reversion", "P") and sample.net == -22.0


def test_a_loosen_step_was_repeated_when_the_act_bar_held_every_view():
    held = _funnels(signal_desk={"below_bar": 82, "no_signal": 200})
    with_bar = {**SETTINGS, "learning_act_threshold": 0.33, "chart_cap": 0.35}
    h = _lines(_samples(), held, settings=with_bar)["signal_desk"]
    assert h.action == "keep" and h.key is None
    # S-C10 (20 Nov 2026): the shadow bar exists (DESK-SHADOW-BAR), so the line no longer says "code change"
    assert "act bar" in h.reason and "chart cap" in h.reason and "code change" not in h.reason
    assert "signal_desk_shadow_act_threshold" in h.reason and "what-if" in h.reason
    assert "0.264" in h.reason                                  # 0.8 x the 0.33 bar: the most a chart view can reach
    # the bar is unknown: nothing says the step cannot help, so the step is still named, with its caveat
    unknown_bar = {k: v for k, v in SETTINGS.items() if k not in ("learning_act_threshold", "chart_cap")}
    loose = _lines(_samples(), held, settings=unknown_bar)["signal_desk"]
    assert loose.action == "loosen" and loose.key == "signal_desk_macd_cross_floor"
    drive = _lines(_samples(), _funnels(opening_drive={"refused_confidence": 110, "no_signal": 31}))["opening_drive"]
    assert drive.action == "keep" and "confidence gate" in drive.reason
    quiet = _lines(_samples(), _funnels(opening_drive={"no_signal": 300, "refused_confidence": 10}))["opening_drive"]
    assert quiet.action == "loosen" and quiet.key == "opening_drive_move_threshold"


# --------------------------------------------------------------------------------------- S7
def test_a_step_was_a_leap():
    assert er.MAX_STEP_FRACTION == 0.10
    assert er.next_value("opening_drive_move_threshold", 0.0015, "looser") == pytest.approx(0.00135)
    assert er.next_value("opening_drive_move_threshold", 0.0015, "tighter") == pytest.approx(0.00165)
    assert er.next_value("signal_desk_macd_cross_floor", 0.0, "looser") == pytest.approx(0.0014)   # not stuck at 0
    assert er.next_value("macd_rsi_cooloff_min", 15.0, "looser") == pytest.approx(13.5)
    assert er.next_value("shadow_confidence_refusal_max_rows_per_day", 100, "looser") == 110
    for key in er.LOOSER_SIGN:
        lo, hi, step, _ = er.key_grid(key)
        for current in (DEFAULTS[key], lo + (hi - lo) / 7, hi - (hi - lo) / 9):
            for direction in ("looser", "tighter"):
                value = er.next_value(key, current, direction)
                if value is None:
                    continue
                bound = max(0.10 * abs(current), 0.1 * step)
                slack = 0.5 if isinstance(value, int) else 0.002 * bound     # a count is rounded to a whole row
                assert abs(value - current) <= bound + slack, (key, current, value)
                assert abs(value - current) <= step + slack


# --------------------------------------------------------------------------------------- S8
def test_a_value_off_its_grid_raised():
    cap = "shadow_confidence_refusal_max_rows_per_day"
    assert er.next_value(cap, 400, "looser") is None            # already past the end of its grid (390)
    assert er.next_value(cap, 400, "tighter") == 360            # a tenth of 400, back inside the grid
    assert er.next_value("macd_rsi_rsi_low", 50.0, "looser") is None
    assert er.next_value("macd_rsi_rsi_low", 5.0, "tighter") is None
    value = er.next_value(cap, 100.0, "looser")                 # an int key held as a float
    assert value == 110 and isinstance(value, int)
    assert er.grid_note("macd_rsi_rsi_low", 50.0) == "its value now (50) is outside the key's grid (10 to 45)"
    assert er.grid_note("macd_rsi_rsi_low", 30.0) is None
    lines = _lines(_samples(opening_drive=_sample("opening_drive", what_if=(5, 0, -112.0))),
                   streams=[_drive_stream(400)], settings={**SETTINGS, cap: 400})
    h = lines["opening_drive"]
    assert h.action == "keep" and "outside the key's grid" in h.reason


def _drive_stream(rows):
    return er.StreamStats(
        strategy="opening_drive", kind="what_if", label="opening_drive_confidence_refused", rows=rows,
        contracts=17, graded=83, unknown=0, open=17, independent_n=5, independent_wins=0, independent_net=-112.0,
        raw_net=-1696.0, raw_wins=8, raw_losses=75, excluded_degraded=0, first_at=OPEN,
        last_at=OPEN + dt.timedelta(hours=4), refusing={}, sole={})


def test_a_line_that_could_not_be_built_took_the_whole_review_down(monkeypatch):
    def boom(*_args, **_kwargs):
        raise ValueError("a step the grid cannot hold")

    monkeypatch.setattr(er, "next_value", boom)
    lines = _lines(_samples(), _funnels(opening_drive={"no_signal": 300}))
    assert [h.strategy for h in lines.values()] == list(er.SHADOW_STRATEGIES)
    assert lines["opening_drive"].action == "keep" and "could not be built" in lines["opening_drive"].reason


# --------------------------------------------------------------------------------------- S4 / S5
def test_left_out_of_every_count_was_not_true_for_a_minute_with_no_snapshot(tmp_path):
    """Minutes 95-104 have no book snapshot. The cycles and rows of those minutes are left out of the funnel
    and the streams, as the first section says."""
    def fill(conn):
        add_capability(conn, at=_at(-60), level="L3")
        for minute in (100, 200):
            add_rejection(conn, at=_at(minute), code="NO_CANDIDATE",
                          detail="no chain snapshot this cycle: nothing to open against")
        add_prediction(conn, at=_at(100), signal="long_term", refusing_rule="R7", occ="TSLA261218P00350000")
        add_prediction(conn, at=_at(200), signal="long_term", refusing_rule="R7", occ="TSLA261218P00355000")

    snapshots = [t for t in ALL_MINUTES if not _at(95) <= t < _at(105)]
    review = _review(seed(make_ledger(tmp_path / "t.sqlite3"), fill), snapshots=snapshots)
    assert review.quality.no_snapshot_minutes == 10
    assert review.funnels["opening_drive"].cycles == 1 and review.funnels["opening_drive"].stages == {"no_chain": 1}
    assert review.funnels["long_term"].refusing == {"R7": 1}
    assert sum(s.rows for s in review.streams if s.strategy == "long_term") == 1
    assert sum(s.excluded_degraded for s in review.streams if s.strategy == "long_term") == 1


def test_the_trades_section_did_not_say_why_its_counts_differed(tmp_path):
    """The Trades view leaves out only the degraded windows by outcome time; the stream table also leaves out
    minutes at L0-L2 and with no snapshot and rows decided inside a window, so its counts can be lower. The
    report says so beside the section."""
    ro = er.open_readonly(make_ledger(tmp_path / "t.sqlite3"))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=ALL_MINUTES, bar_set=None,
                                 trades_by_kind=("- opening_drive / what_if: 98 rows",))
    finally:
        ro.close()
    text = er.render_markdown(review)
    assert er.TRADES_VIEW_NOTE in text
    assert "leaves out only the degraded windows" in er.TRADES_VIEW_NOTE and "also leaves out" in er.TRADES_VIEW_NOTE
    assert text.index("opening_drive / what_if: 98 rows") < text.index(er.TRADES_VIEW_NOTE)


# --------------------------------------------------------------------------------------- S9
def test_the_off_streak_counted_an_earlier_days_bad_minutes(tmp_path):
    """macd_rsi lost on 14 Nov, on 17 Nov (but both rows sat inside an L2 window that day) and on 18 Nov. Two
    traded sessions are not three: the streak must not count the earlier day's bad minutes."""
    def at(day, hh, mm):
        return dt.datetime.combine(day, dt.time(hh, mm), tzinfo=ET)

    def fill(conn):
        add_capability(conn, at=at(dt.date(2026, 11, 12), 8, 0), level="L3")
        add_capability(conn, at=at(PREV, 10, 0), level="L2")
        add_capability(conn, at=at(PREV, 12, 0), level="L3")
        for day, hh, mm in ((dt.date(2026, 11, 14), 10, 30), (PREV, 10, 30), (PREV, 11, 0), (DAY, 10, 30)):
            add_prediction(conn, at=at(day, hh, mm), signal="macd_rsi", risk_allowed=True, right="C",
                           occ=f"TSLA2612{hh}C0{mm:02d}000", resolve=("LOSS", -10.0))

    review = _review(seed(make_ledger(tmp_path / "t.sqlite3"), fill))
    assert review.samples["macd_rsi"].recent == (-10.0, -10.0)
    assert not er.losing_sessions_in_a_row(review.samples["macd_rsi"].recent)


# --------------------------------------------------------------------------------------- survivors
def test_multi_day_samples_leaked_across_days():
    def row(day, pnl, rid):
        return prediction(at=dt.datetime.combine(day, dt.time(10, 0), tzinfo=ET), rid=rid,
                          resolution="WIN" if pnl > 0 else "LOSS", pnl=pnl)

    days = [dt.date(2026, 11, 12), dt.date(2026, 11, 13), dt.date(2026, 11, 16), PREV, DAY]
    rows = [row(d, p, i + 1) for i, (d, p) in enumerate(zip(days, (-5.0, -6.0, 7.0, -8.0, -9.0), strict=True))]
    rows.append(row(dt.date(2026, 11, 19), -50.0, 99))                      # tomorrow is not today's sample
    rows.append(prediction(at=dt.datetime.combine(DAY, dt.time(10, 20), tzinfo=ET), rid=98,   # overlaps today's row
                           resolution="LOSS", pnl=-4.0))
    sample = er.strategy_samples(rows, DAY)["opening_drive"]
    assert (sample.n, sample.wins, sample.net) == (1, 0, -9.0)             # two overlapping rows are one trade
    assert sample.sessions == 5 and sample.recent == (7.0, -8.0, -9.0)
    assert not er.losing_sessions_in_a_row(sample.recent)
    three = er.strategy_samples([row(d, -5.0 - i, i + 1) for i, d in enumerate((dt.date(2026, 11, 16), PREV, DAY))],
                                DAY)["opening_drive"]
    assert three.recent == (-5.0, -6.0, -7.0) and er.losing_sessions_in_a_row(three.recent)


def test_the_report_was_written_in_place(tmp_path, monkeypatch):
    """A crash between the write and the rename must leave the earlier report whole and no temp file behind."""
    script = _script()
    target = tmp_path / "2026-11-18.md"
    target.write_text("earlier report", encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise OSError("disk went away")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        script._write_atomic(target, "new report")
    assert target.read_text(encoding="utf-8") == "earlier report"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026-11-18.md"]


def test_the_default_day_was_not_the_last_closed_session(tmp_path):
    script = _script()
    data = tmp_path / "data"
    data.mkdir()
    make_ledger(data / "tbot.sqlite3")
    cases = [(dt.datetime(2026, 11, 18, 17, 0, tzinfo=ET), "2026-11-18.md"),
             (dt.datetime(2026, 11, 19, 8, 0, tzinfo=ET), "2026-11-18.md"),
             (dt.datetime(2026, 11, 21, 12, 0, tzinfo=ET), "2026-11-20.md")]
    for now, name in cases:
        out = tmp_path / f"out-{name}-{now.day}"
        assert script.main(["--data-dir", str(data), "--out-dir", str(out), "--log", str(fixture_log(tmp_path))],
                           now=now) == 0
        # The take-profit shadow (option A, 26 Nov 2026) may add its side folder `take-profit-shadow/`; the REPORT is still one file.
        assert [p.name for p in out.iterdir() if p.is_file()] == [name], (now, name)


def test_a_failing_trades_view_took_the_report_down(tmp_path, monkeypatch):
    script = _script()
    data = tmp_path / "data"
    data.mkdir()
    make_ledger(data / "tbot.sqlite3")

    def boom(*_args, **_kwargs):
        raise RuntimeError("the view broke")

    monkeypatch.setattr("tbot.web.trades_view.build_day", boom)
    out = tmp_path / "out"
    assert script.main(["--date", "2026-11-18", "--data-dir", str(data), "--out-dir", str(out),
                        "--log", str(fixture_log(tmp_path))], now=AFTER_CLOSE) == 0
    assert "trades by kind: the view failed (RuntimeError)" in (out / "2026-11-18.md").read_text(encoding="utf-8")


def test_a_book_snapshot_kept_the_oldest_copy_of_a_quote(tmp_path):
    """Two files hold the same `(snapshot_key, occ_symbol)`; the newest `recorded_at` wins whatever the file order
    (the way `option_book_replay` keeps it). Reading the files in name order and keeping the last kept the old one."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from tbot.research.option_book_replay import SCHEMA

    folder = tmp_path / "option_book" / f"date={DAY.isoformat()}"
    folder.mkdir(parents=True)
    taken = dt.datetime(2026, 11, 18, 15, 0, tzinfo=dt.UTC)

    def write(name: str, *, bid: float, recorded: dt.datetime) -> None:
        row = {n: None for n in SCHEMA.names}
        row.update(snapshot_key="k1", occ_symbol="TSLA261218P00350000", root="TSLA", right="P", strike=350.0,
                   expiry=dt.date(2026, 12, 18), bid=bid, ask=bid + 0.2, snapshot_ts=taken, source="webull_chain",
                   market_date=DAY, recorded_at=recorded)
        pq.write_table(pa.table({n: [row[n]] for n in SCHEMA.names}, schema=SCHEMA), folder / name)

    write("book-a-newer.parquet", bid=9.5, recorded=taken + dt.timedelta(minutes=2))   # sorts FIRST, is newest
    write("book-b-older.parquet", bid=9.0, recorded=taken + dt.timedelta(minutes=1))   # sorts LAST, is older
    snaps = er.load_snapshots(tmp_path, DAY, ["k1"])
    assert snaps["k1"].quotes["TSLA261218P00350000"].bid == 9.5
