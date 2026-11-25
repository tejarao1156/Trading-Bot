"""The daily invariants reach the report (INV-01, INV-03 and INV-04; 25 Nov 2026): through ``scripts/eod_review.py``, end to end.

The register's three invariants were judged by nobody after the close: on 23 Nov 2026 two lots were blind for 5 and then 3 cycles and the
only trace was a log line per cycle. The review now prints one section, "1b. Invariants", with one line for each invariant, and one
summary line on stdout. A broken invariant is a finding, not a failed run: the exit code stays 0. Nothing is written but the report file;
the ledger is read ``mode=ro``; a table that cannot be read is "not checked", never "held"; and the script's refusal in market hours
still applies.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import re
from pathlib import Path

from tbot.market_calendar import ET
from tbot.research import daily_invariants as di
from tbot.research import eod_review as er
from tests._daily_invariants_support import (
    DAY,
    OCC_A,
    OCC_B,
    at,
    cycles,
    entry_order,
    good_long_term,
    lot,
    stop_order,
)
from tests.eod_review_fixture import fixture_log, make_ledger, seed

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "eod_review.py"
AFTER_CLOSE = dt.datetime(2026, 11, 24, 17, 0, tzinfo=ET)


def _script():
    spec = importlib.util.spec_from_file_location("eod_review_script_for_invariants", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _clean_day(c):
    """One lot held all morning with fresh bids, a stop sale filled in its own cycle, entry orders with every field."""
    opened = at(9, 35, 53)
    lot(c, OCC_A, opened)
    cycles(c, OCC_A, opened, at(9, 36), [3.0] * 30)
    stop_order(c, when=at(10, 7), printed_bid=8.2, fill_price=8.15, fill_delay_s=8.4, occ=OCC_A)
    entry_order(c, when=at(10, 30), long_term=good_long_term())


def _broken_day(c):
    """The 23 Nov shape: a lot blind for 5 cycles, a stop that took 3 cycles, an entry order whose record faulted."""
    opened = at(9, 35, 53)
    lot(c, OCC_A, opened)
    cycles(c, OCC_A, opened, at(9, 36), [3.0] * 56)
    cycles(c, OCC_A, opened, at(10, 33, 8), [236.0, 296.0, 356.0, 416.0, 477.0])
    for i, event in enumerate(("cancelled", "cancelled", "cancelled", "filled")):
        stop_order(c, when=at(11, i), event=event, printed_bid=7.8, fill_price=7.7, fill_delay_s=9.0 if event == "filled" else None, occ=OCC_B)
    entry_order(c, when=at(10, 30), long_term=good_long_term(entry_record={"v": 1, "fault": "RuntimeError: tape"}))


def _run(tmp_path, fill, capsys, *, now=AFTER_CLOSE):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    ledger = seed(make_ledger(tmp_path / "ledger.sqlite3"), fill)
    (data / "tbot.sqlite3").write_bytes(Path(ledger).read_bytes())
    out = tmp_path / "out"
    script = _script()
    rc = script.main(["--date", "2026-11-24", "--data-dir", str(data), "--out-dir", str(out), "--log", str(fixture_log(tmp_path))], now=now)
    printed = capsys.readouterr().out.strip().splitlines()
    report = (out / "2026-11-24.md").read_text(encoding="utf-8") if (out / "2026-11-24.md").exists() else ""
    return rc, printed, report, data, out


def test_a_broken_invariant_left_no_line_in_the_daily_record(tmp_path, capsys):
    rc, printed, report, _data, out = _run(tmp_path, _broken_day, capsys)
    assert rc == 0, "a broken invariant is a finding, not a failed run"
    assert "## 1b. Invariants" in report, report[:600]
    assert report.index("## 1. Data quality first") < report.index("## 1b. Invariants") < report.index("## 2. What each strategy did")
    section = report[report.index("## 1b."):report.index("## 2.")]
    assert re.search(r"^- INV-01 BROKEN: 1 lot-run", section, re.M), section
    assert re.search(r"^- INV-03 BROKEN: 1 of 1 stop sale", section, re.M), section
    assert re.search(r"^- INV-04 BROKEN: 1 of 2 entry orders", section, re.M), section
    assert OCC_A in section and "10:33:08" in section and "3 cycles late" in section and "fault" in section
    assert printed[-1] == str(out / "2026-11-24.md"), "the report's path is still the last line"
    summary = next(line for line in printed if line.startswith("invariants:"))
    assert "INV-01 BROKEN" in summary and "INV-03 BROKEN" in summary and "INV-04 BROKEN" in summary, summary
    assert printed.index(summary) < len(printed) - 1


def test_a_clean_day_printed_three_held_lines_and_one_summary(tmp_path, capsys):
    rc, printed, report, _data, _out = _run(tmp_path, _clean_day, capsys)
    assert rc == 0
    section = report[report.index("## 1b."):report.index("## 2.")]
    for line in ("- INV-01 held:", "- INV-03 held:", "- INV-04 held:"):
        assert line in section, (line, section)
    assert "invariants: INV-01 held, INV-03 held, INV-04 held" in printed


def test_a_report_built_without_invariants_printed_a_section(tmp_path):
    """The field defaults to nothing: a review built without it (every other caller) prints no section 1b; with lines the section sits
    between sections 1 and 2, and a line that starts with two spaces is a sub-line."""
    import dataclasses

    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), lambda c: None)
    ro = er.open_readonly(ledger)
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=[], bar_set=None, settings={"cycle_seconds": 60},
                                 settings_note="test")
    finally:
        ro.close()
    assert review.invariants == () and "## 1b." not in er.render_markdown(review)
    md = er.render_markdown(dataclasses.replace(review, invariants=("INV-01 held: x", "  - a run line")))
    assert "- INV-01 held: x" in md and "\n  - a run line" in md
    assert md.index("## 1. Data quality first") < md.index("## 1b. Invariants") < md.index("## 2. What each strategy did")


def test_the_daily_invariants_wrote_to_the_ledger(tmp_path, capsys):
    """The data folder is as it was after the run, and neither the module nor the script holds a SQL write verb or a second connection."""
    data = tmp_path / "data"
    data.mkdir()
    ledger = seed(make_ledger(tmp_path / "ledger.sqlite3"), _broken_day)
    (data / "tbot.sqlite3").write_bytes(Path(ledger).read_bytes())
    before = _tree(data)
    script = _script()
    rc = script.main(["--date", "2026-11-24", "--data-dir", str(data), "--out-dir", str(tmp_path / "out"), "--log",
                      str(fixture_log(tmp_path))], now=AFTER_CLOSE)
    capsys.readouterr()
    assert rc == 0 and _tree(data) == before, "the data directory changed"
    for path in (Path(di.__file__), SCRIPT):
        source = path.read_text(encoding="utf-8")
        for word in ("INSERT", "UPDATE", "DELETE", "DROP", ".commit(", "executescript", "executemany", "journal_mode", "sqlite3.connect"):
            assert word not in source, f"{path.name} contains {word!r}"


def test_the_daily_invariants_ran_in_market_hours(tmp_path, capsys, monkeypatch):
    """The script's refusal in market hours still applies: nothing is read, nothing written, the invariants are not called."""
    def boom(*args, **kwargs):
        raise AssertionError("the invariants ran in market hours")

    monkeypatch.setattr(di, "day_results", boom)
    script = _script()
    rc = script.main(["--date", "2026-11-23", "--data-dir", str(tmp_path), "--out-dir", str(tmp_path / "out"), "--log",
                      str(fixture_log(tmp_path))], now=dt.datetime(2026, 11, 24, 10, 0, tzinfo=ET))
    assert rc == script.EXIT_REFUSED and "REFUSED" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_an_unreadable_table_was_called_held(tmp_path, capsys):
    """Each loader that fails says "not checked": a table that is gone is never a day that held."""
    def drop(c):
        c.execute("DROP TABLE position_price_snapshot")
        c.execute("DROP TABLE order_events")
    rc, printed, report, _data, _out = _run(tmp_path, drop, capsys)
    assert rc == 0
    section = report[report.index("## 1b."):report.index("## 2.")]
    for code in ("INV-01", "INV-03", "INV-04"):
        assert f"{code} not checked:" in section, (code, section)
        assert f"{code} held" not in section
    assert "invariants: INV-01 not checked, INV-03 not checked, INV-04 not checked" in printed


