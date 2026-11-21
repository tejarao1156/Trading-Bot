"""PD-2 (pump-and-dump study of 19 Nov 2026, section 5; plan section 3): a shadow record of big fast moves. Record only.

After a 3-sigma 5-minute move or a 5% move in 30 minutes TSLA partly reversed (post hoc, one regime). The study built
nothing on it: the family is dead until a new data tier, and PD-3 / PD-4 need the operator's word. PD-2 only writes the
moves down once a day after the close, from the stored 1-minute tape, with the next 30 minutes and what ``long_term``
did, so a later decision rests on a growing sample. Every test is named after the mistake it prevents."""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from tbot.market_calendar import ET, session_for
from tbot.research import big_moves as bm
from tbot.research import eod_review as er
from tbot.storage import big_moves as store
from tbot.storage.db import connect, migrate
from tests.eod_review_fixture import AFTER_CLOSE, make_ledger, seed

DAY = dt.date(2026, 11, 18)
SESSION = session_for(DAY)
OPEN = SESSION.open


def _closes(day: dt.date, path: list[float], *, start_minute: int = 0) -> list[tuple[dt.datetime, float]]:
    """One close a minute from the open, following ``path`` (one price per minute, extended flat)."""
    base = session_for(day).open
    return [(base + dt.timedelta(minutes=start_minute + i), p) for i, p in enumerate(path)]


def _noise(n: int, *, step: float = 0.0004, start: float = 400.0) -> list[float]:
    """A deterministic zig-zag with a known 1-minute return size (about ``step``): no trend, no big move."""
    out, price = [], start
    for i in range(n):
        price *= math.exp(step if i % 2 else -step)
        out.append(price)
    return out


def _write_tape(path: Path, closes, *, source: str = "webull", extra_tier: bool = False) -> None:
    lines = []
    for i, (when, close) in enumerate(closes):
        digest = f"h{i:05d}"
        stamp = when.isoformat()
        lines.append(json.dumps({"kind": "version", "symbol": "TSLA", "interval": "1m", "source": source,
                                 "delay_minutes": 0.0, "bar_ts": stamp, "o": close, "h": close, "l": close, "c": close,
                                 "v": 1.0, "content_hash": digest, "first_seen": stamp}))
        lines.append(json.dumps({"kind": "final", "symbol": "TSLA", "interval": "1m", "source": source,
                                 "delay_minutes": 0.0, "bar_ts": stamp, "content_hash": digest, "final_at": stamp}))
    if extra_tier:
        lines.append(json.dumps({"kind": "final", "symbol": "TSLA", "interval": "1m", "source": source,
                                 "delay_minutes": 15.0, "bar_ts": closes[0][0].isoformat(), "content_hash": "x"}))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _prior_sessions(folder: Path, day: dt.date, *, count: int = 5, step: float = 0.0004) -> None:
    cursor, made = day, 0
    while made < count:
        cursor -= dt.timedelta(days=1)
        if session_for(cursor) is None:
            continue
        _write_tape(folder / f"webull-{cursor.isoformat()}.jsonl", _closes(cursor, _noise(390, step=step)))
        made += 1


# ------------------------------------------------------------------------------------------ the scale
def test_the_one_minute_scale_was_read_from_the_noise_and_bridged_a_hole():
    quiet = _closes(DAY, _noise(390))
    scale = bm.minute_scale([quiet])
    assert scale is not None and scale == pytest.approx(0.0004, rel=0.05)
    holey = [c for i, c in enumerate(quiet) if i % 2 == 0]                   # every other minute missing: no 1-minute pair
    assert bm.minute_scale([holey]) is None, "a two-minute return was read as a one-minute return"


def test_too_little_history_gave_a_scale_instead_of_unknown():
    assert bm.minute_scale([]) is None
    assert bm.minute_scale([_closes(DAY, _noise(100))]) is None
    assert bm.minute_scale([_closes(DAY, _noise(bm.MIN_PRIOR_RETURNS - 1))]) is None
    assert bm.minute_scale([_closes(DAY, _noise(bm.MIN_PRIOR_RETURNS + 1))]) is not None


