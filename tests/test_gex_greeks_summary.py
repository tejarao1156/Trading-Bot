"""``tbot.llm.gex_greeks_summary``: plain-English GEX checkpoints through a day, and one
contract's Greeks at entry and exit.

Every test is named after the mistake it catches. The gamma tests read the real
``gex_levels``/``chain_summary`` schema (migrated by ``tbot.storage.db.migrate``, rows
inserted the way ``tests/test_daily_review_inputs.py`` inserts them, plus one round trip
through the real writer ``tbot.storage.history.record_snapshot``). The Greeks tests write
real Parquet through ``tbot.storage.option_book.OptionBookRecorder`` and read it back
through the real ``load_option_book``, the way ``tests/test_option_book.py`` does.
"""
from __future__ import annotations

import datetime as dt
import functools
import inspect
import re
import sqlite3

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.llm.client import leaks_account_state
from tbot.llm.gex_greeks_summary import (
    CHAIN_REQUIRED_COLUMNS,
    DEALER_SIGN_ASSUMPTION,
    FLIP_SPAN_FRACTION,
    GEX_REQUIRED_COLUMNS,
    GREEKS_COLUMNS,
    READING_LOOKBACK_S,
    STALE_AFTER_S,
    ContractGreeksSummary,
    GexDaySummary,
    GexHistoryDoor,
    GexReading,
    InsufficientGexHistory,
    InsufficientGreeks,
    contract_greeks_at_entry_exit,
    read_gex_day_summary,
    summarize_contract_greeks,
    summarize_gex_day,
)
from tbot.llm.jev_inputs import Unreadable
from tbot.market_calendar import ET, session_for
from tbot.storage.option_book import SCHEMA, OptionBookRecorder, load_option_book

DAY = dt.date(2026, 11, 12)          # a Thursday; regular session 14:30Z-21:00Z
OCC = "TSLA261120C00400000"
OTHER_OCC = "TSLA261120P00380000"
_OCC_SHAPE = re.compile(r"\b[A-Z]{1,6}\d{6}[CP]\d{8}\b")


def test_print_which_tbot_is_under_test():
    """CLAUDE.md: the repository path holds a colon, so say which tree is tested."""
    import tbot

    print(tbot.__file__)
    assert tbot.__file__


# ------------------------------------------------------------------ gamma fixtures
def _et(hour: int, minute: int, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)


def _reading(at: dt.datetime, *, net: float | None = 300e6, spot: float | None = 400.0,
             flip: float | None = 380.0, age: float | None = 5.0, call: float | None = None,
             put: float | None = None, source: str = "webull_chain") -> GexReading:
    return GexReading(
        at=at, net_gex=net, call_gex=call, put_gex=put, flip=flip, spot=spot,
        call_wall=410.0, put_wall=390.0, source=source, oi_asof=dt.date(2026, 11, 11),
        data_age_s=age)


def _every_ten_minutes(day: dt.date = DAY) -> list[dt.datetime]:
    session = session_for(day)
    assert session is not None
    out, at = [], session.open + dt.timedelta(minutes=1)
    while at <= session.close:
        out.append(at)
        at += dt.timedelta(minutes=10)
    return out


def _positive_day() -> list[GexReading]:
    """Spot well above the flip and climbing, net GEX positive and climbing."""
    return [_reading(at, net=200e6 + i * 5e6, spot=395.0 + i * 0.25, flip=380.0)
            for i, at in enumerate(_every_ten_minutes())]


def _negative_day() -> list[GexReading]:
    """Spot well below the flip and falling, net GEX negative and falling."""
    return [_reading(at, net=-100e6 - i * 4e6, spot=372.0 - i * 0.20, flip=388.0)
            for i, at in enumerate(_every_ten_minutes())]


def _ledger(tmp_path):
    from tbot.storage.db import connect, migrate

    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


