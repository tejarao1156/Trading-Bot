"""The evidence the go-live decision rests on, and the five ways it lied.

Every test here is named for a mistake that had already reached working code
with a green suite behind it. The subject is not whether a book makes money --
it is whether the number beside the word READY was measured on the desk the
operator would actually fund, at a moment the system was working, under the
rules the desk actually runs, on contracts the account can actually buy.

The fixtures come from `test_strategy_lab` rather than being rebuilt here. That
chain is tuned -- one-tick spreads so the repriced limit fills, one volume/OI
ratio across expiries so the flow factor does not score the short book
differently for a reason that is the fixture -- and a second copy of it would
drift from the first and start testing itself.
"""
import ast
import datetime as dt
import inspect
import math

import pytest
from test_strategy_lab import chain, lab, view  # noqa: F401  (pytest fixtures)

from tbot.compute.marketview import build_view
from tbot.config import load_config
from tbot.shadow_learning.research.lab import BOOKS, BookSpec, LabBook, LabTrade
from tests.legacy_friday import LEGACY_FRIDAY

NOW = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)      # 10:30 ET
SNAP_ASOF = dt.date(2026, 9, 3)
SNAP_INGEST = dt.datetime(2026, 9, 3, 13, 50, 0, tzinfo=dt.UTC)


def _live() -> dict:
    """The config the live engine is actually deciding with.

    The guard here used to pin the float itself at $500, and it fired the day
    the operator moved it to $1,000 -- correctly, because every number in this
    module is measured against the desk's buying power. But the float is the
    wrong thing to pin: it is the operator's to change, and a test that breaks
    on a legitimate decision teaches people to edit tests.

    What the module actually depends on is the **desk ceiling** -- the most this
    account can pay for one contract, `min(max_cost_per_contract, capital *
    max_position_fraction)`. That survived the move to $1,000 unchanged at $250,
    because `max_position_fraction` went 0.50 -> 0.25 with it precisely so the
    cap and the position limit stay equal. So the ceiling is what is pinned,
    and the float is read.
    """
    # Pinned to the $250 desk ceiling every number below was measured against, ON PURPOSE
    # (FRIDAY-MODE, 19 Oct 2026, took the paper cap to $1,500: at the declared $1,000 float the
    # ceiling is $400 and the guard below rightly fires). tests/legacy_friday.py.
    cfg = load_config() | LEGACY_FRIDAY
    ceiling = min(cfg["max_cost_per_contract"],
                  cfg["capital"] * cfg["max_position_fraction"])
    assert ceiling == 250.0, (
        f"the desk ceiling is ${ceiling:,.0f}, not $250; every number in this "
        f"module is measured against what one position may cost and has gone "
        f"stale (float ${cfg['capital']:,.0f} x "
        f"{cfg['max_position_fraction']:.0%}, cap "
        f"${cfg['max_cost_per_contract']:,.0f})")
    return cfg


def _trade(book_id, *, net, opened, **kw):
    entry = 3.00
    return LabTrade(
        book_id=book_id, occ_symbol="TSLA260911C00360000", opened=opened,
        opened_at=dt.datetime.combine(opened, dt.time(14, 0), tzinfo=dt.UTC),
        closed_at=dt.datetime.combine(opened, dt.time(15, 0), tzinfo=dt.UTC),
        entry_price=entry, exit_price=entry + net / 100.0, quantity=1,
        fees=0.0, friction=10.0, held_hours=1.0, exit_reason="target", dte=3,
        delta=0.45, carried_by="chart", confidence=0.6, unusual=True,
        **{"capability_level": "L4", **kw})


def _winners(book_id, *, n=40, **kw):
    """Thirty-plus trades on thirty-plus days, winning 8 in 10. Passes the gate
    on every condition the gate can see from the trades alone."""
    day = dt.date(2026, 6, 1)
    return [_trade(book_id, net=140.0 if i % 10 < 8 else -60.0,
                   opened=day + dt.timedelta(days=i), **kw)
            for i in range(n)]


def _live_spec(**kw) -> BookSpec:
    """A book on the desk's own bar and profile, so only the thing under test
    can refuse it."""
    from tbot.shadow_learning.research.lab_gates import LIVE

    base = dict(book_id="X_test", name="under test", dte_min=8, dte_max=21,
                max_cost_per_contract=700.0, max_hold_hours=3.5,
                target_fraction=0.35, hypothesis="a hypothesis",
                gates=LIVE.name, act_threshold=LIVE.act_threshold)
    return BookSpec(**{**base, **kw})


