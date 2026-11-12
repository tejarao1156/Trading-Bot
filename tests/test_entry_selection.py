"""What the live desk is allowed to buy, and in what order it considers it.

Every test here is named after a mistake that reached working code on the
$500 float:

* the realised-volatility warning, which `build_view` writes into `view.notes`
  and which only ever reached `result.errors` on the branch that returns
  *because there is no thesis* -- so on every cycle that could actually trade,
  the sentence saying the volatility gate was unmeasurable went to no log, no
  rejection row and no panel;
* the candidate universe, which was filtered for affordability and liquidity
  before ranking and for delta, tenor and event premium only *afterwards* by
  the risk engine -- so R4, R18 and R10 spent their refusals on contracts the
  proposer had already scored, published to `/api/signals` as buys and sorted
  to the front of the submit loop, against `max_concurrent_positions = 1`;
* the theta nobody priced. R6 measures a target against bid-ask and nothing
  anywhere charges decay, so the ascending-friction sort ranked by *cheapness
  of spread*, which on this universe is ranking by decay descending. Measured
  on the 2026-09-03 Cboe capture, over the 25 contracts inside the $250 cap,
  the liquidity gate and a tenor of one day or more: the fifteen one-day
  contracts decay at a median **97.3% of premium a day** against 32.4% at six
  days, 22.5% at eight and 15.2% at fifteen -- and the exit ladder's own
  arithmetic says anything over 65% a day is certain to hit
  `ExitRules.theta_budget` before the clock.

The property they share: each one is an entry-side change, so every assertion
below is written so that "this cannot let more through" is checkable rather
than arguable.
"""
import datetime as dt

import pytest

from tbot.app import _make_proposer
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.news import EventClass, NewsCluster, NewsItem
from tbot.engine import CycleResult
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.exits import SESSION_HOURS, ExitRules
from tbot.web.api import DashboardState
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON

DAY = dt.date(2026, 9, 8)
"""A Tuesday. The capture's own week, and an ordinary open session."""

TS = dt.datetime(2026, 9, 8, 15, 50, tzinfo=ET)
SPOT = 400.0


def _quote(strike: float, right: str, expiry: dt.date, *, bid: float, ask: float,
           delta: float, theta: float, iv: float = 0.45,
           oi: float = 5000.0, volume: float = 9000.0) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=bid, ask=ask, bid_size=50, ask_size=50, last=(bid + ask) / 2,
        volume=volume, open_interest=oi, iv=iv, delta=delta,
        gamma=0.01, theta=theta, vega=0.20)


def _book(*expiries_and_ivs, buy: list[OptionQuote]) -> list[OptionQuote]:
    """One chain: at-the-money anchors, one pair per expiry, and the candidates.

    `assess_volatility` reads implied volatility only from contracts within 2%
    of spot, so an expiry with no anchor has no reading at all and neither the
    volatility re-weighting nor R10 can see it. The anchors are priced at $900 a
    contract, far above the $250 cap, so they set the term structure and can
    never themselves be candidates.
    """
    out: list[OptionQuote] = []
    for expiry, iv in expiries_and_ivs:
        out.append(_quote(400.0, "C", expiry, bid=9.0, ask=9.1, delta=0.52,
                          theta=-0.50, iv=iv))
        out.append(_quote(400.0, "P", expiry, bid=9.0, ask=9.1, delta=-0.48,
                          theta=-0.50, iv=iv))
    out.extend(buy)
    return out


def _cluster() -> NewsCluster:
    """Four independent outlets on one story: the case that should trade.

    Bearish, so the thesis points at puts and the candidates below are puts.
    """
    return NewsCluster(
        cluster_id="c1",
        items=[NewsItem(news_id=f"n{i}", source=src,
                        title="Tesla recalls 200,000 Model Y over a brake defect",
                        published_ts=TS, origin_domain=f"{src}.com")
               for i, src in enumerate(
                   ("sec_edgar", "cnbc", "marketwatch", "reuters_business"))],
        event_class=EventClass.RECALL)


