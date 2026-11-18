"""The frame the pre-registration draws from (LEARNING-LOOP T2.3): the 8-year tape, the exchange
calendar, the prior-20-session volatility and the sessions that are not to be drawn.

The tape here is a small file of ``ohlcv-1m`` rows in the vendor's own format (integer nanosecond
timestamps, prices times 1e9), in a temporary cache folder. The calendar is the real exchange
calendar. Nothing here reads ``~/.trading-bot`` and nothing opens a socket.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import math
import types
from pathlib import Path

import pytest

from tbot.market_calendar import ET, session_for
from tbot.research import opra_cache
from tbot.shadow_learning.rules.research import prereg, prereg_frame

HEADER = opra_cache.OHLCV_HEADER


def sessions_between(first: dt.date, last: dt.date) -> list[dt.date]:
    out, day = [], first
    while day <= last:
        if session_for(day) is not None:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def row(day: dt.date, hh: int, mm: int, price: float, instrument: int = 16244) -> str:
    at = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET).astimezone(dt.UTC)
    px = round(price * 1e9)
    return f"{int(at.timestamp()) * 10**9},33,2,{instrument},{px},{px},{px},{px},100"


def fingerprints_in(folder: Path) -> dict[str, str]:
    """The request fingerprints of the tape files in a test folder, accepted as the test's TSLA."""
    return {p.name.split(".")[2]: "test tape" for p in folder.glob("timeseries.get_range.*.bin")}


def read(folder: Path, **kw):
    """``read_tape_closes`` with the folder's own files accepted (the pinned two are the real ones)."""
    return prereg_frame.read_tape_closes(folder, accepted=fingerprints_in(folder), **kw)


