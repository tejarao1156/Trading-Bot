"""The live signal desk: the lab's own direction generators, run for real.

``tbot.shadow_learning.research.lab_signals`` has six generators behind a uniform interface,
``reading_for(view, name, ...) -> ConfidenceReading | None`` --
``conviction``, ``momentum``, ``mean_reversion``, ``macd_cross``,
``negative_gamma`` and ``clock``. Until this module they had only ever run
inside the offline Strategy Lab. The opening drive is this bot's only live
strategy and it has traded nine times, ever; the news/chart desk has refused
683 cycles in a row for "no thesis" because the news floor is arithmetically
unreachable most days and the chart's own ``Regime.direction`` has no down
leg. This module widens the stream of real, graded observations the evidence
gate and the shadow-prediction loop need, independent of whether either of
those two paths has anything to say this cycle.

**Not a claim of edge.** Today's twelve-family sweep found none anywhere, and
``mean_reversion`` specifically measured *below* chance (40.0% against a
50.2% base, n=140). Nothing here is tuned to win; it is tuned to be gradable
-- separately, per signal, per direction -- which is what lets the evidence
gate find out whether any of it works.

**Five signals, not six.** ``clock`` is the one exclusion this desk makes,
and it is a *deliberate* one, not an oversight -- see :data:`LIVE_SIGNALS`.

**Money.** Every signal below, and its mirror, is paper-only. See
:mod:`tbot.compute.money_gate`, which this module shares with
:func:`tbot.shadow_learning.compute.opening_drive.read_drive` rather than asking the question
a second, different way. Treat that gate as the single most important thing
this module does.

**Same contract-selection path, not a second one.** Once a reading clears the
desk's own acting threshold, the candidate is scored through
:func:`tbot.compute.decision.rank_contracts` and
:func:`tbot.compute.decision.apply_volatility` -- the same functions, the
same call shape ``tbot.shadow_learning.research.lab.StrategyLab`` already uses for its own
books (``regime=None``, because every ``lab_signals`` reading already folds
the chart in where it is relevant, and scoring the chart again would count
one instrument's reading twice -- see ``lab_signals.conviction``'s own
docstring) -- and priced through the same repricer and the same
freshness-corrected entry limit the news path and the opening drive both use.
No second picker, no second pricer.

**No new sizing.** Quantity comes from
:func:`tbot.compute.decision.sized_for_level`, the same capability-ladder
scaling the news path and the opening drive already apply. The account-wide
caps -- 20 trades a day, 4 concurrent positions, a 95% exposure ceiling, $250
a contract -- are unchanged and untouched; six more proposers compete for the
same account through the same eighteen rules, nothing raises a second limit
beside them.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import logging
import math
from collections.abc import Mapping

from tbot.compute.conviction import INSTRUMENT_READ_BY
from tbot.compute.decision import apply_volatility, rank_contracts, sized_for_level
from tbot.compute.marketview import MarketView, entry_limit
from tbot.compute.money_gate import real_money_refusal
from tbot.compute.repricer import reprice
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.risk.cost_gate import cost_gate, passes_cost_gate
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.shadow_learning.research.lab_signals import (
    SIGNALS,
    SILENCE_ERROR,
    SILENCE_OFF,
    SILENCE_READ,
    reading_for,
    silence_reason,
)

log = logging.getLogger(__name__)

__all__ = ["LIVE_SIGNALS", "NO_CONTRACT_STAGES", "SIGNAL_CONFIG_KEYS", "DeskFate", "DeskShadowFault",
           "DeskShadowView", "DeskSilence", "propose_signal_desk"]


LIVE_SIGNALS: tuple[str, ...] = tuple(name for name in SIGNALS if name != "clock")
"""Every ``lab_signals`` generator this desk runs, in a stable order.

Stable so a cycle's candidates are reproducible from its inputs alone, and
derived from :data:`tbot.shadow_learning.research.lab_signals.SIGNALS` rather than typed out a
second time, so a signal added to the registry is added here automatically
and a name removed from it cannot go on being asked for.

**Why ``clock`` is not one of them.** ``reading_for`` raises unless ``clock``
is given a ``side`` -- by its own docstring, "a scheduled book's direction is
declared rather than read", so it has to arrive from the book -- and this
desk has no schedule to declare one from. The opening drive is already this
repository's clock-triggered strategy: a window, a direction taken from the
tape rather than asserted, a once-a-day durable log. Calling ``clock`` here
with an invented side would stand up a second, unguarded copy of that
strategy under a signal's name, and it would face a comparison its own
docstring says it must never face: ``lab_signals.CLOCK_READING`` (0.50) is
safe only because the lab's own scheduled books are scored at
``lab_gates.SCHEDULED``'s ``act_threshold=0.0`` -- "it cannot decide
anything... the product it feeds is compared against nothing". This desk
compares every signal to the real ``learning_act_threshold``, which is
exactly the comparison that reading was built to never face. Excluding it is
not picking a favourite among the six -- it is the one signal whose own
interface this desk cannot honestly call.
"""

SIGNAL_CONFIG_KEYS: dict[str, str] = {
    "conviction": "signal_desk_conviction_enabled",
    "momentum": "signal_desk_momentum_enabled",
    "mean_reversion": "signal_desk_mean_reversion_enabled",
    "macd_cross": "signal_desk_macd_cross_enabled",
    "negative_gamma": "signal_desk_negative_gamma_enabled",
}
"""Each live signal's own switch, spelled out as literal keys rather than
built with an f-string (``f"signal_desk_{name}_enabled"`` would have read
exactly as well at runtime). Two reasons, one of them enforced.

