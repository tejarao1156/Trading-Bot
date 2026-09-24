"""The closed-market chain backoff was tested only where nothing called it.

Blind run W1, survivor 5 (E1-13). ``tests/test_the_closed_market_backoff.py``
exercises ``_chain_due`` on an ``Engine.__new__`` instance, so the half of the
feature that lives in ``tick`` -- the ``fetched_chain`` guard that decides
whether a cycle re-stamps ``_last_chain_at`` and notes the spot trail -- had no
behavioural test at all. The audit measured it: changing

    if snapshot is not None and fetched_chain:

to ``if snapshot is not None:`` left the full suite green, and so did deleting
the ``self._last_chain_at = now`` line.

What either mutation does on a real weekend:

* Dropping the guard re-stamps ``_last_chain_at`` on every *skipped* cycle, so
  the 15-minute clock restarts every 60 seconds and never expires. The book
  stays frozen at the first closed-market fetch until the open, and the spot
  trail fills with copies of one price, which reads to the exit's trend test
  as a dense, flat market rather than as no measurement.
* Deleting the stamp leaves ``_last_chain_at`` at ``None`` for ever, so every
  closed cycle refetches and the ~88,000-request weekend the backoff was built
  to remove comes back silently.

The current code is correct. These tests drive ``tick`` end to end on a closed
Saturday and an open Monday so that either mutation now fails the build, and
so that the guard is proven not to suppress a single in-session fetch.
"""
import datetime as dt

from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote, occ_symbol
from tbot.engine import Engine
from tbot.market_calendar import ET, session_for
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio

# Saturday: no session at all, so every cycle is a closed-market cycle.
SATURDAY = dt.datetime(2026, 9, 19, 12, 0, tzinfo=ET)
# Monday mid-session, well clear of both bells.
MONDAY = dt.datetime(2026, 9, 21, 11, 0, tzinfo=ET)

POLL_S = 900.0


def _quote(strike: float) -> OptionQuote:
    expiry = dt.date(2026, 10, 16)
    return OptionQuote(
        occ_symbol=occ_symbol("TSLA", expiry, "C", strike), root="TSLA",
        expiry=expiry, right="C", strike=strike,
        bid=1.0, ask=1.1, bid_size=10, ask_size=10, last=1.05, volume=10,
        open_interest=10, iv=0.5, delta=0.4, gamma=0.01, theta=-0.1, vega=0.1)


class _Chain:
    """A chain source that counts every call and can be told to fail."""

    def __init__(self, spots=None, fail_first: int = 0, quotes=None):
        self.calls: list[dt.datetime] = []
        self._spots = list(spots or [])
        self._fail_first = fail_first
        self._quotes = list(quotes or [])

    def __call__(self, now: dt.datetime) -> ChainSnapshot:
        self.calls.append(now)
        if len(self.calls) <= self._fail_first:
            raise TimeoutError("chain host did not answer")
        spot = self._spots[len(self.calls) - 1] if self._spots else 364.37
        return ChainSnapshot(source="cboe", snapshot_ts=now, ingest_ts=now,
                             spot=spot, quotes=list(self._quotes))


def _engine(chain: _Chain, at: dt.datetime, *, market_open: bool) -> Engine:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    utc = at.astimezone(dt.UTC)
    reg.get("chain").record_success(utc, content_ts=utc)
    ladder = CapabilityLadder(reg)
    ladder.evaluate(at, market_open=market_open)
    return Engine(
        ladder=ladder, portfolio=Portfolio(starting_cash=500.0),
        broker=SimulatedBroker(clock=at), config=load_config(env={}),
        fetch_news=lambda now: [], fetch_chain=chain,
        propose=lambda *_: [], dry_run=True, exit_rules=ExitRules(),
        closed_chain_poll_s=POLL_S,
    )


def _minutes(start: dt.datetime, calls: list[dt.datetime]) -> list[float]:
    return [(c - start).total_seconds() / 60 for c in calls]


def test_the_fixtures_are_the_sessions_they_claim_to_be():
    """Every other test here is meaningless if Saturday were a session."""
    assert session_for(SATURDAY.date()) is None
    s = session_for(MONDAY.date())
    assert s is not None and s.contains(MONDAY)


