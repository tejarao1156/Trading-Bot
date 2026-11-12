"""WB-D: the opening drive and the chart on Webull's live 1-minute bars.

Design: ``docs/audit/research/wb-d-live-bars.md`` sections 5 and 9 (W1 to W22).
The bar book (WB-B) and the drive/regime readers (WB-C) were merged inert and
nothing under ``src/`` called them. This file is what proves that someone does:
every test below is named after the mistake it guards, and each was mutation
proven (the defect reinstated, the named test watched to fail, restored).

Requirement zero: ``TBOT_WEBULL_BARS`` unset (or any off spelling) is the
shipped default and the bot behaves exactly as it did. ``shadow`` fetches,
records and measures but decides nothing; ``on`` decides on Webull and never
asks stockanalysis or Yahoo for intraday bars.

No network: the Webull reader is a fake (or the real class over a fake SDK
client), stockanalysis and Yahoo are spies, and ``refresh_rates`` is stubbed.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import time
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from freezegun import freeze_time

import tbot.app as app_mod
from tbot.app import _BarStage, _opening_drive_intents, bars_mode, build
from tbot.compute.forecast import forecast_from_bars
from tbot.config import load_config
from tbot.data.bars import Bar, BarSeries
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level, SourceRegistry
from tbot.shadow_learning.compute.opening_drive import OpeningDriveLog
from tbot.storage.bar_book import BarBook
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.test_opening_drive import EXPIRY, _quote, _series, _snapshot

DAY = dt.date(2026, 9, 8)                       # a normal Tuesday
PRIOR = [dt.date(2026, 9, 2), dt.date(2026, 9, 3), dt.date(2026, 9, 4)]
CLOSED_DAY = dt.date(2026, 7, 3)                # a full closure
SATURDAY = dt.date(2026, 9, 12)


def et(h: int, m: int, s: float = 0, day: dt.date = DAY) -> dt.datetime:
    """An aware UTC instant for an Eastern wall time on ``day``."""
    sec = int(s)
    micro = round((s - sec) * 1_000_000)
    return dt.datetime(day.year, day.month, day.day, h, m, sec, micro,
                       tzinfo=ET).astimezone(dt.UTC)


WINDOW = et(9, 46, 9)                           # the live bot's phase is :09


# ------------------------------------------------------------------ doubles
@dataclass
class FakeFetch:
    series: BarSeries | None
    delay_minutes: float | None
    endpoint: str
    requested_at: dt.datetime
    count: int


class FakeBarReader:
    """A Webull reader that releases a minute only once it has ended.

    ``price(day, i)`` is the minute-``i`` close (and open, high and low).
    Carries ``overlays`` so ``build`` can take it as ``quotes_source``.
    """

    def __init__(self, days=(DAY,), *, price=None, endpoint="api.webull.com",
                 delay: float | None = 0.0, lag_s: float = 0.2) -> None:
        self.price = price or (lambda day, i: 400.0)
        self.truth: dict[dt.datetime, Bar] = {}
        for day in days:
            for i in range(390):
                ts = dt.datetime(day.year, day.month, day.day, 9, 30,
                                 tzinfo=ET) + dt.timedelta(minutes=i)
                p = self.price(day, i)
                self.truth[ts] = Bar(ts, p, p, p, p, 1000.0 + i)
        self.endpoint = endpoint
        self.delay = delay
        self.lag_s = lag_s
        self.calls: list[tuple[dt.datetime, int]] = []
        self.breaker: str | None = None
        self.fail = False
        self.raises = False
        self.junk: object | None = None

    def overlays(self, symbols):
        return {}

    def bar_breaker_reason(self) -> str | None:
        return self.breaker

    def stock_bars_fetch(self, symbol, count=200, *, now, end_time=None):
        self.calls.append((now, count))
        if self.raises:
            raise RuntimeError("the reader blew up")
        if self.junk is not None:
            return self.junk
        if self.breaker or self.fail:
            return None
        one = dt.timedelta(minutes=1)
        bars = sorted((b for b in self.truth.values() if b.ts + one <= now),
                      key=lambda b: b.ts)[-count:]
        return FakeFetch(BarSeries(symbol, "1m", bars) if bars else None,
                         self.delay, self.endpoint,
                         now + dt.timedelta(seconds=self.lag_s), count)


@dataclass
class Spies:
    """stockanalysis and Yahoo stand-ins that record every ask."""
    intraday: list = field(default_factory=list)
    yahoo: list = field(default_factory=list)
    daily: list = field(default_factory=list)
    rates: list = field(default_factory=list)
    intraday_series: BarSeries | None = None


def install_spies(monkeypatch, spies: Spies) -> None:
    class Intraday:
        def fetch(self, symbol, interval="5m", now=None):
            spies.intraday.append(now)
            return spies.intraday_series

        def close(self):
            pass

    class Yahoo:
        def fetch(self, symbol, interval="5m"):
            spies.yahoo.append(interval)
            return None

        def close(self):
            pass

    class Daily:
        def closes(self, symbol, now=None):
            spies.daily.append(now)
            return []

        def close(self):
            pass

    monkeypatch.setattr(app_mod, "StockAnalysisIntradayClient", Intraday)
    monkeypatch.setattr(app_mod, "YahooBarClient", Yahoo)
    monkeypatch.setattr(app_mod, "StockAnalysisBarClient", Daily)
    monkeypatch.setattr(app_mod, "refresh_rates",
                        lambda now=None: spies.rates.append(now))


def drive_chain():
    return _snapshot([
        _quote(402.0, "C", EXPIRY, bid=2.00, ask=2.02, delta=0.45),
        _quote(398.0, "P", EXPIRY, bid=2.00, ask=2.02, delta=-0.45),
        _quote(410.0, "C", EXPIRY, bid=1.00, ask=1.02, delta=0.22),
    ])


def make_app(tmp_path, monkeypatch, *, bars, reader=None, spies=None,
             chain=None, env=None, dry_run="true", read_only=False):
    """A whole application with the network replaced and the cycle closed."""
    spies = spies if spies is not None else Spies()
    install_spies(monkeypatch, spies)
    e = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": dry_run,
         "TBOT_OPENING_DRIVE_MAX_FIRES_PER_DAY": "1",
         "TBOT_OPENING_DRIVE_END_MIN": "28.0",
         # LEGACY_REAL_TIER (TIER-PROMOTION, 5 Nov 2026): these tests are about the drive
         # reaching the venue, which needs it in the "act" tier; opening_drive_mode defaults
         # to "shadow" now. tests/legacy_real_tier.py.
         "TBOT_OPENING_DRIVE_MODE": "act", **(env or {})}
    if bars is not None:
        e["TBOT_WEBULL_BARS"] = bars
    app = build(e, quotes_source=reader, read_only=read_only)
    app.engine.fetch_chain = lambda now: chain
    app.engine.fetch_news = lambda now: []
    app.engine.marks = ((lambda: {q.occ_symbol: q.mid for q in chain.quotable()})
                        if chain is not None else (lambda: {}))
    app.engine.reconciled = True
    app.quote_reader = None
    app.spot_rotation = None
    return app, spies


def warm(app, hh=9, mm=43):
    """The ladder starts halted; confirm it before the window, as the drive's
    own wiring tests do, so a one-cycle test is not a test of nothing."""
    for i in range(3):
        app.engine.tick(et(hh, mm + i))


@pytest.fixture()
def logs():
    """Records on the ``tbot`` logger. ``build`` calls ``basicConfig(force=True)``,
    which strips the root handlers (and with them pytest's caplog)."""
    records: list[logging.LogRecord] = []

    class H(logging.Handler):
        def emit(self, record):
            records.append(record)

    logger = logging.getLogger("tbot")
    handler, old = H(), logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    yield records
    logger.removeHandler(handler)
    logger.setLevel(old)


def text(records, level=0) -> str:
    return "\n".join(r.getMessage() for r in records if r.levelno >= level)


def history_reader(price=None, **kw) -> FakeBarReader:
    """Three prior sessions plus today: the boot request's 1,200 minutes give
    the 5-minute regime read the 200 bars it needs."""
    return FakeBarReader(days=[*PRIOR, DAY], price=price, **kw)


def drive_args(chain_price=None):
    """A drive that sits at +0.60% from a 400.00 open on today's 1-minute bars."""
    return lambda day, i: 400.0 if (day != DAY or i < 14) else 402.4


# ----------------------------------------------------------- the stage, alone
def new_stage(tmp_path, mode="on", *, reader=None, registry=None, read_only=False):
    registry = registry if registry is not None else SourceRegistry()
    stage = _BarStage(mode, symbol="TSLA", data_dir=tmp_path, registry=registry,
                      read_only=read_only)
    if reader is not None:
        stage.attach(reader)
    return stage, registry


def drive_state(series=None):
    return SimpleNamespace(venue_status=None, intraday=series,
                           opening_drive=None, calibration=None)


def run_drive(stage, tmp_path, *, at, series=None, config=None, correction_spot=None):
    """``_opening_drive_intents`` against the stage, with no view, so a firing
    reading stops at 'no data-quality assessment' after the reading is set."""
    cfg = config or (load_config({}) | {"opening_drive_end_min": 28.0,
                                        "dry_run": True})
    state = drive_state(series)
    result = CycleResult(at=at.astimezone(ET), level=Level.L4_FULL, market_open=True)
    intents = _opening_drive_intents(
        SimpleNamespace(correction_spot=correction_spot), result, config=cfg,
        state=state, drive_log=OpeningDriveLog(path=tmp_path / "drive.json"),
        surface=None, asof=DAY, view=None, bar_stage=stage)
    return state.opening_drive, result, intents


# =================================================================== W1 to W22
def test_the_webull_bars_were_fetched_but_no_consumer_read_them(
        tmp_path, monkeypatch):
    """W1. The repository's recurring defect: the book is filled and nobody
    reads it. Traced from ``build`` through ``run_once``: the chart reads the
    book's 5-minute series (labelled), the forecast is computed from that same
    series, and the drive receives the 1-minute final series by name."""
    reader = history_reader(drive_args())
    app, spies = make_app(tmp_path, monkeypatch, bars="on", reader=reader,
                          chain=drive_chain(), dry_run="false")
    seen: list[dict] = []
    real = app_mod.read_drive

    def spy(**kw):
        seen.append(kw)
        return real(**kw)

    monkeypatch.setattr(app_mod, "read_drive", spy)
    try:
        warm(app)
        seen.clear()
        app.run_once(WINDOW)
        regime = app.dashboard.regime
        assert regime is not None and regime.source == "webull", (
            "the chart did not read the Webull book")
        intraday = app.dashboard.intraday
        assert intraday is not None and intraday.interval == "5m"
        book = app.bar_stage.book
        assert [b.ts for b in intraday.bars] == [
            b.ts for b in book.trading_series("5m", WINDOW).bars]
        assert app.dashboard.forecast == forecast_from_bars(
            intraday.bars, interval_s=300.0), (
            "the forecast was not computed from the series the chart used")
        assert seen, "the drive never read a series"
        kw = seen[-1]
        assert kw["series"].interval == "1m"
        assert kw["source"] == "webull" and kw["final_only"] is True
        assert spies.intraday == [] and spies.yahoo == []
    finally:
        app.close()


def test_the_webull_bars_failed_and_stockanalysis_decided_silently(
        tmp_path, monkeypatch, logs):
    """W2. A dead Webull feed must not hand the decision to stockanalysis (or
    Yahoo) behind anyone's back. Breaker open: neither is asked, the chart is
    absent, the WARNING names Webull and the breaker, and the daily closes
    (which stay on stockanalysis) are still asked."""
    monkeypatch.setattr(app_mod, "YAHOO_ALLOWED", True)
    reader = FakeBarReader()
    reader.breaker = ("rate limited (HTTP 429); not asking again until "
                      "14:32:05 ET")
    app, spies = make_app(tmp_path, monkeypatch, bars="on", reader=reader)
    spies.intraday_series = _series(DAY, open_px=400.0, last_px=402.4)
    try:
        app.run_once(WINDOW)
        assert spies.intraday == [] and spies.yahoo == [], (
            "on mode asked the old source")
        assert app.dashboard.regime_reader() is None
        assert app.dashboard.regime is None and app.dashboard.intraday is None
        warned = text(logs, logging.WARNING)
        assert "webull" in warned.lower() and "14:32:05 ET" in warned
        assert spies.daily, "the daily closes must still be asked (design D2)"
    finally:
        app.close()


def _comparable(app, spies, *, at):
    """What one cycle decided, minus the provenance label."""
    result = app.run_once(at)
    regime = app.dashboard.regime
    reading = app.dashboard.opening_drive
    return SimpleNamespace(
        result=result,
        regime=None if regime is None else dataclasses.replace(regime, source=None),
        drive=dataclasses.replace(reading, why=reading.why.replace(
            "stockanalysis 5m bar", "bar")),
        # the provenance labels, kept apart so they can be asserted on their own
        regime_source=None if regime is None else regime.source,
        drive_why=reading.why,
        level=app.engine.ladder.level,
        orders=[(o.intent.legs[0].quote.occ_symbol, o.intent.quantity)
                for o in result.orders])


@pytest.mark.parametrize("reader_state", ["working", "raising", "rate_limited"])
def test_shadow_bars_changed_a_decision(tmp_path, monkeypatch, reader_state):
    """W3. Shadow fetches and records; it must decide nothing. Identical
    stockanalysis inputs under ``off`` and ``shadow`` (with the Webull reader
    working, raising, or rate limited in the shadow run) give the same regime,
    the same drive reading apart from the provenance label, the same orders and
    the same ladder level. The label is asserted on its own, on both sides: the
    comparison strips it, so without that a shadow run that dropped (or an off
    run that gained) the ``stockanalysis`` provenance would pass unseen."""
    series = _series(DAY, open_px=400.0, last_px=402.4)
    outs = {}
    for name, bars in (("off", None), ("shadow", "shadow")):
        reader = history_reader(lambda day, i: 380.0)    # Webull disagrees
        if name == "shadow" and reader_state == "raising":
            reader.raises = True
        if name == "shadow" and reader_state == "rate_limited":
            reader.breaker = "rate limited (HTTP 429); not asking again"
        sub = tmp_path / name
        sub.mkdir()
        app, spies = make_app(sub, monkeypatch, bars=bars, reader=reader,
                              chain=drive_chain(), dry_run="false")
        spies.intraday_series = series
        try:
            warm(app)
            outs[name] = _comparable(app, spies, at=et(9, 46))
            if name == "off":
                assert reader.calls == []
            else:
                assert len(spies.intraday) >= 1
        finally:
            app.close()
    off, shadow = outs["off"], outs["shadow"]
    assert shadow.regime == off.regime
    assert shadow.drive == off.drive
    assert shadow.orders == off.orders and off.orders, "the drive should fire"
    assert shadow.level == off.level
    # the label itself: shadow names the vendor on the chart and on the drive's
    # reason; off reads exactly as before, with no label at all
    assert shadow.regime_source == "stockanalysis", (
        "a shadow chart did not say it was stockanalysis' bars")
    assert "stockanalysis 5m bar" in shadow.drive_why, shadow.drive_why
    assert off.regime_source is None, "off gained a provenance label"
    assert "stockanalysis" not in off.drive_why, off.drive_why
    assert "webull" not in shadow.drive_why.lower()


@pytest.mark.parametrize("spelling", [None, "", "0", "false", "off", "no",
                                      " OFF ", "False"])
def test_an_off_switch_built_a_bar_book(tmp_path, monkeypatch, spelling, logs):
    """W4. ``0/false/off/no/unset`` must not arm bars. With the switch off: no
    book, no recorder, no request, no registry row, no per-cycle line, nothing
    on disk, and the drive and the chart read exactly as they did before (no
    ``source`` label, ``final_only`` false)."""
    reader = FakeBarReader()
    app, spies = make_app(tmp_path, monkeypatch, bars=spelling, reader=reader,
                          chain=drive_chain(), dry_run="false")
    spies.intraday_series = _series(DAY, open_px=400.0, last_px=402.4)
    seen_drive, seen_regime = [], []
    real_drive, real_regime = app_mod.read_drive, app_mod.read_regime
    monkeypatch.setattr(app_mod, "read_drive",
                        lambda **kw: (seen_drive.append(kw), real_drive(**kw))[1])
    monkeypatch.setattr(app_mod, "read_regime",
                        lambda *a, **kw: (seen_regime.append(kw), real_regime(*a, **kw))[1])
    try:
        stage = app.bar_stage
        assert stage.mode == "off"
        assert stage.book is None and stage.recorder is None
        assert "webull_bars" not in app.registry.sources
        warm(app)
        app.run_once(et(9, 46))
        assert reader.calls == []
        assert not (tmp_path / "bars").exists()
        assert len(spies.intraday) == 1, "off must ask stockanalysis as before"
        assert seen_drive and all(k["source"] is None and k["final_only"] is False
                                  for k in seen_drive)
        assert seen_regime and all(k.get("source") is None for k in seen_regime)
        assert "stockanalysis" not in app.dashboard.opening_drive.why
        assert "webull_bars" not in text(logs)
    finally:
        app.close()


@pytest.mark.parametrize("raw,expected", [
    ("1", "on"), ("true", "on"), ("yes", "on"), ("on", "on"), ("ON", "on"),
    (" True ", "on"), ("shadow", "shadow"), ("SHADOW", "shadow"),
    ("shdow", "shadow"), ("enabled", "shadow"), ("2", "shadow"),
    ("onn", "shadow"), ("0", "off"), ("false", "off"), ("off", "off"),
    ("no", "off"), ("", "off"),
])
def test_a_bars_switch_typo_armed_on_mode(raw, expected, logs):
    """W5. An unknown spelling must never become ``on``: it is ``shadow`` plus
    an ERROR line. Any value that ``armed_for`` arms gets a mode."""
    assert bars_mode({"TBOT_WEBULL_BARS": raw}) == expected
    errors = text(logs, logging.ERROR)
    if expected == "shadow" and raw.strip().lower() != "shadow":
        assert "TBOT_WEBULL_BARS" in errors
    else:
        assert errors == ""


@pytest.mark.parametrize("raw", ["", "0", "false", "off", "no", "OFF", " no ",
                                 "1", "true", "yes", "on", "shadow", "SHADOW",
                                 "shdow", "enabled", "2", "x"])
def test_a_value_that_armed_the_reader_got_no_mode(raw):
    """The host's reader is built when ``armed_for`` says ``bars``. If
    ``bars_mode`` disagreed, a reader would be built that nothing reads (or a
    mode chosen with no reader behind it). They must answer the same question
    for every spelling."""
    from tbot.data.webull_quotes import armed_for

    env = {"TBOT_WEBULL_BARS": raw}
    assert (bars_mode(env) != "off") == ("bars" in armed_for(env)), raw


def test_an_unset_bars_switch_was_read_from_the_wrong_environment(
        tmp_path, monkeypatch):
    """W5b. The mode is read from the environment ``build`` was given (the
    merged one), not from the process environment behind it."""
    monkeypatch.setenv("TBOT_WEBULL_BARS", "on")
    app, _ = make_app(tmp_path, monkeypatch, bars=None, reader=FakeBarReader())
    try:
        assert app.bar_stage.mode == "off"
    finally:
        app.close()
    sub = tmp_path / "typo"
    sub.mkdir()
    app, _ = make_app(sub, monkeypatch, bars="shdow", reader=FakeBarReader())
    try:
        assert app.bar_stage.mode == "shadow"
    finally:
        app.close()


def test_the_chart_and_the_drive_read_the_book_at_different_clocks(
        tmp_path, monkeypatch):
    """W6. The chart was judged at the wall clock while the drive uses the
    cycle clock (design A1). The wall clock is frozen long after the cycle's
    ``at``: the chart's freshness must follow ``at``."""
    reader = history_reader(drive_args())
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=reader)
    try:
        with freeze_time(et(11, 30), tick=False):
            app.run_once(WINDOW)
        regime = app.dashboard.regime
        assert regime is not None and regime.source == "webull"
        assert regime.is_known, (
            f"the chart was judged at the wall clock, not the cycle's: "
            f"{regime.notes}")
    finally:
        app.close()


