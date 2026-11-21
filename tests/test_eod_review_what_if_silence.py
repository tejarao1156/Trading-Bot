"""S-C2, the review's half (gap hunt G11): "cycles with a fire and no row". The drive fired and was refused at the
confidence gate on 339 cycles of 20 Nov and the what-if recorder wrote 14 rows; the review said nothing about the
other 325. The count comes from the ledger alone (fires from the funnel, rows from the stream); the reasons come from
the INFO lines the recorder writes (``tbot.learning.shadow.format_no_row_line``)."""
from __future__ import annotations

import datetime as dt

from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL

DAY = dt.date(2026, 11, 20)


def _funnels(refused: int, clipped: int = 0) -> dict[str, er.Funnel]:
    funnels = {s: er.Funnel(s) for s in er.STRATEGIES}
    funnels["opening_drive"].stages.update({"refused_confidence": refused, er.UNKNOWN_CLIPPED: clipped})
    funnels["opening_drive"].cycles = refused + clipped
    return funnels


def _stream(rows: int) -> er.StreamStats:
    return er.StreamStats(
        strategy="opening_drive", kind="what_if", label=CONFIDENCE_REFUSAL_SIGNAL, rows=rows, contracts=rows,
        graded=rows, unknown=0, open=0, independent_n=3, independent_wins=2, independent_net=113.0,
        raw_net=1546.0, raw_wins=11, raw_losses=3, excluded_degraded=0, first_at=None, last_at=None,
        refusing={}, sole={})


def _line(minute: int, reason: str, fires: int = 1, rows: int = 0, *, level: str = "INFO") -> str:
    at = dt.datetime(2026, 11, 20, 11, 0, tzinfo=ET) + dt.timedelta(minutes=minute)
    return (f"{at:%Y-%m-%d %H:%M:%S} ET {level} "
            + shadow_loop.format_no_row_line(at, reason, fires_today=fires, rows_today=rows))


def test_a_what_if_recorder_wrote_nothing_and_the_review_said_nothing(tmp_path):
    log = tmp_path / "tbot.err.log"
    other_day = _line(0, shadow_loop.WHATIF_NO_CONTRACT).replace("2026-11-20", "2026-11-19", 1)
    log.write_text("\n".join([
        "2026-11-20 10:00:00 ET INFO webull_chain: hot 300/300 tradeable 250",
        _line(1, shadow_loop.WHATIF_NO_CONTRACT), _line(2, shadow_loop.WHATIF_NO_CONTRACT),
        _line(3, shadow_loop.WHATIF_NOT_PRICED), other_day, ""]), encoding="utf-8")
    facts = er.scan_log(log, DAY)
    assert facts.read and dict(facts.no_row) == {shadow_loop.WHATIF_NO_CONTRACT: 2, shadow_loop.WHATIF_NOT_PRICED: 1}
    lines = er.what_if_silence_lines(_funnels(339), [_stream(14)], facts)
    text = "\n".join(lines)
    assert "339 cycles" in text and "14 with a row" in text, text
    assert "325 cycles with a fire and no row" in text, text
    assert "no contract selected 2" in text and "the contract could not be priced 1" in text, text
    assert "3 of the 325" in text and "322 have no reason line" in text, text


def test_the_review_said_no_reason_when_the_log_was_not_read():
    lines = er.what_if_silence_lines(_funnels(339), [_stream(14)], None)
    text = "\n".join(lines)
    assert "325 cycles with a fire and no row" in text
    assert "not read" in text and "no contract selected" not in text


def test_a_day_with_no_fire_and_no_row_said_so_and_a_clipped_note_was_not_a_fire():
    quiet = "\n".join(er.what_if_silence_lines(_funnels(0), [], None))
    assert "0 cycles" in quiet and "no row" in quiet
    clipped = "\n".join(er.what_if_silence_lines(_funnels(10, clipped=7), [_stream(4)], None))
    assert "10 cycles" in clipped and "6 to 13 cycles with a fire and no row" in clipped, clipped   # 10-4 .. 17-4
    assert "7 more" in clipped and "clipped" in clipped and "count is a range" in clipped, clipped


def test_more_rows_than_fires_was_not_a_negative_silence():
    text = "\n".join(er.what_if_silence_lines(_funnels(3), [_stream(5)], None))
    assert "0 cycles with a fire and no row" in text and "more rows than fires" in text, text


def test_the_log_scan_reads_one_day_only_and_never_raises(tmp_path):
    assert er.scan_log(None, DAY).read is False
    missing = er.scan_log(tmp_path / "nope.log", DAY)
    assert missing.read is False and "could not be read" in (missing.note or "")
    big = tmp_path / "big.log"
    big.write_text("2026-11-20 09:00:00 ET INFO x\n" * 5 + "\xff\xfe not utf-8 \n", encoding="utf-8", errors="replace")
    assert er.scan_log(big, DAY).read is True


def test_the_report_carried_the_silence_lines(tmp_path):
    import dataclasses

    from tests.eod_review_fixture import AFTER_CLOSE, make_ledger, seed

    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), lambda conn: None)
    ro = er.open_readonly(ledger)
    try:
        snaps = [dt.datetime(2026, 11, 18, 9, 30, tzinfo=ET) + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, dt.date(2026, 11, 18), now=AFTER_CLOSE, snapshot_times=snaps, bar_set=None)
    finally:
        ro.close()
    review = dataclasses.replace(review, what_if_silence=("**opening_drive what-if recorder**: a test line",))
    assert "a test line" in er.render_markdown(review)
