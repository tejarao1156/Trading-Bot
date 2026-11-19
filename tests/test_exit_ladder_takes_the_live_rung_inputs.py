"""LEARNING-LOOP T1.4 part A: the replay ladder could not act on four live rungs.

``ExitLadder.observe`` called :func:`tbot.risk.exits.should_exit` without a
printed bid, a peak bid, the give-back step or the MACD/RSI verdict, and
without the quote's age, so the quick-profit, give-back, MACD/RSI and
loser-cut rungs never acted in any replay. A ``long_term`` lot could not run
its own exit at all: ``should_exit`` has an unconditional overnight flatten.

Every test here is named after the mistake. The ones that name a missing
keyword argument fail before the change with ``TypeError: observe() got an
unexpected keyword argument``; the others fail on the assertion that the rung
fired. The "defaults" tests pass both before and after the change and exist to
hold the old results byte for byte (proved by mutation: forwarding the quote's
age unconditionally turns the quick-profit golden red).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace

import pytest

import tbot.research.intraday_exit_replay as replay_mod
import tbot.risk.exits as live_exits
from tbot.paper_trading.compute.long_term import LongTermProfile, profile_from_config
from tbot.risk import loser_cut
from tbot.risk.exit_arms import giveback_step
from tbot.risk.exits import ExitRules, MacdRsiExitVerdict


@dataclass(frozen=True, slots=True)
class _Q:
    bid: float | None
    mid: float | None


T0 = dt.datetime(2026, 9, 22, 14, 30, tzinfo=dt.UTC)        # 10:30 ET, a Tuesday
OCC = "TSLA260925C00380000"
EXPIRY = dt.date(2026, 9, 25)
FAR_EXPIRY = dt.date(2026, 11, 20)
LONG_OCC = "TSLA261120C00400000"

LT_CONFIG = {
    "long_term_take_profit_fraction": 0.15, "long_term_stop_fraction": 0.20,
    "long_term_max_hold_days": 45, "long_term_event_flatten_lead_days": 3,
    # LONG-TERM-SAME-DAY (18 Nov 2026): these tests observe a lot for days and weeks to prove which
    # inputs reach `decide` (the 45-day ceiling, the event flatten). With the rule on (its paper
    # default) every such lot is sold at the first fresh bid of the next day, so they pin the
    # rollback row, the old overnight carry. The new rule has its own tests.
    "long_term_same_day_only": False,
}
"""The long_term dials the tests assume, written out. Reading the host's own
settings instead would let a ``TBOT_*`` override there move a test."""


def _at(minutes: float) -> dt.datetime:
    return T0 + dt.timedelta(minutes=minutes)


def _ladder(entry: float = 1.00, *, expiry: dt.date = EXPIRY, occ: str = OCC,
            decide_fn=None, **rule_overrides) -> replay_mod.ExitLadder:
    rules = replace(ExitRules(), **rule_overrides)
    extra = {} if decide_fn is None else {"decide_fn": decide_fn}
    return replay_mod.ExitLadder(entry_price=entry, opened_at=T0, expiry=expiry,
                                 occ_symbol=occ, rules=rules, **extra)


def _q(bid: float, spread: float = 0.02) -> _Q:
    return _Q(bid=bid, mid=round(bid + spread / 2.0, 4))


# ------------------------------------------------------------ the quick profit
def test_the_replay_never_passed_a_printed_bid_so_the_quick_profit_rung_never_fired():
    """Paid $1.00, bid $1.15: +$15 against a $12 tier, +15% against a +50% target.

    Only the quick-profit rung sells that lot. The ladder never gave
    ``should_exit`` the quote's age or the printed bid, and the rung withholds
    itself on an unknown age, so in every replay it was a rung that existed and
    never acted.
    """
    old_way = _ladder(quick_profit_enabled=True)
    old_way.observe(T0, _q(1.00))                          # the fill's own observation
    step = old_way.observe(_at(1), _q(1.15), quote_age_s=5.0)
    assert not step.decided, "the old call shape must keep its old answer"

    ladder = _ladder(quick_profit_enabled=True)
    ladder.observe(T0, _q(1.00))
    step = ladder.observe(_at(1), _q(1.15), quote_age_s=5.0, printed_bid=1.15)
    assert step.decided and step.reason == "quick_profit", step
    filled = ladder.observe(_at(2), _q(1.14), quote_age_s=5.0, printed_bid=1.14)
    assert filled.filled and filled.reason == "quick_profit"


def test_a_stale_printed_bid_still_does_not_sell_a_quick_profit():
    """Supplying the input must not switch the freshness defence off."""
    ladder = _ladder(quick_profit_enabled=True)
    ladder.observe(T0, _q(1.00))
    step = ladder.observe(_at(1), _q(1.15), quote_age_s=300.0, printed_bid=1.15)
    assert not step.decided, step


# ----------------------------------------------------------------- the give-back
def test_the_replay_never_passed_the_giveback_step_so_the_giveback_rung_never_fired():
    """A lot that was +$10, then fell to +$6, is the give-back rung's lot.

    The caller owns the per-lot ``ArmState`` and the lot's own process start:
    ``process_started_at`` is pinned to the fill, because a replay watched the
    lot from its fill and a later start would make the lot "opened before this
    process started" and the rung ineligible.
    """
    rules = ExitRules()
    ladder = _ladder(giveback_enabled=True)
    ladder.observe(T0, _q(1.00))
    state = None
    verdicts = []
    for minute, bid in ((1, 1.10), (2, 1.06)):
        now = _at(minute)
        state, reading = giveback_step(
            state, price_paid=1.00, opened_at=T0, now=now, sellable=bid,
            printed_bid=bid, quote_age_s=5.0, gate_dollars=5.0, fraction=0.25,
            process_started_at=T0, rules=replace(rules, giveback_enabled=True))
        verdicts.append(reading)
        step = ladder.observe(now, _q(bid), quote_age_s=5.0, printed_bid=bid,
                              giveback=reading)
        if minute == 1:
            assert not step.decided, "the gate armed; nothing has turned yet"
    assert verdicts[-1].fired is True, verdicts[-1]
    assert step.decided and step.reason == "giveback", step


def test_the_giveback_step_result_alone_does_not_sell_without_the_switch():
    """The rung is applied by ``should_exit`` under its own switch, never here."""
    ladder = _ladder(giveback_enabled=False)
    ladder.observe(T0, _q(1.00))
    state, reading = giveback_step(
        None, price_paid=1.00, opened_at=T0, now=_at(1), sellable=1.10,
        printed_bid=1.10, quote_age_s=5.0, gate_dollars=5.0, fraction=0.25,
        process_started_at=T0, rules=replace(ExitRules(), giveback_enabled=True))
    state, reading = giveback_step(
        state, price_paid=1.00, opened_at=T0, now=_at(2), sellable=1.06,
        printed_bid=1.06, quote_age_s=5.0, gate_dollars=5.0, fraction=0.25,
        process_started_at=T0, rules=replace(ExitRules(), giveback_enabled=True))
    assert reading.fired is True
    step = ladder.observe(_at(2), _q(1.06), quote_age_s=5.0, printed_bid=1.06,
                          giveback=reading)
    assert not step.decided


# ----------------------------------------------------------------------- MACD/RSI
def test_the_replay_never_passed_the_macd_rsi_verdict_so_the_indicator_exit_never_fired():
    """A MACD/RSI lot in profit is sold when the closed bars read as the reversal.

    The verdict must be about a bar that closed after the fill and at or
    before ``now``; ``should_exit`` re-checks both, so a verdict read off a bar
    still forming is refused even when the caller supplies it.
    """
    verdict = MacdRsiExitVerdict(fired=True, bar_closes_at=_at(1),
                                 reason="MACD and RSI read as topping")
    ladder = _ladder(macd_rsi_exit_enabled=True)
    ladder.observe(T0, _q(1.00))
    step = ladder.observe(_at(2), _q(1.06), quote_age_s=5.0, printed_bid=1.06,
                          macd_rsi_exit=verdict)
    assert step.decided and step.reason == "macd_rsi_exit", step

    early = _ladder(macd_rsi_exit_enabled=True)
    early.observe(T0, _q(1.00))
    not_closed = MacdRsiExitVerdict(fired=True, bar_closes_at=_at(5),
                                    reason="a bar still forming")
    step = early.observe(_at(2), _q(1.06), quote_age_s=5.0, printed_bid=1.06,
                         macd_rsi_exit=not_closed)
    assert not step.decided, "a bar that has not closed must not sell"


# ---------------------------------------------------------------- the loser cut
def test_the_replay_never_passed_peak_bid_so_the_loser_cut_never_fired():
    """Under the price paid after ten trading minutes, never up $5: cut.

    ``peak_bid`` is the highest readable printed bid since the fill, from the
    caller's own :class:`tbot.risk.loser_cut.PeakState`. Without it the cut
    cannot fire, because "never reached +$5" is a claim about the whole path.
    """
    ladder = _ladder(loser_cut_enabled=True)
    ladder.observe(T0, _q(1.00))
    no_peak = ladder.observe(_at(11), _q(0.95), quote_age_s=5.0, printed_bid=0.95)
    assert not no_peak.decided, "no peak supplied, no cut"

    ladder = _ladder(loser_cut_enabled=True)
    ladder.observe(T0, _q(1.00))
    step = ladder.observe(_at(11), _q(0.95), quote_age_s=5.0, printed_bid=0.95,
                          peak_bid=1.00)
    assert step.decided and step.reason == "loser_cut", step


def test_a_loser_cut_was_withheld_across_a_gap_over_300_seconds():
    """A path with a hole is not a path: the caller passes ``None``, not the peak.

    ``PeakState.established`` goes False when more than 300 s passed between two
    readable bids. The ladder takes ``peak_bid`` as given, so the caller's
    rule is to pass the peak only while the path is established.
    """
    state = loser_cut.fresh_state(T0)
    for minute, bid in ((1, 1.00), (8, 1.00)):           # seven minutes of silence
        state = loser_cut.observe(state, now=_at(minute), bid=bid, age_s=5.0,
                                  max_age_s=30.0)
    assert state.established is False and state.peak == pytest.approx(1.00)

    ladder = _ladder(loser_cut_enabled=True)
    ladder.observe(T0, _q(1.00))
    peak = state.peak if state.established else None
    step = ladder.observe(_at(11), _q(0.95), quote_age_s=5.0, printed_bid=0.95,
                          peak_bid=peak)
    assert not step.decided


# ------------------------------------------------------------ long_term's own exit
def _long_term_ladder(entry: float, **adapter) -> tuple[replay_mod.ExitLadder, object]:
    profile = profile_from_config(LT_CONFIG)
    fn = replay_mod.long_term_decide_fn(config=LT_CONFIG, **adapter)
    ladder = _ladder(entry, expiry=FAR_EXPIRY, occ=LONG_OCC, decide_fn=fn)
    return ladder, profile


def test_the_replay_could_not_run_long_terms_own_exit():
    """``long_term``'s +15% target is its own rung; ``should_exit`` has none.

    On the plain ladder a +20% lot is a hold (the shared target is +50%). With
    the adapter the live ``long_term_exits.decide`` runs under the same
    decide-on-this-observation, fill-on-the-next discipline.
    """
    ladder, profile = _long_term_ladder(2.00)
    bid = round(2.00 * (1.0 + profile.take_profit_fraction + 0.05), 2)

    plain = _ladder(2.00, expiry=FAR_EXPIRY, occ=LONG_OCC)
    plain.observe(T0, _q(2.00))
    assert not plain.observe(_at(1), _q(bid), quote_age_s=5.0,
                             printed_bid=bid).decided

    ladder.observe(T0, _q(2.00))
    step = ladder.observe(_at(1), _q(bid), quote_age_s=5.0, printed_bid=bid)
    assert step.decided and not step.filled, step
    assert step.reason == "long_term_target"
    filled = ladder.observe(_at(2), _q(bid - 0.02), quote_age_s=5.0,
                            printed_bid=bid - 0.02)
    assert filled.filled and filled.reason == "long_term_target", filled


def test_a_long_term_lot_was_flattened_at_the_close_by_the_replay_ladder():
    """``should_exit`` flattens every lot at the close; ``long_term`` carries.

    15:45 ET is inside the session-end window. The plain ladder decides
    ``session_end`` on the lot; the adapter holds it, because the live
    long-term exit has no session-end rung.
    """
    close_to_bell = dt.datetime(2026, 9, 22, 19, 45, tzinfo=dt.UTC)     # 15:45 ET
    plain = replay_mod.ExitLadder(
        entry_price=2.00, opened_at=T0, expiry=FAR_EXPIRY, occ_symbol=LONG_OCC,
        rules=ExitRules())
    plain.observe(T0, _q(2.00))
    assert plain.observe(close_to_bell, _q(2.02), quote_age_s=5.0,
                         printed_bid=2.02).reason == "session_end"

    ladder, _ = _long_term_ladder(2.00)
    ladder.observe(T0, _q(2.00))
    step = ladder.observe(close_to_bell, _q(2.02), quote_age_s=5.0, printed_bid=2.02)
    assert not step.decided, step
    assert step.reason == "hold"


def test_the_long_term_adapter_asks_for_the_next_event_as_of_each_observation():
    """A lot carried for weeks needs the event date as of each day, not one date.

    ``next_event_date`` may be a callable taking ``now``; a plain date is the
    same date on every observation.
    """
    asked: list[dt.datetime] = []

    def next_event(now: dt.datetime) -> dt.date:
        asked.append(now)
        return dt.date(2026, 9, 24)                    # two days after the 22nd

    ladder, _ = _long_term_ladder(2.00, next_event_date=next_event)
    ladder.observe(T0, _q(2.00))
    step = ladder.observe(_at(1), _q(2.00), quote_age_s=5.0, printed_bid=2.00)
    assert asked == [_at(1)]
    assert step.decided and step.reason == "long_term_event_flatten", step

    fixed, _ = _long_term_ladder(2.00, next_event_date=dt.date(2026, 9, 24))
    fixed.observe(T0, _q(2.00))
    step = fixed.observe(_at(1), _q(2.00), quote_age_s=5.0, printed_bid=2.00)
    assert step.reason == "long_term_event_flatten"


def test_the_decide_fn_path_keeps_the_withdrawn_exit_rule():
    """A pending decision with nothing to sell into is withdrawn, as on the plain path."""
    ladder, profile = _long_term_ladder(2.00)
    bid = round(2.00 * (1.0 + profile.take_profit_fraction + 0.05), 2)
    ladder.observe(T0, _q(2.00))
    assert ladder.observe(_at(1), _q(bid), quote_age_s=5.0, printed_bid=bid).decided
    step = ladder.observe(_at(2), None, quote_age_s=5.0)
    assert step.unfilled and not step.filled
    assert ladder.closed is False


def test_a_decide_fn_lot_computed_a_trail_stop_its_exit_never_reads(monkeypatch):
    """With ``decide_fn`` set the ladder's own trail is not computed.

    ``long_term``'s exit has no trail, so a stop level built from the lot's bids
    would be published on the step and read by nothing. It would also move a
    high-water mark the lot's exit never asked for.
    """
    called: list[str] = []
    monkeypatch.setattr(replay_mod, "update_high_water_mark",
                        lambda **kw: called.append("hwm") or kw["entry_price"])
    ladder = replay_mod.ExitLadder(
        entry_price=2.00, opened_at=T0, expiry=FAR_EXPIRY, occ_symbol=LONG_OCC,
        rules=replace(ExitRules(), trailing_enabled=True),
        decide_fn=replay_mod.long_term_decide_fn(config=LT_CONFIG))
    ladder.observe(T0, _q(2.00))
    step = ladder.observe(_at(1), _q(2.10), quote_age_s=5.0, printed_bid=2.10,
                          abs_delta=0.3, spot=380.0, sigma_1m=0.0,
                          sigma_1m_sample_count=30, spread=0.02, one_sided=False)
    assert called == [] and step.trail_stop is None


# ---------------------------------- F1: the observation's own bid is the printed bid
def test_macd_rsi_exit_was_inert_when_the_caller_supplied_no_printed_bid():
    """The engine always passes ``printed_bid=quote.bid``; a replay caller may not.

    ``should_exit`` refuses the MACD/RSI sale when no printed bid is supplied, so
    a caller that gave the verdict and the quote's age and nothing else got a
    rung that read as live and never fired. When any of ``peak_bid``,
    ``giveback`` or ``macd_rsi_exit`` is given and ``printed_bid`` is not, the
    observation's own bid is the printed bid, as it is live.
    """
    verdict = MacdRsiExitVerdict(fired=True, bar_closes_at=_at(1),
                                 reason="MACD and RSI read as topping")
    ladder = _ladder(macd_rsi_exit_enabled=True)
    ladder.observe(T0, _q(1.00))
    step = ladder.observe(_at(2), _q(1.06), quote_age_s=5.0, macd_rsi_exit=verdict)
    assert step.decided and step.reason == "macd_rsi_exit", step


def test_an_explicit_printed_bid_is_never_overwritten_by_the_observations_own_bid():
    """The default fills a gap only. A printed bid the caller gave is the one used.

    Printed at the price paid, the lot has no gain, and the rung sells only on a
    strictly positive one, although the quote's own bid is $1.06.
    """
    verdict = MacdRsiExitVerdict(fired=True, bar_closes_at=_at(1), reason="topping")
    ladder = _ladder(macd_rsi_exit_enabled=True)
    ladder.observe(T0, _q(1.00))
    step = ladder.observe(_at(2), _q(1.06), quote_age_s=5.0, printed_bid=1.00,
                          macd_rsi_exit=verdict)
    assert not step.decided, step


def test_a_one_sided_quote_gives_the_macd_rsi_rung_no_printed_bid():
    """No bid on the observation is no printed bid: unknown is not zero, and not a sale."""
    verdict = MacdRsiExitVerdict(fired=True, bar_closes_at=_at(1), reason="topping")
    ladder = _ladder(macd_rsi_exit_enabled=True)
    ladder.observe(T0, _q(1.00))
    step = ladder.observe(_at(2), _Q(bid=None, mid=1.06), quote_age_s=5.0,
                          macd_rsi_exit=verdict)
    assert not step.decided, step


def test_the_observations_own_bid_does_not_defeat_the_stale_quote_defence():
    verdict = MacdRsiExitVerdict(fired=True, bar_closes_at=_at(1), reason="topping")
    ladder = _ladder(macd_rsi_exit_enabled=True)
    ladder.observe(T0, _q(1.00))
    step = ladder.observe(_at(2), _q(1.06), quote_age_s=300.0, macd_rsi_exit=verdict)
    assert not step.decided, step


# ------------------------------------------- F3 F and G: one input given on its own
def test_the_giveback_reading_alone_with_the_quote_age_fires_the_giveback_rung():
    """No ``printed_bid``: the reading and the age are enough."""
    state = None
    ladder = _ladder(giveback_enabled=True)
    ladder.observe(T0, _q(1.00))
    for minute, bid in ((1, 1.10), (2, 1.06)):
        state, reading = giveback_step(
            state, price_paid=1.00, opened_at=T0, now=_at(minute), sellable=bid,
            printed_bid=bid, quote_age_s=5.0, gate_dollars=5.0, fraction=0.25,
            process_started_at=T0, rules=replace(ExitRules(), giveback_enabled=True))
        step = ladder.observe(_at(minute), _q(bid), quote_age_s=5.0, giveback=reading)
    assert reading.fired is True
    assert step.decided and step.reason == "giveback", step


def test_peak_bid_alone_with_the_quote_age_fires_the_loser_cut():
    """No ``printed_bid``: the established peak and the age are enough."""
    ladder = _ladder(loser_cut_enabled=True)
    ladder.observe(T0, _q(1.00))
    step = ladder.observe(_at(11), _q(0.95), quote_age_s=5.0, peak_bid=1.00)
    assert step.decided and step.reason == "loser_cut", step


# --------------------------------------- F2: no quote age under decide_fn is a hold
def test_a_long_term_lot_with_no_quote_age_was_held_through_its_target_and_its_stop():
    """``long_term``'s sales read a fresh printed bid; an unknown age is not fresh.

    Exactly as live treats an unknown age, the target, the stop, the max-hold
    ceiling and the event flatten all answer "no fresh printed bid to sell
    against". A caller of a ``decide_fn`` lot must therefore pass ``quote_age_s``.
    """
    profile = profile_from_config(LT_CONFIG)
    target_bid = round(2.00 * (1.0 + profile.take_profit_fraction + 0.05), 2)
    stop_bid = round(2.00 * (1.0 - profile.stop_fraction - 0.05), 2)
    for bid, reason in ((target_bid, "long_term_target"), (stop_bid, "long_term_stop")):
        blind, _ = _long_term_ladder(2.00)
        blind.observe(T0, _q(2.00))
        step = blind.observe(_at(1), _q(bid), printed_bid=bid)
        assert not step.decided and step.reason == "hold", (bid, step)

        seen, _ = _long_term_ladder(2.00)
        seen.observe(T0, _q(2.00))
        step = seen.observe(_at(1), _q(bid), quote_age_s=5.0, printed_bid=bid)
        assert step.decided and step.reason == reason, (bid, step)


def test_a_long_term_event_flatten_waits_for_a_quote_age_too():
    blind, _ = _long_term_ladder(2.00, next_event_date=dt.date(2026, 9, 24))
    blind.observe(T0, _q(2.00))
    step = blind.observe(_at(1), _q(2.00), printed_bid=2.00)
    assert not step.decided and step.reason == "hold", step


# ------------------------------------- F3 C, D, E, P and F4: what the adapter passes
def test_the_adapter_priced_the_target_on_the_mid_instead_of_the_sellable_bid():
    """A wide quote: the mid is above the target and the bid a buyer pays is below it.

    ``sellable`` is the mark less the half spread, which here is the $2.20 bid.
    Passing the mark instead would sell at $2.40 on a quote nobody pays.
    """
    profile = profile_from_config(LT_CONFIG)
    target = 2.00 * (1.0 + profile.take_profit_fraction)            # 2.30
    wide = _Q(bid=round(target - 0.10, 2), mid=round(target + 0.10, 2))
    ladder, _ = _long_term_ladder(2.00)
    ladder.observe(T0, _q(2.00))
    step = ladder.observe(_at(1), wide, quote_age_s=5.0)
    assert not step.decided and step.reason == "hold", step

    tight, _ = _long_term_ladder(2.00)
    tight.observe(T0, _q(2.00))
    step = tight.observe(_at(1), _q(round(target + 0.10, 2)), quote_age_s=5.0)
    assert step.decided and step.reason == "long_term_target", step


def test_the_adapter_dropped_the_printed_bid_so_a_lower_print_was_ignored():
    """The bid the order is struck at is the lower of the sellable and the printed bid."""
    profile = profile_from_config(LT_CONFIG)
    target = 2.00 * (1.0 + profile.take_profit_fraction)
    high = round(target + 0.10, 2)
    printed = round(target - 0.10, 2)
    ladder, _ = _long_term_ladder(2.00)
    ladder.observe(T0, _q(2.00))
    step = ladder.observe(_at(1), _q(high), quote_age_s=5.0, printed_bid=printed)
    assert not step.decided and step.reason == "hold", step


def test_the_adapters_expiry_override_was_ignored_so_an_expired_lot_was_held():
    """``expiry=`` replaces the ladder's own expiry in the call to ``decide``."""
    ladder = _ladder(2.00, expiry=FAR_EXPIRY, occ=LONG_OCC, decide_fn=(
        replay_mod.long_term_decide_fn(config=LT_CONFIG,
                                       expiry=dt.date(2026, 9, 21))))
    ladder.observe(T0, _q(2.00))
    step = ladder.observe(_at(1), _q(2.00), quote_age_s=5.0, printed_bid=2.00)
    assert step.decided and step.reason == "expiry", step

    plain, _ = _long_term_ladder(2.00)
    plain.observe(T0, _q(2.00))
    assert not plain.observe(_at(1), _q(2.00), quote_age_s=5.0,
                             printed_bid=2.00).decided


