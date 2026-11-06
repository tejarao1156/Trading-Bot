"""PM-C part 1: the pre-market recorder is WIRED into the loop, switched OFF.

Design: ``docs/audit/research/pm-c-premarket-predictor.md`` sections 4 and 6 (B1 to
B12, the degraded-mode table, tests 6.3). PM-A built and tested the whole predictor
(three modules, a table with 0 rows, 67 tests) and nothing under ``src/`` called it:
"a component that is built, tested and never called is not a feature". PM-A's tests
always handed the quote and the recorder the SAME clock, so none of them could see
the wiring defects below. Every test here is named after the mistake it guards and
was mutation proven: the defect reinstated, the named test watched to fail, restored.

Requirement zero: ``premarket_recorder_enabled`` is False by default and with it off
the loop is the loop it was (T2, T3). No network: the vendor's client is a desk that
answers like the real one, the Webull reader is a fake, ``refresh_rates`` is stubbed.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect
import logging
import pathlib
import re
import socket
import textwrap
from types import SimpleNamespace

import pytest
from premarket_wiring_support import (
    FRI,
    GAP_PRICE,
    MON,
    NEWS_FEED,
    PRIOR_CLOSE,
    SATURDAY,
    BarReader,
    QuoteDesk,
    Records,
    cycle,
    dump,
    et,
    extended_quote,
    healthy_news,
    make_app,
    row_on,
    rows,
)

import tbot.app as app_mod
from tbot.compute import premarket as pm
from tbot.compute.premarket import BarsRead, GapQuote, NewsFeedState
from tbot.data.bars import Bar, BarSeries
from tbot.data.events import MACRO_SCHEDULE, TSLA_SCHEDULE
from tbot.data.sources import NEWS_SOURCES
from tbot.data.webull_chain import SOURCE_NAME as CHAIN_SOURCE
from tbot.learning.premarket import PremarketRecorder
from tbot.market_calendar import session_for
from tbot.storage import premarket_call as store
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401

ROOT = pathlib.Path(app_mod.__file__).resolve().parents[2]
BASELINE = ROOT / "scripts" / "dead_symbols_baseline.txt"


def _closing(app):
    """``app.close()`` as a context: the apps own files and threads."""
    class _Ctx:
        def __enter__(self_):
            return app

        def __exit__(self_, *exc):
            app.close()
    return _Ctx()


# ------------------------------------------------------------ reading run_once
def _run_once_calls() -> list[tuple[str, int, bool]]:
    """``(name, lineno, inside a Try)`` for every ``self.<name>(...)`` / ``self.x.<name>(...)``
    call in ``Application.run_once``, in source order."""
    src = inspect.getsource(app_mod.Application.run_once)
    tree = ast.parse(textwrap.dedent(src))
    found: list[tuple[str, int, bool]] = []

    def walk(node, in_try: bool) -> None:
        for child in ast.iter_child_nodes(node):
            here = in_try or isinstance(child, ast.Try)
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
                found.append((child.func.attr, child.lineno, in_try))
            walk(child, here)

    walk(tree, False)
    return sorted(found, key=lambda t: t[1])


def _first(name: str):
    for entry in _run_once_calls():
        if entry[0] == name:
            return entry
    return None


# =================================================================== B1: off is off
def test_the_premarket_recorder_switched_off_changed_nothing(tmp_path, monkeypatch):
    """T2. By default no recorder is built, nothing is constructed, no row is written,
    and a recorder that would raise if asked is never asked."""
    def boom(self, at):
        raise AssertionError("the recorder was asked with the switch off")

    monkeypatch.setattr(PremarketRecorder, "run", boom)
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=False, desk=desk)
    with _closing(app):
        assert app.config["premarket_recorder_enabled"] is False
        assert app.premarket is None and app._premarket_feed is None
        for m in range(20, 51):
            cycle(app, et(9, m))
        assert rows(app) == []
        assert desk.calls == 31


# ===================================================== B2: wired, in the right place
def test_the_premarket_recorder_was_built_and_never_called(tmp_path, monkeypatch):
    """T1. The repository's recurring defect, traced from the entry point: with the switch
    on, ``build`` holds a recorder, ``run_once`` calls the stage, and a real cycle at 09:26
    with a fresh quote leaves one ``premarket_call`` row."""
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        assert isinstance(app.premarket, PremarketRecorder)
        assert _first("_record_premarket") is not None, "run_once never calls the stage"
        healthy_news(app, et(9, 26))
        cycle(app, et(9, 26))
        found = rows(app)
        assert len(found) == 1
        assert found[0]["call"] == "up" and found[0]["reason"] == "follow_gap"
        assert found[0]["rule_version"] == pm.RULE_VERSION


def test_the_premarket_stage_left_its_place_in_the_cycle():
    """T18. After the tick (it reads what the tick produced) and the history write (the
    GEX row it reads is written there), before the post-mortem settle, in its own ``try``
    so a failing stage is logged and the cycle continues."""
    order = {name: _first(name) for name in
             ("tick", "_record_history", "_record_premarket", "_settle_postmortems")}
    assert all(order.values()), order
    lines = [order[n][1] for n in
             ("tick", "_record_history", "_record_premarket", "_settle_postmortems")]
    assert lines == sorted(lines) and len(set(lines)) == 4, order
    assert order["_record_premarket"][2] is True, "the stage is not inside its own try"


# =================================================== requirement zero: the differential
def _scripted_morning(tmp_path, monkeypatch, *, on: bool):
    """The WB-D drive scenario (bars ``on``, a chain, a drive that reads +0.6%), real
    ``run_once`` from 09:20 to 09:50 at the live bot's :09 phase."""
    from tests.test_webull_bars_wiring import (
        DAY,
        drive_args,
        drive_chain,
        history_reader,
        warm,
    )
    from tests.test_webull_bars_wiring import et as wet

    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=on, bars="on",
                   reader=history_reader(drive_args()), desk=desk,
                   chain=drive_chain(),
                   env={"TBOT_DRY_RUN": "false",
                        "TBOT_OPENING_DRIVE_MAX_FIRES_PER_DAY": "1",
                        "TBOT_OPENING_DRIVE_END_MIN": "28.0",
                        # LEGACY_REAL_TIER (TIER-PROMOTION, 5 Nov 2026): this scripted morning is
                        # about the drive reaching the venue, which needs it in the "act" tier;
                        # opening_drive_mode defaults to "shadow" now. tests/legacy_real_tier.py.
                        "TBOT_OPENING_DRIVE_MODE": "act"})
    warm(app, 9, 17)
    if on:
        healthy_news(app, wet(9, 20, 9))
    seen = []
    for m in range(20, 51):
        result = cycle(app, wet(9, m, 9), desk)
        seen.append((result.level, result.market_open, result.clusters,
                     result.chain_contracts, result.candidates,
                     repr(result.decisions), repr(result.orders),
                     tuple(result.exits), tuple(result.errors), result.venue_halt))
    drive = repr(app.dashboard.opening_drive)
    return app, seen, drive, DAY


