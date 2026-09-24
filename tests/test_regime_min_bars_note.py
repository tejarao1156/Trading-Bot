"""The chart's "not enough bars" note must name the gate that actually refused it.

`read_regime` refuses a series shorter than `MIN_BARS` (200) and explains why in
its notes, which `Regime.describe()` hands to the operator verbatim. The note
hard-coded 250 -- a figure left over from an earlier gate -- so an operator with
230 bars was told the chart needed 250 and would look for twenty more that were
never required. The gate was right; the explanation was not.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import re
from pathlib import Path

import pytest

from tbot.compute.regime import MIN_BARS, read_regime
from tbot.data.bars import BarSeries, parse_sa_candles
from tbot.market_calendar import ET

FIXTURE = Path(__file__).parent / "fixtures" / "tsla_5m_20260904.json.gz"
CAPTURED_AT = dt.datetime(2026, 9, 4, 16, 0, tzinfo=ET)


@pytest.fixture(scope="module")
def regular() -> BarSeries:
    with gzip.open(FIXTURE, "rb") as fh:
        candles = json.loads(fh.read())
    return parse_sa_candles(candles, "TSLA", "5m").regular_session()


def _newest(series: BarSeries, n: int) -> BarSeries:
    # The newest n bars, so the series is current at CAPTURED_AT and the only
    # reason the chart can be refused is its length.
    return BarSeries(series.symbol, series.interval, series.bars[-n:])


def test_the_short_chart_note_quoted_250_bars_when_the_gate_is_min_bars(regular):
    short = read_regime(_newest(regular, MIN_BARS - 1), now=CAPTURED_AT)
    assert not short.is_known
    said = short.describe()
    quoted = [int(n) for n in re.findall(r"\d+", short.notes[0])]
    assert MIN_BARS in quoted, (
        f"the operator is told a bar count other than the {MIN_BARS} the gate "
        f"uses: {said!r}")
    assert 250 not in quoted, f"stale 250-bar figure still quoted: {said!r}"
    assert f"only {MIN_BARS - 1} bars" in said


def test_the_gate_itself_is_unchanged_by_the_wording_fix(regular):
    """Requirement zero: the note changed, the threshold did not.

    One bar short is refused; exactly MIN_BARS is read. A wording fix that
    moved the gate would either silence the chart or read it too early.
    """
    assert len(regular) >= MIN_BARS
    assert not read_regime(_newest(regular, MIN_BARS - 1), now=CAPTURED_AT).is_known
    at_gate = read_regime(_newest(regular, MIN_BARS), now=CAPTURED_AT)
    assert at_gate.is_known
    assert at_gate.bars_used == MIN_BARS
