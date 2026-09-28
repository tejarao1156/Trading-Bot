"""The bar recorder (design section 6): what reaches the disk, and what a replay
may read back from it.

No network, no ledger: a temporary directory and hand-built bars. Every test is
named after the mistake it guards.
"""
from __future__ import annotations

import datetime as dt
import json
import math

from tbot.data.bar_aggregate import aggregate_bars
from tbot.data.bars import Bar
from tbot.market_calendar import ET
from tbot.storage.bar_book import BarBook, content_hash, session_dates

DAY = dt.date(2026, 9, 28)
OPEN = dt.datetime(2026, 9, 28, 9, 30, tzinfo=ET)
ENDPOINT = "api.webull.example"


def _bar(idx: int, day: dt.date = DAY, **over) -> Bar:
    ts = dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET) \
        + dt.timedelta(minutes=idx)
    fields = dict(ts=ts, open=100.0 + idx, high=100.5 + idx, low=99.5 + idx,
                  close=100.25 + idx, volume=1000.0 + idx)
    fields.update(over)
    return Bar(**fields)


def _at(minutes: float) -> dt.datetime:
    """A clock ``minutes`` after the 09:30 ET open."""
    return OPEN + dt.timedelta(minutes=minutes)


def _write(bb: BarBook, bars, *, first_seen=None, at=None, endpoint=ENDPOINT,
           delay=0.0) -> int:
    return bb.record_versions(symbol="TSLA", source="webull", endpoint=endpoint,
                              delay_minutes=delay, bars=bars,
                              first_seen=first_seen or _at(30), at=at or _at(30))


def _final(bb: BarBook, bar: Bar, final_at: dt.datetime, *, endpoint=ENDPOINT,
           delay=0.0) -> bool:
    return bb.record_final(symbol="TSLA", source="webull", endpoint=endpoint,
                           delay_minutes=delay, bar=bar, final_at=final_at,
                           confirmed_by=final_at)


def _lines(bb: BarBook, source="webull", day=DAY) -> list[str]:
    path = bb.path_for(source, day)
    return path.read_text().splitlines() if path.exists() else []


def test_a_recorded_bar_was_read_back_before_it_was_fetched(tmp_path):
    bb = BarBook(tmp_path)
    b = _bar(0)
    _write(bb, [b], first_seen=_at(2))
    _final(bb, b, _at(2))
    assert bb.load_bars("TSLA", "1m", "webull", as_of=_at(1.99), sessions=1) == []
    got = bb.load_bars("TSLA", "1m", "webull", as_of=_at(2), sessions=1)
    assert [x.ts for x in got] == [b.ts]
    # a version first seen after as_of is not there either, final or not
    assert bb.load_versions("TSLA", "webull", as_of=_at(1), sessions=1) == []


def test_a_minute_held_back_live_was_replayed_as_available(tmp_path):
    # Critic 1's case: first seen at T+60.5 s, content never changed, made final
    # only at the next cycle. Replay at T+62 s must not see it.
    bb = BarBook(tmp_path)
    b = _bar(0)
    first_seen = OPEN + dt.timedelta(seconds=60.5)
    final_at = OPEN + dt.timedelta(seconds=120.5)
    _write(bb, [b], first_seen=first_seen, at=OPEN + dt.timedelta(seconds=61))
    _final(bb, b, final_at)
    replay = OPEN + dt.timedelta(seconds=62)
    assert bb.load_bars("TSLA", "1m", "webull", as_of=replay, sessions=1) == []
    assert bb.load_bars("TSLA", "1m", "webull", as_of=final_at - dt.timedelta(seconds=1),
                        sessions=1) == []
    assert len(bb.load_bars("TSLA", "1m", "webull", as_of=final_at, sessions=1)) == 1


