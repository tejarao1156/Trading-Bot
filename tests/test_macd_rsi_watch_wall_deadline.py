"""N3b (20 Nov 2026): a hard wall deadline on the watcher's bars request.

The mistake (18 Nov 2026, gap 4, 15:26-15:31 ET): the venue client's two timeouts (2 s connect, 3 s
read) bound single socket steps, not DNS, not the number of addresses tried and not a server that
sends a byte every 3 s, so one request can hold the whole loop for minutes. The watcher's request
now runs on its own daemon thread, the loop waits for it at most ``bars_deadline_s`` (and at most
the room the cycle has left), and an abandoned request is never joined, never repeated and never
applied. After N13 the watcher asks only for TSLA's pre-market look, so every test here uses the
pre-market path. Each test is named after the way it goes wrong; each runs the cycle in a helper
thread and joins with a timeout so a failing test cannot hang the suite.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import threading
import time
from pathlib import Path

import pytest
from macd_rsi_watch_support import MON, FakeCore, FakeQuotes, et, history, minutes

from tbot.data.bars import BarSeries
from tbot.data.watch_bars import RequestGate
from tbot.data.webull_quotes import BarFetch
from tbot.shadow_learning.research import macd_rsi_watcher as mrw
from tbot.shadow_learning.research.macd_rsi_watcher import MacdRsiWatcher
from tbot.storage.watch_log import WatchLog

SRC = Path(__file__).resolve().parents[1] / "src" / "tbot"
PRE = et(MON, 8, 30, 10)          # the pre-market: the one time the watcher sends a request
DEADLINE = 0.25


def _bars():
    out = history(lambda ts: 500.0)
    out += minutes(MON, (4, 0), (9, 30), lambda ts: 501.0)
    return out


class HangingQuotes(FakeQuotes):
    """A venue reader whose request does not return until ``release`` is set, like a lookup that
    never ends. Records each call and which thread made it."""

    def __init__(self, bars=None, **kw):
        super().__init__({"TSLA": bars if bars is not None else _bars()}, **kw)
        self.release = threading.Event()
        self.started = threading.Event()
        self.threads: list[threading.Thread] = []
        self.hang = True
        self.raises: Exception | None = None

    def shadow_bars_fetch(self, symbol, count=200, *, now, category="US_STOCK", sessions="RTH"):
        self.threads.append(threading.current_thread())
        self.started.set()
        if self.hang:
            self.release.wait(30)
        if self.raises is not None:
            raise self.raises
        return super().shadow_bars_fetch(symbol, count, now=now, category=category,
                                         sessions=sessions)


def _watcher(tmp_path, quotes, **kw):
    kw.setdefault("bars_deadline_s", DEADLINE)
    return MacdRsiWatcher(quotes=quotes, data_dir=tmp_path,
                          config={"macd_rsi_watch_enabled": True}, env={},
                          gate=RequestGate(tmp_path / "rate"), core_module=FakeCore(), **kw)


def _cycle(watcher, now, *, limit=5.0, **kw):
    """``run_cycle`` in a helper thread, joined with a timeout. Returns ``(summary, seconds)``;
    a cycle that did not return in ``limit`` seconds fails the test instead of hanging it."""
    box: dict = {}

    def run():
        box["out"] = watcher.run_cycle(now, **kw)

    t = threading.Thread(target=run, daemon=True)
    began = time.monotonic()
    t.start()
    t.join(limit)
    assert not t.is_alive(), f"the watcher cycle was still running after {limit} s"
    return box["out"], time.monotonic() - began


@pytest.fixture
def hung():
    quotes = HangingQuotes()
    yield quotes
    quotes.release.set()                      # never leave a worker blocked behind a test


def test_a_hung_watcher_request_held_the_loop_for_minutes(tmp_path, hung):
    """The fake request never returns. The cycle returns within the deadline plus a second, says
    that the request had no answer, and the request thread is a daemon (it cannot hold the
    process either)."""
    watcher = _watcher(tmp_path, hung)
    # the first step of the day asks for the 1,200-bar history: its deadline is the history one
    out, took = _cycle(watcher, PRE)
    assert took < DEADLINE * mrw.HISTORY_DEADLINE_FACTOR + 1.0, took
    assert out["symbols"]["TSLA"]["asked"] is True
    assert "no answer" in out["symbols"]["TSLA"]["skipped"]
    assert "the loop moved on" in out["symbols"]["TSLA"]["skipped"]
    assert hung.started.is_set() and hung.threads[0] is not threading.main_thread()
    assert hung.threads[0].daemon is True


def test_a_second_watcher_request_was_sent_while_the_first_still_hung(tmp_path, hung):
    """While the abandoned request is alive the next cycle sends NO request and says why; once it
    has ended, the next cycle asks again. One thread, never a pile of them."""
    watcher = _watcher(tmp_path, hung)
    _cycle(watcher, PRE)                                       # abandoned at its deadline
    second, _ = _cycle(watcher, PRE + dt.timedelta(seconds=70))
    assert len(hung.threads) == 1, "a second request was sent behind a hung one"
    assert second["symbols"]["TSLA"]["asked"] is False
    assert "still in flight" in second["symbols"]["TSLA"]["skipped"]
    third, _ = _cycle(watcher, PRE + dt.timedelta(seconds=140))
    assert len(hung.threads) == 1
    hung.release.set()                                         # the abandoned request ends
    hung.threads[0].join(2.0)
    hung.hang = False
    fourth, _ = _cycle(watcher, PRE + dt.timedelta(seconds=210))
    assert len(hung.threads) == 2, "the watcher never asked again after the hung request ended"
    assert fourth["symbols"]["TSLA"]["asked"] is True and third["symbols"]["TSLA"]["asked"] is False


def test_a_late_watcher_answer_was_applied_to_a_later_cycle(tmp_path, hung):
    """The request answers AFTER the deadline. That answer is discarded: it is in no book (no
    history, no look) and it did not stand in for the next cycle's own request."""
    watcher = _watcher(tmp_path, hung)
    _cycle(watcher, PRE)
    hung.release.set()
    hung.threads[0].join(2.0)                                  # it answered, late
    assert not hung.threads[0].is_alive()
    assert watcher._pre_history == {} and watcher._premarket_last == {}
    hung.hang = False
    out, _ = _cycle(watcher, PRE + dt.timedelta(seconds=70))
    assert len(hung.threads) == 2, "the late answer was used instead of asking again"
    assert out["symbols"]["TSLA"]["asked"] is True
    assert (MON, "TSLA") in watcher._pre_history               # this answer, on time, is used


