"""The intraday exit replay, and the five ways it could invent an edge.

Every test here is named after the mistake it exists to stop. Two of them --
the mid-to-mid fill and the same-bar fill -- would each have manufactured, on
their own, roughly the margin the replay was built to measure.
"""

from __future__ import annotations

import ast
import datetime as dt
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

import tbot.research.intraday_exit_replay as replay_mod
import tbot.risk.exits as live_exits
from tbot.broker.fees import schedule_for
from tbot.config import load_config
from tbot.research.intraday_exit_replay import (
    DATA_END,
    DIVERGENCES,
    RULES_APPLIED,
    RULES_NOT_APPLIED,
    RULES_PARTIALLY_APPLIED,
    ReplayConfig,
    ReplayTrade,
    measure_break_even_floor,
    measure_session_calm,
    replay_cached_sessions,
    replay_session,
    summarise,
)
from tbot.research.metrics import MIN_SAMPLE
from tbot.research.opra_cache import (
    CBBO_HEADER,
    OHLCV_HEADER,
    PRICE_NULL,
    TS_NULL,
    MinuteQuote,
    discover,
)
from tbot.research.opra_symbols import ContractIdentity, FixtureResolver
from tbot.risk.rules import RULES, passes_liquidity
from tests.legacy_friday import LEGACY_FRIDAY

# 2026-09-11 is a Friday and a full session: 13:30-20:00 UTC, 09:30-16:00 ET.
SESSION = dt.date(2026, 9, 11)
OPEN_NS = 1789133460000000000                     # 13:31:00 UTC, the first minute
MIN_NS = 60_000_000_000
SYMBOL = "TSLA260918C00370000"                    # a week out, so no DTE guard fires
PUT = "TSLA260918P00340000"

CFG = ReplayConfig(
    max_cost_per_contract=250.0, min_premium=0.50, max_spread_fraction=0.05,
    min_open_interest=200, max_concurrent_positions=1, max_dte=45,
    profile="test")


def _px(dollars: float | None) -> str:
    return str(PRICE_NULL) if dollars is None else str(round(dollars * 1e9))


def _row(minute: int, iid: int, bid: float | None, ask: float | None,
         bsz: int = 50, asz: int = 50, base: int = OPEN_NS) -> str:
    return (f"{base + minute * MIN_NS},{TS_NULL},193,30,{iid},N,"
            f"{PRICE_NULL},0,192,{_px(bid)},{_px(ask)},"
            f"{0 if bid is None else bsz},{0 if ask is None else asz},24,24")


def _session(tmp_path: Path, rows: list[str], name: str = "s.bin"):
    (tmp_path / name).write_text(CBBO_HEADER + "\n" + "\n".join(rows) + "\n")
    found = [s for s in discover(tmp_path) if s.path.name == name]
    assert found, "the fixture session was not discovered"
    return found[0]


def _ohlcv(tmp_path: Path, bars: list[tuple[dt.datetime, float, float, float, float]],
           name: str = "u.bin") -> Path:
    """An ohlcv-1m fixture. ``ts_event`` is the interval START, prices are 1e-9."""
    rows = [OHLCV_HEADER]
    for at, o, h, lo, c in bars:
        ns = int(at.timestamp() * 1e9)
        rows.append(f"{ns},33,2,16244,{round(o * 1e9)},{round(h * 1e9)},"
                    f"{round(lo * 1e9)},{round(c * 1e9)},100")
    path = tmp_path / name
    path.write_text("\n".join(rows) + "\n")
    return path


def _run(tmp_path, rows, *, symbols=None, config=CFG, name="s.bin"):
    resolver = FixtureResolver.from_symbols(symbols or {1: SYMBOL})
    return replay_session(_session(tmp_path, rows, name), resolver, config=config)


# ------------------------------------------------------ the two fatal fill bugs
def test_the_replay_buys_at_the_ask_and_sells_at_the_bid(tmp_path):
    """A mid-to-mid replay hands back the whole round-trip spread.

    Measured on the affordable two-sided book of the three cached sessions, that
    is a median 16.1%, 18.2% and 20.6% of mid -- several times the margin under
    test, so the replay would report an edge made entirely of spread it never
    paid. So the buy is at the ask, the sell is at the bid, and the net is
    checked against the arithmetic rather than against the mids. The figure is
    measured rather than recalled; see
    ``test_the_mid_to_mid_giveback_is_measured_rather_than_asserted_in_prose``.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.99, 1.01),                    # entry decided here, at the limit it fills at
        _row(1, 1, 0.99, 1.01),                    # BUY fills at 1.01, the ask
        _row(2, 1, 1.60, 1.64),                    # +60% on the mid -> TARGET
        _row(3, 1, 1.55, 1.59),                    # SELL fills at 1.55, the bid
    ])
    trade, = result.trades
    assert trade.entry_ask == pytest.approx(1.01)
    assert trade.exit_bid == pytest.approx(1.55)
    assert trade.entry_mid == pytest.approx(1.00)  # the mid is recorded ...
    assert trade.exit_mid == pytest.approx(1.57)   # ... but never filled at
    fees = (schedule_for(SESSION).buy_fees(1)
            + schedule_for(SESSION).sell_fees(1, 155.0))
    assert trade.pnl == pytest.approx((1.55 - 1.01) * 100.0 - fees)
    # What a mid-to-mid replay would have reported instead, and why it matters:
    assert trade.gross_pnl == pytest.approx(57.0)          # 1.57 - 1.00, mid to mid
    assert trade.friction == pytest.approx(1.0 + 2.0)      # the two half spreads
    assert trade.pnl == pytest.approx(trade.gross_pnl - trade.friction - fees)
    assert trade.pnl < trade.gross_pnl - 2.0


def test_a_decision_on_this_minute_never_fills_on_this_minute(tmp_path):
    """Same-bar fills are the most common way a backtest invents an edge.

    And they are especially flattering here, because the exits are triggered by
    the very prices they would fill at: a TARGET recognised on a 1.60 bid and
    filled on that same 1.60 bid books the best price of the move, every time.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.99, 1.01),
        _row(1, 1, 0.99, 1.01),
        _row(2, 1, 1.60, 1.64),                    # the target is SEEN here ...
        _row(3, 1, 1.55, 1.59),                    # ... and FILLED here
    ])
    trade, = result.trades
    entry_minute = dt.datetime(2026, 9, 11, 13, 32, tzinfo=dt.UTC)
    assert trade.opened_at == entry_minute         # not 13:31, when it was decided
    assert trade.closed_at == entry_minute + dt.timedelta(minutes=2)
    assert trade.exit_bid == pytest.approx(1.55)   # not 1.60, the trigger bar's bid
    assert trade.held_minutes == pytest.approx(2.0)


# ---------------------------------------------------- it is the live decision
def test_the_replay_calls_the_live_should_exit_rather_than_a_copy_of_it(tmp_path):
    """A re-implementation would only ever test the re-implementation.

    Two halves: the name the replay calls is the very object
    ``tbot.risk.exits.should_exit``, and it is actually reached on a run.
    """
    assert replay_mod.should_exit is live_exits.should_exit
    assert replay_mod.sellable_mark is live_exits.sellable_mark
    assert replay_mod.too_late_to_open is live_exits.too_late_to_open

    calls = []
    real = live_exits.should_exit

    def spy(**kwargs):
        calls.append(kwargs)
        return real(**kwargs)

    original = replay_mod.should_exit
    replay_mod.should_exit = spy
    try:
        _run(tmp_path, [
            _row(0, 1, 0.99, 1.01),
            _row(1, 1, 0.99, 1.01),
            _row(2, 1, 1.60, 1.64),
            _row(3, 1, 1.55, 1.59),
        ])
    finally:
        replay_mod.should_exit = original

    assert calls, "should_exit was never reached"
    first = calls[0]
    assert first["entry_price"] == pytest.approx(1.01)   # the ask that filled
    assert first["theta"] is None                        # cbbo-1m has no greeks
    assert first["expiry"] == dt.date(2026, 9, 18)
    assert first["occ_symbol"] == SYMBOL
    assert first["now"].tzinfo is not None


def test_the_stop_is_measured_on_a_price_the_position_can_be_sold_at(tmp_path):
    """The live rule stops on the bid, not the mid, and so must the replay.

    Measuring the stop on the mid would let a position through at a realised
    -50.9%, which is the rule missing its own number in the one direction that
    costs money.
    """
    # mid 0.53 is -47.5% on a 1.01 entry; the bid at 0.48 is -52.5%.
    result = _run(tmp_path, [
        _row(0, 1, 0.99, 1.01),
        _row(1, 1, 0.99, 1.01),
        _row(2, 1, 0.48, 0.58),
        _row(3, 1, 0.47, 0.57),
    ])
    trade, = result.trades
    assert trade.exit_reason == "stop"
    assert "on the bid" in trade.exit_detail


def test_the_session_end_flatten_leaves_nothing_held_overnight(tmp_path):
    """Nothing in this universe is carried overnight, live or here."""
    # Minute 0 is 13:31 UTC = 09:31 ET, so minute 364 is 19:35 UTC = 15:35 ET:
    # inside the session, outside the 15:40 flatten window, and past the 15:39
    # gate `too_late_to_open` closes entries at.
    at = 364
    result = _run(tmp_path, [
        _row(at, 1, 0.98, 1.00),                    # decided 15:35 ET
        *[_row(at + i, 1, 0.99, 1.01) for i in range(1, 8)],   # through 15:42
    ])
    trade, = result.trades
    assert trade.exit_reason == "session_end"
    assert result.unclosed == 0
    assert trade.closed_at.astimezone(live_exits.ET).hour == 15
    assert trade.closed_at.astimezone(live_exits.ET).minute <= 41