def _insert(path, *, snapshot_ts: str, total_gex: float | None, spot: float | None = 400.0,
            flip: float | None = 380.0, age_s: int = 5, chain: bool = True):
    key = f"webull_chain~{snapshot_ts}"
    conn = sqlite3.connect(path)
    try:
        if chain:
            conn.execute(
                "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, "
                "contracts_seen, contracts_usable, data_age_s, age_is_measured, recorded_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (key, snapshot_ts, "webull_chain", spot, 100, 90, age_s, 1, snapshot_ts))
        conn.execute(
            "INSERT INTO gex_levels (snapshot_key, snapshot_ts, total_gex, call_gex, put_gex, "
            "zero_gamma_level, call_wall, put_wall, source, oi_asof, recorded_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (key, snapshot_ts, total_gex, None, None, flip, 410.0, 390.0, "webull_chain",
             "2026-11-11", snapshot_ts))
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------- parity with the source
def test_the_stale_horizon_drifted_from_the_live_entry_ceiling():
    from tbot.app import WEBULL_ENTRY_MAX_AGE_S

    assert STALE_AFTER_S == WEBULL_ENTRY_MAX_AGE_S


def test_the_stated_dealer_sign_drifted_from_the_model_that_made_the_numbers():
    from tbot.compute.gex import DEALER_SIGN_ASSUMPTION as SOURCE

    assert DEALER_SIGN_ASSUMPTION == SOURCE


def test_the_stated_flip_search_span_drifted_from_gamma_profile():
    from tbot.compute.gex import gamma_profile

    assert inspect.signature(gamma_profile).parameters["span"].default == FLIP_SPAN_FRACTION


def test_a_mirrored_column_is_not_in_the_real_schema(tmp_path):
    path = _ledger(tmp_path)
    conn = sqlite3.connect(path)
    try:
        gex = {r[1] for r in conn.execute("PRAGMA table_info(gex_levels)")}
        chain = {r[1] for r in conn.execute("PRAGMA table_info(chain_summary)")}
    finally:
        conn.close()
    assert gex >= GEX_REQUIRED_COLUMNS, sorted(GEX_REQUIRED_COLUMNS - gex)
    assert chain >= CHAIN_REQUIRED_COLUMNS, sorted(CHAIN_REQUIRED_COLUMNS - chain)
    assert set(GREEKS_COLUMNS) <= set(SCHEMA.names), sorted(set(GREEKS_COLUMNS) - set(SCHEMA.names))


# ------------------------------------------------------------------ the day summary
def test_a_positive_and_a_negative_gamma_day_read_the_same():
    """Not a static template: different days give different checkpoint sentences."""
    up = summarize_gex_day(_positive_day(), DAY)
    down = summarize_gex_day(_negative_day(), DAY)
    assert isinstance(up, GexDaySummary) and isinstance(down, GexDaySummary)
    assert len(up.checkpoints) == 5 and len(down.checkpoints) == 5
    for a, b in zip(up.checkpoints, down.checkpoints, strict=True):
        assert a.text != b.text
    assert all("above the recorded flip" in c.text for c in up.checkpoints)
    assert all("below the recorded flip" in c.text for c in down.checkpoints)
    assert "damp moves" in up.text and "extend moves" in down.text
    assert "net GEX +$" in up.checkpoints[0].text
    assert "net GEX -$" in down.checkpoints[0].text
    assert "net GEX rose" in up.checkpoints[1].text
    assert "net GEX fell" in down.checkpoints[1].text
    # And the checkpoints inside one day differ from each other too.
    assert len({c.text for c in up.checkpoints}) == 5


def test_the_checkpoints_were_not_at_the_session_edges():
    summary = summarize_gex_day(_positive_day(), DAY)
    assert isinstance(summary, GexDaySummary)
    stamps = [c.at.astimezone(ET).strftime("%H:%M") for c in summary.checkpoints]
    assert stamps == ["09:35", "11:10", "12:45", "14:20", "15:55"]


def test_a_checkpoint_read_a_reading_taken_after_it():
    """Point in time: the 09:35 checkpoint may not see the 09:36 reading."""
    readings = [_reading(_et(9, 30), net=111e6), _reading(_et(9, 36), net=999e6),
                *[_reading(at) for at in _every_ten_minutes()[6:]]]
    summary = summarize_gex_day(readings, DAY)
    assert isinstance(summary, GexDaySummary)
    first = summary.checkpoints[0]
    assert first.reading is not None and first.reading.at == _et(9, 30)
    assert "+$111M" in first.text and "+$999M" not in first.text