def test_the_watcher_deadline_swallowed_a_callers_error(tmp_path):
    """An error the real request raises reaches the cycle's own guard as before: it is recorded as
    the symbol's error, it does not escape, and it was not turned into 'no answer'."""
    quotes = HangingQuotes()
    quotes.hang = False
    for exc in (OSError("socket"), ValueError("now must be timezone-aware")):
        quotes.raises = exc
        watcher = _watcher(tmp_path / type(exc).__name__, quotes)
        out, _ = _cycle(watcher, PRE)
        assert out["symbols"]["TSLA"] == {"error": type(exc).__name__}, out
        assert watcher.last_problem and type(exc).__name__ in watcher.last_problem


def test_the_watcher_deadline_hid_the_breaker_reason(tmp_path):
    """Every other attribute passes through the wrapper: the breaker reason reaches the skip text
    and the application's own reads of the reader are unchanged."""
    quotes = HangingQuotes()
    quotes.hang = False
    quotes.fail = True
    quotes.breaker = "watcher bars: 3 failures in a row; not asking again until 08:35"
    watcher = _watcher(tmp_path, quotes)
    assert watcher._quotes.shadow_bars_breaker_reason() == quotes.breaker
    assert watcher._quotes.calls is quotes.calls            # an arbitrary attribute passes through
    out, _ = _cycle(watcher, PRE)
    assert out["symbols"]["TSLA"]["skipped"] == f"no answer: {quotes.breaker}"


