"""REST3-4: the eleven lab-core survivors from BLIND-RUN-REST3.json (indices
40-50), each test named after the mistake it reproduces.

    LAB-CORE-0   a rejected lab exit vanished with no journal row
    LAB-CORE-1   an expired, unquoted position was never settled
    LAB-CORE-3   replay understated friction because the close row had no spread
    LAB-CORE-4   the lab's AccountState never supplied spent_today
    LAB-CORE-5   trades_today counted contracts, not entries
    LAB-CORE-6   the lab's exits traded on the raw mid, kinder than the desk's
    LAB-CORE-7   only readiness() excluded degraded-period trades
    LAB-CORE-10  the "stuck" row was keyed per minute, not per bucket
    LAB-CORE-11  no behavioural test covers the lab handing should_exit a trend
    LAB-CORE-12  no test covers _budget_for's per-contract-cap floor
    LAB-CORE-13  trial_key's identity defaults could move with a constant

Every test builds one `StrategyLab` with exactly one `LabBook`, directly
seeded through `Portfolio.apply_fill` rather than through a full entry cycle:
the defect in each finding is in the exit, accounting or bookkeeping path, not
in candidate selection, and a fixture that ran the whole funnel to reach it
would be testing the funnel too.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.broker.base import Fill
from tbot.compute.marketview import build_view
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.risk.exits import ExitReason
from tbot.shadow_learning.research import lab as lab_mod
from tbot.shadow_learning.research.lab import (
    BookSpec,
    LabBook,
    LabTrade,
    StrategyLab,
)
from tbot.shadow_learning.research.lab_journal import LabJournal

# Mid-session Eastern, hours from both the open and the 15:40 flatten window,
# so nothing here is a side effect of the session-boundary guards.
NOW = dt.datetime(2026, 9, 8, 17, 0, tzinfo=dt.UTC)          # 13:00 ET
DAY = NOW.astimezone(ET).date()
FAR_EXPIRY = dt.date(2026, 9, 18)                              # 10 days out


def _quote(expiry, strike, right, bid, ask, *, delta=0.45, theta=-0.20,
           gamma=0.010):
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=expiry, right=right, strike=strike, bid=bid, ask=ask,
        bid_size=50, ask_size=50, last=(bid + ask) / 2 if ask >= bid else bid,
        volume=9000.0, open_interest=2000.0, iv=0.44,
        delta=delta if right == "C" else -delta, gamma=gamma, theta=theta,
        vega=0.20)


def _snapshot(spot, quotes, *, underlying_last=None, underlying_realtime=None,
             underlying_last_ts=None):
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=spot, quotes=quotes, publisher_stamped=True,
                         underlying_last=underlying_last,
                         underlying_realtime=underlying_realtime,
                         underlying_last_ts=underlying_last_ts)


def _view(quotes, *, spot=356.55, **kw):
    return build_view(_snapshot(spot, quotes, **kw), [], now=NOW)


def _spec(book_id="T_test", **overrides) -> BookSpec:
    base = dict(book_id=book_id, name="test book", dte_min=1, dte_max=45,
               max_cost_per_contract=800.0, max_hold_hours=2.0,
               target_fraction=0.50, hypothesis="a fixture, not a strategy")
    base.update(overrides)
    return BookSpec(**base)


def _lab(spec: BookSpec | None = None) -> StrategyLab:
    cfg = load_config({"TBOT_DATA_DIR": "/tmp/rest3-lab-core-unused"})
    book = LabBook.build(spec or _spec())
    return StrategyLab(config=cfg, books=[book], journal=LabJournal(path=None))


def _seed_open(book: LabBook, *, occ: str, quantity: int, avg_cost: float,
               opened_at: dt.datetime, spread: float | None = 0.10,
               meta: dict | None = None, journal: LabJournal | None = None
               ) -> None:
    """Seed an open position directly, bypassing the whole entry funnel.

    ``journal`` also writes the matching "open" row a real entry would have,
    for the tests that replay the journal afterward -- without it, replay has
    only a "close" row and no position to close, and refuses the fill.
    """
    key = f"seed|open|{occ}|{opened_at:%Y%m%dT%H%M}"
    fill = Fill(occ_symbol=occ, quantity=quantity, price=avg_cost, fees=0.0,
               filled_at=opened_at, spread_at_fill=spread, venue="simulator")
    assert book.portfolio.apply_fill(fill, fill_key=key)
    book.open_meta[occ] = dict(meta or {})
    if journal is not None:
        journal.append({
            "key": key, "event": "open", "book": book.spec.book_id,
            "ts": opened_at.isoformat(), "occ": occ, "entry": avg_cost,
            "quantity": abs(quantity), "fees": 0.0, "friction": 0.0,
            "spread": spread, "dte": 0, "delta": 0.0, "confidence": 0.0,
            "carried_by": "seed", "unusual": False, "theo": None,
            "act_threshold": 0.0, "gates": book.spec.gates, "trigger": "signal",
            "scheduled_at": "", "capability_level": "L4",
        })


# ------------------------------------------------------------- LAB-CORE-0
def test_a_rejected_lab_exit_left_no_journal_row_lab_core_0():
    """A sell that `should_exit` demanded and the simulator refused must leave
    a record. `SimulatedBroker.submit` rejects a one-sided quote outright
    (``mid is None``), and the position is carried through with nothing in the
    journal to say an exit was ever attempted -- the exact evidence in the
    audit's probe: three cycles reading `no_candidate`/`flatten` and one
    journal row, `open`.
    """
    lab = _lab()
    book = lab.books[0]
    occ = f"TSLA{FAR_EXPIRY:%y%m%d}C{360000:08d}"
    opened_at = NOW - dt.timedelta(hours=3)     # well past max_hold_hours=2.0
    _seed_open(book, occ=occ, quantity=1, avg_cost=3.00, opened_at=opened_at)

    # The quote exists (so `_run_exits`'s `quote is None` branch is not the one
    # under test) but is one-sided: bid 0 makes `OptionQuote.mid` None, which
    # is exactly what makes `SimulatedBroker.submit` reject the sell.
    quote = _quote(FAR_EXPIRY, 360.0, "C", 0.0, 0.05)
    view = _view([quote])
    marks = {sym: m.value for sym, m in view.marks.items()}

    closed = lab._run_exits(book, view, marks, NOW)

    assert closed == [], "a rejected exit must not be reported as a close"
    assert occ in book.portfolio.positions, "the position must still be open"
    rows = [r for r in lab.journal.rows if r.get("occ") == occ]
    assert rows, ("a rejected exit left NO journal row: the position is "
                 "carried through the flatten and overnight with nothing to "
                 "say an exit was ever attempted")
    assert rows[0]["event"] == "exit_rejected"


def test_a_rejected_lab_exit_journal_row_is_bucketed_not_per_minute():
    """The same fix, mutation-checked against the other mistake it could
    reintroduce: keying the new row on the minute would make LAB-CORE-10's
    unbounded-journal-growth failure again, one event later."""
    lab = _lab()
    book = lab.books[0]
    occ = f"TSLA{FAR_EXPIRY:%y%m%d}C{360000:08d}"
    opened_at = NOW - dt.timedelta(hours=3)
    _seed_open(book, occ=occ, quantity=1, avg_cost=3.00, opened_at=opened_at)
    quote = _quote(FAR_EXPIRY, 360.0, "C", 0.0, 0.05)
    view = _view([quote])
    marks = {sym: m.value for sym, m in view.marks.items()}

    lab._run_exits(book, view, marks, NOW)
    lab._run_exits(book, view, marks, NOW + dt.timedelta(seconds=61))

    rows = [r for r in lab.journal.rows if r.get("event") == "exit_rejected"]
    assert len(rows) == 1, (
        f"{len(rows)} exit_rejected rows for two cycles one minute apart in "
        f"the same bucket")


# ------------------------------------------------------------- LAB-CORE-1
def test_an_expired_unquoted_position_is_never_settled_lab_core_1():
    """A held contract past its own expiry, absent from the snapshot, must be
    settled -- not carried open at cost forever, holding an R15 slot. Settled
    at $0.00, the conservative reading CLAUDE.md 2 requires for a contract this
    file can no longer price."""
    lab = _lab()
    book = lab.books[0]
    expired = dt.date(2026, 9, 4)                # before NOW's market date
    occ = f"TSLA{expired:%y%m%d}C{360000:08d}"
    opened_at = NOW - dt.timedelta(days=6)
    _seed_open(book, occ=occ, quantity=2, avg_cost=3.00, opened_at=opened_at)

    # Nothing in the snapshot carries this contract: it has dropped out.
    unrelated = _quote(FAR_EXPIRY, 400.0, "C", 5.00, 5.05)
    view = _view([unrelated])
    marks = {sym: m.value for sym, m in view.marks.items()}

    cash_before = book.portfolio.cash
    closed = lab._run_exits(book, view, marks, NOW)

    assert closed, "an expired, unquoted position must be settled, not skipped"
    assert occ not in {p.occ_symbol for p in book.portfolio.open_positions}, (
        "the expired position still holds an R15 slot")
    assert book.trades, "the settlement must reach book.trades, or metrics and "\
                        "readiness grade survivors only"
    trade = book.trades[-1]
    assert trade.exit_price == 0.0
    assert trade.exit_reason == str(ExitReason.EXPIRY)
    # A total loss, not an invented credit: cash does not move on a $0 sell.
    assert book.portfolio.cash == pytest.approx(cash_before)
    rows = [r for r in lab.journal.rows if r.get("occ") == occ]
    assert any(r.get("event") == "close" for r in rows), (
        "the settlement must be replayable from the journal")


def test_an_unpriceable_but_not_yet_expired_position_still_only_gets_stuck():
    """The other half of the same branch: a missing quote on a contract that
    has NOT yet expired must still take the old "stuck" path, never settle.
    Settling early would manufacture a loss for a position that may simply be
    absent from one cycle's narrow snapshot."""
    lab = _lab()
    book = lab.books[0]
    occ = f"TSLA{FAR_EXPIRY:%y%m%d}C{360000:08d}"
    opened_at = NOW - dt.timedelta(hours=1)
    _seed_open(book, occ=occ, quantity=1, avg_cost=3.00, opened_at=opened_at)
    unrelated = _quote(FAR_EXPIRY, 400.0, "C", 5.00, 5.05)
    view = _view([unrelated])
    marks = {sym: m.value for sym, m in view.marks.items()}

    closed = lab._run_exits(book, view, marks, NOW)

    assert closed == []
    assert occ in book.portfolio.positions
    assert not book.trades
    rows = [r for r in lab.journal.rows if r.get("occ") == occ]
    assert rows and rows[0]["event"] == "stuck"


