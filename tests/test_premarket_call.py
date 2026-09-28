"""The morning's call: when it is written, when it may change, what it reads.

Build group PM-A, DESIGN-premarket-predictor-2026-09-28 sections 3, 4 and 12
(CC1-CC13, CC28-CC30, CC34, CC42, CC43). Every test is named after the mistake it
guards and was mutation-proven: the defect reinstated, the named test watched
failing, the defect removed.
"""
from __future__ import annotations

import datetime as dt
import socket
import sqlite3

import pytest
from _premarket_support import (
    MON,
    SESSION,
    SOURCE,
    SYMBOL,
    BarsRead,
    NewsFeedState,
    Providers,
    cluster,
    et,
    gap_quote,
    healthy_feeds,
    make_db,
    minute_series,
    put_gex,
    put_row,
    recorder,
    trading_days,
)

from tbot.compute import premarket as pm
from tbot.compute.premarket import GapQuote, GexRow, NewsVote
from tbot.data.quote import ExtendedQuote
from tbot.learning.premarket import votes_from_clusters
from tbot.market_calendar import ET, session_for
from tbot.storage import premarket_call as store

TUE = dt.date(2026, 9, 29)


def _write(conn, *, called_at, final=True, day=MON, fields=None):
    session = session_for(day)
    return store.write_call(
        conn, market_date=day, symbol=SYMBOL, rule_version=pm.RULE_VERSION,
        params_json="{}", session_open=session.open, session_close=session.close,
        called_at=called_at, lead_s=(session.open - called_at).total_seconds(),
        final=final, fields=fields or {"call": "up", "reason": "follow_gap"})


# ------------------------------------------------------------ the open is strict
def test_a_call_recorded_at_or_after_the_open_counted_as_premarket(tmp_path):
    conn = make_db(tmp_path)
    # The store refuses, in SQL, a call stamped at or after the open.
    assert _write(conn, called_at=SESSION.open) is False
    assert _write(conn, called_at=SESSION.open + dt.timedelta(seconds=1)) is False
    assert store.get_row(conn, MON, SYMBOL) is None

    # CC1: a cycle at exactly 09:30:00 with no row writes `missed`, never a call,
    # and does not even ask the gap source.
    p = Providers(quote=gap_quote())
    recorder(conn, p).run(et(9, 30))
    row = store.get_row(conn, MON, SYMBOL)
    assert row["call"] == "missed"
    assert row["reason"] == "no_cycle_in_window"
    assert p.gap_calls == 0

    # CC5: a provisional NO CALL at 09:29; at 09:30 the gap is usable. The row
    # turns final AS A NO CALL -- nothing after the open changes a call.
    p2 = Providers(quote_fn=lambda at: None if at < et(9, 30, day=TUE)
                   else gap_quote(gap=0.01, at=et(9, 29, 50, day=TUE)))
    r2 = recorder(conn, p2)
    r2.run(et(9, 29, day=TUE))
    # A provisional row is still not replaceable by an evaluation stamped at or
    # after the open, whatever the caller believes.
    assert _write(conn, called_at=et(9, 30, day=TUE), day=TUE) is False
    r2.run(et(9, 30, day=TUE))
    row = store.get_row(conn, TUE, SYMBOL)
    assert (row["call"], row["reason"], row["final"]) == ("no_call", "no_usable_gap", 1)
    assert row["attempts"] == 1
    assert p2.gap_calls == 1, "the gap source was asked at or after the open"


def test_a_provisional_no_call_was_never_retried_before_the_open(tmp_path):
    """CC2: one 429 at 09:25 must not cost the morning."""
    conn = make_db(tmp_path)
    p = Providers(quote_fn=lambda at: None if at < et(9, 26)
                  else gap_quote(gap=0.008, at=et(9, 25, 30)))
    r = recorder(conn, p)
    r.run(et(9, 25))
    row = store.get_row(conn, MON, SYMBOL)
    assert (row["call"], row["reason"], row["final"]) == ("no_call", "no_usable_gap", 0)
    r.run(et(9, 26))
    row = store.get_row(conn, MON, SYMBOL)
    assert (row["call"], row["final"]) == ("up", 1)
    assert row["attempts"] == 2
    assert row["first_attempt_at"] == store.iso_utc(et(9, 25))
    assert row["called_at"] == store.iso_utc(et(9, 26))
    assert row["lead_s"] == 240.0

    # The other half of "provisional": finalising before the open would freeze a
    # NO CALL a later pre-open cycle was entitled to improve. The SQL refuses it.
    conn2 = make_db(tmp_path / "b")
    recorder(conn2, Providers(quote=None)).run(et(9, 25))
    assert store.finalize_row(conn2, market_date=MON, symbol=SYMBOL, at=et(9, 27)) is False
    assert store.get_row(conn2, MON, SYMBOL)["final"] == 0
    assert store.finalize_row(conn2, market_date=MON, symbol=SYMBOL, at=et(9, 30)) is True


