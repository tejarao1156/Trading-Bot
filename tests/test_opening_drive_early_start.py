"""The opening drive may enter from 09:31 ET, and the switch is one line.

The operator asked for this five times between 28 Sep and 3 Oct 2026: "start
trading from [09:31]", "why is that 946?". It was answered as a question and
turned into research instead of being built. The research said, plainly, that
eight years of the underlying show no measurable difference between start
times and that the spread is wider at the open ($5.00 round trip at 09:31
against $3.00 at 09:46). The operator's answer was "Go": a paper-only change,
one contract, every risk and cost rule unchanged, and a rollback.

What is under test is therefore not whether 09:31 pays. It is that the change
reaches the running bot, can be undone where the undoing is obeyed (the service
environment or the settings row; NOT the code default, which a seeded row
outranks), and does not open a way to trade on a book or a bar that is not
today's.

Each test is named after the mistake it guards, and each was mutation-proven:
the defect was reinstated, the named test failed, the defect was removed.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json

import pytest

from tbot.app import _make_proposer, build
from tbot.config import DEFAULTS, load_config
from tbot.data.bars import Bar, BarSeries
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.nasdaq_chain import ASSUMED_DELAY_S
from tbot.engine import CycleResult
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio, affordable_cap
from tbot.shadow_learning.compute.opening_drive import (
    OpeningDriveLog,
    book_captured_at,
    book_refusal,
    drive_budget,
    read_drive,
    select_contract,
)
from tbot.storage.config_table import BOUNDS, RELATIONS, validate_overlay
from tests.legacy_caps import LEGACY_CAPS
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401

NEW = "opening_drive_first_entry_min"
OLD = "opening_drive_start_min"
DAY = dt.date(2026, 9, 8)               # an ordinary Tuesday, open 09:30 ET


def _et(hh: int, mm: int, ss: int = 0, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=ET)


def _one_minute_bars(*, open_px: float = 400.0, closes: dict[str, float],
                     day: dt.date = DAY) -> BarSeries:
    """Webull-shaped final one-minute bars. ``closes`` maps "HH:MM" to a close.

    Every bar opens at the price the previous one closed at, so the 09:30 bar's
    open is the official open and its close is the first print.
    """
    bars: list[Bar] = []
    prev = open_px
    for hhmm, close in sorted(closes.items()):
        hh, mm = (int(p) for p in hhmm.split(":"))
        bars.append(Bar(ts=_et(hh, mm, day=day), open=prev, high=max(prev, close),
                        low=min(prev, close), close=close, volume=100_000))
        prev = close
    return BarSeries("TSLA", "1m", bars)


def _five_minute_bars(*, open_px: float, newest_at: dt.time, newest_close: float,
                      day: dt.date = DAY) -> BarSeries:
    only_first = (newest_at.hour, newest_at.minute) == (9, 30)
    first_close = newest_close if only_first else open_px
    bars = [Bar(ts=_et(9, 30, day=day), open=open_px, high=max(open_px, first_close),
                low=min(open_px, first_close), close=first_close, volume=1_000_000)]
    t = _et(9, 35, day=day)
    end = _et(newest_at.hour, newest_at.minute, day=day)
    while t < end:
        bars.append(Bar(ts=t, open=open_px, high=open_px, low=open_px,
                        close=open_px, volume=500_000))
        t += dt.timedelta(minutes=5)
    if end > _et(9, 30, day=day):
        bars.append(Bar(ts=end, open=open_px, high=max(open_px, newest_close),
                        low=min(open_px, newest_close), close=newest_close,
                        volume=500_000))
    return BarSeries("TSLA", "5m", bars)


@pytest.fixture()
def config():
    """The shipped paper configuration, with only the fire cap and window end
    stated, so a default that drifts is a default these tests see."""
    return load_config({}) | {"opening_drive_max_fires_per_day": 1,
                              "opening_drive_end_min": 28.0}


@pytest.fixture()
def log(tmp_path):
    return OpeningDriveLog(path=tmp_path / "opening_drive.json")


def _read(config, at, series, log, *, webull: bool = True):
    kw = dict(final_only=True, source="webull") if webull else {}
    return read_drive(now=at, series=series, config=config, drive_log=log,
                      venue_is_remote=False, **kw)


# ========================================================== the key and the row
def _live_row_app(tmp_path, rows: dict, env: dict | None = None):
    """The app built the way the live service builds it: DEFAULTS, then the
    settings table (here the last-known-good cache the service falls back to,
    which mirrors the table), then the overlay."""
    (tmp_path / "config_cache.json").write_text(json.dumps(rows))
    return build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
                  **(env or {})})


def test_a_changed_default_did_not_reach_the_running_bot_because_a_settings_row_outranked_it(
        tmp_path):
    """The live settings table holds ``opening_drive_start_min = 16.0``.

    A row outranks a default (``storage/config_sync.py``), so editing that
    default alone would have changed nothing on the running bot and nothing
    anywhere would have said so. The start now lives under a NEW key with no
    row. Build the config as the service does, row included, and the drive
    must read its first signal at 09:31, not 09:46.
    """
    live_rows = {
        "capital": 1000.0, "max_position_fraction": 0.25,
        "max_cost_per_contract": 250.0, "opening_drive_enabled": True,
        OLD: 16.0,
    }
    app = _live_row_app(tmp_path, live_rows)
    try:
        assert app.config[NEW] == 1.0, (
            f"the running bot's drive start is {app.config.get(NEW)!r}, not 1.0; "
            f"a stale {OLD}=16.0 row is still deciding it")
        series = _one_minute_bars(closes={"09:30": 401.6})
        reading = read_drive(now=_et(9, 31, 30), series=series, config=app.config,
                             drive_log=None, venue_is_remote=False,
                             final_only=True, source="webull")
        assert reading.in_window and reading.fires, (
            f"the live-built config still waits: {reading.why}")
        # and 09:46 was the old answer for the same reading
        waits = read_drive(now=_et(9, 31, 30), series=series,
                           config=app.config | {NEW: 16.0}, drive_log=None,
                           venue_is_remote=False, final_only=True, source="webull")
        assert waits.fires is False and "09:46" in waits.why
    finally:
        app.close()


def test_the_old_keys_stale_row_is_refused_not_obeyed():
    """Retired, the way ``opening_drive_max_cost_fraction`` was: not in DEFAULTS,
    so its row is refused with a complaint and read by nothing."""
    assert OLD not in DEFAULTS
    accepted, complaints = validate_overlay({OLD: 16.0}, DEFAULTS)
    assert OLD not in accepted
    assert any(OLD in c for c in complaints), complaints
    assert OLD not in BOUNDS, "a bound for a retired key is a stale entry"


def test_the_new_key_ships_at_nine_thirty_one_and_is_bounded_like_its_neighbours():
    assert DEFAULTS[NEW] == 1.0
    lo, hi = BOUNDS[NEW]
    assert lo == 1.0, "one bar: the first final one-minute bar closes at 09:31"
    assert hi == 60.0
    assert lo <= DEFAULTS[NEW] <= hi
    for good in (1.0, 5.0, 16.0, 60.0):
        ok, _ = validate_overlay({NEW: good}, DEFAULTS)
        assert ok[NEW] == good, good
    for bad in (0.0, 0.5, -3.0, 61.0):
        accepted, complaints = validate_overlay({NEW: bad}, DEFAULTS)
        assert NEW not in accepted, bad
        assert any(NEW in c for c in complaints), (bad, complaints)


class _RowStore:
    """A settings table's mirror: rows keyed by name, ``ON CONFLICT DO NOTHING``.

    The real ``ConfigTable.seed`` runs against it, so what the first boot with
    Postgres reachable writes is what the test then reads back.
    """
    enabled = True

    def __init__(self):
        self.rows: dict[str, str] = {}

    def apply_schema(self, sql):
        return True

    def connect(self):
        return False            # nothing to purge from a stub

    def write(self, table, row, conflict_key=None):
        self.rows.setdefault(row["key"], row["value_json"])
        return True


def _seeded_overlay(*, extra: dict | None = None) -> dict:
    """What ``build`` reads back after ``seed`` has run, through the real
    validator: every default is a row, then the operator's own rows on top."""
    from tbot.storage.config_table import ConfigTable
    store = _RowStore()
    ConfigTable(mirror=store).seed(DEFAULTS, now="2026-10-03T00:00:00Z")
    rows = {k: json.loads(v) for k, v in store.rows.items()}
    rows.update(extra or {})
    accepted, _ = validate_overlay(rows, DEFAULTS)
    return accepted


