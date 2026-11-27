"""The entry record, through the REAL proposer (LONG-TERM-ENTRY-RECORD, 24 Nov 2026).

Driven through ``app._long_term_intents`` with the harness of
``tests/test_long_term_bought_whatever_direction_the_opening_drive_read.py``. The mistakes they guard: the record
changing what ``long_term`` buys (an order, a limit, a note), asking the bar book a second time, a fault in it costing
the live intent, a NaN reaching the payload, the gate-first alternatives carrying the live pick's record, a re-priced
order losing it, another cycle's reading recorded as this one's, a stub with no chart breaking it, and a switch that is
not the real boolean building it.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
from types import SimpleNamespace

import pytest

import tbot.app as app_module
import tbot.learning.long_term_entry_readings as readings_module
import tbot.paper_trading.compute.long_term_entry_record as record_module
from tbot.app import _long_term_intents
from tbot.compute.regime import Extension, Momentum, Regime
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.web.api import DashboardState
from tests._entry_read_support import OPEN, Reads, build, candidate, read_of, result_of
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import (
    AT,
    CALL,
    DAY,
    PUT,
    StubBarStage,
    tape,
)
from tests.test_long_term_compute import one_minute_bars
from tests.test_risk_rules import quote

KEY = "long_term_entry_record_enabled"
GF = "long_term_gate_first_shadow_enabled"


def _snapshot(quotes=None, spot=400.0) -> ChainSnapshot:
    return ChainSnapshot(source="webull_chain", snapshot_ts=AT, ingest_ts=AT, spot=spot,
                         quotes=list(quotes or [CALL, PUT]))


def _drive(at=AT, **kw):
    chart = SimpleNamespace(state="veto", failed=("macd", "ema"), mode="record", rsi=62.5, macd_hist=-0.31)
    base = dict(direction="down", fires=True, at=at, chart=chart, trend=SimpleNamespace(adx=24.4))
    base.update(kw)
    return SimpleNamespace(**base)


def _macd(at=AT):
    reading = SimpleNamespace(state="ok", rsi=44.1, rsi_prev=47.9, hist=-0.2, hist_prev=0.05, adx=21.0,
                              bar_ts=dt.datetime(2026, 11, 10, 9, 55, tzinfo=AT.tzinfo))
    return SimpleNamespace(at=at, decision=SimpleNamespace(status="signal", side="put", reading=reading),
                           outcome="proposed", note=None)


def _view():
    chart = Regime(momentum=Momentum.FALLING, extension=Extension.NEUTRAL, rsi=48.0, macd_line=-0.4,
                   macd_signal=-0.1, macd_histogram=-0.3, bars_used=40, just_crossed="down", source="webull")
    return SimpleNamespace(chart=chart)


class _History:
    def __init__(self, rank=0.88, n=26):
        self.calls = []
        self.rank_value, self.n = rank, n

    def rank(self, source, at, atm_iv):
        self.calls.append((source, at, atm_iv))
        return {"atm_iv_rank": self.rank_value, "atm_iv_prior_n": self.n, "atm_iv_prior_min": 0.4,
                "atm_iv_prior_max": 0.6, "atm_iv_rank_window_min": 5}


def _run(*, overrides=None, stage=None, drive=None, view=None, macd=None, history=None, quotes=None, spot=400.0,
         last=401.0):
    config = {**load_config({"TBOT_LONG_TERM_ENABLED": "true"}), **(overrides or {})}
    state = DashboardState()
    if drive is not None:
        state.opening_drive = drive
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    stage = stage if stage is not None else tape(DAY, AT, last)
    intents = _long_term_intents(_snapshot(quotes, spot), result, config=config, state=state,
                                 log=LongTermLog(path=None), asof=DAY, bar_stage=stage, view=view, macd_cycle=macd,
                                 iv_history=history)
    return intents, result, stage


def _without_record(intent):
    lt = {k: v for k, v in intent.meta["long_term"].items() if k != "entry_record"}
    return dataclasses.replace(intent, meta={**intent.meta, "long_term": lt})


def test_the_record_rides_on_the_intent_with_every_group():
    intents, _, _ = _run(drive=_drive(), view=_view(), macd=_macd(), history=_History())
    assert len(intents) == 1
    record = intents[0].meta["long_term"]["entry_record"]
    # "reach" is the fifth group (REACHABLE-RANGE, option B, 26 Nov 2026): additive, the version stays 1
    assert set(record) == {"v", "at", "basis", "tape", "needed", "iv", "readings", "reach"} and record["v"] == 1
    assert record["tape"]["open_px"] == 400.0 and record["tape"]["last_close"] == 401.0
    assert record["tape"]["from_open"] == pytest.approx(0.0025) and record["tape"]["minutes_since_open"] == 30.0
    assert record["needed"]["spot"] == 400.0 and record["needed"]["bid"] == CALL.bid
    assert record["needed"]["tp_fraction"] == 0.15 and record["needed"]["stop_fraction"] == pytest.approx(0.20)
    assert record["iv"]["atm_iv_rank"] == 0.88 and record["iv"]["atm_iv_prior_n"] == 26
    assert record["readings"]["drive"]["state"] == "veto" and record["readings"]["drive"]["failed"] == ["macd", "ema"]
    assert record["readings"]["drive"]["adx"] == pytest.approx(24.4) and record["readings"]["drive"]["same_cycle"] is True
    assert record["readings"]["macd_rsi"]["side"] == "put" and record["readings"]["macd_rsi"]["outcome"] == "proposed"
    assert record["readings"]["macd_rsi"]["rsi"] == pytest.approx(44.1)
    assert record["readings"]["regime"]["momentum"] == "falling" and record["readings"]["regime"]["just_crossed"] == "down"
    assert "why" in record["readings"]["donchian"]


def test_the_record_with_nothing_handed_in_still_says_what_it_can():
    """No view, no MACD/RSI cycle, no IV history, no drive: every group says why, the tape and the needed move are there."""
    intents, _, _ = _run()
    record = intents[0].meta["long_term"]["entry_record"]
    assert record["iv"]["why"] == "no IV history was given" and record["iv"]["atm_iv_rank"] is None
    assert record["readings"]["drive"]["why"] and record["readings"]["macd_rsi"]["why"] and record["readings"]["regime"]["why"]
    assert record["needed"]["needed_target_usd"] is not None and record["tape"]["from_open"] is not None


def test_the_entry_record_changed_what_long_term_bought():
    """Same intents, same notes, record on or off, under every fixture of the drive-direction test (including a drive that
    says the opposite) and with every reading handed in: the one difference is the one new key."""
    fixtures = [
        dict(stage=None, drive=_drive(direction="down")),                               # tape up, drive down
        dict(stage=None, drive=None),
        dict(stage=None, drive=SimpleNamespace(direction="up", fires=True)),            # the old guard test's stub
        dict(last=399.0, drive=_drive(direction="up")),                                 # tape down, drive up
        dict(last=401.0, drive=_drive(), view=_view(), macd=_macd(), history=_History()),
        dict(last=400.2, drive=_drive()),                                               # inside the threshold: no order
    ]
    for fx in fixtures:
        on, on_result, _ = _run(overrides={KEY: True}, **fx)
        off, off_result, _ = _run(overrides={KEY: False}, **fx)
        assert [i.meta["long_term"].get("entry_record") is not None for i in on] == [True] * len(on)
        assert [_without_record(i) for i in on] == off, fx
        assert on_result.errors == off_result.errors, fx
        assert all("entry_record" not in i.meta["long_term"] for i in off)


def test_the_entry_record_asked_the_bar_book_a_second_time():
    """The tape is passed on from the direction read: one ask, at the cycle's own clock, record on or off."""
    for switch in (True, False):
        _, _, stage = _run(overrides={KEY: switch}, drive=_drive())
        assert stage.asked == [("1m", AT)], (switch, stage.asked)


