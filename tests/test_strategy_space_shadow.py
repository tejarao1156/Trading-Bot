"""The strategy space's shadow book: each test is named after the mistake it catches.

A shadow trade is what the selector WOULD have bought for a fire (docs/strategy-space.md section 6):
entry at the ask, exit when the bot's own exit ladder (``tbot.risk.exits.should_exit``) says so, at the
bid, with the fees the pessimistic simulator charges. Its closed trades are evidence, so the ways this
goes wrong are the ways evidence is invented: a second ladder that decides differently from the real
one, an exit on a quote nobody could trade, a restart that forgets the peak the give-back rung needs, or
one trade counted twice. The ladder itself is never re-tested here; it is called, and these tests
check that it is called with what the engine would hand it.
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import math
from dataclasses import replace
from pathlib import Path

import pytest

from tbot.broker.fees import round_trip_fees
from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.exit_arms import ArmState
from tbot.risk.exits import (
    ExitDecision,
    ExitReason,
    ExitRules,
    TrendVerdict,
    event_aware_rules,
    sellable_mark,
)
from tbot.risk.loser_cut import PeakState
from tbot.shadow_learning.strategy_space import evidence as ev
from tbot.shadow_learning.strategy_space import shadow
from tbot.shadow_learning.strategy_space.types import Fire

APP = Path(__file__).resolve().parent.parent / "src" / "tbot" / "app.py"
CFG = load_config(env={})
OCC = "TSLA261120C00450000"
PUT_OCC = "TSLA261120P00450000"
EXPIRY = dt.date(2026, 11, 20)
T0 = dt.datetime(2026, 11, 3, 10, 0, tzinfo=ET)
BAR = dt.datetime(2026, 11, 3, 9, 55, tzinfo=ET)
MIN = dt.timedelta(minutes=1)


def quote(bid, ask, *, stamped=None, theta=-0.6, delta=0.30, occ=OCC):
    return OptionQuote(
        occ_symbol=occ, root="TSLA", expiry=EXPIRY, right="C", strike=450.0, bid=bid, ask=ask,
        bid_size=50, ask_size=50, last=(bid + ask) / 2, volume=1000, open_interest=3000, iv=0.45,
        delta=delta, gamma=0.01, theta=theta, vega=0.3, quoted_at=stamped)


def fresh(bid, ask, at, *, age=0.0, **kw):
    """A quote whose own venue stamp says it is ``age`` seconds old at ``at``."""
    return quote(bid, ask, stamped=at - dt.timedelta(seconds=age), **kw)


def fire(sid="S-RSI30M5", side="call", bar_end=BAR):
    return Fire(strategy_id=sid, side=side, bar_end=bar_end)


@pytest.fixture()
def path(tmp_path):
    return tmp_path / "strategy_space" / "shadow.jsonl"


def opened(book, *, ask=1.00, at=T0, f=None, blocked_by=None, contract=None, **kw):
    """Open the shadow trade for a fire on the contract of its own side (a call fire on the call)."""
    f = f or fire()
    return book.open_for(f, contract=contract or (OCC if f.side == "call" else PUT_OCC), ask=ask, at=at,
                         blocked_by=blocked_by, **kw)


def run(book, at, q, *, config=CFG, context=None):
    """One cycle of the exit stage: step the book with the real exit decision.

    ``q`` is the price on offer. Every open trade is shown it as a quote for ITS OWN contract, because
    the exit decision refuses a quote that belongs to another one (``test_a_quote_for_another_contract_
    exited_a_shadow_trade``)."""
    return book.step(at=at, decide=lambda trade, now: shadow.exit_decision(
        trade, quote=replace(q, occ_symbol=trade.contract), at=now, config=config,
        state=book.state_for(trade), context=context))


# ------------------------------------------------------------------------- one trade, one record
def test_a_restart_duplicated_a_shadow_trade(path):
    book = shadow.ShadowBook(path)
    first = opened(book)
    assert first is not None and first.strategy_id == "S-RSI30M5" and first.entry_ask == 1.00
    assert opened(book) is None, "the same signal opened a second trade in one process"
    reborn = shadow.ShadowBook(path)                                    # the restart
    assert opened(reborn) is None, "a restart opened the same signal again"
    assert len(reborn.open_trades()) == 1 and reborn.closed_trades() == []
    assert len(path.read_text().splitlines()) == 1, "the duplicate attempt was written to the file"
    # Another bar of the same strategy, and the other side, are other signals.
    assert opened(reborn, f=fire(bar_end=BAR + MIN * 5)) is not None
    assert opened(reborn, f=fire(side="put")) is not None
    assert len(reborn.open_trades()) == 3


def test_a_closed_shadow_trade_was_reopened_by_its_own_signal(path):
    book = shadow.ShadowBook(path)
    opened(book)
    closed = run(book, T0 + MIN, fresh(1.30, 1.32, T0 + MIN))
    assert [t.exit_reason for t in closed] == ["quick_profit"]
    reborn = shadow.ShadowBook(path)
    assert opened(reborn) is None
    assert reborn.open_trades() == [] and len(reborn.closed_trades()) == 1
    assert reborn.closed_trades()[0].exit_reason == "quick_profit"


def test_the_last_line_per_key_did_not_win(path):
    book = shadow.ShadowBook(path)
    opened(book)
    run(book, T0 + MIN, fresh(1.04, 1.06, T0 + MIN))                    # a state line
    run(book, T0 + 2 * MIN, fresh(1.30, 1.32, T0 + 2 * MIN))            # the close line
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert lines[0]["event"] == "open" and lines[-1]["event"] == "close"
    assert len({x["key"] for x in lines}) == 1
    reborn = shadow.ShadowBook(path)
    (only,) = reborn.closed_trades()
    assert only.exit_bid == 1.30 and only.exit_at == T0 + 2 * MIN
    assert reborn.open_trades() == []


def test_a_corrupt_line_made_the_book_raise(path):
    book = shadow.ShadowBook(path)
    good = opened(book)
    assert good is not None
    good_line = path.read_text().splitlines()[0]
    naive = json.loads(good_line)
    naive["trade"]["entry_at"] = "2026-11-03T10:00:00"
    other_event = json.loads(good_line)
    other_event["event"] = "teleport"
    wrong_key = json.loads(good_line)
    del wrong_key["trade"]["contract"]

    def a_close_line(**changes):
        """The good trade's key, as a CLOSE record whose result is damaged in one way."""
        rec = json.loads(good_line)
        rec["event"], rec["state"] = "close", None
        rec["trade"].update(exit_at="2026-11-03T15:01:00+00:00", exit_bid=1.3,
                            exit_reason="quick_profit", pnl_dollars=28.0)
        rec["trade"].update(changes)
        return json.dumps(rec)

    an_open_line_with_a_result = json.loads(good_line)
    an_open_line_with_a_result["trade"]["exit_bid"] = 1.3
    bad = [
        "{truncated", "[1, 2, 3]", "null", "42", '"text"', "{}", "\x00\x01\x02 binary", "   not json",
        json.dumps(naive), json.dumps(other_event), json.dumps(wrong_key),
        # A closed trade must carry a usable result: a sale price, a P&L and a reason. Each of these
        # would be read back as a closed trade with no result and counted as evidence of nothing.
        a_close_line(exit_bid=None), a_close_line(pnl_dollars=None), a_close_line(exit_reason=None),
        a_close_line(exit_reason=""), a_close_line(exit_bid=-1.0), a_close_line(pnl_dollars=math.nan),
        json.dumps(an_open_line_with_a_result),
    ]
    with path.open("a") as fh:
        for line in bad:
            fh.write(line + "\n")
        fh.write("\n\n")                                         # blank lines are not corrupt
    reborn = shadow.ShadowBook(path)                             # must not raise
    assert reborn.corrupt_lines == len(bad)
    assert reborn.open_trades() == [good]
    # And the book still works: a new trade, a close, a reload.
    assert opened(reborn, f=fire(side="put")) is not None
    run(reborn, T0 + MIN, fresh(1.30, 1.32, T0 + MIN))
    again = shadow.ShadowBook(path)
    assert len(again.closed_trades()) == 2 and again.corrupt_lines == len(bad)


