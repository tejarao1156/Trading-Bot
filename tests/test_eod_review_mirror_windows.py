"""RD20-5 (rule review of 20 Nov 2026, gap G19): the Postgres mirror failed for hours (1,236 ``mirror stopped`` lines
from 00:31 to 06:00 ET, recovered only by the 06:00 restart) and the daily record never said so. The review reads the
bot's own log for the day and lists the failure windows: first and last failing line, count, tables, cause, recovery.
Local disk is primary (CLAUDE.md section 6), so no trade is affected; the lines are labelled so.

The log text is the producing code's: ``tbot.storage.postgres`` writes the two formats; this file reads them from its
source, so a changed wording fails here instead of silently emptying the record."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import tbot.app as app_module
import tbot.storage.postgres as postgres
from tbot.market_calendar import ET
from tbot.research import eod_review as er

DAY = dt.date(2026, 11, 20)
POSTGRES_SOURCE = Path(postgres.__file__).read_text(encoding="utf-8")
CAUSE = ("OperationalError: sending query and params failed: could not receive data from server: "
         "Can't assign requested address")


CONTINUATION = "\nSSL SYSCALL error: Can't assign requested address\nanother command is already in progress\n)"


def _failure(at: dt.datetime, table: str, rows: int = 3) -> str:
    """The failing line as the bot's log holds it: the driver's error text spans lines, so the format's closing
    parenthesis is on a later line (the real log of 20 Nov, 1,288 failing lines, none ending in a parenthesis)."""
    first = er.MIRROR_FAILURE_FORMAT % (table, rows, rows, f"{table}: {CAUSE}")
    return f"{at:%Y-%m-%d %H:%M:%S} ET WARNING " + first.removesuffix(")") + CONTINUATION


def _one_line_failure(at: dt.datetime, table: str, cause: str = CAUSE, rows: int = 3) -> str:
    """The failing line whole, closing parenthesis and all, as the producing format writes it when the driver's error
    text is a single line (the real log of 20 Nov never had one; a shorter error will)."""
    return f"{at:%Y-%m-%d %H:%M:%S} ET WARNING " + er.MIRROR_FAILURE_FORMAT % (table, rows, rows, f"{table}: {cause}")


def _connected(at: dt.datetime, queued: int | None = None) -> str:
    suffix = "" if queued is None else f"; {queued} rows queued locally"
    return f"{at:%Y-%m-%d %H:%M:%S} ET INFO    {er.MIRROR_CONNECTED_TEXT}{suffix}"


def _at(h: int, m: int, s: int = 0, *, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, h, m, s, tzinfo=ET)


TABLES = ("option_contract", "exit_shadow", "chain_summary", "account_snapshot")


def _night_log(path: Path) -> Path:
    lines = ["2026-11-20 00:30:50 ET INFO    mirrored 12 local rows to Postgres"]
    t = _at(0, 31, 2)
    while t <= _at(5, 59, 48):                                     # one failing pass every 15 s, four tables
        lines.extend(_failure(t, table) for table in TABLES)
        t += dt.timedelta(seconds=15)
    lines.append(_connected(_at(6, 0, 12), queued=321))
    lines.append("2026-11-20 10:00:00 ET INFO    mirrored 4 local rows to Postgres")
    t = _at(21, 0, 3)
    while t <= _at(21, 6, 4):                                      # a second window, never recovered that day
        lines.extend(_failure(t, table) for table in TABLES[:1])
        t += dt.timedelta(seconds=15)
    lines.append("2026-11-19 23:59:00 ET WARNING " + er.MIRROR_FAILURE_FORMAT % ("fill", 1, 1, "yesterday"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_the_failure_formats_are_the_producing_codes(tmp_path):
    """The two sentences the review reads are the sentences ``tbot.storage.postgres`` writes."""
    assert f'"{er.MIRROR_FAILURE_FORMAT}"' in POSTGRES_SOURCE, \
        "the mirror's failure wording changed; the review's parser must follow it"
    assert f'log.info("{er.MIRROR_CONNECTED_TEXT}")' in POSTGRES_SOURCE
    assert f'"{er.MIRROR_COPIED_FORMAT}"' in POSTGRES_SOURCE
    assert f'"{er.MIRROR_CONNECTED_TEXT}; %d rows queued locally"' in Path(app_module.__file__).read_text(encoding="utf-8")


def test_a_five_hour_mirror_outage_left_no_line_in_the_daily_record(tmp_path):
    facts = er.scan_log(_night_log(tmp_path / "tbot.err.log"), DAY)
    assert facts.read
    first, second = facts.mirror_windows
    assert (first.first, first.last) == (_at(0, 31, 2), _at(5, 59, 47))   # every 15 s from 00:31:02
    assert first.lines == 4 * 1316
    assert first.tables == tuple(sorted(TABLES))
    assert "Can't assign requested address" in first.cause
    assert first.recovered_at == _at(6, 0, 12)
    assert (second.first, second.last) == (_at(21, 0, 3), _at(21, 6, 3))
    assert second.recovered_at is None and second.tables == ("option_contract",)
    assert facts.mirror_lines_in_session == 0
    assert facts.mirror_lines_total == first.lines + second.lines, "yesterday's line was counted into today"
    text = "\n".join(er.mirror_lines(facts))
    assert "00:31:02" in text and "05:59:47" in text and "06:00:12" in text, text
    assert "no trade is affected" in text and "local disk is primary" in text.lower(), text
    assert "never recovered" in text.lower() or "no recovery line" in text.lower(), text
    assert "0 in session" in text, text


def test_a_failure_inside_the_session_was_called_after_hours(tmp_path):
    log = tmp_path / "tbot.err.log"
    log.write_text(_failure(_at(10, 15), "fill") + "\n" + _failure(_at(10, 16), "fill") + "\n"
                   + _failure(_at(17, 0), "fill") + "\n" + _connected(_at(17, 1)) + "\n", encoding="utf-8")
    facts = er.scan_log(log, DAY)
    assert facts.mirror_lines_in_session == 2 and facts.mirror_lines_total == 3
    assert "2 in session" in "\n".join(er.mirror_lines(facts))


def test_a_quiet_log_said_no_failure_and_an_unread_log_said_unread(tmp_path):
    quiet = tmp_path / "quiet.log"
    quiet.write_text("2026-11-20 10:00:00 ET INFO    mirrored 4 local rows to Postgres\n", encoding="utf-8")
    assert any("no failure line" in line for line in er.mirror_lines(er.scan_log(quiet, DAY)))
    unread = "\n".join(er.mirror_lines(er.scan_log(None, DAY)))
    assert "not read" in unread and "no failure line" not in unread
    assert "not read" in "\n".join(er.mirror_lines(None))


def test_the_failure_pattern_does_not_match_other_mirror_lines():
    for text in ("2026-11-20 10:00:00 ET INFO    mirrored 4 local rows to Postgres",
                 "2026-11-20 10:00:00 ET WARNING Postgres mirror stage used its 10.3s budget; the rest resumes next cycle",
                 "2026-11-20 10:00:00 ET INFO    mirror re-sent 3 row(s) of fill changed locally since they were copied"):
        assert not re.search(er.MIRROR_FAILURE_PATTERN, text), text


def test_the_report_carried_the_mirror_windows_in_its_data_quality_section(tmp_path):
    from tests.eod_review_fixture import make_ledger, seed

    log = _night_log(tmp_path / "tbot.err.log")
    ledger = seed(make_ledger(tmp_path / "t.sqlite3"), lambda conn: None)
    ro = er.open_readonly(ledger)
    try:
        snaps = [dt.datetime(2026, 11, 20, 9, 30, tzinfo=ET) + dt.timedelta(minutes=i, seconds=5) for i in range(390)]
        review = er.build_review(ro, DAY, now=dt.datetime(2026, 11, 20, 17, 0, tzinfo=ET), snapshot_times=snaps,
                                 bar_set=None, log_facts=er.scan_log(log, DAY))
    finally:
        ro.close()
    text = er.render_markdown(review)
    section = text.split("## 2.")[0]
    assert "Postgres mirror: 2 failure window(s)" in section, section
    assert "00:31:02 to 05:59:47 ET" in section and "recovered at 06:00:12 ET" in section


def test_a_host_asleep_between_two_runs_of_failures_was_two_outages(tmp_path):
    """On 20 Nov the mirror failed at 00:31, said nothing for 40 minutes and failed again from 01:11 to 05:59: one
    outage, with the recovery at 06:00. A line that says the mirror works between two runs makes two windows."""
    one = tmp_path / "one.log"
    one.write_text("\n".join([_failure(_at(0, 31, 36), "fill"), _failure(_at(1, 11, 26), "fill"),
                              _failure(_at(5, 59, 35), "fill"), _connected(_at(6, 0, 12), queued=321), ""]),
                   encoding="utf-8")
    (window,) = er.scan_log(one, DAY).mirror_windows
    assert (window.first, window.last, window.lines, window.recovered_at) == (
        _at(0, 31, 36), _at(5, 59, 35), 3, _at(6, 0, 12))
    two = tmp_path / "two.log"
    two.write_text("\n".join([_failure(_at(0, 31, 36), "fill"), _connected(_at(0, 50, 0)),
                              _failure(_at(1, 11, 26), "fill"), _connected(_at(6, 0, 12)), ""]), encoding="utf-8")
    first, second = er.scan_log(two, DAY).mirror_windows
    assert first.recovered_at == _at(0, 50, 0) and second.recovered_at == _at(6, 0, 12)


def test_a_recovery_between_two_close_failures_made_two_windows(tmp_path):
    """Failures at 10:00 and 10:10 with a line at 10:05 that says the mirror works are two outages, however close.
    The window rule is the recovery line and nothing else: a gap constant (900 s) used to group first and hid the
    10:05 line when the failures sat inside it, and was inert everywhere else (review finding V6)."""
    log = tmp_path / "close.log"
    log.write_text("\n".join([_failure(_at(10, 0, 0), "fill"), _connected(_at(10, 5, 0)),
                              _failure(_at(10, 10, 0), "fill"), _connected(_at(10, 20, 0)), ""]), encoding="utf-8")
    first, second = er.scan_log(log, DAY).mirror_windows
    assert (first.first, first.recovered_at) == (_at(10, 0, 0), _at(10, 5, 0))
    assert (second.first, second.recovered_at) == (_at(10, 10, 0), _at(10, 20, 0))


def test_failures_hours_apart_with_no_recovery_between_were_one_window_and_there_is_no_gap_constant(tmp_path):
    assert not hasattr(er, "MIRROR_WINDOW_GAP_S"), "a constant that no result depends on was left in"
    log = tmp_path / "far.log"
    log.write_text("\n".join([_failure(_at(1, 0, 0), "fill"), _failure(_at(9, 0, 0), "fill"), ""]), encoding="utf-8")
    (window,) = er.scan_log(log, DAY).mirror_windows
    assert (window.first, window.last, window.lines, window.recovered_at) == (_at(1, 0, 0), _at(9, 0, 0), 2, None)


def test_a_one_line_failure_kept_the_closing_parenthesis_of_the_format_in_its_cause(tmp_path):
    """RD20-5, cosmetic (verifier note 5 of G3): a failing line that ends the format's parenthesis on the same line
    (an error text of one line) read its cause with that ``)`` on the end. The real log of 20 Nov never had such a
    line, which is why the mutant that dropped the strip survived. The cause is the driver's text and nothing of the
    format around it."""
    log = tmp_path / "short.log"
    log.write_text("\n".join([_one_line_failure(_at(10, 0, 0), "fill", "server closed the connection"),
                              _one_line_failure(_at(10, 0, 15), "fill", "server closed the connection"), ""]),
                   encoding="utf-8")
    (window,) = er.scan_log(log, DAY).mirror_windows
    assert window.cause == "server closed the connection", window.cause
    assert not window.cause.endswith(")")
    assert window.lines == 2
    text = "\n".join(er.mirror_lines(er.scan_log(log, DAY)))
    assert "server closed the connection)" not in text, text
