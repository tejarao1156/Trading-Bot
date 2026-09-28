"""REST3-1: eleven survivors, one file group (app.py, instance_lock.py,
config.py, supervisor.py, llm/catalog.py, llm/router.py, data/bars.py,
data/quote.py, ops/notify.py).

Every test below is named after the mistake it refuses to let back in. Four
upstream/downstream facts per fix, named in the commit that pairs with this
file, not repeated in every docstring here.
"""
from __future__ import annotations

import datetime as dt
import socket
import types

import httpx

import tbot.app as app_mod
from tbot.app import (
    ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV,
    StrandedBookBroker,
    _daily_closes_due,
    _desk_broker,
    _lock_dir_for,
    _make_proposer,
    _port_free,
    _refresh_agent_catalog,
    _serve,
    _spot_for_settle,
    _stale_daily_closes,
    _supervised,
    build,
    main,
)
from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.data.chain import ChainSnapshot
from tbot.llm.router import DEFAULT_MODELS, FreeFirstRouter
from tbot.market_calendar import ET
from tbot.ops.notify import Notifier, build_notifier, webhook_url
from tbot.risk.portfolio import Portfolio

UTC = dt.UTC


def _clean_env(monkeypatch, keys) -> None:
    for k in keys:
        monkeypatch.delenv(k, raising=False)


# --------------------------------------------------------------- A33 / api-2#22
# Writer: `app.build()`'s `Engine(...)` construction, run once per process
#         boot. Reader: `Engine.exit_rules` (the live exit thresholds) and
#         `DashboardState.exit_rules` (`/api/positions`'s row-level fallback),
#         both read every cycle. Across a restart: rebuilt fresh from the
#         post-`apply_overlay` `config` on the next `build()`, nothing to
#         replay. Venue: none -- this is desk-wide, not per-venue.
def test_a_settings_table_exit_rule_never_reached_the_engine(monkeypatch):
    """`ExitRules()`'s own `default_factory` re-read `load_config()`, bypassing
    the `config` dict `apply_overlay` had already built -- so a settings-table
    row (or, as here, an env override `apply_overlay` never gets a chance to
    drop) changed what `/api/positions` computed and never what the engine
    exited on."""
    _clean_env(monkeypatch, ("TBOT_EXPIRY_CLOSE_BEFORE_END_MIN",
                             "TBOT_CYCLE_SECONDS"))
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        a = build({"TBOT_DATA_DIR": tmp, "TBOT_DRY_RUN": "true",
                  "TBOT_EXPIRY_CLOSE_BEFORE_END_MIN": "45"})
        try:
            assert a.config["expiry_close_before_end_min"] == 45.0
            assert a.engine.exit_rules.expiry_close_before_end_min == 45.0, (
                "the engine exited on the built-in default while `config` "
                "and /api/positions had already moved to 45")
        finally:
            a.close()


def test_dashboard_exit_rules_had_no_writer(monkeypatch):
    """`DashboardState.exit_rules`'s own docstring named the exact line
    (`dashboard.exit_rules = engine.exit_rules`, right after
    `dashboard.portfolio = engine.portfolio`) that would make its `None`
    fallback stop being silently wrong -- and nothing in `src/` ever wrote
    it."""
    _clean_env(monkeypatch, ("TBOT_EXPIRY_CLOSE_BEFORE_END_MIN",))
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        a = build({"TBOT_DATA_DIR": tmp, "TBOT_DRY_RUN": "true"})
        try:
            assert a.dashboard.exit_rules is a.engine.exit_rules, (
                "the dashboard's exit_rules field was never published, so "
                "/api/positions silently fell back to a bare ExitRules()")
        finally:
            a.close()


# --------------------------------------------------------------------- app-1#16
# Writer: `Application._venue_status`, called once per cycle by
#         `Service.publish_cycle` (whatever built the dashboard's venue
#         panel). Reader: `/api/webull`'s `detail`, rendered verbatim by
#         `index.html`, on every poll. Across a restart: recomputed from
#         scratch (`disarmed_over` is a boot-time broker attribute, not
#         persisted). Venue: this desk's own broker only.
def test_the_disarmed_guard_kept_describing_the_boot_time_book_after_it_changed(
        tmp_path, monkeypatch):
    """`StrandedBook`'s own docstring: "a snapshot of a condition that moves
    is how this repository got here in the first place." `disarmed_over` was
    exactly that snapshot, read straight back out of `_venue_status` forever,
    however the book moved after boot."""
    from tests.test_boot_venue_guard import THE_SIX, built, seeded_ledger

    seeded_ledger(tmp_path)
    monkeypatch.setattr(app_mod, "_SIMULATOR_ON_VENUE_BOOK_ALLOWED_AT_START",
                        True)
    at = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET).astimezone(UTC)
    a = built(tmp_path)
    try:
        assert type(a.engine.broker) is SimulatedBroker
        before = a._venue_status(at)
        assert "webull" in before.detail, before.detail

        # The book clears after boot: every stranded lot closes at the SAME
        # venue it was opened at (a simulator cannot close a webull position
        # -- `apply_fill` correctly refuses that as a `VenueMismatch` -- the
        # way an operator's manual close, found by venue discovery on a
        # later cycle, actually reaches the ledger).
        for i, (occ, _px) in enumerate(THE_SIX):
            a.engine.portfolio.apply_fill(
                Fill(occ_symbol=occ, quantity=-1, price=1.00, fees=0.0,
                     filled_at=at, spread_at_fill=0.02, venue="webull"),
                fill_key=f"cleared-{i}")

        after = a._venue_status(at)
        assert "webull" not in after.detail, (
            "the panel kept naming a book that had already closed: "
            + after.detail)
        assert ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV in after.detail, (
            "the guard is still disarmed and that must still be said")
    finally:
        a.close()


