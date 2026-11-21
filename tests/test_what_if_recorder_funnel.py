"""S-C2 (gap hunt G11, 20 Nov 2026): the drive's what-if recorder wrote 14 rows on 339 cycles where the drive fired
and was refused at the confidence gate, and nothing said why: not the ledger, not a counter, not the log. The
recorder keeps a per-cycle funnel now: a FIRE seen, a ROW written, and the reason when no row was written. One INFO
line per cycle with a fire and no row names the reason; the end-of-day review counts "cycles with a fire and no row"
from the ledger and reads the reasons from those lines.

The recorder's staging half lives in ``app._stage_confidence_refusal`` (hunk H4 of ``INTEGRATOR-HUNKS.md``); its
test, ``tests/test_what_if_funnel_app_wiring.py``, is RED in this worktree until the integrator applies H4."""
from __future__ import annotations

import datetime as dt
import logging
from types import SimpleNamespace

import pytest

from tbot.data.chain import OptionQuote
from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate

AT = dt.datetime(2026, 11, 20, 10, 0, tzinfo=ET)
ENABLED = shadow_loop.CONFIDENCE_REFUSAL_ENABLED_KEY
CEILING = shadow_loop.CONFIDENCE_REFUSAL_DAILY_CEILING_KEY


def _batch(i: int):
    quote = OptionQuote(
        occ_symbol=f"TSLA261218P00{300000 + 1000 * i:06d}", root="TSLA", expiry=dt.date(2026, 12, 18), right="P",
        strike=300.0 + i, bid=1.0, ask=1.1, bid_size=10.0, ask_size=10.0, last=1.05, volume=321.0,
        open_interest=4567.0, iv=0.5, delta=-0.4, gamma=0.02, theta=-0.05, vega=0.1)
    return shadow_loop.stage_confidence_refusal(
        quote, price_of=lambda q: SimpleNamespace(price=1.05), cycle_at=AT + dt.timedelta(minutes=i),
        confidence=0.19, act_threshold=0.33, earned_reason="unproven", drive_meta={}, spot=345.0, spot_source="t")


@pytest.fixture()
def conn(tmp_path):
    db = connect(tmp_path / "tbot.sqlite3")
    migrate(db)
    yield db
    db.close()


def _at(i: int) -> dt.datetime:
    return AT + dt.timedelta(minutes=i)


def test_a_what_if_recorder_wrote_nothing_and_said_nothing(conn, caplog):
    stats = shadow_loop.ConfidenceRefusalStats()
    config = {ENABLED: True, CEILING: 1}
    with caplog.at_level(logging.INFO, logger=shadow_loop.log.name):
        # cycle 0: fire, staged, written
        stats.note_fire(_at(0))
        assert shadow_loop.record_confidence_refusal(conn, _batch(0), config=config, stats=stats) == 1
        # cycle 1: fire, staged, but the day's ceiling (1) is spent: no row
        stats.note_fire(_at(1))
        assert shadow_loop.record_confidence_refusal(conn, _batch(1), config=config, stats=stats) == 0
        # cycle 2: fire, the stage found no contract: no row, and the stage said why
        stats.note_fire(_at(2))
        stats.note_no_row(_at(2), shadow_loop.WHATIF_NO_CONTRACT)
        # cycle 3: fire, nothing noted by anyone: the next fire settles it as "the recorder did not run"
        stats.note_fire(_at(3))
        stats.note_fire(_at(4))
        stats.note_no_row(_at(4), shadow_loop.WHATIF_NOT_PRICED)
    assert stats.fires_seen == 5 and stats.rows_written == 1
    assert stats.no_row == {shadow_loop.WHATIF_OVER_CEILING: 1, shadow_loop.WHATIF_NO_CONTRACT: 1,
                            shadow_loop.WHATIF_RECORDER_DID_NOT_RUN: 1, shadow_loop.WHATIF_NOT_PRICED: 1}
    assert stats.fires_seen == stats.rows_written + sum(stats.no_row.values()), "every fire has one outcome"
    # one INFO line per cycle with a fire and no row, in the producing code's own format
    lines = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    parsed = [p for p in map(shadow_loop.parse_no_row_line, lines) if p is not None]
    assert [(p.at, p.reason) for p in parsed] == [
        (_at(1), shadow_loop.WHATIF_OVER_CEILING), (_at(2), shadow_loop.WHATIF_NO_CONTRACT),
        (_at(3), shadow_loop.WHATIF_RECORDER_DID_NOT_RUN), (_at(4), shadow_loop.WHATIF_NOT_PRICED)]
    assert parsed[0].fires_today == 2 and parsed[0].rows_today == 1


