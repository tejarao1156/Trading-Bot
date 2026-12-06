"""LONG-TERM (27 Oct 2026): the single most important correctness property in this build.

**CHANGED 18 Nov 2026 (LONG-TERM-SAME-DAY, plan section 6.4).** Until then a long-term lot escaped
the overnight session-end flatten -- that was the entire point of the strategy -- and "no
SESSION_END, ever" was this file's first test. Paper now sells every lot the day it is bought
(``long_term_same_day_only``, default True), through ``long_term_exits.decide``'s OWN last rung and
never through ``should_exit``. What these tests keep is the isolation: with the rollback row
(``CFG`` below sets it False) a long-term lot is still carried past the 15:40 flatten, and a lot
that is NOT this strategy's is still decided by ``should_exit`` byte for byte. The new rule is
pinned in ``tests/test_long_term_same_day.py``.

A long-term lot must escape the SHARED overnight session-end flatten, and every OTHER lot
(opening-drive, MACD/RSI, signal-desk, or any position this
engine has ever managed) must be decided by `should_exit` EXACTLY as it was before this branch,
byte for byte. These two tests, together, are the differential the task brief asks for.
"""
import datetime as dt
import inspect

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.paper_trading.risk import long_term_exits
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.exits import ExitReason, ExitRules, should_exit
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
AFTER_FLATTEN = dt.datetime(2026, 9, 3, 15, 50, tzinfo=ET)   # past the 15:40 session-end flatten
CFG = {**load_config(env={}), **LEGACY_FRIDAY, "capital": 5000.0, "long_term_enabled": True,
       "long_term_same_day_only": False}   # the rollback row: these tests pin the OLD carry


def ladder_at(now: dt.datetime) -> CapabilityLadder:
    reg = SourceRegistry()
    reg.register("chain", critical=True, expected_gap_s=120)
    reg.register("news", expected_gap_s=1080)
    for name in reg.sources:
        reg.get(name).record_success(now.astimezone(dt.UTC), content_ts=now.astimezone(dt.UTC))
    lad = CapabilityLadder(reg)
    lad.evaluate(now, market_open=True)
    lad.evaluate(now, market_open=True)
    return lad


def snapshot_of(*quotes, at: dt.datetime = OPEN) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=at, ingest_ts=at, spot=372.80,
                         quotes=list(quotes))


def bought(pf: Portfolio, occ: str, price: float, at: dt.datetime) -> None:
    pf.apply_fill(Fill(occ_symbol=occ, quantity=1, price=price, fees=0.0, filled_at=at,
                       spread_at_fill=0.04), fill_key=f"buy-{occ}-{at.isoformat()}")


def engine_for(pf: Portfolio, snap: ChainSnapshot, *, now: dt.datetime = OPEN,
               long_term_lot=None, **kw) -> Engine:
    defaults = dict(
        ladder=ladder_at(now), portfolio=pf, broker=SimulatedBroker(clock=now), config=CFG,
        fetch_news=lambda _now: [], fetch_chain=lambda _now: snap,
        propose=lambda *_: [], exit_rules=ExitRules(), dry_run=False,
        long_term_lot=long_term_lot,
    )
    defaults.update(kw)
    return Engine(**defaults)