def test_a_version_that_was_only_ever_held_reached_a_trading_consumer(tmp_path):
    bb = BarBook(tmp_path)
    held = _bar(0)
    _write(bb, [held])
    assert bb.load_bars("TSLA", "1m", "webull", as_of=_at(600), sessions=1) == []
    # but the measurement can see it
    (v,) = bb.load_versions("TSLA", "webull", as_of=_at(600), sessions=1)
    assert v.final_at is None


def test_a_forming_bar_was_recorded_as_closed(tmp_path):
    bb = BarBook(tmp_path)
    closed, forming = _bar(0), _bar(1)
    at = _at(1) + dt.timedelta(seconds=30)        # minute 1 has not ended
    n = _write(bb, [closed, forming], at=at)
    assert n == 1
    assert len(_lines(bb)) == 1
    # and the vendor's own closed bars follow the same rule
    five_done, five_forming = _bar(0), _bar(5)
    n = bb.record_closed_bars(symbol="TSLA", interval="5m", source="stockanalysis",
                              bars=[five_done, five_forming], at=_at(7))
    assert n == 1
    assert len(_lines(bb, "stockanalysis")) == 1
    # an aggregate not yet complete at its served_at is not a bar either
    agg = Bar(ts=_at(5), open=1, high=2, low=0.5, close=1.5, volume=10)
    assert bb.record_aggregates(symbol="TSLA", interval="5m", source="webull",
                                endpoint=ENDPOINT, delay_minutes=0.0, bars=[agg],
                                served_at=_at(9)) == 0


def test_a_retried_cycle_wrote_the_same_bar_twice(tmp_path):
    bb = BarBook(tmp_path)
    bars = [_bar(i) for i in range(6)]
    agg = Bar(ts=_at(0), open=100, high=105.5, low=99.5, close=105.25, volume=6015.0)

    def cycle(book: BarBook) -> None:
        _write(book, bars)
        for b in bars:
            _final(book, b, _at(31))
        book.record_aggregates(symbol="TSLA", interval="5m", source="webull",
                               endpoint=ENDPOINT, delay_minutes=0.0, bars=[agg],
                               served_at=_at(31))
        book.record_serve(source="webull", cycle_at=_at(31),
                          intervals={"1m": {"newest_final_ts": bars[-1].ts,
                                            "count": 6, "withheld": 0}},
                          request={"asked": True, "requested_at": _at(31), "count": 1200})
        book.record_closed_bars(symbol="TSLA", interval="5m", source="stockanalysis",
                                bars=[agg], at=_at(31))

    cycle(bb)
    before = (len(_lines(bb)), len(_lines(bb, "stockanalysis")))
    assert before == (6 + 6 + 1 + 1, 1)
    cycle(bb)                                      # a retry in the same process
    cycle(BarBook(tmp_path))                       # and a restart
    assert (len(_lines(bb)), len(_lines(bb, "stockanalysis"))) == before


def test_a_revised_minute_was_swallowed_as_a_duplicate(tmp_path):
    bb = BarBook(tmp_path)
    v1 = _bar(0)
    v2 = _bar(0, close=101.0, volume=1_883_882.0)     # the closing auction arrived
    assert content_hash(v1) != content_hash(v2)
    _write(bb, [v1], first_seen=_at(1.5))
    _write(bb, [v2], first_seen=_at(5))
    _final(bb, v1, _at(1.6))
    _final(bb, v2, _at(5))
    assert len(_lines(bb)) == 4
    early = bb.load_bars("TSLA", "1m", "webull", as_of=_at(3), sessions=1)
    late = bb.load_bars("TSLA", "1m", "webull", as_of=_at(5), sessions=1)
    assert [b.close for b in early] == [v1.close]
    assert [b.close for b in late] == [101.0]


