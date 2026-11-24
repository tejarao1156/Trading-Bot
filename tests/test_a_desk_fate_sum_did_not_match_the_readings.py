"""F10 (research brief of 24 Nov 2026): the review's side. The desk and the recorder give every directional reading one fate
(``tests/test_a_desk_reading_left_no_row_and_no_reason.py``); this file is about what the end-of-day review prints and checks.

The review prints what became of each reading (all tags, then each tag), and checks that the fates add up to the day's readings
(rows of ``signal_desk_decision_features``). When they do not, it says "do not sum: X against Y" and names the cycles of the day
with the note ``signal desk crashed`` when there are any: the desk raised after it read, so those readings have no fate. A day with
no fate rows says "none recorded", never zero. A cleared reading is never counted as silent. Nothing derives a step, a setting or
a condition from a fate. The lines come from ``tbot.research.desk_fates`` (not from ``eod_review``, whose text DR-LEARN's stated
rollback order must still restore exactly) and reach the report through ``scripts/eod_review.py``.

Every test is named after the mistake it prevents."""
from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path

from test_a_desk_reading_left_no_row_and_no_reason import DAY

from tbot.market_calendar import ET
from tbot.research import desk_fates
from tbot.storage import signal_silence as store
from tests.eod_review_fixture import AFTER_CLOSE, add_rejection, fixture_log, make_ledger, seed

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "eod_review.py"