def test_a_premarket_call_changed_a_trading_decision(tmp_path, monkeypatch):
    """T3 (design 8.5). The same scripted 09:20 to 09:50 morning with the switch off and on
    gives the same decision of every cycle, the same orders and risk verdicts, the same
    opening-drive reading and the same rows in every table but ``premarket_call``. The
    ON run did write its row, so the equality is not vacuous."""
    off_app, off, off_drive, day = _scripted_morning(tmp_path / "off", monkeypatch, on=False)
    try:
        off_tables = dump(off_app.conn)
        assert rows(off_app) == []
    finally:
        off_app.close()
    on_app, on, on_drive, _ = _scripted_morning(tmp_path / "on", monkeypatch, on=True)
    try:
        on_tables = dump(on_app.conn)
        wrote = rows(on_app)
    finally:
        on_app.close()
    assert wrote, "the switch ON wrote nothing: the comparison proves nothing"
    assert wrote[0]["market_date"] == day.isoformat() and wrote[0]["final"] == 1
    assert len(off) == len(on) == 31
    assert any(o[4] > 0 or o[3] > 0 for o in off), "the scripted morning never saw a chain"
    assert on == off, "the recorder changed what a cycle decided"
    assert on_drive == off_drive, "the recorder changed the opening-drive reading"
    assert on_tables.keys() == off_tables.keys()
    for table in ("decision", "rejection", "order_events", "fill", "position"):
        assert on_tables[table] == off_tables[table], f"{table} differs with the switch on"
    assert off_tables["decision"], "the scripted morning decided nothing"


# ============================================================== B2: a cycle never raises
def test_the_recorder_raised_into_the_cycle(tmp_path, monkeypatch):
    """T4 (CC30). A recorder that raises out of ``run`` does not stop the cycle; and with
    ``_evaluate_and_write`` failing on every window cycle, the first cycle after the open
    still writes the ``missed`` row and carries the last error on it."""
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        real = PremarketRecorder.run
        monkeypatch.setattr(PremarketRecorder, "run",
                            lambda self, at: (_ for _ in ()).throw(RuntimeError("boom")))
        with Records() as logs:
            result = cycle(app, et(9, 26))
        assert result is not None
        assert "premarket" in logs.text(logging.ERROR).lower()
        monkeypatch.setattr(PremarketRecorder, "run", real)

        def bad(self, session, at):
            raise ValueError("evaluate exploded")

        monkeypatch.setattr(PremarketRecorder, "_evaluate_and_write", bad)
        for ss in (0, 30):
            assert cycle(app, et(9, 27, ss)) is not None
        assert rows(app) == []
        assert cycle(app, et(9, 31)) is not None
        row = row_on(app, MON)
        assert row is not None and row["call"] == "missed"
        assert "evaluate exploded" in (row["last_error"] or "")