# ------------------------------------------------------------------------------------------ the detector
def _jump(path: list[float], at: int, minutes: int, pct: float) -> list[float]:
    """``path`` with a straight-line move of ``pct`` percent over ``minutes`` minutes ending at index ``at``, then held."""
    out = list(path)
    start = out[at - minutes]
    for k in range(minutes):
        out[at - minutes + 1 + k] = start * (1.0 + pct / 100.0 * (k + 1) / minutes)
    for j in range(at + 1, len(out)):
        out[j] = out[at]
    return out


def test_a_big_fast_move_left_no_record():
    scale = 0.0004
    path = _jump(_noise(390), at=200, minutes=25, pct=6.0)
    moves = bm.detect(_closes(DAY, path), scale=scale)
    pct30 = [m for m in moves if m.trigger == "pct30m"]
    assert len(pct30) == 1 and pct30[0].direction == "up" and pct30[0].move_pct >= 5.0, moves
    assert pct30[0].sigma_mult is None, "a pct30m move carries no sigma multiple"
    assert pct30[0].spot_at_trigger == dict(_closes(DAY, path))[pct30[0].triggered_at]
    sigma = [m for m in moves if m.trigger == "sigma5m"]
    assert sigma and sigma[0].sigma_mult >= bm.SIGMA_MULT and sigma[0].direction == "up", moves
    first = min(moves, key=lambda m: m.triggered_at)
    assert first.triggered_at - first.started_at in (dt.timedelta(minutes=5), dt.timedelta(minutes=30))


def test_a_flat_day_recorded_a_move():
    assert bm.detect(_closes(DAY, _noise(390)), scale=0.0004) == []


def test_a_down_move_was_recorded_as_up():
    moves = bm.detect(_closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=-6.0)), scale=0.0004)
    assert moves and all(m.direction == "down" and m.move_pct < 0 for m in moves)


def test_one_move_was_recorded_once_per_minute_it_stayed_over_the_line():
    """A move that keeps growing crosses the line on several consecutive minutes. It is one episode: the first
    crossing owns the next 30 minutes (overlapping windows are not independent observations)."""
    moves = bm.detect(_closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=9.0)), scale=0.0004)
    assert len([m for m in moves if m.trigger == "pct30m"]) == 1
    assert len([m for m in moves if m.trigger == "sigma5m"]) == 1


def test_a_second_move_after_the_first_episode_was_swallowed():
    path = _jump(_noise(390), at=100, minutes=10, pct=5.5)
    path = _jump(path, at=250, minutes=10, pct=-5.5)
    moves = bm.detect(_closes(DAY, path), scale=0.0004)
    assert [m.direction for m in moves if m.trigger == "pct30m"] == ["up", "down"], moves


def test_the_sigma_trigger_fired_with_an_unknown_scale():
    """Unknown is not zero: no scale, no sigma5m move (a scale of 0 would make every wobble a 3-sigma move)."""
    moves = bm.detect(_closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)), scale=None)
    assert moves and {m.trigger for m in moves} == {"pct30m"}


def test_a_move_just_under_the_lines_was_recorded():
    pct_under = bm.detect(_closes(DAY, _jump(_noise(390, step=0.0001), at=200, minutes=25, pct=4.9)), scale=0.0004)
    assert [m for m in pct_under if m.trigger == "pct30m"] == []
    sigma5 = 0.0004 * math.sqrt(5)
    edge = 3.0 * sigma5
    just_under = _jump(_noise(390, step=0.00001), at=200, minutes=5, pct=100.0 * (math.exp(edge * 0.98) - 1.0))
    assert [m for m in bm.detect(_closes(DAY, just_under), scale=0.0004) if m.trigger == "sigma5m"] == []
    just_over = _jump(_noise(390, step=0.00001), at=200, minutes=5, pct=100.0 * (math.exp(edge * 1.05) - 1.0))
    assert [m for m in bm.detect(_closes(DAY, just_over), scale=0.0004) if m.trigger == "sigma5m"]