def test_a_final_call_was_replaced_by_a_later_cycle(tmp_path):
    conn = make_db(tmp_path)
    # CC3: UP at 09:25 is final; at 09:27 the gap is -0.5%. Unchanged.
    quotes = {et(9, 25): gap_quote(gap=0.008),
              et(9, 27): gap_quote(gap=-0.005, at=et(9, 26, 50))}
    p = Providers(quote_fn=lambda at: quotes.get(at))
    r = recorder(conn, p)
    r.run(et(9, 25))
    r.run(et(9, 27))
    row = store.get_row(conn, MON, SYMBOL)
    assert (row["call"], row["final"], row["attempts"]) == ("up", 1, 1)
    assert p.gap_calls == 1, "a final row must not cost another request"

    # CC4: NO CALL small_gap at 09:25 is final too; +0.6% at 09:28 changes nothing.
    conn2 = make_db(tmp_path / "b")
    quotes2 = {et(9, 25, day=TUE): gap_quote(gap=0.001, at=et(9, 24, day=TUE)),
               et(9, 28, day=TUE): gap_quote(gap=0.006, at=et(9, 27, day=TUE))}
    p2 = Providers(quote_fn=lambda at: quotes2.get(at))
    r2 = recorder(conn2, p2)
    r2.run(et(9, 25, day=TUE))
    r2.run(et(9, 28, day=TUE))
    row = store.get_row(conn2, TUE, SYMBOL)
    assert (row["call"], row["reason"], row["final"]) == ("no_call", "small_gap", 1)
    # ...and the store refuses it on its own, whatever the caller believes.
    assert _write(conn2, called_at=et(9, 28, day=TUE), day=TUE) is False


class _FailingStore:
    """The shared connection, refusing every write to the table on demand."""

    def __init__(self, conn):
        self._conn = conn
        self.fail = True

    def execute(self, sql, *args):
        if self.fail and "INSERT INTO premarket_call" in sql:
            raise sqlite3.OperationalError("disk I/O error")
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_a_morning_with_no_cycle_before_the_open_left_no_trace(tmp_path):
    conn = make_db(tmp_path)
    recorder(conn, Providers(quote=gap_quote())).run(et(9, 31))
    row = store.get_row(conn, MON, SYMBOL)
    assert row is not None and row["call"] == "missed" and row["final"] == 1

    # CC30: the recorder fails on every cycle from 09:25 to 09:29. No cycle
    # raises, and at 09:30 a `missed` row carries the last error.
    failing = _FailingStore(make_db(tmp_path / "b"))
    r = recorder(failing, Providers(quote=gap_quote()))
    for minute in range(25, 30):
        r.run(et(9, minute))
    assert store.get_row(failing._conn, MON, SYMBOL) is None
    failing.fail = False
    r.run(et(9, 30))
    row = store.get_row(failing._conn, MON, SYMBOL)
    assert row["call"] == "missed"
    assert "disk I/O error" in row["last_error"]


def test_a_holiday_was_recorded_as_a_missed_morning(tmp_path):
    """CC28: 3 Jul 2026 is a full closure, Thanksgiving is shut; no row, no miss."""
    conn = make_db(tmp_path)
    p = Providers(quote=gap_quote())
    r = recorder(conn, p)
    for day in (dt.date(2026, 7, 3), dt.date(2026, 11, 26)):
        assert session_for(day) is None
        for hh, mm in ((9, 25), (9, 30), (10, 0), (16, 30)):
            r.run(et(hh, mm, day=day))
    assert conn.execute("SELECT COUNT(*) FROM premarket_call").fetchone()[0] == 0
    assert p.gap_calls == 0


