"""The cached OPRA CSVs, and the four ways of reading them that look fine.

Every test here is named after a wrong answer that is finite, positive and
sortable, so nothing downstream would have objected to it.
"""

from __future__ import annotations

import ast
import datetime as dt
import socket
import tracemalloc
from pathlib import Path

import pytest

from tbot.research.opra_cache import (
    CBBO_HEADER,
    OHLCV_HEADER,
    PRICE_NULL,
    TS_NULL,
    decode_price,
    decode_size,
    decode_ts,
    discover,
    iter_minute_quotes,
    iter_minutes,
    iter_underlying_bars,
    opra_sessions,
)

# 2026-09-11 13:31:00 UTC = 09:31 Eastern, the close of the session's first minute.
FIRST_MINUTE_NS = 1789133460000000000
FIRST_MINUTE = dt.datetime(2026, 9, 11, 13, 31, tzinfo=dt.UTC)


def imported_modules(path: Path) -> set[str]:
    """Every module name a file imports, dotted, parsed from its AST.

    Shared with ``test_intraday_exit_replay.py``, which makes the same claim
    about the replay: research code reads the disk and never opens a socket.
    """
    tree = ast.parse(path.read_text())
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _cbbo(tmp: Path, rows: list[str], name: str = "a.bin") -> Path:
    path = tmp / name
    path.write_text(CBBO_HEADER + "\n" + "\n".join(rows) + "\n")
    return path


def _row(ts_ns: int, iid: int, bid: str, ask: str, bsz: str = "10",
         asz: str = "10", ts_event: str = str(TS_NULL),
         price: str = str(PRICE_NULL)) -> str:
    return (f"{ts_ns},{ts_event},193,30,{iid},N,{price},0,192,"
            f"{bid},{ask},{bsz},{asz},24,24")


# ------------------------------------------------------------------ decoding
def test_the_absent_sentinel_is_not_a_price_in_the_year_2554():
    """INT64_MAX is "no price" and UINT64_MAX is "no time", not values.

    Read at face value they are $9,223,372,036.85 and 2554-07-21 -- both finite,
    both positive, both sortable, and neither would raise anywhere downstream.
    A held position marked at nine billion dollars is a +900,000,000% target hit.
    """
    assert decode_price(PRICE_NULL) is None
    assert decode_price(str(PRICE_NULL)) is None
    assert decode_ts(TS_NULL) is None
    assert decode_ts(str(TS_NULL)) is None
    # And the wrong answers they would otherwise produce:
    assert PRICE_NULL / 1e9 > 9_000_000_000
    assert dt.datetime.fromtimestamp(TS_NULL / 1e9, dt.UTC).year > 2500


def test_an_absent_side_does_not_publish_a_size_of_zero():
    """The 1,941 rows with no bid all carry ``bid_sz_00 == 0``.

    That zero is not "no contracts are resting at the bid". There is no bid.
    Reading it as a size is the mistake that made every order unfillable when
    Yahoo's absent sizes were read as zero, so an absent price takes its size
    with it.
    """
    assert decode_size("0", price=None) is None
    assert decode_size("311", price=None) is None       # even a plausible number
    assert decode_size("0", price=1.03) == 0            # a real zero is kept


def test_prices_are_fixed_point_so_1030000000_is_one_dollar_and_three_cents():
    assert decode_price("1030000000") == pytest.approx(1.03)
    assert decode_price("189300000000") == pytest.approx(189.30)
    assert decode_price("0") is None                    # not a free option


def test_every_timestamp_is_timezone_aware_and_the_session_is_its_eastern_date(
        tmp_path):
    """A naive datetime here would be read as local time by ``astimezone``.

    And the session a minute belongs to is its **Eastern** date, never its UTC
    one. 21:34 Eastern is already tomorrow in UTC, and a row stamped
    2026-09-12 01:00 UTC belongs to the 2026-09-11 session -- filing it under
    the UTC date is the mistake that priced every option one session short.
    """
    at = decode_ts(FIRST_MINUTE_NS)
    assert at is not None and at.tzinfo is not None and at.utcoffset() is not None
    assert at == FIRST_MINUTE

    after_midnight_utc = int(
        dt.datetime(2026, 9, 12, 1, 34, tzinfo=dt.UTC).timestamp() * 1e9)
    path = _cbbo(tmp_path, [
        _row(FIRST_MINUTE_NS, 1, "980000000", "1000000000"),
        _row(after_midnight_utc, 2, "980000000", "1000000000"),
    ])
    regular, late = list(iter_minute_quotes(path))
    assert regular.minute_close.tzinfo is not None
    assert regular.market_date == dt.date(2026, 9, 11)
    assert late.minute_close.date() == dt.date(2026, 9, 12)     # the UTC date ...
    assert late.market_date == dt.date(2026, 9, 11)             # ... is not the session