# =====================================================================
# 1. The economics the book hands the risk engine
# =====================================================================
def test_the_economics_a_book_hands_the_risk_engine_are_named_in_its_verdict():
    """`lab_gates.NEVER_LOOSENED` names `capital` untouchable and the guard read
    the wrong door.

    `BookSpec.config` writes `capital`, `max_cost_per_contract` and
    `daily_trading_budget` into the base dict *before* the gate profile is
    overlaid, so the profile never touches them and the test that reads
    `profile.config()` sees nothing. Executed against HEAD: the live config is
    capital $500, cap $250, 1 concurrent position, budget $450; every one of the
    24 books hands the risk engine capital $5,000, a cap of $400-$1,000, 3
    concurrent positions and a budget of $1,200-$3,000.

    Funding the books at $5,000 is deliberate -- see `BOOK_CAPITAL`, where R2
    binding on the expensive books would turn the tenor axis into a measurement
    of R2. What was missing is that the verdict never said so. A book may be
    richer than the desk; it may not be richer than the desk *silently*.
    """
    live = _live()
    watched = ("capital", "max_cost_per_contract", "max_concurrent_positions",
               "daily_trading_budget")
    for spec in BOOKS:
        cfg = spec.config(live)
        raised = [k for k in watched
                  if float(cfg[k]) > float(live[k])]
        assert raised, (
            f"{spec.book_id} hands the engine nothing above the desk's own "
            f"figures; this test's premise has gone stale")
        book = LabBook.build(spec)
        book.trades = _winners(spec.book_id)
        failures = " ".join(book.readiness(n_trials=1, live_config=live).failures)
        for key in raised:
            assert key in failures, (
                f"{spec.book_id} runs {key}={cfg[key]} against the desk's "
                f"{live[key]} and its verdict never says so: {failures}")


def test_a_book_graded_without_the_desk_it_is_graded_for_is_not_ready():
    """`desk_ceiling=None` meant "the question was not asked" and passed.

    Reproduced on HEAD: clone C_middle onto the LIVE gate profile, give it 30
    winning trades on its own $700 contracts, and `book.readiness(n_trials=81)`
    returns `ready=True, failures=[]` -- "READY on 40 trades across 40 days" on
    a book whose contracts cost $700 against a desk ceiling of $250. The gate
    that decides real money had a permissive default on the one input that says
    which desk the money is for. An account size is a number that goes stale
    silently; not being told one is not a licence to assume it is fine.
    """
    book = LabBook.build(_live_spec())
    book.trades = _winners("X_test")
    verdict = book.readiness(n_trials=81)
    assert not verdict.ready, (
        f"a $700-a-contract book reached READY with no desk to compare "
        f"against: {verdict.summary()}")
    assert any("was not supplied" in f or "not known" in f
               for f in verdict.failures), verdict.failures


def test_the_lab_never_loosens_execution_through_the_book_either():
    """The guard read the profile; the risk engine reads the book.

    `NEVER_LOOSENED` is enforced on `LabGates.config` by
    `test_the_lab_never_loosens_execution`, and every key in it that a *book*
    sets goes in through `BookSpec.config`'s base dict, which that test never
    constructs. This one reads what the engine is actually handed.

    `capital` is the one permitted exception and it is not an exemption: a book
    is funded at `BOOK_CAPITAL` on purpose, and the test above requires the
    verdict to name it. Everything else -- the fill model, the fee schedule, R6,
    the desk's own bar, the sample floor -- must be untouched.
    """
    from tbot.shadow_learning.research.lab_gates import NEVER_LOOSENED

    live = _live()
    for spec in BOOKS:
        cfg = spec.config(live)
        touched = {k for k in NEVER_LOOSENED
                   if k in live and cfg.get(k) != live.get(k)}
        assert touched <= {"capital"}, (
            f"{spec.book_id} moves {sorted(touched)} on its way to the risk "
            f"engine: a book may set its own capital and nothing else that "
            f"models a fill, charges for one, or belongs to the live desk")


