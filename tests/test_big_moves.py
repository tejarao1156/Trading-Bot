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


def _knowable(move):
    """The instant the move can be seen: the close of the trigger's bar, one minute after its open stamp."""
    return move.triggered_at + dt.timedelta(minutes=1)


def test_what_long_term_did_was_read_from_another_strategys_lot_or_called_nothing_when_unread():
    move = bm.detect(_closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)), scale=0.0004)[0]
    t = _knowable(move)
    trips = [_trip("TSLA261218P00330000", t + dt.timedelta(minutes=4), t + dt.timedelta(minutes=50)),
             _trip("TSLA261218C00400000", t - dt.timedelta(minutes=40), t + dt.timedelta(minutes=10)),
             _trip("TSLA261218C00410000", t - dt.timedelta(minutes=90), t + dt.timedelta(minutes=90)),
             _trip("TSLA261218C00420000", t + dt.timedelta(minutes=5), t + dt.timedelta(minutes=6), strategy="opening_drive")]
    text = bm.long_term_action(trips, move, open_lots=[])
    direction_word = "with" if move.direction == "up" else "against"
    assert "opened a put at" in text and f"{'against' if move.direction == 'up' else 'with'} the move" in text, text
    assert "closed a call at" in text and "held a call through" in text and direction_word in text, text
    assert "opening_drive" not in text and text.count("opened") == 1, text
    twice = bm.long_term_action([trips[2], _trip("TSLA261218C00415000", t - dt.timedelta(minutes=80), t + dt.timedelta(minutes=80))],
                                move, open_lots=[])
    assert twice.count("held a call through") == 1 and "x2" in twice, "two lots held through were said as one, or said twice"
    assert bm.long_term_action([], move, open_lots=[]) == "no long_term lot opened, closed or held in the window"
    assert bm.long_term_action(None, move, open_lots=[]) is None, "an unreadable ledger is unknown, not 'did nothing'"


def test_a_lot_opened_in_the_minute_before_the_move_could_be_seen_was_said_to_follow_it():
    """R4 of the wave-2 review: the window began at the bar's OPEN stamp, one minute before the move is knowable (the bar's
    close). A lot opened inside that minute was opened before anyone could see the move."""
    move = bm.detect(_closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)), scale=0.0004)[0]
    inside = _trip("TSLA261218P00330000", move.triggered_at + dt.timedelta(seconds=30), move.triggered_at + dt.timedelta(hours=2))
    at_close = _trip("TSLA261218P00331000", _knowable(move), move.triggered_at + dt.timedelta(hours=2))
    assert "opened a put" not in bm.long_term_action([inside], move, open_lots=[]), "a lot opened before the move was knowable"
    assert "opened a put" in bm.long_term_action([at_close], move, open_lots=[])
    last = _knowable(move) + dt.timedelta(minutes=bm.FORWARD_MIN)
    edge = _trip("TSLA261218P00332000", last, last + dt.timedelta(hours=1))
    late = _trip("TSLA261218P00333000", last + dt.timedelta(seconds=1), last + dt.timedelta(hours=1))
    assert "opened a put" in bm.long_term_action([edge], move, open_lots=[])
    assert "opened a put" not in bm.long_term_action([late], move, open_lots=[])


def test_an_open_lot_was_read_as_no_long_term_lot():
    """R4: ``read_round_trips`` returns closed trips only, so a lot still open when the pass ran read "no long_term lot
    opened, closed or held". An open lot is said as an open lot; with the open lots unread the text says so."""
    move = bm.detect(_closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)), scale=0.0004)[0]
    t = _knowable(move)
    opened = bm.OpenLot("TSLA261218P00330000", t + dt.timedelta(minutes=3))
    held = bm.OpenLot("TSLA261218C00400000", t - dt.timedelta(hours=1))
    later = bm.OpenLot("TSLA261218C00410000", t + dt.timedelta(hours=2))
    unknown = bm.OpenLot("TSLA261218C00420000", None)
    text = bm.long_term_action([], move, open_lots=[opened, held, later, unknown])
    assert "opened a put at" in text and ", still open" in text, text
    assert "held a call through" in text and text.count("still open") == 2, text
    assert "unknown open time" in text, text
    assert "TSLA261218C00410000" not in text and "no long_term lot" not in text, text
    unread = bm.long_term_action([], move, open_lots=None)
    assert "open lots were not read" in unread and "no long_term lot" not in unread, unread