def test_an_exit_with_no_bid_to_sell_into_is_not_booked_as_a_fill(tmp_path):
    """Live records "no quote to sell against" and tries again next cycle.

    Booking the sale anyway -- at the last bid, at the mid, at anything -- would
    be a P&L for a trade that did not happen, on exactly the contracts whose
    market has gone away.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.99, 1.01),
        _row(1, 1, 0.99, 1.01),
        _row(2, 1, None, 1.05),                     # no mid -> UNPRICEABLE
        _row(3, 1, None, 1.05),                     # still nothing to sell into
        _row(4, 1, 0.90, 0.94),                     # the bid comes back
    ])
    trade, = result.trades
    assert trade.exit_reason == "unpriceable"
    assert result.unfilled_exit_minutes == 1
    assert trade.exit_bid == pytest.approx(0.90)
    assert trade.closed_at == dt.datetime(2026, 9, 11, 13, 35, tzinfo=dt.UTC)


# --------------------------------- the live gates, and what is honestly absent
def test_the_absent_open_interest_is_never_a_value_that_passes_the_live_floor(
        tmp_path):
    """cbbo-1m publishes no open interest, and the replay used to invent one.

    The invented value was ``float(cfg.min_open_interest)`` -- the single number
    in the whole range that is guaranteed to clear ``open_interest >=
    min_open_interest``. Missing data became invented data, in the optimistic
    direction, fed straight into a live predicate, and every contract then read
    downstream as one whose open interest had been checked and found sufficient.

    What is correct is to remove the term, not to meet it: the quote carries the
    absent-data zero ``OptionQuote`` already uses for a source that publishes
    none, it travels with ``open_interest_known=False``, and the floor is
    dropped on the *config* side where "this check did not run" is what it
    means. The consequence -- the universe is UNFILTERED on open interest and is
    wider than the live bot's -- is stated on every result rather than hidden.
    """
    at = dt.datetime(2026, 9, 11, 14, tzinfo=dt.UTC)
    minute = MinuteQuote(instrument_id=1, minute_close=at, bid=0.98, ask=1.00,
                         bid_size=50, ask_size=50)
    quote = replay_mod._recorded_quote(
        minute,
        ContractIdentity.from_symbol(1, SYMBOL, provenance="fixture"))

    # Absent, and absent in the direction that FAILS the live floor.
    assert quote.open_interest == 0.0
    assert quote.open_interest_known is False
    assert quote.open_interest < CFG.min_open_interest
    assert not passes_liquidity(quote, {"min_premium": CFG.min_premium,
                                        "max_spread_fraction": CFG.max_spread_fraction,
                                        "min_open_interest": CFG.min_open_interest}), (
        "the absent open interest must not clear the live floor")

    # And the universe is still built, because the floor was removed rather
    # than met. A replay that refused every contract would have measured
    # nothing at all.
    assert replay_mod._price_eligible(minute, CFG)

    # The exact mistake, pinned structurally: no `open_interest=` keyword
    # anywhere in this module may be fed from `min_open_interest`.
    tree = ast.parse(Path(replay_mod.__file__).read_text())
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for kw in node.keywords:
            if kw.arg != "open_interest":
                continue
            names = {n.id for n in ast.walk(kw.value) if isinstance(n, ast.Name)}
            attrs = {n.attr for n in ast.walk(kw.value) if isinstance(n, ast.Attribute)}
            assert "min_open_interest" not in (names | attrs), (
                "open_interest is being synthesised from the floor it is "
                "tested against, which is the one value guaranteed to pass")

    # And a reader is told the check did not run, rather than left to believe
    # it passed.
    oi = [d for d in DIVERGENCES if "open interest" in d]
    assert len(oi) == 1, DIVERGENCES
    assert "UNFILTERED" in oi[0]
    assert "NOT applied" in oi[0]


def test_the_divergence_list_cannot_drift_out_of_sync_with_the_gates_that_run():
    """DIVERGENCES said seven while the code applied four.

    It claimed to list "every place this replay knowingly differs from the live
    path" and named seven, while the replay applied R3's premium and spread
    terms, R13 through ``can_submit_order``, a hand-copied R18 tenor floor and
    an affordability cap -- and never called ``tbot.risk.rules.evaluate`` at
    all. R1, R2, R5, R6, R7, R9, R11, R14, R15, R16 and R17 were absent and
    none of the eleven was disclosed.

    A hand-written list beside the code is the drift. This one is built from a
    declared ledger of every rule in ``tbot.risk.rules.RULES``, and this test is
    what fails the build when a nineteenth rule is added and nobody decides
    which side of the line it falls on.
    """
    declared = set(RULES_APPLIED) | {g.rule for g in replay_mod._GATE_NOTES}
    live = {f.__name__ for f in RULES}
    assert declared == live, (
        f"undeclared: {sorted(live - declared)}; "
        f"declared but not a live rule: {sorted(declared - live)}")

    # Applied, partially applied and not applied are three disjoint sets.
    partial = {g.rule for g in replay_mod._GATE_NOTES if g.kind == "partial"}
    skipped = {g.rule for g in replay_mod._GATE_NOTES if g.kind == "skipped"}
    assert set(RULES_APPLIED) & (partial | skipped) == set()
    assert partial & skipped == set()

    # The rules handed to `evaluate` are the LIVE functions, not copies, and in
    # the live order.
    assert all(f in RULES for f in replay_mod._RULES_RUN)
    assert list(replay_mod._RULES_RUN) == [
        f for f in RULES if f in replay_mod._RULES_RUN], "the live order is lost"
    run = {f.__name__ for f in replay_mod._RULES_RUN}
    assert run == set(RULES_APPLIED) | {g.rule for g in replay_mod._GATE_NOTES if g.run}

    # Every rule that is not applied in full is named in the divergence list,
    # by its reason code, with a reason.
    joined = " ".join(DIVERGENCES)
    for code, note in {**RULES_PARTIALLY_APPLIED, **RULES_NOT_APPLIED}.items():
        assert note in joined, f"{code} is not disclosed in DIVERGENCES"
        assert note.startswith(code), note
        assert "NOT applied" in note or "can never refuse" in note, note
    # And nothing claims to be applied and disclosed as absent at the same time.
    for code in RULES_PARTIALLY_APPLIED.keys() | RULES_NOT_APPLIED.keys():
        assert code not in {n.upper()[:3] for n in RULES_APPLIED}


def test_the_divergence_notes_quote_thresholds_they_read_rather_than_retype():
    """R4's own docstring is the precedent, and it is the worst kind of drift.

    It described the band as "0.40 and 0.65" for months after the configuration
    had been widened to 0.08, so a reader checking the rule was told the wrong
    thing by the rule itself. A divergence note is read by exactly the person
    who cannot check it against the code, so every threshold one quotes is
    formatted in from the run's configuration -- and the module-level texts,
    which have no run, are rendered through the SAME function with _SHIPPED fed
    in as a configuration rather than formatted separately.

    This test is what keeps _SHIPPED honest against the file the bot runs on.
    """
    live = load_config()
    from_config = {
        "min_oi": live["min_open_interest"],
        "delta_lo": live["single_leg_delta_min"],
        "delta_hi": live["single_leg_delta_max"],
        "chain_s": live["max_chain_staleness_s"],
        "lag_s": live["max_underlying_staleness_s"],
    }
    assert from_config == replay_mod._SHIPPED, (
        "the shipped thresholds in the divergence texts no longer match config")

    # Nothing is left unrendered, and nothing rendered as a missing key.
    for note in (*DIVERGENCES, *RULES_PARTIALLY_APPLIED.values(),
                 *RULES_NOT_APPLIED.values()):
        assert "{" not in note and "}" not in note, note
        assert "(?-?)" not in note and "?s" not in note, note

    # And a run's own figures reach its own notes: a replay configured with a
    # different floor says that floor, not the shipped one.
    other = replace(CFG, min_open_interest=7)
    assert "floor of 7 is NOT applied" in " ".join(
        replay_mod._divergences(other))
    assert f"floor of {live['min_open_interest']} is NOT applied" in " ".join(
        DIVERGENCES)

    # Every OTHER threshold a note quotes, the same way, and this is the half
    # that was missing. The two assertions above pin `min_open_interest` alone,
    # and the three thresholds they do not reach are exactly the ones the
    # precedent is about: R4's band retyped as "0.40-0.65" -- the literal R4's
    # own docstring carried for months -- rendered a note that told the reader
    # the wrong band while the whole suite stayed green, because a hard-coded
    # number leaves no `{}` behind for the brace check above to catch. A run
    # configured away from the shipped figures must say ITS figures.
    moved = replay_mod.ReplayConfig.from_live_config({
        "capital": 1000.0, "max_cost_per_contract": 250.0, "min_premium": 0.5,
        "max_spread_fraction": 0.05, "min_open_interest": 7,
        "max_concurrent_positions": 1, "max_dte": 45, "cycle_seconds": 60,
        "single_leg_delta_min": 0.33, "single_leg_delta_max": 0.77,
        "max_chain_staleness_s": 4242, "max_underlying_staleness_s": 77,
        "profile": "test"})
    moved_notes = " ".join(replay_mod._divergences(moved))
    assert "delta band (0.33-0.77)" in moved_notes, (
        "R4's band is retyped into the note rather than read from the run")
    assert "(4242s chain, 77s relative lag)" in moved_notes, (
        "R9's staleness bounds are retyped into the note")
    # And the shipped notes carry the shipped figures, not some third set.
    shipped_notes = " ".join(DIVERGENCES)
    assert (f"delta band ({live['single_leg_delta_min']}-"
            f"{live['single_leg_delta_max']})") in shipped_notes
    assert (f"({live['max_chain_staleness_s']}s chain, "
            f"{live['max_underlying_staleness_s']}s relative lag)"
            ) in shipped_notes


def test_the_live_risk_rules_refuse_candidates_rather_than_being_skipped(tmp_path):
    """R7 is the gate CLAUDE.md calls "cost gates everything", and it was absent.

    So were R1, R2, R5, R6, R9, R11, R14, R15, R16 and R17. This is the
    behavioural half of the ledger test above: the rules are not merely declared
    as applied, they are reached, they refuse, and the refusal is counted on the
    result under its own reason code.

    A $250 contract against a $1,000 float is exactly 25% of capital, which R2
    allows -- and a second one on the same minute is not, once the first is
    carried. Absent that, four positions each inside the 25% cap committed 88%
    of the account.
    """
    cfg = ReplayConfig.from_live_config(
        {"capital": 1000.0, "max_cost_per_contract": 250.0, "min_premium": 0.5,
         "max_spread_fraction": 0.05, "min_open_interest": 200,
         "max_concurrent_positions": 5, "max_dte": 45, "cycle_seconds": 60,
         "max_position_fraction": 0.25, "profile": "test"})
    rows = []
    for minute in range(4):
        for iid in range(1, 6):
            rows.append(_row(minute, iid, 2.48, 2.50))     # $250 each
    result = _run(tmp_path, rows, config=cfg, symbols={
        1: SYMBOL, 2: PUT, 3: "TSLA260918C00380000",
        4: "TSLA260918P00330000", 5: "TSLA260918C00390000"})

    assert result.risk_refusals, "no live rule refused anything; none ran"
    # The whole float cannot be committed in one minute.
    by_minute: dict = {}
    for t in result.trades:
        by_minute.setdefault(t.opened_at, []).append(t)
    for minute, opened in by_minute.items():
        debit = sum(t.entry_ask * 100.0 * t.contracts for t in opened)
        assert debit <= cfg.capital, (
            f"{len(opened)} positions costing ${debit:,.0f} opened on {minute} "
            f"against a ${cfg.capital:,.0f} float")


def test_account_state_is_recomputed_for_every_candidate_not_once_per_minute(
        tmp_path):
    """A single snapshot per tick let six orders through on a budget for fewer.

    Live gets this for free: it fills before it looks at the next candidate. A
    replay that decides a whole minute at once has to carry what this minute has
    already committed, and not carrying it is how five $250 positions open
    against a $1,000 float with no cash check between them.
    """
    cfg = ReplayConfig.from_live_config(
        {"capital": 1000.0, "max_cost_per_contract": 250.0, "min_premium": 0.5,
         "max_spread_fraction": 0.05, "min_open_interest": 200,
         "max_concurrent_positions": 5, "max_dte": 45, "cycle_seconds": 60,
         "profile": "test"})
    book = replay_mod._ReplayBook.opened(cfg)
    at = dt.datetime(2026, 9, 11, 14, tzinfo=dt.UTC)

    clean = book.account_state(at, {})
    assert clean.cash == pytest.approx(1000.0)
    assert clean.open_positions == 0

    # Three candidates already decided this minute, none of them filled yet.
    committed = {SYMBOL: 250.0, PUT: 250.0, "TSLA260918C00380000": 250.0}
    provisional = book.account_state(at, {}, committed=committed)
    assert provisional.cash == pytest.approx(250.0), (
        "the account state does not carry what this minute already committed")
    assert provisional.buying_power == pytest.approx(250.0)
    assert provisional.open_positions == 3
    assert provisional.trades_today == 3
    assert provisional.spent_today == pytest.approx(750.0)

    # A fourth and a fifth cannot both fit, and buying power never goes negative.
    committed["TSLA260918P00330000"] = 250.0
    fourth = book.account_state(at, {}, committed=committed)
    assert fourth.cash == pytest.approx(0.0)
    committed["TSLA260918C00390000"] = 250.0
    fifth = book.account_state(at, {}, committed=committed)
    assert fifth.cash == pytest.approx(-250.0)
    assert fifth.buying_power == 0.0, "buying power is clamped, as live clamps it"


def test_the_break_even_table_and_the_replay_rank_on_the_same_predicate(tmp_path):
    """Two copies of a predicate drift, and these two already had.

    ``measure_break_even_floor`` re-implemented R3's premium and spread tests
    inline and omitted the displayed-size checks ``_eligible`` applies beside
    them, so a contract-minute quoting a bid and an ask with ZERO SIZE ON BOTH
    SIDES was counted into a table whose parenthetical called the universe
    two-sided and sized. On the three cached sessions the two universes turn out
    identical to the row, so no published figure moved; the description not
    matching the code is the defect.
    """
    floor = measure_break_even_floor(
        _session(tmp_path, [_row(0, 1, 0.98, 1.00, bsz=0, asz=0),
                            _row(1, 1, 0.98, 1.00, bsz=0, asz=0)]),
        config=CFG)
    assert floor.eligible_contract_minutes == 0, (
        "a quote with no displayed size on either side is not a sized universe")
    assert floor.p50 is None

    # One side sized is still not both sides sized.
    half = measure_break_even_floor(
        _session(tmp_path, [_row(0, 1, 0.98, 1.00, bsz=0, asz=50)],
                 name="half.bin"),
        config=CFG)
    assert half.eligible_contract_minutes == 0

    # And the table's universe is the replay's, function for function.
    src = Path(replay_mod.__file__).read_text()
    body = src[src.index("def measure_break_even_floor"):]
    assert "_price_eligible(q, cfg)" in body
    assert "min_premium" not in body.split("return BreakEvenFloor")[0].replace(
        "cfg.min_premium", ""), "the premium test has been re-implemented inline"


def test_the_tenor_floor_is_r18s_rather_than_a_literal_copy_of_it(tmp_path):
    """``tenor_floor: int = 1`` was a hand-copied rule, and R18 is the rule.

    A copy reads correct on both sides right up to the day one of them moves.
    R18 refuses the 0DTE buy itself, so there is nothing left to copy -- and the
    copy is gone from ``ReplayConfig``.
    """
    assert not hasattr(ReplayConfig, "tenor_floor")
    assert "tenor_floor" not in ReplayConfig.__dataclass_fields__
    assert "r18_no_zero_dte_premium" in RULES_APPLIED
    assert any(f.__name__ == "r18_no_zero_dte_premium"
               for f in replay_mod._RULES_RUN)

    # A contract expiring on the session date is refused, and it is R18 that
    # refuses it -- not a number this module chose.
    same_day = "TSLA260911C00370000"                 # expires 2026-09-11
    rows = [_row(m, 1, 0.98, 1.00) for m in range(4)]
    result = _run(tmp_path, rows, symbols={1: same_day})
    assert result.trades == []
    assert result.risk_refusals.get("R18", 0) > 0, result.risk_refusals


# ------------------------------- the recording running out is not a decision
def test_the_end_of_data_flatten_never_sells_on_the_minute_the_buy_filled(
        tmp_path):
    """A two-row recording force-closed a position on its own entry minute.

    Reproduced by the reviewer: "opened 13:32 closed 13:32 held_min 0.0
    entry_ask 1.01 exit_bid 0.99 reason data_end". The entry ask and the exit
    bid came out of ONE quote, which is the same-bar fill this whole module is
    arranged to prevent, and it contradicted _FILL_FLOOR -- printed with every
    result -- which states that the shortest possible round trip here is two
    minutes.

    A position the recording outlived is not a round trip. It is reported as
    never closed, which is what it is.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.99, 1.01),                     # entry decided here
        _row(1, 1, 0.99, 1.01),                     # BUY fills -- and the file ends
    ])
    assert result.trades == [], (
        "a position bought on the last recorded minute was sold on it")
    assert result.unclosed == 1
    # The invariant, stated as the invariant rather than as this one case.
    assert all(t.held_minutes >= 1.0 for t in result.trades)
    assert all(t.closed_at > t.opened_at for t in result.trades)