def test_the_record_was_built_from_a_second_tape():
    """The record's tape is the series the direction read used: hand the proposer a tape whose newest close differs from
    any other and read it back."""
    stage = StubBarStage(one_minute_bars(DAY, [400.0] * 29 + [403.25]))
    intents, _, _ = _run(stage=stage)
    assert intents[0].meta["long_term"]["entry_record"]["tape"]["last_close"] == 403.25


@pytest.mark.parametrize("value", [False, 1, "true", None])
def test_the_record_was_built_with_a_switch_that_is_not_the_real_boolean(value):
    intents, _, _ = _run(overrides={KEY: value})
    assert len(intents) == 1 and "entry_record" not in intents[0].meta["long_term"], value


def test_the_record_is_off_by_default_only_when_the_row_says_so():
    assert load_config({"TBOT_LONG_TERM_ENABLED": "true"})[KEY] is True


# ---------------------------------------------------------------------------------------------- readings


def test_a_reading_from_the_cycle_before_was_recorded_as_this_cycles():
    """A drive reading or a MACD/RSI cycle with another clock is not copied: it says so and carries no number."""
    before = AT - dt.timedelta(minutes=1)
    intents, _, _ = _run(drive=_drive(at=before), macd=_macd(at=before), view=_view())
    readings = intents[0].meta["long_term"]["entry_record"]["readings"]
    assert "another cycle" in readings["drive"]["why"] and set(readings["drive"]) == {"why"}
    assert "another cycle" in readings["macd_rsi"]["why"] and set(readings["macd_rsi"]) == {"why"}
    assert readings["regime"]["momentum"] == "falling"                      # the regime is this cycle's own view