def _ledger_fill(conn, order_id: str, occ: str, qty: int, at: dt.datetime, meta: dict) -> None:
    """One filled order as the ledger keeps it (an ``accepted`` event, a ``filled`` event with the intent's meta, the fill)."""
    stamp = at.isoformat()
    for seq, kind, payload in ((0, "accepted", {"quantity": abs(qty)}), (1, "filled", {"quantity": abs(qty), "meta": meta})):
        conn.execute("INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, "
                     "idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
                     (order_id, seq, kind, json.dumps(payload), stamp, stamp, f"{order_id}:{seq}", "webull"))
    conn.execute("INSERT OR IGNORE INTO option_contract (occ_symbol, underlying, expiry, strike, right, root_symbol, "
                 "first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?)",
                 (occ, "TSLA", "2026-12-18", 330.0, occ[10], "TSLA", "2026-11-04", "2026-11-04"))
    contract_id = conn.execute("SELECT contract_id FROM option_contract WHERE occ_symbol = ?", (occ,)).fetchone()[0]
    conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, venue) "
                 "VALUES (?,?,?,?,?,?,?,?)", (order_id, contract_id, qty, 5.0, 0.65, stamp, f"fill:{order_id}", "webull"))


def test_the_open_long_term_lots_were_read_from_the_ledger(conn):
    """The open lots come from the ``long_term_fills`` view: entry fills above exit fills, opened at the first entry after the
    contract was last flat. Another strategy's fills and a closed lot are not open."""
    at = OPEN + dt.timedelta(minutes=30)
    lt = {"strategy": "long_term"}
    sell = {"exit": True, "reason": "long_term_target"}
    _ledger_fill(conn, "a-buy", "TSLA261218P00330000", 1, at, lt)                                  # open
    _ledger_fill(conn, "b-buy", "TSLA261218C00400000", 1, at, lt)                                  # closed again
    _ledger_fill(conn, "b-sell", "TSLA261218C00400000", -1, at + dt.timedelta(minutes=5), sell)
    _ledger_fill(conn, "c-buy", "TSLA261218C00410000", 1, at, {"strategy": "opening_drive"})        # another strategy's
    _ledger_fill(conn, "d-buy1", "TSLA261218C00420000", 1, at, lt)                                 # re-opened after being flat
    _ledger_fill(conn, "d-sell", "TSLA261218C00420000", -1, at + dt.timedelta(minutes=1), sell)
    _ledger_fill(conn, "d-buy2", "TSLA261218C00420000", 1, at + dt.timedelta(minutes=9), lt)
    lots = bm.read_open_long_term_lots(conn)
    assert {l.occ_symbol: l.opened_at for l in lots} == {          # noqa: E741
        "TSLA261218P00330000": at, "TSLA261218C00420000": at + dt.timedelta(minutes=9)}, lots
    conn.execute("DROP VIEW long_term_fills")
    assert bm.read_open_long_term_lots(conn) is None, "an unreadable ledger was read as no open lot"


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
@pytest.fixture(autouse=True)
def _every_test_hears_the_pass_say_its_errors_once(monkeypatch):
    """The pass logs a standing fault once per process; each test starts with nothing said."""
    monkeypatch.setattr(bm, "_SAID", set(), raising=False)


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
    result = bm.run_day(conn, folder, DAY, windows=[], trips=[], open_lots=[])
    rows = store.load_day(conn, DAY)
    assert result.written == len(rows) >= 2 and "big move" in result.note, result
    assert result.status == "ran" and result.found == len(rows)
    by_trigger = {r.trigger: r for r in rows}
    assert set(by_trigger) == {"sigma5m", "pct30m"}
    for row in rows:
        assert row.quality == "clean" and row.tape_source == "webull" and row.direction == "up"
        assert row.long_term_action == "no long_term lot opened, closed or held in the window"
        assert row.spot_plus_30m is not None and row.spot_plus_30m_at == row.triggered_at + dt.timedelta(minutes=30)
    assert by_trigger["sigma5m"].sigma_mult >= 3.0 and by_trigger["pct30m"].sigma_mult is None


def test_a_rerun_of_the_day_wrote_the_moves_twice(tmp_path, conn):
    folder, _path = _day_with_a_move(tmp_path)
    first = bm.run_day(conn, folder, DAY, windows=[], trips=[], open_lots=[]).written
    second = bm.run_day(conn, folder, DAY, windows=[], trips=[], open_lots=[]).written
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
        assert store.record_moves(conn, bad) == 0, "a refused row is not a failed write"
    assert store.load_day(conn, DAY) == []


