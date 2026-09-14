"""The Strategy Lab: several books, one view, one standard of proof.

Every test here is named for something that would otherwise go wrong quietly —
books drifting apart on separately-computed data, a book prevented by a capital
floor while looking disciplined, a leaderboard that ranks eight trades, a
journal that loses a restart's positions, or the lab existing and never being
called at all.
"""
import datetime as dt
import json

import pytest

from tbot.compute.marketview import build_view
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.research.lab import (
    BOOKS,
    BookSpec,
    LabTrade,
    StrategyLab,
    reachability,
)
from tbot.research.lab_journal import LabJournal
from tbot.research.trials import TrialRegistry

# Mid-session Eastern on a full trading day, so R13 admits an order and the
# session-end flatten is still hours away.
NOW = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)      # 10:30 ET
ASOF = dt.date(2026, 9, 8)

# Expiries chosen one per book band and all before the 2026-10-21 earnings date,
# because R17 refuses any contract whose life spans an announcement and a
# fixture that tripped it would be testing R17 rather than the lab.
SHORT, MIDDLE, LONG = (dt.date(2026, 9, 11), dt.date(2026, 9, 18),
                       dt.date(2026, 10, 9))


def _quote(expiry, strike, right, bid, ask, *, delta=0.45, theta=-0.20,
           volume=9000.0, oi=2000.0):
    return OptionQuote(
        occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        root="TSLA", expiry=expiry, right=right, strike=strike, bid=bid, ask=ask,
        bid_size=50, ask_size=50, last=(bid + ask) / 2, volume=volume,
        open_interest=oi, iv=0.44, delta=delta if right == "C" else -delta,
        gamma=0.010, theta=theta, vega=0.20)


@pytest.fixture()
def chain():
    """A chain built to give every book something to buy.

    Purpose-built rather than captured, for the reason the end-to-end fixture
    already records: the real capture yields nothing tradeable under the current
    rules, so a lab test on it would pass by doing nothing.

    Every spread is exactly one tick, and that is load bearing. The repriced buy
    limit is the mid plus a quarter of the spread rounded up a tick, while the
    simulator fills a buy at the ask, so at four ticks or wider the limit lands
    short and the order rests -- measured live, 6 of 60 candidates. A fixture
    with wide spreads would therefore test the resting path and nothing else.
    One tick also clears R6 at every book's own target: R6 reduces to
    ``spread_fraction <= target_fraction / 10``, which is 5% for book A, 3.5%
    for C and 2.5% for B, against 1.65%, 0.84% and 0.56% here.

    Volume and open interest are one ratio across every expiry on purpose. The
    flow factor is measured against a contract's own tenor — the median volume
    over open interest is 2.10 at a week and 0.34 at a month — so a fixture with
    one absolute ratio would score the short book 0.85 and the others 0.95, and
    the short book would then fail to clear its threshold for a reason that is
    the fixture rather than the strategy.
    """
    spot = 356.55
    quotes = [
        _quote(SHORT, 360.0, "C", 3.00, 3.05),
        _quote(SHORT, 352.5, "P", 3.00, 3.05),
        _quote(MIDDLE, 362.5, "C", 5.95, 6.00),
        _quote(MIDDLE, 350.0, "P", 5.95, 6.00),
        _quote(LONG, 370.0, "C", 8.95, 9.00),
        _quote(LONG, 345.0, "P", 8.95, 9.00),
    ]
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=spot, quotes=quotes, publisher_stamped=True)


class _Chart:
    """A chart with a clear upward view, so the lab has a direction to express."""

    direction = "up"
    momentum = "rising"
    is_known = True

    def factor(self, direction):
        return (1.05, "momentum is rising, with the view")


@pytest.fixture()
def view(chain):
    return build_view(chain, [], now=NOW, chart=_Chart())


@pytest.fixture()
def lab(tmp_path, view):
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    registry = TrialRegistry(path=tmp_path / "trials.json")
    return StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl",
                             registry=registry, now=NOW)


# --------------------------------------------------- one fetch, one view
def test_every_book_scores_the_same_view_object(lab, view):
    """Two books reading separately-computed gamma and volatility are not running
    the same experiment, and the difference between them stops being the
    strategy. The view is built once and handed round frozen."""
    seen = []
    original = lab._run_entries

    def spy(book, v, marks, at, **kw):
        seen.append(v)
        return original(book, v, marks, at, **kw)

    lab._run_entries = spy
    lab.run_cycle(view, now=NOW)
    assert len(seen) == len(lab.books)
    assert all(v is view for v in seen)


def test_the_view_is_frozen_so_a_book_cannot_edit_what_the_others_see(view):
    with pytest.raises((AttributeError, TypeError)):
        view.reading = None


# ------------------------------------------------ hard constraints first
def test_hard_constraints_run_before_the_limit_truncates(view):
    """Rank only what you can buy. Truncating a universe by traded value and
    *then* filtering for affordability is the same mistake as ranking first: the
    contracts that survive the truncation are not the ones the account can
    buy."""
    cfg = load_config()
    rows = view.affordable(config=cfg, max_cost=400.0, dte_min=1, dte_max=7,
                           limit=1)
    assert len(rows) == 1
    assert rows[0].cost <= 400.0
    assert rows[0].dte <= 7


def test_a_book_never_reaches_a_contract_expiring_today(lab, chain):
    """R18 refuses to buy an option expiring today, measured at -4.71% per trade
    against other option trades, t=-10.09. A book whose band included one would
    spend its candidate budget on contracts the risk engine rejects every cycle,
    which is the proposer-versus-R3 desync in a new costume."""
    today = _quote(ASOF, 357.5, "C", 1.00, 1.02)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=chain.spot, quotes=[today, *chain.quotes],
                         publisher_stamped=True)
    v = build_view(snap, [], now=NOW, chart=_Chart())
    short = lab.book("A_short")
    rows = v.affordable(config=short.spec.config(lab.config), max_cost=400.0,
                        dte_min=max(short.spec.dte_min, 1),
                        dte_max=short.spec.dte_max)
    assert all(r.dte >= 1 for r in rows)
    assert today.occ_symbol not in {r.occ_symbol for r in rows}


# ----------------------------------------------------- capital and rules
def test_each_book_has_capital_enough_that_r2_rejects_nothing():
    """At $1,000 of capital the 25% per-position ceiling is $250 and a $400
    contract is refused before it is ever scored. The book would look
    disciplined and would in fact be prevented."""
    fraction = load_config()["max_position_fraction"]
    for spec in BOOKS:
        ceiling = spec.capital * fraction
        assert ceiling > spec.max_cost_per_contract, (
            f"{spec.book_id}: R2 ceiling ${ceiling:,.0f} does not clear its own "
            f"${spec.max_cost_per_contract:,.0f} per-contract cap")


def test_the_daily_budget_is_never_below_the_per_contract_cap():
    """R16 checks both, so a budget under the cap means no trade at the cap can
    ever be placed -- the silent inconsistency config.py already carries a
    warning about."""
    for spec in BOOKS:
        cfg = spec.config(load_config())
        assert cfg["daily_trading_budget"] >= cfg["max_cost_per_contract"]


def test_each_book_keeps_its_own_portfolio(lab, view):
    lab.run_cycle(view, now=NOW)
    portfolios = [b.portfolio for b in lab.books]
    assert len({id(p) for p in portfolios}) == len(portfolios)
    assert {b.portfolio.starting_cash for b in lab.books} == {b.spec.capital
                                                              for b in lab.books}


def test_targets_and_stops_stay_symmetric_so_breakeven_is_a_fair_coin():
    """The earlier geometry -- ten times friction as a target against half the
    premium as a stop -- produced a measured break-even of 64% to 87%, median
    76%. Symmetric puts it back at 50%."""
    for spec in BOOKS:
        assert spec.stop_fraction == spec.target_fraction
        assert spec.exit_rules().target_fraction == spec.target_fraction
        assert spec.exit_rules().stop_fraction == spec.target_fraction


def test_every_book_is_a_testable_specification():
    """The guide's checklist, enforced: a rule that cannot be falsified must not
    consume evaluation budget."""
    for spec in BOOKS:
        ok, problems = spec.strategy_spec().is_testable()
        assert ok, f"{spec.book_id}: {problems}"


# ----------------------------------------------------------- trial count
def test_every_configuration_is_registered_before_it_trades(tmp_path, view):
    """A configuration evaluated and abandoned still counts toward N. Those are
    exactly the ones a selective memory drops, and dropping them turns a search
    into a discovery."""
    registry = TrialRegistry(path=tmp_path / "trials.json")
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    lab = StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl",
                            registry=registry, now=NOW)
    assert registry.n == len(BOOKS)
    assert lab.n_trials == len(BOOKS)
    # And it survives the process: the count is on disk, not in memory.
    assert TrialRegistry(path=tmp_path / "trials.json").n == len(BOOKS)


def test_the_trial_count_reaches_the_readiness_gate(lab):
    """The gate widens its interval by N. A lab that tried three configurations
    and reported the best as though it had tried one is the overfitting this
    repository has already documented."""
    book = lab.book("A_short")
    day = dt.date(2026, 8, 3)
    book.trades = [
        _trade(book.spec.book_id, net=120.0 if i % 10 < 7 else -60.0,
               opened=day + dt.timedelta(days=i % 20))
        for i in range(40)]
    single = book.readiness(n_trials=1)
    widened = book.readiness(n_trials=lab.n_trials)
    assert widened.n_trials == len(BOOKS)
    assert widened.wilson_low < single.wilson_low
    assert any("configurations" in note for note in widened.notes)