def test_a_watcher_deadline_waited_longer_than_the_room_it_was_given(tmp_path, hung):
    """With 2.3 s left in the cycle the request waits at most 1.3 s (the room less a second), not
    its own five-second deadline."""
    watcher = _watcher(tmp_path, hung, bars_deadline_s=5.0)
    out, took = _cycle(watcher, PRE, room_s=2.3)
    assert 1.0 <= took < 2.2, took
    assert "no answer" in out["symbols"]["TSLA"]["skipped"]
    # no room is no request, not a zero-second request: under 2 s the watcher sends nothing and
    # still runs its local work (the cycle row and the latest file are written)
    quiet = HangingQuotes()
    quiet.hang = False
    watcher = _watcher(tmp_path / "quiet", quiet, bars_deadline_s=5.0)
    out, took = _cycle(watcher, PRE, room_s=1.5)
    assert quiet.calls == [] and took < 1.0
    assert out["symbols"]["TSLA"]["asked"] is False
    assert "under 2 s" in out["symbols"]["TSLA"]["skipped"] and "no request" in \
        out["symbols"]["TSLA"]["skipped"]
    log = WatchLog(tmp_path / "quiet")
    assert [r for r in log.read_day("TSLA", MON) if r["kind"] == "cycle"]
    assert log.read_latest("TSLA")["phase"] == "premarket"
    # the skip is retried after the usual 60 s, not at once and not after five minutes
    again, _ = _cycle(watcher, PRE + dt.timedelta(seconds=30), room_s=50.0)
    assert again["symbols"]["TSLA"]["skipped"] == "not due" and quiet.calls == []
    later, _ = _cycle(watcher, PRE + dt.timedelta(seconds=65), room_s=50.0)
    assert len(quiet.calls) == 1 and later["symbols"]["TSLA"]["asked"] is True


def test_the_watcher_deadline_added_a_request(tmp_path):
    """A healthy fake sees exactly the calls it saw before N3b: the same count and the same
    arguments, with the deadline wrapper in place and without it."""
    def run(root, **kw):
        quotes = HangingQuotes()
        quotes.hang = False
        watcher = _watcher(root, quotes, **kw)
        now = et(MON, 8, 0, 5)
        while now < et(MON, 9, 28):
            _cycle(watcher, now)
            now += dt.timedelta(seconds=60)
        return [(c["symbol"], c["count"], c["category"], c["sessions"], c["now"])
                for c in quotes.calls]

    wrapped = run(tmp_path / "w", bars_deadline_s=8.0)
    plain = run(tmp_path / "p", bars_deadline_s=None)
    assert wrapped == plain and len(wrapped) >= 15


def test_a_history_request_got_the_short_deadline(tmp_path, hung):
    """More than 200 bars is a history request with the longer deadline; the plain deadline is
    for the rest. (The first step of the day asks for 1,200; every later one for 400.)"""
    quotes = mrw._WallDeadlineQuotes(hung, deadline_s=8.0)
    assert quotes._deadline_for(200) == 8.0
    assert quotes._deadline_for(201) == 15.0
    assert quotes._deadline_for(1200) == 15.0
    quotes.room_s = 4.0
    assert quotes._deadline_for(1200) == 3.0           # the room less a second wins
    quotes.room_s = 0.5
    assert quotes._deadline_for(1200) == 0.0           # never negative