def test_a_failed_move_write_was_called_an_empty_replay(conn):
    conn.execute("DROP TABLE big_move_record")
    good = store.BigMoveRow(day=DAY, trigger="pct30m", started_at=OPEN, triggered_at=OPEN + dt.timedelta(minutes=30),
                            direction="up", move_pct=5.2, sigma_mult=None, spot_at_trigger=420.0, spot_plus_30m=None,
                            spot_plus_30m_at=None, quality="clean", tape_source=None, long_term_action=None)
    assert store.record_moves(conn, [good]) is None, "a failed write read as 0 rows, the same as an empty replay"


def _coverage(conn, day=DAY):
    return store.load_coverage(conn, day)


def test_a_day_with_no_tape_or_a_mixed_tape_wrote_a_move(tmp_path, conn):
    folder = tmp_path / "bars"
    folder.mkdir()
    missing = bm.run_day(conn, folder, DAY, windows=[], trips=[])
    assert missing.written is None and missing.status == "no_tape" and "no stored tape" in missing.note
    _write_tape(folder / f"webull-{DAY.isoformat()}.jsonl", _closes(DAY, _noise(20)), extra_tier=True)
    refused = bm.run_day(conn, folder, DAY, windows=[], trips=[])
    assert refused.status == "no_tape" and "tape refused" in refused.note and store.load_day(conn, DAY) == []
    assert bm.run_day(conn, folder, dt.date(2026, 11, 21), windows=[], trips=[]).note == "2026-11-21: not a session"


def test_a_day_the_pass_covered_and_a_day_it_did_not_cover_read_the_same(tmp_path, conn):
    """R2 of the wave-2 review: a day with no move wrote no row, so "ran and found none", "did not run" and "write failed"
    were the same empty day. One coverage row per session says which."""
    folder = tmp_path / "bars"
    folder.mkdir()
    _prior_sessions(folder, DAY)
    _write_tape(folder / f"webull-{DAY.isoformat()}.jsonl", _closes(DAY, _noise(390)))             # a quiet day
    quiet = bm.run_day(conn, folder, DAY, windows=[], trips=[], open_lots=[])
    assert quiet.status == "ran" and quiet.found == 0 and quiet.written == 0
    got = _coverage(conn)
    assert got is not None and (got.status, got.moves, got.tape_rows) == ("ran", 0, 390), got
    assert store.load_day(conn, DAY) == [], "a quiet day wrote a move"
    assert _coverage(conn, DAY - dt.timedelta(days=1)) is None, "a day the pass never ran has no row"


def test_a_short_or_missing_tape_was_called_a_covered_day(tmp_path, conn):
    folder = tmp_path / "bars"
    folder.mkdir()
    _write_tape(folder / f"webull-{DAY.isoformat()}.jsonl", _closes(DAY, _noise(bm.MIN_TAPE_BARS - 1)))
    short = bm.run_day(conn, folder, DAY, windows=[], trips=[])
    got = _coverage(conn)
    assert short.status == "no_tape" and got is not None and got.status == "no_tape", got
    assert got.moves is None and got.tape_rows == bm.MIN_TAPE_BARS - 1 and "too few" in (got.detail or ""), got
    other = DAY - dt.timedelta(days=1)
    bm.run_day(conn, folder, other, windows=[], trips=[])
    gone = _coverage(conn, other)
    assert gone is not None and gone.status == "no_tape" and gone.tape_rows == 0 and gone.moves is None, gone


def test_a_failed_move_write_was_marked_covered(tmp_path, conn):
    folder, _path = _day_with_a_move(tmp_path)
    conn.execute("DROP TABLE big_move_record")
    failed = bm.run_day(conn, folder, DAY, windows=[], trips=[], open_lots=[])
    assert failed.status == "write_failed" and failed.written is None and failed.found and failed.found >= 2, failed
    got = _coverage(conn)
    assert got is not None and got.status == "write_failed" and got.moves == failed.found, got


def test_a_later_good_pass_replaced_a_write_failed_row(tmp_path, conn):
    folder, _path = _day_with_a_move(tmp_path)
    conn.execute("ALTER TABLE big_move_record RENAME TO big_move_record_away")
    assert bm.run_day(conn, folder, DAY, windows=[], trips=[], open_lots=[]).status == "write_failed"
    conn.execute("ALTER TABLE big_move_record_away RENAME TO big_move_record")
    ok = bm.run_day(conn, folder, DAY, windows=[], trips=[], open_lots=[])
    got = _coverage(conn)
    assert ok.status == "ran" and got is not None and got.status == "ran" and got.moves == ok.found, got