def test_editing_the_default_alone_did_not_roll_the_drive_back_once_the_row_was_seeded():
    """The documented rollback said "set this to 16.0" in ``config.py``.

    ``ConfigTable.seed`` writes every default as a row on the first boot with
    Postgres reachable, so the new key is a row of 1.0 from then on, and a row
    outranks a default. Composed with the real functions: the default edited to
    16.0 still reads 1.0, and the drive keeps entering from 09:31 with nothing
    but a WARNING to say so. The same mistake the first test in this file is
    about, on the way back.
    """
    from tbot.storage.config_sync import apply_overlay
    rows = _seeded_overlay()
    assert rows[NEW] == 1.0, "the seed did not write the new key as a row"
    edited_default = load_config({}) | {NEW: 16.0}
    got = apply_overlay(edited_default, rows, env={})
    assert got[NEW] == 1.0, (
        "the table no longer outranks the default; the rollback comment in "
        "config.py (and the next test) are stale")


def test_the_rollback_to_nine_forty_six_reaches_the_seeded_running_bot(
        tmp_path, config, log):
    """Both rollbacks that work, through the composition ``build`` runs, with the
    seeded row of 1.0 present. The app is built, not hand-assembled."""
    from tbot.storage.config_sync import apply_overlay
    series = _one_minute_bars(closes={"09:30": 401.6, "09:44": 401.7,
                                      "09:45": 401.7})
    seeded = _seeded_overlay()
    assert seeded[NEW] == 1.0

    # 1. the environment: outranks the row.
    env = {"TBOT_OPENING_DRIVE_FIRST_ENTRY_MIN": "16.0"}
    by_env = apply_overlay(load_config(env), seeded, env=env)
    assert by_env[NEW] == 16.0
    # 2. the row itself, set to 16.0.
    by_row = apply_overlay(load_config({}), _seeded_overlay(extra={NEW: 16.0}),
                           env={})
    assert by_row[NEW] == 16.0

    for name, rolled in (("environment", by_env), ("row", by_row)):
        rolled = rolled | {"opening_drive_max_fires_per_day": 1,
                           "opening_drive_end_min": 28.0}
        assert _read(rolled, _et(9, 31, 30), series, log).fires is False, name
        assert _read(rolled, _et(9, 45, 59), series, log).fires is False, name
        assert _read(rolled, _et(9, 46, 0), series, log).fires is True, name
    # shipped, over the seeded 1.0 row, the same minute fires
    shipped = apply_overlay(load_config({}), seeded, env={})
    assert shipped[NEW] == 1.0
    assert _read(shipped | {"opening_drive_max_fires_per_day": 1,
                            "opening_drive_end_min": 28.0},
                 _et(9, 31, 30), log=log, series=series).fires is True

    # and through the app itself, the way the service builds it
    for case, rows, app_env in (
            ("environment over a seeded row", {NEW: 1.0}, env),
            ("the row set to 16.0", {NEW: 16.0}, None)):
        sub = tmp_path / case.replace(" ", "_")
        sub.mkdir()
        app = _live_row_app(sub, rows, app_env)
        try:
            assert app.config[NEW] == 16.0, case
        finally:
            app.close()


def test_the_rollback_instructions_in_the_code_name_a_rollback_that_works():
    """The comment on the key is what an operator reads under pressure. It must
    name the environment variable and say that the default alone is not it."""
    import inspect

    from tbot import config as cfg_module
    text = inspect.getsource(cfg_module)
    at = text.index('"opening_drive_first_entry_min": 1.0')
    comment = text[max(0, at - 3_500):at]
    assert "TBOT_OPENING_DRIVE_FIRST_ENTRY_MIN=16.0" in comment
    assert "editing THIS default is not where" in comment
    assert "The rollback is one line: set this to 16.0" not in comment


def test_the_prod_profile_still_bars_the_drive_at_nine_thirty_one(log):
    prod = load_config({"TBOT_PROFILE": "prod"})
    series = _one_minute_bars(closes={"09:30": 405.0})
    reading = _read(prod, _et(9, 31, 30), series, log)
    assert reading.fires is False
    assert "prod" in reading.why


def test_the_new_key_is_below_the_window_end_by_relation_not_by_range():
    """RELATIONS names the new key. A start at or past the end is an empty
    window that logs nothing anyone would read as a fault."""
    assert any(lower == NEW and upper == "opening_drive_end_min"
               for lower, upper, _, _ in RELATIONS)
    assert not any(OLD in (lower, upper) for lower, upper, _, _ in RELATIONS)
    accepted, complaints = validate_overlay(
        {NEW: 40.0}, {**DEFAULTS, "opening_drive_end_min": 30.0})
    assert accepted == {}
    assert any(NEW in c and "opening_drive_end_min" in c for c in complaints)
    ok, _ = validate_overlay({NEW: 1.0}, {**DEFAULTS, "opening_drive_end_min": 28.0})
    assert ok == {NEW: 1.0}


# ======================================================= the first signal, 09:31
def test_the_first_signal_waited_sixteen_minutes_on_live_one_minute_bars(config, log):
    """On Webull's final 1-minute bars the 09:30 bar is closed at 09:31:00 and
    the drive may read it then. It may not read it a second before."""
    series = _one_minute_bars(closes={"09:30": 401.6})        # +0.40% from 400
    early = _read(config, _et(9, 30, 59), series, log)
    assert early.fires is False and early.in_window is False
    first = _read(config, _et(9, 31, 0), series, log)
    assert first.fires and first.direction == "up"
    assert first.session_open == pytest.approx(400.0)
    assert first.move == pytest.approx(0.004)
    assert "webull 1m bar" in first.why
    assert first.bar_age_s == pytest.approx(60.0)