def test_a_stale_chain_reading_was_summarised_as_live():
    readings = _positive_day()
    stale_at = _et(12, 45)
    readings = [r for r in readings if not _et(12, 30) <= r.at <= _et(12, 45)]
    readings.append(_reading(stale_at, net=777e6, age=STALE_AFTER_S + 1))
    summary = summarize_gex_day(readings, DAY)
    assert isinstance(summary, GexDaySummary)
    assert "+$777M" not in summary.text
    assert any(c.reading is None for c in summary.checkpoints)
    assert f"from a chain older than {STALE_AFTER_S:.0f} s" in summary.text


def test_a_reading_of_unknown_age_was_read_as_fresh():
    readings = [_reading(at, age=None) for at in _every_ten_minutes()]
    result = summarize_gex_day(readings, DAY)
    assert isinstance(result, InsufficientGexHistory)
    assert result.reason == "NO_USABLE_READINGS"


def test_a_missing_net_gex_was_read_as_zero():
    readings = [_reading(at, net=None) if at.astimezone(ET).hour < 12 else _reading(at)
                for at in _every_ten_minutes()]
    summary = summarize_gex_day(readings, DAY)
    assert isinstance(summary, GexDaySummary)
    assert "$0" not in summary.text
    assert summary.checkpoints[0].reading is None
    assert "with no spot or no net GEX" in summary.text


def test_too_few_readings_became_a_guessed_day():
    readings = [_reading(_et(9, 33)), _reading(_et(15, 50))]
    result = summarize_gex_day(readings, DAY)
    assert isinstance(result, InsufficientGexHistory)
    assert result.reason == "TOO_FEW_CHECKPOINTS"
    assert "2 of 5 checkpoints" in result.text and "Nothing is estimated" in result.text
    empty = summarize_gex_day([], DAY)
    assert isinstance(empty, InsufficientGexHistory) and empty.reason == "NO_USABLE_READINGS"


def test_a_gap_before_a_checkpoint_was_filled_in():
    readings = [r for r in _positive_day() if not _et(12, 20) <= r.at <= _et(12, 45)]
    summary = summarize_gex_day(readings, DAY)
    assert isinstance(summary, GexDaySummary)
    middle = summary.checkpoints[2]
    assert middle.reading is None
    assert middle.text == (f"12:45 ET: no usable gamma reading in the "
                           f"{READING_LOOKBACK_S / 60:.0f} minutes before this time; nothing "
                           f"is estimated.")
    # The next checkpoint measures its change from the last FILLED one.
    assert "Since the 11:10 ET checkpoint" in summary.checkpoints[3].text


def test_no_flip_in_range_was_given_a_side():
    readings = [_reading(at, flip=None) for at in _every_ten_minutes()]
    summary = summarize_gex_day(readings, DAY)
    assert isinstance(summary, GexDaySummary)
    assert all("No flip level was found within 12% of spot" in c.text
               for c in summary.checkpoints)
    assert not any("recorded flip at" in c.text for c in summary.checkpoints)
    assert "no flip was found in 39" in summary.text


def test_the_two_gamma_measures_disagreeing_was_resolved_by_preference():
    readings = [_reading(at, net=-50e6, spot=400.0, flip=380.0) for at in _every_ten_minutes()]
    summary = summarize_gex_day(readings, DAY)
    assert isinstance(summary, GexDaySummary)
    assert "the two measures disagree, so the regime is not determined" in summary.checkpoints[0].text


def test_a_spot_beside_the_flip_was_given_a_side():
    readings = [_reading(at, spot=400.0, flip=398.0) for at in _every_ten_minutes()]
    summary = summarize_gex_day(readings, DAY)
    assert isinstance(summary, GexDaySummary)
    assert "too close to call a side" in summary.checkpoints[0].text
    assert "dealer hedging tends" not in summary.checkpoints[0].text


def test_a_holiday_was_summarised_as_a_trading_day():
    thanksgiving = dt.date(2026, 11, 26)
    assert session_for(thanksgiving) is None        # the exchange calendar, not a list
    result = summarize_gex_day([_reading(_et(10, 0, thanksgiving))], thanksgiving)
    assert isinstance(result, InsufficientGexHistory) and result.reason == "NOT_A_TRADING_DAY"