def test_a_real_long_term_profile_passed_to_the_adapter_changed_the_decision():
    """``profile=`` is the caller's hypothetical dials; it outranks the config's."""
    base = profile_from_config(LT_CONFIG)
    lowered = replace(base, take_profit_fraction=0.05)
    bid = round(2.00 * 1.10, 2)                  # +10%: under 15%, over 5%
    from_config, _ = _long_term_ladder(2.00)
    from_config.observe(T0, _q(2.00))
    assert not from_config.observe(_at(1), _q(bid), quote_age_s=5.0,
                                   printed_bid=bid).decided

    from_profile, _ = _long_term_ladder(2.00, profile=lowered)
    from_profile.observe(T0, _q(2.00))
    step = from_profile.observe(_at(1), _q(bid), quote_age_s=5.0, printed_bid=bid)
    assert step.decided and step.reason == "long_term_target", step


def test_a_profile_that_was_not_a_long_term_profile_was_silently_replaced_by_the_config():
    """``decide`` falls back to the config for anything that is not a ``LongTermProfile``.

    A caller who passed a dict of hypothetical dials would be answered with the
    config's dials and never told, so the adapter refuses at construction.
    """
    assert isinstance(profile_from_config(LT_CONFIG), LongTermProfile)
    with pytest.raises(TypeError, match="LongTermProfile"):
        replay_mod.long_term_decide_fn(
            config=LT_CONFIG, profile={"long_term_take_profit_fraction": 0.05})


