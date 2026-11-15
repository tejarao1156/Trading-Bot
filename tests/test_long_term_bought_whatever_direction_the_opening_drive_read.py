"""`long_term` bought whatever direction the opening drive read (SEGREGATION PLAN, 11 Nov 2026,
Group B / step 2: ``docs/SEGREGATION-PLAN-2026-11-11.md``, "The one real violation").

`long_term` is the one strategy that places real paper orders; the opening drive is a shadow
strategy (locked out of real trading since 29 Oct 2026). Until this fix ``tbot.app.
_long_term_intents`` and ``Application._build_long_term_candidate_context`` both took
``getattr(state, "opening_drive", None)`` -- the drive's own ``DriveReading`` -- and bought a call
when it said "up" and a put when it said "down". A change made to the drive for its own reasons
(its trigger, its switch, its window, its chart gate, its re-fire rules) moved what `long_term`
bought, with nobody deciding that.

Now `long_term` reads its own direction (``tbot.paper_trading.compute.long_term.read_direction``) from the
shared one-minute tape (the Webull bar book, the market data every strategy may read), at the
cycle's own clock. These tests hand the orchestrator a drive reading that DISAGREES with the
tape, and require the tape to win -- and require no order at all when the tape gives no
direction, whatever the drive says.

Group A's static check (``tests/test_long_term_cannot_read_a_shadow_strategys_decision.py``) is
the structural guard; this file is the behavioural one. Mutation-test: put the drive read back
at either site and these fail.

**Not claimed:** the new read is no better a signal than the drive's was. It is the same rule
(a move from the official open past 0.15%, on closed bars, inside 09:31-15:30 ET), now owned by
`long_term`; ``docs/audit/research/long-term-signal-audit.md`` found a clean null for short-move
signals at this strategy's multi-week horizon, and nothing here changes that.
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from tbot.app import _long_term_intents, build
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.web.api import DashboardState
from tests.test_long_term_compute import one_minute_bars
from tests.test_risk_rules import quote

DAY = dt.date(2026, 11, 10)
AT = dt.datetime(2026, 11, 10, 10, 0, tzinfo=ET)
CALL = quote(occ_symbol="TSLA261208C00410000", expiry=DAY + dt.timedelta(days=28),
             strike=410.0, right="C", delta=0.35, bid=4.00, ask=4.10)
PUT = quote(occ_symbol="TSLA261208P00390000", expiry=DAY + dt.timedelta(days=28),
            strike=390.0, right="P", delta=-0.35, bid=4.00, ask=4.10)


class StubBarStage:
    """What `long_term`'s read asks of ``tbot.app._BarStage``: its mode, and the one-minute
    series at a clock. Records every ask, so a test can see which clock was used."""

    def __init__(self, series, mode: str = "on") -> None:
        self.series = series
        self.mode = mode
        self.asked: list[tuple[str, dt.datetime | None]] = []

    def trading_series(self, interval: str, now: dt.datetime | None = None):
        self.asked.append((interval, now))
        return self.series if interval == "1m" else None

    def reason(self, interval: str, now: dt.datetime) -> str:
        return "stub: no series"


def tape(day: dt.date, at: dt.datetime, last: float) -> StubBarStage:
    """A one-minute tape from 09:30 to the bar that closed at ``at``, flat at 400.00 and the
    newest bar closing at ``last``."""
    minutes = int((at - dt.datetime.combine(day, dt.time(9, 30), tzinfo=ET)).total_seconds()
                  // 60)
    return StubBarStage(one_minute_bars(day, [400.0] * (minutes - 1) + [last]))


def _snapshot() -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=AT, ingest_ts=AT, spot=400.0,
                         quotes=[CALL, PUT])


def _intents(*, stage, drive: str | None, intraday=None):
    config = load_config({"TBOT_LONG_TERM_ENABLED": "true"})
    state = DashboardState()
    if drive is not None:
        state.opening_drive = SimpleNamespace(direction=drive, fires=True)
    if intraday is not None:
        state.intraday = intraday
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    intents = _long_term_intents(_snapshot(), result, config=config, state=state,
                                 log=LongTermLog(path=None), asof=DAY, bar_stage=stage)
    return intents, result


def test_the_tape_says_up_and_the_drive_says_down_and_long_term_buys_the_call():
    intents, result = _intents(stage=tape(DAY, AT, 401.0), drive="down")
    assert len(intents) == 1, result.errors
    assert intents[0].legs[0].quote.occ_symbol == CALL.occ_symbol
    assert intents[0].meta["direction"] == "up"
    assert intents[0].meta["long_term"]["direction"] == "up"


def test_the_tape_says_down_and_the_drive_says_up_and_long_term_buys_the_put():
    intents, result = _intents(stage=tape(DAY, AT, 399.0), drive="up")
    assert len(intents) == 1, result.errors
    assert intents[0].legs[0].quote.occ_symbol == PUT.occ_symbol
    assert intents[0].meta["direction"] == "down"


def test_the_drive_saying_up_buys_nothing_when_long_terms_own_read_has_no_direction():
    intents, _ = _intents(stage=tape(DAY, AT, 400.2), drive="up")     # +0.05%, inside 0.15%
    assert intents == []


def test_long_term_reads_the_tape_at_the_cycles_own_clock():
    stage = tape(DAY, AT, 401.0)
    _intents(stage=stage, drive=None)
    assert stage.asked == [("1m", AT)]


def test_long_term_reads_no_other_provider_when_the_webull_book_is_not_deciding():
    """Only the Webull book's final one-minute tape, and only in mode ``on`` (the mode the live
    bot runs): ``shadow``/``off`` or no stage at all is no direction, even with a rising
    stockanalysis series on the dashboard and the drive saying "up". Never a fallback to a
    second provider inside one decision (CLAUDE.md section 2)."""
    rising = one_minute_bars(DAY, [400.0] * 29 + [401.0])
    for stage in (StubBarStage(rising, mode="shadow"), StubBarStage(rising, mode="off"), None):
        intents, _ = _intents(stage=stage, drive="up", intraday=rising)
        assert intents == [], stage


def test_the_candidate_context_takes_long_terms_own_read_not_the_drives(tmp_path):
    """The second site: the parameter-candidate pass re-derives the real cycle's direction. It
    must re-derive `long_term`'s own, not the drive's."""
    now = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.last_snapshot = ChainSnapshot(
            source="cboe", snapshot_ts=now, ingest_ts=now, spot=400.0, quotes=[CALL, PUT])
        app.dashboard.opening_drive = SimpleNamespace(direction="down", fires=True)
        app.bar_stage = tape(now.date(), now, 401.0)
        ctx = app._build_long_term_candidate_context(
            now, SimpleNamespace(market_open=True, cooled_off={}))
        assert ctx is not None
        assert ctx.direction == "up"
        assert app.bar_stage.asked == [("1m", now)]

        app.bar_stage = tape(now.date(), now, 400.2)                  # no direction
        ctx = app._build_long_term_candidate_context(
            now, SimpleNamespace(market_open=True, cooled_off={}))
        assert ctx is not None and ctx.direction is None
        assert ctx.real_entry_occ_symbol is None
    finally:
        app.close()
