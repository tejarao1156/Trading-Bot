"""The end-of-day review script and the read-only promise of the pure module.

The review reads; it writes exactly one report file, and only outside market hours.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import sqlite3
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tests.eod_review_fixture import (
    AFTER_CLOSE,
    DAY,
    OPEN,
    add_capability,
    add_rejection,
    fixture_log,
    make_ledger,
    random_walk,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "eod_review.py"


def _script():
    spec = importlib.util.spec_from_file_location("eod_review_script_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_the_review_ran_in_market_hours():
    wed = dt.date(2026, 11, 18)
    for hour, minute in ((9, 20), (10, 0), (12, 30), (15, 59), (16, 4)):
        assert er.refusal(dt.datetime.combine(wed, dt.time(hour, minute), tzinfo=ET)), (hour, minute)
    for hour, minute in ((9, 19), (16, 5), (16, 6), (17, 0), (23, 0), (6, 0)):
        assert er.refusal(dt.datetime.combine(wed, dt.time(hour, minute), tzinfo=ET)) is None, (hour, minute)
    # a weekend and a holiday are not trading days, so the review may run at any hour
    assert er.refusal(dt.datetime(2026, 11, 21, 11, 0, tzinfo=ET)) is None
    assert er.refusal(dt.datetime(2026, 11, 26, 10, 0, tzinfo=ET)) is None
    # the market's clock is Eastern whatever zone the caller used: 15:00 UTC is 10:00 ET
    assert er.refusal(dt.datetime(2026, 11, 18, 15, 0, tzinfo=dt.UTC))
    with pytest.raises(ValueError):
        er.refusal(dt.datetime(2026, 11, 18, 10, 0))
    with pytest.raises(ValueError):
        er.last_closed_session(dt.datetime(2026, 11, 18, 17, 0))


def test_the_script_refused_in_market_hours_and_wrote_nothing(tmp_path, capsys):
    script = _script()
    out = tmp_path / "out"
    rc = script.main(["--date", "2026-11-17", "--data-dir", str(tmp_path), "--out-dir", str(out),
                      "--log", str(fixture_log(tmp_path))], now=dt.datetime(2026, 11, 18, 10, 0, tzinfo=ET))
    assert rc == script.EXIT_REFUSED
    assert "REFUSED" in capsys.readouterr().out
    assert not out.exists()
    with pytest.raises(ValueError):
        script.main([], now=dt.datetime(2026, 11, 18, 10, 0))


def test_the_last_closed_session_was_the_utc_date():
    """At 21:34 Eastern the UTC date is already tomorrow; the session is still the Eastern one."""
    late = dt.datetime(2026, 11, 19, 2, 34, tzinfo=dt.UTC)               # 21:34 ET on 18 Nov
    assert er.last_closed_session(late) == dt.date(2026, 11, 18)
    assert er.last_closed_session(dt.datetime(2026, 11, 18, 8, 0, tzinfo=ET)) == dt.date(2026, 11, 17)
    assert er.last_closed_session(dt.datetime(2026, 11, 18, 17, 0, tzinfo=ET)) == dt.date(2026, 11, 18)
    assert er.last_closed_session(dt.datetime(2026, 11, 16, 8, 0, tzinfo=ET)) == dt.date(2026, 11, 13)
    assert er.last_closed_session(dt.datetime(2026, 11, 21, 12, 0, tzinfo=ET)) == dt.date(2026, 11, 20)
    assert er.last_closed_session(dt.datetime(2026, 11, 27, 18, 0, tzinfo=ET)) == dt.date(2026, 11, 27)


def test_the_review_wrote_more_than_its_one_file(tmp_path, capsys):
    script = _script()
    data = tmp_path / "data"
    data.mkdir()
    make_ledger(data / "tbot.sqlite3")
    out = tmp_path / "out"
    before = _tree(data)
    rc = script.main(["--date", "2026-11-18", "--data-dir", str(data), "--out-dir", str(out), "--log", str(fixture_log(tmp_path))], now=AFTER_CLOSE)
    assert rc == script.EXIT_OK
    assert sorted(p.name for p in out.iterdir()) == ["2026-11-18.md"], "one report file and no temp file"
    assert _tree(data) == before, "the data directory changed"
    printed = capsys.readouterr().out.strip().splitlines()[-1]
    assert printed == str(out / "2026-11-18.md")
    text = (out / "2026-11-18.md").read_text(encoding="utf-8")
    assert "Generated 17:00 ET, 0 rows still open" in text
    assert "Per-lot excursions" in text and "Paper cost breakdowns" in text      # RD20-2 and RD20-3 are in the report
    assert "trades by kind" in text.lower() and "not wired in this build" not in text
    # the session that has not closed is refused, and nothing is written for it
    rc = script.main(["--date", "2026-11-19", "--data-dir", str(data), "--out-dir", str(out), "--log", str(fixture_log(tmp_path))], now=AFTER_CLOSE)
    assert rc == script.EXIT_ERROR and sorted(p.name for p in out.iterdir()) == ["2026-11-18.md"]
    rc = script.main(["--date", "2026-11-21", "--data-dir", str(data), "--out-dir", str(out), "--log", str(fixture_log(tmp_path))], now=AFTER_CLOSE)
    assert rc == script.EXIT_ERROR                                      # a Saturday is not a session


def test_the_review_opened_the_database_for_writing(tmp_path):
    db = make_ledger(tmp_path / "tbot.sqlite3")
    conn = er.open_readonly(db)
    try:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        # the file itself is opened read-only: with query_only switched off the write still fails
        conn.execute("PRAGMA query_only=0")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO capability_event (at, level, reason) VALUES ('x', 'L3', 'y')")
        conn.execute("PRAGMA query_only=1")
        for statement in ("INSERT INTO capability_event (at, level, reason) VALUES ('x', 'L3', 'y')",
                          "DELETE FROM rejection", "CREATE TABLE eod_probe (x)"):
            with pytest.raises(sqlite3.OperationalError):
                conn.execute(statement)
    finally:
        conn.close()
    # the source cannot write either: no SQL write verb and no commit in the pure module or the script
    for path in (Path(er.__file__), SCRIPT):
        text = path.read_text(encoding="utf-8")
        for word in ("INSERT", "UPDATE", "DELETE", "DROP", ".commit(", "executescript", "executemany",
                     "journal_mode"):
            assert word not in text, f"{path.name} contains {word!r}"
    assert "sqlite3.connect" not in SCRIPT.read_text(encoding="utf-8")


def test_a_path_with_a_colon_opened_the_wrong_file(tmp_path):
    """The repository's own path holds "https:"; an unquoted file URI would cut it and open another file."""
    folder = tmp_path / "https:x" / "a?b#c"
    folder.mkdir(parents=True)
    db = make_ledger(folder / "tbot.sqlite3")
    conn = er.open_readonly(db)
    try:
        assert conn.execute("SELECT count(*) FROM rejection").fetchone()[0] == 0
    finally:
        conn.close()


