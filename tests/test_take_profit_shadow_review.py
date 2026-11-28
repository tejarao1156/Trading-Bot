"""The take-profit shadow in the end-of-day review: one block in section 2 of the report and one side file per session (option A, 26 Nov 2026).

The command `scripts/eod_review.py` writes the report and, for a session from 19 Nov 2026 on, the shadow's side file
`<out-dir>/take-profit-shadow/<date>.json`. It never touches the data directory, the ledger, the settings or the what-if grade store.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import math
from pathlib import Path

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import take_profit_shadow as tps
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tests._take_profit_shadow_support import FULL, at, bars_with, finals_for
from tests.eod_review_fixture import AFTER_CLOSE, fixture_log, make_ledger
from tests.test_what_if_ladder import _write_book

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "eod_review.py"
OCC = "TSLA261218C00400000"


def _script():
    spec = importlib.util.spec_from_file_location("eod_review_script_under_test_tps", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and not p.name.endswith(("-shm", "-wal", "-journal"))}


def _setup(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    make_ledger(data / "tbot.sqlite3")
    return data, tmp_path / "out"


def _run(script, data, out, tmp_path, day, now):
    return script.main(["--date", day, "--data-dir", str(data), "--out-dir", str(out), "--log", str(fixture_log(tmp_path))], now=now)


NOV20 = dt.datetime(2026, 11, 20, 17, 0, tzinfo=ET)
NOV18 = AFTER_CLOSE


# ------------------------------------------------------------------------------------------------------ the script
def test_the_review_wrote_more_than_the_report_and_the_side_file(tmp_path, capsys):
    script = _script()
    data, out = _setup(tmp_path)
    before = _tree(data)
    assert _run(script, data, out, tmp_path, "2026-11-20", NOV20) == script.EXIT_OK
    assert sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()) == ["2026-11-20.md", "take-profit-shadow/2026-11-20.json"]
    assert _tree(data) == before, "the data directory changed"
    side = json.loads((out / "take-profit-shadow" / "2026-11-20.json").read_text(encoding="utf-8"))
    assert side["family"] == tps.FAMILY and side["day"] == "2026-11-20" and side["counted"] is False
    text = (out / "2026-11-20.md").read_text(encoding="utf-8")
    assert "Take-profit shadow" in text
    assert capsys.readouterr().out.strip().splitlines()[-1] == str(out / "2026-11-20.md"), "the path of the report is still the LAST line"
    # a session before the same-day regime: the report only (the older tests pin one file for 18 Nov)
    out2 = tmp_path / "out2"
    assert _run(script, data, out2, tmp_path, "2026-11-18", NOV18) == script.EXIT_OK
    assert sorted(p.name for p in out2.iterdir()) == ["2026-11-18.md"]
    assert "before the same-day regime" in (out2 / "2026-11-18.md").read_text(encoding="utf-8")


def test_a_fault_in_the_shadow_took_the_report_down(tmp_path, monkeypatch, capsys):
    script = _script()
    data, out = _setup(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("planted")

    monkeypatch.setattr(tps, "day_section", boom)
    assert _run(script, data, out, tmp_path, "2026-11-20", NOV20) == script.EXIT_OK
    text = (out / "2026-11-20.md").read_text(encoding="utf-8")
    assert "the take-profit shadow could not be built (RuntimeError)" in text
    assert not (out / "take-profit-shadow").exists(), "a fault writes no side file"
    assert capsys.readouterr().out.strip().splitlines()[-1] == str(out / "2026-11-20.md")


def test_a_failed_side_file_write_changed_the_exit_code(tmp_path, monkeypatch):
    script = _script()
    data, out = _setup(tmp_path)
    real = script._write_atomic

    def selective(path, text):
        if "take-profit-shadow" in str(path):
            raise OSError("disk full")
        return real(path, text)

    monkeypatch.setattr(script, "_write_atomic", selective)
    assert _run(script, data, out, tmp_path, "2026-11-20", NOV20) == script.EXIT_OK, "a side file that fails is one line, not an exit code"
    assert "side file could not be written" in (out / "2026-11-20.md").read_text(encoding="utf-8")


def test_the_second_run_of_a_session_was_two_files_or_a_stale_one(tmp_path):
    script = _script()
    data, out = _setup(tmp_path)
    assert _run(script, data, out, tmp_path, "2026-11-20", NOV20) == script.EXIT_OK
    first = (out / "take-profit-shadow" / "2026-11-20.json").read_bytes()
    assert _run(script, data, out, tmp_path, "2026-11-20", NOV20) == script.EXIT_OK
    assert (out / "take-profit-shadow" / "2026-11-20.json").read_bytes() == first, "deterministic: the same files give the same record"
    assert sorted(p.name for p in (out / "take-profit-shadow").iterdir()) == ["2026-11-20.json"]


def test_the_shadow_wrote_into_the_what_if_grade_store(tmp_path):
    """A rule's grade is not a `wl2` grade and must never sit under that label: no store file appears, and the module does not import the store."""
    script = _script()
    data, out = _setup(tmp_path)
    assert _run(script, data, out, tmp_path, "2026-11-20", NOV20) == script.EXIT_OK
    assert not list(tmp_path.rglob("what_if_grades.sqlite3"))
    assert "what_if_grade_store" not in Path(tps.__file__).read_text(encoding="utf-8")