def test_the_forming_minute_is_not_a_print_at_nine_thirty_one(config, log):
    """At 09:31:30 the 09:31 bar is still forming. Its close is a price that has
    not finished being made; the signal is the closed 09:30 bar's, and a forming
    bar that would flip the answer must not."""
    series = _one_minute_bars(closes={"09:30": 400.4, "09:31": 405.0})
    reading = _read(config, _et(9, 31, 30), series, log)
    assert reading.fires is False                 # +0.10%, not the forming +1.25%
    assert reading.move == pytest.approx(0.001)


def _flat_minutes_until(newest: dt.datetime, *, last_close: float) -> BarSeries:
    """Final one-minute bars from 09:30 to ``newest`` inclusive, flat at 400.00
    except the last, which closes at ``last_close``."""
    bars: list[Bar] = []
    t = _et(9, 30)
    while t <= newest:
        close = last_close if t == newest else 400.0
        bars.append(Bar(ts=t, open=400.0, high=max(400.0, close),
                        low=min(400.0, close), close=close, volume=1))
        t += dt.timedelta(minutes=1)
    return BarSeries("TSLA", "1m", bars)


@pytest.mark.parametrize("minute", list(range(33, 58)))
def test_the_earlier_start_never_trades_on_an_old_one_minute_bar(
        config, log, minute):
    """Every minute of the widened window, on the Webull path. The bound is
    three bar widths (180 s): the same cycle, the same +0.50% move, differs only
    in how old the newest final bar is. 190 s old is refused; 130 s old is read.

    A bound that only binds late in the window would let the new 09:31-09:46
    stretch trade on a feed that stopped, which is the defect the
    ``opening_drive_max_bar_age_s`` setting exists to stop.
    """
    now = _et(9, minute, 10)
    floor = now.replace(second=0)
    stale = _flat_minutes_until(floor - dt.timedelta(minutes=3), last_close=402.0)
    fresh = _flat_minutes_until(floor - dt.timedelta(minutes=2), last_close=402.0)
    refused = _read(config, now, stale, log)
    assert refused.fires is False and refused.bar_age_s == pytest.approx(190.0)
    assert "old" in refused.why and "limit" in refused.why, refused.why
    read = _read(config, now, fresh, log)
    assert read.fires is True and read.bar_age_s == pytest.approx(130.0)


@pytest.mark.parametrize("minute", [31, 32])
def test_nothing_is_read_at_the_very_start_unless_the_first_bar_has_closed(
        config, log, minute):
    """09:31 and 09:32 have no stale scenario (the newest closed bar is at most
    130 s old), so the only way to be wrong is to read a bar that has not closed.

    The series carries the closed bars (+0.10% from the open, below the 0.30%
    trigger) and the bar still forming at the decision minute, whose close would
    be +1.25%. Before, the series held the forming bar alone, so the drive
    refused on "no bar stamped at the official open" and ignoring ``final_only``
    went unseen. Here the official open is present, so the forming bar's close is
    the only thing that can make this fire.
    """
    now = _et(9, minute, 10)
    closed = {f"09:{m:02d}": 400.4 for m in range(30, minute)}
    series = _one_minute_bars(closes={**closed, f"09:{minute:02d}": 405.0})
    assert any(b.ts == _et(9, minute) for b in series.bars)      # it is there
    reading = _read(config, now, series, log)
    assert reading.fires is False
    assert reading.move == pytest.approx(0.001), reading.why     # the closed bar's
    assert reading.bar_age_s == pytest.approx(70.0)


def test_the_earlier_start_never_trades_on_a_five_minute_bar_past_its_bound(
        config, log):
    """Any other bar source: the staleness bound still binds at every minute the
    window now covers. The 09:30 five-minute bar read at 09:44:30 is fourteen
    minutes old, past the 13-minute limit, and the answer is "no print"."""
    series = _five_minute_bars(open_px=400.0, newest_at=dt.time(9, 30),
                               newest_close=402.0)
    young = _read(config, _et(9, 41, 0), series, log, webull=False)
    assert young.fires is True and young.bar_age_s == pytest.approx(660.0)
    old = _read(config, _et(9, 44, 30), series, log, webull=False)
    assert old.fires is False
    assert "old" in old.why and "limit" in old.why
    assert old.bar_age_s == pytest.approx(870.0)


def test_yesterdays_bars_are_not_todays_at_nine_thirty_one(config, log):
    """A cached series left over from the previous session still has bars.

    Asked twice, because two gates stand between yesterday's bars and a move:
    ``read_drive`` finds no bar at today's official open, and ``latest_print``
    -- reached directly here, where the first gate cannot hide it -- finds no
    bar from this session.
    """
    from tbot.shadow_learning.compute.opening_drive import latest_print
    yesterday = dt.date(2026, 9, 4)
    series = _one_minute_bars(closes={"09:30": 405.0, "09:31": 405.0}, day=yesterday)
    reading = _read(config, _et(9, 31, 30), series, log)
    assert reading.fires is False
    price, _, why = latest_print(series, session_for(DAY), _et(9, 31, 30),
                                 max_age_s=180.0, final_only=True, source="webull")
    assert price is None and "no bars from this session" in why


def test_a_bar_stamped_after_the_decision_is_not_known_yet(config, log):
    """On the path that does not drop unfinished bars (any non-Webull source),
    a bar stamped 09:32 is the future at 09:31:20 and must not be the print."""
    series = _one_minute_bars(closes={"09:30": 400.0, "09:32": 405.0})
    reading = _read(config, _et(9, 31, 20), series, log, webull=False)
    assert reading.fires is False and reading.move == pytest.approx(0.0)


# ==================================================== the book is today's, or not
def _quote(strike: float, right: str, expiry: dt.date, *, bid: float, ask: float,
           delta: float, quoted_at: dt.datetime | None = None) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=expiry, right=right, strike=strike, bid=bid, ask=ask,
        bid_size=50, ask_size=50, last=(bid + ask) / 2, volume=8000.0,
        open_interest=5000.0, iv=0.45, delta=delta, gamma=0.01, theta=-0.20,
        vega=0.20, quoted_at=quoted_at)


def _book(*, snapshot_ts, ingest_ts, publisher_stamped=True, assumed_delay_s=0.0,
          age_basis=None, quotes=None, source="webull_chain") -> ChainSnapshot:
    expiry = DAY + dt.timedelta(days=3)
    quotes = quotes if quotes is not None else [
        _quote(402.0, "C", expiry, bid=0.88, ask=0.90, delta=0.30)]
    return ChainSnapshot(source=source, snapshot_ts=snapshot_ts,
                         ingest_ts=ingest_ts, spot=401.0, quotes=quotes,
                         publisher_stamped=publisher_stamped,
                         assumed_delay_s=assumed_delay_s, age_basis=age_basis)


def _fire_reading(at):
    from tbot.shadow_learning.compute.opening_drive import DriveReading
    return DriveReading(at=at, fires=True, in_window=True, direction="up",
                        move=0.004, session_open=400.0, last=401.6, why="fired")