def test_an_early_close_kept_the_regular_close_checkpoint():
    early = next(d for d in (dt.date(2026, 11, 27) + dt.timedelta(days=i) for i in range(40))
                 if (s := session_for(d)) is not None and s.is_early_close)
    session = session_for(early)
    assert session is not None
    readings = [_reading(at) for at in _every_ten_minutes(early)]
    readings.append(_reading(_et(15, 30, early), net=888e6))      # after the early close
    summary = summarize_gex_day(readings, early)
    assert isinstance(summary, GexDaySummary)
    assert summary.checkpoints[-1].at == session.close - dt.timedelta(minutes=5)
    assert "+$888M" not in summary.text


def test_a_naive_reading_time_was_accepted():
    with pytest.raises(ValueError, match="timezone-aware"):
        _reading(dt.datetime(2026, 11, 12, 10, 0))


def test_the_gex_summary_trips_the_account_state_refusal():
    summary = summarize_gex_day(_positive_day(), DAY)
    assert isinstance(summary, GexDaySummary)
    assert leaks_account_state(summary.text) == ""
    assert _OCC_SHAPE.search(summary.text) is None


# ---------------------------------------------------------------- the ledger door
def test_the_door_used_the_utc_date_instead_of_the_eastern_session(tmp_path):
    path = _ledger(tmp_path)
    # 20:00 ET on 11 Nov is already 12 Nov in UTC; it belongs to no 12 Nov session.
    _insert(path, snapshot_ts="2026-11-12T01:00:00+00:00", total_gex=1e6)
    # 08:00 ET on 12 Nov: pre-market, outside the session.
    _insert(path, snapshot_ts="2026-11-12T13:00:00+00:00", total_gex=2e6)
    # 10:00 ET on 12 Nov: inside.
    _insert(path, snapshot_ts="2026-11-12T15:00:00+00:00", total_gex=3e6)
    # 19:30 ET on 12 Nov (13 Nov in UTC): after the close.
    _insert(path, snapshot_ts="2026-11-13T00:30:00+00:00", total_gex=4e6)
    got = GexHistoryDoor(path).readings(DAY)
    assert isinstance(got, list)
    assert [r.net_gex for r in got] == [3e6]
    assert got[0].spot == 400.0 and got[0].data_age_s == 5.0 and got[0].flip == 380.0
    assert got[0].oi_asof == dt.date(2026, 11, 11)


def test_a_gex_row_without_its_chain_row_was_given_a_spot(tmp_path):
    path = _ledger(tmp_path)
    _insert(path, snapshot_ts="2026-11-12T15:00:00+00:00", total_gex=3e6, chain=False)
    got = GexHistoryDoor(path).readings(DAY)
    assert isinstance(got, list) and len(got) == 1
    assert got[0].spot is None and got[0].data_age_s is None


def test_a_missing_column_read_as_an_empty_day(tmp_path):
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE gex_levels (snapshot_key TEXT, snapshot_ts TEXT, total_gex REAL)")
    conn.execute("CREATE TABLE chain_summary (snapshot_key TEXT, spot REAL, data_age_s INT)")
    conn.commit()
    conn.close()
    got = GexHistoryDoor(path).readings(DAY)
    assert isinstance(got, Unreadable) and got.reason.startswith("COLUMN_MISSING gex_levels.")


def test_an_unopenable_ledger_raised_into_the_caller(tmp_path):
    got = read_gex_day_summary(tmp_path / "absent.sqlite3", DAY)
    assert isinstance(got, Unreadable) and got.reason.startswith("GEX_UNREADABLE")


def test_the_door_reads_a_whole_day_from_the_ledger(tmp_path):
    path = _ledger(tmp_path)
    for i, at in enumerate(_every_ten_minutes()):
        _insert(path, snapshot_ts=at.astimezone(dt.UTC).isoformat(),
                total_gex=150e6 + i * 2e6, spot=401.0 + i * 0.1)
    summary = read_gex_day_summary(path, DAY)
    assert isinstance(summary, GexDaySummary)
    assert summary.readings_usable == len(_every_ten_minutes())
    assert summary.checkpoints[0].text.startswith("09:35 ET")