def test_a_skipped_closed_market_cycle_restarted_the_backoff_clock():
    """The dropped-guard mutation: the 15-minute backoff never expired.

    Sixty-second cycles for sixteen minutes of a Saturday. The book must be
    fetched on the first cycle and again at fifteen minutes -- no more, no
    fewer. With the guard dropped every skipped cycle re-stamps the clock, the
    fetch at minute 15 never comes, and the list is ``[0]``. With the stamp
    deleted the clock never starts and the list is every minute.
    """
    chain = _Chain()
    e = _engine(chain, SATURDAY, market_open=False)
    for m in range(17):
        r = e.tick(SATURDAY + dt.timedelta(minutes=m))
        assert not r.market_open

    assert _minutes(SATURDAY, chain.calls) == [0.0, 15.0]
    assert e._last_chain_at == SATURDAY + dt.timedelta(minutes=15)


def test_a_reused_snapshot_was_noted_on_the_spot_trail_as_a_fresh_reading():
    """Copies of one frozen price must not become a measured flat trend.

    Four closed cycles, one real fetch. The trail must hold one reading, so the
    exit's trend test sees *unmeasured* (``None``) rather than *measured flat*
    (``0.0``) -- unknown is not zero. With the guard dropped the trail holds
    four copies of 364.37 and ``trend`` answers ``0.0``.
    """
    chain = _Chain()
    e = _engine(chain, SATURDAY, market_open=False)
    last = SATURDAY
    for m in range(4):
        last = SATURDAY + dt.timedelta(minutes=m)
        e.tick(last)

    assert len(chain.calls) == 1
    assert len(e.spot_trail._points) == 1
    assert e.spot_trail.trend(last) is None


def test_a_skipped_cycle_still_serves_the_last_book_rather_than_nothing():
    """The other half of the skip: the page must not blank on a closed day.

    The book carries real contracts, because an empty book cannot tell a
    reused snapshot from ``None``: both count zero. With the skip branch
    reading ``snapshot = None`` the skipped cycle reports 0 contracts where the
    fetched one reported 3, and the dashboard's chain panel empties every
    Saturday minute that is not a fetch minute.
    """
    chain = _Chain(quotes=[_quote(350.0), _quote(360.0), _quote(370.0)])
    e = _engine(chain, SATURDAY, market_open=False)
    first = e.tick(SATURDAY)
    snap = e.last_snapshot
    assert snap is not None
    assert first.chain_contracts == 3
    for m in (1, 7, 14):
        later = e.tick(SATURDAY + dt.timedelta(minutes=m))
        assert len(chain.calls) == 1, "the skip must not fetch"
        assert e.last_snapshot is snap
        assert later.chain_contracts == 3
        assert not any(err.startswith("chain:") for err in later.errors)


def test_a_failed_closed_market_fetch_started_the_backoff_as_if_it_had_succeeded():
    """A failed fetch must not buy fifteen minutes of silence.

    The ``snapshot is not None`` half of the guard: the first Saturday fetch
    times out, so there is no book and the clock must not start. The next
    cycle fetches again rather than waiting out a backoff earned by nothing.
    """
    chain = _Chain(fail_first=1)
    e = _engine(chain, SATURDAY, market_open=False)
    r = e.tick(SATURDAY)
    assert any(err.startswith("chain:") for err in r.errors)
    assert e._last_chain_at is None
    e.tick(SATURDAY + dt.timedelta(minutes=1))
    assert _minutes(SATURDAY, chain.calls) == [0.0, 1.0]
    assert e._last_chain_at == SATURDAY + dt.timedelta(minutes=1)


def test_the_guard_never_suppresses_an_in_session_fetch_or_reading():
    """Requirement zero, the other direction: in session nothing is skipped.

    Every open cycle fetches, every fetch is noted, and three readings a
    minute apart give the exit a real, signed trend. A guard that withheld a
    single in-session reading would shorten every trend-extended hold.
    """
    chain = _Chain(spots=[360.0, 361.0, 362.0])
    e = _engine(chain, MONDAY, market_open=True)
    last = MONDAY
    for m in range(3):
        last = MONDAY + dt.timedelta(minutes=m)
        r = e.tick(last)
        assert r.market_open

    assert _minutes(MONDAY, chain.calls) == [0.0, 1.0, 2.0]
    assert len(e.spot_trail._points) == 3
    assert e.spot_trail.trend(last) == (362.0 - 360.0) / 360.0
    assert e._last_chain_at == last