Enforced: ``test_every_config_key_is_either_read_or_listed_as_pending`` finds
a config key "read" by looking for it as a literal string constant in the
AST, and an f-string builds its value at run time, not parse time -- a
dynamically-built key is invisible to that check and five real switches would
have reported as declared and read nowhere.

Chosen beyond that: a typo in an f-string template silently reads every
signal's switch as the wrong key and nothing would say so, where a typo in
one line of this dict is a ``KeyError`` on the next cycle.
"""


@dataclasses.dataclass(frozen=True, slots=True)
class DeskShadowView:
    """One WHAT-IF view (DESK-SHADOW-BAR, 18 Nov 2026): the contract the desk would have picked
    for a view whose actable reading sits at or over the shadow bar and under the shared acting
    bar. A plain record. It is not an ``OrderIntent``: it has no leg, no side and no quantity, it
    is never returned by :func:`propose_signal_desk` and nothing that trades reads it."""

    tag: str
    direction: str
    reading_confidence: float
    """The signal's own raw claim, as ``readings_out`` records it."""
    actable: float
    """What the shared bar's comparison saw: the claim after the ladder ceiling and the chart cap."""
    score: float
    """The contract score at which the pick was actionable (``sig.confidence``): the number any
    bar between the shadow bar and the shared bar can be applied to offline."""
    quote: OptionQuote
    limit_price: float
    limit_basis: str | None
    limit_shift: float | None
    quote_age_s: float | None
    underlying_age_s: float | None


@dataclasses.dataclass(frozen=True, slots=True)
class DeskShadowFault:
    """A fault the what-if branch caught (it never raises into the desk). Travels in the same
    out-list as the views so the recorder counts it; the desk's note is unchanged."""

    tag: str
    cause: str


@dataclasses.dataclass(frozen=True, slots=True)
class DeskSilence:
    """Why one desk SIGNAL read nothing this cycle, or that it did read (S-C7, 21 Nov 2026). A plain record, staged in the
    same out-list as the what-if views and read by attribute: it has no leg, no side, no quantity and no contract, it is
    never returned by :func:`propose_signal_desk` and nothing that trades reads it. ``tag`` is the signal's own name
    (never a mirror's: a mirror is silent exactly when its parent is). ``silence_code`` is one of
    ``lab_signals.SILENCE_*`` / a reason code; ``silence_text`` carries the figure that said no."""

    tag: str
    silence_code: str
    silence_text: str


FATE_CLEARED_INTENT = "cleared_intent"
FATE_CLEARED_HELD = "cleared_held"
FATE_CLEARED_NO_CONTRACT = "cleared_no_contract"
FATE_CLEARED_PRICING_ERROR = "cleared_pricing_error"
FATE_UNDER_SHADOW_BAR = "under_shadow_bar"
FATE_NO_CONTRACT_PREFIX = "no_contract:"
FATE_STAGE_FAULT = "stage_fault"
"""The fates the desk itself decides (F10, 24 Nov 2026). The recorder decides the rest (a duplicate contract, an unreadable
view, a row written, updated, over the ceiling, displaced or failed). The closed set is
``tbot.storage.signal_silence.FATE_CODES``; this module may not import storage, so a test pins the two."""

NO_CONTRACT_STAGES: tuple[str, ...] = (
    "no_side_rows", "no_actionable_score", "over_cap", "unpriced", "limit_refused", "friction_unknown",
    "cost_gate_refused", "qty_zero")
"""How far a candidate got in :func:`_best_intent`, in the order of its checks, nearest first. The furthest stage any
candidate reached is the nearest miss and names the fate ``no_contract:<stage>``. A test pins this tuple to
``tbot.storage.signal_silence.NO_CONTRACT_STAGES``."""


@dataclasses.dataclass(frozen=True, slots=True)
class DeskFate:
    """What became of one directional desk reading, decided by the desk (F10, 24 Nov 2026). A plain record, staged in the same
    out-list as the what-if views and read by attribute: it has no leg, no side, no quantity and no contract, it is never
    returned by :func:`propose_signal_desk` and nothing that trades reads it. ``tag`` is the READING's own tag (a mirror is
    ``<name>_inverted``: a fate is per reading, not per signal). ``fate_code`` is one of the fates above or
    ``no_contract:<stage>``; ``fate_text`` carries the figure or the sentence that explains it. A reading whose what-if
    view was staged has no fate here: the recorder decides it."""

    tag: str
    fate_code: str
    fate_text: str