def test_the_call_window_stayed_on_daylight_time_after_the_clocks_changed(tmp_path):
    """CC29: 09:25-09:30 ET is 13:25-13:30Z under EDT and 14:25-14:30Z after 1 Nov."""
    fri, mon = dt.date(2026, 10, 30), dt.date(2026, 11, 2)
    utc = dt.UTC
    assert pm.call_window(session_for(fri)) == (
        dt.datetime(2026, 10, 30, 13, 25, tzinfo=utc),
        dt.datetime(2026, 10, 30, 13, 30, tzinfo=utc))
    assert pm.call_window(session_for(mon)) == (
        dt.datetime(2026, 11, 2, 14, 25, tzinfo=utc),
        dt.datetime(2026, 11, 2, 14, 30, tzinfo=utc))

    conn = make_db(tmp_path)
    p = Providers(quote_fn=lambda at: gap_quote(gap=0.008, at=at - dt.timedelta(seconds=30),
                                                day=mon))
    r = recorder(conn, p)
    # 13:26Z on 2 Nov is 08:26 ET: before the window. It must not call.
    r.run(dt.datetime(2026, 11, 2, 13, 26, tzinfo=utc))
    assert store.get_row(conn, mon, SYMBOL) is None and p.gap_calls == 0
    r.run(dt.datetime(2026, 11, 2, 14, 26, tzinfo=utc))
    assert store.get_row(conn, mon, SYMBOL)["call"] == "up"


# ------------------------------------------------------------------- the news
def test_monday_missed_the_weekend_news_because_the_window_was_24_hours():
    """CC6: a Monday's window starts at Friday's close, not "24 hours ago"."""
    called = et(9, 25)
    sat = dt.datetime(2026, 9, 26, 11, 0, tzinfo=ET)
    fri_pm = dt.datetime(2026, 9, 25, 15, 0, tzinfo=ET)      # before Friday's close
    votes = [NewsVote("sat", "down", 0.5, sat, False),
             NewsVote("fri", "down", 0.5, fri_pm, False)]
    news = pm.read_news(votes, healthy_feeds(called), SESSION, called)
    assert [e["cluster_id"] for e in news.entries] == ["sat"]
    assert news.net == pytest.approx(-0.5)
    assert pm.news_window_start(SESSION) == dt.datetime(2026, 9, 25, 16, 0, tzinfo=ET)
    # After an early close the window starts at 13:00, not 16:00.
    day_after = dt.date(2026, 11, 30)              # Monday after Thanksgiving Friday
    assert pm.news_window_start(session_for(day_after)) == dt.datetime(
        2026, 11, 27, 13, 0, tzinfo=ET)


def test_the_capability_ceiling_zeroed_every_overnight_headline(tmp_path):
    """CC7: at L0 the ceiling is 0.0. The rule reads the confidence BEFORE it."""
    first_seen = et(6, 0)
    c = cluster("recall", "Tesla recalls 500,000 vehicles over brake defect",
                "sec_edgar", first_seen)
    (vote,) = votes_from_clusters([c], et(9, 25))
    assert vote.direction == "down"
    assert vote.confidence >= pm.NEWS_MIN_CONF, (
        f"pre-ceiling confidence {vote.confidence} would not veto")
    conn = make_db(tmp_path)
    recorder(conn, Providers(quote=gap_quote(gap=0.008), clusters=[c])).run(et(9, 25))
    row = store.get_row(conn, MON, SYMBOL)
    assert (row["call"], row["reason"]) == ("no_call", "news_disagrees")
    assert row["news_net"] < -pm.NEWS_MIN_CONF


def test_a_social_only_cluster_vetoed_the_call():
    """CC8: StockTwits opposes the gap at its capped 0.30. No veto: social never votes."""
    called = et(9, 25)
    votes = [NewsVote("st", "down", 0.30, et(8, 0), True)]
    news = pm.read_news(votes, healthy_feeds(called), SESSION, called)
    assert news.net == 0.0 and news.social_down == 1
    assert news.social_down_conf == pytest.approx(0.30)
    gap = pm.read_gap(gap_quote(gap=0.008), SESSION, called)
    assert pm.decide(gap, news).call == "up"