def test_the_adapter_dropped_the_lots_opened_at_so_the_max_hold_ceiling_never_fired():
    """``decide`` measures the 45-day max hold from the lot's own ``opened_at``.

    Passing the observation's clock in its place makes every lot look brand new,
    so the ceiling never fires on a lot held past it, however stale it is. Here
    the lot is observed 46 calendar days after its fill, +2% on a fresh printed
    bid, inside the target and stop band: only the ceiling can sell it. At 44
    days the same quote is a hold, so the test cannot pass on the quote alone.
    """
    profile = profile_from_config(LT_CONFIG)
    assert profile.max_hold_days == 45
    quote = _Q(bid=1.02, mid=1.03)

    ladder, _ = _long_term_ladder(1.00)
    ladder.observe(T0, _q(1.00), quote_age_s=5.0)
    held = ladder.observe(T0 + dt.timedelta(days=44), quote, quote_age_s=5.0,
                          printed_bid=1.02)
    assert not held.decided and held.reason == "hold", held

    late, _ = _long_term_ladder(1.00)
    late.observe(T0, _q(1.00), quote_age_s=5.0)
    step = late.observe(T0 + dt.timedelta(days=46), quote, quote_age_s=5.0,
                        printed_bid=1.02)
    assert step.decided and not step.filled, step
    assert step.reason == "long_term_max_hold", step