def test_a_data_end_close_is_not_counted_as_a_win_or_a_loss(tmp_path):
    """"The recording ran out" is not a decision the exit ladder made.

    Counting one as a win measures the length of a download. It is still shown,
    because a run that silently dropped it would be hiding a trade it took --
    so it is reported in its own two fields and excluded from the win rate, the
    break-even and the margin.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.99, 1.01),
        _row(1, 1, 0.99, 1.01),                     # BUY at 1.01
        _row(2, 1, 1.16, 1.24),                     # up, but under the 50% target -- the file ends here
    ])
    trade, = result.trades
    assert trade.exit_reason == DATA_END
    assert trade.held_minutes == pytest.approx(1.0)
    assert trade.pnl > 10.0                          # a healthy win, on paper

    report = summarise(result.trades, sessions=(SESSION,), config=CFG)
    assert report.n_trades == 0
    assert report.wins == 0 and report.losses == 0
    assert report.total_pnl == pytest.approx(0.0)
    # Shown, not dropped.
    assert report.data_end_trades == 1
    assert report.data_end_pnl == pytest.approx(trade.pnl)
    assert "EXCLUDED" in report.summary()
    assert any("data_end" in d for d in DIVERGENCES)


# ----------------------------- an exit is re-decided, never carried forward
def test_an_exit_that_could_not_fill_does_not_keep_its_original_reason(tmp_path):
    """Live re-runs should_exit every cycle; a replay that carries one cannot.

    When an exit could not fill -- no bid, no mid -- the position stayed in
    ``pending_exit`` and was then EXCLUDED from further should_exit calls by
    ``if pos.opened_at >= minute or iid in pending_exit: continue``. Minutes
    later, when a bid returned, it was sold under the ORIGINAL reason and the
    ORIGINAL detail, whatever the live rules would say by then.

    Here the stop fires at 0.48 on 13:33, the market goes one-sided on 13:34 so
    nothing can be sold, and by 13:35 the contract is quoting 1.60 -- a 59%
    WIN. The carried decision would book that win and label it "stop", with a
    detail describing a price two minutes stale. The fresh decision, taken on
    13:34 against a market with no mid, is UNPRICEABLE.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.99, 1.01),
        _row(1, 1, 0.99, 1.01),                     # BUY at 1.01
        _row(2, 1, 0.48, 0.52),                     # -52% on the bid -> STOP
        _row(3, 1, None, 1.05),                     # no bid: the exit cannot fill
        _row(4, 1, 1.60, 1.64),                     # and the market comes back up
    ])
    trade, = result.trades
    assert result.unfilled_exit_minutes == 1
    assert trade.exit_bid == pytest.approx(1.60)
    assert trade.pnl > 50.0                          # it really is a win
    assert trade.exit_reason != "stop", (
        "a stale stop was carried across a minute it could not fill and used "
        "to label a 59% win")
    assert trade.exit_reason == "unpriceable"
    assert "0.48" not in trade.exit_detail


def test_every_open_position_is_put_to_should_exit_on_every_minute(tmp_path):
    """The structural half of the same defect: live decides every cycle.

    A position with a working exit was skipped entirely, so the replay could
    not return HOLD and withdraw one the way live does. Counting the calls is
    what pins it -- the behavioural test above only sees the reason that
    survived.
    """
    seen: list[tuple[dt.datetime, str]] = []
    real = replay_mod.should_exit

    def counting(**kw):
        seen.append((kw["now"], kw["occ_symbol"]))
        return real(**kw)

    replay_mod.should_exit = counting
    try:
        result = _run(tmp_path, [
            _row(0, 1, 0.99, 1.01),
            _row(1, 1, 0.99, 1.01),                 # BUY fills on 13:32
            _row(2, 1, 0.48, 0.52),                 # STOP decided on 13:33
            _row(3, 1, None, 1.05),                 # no fill -- and re-decided
            _row(4, 1, 1.60, 1.64),
        ])
    finally:
        replay_mod.should_exit = real

    assert len(result.trades) == 1
    minutes = [m for m, _ in seen]
    base = dt.datetime(2026, 9, 11, 13, 31, tzinfo=dt.UTC)
    # Every minute the position was open and had not just been bought: 13:33
    # and 13:34. 13:34 is the one the pending-exit short circuit skipped, and
    # it is the decision the sale is made under. There is no 13:35 call because
    # the sale fills at the top of that minute, before any decision is taken --
    # which is the T+1 rule, not the defect.
    assert minutes == [base + dt.timedelta(minutes=i) for i in (2, 3)], minutes
    assert result.trades[0].closed_at == base + dt.timedelta(minutes=4)