def test_an_unclear_headline_counted_as_a_vote():
    """CC9: `unclear` at 0.9 does not count toward news_net."""
    called = et(9, 25)
    votes = [NewsVote("u", "unclear", 0.9, et(8, 0), False)]
    news = pm.read_news(votes, healthy_feeds(called), SESSION, called)
    assert news.net == 0.0 and news.unclear == 1
    gap = pm.read_gap(gap_quote(gap=0.008), SESSION, called)
    assert pm.decide(gap, news).call == "up"


def test_silent_news_feeds_read_as_no_news():
    """CC10: nothing answered for 3 hours. NO CALL news_unknown, never "no veto"."""
    called = et(9, 25)
    stale = [NewsFeedState("reuters_business", False, called - dt.timedelta(hours=3))]
    for feeds in (stale, [], None, [NewsFeedState("stocktwits", True, called)]):
        news = pm.read_news([], feeds, SESSION, called)
        assert news.ok is False and news.net is None
        gap = pm.read_gap(gap_quote(gap=0.008), SESSION, called)
        decision = pm.decide(gap, news)
        assert (decision.call, decision.reason, decision.final) == (
            "no_call", "news_unknown", False)
    # Healthy feeds with nothing in the window is a REAL zero.
    real_zero = pm.read_news([], healthy_feeds(called), SESSION, called)
    assert real_zero.ok is True and real_zero.net == 0.0


# -------------------------------------------------------------------- the gap
def test_the_gap_was_computed_from_two_providers():
    """CC11: price from one provider, prior close from another. Refused."""
    called = et(9, 25)
    mixed = GapQuote(price=375.0, price_at=et(9, 24), price_source=pm.GAP_SOURCE,
                     prior_close=372.11, prior_close_source="webull_bars_1m")
    reading = pm.read_gap(mixed, SESSION, called)
    assert reading.usable is False and reading.gap is None
    assert "mixed" in reading.why
    other = GapQuote(price=375.0, price_at=et(9, 24), price_source="webull_extended",
                     prior_close=372.11, prior_close_source="webull_extended")
    assert pm.read_gap(other, SESSION, called).usable is False


def test_a_replayed_after_hours_print_was_used_as_the_premarket_price():
    """CC12: the vendor replays its 19:59 print all night. That is not today's
    pre-market session."""
    called = et(9, 25)
    friday_print = dt.datetime(2026, 9, 25, 19, 59, tzinfo=ET)
    replay = ExtendedQuote(symbol="TSLA", close=372.11, session="After-hours",
                           extended=372.59, extended_at=friday_print, fetched_at=called)
    reading = pm.read_gap(pm.gap_quote_from_extended(replay), SESSION, called)
    assert reading.usable is False and reading.why == "not pre-market"
    # Before the pre-market opens (04:00 ET) is not pre-market either.
    early = ExtendedQuote(symbol="TSLA", close=372.11, session="Pre-market",
                          extended=372.9, extended_at=et(3, 30), fetched_at=called)
    assert pm.read_gap(pm.gap_quote_from_extended(early), SESSION, called).usable is False
    # A genuine 09:24 pre-market print is usable, and reads `extended`, not `last`.
    live = ExtendedQuote(symbol="TSLA", close=372.11, session="Pre-market",
                         extended=375.0, extended_at=et(9, 24), fetched_at=called)
    good = pm.read_gap(pm.gap_quote_from_extended(live), SESSION, called)
    assert good.usable and good.gap == pytest.approx(375.0 / 372.11 - 1)
    # No extended print: the close is not presented as a pre-market trade.
    none = ExtendedQuote(symbol="TSLA", close=372.11, session="Pre-market",
                         extended=None, fetched_at=called)
    assert pm.read_gap(pm.gap_quote_from_extended(none), SESSION, called).usable is False