# --------------------------------------------------------------------- app-3#14
def test_daily_closes_served_with_no_staleness_bound(tmp_path, monkeypatch):
    """`bar_cache["daily"]` used to be published unbounded: replaced only on a
    successful fetch and never cleared, next to an intraday series that has
    always carried `STALE_BAR_LIMIT_S`.

    fix-REST3-1-verify-r3 section 2: the boundary assertions below, run
    against the pure `_stale_daily_closes` helper alone, kept passing when the
    ORIGINAL call site (`dashboard.daily_closes = bar_cache["daily"]`,
    unbounded) was put back, because nothing here called `get_regime` --
    decorative for the survivor's own defect even though its logic was
    correct. The block below drives the real wiring -- `build()`'s
    `get_regime`, exposed as `dashboard.regime_reader` -- through the real
    dashboard field, so THIS test, not a separate companion, now fails on
    either the helper's boundary or the call site's use of it. (Folds in the
    former `test_daily_closes_call_site_actually_applies_the_staleness_bound`,
    added in round 1 as B2's companion.)"""
    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=UTC)
    fresh = _stale_daily_closes([1.0, 2.0], now - dt.timedelta(hours=1), now)
    assert fresh == [1.0, 2.0]

    stale_at = now - dt.timedelta(days=10)
    assert _stale_daily_closes([1.0, 2.0], stale_at, now) == [], (
        "a ten-day-dead daily-close cache was still served as current")

    assert _stale_daily_closes([1.0, 2.0], None, now) == []

    # Through the real call site, not only the pure helper.
    from freezegun import freeze_time

    class NoIntraday:
        def fetch(self, *a, **k):
            return None

        def close(self):
            pass

    closes = [1.0, 2.0, 3.0]

    class DailyOnceThenFails:
        def __init__(self):
            self.calls = 0

        def closes(self, *a, **k):
            self.calls += 1
            return closes if self.calls == 1 else []

        def close(self):
            pass

    monkeypatch.setattr(app_mod, "StockAnalysisIntradayClient", NoIntraday)
    monkeypatch.setattr(app_mod, "StockAnalysisBarClient", DailyOnceThenFails)
    t0 = now
    with freeze_time(t0):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        with freeze_time(t0):
            a.dashboard.regime_reader()
        assert a.dashboard.daily_closes == closes, (
            "a fresh daily-close fetch was not published through the real "
            "call site")

        from tbot.app import DAILY_CLOSES_MAX_AGE_S
        stale_call_at = t0 + dt.timedelta(seconds=DAILY_CLOSES_MAX_AGE_S + 3600)
        with freeze_time(stale_call_at):
            a.dashboard.regime_reader()
        assert a.dashboard.daily_closes == [], (
            "a daily-close cache older than DAILY_CLOSES_MAX_AGE_S was still "
            "served as current through the real get_regime call site")
    finally:
        a.close()


# ---------------------------------------------------------- ops-time-config#12
# Writer: `main()`'s `acquire_for_process` call, once at process start.
# Reader: `InstanceLock`'s own flock, held for the process lifetime, and
#         `/api/resilience`'s "is a second bot about to start" read of the
#         same directory. Across a restart: re-acquired fresh; the lock file
#         itself is advisory and not replayed. Venue: none.
def test_the_instance_lock_ignored_an_explicit_sqlite_path(tmp_path,
                                                            monkeypatch):
    """Two blue-green instances each get their own `TBOT_DATA_DIR` but can
    inherit one explicit `TBOT_SQLITE_PATH` from the environment
    `service.install` was run from (it copies every `TBOT_*` into the
    launchd job). Locking on `data_dir` alone took two UNCONTESTED locks
    over the one ledger both processes would have opened."""
    _clean_env(monkeypatch, ("TBOT_DATA_DIR", "TBOT_SQLITE_PATH"))
    shared_db = tmp_path / "shared" / "tbot.sqlite3"
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path / "blue"))
    monkeypatch.setenv("TBOT_SQLITE_PATH", str(shared_db))
    seen: list[str] = []

    def fake_acquire(data_dir, *, wait_s):
        seen.append(str(data_dir))
        return types.SimpleNamespace(lock=None, exit_code=7)

    monkeypatch.setattr(app_mod, "acquire_for_process", fake_acquire)
    assert main(["--once"]) == 7
    assert seen == [str(shared_db.parent.resolve())], (
        "the lock guarded TBOT_DATA_DIR while the ledger actually opens at "
        f"TBOT_SQLITE_PATH: locked {seen}, ledger at {shared_db.parent}")


def test_the_lock_directory_matches_the_default_sqlite_path_unchanged():
    """The common case -- no `TBOT_SQLITE_PATH` override -- must be untouched:
    `sqlite_path` defaults to exactly `data_dir/tbot.sqlite3`."""
    cfg = {"data_dir": "/tmp/example-data-dir",
          "sqlite_path": "/tmp/example-data-dir/tbot.sqlite3"}
    from pathlib import Path
    assert _lock_dir_for(cfg) == str(Path(cfg["data_dir"]).resolve())