# ------------------------------------------------------- what may be bought
def test_hard_constraints_are_applied_before_ranking_not_after(tmp_path):
    """Ranking first put contracts the account could never afford at the top.

    Instrument 2 has the tighter spread and would win any ranking; it costs
    $300 against a $250 cap. It must never appear, and the affordable one must.
    """
    rows = []
    for minute in range(4):
        rows.append(_row(minute, 1, 0.98, 1.00))    # $100, 2.0% spread
        rows.append(_row(minute, 2, 2.99, 3.00))    # $300, 0.3% spread
    result = _run(tmp_path, rows, symbols={1: SYMBOL, 2: PUT})
    assert {t.instrument_id for t in result.trades} == {1}


def test_an_unidentified_contract_is_never_a_backtest_row(tmp_path):
    """4,982 instrument ids and a map that covers some of them.

    The uncovered ones are dropped and counted, never traded under a guessed
    identity and never quietly ignored.
    """
    rows = []
    for minute in range(4):
        rows.append(_row(minute, 1, 0.98, 1.00))
        rows.append(_row(minute, 99, 0.98, 1.00))
    result = _run(tmp_path, rows, symbols={1: SYMBOL})
    assert result.unresolved_contracts == 1
    assert result.resolved_contracts == 1
    assert all(t.instrument_id == 1 for t in result.trades)


def test_a_contract_with_no_two_sided_market_is_never_bought(tmp_path):
    result = _run(tmp_path, [
        _row(0, 1, None, 1.00),
        _row(1, 1, None, 1.00),
        _row(2, 1, None, 1.00),
    ])
    assert result.trades == []
    assert result.entry_candidates == 0


def test_the_overlap_is_read_from_the_live_config_not_chosen(tmp_path):
    """"How many positions at once" is a live setting, and prod clamps it to 1.

    Picking whatever suited the replay would make the result a statement about
    the replay's own book rather than about the bot's.
    """
    # (the day's trade count is the nine FRIDAY-MODE settings' business: at one a day the book
    # could never hold three, so it is stated at the 15 this test was written under)
    cfg = ReplayConfig.from_live_config(
        {**LEGACY_FRIDAY,
         "max_cost_per_contract": 250.0, "min_premium": 0.5,
         "max_spread_fraction": 0.05, "min_open_interest": 200,
         "max_concurrent_positions": 3, "max_dte": 45, "cycle_seconds": 60,
         "profile": "paper"})
    assert cfg.max_concurrent_positions == 3
    assert cfg.entry_stride_minutes == 1
    assert cfg.as_dict()["profile"] == "paper"
    # The cap is enforced TWICE -- by this replay's own book and by the live
    # R15, which reads it out of the rule config -- so the two have to be the
    # same number. Laying it over the live configuration is what makes them so.
    # CFG is the case that proves it: it names 1 while the live file names
    # something else, and without the overlay the book would hold 1 while R15
    # governed by the file. Two overlap limits disagreeing inside one run is
    # the drift this module keeps testing for elsewhere.
    assert CFG.max_concurrent_positions == 1
    assert CFG.live["max_concurrent_positions"] != 1, (
        "this assertion only means something while the live file disagrees")
    assert CFG.rule_config()["max_concurrent_positions"] == 1
    assert cfg.rule_config()["max_concurrent_positions"] == 3

    symbols = {1: SYMBOL, 2: PUT, 3: "TSLA260918C00380000",
               4: "TSLA260918P00330000"}
    rows = []
    for minute in range(80):
        for iid in symbols:
            rows.append(_row(minute, iid, 0.98, 1.00))

    # The old assertion here was `len(result.trades) <= 3 or len(opened) > 1`,
    # which is true of almost any run and passes with the cap ignored entirely.
    # What the cap means is how many positions are open AT ONCE, so that is
    # what is measured -- and it is measured at two different caps, so a run
    # that ignored the setting would produce the same number twice.
    def peak(result) -> int:
        edges = sorted(
            [(t.opened_at, 1) for t in result.trades]
            + [(t.closed_at, -1) for t in result.trades])
        held = best = 0
        for _at, delta in edges:
            held += delta
            best = max(best, held)
        return best

    three = _run(tmp_path, rows, config=cfg, symbols=symbols)
    assert peak(three) == 3, f"cap 3 held {peak(three)} at once"

    one = _run(tmp_path, rows, symbols=symbols, name="one.bin",
               config=ReplayConfig.from_live_config(
                   {**{k: v for k, v in cfg.live.items()},
                    "max_concurrent_positions": 1}))
    assert peak(one) == 1, f"cap 1 held {peak(one)} at once"
    assert len(one.trades) < len(three.trades), (
        "the overlap cap changed and the book did not, so it is not being read")


# ------------------------------------------------------------------- costs
def test_fees_are_the_measured_rate_not_the_old_one(tmp_path):
    """$0.0575 a contract on the buy, not $0.0375.

    $0.025 OCC plus $0.0125 ORF plus the $0.0200 the one measured account was
    actually debited beyond them. The old figure omitted the last term and
    understated the bill by a third.
    """
    sched = schedule_for(SESSION)
    assert sched.buy_fees(1) == pytest.approx(0.0575)
    assert sched.buy_fees(1) != pytest.approx(0.0375)

    result = _run(tmp_path, [
        _row(0, 1, 0.99, 1.01),
        _row(1, 1, 0.99, 1.01),
        _row(2, 1, 1.60, 1.64),
        _row(3, 1, 1.55, 1.59),
    ])
    trade, = result.trades
    assert trade.fees == pytest.approx(0.0575 + sched.sell_fees(1, 155.0))
    assert trade.fees > 0.11


def test_the_break_even_floor_needs_no_contract_identity_at_all(tmp_path):
    """``loss / (win + loss)`` is two prices, so it is the one thing the cache
    can answer.

    A $1.00 ask, a $0.02 spread (so a $1.00 exit half-spread) and the round-trip
    fees give ``win = 0.5*100 - 1.0 - fees`` and ``loss = 0.5*100 + fees`` at the
    shipped 0.5/0.5 geometry, so the break-even is ``loss / (win + loss))``. Only
    the EXIT half-spread is an extra cost -- the entry half is already inside the
    $1.00 ask this is measured from.
    """
    floor = measure_break_even_floor(
        _session(tmp_path, [_row(0, 1, 0.98, 1.00), _row(1, 1, 0.98, 1.00)]),
        config=CFG)
    assert floor.eligible_contract_minutes == 2
    assert floor.distinct_eligible_contracts == 1
    fees = schedule_for(SESSION).buy_fees(1) + schedule_for(SESSION).sell_fees(1, 100.0)
    win = 0.5 * 100.0 - 1.0 - fees
    loss = 0.5 * 100.0 + fees
    assert floor.p50 == pytest.approx(loss / (win + loss))
    assert 0.50 < floor.p50 < 0.51


def test_the_mid_to_mid_giveback_is_measured_rather_than_asserted_in_prose(
        tmp_path):
    """"A mid-to-mid replay hands back a median 14% of mid" had nothing behind it.

    It was the justification for the single most important property of this
    module -- filling at the ask and the bid rather than the mid -- and it
    appeared only in a docstring, with no measurement anywhere on disk and no
    way for a reader to check it. A figure quoted to justify a design decision
    has to be computed by the code that makes the decision.

    It is now ``BreakEvenFloor.affordable_spread_p50``, measured over the
    affordable two-sided book, printed by ``describe()`` on every run, and
    reported beside the narrower number for the universe the replay actually
    ranks. On the three cached sessions: 16.1%, 18.2% and 20.6% of mid over
    461,009 / 461,686 / 449,151 affordable contract-minutes, against 3.0%, 3.1%
    and 3.1% over the eligible ones.
    """
    # Three affordable contract-minutes at 2%, 10% and 20% of mid. Only the
    # first clears the 5% spread cap, so the two medians must differ.
    floor = measure_break_even_floor(
        _session(tmp_path, [_row(0, 1, 0.98, 1.00),      # 2.0% of 0.99
                            _row(0, 2, 0.95, 1.05),      # 10.0% of 1.00
                            _row(0, 3, 0.90, 1.10)]),    # 20.0% of 1.00
        config=CFG)
    assert floor.affordable_contract_minutes == 3
    assert floor.affordable_spread_p50 == pytest.approx(0.10)
    assert floor.eligible_contract_minutes == 1
    assert floor.eligible_spread_p50 == pytest.approx(0.02 / 0.99, rel=1e-6)
    assert floor.affordable_spread_p50 > floor.eligible_spread_p50

    # And a reader sees the measurement, not a recalled number.
    text = floor.describe()
    assert "10.0% of mid" in text
    assert "3 affordable contract-minutes" in text
    # The module docstring may not state the figure; it must cite the thing
    # that computes it. The old sentence asserted "which on the affordable TSLA
    # book is a median 14% of mid" as a fact of the world.
    doc = Path(replay_mod.__file__).read_text().split('"""', 2)[1]
    assert "is a median 14% of mid" not in doc, (
        "the unmeasured figure is back as a claim")
    assert "affordable_spread_p50" in doc, (
        "the docstring quotes a spread figure without naming what measures it")
    assert "**Measured**" in doc