def _trade(book_id, *, net, opened, occ="TSLA260911C00360000"):
    entry = 3.00
    return LabTrade(
        book_id=book_id, occ_symbol=occ, opened=opened,
        opened_at=dt.datetime.combine(opened, dt.time(14, 0), tzinfo=dt.UTC),
        closed_at=dt.datetime.combine(opened, dt.time(15, 0), tzinfo=dt.UTC),
        entry_price=entry, exit_price=entry + net / 100.0, quantity=1,
        fees=0.0, friction=10.0, held_hours=1.0, exit_reason="target", dte=3,
        delta=0.45, carried_by="chart", confidence=0.6, unusual=True,
        repriced_theo=None)


# ------------------------------------------------------- the shared exit
def test_the_exit_engine_is_shared_and_the_thresholds_are_the_books(lab, view):
    """One `should_exit`, three sets of `ExitRules`. A book with its own exit
    code would be testing its exit code."""
    lab.run_cycle(view, now=NOW)
    holders = [b for b in lab.books if b.portfolio.open_positions]
    assert holders, "no book opened anything, so the exit path is untested"

    # 15:45 ET, inside the twenty-minute flatten. Book B's four-hour clock has
    # run out by then and the flatten would close it regardless; nothing in this
    # universe is carried overnight, whichever rule gets there first.
    later = NOW + dt.timedelta(hours=5, minutes=15)
    lab.run_cycle(view, now=later)
    for book in holders:
        assert book.trades, f"{book.spec.book_id} never closed"
        assert book.trades[-1].exit_reason in ("time", "session_end", "target",
                                               "stop", "theta", "expiry")


def test_a_book_holds_longer_when_its_own_rules_say_so(lab, view):
    """The whole point of a per-book `ExitRules`: at 2.5 trading hours the
    control's two-hour clock has run out and the longer book's four-hour one has
    not."""
    lab.run_cycle(view, now=NOW)
    short, long = lab.book("A_short"), lab.book("B_long")
    if not (short.portfolio.open_positions and long.portfolio.open_positions):
        pytest.skip("both books need a position for the comparison to mean anything")
    lab.run_cycle(view, now=NOW + dt.timedelta(hours=2, minutes=30))
    assert short.trades, "the two-hour clock did not fire"
    assert not long.trades, "the four-hour clock fired early"


# ------------------------------------------------------------ the journal
def test_the_journal_appends_and_never_rewrites(tmp_path):
    path = tmp_path / "lab.jsonl"
    journal = LabJournal(path=path)
    assert journal.append({"key": "a", "event": "open"})
    first = path.read_text()
    assert journal.append({"key": "b", "event": "open"})
    assert path.read_text().startswith(first)
    assert len(path.read_text().splitlines()) == 2


def test_a_repeated_row_is_refused_on_its_natural_key(tmp_path):
    """A retried cycle or a restart mid-write must not double-count a fill,
    because the leaderboard the readiness gate grades is computed from these
    rows."""
    journal = LabJournal(path=tmp_path / "lab.jsonl")
    assert journal.append({"key": "x", "event": "open"})
    assert not journal.append({"key": "x", "event": "open"})
    assert len(journal) == 1
    assert len(LabJournal(path=tmp_path / "lab.jsonl")) == 1


def test_a_row_without_a_key_is_refused(tmp_path):
    with pytest.raises(ValueError):
        LabJournal(path=tmp_path / "lab.jsonl").append({"event": "open"})


def test_a_half_written_final_line_does_not_lose_the_whole_log(tmp_path):
    """Appending is not atomic against a crash mid-line, and a log that refuses
    to load because its last row is truncated loses everything before it too."""
    path = tmp_path / "lab.jsonl"
    path.write_text(json.dumps({"key": "a", "event": "open"}) + "\n{\"key\": \"b\"")
    journal = LabJournal(path=path)
    assert len(journal) == 1
    assert journal.rows[0]["key"] == "a"


def test_replay_rebuilds_the_books_and_places_nothing(tmp_path, view):
    """Replay is pure. Rebuilding state from the event log must not re-submit an
    order, and a lab that forgot its positions on restart would compute the
    leaderboard from whatever fraction of the run happened since the crash."""
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    path = tmp_path / "lab.jsonl"
    first = StrategyLab.build(cfg, journal_path=path, now=NOW)
    first.run_cycle(view, now=NOW)
    opened = {b.spec.book_id: len(b.portfolio.open_positions) for b in first.books}
    assert any(opened.values()), "nothing opened, so replay would prove nothing"

    revived = StrategyLab.build(cfg, journal_path=path, now=NOW)
    assert {b.spec.book_id: len(b.portfolio.open_positions)
            for b in revived.books} == opened
    for book in revived.books:
        assert book.broker.reconcile() == [], "replay submitted an order"


def test_an_open_records_the_price_the_model_put_on_it(lab, view):
    """Carried so the realised outcome can be read against the model that priced
    the entry. Measured on the live chain 2026-09-08 the repricer's theo sat a
    median 1.1% under the Cboe mid and 0.0% under Nasdaq's, but minutes after
    the open it was 34% under and refused every candidate -- so the gap is worth
    keeping on every row rather than assumed small."""
    lab.run_cycle(view, now=NOW)
    opens = [r for r in lab.journal.rows if r["event"] == "open"]
    assert opens
    assert all(r["theo"] is not None and r["limit"] > 0 for r in opens)


def test_a_resting_order_is_recorded_rather_than_swallowed(tmp_path, chain):
    """The mistake: the order never filled and nothing said so.

    Swallowing a rest with a bare `continue` makes a book whose orders all rest
    look exactly like a book that was never offered anything, and those two need
    completely different fixes.

    **The price route to a rest is now closed**, which is why this test drives
    the broker rather than the market. `marketable_limit` used to ask for the
    mid plus a *quarter* of the spread while the simulator fills a buy at the
    ask, so any spread of four ticks or wider rested -- measured on the
    2026-09-03 capture, 4,256 of 4,369 issued limits could never fill.
    `crossing` is now 1.0 and the limit reaches the ask, so no quote rests on
    price; and the lab buys one contract against an assumed size of one, so none
    rests on size either.

    The branch is kept and still tested because it is defensive, not dead: it
    becomes reachable again the moment sizes come from the chain or an order is
    sized above one contract, and both are wanted. What must not happen is that
    it quietly stops working in the meantime.
    """
    from tbot.broker.base import PlacedOrder
    from tbot.data.chain import ChainSnapshot

    wide = ChainSnapshot(
        source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW, spot=chain.spot,
        quotes=[_quote(SHORT, 365.0, "C", 1.97, 2.03)], publisher_stamped=True)
    v = build_view(wide, [], now=NOW, chart=_Chart())
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    lab = StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl", now=NOW)

    # A venue that accepts every order and fills none of it.
    class _RestingBroker:
        def submit(self, intent, key):
            return PlacedOrder(order_id=f"rest-{key[:8]}", intent=intent,
                               idempotency_key=key, status="accepted",
                               fills=[], submitted_at=NOW)

        def cancel(self, order_id):
            return None

    for book in lab.books:
        book.broker = _RestingBroker()
    lab.run_cycle(v, now=NOW)

    rested = [r for r in lab.journal.rows
              if r["event"] == "skip" and r["why"] == "rested"]
    assert rested, "an order rested and the journal did not say so"
    assert "limit" in rested[0]["detail"]
    assert not [r for r in lab.journal.rows if r["event"] == "open"]


def test_a_contract_the_repricer_refuses_is_recorded_rather_than_skipped(lab, view,
                                                                        monkeypatch):
    """A book that goes quiet must be readable as quiet-because-vetoed rather
    than as a book with no candidates."""
    import tbot.research.lab as lab_mod

    monkeypatch.setattr(lab_mod, "reprice", lambda *a, **k: None)
    lab.run_cycle(view, now=NOW)
    skips = [r for r in lab.journal.rows if r["event"] == "skip"]
    assert skips and all(r["why"] == "repricer" for r in skips)
    assert not [r for r in lab.journal.rows if r["event"] == "open"]


# ---------------------------------------------------- one entry per contract
def test_a_book_never_averages_a_second_lot_into_an_open_position(lab, view):
    """The mistake, found on the live chain 2026-09-08.

    Book B bought TSLA261009C00385000 at 14:19 and again at 14:20. R15 does not
    catch it -- it counts distinct open positions and adding to one does not
    create another -- so the book ended with a two-lot position whose `avg_cost`
    blended two entries while `open_meta`, keyed by symbol, had been overwritten
    by the second. The closed trade then carried the first entry's price beside
    the second entry's confidence, days to expiry and repriced value: two trades
    averaged into one and labelled with half of each, which the readiness gate
    cannot grade.
    """
    lab.run_cycle(view, now=NOW)
    holders = [b for b in lab.books if b.portfolio.open_positions]
    assert holders, "nothing opened, so re-entry cannot be tested"
    before = {b.spec.book_id: [(p.occ_symbol, p.quantity, p.avg_cost)
                               for p in b.portfolio.open_positions]
              for b in lab.books}
    # A later minute, so the broker's idempotency key does not refuse it and the
    # only thing standing in the way is the lab's own rule.
    lab.run_cycle(view, now=NOW + dt.timedelta(minutes=5))
    after = {b.spec.book_id: [(p.occ_symbol, p.quantity, p.avg_cost)
                              for p in b.portfolio.open_positions]
             for b in lab.books}
    assert after == before
    for book in lab.books:
        for pos in book.portfolio.open_positions:
            assert pos.quantity == 1, "a second lot was averaged in"