def test_a_failed_bar_refresh_left_the_chart_reading_at_the_last_good_clock(
        tmp_path):
    """W7. A failed refresh must not make a dead feed look fresh. The stage's
    clock is what every consumer without its own clock falls back on
    (``get_regime`` reads ``bar_stage.at``), so it must be the CYCLE's clock,
    not the clock of the last refresh that worked. The reader fails from the
    second cycle on; each cycle is then read the way the fallback readers read
    it, at ``stage.at`` and nothing else.

    * the drive's bar ages 69, 129, 189 seconds and it refuses from the third
      cycle (a stage clock stuck at the last good cycle reads 69 forever);
    * the chart, a quarter of an hour later, is missing five-minute bars and
      reads as unknown (stuck, it reads as perfectly fresh).

    The chart half is also guarded end to end by
    ``test_a_dead_bar_feed_left_the_chart_reading_fresh`` (through
    ``run_once`` and ``get_regime``)."""
    from tbot.compute.regime import read_regime

    reader = history_reader(drive_args())
    stage, _ = new_stage(tmp_path, reader=reader)
    ages, fires = [], []
    for k in range(5):
        at = WINDOW + dt.timedelta(minutes=k)
        reader.raises = k >= 1
        stage.begin_cycle(at)
        stage.refresh(at)
        assert stage.at == at, "the stage kept the last good cycle's clock"
        reading, _, _ = run_drive(stage, tmp_path, at=stage.at)
        ages.append(reading.bar_age_s)
        fires.append(reading.fires)
    assert ages == pytest.approx([69.0, 129.0, 189.0, 249.0, 309.0], abs=1.0), (
        f"the drive's bar did not age with the cycle clock: {ages}")
    assert fires == [True, True, False, False, False], (
        f"the drive kept pricing on an ageing bar: {ages} {fires}")

    def chart():
        series5 = stage.trading_series("5m")          # no clock: the stage's own
        assert series5 is not None, "the book lost its held bars"
        return read_regime(series5, now=stage.at, source="webull")

    assert chart().is_known
    later = WINDOW + dt.timedelta(minutes=25)
    stage.begin_cycle(later)
    stage.refresh(later)
    regime = chart()
    assert not regime.is_known, (
        "a dead feed's last bars still read as a fresh chart")
    assert "missing" in " ".join(regime.notes)