def test_data_dir_owner_reads_the_same_directory_the_lock_writer_locks(
        tmp_path):
    """review-REST3-1 BLOCKING: the writer (`main()`'s `acquire_for_process`,
    via `_lock_dir_for`) moved to locking `sqlite_path`'s directory, but the
    reader -- `/api/resilience`'s `data_dir_owner`, served from
    `web.api._data_dir_owner` -- still peeked at raw `config["data_dir"]`.
    In the exact blue-green / explicit-TBOT_SQLITE_PATH scenario
    ops-time-config#12 is about, instance A correctly locks the shared
    sqlite directory, but its own dashboard panel -- asked "is a second bot
    about to start on this data?", the one question that must never be
    wrong -- read the wrong directory and reported it free."""
    from tbot.ops import instance_lock
    from tbot.web.api import DashboardState, _data_dir_owner

    blue = tmp_path / "blue"
    shared = tmp_path / "shared"
    blue.mkdir()
    shared.mkdir()
    cfg = {"data_dir": str(blue), "sqlite_path": str(shared / "tbot.sqlite3")}

    lock = instance_lock.acquire_for_process(str(shared), wait_s=0)
    try:
        assert lock.lock is not None, "test setup: could not take the real lock"
        state = DashboardState(config=cfg)
        owner = _data_dir_owner(state)
        assert owner["state"] == instance_lock.HELD, (
            "the panel read config['data_dir'] (unlocked) instead of the "
            f"directory the writer actually locks (sqlite_path's parent): {owner}")
    finally:
        if lock.lock is not None:
            lock.lock.release()


# --------------------------------------------------------------------- llm-agents#3
def test_the_router_kept_a_boot_time_copy_of_the_model_catalogue():
    """`FreeFirstRouter` was handed `list(catalog.models)` once, at boot, in
    `_build_agents` -- a copy nothing ever reassigned, however long the
    process ran past `refresh_interval_s` or however the roster changed."""
    class FakeCatalog:
        def __init__(self, models):
            self.models = list(models)
            self._refreshed_to: list | None = None

        def refresh(self, now, *, force=False):
            if self._refreshed_to is not None:
                self.models = list(self._refreshed_to)
                return True
            return False

    boot_models = list(DEFAULT_MODELS[:2])
    catalog = FakeCatalog(boot_models)
    router = FreeFirstRouter(ledger=object(), models=list(catalog.models))
    panel = types.SimpleNamespace(catalog=catalog, router=router)

    # OpenRouter drops a model after boot.
    catalog._refreshed_to = list(DEFAULT_MODELS[:1])
    _refresh_agent_catalog(panel, dt.datetime.now(UTC))
    assert router.models == list(DEFAULT_MODELS[:1]), (
        "the router kept routing to a model the catalogue no longer lists")


def test_refresh_agent_catalog_is_a_no_op_with_no_panel_fields():
    """Never raises when `panel.catalog`/`panel.router` are absent -- the
    agent layer being off (`llm_enabled: false`, no API key) is a supported
    configuration, not an error."""
    _refresh_agent_catalog(types.SimpleNamespace(catalog=None, router=None),
                           dt.datetime.now(UTC))
    _refresh_agent_catalog(object(), dt.datetime.now(UTC))


# ------------------------------------------------------------------------ critic#2
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_the_trading_loop_started_before_the_port_bind_was_checked(tmp_path):
    """`worker.start()` ran the loop BEFORE `server.run()` discovered the
    port was already held -- so a blue-green collision with a stray local
    server traded, unsupervised by any dashboard, for however long it took
    uvicorn to give up."""
    port = _free_port()
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", port))
    holder.listen(1)
    try:
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
        ticked = []
        a.run_once = lambda now=None: ticked.append(now)
        try:
            code = _serve(a, port=port, max_cycles=1)
            assert code == 3, f"expected exit 3 (port held), got {code}"
            assert ticked == [], (
                "the trading loop ran at least one cycle before the port "
                "bind was ever attempted")
        finally:
            a.close()
    finally:
        holder.close()


def test_port_free_reports_a_held_port_as_not_free():
    port = _free_port()
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", port))
    holder.listen(1)
    try:
        assert _port_free("127.0.0.1", port) is False
    finally:
        holder.close()
    assert _port_free("127.0.0.1", port) is True


def test_port_free_does_not_report_a_time_wait_port_as_held():
    """review-REST3-1 BLOCKING: the probe bound with no ``SO_REUSEADDR``, so
    the routine TIME_WAIT a just-closed dashboard connection leaves behind --
    the ordinary shape of restarting a service that was recently polled --
    read as "held by another process" even though nothing is listening.
    uvicorn's own bind (``Config.bind_socket``) sets ``SO_REUSEADDR`` and
    sails straight through the identical state; the preflight must match it
    or it refuses a legitimate restart, which requirement zero forbids for a
    guard on this path. Reproduced here by actively closing from the server
    side, which is what leaves the *local* (listening) address in TIME_WAIT,
    then confirming nothing is bound to the port any more before asking
    ``_port_free``."""
    port = _free_port()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", port))
    listener.listen(1)
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    client.connect(("127.0.0.1", port))
    server_side, _ = listener.accept()
    listener.close()  # nothing is listening on the port from here on
    server_side.close()  # server-initiated close -> local TIME_WAIT on the port
    client.close()
    assert _port_free("127.0.0.1", port) is True, (
        "a TIME_WAIT port with nothing listening was reported as held")