# =========================================================== B3: the gap is this cycle's
def test_the_premarket_wiring_asked_the_vendor_a_second_time(tmp_path, monkeypatch):
    """Zero new requests (B3, section 11). The quote desk is asked once per cycle with the
    recorder on exactly as with it off; the recorder reads the quote the cycle already
    fetched."""
    counts = {}
    for on in (False, True):
        desk = QuoteDesk()
        app = make_app(tmp_path / str(on), monkeypatch, on=on, desk=desk)
        with _closing(app):
            for m in range(24, 33):
                cycle(app, et(9, m))
        counts[on] = desk.calls
    assert counts == {False: 9, True: 9}


def test_a_previous_cycles_quote_informed_this_cycles_call(tmp_path, monkeypatch):
    """T9. A quote fetched before this cycle began is NOT an input. The reader answers at
    09:20 and then raises, so ``dashboard.quote`` still holds the 09:20 print (5.7 minutes
    old, inside the 600 s bound) at 09:26: the call must say 'no provider', not follow it."""
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        healthy_news(app, et(9, 26))
        cycle(app, et(9, 20))
        assert app.dashboard.quote is not None
        stale = app.dashboard.quote

        def raises():
            raise RuntimeError("the vendor client raised")

        app.quote_reader = raises
        app.run_once(et(9, 26))
        assert app.dashboard.quote is stale, "the setup did not leave the old quote standing"
        row = row_on(app, MON)
        assert row["call"] == "no_call" and row["reason"] == "no_usable_gap"
        assert row["gap_why"] == "no provider" and row["gap_usable"] == 0
        assert row["final"] == 0, "a refused gap is provisional: the next cycle retries"


def test_the_gap_quote_was_read_after_the_cycle_clock_and_refused_as_future(
        tmp_path, monkeypatch):
    """T10 (B4, D-4). ``run_once`` takes its clock first; the quote is fetched 0.4 s later
    and the vendor stamped its last print 0.2 s before the fetch, i.e. 0.2 s AFTER the
    cycle clock. Judged at the cycle clock that print is a 'future stamp'; the call clock
    is the time the inputs were read, so it is usable."""
    desk = QuoteDesk(lag_s=0.4, behind_s=0.2)
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        healthy_news(app, et(9, 26))
        with Records() as logs:
            cycle(app, et(9, 26))
        row = row_on(app, MON)
        assert row["gap_usable"] == 1 and row["gap_why"] is None
        assert row["call"] == "up"
        called = store.parse_iso(row["called_at"])
        assert et(9, 26) + dt.timedelta(seconds=0.4) <= called < et(9, 26) + dt.timedelta(
            seconds=2), called
        line = logs.lines("premarket: ")[-1].getMessage()
        assert "price_at_minus_cycle_s=+0.2" in line, line


def test_the_vendor_print_stamped_while_the_request_was_in_flight_read_as_future(
        tmp_path, monkeypatch):
    """B4 (D-4), the premise the first build got wrong. ``StockAnalysisQuoteClient.fetch``
    stamps ``fetched_at`` BEFORE the GET (request start). On a busy 09:25-09:30 tape the
    last print is made while the request is in flight: here 0.1 s AFTER the request began
    and 0.15 s before the answer came back. Judged at ``fetched_at`` that print is a 'future
    stamp' and the cycle is refused -- biased toward the busy mornings, a selection effect.
    The call clock is the time the response was READ: the request start plus the latency
    the loop measured around the read."""
    desk = QuoteDesk(lag_s=0.4, behind_s=-0.1, latency_s=0.25)
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        healthy_news(app, et(9, 26))
        with Records() as logs:
            cycle(app, et(9, 26))
        row = row_on(app, MON)
        assert row["gap_usable"] == 1 and row["gap_why"] is None, row["gap_why"]
        assert row["call"] == "up"
        fetched = desk.last.fetched_at
        assert desk.last.extended_at > fetched, "the setup did not put the print after the start"
        called = store.parse_iso(row["called_at"])
        read_s = (called - fetched).total_seconds()
        assert 0.25 <= read_s < 5.0, read_s          # the measured latency, not zero
        assert called >= desk.last.extended_at
        assert app._quote_read_s == pytest.approx(read_s, abs=1e-5)   # the row keeps microseconds
        line = logs.lines("premarket: ")[-1].getMessage()
        assert "price_at_minus_cycle_s=+0.5" in line, line
        assert f"quote_read_s={app._quote_read_s:.2f}" in line, line


def test_a_failed_quote_read_left_the_last_cycles_latency_standing(tmp_path, monkeypatch):
    """The latency belongs to the read that made THIS cycle's quote. A reader that raises
    clears it: the old latency paired with the old quote would place an old read in this
    cycle's call clock."""
    desk = QuoteDesk(latency_s=0.05)
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        cycle(app, et(9, 20))
        assert app._quote_read_s is not None and app._quote_read_s >= 0.05

        def raises():
            raise RuntimeError("the vendor client raised")

        app.quote_reader = raises
        app.run_once(et(9, 21))
        assert app._quote_read_s is None