def test_a_one_sided_quote_has_no_mid_and_is_not_tradeable(tmp_path):
    path = _cbbo(tmp_path, [
        _row(FIRST_MINUTE_NS, 1, "980000000", "1000000000"),
        _row(FIRST_MINUTE_NS, 2, str(PRICE_NULL), "1000000000", bsz="0"),
    ])
    good, one_sided = list(iter_minute_quotes(path))
    assert good.two_sided and good.mid == pytest.approx(0.99)
    assert good.bid_size == 10 and good.ask_size == 10
    assert not one_sided.two_sided
    assert one_sided.mid is None and one_sided.spread is None
    assert one_sided.spread_fraction is None
    assert one_sided.bid is None and one_sided.bid_size is None
    assert one_sided.provenance == "recorded"
    assert good.market_date == dt.date(2026, 9, 11)


def test_a_trade_that_did_not_print_is_none_rather_than_a_price_of_zero(tmp_path):
    path = _cbbo(tmp_path, [
        _row(FIRST_MINUTE_NS, 1, "980000000", "1000000000"),
        _row(FIRST_MINUTE_NS, 2, "980000000", "1000000000",
             ts_event="1789133443141636650", price="13000000000"),
    ])
    quiet, traded = list(iter_minute_quotes(path))
    assert quiet.last_trade_price is None and quiet.last_trade_at is None
    assert traded.last_trade_price == pytest.approx(13.0)
    assert traded.last_trade_at == dt.datetime(2026, 9, 11, 13, 30, 43, 141637,
                                               tzinfo=dt.UTC)