def test_a_day_with_too_few_prior_sessions_read_a_sigma_move(tmp_path, conn):
    folder = tmp_path / "bars"
    folder.mkdir()
    _write_tape(folder / f"webull-{DAY.isoformat()}.jsonl", _closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)))
    result = bm.run_day(conn, folder, DAY, windows=[], trips=[], open_lots=[])
    assert {r.trigger for r in store.load_day(conn, DAY)} == {"pct30m"} and result.written == 1
    assert "scale is unknown" in result.note
    assert "scale was unknown" in (_coverage(conn).detail or ""), "the coverage row did not say the sigma trigger was off"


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
    assert "scale is unknown" in bm.run_day(conn, folder, DAY, windows=[], trips=[]).note, "tiers were blended in one scale"


def test_a_degraded_window_over_a_move_was_counted_as_a_market_event_in_the_ledger(tmp_path, conn):
    folder, _path = _day_with_a_move(tmp_path)
    window = SimpleNamespace(start=OPEN + dt.timedelta(minutes=190), end=OPEN + dt.timedelta(minutes=215))
    bm.run_day(conn, folder, DAY, windows=[window], trips=[], open_lots=[])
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
    assert _coverage(conn) is not None and _coverage(conn).status == "ran"


def test_a_naive_clock_raised_out_of_the_pass_that_says_it_never_raises(tmp_path, conn, caplog):
    """R7 of the wave-2 review: the docstring said "never raises" while a naive ``now`` raised ValueError. A naive time is
    still never read as UTC: nothing is covered and the error is logged."""
    config = {"data_dir": str(tmp_path / "data")}
    with caplog.at_level(logging.ERROR):
        assert bm.maybe_run_nightly(conn, config, now=dt.datetime(2026, 11, 18, 17, 0)) is None
    assert "naive clock" in caplog.text
    assert bm.last_run_date(tmp_path / "data") is None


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


def test_two_missed_closes_made_up_only_the_latest(tmp_path, conn):
    """R3 of the wave-2 review: marker on Mon 16 Nov, the bot down for the closes of Tue 17 and Wed 18, restarted Thu 19
    07:00. The pass covered Wed and then Thu, and Tue 17 never ran. Every closed session after the marker is covered, oldest
    first, one per call (so a call costs one session's tape), at most the last five."""
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    config = {"data_dir": str(data)}
    monday = dt.date(2026, 11, 16)
    bm._write_state(data, {"last_run_date": monday, "attempts": {}})
    thursday = dt.datetime(2026, 11, 19, 7, 0, tzinfo=ET)
    covered = []
    for _ in range(5):
        note = bm.maybe_run_nightly(conn, config, now=thursday)
        if note is None:
            break
        covered.append(note[:10])
    assert covered == ["2026-11-17", "2026-11-18"], covered
    assert [_coverage(conn, dt.date(2026, 11, d)).status for d in (17, 18)] == ["no_tape", "no_tape"]
    assert bm.last_run_date(data) == dt.date(2026, 11, 18)
    thursday_close = session_for(dt.date(2026, 11, 19)).close + dt.timedelta(minutes=2)
    assert bm.maybe_run_nightly(conn, config, now=thursday_close).startswith("2026-11-19")


def test_a_long_outage_made_up_every_session_since_the_marker(tmp_path, conn):
    """At most the last five sessions are made up, and the note says how many older ones were left."""
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    config = {"data_dir": str(data)}
    bm._write_state(data, {"last_run_date": dt.date(2026, 10, 1), "attempts": {}})
    now = dt.datetime(2026, 11, 20, 17, 0, tzinfo=ET)
    notes = []
    for _ in range(9):
        note = bm.maybe_run_nightly(conn, config, now=now)
        if note is None:
            break
        notes.append(note)
    assert len(notes) == bm.MAX_CATCH_UP_SESSIONS, notes
    assert [n[:10] for n in notes] == ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]
    assert "older missed session(s) not covered" in notes[0] and all("older missed" not in n for n in notes[1:])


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
    note = bm.maybe_run_nightly(conn, {"data_dir": str(data)}, now=SESSION.close + dt.timedelta(minutes=1))
    assert note is not None and "attempt 1 of" in note
    assert bm.last_run_date(data) is None, "a failed pass must be tried again by the next cycle"


