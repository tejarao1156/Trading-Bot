"""Supplementary coverage for research/controlled_replay/inputs.py (§8, G1)
beyond the named point-in-time tests: basic correctness for the remaining
pieces of §3.1-§3.10 (the cycle clock, the log parser, the health timeline,
rebuilding bars from logged quotes, and the parts of the book/news/config
builders not already exercised by a named mistake test). Fixtures are small
and built inline, same as the named tests.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from research.controlled_replay import inputs as m

ET = ZoneInfo("America/New_York")


def _at(hour: int, minute: int, second: int = 0, day: int = 18) -> dt.datetime:
    return dt.datetime(2026, 9, day, hour, minute, second, tzinfo=ET)


# ---------------------------------------------------------------------------
# §3.1 cycle clock
# ---------------------------------------------------------------------------


def test_merge_cycle_stamps_absorbs_a_close_log_stamp_into_the_micro_stamp():
    micro = [_at(10, 0, 0, day=18).replace(microsecond=123456)]
    log = [_at(10, 0, 0)]  # within 1s tolerance of the micro stamp above
    merged = m.merge_cycle_stamps(micro, log)
    assert merged == micro


def test_merge_cycle_stamps_keeps_a_log_stamp_with_no_nearby_micro_stamp():
    micro = [_at(10, 0, 0)]
    log = [_at(10, 5, 0)]
    merged = m.merge_cycle_stamps(micro, log)
    assert merged == sorted([*micro, *log])


def test_merge_cycle_stamps_rejects_a_naive_datetime():
    with pytest.raises(ValueError):
        m.merge_cycle_stamps([dt.datetime(2026, 9, 18, 10, 0, 0)])


# ---------------------------------------------------------------------------
# §3.2 book: required fields and no-visible-source cases
# ---------------------------------------------------------------------------


def test_serve_book_at_skips_a_key_missing_a_required_field():
    incomplete = m.BookRow(
        key="k1",
        source="cboe_delayed",
        ingest_ts=_at(10, 0, 0),
        data_age_s=900.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 45, 0),
        fields={"spot": 370.0},  # no "bid"
    )
    outcome = m.serve_book_at([incomplete], _at(10, 5, 0), required_fields=("spot", "bid"))
    assert outcome.served is None
    assert outcome.reason == "no_single_source_key_visible"


def test_serve_book_at_reports_no_visible_key_on_an_empty_book():
    outcome = m.serve_book_at([], _at(10, 5, 0))
    assert outcome.served is None
    assert outcome.reason == "no_visible_key"


def test_session_solved_rate_is_the_median_not_the_mean():
    rows = [
        m.BookRow(
            key=f"k{i}",
            source="cboe_delayed",
            ingest_ts=_at(9, i, 0),
            data_age_s=900.0,
            assumed_delay_s=900.0,
            snapshot_ts=_at(9, i, 0),
            fields={"solved_rate": rate},
        )
        for i, rate in enumerate([0.03, 0.031, 0.20])  # one wide outlier
    ]
    assert m.session_solved_rate(rows) == 0.031


def test_session_solved_rate_is_none_when_no_row_has_one():
    rows = [
        m.BookRow(
            key="k1",
            source="cboe_delayed",
            ingest_ts=_at(9, 0, 0),
            data_age_s=900.0,
            assumed_delay_s=900.0,
            snapshot_ts=_at(9, 0, 0),
            fields={},
        )
    ]
    assert m.session_solved_rate(rows) is None


# ---------------------------------------------------------------------------
# §3.3 rebuilding bars from logged quotes
# ---------------------------------------------------------------------------


def test_rebuild_bars_from_logged_quotes_buckets_into_five_minute_bars():
    session_open = _at(9, 30, 0)
    ticks = [
        (_at(9, 30, 5), 370.0),
        (_at(9, 31, 5), 370.5),
        (_at(9, 34, 55), 369.8),
        (_at(9, 35, 5), 371.0),
        (_at(9, 39, 55), 371.2),
    ]
    bars = m.rebuild_bars_from_logged_quotes(ticks, session_open=session_open)
    assert len(bars) == 2
    first, second = bars
    assert first.start == session_open
    assert first.end == _at(9, 35, 0)
    assert first.open == 370.0
    assert first.close == 369.8
    assert first.high == 370.5
    assert first.low == 369.8
    assert second.start == _at(9, 35, 0)
    assert second.end == _at(9, 40, 0)


def test_rebuild_bars_from_logged_quotes_ignores_ticks_before_the_open():
    session_open = _at(9, 30, 0)
    ticks = [(_at(9, 29, 0), 999.0), (_at(9, 30, 5), 370.0)]
    bars = m.rebuild_bars_from_logged_quotes(ticks, session_open=session_open)
    assert len(bars) == 1
    assert bars[0].open == 370.0


# ---------------------------------------------------------------------------
# §3.5 news window
# ---------------------------------------------------------------------------


def test_serve_news_at_drops_items_outside_the_publish_window():
    stale_publish = m.NewsItem(
        item_id="n-old", recorded_at=_at(9, 0, 0), published_ts=_at(5, 0, 0)
    )
    served = m.serve_news_at(
        [stale_publish], _at(9, 1, 0), cycle_seconds=60.0, news_window_s=10_800.0
    )
    assert served == []


# ---------------------------------------------------------------------------
# §3.6 health timeline
# ---------------------------------------------------------------------------


def test_build_health_timeline_replays_recorded_events_when_present():
    events = [
        m.HealthEvent(source="cboe_delayed", at=_at(10, 0, 0), kind="success"),
        m.HealthEvent(source="cboe_delayed", at=_at(9, 0, 0), kind="failure"),
    ]
    timeline = m.build_health_timeline(recorded_events=events, session_has_recorded_health=True)
    assert [e.at for e in timeline] == [_at(9, 0, 0), _at(10, 0, 0)]


def test_build_health_timeline_assumes_success_at_cadence_when_unrecorded():
    timeline = m.build_health_timeline(
        session_has_recorded_health=False,
        assumed_cadence_s=1800.0,
        session_start=_at(9, 30, 0),
        session_end=_at(10, 30, 0),
    )
    assert [e.at for e in timeline] == [_at(9, 30, 0), _at(10, 0, 0), _at(10, 30, 0)]
    assert all(e.kind == "success" for e in timeline)


def test_build_health_timeline_requires_the_assumption_parameters():
    with pytest.raises(ValueError):
        m.build_health_timeline(session_has_recorded_health=False)


# ---------------------------------------------------------------------------
# log parser
# ---------------------------------------------------------------------------


def test_assign_log_dates_applies_rollover_to_undated_lines():
    lines = ["23:58:00 boot", "00:05:00 level=L4 news 1/1 chain 640 cand 3"]
    dated = m.assign_log_dates(
        lines,
        session_date=dt.date(2026, 9, 19),
        tz=ET,
        rollover_time=dt.time(18, 21, 0),
    )
    # 23:58 is at/after the 18:21 rollover boundary -> dated the day BEFORE
    assert dated[0].at == _at(23, 58, 0, day=18)
    # 00:05 is before the rollover boundary -> dated session_date itself
    assert dated[1].at == dt.datetime(2026, 9, 19, 0, 5, 0, tzinfo=ET)


def test_assign_log_dates_leaves_an_unrecognisable_line_unresolved():
    dated = m.assign_log_dates(
        ["no timestamp here"], session_date=dt.date(2026, 9, 19), tz=ET
    )
    assert dated[0].at is None


def test_parse_summary_line_reads_level_news_chain_and_cand():
    line = m.LogLine(at=_at(10, 0, 0), raw="10:00:00 level=L4 news 3/5 chain 640 cand 12 ORDERS: 1")
    reading = m.parse_summary_line(line)
    assert reading == m.SummaryReading(
        at=_at(10, 0, 0), level="L4", news_seen=3, news_total=5, chain=640, cand=12, has_orders=True
    )


def test_parse_summary_line_without_orders_section():
    line = m.LogLine(at=_at(10, 0, 0), raw="10:00:00 level=L2 news 0/0 chain 0 cand 0")
    reading = m.parse_summary_line(line)
    assert reading is not None
    assert reading.has_orders is False


def test_parse_spot_line_reads_stockanalysis_price():
    line = m.LogLine(
        at=_at(10, 0, 0), raw="10:00:00 spot: stockanalysis $370.12, pyth $370.08 +/-$0.02"
    )
    reading = m.parse_spot_line(line)
    assert reading == m.SpotReading(at=_at(10, 0, 0), price=370.12, source="stockanalysis")


def test_parse_drive_line_reads_a_negative_percentage():
    line = m.LogLine(at=_at(10, 0, 0), raw="10:00:00 opening drive -0.35% from the open")
    reading = m.parse_drive_line(line)
    assert reading == m.DriveReading(at=_at(10, 0, 0), pct_from_open=-0.35)


def test_parse_ingest_duration_line_reads_seconds():
    line = m.LogLine(at=_at(10, 0, 0), raw="10:00:00 INGEST_SLOW: the chain took 21.3s")
    duration = m.parse_ingest_duration_line(line)
    assert duration == m.IngestDuration(at=_at(10, 0, 0), seconds=21.3)


def test_parse_helpers_return_none_for_an_unresolved_line():
    unresolved = m.LogLine(at=None, raw="level=L4 news 3/5 chain 640 cand 12")
    assert m.parse_summary_line(unresolved) is None
    assert m.parse_spot_line(unresolved) is None
    assert m.parse_drive_line(unresolved) is None
    assert m.parse_ingest_duration_line(unresolved) is None


# ---------------------------------------------------------------------------
# §3.9 operator config: unknown settings and force-off
# ---------------------------------------------------------------------------


def test_build_operator_config_marks_a_later_settings_row_unknown():
    settings = [m.SettingsRow(key="max_positions", value=6, updated_at=_at(10, 0, 0))]
    cfg = m.build_operator_config(
        tbot_key_changes=[], settings_rows=settings, session_start=_at(9, 30, 0)
    )
    assert "max_positions" not in cfg.settings
    assert cfg.unknown_settings == ("max_positions",)


def test_build_operator_config_forces_venue_switches_off_regardless_of_live_value():
    changes = [m.ConfigChange(key="TBOT_ALLOW_WEBULL", value="1", effective_at=_at(9, 0, 0))]
    cfg = m.build_operator_config(
        tbot_key_changes=changes, settings_rows=[], session_start=_at(9, 30, 0)
    )
    assert cfg.env["TBOT_ALLOW_WEBULL"] == "0"
