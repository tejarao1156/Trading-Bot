"""F16 (24 Nov 2026): the market lane, SPY and QQQ one-minute bars, record only.

The lane is one batched request a cycle, after the tick, behind a wall, read by nothing that trades.
Every test here is named after the way it goes wrong, and each was proved red by putting that mistake
back (``HANDOFF.md`` lists the mutants). The real ``WebullQuotes`` runs under every test with a fake SDK
client, so the real parser, the real breaker and the real bar book are exercised; no request leaves the
machine.

The mistakes: a request the cycle waits for for ever; a second request sent beside a hung one; a late
answer written; a yielded or failed cycle written as a flat market; one request per symbol (two a cycle);
a lane that asked while the chain or the TSLA bars reader was held; a delayed feed recorded as real time;
an ETF file that the TSLA panel's glob matches; a bar written to the TSLA file.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import logging
import math
import threading
import time
from pathlib import Path

import pytest

from tbot.data.market_lane import (
    MARKET_CATEGORY,
    MARKET_SOURCES,
    MARKET_SYMBOLS,
    MIN_REQUEST_ROOM_S,
    OWN_CAP_PER_60S,
    MarketBarReader,
    MarketLane,
    MarketLaneGate,
    _WallDeadlineBatch,
    market_lane_allowed,
)
from tbot.data.webull_chain import _RollingRequestLimiter
from tbot.data.webull_quotes import (
    MARKET_BARS_CATEGORY,
    MARKET_BARS_SYMBOLS,
    WebullQuotes,
)
from tbot.market_calendar import ET
from tbot.storage.bar_book import BarBook

DAY = dt.date(2026, 11, 24)                      # a Tuesday; the exchange is open the whole day


def et(h: int, m: int, s: int = 0, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, h, m, s, tzinfo=ET)


class _RateLimited(Exception):
    http_status = 429


class FakeMarket:
    """The SDK's market client. Answers with the closed minutes before ``self.at`` for each symbol."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.at: dt.datetime = et(10, 30)
        self.raises: Exception | None = None
        self.delay: dict[str, object] = {"SPY": 0, "QQQ": 0}
        self.skip: set[str] = set()
        self.block: threading.Event | None = None        # a request that hangs until released
        self.entered = threading.Event()
        self.base = {"SPY": 500.0, "QQQ": 400.0}

    def get_batch_history_bar(self, symbols, category, timespan, count="200",
                              real_time_required=None, trading_sessions=None,
                              start_time=None, end_time=None):
        self.calls.append({"symbols": list(symbols), "category": category, "count": int(count),
                           "trading_sessions": trading_sessions, "end_time": end_time})
        self.entered.set()
        if self.block is not None:
            self.block.wait(30)
        if self.raises is not None:
            raise self.raises
        at = self.at.astimezone(ET)
        last_closed = at.replace(second=0, microsecond=0) - dt.timedelta(minutes=1)
        first = et(9, 30, day=at.date())
        n = min(int(count), int((last_closed - first).total_seconds() // 60) + 1)
        groups = []
        for sym in symbols:
            if sym in self.skip:
                continue
            rows = []
            for i in range(n):
                ts = last_closed - dt.timedelta(minutes=n - 1 - i)
                px = self.base[sym] + (ts - first).total_seconds() / 60 * 0.01
                rows.append({"timestamp": int(ts.timestamp() * 1000), "open": px, "high": px + 0.05,
                             "low": px - 0.05, "close": px, "volume": 1000.0,
                             "trading_session": "RTH"})
            g = {"symbol": sym, "result": rows}
            if self.delay.get(sym) is not None:
                g["delay_minutes"] = self.delay[sym]
            groups.append(g)
        return {"result": groups}


class Rig:
    def __init__(self, tmp_path: Path, *, deadline_s: float = 5.0, own_cap: int = OWN_CAP_PER_60S,
                 chain_hold=None, tsla_hold=None) -> None:
        self.market = FakeMarket()
        self.quotes = WebullQuotes(app_key="k", app_secret="s")
        self.quotes._market_api = self.market
        self.quotes._wall_clock = lambda: self.cycle_at + dt.timedelta(seconds=17)
        self.cycle_at = et(10, 30)
        self.tmp = tmp_path
        self.ledger = tmp_path / "rate"
        self.recorder = BarBook(tmp_path)
        self.gate = MarketLaneGate(
            self.ledger, chain_hold=chain_hold, tsla_bars_hold=tsla_hold,
            own_hold=self.quotes.market_bars_breaker_reason, own_cap=own_cap)
        self.wall = _WallDeadlineBatch(self.quotes, deadline_s=deadline_s)
        self.lane = MarketLane(quotes=self.quotes, recorder=self.recorder, gate=self.gate,
                               wall=self.wall)

    def cycle(self, at: dt.datetime | None = None, **kw) -> dict:
        if at is not None:
            self.cycle_at = at
        self.market.at = self.cycle_at
        return self.lane.run_cycle(self.cycle_at, **kw)

    def lines(self, symbol: str, kind: str | None = None, *, source: str | None = None,
              day: dt.date = DAY) -> list[dict]:
        path = self.recorder.path_for(source or MARKET_SOURCES[symbol], day)
        if not path.exists():
            return []
        out = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
        return [r for r in out if kind is None or r["kind"] == kind]


@pytest.fixture()
def rig(tmp_path):
    return Rig(tmp_path)


# ------------------------------------------------------------------------- the request
def test_the_market_lane_sent_two_requests_for_two_symbols(rig):
    """One cycle is ONE request carrying both symbols (the old per-symbol lane sent two), and the
    first request after a boot asks for the history."""
    out = rig.cycle()

    assert len(rig.market.calls) == 1, f"{len(rig.market.calls)} requests for two symbols"
    call = rig.market.calls[0]
    assert call["symbols"] == ["SPY", "QQQ"] and call["category"] == "US_ETF"
    assert call["count"] == 1200 and call["trading_sessions"] is None and call["end_time"] is None
    assert out["asked"] is True and out["answered"] is True and out["yielded"] is False
    for sym in MARKET_SYMBOLS:
        assert rig.lines(sym, "version"), f"{sym} recorded no bar"


def test_the_lane_lists_and_the_readers_lists_disagreed():
    """``market_lane`` never imports the reader (only the application may), so its copy of the two
    symbols and the category is held equal to the reader's here."""
    assert MARKET_SYMBOLS == MARKET_BARS_SYMBOLS == ("SPY", "QQQ")
    assert MARKET_CATEGORY == MARKET_BARS_CATEGORY == "US_ETF"
    assert set(MARKET_SOURCES) == set(MARKET_SYMBOLS)
    assert MARKET_SOURCES == {"SPY": "webull-SPY", "QQQ": "webull-QQQ"}


def test_the_second_cycle_asked_for_the_minutes_it_missed_and_not_the_history(rig):
    rig.cycle(et(10, 30))
    rig.cycle(et(10, 31))
    rig.cycle(et(10, 34))                      # three cycles missed: the batch asks for what it needs
    assert [c["count"] for c in rig.market.calls] == [1200, 10, 10]
    assert len(rig.market.calls) == 3, "more than one request a cycle"


def test_a_symbol_that_was_missing_from_the_answer_starved_its_own_catch_up(rig):
    """QQQ's group is missing from the first answer: the next batch must still ask for the history
    QQQ never got, though SPY alone would only need ten minutes."""
    rig.market.skip = {"QQQ"}
    rig.cycle(et(10, 30))
    assert rig.lines("SPY", "version") and not rig.lines("QQQ", "version")
    rig.market.skip = set()
    rig.cycle(et(10, 31))
    assert rig.market.calls[1]["count"] == 1200, rig.market.calls[1]
    assert rig.lines("QQQ", "version"), "QQQ never caught up"


def test_the_market_lane_sent_a_second_request_after_a_failed_batch(rig):
    """A failed first request is cached as "no answer" for both books: no request for the second."""
    rig.market.raises = RuntimeError("boom")
    out = rig.cycle()
    assert len(rig.market.calls) == 1, "the second book sent its own request"
    assert out["asked"] is True and out["answered"] is False


def test_the_market_reader_was_asked_for_another_symbol_or_a_page(rig):
    reader = rig.lane.reader
    reader.begin_cycle(et(10, 30))
    assert reader.stock_bars_fetch("TSLA", 10, now=et(10, 30)) is None
    assert reader.stock_bars_fetch("SPY", 10, now=et(10, 30), end_time=et(10, 0)) is None
    assert rig.market.calls == []


def test_a_session_of_cycles_sent_one_request_each_and_healed_after_a_429(tmp_path):
    """Sixty cycles of a session through the real reader, breaker, gate and books: one request each
    while the lane is open; ONE rejected request on an HTTP 429, then nothing for 900 s (fifteen
    cycles, each a recorded hole with its reason); then one request that asks for the minutes it missed
    and writes them. At the end the tape has every minute once, final, and the two files agree."""
    rig = Rig(tmp_path)
    start = et(10, 0)
    sent_by_cycle: dict[int, int] = {}
    reasons: dict[int, str] = {}
    for k in range(60):
        at = start + dt.timedelta(minutes=k)
        before = len(rig.market.calls)
        if k == 10:
            rig.market.raises = _RateLimited("too many requests")
        elif k == 11:
            rig.market.raises = None
        rig.cycle(at)
        rig.quotes._clock = lambda t=at: t.timestamp()          # the breaker's own clock follows the cycle
        sent_by_cycle[k] = len(rig.market.calls) - before
        serve = rig.lines("QQQ", "serve")
        if serve and serve[-1]["request"]["answered"] is False:
            reasons[k] = serve[-1]["request"]["problem"]
    open_cycles = [k for k, n in sent_by_cycle.items() if n == 1]
    assert all(n <= 1 for n in sent_by_cycle.values()), "more than one request in a cycle"
    assert sent_by_cycle[10] == 1                                # the one rejected request
    held = [k for k in range(11, 60) if sent_by_cycle[k] == 0]
    assert held and held[0] == 11, held
    assert all("429" in reasons[k] for k in held if k in reasons), reasons
    healed = min(k for k in range(11, 60) if sent_by_cycle[k] == 1)
    assert 24 <= healed <= 27, (healed, held)                    # 900 s later: about fifteen cycles
    asked = [c["count"] for c in rig.market.calls]
    assert asked[0] == 1200 and max(asked[1:]) >= 15 and asked[-1] <= 20, asked
    for sym in MARKET_SYMBOLS:
        versions = rig.lines(sym, "version")
        stamps = sorted({r["bar_ts"] for r in versions})
        assert len(stamps) == len(versions), "a bar was recorded twice"
        minutes = [dt.datetime.fromisoformat(t) for t in stamps]
        gaps = [b - a for a, b in itertools.pairwise(minutes) if b - a != dt.timedelta(minutes=1)]
        assert gaps == [], f"{sym}: a hole stayed in the tape after the lane healed: {gaps}"
    assert open_cycles[0] == 0


# ----------------------------------------------------------------------- unknown is unknown
def test_a_failed_market_request_was_recorded_as_flat(rig):
    """A failed request writes no bar: no zero, no carry-forward of an old close. It writes one
    ``serve`` line per symbol saying the request was asked and not answered, with the reason."""
    rig.market.raises = RuntimeError("boom")
    rig.cycle()
    for sym in MARKET_SYMBOLS:
        assert rig.lines(sym, "version") == [] and rig.lines(sym, "final") == []
        serve = rig.lines(sym, "serve")
        assert len(serve) == 1 and serve[0]["request"]["answered"] is False
        assert serve[0]["request"]["problem"], "the failure said nothing"


def test_a_yielded_market_cycle_wrote_a_bar(tmp_path):
    """The gate says no (the TSLA chain is held): no request, no bar, and the book writes a
    ``serve`` line that says why, so a hole in the tape is a stated hole."""
    rig = Rig(tmp_path, chain_hold=lambda: "3 consecutive failures on the shared reader")
    out = rig.cycle()

    assert rig.market.calls == [] and out["yielded"] is True and out["asked"] is False
    for sym in MARKET_SYMBOLS:
        assert rig.lines(sym, "version") == []
        serve = rig.lines(sym, "serve")
        assert len(serve) == 1 and serve[0]["request"]["answered"] is False
        assert "the TSLA chain is held" in serve[0]["request"]["problem"]
    assert not (rig.ledger / "market_bars.json").exists(), "a yielded cycle counted a send"


@pytest.mark.parametrize("which", ["chain", "tsla bars", "own breaker"])
def test_the_market_lane_sent_while_something_was_held(tmp_path, which):
    """The lane yields to the TSLA chain, the TSLA bars reader and its own breaker. It never waits
    and never retries: one yielded cycle is one cycle with no request."""
    holds = {"chain": dict(chain_hold=lambda: "breaker open"),
             "tsla bars": dict(tsla_hold=lambda: "rate limited (HTTP 429)"),
             "own breaker": {}}[which]
    rig = Rig(tmp_path, **holds)
    if which == "own breaker":
        rig.market.raises = _RateLimited("too many requests")
        rig.cycle(et(10, 30))
        assert len(rig.market.calls) == 1 and rig.quotes.market_bars_breaker_reason()
        rig.market.raises = None
    out = rig.cycle(et(10, 31))
    assert len(rig.market.calls) == (1 if which == "own breaker" else 0)
    assert out["yielded"] is True


def test_the_market_lane_sent_with_its_own_window_spent(tmp_path):
    rig = Rig(tmp_path, own_cap=1)
    rig.cycle(et(10, 30))
    assert len(rig.market.calls) == 1
    out = rig.cycle(et(10, 30, 10))                 # ten seconds later: the one allowed send is in the window
    assert len(rig.market.calls) == 1 and out["yielded"] is True
    serve = rig.lines("SPY", "serve")[-1]
    assert "own request window is spent" in serve["request"]["problem"]


def test_a_gate_callback_that_raised_was_read_as_free(tmp_path):
    def boom():
        raise RuntimeError("no")

    gate = MarketLaneGate(tmp_path / "rate", chain_hold=boom)
    assert "could not be read" in gate.check(et(10, 30))
    assert MarketLaneGate(tmp_path / "rate2").check(et(10, 30)) is None


def test_the_market_lane_counted_the_option_window(tmp_path):
    """The option snapshot is a different endpoint: a full option window must not hold the lane
    (the old watcher's check of it cost 1.9% of its cycles for nothing)."""
    full = _RollingRequestLimiter(240, tmp_path / "rate" / "option_snapshot.json")
    for _ in range(240):
        full.record(et(10, 30))
    rig = Rig(tmp_path)
    out = rig.cycle(et(10, 30))
    assert out["asked"] is True and len(rig.market.calls) == 1


def test_the_market_lane_wrote_the_chains_request_ledger(tmp_path):
    rig = Rig(tmp_path)
    before = sorted(p.name for p in rig.ledger.glob("*")) if rig.ledger.exists() else []
    rig.cycle(et(10, 30))
    names = sorted(p.name for p in rig.ledger.glob("*.json"))
    assert names == ["market_bars.json"], (before, names)


# ---------------------------------------------------------------------------- the wall
def test_a_hung_market_request_held_the_loop(tmp_path):
    """The venue client's timeouts bound single socket steps, not a DNS lookup or a trickle of
    bytes. A request that never answers must cost the cycle its deadline and no more."""
    rig = Rig(tmp_path, deadline_s=0.15)
    rig.market.block = threading.Event()
    try:
        started = time.monotonic()
        out = rig.cycle()
        elapsed = time.monotonic() - started
        assert elapsed < 2.0, f"the cycle waited {elapsed:.1f} s for a hung request"
        assert out["asked"] is True and out["answered"] is False
        assert "no answer in" in rig.lines("SPY", "serve")[-1]["request"]["problem"]
        assert rig.lines("SPY", "version") == []
    finally:
        rig.market.block.set()


def test_the_wall_followed_the_room_the_cycle_had_left(tmp_path):
    rig = Rig(tmp_path, deadline_s=30.0)
    rig.market.block = threading.Event()
    try:
        started = time.monotonic()
        rig.cycle(room_s=2.6)                        # 2.6 s of room, 1 s margin: 1.6 s of wait
        assert 1.2 < time.monotonic() - started < 4.0
    finally:
        rig.market.block.set()


def test_a_second_market_request_was_sent_while_the_first_still_hung(tmp_path):
    rig = Rig(tmp_path, deadline_s=0.1)
    rig.market.block = threading.Event()
    try:
        rig.cycle(et(10, 30))
        assert rig.market.entered.wait(2) and len(rig.market.calls) == 1
        out = rig.cycle(et(10, 31))
        out2 = rig.cycle(et(10, 32))
        assert len(rig.market.calls) == 1, "a second request was sent beside the hung one"
        assert out["answered"] is False and out2["answered"] is False
        assert "still in flight" in rig.lines("QQQ", "serve")[-1]["request"]["problem"]
    finally:
        rig.market.block.set()


def test_a_late_market_answer_was_written(tmp_path):
    """The abandoned request answers after the loop moved on. Its answer is discarded: nothing from
    it is written, and the next cycle asks again, for itself, at its own clock."""
    rig = Rig(tmp_path, deadline_s=0.1)
    rig.market.block = threading.Event()
    rig.cycle(et(10, 30))
    assert rig.market.entered.wait(2)
    rig.market.block.set()                           # the hung request now answers with real rows
    for t in threading.enumerate():
        if t.name == "market-lane-bars":
            t.join(2)
    assert rig.lines("SPY", "version") == [] and rig.lines("QQQ", "version") == []

    rig.market.block = None
    out = rig.cycle(et(10, 31))
    assert len(rig.market.calls) == 2 and out["answered"] is True
    assert rig.lines("SPY", "version") and rig.lines("QQQ", "version")


def test_the_market_lane_ran_with_under_two_seconds_left(rig):
    """With under ``MIN_REQUEST_ROOM_S`` the lane sends nothing and writes nothing (no serve line)."""
    assert MIN_REQUEST_ROOM_S == 2.0
    out = rig.cycle(room_s=1.9)
    assert rig.market.calls == [] and "skipped" in out
    assert rig.lines("SPY") == [] and rig.lines("QQQ") == []
    rig.cycle(et(10, 31), room_s=2.0)
    assert len(rig.market.calls) == 1


@pytest.mark.parametrize("room", [None, math.inf, math.nan, "soon", True, -math.inf])
def test_a_room_that_was_not_a_number_was_read_as_zero(tmp_path, room):
    """No limit is not zero: ``None``, infinity, NaN, a string and a bool are no limit and the lane
    asks. (A negative infinity is a number, and it is no room.)"""
    rig = Rig(tmp_path)
    out = rig.cycle(room_s=room)
    if room == -math.inf:
        assert rig.market.calls == [] and "skipped" in out
    else:
        assert len(rig.market.calls) == 1 and out["asked"] is True


def test_the_market_lane_raised_into_the_cycle(rig, caplog):
    def boom(now):
        raise RuntimeError("the gate broke")

    rig.gate.check = boom                           # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR, logger="tbot.data.market_lane"):
        assert rig.cycle() == {"error": True}
    assert any("the cycle failed" in r.getMessage() for r in caplog.records)


def test_a_naive_cycle_clock_was_guessed(rig):
    out = rig.lane.run_cycle(dt.datetime(2026, 11, 24, 10, 30))
    assert rig.market.calls == [] and "skipped" in out


# ----------------------------------------------------------------------------- the session
@pytest.mark.parametrize(("when", "expect"), [
    (et(9, 29, 59), False), (et(9, 30), True), (et(15, 59), True), (et(16, 4, 59), True),
    (et(16, 5), False), (et(8, 0), False), (et(20, 0), False),
    (et(12, 0, day=dt.date(2026, 11, 26)), False),           # Thanksgiving
    (et(12, 0, day=dt.date(2026, 11, 28)), False),           # a Saturday
    (et(12, 59, day=dt.date(2026, 11, 27)), True),           # the early close: bell at 13:00
    (et(13, 4, 59, day=dt.date(2026, 11, 27)), True),
    (et(13, 5, day=dt.date(2026, 11, 27)), False),
    (et(14, 0, day=dt.date(2026, 11, 27)), False),
])
def test_the_market_lane_asked_outside_the_session(tmp_path, when, expect):
    """From the exchange calendar alone, never a hard-coded clock: closed days, weekends and the
    13:00 early close are read from it. A few minutes after the bell stay in for the book's own
    finalising request."""
    rig = Rig(tmp_path)
    rig.cycle(when)
    assert (len(rig.market.calls) == 1) is expect, when


# ----------------------------------------------------------------------- the record's labels
def test_a_delayed_market_bar_was_recorded_under_the_real_time_label(tmp_path):
    """A feed that declares a delay is recorded under its own label, so a reader of the real-time
    tier can never pick it up (the book's rule, held for the new sources)."""
    rig = Rig(tmp_path)
    rig.market.delay = {"SPY": 15, "QQQ": 0}
    rig.cycle()
    assert rig.lines("SPY", "version") == [], "a 15-minute-old bar was recorded as real time"
    delayed = rig.lines("SPY", "version", source="webull-SPY-delayed")
    assert delayed and all(r["delay_minutes"] == 15 for r in delayed)
    assert rig.lines("QQQ", "version"), "the real-time symbol lost its file"
    assert rig.lines("QQQ", "version", source="webull-QQQ-delayed") == []


def test_a_feed_with_no_declared_delay_was_recorded_as_real_time(tmp_path):
    rig = Rig(tmp_path)
    rig.market.delay = {"SPY": None, "QQQ": 0}
    rig.cycle()
    assert rig.lines("SPY", "version") == []
    assert rig.lines("SPY", "version", source="webull-SPY-delayed")


def test_the_market_lane_wrote_to_the_tsla_bar_file(tmp_path):
    """Only ``webull-SPY-*`` and ``webull-QQQ-*`` exist after a session of cycles, each file holds
    its own symbol, and the TSLA bar book's file name never appears."""
    rig = Rig(tmp_path)
    for k in range(4):
        rig.cycle(et(10, 30 + k))
    names = sorted(p.name for p in (tmp_path / "bars").glob("*"))
    assert names == [f"webull-QQQ-{DAY}.jsonl", f"webull-SPY-{DAY}.jsonl"], names
    for sym in MARKET_SYMBOLS:
        records = rig.lines(sym)
        assert records and {r["symbol"] for r in records if "symbol" in r} == {sym}
        assert {r["source"] for r in records} == {MARKET_SOURCES[sym]}


def test_an_etf_file_matched_the_tsla_panel_glob(tmp_path):
    """The dashboard's TSLA bars panel globs ``webull-????-??-??.jsonl``; the two new files must
    not match it, or the panel would draw a SPY serve line as TSLA's."""
    rig = Rig(tmp_path)
    rig.cycle()
    root = tmp_path / "bars"
    assert list(root.glob("webull-????-??-??.jsonl")) == []
    from tbot.web.api import _read_bars_serve

    _read_bars_serve(root)                          # reading the folder must not raise or pick them up


def test_a_market_bars_final_stamp_preceded_the_request_that_confirmed_it(tmp_path):
    """A fact a later reader depends on (F16 brief, section 5.5): the lane runs AFTER the tick, so a
    ``final`` line's ``final_at`` (the CYCLE clock) is earlier than ``confirmed_by`` (the instant the
    request that confirmed it left). A reader that treats ``final_at <= t`` as "the bot held the bar at
    t" looks ahead by that gap, about 17 s here; it must use ``confirmed_by``."""
    rig = Rig(tmp_path)
    for k in range(4):
        rig.cycle(et(10, 30 + k))
    finals = rig.lines("QQQ", "final")
    assert finals, "no bar became final"
    for rec in finals:
        final_at = dt.datetime.fromisoformat(rec["final_at"])
        confirmed_by = dt.datetime.fromisoformat(rec["confirmed_by"])
        assert confirmed_by - final_at == dt.timedelta(seconds=17), rec


# ------------------------------------------------------------------- the switch and the pin
CFG = {"market_reading_enabled": True, "data_dir": "/somewhere"}
PAPER: dict[str, str] = {}


class _Reader:
    def market_bars_fetch(self, *a, **k): ...

    def market_bars_breaker_reason(self): ...


def test_the_market_lane_ran_off_the_switch():
    assert market_lane_allowed(CFG, PAPER) == (True, "")
    for odd in (False, None, 1, 0, "true", "false", 1.0):
        ok, why = market_lane_allowed({**CFG, "market_reading_enabled": odd}, PAPER)
        assert ok is False and "not true" in why, odd
    ok, _why = market_lane_allowed({"data_dir": "/x"}, PAPER)
    assert ok is False, "a missing switch read as on"


def test_the_market_lane_ran_with_real_money_credentials():
    for env in ({"HOOD_USERNAME": "set"}, {"IBKR_ACCOUNT": "set"}):
        ok, why = market_lane_allowed(CFG, env)
        assert ok is False and "credentials" in why, env


def test_the_prod_profile_ran_the_market_lane():
    for env in ({"TBOT_PROFILE": "prod"}, {"TBOT_PROFILE": "production"}):
        ok, why = market_lane_allowed(CFG, env)
        assert ok is False and "prod" in why, env


def test_a_reporting_process_asked_the_venue_for_market_bars():
    ok, why = market_lane_allowed(CFG, PAPER, read_only=True)
    assert ok is False and "reporting process" in why


def test_the_market_lane_fell_back_to_the_real_home():
    for cfg in ({"market_reading_enabled": True}, {"market_reading_enabled": True, "data_dir": ""},
                {"market_reading_enabled": True, "data_dir": None}):
        ok, why = market_lane_allowed(cfg, PAPER)
        assert ok is False and "data folder" in why, cfg


def test_the_market_lane_ignored_the_bars_switch():
    """``TBOT_WEBULL_BARS`` off means no bars request from anyone. ``shadow`` and ``on`` ask."""
    assert market_lane_allowed(CFG, PAPER, bars_mode="off")[0] is False
    assert "TBOT_WEBULL_BARS" in market_lane_allowed(CFG, PAPER, bars_mode="off")[1]
    assert market_lane_allowed(CFG, PAPER, bars_mode="shadow") == (True, "")
    assert market_lane_allowed(CFG, PAPER, bars_mode="on") == (True, "")


def test_the_market_lane_was_built_with_no_reader_or_a_reader_without_the_lane():
    assert market_lane_allowed(CFG, PAPER, reader=None)[0] is False
    assert market_lane_allowed(CFG, PAPER, reader=object())[0] is False
    assert market_lane_allowed(CFG, PAPER, reader=_Reader()) == (True, "")


def test_the_market_lane_placed_an_order_or_named_one():
    """The lane's module imports no broker, no order type and no risk engine, and holds no order
    word: it reads bars and writes bar files."""
    import ast

    import tbot.data.market_lane as ml

    tree = ast.parse(Path(ml.__file__).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not [m for m in imported if m.startswith(("tbot.broker", "tbot.engine", "tbot.risk",
                                                      "tbot.paper_trading", "webull"))], imported
    # `tbot.data.webull_quotes` is the reader: only the application joins it to the lane
    assert "tbot.data.webull_quotes" not in imported
    words = ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
             | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)})
    assert not words & {"OrderIntent", "place_order", "cancel_order", "TradeClient", "submit"}
    assert ".submit(" not in Path(ml.__file__).read_text()


def test_the_wall_wrapper_was_a_thread_pool():
    """``threading.Thread`` and ``threading.Event`` only (an executor's name fails the r17 guard)."""
    import tbot.data.market_lane as ml

    text = Path(ml.__file__).read_text()
    assert "ThreadPool" not in text and "concurrent.futures" not in text


def test_the_batch_reader_was_built_with_the_default_wall_and_no_state_leaked_across_cycles(rig):
    reader = MarketBarReader(rig.quotes)
    reader.begin_cycle(et(10, 30), hold="held")
    assert reader.bar_breaker_reason() == "held"
    reader.begin_cycle(et(10, 31))
    assert reader.bar_breaker_reason() is None