# ------------------------------------------------------------- LAB-CORE-3
def test_replay_understates_friction_when_the_close_row_has_no_spread_lab_core_3(
        tmp_path):
    """A restart must rebuild the same friction the uninterrupted run booked.
    `Portfolio.apply_fill` only charges `friction_by_day` `if
    fill.spread_at_fill`, so a close row with no spread key silently drops the
    exit half of every trade's friction on every replay -- loosening R7's
    budget for a book that never actually had the room."""
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    spec = _spec()
    path = tmp_path / "lab.jsonl"
    lab = StrategyLab(config=cfg, books=[LabBook.build(spec)],
                      journal=LabJournal(path=path))
    book = lab.books[0]
    occ = f"TSLA{FAR_EXPIRY:%y%m%d}C{360000:08d}"
    opened_at = NOW - dt.timedelta(hours=3)
    _seed_open(book, occ=occ, quantity=1, avg_cost=3.00, opened_at=opened_at,
              journal=lab.journal)

    quote = _quote(FAR_EXPIRY, 360.0, "C", 3.10, 3.20)   # a real, sellable book
    view = _view([quote])
    marks = {sym: m.value for sym, m in view.marks.items()}
    closed = lab._run_exits(book, view, marks, NOW)
    assert closed, "fixture did not close, nothing to measure a replay against"

    live_friction = book.portfolio.friction_spent(DAY)
    assert live_friction > 0.0, "fixture produced no friction to lose on replay"

    replayed = StrategyLab.build(cfg, specs=(spec,), journal_path=path, now=NOW)
    replayed_friction = replayed.books[0].portfolio.friction_spent(DAY)

    assert replayed_friction == pytest.approx(live_friction), (
        f"replay booked ${replayed_friction:.4f} of {DAY}'s friction against "
        f"${live_friction:.4f} live -- the close row's exit spread was lost")


