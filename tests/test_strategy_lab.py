"""The Strategy Lab: several books, one view, one standard of proof.

Every test here is named for something that would otherwise go wrong quietly —
books drifting apart on separately-computed data, a book prevented by a capital
floor while looking disciplined, a leaderboard that ranks eight trades, a
journal that loses a restart's positions, or the lab existing and never being
called at all.
"""
import dataclasses
import datetime as dt
import json

import pytest

from tbot.compute.marketview import build_view
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.research.trials import TrialRegistry
from tbot.shadow_learning.research.lab import (
    BOOKS,
    BookSpec,
    LabTrade,
    StrategyLab,
    reachability,
)
from tbot.shadow_learning.research.lab_journal import LabJournal
from tests.legacy_friday import LEGACY_FRIDAY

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

    It carries an ``underlying_last``, and it has to. `_run_entries` prices
    against `ChainSnapshot.correction_spot` -- the stock's own live print --
    and refuses the candidate outright when there is none, because the
    alternative is pricing the book at the 900-second-old spot the book itself
    was struck at, which is an identity and the defect the repricer exists to
    end. Equal to ``spot`` here, which says the stock has not moved since the
    book was struck; that is a real state and it leaves every number in this
    file exactly as it was. The gap between the two is measured in
    `test_the_repricer_is_never_handed_the_books_own_spot`.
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
                         spot=spot, quotes=quotes, publisher_stamped=True,
                         underlying_last=spot, underlying_realtime=True)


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
    # The desk these books are graded against is the $250 contract cap, one position per cycle and
    # the fifteen-trade day the fixtures were measured on; FRIDAY-MODE (19 Oct 2026) took the paper
    # settings to $1,500 and one trade a day, and the lab's own tests are about the lab, not those
    # nine (tests/legacy_friday.py).
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)}) | LEGACY_FRIDAY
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


def _trade(book_id, *, net, opened, occ="TSLA260911C00360000",
           capability_level="L4"):
    """One closed round trip, taken while the system was healthy.

    ``capability_level`` is stated rather than left to the default, and the
    default here is not the dataclass's. A `LabTrade` that says nothing about
    the ladder is read as "not known to have been healthy" and counts toward no
    verdict -- see `LabBook.taken_while_healthy` -- so a fixture that omitted it
    would grade zero trades and every assertion about a win rate below would be
    an assertion about an empty sample.
    """
    entry = 3.00
    return LabTrade(
        book_id=book_id, occ_symbol=occ, opened=opened,
        opened_at=dt.datetime.combine(opened, dt.time(14, 0), tzinfo=dt.UTC),
        closed_at=dt.datetime.combine(opened, dt.time(15, 0), tzinfo=dt.UTC),
        entry_price=entry, exit_price=entry + net / 100.0, quantity=1,
        fees=0.0, friction=10.0, held_hours=1.0, exit_reason="target", dte=3,
        delta=0.45, carried_by="chart", confidence=0.6, unusual=True,
        repriced_theo=None, capability_level=capability_level)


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
        quotes=[_quote(SHORT, 365.0, "C", 1.97, 2.03)], publisher_stamped=True,
        underlying_last=chain.spot, underlying_realtime=True)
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
    import tbot.shadow_learning.research.lab as lab_mod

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
    from tbot.shadow_learning.research.lab import _reorder_by_reachability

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
@pytest.mark.usefixtures("offline_world")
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


@pytest.mark.usefixtures("offline_world")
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
    from tbot.shadow_learning.research.lab import LabTrade, StrategyLab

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
    from tbot.shadow_learning.research.lab import LabTrade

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
    from tbot.shadow_learning.research.lab_signals import LAB_ONLY_SIGNALS, SIGNALS

    for book in lab.books:
        assert book.spec.signal in SIGNALS or book.spec.signal in LAB_ONLY_SIGNALS, (
            book.spec.book_id)


def test_an_unknown_signal_raises_rather_than_defaulting(view):
    from tbot.shadow_learning.research.lab_signals import reading_for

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

    from tbot.compute.conviction import chart_path, combine_paths, reading_path
    from tbot.compute.marketview import build_view
    from tbot.shadow_learning.research.lab_signals import reading_for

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

    # Built the way the desk builds it (`decision.py:579`): the reading enters
    # under its OWN provenance. This used to construct `news_path`, which
    # stopped matching the desk when the desk was fixed -- so a test named for
    # equivalence was pinning the lab to a superseded desk, and it failed the
    # moment the lab was brought into line. On this fixture the reading is
    # chart-carried: the mislabel scored 0.8208 (two witnesses) against the
    # honest 0.7760 (one instrument, the stronger kept).
    expected = combine_paths([
        reading_path(view.reading.confidence, view.reading.direction,
                     view.reading.band,
                     name=getattr(view.reading, "carried_by", "news") or "news"),
        chart_path(view.chart),
    ])
    assert got.confidence == pytest.approx(round(expected.score, 4))
    assert got.direction == expected.direction
    assert got.confidence > view.reading.confidence, \
        "the control must carry the desk's real strength, not the floor"


def test_a_mirror_takes_the_other_side_at_the_same_conviction(view):
    """One variable. Confidence, band and action are carried over untouched."""
    from tbot.shadow_learning.research.lab_signals import reading_for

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

    from tbot.shadow_learning.research.lab_signals import invert_reading, opposite

    assert opposite("unclear") == "unclear"
    base = view.reading
    assert invert_reading(dataclasses.replace(base, direction="unclear")) is None
    assert invert_reading(None) is None


def test_every_strategy_book_differs_from_the_control_in_one_place():
    """The strategy books share C_middle's economics exactly.

    A book that also varied its tenor, cap, hold or target would be two
    experiments at once, and the leaderboard could not say which half moved the
    number.

    Scoped to `SIGNAL_BOOKS`, which is the family C_middle is the control for.
    The scheduled family has its own controls -- one per axis, at that axis's
    own entry time -- and
    ``test_every_scheduled_book_differs_from_its_control_in_one_place`` checks
    them against those rather than against a book they were never meant to
    resemble.
    """
    from tbot.shadow_learning.research.lab import SIGNAL_BOOKS

    control = next(b for b in SIGNAL_BOOKS if b.book_id == "C_middle")
    economics = ("dte_min", "dte_max", "max_cost_per_contract",
                 "max_hold_hours", "target_fraction", "capital",
                 "act_threshold", "dte_aware")
    for book in SIGNAL_BOOKS:
        if book.book_id in ("A_short", "B_long", "C_middle"):
            continue
        if book.book_id == "H_lowbar":
            # FREQUENCY-SCALING (6 Nov 2026): its own deliberate axis -- it
            # shares every C_middle economic value except `act_threshold`,
            # which is the one thing it exists to test. Excluded here the
            # same way A_short/B_long are excluded for the tenor axis.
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

    Scoped to `SIGNAL_BOOKS`. A scheduled book cannot be mirrored by inverting a
    reading -- it has no reading to invert, which is why ``invert`` raises on
    one -- so its pair is a second book declaring the other side at the same
    instant, and
    ``test_the_untested_side_is_paired_with_a_call_at_the_same_instant`` checks
    that instead.
    """
    from tbot.shadow_learning.research.lab import SIGNAL_BOOKS

    by_signal: dict[str, set[bool]] = {}
    for book in SIGNAL_BOOKS:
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

    from tbot.shadow_learning.research.lab_signals import mean_reversion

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


# ---------------------------------------------------------- CONSOLE-RELIABILITY (13 Nov 2026)
def test_mean_reversion_defaults_are_unchanged_for_every_existing_caller(view):
    """Confirmed safe by verification before this was built: every existing call site
    (including the test right above this one) calls `mean_reversion(view)` with no
    extra argument -- the new `rsi_low`/`rsi_high` parameters must default to exactly
    today's hard-coded 30.0/70.0, or every one of those callers silently changes
    behavior."""
    import dataclasses

    from tbot.shadow_learning.research.lab_signals import mean_reversion

    class _Overbought:
        is_known = True
        rsi = 82.0

        def factor(self, d):
            return (1.0, "")

    hot = dataclasses.replace(view, chart=_Overbought())
    assert mean_reversion(hot).direction == "down"


def test_mean_reversion_rsi_high_is_a_real_tunable_threshold(view):
    """The whole point of this feature: a nudge to `signal_desk_mean_reversion_rsi_high`
    must actually change what fires, not just exist as an inert settings row."""
    import dataclasses

    from tbot.shadow_learning.research.lab_signals import mean_reversion

    class _Overbought:
        is_known = True
        rsi = 82.0

        def factor(self, d):
            return (1.0, "")

    hot = dataclasses.replace(view, chart=_Overbought())
    assert mean_reversion(hot, rsi_high=70.0).direction == "down", \
        "sanity: the default-equivalent call still fires"
    assert mean_reversion(hot, rsi_high=85.0) is None, \
        "RSI 82 no longer clears a raised 85 threshold -- the override took effect"


def test_macd_cross_floor_is_a_real_tunable_threshold(view):
    """Mirrors the mean_reversion test above, for `macd_cross`'s own strength floor."""
    import dataclasses

    from tbot.shadow_learning.research.lab_signals import macd_cross

    class _FreshCross:
        is_known = True
        just_crossed = "up"
        macd_histogram = 0.0   # a bare crossover, no histogram magnitude yet

        def factor(self, d):
            return (1.0, "")

    hot = dataclasses.replace(view, chart=_FreshCross())
    assert macd_cross(hot).confidence == pytest.approx(0.20), \
        "sanity: today's hard-coded floor, unchanged by default"
    assert macd_cross(hot, floor=0.35).confidence == pytest.approx(0.35), \
        "a raised floor actually raises the reported strength -- the override took effect"