# ------------------------------------------------ the old call shape, byte for byte
def test_the_old_call_shape_gives_the_old_steps_with_the_quote_age_alone():
    """Golden, captured from the code before this change.

    A caller that passes the quote's age for the trail, as
    ``option_book_replay`` does, and none of the new inputs, must not have the
    age forwarded to ``should_exit``: forwarding it would arm the quick-profit
    tier on every replay that ever passed it. Here the lot is +$55 on a $12
    tier and the old ladder, as it ran, held it into a trail exit.
    """
    rules = replace(ExitRules(), trailing_enabled=True, quick_profit_enabled=True)
    ladder = replay_mod.ExitLadder(entry_price=2.00, opened_at=T0, expiry=EXPIRY,
                                   occ_symbol=OCC, rules=rules)
    out = []
    for minute, bid, mid in ((0, 2.00, 2.02), (1, 2.55, 2.58), (2, 2.60, 2.63),
                             (3, 2.28, 2.30), (4, 2.25, 2.27)):
        step = ladder.observe(_at(minute), _Q(bid=bid, mid=mid), abs_delta=0.3,
                              spot=380.0, sigma_1m=0.0, sigma_1m_sample_count=30,
                              spread=0.03, one_sided=False, quote_age_s=5.0)
        out.append((step.filled, step.reason, step.decided, step.managed,
                    step.trail_stop))
    assert out == [
        (False, None, False, False, None),
        (False, "hold", False, True, None),
        (False, "hold", False, True, pytest.approx(2.3)),
        (False, "trail", True, True, pytest.approx(2.3)),
        (True, "trail", False, False, None),
    ]