def test_a_torn_last_line_swallowed_the_next_trade(path):
    book = shadow.ShadowBook(path)
    opened(book)
    path.write_text(path.read_text() + '{"v": 1, "event": "open", "key": "x", "trade": {"strate')
    reborn = shadow.ShadowBook(path)
    assert reborn.corrupt_lines == 1 and len(reborn.open_trades()) == 1
    assert opened(reborn, f=fire(side="put")) is not None       # appended after the torn bytes
    again = shadow.ShadowBook(path)
    assert len(again.open_trades()) == 2, "the new line was glued onto the torn one and lost"
    assert again.corrupt_lines == 1


def test_a_write_that_failed_half_way_swallowed_the_next_trade(path, monkeypatch):
    book = shadow.ShadowBook(path)
    real_open = Path.open

    class Torn:
        """A file that takes half of the next record and then reports the disk full."""

        def __init__(self, fh):
            self.fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.fh.close()
            return False

        def write(self, text):
            self.fh.write(text[: len(text) // 2])
            self.fh.flush()
            raise OSError(28, "No space left on device")

        def __getattr__(self, name):
            return getattr(self.fh, name)

    def fake_open(self, mode="r", *a, **kw):
        fh = real_open(self, mode, *a, **kw)
        return Torn(fh) if self.name == "shadow.jsonl" and mode == "a" else fh

    monkeypatch.setattr(Path, "open", fake_open)
    first = opened(book)
    assert first is not None and book.write_failures == 1
    monkeypatch.undo()
    second = opened(book, f=fire(side="put"))                       # the disk is back
    assert second is not None
    again = shadow.ShadowBook(path)
    assert [t.side for t in again.open_trades()] == ["put"], "the new record was glued onto the torn one"
    assert again.corrupt_lines == 1


def test_a_missing_or_unwritable_shadow_file_raised(tmp_path):
    book = shadow.ShadowBook(tmp_path / "nothing" / "shadow.jsonl")
    assert book.open_trades() == [] and book.closed_trades() == [] and book.corrupt_lines == 0
    blocker = tmp_path / "strategy_space"
    blocker.write_text("a file where the directory should be")
    stuck = shadow.ShadowBook(blocker / "shadow.jsonl")
    assert opened(stuck) is not None                              # must not raise
    assert stuck.write_failures >= 1
    assert len(stuck.open_trades()) == 1, "a trade the disk refused was forgotten in memory too"
    assert shadow.ShadowBook(tmp_path).open_trades() == [], "a directory in place of the file raised"


def test_a_naive_timestamp_was_guessed_at(path):
    book = shadow.ShadowBook(path)
    with pytest.raises(ValueError):
        book.open_for(fire(), contract=OCC, ask=1.0, at=dt.datetime(2026, 11, 3, 10, 0),
                      blocked_by=None)
    with pytest.raises(ValueError):
        book.open_for(fire(bar_end=dt.datetime(2026, 11, 3, 9, 55)), contract=OCC, ask=1.0, at=T0,
                      blocked_by=None)
    with pytest.raises(ValueError):
        book.step(at=dt.datetime(2026, 11, 3, 10, 5), decide=lambda t, n: None)
    assert not path.exists() and book.open_trades() == []
    # The exit decision refuses a naive clock on its own, not only when the book hands it one: a caller
    # that reaches it directly must not have its clock guessed at either.
    opened(book)
    (trade,) = book.open_trades()
    with pytest.raises(ValueError, match="at must be a timezone-aware"):
        shadow.exit_decision(trade, quote=fresh(1.30, 1.32, T0 + MIN), at=dt.datetime(2026, 11, 3, 10, 1),
                             config=CFG, state=shadow.ShadowExitState())


def test_a_trade_was_opened_at_a_price_nobody_quoted(path):
    book = shadow.ShadowBook(path)
    for ask in (0.0, -1.0, math.nan, math.inf, None):
        assert opened(book, ask=ask) is None, ask                 # type: ignore[arg-type]
    assert book.open_trades() == [] and not path.exists()


def test_a_call_fire_opened_a_trade_on_a_put(path):
    """The book trusted its caller on identity. A direction slip in the wiring (a call fire handed a
    put contract) would have graded a put into the call side's evidence, with no error anywhere."""
    book = shadow.ShadowBook(path)
    assert book.open_for(fire(side="call"), contract=PUT_OCC, ask=1.0, at=T0, blocked_by=None) is None
    assert book.open_for(fire(side="put"), contract=OCC, ask=1.0, at=T0, blocked_by=None) is None
    # Not an OCC symbol, or not even text: nothing is opened and nothing raises.
    for junk in ("X", "TSLA", "", "TSLA261120X00450000", "TSLA2611C00450000", None, 123,
                 b"TSLA261120C00450000"):
        assert book.open_for(fire(), contract=junk, ask=1.0, at=T0,       # type: ignore[arg-type]
                             blocked_by=None) is None, junk
    assert book.open_trades() == [] and not path.exists()
    # The right pairs open, and a refused fire can still be opened by the right contract.
    assert book.open_for(fire(side="call"), contract=OCC, ask=1.0, at=T0, blocked_by=None) is not None
    assert book.open_for(fire(side="put"), contract=PUT_OCC, ask=1.0, at=T0, blocked_by=None) is not None
    assert sorted((t.side, t.contract) for t in book.open_trades()) == [("call", OCC), ("put", PUT_OCC)]


def test_a_quote_for_another_contract_exited_a_shadow_trade(path):
    """The exit decision trusted its caller too: a quote that belongs to another contract is a price
    nobody could sell this trade at. It is an unusable quote, the same as a missing one."""
    book, trade = an_open_trade(path)
    at = T0 + 5 * MIN
    rich_put = fresh(1.30, 1.32, at, occ=PUT_OCC)                  # the ladder would sell this ...
    state = book.state_for(trade)
    assert shadow.exit_decision(trade, quote=rich_put, at=at, config=CFG, state=state) is None
    assert state.saw_stale is True and "another contract" in " ".join(state.stale_why), state.stale_why
    # ... and sells the very same prices on the trade's own contract.
    assert shadow.exit_decision(trade, quote=fresh(1.30, 1.32, at), at=at, config=CFG,
                                state=shadow.ShadowExitState()) == ("quick_profit", 1.30)
    # A quote that names no contract cannot be shown to be this one. Spaces of padding are not a name.
    nameless = replace(fresh(1.30, 1.32, at), occ_symbol="")
    assert shadow.exit_decision(trade, quote=nameless, at=at, config=CFG,
                                state=shadow.ShadowExitState()) is None
    padded = replace(fresh(1.30, 1.32, at), occ_symbol="TSLA  261120C00450000")
    assert shadow.exit_decision(trade, quote=padded, at=at, config=CFG,
                                state=shadow.ShadowExitState()) == ("quick_profit", 1.30)
    # Through the book: the wrong contract's quote never closes the trade.
    assert book.step(at=at, decide=lambda t, now: shadow.exit_decision(
        t, quote=rich_put, at=now, config=CFG, state=book.state_for(t))) == []
    assert len(book.open_trades()) == 1


def test_the_flag_and_the_rule_that_would_have_blocked_it_were_dropped(path):
    book = shadow.ShadowBook(path)
    t = opened(book, blocked_by="R16: the day's trade cap", stale_quotes=True)
    assert t.would_be_blocked_by == "R16: the day's trade cap" and t.stale_quotes is True
    (back,) = shadow.ShadowBook(path).open_trades()
    assert back.would_be_blocked_by == "R16: the day's trade cap" and back.stale_quotes is True
    assert back.contract == OCC and back.entry_ask == 1.0 and back.entry_at == T0
    assert back.bar_end == BAR and back.exit_at is None and not back.closed


# ----------------------------------------------------------------------------- the money
def test_the_shadow_pnl_was_not_the_bid_less_the_ask_less_the_fees(path):
    book = shadow.ShadowBook(path)
    opened(book, ask=1.00)
    (t,) = run(book, T0 + MIN, fresh(1.30, 1.32, T0 + MIN))
    assert t.exit_bid == 1.30 and t.exit_reason == "quick_profit" and t.exit_at == T0 + MIN
    # The bot's pessimistic simulator charges these fees (tbot.broker.fees.round_trip_fees).
    fees = round_trip_fees(1, 1, 1.30, market_date(T0 + MIN))
    assert fees > 0.0, "the fee model charged nothing"
    assert t.pnl_dollars == pytest.approx((1.30 - 1.00) * 100.0 - fees, abs=1e-6)
    assert t.pnl_dollars < 30.0
    # The same arithmetic on a loser.
    book2 = shadow.ShadowBook(path.with_name("loser.jsonl"))
    opened(book2, ask=1.00)
    (lose,) = run(book2, T0 + MIN, fresh(0.70, 0.72, T0 + MIN))
    assert lose.exit_reason == "stop"
    assert lose.pnl_dollars == pytest.approx((0.70 - 1.00) * 100.0
                                             - round_trip_fees(1, 1, 0.70, market_date(T0 + MIN)),
                                             abs=1e-6)
    assert lose.pnl_dollars < -30.0


def test_the_shadow_exit_was_priced_at_the_mid_or_the_ask(path):
    book = shadow.ShadowBook(path)
    opened(book, ask=1.00)
    (t,) = run(book, T0 + MIN, fresh(1.20, 1.50, T0 + MIN))     # mid 1.35, ask 1.50
    assert t.exit_bid == 1.20


def test_a_trade_was_evaluated_on_the_instant_it_was_bought(path):
    book = shadow.ShadowBook(path)
    opened(book)
    seen = []
    book.step(at=T0, decide=lambda t, now: seen.append(now))           # exits run before entries
    assert seen == [] and len(book.open_trades()) == 1
    book.step(at=T0 + MIN, decide=lambda t, now: seen.append(now))
    assert seen == [T0 + MIN]


def test_a_decision_that_raised_or_was_malformed_closed_a_trade(path):
    book = shadow.ShadowBook(path)
    opened(book)

    def boom(trade, now):
        raise RuntimeError("the exit stage failed")

    assert book.step(at=T0 + MIN, decide=boom) == [], "an exception escaped into the cycle"
    assert len(book.open_trades()) == 1
    for bad in (("time", math.nan), ("time", -1.0), ("", 1.0), "time", (1, 2, 3), ("time", None)):
        assert book.step(at=T0 + 2 * MIN, decide=lambda t, n, bad=bad: bad) == [], bad
    assert len(book.open_trades()) == 1
    # The trade lived through failures it could not decide on, so it is not evidence when it closes.
    (t,) = book.step(at=T0 + 3 * MIN, decide=lambda t, n: ("time", 1.1))
    assert t.stale_quotes is True


def test_a_trade_held_overnight_counted_as_evidence(path):
    book = shadow.ShadowBook(path)
    late = dt.datetime(2026, 11, 3, 15, 30, tzinfo=ET)
    opened(book, at=late)
    (same_day,) = book.step(at=late + MIN, decide=lambda t, n: ("session_end", 1.1))
    assert same_day.stale_quotes is False
    opened(book, at=late, f=fire(side="put"))
    next_morning = dt.datetime(2026, 11, 4, 9, 40, tzinfo=ET)
    (overnight,) = book.step(at=next_morning, decide=lambda t, n: ("time", 1.1))
    assert overnight.stale_quotes is True, "a trade carried over the night is not what the ladder holds"


# ------------------------------------------------------------- the real ladder, fed as the engine feeds it
class Recorder:
    def __init__(self, decision):
        self.calls = []
        self.decision = decision

    def __call__(self, **kw):
        self.calls.append(kw)
        return self.decision


def an_open_trade(path, *, ask=1.00):
    book = shadow.ShadowBook(path)
    opened(book, ask=ask)
    (t,) = book.open_trades()
    return book, t


def test_the_shadow_exit_re_implemented_the_ladder_instead_of_calling_should_exit(path, monkeypatch):
    book, trade = an_open_trade(path)
    at = T0 + 3 * MIN
    q = fresh(1.07, 1.09, at, age=3.0)
    spy = Recorder(ExitDecision(ExitReason.TIME, "forced by the test: the ladder, not the shadow"))
    monkeypatch.setattr(shadow, "should_exit", spy)
    out = shadow.exit_decision(trade, quote=q, at=at, config=CFG, state=book.state_for(trade))
    # What should_exit decided is what the shadow does ...
    assert out == ("time", 1.07)
    # ... and it was handed what Engine._run_exits hands it for a lot of this quote.
    (kw,) = spy.calls
    assert kw["now"] == at and kw["entry_price"] == trade.entry_ask == 1.00
    assert kw["opened_at"] == trade.entry_at and kw["occ_symbol"] == OCC
    assert kw["mark"] == q.mid == pytest.approx(1.08)
    assert kw["sellable"] == sellable_mark(q.mid, q) == pytest.approx(1.07)
    assert kw["printed_bid"] == 1.07 and kw["expiry"] == EXPIRY and kw["theta"] == q.theta
    assert kw["quote_age_s"] == pytest.approx(3.0)
    assert kw["rules"] == event_aware_rules(at, shadow.exit_rules_from_config(CFG))
    assert kw["macd_rsi_exit"] is None and kw.get("qty", 1) == 1 and kw.get("exit_fees") is None
    assert kw["giveback"] is not None and kw["giveback"].eligible is True
    assert isinstance(kw["trend_verdict"], TrendVerdict) and kw["trend_verdict"].fired is False
    assert kw["trail_stop"] is None and kw["trail_sized_this_cycle"] is False
    assert kw["peak_bid"] is None                                       # the loser cut is off
    # A ladder that says HOLD holds, however good the price looks to anything that is not the ladder.
    rich = fresh(1.40, 1.42, at)
    monkeypatch.setattr(shadow, "should_exit", Recorder(ExitDecision(ExitReason.HOLD, "hold")))
    assert shadow.exit_decision(trade, quote=rich, at=at, config=CFG, state=shadow.ShadowExitState()) \
        is None
    monkeypatch.undo()
    # The real ladder sells that very quote, so the HOLD above came from should_exit and nothing else.
    assert shadow.exit_decision(trade, quote=rich, at=at, config=CFG,
                                state=shadow.ShadowExitState()) == ("quick_profit", 1.40)


def test_the_context_the_engine_has_was_not_handed_to_the_ladder(path, monkeypatch):
    book, trade = an_open_trade(path)
    at = T0 + 3 * MIN
    q = fresh(1.07, 1.09, at, age=1.0)
    spy = Recorder(ExitDecision(ExitReason.HOLD, "hold"))
    monkeypatch.setattr(shadow, "should_exit", spy)
    closes = [(T0 + MIN * i, 450.0 + i) for i in range(1, 4)]
    ctx = shadow.ExitContext(quote_age_s=7.5, spot=451.0, sigma_1m=0.0004, sigma_1m_samples=40,
                             trend=0.004, closes=closes)
    shadow.exit_decision(trade, quote=q, at=at, config=CFG, state=book.state_for(trade), context=ctx)
    (kw,) = spy.calls
    assert kw["quote_age_s"] == 7.5, "the age the caller computed from the snapshot was ignored"
    assert kw["trend"] == 0.004
    assert isinstance(kw["trend_verdict"], TrendVerdict)
    assert "no chart" not in kw["trend_verdict"].reason, "the closed bars were not read"
    # With the switch off the engine builds no chart verdict, and neither does the shadow.
    off = replace(shadow.exit_rules_from_config(CFG), trend_mode="off")
    spy.calls.clear()
    shadow.exit_decision(trade, quote=q, at=at, config=off, state=shadow.ShadowExitState(), context=ctx)
    assert spy.calls[0]["trend_verdict"] is None and spy.calls[0]["rules"].trend_mode == "off"


def test_a_stale_quote_exited_a_shadow_trade(path):
    book, trade = an_open_trade(path)
    at = T0 + 5 * MIN
    rich_but_old = fresh(1.30, 1.32, at, age=45.0)                      # the ladder would sell this
    state = book.state_for(trade)
    assert shadow.exit_decision(trade, quote=rich_but_old, at=at, config=CFG, state=state) is None
    assert state.saw_stale is True and "45" in " ".join(state.stale_why)
    # Boundary: 30 s is the limit the engine uses (ExitRules.trail_max_quote_age_s), "older" is stale.
    just = fresh(1.30, 1.32, at, age=30.0)
    assert shadow.exit_decision(trade, quote=just, at=at, config=CFG,
                                state=shadow.ShadowExitState()) == ("quick_profit", 1.30)
    over = fresh(1.30, 1.32, at, age=30.5)
    assert shadow.exit_decision(trade, quote=over, at=at, config=CFG,
                                state=shadow.ShadowExitState()) is None
    # A quote nobody stamped has an unknown age, and unknown counts as stale.
    unstamped = quote(1.30, 1.32)
    assert shadow.exit_decision(trade, quote=unstamped, at=at, config=CFG,
                                state=shadow.ShadowExitState()) is None
    # The caller's own measurement of the age outranks the quote's stamp, both ways.
    assert shadow.exit_decision(trade, quote=unstamped, at=at, config=CFG,
                                state=shadow.ShadowExitState(),
                                context=shadow.ExitContext(quote_age_s=2.0)) == ("quick_profit", 1.30)
    assert shadow.exit_decision(trade, quote=just, at=at, config=CFG, state=shadow.ShadowExitState(),
                                context=shadow.ExitContext(quote_age_s=90.0)) is None


def test_a_missing_or_unusable_quote_exited_a_shadow_trade(path):
    _book, trade = an_open_trade(path)
    at = T0 + 5 * MIN
    for why, q, words in [
        ("no quote", None, "no quote"),
        ("one-sided", fresh(0.0, 1.32, at), "one-sided"),
        ("crossed", fresh(1.40, 1.30, at), "crossed"),
        ("not a number", fresh(math.nan, 1.32, at), "unreadable"),
    ]:
        state = shadow.ShadowExitState()
        assert shadow.exit_decision(trade, quote=q, at=at, config=CFG, state=state) is None, why
        assert state.saw_stale is True, why
        assert words in " ".join(state.stale_why), (why, state.stale_why)
    # Not even the session-end flatten sells on a quote nobody can trade against.
    late = dt.datetime(2026, 11, 3, 15, 50, tzinfo=ET)
    state = shadow.ShadowExitState()
    assert shadow.exit_decision(trade, quote=None, at=late, config=CFG, state=state) is None
    assert shadow.exit_decision(trade, quote=fresh(1.0, 1.02, late, age=60.0), at=late, config=CFG,
                                state=state) is None
    assert shadow.exit_decision(trade, quote=fresh(1.0, 1.02, late), at=late, config=CFG,
                                state=state) == ("session_end", 1.0)


def test_a_stale_cycle_was_forgotten_when_the_trade_closed(path):
    book = shadow.ShadowBook(path)
    opened(book)
    assert run(book, T0 + MIN, fresh(1.30, 1.32, T0 + MIN, age=50.0)) == []     # stale: no exit
    assert len(book.open_trades()) == 1
    (t,) = run(book, T0 + 2 * MIN, fresh(1.30, 1.32, T0 + 2 * MIN))
    assert t.exit_reason == "quick_profit" and t.stale_quotes is True
    # The control: the same trade on quotes that were always fresh is clean.
    clean = shadow.ShadowBook(path.with_name("clean.jsonl"))
    opened(clean)
    run(clean, T0 + MIN, fresh(1.04, 1.06, T0 + MIN))
    (c,) = run(clean, T0 + 2 * MIN, fresh(1.30, 1.32, T0 + 2 * MIN))
    assert c.stale_quotes is False
    assert shadow.ShadowBook(path).closed_trades()[0].stale_quotes is True, "the flag was not stored"


def test_a_gap_in_the_readings_counted_as_a_clean_path(path):
    book = shadow.ShadowBook(path)
    opened(book)
    run(book, T0 + MIN, fresh(1.04, 1.06, T0 + MIN))
    later = T0 + 30 * MIN                    # 29 minutes with no cycle at all (a stalled engine)
    (t,) = run(book, later, fresh(1.30, 1.32, later))
    assert t.exit_reason == "quick_profit"
    assert t.stale_quotes is True, "29 unread minutes were not an outage"
    # Normal cadence, even a slow cycle, is not a gap.
    ok = shadow.ShadowBook(path.with_name("ok.jsonl"))
    opened(ok)
    for i in range(1, 5):
        run(ok, T0 + MIN * 2 * i, fresh(1.04, 1.06, T0 + MIN * 2 * i))
    (c,) = run(ok, T0 + MIN * 10, fresh(1.30, 1.32, T0 + MIN * 10))
    assert c.stale_quotes is False


# ----------------------------------------------------------------------- across a restart
def gb_quotes():
    """+$4 (below the $5 gate), then a peak of +$10 (below the $12 quick-profit), then back to +$7."""
    return [(T0 + MIN, fresh(1.04, 1.06, T0 + MIN)),
            (T0 + 2 * MIN, fresh(1.10, 1.12, T0 + 2 * MIN)),
            (T0 + 3 * MIN, fresh(1.07, 1.09, T0 + 3 * MIN))]


def test_the_giveback_peak_was_lost_across_a_restart(path):
    book = shadow.ShadowBook(path)
    opened(book, ask=1.00)
    (at1, q1), (at2, q2), (at3, q3) = gb_quotes()
    assert run(book, at1, q1) == [] and run(book, at2, q2) == []
    assert book.state_for(book.open_trades()[0]).giveback.high == pytest.approx(1.10)

    reborn = shadow.ShadowBook(path)                                    # the restart, mid-trade
    state = reborn.state_for(reborn.open_trades()[0])
    assert state.giveback.high == pytest.approx(1.10), "the peak did not come back from the file"
    (t,) = run(reborn, at3, q3)
    assert t.exit_reason == "giveback", "without the peak the fall from +$10 to +$7 was a hold"
    assert t.exit_bid == 1.07
    assert t.pnl_dollars == pytest.approx(7.0 - round_trip_fees(1, 1, 1.07, market_date(at3)),
                                          abs=1e-6)
    # A trade that lived across a restart has an unobserved stretch: it is shown, not graded.
    assert t.stale_quotes is True


def test_the_giveback_rung_never_armed_without_a_restart(path):
    book = shadow.ShadowBook(path)
    opened(book, ask=1.00)
    out = [run(book, at, q) for at, q in gb_quotes()]
    assert [len(x) for x in out] == [0, 0, 1]
    assert out[2][0].exit_reason == "giveback" and out[2][0].stale_quotes is False


def test_a_restart_with_no_trade_open_flagged_the_next_one(path):
    book = shadow.ShadowBook(path)
    opened(book)
    run(book, T0 + MIN, fresh(1.30, 1.32, T0 + MIN))                    # closed before the restart
    reborn = shadow.ShadowBook(path)
    opened(reborn, f=fire(side="put"), at=T0 + 10 * MIN)
    (t,) = run(reborn, T0 + 11 * MIN, fresh(1.30, 1.32, T0 + 11 * MIN))
    assert t.stale_quotes is False, "a trade opened after the restart was flagged for it"


def test_the_hold_clock_restarted_with_the_process(path):
    book = shadow.ShadowBook(path)
    opened(book, ask=1.00)
    reborn = shadow.ShadowBook(path)
    # 61 trading minutes after the fill the one-hour limit is reached, on a book that never saw the
    # first minute: the clock is the trade's own entry time, kept in the file.
    at = T0 + 61 * MIN
    (t,) = run(reborn, at, fresh(1.02, 1.04, at))
    assert t.exit_reason == "time"


def test_a_peak_was_kept_only_when_the_state_changed_in_memory(path):
    book = shadow.ShadowBook(path)
    opened(book, ask=1.00)
    for i in range(1, 6):
        run(book, T0 + MIN * i, fresh(1.01, 1.03, T0 + MIN * i))      # nothing material changes
    lines = path.read_text().splitlines()
    assert len(lines) <= 3, f"{len(lines)} lines for one quiet trade: the file grows without a reason"


# ------------------------------------------------------------------------ the rules it runs on
def test_the_shadow_rules_were_built_from_different_keys_than_the_engine():
    """``Engine.exit_rules`` is built inline in ``app.build``; the shadow must read the same keys."""
    src = APP.read_text()
    call = next(n for n in ast.walk(ast.parse(src))
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "ExitRules"
                and any(k.arg == "expiry_close_before_end_min" for k in n.keywords))
    expressions = {k.arg: ast.get_source_segment(src, k.value) for k in call.keywords}
    assert "stop_fraction" in expressions and "giveback_enabled" in expressions

    flipped_a = {**CFG, "stop_fraction": 0.33, "giveback_enabled": False, "exit_trend_mode": "off",
                 "max_hold_hours": 2.0, "exit_trailing_enabled": False, "quick_profit_enabled": False,
                 "quick_profit_dollars": 20.0, "quick_profit_fraction": 0.0,
                 "loser_cut_enabled": True, "loser_cut_minutes": 7.0, "loser_cut_reach_dollars": 3.0,
                 "giveback_gate_dollars": 6.0, "giveback_fraction": 0.3, "macd_rsi_enabled": False,
                 "expiry_close_before_end_min": 45.0, "cycle_seconds": 30,
                 "exit_first_concession_ticks": 1, "exit_retry_max_in_cycle": 2}
    flipped_b = {**CFG, "stop_fraction": 0.4, "macd_rsi_indicator_exit_enabled": False,
                 "quick_profit_fraction": 0.07, "exit_trend_mode": "shadow", "max_hold_hours": 3.0}
    seen: dict[str, set] = {name: set() for name in expressions}
    for cfg in (CFG, flipped_a, flipped_b):
        expected = ExitRules(**{name: eval(f"({code})", {"config": cfg})
                                for name, code in expressions.items()})
        assert shadow.exit_rules_from_config(cfg) == expected, "the shadow reads other keys than app.build"
        for name in expressions:
            seen[name].add(repr(getattr(expected, name)))
    never_varied = sorted(n for n, vals in seen.items() if len(vals) < 2)
    assert not never_varied, f"this test did not vary {never_varied}, so it could not tell them apart"


def test_the_engines_own_rules_were_rebuilt_instead_of_used():
    mine = ExitRules(stop_fraction=0.31, max_hold_hours=0.75)
    assert shadow.exit_rules_from_config(mine) is mine
    with pytest.raises(KeyError):
        shadow.exit_rules_from_config({"stop_fraction": 0.25})        # a missing key is not a default


def test_a_shadow_trade_was_carried_past_the_session_end_flatten(path):
    book = shadow.ShadowBook(path)
    entered = dt.datetime(2026, 11, 3, 15, 30, tzinfo=ET)
    opened(book, at=entered)
    (trade,) = book.open_trades()
    before = dt.datetime(2026, 11, 3, 15, 39, tzinfo=ET)           # 21 minutes to the bell
    assert shadow.exit_decision(trade, quote=fresh(1.0, 1.02, before), at=before, config=CFG,
                                state=shadow.ShadowExitState()) is None
    after = dt.datetime(2026, 11, 3, 15, 41, tzinfo=ET)            # 19 minutes: inside the 20-minute lead
    assert shadow.exit_decision(trade, quote=fresh(1.0, 1.02, after), at=after, config=CFG,
                                state=shadow.ShadowExitState()) == ("session_end", 1.0)


def test_the_release_aware_flatten_never_reached_the_shadow(path, monkeypatch):
    """One or two days before a deliveries or earnings release the real ladder flattens 30 minutes
    before the bell and not 20 (``event_aware_rules``), so nothing is carried into the release. A
    shadow that kept the 20-minute clock would hold ten minutes the bot would not, and grade a lot the
    bot never carries. The schedule is a synthetic one: the test must not depend on a calendar entry
    somebody later corrects."""
    from tbot.data import events

    release = dt.datetime(2026, 11, 20, 9, 1, tzinfo=ET)                     # a Friday, before the open
    monkeypatch.setattr(events, "TSLA_SCHEDULE", [events.ScheduledEvent(
        "a test release", release, "deliveries", source="a test, not a real date", confirmed=True)])

    def verdict(day, hour, minute):
        at = dt.datetime(2026, 11, day, hour, minute, tzinfo=ET)
        book = shadow.ShadowBook(path.with_name(f"flat-{day}-{hour}{minute}.jsonl"))
        entered = at.replace(hour=15, minute=5)
        book.open_for(fire(bar_end=entered - 5 * MIN), contract=OCC, ask=1.00, at=entered, blocked_by=None)
        (trade,) = book.open_trades()
        return shadow.exit_decision(trade, quote=fresh(1.0, 1.02, at), at=at, config=CFG,
                                    state=shadow.ShadowExitState())

    # Two days before the release: 25 minutes to the bell is inside the lengthened 30-minute lead ...
    assert verdict(18, 15, 25) is None
    assert verdict(18, 15, 35) == ("session_end", 1.0), "the release-aware 30-minute flatten did not reach the shadow"
    # ... and the same clock on a day four days out is the ordinary 20 minutes, so this is the schedule's doing.
    assert verdict(16, 15, 35) is None
    assert verdict(16, 15, 41) == ("session_end", 1.0)


# --------------------------------------------------------- the book's trades are the gate's evidence
DAY = dt.timedelta(days=1)


def far(q):
    """The same quote on a contract that is months from expiry, so thirty sessions of trades are not
    sold by the expiry rung once the test's 20 Nov contract has expired."""
    return replace(q, expiry=dt.date(2027, 2, 19))


def thirty_winners(book, *, step=DAY):
    """Thirty fires of one side, each a quick winner that closes a minute after it opens. ``step`` is the
    time between them: a day (thirty sessions) or five minutes (all thirty in one session)."""
    for i in range(30):
        bar = BAR + step * i
        at = T0 + step * i
        opened(book, f=fire(bar_end=bar), at=at)
        run(book, at + MIN, far(fresh(1.30 + 0.01 * (i % 5), 1.32 + 0.01 * (i % 5), at + MIN)))


def test_the_books_closed_trades_were_not_evidence_for_the_gate(path):
    gone = ev.BacktestEvidence(status="missing", note="no file")
    book = shadow.ShadowBook(path)
    thirty_winners(book)
    closed = book.closed_trades()
    assert len(closed) == 30 and all(t.exit_reason == "quick_profit" for t in closed)
    table_ = ev.table(gone, closed, z=2.77, min_trades=30, min_fold_fraction=0.6)
    row = table_[("S-RSI30M5", "call")]
    assert row.status == "ELIGIBLE" and row.tier == "option" and row.n == 30, row
    assert row.window_first == dt.date(2026, 11, 3) and row.window_last == dt.date(2026, 12, 2)
    # The same trades read back from the file after a restart are the same evidence.
    again = ev.table(gone, shadow.ShadowBook(path).closed_trades(), z=2.77, min_trades=30,
                     min_fold_fraction=0.6)[("S-RSI30M5", "call")]
    assert (again.status, again.n, again.mean) == (row.status, row.n, pytest.approx(row.mean))
    # One trade that lived across a restart is flagged and is not the 30th: the gate says insufficient.
    keep = shadow.ShadowBook(path.with_name("keep.jsonl"))
    for i in range(29):
        bar, at = BAR + DAY * i, T0 + DAY * i
        opened(keep, f=fire(bar_end=bar), at=at)
        run(keep, at + MIN, far(fresh(1.30, 1.32, at + MIN)))
    opened(keep, f=fire(bar_end=BAR + DAY * 29), at=T0 + DAY * 29)
    reborn = shadow.ShadowBook(keep.path)                                 # the restart, one trade open
    run(reborn, T0 + DAY * 29 + MIN, far(fresh(1.30, 1.32, T0 + DAY * 29 + MIN)))
    last = ev.table(gone, reborn.closed_trades(), z=2.77, min_trades=30,
                    min_fold_fraction=0.6)[("S-RSI30M5", "call")]
    assert len(reborn.closed_trades()) == 30 and last.n == 29 and last.status == "INSUFFICIENT"
    assert "1 flagged" in last.note, last.note


def test_thirty_fires_of_one_session_were_thirty_observations_for_the_gate(path):
    """The book opens a trade for every fire, even while an earlier one of the same side is open, and
    fires minutes apart ride the same move. Thirty quick winners inside one session are one session of
    evidence, not thirty."""
    gone = ev.BacktestEvidence(status="missing", note="no file")
    book = shadow.ShadowBook(path)
    thirty_winners(book, step=5 * MIN)
    assert len(book.closed_trades()) == 30
    row = ev.table(gone, book.closed_trades(), z=2.77, min_trades=30,
                   min_fold_fraction=0.6)[("S-RSI30M5", "call")]
    assert row.status == "INSUFFICIENT" and row.n == 1, row
    assert "29 more than one in a session" in row.note, row.note


# ------------------------------------------------ the rungs that need memory or a chart
def test_the_chart_reading_exit_never_reached_the_shadow(path):
    book, trade = an_open_trade(path)
    at = T0 + 14 * MIN
    closes = [(T0 + MIN * i, 450.0) for i in range(1, 12)] + [(T0 + 12 * MIN, 449.0)]
    q = fresh(1.06, 1.08, at)                                # +$6: in profit, below every other rung
    ctx = shadow.ExitContext(closes=closes)
    # An 11-bar flat run, then a 12th bar that breaks its own 10-bar low: a call is sold in profit.
    out = shadow.exit_decision(trade, quote=q, at=at, config=CFG, state=book.state_for(trade),
                               context=ctx)
    assert out == ("trend", 1.06)
    # No chart supplied, no chart-reading exit: unknown is never a sale.
    assert shadow.exit_decision(trade, quote=q, at=at, config=CFG,
                                state=shadow.ShadowExitState()) is None
    # A losing lot is never sold by the chart: the same bars, a bid under the price paid.
    under = fresh(0.96, 0.98, at)
    assert shadow.exit_decision(trade, quote=under, at=at, config=CFG, state=shadow.ShadowExitState(),
                                context=ctx) is None


def test_the_loser_cut_peak_was_not_fed_to_the_ladder(path):
    cfg = {**CFG, "loser_cut_enabled": True}
    book, trade = an_open_trade(path)
    state = book.state_for(trade)

    def look(minute, bid):
        at = T0 + minute * MIN
        return shadow.exit_decision(trade, quote=fresh(bid, round(bid + 0.02, 2), at), at=at,
                                    config=cfg, state=state)

    for minute, bid in [(2, 1.00), (5, 0.99), (8, 0.98)]:
        assert look(minute, bid) is None
    assert state.loser is not None and state.loser.established and state.loser.peak == 1.00
    # Eleven trading minutes in, under the price paid, and never up $5: the cut sells it.
    assert look(11, 0.95) == ("loser_cut", 0.95)
    # The same lot, but it printed +$5 on the way: the cut leaves it to the stop and the clock.
    book2, trade2 = an_open_trade(path.with_name("up.jsonl"))
    state2 = book2.state_for(trade2)
    for minute, bid in [(2, 1.00), (5, 1.05), (8, 0.98)]:
        at = T0 + minute * MIN
        shadow.exit_decision(trade2, quote=fresh(bid, round(bid + 0.02, 2), at), at=at, config=cfg,
                             state=state2)
    at = T0 + 11 * MIN
    assert shadow.exit_decision(trade2, quote=fresh(0.95, 0.97, at), at=at, config=cfg,
                                state=state2) is None
    # With the switch off (the default) nothing is read or kept.
    book3, trade3 = an_open_trade(path.with_name("off.jsonl"))
    state3 = book3.state_for(trade3)
    shadow.exit_decision(trade3, quote=fresh(0.95, 0.97, at), at=at, config=CFG, state=state3)
    assert state3.loser is None


def test_a_state_field_was_lost_in_the_round_trip():
    when = T0 + MIN
    state = shadow.ShadowExitState(
        giveback=ArmState(high=1.12, prev=(when, 1.10), prev_age_s=4.0, unevaluable_cycles=2),
        trail_hwm=1.08, trail_last_stop=1.03, trail_prev=(when, 1.10, 4.0),
        loser=PeakState(peak=1.12, last_at=when, established=False, why="a gap"),
        saw_stale=True, stale_why=["the quote is 45 s old", "the process restarted"])
    back = shadow.ShadowExitState.from_json(json.loads(json.dumps(state.to_json())))
    assert back.giveback == state.giveback
    assert (back.trail_hwm, back.trail_last_stop, back.trail_prev) == (1.08, 1.03, (when, 1.10, 4.0))
    assert back.loser == state.loser
    assert back.saw_stale is True and back.stale_why == state.stale_why
    # The empty state is also a state.
    empty = shadow.ShadowExitState.from_json(json.loads(json.dumps(shadow.ShadowExitState().to_json())))
    assert empty.giveback == ArmState() and empty.loser is None and not empty.saw_stale
    # A non-finite number is stored as unknown, never as a token a strict reader rejects.
    nan_state = shadow.ShadowExitState(trail_hwm=math.nan, trail_last_stop=math.inf)
    text = json.dumps(nan_state.to_json(), allow_nan=False)
    assert shadow.ShadowExitState.from_json(json.loads(text)).trail_hwm is None


# ------------------------------------------------- the engine is the reference, not a copy of it
def engine_kwargs_to_should_exit() -> set[str]:
    src = (APP.parent / "engine.py").read_text()
    run_exits = next(n for n in ast.walk(ast.parse(src))
                     if isinstance(n, ast.FunctionDef) and n.name == "_run_exits")
    calls = [c for c in ast.walk(run_exits) if isinstance(c, ast.Call)
             and getattr(c.func, "id", "") == "should_exit"]
    assert len(calls) == 1, "Engine._run_exits no longer calls should_exit exactly once"
    return {k.arg for k in calls[0].keywords}


def test_the_engine_fed_the_ladder_an_input_the_shadow_did_not(path, monkeypatch):
    """A new rung's input added to ``Engine._run_exits`` must reach the shadow, or the shadow grades a
    ladder the bot no longer runs."""
    _book, trade = an_open_trade(path)
    spy = Recorder(ExitDecision(ExitReason.HOLD, "hold"))
    monkeypatch.setattr(shadow, "should_exit", spy)
    at = T0 + 3 * MIN
    shadow.exit_decision(trade, quote=fresh(1.07, 1.09, at), at=at, config=CFG,
                         state=shadow.ShadowExitState())
    (kw,) = spy.calls
    engine = engine_kwargs_to_should_exit()
    assert set(kw) == engine, (f"only the engine passes {sorted(engine - set(kw))}; "
                               f"only the shadow passes {sorted(set(kw) - engine)}")


def test_the_trailing_stop_the_shadow_sized_never_reached_the_ladder(path, monkeypatch):
    """The paper config trails a stop (``exit_trailing_enabled``), so the stop the shadow sizes and
    whether it sized one THIS cycle are live inputs to the ladder: while a sized stop trails, the fixed
    +50% TARGET is held back and the position exits on the trail instead. The kwarg-name check above
    cannot see a name passed with the wrong value, and a shadow that dropped them would grade a ladder
    the bot does not run."""
    rules = ExitRules(trailing_enabled=True)
    book, trade = an_open_trade(path)
    state = book.state_for(trade)
    spy = Recorder(ExitDecision(ExitReason.HOLD, "hold"))
    monkeypatch.setattr(shadow, "should_exit", spy)
    ctx = shadow.ExitContext(quote_age_s=5.0, spot=380.0, sigma_1m=0.00005, sigma_1m_samples=30)
    before_it_armed, armed = [], None
    for i, mid in enumerate([1.02, 1.06, 1.10, 1.14, 1.18, 1.22, 1.26, 1.30, 1.34], start=1):
        at = T0 + i * MIN
        shadow.exit_decision(trade, quote=fresh(round(mid - 0.02, 2), round(mid + 0.02, 2), at, delta=0.28),
                             at=at, config=rules, state=state, context=ctx)
        kw = spy.calls[-1]
        if state.trail_last_stop is None:
            before_it_armed.append(kw)
            continue
        armed = kw
        assert kw["trail_stop"] == state.trail_last_stop, "the stop the shadow sized was not handed on"
    assert armed is not None, "the fixture never armed the trail, so it compared nothing"
    assert armed["trail_sized_this_cycle"] is True, "the ladder was told no stop was sized this cycle"
    assert armed["trail_stop"] is not None and armed["trail_stop"] > trade.entry_ask * (1 - rules.stop_fraction)
    # Until it arms there is no stop to hand on, and the ladder is told so.
    assert before_it_armed and all(k["trail_stop"] is None for k in before_it_armed)
    # With the switch off the shadow sizes nothing, so it hands on nothing.
    off_book, off_trade = an_open_trade(path.with_name("off.jsonl"))
    spy.calls.clear()
    at = T0 + 9 * MIN
    shadow.exit_decision(off_trade, quote=fresh(1.32, 1.36, at, delta=0.28), at=at,
                         config=ExitRules(trailing_enabled=False), state=off_book.state_for(off_trade),
                         context=ctx)
    assert spy.calls[-1]["trail_stop"] is None and spy.calls[-1]["trail_sized_this_cycle"] is False


def test_the_shadow_trail_and_the_engine_trail_disagreed_on_identical_inputs():
    """``Engine._trail_step`` and the shadow's copy of it, fed the same readings, size the same stop.

    The sequence climbs until the trail arms, then has a volatile reading (a wider trail must not
    LOWER the stop: the floor at the last confirmed stop), then a drop (the high-water mark must not
    fall), then a recovery. The high-water mark and the last stop are compared as well as the answer,
    because a stop that ignores them can still return the right number on a quiet sequence.
    """
    from tests.test_live_trail_engine import EXPIRY as ENGINE_EXPIRY
    from tests.test_live_trail_engine import HELD, NOW, _book, _engine
    from tests.test_risk_rules import quote as make_quote

    rules = ExitRules(trailing_enabled=True)
    opened_at = NOW - dt.timedelta(minutes=10)
    pf = _book(price=1.00, at=opened_at)
    eng = _engine(pf, exit_rules=rules, process_started_at=opened_at - dt.timedelta(seconds=1))
    pos = pf.open_positions[0]
    trade = shadow.ShadowTrade(
        strategy_id="S-RSI30M5", side="call", bar_end=opened_at, contract=HELD, entry_at=opened_at,
        entry_ask=1.00)
    state = shadow.ShadowExitState()
    sequence = [(1.02, 0.30, 0.00005), (1.06, 0.30, 0.00005), (1.10, 0.30, 0.00005),
                (1.14, 0.29, 0.00005), (1.18, 0.28, 0.00005), (1.22, 0.28, 0.00005),
                (1.26, 0.28, 0.00005), (1.30, 0.28, 0.00005), (1.30, 0.28, 0.0003),
                (1.14, 0.28, 0.00005), (1.30, 0.28, 0.00005), (1.34, 0.28, 0.00005)]
    stops = []
    for i, (mid, delta, sigma) in enumerate(sequence):
        now = opened_at + dt.timedelta(minutes=i + 1)
        q = make_quote(occ_symbol=HELD, expiry=ENGINE_EXPIRY, strike=370.0, bid=round(mid - 0.02, 2),
                       ask=round(mid + 0.02, 2), delta=delta)
        mark, sellable = q.mid, sellable_mark(q.mid, q)
        ctx = shadow.ExitContext(spot=380.0, sigma_1m=sigma, sigma_1m_samples=30)
        live = eng._trail_step(pos, now=now, quote=q, mark=mark, sellable=sellable, spot=380.0,
                               quote_age_s=5.0, sigma_1m=sigma, sigma_1m_sample_count=30)
        mine = shadow._trail_step(state, trade, rules, at=now, quote=q, mark=mark, sellable=sellable,
                                  age=5.0, context=ctx)
        assert mine == live, f"step {i}: shadow {mine} engine {live}"
        assert state.trail_hwm == eng._trail_hwm.get(HELD), f"step {i}: the high-water marks differ"
        assert state.trail_last_stop == eng._trail_last_stop.get(HELD), f"step {i}: last stops differ"
        stops.append(live[0])
    armed = [x for x in stops if x is not None]
    assert armed, "the fixture never armed the trail, so it compared None with None"
    assert armed == sorted(armed), "the stop was lowered"