def test_a_failed_move_write_marked_the_session_done(tmp_path, conn):
    """R2: when the write fails the marker stays where it was (the next cycle tries again) and a ``write_failed`` coverage
    row says so."""
    data = _data_dir(tmp_path)
    config = {"data_dir": str(data)}
    conn.execute("ALTER TABLE big_move_record RENAME TO big_move_record_away")
    note = bm.maybe_run_nightly(conn, config, now=SESSION.close + dt.timedelta(minutes=1))
    assert note is not None and "attempt 1 of" in note and "the write failed" in note, note
    assert bm.last_run_date(data) is None and _coverage(conn).status == "write_failed"
    conn.execute("ALTER TABLE big_move_record_away RENAME TO big_move_record")
    again = bm.maybe_run_nightly(conn, config, now=SESSION.close + dt.timedelta(minutes=2))
    assert again is not None and "row(s) written" in again and bm.last_run_date(data) == DAY
    assert _coverage(conn).status == "ran" and len(store.load_day(conn, DAY)) >= 2


def test_a_deterministic_fault_was_retried_every_cycle_for_ever(tmp_path, conn, monkeypatch, caplog):
    """R7: a failing pass is retried by the next cycle, but at most MAX_ATTEMPTS times per session; then it is given up (one
    ERROR) and the marker moves on."""
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("a deterministic fault")
    monkeypatch.setattr(bm, "run_day", boom)
    config = {"data_dir": str(data)}
    now = SESSION.close + dt.timedelta(minutes=1)
    notes = []
    with caplog.at_level(logging.ERROR):
        for minute in range(8):
            notes.append(bm.maybe_run_nightly(conn, config, now=now + dt.timedelta(minutes=minute)))
    assert len(calls) == bm.MAX_ATTEMPTS, f"the pass was tried {len(calls)} times"
    assert [n for n in notes if n][-1].endswith(f"gave up after {bm.MAX_ATTEMPTS} attempts (the pass raised)"), notes
    assert caplog.text.count("gave up on") == 1
    assert bm.last_run_date(data) == DAY, "the marker did not move past a session given up on"
    assert all(n is None for n in notes[bm.MAX_ATTEMPTS:]), notes


