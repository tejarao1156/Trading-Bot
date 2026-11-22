"""HELD-READ-EVERY-5S (22 Nov 2026): a model of the loop, with the real reader, the real builder and the real
``HeldReader`` over a fake venue and a fake clock. It measures what the build changes, and it says what it does not.

The model: a 60 s cycle. The scan holds the loop for 22 s (it sends 30 requests when the venue is healthy, 3 when it
is timing out and the shared pause is closed). The exit stage runs 14.5 s into the cycle, and the engine's own read
(``HeldReader``) is sent right before it. The idle gap runs from 22 s to 54.5 s (the watch stops 5.5 s before the next
cycle) and the watch ticks every ``held_watch_seconds`` (5 s) while its gate lets it. A timeout costs 3 s of the
clock (the reader's 3 s read timeout). It is a MODEL: one lot, one thread, a venue that answers or times out by a
script. It is not the venue, and the live numbers (5.7 ticks a held minute at the best) are from the brief, not from here.

Every test is named after a claim the build makes. No network, no sleeping.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

import tbot.data.webull_quotes as wq
from tbot.data.webull_chain import WebullChainBuilder
from tbot.data.webull_held_read import HeldReader
from tests.test_held_read_engine import OCC
from tests.test_the_open_time_breaker import _Clock, _rate_limited, _timeout
from tests.test_webull_quotes import LIVE_ROW

BASE_WALL = dt.datetime(2026, 11, 23, 15, 0, 0, tzinfo=dt.UTC)
TIMEOUT_COST_S = 3.0
SCAN_OK_REQUESTS = 30
SCAN_SECONDS = 22.0
EXIT_AT = 14.5
IDLE_STOP = 60.0 - 5.5
STEP_S = 5.0


class _Venue:
    """The option-snapshot endpoint. ``outcome(t, n)`` says what the n-th request at time t gets:
    ``None`` (answer), or an exception. A healthy answer is a fresh two-sided quote."""

    def __init__(self, clock: _Clock, outcome) -> None:
        self.clock, self.outcome, self.times = clock, outcome, []

    def get_option_snapshot(self, symbols, category):
        self.times.append(self.clock.t)
        exc = self.outcome(self.clock.t, len(self.times))
        if exc is not None:
            self.clock.t += TIMEOUT_COST_S if "timed out" in str(getattr(exc, "error_msg", "")) else 0.2
            raise exc
        stamp = BASE_WALL + dt.timedelta(seconds=self.clock.t - 2.0)
        self.clock.t += 0.3
        return [dict(LIVE_ROW, symbol=s, bid="7.00", ask="7.20", price="7.00",
                     quote_time=int(stamp.timestamp() * 1000)) for s in symbols]


def _simulate(tmp_path: Path, minutes: int, outcome, *, keep: bool, scan_outcome=None):
    clock = _Clock(t=0.0)
    venue = _Venue(clock, outcome)
    q = wq.WebullQuotes(app_key="k", app_secret="s")
    q._api = q._instrument_api = q._market_api = venue
    q._clock = clock
    q._wall_clock = lambda: BASE_WALL + dt.timedelta(seconds=clock.t)
    q.set_held_keep_trying(keep)
    b = WebullChainBuilder(q, tmp_path, rate_ledger_dir=tmp_path, snapshot_requests_per_60s=240,
                           clock=clock, wall_clock=q._wall_clock)
    b._scan_requests.append(SCAN_OK_REQUESTS)
    held = HeldReader(q, b._snapshot_limiter, max_age_s=30.0, wall_clock=q._wall_clock, clock=clock)
    scan_log: list[float] = []
    out = {"watch_requests": [], "incycle_requests": 0, "fresh_at_exit": [], "scan_requests": scan_log,
           "scan_extra": [], "scan_venue": [], "ticks": 0, "venue": venue, "q": q,
           "limiter": b._snapshot_limiter}
    for m in range(minutes):
        t0 = 60.0 * m
        clock.t = t0
        # ---- the scan: healthy -> 30 requests on the window; otherwise 3 requests while the shared pause is closed
        if q.breaker_reason() is None:
            for _ in range(3):
                at = q._wall_clock()
                b._snapshot_limiter.record(at)
                scan_log.append(clock.t)
                out["scan_venue"].append(clock.t)
                sent = clock.t
                try:
                    q._client().get_option_snapshot([OCC], "US_OPTION")
                except Exception as exc:
                    q._record_failure(exc, 1, "snapshot", sent=sent)
                    if q.breaker_reason() is not None:
                        break
                else:
                    q._record_success("snapshot", forget=True, sent=sent)
                    for _k in range(SCAN_OK_REQUESTS - 1):
                        b._snapshot_limiter.record(q._wall_clock())
                        scan_log.append(clock.t)
                        out["scan_extra"].append(clock.t)
                    break
        clock.t = max(clock.t, t0 + EXIT_AT)
        # ---- the exit stage: the engine's own read, once
        before = len(venue.times)
        result = held([OCC])
        out["incycle_requests"] += len(venue.times) - before
        read = result.reads.get(OCC)
        out["fresh_at_exit"].append(bool(read is not None and read.mark is not None))
        clock.t = max(clock.t, t0 + SCAN_SECONDS)
        # ---- the idle gap: the watch ticks every 5 s while its gate lets it, and stops 5.5 s before the next cycle
        while clock.t < t0 + IDLE_STOP - 5.0:
            if b.watch_gate_reason() is not None:
                break
            before = len(venue.times)
            b.refresh([OCC], q._wall_clock(), purpose="held", with_stock=False,
                      budget_s=t0 + IDLE_STOP - clock.t, request_worst_s=5.0)
            sent_now = len(venue.times) - before
            out["watch_requests"].append((clock.t, sent_now))
            out["ticks"] += 1 if sent_now else 0
            clock.t += STEP_S
        clock.t = t0 + 60.0
    return out


def _per_minute(events, minutes):
    counts = [0] * minutes
    for t, n in events:
        counts[min(minutes - 1, int(t // 60))] += n
    return counts


def _timeouts_always(t, n):
    return _timeout()


def test_a_held_lot_went_unpriced_during_a_timeout_pause(tmp_path: Path):
    """A host that times out on every request for ten minutes. OFF (row 19): the idle watch stops for the whole gap
    at the first open or counting shared reader, and the in-cycle read climbs its own ladder (30 s, 60 s ...). ON:
    both keep asking. The numbers are the model's."""
    off = _simulate(tmp_path / "off", 10, _timeouts_always, keep=False)
    on = _simulate(tmp_path / "on", 10, _timeouts_always, keep=True)
    off_watch, on_watch = sum(n for _t, n in off["watch_requests"]), sum(n for _t, n in on["watch_requests"])
    print(f"\nMODEL timeout outage, 10 min: held requests OFF watch {off_watch} in-cycle {off['incycle_requests']};"
          f" ON watch {on_watch} in-cycle {on['incycle_requests']}")
    assert on_watch >= 5 * max(1, off_watch)
    assert on["incycle_requests"] >= 10, "the in-cycle read did not ask each cycle"
    per_min = _per_minute(on["watch_requests"], 10)
    assert max(per_min) <= 12, f"the watch's own ceiling of 12 a minute was passed: {per_min}"
    assert min(per_min[1:]) >= 3, f"the watch barely kept trying: {per_min}"