# ----------------------------------------------------------------- streaming
def test_the_loader_streams_a_session_rather_than_materialising_it(tmp_path):
    """226MB a file, 1.9 million rows. A list of them is about a gigabyte.

    Measured rather than asserted: peak allocation while consuming a 60,000-row
    file is compared against the file's own size on disk.
    """
    rows = [_row(FIRST_MINUTE_NS + (i // 500) * 60_000_000_000, i % 500,
                 "980000000", "1000000000") for i in range(60_000)]
    path = _cbbo(tmp_path, rows, name="big.bin")
    assert path.stat().st_size > 2_000_000

    tracemalloc.start()
    seen = sum(1 for _ in iter_minute_quotes(path))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert seen == 60_000
    assert peak < 1_000_000, f"peak {peak} suggests the file was materialised"


def test_minutes_are_grouped_in_file_order_and_never_silently_re_sorted(tmp_path):
    """A replay that re-ordered its input could fill on a price it had seen.

    So the grouping is over runs of equal ``ts_recv`` exactly as the file has
    them, and a file that went backwards would be visible to the caller rather
    than tidied away here.
    """
    later = FIRST_MINUTE_NS + 60_000_000_000
    path = _cbbo(tmp_path, [
        _row(later, 1, "980000000", "1000000000"),
        _row(FIRST_MINUTE_NS, 1, "980000000", "1000000000"),
    ])
    grouped = [minute for minute, _ in iter_minutes(path)]
    assert grouped == [FIRST_MINUTE + dt.timedelta(minutes=1), FIRST_MINUTE]


def test_a_malformed_row_is_skipped_rather_than_ending_the_replay(tmp_path):
    path = _cbbo(tmp_path, [
        _row(FIRST_MINUTE_NS, 1, "980000000", "1000000000"),
        "not,a,row",
        _row(FIRST_MINUTE_NS, 2, "980000000", "1000000000"),
    ])
    assert len(list(iter_minute_quotes(path))) == 2


# ---------------------------------------------------------------- discovery
def test_the_twelve_minute_subset_is_never_counted_beside_the_full_session(tmp_path):
    """Two cached files cover 2026-09-16, and one is a prefix of the other.

    228MB of full session and 6.7MB of its first twelve minutes. Concatenating
    them counts every quote in those twelve minutes twice, doubles the weight of
    the open in every statistic, and looks like nothing but a larger sample.
    """
    day = 1789565460000000000                     # 2026-09-16 13:31:00 UTC
    _cbbo(tmp_path, [_row(day + i * 60_000_000_000, 1, "980000000", "1000000000")
                     for i in range(390)], name="full.bin")
    _cbbo(tmp_path, [_row(day + i * 60_000_000_000, 1, "980000000", "1000000000")
                     for i in range(12)], name="subset.bin")

    found = discover(tmp_path)
    assert len(found) == 2                        # both are visible ...
    sessions = opra_sessions(tmp_path)
    assert list(sessions) == [dt.date(2026, 9, 16)]
    assert sessions[dt.date(2026, 9, 16)].path.name == "full.bin"   # ... one is used


def test_a_file_that_is_not_a_schema_this_module_reads_is_skipped(tmp_path):
    (tmp_path / "other.bin").write_text("a,b,c\n1,2,3\n")
    assert discover(tmp_path) == []


def test_an_ohlcv_bar_is_stamped_at_the_start_of_its_interval(tmp_path):
    """The opposite convention to cbbo-1m, and getting it wrong shifts the
    underlying a minute into the future -- which is the one direction that
    makes a replay clairvoyant."""
    path = tmp_path / "bars.bin"
    path.write_text(OHLCV_HEADER + "\n"
                    "1726560000000000000,33,2,16244,227610000000,233400000000,"
                    "227000000000,227300000000,691\n")
    bar, = list(iter_underlying_bars(path))
    assert bar.minute_open == dt.datetime(2024, 9, 17, 8, 0, tzinfo=dt.UTC)
    assert bar.close == pytest.approx(227.30)
    assert bar.volume == 691


# ------------------------------------------------------------- no networking
def test_the_loader_cannot_reach_databento(tmp_path, monkeypatch):
    """This module must not be one import away from the spend guard.

    ``tbot.data.databento`` is the only door to a billable endpoint and arming
    it is a host action reserved to the operator. Research code reads the disk.
    Both halves are checked: the source carries no such import, and a run with
    every socket poisoned still produces quotes.
    """
    import tbot.research.opra_cache as mod

    # Imports, parsed rather than grepped: the module's own docstring names
    # tbot.data.databento in order to say it is deliberately absent, and a
    # substring search cannot tell the prose from an import.
    forbidden = {"httpx", "socket", "urllib", "requests", "ssl", "http",
                 "tbot.data.databento"}
    assert imported_modules(Path(mod.__file__)) & forbidden == set()

    def no_sockets(*a, **k):                      # pragma: no cover - must not run
        raise AssertionError("the loader opened a socket")

    monkeypatch.setattr(socket, "socket", no_sockets)
    monkeypatch.setattr(socket, "create_connection", no_sockets)
    path = _cbbo(tmp_path, [_row(FIRST_MINUTE_NS, 1, "980000000", "1000000000")])
    assert len(list(iter_minute_quotes(path))) == 1


# ------------------------------------------------- W6-4: guards with no test
SEPT_15_OPEN_NS = 1789479060000000000             # 2026-09-15 13:31:00 UTC
SEPT_16_OPEN_NS = 1789565460000000000             # 2026-09-16 13:31:00 UTC
MINUTE_NS = 60_000_000_000


def _day(open_ns: int, minutes: range, name: str, tmp: Path) -> Path:
    return _cbbo(tmp, [_row(open_ns + i * MINUTE_NS, 1, "980000000", "1000000000")
                       for i in minutes], name=name)


def test_a_crossed_quote_has_no_mid_and_is_never_ranked_first(tmp_path):
    """A bid above the ask is not a market, and its "spread" is negative.

    Without ``ask >= bid`` in :attr:`MinuteQuote.two_sided`, a crossed quote
    gets a mid and a negative ``spread_fraction``. That clears
    ``max_spread_fraction`` -- every negative number does -- and sorts first on
    spread ascending, so the replay would buy at an ask *below* the bid and
    book an edge nobody could have had. Nothing in the suite failed when the
    clause was deleted.

    And the other direction, so the guard cannot grow into refusing a real
    market: a locked quote (bid == ask) and an ordinary one stay tradeable.
    """
    from tbot.research.intraday_exit_replay import ReplayConfig, _price_eligible

    cfg = ReplayConfig(
        max_cost_per_contract=250.0, min_premium=0.50, max_spread_fraction=0.05,
        min_open_interest=200, max_concurrent_positions=1, max_dte=45,
        profile="test")
    path = _cbbo(tmp_path, [
        _row(FIRST_MINUTE_NS, 1, "1500000000", "1400000000"),     # crossed
        _row(FIRST_MINUTE_NS, 2, "1400000000", "1400000000"),     # locked
        _row(FIRST_MINUTE_NS, 3, "1380000000", "1400000000"),     # ordinary
    ])
    crossed, locked, ordinary = list(iter_minute_quotes(path))

    assert crossed.bid == pytest.approx(1.50) and crossed.ask == pytest.approx(1.40)
    assert not crossed.two_sided
    assert crossed.mid is None
    assert crossed.spread is None
    assert crossed.spread_fraction is None
    assert not _price_eligible(crossed, cfg)

    assert locked.two_sided and locked.mid == pytest.approx(1.40)
    assert locked.spread_fraction == pytest.approx(0.0)
    assert _price_eligible(locked, cfg)
    assert ordinary.two_sided and _price_eligible(ordinary, cfg)


def test_an_ohlcv_slice_is_never_listed_as_an_opra_session(tmp_path):
    """The cache holds underlying bars beside the option quotes.

    Two ohlcv-1m slices sit in the live cache. Listed as OPRA sessions, each
    would be handed to ``measure_break_even_floor`` and the replay, and
    ``iter_minute_quotes`` would raise "not a cbbo-1m file" on it. The schema
    filter in :func:`opra_sessions` had no test: replacing it with
    ``if False:`` passed the suite.

    The bar file here is a single day on purpose, so that nothing but the
    schema filter can be what keeps it out.
    """
    _day(SEPT_16_OPEN_NS, range(390), "quotes.bin", tmp_path)
    bars = tmp_path / "bars.bin"
    bars.write_text(OHLCV_HEADER + "\n"
                    "1726560000000000000,33,2,16244,227610000000,233400000000,"
                    "227000000000,227300000000,691\n"
                    "1726563600000000000,33,2,16244,227610000000,233400000000,"
                    "227000000000,227300000000,691\n")
    assert {s.schema for s in discover(tmp_path)} == {"cbbo-1m", "ohlcv-1m"}

    sessions = opra_sessions(tmp_path)
    assert list(sessions) == [dt.date(2026, 9, 16)]
    assert sessions[dt.date(2026, 9, 16)].path.name == "quotes.bin"


def test_a_multi_session_slice_is_not_replayed_twice_beside_the_single_day_files(
        tmp_path, caplog):
    """A slice is keyed by its first row's date, and nothing checked its last.

    One file covering 2026-09-15 and 2026-09-16 was filed under 09-15 and kept
    beside the single-day 09-16 file, so every 09-16 minute was replayed twice
    -- the double weighting :func:`opra_sessions` exists to prevent. The
    session a row belongs to is its Eastern date, so a slice whose first and
    last rows disagree on it is more than one session, and it is refused,
    loudly, rather than replayed.

    And the other direction: a single session whose last row is past UTC
    midnight is still one Eastern session and is still used.
    """
    rows = ([_row(SEPT_15_OPEN_NS + i * MINUTE_NS, 1, "980000000", "1000000000")
             for i in range(389)]
            + [_row(SEPT_16_OPEN_NS + i * MINUTE_NS, 1, "980000000", "1000000000")
               for i in range(389)])
    _cbbo(tmp_path, rows, name="two_days.bin")
    _day(SEPT_16_OPEN_NS, range(389), "sept16.bin", tmp_path)
    # 2026-09-11 13:31 UTC to 2026-09-12 00:30 UTC: 20:30 Eastern, one session.
    _day(FIRST_MINUTE_NS, range(660), "late_utc.bin", tmp_path)

    with caplog.at_level("WARNING", logger="tbot.research.opra_cache"):
        sessions = opra_sessions(tmp_path)

    assert {d: s.path.name for d, s in sessions.items()} == {
        dt.date(2026, 9, 11): "late_utc.bin",
        dt.date(2026, 9, 16): "sept16.bin",
    }
    assert "two_days.bin" in caplog.text


def test_two_disjoint_slices_of_one_session_do_not_silently_drop_half_the_day(
        tmp_path, caplog):
    """Widest-wins is only right when the narrower slice is inside the wider.

    An AM pull and a PM pull of the same session are not nested. Widest-wins
    kept the PM and dropped the morning without a word, and the replay then
    reported a partial day as the session. Neither slice is the session, and
    concatenating them risks counting any overlap twice, so the day is refused
    and the refusal names both files.

    And the other direction, the case the live cache holds today: a prefix of
    the full session is still dropped in favour of the full session, quietly.
    """
    _day(SEPT_16_OPEN_NS, range(180), "am.bin", tmp_path)
    _day(SEPT_16_OPEN_NS, range(180, 389), "pm.bin", tmp_path)
    _day(SEPT_15_OPEN_NS, range(389), "sept15_full.bin", tmp_path)
    _day(SEPT_15_OPEN_NS, range(11), "sept15_prefix.bin", tmp_path)

    with caplog.at_level("WARNING", logger="tbot.research.opra_cache"):
        sessions = opra_sessions(tmp_path)

    assert {d: s.path.name for d, s in sessions.items()} == {
        dt.date(2026, 9, 15): "sept15_full.bin",
    }
    assert "am.bin" in caplog.text and "pm.bin" in caplog.text
    assert "sept15_prefix.bin" not in caplog.text