# ------------------------------------------------------------- LAB-CORE-4/5
def test_spent_today_sums_todays_premium_not_mark_to_market_exposure_lab_core_4():
    """R16's daily budget is about premium PAID today, not `equity - cash`,
    which a closed profitable exit shrinks. Never supplied before this fix,
    `spent_today` fell back to that mark-to-market figure; the audit's probe
    measured 12 entries and $3,660 spent in one session waved through a
    $1,200 budget."""
    lab = _lab()
    book = lab.books[0]
    yesterday = DAY - dt.timedelta(days=1)

    # Closed today: $3.00 x 1 x 100 = $300.
    book.trades.append(LabTrade(
        book_id=book.spec.book_id, occ_symbol="A", opened=DAY,
        opened_at=NOW - dt.timedelta(hours=1), closed_at=NOW,
        entry_price=3.00, exit_price=4.00, quantity=1, fees=0.0, friction=0.0,
        held_hours=1.0, exit_reason="target", dte=5, delta=0.4,
        carried_by="chart", confidence=0.6, unusual=False,
        capability_level="L4"))
    # Closed YESTERDAY: must not count.
    book.trades.append(LabTrade(
        book_id=book.spec.book_id, occ_symbol="B", opened=yesterday,
        opened_at=NOW - dt.timedelta(days=1, hours=1),
        closed_at=NOW - dt.timedelta(days=1),
        entry_price=5.00, exit_price=5.50, quantity=1, fees=0.0, friction=0.0,
        held_hours=1.0, exit_reason="target", dte=5, delta=0.4,
        carried_by="chart", confidence=0.6, unusual=False,
        capability_level="L4"))
    # Open, entered today: $2.00 x 3 x 100 = $600.
    _seed_open(book, occ="C", quantity=3, avg_cost=2.00, opened_at=NOW)
    # Open, entered YESTERDAY, untouched today: must not count.
    _seed_open(book, occ="D", quantity=1, avg_cost=9.00,
              opened_at=NOW - dt.timedelta(days=1, hours=2))

    account = lab._account_state(book, {}, NOW)

    assert account.spent_today == pytest.approx(900.0), (
        f"spent_today {account.spent_today} != $300 (closed today) + $600 "
        f"(opened today); yesterday's $500 and $900 must be excluded")