def _propose(quotes: list[OptionQuote], *, clusters=None, horizon: float | None = None):
    """Run the live proposer over one built chain.

    **The entry decay horizon is pinned at the two hours these tests were measured on**
    (``LEGACY_ENTRY_HORIZON``, a 65% a day ceiling) unless ``horizon`` says otherwise. The
    shipped horizon became the ladder's one hour on 13 Oct 2026 (a 130% ceiling); what ships is
    covered by ``test_the_desk_ceiling_followed_the_entry_horizon_and_not_the_ladders_hold``
    below and by ``tests/test_entry_decay_horizon.py``.

    Built rather than captured, for the reason `_chain_for_lab` already records
    in `test_app.py`: the end-to-end capture yields nothing tradeable under the
    current rules, so a selection test on it would pass by proposing nothing.

    `DashboardState.daily_closes` is empty, which is the state these tests are
    about -- the daily-bar vendor returned nothing, `realised_vol` is None, and
    every `VolReading` is UNKNOWN at a neutral `buyer_factor` of 1.0.

    The live signal desk (`tbot.shadow_learning.compute.signal_desk`) is switched off here.
    These tests are about the news path's own contract selection and
    ordering, on a fixture whose chart also reads a clear direction -- so on
    the live default the desk's own `conviction` signal reads the identical
    view and proposes alongside the news path, changing the length and order
    of what this file asserts on for a reason that has nothing to do with the
    selection logic under test. A test's result must depend on what it does
    and nothing else.
    """
    cfg = load_config(env={}) | {"signal_desk_enabled": False} | LEGACY_ENTRY_HORIZON
    if horizon is not None:
        cfg["entry_decay_horizon_hours"] = horizon
    state = DashboardState(config=cfg)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=TS, ingest_ts=TS,
                         spot=SPOT, quotes=quotes, publisher_stamped=True)
    result = CycleResult(at=TS, level=Level.L4_FULL, market_open=True)
    intents = _make_proposer(cfg, state)(snap, clusters or [_cluster()], result)
    return intents, result, state, cfg


def _symbols(intents) -> set[str]:
    return {leg.quote.occ_symbol for i in intents for leg in i.legs}


def _published(state) -> set[str]:
    return {s.row.occ_symbol for s in (state.signals or [])}


# ------------------------------------------------- the warning that was dropped
def test_the_volatility_baseline_warning_reaches_a_cycle_that_can_trade():
    """`view.notes` was extended onto `result.errors` inside the no-thesis branch.

    That branch returns immediately, so the notes were recorded on exactly the
    cycles that cannot trade and dropped on exactly the cycles that can. The
    note in question is the one that matters most: `realised_vol` returns None
    whenever fewer than 22 daily closes are available, the closes come from a
    single vendor call kept only `if closes:`, and on a fresh process after a
    failed or empty response the baseline is absent for the whole session. Every
    `VolReading` is then UNKNOWN, `buyer_factor` is a neutral 1.0 for every
    expiry, and nothing anywhere said so.
    """
    _intents, result, _state, _cfg = _propose(
        _book((DAY + dt.timedelta(days=8), 0.43), (DAY + dt.timedelta(days=15), 0.43),
              buy=[_quote(385.0, "P", DAY + dt.timedelta(days=8), bid=1.49, ask=1.51,
                   delta=-0.25, theta=-0.19)]))
    assert any("realised-volatility baseline" in e for e in result.errors), (
        f"the cycle recorded {result.errors} and said nothing about the "
        f"missing baseline")


# --------------------------------------------------------- decay nothing priced
def test_a_contract_the_theta_guard_would_certainly_close_is_never_proposed():
    """The desk bought a contract its own exit ladder was certain to abandon.

    `ExitRules` charges decay as `|theta| / entry_price` a day scaled by the
    share of a session held, caps the hold at `max_hold_hours` of 2.0 against a
    6.5-hour session, and abandons at `theta_budget` of 0.20. A contract
    decaying faster than `0.20 * 6.5 / 2.0 = 65%` of its premium a day therefore
    reaches that budget before the clock does, on time alone, with no adverse
    move at all -- so buying one is buying a THETA exit.

    Measured on the 2026-09-03 capture, over the contracts that clear the $250
    cap and the liquidity gate: **all 15 one-day survivors** are over 65% a day
    (median 97.3%, slowest 86.5%) and **none of the 10** at six days and beyond
    is (fastest 35.1%). Nothing at all sits between them, so the ceiling falls
    in an empty band rather than through a population. The trade
    the live desk took, TSLA260904P00352500, decayed at 97.3% and was closed by
    the THETA guard 1.34 trading hours later having charged $15.90 against the
    $1.00 of spread the cost gate had priced.
    """
    fast = DAY + dt.timedelta(days=1)      # $0.80 mid, theta 97.5% a day
    slow = DAY + dt.timedelta(days=8)      # $1.50 mid, theta 12.7% a day
    intents, _result, state, _cfg = _propose(
        _book((fast, 0.45), (slow, 0.43),
              buy=[_quote(390.0, "P", fast, bid=0.79, ask=0.81, delta=-0.22, theta=-0.78),
                   _quote(385.0, "P", slow, bid=1.49, ask=1.51, delta=-0.25, theta=-0.19)]))
    doomed = f"TSLA{fast:%y%m%d}P00390000"
    assert doomed not in _symbols(intents), (
        "a contract certain to hit the theta budget before the hold limit was "
        "proposed for purchase")
    assert doomed not in _published(state), (
        "it was published to /api/signals as a candidate as well")