def test_a_drive_reading_with_no_chart_broke_the_entry_record():
    """The stub of the old guard test has no `.chart` and no `.at`: it reads as no chart, never raises, and the intent is
    exactly the one without a record."""
    stub = SimpleNamespace(direction="up", fires=True)
    on, _, _ = _run(drive=stub)
    off, _, _ = _run(overrides={KEY: False}, drive=stub)
    assert [_without_record(i) for i in on] == off
    assert set(on[0].meta["long_term"]["entry_record"]["readings"]["drive"]) == {"why"}
    # with a clock but no chart (the move did not clear): its own reason
    no_chart = _drive(chart=None, trend=None)
    out, _, _ = _run(drive=no_chart)
    assert "never asked" in out[0].meta["long_term"]["entry_record"]["readings"]["drive"]["why"]


def test_the_macd_cycle_with_no_decision_said_why_it_read_nothing():
    cycle = SimpleNamespace(at=AT, decision=None, outcome="none", note="switched off in configuration (macd_rsi_enabled)")
    intents, _, _ = _run(macd=cycle)
    assert intents[0].meta["long_term"]["entry_record"]["readings"]["macd_rsi"] == {
        "why": "switched off in configuration (macd_rsi_enabled)"}


# ---------------------------------------------------------------------------------------------- faults


FAULTS = [
    ("tape", record_module, "session_context", lambda r: r["tape"] == {"fault": "RuntimeError: boom"}),
    ("needed", record_module, "needed_moves", lambda r: r["needed"] == {"fault": "RuntimeError: boom"}),
    ("window", record_module, "window_iv", lambda r: r["iv"] == {"fault": "RuntimeError: boom"}),
    ("drive", readings_module, "_drive",
     lambda r: r["readings"]["drive"] == {"fault": "RuntimeError: boom"} and r["readings"]["regime"].get("momentum")),
    ("regime", readings_module, "_regime",
     lambda r: r["readings"]["regime"] == {"fault": "RuntimeError: boom"} and r["readings"]["drive"].get("state")),
    ("atm", app_module, "recorder_atm_iv", lambda r: r == {"v": 1, "fault": "RuntimeError: boom"}),
    ("build", readings_module, "build_entry_record", lambda r: r == {"v": 1, "fault": "RuntimeError: boom"}),
]


@pytest.mark.parametrize(("name", "module", "attr", "says"), FAULTS, ids=[f[0] for f in FAULTS])
def test_a_fault_in_the_entry_record_cost_the_live_intent(monkeypatch, caplog, name, module, attr, says):
    """Each part made to raise: the intent is returned as it would have been (minus the record), the record says the
    fault, and the cause is logged once however many cycles hit it."""
    monkeypatch.setattr(record_module, "_FAULTS_LOGGED", set())
    monkeypatch.setattr(readings_module, "_FAULTS_LOGGED", set())

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    clean, _, _ = _run(overrides={KEY: False}, drive=_drive(), view=_view(), macd=_macd(), history=_History())
    monkeypatch.setattr(module, attr, boom)
    with caplog.at_level(logging.ERROR):
        hit, _, _ = _run(drive=_drive(), view=_view(), macd=_macd(), history=_History())
        again, _, _ = _run(drive=_drive(), view=_view(), macd=_macd(), history=_History())
    assert [_without_record(i) for i in hit] == clean and [_without_record(i) for i in again] == clean
    record = hit[0].meta["long_term"]["entry_record"]
    assert says(record), record
    assert len([r for r in caplog.records if "long_term entry record" in r.getMessage()]) == 1, "once per cause"


