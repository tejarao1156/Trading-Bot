"""QUICK-PROFIT-2, F10: a contract sold for a profit is not bought straight back.

A loss has had a cooling-off since the first week (``Engine._cooling_off``): a stop is a thesis
the market falsified. A profitable close had none, and exits run before entries inside one tick,
so after a quick-profit sale the desk could buy the identical contract at the ask in the SAME
tick and pay the spread a second time for one thesis. Traced through ``Engine.tick``: sold at
the bid 1.32, bought back at 1.34, the position open again at 1.34.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt

from tbot.broker.simulator import SimulatedBroker
from tbot.config import DEFAULTS, load_config
from tbot.risk.exits import COOLOFF_AFTER_PROFIT, ExitReason, ExitRules
from tbot.risk.portfolio import Portfolio
from tbot.storage.config_table import BOUNDS, validate_overlay
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_blind_w1_engine import (
    MIDDAY,
    OCC,
    buy_intent,
    engine,
    held,
    ladder_confirmed_up,
    snapshot_of,
)
from tests.test_risk_rules import quote

ON = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0)
OTHER = "TSLA260918C00385000"


class Recorder(SimulatedBroker):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.placed: list = []

    def submit(self, intent, idempotency_key):
        order = super().submit(intent, idempotency_key)
        self.placed.append(order)
        return order


def _scene(propose_symbols=(OCC,), *, bid=1.32, ask=1.34, at=MIDDAY, **kw):
    """A lot held at 1.20 and a bid $12 above it, with ``propose`` offering ``propose_symbols``."""
    fresh = at - dt.timedelta(seconds=5)
    quotes = {s: quote(occ_symbol=s, expiry=dt.date(2026, 9, 18), bid=bid, ask=ask,
                       last=(bid + ask) / 2, quoted_at=fresh) for s in propose_symbols}
    quotes.setdefault(OCC, quote(occ_symbol=OCC, expiry=dt.date(2026, 9, 18), bid=bid, ask=ask,
                                 last=(bid + ask) / 2, quoted_at=fresh))
    snap = snapshot_of(*quotes.values(), at=at)
    pf = Portfolio(starting_cash=2000.0)
    held(pf, OCC, 1.20, at - dt.timedelta(minutes=30))
    broker = Recorder(clock=at)
    eng = engine(ladder_confirmed_up(at), snap, pf=pf, broker=broker, exit_rules=ON,
                 propose=lambda *_: [buy_intent(quotes[s], at) for s in propose_symbols],
                 now=at, marks=lambda: {OCC: quotes[OCC].mid},
                 config=load_config(env={}) | LEGACY_FRIDAY | kw.get("config", {}))
    return eng, pf, broker, snap, quotes


def test_the_contract_was_bought_back_in_the_tick_it_was_sold_for_a_profit():
    """The reproduction, through ``Engine.tick``: one exit, no entry, a flat book, and the
    refusal said in words."""
    eng, pf, broker, _snap, _q = _scene()
    r = eng.tick(MIDDAY)
    assert len(r.exits) == 1 and "quick_profit" in r.exits[0] and "[closed]" in r.exits[0], r.exits
    assert r.orders == [], f"the contract was bought straight back: {r.orders}"
    assert not pf.open_positions
    assert [o.intent.legs[0].side.value for o in broker.placed] == ["sell"]
    refusal = [e for e in r.errors if e.startswith(f"no entry in {OCC}")]
    assert refusal and "sold for a profit" in refusal[0], r.errors


def test_the_cooling_off_after_a_profit_held_back_a_different_contract():
    """The counter-case: it is THIS contract that waits. Another contract in the same tick is
    bought, and so is this one once the window has run out."""
    eng, pf, _broker, _snap, _q = _scene((OCC, OTHER))
    r = eng.tick(MIDDAY)
    bought = [o.intent.legs[0].quote.occ_symbol for o in r.orders]
    assert bought == [OTHER], (bought, r.errors)
    assert OCC not in {p.occ_symbol for p in pf.open_positions}


def test_the_profit_cooling_off_outlived_its_window():
    """Fifteen trading minutes later the contract is eligible again: a window, not a ban."""
    eng, _pf, _broker, _snap, _q = _scene()
    eng.tick(MIDDAY)
    assert OCC in eng._profit_cooloff(MIDDAY + dt.timedelta(minutes=14))
    assert OCC not in eng._profit_cooloff(MIDDAY + dt.timedelta(minutes=15, seconds=1))
    assert OCC not in eng._profit_cooloff(MIDDAY + dt.timedelta(minutes=90))


def test_the_profit_cooling_off_held_back_the_next_morning():
    """Within one session only, like the loss rule: a sale yesterday does not hold today.

    A sale five minutes before Friday's close is, by the trading clock, six trading minutes old
    at Tuesday's 09:31 (Monday is a holiday): inside a 15-minute window on trading time alone,
    which is exactly why the session check is there.
    """
    from tbot.market_calendar import ET

    eng, _pf, _broker, _snap, _q = _scene()
    friday = dt.datetime(2026, 9, 4, 15, 55, tzinfo=ET)
    eng._profit_taken_at[OCC] = friday
    same_day = dt.datetime(2026, 9, 4, 15, 58, tzinfo=ET)
    assert OCC in eng._profit_cooloff(same_day)                 # the same session: held
    tuesday_open = dt.datetime(2026, 9, 8, 9, 31, tzinfo=ET)
    assert eng._profit_cooloff(tuesday_open) == {}


def test_the_cooling_off_follows_an_exit_that_took_no_profit():
    """A stop is not a profit take, and the loss cooling-off owns it: only the reasons in
    ``COOLOFF_AFTER_PROFIT`` start this window. (PROFIT-TURN, 13 Oct 2026, added the other
    three profit sales -- the +50% target, the give-back and the chart-reading exit -- and kept
    every loss out: a stop, a loser cut, the clock and the flatten are not in it. MACD-RSI,
    18 Oct 2026, added a fourth: the MACD/RSI strategy's indicator exit, which sells only
    strictly in profit.)"""
    assert {ExitReason.QUICK_PROFIT, ExitReason.TARGET, ExitReason.GIVEBACK,
            ExitReason.TREND, ExitReason.MACD_RSI} == COOLOFF_AFTER_PROFIT
    for loss in (ExitReason.STOP, ExitReason.LOSER_CUT, ExitReason.TIME, ExitReason.THETA,
                 ExitReason.SESSION_END, ExitReason.TRAIL):
        assert loss not in COOLOFF_AFTER_PROFIT, loss
    eng, _pf, _broker, _snap, _q = _scene(bid=0.50, ask=0.52)     # a -58% stop
    r = eng.tick(MIDDAY)
    assert any("stop" in e for e in r.exits), r.exits
    assert eng._profit_taken_at == {}, eng._profit_taken_at


def test_a_restart_forgot_the_contract_it_had_just_sold_for_a_profit(tmp_path):
    """The memory is in the process, so the ledger gives it back: a fresh engine seeded from the
    round trips refuses the same contract inside the window."""
    from tbot.app import _seed_profit_cooloff

    eng, _pf, broker, snap, quotes = _scene()
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    entry = Recorder(clock=MIDDAY - dt.timedelta(minutes=30))
    from tbot.risk.order import Leg, OrderIntent, Side

    bought = entry.submit(OrderIntent(
        legs=[Leg(quote=quote(occ_symbol=OCC, expiry=dt.date(2026, 9, 18), bid=1.18, ask=1.20),
                  side=Side.BUY)], quantity=1, limit_price=1.20,
        submitted_at=MIDDAY - dt.timedelta(minutes=30), profit_target=100.0), "buy-1")
    eng.tick(MIDDAY)
    sold = broker.placed[0]
    record_order(conn, bought)
    record_order(conn, sold)

    fresh = engine(ladder_confirmed_up(MIDDAY), snap, pf=Portfolio(starting_cash=2000.0),
                   exit_rules=ON, propose=lambda *_: [buy_intent(quotes[OCC], MIDDAY)],
                   now=MIDDAY, marks=lambda: {OCC: quotes[OCC].mid})
    assert fresh._profit_cooloff(MIDDAY) == {}, "premise: a new process remembers nothing"
    _seed_profit_cooloff(fresh, conn, now=MIDDAY + dt.timedelta(minutes=2))
    r = fresh.tick(MIDDAY + dt.timedelta(minutes=2))
    assert r.orders == [], f"a restarted process bought the contract straight back: {r.orders}"
    assert any(e.startswith(f"no entry in {OCC}") for e in r.errors), r.errors
    conn.close()


def test_a_boot_forgot_what_the_last_process_sold_for_a_profit(tmp_path):
    """The wiring, not the function: ``app.build`` over a data directory whose ledger holds a
    quick-profit sale from a minute ago must hand that to the engine. A seeding helper nothing
    calls is not a feature."""
    from tbot.app import build
    from tbot.risk.order import Leg, OrderIntent, Side

    now = dt.datetime.now(dt.UTC)
    expiry = (now + dt.timedelta(days=10)).date()
    occ = f"TSLA{expiry:%y%m%d}C00380000"
    buy_at, sell_at = now - dt.timedelta(minutes=31), now - dt.timedelta(minutes=1)
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    broker = SimulatedBroker(clock=buy_at)
    bought = broker.submit(OrderIntent(
        legs=[Leg(quote=quote(occ_symbol=occ, expiry=expiry, bid=1.18, ask=1.20),
                  side=Side.BUY)], quantity=1, limit_price=1.20, submitted_at=buy_at,
        profit_target=100.0), "buy-1")
    broker = SimulatedBroker(clock=sell_at)
    sold = broker.submit(OrderIntent(
        legs=[Leg(quote=quote(occ_symbol=occ, expiry=expiry, bid=1.32, ask=1.34),
                  side=Side.SELL)], quantity=1, limit_price=1.32, submitted_at=sell_at,
        meta={"exit": True, "reason": "quick_profit", "detail": "up $12"}), "sell-1")
    assert bought.fills and sold.fills, "premise: both orders filled"
    record_order(conn, bought)
    record_order(conn, sold)
    conn.close()

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert occ in app.engine._profit_taken_at, "the boot did not seed the cooling-off"
        assert occ in app.engine._profit_cooloff(dt.datetime.now(dt.UTC))
    finally:
        app.close()


def test_the_window_was_a_literal_in_the_engine_and_not_a_setting():
    """A config key, bounded: a row cannot switch it off (the tier has its own switch) and an
    environment line outside the bounds is refused."""
    key = "reentry_after_profit_cooloff_minutes"
    assert DEFAULTS[key] == 15.0
    assert BOUNDS[key] == (5.0, 120.0)
    for bad in (0.0, 4.9, 120.1):
        ok, complaints = validate_overlay({key: bad}, DEFAULTS)
        assert key not in ok and complaints, bad
    for good in (5.0, 15.0, 120.0):
        ok, _ = validate_overlay({key: good}, DEFAULTS)
        assert ok == {key: good}, good
    assert load_config(env={"TBOT_REENTRY_AFTER_PROFIT_COOLOFF_MINUTES": "0"})[key] == 15.0

    eng, _pf, _broker, _snap, _q = _scene(config={key: 30.0})
    eng.tick(MIDDAY)
    assert OCC in eng._profit_cooloff(MIDDAY + dt.timedelta(minutes=29))
    assert OCC not in eng._profit_cooloff(MIDDAY + dt.timedelta(minutes=31))


def test_a_switched_off_tier_started_a_cooling_off():
    """With the tier off no lot is sold for a quick profit, so nothing is ever held back."""
    eng, _pf, _broker, _snap, _q = _scene(bid=1.32, ask=1.34)
    eng.exit_rules = ExitRules(quick_profit_enabled=False)
    r = eng.tick(MIDDAY)
    assert not any("quick_profit" in e for e in r.exits)
    assert eng._profit_taken_at == {}