def test_no_proposed_contract_can_outspend_the_theta_budget_before_the_clock():
    """The class, not the one contract: assert the invariant over every intent.

    A per-contract check written against one fixture drifts the moment the
    fixture changes. This one is arithmetic on whatever the proposer emitted,
    read from `ExitRules` rather than from a copied number, so it keeps meaning
    what it says if the budget or the hold ever moves.
    """
    rules = ExitRules()
    ceiling = rules.theta_budget * SESSION_HOURS / rules.max_hold_hours
    fast = DAY + dt.timedelta(days=1)
    slow = DAY + dt.timedelta(days=8)
    intents, _result, _state, _cfg = _propose(
        _book((fast, 0.45), (slow, 0.43),
              buy=[_quote(390.0, "P", fast, bid=0.79, ask=0.81, delta=-0.22, theta=-0.78),
                   _quote(392.5, "P", fast, bid=1.19, ask=1.21, delta=-0.30, theta=-0.90),
                   _quote(385.0, "P", slow, bid=1.49, ask=1.51, delta=-0.25, theta=-0.19)]))
    for intent in intents:
        for leg in intent.legs:
            q = leg.quote
            assert q.theta is not None, (
                f"{q.occ_symbol} publishes no theta, and unknown decay is "
                f"charged at the measured worst case rather than admitted")
            assert abs(q.theta) / q.mid <= ceiling, (
                f"{q.occ_symbol} decays at {abs(q.theta) / q.mid:.1%} a day, "
                f"over the {ceiling:.1%} the {rules.max_hold_hours:.1f}-hour "
                f"hold can absorb inside a {rules.theta_budget:.0%} budget")


def test_a_contract_that_publishes_no_theta_is_not_treated_as_decaying_slowly():
    """Unknown is not zero, and here zero is the permissive answer.

    `chain._f` substitutes **0.0** for an absent, empty or `--` field, so a
    vendor that publishes no theta is indistinguishable at this layer from one
    publishing a zero -- 637 of the 4,720 rows on the 2026-09-03 capture carry
    exactly 0.0. A long option does not decay at nothing, so a non-negative
    theta is an unmeasured one, and `ExitRules.assumed_daily_decay` already
    says what to charge it: 118.8% of premium a day, the worst of the 918
    affordable contracts that do publish one. That is over the ceiling, so the
    contract is refused rather than admitted because a field was missing --
    the same assumption the exit ladder will manage it under.

    It costs nothing measured: of the 17 contracts on that capture inside the
    $250 cap, the liquidity gate, the delta band and a tenor of one day or
    more, **none** has a non-negative theta.
    """
    slow = DAY + dt.timedelta(days=8)
    intents, _result, state, _cfg = _propose(
        _book((slow, 0.43), (DAY + dt.timedelta(days=15), 0.43),
              buy=[_quote(385.0, "P", slow, bid=1.49, ask=1.51, delta=-0.25, theta=0.0)]))
    silent = f"TSLA{slow:%y%m%d}P00385000"
    assert silent not in _symbols(intents)
    assert silent not in _published(state)