# =====================================================================
# 2. A degraded system is not a market condition
# =====================================================================
def test_the_lab_does_not_open_a_position_while_the_system_is_degraded(lab, view):  # noqa: F811
    """"Periods when the system was degraded are excluded. An outage is not a
    market condition." The live loop honours it; the side desk that produces
    100% of the go-live evidence did not.

    `_run_lab` is gated on `may_close`, which health.py grants to L4, L3,
    L2_DEFENSIVE and L1_FROZEN -- correct for exits, because closing is how risk
    is reduced. `_run_entries` had no ladder gate of any kind: a grep for
    ladder|Level|capability|degrad over the whole of lab.py returned zero hits.
    So on the cycle the kill switch fires, or with a critical chain source dead,
    the desk refuses every entry and records the refusal as an outage while the
    24 books keep opening against whatever marks are left.
    """
    healthy = lab.run_cycle(view, now=NOW, capability_level="L4")
    assert any(b.get("opened") for b in healthy["books"].values()), \
        "no book opened at L4, so the degraded case below proves nothing"

    for book in lab.books:
        book.portfolio.positions.clear()
        book.trades.clear()
        book.open_meta.clear()
    later = NOW + dt.timedelta(minutes=1)
    degraded = lab.run_cycle(view, now=later, capability_level="L2")
    assert not any(b.get("opened") for b in degraded["books"].values()), (
        "a book opened a position at L2_DEFENSIVE, where the desk is managing "
        "and exiting only")


def test_the_ladder_can_be_handed_to_the_lab_in_any_of_its_three_spellings():
    """The application holds a `Level`; whether it passes the enum, its value or
    its name is not this module's business.

    A lab that understood only one of the three would record ``""`` for the
    other two -- an unknown level, excluded from every verdict -- and the
    symptom would be a lab that silently stopped producing gradeable evidence
    while every test passed. Anything it does not recognise is ``""`` on
    purpose: the *shape* of a caller's argument must never be able to turn a
    degraded session into a healthy record.
    """
    from tbot.ops.health import Level
    from tbot.shadow_learning.research.lab import _capability, _may_open

    for spelling in (Level.L2_DEFENSIVE, Level.L2_DEFENSIVE.value,
                     Level.L2_DEFENSIVE.name, "l2"):
        assert _capability(spelling) == "L2", spelling
        assert not _may_open(_capability(spelling)), spelling
    assert _capability(Level.L4_FULL) == "L4"
    assert _may_open("L4") and _may_open("L3")
    assert not _may_open("L1") and not _may_open("L0")
    # Unrecognised is unknown, and unknown opens as it always did while being
    # graded as nothing.
    assert _capability("nonsense") == ""
    assert _capability(None) == ""
    assert _may_open("")


def test_a_trade_taken_while_degraded_never_enters_the_readiness_sample():
    """`LabTrade` carried no capability level, so once a degraded round trip was
    in the journal, `replay()` restored it forever with no field that could
    exclude it.

    2026-09-09 is the precedent: `yahoo_chain` read `dead` on 21 consecutive
    cycles and every order in the ledger is stamped L3. One step worse -- a
    *critical* chain source dead -- is L2, and thirty such trades in one
    degraded fortnight is a readiness verdict about a broken feed reported as a
    verdict about a strategy.

    Excluded from the sample rather than failed outright, which is the same
    treatment the live loop's `Reflection.usable_for_learning` gives: an outage
    removes observations, it does not condemn the strategy. What it must never
    do is go unmentioned, so the count travels in the notes.
    """
    live = _live()
    spec = _live_spec(max_cost_per_contract=250.0)
    book = LabBook.build(spec)
    book.trades = (_winners("X_test", n=32)
                   + _winners("X_test", n=8, capability_level="L2"))
    verdict = book.readiness(n_trials=1, live_config=live)
    assert verdict.trades == 32, (
        f"{verdict.trades} trades graded from 32 healthy and 8 degraded ones")
    assert any("degrad" in n or "L2" in n for n in verdict.notes), verdict.notes


def test_a_trade_whose_capability_level_was_never_recorded_is_not_assumed_healthy():
    """Unknown is not the favourable value, here as everywhere else.

    Every row in the live journal predates the field. Reading silence as L4
    would credit the whole existing record with a health nobody measured, which
    is the invented-data direction; the row counts toward nothing instead, and
    the exclusion is named so a book showing 0 of 40 graded is readable rather
    than mysterious.
    """
    live = _live()
    book = LabBook.build(_live_spec(max_cost_per_contract=250.0))
    book.trades = _winners("X_test", capability_level="")
    verdict = book.readiness(n_trials=1, live_config=live)
    assert verdict.trades == 0, (
        f"{verdict.trades} trades graded from 40 whose capability level was "
        f"never recorded")
    assert any("40" in n for n in verdict.notes), verdict.notes