# ------------------------------------------------------------------------ critic#3
def test_a_failing_daily_close_fetch_was_retried_every_cycle(tmp_path,
                                                              monkeypatch):
    """`daily_at` is set only on success, so a FAILURE fell through the same
    "not fetched in the last hour" check every single cycle -- a hung host's
    25s client timeout paid inside a 60s cycle budget, every cycle, for as
    long as it stayed down.

    fix-REST3-1-verify-r3 section 2: the pure `_daily_closes_due` boundary
    checks below kept passing when `get_regime`'s real call site was reverted
    to its original check (`daily_at is None or age > 3600`, ignoring
    `daily_failed_at`), because nothing here calls `get_regime`. The block
    below drives the real wiring through `build()`. (Folds in the former
    `test_a_failing_daily_close_fetch_was_retried_every_cycle_at_the_real_call_site`,
    added in round 1 as B2's companion.)"""
    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=UTC)
    # Never succeeded, failed a moment ago: must back off.
    assert _daily_closes_due(last_success=None, last_failure=now, now=now) is False
    # Failure was long enough ago: due again.
    assert _daily_closes_due(
        last_success=None, last_failure=now - dt.timedelta(minutes=10),
        now=now) is True
    # A recent success is never re-fetched regardless of any past failure.
    assert _daily_closes_due(
        last_success=now - dt.timedelta(minutes=5), last_failure=now,
        now=now) is False
    # Never fetched at all, never failed: due.
    assert _daily_closes_due(last_success=None, last_failure=None,
                             now=now) is True

    # Through the real call site, not only the pure helper.
    class NoIntraday:
        def fetch(self, *a, **k):
            return None

        def close(self):
            pass

    class AlwaysFailingDaily:
        def __init__(self):
            self.calls = 0

        def closes(self, *a, **k):
            self.calls += 1
            return []

        def close(self):
            pass

    daily = AlwaysFailingDaily()
    monkeypatch.setattr(app_mod, "StockAnalysisIntradayClient", NoIntraday)
    monkeypatch.setattr(app_mod, "StockAnalysisBarClient", lambda: daily)
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        a.dashboard.regime_reader()
        assert daily.calls == 1
        a.dashboard.regime_reader()      # immediately again: real elapsed
        assert daily.calls == 1, (        # time is a tiny fraction of the
            "the real call site retried a failing daily-close fetch on the "  # 300s backoff
            "very next cycle instead of backing off")
    finally:
        a.close()


# review-REST3-1 MAJOR: critic#3's own location list also named
# data/bars.py:371-376/550-555 (25s clients, no breaker) and
# data/quote.py:236-246 (10s client, no breaker). The app.py-level retry
# storm at the daily-close call site above is one leg of the finding; these
# two are the other two. quote.py already carries a breaker as of W2-11
# (`StockAnalysisQuoteClient`, `QUOTE_BREAKER_FAILURES`/`_COOLDOWN_S`,
# unmodified by this fix group -- `git log -1 -- src/tbot/data/quote.py`
# names 1825f9d, not this commit), and it is already mutation-proven, real
# network mocking and all, by the pre-existing
# tests/test_quote_age_calendar_and_breaker.py::
# test_an_unreachable_quote_host_was_dialled_again_every_cycle. fix-REST3-1-
# verify-r3 section 2/7 flagged this fix group's own copy of that fact --
# `test_quote_already_had_a_breaker_before_this_fix_group`, asserting only
# `hasattr` and positive constants -- as decorative ("adds nothing"), since
# it duplicated a refutation the pre-existing test already proves and passed
# even with the quote breaker disabled. Removed rather than kept as
# decoration; bars.py had none in either of its two stockanalysis.com
# clients, and both get one here.
def test_intraday_bar_client_paid_full_timeout_every_cycle_with_no_breaker():
    """`get_regime` calls `StockAnalysisIntradayClient.fetch` every cycle
    unconditionally (unlike the daily client's own backoff). With no
    breaker, a host that kept failing paid its full client timeout inside
    the 60s cycle budget on every single cycle it stayed down."""
    import respx

    from tbot.data.bars import SA_BREAKER_FAILURES, StockAnalysisIntradayClient

    host = "https://stockanalysis.com/api/charts"
    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=UTC)
    client = StockAnalysisIntradayClient()
    try:
        with respx.mock:
            route = respx.get(url__startswith=host).mock(
                return_value=httpx.Response(503))
            for _ in range(SA_BREAKER_FAILURES):
                assert client.fetch("TSLA", interval="5m", now=now) is None
            calls_to_open = route.call_count
            assert calls_to_open == SA_BREAKER_FAILURES

            # Breaker open: no further request is made this cycle.
            assert client.fetch("TSLA", interval="5m", now=now) is None
            assert route.call_count == calls_to_open, (
                "the host was dialled again while the breaker should still "
                "be open, paying its client timeout with nothing gained")

            # Cooldown elapsed: one probe reopens the question.
            from tbot.data.bars import SA_BREAKER_COOLDOWN_S
            later = now + dt.timedelta(seconds=SA_BREAKER_COOLDOWN_S + 1)
            assert client.fetch("TSLA", interval="5m", now=later) is None
            assert route.call_count == calls_to_open + 1
    finally:
        client.close()