# ------------------------------------- hard constraints the engine already holds
def test_no_candidate_outside_the_band_r4_will_check_is_scored_or_published():
    """`affordable_funnel` takes a delta band and the proposer passed none.

    So out-of-band contracts were scored, published to `/api/signals` as buys
    and sorted into the submit loop, where R4 refused them one at a time. On the
    2026-09-03 capture 8 of the 25 survivors were outside 0.08-0.65 -- a third
    of the candidate budget, against `max_concurrent_positions = 1` and a
    30-second deadline. "Apply hard constraints before scoring, never after" is
    this repository's own rule, and `MarketView.affordable` already carries the
    band for the lab books that ask for it.
    """
    slow = DAY + dt.timedelta(days=8)
    later = DAY + dt.timedelta(days=15)
    intents, _result, state, cfg = _propose(
        _book((slow, 0.43), (later, 0.43),
              buy=[_quote(360.0, "P", slow, bid=1.49, ask=1.51, delta=-0.05, theta=-0.10),
                   _quote(385.0, "P", later, bid=1.49, ask=1.51, delta=-0.25, theta=-0.10)]))
    lo, hi = cfg["single_leg_delta_min"], cfg["single_leg_delta_max"]
    for sig in state.signals or []:
        assert lo <= abs(sig.row.delta) <= hi, (
            f"{sig.row.occ_symbol} at delta {sig.row.delta:.2f} was scored and "
            f"published although R4 will certainly refuse it")
    for intent in intents:
        for leg in intent.legs:
            assert lo <= abs(leg.quote.delta) <= hi


def test_no_candidate_expiring_today_is_ranked_when_r18_refuses_every_one():
    """R18 refuses to buy an option expiring today, measured at -4.71% a trade.

    `_MIN_DTE_FLOOR` in the Strategy Lab exists for precisely this and names the
    reason: a book whose band reaches today spends its candidate budget on
    contracts the risk engine rejects every cycle. The live proposer passed no
    `dte_min` at all, so the desk's own universe reached a tenor R18 kills on
    sight -- the same proposer/engine desync this repository already paid for
    when the proposer's liquidity test disagreed with R3's.
    """
    today = DAY
    later = DAY + dt.timedelta(days=15)
    intents, _result, state, _cfg = _propose(
        _book((today, 0.45), (later, 0.43),
              buy=[_quote(395.0, "P", today, bid=1.19, ask=1.21, delta=-0.25, theta=-0.30),
                   _quote(385.0, "P", later, bid=1.49, ask=1.51, delta=-0.25, theta=-0.10)]))
    expiring = f"TSLA{today:%y%m%d}P00395000"
    assert expiring not in _published(state), (
        "a contract expiring today was ranked and published although R18 "
        "refuses every one")
    assert expiring not in _symbols(intents)


def test_no_candidate_inside_the_event_kink_r10_refuses_is_scored_or_published():
    """R10 is live and the proposer did not know it.

    `Engine._term_structure` feeds `RuleContext.front_iv`/`baseline_iv` from the
    same snapshot every candidate is priced from, so `r10_event_guard` now
    refuses a front-expiry contract whenever the nearest expiry's at-the-money
    implied volatility stands `event_iv_kink_threshold` (0.15) or more above the
    median of the next three. On the 2026-09-03 capture that kink is **28.0
    points**: 72.6% at one day against 44.6%, 46.2% and 43.3% behind it.

    The proposer scored those contracts anyway, published them as buys and
    handed them to a rule certain to refuse them. The band, the tenor and the
    kink are all hard constraints, and a hard constraint applied after scoring
    is a candidate slot spent on a rejection.
    """
    front = DAY + dt.timedelta(days=1)
    mid = DAY + dt.timedelta(days=8)
    back = DAY + dt.timedelta(days=15)
    farther = DAY + dt.timedelta(days=22)
    # The front expiry decays slowly enough to clear the theta ceiling on its
    # own, so what this test measures is the kink and nothing else.
    intents, _result, state, _cfg = _propose(
        _book((front, 0.72), (mid, 0.43), (back, 0.43), (farther, 0.43),
              buy=[_quote(390.0, "P", front, bid=1.49, ask=1.51, delta=-0.22,
                          theta=-0.19, iv=0.72),
                   _quote(385.0, "P", back, bid=1.49, ask=1.51, delta=-0.25,
                          theta=-0.10, iv=0.43)]))
    rich = f"TSLA{front:%y%m%d}P00390000"
    assert rich not in _published(state), (
        "the front expiry was published as a candidate into a 29-point event "
        "premium R10 refuses")
    assert rich not in _symbols(intents)