def test_a_future_stamped_input_informed_the_call(tmp_path):
    """CC13 and CC34: an input stamped after `called_at` is refused, and recorded."""
    called = et(9, 25)
    future = gap_quote(gap=0.008, at=called + dt.timedelta(seconds=20))
    reading = pm.read_gap(future, SESSION, called)
    assert reading.usable is False and reading.why == "future stamp"
    assert reading.price_at == called + dt.timedelta(seconds=20)
    # Too old is refused as well.
    old = gap_quote(gap=0.008, at=called - dt.timedelta(seconds=pm.GAP_MAX_AGE_S + 1))
    assert pm.read_gap(old, SESSION, called).why == "too old"

    conn = make_db(tmp_path)
    recorder(conn, Providers(quote=future)).run(called)
    row = store.get_row(conn, MON, SYMBOL)
    assert row["gap_usable"] == 0 and row["gap_why"] == "future stamp"
    assert row["gap_price_at"] == store.iso_utc(called + dt.timedelta(seconds=20))

    # CC34: a GEX row published at 09:26 is not used by a call made at 09:25;
    # the older, usable row beneath it is.
    conn2 = make_db(tmp_path / "b")
    fri_close = dt.datetime(2026, 9, 25, 15, 59, 59, tzinfo=ET)
    put_gex(conn2, snapshot_ts=fri_close, source=pm.GEX_SOURCE,
            recorded_at=fri_close, zero_gamma=361.33)
    put_gex(conn2, snapshot_ts=et(9, 26), source=pm.GEX_SOURCE,
            recorded_at=et(9, 26), zero_gamma=399.99)
    recorder(conn2, Providers(quote=gap_quote())).run(called)
    row = store.get_row(conn2, MON, SYMBOL)
    assert row["zero_gamma_level"] == 361.33
    conn3 = make_db(tmp_path / "c")
    put_gex(conn3, snapshot_ts=et(9, 26), source=pm.GEX_SOURCE, recorded_at=et(9, 26))
    recorder(conn3, Providers(quote=gap_quote())).run(called)
    row = store.get_row(conn3, MON, SYMBOL)
    assert (row["gex_usable"], row["gex_why"], row["zero_gamma_level"]) == (
        0, "gex_future", None)


def test_gex_from_a_retired_or_stale_source_was_recorded_as_known(tmp_path):
    """CC42, three cases, each through the recorder."""
    called = et(9, 25)
    fri_close = dt.datetime(2026, 9, 25, 15, 59, 59, tzinfo=ET)

    # (a) The newest webull_chain row is two sessions old.
    a = make_db(tmp_path / "a")
    thu = dt.datetime(2026, 9, 24, 15, 59, 59, tzinfo=ET)
    put_gex(a, snapshot_ts=thu, source=pm.GEX_SOURCE, recorded_at=thu)
    recorder(a, Providers(quote=gap_quote())).run(called)
    row = store.get_row(a, MON, SYMBOL)
    assert (row["gex_usable"], row["gex_why"]) == (0, "gex_stale")
    assert row["zero_gamma_level"] is None

    # (b) Only cboe_delayed rows exist: a retired source is never read.
    b = make_db(tmp_path / "b")
    put_gex(b, snapshot_ts=fri_close, source="cboe_delayed", recorded_at=fri_close,
            zero_gamma=355.11)
    recorder(b, Providers(quote=gap_quote())).run(called)
    row = store.get_row(b, MON, SYMBOL)
    assert (row["gex_usable"], row["gex_why"]) == (0, "gex_none")
    assert row["zero_gamma_level"] is None

    # Each layer refuses a retired source on its own: the pure reader ...
    cboe = GexRow(fri_close, "cboe_delayed", "2026-09-24", 355.11, 380.0, 350.0, 1.0)
    assert pm.read_gex([cboe], SESSION, called).why == "gex_none"
    # ... and the store's query, which never returns another source's row.
    assert {r["source"] for r in store.gex_candidates(b, pm.GEX_SOURCE)} == set()
    put_gex(b, snapshot_ts=fri_close, source=pm.GEX_SOURCE, recorded_at=fri_close)
    assert {r["source"] for r in store.gex_candidates(b, pm.GEX_SOURCE)} == {pm.GEX_SOURCE}

    # (c) recorded_at moved to 09:26 by an upsert while snapshot_ts is Friday's
    # close. Staleness is judged on snapshot_ts, so it is usable, the values are
    # copied onto the row, and the age is measured from the publisher's stamp.
    c = make_db(tmp_path / "c")
    put_gex(c, snapshot_ts=fri_close, source=pm.GEX_SOURCE, recorded_at=et(9, 26),
            zero_gamma=361.33)
    recorder(c, Providers(quote=gap_quote())).run(called)
    row = store.get_row(c, MON, SYMBOL)
    assert (row["gex_usable"], row["gex_why"]) == (1, None)
    assert row["zero_gamma_level"] == 361.33 and row["call_wall"] == 377.5
    assert row["gex_age_s"] == pytest.approx((called - fri_close).total_seconds())
    assert row["gex_snapshot_ts"] == store.iso_utc(fri_close)