def test_the_close_30_minutes_later_was_taken_from_the_wrong_minute_or_invented():
    path = _jump(_noise(390), at=100, minutes=25, pct=6.0)
    moves = bm.detect(_closes(DAY, path), scale=0.0004)
    m = next(m for m in moves if m.trigger == "pct30m")
    after_at = m.triggered_at + dt.timedelta(minutes=30)
    assert m.spot_plus_30m_at == after_at
    assert m.spot_plus_30m == dict(_closes(DAY, path))[after_at]
    # a move 20 minutes before the close has no bar 30 minutes later: NULL, never the last close
    late = _jump(_noise(390), at=375, minutes=25, pct=6.0)
    last = next(m for m in bm.detect(_closes(DAY, late), scale=0.0004) if m.trigger == "pct30m")
    assert last.spot_plus_30m is None and last.spot_plus_30m_at is None
    # a hole at that minute: NULL as well
    holey = [c for c in _closes(DAY, path) if c[0] != after_at]
    assert next(m for m in bm.detect(holey, scale=0.0004) if m.trigger == "pct30m").spot_plus_30m is None


def test_a_window_with_a_hole_at_its_start_was_measured_from_another_bar():
    path = _jump(_noise(390), at=200, minutes=25, pct=6.0)
    closes = _closes(DAY, path)
    without = [c for c in closes if c[0] != closes[200 - 30][0]]
    moves = bm.detect(without, scale=0.0004)
    assert all(not (m.trigger == "pct30m" and m.started_at == closes[200 - 30][0]) for m in moves)


# ------------------------------------------------------------------------------------------ the quality label
def test_a_move_inside_a_degraded_session_was_recorded_as_a_market_event():
    move = bm.detect(_closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)), scale=0.0004)[0]
    times = [t for t, _ in _closes(DAY, _noise(390))]
    inside = SimpleNamespace(start=move.triggered_at - dt.timedelta(minutes=3), end=move.triggered_at + dt.timedelta(minutes=2))
    after = SimpleNamespace(start=move.triggered_at + dt.timedelta(minutes=20), end=move.triggered_at + dt.timedelta(minutes=40))
    far = SimpleNamespace(start=move.triggered_at + dt.timedelta(minutes=60), end=move.triggered_at + dt.timedelta(minutes=90))
    assert bm.quality_of(move, [inside], times) == "degraded"
    assert bm.quality_of(move, [after], times) == "degraded", "the next 30 minutes are part of what is recorded"
    assert bm.quality_of(move, [far], times) == "clean"
    assert bm.quality_of(move, [], times) == "clean"
    assert bm.quality_of(move, None, times) == "unknown", "windows that could not be read are not 'no window'"
    holey = [t for t in times if not (move.triggered_at - dt.timedelta(minutes=2) <= t <= move.triggered_at)]
    assert bm.quality_of(move, [], holey) == "degraded", "a tape with holes in the window is not clean"


def test_a_move_late_in_the_day_was_called_degraded_for_the_bars_the_session_does_not_have():
    """A move 10 minutes before the close has no bar 30 minutes later because the market is shut, not because the tape has
    holes: it is clean on a full tape and degraded only for minutes missing INSIDE the session."""
    late = _jump(_noise(390), at=375, minutes=25, pct=6.0)
    closes = _closes(DAY, late)
    move = next(m for m in bm.detect(closes, scale=0.0004) if m.trigger == "pct30m")
    times = [t for t, _ in closes]
    assert move.triggered_at + dt.timedelta(minutes=30) > SESSION.close
    assert bm.quality_of(move, [], times) == "clean"
    holey = [t for t in times if not (move.triggered_at - dt.timedelta(minutes=4) <= t <= move.triggered_at - dt.timedelta(minutes=1))]
    assert bm.quality_of(move, [], holey) == "degraded"


