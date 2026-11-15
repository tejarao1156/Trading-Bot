"""MarketDetailLog: the GEX-by-strike/flow-top/near-the-money-chain recorder
(MARKET-DETAIL-LOG, 9 Nov 2026 -- the operator's own words: "store all the
day-to-day data... all the GEX values and everything... so that in the future
we can use it").

Named after the ways this would go wrong quietly, mirroring
``tests/test_option_book.py``'s own convention: idempotency, restart-safety,
and "built AND called" are the three that matter most and sit at the bottom.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import pathlib

import pytest

import tbot.app as app_mod
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.storage.market_detail_log import MarketDetailLog, market_detail_payload

ASOF = dt.date(2026, 11, 9)
_EXPIRY = dt.date(2026, 11, 14)
# At spot 360.0 and the 8% band both the GEX and chain panels use, 330 and 400
# fall outside (|330-360|/360 = 8.33%, |400-360|/360 = 11.1%); 340/360/385 stay
# inside (5.6%, 0%, 6.9%).
_STRIKES = (330.0, 340.0, 360.0, 385.0, 400.0)
_IN_BAND = {340.0, 360.0, 385.0}


def _quote(strike: float, right: str, expiry: dt.date = _EXPIRY, **over) -> OptionQuote:
    base = dict(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=1.00, ask=1.10, bid_size=10, ask_size=10, last=1.05,
        volume=100, open_interest=1000, iv=0.45,
        delta=0.4 if right == "C" else -0.4, gamma=0.01, theta=-0.5, vega=0.2)
    base.update(over)
    return OptionQuote(**base)


def _book() -> list[OptionQuote]:
    return [_quote(s, r) for s in _STRIKES for r in ("C", "P")]


def _snap(quotes, **over) -> ChainSnapshot:
    base = dict(
        source="cboe_delayed",
        snapshot_ts=dt.datetime(2026, 11, 9, 15, 0, tzinfo=dt.UTC),
        ingest_ts=dt.datetime(2026, 11, 9, 15, 0, tzinfo=dt.UTC),
        spot=360.0, quotes=list(quotes), publisher_stamped=False,
        assumed_delay_s=900.0)
    base.update(over)
    return ChainSnapshot(**base)


@pytest.fixture
def mlog(tmp_path) -> MarketDetailLog:
    return MarketDetailLog(tmp_path)


def _rows(tmp_path, day: dt.date = ASOF) -> list[dict]:
    path = tmp_path / "market_detail" / f"{day.isoformat()}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


# ---------------------------------------------------------------- the payload itself

def test_gex_by_strike_excludes_strikes_outside_the_near_the_money_band():
    payload = market_detail_payload(_snap(_book()), None, ASOF)
    strikes = {row["strike"] for row in payload["gex_by_strike"]}
    assert strikes == _IN_BAND


def test_chain_rows_cover_the_same_band_and_the_nearest_tradeable_expiry():
    payload = market_detail_payload(_snap(_book()), None, ASOF)
    strikes = {row["strike"] for row in payload["chain_rows"]}
    assert strikes == _IN_BAND
    assert payload["chain_expiry"] == _EXPIRY
    assert payload["chain_dte"] == (_EXPIRY - ASOF).days


def test_chain_rows_never_look_at_an_expiry_already_in_the_past():
    past = dt.date(2026, 11, 1)
    future = _EXPIRY
    quotes = [_quote(360.0, "C", expiry=past), _quote(360.0, "C", expiry=future)]
    payload = market_detail_payload(_snap(quotes), None, ASOF)
    assert payload["chain_expiry"] == future


def test_flow_top_reports_an_unpublished_open_interest_as_none_never_the_stand_in_zero():
    """``compute_flow`` drops a row with unknown VOLUME entirely (it has no premium
    to rank by -- see ``compute_flow``'s own ``if not q.volume_known: continue``),
    so the field this file must not silently zero is ``open_interest`` on a row
    that DOES have a known, positive volume and therefore does appear."""
    snap = _snap([_quote(360.0, "C", open_interest_known=False)])
    payload = market_detail_payload(snap, None, ASOF)
    row = next(r for r in payload["flow_top"]
              if r["strike"] == 360.0 and r["right"] == "C")
    assert row["open_interest"] is None


def test_interval_flow_is_used_when_the_prior_snapshot_pairs_cleanly():
    t0 = dt.datetime(2026, 11, 9, 15, 0, tzinfo=dt.UTC)
    t1 = t0 + dt.timedelta(minutes=1)
    prior = _snap([_quote(360.0, "C", volume=100)], snapshot_ts=t0, ingest_ts=t0)
    snap = _snap([_quote(360.0, "C", volume=150)], snapshot_ts=t1, ingest_ts=t1)
    payload = market_detail_payload(snap, prior, ASOF)
    assert payload["flow_kind"] == "interval"


def test_a_prior_snapshot_from_a_different_source_falls_back_to_cumulative():
    t0 = dt.datetime(2026, 11, 9, 15, 0, tzinfo=dt.UTC)
    t1 = t0 + dt.timedelta(minutes=1)
    prior = _snap([_quote(360.0, "C")], snapshot_ts=t0, ingest_ts=t0,
                  source="nasdaq_chain")
    snap = _snap([_quote(360.0, "C")], snapshot_ts=t1, ingest_ts=t1,
                 source="cboe_delayed")
    payload = market_detail_payload(snap, prior, ASOF)
    assert payload["flow_kind"] == "cumulative"


def test_a_snapshot_with_no_spot_records_an_empty_band_never_a_division_by_zero():
    snap = _snap(_book(), spot=0.0)
    payload = market_detail_payload(snap, None, ASOF)
    assert payload["gex_by_strike"] == []
    assert payload["chain_rows"] == []


# ----------------------------------------------------------- idempotency / restart

def test_record_writes_exactly_one_row_for_one_cycle(mlog, tmp_path):
    assert mlog.record(_snap(_book()), None, ASOF) is True
    rows = _rows(tmp_path)
    assert len(rows) == 1
    assert rows[0]["chain_expiry"] == _EXPIRY.isoformat()
    assert rows[0]["source"] == "cboe_delayed"


def test_recording_the_same_cycle_twice_does_not_duplicate_a_row(mlog, tmp_path):
    snap = _snap(_book())
    assert mlog.record(snap, None, ASOF) is True
    assert mlog.record(snap, None, ASOF) is False
    assert len(_rows(tmp_path)) == 1


def test_a_restart_mid_session_does_not_duplicate_the_cycle_it_was_writing(tmp_path):
    """The second instance has NO in-memory cache -- it must read the day's file
    back to learn this cycle was already recorded, exactly as a freshly-started
    process would have to after a restart."""
    snap = _snap(_book())
    first = MarketDetailLog(tmp_path)
    assert first.record(snap, None, ASOF) is True
    second = MarketDetailLog(tmp_path)
    assert second.record(snap, None, ASOF) is False
    assert len(_rows(tmp_path)) == 1


def test_a_genuinely_new_cycle_is_a_second_row_not_a_duplicate(mlog, tmp_path):
    t0 = dt.datetime(2026, 11, 9, 15, 0, tzinfo=dt.UTC)
    t1 = t0 + dt.timedelta(minutes=1)
    snap0 = _snap(_book(), snapshot_ts=t0, ingest_ts=t0)
    snap1 = _snap(_book(), snapshot_ts=t1, ingest_ts=t1)
    assert mlog.record(snap0, None, ASOF) is True
    assert mlog.record(snap1, snap0, ASOF) is True
    assert len(_rows(tmp_path)) == 2


def test_no_snapshot_this_cycle_is_a_refusal_not_an_exception(mlog):
    assert mlog.record(None, None, ASOF) is False


def test_nan_and_infinity_are_sanitised_to_null_never_a_json_error(mlog, tmp_path):
    snap = _snap([_quote(360.0, "C", iv=float("nan"))])
    assert mlog.record(snap, None, ASOF) is True
    row = _rows(tmp_path)[0]
    leg = next(r for r in row["chain_rows"] if r["strike"] == 360.0)
    assert leg["call"]["iv"] is None


def test_two_different_eastern_dates_are_two_files(mlog, tmp_path):
    day1, day2 = ASOF, dt.date(2026, 11, 10)
    assert mlog.record(_snap(_book()), None, day1) is True
    assert mlog.record(_snap(_book()), None, day2) is True
    assert len(_rows(tmp_path, day1)) == 1
    assert len(_rows(tmp_path, day2)) == 1


# ------------------------------------------------------------- built AND called

def test_the_recorder_is_called_from_the_cycle_not_merely_built():
    """A component that is built, tested and never called is not a feature
    (CLAUDE.md working practice). Mirrors
    ``test_option_book.test_the_recorder_is_called_from_the_cycle_not_merely_built``.
    """
    tree = ast.parse(pathlib.Path(app_mod.__file__).read_text())
    cls = next(n for n in ast.walk(tree)
              if isinstance(n, ast.ClassDef) and n.name == "Application")
    record_history = next(n for n in cls.body
                          if isinstance(n, ast.FunctionDef)
                          and n.name == "_record_history")
    calls = [
        n for n in ast.walk(record_history)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and n.func.attr == "record"
        and isinstance(n.func.value, ast.Attribute)
        and n.func.value.attr == "market_detail_log"
    ]
    assert calls, "_record_history never calls self.market_detail_log.record(...)"

    run_once = next(n for n in cls.body
                    if isinstance(n, ast.FunctionDef) and n.name == "run_once")
    called_in_run_once = {
        n.func.attr for n in ast.walk(run_once)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert "_record_history" in called_in_run_once


def test_build_constructs_a_market_detail_log_and_wires_it_into_application():
    """A dataclass field that exists but is never populated in `build()` is the
    same 'built, tested, never called' gap one level up."""
    tree = ast.parse(pathlib.Path(app_mod.__file__).read_text())
    build_fn = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.FunctionDef) and n.name == "build")
    assigns_it = any(
        isinstance(n, ast.Assign) and len(n.targets) == 1
        and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id == "market_detail_log"
        for n in ast.walk(build_fn))
    assert assigns_it, "build() never constructs market_detail_log"
    passes_it = any(
        isinstance(n, ast.keyword) and n.arg == "market_detail_log"
        for n in ast.walk(build_fn))
    assert passes_it, "build() never passes market_detail_log to Application(...)"