def test_trades_today_counts_entries_not_distinct_contracts_lab_core_5():
    """A contract entered twice today -- open, close, reopen -- is two
    entries against R16's `max_trades_per_day`, not one. `Portfolio.positions`
    is keyed by contract, so reading it directly counted one dict entry
    regardless of how many times that contract was bought."""
    lab = _lab()
    book = lab.books[0]

    # One round trip on X, opened and closed today.
    book.trades.append(LabTrade(
        book_id=book.spec.book_id, occ_symbol="X", opened=DAY,
        opened_at=NOW - dt.timedelta(hours=2), closed_at=NOW - dt.timedelta(hours=1),
        entry_price=3.00, exit_price=4.00, quantity=1, fees=0.0, friction=0.0,
        held_hours=1.0, exit_reason="target", dte=5, delta=0.4,
        carried_by="chart", confidence=0.6, unusual=False,
        capability_level="L4"))
    # X was re-bought this session and is still open: a SECOND entry.
    _seed_open(book, occ="X", quantity=1, avg_cost=3.20, opened_at=NOW)

    account = lab._account_state(book, {}, NOW)

    assert account.trades_today == 2, (
        f"trades_today {account.trades_today} for one closed and one open "
        f"entry on the same contract today")


# ------------------------------------------------------------- LAB-CORE-6
def test_lab_exits_trigger_on_the_corrected_mark_not_the_raw_mid_lab_core_6():
    """A stop that fires on a freshness-corrected mark must not rest, unfilled,
    on a limit still priced off the stale recorded book -- the incident
    `exit_limit`'s own docstring is written around. The trigger and the fill
    price both have to move with the correction, or a lab win rate is measured
    under a kinder rule than the desk trades.
    """
    lab = _lab(_spec(target_fraction=0.50, max_cost_per_contract=800.0))
    book = lab.books[0]
    occ = f"TSLA{FAR_EXPIRY:%y%m%d}C{360000:08d}"
    opened_at = NOW - dt.timedelta(minutes=30)
    _seed_open(book, occ=occ, quantity=1, avg_cost=3.00, opened_at=opened_at)

    # The recorded book alone shows no stop: mid 2.95, -1.7% against a -50%
    # stop. The underlying has fallen $3.50 since the book was captured, and a
    # corroborated live print (spot_disagreement supplied) says so -- moving
    # the 0.60-delta contract's corrected mark to about $1.16, a -61% stop the
    # recorded book alone never shows.
    quote = _quote(FAR_EXPIRY, 360.0, "C", 2.90, 3.00, delta=0.60, gamma=0.05)
    book_spot = 356.55
    live_spot = book_spot - 3.50
    view = build_view(
        _snapshot(book_spot, [quote], underlying_last=live_spot,
                 underlying_realtime=True, underlying_last_ts=NOW),
        [], now=NOW, spot_disagreement=0.10)
    mark = view.marks[occ]
    assert mark.basis == "shifted", "fixture did not exercise the correction"
    assert mark.value < quote.bid, "fixture's correction did not move the mark "\
                                   "below the recorded book"

    marks = {sym: m.value for sym, m in view.marks.items()}
    # `run_cycle` sets this before calling `_run_exits`; done by hand here
    # since the test calls `_run_exits` directly. See `LabBook.corrected_marks`.
    book._view = view
    closed = lab._run_exits(book, view, marks, NOW + dt.timedelta(minutes=1))

    assert closed, (
        "the corrected mark is well past the stop, and the lab's own trigger "
        "did not close on it")
    trade = book.trades[-1]
    assert trade.exit_reason == str(ExitReason.STOP)
    # The fill must actually move with the correction, not merely tolerate it:
    # a fill still priced at the recorded bid (what a limit built without
    # `sellable` produces, since the recorded price already satisfies it)
    # would pass a "no better than the recorded bid" check while never having
    # reached the corrected book at all.
    assert trade.exit_price < quote.bid - 1.0, (
        f"exit filled at {trade.exit_price}, close to the recorded bid "
        f"{quote.bid} rather than the corrected mark {mark.value:.2f} -- the "
        f"limit or the fill priced off the stale book instead")