def test_a_dead_bar_feed_left_the_chart_reading_fresh(tmp_path, monkeypatch):
    """W7, the chart half. The drive judges its own bar against the clock it is
    given, so it cannot be fooled by a stale read clock; the chart can. The feed
    dies after one good cycle and the next cycle is twenty-five minutes later:
    the chart is read at THAT cycle's clock, sees five missing five-minute bars
    and reads as absent, instead of reading at the last good clock and looking
    perfectly fresh."""
    reader = history_reader(drive_args())
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=reader)
    try:
        app.run_once(WINDOW)
        assert app.dashboard.regime is not None and app.dashboard.regime.is_known
        reader.raises = True
        later = WINDOW + dt.timedelta(minutes=25)
        app.run_once(later)
        regime = app.dashboard.regime
        assert regime is not None and not regime.is_known, (
            "a dead feed's last bars still read as a fresh chart")
        assert "missing" in " ".join(regime.notes)
    finally:
        app.close()


def test_the_bar_clock_was_set_after_the_rate_refresh_that_raised(
        tmp_path, monkeypatch):
    """W8. ``begin_cycle`` is the first thing ``run_once`` does, before the rate
    refresh, so a failing refresh cannot leave a stale clock (design 4.4)."""
    reader = FakeBarReader()
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=reader)
    order: list[str] = []
    real_begin, real_refresh = app.bar_stage.begin_cycle, app.bar_stage.refresh

    def begin(at):
        order.append("begin")
        real_begin(at)

    def rates(now=None):
        order.append("rates")
        raise RuntimeError("the curve source is down")

    def refresh(at):
        order.append("refresh")
        real_refresh(at)

    monkeypatch.setattr(app.bar_stage, "begin_cycle", begin)
    monkeypatch.setattr(app.bar_stage, "refresh", refresh)
    monkeypatch.setattr(app_mod, "refresh_rates", rates)
    try:
        app.run_once(WINDOW)
        assert order[:3] == ["begin", "rates", "refresh"], order
        assert app.bar_stage.at == WINDOW
    finally:
        app.close()