def test_explicit_none_for_every_new_input_is_the_old_call_shape():
    """``None`` for each new keyword is the default, so the two spellings agree."""
    rules = replace(ExitRules(), trailing_enabled=True, quick_profit_enabled=True)
    steps = []
    for extra in ({}, {"printed_bid": None, "peak_bid": None, "giveback": None,
                       "macd_rsi_exit": None}):
        ladder = replay_mod.ExitLadder(entry_price=2.00, opened_at=T0,
                                       expiry=EXPIRY, occ_symbol=OCC, rules=rules)
        run = []
        for minute, bid, mid in ((0, 2.00, 2.02), (1, 2.55, 2.58), (2, 2.60, 2.63),
                                 (3, 2.28, 2.30), (4, 2.25, 2.27)):
            run.append(ladder.observe(
                _at(minute), _Q(bid=bid, mid=mid), abs_delta=0.3, spot=380.0,
                sigma_1m=0.0, sigma_1m_sample_count=30, spread=0.03,
                one_sided=False, quote_age_s=5.0, **extra))
        steps.append(run)
    assert steps[0] == steps[1]


def test_no_decide_fn_means_the_live_should_exit_is_what_runs(monkeypatch):
    """The default path calls ``should_exit`` and never an adapter."""
    seen: list[dict] = []
    real = live_exits.should_exit

    def spy(**kwargs):
        seen.append(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(replay_mod, "should_exit", spy)
    ladder = _ladder(1.00)
    ladder.observe(T0, _q(1.00))
    ladder.observe(_at(1), _q(1.01), quote_age_s=5.0)
    assert len(seen) == 1
    assert seen[0]["quote_age_s"] is None, "the age is not forwarded unasked"
    for name in ("printed_bid", "peak_bid", "giveback", "macd_rsi_exit"):
        assert seen[0][name] is None
