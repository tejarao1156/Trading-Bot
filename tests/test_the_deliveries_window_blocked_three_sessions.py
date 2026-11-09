"""R17 for a deliveries release is an intraday window; earnings keep theirs.

Rule R17 refused every new position from two days before Tesla's deliveries
release to one day after it: for the 09:01 ET release on Friday 2026-10-02 that
was Wednesday 30 Sep 09:01 to Saturday 3 Oct 09:01, three trading sessions in
which nothing could trade.

The evidence behind R17 (-11% at t = 19.55) is for **earnings**. For deliveries
the code itself says it is a mechanism analogy. And the bot is flat by 15:40
every day, so a Wednesday or Thursday entry cannot be holding on Friday morning
when the number prints.

What was kept, and these tests hold it from both sides:

* a deliveries release refuses a new position only in an intraday window that
  OPENS at the release minute and closes before the opening drive can fire;
* an earnings announcement keeps exactly its window (three days before, one day
  after), and R17's coverage half is untouched;
* macro windows are unchanged.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

import tbot.data.events as events
from tbot.data.events import (
    MACRO_SCHEDULE,
    TSLA_SCHEDULE,
    Timing,
    classify_timing,
    deliveries_coverage,
    earnings_coverage,
    is_in_event_window,
    upcoming_events,
)
from tbot.data.news import EventClass, NewsCluster, NewsItem
from tbot.market_calendar import ET
from tbot.risk.rules import r17_no_premium_across_earnings
from tests.test_risk_rules import ctx, quote, single_leg

DELIVERIES = next(e for e in TSLA_SCHEDULE if e.name == "Q3 2026 deliveries")
EARNINGS = next(e for e in TSLA_SCHEDULE if e.name == "Q3 2026 earnings")
# A week out and short of the 2026-10-21 announcement, so the spanning half of
# R17 (earnings only) has nothing to say about it.
EXPIRY = dt.date(2026, 10, 9)


def _et(month: int, day: int, hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime(2026, month, day, hh, mm, ss, tzinfo=ET)


def _r17(now: dt.datetime):
    intent = single_leg(quote=quote(expiry=EXPIRY), submitted_at=now)
    return r17_no_premium_across_earnings(intent, ctx(now=now, asof=now.date()))


def test_a_deliveries_blackout_blocked_three_sessions_for_a_bot_that_is_flat_every_night():
    """Wednesday and Thursday, before the release, are not refused by R17.

    The old window opened two days before and closed a day after, so Wed 30 Sep
    09:01 through Sat 3 Oct 09:01. A position opened Wednesday is closed by
    15:40 Wednesday and cannot be carried through Friday's release.
    """
    assert DELIVERIES.when == _et(10, 2, 9, 1), "the fixture this test relies on"

    for now in (_et(9, 30, 9, 1), _et(9, 30, 10, 0), _et(9, 30, 15, 0),
                _et(10, 1, 9, 46), _et(10, 1, 11, 0), _et(10, 1, 15, 39),
                # Friday's own 08:30 jobs report has its macro window until
                # 09:00 (unchanged); the minute before the release is clear.
                _et(10, 2, 9, 0, 59)):
        verdict = _r17(now)
        assert verdict.passed, (
            f"R17 refused {now:%a %d %b %H:%M:%S} ET, before the release: "
            f"{verdict.detail}")

    # The release minute itself is still refused, and so is the half hour after
    # it, which is the part of the old window that is about the number printing.
    for now in (_et(10, 2, 9, 1), _et(10, 2, 9, 1, 1), _et(10, 2, 9, 15),
                _et(10, 2, 9, 30)):
        verdict = _r17(now)
        assert not verdict.passed, (
            f"R17 allowed {now:%H:%M:%S} ET inside the release window")
        assert "Q3 2026 deliveries" in verdict.detail

    # It closes before the opening drive can fire (09:46) and before the first
    # entry in practice.
    for now in (_et(10, 2, 9, 31, 1), _et(10, 2, 9, 46), _et(10, 2, 11, 0),
                _et(10, 2, 15, 0), _et(10, 5, 10, 0)):
        assert _r17(now).passed, f"R17 still refused {now:%a %H:%M:%S} ET"


def test_the_deliveries_window_is_intraday_and_opens_at_the_release():
    start, end = DELIVERIES.window()
    assert start == DELIVERIES.when
    assert dt.timedelta(0) < end - start < dt.timedelta(hours=1)
    assert end.astimezone(ET).time() <= dt.time(9, 45), (
        "the window reaches the opening drive's first possible entry")


def test_every_deliveries_entry_in_the_calendar_is_intraday():
    """The Q4 2026 entry and any later one are the same kind of event."""
    entries = [e for e in TSLA_SCHEDULE if e.kind == "deliveries"]
    assert len(entries) >= 2
    for e in entries:
        start, end = e.window()
        assert end - start < dt.timedelta(hours=2), (
            f"{e.name} blacks out {end - start}")


def test_the_earnings_blackout_was_loosened_with_the_deliveries_window(monkeypatch):
    """An entry 3 days before earnings and the day of are still refused; 1 day
    after is still refused; after that allowed.

    The window for earnings is a property of the entry, not of the kind, and
    the day-granularity default must stay where earnings use it.
    """
    start, end = EARNINGS.window()
    assert start == EARNINGS.when - dt.timedelta(days=3)
    assert end == EARNINGS.when + dt.timedelta(days=1)

    # Confirmed, with the next announcement behind it, so the coverage half of
    # R17 answers and this test measures the window alone.
    confirmed = dataclasses.replace(EARNINGS, confirmed=True)
    nxt = next(e for e in TSLA_SCHEDULE if e.name == "Q4 2026 earnings")
    monkeypatch.setattr(events, "TSLA_SCHEDULE", [
        e for e in TSLA_SCHEDULE if e.kind == "deliveries"] + [confirmed, nxt])

    full = {**ctx().config, "earnings_blackout_mode": "full"}      # the window as it stood

    def r17(now):
        # Expires the next day: only the window decides, not the spanning half.
        intent = single_leg(quote=quote(expiry=now.date() + dt.timedelta(days=1)),
                            submitted_at=now)
        return r17_no_premium_across_earnings(
            intent, ctx(now=now, asof=now.date(), config=full))

    refused = (_et(10, 18, 16, 6),    # three days before, just inside
               _et(10, 19, 10, 0), _et(10, 20, 10, 0),
               _et(10, 21, 10, 0),    # the day of
               _et(10, 21, 16, 5),
               _et(10, 22, 10, 0),    # one day after
               _et(10, 22, 16, 4))
    for now in refused:
        verdict = r17(now)
        assert not verdict.passed, f"R17 allowed {now:%a %d %b %H:%M} ET"
        assert "Q3 2026 earnings" in verdict.detail

    for now in (_et(10, 16, 10, 0), _et(10, 18, 16, 4), _et(10, 22, 16, 6),
                _et(10, 23, 10, 0)):
        verdict = r17(now)
        assert verdict.passed, (
            f"R17 refused {now:%a %d %b %H:%M} ET: {verdict.detail}")


def test_earnings_entries_all_keep_the_day_window():
    for e in (x for x in TSLA_SCHEDULE if x.kind == "earnings"):
        assert e.blackout_before is None and e.blackout_after is None
        assert e.window() == (e.when - dt.timedelta(days=3),
                              e.when + dt.timedelta(days=1)), e.name


def test_the_macro_windows_are_unchanged():
    """FOMC 13:30-15:30 around a 14:00 statement, BLS 08:00-09:00 around 08:30."""
    fomc = next(e for e in MACRO_SCHEDULE if e.name == "FOMC statement Oct 28")
    assert fomc.window() == (_et(10, 28, 13, 30), _et(10, 28, 15, 30))
    cpi = next(e for e in MACRO_SCHEDULE if e.name == "CPI Oct")
    assert cpi.window() == (_et(10, 14, 8, 0), _et(10, 14, 9, 0))


def test_the_calendar_alarms_for_deliveries_are_unchanged():
    """Coverage reads the release time, never the window, so narrowing the
    window leaves the alarm for a calendar that runs out exactly where it was."""
    before = deliveries_coverage(_et(10, 1, 11, 0), quiet=True)
    assert before.event is not None and before.event.name == "Q3 2026 deliveries"
    after_q4 = deliveries_coverage(dt.datetime(2027, 1, 3, 10, 0, tzinfo=ET),
                                   quiet=True)
    assert after_q4.event is None and after_q4.gap
    assert earnings_coverage(_et(10, 1, 11, 0), quiet=True).event is not None
    # The "Known ahead" panel lists releases by their own time.
    assert DELIVERIES in upcoming_events(_et(10, 1, 11, 0), days=5)


def test_the_news_timing_classifier_reads_the_narrower_window_consistently():
    """`classify_timing` and R17 share `window()`, so a story is coloured as
    scheduled exactly while the window that would refuse the trade is open --
    and not on the Wednesday that is no longer refused."""
    def cluster(at):
        item = NewsItem(news_id="n1", source="x", title="Tesla shares move",
                        published_ts=at, ts_kind="published",
                        origin_domain="example.com", url="https://example.com/a")
        return NewsCluster(cluster_id="c1", items=[item],
                           event_class=EventClass.UNCLASSIFIED)

    inside = _et(10, 2, 9, 5)
    wed = _et(9, 30, 11, 0)
    assert is_in_event_window(inside) is DELIVERIES
    assert classify_timing(cluster(inside), now=inside) is Timing.SCHEDULED
    assert is_in_event_window(wed) is None
    assert classify_timing(cluster(wed), now=wed) is Timing.UNKNOWN


def test_the_dashboard_blackout_banner_agrees_with_the_gate():
    """`/api/news` serves `event_window` from `is_in_event_window`; on a day R17
    no longer refuses, the banner must not claim a blackout."""
    for now in (_et(9, 30, 11, 0), _et(10, 1, 11, 0)):
        assert is_in_event_window(now) is None
        assert _r17(now).passed


# ----------------------------------------------------------------- the rollback
# The change is the DEFAULT (the operator approved it), so requirement zero is
# met by a switch that restores today's window, not by shipping it off.
SWITCH = "deliveries_blackout_intraday"


def _r17_with(now: dt.datetime, **config):
    # `full`: these tests are about the DELIVERIES switch and the unchanged EARNINGS window. The
    # paper default is now `same_day` (R17-SAME-DAY, 19 Oct 2026), which opens the earnings
    # window to a position the flatten closes the same day; tests/test_r17_same_day.py holds it.
    cfg = {**ctx().config, "earnings_blackout_mode": "full", **config}
    intent = single_leg(quote=quote(expiry=EXPIRY), submitted_at=now)
    return r17_no_premium_across_earnings(
        intent, ctx(now=now, asof=now.date(), config=cfg))


def test_the_deliveries_rollback_switch_was_declared_and_reached_nothing():
    """A key in DEFAULTS that no gate reads is a promise not kept.

    Flip it and R17 must change, in both directions, at the exact edges of the
    OLD window (two days before the release, one day after) -- so "restores
    today's behaviour" is proven against the number, not against the code that
    computes it.
    """
    from tbot.config import DEFAULTS

    assert DEFAULTS[SWITCH] is True, "the operator-approved behaviour is the default"

    old_start = DELIVERIES.when - dt.timedelta(days=2)     # Wed 30 Sep 09:01
    old_end = DELIVERIES.when + dt.timedelta(days=1)       # Sat  3 Oct 09:01
    old_only = (old_start, _et(9, 30, 15, 0), _et(10, 1, 11, 0),
                _et(10, 2, 7, 30), old_end)
    outside_old = (old_start - dt.timedelta(seconds=1),
                   old_end + dt.timedelta(seconds=1), _et(10, 5, 10, 0))

    for now in old_only:
        off = _r17_with(now, **{SWITCH: False})
        assert not off.passed, f"switch off: R17 allowed {now:%a %d %b %H:%M:%S}"
        assert "Q3 2026 deliveries" in off.detail
        # Flipped back: the intraday window again, so these pass.
        assert _r17_with(now, **{SWITCH: True}).passed, now
    for now in outside_old:
        assert _r17_with(now, **{SWITCH: False}).passed, now

    # The release half hour is refused either way.
    for flag in (True, False):
        assert not _r17_with(_et(10, 2, 9, 15), **{SWITCH: flag}).passed
    assert _r17_with(_et(10, 2, 9, 31, 1), **{SWITCH: True}).passed
    assert not _r17_with(_et(10, 2, 9, 31, 1), **{SWITCH: False}).passed

    # A config that does not carry the key behaves as the default does.
    bare = {k: v for k, v in ctx().config.items() if k != SWITCH}
    now = _et(10, 1, 11, 0)
    intent = single_leg(quote=quote(expiry=EXPIRY), submitted_at=now)
    assert r17_no_premium_across_earnings(
        intent, ctx(now=now, asof=now.date(), config=bare)).passed


def test_the_rollback_switch_leaves_earnings_and_macro_alone():
    fomc = next(e for e in MACRO_SCHEDULE if e.name == "FOMC statement Oct 28")
    for flag in (True, False):
        for now in (_et(10, 18, 16, 6), _et(10, 21, 10, 0), _et(10, 22, 10, 0)):
            assert not _r17_with(now, **{SWITCH: flag}).passed, (flag, now)
        assert _r17_with(_et(10, 14, 12, 0), **{SWITCH: flag}).passed
        assert not _r17_with(fomc.when, **{SWITCH: flag}).passed


def test_the_switch_reaches_the_service_through_the_real_config_path():
    """Env, the settings-table validator and the overlay: a brand-new key has
    no stale row, so the default arrives; a row that says False is accepted and
    wins (that is the rollback a human performs)."""
    from tbot.config import load_config
    from tbot.storage.config_sync import apply_overlay
    from tbot.storage.config_table import validate_overlay

    cfg = load_config(env={})
    assert cfg[SWITCH] is True
    assert load_config(
        env={"TBOT_DELIVERIES_BLACKOUT_INTRADAY": "false"})[SWITCH] is False

    accepted, complaints = validate_overlay({SWITCH: False}, cfg)
    assert accepted == {SWITCH: False}, complaints
    merged = apply_overlay(cfg, accepted, env={})
    assert merged[SWITCH] is False
    assert not _r17_with(_et(10, 1, 11, 0), **{SWITCH: merged[SWITCH]}).passed


def test_a_caller_with_the_config_in_hand_cannot_disagree_with_the_gate():
    """`is_in_event_window` and `classify_timing` take the switch."""
    wed = _et(9, 30, 11, 0)
    assert is_in_event_window(wed) is None
    assert is_in_event_window(wed, deliveries_intraday=False).name == DELIVERIES.name
    assert is_in_event_window(_et(10, 3, 9, 1), deliveries_intraday=False).name == DELIVERIES.name
    assert is_in_event_window(_et(10, 3, 9, 2), deliveries_intraday=False) is None

    item = NewsItem(news_id="n1", source="x", title="Tesla shares move",
                    published_ts=wed, ts_kind="published",
                    origin_domain="example.com", url="https://example.com/a")
    cluster = NewsCluster(cluster_id="c1", items=[item],
                          event_class=EventClass.UNCLASSIFIED)
    assert classify_timing(cluster, now=wed) is Timing.UNKNOWN
    assert classify_timing(cluster, now=wed,
                           deliveries_intraday=False) is Timing.SCHEDULED