def test_a_book_captured_before_the_bell_was_priced_as_todays(config):
    """The previous session's last book, wearing today's timestamp.

    Measured: all nine opening-window Nasdaq books were 100.0% identical to the
    previous session's last book. At 09:31 a Webull book whose own stamp is
    09:29:50 is exactly that, and the drive must not buy from it however fresh
    its ingest time looks.
    """
    at = _et(9, 31, 20)
    before = _book(snapshot_ts=_et(9, 29, 50), ingest_ts=at, age_basis="measured_stamps")
    after = _book(snapshot_ts=_et(9, 30, 40), ingest_ts=at, age_basis="measured_stamps")
    assert select_contract(before, _fire_reading(at), asof=DAY, config=config) is None
    assert select_contract(after, _fire_reading(at), asof=DAY, config=config) is not None
    assert "before the official open" in (
        book_refusal(before, _fire_reading(at)) or "")
    assert book_refusal(after, _fire_reading(at)) is None


def test_a_book_with_no_capture_time_is_refused_not_assumed(config):
    """Unknown is not zero: a book that cannot say when it was struck is not
    allowed to be today's."""
    at = _et(9, 31, 20)
    book = _book(snapshot_ts=_et(9, 31, 15), ingest_ts=at, age_basis="measured_stamps")
    naive = dataclasses.replace(book, snapshot_ts=dt.datetime(2026, 9, 8, 9, 31, 15))
    missing = dataclasses.replace(book, snapshot_ts=None)
    no_ingest = dataclasses.replace(book, ingest_ts=None)
    for broken in (naive, missing, no_ingest):
        assert book_captured_at(broken) is None
        assert select_contract(broken, _fire_reading(at), asof=DAY,
                               config=config) is None
        assert book_refusal(broken, _fire_reading(at))


def test_a_source_whose_age_is_only_assumed_keeps_the_fifteen_minute_floor(config):
    """The old floor, kept for every source that does not stamp its own capture.

    The Nasdaq-era chain is ``ASSUMED_DELAY_S`` behind by assumption. At open+14
    its freshest content is stamped one minute before the bell. The arithmetic
    that used to live in a settings bound (15.0 minutes) now lives where the book
    is in hand, and applies to exactly the sources that need it.

    **What this pins, and what the first version did not.** It declared exactly
    900 s on every book, so deleting ``age = max(age, ASSUMED_BOOK_DELAY_S)``
    left it green (an independent reviewer reinstated that defect on 3 Oct 2026
    and only a different test failed). The floor is a lower bound on the CLAIM,
    so the claim is what varies here: a book that claims less than 900 s must be
    judged as 900 s behind, and a book that claims more is judged on its claim.
    A source that says "5 minutes behind" and is believed prices the previous
    session's last book at open+9.
    """
    floor = ASSUMED_DELAY_S
    for claimed in (0.0, 60.0, 300.0, floor - 1.0, floor, floor + 600.0):
        for hh, mm, ss in ((9, 31, 30), (9, 40, 30), (9, 44, 30), (9, 45, 0),
                           (9, 45, 31), (10, 10, 0), (10, 31, 0)):
            at = _et(hh, mm, ss)
            book = _book(snapshot_ts=at, ingest_ts=at, publisher_stamped=False,
                         assumed_delay_s=claimed, source="nasdaq_chain")
            behind = max(claimed, floor)
            expect_ok = (at - _et(9, 30)).total_seconds() >= behind
            picked = select_contract(book, _fire_reading(at), asof=DAY, config=config)
            assert (picked is not None) is expect_ok, (
                claimed, at.time(), book_refusal(book, _fire_reading(at)))
            assert book_captured_at(book) == at - dt.timedelta(seconds=behind)


def test_a_legacy_unstamped_source_claiming_no_delay_is_still_treated_as_delayed(
        config):
    """``assumed_delay_s`` 0.0 on an unstamped book is a claim of zero age that
    nobody measured. The floor is the declared delay, not the claim."""
    at = _et(9, 31, 20)
    book = _book(snapshot_ts=at, ingest_ts=at, publisher_stamped=False,
                 assumed_delay_s=0.0, source="cboe_delayed")
    assert select_contract(book, _fire_reading(at), asof=DAY, config=config) is None
    late = _et(9, 46, 0)
    assert select_contract(
        dataclasses.replace(book, snapshot_ts=late, ingest_ts=late),
        _fire_reading(late), asof=DAY, config=config) is not None


def test_a_webull_book_that_declares_a_delay_is_judged_on_the_worse_age(config):
    """``declared_delay`` wins when the vendor says the book is 15 minutes behind
    though its stamps look fresh: the measured age is small and the assumed
    excess carries the rest. The capture is ingest minus the WHOLE age."""
    at = _et(9, 31, 20)
    expiry = DAY + dt.timedelta(days=3)
    stamped = [_quote(402.0, "C", expiry, bid=0.88, ask=0.90, delta=0.30,
                      quoted_at=_et(9, 31, 15))]
    delayed = _book(snapshot_ts=_et(9, 31, 15), ingest_ts=at, publisher_stamped=False,
                    assumed_delay_s=400.0, age_basis="declared_delay", quotes=stamped)
    assert delayed.stamped_quotes, "the fixture must carry the rows' own stamps"
    # 400 declared + 5 measured = 405 s, deliberately NOT the 900 s floor: the
    # whole age is subtracted, and a floor wrongly applied to a measured book
    # would give 900 and fail here.
    assert book_captured_at(delayed) == at - dt.timedelta(seconds=405)
    assert select_contract(delayed, _fire_reading(at), asof=DAY,
                           config=config) is None


def _age_rule_before_the_hardening(snapshot):
    """``book_captured_at`` exactly as merged on 3 Oct 2026 (36dfc9f), kept here
    as the reference the differential below is measured against."""
    stamped = bool(snapshot.publisher_stamped)
    age = float(snapshot.data_age_s)
    if not stamped and snapshot.age_basis is None:
        age = max(age, ASSUMED_DELAY_S)
    captured = snapshot.ingest_ts - dt.timedelta(seconds=age)
    if stamped:
        captured = min(captured, snapshot.snapshot_ts)
    return captured


def test_a_webull_book_with_no_stamps_declaring_no_delay_was_treated_as_measured(
        config):
    """The one shape that got past the 900 s floor.

    ``webull_chain`` falls back to ``snapshot_ts = ingest_ts``,
    ``publisher_stamped=False`` and ``age_basis="declared_delay"`` when no
    quotable hot row carries a vendor ``quote_time``, with ``assumed_delay_s``
    the vendor's DECLARED delay. The production feed declares 0 s. The guard read
    ``age_basis`` as "this age was measured", so the book was "captured at
    ingest", the floor did not apply, no row carried a stamp for the row filter
    to refuse, and ``select_contract`` priced it at 09:31:54. Nothing was
    measured: a declared zero is the unknown the floor exists for.

    The vendor has never sent this (945,493 recorded rows, every one stamped);
    the guard must not rely on that.
    """
    at = _et(9, 31, 54)
    book = _book(snapshot_ts=at, ingest_ts=at, publisher_stamped=False,
                 assumed_delay_s=0.0, age_basis="declared_delay")
    assert not book.stamped_quotes
    assert book_captured_at(book) == at - dt.timedelta(seconds=ASSUMED_DELAY_S)
    assert "before the official open" in (book_refusal(book, _fire_reading(at)) or "")
    assert select_contract(book, _fire_reading(at), asof=DAY, config=config) is None
    # the same book once it really is 15 minutes into the session is priced
    late = _et(9, 46, 0)
    later = dataclasses.replace(book, snapshot_ts=late, ingest_ts=late)
    assert select_contract(later, _fire_reading(late), asof=DAY,
                           config=config) is not None