def test_reading_for_threads_mean_reversion_overrides_through(view):
    """The real dispatch path every live strategy_desk fire actually goes through --
    not just calling `mean_reversion` directly, which nothing in production does."""
    import dataclasses

    from tbot.shadow_learning.research.lab_signals import reading_for

    class _Overbought:
        is_known = True
        rsi = 82.0

        def factor(self, d):
            return (1.0, "")

    hot = dataclasses.replace(view, chart=_Overbought())
    assert reading_for(hot, "mean_reversion").direction == "down", \
        "sanity: unchanged by default"
    assert reading_for(hot, "mean_reversion", mean_reversion_rsi_high=85.0) is None, \
        "the override reached the real function through the real dispatch path"


def test_reading_for_threads_macd_cross_override_through(view):
    import dataclasses

    from tbot.shadow_learning.research.lab_signals import reading_for

    class _FreshCross:
        is_known = True
        just_crossed = "up"
        macd_histogram = 0.0

        def factor(self, d):
            return (1.0, "")

    hot = dataclasses.replace(view, chart=_FreshCross())
    assert reading_for(hot, "macd_cross").confidence == pytest.approx(0.20)
    assert reading_for(hot, "macd_cross", macd_cross_floor=0.35).confidence == \
        pytest.approx(0.35), "the override reached the real function through dispatch"


def test_reading_for_still_rejects_an_imposed_side_for_these_two_signals(view):
    """The existing `side` guard must still cover mean_reversion/macd_cross -- confirming
    the new branches were added in the right place in the if/elif chain, not ahead of
    this check."""
    from tbot.shadow_learning.research.lab_signals import reading_for

    with pytest.raises(ValueError):
        reading_for(view, "mean_reversion", side="C")
    with pytest.raises(ValueError):
        reading_for(view, "macd_cross", side="C")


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
    book = lab.book("D_momentum")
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
    from tbot.shadow_learning.research.lab import StrategyLab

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

    import tbot.shadow_learning.research.lab as lab_mod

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
    from tbot.shadow_learning.research.lab import StrategyLab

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
    # (E_meanrev carried Category.MEAN_REVERSION; removed 12 Nov 2026 along with
    # E_meanrev_inv -- both decisively eliminated on a real sample, see
    # docs/LAYER-CLEANUP-PLAN-2026-11-12.md. No remaining book uses signal="mean_reversion",
    # so that category has no current example; the check below is dropped, not swapped.)
    assert specs["D_momentum"].category is Category.MOMENTUM
    assert specs["F_macd"].category is Category.TREND
    assert specs["G_neggamma"].category is Category.GAMMA
    assert specs["A_short"].category is Category.MULTI_FACTOR

    # And two books that must never agree must not read the same.
    assert (specs["D_momentum"].entry_rule
            != specs["D_momentum_inv"].entry_rule)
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
    from tbot.shadow_learning.research.lab_heartbeat import summarise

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

    from tbot.shadow_learning.research.lab import LabBook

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
    from tbot.shadow_learning.research.lab_heartbeat import BUCKET_SECONDS, summarise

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
    from tbot.shadow_learning.research.lab_heartbeat import summarise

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
    # And the same segment, re-run from the same instant, is refused on its
    # key. A *new* cycle after a restart inside a written bucket is a
    # different segment and is counted: refusing it was the defect
    # `test_a_restart_inside_a_flushed_bucket_loses_every_post_restart_cycle`
    # names, which this assertion used to require.
    again.run_cycle(view, now=NOW)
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

    This reads the **profile** in isolation, which is half the door.
    `BookSpec.config` writes capital, the per-contract cap and the daily budget
    into the base dict *before* the profile is overlaid, so a key set there is
    invisible here however carefully this set is maintained. The other half is
    `test_lab_integrity.test_the_lab_never_loosens_execution_through_the_book_either`,
    which reads what the risk engine is actually handed. Both, because they fail
    for different reasons: a profile that grew a fee key, and a book that grew
    an economics field.
    """
    from tbot.shadow_learning.research.lab_gates import EXPLORE, LIVE, NEVER_LOOSENED, PROFILES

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
    assert DEFAULTS["learning_act_threshold"] == 0.33   # 0.44 -> 0.40 (2026-09-17) -> 0.33 (2026-11-02, SENSITIVITY-1102)
    assert DEFAULTS["chart_cap"] == 0.35
    assert DEFAULTS["capital"] == 1000.0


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
                 unusual=False, act_threshold=0.30, gates="explore",
                 capability_level="L4")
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
    import tbot.shadow_learning.research.lab as lab_mod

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
    from tbot.shadow_learning.research.lab import MAX_OPENS_PER_CYCLE

    assert MAX_OPENS_PER_CYCLE == 1

    # A band with several tradeable calls in it, because the shared fixture has
    # exactly one per expiry and a book cannot hold two lots of one contract.
    wide = ChainSnapshot(
        source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW, spot=356.55,
        quotes=[_quote(MIDDLE, k, "C", 5.95, 6.00)
                for k in (360.0, 362.5, 365.0, 367.5)]
        + [_quote(MIDDLE, 350.0, "P", 5.95, 6.00)],
        publisher_stamped=True, underlying_last=356.55,
        underlying_realtime=True)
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
    import tbot.shadow_learning.research.lab as lab_mod
    from tbot.shadow_learning.research.lab_heartbeat import BUCKET_SECONDS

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


# =====================================================================
# Scheduled books: the clock is the trigger, and what that costs.
#
# Every test below is named for something that would otherwise go wrong
# quietly -- a book that fires and is not distinguishable from one that
# predicted something, a book that does not fire and says nothing, twelve
# books at one instant counted as twelve draws, or a schedule that quietly
# buys the lab a kinder fill.
# =====================================================================
OPEN_NOW = dt.datetime(2026, 9, 8, 13, 46, tzinfo=dt.UTC)   # 09:46 ET
"""Sixteen minutes after the bell, which is ``K0946_call``'s own window."""