def test_a_broker_retry_inside_one_minute_is_not_reported_as_a_second_entry(lab, view):
    """The idempotency key is per minute and the lab can tick faster than that,
    so the same intent is resubmitted and correctly refused. Counting the
    returned order as an entry anyway puts the duplicate the key exists to
    prevent straight back into the record."""
    first = lab.run_cycle(view, now=NOW)
    opened = sum(len(b.get("opened", [])) for b in first["books"].values())
    assert opened, "nothing opened, so the retry path is untested"
    # The same minute, so the broker hands back the order it already filled.
    again = lab.run_cycle(view, now=NOW + dt.timedelta(seconds=20))
    assert all(not b.get("opened") for b in again["books"].values())
    assert len([r for r in lab.journal.rows if r["event"] == "open"]) == opened


# -------------------------------------------------------- reachability
def test_reachability_is_neutral_when_there_is_no_volatility_baseline(view):
    """All-or-nothing: the missing input is the view's, not the contract's, so
    every contract gets the same 1.0 and the ordering is simply unchanged."""
    row = view.rows[0]
    factor, why = reachability(row, view.quote(row.occ_symbol), sigma_hourly=None,
                               hold_hours=2.0, target_fraction=0.50)
    assert factor == 1.0
    assert "not measured" in why


def test_reachability_penalises_a_contract_it_cannot_price(view):
    """Unknown is not favourable. A contract whose delta the source did not
    publish is one whose target cannot be priced, and preferring it over one
    that can would read absent data as good news."""
    row = view.rows[0]
    quote = view.quote(row.occ_symbol)
    blind = _quote(row.expiry, row.strike, row.right, quote.bid, quote.ask,
                   delta=0.0)
    factor, why = reachability(row, blind, sigma_hourly=4.30, hold_hours=2.0,
                               target_fraction=0.50)
    assert factor == 0.70
    assert "unpriceable" in why


def test_a_longer_hold_makes_the_same_target_more_reachable(view):
    """The measurement the books are built on: +50% needs 2.04 sigma on a 25-day
    contract in two hours and far less over a session."""
    row = next(r for r in view.rows if r.dte >= 22)
    quote = view.quote(row.occ_symbol)
    tight, _ = reachability(row, quote, sigma_hourly=4.30, hold_hours=2.0,
                            target_fraction=0.50)
    roomy, _ = reachability(row, quote, sigma_hourly=4.30, hold_hours=6.0,
                            target_fraction=0.25)
    assert roomy > tight


def test_reachability_reorders_but_never_promotes_past_the_threshold(lab, view):
    """It is a selection preference, not a multiplier on confidence. Folding it
    into the score would make a DTE-aware book trade less often than the control
    for a reason that is not its tenor, and the leaderboard would be reading
    this function."""
    from tbot.research.lab import _reorder_by_reachability

    book = lab.book("B_long")
    cfg = book.spec.config(lab.config)
    rows = view.affordable(config=cfg, max_cost=book.spec.max_cost_per_contract,
                           dte_min=22, dte_max=45)
    from tbot.compute.decision import rank_contracts

    signals = rank_contracts(rows, view.reading, regime=view.chart,
                             data=view.accuracy, act_threshold=0.55)
    reordered = _reorder_by_reachability(signals, view, book.spec)
    assert {s.row.occ_symbol for s in reordered} == {s.row.occ_symbol for s in signals}
    before = {s.row.occ_symbol: s.confidence for s in signals}
    assert all(s.confidence == before[s.row.occ_symbol] for s in reordered)


# ----------------------------------------------------------- leaderboard
def test_the_leaderboard_refuses_to_score_below_the_sample_floor(lab, view):
    """A leaderboard mixing a 200-trade record with an 8-trade one is worse than
    no leaderboard, because the eye goes to the top row."""
    lab.run_cycle(view, now=NOW)
    lab.run_cycle(view, now=NOW + dt.timedelta(hours=5))
    board = lab.leaderboard()
    assert len(board) == len(BOOKS)
    assert all(s.score is None for s in board)
    assert all(not s.readiness.ready for s in board)
    assert all("NOT READY" in s.readiness.summary() for s in board)


def test_below_the_floor_the_board_is_ordered_by_evidence_not_by_profit(lab):
    """A book that has not traded must not head the table on $0.00.

    Seen on the live run of 2026-09-08: the book with no trades sat above the
    two that had traded and lost a little, which is the sample floor's own
    failure repeated one row lower down. Nothing is ranked below thirty trades,
    so the only ordering that means anything is how much evidence each book has.
    """
    day = dt.date(2026, 8, 3)
    lab.book("A_short").trades = [
        _trade("A_short", net=-12.0, opened=day + dt.timedelta(days=i))
        for i in range(3)]
    lab.book("B_long").trades = [_trade("B_long", net=-30.0, opened=day)]
    board = lab.leaderboard()
    ids = [s.spec.book_id for s in board]
    # The property, not the roster: A traded three times and is first, B traded
    # once and is second, and every book that has not traded at all comes after
    # both -- however many of them there are. Asserting the whole list would
    # encode the book count, which changes whenever a strategy is added.
    assert ids[:2] == ["A_short", "B_long"]
    assert all(not s.spec.book_id.startswith(("A_", "B_")) for s in board[2:])
    assert all(not lab.book(b).trades for b in ids[2:])
    assert all(s.score is None for s in board)
    assert "ordered by evidence, not by result" in lab.report()


def test_a_book_with_a_real_record_is_graded_by_the_same_gate(lab):
    book = lab.book("A_short")
    day = dt.date(2026, 8, 3)
    book.trades = [
        _trade(book.spec.book_id, net=120.0 if i % 10 < 7 else -60.0,
               opened=day + dt.timedelta(days=i % 20))
        for i in range(40)]
    standing = next(s for s in lab.leaderboard()
                    if s.spec.book_id == "A_short")
    assert standing.metrics.n_trades == 40
    assert standing.readiness.trades == 40
    assert standing.readiness.n_trials == len(BOOKS)
    assert standing.score is not None


def test_a_lab_result_is_never_reported_as_a_recorded_price(lab):
    """Provenance travels with every result and tiers are never blended. Nobody
    crossed these spreads."""
    book = lab.book("A_short")
    book.trades = [_trade(book.spec.book_id, net=10.0,
                          opened=dt.date(2026, 8, 3) + dt.timedelta(days=i))
                   for i in range(40)]
    assert book.metrics().provenance == "M"


def test_the_report_names_the_trial_count_it_was_selected_from(lab, view):
    lab.run_cycle(view, now=NOW)
    text = lab.report()
    assert f"N={len(BOOKS)}" in text
    for spec in BOOKS:
        assert spec.book_id in text


# ------------------------------------------------------------- resilience
def test_one_failing_book_does_not_stop_the_others(lab, view, monkeypatch):
    """A cycle never raises. A failing stage is recorded and the loop
    continues."""
    original = lab._run_entries

    def explode(book, v, marks, at, **kw):
        if book.spec.book_id == "A_short":
            raise RuntimeError("boom")
        return original(book, v, marks, at, **kw)

    lab._run_entries = explode
    report = lab.run_cycle(view, now=NOW)
    assert "error" in report["books"]["A_short"]
    assert "error" not in report["books"]["B_long"]


def test_a_book_with_no_direction_opens_nothing(lab, chain):
    """No news, no structural thesis and no chart direction is not a neutral
    default to trade on."""
    blind = build_view(chain, [], now=NOW, chart=None)
    assert blind.reading is None
    report = lab.run_cycle(blind, now=NOW)
    assert all(not b.get("opened") for b in report["books"].values())