def test_a_failing_iv_history_cost_the_live_intent(caplog):
    class Broken:
        def rank(self, *_a):
            raise RuntimeError("history fault")

    clean, _, _ = _run(overrides={KEY: False})
    with caplog.at_level(logging.ERROR):
        hit, _, _ = _run(history=Broken())
    assert [_without_record(i) for i in hit] == clean
    assert hit[0].meta["long_term"]["entry_record"] == {"v": 1, "fault": "RuntimeError: history fault"}


def test_a_nan_reached_the_order_payload():
    """A book row with NaN greeks, IV and an infinite spot: the record's every number is finite or None and loads with
    ``allow_nan=False`` (the order payload is written with ``json.dumps``, which writes a bare ``NaN``)."""
    nan, inf = float("nan"), float("inf")
    pick = quote(occ_symbol=CALL.occ_symbol, expiry=CALL.expiry, strike=410.0, right="C", delta=0.35, bid=4.0,
                 ask=4.1, gamma=nan, theta=nan, vega=inf, iv=nan)
    intents, _, _ = _run(quotes=[pick, PUT], history=_History(rank=nan), spot=inf)
    record = intents[0].meta["long_term"]["entry_record"]
    back = json.loads(json.dumps(record, allow_nan=False))
    assert back["needed"]["method"] == "delta_only" and back["needed"]["gamma"] is None and back["needed"]["iv"] is None
    assert back["iv"]["atm_iv_rank"] is None


# ---------------------------------------------------------------------------------------- the other copies


def test_a_gate_first_alternative_carried_the_live_picks_entry_record():
    """The alternatives are built from the live pick's meta: they must NOT carry its record (it describes the live
    contract's greeks and needed move), and the live intent keeps its own."""
    many = [quote(occ_symbol=f"TSLA261208C00{410 + 5 * n}000", expiry=DAY + dt.timedelta(days=28),
                  strike=410.0 + 5 * n, right="C", delta=round(0.35 - 0.02 * n, 2), bid=4.00 - 0.1 * n,
                  ask=4.10 - 0.1 * n, open_interest=500) for n in range(5)]
    intents, result, _ = _run(overrides={GF: True}, quotes=many)
    assert "entry_record" in intents[0].meta["long_term"]
    alternatives = result.long_term_alternatives.intents
    assert len(alternatives) == 4
    for alt in alternatives:
        assert "entry_record" not in alt.meta["long_term"], alt.legs[0].quote.occ_symbol


def test_a_fresh_read_repriced_order_lost_its_entry_record():
    """The engine re-prices the entry off a fresh read with ``{**lt, ...}``: the record is kept, as it was built on the
    chain row (its ``basis`` says so), and ``entry_read`` carries the fresh numbers beside it."""
    cand = candidate()
    marker = {"v": 1, "basis": "chain_row", "needed": {"bid": 4.9}}
    lt = {**cand.meta["long_term"], "entry_record": marker}
    cand = dataclasses.replace(cand, meta={**cand.meta, "long_term": lt})
    reads = Reads([result_of(read_of(5.10, 5.20))])
    eng, venue, _pf = build(reads=reads, intents=[cand])
    eng.tick(OPEN)
    sent = venue.submitted[0][0].meta["long_term"]
    assert sent["entry_record"] == marker
    assert sent["entry_read"]["used"] is True and sent["entry_read"]["fresh_ask"] == 5.20


def test_the_switch_off_still_read_the_ledger():
    """The rollback must leave nothing running: with the switch off the IV history is not asked, so the ledger is not read
    (and no lock is taken) once an Eastern date. With it on, it is asked exactly once for the pick."""
    for value in (False, 1, "true", None):
        history = _History()
        intents, _, _ = _run(overrides={KEY: value}, history=history)
        assert len(intents) == 1 and history.calls == [], value
    history = _History()
    _run(history=history)
    assert len(history.calls) == 1 and history.calls[0][0] == "webull_chain"


def test_the_iv_rank_was_taken_at_a_clock_the_book_does_not_carry():
    """The rank is asked at the cycle's clock (the history is read by Eastern date and clock)."""
    history = _History()
    _run(history=history)
    assert history.calls[0][1] == AT