EARLY_CLOSE = dt.date(2026, 11, 27)
"""A real 13:00 Eastern close, from the exchange calendar rather than a list.

2026 has exactly two -- this one and 2026-12-24 -- and the test that reads it
asks the calendar rather than trusting the sentence.
"""


def _restamp(chain, ts):
    """The same book, dated at ``ts``.

    The quotes do not move; only the stamp does. That is enough for every
    question here, which is about *when* a book enters and not about what the
    entry was worth -- and inventing a price path to make it look like more
    would be inventing data.
    """
    import dataclasses
    return dataclasses.replace(chain, snapshot_ts=ts, ingest_ts=ts)


@pytest.fixture()
def view_at_0946(chain):
    return build_view(_restamp(chain, OPEN_NOW), [], now=OPEN_NOW, chart=_Chart())


@pytest.fixture()
def session_chain():
    """A chain with one contract in every band the scheduled roster reads.

    Separate from `chain` rather than an extension of it, because widening the
    shared fixture would change which contract every existing test picks -- and
    a test that starts passing for a new reason is not a test any more.

    Spreads are five cents throughout, matching `chain`'s, because the repriced
    buy limit is the mid plus a quarter of the spread and the simulator fills a
    buy at the ask: a wider book rests instead of filling, which is a real path
    with its own test and not the one being exercised here.
    """
    spot = 356.55
    quotes = [
        # the anchor band, 8-21 days, ~0.35 delta -- call and put
        _quote(MIDDLE, 365.0, "C", 4.00, 4.05, delta=0.35),
        _quote(MIDDLE, 350.0, "P", 4.00, 4.05, delta=0.35),
        # the moneyness axis
        _quote(MIDDLE, 380.0, "C", 1.80, 1.85, delta=0.15),
        _quote(MIDDLE, 357.5, "C", 7.00, 7.05, delta=0.50),
        # the tenor axis
        _quote(SHORT, 360.0, "C", 2.00, 2.05, delta=0.35),
        _quote(LONG, 370.0, "C", 8.00, 8.05, delta=0.35),
    ]
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=spot, quotes=quotes, publisher_stamped=True,
                         underlying_last=spot, underlying_realtime=True)


def _scheduled_specs():
    from tbot.shadow_learning.research.lab import SCHEDULED_BOOKS
    return SCHEDULED_BOOKS


# ------------------------------------------------------- it fires on its clock
def test_a_scheduled_book_fires_on_its_clock(lab, view_at_0946):
    """The whole point, and the thing that was missing.

    The signal books are correctly silent -- `Regime.direction` is strict, news
    clusters are single-source -- and the desk produced one entry a day for four
    consecutive sessions against a thirty-trade floor. A book triggered by the
    clock fires on the session rather than on the extreme, and this is the test
    that it actually does rather than merely being declared.
    """
    report = lab.run_cycle(view_at_0946, now=OPEN_NOW)
    fired = {b for b, row in report["books"].items() if row.get("opened")}
    assert "K0946_call" in fired, report["books"]["K0946_call"]
    assert "K0946_put" in fired, report["books"]["K0946_put"]
    # A book whose window is elsewhere in the session did not, and said so.
    assert report["books"]["K1230_call"]["outcome"] == "off_schedule"
    assert report["books"]["K1430_call"]["outcome"] == "off_schedule"


def test_a_scheduled_book_that_did_not_fire_still_records_why(lab, view):
    """Absence that is not written down is indistinguishable from a dead loop.

    A scheduled book is deliberately absent for about 380 of the session's 390
    minutes. Twelve books producing nothing for six hours is exactly the silence
    the heartbeat exists to end -- a clean exit is a failure, and because nothing
    raises, nothing looks wrong. Every one of those cycles names the window it
    is waiting for.
    """
    # `view` is stamped 10:30 ET, which is inside no book's window.
    report = lab.run_cycle(view, now=NOW)
    for spec in _scheduled_specs():
        row = report["books"][spec.book_id]
        assert row["opened"] == []
        assert row["outcome"] == "off_schedule", spec.book_id
        assert spec.schedule.clock() in row["why"], (
            f"{spec.book_id} did not name the window it is waiting for: "
            f"{row['why']!r}")
        # The window, and never the current time. The heartbeat counts these
        # sentences, so a reason carrying the clock is a different string on
        # every cycle and none of them ever reaches `most_common` -- measured
        # on a 78-cycle replay, 71 off_schedule cycles produced 71 distinct
        # reasons and the bucket reported the four flatten cycles as the book's
        # commonest reason instead.
        assert f"{NOW.astimezone(ET):%H:%M}" not in row["why"]


def test_the_heartbeat_records_the_scheduled_books_that_did_not_fire(lab, view):
    """Counted per cycle and written to the journal, not merely returned.

    The report is read by a caller that is still running. The journal is what
    survives the restart and what `/api/lab` rebuilds the diagnosis from, and a
    book absent from it reads as a book that stopped.

    The reason has to *aggregate*, which is the part that is easy to get wrong:
    a bucket keeps only its three commonest sentences, so a reason carrying the
    current clock is a different string every cycle and the true reason is
    crowded out by whatever else the book happened to say. Measured on a
    78-cycle replay before the time was taken out of it: 71 off_schedule cycles
    produced 71 distinct reasons and the bucket reported the four flatten cycles
    as the book's commonest reason instead.
    """
    from tbot.shadow_learning.research.lab_heartbeat import summarise

    for i in range(3):
        lab.run_cycle(view, now=NOW + dt.timedelta(seconds=30 * i))
    lab.flush_heartbeat()
    diag = summarise(lab.journal.rows, book_id="K1230_call")
    assert diag["cycles"] == 3
    assert diag["outcomes"].get("off_schedule") == 3
    top_reason, count = next(iter(diag["why"].items()))
    assert "12:30" in top_reason, diag["why"]
    assert count == 3, f"the reason did not aggregate: {diag['why']}"


# --------------------------------------------- one entry a session, and only one
def test_a_scheduled_book_fires_once_a_session_not_once_a_cycle(lab, view_at_0946):
    """Thirty entries in one window would be one afternoon, thirty times.

    The readiness gate's Wilson interval assumes its trades are separate draws,
    and `MIN_TRADING_DAYS` exists because thirty trades in two sessions is one
    market condition sampled thirty times. A ten-minute window ticked once a
    minute would reach the floor from three sessions of the same tape, which is
    the sample floor defeated rather than reached.
    """
    lab.run_cycle(view_at_0946, now=OPEN_NOW)
    book = lab.book("K0946_call")
    assert len(book.portfolio.open_positions) == 1

    opened_later = 0
    for minute in range(1, 10):                 # the rest of the same window
        at = OPEN_NOW + dt.timedelta(minutes=minute)
        report = lab.run_cycle(view_at_0946, now=at)
        row = report["books"]["K0946_call"]
        opened_later += len(row["opened"])
        assert row["outcome"] == "already_fired", (minute, row)
    assert opened_later == 0
    assert len(book.portfolio.open_positions) == 1


def test_a_restart_does_not_hand_a_scheduled_book_a_second_entry(tmp_path,
                                                                 view_at_0946):
    """The supervisor restarted six times in four days once.

    `fired_on` is derived from the book's own replayed state rather than from a
    counter, so a restart mid-window cannot give a book a second entry on the
    same session -- which a counter would, every single time.
    """
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    path = tmp_path / "lab.jsonl"
    first = StrategyLab.build(cfg, journal_path=path, now=OPEN_NOW)
    first.run_cycle(view_at_0946, now=OPEN_NOW)
    assert first.book("K0946_call").portfolio.open_positions

    revived = StrategyLab.build(cfg, journal_path=path, now=OPEN_NOW)
    report = revived.run_cycle(view_at_0946,
                               now=OPEN_NOW + dt.timedelta(minutes=2))
    row = report["books"]["K0946_call"]
    assert row["opened"] == []
    assert row["outcome"] == "already_fired"