def test_a_fault_in_the_invariants_section_killed_the_report(tmp_path, capsys, monkeypatch):
    """The section is optional: a fault that is not an sqlite error ends the script after every other section was built. The report is
    written, with the three lines that say the section could not be built, and the summary says so."""
    def boom(*args, **kwargs):
        raise RuntimeError("the invariants broke")

    monkeypatch.setattr(di, "day_results", boom)
    rc, printed, report, _data, _out = _run(tmp_path, _clean_day, capsys)
    assert rc == 0
    section = report[report.index("## 1b."):report.index("## 2.")]
    assert section.count("not checked:") == 3 and "could not be built (RuntimeError)" in section, section
    assert "Per-lot excursions" in report, "the rest of the report is there"
    assert any(line.startswith("invariants:") and "not checked" in line for line in printed)


def test_the_summary_line_hid_a_broken_invariant(tmp_path):
    ok = di.InvariantResult("INV-01", di.STATUS_HELD, 5, 0, ("INV-01 held: x",), "INV-01 held")
    bad = di.InvariantResult("INV-03", di.STATUS_BROKEN, 4, 1, ("INV-03 BROKEN: x",), "INV-03 BROKEN (1 of 4)")
    line = di.summary_line([ok, bad])
    assert line == "invariants: INV-01 held, INV-03 BROKEN (1 of 4)"
    assert di.render_lines([ok, bad]) == ["INV-01 held: x", "INV-03 BROKEN: x"]


