"""HELD-WATCH-ACT (17 Nov 2026), the request: ``HeldReader``, the one batched read the engine sends
for the held lots that have no fresh chain quote.

The shared option-snapshot window is the builder's own (240 a minute since R4) and a 429 shuts the
shared breaker for 900 s (CLAUDE.md section 2), so every test here is named after a way the read
could have spent a window the scan needed, gone out uncounted, gone out twice, or handed the exit
stage a price nobody could date. Fakes and a fake clock throughout: no network, no sleeping.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
from types import SimpleNamespace

from tbot.data.held_read import MAX_STAMP_AHEAD_S, HeldRead, held_read_age_s
from tbot.data.webull_chain import (
    SNAPSHOT_REQUESTS_PER_60S,
    SYMBOLS_PER_REQUEST,
    WebullChainBuilder,
)
from tbot.data.webull_held_read import HeldReader
from tests.test_risk_rules import quote

NOW = dt.datetime(2026, 11, 17, 15, 0, 0, tzinfo=dt.UTC)
OCC = "TSLA261204P00360000"
BOUND = 30.0


class Clock:
    def __init__(self) -> None:
        self.wall = NOW
        self.mono = 0.0

    def now(self) -> dt.datetime:
        return self.wall

    def monotonic(self) -> float:
        return self.mono


class Limiter:
    def __init__(self, left: int = 10, log: list | None = None) -> None:
        self.left, self.recorded, self.log = left, [], log if log is not None else []

    def remaining(self, now):
        self.log.append(("remaining", now))
        return self.left

    def record(self, now):
        self.log.append(("record", now))
        self.recorded.append(now)
        self.left -= 1


def answer(occ=OCC, *, bid=8.65, ask=9.20, stamp_age_s=2.0, stamp="aware", received=NOW):
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 12, 4), right="P", strike=360.0, bid=bid,
              ask=ask, last=(bid + ask) / 2)
    if stamp == "aware":
        quote_time = received - dt.timedelta(seconds=stamp_age_s)
    elif stamp == "naive":
        quote_time = (received - dt.timedelta(seconds=stamp_age_s)).replace(tzinfo=None)
    else:
        quote_time = None
    return SimpleNamespace(quote=q, quote_time=quote_time, delay_minutes=0.0)


class Reader:
    """The shared Webull reader's two new methods, scripted."""

    def __init__(self, answers=None, *, hold=None, clock: Clock | None = None, log=None) -> None:
        self.answers, self.hold, self.clock = answers or {}, hold, clock
        self.asked: list[list[str]] = []
        self.log = log if log is not None else []

    def held_hold_reason(self):
        return self.hold

    def held_snapshot(self, symbols):
        self.log.append(("snapshot", list(symbols)))
        self.asked.append(list(symbols))
        if self.clock is not None:
            self.clock.mono += 0.9
        return {s: self.answers[s] for s in symbols if s in self.answers}


def reader_of(reader, limiter, clock=None) -> HeldReader:
    clock = clock or Clock()
    return HeldReader(reader, limiter, max_age_s=BOUND, wall_clock=clock.now,
                      clock=clock.monotonic)


# ====================================================================== the budget
def test_the_exit_read_spent_a_window_the_scan_needed():
    """A full shared window is a skip, said in words, never a request and never a wait."""
    reader = Reader({OCC: answer()})
    limiter = Limiter(left=0)
    result = reader_of(reader, limiter)([OCC])
    assert reader.asked == [] and limiter.recorded == []
    assert result.requests == 0 and result.reads == {}
    assert "no request to spare" in (result.skipped or "")


def test_the_exit_read_was_not_counted_on_the_shared_ledger():
    """The send is counted on the shared limiter BEFORE the request goes, exactly once."""
    log: list = []
    reader = Reader({OCC: answer()}, log=log)
    limiter = Limiter(log=log)
    result = reader_of(reader, limiter)([OCC])
    kinds = [k for k, *_ in log]
    assert kinds == ["remaining", "record", "snapshot"], kinds
    assert len(limiter.recorded) == 1 and result.requests == 1


def test_the_exit_read_sent_two_requests_for_one_cycle():
    """One batched request, at most: a longer list is cut at the request's own size."""
    many = [f"TSLA2612{d:02d}P00{300 + d:03d}000" for d in range(1, SYMBOLS_PER_REQUEST + 6)]
    reader = Reader({})
    limiter = Limiter()
    result = reader_of(reader, limiter)(many)
    assert len(reader.asked) == 1 and len(limiter.recorded) == 1
    assert len(reader.asked[0]) == SYMBOLS_PER_REQUEST and result.requests == 1


