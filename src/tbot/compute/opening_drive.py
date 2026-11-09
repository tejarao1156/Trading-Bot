"""The Opening Drive (F23). A lab strategy, and the evidence says so.

From 09:31 Eastern (``opening_drive_first_entry_min``, default 1.0 minutes after
the **official** session open; 16.0 restores the old 09:46) to the window's end
(``opening_drive_end_min``, 09:58 in prod, 15:30 on paper), if TSLA has moved at
least ``opening_drive_move_threshold``
from the official open (+/-0.15% on paper since 13 Oct 2026, +/-0.30% on a prod profile and
before that), buy the nearest expiry inside the days-to-expiry cap in the
direction of the move, once a day, and let the existing exit rules manage it
out. That is the whole strategy. What follows is why it is in the lab. (The 0.30% in the
history below is the number as it stood when each thing was measured.)

**The 09:31 start was asked for, not found.** The operator asked for it five
times between 28 Sep and 3 Oct 2026 and approved it on paper (one contract, all
risk and cost rules unchanged, and a rollback to 16.0 that has to be set in the
service environment or the settings row: a row outranks the code default, so
editing the default alone does not roll back a seeded bot). The research behind it
(``docs/audit/research/open-and-events.md``) is plain that the evidence does not
support it: on eight years of the underlying the drive's rule shows no
measurable difference between start times (09:31 -6.6 bp over a 45-minute hold,
n=1,038; 09:46 +2.2 bp, n=1,628; neither distinguishable from zero), and the
round-trip spread is wider at the open ($5.00 at 09:31 against $3.00 at
09:46 on three recorded mornings). Three recorded mornings favoured the early
clock by $299 over 45 minutes and cannot be told from chance. Nothing below was
re-measured for the earlier start; the paragraphs that say "09:46" describe the
sessions they were measured on.

**What the evidence actually says.** All of it, including the parts that
disagree with building this at all.

* The operator's own research put the hit rate at roughly 60% measured relative
  to entry, with a premium expectancy of **-2% to -6%**. A hit rate above half
  and an expectancy below zero is the signature of an asymmetric loser, not an
  edge: it wins often and small and loses rarely and large. That is a
  hypothesis worth measuring, not a reason to trade.
* An independent review measured opening-range breakout on TSLA **directly**,
  over 60 sessions. The 15-minute opening range gave n=57, a **56.1% hit rate**
  and **t=1.58**, which is not significant at any conventional level. The
  split-half was **+0.744%** in the first half and **-0.002%** in the second, so
  the whole result lives in one half of an already-short sample. Worse, an
  unconditional long from the same entry time returned **+0.231%** over the same
  sessions -- so most of what the breakout appears to capture is drift that was
  available without the breakout condition at all.
* The published ORB literature breaks even at about **2.2 cents a share**
  against a spread of roughly **1 cent**, which is a margin of a little over two
  to one before any option friction is added, and **76% of its reported profit
  comes from a single year**.

**So why does it exist?** One honest reason, and it is not about edge. It fires
on a **clock**. The news path clears its 75% bar on roughly 33% of cycles, so on
most days nothing else happens at all and a two-week run collects nothing. A
strategy that fires on a timer produces graded observations on a schedule, and
observations are the thing this run is short of. Thirty is the sample floor
before any statistic here is a finding, and at one fire a day that is six weeks.

**What TSLA's own intraday profile contributes.** Measured on this symbol: the
opening half hour averages **35.8 bp per five-minute bar** against **11.4 bp at
14:00** -- a **3.1x** ratio -- and carries **15.7% of the day's volume**. That
says the opening range is where the movement and the liquidity are, which is a
reason to look for a signal there. It is emphatically **not** evidence that this
signal works: volatility is what a premium buyer pays for, and paying for it is
the -2% to -6% above.

**Therefore: the lab, not the main desk.** Enforced rather than described.

1. It runs only while ``learning_mode`` is on, only while its own
   confidence clears the threshold the desk is acting at, and never once an
   order from this desk would leave the process for a market. Three gates,
   because there was one and it was not a gate. ``learning_mode``
   is on **permanently** at the operator's request -- config.py says so beside
   ``chart_cap``, where this exact conflation was already paid for once: "the
   cap was lifted whenever learning_mode was on, learning stays on permanently
   at the operator's request, so the ceiling that exists for real money was off
   at exactly the moment real money could move". A flag that is never false
   refuses nothing, and this path had no other refusal: ``_opening_drive_intents``
   built an ``OrderIntent`` directly and compared its confidence to nothing at
   all, in any mode. The venue gate reads whether the desk's broker is on the
   far side of a network rather than any venue's *name*, the same way the halt
   alarm does, so a rename, a paper endpoint or a second adaptor cannot quietly
   switch it off -- and it deliberately does **not** read ``dry_run`` alone,
   because with ``dry_run`` off and the in-process simulator holding the desk
   nothing can reach a market, and a gate that stopped the drive there would
   make ``OpeningDriveLog.record`` unreachable in every configuration the bot
   has: nothing fills in dry run, so the once-a-day record would never be
   written by anything.
2. Its per-contract budget is ``opening_drive_budget_share`` of the desk's. The
   share was one half until 2026-10-01 and is now 100% (operator-approved):
   the drive may spend up to R2's per-position cap and **never more**, because
   the share is capped at 1.0 in code and in the bounds, and R2 still refuses
   any order above 25% of the float. It is a new key because a row in the
   settings table outranks a default; see :data:`BUDGET_SHARE_KEY`.
3. It buys one contract, once a day, and the day is written to disk.
4. It will not buy an expiry the volatility surface calls RICH, and it refuses
   the session rather than dropping to a cheaper tenor that does not exist. On
   this repository's own 2026-09-03 capture that makes the strategy **one-sided
   on a rich front**: with the front expiry skipped an up move still finds a
   call six days out, and a down move finds nothing at all, because every put
   the $125 lab budget can reach on that book is in the front expiry.
   :func:`select_contract` carries the full measurement. Silence on a session
   like that is the gate working, not the strategy breaking.

**Why the state is on disk.** An in-memory flag re-fires after a restart, and
this bot restarted six times in four days -- inside the narrow window this
section's own history describes below, a restart is not a remote
possibility, it is the expected case. The record is
keyed on the Eastern trading date, which is the deterministic natural key, so a
retried cycle cannot write a second row. A file that exists but cannot be parsed
is treated as **already fired**: the bot does not know whether it holds a drive
position, and reading that as "no" costs a duplicate entry while reading it as
"yes" costs one lab observation.

**What a live session actually looked like.** 2026-09-08, 26 cycles from 09:42
to 09:55 ET against the real chain and the real five-minute feed. The official
open was **357.18**. The drive fired on **10 of the 26** cycles, producing one
candidate each, and the risk engine ALLOWED all ten. It was silent before 09:46
and it stopped firing at 09:53 when the stock came back to **357.175** — a move
of **-0.001%** — so the signal is genuinely conditional on the tape rather than
a timer that always trades.

That last part is the number to keep in view: inside one twelve-minute window
the reading went from **+0.33%** to flat. The threshold is 0.30% and TSLA's
opening bars average 35.8 bp, so which side of the line a session falls on is
decided by well under one bar of movement, and the entry price depends on which
minute of the window the bot happened to be alive for. That is a property of the
strategy, not a defect in it, and it is a further reason the position is capped.

**Why the window was not a single instant (audit 2026-11-07 section 3.3: this
section described the window as fixed at "twelve minutes," which stopped being
true once ``opening_drive_end_min`` moved to its current paper default of
360.0 -- the live window today runs from minute 1 to minute 360 of the
session, roughly 09:31-15:30 ET, not twelve minutes).** Measured on a live
start 2026-09-08, when the window genuinely was ``opening_drive_first_entry_min``
16.0 to ``opening_drive_end_min`` 28.0 (09:46-09:58, twelve minutes): the
capability ladder begins at L0_HALTED and needs two consecutive confirmations,
so the first three cycles of any process declare L0 and the engine does not
call the proposer at all. At a 60-second cadence a restart therefore costs the
first two or three minutes of whatever window it lands in. A single-instant
trigger would be lost outright by that -- the reason a window exists at all --
whatever its current width, which is a separate, later decision (DRIVE-TRIGGER
and the widenings since) not revisited here.

**What is deliberately not claimed.** Nothing here predicts profit. The exit is
the existing ``should_exit`` ladder, unchanged, which on this universe closes on
time long before it closes on price -- decay runs 8.61% of premium a day against
a 2.8% round-trip spread, so a day of holding costs three times the entire
bid-ask. If this strategy loses money it will most likely lose it to that, and
the reflection carries ``carried_by="opening_drive"`` precisely so the loss can
be attributed to this path rather than averaged into the others.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import logging
import math
import os
import tempfile
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from tbot.compute.drive_next_best import drive_rich_band
from tbot.compute.indicators import ema, macd, rsi
from tbot.compute.macd_rsi import ADX_PERIOD
from tbot.compute.macd_rsi import adx as _adx
from tbot.compute.regime import MAX_MISSED_BARS, MIN_BARS
from tbot.compute.volatility import FAIR_BAND, Richness, VolReading
from tbot.config import CHART_GATE_MODES, CHART_GATE_RANGES, DEFAULTS, PROD
from tbot.data.bars import BarSeries
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.nasdaq_chain import ASSUMED_DELAY_S as ASSUMED_BOOK_DELAY_S
from tbot.market_calendar import ET, Session, session_for
from tbot.risk.cost_gate import cost_gate, passes_cost_gate
from tbot.risk.exits import (
    SESSION_HOURS,
    ExitRules,
    daily_decay_fraction,
    entry_decay_horizon_hours,
)
from tbot.risk.rules import passes_liquidity

log = logging.getLogger(__name__)

_UNCOUNTABLE = 1 << 30
"""A fire count that will not parse. Large enough to exceed any limit."""


def _recorded_move(value: object) -> float | None:
    """A move as the log holds it, or ``None`` when it will not read as one.

    ``record`` writes a float or ``None``; anything else is a hand edit. A bool
    is refused although ``float(True)`` works, and so is NaN, which compares
    false with everything and would make an unknown move read as a new one.
    """
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _recorded_at(value: object) -> dt.datetime | None:
    """A fire's timestamp as the log holds it, or ``None`` when it will not
    read as a comparable instant.

    Mirrors ``_recorded_move``. ``None`` for anything that is not a string, does
    not parse, or parses naive: a stamp that cannot be shown to be aware cannot
    be shown to be *later* than one that is, and ``record`` below treats "cannot
    be shown to be later" as "does not win" -- the conservative reading in the
    direction that matters here, which is never letting an unreadable row
    silently move the clock forward on the strength of nothing.
    """
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None

__all__ = [
    "ARMS",
    "ARM_COST_GATE",
    "ARM_NONE",
    "ARM_RICH_SKIP",
    "ARM_SPREAD",
    "ASSUMED_BOOK_DELAY_S",
    "CHART_GATE_KEY",
    "CHART_MODES",
    "CHART_MODE_KEY",
    "CHART_REFIRE_GAP_KEY",
    "DIRECTIONAL_KEY",
    "MIN_DTE",
    "MOVE_CHANGE_AGREES_KEY",
    "MOVE_CHANGE_KEY",
    "OPENING_DRIVE_CONFIDENCE",
    "RULE_OF",
    "STAGES",
    "STRATEGY",
    "TREND_ENABLED_KEY",
    "ArmCandidate",
    "ArmPick",
    "ArmResult",
    "ChartInput",
    "ChartVerdict",
    "DriveFilter",
    "DriveFunnel",
    "DriveReading",
    "FunnelStage",
    "OpeningDriveLog",
    "TrendStrengthReading",
    "arm_picks",
    "book_captured_at",
    "book_refusal",
    "chart_agreement",
    "chart_gate_mode",
    "drive_budget",
    "drive_funnel",
    "lab_budget",
    "latest_print",
    "liquidity_shortfall",
    "official_open_price",
    "rank_like_the_drive",
    "read_drive",
    "select_contract",
    "trend_strength_reading",
]

STRATEGY = "opening_drive"
"""Written into every intent's ``meta`` so the learning loop can grade this path
on its own. Averaging it into the news path would make a strategy that never
works indistinguishable from one that always does."""

MIN_DTE = 1
"""Never the same-day expiry, even when it is the nearest one.

R18 refuses a 0DTE purchase outright -- measured at **-4.71% per trade against
other option trades, t=-10.09**, on 2.4 million verified retail round trips --
so a 0DTE proposal is a candidate spent on a contract that cannot pass. TSLA
lists an expiry every session, so "the nearest expiry" is 0DTE most days and
without this floor the strategy would propose all year and never place anything.
"""

_MOVE_EPS = 1e-9
"""Slack on the threshold comparison, so a move of exactly the threshold fires.

The rule is "at least the trigger" (0.30% when this was written), and in binary floating point
``(401.20 - 400.00) / 400.00`` is ``0.0029999999999999714``, not ``0.0030``. A
bare ``>=`` therefore refuses the exact boundary the rule is written to include,
and refuses it for reasons that have nothing to do with the market. The slack is
a ten-millionth of a basis point: orders of magnitude below the cent these
prices are quoted in, and orders of magnitude above the representation error.
"""

OPENING_DRIVE_CONFIDENCE = 0.55
"""What is recorded as the belief behind a drive entry.

Not a forecast, and deliberately not the 56.1% hit rate the review measured:
that figure carries t=1.58 and quoting it as a confidence would dress a
non-result as a measurement. It is the lowest confidence at which this bot acts
at all, and it sits below the operator's 0.75 live threshold so this path
cannot survive a switch to live mode by accident.

**That last sentence was false in both halves until it was enforced.** It was
written when the learning threshold was also 0.55; the threshold has since been
lowered to 0.44 on a measured inconsistency, so this number stopped being "the
threshold" and became a constant beside it. And nothing anywhere compared it to
any threshold in any mode: ``_opening_drive_intents`` wrote it into ``meta``
and returned the intent. A number that is recorded and never read is not a
gate, however carefully its docstring describes one.
:func:`tbot.app._opening_drive_intents` now holds it under the capability
ladder's ceiling and refuses the cycle when the result is under the threshold
the desk is acting at, which is what this paragraph always claimed.
"""


# ----------------------------------------------------------------------- the chart gate
CHART_GATE_KEY = "chart_gate_enabled"
CHART_MODE_KEY = "chart_gate_mode"
CHART_MODES = CHART_GATE_MODES
"""``("off", "record", "veto")``: declared once in :mod:`tbot.config` and read here, by the
settings table and by the environment's check."""
CHART_REFIRE_GAP_KEY = "drive_refire_gap_chart_agrees_min"
MOVE_CHANGE_KEY = "drive_refire_min_move_change"
MOVE_CHANGE_AGREES_KEY = "drive_refire_min_move_change_when_chart_agrees"
TRIGGER_KEY = "opening_drive_move_threshold"
DIRECTIONAL_KEY = "drive_refire_directional"
_RSI_CEILING_KEY = "chart_gate_rsi_ceiling"
_RSI_FLOOR_KEY = "chart_gate_rsi_floor"
_EMA_PERIOD_KEY = "chart_gate_ema_period"
TREND_ENABLED_KEY = "trend_strength_enabled"
"""TREND-STRENGTH (29 Oct 2026): the record-only ADX(14) reading's own switch. Gates no fire and
chooses no direction -- see :func:`trend_strength_reading`."""

CHART_INTERVAL = "5m"
CHART_BAR_S = 300.0
CHART_PASS, CHART_VETO, CHART_UNREADABLE = "pass", "veto", "unreadable"

_RSI_PERIOD = 14
"""MACD(12, 26, 9) is :func:`tbot.compute.indicators.macd`'s own default and RSI(14) its Wilder
smoothing; neither is a key. The three numbers that ARE keys are the ones the brief names as
thresholds (the EMA length and the two RSI limits), at their pre-registered values, and nothing
here was fitted to a trade."""

_REPORTED_CHART_NUMBERS: set[tuple[str, str]] = set()
"""Unusable chart-gate numbers already said once, so a bad key is one line, not one a cycle."""


@dataclass(frozen=True, slots=True)
class ChartInput:
    """What the caller hands :func:`read_drive` to read the chart from.

    ``series`` is the five-minute series of THE SAME SOURCE the drive's move was measured on
    (CLAUDE.md section 2: never mix sources inside one snapshot): the Webull book's five-minute
    aggregate of the very tape the one-minute move came from, or, when the stockanalysis feed
    is the drive's source, that feed's five-minute series. ``None`` is a chart that is not there
    and ``missing`` says why in the feed's own words. ``source`` names the feed.
    """

    series: BarSeries | None
    source: str | None = None
    missing: str | None = None


