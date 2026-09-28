"""The mistake this file is named after: every one of `ChainRouter.fetch`'s
three win paths -- a source clearing the bar immediately, the best of a
ranked cycle, and the beyond-ceiling fallback (`max_age_s`) -- could pick a
source with nothing anywhere counting it. An operator watching the dashboard
through a run of fallback cycles had no way to see that the SAME source kept
winning by default rather than by measured quality: `ChainAttempt.describe()`
reports one cycle at a time, and nothing accumulated across cycles.

`ChainRouter.source_wins` / `.refusals` fix that, served by `/api/blockers`
as `chain_source_wins` / `chain_refusals` and rendered in the dashboard's
blockers panel. The review of that fix raised one MAJOR finding: the API
route copied those two dicts cross-thread with no lock while the trading
loop mutated them in place every cycle, which is a real race
(`RuntimeError: dictionary changed size during iteration`) -- reproduced
directly below, and closed the same way `.last` and `.agreement` were
already safe, by never mutating them in place at all.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import sys
import threading
import time

import pytest

from tbot.data.chain_router import ChainRouter


@pytest.fixture()
def snap(snapshot):
    return snapshot


def fresh(snap, at):
    """The captured fixture presented as a real-time source stamped just now.

    Same helper as `test_chain_router.py`: the fixture is Cboe's, fifteen
    minutes delayed by construction, so it will not clear the router's
    quality bar unless re-stamped as real-time.
    """
    return dataclasses.replace(
        snap, snapshot_ts=at - dt.timedelta(seconds=60), ingest_ts=at,
        publisher_stamped=True, assumed_delay_s=0.0,
    )


def ancient(snap):
    """The captured fixture, but stamped `data_age_s` a week and a half old.

    `data_age_s` is `(ingest_ts - snapshot_ts)` when `publisher_stamped`
    (true for this fixture) -- fixed at construction, not a function of the
    `now` a later `fetch()` call is given. Pushing `snapshot_ts` back leaves
    a claimed age so far past `max_age_s` (1,200s) that the market
    calendar's floor (`age_at_least_s`, which only ever RAISES a claim, never
    lowers it) cannot bring it back inside the ceiling no matter which `now`
    the test picks.
    """
    return dataclasses.replace(
        snap, snapshot_ts=snap.snapshot_ts - dt.timedelta(days=10))


# --------------------------------------------------------------- the mistake
def test_the_router_fell_back_to_cboe_with_nothing_counting_it(snap):
    """Reproduced with the real beyond-ceiling fallback path: the fixture
    snapshot is a week stale against `now`, no fetcher clears the freshness
    ceiling, and the router falls back to the freshest of them -- flagged
    `beyond_ceiling` in the returned `ChainSelection`, and, before this fix,
    invisible in `ChainRouter.source_wins`.
    """
    stale = ancient(snap)
    r = ChainRouter(fetchers=[("cboe_delayed", lambda now: stale)])
    now = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)
    sel = r.fetch(now)
    assert sel.beyond_ceiling is True
    assert sel.chosen == "cboe_delayed"
    assert r.source_wins == {"cboe_delayed": 1}, (
        "the fallback winner was not counted -- the exact mistake this "
        "file is named after")
    assert r.refusals == {}

    # And it accumulates across cycles rather than resetting or sticking at 1.
    r.fetch(now + dt.timedelta(seconds=60))
    assert r.source_wins == {"cboe_delayed": 2}


def test_a_refused_source_is_counted_by_reason(snap):
    """The other half of the same defect: a source that answers but loses
    leaves a record of why, not a blank -- and the winner is not also
    recorded as a refusal against itself.
    """
    def failing(now):
        raise RuntimeError("cdn timeout")

    stale = ancient(snap)
    r = ChainRouter(fetchers=[("webull", failing),
                             ("cboe_delayed", lambda now: stale)])
    now = dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC)
    sel = r.fetch(now)
    assert sel.chosen == "cboe_delayed"
    assert r.refusals == {"webull": {"failed": 1}}
    assert "webull" not in r.source_wins
    assert "cboe_delayed" not in r.refusals


def test_a_source_that_cleared_the_bar_is_not_also_recorded_as_refused(snap):
    """The early clears-bar return path is one of the three win paths this
    file's mistake could hide in; it is exercised nowhere else in this file.
    """
    now = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    r = ChainRouter(fetchers=[("cboe", lambda n: fresh(snap, n))])
    sel = r.fetch(now)
    assert sel.chosen == "cboe"
    assert r.source_wins == {"cboe": 1}
    assert r.refusals == {}


# ------------------------------------------------------- a cycle never raises
def test_a_counter_that_raises_never_costs_the_cycle_its_chain(snap, monkeypatch):
    """A counter is diagnostics, not the trading path, and CLAUDE.md is
    explicit that a cycle never raises.

    The decorative version of this test set `router.source_wins` to an
    object that raised on iteration, and passed identically whether or not
    the router had ever been fixed for it -- because `ChainRouter` is a
    plain dataclass, so the attribute always sets without error, and an
    unfixed `fetch()` never read `self.source_wins` at all for that
    substitution to be exercised by. The exploding object just sat there,
    untouched, and the test measured nothing.

    This version instead replaces `_record_counts` itself -- the one method
    every win/refusal path in `fetch()` actually calls -- so it can only
    pass because the CALL SITE (`_safe_record`) catches the failure.
    Deleting that `try`/`except` reinstates the exact defect this guards:
    a future refactor of the counters taking the whole cycle down with it.
    """
    now = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    r = ChainRouter(fetchers=[("cboe", lambda n: fresh(snap, n))])

    def boom(**kwargs):
        raise RuntimeError("counter exploded")

    monkeypatch.setattr(r, "_record_counts", boom)
    sel = r.fetch(now)     # must not raise
    assert sel.ok
    assert sel.chosen == "cboe"


# ------------------------------------------------ never mutated in place
def test_source_wins_is_reassigned_not_mutated_in_place(snap):
    """The MAJOR review finding's root cause, pinned directly.

    `/api/blockers` copies `source_wins` / `refusals` cross-thread with no
    lock while the trading loop writes them every cycle. That is only safe
    because each cycle swaps in a brand NEW dict object rather than mutating
    the one a reader might be holding -- exactly like `.last` and
    `.agreement` always have. If `_record_counts` goes back to
    `self.source_wins[name] += 1` in place, the object identity stays the
    same across cycles and this fails.
    """
    now = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    r = ChainRouter(fetchers=[("cboe", lambda n: fresh(snap, n))])
    before = r.source_wins

    r.fetch(now)
    after_first = r.source_wins
    assert after_first is not before, (
        "source_wins was mutated in place instead of reassigned")

    r.fetch(now + dt.timedelta(seconds=60))
    after_second = r.source_wins
    assert after_second is not after_first, (
        "source_wins was mutated in place instead of reassigned")
    assert after_second == {"cboe": 2}


def test_the_blockers_endpoint_survives_a_concurrent_writer_without_locking():
    """Reproduces the MAJOR finding directly, against the actual fix.

    `/api/blockers` copies `ChainRouter.source_wins` / `.refusals` with a
    bare `dict(...)` / dict-comprehension while the trading-loop thread
    writes the SAME attributes every cycle via `_record_counts`, with no
    lock on either side. Against an in-place-mutation defect this raises
    `RuntimeError: dictionary changed size during iteration` -- the
    reviewer's own probe hit it thousands of times in seconds with a tuned
    switch interval. Against the whole-dict-reassignment fix it cannot, by
    construction: an old dict object is never touched again once a cycle
    has replaced it, so a reader's copy is always either the complete old
    one or the complete new one.
    """
    r = ChainRouter(fetchers=[])
    stop = threading.Event()
    errors: list[BaseException] = []

    def write():
        # An ever-growing key space, on purpose: the review's own reproduction
        # notes the race is likeliest on a SIZE-CHANGING insert -- a source's
        # first-ever win, or a never-seen-before refusal reason -- and a fixed
        # handful of keys stops growing the dict after the first few writes,
        # which stops resizing it and starves the race of the condition that
        # triggers it. A unique key every iteration keeps every dict growing
        # for the whole run.
        me = threading.get_ident()
        i = 0
        while not stop.is_set():
            r._safe_record(winner=f"src-{me}-{i}")
            r._safe_record(refused=f"src-{me}-{i}", reason=f"reason-{i}")
            i += 1

    def read():
        while not stop.is_set():
            try:
                dict(r.source_wins)
                {n: dict(v) for n, v in r.refusals.items()}
            except BaseException as exc:           # pragma: no cover
                errors.append(exc)
                return

    old_interval = sys.getswitchinterval()
    # Raises contention, exactly as the reviewer's own reproduction did, so a
    # reinstated defect fails fast and reliably rather than depending on
    # this machine's default scheduling luck.
    sys.setswitchinterval(1e-5)
    try:
        threads = ([threading.Thread(target=write) for _ in range(3)]
                  + [threading.Thread(target=read) for _ in range(3)])
        for t in threads:
            t.start()
        time.sleep(2.5)
        stop.set()
        for t in threads:
            t.join(timeout=5.0)
    finally:
        sys.setswitchinterval(old_interval)

    assert not errors, f"cross-thread read raised: {errors!r}"


def test_the_default_counters_are_empty_dicts_not_shared_across_instances():
    """`field(default_factory=dict)` guards a classic dataclass trap: a
    `default_factory` that hands back the SAME object every call -- a bare
    mutable default, or a lambda closing over one shared dict -- would put
    every `ChainRouter` instance's counters in one dict, so counting on one
    router would silently count on all of them.

    Checked on construction, before either instance has recorded anything:
    `_record_counts`'s own copy-then-reassign would otherwise paper over a
    shared default the moment anything is written, which is exactly why an
    earlier version of this test (asserting only on post-write state) passed
    unchanged with that defect reinstated.
    """
    a, b = ChainRouter(fetchers=[]), ChainRouter(fetchers=[])
    assert a.source_wins is not b.source_wins, (
        "source_wins is the same dict object on two fresh routers")
    assert a.refusals is not b.refusals, (
        "refusals is the same dict object on two fresh routers")


# ------------------------------------------------------ upstream/downstream sync
def test_the_blockers_endpoint_serves_what_the_router_counted(snap):
    """Names the writer, the reader and the page, so the wiring cannot drift
    apart silently -- CLAUDE.md's own bar for calling a feature done.

    Writer: `ChainRouter._record_counts`, called from every `fetch()` cycle
    (the trading loop's, normally every 60s). Reader: `/api/blockers`'s
    `chain_source_wins` / `chain_refusals` fields (`web/api.py`). Page:
    `renderBlockers`/`chainCounterLine` in `web/static/index.html`, on the
    page's existing five-second poll of `/api/blockers` -- no new fetch
    added. Restart: both reset to `{}`, in memory only, like every other
    per-cycle counter this router carries.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    stale = ancient(snap)
    router = ChainRouter(fetchers=[("cboe_delayed", lambda now: stale),
                                   ("webull", lambda now: (_ for _ in ()).throw(
                                       RuntimeError("timeout")))])
    router.fetch(dt.datetime(2026, 9, 3, 14, 0, tzinfo=dt.UTC))

    st = DashboardState(config={})
    st.chain_router = router
    body = TestClient(create_app(st)).get("/api/blockers").json()

    assert body["chain_source_wins"] == {"cboe_delayed": 1}
    assert body["chain_refusals"] == {"webull": {"failed": 1}}


def test_the_page_reads_the_fields_the_endpoint_serves():
    """The other half of the same sync check: a field served and read by
    nobody is not a feature (CLAUDE.md, "A component that is built, tested
    and never called"). Static, not a browser -- `renderBlockers` is plain
    inline JS with no test harness here.

    Two checks, not one, following
    ``test_the_reader_check_is_not_satisfied_by_a_comment``'s own lesson: a
    field name appearing ANYWHERE in the file -- including inside a helper
    that is defined but never called -- is not the same as it being read.
    So this also pins that `renderBlockers` actually calls the helper that
    reads them, not merely that the helper exists.
    """
    from pathlib import Path

    html = Path(__file__).parent.parent.joinpath(
        "src", "tbot", "web", "static", "index.html").read_text()
    assert "bl.chain_source_wins" in html, (
        "chain_source_wins is served by /api/blockers but read by nothing "
        "in the page")
    assert "bl.chain_refusals" in html, (
        "chain_refusals is served by /api/blockers but read by nothing "
        "in the page")

    render_start = html.index("function renderBlockers(bl){")
    render_body = html[render_start:html.index("\n}", render_start)]
    assert "chainCounterLine(bl)" in render_body, (
        "the helper that reads chain_source_wins/chain_refusals is defined "
        "but renderBlockers never calls it -- built, and never wired in")