def test_the_run_prints_its_unfilled_exits_and_its_anomalies(tmp_path, capsys):
    """"0 unfilled exits" and "0 anomalies" were in the report and not the output.

    Both were true, and neither was printed by scripts/replay_exit_edge.py, so
    the only way to learn either was to instrument the code. A gate that is
    applied and never fires and a gate that is not applied at all look identical
    in a result that does not print its counts -- and zero is a result, while an
    absent line is not.
    """
    import importlib.util
    script = Path(replay_mod.__file__).parents[3] / "scripts" / "replay_exit_edge.py"
    spec = importlib.util.spec_from_file_location("replay_exit_edge", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    _session(tmp_path, [_row(0, 1, 0.98, 1.00), _row(1, 1, 0.99, 1.01),
                        _row(2, 1, 1.60, 1.64), _row(3, 1, 1.55, 1.59)])
    _ohlcv(tmp_path, [(dt.datetime(2026, 9, 11, 13, 30, tzinfo=dt.UTC),
                       100.0, 102.0, 99.0, 101.0)])
    code = mod.main(["--cache", str(tmp_path),
                     "--prove-pipeline-with-fixture-identity"])
    assert code == 3, "a fixture-identity run must never exit zero"
    out = capsys.readouterr().out

    assert "0 exit minute(s) with no bid to sell into" in out
    assert "0 anomalies" in out
    assert "unfilled exit minutes" in out          # the per-session line too
    assert "no live risk rule refused a candidate" in out or "risk refusals" in out
    # The universe is unfiltered on open interest, and the header says so.
    assert "UNFILTERED on open interest" in out
    # And the divergence banner counts the gates rather than asserting a number.
    assert f"{len(RULES_APPLIED)} live rules ARE applied in full" in out
    assert f"{len(RULES_PARTIALLY_APPLIED)} in part" in out
    assert f"{len(RULES_NOT_APPLIED)} not at all" in out
    assert "mid-to-mid giveback: median bid-ask" in out
    # And what kind of day it was, before any result measured on it.
    assert "WHAT KIND OF DAYS THESE WERE" in out
    assert "intraday range 3.00% of the open" in out


def test_how_quiet_the_sample_days_were_is_measured_not_recalled(tmp_path):
    """"A quiet fortnight" is an impression until something computes it.

    The three cached sessions are the quietest quartile of the 501 that end
    them -- 1.94%, 2.32% and 2.83% of the open, at the 6th, 14th and 24th
    percentile against a median of 3.73%, all three finishing within 0.6% of
    their open. That is the single largest qualification on every number this
    module produces, so it is measured by code and printed with the run, the
    same standard the mid-to-mid giveback is now held to.
    """
    day = dt.datetime(2026, 9, 11, 13, 30, tzinfo=dt.UTC)     # 09:30 ET
    calm = measure_session_calm(
        [dt.date(2026, 9, 11)],
        _ohlcv(tmp_path, [(day, 100.0, 102.0, 99.0, 101.0),
                          (day + dt.timedelta(minutes=1), 101.0, 103.0,
                           100.0, 101.5)]).parent,
        window=1)[dt.date(2026, 9, 11)]
    # High 103, low 99, open 100 -> 4% of the open; open to close +1.5%.
    assert calm.intraday_range == pytest.approx(0.04)
    assert calm.open_to_close == pytest.approx(0.015)
    assert calm.percentile == pytest.approx(0.0)              # the only session
    assert "intraday range 4.00% of the open" in calm.describe()


def test_a_pre_market_print_never_widens_a_session_that_is_ranked_on_its_own_hours(
        tmp_path):
    """These files start at 08:00 UTC, four hours before the regular open.

    Ranking a day's range against 501 others means every one of them has to be
    measured over the same window, and the window is the exchange calendar's --
    which knows that 2026 has two 13:00 closes and that July 3 2026 is a full
    closure, and a hard-coded 09:30-16:00 does not.
    """
    pre = dt.datetime(2026, 9, 11, 12, 0, tzinfo=dt.UTC)      # 08:00 ET
    day = dt.datetime(2026, 9, 11, 13, 30, tzinfo=dt.UTC)     # 09:30 ET
    calm = measure_session_calm(
        [dt.date(2026, 9, 11)],
        _ohlcv(tmp_path, [(pre, 100.0, 140.0, 60.0, 100.0),   # an 80% "range"
                          (day, 100.0, 102.0, 99.0, 101.0)]).parent,
        window=1)[dt.date(2026, 9, 11)]
    assert calm.intraday_range == pytest.approx(0.03), (
        "a pre-market print was counted into the regular-hours range")

    # A date with nothing on this disk is not guessed at.
    missing = measure_session_calm([dt.date(2026, 9, 14)], tmp_path,
                                   window=1)[dt.date(2026, 9, 14)]
    assert missing.intraday_range is None
    assert missing.percentile is None
    assert "NOT measured" in missing.describe()


def test_a_session_is_never_ranked_against_days_that_came_after_it(tmp_path):
    """A backtest may only read what had already resolved.

    Ranking 2026-09-11 against a window that includes 09-15 and 09-16 would put
    two days from the future into a qualification on 09-11's result, which is
    the same leak the point-in-time rule exists to stop.
    """
    # Three consecutive TRADING days -- 09-13 is a Sunday, and the calendar
    # drops it rather than this test pretending it is a session.
    bars = [(dt.datetime(2026, 9, d, 13, 30, tzinfo=dt.UTC), 100.0, hi, lo, 100.0)
            for d, (lo, hi) in zip((11, 14, 15),
                                   [(99.0, 101.0), (90.0, 110.0), (95.0, 105.0)],
                                   strict=True)]
    got = measure_session_calm([d.date() for d, *_ in bars],
                               _ohlcv(tmp_path, bars).parent, window=2)
    days = sorted(got)
    # The first day has only itself behind it, so a 2-session window cannot
    # be filled and no percentile is published.
    assert got[days[0]].percentile is None
    assert "not ranked" in got[days[0]].describe()
    # The second is the wider of the two days up to and including itself.
    assert got[days[1]].percentile == pytest.approx(50.0)
    assert got[days[1]].window_to == days[1]
    # The third is the narrower of days two and three -- and day one, which is
    # narrower than both, is outside its two-session window.
    assert got[days[2]].percentile == pytest.approx(0.0)
    assert got[days[2]].window_from == days[1]


# ------------------------------------------------------------- the statistics
def _fake_trade(pnl: float, identity: str = "vendor_map") -> ReplayTrade:
    """A trade whose net is exactly ``pnl``, built from bid and ask alone."""
    entry_ask, exit_bid = 1.00, 1.00 + pnl / 100.0
    return ReplayTrade(
        occ_symbol=SYMBOL, instrument_id=1, contracts=1,
        opened_at=dt.datetime(2026, 9, 11, 14, tzinfo=dt.UTC),
        closed_at=dt.datetime(2026, 9, 11, 15, tzinfo=dt.UTC),
        entry_ask=entry_ask, entry_mid=entry_ask, exit_bid=exit_bid,
        exit_mid=exit_bid, exit_reason="target", exit_detail="",
        fees=0.0, identity_provenance=identity)


def test_a_fixture_identity_is_never_published_as_a_measured_margin():
    """The pipeline can be proved on fixture identity; a margin cannot.

    Forty trades is well past the sample floor, and every one of them carries a
    contract identity nobody bought. Counts are observations and stay; a win
    rate, a break-even, a margin and a Wilson bound are inferences about a
    population and are withheld.
    """
    trades = ([_fake_trade(+50.0, "fixture")] * 20
              + [_fake_trade(-20.0, "fixture")] * 20)
    report = summarise(trades, sessions=(SESSION,), config=CFG)
    assert report.n_trades == 40 and report.wins == 20 and report.losses == 20
    assert report.identity_provenance == "fixture"
    assert not report.published
    assert report.win_rate is None and report.margin is None
    assert report.breakeven is None and report.win_rate_wilson_low is None
    assert "vendor_map" in report.reason
    assert "NO FINDING" in report.summary()


def test_a_margin_below_the_sample_floor_is_insufficient_not_a_finding():
    trades = ([_fake_trade(+50.0)] * 10 + [_fake_trade(-20.0)] * 19)
    assert len(trades) == MIN_SAMPLE - 1
    report = summarise(trades, sessions=(SESSION,), config=CFG)
    assert not report.published
    assert "below the sample floor" in report.reason
    assert report.win_rate is None


def test_a_published_margin_always_carries_its_error_bar():
    """A +7 point margin on sixteen trades is 0.5 standard errors from zero.

    Quoting the 7 without the 14 is the whole reason this repository has a rule
    about point estimates, so the margin and its standard error are produced by
    one call and printed by one line.
    """
    trades = ([_fake_trade(+87.42)] * 12 + [_fake_trade(-27.30)] * 28)
    report = summarise(trades, sessions=(SESSION,), config=CFG)
    assert report.published
    assert report.win_rate == pytest.approx(0.30)
    assert report.avg_win == pytest.approx(87.42)
    assert report.avg_loss == pytest.approx(-27.30)
    assert report.breakeven == pytest.approx(27.30 / (27.30 + 87.42))
    assert report.margin == pytest.approx(
        (0.30 - 27.30 / (27.30 + 87.42)) * 100.0)
    assert report.margin_standard_error == pytest.approx(
        (0.30 * 0.70 / 40) ** 0.5 * 100.0)
    lo, hi = report.win_rate_wilson_low, report.win_rate_wilson_high
    assert lo < report.win_rate < hi
    text = report.summary()
    assert "Wilson" in text and "standard error" in text and "SE from zero" in text


def test_a_sample_with_no_losses_cannot_state_a_break_even():
    report = summarise([_fake_trade(+50.0)] * 40, sessions=(SESSION,), config=CFG)
    assert not report.published
    assert "needs both a win and a loss" in report.reason


def test_provenance_is_never_blended_across_a_mixed_sample():
    """A set mixing fixture and vendor identity is reported at the weaker tier."""
    trades = [_fake_trade(+50.0, "vendor_map")] * 30 + [_fake_trade(-20.0, "fixture")] * 30
    report = summarise(trades, sessions=(SESSION,), config=CFG)
    assert report.identity_provenance == "fixture"
    assert not report.published


# ----------------------------------------------------------------- the run
def test_a_failing_session_is_recorded_and_the_run_continues(tmp_path):
    """A research run that dies on its third file has measured nothing."""
    rows = [_row(0, 1, 0.98, 1.00), _row(1, 1, 0.99, 1.01),
            _row(2, 1, 1.60, 1.64), _row(3, 1, 1.55, 1.59)]
    _session(tmp_path, rows, name="a.bin")
    # 2026-09-16, also a full session, five days on.
    base = OPEN_NS + 5 * 24 * 3600 * 10**9
    later = [_row(0, 1, 0.98, 1.00, base=base), _row(1, 1, 0.99, 1.01, base=base),
             _row(2, 1, 1.60, 1.64, base=base), _row(3, 1, 1.55, 1.59, base=base)]
    (tmp_path / "b.bin").write_text(CBBO_HEADER + "\n" + "\n".join(later) + "\n")

    calls = {"n": 0}
    real = replay_mod.replay_session

    def flaky(session, resolver, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("a decoder blew up")
        return real(session, resolver, **kw)

    replay_mod.replay_session = flaky
    try:
        summary = replay_cached_sessions(
            FixtureResolver.from_symbols({1: SYMBOL}), directory=tmp_path,
            config=CFG, with_trend=False)
    finally:
        replay_mod.replay_session = real

    assert len(summary.sessions) == 2
    failed = [s for s in summary.sessions if s.anomalies]
    assert len(failed) == 1
    assert "a decoder blew up" in failed[0].anomalies[0]
    assert summary.report is not None


def test_with_no_theta_the_decay_guard_closes_everything_at_66_minutes(tmp_path):
    """The one exit this replay cannot avoid, and it is not about the market.

    ``assumed_daily_decay`` is 118.8% a day and the budget is 20% of premium, so
    ``spent = 1.188 * held_hours / 6.5`` reaches it at 65.7 trading minutes --
    for every position, whatever the contract, because entry_price cancels.
    Re-measured over the three cached sessions with fixture identity AND the
    live risk gates applied: 18 round trips, of which THETA closed 4 (22.2%),
    every one of them at a 67-minute hold. stop closed 8 at a median 9 minutes
    and target closed 6 at a median 13.5, so the target/stop geometry is reached
    by 14 of 18 (77.8%) and the 2.0h clock never binds. The figure this test
    used to quote -- "61 of 104, a median 67-minute hold" -- was measured before
    R1-R18 ran, when nothing capped the day's trade count, the day's friction or
    the account's cash; applying them cut the book by 83% and cut the long
    holds hardest. Both numbers are honest about the same guard. It is recorded
    here because a reader of the results has to be able to tell this exit from
    one the market caused, and because 18 is well under the sample floor.
    """
    flat = [_row(i, 1, 0.98, 1.00) for i in range(80)]
    result = _run(tmp_path, flat)
    trade = result.trades[0]
    assert trade.exit_reason == "theta"
    assert "no theta published" in trade.exit_detail
    assert 66 <= trade.held_minutes <= 68, trade.held_minutes
    # Nothing here moved, so the clock is the only other guard that could have
    # fired -- and at 2.0 hours it never gets the chance.
    assert result.exit_reasons.get("time", 0) == 0


def test_every_divergence_from_the_live_path_is_stated_on_the_result(tmp_path):
    """Where the replay cannot mirror live it says so, rather than differing.

    Twelve of them now, and the count is not written here as a literal: it is
    ``len(_GATE_NOTES)`` plus the eight divergences that are not about a rule
    (the theta charge, the live decay-ceiling filter this replay does not
    apply, the engine's kill switch/drawdown/cooling-off gates, and the four
    that were already here), so a gate note added without a divergence fails
    this instead of quietly shortening the list. The two that matter most are
    that the entry is unselected and that these quotes are not the
    900-second-old book the live bot decides on.
    """
    result = _run(tmp_path, [_row(0, 1, 0.98, 1.00), _row(1, 1, 0.99, 1.01)])
    assert result.divergences == DIVERGENCES
    assert len(DIVERGENCES) == len(replay_mod._GATE_NOTES) + 8, (
        "a gate note was added or removed without the divergence list moving "
        "with it")
    joined = " ".join(DIVERGENCES)
    for expected in ("neutral by construction", "open-interest", "delta band",
                     "theta=None", "65.7 trading minutes", "900 seconds old",
                     "T+1", "data_end", "not the live account",
                     "decay exceeds theta_budget", "_kill_switch",
                     "_cooling_off"):
        assert expected in joined, f"no divergence mentions {expected!r}"
    report = summarise(result.trades, sessions=(SESSION,), config=CFG)
    assert report.divergences == DIVERGENCES


# =============================================================================
# W6-12: survivors[53..69] of docs/audit/BLIND-RUN-BCD-W6.json (unit
# "replay-exit", index 0..16). Each test below is named after the finding it
# closes.
# =============================================================================

def test_a_buy_limit_never_fills_above_the_price_it_was_approved_at(tmp_path):
    """A buy limit approved at ask 1.00 must never fill above it.

    ``pending_entry`` used to carry only ``(iid, identity)``: the approved
    limit was gone by the fill minute, and the fill loop bought at whatever
    the next minute's ask happened to be. A live-cache probe found 6 of 7
    fills above their approved limit, e.g. a $1.40 limit filled at $1.66.
    CLAUDE.md: limit orders only.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.98, 1.00),      # approved here, limit = 1.00
        _row(1, 1, 1.10, 1.12),      # the ask jumped; the file ends here
    ])
    assert result.unclosed == 0, (
        "a buy limit approved at 1.00 filled at a higher ask and now sits "
        "open, unclosed")


def test_the_live_decay_ceiling_filter_is_disclosed_as_a_divergence():
    """``app._candidate_universe`` refuses every contract on assumed decay alone.

    ``theta_budget * SESSION_HOURS / max_hold_hours`` = 65% of premium a day
    at the shipped defaults, and cbbo-1m's ``assumed_daily_decay`` charge is
    118.8% -- above it for every contract carried here. The live filter would
    refuse every contract this replay ranks, and nothing said so.
    """
    joined = " ".join(DIVERGENCES)
    assert "decay exceeds theta_budget*SESSION_HOURS/max_hold_hours" in joined
    assert "65%" in joined


def test_an_entry_never_fills_against_an_ask_with_nothing_displayed(tmp_path):
    """The entry fill loop re-checked affordability at T+1 but never size.

    A candidate approved against a sized ask can have that size vanish by the
    fill minute -- cap at displayed size, or it is not a fill any venue would
    give.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.98, 1.00),
        _row(1, 1, 0.98, 1.00, asz=0),   # same price, but nothing offered
    ])
    assert result.unclosed == 0, (
        "a buy filled against an ask with zero displayed size")