def propose_signal_desk(
    *,
    view: MarketView,
    rows: list,
    snapshot: ChainSnapshot,
    config: dict,
    cap: float,
    act_threshold: float,
    chart_cap: float,
    level,
    venue_is_remote: bool | None,
    readings_out: list | None = None,
    decision_features_out: list | None = None,
    last_fired: Mapping[str, tuple[dt.datetime, str]] | None = None,
    refire_min_gap_min: float = 0.0,
    shadow_bar: float | None = None,
    shadow_out: list | None = None,
) -> tuple[list[OrderIntent], str | None]:
    """Run every live signal once, independent of the news/chart thesis.

    ``rows`` is the identical candidate universe the news path is about to
    score (or has just refused) -- the desk's own affordable, liquid,
    in-band, decay-safe, non-event-kinked set -- passed in rather than
    recomputed, so the two paths cannot see two different books.

    Returns ``(intents, note)``. ``note`` is one short line naming what each
    signal read this cycle, for the same ``result.errors`` the desk already
    reports its refusals through -- see ``tbot.app._make_proposer``, which
    read as a wall of "no thesis" silence before this existed. ``None`` when
    the desk is switched off in configuration, so a silenced desk adds
    nothing to read.

    **Never raises.** A signal that throws is caught, logged, and treated as
    no reading, exactly the discipline the rest of the cycle already has
    ("a cycle never raises"); the caller wraps this function itself as a
    second line of the same defence, so a defect here can cost this desk's
    own candidates and nothing else this cycle proposes.

    ``last_fired`` is ``{tag: (filled_at, direction)}`` for this session's
    fills, and ``refire_min_gap_min`` the gap a same-direction re-fire of one
    tag must wait. Without it one RSI state was bought on three consecutive
    60-second cycles (2026-09-18 14:16/14:17/14:18, one contract, keys that
    differed only by a cent of limit) and the learning loop graded the three
    lots as three independent observations. A different direction is new
    information and is never held; ``None`` holds nothing.

    ``decision_features_out`` (SIGNAL-DESK-MAXIMAL-CAPTURE, 13 Nov 2026) collects one
    dict per directional reading this cycle -- the identical universe ``readings_out``
    already collects (every ``up``/``down`` reading, cleared or not), never a wider or
    narrower one -- keyed by the columns :func:`tbot.storage.signal_desk_features.
    record_signal_desk_decision_features` writes. ``quote_age_s``/``underlying_age_s`` on
    a row are filled in only if that tag actually produces a fired ``OrderIntent`` this
    cycle; otherwise they stay ``None``, matching that table's own "NULL when no intent
    fired" contract. ``None`` (the default) collects nothing, same as ``readings_out``.

    ``shadow_bar`` and ``shadow_out`` (DESK-SHADOW-BAR, 18 Nov 2026) are RECORD-ONLY. For a view
    that did not clear ``act_threshold`` and whose actable reading is at or over ``shadow_bar``
    (itself under ``act_threshold``), the contract the desk would pick at that lower bar is staged
    as a plain :class:`DeskShadowView` in ``shadow_out``. To price that pick the branch has
    ``_best_intent`` build an ``OrderIntent`` in memory, reads its quote, limit and ages, and
    DROPS it: it is never returned, never appended to ``intents``, never submitted. Nothing is
    added to the returned list, the note is unchanged, and the chart cap stays the one passed in.
    A fault in that branch (the pricing or the rotation of the staged views) is caught inside it
    and staged as a :class:`DeskShadowFault`, its traceback logged once per cause. Both
    parameters default to ``None``, which stages nothing. The bar is read by the caller, not here: a config
    key named in this module would join the strategy fingerprints (``promotion.PATH_KEYS``).

    **Why silent (S-C7, record only).** With ``shadow_out`` given, ONE :class:`DeskSilence` per signal per cycle is staged
    after the views (so the views keep their order): ``read`` when the signal had a reading, ``off`` when its switch is
    off, ``error`` when it raised, otherwise ``lab_signals.silence_reason``'s code and text for why it read nothing. A
    fault in the reason is caught and staged as an ``error`` entry; it never changes a reading, an intent or the note.

    **What became of each reading (F10, 24 Nov 2026, record only).** With ``shadow_out`` and ``shadow_bar`` given and the money
    gate shut (no refusal), every directional reading that is not staged as a what-if view gets ONE :class:`DeskFate`, staged
    after the silence entries: ``cleared_intent``, ``cleared_held``, ``cleared_no_contract``, ``cleared_pricing_error``,
    ``under_shadow_bar``, ``no_contract:<stage>`` (the furthest stage a candidate reached: :data:`NO_CONTRACT_STAGES`) or
    ``stage_fault``. A reading whose view was staged is decided by the recorder. Nothing here changes a reading, an intent or
    the note: ``_best_intent`` only appends a stage to the list it is given, and a fault in the record is swallowed.
    """
    if not bool(config.get("signal_desk_enabled", True)):
        return [], None

    gate_refusal = real_money_refusal(config, venue_is_remote=venue_is_remote)
    # The same default `Application._record_news` and `score_contract` use:
    # every `Level` has this property, so the fallback only covers a caller
    # passing no level -- and 1.0 there is exactly the behaviour before this
    # line existed, never a tighter one invented for the occasion.
    level_ceiling = float(getattr(level, "confidence_ceiling", 1.0))
    intents: list[OrderIntent] = []
    reports: list[str] = []
    staged_from = len(shadow_out) if shadow_out is not None else 0
    silence: list[DeskSilence] = []
    # F10: fates are decided only where the what-if views are staged (the same three conditions); a cycle with no shadow bar,
    # or a shut money gate, records none (the review says "none recorded", never zero).
    record_fates = shadow_out is not None and shadow_bar is not None and gate_refusal is None
    fates: list[DeskFate] = []

    for name in LIVE_SIGNALS:
        if not bool(config.get(SIGNAL_CONFIG_KEYS[name], True)):
            reports.append(f"{name}: off")
            silence.append(DeskSilence(name, SILENCE_OFF, f"switched off ({SIGNAL_CONFIG_KEYS[name]})"))
            continue
        for tag, invert in ((name, False), (f"{name}_inverted", True)):
            try:
                reading = reading_for(
                    view, name, invert=invert, chart_cap=chart_cap,
                    mean_reversion_rsi_low=float(config.get(
                        "signal_desk_mean_reversion_rsi_low", 30.0)),
                    mean_reversion_rsi_high=float(config.get(
                        "signal_desk_mean_reversion_rsi_high", 70.0)),
                    macd_cross_floor=float(config.get(
                        "signal_desk_macd_cross_floor", 0.20)))
            except Exception as exc:
                # Caught here, at the narrowest point, so one signal's defect
                # cannot be mistaken for another's and cannot cost the rest
                # of this loop -- the same reasoning
                # `tbot.app._agent_read`'s own call site applies to the model
                # layer, for the same underlying rule.
                log.exception("signal desk: %s raised; treated as no reading",
                             tag)
                reports.append(f"{tag}: error ({type(exc).__name__})")
                if not invert:
                    silence.append(DeskSilence(name, SILENCE_ERROR, f"the signal raised {type(exc).__name__}"))
                continue
            if reading is None:
                reports.append(f"{tag}: no view")
                if not invert and shadow_out is not None:
                    silence.append(_silence_entry(view, name, config=config, chart_cap=chart_cap))
                continue
            if not invert:
                silence.append(DeskSilence(name, SILENCE_READ, f"a {reading.direction} reading"))
            if reading.direction not in ("up", "down"):
                # `mean_reversion` and `macd_cross` cannot return this --
                # `opposite` maps every direction they emit onto its
                # opposite -- but `conviction` can, whenever `combine_paths`
                # itself reads "unclear", and defending the read rather than
                # trusting the caller is the same rule every other consumer
                # of a `ConfidenceReading` already follows.
                reports.append(f"{tag}: {reading.direction}")
                continue
            # The capability ladder's ceiling binds every signal, not just the
            # one that happens to inherit it. `rank_contracts` caps a score at
            # `reading.ceiling`, and only `conviction` carried the level's:
            # it copies `view.reading`, which `build_view` stamps. momentum
            # and negative_gamma (`chart_only_reading`), mean_reversion and
            # macd_cross (`explain`) all defaulted to 1.0. Measured at
            # L3_REDUCED, RSI 88: conviction scored 0.6911 and momentum,
            # mean_reversion and both mirrors 0.8146 -- the L4 number -- so
            # a degraded cycle acted where the ladder had said not to.
            # Lowered, never raised: a reading already under the ceiling is
            # untouched, and at L4_FULL the ceiling is 1.0. `cleared` is held
            # to the same number because it becomes `signal_reading.acted_on`:
            # a reading the ceiling barred from acting was not acted on. The
            # recorded confidence stays the signal's own, uncapped claim.
            if float(getattr(reading, "ceiling", 1.0)) > level_ceiling:
                reading = dataclasses.replace(reading, ceiling=level_ceiling)
            actable = _actable(reading, chart_cap=chart_cap)
            cleared = actable >= act_threshold
            # Report the number `cleared` was actually computed from, not
            # `reading.confidence` -- the signal's raw, uncapped claim. A
            # chart-carried reading (momentum, negative_gamma) can sit above
            # the bar on its raw confidence while the chart cap (at most
            # 0.8x the bar with live money) holds its actable value under
            # it, so the desk used to log "momentum: up 0.61 (<0.40)": a
            # number above the bar, printed as if it were below it. Print
            # `actable`, the number the "(<act_threshold)" suffix actually
            # describes. `cleared`, and every intent below, is unchanged.
            reports.append(
                f"{tag}: {reading.direction} {actable:.2f}"
                + ("" if cleared else f" (<{act_threshold:.2f})"))
            # Every reading is a testable claim, and the ones BELOW the acting
            # threshold are the bulk of them. Collected here -- an out-parameter
            # rather than a changed return, so no caller has to be touched and
            # there is still exactly one place a reading is produced. The
            # recorder grades these against the underlying; it never trades
            # them, and `tbot.storage.signal_reading` keeps them in their own
            # table so a graded reading can never be mistaken for a fill.
            # `readings_out` still records `reading.confidence`, the raw,
            # uncapped claim -- unaffected by this report-line fix, per this
            # function's own contract above.
            if readings_out is not None:
                readings_out.append(
                    (tag, reading.direction, float(reading.confidence),
                     bool(cleared)))
            feature_row: dict | None = None
            if decision_features_out is not None:
                feature_row = _decision_feature_row(tag, reading, view)
                decision_features_out.append(feature_row)
            if not cleared:
                # RECORD-ONLY (DESK-SHADOW-BAR): a view under the shared bar may leave a plain
                # what-if record. Never an intent, and never while the money gate is shut.
                if (shadow_out is not None and shadow_bar is not None
                        and gate_refusal is None):
                    _stage_shadow_view(
                        reading, actable=actable, tag=tag, into=shadow_out,
                        shadow_bar=shadow_bar, act_threshold=act_threshold,
                        rows=rows, view=view, snapshot=snapshot, config=config, cap=cap,
                        chart_cap=chart_cap, level=level, fates_out=fates)
                continue
            held = _refire_held(tag, reading.direction, now=view.now,
                                last_fired=last_fired,
                                min_gap_min=refire_min_gap_min)
            if held is not None:
                reports[-1] += f" (held: {held})"
                if record_fates:
                    _note_fate(fates, tag, FATE_CLEARED_HELD, held)
                continue
            if gate_refusal is not None:
                # Read, reported, and stopped here -- never silently, and
                # never by building the intent and discarding it, which
                # would leave a paper-only signal's belief indistinguishable
                # from a decision this process actually took.
                continue
            why: list | None = [] if record_fates else None
            try:
                intent = _best_intent(
                    reading, tag=tag, rows=rows, view=view, snapshot=snapshot,
                    config=config, cap=cap, act_threshold=act_threshold,
                    chart_cap=chart_cap, level=level, why_out=why)
            except Exception as exc:
                log.exception(
                    "signal desk: %s raised while pricing; treated as no "
                    "candidate", tag)
                reports.append(f"{tag}: pricing error ({type(exc).__name__})")
                if record_fates:
                    _note_fate(fates, tag, FATE_CLEARED_PRICING_ERROR, type(exc).__name__)
                continue
            if intent is None and record_fates:
                stage, why_text = _nearest_miss(why)
                _note_fate(fates, tag, FATE_CLEARED_NO_CONTRACT if stage else FATE_STAGE_FAULT,
                           f"{stage}: {why_text}" if stage else why_text)
            if intent is not None:
                if record_fates:
                    _note_fate(fates, tag, FATE_CLEARED_INTENT, "an intent was built and goes to the engine's rules")
                intents.append(intent)
                # Only a tag that actually fired an order this cycle has a real
                # quote/underlying age to report -- every other row (not cleared,
                # held, money-gated, or no priceable candidate) stays NULL, which
                # is "unknown", not "zero seconds old". The same dict object
                # already sitting in `decision_features_out`, updated in place
                # rather than appended again, so this reading keeps its one row.
                if feature_row is not None:
                    feature_row["quote_age_s"] = intent.quote_age_s
                    feature_row["underlying_age_s"] = intent.underlying_age_s

    intents = _rotated(intents, now=view.now)
    if shadow_out is not None:
        _rotate_staged(shadow_out, staged_from, now=view.now)
        if gate_refusal is None:
            _stage_silence(shadow_out, silence)
            _stage_fates(shadow_out, fates)
    prefix = "signal desk"
    if gate_refusal is not None:
        prefix += f" (paper-only, money-gated: {gate_refusal})"
    note = f"{prefix}: " + "; ".join(reports) if reports else None
    return intents, note