# ------------------------------------------------------------------------------------------ what long_term did
def _trip(occ: str, opened: dt.datetime, closed: dt.datetime, strategy: str = "long_term"):
    return SimpleNamespace(occ_symbol=occ, opened_at=opened, closed_at=closed, why_bought={"strategy": strategy})


def test_what_long_term_did_was_read_from_another_strategys_lot_or_called_nothing_when_unread():
    move = bm.detect(_closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)), scale=0.0004)[0]
    t = move.triggered_at
    trips = [_trip("TSLA261218P00330000", t + dt.timedelta(minutes=4), t + dt.timedelta(minutes=50)),
             _trip("TSLA261218C00400000", t - dt.timedelta(minutes=40), t + dt.timedelta(minutes=10)),
             _trip("TSLA261218C00410000", t - dt.timedelta(minutes=90), t + dt.timedelta(minutes=90)),
             _trip("TSLA261218C00420000", t + dt.timedelta(minutes=5), t + dt.timedelta(minutes=6), strategy="opening_drive")]
    text = bm.long_term_action(trips, move)
    direction_word = "with" if move.direction == "up" else "against"
    assert "opened a put at" in text and f"{'against' if move.direction == 'up' else 'with'} the move" in text, text
    assert "closed a call at" in text and "held a call through" in text and direction_word in text, text
    assert "opening_drive" not in text and text.count("opened") == 1, text
    twice = bm.long_term_action([trips[2], _trip("TSLA261218C00415000", t - dt.timedelta(minutes=80), t + dt.timedelta(minutes=80))], move)
    assert twice.count("held a call through") == 1 and "x2" in twice, "two lots held through were said as one, or said twice"
    assert bm.long_term_action([], move) == "no long_term lot opened, closed or held in the window"
    assert bm.long_term_action(None, move) is None, "an unreadable ledger is unknown, not 'did nothing'"


# ------------------------------------------------------------------------------------------ the loader
def test_the_loader_took_a_final_bar_that_named_no_version_or_mixed_tiers(tmp_path):
    closes = _closes(DAY, _noise(20))
    path = tmp_path / "t.jsonl"
    _write_tape(path, closes)
    tape = bm.load_final_closes(path, session=SESSION)
    assert [c for _, c in tape.closes] == [c for _, c in closes] and tape.source == "webull" and tape.unmatched == 0
    with path.open("a") as handle:      # a final naming a version that is not there
        handle.write(json.dumps({"kind": "final", "symbol": "TSLA", "interval": "1m", "source": "webull",
                                 "delay_minutes": 0.0, "bar_ts": (OPEN + dt.timedelta(minutes=99)).isoformat(),
                                 "content_hash": "nope"}) + "\n")
    assert bm.load_final_closes(path, session=SESSION).unmatched == 1
    mixed = tmp_path / "m.jsonl"
    _write_tape(mixed, closes, extra_tier=True)
    with pytest.raises(bm.MixedTapeSources):
        bm.load_final_closes(mixed, session=SESSION)
    assert bm.load_final_closes(tmp_path / "missing.jsonl", session=SESSION).closes == ()


