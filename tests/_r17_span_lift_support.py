"""Shared fixture of the R17 spanning-lift tests (plan item L1, 7 Dec 2026): a real ``Engine`` driven through ``tick`` on a December morning before a Tesla
earnings report, a ``long_term`` call whose expiry lives through that report, and the helpers that read the report date from the calendar.

The report date is NEVER typed here: it is read from ``tbot.data.events`` at call time, so the January edit (a person replaces the Tesla guess in place)
does not turn these tests red (``tests/test_the_tesla_calendar_past_28_jan_2027.py`` plants that edit and runs every test module that types the date).
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import tests._entry_read_support as sup
from tbot.data import events as ev
from tbot.data.chain import ChainSnapshot
from tbot.market_calendar import ET, is_trading_day
from tbot.risk.order import OrderIntent

RECORD = {"gate": "multi_tf", "passed": True, "note": "a test stand-in for the F2 gate's record"}
"""What ``meta["long_term"]["rule"]`` holds when the F2 gate passed (a dict; the lift reads only that it is a non-empty dict)."""

KEY = "long_term_r17_span_lift"


def report_after(now: dt.datetime) -> ev.ScheduledEvent:
    """The next earnings report on the live calendar after ``now`` (the row the spanning half judges)."""
    rows = [e for e in ev.TSLA_SCHEDULE if e.kind == "earnings" and e.when > now]
    return min(rows, key=lambda e: e.when)


def report_day(now: dt.datetime) -> dt.date:
    return report_after(now).when.astimezone(ET).date()


def spanning_expiry(now: dt.datetime) -> dt.date:
    """A Friday expiry at or after the report day: the contract lives through the report."""
    day = report_day(now)
    while day.weekday() != 4:
        day += dt.timedelta(days=1)
    return day


def short_expiry(now: dt.datetime) -> dt.date:
    """A trading-day expiry two weeks before the report day, so it does not span it and is a normal `long_term` pick."""
    day = report_day(now) - dt.timedelta(days=14)
    while not is_trading_day(day) or day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    return day


def at(year: int, month: int, day: int, hh: int, mm: int = 0) -> dt.datetime:
    return dt.datetime(year, month, day, hh, mm, tzinfo=ET)


def with_record(intent: OrderIntent, record=RECORD) -> OrderIntent:
    """The intent with the F2 gate's record under ``meta["long_term"]["rule"]`` (``None`` removes it)."""
    lt = {k: v for k, v in intent.meta["long_term"].items() if k != "rule"}
    if record is not None:
        lt["rule"] = dict(record)
    return dataclasses.replace(intent, meta={**intent.meta, "long_term": lt})


def candidate(now: dt.datetime, expiry: dt.date, *, record=RECORD, strategy: str | None = None, **qkw) -> OrderIntent:
    """The proposer's own ``long_term`` intent for a call expiring ``expiry``, priced off the chain row, stamped ``now``."""
    base = sup.candidate(expiry=expiry, **qkw)
    base = dataclasses.replace(base, submitted_at=now)
    if strategy is not None:
        base = dataclasses.replace(base, meta={**base.meta, "strategy": strategy})
    return with_record(base, record)


def snapshot(now: dt.datetime, intent: OrderIntent) -> ChainSnapshot:
    return ChainSnapshot(source="webull_chain", snapshot_ts=now, ingest_ts=now, spot=372.80, quotes=[intent.legs[0].quote])


def world(monkeypatch, now: dt.datetime, intent: OrderIntent | None = None, *, cfg_extra=None, reads=None, **kw):
    """A real ``Engine`` whose clock is ``now`` (the shared fixture's module constants are moved to it for the test)."""
    wall = now.astimezone(dt.UTC) + dt.timedelta(seconds=20)
    monkeypatch.setattr(sup, "OPEN", now)
    monkeypatch.setattr(sup, "WALL", wall)
    intent = intent or candidate(now, spanning_expiry(now))
    clock = sup.Clock(wall)
    eng, venue, pf = sup.build(intents=[intent], cfg_extra=cfg_extra, clock=clock, reads=reads, **kw)
    return eng, venue, pf, intent


def r17_verdicts(result) -> list:
    """Every R17 verdict of the cycle's decisions."""
    return [v for d in result.decisions for v in d.verdicts if v.rule == "R17"]


__all__ = ["KEY", "RECORD", "at", "candidate", "r17_verdicts", "report_after", "report_day", "short_expiry", "snapshot",
           "spanning_expiry", "with_record", "world"]