def test_every_intent_the_proposer_emits_would_pass_the_rules_it_will_meet():
    """The durable form of all four above: ask the rules themselves.

    A proposer that emits a candidate its own risk engine must refuse is the bug
    this repository has paid for twice -- once on liquidity against R3, once on
    the delta band against R4 -- so this asserts against the rule functions
    rather than against a copy of their thresholds, and it fails the build when
    either side moves.
    """
    import statistics as st

    from tbot.compute.volatility import assess_volatility
    from tbot.risk.order import AccountState
    from tbot.risk.rules import (
        RuleContext,
        r4_single_leg_delta,
        r10_event_guard,
        r18_no_zero_dte_premium,
    )

    front = DAY + dt.timedelta(days=1)
    mid = DAY + dt.timedelta(days=8)
    back = DAY + dt.timedelta(days=15)
    farther = DAY + dt.timedelta(days=22)
    quotes = (_book((DAY, 0.72), (front, 0.72), (mid, 0.43), (back, 0.43),
                   (farther, 0.43),
              buy=[_quote(395.0, "P", DAY, bid=1.19, ask=1.21, delta=-0.25,
                          theta=-0.30, iv=0.72),
                   _quote(390.0, "P", front, bid=1.49, ask=1.51, delta=-0.22,
                          theta=-0.19, iv=0.72),
                   _quote(360.0, "P", back, bid=1.49, ask=1.51, delta=-0.05,
                          theta=-0.10),
                   _quote(385.0, "P", back, bid=1.49, ask=1.51, delta=-0.25,
                          theta=-0.10)]))
    intents, _result, _state, cfg = _propose(quotes)

    # The term structure the engine will hand R10, read off the same book by
    # the same call `Engine._term_structure` makes: the nearest expiry against
    # the median of the next three.
    readings = assess_volatility(
        ChainSnapshot(source="cboe_delayed", snapshot_ts=TS, ingest_ts=TS,
                      spot=SPOT, quotes=quotes, publisher_stamped=True), DAY)
    usable = [r.implied for _e, r in sorted(readings.items())
              if r.implied is not None and r.implied > 0]
    ctx = RuleContext(
        account=AccountState(equity=500.0, cash=500.0, buying_power=500.0),
        config=cfg, now=TS, asof=DAY,
        front_iv=usable[0], baseline_iv=st.median(usable[1:4]))
    assert intents, "the fixture must produce something for this to mean anything"
    for intent in intents:
        for rule in (r4_single_leg_delta, r18_no_zero_dte_premium,
                     r10_event_guard):
            verdict = rule(intent, ctx)
            assert verdict.passed, (
                f"{intent.legs[0].quote.occ_symbol} was proposed and "
                f"{verdict.rule} refuses it: {verdict.detail}")


# ------------------------------------------------- the order of consideration
def test_the_order_of_consideration_prices_the_decay_the_exit_ladder_charges():
    """Cheapest spread first is, on this universe, fastest decay first.

    With `max_concurrent_positions = 1` the first intent that clears the
    eighteen rules is the only trade of the cycle, so this sort -- not the
    confidence score -- chooses the contract. Absolute spread in dollars falls
    with premium and with tenor, so ordering by it ordered by cheapness and
    shortness, which on the affordable book is ordering by decay descending.
    R7's budget is $25 a day against $1-$7 of spread a round trip and has never
    been the binding constraint; decay is three to sixteen times the spread on
    the same contracts.

    Both contracts below clear every gate, the liquidity gate's 5% spread
    ceiling included. The near one costs $1.00 of spread and $15.38 of decay
    over the 2.0-hour hold; the far one costs $8.00 of spread and $3.69. The
    old sort took the $16.38 trade because it looked $7 cheaper on the only
    axis anything measured.
    """
    near = DAY + dt.timedelta(days=6)
    far = DAY + dt.timedelta(days=15)
    intents, _result, _state, _cfg = _propose(
        _book((near, 0.44), (far, 0.43),
              buy=[_quote(390.0, "P", near, bid=1.195, ask=1.205, delta=-0.22,
                          theta=-0.50),
                   _quote(385.0, "P", far, bid=1.99, ask=2.01, delta=-0.25,
                          theta=-0.12)]))
    assert len(intents) == 2, f"expected both to clear every gate, got {intents}"
    first = intents[0].legs[0].quote
    assert first.occ_symbol == f"TSLA{far:%y%m%d}P00385000", (
        f"the order of consideration put {first.occ_symbol} first: "
        f"${intents[0].round_trip_friction():.2f} of spread and "
        f"${abs(first.theta) * ExitRules().max_hold_hours / SESSION_HOURS * 100:.2f} "
        f"of decay over the hold")