def test_the_door_cannot_read_what_the_real_writer_writes(tmp_path):
    """One round trip through ``tbot.storage.history.record_snapshot`` itself."""
    from tbot.compute.gex import compute_gex
    from tbot.storage.db import connect, migrate
    from tbot.storage.history import record_snapshot

    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    at = dt.datetime(2026, 11, 12, 15, 0, tzinfo=dt.UTC)
    snap = _snap(at, [_quote(OCC), _quote(OTHER_OCC, right="P", strike=380.0, delta=-0.30)])
    assert record_snapshot(conn, snap, DAY)
    conn.close()
    got = GexHistoryDoor(path).readings(DAY)
    assert isinstance(got, list) and len(got) == 1
    assert got[0].net_gex == pytest.approx(compute_gex(snap).total)
    assert got[0].spot == snap.spot
    assert got[0].data_age_s == float(int(snap.data_age_s))
    assert got[0].source == "webull_chain"


# --------------------------------------------------------------- Greeks fixtures
def _quote(occ: str = OCC, **over) -> OptionQuote:
    base = dict(
        occ_symbol=occ, root="TSLA", expiry=dt.date(2026, 11, 20), right="C", strike=400.0,
        bid=8.20, ask=8.40, bid_size=12.0, ask_size=7.0, last=8.31, volume=1234.0,
        open_interest=5678.0, iv=0.45, delta=0.42, gamma=0.012, theta=-0.08, vega=0.30)
    base.update(over)
    return OptionQuote(**base)


def _snap(at: dt.datetime, quotes, *, age_s: float = 5.0, stamped: bool = True,
          greeks_source: str = "vendor") -> ChainSnapshot:
    return ChainSnapshot(
        source="webull_chain", snapshot_ts=at, ingest_ts=at + dt.timedelta(seconds=age_s),
        spot=398.0, quotes=list(quotes), publisher_stamped=stamped,
        assumed_delay_s=0.0 if stamped else 900.0, underlying_last=398.0,
        underlying_realtime=True, greeks_source=greeks_source)


def _utc(hour: int, minute: int, second: int = 0, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=dt.UTC)


def _record(root, at: dt.datetime, quotes, **snap_kw) -> None:
    recorder = OptionBookRecorder(root=root, compact_every=1000)
    assert recorder.record(_snap(at, quotes, **snap_kw), at.astimezone(ET).date()) == len(quotes)


def _loader(root):
    return functools.partial(load_option_book, root, columns=list(GREEKS_COLUMNS))


def _two_snapshot_book(root) -> None:
    _record(root, _utc(15, 0), [_quote(), _quote(OTHER_OCC, right="P", strike=380.0,
                                                 delta=-0.30, theta=-0.05)])
    _record(root, _utc(19, 0), [_quote(delta=0.55, gamma=0.020, theta=-0.15, vega=0.22,
                                       iv=0.52),
                                _quote(OTHER_OCC, right="P", strike=380.0, delta=-0.20)])


# ---------------------------------------------------------------- Greeks: entry/exit
def test_entry_and_exit_greeks_were_not_read_from_the_real_option_book(tmp_path):
    _two_snapshot_book(tmp_path)
    result = contract_greeks_at_entry_exit(OCC, _utc(15, 0, 30), _utc(19, 1),
                                           load_book=_loader(tmp_path))
    assert isinstance(result, ContractGreeksSummary), result
    e, x = result.entry, result.exit
    assert (e.delta, e.gamma, e.theta, e.vega, e.iv) == (0.42, 0.012, -0.08, 0.30, 0.45)
    assert (x.delta, x.gamma, x.theta, x.vega, x.iv) == (0.55, 0.020, -0.15, 0.22, 0.52)
    assert e.at == _utc(15, 0) and x.at == _utc(19, 0)
    assert type(e.at) is dt.datetime                # not a pandas Timestamp
    assert result.contract == "TSLA 2026-11-20 call $400"
    assert "Delta went from 0.42 to 0.55" in result.text
    assert ("Theta went from -0.08 to -0.15 a day (time decay roughly doubled): about $15 a "
            "contract per day at exit, against $8 at entry.") in result.text
    assert "Implied volatility went from 45.0% to 52.0% (up 7.0 points)." in result.text
    assert "entry reading 10:00 ET (30 s before entry at 10:00 ET)" in result.text