def test_the_report_gave_a_hindsight_leg_a_rule_section_and_a_degraded_day_a_hypothesis(tmp_path):
    """End to end on a small ledger: quality first, the label on every leg, and no hypothesis when
    the day was degraded."""
    db = make_ledger(tmp_path / "tbot.sqlite3")
    conn = sqlite3.connect(db)
    add_capability(conn, at=OPEN - dt.timedelta(hours=1), level="L3")
    for minute in range(120):
        add_rejection(conn, at=OPEN + dt.timedelta(minutes=minute), code="NO_CANDIDATE",
                      detail="opening drive -0.00% from the open: -0.00% is inside the +/-0.15% threshold")
    add_rejection(conn, at=OPEN + dt.timedelta(minutes=5), code="R7", detail="friction over budget",
                  contract_id=5)
    conn.commit()
    conn.close()
    bars = er.BarSet(tuple(random_walk(240)), "webull", 0, "bars")
    healthy = [OPEN + dt.timedelta(minutes=m) for m in range(390)]

    ro = er.open_readonly(db)
    try:
        good = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=healthy, bar_set=bars)
        bad = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=healthy[:100], bar_set=bars)
    finally:
        ro.close()
    text = er.render_markdown(good)
    assert "Tuning lines are written" in text and "FACTS ONLY" not in text
    assert "0 of 390 session minutes left out" in text and "Left out of every count below" in text
    assert good.funnels["opening_drive"].stages["no_signal"] == 120
    section_a = text[text.index("### 4a"):text.index("### 4b")]
    section_b = text[text.index("### 4b"):text.index("## 5.")]
    assert "hindsight" not in section_a.lower()
    assert "NOT A RULE" in text[text.index("### 4b"):text.index("### 4b") + 80]
    assert section_b.count("hindsight, not a rule") == len(good.legs) > 0
    assert "17:00 ET" in text
    assert [h.strategy for h in good.hypotheses] == list(er.SHADOW_STRATEGIES)
    section_5 = text[text.index("## 5."):text.index("## 6.")]
    assert "Tuning lines for tomorrow" in section_5 and "Sample: n=0 independent" in section_5
    assert "### Paper (needs your word)" in section_5 and "[long_term] paper: needs your word" in section_5
    assert "settings: the code defaults" in section_5

    degraded = er.render_markdown(bad)
    assert "FACTS ONLY: no tuning line is written" in degraded and "usable (under 50%)" in degraded
    assert bad.quality.degraded and bad.hypotheses == []
    assert "None: under half of the session is usable" in degraded
    assert "290 of 390 session minutes left out" in degraded