def test_a_late_quote_dragged_the_call_clock_past_the_cycle():
    """The read clock is bounded: a quote stamped as fetched 45 s after the cycle began (a
    stalled cycle, a test that set ``dashboard.quote`` by hand) does not move the clock; a
    naive stamp or no quote at all leaves the cycle's own. A fetch that took longer than the
    slack, or a latency that is negative or not a number, is not a read this cycle made."""
    at = et(9, 26)
    q = lambda s: SimpleNamespace(fetched_at=at + dt.timedelta(seconds=s))   # noqa: E731
    sec = lambda s: dt.timedelta(seconds=s)                                  # noqa: E731
    # No latency known (a quote set by hand, a replay): the fetch stamp, nothing invented.
    assert app_mod._premarket_clock(q(0.4), at) == at + sec(0.4)
    assert app_mod._premarket_clock(q(30.0), at) == at + sec(30)
    assert app_mod._premarket_clock(q(45.0), at) == at
    assert app_mod._premarket_clock(q(-1.0), at) == at
    assert app_mod._premarket_clock(SimpleNamespace(fetched_at=None), at) == at
    assert app_mod._premarket_clock(
        SimpleNamespace(fetched_at=dt.datetime(2026, 9, 28, 9, 26, 0, 400000)), at) == at
    assert app_mod._premarket_clock(None, at) == at
    assert app_mod._premarket_clock(None, at, 0.3) == at
    # The request start plus the time the answer took: when the inputs were READ.
    assert app_mod._premarket_clock(q(0.4), at, 0.3) == at + sec(0.7)
    assert app_mod._premarket_clock(q(0.4), at, 0.0) == at + sec(0.4)
    assert app_mod._premarket_clock(q(0.4), at, 30.0) == at + sec(30.4)
    for bad in (30.01, 600.0, -0.1, float("nan"), float("inf")):
        assert app_mod._premarket_clock(q(0.4), at, bad) == at, bad
    assert app_mod._premarket_clock(q(45.0), at, 0.3) == at


def test_a_naive_or_missing_fetch_stamp_made_the_quote_an_input():
    """Unknown is not fresh: a quote with no fetch stamp, or a naive one, cannot be placed
    after the cycle began and is not an input. Every timestamp is aware."""
    at = et(9, 26)
    good = extended_quote(fetched_at=at + dt.timedelta(seconds=0.4))
    assert isinstance(app_mod._premarket_gap(good, at), GapQuote)
    import dataclasses
    for stamp in (None, dt.datetime(2026, 9, 28, 9, 26, 0, 400000),
                  at - dt.timedelta(seconds=0.1)):
        assert app_mod._premarket_gap(dataclasses.replace(good, fetched_at=stamp), at) is None
    assert app_mod._premarket_gap(None, at) is None


def test_the_gap_was_the_extended_price_not_the_regular_close():
    """``gap_quote_from_extended`` reads ``extended``, never ``last`` (which falls back to the
    close): with no extended print the provider hands the rule a quote with no price, and the
    rule says 'no print' instead of 'a gap of zero'."""
    at = et(9, 26)
    quote = extended_quote(fetched_at=at + dt.timedelta(seconds=0.4), price=None)
    got = app_mod._premarket_gap(quote, at)
    assert got is not None and got.price is None
    reading = pm.read_gap(got, session_for(MON), at + dt.timedelta(seconds=0.4))
    assert reading.usable is False and reading.why == "no print"


# ====================================================================== B5: a copy
def test_the_premarket_recorder_mutated_the_engines_news_clusters(tmp_path, monkeypatch):
    """T6 (CC38). A recorder that sorts, appends and edits what it is handed -- and raises --
    leaves ``engine.last_clusters`` the same list, the same length, every ``cluster_id``,
    ``items`` and ``event_class`` unchanged. ``NewsCluster`` is a mutable dataclass holding a
    mutable list; an import test cannot see a recorder that sorts the engine's own list."""
    from _premarket_support import cluster
    base = et(9, 0)
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        clusters = [cluster(f"c{i}", t, "reuters_business", base + dt.timedelta(minutes=i))
                    for i, t in enumerate(("Tesla raises prices", "Tesla recall widens",
                                           "Tesla deliveries beat estimates"))]
        app.engine.last_clusters = clusters

        def snap():
            return (id(app.engine.last_clusters), len(app.engine.last_clusters),
                    [(c.cluster_id, [i.news_id for i in c.items], c.event_class,
                      id(c.items)) for c in app.engine.last_clusters])

        before = snap()

        class Vandal:
            def run(self_, at):
                got = app._premarket_feed.clusters()
                got.sort(key=lambda c: c.cluster_id, reverse=True)
                got.append(got[0])
                got[0].items.append(got[0].items[0])
                got[0].event_class = "vandalised"
                got.clear()
                raise RuntimeError("the vandal raised")

        app.premarket = Vandal()
        with pytest.raises(RuntimeError):
            app._record_premarket(et(9, 26))
        assert snap() == before