def test_an_abandoned_request_was_said_every_cycle_or_not_at_all(tmp_path, hung, caplog):
    """One WARNING per episode (the deadline), not one per cycle while the request hangs; and an
    ERROR, once, when an abandoned request lives past ten minutes (a fake clock)."""
    caplog.set_level(logging.WARNING, logger=mrw.log.name)
    clock = {"t": 0.0}
    quotes = mrw._WallDeadlineQuotes(hung, deadline_s=DEADLINE, clock=lambda: clock["t"])
    kw = dict(now=PRE, category="US_STOCK", sessions="RTH")
    assert quotes.shadow_bars_fetch("TSLA", 100, **kw) is None
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "has not answered in" in warnings[0].getMessage()
    for _ in range(3):                                         # still in flight: silent
        clock["t"] += 100.0
        assert quotes.shadow_bars_fetch("TSLA", 100, **kw) is None
        assert "still in flight" in quotes.last_note and quotes.last_call_started is False
    assert [r for r in caplog.records if r.levelno >= logging.WARNING].__len__() == 1
    clock["t"] += 400.0                                         # 700 s in all
    quotes.shadow_bars_fetch("TSLA", 100, **kw)
    quotes.shadow_bars_fetch("TSLA", 100, **kw)
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "still running after" in errors[0].getMessage()
    hung.release.set()                                          # the episode ends ...
    hung.threads[0].join(2.0)
    hung.hang = False
    assert quotes.shadow_bars_fetch("TSLA", 100, **kw) is not None     # ... and it asks again
    assert quotes.last_call_started is True


def test_a_request_that_landed_as_the_wait_ended_was_lost(tmp_path):
    """A reader that answers right at the deadline is an answer, not an abandonment."""
    class Quick:
        def shadow_bars_fetch(self, symbol, count=200, *, now, category="US_STOCK", sessions="RTH"):
            series = BarSeries(symbol, "1m", [])
            return BarFetch(series=series, delay_minutes=0.0, endpoint="fake",
                            requested_at=now.astimezone(dt.UTC), count=count)

    quotes = mrw._WallDeadlineQuotes(Quick(), deadline_s=2.0)
    got = quotes.shadow_bars_fetch("TSLA", 10, now=PRE)
    assert got is not None and got.endpoint == "fake" and quotes.last_note is None


def test_the_watcher_source_spelled_an_executor_or_the_quotes_module():
    """The watcher uses ``threading.Thread`` and ``threading.Event`` only: a text guard elsewhere
    (``test_r17_same_day_nothing_held``) fails the whole suite on any executor method name, and
    ``test_a_shadow_trade_sent_an_order`` on the quotes module's name or an order token. Said here
    first, so the failure points at this file."""
    path = SRC / "shadow_learning" / "research" / "macd_rsi_watcher.py"
    text = path.read_text()
    for forbidden in (".submit(", "webull_quotes", "ThreadPoolExecutor", "concurrent.futures",
                      "place_order", "/orders", "/order/", "/trade/"):
        assert forbidden not in text, forbidden
    tree = ast.parse(text)
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not {a for a in attrs if a.startswith(("submit_", "place_"))}


def test_a_wall_deadline_pinned_the_watcher_to_a_thread_per_request(tmp_path):
    """Every request is made on a thread of its own, never the loop's, and never more than one at a
    time: ten pre-market cycles on a healthy fake use ten short-lived threads, none left running."""
    quotes = HangingQuotes()
    quotes.hang = False
    watcher = _watcher(tmp_path, quotes)
    now = et(MON, 8, 0, 5)
    for _ in range(12):
        _cycle(watcher, now)
        now += dt.timedelta(seconds=70)
    assert quotes.threads and all(t is not threading.current_thread() for t in quotes.threads)
    time.sleep(0.2)
    assert not [t for t in quotes.threads if t.is_alive()]


def test_a_request_thread_that_could_not_start_took_the_slot_for_ever(tmp_path, monkeypatch):
    """If no thread can be started the slot must be freed and the error must reach the cycle's
    guard; a slot left taken would say "still in flight" until the next restart."""
    quotes = HangingQuotes()
    quotes.hang = False
    watcher = _watcher(tmp_path, quotes)
    real_start = threading.Thread.start

    def refuse(self):
        if self.name == "macd-rsi-watcher-bars":
            raise RuntimeError("can't start new thread")
        return real_start(self)

    monkeypatch.setattr(threading.Thread, "start", refuse)
    out, _ = _cycle(watcher, PRE)
    assert out["symbols"]["TSLA"] == {"error": "RuntimeError"}
    assert quotes.calls == []
    monkeypatch.setattr(threading.Thread, "start", real_start)
    out, _ = _cycle(watcher, PRE + dt.timedelta(seconds=70))
    assert out["symbols"]["TSLA"]["asked"] is True and len(quotes.calls) == 1