def test_the_shadow_wrote_to_the_ledger(tmp_path):
    script = _script()
    data, out = _setup(tmp_path)
    ledger = data / "tbot.sqlite3"
    before = hashlib.sha256(ledger.read_bytes()).hexdigest()
    assert _run(script, data, out, tmp_path, "2026-11-20", NOV20) == script.EXIT_OK
    assert hashlib.sha256(ledger.read_bytes()).hexdigest() == before
    for word in ("INSERT", "UPDATE", "DELETE", "DROP", ".commit(", "executescript", "executemany", "sqlite3.connect"):
        assert word not in Path(tps.__file__).read_text(encoding="utf-8"), word


def test_the_review_script_wrote_the_side_file_after_the_report(tmp_path):
    """Everything the shadow does in the script is ONE block: the side file is written before the report (said plainly in the entry), and the
    script holds exactly one reference to the module's day_section."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.count("take_profit_shadow.day_section(") == 1
    assert text.count("take_profit_shadow") >= 2 and text.index("take_profit_shadow.day_section(") < text.index("target = out_dir")


# ----------------------------------------------------------------------------------------------------- the side files
def _write_side(out: Path, day: str, obj) -> None:
    folder = out / "take-profit-shadow"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day}.json").write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")


def test_a_side_file_of_another_family_was_pooled(tmp_path):
    good = {"family": tps.FAMILY, "schema": tps.SCHEMA, "day": "2026-11-27", "counted": True}
    _write_side(tmp_path, "2026-11-27", good)
    _write_side(tmp_path, "2026-11-30", {**good, "day": "2026-11-30", "family": "tp-shadow-A0"})
    _write_side(tmp_path, "2026-12-01", {**good, "day": "2026-12-01", "schema": tps.SCHEMA + 1})
    _write_side(tmp_path, "2026-12-02", "{not json")
    _write_side(tmp_path, "2026-12-03", "[1, 2]")
    _write_side(tmp_path, "2026-12-04", {**good, "day": "2026-12-03"})                         # a file that names another day
    got = tps.load_records(tmp_path, dt.date(2026, 12, 7))
    assert got[dt.date(2026, 11, 27)] == good
    for foreign in ("2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
        assert got[dt.date.fromisoformat(foreign)] is None, foreign


def test_a_missing_side_file_was_read_as_a_zero_session(tmp_path):
    got = tps.load_records(tmp_path, dt.date(2026, 12, 2))
    assert set(got) == {dt.date(2026, 11, d) for d in (19, 20, 23, 24, 25, 27, 30)} | {dt.date(2026, 12, 1)}, "every trading day before the day"
    assert all(v is None for v in got.values())
    d = tps.decision(got, tps.RULES[1])
    assert d.counted == 0 and d.status == "not_yet"


def test_the_records_were_read_for_a_later_day_than_the_one_reported(tmp_path):
    _write_side(tmp_path, "2026-12-04", {"family": tps.FAMILY, "schema": tps.SCHEMA, "day": "2026-12-04", "counted": True})
    assert dt.date(2026, 12, 4) not in tps.load_records(tmp_path, dt.date(2026, 12, 2)), "a report of 2 Dec never reads 4 Dec"


# ---------------------------------------------------------------------------------------------------- an end to end day
def _prediction(conn, *, at_, occ=OCC, entry=10.0) -> None:
    assert shadow_db.record_resolved_shadow_prediction(
        conn, cycle_at=at_, market_date=at_.astimezone(ET).date(), rank=1, occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 12, 18), dte=18, entry_price=entry, bid=entry - 0.3, ask=entry, mid=entry - 0.15, delta=0.4, gamma=0.01,
        theta=-0.3, vega=0.3, iv=0.5, spot=400.0, spot_source="test", signal="long_term", confidence=0.5, hold_hours=1.0, risk_allowed=True,
        refusing_rule=None, quantity=1, resolve_after=at_ + dt.timedelta(hours=1), exit_at=at_ + dt.timedelta(hours=1), exit_price=entry,
        exit_source="book", pnl_dollars=0.0, pnl_pct=None, resolution="LOSS")


def _bar_file(path: Path, bars, finals) -> None:
    lines = [json.dumps({"kind": "final", "symbol": "TSLA", "interval": "1m", "bar_ts": b.ts.isoformat(), "final_at": finals[b.ts].isoformat()})
             for b in bars]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class _Quality:
    degraded = False


def _end_to_end(tmp_path, day: dt.date, *, settings: dict, bell_minutes: int = 352):
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    conn = connect(data / "tbot.sqlite3")
    migrate(conn)
    start = at(day, 10, 0)
    _prediction(conn, at_=start)
    conn.close()
    t = start.astimezone(dt.UTC)
    book = [(t + dt.timedelta(minutes=k), OCC, bid, bid + 0.3, 3.0)
            for k, bid in enumerate([10.1, 10.4, 11.0, 11.6, 11.8, 12.2, 12.4] + [12.4] * (bell_minutes - 7), start=1)]
    _write_book(data / "parquet", book)
    from tbot.market_calendar import session_for

    minutes = int((session_for(day).close - session_for(day).open).total_seconds() / 60)
    bars = bars_with(day, o=400.0, c=380.0, hi=401.0, lo=378.0, n=minutes)
    finals = finals_for(bars)
    bars_path = data / "bars" / f"webull-{day.isoformat()}.jsonl"
    _bar_file(bars_path, bars, finals)
    ro = er.open_readonly(data / "tbot.sqlite3")
    try:
        return tps.day_section(ro, day, round_trips=[], bar_set=er.BarSet(bars, "webull", 0, str(bars_path)), bars_path=bars_path,
                               quality=_Quality(), settings=settings, book_root=data / "parquet", out_dir=tmp_path / "out",
                               now=dt.datetime(day.year, day.month, day.day, 17, 0, tzinfo=ET))
    finally:
        ro.close()


def test_a_day_with_rows_and_a_book_gave_a_record_and_lines(tmp_path):
    lines, side = _end_to_end(tmp_path, dt.date(2026, 11, 20), settings={})
    assert side is not None and side["family"] == tps.FAMILY and side["day"] == "2026-11-20"
    assert side["counted"] is False and any("in sample" in why for why in side["not_counted"])
    assert side["day_type"]["label"] == "trend"
    rules = side["candidates"]["rules"]
    assert set(rules) == {r.id for r in tps.RULES}, "the control is recorded too (its graded count)"
    assert rules["fixed_20"]["paired"] == 1 and rules["fixed_20"]["g"] is not None
    json.dumps(side, allow_nan=False)                                   # strict: no NaN, no infinity
    text = "\n".join(lines)
    assert "in sample" in text and "trend" in text


def test_a_counted_session_through_the_review_was_not_counted_or_was_counted_stale(tmp_path):
    """Fri 27 Nov (a 13:00 close, the first session that counts): rows, a book and bars give a counted session; the same session with a live
    setting that differs from the grader's dials table is STALE and is not counted."""
    day = dt.date(2026, 11, 27)
    lines, side = _end_to_end(tmp_path / "a", day, settings={}, bell_minutes=170)
    assert side["counted"] is True and side["not_counted"] == [] and side["close"] == "13:00 close", side["not_counted"]
    assert side["control_hash"] is not None
    assert "not yet: 1 of 15 counted sessions" in "\n".join(lines)
    lines2, side2 = _end_to_end(tmp_path / "b", day, settings={"long_term_stop_fraction": 0.12}, bell_minutes=170)   # 27 Nov 2026: 0.10 is the grader table's own stop now, so a setting that differs is 0.12
    assert side2["counted"] is False and any("STALE" in why and "long_term_stop_fraction" in why for why in side2["not_counted"])
    assert side2["stale"] and "STALE" in "\n".join(lines2)