# ===================================================== B9: the gap source is looked up
def test_the_premarket_gap_source_was_removed_while_its_rule_still_named_it(
        tmp_path, monkeypatch, caplog):
    """T7 (CC41). ``GAP_SOURCE`` maps to a reader. With no quote reader, or with the rule
    renamed to a source nothing reads, ``build`` logs an ERROR and builds NO recorder, so
    WO-SPOT removing the vendor's client cannot silently turn every morning into
    'no usable gap'."""
    app = make_app(tmp_path, monkeypatch, on=True, desk=QuoteDesk())
    with _closing(app):
        assert pm.GAP_SOURCE in app_mod._PREMARKET_GAP_READERS
        kw = {"config": app.config, "conn": app.conn, "dashboard": app.dashboard,
              "engine": app.engine, "registry": app.registry,
              "bar_stage": app.bar_stage, "read_only": False}
        rec, feed = app_mod._build_premarket(quote_reader=lambda: None, **kw)
        assert isinstance(rec, PremarketRecorder) and feed is not None

        with Records() as logs:
            assert app_mod._build_premarket(quote_reader=None, **kw) == (None, None)
        assert "quote reader" in logs.text(logging.ERROR)

        monkeypatch.setattr(pm, "GAP_SOURCE", "webull_extended")
        with Records() as logs:
            assert app_mod._build_premarket(quote_reader=lambda: None, **kw) == (None, None)
        assert "webull_extended" in logs.text(logging.ERROR)


# ================================================================ B6: news health
def test_a_healthy_chain_made_dead_news_feeds_look_healthy(tmp_path, monkeypatch):
    """T12 (CC10). ``SourceRegistry.sources`` also holds ``webull_chain``. With the chain
    healthy and every news feed dead the news is UNKNOWN: ``news_ok`` 0, reason
    ``news_unknown``. Forwarding every row would let the option chain vouch for the news."""
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        app.registry.get(CHAIN_SOURCE).record_success(et(9, 25))
        names = {f.source for f in app._premarket_feed.news_health()}
        assert CHAIN_SOURCE not in names
        assert names <= {s.name for s in NEWS_SOURCES}
        cycle(app, et(9, 26))
        row = row_on(app, MON)
        assert row["news_ok"] == 0 and row["reason"] == "news_unknown"
        assert row["final"] == 0


def test_stocktwits_was_counted_as_a_news_feed(tmp_path, monkeypatch):
    """T13 (CC10). Social posts are recorded but are not news: with only ``stocktwits``
    answering, the news is unknown."""
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        app.registry.get("stocktwits").record_success(et(9, 25))
        states = {f.source: f for f in app._premarket_feed.news_health()}
        assert states["stocktwits"].social is True
        assert states[NEWS_FEED].social is False
        cycle(app, et(9, 26))
        row = row_on(app, MON)
        assert row["news_ok"] == 0 and row["reason"] == "news_unknown"


def test_the_news_health_provider_forgot_the_feeds_that_never_answered(tmp_path, monkeypatch):
    """Unknown is not healthy and not absent: a registered feed that has never answered is
    reported with ``last_success`` None (the rule skips it), not dropped and not stamped now."""
    app = make_app(tmp_path, monkeypatch, on=True, desk=QuoteDesk())
    with _closing(app):
        states = app._premarket_feed.news_health()
        assert all(isinstance(s, NewsFeedState) for s in states)
        assert states and all(s.last_success is None for s in states)
        healthy_news(app, et(9, 26))
        by = {s.source: s for s in app._premarket_feed.news_health()}
        assert by[NEWS_FEED].last_success == et(9, 25)


# =================================================================== B7: events
def test_the_events_provider_read_the_future_instead_of_the_window():
    """T14. The events of the morning are those INSIDE ``[previous close, open + 15 min]``.
    ``upcoming_events(now)`` returns only ``now <= when`` and would return nothing for a
    morning whose jobs report was at 08:30. For Fri 2 Oct: the jobs report and the
    deliveries, whatever their confirmation state (CAL-52 confirmed the deliveries against
    Tesla's 8-K; this test is about WHICH events fall in the window, not about whether the
    calendar has confirmed them, and asserting the flag made it fail the day the entry was
    confirmed); for Mon 5 Oct: whatever lies since Friday 16:00 and none of
    Friday's."""
    from tbot.compute.premarket import news_window_start
    fri = session_for(FRI)
    got = app_mod._premarket_events(news_window_start(fri),
                                    fri.open + dt.timedelta(minutes=15))
    by_name = {e.name: e for e in got}
    assert set(by_name) == {"jobs report Oct", "Q3 2026 deliveries"}
    assert by_name["jobs report Oct"].confirmed is True
    mon = session_for(dt.date(2026, 10, 5))
    start = news_window_start(mon)
    assert start == fri.close
    window = app_mod._premarket_events(start, mon.open + dt.timedelta(minutes=15))
    everything = TSLA_SCHEDULE + MACRO_SCHEDULE
    assert window == [e for e in everything
                      if start <= e.when <= mon.open + dt.timedelta(minutes=15)]
    assert not {e.name for e in window} & set(by_name)