def test_a_different_hold_produced_the_same_greeks_text(tmp_path):
    _record(tmp_path, _utc(15, 0), [_quote(theta=-0.16, delta=0.50)])
    _record(tmp_path, _utc(19, 0), [_quote(theta=-0.08, delta=0.25)])
    falling = contract_greeks_at_entry_exit(OCC, _utc(15, 1), _utc(19, 1),
                                            load_book=_loader(tmp_path))
    assert isinstance(falling, ContractGreeksSummary)
    assert "time decay fell to about 50% of its entry size" in falling.text
    assert "Delta went from 0.50 to 0.25" in falling.text


def test_a_greek_the_book_did_not_record_was_read_as_zero(tmp_path):
    _record(tmp_path, _utc(15, 0), [_quote(theta=0.0)])                 # parser stand-in
    _record(tmp_path, _utc(19, 0), [_quote(vega=0.0, vega_known=False, iv_known=False)])
    result = contract_greeks_at_entry_exit(OCC, _utc(15, 1), _utc(19, 1),
                                           load_book=_loader(tmp_path))
    assert isinstance(result, ContractGreeksSummary)
    assert result.entry.theta is None
    assert result.exit.vega is None and result.exit.iv is None
    assert "Theta: not recorded at entry (unknown, not zero)" in result.text
    assert "Vega: not recorded at exit (unknown, not zero)" in result.text
    assert "Implied volatility: not recorded at exit" in result.text


def test_a_vega_flagged_unsolved_was_read_as_a_measurement(tmp_path):
    """The flag decides, not the value: a non-zero vega beside ``vega_known=False``."""
    _record(tmp_path, _utc(15, 0), [_quote(vega=0.30)])
    _record(tmp_path, _utc(19, 0), [_quote(vega=0.25, vega_known=False)])
    result = contract_greeks_at_entry_exit(OCC, _utc(15, 1), _utc(19, 1),
                                           load_book=_loader(tmp_path))
    assert isinstance(result, ContractGreeksSummary)
    assert result.entry.vega == 0.30 and result.exit.vega is None


def test_a_reading_taken_after_entry_described_the_entry(tmp_path):
    _record(tmp_path, _utc(15, 0), [_quote(delta=0.42)])
    _record(tmp_path, _utc(15, 1), [_quote(delta=0.66)])           # 30 s after entry
    _record(tmp_path, _utc(19, 0), [_quote(delta=0.50)])
    result = contract_greeks_at_entry_exit(OCC, _utc(15, 0, 30), _utc(19, 1),
                                           load_book=_loader(tmp_path))
    assert isinstance(result, ContractGreeksSummary)
    assert result.entry.delta == 0.42


def test_no_reading_before_entry_became_a_guessed_entry(tmp_path):
    _record(tmp_path, _utc(19, 0), [_quote()])
    result = contract_greeks_at_entry_exit(OCC, _utc(15, 0), _utc(19, 1),
                                           load_book=_loader(tmp_path))
    assert isinstance(result, InsufficientGreeks)
    assert result.reason == "NO_ENTRY_READING"
    assert result.entry is None and result.exit is not None    # what was found is kept
    assert "the change over the hold is not stated" in result.text


def test_a_reading_older_than_the_lookback_described_the_moment(tmp_path):
    _record(tmp_path, _utc(15, 0), [_quote()])
    _record(tmp_path, _utc(19, 0), [_quote()])
    late = _utc(15, 0) + dt.timedelta(seconds=READING_LOOKBACK_S + 1)
    result = contract_greeks_at_entry_exit(OCC, late, _utc(19, 1), load_book=_loader(tmp_path))
    assert isinstance(result, InsufficientGreeks) and result.reason == "NO_ENTRY_READING"