def write_tape(folder: Path, name: str, rows: list[str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"timeseries.get_range.{name}.bin"
    path.write_text(HEADER + "\n" + "\n".join(rows) + "\n")
    return path


def day_rows(day: dt.date, close: float, *, last=(15, 59)) -> list[str]:
    return [row(day, 9, 30, close * 0.999), row(day, last[0], last[1], close)]


JAN, MAR = dt.date(2024, 1, 2), dt.date(2024, 3, 29)
PRIOR = sessions_between(dt.date(2023, 12, 1), dt.date(2024, 3, 29))


def build(tmp_path, closes_by_day, *, first=dt.date(2024, 3, 1), last=dt.date(2024, 3, 28),
          exclusions=None, extra_rows=()):
    rows = list(extra_rows)
    for day, close in closes_by_day.items():
        rows += day_rows(day, close)
    folder = tmp_path / "cache"
    write_tape(folder, "a" * 32, rows)
    tape = read(folder, first=first, last=last)
    return tape, prereg_frame.build_frame(tape, first=first, last=last,
                                          exclusions=exclusions or {})


def steady(factor=1.01):
    """Alternating closes: every daily log return is plus or minus ln(factor)."""
    out, price = {}, 200.0
    for i, day in enumerate(PRIOR):
        price = price * factor if i % 2 == 0 else price / factor
        out[day] = price
    return out


# =============================================================================== the closes
def test_an_after_hours_print_was_taken_as_the_close(tmp_path):
    """An 18:30 ET print is 23:30 UTC and a 20:30 ET print is 01:30 UTC of the NEXT date: neither
    is the session's close, and the next session is not given one."""
    day, nxt = dt.date(2024, 3, 12), dt.date(2024, 3, 13)
    extra = [row(day, 8, 0, 111.0), row(day, 18, 30, 999.0), row(day, 20, 30, 888.0),
             row(nxt, 15, 59, 205.0)]
    tape, _ = build(tmp_path, {day: 200.0}, extra_rows=extra)
    assert tape.closes[day] == pytest.approx(200.0)
    assert tape.closes[nxt] == pytest.approx(205.0)


def test_a_session_with_its_last_print_hours_before_the_close_had_a_close(tmp_path):
    day = dt.date(2024, 3, 12)
    folder = tmp_path / "cache"
    write_tape(folder, "b" * 32, [row(day, 9, 30, 200.0), row(day, 12, 0, 201.0)])
    tape = read(folder, first=dt.date(2024, 3, 1),
                                         last=dt.date(2024, 3, 28))
    assert day not in tape.closes


def test_an_early_close_was_read_against_a_four_oclock_close(tmp_path):
    """2023-11-24 closed at 13:00. Its last print at 12:59 is its close."""
    day = dt.date(2023, 11, 24)
    assert session_for(day).is_early_close
    folder = tmp_path / "cache"
    write_tape(folder, "c" * 32, [row(day, 9, 30, 200.0), row(day, 12, 59, 201.5)])
    tape = read(folder, first=dt.date(2023, 11, 1),
                                         last=dt.date(2023, 11, 30))
    assert tape.closes[day] == pytest.approx(201.5)


def test_a_day_the_market_was_closed_gave_a_close(tmp_path):
    good_friday = dt.date(2024, 3, 29)
    assert session_for(good_friday) is None
    folder = tmp_path / "cache"
    write_tape(folder, "d" * 32, [row(good_friday, 15, 59, 200.0)])
    tape = read(folder, first=dt.date(2024, 3, 1),
                                         last=dt.date(2024, 3, 31))
    assert good_friday not in tape.closes


def test_two_tape_files_that_disagree_gave_a_close(tmp_path):
    day = dt.date(2024, 3, 12)
    folder = tmp_path / "cache"
    write_tape(folder, "e" * 32, day_rows(day, 200.0))
    write_tape(folder, "f" * 32, day_rows(day, 200.0))
    agreeing = read(folder, first=dt.date(2024, 3, 1),
                                             last=dt.date(2024, 3, 28))
    assert agreeing.closes[day] == pytest.approx(200.0) and agreeing.conflicts == frozenset()
    write_tape(folder, "f" * 32, day_rows(day, 201.0))
    clash = read(folder, first=dt.date(2024, 3, 1),
                                          last=dt.date(2024, 3, 28))
    assert day not in clash.closes and clash.conflicts == frozenset({day})


def test_no_tape_file_gave_an_empty_frame(tmp_path):
    (tmp_path / "cache").mkdir()
    with pytest.raises(prereg_frame.FrameError, match="no ohlcv-1m"):
        prereg_frame.read_tape_closes(tmp_path / "cache", first=dt.date(2024, 3, 1),
                                      last=dt.date(2024, 3, 28))
    with pytest.raises(prereg_frame.FrameError):
        prereg_frame.read_tape_closes(tmp_path / "missing", first=dt.date(2024, 3, 1),
                                      last=dt.date(2024, 3, 28))


def test_the_source_record_named_a_path_on_this_machine(tmp_path):
    day = dt.date(2024, 3, 12)
    tape, _ = build(tmp_path, {day: 200.0})
    (entry,) = tape.source
    assert set(entry) == {"name", "bytes", "sha256", "first", "last"}
    assert entry["sha256"] == hashlib.sha256(
        (tmp_path / "cache" / entry["name"]).read_bytes()).hexdigest()
    assert str(tmp_path) not in repr(tape.source)


# ============================================================================ the frame
def test_a_calendar_holiday_was_a_frame_session(tmp_path):
    _, frame = build(tmp_path, steady())
    days = [s.session for s in frame]
    assert days == sessions_between(dt.date(2024, 3, 1), dt.date(2024, 3, 28))
    assert dt.date(2024, 3, 29) not in days


def test_the_prior_twenty_sessions_volatility_was_not_the_one_ending_today(tmp_path):
    """The mistake: a session's own return in its own stratum. A wild close on a session changes
    the NEXT session's volatility and leaves its own alone."""
    closes = steady()
    day = dt.date(2024, 3, 12)
    expected = math.sqrt(252) * math.log(1.01)
    _, calm = build(tmp_path, closes)
    reading = {s.session: s.rv20 for s in calm}
    assert reading[day] == pytest.approx(expected, rel=1e-9)
    wild = dict(closes)
    wild[day] = closes[day] * 1.3
    _, shocked = build(tmp_path, wild)
    after = {s.session: s.rv20 for s in shocked}
    assert after[day] == pytest.approx(reading[day], rel=1e-12)
    nxt = sessions_between(day + dt.timedelta(days=1), dt.date(2024, 3, 28))[0]
    assert after[nxt] > reading[nxt] * 1.2


def test_the_volatility_window_was_off_by_one_session(tmp_path):
    """Twenty returns end at the previous close: a single large return 20 sessions back is in the
    window and one 21 sessions back is out."""
    closes = steady()
    day = dt.date(2024, 3, 12)
    order = sessions_between(dt.date(2023, 12, 1), day)
    i = order.index(day)
    bump_in, bump_out = order[i - 20], order[i - 21]
    base = math.sqrt(252) * math.log(1.01)
    for target, differs in ((bump_in, True), (bump_out, False)):
        wild = dict(closes)
        for later in order[order.index(target):]:
            wild[later] = closes[later] * 1.2                    # one return of ln(1.2) at target
        _, frame = build(tmp_path, wild)
        reading = {s.session: s.rv20 for s in frame}[day]
        assert (abs(reading - base) > 1e-6) is differs, (target, reading, base)


def test_a_session_with_a_missing_close_in_its_window_was_drawn(tmp_path):
    closes = steady()
    gap = dt.date(2024, 2, 20)
    del closes[gap]
    _, frame = build(tmp_path, closes)
    out = [s for s in frame if s.rv20 is None]
    assert out and all(s.exclusion == prereg.NO_VOLATILITY for s in out)
    window = sessions_between(gap, dt.date(2024, 3, 28))[1:22]
    assert {s.session for s in out} <= set(window)
    assert [s.session for s in frame if s.rv20 is not None and s.session in window[:20]] == []


def test_a_split_inside_the_window_was_read_as_volatility(tmp_path):
    closes = steady()
    split = dt.date(2024, 2, 20)
    for day in closes:
        if day >= split:
            closes[day] = closes[day] / 3.0
    _, frame = build(tmp_path, closes)
    hit = [s for s in frame if s.exclusion == prereg.SUSPECT_RETURN]
    assert hit and all(s.rv20 is None for s in hit)
    first_clean = next(s.session for s in frame
                       if s.exclusion is None and s.session > split)
    assert first_clean > sessions_between(split, dt.date(2024, 3, 28))[19]


def test_a_tape_conflict_day_was_drawn(tmp_path):
    day = dt.date(2024, 3, 12)
    closes = steady()
    folder = tmp_path / "cache"
    rows = [r for d, c in closes.items() for r in day_rows(d, c)]
    write_tape(folder, "1" * 32, rows)
    write_tape(folder, "2" * 32, day_rows(day, closes[day] + 1.0))
    tape = read(folder, first=dt.date(2024, 3, 1),
                                         last=dt.date(2024, 3, 28))
    frame = prereg_frame.build_frame(tape, first=dt.date(2024, 3, 1), last=dt.date(2024, 3, 28),
                                     exclusions={})
    out = [s for s in frame if s.rv20 is None]
    assert out, "a window holding a conflicted close has no volatility"
    assert {s.session for s in out} <= set(sessions_between(day, dt.date(2024, 3, 28))[1:22])


# ================================================================= what is not to be drawn
def test_the_two_header_only_days_and_the_seen_block_were_drawn():
    ex = prereg_frame.exclusions({}, {})
    for day in (dt.date(2024, 1, 16), dt.date(2024, 8, 5)):
        assert "header-only" in ex[day]
    seen = sessions_between(prereg.SEEN_FIRST, prereg.SEEN_LAST)
    assert len(seen) == 59                                        # the plan's 59 consecutive sessions
    assert all("seen data" in ex[day] for day in seen)
    assert dt.date(2026, 8, 21) not in ex and dt.date(2026, 11, 16) not in ex


def test_a_session_named_twice_lost_the_reason_it_was_first_given():
    held = {dt.date(2025, 5, 2): "held: bought quotes on disk"}
    studied = {dt.date(2025, 5, 2): "studied: x", dt.date(2025, 6, 2): "studied: y"}
    ex = prereg_frame.exclusions(held, studied)
    assert ex[dt.date(2025, 5, 2)] == "held: bought quotes on disk"
    assert ex[dt.date(2025, 6, 2)] == "studied: y"


def test_a_marked_session_still_got_its_reading_and_its_reason(tmp_path):
    day = dt.date(2024, 3, 12)
    _, frame = build(tmp_path, steady(), exclusions={day: "held: bought quotes on disk"})
    mine = next(s for s in frame if s.session == day)
    assert mine.exclusion == "held: bought quotes on disk" and mine.rv20 is not None


def test_a_held_session_was_left_out_of_the_cache_or_the_bar_files_listing(tmp_path, monkeypatch):
    """A week-long bought file holds each of its five sessions; the tape file holds none."""
    cache = tmp_path / "cache"
    cache.mkdir()
    bars = tmp_path / "data" / "bars"
    bars.mkdir(parents=True)
    (bars / "webull-2026-09-28.jsonl").write_text("{}")
    (bars / "readme.txt").write_text("not a session")
    def at(day, hh=14):                       # an instant on the day, in UTC
        return dt.datetime(day.year, day.month, day.day, hh, 31, tzinfo=dt.UTC)

    one_day = types.SimpleNamespace(schema="cbbo-1m", first_ts=at(dt.date(2025, 3, 10)),
                                    last_ts=at(dt.date(2025, 3, 10), 20),
                                    session_date=dt.date(2025, 3, 10))
    week = types.SimpleNamespace(schema="cbbo-1m", first_ts=at(dt.date(2025, 3, 17)),
                                 last_ts=at(dt.date(2025, 3, 21), 20),
                                 session_date=dt.date(2025, 3, 17))
    tape = types.SimpleNamespace(schema="ohlcv-1m", first_ts=at(dt.date(2025, 4, 1)),
                                 last_ts=at(dt.date(2025, 4, 30)),
                                 session_date=dt.date(2025, 4, 1))
    monkeypatch.setattr(opra_cache, "discover", lambda directory=None: [one_day, week, tape])
    held = prereg_frame.held_sessions(cache, tmp_path / "data")
    assert held == {dt.date(2025, 3, 10): prereg_frame.HELD_QUOTES,
                    **{dt.date(2025, 3, 17 + i): prereg_frame.HELD_QUOTES for i in range(5)},
                    dt.date(2026, 9, 28): prereg_frame.HELD_BARS}


def test_a_studied_list_with_a_bad_line_was_read_as_empty(tmp_path):
    path = tmp_path / "studied.txt"
    path.write_text("# sessions an earlier study opened\n2025-05-02 the condor study\n"
                    "\n2025-06-03\n")
    studied = prereg_frame.read_studied(path)
    assert studied == {dt.date(2025, 5, 2): "studied: the condor study",
                       dt.date(2025, 6, 3): "studied: listed in studied.txt"}
    path.write_text("2025-05-02\nnot a date\n")
    with pytest.raises(prereg_frame.FrameError, match="line 2"):
        prereg_frame.read_studied(path)
    assert prereg_frame.read_studied(None) == {}
    with pytest.raises(prereg_frame.FrameError, match="cannot be read"):
        prereg_frame.read_studied(tmp_path / "missing.txt")


def test_a_bought_list_session_was_held_out_of_the_next_draw(tmp_path, monkeypatch):
    """The sessions of the registered lists are on disk once bought: they are not held out of a
    second look, or the lists would change under it."""
    folder = tmp_path / "cache"
    write_tape(folder, "8" * 32, [r for d, c in steady().items() for r in day_rows(d, c)])
    mine, other = dt.date(2024, 3, 12), dt.date(2024, 3, 13)
    monkeypatch.setattr(prereg_frame, "held_sessions", lambda cache, data: {
        mine: prereg_frame.HELD_QUOTES, other: prereg_frame.HELD_QUOTES})
    frame, _ = prereg_frame.load_frame(folder, tmp_path / "data", None, registered={mine},
                                       accepted=fingerprints_in(folder))
    by_day = {s.session: s for s in frame}
    assert by_day[mine].exclusion is None and by_day[other].exclusion == prereg_frame.HELD_QUOTES


def test_the_loaded_window_was_not_april_2023_to_august_2026(tmp_path):
    """The loader returns the whole window, April 2023 to August 2026, one entry per session."""
    day = dt.date(2024, 3, 12)
    folder = tmp_path / "cache"
    rows = [r for d, c in steady().items() for r in day_rows(d, c)]
    write_tape(folder, "9" * 32, rows)
    frame, source = prereg_frame.load_frame(folder, tmp_path / "data", None,
                                            accepted=fingerprints_in(folder))
    assert frame[0].session == dt.date(2023, 4, 3) and frame[-1].session == dt.date(2026, 8, 31)
    assert [s.session for s in frame] == sessions_between(dt.date(2023, 4, 1),
                                                          dt.date(2026, 8, 31))
    mine = next(s for s in frame if s.session == day)
    assert mine.rv20 is not None and mine.exclusion is None
    assert next(s for s in frame if s.session == dt.date(2024, 1, 16)).exclusion
    assert next(s for s in frame if s.session == dt.date(2026, 8, 24)).exclusion
    assert source["tape_files"] and source["closes_read"] == len(steady())


# ============================================================ the symbol of the tape (F12)
def test_a_tape_file_of_another_symbol_was_read_as_tsla(tmp_path):
    """The tape has no symbol column and its instrument id is assigned afresh each day, so the symbol
    is known only from the vendor ledger's record of the request. A file of the same schema whose
    request fingerprint is not one of the two TSLA files is refused by name."""
    day = dt.date(2024, 3, 12)
    folder = tmp_path / "cache"
    write_tape(folder, "a" * 32, day_rows(day, 200.0))
    with pytest.raises(prereg_frame.FrameError, match=r"is not known to be TSLA's"):
        prereg_frame.read_tape_closes(folder, first=dt.date(2024, 3, 1), last=dt.date(2024, 3, 28))
    assert read(folder, first=dt.date(2024, 3, 1), last=dt.date(2024, 3, 28)).closes


def test_the_tape_files_accepted_as_tsla_are_the_two_the_ledger_names():
    assert sorted(prereg_frame.TSLA_TAPE_FINGERPRINTS) == [
        "261cf2c7710d171152a62b72759596be", "a929db2dd93cec593d157db580f32cf9"]
    assert all("TSLA" in why and "ohlcv-1m" in why
               for why in prereg_frame.TSLA_TAPE_FINGERPRINTS.values())


def test_a_tape_file_named_otherwise_was_accepted_as_a_cache_file(tmp_path):
    day = dt.date(2024, 3, 12)
    folder = tmp_path / "cache"
    folder.mkdir()
    (folder / "something.bin").write_text(HEADER + "\n" + "\n".join(day_rows(day, 200.0)) + "\n")
    with pytest.raises(prereg_frame.FrameError, match="not known to be TSLA's"):
        read(folder, first=dt.date(2024, 3, 1), last=dt.date(2024, 3, 28))


def test_a_tape_file_that_mixed_two_symbols_was_read_as_tsla(tmp_path):
    """Two instrument ids on one day: another symbol's rows are in the file."""
    day = dt.date(2024, 3, 12)
    folder = tmp_path / "cache"
    write_tape(folder, "b" * 32, [*day_rows(day, 200.0), row(day, 15, 58, 50.0, 3)])
    with pytest.raises(prereg_frame.FrameError, match="two instrument ids"):
        read(folder, first=dt.date(2024, 3, 1), last=dt.date(2024, 3, 28))


def test_a_row_outside_the_window_with_a_second_symbol_was_not_checked(tmp_path):
    """Every row of the file is checked, the window's or not."""
    old, day = dt.date(2019, 6, 3), dt.date(2024, 3, 12)
    folder = tmp_path / "cache"
    write_tape(folder, "c" * 32, [row(old, 10, 0, 5.0, 9), row(old, 10, 1, 5.0, 8),
                                  *day_rows(day, 200.0)])
    with pytest.raises(prereg_frame.FrameError, match="two instrument ids"):
        read(folder, first=dt.date(2024, 3, 1), last=dt.date(2024, 3, 28))


def test_a_new_instrument_id_each_day_was_a_second_symbol(tmp_path):
    """The older held file carries a different id on each day (one id a day): that is one symbol."""
    folder = tmp_path / "cache"
    rows = [r for i, d in enumerate(sessions_between(dt.date(2024, 3, 11), dt.date(2024, 3, 15)))
            for r in (row(d, 9, 30, 200.0, 7000 + i), row(d, 15, 59, 201.0, 7000 + i))]
    write_tape(folder, "d" * 32, rows)
    tape = read(folder, first=dt.date(2024, 3, 11), last=dt.date(2024, 3, 15))
    assert len(tape.closes) == 5


# ================================================== the sessions of rows 1 and 4 (F7, F8)
def test_the_recent_block_was_not_25_sessions():
    recent = prereg_frame.recent_block_sessions()
    assert recent == sessions_between(dt.date(2026, 10, 12), dt.date(2026, 11, 13))
    assert len(recent) == 25 and (
        dt.date(2026, 10, 12), dt.date(2026, 11, 13)) == (prereg.RECENT_FIRST, prereg.RECENT_LAST)


def test_a_list_of_sessions_for_row_4_was_read_without_its_lines(tmp_path):
    path = tmp_path / "row4.txt"
    path.write_text("# sessions row 4 may buy\n2026-11-17\n\n2026-11-16 degraded\n")
    assert prereg_frame.read_date_list(path, "the row 4 list") == [dt.date(2026, 11, 16),
                                                                    dt.date(2026, 11, 17)]
    path.write_text("")
    assert prereg_frame.read_date_list(path, "the row 4 list") == []            # empty is allowed
    path.write_text("2026-11-16\n2026-11-16\n")
    with pytest.raises(prereg_frame.FrameError, match="twice"):
        prereg_frame.read_date_list(path, "the row 4 list")
    path.write_text("2026-11-16\nsoon\n")
    with pytest.raises(prereg_frame.FrameError, match="line 2"):
        prereg_frame.read_date_list(path, "the row 4 list")
    with pytest.raises(prereg_frame.FrameError, match="the row 4 list"):
        prereg_frame.read_date_list(tmp_path / "missing.txt", "the row 4 list")


# ============================================ a studied session is in no list (Q10)
def _wide_tape(folder: Path) -> None:
    """A tape for the whole window with a volatility that varies by date (so every quartile has
    sessions): two prints a session, closes moving by up to 4 percent."""
    rows, price = [], 200.0
    for day in sessions_between(dt.date(2023, 1, 2), dt.date(2026, 8, 31)):
        digest = hashlib.sha256(f"move|{day.isoformat()}".encode()).digest()
        unit = int.from_bytes(digest[:4], "big") / 2**32
        price *= 1.0 + (unit - 0.5) * 0.08
        rows += day_rows(day, price)
    write_tape(folder, "7" * 32, rows)


def test_a_studied_session_was_drawn_into_a_list(tmp_path):
    """Through the loader and the draw: sessions named in the studied file are left out of every
    list, reserves included, and the frame says why."""
    folder = tmp_path / "cache"
    _wide_tape(folder)
    accepted = fingerprints_in(folder)
    frame, _ = prereg_frame.load_frame(folder, tmp_path / "data", None, accepted=accepted)
    base = prereg.build_content(frame, [], list_size=40)
    studied = set()
    for name in ("A", "B", "C", "C-singles"):
        studied |= set(prereg.list_sessions(base, name)[:6])
    studied |= set(prereg.list_members(base, "A", include_reserve=True))
    assert len(studied) > 30
    path = tmp_path / "studied.txt"
    path.write_text("# the condor study\n" + "\n".join(
        f"{d.isoformat()} the condor study" for d in sorted(studied)) + "\n")
    frame2, _ = prereg_frame.load_frame(folder, tmp_path / "data", path, accepted=accepted)
    marked = {s.session for s in frame2 if s.exclusion == "studied: the condor study"}
    assert marked == studied
    again = prereg.build_content(frame2, [], list_size=40)
    for name in ("A", "B", "C", "C-singles"):
        assert studied.isdisjoint(prereg.list_members(again, name, include_reserve=True)), name
    assert again["frame"]["excluded"]["studied: the condor study"] == len(studied)