def test_an_exit_never_fills_against_a_bid_with_nothing_displayed(tmp_path):
    """A ladder decision must not fill against a bid with zero displayed size.

    The entry side already refused an ask with zero size; the exit fill loop
    trusted the bid's PRICE without ever checking its SIZE, so a stop or a
    target could "fill" against a bid nothing was actually offered on.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.98, 1.00),
        _row(1, 1, 0.98, 1.00),                       # BUY fills
        _row(2, 1, 0.30, 0.34),                        # -70% -> STOP decided
        _row(3, 1, 0.30, 0.34, bsz=0),                 # nothing displayed on the bid
        _row(4, 1, 1.60, 1.64),                        # a sized bid returns
    ])
    trade, = result.trades
    assert result.unfilled_exit_minutes >= 1, (
        "a stop filled against a bid with zero displayed size")
    assert trade.exit_bid == pytest.approx(1.60), (
        "the stop filled at the size-zero bid instead of waiting for a sized one")
    assert trade.closed_at == dt.datetime(2026, 9, 11, 13, 35, tzinfo=dt.UTC)


def test_a_ladder_decision_taken_on_the_last_minute_is_never_filled_off_its_own_bar(
        tmp_path):
    """A STOP decided on the recording's very last minute has no T+1 to fill on.

    The end-of-recording flatten used to sell it anyway at that same minute's
    bid, pricing the decision and the sale out of ONE quote -- the same-bar
    fill this whole module is arranged to prevent.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.98, 1.00),
        _row(1, 1, 0.98, 1.00),                        # BUY fills
        _row(2, 1, 0.48, 0.52),                        # STOP decided -- and the file ends
    ])
    assert result.trades == [], (
        "a same-minute decision was filled off its own bar at the end of the "
        "recording")
    assert result.unclosed == 1


def test_the_end_of_data_flatten_uses_the_last_two_sided_quote_not_the_last_minute(
        tmp_path):
    """A contract that goes one-sided for the recording's final minute still
    had a real market a minute earlier, and ``_DATA_END_NOT_A_DECISION`` says a
    position "is closed at the last minute it has a two-sided market on" --
    not silently reported as never closed.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.98, 1.00),
        _row(1, 1, 0.98, 1.00),                        # BUY fills
        _row(2, 1, 1.16, 1.24),                         # two-sided, +19% -- no decision
        _row(3, 1, None, 1.24),                         # one-sided: the bid is gone
    ])
    trade, = result.trades
    assert trade.exit_reason == DATA_END
    assert trade.exit_bid == pytest.approx(1.16)
    assert trade.closed_at == dt.datetime(2026, 9, 11, 13, 33, tzinfo=dt.UTC)


def test_unclosed_positions_are_carried_onto_the_published_report(tmp_path):
    """A position the recording never closed at all must not vanish from the
    report: it is the likeliest loser, and dropping it silently is the
    survivorship bias CLAUDE.md's data-honesty section warns about.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.98, 1.00),
        _row(1, 1, 0.98, 1.00),                        # BUY fills -- and the file ends
    ])
    assert result.unclosed == 1
    report = summarise(result.trades, sessions=(SESSION,), config=CFG,
                       unclosed=result.unclosed)
    assert report.unclosed == 1
    assert "never closed" in report.summary()