def test_a_webull_book_whose_rows_carry_their_own_stamps_is_still_measured(config):
    """The control for the hardening: stamps present, so the age is measured and
    the capture is ingest minus the WHOLE age, as before. A fresh 4-second book
    at 09:31 must still be priced, or the hardening has killed the feature."""
    at = _et(9, 31, 54)
    expiry = DAY + dt.timedelta(days=3)
    rows = [_quote(402.0, "C", expiry, bid=0.88, ask=0.90, delta=0.30,
                   quoted_at=at - dt.timedelta(seconds=4)),
            _quote(404.0, "C", expiry, bid=0.60, ask=0.62, delta=0.22)]   # one unstamped
    measured = _book(snapshot_ts=at - dt.timedelta(seconds=4), ingest_ts=at,
                     age_basis="measured_stamps", quotes=rows)
    assert book_captured_at(measured) == at - dt.timedelta(seconds=4)
    assert select_contract(measured, _fire_reading(at), asof=DAY,
                           config=config) is not None
    # declared 15 minutes over fresh stamps is the worse-of case: still measured
    worse = _book(snapshot_ts=at - dt.timedelta(seconds=4), ingest_ts=at,
                  publisher_stamped=False, assumed_delay_s=300.0,
                  age_basis="declared_delay", quotes=rows)
    # 300 declared + 4 measured = 304 s, below the 900 s floor on purpose: a
    # measured book is judged on its own whole age, never lifted to the floor.
    assert book_captured_at(worse) == at - dt.timedelta(seconds=304)


def test_the_hardened_book_age_changes_only_the_unstamped_declared_shape():
    """Differential over every combination the book can be in: the capture time
    is identical to the merged rule everywhere EXCEPT a book that is not
    publisher-stamped, states an ``age_basis`` and has no stamped row, whose
    age is under the floor. There it can only move EARLIER (stricter), to
    ``ingest - 900 s``. Nothing becomes more permissive."""
    expiry = DAY + dt.timedelta(days=3)
    at = _et(9, 31, 54)
    diverged: list[tuple] = []
    seen = 0
    for stamped in (True, False):
        for basis in (None, "measured_stamps", "declared_delay"):
            for has_row_stamp in (True, False):
                for claimed in (0.0, 5.0, 300.0, 895.0, 900.0, 1200.0):
                    for lag in (0.0, 5.0, 60.0):
                        rows = [_quote(402.0, "C", expiry, bid=0.88, ask=0.90,
                                       delta=0.30,
                                       quoted_at=(at - dt.timedelta(seconds=lag)
                                                  if has_row_stamp else None))]
                        book = _book(snapshot_ts=at - dt.timedelta(seconds=lag),
                                     ingest_ts=at, publisher_stamped=stamped,
                                     assumed_delay_s=claimed, age_basis=basis,
                                     quotes=rows)
                        before = _age_rule_before_the_hardening(book)
                        after = book_captured_at(book)
                        seen += 1
                        if after != before:
                            diverged.append((stamped, basis, has_row_stamp, claimed,
                                             lag))
                            assert after < before, "the hardening became more permissive"
                            assert after == at - dt.timedelta(seconds=ASSUMED_DELAY_S)
    assert seen == 2 * 3 * 2 * 6 * 3
    assert diverged, "the grid never reached the hole, so it proves nothing"
    for stamped, basis, has_row_stamp, claimed, lag in diverged:
        assert (not stamped and basis is not None and not has_row_stamp
                and claimed + lag < ASSUMED_DELAY_S), (
            stamped, basis, has_row_stamp, claimed, lag)
    # and the converse: every book of that shape under the floor DID move
    expected = sum(1 for basis in ("measured_stamps", "declared_delay")
                   for claimed in (0.0, 5.0, 300.0, 895.0, 900.0, 1200.0)
                   for lag in (0.0, 5.0, 60.0) if claimed + lag < ASSUMED_DELAY_S)
    assert len(diverged) == expected


def test_a_row_stamped_before_the_bell_is_not_ranked_beside_todays(config):
    """A book can be stamped after the bell as a whole while one row, not
    updated since yesterday, still carries last session's quote time. Rank only
    what is today's: the stale row is dropped before comparing, not after."""
    at = _et(9, 31, 40)
    expiry = DAY + dt.timedelta(days=3)
    stale = _quote(400.0, "C", expiry, bid=0.95, ask=0.97, delta=0.45,
                   quoted_at=_et(16, 0, day=DAY - dt.timedelta(days=1)))
    today = _quote(402.0, "C", expiry, bid=0.88, ask=0.90, delta=0.30,
                   quoted_at=_et(9, 31, 5))
    book = _book(snapshot_ts=_et(9, 31, 5), ingest_ts=at, age_basis="measured_stamps",
                 quotes=[stale, today])
    picked = select_contract(book, _fire_reading(at), asof=DAY, config=config)
    assert picked is not None and picked.occ_symbol == today.occ_symbol, (
        "the higher-delta row stamped yesterday was chosen")
    only_stale = dataclasses.replace(book, quotes=[stale])
    assert select_contract(only_stale, _fire_reading(at), asof=DAY,
                           config=config) is None


def test_an_unstamped_row_in_a_stamped_book_is_judged_by_the_book(config):
    """Rows that carry no quote time (``None``) are not refused for it: the
    book's own capture time is the evidence, and absent row evidence is not
    evidence against."""
    at = _et(9, 31, 20)
    book = _book(snapshot_ts=_et(9, 30, 40), ingest_ts=at, age_basis="measured_stamps")
    assert select_contract(book, _fire_reading(at), asof=DAY, config=config) is not None


def test_the_old_floor_arithmetic_and_the_assumed_delay_cannot_drift_apart():
    """The legacy floor is the nasdaq chain's declared delay, imported."""
    from tbot.shadow_learning.compute import opening_drive as od
    assert od.ASSUMED_BOOK_DELAY_S == ASSUMED_DELAY_S


# ============================== pricing at 09:31: the recorded Webull ask alone
AT = dt.datetime(2026, 9, 3, 9, 31, 49, tzinfo=ET)
HALF = 0.5


@pytest.fixture()
def app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    a.config["opening_drive_budget_share"] = HALF
    yield a
    a.close()


def _webull_stamped(snapshot):
    """The Cboe fixture's contracts, presented as a book Webull stamped five
    seconds ago with a live underlying -- the shape the live chain has."""
    ingest = AT.astimezone(dt.UTC)
    return dataclasses.replace(
        snapshot, source="webull_chain", ingest_ts=ingest,
        snapshot_ts=ingest - dt.timedelta(seconds=5), publisher_stamped=True,
        assumed_delay_s=0.0, age_basis="measured_stamps",
        underlying_last=snapshot.spot, underlying_realtime=True,
        underlying_last_ts=ingest - dt.timedelta(seconds=2))