def test_the_bots_tape_reader_and_the_reviews_read_one_file_two_ways(tmp_path):
    """The bot may not import the review, so the reader is written twice: they must agree on a real-shaped file,
    including a bar re-sent with a different hash (the LAST final wins) and a bar outside the session."""
    path = tmp_path / "t.jsonl"
    closes = _closes(DAY, _noise(30))
    _write_tape(path, closes)
    first = closes[3][0].isoformat()
    with path.open("a") as handle:
        handle.write(json.dumps({"kind": "version", "symbol": "TSLA", "interval": "1m", "source": "webull",
                                 "delay_minutes": 0.0, "bar_ts": first, "o": 1, "h": 1, "l": 1, "c": 123.0,
                                 "content_hash": "late"}) + "\n")
        handle.write(json.dumps({"kind": "final", "symbol": "TSLA", "interval": "1m", "source": "webull",
                                 "delay_minutes": 0.0, "bar_ts": first, "content_hash": "late"}) + "\n")
        out_of_session = (SESSION.close + dt.timedelta(minutes=5)).isoformat()
        handle.write(json.dumps({"kind": "version", "symbol": "TSLA", "interval": "1m", "source": "webull",
                                 "delay_minutes": 0.0, "bar_ts": out_of_session, "o": 1, "h": 1, "l": 1, "c": 5.0,
                                 "content_hash": "z"}) + "\n")
        handle.write(json.dumps({"kind": "final", "symbol": "TSLA", "interval": "1m", "source": "webull",
                                 "delay_minutes": 0.0, "bar_ts": out_of_session, "content_hash": "z"}) + "\n")
    mine = bm.load_final_closes(path, session=SESSION)
    theirs = er.load_final_bars(path, session=SESSION)
    assert [(t, c) for t, c in mine.closes] == [(b.ts, b.c) for b in theirs.bars]
    assert (mine.source, mine.unmatched) == (theirs.source, theirs.unmatched)
    assert dict(mine.closes)[closes[3][0]] == 123.0


# ------------------------------------------------------------------------------------------ the pass
@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    return c


def _day_with_a_move(tmp_path):
    folder = tmp_path / "bars"
    folder.mkdir()
    _prior_sessions(folder, DAY)
    path = _jump(_noise(390), at=200, minutes=25, pct=6.0)
    _write_tape(folder / f"webull-{DAY.isoformat()}.jsonl", _closes(DAY, path))
    return folder, path


def test_a_big_fast_move_in_the_stored_tape_was_not_written_to_the_ledger(tmp_path, conn):
    folder, _path = _day_with_a_move(tmp_path)
    written, note = bm.run_day(conn, folder, DAY, windows=[], trips=[])
    rows = store.load_day(conn, DAY)
    assert written == len(rows) >= 2 and "big move" in note, (written, note)
    by_trigger = {r.trigger: r for r in rows}
    assert set(by_trigger) == {"sigma5m", "pct30m"}
    for row in rows:
        assert row.quality == "clean" and row.tape_source == "webull" and row.direction == "up"
        assert row.long_term_action == "no long_term lot opened, closed or held in the window"
        assert row.spot_plus_30m is not None and row.spot_plus_30m_at == row.triggered_at + dt.timedelta(minutes=30)
    assert by_trigger["sigma5m"].sigma_mult >= 3.0 and by_trigger["pct30m"].sigma_mult is None


def test_a_rerun_of_the_day_wrote_the_moves_twice(tmp_path, conn):
    folder, _path = _day_with_a_move(tmp_path)
    first, _note = bm.run_day(conn, folder, DAY, windows=[], trips=[])
    second, _note = bm.run_day(conn, folder, DAY, windows=[], trips=[])
    assert first >= 2 and second == 0 and len(store.load_day(conn, DAY)) == first