def test_one_cycle_asked_the_bars_endpoint_twice(tmp_path, monkeypatch):
    """W9. Regime, drive, forecast and a rogue reader each causing a request.
    One cycle with every consumer reading: exactly one request. The wall clock
    is frozen away from the cycle clock so a read path that refreshed at the
    wall clock would not be absorbed by the book's per-``at`` idempotence."""
    reader = history_reader(drive_args())
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=reader,
                      chain=drive_chain(), dry_run="false")
    try:
        warm(app)
        reader.calls.clear()
        with freeze_time(WINDOW + dt.timedelta(seconds=30), tick=False):
            app.run_once(WINDOW)
            app.dashboard.regime_reader()
        assert len(reader.calls) == 1, reader.calls
    finally:
        app.close()


@pytest.mark.parametrize("closed_at", [
    pytest.param(et(12, 0, day=CLOSED_DAY), id="2026-07-03 full closure"),
    pytest.param(et(12, 0, day=SATURDAY), id="a Saturday"),
    pytest.param(et(7, 0), id="07:00 ET before the open"),
])
def test_a_closed_market_cycle_asked_the_bars_endpoint(
        tmp_path, monkeypatch, closed_at):
    """W10. Requests on holidays, weekends and before the open."""
    reader = FakeBarReader()
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=reader)
    try:
        app.run_once(closed_at)
        assert reader.calls == []
    finally:
        app.close()