def test_daily_bar_client_paid_full_timeout_every_cycle_with_no_breaker():
    """Same gap, the daily leg: `StockAnalysisBarClient.closes` had no
    breaker of its own, so a still-failing host kept paying its full client
    timeout on every cycle `_daily_closes_due` allowed through -- and every
    cycle in between the app.py-level backoff was fixed for, before this."""
    import respx

    from tbot.data.bars import SA_BREAKER_FAILURES, StockAnalysisBarClient

    host = "https://stockanalysis.com/api/symbol"
    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=UTC)
    client = StockAnalysisBarClient()
    try:
        with respx.mock:
            route = respx.get(url__startswith=host).mock(
                return_value=httpx.Response(503))
            for _ in range(SA_BREAKER_FAILURES):
                assert client.closes("TSLA", now=now) == []
            calls_to_open = route.call_count
            assert calls_to_open == SA_BREAKER_FAILURES

            assert client.closes("TSLA", now=now) == []
            assert route.call_count == calls_to_open, (
                "the host was dialled again while the breaker should still "
                "be open, paying its client timeout with nothing gained")
    finally:
        client.close()


def test_intraday_breaker_does_not_block_a_recovering_host_below_threshold():
    """Requirement zero, the other direction: a guard that can refuse a
    legitimate fetch must be proven not to. One failure short of
    `SA_BREAKER_FAILURES`, followed by a real success, must reach the
    network and return data -- the breaker must never block on a host that
    is merely having an intermittent bad moment."""
    import respx

    from tbot.data.bars import SA_BREAKER_FAILURES, StockAnalysisIntradayClient

    host = "https://stockanalysis.com/api/charts"
    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=UTC)
    good_payload = {"status": 200, "data": [
        {"t": int(dt.datetime(2026, 9, 24, 13, 30, tzinfo=UTC).timestamp()),
         "o": 350.0, "h": 351.0, "l": 349.0, "c": 350.5, "v": 1000},
    ]}
    client = StockAnalysisIntradayClient()
    try:
        with respx.mock:
            route = respx.get(url__startswith=host).mock(side_effect=[
                httpx.Response(503) for _ in range(SA_BREAKER_FAILURES - 1)
            ] + [httpx.Response(200, json=good_payload)])
            for _ in range(SA_BREAKER_FAILURES - 1):
                assert client.fetch("TSLA", interval="5m", now=now) is None
            series = client.fetch("TSLA", interval="5m", now=now)
            assert series is not None and len(series.bars) == 1, (
                "a host one failure short of the breaker threshold, now "
                "recovered, was refused instead of dialled")
            assert route.call_count == SA_BREAKER_FAILURES
    finally:
        client.close()


# ------------------------------------------------------------------------ critic#4
def _snapshot(*, ingest_ts, spot=350.0) -> ChainSnapshot:
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=ingest_ts,
                         ingest_ts=ingest_ts, spot=spot, quotes=[],
                         publisher_stamped=True)


def test_a_frozen_chain_snapshot_stamped_its_spot_against_the_current_clock():
    """`engine.last_snapshot` is replaced only on a real fetch, so during a
    chain outage it is the SAME object, cycle after cycle -- and its `.spot`
    used to be stamped into the learning trail against the CURRENT wall
    clock regardless, a real price answering the wrong instant. Measured:
    the 2026-09-23 03:42:33Z Cboe freeze.

    fix-REST3-1-verify-r3 section 2: the pure `_spot_for_settle` checks below
    kept passing when `Application._learn`'s real call site was reverted to
    `spot = snap.spot if snap else None`, because nothing here calls
    `_learn`. The block below drives the real `_learn` call site, built the
    same way `test_learn_records_the_quantity_and_friction_it_was_handed.py`
    does: a minimal `Application.__new__` with only the attributes `_learn`
    reads. (Folds in the former
    `test_a_frozen_chain_snapshot_stamped_its_spot_at_the_real_learn_call_site`,
    added in round 1 as B2's companion.)"""
    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=UTC)
    fresh = _snapshot(ingest_ts=now - dt.timedelta(seconds=30))
    assert _spot_for_settle(fresh, now) == 350.0

    frozen = _snapshot(ingest_ts=now - dt.timedelta(hours=2))
    assert _spot_for_settle(frozen, now) is None, (
        "a snapshot frozen for two hours was still handed to the learning "
        "trail as this cycle's spot")

    assert _spot_for_settle(None, now) is None

    # Through the real _learn call site, not only the pure helper.
    class _SpyLoop:
        def __init__(self):
            self.settle_calls: list = []

        def record(self, **kwargs):
            pass

        def settle(self, now, *, marks, spot, portfolio=None, level=None,
                  iv_marks=None):
            self.settle_calls.append(spot)
            return []

    class _Engine:
        def __init__(self, portfolio, last_snapshot):
            self.portfolio = portfolio
            self.last_snapshot = last_snapshot

        def marks(self) -> dict:
            return {}

    from tbot.engine import CycleResult
    from tbot.ops.health import Level

    app = app_mod.Application.__new__(app_mod.Application)
    loop = _SpyLoop()
    app.learning = loop
    app.engine = _Engine(Portfolio(starting_cash=5000.0), frozen)
    app.dashboard = None
    app.conn = None
    app.discovered_entries = []

    result = CycleResult(at=now, level=Level.L4_FULL, market_open=True)
    app._learn(now, result)
    assert loop.settle_calls == [None], (
        "a chain snapshot frozen for two hours reached the learning trail's "
        f"real settle() call site as a live spot: {loop.settle_calls}")