def test_a_later_run_overwrote_a_known_figure_but_filled_a_missing_one(conn):
    row = store.BigMoveRow(day=DAY, trigger="pct30m", started_at=OPEN, triggered_at=OPEN + dt.timedelta(minutes=30),
                           direction="up", move_pct=5.2, sigma_mult=None, spot_at_trigger=420.0, spot_plus_30m=None,
                           spot_plus_30m_at=None, quality="clean", tape_source="webull", long_term_action=None)
    assert store.record_moves(conn, [row]) == 1
    filled = dataclasses.replace(row, spot_plus_30m=418.0, spot_plus_30m_at=row.triggered_at + dt.timedelta(minutes=30),
                                 long_term_action="no long_term lot opened, closed or held in the window")
    assert store.record_moves(conn, [filled]) == 1
    (got,) = store.load_day(conn, DAY)
    assert got.spot_plus_30m == 418.0 and got.long_term_action is not None
    changed = dataclasses.replace(filled, spot_plus_30m=1.0, long_term_action="something else")
    assert store.record_moves(conn, [changed]) == 0
    (still,) = store.load_day(conn, DAY)
    assert still.spot_plus_30m == 418.0 and still.long_term_action == got.long_term_action, "a known figure was replaced"
    # the case the WHERE clause lets through: one column still unknown, another already known and offered a new value
    other = dataclasses.replace(row, day=DAY, trigger="sigma5m", sigma_mult=None, spot_plus_30m=417.0,
                                spot_plus_30m_at=row.triggered_at + dt.timedelta(minutes=30), long_term_action=None)
    assert store.record_moves(conn, [other]) == 1
    both = dataclasses.replace(other, sigma_mult=3.2, spot_plus_30m=1.0, long_term_action="no long_term lot opened, closed or held in the window")
    assert store.record_moves(conn, [both]) == 1
    done = {m.trigger: m for m in store.load_day(conn, DAY)}["sigma5m"]
    assert done.sigma_mult == 3.2 and done.long_term_action is not None, "a missing figure was not filled"
    assert done.spot_plus_30m == 417.0, "a known close was replaced while another column was being filled"


def test_the_move_record_accepted_a_naive_stamp_or_a_word_it_does_not_define(conn, caplog):
    good = store.BigMoveRow(day=DAY, trigger="pct30m", started_at=OPEN, triggered_at=OPEN + dt.timedelta(minutes=30),
                            direction="up", move_pct=5.2, sigma_mult=None, spot_at_trigger=420.0, spot_plus_30m=None,
                            spot_plus_30m_at=None, quality="clean", tape_source=None, long_term_action=None)
    bad = [dataclasses.replace(good, started_at=dt.datetime(2026, 11, 18, 9, 30)),
           dataclasses.replace(good, trigger="whatever"), dataclasses.replace(good, quality="fine"),
           dataclasses.replace(good, direction="sideways")]
    with caplog.at_level(logging.WARNING):
        assert store.record_moves(conn, bad) == 0
    assert store.load_day(conn, DAY) == []


def test_a_failed_move_write_raised_into_the_pass(conn):
    conn.execute("DROP TABLE big_move_record")
    good = store.BigMoveRow(day=DAY, trigger="pct30m", started_at=OPEN, triggered_at=OPEN + dt.timedelta(minutes=30),
                            direction="up", move_pct=5.2, sigma_mult=None, spot_at_trigger=420.0, spot_plus_30m=None,
                            spot_plus_30m_at=None, quality="clean", tape_source=None, long_term_action=None)
    assert store.record_moves(conn, [good]) == 0


def test_a_day_with_no_tape_or_a_mixed_tape_wrote_a_move(tmp_path, conn):
    folder = tmp_path / "bars"
    folder.mkdir()
    assert bm.run_day(conn, folder, DAY, windows=[], trips=[])[0] == 0
    assert "no stored tape" in bm.run_day(conn, folder, DAY, windows=[], trips=[])[1]
    _write_tape(folder / f"webull-{DAY.isoformat()}.jsonl", _closes(DAY, _noise(20)), extra_tier=True)
    written, note = bm.run_day(conn, folder, DAY, windows=[], trips=[])
    assert written == 0 and "tape refused" in note
    assert bm.run_day(conn, folder, dt.date(2026, 11, 21), windows=[], trips=[]) == (0, "2026-11-21: not a session")


def test_a_day_with_too_few_prior_sessions_read_a_sigma_move(tmp_path, conn):
    folder = tmp_path / "bars"
    folder.mkdir()
    _write_tape(folder / f"webull-{DAY.isoformat()}.jsonl", _closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)))
    written, note = bm.run_day(conn, folder, DAY, windows=[], trips=[])
    assert {r.trigger for r in store.load_day(conn, DAY)} == {"pct30m"} and written == 1
    assert "scale is unknown" in note