def test_the_sample_floor_was_not_lowered_to_reach_it_faster():
    """The point is to reach thirty faster, never to pretend thirty is reached.

    Every number a scheduled book could have been tempted to move is checked
    here rather than assumed: the trade floor, the separate-sessions floor, and
    the config key a gate profile is forbidden to contain.
    """
    from tbot.research.metrics import MIN_SAMPLE
    from tbot.research.readiness import MIN_TRADING_DAYS
    from tbot.shadow_learning.research.lab_gates import NEVER_LOOSENED

    assert MIN_SAMPLE == 30
    assert MIN_TRADING_DAYS == 15
    assert "min_sample" in NEVER_LOOSENED
    # And one entry a session means a book's own thirty trades cannot come from
    # fewer than thirty sessions, which clears the fifteen-day floor outright.
    assert MIN_SAMPLE >= MIN_TRADING_DAYS


# ----------------------------------------------- the record says what fired it
def test_a_clock_triggered_entry_is_distinguishable_from_a_signal_one(
        lab, view_at_0946):
    """Provenance travels, and a trigger is the strongest piece of it.

    A clock entry makes no claim about direction at all: the side was declared
    before the session started. Read later beside a rule-selected trade at the
    same confidence it would be the same evidence, which it is not -- so the
    trigger is on the journal row, on the trade, and on the reading itself.

    It is also what keeps `act_threshold` honest. A scheduled book records a bar
    of 0.00 and 0.00 already means "written before the bar existed"; without the
    trigger the two are the same row.
    """
    lab.run_cycle(view_at_0946, now=OPEN_NOW)
    opens = {r["book"]: r for r in lab.journal.rows if r.get("event") == "open"}

    clock_row = opens["K0946_call"]
    assert clock_row["trigger"] == "clock"
    assert clock_row["scheduled_at"] == "09:46"
    assert clock_row["carried_by"] == "clock", (
        "the reading itself must say a clock carried it, not a rule")
    assert clock_row["act_threshold"] == 0.0

    signal_rows = [r for r in opens.values() if r["trigger"] == "signal"]
    assert signal_rows, "no rule-driven book opened, so the contrast is untested"
    assert all(r["carried_by"] != "clock" for r in signal_rows)
    assert all(r["scheduled_at"] == "" for r in signal_rows)


def test_the_trigger_survives_the_close_and_the_replay(tmp_path, view_at_0946):
    """A closed trade is what the leaderboard grades, so it has to carry it too.

    The open row had the trigger and the close row did not, once. Everything the
    gate reads comes off `LabTrade`, and a trade rebuilt from the journal that
    lost its trigger would be graded as a rule's record.
    """
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    path = tmp_path / "lab.jsonl"
    lab = StrategyLab.build(cfg, journal_path=path, now=OPEN_NOW)
    lab.run_cycle(view_at_0946, now=OPEN_NOW)
    # Past the one-hour clock, so the shared exit rules close it.
    later = OPEN_NOW + dt.timedelta(hours=1, minutes=5)
    lab.run_cycle(build_view(_restamp(view_at_0946.snapshot, later), [],
                             now=later, chart=_Chart()), now=later)
    trades = lab.book("K0946_call").trades
    assert trades, "the one-hour clock did not close the position"
    assert trades[0].trigger == "clock"
    assert trades[0].scheduled_at == "09:46"
    assert trades[0].as_result().provenance == "M"

    revived = StrategyLab.build(cfg, journal_path=path, now=OPEN_NOW)
    assert revived.book("K0946_call").trades[0].trigger == "clock"


def test_a_row_written_before_the_trigger_existed_reads_as_a_signal():
    """Silence here means a rule, because no scheduled book existed to write one.

    The opposite reading of the opposite default: an absent `act_threshold` is
    read as 0.0 because an unknown bar must never be assumed to be the strict
    one, while an absent trigger is known rather than unknown.
    """
    from tbot.shadow_learning.research.lab import _trade_from_row

    trade = _trade_from_row({
        "book": "A_short", "occ": "TSLA260911C00360000",
        "opened_at": "2026-09-08T14:00:00+00:00", "ts": "2026-09-08T15:00:00+00:00",
        "entry": 3.0, "exit": 3.4, "quantity": 1})
    assert trade.trigger == "signal"
    assert trade.scheduled_at == ""
    assert trade.act_threshold == 0.0


def test_the_readiness_gate_refuses_a_clock_triggered_book_and_says_so_first(lab):
    """A book with a perfect record of clock entries has still measured nothing
    about a signal, and `summary()` quotes `failures[0]`.

    A qualification that sits in a field nobody opens is how a scheduled book's
    record gets quoted as a reason to let the desk act.
    """
    book = lab.book("K0946_call")
    day = dt.date(2026, 6, 1)
    book.trades = [
        _trade(book.spec.book_id, net=140.0 if i % 10 < 8 else -60.0,
               opened=day + dt.timedelta(days=i))
        for i in range(40)]
    verdict = book.readiness(n_trials=1)
    assert verdict.ready is False
    assert "CLOCK-TRIGGERED" in verdict.summary()
    assert "CLOCK-TRIGGERED" in verdict.failures[0]


def test_the_leaderboard_row_says_a_clock_bought_it(lab):
    """A bar of 0.00 read on its own is the loosest row on the board.

    It is not a threshold that was cleared; it is a book whose threshold is not
    the gate. The row has to say which, because the eye goes to the number.
    """
    board = {s.spec.book_id: s for s in lab.leaderboard()}
    assert "CLOCK 09:46 C" in board["K0946_call"].summary()
    assert "CLOCK" not in board["C_middle"].summary()


# ----------------------------------------------- execution is not flattered
def test_execution_is_not_flattered_for_a_clock_triggered_book(lab,
                                                               view_at_0946):
    """A kind simulator produces a strategy that dies on contact with a venue.

    The clock loosens what gates *entry*. It may not touch what models a fill,
    and this reads the fill the book actually got rather than the constructor's
    defaults: the spread was crossed in full and the real fee schedule was
    charged on invented money.
    """
    from tbot.shadow_learning.research.lab_gates import NEVER_LOOSENED, SCHEDULED

    lab.run_cycle(view_at_0946, now=OPEN_NOW)
    row = next(r for r in lab.journal.rows
               if r.get("event") == "open" and r["book"] == "K0946_call")
    quote = view_at_0946.quote(row["occ"])
    assert row["entry"] == quote.ask, "a fill must pay the whole displayed spread"
    assert row["fees"] > 0.0, "the venue's fee schedule applies to invented money"

    broker = lab.book("K0946_call").broker
    assert broker.crossing == 1.0
    assert broker.respect_quote_size is True
    assert broker.assumed_size_when_unknown == 1
    assert broker.commission_per_contract is None

    # And the profile itself cannot reach any execution key.
    base = {"target_friction_multiple": 10.0, "max_spread_fraction": 0.05}
    out = SCHEDULED.config(dict(base), target_fraction=0.35)
    touched = {k for k in out if out[k] != base.get(k, out[k])}
    assert not (touched & NEVER_LOOSENED)