def test_the_attempt_count_survived_a_restart(tmp_path, conn, monkeypatch):
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    monkeypatch.setattr(bm, "run_day", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    config = {"data_dir": str(data)}
    now = SESSION.close + dt.timedelta(minutes=1)
    bm.maybe_run_nightly(conn, config, now=now)
    bm.maybe_run_nightly(conn, config, now=now + dt.timedelta(minutes=1))
    bm._MEMORY.clear()                                                  # a restart: only the marker file is left
    assert bm._read_state(data)["attempts"] == {DAY.isoformat(): 2}
    last = bm.maybe_run_nightly(conn, config, now=now + dt.timedelta(minutes=2))
    assert last is not None and "gave up" in last


def test_a_marker_that_could_not_be_written_was_swallowed_and_the_pass_repeated(tmp_path, conn, caplog):
    """R7: ``_mark_run`` swallowed OSError, so an unwritable data directory re-ran the whole pass every cycle with nothing
    said. The error is logged and this process remembers the session as covered."""
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    config = {"data_dir": str(data)}
    now = SESSION.close + dt.timedelta(minutes=1)
    for name in ("big_moves_nightly.json",):
        (data / name).mkdir()                                            # os.replace onto a directory fails
    with caplog.at_level(logging.WARNING):
        first = bm.maybe_run_nightly(conn, config, now=now)
        second = bm.maybe_run_nightly(conn, config, now=now + dt.timedelta(minutes=1))
    assert first is not None and second is None, "the pass ran again because its marker could not be written"
    assert "could not be written" in caplog.text and "marker" in caplog.text
    assert bm.last_run_date(data) == DAY


# ------------------------------------------------------------------------------------------ the review line
def _row(**over):
    base = dict(day=DAY, trigger="pct30m", started_at=OPEN + dt.timedelta(minutes=100),
                triggered_at=OPEN + dt.timedelta(minutes=130), direction="up", move_pct=5.4, sigma_mult=None,
                spot_at_trigger=420.0, spot_plus_30m=418.0, spot_plus_30m_at=OPEN + dt.timedelta(minutes=160),
                quality="clean", tape_source="webull", long_term_action="no long_term lot opened, closed or held in the window")
    base.update(over)
    return store.BigMoveRow(**base)


def _cov(status="ran", moves=0, tape_rows=390, detail=None):
    return store.CoverageRow(day=DAY, ran_at=OPEN + dt.timedelta(hours=7), status=status, moves=moves, tape_rows=tape_rows,
                             detail=detail)


def test_the_review_had_no_line_on_the_big_moves():
    text = "\n".join(er.big_move_lines([
        _row(),
        _row(trigger="sigma5m", sigma_mult=3.4, move_pct=1.1, triggered_at=OPEN + dt.timedelta(minutes=60),
             started_at=OPEN + dt.timedelta(minutes=55), spot_plus_30m=None, spot_plus_30m_at=None),
        _row(quality="degraded", triggered_at=OPEN + dt.timedelta(minutes=300), started_at=OPEN + dt.timedelta(minutes=270)),
    ], _cov(moves=3)))
    assert "3 big fast move(s)" in text and "2 clean" in text and "1 degraded" in text, text
    assert "the pass ran and read 390 stored bars" in text, text
    assert "up 5.4% in 30 min" in text and "3.4 sigma" in text, text
    assert "next 30 minutes -0.5%" in text, text
    assert "next 30 minutes not known" in text, text
    assert "Record only" in text and "not a finding" in text, text
    assert "an outage is not a market condition" in text, text


def test_the_review_said_the_same_for_a_quiet_day_a_day_not_run_and_a_failed_write():
    """R2: an empty day means three different things and the line says which."""
    quiet = "\n".join(er.big_move_lines([], _cov()))
    assert "the pass ran and read 390 stored bars and found none" in quiet, quiet
    never = "\n".join(er.big_move_lines([], None))
    assert "no coverage row" in never and "not a measured zero" in never, never
    failed = "\n".join(er.big_move_lines([], _cov(status="write_failed", moves=2)))
    assert "the write failed" in failed and "2 move(s)" in failed and "none is on record" in failed, failed
    no_tape = "\n".join(er.big_move_lines([], _cov(status="no_tape", moves=None, tape_rows=0, detail="no stored tape")))
    assert "not covered, no usable stored tape: no stored tape" in no_tape and "either way" in no_tape, no_tape
    unread = "\n".join(er.big_move_lines([], None, coverage_unread=True))
    assert "coverage could not be read" in unread and "found none" not in unread, unread
    assert "could not be read" in "\n".join(er.big_move_lines(None))


def test_a_day_with_no_big_move_said_so_and_an_unread_table_said_unread(tmp_path):
    def fill(c):
        c.execute("DROP TABLE big_move_record")
        c.execute("DROP TABLE big_move_coverage")
    ro = er.open_readonly(seed(make_ledger(tmp_path / "x.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=[OPEN + dt.timedelta(minutes=i) for i in range(5)],
                                 bar_set=None)
    finally:
        ro.close()
    assert "big_move_record" in review.failed_reads and "big_move_coverage" in review.failed_reads
    assert any("could not be read" in line for line in review.big_moves)


def test_the_report_carried_the_big_move_line(tmp_path):
    def fill(c):
        store.record_moves(c, [_row()])
        store.record_coverage(c, DAY, status="ran", moves=1, tape_rows=390, detail=None, ran_at=OPEN + dt.timedelta(hours=7))
    ro = er.open_readonly(seed(make_ledger(tmp_path / "y.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=[OPEN + dt.timedelta(minutes=i, seconds=5)
                                                                           for i in range(390)], bar_set=None)
    finally:
        ro.close()
    text = er.render_markdown(review)
    assert "1 big fast move(s)" in text and "the pass ran and read 390 stored bars" in text


def test_a_quiet_day_the_pass_ran_read_as_a_day_with_no_record_in_the_report(tmp_path):
    def fill(c):
        store.record_coverage(c, DAY, status="ran", moves=0, tape_rows=390, detail=None, ran_at=OPEN + dt.timedelta(hours=7))
    ro = er.open_readonly(seed(make_ledger(tmp_path / "z.sqlite3"), fill))
    try:
        review = er.build_review(ro, DAY, now=AFTER_CLOSE, snapshot_times=[OPEN + dt.timedelta(minutes=i, seconds=5)
                                                                           for i in range(390)], bar_set=None)
    finally:
        ro.close()
    assert "found none" in "\n".join(review.big_moves), review.big_moves


# ------------------------------------------------------------------------------------------ the coverage store
def test_the_coverage_row_took_a_word_it_does_not_define_or_a_naive_stamp(conn):
    stamp = OPEN + dt.timedelta(hours=7)
    assert store.record_coverage(conn, DAY, status="fine", moves=0, tape_rows=1, detail=None, ran_at=stamp) is False
    assert store.record_coverage(conn, DAY, status="ran", moves=0, tape_rows=1, detail=None,
                                 ran_at=dt.datetime(2026, 11, 18, 17, 0)) is False
    assert _coverage(conn) is None
    assert store.record_coverage(conn, DAY, status="ran", moves=None, tape_rows=None, detail="x" * 999, ran_at=stamp)
    got = _coverage(conn)
    assert got.moves is None and got.tape_rows is None, "unknown was stored as zero"
    assert len(got.detail) == store.COVERAGE_DETAIL_CHARS
    conn.execute("DROP TABLE big_move_coverage")
    assert store.record_coverage(conn, DAY, status="ran", moves=0, tape_rows=0, detail=None, ran_at=stamp) is False


# ------------------------------------------------------------------------------------------ second verification
def test_the_marker_followed_the_configured_data_dir_and_never_the_real_home(tmp_path, conn, monkeypatch):
    """N5 of the second verification: a file ``big_moves_nightly.json`` appeared in the LIVE data folder. The marker is written to
    ``<config["data_dir"]>/big_moves_nightly.json`` and nowhere else, whatever HOME is."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    data = _data_dir(tmp_path)
    note = bm.maybe_run_nightly(conn, {"data_dir": str(data)}, now=SESSION.close + dt.timedelta(minutes=1))
    assert note is not None
    assert (data / bm.STATE_FILE).is_file()
    assert not home.exists() and not (home / ".trading-bot").exists(), "something was written under HOME"
    assert bm.last_run_date(data) == DAY


def test_a_config_with_no_data_dir_fell_back_to_the_real_home(tmp_path, conn, monkeypatch, caplog):
    """N5, the cause: ``config.get("data_dir") or Path.home() / ".trading-bot"``. A call with no ``data_dir`` in its config (a
    probe, a test) wrote the marker into the live bot's data folder. There is no fallback: with no data directory nothing is
    covered, nothing is written anywhere and the error is logged."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    for config in ({}, {"data_dir": ""}, {"data_dir": None}, {"data_dir": 5}):
        with caplog.at_level(logging.ERROR):
            assert bm.maybe_run_nightly(conn, config, now=SESSION.close + dt.timedelta(minutes=1)) is None, config
    assert "no data_dir" in caplog.text
    assert not home.exists(), "a pass with no data directory wrote under HOME"
    assert store.load_day(conn, DAY) == [] and _coverage(conn) is None


def test_the_big_move_modules_name_no_real_data_folder():
    """N5: neither module may spell the live data folder or ask for the home directory (the cause was a fallback to it)."""
    from pathlib import Path

    import tbot.research.big_moves as research_module
    import tbot.storage.big_moves as storage_module

    for module in (research_module, storage_module):
        text = Path(module.__file__).read_text(encoding="utf-8")
        for banned in (".trading-bot", "Path.home", "expanduser", "os.environ"):
            assert banned not in text, (module.__name__, banned)


def test_a_partly_read_day_said_found_none(tmp_path):
    """D1 of the second verification: ``_coverage_phrase`` dropped ``coverage.detail`` for a ``ran`` row, so a day whose 1-minute
    scale was unknown (no sigma5m move read) said "found none"."""
    detail = "the 1-minute scale was unknown: no sigma5m move was read"
    text = "\n".join(er.big_move_lines([], _cov(detail=detail)))
    assert "sigma5m move was read" in text and "found none" not in text, text
    assert "pct30m" in text or "5%" in text, "the trigger that WAS read is named"
    with_moves = "\n".join(er.big_move_lines([_row()], _cov(moves=1, detail=detail)))
    assert "sigma5m move was read" in with_moves, with_moves
    plain = "\n".join(er.big_move_lines([], _cov()))
    assert "found none" in plain and "sigma5m" not in plain


class _CountingLock:
    """A stand-in for the shared write lock that counts how deep it is held."""

    def __init__(self):
        import threading

        self._lock = threading.RLock()
        self.depth = 0
        self.entered = 0

    def __call__(self):
        return self

    def __enter__(self):
        self._lock.acquire()
        self.depth += 1
        self.entered += 1
        return self

    def __exit__(self, *exc):
        self.depth -= 1
        self._lock.release()


def test_the_pass_read_the_shared_connection_without_the_lock(tmp_path, conn, monkeypatch):
    """N1: the other readers of the shared connection hold ``write_lock()`` (two threads on one connection return torn
    rows). ``read_open_long_term_lots`` and ``all_degraded_windows`` read it from the loop's tail while a page request can be
    on the same connection."""
    import tbot.storage.shadow as shadow_module

    lock = _CountingLock()
    monkeypatch.setattr(bm, "write_lock", lock)
    held_during = {}
    real_windows = shadow_module.all_degraded_windows

    def spy(c, **kw):
        held_during["windows"] = lock.depth
        return real_windows(c, **kw)
    monkeypatch.setattr(shadow_module, "all_degraded_windows", spy)
    real_lots = bm.read_open_long_term_lots

    def spy_lots(c):
        before = lock.entered              # the lock is taken INSIDE the reader, so count how often it was entered during the call
        out = real_lots(c)
        held_during["lots"] = lock.entered - before
        return out
    monkeypatch.setattr(bm, "read_open_long_term_lots", spy_lots)
    data = _data_dir(tmp_path)
    assert bm.maybe_run_nightly(conn, {"data_dir": str(data)}, now=SESSION.close + dt.timedelta(minutes=1)) is not None
    assert held_during.get("windows", 0) >= 1, "all_degraded_windows ran without the shared lock"
    assert held_during.get("lots", 0) >= 1, "read_open_long_term_lots ran without the shared lock"
    assert lock.depth == 0, "the lock was left held"
    direct = _CountingLock()
    monkeypatch.setattr(bm, "write_lock", direct)
    monkeypatch.setattr(bm, "read_open_long_term_lots", real_lots)
    assert bm.read_open_long_term_lots(conn) == [] and direct.entered >= 1


def test_the_open_lots_were_not_read_suffix_was_dropped():
    """N2: when the open lots could not be read, a text that names a lot must still say they were not read (R4c of the
    reviewer's mutants: the suffix could be removed and every test passed)."""
    move = bm.detect(_closes(DAY, _jump(_noise(390), at=200, minutes=25, pct=6.0)), scale=0.0004)[0]
    t = _knowable(move)
    trips = [_trip("TSLA261218P00330000", t + dt.timedelta(minutes=4), t + dt.timedelta(minutes=50))]
    text = bm.long_term_action(trips, move, open_lots=None)
    assert text.startswith("opened a put at") and text.endswith("; open lots were not read"), text
    assert "open lots were not read" not in bm.long_term_action(trips, move, open_lots=[])


class _NoOffset(dt.tzinfo):
    """A tzinfo that names no offset, so ``now.tzinfo`` is set and ``now.utcoffset()`` is ``None``: aware by one test, naive by
    the standard's."""

    def utcoffset(self, value):
        return None

    def dst(self, value):
        return None

    def tzname(self, value):
        return None


def test_a_clock_with_no_utc_offset_was_read_as_aware_and_raised_every_cycle(tmp_path, conn, caplog):
    """N3: ``now.tzinfo is None`` let a ``tzinfo`` that returns no offset through, and ``astimezone`` then raised a ValueError
    traceback on every cycle. It is a naive time: nothing is covered and the error is logged once."""
    config = {"data_dir": str(tmp_path / "data")}
    odd = dt.datetime(2026, 11, 18, 17, 0, tzinfo=_NoOffset())
    assert odd.tzinfo is not None and odd.utcoffset() is None
    with caplog.at_level(logging.ERROR):
        for _ in range(4):
            assert bm.maybe_run_nightly(conn, config, now=odd) is None
    assert caplog.text.count("naive clock") == 1, "the error was logged every cycle"
    assert "Traceback" not in caplog.text, "a traceback was logged"
    assert not (tmp_path / "data").exists()


def test_the_older_missed_count_was_taken_from_a_fourteen_day_window(tmp_path, conn):
    """N4: ``MAX_CATCH_UP_SESSIONS`` of 5 were covered and "N older missed session(s) not covered" counted only the sessions in a
    14-day window. A marker on Mon 2 Nov, restarted Fri 20 Nov: 14 closed sessions in between, 5 covered, 9 left."""
    data = tmp_path / "data"
    (data / "bars").mkdir(parents=True)
    config = {"data_dir": str(data)}
    bm._write_state(data, {"last_run_date": dt.date(2026, 11, 2), "attempts": {}})
    first = bm.maybe_run_nightly(conn, config, now=dt.datetime(2026, 11, 20, 17, 0, tzinfo=ET))
    assert first is not None and first.startswith("2026-11-16:"), first
    assert "9 older missed session(s) not covered" in first, first
    again = bm.maybe_run_nightly(conn, config, now=dt.datetime(2026, 11, 20, 17, 0, tzinfo=ET))
    assert again is not None and "older missed" not in again, "the count was said again"