def _script():
    spec = importlib.util.spec_from_file_location("eod_review_script_for_desk_fates", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fate_rows(*triples):
    """``(tag, fate, n)`` as the store returns them."""
    first = dt.datetime(2026, 11, 18, 14, 31, tzinfo=dt.UTC)
    return [store.FateRow(day=DAY, tag=tag, fate=fate, n=n, last_detail=None, first_at=first, last_at=first)
            for tag, fate, n in triples]


def _twenty_third():
    """The figures of 23 Nov 2026 (brief section 2): 310 readings, 48 with a what-if row, 54 with an attribution row only and
    208 with neither."""
    return _fate_rows(
        ("mean_reversion", "row_written", 17), ("mean_reversion_inverted", "row_written", 16),
        ("macd_cross", "row_written", 12), ("conviction", "row_written", 3),
        ("mean_reversion", "displaced", 27), ("mean_reversion_inverted", "displaced", 27),
        ("mean_reversion", "no_contract:no_side_rows", 60), ("mean_reversion_inverted", "no_contract:no_side_rows", 54),
        ("macd_cross", "no_contract:over_cap", 8), ("conviction", "no_contract:no_side_rows", 4),
        ("momentum", "duplicate_contract_in_cycle", 13), ("momentum_inverted", "duplicate_contract_in_cycle", 13),
        ("macd_cross_inverted", "no_contract:no_side_rows", 13), ("conviction_inverted", "no_contract:no_side_rows", 13),
        ("mean_reversion", "no_contract:no_actionable_score", 22), ("mean_reversion_inverted", "under_shadow_bar", 8))


def test_the_review_had_no_line_on_what_became_of_a_reading():
    rows = _twenty_third()
    total = sum(r.n for r in rows)
    assert total == 310
    text = "\n".join(desk_fates.desk_fate_lines(rows, 310))
    assert "what became of each reading" in text
    assert "310 readings" in text and "48 with a what-if row" in text and "54 with an attribution row only" in text, text
    assert "208 with no row and no attribution" in text, text
    assert "no contract 174 (no_side_rows 144, no_actionable_score 22, over_cap 8)" in text, text
    assert "another view of the cycle already had the contract) 26" in text and "under the shadow bar 8" in text, text
    assert "add up to the day's readings: 310 of 310" in text, text
    assert "record only" in text.lower() and "not a measured zero" not in text


def test_the_review_printed_a_fate_sum_that_did_not_match_the_features_table():
    rows = _twenty_third()
    short = "\n".join(desk_fates.desk_fate_lines(rows, 320))
    assert "do not sum: 310 against 320" in short and "add up" not in short, short
    more = "\n".join(desk_fates.desk_fate_lines(rows, 300))
    assert "do not sum: 310 against 300" in more, more
    unread = "\n".join(desk_fates.desk_fate_lines(rows, None))
    assert "could not be counted" in unread and "add up" not in unread and "do not sum" not in unread, unread


def test_a_cycle_where_the_desk_raised_broke_the_fate_sum_without_saying_so():
    """When the desk raises after it read, the cycle's readings are in the features table and have no fate. The review says
    the sum is short and names the cause it knows: the cycles with the note ``signal desk crashed``."""
    rows = _fate_rows(("momentum", "row_written", 4))
    text = "\n".join(desk_fates.desk_fate_lines(rows, 6, crashed_cycles=1))
    assert "do not sum: 4 against 6" in text and "1 cycle(s)" in text and "signal desk crashed" in text, text
    text = "\n".join(desk_fates.desk_fate_lines(rows, 6))
    assert "do not sum: 4 against 6" in text and "signal desk crashed" not in text and "not explained" in text, text


def test_the_review_counted_a_cleared_reading_as_silent():
    rows = _fate_rows(("conviction", "cleared_intent", 5), ("conviction", "cleared_held", 2),
                      ("conviction", "cleared_no_contract", 1), ("conviction", "row_written", 3),
                      ("conviction", "no_contract:no_side_rows", 4))
    text = "\n".join(desk_fates.desk_fate_lines(rows, 15))
    assert "8 went to the real path (cleared the act bar" in text, text
    assert "4 with no row and no attribution" in text, text
    assert "3 with a what-if row" in text, text


def test_a_day_with_no_fate_record_was_a_measured_zero():
    text = "\n".join(desk_fates.desk_fate_lines([], 310))
    assert "none recorded" in text and "not a measured zero" in text, text
    assert "could not be read" in "\n".join(desk_fates.desk_fate_lines(None, None))


def test_the_review_grouped_a_fate_into_no_family():
    """Every code of the closed set has a place in the review's grouping, and none has two."""
    grouped = [code for _name, codes in desk_fates.FATE_FAMILIES for code in codes]
    assert len(grouped) == len(set(grouped))
    rest = set(store.FATE_CODES) - set(grouped)
    assert rest == {f"no_contract:{s}" for s in store.NO_CONTRACT_STAGES}, rest


def _seed_day(path, *, readings, fates, crashed=0):
    """A ledger with ``readings`` rows in ``signal_desk_decision_features`` on 18 Nov, the given fate rows, and ``crashed`` stage
    errors."""
    from tbot.storage import signal_desk_features

    def fill(c):
        at = dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET)
        for minute in range(readings):
            when = at + dt.timedelta(minutes=minute)
            signal_desk_features.record_signal_desk_decision_features(
                c, cycle_at=when, market_date=dt.date(2026, 11, 18),
                rows=[{"signal_name": "momentum", "direction": "up", "confidence": 0.5, "why": "x", "reasons": [],
                       "blockers": [], "carried_by": "chart"}])
        for minute, (tag, code) in enumerate(fates):
            store.record_fates(c, [(tag, code, None)], cycle_at=at + dt.timedelta(minutes=minute))
        for minute in range(crashed):
            add_rejection(c, at=at + dt.timedelta(minutes=minute), code="STAGE_ERROR",
                          detail="signal desk crashed: RuntimeError")
    return seed(make_ledger(path), fill)


def _report(tmp_path, ledger_path) -> str:
    """The report the command writes for 18 Nov, from a data folder that holds ``ledger_path`` as its ledger."""
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    (data / "tbot.sqlite3").write_bytes(Path(ledger_path).read_bytes())
    out = tmp_path / "out"
    script = _script()
    rc = script.main(["--date", "2026-11-18", "--data-dir", str(data), "--out-dir", str(out),
                      "--log", str(fixture_log(tmp_path))], now=AFTER_CLOSE)
    assert rc == script.EXIT_OK
    return (out / "2026-11-18.md").read_text(encoding="utf-8")