def test_a_prior_session_from_another_source_made_the_scale(tmp_path, conn):
    folder = tmp_path / "bars"
    folder.mkdir()
    cursor, made = DAY, 0
    while made < 5:
        cursor -= dt.timedelta(days=1)
        if session_for(cursor) is None:
            continue
        _write_tape(folder / f"webull-{cursor.isoformat()}.jsonl", _closes(cursor, _noise(390)), source="other")
        made += 1
    _write_tape(folder / f"webull-{DAY.isoformat()}.jsonl", _closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)))
    assert "scale is unknown" in bm.run_day(conn, folder, DAY, windows=[], trips=[])[1], "tiers were blended in one scale"


def test_a_degraded_window_over_a_move_was_counted_as_a_market_event_in_the_ledger(tmp_path, conn):
    folder, _path = _day_with_a_move(tmp_path)
    window = SimpleNamespace(start=OPEN + dt.timedelta(minutes=190), end=OPEN + dt.timedelta(minutes=215))
    bm.run_day(conn, folder, DAY, windows=[window], trips=[])
    assert {r.quality for r in store.load_day(conn, DAY)} == {"degraded"}


# ------------------------------------------------------------------------------------------ the nightly gate
def _data_dir(tmp_path):
    data = tmp_path / "data"
    folder = data / "bars"
    folder.mkdir(parents=True)
    _prior_sessions(folder, DAY)
    _write_tape(folder / f"webull-{DAY.isoformat()}.jsonl", _closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)))
    return data


def test_the_nightly_pass_ran_before_the_close_or_twice_in_a_day(tmp_path, conn):
    data = _data_dir(tmp_path)
    config = {"data_dir": str(data)}
    before = bm.maybe_run_nightly(conn, config, now=SESSION.close - dt.timedelta(minutes=1))
    assert before is not None and before.startswith("2026-11-17:"), "before today's close only yesterday's can be due"
    assert bm.maybe_run_nightly(conn, config, now=SESSION.close - dt.timedelta(seconds=30)) is None
    assert store.load_day(conn, DAY) == [], "the pass ran for a session that had not closed"
    note = bm.maybe_run_nightly(conn, config, now=SESSION.close + dt.timedelta(minutes=1))
    assert note is not None and note.startswith(f"{DAY}:") and "row(s) written" in note, note
    assert bm.last_run_date(data) == DAY
    assert bm.maybe_run_nightly(conn, config, now=SESSION.close + dt.timedelta(minutes=30)) is None
    assert len(store.load_day(conn, DAY)) >= 2
    with pytest.raises(ValueError):
        bm.maybe_run_nightly(conn, config, now=dt.datetime(2026, 11, 18, 17, 0))


def test_a_pass_missed_at_the_close_was_never_made_up(tmp_path, conn):
    """The bot restarts at 07:00 and no cycle ran after 16:00: the next morning the session that closed is yesterday's, and
    the pass covers it (once), instead of waiting for tonight's close and losing the day."""
    data = _data_dir(tmp_path)
    config = {"data_dir": str(data)}
    next_morning = dt.datetime.combine(DAY + dt.timedelta(days=1), dt.time(7, 5), tzinfo=ET)
    note = bm.maybe_run_nightly(conn, config, now=next_morning)
    assert note is not None and note.startswith(f"{DAY}:"), note
    assert len(store.load_day(conn, DAY)) >= 2 and bm.last_run_date(data) == DAY
    assert bm.maybe_run_nightly(conn, config, now=next_morning + dt.timedelta(minutes=5)) is None