def test_the_summary_line_carried_no_count_of_the_rows_it_left_out(tmp_path, capsys):
    """Review S1, through the command: a lot blind for 20 cycles whose entry fill the join cannot name (its order carries no strategy tag, so
    that order and the entry order beside it are two untagged orders). The report and the summary line both say not checked, with the numbers."""
    def fill(c):
        opened = at(10, 0)
        lot(c, OCC_A, opened, strategy=None)
        cycles(c, OCC_A, opened, at(10, 1), [300.0] * 20)
        entry_order(c, when=at(10, 5), long_term=None, strategy=None)
    rc, printed, report, _data, out = _run(tmp_path, fill, capsys)
    assert rc == 0
    section = report[report.index("## 1b."):report.index("## 2.")]
    assert re.search(r"^- INV-01 not checked: .*rows with no lot match: 20", section, re.M), section
    assert re.search(r"^- INV-04 not checked: .*2 orders with no strategy tag", section, re.M), section
    summary = next(line for line in printed if line.startswith("invariants:"))
    assert "INV-01 not checked (20 rows with no lot match)" in summary and "INV-04 not checked (2 orders with no strategy tag)" in summary, summary
    assert printed[-1] == str(out / "2026-11-24.md")


def test_the_script_docstring_said_it_prints_the_path_and_nothing_else():
    """Review N3: the command prints one summary line of the invariants and, LAST, the path of the report; the docstring said it prints the path."""
    doc = SCRIPT.read_text(encoding="utf-8").split('"""')[1]
    assert "summary line" in doc and "invariants" in doc and "LAST, the path" in doc, doc
    assert "It prints the path." not in doc


def test_a_failing_section_text_took_the_report_down(tmp_path, capsys, monkeypatch):
    """Review (the verifier's limit 5): the calls that word the section, ``render_lines`` and ``summary_line``, were outside the guard. A fault
    in them is "not checked" in the report and in the summary; the report is written, the exit code is 0 and the path is still the last line."""
    def boom(*_a, **_k):
        raise RuntimeError("the wording failed")
    monkeypatch.setattr(di, "render_lines", boom)
    rc, printed, report, _data, out = _run(tmp_path, _clean_day, capsys)
    assert rc == 0 and "## 1b. Invariants" in report, report[:400]
    section = report[report.index("## 1b."):report.index("## 2.")]
    for code in ("INV-01", "INV-03", "INV-04"):
        assert f"- {code} not checked: the section could not be built (RuntimeError)" in section, section
    assert "invariants: INV-01 not checked, INV-03 not checked, INV-04 not checked" in printed, printed
    assert printed[-1] == str(out / "2026-11-24.md")