def test_the_live_desk_settings_are_untouched_by_the_scheduled_books():
    """The lab is a side desk. The scheduled family is a side desk on a clock.

    Named one at a time rather than asserted in a sentence: the threshold, the
    chart cap, the float, both halts and the live gate profile.
    """
    from tbot.config import DEFAULTS
    from tbot.shadow_learning.research.lab_gates import LIVE

    assert DEFAULTS["learning_act_threshold"] == 0.33   # 0.44 -> 0.40 (2026-09-17) -> 0.33 (2026-11-02, SENSITIVITY-1102)
    assert DEFAULTS["chart_cap"] == 0.35
    assert DEFAULTS["capital"] == 1000.0
    assert DEFAULTS["drawdown_halt_fraction"] == 0.80
    assert DEFAULTS["kill_switch_daily_loss_fraction"] == 0.50
    assert DEFAULTS["consecutive_loss_days"] == 2
    # Updated to 0.33 here (2026-11-02, SENSITIVITY-1102), tracking the desk's
    # own 0.40 -> 0.33 move in `config.py` -- not to 0.30, which is this
    # file's own `EXPLORE.act_threshold` (documented there as "the lowest bar
    # this project will let an operator set on the desk"); landing the desk
    # exactly on that floor would have erased the strict inequality
    # `test_the_lab_never_loosens_execution` asserts at
    # `EXPLORE.act_threshold < LIVE.act_threshold`. 0.33 keeps real margin
    # (0.30 < 0.33), so that test passes cleanly rather than at a boundary.
    assert LIVE.act_threshold == 0.33   # tracks the desk; see config.py
    assert LIVE.max_concurrent_positions == 5   # 1 -> 5, 2026-09-17

    base = load_config({})
    for spec in _scheduled_specs():
        out = spec.config(base)
        for key in ("learning_act_threshold", "chart_cap",
                    "drawdown_halt_fraction", "kill_switch_daily_loss_fraction",
                    "consecutive_loss_days", "target_friction_multiple"):
            assert out[key] == base[key], (
                f"{spec.book_id} moved {key}, which belongs to the live desk")


def test_the_live_lab_profile_drift_detector_checked_two_of_eight_gates():
    """`lab_gates.LIVE` is the lab's control book: the desk's gates, restated.

    Its comment promised a drift detector that "asserts this block equals the
    shipped defaults". The detector asserted two of the eight fields, both
    against literals, so moving the desk's exposure cap back to 0.60 or its
    open-interest floor to 150 left the whole lab suite green while the "live"
    control quietly ran gates the desk no longer used.

    Every field is compared with ``DEFAULTS`` itself, and a field added to
    :class:`LabGates` without a desk key named here fails rather than escaping.
    """
    from tbot.config import DEFAULTS
    from tbot.shadow_learning.research.lab_gates import LIVE, LabGates

    desk_key = {"act_threshold": "learning_act_threshold"}
    fields = [f.name for f in dataclasses.fields(LabGates) if f.name != "name"]
    assert len(fields) == 8, f"LabGates grew a field; map it to the desk: {fields}"
    drifted = {
        f: (getattr(LIVE, f), DEFAULTS[desk_key.get(f, f)])
        for f in fields
        if getattr(LIVE, f) != DEFAULTS[desk_key.get(f, f)]
    }
    assert not drifted, (
        f"lab LIVE no longer describes the desk (lab, desk): {drifted}")


# ------------------------------------------------- correlated is not independent
def test_no_more_than_three_scheduled_books_share_one_instant_and_side():
    """Twelve books in one minute are one market event written down twelve times.

    This is the correlation decision, enforced. Three is a control plus two arms,
    which is what an axis needs; beyond that the session's twelve observations
    collapse towards a handful of instants and the leaderboard would be reading
    one tape repeatedly.

    Books that *do* share an instant must at least differ in the order they
    would place or in how long they hold it -- otherwise they are the same trade
    recorded twice under two names.
    """
    from collections import Counter

    from tbot.shadow_learning.research.lab import MAX_SCHEDULED_PER_INSTANT

    specs = _scheduled_specs()
    instants = Counter((s.schedule.minutes_after_open, s.schedule.side)
                       for s in specs)
    for key, n in instants.items():
        assert n <= MAX_SCHEDULED_PER_INSTANT, f"{key} carries {n} books"
    assert len(instants) >= 6, (
        f"twelve books at {len(instants)} instants is not a spread session")

    groups: dict[tuple, list] = {}
    for spec in specs:
        groups.setdefault((spec.schedule.minutes_after_open,
                           spec.schedule.side), []).append(spec)
    for key, books in groups.items():
        shapes = {(b.dte_min, b.dte_max, b.effective_delta_min,
                   b.effective_delta_max, b.max_hold_hours) for b in books}
        assert len(shapes) == len(books), (
            f"{key}: two books would place the identical order and hold it the "
            f"identical time, which is one observation with two names")


def test_the_report_states_how_many_instants_the_scheduled_books_share(lab):
    """A reader counting twelve rows will count twelve observations unless told.

    The number of distinct instants is what bounds how much independent evidence
    one session can contain, so it goes on the page with the leaderboard rather
    than into a docstring.
    """
    text = lab.report()
    assert "CLOCK-TRIGGERED at 6 distinct instant(s)" in text
    assert "correlated" in text and "never pooled" in text
    # And the exploring line counts the twelve books it describes rather than
    # the whole roster. It read the profile off the first exploring book, which
    # was right while there was one profile and wrong the moment there were two:
    # "24 books EXPLORING on the 'explore' profile" for a roster where half of
    # them run 'scheduled'. LAYER-CLEANUP (12 Nov 2026) removed E_meanrev and
    # E_meanrev_inv from SIGNAL_BOOKS, so this count is 17 to 15 -- production's
    # own report() computes it from len(), it was never hardcoded there; only
    # this expectation needed updating.
    assert "15 book(s) EXPLORING on the 'explore' profile" in text
    assert "24 book(s) EXPLORING" not in text


def test_every_scheduled_configuration_is_counted_as_its_own_trial(tmp_path):
    """Twelve more books raise the bar for every book, including the control.

    A lab that tries twenty-four configurations and reports the best without
    saying it tried twenty-four is the overfitting this repository has already
    documented. The scheduled family's five axes are all in the trial key, so
    moving a book from 09:46 to 14:30 is the new configuration it is.
    """
    from tbot.shadow_learning.research.lab import BOOKS

    registry = TrialRegistry(path=tmp_path / "trials.json")
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    lab = StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl",
                            registry=registry, now=NOW)
    # FREQUENCY-SCALING (6 Nov 2026): SIGNAL_BOOKS grew from 12 to 15
    # (H_lowbar, J_rsimacd_loose, J_rsimacd_loose_inv), so the roster total
    # grew from 24 to 27. GAMMA-WALL-AVOID (8 Nov 2026) added K_wallavoid and
    # K_wallavoid_inv, so the roster total grew again, 27 to 29. LAYER-CLEANUP
    # (12 Nov 2026) removed E_meanrev and E_meanrev_inv -- both decisively
    # eliminated on a real sample, neither a control -- so the roster is 29 to 27.
    assert registry.n == len(BOOKS) == 27
    keys = [s.trial_key() for s in BOOKS]
    assert len(set(keys)) == len(keys), "two books register as one configuration"
    for spec in _scheduled_specs():
        assert "schedule=" in spec.trial_key()
        assert spec.trial()["trigger"] == "clock"
    # The widening actually reaches a book's interval.
    book = lab.book("K0946_call")
    day = dt.date(2026, 6, 1)
    book.trades = [_trade(book.spec.book_id, net=120.0 if i % 10 < 7 else -60.0,
                          opened=day + dt.timedelta(days=i)) for i in range(40)]
    assert book.readiness(n_trials=lab.n_trials).wilson_low < \
        book.readiness(n_trials=1).wilson_low