def test_the_pass_ran_every_day_of_a_weekend(tmp_path, conn):
    """Friday's session is the latest closed one all weekend: it is covered once, not on Saturday and again on Sunday."""
    friday = dt.date(2026, 11, 20)
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    config = {"data_dir": str(data)}
    saturday = dt.datetime(2026, 11, 21, 9, 0, tzinfo=ET)
    first = bm.maybe_run_nightly(conn, config, now=saturday)
    assert first is not None and first.startswith(f"{friday}:"), first
    assert bm.maybe_run_nightly(conn, config, now=saturday + dt.timedelta(days=1)) is None
    assert bm.maybe_run_nightly(conn, config, now=dt.datetime(2026, 11, 22, 23, 0, tzinfo=ET)) is None
    monday_close = session_for(dt.date(2026, 11, 23)).close
    assert bm.maybe_run_nightly(conn, config, now=monday_close - dt.timedelta(minutes=1)) is None, "Monday has not closed"
    assert bm.maybe_run_nightly(conn, config, now=monday_close + dt.timedelta(minutes=1)) is not None


def test_the_nightly_pass_marked_the_day_after_it_failed(tmp_path, conn, monkeypatch):
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    monkeypatch.setattr(bm, "run_day", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert bm.maybe_run_nightly(conn, {"data_dir": str(data)}, now=SESSION.close + dt.timedelta(minutes=1)) is None
    assert bm.last_run_date(data) is None, "a failed pass must be tried again by the next cycle"


# ------------------------------------------------------------------------------------------ the review line
def _row(**over):
    base = dict(day=DAY, trigger="pct30m", started_at=OPEN + dt.timedelta(minutes=100),
                triggered_at=OPEN + dt.timedelta(minutes=130), direction="up", move_pct=5.4, sigma_mult=None,
                spot_at_trigger=420.0, spot_plus_30m=418.0, spot_plus_30m_at=OPEN + dt.timedelta(minutes=160),
                quality="clean", tape_source="webull", long_term_action="no long_term lot opened, closed or held in the window")
    base.update(over)
    return store.BigMoveRow(**base)


def test_the_review_had_no_line_on_the_big_moves():
    text = "\n".join(er.big_move_lines([
        _row(),
        _row(trigger="sigma5m", sigma_mult=3.4, move_pct=1.1, triggered_at=OPEN + dt.timedelta(minutes=60),
             started_at=OPEN + dt.timedelta(minutes=55), spot_plus_30m=None, spot_plus_30m_at=None),
        _row(quality="degraded", triggered_at=OPEN + dt.timedelta(minutes=300), started_at=OPEN + dt.timedelta(minutes=270)),
    ]))
    assert "3 big fast move(s)" in text and "2 clean" in text and "1 degraded" in text, text
    assert "up 5.4% in 30 min" in text and "3.4 sigma" in text, text
    assert "next 30 minutes -0.5%" in text, text
    assert "next 30 minutes not known" in text, text
    assert "Record only" in text and "not a finding" in text, text
    assert "an outage is not a market condition" in text, text


def test_a_day_with_no_big_move_said_so_and_an_unread_table_said_unread(tmp_path):
    assert "no big fast move recorded" in "\n".join(er.big_move_lines([]))
    assert "could not be read" in "\n".join(er.big_move_lines(None))

    def fill(c):
        c.execute("DROP TABLE big_move_record")
    ro = er.open_readonly(seed(make_ledger(tmp_path / "x.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=[OPEN + dt.timedelta(minutes=i) for i in range(5)],
                                 bar_set=None)
    finally:
        ro.close()
    assert "big_move_record" in review.failed_reads


def test_the_report_carried_the_big_move_line(tmp_path):
    def fill(c):
        store.record_moves(c, [_row()])
    ro = er.open_readonly(seed(make_ledger(tmp_path / "y.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=[OPEN + dt.timedelta(minutes=i, seconds=5)
                                                                           for i in range(390)], bar_set=None)
    finally:
        ro.close()
    assert "1 big fast move(s)" in er.render_markdown(review)