def _actable(reading, *, chart_cap: float) -> float:
    """The confidence ``score_contract`` can actually act on for this reading.

    The ladder's ceiling, and -- for a reading whose instrument is the chart --
    the chart cap, which ``combine_paths`` applies through
    ``held_under_chart_cap`` before anything is ranked. The desk used to clear
    on the raw number: with live money the cap is at most 0.8 of the bar
    (0.32 against 0.40), so momentum and negative_gamma, both chart reads,
    were reported and recorded as having cleared (`signal_reading.acted_on`
    7 of 7) while no contract they scored could ever be actionable.
    """
    value = min(float(reading.confidence),
                float(getattr(reading, "ceiling", 1.0)))
    carried = getattr(reading, "carried_by", "news") or "news"
    if INSTRUMENT_READ_BY.get(carried, carried) == "chart":
        cap = float(chart_cap)
        if not math.isfinite(cap) or cap <= 0.0:
            return 0.0              # `combine_paths` refuses outright here
        value = min(value, cap)
    return value


def _decision_feature_row(tag: str, reading, view: MarketView) -> dict:
    """One ``signal_desk_decision_features`` row for this reading, at this decision instant.

    Field-for-field against ``schema.sql``'s own comment on
    ``signal_desk_decision_features``: ``why`` is ``reading.reasons`` joined when there are
    any, else ``reading.meaning`` (the band's own stock sentence) -- the same
    "; ".join(...) convention this repository already uses for a reasons list (e.g.
    ``tbot.shadow_learning.learning.shadow_auto_promotion``). The chart columns come from
    ``view.chart`` and are all ``None`` together when the chart could not be read this
    cycle (``view.chart is None``) -- never a fabricated 0.0 RSI or "unknown" string
    standing in for a real reading that was never taken. ``quote_age_s``/``underlying_age_s``
    are left for the caller to fill in only if this tag fires a real ``OrderIntent`` --
    unknown here, not zero, because at this point in the loop no order has been priced.
    """
    chart = view.chart
    reasons = list(reading.reasons) if reading.reasons else []
    why = "; ".join(reasons) if reasons else reading.meaning
    return {
        "signal_name": tag,
        "direction": reading.direction,
        "confidence": float(reading.confidence),
        "why": why,
        "reasons": reasons,
        "blockers": list(reading.blockers) if reading.blockers else [],
        "carried_by": reading.carried_by,
        "chart_rsi": None if chart is None else chart.rsi,
        "chart_macd_line": None if chart is None else chart.macd_line,
        "chart_macd_signal": None if chart is None else chart.macd_signal,
        "chart_macd_histogram": None if chart is None else chart.macd_histogram,
        "chart_momentum": None if chart is None else chart.momentum.value,
        "chart_extension": None if chart is None else chart.extension.value,
        "chart_just_crossed": None if chart is None else chart.just_crossed,
        "chart_bars_used": None if chart is None else chart.bars_used,
        "gamma_regime": view.gamma.regime.value,
        "gamma_flip": view.gamma.flip,
        "net_gex": view.gamma.net_gex,
        "quote_age_s": None,
        "underlying_age_s": None,
    }