def test_a_stamped_book_at_nine_thirty_one_is_priced_from_the_recorded_ask_alone(
        app, snapshot):
    """The repricing correction refuses for 30 minutes after the bell
    (``freshmark.WARMUP_MINUTES``). With a book Webull stamped five seconds ago
    nothing needs correcting, so the entry must be priced from the recorded ask
    and must not be refused for the whole warm-up. A correction invented to
    fill the gap would be a modelled price quoted as a recorded one."""
    session = session_for(AT.date())
    assert session is not None
    bars = [Bar(ts=session.open + dt.timedelta(minutes=m), open=400.0, high=402.0,
                low=400.0, close=402.0 if m == 0 else 400.0, volume=500_000)
            for m in (0,)]
    app.dashboard.intraday = BarSeries("TSLA", "5m", bars)
    app.dashboard.regime = None
    book = _webull_stamped(snapshot)
    propose = _make_proposer(app.config, app.dashboard,
                             app.dashboard.opening_drive_log)
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    intents = [i for i in propose(book, [], result)
               if (i.meta or {}).get("strategy") == "opening_drive"]
    assert intents, (
        "the drive proposed nothing at 09:31:49 on a fresh Webull-stamped "
        f"book: {result.errors}")
    meta = intents[0].meta
    assert meta["limit_basis"] == "recorded", meta["limit_basis"]
    assert meta["limit_shift"] == 0.0
    assert meta["limit_recorded"] == pytest.approx(intents[0].limit_price)
    # and the book it was priced from is today's, which is why it was allowed
    assert book_refusal(book, _fire_reading(AT)) is None


def _morning_proposal(app, book, caplog):
    session = session_for(AT.date())
    bars = [Bar(ts=session.open, open=400.0, high=402.0, low=400.0, close=402.0,
                volume=500_000)]
    app.dashboard.intraday = BarSeries("TSLA", "5m", bars)
    app.dashboard.regime = None
    propose = _make_proposer(app.config, app.dashboard,
                             app.dashboard.opening_drive_log)
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    with caplog.at_level("INFO", logger="tbot.compute.contract_selection"):
        intents = [i for i in propose(book, [], result)
                   if (i.meta or {}).get("strategy") == "opening_drive"]
    return intents, result


def test_the_same_morning_book_read_as_yesterdays_proposes_nothing(
        app, snapshot, caplog):
    """The control: same clock, same bars, same fresh ingest, but the book's own
    stamp is 129 seconds before the decision, which is 09:29:40 -- before the
    bell.

    129 s is chosen to sit inside the 300 s entry-freshness limit, so the age
    gates, the repricing and the budget all pass it and the book guard is the one
    thing between this book and an order. (A stamp from the previous close was
    refused by the age gate long before the guard was asked, which is why the
    earlier version of this test survived the guard being removed.) The book a
    minute later, stamped after the bell, is the positive control: same code,
    same quotes, and it trades.
    """
    ingest = AT.astimezone(dt.UTC)
    book = _webull_stamped(snapshot)
    yesterdays = dataclasses.replace(
        book, snapshot_ts=ingest - dt.timedelta(seconds=129))
    assert yesterdays.data_age_s == pytest.approx(129.0)
    assert yesterdays.data_age_s < app.config["max_chain_staleness_s"]
    assert book_refusal(yesterdays, _fire_reading(AT)) is not None

    intents, result = _morning_proposal(app, yesterdays, caplog)
    assert intents == [], "the drive bought from a book struck before the bell"
    assert "before the official open" in caplog.text

    todays = dataclasses.replace(book, snapshot_ts=ingest - dt.timedelta(seconds=60))
    caplog.clear()
    intents, result = _morning_proposal(app, todays, caplog)
    assert intents, f"the control book was refused too: {result.errors}"


def test_the_budget_and_the_cap_are_what_they_were_at_nine_thirty_one(tmp_path):
    """One contract, the same budget, the same live cap: nothing but the clock
    moved."""
    # The fraction is an INPUT of this test, not its subject (the subject is the clock): 0.25 is
    # the value the $191.11 cap on a $764.44 float was measured at (tests/legacy_caps.py). The
    # shipped default moved to 0.40 on 13 Oct 2026 (paper only); tests/test_the_operator_caps.py
    # covers the drive's budget at that number.
    cfg = {**load_config({}), **LEGACY_CAPS}
    assert cfg["opening_drive_budget_share"] == 1.0
    assert cfg["opening_drive_max_fires_per_day"] >= 1
    assert drive_budget(cfg) == pytest.approx(250.0)
    assert affordable_cap(cfg, Portfolio(starting_cash=764.44)) == pytest.approx(
        191.11, abs=0.005)


def test_with_the_new_key_at_sixteen_the_whole_drive_is_as_it_was(config, log):
    """The switch off: 09:46 to 09:58 on the same bars, nothing before it."""
    rolled = config | {NEW: 16.0}
    for hh, mm, fires in ((9, 31, False), (9, 45, False), (9, 46, True),
                          (9, 57, True), (9, 58, False)):
        now = _et(hh, mm, 10)
        series = _flat_minutes_until(now.replace(second=0) - dt.timedelta(minutes=1),
                                     last_close=402.0)
        got = _read(rolled, now, series, log)
        assert got.fires is fires, (hh, mm, got.why)


def test_with_the_new_key_at_sixteen_the_two_book_guards_change_no_pick(
        config, monkeypatch):
    """The switch off is not only the window. ``book_refusal`` and
    ``_row_predates_open`` stay on when the key is 16.0, so "the bot behaves as
    before" needs them to be inert on every healthy book of 09:46 to 09:57.

    Healthy means what the live sources ship: Webull stamped a few seconds ago,
    rows stamped after the bell or not stamped at all; and a source whose age is
    only assumed, at or after the old 15-minute floor. For each, the pick with
    the guards must be the pick with both neutered -- the rule as it stood before
    this change -- and it must exist, so an over-strict guard cannot pass by both
    sides returning nothing.
    """
    from tbot.compute import contract_selection as cs
    rolled = config | {NEW: 16.0}
    expiry = DAY + dt.timedelta(days=3)

    def rows(at):
        return [
            _quote(402.0, "C", expiry, bid=0.88, ask=0.90, delta=0.30,
                   quoted_at=at - dt.timedelta(seconds=20)),
            _quote(404.0, "C", expiry, bid=0.60, ask=0.62, delta=0.22),   # unstamped
            _quote(400.0, "C", expiry, bid=1.10, ask=1.12, delta=0.38,
                   quoted_at=at - dt.timedelta(seconds=45)),
        ]

    cases = []
    for hh, mm in ((9, 46), (9, 50), (9, 57)):
        at = _et(hh, mm, 20)
        cases.append(("webull", at, _book(
            snapshot_ts=at - dt.timedelta(seconds=5), ingest_ts=at,
            age_basis="measured_stamps", quotes=rows(at))))
        cases.append(("nasdaq", at, _book(
            snapshot_ts=at, ingest_ts=at, publisher_stamped=False,
            assumed_delay_s=ASSUMED_DELAY_S, quotes=rows(at),
            source="nasdaq_chain")))

    def picks():
        return [(name, select_contract(book, _fire_reading(at), asof=DAY,
                                       config=rolled))
                for name, at, book in cases]

    with_guards = picks()
    monkeypatch.setattr(cs, "book_refusal", lambda snapshot, reading: None)
    monkeypatch.setattr(cs, "_row_predates_open", lambda quote, opened: False)
    without_guards = picks()
    assert [p.occ_symbol if p else None for _, p in with_guards] == \
           [p.occ_symbol if p else None for _, p in without_guards]
    assert all(p is not None for _, p in with_guards), [
        n for n, p in with_guards if p is None]