def test_lab_simulated_broker_fills_no_better_than_the_corrected_mark_lab_core_6():
    """`SimulatedBroker._fill_price` must see the same correction the trigger
    does -- `corrected_marks` wired at `LabBook.build`, not left `None`."""
    lab = _lab()
    book = lab.books[0]
    occ = f"TSLA{FAR_EXPIRY:%y%m%d}C{360000:08d}"
    _seed_open(book, occ=occ, quantity=1, avg_cost=3.00,
              opened_at=NOW - dt.timedelta(minutes=30))
    quote = _quote(FAR_EXPIRY, 360.0, "C", 2.90, 3.00, delta=0.45, gamma=0.05)
    book_spot = 356.55
    live_spot = book_spot - 3.00
    view = build_view(
        _snapshot(book_spot, [quote], underlying_last=live_spot,
                 underlying_realtime=True, underlying_last_ts=NOW),
        [], now=NOW, spot_disagreement=0.10)
    book._view = view

    corrected = book.corrected_marks()
    assert corrected.get(occ) is not None, "fixture did not produce a corrected mark"
    assert corrected[occ] < quote.bid

    fill_price = book.broker._fill_price(quote, lab_mod.Side.SELL)
    assert fill_price <= corrected[occ] + 1e-9, (
        f"a sell filled at {fill_price}, better than the corrected mark "
        f"{corrected[occ]} -- a kind simulator that dies on contact with a "
        f"venue")


def test_run_cycle_marks_are_view_marks_not_the_raw_mid_lab_core_6():
    """The other call site: `run_cycle` builds the one `marks` dict every book
    is scored, marked and exited against, and it must be `view.marks`'s
    ``.value`` -- already the corrected number for every caller `build_view`
    serves, the lab included -- not the raw `q.mid` that throws that
    correction away before any book ever sees it."""
    lab = _lab()
    quote = _quote(FAR_EXPIRY, 360.0, "C", 2.90, 3.00, delta=0.45, gamma=0.05)
    book_spot = 356.55
    live_spot = book_spot - 3.00
    view = build_view(
        _snapshot(book_spot, [quote], underlying_last=live_spot,
                 underlying_realtime=True, underlying_last_ts=NOW),
        [], now=NOW, spot_disagreement=0.10)
    corrected_value = view.marks[quote.occ_symbol].value
    assert corrected_value != quote.mid, "fixture did not exercise the correction"

    seen: list[dict] = []
    original = lab._run_exits

    def spy(book, v, marks, at):
        seen.append(marks)
        return original(book, v, marks, at)

    lab._run_exits = spy
    lab.run_cycle(view, now=NOW, capability_level="L4")

    assert seen, "fixture did not reach _run_exits"
    assert seen[0].get(quote.occ_symbol) == pytest.approx(corrected_value), (
        f"run_cycle handed _run_exits {seen[0].get(quote.occ_symbol)} for a "
        f"quote whose corrected mark is {corrected_value} (raw mid "
        f"{quote.mid}) -- every book was scored, marked and exited on the "
        f"stale recorded book instead")