def test_the_review_script_read_the_bots_log_for_the_recorders_reasons(tmp_path):
    from tbot.learning import shadow as shadow_loop

    script = _script()
    data = tmp_path / "data"
    data.mkdir()
    make_ledger(data / "tbot.sqlite3")
    at = dt.datetime(2026, 11, 18, 10, 15, tzinfo=ET)
    log = tmp_path / "tbot.err.log"
    log.write_text(f"2026-11-18 10:15:03 ET INFO {shadow_loop.format_no_row_line(at, shadow_loop.WHATIF_NO_CONTRACT, fires_today=4, rows_today=0)}\n",
                   encoding="utf-8")
    out = tmp_path / "out"
    rc = script.main(["--date", "2026-11-18", "--data-dir", str(data), "--out-dir", str(out), "--log", str(log)],
                     now=AFTER_CLOSE)
    assert rc == script.EXIT_OK
    assert log.read_text(encoding="utf-8").count("\n") == 1, "the review wrote to the log it read"
    text = (out / "2026-11-18.md").read_text(encoding="utf-8")
    assert "the bot's log was not read" not in text
    # a missing log is said in the report, never a silent zero
    rc = script.main(["--date", "2026-11-18", "--data-dir", str(data), "--out-dir", str(out),
                      "--log", str(tmp_path / "missing.log")], now=AFTER_CLOSE)
    assert rc == script.EXIT_OK
    assert "the bot's log was not read" in (out / "2026-11-18.md").read_text(encoding="utf-8")


def test_a_script_test_read_the_machines_real_log():
    """Every argument list of the review's script tests that names ``--data-dir`` also names ``--log`` (review finding
    V9). The script's default log is ``<repo>/logs/tbot.err.log``: run from the live checkout, a test that left it out
    scanned the machine's real 238 MB log. The lists that are splats of a ``base`` list are checked where ``base`` is made."""
    import ast

    assert 'REPO / "logs" / "tbot.err.log"' in SCRIPT.read_text(encoding="utf-8"), "the premise: the default is the real log"
    offenders = []
    for path in sorted((ROOT / "tests").glob("test_eod_review_*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.List):
                words = {e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
                if "--data-dir" in words and "--log" not in words:
                    offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, f"script argument lists with no --log: {offenders}"