@pytest.mark.parametrize("breakage", ["raises", "junk", "book_bug"])
def test_a_raising_bar_reader_stopped_the_cycle(tmp_path, monkeypatch, breakage):
    """W11. The stage escaping an exception. A reader that raises, a reader
    that returns junk, and a bug in the book itself: ``run_once`` completes and
    the stages after it still run."""
    reader = FakeBarReader()
    if breakage == "raises":
        reader.raises = True
    elif breakage == "junk":
        reader.junk = "not a fetch"
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=reader)
    if breakage == "book_bug":
        def boom(at):
            raise RuntimeError("a bug in the book")
        monkeypatch.setattr(app.bar_stage.book, "refresh", boom)
    try:
        before = app.engine.cycles
        result = app.run_once(WINDOW)
        assert isinstance(result, CycleResult)
        assert app.engine.cycles == before + 1, "a later stage did not run"
        assert result.at == WINDOW.astimezone(ET)
    finally:
        app.close()


def test_the_drive_named_no_open_when_the_bars_were_down(tmp_path):
    """W12 (E16). A dead or delayed feed read as 'no bar stamped at the official
    open'. In ``on`` mode the in-window reason names Webull and why."""
    reader = FakeBarReader()
    reader.breaker = "rate limited (HTTP 429); not asking again until 14:32:05 ET"
    stage, _ = new_stage(tmp_path, reader=reader)
    stage.begin_cycle(WINDOW)
    stage.refresh(WINDOW)
    reading, _, _ = run_drive(stage, tmp_path, at=WINDOW)
    assert reading.in_window and not reading.fires
    assert "no bar stamped at the official open" not in reading.why
    assert "Webull" in reading.why and "14:32:05 ET" in reading.why

    delayed = FakeBarReader(delay=15.0)
    stage, _ = new_stage(tmp_path / "d", reader=delayed)
    stage.begin_cycle(WINDOW)
    stage.refresh(WINDOW)
    reading, _, _ = run_drive(stage, tmp_path, at=WINDOW)
    assert "Webull" in reading.why and "delayed 15 min" in reading.why