@dataclass(frozen=True, slots=True)
class ChartVerdict:
    """What the five-minute chart said about a drive's direction, and what it was read from.

    ``state`` is ``pass`` (all three terms agree), ``veto`` (it was read and at least one term
    disagrees; ``failed`` names them) or ``unreadable`` (it could not be read, so nothing is
    known; ``failed`` is empty and ``why`` names the cause). An unreadable chart is never a pass
    and never a neutral value.

    ``mode`` is what the drive was going to DO with it: ``veto`` (a ``veto`` or ``unreadable``
    verdict refuses the fire) or ``record`` (the same verdict is recorded and refuses nothing; the
    sentence says "not enforced"). A verdict is the same words and numbers in both; only whether
    it bound differs, and ``enforced`` says which, so a vetoed fire that went ahead can be graded
    against one that was refused.

    The numbers are the ones the terms were judged on, so a vetoed entry can be graded against
    the recorded option book later and a pass can be audited against the bars: ``bars`` closed
    five-minute bars from ``first_ts`` to ``newest_ts`` (bar OPEN stamps, the repository's
    convention), ``closed_age_s`` the seconds since the newest bar closed, the histogram and the
    one before it, the EMA with its period, the RSI with the limit it was held to, and the newest
    close.
    """

    state: str
    direction: str
    why: str
    source: str | None = None
    interval: str = CHART_INTERVAL
    bars: int = 0
    first_ts: dt.datetime | None = None
    newest_ts: dt.datetime | None = None
    closed_age_s: float | None = None
    close: float | None = None
    macd_hist: float | None = None
    macd_hist_prev: float | None = None
    ema: float | None = None
    ema_period: int | None = None
    rsi: float | None = None
    rsi_limit: float | None = None
    failed: tuple[str, ...] = ()
    mode: str = "veto"

    @property
    def passed(self) -> bool:
        return self.state == CHART_PASS

    @property
    def enforced(self) -> bool:
        """Whether a non-passing verdict refuses the fire (``veto`` mode)."""
        return self.mode == "veto"

    def record(self) -> dict:
        """The verdict as plain JSON values: for the order's meta and the drive's log row."""
        def num(value: float | None) -> float | None:
            return value if isinstance(value, float) and math.isfinite(value) else None

        def when(value: dt.datetime | None) -> str | None:
            return None if value is None else value.astimezone(ET).isoformat()

        return {
            "state": self.state, "direction": self.direction, "interval": self.interval,
            "source": self.source, "bars": self.bars, "first_bar_ts": when(self.first_ts),
            "newest_bar_ts": when(self.newest_ts), "closed_age_s": num(self.closed_age_s),
            "close": num(self.close), "macd_hist": num(self.macd_hist),
            "macd_hist_prev": num(self.macd_hist_prev), "ema": num(self.ema),
            "ema_period": self.ema_period, "rsi": num(self.rsi),
            "rsi_limit": num(self.rsi_limit), "failed": list(self.failed), "why": self.why,
            "mode": self.mode, "enforced": self.enforced,
        }


def chart_gate_mode(config: dict) -> str:
    """What the drive does with the chart, for this configuration: ``off``, ``record`` or ``veto``.

    **The one reader of the two keys, so they can never disagree.** ``chart_gate_enabled`` is the
    master switch and stays what it was at 4453217: only a real ``True`` is on, a string is not a
    switch, and a configuration that names no gate runs none (a hand-built configuration is the
    drive it always was). A profile that is prod, or is not named, is ``off`` here as well as in
    :data:`tbot.config.CHART_GATE_PINNED` -- the drive itself refuses prod before it gets here, and
    this is the second lock on the same door. So a settings row ``chart_gate_enabled`` false still
    switches the gate off, in every mode.

    With the switch on, ``chart_gate_mode`` decides: ``record`` reads the chart, records the
    verdict and refuses nothing; ``veto`` is the gate that refuses a vetoed or unreadable chart;
    ``off`` reads nothing. **A configuration that names the switch and no mode is the gate as it was
    before the mode existed -- ``veto`` --** and so is a value that is not a mode (both doors
    already refuse one; this is the reader's own lock for a hand-built dict): nothing was shown
    about what was meant, so the strictest known reading stands. The shipped paper default,
    ``record``, is a value the configuration carries, never one this function invents.
    """
    if config.get(CHART_GATE_KEY, False) is not True:
        return "off"
    profile = str(config.get("profile", PROD)).strip().lower() or PROD
    if profile == PROD:
        return "off"
    mode = config.get(CHART_MODE_KEY)
    if mode is None:
        return "veto"
    if isinstance(mode, str) and mode in CHART_MODES:
        return mode
    if (CHART_MODE_KEY, repr(mode)) not in _REPORTED_CHART_NUMBERS:
        _REPORTED_CHART_NUMBERS.add((CHART_MODE_KEY, repr(mode)))
        log.error("%s=%r is not one of %s; the chart gate reads it as 'veto', the strictest "
                  "mode, rather than as whichever mode it resembles", CHART_MODE_KEY, mode,
                  list(CHART_MODES))
    return "veto"


def _trigger(config: dict) -> float:
    """The move from the official open that arms the drive (``opening_drive_move_threshold``).

    The configured value, else the SHIPPED default read from :data:`tbot.config.DEFAULTS` -- never
    a literal copy of it. The reader used to say ``config.get(key, 0.0030)`` in four places, and
    a copy of a number is what is left behind when the number moves (DRIVE-TRIGGER, 13 Oct 2026:
    ``test_a_hard_coded_point_three_percent_survived_the_key_change``).
    """
    return float(config.get(TRIGGER_KEY, DEFAULTS[TRIGGER_KEY]))


def _refire_change(config: dict) -> float:
    """The change in the move a re-entry needs (``drive_refire_min_move_change``), declared.

    The configured value, else the SHIPPED default of THAT key. It does not fall back to the
    trigger, as it did until the key was declared: a re-fire's move condition is its own number
    and moves with the trigger only when somebody says so
    (``test_the_refire_rule_moved_with_the_trigger_without_being_declared``).
    """
    return float(config.get(MOVE_CHANGE_KEY, DEFAULTS[MOVE_CHANGE_KEY]))


def _chart_number(config: dict, key: str) -> float:
    """One of the gate's four numbers: the configured value, or the shipped default -- said at
    ERROR once -- when it is not a finite number inside :data:`CHART_GATE_RANGES`.

    Both doors (the environment and a settings row) already refuse these; this is the reader's
    own lock for a configuration built by hand, and it falls back to the pre-registered value
    rather than to whatever the bad one would have meant (a ceiling of 100 ends term (c)).
    """
    low, high = CHART_GATE_RANGES[key]
    default = float(DEFAULTS[key])
    raw = config.get(key, default)
    if (isinstance(raw, bool) or not isinstance(raw, (int, float))
            or not math.isfinite(raw) or not low <= raw <= high):
        if (key, repr(raw)) not in _REPORTED_CHART_NUMBERS:
            _REPORTED_CHART_NUMBERS.add((key, repr(raw)))
            log.error("%s=%r is not a number from %s to %s; the chart gate uses the "
                      "pre-registered %s instead", key, raw, low, high, default)
        return default
    return float(raw)


def chart_agreement(series: BarSeries | None, direction: str, *, now: dt.datetime,
                    config: dict, source: str | None = None,
                    missing: str | None = None, mode: str = "veto") -> ChartVerdict:
    """Whether the five-minute chart agrees with a drive in ``direction``, from CLOSED bars.

    Written for the operator's instruction of 13 Oct 2026 -- "it has to look into the graphs
    ... before it makes trade" -- and held to the rules this repository has paid for:

    * **Closed bars only.** The bar still forming at ``now`` and every bar stamped after it are
      removed before anything is computed (``closed_only``); a signal fires on a bar's close and
      fills on the next. The newest bar read is the last one that had ended.
    * **The chart is the bot's own chart.** Regular session, closed bars, the overnight move
      differenced out (``gap_adjusted``, because both indicators are recursive and one overnight
      jump propagates through every later reading), ``MIN_BARS`` and ``MAX_MISSED_BARS`` taken
      from :mod:`tbot.compute.regime` -- the same constants ``read_regime`` refuses on, so "the
      chart" is one thing. History is the prior sessions the feed holds: at 09:31 the newest
      CLOSED bar is yesterday's 15:55, and that is what the chart shows then.
    * **Unknown is not agreement.** A missing, short, stale, non-numeric (a close at or under
      zero is not a price), mis-ordered or holed chart is ``unreadable``; nothing is estimated
      and no term is skipped. Whether the caller REFUSES on it is the ``mode``: ``veto`` does,
      ``record`` records it and goes ahead, and the sentence says which.

    The terms, for an up move (mirrored for down): (a) the MACD(12,26,9) histogram is above zero
    and not below the previous closed bar's; (b) the last closed close is above its EMA of
    ``chart_gate_ema_period`` bars; (c) RSI(14) is under ``chart_gate_rsi_ceiling``. All three
    must hold.

    Pure: it reads nothing but its arguments and the clock it is given.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    if mode not in ("record", "veto"):
        raise ValueError(f"a chart verdict is read under 'record' or 'veto', not {mode!r}")
    label = f"{CHART_INTERVAL} {source}" if source else CHART_INTERVAL
    enforced = mode == "veto"

    def unreadable(cause: str, **kw) -> ChartVerdict:
        if enforced:
            said = f"chart gate: the {label} chart could not be read ({cause}), so no entry is made"
        else:
            said = (f"chart gate (record only, not enforced): the {label} chart could not be "
                    f"read ({cause}); the drive goes ahead")
        return ChartVerdict(state=CHART_UNREADABLE, direction=direction, source=source,
                            why=said, mode=mode, **kw)

    if direction not in ("up", "down"):
        return unreadable("the drive has no direction to check the chart against")
    if series is None or not getattr(series, "bars", None):
        return unreadable(missing or "no five-minute bars")
    bars = list(series.bars)
    # BEFORE `interval_s()`, which differences the stamps when the label is not `<n>m`: a naive
    # stamp among aware ones raised TypeError out of a function whose contract is to refuse (F1).
    if any(getattr(b.ts, "tzinfo", None) is None for b in bars):
        return unreadable("a bar carries a timestamp with no timezone")
    if series.interval_s() != CHART_BAR_S:
        return unreadable(f"the series is {series.interval!r}, not five-minute bars")
    if any(b.ts <= a.ts for a, b in itertools.pairwise(bars)):
        return unreadable("the bars are not in strictly increasing time order (a duplicate "
                          "or an out-of-order bar)")

    regular = series.regular_session().closed_only(now)
    if not regular.bars:
        return unreadable("no closed five-minute bar yet")
    # A price is above zero: a 0.0 or a -5.0 close is not a number to difference (F2).
    unusable = sum(1 for b in regular.bars if not (math.isfinite(b.close) and b.close > 0))
    if unusable:
        return unreadable(f"{unusable} closed bar(s) carry no usable close")
    newest = regular.bars[-1]
    first = regular.bars[0]
    missed = regular.missed_bars(now)
    if missed > MAX_MISSED_BARS:
        return unreadable(
            f"{missed} five-minute bars have not printed since the newest "
            f"({newest.ts.astimezone(ET):%a %H:%M} ET), past the {MAX_MISSED_BARS} the "
            f"chart allows")
    if len(regular.bars) >= 2:
        prev = regular.bars[-2]
        newest_day = newest.ts.astimezone(ET).date()
        if prev.ts.astimezone(ET).date() == newest_day:
            adjacent = newest.ts - prev.ts == dt.timedelta(seconds=CHART_BAR_S)
        else:
            session = session_for(newest_day)
            adjacent = session is not None and newest.ts == session.open
        if not adjacent:
            return unreadable(
                f"the previous closed bar is missing (the two newest are "
                f"{prev.ts.astimezone(ET):%a %H:%M} then {newest.ts.astimezone(ET):%a %H:%M} "
                f"ET), so a bar-to-bar change cannot be read")
    closes = regular.gap_adjusted().closes()
    if len(closes) < MIN_BARS:
        return unreadable(f"only {len(closes)} closed five-minute bars; the chart needs "
                          f"{MIN_BARS} for MACD and RSI to converge")

    period = round(_chart_number(config, _EMA_PERIOD_KEY))
    ceiling = _chart_number(config, _RSI_CEILING_KEY)
    floor = _chart_number(config, _RSI_FLOOR_KEY)
    hist = macd(closes).histogram
    h1, h0 = hist[-1], hist[-2]
    e = ema(closes, period)[-1]
    r = rsi(closes, _RSI_PERIOD)[-1]
    if any(v is None or not math.isfinite(v) for v in (h1, h0, e, r)):
        return unreadable("an indicator did not come out as a number")
    close = newest.close              # the adjustment is anchored on the newest bar: the real one
    up = direction == "up"
    limit = ceiling if up else floor
    a_ok = (h1 > 0 and h1 >= h0) if up else (h1 < 0 and h1 <= h0)
    b_ok = close > e if up else close < e
    c_ok = r < limit if up else r > limit
    failed = tuple(t for t, ok in (("a", a_ok), ("b", b_ok), ("c", c_ok)) if not ok)

    age = (now - (newest.ts + dt.timedelta(seconds=CHART_BAR_S))).total_seconds()
    if newest.ts.astimezone(ET).date() == now.astimezone(ET).date():
        newest_said = f"{newest.ts.astimezone(ET):%H:%M} closed {age / 60:.1f} min ago"
    else:
        # Before the session's first bar has closed (09:31 to 09:35) the newest closed bar is
        # the previous session's last: said as that, not as "3931 minutes ago".
        newest_said = f"{newest.ts.astimezone(ET):%a %H:%M}, the previous session's last bar"
    read = f"{label}, {len(closes)} closed bars, newest {newest_said}"
    numbers = dict(
        direction=direction, source=source, bars=len(closes), first_ts=first.ts,
        newest_ts=newest.ts, closed_age_s=age, close=close, macd_hist=float(h1),
        macd_hist_prev=float(h0), ema=float(e), ema_period=period, rsi=float(r),
        rsi_limit=limit, failed=failed, mode=mode)
    if not failed:
        side = "above" if up else "below"
        return ChartVerdict(
            state=CHART_PASS,
            why=(f"chart agrees ({read}): MACD histogram {h1:+.3f} (previous {h0:+.3f}), "
                 f"close {close:.2f} {side} its {period}-bar EMA {e:.2f}, "
                 f"RSI {r:.1f} {'under' if up else 'over'} {limit:g}"),
            **numbers)

    said: list[str] = []
    if not a_ok:
        want = "above" if up else "below"
        if (h1 > 0) == up and h1 != 0:
            said.append(f"(a) the MACD histogram {h1:+.3f} has shrunk from {h0:+.3f}: "
                        f"momentum is fading")
        else:
            said.append(f"(a) the MACD histogram is {h1:+.3f} (previous {h0:+.3f}), "
                        f"not {want} zero")
    if not b_ok:
        said.append(f"(b) the last closed close {close:.2f} is "
                    f"{'under' if up else 'over'} its {period}-bar EMA {e:.2f}")
    if not c_ok:
        said.append(f"(c) RSI {r:.1f} is {'at or over' if up else 'at or under'} {limit:g}: "
                    f"the move is exhausted")
    lead = (f"chart gate vetoed this {direction} move" if enforced else
            f"chart gate (record only, not enforced) would have vetoed this {direction} move; "
            f"the drive goes ahead")
    return ChartVerdict(
        state=CHART_VETO, why=f"{lead} ({read}): " + "; ".join(said), **numbers)


# ----------------------------------------------------------------------- trend strength (record only)
@dataclass(frozen=True, slots=True)
class TrendStrengthReading:
    """ADX(14), off the SAME five-minute bars the chart gate just read -- record-only.

    TREND-STRENGTH (29 Oct 2026, docs/audit/research/integration-design-volume-adx-2026-10-29.md):
    the operator's own standing rule (CLAUDE.md section 3) applies here as much as anywhere --
    this reading gates no fire and chooses no direction. It exists only so a future pre-registered
    test can ask whether a flat, range-bound day distinguishes a drive fire worth taking from one
    that is not; nothing live reads this field as of 29 Oct 2026. A prior test (ledger row M1)
    found ADX added nothing to a DIFFERENT, extreme-value-triggered rule, because that rule rarely
    fires on a flat day to begin with; the opening drive fires on a bare percentage move with no
    such built-in overlap, which is why this is recorded rather than assumed either way.
    """

    adx: float
    period: int
    bars: int
    newest_ts: dt.datetime

    def describe(self) -> str:
        return f"ADX({self.period})={self.adx:.1f} off {self.bars} closed five-minute bars"


def trend_strength_reading(series: BarSeries | None, *, now: dt.datetime,
                           config: dict) -> TrendStrengthReading | None:
    """ADX(14) off the closed, regular-session five-minute bars, or ``None`` when it cannot be
    read -- never a number invented to fill a gap.

    Deliberately mirrors :func:`chart_agreement`'s own validation (closed bars, regular session,
    not past :data:`MAX_MISSED_BARS`), so the two readings describe the same window -- but reads
    RAW high/low/close, never :func:`BarSeries.gap_adjusted`'s adjusted closes: Wilder's ADX is a
    true-range (high-low) construction, and gap adjustment exists for MACD/RSI's recursive price
    LEVELS, which this is not. ``None`` when :data:`TREND_ENABLED_KEY` is off, the series is
    missing, too short for ``2 * ADX_PERIOD`` bars, stale, holed, out of order, carries a naive
    timestamp, or any bar's high/low/close is not a finite, sane number -- the same "unknown is
    not zero" discipline every other reading in this module holds to.

    Raises ``ValueError`` on a naive ``now``, matching :func:`chart_agreement`'s own contract:
    both are called from :func:`read_drive`, which has already refused a naive clock before
    either is reached, so this is a programmer-error guard, not a data-missing case.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    if config.get(TREND_ENABLED_KEY, True) is not True:
        return None
    if series is None or not getattr(series, "bars", None):
        return None
    bars = list(series.bars)
    if any(getattr(b.ts, "tzinfo", None) is None for b in bars):
        return None
    if series.interval_s() != CHART_BAR_S:
        return None
    if any(b.ts <= a.ts for a, b in itertools.pairwise(bars)):
        return None
    regular = series.regular_session().closed_only(now)
    if not regular.bars:
        return None
    missed = regular.missed_bars(now)
    if missed > MAX_MISSED_BARS:
        return None
    usable = regular.bars
    if len(usable) < 2 * ADX_PERIOD:
        return None
    if any(not (math.isfinite(b.high) and math.isfinite(b.low) and math.isfinite(b.close))
           or b.high < b.low or b.close <= 0 for b in usable):
        return None
    highs = [b.high for b in usable]
    lows = [b.low for b in usable]
    closes = [b.close for b in usable]
    values = _adx(highs, lows, closes, ADX_PERIOD)
    latest = values[-1] if values else None
    if latest is None or not math.isfinite(latest):
        return None
    return TrendStrengthReading(adx=float(latest), period=ADX_PERIOD, bars=len(usable),
                                newest_ts=usable[-1].ts)


