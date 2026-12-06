"""F15 (24 Nov 2026): the header chip said "drive up", and "up" was read as a direction.

THE MISTAKE. ``drive up +3.61%`` means only: TSLA's last closed bar is above TODAY's 09:30 open by 3.61%. The drive measures
from the official open on purpose (the overnight gap is already in the price at 09:30), so after a gap the chip stayed "up"
all day, even while the stock was flat or falling since the open, and it showed nothing of the gap. On 23 Nov 2026 the chip
read "drive up" on 230 of 230 recorded cycles, with TSLA +8.4% above Friday's close at the open and +12.3% at 10:00. The
operator read a direction off a level. The chip now says "above today's open +3.61% · vs previous close +12.30%", the
previous close comes from the stored final 1-minute bars of the previous session (the same source as the drive's own last
print; checked by comparing the open), and an unknown previous close is drawn "unknown", never +0.00%.

Every test is named after a way this could have been built wrong. No network; the bar files are built in ``tmp_path``.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import pathlib
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

import tbot.web.prior_close as pc
from tbot.market_calendar import ET
from tbot.research import eod_review
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import script_source

SRC = pathlib.Path(pc.__file__).resolve().parents[1]
FRIDAY = dt.date(2026, 11, 20)
MONDAY = dt.date(2026, 11, 23)
AT = dt.datetime(2026, 11, 23, 10, 0, 30, tzinfo=ET)


def _forget():
    with pc._LOCK:
        pc._CACHE.clear()


@pytest.fixture(autouse=True)
def _fresh_cache():
    _forget()
    yield
    _forget()


# ----------------------------------------------------------------------------------------------- bar files
def _bar_lines(day: dt.date, bars, *, final: bool = True, source: str = "webull", delay: float = 0.0):
    """``bars``: (HH:MM, open, close). A version line, and a final line naming its hash, for each."""
    out = []
    for hhmm, o, c in bars:
        h, m = (int(x) for x in hhmm.split(":"))
        ts = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=ET).isoformat()
        digest = f"hash{day.day}{h}{m}"
        base = {"symbol": "TSLA", "interval": "1m", "source": source, "endpoint": "api.webull.com",
                "delay_minutes": delay, "bar_ts": ts, "content_hash": digest}
        out.append(json.dumps({"kind": "version", **base, "o": o, "h": max(o, c), "l": min(o, c), "c": c,
                               "v": 1.0, "first_seen": ts}))
        if final:
            out.append(json.dumps({"kind": "final", **base, "final_at": ts, "confirmed_by": ts}))
    return out


def _write(folder, day: dt.date, bars, **kw):
    path = pathlib.Path(folder) / "bars" / f"webull-{day.isoformat()}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(_bar_lines(day, bars, **kw)) + "\n")
    return path


def _friday(folder, close=345.82):
    return _write(folder, FRIDAY, [("15:57", 345.40, 345.50), ("15:58", 345.50, 345.60), ("15:59", 345.60, close)])


def _monday(folder, open_=374.84):
    return _write(folder, MONDAY, [("09:30", open_, 377.0), ("09:31", 377.0, 378.0)])


def _fields(folder, *, at=AT, session_open=374.84, last=388.36):
    return pc.drive_prior_close_fields(str(folder), at, session_open, last)


# ----------------------------------------------------------------------------------------------- the route
def _reading(**kw):
    base = dict(at=AT, fires=True, in_window=True, direction="up", move=0.0361, session_open=374.84, last=388.36,
                bar_age_s=42.0, why="up 3.61% from the open")
    base.update(kw)
    return SimpleNamespace(**base)


def _served(reading, config):
    state = DashboardState(config=dict(config))
    state.opening_drive = reading
    client = TestClient(create_app(state))
    with freeze_time(AT + dt.timedelta(seconds=5)):
        return client.get("/api/opening_drive").json()


CFG = {"symbol": "TSLA", "cycle_seconds": 60, "opening_drive_first_entry_min": 1, "opening_drive_end_min": 46}


def test_the_chip_gave_no_previous_close_in_the_payload(tmp_path):
    """The route serves the previous close, the move against it and the label, from the stored bars of the previous session."""
    _friday(tmp_path)
    _monday(tmp_path)
    body = _served(_reading(), {**CFG, "data_dir": str(tmp_path)})
    assert body["prior_close"] == pytest.approx(345.82)
    assert body["prior_close_label"] == "last 1-minute bar of Fri 20 Nov, 15:59 ET"
    assert body["vs_prior_close"] == pytest.approx(388.36 / 345.82 - 1.0)
    assert body["prior_close_why"] is None
    assert body["move"] == 0.0361                       # the old keys are unchanged
    assert body["session_open"] == 374.84 and body["last"] == 388.36


def test_the_previous_close_read_the_real_home_when_no_data_dir_was_set(tmp_path, monkeypatch):
    """No ``data_dir`` in the configuration: unknown, and NO file is opened (the DATA-DIR rule). The real folder under the
    home directory is never the answer."""
    opened = []
    monkeypatch.setattr(pc, "_read_final_bars", lambda *a, **k: opened.append(a) or [])
    monkeypatch.setenv("HOME", str(tmp_path))
    body = _served(_reading(), dict(CFG))
    assert body["prior_close"] is None and body["vs_prior_close"] is None
    assert "no data folder" in body["prior_close_why"], body
    assert opened == [], "a file was opened with no data_dir configured"
    for bad in ("", "   ", None, 7):
        assert pc.prior_session_close(bad, MONDAY, 374.84).value is None
    assert opened == []


def test_an_unknown_previous_close_was_drawn_as_zero(tmp_path):
    """A missing file: ``prior_close`` and ``vs_prior_close`` are null with a reason; the page says "unknown"."""
    _monday(tmp_path)                                    # no Friday file
    body = _served(_reading(), {**CFG, "data_dir": str(tmp_path)})
    assert body["prior_close"] is None and body["vs_prior_close"] is None, body
    assert "20 Nov" in body["prior_close_why"] and "no final" in body["prior_close_why"], body["prior_close_why"]
    chip = _chip({**body, "window": {"label": "09:31-10:16 ET"}}, tmp_path)
    assert "vs previous close unknown" in chip["text"] and "+0.00%" not in chip["text"], chip
    assert "previous close unknown" in chip["title"] and "no final" in chip["title"], chip


def test_the_previous_close_came_from_another_source_than_the_last_print(tmp_path):
    """Today's stored 09:30 bar opened at 374.50 but the reading's open is 374.84: they are not the same series. The
    previous close is then not on the same scale, so it is unknown, with both numbers in the reason."""
    _friday(tmp_path)
    _monday(tmp_path, open_=374.50)
    got = _fields(tmp_path)
    assert got["prior_close"] is None and got["vs_prior_close"] is None, got
    assert "374.84" in got["prior_close_why"] and "374.50" in got["prior_close_why"], got
    _forget()
    _monday(tmp_path, open_=374.845)                     # within one cent: the same series
    assert _fields(tmp_path)["prior_close"] == pytest.approx(345.82)


def test_the_opening_bar_not_yet_final_was_taken_as_the_series_of_the_open(tmp_path):
    """The 09:30 bar becomes final about a minute and a half after the open. Until then there is nothing to check the
    series against: unknown, not a guess."""
    _friday(tmp_path)
    _write(tmp_path, MONDAY, [("09:30", 374.84, 377.0)], final=False)
    got = _fields(tmp_path)
    assert got["prior_close"] is None and "not stored as final yet" in got["prior_close_why"], got


@pytest.mark.parametrize("today, previous, last_bar", [
    (dt.date(2026, 11, 23), dt.date(2026, 11, 20), "15:59"),       # a Monday reads Friday, not Sunday
    (dt.date(2026, 11, 27), dt.date(2026, 11, 25), "15:59"),       # the day after Thanksgiving reads Wednesday
    (dt.date(2026, 11, 30), dt.date(2026, 11, 27), "12:59"),       # Monday after the 13:00 early close reads 12:59
])
def test_the_previous_close_was_taken_from_yesterday_not_the_previous_session(tmp_path, today, previous, last_bar):
    _write(tmp_path, previous, [("09:30", 100.0, 100.5), (last_bar, 101.0, 102.25)])
    _write(tmp_path, today, [("09:30", 110.0, 111.0)])
    got = pc.drive_prior_close_fields(str(tmp_path), dt.datetime(today.year, today.month, today.day, 10, 0, tzinfo=ET),
                                      110.0, 112.2)
    assert got["prior_close"] == pytest.approx(102.25), got
    assert got["prior_close_label"] == f"last 1-minute bar of {previous:%a %d %b}, {last_bar} ET", got
    assert got["vs_prior_close"] == pytest.approx(112.2 / 102.25 - 1.0)


def test_the_previous_close_was_read_from_a_bar_that_was_not_final(tmp_path):
    """The 15:59 bar has a ``version`` line and no ``final``: it is not used. The last FINAL bar is 15:58, which is not
    the last minute of the session, so the previous close is unknown (never the 15:58 close called "the close")."""
    path = _write(tmp_path, FRIDAY, [("15:58", 345.50, 345.60)])
    with open(path, "a") as handle:
        handle.write("\n".join(_bar_lines(FRIDAY, [("15:59", 345.60, 345.82)], final=False)) + "\n")
    _monday(tmp_path)
    got = _fields(tmp_path)
    assert got["prior_close"] is None, got
    assert "end at 15:58" in got["prior_close_why"] and "not at the close (15:59)" in got["prior_close_why"], got


def test_the_previous_close_was_taken_from_a_bar_before_the_close(tmp_path):
    """A bot that stopped at 15:30 left bars to 15:30. Its last bar is not the close."""
    _write(tmp_path, FRIDAY, [("15:29", 340.0, 340.5), ("15:30", 340.5, 341.0)])
    _monday(tmp_path)
    got = _fields(tmp_path)
    assert got["prior_close"] is None and "15:30" in got["prior_close_why"], got


def test_the_previous_close_mixed_two_sources(tmp_path):
    """One snapshot never mixes sources: a file holding two tiers is unknown, not a guess at one of them."""
    path = _friday(tmp_path)
    with open(path, "a") as handle:
        handle.write("\n".join(_bar_lines(FRIDAY, [("15:59", 345.60, 349.0)], source="stockanalysis")) + "\n")
    _monday(tmp_path)
    got = _fields(tmp_path)
    assert got["prior_close"] is None and "mix" in got["prior_close_why"], got


def test_a_torn_bar_line_stopped_the_previous_close(tmp_path):
    """A cut write (a torn line) is skipped, not guessed at, and never raises."""
    path = _friday(tmp_path)
    with open(path, "a") as handle:
        handle.write('{"kind":"version","symbol":"TSLA","interval":"1m","bar_ts":"2026-11-20T15:5')
    _monday(tmp_path)
    assert _fields(tmp_path)["prior_close"] == pytest.approx(345.82)


def test_the_previous_close_used_the_utc_date_in_the_evening(tmp_path):
    """A reading stamped 21:00 ET on Monday 23 Nov is 02:00 UTC on Tuesday 24 Nov. Its session is Monday's, so its previous
    close is Friday's, not Monday's (section 1: the market's date is Eastern)."""
    _friday(tmp_path)
    _monday(tmp_path)
    late = dt.datetime(2026, 11, 24, 2, 0, 0, tzinfo=dt.UTC)             # 21:00 ET on the 23rd
    got = _fields(tmp_path, at=late)
    assert got["prior_close"] == pytest.approx(345.82) and "Fri 20 Nov" in got["prior_close_label"], got


def test_a_naive_reading_time_was_guessed_into_a_zone(tmp_path):
    _friday(tmp_path)
    _monday(tmp_path)
    got = _fields(tmp_path, at=dt.datetime(2026, 11, 23, 10, 0, 30))
    assert got["prior_close"] is None and "timezone-aware" in got["prior_close_why"], got


@pytest.mark.parametrize("session_open", [None, 0, -1.0, float("nan"), "374.84", True])
def test_a_reading_with_no_open_read_the_files(tmp_path, session_open, monkeypatch):
    """No opening price in the reading: unknown at once, and no file is read."""
    monkeypatch.setattr(pc, "_read_final_bars", lambda *a, **k: pytest.fail("a file was read for a reading with no open"))
    got = _fields(tmp_path, session_open=session_open)
    assert got["prior_close"] is None and "no opening price" in got["prior_close_why"], got


def test_the_previous_close_file_was_read_on_every_poll(tmp_path, monkeypatch):
    """A good answer is read once for the session date. A miss is kept 60 s (a late file is then picked up) and not read at
    every poll."""
    _friday(tmp_path)
    _monday(tmp_path)
    reads = []
    real = pc._read_final_bars
    monkeypatch.setattr(pc, "_read_final_bars", lambda *a, **k: reads.append(a[0].name) or real(*a, **k))
    for _ in range(5):
        assert _fields(tmp_path)["prior_close"] == pytest.approx(345.82)
    assert len(reads) == 2, reads                                    # today's file and the previous session's, once
    # a miss: no Friday file in a second folder
    other = tmp_path / "other"
    _monday(other)
    reads.clear()
    now = [1000.0]
    for _ in range(5):
        assert pc.prior_session_close(str(other), MONDAY, 374.84, clock=lambda: now[0]).value is None
    assert len(reads) == 2, reads
    now[0] += pc.FAILURE_CACHE_S - 1
    pc.prior_session_close(str(other), MONDAY, 374.84, clock=lambda: now[0])
    assert len(reads) == 2, "a miss was read again inside its 60 s"
    _friday(other)                                                   # the late file arrives
    now[0] += 2
    assert pc.prior_session_close(str(other), MONDAY, 374.84, clock=lambda: now[0]).value == pytest.approx(345.82)
    assert len(reads) == 4, reads


def test_the_previous_close_reader_raised_in_a_panel(tmp_path, monkeypatch):
    """A panel never raises: a reader that fails gives an unknown answer with a reason, and the route still answers."""
    def boom(*a, **k):
        raise RuntimeError("disk")
    monkeypatch.setattr(pc, "_read_final_bars", boom)
    _friday(tmp_path)
    _monday(tmp_path)
    body = _served(_reading(), {**CFG, "data_dir": str(tmp_path)})
    assert body["prior_close"] is None and "could not be read" in body["prior_close_why"], body
    assert body["available"] is True


def test_the_reader_disagreed_with_the_review_on_the_same_file(tmp_path):
    """The reader is a copy of ``eod_review.load_final_bars`` (no module of ``tbot.web`` may import the review). Run both on
    one file with a later version, an unmatched final, a torn line and a bar outside the session: the bars must agree."""
    path = _friday(tmp_path)
    with open(path, "a") as handle:
        handle.write("\n".join(_bar_lines(FRIDAY, [("15:59", 345.60, 345.99)])) + "\n")     # a later version + final
        handle.write(json.dumps({"kind": "final", "symbol": "TSLA", "interval": "1m", "source": "webull",
                                 "delay_minutes": 0.0, "bar_ts": dt.datetime(2026, 11, 20, 15, 56, tzinfo=ET).isoformat(),
                                 "content_hash": "no-such-version"}) + "\n")
        handle.write(_bar_lines(FRIDAY, [("04:00", 1.0, 1.0)])[0] + "\n")
        handle.write("{torn\n")
    from tbot.market_calendar import session_for
    session = session_for(FRIDAY)
    mine = pc._read_final_bars(path, session)
    theirs = eod_review.load_final_bars(path, session=session)
    assert [(b.ts, b.o, b.c) for b in mine] == [(b.ts, b.o, b.c) for b in theirs.bars]
    assert mine[-1].c == pytest.approx(345.99)
    # the same refusal on mixed tiers
    with open(path, "a") as handle:
        handle.write("\n".join(_bar_lines(FRIDAY, [("15:50", 1.0, 1.0)], delay=15.0)) + "\n")
    with pytest.raises(pc._MixedSources):
        pc._read_final_bars(path, session)
    with pytest.raises(eod_review.MixedBarSources):
        eod_review.load_final_bars(path, session=session)


def test_the_web_layer_imported_the_review():
    """No module under ``tbot.web`` may import the end-of-day review (``test_eod_review_cannot_reach_the_live_desk``: the
    dashboard is read-only and a parquet read takes seconds). The brief for this item said ``trades_view`` already does; it
    does not. This module keeps its own reader and this test keeps it that way."""
    tree = ast.parse((SRC / "web" / "prior_close.py").read_text())
    for node in ast.walk(tree):
        names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                 else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
        for name in names:
            assert "eod_review" not in name and "big_moves" not in name, f"prior_close imports {name}"


# ----------------------------------------------------------------------------------------------- the page
def _chip(payload, tmp_path):
    return run_page(f"""
      renderDrive({js(payload)});
      const el = __els['c-drive'];
      __out = {{text: el.textContent, cls: el.className, title: el.title}};
    """, tmp_path=tmp_path)


def _payload(**kw):
    base = {"available": True, "fires": True, "in_window": True, "direction": "up", "move": 0.0361, "bar_age_s": 42.0,
            "age_s": 8.0, "stale": False, "stale_why": "", "market_closed": False, "why": "up 3.61% from the open",
            "window": {"label": "09:31-10:16 ET"}, "session_open": 374.84, "last": 388.36, "prior_close": 345.82,
            "prior_close_label": "last 1-minute bar of Fri 20 Nov, 15:59 ET", "vs_prior_close": 0.1230,
            "prior_close_why": None}
    base.update(kw)
    return base


def test_the_chip_said_drive_up_and_was_read_as_a_direction(tmp_path):
    """No "drive up" and no "drive down" anywhere in the page, and a fire says what it measures."""
    source = script_source()
    for banned in ("drive up", "drive down", "drive ${d.direction}"):
        assert banned not in source, banned
    chip = _chip(_payload(), tmp_path)
    assert chip["text"] == "drive fires · above today's open +3.61% · vs previous close +12.30%", chip
    assert "live" in chip["cls"].split()
    down = _chip(_payload(direction="down", move=-0.0042, vs_prior_close=0.0821), tmp_path)
    assert down["text"] == "drive fires · below today's open -0.42% · vs previous close +8.21%", down
    for text in (chip["text"], down["text"]):
        assert "drive up" not in text and "drive down" not in text


def test_the_chip_gave_no_previous_close(tmp_path):
    """In the window and not firing: the same two figures, after "drive: no"."""
    chip = _chip(_payload(fires=False, move=0.0005, vs_prior_close=0.0845), tmp_path)
    assert chip["text"] == "drive: no · above today's open +0.05% · vs previous close +8.45%", chip
    assert "live" not in chip["cls"].split()
    assert "previous close $345.82 (last 1-minute bar of Fri 20 Nov, 15:59 ET)" in chip["title"], chip
    assert "09:31-10:16 ET" in chip["title"] and "bar 42s old" in chip["title"]


def test_the_chip_said_above_the_open_for_a_move_of_exactly_zero(tmp_path):
    chip = _chip(_payload(fires=False, move=0.0, vs_prior_close=0.0840), tmp_path)
    assert chip["text"] == "drive: no · at today's open 0.00% · vs previous close +8.40%", chip
    assert "above" not in chip["text"] and "below" not in chip["text"]


def test_a_previous_close_below_the_last_price_drew_no_plus_sign_for_a_loss(tmp_path):
    """A stock below the previous close: the sign is the server's number's, never a typed "+"."""
    chip = _chip(_payload(vs_prior_close=-0.0125, move=0.0010), tmp_path)
    assert "vs previous close -1.25%" in chip["text"] and "+-" not in chip["text"], chip


@pytest.mark.parametrize("missing", [None, "absent", float("nan"), "0.12", True])
def test_an_unknown_previous_close_was_drawn_as_zero_on_the_page(tmp_path, missing):
    """A null, a missing key or a value that is not a number is "unknown", never +0.00%."""
    payload = _payload(prior_close=None, prior_close_label=None, prior_close_why="no final 1-minute bars stored for Fri 20 Nov")
    if missing == "absent":
        del payload["vs_prior_close"]
    else:
        payload["vs_prior_close"] = missing
    chip = _chip(payload, tmp_path)
    if missing is True:                    # a boolean is not a number either
        assert "vs previous close unknown" in chip["text"], chip
    assert "vs previous close unknown" in chip["text"] and "0.00%" not in chip["text"].split("·")[-1], chip
    assert "previous close unknown: no final 1-minute bars stored for Fri 20 Nov" in chip["title"], chip


def test_the_previous_close_was_computed_in_the_page(tmp_path):
    """The page divides nothing: it draws ``vs_prior_close`` as served, even when it disagrees with last / prior_close."""
    chip = _chip(_payload(last=400.0, prior_close=300.0, vs_prior_close=0.05), tmp_path)
    assert "vs previous close +5.00%" in chip["text"], chip


def test_a_stale_or_closed_chip_drew_the_new_numbers(tmp_path):
    """Stale, outside the window, closed and unavailable keep their old words and show no move and no previous close."""
    stale = _chip(_payload(stale=True, age_s=312.0, stale_why="the proposer was not reached"), tmp_path)
    assert stale["text"] == "drive: stale 312s" and "warn" in stale["cls"].split(), stale
    closed = _chip(_payload(market_closed=True, move=0.0361, in_window=False), tmp_path)
    assert closed["text"] == "drive: outside window", closed
    outside = _chip(_payload(in_window=False, fires=False, move=None, last=None, vs_prior_close=None), tmp_path)
    assert outside["text"] == "drive: outside window", outside
    gone = _chip({"available": False, "why": "no reading yet this session", "window": {"label": "09:31-10:16 ET"}}, tmp_path)
    assert gone["text"] == "drive —", gone
    for chip in (stale, closed, outside, gone):
        assert "above today's open" not in chip["text"] and "previous close" not in chip["text"], chip


def test_the_chip_with_no_move_said_a_previous_close(tmp_path):
    """A fire with no move number (the field absent) draws no figures at all: neither "unknown" nor a number."""
    chip = _chip(_payload(move=None, vs_prior_close=None), tmp_path)
    assert chip["text"] == "drive fires", chip


def test_the_chip_title_drew_a_served_string_as_markup(tmp_path):
    """The label and the reason are server strings: drawn through ``esc()``, never as markup."""
    hostile = "<img src=x onerror=window.__pwned=1>"
    chip = _chip(_payload(prior_close_label=hostile, prior_close_why=hostile), tmp_path)
    assert "<img" not in chip["title"] and "&lt;img" in chip["title"], chip
    chip = _chip(_payload(prior_close=None, prior_close_label=hostile, vs_prior_close=None, prior_close_why=hostile), tmp_path)
    assert "<img" not in chip["title"] and "&lt;img" in chip["title"], chip


def test_the_new_payload_keys_had_no_reader_in_the_page():
    """Every key the route now serves for the chip is read by the page's ``renderDrive``."""
    source = script_source()
    body = source[source.index("function renderDrive(d)"):source.index("function freshSummary")]
    for key in ("prior_close", "prior_close_label", "vs_prior_close", "prior_close_why"):
        assert f"d.{key}" in body, f"renderDrive does not read {key}"
    keys = {"prior_close", "prior_close_label", "vs_prior_close", "prior_close_why"}
    state = DashboardState(config=dict(CFG))
    state.opening_drive = _reading()
    served = TestClient(create_app(state)).get("/api/opening_drive").json()
    assert keys <= set(served), set(served)


def test_the_page_gained_a_control_a_request_or_a_form():
    """Display only: a text change inside one function. The page-lock counts are those of the base."""
    source = script_source()
    body = source[source.index("function renderDrive(d)"):source.index("function freshSummary")]
    for banned in ("fetch(", "addEventListener(", "method:", "body:", "<button", "<form", "<input", "innerHTML"):
        assert banned not in body, banned