def test_the_same_prices_from_two_endpoints_shared_one_row(tmp_path):
    bb = BarBook(tmp_path)
    b = _bar(0)
    _write(bb, [b], endpoint="sandbox.example", delay=15.0)
    _write(bb, [b], endpoint="prod.example", delay=0.0)
    assert len(_lines(bb)) == 2
    rows = [json.loads(line) for line in _lines(bb)]
    assert {r["endpoint"] for r in rows} == {"sandbox.example", "prod.example"}
    assert {r["delay_minutes"] for r in rows} == {15.0, 0.0}


def test_a_torn_last_line_stopped_the_bar_book_loading(tmp_path):
    bb = BarBook(tmp_path)
    bars = [_bar(0), _bar(1)]
    _write(bb, bars)
    for b in bars:
        _final(bb, b, _at(31))
    path = bb.path_for("webull", DAY)
    with open(path, "ab") as fh:
        fh.write(b'{"kind":"version","symbol":"TSLA","interval":"1m","bar_ts":"2026-09-28T09:3')
    fresh = BarBook(tmp_path)
    got = fresh.load_bars("TSLA", "1m", "webull", as_of=_at(31), sessions=1)
    assert len(got) == 2
    assert fresh.torn_lines == 1
    # the next write starts on its own line, and reads back
    third = _bar(2)
    assert _write(fresh, [third]) == 1
    _final(fresh, third, _at(32))
    assert path.read_bytes().endswith(b"\n")
    again = BarBook(tmp_path).load_bars("TSLA", "1m", "webull", as_of=_at(32), sessions=1)
    assert len(again) == 3


def test_a_bar_book_write_failure_stopped_the_cycle(tmp_path):
    blocker = tmp_path / "not_a_directory"
    blocker.write_text("a file where the data directory should be")
    bb = BarBook(blocker)
    b = _bar(0)
    # none of these may raise
    assert _write(bb, [b]) == 0
    assert _final(bb, b, _at(31)) is False
    assert bb.record_aggregates(symbol="TSLA", interval="5m", source="webull",
                                endpoint=None, delay_minutes=0.0, bars=[b],
                                served_at=_at(90)) == 0
    assert bb.record_serve(source="webull", cycle_at=_at(31), intervals={}) is False
    assert bb.write_failures >= 4
    assert bb.last_error
    # and a read of a store that does not exist is empty, not an error
    assert BarBook(tmp_path / "missing").load_bars(
        "TSLA", "1m", "webull", as_of=_at(31), sessions=5) == []


def test_a_naive_timestamp_was_recorded_as_utc(tmp_path):
    bb = BarBook(tmp_path)
    naive_bar = Bar(ts=dt.datetime(2026, 9, 28, 13, 30), open=1, high=2, low=1,
                    close=1, volume=1)
    assert _write(bb, [naive_bar]) == 0
    assert _write(bb, [_bar(0)], first_seen=dt.datetime(2026, 9, 28, 14, 0)) == 0
    assert bb.write_failures >= 1
    assert _lines(bb) == []


def test_a_nan_volume_became_zero_on_the_way_to_disk(tmp_path):
    bb = BarBook(tmp_path)
    b = _bar(0, volume=math.nan, high=math.inf)
    _write(bb, [b])
    _final(bb, b, _at(31))
    row = json.loads(_lines(bb)[0])
    assert row["v"] is None and row["h"] is None       # null, not 0.0
    assert "NaN" not in _lines(bb)[0] and "Infinity" not in _lines(bb)[0]
    (got,) = bb.load_bars("TSLA", "1m", "webull", as_of=_at(31), sessions=1)
    assert math.isnan(got.volume) and math.isnan(got.high)
    assert got.close == b.close


def test_a_late_evening_line_was_filed_under_the_utc_date(tmp_path):
    bb = BarBook(tmp_path)
    late = dt.datetime(2026, 9, 28, 21, 34, tzinfo=ET)     # 01:34Z on the 29th
    assert late.astimezone(dt.UTC).date() == dt.date(2026, 9, 29)
    bb.record_serve(source="webull", cycle_at=late, intervals={})
    assert bb.path_for("webull", dt.date(2026, 9, 28)).exists()
    assert not bb.path_for("webull", dt.date(2026, 9, 29)).exists()