@dataclass(frozen=True, slots=True)
class DriveReading:
    """What the clock and the tape said this cycle, and why it did or did not fire."""

    at: dt.datetime
    fires: bool
    in_window: bool
    direction: str                  # "up" | "down" | "none"
    move: float | None              # fraction of the official open; None when unknown
    session_open: float | None
    last: float | None
    why: str
    bar_age_s: float | None = None
    """Age of the bar the move was measured against, in seconds.

    Carried rather than only enforced. A bound answers "was this fresh enough";
    the operator's question is "how fresh was it". A drive that fires every day
    on an eleven-minute-old print is working differently from one that fires on
    a three-minute-old print, and a pass/fail threshold hides that completely.
    """
    chart: ChartVerdict | None = None
    """What the five-minute chart said about this move (CHART-GATE), or ``None`` when the gate
    was off or the move did not clear the threshold so the chart was never asked. Carried on the
    reading so ``state.opening_drive`` and the order's meta hold the numbers, not only the words
    in ``why``."""
    trend: TrendStrengthReading | None = None
    """ADX(14) off the same five-minute bars (TREND-STRENGTH, record-only, 29 Oct 2026), or
    ``None`` under the same conditions ``chart`` is -- computed alongside it, from the same
    series, and read by nothing live. See :func:`trend_strength_reading`."""

    def describe(self) -> str:
        if self.move is None:
            return f"opening drive: {self.why}"
        return f"opening drive {self.move:+.2%} from the open: {self.why}"


