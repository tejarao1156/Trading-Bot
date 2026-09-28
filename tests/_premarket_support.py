"""Shared builders for the pre-market predictor's tests (build group PM-A).

Nothing here is a fixture of live data: every quote, bar and cluster is built to
put ONE named counter-case from ``docs/audit/DESIGN-premarket-predictor-
2026-09-28.md`` section 12 in front of the code. The one thing that is real is
``NewsCluster`` and ``NewsItem`` -- the recorder converts real clusters, so the
tests hand it real ones.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from tbot.compute import premarket as pm
from tbot.compute.premarket import BarsRead, GapQuote, NewsFeedState  # noqa: F401
from tbot.data.bars import Bar, BarSeries
from tbot.data.news import NewsCluster, NewsItem, classify
from tbot.learning.premarket import PremarketRecorder
from tbot.market_calendar import ET, Session, session_for
from tbot.storage import premarket_call as store
from tbot.storage.db import connect, migrate

MON = dt.date(2026, 9, 28)              # a Monday; 09:30 ET is 13:30Z (EDT)
SESSION = session_for(MON)
SYMBOL = "TSLA"
SOURCE = "webull_bars_1m"


def et(hh: int, mm: int, ss: int = 0, day: dt.date = MON) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=ET)


def make_db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    return conn


# --------------------------------------------------------------------- gap
def gap_quote(*, gap: float = 0.008, at: dt.datetime | None = None,
              prior: float = 372.11, day: dt.date = MON) -> GapQuote:
    """A usable pre-market quote: 09:24 ET print, ``gap`` above the prior close."""
    return GapQuote(price=round(prior * (1 + gap), 4),
                    price_at=at if at is not None else et(9, 24, day=day),
                    price_source=pm.GAP_SOURCE, prior_close=prior,
                    prior_close_source=pm.GAP_SOURCE)


def healthy_feeds(at: dt.datetime) -> list[NewsFeedState]:
    return [NewsFeedState("reuters_business", False, at - dt.timedelta(minutes=5)),
            NewsFeedState("stocktwits", True, at - dt.timedelta(minutes=1))]


def cluster(cid: str, title: str, source: str, first_seen: dt.datetime) -> NewsCluster:
    item = NewsItem(f"n-{cid}", source, title, first_seen)
    return NewsCluster(cid, [item], classify(title, is_filing=source == "sec_edgar"))


class Providers:
    """Counting providers, so a test can say how many requests a cycle made."""

    def __init__(self, *, quote=None, quote_fn: Callable | None = None,
                 clusters=(), feeds_fn: Callable | None = None, bars=None,
                 bars_fn: Callable | None = None):
        self.quote = quote
        self.quote_fn = quote_fn
        self.clusters_list = clusters if isinstance(clusters, list) else list(clusters)
        self.feeds_fn = feeds_fn or healthy_feeds_now
        self.bars = bars
        self.bars_fn = bars_fn
        self.gap_calls = 0
        self.bars_calls = 0
        self.clock: dt.datetime | None = None

    def gap(self, at):
        self.gap_calls += 1
        self.clock = at
        if self.quote_fn is not None:
            return self.quote_fn(at)
        return self.quote

    def bars_provider(self, session, at):
        self.bars_calls += 1
        if self.bars_fn is not None:
            return self.bars_fn(session, at)
        return self.bars

    def clusters(self):
        return self.clusters_list

    def news_health(self):
        return self.feeds_fn(self.clock or et(9, 25))


def healthy_feeds_now(at):
    return healthy_feeds(at)


def recorder(conn, providers: Providers | None = None, **kw) -> PremarketRecorder:
    p = providers or Providers()
    return PremarketRecorder(
        conn, symbol=SYMBOL, gap=kw.pop("gap", p.gap),
        bars=kw.pop("bars", p.bars_provider), clusters=kw.pop("clusters", p.clusters),
        news_health=kw.pop("news_health", p.news_health), **kw)


# -------------------------------------------------------------------- bars
def minute_series(session: Session, *, open_: float = 380.0, end_close: float = 381.0,
                  first_close: float | None = None, upto: int = 45,
                  skip: tuple[int, ...] = (), symbol: str = SYMBOL) -> BarSeries:
    """1-minute bars from the open. Minute 0 opens at ``open_``, minute 14 closes
    at ``end_close``, the rest is flat at ``open_``; ``skip`` drops minutes."""
    bars = []
    for minute in range(upto):
        if minute in skip:
            continue
        close = end_close if minute == 14 else (
            first_close if minute == 0 and first_close is not None else open_)
        bars.append(Bar(ts=session.open + dt.timedelta(minutes=minute),
                        open=open_, high=max(open_, close), low=min(open_, close),
                        close=close, volume=1000.0))
    return BarSeries(symbol, "1m", bars)


# ----------------------------------------------------------------- the rows
def trading_days(n: int, *, start: dt.date = dt.date(2026, 6, 1)) -> list[dt.date]:
    days, d = [], start
    while len(days) < n:
        if session_for(d) is not None:
            days.append(d)
        d += dt.timedelta(days=1)
    return days


def put_row(conn, day: dt.date, *, call: str = "up", move: float | None = 0.01,
            reason: str | None = None, final: bool = True, graded: bool = True,
            attempts: int = 1, rule_version: str = pm.RULE_VERSION,
            fields: dict | None = None, excluded: str | None = None,
            open_price: float = 380.0, lead_s: float = 300.0,
            gap_why: str | None = None) -> None:
    """A row as the real writers would leave it (write_call then write_grade)."""
    session = session_for(day)
    assert session is not None
    is_call = call in ("up", "down")
    base = {"call": call,
            "reason": reason or ("follow_gap" if is_call else "small_gap"),
            "gap": 0.008 if call != "no_call" else 0.001, "gap_usable": 1,
            "gap_why": gap_why, "news_ok": 1, "news_net": 0.0,
            "news_up": 0, "news_down": 0, "news_unclear": 0,
            "social_up": 0, "social_down": 0, "social_unclear": 0,
            "social_up_conf": 0.0, "social_down_conf": 0.0, "social_unclear_conf": 0.0,
            "gex_usable": 0, "gex_why": "gex_none", "events_json": "[]"}
    base.update(fields or {})
    called_at = session.open - dt.timedelta(seconds=lead_s)
    store.write_call(conn, market_date=day, symbol=SYMBOL, rule_version=rule_version,
                     params_json="{}", session_open=session.open,
                     session_close=session.close, called_at=called_at,
                     lead_s=lead_s, final=final, fields=base)
    for _ in range(attempts - 1):
        conn.execute("UPDATE premarket_call SET attempts = attempts + 1 "
                     "WHERE market_date = ? AND symbol = ?", (day.isoformat(), SYMBOL))
    if not final:
        return
    if excluded is not None:
        store.write_exclusion(conn, market_date=day, symbol=SYMBOL,
                              at=session.close + dt.timedelta(minutes=1),
                              reason=excluded)
        return
    if graded and move is not None:
        cost = pm.cost_fraction(open_price)
        outcome = pm.classify_move(move, cost)
        store.write_grade(
            conn, market_date=day, symbol=SYMBOL,
            at=session.open + dt.timedelta(minutes=16),
            fields={"outcome_source": SOURCE, "open_price": open_price,
                    "first_close": open_price, "end_price": open_price * (1 + move),
                    "move": move, "move_tradeable": move, "cost_frac": cost,
                    "outcome": outcome, "result": pm.result_for(call, outcome)})


def put_gex(conn, *, snapshot_ts: dt.datetime, source: str, recorded_at: dt.datetime,
            zero_gamma: float = 361.33, oi_asof: str = "2026-09-24") -> None:
    key = f"{source}@{snapshot_ts.isoformat()}"
    conn.execute(
        "INSERT OR REPLACE INTO chain_summary (snapshot_key, snapshot_ts, source, "
        "contracts_seen, contracts_usable, data_age_s, recorded_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (key, snapshot_ts.isoformat(), source, 10, 10, 0, recorded_at.isoformat()))
    conn.execute(
        "INSERT OR REPLACE INTO gex_levels (snapshot_key, snapshot_ts, total_gex, "
        "zero_gamma_level, call_wall, put_wall, source, oi_asof, recorded_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (key, snapshot_ts.isoformat(), 1.0e9, zero_gamma, 377.5, 350.0, source,
         oi_asof, recorded_at.isoformat()))
