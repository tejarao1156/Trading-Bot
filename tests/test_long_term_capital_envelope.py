"""B3 (28 Oct 2026): the operator's "we can have 2,000 dollars at place" envelope on the
long-term strategy's own `long_term_capital_dollars`, enforced for the first time.

Before this build the dial was read into `tbot.paper_trading.compute.long_term.LongTermProfile.
capital_dollars` and never consulted by any rule. An independent verifier's run
(`docs/audit/fix-INTEGRATION-FINAL-verify.md`, section 1, item B3) filled five $500 long-term
lots -- $2,500 of open cost against a $2,000 dial -- with only R20's unrelated 5-fires-a-day cap,
not this dial, stopping a sixth. `R21` (`tbot.risk.rules.r21_long_term_capital_envelope`) closes
that gap: it refuses a new long-term candidate when every CURRENTLY OPEN long-term lot's cost
basis, summed fresh for this candidate (`AccountState.long_term_open_cost`, produced by
`Engine._account_state`, never a count taken once per tick), plus the candidate's own cost would
cross the envelope.

Two layers:
  * rule-level, directly against `r21_long_term_capital_envelope` and through `evaluate` with the
    real `RULES` list (fast, precise boundaries);
  * engine-level, through a real `Engine.tick`, with real open `Portfolio` positions and a real
    `LongTermLog` -- the property B3 actually asked for: the count is read LIVE off the book,
    not a stale snapshot.
"""
import datetime as dt

from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitRules
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import LONG_TERM, RULES, evaluate, r21_long_term_capital_envelope
from tests.test_long_term_exit_isolation import bought
from tests.test_risk_rules import account, ctx, quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
OPENED_EARLIER = dt.datetime(2026, 8, 20, 9, 45, tzinfo=ET)


def _candidate(occ: str, strike: float, *, strategy: str | None = LONG_TERM) -> OrderIntent:
    # 2026-09-25 (as tests/test_long_term_double_spend.py uses): before Q3 2026 deliveries
    # (10-02) and earnings (10-21), so R17's earnings-spanning refusal never enters this
    # picture -- the property under test is R21's envelope, not the earnings gate.
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 9, 25), strike=strike,
             bid=4.90, ask=5.00, last=4.95, delta=0.35, open_interest=500)
    meta = None if strategy is None else {"strategy": strategy}
    return OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=5.00,
                       submitted_at=OPEN, profit_target=75.0, quote_age_s=10.0,
                       underlying_age_s=5.0, meta=meta)


# ============================================================= rule level, direct and precise
def test_r21_is_a_no_op_for_every_non_long_term_intent():
    """R21 must answer `ok` for an intent with no `meta["strategy"] == LONG_TERM`, however deep
    the long-term book already is -- it never silently refuses something only the strategy's own
    envelope is supposed to judge."""
    cfg = {"long_term_capital_dollars": 2000.0}
    c = ctx(account=account(long_term_open_cost=99_999.0), config=cfg)
    ordinary = _candidate("TSLA260925C00400000", 400.0, strategy=None)
    assert r21_long_term_capital_envelope(ordinary, c).passed
    macd = _candidate("TSLA260925C00400000", 400.0, strategy="macd_rsi")
    assert r21_long_term_capital_envelope(macd, c).passed


def test_r21_refused_the_lot_that_would_cross_the_two_thousand_dollar_envelope():
    """$2,000 already open in long-term lots plus a $500 candidate reaches $2,500, over the
    $2,000 dial -- refused, and the refusal names R21."""
    cfg = {"long_term_capital_dollars": 2000.0}
    c = ctx(account=account(long_term_open_cost=2000.0), config=cfg)
    intent = _candidate("TSLA260925C00440000", 440.0)
    v = r21_long_term_capital_envelope(intent, c)
    assert not v.passed, "a candidate that would push the envelope to $2,500 was allowed"
    assert v.rule == "R21"
    assert "2,000" in v.detail and "2,500" in v.detail


def test_r21_passed_at_exactly_the_envelope_boundary():
    """$1,500 already open plus a $500 candidate reaches exactly $2,000 -- not OVER the
    envelope, so this one still passes. The boundary is `>`, not `>=`: the operator's dial is
    an envelope on money in place, and $2,000 of it is still inside $2,000."""
    cfg = {"long_term_capital_dollars": 2000.0}
    c = ctx(account=account(long_term_open_cost=1500.0), config=cfg)
    intent = _candidate("TSLA260925C00430000", 430.0)
    v = r21_long_term_capital_envelope(intent, c)
    assert v.passed, v.detail