def test_a_day_with_no_book_gave_a_number(tmp_path):
    """No `option_book` folder: the loader would hand back no quote and every grade would read 'no quote'. The shadow says so and counts nothing."""
    day = dt.date(2026, 11, 20)
    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data / "tbot.sqlite3")
    migrate(conn)
    _prediction(conn, at_=at(day, 10, 0))
    conn.close()
    ro = er.open_readonly(data / "tbot.sqlite3")
    try:
        lines, side = tps.day_section(ro, day, round_trips=[], bar_set=None, bars_path=data / "nope.jsonl", quality=_Quality(), settings={},
                                      book_root=data / "parquet", out_dir=tmp_path / "out", now=dt.datetime(2026, 11, 20, 17, 0, tzinfo=ET))
    finally:
        ro.close()
    assert side is not None and side["counted"] is False
    assert all(r["g"] is None for r in side["candidates"]["rules"].values())
    assert any("option book" in line for line in lines)


def test_a_session_before_the_regime_got_a_side_file(tmp_path):
    ro_path = make_ledger(tmp_path / "tbot.sqlite3")
    ro = er.open_readonly(ro_path)
    try:
        lines, side = tps.day_section(ro, dt.date(2026, 11, 18), round_trips=[], bar_set=None, bars_path=tmp_path / "x.jsonl", quality=_Quality(),
                                      settings={}, book_root=tmp_path / "parquet", out_dir=tmp_path / "out", now=AFTER_CLOSE)
    finally:
        ro.close()
    assert side is None and len(lines) == 1 and "before the same-day regime" in lines[0]