# ------------------------------------------------------------- the roster
def test_every_scheduled_book_differs_from_its_control_in_one_place():
    """An axis with two things moving measures neither.

    Each axis has its control at its *own* entry time, so the moneyness books
    are compared with the 11:00 call and the tenor books with the 12:30 call --
    never with a book at a different time of day, which would confound the axis
    with the minute it happened to be measured at.
    """
    specs = {s.book_id: s for s in _scheduled_specs()}
    axes = {
        "K1100_call": ("K0946_call", "minute"),
        "K1230_call": ("K0946_call", "minute"),
        "K1430_call": ("K0946_call", "minute"),
        "K0946_put": ("K0946_call", "side"),
        "K1430_put": ("K1430_call", "side"),
        "K0946_call_hold30m": ("K0946_call", "hold"),
        "K0946_call_hold3h": ("K0946_call", "hold"),
        "K1100_call_delta15": ("K1100_call", "delta"),
        "K1100_call_delta50": ("K1100_call", "delta"),
        "K1230_call_dte1_7": ("K1230_call", "dte"),
        "K1230_call_dte22_45": ("K1230_call", "dte"),
    }
    assert set(axes) | {"K0946_call"} == set(specs), (
        "a scheduled book exists with no control to be read against")

    def shape(s):
        return {
            "minute": s.schedule.minutes_after_open,
            "side": s.schedule.side,
            "hold": s.max_hold_hours,
            "delta": (s.effective_delta_min, s.effective_delta_max),
            "dte": (s.dte_min, s.dte_max),
            "cap": s.max_cost_per_contract,
            "target": s.target_fraction,
            "capital": s.capital,
            "gates": s.gates,
            "window": s.schedule.window_minutes,
            "dte_aware": s.dte_aware,
        }

    for book_id, (control_id, axis) in axes.items():
        mine, theirs = shape(specs[book_id]), shape(specs[control_id])
        differ = {k for k in mine if mine[k] != theirs[k]}
        assert differ == {axis}, (
            f"{book_id} differs from {control_id} in {sorted(differ)}, not only "
            f"in {axis}")


def test_the_untested_side_is_paired_with_a_call_at_the_same_instant():
    """The book has never bought a put, so the downside is completely untested.

    Every book this repository has run buys calls: the mirrors invert a reading
    which on most days does not exist, so no put has ever reached a fill. A
    declared side is the only thing that tests it without waiting for a rule to
    read "down", and a lone put book would measure the side and the minute at
    once -- so each is paired with a call identical in every other parameter.
    """
    specs = _scheduled_specs()
    puts = [s for s in specs if s.schedule.side == "P"]
    assert len(puts) >= 2, "the downside is still barely tested"
    for put in puts:
        twins = [c for c in specs
                 if c.schedule.side == "C"
                 and c.schedule.minutes_after_open == put.schedule.minutes_after_open
                 and c.max_hold_hours == put.max_hold_hours
                 and (c.dte_min, c.dte_max) == (put.dte_min, put.dte_max)
                 and (c.effective_delta_min, c.effective_delta_max)
                 == (put.effective_delta_min, put.effective_delta_max)]
        assert len(twins) == 1, f"{put.book_id} has no call to be read against"


def test_a_scheduled_put_book_buys_a_put_and_never_a_call(lab, view_at_0946):
    """A declared side is a hard constraint, not a penalty on the wrong one.

    `_flow_factor` returns 0.35 for a contract on the wrong side of the view --
    a penalty, which at a bar of 0.00 stops being fatal. The side filter runs
    before scoring, and this is the test that it still does when nothing else
    could stop it.
    """
    lab.run_cycle(view_at_0946, now=OPEN_NOW)
    for book_id, right in (("K0946_put", "P"), ("K0946_call", "C")):
        row = next(r for r in lab.journal.rows
                   if r.get("event") == "open" and r["book"] == book_id)
        assert view_at_0946.quote(row["occ"]).right == right, book_id


def test_a_scheduled_hold_fires_from_its_own_window_not_from_the_bell():
    """B_long's six-hour clock could fire on 3% of the minutes it could open in.

    The generic version of this test averages over every openable minute, which
    is meaningless for a book that opens in exactly one ten-minute window. The
    question for a scheduled book is whether its hold fits from the *latest*
    minute of its own window, and a hold that does not is a parameter that does
    nothing while the bell decides every exit.
    """
    from tbot.market_calendar import session_for
    from tbot.risk.exits import too_late_to_open, trading_hours_between

    day = dt.date(2026, 9, 8)
    session = session_for(day)
    for spec in _scheduled_specs():
        rules = spec.exit_rules()
        window = spec.schedule.window(day)
        assert window is not None, f"{spec.book_id} has no window on a full day"
        opens, closes = window
        assert not too_late_to_open(opens, rules), (
            f"{spec.book_id} opens inside the flatten window")
        flatten = session.close - dt.timedelta(minutes=rules.close_before_end_min)
        assert trading_hours_between(closes, flatten) >= spec.max_hold_hours, (
            f"{spec.book_id}: a {spec.max_hold_hours:.1f}h hold entered at the "
            f"end of its window is closed by the bell, so the hold is not what "
            f"is being tested")


def test_a_short_session_gives_a_scheduled_book_no_window_rather_than_a_moved_one():
    """Holidays and early closes come from the exchange calendar, never a list.

    A 13:00 close is 210 minutes long, so a book declared 300 minutes after the
    open has no window at all. Clamping it to the close would run the afternoon
    experiment at 12:59 and report it under the morning book's name.
    """
    from tbot.market_calendar import session_for

    session = session_for(EARLY_CLOSE)
    assert session is not None
    assert (session.close - session.open) == dt.timedelta(minutes=210), (
        "the calendar no longer calls this an early close; re-read it")

    specs = {s.book_id: s for s in _scheduled_specs()}
    assert specs["K0946_call"].schedule.window(EARLY_CLOSE) is not None
    assert specs["K1430_call"].schedule.window(EARLY_CLOSE) is None
    assert specs["K1430_put"].schedule.window(EARLY_CLOSE) is None
    # And a day the market is shut has no window for anything.
    assert specs["K0946_call"].schedule.window(dt.date(2026, 9, 5)) is None


# ------------------------------------------------- the declaration is checked
def test_a_scheduled_book_cannot_also_name_a_rule():
    """Two triggers with no record of which one fired is not a configuration.

    Every one of these produced a book whose description and whose behaviour
    could come apart, which is worse than a book that does not exist: it
    produces evidence under the wrong name.
    """
    from tbot.shadow_learning.research.lab import SCHEDULED_CAP
    from tbot.shadow_learning.research.lab_gates import SCHEDULED
    from tbot.shadow_learning.research.lab_schedule import ScheduledEntry

    def build(**kw):
        base = dict(book_id="X", name="x", dte_min=8, dte_max=21,
                    max_cost_per_contract=SCHEDULED_CAP, max_hold_hours=1.0,
                    target_fraction=0.35, hypothesis="a test", gates=SCHEDULED.name)
        return BookSpec(**{**base, **kw})

    with pytest.raises(ValueError, match="go together"):
        build(signal="momentum", schedule=ScheduledEntry(16, "C"))
    with pytest.raises(ValueError, match="go together"):
        build(signal="clock")
    with pytest.raises(ValueError, match="written twice"):
        build(signal="clock", schedule=ScheduledEntry(16, "C"), invert=True)
    # And the one that is right builds.
    assert build(signal="clock", schedule=ScheduledEntry(16, "C")).trigger == "clock"


def test_a_book_may_narrow_its_delta_band_and_never_widen_it():
    """A book running on gates its profile does not describe is a book reporting
    a result from a search nobody registered.

    Raised rather than clamped: clamping would run a different experiment under
    the declared name, which is the failure `ScheduledEntry.window` refuses in
    the other direction.
    """
    from tbot.shadow_learning.research.lab_gates import SCHEDULED
    from tbot.shadow_learning.research.lab_schedule import ScheduledEntry

    def build(**kw):
        base = dict(book_id="X", name="x", dte_min=8, dte_max=21,
                    max_cost_per_contract=1000.0, max_hold_hours=1.0,
                    target_fraction=0.35, hypothesis="a test",
                    gates=SCHEDULED.name, signal="clock",
                    schedule=ScheduledEntry(16, "C"))
        return BookSpec(**{**base, **kw})

    with pytest.raises(ValueError, match="never widen"):
        build(delta_min=SCHEDULED.single_leg_delta_min - 0.01)
    with pytest.raises(ValueError, match="never widen"):
        build(delta_max=SCHEDULED.single_leg_delta_max + 0.01)
    with pytest.raises(ValueError, match="inverted"):
        build(delta_min=0.40, delta_max=0.30)
    narrowed = build(delta_min=0.25, delta_max=0.45)
    assert narrowed.config(load_config({}))["single_leg_delta_min"] == 0.25
    assert narrowed.config(load_config({}))["single_leg_delta_max"] == 0.45