def test_two_sources_were_blended_into_one_bar_series(tmp_path):
    bb = BarBook(tmp_path)
    five = Bar(ts=_at(0), open=1, high=2, low=0.5, close=1.5, volume=10)
    bb.record_closed_bars(symbol="TSLA", interval="5m", source="stockanalysis",
                          bars=[five], at=_at(31))
    bb.record_aggregates(symbol="TSLA", interval="5m", source="webull",
                         endpoint=ENDPOINT, delay_minutes=0.0,
                         bars=[Bar(ts=_at(0), open=9, high=9, low=9, close=9,
                                   volume=9)], served_at=_at(31))
    web = bb.load_bars("TSLA", "5m", "webull", as_of=_at(40), sessions=1)
    sa = bb.load_bars("TSLA", "5m", "stockanalysis", as_of=_at(40), sessions=1)
    assert [b.close for b in web] == [9] and [b.close for b in sa] == [1.5]


def test_the_recorded_aggregate_disagreed_with_its_own_minutes(tmp_path):
    bb = BarBook(tmp_path)
    minutes = [_bar(i) for i in range(20)]
    _write(bb, minutes, first_seen=_at(21), at=_at(21))
    for b in minutes:
        _final(bb, b, _at(21))
    served = aggregate_bars(minutes, 5, now=_at(21), is_final=lambda ts: True)
    assert len(served.bars) == 4
    bb.record_aggregates(symbol="TSLA", interval="5m", source="webull",
                         endpoint=ENDPOINT, delay_minutes=0.0, bars=served.bars,
                         served_at=_at(21))
    as_of = _at(25)
    recorded_minutes = bb.load_bars("TSLA", "1m", "webull", as_of=as_of, sessions=1)
    recomputed = aggregate_bars(recorded_minutes, 5, now=as_of, is_final=lambda ts: True)
    recorded = bb.load_bars("TSLA", "5m", "webull", as_of=as_of, sessions=1)
    assert [(b.ts, b.open, b.high, b.low, b.close, b.volume) for b in recomputed.bars] \
        == [(b.ts, b.open, b.high, b.low, b.close, b.volume) for b in recorded]


def test_a_replay_read_an_aggregate_before_it_was_served(tmp_path):
    bb = BarBook(tmp_path)
    agg = Bar(ts=_at(0), open=1, high=2, low=0.5, close=1.5, volume=10)
    bb.record_aggregates(symbol="TSLA", interval="5m", source="webull",
                         endpoint=ENDPOINT, delay_minutes=0.0, bars=[agg],
                         served_at=_at(6))
    assert bb.load_bars("TSLA", "5m", "webull", as_of=_at(5.9), sessions=1) == []
    assert len(bb.load_bars("TSLA", "5m", "webull", as_of=_at(6), sessions=1)) == 1


def test_a_seed_treated_a_finalisation_from_the_future_as_served(tmp_path):
    bb = BarBook(tmp_path)
    b = _bar(0)
    _write(bb, [b], first_seen=_at(1.5))
    _final(bb, b, _at(10))
    (early,) = bb.load_seed("TSLA", "webull", as_of=_at(5), sessions=1)
    (late,) = bb.load_seed("TSLA", "webull", as_of=_at(10), sessions=1)
    assert early.final_at is None
    assert late.final_at == _at(10)


def test_the_session_window_counted_a_session_that_had_not_opened(tmp_path):
    # Before Monday's bell the last five sessions end on the Friday.
    before_open = dt.datetime(2026, 9, 28, 8, 0, tzinfo=ET)
    days = session_dates(before_open, 5)
    assert days[-1] == dt.date(2026, 9, 25) and len(days) == 5
    assert dt.date(2026, 9, 28) not in days
    after_open = dt.datetime(2026, 9, 28, 9, 30, tzinfo=ET)
    assert session_dates(after_open, 1) == [dt.date(2026, 9, 28)]
    # a weekend clock reaches back over the closed days to Friday
    sunday = dt.datetime(2026, 9, 27, 12, 0, tzinfo=ET)
    assert session_dates(sunday, 1) == [dt.date(2026, 9, 25)]