def test_r21_envelope_of_zero_means_no_ceiling():
    """`long_term_capital_dollars` of 0 (or missing) means NO envelope, the same "0 means no
    ceiling" convention R16's `max_cost_per_contract` and R2's dollar ceiling already use -- a
    blank or mistyped dial must never flip into refusing every long-term candidate."""
    cfg = {"long_term_capital_dollars": 0.0}
    c = ctx(account=account(long_term_open_cost=999_999.0), config=cfg)
    intent = _candidate("TSLA260925C00450000", 450.0)
    assert r21_long_term_capital_envelope(intent, c).passed


def test_r21_is_wired_into_the_live_rules_list():
    assert r21_long_term_capital_envelope in RULES, "R21 is declared but never evaluated"


def test_mutation_without_r21_the_two_thousand_dollar_envelope_was_not_enforced_by_anything_else():
    """The mutation performed for real, through the live `RULES` list: with R21 evaluated, a
    candidate that would push $2,000 of open long-term cost to $2,500 is refused; with R21
    removed from the list (the exact state of the tree before this fix -- the dial parsed, never
    consulted), the SAME candidate, against the SAME account state, is allowed. This reproduces
    `docs/audit/fix-INTEGRATION-FINAL-verify.md`'s B3 finding (five $500 lots filled, $2,500
    open, only R20's unrelated 5-fires cap stopping a sixth) as a single assertion.
    """
    cfg = {**load_config(env={}), "capital": 10_000.0, "max_cost_per_contract": 0,
          "daily_trading_budget": 0, "max_trades_per_day": 0, "long_term_max_fires_per_day": 10,
          "long_term_capital_dollars": 2000.0, "max_total_exposure_fraction": 0.95,
          "max_concurrent_positions": 10}
    c = ctx(account=account(long_term_open_cost=2000.0, open_positions=4, equity=10_000.0,
                            cash=10_000.0, buying_power=10_000.0, maintenance_excess=10_000.0),
            config=cfg)
    intent = _candidate("TSLA260925C00440000", 440.0)

    with_r21 = evaluate(intent, c)
    assert not with_r21.allowed, f"R21 did not refuse it: {with_r21}"
    assert "R21" in with_r21.reason_codes

    without_r21 = evaluate(
        intent, c, rules=[r for r in RULES if r is not r21_long_term_capital_envelope])
    assert without_r21.allowed, (
        f"the mutation's premise is wrong: something else already refused this candidate "
        f"without R21: {without_r21}")


# ======================================================= engine level, live book, not a count
def _engine(pf: Portfolio, snap: ChainSnapshot, ltlog: LongTermLog, cfg: dict,
           marks: dict, *, propose) -> Engine:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(OPEN.astimezone(dt.UTC), content_ts=OPEN.astimezone(dt.UTC))
    ladder = CapabilityLadder(reg)
    ladder.evaluate(OPEN, market_open=True)
    ladder.evaluate(OPEN, market_open=True)
    return Engine(
        ladder=ladder, portfolio=pf, broker=SimulatedBroker(clock=OPEN), config=cfg,
        fetch_news=lambda _now: [], fetch_chain=lambda _now: snap, propose=propose,
        exit_rules=ExitRules(), dry_run=False, marks=lambda: marks,
        long_term_lot=lambda pos: ltlog.lot_side(pos) is not None,
    )


def _cfg() -> dict:
    return {**load_config(env={}), "capital": 10_000.0, "max_cost_per_contract": 0,
           "daily_trading_budget": 0, "max_trades_per_day": 0,
           "long_term_max_fires_per_day": 10, "long_term_capital_dollars": 2000.0,
           "max_total_exposure_fraction": 0.95, "max_concurrent_positions": 10}


def _entries(result) -> list:
    return [o for o in result.orders if not (o.intent.meta or {}).get("exit")]


def test_a_fifth_live_lot_that_would_cross_the_envelope_was_refused_end_to_end():
    """Four long-term lots are ALREADY open at $500 each ($2,000 of real, live cost basis in
    the `Portfolio`) -- not a count anyone cached, the actual book. A fifth $500 candidate is
    proposed through a real `Engine.tick`. It is refused: $2,000 + $500 = $2,500 is over the
    $2,000 envelope.
    """
    occs_open = ["TSLA260925C00400000", "TSLA260925C00410000",
                "TSLA260925C00420000", "TSLA260925C00430000"]
    pf = Portfolio(starting_cash=10_000.0)
    ltlog = LongTermLog(path=None)
    marks = {}
    for occ in occs_open:
        bought(pf, occ, 5.00, OPENED_EARLIER)
        ltlog.note_entry(dt.date(2026, 8, 20), occ=occ, filled_at=OPENED_EARLIER, side="call",
                         qty=1)
        marks[occ] = 5.00
    assert pf.float_equity(marks) - pf.float_cash == 2000.0, (
        "the fixture's premise is wrong: four $500 lots are not $2,000 of live cost")

    new_occ = "TSLA260925C00440000"
    candidate = _candidate(new_occ, 440.0)
    new_q = candidate.legs[0].quote
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[new_q])

    eng = _engine(pf, snap, ltlog, _cfg(), marks, propose=lambda *_: [candidate])
    result = eng.tick(OPEN)

    filled = _entries(result)
    assert not filled, (
        f"a long-term lot that would push $2,000 of live open cost to $2,500 filled anyway: "
        f"{[o.intent.legs[0].quote.occ_symbol for o in filled]}")
    refusal_codes = {code for d in result.decisions for code in d.reason_codes}
    assert "R21" in refusal_codes, f"the fifth lot was not refused by R21: {refusal_codes}"


