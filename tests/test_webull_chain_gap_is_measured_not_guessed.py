"""M2-MEASURED (8 Nov 2026; audit 2026-11-07 section 3.9), named after the mistake:

`WEBULL_CHAIN_EXPECTED_GAP_S` sat at a literal `60.0` whose own docstring called it
PROVISIONAL and said it "must be REPLACED by that measurement, never re-derived from memory" --
while 6,143 real rows of measured content age sat unread in `chain_summary`. These tests prove
`_measured_webull_chain_gap_s` actually reads that table (not a guess), filters to in-session
rows only (an overnight/weekend gap must not pollute a "how fast does a live session refresh"
number), respects the sample floor, and never raises into boot.
"""
import datetime as dt

from tbot.app import (
    _WEBULL_GAP_MIN_ROWS,
    WEBULL_CHAIN_EXPECTED_GAP_S,
    _measured_webull_chain_gap_s,
    _report_webull_chain_measured_gap,
)
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate

# A real Tuesday regular session: 09:30-16:00 ET.
IN_SESSION_TS = [
    dt.datetime(2026, 9, 1, 10, 0, tzinfo=ET) + dt.timedelta(minutes=i) for i in range(40)
]
# Saturday -- never a trading day, whatever the clock says.
WEEKEND_TS = dt.datetime(2026, 9, 5, 10, 0, tzinfo=ET)


def _insert(conn, rows: list[tuple[dt.datetime, float, bool]]) -> None:
    for i, (ts, age, measured) in enumerate(rows):
        conn.execute(
            "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, "
            "contracts_seen, contracts_usable, atm_iv, put_call_oi_ratio, data_age_s, "
            "age_is_measured, assumed_delay_s, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"webull_chain~{i}", ts.isoformat(), "webull_chain", 400.0, 10, 10, 0.4, 1.0,
             age, 1 if measured else 0, None if measured else age, ts.isoformat()))
    conn.commit()


def test_measures_the_real_in_session_p90_not_a_guess():
    conn = connect(":memory:")
    migrate(conn)
    # 40 in-session rows, ages 1..40 -- p90 of 1..40 (inclusive method) is close to 36.
    rows = [(ts, float(i + 1), True) for i, ts in enumerate(IN_SESSION_TS)]
    _insert(conn, rows)

    value, source = _measured_webull_chain_gap_s(conn, min_rows=30)

    assert source.startswith("measured"), f"expected a real measurement, got {source!r}"
    assert 30 <= value <= 40, f"p90 of ages 1..40 should land in the high 30s, got {value}"
    conn.close()


def test_below_the_sample_floor_falls_back_rather_than_trusting_noise():
    conn = connect(":memory:")
    migrate(conn)
    rows = [(ts, float(i + 1), True) for i, ts in enumerate(IN_SESSION_TS[:10])]
    _insert(conn, rows)

    value, source = _measured_webull_chain_gap_s(conn, fallback=60.0, min_rows=_WEBULL_GAP_MIN_ROWS)

    assert value == 60.0
    assert "fallback" in source
    assert "10" in source
    conn.close()


def test_an_assumed_delay_is_not_counted_as_a_real_measurement():
    """A row written while the chain was closed/unreachable records `assumed_delay_s`, not a
    real reading -- it must never inflate or deflate the measured p90.
    """
    conn = connect(":memory:")
    migrate(conn)
    measured_rows = [(ts, float(i + 1), True) for i, ts in enumerate(IN_SESSION_TS)]
    assumed_rows = [(ts, 900.0, False) for ts in IN_SESSION_TS[:20]]
    _insert(conn, measured_rows + assumed_rows)

    value, source = _measured_webull_chain_gap_s(conn, min_rows=30)

    assert "40" in source, (
        f"expected exactly the 40 MEASURED rows to be counted, assumed rows excluded; got "
        f"{source!r}")
    assert value < 900.0, "an assumed 900s delay leaked into the measured p90"
    conn.close()


def test_a_weekend_row_is_excluded_from_the_in_session_measurement():
    conn = connect(":memory:")
    migrate(conn)
    in_session = [(ts, float(i + 1), True) for i, ts in enumerate(IN_SESSION_TS)]
    weekend = [(WEEKEND_TS, 50000.0, True)] * 5
    _insert(conn, in_session + weekend)

    value, source = _measured_webull_chain_gap_s(conn, min_rows=30)

    assert "40" in source, f"weekend rows must not count toward the in-session sample; got {source!r}"
    assert value < 100.0, "a weekend outage's staleness leaked into the in-session p90"
    conn.close()


def test_a_broken_connection_falls_back_instead_of_raising():
    class _Broken:
        def execute(self, *a, **kw):
            raise RuntimeError("no such table")

    value, source = _measured_webull_chain_gap_s(_Broken(), fallback=60.0)

    assert value == 60.0
    assert "fallback" in source
    assert "query failed" in source


def test_the_module_constant_is_unchanged_by_this_fix():
    """Deliberate, documented choice (see WEBULL_CHAIN_EXPECTED_GAP_S's own docstring):
    swapping the live gate to the measured ~7s would detach WEBULL_ENTRY_MAX_AGE_S's locked
    5x relationship (C11) from reality. This fix surfaces the measurement; it does not apply it.
    """
    assert WEBULL_CHAIN_EXPECTED_GAP_S == 60.0


def test_the_boot_report_never_raises_even_on_a_broken_connection():
    class _Broken:
        def execute(self, *a, **kw):
            raise RuntimeError("no such table")

    _report_webull_chain_measured_gap(_Broken())  # must not raise
