"""The MACD/RSI strategy traced from ``build()``: does a signal reach the risk engine, get recorded,
and leave everything else exactly as it was?

A DECISION to run the operator's rule on paper, not a measured edge (docs/macd-rsi.md). These tests
prove the plumbing, not the profit: the writer that produces each input and the cycle it runs on, the
reader that consumes each output, and what survives a restart (CLAUDE.md "upstream and downstream").
The synthetic tape and chain are constructed rather than captured, for the reason test_opening_drive
gives: a captured book that clears no gate would pass these by doing nothing.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import inspect
import logging
from dataclasses import replace
from types import SimpleNamespace

import pytest

import tbot.app as app_module
from tbot.data.bars import BarSeries
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.portfolio import Lot, Position
from tbot.shadow_learning.compute.macd_rsi import STRATEGY
from tbot.shadow_learning.storage import macd_rsi as store
from tests.macd_rsi_support import (
    Tape,
    bucket_close,
    now_after_close,
    one_minute,
    retarget,
    served_at,
    signal_tape,
    tape_through,
)
from tests.test_opening_drive import _quote

FIVE = dt.timedelta(minutes=5)
# A quiet fortnight: no earnings, no deliveries, no macro release near the signal bar. R17 also
# refuses a contract whose life SPANS the next earnings (21 Oct), so a signal in October would be
# refused for that reason; these tests start from a day R17 passes and test the blackout apart.
QUIET_DAYS = [dt.date(2026, 11, 16), dt.date(2026, 11, 17), dt.date(2026, 11, 18),
              dt.date(2026, 11, 19)]
DAY = QUIET_DAYS[-1]
EXPIRY = dt.date(2026, 11, 25)               # six days out from Thursday 19 Nov: clears min_dte 5
NEAR_EXPIRY = dt.date(2026, 11, 23)          # four days out: under min_dte 5
BLACKOUT_DAYS = [dt.date(2026, 10, 15), dt.date(2026, 10, 16), dt.date(2026, 10, 19),
                 dt.date(2026, 10, 20)]       # the signal day is Tue 20 Oct: inside R17's blackout


def _chain(at: dt.datetime, expiry: dt.date = EXPIRY) -> ChainSnapshot:
    ts = at.astimezone(ET)
    quotes = [
        _quote(402.0, "C", expiry, bid=2.00, ask=2.02, delta=0.45),
        _quote(398.0, "P", expiry, bid=2.00, ask=2.02, delta=-0.45),
        _quote(410.0, "C", expiry, bid=1.00, ask=1.02, delta=0.22),
        _quote(390.0, "P", expiry, bid=1.00, ask=1.02, delta=-0.22),
    ]
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=ts, ingest_ts=ts, spot=400.0,
                         quotes=quotes, publisher_stamped=True)


def _app(tmp_path, tape: Tape, *, env=None, expiry: dt.date = EXPIRY, drive: bool = False,
         bars_on: bool = True, warm: bool = True, warm_from: dt.datetime | None = None):
    """A whole application, network replaced, the Webull bar book replaced by the synthetic tape."""
    from tbot.app import build

    # These scenes are about WHICH refusal speaks (one position at a time, a cool-off after a
    # sale), and each needs a second signal to reach it. FRIDAY-MODE (19 Oct 2026) took the day's
    # trades and the strategy's fires to one, briefly making the count speak first; an explicit
    # override here restored 15/10 for this fixture only. The operator's 27 Oct 2026 decision
    # reverted the DEFAULT itself back to 15/10, so the override is redundant and removed: no
    # fixture-only input is needed, and a scene that still wants one-a-day passes its own ``env=``
    # (line ~206 below).
    base = {
        "TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "false",
        # LEGACY_REAL_TIER (TIER-PROMOTION, 5 Nov 2026): this whole file is about the MACD/RSI
        # strategy reaching the venue, which needs it in the "act" tier; macd_rsi_mode defaults
        # to "shadow" now. See tests/legacy_real_tier.py.
        "TBOT_MACD_RSI_MODE": "act",
    }
    if not drive:
        base["TBOT_OPENING_DRIVE_ENABLED"] = "false"
    else:
        # The one scene that leaves the drive enabled also needs it in the "act" tier to
        # reach the venue (same TIER-PROMOTION reason as TBOT_MACD_RSI_MODE above).
        base["TBOT_OPENING_DRIVE_MODE"] = "act"
    app = build({**base, **(env or {})})
    bars = one_minute(tape.sessions)
    static = _chain(dt.datetime(2026, 11, 19, 11, 0, tzinfo=ET), expiry)
    app.engine.fetch_chain = lambda now: _chain(now, expiry)
    app.engine.fetch_news = lambda now: []
    app.engine.marks = lambda: {q.occ_symbol: q.mid for q in static.quotable()}
    app.engine.reconciled = True
    app.quote_reader = None
    app.dashboard.regime_reader = None
    app.dashboard.regime = None
    app.dashboard.daily_closes = []
    app.dashboard.intraday = None
    stage = app.bar_stage
    if bars_on:
        stage.mode = "on"
        stage.refresh = lambda at: None
        stage.trading_series = lambda interval, now=None: (
            BarSeries("TSLA", "1m", served_at(bars, now))
            if interval == "1m" and now is not None else None)
        stage.reason = lambda interval, now: "the synthetic tape"
    if warm:
        day, _ = tape.sessions[-1]
        first = warm_from or bucket_close(day, 3)
        for i in range(3):                       # the ladder starts halted and needs healthy ticks
            app.engine.tick((first + dt.timedelta(minutes=i)).astimezone(dt.UTC))
    return app


def _utc(at: dt.datetime) -> dt.datetime:
    return at.astimezone(dt.UTC)


def _macd_orders(result):
    return [o for o in result.orders if (o.intent.meta or {}).get("strategy") == STRATEGY]


def _rows(app, day=DAY):
    return store.read_day(app.conn, day)


@pytest.fixture()
def call_tape():
    return retarget(signal_tape("call"), QUIET_DAYS)


# ---------------------------------------------------------------------------- the whole path
def test_the_strategy_never_reached_the_venue_on_a_signal(tmp_path, call_tape):
    app = _app(tmp_path, call_tape)
    try:
        k = call_tape.fires_at
        result = app.run_once(_utc(now_after_close(DAY, k, 30)))
        orders = _macd_orders(result)
        assert orders, f"no MACD/RSI order; the cycle said {result.errors}"
        order = orders[0]
        assert order.intent.legs[0].quote.right == "C"
        meta = order.intent.meta
        assert meta["carried_by"] == STRATEGY and meta["event_class"] == STRATEGY
        assert meta["confidence"] < 0.75, "a lab path must not claim a desk score"
        assert meta["macd_rsi"]["side"] == "call"
        # the signal bar had CLOSED before the order existed: a signal fires on the close, fills next
        closes_at = dt.datetime.fromisoformat(meta["macd_rsi"]["closes_at"])
        assert closes_at <= order.intent.submitted_at
        # the bar's row, with the indicator values and how far the signal got
        rows = _rows(app)
        row = next(r for r in rows if r["status"] == "signal")
        assert row["side"] == "call" and row["outcome"] == "filled"
        assert row["occ_symbol"] == order.intent.legs[0].quote.occ_symbol
        assert row["rsi"] <= 30 and row["hist"] < 0 and row["adx"] > 20
        # the durable log: the fire is counted, and the lot is the strategy's own
        assert app.macd_rsi.log.fires_on(DAY) == 1
        assert app.macd_rsi.log.open_position(app.engine.portfolio) is not None
        # the dashboard's live half
        state = app.dashboard.macd_rsi
        assert state["enabled"] is True and state["last"]["status"] == "signal"
        assert state["fires_today"] == 1 and "not a measured edge" in state["note"]
    finally:
        app.close()


def test_the_order_filled_on_the_bar_that_gave_the_signal(tmp_path, call_tape):
    app = _app(tmp_path, call_tape)
    try:
        k = call_tape.fires_at
        close_k = bucket_close(DAY, k)
        before = app.run_once(_utc(close_k - dt.timedelta(seconds=20)))
        assert not _macd_orders(before), "an order went out before the signal bar had closed"
        assert not [r for r in _rows(app) if r["status"] == "signal"]
        after = app.run_once(_utc(close_k + dt.timedelta(seconds=30)))
        assert _macd_orders(after)
        # a signal more than one bar old is dropped, not acted on late
        late_app = _app(tmp_path / "late", call_tape)
        try:
            late = late_app.run_once(_utc(close_k + dt.timedelta(seconds=301)))
            assert not _macd_orders(late)
        finally:
            late_app.close()
    finally:
        app.close()


def test_a_second_macd_rsi_position_opened_while_one_was_held(tmp_path, call_tape, monkeypatch):
    app = _app(tmp_path, call_tape)
    try:
        k = call_tape.fires_at
        first = app.run_once(_utc(now_after_close(DAY, k, 30)))
        assert _macd_orders(first)
        real = app_module.macd_rsi_evaluate

        def another_signal(bars, profile, now):
            d = real(bars, profile, now)
            if d.is_signal:           # the same chart, read as a NEW bar's signal
                d = replace(d, reading=replace(d.reading, bar_ts=d.reading.bar_ts + FIVE))
            return d

        monkeypatch.setattr(app_module, "macd_rsi_evaluate", another_signal)
        second = app.run_once(_utc(now_after_close(DAY, k, 90)))
        assert not _macd_orders(second), "a second MACD/RSI position opened while one was held"
        assert any("one MACD/RSI position at a time" in e for e in second.errors), second.errors
    finally:
        app.close()


def test_the_fires_cap_did_not_survive_a_restart(tmp_path, call_tape, monkeypatch):
    env = {"TBOT_MACD_RSI_MAX_FIRES_PER_DAY": "1"}
    app = _app(tmp_path, call_tape, env=env)
    k = call_tape.fires_at
    try:
        assert _macd_orders(app.run_once(_utc(now_after_close(DAY, k, 30))))
    finally:
        app.close()
    real = app_module.macd_rsi_evaluate

    def another_signal(bars, profile, now):
        d = real(bars, profile, now)
        if d.is_signal:
            d = replace(d, reading=replace(d.reading, bar_ts=d.reading.bar_ts + FIVE))
        return d

    monkeypatch.setattr(app_module, "macd_rsi_evaluate", another_signal)
    # (a) restarted with the log file on disk, (b) restarted with the file LOST: the ledger re-seeds it
    for lose_the_file in (False, True):
        if lose_the_file:
            (tmp_path / "macd_rsi.json").unlink()
        again = _app(tmp_path, call_tape, env=env)
        try:
            assert again.macd_rsi.log.fires_on(DAY) == 1, f"lost the fire (file lost: {lose_the_file})"
            result = again.run_once(_utc(now_after_close(DAY, k, 90)))
            assert not _macd_orders(result)
            assert any("fires cap (1 of 1 today)" in e for e in result.errors), result.errors
        finally:
            again.close()


# ---------------------------------------------------------------------------- the gates
def test_the_strategy_proposed_with_real_money_credentials():
    config = {"macd_rsi_enabled": True, "profile": "prod", "dry_run": False}
    bar_stage = SimpleNamespace(mode="on", trading_series=lambda i, t: None, reason=lambda i, t: "")
    state = SimpleNamespace(venue_status=SimpleNamespace(remote=True))
    at = now_after_close(DAY, 20, 30)
    cyc = app_module._macd_rsi_read(config, state, bar_stage, at)
    assert cyc.decision is None and "money gate" in cyc.note and "prod" in cyc.note
    paper = {**config, "profile": "paper"}
    assert app_module._macd_rsi_read(paper, state, bar_stage, at).decision is not None


def test_the_switch_off_still_proposed_or_recorded_a_trade(tmp_path, call_tape):
    app = _app(tmp_path, call_tape, env={"TBOT_MACD_RSI_ENABLED": "false"})
    try:
        k = call_tape.fires_at
        result = app.run_once(_utc(now_after_close(DAY, k, 30)))
        assert not _macd_orders(result)
        assert _rows(app) == [], "a switched-off strategy wrote a bar row"
        assert app.macd_rsi.log.fires_on(DAY) == 0
        state = app.dashboard.macd_rsi
        assert state["enabled"] is False and "macd_rsi_enabled" in state["switch_why"]
        assert app.engine.macd_rsi_exit is None and app.engine.macd_rsi_take_profit is None
        assert app.engine.exit_rules.macd_rsi_exit_enabled is False
    finally:
        app.close()


def test_the_bars_were_not_the_webull_book_and_the_rule_read_another_provider(tmp_path, call_tape):
    app = _app(tmp_path, call_tape, bars_on=False)
    try:
        k = call_tape.fires_at
        result = app.run_once(_utc(now_after_close(DAY, k, 30)))
        assert not _macd_orders(result) and _rows(app) == []
        assert "not 'on'" in app.dashboard.macd_rsi["switch_why"]
    finally:
        app.close()


def test_a_macd_rsi_cooloff_was_not_held_after_its_own_sale(tmp_path, call_tape):
    app = _app(tmp_path, call_tape)
    try:
        k = call_tape.fires_at
        at = now_after_close(DAY, k, 30)
        occ = "TSLA261023C00402000"
        app.macd_rsi.log.note_entry(DAY, signal_key="x|call", occ=occ,
                                    filled_at=at - dt.timedelta(minutes=40), side="call", qty=1)
        # a sale of a lot of ANOTHER contract starts no cool-off
        assert not app.macd_rsi.log.note_sale(DAY, "TSLA261023P00398000",
                                              at - dt.timedelta(minutes=5))
        assert app.macd_rsi.log.note_sale(DAY, occ, at - dt.timedelta(minutes=5))
        result = app.run_once(_utc(at))
        assert not _macd_orders(result)
        assert any("cool-off" in e for e in result.errors), result.errors
    finally:
        app.close()


# ---------------------------------------------------------------------------- R17 stays
def test_the_r17_blackout_refusal_was_not_recorded(tmp_path, call_tape):
    # `full`: the refusal is recorded when R17 refuses. The paper default is now `same_day`
    # (R17-SAME-DAY, 19 Oct 2026), which admits this order; the twin below holds that mode.
    tape = retarget(call_tape, BLACKOUT_DAYS)
    day = BLACKOUT_DAYS[-1]
    app = _app(tmp_path, tape, expiry=dt.date(2026, 10, 30),
               env={"TBOT_EARNINGS_BLACKOUT_MODE": "full"})
    try:
        result = app.run_once(_utc(now_after_close(day, tape.fires_at, 30)))
        assert not _macd_orders(result), "the earnings blackout let a MACD/RSI order through"
        row = next(r for r in store.read_day(app.conn, day) if r["status"] == "signal")
        assert row["outcome"].startswith("refused-by-") and "R17" in row["outcome"], row["outcome"]
        assert row["occ_symbol"] and "R17" in (row["outcome_detail"] or "")
        assert app.macd_rsi.log.fires_on(day) == 0
    finally:
        app.close()


def test_the_macd_rsi_lot_opened_in_the_blackout_was_still_open_after_the_flatten(
        tmp_path, call_tape):
    """R17-SAME-DAY, through ``build()``: on Tue 20 Oct (inside the earnings blackout) the paper
    default admits the MACD/RSI order, the row says it filled, and the lot is flat after the
    session-end flatten (15:30 ET on the day before a release) -- so it is never held through
    Wednesday's report. The contract expires after the report (30 Oct), which the spanning half
    would have refused had it not been lifted for the same-day window."""
    tape = retarget(call_tape, BLACKOUT_DAYS)
    day = BLACKOUT_DAYS[-1]
    app = _app(tmp_path, tape, expiry=dt.date(2026, 10, 30))
    try:
        result = app.run_once(_utc(now_after_close(day, tape.fires_at, 30)))
        assert _macd_orders(result), f"the same-day window did not admit the order: {result.errors}"
        row = next(r for r in store.read_day(app.conn, day) if r["status"] == "signal")
        assert row["outcome"] == "filled", row
        assert app.engine.portfolio.open_positions, "the fixture bought nothing"
        # The one-hour hold limit sells it long before the flatten when the trend is not with it
        # (here at 15:29, "held 4.2 trading hours against a 1.0h limit"); the flatten is the
        # backstop, and 15:31 is after it starts on this day. Either way it is flat by then.
        for hh, mm in ((15, 29), (15, 31)):
            app.run_once(_utc(dt.datetime.combine(day, dt.time(hh, mm), tzinfo=ET)))
        assert not app.engine.portfolio.open_positions, (
            "the MACD/RSI lot was still open after the 15:30 flatten the day before the report")
    finally:
        app.close()


def test_a_cycle_the_proposer_never_reached_left_no_row(tmp_path, call_tape):
    app = _app(tmp_path, call_tape, warm=False)          # the ladder is still halted: no proposer
    try:
        k = call_tape.fires_at
        app.run_once(_utc(now_after_close(DAY, k, 30)))
        row = next(r for r in _rows(app) if r["status"] == "signal")
        assert row["outcome"].startswith("blocked:the desk did not reach the proposer"), row
    finally:
        app.close()


# ---------------------------------------------------------------------------- min_dte
def test_a_macd_rsi_order_bought_an_expiry_shorter_than_its_minimum(tmp_path, call_tape):
    app = _app(tmp_path, call_tape, expiry=NEAR_EXPIRY)         # only a 3-day expiry is listed
    try:
        k = call_tape.fires_at
        result = app.run_once(_utc(now_after_close(DAY, k, 30)))
        assert not _macd_orders(result), "bought an expiry under macd_rsi_min_dte"
        row = next(r for r in _rows(app) if r["status"] == "signal")
        assert row["outcome"] == "no-contract" and "min_dte 5" in row["outcome_detail"], row
        assert any("min_dte" in e for e in result.errors), result.errors
    finally:
        app.close()


def test_the_min_dte_filter_changed_the_drives_pick(tmp_path, call_tape):
    # The drive, with MACD/RSI on and its min_dte at the maximum, picks exactly what it picks with
    # MACD/RSI off: the filter belongs to this strategy's selection only.
    picks = []
    for env in ({"TBOT_MACD_RSI_ENABLED": "false"},
                {"TBOT_MACD_RSI_ENABLED": "true", "TBOT_MACD_RSI_MIN_DTE": "30"}):
        app = _app(tmp_path / str(len(picks)), call_tape, env=env, expiry=NEAR_EXPIRY,
                   drive=True, bars_on=False,
                   warm_from=app_module.session_for(DAY).open.astimezone(ET)
                   + dt.timedelta(minutes=1))
        try:
            session = app_module.session_for(DAY)
            from tbot.data.bars import Bar
            app.dashboard.intraday = BarSeries("TSLA", "5m", [
                Bar(ts=session.open, open=400.0, high=403.0, low=400.0, close=403.0, volume=1e6)])
            result = app.run_once(_utc(now_after_close(DAY, 0, 30)))      # 09:35:30
            picks.append(sorted((o.intent.meta["strategy"], o.intent.legs[0].quote.occ_symbol)
                                for o in result.orders))
        finally:
            app.close()
    assert picks[0] == picks[1], picks
    assert any(s == "opening_drive" for s, _ in picks[0]), "the drive never fired; test is empty"


# ---------------------------------------------------------------------------- J0: nothing else moved
def _intent_keys(intents):
    return sorted((i.meta.get("strategy"), i.legs[0].quote.occ_symbol, i.limit_price,
                   i.quantity) for i in intents)


def test_the_drive_and_the_signal_desk_changed_when_macd_rsi_was_on(tmp_path, call_tape, snapshot):
    """A differential: the drive's and the desk's intents on the recorded Cboe book and on a
    constructed chain, with the strategy absent, switched off, and on (reading a chart that signals
    on the constructed chain)."""
    from tbot.app import _make_proposer, build

    at = dt.datetime(2026, 9, 3, 9, 31, 49, tzinfo=ET)
    results = {}
    for mode in ("absent", "off", "on"):
        app = build({"TBOT_DATA_DIR": str(tmp_path / mode), "TBOT_DRY_RUN": "true",
                     "TBOT_MACD_RSI_ENABLED": "false" if mode != "on" else "true"})
        try:
            from tbot.data.bars import Bar
            session = app_module.session_for(at.date())
            app.dashboard.intraday = BarSeries("TSLA", "5m", [
                Bar(ts=session.open, open=400.0, high=402.0, low=400.0, close=402.0,
                    volume=500_000)])
            app.dashboard.regime = None
            snap = dataclasses.replace(snapshot, ingest_ts=(at + dt.timedelta(minutes=15))
                                       .astimezone(dt.UTC))
            propose = _make_proposer(
                app.config, app.dashboard, app.dashboard.opening_drive_log,
                macd_rsi=None if mode == "absent" else app.macd_rsi)
            result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
            intents = propose(snap, [], result)
            non_macd = [i for i in intents if i.meta.get("strategy") != STRATEGY]
            results[mode] = (_intent_keys(non_macd),
                             [e for e in result.errors if not e.startswith("macd_rsi")])
        finally:
            app.close()
    assert results["absent"][0], "the drive and the desk proposed nothing: the differential is empty"
    assert results["absent"] == results["off"] == results["on"]


def test_the_existing_proposers_were_edited_by_the_macd_rsi_build():
    from tbot.shadow_learning.compute import opening_drive, signal_desk

    sources = {
        "select_contract": inspect.getsource(opening_drive.select_contract),
        "read_drive": inspect.getsource(opening_drive.read_drive),
        "DriveFilter": inspect.getsource(opening_drive.DriveFilter),
        "propose_signal_desk": inspect.getsource(signal_desk.propose_signal_desk),
        "_opening_drive_intents": inspect.getsource(app_module._opening_drive_intents),
    }
    digests = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in sources.items()}
    assert digests == BASE_DIGESTS, (
        "an existing proposer changed. If that edit is intentional, update BASE_DIGESTS in "
        f"the same commit: {digests}")


BASE_DIGESTS: dict[str, str] = {
    # sha256 of each existing proposer function's source at the base commit ac71dd1, taken before
    # the MACD/RSI build touched anything. An intentional edit to one of them updates its digest in
    # the same commit. FRIDAY-MODE (19 Oct 2026) edited three on purpose and updated their digests here:
    # `select_contract` and `DriveFilter` (the rich-expiry skip refuses an expiry with no reading; the
    # float in force reaches the budget) and `_opening_drive_intents` (the float is handed to
    # `drive_budget`, `select_contract` and `drive_funnel`). The MACD/RSI build's own claim -- it edited
    # none of them -- is unchanged: `read_drive` and `propose_signal_desk` still match the base commit.
    # TREND-STRENGTH (29 Oct 2026) edited `read_drive` on purpose: it now also computes and
    # threads a record-only ADX reading alongside the existing chart verdict, from the same
    # five-minute series, and updated its digest here. `propose_signal_desk` still matches.
    # TREND-STRENGTH-LOG (5 Nov 2026) edited `_opening_drive_intents` on purpose: it now also
    # logs the record-only ADX reading the same way `_log_chart_verdict` already logs the chart
    # verdict (one new `_log_trend_reading` call, no behaviour change), and updated its digest
    # here. Every other function above still matches.
    # RAW-FEATURE-CAPTURE (7 Nov 2026) edited `_opening_drive_intents` on purpose: the order's
    # own `meta["drive"]` now also carries the trend reading's ADX value (nested under a new
    # `"trend"` key, absent rather than None when `reading.trend` is None, same convention as
    # `"chart"` beside it), so the raw-feature sibling table stops discarding it. No decision
    # changes; only a new, additive meta key. Every other function above still matches.
    # OPENING-DRIVE-SHADOW-GAP (9 Nov 2026) edited `_opening_drive_intents` on purpose: the
    # confidence gate now stages a record-only counterfactual (`_stage_confidence_refusal`)
    # before its own `return []`, so the 11-day gap this fixed (the gate refusing every cycle
    # with nothing ever reaching `shadow_prediction`) cannot reopen silently. No decision
    # changes; the real `return []` is untouched. Every other function above still matches.
    # DRIVE-EARN-BACK (11 Nov 2026) edited `_opening_drive_intents` on purpose: the confidence
    # gate's `return []` is now bypassed when, and only when, the operator has set
    # `opening_drive_earn_back_override` true by hand -- never written by any nightly job.
    # Every other function above still matches.
    # SEGREGATION Group G (12 Nov 2026) edited `_opening_drive_intents`'s comments only: the
    # earn-back module they name moved to `tbot.shadow_learning.learning.drive_earn_back`. Compared
    # with the base tree, the shadow_learning path segment removed, the function is identical.
    # SIGNAL-DESK-MAXIMAL-CAPTURE (13 Nov 2026) edited `propose_signal_desk` on purpose: a new
    # `decision_features_out` out-parameter (the `readings_out` pattern, reused rather than a
    # second mechanism) collects one dict per directional reading -- the chart/gamma reading
    # behind it, and the fired OrderIntent's own quote/underlying age when one fires -- for
    # `signal_desk_decision_features`, written once a cycle by
    # `Application._record_signal_readings`. No decision changes: every existing report line,
    # `readings_out` entry, and returned intent is unchanged. Every other function above still
    # matches.
    # CONSOLE-RELIABILITY (13 Nov 2026) edited `propose_signal_desk` on purpose: the per-signal
    # call to `reading_for` now also passes `mean_reversion_rsi_low`/`_high`/`macd_cross_floor`,
    # read from the live config, so signal_desk's own first two real tunable parameters
    # (`tier_promotion.TUNABLE_KEYS["signal_desk"]`) actually reach the signal that reads them.
    # No other decision changes; every existing report line, `readings_out` entry, and returned
    # intent is unchanged for the un-tuned (default) case. Every other function above still
    # matches.
    # DESK-SHADOW-BAR (18 Nov 2026, item 19) edited `propose_signal_desk` on purpose: two new
    # keyword-only out-parameters (`shadow_out`, `shadow_bar`) stage a plain record of a view whose
    # contract score sits between the shadow bar and the shared act bar, so the recorder can write a
    # `<tag>_below_bar` what-if row after the tick. The branch is contained (a fault is a
    # DeskShadowFault record) and never changes the returned intents or note: the same readings with
    # the switch on and off give identical intents (tests/test_desk_shadow_bar.py). Every other
    # function above still matches.
    # S-C7 (21 Nov 2026) edited `propose_signal_desk` on purpose: a record-only list of
    # `DeskSilence` entries (one per signal per cycle: a reading, off, an error, or why the signal read
    # nothing) is built beside the loop and staged AFTER the what-if views in `shadow_out`, only
    # when `shadow_out` is given and the money gate is open. It adds nothing to the returned intents,
    # the note, `readings_out` or `decision_features_out`: the same readings with the record on and
    # off give identical results (tests/test_signal_desk_silence.py). Every other function above
    # still matches.
    # F10 (24 Nov 2026) edited `propose_signal_desk` on purpose: a record-only list of `DeskFate` entries (one per
    # directional reading that is not staged as a what-if view: cleared and held, no contract and the furthest stage a
    # candidate reached, under the shadow bar, a fault of the what-if branch) is built beside the loop and staged AFTER
    # the silence entries in `shadow_out`, only when `shadow_out` and a shadow bar are given and the money gate is open;
    # `_best_intent` gets an optional list it only appends to. It adds nothing to the returned intents, the note,
    # `readings_out` or `decision_features_out`: the same readings with the record on and off give identical results
    # (tests/test_a_desk_reading_left_no_row_and_no_reason.py, 6,048 calls). Every other function above still matches.
    # DRIVE-LOCK (21 Nov 2026) edited `_opening_drive_intents` on purpose: the one call of `earned_confidence` now also
    # passes `judged=`, the last record the drive reached the sample floor with (`Calibration.judged_at_floor`), so a path
    # judged at 30 windows or more and refused is not returned to its prior by a later count under 30. It can only keep a
    # refusal; nothing else in the function changed. Every other function above still matches.
    # DRIVE-LOCK fix round (22 Nov 2026): the same call also passes `judged_unreadable=_drive_lock_unreadable(state)`, the
    # cause the learning loop gives when it could not read the stored judgement state (the lock then fails closed). One
    # more keyword; nothing else in the function changed.
    # ARMS-WHILE-REFUSED (24 Nov 2026) edited `_opening_drive_intents` on purpose: the confidence gate's refusal
    # branch now also calls `_stage_arms_for_refusal` (record-only: it stages the opening drive's arms N0, L1 and L2
    # as shadow rows, once per session and direction) right after `_stage_confidence_refusal` and before the same
    # `return []`, because the one call of `_stage_arms` sits below that gate and the drive has been refused since
    # 29 Oct. No decision changes; the cycle still returns no intent. Every other function above still matches.
    "select_contract": "751e1a7af8a1c2fe3ae83d4fd89dc77b9438d54af9b1a862d6cdea71d7ec5f90",
    "read_drive": "300f6759cfd62c92bdea96adde1793169c440993fc47672862d3547c8e0ae6b5",
    "DriveFilter": "fdf118a46b65aec72c8caed75d68b0fdb0f18e6639f8edf46dac8c9c6f6d16b4",
    "propose_signal_desk": "bb097d75af5ee29feda516a8b3069bdc7534bed35c3884463c55ad84611391fc",
    "_opening_drive_intents": "77de7127b51ff0d78f41cb49344d5f5e54a89ee10ed906f9395c6a4362514ee6",
}


def test_the_macd_rsi_proposer_raised_into_the_cycle(tmp_path, call_tape, monkeypatch):
    app = _app(tmp_path, call_tape)
    try:
        def boom(*a, **k):
            raise RuntimeError("the strategy blew up")

        monkeypatch.setattr(app_module, "_macd_rsi_intents", boom)
        k = call_tape.fires_at
        result = app.run_once(_utc(now_after_close(DAY, k, 30)))
        assert result is not None
        assert any("macd_rsi: RuntimeError" in e for e in result.errors), result.errors
    finally:
        app.close()


def test_a_macd_rsi_recorder_that_raised_escaped_the_cycle(tmp_path, call_tape, monkeypatch):
    """CLAUDE.md section 6: "A cycle never raises." Verifier G2 (mutant M17: the ``try`` around
    ``self._record_macd_rsi(result)`` in ``run_once`` removed).

    The recorder is record-only, so its failure must cost nothing: the cycle returns its result, the
    order the strategy proposed on this very cycle is still there, every stage after the recorder
    still runs, the failure is written to the log with its traceback, and the NEXT cycle runs too.
    Before this test only the proposer's raise (above) was held; a bare call to the recorder passed.
    """
    app = _app(tmp_path, call_tape)
    # `build()` reconfigures the root logger and drops caplog's handler, so listen on the app's own.
    seen: list[logging.LogRecord] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record)

    keep = _Keep(level=logging.ERROR)
    app_module.log.addHandler(keep)
    try:
        ran_after = []
        for stage in ("_run_macd_rsi_watcher", "_settle_postmortems", "_record_observability",
                      "_record_refusals", "_run_lab", "_learn"):
            real = getattr(app, stage)

            def spy(*a, _real=real, _stage=stage, **k):
                ran_after.append(_stage)
                return _real(*a, **k)

            monkeypatch.setattr(app, stage, spy)

        def boom(self, result):
            raise RuntimeError("the MACD/RSI recorder blew up")

        monkeypatch.setattr(app_module.Application, "_record_macd_rsi", boom)
        k = call_tape.fires_at
        result = app.run_once(_utc(now_after_close(DAY, k, 30)))
        again = app.run_once(_utc(now_after_close(DAY, k, 90)))
        assert result is not None and again is not None, "a cycle did not return a result"
        assert _macd_orders(result), "the recorder's failure took the strategy's order with it"
        stages = ["_run_macd_rsi_watcher", "_settle_postmortems", "_record_observability",
                  "_record_refusals", "_run_lab", "_learn"]
        missing = [s for s in stages if s not in ran_after]
        assert not missing, f"a stage after the recorder did not run: {missing}"
        assert ran_after.count("_learn") == 2, "the cycle after the failure did not run to its end"
        failed = [r for r in seen if "MACD/RSI recorder failed; cycle unaffected" in r.getMessage()]
        assert len(failed) == 2, [r.getMessage() for r in seen]
        assert all(r.levelno == logging.ERROR and r.exc_info and r.exc_info[0] is RuntimeError
                   for r in failed), "the failure was logged without its traceback"
    finally:
        app_module.log.removeHandler(keep)
        app.close()


def test_a_sign_typo_on_the_macd_rsi_fire_count_let_ten_entries_through(tmp_path, call_tape):
    """Verifier B1 (mutant M43), end to end: the same typo through ``build()`` and a real signal.

    ``TBOT_MACD_RSI_MAX_FIRES_PER_DAY=-2`` is kept as written by the loader, because a count in
    ``_CEILINGS`` must refuse rather than loosen. The proposer then reads it through
    ``profile_from_config``: the cap is 0, a signal is not ordered, and the refusal says
    ``fires cap (0 of 0 today)``. If an unreadable count loaded the shipped ten, the order would go out.
    """
    app = _app(tmp_path, call_tape, env={"TBOT_MACD_RSI_MAX_FIRES_PER_DAY": "-2"})
    try:
        assert app.config["macd_rsi_max_fires_per_day"] == -2
        k = call_tape.fires_at
        result = app.run_once(_utc(now_after_close(DAY, k, 30)))
        assert not _macd_orders(result), "a sign typo on the fire count still let an entry through"
        assert any("fires cap (0 of 0 today)" in e for e in result.errors), result.errors
        assert app.macd_rsi.log.fires_on(DAY) == 0
    finally:
        app.close()


# ---------------------------------------------------------------------------- grading
def test_a_signal_was_graded_on_the_signal_bar_instead_of_the_next(tmp_path, call_tape):
    app = _app(tmp_path, call_tape, warm=False)
    try:
        k = call_tape.fires_at
        close_k = bucket_close(DAY, k)
        bar_ts = close_k - FIVE
        store.record_bar(app.conn, day=DAY, bar_ts=bar_ts, closes_at=close_k,
                         status="signal", side="put", reason="r", cycle_at=close_k)
        # The tape the app reads must run on past the signal bar, to the horizon.
        full = one_minute(tape_through(call_tape, len(call_tape.full_today) - 1))
        by_ts = {b.ts: b for b in full}
        fill, later = by_ts[close_k], by_ts[close_k + dt.timedelta(minutes=30)]
        app.bar_stage.trading_series = lambda interval, now=None: BarSeries(
            "TSLA", "1m", served_at(full, now))
        at = close_k + dt.timedelta(minutes=45)
        app._grade_macd_rsi(_utc(at))
        row = next(r for r in _rows(app) if r["side"] == "put")
        assert row["fill_px"] == pytest.approx(fill.open), "graded from the signal bar's own price"
        assert row["und_30m"] == pytest.approx(later.open)
        assert row["ret_30m_bp"] == pytest.approx(-(later.open / fill.open - 1.0) * 1e4)  # a put
        assert row["grade_30m"] == "done" and row["grade_60m"] is None   # 60 m not yet due
        # the horizon past the close is NA, never zero
        late_bar = bucket_close(DAY, 75) - FIVE
        store.record_bar(app.conn, day=DAY, bar_ts=late_bar,
                         closes_at=late_bar + FIVE, status="signal", side="call", reason="r",
                         cycle_at=late_bar)
        app._grade_macd_rsi(_utc(late_bar + dt.timedelta(hours=2)))
        r2 = next(r for r in _rows(app) if r["side"] == "call")
        assert r2["grade_30m"] == "NA" and r2["grade_60m"] == "NA" and r2["und_30m"] is None
    finally:
        app.close()


# ---------------------------------------------------------------------------- the exit hooks
def _position(occ: str, filled_at: dt.datetime, qty: int = 1) -> Position:
    return Position(occ_symbol=occ, quantity=qty, avg_cost=1.0, opened_at=filled_at,
                    lots=(Lot(quantity=qty, price=1.0, filled_at=filled_at, venue="sim"),))


def test_the_indicator_exit_sold_a_lot_another_strategy_opened(tmp_path, call_tape):
    app = _app(tmp_path, call_tape, warm=False)
    try:
        at = now_after_close(DAY, call_tape.fires_at, 30)
        mine = _position("TSLA261023C00402000", at - dt.timedelta(minutes=2))
        drive_lot = _position("TSLA261023P00398000", at - dt.timedelta(minutes=2))
        app.macd_rsi.log.note_entry(DAY, signal_key="k|call", occ=mine.occ_symbol,
                                    filled_at=mine.opened_at, side="call", qty=1)
        exit_hook = app.engine.macd_rsi_exit
        tp_hook = app.engine.macd_rsi_take_profit
        assert exit_hook is not None and tp_hook is not None
        assert exit_hook(drive_lot, _utc(at)) is None, "read another strategy's lot"
        assert tp_hook(drive_lot) is None, "the thirty-dollar target reached a drive lot"
        verdict = exit_hook(mine, _utc(at))
        assert verdict is not None and verdict.fired in (True, False, None)
        assert tp_hook(mine) == pytest.approx(30.0)
        # a lot with a second lot another strategy opened is not read either
        mixed = dataclasses.replace(mine, lots=(*mine.lots, Lot(
            quantity=1, price=1.0, filled_at=at - dt.timedelta(minutes=1), venue="sim")))
        assert tp_hook(mixed) is None and exit_hook(mixed, _utc(at)) is None
    finally:
        app.close()


# ---------------------------------------------------------------------------- what the operator reads
def test_the_boot_line_hid_the_decision(caplog):
    from tbot.config import load_config

    config = load_config({})
    with caplog.at_level(logging.INFO):
        line = app_module._report_macd_rsi(config, dict(config), {}, {}, bar_stage_mode="on")
    # LEARN-8 (20 Nov 2026): at the shipped default `macd_rsi_mode` is shadow, so the line says SHADOW and
    # sends no order; the paper wording and the R17 sentence are for act mode.
    for needle in ("SHADOW", "NOT a measured edge", "set macd_rsi_enabled to false",
                   "macd_rsi_take_profit_dollars=", "macd_rsi_min_dte=", "[default]"):
        assert needle in line, needle
    acting = {**config, "macd_rsi_mode": "act"}
    act_line = app_module._report_macd_rsi(acting, dict(acting), {}, {}, bar_stage_mode="on")
    for needle in ("PAPER", "R17"):
        assert needle in act_line, needle
    caplog.clear()
    with caplog.at_level(logging.ERROR):
        app_module._report_macd_rsi(config, dict(config), {}, {}, bar_stage_mode="shadow")
    assert "has no bars to read" in caplog.text
    off = app_module._report_macd_rsi({**config, "macd_rsi_enabled": False}, dict(config), {}, {},
                                      bar_stage_mode="on")
    assert "OFF" in off


def test_the_signal_window_started_at_the_wrong_bar(tmp_path, call_tape):
    # The operator's window opens at the first closed five-minute bar, 09:35 ET (warm-up is carried
    # from the previous sessions), and runs to 15:00.
    app = _app(tmp_path, call_tape, warm=False)
    try:
        at = now_after_close(DAY, 0, 30)
        app.run_once(_utc(at))
        state = app.dashboard.macd_rsi
        assert state["params"]["window"] == "09:35-15:00 ET", state["params"]
    finally:
        app.close()


def test_an_old_unreachable_signal_starved_the_new_ones(tmp_path):
    from tbot.storage import db

    conn = db.connect(tmp_path / "t.sqlite3")
    db.migrate(conn)
    now = dt.datetime(2026, 11, 19, 11, 30, tzinfo=ET)
    old_bar = now - dt.timedelta(days=3)
    new_bar = now - dt.timedelta(minutes=40)
    for bar in (old_bar, new_bar):
        store.record_bar(conn, day=bar.date(), bar_ts=bar, closes_at=bar + FIVE, status="signal",
                         side="call", reason="r", cycle_at=bar + FIVE)
        store.set_outcome(conn, day=bar.date(), bar_ts=bar, outcome="proposed",
                          occ_symbol="TSLA261125C00402000", entry_ask=2.02)
    # the old row's contract bid was never caught inside its ten-minute window: it can never be graded
    kept = store.ungraded_signals(conn, since=now - dt.timedelta(days=2))
    assert [r["bar_ts"] for r in kept] == [new_bar.astimezone(dt.UTC).isoformat()]
    assert len(store.ungraded_signals(conn)) == 2         # without a bound both would be listed