def test_a_schedule_refuses_a_side_that_is_not_a_side():
    from tbot.shadow_learning.research.lab_schedule import ScheduledEntry

    with pytest.raises(ValueError, match="'C' or 'P'"):
        ScheduledEntry(16, "X")
    with pytest.raises(ValueError, match="width"):
        ScheduledEntry(16, "C", window_minutes=0)
    with pytest.raises(ValueError, match="timezone-aware"):
        ScheduledEntry(16, "C").is_open(dt.datetime(2026, 9, 8, 9, 46))


def test_a_clock_reading_is_not_a_conviction_and_cannot_pick_a_contract(
        view_at_0946):
    """The number in the confidence field is a constant, and it cancels out.

    Every contract in a scheduled book's band receives the identical reading, so
    what orders them is flow, the volatility re-weighting and reachability --
    never this number. It is carried by "clock" so no downstream record can
    credit a rule for it, and the act threshold it feeds is 0.00, so it is
    compared against nothing.
    """
    from tbot.shadow_learning.research.lab_gates import SCHEDULED
    from tbot.shadow_learning.research.lab_signals import CLOCK_READING, clock, reading_for

    up = clock(view_at_0946, side="C")
    down = clock(view_at_0946, side="P")
    assert up.confidence == down.confidence == CLOCK_READING
    assert up.direction == "up" and down.direction == "down"
    assert up.carried_by == "clock" and down.carried_by == "clock"
    assert not up.blockers, "a clock reading must not be blocked as a news event"
    assert SCHEDULED.act_threshold == 0.0

    with pytest.raises(ValueError):
        clock(view_at_0946, side="X")
    with pytest.raises(ValueError, match="supply the side"):
        reading_for(view_at_0946, "clock")
    with pytest.raises(ValueError, match="cannot be imposed"):
        reading_for(view_at_0946, "momentum", side="C")


def test_a_clock_book_still_refuses_to_trade_on_data_it_cannot_price(chain):
    """The clock decides *whether*, and it does not decide *anything else*.

    A book that cannot price a contract must not buy one, so the data-quality
    gate every other signal passes through applies here too -- and when it
    fires, the heartbeat says so rather than reporting the schedule.
    """
    import dataclasses

    from tbot.shadow_learning.research.lab_signals import clock

    # The *book* is six hours old and the fetch is now, which is what staleness
    # means: `_restamp` moves both stamps together and would report an age of
    # zero. Age alone bottoms out at 0.62, just above the 0.60 bar, so the
    # second half of the scenario is a measured disagreement with an independent
    # source -- which is a real way to be unpriceable rather than a contrived
    # one.
    stale = dataclasses.replace(chain, snapshot_ts=OPEN_NOW - dt.timedelta(hours=6),
                                ingest_ts=OPEN_NOW)
    view = build_view(stale, [], now=OPEN_NOW, chart=_Chart(),
                      cross_source_error=0.10)
    assert view.accuracy is not None and not view.accuracy.is_tradeable, (
        "the fixture is no longer stale enough to exercise the gate")
    assert clock(view, side="C") is None
    # And a side that is not a side still raises here, rather than being
    # swallowed by the market check above: a misconfigured book must not look
    # like a quiet one on a degraded feed and raise only on the good days.
    with pytest.raises(ValueError, match="'C' or 'P'"):
        clock(view, side="X")


# --------------------------------------------------- a whole simulated session
def test_a_simulated_session_produces_one_observation_from_every_scheduled_book(
        tmp_path, session_chain):
    """The count the whole change exists for, measured end to end.

    Twelve books, twelve entries, twelve closes, from one session ticked minute
    by minute -- against the zero the twelve signal books produce on a chain
    with no extreme in it. It also checks the two halves of the claim that are
    easy to assert and hard to satisfy: every position is closed inside the
    session, and no book entered twice.
    """
    from tbot.market_calendar import session_for

    day = dt.date(2026, 9, 8)
    session = session_for(day)
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    lab = StrategyLab.build(cfg, journal_path=tmp_path / "lab.jsonl",
                            now=session.open)
    minute = session.open
    while minute < session.close:
        view = build_view(_restamp(session_chain, minute), [], now=minute)
        lab.run_cycle(view, now=minute)
        minute += dt.timedelta(minutes=1)
    lab.flush_heartbeat()

    entries, closes = {}, {}
    for spec in _scheduled_specs():
        book = lab.book(spec.book_id)
        entries[spec.book_id] = len(book.trades) + len(book.portfolio.open_positions)
        closes[spec.book_id] = len(book.trades)

    assert sum(entries.values()) == 12, (
        f"{sum(entries.values())} entries from twelve scheduled books: "
        f"{entries}")
    assert all(n == 1 for n in entries.values()), entries
    assert sum(closes.values()) == 12, (
        f"{sum(closes.values())} closed round trips; a position carried past "
        f"the bell breaks the books' own rule that this universe is never held "
        f"overnight: {closes}")
    # No chart is supplied, so every rule-driven book is correctly silent --
    # which is the contrast the scheduled family exists to remove.
    assert all(not lab.book(s.book_id).trades for s in BOOKS
               if s.schedule is None)
    # Every trade is modelled and clock-triggered, and says so.
    for spec in _scheduled_specs():
        trade = lab.book(spec.book_id).trades[0]
        assert trade.trigger == "clock"
        assert trade.as_result().provenance == "M"
        assert trade.opened == day


# ------------------------------------------- a book the desk could not fund
def _live_spec(**kw):
    """A book on the desk's own bar, so only the thing under test can refuse it."""
    from tbot.shadow_learning.research.lab import BookSpec
    from tbot.shadow_learning.research.lab_gates import LIVE

    base = dict(book_id="X_test", name="under test", dte_min=8, dte_max=21,
                max_cost_per_contract=700.0, max_hold_hours=3.5,
                target_fraction=0.35, hypothesis="a hypothesis",
                gates=LIVE.name, act_threshold=LIVE.act_threshold)
    return BookSpec(**{**base, **kw})


def _winning_trades(book_id, *, n=40):
    day = dt.date(2026, 6, 1)
    return [_trade(book_id, net=140.0 if i % 10 < 8 else -60.0,
                   opened=day + dt.timedelta(days=i)) for i in range(n)]


def test_a_book_the_desk_could_not_fund_cannot_be_ready():
    """A validated strategy the account cannot execute is not a validated one.

    Every book is given `BOOK_CAPITAL` so that R2 binds on none of them and the
    books differ in their tenor and their direction rule alone. The live float
    is $500, and its per-contract ceiling is `min(max_cost_per_contract,
    capital x max_position_fraction)` = min($250, $250) = **$250**. The lab's
    own table gives median candidate costs of $166 for A_short, $310 for
    C_middle and $418 for B_long, so two of the three economics trade contracts
    the desk cannot buy at all.

    C_middle can therefore reach thirty trades and post a clean record on $310
    contracts that R2 and `max_cost_per_contract` both refuse on the desk. The
    leaderboard gave no sign: the per-contract cap is in the book's spec, not
    in its verdict.

    The gradeable book states its capital as well as its cap, and that is the
    correction this test gained. The per-contract ceiling is one of four figures
    a book hands the risk engine, and `_live_spec` leaves the other three at
    `BOOK_CAPITAL`'s $5,000 -- which is ten times the float, scales the drawdown
    limit with it, and is now named in the verdict rather than assumed harmless.
    A book that is the desk's own in every one of the four is the only kind that
    can reach READY, which is the point.
    """
    from tbot.shadow_learning.research.lab import LabBook

    live = load_config() | LEGACY_FRIDAY
    fundable = LabBook.build(_live_spec(max_cost_per_contract=250.0,
                                        capital=live["capital"]))
    fundable.trades = _winning_trades("X_test")
    assert fundable.readiness(n_trials=1, live_config=live).ready, \
        "a book on the desk's own economics must still be gradeable"

    too_rich = LabBook.build(_live_spec(max_cost_per_contract=700.0,
                                        capital=live["capital"]))
    too_rich.trades = _winning_trades("X_test")
    r = too_rich.readiness(n_trials=1, live_config=live)
    assert not r.ready, "a $700-a-contract book reached READY on a $250 desk"
    assert any("$250" in f and "fund" in f for f in r.failures), r.failures


