"""F10 (research brief of 24 Nov 2026, ``docs/audit/research/signal-desk-reading-fates-2026-11-24.md``): on 23 Nov the
signal desk read 310 times. 48 readings had a what-if row, 54 had an attribution row, and 208 had neither and no reason.
S-C7 (``signal_desk_silence``) says why a SIGNAL read nothing; nothing said what became of a signal that DID read.

Record only. Every directional reading of a cycle gets exactly one FATE: a code from the closed set
``signal_silence.FATE_CODES``. The desk decides the fates it can see (cleared and refused, under the shadow bar, no
contract and the furthest stage a candidate reached), the recorder decides the rest (a duplicate contract, an unreadable
view, a row written or updated, over the ceiling, displaced by another row, a failed write). The count of a day is kept
in the existing ``signal_desk_silence`` table under the prefix ``fate:``, and the two old readers never see it
(``load_day`` leaves those rows out). **The proof that matters** is that the desk's intents, note, readings and decision
features are byte for byte the same with and without the record, and that the fates of one cycle add up to its readings.

Every test is named after the mistake it prevents."""
from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path

import pytest
from test_desk_shadow_bar import (  # noqa: F401  (fixtures and helpers by name)
    AT,
    SHADOW_BAR,
    SHARED_BAR,
    _ledger,
    _paper,
    cfg,
    hot_view,
)
from test_signal_desk import NOW, _rows, chain  # noqa: F401  (the fixture hot_view builds on)

import tbot.shadow_learning.compute.signal_desk as desk
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import rule_review as rr
from tbot.storage import signal_silence as store
from tests.eod_review_fixture import AFTER_CLOSE, make_ledger, seed

DAY = AT.astimezone(ET).date()
SRC = Path(desk.__file__).resolve().parents[2]


@pytest.fixture()
def conn(tmp_path):
    return _ledger(tmp_path)


def _fates(conn, day=DAY) -> dict[tuple[str, str], int]:
    return {(r.tag, r.fate): r.n for r in store.load_fate_day(conn, day)}


def _entries(*pairs):
    return [(tag, code, f"{code} detail") for tag, code in pairs]


# ===================================================================================================== the seam (4.3)
def _silence_rows(conn):
    return [(r.signal, r.code, r.n, r.last_detail, r.first_at, r.last_at) for r in store.load_day(conn, DAY)]


def test_a_fate_was_read_as_the_rule_saying_no(conn):
    """The two old readers read ``signal_desk_silence``. A fate stored there under the prefix ``fate:`` must be invisible
    to ``load_day`` and so to ``desk_silence_lines`` and ``desk_conditions``: byte for byte the same lines and conditions
    with and without fate rows in the table. Without the seam every fate prints as an unknown silent signal and counts as a
    ``desk.silent_constant`` condition."""
    silent = [("momentum", "rsi_below_overbought", "RSI 52"), ("macd_cross", "no_cross_on_last_closed_bar", "no cross"),
              ("conviction", "chart_unknown", "only 12 bars"), ("mean_reversion", "read", "a down reading")]
    for minute in range(3):
        at = dt.datetime(2026, 11, 18, 10, 30 + minute, tzinfo=ET)
        store.record_cycle(conn, silent, cycle_at=at)
    before_rows = _silence_rows(conn)
    settings = er.default_settings()[0]
    before_lines = er.desk_silence_lines(store.load_day(conn, DAY))
    before_conditions = rr.desk_conditions(None, store.load_day(conn, DAY), settings)
    for minute in range(3):
        at = dt.datetime(2026, 11, 18, 10, 30 + minute, tzinfo=ET)
        store.record_fates(conn, _entries(("momentum", "no_contract:no_side_rows"), ("momentum_inverted", "row_written"),
                                          ("conviction", "under_shadow_bar")), cycle_at=at)
    assert conn.execute("SELECT count(*) FROM signal_desk_silence WHERE substr(code, 1, 5) = 'fate:'").fetchone()[0] == 3
    assert _silence_rows(conn) == before_rows, "load_day returned a fate row"
    assert er.desk_silence_lines(store.load_day(conn, DAY)) == before_lines
    assert rr.desk_conditions(None, store.load_day(conn, DAY), settings) == before_conditions
    assert not [c for c in before_conditions if "fate" in c.label or "fate" in c.cid]


def test_a_fate_was_read_as_the_rule_saying_no_through_the_review(tmp_path):
    """The same, through ``build_review`` and the rendered report: a day's fate rows leave the silence section as it was."""
    def silence(c):
        store.record_cycle(c, [("momentum", "rsi_below_overbought", "RSI 52")],
                           cycle_at=dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET))

    def with_fates(c):
        silence(c)
        store.record_fates(c, _entries(("momentum", "no_contract:over_cap")),
                           cycle_at=dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET))

    reviews = []
    for name, fill in (("a", silence), ("b", with_fates)):
        ro = er.open_readonly(seed(make_ledger(tmp_path / f"{name}.sqlite3"), fill))
        try:
            reviews.append(er.build_review(
                ro, dt.date(2026, 11, 18), now=AFTER_CLOSE, bar_set=None,
                snapshot_times=[dt.datetime(2026, 11, 18, 9, 30, tzinfo=ET) + dt.timedelta(minutes=i, seconds=5)
                                for i in range(390)]))
        finally:
            ro.close()
    assert reviews[0].desk_silence == reviews[1].desk_silence
    assert "fate" not in "\n".join(reviews[1].desk_silence)