def test_the_held_price_came_back_when_the_host_did(tmp_path: Path):
    """The host times out for 5 minutes, then answers. ON: the first exit stage after the host is back has a fresh
    price. OFF: the held path's own ladder (3 timeouts, then 30 s, 60 s, 120 s ...) keeps the read shut for
    cycles after the host is back."""
    def outage(t, n):
        return _timeout() if t < 300.0 else None

    on = _simulate(tmp_path / "on", 10, outage, keep=True)
    off = _simulate(tmp_path / "off", 10, outage, keep=False)
    first_on = next(i for i, ok in enumerate(on["fresh_at_exit"]) if i >= 5 and ok)
    first_off = next((i for i, ok in enumerate(off["fresh_at_exit"]) if i >= 5 and ok), 99)
    print(f"\nMODEL host back at minute 5: first fresh price at the exit stage ON minute {first_on}, OFF minute {first_off}")
    assert first_on == 5, f"the exit stage right after the host came back had no fresh price: {on['fresh_at_exit']}"
    assert first_on <= first_off


def test_a_rate_limit_answer_was_ignored_by_the_held_read(tmp_path: Path):
    """A 429 on the scan at minute 2, then a healthy venue. OFF: every reader waits 900 s, so the lot is unpriced
    for 15 minutes. ON: the held read waits 60 s and goes back; the scan still waits its 900 s."""
    state = {"fired": False}

    def outcome(t, n):
        if 120.0 <= t < 125.0 and not state["fired"]:
            state["fired"] = True
            return _rate_limited()
        return None

    on = _simulate(tmp_path / "on", 20, outcome, keep=True)
    state["fired"] = False
    off = _simulate(tmp_path / "off", 20, outcome, keep=False)
    gap_on = [i for i, ok in enumerate(on["fresh_at_exit"]) if not ok]
    gap_off = [i for i, ok in enumerate(off["fresh_at_exit"]) if not ok]
    print(f"\nMODEL 429 at minute 2: minutes with no fresh price at the exit stage ON {gap_on}, OFF {gap_off}")
    assert len(gap_on) <= 2 and len(gap_off) >= 10
    assert not [t for t in on["scan_requests"] if 130.0 < t < 1000.0], "the scan was sent inside its 900 s"