def test_the_ordinary_cboe_delay_still_reaches_the_learning_trail():
    """`SPOT_FREEZE_LIMIT_S` must sit well past the routine ~900s Cboe
    delay -- this is about a genuine freeze, not the normal case -- so
    requirement zero holds: nothing here silently starves the trail on an
    ordinary cycle."""
    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=UTC)
    routine = _snapshot(ingest_ts=now - dt.timedelta(seconds=900))
    assert _spot_for_settle(routine, now) == 350.0


# --------------------------------------------------------------------- prior-only#8
def test_a_restarted_process_left_no_trace_on_the_resilience_panel(tmp_path):
    """`save_checkpoint`'s "restarts" counted loop restarts INSIDE the
    process that wrote it, never restarts of the PROCESS itself -- so a
    fresh process always wrote `restarts: 0` again however many times
    launchd had already relaunched it, and `/api/resilience`
    (`len(state.restarts)`) reported a bot that had never restarted on
    every single boot after the first."""
    a1 = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        _supervised(a1, max_cycles=0)
        assert a1.dashboard.restarts == [], (
            "a first-ever boot, with no checkpoint to resume from, recorded "
            "a restart that never happened")
        a1.save_checkpoint()
    finally:
        a1.close()

    a2 = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        _supervised(a2, max_cycles=0)
        assert len(a2.dashboard.restarts) >= 1, (
            "a process that resumed from a checkpoint left no trace on "
            "dashboard.restarts, so /api/resilience would still report 0")
    finally:
        a2.close()


# -------------------------------------------------------------------- prior-only#16
# Writer: `Notifier.notify`, called from `_desk_broker` (boot halt / disarmed
#         guard) and `_serve` (port bind refusal). Reader: whatever the
#         operator's `TBOT_NOTIFY_WEBHOOK_URL` points at -- outside this
#         process, which is the whole point. Across a restart: throttle
#         state resets with the process; a fresh boot may re-send a message
#         it just sent, which is the safe direction to be wrong in. Venue:
#         none -- desk-wide operational alerting.
def test_notify_with_no_webhook_configured_touches_no_network():
    calls: list = []
    notifier = Notifier("", post=lambda *a, **k: calls.append((a, k)))
    assert notifier.enabled is False
    assert notifier.notify("something is wrong") is False
    assert calls == []


def test_notify_sends_once_then_throttles_the_same_message():
    calls: list = []
    notifier = Notifier("https://example.invalid/hook",
                        post=lambda *a, **k: calls.append((a, k)),
                        min_interval_s=300.0)
    t0 = dt.datetime(2026, 9, 24, 12, 0, tzinfo=UTC)
    assert notifier.notify("halted", now=t0) is True
    assert len(calls) == 1
    assert notifier.notify("halted", now=t0 + dt.timedelta(seconds=5)) is False
    assert len(calls) == 1, "the same message was sent twice inside the floor"
    # A DIFFERENT message must get through even while the first is throttled.
    assert notifier.notify("a different failure", now=t0) is True
    assert len(calls) == 2
    assert notifier.notify(
        "halted", now=t0 + dt.timedelta(seconds=301)) is True
    assert len(calls) == 3


def test_a_failing_notification_did_not_raise_into_the_loop():
    def boom(*a, **k):
        raise OSError("connection refused")

    notifier = Notifier("https://example.invalid/hook", post=boom)
    # Must not raise -- a notifier that can crash the cycle it is reporting
    # on reproduces the failure one level up.
    assert notifier.notify("halted") is True


def test_webhook_url_disabled_by_default(monkeypatch):
    monkeypatch.delenv("TBOT_NOTIFY_WEBHOOK_URL", raising=False)
    assert webhook_url({}) == ""
    assert build_notifier({}).enabled is False
    monkeypatch.setenv("TBOT_NOTIFY_WEBHOOK_URL", "https://example.invalid/x")
    assert webhook_url(None) == "https://example.invalid/x"


def test_the_boot_halt_was_never_reported_to_a_human():
    """FM13/CAP-3: "no notification path exists anywhere in src/" -- a
    stranded desk halted at boot with nothing but a log line nobody was
    watching."""
    calls: list = []
    notifier = Notifier("https://example.invalid/hook",
                        post=lambda *a, **k: calls.append(k["json"]["text"]))
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=1.20,
             fees=0.04, filled_at=dt.datetime(2026, 9, 3, 11, 0, tzinfo=UTC),
             spread_at_fill=0.04, venue="webull"),
        fill_key="opened-at-webull")
    broker = _desk_broker(pf, allowed=False, corrected_marks=lambda: {},
                          notifier=notifier)
    assert isinstance(broker, StrandedBookBroker)
    assert len(calls) == 1, "the boot halt produced no notification"
    assert "HALTED AT BOOT" in calls[0]


def test_the_disarmed_guard_was_never_reported_to_a_human():
    calls: list = []
    notifier = Notifier("https://example.invalid/hook",
                        post=lambda *a, **k: calls.append(k["json"]["text"]))
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=1.20,
             fees=0.04, filled_at=dt.datetime(2026, 9, 3, 11, 0, tzinfo=UTC),
             spread_at_fill=0.04, venue="webull"),
        fill_key="opened-at-webull")
    broker = _desk_broker(pf, allowed=True, corrected_marks=lambda: {},
                          notifier=notifier)
    assert type(broker) is SimulatedBroker
    assert len(calls) == 1, "the disarmed-guard configuration was never reported"
    assert ALLOW_SIMULATOR_ON_VENUE_BOOK_ENV in calls[0]