def test_the_selection_changes_can_only_ever_remove_a_candidate():
    """The loosening guard, and it is the reason this file exists.

    Every constraint added here is a filter over the set the funnel already
    returned and every one of them is expressed as a refusal, so the candidate
    set after the change must be a subset of the set before it. The sort is the
    one change that is not a refusal, and a sort cannot add a member: the length
    is asserted alongside so a reordering that also admitted something would
    fail here rather than be discovered on a fill.
    """
    slow = DAY + dt.timedelta(days=8)
    later = DAY + dt.timedelta(days=15)
    quotes = (_book((slow, 0.43), (later, 0.43),
              buy=[_quote(385.0, "P", slow, bid=1.49, ask=1.51, delta=-0.25,
                          theta=-0.19),
                   _quote(380.0, "P", later, bid=1.49, ask=1.51, delta=-0.25,
                          theta=-0.12)]))
    intents, _result, state, cfg = _propose(quotes)
    # Nothing here is refused by any of the new constraints, so the universe is
    # untouched: a filter that removed one of these would have moved the desk's
    # behaviour on a book it was never meant to touch.
    assert len(intents) == 2
    assert _published(state) == {f"TSLA{slow:%y%m%d}P00385000",
                                 f"TSLA{later:%y%m%d}P00380000"}
    # The premise, stated: two intents are published while the desk can hold
    # two. Stage went from one to two on 2026-09-15 when the exposure ceiling at
    # the $1,000 float turned out to permit it (2 x $250 = $500 against $600);
    # prod clamps it back to one. The assertions above are about the funnel and
    # are unchanged either way -- this line only records what was measured.
    assert cfg["max_concurrent_positions"] == 5   # 2026-09-17: five on paper (operator: "max parallel trades can be 5"), one in prod


@pytest.mark.parametrize("theta,expected", [(-0.19, True), (-1.05, False)])
def test_the_theta_ceiling_is_read_from_the_exit_ladder_not_copied(theta, expected):
    """One number, in one place, and it bites on the rate rather than the tenor.

    The ceiling is `theta_budget * SESSION_HOURS / max_hold_hours` = 65% of
    premium a day. Copying it as a literal 0.65 would let the exit ladder be
    retuned while the entry gate went on refusing the old population -- the
    shape of defect this repository guards with a test rather than a comment.

    Both contracts here are eight days out at a $1.50 mid, so tenor decides
    nothing: -0.19 is 12.7% a day and passes, -1.05 is 70.0% and does not.
    """
    slow = DAY + dt.timedelta(days=8)
    later = DAY + dt.timedelta(days=15)
    intents, _result, _state, _cfg = _propose(
        _book((slow, 0.43), (later, 0.43),
              buy=[_quote(385.0, "P", slow, bid=1.49, ask=1.51, delta=-0.25, theta=theta)]))
    got = f"TSLA{slow:%y%m%d}P00385000" in _symbols(intents)
    assert got is expected


@pytest.mark.parametrize("horizon,theta,expected", [
    (1.0, -1.05, True),      # 70% a day: refused at 65%, inside the shipped 130%
    (1.0, -1.90, True),      # 126.7%: still inside
    (1.0, -2.05, False),     # 136.7%: over 130%
    (2.0, -1.05, False),     # prod's two hours: 70% is over 65%, as it always was
    (2.0, -0.90, True),      # 60%
])
def test_the_desk_ceiling_followed_the_entry_horizon_and_not_the_ladders_hold(
        horizon, theta, expected):
    """The desk's candidate universe through the whole news-path proposer, at the shipped horizon.

    The ceiling is ``theta_budget * SESSION_HOURS / entry_decay_horizon_hours``: 130% of premium a
    day at one hour, 65% at two. The call site handed ``_candidate_universe`` the pinned
    two-hour constant while the ladder ran one, so a 70%-a-day contract the drive was by then
    allowed to buy was one the desk could not even rank (13 Oct 2026). The ladder's own hold is
    left at its shipped one hour in every row: it is not what decides this.
    """
    slow = DAY + dt.timedelta(days=8)
    later = DAY + dt.timedelta(days=15)
    intents, _result, _state, cfg = _propose(
        _book((slow, 0.43), (later, 0.43),
              buy=[_quote(385.0, "P", slow, bid=1.49, ask=1.51, delta=-0.25, theta=theta)]),
        horizon=horizon)
    assert cfg["max_hold_hours"] == 1.0
    got = f"TSLA{slow:%y%m%d}P00385000" in _symbols(intents)
    assert got is expected