# ===================================================================== B8: the bars
def test_the_grading_bars_came_from_two_sources(tmp_path, monkeypatch):
    """T11 (CC16). The bars provider returns the Webull book's 1-minute series, labelled, or
    None: mode ``off`` (no book), a delayed series and an empty one give None, and
    ``dashboard.intraday`` (the stockanalysis series) is never read, however well it is
    stocked."""
    session = session_for(MON)
    series = BarSeries("TSLA", "1m", [Bar(session.open, 400.0, 401.0, 399.0, 400.5, 10.0)])
    stage = SimpleNamespace(trading_series=lambda interval, now: series)
    got = app_mod._premarket_bars(stage, session, et(9, 46))
    assert isinstance(got, BarsRead) and got.series is series
    assert got.source == "webull_bars_1m"
    for refused in (None, BarSeries("TSLA", "1m", [])):
        assert app_mod._premarket_bars(
            SimpleNamespace(trading_series=lambda i, n, r=refused: r), session, et(9, 46)) is None
    asked = []

    def spy(interval, now):
        asked.append((interval, now))
        return series
    app_mod._premarket_bars(SimpleNamespace(trading_series=spy), session, et(9, 46))
    assert asked == [("1m", et(9, 46))]

    class Tripwire:
        def __getattr__(self, name):
            raise AssertionError(f"the stockanalysis series was read: {name}")

    app = make_app(tmp_path, monkeypatch, on=True, desk=QuoteDesk())      # bars mode off
    with _closing(app):
        app.dashboard.intraday = Tripwire()
        assert app.bar_stage.mode == "off"
        assert app._premarket_feed.bars(session, et(9, 46)) is None

    delayed = make_app(tmp_path / "delayed", monkeypatch, on=True, bars="on",
                       reader=BarReader(days=[dt.date(2026, 9, 25)], delay=15.0),
                       desk=QuoteDesk())
    with _closing(delayed):
        cycle(delayed, et(9, 24))
        assert delayed.bar_stage.book is not None
        assert delayed._premarket_feed.bars(session, et(9, 46)) is None


# ====================================================== B10: wired, all five providers
def test_a_premarket_provider_was_left_unwired(tmp_path, monkeypatch):
    """T16. With the switch on all five providers are set, and each returns the type the
    recorder reads. Omitting ``news_health=`` turns every morning into 'news unknown'
    without a sound."""
    app = make_app(tmp_path, monkeypatch, on=True, desk=QuoteDesk())
    with _closing(app):
        rec = app.premarket
        for name in ("_gap", "_bars", "_clusters", "_news_health", "_events"):
            assert callable(getattr(rec, name)), f"{name} is not wired"
        session = session_for(MON)
        assert rec._gap(et(9, 26)) is None            # no quote has been read yet
        assert isinstance(rec._clusters(), list)
        assert all(isinstance(f, NewsFeedState) for f in rec._news_health())
        assert isinstance(rec._events(et(9, 0), et(9, 45)), list)
        assert rec._bars(session, et(9, 46)) is None   # mode off
        healthy_news(app, et(9, 26))
        cycle(app, et(9, 26))
        assert row_on(app, MON)["news_ok"] == 1


# ======================================================== B1: a reporting process
def test_a_reporting_process_wrote_a_premarket_row(tmp_path, monkeypatch):
    """T15. ``--status`` and ``--lab`` build ``read_only`` beside the live service. With the
    switch ON in the environment such a build holds no recorder and writes no row."""
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk, read_only=True)
    with _closing(app):
        assert app.premarket is None and app._premarket_feed is None
        healthy_news(app, et(9, 26))
        cycle(app, et(9, 26))
        cycle(app, et(9, 31))
        assert rows(app) == []


# ========================================================================= B10: boot
@pytest.mark.parametrize("on", [False, True])
def test_the_boot_line_was_never_logged(tmp_path, monkeypatch, on):
    """T17. ``build`` logs the rule's line (PM-A's ``boot_line``) and the recorder's state, the
    switch on or off, including the 07:00 kickstart's start."""
    with Records() as logs:
        app = make_app(tmp_path, monkeypatch, on=on, desk=QuoteDesk())
    with _closing(app):
        lines = [r.getMessage() for r in logs.lines("premarket: ")]
    first = [x for x in lines if x.startswith(f"premarket: rule {pm.RULE_VERSION}")]
    assert len(first) == 1, lines
    assert "next call window 09:25-09:30 ET on " in first[0]
    assert "n=0/30, status insufficient" in first[0]
    state = "ON" if on else "OFF"
    second = [x for x in lines if x.startswith(f"premarket: recorder {state};")]
    assert len(second) == 1, lines
    assert ("gap=stockanalysis_extended via the dashboard quote; "
            "grading=webull bar book mode=off") in second[0]
    if on:
        warned = logs.text(logging.WARNING)
        assert "unscored" in warned, "recorder ON with bars off must warn every row will expire"


