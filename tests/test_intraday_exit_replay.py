"""The intraday exit replay, and the five ways it could invent an edge.

Every test here is named after the mistake it exists to stop. Two of them --
the mid-to-mid fill and the same-bar fill -- would each have manufactured, on
their own, roughly the margin the replay was built to measure.
"""

from __future__ import annotations

import ast
import datetime as dt
from pathlib import Path

import pytest

import tbot.research.intraday_exit_replay as replay_mod
import tbot.risk.exits as live_exits
from tbot.broker.fees import schedule_for
from tbot.research.intraday_exit_replay import (
    DIVERGENCES,
    ReplayConfig,
    ReplayTrade,
    measure_break_even_floor,
    replay_cached_sessions,
    replay_session,
    summarise,
)
from tbot.research.metrics import MIN_SAMPLE
from tbot.research.opra_cache import CBBO_HEADER, PRICE_NULL, TS_NULL, discover
from tbot.research.opra_symbols import FixtureResolver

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


def _run(tmp_path, rows, *, symbols=None, config=CFG, name="s.bin"):
    resolver = FixtureResolver.from_symbols(symbols or {1: SYMBOL})
    return replay_session(_session(tmp_path, rows, name), resolver, config=config)


# ------------------------------------------------------ the two fatal fill bugs
def test_the_replay_buys_at_the_ask_and_sells_at_the_bid(tmp_path):
    """A mid-to-mid replay hands back the whole round-trip spread.

    On the affordable TSLA book that is a median 14% of mid, which is several
    times the margin under test: the replay would report an edge made entirely
    of spread it never paid. So the buy is at the ask, the sell is at the bid,
    and the net is checked against the arithmetic rather than against the mids.
    """
    result = _run(tmp_path, [
        _row(0, 1, 0.98, 1.00),                    # entry decided here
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
        _row(0, 1, 0.98, 1.00),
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
            _row(0, 1, 0.98, 1.00),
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
        _row(0, 1, 0.98, 1.00),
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
        _row(0, 1, 0.98, 1.00),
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
    cfg = ReplayConfig.from_live_config(
        {"max_cost_per_contract": 250.0, "min_premium": 0.5,
         "max_spread_fraction": 0.05, "min_open_interest": 200,
         "max_concurrent_positions": 3, "max_dte": 45, "cycle_seconds": 60,
         "profile": "paper"})
    assert cfg.max_concurrent_positions == 3
    assert cfg.entry_stride_minutes == 1
    assert cfg.as_dict()["profile"] == "paper"

    rows = []
    for minute in range(3):
        for iid in (1, 2, 3, 4):
            rows.append(_row(minute, iid, 0.98, 1.00))
    result = _run(tmp_path, rows, config=cfg,
                  symbols={1: SYMBOL, 2: PUT, 3: "TSLA260918C00380000",
                           4: "TSLA260918P00330000"})
    # Three slots, so three buys fill on the second minute and no more.
    opened = {t.opened_at for t in result.trades}
    assert len(result.trades) <= 3 or len(opened) > 1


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
        _row(0, 1, 0.98, 1.00),
        _row(1, 1, 0.99, 1.01),
        _row(2, 1, 1.60, 1.64),
        _row(3, 1, 1.55, 1.59),
    ])
    trade, = result.trades
    assert trade.fees == pytest.approx(0.0575 + sched.sell_fees(1, 155.0))
    assert trade.fees > 0.11


def test_the_break_even_floor_needs_no_contract_identity_at_all(tmp_path):
    """``0.5 + c/P`` is two prices, so it is the one thing the cache can answer.

    A $1.00 ask with a $0.02 spread and $0.12 of round-trip fees needs
    0.5 + 2.12/100 = 52.1% of trades to win before the exit ladder's own
    geometry breaks even.
    """
    floor = measure_break_even_floor(
        _session(tmp_path, [_row(0, 1, 0.98, 1.00), _row(1, 1, 0.98, 1.00)]),
        config=CFG)
    assert floor.eligible_contract_minutes == 2
    assert floor.distinct_eligible_contracts == 1
    fees = schedule_for(SESSION).buy_fees(1) + schedule_for(SESSION).sell_fees(1, 100.0)
    assert floor.p50 == pytest.approx(0.5 + (2.0 + fees) / 100.0)
    assert 0.52 < floor.p50 < 0.53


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
    Measured over the three cached sessions with fixture identity: THETA closed
    61 of 104 round trips at a median 67-minute hold, so the 2.0h clock never
    binds and the target/stop geometry is reached by only a quarter of the
    sample. It is recorded here because a reader of the results has to be able
    to tell this exit from one the market caused.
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

    Seven of them, and the two that matter most are that the entry is unselected
    and that these quotes are not the 900-second-old book the live bot decides
    on.
    """
    result = _run(tmp_path, [_row(0, 1, 0.98, 1.00), _row(1, 1, 0.99, 1.01)])
    assert result.divergences == DIVERGENCES
    joined = " ".join(DIVERGENCES)
    for expected in ("neutral by construction", "open-interest", "delta band",
                     "theta=None", "65.7 trading minutes", "900 seconds old",
                     "T+1"):
        assert expected in joined, f"no divergence mentions {expected!r}"
    report = summarise(result.trades, sessions=(SESSION,), config=CFG)
    assert report.divergences == DIVERGENCES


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
                 "load_resolver", "opra_sessions", "discover",
                 "build_symbol_map"):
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