def test_the_review_hid_the_desk_fates_it_was_given(tmp_path):
    """Through ``build_review`` and the rendered report: the readings of the day, the fates and the check."""
    text = _report(tmp_path, _seed_day(tmp_path / "a.sqlite3", readings=4,
                                       fates=[("momentum", "row_written"), ("momentum", "no_contract:over_cap"),
                                              ("momentum", "displaced"), ("momentum", "under_shadow_bar")]))
    assert "what became of each reading" in text and "add up to the day's readings: 4 of 4" in text, text
    assert "momentum: 4 readings" in text
    silence = text.index("why each signal was silent") if "why each signal was silent" in text else 0
    assert silence <= text.index("what became of each reading"), "the fates come after the silence section"


def test_a_cycle_where_the_desk_raised_broke_the_fate_sum_through_the_review(tmp_path):
    text = _report(tmp_path, _seed_day(tmp_path / "b.sqlite3", readings=4, crashed=2,
                                       fates=[("momentum", "row_written"), ("momentum", "displaced")]))
    assert "do not sum: 2 against 4" in text and "2 cycle(s)" in text and "signal desk crashed" in text, text


def test_an_unread_fate_table_said_unread(tmp_path):
    def fill(c):
        c.execute("DROP TABLE signal_desk_silence")
    text = _report(tmp_path, seed(make_ledger(tmp_path / "c.sqlite3"), fill))
    assert "signal_desk_silence could not be read" in text
    assert "the fate table could not be read" in text


def test_a_day_before_the_fates_said_zero_through_the_review(tmp_path):
    text = _report(tmp_path, _seed_day(tmp_path / "d.sqlite3", readings=3, fates=[]))
    assert "none recorded" in text and "not a measured zero" in text, text


def test_a_fault_in_the_fate_section_killed_the_report(tmp_path, monkeypatch):
    """Review S3 (F10): the fate section is optional. A fault in it that is not an sqlite error ends the script with a traceback
    after every other section was built and before the report is written. The report is written, with one line that says the
    section could not be built."""
    def boom(conn, day):
        raise RuntimeError("the fate section broke")

    monkeypatch.setattr(desk_fates, "day_lines", boom)
    text = _report(tmp_path, _seed_day(tmp_path / "e.sqlite3", readings=2, fates=[("momentum", "row_written")]))
    assert "what became of each reading" in text and "could not be built (RuntimeError)" in text, text
    assert "Per-lot excursions" in text, "the rest of the report is there"


def test_a_fault_that_was_not_an_sqlite_error_stopped_the_fate_section(tmp_path, monkeypatch):
    """Review S3, the inner half: ``day_lines`` reads three tables and never raises. A loader that fails with another error is
    "could not be read", and a fault while the lines are built is said, never raised."""
    ledger = _seed_day(tmp_path / "f.sqlite3", readings=1, fates=[("momentum", "row_written")])
    from tbot.research import eod_review as er

    conn = er.open_readonly(ledger)
    try:
        assert "add up to the day's readings: 1 of 1" in "\n".join(desk_fates.day_lines(conn, DAY))

        def boom(*args, **kwargs):
            raise RuntimeError("a loader broke")

        monkeypatch.setattr(desk_fates, "load_desk_fates", boom)
        assert "the fate table could not be read" in "\n".join(desk_fates.day_lines(conn, DAY))
        monkeypatch.undo()
        monkeypatch.setattr(desk_fates, "desk_fate_lines", boom)
        assert "could not be built (RuntimeError)" in "\n".join(desk_fates.day_lines(conn, DAY))
    finally:
        conn.close()