def test_the_capability_level_survives_the_journal(lab, view):  # noqa: F811
    """Provenance travels with the result, across a restart too.

    A level written on the open row and lost on replay is a level that exists
    for exactly as long as the process does, and the supervisor restarted six
    times in four days.
    """
    from tbot.shadow_learning.research.lab import _trade_from_row

    lab.run_cycle(view, now=NOW, capability_level="L3")
    opens = [r for r in lab.journal.rows if r.get("event") == "open"]
    assert opens, "nothing opened, so nothing was recorded"
    assert all(r.get("capability_level") == "L3" for r in opens), opens[0]

    row = dict(opens[0])
    row.update(event="close", exit=4.0, opened_at=row["ts"],
               ts=(NOW + dt.timedelta(hours=1)).isoformat())
    assert _trade_from_row(row).capability_level == "L3"


# =====================================================================
# 3. A clock is not a rule, on the trades and not only on the spec
# =====================================================================
def test_a_clock_triggered_record_is_refused_by_what_the_trades_say():
    """The refusal read `self.spec.schedule` -- today's roster -- while the
    record it was grading carried its own `trigger`.

    `LabTrade.trigger` exists precisely because "reading today's spec would
    relabel yesterday's record the moment a book gained or lost a schedule", and
    the readiness gate was the one reader still doing it. A book whose schedule
    is removed in a roster edit keeps forty clock-triggered round trips and,
    until this test, was graded as though a rule had chosen every one of them.
    """
    live = _live()
    book = LabBook.build(_live_spec(max_cost_per_contract=250.0))
    assert book.spec.schedule is None, "the spec must not be what refuses it"
    book.trades = _winners("X_test", trigger="clock", scheduled_at="09:46")
    verdict = book.readiness(n_trials=1, live_config=live)
    assert not verdict.ready
    assert "CLOCK-TRIGGERED" in verdict.failures[0], verdict.failures
    assert "CLOCK-TRIGGERED" in verdict.summary()


def test_a_clock_triggered_trade_is_never_pooled_with_a_rule_selected_one():
    """Pooling a schedule with a prediction reads a clock as a view.

    `LabBook.readiness` refuses a clock book outright; a *mixed* record was the
    remaining hole, and it is the one the live gate has today -- four resolved
    rows, all `carried_by: opening_drive`, pooled with anything a rule selects
    and reported as one win rate.
    """
    live = _live()
    book = LabBook.build(_live_spec(max_cost_per_contract=250.0))
    book.trades = (_winners("X_test", n=20)
                   + _winners("X_test", n=20, trigger="clock"))
    verdict = book.readiness(n_trials=1, live_config=live)
    assert not verdict.ready
    assert "CLOCK-TRIGGERED" in verdict.failures[0], verdict.failures
    assert "20" in verdict.failures[0], verdict.failures


# =====================================================================
# 4. The volatility the buyer actually pays
# =====================================================================
def _closes_for(vol: float, n: int = 40) -> list[float]:
    """A close series whose 21-day realised volatility is ``vol``, near enough.

    Alternating +/- r, so the population standard deviation of the log returns
    is r to within the mean's own 1/21, and the annualised figure is
    r * sqrt(252).
    """
    r = vol / math.sqrt(252)
    closes = [100.0]
    for i in range(n):
        closes.append(closes[-1] * math.exp(r if i % 2 == 0 else -r))
    return closes


def _buyable(snapshot):
    """The contracts the live $500 desk could actually buy on this capture."""
    cfg = _live()
    view_ = build_view(snapshot, [], now=SNAP_INGEST)
    ceiling = min(float(cfg["max_cost_per_contract"]),
                  float(cfg["capital"]) * float(cfg["max_position_fraction"]))
    assert ceiling == 250.0
    return view_.affordable(
        config=cfg, max_cost=ceiling, dte_min=0, dte_max=45,
        delta_min=cfg["single_leg_delta_min"],
        delta_max=cfg["single_leg_delta_max"], limit=10_000)


def test_the_volatility_reading_and_the_buyable_set_are_never_disjoint(snapshot):
    """The one number that decides whether the bot is overpaying for volatility
    was measured on a strike set the account is structurally barred from buying.

    Measured on the 2026-09-03 Cboe capture, spot $372.805: at the $250
    per-contract ceiling the funnel leaves **17** contracts, the nearest of them
    **2.76%** out of the money, median 5.45% and furthest 12.66%. The window
    `assess_volatility` took its implied from is 2.0% of spot, so **0 of 17**
    are inside it -- the sample the penalty is computed on and the set the desk
    can trade do not intersect at all.

    That condition, not the skew, is the defect, and it is what this test
    guards: if a future chain moves the buyable set outside the band the reading
    is drawn from, this fails rather than quietly understating the premium
    again.
    """
    from tbot.compute.volatility import BUYER_NEAR_SPOT, NEAR_SPOT

    rows = _buyable(snapshot)
    assert rows, "nothing is buyable on this capture; the premise has gone stale"
    spot = snapshot.spot
    away = sorted(abs(r.strike - spot) / spot for r in rows)
    assert not [m for m in away if m <= NEAR_SPOT], (
        f"the near-spot window now contains buyable contracts; this test's own "
        f"premise has changed and the numbers in it are stale: {away[:3]}")
    outside = [m for m in away if m > BUYER_NEAR_SPOT]
    assert not outside, (
        f"{len(outside)} of {len(away)} contracts the desk can buy sit outside "
        f"the {BUYER_NEAR_SPOT:.1%} band the volatility penalty is measured "
        f"over, the furthest at {away[-1]:.2%}: the number that decides whether "
        f"the bot is overpaying is again being read off strikes it cannot buy")


