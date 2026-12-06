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

import ast
import dataclasses
import datetime as dt
import logging
import sqlite3
import types
from pathlib import Path

import pytest
from test_conviction import _regime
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
from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.research import eod_review as er
from tbot.research import rule_review as rr
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS, propose_signal_desk
from tbot.shadow_learning.research.lab_signals import reading_for
from tbot.storage import shadow as shadow_db
from tbot.storage import signal_silence as store
from tbot.storage.shadow import CONFIDENCE_REFUSAL_SIGNAL
from tests.all_trades_support import predict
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


# ================================================================================ the desk and the recorder, end to end
class Cycle:
    """One desk cycle, staged and recorded the way the application does it, against ``conn``."""

    def __init__(self, view, cfg, conn, *, rows=None, act=SHARED_BAR, bar=SHADOW_BAR, cap=250.0,  # noqa: F811
                 level=Level.L4_FULL, last_fired=None, refire=0.0, config=None, at=AT, shadow_out=True):
        self.at = at
        self.conn = conn
        self._before = self._totals()
        self.readings: list = []
        self.features: list = []
        self.out: list = [] if shadow_out else None
        self.stats = shadow_loop.DeskShadowStats()
        self.intents, self.note = propose_signal_desk(
            view=view, rows=_rows(view, cfg) if rows is None else rows, snapshot=view.snapshot, config=cfg, cap=cap,
            act_threshold=act, chart_cap=1.0, level=level, venue_is_remote=None, readings_out=self.readings,
            decision_features_out=self.features, last_fired=last_fired, refire_min_gap_min=refire, shadow_bar=bar,
            shadow_out=self.out)
        self.batch = None
        self.written = 0
        if self.out is not None:
            self.batch = shadow_loop.stage_desk_shadow(self.out, cycle_at=at, act_threshold=act, shadow_bar=bar or 0.0,
                                                       spot=356.55, spot_source="test")
            if self.batch is not None:
                self.written = shadow_loop.record_desk_shadow(conn, self.batch, config=_paper(**(config or {})),
                                                              stats=self.stats)

    def _totals(self) -> dict[tuple[str, str], int]:
        try:
            rows = self.conn.execute(
                "SELECT signal, code, n FROM signal_desk_silence WHERE substr(code, 1, 5) = 'fate:'").fetchall()
        except sqlite3.Error:                      # a test that dropped the table
            return {}
        return {(tag, code[5:]): int(n) for tag, code, n in rows}

    def fates(self) -> dict[tuple[str, str], int]:
        """The ``(tag, fate)`` counts that THIS cycle added: the totals now, less the totals before the cycle."""
        now = self._totals()
        return {k: n - self._before.get(k, 0) for k, n in now.items() if n - self._before.get(k, 0) > 0}

    def codes(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for (_tag, fate), n in self.fates().items():
            out[fate] = out.get(fate, 0) + n
        return out

    def tags(self) -> list[str]:
        return sorted(tag for (tag, _fate), n in self.fates().items() for _ in range(n))


def _one_fate_each(cycle: Cycle) -> None:
    """The invariant of the whole feature: one fate per reading, by tag."""
    wanted = sorted(row["signal_name"] for row in cycle.features)
    assert cycle.tags() == wanted, (cycle.tags(), wanted, cycle.codes())


def test_a_desk_reading_left_no_row_and_no_reason(hot_view, cfg, conn):  # noqa: F811
    """The defect itself, through the real desk, the real staging and the real recorder: six readings at the shadow bar,
    two contracts. Two readings own a row, four were dropped as duplicates of a contract another view of the cycle
    already claimed. Each of the six has a fate; before F10 four of them left nothing and said nothing."""
    cycle = Cycle(hot_view, cfg, conn)
    assert len(cycle.features) == 6 and cycle.written == 2
    assert cycle.codes() == {"row_written": 2, "duplicate_contract_in_cycle": 4}, cycle.codes()
    _one_fate_each(cycle)
    assert sum(cycle.codes().values()) == len(cycle.features) == len(cycle.readings)
    assert cycle.stats.fate_cycles == 1


def test_a_duplicate_view_in_a_cycle_was_dropped_with_no_fate(hot_view, cfg, conn):  # noqa: F811
    """``stage_desk_shadow`` drops a second view of a contract before it is a row. It used to leave no trace; the fate names
    the tag that claimed the contract."""
    cycle = Cycle(hot_view, cfg, conn)
    assert len(cycle.batch.rows) == 2
    dropped = [f for f in cycle.batch.fates if f[1] == "duplicate_contract_in_cycle"]
    assert len(dropped) == 4 and all("already claimed by" in (f[2] or "") for f in dropped)
    claimed_by = {f[2].rsplit(" ", 1)[-1] for f in dropped}
    assert claimed_by <= {row.tag for row in cycle.batch.rows}, "a duplicate named a claimant that owns no row"


def test_a_displaced_view_was_counted_as_no_contract(hot_view, cfg, conn):  # noqa: F811
    """A view whose contract another row already holds is NOT "no contract": the desk found one, the key was taken. The
    attribution row exists and the fate names the holder."""
    for q in hot_view.snapshot.quotes:
        predict(conn, at=AT, occ=q.occ_symbol, signal=CONFIDENCE_REFUSAL_SIGNAL, risk_allowed=False,
                rule="CONFIDENCE_BELOW_THRESHOLD", resolution=None)
    cycle = Cycle(hot_view, cfg, conn)
    assert cycle.written == 0 and cycle.stats.rows_collided == 2
    assert cycle.codes() == {"displaced": 2, "duplicate_contract_in_cycle": 4}, cycle.codes()
    assert not [c for c in cycle.codes() if c.startswith("no_contract")]
    detail = {r.fate: r.last_detail for r in store.load_fate_day(conn, DAY)}
    assert CONFIDENCE_REFUSAL_SIGNAL in (detail["displaced"] or ""), detail
    _one_fate_each(cycle)


def test_a_failed_write_was_counted_as_a_displaced_view(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    """The writer returning False with NO attribution row (a database error, a refused stamp) is a failed write, not a
    displaced view: ``displaced`` needs the attribution row F-19a writes."""
    monkeypatch.setattr(shadow_db, "record_shadow_candidate", lambda *a, **k: False)
    cycle = Cycle(hot_view, cfg, conn)
    assert cycle.codes() == {"write_failed": 2, "duplicate_contract_in_cycle": 4}, cycle.codes()
    assert conn.execute("SELECT count(*) FROM shadow_prediction_also").fetchone()[0] == 0
    _one_fate_each(cycle)


def test_a_row_the_recorder_never_reached_had_no_fate(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    """An exception in the middle of the rows (not an sqlite error) leaves the rows after it unreached: each is
    ``write_failed``, never absent, and the cycle still sums."""
    real = shadow_db.record_shadow_candidate
    calls = []

    def boom(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("the second row failed")
        return real(*a, **k)

    monkeypatch.setattr(shadow_db, "record_shadow_candidate", boom)
    cycle = Cycle(hot_view, cfg, conn)
    assert cycle.codes() == {"row_written": 1, "write_failed": 1, "duplicate_contract_in_cycle": 4}, cycle.codes()
    _one_fate_each(cycle)
    assert cycle.stats.failures == 1


def test_a_fault_in_the_displaced_read_cost_the_cycle_its_later_rows(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    """Review S2 (F10): the read that tells a displaced view from a failed write is an annotation. When it raises (not an sqlite
    error: a defect in the read itself), the row that collided is ``write_failed`` (unknown is not displaced), and the rows after it
    are still written: before the fix the exception left the loop, so the second row was never tried and both were
    ``write_failed``."""
    real = shadow_db.record_shadow_candidate
    calls = []

    def collide_once(*a, **k):
        calls.append(1)
        return False if len(calls) == 1 else real(*a, **k)

    def boom(*a, **k):
        raise RuntimeError("the displaced read broke")

    monkeypatch.setattr(shadow_db, "record_shadow_candidate", collide_once)
    monkeypatch.setattr(shadow_db, "desk_view_displaced", boom)
    cycle = Cycle(hot_view, cfg, conn)
    assert cycle.written == 1, "the row after the collision was never tried"
    assert cycle.stats.failures == 0 and cycle.stats.rows_collided == 1
    assert cycle.codes() == {"write_failed": 1, "row_written": 1, "duplicate_contract_in_cycle": 4}, cycle.codes()
    _one_fate_each(cycle)


def test_the_desk_staged_fates_with_no_silence_entry(chain, cfg):  # noqa: F811
    """Review N2 (F10): ``stage_desk_shadow`` returns ``None`` for a list with no rows, faults or silence entries, so a batch
    of fates is only kept because the desk stages its silence entries beside them. Over the grid of charts and bars: whenever the
    desk stages a fate it stages at least one silence entry (and one per signal), so that rule cannot lose a fate."""
    seen = 0
    for view in _grid_views(chain):
        for act, bar in GRID_BARS[:-1]:
            out: list = []
            propose_signal_desk(view=view, rows=_rows(view, cfg), snapshot=view.snapshot, config=cfg, cap=250.0,
                                act_threshold=act, chart_cap=1.0, level=Level.L4_FULL, venue_is_remote=None,
                                shadow_bar=bar, shadow_out=out)
            fates = [e for e in out if isinstance(e, desk.DeskFate)]
            silence = [e for e in out if isinstance(e, desk.DeskSilence)]
            if fates:
                seen += 1
                assert len(silence) == len(LIVE_SIGNALS), (act, bar, len(silence))
    assert seen > 10


def test_a_failed_row_count_was_not_a_fate(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    """The day's row count that cannot be read stops the loop before any row; the rows are ``write_failed`` (unknown is not
    written) and the readings dropped before it keep their own."""
    monkeypatch.setattr(shadow_db, "count_signal_rows", lambda *a, **k: None)
    cycle = Cycle(hot_view, cfg, conn)
    assert cycle.codes() == {"write_failed": 2, "duplicate_contract_in_cycle": 4}, cycle.codes()


def test_a_row_over_the_daily_ceiling_left_no_fate(hot_view, cfg, conn):  # noqa: F811
    one = Cycle(hot_view, cfg, conn, config={"shadow_signal_desk_max_rows_per_day": 1})
    assert one.written == 1 and one.stats.rows_over_ceiling == 1
    assert one.codes() == {"row_written": 1, "over_ceiling": 1, "duplicate_contract_in_cycle": 4}, one.codes()
    none = Cycle(hot_view, cfg, conn, config={"shadow_signal_desk_max_rows_per_day": 0}, at=AT + dt.timedelta(minutes=1))
    assert none.written == 0
    assert none.codes() == {"over_ceiling": 2, "duplicate_contract_in_cycle": 4}, none.codes()
    _one_fate_each(none)


def test_a_replayed_batch_counted_its_fates_twice(hot_view, cfg, conn):  # noqa: F811
    """The recorder is run again on the very batch it already recorded (a retried flush). The second pass reads each row as
    already on file (``row_updated``) and each duplicate again: none of it is counted a second time."""
    cycle = Cycle(hot_view, cfg, conn)
    before = cycle.codes()
    assert before == {"row_written": 2, "duplicate_contract_in_cycle": 4}
    stats = shadow_loop.DeskShadowStats()
    assert shadow_loop.record_desk_shadow(conn, cycle.batch, config=_paper(), stats=stats) == 2
    assert cycle.codes() == before, "a replayed batch counted its cycle again"
    assert stats.fate_cycles == 0
    assert {r.fate for r in store.load_fate_day(conn, DAY)} == {"row_written", "duplicate_contract_in_cycle"}


def test_a_row_already_on_file_was_counted_as_written(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    """When the first pass wrote the rows but did not get to count them (the count failed), the retry finds the rows on file:
    that is ``row_updated``, not ``row_written``."""
    monkeypatch.setattr(shadow_loop, "_count_fates", lambda *a, **k: None)
    first = Cycle(hot_view, cfg, conn)
    assert first.written == 2 and first.fates() == {}
    monkeypatch.undo()
    stats = shadow_loop.DeskShadowStats()
    assert shadow_loop.record_desk_shadow(conn, first.batch, config=_paper(), stats=stats) == 2
    assert first.codes() == {"row_updated": 2, "duplicate_contract_in_cycle": 4}, first.codes()


def test_an_unreadable_view_was_dropped_with_no_fate(hot_view, cfg):  # noqa: F811
    """A staged view with no usable price, no quote or no what-if name is dropped by the staging; it now leaves
    ``view_unreadable`` (carried on the batch beside the silence entries the desk always stages)."""
    out: list = []
    propose_signal_desk(view=hot_view, rows=_rows(hot_view, cfg), snapshot=hot_view.snapshot, config=cfg, cap=250.0,
                        act_threshold=SHARED_BAR, chart_cap=1.0, level=Level.L4_FULL, venue_is_remote=None,
                        shadow_bar=SHADOW_BAR, shadow_out=out)
    views = [v for v in out if isinstance(v, desk.DeskShadowView)]
    others = [v for v in out if not isinstance(v, desk.DeskShadowView)]
    assert len(views) == 6
    bad = [dataclasses.replace(views[0], limit_price=None), dataclasses.replace(views[1], quote=None),
           dataclasses.replace(views[2], score=float("nan")), types.SimpleNamespace(tag="momentum")]
    batch = shadow_loop.stage_desk_shadow([*bad, *views[3:], *others], cycle_at=AT, act_threshold=SHARED_BAR,
                                          shadow_bar=SHADOW_BAR, spot=356.55, spot_source="t")
    unreadable = [f for f in batch.fates if f[1] == "view_unreadable"]
    assert [f[0] for f in unreadable] == [views[0].tag, views[1].tag, views[2].tag, "momentum"]


def test_a_cleared_reading_was_counted_as_silent(hot_view, cfg, conn):  # noqa: F811
    """At the shared bar a reading is cleared and goes to the real path; its fate says what happened there. Six intents,
    six ``cleared_intent``."""
    cycle = Cycle(hot_view, cfg, conn, act=0.20, bar=0.05)
    assert len(cycle.intents) == 6
    assert cycle.codes() == {"cleared_intent": 6}, cycle.codes()
    _one_fate_each(cycle)
    held = Cycle(hot_view, cfg, conn, act=0.20, bar=0.05, at=AT + dt.timedelta(minutes=1),
                 last_fired={"conviction": (NOW - dt.timedelta(minutes=1), "up")}, refire=30.0)
    assert held.codes() == {"cleared_intent": 5, "cleared_held": 1}, held.codes()
    assert len(held.intents) == 5
    none = Cycle(hot_view, cfg, conn, act=0.20, bar=0.05, rows=[], at=AT + dt.timedelta(minutes=2))
    assert none.codes() == {"cleared_no_contract": 6}, none.codes()
    assert {r.last_detail.split(":")[0] for r in store.load_fate_day(conn, DAY) if r.fate == "cleared_no_contract"} == {"no_side_rows"}


def test_a_cleared_pricing_error_left_no_fate(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    real = desk._best_intent

    def boom(reading, **kw):
        if kw["act_threshold"] == 0.20:
            raise RuntimeError("pricing failed")
        return real(reading, **kw)

    monkeypatch.setattr(desk, "_best_intent", boom)
    cycle = Cycle(hot_view, cfg, conn, act=0.20, bar=0.05)
    assert cycle.codes() == {"cleared_pricing_error": 6}, cycle.codes()
    assert cycle.intents == [] and "pricing error" in cycle.note


def test_a_reading_under_the_shadow_bar_left_no_fate(hot_view, cfg, conn):  # noqa: F811
    cycle = Cycle(hot_view, cfg, conn, bar=0.80)            # the readings are 0.78
    assert cycle.codes() == {"under_shadow_bar": 6}, cycle.codes()
    assert cycle.written == 0 and "shadow bar 0.800" in store.load_fate_day(conn, DAY)[0].last_detail


def test_a_what_if_pricing_fault_left_no_fate(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(desk, "_actable", lambda reading, chart_cap: 0.65 if reading.direction == "up" else 0.78)
    real = desk._best_intent

    def boom(reading, **kw):
        if kw["act_threshold"] == 0.60:
            raise RuntimeError("the what-if pricing failed")
        return real(reading, **kw)

    monkeypatch.setattr(desk, "_best_intent", boom)
    cycle = Cycle(hot_view, cfg, conn, act=0.70, bar=0.60)
    assert cycle.codes() == {"stage_fault": 3, "cleared_intent": 3}, cycle.codes()
    assert cycle.stats.failures == 3, "the fault is also counted by the recorder, as before"
    _one_fate_each(cycle)


def _stage_of(cycle: Cycle, fate: str) -> set[str]:
    return {r.last_detail for r in store.load_fate_day(cycle.conn, DAY) if r.fate == fate}


@pytest.mark.parametrize("stage", desk.NO_CONTRACT_STAGES)
def test_a_reading_with_no_contract_did_not_say_how_far_it_got(stage, hot_view, cfg, conn, monkeypatch):  # noqa: F811
    """Each stage of the desk's walk, forced one at a time. The fate is ``no_contract:<stage>`` for every one of the six
    readings, and the sentence says why."""
    kwargs: dict = {}
    if stage == "no_side_rows":
        kwargs["rows"] = []
    elif stage == "no_actionable_score":
        kwargs["bar"] = 0.75              # the reading (0.78) is over it, the contract score (0.715) is under it
    elif stage == "over_cap":
        kwargs["cap"] = 1.0
    elif stage == "unpriced":
        monkeypatch.setattr(desk, "reprice", lambda *a, **k: None)
    elif stage == "limit_refused":
        monkeypatch.setattr(desk, "entry_limit", lambda *a, **k: None)
    elif stage == "friction_unknown":
        monkeypatch.setattr(type(hot_view.snapshot.quotes[0]), "round_trip_friction", lambda self: None)
    elif stage == "cost_gate_refused":
        monkeypatch.setattr(desk, "cost_gate", lambda *a, **k: types.SimpleNamespace(ok=False))
    elif stage == "qty_zero":
        monkeypatch.setattr(desk, "sized_for_level", lambda quantity, level: 0)
    cycle = Cycle(hot_view, cfg, conn, **kwargs)
    assert cycle.codes() == {f"no_contract:{stage}": 6}, cycle.codes()
    assert cycle.written == 0
    sentences = _stage_of(cycle, f"no_contract:{stage}")
    assert sentences and all(sentences), "the fate carries no sentence"
    _one_fate_each(cycle)


def test_the_nearest_miss_was_the_first_stage_not_the_furthest():
    why = [("over_cap", "a"), ("limit_refused", "b"), ("unpriced", "c"), ("limit_refused", "d")]
    assert desk._nearest_miss(why) == ("limit_refused", "b"), "the furthest stage, the first sentence of it"
    assert desk._nearest_miss([("qty_zero", "x"), ("no_side_rows", "y")])[0] == "qty_zero"
    assert desk._nearest_miss([]) == (None, "no stage was recorded for a pick that found no contract")
    assert desk._nearest_miss([("not_a_stage", "x")])[0] is None
    assert desk._nearest_miss(None)[0] is None


def test_an_unexplained_no_contract_was_filed_as_a_stage(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    """A pick that found no contract with no stage noted (a fault of the record) is ``stage_fault``, never a stage the desk
    did not see."""
    monkeypatch.setattr(desk, "_best_intent", lambda reading, **kw: None)
    cycle = Cycle(hot_view, cfg, conn)
    assert cycle.codes() == {"stage_fault": 6}, cycle.codes()


def test_best_intent_with_a_reason_list_returned_another_pick(hot_view, cfg):  # noqa: F811
    """The reason list is only appended to: the same pick, byte for byte, with and without it, over a grid of bars, caps,
    rows and levels, for every reading the desk makes."""
    quiet = build_view(hot_view.snapshot, [], now=NOW, chart=_regime(Momentum.FALLING, Extension.OVERSOLD, rsi=18))
    checked = 0
    for view in (hot_view, quiet):
        for name in LIVE_SIGNALS:
            for invert in (False, True):
                reading = reading_for(view, name, invert=invert, chart_cap=1.0)
                if reading is None or reading.direction not in ("up", "down"):
                    continue
                for act in (0.05, 0.20, 0.60, 0.75, 0.90):
                    for cap in (250.0, 150.0, 1.0):
                        for rows in (_rows(view, cfg), [], [r for r in _rows(view, cfg) if r.right == "C"]):
                            for level in (Level.L4_FULL, Level.L3_REDUCED):
                                kw = dict(tag=name, rows=rows, view=view, snapshot=view.snapshot, config=cfg, cap=cap,
                                          act_threshold=act, chart_cap=1.0, level=level)
                                plain = desk._best_intent(reading, **kw)
                                why: list = []
                                with_why = desk._best_intent(reading, **kw, why_out=why)
                                assert repr(plain) == repr(with_why)
                                if plain is None:
                                    assert why, (name, invert, act, cap, len(rows))
                                    assert all(stage in desk.NO_CONTRACT_STAGES for stage, _t in why)
                                checked += 1
    assert checked > 700


def _four_calls_view(chain):  # noqa: F811
    """A chain with four affordable calls, each a candidate for an "up" reading: the first one the desk tries can fail at a
    stage and a later one still win."""
    from test_strategy_lab import _quote

    expiry = dt.date(2026, 9, 18)
    quotes = [_quote(expiry, strike, "C", 1.77, 1.79, delta=delta, theta=-0.05, volume=9000.0, oi=2000.0)
              for strike, delta in ((370.0, 0.35), (372.0, 0.34), (374.0, 0.33), (376.0, 0.32))]
    snapshot = dataclasses.replace(chain, quotes=quotes)
    return build_view(snapshot, [], now=NOW, chart=_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82))


class _FirstFails:
    """Wrap a stage function so that its first call fails and every later call is the real one."""

    def __init__(self, real, fail):
        self.real, self.fail, self.calls = real, fail, 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        return self.fail() if self.calls == 1 else self.real(*args, **kwargs)


@pytest.mark.parametrize("stage", ["over_cap", "unpriced", "unpriced_quote", "limit_refused", "friction_unknown",
                                   "cost_gate_refused", "qty_zero"])
def test_a_dropped_candidate_ended_the_walk_for_the_reason_list(stage, chain, cfg, monkeypatch):  # noqa: F811
    """The reason list must not end the walk: where the first candidate fails at a stage, the next one is still tried, with
    and without the list, and both give the same pick (``continue`` turned into ``return`` is the defect)."""
    view = _four_calls_view(chain)
    reading = reading_for(view, "momentum", invert=False, chart_cap=1.0)
    assert reading is not None and reading.direction == "up"
    picks = []
    for with_list in (False, True):
        monkeypatch.undo()
        if stage == "over_cap":
            real_quote = view.quote
            calls = []

            def quote(occ, _real=real_quote, _calls=calls):
                _calls.append(occ)
                q = _real(occ)
                return dataclasses.replace(q, ask=q.ask * 1000.0) if len(_calls) == 1 else q

            view_in = _Proxy(view, quote)
        else:
            view_in = view
        if stage == "unpriced":
            monkeypatch.setattr(desk, "reprice", _FirstFails(desk.reprice, lambda: None))
        elif stage == "unpriced_quote":
            real_quote = view.quote
            calls: list = []

            def quote2(occ, _real=real_quote, _calls=calls):
                _calls.append(occ)
                return None if len(_calls) == 1 else _real(occ)

            view_in = _Proxy(view, quote2)
        elif stage == "limit_refused":
            monkeypatch.setattr(desk, "entry_limit", _FirstFails(desk.entry_limit, lambda: None))
        elif stage == "friction_unknown":
            cls = type(view.snapshot.quotes[0])
            real_friction = cls.round_trip_friction
            counter = [0]

            def friction(self, _real=real_friction, _counter=counter):
                _counter[0] += 1
                return None if _counter[0] == 1 else _real(self)

            monkeypatch.setattr(cls, "round_trip_friction", friction)
        elif stage == "cost_gate_refused":
            monkeypatch.setattr(desk, "cost_gate", _FirstFails(desk.cost_gate, lambda: types.SimpleNamespace(ok=False)))
        elif stage == "qty_zero":
            monkeypatch.setattr(desk, "sized_for_level", _FirstFails(desk.sized_for_level, lambda: 0))
        why: list = []
        pick = desk._best_intent(reading, tag="momentum", rows=_rows(view, cfg), view=view_in, snapshot=view.snapshot,
                                 config=cfg, cap=250.0, act_threshold=0.20, chart_cap=1.0, level=Level.L4_FULL,
                                 why_out=why if with_list else None)
        assert pick is not None, (stage, with_list, "the first candidate's failure ended the walk")
        picks.append(repr(pick))
        if with_list:
            expected = "unpriced" if stage == "unpriced_quote" else stage
            assert [w[0] for w in why] == [expected], (stage, why)
    assert picks[0] == picks[1]


class _Proxy:
    """A view whose ``quote`` is replaced; everything else is the real view's."""

    def __init__(self, view, quote):
        self._view = view
        self.quote = quote

    def __getattr__(self, name):
        return getattr(self._view, name)


def _grid_views(chain):  # noqa: F811
    charts = [
        _regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82),
        _regime(Momentum.FALLING, Extension.OVERSOLD, rsi=18),
        _regime(Momentum.FLAT, Extension.NEUTRAL, rsi=52),
        _regime(Momentum.RISING, Extension.NEUTRAL, rsi=55, hist=0.3, crossed="up"),
        _regime(Momentum.FALLING, Extension.NEUTRAL, rsi=45, hist=-0.3, crossed="down"),
        None,
    ]
    return [build_view(chain, [], now=NOW, chart=chart) for chart in charts]


GRID_BARS = ((0.90, 0.70), (0.20, 0.05), (0.90, 0.80), (0.90, 0.75), (0.70, 0.60), (0.33, 0.08), (0.90, None))


def test_the_fate_record_changed_a_desk_intent_or_the_note(chain, cfg):  # noqa: F811
    """The desk's intents feed the proposer list. With the fate record on (``shadow_out`` and a shadow bar given) and off, the
    intents, the note, the readings and the decision features are the same, byte for byte, over a grid of charts, bars, caps,
    rows, levels, held tags and money gates (the pattern of S-C7's verifier)."""
    calls = 0
    for view in _grid_views(chain):
        all_rows = _rows(view, cfg)
        for act, bar in GRID_BARS:
            for rows in (all_rows, [], [r for r in all_rows if r.right == "P"]):
                for cap in (250.0, 1.0):
                    for level in (Level.L4_FULL, Level.L2_DEFENSIVE):
                        for last_fired in (None, {"momentum": (NOW - dt.timedelta(minutes=1), "up"),
                                                  "mean_reversion_inverted": (NOW - dt.timedelta(minutes=2), "up")}):
                            for config in (cfg, cfg | {"profile": "prod"}, cfg | {"signal_desk_macd_cross_enabled": False}):
                                results = []
                                for shadow_out, shadow_bar in ((None, None), ([], bar)):
                                    readings: list = []
                                    features: list = []
                                    intents, note = propose_signal_desk(
                                        view=view, rows=rows, snapshot=view.snapshot, config=config, cap=cap,
                                        act_threshold=act, chart_cap=0.264 if cap == 1.0 else 1.0, level=level,
                                        venue_is_remote=None, readings_out=readings, decision_features_out=features,
                                        last_fired=last_fired, refire_min_gap_min=30.0, shadow_bar=shadow_bar,
                                        shadow_out=shadow_out)
                                    results.append(([repr(i) for i in intents], note, repr(readings), repr(features)))
                                    calls += 1
                                assert results[0] == results[1], (act, bar, cap, len(rows), config.get("profile"))
    assert calls > 2500


def test_a_money_gated_desk_staged_fates(hot_view, cfg, conn):  # noqa: F811
    """With the money gate shut the desk stages nothing: no view, no silence, no fate. A held reading (a cleared reading of a
    tag that filled a minute ago) is the one fate the desk could decide before it looks at the gate, so it is part of the case."""
    held = {"conviction": (NOW - dt.timedelta(minutes=1), "up")}
    for gated in (cfg | {"profile": "prod"}, cfg | {"dry_run": False}):
        for kw in ({}, {"act": 0.20, "bar": 0.05, "last_fired": held, "refire": 30.0}):
            cycle = Cycle(hot_view, gated, conn, **kw)
            assert cycle.out == [] and cycle.batch is None and cycle.fates() == {}, (gated["profile"], kw)
    shut_open = Cycle(hot_view, cfg, conn, act=0.20, bar=0.05, last_fired=held, refire=30.0, at=AT + dt.timedelta(minutes=1))
    assert shut_open.codes().get("cleared_held") == 1, "the control: the same cycle with the gate open counts the held reading"


def test_a_desk_with_no_shadow_bar_recorded_fates(hot_view, cfg, conn):  # noqa: F811
    """No shadow bar, no what-if views, no fates: a day recorded without the switch says "none recorded", never zero."""
    cycle = Cycle(hot_view, cfg, conn, bar=None)
    assert [e for e in cycle.out if hasattr(e, "fate_code")] == []
    assert cycle.fates() == {}


def test_the_fates_were_counted_while_the_switch_was_off(hot_view, cfg, conn):  # noqa: F811
    cycle = Cycle(hot_view, cfg, conn, config={"signal_desk_shadow_bar_enabled": False})
    assert cycle.fates() == {} and store.load_fate_day(conn, DAY) == []
    assert cycle.stats.cycles_staged == 0


def test_a_failed_fate_count_cost_the_cycle_its_what_if_rows(hot_view, cfg, conn):  # noqa: F811
    conn.execute("DROP TABLE signal_desk_silence")
    cycle = Cycle(hot_view, cfg, conn)
    assert cycle.written == 2 and len(shadow_db.load_shadow_predictions(conn)) == 2
    assert cycle.stats.fate_cycles == 0


def test_a_fault_in_the_fate_count_cost_the_cycle_its_what_if_rows(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    def boom(*a, **k):
        raise RuntimeError("the store broke")

    monkeypatch.setattr(store, "record_fates", boom)
    cycle = Cycle(hot_view, cfg, conn)
    assert cycle.written == 2 and cycle.stats.failures == 0


def test_the_fate_record_changed_a_row_the_recorder_wrote(hot_view, cfg, tmp_path):  # noqa: F811
    """The prediction rows and their siblings are the same with the fate count working and with its table gone."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a, b = _ledger(tmp_path / "a"), _ledger(tmp_path / "b")
    b.execute("DROP TABLE signal_desk_silence")
    for c in (a, b):
        Cycle(hot_view, cfg, c)

    def dump(c, table):
        columns = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
        keep = [col for col in columns if col not in ("id", "recorded_at")]
        return [tuple(r) for r in c.execute(f"SELECT {', '.join(keep)} FROM {table} ORDER BY cycle_at, occ_symbol")]

    for table in ("shadow_prediction", "shadow_prediction_context", "shadow_decision_features", "shadow_prediction_also"):
        assert dump(a, table) == dump(b, table), table


def test_the_reading_fates_did_not_sum_to_the_days_readings(chain, cfg, conn):  # noqa: F811
    """The property: for every cycle of a grid of charts, bars, rows, caps and held tags, the fates counted for the cycle are
    exactly the readings of the cycle, one per tag, mirrors included, and every code is one of the closed set."""
    n = 0
    at = AT
    for view in _grid_views(chain):
        all_rows = _rows(view, cfg)
        for act, bar in GRID_BARS[:-1]:
            for rows in (all_rows, [], [r for r in all_rows if r.right == "C"]):
                for cap in (250.0, 1.0):
                    for last_fired in (None, {"conviction": (NOW - dt.timedelta(minutes=1), "up"),
                                              "macd_cross": (NOW - dt.timedelta(minutes=1), "down")}):
                        at = at + dt.timedelta(seconds=7)
                        cycle = Cycle(view, cfg, conn, rows=rows, act=act, bar=bar, cap=cap, last_fired=last_fired,
                                      refire=30.0, at=at, config={"shadow_signal_desk_max_rows_per_day": 25})
                        assert len(cycle.readings) == len(cycle.features)
                        _one_fate_each(cycle)
                        assert {f for f in cycle.codes()} <= set(store.FATE_CODES)
                        n += 1
    assert n > 400
    assert conn.execute("SELECT count(*) FROM signal_desk_silence WHERE substr(code,1,5)='fate:'").fetchone()[0] > 8


def test_every_fate_code_was_exercised(hot_view, cfg, conn, monkeypatch):  # noqa: F811
    """A code in the closed set that no scenario of this file produces is a code nobody has seen. The scenarios above, run
    again in one place: the union of the codes they produce is the whole closed set."""
    seen: set[str] = set()
    minute = [0]

    def run(**kw):
        minute[0] += 1
        seen.update(Cycle(hot_view, cfg, conn, at=AT + dt.timedelta(minutes=minute[0]), **kw).codes())

    run()                                           # row_written, duplicate_contract_in_cycle
    run(act=0.20, bar=0.05)                         # cleared_intent
    run(act=0.20, bar=0.05, last_fired={"conviction": (NOW - dt.timedelta(minutes=1), "up")}, refire=30.0)
    run(act=0.20, bar=0.05, rows=[])                # cleared_no_contract
    run(bar=0.80)                                   # under_shadow_bar
    for stage_kwargs in ({"rows": []}, {"bar": 0.75}, {"cap": 1.0}):
        run(**stage_kwargs)                         # no_contract: no_side_rows, no_actionable_score, over_cap
    run(config={"shadow_signal_desk_max_rows_per_day": 0})   # over_ceiling
    for q in hot_view.snapshot.quotes:
        predict(conn, at=AT + dt.timedelta(hours=1), occ=q.occ_symbol, signal=CONFIDENCE_REFUSAL_SIGNAL, risk_allowed=False,
                rule="CONFIDENCE_BELOW_THRESHOLD", resolution=None)
    seen.update(Cycle(hot_view, cfg, conn, at=AT + dt.timedelta(hours=1)).codes())          # displaced
    monkeypatch.setattr(shadow_db, "record_shadow_candidate", lambda *a, **k: False)
    seen.update(Cycle(hot_view, cfg, conn, at=AT + dt.timedelta(hours=2)).codes())          # write_failed
    monkeypatch.undo()
    # the rest are exercised one by one in the tests above: pricing error, stage fault, the five later stages, row_updated,
    # view_unreadable
    exercised_elsewhere = {"cleared_pricing_error", "stage_fault", "no_contract:unpriced", "no_contract:limit_refused",
                           "no_contract:friction_unknown", "no_contract:cost_gate_refused", "no_contract:qty_zero",
                           "row_updated", "view_unreadable"}
    assert seen | exercised_elsewhere == set(store.FATE_CODES), set(store.FATE_CODES) - (seen | exercised_elsewhere)
    assert not seen & {"stage_fault"}, "the fault path ran in a scenario that is not a fault"


# ================================================================================================ the closed set, pinned
def _fate_constants(module) -> dict[str, str]:
    return {name: value for name, value in vars(module).items() if name.startswith("FATE_") and isinstance(value, str)}


def test_a_fate_code_outside_the_closed_set_was_written_by_a_producer():
    """Every code a producer can emit is in ``FATE_CODES``: the desk's constants, the recorder's constants and every stage of
    the walk. The two copies of the stage list are the same list."""
    assert desk.NO_CONTRACT_STAGES == store.NO_CONTRACT_STAGES
    emitted = {v for k, v in _fate_constants(desk).items() if k != "FATE_NO_CONTRACT_PREFIX"}
    emitted |= {v for k, v in _fate_constants(shadow_loop).items()}
    emitted |= {desk.FATE_NO_CONTRACT_PREFIX + stage for stage in desk.NO_CONTRACT_STAGES}
    assert emitted == set(store.FATE_CODES), (emitted ^ set(store.FATE_CODES))
    assert len(store.FATE_CODES) == len(set(store.FATE_CODES)) == 21
    assert not [c for c in store.FATE_CODES if c.startswith(store.FATE_PREFIX)]


def test_a_fate_literal_in_a_producer_was_not_a_constant():
    """No producer types a fate code as a literal at a call site: the codes are the module constants, so a renamed code
    changes one line and the closed-set test sees it."""
    literals = set(store.FATE_CODES)
    for path in (SRC / "shadow_learning" / "compute" / "signal_desk.py", SRC / "learning" / "shadow.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"_note_fate", "DeskFate"}:
                for arg in node.args[1:2]:
                    assert not (isinstance(arg, ast.Constant) and arg.value in literals), (path.name, ast.unparse(node))
            if isinstance(node, ast.Tuple) and len(node.elts) == 3 and path.name == "shadow.py":
                assert not (isinstance(node.elts[1], ast.Constant) and node.elts[1].value in literals), ast.unparse(node)


def test_the_fate_record_added_an_order_site_or_a_config_key_to_the_desk():
    """AST: the fate record adds no order site and no config key to the desk. ``DeskFate`` is a plain record; the helpers that
    build it name no order type; the module still builds exactly one ``OrderIntent``; and the config keys it names are
    the ones it named before F10 (a key named in this module would join the strategy fingerprints, ``promotion.PATH_KEYS``)."""
    from tbot.config import DEFAULTS

    tree = ast.parse((SRC / "shadow_learning" / "compute" / "signal_desk.py").read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DeskFate")
    fields = {s.target.id for s in cls.body if isinstance(s, ast.AnnAssign)}
    assert fields == {"tag", "fate_code", "fate_text"}, fields
    assert not cls.bases
    for name in ("_stage_fates", "_note_fate", "_why", "_nearest_miss"):
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
        assert not names & {"OrderIntent", "Leg", "submit", "broker", "intents", "config"}, (name, names)
    order_calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                   and n.func.id == "OrderIntent"]
    assert len(order_calls) == 1
    keys = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value in DEFAULTS}
    assert keys == {
        "signal_desk_conviction_enabled", "signal_desk_enabled", "signal_desk_macd_cross_enabled", "signal_desk_macd_cross_floor",
        "signal_desk_mean_reversion_enabled", "signal_desk_mean_reversion_rsi_high", "signal_desk_mean_reversion_rsi_low",
        "signal_desk_momentum_enabled", "signal_desk_negative_gamma_enabled", "target_friction_multiple"}, keys


def test_the_desk_returned_a_fate_as_an_intent(hot_view, cfg):  # noqa: F811
    """``propose_signal_desk`` still returns exactly ``(intents, note)``, and a fate is never one of the intents."""
    out: list = []
    got = propose_signal_desk(view=hot_view, rows=_rows(hot_view, cfg), snapshot=hot_view.snapshot, config=cfg, cap=250.0,
                              act_threshold=0.20, chart_cap=1.0, level=Level.L4_FULL, venue_is_remote=None,
                              shadow_bar=0.05, shadow_out=out)
    assert isinstance(got, tuple) and len(got) == 2
    assert all(i.meta["strategy"] for i in got[0]) and not [i for i in got[0] if isinstance(i, desk.DeskFate)]
    assert len([e for e in out if isinstance(e, desk.DeskFate)]) == 6


# ================================================================================================= through the application
def test_the_fate_count_never_reached_the_ledger_through_the_application(hot_view, cfg, conn):  # noqa: F811
    """The writer is called by ``Application._record_shadow_loop`` after the tick, as every desk what-if is (no ``app.py``
    change): a batch staged on THIS cycle is counted once; one staged on an earlier cycle is not."""
    import tbot.app as app_module
    from tbot.web.api import DashboardState

    cycle = Cycle(hot_view, cfg, conn)
    conn.execute("DELETE FROM signal_desk_silence")
    conn.execute("DELETE FROM shadow_prediction")
    conn.commit()
    app = app_module.Application.__new__(app_module.Application)
    app.conn = conn
    app.config = _paper()
    dash = DashboardState(config={"symbol": "TSLA"})
    dash.desk_shadow = cycle.batch
    app.dashboard = dash

    class _Engine:
        last_snapshot = None
    app.engine = _Engine()

    class _Result:
        def __init__(self, at):
            self.priced_candidates = []
            self.at = at

    app._record_shadow_loop(_Result(AT + dt.timedelta(minutes=1)), None)          # a LATER cycle: a stale stage
    assert store.load_fate_day(conn, DAY) == [], "a stale stage was counted"
    app._record_shadow_loop(_Result(AT), None)                                      # this cycle

    def counted():
        out: dict[str, int] = {}
        for r in store.load_fate_day(conn, DAY):
            out[r.fate] = out.get(r.fate, 0) + r.n
        return out

    assert counted() == {"row_written": 2, "duplicate_contract_in_cycle": 4}
    app._record_shadow_loop(_Result(AT), None)                                      # the same cycle again: one sighting
    assert counted() == {"row_written": 2, "duplicate_contract_in_cycle": 4}
