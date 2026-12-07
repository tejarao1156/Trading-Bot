"""X25 of the removal (``docs/PLAN-2026-12-05-REMOVE-UNWANTED.md``): one end-to-end check through the REAL ``build()`` and ``run_once``.

Built in G0 and run in every group. It builds a whole application (``tests/_webull_bars_support.make_app``, which moved out of
``tests/test_webull_bars_wiring.py``), with a scripted broker, ``dry_run`` false, a scratch data folder, no Postgres, a fake chain with affordable
``long_term`` contracts, the 194 settings rows of Step 0's copy, the bar stage on and a rising tape, and runs real cycles.

Checks: (1) at 10:00 ET a ``long_term`` order is sent and its contract, quantity, limit and tag equal what the real proposer gives on the same chain
(as the differential helper computes it); the lot is tagged; (2) at the next cycle the held lot's exit look is ``long_term``'s; (3) the restart: a
second ``build()`` on the same folder, after the ledger holds a target sale, a floor sale, a stop sale and an open lot that the ``long_term`` file
does not hold, tags the lot again, counts it for R20, keeps the sold contracts out of re-entry and remembers the stop and today's spend (the four
seeds of ``build``); (4) one cycle at 13:00 ET on Thu 24 Dec 2026 (a 13:00 close) sends nothing new.

Not run here, and said: the entry read and the held read (with no Webull chain builder both readers are ``None``); their wiring is covered by the syntax pins
of ``tests/test_long_term_entry_read_config.py`` and ``tests/test_held_read_config.py``.

Tests named after the mistake:
* ``test_no_long_term_order_was_sent_through_build_and_run_once`` -- a lost link of ``build()`` or ``run_once`` (the bar stage's ``begin_cycle`` and ``refresh``,
  the proposer's ``long_term_log=``, the ``bar_stage=``) means no buy at all.
* ``test_the_order_through_build_differed_from_the_proposers`` -- an order was sent, but not the one the real proposer gives on that chain.
* ``test_a_held_lot_was_not_read_by_long_terms_exit`` -- ``long_term_lot=`` lost: the shared ladder would sell the lot.
* ``test_a_restart_forgot_what_the_ledger_remembers`` -- a seed call lost or moved inside a block that swallows errors. It checks the
  effect of each of the four seeds, not only that each is called: the stop count, the day's spend and trade count (against the ledger, with
  an untagged round trip beside the ``long_term`` ones), the R7-exempt friction, and the profit cool-off of the contracts sold for a
  profit (the target sale and the floor sale). A seed that is still called but does nothing fails a named assertion.
* ``test_a_half_day_close_sent_an_order`` -- the 13:00 close.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import pathlib
from types import SimpleNamespace

import pytest

import tbot.app as app_mod
from tbot.data.chain import ChainSnapshot
from tests import _removal_differential_support as support
from tests._webull_bars_support import FakeBarReader, make_app

DAY = support.NORMAL_DAY
HALF_DAY = support.HALF_DAY
PRIOR = (dt.date(2026, 11, 30), dt.date(2026, 12, 1))
SEEDS = ("_seed_todays_spend", "_seed_r7_exempt_friction", "_seed_profit_cooloff", "_seed_stop_sales")


def when(day: dt.date, hour: int, minute: int, second: int = 9) -> dt.datetime:
    """An aware instant at ``hour:minute:second`` ET (the bot's cycle phase is :09)."""
    return support.at(day, hour, minute, second).astimezone(dt.UTC)


class Venue(support.ScriptedVenue):
    """The scripted broker: it answers the loop's venue check (``health``) the way the simulator does, so ``run_once`` takes a venue reading."""

    def health(self):
        return SimpleNamespace(connected=True, detail="scripted venue", balance=None, account=None, remote=False)


class World:
    """One built application, a mutable chain and a way to run a cycle at a time."""

    def __init__(self, tmp_path, monkeypatch, *, day: dt.date = DAY, tape: str = "up", settings: bool = True):
        self.tmp_path, self.monkeypatch, self.day = tmp_path, monkeypatch, day
        if settings:
            rows = json.loads(support.SETTINGS_FIXTURE.read_text(encoding="utf-8"))
            (tmp_path / "config_cache.json").write_text(json.dumps(rows), encoding="utf-8")
        self.reader = FakeBarReader(days=(*PRIOR, day), price=support.tape_price(day, tape))
        self.venue = Venue(support.at(day, 9, 0))
        self.state = {"now": support.at(day, 9, 0), "bids": {}, "drop": (support.occ_for(support.expiry_for(day), 425.0),)}
        self.seen = 0
        self.orders = []
        self.app, _ = make_app(tmp_path, monkeypatch, bars="on", reader=self.reader, dry_run="false", broker=self.venue)
        self.wire_chain()

    def wire_chain(self) -> None:
        def chain(_now):
            return ChainSnapshot(source="webull_chain", snapshot_ts=self.state["now"], ingest_ts=self.state["now"], spot=support.SPOT,
                                 quotes=support.build_chain(self.day, self.state["now"], bids=self.state["bids"], drop=self.state["drop"]))

        self.app.engine.fetch_chain = chain
        self.app.engine.marks = lambda: {q.occ_symbol: q.mid for q in chain(None).quotes}

    def warm(self) -> None:
        """The ladder starts halted; confirm it before the first cycle, as the other whole-application tests do."""
        for minute in (43, 44, 45):
            self.state["now"] = support.at(self.day, 9, minute)
            self.app.engine.tick(support.at(self.day, 9, minute))

    def run(self, hour: int, minute: int, *, bids: dict | None = None, drop: tuple = (), second: int = 9):
        at = when(self.day, hour, minute, second)
        self.state["now"] = at
        self.venue.clock = at
        self.state["drop"] = tuple(self.state["drop"]) + tuple(drop)      # a contract dropped from the chain stays out of it
        for occ, bid in (bids or {}).items():                    # a bid of ``None`` puts the contract back at the book's own price
            if bid is None:
                self.state["bids"].pop(occ, None)
            else:
                self.state["bids"][occ] = bid
        result = self.app.run_once(at)
        self.last = result
        placed = list(self.venue.placed.values())               # a sale is not in ``result.orders``: the venue's own list is the record
        self.orders, self.seen = placed[self.seen:], len(placed)
        return result

    def entries(self):
        return [o for o in self.orders if not (o.intent.meta or {}).get("exit")]

    def sales(self):
        return [o for o in self.orders if (o.intent.meta or {}).get("exit")]

    def open_lots(self):
        return list(self.app.engine.portfolio.open_positions)

    def close(self) -> None:
        self.app.close()


@pytest.fixture()
def world(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    try:
        w.warm()
        yield w
    finally:
        w.close()


def proposer_order(tmp_path: pathlib.Path, day: dt.date, hour: int, minute: int, second: int = 9):
    """What the real proposer and a real engine give on the same chain, settings and tape (the differential helper), priced off the chain row."""
    w = support.build_world(tmp_path / "helper", day=day)
    with support.patched_engine_time(w):
        support.cycle(w, support.at(day, hour, minute, second), reader_mode="skipped")
    return [(o.intent.legs[0].quote.occ_symbol, o.intent.quantity, o.intent.limit_price, str((o.intent.meta or {}).get("strategy")))
            for o in w.venue.placed.values() if not (o.intent.meta or {}).get("exit")]


# ----------------------------------------------------------------------------- (1) and (2)
def test_no_long_term_order_was_sent_through_build_and_run_once(world):
    result = world.run(10, 0)
    sent = world.entries()
    assert len(sent) == 1, (result.errors, [str(e) for e in result.errors][:8])
    assert (sent[0].intent.meta or {}).get("strategy") == "long_term"
    lots = world.open_lots()
    assert len(lots) == 1 and world.app.engine.long_term_lot(lots[0]), "the lot is not tagged long_term"


def test_the_order_through_build_differed_from_the_proposers(world, tmp_path):
    world.run(10, 0)
    sent = world.entries()
    got = [(o.intent.legs[0].quote.occ_symbol, o.intent.quantity, o.intent.limit_price, str((o.intent.meta or {}).get("strategy"))) for o in sent]
    expected = proposer_order(tmp_path, DAY, 10, 0)
    assert got == expected and got, (got, expected)


def test_a_held_lot_was_not_read_by_long_terms_exit(world):
    world.run(10, 0)
    (lot,) = world.open_lots()
    world.run(10, 1)
    look = world.app.engine.last_exit_look.get(lot.occ_symbol)
    assert look is not None, "no exit look was recorded for the held lot"
    reason, detail = str(look[0]), str(look[1])
    assert "profit floor:" in detail and "trail:" in detail, (reason, detail)     # only long_term's own decision writes these words
    assert not world.sales()


# ----------------------------------------------------------------------------- (3) the restart
def _drive_a_day_of_sales(w: World):
    """Entries, a target sale, a floor sale, a stop sale and one lot left open. Returns ``(contract, what happened)`` in order."""
    history: list[tuple[str, str]] = []

    def run(hour, minute, **kw):
        result = w.run(hour, minute, **kw)
        for o in w.entries():
            history.append(("buy", o.intent.legs[0].quote.occ_symbol))
        for o in w.sales():
            history.append((str((o.intent.meta or {}).get("reason")), o.intent.legs[0].quote.occ_symbol))
        return result

    def lot():
        lots = w.open_lots()
        assert len(lots) == 1, ([str(e)[:200] for e in w.last.errors if "long" in str(e) or "R1" in str(e)], [str(v)[:200] for _i, d in w.last.priced_candidates for v in d.failures], history)
        return lots[0].occ_symbol, lots[0].avg_cost

    run(10, 0)
    a, paid = lot()
    run(10, 1, bids={a: round(paid * 1.16, 2)})                           # the target sells it; the next contract is bought off the freed cash
    b, paid = lot()
    run(10, 3, bids={a: None, b: round(paid * 1.105, 2)})                 # the floor arms
    run(10, 4, bids={b: round(paid * 1.04, 2)})                           # the floor sells it (+4% is under the +5% level), and the entry pause starts
    run(10, 6, bids={b: None})                                             # still paused: nothing is bought
    run(10, 25, drop=(a, b))                                               # the pause is over: another contract is bought (the two sold ones have left the book)
    c, paid = lot()
    run(10, 26, bids={c: round(paid * 0.84, 2)})                          # the hard stop (-16%)
    run(10, 27, drop=(c,))                                                 # one more is bought and stays open
    return history


def _file_an_untagged_round_trip(w: World) -> float:
    """An entry and a sale of a contract that no ``long_term`` order touched, filed in the ledger through the engine's own ``on_order`` hook (what
    ``record_order`` writes for any venue order). The day's spend seed leaves ``long_term`` entries out, so without a non-``long_term`` entry the
    spend the seed must recover would be 0 and a seed that does nothing would read the same. Returns the premium of the entry in dollars."""
    taken = {o.intent.legs[0].quote.occ_symbol for o in w.venue.placed.values()}
    chain = support.build_chain(w.day, w.state["now"])
    quote = next(q for q in chain if q.occ_symbol not in taken)
    template = next(iter(w.venue.placed.values())).intent
    when_in, when_out = when(w.day, 10, 28), when(w.day, 10, 29)
    leg_in = dataclasses.replace(template.legs[0], quote=quote)
    side_out = next(o for o in w.venue.placed.values() if (o.intent.meta or {}).get("exit")).intent.legs[0].side
    buy = dataclasses.replace(template, legs=[leg_in], quantity=1, limit_price=quote.ask, submitted_at=when_in, meta={})
    sell = dataclasses.replace(buy, legs=[dataclasses.replace(leg_in, side=side_out)], limit_price=round(quote.ask + 0.2, 2),
                               submitted_at=when_out, meta={"exit": True, "reason": "stop"})
    for intent, key in ((buy, "untagged-entry"), (sell, "untagged-exit")):
        w.app.engine.on_order(w.venue.submit(intent, key))
    return quote.ask * 100.0


def _ledger_numbers(conn) -> tuple[float, float]:
    """The ledger's own figures, worked out by SQL and not by the seeds: the premium of the entry fills that no ``long_term`` order made, and
    the friction the ``long_term`` fills added (half the spread at the fill, per contract of 100)."""
    spend = conn.execute(
        "SELECT COALESCE(SUM(price * 100.0 * qty), 0) FROM fill WHERE qty > 0 AND order_id NOT IN (SELECT order_id FROM long_term_fills)").fetchone()[0]
    friction = conn.execute(
        "SELECT COALESCE(SUM(ABS(spread_at_fill) * 100.0 * ABS(qty) / 2.0), 0) FROM long_term_fills "
        "WHERE spread_at_fill IS NOT NULL AND spread_at_fill != 0").fetchone()[0]
    return float(spend), float(friction)


def test_a_restart_forgot_what_the_ledger_remembers(tmp_path, monkeypatch):
    first = World(tmp_path, monkeypatch)
    try:
        first.warm()
        history = _drive_a_day_of_sales(first)
        reasons = [what for what, _occ in history if what != "buy"]
        assert reasons == ["long_term_target", "long_term_profit_floor", "long_term_stop"], history
        held = sorted(p.occ_symbol for p in first.open_lots())
        assert len(held) == 1, "one lot must be left open for the restart"
        buys_today = sum(1 for what, _occ in history if what == "buy")
        assert buys_today == 4, history
        stopped = next(occ for what, occ in history if what == "long_term_stop")
        target_sold = next(occ for what, occ in history if what == "long_term_target")
        floor_sold = next(occ for what, occ in history if what == "long_term_profit_floor")
        untagged_premium = _file_an_untagged_round_trip(first)
        ledger_spend, ledger_friction = _ledger_numbers(first.app.conn)
        assert ledger_spend == pytest.approx(untagged_premium) and ledger_spend > 0, (ledger_spend, untagged_premium)
        assert ledger_friction > 0, "the long_term fills carry no spread: the friction seed has nothing to recover"
    finally:
        first.close()
    (tmp_path / "long_term.json").unlink(missing_ok=True)                 # the fills are in the ledger and not in the long_term file

    stamp = support.at(DAY, 10, 30).astimezone(dt.UTC)
    seeds_called = []
    for name in SEEDS:
        real = getattr(app_mod, name)

        def spy(engine, conn, *, now, _real=real, _name=name):
            seeds_called.append(_name)
            return _real(engine, conn, now=stamp)

        monkeypatch.setattr(app_mod, name, spy)
    second = World(tmp_path, monkeypatch, settings=False)
    try:
        assert sorted(seeds_called) == sorted(SEEDS), seeds_called
        lots = second.open_lots()
        assert sorted(p.occ_symbol for p in lots) == held
        assert all(second.app.engine.long_term_lot(p) for p in lots), "a lot the ledger holds was not tagged long_term again (the seed)"
        assert second.app.engine.long_term_trades_today_fn(stamp) == buys_today
        assert len(second.app.engine._long_term_stops) == 1, "the stop sale of today was not remembered"
        engine = second.app.engine
        # the day's spend and trade count equal the ledger's (the long_term entries are left out, as the live path leaves them out)
        assert engine.spent_today(stamp) == pytest.approx(ledger_spend), (engine.spent_today(stamp), ledger_spend)
        assert engine.trades_today(stamp) == 1, engine.trades_today(stamp)
        # the friction of the long_term fills is the figure the ledger holds (R7 leaves it out for the other strategies)
        assert engine._r7_exempt_friction.get(DAY, 0.0) == pytest.approx(ledger_friction), (engine._r7_exempt_friction, ledger_friction)
        # the contracts sold for a profit are still cooling off: the target sale and the floor sale
        inside = support.at(DAY, 10, 10).astimezone(dt.UTC)
        cooled = engine.cooled_off(inside)
        assert {target_sold, floor_sold} <= set(cooled), (sorted(cooled), target_sold, floor_sold)
        assert cooled[target_sold].kind == "profit" and cooled[floor_sold].kind == "profit", cooled
        assert floor_sold in engine._profit_floor_sales, "the floor sale was not remembered (it starts the entry pause)"
        second.warm()
        second.run(10, 31)
        bought = [o.intent.legs[0].quote.occ_symbol for o in second.entries()]
        assert stopped not in bought, (bought, stopped)                    # the contract stopped out four minutes ago is still cooling off
    finally:
        second.close()


# ----------------------------------------------------------------------------- (4) the half day
def test_a_half_day_close_sent_an_order(tmp_path, monkeypatch):
    """Thu 24 Dec 2026 closes at 13:00: a lot bought at 12:00 is sold at 12:40 (the same-day sale; ``long_term_session_end``) and nothing is sent at 13:00."""
    w = World(tmp_path, monkeypatch, day=HALF_DAY, tape="up")
    try:
        w.warm()
        w.run(12, 0)
        assert len(w.entries()) == 1 and w.open_lots(), "no buy was made at 12:00 on the half day"
        w.run(12, 39)
        assert not w.sales(), [(o.intent.meta or {}).get("reason") for o in w.sales()]
        w.run(12, 40)
        reasons = [(o.intent.meta or {}).get("reason") for o in w.sales()]
        assert reasons == ["long_term_session_end"], reasons
        w.run(13, 0)
        assert not w.orders, [(o.intent.legs[0].quote.occ_symbol, (o.intent.meta or {}).get("strategy")) for o in w.orders]
    finally:
        w.close()