# ------------------------------------------------------------- LAB-CORE-7
def _healthy(occ, *, net, level="L4"):
    return LabTrade(
        book_id="X", occ_symbol=occ, opened=DAY,
        opened_at=NOW - dt.timedelta(hours=1), closed_at=NOW,
        entry_price=3.00, exit_price=3.00 + net / 100.0, quantity=1,
        fees=0.0, friction=0.0, held_hours=1.0, exit_reason="target", dte=5,
        delta=0.4, carried_by="chart", confidence=0.6, unusual=False,
        capability_level=level)


def test_metrics_excludes_trades_taken_while_degraded_lab_core_7():
    """readiness() was not the only reader. `metrics()` feeds the leaderboard's
    score and row order, and it counted an L2 round trip -- a broken feed, not
    a strategy -- exactly as it counted a healthy one, contradicting CLAUDE.md
    5's 'periods when the system was degraded are excluded'."""
    lab = _lab()
    book = lab.books[0]
    book.trades = ([_healthy("H", net=10.0) for _ in range(3)]
                  + [_healthy("D", net=10.0, level="L2") for _ in range(2)])

    metrics = book.metrics()

    assert metrics.n_trades == 3, (
        f"metrics() graded {metrics.n_trades} trades from 3 healthy and 2 "
        f"degraded")


def test_cleared_live_bar_excludes_trades_taken_while_degraded_lab_core_7():
    lab = _lab()
    book = lab.books[0]
    healthy = LabTrade(
        book_id="X", occ_symbol="H", opened=DAY, opened_at=NOW, closed_at=NOW,
        entry_price=3.0, exit_price=3.1, quantity=1, fees=0.0, friction=0.0,
        held_hours=1.0, exit_reason="target", dte=5, delta=0.4,
        carried_by="chart", confidence=0.6, unusual=False,
        act_threshold=0.90, capability_level="L4")
    degraded = dataclasses.replace(healthy, occ_symbol="D", capability_level="L2")
    book.trades = [healthy, degraded]

    assert [t.occ_symbol for t in book.cleared_live_bar()] == ["H"]


def test_daily_returns_excludes_trades_taken_while_degraded_lab_core_7():
    lab = _lab()
    book = lab.books[0]
    book.trades = [_healthy("H", net=25.0), _healthy("D", net=-9999.0, level="")]

    returns = lab.daily_returns()

    assert returns[book.spec.book_id] == [pytest.approx(25.0)], (
        f"{returns[book.spec.book_id]} included a trade with no recorded "
        f"capability level")


# ------------------------------------------------------------ LAB-CORE-10
def test_a_stuck_position_writes_one_journal_row_a_bucket_not_a_minute_lab_core_10():
    """An unclosable position re-fires `_run_exits` every cycle for as long as
    its quote stays missing. Keyed on the minute, that is one journal row a
    book a minute forever on a disk the operator reports as nearly full;
    keyed on the heartbeat bucket, it is one row per five minutes."""
    lab = _lab()
    book = lab.books[0]
    occ = f"TSLA{FAR_EXPIRY:%y%m%d}C{360000:08d}"
    _seed_open(book, occ=occ, quantity=1, avg_cost=3.00,
              opened_at=NOW - dt.timedelta(minutes=10))
    unrelated = _quote(FAR_EXPIRY, 400.0, "C", 5.00, 5.05)
    view = _view([unrelated])
    marks = {sym: m.value for sym, m in view.marks.items()}

    for offset in (0, 61, 122):     # three cycles inside one 5-minute bucket
        lab._run_exits(book, view, marks, NOW + dt.timedelta(seconds=offset))

    stuck = [r for r in lab.journal.rows if r.get("event") == "stuck"]
    assert len(stuck) == 1, (
        f"{len(stuck)} 'stuck' rows for three cycles inside one bucket")


