"""The chain fetch ran 139 seconds inside a 60-second cycle, and starved the news.

Every chain source carries its own timeout -- Nasdaq's is 40 seconds -- but
nothing bounded the loop that tries them one after another, so the worst case
was the sum of every source's patience. Measured on the live log, chain fetch
time when it breached the 15s ingest budget:

    min 15.1s   median 27.2s   p90 72.6s   MAX 139.5s

It is worse than a slow cycle. `Engine.run_once` drops the NEWS poll when the
chain has eaten the ingest budget -- deliberately, because a price is
load-bearing and a headline is not -- so an unbounded chain silently starves the
news path. 666 INGEST_SLOW refusals sit on the live ledger, and news is the
binding factor keeping every candidate below its bar: 15% against a 64% need.

This repository has already paid for the same shape once, honouring a crawl
delay with `time.sleep`: 8 of 22 cycles took 601 seconds against a 60-second
budget and the dashboard reported the bot as not running.

Every test here is named after the way that goes wrong.
"""
import datetime as dt
import time

from tbot.data.chain_router import ChainRouter

NOW = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)


def _snap(n=40):
    """A snapshot good enough that the router would happily take it."""
    from tests.test_chain_router import make_snapshot  # type: ignore
    return make_snapshot(n)


def _slow(seconds: float, snap=None):
    def fetch(_now):
        time.sleep(seconds)
        return snap
    return fetch


def test_a_slow_source_cannot_drag_every_later_source_past_the_budget():
    """The defect: sources tried in sequence with no total bound."""
    calls = []

    def quick(name):
        def fetch(_now):
            calls.append(name)
            return None
        return fetch

    router = ChainRouter(
        fetchers=[("slow", _slow(0.30)), ("a", quick("a")), ("b", quick("b"))],
        deadline_s=0.10)
    t0 = time.monotonic()
    router.fetch(NOW)
    elapsed = time.monotonic() - t0

    assert calls == [], (
        f"sources {calls} were asked after the router was already out of time")
    assert elapsed < 1.0, f"the router ran {elapsed:.2f}s against a 0.10s budget"


def test_being_out_of_time_is_recorded_as_skipped_not_as_a_failure():
    """Being out of time is not a verdict on the provider. Marking it failed
    would make a healthy source look dead in the health ladder."""
    sel = ChainRouter(
        fetchers=[("slow", _slow(0.20)), ("never_asked", _slow(0.0))],
        deadline_s=0.05).fetch(NOW)
    skipped = [a for a in sel.attempts if a.name == "never_asked"]
    assert skipped, "the un-asked source was not recorded at all"
    assert skipped[0].skipped is True
    assert "out of time" in (skipped[0].error or "")


def test_the_deadline_is_checked_before_asking_never_after():
    """A source that has not been called cannot overrun. Checking afterwards
    would let one more 40-second source through every single time."""
    started = []
    router = ChainRouter(
        fetchers=[("first", _slow(0.20)),
                  ("second", lambda _n: started.append(1))],
        deadline_s=0.05)
    router.fetch(NOW)
    assert started == [], "the second source was asked after the budget was gone"


def test_a_normal_cycle_is_completely_unaffected():
    """Load-bearing. The ordinary case must still try every source: the router
    exists because a fixed order was measured wrong -- 52 usable quotes of 1,005
    against 4,516 of 4,854 in the same minute."""
    asked = []

    def fetch(name):
        def f(_now):
            asked.append(name)
            return None
        return f

    ChainRouter(fetchers=[("a", fetch("a")), ("b", fetch("b")),
                          ("c", fetch("c"))],
                deadline_s=12.0).fetch(NOW)
    assert asked == ["a", "b", "c"], "a fast cycle stopped trying sources"


def test_the_budget_can_be_switched_off():
    """Zero disables it, so a backtest or a research run is never cut short by
    wall-clock it does not care about."""
    asked = []
    ChainRouter(fetchers=[("slow", _slow(0.10)),
                          ("after", lambda _n: asked.append(1))],
                deadline_s=0.0).fetch(NOW)
    assert asked == [1], "deadline_s=0 still cut the run short"


def test_the_default_fits_inside_the_ingest_budget():
    """12s against the engine's 15s ingest budget, so a normal cycle still has
    room to poll news. A default at or above 15 would guarantee the starvation
    this change exists to stop."""
    assert ChainRouter(fetchers=[]).deadline_s < 15.0