def test_the_recorder_with_bars_off_did_not_warn(tmp_path, monkeypatch):
    """With the recorder OFF the bars-off warning would be noise on every boot; with the
    bar book ON and the recorder ON there is nothing to warn about."""
    with Records() as logs:
        app = make_app(tmp_path, monkeypatch, on=False, desk=QuoteDesk())
    app.close()
    assert "unscored" not in logs.text(logging.WARNING)
    with Records() as logs:
        app = make_app(tmp_path / "b", monkeypatch, on=True, bars="on",
                       reader=BarReader(days=[dt.date(2026, 9, 25)]), desk=QuoteDesk())
    with _closing(app):
        assert "unscored" not in logs.text(logging.WARNING)
        assert "mode=on" in logs.text(startswith="premarket: recorder ON")


# ================================================ the real morning the host slept
def _slept_morning(tmp_path, monkeypatch):
    """Fri 2 Oct 2026: a cycle at 09:24:48, then nothing until the dark wake at 09:52:52,
    12:27 and 17:32. The Webull book holds the prior sessions and no bar of the day."""
    reader = BarReader(days=[dt.date(2026, 9, 30), dt.date(2026, 10, 1)])
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=True, bars="on", reader=reader, desk=desk)
    healthy_news(app, et(9, 24, 48, FRI))
    with Records() as logs:
        for at in (et(9, 24, 48, FRI), et(9, 52, 52, FRI), et(12, 27, 6, FRI),
                   et(17, 32, 0, FRI)):
            cycle(app, at)
    return app, logs


def test_a_morning_the_machine_slept_through_left_no_trace(tmp_path, monkeypatch):
    """T8 (section 3). Nothing ran in the window on 2 Oct. The cycle after the open writes
    ONE ``missed / no_cycle_in_window`` row, final, which the grader holds as pending
    ``missing_open_bar`` (the book has no bar of the day) and the 17:32 cycle excludes with
    that reason. Without the stage running outside the window the morning left no trace."""
    app, _ = _slept_morning(tmp_path, monkeypatch)
    with _closing(app):
        found = rows(app)
        assert len(found) == 1
        row = found[0]
        assert row["market_date"] == FRI.isoformat()
        assert row["call"] == "missed" and row["reason"] == "no_cycle_in_window"
        assert row["final"] == 1 and row["graded"] == 1
        assert row["excluded_reason"] == "missing_open_bar"
        assert row["grade_attempts"] >= 1 and row["grade_why"] == "missing_open_bar"


def test_the_morning_the_host_slept_was_logged_after_the_fact(tmp_path, monkeypatch):
    """T8 at the first cycle after the open: the row exists with the grader pending, before
    the 12:27 and 17:32 cycles run."""
    reader = BarReader(days=[dt.date(2026, 9, 30), dt.date(2026, 10, 1)])
    desk = QuoteDesk()
    app = make_app(tmp_path, monkeypatch, on=True, bars="on", reader=reader, desk=desk)
    with _closing(app):
        cycle(app, et(9, 24, 48, FRI))
        assert rows(app) == []
        cycle(app, et(9, 52, 52, FRI))
        row = row_on(app, FRI)
        assert row["call"] == "missed" and row["final"] == 1 and row["graded"] == 0
        assert row["grade_why"] == "missing_open_bar"


def test_a_grading_exclusion_was_logged_at_info(tmp_path, monkeypatch):
    """T21 (B11). ``excluded:*`` is a morning that leaves the study: WARNING, not INFO."""
    app, logs = _slept_morning(tmp_path, monkeypatch)
    with _closing(app):
        warned = [r for r in logs.lines("premarket: ", logging.WARNING)
                  if "excluded:missing_open_bar" in r.getMessage()]
        assert warned, [r.getMessage() for r in logs.lines("premarket: ")]
        quiet = [r for r in logs.lines("premarket: ", logging.INFO)
                 if "excluded:" in r.getMessage() and r.levelno < logging.WARNING]
        assert quiet == []


# ======================================================================== B11: the log
def test_a_window_cycle_hid_why_the_gap_was_refused(tmp_path, monkeypatch):
    """T20. Provisional evaluations are REPLACED by the next cycle, so the log line is the
    only record of why a cycle refused. It carries the actions, the call, reason, gap_why,
    gap, gap_age_s, attempts, lead_s and the signed margin, plus the clusters copy cost and
    the whole stage's cost."""
    desk = QuoteDesk(fail=True)
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        with Records() as logs:
            cycle(app, et(9, 26))
        line = logs.lines("premarket: ")[-1].getMessage()
        for needle in ("actions=called:no_call:no_usable_gap", "call=no_call",
                       "reason=no_usable_gap", "gap_why=no provider", "gap=-",
                       "gap_age_s=-", "attempts=1", "lead_s=240", "price_at_minus_cycle_s=-",
                       "clusters_copy_ms=", "run_ms="):
            assert needle in line, (needle, line)
        desk.fail = False
        desk.cycle_at = None
        with Records() as logs:
            cycle(app, et(9, 27))
        ok = logs.lines("premarket: ")[-1].getMessage()
        assert "gap_why=-" in ok and re.search(r"gap=\+0\.017\d+", ok), ok
        assert "gap_age_s=3.0" in ok and "price_at_minus_cycle_s=-2.6" in ok, ok