def test_a_room_that_was_not_a_number_was_read_as_no_room(tmp_path):
    """Unknown is not zero: a room of NaN, a string or a bool says nothing, so the request is sent
    with its own deadline; it is not read as 'no room' (and does not raise)."""
    for bad in (float("nan"), "soon", True, float("inf"), None):
        quotes = HangingQuotes()
        quotes.hang = False
        watcher = _watcher(tmp_path / repr(bad), quotes)
        out, _ = _cycle(watcher, PRE, room_s=bad)
        assert out["symbols"]["TSLA"]["asked"] is True, bad
        assert len(quotes.calls) == 1, bad


# ------------------------------------------- S2: the documented rollback is the old direct call
def test_the_rollback_argument_still_wrapped_the_reader(tmp_path):
    """``bars_deadline_s=None`` is the documented rollback of N3b: the reader is called directly,
    on the loop's own thread, exactly as before. If that argument ever builds a wrapper (with a
    default deadline, say) this fails: the hung fake request then returns at the deadline instead of
    holding the cycle, and the call runs on a worker thread."""
    quotes = HangingQuotes()
    watcher = _watcher(tmp_path, quotes, bars_deadline_s=None)
    assert watcher._quotes is quotes, "the rollback argument still wrapped the reader"
    box: dict = {}
    loop = threading.Thread(target=lambda: box.update(out=watcher.run_cycle(PRE)), daemon=True)
    loop.start()
    loop.join(1.0)
    try:
        assert loop.is_alive(), "the cycle returned while the request hung: a deadline was applied"
        assert quotes.started.is_set() and quotes.threads == [loop], \
            "the request was not made on the loop's own thread"
    finally:
        quotes.release.set()
        loop.join(5.0)
    assert not loop.is_alive() and box["out"]["symbols"]["TSLA"]["asked"] is True
    # and the default argument is the wrapper (the other half: the rollback is a real switch)
    assert isinstance(_watcher(tmp_path / "d", HangingQuotes(), bars_deadline_s=8.0)._quotes,
                      mrw._WallDeadlineQuotes)


def test_the_room_skip_did_not_survive_the_rollback_argument(tmp_path):
    """The under-2-s skip is N3a's (``room_s``) and is NOT part of the ``bars_deadline_s=None``
    rollback: it stays. Said here so the CLAUDE.md entry does not claim the old behaviour comes
    back in full (S2, 20 Nov review)."""
    quotes = HangingQuotes()
    quotes.hang = False
    watcher = _watcher(tmp_path, quotes, bars_deadline_s=None)
    out, _ = _cycle(watcher, PRE, room_s=1.5)
    assert quotes.calls == [] and "under 2 s" in out["symbols"]["TSLA"]["skipped"]
    out, _ = _cycle(watcher, PRE + dt.timedelta(seconds=70), room_s=None)
    assert len(quotes.calls) == 1 and out["symbols"]["TSLA"]["asked"] is True


def test_the_wall_deadline_clock_was_the_wall_clock(tmp_path):
    """The deadline itself is ``Event.wait`` (monotonic); the injected clock only dates "in flight
    N s" and the ten-minute ERROR. It must still be a monotonic clock: an NTP step on the wall
    clock would print a wrong age and fire or hide that ERROR (S5, 20 Nov review)."""
    import inspect

    default = inspect.signature(mrw._WallDeadlineQuotes.__init__).parameters["clock"].default
    assert default is time.monotonic
    assert mrw._WallDeadlineQuotes(HangingQuotes(), deadline_s=1.0)._clock is time.monotonic
    assert _watcher_clock_of_a_default_watcher(tmp_path) is time.monotonic


def _watcher_clock_of_a_default_watcher(tmp_path):
    watcher = MacdRsiWatcher(quotes=HangingQuotes(), data_dir=tmp_path,
                             config={"macd_rsi_watch_enabled": True}, env={},
                             gate=RequestGate(tmp_path / "rate"))
    return watcher._quotes._clock