def test_a_failed_sessions_own_config_and_day_are_excluded_from_the_report(
        tmp_path):
    """CLAUDE.md rule 5: a degraded period is excluded, not a market condition.

    A session that raised used to be counted in "N round trips over K recorded
    sessions" -- it contributed zero trips because it never ran -- and printed
    the shipped-default DIVERGENCES regardless of the run's own configuration.
    """
    rows = [_row(0, 1, 0.98, 1.00), _row(1, 1, 0.98, 1.00),
            _row(2, 1, 1.60, 1.64), _row(3, 1, 1.55, 1.59)]
    _session(tmp_path, rows, name="a.bin")
    base = OPEN_NS + 5 * 24 * 3600 * 10**9
    later = [_row(0, 1, 0.98, 1.00, base=base), _row(1, 1, 0.98, 1.00, base=base),
             _row(2, 1, 1.60, 1.64, base=base), _row(3, 1, 1.55, 1.59, base=base)]
    (tmp_path / "b.bin").write_text(CBBO_HEADER + "\n" + "\n".join(later) + "\n")

    custom = replace(CFG, min_open_interest=7)
    calls = {"n": 0}
    real = replay_mod.replay_session

    def flaky(session, resolver, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("a decoder blew up")
        return real(session, resolver, **kw)

    replay_mod.replay_session = flaky
    try:
        summary = replay_cached_sessions(
            FixtureResolver.from_symbols({1: SYMBOL}), directory=tmp_path,
            config=custom, with_trend=False)
    finally:
        replay_mod.replay_session = real

    assert len(summary.sessions) == 2
    assert summary.report.failed_sessions != ()
    assert len(summary.report.sessions) == 1, (
        "a failed session was counted in the report's own session tally")
    failed = next(s for s in summary.sessions if s.anomalies)
    assert "floor of 7 is NOT applied" in " ".join(failed.divergences), (
        "the failed session printed the shipped default divergences instead "
        "of the run's own configuration")


def test_friction_spent_today_counts_what_this_minute_already_committed():
    """R7's budget must see what THIS minute has already committed, not just
    what has already filled: ``account_state``'s own docstring says half the
    spread is what the coming buy fill will charge, but the return used to
    omit it entirely.
    """
    book = replay_mod._ReplayBook.opened(CFG)
    at = dt.datetime(2026, 9, 11, 14, tzinfo=dt.UTC)
    clean = book.account_state(at, {})
    assert clean.friction_spent_today == pytest.approx(0.0)

    provisional = book.account_state(
        at, {}, committed={SYMBOL: 100.0},
        committed_friction={SYMBOL: 12.5})
    assert provisional.friction_spent_today == pytest.approx(12.5), (
        "the day's already-committed half-spreads are not counted toward "
        "R7's friction budget")


def test_the_live_engine_gates_are_disclosed_as_a_divergence():
    """The live engine also gates entries through ``_kill_switch``,
    ``_drawdown_gate`` and ``_cooling_off``; this replay applies none of them,
    and nothing said so.
    """
    joined = " ".join(DIVERGENCES)
    assert "_kill_switch" in joined
    assert "_drawdown_gate" in joined
    assert "_cooling_off" in joined


def test_the_divergence_notes_theta_minutes_follow_the_runs_own_rules():
    """"65.7 trading minutes" was a literal, correct only for the shipped
    ``ExitRules``. A run configured with a different ``theta_budget`` or
    ``assumed_daily_decay`` used to go on quoting the shipped figure.
    """
    custom = live_exits.ExitRules(theta_budget=0.10, assumed_daily_decay=1.0)
    minutes = 0.10 * replay_mod.SESSION_HOURS / 1.0 * 60.0
    notes = " ".join(replay_mod._divergences(CFG, custom))
    assert f"{minutes:.1f} trading minutes" in notes
    assert "65.7 trading minutes" not in notes


def test_zero_trades_is_never_reported_as_a_fixture_identity_problem():
    """No trades at all is not an identity problem; there is no identity to
    judge. The old message sent an operator to buy a symbol map when the real
    cause was zero candidates ever closing.
    """
    report = summarise([], sessions=(SESSION,), config=CFG)
    assert not report.published
    assert "no round trips closed" in report.reason
    assert "fixture" not in report.reason
    assert "vendor_map" not in report.reason


def test_the_published_margin_labels_its_standard_error_as_win_rate_only():
    """The standard error is binomial on the win rate alone; break-even's own
    sampling error is not included, and the printed text used to leave that
    unsaid, letting a reader treat "X SE from zero" as more certain than it is.
    """
    trades = ([_fake_trade(+87.42)] * 12 + [_fake_trade(-27.30)] * 28)
    report = summarise(trades, sessions=(SESSION,), config=CFG)
    assert "win-rate SE only" in report.summary()

    stats, _why = replay_mod.margin_arithmetic([t.pnl for t in trades])
    assert "win-rate SE only" in stats.describe()


def test_the_break_even_floor_follows_the_ladders_own_target_and_stop_fractions(
        tmp_path):
    """A run configured away from the shipped 0.5/0.5 geometry must measure its
    OWN break-even, not a fixed ``0.5 + spread/premium`` literal that charged
    the whole round-trip spread on both the win and the loss side.
    """
    custom_rules = live_exits.ExitRules(target_fraction=0.30, stop_fraction=0.20)
    floor = measure_break_even_floor(
        _session(tmp_path, [_row(0, 1, 0.98, 1.00), _row(1, 1, 0.98, 1.00)]),
        config=CFG, rules=custom_rules)
    fees = schedule_for(SESSION).buy_fees(1) + schedule_for(SESSION).sell_fees(1, 100.0)
    win = 0.30 * 100.0 - 1.0 - fees
    loss = 0.20 * 100.0 + fees
    assert floor.p50 == pytest.approx(loss / (win + loss))


def test_an_already_expired_identity_is_never_ranked(tmp_path):
    """``JsonMapResolver`` has no session awareness; if it ever maps an id to
    an already-expired contract, R18 and R11 only test ``expiry == today`` and
    neither refuses a negative DTE. ``_eligible``'s own tenor window is the
    floor that catches it.
    """
    expired = "TSLA260904C00370000"                  # expired before SESSION
    rows = [_row(m, 1, 0.98, 1.00) for m in range(4)]
    result = _run(tmp_path, rows, symbols={1: expired})
    assert result.trades == []
    assert result.entry_candidates == 0, (
        "an already-expired contract was ranked as an entry candidate")


def test_the_replay_books_day_counters_are_not_a_decoration():
    """``entries_by_day`` and ``spend_by_day`` are what let R16's daily trade
    count and R16's daily spend budget bind ACROSS minutes, not just within
    one -- a mutation removing either update passed the whole related suite.
    """
    book = replay_mod._ReplayBook.opened(CFG)
    at = dt.datetime(2026, 9, 11, 14, tzinfo=dt.UTC)
    before = book.account_state(at, {})
    assert before.trades_today == 0
    assert before.spent_today == pytest.approx(0.0)

    book.fill(symbol=SYMBOL, qty=1, price=1.00, fees=0.06, at=at, spread=0.02)
    after = book.account_state(at, {})
    assert after.trades_today == 1, (
        "entries_by_day did not advance on a fill")
    assert after.spent_today == pytest.approx(100.0), (
        "spend_by_day did not advance on a fill")


def test_the_eligible_universe_never_admits_a_zero_ask_size_quote():
    """``_price_eligible``'s displayed-size check has to cover BOTH sides
    independently: a quote with ``ask_size=0`` (bid sized) must never be
    eligible, the same as one with ``bid_size=0`` (ask sized).
    """
    at = dt.datetime(2026, 9, 11, 14, tzinfo=dt.UTC)
    zero_ask = MinuteQuote(instrument_id=1, minute_close=at, bid=0.98, ask=1.00,
                           bid_size=50, ask_size=0)
    assert not replay_mod._price_eligible(zero_ask, CFG), (
        "a quote with nothing displayed on the ask was ranked as eligible")


def test_the_fill_time_affordability_recheck_still_runs_as_defense_in_depth():
    """This check is now subsumed by the T+1 limit fix (the same finding group,
    "a buy limit never fills above the price it was approved at"): a fill can
    never price above its own decision-time ask, which itself already cleared
    the cap. It stays as defense in depth -- if the limit check is ever
    weakened, this is the second wall -- so its removal is still a regression.
    Pinned structurally, since no live scenario can any longer observe its
    absence behaviourally.
    """
    src = Path(replay_mod.__file__).read_text()
    fill_loop = src[src.index("for iid, identity, limit_price in pending_entry"):
                    src.index("pending_entry = []")]
    assert "max_cost_per_contract" in fill_loop


def test_the_replay_touches_no_sql_so_no_iso_string_can_be_compared_as_text():
    """This repository has been bitten three times by ``ts >= '...'`` in SQL.

    'T' is 0x54 and ' ' is 0x20, so a floor written one way never matches rows
    written the other. The structural fix is that this whole subsystem holds no
    SQL at all, and this test is what stops one being added without noticing.
    """
    files = [Path(replay_mod.__file__),
             Path(replay_mod.__file__).parent / "opra_cache.py",
             Path(replay_mod.__file__).parent / "opra_symbols.py",
             Path(replay_mod.__file__).parents[3] / "scripts" / "replay_exit_edge.py"]
    for path in files:
        source = path.read_text()
        assert "sqlite3" not in source, f"{path.name} reaches for SQL"
        for token in ("SELECT ", "WHERE ", "INSERT ", "select * from"):
            assert token not in source, f"{path.name} contains {token!r}"


def test_the_replay_is_actually_called_by_something(tmp_path):
    """A component that is built, tested and never called is not a feature.

    The call path is traced from the entry point rather than assumed: the
    script's AST is searched for the calls, so deleting the call breaks the
    build instead of leaving a subsystem nobody reaches.
    """
    script = Path(replay_mod.__file__).parents[3] / "scripts" / "replay_exit_edge.py"
    assert script.is_file(), script
    called = {node.func.id for node in ast.walk(ast.parse(script.read_text()))
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    for name in ("replay_cached_sessions", "measure_break_even_floor",
                 "measure_session_calm", "load_resolver", "opra_sessions",
                 "discover", "build_symbol_map"):
        assert name in called, f"scripts/replay_exit_edge.py never calls {name}"
    attr_called = {node.func.attr for node in ast.walk(ast.parse(script.read_text()))
                   if isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Attribute)}
    assert "arbitrary" in attr_called                 # the fixture harness path


def test_the_fixture_harness_run_can_never_exit_zero():
    """An exit code is read by things that do not read banners.

    The ``--prove-pipeline-with-fixture-identity`` run prints a loud warning,
    and a loud warning is invisible to a cron job, a CI step or a shell ``&&``.
    So that path returns non-zero, and this is what stops someone tidying the
    ``return 3`` into a ``return 0`` because "it worked".
    """
    script = Path(replay_mod.__file__).parents[3] / "scripts" / "replay_exit_edge.py"
    source = script.read_text()
    assert "return 3 if fixture else 0" in source
    tree = ast.parse(source)
    main = next(n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name == "main")
    bare_zero_returns = [n for n in ast.walk(main)
                         if isinstance(n, ast.Return)
                         and isinstance(n.value, ast.Constant)
                         and n.value.value == 0]
    # The floor-only and build-map paths return 0 and never touch the replay.
    assert len(bare_zero_returns) == 2


def test_databento_stays_unreachable_from_the_live_trading_cycle():
    """The replay may read the cache. The trading loop may not learn how.

    ``tbot.data.databento`` is the one door to a billable endpoint and arming it
    is a host action. Keeping the reader in ``research/`` is only a safety
    property while nothing above ``research/`` imports it, and "a module nobody
    imports" is exactly the kind of fact that quietly stops being true. Some
    modules under ``src/tbot`` already import from ``research`` -- app imports
    the lab, the signal desk imports lab_signals -- so this is deliberately
    narrow: these three modules, and nothing outside research.
    """
    root = Path(replay_mod.__file__).parents[1]        # src/tbot
    replay_modules = {"opra_cache", "opra_symbols", "intraday_exit_replay"}
    offenders = []
    for path in root.rglob("*.py"):
        if path.parent.name == "research":
            continue
        names = {n for n in _imports(path)}
        for name in names:
            tail = name.split(".")
            if "research" in tail and set(tail) & replay_modules:
                offenders.append(f"{path.relative_to(root)} imports {name}")
    assert offenders == [], offenders


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    return names


# ----------------------------------------------------------- G-R: the trail
# ExitLadder driven directly, one observation at a time, with a bare quote
# double rather than the CBBO fixture format the rest of this file uses --
# the trail's inputs (delta, spot, sigma, spread, quote age) have no CBBO
# column to come from, so a caller supplies them the way the recorded-book
# replay (`option_book_replay.BookQuote`) and, once built, a live desk would.
@dataclass(frozen=True, slots=True)
class _Q:
    bid: float | None
    mid: float | None


_T0 = dt.datetime(2026, 9, 22, 14, 30, tzinfo=dt.UTC)
_OCC = "TSLA260925C00380000"
_EXPIRY = dt.date(2026, 9, 25)


def _trailing_ladder(**rule_overrides) -> replay_mod.ExitLadder:
    rules = replace(live_exits.ExitRules(), trailing_enabled=True, **rule_overrides)
    return replay_mod.ExitLadder(entry_price=2.00, opened_at=_T0,
                                 expiry=_EXPIRY, occ_symbol=_OCC, rules=rules)


def test_the_replay_filled_a_trail_exit_on_the_bar_that_triggered_it():
    """A TRAIL exit is DECIDED on the observation whose price crossed the
    trailing stop and FILLED only on the next one -- never both on the same
    bar, which CLAUDE.md section 5 names as the most common way a backtest
    invents an edge, and which is especially dangerous here because the
    trigger and the fill price would otherwise be the very same number.
    """
    ladder = _trailing_ladder()
    ladder.observe(_T0, _Q(bid=2.00, mid=2.02))                    # entry bar
    # Two fresh, 60s-apart readings so the high-water mark can move at all
    # (design section 2.3: never on one reading alone).
    ladder.observe(_T0 + dt.timedelta(minutes=1), _Q(bid=2.55, mid=2.58),
                   abs_delta=0.3, spot=380.0, sigma_1m=0.0,
                   sigma_1m_sample_count=30, spread=0.03, one_sided=False,
                   quote_age_s=5.0)
    step2 = ladder.observe(_T0 + dt.timedelta(minutes=2),
                           _Q(bid=2.60, mid=2.63), abs_delta=0.3, spot=381.0,
                           sigma_1m=0.0, sigma_1m_sample_count=30,
                           spread=0.03, one_sided=False, quote_age_s=5.0)
    assert not step2.decided, "trail armed before it had two fresh readings"
    # The bid falls back through the confirmed trail level.
    step3 = ladder.observe(_T0 + dt.timedelta(minutes=3),
                           _Q(bid=2.28, mid=2.30), abs_delta=0.3, spot=379.0,
                           sigma_1m=0.0, sigma_1m_sample_count=30,
                           spread=0.03, one_sided=False, quote_age_s=5.0)
    assert step3.decided and step3.reason == "trail" and not step3.filled, (
        f"expected TRAIL to be DECIDED, not filled, on the triggering bar: "
        f"{step3}")
    step4 = ladder.observe(_T0 + dt.timedelta(minutes=4),
                           _Q(bid=2.25, mid=2.27))
    assert step4.filled and not step4.decided, (
        f"the decided TRAIL exit was not filled on the very next observation: "
        f"{step4}")
    assert step4.reason == "trail"


def test_the_replay_ratcheted_on_a_quote_the_live_bot_would_have_called_stale(
        monkeypatch):
    """A reading old enough that the live bot would call it stale must not
    raise the resting stop -- the freeze design section 2.5 requires, wired
    through :meth:`ExitLadder.observe` rather than assumed. Unknown is not
    zero (CLAUDE.md section 2): the wiring bug this guards is a caller (or a
    slipped default) that reads a stale or absent age as fresh and ratchets
    the stop on a phantom high, exactly the delayed-book risk F1/F10 in
    DESIGN-exits-v2.md measured.

    **Two independent freshness gates guard the trail** (design section
    2.5): :func:`tbot.risk.exits.update_high_water_mark`'s own age check on
    the *mark* the high-water mark could ratchet to
    (intraday_exit_replay.py:647's ``current_quote_age_s``), and
    :func:`tbot.risk.exits.trail_distance`'s separate age check on the
    *distance* the stop is sized from (line 659's ``quote_age_s``). A defect
    confined to only ONE of the two call sites can be invisible if this test
    only reads the resting ``trail_stop`` at the end: in this fixture
    (``sigma_1m=0.0``) a correctly-frozen ``trail_distance`` masks a broken
    HWM freeze (the HWM silently rises but ``desired_stop`` still floors at
    the last confirmed stop), and a correctly-frozen HWM masks a broken
    ``trail_distance`` freeze the same way. So each wiring point is *also*
    checked directly here, by spying on the exact keyword argument
    ``ExitLadder.observe`` passes into each of the two risk functions on the
    stale observation -- this fails immediately if either call site is
    mutated, independent of what ``trail_stop`` ends up being.
    """
    real_hwm = replay_mod.update_high_water_mark
    real_trail_distance = replay_mod.trail_distance
    hwm_ages: list[float | None] = []
    distance_ages: list[float | None] = []

    def _spy_hwm(**kw):
        hwm_ages.append(kw["current_quote_age_s"])
        return real_hwm(**kw)

    def _spy_trail_distance(**kw):
        distance_ages.append(kw["quote_age_s"])
        return real_trail_distance(**kw)

    monkeypatch.setattr(replay_mod, "update_high_water_mark", _spy_hwm)
    monkeypatch.setattr(replay_mod, "trail_distance", _spy_trail_distance)

    ladder = _trailing_ladder()
    ladder.observe(_T0, _Q(bid=2.00, mid=2.02))
    ladder.observe(_T0 + dt.timedelta(minutes=1), _Q(bid=2.55, mid=2.58),
                   abs_delta=0.3, spot=380.0, sigma_1m=0.0,
                   sigma_1m_sample_count=30, spread=0.03, one_sided=False,
                   quote_age_s=5.0)
    confirmed = ladder.observe(_T0 + dt.timedelta(minutes=2),
                               _Q(bid=2.60, mid=2.63), abs_delta=0.3,
                               spot=381.0, sigma_1m=0.0,
                               sigma_1m_sample_count=30, spread=0.03,
                               one_sided=False, quote_age_s=5.0)
    assert confirmed.trail_stop is not None, "no trail was confirmed to test"
    # A much higher bid, but stamped 900s old -- exactly the Cboe delay F1
    # measures. Both the mark this move would set AND the distance it would
    # be sized from must freeze. (Kept below the +50% target so TARGET does
    # not decide first and mask what this test is actually checking.)
    stale = ladder.observe(_T0 + dt.timedelta(minutes=3),
                           _Q(bid=2.85, mid=2.90), abs_delta=0.3, spot=395.0,
                           sigma_1m=0.0, sigma_1m_sample_count=30,
                           spread=0.03, one_sided=False, quote_age_s=900.0)

    # Each freshness gate independently received the TRUE, stale age --
    # caught here even when the other gate's separate, correct freeze would
    # otherwise mask a broken one from `trail_stop` alone.
    assert hwm_ages[-1] == 900.0, (
        "ExitLadder.observe did not pass the observation's true quote_age_s "
        "into update_high_water_mark's own freshness gate (line 647) -- a "
        "stale reading could silently raise the high-water mark even though "
        "trail_distance's separate freeze happens to hold trail_stop still")
    assert distance_ages[-1] == 900.0, (
        "ExitLadder.observe did not pass the observation's true quote_age_s "
        "into trail_distance's own freshness gate (line 659) -- a stale "
        "reading could silently unfreeze the trail's sizing even though "
        "update_high_water_mark's separate freeze happens to hold trail_stop "
        "still")

    assert stale.trail_stop == confirmed.trail_stop, (
        f"a stale quote ratcheted the trail from {confirmed.trail_stop} to "
        f"{stale.trail_stop}")
    # And a following FRESH reading still ratchets normally -- this is a
    # freeze, not a permanent jam.
    fresh_again = ladder.observe(
        _T0 + dt.timedelta(minutes=4), _Q(bid=2.62, mid=2.65), abs_delta=0.3,
        spot=382.0, sigma_1m=0.0, sigma_1m_sample_count=30, spread=0.03,
        one_sided=False, quote_age_s=5.0)
    assert fresh_again.trail_stop is not None
    assert hwm_ages[-1] == 5.0
    assert distance_ages[-1] == 5.0


def test_the_lab_and_the_desk_trail_on_different_predicates(monkeypatch):
    """``ExitLadder`` must size its trail by calling
    :func:`tbot.risk.exits.trail_distance` and
    :func:`tbot.risk.exits.desired_stop` directly -- never a second,
    ladder-local reimplementation a future live desk (G-C) could silently
    drift away from. A reimplementation would pass every other assertion in
    this file and still be the two-copies defect CLAUDE.md's working
    practice names by name (the reflection log with no writer, the
    calibrator with no caller): this test catches it the only reliable way,
    by proving the shared functions were actually called.
    """
    calls = {"trail_distance": 0, "desired_stop": 0}
    real_trail_distance = replay_mod.trail_distance
    real_desired_stop = replay_mod.desired_stop

    def _spy_trail_distance(**kw):
        calls["trail_distance"] += 1
        return real_trail_distance(**kw)

    def _spy_desired_stop(**kw):
        calls["desired_stop"] += 1
        return real_desired_stop(**kw)

    monkeypatch.setattr(replay_mod, "trail_distance", _spy_trail_distance)
    monkeypatch.setattr(replay_mod, "desired_stop", _spy_desired_stop)

    ladder = _trailing_ladder()
    ladder.observe(_T0, _Q(bid=2.00, mid=2.02))
    ladder.observe(_T0 + dt.timedelta(minutes=1), _Q(bid=2.55, mid=2.58),
                   abs_delta=0.3, spot=380.0, sigma_1m=0.0,
                   sigma_1m_sample_count=30, spread=0.03, one_sided=False,
                   quote_age_s=5.0)
    assert calls["trail_distance"] == 1, (
        "ExitLadder priced its trail without calling "
        "tbot.risk.exits.trail_distance -- a second copy of the predicate")
    assert calls["desired_stop"] == 1, (
        "ExitLadder priced its trail without calling "
        "tbot.risk.exits.desired_stop -- a second copy of the predicate")

    # Off by default: with the switch off, observe() must not even try to
    # price a trail, so neither predicate is called at all (Requirement
    # Zero -- nothing degrades, and nothing new runs, while the switch is
    # off).
    calls["trail_distance"] = calls["desired_stop"] = 0
    off = replay_mod.ExitLadder(entry_price=2.00, opened_at=_T0,
                                expiry=_EXPIRY, occ_symbol=_OCC,
                                rules=live_exits.ExitRules())
    off.observe(_T0, _Q(bid=2.00, mid=2.02))
    off.observe(_T0 + dt.timedelta(minutes=1), _Q(bid=2.55, mid=2.58))
    assert calls == {"trail_distance": 0, "desired_stop": 0}