def test_the_drive_bought_a_call_on_a_bar_the_market_had_already_left(tmp_path):
    """W13 (1 Oct 11:10). The stale 5-minute bar said +0.69% from the open while
    Webull's own 1-minute print was -0.06%. ``off`` fires on the stale bar;
    ``on`` reads the Webull bar and does not."""
    stale = BarSeries("TSLA", "5m", [
        Bar(et(9, 30).astimezone(ET), 356.81, 356.81, 356.81, 356.81, 1e6),
        Bar(et(9, 35).astimezone(ET), 356.81, 359.27, 356.81, 359.27, 1e6),
        Bar(et(9, 45).astimezone(ET), 359.27, 359.27, 359.27, 359.27, 1e6),
    ])
    at = et(9, 50, 9)
    off, _ = new_stage(tmp_path / "off", "off")
    live, _, _ = run_drive(off, tmp_path, at=at, series=stale)
    assert live.fires and live.move == pytest.approx(0.0069, abs=1e-4)

    reader = FakeBarReader(price=lambda day, i: 356.81 if i == 0 else 356.59)
    stage, _ = new_stage(tmp_path / "on", reader=reader)
    stage.begin_cycle(at)
    stage.refresh(at)
    reading, _, _ = run_drive(stage, tmp_path, at=at, series=stale)
    assert not reading.fires
    assert reading.move == pytest.approx(-0.0006, abs=1e-4)
    assert "inside the" in reading.why


@pytest.mark.parametrize("delay,words", [(15.0, "delayed 15 min"),
                                         (None, "declared no delay")])
def test_a_delayed_bar_feed_reached_the_drive_or_the_chart(
        tmp_path, monkeypatch, logs, delay, words):
    """W14. A 15-minute-late (or undeclared) feed must not trade. The chart is
    absent, the drive refuses, and the WARNING says why."""
    reader = history_reader(drive_args(), delay=delay)
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=reader,
                      chain=drive_chain(), dry_run="false")
    try:
        warm(app)
        result = app.run_once(WINDOW)
        assert app.dashboard.regime is None
        assert app.dashboard.opening_drive.fires is False
        assert not [o for o in result.orders
                    if (o.intent.meta or {}).get("strategy") == "opening_drive"]
        assert words in text(logs, logging.WARNING)
        assert words in app.dashboard.opening_drive.why
    finally:
        app.close()


def test_the_five_minute_bars_the_opening_drive_traded_on_were_never_recorded(
        tmp_path, monkeypatch):
    """W15 (G-S5, now 1m and 5m). The close ``read_drive`` priced on, and the
    5-minute bucket the regime read, must be on disk and replayable at the
    cycle's clock."""
    reader = history_reader(drive_args())
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=reader,
                      chain=drive_chain(), dry_run="false")
    try:
        warm(app)
        app.run_once(WINDOW)
        priced_on = app.dashboard.opening_drive.last
        assert priced_on is not None
        book = BarBook(tmp_path)
        one = book.load_bars("TSLA", "1m", "webull", as_of=WINDOW, sessions=1)
        assert one and one[-1].close == pytest.approx(priced_on), (
            "the price the drive acted on is not in the record")
        five = book.load_bars("TSLA", "5m", "webull", as_of=WINDOW, sessions=1)
        assert app.dashboard.intraday.bars[-1].ts in {b.ts for b in five}, (
            "the regime's newest bucket was not recorded")
    finally:
        app.close()


def test_shadow_recorded_the_vendor_bars_as_webull(tmp_path, monkeypatch):
    """W16. Two sources blended into one tape. The stockanalysis comparison rows
    land in their own file under their own source label, never in Webull's."""
    reader = history_reader(drive_args())
    app, spies = make_app(tmp_path, monkeypatch, bars="shadow", reader=reader)
    spies.intraday_series = _series(DAY, open_px=400.0, last_px=402.4)
    try:
        app.run_once(WINDOW)
    finally:
        app.close()
    vendor = tmp_path / "bars" / f"stockanalysis-{DAY.isoformat()}.jsonl"
    webull = tmp_path / "bars" / f"webull-{DAY.isoformat()}.jsonl"
    assert vendor.exists() and webull.exists()
    vrows = [json.loads(x) for x in vendor.read_text().splitlines()]
    assert vrows and all(r["source"] == "stockanalysis" and r["kind"] == "bar"
                         for r in vrows)
    wrows = [json.loads(x) for x in webull.read_text().splitlines()]
    assert wrows and all(r["source"] == "webull" for r in wrows)
    assert not any(r["kind"] == "bar" for r in wrows)