def test_the_session_window_bounded_a_load_by_sessions_and_not_by_files(tmp_path):
    bb = BarBook(tmp_path)
    old_day = dt.date(2026, 9, 21)
    old, new = _bar(0, old_day), _bar(0)
    _write(bb, [old], first_seen=OPEN, at=_at(30) - dt.timedelta(days=7))
    _final(bb, old, _at(30) - dt.timedelta(days=7))
    _write(bb, [new])
    _final(bb, new, _at(31))
    assert len(bb.load_bars("TSLA", "1m", "webull", as_of=_at(40), sessions=1)) == 1
    assert len(bb.load_bars("TSLA", "1m", "webull", as_of=_at(40), sessions=5)) == 1
    assert len(bb.load_bars("TSLA", "1m", "webull", as_of=_at(40), sessions=6)) == 2


def test_one_unwritable_row_stopped_the_rest_of_the_batch(tmp_path):
    """The per-row handler and the per-call handler are different guarantees.
    A row whose stamp cannot be compared (naive) fails inside the row loop; the
    rows on either side of it must still be written."""
    bb = BarBook(tmp_path)
    naive = Bar(dt.datetime(2026, 9, 28, 9, 32), 1, 2, 1, 1, 1)
    good = [_bar(0), _bar(1), _bar(3), _bar(4)]
    assert _write(bb, [good[0], good[1], naive, good[2], good[3]], at=_at(60)) == 4
    assert bb.write_failures == 1
    span = [Bar(_at(0), 1, 2, 1, 1, 1), naive, Bar(_at(10), 1, 2, 1, 1, 1)]
    assert bb.record_aggregates(symbol="TSLA", interval="5m", source="webull",
                                endpoint=None, delay_minutes=0.0, bars=span,
                                served_at=_at(60)) == 2
    assert bb.record_closed_bars(symbol="TSLA", interval="5m", source="stockanalysis",
                                 bars=span, at=_at(60)) == 2
    assert bb.write_failures == 3


def test_a_bad_argument_to_a_writer_raised_into_the_cycle(tmp_path):
    """Arguments the call itself rejects (a naive clock, a nonsense interval)
    fail outside the row loop. None of them may raise; each is counted."""
    bb = BarBook(tmp_path)
    b = _bar(0)
    naive_clock = dt.datetime(2026, 9, 28, 10, 0)
    assert bb.record_versions(symbol="TSLA", source="webull", endpoint=None,
                              delay_minutes=0.0, bars=[b], first_seen=naive_clock,
                              at=_at(60)) == 0
    assert bb.record_versions(symbol="TSLA", source="webull", endpoint=None,
                              delay_minutes=0.0, bars=[b], first_seen=_at(60),
                              at=naive_clock) == 0
    assert bb.record_aggregates(symbol="TSLA", interval="5x", source="webull",
                                endpoint=None, delay_minutes=0.0, bars=[b],
                                served_at=_at(60)) == 0
    assert bb.record_aggregates(symbol="TSLA", interval="5m", source="webull",
                                endpoint=None, delay_minutes=0.0, bars=[b],
                                served_at=naive_clock) == 0
    assert bb.record_closed_bars(symbol="TSLA", interval="5x", source="v",
                                 bars=[b], at=_at(60)) == 0
    assert bb.record_closed_bars(symbol="TSLA", interval="5m", source="v",
                                 bars=[b], at=naive_clock) == 0
    assert bb.write_failures == 6
    assert not (tmp_path / "bars").exists()