def test_the_recorder_funnel_names_every_way_a_staged_cycle_wrote_no_row(conn):
    stats = shadow_loop.ConfidenceRefusalStats()
    stats.note_fire(_at(0))
    assert shadow_loop.record_confidence_refusal(conn, _batch(0), config={ENABLED: False}, stats=stats) == 0
    stats.note_fire(_at(1))
    assert shadow_loop.record_confidence_refusal(conn, _batch(1), config={ENABLED: True, CEILING: 0}, stats=stats) == 0
    stats.note_fire(_at(2))
    assert shadow_loop.record_confidence_refusal(conn, _batch(2), config={ENABLED: True, CEILING: 5}, stats=stats) == 1
    # the same (cycle, contract) written again is an update of the same row, not a second one
    stats.note_fire(_at(2))
    assert shadow_loop.record_confidence_refusal(conn, _batch(2), config={ENABLED: True, CEILING: 5}, stats=stats) == 1
    # a ledger that cannot be read: the failure is the reason
    stats.note_fire(_at(3))
    conn.execute("DROP TABLE shadow_prediction")
    assert shadow_loop.record_confidence_refusal(conn, _batch(3), config={ENABLED: True, CEILING: 5}, stats=stats) == 0
    assert stats.no_row[shadow_loop.WHATIF_SWITCH_OFF] == 1
    assert stats.no_row[shadow_loop.WHATIF_CEILING_ZERO] == 1
    assert sum(v for k, v in stats.no_row.items() if k.startswith(shadow_loop.WHATIF_RECORDER_FAILED)) == 1
    assert stats.rows_written == 2


def test_the_funnel_counts_a_day_apart_from_the_next(conn):
    stats = shadow_loop.ConfidenceRefusalStats()
    stats.note_fire(_at(0))
    stats.note_no_row(_at(0), shadow_loop.WHATIF_NO_CONTRACT)
    next_day = AT + dt.timedelta(days=1)
    stats.note_fire(next_day)
    assert (stats.fires_today(AT.date()), stats.fires_today(next_day.date())) == (1, 1)
    stats.note_no_row(next_day, shadow_loop.WHATIF_NO_CONTRACT)
    assert stats.no_row == {shadow_loop.WHATIF_NO_CONTRACT: 2}
    assert [stats.fires_today(AT.date()), stats.fires_today(next_day.date())] == [1, 1]


def test_a_naive_clock_was_guessed_into_the_funnel():
    stats = shadow_loop.ConfidenceRefusalStats()
    stats.note_fire(dt.datetime(2026, 11, 20, 10, 0))            # naive: refused, counted, not guessed
    assert stats.fires_seen == 0 and stats.naive_clock == 1


def test_the_no_row_line_roundtrips_and_other_lines_do_not_parse():
    line = shadow_loop.format_no_row_line(_at(7), shadow_loop.WHATIF_NO_CONTRACT, fires_today=9, rows_today=3)
    parsed = shadow_loop.parse_no_row_line(line)
    assert parsed is not None
    assert (parsed.at, parsed.reason, parsed.fires_today, parsed.rows_today) == (
        _at(7), shadow_loop.WHATIF_NO_CONTRACT, 9, 3)
    prefixed = "2026-11-20 10:07:05 ET INFO " + line                # the way the bot's log stamps it
    assert shadow_loop.parse_no_row_line(prefixed) == parsed
    assert shadow_loop.parse_no_row_line("2026-11-20 10:07:05 ET INFO webull_chain: hot 3/3") is None
    assert shadow_loop.parse_no_row_line("") is None


def test_the_note_helpers_never_raise_on_a_state_with_no_slot():
    class NoSlots:
        __slots__ = ()
    shadow_loop.note_confidence_fire(NoSlots(), at=AT)
    shadow_loop.note_confidence_no_row(NoSlots(), at=AT, reason=shadow_loop.WHATIF_NO_CONTRACT)
    shadow_loop.note_confidence_fire(None, at=AT)
    state = SimpleNamespace(confidence_refused_stats=None)
    shadow_loop.note_confidence_fire(state, at=AT)
    shadow_loop.note_confidence_no_row(state, at=AT, reason=shadow_loop.WHATIF_NO_CONTRACT)
    assert state.confidence_refused_stats.no_row == {shadow_loop.WHATIF_NO_CONTRACT: 1}


def test_a_collided_what_if_row_named_its_reason(conn, caplog):
    """Another strategy already holds ``(cycle_at, occ_symbol)``: the recorder declines the row and says why. The reason
    was never exercised (review finding V6)."""
    from tests.eod_review_fixture import add_prediction

    add_prediction(conn, at=AT, signal="opening_drive", occ="TSLA261218P00300000", right="P", risk_allowed=True)
    stats = shadow_loop.ConfidenceRefusalStats()
    stats.note_fire(AT)
    with caplog.at_level(logging.INFO, logger=shadow_loop.log.name):
        assert shadow_loop.record_confidence_refusal(conn, _batch(0), config={ENABLED: True, CEILING: 5}, stats=stats) == 0
    assert stats.no_row == {shadow_loop.WHATIF_COLLIDED: 1} and stats.rows_collided == 1 and stats.rows_written == 0
    parsed = [shadow_loop.parse_no_row_line(r.getMessage()) for r in caplog.records]
    assert [p.reason for p in parsed if p] == [shadow_loop.WHATIF_COLLIDED]