def test_a_stale_chain_reading_described_the_entry(tmp_path):
    _record(tmp_path, _utc(15, 0), [_quote()], stamped=False)        # 905 s old
    _record(tmp_path, _utc(19, 0), [_quote()])
    result = contract_greeks_at_entry_exit(OCC, _utc(15, 1), _utc(19, 1),
                                           load_book=_loader(tmp_path))
    assert isinstance(result, InsufficientGreeks) and result.reason == "NO_ENTRY_READING"
    assert f"older than {STALE_AFTER_S:.0f} s" in result.text


def test_an_unreadable_book_file_was_reported_as_an_empty_book(tmp_path):
    _record(tmp_path, _utc(19, 0), [_quote()])
    day_dir = tmp_path / "option_book" / f"date={DAY.isoformat()}"
    (day_dir / "part-broken-000000000000.parquet").write_bytes(b"not parquet")
    result = contract_greeks_at_entry_exit(OCC, _utc(15, 0), _utc(19, 1),
                                           load_book=_loader(tmp_path))
    assert isinstance(result, InsufficientGreeks)
    assert result.reason == "NO_ENTRY_READING_BOOK_PARTLY_UNREADABLE"
    assert "1 option-book file(s) could not be read" in result.text


def test_a_multi_day_hold_read_every_day_between(tmp_path):
    calls: list[tuple[dt.date, dt.date]] = []

    def spy(start, end, *, occ_symbols):
        calls.append((start, end))
        assert list(occ_symbols) == [OCC]
        return []

    contract_greeks_at_entry_exit(OCC, _utc(15, 0, day=dt.date(2026, 11, 2)), _utc(19, 0),
                                  load_book=spy)
    assert calls == [(dt.date(2026, 11, 2), dt.date(2026, 11, 2)), (DAY, DAY)]


def test_a_loader_failure_raised_into_the_caller():
    def broken(start, end, *, occ_symbols):
        raise RuntimeError("disk gone")

    result = contract_greeks_at_entry_exit(OCC, _utc(15, 0), _utc(19, 0), load_book=broken)
    assert isinstance(result, InsufficientGreeks)
    assert result.reason == "BOOK_UNREADABLE RuntimeError"


def test_bad_moments_were_summarised_anyway(tmp_path):
    naive = summarize_contract_greeks([], OCC, dt.datetime(2026, 11, 12, 15), _utc(19, 0))
    assert isinstance(naive, InsufficientGreeks) and naive.reason == "NAIVE_TIMESTAMP"
    backwards = summarize_contract_greeks([], OCC, _utc(19, 0), _utc(15, 0))
    assert isinstance(backwards, InsufficientGreeks) and backwards.reason == "EXIT_BEFORE_ENTRY"
    not_occ = summarize_contract_greeks([], "TSLA", _utc(15, 0), _utc(19, 0))
    assert isinstance(not_occ, InsufficientGreeks) and not_occ.reason == "NOT_AN_OCC_SYMBOL"
    _record(tmp_path, _utc(15, 0), [_quote()])
    same = contract_greeks_at_entry_exit(OCC, _utc(15, 1), _utc(15, 2),
                                         load_book=_loader(tmp_path))
    assert isinstance(same, InsufficientGreeks) and same.reason == "SAME_SNAPSHOT"


def test_mixed_greek_models_were_compared_silently(tmp_path):
    _record(tmp_path, _utc(15, 0), [_quote()], greeks_source="vendor")
    _record(tmp_path, _utc(19, 0), [_quote()], greeks_source="solved")
    result = contract_greeks_at_entry_exit(OCC, _utc(15, 1), _utc(19, 1),
                                           load_book=_loader(tmp_path))
    assert isinstance(result, ContractGreeksSummary)
    assert "Entry Greeks are vendor and exit Greeks are solved: the change mixes two models." \
        in result.text


def test_the_greeks_summary_carried_the_occ_symbol(tmp_path):
    _two_snapshot_book(tmp_path)
    result = contract_greeks_at_entry_exit(OCC, _utc(15, 1), _utc(19, 1),
                                           load_book=_loader(tmp_path))
    assert isinstance(result, ContractGreeksSummary)
    assert OCC not in result.text and _OCC_SHAPE.search(result.text) is None
    assert leaks_account_state(result.text) == ""