def test_a_read_only_build_wrote_the_bar_book(tmp_path, monkeypatch):
    """W17. ``--status`` beside a live service must not write its files nor ask
    the endpoint: no recorder, no ``bars/`` directory, no request."""
    reader = FakeBarReader()
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=reader,
                      read_only=True)
    try:
        stage = app.bar_stage
        assert stage.recorder is None
        stage.begin_cycle(WINDOW)
        stage.refresh(WINDOW)
        app.dashboard.regime_reader()
        assert reader.calls == []
        assert not (tmp_path / "bars").exists()
    finally:
        app.close()


class _RateLimited(Exception):
    http_status = 429


class _Market:
    def __init__(self, body=None, exc=None):
        self.body, self.exc, self.calls = body, exc, []

    def get_batch_history_bar(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.exc is not None:
            raise self.exc
        return self.body


def _webull_body(day=DAY, delay=0):
    rows = []
    for i in range(390):
        ts = (dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET)
              + dt.timedelta(minutes=i)).astimezone(dt.UTC)
        rows.append({"time": ts.strftime("%Y-%m-%dT%H:%M:%S.000+0000"),
                     "open": "400.0", "high": "400.0", "low": "400.0",
                     "close": "400.0", "volume": "100",
                     "trading_session": "RTH"})
    rows.reverse()
    return {"result": [{"symbol": "TSLA", "delay_minutes": delay, "result": rows}]}


def test_the_real_reader_did_not_honour_the_bar_book_contract(tmp_path):
    """W18. The two sides were built by different hands. The real
    ``WebullQuotes`` over a fake SDK client, driving a real ``WebullBarBook``
    through the stage: series, delay, endpoint, ``requested_at``, count and the
    breaker reason all arrive."""
    from tbot.data.webull_quotes import WebullQuotes

    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = _Market(_webull_body())
    sent = WINDOW + dt.timedelta(seconds=0.2)
    q._wall_clock = lambda: sent
    stage, _ = new_stage(tmp_path, reader=q)
    stage.begin_cycle(WINDOW)
    stage.refresh(WINDOW)
    ls = stage.book.series("1m", WINDOW)
    assert ls.usable and len(ls.bars) > 0
    assert ls.endpoint == q._endpoint
    assert ls.delay_minutes == 0.0
    assert ls.requested_at == sent
    assert stage.trading_series("5m", WINDOW) is not None
    serve = [json.loads(x) for x in
             (tmp_path / "bars" / f"webull-{DAY.isoformat()}.jsonl")
             .read_text().splitlines()]
    req = [r for r in serve if r["kind"] == "serve"][-1]["request"]
    assert req["asked"] and req["answered"] and req["count"] == 1200

    limited = WebullQuotes(app_key="k", app_secret="s")
    limited._market_api = _Market(exc=_RateLimited("429"))
    limited._wall_clock = lambda: sent
    stage2, _ = new_stage(tmp_path / "limited", reader=limited)
    stage2.begin_cycle(WINDOW)
    stage2.refresh(WINDOW)
    assert "rate limited" in stage2.reason("1m", WINDOW)


def test_the_agreement_line_read_an_absent_print_as_zero(tmp_path, logs):
    """W19. Unknown is not zero: an absent live print is ``unknown``, never 0;
    a present one gives ``delta_bp = (close - print) / print x 1e4``."""
    reader = FakeBarReader(price=lambda day, i: 357.60)
    stage, _ = new_stage(tmp_path, "shadow", reader=reader)
    at = et(9, 50, 9)
    stage.begin_cycle(at)
    stage.refresh(at)
    run_drive(stage, tmp_path, at=at, correction_spot=None)
    line = [m for m in text(logs).splitlines() if "webull_bars_agree:" in m]
    assert line and "chain_print=unknown" in line[-1]
    assert "delta_bp=0" not in line[-1] and "chain_print=0" not in line[-1]
    logs.clear()
    run_drive(stage, tmp_path, at=at, correction_spot=357.61)
    line = [m for m in text(logs).splitlines() if "webull_bars_agree:" in m][-1]
    expected = (357.60 - 357.61) / 357.61 * 1e4
    assert "chain_print=357.61" in line and "bar_close=357.60" in line
    assert f"delta_bp={expected:.1f}" in line
    assert "bar_age_s=69" in line


def test_a_bar_request_slept_inside_the_cycle(tmp_path, monkeypatch):
    """W20. Honour a limit by not asking, never by waiting. The real reader
    answers HTTP 429; ``time.sleep`` is a bomb; the cycle completes."""
    from tbot.data.webull_quotes import WebullQuotes

    class Slept(BaseException):
        """Not an Exception: the stage's own guard must not be able to swallow
        the bomb and hide that something slept."""

    def boom(*a, **k):
        raise Slept("a bar request slept inside the cycle")

    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = _Market(exc=_RateLimited("429"))
    app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=q)
    monkeypatch.setattr(time, "sleep", boom)
    try:
        assert isinstance(app.run_once(WINDOW), CycleResult)
        assert isinstance(app.run_once(WINDOW + dt.timedelta(minutes=1)),
                          CycleResult)
        assert len(q._market_api.calls) >= 1
    finally:
        app.close()