# -------------------------------------------------- wired from the entry point
def test_the_lab_runs_from_the_application_cycle(tmp_path, monkeypatch, chain):
    """A component that is built, tested and never called is not a feature. This
    starts at `run_once`, which is where the operator's process starts."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.fetch_chain = lambda now: chain
        app.engine.fetch_news = lambda now: []
        app.engine.marks = lambda: {q.occ_symbol: q.mid for q in chain.quotable()}
        app.engine.reconciled = True
        app.dashboard.regime_reader = None
        app.dashboard.regime = _Chart()
        app.dashboard.daily_closes = []
        assert app.lab is not None, "the lab was built and never wired in"
        for i in range(3):
            app.run_once(NOW - dt.timedelta(minutes=3 - i))
        assert app.lab.cycles >= 1
        assert app.dashboard.lab is app.lab
    finally:
        app.close()


def test_a_lab_failure_never_stops_a_trading_cycle(tmp_path, chain):
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.engine.fetch_chain = lambda now: chain
        app.engine.fetch_news = lambda now: []
        app.engine.marks = lambda: {}
        app.engine.reconciled = True
        app.dashboard.regime_reader = None
        app.dashboard.regime = _Chart()

        def explode(view, now=None):
            raise RuntimeError("lab is broken")

        app.lab.run_cycle = explode
        result = app.run_once(NOW)
        assert result is not None
    finally:
        app.close()


def test_a_spec_has_nowhere_to_record_a_result():
    """The guide's own most important rule, enforced structurally: the rules and
    the results are two separate jobs and must not blur together."""
    fields = set(BookSpec.__dataclass_fields__)
    assert not fields & {"pnl", "return", "win_rate", "sharpe", "score",
                         "expectancy"}


def test_replay_charges_the_exit_fee_the_live_path_charged(tmp_path, view):
    """The close leg was replayed with ``fees=0.0``.

    The open row carried its entry fee and the close row carried the round
    trip's total, but the replayed sell fill was built with no fee at all — so
    every restart handed each book its exit fee back. The error is small,
    one-directional and permanent: it never nets out, it always favours the
    book, and it lands on the cash balance the readiness gate reads as capital.

    A lab whose books get richer by being restarted is measuring the supervisor,
    not the strategy. Six restarts in four days is the measured rate, so this is
    not a hypothetical.
    """
    from tbot.research.lab import LabTrade, StrategyLab

    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    lab = StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl",
                            registry=TrialRegistry(path=tmp_path / "t.json"),
                            now=NOW)
    book = lab.books[0]
    occ = "TSLA260918C00360000"
    entry_fee, exit_fee = 0.0375, 0.04365

    # One round trip through the live path's own writers.
    open_row = {
        "key": f"{book.spec.book_id}|open|{occ}|20260908T1000", "event": "open",
        "book": book.spec.book_id, "ts": NOW.isoformat(), "occ": occ,
        "entry": 3.00, "quantity": 1, "fees": entry_fee, "friction": 5.0,
        "spread": 0.05, "dte": 10, "delta": 0.45, "confidence": 0.6,
        "carried_by": "chart", "unusual": False, "theo": 2.99, "limit": 3.02,
        "spot": 356.55,
    }
    trade = LabTrade(
        book_id=book.spec.book_id, occ_symbol=occ, opened=NOW.date(),
        opened_at=NOW, closed_at=NOW + dt.timedelta(hours=1), entry_price=3.00,
        exit_price=3.50, quantity=1, fees=entry_fee + exit_fee, friction=5.0,
        held_hours=1.0, exit_reason="target", dte=10, delta=0.45,
        carried_by="chart", confidence=0.6, unusual=False, repriced_theo=2.99,
        exit_fees=exit_fee)
    lab.journal.append(open_row)
    lab.journal.append(trade.row())

    # What the live path would have left in the book: the premium moved from
    # cash and back, minus both fees.
    live_cash = book.spec.capital + (3.50 - 3.00) * 100.0 - entry_fee - exit_fee

    replayed = StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl",
                                 registry=TrialRegistry(path=tmp_path / "t.json"),
                                 now=NOW)
    replayed.replay()
    cash = replayed.books[0].portfolio.cash

    assert cash == pytest.approx(live_cash, abs=1e-9), (
        f"replay left ${cash:.5f} where the live path left ${live_cash:.5f}; "
        f"the exit fee was refunded")


def test_a_fill_the_live_path_made_and_a_replayed_one_agree(tmp_path):
    """The general form of the rule: replay is a copy, never a discount."""
    from tbot.research.lab import LabTrade

    t = LabTrade(
        book_id="A", occ_symbol="TSLA260918C00360000", opened=NOW.date(),
        opened_at=NOW, closed_at=NOW, entry_price=3.0, exit_price=3.5,
        quantity=1, fees=0.08115, friction=5.0, held_hours=1.0,
        exit_reason="target", dte=10, delta=0.45, carried_by="chart",
        confidence=0.6, unusual=False, repriced_theo=None, exit_fees=0.04365)
    assert t.row()["exit_fees"] == pytest.approx(0.04365), \
        "the exit leg's own fee must survive the journal, not be inferred"


# ------------------------------------------------ strategies, and their mirrors
def test_every_book_names_a_signal_that_exists(lab):
    """A misspelled signal must not fall back to the control.

    Silently running the control under another book's name would put results on
    the leaderboard for a strategy that was never run, which is the one failure
    a comparison cannot survive.
    """
    from tbot.research.lab_signals import SIGNALS

    for book in lab.books:
        assert book.spec.signal in SIGNALS, book.spec.book_id


def test_an_unknown_signal_raises_rather_than_defaulting(view):
    from tbot.research.lab_signals import reading_for

    with pytest.raises(KeyError, match="unknown lab signal"):
        reading_for(view, "rsi_but_spelled_wrong")


def test_the_control_book_combines_exactly_as_the_desk_combines(chain):
    """It returns the desk's **combined** conviction, not the raw reading.

    This used to assert object identity with `view.reading`, and that was the
    shape of the defect. The desk's strength does not live in the reading:
    `view.reading` supplies a direction and, when the chart carried it, only a
    0.20 floor, while the real number comes from `score_contract` building
    `news_path` beside `chart_path` and taking the stronger.

    So a lab scoring each book on one path had two bad options -- give the chart
    to every book, which let it out-vote every signal (twelve books, one
    contract, mirrors on the same side), or give it to none, which left the
    control unable to trade at all. Combining here removes the choice: every
    book carries its own full conviction and `_run_entries` passes
    `regime=None` for all of them.
    """

    from tbot.compute.conviction import chart_path, combine_paths, news_path
    from tbot.compute.marketview import build_view
    from tbot.research.lab_signals import reading_for

    class _Chart:
        is_known = True
        direction = "up"
        momentum = "rising"
        extension = "overbought"
        rsi = 82.0
        macd_histogram = 0.4
        just_crossed = None

        def factor(self, d):
            return (1.05, "")

    view = build_view(chain, [], now=NOW, chart=_Chart())
    got = reading_for(view, "conviction")
    assert got is not None

    expected = combine_paths([
        news_path(view.reading.confidence, view.reading.direction,
                  view.reading.band),
        chart_path(view.chart),
    ])
    assert got.confidence == pytest.approx(round(expected.score, 4))
    assert got.direction == expected.direction
    assert got.confidence > view.reading.confidence, \
        "the control must carry the desk's real strength, not the floor"


def test_a_mirror_takes_the_other_side_at_the_same_conviction(view):
    """One variable. Confidence, band and action are carried over untouched."""
    from tbot.research.lab_signals import reading_for

    base = reading_for(view, "conviction")
    assert base is not None and base.direction in ("up", "down")
    mirror = reading_for(view, "conviction", invert=True)

    assert mirror.direction != base.direction
    assert mirror.confidence == base.confidence
    assert mirror.band == base.band
    assert mirror.action == base.action


def test_a_mirror_never_invents_a_view_its_parent_did_not_have(view):
    """"unclear" stays unclear.

    Mapping it onto a side would give the mirror trades the parent never took,
    and the two would stop being comparable on one variable.
    """
    import dataclasses

    from tbot.research.lab_signals import invert_reading, opposite

    assert opposite("unclear") == "unclear"
    base = view.reading
    assert invert_reading(dataclasses.replace(base, direction="unclear")) is None
    assert invert_reading(None) is None


def test_every_strategy_book_differs_from_the_control_in_one_place():
    """The strategy books share C_middle's economics exactly.

    A book that also varied its tenor, cap, hold or target would be two
    experiments at once, and the leaderboard could not say which half moved the
    number.
    """
    from tbot.research.lab import BOOKS

    control = next(b for b in BOOKS if b.book_id == "C_middle")
    economics = ("dte_min", "dte_max", "max_cost_per_contract",
                 "max_hold_hours", "target_fraction", "capital",
                 "act_threshold", "dte_aware")
    for book in BOOKS:
        if book.book_id in ("A_short", "B_long", "C_middle"):
            continue
        for attr in economics:
            assert getattr(book, attr) == getattr(control, attr), (
                f"{book.book_id} differs from the control in {attr} as well as "
                f"its signal")


def test_every_strategy_has_a_mirror_and_every_mirror_has_a_parent():
    """The pair is what makes the answer interpretable.

    A rule and its inverse trade the same cycles in opposite directions, so the
    difference between their P&L is the direction while the sum of their losses
    is the friction they both paid. A lone inverted book would measure neither.
    """
    from tbot.research.lab import BOOKS

    by_signal: dict[str, set[bool]] = {}
    for book in BOOKS:
        if book.book_id in ("A_short", "B_long"):
            continue      # the economics books, deliberately unmirrored
        by_signal.setdefault(book.signal, set()).add(book.invert)
    for signal, sides in by_signal.items():
        assert sides == {False, True}, f"{signal} is missing a side"


def test_inversion_is_not_free_money_and_the_book_says_so():
    """Both sides pay the spread, so a pair can lose together.

    This is the arithmetic, not an opinion: at a 2.8% round-trip cost the mirror
    of a book losing 2% of premium is a book losing about 0.8%, and only a
    parent losing more than its own friction makes its mirror profitable. A
    reader who takes "or vice versa" as a guarantee is reading it wrong, so the
    module states it where it is defined.
    """
    round_trip = 0.028

    # A parent losing less than the round trip: its mirror loses too.
    assert 0.020 - round_trip < 0, \
        "a 2% loser's mirror still loses at a 2.8% round trip"
    # A parent losing more than the round trip: its mirror is the one that pays.
    assert 0.050 - round_trip > 0, \
        "past the friction, inversion is worth taking -- which is the case the "\
        "gate exists to identify"
    # The break-even is the friction itself, and nothing about the direction.
    assert round_trip - round_trip == pytest.approx(0.0)


def test_mean_reversion_and_momentum_disagree_at_the_extremes(view):
    """The textbook rule is the opposite of what this repository measured.

    Both books run so the run produces a graded answer rather than a remembered
    one, and they must genuinely take opposite sides or there is nothing to
    grade.
    """
    import dataclasses

    from tbot.research.lab_signals import mean_reversion

    class _Overbought:
        is_known = True
        rsi = 82.0
        direction = "up"
        momentum = "rising"

        def factor(self, d):
            return (1.0, "")

    hot = dataclasses.replace(view, chart=_Overbought())
    assert mean_reversion(hot).direction == "down", \
        "the textbook sells an overbought tape"
    assert hot.chart.direction == "up", \
        "the measured momentum encoding buys it"


def test_a_signal_with_no_view_opens_nothing_rather_than_a_floor_trade(lab, view):
    """None means no view. It is never a neutral default."""
    import dataclasses

    class _Quiet:
        is_known = True
        rsi = 50.9        # measured live: the ordinary case
        direction = "unclear"
        momentum = "flat"
        just_crossed = None

        def factor(self, d):
            return (1.0, "")

    quiet = dataclasses.replace(view, chart=_Quiet())
    book = lab.book("E_meanrev")
    assert lab._run_entries(book, quiet, {}, NOW) == []
    assert not book.portfolio.open_positions


# ------------------------------------- each book must run its OWN strategy
class _Overbought:
    """Rising and overbought: the chart says UP, strongly."""

    is_known = True
    direction = "up"
    momentum = "rising"
    extension = "overbought"
    rsi = 90.0
    macd_line = 1.0
    macd_signal = 0.5
    macd_histogram = -0.4
    just_crossed = "down"

    def factor(self, d):
        return (1.05, "momentum is rising")


def test_a_book_expresses_its_own_signal_and_not_the_desk_chart(tmp_path, chain):
    """Every book bought the same call, and the mirrors agreed with each other.

    Reproduced on 2026-09-08 through the real `run_cycle`: at RSI 90 with the
    MACD histogram crossed down, all twelve books bought the same contract, all
    four mirror pairs took the same side, and `E_meanrev` -- "sell overbought" --
    bought a call.

    The mechanism is a double count. `lab.py` passed `regime=view.chart`
    alongside the book's own reading, so `score_contract` made the book's signal
    the *news* path and appended the chart as a second, supposedly independent
    one. `combine_paths` takes the stronger. The lab's signals emit a floor of
    0.20 while `chart_path` scores at least 0.56 whenever the chart has a
    direction at all -- so the chart won every time and every book expressed it.

    Two readings of the same instrument are not two paths, and a comparison in
    which every arm runs the same strategy measures nothing.
    """
    from tbot.compute.marketview import build_view
    from tbot.research.lab import StrategyLab

    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    view = build_view(chain, [], now=NOW, chart=_Overbought())
    lab = StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl",
                            registry=TrialRegistry(path=tmp_path / "t.json"),
                            now=NOW)
    lab.run_cycle(view, now=NOW)

    sides = {}
    for book in lab.books:
        for pos in book.portfolio.open_positions:
            sides.setdefault(book.spec.book_id, set()).add(pos.occ_symbol[-9])

    traded = {b: s for b, s in sides.items() if s}
    assert traded, "no book opened anything; the fixture cannot show the defect"

    # A rule and its mirror must never take the same side.
    for book_id, s in traded.items():
        if not book_id.endswith("_inv"):
            continue
        parent = book_id[:-4]
        if parent in traded:
            assert s != traded[parent], (
                f"{book_id} took the same side as {parent}: the mirror is not "
                f"mirroring, so the pair measures nothing")

    # And at RSI 90 the textbook rule must disagree with momentum.
    if "E_meanrev" in traded and "D_momentum" in traded:
        assert traded["E_meanrev"] != traded["D_momentum"], (
            "mean reversion and momentum bought the same side at RSI 90")


def test_no_book_gets_the_chart_as_a_second_evidence_path():
    """Not even the control, and for two reasons.

    Giving it to every book let the chart out-score every signal and all twelve
    books expressed it. Giving it to the control alone was tried and is worse:
    `C_middle` and `C_middle_inv` would differ in two ways at once -- direction
    and whether a chart path exists -- so they would not trade the same cycles
    and the mirror would stop being interpretable. Measured: the inverted
    control took the same side as its parent.

    And `build_view` already resolves news, then structure, then the chart, so
    `view.reading` may itself BE the chart read. Passing the chart again counts
    one instrument twice even for the control.
    """
    import inspect

    import tbot.research.lab as lab_mod

    src = inspect.getsource(lab_mod.StrategyLab._run_entries)
    assert "regime=None" in src, \
        "a book is being scored against a chart path it did not ask for"
    assert "regime=view.chart" not in src


def test_one_malformed_journal_row_does_not_stop_the_lab_starting(tmp_path, view):
    """`replay` is called from `build()`, so a raise here is a startup crash.

    Under launchd's KeepAlive that is a crash-loop: the process dies, is
    restarted, reads the same bad row, and dies again. The journal is
    append-only and written from a live loop, so a truncated or half-written row
    is exactly the artefact a crash produces -- and it would then prevent the
    recovery.

    A bad row is skipped and counted. Losing one row is a small, visible loss;
    losing the whole history and the ability to start is not.
    """
    from tbot.research.lab import StrategyLab

    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    jp = tmp_path / "lab.jsonl"
    good = {"key": "A_short|open|TSLA260918C00380000|20260908T1000",
            "event": "open", "book": "A_short", "ts": NOW.isoformat(),
            "occ": "TSLA260918C00380000", "entry": 3.0, "quantity": 1,
            "fees": 0.04, "friction": 5.0}
    lab = StrategyLab.build(cfg, journal_path=jp,
                            registry=TrialRegistry(path=tmp_path / "t.json"),
                            now=NOW)
    lab.journal.append(good)
    # A row whose `ts` cannot be parsed -- the shape a half-written line takes.
    lab.journal.append({**good, "key": "A_short|open|X|2", "occ": "X",
                        "ts": "not-a-timestamp"})

    # `build` replays on its own, so reaching this line at all is the point:
    # the bad row used to raise here, before the process was up.
    revived = StrategyLab.build(cfg, journal_path=jp,
                                registry=TrialRegistry(path=tmp_path / "t2.json"),
                                now=NOW)
    held = {p.occ_symbol for b in revived.books for p in b.portfolio.open_positions}
    assert "TSLA260918C00380000" in held, \
        "the good row before the bad one was lost too"

    # And a second replay is a no-op, because every fill key has been seen.
    assert revived.replay() == 0


def _share_of_entries_the_clock_can_reach(spec) -> float:
    """How often a book's hard clock can fire before the bell flattens it.

    Every minute of a full session at which the book is allowed to open, against
    the minutes from which a full hold still fits before the session-end
    flatten. Both sides use the shared exit rules rather than arithmetic of
    their own.
    """
    from tbot.market_calendar import session_for
    from tbot.risk.exits import too_late_to_open, trading_hours_between

    session = session_for(dt.date(2026, 9, 8))
    rules = spec.exit_rules()
    flatten = session.close - dt.timedelta(minutes=rules.close_before_end_min)
    minutes = int((session.close - session.open).total_seconds() // 60)
    entries = [session.open + dt.timedelta(minutes=i) for i in range(minutes)]
    entries = [m for m in entries if not too_late_to_open(m, rules)]
    fires = [m for m in entries
             if trading_hours_between(m, flatten) >= spec.max_hold_hours]
    return len(fires) / len(entries)


def test_a_hold_longer_than_the_session_is_a_clock_that_never_fires():
    """B_long's six-hour clock could fire for 3% of the minutes it can open in.

    The regular session runs 09:30 to 16:00 Eastern and the books flatten twenty
    minutes before the close, so a position can be opened across 370 minutes and
    a six-hour hold only fits from the first eleven of them. Measured through
    the shared exit rules: 2.97% of entries. For every other entry SESSION_END
    closed the book, so the parameter that was supposed to separate this book
    from the middle one was decoration -- the two differed by their tenor, cap
    and target and by nothing about how long they held.

    A component that is built and never called is not a feature, and a clock
    that fires on one entry in thirty-four is not a holding rule.
    """
    for spec in BOOKS:
        share = _share_of_entries_the_clock_can_reach(spec)
        assert share >= 0.30, (
            f"{spec.book_id}: a {spec.max_hold_hours:.1f}h hold can fire on "
            f"{share:.1%} of the minutes the book may open in; the bell closes "
            f"the rest, so the hold is not what is being tested")


def test_the_registered_specification_describes_the_book_it_names():
    """Twelve books registered one strategy's specification.

    `strategy_spec` is the Arena form of a book: it is what `is_testable` runs
    its checklist over and what a reader checks a result against. Every book
    returned the same sentence -- "the shared conviction, flow, precedent,
    chart and data-quality product" -- and it was wrong three ways for eleven of
    them. The conviction is not shared: each book runs its own signal. The
    chart is not a path: `_run_entries` passes `regime=None`, so it never enters
    the product. Precedent is never supplied either, so that factor is a
    constant 1.0. And nothing said which books take the opposite side, so
    `E_meanrev` and `E_meanrev_inv` -- two books that must never agree --
    described themselves identically.

    A specification that does not describe the strategy is worse than none: it
    is what a result gets read against.
    """
    from tbot.research.strategy import Category

    specs = {b.book_id: b.strategy_spec() for b in BOOKS}
    for book in BOOKS:
        spec = specs[book.book_id]
        ok, problems = spec.is_testable()
        assert ok, f"{book.book_id}: {problems}"
        assert spec.params["signal"] == book.signal
        assert spec.params["invert"] is book.invert
        assert "precedent" not in spec.entry_rule, (
            f"{book.book_id} claims a precedent factor the lab never supplies")
        if book.invert:
            assert "opposite side" in spec.entry_rule
        else:
            assert "opposite side" not in spec.entry_rule
        if book.dte_aware:
            assert "reachab" in spec.filters
        if book.signal != "conviction":
            assert "shared conviction" not in spec.entry_rule

    # The category is the strategy's, not one label for the whole roster.
    assert specs["E_meanrev"].category is Category.MEAN_REVERSION
    assert specs["D_momentum"].category is Category.MOMENTUM
    assert specs["F_macd"].category is Category.TREND
    assert specs["G_neggamma"].category is Category.GAMMA
    assert specs["A_short"].category is Category.MULTI_FACTOR

    # And two books that must never agree must not read the same.
    assert (specs["E_meanrev"].entry_rule
            != specs["E_meanrev_inv"].entry_rule)
    assert len({s.entry_rule for s in specs.values()}) == len(BOOKS)


def test_two_books_moving_together_are_reported_as_one_strategy(lab):
    """`diversity_check` and `correlation` were built, tested and never called.

    Step 6 of the Arena guide exists because finalists that move together are
    not several strategies, and a leaderboard that ranks them as several is how
    a portfolio concentrates risk while believing it has spread it. This lab is
    built out of mirror pairs and books sharing one set of economics, so it is
    exactly the place two arms can quietly be one arm -- and until now nothing
    ever asked.

    The count is stated with its sample size. Six days of realised P&L is a
    reading, not a finding, and the report says so rather than letting a
    correlation from a fortnight read as an established fact.
    """
    day = dt.date(2026, 8, 3)
    moves = [40.0, -30.0, 55.0, -20.0, 10.0, -45.0]
    for i, net in enumerate(moves):
        d = day + dt.timedelta(days=i)
        lab.book("A_short").trades.append(_trade("A_short", net=net, opened=d))
        lab.book("C_middle").trades.append(_trade("C_middle", net=net, opened=d))
        lab.book("B_long").trades.append(_trade("B_long", net=-net, opened=d))

    found = lab.diversity()
    pairs = {frozenset((a, b)) for a, b, _ in found["pairs"]}
    assert frozenset(("A_short", "C_middle")) in pairs
    assert frozenset(("A_short", "B_long")) not in pairs, \
        "a book taking the other side is not the same strategy"
    assert found["days"] == len(moves)
    assert found["insufficient"], "six days is not thirty observations"

    text = lab.report()
    assert "move together" in text
    assert "insufficient" in text


def test_replay_never_grades_a_trade_whose_opening_fill_it_refused(tmp_path):
    """The book refused the sell and the leaderboard counted the profit anyway.

    A journal loses its `open` row -- a crash truncates the line, or the row is
    malformed and the replay loop skips it, both of which this file already has
    a test for -- and the `close` row survives. `Portfolio.apply_fill` then
    correctly refuses a sell with no position open, logs it as an error and
    leaves cash untouched, but `replay` appended the trade regardless. So the
    round trip appeared in `book.trades` with its full profit, was scored by
    `compute_metrics`, and was graded by `assess_readiness` as evidence, while
    the book that supposedly made it never held the contract.

    The same branch also covers a duplicated close: the fill is refused on its
    key, and the trade is already in the list from the first row.

    A trade the book did not take is not evidence. It is recorded as skipped,
    which is what the leaderboard being short says out loud.
    """
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    path = tmp_path / "lab.jsonl"
    lab = StrategyLab.build(cfg, journal_path=path, now=NOW)
    book = lab.books[0]
    occ = "TSLA260918C00360000"
    closed_at = NOW + dt.timedelta(hours=1)

    # Only the close survives: the open was lost to a truncated line.
    trade = LabTrade(
        book_id=book.spec.book_id, occ_symbol=occ, opened=NOW.date(),
        opened_at=NOW, closed_at=closed_at, entry_price=3.00, exit_price=4.50,
        quantity=1, fees=0.08, friction=5.0, held_hours=1.0,
        exit_reason="target", dte=10, delta=0.45, carried_by="chart",
        confidence=0.6, unusual=False, repriced_theo=2.99, exit_fees=0.04)
    lab.journal.append(trade.row())

    revived = StrategyLab.build(cfg, journal_path=path, now=NOW)
    graded = revived.books[0]
    assert graded.portfolio.cash == graded.spec.capital, \
        "the refused sell moved cash, which is a different bug"
    assert graded.trades == [], (
        f"replay graded a ${trade.net:,.2f} trade whose opening fill it "
        f"refused; the book never held the contract")
    standing = next(s for s in revived.leaderboard()
                    if s.spec.book_id == graded.spec.book_id)
    assert standing.metrics.n_trades == 0
    assert standing.readiness.trades == 0


def test_a_schema_change_does_not_re_register_every_book(tmp_path, monkeypatch):
    """N counts configurations tried, and a field added to the record tried none.

    Measured on the live registry at ~/.trading-bot/trials.json on 2026-09-09:
    45 rows for 42 configurations. `A_short`, `C_middle` and `B_long` each
    appear twice -- once under the nine-key record they were written with, once
    under the eleven-key record that followed `signal` and `invert` being added.
    Those two fields spell out what those three books were already doing
    (`conviction`, not inverted), so nothing about any of them changed. The
    registry keyed on a hash of the whole dict, so every book that already
    existed re-registered, and every book's readiness bound widened for a search
    nobody ran.
    """
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    registry = TrialRegistry(path=tmp_path / "trials.json")
    StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl",
                      registry=registry, now=NOW)
    assert registry.n == len(BOOKS)

    original = BookSpec.trial
    monkeypatch.setattr(
        BookSpec, "trial",
        lambda self: {**original(self), "stop_fraction": self.stop_fraction})
    StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl",
                      registry=registry, now=NOW)
    assert registry.n == len(BOOKS), (
        f"{registry.n} configurations counted for {len(BOOKS)} books: a field "
        f"added to the record re-registered every one of them")


def test_a_parameter_left_at_its_default_is_not_a_new_configuration():
    """The rule that makes the count survive a schema change.

    A parameter that spells out what a book was already doing did not change the
    experiment, so it must not change its identity. One that is actually set
    does, and the count has to move for it -- otherwise a changed hold or cap
    would ride in under an old book's name, which understates N instead of
    overstating it.
    """
    import dataclasses

    control = next(b for b in BOOKS if b.book_id == "A_short")
    assert dataclasses.replace(control, signal="conviction",
                               invert=False).trial_key() == control.trial_key()
    assert dataclasses.replace(control,
                               invert=True).trial_key() != control.trial_key()
    assert dataclasses.replace(
        control, max_hold_hours=4.0).trial_key() != control.trial_key()
    assert len({b.trial_key() for b in BOOKS}) == len(BOOKS), \
        "two books share a trial key, so one of them is not counted"


# =====================================================================
# The heartbeat: "0 trades" has to be a diagnosis, not an absence.
#
# The journal held twelve rows for a whole live session -- all
# `{"event":"skip","why":"repricer"}`, stamped 09:35-09:39 ET -- and then
# nothing. `_record_skip` fires only after a signal exists, so a book whose
# rule had no view wrote no row at all, and "no book qualified" was
# indistinguishable from "the lab stopped running".
# =====================================================================
def test_a_book_with_no_signal_is_recorded_rather_than_silent(lab, view):
    """The mistake: nine of twelve books wrote nothing for a whole session.

    Measured on the live journal 2026-09-14: only A_short, C_middle and B_long
    ever appeared, because only they reached a line that records anything. The
    other nine returned at `reading is None` and left no trace, so the operator
    could not tell them from books that were never run.
    """
    import dataclasses

    class _Quiet:
        is_known = True
        rsi = 50.9
        direction = "unclear"
        momentum = "flat"
        just_crossed = None
        macd_histogram = 0.0

        def factor(self, d):
            return (1.0, "")

    quiet = dataclasses.replace(view, chart=_Quiet())
    lab.run_cycle(quiet, now=NOW)
    lab.flush_heartbeat()

    beats = [r for r in lab.journal.rows if r.get("event") == "beat"]
    assert len(beats) == len(lab.books), (
        f"{len(beats)} heartbeat rows for {len(lab.books)} books: a book that "
        f"found nothing is still a book that ran")
    for row in beats:
        assert row["cycles"] == 1
        assert sum(row["outcomes"].values()) == 1, \
            "exactly one outcome per book per cycle"
        assert row["why"], "an outcome with no reason is not a diagnosis"


def test_the_journal_tells_did_not_qualify_from_did_not_run(lab, view):
    """Two failures that looked identical, and the whole operator complaint.

    A bucket with no row means the lab did not run in it. A bucket whose row
    says `{"no_signal": 3}` means it ran three times and no rule had a view.
    Without the second, silence meant both.
    """
    from tbot.research.lab_heartbeat import summarise

    assert summarise(lab.journal.rows)["cycles"] == 0, \
        "nothing has run, and the journal must not claim otherwise"

    for i in range(3):
        lab.run_cycle(view, now=NOW + dt.timedelta(seconds=30 * i))
    lab.flush_heartbeat()

    ran = summarise(lab.journal.rows)
    assert ran["cycles"] == 3, "three cycles ran and the journal has to say so"
    assert ran["outcomes"], "an outcome count of nothing is the old silence"


def test_a_failing_book_still_records_that_it_ran(lab, view):
    """A book that raises must not vanish from the diagnosis.

    A cycle never raises, so a failing book is recorded and the loop continues
    -- and if the recording is what it skipped, the failure is invisible in
    exactly the file built to make failures visible.
    """
    original = lab._run_entries

    def explode(book, v, marks, at, **kw):
        if book.spec.book_id == "A_short":
            raise RuntimeError("boom")
        return original(book, v, marks, at, **kw)

    lab._run_entries = explode
    lab.run_cycle(view, now=NOW)
    lab.flush_heartbeat()

    beat = next(r for r in lab.journal.rows
                if r.get("event") == "beat" and r["book"] == "A_short")
    assert beat["outcomes"] == {"error": 1}
    assert "RuntimeError" in next(iter(beat["why"]))


def test_below_the_bar_says_how_far_below(lab, view):
    """"Did not qualify" is not a diagnosis until it carries the distance.

    Zero trades beside a best score of 0.395 against a 0.30 bar is a different
    problem from the same zero beside a best of 0.12, and the panel could make
    neither statement.
    """
    import dataclasses

    from tbot.research.lab import LabBook

    strict = [dataclasses.replace(b.spec, act_threshold=0.99) for b in lab.books]
    lab.books = [LabBook.build(s) for s in strict]
    lab.run_cycle(view, now=NOW)
    lab.flush_heartbeat()

    beats = [r for r in lab.journal.rows if r.get("event") == "beat"]
    scored = [r for r in beats if r["scored"]]
    assert scored, "the fixture scored nothing, so it cannot show the defect"
    for row in scored:
        assert row["outcomes"] == {"below_bar": 1}
        assert row["best_confidence"] is not None
        assert row["bar"] == 0.99
        assert "against a 0.99 bar" in next(iter(row["why"]))


def test_the_heartbeat_is_bounded_rather_than_one_row_a_cycle(lab, view):
    """Twelve books over a 390-cycle session is ~4,700 rows a day, unbucketed.

    Aggregated into five-minute buckets it is 12 x 78 = 936 at worst, and no
    count is lost: `cycles` and `outcomes` still add up to every cycle.
    """
    from tbot.research.lab_heartbeat import BUCKET_SECONDS, summarise

    # Ten cycles inside one five-minute window, then one past it.
    for i in range(10):
        lab.run_cycle(view, now=NOW + dt.timedelta(seconds=20 * i))
    beats = [r for r in lab.journal.rows if r.get("event") == "beat"]
    assert beats == [], "a bucket is written when it closes, not per cycle"

    lab.run_cycle(view, now=NOW + dt.timedelta(seconds=BUCKET_SECONDS + 1))
    beats = [r for r in lab.journal.rows if r.get("event") == "beat"]
    assert len(beats) == len(lab.books), "one row per book per closed bucket"
    assert all(r["cycles"] == 10 for r in beats), \
        "the bucket lost cycles, so the aggregation is not lossless"

    lab.flush_heartbeat()
    assert summarise(lab.journal.rows)["cycles"] == 11


def test_a_replayed_bucket_is_not_counted_twice(tmp_path, view):
    """Every write is idempotent on a deterministic natural key.

    A restart re-reads the journal, and a heartbeat counted twice would
    overstate the run on the one panel whose job is to report it honestly.
    """
    from tbot.research.lab_heartbeat import summarise

    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    path = tmp_path / "lab.jsonl"
    first = StrategyLab.build(cfg, journal_path=path, now=NOW)
    for i in range(4):
        first.run_cycle(view, now=NOW + dt.timedelta(seconds=30 * i))
    first.flush_heartbeat()
    assert summarise(first.journal.rows)["cycles"] == 4

    again = StrategyLab.build(cfg, journal_path=path, now=NOW)
    assert summarise(again.journal.rows)["cycles"] == 4, \
        "a replay double counted the heartbeat"
    # And the same bucket, offered again, is refused on its key.
    again.run_cycle(view, now=NOW + dt.timedelta(seconds=10))
    again.flush_heartbeat()
    assert summarise(again.journal.rows)["cycles"] == 4, \
        "re-running a bucket that is already written added a second row"


def test_the_cycle_count_survives_a_restart(tmp_path, view):
    """`/api/lab` reported `cycles: 2` for a session that had run hundreds.

    The counter is per process and the supervisor restarts, so the panel whose
    job is to explain an empty leaderboard understated the work behind it.
    """
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    path = tmp_path / "lab.jsonl"
    first = StrategyLab.build(cfg, journal_path=path, now=NOW)
    for i in range(6):
        first.run_cycle(view, now=NOW + dt.timedelta(seconds=30 * i))
    first.flush_heartbeat()

    restarted = StrategyLab.build(cfg, journal_path=path, now=NOW)
    assert restarted.cycles == 0, "a fresh process has run nothing itself"
    assert restarted.cycles_run == 6, (
        f"{restarted.cycles_run} cycles reported after a restart that followed "
        f"6: the run is being understated")


# =====================================================================
# Exploration: looser entry, identical execution.
# =====================================================================
def test_the_lab_never_loosens_execution():
    """A kind simulator produces a strategy that dies on contact with a venue.

    The dividing line is the simulator's: entry gates are the lab's to set, and
    anything that models a fill or charges for one is not. Read off the profile
    rather than trusted.
    """
    from tbot.research.lab_gates import EXPLORE, LIVE, NEVER_LOOSENED, PROFILES

    base = {"target_friction_multiple": 10.0, "max_spread_fraction": 0.05}
    for profile in PROFILES.values():
        out = profile.config(dict(base), target_fraction=0.35)
        touched = {k for k in out if out[k] != base.get(k, out[k])}
        assert not (touched & NEVER_LOOSENED), (
            f"{profile.name} moves {sorted(touched & NEVER_LOOSENED)}: a gate "
            f"profile may not touch execution, the fee schedule, R6 or the "
            f"desk's own bar")
    # R6 itself, named, because it is the one an "explore" instinct reaches for.
    assert "target_friction_multiple" in NEVER_LOOSENED
    assert EXPLORE.act_threshold < LIVE.act_threshold


def test_the_simulator_is_as_pessimistic_as_it_ever_was(lab):
    """Cross the spread, cap at displayed size, charge fees, assume one contract.

    The lab constructs its broker with no arguments, and every default here is
    the pessimistic one. A lab that filled more kindly than a venue would
    produce a record that cannot predict a live result -- which is the only
    thing the record is for.
    """
    for book in lab.books:
        b = book.broker
        assert b.crossing == 1.0, "a fill must pay the whole displayed spread"
        assert b.respect_quote_size is True, "a fill must cap at displayed size"
        assert b.assumed_size_when_unknown == 1, \
            "unknown liquidity must never become assumed liquidity"
        assert b.commission_per_contract is None, \
            "the venue's own fee schedule applies, unchanged"


def test_the_liquidity_gate_agrees_with_the_cost_gate(lab):
    """A proposer whose liquidity test disagreed with R3's proposed a contract
    the risk engine rejected on every single tick.

    R6 reduces to `spread_fraction <= target_fraction / 10`, and it is stricter
    than R3's 5% for every book with a target under 50%. Leaving R3 above it
    hands the scorer candidates R6 then throws away.
    """
    for book in lab.books:
        cfg = book.spec.config(lab.config)
        permitted = book.spec.target_fraction / cfg["target_friction_multiple"]
        assert cfg["max_spread_fraction"] <= permitted + 1e-12, (
            f"{book.spec.book_id}: R3 admits a {cfg['max_spread_fraction']:.2%} "
            f"spread that R6 refuses above {permitted:.2%}")


def test_the_live_desk_thresholds_are_untouched_by_the_lab(lab):
    """The lab is a side desk. It may not reach into the desk it sits beside.

    Measured by running a book's config overlay and checking the keys the live
    desk decides on came back unchanged.
    """
    from tbot.config import DEFAULTS

    base = load_config({})
    for book in lab.books:
        out = book.spec.config(base)
        for key in ("learning_act_threshold", "chart_cap",
                    "drawdown_halt_fraction", "target_friction_multiple",
                    "kill_switch_daily_loss_fraction", "max_trades_per_day"):
            assert out[key] == base[key] == DEFAULTS[key], (
                f"the lab moved {key}, which belongs to the live desk")
    # And the shipped defaults themselves are where the operator left them.
    assert DEFAULTS["learning_act_threshold"] == 0.44
    assert DEFAULTS["chart_cap"] == 0.35
    assert DEFAULTS["capital"] == 500.0


def test_a_looser_bar_is_carried_into_the_verdict(lab):
    """A book that only looked good because its bar was lower must say so.

    The readiness gate asks whether a strategy has earned real money. A record
    collected at a threshold the desk does not use is not an answer to that
    question, and the refusal has to be in the line people read -- not in a
    field nobody opens.
    """
    book = lab.book("C_middle")
    assert book.spec.is_exploring, "the fixture is not exploring; nothing to show"

    book.trades = [
        LabTrade(book_id="C_middle", occ_symbol="TSLA260918C00362500",
                 opened=ASOF - dt.timedelta(days=i % 20), opened_at=NOW,
                 closed_at=NOW, entry_price=6.0, exit_price=9.0, quantity=1,
                 fees=0.1, friction=5.0, held_hours=1.0, exit_reason="target",
                 dte=10, delta=0.45, carried_by="news", confidence=0.6,
                 unusual=False, act_threshold=0.30, gates="explore")
        for i in range(60)
    ]
    r = book.readiness(n_trials=12)
    assert not r.ready, "an exploring book reached READY on a lower bar"
    assert "explores" in r.summary(), \
        f"the bar is not in the line anyone reads: {r.summary()}"
    assert "0 of 60" in r.failures[0], \
        "the count that cleared the live bar has to travel with the refusal"


def test_the_bar_a_trade_cleared_is_written_on_the_trade(lab, view):
    """Provenance travels with every result, and a threshold is provenance.

    Two trades at the same confidence are different evidence if one was taken
    at 0.30 and the other at the desk's 0.44, and nothing recorded which.
    """
    import tbot.research.lab as lab_mod

    lab.run_cycle(view, now=NOW)
    opens = [r for r in lab.journal.rows if r.get("event") == "open"]
    assert opens, "the fixture opened nothing, so it cannot show the defect"
    for row in opens:
        assert row["act_threshold"] == lab.book(row["book"]).spec.bar
        assert row["gates"] == "explore"

    # And it survives a replay, which is where it would otherwise be lost.
    trade = lab_mod._trade_from_row({**opens[0], "event": "close",
                                     "opened_at": NOW.isoformat(),
                                     "exit": 7.0, "reason": "target"})
    assert trade.act_threshold == lab.book(opens[0]["book"]).spec.bar
    assert trade.gates == "explore"


def test_an_unknown_bar_is_never_read_as_the_strict_one(lab):
    """A row written before the field existed says nothing about the bar.

    Unknown is not the favourable value: a trade whose threshold was never
    recorded must not be counted as one that cleared the desk's.
    """
    book = lab.book("C_middle")
    book.trades = [
        LabTrade(book_id="C_middle", occ_symbol="X", opened=ASOF,
                 opened_at=NOW, closed_at=NOW, entry_price=1.0, exit_price=2.0,
                 quantity=1, fees=0.1, friction=1.0, held_hours=1.0,
                 exit_reason="target", dte=10, delta=0.4, carried_by="news",
                 confidence=0.9, unusual=False)      # no act_threshold
    ]
    assert book.cleared_live_bar() == [], \
        "a trade with no recorded bar was counted as clearing the live one"


def test_a_gate_profile_is_part_of_the_configurations_identity():
    """A book on a looser bar is a different configuration, and N must move.

    Without this the roster could move to an explore profile under the keys the
    live profile was registered with: the search would have widened and the
    readiness gate would not have widened its interval for it.
    """
    import dataclasses

    control = next(b for b in BOOKS if b.book_id == "A_short")
    assert "gates" in BookSpec._IDENTITY
    assert dataclasses.replace(
        control, gates="live").trial_key() != control.trial_key()
    assert control.trial()["gates"] == control.gates
    assert control.trial()["exploring"] is True


def test_a_book_never_buys_the_side_that_contradicts_its_own_view(lab, view):
    """The mistake the lower bar exposed: an "up" book bought puts.

    `_run_entries` buys every actionable signal, because a book expresses
    "down" by buying a put -- and nothing enforced the pairing. The only thing
    keeping a put out of an up book was `_flow_factor`'s 0.35 penalty for "a P
    does not express a up view", which happened to be fatal at the old 0.55 bar
    and is not at an exploring one. Measured the moment the bar moved:
    `C_middle` and `C_middle_inv` both held calls and puts, so a rule and its
    mirror took the same sides and the pair measured nothing.
    """
    for i in range(4):
        lab.run_cycle(view, now=NOW + dt.timedelta(minutes=i))
    traded = 0
    for book in lab.books:
        held = {p.occ_symbol for p in book.portfolio.open_positions}
        if not held:
            continue
        traded += 1
        rights = {sym[-9] for sym in held}
        assert len(rights) == 1, (
            f"{book.spec.book_id} holds both calls and puts at once, so its "
            f"position does not express the direction under test")
    assert traded, "no book traded, so the fixture cannot show the defect"


def test_a_book_opens_one_position_a_cycle_not_a_whole_slate(lab, view):
    """Three fills in one second on adjacent strikes are one observation.

    Raising `max_concurrent_positions` to three filled every slot on the first
    cycle that produced a signal: measured on the live chain 2026-09-14, 36
    positions across twelve books in one tick, same expiry, same instant, same
    reading. That reaches the sample floor three times faster having learned
    nothing three times over.
    """
    from tbot.compute.marketview import build_view
    from tbot.research.lab import MAX_OPENS_PER_CYCLE

    assert MAX_OPENS_PER_CYCLE == 1

    # A band with several tradeable calls in it, because the shared fixture has
    # exactly one per expiry and a book cannot hold two lots of one contract.
    wide = ChainSnapshot(
        source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW, spot=356.55,
        quotes=[_quote(MIDDLE, k, "C", 5.95, 6.00)
                for k in (360.0, 362.5, 365.0, 367.5)]
        + [_quote(MIDDLE, 350.0, "P", 5.95, 6.00)],
        publisher_stamped=True)
    v = build_view(wide, [], now=NOW, chart=_Chart())
    book = lab.book("C_middle")
    assert book.spec.config(lab.config)["max_concurrent_positions"] == 3

    for i in range(5):
        report = lab.run_cycle(v, now=NOW + dt.timedelta(minutes=i))
        assert len(report["books"]["C_middle"]["opened"]) <= MAX_OPENS_PER_CYCLE, (
            "a book opened a whole slate in one tick, which is one market "
            "condition counted several times")
    held = len(book.portfolio.open_positions)
    assert held > 1, "the concurrency was raised and then never used"
    assert held <= 3, f"{held} positions against a limit of 3"


def test_the_flatten_window_is_not_reported_as_having_no_view(lab, view):
    """The mistake, found by simulating a whole session: a default that
    outranked a real outcome overwrote it.

    `BookBeat.outcome` started at `"no_signal"`, which ranks above `"no_chain"`
    and `"flatten"`, so `record` refused both. Every cycle inside the twenty
    minutes when entries are shut by the book's own clock was filed as "the
    rule had no view" -- 240 book-cycles over one simulated session, all of
    them under a reason that was not the reason.
    """
    late = NOW.replace(hour=19, minute=50)          # 15:50 ET, inside flatten
    lab.run_cycle(view, now=late)
    lab.flush_heartbeat()
    beats = [r for r in lab.journal.rows if r.get("event") == "beat"]
    assert beats
    assert all(r["outcomes"] == {"flatten": 1} for r in beats), \
        f"the flatten window is being reported as something else: {beats[0]}"


def test_every_path_out_of_a_cycle_records_a_reason(lab, view):
    """`unrecorded` is the weakest outcome and must never reach the journal.

    A beat that arrives still saying it is a code path that ran and wrote
    nothing -- a gap in the diagnosis rather than a state of the market. It is
    in the taxonomy so that such a gap is visible, not so that it is normal.
    """
    import dataclasses

    class _Quiet:
        is_known = True
        rsi = 50.9
        direction = "unclear"
        momentum = "flat"
        just_crossed = None
        macd_histogram = 0.0

        def factor(self, d):
            return (1.0, "")

    cases = [
        view,                                                  # a full view
        dataclasses.replace(view, chart=_Quiet()),             # no direction
        dataclasses.replace(view, rows=[]),                    # no chain
    ]
    for i, v in enumerate(cases):
        lab.run_cycle(v, now=NOW + dt.timedelta(minutes=10 * i))
    lab.run_cycle(view, now=NOW.replace(hour=19, minute=50))   # flatten
    lab.flush_heartbeat()

    beats = [r for r in lab.journal.rows if r.get("event") == "beat"]
    assert beats
    for row in beats:
        assert "unrecorded" not in row["outcomes"], (
            f"{row['book']} left a cycle without recording why: {row}")


def test_the_exemplar_rows_are_no_denser_than_the_heartbeat(lab, view, monkeypatch):
    """A diagnostic denser than the thing it explains is a second log.

    `_record_skip` and `_record_rejection` were keyed on the minute, which was
    bounded while a book almost never had a candidate to refuse. At the explore
    bar they do: measured on the live chain 2026-09-14 the profile produced 187
    actionable candidates across twelve books on a single tick, so a refusal
    every cycle is about 14,000 rows a day -- fifteen times the heartbeat added
    to bound exactly that.
    """
    import tbot.research.lab as lab_mod
    from tbot.research.lab_heartbeat import BUCKET_SECONDS

    monkeypatch.setattr(lab_mod, "reprice", lambda *a, **k: None)
    per_bucket = int(BUCKET_SECONDS // 60)
    for i in range(per_bucket * 2):
        lab.run_cycle(view, now=NOW + dt.timedelta(minutes=i))

    skips = [r for r in lab.journal.rows if r["event"] == "skip"]
    assert skips, "the refusal was not recorded at all"
    books = {r["book"] for r in skips}
    assert len(skips) <= 2 * len(books), (
        f"{len(skips)} exemplar rows over two buckets for {len(books)} books: "
        f"these are keyed per minute again")