def test_the_exit_read_was_counted_on_the_window_the_builder_really_has(tmp_path):
    """Counted on the REAL builder's limiter, at the builder's own cap (240 a minute since R4): one
    request is one entry in that window, and a window the scan has spent is a skip. No number of
    this module's own."""
    builder = WebullChainBuilder(SimpleNamespace(), tmp_path, rate_ledger_dir=tmp_path)
    limiter = builder._snapshot_limiter
    assert limiter.remaining(NOW) == SNAPSHOT_REQUESTS_PER_60S
    reader = Reader({OCC: answer()})
    result = reader_of(reader, limiter)([OCC])
    assert result.requests == 1 and limiter.remaining(NOW) == SNAPSHOT_REQUESTS_PER_60S - 1
    for _ in range(SNAPSHOT_REQUESTS_PER_60S - 1):          # the parallel scan spends the rest
        limiter.record(NOW)
    assert limiter.remaining(NOW) == 0
    asked = len(reader.asked)
    skipped = reader_of(reader, limiter)([OCC])
    assert len(reader.asked) == asked and skipped.requests == 0
    assert "no request to spare" in (skipped.skipped or "")


def test_a_cycle_with_nothing_to_read_spent_a_request():
    reader = Reader({OCC: answer()})
    limiter = Limiter()
    result = reader_of(reader, limiter)([])
    assert reader.asked == [] and limiter.recorded == [] and result.requests == 0


def test_the_exit_read_asked_a_host_whose_breaker_was_open():
    reader = Reader({OCC: answer()}, hold="api.webull: breaker open (400s)")
    limiter = Limiter()
    result = reader_of(reader, limiter)([OCC])
    assert reader.asked == [] and limiter.recorded == []
    assert result.skipped == "api.webull: breaker open (400s)"


def test_a_reader_with_no_exit_read_path_was_asked():
    result = reader_of(SimpleNamespace(), Limiter())([OCC])
    assert result.requests == 0 and "no held read path" in result.skipped


def test_the_reader_raised_into_the_cycle():
    class Boom(Reader):
        def held_snapshot(self, symbols):
            raise RuntimeError("socket on fire")

    result = reader_of(Boom(), Limiter())([OCC])
    assert result.reads == {} and "RuntimeError" in result.skipped


# ================================================================ what a read may carry
def test_a_two_sided_stamped_answer_was_not_priced():
    result = reader_of(Reader({OCC: answer(bid=8.65, ask=9.20, stamp_age_s=2.0)}), Limiter())([OCC])
    read = result.reads[OCC]
    assert read.mark == (8.65 + 9.20) / 2 and read.gap is None
    assert read.received_at == NOW and read.quote.bid == 8.65
    assert result.latency_ms is not None and result.latency_ms >= 0.0


def test_the_quote_of_a_read_carried_no_venue_stamp():
    """A chain quote carries its own stamp (``OptionQuote.quoted_at``); the snapshot row keeps it
    beside the quote. The read's quote must carry it too, or an exit retry's requote cannot be
    compared with the quote in hand (``Engine._requoted`` refuses what it cannot show to be newer)."""
    result = reader_of(Reader({OCC: answer(stamp_age_s=3.0)}), Limiter())([OCC])
    read = result.reads[OCC]
    assert read.stamp_at == NOW - dt.timedelta(seconds=3.0)
    assert read.quote.quoted_at == read.stamp_at, "the read's quote carried no stamp"
    unstamped = reader_of(Reader({OCC: answer(stamp=None)}), Limiter())([OCC]).reads[OCC]
    assert unstamped.quote.quoted_at is None, "a stamp was invented for an unstamped quote"


def test_an_unanswered_contract_was_given_a_price():
    result = reader_of(Reader({}), Limiter())([OCC])
    read = result.reads[OCC]
    assert read.mark is None and read.quote is None and "no two-sided row" in read.gap


def test_a_one_sided_answer_was_given_a_price():
    for bid, ask in ((0.0, 5.0), (5.0, 0.0), (9.0, 8.0)):
        result = reader_of(Reader({OCC: answer(bid=bid, ask=ask)}), Limiter())([OCC])
        assert result.reads[OCC].mark is None, (bid, ask)
        assert result.reads[OCC].gap