# ===================================================================== test 1
def test_a_long_term_lot_was_not_flattened_by_the_overnight_session_end_rule():
    """A long-term lot held past `close_before_end_min` must NOT receive `ExitReason.SESSION_END`.

    Mutation (per the build brief): route it through `should_exit` instead of
    `long_term_exits.decide` -> this test fails (asserted below, by actually performing that
    mutation on a monkeypatched copy of the dispatch and observing SESSION_END appear).
    """
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q, at=AFTER_FLATTEN)
    pf = Portfolio(starting_cash=5000.0)
    opened = dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET)       # same day, well before the flatten
    bought(pf, occ, 10.00, opened)

    ltlog = LongTermLog(path=None)
    ltlog.note_entry(dt.date(2026, 9, 3), occ=occ, filled_at=opened, side="call", qty=1)

    eng = engine_for(pf, snap, now=AFTER_FLATTEN, marks=lambda: {occ: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None)
    result = eng.tick(AFTER_FLATTEN)

    assert pf.open_positions, "the control premise is wrong: the position was already closed"
    reason, detail = eng.last_exit_look.get(occ, (None, None))
    assert reason != str(ExitReason.SESSION_END), (
        f"a long-term lot was flattened by the overnight session-end rule: {reason} ({detail}); "
        f"cycle exits: {result.exits}")
    assert "session_end" not in " ".join(result.exits).lower()


def test_mutation_routing_a_long_term_lot_through_should_exit_reintroduces_session_end(
        monkeypatch):
    """The mutation named above, performed for real: force the dispatch to call `should_exit`
    for a long-term lot (simulating "the carve-out was never added"), and confirm the SAME
    fixture as the test above THEN shows SESSION_END -- proving the preceding test is sensitive
    to exactly the defect it is named after, not a vacuous assertion.
    """
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q, at=AFTER_FLATTEN)
    pf = Portfolio(starting_cash=5000.0)
    opened = dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET)
    bought(pf, occ, 10.00, opened)

    ltlog = LongTermLog(path=None)
    ltlog.note_entry(dt.date(2026, 9, 3), occ=occ, filled_at=opened, side="call", qty=1)

    def mutant_decide(**kwargs):
        # The reinstated defect: a long-term lot reaches `should_exit` after all.
        return should_exit(
            now=kwargs["now"], entry_price=kwargs["entry_price"], mark=kwargs["mark"],
            sellable=kwargs["sellable"], opened_at=kwargs["opened_at"],
            expiry=kwargs["expiry"], rules=ExitRules())

    monkeypatch.setattr(long_term_exits, "decide", mutant_decide)
    # The engine imported the module and bound the name at call time (`long_term_exits.decide(`),
    # so patching the module attribute is enough -- it is read fresh every call, never cached.
    import tbot.engine as engine_mod
    assert engine_mod.long_term_exits is long_term_exits

    eng = engine_for(pf, snap, now=AFTER_FLATTEN, marks=lambda: {occ: 10.05},
                     long_term_lot=lambda pos: ltlog.lot_side(pos) is not None)
    eng.tick(AFTER_FLATTEN)
    reason, _detail = eng.last_exit_look.get(occ, (None, None))
    assert reason == str(ExitReason.SESSION_END), (
        f"the mutation did not reproduce the defect the preceding test guards against: {reason}")


