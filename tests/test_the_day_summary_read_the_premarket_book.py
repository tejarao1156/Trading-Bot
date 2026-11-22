"""DATA-1 (gap hunt, 20 Nov 2026), named after the mistake: the day summaries the council and the
daily review send to the paid models (``ReviewInputsDoor.price_action``, ``gex_series`` and
``chain_health``) read the UTC DATE of ``snapshot_ts``, not the regular session. From 19:00 EST (20:00 EDT)
the UTC date is already tomorrow, so a day's "open", "high", "low", "close", its GEX open and close
and its gamma regime came from the 07:30 pre-open book and the after-close and evening partial
books (hot band plus 120 warm only), and the prompt still said "within the session".

On the live ledger: 18 Nov move +0.12% (open 383.37) against -0.96% in session (387.55 to
383.84); 19 Nov closing GEX -54.7M against +123.1M in session (the sign flips); 20 Nov GEX open
+116.0M (the 07:30 book) against -64.0M.

The window is now the Eastern session (``session_for(day)``: open to close, instants parsed, so
the offset a row was written with cannot move it), as ``gex_greeks_summary.readings`` does.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from tbot.llm.daily_review_inputs import (
    ChainHealthNote,
    GexSeriesNote,
    PriceActionNote,
    ReviewInputsDoor,
    Unreadable,
)
from tbot.market_calendar import ET

DAYS = {
    # day: the spot of each book (pre-open, session open, session high at noon, session close,
    # after-close, the previous evening's) -- every number differs so a wrong row shows
    dt.date(2026, 11, 18): dict(pre=383.37, open=387.55, high=389.90, close=383.84,
                                after=383.83, prev_evening=401.00),
    dt.date(2026, 11, 19): dict(pre=371.20, open=374.00, high=376.40, close=367.20,
                                after=378.90, prev_evening=383.83),
    dt.date(2026, 11, 20): dict(pre=387.10, open=384.30, high=388.00, close=381.50,
                                after=381.40, prev_evening=378.90),
}
# gex: (pre-open, session open, session close, after-close) in dollars, zero gamma beside each
GEX = {
    dt.date(2026, 11, 18): dict(pre=(90e6, 383.0), open=(70e6, 385.0), close=(60e6, 384.0),
                                after=(-40e6, 380.0), prev_evening=(-99e6, 399.0)),
    dt.date(2026, 11, 19): dict(pre=(30e6, 372.0), open=(40e6, 371.0), close=(123.1e6, 367.2),
                                after=(-54.7e6, 378.9), prev_evening=(-77e6, 382.0)),
    dt.date(2026, 11, 20): dict(pre=(116.0e6, 384.1), open=(-64.0e6, 360.0),
                                close=(-129.8e6, 365.0), after=(-26.7e6, 370.0),
                                prev_evening=(55e6, 377.0)),
}


def _utc(day: dt.date, hour: int, minute: int, second: float = 0.0) -> str:
    whole = int(second)
    at = dt.datetime(day.year, day.month, day.day, hour, minute, whole,
                     round((second - whole) * 1_000_000), tzinfo=ET)
    return at.astimezone(dt.UTC).isoformat()


def _stamps(day: dt.date) -> dict[str, str]:
    """When each of the day's books was recorded, as UTC text the way the ledger stores it."""
    previous = day - dt.timedelta(days=1)
    return {
        "prev_evening": _utc(previous, 20, 30),       # 01:30Z: the UTC date is already `day`
        "pre": _utc(day, 7, 30),
        "open": _utc(day, 9, 30),
        "mid": _utc(day, 12, 0),
        "close": _utc(day, 15, 59, 30),
        "after": _utc(day, 16, 0, 0.860),             # the after-close partial book
    }


@pytest.fixture()
def ledger(tmp_path):
    from tbot.storage.db import connect, migrate

    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