def test_control_a_fourth_live_lot_landing_exactly_at_the_envelope_still_filled():
    """The control: only THREE long-term lots are already open ($1,500 of live cost). The
    fourth $500 candidate reaches exactly $2,000 -- inside the envelope -- and fills. This
    proves the refusal above is the envelope actually binding, not R21 (or anything else)
    blanket-refusing every long-term candidate once the book is non-empty.
    """
    occs_open = ["TSLA260925C00400000", "TSLA260925C00410000", "TSLA260925C00420000"]
    pf = Portfolio(starting_cash=10_000.0)
    ltlog = LongTermLog(path=None)
    marks = {}
    for occ in occs_open:
        bought(pf, occ, 5.00, OPENED_EARLIER)
        ltlog.note_entry(dt.date(2026, 8, 20), occ=occ, filled_at=OPENED_EARLIER, side="call",
                         qty=1)
        marks[occ] = 5.00
    assert pf.float_equity(marks) - pf.float_cash == 1500.0, (
        "the fixture's premise is wrong: three $500 lots are not $1,500 of live cost")

    new_occ = "TSLA260925C00430000"
    candidate = _candidate(new_occ, 430.0)
    new_q = candidate.legs[0].quote
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[new_q])

    eng = _engine(pf, snap, ltlog, _cfg(), marks, propose=lambda *_: [candidate])
    result = eng.tick(OPEN)

    filled = _entries(result)
    assert filled, (
        f"the control candidate (exactly at the $2,000 boundary) did not fill: {result.errors}; "
        f"decisions: {[(d.reason_codes) for d in result.decisions if not d.allowed]}")


def test_mutation_with_the_long_term_lot_hook_unwired_the_live_envelope_was_blind():
    """Mutation: the exact state of a hand-built `Engine` with no `long_term_lot` hook (today's
    default for every OTHER test and every OTHER proposer) -- `AccountState.long_term_open_cost`
    reads 0.0 no matter how much is actually open, because `Engine._is_long_term_lot` cannot see
    which positions are this strategy's own. Reproduces the fifth-lot scenario above with the
    hook removed: R21 now sees an empty long-term book and allows it, which is exactly the B3
    defect this whole file guards against -- the fix is not "R21 exists", it is "R21 is fed a
    LIVE count of what is actually open", and this proves the second half is load-bearing too.
    """
    occs_open = ["TSLA260925C00400000", "TSLA260925C00410000",
                "TSLA260925C00420000", "TSLA260925C00430000"]
    pf = Portfolio(starting_cash=10_000.0)
    marks = {}
    for occ in occs_open:
        bought(pf, occ, 5.00, OPENED_EARLIER)
        marks[occ] = 5.00

    new_occ = "TSLA260925C00440000"
    candidate = _candidate(new_occ, 440.0)
    new_q = candidate.legs[0].quote
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[new_q])

    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(OPEN.astimezone(dt.UTC), content_ts=OPEN.astimezone(dt.UTC))
    ladder = CapabilityLadder(reg)
    ladder.evaluate(OPEN, market_open=True)
    ladder.evaluate(OPEN, market_open=True)
    eng = Engine(
        ladder=ladder, portfolio=pf, broker=SimulatedBroker(clock=OPEN), config=_cfg(),
        fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
        propose=lambda *_: [candidate], exit_rules=ExitRules(), dry_run=False,
        marks=lambda: marks,
        # the mutation: no long_term_lot hook, so the engine cannot tell these four positions
        # are the long-term strategy's own.
    )
    result = eng.tick(OPEN)
    filled = _entries(result)
    assert filled, (
        "with the hook unwired the fifth lot should have been wrongly ALLOWED (R21 sees an "
        f"empty long-term book); it was refused instead: {result.errors}")