def test_the_bars_stage_ran_before_the_clock_was_aware(tmp_path, monkeypatch, logs):
    """W21. A naive ``at`` reaching the stage is a programming error, not a
    default-to-UTC: logged, never stored, no request, no raise."""
    reader = FakeBarReader()
    stage, _ = new_stage(tmp_path, reader=reader)
    naive = dt.datetime(2026, 9, 8, 9, 46, 9)
    stage.begin_cycle(naive)
    stage.refresh(naive)
    assert stage.at is None and reader.calls == []
    assert "naive" in text(logs, logging.WARNING).lower() or \
        "timezone" in text(logs, logging.WARNING).lower()
    assert stage.trading_series("1m", naive) is None
    app, _ = make_app(tmp_path / "app", monkeypatch, bars="on", reader=reader)
    try:
        app.bar_stage.begin_cycle(naive)
        app.bar_stage.refresh(naive)
        assert app.bar_stage.at is None and reader.calls == []
    finally:
        app.close()


def test_the_shadow_counterfactual_touched_the_drive_state(tmp_path, monkeypatch, logs):
    """W22. The log-only reading must not act. Webull would fire, stockanalysis
    is quiet: the live reading, the drive log file and the orders are those of
    ``off``. The counterfactual is log-free (``drive_log=None``): with today
    already in the real log it still reports what Webull's bars alone say."""
    reader = history_reader(drive_args())
    app, spies = make_app(tmp_path, monkeypatch, bars="shadow", reader=reader,
                          chain=drive_chain(), dry_run="false")
    spies.intraday_series = _series(DAY, open_px=400.0, last_px=400.2)
    try:
        warm(app)
        app.dashboard.opening_drive_log.record(
            DAY, occ_symbol="TSLA260911C00400000", direction="up",
            move=0.005, at=et(9, 40).astimezone(ET))
        result = app.run_once(WINDOW)
        live = app.dashboard.opening_drive
        assert not live.fires
        assert "already fired" in live.why, live.why
        line = [m for m in text(logs).splitlines() if "webull_drive_shadow:" in m]
        assert line, "the counterfactual line was never logged"
        assert "fires=1" in line[-1] and "| live: fires=0" in line[-1], line[-1]
        assert not [o for o in result.orders
                    if (o.intent.meta or {}).get("strategy") == "opening_drive"]
        stored = json.loads((tmp_path / "opening_drive.json").read_text())
        assert list(stored) == [DAY.isoformat()]
        assert stored[DAY.isoformat()]["move"] == 0.005
    finally:
        app.close()


# ---------------------------------------------------------- the boot log line
def test_the_boot_log_did_not_say_which_bars_mode_the_process_ran_in(
        tmp_path, monkeypatch, logs):
    """The mode is printed once at boot, in every mode, so an operator reading
    the log can tell what a restart picked up from the environment."""
    for mode, expected in (("on", "mode=on"), ("shadow", "mode=shadow"),
                           (None, "mode=off")):
        logs.clear()
        sub = tmp_path / str(mode)
        sub.mkdir()
        app, _ = make_app(sub, monkeypatch, bars=mode, reader=FakeBarReader())
        app.close()
        boot = [m for m in text(logs).splitlines() if m.startswith("webull bars:")]
        assert boot and expected in boot[0], boot


def test_no_webull_reader_in_on_mode_failed_closed_without_stockanalysis(
        tmp_path, monkeypatch, logs):
    """Design 5.2: no reader (or one lacking the contract) in ``on`` is an ERROR
    once and no book; the chart and the drive read nothing and stockanalysis is
    still not consulted."""
    app, spies = make_app(tmp_path, monkeypatch, bars="on", reader=None)
    spies.intraday_series = _series(DAY, open_px=400.0, last_px=402.4)
    try:
        assert app.bar_stage.book is None
        assert "could not be built" in text(logs, logging.ERROR)
        app.run_once(WINDOW)
        assert spies.intraday == []
        assert app.dashboard.regime is None
    finally:
        app.close()

    class NoBars:
        def overlays(self, symbols):
            return {}

    sub = tmp_path / "nobars"
    sub.mkdir()
    logs.clear()
    app, _ = make_app(sub, monkeypatch, bars="on", reader=NoBars())
    try:
        assert app.bar_stage.book is None
        assert "stock_bars_fetch" in text(logs, logging.ERROR)
    finally:
        app.close()


def test_every_bar_stage_method_has_a_caller_in_the_cycle():
    """W1's guard, structural: every public method of the stage is called, on
    the stage, from the cycle's own code (``run_once`` / ``get_regime`` / the
    drive / ``build``). A call made by the stage to itself, or to the book it
    wraps (``self.book.refresh(...)``, ``self.trading_series(...)``), is not a
    caller: it was what let ``refresh`` and ``trading_series`` pass with no
    consumer. The method list is read off the class, so a method added later
    with no caller fails here instead of waiting to be remembered."""
    import ast
    import inspect
    from pathlib import Path

    tree = ast.parse(Path(app_mod.__file__).read_text())
    stage_cls = next(n for n in tree.body
                     if isinstance(n, ast.ClassDef) and n.name == "_BarStage")
    inside = {id(n) for n in ast.walk(stage_cls)}

    def on_the_stage(func: ast.Attribute) -> bool:
        owner = func.value
        return ((isinstance(owner, ast.Name) and owner.id == "bar_stage")
                or (isinstance(owner, ast.Attribute) and owner.attr == "bar_stage"))

    called = {n.func.attr for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
              and id(n) not in inside and on_the_stage(n.func)}
    public = {name for name, member in inspect.getmembers(_BarStage)
              if not name.startswith("_") and inspect.isfunction(member)}
    assert {"begin_cycle", "refresh", "trading_series", "drive_input",
            "record_vendor", "observe_drive", "reason", "attach",
            "describe_boot"} <= public, public
    orphans = sorted(public - called)
    assert not orphans, f"_BarStage methods with no caller in the cycle: {orphans}"