def test_a_retried_call_was_pooled_without_its_own_stratum(tmp_path):
    """CC43: 09:25 no_usable_gap, then UP at 09:29:10: attempts 2, lead 50 s."""
    conn = make_db(tmp_path)
    p = Providers(quote_fn=lambda at: None if at < et(9, 29)
                  else gap_quote(gap=0.008, at=et(9, 28, 30)))
    r = recorder(conn, p)
    r.run(et(9, 25))
    r.run(et(9, 29, 10))
    row = store.get_row(conn, MON, SYMBOL)
    assert (row["call"], row["attempts"], row["lead_s"]) == ("up", 2, 50.0)

    from tbot.learning.premarket import analyze
    days = trading_days(31)
    for day in days[:30]:
        put_row(conn, day, call="up", move=0.01, attempts=2 if day == days[3] else 1)
    report = analyze(store.rows_for(conn, SYMBOL))
    assert report.process.calls_retried == 2      # the fixture row and day 3
    strata = {(s.name, s.bucket): s for s in report.descriptives.strata}
    assert ("attempt", "retry") in strata and ("attempt", "first_attempt") in strata
    assert strata[("attempt", "retry")].verdict == "insufficient"


# ----------------------------------------------------- replay and the network
NETWORK_MODULES = ("requests", "httpx", "urllib", "urllib3", "http", "socket", "ssl",
                   "aiohttp", "websockets", "websocket", "ftplib", "smtplib", "telnetlib",
                   "xmlrpc", "asyncio", "webull", "tbot.data.http", "tbot.net")


def test_the_recorder_with_no_providers_never_touches_the_network(tmp_path, monkeypatch):
    """CC31, recorder side: with no reader built, `no_usable_gap` / `missed` /
    `expired_unscored`, and not one connection attempt of ANY kind.

    The tripwire records instead of raising: the recorder catches everything a
    cycle throws, so an attempt that only raised would be swallowed and the test
    would pass with the defect in. Name resolution, `create_connection` and
    `connect` are all watched, so an HTTP client that never reaches `connect`
    directly is still seen. And the modules import no network library at all."""
    attempts: list[str] = []

    def watch(name):
        def refuse(*_a, **_k):
            attempts.append(name)
            raise OSError(f"the recorder reached the network via {name}")
        return refuse

    for owner, name in ((socket, "getaddrinfo"), (socket, "create_connection"),
                         (socket, "gethostbyname"), (socket.socket, "connect"),
                         (socket.socket, "connect_ex")):
        monkeypatch.setattr(owner, name, watch(name))
    conn = make_db(tmp_path)
    r = recorder(conn, gap=None, bars=None, clusters=None, news_health=None)
    r.run(et(9, 25))
    r.run(et(9, 30))
    row = store.get_row(conn, MON, SYMBOL)
    assert (row["call"], row["reason"], row["final"]) == ("no_call", "no_usable_gap", 1)
    r.run(et(9, 50))
    r.run(et(16, 1))
    row = store.get_row(conn, MON, SYMBOL)
    assert row["excluded_reason"] == "expired_unscored"
    assert attempts == [], f"the recorder tried to reach the network: {attempts}"


def test_a_premarket_module_imported_a_network_library():
    """The three modules are pure and disk-only: every byte of input arrives through
    a provider the caller built, so the per-host breaker and the timeout live in
    the caller (CLAUDE.md section 6), not here."""
    import ast
    import pathlib

    root = pathlib.Path(pm.__file__).resolve().parents[1]
    for path in (root / "compute" / "premarket.py", root / "storage" / "premarket_call.py",
                 root / "learning" / "premarket.py"):
        found = set()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                found.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module)
        bad = sorted(n for n in found for m in NETWORK_MODULES
                     if n == m or n.startswith(m + "."))
        assert not bad, f"{path.name} imports a network-capable module: {bad}"


def test_the_recorder_never_raises_into_the_cycle(tmp_path):
    conn = make_db(tmp_path)

    def boom(*_a, **_k):
        raise RuntimeError("provider exploded")

    r = recorder(conn, gap=boom, bars=boom, clusters=boom, news_health=boom)
    for minute in (25, 26, 30, 46, 47):
        r.run(et(9, minute))                       # none of these may raise
    assert r.run(dt.datetime(2026, 9, 28, 9, 25)) == ()       # naive: refused, not fatal
    row = store.get_row(conn, MON, SYMBOL)
    assert row["reason"] == "no_usable_gap"
    assert "provider error" in (row["gap_why"] or "")
    assert "RuntimeError" in (row["last_error"] or "")
    assert row["grade_why"] == "bars error: RuntimeError" and row["grade_attempts"] == 1