# ================================ a cached stamp is not a measurement of this book
_MONDAY = dt.date(2026, 10, 5)


class _VendorAnswer:
    """The three attributes a ``VendorQuote`` has, and nothing else."""

    def __init__(self, quote, quote_time, delay_minutes):
        self.quote = quote
        self.quote_time = quote_time
        self.delay_minutes = delay_minutes


class _WebullReaderFake:
    """A ``ChainReader`` over a synthetic TSLA chain whose answers can lose the
    vendor's ``quote_time`` from one cycle to the next. No network."""

    EXPIRIES = (dt.date(2026, 10, 9), dt.date(2026, 11, 20))

    def __init__(self):
        import math
        self.now: dt.datetime | None = None
        self.stamping = True
        self.spot = 400.0
        self.rows: list[dict] = []
        self.base: dict[str, OptionQuote] = {}

        def norm(x):
            return 0.5 * (1 + math.erf(x / math.sqrt(2)))

        for exp in self.EXPIRIES:
            t = max((exp - _MONDAY).days, 1) / 365.0
            k = 200.0
            while k <= 700.0:
                for right in ("C", "P"):
                    sym = f"TSLA{exp:%y%m%d}{right}{int(k * 1000):08d}"
                    d1 = (math.log(self.spot / k) + 0.5 * 0.55 ** 2 * t) / (
                        0.55 * math.sqrt(t))
                    d2 = d1 - 0.55 * math.sqrt(t)
                    if right == "C":
                        px, delta = self.spot * norm(d1) - k * norm(d2), norm(d1)
                    else:
                        px = k * norm(-d2) - self.spot * norm(-d1)
                        delta = norm(d1) - 1.0
                    mid = max(px, 0.03)
                    self.rows.append({"symbol": sym, "root_symbol": "TSLA",
                                      "def_type": "STANDARD", "multiplier": 100,
                                      "status": "LISTING"})
                    self.base[sym] = OptionQuote(
                        occ_symbol=sym, root="TSLA", expiry=exp, right=right,
                        strike=k, bid=max(round(mid - 0.01, 2), 0.01),
                        ask=round(mid + 0.01, 2), bid_size=50, ask_size=50,
                        last=mid, volume=8000.0, open_interest=5000.0, iv=0.55,
                        delta=delta, gamma=0.01, theta=-0.02 * mid, vega=0.05,
                        volume_known=True, open_interest_known=True,
                        iv_known=True, vega_known=True)
                k += 2.5

    def snapshot(self, symbols):
        stamp = (self.now - dt.timedelta(seconds=3)) if self.stamping else None
        return {s: _VendorAnswer(self.base[s], stamp, 0.0) for s in symbols}

    def list_contracts(self, underlying, key):
        return (self.rows, None)

    def stock_snapshot(self, symbol):
        from tbot.data.webull_chain import StockPrint
        return StockPrint(price=self.spot, bid=self.spot - 0.05,
                          ask=self.spot + 0.05,
                          quote_time=self.now - dt.timedelta(seconds=1))

    def breaker_reason(self):
        return None


def _two_builder_cycles(tmp_path, *, second_cycle_stamped: bool):
    """Cycle one at 09:30:49 is fully stamped and fills the warm cache; cycle
    two at 09:31:50 is what the vendor sends next, with or without stamps."""
    from tbot.data.webull_chain import WebullChainBuilder
    tmp_path.mkdir(parents=True, exist_ok=True)
    reader = _WebullReaderFake()
    clock = {"t": _et(9, 30, 49, _MONDAY)}
    builder = WebullChainBuilder(
        reader, tmp_path, rate_ledger_dir=tmp_path / "rate",
        wall_clock=lambda: clock["t"].astimezone(dt.UTC))
    reader.now = clock["t"]
    first = builder.fetch(clock["t"])
    assert first is not None, builder.last_refusal
    clock["t"] = _et(9, 31, 50, _MONDAY)
    reader.now = clock["t"]
    reader.stamping = second_cycle_stamped
    second = builder.fetch(clock["t"])
    assert second is not None, builder.last_refusal
    return first, second


def test_a_cached_warm_row_stamp_made_an_unstamped_webull_book_look_measured(
        tmp_path, config):
    """The one gap the Opus money-path review of DRIVE-EARLY-FOLLOW left open (K1).

    ``webull_chain`` builds ``quotes`` from this cycle's hot answers PLUS a warm
    cache of rows stamped by EARLIER cycles (kept up to 900 s, refreshed 120 of
    ~580 symbols a cycle). If the vendor stops stamping, the builder falls back
    to ``snapshot_ts = ingest_ts`` with ``publisher_stamped=False`` and a declared
    delay of 0, yet the old stamps on cached rows made ``_any_row_is_stamped``
    true, the 15-minute floor was skipped, and the drive priced an unstamped
    contract at 09:31:50. A book is measured only if the time the builder took as
    its own is a stamp that a row actually carries.

    Driven through the REAL builder, two cycles. The control is the same two
    cycles with the second one stamped: it must still be priced, or the fix has
    killed the feature.
    """
    _, book = _two_builder_cycles(tmp_path / "unstamped",
                                  second_cycle_stamped=False)
    # the premise: the fallback book, with cached old stamps still on some rows
    assert book.publisher_stamped is False
    assert book.age_basis == "declared_delay"
    assert book.snapshot_ts == book.ingest_ts
    assert book.assumed_delay_s == 0.0
    cached = [q for q in book.quotes if q.quoted_at is not None]
    assert cached, "the warm cache must still carry cycle one's stamps"
    assert all(q.quoted_at < book.snapshot_ts for q in cached)
    assert any(q.quoted_at is None for q in book.quotes)

    at = book.ingest_ts.astimezone(ET)
    captured = book_captured_at(book)
    assert captured == book.ingest_ts - dt.timedelta(seconds=ASSUMED_DELAY_S)
    assert "before the official open" in (book_refusal(book, _fire_reading(at)) or "")
    cfg = config | {"opening_drive_end_min": 360.0}
    for direction in ("up", "down"):
        reading = dataclasses.replace(_fire_reading(at), direction=direction)
        assert select_contract(book, reading, asof=_MONDAY, config=cfg) is None, (
            f"priced a {direction} contract off a book of unknown age")

    # control: the same two cycles with the vendor stamping is measured and priced
    _, stamped = _two_builder_cycles(tmp_path / "control", second_cycle_stamped=True)
    assert stamped.publisher_stamped is True
    assert book_refusal(stamped, _fire_reading(at)) is None
    assert select_contract(stamped, _fire_reading(at), asof=_MONDAY,
                           config=cfg) is not None


