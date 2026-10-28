"""Kronos forecast boundary: wraps ONE Kronos ``predict()`` call and turns its output
into a typed, frozen hypothesis -- never a price, size, strike or limit.

CLAUDE.md section 3 ("The model boundary"): "Models generate hypotheses; code computes
results... A model has no field in which to express a price, size, limit or contract."
Kronos is a generative model -- it predicts future candles the way a language model
predicts the next word (``docs/audit/research/kronos-integration.md`` section 1) -- so
the same rule applies to it, word for word. This module is the one place that calls
Kronos's own ``predict()``. Everything it returns is named so that no field could be
mistaken for a price, a size, a strike or a limit (``tbot.llm.decision``'s own
discipline, copied here): :func:`test_a_kronos_row_carried_a_price_or_size_field` in
``tests/test_kronos_order_boundary.py`` checks this by static scan over
:class:`KronosReading`'s own field names.

**Point-in-time, structurally, not by convention** (CLAUDE.md section 5: "Lessons are
point-in-time gated... signals fire on a bar's close"). :func:`forecast` drops any bar
whose own close (``ts`` + one minute -- bars are stamped at their OPEN,
``tbot.data.bars.Bar``'s own docstring) is at or after ``now``, before it ever reaches
the model. This holds even if the caller's own bar supply is wrong: the intended
caller, ``tbot.research.kronos_watcher``, is ALSO expected to pass only
point-in-time bars, read through ``tbot.storage.bar_book.BarBook.load_bars(...,
as_of=now)`` -- so this is the second, independent gate, not the only one.
``tests/test_kronos_forecast_point_in_time.py::test_kronos_forecast_never_sees_a_future_bar``
proves it by constructing a bar list with one bar stamped after ``now`` and showing
its price never reaches the context Kronos is given (mutation-tested: delete the
filter, watch the test fail).

**Never raises** (CLAUDE.md section 6: "a cycle never raises"). Any exception --
a bad clock, too little context, a model error, an out-of-memory crash inside
``predict()`` -- is caught and recorded on the returned :class:`KronosReading` as
``error``; every other field is then the safe "nothing happened" default, never a
half-built guess.

**This module places no order.** It imports no broker, no order type, no risk engine,
and defines no function that could place, cancel or preview one. It does not import
the trading engine, risk module or signal desk either --
``tests/test_kronos_order_boundary.py`` checks both, over this module's full import
closure.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from tbot.data.bars import Bar

log = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_MODEL_NAME",
    "DEFAULT_TOKENIZER_NAME",
    "FLAT_PCT_TOLERANCE",
    "MIN_CONTEXT_BARS",
    "KronosReading",
    "SupportsPredict",
    "forecast",
    "load_predictor",
    "select_device",
]

ONE_MINUTE = dt.timedelta(minutes=1)

MIN_CONTEXT_BARS = 30
"""CLAUDE.md section 5's own floor, applied here too: fewer than thirty 1-minute bars
of point-in-time context is not a context Kronos can honestly be judged on -- it is
reported as insufficient, exactly like any other statistic in this repo below the
floor, never silently forecast anyway."""

FLAT_PCT_TOLERANCE = 0.05
"""A forecast move inside +/-0.05% of the last real close is recorded as ``flat``, not
``up`` or ``down``: the spread across five independent sample_count=1 runs measured in
the sandbox run was $2.41 on a ~$407 underlying (about 0.6%), so anything far smaller
than that spread is noise, not a directional call."""

DEFAULT_MODEL_NAME = "NeoQuasar/Kronos-small"
DEFAULT_TOKENIZER_NAME = "NeoQuasar/Kronos-Tokenizer-base"
DEFAULT_MAX_CONTEXT = 512

_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
_VENDOR_DIR = Path(__file__).resolve().parents[1] / "research" / "kronos_vendor"


class SupportsPredict(Protocol):
    """What :func:`forecast` needs from a predictor. ``KronosPredictor`` (the vendored,
    real one) satisfies this; so does any test double."""

    device: str

    def predict(self, *, df: Any, x_timestamp: Any, y_timestamp: Any, pred_len: int,
                T: float, top_p: float, sample_count: int) -> Any: ...


@dataclass(frozen=True)
class KronosReading:
    """One Kronos forecast call's HYPOTHESIS. Never a price, size, strike or limit.

    Field names deliberately avoid every token this repo's own order-boundary scan
    treats as a trading field (the macd/rsi shadow's own forbidden set, extended by one
    for Kronos: ``price``, ``limit``, ``limit_price``, ``quantity``, ``qty``, ``order``,
    ``order_id``, ``intent``, ``occ_symbol``, ``contract``, ``account``, ``tif``,
    ``strike``, ``size``). ``predicted_close_pct`` is a PERCENT MOVE this module's own
    code computed from the model's raw output column; the model itself asserted no
    probability or confidence, and none is invented here (CLAUDE.md section 2: "missing
    data must never become invented data" -- the same rule for a model's missing
    confidence as for a missing bid size).
    """

    symbol: str
    forecast_at: dt.datetime
    horizon_minutes: int
    pred_len: int
    model_name: str
    tokenizer_name: str
    device: str
    sample_count: int
    temperature: float
    top_p: float
    context_bar_count: int
    context_from: dt.datetime | None
    context_to: dt.datetime | None
    predicted_direction: str | None
    predicted_close_pct: float | None
    predicted_path_len: int
    error: str | None


def _finite(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def _point_in_time_bars(bars: Sequence[Bar], now: dt.datetime, max_context: int) -> list[Bar]:
    """Bars whose own close is strictly before ``now``, newest ``max_context`` kept.

    A bar is stamped at its OPEN (``Bar``'s own docstring), so a one-minute bar closes
    at ``ts + ONE_MINUTE``; a bar whose close is at or after ``now`` is still forming,
    or is from the future, and is dropped here regardless of what the caller passed in.
    Non-finite OHLC values are dropped too: "unknown is not zero" extends to context a
    forecast is built from, not only to a quote.
    """
    dedup: dict[dt.datetime, Bar] = {}
    for b in bars:
        if not isinstance(b.ts, dt.datetime) or b.ts.tzinfo is None:
            continue
        if b.ts + ONE_MINUTE > now:
            continue
        if not all(_finite(v) for v in (b.open, b.high, b.low, b.close, b.volume)):
            continue
        dedup[b.ts] = b
    ordered = [dedup[k] for k in sorted(dedup)]
    return ordered[-max_context:] if max_context and len(ordered) > max_context else ordered


def forecast(bars: Sequence[Bar], *, now: dt.datetime, horizon_minutes: int,
             predictor: SupportsPredict, symbol: str = "TSLA",
             model_name: str = DEFAULT_MODEL_NAME, tokenizer_name: str = DEFAULT_TOKENIZER_NAME,
             max_context: int = DEFAULT_MAX_CONTEXT, sample_count: int = 1,
             temperature: float = 1.0, top_p: float = 0.9) -> KronosReading:
    """One forecast call, ``horizon_minutes`` bars ahead. Never raises.

    ``bars`` should already be point-in-time (``BarBook.load_bars(..., as_of=now)``);
    this function re-filters anyway (see the module docstring) so a bad supplier can
    never leak a future bar into the model.
    """
    device = getattr(predictor, "device", "unknown")

    def blank(error: str) -> KronosReading:
        return KronosReading(
            symbol=symbol, forecast_at=now if isinstance(now, dt.datetime) else _EPOCH,
            horizon_minutes=horizon_minutes, pred_len=horizon_minutes, model_name=model_name,
            tokenizer_name=tokenizer_name, device=device, sample_count=sample_count,
            temperature=temperature, top_p=top_p, context_bar_count=0, context_from=None,
            context_to=None, predicted_direction=None, predicted_close_pct=None,
            predicted_path_len=0, error=error)

    try:
        if not isinstance(now, dt.datetime) or now.tzinfo is None:
            return blank("the forecast clock has no timezone")
        if not isinstance(horizon_minutes, int) or horizon_minutes <= 0:
            return blank("horizon_minutes must be a positive integer")
        usable = _point_in_time_bars(bars or [], now, max_context)
        if len(usable) < MIN_CONTEXT_BARS:
            return blank(f"insufficient point-in-time context: {len(usable)} bar(s), "
                        f"need at least {MIN_CONTEXT_BARS}")

        import pandas as pd

        df = pd.DataFrame({
            "open": [b.open for b in usable], "high": [b.high for b in usable],
            "low": [b.low for b in usable], "close": [b.close for b in usable],
            "volume": [b.volume for b in usable],
        })
        df["amount"] = df["close"] * df["volume"]
        x_timestamp = pd.Series([b.ts for b in usable])
        last_ts = usable[-1].ts
        y_timestamp = pd.Series([last_ts + ONE_MINUTE * (i + 1) for i in range(horizon_minutes)])

        pred_df = predictor.predict(df=df, x_timestamp=x_timestamp, y_timestamp=y_timestamp,
                                    pred_len=horizon_minutes, T=temperature, top_p=top_p,
                                    sample_count=sample_count)
        path_len = 0 if pred_df is None else len(pred_df)
        if path_len == 0 or "close" not in getattr(pred_df, "columns", []):
            return KronosReading(
                symbol=symbol, forecast_at=now, horizon_minutes=horizon_minutes,
                pred_len=horizon_minutes, model_name=model_name, tokenizer_name=tokenizer_name,
                device=device, sample_count=sample_count, temperature=temperature, top_p=top_p,
                context_bar_count=len(usable), context_from=usable[0].ts, context_to=last_ts,
                predicted_direction=None, predicted_close_pct=None, predicted_path_len=0,
                error="predict() returned no usable rows")

        last_close = usable[-1].close
        forecast_close = float(pred_df["close"].iloc[-1])
        pct: float | None = None
        direction: str | None = None
        if _finite(last_close) and last_close != 0 and _finite(forecast_close):
            pct = (forecast_close - last_close) / last_close * 100.0
            if pct > FLAT_PCT_TOLERANCE:
                direction = "up"
            elif pct < -FLAT_PCT_TOLERANCE:
                direction = "down"
            else:
                direction = "flat"
        return KronosReading(
            symbol=symbol, forecast_at=now, horizon_minutes=horizon_minutes,
            pred_len=horizon_minutes, model_name=model_name, tokenizer_name=tokenizer_name,
            device=device, sample_count=sample_count, temperature=temperature, top_p=top_p,
            context_bar_count=len(usable), context_from=usable[0].ts, context_to=last_ts,
            predicted_direction=direction, predicted_close_pct=pct, predicted_path_len=path_len,
            error=None)
    except Exception as exc:                          # a cycle never raises
        log.exception("kronos forecast: the call failed")
        return blank(f"{type(exc).__name__}: {exc}")


def select_device() -> str:
    """``cuda -> mps -> cpu``, matching ``KronosPredictor``'s own auto-detect (vendored,
    unmodified, in ``kronos_vendor/model/kronos.py``; confirmed live in
    ``docs/audit/research/kronos-integration.md``). Imports torch, so only a caller
    that has installed the ``kronos`` extra may call this."""
    import torch

    if torch.cuda.is_available():
        return "cuda:0"
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps"
    return "cpu"


def load_predictor(*, model_name: str = DEFAULT_MODEL_NAME,
                   tokenizer_name: str = DEFAULT_TOKENIZER_NAME,
                   max_context: int = DEFAULT_MAX_CONTEXT) -> SupportsPredict:
    """Loads torch, the vendored Kronos code, and the two Hugging Face weight sets, and
    returns a ready ``KronosPredictor``. Imports torch (and the vendored model code)
    LAZILY, inside this function, so ``tbot.compute.kronos_forecast`` stays importable
    -- and :func:`forecast`'s own logic stays fully testable -- on a host with no
    ``torch`` installed at all; the module-level test suite never calls this function.

    ``.eval()`` on both the tokenizer and the model BEFORE constructing
    ``KronosPredictor`` is required on Apple MPS: Kronos's own vendored code never
    calls ``.eval()``, so ``nn.Module.training`` stays ``True`` and the attention layer
    passes a nonzero dropout into ``scaled_dot_product_attention``, which MPS's own
    kernel rejects (CPU/CUDA accept it) -- a real upstream bug
    (``kronos_vendor/NOTICE.md``), not a workaround invented here.
    """
    import sys

    vendor_dir = str(_VENDOR_DIR)
    if vendor_dir not in sys.path:
        sys.path.insert(0, vendor_dir)
    from model import Kronos, KronosPredictor, KronosTokenizer

    tokenizer = KronosTokenizer.from_pretrained(tokenizer_name)
    model = Kronos.from_pretrained(model_name)
    tokenizer.eval()
    model.eval()
    return KronosPredictor(model, tokenizer, max_context=max_context)