def _fill(path, day: dt.date) -> None:
    stamps = _stamps(day)
    spots, gex = DAYS[day], GEX[day]
    conn = sqlite3.connect(path)
    try:
        for key in ("prev_evening", "pre", "open", "mid", "close", "after"):
            spot = spots["high"] if key == "mid" else spots[key]
            conn.execute(
                "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, "
                "contracts_seen, contracts_usable, data_age_s, age_is_measured, recorded_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (f"c|{day}|{key}", stamps[key], "webull_chain", spot,
                 450 if key in ("pre", "after", "prev_evening") else 1082,
                 400, 4, 1, stamps[key]))
            total, flip = gex.get(key, (gex["open"][0], gex["open"][1]))
            if key == "mid":
                total, flip = (gex["open"][0] + gex["close"][0]) / 2, gex["close"][1]
            conn.execute(
                "INSERT INTO gex_levels (snapshot_key, snapshot_ts, total_gex, zero_gamma_level, "
                "source, recorded_at) VALUES (?,?,?,?,?,?)",
                (f"g|{day}|{key}", stamps[key], total, flip, "webull_chain", stamps[key]))
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize("day", sorted(DAYS))
def test_the_day_summary_read_the_premarket_book(ledger, day):
    """``price_action``: the day's open and close are the session's, not the 07:30 book's or the
    after-close and evening books'."""
    _fill(ledger, day)
    spots = DAYS[day]
    note = ReviewInputsDoor(ledger).price_action(day)
    assert isinstance(note, PriceActionNote), note
    assert note.open_spot == spots["open"], "the day's open came from the pre-open or evening book"
    assert note.close_spot == spots["close"], "the day's close came from an after-close book"
    assert note.high_spot == spots["high"]
    assert note.low_spot == min(spots["open"], spots["close"], spots["high"])
    assert note.rows_today == 3, "only the three in-session rows (open, noon, close)"
    assert note.pct_move == pytest.approx(
        (spots["close"] - spots["open"]) / spots["open"] * 100.0)


@pytest.mark.parametrize("day", sorted(DAYS))
def test_the_gex_series_read_the_premarket_and_after_close_books(ledger, day):
    _fill(ledger, day)
    gex = GEX[day]
    note = ReviewInputsDoor(ledger).gex_series(day)
    assert isinstance(note, GexSeriesNote), note
    assert note.open_total_gex == gex["open"][0], "the GEX open is the 07:30 book's"
    assert note.close_total_gex == gex["close"][0], "the GEX close is an after-close book's"
    assert note.close_zero_gamma_level == gex["close"][1]
    assert note.rows_today == 3
    assert note.high_total_gex == max(gex["open"][0], gex["close"][0],
                                      (gex["open"][0] + gex["close"][0]) / 2)


@pytest.mark.parametrize("day", sorted(DAYS))
def test_the_chain_health_regime_came_from_an_after_close_book(ledger, day):
    """``chain_health``: the gamma regime is the session's last reading, and the contract counts
    are the session's last book's (1,082 contracts), not the partial book's (450)."""
    _fill(ledger, day)
    note = ReviewInputsDoor(ledger).chain_health(day)
    assert isinstance(note, ChainHealthNote), note
    assert note.contracts_seen == 1082, "the contract count came from a partial book"
    from tbot.llm.daily_review_inputs import gex_regime_of, move_bucket_of

    assert note.gex_regime == gex_regime_of(GEX[day]["close"][0])
    assert note.move_bucket == move_bucket_of(DAYS[day]["open"], DAYS[day]["close"])


def test_19_nov_closing_gex_flipped_sign_from_the_after_close_book(ledger):
    """The case the live ledger showed: -54.7M (the after-close book) against +123.1M."""
    day = dt.date(2026, 11, 19)
    _fill(ledger, day)
    note = ReviewInputsDoor(ledger).gex_series(day)
    assert note.close_total_gex > 0 and note.close_total_gex == pytest.approx(123.1e6)
    assert note.close_zero_gamma_level == pytest.approx(367.2)


def test_a_row_at_20_30_eastern_belongs_to_that_days_date_not_the_next(ledger):
    """01:30Z on 19 Nov is 20:30 ET on 18 Nov. It is not 19 Nov's first row."""
    day = dt.date(2026, 11, 19)
    _fill(ledger, day)
    stamp = _stamps(day)["prev_evening"]
    assert stamp.startswith("2026-11-19T01:30")
    note = ReviewInputsDoor(ledger).price_action(day)
    assert note.open_spot == DAYS[day]["open"] != DAYS[day]["prev_evening"]