def test_the_worst_case_in_any_sixty_seconds_stayed_inside_the_cap(tmp_path: Path):
    """What the held read adds to the window. The scan's own burst is the model's (30 requests at one instant), so the
    held traffic is counted apart: the watch (its ceiling is 12 a minute) and the engine's read with its retry, plus, added
    by hand, two passes of the Sell lane each with its own retry (4). One scan is 33 at its 99th percentile (20 Nov), so
    the figure for one scan in a window is 33 + the held traffic, against the oldest vendor figure in the notes (60) and the
    window's cap (240). Two scans can share one sliding window at its edges (the model's worst case with a flapping venue
    counts both); that figure is printed, held to the cap and not to 60."""
    held_worst = total_worst = 0
    for name, outcome in (("healthy", lambda t, n: None),
                          ("flapping", lambda t, n: _timeout() if (n % 3) else None),
                          ("down", lambda t, n: _timeout())):
        on = _simulate(tmp_path / name, 10, outcome, keep=True)
        scan_venue = sorted(on["scan_venue"])
        held = sorted(on["venue"].times)
        for t in scan_venue:                     # the venue's calls minus the scan's own: what the held read sent
            held.remove(t)
        peak_held = max((sum(1 for r in held if t <= r < t + 60.0) for t in held), default=0)
        everything = sorted(on["venue"].times + on["scan_extra"])
        peak_all = max(sum(1 for r in everything if t <= r < t + 60.0) for t in everything)
        print(f"\nMODEL {name} venue: held requests in the worst 60 s {peak_held}; everything {peak_all}")
        held_worst, total_worst = max(held_worst, peak_held), max(total_worst, peak_all)
    lane = 4
    print(f"MODEL held worst {held_worst} + lane {lane} = {held_worst + lane}; with one scan of 33: {33 + held_worst + lane} "
          f"of the oldest vendor figure 60 and the cap 240; everything, two scans at the edges: {total_worst + lane}")
    assert held_worst <= 12 + 2, "the held read sent more than the watch's ceiling plus the engine's read and its retry"
    assert 33 + held_worst + lane <= 60, "one scan and the held traffic passed the oldest vendor figure (60 a minute)"
    assert total_worst + lane <= 240, "the window's cap was passed"


@pytest.mark.parametrize("keep", [True, False])
def test_the_model_was_not_the_venue(keep, tmp_path: Path):
    """A guard against reading the model as a measurement: it must run, and say so."""
    out = _simulate(tmp_path, 3, lambda t, n: None, keep=keep)
    assert len(out["fresh_at_exit"]) == 3 and all(out["fresh_at_exit"])