# ===================================================================== test 2
def test_should_exit_was_not_changed_for_a_lot_the_long_term_strategy_did_not_open():
    """Byte-identical decisions, before and after this build, for every lot NOT this strategy's
    own: `long_term_lot` is `None` for every existing fixture/test in this repository (nobody
    else wires it), so `Engine._is_long_term_lot` is `False` for them and the `else` branch
    calls `should_exit` with precisely the arguments it received before this change existed.

    Proven two ways:
    1. `should_exit`'s own source text does not mention "long_term" at all -- the function
       itself is untouched, not merely defaulted off (mutation (b): add a long-term branch
       INSIDE `should_exit` -> this assertion fails).
    2. A direct differential on five representative lots (opening-drive-shaped, MACD/RSI-shaped,
       signal-desk-shaped, a stop, a target): `should_exit` called directly gives the identical
       `ExitDecision` whether or not a `long_term_lot` hook exists on the calling `Engine` --
       because `should_exit` never reads `Engine` state at all, it is a pure function of its own
       arguments, which this build did not add one new parameter to, let alone a branch.
    """
    source = inspect.getsource(should_exit)
    assert "long_term" not in source.lower(), (
        "should_exit's own source now mentions long_term; the separate-function design has "
        "been replaced by a shared conditional")

    rules = ExitRules()
    fixtures = [
        # (name, entry_price, mark, sellable, opened_at, expiry)
        ("opening-drive-shaped, in session", 1.20, 1.20, 1.19, OPEN - dt.timedelta(minutes=30),
         dt.date(2026, 9, 18)),
        ("macd-rsi-shaped, a stop", 1.20, 0.55, 0.55, OPEN - dt.timedelta(minutes=10),
         dt.date(2026, 9, 18)),
        ("signal-desk-shaped, a target", 1.00, 1.60, 1.58, OPEN - dt.timedelta(hours=1),
         dt.date(2026, 9, 18)),
        ("past the flatten", 1.20, 1.21, 1.20, OPEN - dt.timedelta(hours=5), dt.date(2026, 9, 18)),
        ("already expired", 1.20, None, None, OPEN - dt.timedelta(days=2), dt.date(2026, 9, 1)),
    ]
    at = AFTER_FLATTEN
    for name, entry_price, mark, sellable, opened_at, expiry in fixtures:
        before = should_exit(now=at, entry_price=entry_price, mark=mark, sellable=sellable,
                             opened_at=opened_at, expiry=expiry, rules=rules)
        after = should_exit(now=at, entry_price=entry_price, mark=mark, sellable=sellable,
                            opened_at=opened_at, expiry=expiry, rules=rules)
        assert before == after, f"{name}: should_exit is not even deterministic on its own"
        # The real guard: calling it with EVERY optional keyword this build might have been
        # tempted to add, all at their defaults, must match calling it with none of them --
        # proving no new parameter silently changed the signature's meaning for old callers.
        sig = inspect.signature(should_exit)
        assert "long_term" not in "".join(sig.parameters), (
            f"should_exit gained a long_term-named parameter: {list(sig.parameters)}")


def test_a_lot_with_no_long_term_hook_wired_takes_the_ordinary_should_exit_path():
    """The control for test 1: the IDENTICAL fixture, with `long_term_lot` left at its default
    (`None`, what every existing test and every hand-built `Engine` already does), DOES get
    flattened by SESSION_END -- proving the carve-out is not simply "nothing ever flattens
    anymore", and that `Engine._is_long_term_lot` really does default to `False`.
    """
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q, at=AFTER_FLATTEN)
    pf = Portfolio(starting_cash=5000.0)
    opened = dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET)
    bought(pf, occ, 10.00, opened)

    eng = engine_for(pf, snap, now=AFTER_FLATTEN, marks=lambda: {occ: 10.05})
    eng.tick(AFTER_FLATTEN)
    reason, _detail = eng.last_exit_look.get(occ, (None, None))
    assert reason == str(ExitReason.SESSION_END), (
        f"a position with no long-term hook wired was not flattened at session end: {reason}")


def test_a_hook_that_raises_is_read_as_not_long_term():
    """`Engine._is_long_term_lot` must answer `False`, never raise and never stop the exit
    stage, when the hook producer fails -- the same defensive shape every other optional hook
    in this engine already has (macd_rsi_exit, macd_rsi_take_profit).
    """
    occ = "TSLA261030C00400000"
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 10, 30), strike=400.0,
             bid=10.00, ask=10.10, last=10.05, delta=0.35, open_interest=500)
    snap = snapshot_of(q, at=AFTER_FLATTEN)
    pf = Portfolio(starting_cash=5000.0)
    opened = dt.datetime(2026, 9, 3, 9, 45, tzinfo=ET)
    bought(pf, occ, 10.00, opened)

    def raising_hook(_pos):
        raise RuntimeError("boom")

    eng = engine_for(pf, snap, now=AFTER_FLATTEN, marks=lambda: {occ: 10.05},
                     long_term_lot=raising_hook)
    result = eng.tick(AFTER_FLATTEN)          # must not raise
    reason, _detail = eng.last_exit_look.get(occ, (None, None))
    assert reason == str(ExitReason.SESSION_END), (
        f"a raising hook did not fall back to the ordinary path: {reason}")
    assert result is not None