def test_a_cycle_with_nothing_to_say_logged_a_line(tmp_path, monkeypatch):
    """No action, no line: a recorder that logged every one of the 1,300 daily cycles would
    bury the five that matter."""
    app = make_app(tmp_path, monkeypatch, on=True, desk=QuoteDesk())
    with _closing(app):
        with Records() as logs:
            cycle(app, et(8, 15))
            cycle(app, et(11, 15, 0, SATURDAY))
        assert logs.lines("premarket: ") == []


# ====================================================================== no-network (T5)
def test_the_replay_reached_the_network_through_the_premarket_recorder(
        tmp_path, monkeypatch):
    """T5 (CC31). With no quote reader (a replay) the recorder never touches the network:
    a socket guard over 09:20 to 09:50 records zero connects, the 09:26 row is provisional
    'no usable gap / no provider', and the first cycle at the open finalises it."""
    attempts = []

    def guard(*a, **k):
        attempts.append(a)
        raise OSError("the network is closed in a replay")

    desk = None
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
    monkeypatch.setattr(socket, "getaddrinfo", guard)
    with _closing(app):
        assert app.quote_reader is None
        for m in range(20, 51):
            cycle(app, et(9, m))
            if m == 26:
                row = row_on(app, MON)
                assert row["reason"] == "no_usable_gap" and row["final"] == 0
                assert row["gap_why"] == "no provider"
        row = row_on(app, MON)
        assert row["call"] == "no_call" and row["reason"] == "no_usable_gap"
        assert row["final"] == 1 and row["attempts"] >= 4
    assert attempts == []


# ============================================================ the baseline and the guard
def test_a_pending_pm_c_line_outlived_its_owner():
    """T19. PM-C is wired; every ``pending PM-C`` line is gone from the dead-symbol baseline
    (the existing regex reads only ``pending G-<x>``, so nothing else would notice). The
    permanent ``params_fingerprint`` line stays; PM-B's four lines left with PM-B
    (tests/test_a_pending_pm_b_line_outlived_its_owner.py keeps them gone)."""
    text = BASELINE.read_text()
    assert "pending PM-C" not in text
    assert "PM-C removes" not in text
    assert any(ln.startswith("tbot.compute.premarket:params_fingerprint") for ln in
               text.splitlines())


def test_a_symbol_the_premarket_wiring_made_reachable_stayed_in_the_baseline():
    """The other direction: every premarket symbol the validator can reach from the entry
    points is out of the baseline, and only the permanent ``params_fingerprint`` line is left
    (PM-B's four read-side symbols are reached from ``tbot.web.api`` now)."""
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location(
        "validate_requirements", ROOT / "scripts" / "validate_requirements.py")
    validator = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("validate_requirements", validator)
    spec.loader.exec_module(validator)
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    ops = tuple(validator.ENTRY_POINTS) + validator.script_called_symbols(
        graph, validator.SCRIPTS, validator.ENTRY_POINTS)
    dead = {s.node_id for s in graph.reachable(ops).dead_symbols()}
    baseline = validator.load_dead_baseline()
    premarket_lines = {s for s in baseline if ".premarket:" in s or "premarket_call:" in s}
    stale = sorted(premarket_lines - dead)
    # What stays in the baseline is the permanent fingerprint line, and it is genuinely dead.
    assert not stale, f"baseline lines for symbols that are no longer dead: {stale}"
    # `build_view` is the second, deliberate one: GET /api/premarket reads the same rows
    # without write_lock (web.api._premarket_view_lock_free) and a test pins the two equal.
    assert premarket_lines == {"tbot.compute.premarket:params_fingerprint",
                               "tbot.learning.premarket:build_view"}


# =============================================================== the quote used for the gap
def test_the_premarket_gap_was_the_quote_prior_close_proxy(tmp_path, monkeypatch):
    """The stored row carries the vendor's own prior close and the price's own stamp from ONE
    response (CC11), and the gap is price / prior close - 1."""
    desk = QuoteDesk(price=GAP_PRICE, close=PRIOR_CLOSE)
    app = make_app(tmp_path, monkeypatch, on=True, desk=desk)
    with _closing(app):
        healthy_news(app, et(9, 26))
        cycle(app, et(9, 26))
        row = row_on(app, MON)
        assert row["gap_source"] == pm.GAP_SOURCE == "stockanalysis_extended"
        assert row["prior_close"] == PRIOR_CLOSE and row["gap_price"] == GAP_PRICE
        assert row["gap"] == pytest.approx(GAP_PRICE / PRIOR_CLOSE - 1.0)
        assert store.parse_iso(row["gap_price_at"]) == desk.last.extended_at