def test_an_unstamped_quote_was_given_a_price_by_the_exit_read():
    """``judge_held_quote`` publishes an unstamped mark for the dashboard and says so on its
    ``stamp``; a SALE does not take it, because its age is unknown."""
    result = reader_of(Reader({OCC: answer(stamp=None)}), Limiter())([OCC])
    read = result.reads[OCC]
    assert read.mark is None and "unknown" in read.gap


def test_a_naive_venue_stamp_was_read_as_utc_by_the_exit_read():
    """A naive datetime is an error, not a default to UTC (CLAUDE.md section 1): it is unstamped."""
    result = reader_of(Reader({OCC: answer(stamp="naive")}), Limiter())([OCC])
    read = result.reads[OCC]
    assert read.mark is None and read.stamp_at is None


def test_a_quote_stamped_in_the_future_was_given_a_price():
    result = reader_of(Reader({OCC: answer(stamp_age_s=-120.0)}), Limiter())([OCC])
    assert result.reads[OCC].mark is None


def test_a_quote_older_than_the_exits_bound_was_given_a_price():
    """Thirty-one seconds against the exits' own 30: not a mark, never offered to a sale."""
    result = reader_of(Reader({OCC: answer(stamp_age_s=31.0)}), Limiter())([OCC])
    read = result.reads[OCC]
    assert read.mark is None and "31s" in read.gap
    ok = reader_of(Reader({OCC: answer(stamp_age_s=29.0)}), Limiter())([OCC])
    assert ok.reads[OCC].mark is not None


def test_an_answer_for_another_contract_was_priced_as_this_one():
    other = answer("TSLA261204P00350000")
    result = reader_of(Reader({OCC: other}), Limiter())([OCC])
    assert result.reads[OCC].mark is None and "different contract" in result.reads[OCC].gap


# ===================================================================== the age at decision
def _read(stamp_ahead_s=-2.0, **kw) -> HeldRead:
    stamp = NOW + dt.timedelta(seconds=stamp_ahead_s)
    return HeldRead(occ_symbol=OCC, received_at=NOW, quote=quote(), mark=8.9, stamp_at=stamp, **kw)


def test_the_age_was_taken_at_receipt_and_not_at_the_decision():
    read = _read(stamp_ahead_s=-2.0)
    assert held_read_age_s(read, NOW) == 2.0
    assert held_read_age_s(read, NOW + dt.timedelta(seconds=20)) == 22.0


def test_a_stamp_within_the_bound_ahead_of_the_clock_read_as_age_zero_and_beyond_it_as_unknown():
    assert held_read_age_s(_read(stamp_ahead_s=MAX_STAMP_AHEAD_S), NOW) == 0.0
    assert held_read_age_s(_read(stamp_ahead_s=MAX_STAMP_AHEAD_S + 0.1), NOW) is None


def test_a_clock_that_stepped_back_made_a_quote_younger():
    """Aged from the later of the decision and the receipt: a backwards step cannot make the
    quote younger than it was when it arrived."""
    read = _read(stamp_ahead_s=-10.0)
    assert held_read_age_s(read, NOW - dt.timedelta(seconds=40)) == 10.0


def test_a_stamp_three_seconds_ahead_of_the_clock_was_given_an_age():
    """The bound is 2 s: of 3,110 held-quote observations on 16 and 17 Nov 2026 none was ahead of its
    receipt, so a wider bound bought nothing and gave a wrong clock room to read as 'fresh'."""
    assert MAX_STAMP_AHEAD_S == 2.0
    assert held_read_age_s(_read(stamp_ahead_s=3.0), NOW) is None
    assert held_read_age_s(_read(stamp_ahead_s=1.9), NOW) == 0.0


def test_an_age_was_given_to_a_read_with_no_price_or_no_stamp_or_a_naive_clock():
    assert held_read_age_s(None, NOW) is None
    assert held_read_age_s(dataclasses.replace(_read(), mark=None), NOW) is None
    assert held_read_age_s(dataclasses.replace(_read(), quote=None), NOW) is None
    assert held_read_age_s(dataclasses.replace(_read(), stamp_at=None), NOW) is None
    assert held_read_age_s(_read(), NOW.replace(tzinfo=None)) is None
    naive_stamp = dataclasses.replace(_read(), stamp_at=NOW.replace(tzinfo=None))
    assert held_read_age_s(naive_stamp, NOW) is None