# ============================================================================================ the store: closed set, once
def test_a_fate_code_outside_the_closed_set_was_written(conn, caplog):
    with caplog.at_level(logging.WARNING):
        counted = store.record_fates(conn, _entries(("momentum", "the_rule_said_no"), ("conviction", "")),
                                     cycle_at=AT)
    assert counted == 0 and store.load_fate_day(conn, DAY) == []
    assert "not in the closed set" in caplog.text
    assert store.record_fates(conn, _entries(("momentum", "row_written")), cycle_at=AT) == 1


def test_a_replayed_cycle_counted_its_fates_twice(conn):
    """One reading, one fate, one cycle. The same flush written again changes nothing; and a retry that reads the same row
    as already on file (``row_updated``) after the first flush read it as written does not count the cycle a second time
    under another code."""
    first = _entries(("momentum", "row_written"), ("momentum_inverted", "no_contract:no_side_rows"))
    assert store.record_fates(conn, first, cycle_at=AT) == 2
    assert store.record_fates(conn, first, cycle_at=AT) == 0, "a retried flush counted its cycle twice"
    assert store.record_fates(conn, _entries(("momentum", "row_updated")), cycle_at=AT) == 0, (
        "a replay that read the row as an update counted the cycle again under another code")
    assert _fates(conn) == {("momentum", "row_written"): 1, ("momentum_inverted", "no_contract:no_side_rows"): 1}
    later = AT + dt.timedelta(minutes=1)
    assert store.record_fates(conn, _entries(("momentum", "row_updated")), cycle_at=later) == 1
    assert _fates(conn)[("momentum", "row_updated")] == 1


def test_two_fates_for_one_reading_of_one_cycle_were_both_counted(conn):
    """One fate per tag per cycle, whatever the producer sent: the first stands."""
    assert store.record_fates(conn, _entries(("momentum", "view_unreadable"), ("momentum", "row_written")),
                              cycle_at=AT) == 1
    assert list(_fates(conn)) == [("momentum", "view_unreadable")]


def test_the_fate_day_was_the_utc_date_in_the_evening(conn):
    """21:34 Eastern is already the next day in UTC; the market's date is Eastern."""
    at = dt.datetime(2026, 11, 18, 21, 34, tzinfo=ET)
    assert at.astimezone(dt.UTC).date() == dt.date(2026, 11, 19)
    store.record_fates(conn, _entries(("momentum", "row_written")), cycle_at=at)
    assert [r.day for r in store.load_fate_day(conn, dt.date(2026, 11, 18))] == [dt.date(2026, 11, 18)]
    assert store.load_fate_day(conn, dt.date(2026, 11, 19)) == []


def test_a_naive_cycle_clock_wrote_a_fate(conn):
    assert store.record_fates(conn, _entries(("momentum", "row_written")), cycle_at=dt.datetime(2026, 11, 18, 10, 30)) == 0
    assert store.load_fate_day(conn, dt.date(2026, 11, 18)) == []


def test_a_failed_fate_write_raised_into_the_cycle(conn, caplog):
    conn.execute("DROP TABLE signal_desk_silence")
    with caplog.at_level(logging.WARNING):
        got = store.record_fates(conn, _entries(("momentum", "row_written")), cycle_at=AT)
    assert got == 0 and "were not written" in caplog.text


def test_a_long_fate_detail_grew_the_row(conn):
    store.record_fates(conn, [("momentum", "stage_fault", "y" * 5000)], cycle_at=AT)
    (row,) = store.load_fate_day(conn, DAY)
    assert row.last_detail is not None and len(row.last_detail) == store.DETAIL_CHARS


def test_each_cycle_counted_once_per_tag_and_fate(conn):
    for minute in range(5):
        at = AT + dt.timedelta(minutes=minute)
        code = "row_written" if minute < 3 else "no_contract:over_cap"
        store.record_fates(conn, _entries(("mean_reversion", code)), cycle_at=at)
    rows = {(r.tag, r.fate): r for r in store.load_fate_day(conn, DAY)}
    assert rows[("mean_reversion", "row_written")].n == 3 and rows[("mean_reversion", "no_contract:over_cap")].n == 2
    first = rows[("mean_reversion", "row_written")]
    assert first.first_at == AT.astimezone(dt.UTC) and first.last_at == (AT + dt.timedelta(minutes=2)).astimezone(dt.UTC)