def test_a_cached_warm_row_stamp_let_the_proposer_make_an_order_on_an_unstamped_book(
        app, tmp_path, caplog):
    """The same book, through the whole proposer the live loop calls: no order.

    The reviewer traced TSLA260909C00410000, one contract, limit 1.09, through
    exactly this path. The control (second cycle stamped) makes an order from the
    same builder, same chain, same bars, so the refusal is the guard's alone.
    """
    at = _et(9, 31, 50, _MONDAY)

    def proposal(book):
        session = session_for(_MONDAY)
        bars = [Bar(ts=session.open, open=400.0, high=402.0, low=400.0,
                    close=402.0, volume=500_000)]
        app.dashboard.intraday = BarSeries("TSLA", "5m", bars)
        app.dashboard.regime = None
        propose = _make_proposer(app.config, app.dashboard,
                                 app.dashboard.opening_drive_log)
        result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
        with caplog.at_level("INFO", logger="tbot.compute.contract_selection"):
            intents = [i for i in propose(book, [], result)
                       if (i.meta or {}).get("strategy") == "opening_drive"]
        return intents, result

    _, stamped = _two_builder_cycles(tmp_path / "control", second_cycle_stamped=True)
    intents, result = proposal(stamped)
    assert intents, f"the control book was not priced either: {result.errors}"
    assert intents[0].quantity == 1

    app.dashboard.opening_drive_log = OpeningDriveLog(path=tmp_path / "drive2.json")
    caplog.clear()
    _, unstamped = _two_builder_cycles(tmp_path / "unstamped",
                                       second_cycle_stamped=False)
    assert any(q.quoted_at is not None for q in unstamped.quotes)
    intents, result = proposal(unstamped)
    assert intents == [], (
        f"an order was made off a book of unknown age: {intents[0].legs[0].quote}"
        if intents else "")
    assert "before the official open" in caplog.text


def test_the_stamp_the_builder_took_as_the_books_time_is_one_a_row_carries(tmp_path):
    """The claim the fix rests on, checked in the builder rather than trusted:
    in every MEASURED branch ``snapshot_ts`` is one quotable hot row's own
    ``quote_time`` (``_median_ts`` returns an element), and that row's
    ``quoted_at`` is that stamp, so some row in ``quotes`` equals it; in the
    fallback ``snapshot_ts`` is the ingest time, which no row carries."""
    _, measured = _two_builder_cycles(tmp_path / "m", second_cycle_stamped=True)
    assert any(q.quoted_at == measured.snapshot_ts for q in measured.quotes)
    _, fallback = _two_builder_cycles(tmp_path / "f", second_cycle_stamped=False)
    assert fallback.snapshot_ts == fallback.ingest_ts
    assert not any(q.quoted_at == fallback.snapshot_ts for q in fallback.quotes)


def test_a_cached_stamp_changes_the_capture_time_only_for_the_unmeasured_declared_shape():
    """Differential against the rule as merged at deffc30 (any row stamped), over
    every combination the book can be in, now including rows whose stamp is NOT
    the book's own time. The capture time may move EARLIER (stricter) and only
    for a book that is not publisher-stamped, states a basis, and whose rows
    carry stamps that are none of them the book's time. Nothing becomes more
    permissive, and a worse-of book whose rows carry its own stamp is untouched."""
    expiry = DAY + dt.timedelta(days=3)
    at = _et(9, 31, 54)

    def rule_at_deffc30(snapshot):
        age = float(snapshot.data_age_s)
        any_stamped = any(q.quoted_at is not None for q in snapshot.quotes)
        if not snapshot.publisher_stamped and (snapshot.age_basis is None
                                               or not any_stamped):
            age = max(age, ASSUMED_DELAY_S)
        captured = snapshot.ingest_ts - dt.timedelta(seconds=age)
        if snapshot.publisher_stamped:
            captured = min(captured, snapshot.snapshot_ts)
        return captured

    diverged, seen = [], 0
    for stamped in (True, False):
        for basis in (None, "measured_stamps", "declared_delay"):
            for rows_kind in ("none", "own", "cached"):
                for claimed in (0.0, 5.0, 300.0, 895.0, 900.0, 1200.0):
                    for lag in (0.0, 5.0, 60.0):
                        snap_ts = at - dt.timedelta(seconds=lag)
                        stamp = {"none": None, "own": snap_ts,
                                 "cached": snap_ts - dt.timedelta(seconds=90)}[rows_kind]
                        rows = [_quote(402.0, "C", expiry, bid=0.88, ask=0.90,
                                       delta=0.30, quoted_at=stamp),
                                _quote(404.0, "C", expiry, bid=0.60, ask=0.62,
                                       delta=0.22)]
                        book = _book(snapshot_ts=snap_ts, ingest_ts=at,
                                     publisher_stamped=stamped,
                                     assumed_delay_s=claimed, age_basis=basis,
                                     quotes=rows)
                        before, after = rule_at_deffc30(book), book_captured_at(book)
                        seen += 1
                        assert after <= before, "the change became more permissive"
                        if after != before:
                            diverged.append((stamped, basis, rows_kind, claimed, lag))
    assert seen == 2 * 3 * 3 * 6 * 3
    assert diverged, "the grid never reached the hole, so it proves nothing"
    for stamped, basis, rows_kind, claimed, lag in diverged:
        assert (not stamped and basis is not None and rows_kind == "cached"
                and claimed + lag < ASSUMED_DELAY_S), (
            stamped, basis, rows_kind, claimed, lag)
    expected = sum(1 for basis in ("measured_stamps", "declared_delay")
                   for claimed in (0.0, 5.0, 300.0, 895.0, 900.0, 1200.0)
                   for lag in (0.0, 5.0, 60.0) if claimed + lag < ASSUMED_DELAY_S)
    assert len(diverged) == expected


def test_the_coupling_between_the_gate_start_and_the_bound_floor_is_pinned():
    """``check_webull_bars_session.drive_start`` reads ``DEFAULTS``, not the live
    settings row. That is safe only while the shipped default IS the bound floor
    of ``opening_drive_first_entry_min`` (1.0, 09:31): then the gate is never
    later than the drive, whatever row the bot runs under. If either side moves
    alone, the gate could start after the drive and miss a withheld bucket the
    drive rode on (Opus review of DRIVE-EARLY-FOLLOW, K7a)."""
    import importlib.util
    import sys
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "scripts" / "check_webull_bars_session.py"
    name = "check_webull_bars_session_for_the_coupling_test"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    assert module.DRIVE_FIRST_ENTRY_KEY == NEW
    floor = BOUNDS[NEW][0]
    assert DEFAULTS[NEW] == floor == 1.0, (
        "the gate reads DEFAULTS; the shipped default and the bound floor must "
        "move together or the gate can start later than the drive")
    session = session_for(_MONDAY)
    assert module.drive_start(session) == session.open + dt.timedelta(minutes=floor)