def test_a_stage_failing_outside_the_providers_raised_into_the_cycle(
        tmp_path, monkeypatch, caplog):
    """`run()` has three catches of its own, apart from the provider ones: the whole
    cycle, the call stage and the grade stage. A failing stage is recorded and the
    loop continues -- and each stage still runs when the other one failed."""
    from tbot.learning import premarket as lp

    def boom(*_a, **_k):
        raise RuntimeError("stage exploded")

    # (1) The outermost catch: even the date of the cycle cannot be read.
    conn = make_db(tmp_path / "a")
    r = recorder(conn, Providers(quote=gap_quote()))
    with monkeypatch.context() as m, caplog.at_level("WARNING"):
        m.setattr(lp, "market_date", boom)
        assert r.run(et(9, 25)) == ()
    assert store.get_row(conn, MON, SYMBOL) is None
    assert "premarket: cycle failed" in caplog.text     # recorded, not swallowed silently
    caplog.clear()

    # (2) The call stage fails; it is recorded, the grade stage still runs, and the
    # morning's `missed` row later carries the error.
    conn = make_db(tmp_path / "b")
    p = Providers(quote=gap_quote(), bars=BarsRead(minute_series(SESSION), SOURCE))
    r = recorder(conn, p)
    r.run(et(9, 25))                         # the call, written normally
    with monkeypatch.context() as m, caplog.at_level("WARNING"):
        m.setattr(pm, "call_window", boom)
        acts = r.run(et(9, 47))              # call stage raises; grade stage must not
    assert acts == ("graded",), "a failing call stage stopped the grade stage"
    assert "premarket: call stage failed" in caplog.text
    caplog.clear()
    assert store.get_row(conn, MON, SYMBOL)["result"] == "right"
    r2 = recorder(make_db(tmp_path / "c"), Providers(quote=gap_quote(day=TUE)))
    with monkeypatch.context() as m:
        m.setattr(pm, "call_window", boom)
        r2.run(et(9, 25, day=TUE))
    r2.run(et(9, 31, day=TUE))
    assert "RuntimeError: stage exploded" in (
        store.get_row(r2._conn, TUE, SYMBOL)["last_error"] or "")

    # (3) The grade stage fails; the call stage's work in the same cycle survives.
    conn = make_db(tmp_path / "d")
    r = recorder(conn, Providers(quote=gap_quote()))
    with monkeypatch.context() as m, caplog.at_level("WARNING"):
        m.setattr(store, "open_rows", boom)
        acts = r.run(et(9, 25))
    assert acts == ("called:up:follow_gap",), "a failing grade stage lost the call"
    assert "premarket: grade stage failed" in caplog.text
    assert store.get_row(conn, MON, SYMBOL)["call"] == "up"


def test_the_recorder_reordered_the_list_it_was_handed(tmp_path):
    """The recorder is read-only over the clusters it is given: the same list
    object, in the same order, with every cluster's id, items and event class
    unchanged -- including after a cycle that failed part-way (section 8.4)."""
    seen = et(6, 0)
    clusters = [
        cluster("b", "Tesla recalls 500,000 vehicles over brake defect", "sec_edgar", seen),
        cluster("a", "Tesla shares jump after record deliveries beat estimates",
                "reuters_business", seen),
        cluster("c", "TSLA to the moon", "stocktwits", seen),
    ]
    before = [(c.cluster_id, list(c.items), c.event_class) for c in clusters]
    handed = clusters
    p = Providers(quote=gap_quote(), clusters=clusters)
    r = recorder(make_db(tmp_path), p)
    r.run(et(9, 25))
    assert p.clusters_list is handed and handed is clusters
    assert [(c.cluster_id, list(c.items), c.event_class) for c in clusters] == before

    failing = _FailingStore(make_db(tmp_path / "b"))
    recorder(failing, Providers(quote=gap_quote(), clusters=clusters)).run(et(9, 25))
    assert [(c.cluster_id, list(c.items), c.event_class) for c in clusters] == before