def test_the_volatility_penalty_is_measured_where_the_account_can_actually_buy(snapshot):
    """The error is one-directional: the penalty applied is always smaller than
    the premium actually being paid.

    Measured on the same capture, against each contract's own implied
    volatility: the 17 buyable contracts exceed their expiry's at-the-money
    median by a median of **5.45 points** and by as much as **13.98**
    (TSLA260904C00400000, own IV 86.55% against an ATM median of 72.58%). A
    5.45-point understatement is exactly the width of `FAIR_BAND`, so it is the
    whole difference between "fair, no penalty" and "rich, penalised".

    The at-the-money median stays as `implied` -- it is the right summary for
    the term-structure panel and it is what R10's kink is measured on. What the
    *decision* reads is `paid`, which can only be the richer of the two, so this
    correction can never turn into a discount on any chain.
    """
    from tbot.compute.volatility import Richness, assess_volatility

    readings = assess_volatility(snapshot, SNAP_ASOF,
                                 daily_closes=_closes_for(0.40))
    assert readings
    for r in readings.values():
        assert r.paid is not None
        assert r.paid >= r.implied, (
            f"{r.expiry}: the buyer's reading {r.paid:.4f} came back below the "
            f"at-the-money {r.implied:.4f}; the correction may only penalise")
        assert r.buyer_factor <= 1.0 or r.richness is Richness.CHEAP

    # The 6-day expiry, which is where the account trades: 44.57% at the money
    # over 12 contracts, against 48.09% over the 80 in the band it can buy in,
    # on a 40.0% realised baseline. The first is inside the 5-point fair band
    # and is charged nothing; the second is not.
    six = readings[dt.date(2026, 9, 9)]
    assert six.implied == pytest.approx(0.4457, abs=5e-4)
    assert six.contracts == 12
    assert six.paid == pytest.approx(0.4809, abs=5e-4)
    assert six.buyer_contracts == 80
    assert six.richness is Richness.RICH, (
        "the expiry the desk buys in reads FAIR on the strikes it cannot buy")
    assert six.buyer_factor < 1.0


# =====================================================================
# 5. One exit predicate, not two
# =====================================================================
def _should_exit_calls(module) -> list[set[str]]:
    """Every keyword each `should_exit(...)` call site in ``module`` passes."""
    tree = ast.parse(inspect.getsource(module))
    return [{kw.arg for kw in node.keywords if kw.arg}
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "should_exit"]


def test_the_lab_and_the_desk_close_on_the_same_predicate():
    """The lab stopped on the mid while the desk stops on the bid.

    `sellable_mark`'s own docstring names this as the reason it lives beside
    `should_exit`: "the Strategy Lab closes its books through the same rules.
    Two copies of the price an exit is offered at is exactly the parallel
    predicate this repository has already paid for once." The lab passed the
    `exit_limit` half and dropped the trigger half, so `should_exit` took its
    documented fallback and measured every lab stop on the mid -- later than the
    desk's by exactly half a spread, a median 0.88% of entry and p90 1.39%.

    Guarded structurally rather than by memory: whatever keyword the engine
    passes, the lab must pass too. The dollar effect is small -- 231 of 139,000
    replayed decisions moved, $0.02 a position -- which is precisely why it
    would never have shown up as a discrepancy anyone investigated. What it
    costs is that the two numbers are not comparable, on the one comparison the
    funding decision rests on.
    """
    from tbot import engine
    from tbot.shadow_learning.research import lab as lab_module

    desk = _should_exit_calls(engine)
    side = _should_exit_calls(lab_module)
    assert desk and side, "a call site moved; this guard is reading nothing"
    expected = set().union(*desk)
    for passed in side:
        assert expected <= passed, (
            f"the engine passes {sorted(expected - passed)} to should_exit and "
            f"the lab does not: two copies of the price an exit is offered at")