@dataclass
class OpeningDriveLog:
    """One row per trading date, on disk, so a restart cannot re-fire the day.

    Written atomically through a temporary file and a rename, the same way the
    checkpoint and the trial registry are: a half-written record looks valid and
    is not, and this one gates a position.

    The whole history is kept rather than only today. It is one small object a
    session -- about 36 KB a year -- and it is the only record of what the lab
    did on days the bot was later restarted.
    """

    path: Path | None = None
    days: dict[str, dict] = field(default_factory=dict)
    readable: bool = True
    """False when the file exists and could not be parsed.

    Distinct from an absent file, which is a fresh install and genuinely means
    nothing has fired. ``fired_on`` refuses on the damaged case and permits on
    the absent one, which is the conservative reading in both directions.
    """

    def __post_init__(self) -> None:
        if self.path is not None:
            self.load()

    @staticmethod
    def _key(day: dt.date) -> str:
        return day.isoformat()

    def fires_on(self, day: dt.date) -> int:
        """How many times the drive has already fired on ``day``.

        A row written before the count existed has no ``fires`` field and means
        one: the file is the durable record of a strategy that fired once a day
        by construction, so an absent count is not zero.
        """
        key = self._key(day)
        if key not in self.days:
            return 0
        row = self.days[key]
        if not isinstance(row, dict):
            # A hand-edited row that is not a record at all -- a string, a list,
            # a null. ``load`` checks the file, not the rows, so this is where it
            # is met. Spent, for the same reason as an unparseable count.
            log.error("opening-drive log for %s is not a record (%s); counted "
                      "as spent", day, type(row).__name__)
            return _UNCOUNTABLE
        try:
            return max(1, int(row.get("fires", 1)))
        except (TypeError, ValueError):
            # A hand-edited count that will not parse. Read as spent rather than
            # as free, so a damaged row cannot hand out unlimited entries.
            log.error("opening-drive log for %s has an unreadable fire count "
                      "(%r); counted as spent", day, row.get("fires"))
            return _UNCOUNTABLE

    def fired_on(self, day: dt.date) -> bool:
        if not self.readable:
            return True
        return self._key(day) in self.days

    def last_fire(self, day: dt.date) -> dict | None:
        """The most recent fire on ``day``, or ``None``. Read-only."""
        return self.days.get(self._key(day))

    def blocked(self, day: dt.date, *, limit: int = 1,
                move: float | None = None, now: dt.datetime | None = None,
                min_gap_min: float = 0.0,
                min_move_change: float = 0.0,
                directional: bool = False) -> str | None:
        """Why the drive may not fire again today, or ``None`` if it may.

        ``directional`` (``drive_refire_directional``, paper only; CHART-GATE) makes the move
        condition one-sided on the side the last fire was taken: a re-entry on the same side
        of the open is a new signal only if the move has EXTENDED away from the open by
        ``min_move_change`` since that fire. A move that has faded toward the open is momentum
        draining, not a new bullish (or bearish) signal -- 13 Oct 2026, the first call fired at
        +1.04%, the move faded to +0.64%, ``abs(0.64 - 1.04)`` cleared 0.30% and a second call
        was bought into a falling stock. A move on the OTHER side of the open is a reversal and
        stays a new signal on the symmetric test. Off (the default here, and on prod), the
        condition is the symmetric one it always was.

        ``limit`` is ``opening_drive_max_fires_per_day``: one in prod, which is
        the strategy as designed and measured, and twenty on paper, where the
        product is observations. Defaulted to one so a caller that forgets to
        pass it gets the strict reading rather than the loose one.
        """
        if not self.readable:
            return (f"the opening-drive log at {self.path} is unreadable, so "
                    "whether today already fired is unknown")
        key = self._key(day)
        if key not in self.days:
            return None
        row = self.days[key]
        if not isinstance(row, dict):
            # Refused, and scoped to this date. Rejecting the whole file in
            # ``load`` instead would mark the log unreadable, and one damaged
            # historical row would then refuse every date from here on.
            return (f"the opening-drive log row for {day} is not a record "
                    f"({type(row).__name__}), so whether today already fired "
                    "is unknown")
        fires = self.fires_on(day)
        if fires >= max(1, int(limit)):
            return (f"already fired {fires}x today, the limit for this profile "
                    f"(last at {row.get('at', '?')}: {row.get('direction', '?')} "
                    f"{row.get('occ_symbol', '?')})")

        # Under the limit, so a re-fire is permitted -- but only on a signal
        # that is genuinely NEW. Firing again on the same reading is not a
        # second observation, it is the first one in double size.
        #
        # This was learned the expensive way on 2026-09-15. Fourteen ledger
        # refusals reading "already fired today" were taken for fourteen lost
        # entries and the cap was raised to 20 on that basis. Their timestamps
        # said otherwise: consecutive one-minute cycles after a SINGLE fire,
        # running out the window. `read_drive` re-evaluates every cycle and the
        # move from the open still qualifies a minute later, because it is the
        # same move. The change was reverted the same day.
        #
        # Two conditions make a re-fire a new signal rather than a re-read:
        #
        #   TIME   at least `min_gap_min` since the last fire. Defaulted by the
        #          caller to the exit ladder's own hold, so the previous
        #          position has closed and its outcome is a separate fact.
        #   MOVE   the move from the open has changed by at least
        #          `min_move_change` since the fire that was recorded. That
        #          covers both continuation (it extended) and reversal (it went
        #          the other way) -- each of which is new information -- while
        #          excluding "the same move, later".
        #
        # Both must hold. Either alone lets the same reading through: a long
        # enough wait on an unchanged move is still the same move.
        at_raw = row.get("at")
        if now is not None and min_gap_min > 0 and at_raw:
            try:
                since = (now - dt.datetime.fromisoformat(at_raw)).total_seconds() / 60.0
            except (TypeError, ValueError):
                # An unreadable stamp cannot be shown to be old enough.
                # Refused rather than permitted: unknown is not the favourable
                # value, and a hand-edited log must not hand out entries.
                return (f"the last fire's timestamp ({at_raw!r}) will not parse, "
                        f"so it cannot be shown that {min_gap_min:.0f}m have passed")
            if since < min_gap_min:
                return (f"fired {since:.0f}m ago and a re-entry needs "
                        f"{min_gap_min:.0f}m, so the previous position has not "
                        f"had its hold")

        if min_move_change > 0:
            prior = row.get("move")
            if move is None or prior is None:
                return ("cannot tell whether this is a new move or the one "
                        "already traded, so it is treated as the same one")
            prior_move = _recorded_move(prior)
            if prior_move is None:
                # Raised ValueError into the proposer before, and a NaN here
                # PERMITTED the re-fire. Unknown is not the favourable value.
                return (f"the last fire's recorded move ({prior!r}) will not "
                        "parse, so it cannot be shown this is a new signal")
            if directional and move * prior_move > 0:
                # Same side of the open as the fire on record. Positive `gained` is distance
                # travelled AWAY from the open since then, in either direction of trade.
                gained = (move - prior_move) if prior_move > 0 else (prior_move - move)
                if gained + _MOVE_EPS < min_move_change:
                    if gained < 0:
                        return (f"the move has faded to {move:+.2%} from {prior_move:+.2%} "
                                f"when it fired -- momentum draining toward the open, not "
                                f"a new signal (it must extend {min_move_change:.2%} beyond "
                                f"{prior_move:+.2%})")
                    return (f"the move is {move:+.2%} against {prior_move:+.2%} when it "
                            f"fired -- extended by only {gained:.2%}, short of the "
                            f"{min_move_change:.2%} a new signal needs")
            elif abs(move - prior_move) < min_move_change:
                return (f"the move is {move:+.2%} against {prior_move:+.2%} "
                        f"when it fired -- the same signal, not a new one "
                        f"({min_move_change:.2%} of change is needed)")
        return None

    def record(self, day: dt.date, *, occ_symbol: str, direction: str,
               move: float | None, at: dt.datetime,
               chart: dict | None = None) -> bool:
        """Mark the day as fired. Idempotent on the trading date.

        ``chart`` (CHART-GATE) is the five-minute chart's verdict for THIS fire, as
        :meth:`ChartVerdict.record` writes it. It travels with ``at`` and ``move``: the row is
        one a day and keeps the latest fire's, so a fill discovered late and dated earlier does
        not overwrite a later fire's chart. ``None`` -- the gate off -- writes the row exactly
        as it always was.

        Called after a submission succeeds rather than when a proposal is made.
        A risk rejection is not a fire: burning the day on one would let a
        transient rejection -- a single stale quote, one cycle over the friction
        budget -- silently retire the strategy, which is this repository's
        recurring failure in a new shape.

        The residual gap is stated rather than hidden: a crash between the
        submission and this write leaves the day unrecorded, and the next
        process would be free to fire again. Closing it would require the write
        to precede the order, which trades a rare duplicate for a common
        silent no-trade.

        **Never moves ``at``/``move`` backward.** ``app._note_opening_drive``
        calls this from the identical hook for a submitted fill AND a
        reconcile-discovered one, and a discovered fill's ``at`` is the order's
        own decision time -- which can be well before a LATER, real entry that
        already wrote today's row, when the discovered order is one this
        process lost track of and only just found filled. Overwriting
        unconditionally used to rewind the row to that earlier instant, and
        ``blocked``'s TIME gate measures ``now - row["at"]``: a candidate 25
        minutes after the real entry then read as 32 minutes after the
        backdated one and cleared a 30-minute gate it should have failed
        (live 2026-09-25, order ``44e02fd4...``). So: keep whichever fire is
        chronologically latest by comparing the incoming ``at`` against the row
        already on file, and count the call as a fire either way -- a fill
        discovered late still happened, it just does not get to say it happened
        more recently than it did.
        """
        key = self._key(day)
        row = self.days.get(key)
        prior = row if isinstance(row, dict) else None
        prior_at = _recorded_at(prior.get("at")) if prior is not None else None
        supersedes = (prior is None or prior_at is None
                     or at.tzinfo is None or prior_at < at)
        fields = ({
            "occ_symbol": occ_symbol,
            "direction": direction,
            "move": move,
            "at": at.astimezone(ET).isoformat(),
            **({"chart": chart} if chart is not None else {}),
        } if supersedes else prior)
        # Not idempotent on the date any more -- the date is no longer the
        # whole key, the count is. `record` is called once per *submission*
        # that filled, and on paper a session may hold several; the caller's
        # `blocked(day, limit=...)` is what stops the count running away.
        self.days[key] = {
            **fields,
            # Membership, not truthiness: a hand-edited null row is a row, and
            # reading it as absent would reset a spent count to one.
            "fires": (self.fires_on(day) + 1) if key in self.days else 1,
        }
        self.save()
        return True

    # ------------------------------------------------------------- durability
    def load(self) -> bool:
        if self.path is None or not Path(self.path).exists():
            self.readable = True
            return False
        try:
            loaded = json.loads(Path(self.path).read_text())
            if not isinstance(loaded, dict):
                raise ValueError("the opening-drive log is not an object")
            self.days = loaded
            self.readable = True
            return True
        except (OSError, ValueError) as exc:
            # Never quietly start fresh. An empty log claims nothing fired
            # today, which is exactly the claim that produces a second entry.
            log.error("opening-drive log unreadable; the drive is held off "
                      "for the day rather than risking a duplicate: %s", exc)
            self.days = {}
            self.readable = False
            return False

    def save(self) -> bool:
        if self.path is None:
            return False
        path = Path(self.path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
            with os.fdopen(fd, "w") as fh:
                json.dump(self.days, fh, indent=1, default=str, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
            return True
        except OSError as exc:
            log.error("could not persist the opening-drive log; a restart "
                      "before the next write could re-fire the day: %s", exc)
            return False


BUDGET_SHARE_KEY = "opening_drive_budget_share"
"""The config key for the drive's share of the desk's per-contract cap.

A NEW key, not the old ``opening_drive_max_cost_fraction``. A row in the
settings table outranks a default in ``config.py`` ("a row seeded from an old
default is never revisited", ``storage/config_sync.py``), and the live table
holds ``opening_drive_max_cost_fraction = 0.5``. Changing that default to 1.0
changed nothing on the running bot; a key with no stale row takes its default
at the next start. The old key is retired (no longer in ``DEFAULTS``), so its
row is refused with a complaint and nothing reads it.
"""

DEFAULT_BUDGET_SHARE = 1.0
"""What a config that does not carry the key reads as: the shipped default."""


def _budget_share(config: dict) -> float:
    """The drive's share of the desk's cap, never above 1.0.

    **Capped at 1.0 here as well as in the bounds.** The settings-row bound
    refuses a row above 1.0, but the environment is allowed more than a row
    (`config._refuse_meaningless`), and a share above 1.0 would be a drive
    budget above R2's per-position cap: orders the risk engine can only refuse.
    ``min(1.0, share)`` keeps a negative share as written (it refuses every
    contract, the tightest reading) and turns a NaN into 1.0, which is the
    desk's own cap and no looser than it.
    """
    return min(1.0, float(config.get(BUDGET_SHARE_KEY, DEFAULT_BUDGET_SHARE)))


def _sizing_capital(config: dict, float_in_force: float | None) -> float:
    """The capital the drive's declared desk cap is taken of: the larger of the configured
    ``capital`` and the float in force.

    **Never lower than the configured capital**, and a float that is not a finite positive number
    is no float: a drawn-down book is the live cap's business (``affordable_cap``, R2's own number,
    which :func:`drive_budget` takes the smaller of), not a second, lower declared budget. FRIDAY-
    MODE item 4 (19 Oct 2026): the drive and MACD/RSI sized from the CONFIGURED capital, so a
    deposit that put R2's cap at $1,500 left their budget at 0.40 x $1,000 = $400
    (``test_a_deposit_raised_r2s_cap_and_left_the_drives_budget_at_the_declared_float``).
    """
    capital = float(config["capital"])
    if (float_in_force is not None and not isinstance(float_in_force, bool)
            and isinstance(float_in_force, (int, float)) and math.isfinite(float_in_force)
            and float_in_force > capital):
        return float(float_in_force)
    return capital


def lab_budget(config: dict, float_in_force: float | None = None) -> float:
    """The most the drive may spend on one contract.

    ``float_in_force`` is the mandate the book is running on (``Portfolio.float_amount``: the
    configured capital plus the capital ledger's events). Given, the declared desk cap is taken of
    the larger of it and ``capital`` (:func:`_sizing_capital`); ``None`` is the declared capital
    alone, byte for byte what this returned before the argument existed. The live call sites pass it
    (FRIDAY-MODE item 4); research tools that replay a recorded day do not, on purpose.

    ``opening_drive_budget_share`` of the desk's per-contract cap: **100% by
    default** (operator-approved 2026-09-30), so $250 on the declared $1,000
    float, which is exactly R2's cap and no more. It used to be half, and on a
    $764.44 float that was $95.55, a budget at which the drive found no put all
    of a Wednesday (0-2 contracts pass its other filters; at $191.11, 8-10
    do). The desk cap itself is the tighter of the 25% per-position rule and
    the operator's dollar limit, so both stay binding: **no risk limit is
    loosened.** R2 still refuses any order above 25% of the float, and
    :func:`_budget_share` never lets the share exceed 1.0.
    """
    desk = min(_sizing_capital(config, float_in_force) * float(config["max_position_fraction"]),
               float(config.get("max_cost_per_contract", 1e9)))
    return desk * _budget_share(config)


def drive_budget(config: dict, live_cap: float | None = None,
                 float_in_force: float | None = None) -> float:
    """The drive's budget against what THIS account can pay: the same share.

    ``live_cap`` is the desk's per-contract cap measured on live float equity
    (``affordable_cap``, the number R2 sizes off). The drive takes
    ``opening_drive_budget_share`` of it, exactly as :func:`lab_budget` takes
    that share of the declared desk cap, and the tighter of the two wins.
    At the default share of 1.0 that is ``min(lab_budget, affordable_cap)``:
    $250 at the declared float, $191.11 at a $764.44 float -- R2's own cap in
    both cases, never above it.

    **The share applies to both, so a share below 1.0 still means a lab path
    smaller than the desk in a drawdown.** The first composition was
    ``min(lab_budget, affordable_cap)`` with a half-size ``lab_budget``, and on
    a $400 float that is ``min($125, $100)`` -- the desk's WHOLE live cap, handed
    to the path precisely when the account is drawn down. Share-consistent, a
    0.5 share gives $50 on that float. The mechanism is unchanged; only the
    shipped share moved.

    ``lab_budget`` is the first argument to ``min`` so a NaN ``live_cap`` falls
    back to it: ``min`` keeps its first argument unless a later one is strictly
    less, and nothing is strictly less than NaN. At the declared float the two
    agree and this is ``lab_budget`` exactly.
    """
    lab = lab_budget(config, float_in_force)
    if live_cap is None:
        return lab
    return min(lab, float(live_cap) * _budget_share(config))


def official_open_price(series: BarSeries | None,
                        session: Session | None) -> float | None:
    """The open of the bar stamped exactly at the session open.

    That is the **first print of the 09:30 bar's interval**, not the vendor's
    published daily open: on the four sessions where both are known they differ
    by $0.11 to $0.69 against a trigger of about $1.10, with no stable sign
    (``docs/open-basis.md``). The vendor's open is recorded beside it on every
    drive read (``open_basis:`` in the log) and does not decide anything yet.

    Exactly, not approximately. A bar's timestamp is its **open** by vendor
    convention, so this is the first print of that bar. Falling
    back to the earliest bar available would silently measure from 09:35 or
    later on any morning the feed missed a bar, and on TSLA that is not a
    rounding error: the opening half hour averages 35.8 bp per five-minute bar,
    3.1x the 11.4 bp at 14:00, so one missing bar can be most of the threshold.

    ``None`` when the bar is absent. Unknown is not zero.
    """
    if series is None or session is None:
        return None
    for bar in series.bars:
        if bar.ts.astimezone(ET) == session.open.astimezone(ET):
            return bar.open
    return None


def _bar_noun(series: BarSeries, source: str | None) -> str:
    """``"bar"``, or ``"webull 1m bar"`` when the feed is named."""
    if not source:
        return "bar"
    label = (series.interval or "").strip()
    return f"{source} {label} bar" if label else f"{source} bar"


def latest_print(series: BarSeries | None, session: Session, now: dt.datetime, *,
                 max_age_s: float, final_only: bool = False,
                 source: str | None = None
                 ) -> tuple[float | None, float | None, str]:
    """The newest close from **this** session as ``(price, age_s, why)``.

    Three ways this goes wrong and all three are guarded. A cached series left
    over from the previous session still has bars, and reading its last close
    would measure yesterday's drive against today's open. A series that stopped
    updating gives a price the market has already left. And a bar stamped
    **after** the decision clock is a price the decision cannot know yet:
    selecting it makes the move a measurement of the future, which is the same
    defect as a same-bar fill and the most common way a result is invented.

    ``max_age_s`` is measured against the bar's own timestamp rather than the
    fetch time, because the bar timestamp is what says when the price was true.
    The age is returned even when it passes, so the reading can carry how fresh
    the print actually was rather than only that it cleared a bound.

    The bound itself is measured, not argued, and the argued version was wrong:
    sampled every 20 seconds through 09:48-09:54 ET on 2026-09-08, the newest
    bar's age at fetch ran 2.95 to 7.61 minutes -- the vendor publishes the bar
    still forming and rolls to the next stamp about 2.9 minutes after it -- and
    the loop's reader caches for a further 180 seconds, so a cycle can see
    10.61 minutes. See ``opening_drive_max_bar_age_s`` in config.

    **The bound is in bars as well as seconds (WB-C).** That measurement is of a
    five-minute series, and 780 s is about two and a half of its bars. Applied
    unchanged to a one-minute series it would accept a print thirteen bars old,
    so the bound actually used is ``min(max_age_s, 3 x the series' bar width)``:
    180 s on one-minute bars, and on five-minute bars 900 s, which is above
    every value the setting is allowed to take (60-900), so that path is
    unchanged to the byte. A series whose width cannot be established is not
    clamped: guessing a width would be inventing a bound.

    ``final_only`` drops a bar that has not finished forming (``ts + width >
    now``). The stockanalysis feed publishes its five-minute bar while it is
    still forming, so today's drive prices its move off a close that bar has
    not finished making -- a same-bar fill in another costume. The default
    (``False``) leaves that path exactly as it was; the Webull book already
    serves only final bars and passes ``True`` as a third guard. When the width
    is unknown the answer is "no print", never the newest close: which bar has
    closed cannot be told without it.

    ``source`` only names the feed in the wording, so a reading can be traced.
    """
    if series is None or not series.bars:
        return None, None, "no intraday bars"
    today = session.open.astimezone(ET).date()
    bars = [b for b in series.bars
            if b.is_regular_session and b.ts.astimezone(ET).date() == today]
    if not bars:
        return None, None, "no bars from this session"
    width = series.interval_s()
    if width is not None and width > 0:
        max_age_s = min(max_age_s, 3.0 * width)
    if final_only:
        if width is None or width <= 0:
            return None, None, ("the bar interval is unknown, so it cannot be "
                                "told which bar has closed")
        bars = [b for b in bars if b.ts + dt.timedelta(seconds=width) <= now]
        if not bars:
            return None, None, "no closed bar from this session yet"
    # A bar's timestamp is its open, so in ordinary operation every published
    # bar has already begun and this filter removes nothing. It matters when the
    # series and the clock disagree -- a replay, or a vendor stamp ahead of this
    # machine, which this repository has already measured at 26 seconds on
    # another feed. Found live on 2026-09-08: replaying 09:46 against a series
    # fetched at 10:00 produced an age of *minus nine minutes*, sailed past the
    # freshness bound because a negative number is under any limit, and reported
    # +0.79% when the price at 09:46 had been +0.33%.
    visible = [b for b in bars if b.ts <= now]
    if not visible:
        return None, None, ("every bar from this session is stamped after the "
                            "decision time")
    newest = max(visible, key=lambda b: b.ts)
    age = (now - newest.ts).total_seconds()
    if age > max_age_s:
        return None, age, (f"the newest {_bar_noun(series, source)} is "
                           f"{age / 60:.1f} minutes old, past "
                           f"the {max_age_s / 60:.0f}-minute limit")
    return newest.close, age, ""


def read_drive(*, now: dt.datetime, series: BarSeries | None, config: dict,
               drive_log: OpeningDriveLog | None = None,
               venue_is_remote: bool | None = None,
               final_only: bool = False,
               source: str | None = None,
               chart: ChartInput | None = None) -> DriveReading:
    """Whether the opening drive fires this cycle, and why not when it does not.

    A ladder of gates rather than a blended score, checked cheapest and most
    often decisive first, so the reason returned is always the binding one. The
    caller logs that reason while the window is open, which is how a strategy
    that silently stops firing becomes visible.

    ``venue_is_remote`` is the money half of the mode gate: ``True`` when the
    desk's broker is on the far side of a network, ``False`` when the venue is
    this process, and ``None`` when this cycle has no reading of it at all.
    It is ``DashboardState.venue_status.remote``, which
    :func:`tbot.app.Service._venue_status` writes every cycle before the tick
    from whether the adapter has a ``health()`` -- not from the venue's name,
    "so a rename, a second venue or a paper endpoint must not be able to switch
    the alarm off by accident". The default is the refusing one: a caller that
    submits orders and says nothing about where they go has not shown that they
    stay inside this process, and unknown is not zero.

    Why this rather than ``dry_run`` alone, which is the flag ``chart_cap`` was
    moved onto. ``dry_run`` answers "does the engine submit at all", and the
    desk runs with it **off** against the in-process simulator today -- that is
    the configuration the whole two-week learning record is being collected in,
    and the drive is the only strategy that has produced a fill in it. Refusing
    there would not make the bot safer by a cent, because the simulator is this
    process and its money is invented (the same sentence app.py already uses to
    justify the Strategy Lab's own uncapped chart), and it would retire
    ``OpeningDriveLog`` entirely: the day is recorded on a fill, nothing fills
    in dry run, so with the drive refused whenever anything *can* fill, nothing
    would ever write the file that exists to stop a restart re-firing the day.
    The pair -- orders are being submitted **and** they leave this process --
    is the condition that actually means money, and it is the one asked here.

    ``final_only`` and ``source`` are the Webull bar book's (WB-C). Off and
    unnamed they change nothing: the drive reads the series it is given, forming
    bar included, exactly as before. See :func:`latest_print`. ``source`` is
    carried into ``why`` -- "on a webull 1m bar 1.5 minutes old" -- so a reading
    says which feed it was priced from.

    ``chart`` (CHART-GATE, 13 Oct 2026) is the five-minute series the chart is read from,
    of the same source as the move. It is read when :func:`chart_gate_mode` is not ``off``: once
    the move has cleared the threshold, :func:`chart_agreement` is asked whether the chart
    agrees with the move's direction, and the verdict is recorded on the reading.

    * ``veto``: the drive fires only when it does. A veto or an unreadable chart is a refusal
      whose ``why`` says which term failed, or what could not be read, with the numbers -- it can
      never turn a refusal into a fire. Omitted with the gate on is an unreadable chart (the
      caller said nothing, and unknown is not agreement).
    * ``record`` (the paper default since 14 Oct 2026): the verdict is the same and is recorded
      the same, and it NEVER turns a fire into a refusal -- not a veto, not an unreadable chart.
      The ``why`` says "not enforced".
    * ``off``: this argument is not looked at and the function is what it was.

    The ONE thing the gate adds besides the veto is the re-entry speed-up: after a fire the drive
    waits ``drive_refire_gap_chart_agrees_min`` (10) instead of ``drive_refire_min_gap_min`` and
    a ``drive_refire_min_move_change_when_chart_agrees`` change -- only when the chart was read
    and AGREES with this move, in ``veto`` and ``record`` alike, and NEVER longer than the base
    gap or the standing change (the smaller of the two is taken). A chart that does not agree
    leaves the standing numbers; the speed-up is never a refusal. The base gap is 30 on a prod
    profile and 1.0 on paper since 13 Oct 2026 (DRIVE-TRIGGER), where the chart-agrees number is
    moot and the re-entry is bounded by the move change instead. The move-change condition and
    the daily cap are the ones they were.
    """
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    local = now.astimezone(ET)

    def no(why: str, *, in_window: bool = False, move: float | None = None,
           session_open: float | None = None, last: float | None = None,
           bar_age_s: float | None = None,
           verdict: ChartVerdict | None = None,
           trend: TrendStrengthReading | None = None) -> DriveReading:
        return DriveReading(at=local, fires=False, in_window=in_window,
                            direction="none", move=move,
                            session_open=session_open, last=last, why=why,
                            bar_age_s=bar_age_s, chart=verdict, trend=trend)

    # Read off `config`, which `load_config`/`enforce_profile` set from the
    # environment on every construction -- never passed in, so no caller can
    # hand the drive a friendlier profile than the one the bot is running.
    profile = str(config.get("profile", PROD)).strip().lower() or PROD
    if not bool(config.get("opening_drive_enabled", True)):
        return no("switched off in configuration")
    if not bool(config.get("learning_mode", True)):
        # Kept, and no longer alone. This strategy has no measured edge to put
        # against a 0.75 live threshold -- but this flag has been true on every
        # cycle this bot has ever run, so on its own it refused nothing.
        return no("live mode: the opening drive is a lab strategy and does not "
                  "run on the main desk")
    # **Whose money, not which network.** This asked `venue_is_remote`, and the
    # docstring above says what it was really protecting: "the ceiling that
    # exists for real money was off at exactly the moment real money could
    # move". Remoteness was a proxy for real money, chosen because it could not
    # be switched off by renaming an endpoint. Measured 2026-09-16, the proxy is
    # wrong in BOTH directions:
    #
    #   too strict  Webull's account is a SANDBOX on the far side of a network.
    #               Paper money, remote, and therefore barred -- so the strategy
    #               that has produced every decision this bot has ever made
    #               could not place a single one, and the learning loop sat at
    #               5 observations with nothing arriving. Zero trades on
    #               2026-09-16 for exactly this reason.
    #   too loose   real money reached through an IN-PROCESS adapter reads
    #               `remote=False`, and the drive would have fired straight into
    #               it. The proxy protects the wrong case.
    #
    # `active_profile` answers the real question and cannot be renamed around
    # either: it returns `prod` whenever credentials for any venue in
    # `REAL_MONEY_VENUES` are present, whatever `TBOT_PROFILE` says, and an
    # unparseable profile also reads `prod`. So the drive is barred exactly when
    # the operator's own money could move, and runs when it cannot -- which is
    # the sentence the docstring was always trying to write.
    #
    # `venue_is_remote` is still read, one line down, as a backstop for the case
    # this cannot see: orders leaving the process on a paper profile with no
    # recognised credentials at all.
    if profile == PROD:
        return no("prod: the opening drive is a lab strategy with a measured "
                  "premium expectancy of -2% to -6% and does not run where the "
                  "operator's own money can move")
    if not bool(config.get("dry_run", True)) and venue_is_remote is None:
        return no("dry run is off and this cycle has no reading of where the "
                  "desk's orders go, so it cannot be shown whose money is at "
                  "risk")

    session = session_for(local.date())
    if session is None:
        return no("the market is closed today")

    # From the NEW key. The old `opening_drive_start_min` is retired: the
    # settings table holds a row of 16.0 for it, a row outranks a default, and
    # reading it here would have kept the drive at 09:46 on the running bot
    # whatever this file said. See the comment on the key in `config.py`.
    start = session.open + dt.timedelta(
        minutes=float(config.get("opening_drive_first_entry_min", 1.0)))
    end = session.open + dt.timedelta(
        minutes=float(config.get("opening_drive_end_min", 28.0)))
    # Half-open, matching Session.contains: a reading stamped exactly at the end
    # is outside the window, so the boundary belongs to one side only.
    if not (start <= local < end):
        return no(f"outside the {start:%H:%M}-{end:%H:%M} ET window")

    # Named ``drive_log`` rather than ``log`` because this module already binds
    # ``log`` to its logger, and a parameter that shadows it would make the next
    # ``log.error`` here an AttributeError on a dataclass.
    open_px = official_open_price(series, session)
    if open_px is None or open_px <= 0:
        return no("no bar stamped at the official open, so there is no open to "
                  "measure from", in_window=True)

    last, bar_age, why = latest_print(
        series, session, now,
        max_age_s=float(config.get("opening_drive_max_bar_age_s", 780.0)),
        final_only=final_only, source=source)
    if last is None:
        return no(why, in_window=True, session_open=open_px, bar_age_s=bar_age)

    # From the **official open**, never the previous close. The overnight gap is
    # already in the price at 09:30, and including it would make this a gap
    # strategy wearing a breakout's name: a stock that opens 2% higher and then
    # stands still would fire every time on a move it took no part in.
    move = (last - open_px) / open_px

    # CHART-GATE (13 Oct 2026). Once the move has cleared the threshold its direction
    # is known, and the five-minute chart is asked whether it agrees -- from CLOSED bars, of
    # the source the move was measured on. Asked BEFORE the re-fire gap below, because the
    # gap that applies depends on the answer: ten minutes when the chart agrees with this
    # move, the old thirty otherwise. Off, none of this runs and the path below is the one
    # that has always run (`test_a_decision_changed_when_the_chart_gate_was_added`).
    verdict: ChartVerdict | None = None
    trend: TrendStrengthReading | None = None
    refire_gap: float | None = None
    refire_change: float | None = None
    gate_mode = chart_gate_mode(config)
    if gate_mode != "off":
        cleared = _trigger(config)
        if abs(move) + _MOVE_EPS >= cleared:
            asked = chart if chart is not None else ChartInput(
                None, source, "the caller supplied no chart input")
            verdict = chart_agreement(
                asked.series, "up" if move > 0 else "down", now=now, config=config,
                source=asked.source or source, missing=asked.missing, mode=gate_mode)
            # TREND-STRENGTH (record-only, 29 Oct 2026): the same chart input, read for one more
            # number alongside the verdict -- gates no fire and chooses no direction. Computed
            # only when the chart gate itself is on and the move has cleared, because it reuses
            # `asked.series` the chart gate already fetched; a deliberate reuse, not a hidden
            # coupling to the chart gate's own switch (see TREND_ENABLED_KEY's own docstring).
            trend = trend_strength_reading(asked.series, now=now, config=config)
            if verdict.passed:
                # Never LONGER than the gap and the change the drive already needed: the gate
                # shortens a wait for a chart that agrees, it does not lengthen one.
                refire_gap = min(float(config.get("drive_refire_min_gap_min", 120.0)),
                                 _chart_number(config, CHART_REFIRE_GAP_KEY))
                refire_change = min(_refire_change(config),
                                    _chart_number(config, MOVE_CHANGE_AGREES_KEY))

    # Asked AFTER the move is known, because a re-fire is permitted only on a
    # move that differs from the one already traded -- see `blocked`. The gate
    # used to sit above this and could only ever count fires.
    if drive_log is not None:
        blocked = drive_log.blocked(
            local.date(),
            limit=int(config.get("opening_drive_max_fires_per_day", 1) or 1),
            move=move, now=local,
            min_gap_min=(refire_gap if refire_gap is not None
                         else float(config.get("drive_refire_min_gap_min", 120.0))),
            min_move_change=(refire_change if refire_change is not None
                             else _refire_change(config)),
            directional=config.get(DIRECTIONAL_KEY, False) is True)
        if blocked is not None:
            return no(blocked, in_window=True, move=move, session_open=open_px,
                      last=last, bar_age_s=bar_age, verdict=verdict, trend=trend)
    threshold = _trigger(config)
    if abs(move) + _MOVE_EPS < threshold:
        return no(f"{move:+.2%} is inside the +/-{threshold:.2%} threshold",
                  in_window=True, move=move, session_open=open_px, last=last,
                  bar_age_s=bar_age)

    # A veto, or a chart that could not be read: in `veto` mode a refusal, with the term that
    # failed (or the cause) and its numbers. This is the only thing the gate does to a fire -- it
    # removes it, and in `record` mode it does not even do that.
    if verdict is not None and not verdict.passed and verdict.enforced:
        return no(verdict.why, in_window=True, move=move, session_open=open_px,
                  last=last, bar_age_s=bar_age, verdict=verdict, trend=trend)

    direction = "up" if move > 0 else "down"
    why = (f"{move:+.2%} from the {open_px:.2f} open clears "
           f"+/-{threshold:.2%} on a {_bar_noun(series, source)} "
           f"{(bar_age or 0.0) / 60:.1f} minutes old")
    if verdict is not None:
        why = f"{why}; {verdict.why}"
    return DriveReading(
        at=local, fires=True, in_window=True, direction=direction, move=move,
        session_open=open_px, last=last, bar_age_s=bar_age, why=why, chart=verdict,
        trend=trend,
    )


def _is_unmeasured(vols: dict[dt.date, VolReading] | None, expiry: dt.date) -> bool:
    """Is there a surface, and does it hold NO reading for this expiry?

    ``vols`` is ``None`` when the caller supplied no surface at all (a replay or a research
    tool, which ask for no volatility judgement); that is not unmeasured. A mapping, ``{}``
    included, is the live cycle's surface: an expiry missing from it was not measured.

    **Unknown is not zero** (CLAUDE.md section 2). Until FRIDAY-MODE (19 Oct 2026) the
    answer to "is this expiry rich" for an expiry with no reading was No, so an expiry past
    the surface's 45-day window passed the skip *because nobody had measured it*, not because
    it was fair (``test_an_expiry_past_45_days_had_no_volatility_reading_and_passed_as_not_rich``).
    The surface is now read to the traded window (``volatility.reading_dte``), so the readings
    exist; the expiry that still has none is refused, by name.
    """
    return vols is not None and expiry not in vols


def _is_rich(vols: dict[dt.date, VolReading] | None, expiry: dt.date,
             band: float = FAIR_BAND) -> bool:
    """Does the surface say this expiry is priced above how the stock moves?

    ``False`` for an expiry with no reading: this function answers only "is a measured expiry
    rich", and :attr:`VolReading.buyer_factor` answers an ``UNKNOWN`` reading the same way (the
    neutral 1.0, "because an absent reading is not evidence against the trade"). **Whether an
    expiry with no reading may be bought is not decided here.** It used to be, by this False,
    and a far expiry passed unmeasured; :func:`_is_unmeasured` and :meth:`DriveFilter.not_rich`
    now refuse it by name. A reading that exists but has no realised baseline is still UNKNOWN
    richness and is still not refused: that is a missing baseline, not a missing expiry.

    ``band`` is the drive's own line (:func:`tbot.compute.drive_next_best.drive_rich_band`,
    DRIVE-NEXT-BEST): the premium, in fractions of volatility, above which THIS path skips an
    expiry. At the shared :data:`~tbot.compute.volatility.FAIR_BAND` it is exactly the old
    answer (``richness is RICH``, which is ``premium > FAIR_BAND``). Above it, an expiry is
    still skipped only when the surface calls it RICH **and** its premium is over the band: the
    band can only RELAX the skip, never tighten it, and a RICH reading whose premium cannot be
    read is still skipped (unknown is not the permissive answer).
    """
    reading = vols.get(expiry) if vols else None
    if reading is None:
        return False
    if getattr(reading, "richness", None) is not Richness.RICH:
        return False
    if not band > FAIR_BAND:
        return True
    premium = getattr(reading, "premium", None)
    if (isinstance(premium, bool) or not isinstance(premium, (int, float))
            or not math.isfinite(premium)):
        return True
    return premium > band


def _a_row_carries_the_books_own_stamp(snapshot: ChainSnapshot) -> bool:
    """Whether the time the book took as its own is a stamp some row carries.

    **Any stamped row is not enough.** ``webull_chain`` builds ``quotes`` from
    this cycle's hot answers PLUS a warm cache of rows stamped by EARLIER cycles
    (kept up to 900 s, with only a slice of the ~580 warm symbols refreshed each
    cycle). If the vendor ever dropped the stamps on the hot rows, the builder
    would fall back to ``snapshot_ts = ingest_ts``, and one old cached stamp
    would still say "a row is stamped" about a book whose own age was never
    measured (Opus review of DRIVE-EARLY-FOLLOW, K1: one contract, limit 1.09,
    traced to an order at 09:31:50).

    Every measured branch of the builder sets ``snapshot_ts`` to the median of
    the quotable hot rows' vendor quote times, which is one of those times, and
    ``_stamped`` copies that time onto the row's ``quoted_at``. The fallback
    sets it to the ingest time, which no vendor stamp equals. So a book is
    MEASURED when some row's ``quoted_at`` IS the book's time, and UNMEASURED
    however many rows carry older stamps. (If the one row that supplied the
    median was dropped from ``quotes`` as non-standard, another row seldom shares
    its instant and the book reads as unmeasured: that costs a refusal, never an
    order.)

    ``False`` for a book with no rows, no time, or no attribute to read: absent
    evidence is not evidence that an age was measured. A naive ``quoted_at``
    never equals an aware time, so it cannot vouch for the book either.
    """
    anchor = getattr(snapshot, "snapshot_ts", None)
    if not isinstance(anchor, dt.datetime) or anchor.tzinfo is None:
        return False
    return any(getattr(q, "quoted_at", None) == anchor
               for q in (getattr(snapshot, "quotes", None) or ()))


def book_captured_at(snapshot: ChainSnapshot) -> dt.datetime | None:
    """When the book in hand was captured, or ``None`` when it cannot be said.

    **Why this exists.** The drive used to start 16 minutes after the open, and
    that number was coupled to the chain's declared 900-second delay by
    arithmetic and by nothing else (the setting's floor was 15 for exactly
    that): at open+14 the freshest content of a 15-minute-delayed book is
    stamped one minute *before* the bell, which is the previous session's last
    book wearing today's timestamp. Measured, all nine opening-window books of
    that era were 100.0% identical, mid for mid, to the previous session's
    last. The start is now 09:31, so the protection cannot be a number of
    minutes in a settings row. It is the point-in-time fact it always stood
    for: **was the book in hand captured after the official open?**

    Two kinds of source, told apart by what they claim about their own age:

    * A source that stamps its own capture (Webull: the median of its rows'
      vendor quote times; ``publisher_stamped`` true, or ``age_basis`` set when
      a declared delay was worse than the stamp). Its age is MEASURED, so the
      capture is ``ingest_ts - data_age_s``, and never later than its own
      ``snapshot_ts``.
    * A source whose age is only ASSUMED (``publisher_stamped`` false, no
      ``age_basis``: Nasdaq, Cboe, Yahoo). Its claimed ``assumed_delay_s`` is
      not trusted below the delay the old floor was written against,
      :data:`ASSUMED_BOOK_DELAY_S` (900 s), so a book that claims no delay but
      measured none is still treated as 15 minutes behind. The old arithmetic
      floor is kept for exactly these sources and is therefore not weakened.

    **``age_basis`` alone is not a measurement.** ``webull_chain`` also sets
    ``age_basis="declared_delay"`` in its no-stamp fallback: ``snapshot_ts`` is
    the ingest time, ``publisher_stamped`` is false and ``assumed_delay_s`` is
    the vendor's DECLARED delay, which the production feed states as 0 s. Read as
    measured, that book was "captured at ingest" and the floor did not apply
    (Opus review of DRIVE-EARLY, C1). The vendor has never sent one (every
    recorded in-session Webull row is stamped), but the guard may not rely on
    that, so a book counts as measured only if the time it took as its own is a
    vendor stamp that at least one row actually carries
    (:func:`_a_row_carries_the_books_own_stamp`). A row stamped by an EARLIER
    cycle and kept in the warm cache does not count: it measures that row, not
    this book (Opus review of DRIVE-EARLY-FOLLOW, K1). A book that is not
    measured has the floor applied exactly as a source that states no basis.

    ``None`` when either timestamp is missing or naive: a book that cannot say
    when it was struck is not allowed to be today's. Unknown is not zero.
    """
    ingest = getattr(snapshot, "ingest_ts", None)
    stamp = getattr(snapshot, "snapshot_ts", None)
    for moment in (ingest, stamp):
        if not isinstance(moment, dt.datetime) or moment.tzinfo is None:
            return None
    try:
        age = float(snapshot.data_age_s)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(age) or age < 0.0:
        return None
    stamped = bool(snapshot.publisher_stamped)
    if not stamped and (snapshot.age_basis is None
                        or not _a_row_carries_the_books_own_stamp(snapshot)):
        age = max(age, ASSUMED_BOOK_DELAY_S)
    captured = ingest - dt.timedelta(seconds=age)
    if stamped:
        captured = min(captured, stamp)
    return captured


def book_refusal(snapshot: ChainSnapshot, reading: DriveReading) -> str | None:
    """Why this book may not price an entry at ``reading.at``, or ``None``.

    The drive may enter from 09:31, so the question the old 09:46 start answered
    by arithmetic is asked of the book itself: captured at or after the official
    open of the decision's own session, or refused. See :func:`book_captured_at`.
    The words name both clocks, because "no contract in the band" is what the
    caller would otherwise say about a book that was never eligible.
    """
    session = session_for(reading.at.astimezone(ET).date())
    if session is None:
        return ("there is no session on the decision's date, so there is no "
                "official open to hold the book's capture time against")
    captured = book_captured_at(snapshot)
    if captured is None:
        return ("the book carries no usable capture time (a missing or naive "
                "timestamp), so it cannot be shown to be today's")
    opened = session.open.astimezone(ET)
    if captured < opened:
        return (f"the book was captured at {captured.astimezone(ET):%H:%M:%S} ET, "
                f"before the official open at {opened:%H:%M} ET: it is the "
                f"previous session's book wearing today's timestamp")
    return None


def _row_predates_open(quote: OptionQuote, opened: dt.datetime) -> bool:
    """Whether this ROW's own venue quote time is before the official open.

    A book can be stamped after the bell as a whole (its median row is) while a
    contract not updated since yesterday still carries last session's quote
    time. ``None`` is not "before": an unstamped row is judged by the book,
    which is what every source but Webull ships. A naive stamp cannot be shown
    to be after the bell and counts as before it.
    """
    at = getattr(quote, "quoted_at", None)
    if at is None:
        return False
    if not isinstance(at, dt.datetime) or at.tzinfo is None:
        return True
    return at < opened


STAGES: tuple[str, ...] = ("window", "rich", "decay", "side", "open", "delta",
                           "liquidity", "budget", "offered", "cost", "held", "cooloff")
"""The hard constraints ``select_contract`` applies to every contract, **in the order it
applies them**, by name.

Nearest expiry first is how a contract is *chosen*; these are how a contract is
*admitted*, and the order is part of the contract: the funnel in :func:`drive_funnel`
counts survivors in this order, and ``offered`` (the caller's pricing function) is
asked only of a contract that survived every stage before ``offered``.

``held`` is LAST on purpose (DRIVE-NEXT-BEST): a contract the book already holds is removed
from the candidate set, and it is the last stage so that "removed by ``held``" means exactly
"a contract that passed every other rule and was not bought because it is already held" --
which is the sentence the page prints when the only candidate is a lot the book carries. With
nothing held it removes nothing and the funnel's text is the text it always was.

``cooloff`` is after it for the same reason (DRIVE-NEXT-BEST, round 2): a contract the engine
will refuse this tick because it was just sold -- for a profit (a 15-trading-minute re-buy
window) or at a loss (the cooling-off window) -- is not a candidate. It is the same arithmetic as
the engine's own (``Engine.cooled_off`` calls ``_cooling_off`` and ``_profit_cooloff``), applied
before ranking: the drive nominated the top-ranked cooled-off contract, the engine refused it,
and the cycle ended (7 to 14 cycles an hour on the recorded mornings)."""

RULE_OF: dict[str, str] = {"offered": "budget"}
"""Stages that are one RULE applied twice. The lab budget is tested against the recorded ask
(``budget``) and again against the price the contract would actually be offered at
(``offered``); a contract over budget at its ask is nearly always over it at its offer too, and
lifting "the budget" lifts both. Counting them as two refusals would make the budget unable to
ever be the only rule that refused a contract."""


def liquidity_shortfall(q: OptionQuote, config: dict) -> str | None:
    """The first part of R3's test this quote fails, or ``None`` when it passes.

    Written for the sentence that explains a refusal, so that "the liquidity gate" can say
    WHICH of its four terms refused. It follows :func:`tbot.risk.rules.passes_liquidity`
    term for term and in its order; ``test_the_liquidity_reason_drifted_from_the_gate``
    holds the two together over a grid, because a reason that disagrees with the gate it
    explains is worse than none.
    """
    mid = q.mid
    if mid is None or mid <= 0:
        return "no two-sided quote"
    if mid < config["min_premium"]:
        return "premium under the floor"
    frac = q.spread_fraction
    if frac is None or frac > config["max_spread_fraction"]:
        return "spread over the limit"
    if not q.open_interest >= config["min_open_interest"]:
        return "open interest under the floor"
    return None


@dataclass(frozen=True, slots=True)
class DriveFilter:
    """Every hard constraint of :func:`select_contract` as a named pure test, built once.

    **One definition of "a contract the drive may buy".** The selection loop and the
    funnel that explains an empty selection (:func:`drive_funnel`) both ask this object, so
    the sentence the operator reads cannot drift from the decision: the refusal was once
    explained by a hand-written sentence naming four rules and omitting the fifth that
    bound (13 Oct 2026, 44 books, the decay ceiling).

    Each ``*_ok`` method is ``True`` when the contract PASSES that stage and none has a
    side effect. :meth:`refusals` applies them in :data:`STAGES` order and stops after
    ``limit`` failures, so ``limit=1`` is exactly the short-circuit the loop always was:
    ``offered`` is asked once per contract, and only of a contract that passed every
    stage before it.
    """

    right: str
    asof: dt.date
    max_dte: int
    vols: dict[dt.date, VolReading] | None
    decay_ceiling: float
    assumed_decay: float
    opened: dt.datetime
    delta_lo: float
    delta_hi: float
    config: dict
    budget: float
    offered: Callable[[OptionQuote], float | None] | None
    held: frozenset[str] = frozenset()
    """OCC symbols of the contracts the book already holds (DRIVE-NEXT-BEST): the last stage
    removes them from the candidate set. Empty by default, which is the selection as it was."""
    cooled: Mapping[str, object] = field(default_factory=dict)
    """``{occ: CoolOff}`` for the contracts the engine will refuse this tick for a re-buy
    cool-off (``CycleResult.cooled_off``, the engine's own reading at the cycle's clock). Values
    are read by attribute (``until``, ``kind``). Empty by default: the selection as it was."""
    rich_band: float = FAIR_BAND
    """How many volatility points over realised an expiry may be priced before it is skipped as
    rich: the drive's own line (``drive_rich_band``), the shared :data:`FAIR_BAND` by default."""

    @classmethod
    def build(cls, reading: DriveReading, *, asof: dt.date, config: dict,
              vols: dict[dt.date, VolReading] | None, budget: float | None,
              offered: Callable[[OptionQuote], float | None] | None,
              held: Collection[str] | None = None,
              cooled_off: Mapping[str, object] | None = None,
              float_in_force: float | None = None) -> DriveFilter:
        """The constants of one selection. ``reading`` must be a firing reading.

        ``float_in_force`` (FRIDAY-MODE item 4) is the book's mandate, handed to
        :func:`lab_budget` so the budget the caller computed with it
        (:func:`drive_budget`) is not clamped back to the declared capital here.

        ``cooled_off`` is the engine's ``{occ: CoolOff}`` for this cycle; ``None`` and empty are
        the selection as before the argument existed.

        ``held`` is the set of OCC symbols the book already holds
        (:func:`tbot.compute.drive_next_best.held_contracts`); ``None`` and empty are the same
        selection as before the argument existed."""
        opened = session_for(reading.at.astimezone(ET).date()).open  # type: ignore[union-attr]
        right = "C" if reading.direction == "up" else "P"
        # `lab_budget` FIRST: `min` keeps its first argument unless a later one is
        # strictly less, so a NaN from a broken equity read falls back to the lab
        # budget rather than admitting every ask (`ask * 100 > nan` is False).
        budget = (lab_budget(config, float_in_force) if budget is None
                  else min(lab_budget(config, float_in_force), float(budget)))

        # The decay ceiling the desk path already enforces, derived from the exit
        # ladder rather than chosen: a position held the full `max_hold_hours`
        # spends at most `max_hold_hours / SESSION_HOURS` of one day's theta, so a
        # contract decaying faster than `theta_budget * SESSION_HOURS /
        # max_hold_hours` has spent its whole budget before the clock runs out.
        #
        # **This path had no theta test at all, and it is the path that has placed
        # every real order this bot has ever sent.** `app.py` computes exactly this
        # ceiling and drops candidates above it before ranking, but `drive_intents`
        # is built and returned before that loop, and this function ended on
        # `min(affordable)` -- it takes the nearest expiry on purpose.
        #
        # Measured on the live ledger, where all nine entry decisions carry
        # `"strategy": "opening_drive"`: seven were struck at 95-97% of premium a
        # day against a 65% ceiling twenty lines away in another file. The
        # 2026-09-15 fill that lost $39 carried theta -0.938 on a $0.97 premium --
        # 96.7% a day. Replayed over this repository's own five-session tape,
        # 1-DTE expectancy is -$7.75 a trade against -$0.56 at 6-8 DTE.
        #
        # It is not an edge and must not be described as one. It stops the account
        # bleeding out before it reaches the thirty observations that would show
        # whether an edge exists.
        #
        # The horizon is the `entry_decay_horizon_hours` setting, NOT the ladder's
        # `max_hold_hours` (QUICK-PROFIT, 2026-10-05: an exit setting must not move entries as
        # a side effect). One hour by default since 13 Oct 2026 (a 130% a day ceiling; the
        # operator: "Even short trades with profits are good"), two on a prod profile and for
        # a configuration that names none (65%); see `tbot.risk.exits.entry_decay_horizon_
        # hours`. The signal desk reads the same function (`app._candidate_universe`'s call
        # site).
        rules = ExitRules()
        decay_ceiling = (float(config.get("theta_budget", rules.theta_budget))
                         * SESSION_HOURS
                         / max(entry_decay_horizon_hours(config), 1e-9))
        return cls(
            right=right, asof=asof, max_dte=int(config.get("max_dte", 45)),
            vols=vols, decay_ceiling=decay_ceiling,
            assumed_decay=rules.assumed_daily_decay, opened=opened,
            delta_lo=float(config["single_leg_delta_min"]),
            delta_hi=float(config["single_leg_delta_max"]),
            config=config, budget=budget, offered=offered,
            held=frozenset(held or ()), rich_band=drive_rich_band(config),
            cooled=dict(cooled_off or {}))

    # ------------------------------------------------------------- the stages
    def in_window(self, q: OptionQuote) -> bool:
        return MIN_DTE <= (q.expiry - self.asof).days <= self.max_dte

    def not_rich(self, q: OptionQuote) -> bool:
        # An expiry the surface has no reading for is refused, by name (FRIDAY-MODE item 6).
        if _is_unmeasured(self.vols, q.expiry):
            return False
        # The drive's own band, NOT the shared FAIR_BAND the desk and the page read: at its
        # default the two are the same number and this is `richness is RICH` exactly.
        return not _is_rich(self.vols, q.expiry, self.rich_band)

    def decay_per_day(self, q: OptionQuote) -> float:
        """Fraction of its premium this contract loses to time in a day.

        Unknown is not zero, and zero is the permissive answer here: a missing or
        non-negative theta is charged at the rate the exit ladder will manage the
        position under, which is over the ceiling and therefore refused. The desk
        path reasons identically. This is the rate REPORTED for an unreadable contract
        (the assumed one); whether it is REFUSED is :meth:`decay_is_unreadable`.
        """
        decay = daily_decay_fraction(q.theta, q.mid)
        return self.assumed_decay if decay is None else decay

    def decay_is_unreadable(self, q: OptionQuote) -> bool:
        """True when ``q`` has no usable theta or mid: refused at ANY ceiling.

        **At any horizon, not by arithmetic.** "Over the ceiling" was true because 118.8% a
        day (`assumed_daily_decay`) sits over 65%. A one-hour horizon makes the ceiling 130%,
        which that same comparison would NOT refuse -- every contract with no theta would have
        been admitted by a change that only meant to move the horizon (four tests named it:
        `test_an_unreadable_theta_is_refused_rather_than_read_as_free`). The rule is the
        refusal, so it is the refusal; at two hours the answer is the one the comparison gave.

        **And NaN is unreadable.** `theta >= 0.0` and `abs(nan) / mid > ceiling` are both
        False for NaN, so a contract with a NaN theta (or a NaN mid) passed this stage as a
        slow one and was PICKED at 96% a day. "Unreadable" is decided in one function,
        `tbot.risk.exits.daily_decay_fraction`, which the desk's candidate universe asks
        too: `test_a_nan_theta_passed_the_decay_ceiling`.
        """
        return daily_decay_fraction(q.theta, q.mid) is None

    def slow_enough(self, q: OptionQuote) -> bool:
        return (not self.decay_is_unreadable(q)
                and not self.decay_per_day(q) > self.decay_ceiling)

    def right_side(self, q: OptionQuote) -> bool:
        return not (q.right != self.right or not q.is_standard)

    def quoted_since_open(self, q: OptionQuote) -> bool:
        return not _row_predates_open(q, self.opened)

    def in_delta_band(self, q: OptionQuote) -> bool:
        return self.delta_lo <= abs(q.delta) <= self.delta_hi

    def liquid(self, q: OptionQuote) -> bool:
        return passes_liquidity(q, self.config)

    def fits_at_ask(self, q: OptionQuote) -> bool:
        # The ask, not the mid. The mid is what the contract is worth and the
        # ask is what it costs, and a budget checked against the cheaper of the
        # two is a budget that is exceeded on every fill.
        return not q.ask * 100.0 > self.budget

    def price_of(self, q: OptionQuote) -> float | None:
        """The per-share limit ``q`` would be offered at, or ``None`` when the caller
        has no price for it (then it is judged on its recorded ask, as before)."""
        return None if self.offered is None else self.offered(q)

    def fits_at_offer(self, price: float | None) -> bool:
        # And the price actually offered, which is what the account pays. A
        # non-finite price is refused: `nan * 100 > budget` is False and would
        # admit it.
        return price is None or (math.isfinite(price)
                                 and not price * 100.0 > self.budget)

    def not_held(self, q: OptionQuote) -> bool:
        # A contract the book already holds is not a candidate for a SECOND lot (DRIVE-NEXT-BEST).
        # R2 caps a POSITION (held + new), the drive re-nominated the same top-delta contract
        # after every fill and R2 then refused it: four times on 13 Oct, three of them a re-buy
        # of a lot already held at a loss, each spending the one nomination on a certain
        # refusal while the second-best contract that passed everything went unexamined.
        # "Rank only what you can buy" is applied here, before anything is ranked, and it goes
        # further than R2 on purpose: a second lot of one OCC is the same bet in double size
        # (the 15 Sep stacking defect), so a held contract is excluded whether or not a second
        # lot would fit the cap. R2 itself is untouched and still the authority.
        return q.occ_symbol not in self.held

    def not_cooled_off(self, q: OptionQuote) -> bool:
        # A contract the ENGINE will refuse this tick is not a candidate (DRIVE-NEXT-BEST round
        # 2). After a profitable sale a contract sits on a 15-trading-minute re-buy window, after
        # a loss on the cooling-off window; the drive excluded held contracts and not these, so
        # it nominated the top-ranked cooled-off contract, the engine refused it ("no entry in
        # ...: it was sold for a profit 4 trading minutes ago") and the cycle ended with a
        # second-best contract that passed everything unexamined. The set is the engine's own
        # answer at the cycle's clock (`Engine.cooled_off`, built from the very functions the
        # entry loop asks), so this is never looser than the refusal it anticipates.
        return q.occ_symbol not in self.cooled

    def clears_cost_gate(self, q: OptionQuote, price: float | None) -> bool:
        # R6's friction line, a HARD constraint like every one above, applied before
        # anything is ranked (QUICK-PROFIT-2, F3; CLAUDE.md "rank only what you can buy").
        # The cost gate refuses a contract whose round-trip friction is over the smaller of
        # the quick-profit tier and the ladder's +50% of its premium, over the multiple, and
        # on the opening drive it removed 14 to 53 percent of the contracts R3 admits. The
        # ranking takes the HIGHEST DELTA, which is the widest dollar spread in the
        # band: it picked a contract R6 then refused, and proposed the same refusal every
        # cycle while one that passes sat unexamined -- 21 percent of drive cycles at a
        # $130 budget and 61 percent at $250. The very arithmetic R6 runs
        # (`tbot.risk.cost_gate`), on the limit the contract would be offered at when the
        # caller priced it (`offered`) and on its ask otherwise (a lower bound, so never
        # looser than R6). Last, after `offered`, so the caller's `priced` list still holds
        # every contract that reached the price test and the refusal can be explained.
        return passes_cost_gate(q.round_trip_friction(), q.ask, self.config,
                                limit_price=price)

    # ----------------------------------------------------------- the sequence
    def refusals(self, q: OptionQuote, *, limit: int = 1) -> list[str]:
        """The stages ``q`` fails, in :data:`STAGES` order, stopping once ``limit``
        distinct RULES have refused it (:data:`RULE_OF`: the budget is one rule applied to
        the ask and again to the offered price).

        ``[]`` means the contract is admitted. With ``limit=1`` a stage after the first
        failure is never evaluated -- which is what keeps ``offered`` from being asked
        about a contract that was already refused, and the caller's ``priced`` list
        exactly what it was.
        """
        out: list[str] = []
        rules: set[str] = set()

        def failed(stage: str, passed: bool) -> bool:
            if not passed:
                out.append(stage)
                rules.add(RULE_OF.get(stage, stage))
            return len(rules) >= limit

        if failed("window", self.in_window(q)):
            return out
        if failed("rich", self.not_rich(q)):
            return out
        if failed("decay", self.slow_enough(q)):
            return out
        if failed("side", self.right_side(q)):
            return out
        if failed("open", self.quoted_since_open(q)):
            return out
        if failed("delta", self.in_delta_band(q)):
            return out
        if failed("liquidity", self.liquid(q)):
            return out
        if failed("budget", self.fits_at_ask(q)):
            return out
        price = self.price_of(q)
        if failed("offered", self.fits_at_offer(price)):
            return out
        if failed("cost", self.clears_cost_gate(q, price)):
            return out
        # Last, so a contract removed here passed every other rule (see STAGES). It was priced
        # first, which is why the caller's `priced` record leaves a held contract out.
        if failed("held", self.not_held(q)):
            return out
        failed("cooloff", self.not_cooled_off(q))
        return out


def select_contract(snapshot: ChainSnapshot, reading: DriveReading, *,
                    asof: dt.date, config: dict,
                    vols: dict[dt.date, VolReading] | None = None,
                    budget: float | None = None,
                    offered: Callable[[OptionQuote], float | None] | None = None,
                    held: Collection[str] | None = None,
                    cooled_off: Mapping[str, object] | None = None,
                    float_in_force: float | None = None,
                    ) -> OptionQuote | None:
    """The one contract the lab may buy on this drive, or ``None``.

    ``float_in_force`` (FRIDAY-MODE item 4) is the book's mandate; see :func:`lab_budget`. The
    funnel and the arms take the same argument, so the sentence the operator reads is the
    decision's own arithmetic. ``None`` is the declared capital, as before.

    ``held`` (DRIVE-NEXT-BEST) is the OCC symbols the book already holds. A held contract is
    not a candidate for a second lot: it is removed from the candidate set before the highest
    delta is taken, so the drive proposes the best of the REST (the same expiry's next contract,
    or the next expiry's) and returns ``None`` when nothing else passes. It is a hard
    constraint applied before ranking, like every other: R2 would refuse ``held + new`` over
    the cap, and nominating it spent the drive's one proposal on a certain refusal while a
    contract it could add went unexamined. ``None`` and empty are the selection as it was.

    ``cooled_off`` (DRIVE-NEXT-BEST round 2) is the engine's ``{occ: CoolOff}`` for this cycle:
    the contracts it will refuse for a re-buy cool-off (sold for a profit inside the window, or
    closed at a loss inside the cooling-off). They are excluded the same way, as the stage after
    ``held``, so the drive proposes the best contract the engine will not turn away.

    ``offered`` returns the per-share limit a contract would ACTUALLY be offered
    at -- the corrected limit, which on a shifted mark is above the recorded
    ask -- and the budget is applied to that too, before anything is ranked.
    Checked only against the recorded ask, the drive ranked a contract whose
    shifted limit the caller then refused, and since the drive offers exactly
    one contract it traded nothing while a cheaper contract in the band would
    have fitted at its own shifted price. That is "rank only what you can buy"
    one step later in the pipeline. ``None`` from ``offered`` means the contract
    could not be priced here; it is judged on its recorded ask, as before, and
    the caller's own pricing gate still refuses it whole.

    ``budget`` can only TIGHTEN :func:`lab_budget`, never loosen it: the caller
    passes :func:`drive_budget` -- the lab's share of what the account can
    actually pay (``affordable_cap``, live float equity) -- and the tighter of
    the two is used. ``lab_budget`` alone is built
    from the declared capital, so on a drawn-down book it picked the one
    contract R2 then refused, and the drive -- which offers exactly one --
    traded nothing while a contract the account could buy sat in the band.

    Every hard constraint is applied **before** anything is compared: expiry
    floor and cap, side, liquidity, the delta band, the lab budget and **R6's
    friction line** (:func:`tbot.risk.cost_gate.passes_cost_gate`, the arithmetic the
    risk engine runs; QUICK-PROFIT-2). Ranking
    first and filtering afterwards is the mistake that once put contracts the
    account could never afford at the top of every list while 23 affordable ones
    went unexamined -- and, with the operator's lower cost multiple, put the
    widest-spread contract in the band at the top of every list for R6 to refuse
    on every cycle.

    Among what survives, the **highest delta** wins. That is not a preference
    for expensive contracts -- the budget has already excluded those -- it
    follows from the hold. R4's own measurement is that a delta-0.11 contract
    needs TSLA to move $4.61 to gain $50, and the exit ladder closes this
    position after two trading hours, against a one-sigma hourly move of $3.49.
    A target that needs more than the hold can plausibly deliver is not a target.

    Expiries are walked nearest-first and the first one with a tradeable
    contract wins, rather than the nearest one being taken and the strategy
    refusing when it happens to be illiquid. The nearest expiry is frequently
    the thinnest, and "propose nothing" is how a subsystem ends up built, tested
    and never called.

    ``vols`` is the term structure the view has already computed, and it is a
    hard constraint here like every other one: an expiry the surface calls RICH
    is skipped and the walk falls through to the next. Nothing between this
    function and the venue read implied volatility before it -- the desk path
    re-weights every scored candidate through :func:`apply_volatility` and this
    path never called it, R10 is inert because ``RuleContext`` is built without
    ``front_iv`` or ``baseline_iv``, and "TSLA lists an expiry every session",
    so a nearest-first walk bought the front of the curve every morning with no
    check on what it was paying.

    Re-measured here rather than argued, by replaying this repository's own
    2026-09-03 capture through this function with the shipped configuration
    (lab budget $125, delta band 0.08-0.65, ``MIN_DTE`` 1): it selects
    ``TSLA260904C00395000`` at an ask of **$1.19** -- one day to expiry, delta
    0.128, implied **82.8%**, which is **9.9 points above even its own expiry's
    72.9% at-the-money median** (strikes within 5% of the $372.81 spot), with
    theta at **95.8% of its $1.165 mid per day**. The exit ladder closes this
    position after about two trading hours, so nearly all of that premium is
    bought and never used. :mod:`tbot.compute.volatility`'s own measured table,
    taken one session later against 21-day realised of 43.1%, is the same shape:
    the zero-day expiry at **+19.4** points while every expiry from five days
    out was priced **3.4 to 8.8 points below** realised.

    A skip rather than a penalty, because there is no score here to penalise:
    this path's confidence is a policy constant, and multiplying a constant by a
    relative-value factor would dress it as a measurement. Falling through
    rather than refusing outright, because that same table says the front was
    rich while the rest of the curve was cheap.

    **What the skip costs, measured on that same capture, in both directions.**
    Re-run with the front expiry marked RICH, an ``up`` drive moves from
    ``TSLA260904C00395000`` (1 DTE, delta 0.1278, implied 82.8%, ask $1.19) to
    ``TSLA260909C00410000`` (6 DTE, delta 0.0914, implied 52.5%, ask $1.09),
    which is the intended effect. A ``down`` drive moves from
    ``TSLA260904P00355000`` to **nothing at all**. The entire affordable set on
    that book is seven contracts: five at 1 DTE -- and the only two puts among
    the seven are both in that five -- while the only two contracts further out,
    at 6 and 8 DTE, are both calls. So once the front is skipped there is no put
    left to express the direction, and on a book shaped like that one this
    strategy can take an up move and cannot take a down move. Refusing is the
    safe direction and nothing here is loosened to avoid it, but "the drive can
    no longer take a down move on a rich front" is a real cost of this change
    and is written down rather than left to be discovered live.

    **It also buys volatility cheapness with delta, and both sides move.** The
    highest-delta rule above is argued from the hold, and that argument does not
    stop applying here. On R4's own arithmetic -- a $50 gain needs roughly
    ``50 / (100 * delta)`` of underlying move at first order, which reproduces
    R4's quoted $4.61 at delta 0.1085 -- the contract given up needs **$3.91**
    and the one selected in its place needs **$5.47**, against a one-sigma
    hourly move of $3.49, so about $4.94 over the roughly two trading hours the
    exit ladder holds for. The replacement therefore needs *more* than a
    one-sigma two-hour move where the contract it replaces needed less, and its
    delta 0.0914 is below the 0.11 that same paragraph already calls marginal.
    Against that, the volatility saving is large and measured: 52.5% implied
    against 82.8%, on a contract whose theta was 95.8% of its mid per day. Both
    numbers are stated because only one of them was, and an argument that moves
    one side of a trade and reports one side of it is not a measurement.
    """
    if not reading.fires or reading.direction not in ("up", "down"):
        return None

    # **The book must be today's -- a hard constraint, before anything is
    # ranked.** The drive may enter from 09:31, which is inside the window in
    # which a delayed chain still holds the previous session's last book. A
    # refusal is logged, because the caller can only say "no contract in the
    # band" about a book that was never eligible.
    stale = book_refusal(snapshot, reading)
    if stale is not None:
        log.info("opening drive: no contract selected, %s", stale)
        return None
    flt = DriveFilter.build(reading, asof=asof, config=config, vols=vols,
                            budget=budget, offered=offered, held=held, cooled_off=cooled_off,
                            float_in_force=float_in_force)

    affordable: dict[dt.date, list[OptionQuote]] = {}
    for q in snapshot.quotes:
        # The named stages, in STAGES order, short-circuited at the first refusal. This is
        # the very object `drive_funnel` asks to explain an empty selection, so the
        # sentence the operator reads is this decision's own arithmetic and not a second
        # copy of it.
        if flt.refusals(q):
            continue
        affordable.setdefault(q.expiry, []).append(q)

    if not affordable:
        return None
    # Ties broken on the symbol so the same chain always produces the same
    # choice: a strategy that picks differently on a replay cannot be audited
    # against what it did live.
    nearest = min(affordable)
    return max(affordable[nearest], key=lambda q: (abs(q.delta), q.occ_symbol))


# ------------------------------------------------------------------ the funnel
_STAGE_LABEL = {
    "window": "the expiry window",
    "rich": "the rich-expiry skip",
    "decay": "the decay ceiling",
    "open": "the quote-after-open check",
    "delta": "the delta band",
    "liquidity": "the liquidity gate",
    "budget": "the lab budget",
    "offered": "the offered-price budget",
    "cost": "the cost gate",
    "held": "the already-held exclusion",
    "cooloff": "the re-buy cool-off exclusion",
}
"""How the stage that EMPTIED the funnel is named. A stage is named here only when it is the
one that took the count to zero, so "the delta band" or "the liquidity gate" in a refusal
means that stage was the binding one, never that it is merely on a list."""

_STAGE_SHORT = {
    "window": "window", "rich": "not rich", "decay": "decay", "open": "fresh",
    "delta": "delta", "liquidity": "liquid", "budget": "budget",
    "offered": "offer", "cost": "cost", "held": "not held",
    "cooloff": "not cooling off",
}
"""The survivor list's terse names, each followed by how many were LEFT after that stage. None
of them reads as an accusation: a stage with survivors is named by what passed it, and the
words "delta band" and "liquidity gate" are spent only on the stage that emptied the funnel."""

_ALONE_NAME = {
    "window": "expiry window", "rich": "rich-expiry skip", "decay": "decay ceiling",
    "open": "quote-after-open check", "delta": "delta limits", "budget": "lab budget",
    "offered": "offered price", "cost": "cost gate",
    "held": "already-held exclusion",
    "cooloff": "re-buy cool-off",
}
_SHORTFALL_NAME = {
    "no two-sided quote": "missing two-sided quote",
    "premium under the floor": "premium floor",
    "spread over the limit": "spread limit",
    "open interest under the floor": "open-interest floor",
}


@dataclass(frozen=True, slots=True)
class FunnelStage:
    """One stage of the selection, as counted over one book."""

    stage: str
    reached: int
    """Contracts that survived every earlier stage."""
    removed: int
    """Contracts this stage was the FIRST to refuse."""
    left: int
    """Contracts that survived this stage and every one before it."""
    alone: int
    """Contracts of the drive's side that fail this stage's rule and **no other**: lifting
    that one rule would have left them as candidates. Always 0 for ``side``, which is the
    direction and not a rule, and for ``offered``, which shares the lab budget's rule and
    reports under ``budget`` (:data:`RULE_OF`)."""
    detail: str | None
    """The nearest miss among the contracts this stage removed, in words."""


@dataclass(frozen=True, slots=True)
class DriveFunnel:
    """What :func:`select_contract`'s stages left, stage by stage, for one book.

    Built by :func:`drive_funnel` from the SAME :class:`DriveFilter` the selection runs,
    so ``survivors`` is the candidate set the selection ranked and :attr:`first_zero` names
    the stage that emptied it. It is a record, not a decision: nothing here is read back by a
    trading path.
    """

    right: str
    rows: int
    unreadable: int
    max_dte: int
    budget: float
    stages: tuple[FunnelStage, ...]
    survivors: tuple[OptionQuote, ...]
    alone_items: tuple[tuple[str, int, str | None], ...]
    """``(rule, contracts, nearest miss)``, most contracts first: each is a rule whose
    removal ALONE would have left that many candidates."""
    rich_alone: tuple[OptionQuote, ...] = ()
    """The contracts of the drive's side that the rich-expiry skip refused **and no other
    rule did** (LEARN-RICH-SHADOW), in book order: exactly the quotes counted under ``rich`` in
    ``alone``. These are what the drive would have proposed with that one rule lifted. A
    record, not a decision: nothing on a trading path reads it, and it is empty by default,
    which is the funnel as it was. Rank them with :func:`rank_like_the_drive`."""

    @property
    def first_zero(self) -> str | None:
        """The first stage, in :data:`STAGES` order, after which nothing survives.

        ``None`` when something survives (the selection then has a candidate), and ``None``
        for a book with no contracts at all, which :meth:`lead` says in its own words."""
        if self.survivors or self.rows - self.unreadable <= 0:
            return None
        return next((s.stage for s in self.stages if s.left == 0), None)

    def lead(self) -> str:
        """The binding stage, first, in one clause: what the sentence leads with."""
        if self.rows - self.unreadable <= 0:
            return ("no contract: the chain held no contracts" if self.rows == 0
                    else f"no contract: all {self.rows} could not be read")
        zero = self.first_zero
        if zero is None:
            return "no contract passes the drive's filters"
        st = next(s for s in self.stages if s.stage == zero)
        if zero == "window":
            return (f"no contract: 0 of {st.reached} are inside "
                    f"{MIN_DTE}-{self.max_dte} DTE")
        if zero == "side":
            return (f"no contract: {st.reached} in the window and none is a "
                    f"standard {'call' if self.right == 'C' else 'put'}")
        if zero == "held":
            # Every contract that passed all ten other rules is one the book already holds
            # (DRIVE-NEXT-BEST). Said as that and not as a rule that bound, because nothing
            # is wrong with the contract: the drive does not buy a second lot of a contract
            # it carries, and there is no other candidate.
            which = f" ({st.detail})" if st.detail else ""
            only = ("the only candidate is already held" if st.removed == 1 else
                    f"all {st.removed} candidates are contracts the book already holds")
            return (f"no candidate: {only}{which}; the drive does not buy a second lot "
                    f"of a contract it holds, and nothing else passes its filters")
        if zero == "cooloff":
            # Every contract that passed all the other rules is one the engine will refuse this
            # tick because it was just sold (DRIVE-NEXT-BEST round 2): named with the time it
            # is free again, so the operator does not read a refusal as a broken filter.
            which = f" {st.detail}" if st.detail else ""
            only = ("the only candidate is" if st.removed == 1 else
                    f"all {st.removed} candidates are")
            return (f"no candidate: {only} on its re-buy cool-off{which}; the engine refuses "
                    f"a contract inside it, and nothing else passes the drive's filters")
        inner = f"{st.reached} reached it"
        if st.detail:
            inner += f"; {st.detail}"
        return f"no contract: 0 left after {_STAGE_LABEL[zero]} ({inner})"

    def _alone(self, *, detail: bool, items: int = 3) -> str:
        if not self.alone_items:
            return "no contract fails just one rule"
        parts = [f"{name} {n}" + (f" ({d})" if detail and d and i < 2 else "")
                 for i, (name, n, d) in enumerate(self.alone_items[:items])]
        return "candidates if lifted alone: " + ", ".join(parts)

    def _counts(self, *, skip_noops: bool) -> str:
        parts = []
        for s in self.stages:
            if s.stage in ("held", "cooloff") and s.removed == 0:
                # The stage exists only when the book holds something it could have removed;
                # with nothing held the counts are the counts they always were.
                continue
            if skip_noops and s.removed == 0 and s.stage != "window":
                continue
            short = (("calls" if self.right == "C" else "puts") if s.stage == "side"
                     else _STAGE_SHORT[s.stage])
            label = f"{short} {s.left}"
            if s.stage == "window" and self.unreadable:
                label += f" ({self.unreadable} unreadable)"
            parts.append(label)
            if s.left == 0:
                break
        return "left: " + ", ".join(parts)

    def compose(self, lead: str, max_chars: int) -> str:
        """``lead``, then what the funnel adds, never longer than ``max_chars``.

        The binding stage goes FIRST and is never dropped to make room: the refusal table
        clips a detail at 400 characters, and a clip that took the stage off the end of a
        sentence that opened with a list of counts is how the reader would be told a rule
        bound without being told which. What gives way, in order, is the count of stages
        that removed nothing, the third rule's figures, the second's, and last of all the
        counts. ``lead`` itself is returned whole when nothing fits beside it: a caller's
        own sentence is never cut here, the ledger's clip is the only thing that may take
        its tail.
        """
        full, lean = self._counts(skip_noops=False), self._counts(skip_noops=True)
        ladder = (
            (self._alone(detail=True), full),
            (self._alone(detail=True), lean),
            (self._alone(detail=True, items=2), lean),
            (self._alone(detail=False), lean),
            (self._alone(detail=False, items=1), lean),
            (self._alone(detail=False, items=1),),
        )
        for extra in ladder:
            text = "; ".join((lead, *extra))
            if len(text) <= max_chars:
                return text
        return lead

    def sentence(self, max_chars: int = 400) -> str:
        """The funnel's own sentence, binding stage first."""
        return self.compose(self.lead(), max_chars)


def _finite(x: object) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)


def _nearest_miss(flt: DriveFilter, stage: str, group: list[OptionQuote]) -> str | None:
    """The contract in ``group`` that came closest to passing ``stage``, in words.

    ``group`` holds contracts that fail ``stage``. ``None`` where there is nothing honest to
    say; a figure that cannot be computed is never replaced by a guess.
    """
    if not group:
        return None
    cfg = flt.config
    if stage == "window":
        return f"{len(group)} outside {MIN_DTE}-{flt.max_dte} DTE"
    if stage == "rich":
        # The least rich expiry among those skipped, against the DRIVE's own band (never the
        # shared FAIR_BAND: with the band widened the page would otherwise print a line the
        # drive is not applying). One expiry reads as the sentence the operator asked for --
        # "16 Oct is +7.8 pts over realised, the band is +5" -- and several say which is
        # the nearest to passing.
        rated = [(flt.vols[q.expiry].premium, q.expiry) for q in group
                 if flt.vols and q.expiry in flt.vols
                 and _finite(flt.vols[q.expiry].premium)]
        # An expiry the surface has NO reading for is refused by this stage too (FRIDAY-MODE
        # item 6), and it is said by name and apart from the rich ones: "no volatility reading
        # for 18 Dec" is a thin surface, not a price over the band, and the operator must be able
        # to tell the two apart.
        unmeasured = sorted({q.expiry for q in group if _is_unmeasured(flt.vols, q.expiry)})
        unread = (f"no volatility reading for "
                  f"{', '.join(f'{e:%d %b}' for e in unmeasured[:3])}"
                  + (f" and {len(unmeasured) - 3} more" if len(unmeasured) > 3 else "")
                  if unmeasured else None)
        if not rated:
            return unread
        premium, expiry = min(rated, key=lambda t: (t[0], t[1]))
        expiries = {e for _, e in rated}
        band = f"{flt.rich_band * 100:g}"
        head = "least rich: " if len(expiries) > 1 else ""
        sentence = (f"{head}{expiry:%d %b} is +{premium * 100:.1f} pts over realised, "
                    f"the band is +{band}")
        return f"{sentence}; {unread}" if unread else sentence
    if stage == "held":
        occs = sorted({q.occ_symbol for q in group})
        if not occs:
            return None
        shown = ", ".join(occs[:3]) + (f" and {len(occs) - 3} more" if len(occs) > 3 else "")
        return f"{shown} held"
    if stage == "cooloff":
        # Each contract with the reason and the time it is free again, the earliest first:
        # "until 10:41 ET (TSLA261014C00382500, sold for a profit)". `until` is the engine's
        # own wall-clock answer; absent, the sentence says only that it is cooling off.
        entries = []
        for q in group:
            c = flt.cooled.get(q.occ_symbol)
            until = getattr(c, "free_at", None)
            kind = {"profit": "sold for a profit", "loss": "closed at a loss"}.get(
                getattr(c, "kind", None), "just closed")
            entries.append((until, q.occ_symbol, kind))
        far = dt.datetime.max.replace(tzinfo=dt.UTC)
        entries.sort(key=lambda e: (not isinstance(e[0], dt.datetime),
                                    e[0] if isinstance(e[0], dt.datetime) else far, e[1]))
        until = entries[0][0]
        shown = ", ".join(f"{o}, {k}" for _, o, k in entries[:2])
        if len(entries) > 2:
            shown += f" and {len(entries) - 2} more"
        stamp = (f"until {until.astimezone(ET):%H:%M} ET "
                 if isinstance(until, dt.datetime) else "")
        return f"{stamp}({shown})"
    if stage == "decay":
        rated = [(flt.decay_per_day(q), q) for q in group
                 if _finite(flt.decay_per_day(q))]
        if not rated:
            return None
        rate, best = min(rated, key=lambda t: t[0])
        measured = not flt.decay_is_unreadable(best)
        if not measured and not rate > flt.decay_ceiling:
            # An unreadable theta is refused at any ceiling (DriveFilter.slow_enough), so a
            # charge under the ceiling must not read as though it had been compared and lost.
            return (f"theta unreadable, refused whatever the ceiling "
                    f"({flt.decay_ceiling:.0%} here)")
        return (f"{'slowest' if measured else 'theta unknown, charged'} {rate:.0%}/day "
                f"vs {flt.decay_ceiling:.0%}")
    if stage == "open":
        return f"{len(group)} quoted before the open"
    if stage == "delta":
        gaps = [(max(flt.delta_lo - abs(q.delta), abs(q.delta) - flt.delta_hi), q)
                for q in group if _finite(q.delta)]
        if not gaps:
            return None
        _, best = min(gaps, key=lambda t: t[0])
        return f"nearest {abs(best.delta):.2f} vs {flt.delta_lo:.2f}-{flt.delta_hi:.2f}"
    if stage == "liquidity":
        tally: dict[str, int] = {}
        for q in group:
            kind = liquidity_shortfall(q, cfg) or "liquidity"
            tally[kind] = tally.get(kind, 0) + 1
        words = {
            "no two-sided quote": "no two-sided quote",
            "premium under the floor": f"premium under ${float(cfg['min_premium']):.2f}",
            "spread over the limit":
                f"spread over {float(cfg['max_spread_fraction']):.0%}",
            "open interest under the floor":
                f"open interest under {float(cfg['min_open_interest']):.0f}",
        }
        return ", ".join(f"{words.get(k, k)} on {n}"
                         for k, n in sorted(tally.items(), key=lambda kv: -kv[1]))
    if stage in ("budget", "offered"):
        # One rule applied to the ask and to the offered price: what the contract costs
        # is the worse of the two, which is what the account would pay.
        costs: list[float] = []
        unusable = False
        for q in group:
            price = flt.price_of(q)
            if price is not None and not math.isfinite(price):
                unusable = True
                continue
            cost = max(q.ask, price) if price is not None and _finite(q.ask) else q.ask
            if _finite(cost):
                costs.append(cost)
        if not costs:
            return "an unusable offered price" if unusable else None
        return f"cheapest ${min(costs) * 100:,.0f} vs ${flt.budget:,.2f}"
    if stage == "cost":
        from tbot.compute.repricer import round_to_tick

        best_gate = None
        for q in group:
            friction = q.round_trip_friction()
            if friction is None or not math.isfinite(friction):
                continue
            price = flt.price_of(q)
            if price is None or not math.isfinite(price) or price <= 0.0:
                if not _finite(q.ask) or q.ask <= 0.0:
                    continue
                price = round_to_tick(float(q.ask), "up")
            gate = cost_gate(friction, price, cfg)
            if best_gate is None or friction < best_gate.friction:
                best_gate = gate
        if best_gate is None:
            return "friction unknown"
        return (f"lowest friction ${best_gate.friction:.2f} vs the "
                f"${best_gate.friction_ceiling:.2f} the gate admits")
    return None


def _alone_detail(flt: DriveFilter, stage: str, group: list[OptionQuote]) -> str | None:
    """The nearest miss among contracts ONLY ``stage`` refused: where the group is one
    kind of liquidity shortfall, its figure rather than a tally."""
    if stage != "liquidity":
        return _nearest_miss(flt, stage, group)
    cfg = flt.config
    kind = liquidity_shortfall(group[0], cfg)
    if kind == "spread over the limit":
        spreads = [q.spread_fraction for q in group if _finite(q.spread_fraction)]
        if spreads:
            return (f"tightest {min(spreads):.1%} vs "
                    f"{float(cfg['max_spread_fraction']):.0%}")
    if kind == "open interest under the floor":
        oi = [q.open_interest for q in group if _finite(q.open_interest)]
        if oi:
            return f"most {max(oi):,.0f} vs {float(cfg['min_open_interest']):.0f}"
    if kind == "premium under the floor":
        mids = [q.mid for q in group if q.mid is not None]
        if mids:
            return f"highest ${max(mids):.2f} vs ${float(cfg['min_premium']):.2f}"
    return None


def drive_funnel(snapshot: ChainSnapshot, reading: DriveReading, *,
                 asof: dt.date, config: dict,
                 vols: dict[dt.date, VolReading] | None = None,
                 budget: float | None = None,
                 offered: Callable[[OptionQuote], float | None] | None = None,
                 held: Collection[str] | None = None,
                 cooled_off: Mapping[str, object] | None = None,
                 float_in_force: float | None = None,
                 ) -> DriveFunnel | None:
    """Why :func:`select_contract` found nothing on this book: its own stages, counted.

    The arguments are ``select_contract``'s, and the stages are the same
    :class:`DriveFilter`'s, so ``survivors`` is the candidate set the selection would rank
    and an empty one is the selection's ``None``. ``None`` here when the drive does not fire
    or the book was refused whole (:func:`book_refusal`): those are not funnel questions, and
    the caller has its own sentence for each.

    **Every contract is judged on every stage until it has failed two**, which is what finds
    the rule that refused a contract alone. ``offered`` is therefore asked of contracts the
    selection never priced, so pass a pricing function with no side effects: the selection's
    own ``offered`` records what it was asked, and the refusal sentence reads that record.

    Read-only and bounded: one pass over the book, no network, no model, no order. A contract
    whose stages raise is counted as unreadable and the rest are still judged.
    """
    if not reading.fires or reading.direction not in ("up", "down"):
        return None
    if book_refusal(snapshot, reading) is not None:
        return None
    flt = DriveFilter.build(reading, asof=asof, config=config, vols=vols,
                            budget=budget, offered=offered, held=held, cooled_off=cooled_off,
                            float_in_force=float_in_force)

    removed: dict[str, list[OptionQuote]] = {s: [] for s in STAGES}
    alone: dict[str, list[OptionQuote]] = {s: [] for s in STAGES}
    survivors: list[OptionQuote] = []
    unreadable = 0
    for q in snapshot.quotes:
        try:
            failed = flt.refusals(q, limit=2)
        except Exception:
            unreadable += 1
            continue
        if not failed:
            survivors.append(q)
            continue
        removed[failed[0]].append(q)
        rules = {RULE_OF.get(s, s) for s in failed}
        if len(rules) == 1 and "side" not in rules:
            alone[next(iter(rules))].append(q)

    stages: list[FunnelStage] = []
    alive = len(snapshot.quotes) - unreadable
    for s in STAGES:
        group = removed[s]
        near = group if s == "side" else [q for q in group if flt.right_side(q)]
        stages.append(FunnelStage(
            stage=s, reached=alive, removed=len(group), left=alive - len(group),
            alone=len(alone[s]), detail=_nearest_miss(flt, s, near)))
        alive -= len(group)

    items: list[tuple[str, int, str | None]] = []
    for s in STAGES:
        group = alone[s]
        if not group:
            continue
        if s == "liquidity":
            kinds: dict[str, list[OptionQuote]] = {}
            for q in group:
                kinds.setdefault(liquidity_shortfall(q, flt.config) or "liquidity",
                                 []).append(q)
            for kind, qs in kinds.items():
                items.append((_SHORTFALL_NAME.get(kind, kind), len(qs),
                              _alone_detail(flt, s, qs)))
        else:
            items.append((_ALONE_NAME[s], len(group), _alone_detail(flt, s, group)))
    items.sort(key=lambda it: -it[1])          # stable: ties stay in stage order

    return DriveFunnel(
        right=flt.right, rows=len(snapshot.quotes), unreadable=unreadable,
        max_dte=flt.max_dte, budget=flt.budget, stages=tuple(stages),
        survivors=tuple(survivors), alone_items=tuple(items),
        rich_alone=tuple(alone["rich"]))


def rank_like_the_drive(quotes: Collection[OptionQuote]) -> list[OptionQuote]:
    """``quotes`` in the order :func:`select_contract` would take them: its own ranking, whole.

    Nearest expiry first, then the highest ``|delta|``, ties broken on the symbol the way
    ``max(..., key=(abs(delta), occ_symbol))`` breaks them -- the LAST symbol wins -- so the
    first element is exactly the contract ``select_contract`` returns from the same set
    (``tests/test_learn_rich_shadow.py::test_the_lifted_rank_one_was_not_what_the_drive_would_pick``
    holds the two together over a grid). Pure: nothing is mutated and nothing is priced.
    """
    by_symbol = sorted(quotes, key=lambda q: q.occ_symbol, reverse=True)
    return sorted(by_symbol, key=lambda q: (q.expiry, -abs(q.delta)))


# ------------------------------------------------------------------ the arms (LEARN-RICH-SHADOW 2)
ARMS: tuple[tuple[str, int, int | None], ...] = (
    ("N0", 1, None), ("L1", 5, 9), ("L2", 10, None))
"""``(arm, min DTE, max DTE)``. N0: the nearest legal expiry, whatever it is (the window stage
already holds DTE to 1..``max_dte``). L1: the nearest expiry with 5-9 DTE. L2: the nearest with
10 or more. Measured 14 Oct 2026 (a read-only replay of 12 recorded fire sessions): under the
$3.00 friction ceiling a 5-9 DTE contract was eligible in 2 of 12 fire sessions and a 10+ DTE one
in 0 of 12, so the drive only ever saw far-OTM 1-2 DTE tickets."""

ARM_COST_GATE = "COST_GATE"
ARM_SPREAD = "SPREAD"
ARM_RICH_SKIP = "RICH_SKIP"
ARM_NONE = "NONE"


@dataclass(frozen=True, slots=True)
class ArmCandidate:
    """A contract that passes every kept stage, with the lifted stages it would have failed."""

    quote: OptionQuote
    price: float
    """The limit the drive would have offered (the caller's pricing function), finite and > 0."""
    failed: tuple[str, ...]
    """Among :data:`ARM_COST_GATE`, :data:`ARM_SPREAD`, :data:`ARM_RICH_SKIP`, in that order;
    empty when the contract passes everything (then it is the drive's own kind of pick)."""


@dataclass(frozen=True, slots=True)
class ArmPick:
    arm: str
    candidate: ArmCandidate
    eligible: int
    """How many contracts of this arm's DTE range passed the kept stages (a pick is one of N)."""


@dataclass(frozen=True, slots=True)
class ArmResult:
    picks: tuple[ArmPick, ...]
    candidates: int
    """Contracts that passed every kept stage and could be priced, over every arm's range."""
    unpriced: int
    """Contracts that passed every kept stage and that the drive could not have priced."""
    unreadable: int


def arm_picks(snapshot: ChainSnapshot, reading: DriveReading, *, asof: dt.date, config: dict,
              vols: dict[dt.date, VolReading] | None = None,
              budget: float | None = None,
              priced: Callable[[OptionQuote], float | None] | None = None,
              held: Collection[str] | None = None,
              cooled_off: Mapping[str, object] | None = None,
              float_in_force: float | None = None) -> ArmResult | None:
    """The contract each arm would take on this book, with the cost gate, the spread rule and
    the rich-expiry skip LIFTED and every other stage kept.

    Kept, by the :class:`DriveFilter`'s own named tests: the expiry window, the decay ceiling,
    the side, the quote-after-open check, the delta band, liquidity (R3's own predicate
    ``passes_liquidity`` with ONLY its spread term removed: a two-sided quote, the premium floor
    and the open-interest floor still bind), the budget at the ask and at the offered price,
    the held exclusion and the re-buy cool-off. Lifted, and recorded when the contract would
    have failed them: the cost gate (R6's friction line), the spread rule and the rich skip.

    ``priced`` is the drive's final pricing step (``reprice`` then ``entry_limit`` under the
    drive's budget): a contract it prices ``None``, non-finite or non-positive is one the drive
    could not have bought and is counted, never given a number.

    Each arm takes, among its DTE range's candidates, the NEAREST expiry that has one, and in it
    the highest ``|delta|`` (ties on the symbol, the last wins), the drive's own walk. ``None``
    when the drive did not fire or the book was refused whole (:func:`book_refusal`).
    Pure and read-only: nothing is mutated and no order is built.
    """
    if not reading.fires or reading.direction not in ("up", "down"):
        return None
    if book_refusal(snapshot, reading) is not None:
        return None
    flt = DriveFilter.build(reading, asof=asof, config=config, vols=vols, budget=budget,
                            offered=priced, held=held, cooled_off=cooled_off,
                            float_in_force=float_in_force)
    spread_lifted = {**config, "max_spread_fraction": math.inf}
    found: list[ArmCandidate] = []
    unpriced = unreadable = 0
    for q in snapshot.quotes:
        try:
            if not (flt.in_window(q) and flt.right_side(q) and flt.quoted_since_open(q)
                    and flt.in_delta_band(q) and flt.slow_enough(q) and flt.fits_at_ask(q)
                    and flt.not_held(q) and flt.not_cooled_off(q)
                    and passes_liquidity(q, spread_lifted)):
                continue
            price = flt.price_of(q)
            if (price is None or isinstance(price, bool) or not math.isfinite(price)
                    or price <= 0.0):
                unpriced += 1
                continue
            if not flt.fits_at_offer(price):
                continue
            failed = []
            if not flt.clears_cost_gate(q, price):
                failed.append(ARM_COST_GATE)
            if not flt.liquid(q):
                failed.append(ARM_SPREAD)
            if not flt.not_rich(q):
                failed.append(ARM_RICH_SKIP)
            found.append(ArmCandidate(quote=q, price=float(price), failed=tuple(failed)))
        except Exception:
            unreadable += 1
    picks: list[ArmPick] = []
    for arm, lo, hi in ARMS:
        pool = [c for c in found
                if (c.quote.expiry - asof).days >= lo
                and (hi is None or (c.quote.expiry - asof).days <= hi)]
        if not pool:
            continue
        nearest = min(c.quote.expiry for c in pool)
        best = max((c for c in pool if c.quote.expiry == nearest),
                   key=lambda c: (abs(c.quote.delta), c.quote.occ_symbol))
        picks.append(ArmPick(arm=arm, candidate=best, eligible=len(pool)))
    return ArmResult(picks=tuple(picks), candidates=len(found), unpriced=unpriced,
                     unreadable=unreadable)