# ------------------------------------------------------------ LAB-CORE-11
def test_the_lab_hands_should_exit_the_real_trend_not_none_lab_core_11():
    """A position past `max_hold_hours` but inside the trend-hold ceiling,
    with the underlying genuinely still moving its way, must be held rather
    than sold on the stopwatch -- and that behaviour is reachable only if
    `_run_exits` hands `should_exit` the real `SpotTrail.trend`, not a
    hard-coded `None`. The audit's own mutation
    (`trend=self.spot_trail.trend(at) and None`) passed the full suite; this
    test is the one that must not.
    """
    lab = _lab(_spec(max_hold_hours=2.0, target_fraction=0.50))
    book = lab.books[0]
    occ = f"TSLA{FAR_EXPIRY:%y%m%d}C{360000:08d}"
    opened_at = NOW - dt.timedelta(hours=2, minutes=10)   # past max_hold_hours
    _seed_open(book, occ=occ, quantity=1, avg_cost=3.00, opened_at=opened_at)

    # A calm book: no target, no stop, negligible decay -- so step 7, the hard
    # clock, is the only thing that can fire.
    quote = _quote(FAR_EXPIRY, 360.0, "C", 3.02, 3.08, theta=-0.05)
    view = _view([quote])
    marks = {sym: m.value for sym, m in view.marks.items()}

    # A real, favourable trend: three rising readings inside the 15-minute
    # window, the newest at `NOW` itself.
    for minutes_ago, spot in ((10, 355.0), (5, 356.0), (0, 357.0)):
        lab.spot_trail.note(spot, NOW - dt.timedelta(minutes=minutes_ago))

    closed = lab._run_exits(book, view, marks, NOW)

    assert closed == [], (
        "the underlying is still moving this position's way; a real trend "
        "must extend the hold past max_hold_hours, not sell on the stopwatch")
    assert occ in book.portfolio.positions


# The mutation-proof for this test -- reinstate
# `trend=self.spot_trail.trend(at) and None`, confirm
# `test_the_lab_hands_should_exit_the_real_trend_not_none_lab_core_11` fails,
# restore -- is run by hand against the source file rather than encoded here:
# a test that edits and reloads the module under test is a hazard to every
# other test in the same process (parallel runs, import caches, a crash mid
# write leaving the file mutated), which is a worse failure mode than the one
# this file exists to catch.


# ------------------------------------------------------------ LAB-CORE-12
def test_budget_for_floors_at_the_per_contract_cap_even_under_a_lower_desk_budget_lab_core_12():
    """A budget below a book's own per-contract cap means no trade at that cap
    can ever be placed. `_budget_for` floors at `cap` even when the desk's own
    budget is lower; the audit's mutation
    (`return min(derived, float(desk_budget))`) drops that floor and passed
    the full suite."""
    result = lab_mod._budget_for(1000.0, concurrent=1, desk_budget=500.0)

    assert result == 1000.0, (
        f"_budget_for returned {result}, below its own $1,000 per-contract "
        f"cap against a lower $500 desk budget")


# Mutation-proof run by hand: reinstate `return min(derived,
# float(desk_budget))` at `_budget_for`'s last line, confirm the test above
# fails (500.0 != 1000.0), restore.


# ------------------------------------------------------------ LAB-CORE-13
def test_trial_key_does_not_move_when_a_pinned_default_moves_lab_core_13():
    """`trial_key` omits a parameter equal to its identity default, and used to
    read that default off `BookSpec.__dataclass_fields__[name].default` --
    which follows the *current* value of `BOOK_CAPITAL`. A book that leaves
    `capital` unset silently changes economics the moment that constant moves,
    while its key, still omitting a field "equal to the default", stays
    unchanged: the registry counts the widened cap as the same configuration
    it always was, contradicting `trial_key`'s own promise that "raising a cap
    can never ride in under an old book's name".
    """
    spec = _spec()
    before = dataclasses.replace(spec, capital=5_000.0)   # today's real default
    key_before = before.trial_key()
    assert "capital=" not in key_before, (
        "fixture assumption wrong: 5000.0 is not today's pinned default")

    field = BookSpec.__dataclass_fields__["capital"]
    original_default = field.default
    try:
        # Simulate a later release raising BOOK_CAPITAL to $6,000: every book
        # that left `capital` at its default now trades $6,000 with no edit to
        # its own spec.
        field.default = 6_000.0
        after = dataclasses.replace(spec, capital=6_000.0)
        key_after = after.trial_key()
    finally:
        field.default = original_default

    assert key_after != key_before, (
        "raising BOOK_CAPITAL rode in under the old book's trial_key: "
        f"before={key_before!r} after={key_after!r}")
    assert "capital=6000" in key_after
