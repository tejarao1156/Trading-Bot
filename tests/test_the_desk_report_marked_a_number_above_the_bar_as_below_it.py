"""REST3-18 / SIDE-2026-09-23-desk-report (COSMETIC, display only).

``propose_signal_desk``'s report line printed ``reading.confidence`` -- the
signal's raw, uncapped claim -- beside ``(<act_threshold)`` whenever the
reading did not clear. But ``cleared`` is computed from ``_actable()``, which
additionally applies the chart cap (at most 0.8x the bar with live money) to
any chart-carried reading such as ``momentum`` or ``negative_gamma``. When
the chart cap pulled the actable value under the bar while the raw
confidence stayed above it, the live log read ``momentum: up 0.61 (<0.40)``
-- 0.61 is not less than 0.40. A number above the bar, printed as if it were
below it. Seen 11x in rejection 2026-09-23 13:35Z+ (BLIND-RUN-REST3.json,
survivors[96], id SIDE-2026-09-23-desk-report).

Display only: ``_actable()`` itself, and therefore ``cleared`` and every
trading decision downstream of it, was already correct -- this is purely
what the desk prints, which this repo also treats as truth-telling: the
report is read by `tbot.app._make_proposer`'s "no thesis" line and by anyone
following the live log. The fix prints the number that was actually
compared to the bar (the actable, chart-capped value) rather than the raw
one, and leaves `cleared`, and therefore every intent the desk proposes,
byte-for-byte unchanged -- the regression test below pins that too.
"""
from __future__ import annotations

from test_signal_desk import NOW, _rows, chain  # noqa: F401  (fixture)
from test_signal_desk_ceiling import _view

from tbot.config import load_config
from tbot.ops.health import Level
from tbot.shadow_learning.compute.signal_desk import propose_signal_desk

# Matches the live example in the finding: raw confidence (0.776 at RSI 82)
# sits above the bar, but the chart cap -- 0.8x the bar, as at live money --
# pulls the actable value under it.
ACT_THRESHOLD = 0.40
CHART_CAP = 0.32


def _propose_capped(view, cfg):
    rows = _rows(view, cfg)
    return propose_signal_desk(
        view=view, rows=rows, snapshot=view.snapshot, config=cfg, cap=250.0,
        act_threshold=ACT_THRESHOLD, chart_cap=CHART_CAP, level=Level.L4_FULL,
        venue_is_remote=None)


def test_the_desk_report_marked_a_number_above_the_bar_as_below_it(chain):  # noqa: F811
    """A chart-capped reading must not be reported at its raw confidence
    beside a "not cleared" marker the raw number does not actually fail.

    Before the fix this asserted ``"momentum: up 0.78 (<0.40)"`` -- 0.78 is
    not below 0.40 -- which is exactly the class of line a reader (or the
    log) cannot trust. After the fix the number printed is the one that was
    actually held to the bar (0.32, under the 0.8x chart cap), so the
    "(<0.40)" suffix describes the number beside it.
    """
    cfg = load_config({}) | {"learning_act_threshold": ACT_THRESHOLD}
    view = _view(chain, Level.L4_FULL, rsi=82)
    intents, note = _propose_capped(view, cfg)

    assert "momentum: up" in note
    line = next(part for part in note.split("; ") if part.startswith("momentum:")
                or part.split(": momentum:")[-1].startswith("momentum:"))
    if line.startswith("signal desk: "):
        line = line[len("signal desk: "):]

    # The printed number must be <= the threshold whenever the line marks the
    # reading as not cleared -- a number that fails its own printed
    # comparison is the defect this test exists to catch.
    assert "(<0.40)" in line, note
    printed = float(line.split()[2])
    assert printed <= ACT_THRESHOLD, (
        f"printed {printed} beside '(<{ACT_THRESHOLD})' -- a number above "
        f"the bar, marked as below it: {line!r}")
    # Pinned to the actual actable value (chart-capped), not the raw 0.78.
    assert printed == 0.32, line

    # The decision itself (never touched by this fix) is unchanged: momentum
    # did not clear, so it produced no intent.
    assert all(i.meta["strategy"] not in ("momentum",) for i in intents)


def test_the_report_fix_does_not_change_which_signals_clear(chain):  # noqa: F811
    """Requirement zero: the report line is display, `cleared` is the trade
    gate. Fixing what is printed must not move a single signal across the
    bar it was already on the correct side of.

    `readings_out`'s `cleared` column -- what ``app.py`` grades and what
    `tbot.storage.signal_reading.acted_on` records -- is asserted unchanged
    here, not just the intents, since a display fix that quietly touched
    grading would be a money-path regression wearing a cosmetic label.
    """
    cfg = load_config({}) | {"learning_act_threshold": ACT_THRESHOLD}
    view = _view(chain, Level.L4_FULL, rsi=82)
    rows = _rows(view, cfg)
    out: list = []
    _, _ = propose_signal_desk(
        view=view, rows=rows, snapshot=view.snapshot, config=cfg, cap=250.0,
        act_threshold=ACT_THRESHOLD, chart_cap=CHART_CAP, level=Level.L4_FULL,
        venue_is_remote=None, readings_out=out)
    momentum_rows = [r for r in out if r[0] == "momentum"]
    assert len(momentum_rows) == 1
    _tag, direction, confidence, cleared = momentum_rows[0]
    assert direction == "up"
    # The graded confidence is still the signal's raw, uncapped claim --
    # unaffected by the report-line fix, per this module's own contract.
    assert confidence > ACT_THRESHOLD
    assert cleared is False
