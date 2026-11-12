"""The record-only Kronos watcher: a candle-forecasting model's forecast, recorded,
never traded.

**What it does, once per cycle it is due.** Reads TSLA's own recorded one-minute
bars through the SAME point-in-time accessor the live exits read
(``tbot.storage.bar_book.BarBook.load_bars(..., as_of=now)``), asks
``tbot.compute.kronos_forecast.forecast`` for a 5-minute and a 15-minute-ahead
forecast, and records the answer (direction, percent move, the model/device used,
never a price). Nothing it writes is read by anything that decides. Everything goes
to ``<data_dir>/kronos_watch/`` (``tbot.storage.kronos_log``).

**It cannot trade.** It imports no broker, no order type, no risk engine and no
intent; it holds only a bars-reading callable with no ``submit``.
``tests/test_kronos_order_boundary.py`` holds that by the module's full import
closure, copying the exact scan ``test_a_shadow_trade_sent_an_order`` uses for the
MACD/RSI watcher. It is a brand-new, wholly unproven signal
(``docs/audit/research/kronos-integration.md``): no decision anywhere reads its
output, and :mod:`tbot.research.kronos_replay` (the offline backtest) is the only
thing that ever judges it.

**Pinned off for real money, and off by default everywhere.** ``kronos_watch_enabled``
defaults to ``False`` (CLAUDE.md "Working with BMAD" section 4: "Switch off-by-default
on anything but paper"); a prod profile or any real-money venue's credentials
(``tbot.config.active_profile`` / ``real_money_venues``) make :meth:`run_cycle` do
nothing at all, whatever a settings row or a ``TBOT_`` line says
(:func:`kronos_watch_allowed`, and
``test_the_kronos_watcher_ran_with_real_money_credentials``) -- the same pin
``tbot.shadow_learning.research.macd_rsi_watcher.watcher_allowed`` uses, applied to a component that
only records, because a record-only component that can reach a real-money host is
still a request on that account's key.

**Not wired into the live application.** ``tbot.app`` imports neither this module nor
``kronos_forecast``, on purpose, in this build: ``app.py`` is a large, heavily shared
file that several other build groups are editing in parallel this same night
(CLAUDE.md "Working with BMAD" section 2b: "file-disjointness is the whole trick...
give one shared file to exactly one group"). Wiring ``run_cycle`` into the live loop's
tick is a small, separate, later change for whichever group owns ``app.py`` next; this
module is built and tested to be ready for it, with a ``run_cycle(now)`` shaped
exactly like ``MacdRsiWatcher.run_cycle`` so that wiring is a copy of the existing
``_build_macd_rsi_watcher`` / ``_run_macd_rsi_watcher`` pattern, not a new one.

**A cycle never raises.** :meth:`run_cycle` catches everything; a horizon that fails
is recorded and the next one still runs (CLAUDE.md section 6).
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from tbot.compute.kronos_forecast import KronosReading, forecast
from tbot.data.bars import Bar
from tbot.market_calendar import ET
from tbot.storage.kronos_log import KronosLog

log = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_HORIZONS_MINUTES",
    "DEFAULT_INTERVAL_MINUTES",
    "KronosWatcher",
    "kronos_watch_allowed",
]

DEFAULT_HORIZONS_MINUTES: tuple[int, ...] = (5, 15)
"""Only 5 and 15 minutes ahead are forecast. Only 22 trading days of local 1-minute
TSLA bar history exist today (``docs/audit/research/kronos-integration.md`` section
5.2), so only a SHORT horizon can honestly be walk-forward tested with any real
sample size tonight; a multi-week horizon is not attempted and is not claimed."""

DEFAULT_INTERVAL_MINUTES = 15
"""How often a new forecast is made, not every 60-second cycle: CLAUDE.md section 6,
"one slow host cannot consume the cycle budget" -- a neural-network inference call
(about 1 second on warmed-up MPS, measured in the sandbox run; never free, and never
assumed to run inside a budget this module does not own) is throttled the same way
the pre-market probe in ``macd_rsi_watcher.py`` throttles itself."""


def kronos_watch_allowed(config: Mapping[str, Any], env: Mapping[str, str] | None = None
                         ) -> tuple[bool, str]:
    """``(True, "")`` when the watcher may run, else ``(False, why)``.

    Off unless ``kronos_watch_enabled`` is exactly ``True`` (default ``False``), and
    off on a prod profile or with any real-money venue's credentials in the
    environment, whatever the row says -- copied from
    ``tbot.shadow_learning.research.macd_rsi_watcher.watcher_allowed``.
    """
    from tbot.config import PROD, active_profile, real_money_venues

    source = env if env is not None else __import__("os").environ
    if config.get("kronos_watch_enabled", False) is not True:
        return False, "kronos_watch_enabled is not true"
    venues = real_money_venues(source)
    if venues:
        return False, f"pinned off: credentials for {', '.join(venues)} are present"
    if active_profile(source) == PROD:
        return False, "pinned off: this is a prod profile"
    return True, ""


class KronosWatcher:
    """One per process. Holds no trading state; everything is rebuilt from disk."""

    def __init__(self, *, data_dir: str, config: Mapping[str, Any],
                env: Mapping[str, str] | None = None,
                tsla_bars: Callable[[dt.datetime], Sequence[Bar] | None],
                predictor_factory: Callable[[], Any] | None = None,
                kronos_log: KronosLog | None = None,
                symbol: str = "TSLA",
                horizons_minutes: Sequence[int] = DEFAULT_HORIZONS_MINUTES,
                interval_minutes: float = DEFAULT_INTERVAL_MINUTES) -> None:
        """``tsla_bars(now)`` returns TSLA's point-in-time final one-minute bars (for
        example ``BarBook.load_bars("TSLA", "1m", "webull", as_of=now, sessions=5)``),
        or ``None``/``[]`` when none exist yet. It adds NO request of its own: this
        watcher reads the very tape the exits read, never a second copy.

        ``predictor_factory()``, called at most once, must return something satisfying
        ``tbot.compute.kronos_forecast.SupportsPredict``. When ``None`` (the default),
        :meth:`run_cycle` records every forecast as an error ("no predictor") rather
        than importing torch or the vendored model -- a caller that never wants a real
        forecast (most tests) never pays for either.
        """
        self._tsla_bars = tsla_bars
        self._config = dict(config)
        self._env = env
        self._symbol = symbol
        self._horizons = tuple(horizons_minutes)
        self._interval = dt.timedelta(minutes=interval_minutes)
        self._predictor_factory = predictor_factory
        self._predictor: Any = None
        self.log = kronos_log if kronos_log is not None else KronosLog(data_dir)
        self._next_due: dt.datetime | None = None
        self.cycles = 0
        self.last_problem: str | None = None

    # ------------------------------------------------------------------ the cycle
    def run_cycle(self, now: dt.datetime) -> dict[str, Any]:
        """One cycle at the cycle clock ``now`` (aware). Never raises. Returns a
        summary with ``ran`` and, when it did, one entry per horizon in
        :pyattr:`DEFAULT_HORIZONS_MINUTES`."""
        summary: dict[str, Any] = {"ran": False, "why": None, "horizons": {}}
        try:
            if not isinstance(now, dt.datetime) or now.tzinfo is None:
                summary["why"] = "the cycle clock has no timezone; nothing ran"
                return summary
            ok, why = kronos_watch_allowed(self._config, self._env)
            if not ok:
                summary["why"] = why
                return summary
            if self._next_due is not None and now < self._next_due:
                summary["why"] = "not due yet (on its own slower cadence)"
                return summary
            self.cycles += 1
            self._next_due = now + self._interval
            day = now.astimezone(ET).date()
            try:
                bars = list(self._tsla_bars(now) or [])
            except Exception as exc:          # the bar reader failing is not "ran"
                self.last_problem = f"bars: {type(exc).__name__}: {exc}"
                log.exception("kronos watcher: reading TSLA bars failed")
                summary["why"] = f"could not read TSLA bars: {type(exc).__name__}"
                return summary
            summary["ran"] = True
            for horizon in self._horizons:
                summary["horizons"][horizon] = self._guarded(
                    horizon, lambda h=horizon: self._forecast_one(h, now, day, bars))
            self._grade_due(day, now)
        except Exception as exc:                      # a cycle never raises
            self.last_problem = f"{type(exc).__name__}: {exc}"
            log.exception("kronos watcher: the cycle failed")
            summary["ran"] = False
            summary["why"] = f"the watcher cycle failed: {type(exc).__name__}"
        return summary

    def _guarded(self, horizon: int, fn) -> dict[str, Any]:
        try:
            return fn() or {}
        except Exception as exc:                      # one horizon failing stops no other
            self.last_problem = f"{horizon}m: {type(exc).__name__}: {exc}"
            log.exception("kronos watcher: %s minute horizon failed", horizon)
            return {"error": type(exc).__name__}

    def _predictor_or_none(self) -> Any:
        if self._predictor is None and self._predictor_factory is not None:
            self._predictor = self._predictor_factory()
        return self._predictor

    # ------------------------------------------------------------------ forecasting
    def _forecast_one(self, horizon: int, now: dt.datetime, day: dt.date,
                      bars: list[Bar]) -> dict[str, Any]:
        predictor = self._predictor_or_none()
        if predictor is None:
            reading = KronosReading(
                symbol=self._symbol, forecast_at=now, horizon_minutes=horizon,
                pred_len=horizon, model_name="", tokenizer_name="", device="none",
                sample_count=0, temperature=0.0, top_p=0.0, context_bar_count=0,
                context_from=None, context_to=None, predicted_direction=None,
                predicted_close_pct=None, predicted_path_len=0, error="no predictor loaded")
        else:
            reading = forecast(bars, now=now, horizon_minutes=horizon, predictor=predictor,
                               symbol=self._symbol)
        context_last_close = None
        if reading.context_to is not None:
            for b in bars:
                if b.ts == reading.context_to:
                    context_last_close = b.close
                    break
        key = f"fc|{self._symbol}|{now.astimezone(ET).isoformat()}|{horizon}"
        self.log.append(self._symbol, day, "forecast", key,
                        _reading_row(reading, context_last_close))
        return {"direction": reading.predicted_direction, "error": reading.error}

    # ------------------------------------------------------------------ grading
    def _grade_due(self, today: dt.date, now: dt.datetime) -> None:
        """Grade every forecast whose horizon has fully closed and is on disk.

        CLAUDE.md section 5: "reflections resolve only after the full outcome
        window" -- a forecast is graded only once a bar exists, in the watcher's own
        bar supply, whose ``ts`` is at or after the forecast's target instant AND
        whose own close (``ts`` + one minute) is at or before ``now``: the resolving
        bar must itself already be a settled, point-in-time bar, not a guess.
        """
        for day in (today, today - dt.timedelta(days=1)):
            rows = self.log.read_day(self._symbol, day)
            forecasts = [r for r in rows if r["kind"] == "forecast" and r.get("error") is None]
            graded = {(r["signal_key"]) for r in rows if r["kind"] == "grade"}
            bars = list(self._tsla_bars(now) or [])
            by_ts = {b.ts: b for b in bars}
            for row in forecasts:
                key = row["key"]
                if key in graded:
                    continue
                target_iso = row.get("target_ts")
                if not target_iso:
                    continue
                target_ts = dt.datetime.fromisoformat(target_iso)
                resolving = by_ts.get(target_ts)
                if resolving is None or resolving.ts + dt.timedelta(minutes=1) > now:
                    continue                       # the resolving bar is not yet settled
                last_real_close = row.get("context_last_close")
                if last_real_close is None:
                    continue
                move_pct = None
                if last_real_close:
                    move_pct = (resolving.close - last_real_close) / last_real_close * 100.0
                actual_direction = (
                    "up" if move_pct is not None and move_pct > 0.0 else
                    "down" if move_pct is not None and move_pct < 0.0 else "flat")
                predicted_direction = row.get("predicted_direction")
                lazy_direction = "flat"            # the lazy baseline: next close == last close
                grade = {
                    "signal_key": key, "horizon_minutes": row.get("horizon_minutes"),
                    "predicted_direction": predicted_direction,
                    "predicted_close_pct": row.get("predicted_close_pct"),
                    "actual_direction": actual_direction, "actual_close_pct": move_pct,
                    "direction_correct": (predicted_direction == actual_direction
                                         if predicted_direction is not None else None),
                    "lazy_direction_correct": lazy_direction == actual_direction,
                    "predicted_close_pct_miss": (
                        abs(row["predicted_close_pct"] - move_pct)
                        if row.get("predicted_close_pct") is not None and move_pct is not None
                        else None),
                }
                self.log.append(self._symbol, day, "grade", key, grade)


def _reading_row(reading: KronosReading, context_last_close: float | None) -> dict[str, Any]:
    target_ts = (None if reading.context_to is None else
                reading.context_to + dt.timedelta(minutes=reading.horizon_minutes))
    return {
        "forecast_at": reading.forecast_at, "horizon_minutes": reading.horizon_minutes,
        "pred_len": reading.pred_len, "model_name": reading.model_name,
        "tokenizer_name": reading.tokenizer_name, "device": reading.device,
        "sample_count": reading.sample_count, "temperature": reading.temperature,
        "top_p": reading.top_p, "context_bar_count": reading.context_bar_count,
        "context_from": reading.context_from, "context_to": reading.context_to,
        "target_ts": None if target_ts is None else target_ts.astimezone(ET).isoformat(),
        "predicted_direction": reading.predicted_direction,
        "predicted_close_pct": reading.predicted_close_pct,
        "predicted_path_len": reading.predicted_path_len,
        "context_last_close": context_last_close,
        "error": reading.error,
    }