# ------------------------------------------------------------------------------------------------------- the labels
def test_a_shadow_figure_was_printed_without_its_label(tmp_path):
    day = tps.build_day(dt.date(2026, 11, 20), rows=[], observations={}, bars=None, finals=None, lots=[], degraded=False, drift=[], schedule=[])
    decisions = {r.id: tps.decision({}, r) for r in tps.RULES[1:]}
    text = "\n".join(tps.render_lines(day, decisions, {})).lower()
    for label in ("hindsight", "modelled fees", "a replay is not a fill model", "what-if", "in sample", "overlapping", "candidates favour winners"):
        assert label in text, label
    for banned in ("edge", "significant", "finding:"):
        assert banned not in text.replace("not a finding", "").replace("never a finding", ""), banned
    for line in tps.render_lines(day, decisions, {}):
        assert (line and not line.startswith(" ")) or line.startswith("  "), "every line is a full line or an indented one"


def test_every_line_of_the_block_was_empty_or_unprefixed():
    day = tps.build_day(dt.date(2026, 11, 20), rows=[], observations={}, bars=None, finals=None, lots=[], degraded=False, drift=[], schedule=[])
    for line in tps.render_lines(day, {r.id: tps.decision({}, r) for r in tps.RULES[1:]}, {}):
        assert line.strip() != "", "the renderer prefixes each line with '- ' and an empty one would draw a bare dash"


def test_a_non_finite_number_reached_the_side_file():
    day = _nan_day()
    blob = json.dumps(tps.to_json(day), allow_nan=False)
    assert "NaN" not in blob and "Infinity" not in blob


def test_a_nan_g_reached_the_side_file():
    """The record is strict JSON: a NaN or an infinity anywhere in a figure is written as `null`, never as a number."""
    import dataclasses

    day = _nan_day()
    bad = dataclasses.replace(day.candidates["fixed_20"], g=math.nan, all_sum=math.inf, targets=(math.nan, math.inf))
    broken = dataclasses.replace(day, candidates={**day.candidates, "fixed_20": bad},
                                 real={**day.real, "fixed_20": tps.RealStats(1, math.inf, math.nan)})
    blob = tps.to_json(broken)
    assert blob["candidates"]["rules"]["fixed_20"]["g"] is None and blob["candidates"]["rules"]["fixed_20"]["all_sum"] is None
    assert blob["real"]["rules"]["fixed_20"]["sum"] is None and blob["real"]["rules"]["fixed_20"]["mean"] is None
    json.dumps(blob, allow_nan=False)


def _nan_day():
    bars = bars_with(FULL, o=400.0, c=380.0, hi=401.0, lo=378.0)
    from tests._take_profit_shadow_support import observations, row

    r = row(when=at(FULL, 10, 0), bid=math.nan, ask=math.inf, delta=math.nan, gamma=math.nan, spot=math.nan)
    obs = {(r.occ_symbol, FULL): tuple(observations(r.cycle_at, [10.4, 11.6, 11.8]))}
    return tps.build_day(FULL, rows=[r], observations=obs, bars=bars, finals=tps.FinalTimes(finals_for(bars), 0), lots=[], degraded=False,
                         drift=[], schedule=[])