def test_desk_broker_never_raises_when_no_notifier_is_given():
    """`notifier` is optional: every existing caller and every existing test
    that builds `_desk_broker` without one must keep working -- including the
    two branches that actually touch `notifier` (the boot-halt and disarmed-
    guard messages), which are exactly the two this fix group added.

    fix-REST3-1-verify-r3 section 2/7: a FLAT portfolio (no stranded book)
    returns from `_desk_broker` before either `if notifier is not None:`
    check ever runs, so the original version of this test passed unchanged
    even with that guard removed -- decorative for the property it named. A
    stranded book (open lots at a venue with no adapter) is what actually
    reaches both guards, in both directions of the `allowed` switch."""
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol="TSLA260918C00380000", quantity=1, price=1.20,
             fees=0.04, filled_at=dt.datetime(2026, 9, 3, 11, 0, tzinfo=UTC),
             spread_at_fill=0.04, venue="webull"),
        fill_key="opened-at-webull")

    halted = _desk_broker(pf, allowed=False, corrected_marks=lambda: {})
    assert isinstance(halted, StrandedBookBroker), (
        "test setup: expected the boot-halt broker over a stranded book")

    disarmed = _desk_broker(pf, allowed=True, corrected_marks=lambda: {})
    assert type(disarmed) is SimulatedBroker, (
        "test setup: expected the disarmed-guard simulator over a stranded "
        "book")


# =====================================================================
# fix-REST3-1-verify-r2 (round 1, against 61c107a): two blocking items.
#
# B1: `_refresh_agent_catalog` (llm-agents#3) added a network call inside the
# trading loop that repeats every cycle while it fails -- the same shape this
# fix group closed for stockanalysis.com under critic#3, just left open for
# OpenRouter's own catalogue. Closed below in `ModelCatalog.due`/`refresh`
# (`CATALOG_RETRY_BACKOFF_S`, mirroring `DAILY_CLOSES_RETRY_BACKOFF_S`).
#
# B2: five of the eleven survivors' regression tests only exercised a pure
# helper and kept passing when the REAL call site was put back to the
# original defect (app-3#14, critic#3's app.py leg, critic#4, llm-agents#3,
# prior-only#16). llm-agents#3 and prior-only#16 keep a separate real-call-
# site test below, alongside the pre-existing helper-level test named in its
# comment. fix-REST3-1-verify-r3 flagged the other three (app-3#14, critic#3's
# app.py leg, critic#4) as still decorative even with a separate companion in
# place -- the ORIGINAL, named-after-the-survivor test still passed with the
# real defect reinstated -- so those three now carry the real-call-site
# assertions inline, in the original test named in each survivor's own
# section above, and the once-separate companion was folded in rather than
# kept as a second, redundant test.
# =====================================================================


# ------------------------------------------------------------- llm-agents#3, B1
# Writer: `ModelCatalog.refresh`, called from `_refresh_agent_catalog` inside
#         the proposer, on every `Engine.tick` (every ~60s cycle). Reader:
#         `ModelCatalog.due` on the very next call, which now also consults
#         `last_failure_at`. Across a restart: in-memory only, resets to
#         "never attempted" -- one dial is the right first move, matching
#         every other breaker in this file. Venue: none, OpenRouter only.
def test_a_failed_catalog_refresh_retried_every_cycle():
    """`fetched_at` is set only on a SUCCESSFUL refresh, so a failure fell
    through `due()`'s "not fetched recently" check every single cycle --
    `_refresh_agent_catalog` runs inside the proposer, on every `Engine.tick`
    -- paying `fetch_free_models`'s full `timeout_s` (10s httpx) inside the
    60s cycle budget for as long as OpenRouter stayed unreachable. Measured
    in review-REST3-1 round 2: 10 network attempts in 10 cycles 60s apart."""
    from tbot.llm import catalog as catalog_mod
    from tbot.llm.catalog import ModelCatalog

    now = dt.datetime(2026, 9, 27, 15, 0, tzinfo=UTC)
    calls = 0

    def failing_fetch(*, api_key, timeout_s):
        nonlocal calls
        calls += 1
        return None

    cat = ModelCatalog(api_key="k")
    _orig = catalog_mod.fetch_free_models
    catalog_mod.fetch_free_models = failing_fetch
    try:
        cat.refresh(now)
        assert calls == 1
        # One minute later -- the next cycle. Must back off, not retry.
        cat.refresh(now + dt.timedelta(seconds=60))
        assert calls == 1, (
            "a failed catalogue refresh was retried on the very next cycle, "
            "with no backoff")
        # The backoff window has elapsed: due again.
        cat.refresh(now + dt.timedelta(seconds=catalog_mod.CATALOG_RETRY_BACKOFF_S
                                       + 1))
        assert calls == 2
    finally:
        catalog_mod.fetch_free_models = _orig