def test_a_day_with_only_premarket_rows_is_unreadable_not_a_flat_day(ledger):
    day = dt.date(2026, 11, 20)
    conn = sqlite3.connect(ledger)
    stamp = _utc(day, 7, 30)
    conn.execute(
        "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen, "
        "contracts_usable, data_age_s, age_is_measured, recorded_at) VALUES (?,?,?,?,?,?,?,?,?)",
        ("c|pre", stamp, "webull_chain", 387.1, 487, 400, 4, 1, stamp))
    conn.execute(
        "INSERT INTO gex_levels (snapshot_key, snapshot_ts, total_gex, zero_gamma_level, source, "
        "recorded_at) VALUES (?,?,?,?,?,?)", ("g|pre", stamp, 116.0e6, 384.1, "webull_chain", stamp))
    conn.commit()
    conn.close()
    door = ReviewInputsDoor(ledger)
    for reader in (door.price_action, door.gex_series, door.chain_health):
        assert isinstance(reader(day), Unreadable), reader.__name__


def test_a_day_with_no_session_reads_no_rows(ledger):
    saturday = dt.date(2026, 11, 21)
    stamp = _utc(saturday, 12, 0)
    conn = sqlite3.connect(ledger)
    conn.execute(
        "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen, "
        "contracts_usable, data_age_s, age_is_measured, recorded_at) VALUES (?,?,?,?,?,?,?,?,?)",
        ("c|sat", stamp, "webull_chain", 380.0, 487, 400, 4, 1, stamp))
    conn.commit()
    conn.close()
    assert isinstance(ReviewInputsDoor(ledger).price_action(saturday), Unreadable)


def test_a_row_written_in_a_local_offset_is_placed_by_its_instant(ledger):
    """A stamp with a -05:00 offset (written by another producer) is placed by the instant it
    names, so the offset cannot move it across the session boundary."""
    day = dt.date(2026, 11, 19)
    conn = sqlite3.connect(ledger)
    for key, stamp, spot in (("in", "2026-11-19T10:00:00-05:00", 370.0),
                             ("out", "2026-11-19T21:30:00-05:00", 999.0)):
        conn.execute(
            "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen, "
            "contracts_usable, data_age_s, age_is_measured, recorded_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)", (key, stamp, "webull_chain", spot, 900, 400, 4, 1, stamp))
    conn.commit()
    conn.close()
    note = ReviewInputsDoor(ledger).price_action(day)
    assert (note.open_spot, note.close_spot, note.rows_today) == (370.0, 370.0, 1)


def test_a_review_row_at_exactly_16_00_was_dropped_from_the_session(ledger):
    """G4 verifier note 5 (c), 21 Nov 2026. The session window is open to close, BOTH inclusive.
    The fixtures above have a book at 15:59:30 and one at 16:00:00.860 and none at the bell itself,
    so a window that excluded 16:00:00 passed every test (the open boundary is pinned: an exclusive
    open fails ten of them). A book stamped exactly at the close is the session's last reading; one
    a microsecond later is the after-close book and is not."""
    day = dt.date(2026, 11, 19)
    rows = (("open", _utc(day, 9, 30), 374.00, 40e6),
            ("bell", _utc(day, 16, 0), 377.77, 88e6),
            ("after", _utc(day, 16, 0, 0.000001), 999.0, -77e6))
    conn = sqlite3.connect(ledger)
    for key, stamp, spot, total_gex in rows:
        conn.execute(
            "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen, "
            "contracts_usable, data_age_s, age_is_measured, recorded_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)", (f"c|{key}", stamp, "webull_chain", spot, 1082, 400, 4,
                                            1, stamp))
        conn.execute(
            "INSERT INTO gex_levels (snapshot_key, snapshot_ts, total_gex, zero_gamma_level, "
            "source, recorded_at) VALUES (?,?,?,?,?,?)",
            (f"g|{key}", stamp, total_gex, 370.0, "webull_chain", stamp))
    conn.commit()
    conn.close()
    door = ReviewInputsDoor(ledger)
    price = door.price_action(day)
    assert isinstance(price, PriceActionNote), price
    assert (price.open_spot, price.close_spot, price.rows_today) == (374.00, 377.77, 2), (
        "a book stamped exactly at 16:00:00 was dropped from the session, or the one after it kept")
    assert price.high_spot == 377.77
    gex = door.gex_series(day)
    assert isinstance(gex, GexSeriesNote), gex
    assert (gex.open_total_gex, gex.close_total_gex, gex.rows_today) == (40e6, 88e6, 2)
    health = door.chain_health(day)
    assert isinstance(health, ChainHealthNote), health
    from tbot.llm.daily_review_inputs import gex_regime_of

    assert health.gex_regime == gex_regime_of(88e6)