def _refire_held(tag: str, direction: str, *, now: dt.datetime,
                 last_fired: Mapping[str, tuple[dt.datetime, str]] | None,
                 min_gap_min: float) -> str | None:
    """Why this tag may not fire again yet, or ``None`` if it may.

    Same rule as ``OpeningDriveLog.blocked``: firing again on the same reading
    is not a second observation, it is the first one in double size. A fill in
    the other direction is new information and is never held.
    """
    if not last_fired or min_gap_min <= 0.0:
        return None
    prior = last_fired.get(tag)
    if prior is None:
        return None
    at, prior_direction = prior
    if prior_direction != direction:
        return None
    try:
        since = (now - at).total_seconds() / 60.0
    except (TypeError, ValueError):
        # A stamp that cannot be compared cannot be shown to be old enough.
        return "the last fill's time cannot be compared with this cycle's"
    if since < min_gap_min:
        return (f"filled {direction} {since:.0f}m ago; a re-entry on the same "
                f"reading needs {min_gap_min:.0f}m")
    return None


def _rotated(intents: list[OrderIntent], *, now: dt.datetime) -> list[OrderIntent]:
    """This cycle's intents with the signal order rotated by the minute.

    Two tags that agree pick the same contract at the same limit, and the
    engine's per-tick dedupe keeps the FIRST -- which was always the earlier
    name in ``LIVE_SIGNALS``, so a later tag collected fills only on cycles its
    predecessors were silent and its graded record measured list position,
    not merit. Rotated deterministically on the clock, so a cycle is still
    reproducible from its inputs and a mirror stays beside its parent.
    """
    if len(intents) < 2:
        return intents
    n = len(LIVE_SIGNALS)
    try:
        offset = int(now.timestamp() // 60) % n
    except (AttributeError, TypeError, ValueError, OverflowError):
        return intents
    rank = {name: (i - offset) % n for i, name in enumerate(LIVE_SIGNALS)}

    def key(intent: OrderIntent) -> int:
        tag = str((intent.meta or {}).get("strategy", ""))
        return rank.get(tag.removesuffix("_inverted"), n)

    return sorted(intents, key=key)


_logged_shadow_causes: set[str] = set()
"""Fault causes the what-if branch has already logged a traceback for, in this process: once per
cause (the type of the exception), like the recorder's own ``_logged_causes``. A persistent fault
logged one traceback per failing view per cycle, about three a minute all day."""


def _silence_entry(view: MarketView, name: str, *, config: dict, chart_cap: float) -> DeskSilence:
    """The reason one signal read nothing. Never raises: a fault in the reason is logged once per cause and staged as
    an ``error`` entry (a fault in the record is not the rule saying no) and costs nothing the desk decides."""
    try:
        code, text = silence_reason(
            view, name, chart_cap=chart_cap,
            mean_reversion_rsi_low=float(config.get("signal_desk_mean_reversion_rsi_low", 30.0)),
            mean_reversion_rsi_high=float(config.get("signal_desk_mean_reversion_rsi_high", 70.0)))
    except Exception as exc:
        _log_shadow_fault("silence " + name, exc, kind="silence")
        return DeskSilence(name, SILENCE_ERROR, f"the reason could not be read: {type(exc).__name__}")
    return DeskSilence(name, code, text)


def _stage_silence(into: list, silence: list[DeskSilence]) -> None:
    """Stage this cycle's silence entries after the what-if views. Never raises: a list that cannot grow costs the
    record only."""
    with contextlib.suppress(Exception):
        into.extend(silence)


def _stage_fates(into: list, fates: list[DeskFate]) -> None:
    """Stage this cycle's fates after the silence entries (and so after the what-if views, which keep their order). Never
    raises: a list that cannot grow costs the record only."""
    with contextlib.suppress(Exception):
        into.extend(fates)


def _note_fate(fates: list, tag: str, code: str, text: object) -> None:
    """Add one :class:`DeskFate`. Never raises: a fault in the record is not a fault of the desk."""
    with contextlib.suppress(Exception):
        fates.append(DeskFate(tag=str(tag), fate_code=str(code), fate_text=str(text)[:200]))


def _why(why_out: list, stage: str, template: str = "", *args: object) -> None:
    """Note one stage a candidate failed at, with its sentence (``template`` filled with ``args``). Never raises: a sentence
    that cannot be built is left empty and the stage is still noted. Called only while a list is being kept."""
    try:
        detail = template.format(*args)[:160]
    except Exception:
        detail = ""
    with contextlib.suppress(Exception):
        why_out.append((stage, detail))


def _nearest_miss(why: list | None) -> tuple[str | None, str]:
    """The furthest stage any candidate reached (the nearest miss) and its sentence. ``None`` for the stage when none was
    noted: every way out of :func:`_best_intent` with no contract notes one, so an empty list is a fault of the record, and
    the caller files it as ``stage_fault``, never as a stage it did not see."""
    best: tuple[int, str, str] | None = None
    for item in why or ():
        try:
            stage, detail = item
            rank = NO_CONTRACT_STAGES.index(stage)
        except (TypeError, ValueError):
            continue
        if best is None or rank > best[0]:
            best = (rank, stage, str(detail))
    if best is None:
        return None, "no stage was recorded for a pick that found no contract"
    return best[1], best[2]


def _rotate_staged(shadow_out: list, start: int, *, now: dt.datetime) -> None:
    """Rotate this call's staged views (``shadow_out[start:]``) by the clock. Never raises: the
    rotation runs inside the desk every cycle, so a fault here keeps the views in the order they
    were staged and stages a :class:`DeskShadowFault`; it can never cost the desk its cycle."""
    try:
        if len(shadow_out) > start + 1:
            # The same clock rotation the real intents get, so a later tag is not always the one
            # that loses a collision on `(cycle_at, occ_symbol)` when the rows are written.
            shadow_out[start:] = _rotated_views(shadow_out[start:], now=now)
    except Exception as exc:
        _log_shadow_fault("rotation", exc)
        with contextlib.suppress(Exception):
            shadow_out.append(DeskShadowFault(tag="(rotation)",
                                              cause=f"{type(exc).__name__}: {exc}"[:200]))


def _log_shadow_fault(what: str, exc: Exception, *, kind: str | None = None) -> None:
    """Log a what-if branch fault with its traceback once per cause (the step, ``kind``, and the
    exception's type); later ones at DEBUG."""
    cause = f"{kind or what}:{type(exc).__name__}"
    if cause not in _logged_shadow_causes:
        _logged_shadow_causes.add(cause)
        log.exception("signal desk: the what-if branch (%s) raised; the desk is unaffected, and "
                      "this cause is not logged again at this level", what)
    else:
        log.debug("signal desk: the what-if branch (%s) raised again: %s", what, exc)


def _rotated_views(views: list, *, now: dt.datetime) -> list:
    """This cycle's what-if views with the signal order rotated by the minute: the rule
    :func:`_rotated` applies to real intents, on the view's tag. A parent stays beside its mirror
    and the order is reproducible from the clock alone."""
    if len(views) < 2:
        return views
    n = len(LIVE_SIGNALS)
    try:
        offset = int(now.timestamp() // 60) % n
    except (AttributeError, TypeError, ValueError, OverflowError):
        return views
    rank = {name: (i - offset) % n for i, name in enumerate(LIVE_SIGNALS)}
    return sorted(views, key=lambda v: rank.get(str(getattr(v, "tag", "")).removesuffix("_inverted"), n))


def _stage_shadow_view(reading, *, actable: float, tag: str, into: list, shadow_bar: float,
                       act_threshold: float, rows: list, view: MarketView,
                       snapshot: ChainSnapshot, config: dict, cap: float, chart_cap: float,
                       level, fates_out: list | None = None) -> None:
    """Stage one what-if view, or nothing. RECORD-ONLY and never raises.

    Stages only when ``shadow_bar <= actable < act_threshold`` and ``shadow_bar < act_threshold``,
    so the shadow bar can only ADD records under the shared bar and can never change which real
    intents exist. The contract is picked by :func:`_best_intent` unchanged (the same side filter,
    R6 line, ranking, pricing and cost gate) with the shadow bar as its one ``act_threshold``, so
    the bar reaches both comparisons that matter: ``rank_contracts`` and ``apply_volatility``.
    ``chart_cap`` is the caller's, untouched. The intent ``_best_intent`` builds is read for its
    quote, limit and ages and dropped.

    ``fates_out`` (F10, record only): when a list is given, a reading that stages NO view leaves one :class:`DeskFate` in it
    (``under_shadow_bar``, ``no_contract:<stage>`` or ``stage_fault``); a staged view leaves none, because the recorder
    decides what became of it. ``None`` (every caller before F10) keeps the function exactly as it was.
    """
    try:
        if not (math.isfinite(shadow_bar) and math.isfinite(act_threshold)
                and shadow_bar < act_threshold and shadow_bar <= actable < act_threshold):
            if fates_out is not None:
                _note_fate(fates_out, tag, FATE_UNDER_SHADOW_BAR,
                           f"the actable reading {actable:.3f} is not between the shadow bar {shadow_bar:.3f} "
                           f"and the act bar {act_threshold:.3f}")
            return
        why: list | None = [] if fates_out is not None else None
        intent = _best_intent(
            reading, tag=tag, rows=rows, view=view, snapshot=snapshot, config=config,
            cap=cap, act_threshold=shadow_bar, chart_cap=chart_cap, level=level, why_out=why)
        if intent is None:
            if fates_out is not None:
                stage, why_text = _nearest_miss(why)
                _note_fate(fates_out, tag, FATE_NO_CONTRACT_PREFIX + stage if stage else FATE_STAGE_FAULT, why_text)
            return
        meta = intent.meta or {}
        shift = meta.get("limit_shift")
        into.append(DeskShadowView(
            tag=tag, direction=str(reading.direction),
            reading_confidence=float(reading.confidence), actable=float(actable),
            score=float(meta["confidence"]), quote=intent.legs[0].quote,
            limit_price=float(intent.limit_price),
            limit_basis=None if meta.get("limit_basis") is None else str(meta["limit_basis"]),
            limit_shift=None if shift is None else float(shift),
            quote_age_s=intent.quote_age_s, underlying_age_s=intent.underlying_age_s))
    except Exception as exc:
        _log_shadow_fault("pricing " + tag, exc, kind="pricing")
        with contextlib.suppress(Exception):       # a list that cannot grow costs the record only
            into.append(DeskShadowFault(tag=tag, cause=f"{type(exc).__name__}: {exc}"[:200]))
        if fates_out is not None:
            _note_fate(fates_out, tag, FATE_STAGE_FAULT, f"{type(exc).__name__}: {exc}")


def _best_intent(reading, *, tag: str, rows: list, view: MarketView,
                 snapshot: ChainSnapshot, config: dict, cap: float,
                 act_threshold: float, chart_cap: float, level,
                 why_out: list | None = None) -> OrderIntent | None:
    """This signal's one candidate this cycle, or ``None``.

    ``why_out`` (F10, record only): when a list is given, every way out with no contract, and every candidate dropped on the
    way, appends ``(stage, sentence)`` to it (:data:`NO_CONTRACT_STAGES`). It is only appended to; no return value, no
    comparison and no order of evaluation depends on it, and ``None`` (every caller before F10) does nothing.

    Only the side the reading actually expresses is ranked. ``rank_contracts``
    alone does not exclude the other side -- ``score_contract``'s flow factor
    merely penalises it (0.35, "a P does not express a up view") -- and at an
    exploring bar that penalty is not fatal. ``tbot.shadow_learning.research.lab.StrategyLab``
    measured exactly this on 2026-09-08: without the filter, a book and its
    own mirror both held calls *and* puts, and "the pair -- the thing that
    makes an inverted book interpretable -- measured nothing." The filter is
    applied here for the identical reason it is applied there, against
    ``rows`` rather than a second copy of the affordability walk -- "rank
    only what you can buy."
    """
    want = "C" if reading.direction == "up" else "P"
    # R6's friction line is applied BEFORE the ranking, like the side and like every other
    # hard constraint (QUICK-PROFIT-2, F3). `rows` normally arrives already cut on it by
    # the candidate universe; this is the desk holding itself to the same line whatever it
    # is handed, because the line it ranks beside is the one R6 refuses on afterwards and a
    # ranked-then-refused contract spends the signal's one candidate on a certain refusal.
    # `passes_cost_gate` is the very arithmetic R6 runs (`tbot.risk.cost_gate`).
    side_rows = [r for r in rows if r.right == want
                 and passes_cost_gate(r.friction, r.ask, config)]
    if not side_rows:
        if why_out is not None:
            _why(why_out, "no_side_rows",
                 "none of {} candidate contracts is a {} that passes the cost gate and the cap",
                 len(rows), "call" if want == "C" else "put")
        return None

    signals = rank_contracts(side_rows, reading, regime=None, data=view.accuracy,
                             chart_cap=chart_cap, act_threshold=act_threshold)
    signals = apply_volatility(signals, view.vols, act_threshold=act_threshold)

    now, asof = view.now, view.asof
    any_actionable = False
    for sig in signals:
        if not sig.is_actionable:
            continue
        any_actionable = True
        quote = view.quote(sig.row.occ_symbol)
        if quote is None or quote.ask * 100.0 > cap:
            if why_out is not None:
                if quote is None:
                    _why(why_out, "unpriced", "no quote for the ranked contract")
                else:
                    _why(why_out, "over_cap", "the ask {:.2f} x 100 is over the cap {:.0f}", quote.ask, cap)
            continue
        rp = reprice(quote, surface=view.surface, live_spot=snapshot.spot,
                     asof=asof, staleness_s=snapshot.data_age_s, now=now)
        if rp is None:
            if why_out is not None:
                _why(why_out, "unpriced", "the repricer gave no fair value")
            continue
        # `entry_limit`, not the repricer's own `marketable_limit` alone --
        # the freshness-corrected limit the news path and the opening drive
        # both price against, so a book 900 seconds behind a moved market
        # cannot leave this desk's orders resting short. See
        # `marketview.entry_limit` and `_opening_drive_intents`.
        el = entry_limit(rp, view.mark(quote.occ_symbol), max_cost=cap)
        if el is None:
            if why_out is not None:
                _why(why_out, "limit_refused", "the market asks above fair value")
            continue      # the market is asking above fair value
        friction = quote.round_trip_friction()
        if friction is None:
            if why_out is not None:
                _why(why_out, "friction_unknown", "the round-trip friction is not known")
            continue
        # On the limit this order will really carry (shifted or rounded up), and the next
        # ranked candidate is tried when it does not clear. The pre-rank cut used a LOWER
        # bound of this limit, so this should never remove what the cut admitted; it is here
        # so that the line R6 refuses on is checked against the real order and not only
        # against its bound -- defence in depth, not a second ranking.
        if not cost_gate(friction, el.price, config).ok:
            if why_out is not None:
                _why(why_out, "cost_gate_refused", "friction {:.2f} on a limit of {:.2f} fails the cost gate",
                     friction, el.price)
            continue
        qty = sized_for_level(sig.quantity, level)
        if qty <= 0:
            if why_out is not None:
                _why(why_out, "qty_zero", "the capability level sizes the order to zero")
            continue
        return OrderIntent(
            legs=[Leg(quote=quote, side=Side.BUY)],
            quantity=qty,
            limit_price=el.price,
            submitted_at=now,
            profit_target=friction * config["target_friction_multiple"],
            # Worse of the book's declared age and any venue stamp on
            # THIS contract, so `r9_quote_freshness` gates on a measured
            # number where one exists. See `ChainSnapshot.quote_age_for`.
            quote_age_s=snapshot.quote_age_for(quote),
            # `underlying_age_s` is `snapshot.data_age_s` by construction --
            # see `tbot.app.underlying_age_s`, whose own body reads it and
            # nothing else -- read directly here so this module needs
            # neither the dashboard state nor the engine's clock it exists
            # to future-proof.
            underlying_age_s=snapshot.data_age_s,
            meta={
                # Tagged the way the opening drive tags itself: `strategy`
                # for the per-contract research record
                # (`tbot.storage.roundtrips`), and `event_class` +
                # `carried_by` together, because `calibration.calibrate`
                # grades `path_performance` by `carried_by` and
                # `class_direction` by `event_class` -- two different
                # dictionaries, both keyed off what this desk writes here.
                # The mirror gets its own tag rather than the parent's: a
                # rule and the rule it is testing against are two different
                # hypotheses, and averaging their outcomes into one bucket
                # would hide exactly the "reliably wrong" case this desk
                # exists to find.
                "strategy": tag,
                "event_class": tag,
                "carried_by": tag,
                "limit_basis": el.basis,
                "limit_recorded": el.recorded,
                "limit_shift": el.shift,
                # The confidence the desk ACTED on -- the scored,
                # volatility-weighted `sig.confidence` that made the contract
                # actionable -- exactly as the news path, the opening drive and
                # the lab books record theirs. It used to be the raw reading,
                # so `record_decision` and the learning loop's calibration
                # bands put desk trades on a different, higher scale (0.76
                # recorded against 0.7151 scored). The reading stays, named.
                "confidence": sig.confidence,
                "reading_confidence": reading.confidence,
                "agreement": sig.agreement,
                "headline": f"signal desk: {tag} reads {reading.direction} "
                           f"{reading.confidence:.2f}",
                "repriced": {quote.occ_symbol: rp.theo},
                # `vega_known`, not a bare `quote.vega`. `attribution.attribute`
                # guards on `None` and only on `None`, so a placeholder zero is
                # attributed as a confident $0.00 volatility leg -- and that term
                # selects `primary_cause` and writes the lesson the calibrator
                # reads. Unknown is not zero.
                # and `iv_known` one line below, for the same reason:
                # `iv_in` is guarded on None and only on None.
                "greeks": {"delta": quote.delta, "theta": quote.theta,
                           "vega": quote.vega if quote.vega_known else None,
                           "iv": quote.iv if quote.iv_known else None},
                "factors": {"signal_desk": sig.confidence},
            },
        )
    if why_out is not None and not any_actionable:
        _why(why_out, "no_actionable_score", "{} contract(s) ranked, none actionable at the bar {:.2f}",
             len(signals), act_threshold)
    return None