def test_catalog_refresh_still_retries_promptly_after_a_real_recovery():
    """Requirement zero, the other direction: a guard that can refuse a
    legitimate refresh must be proven not to. A failure followed by the
    backoff window elapsing must fetch again -- the backoff is a delay, not
    a permanent latch."""
    from tbot.llm import catalog as catalog_mod
    from tbot.llm.catalog import ModelCatalog
    from tbot.llm.router import DEFAULT_MODELS as _DM

    now = dt.datetime(2026, 9, 27, 15, 0, tzinfo=UTC)
    results = [None, list(_DM[:1])]

    def flaky_fetch(*, api_key, timeout_s):
        return results.pop(0)

    cat = ModelCatalog(api_key="k", seed=list(_DM[:1]))
    _orig = catalog_mod.fetch_free_models
    catalog_mod.fetch_free_models = flaky_fetch
    try:
        assert cat.refresh(now) is False        # fails
        assert cat.fetched_at is None
        later = now + dt.timedelta(seconds=catalog_mod.CATALOG_RETRY_BACKOFF_S
                                   + 1)
        cat.refresh(later)                       # backoff elapsed: retried
        assert cat.fetched_at == later, (
            "the backoff blocked a refresh attempt made well after its own "
            "window had elapsed")
    finally:
        catalog_mod.fetch_free_models = _orig


def test_a_failed_catalog_refresh_retried_every_cycle_at_the_proposer_call_site():
    """B2: the pre-existing
    `test_the_router_kept_a_boot_time_copy_of_the_model_catalogue` calls
    `_refresh_agent_catalog` directly with a hand-rolled `FakeCatalog`, so it
    proves nothing about the REAL `ModelCatalog`'s backoff, and nothing about
    whether the proposer's real call site (`_make_proposer`'s `propose`,
    `app.py` ~4034) is what invokes it every tick. This drives both for
    real: a real `ModelCatalog` behind a real `AgentPanel`, refreshed only by
    calling the actual `propose()` closure returned by `_make_proposer`, the
    same object `Engine.tick` calls every cycle. Reverting either
    `ModelCatalog`'s backoff (B1) or the proposer's unconditional call to
    `_refresh_agent_catalog` (this survivor's original wiring gap) fails
    this test; the pure-helper test above only catches the first."""
    from tbot.agents.panel import AgentPanel
    from tbot.config import load_config
    from tbot.engine import CycleResult
    from tbot.llm import catalog as catalog_mod
    from tbot.llm.catalog import ModelCatalog
    from tbot.ops.health import Level
    from tbot.web.api import DashboardState
    from tests.test_entry_selection import DAY, SPOT, _book, _cluster

    calls = 0

    def failing_fetch(*, api_key, timeout_s):
        nonlocal calls
        calls += 1
        return None

    _orig = catalog_mod.fetch_free_models
    catalog_mod.fetch_free_models = failing_fetch
    try:
        catalog = ModelCatalog(api_key="k", models=list(DEFAULT_MODELS[:1]))
        router = FreeFirstRouter(ledger=object(), models=list(catalog.models))
        panel = AgentPanel(router=router,
                           call=lambda *a, **k: (None, "", True),
                           catalog=catalog)

        cfg = load_config(env={}) | {"signal_desk_enabled": False}
        state = DashboardState(config=cfg)
        state.agents = panel
        proposer = _make_proposer(cfg, state)

        front = DAY + dt.timedelta(days=8)
        back = DAY + dt.timedelta(days=15)
        book = _book((front, 0.45), (back, 0.45), buy=[])   # empty funnel is fine
        ts = dt.datetime(2026, 9, 27, 15, 50, tzinfo=ET)

        def tick(at):
            snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=at,
                                 ingest_ts=at, spot=SPOT, quotes=book,
                                 publisher_stamped=True)
            result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
            proposer(snap, [_cluster()], result)

        tick(ts)
        assert calls == 1, (
            "the proposer's call site never reached ModelCatalog.refresh")
        tick(ts + dt.timedelta(seconds=60))     # the very next cycle
        assert calls == 1, (
            "a failed catalogue refresh was retried on the next cycle through "
            "the real proposer call site, not just in the isolated helper")
    finally:
        catalog_mod.fetch_free_models = _orig


# ------------------------------------------------------------- prior-only#16, B2
def test_the_boot_halt_was_never_reported_to_a_human_through_build(
        tmp_path, monkeypatch):
    """B2: `test_the_boot_halt_was_never_reported_to_a_human` calls
    `_desk_broker` directly with a hand-built `Notifier`, so it proves
    nothing about whether `build()` actually constructs ONE notifier and
    wires it into both `_desk_broker` (this test) and `Application.notifier`
    (below) -- the whole point of prior-only#16. Reverting `build()`'s
    `notifier=notifier` argument to `_desk_broker` leaves this test's own
    boot-halt scenario silent while the direct-call test above keeps
    passing, because it builds its own `Notifier` and never goes through
    `build()` at all."""
    import tbot.ops.notify as notify_mod
    from tests.test_boot_venue_guard import seeded_ledger

    sent: list[str] = []

    def fake_post(url, *, json, timeout):
        sent.append(json["text"])

    monkeypatch.setattr(notify_mod, "_default_post", fake_post)
    seeded_ledger(tmp_path)      # six open Webull lots, no venue armed
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
              "TBOT_SQLITE_PATH": str(tmp_path / "tbot.sqlite3"),
              "TBOT_NOTIFY_WEBHOOK_URL": "https://example.invalid/hook"})
    try:
        assert isinstance(a.engine.broker, StrandedBookBroker), (
            "test setup: expected the boot-halt broker, got "
            f"{type(a.engine.broker)}")
        assert a.notifier is not None and a.notifier.enabled, (
            "build() did not wire a live notifier onto Application at all")
        assert len(sent) == 1 and "DESK HALTED AT BOOT" in sent[0], (
            "build()'s own boot-halt path never reached the notifier it "
            f"built: sent={sent}")
    finally:
        a.close()