def test_the_leaderboard_asks_whether_the_desk_could_fund_the_book(lab):
    """Tests prove a component works; they do not prove anyone calls it.

    The funding question is answered from the *live* config, which only the lab
    holds, so `leaderboard` is the one place that can ask it. A check with no
    caller would leave every row exactly as it was.
    """
    book = lab.book("C_middle")
    book.trades = _winning_trades("C_middle")
    row = next(s for s in lab.leaderboard() if s.spec.book_id == "C_middle")

    ceiling = min(lab.config["max_cost_per_contract"],
                  lab.config["capital"] * lab.config["max_position_fraction"])
    assert ceiling == 250.0, "the fixture's float is not the live one"
    assert row.executable_by_the_desk is False, (
        f"a ${book.spec.max_cost_per_contract:,.0f}-a-contract book read as "
        f"executable on a ${ceiling:,.0f} ceiling")
    assert any("fund" in f for f in row.readiness.failures), \
        row.readiness.failures


# ------------------------------------------------- the repricer's live spot
_BOOK_SPOT = 356.55
_SOLVE_RATE = 0.04


def _solved_quote(strike, right, bid, ask):
    """A quote whose implied volatility reproduces its own mid at the book's spot.

    This is how a real Nasdaq book is built: the source ships no implied
    volatility, so `nasdaq_chain` solves one from the quoted mid at the book's
    own parity spot and derives the greeks from it. That is what makes
    repricing the book at that same spot an *identity* -- `theo` comes back
    equal to the mid -- and the identity is the whole defect, so a fixture
    carrying a flat vendor volatility could not show it. Here theo at
    $356.55 is $5.971 against a $5.975 mid.
    """
    from tbot.compute.greeks import implied_vol
    from tbot.compute.timeto import years_to_expiry

    mid = (bid + ask) / 2.0
    struck = NOW - dt.timedelta(seconds=900)
    iv = implied_vol(mid, _BOOK_SPOT, strike, years_to_expiry(struck, MIDDLE),
                     right, _SOLVE_RATE)
    return dataclasses.replace(
        _quote(MIDDLE, strike, right, bid, ask), iv=iv)


def _stale_book(*, live_spot):
    """A 900-second-old book, with a genuinely live underlying beside it.

    `ChainSnapshot.spot` is a put-call-parity solve of the option book and is
    therefore exactly as old as the book. `underlying_last` is the stock's own
    print, and on Nasdaq it arrives in the same payload and is genuinely
    real-time -- measured 2026-09-09, its AS OF matched the capture minute on
    11 of 11 polls and it agreed with an independent feed to a median of
    $0.012.

    One call, so the test measures the refusal rather than a substitution: with
    a ladder of strikes the ranker simply picks whichever one the band still
    admits, and "the book bought something" would say nothing about whether the
    gate bit.
    """
    struck = NOW - dt.timedelta(seconds=900)
    quotes = [_solved_quote(365.0, "C", 5.95, 6.00),
              _solved_quote(350.0, "P", 5.95, 6.00)]
    return ChainSnapshot(source="nasdaq_chain", snapshot_ts=struck,
                         ingest_ts=NOW, spot=_BOOK_SPOT, quotes=quotes,
                         publisher_stamped=True, underlying_last=live_spot,
                         underlying_realtime=True,
                         solved_rates={MIDDLE: _SOLVE_RATE},
                         solved_rate_source="test")


def test_the_repricer_is_never_handed_the_books_own_spot(tmp_path):
    """`reprice` is "stale surface, LIVE spot", and the lab passed the stale one.

    `ChainSnapshot.spot` is derived from the option book by put-call parity and
    is exactly as old as the book -- 900 seconds. Nasdaq's implied volatilities
    are solved from its own mids at its own spot, so repricing the book at that
    same spot is an identity: `theo` comes back equal to the mid, the fair-value
    band is centred on the stale mid, and `marketable_limit`'s "the market is
    asking more than this is worth" refusal becomes unsayable. Measured over
    every entry this bot has ever made, the median |theo - book mid| was $0.031
    a contract -- against the $103 of error the module says it exists to
    correct.

    2026-09-14 is what it cost: the book's parity spot said 367.47 while TSLA
    was at 360.83, the desk repriced at 367.47, got the book's own $1.20 back,
    paid $1.22 and stopped out five minutes later at -$65.08 -- 13.0% of the
    $500 float on one order, the whole move being the book catching up.
    """
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})

    # The live print agrees with the book: nothing to correct, so the book
    # trades exactly as it always did.
    agreeing = build_view(_stale_book(live_spot=_BOOK_SPOT), [], now=NOW,
                          chart=_Chart())
    lab = StrategyLab.build(cfg, journal_path=tmp_path / "agree.jsonl", now=NOW)
    lab.run_cycle(agreeing, now=NOW)
    assert lab.book("C_middle").portfolio.open_positions, \
        "the fixture cannot show a refusal if it never buys anything"

    # The same book with the stock $3.55 lower than its parity solve. That is
    # 1.7 of this repository's own one-sigma fifteen-minute TSLA move of
    # $2.05 -- an ordinary drift over the life of the snapshot, not the $6.64
    # gap measured on 2026-09-14.
    moved = build_view(_stale_book(live_spot=_BOOK_SPOT - 3.55), [], now=NOW,
                       chart=_Chart())
    lab2 = StrategyLab.build(cfg, journal_path=tmp_path / "moved.jsonl", now=NOW)
    lab2.run_cycle(moved, now=NOW)
    assert not lab2.book("C_middle").portfolio.open_positions, (
        "the stock was $3.55 below the book's own spot and the repricer still "
        "valued the contract at the book's mid")
    assert any(r.get("event") == "skip" and r.get("why") == "repricer"
               for r in lab2.journal.rows), \
        "the refusal has to be on the record, not merely absent from it"


def test_a_book_with_no_live_underlying_is_not_priced_at_its_own_spot(tmp_path):
    """Cboe declares its underlying as delayed as its own book.

    `correction_spot` is `None` there, and the honest answer is that the
    contract cannot be priced from this data at all -- not that it may be
    priced against the 900-second-old number the book was struck at. Refusing
    is the same answer the rest of this system already gives an unpriceable
    contract, and the refusal is recorded so a quiet book reads as one.
    """
    cfg = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    struck = NOW - dt.timedelta(seconds=900)
    blind = ChainSnapshot(
        source="cboe_delayed", snapshot_ts=struck, ingest_ts=NOW, spot=356.55,
        quotes=[_quote(MIDDLE, 362.5, "C", 5.95, 6.00),
                _quote(MIDDLE, 350.0, "P", 5.95, 6.00)],
        publisher_stamped=True, underlying_realtime=False,
        underlying_last=356.55)
    assert blind.correction_spot is None, "the fixture still offers a live spot"

    lab = StrategyLab.build(cfg, journal_path=tmp_path / "blind.jsonl", now=NOW)
    lab.run_cycle(build_view(blind, [], now=NOW, chart=_Chart()), now=NOW)

    assert not any(b.portfolio.open_positions for b in lab.books), \
        "a book with no live underlying was priced at its own 900-second spot"
    assert any(r.get("event") == "skip" and r.get("why") == "no_live_spot"
               for r in lab.journal.rows), \
        "a book that goes quiet for this reason must be readable as that"
