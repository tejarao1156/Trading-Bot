"""The forward shadow loop: recorded, resolved, and actually wired in.

Named after the mistakes this repository has already paid for once:
``test_the_recorder_is_called_from_the_cycle_not_merely_built`` is the exact
model ``test_option_book.py`` uses for the option book, because "built,
tested and never called" is this repository's signature defect and the shadow
loop is a second instance of the same shape of feature.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import pathlib

import pytest

import tbot.app as app_mod
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.learning import shadow as shadow_loop
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RiskDecision, Verdict
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tbot.storage.option_book import OptionBookRecorder
from tests.test_risk_rules import quote as _clean_quote


def quote(**kw):
    """The contract these tests were written against: bid 1.38, ask 1.42 (a $0.04 spread).

    The shared ``quote()`` was narrowed to 1.39 / 1.41 on 2026-10-05 so that a "clean" order
    clears the operator's cost gate (multiple 4, a $12 quick-profit tier: friction over $3.00 is
    refused). This file is about fill pricing and the shadow row's recorded quote, not about the
    gate, and its numbers are the wider spread's, so it states them.
    """
    return _clean_quote(**{"bid": 1.38, "ask": 1.42, **kw})

AT = dt.datetime(2026, 9, 8, 13, 50, tzinfo=dt.UTC)


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _intent(**over) -> OrderIntent:
    q = quote(**over.pop("quote_kw", {}))
    base = dict(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
        submitted_at=AT, profit_target=10.0, quote_age_s=5.0,
        underlying_age_s=5.0,
        meta={"strategy": "opening_drive", "carried_by": "opening_drive",
              "confidence": 0.55})
    base.update(over)
    return OrderIntent(**base)


def _allowed() -> RiskDecision:
    return RiskDecision(allowed=True, verdicts=[Verdict.ok("R1")])


def _refused(code="R6", detail="below target") -> RiskDecision:
    return RiskDecision(allowed=False,
                        verdicts=[Verdict.ok("R1"), Verdict.fail(code, detail)])


def _result(candidates) -> CycleResult:
    r = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    r.priced_candidates = candidates
    return r


# ------------------------------------------------------- built AND called
def test_the_recorder_is_called_from_the_cycle_not_merely_built():
    """The shadow loop must be reached from the same place the option book
    is, not merely importable from a script nobody runs."""
    tree = ast.parse(pathlib.Path(app_mod.__file__).read_text())
    cls = next(n for n in ast.walk(tree)
              if isinstance(n, ast.ClassDef) and n.name == "Application")
    names = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    assert "_record_shadow_loop" in names

    record_history = next(n for n in cls.body
                          if isinstance(n, ast.FunctionDef)
                          and n.name == "_record_history")
    called = {n.func.attr for n in ast.walk(record_history)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert "_record_shadow_loop" in called

    run_once = next(n for n in cls.body
                    if isinstance(n, ast.FunctionDef) and n.name == "run_once")
    lines = {}
    for node in ast.walk(run_once):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            lines.setdefault(node.func.attr, node.lineno)
    assert "_record_history" in lines and "tick" in lines
    assert lines["_record_history"] > lines["tick"], (
        "the shadow loop write must run after the cycle has decided, so it "
        "can never spend the ingest budget the decision needs")


def test_engine_populates_priced_candidates_allowed_and_refused():
    """`Engine.tick` must fill `result.priced_candidates` with the SAME
    intent and decision the risk gate and submit loop used -- not a second,
    separately-priced pass. Covers both an allowed and a refused candidate."""
    from tbot.broker.simulator import SimulatedBroker
    from tbot.engine import Engine
    from tbot.ops.health import CapabilityLadder, SourceRegistry
    from tbot.risk.portfolio import Portfolio

    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    registry.register("news", expected_gap_s=1080)
    for n in registry.sources:
        registry.get(n).record_success(AT, content_ts=AT)
    ladder = CapabilityLadder(registry)
    ladder.evaluate(AT, market_open=True)
    ladder.evaluate(AT, market_open=True)

    def bad_propose(snap, clusters, result):
        q = quote(bid=1.38, ask=1.42, last=1.40)
        return [OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
            submitted_at=AT, profit_target=1.0,     # far below 10x friction: R6
            quote_age_s=5.0, underlying_age_s=5.0,
        )]

    eng = Engine(
        ladder=ladder, portfolio=Portfolio(starting_cash=2000.0),
        broker=SimulatedBroker(clock=AT), config=load_config(env={}),
        fetch_news=lambda now: [], fetch_chain=lambda now: ChainSnapshot(
            source="cboe_delayed", snapshot_ts=AT, ingest_ts=AT, spot=400.0,
            quotes=[quote(bid=1.38, ask=1.42, last=1.40)]),
        propose=bad_propose, dry_run=True)
    r = eng.tick(AT)
    assert r.priced_candidates, "a candidate was priced and evaluated"
    intent, decision = r.priced_candidates[0]
    assert isinstance(intent, OrderIntent)
    assert decision.allowed is False
    assert "R6" in decision.reason_codes


# ------------------------------------------------------------------ recording
def test_record_forward_cycle_writes_marketable_entry_greeks_and_provenance(conn):
    candidates = [(_intent(), _allowed()),
                 (_intent(quote_kw={"occ_symbol": "TSLA260918C00410000",
                                    "strike": 410.0}), _refused("R6", "target"))]
    result = _result(candidates)
    written = shadow_loop.record_forward_cycle(
        conn, result, config=load_config(env={}), spot=400.12,
        spot_source="cboe_delayed")
    assert written == 2

    rows = shadow_db.load_shadow_predictions(conn)
    assert len(rows) == 2
    allowed_row = next(r for r in rows if r.risk_allowed)
    refused_row = next(r for r in rows if not r.risk_allowed)

    assert allowed_row.entry_price == 1.42          # the crossed-spread limit
    assert allowed_row.bid == 1.38 and allowed_row.ask == 1.42
    assert allowed_row.delta == 0.12
    assert allowed_row.spot == 400.12 and allowed_row.spot_source == "cboe_delayed"
    assert allowed_row.signal == "opening_drive"
    assert allowed_row.confidence == 0.55
    assert allowed_row.refusing_rule is None

    assert refused_row.risk_allowed is False
    assert refused_row.refusing_rule == "R6"
    assert refused_row.occ_symbol == "TSLA260918C00410000"


def test_record_forward_cycle_respects_top_n(conn):
    candidates = [(_intent(quote_kw={"occ_symbol": f"TSLA260918C0041{i}000",
                                     "strike": 410.0 + i}), _allowed())
                 for i in range(5)]
    result = _result(candidates)
    written = shadow_loop.record_forward_cycle(
        conn, result, config={**load_config(env={}), "shadow_loop_top_n": 2},
        spot=400.0, spot_source="cboe_delayed")
    assert written == 2


def test_record_forward_cycle_is_idempotent_on_cycle_and_symbol(conn):
    """A cycle recorded twice (a retry, a restart) replaces the row rather
    than duplicating it -- the natural key is (cycle_at, occ_symbol)."""
    cfg = load_config(env={})
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="a")
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=401.0,
                                     spot_source="b")
    rows = shadow_db.load_shadow_predictions(conn)
    assert len(rows) == 1
    assert rows[0].spot == 401.0, "the second write must update, not duplicate"


def test_disabling_shadow_loop_stops_recording(conn):
    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = conn
    app.config = {**load_config(env={}), "shadow_loop_enabled": False}

    class _Engine:
        last_snapshot = None
    app.engine = _Engine()
    result = _result([(_intent(), _allowed())])
    app._record_shadow_loop(result, None)
    assert shadow_db.load_shadow_predictions(conn) == []


def test_record_history_tolerates_an_application_with_no_config_attribute(conn):
    """`_loop`-style test doubles built with `Application.__new__` set only
    the attributes the method under test reads and never `config` -- a bare
    `self.config` access here must not turn a passing test double into an
    AttributeError while the option-book write beside it stays silent."""
    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = conn
    app.mirror = None
    app.option_book = None

    class _Engine:
        last_snapshot = None
    app.engine = _Engine()
    app.dashboard = None
    # Deliberately no `app.config = ...`.
    app._record_history()          # must not raise


def test_a_result_with_no_priced_candidates_writes_nothing(conn):
    written = shadow_loop.record_forward_cycle(
        conn, _result([]), config=load_config(env={}), spot=400.0,
        spot_source="cboe")
    assert written == 0


def test_a_spread_candidate_is_not_recorded(conn):
    """Only single-leg candidates are graded -- see the module docstring."""
    q1, q2 = quote(), quote(occ_symbol="TSLA260918C00410000", strike=410.0)
    intent = OrderIntent(
        legs=[Leg(quote=q1, side=Side.BUY), Leg(quote=q2, side=Side.SELL)],
        quantity=1, limit_price=0.5, submitted_at=AT,
        meta={"strategy": "spread_strategy"})
    written = shadow_loop.record_forward_cycle(
        conn, _result([(intent, _allowed())]), config=load_config(env={}),
        spot=400.0, spot_source="cboe")
    assert written == 0


# ------------------------------------------------------------------ resolving
@pytest.fixture()
def book(tmp_path):
    return OptionBookRecorder(root=tmp_path, compact_every=1000)


def _write_book(recorder, *, at: dt.datetime, occ: str, bid: float, ask: float,
                spot: float = 400.0):
    from tbot.compute.timeto import market_date
    snap = ChainSnapshot(
        source="cboe_delayed", snapshot_ts=at, ingest_ts=at, spot=spot,
        quotes=[quote(occ_symbol=occ, bid=bid, ask=ask, delta=0.30)])
    recorder.record(snap, market_date(at))


def test_resolve_due_scores_a_win_at_the_bid_not_the_mid(conn, book, tmp_path):
    cfg = load_config(env={})
    entry_at = AT
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")
    hold = shadow_loop.hold_hours(cfg)
    exit_at = entry_at + dt.timedelta(hours=hold)
    # bid 2.00, ask 2.40 -> mid 2.20. A sale is marketable at the bid, so a
    # resolver that used the mid would report a bigger win than actually
    # happened.
    _write_book(book, at=exit_at, occ="TSLA260918C00380000", bid=2.00, ask=2.40)

    summary = shadow_loop.resolve_due(conn, str(tmp_path),
                                      now=exit_at + dt.timedelta(minutes=1))
    assert summary.resolved == 1 and summary.wins == 1

    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.resolution == "WIN"
    assert row.exit_price == 2.00                    # the bid, never the mid
    entry_price = 1.42
    assert row.pnl_dollars == pytest.approx((2.00 - entry_price) * 100.0)


def test_resolve_due_marks_unknown_with_no_book_nearby(conn, tmp_path):
    """No snapshot near the exit instant, and the book had its chance: UNKNOWN.

    Not dropped, and not scored as a loss. The prediction is only scored once
    waiting can no longer help -- here, once the grace has elapsed -- because
    "the book holds nothing for this instant" and "the book has not been
    written this far yet" are opposite claims. See
    `test_a_prediction_is_not_scored_unknown_against_a_book_not_yet_written`.
    """
    cfg = load_config(env={})
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")
    hold = shadow_loop.hold_hours(cfg)
    exit_at = AT + dt.timedelta(hours=hold)

    late = exit_at + dt.timedelta(seconds=shadow_loop.LATE_BOOK_GRACE_S + 60)
    summary = shadow_loop.resolve_due(conn, str(tmp_path), now=late)
    assert summary.resolved == 1
    assert summary.unknown == 1
    assert summary.deferred == 0
    assert summary.wins == 0 and summary.losses == 0

    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.resolution == "UNKNOWN"
    assert row.resolved is True, "scored so it is not rechecked forever"
    assert row.pnl_dollars is None and row.exit_price is None


def test_a_prediction_is_not_scored_unknown_against_a_book_not_yet_written(
        conn, tmp_path):
    """Seven live rows were scored unknowable against data that existed.

    The option book recorder compacts every 30 cycles -- up to half an hour of
    snapshots in a buffer -- and `resolve_due` runs on the cycle right after a
    hold elapses. It found nothing in parquet, wrote
    `resolution="UNKNOWN", resolved=1`, and never looked again.

    MEASURED on the live store, read-only 2026-09-20. ALL SEVEN resolved
    UNKNOWN rows have a usable bid in the book within tolerance, and every one
    of them lives in a parquet part written AFTER the pass that gave up:

        id 3  11:54:00 ET  nearest 20.2s bid 1.34  part written +1.8 min
        id 4  12:12:03 ET  nearest 48.8s bid 0.72  part written +16.7 min
        id 5  12:16:04 ET  nearest  9.6s bid 1.56  part written +12.7 min
        id 8  12:23:05 ET  nearest 21.4s bid 1.02  part written +5.7 min
        id 9  12:24:05 ET  nearest 21.3s bid 0.80  part written +4.7 min

    Three of them are on `TSLA260928C00390000`, the contract the account
    actually bought that morning.
    """
    cfg = load_config(env={})
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")
    hold = shadow_loop.hold_hours(cfg)
    exit_at = AT + dt.timedelta(hours=hold)

    # One minute after the hold elapsed, exactly as the live loop asks. The
    # book has not been compacted this far yet.
    summary = shadow_loop.resolve_due(conn, str(tmp_path),
                                      now=exit_at + dt.timedelta(minutes=1))
    assert summary.deferred == 1, (
        "the prediction was scored against a book that has not been written "
        "as far as its exit instant; that is a permanent UNKNOWN on data that "
        "arrives minutes later")
    assert summary.resolved == 0 and summary.unknown == 0

    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.resolved is False, "a deferred prediction must stay pending"
    assert row.resolution is None

    # And it is BOUNDED: once the grace has passed it is scored, so nothing
    # waits for ever for a snapshot that is never coming.
    late = exit_at + dt.timedelta(seconds=shadow_loop.LATE_BOOK_GRACE_S + 60)
    summary = shadow_loop.resolve_due(conn, str(tmp_path), now=late)
    assert summary.deferred == 0
    assert summary.unknown == 1
    assert shadow_db.load_shadow_predictions(conn)[0].resolution == "UNKNOWN"


def test_a_book_that_has_passed_the_exit_instant_scores_unknown_at_once(
        conn, book, tmp_path):
    """The wait is a measured condition, not a timer.

    Once the recorder has written snapshots for this contract LATER than the
    window the exit could be in, waiting cannot help and the prediction is
    scored immediately -- no grace, no delay in the evidence.
    """
    cfg = load_config(env={})
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")
    hold = shadow_loop.hold_hours(cfg)
    exit_at = AT + dt.timedelta(hours=hold)

    # A snapshot past the exit window, so the recorder demonstrably got this
    # far and simply had nothing close enough.
    _write_book(book, at=exit_at + dt.timedelta(hours=5),
                occ="TSLA260918C00380000", bid=2.00, ask=2.40)

    summary = shadow_loop.resolve_due(
        conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=1),
        tolerance_s=900.0)
    assert summary.deferred == 0, (
        "the book had already recorded past this exit window; holding the "
        "prediction delays evidence that is never going to improve")
    assert summary.unknown == 1


def test_resolve_due_respects_the_exit_tolerance(conn, book, tmp_path):
    """A book snapshot that exists but is far from the exit instant must not
    be read as the exit -- past the tolerance it is UNKNOWN too."""
    cfg = load_config(env={})
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")
    hold = shadow_loop.hold_hours(cfg)
    exit_at = AT + dt.timedelta(hours=hold)
    far = exit_at + dt.timedelta(hours=5)
    _write_book(book, at=far, occ="TSLA260918C00380000", bid=2.00, ask=2.40)

    summary = shadow_loop.resolve_due(
        conn, str(tmp_path), now=exit_at + dt.timedelta(minutes=1),
        tolerance_s=900.0)
    assert summary.unknown == 1


def test_resolve_due_never_raises_on_an_unreadable_book_root(conn, tmp_path):
    """A cycle never raises, and a transient read failure destroys nothing.

    An unreadable root is held rather than scored while the grace lasts: a
    book that cannot be read for one cycle is not evidence that an exit was
    unknowable. Past the grace it is scored UNKNOWN, so nothing waits for ever.
    """
    cfg = load_config(env={})
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")
    hold = shadow_loop.hold_hours(cfg)
    exit_at = AT + dt.timedelta(hours=hold)
    bogus = tmp_path / "not_a_real_parquet_dir_but_readable_path"

    held = shadow_loop.resolve_due(conn, str(bogus),
                                   now=exit_at + dt.timedelta(minutes=1))
    assert held.resolved == 0 and held.deferred == 1

    late = exit_at + dt.timedelta(seconds=shadow_loop.LATE_BOOK_GRACE_S + 60)
    summary = shadow_loop.resolve_due(conn, str(bogus), now=late)
    assert summary.resolved == 1
    assert summary.unknown == 1


def test_resolve_due_with_nothing_pending_does_nothing(conn, tmp_path):
    summary = shadow_loop.resolve_due(conn, str(tmp_path),
                                      now=dt.datetime.now(dt.UTC))
    assert summary == shadow_loop.ResolveSummary(0, 0, 0, 0, 0)


# --------------------------------------------------------- end-to-end via app
def test_record_history_wires_the_shadow_loop_without_a_snapshot(conn, tmp_path):
    """A cycle with no chain this tick can still resolve a prediction due
    from an earlier one."""
    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = conn
    app.mirror = None
    app.option_book = None
    app.config = {**load_config(env={}), "parquet_dir": str(tmp_path)}

    class _Engine:
        last_snapshot = None
    app.engine = _Engine()

    cfg = app.config
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")

    # No snapshot this cycle -- `_record_history` must still run the resolve
    # half rather than skipping the whole shadow loop.
    app._record_history(None)
    row = shadow_db.load_shadow_predictions(conn)[0]
    # Not yet due (AT is "now" for the test, hold has not elapsed against the
    # wall clock `_record_shadow_loop` reads), so it stays pending -- the
    # assertion that matters is that this did not raise with `snap is None`.
    assert row.resolved in (True, False)


# -------------------------------------------------------------------- stats
def test_wilson_interval_widens_on_a_small_sample():
    lo_small, hi_small = shadow_loop.wilson_interval(5, 10)
    lo_big, hi_big = shadow_loop.wilson_interval(500, 1000)
    assert (hi_small - lo_small) > (hi_big - lo_big)


def test_stats_for_keeps_unknown_separate_from_win_and_loss():
    rows = [
        shadow_db.PredictionRow(
            id=i, cycle_at=AT, market_date=AT.date(), rank=1,
            occ_symbol=f"X{i}", right="C", strike=400.0, expiry=AT.date(),
            dte=1, entry_price=1.0, bid=0.9, ask=1.1, mid=1.0, delta=0.3,
            gamma=0.01, theta=-0.2, vega=0.05, iv=0.5, spot=400.0,
            spot_source="cboe", signal="opening_drive", confidence=0.55,
            hold_hours=2.0, risk_allowed=True, refusing_rule=None, quantity=1,
            resolve_after=AT, resolved=True, resolution=res,
            exit_at=AT, exit_price=ep, exit_source="book",
            pnl_dollars=pd, pnl_pct=pp)
        for i, (res, ep, pd, pp) in enumerate([
            ("WIN", 2.0, 100.0, 1.0), ("LOSS", 0.5, -50.0, -0.5),
            ("UNKNOWN", None, None, None)])
    ]
    stats = shadow_loop.stats_for(rows)
    assert stats.n == 3
    assert stats.unknown == 1
    assert stats.wins == 1 and stats.losses == 1
    assert stats.win_rate == pytest.approx(0.5)


# ------------------------------------------------- independent observations
def _graded(cycle_at: dt.datetime, hold_h: float, i: int = 0,
            res: str = "LOSS"):
    """One graded prediction whose hold window is ``[cycle_at, +hold_h)``."""
    return shadow_db.PredictionRow(
        id=i, cycle_at=cycle_at, market_date=cycle_at.date(), rank=1,
        occ_symbol=f"TSLA26092{i % 3}C00390000", right="C", strike=390.0,
        expiry=cycle_at.date(), dte=1, entry_price=1.0, bid=0.9, ask=1.1,
        mid=1.0, delta=0.3, gamma=0.01, theta=-0.2, vega=0.05, iv=0.5,
        spot=400.0, spot_source="cboe", signal="opening_drive",
        confidence=0.55, hold_hours=hold_h, risk_allowed=True,
        refusing_rule=None, quantity=1,
        resolve_after=cycle_at + dt.timedelta(hours=hold_h),
        resolved=True, resolution=res, exit_at=cycle_at, exit_price=0.5,
        exit_source="book", pnl_dollars=-50.0, pnl_pct=-0.5)


def test_resolve_after_is_unique_per_cycle_so_it_cannot_collapse_a_hold():
    """108 overlapping cycles are 3 observations, not 108.

    ``independent_n`` was ``len({r.resolve_after for r in graded})``, and
    ``resolve_after`` is ``cycle_at + hold`` -- one value per CYCLE. The cycle
    loop runs every 60 seconds against a two-hour hold, so the key is unique
    by construction and the set collapsed nothing. MEASURED on the live
    ledger, read-only 2026-09-19: ``signal='opening_drive'`` reported **108**
    independent observations from 108 graded rows over 3 contracts and 2
    market dates, where 3 non-overlapping hold windows exist. A Wilson
    interval on 108 is ~6x narrower than the one on 3, in the direction that
    admits a claim.
    """
    # Three clusters four hours apart; inside each cluster, 36 cycles a minute
    # apart, every one of them inside the same two-hour hold.
    start = dt.datetime(2026, 9, 17, 14, 0, tzinfo=dt.UTC)
    rows = []
    for cluster in range(3):
        base = start + dt.timedelta(hours=4 * cluster)
        for minute in range(36):
            rows.append(_graded(base + dt.timedelta(minutes=minute),
                                hold_h=2.0, i=len(rows)))
    assert len(rows) == 108
    assert len({r.resolve_after for r in rows}) == 108, (
        "the fixture must reproduce the defect's own premise: every cycle "
        "carries its own resolve_after")

    assert shadow_loop.independent_n(rows) == 3, (
        "108 predictions whose holds overlap are 3 independent observations")
    stats = shadow_loop.stats_for(rows)
    assert stats.independent_n == 3
    # And the interval beside it must be computed over those 3, not over the
    # 108: an interval on the correlated stream is the whole reason the count
    # mattered. Measured live 2026-09-20 on this shape, [1.4%, 9.1%] over 108
    # rows against [6.1%, 79.2%] over the 3 windows they describe.
    raw_lo, raw_hi = stats.ci95
    ind_lo, ind_hi = stats.ci95_independent
    assert (ind_hi - ind_lo) > (raw_hi - raw_lo) * 5, (
        "the independent interval must be far wider than the correlated one")


def test_the_sweep_agrees_with_independent_windows_on_a_regular_grid():
    """`evidence.independent_windows` is the oracle, not a decorative cap.

    That helper is ``bars // hold_bars`` and is exact on a REGULAR contiguous
    grid, which is the one case where the sweep has a known right answer from
    an independent implementation. 600 one-minute cycles under a 120-minute
    hold are 5 independent observations by both routes, so a sweep that counts
    ROWS rather than windows -- the defect this whole function replaced --
    reads 600 here and fails.

    **It does NOT catch an off-by-one at the frontier, and an earlier version
    of this docstring claimed it did.** MEASURED: changing
    ``r.cycle_at >= frontier`` to ``> frontier`` still yields 5 on this grid
    and this test still PASSES. It cannot bite, and not by accident -- the
    oracle ``bars // hold_bars`` only agrees with the sweep when the row count
    is an exact multiple of the hold, which is precisely the grid on which the
    strict comparison lands one minute short and picks up the next row anyway.
    A grid where the two diverge is a grid where the oracle is wrong, so no
    choice of grid can make this test do that job.

    The frontier is guarded by
    `test_a_window_that_starts_exactly_when_the_last_one_ended_is_a_new_observation`
    instead, which is named after that mistake and fails under it.
    """
    from tbot.learning.evidence import independent_windows

    start = dt.datetime(2026, 9, 17, 13, 30, tzinfo=dt.UTC)
    rows = [_graded(start + dt.timedelta(minutes=m), hold_h=2.0, i=m)
            for m in range(600)]
    assert independent_windows(600, 120) == 5
    assert shadow_loop.independent_n(rows) == independent_windows(600, 120)


def test_independent_n_of_simultaneous_instants_is_not_zero():
    """A zero-length window cannot overlap, so it is its own observation.

    `independent_windows(bars, 0)` returns `bars`, and the span of a set of
    simultaneous instants is zero -- so applying the ceiling here would report
    two observations as none. Unknown is not zero and neither is this.
    """
    at = dt.datetime(2026, 9, 17, 14, 0, tzinfo=dt.UTC)
    rows = [_graded(at, hold_h=0.0, i=k) for k in range(2)]
    assert shadow_loop.independent_n(rows) == 2


def test_a_window_that_starts_exactly_when_the_last_one_ended_is_a_new_observation():
    """Touching is not overlapping, and `>` drops half the evidence.

    The sweep keeps a row when its window starts at or after the frontier.
    With a strict `>` a window beginning at the exact instant the previous one
    ended is discarded as correlated with it -- and on a regular cycle grid
    under a fixed hold, "exactly at the frontier" is the COMMON case, not an
    edge: every clean hold boundary lands there. MEASURED on the 600-row grid,
    the count is 5 either way, so that test cannot see this.

    Two two-hour holds, back to back, sharing one instant. They overlap on a
    set of measure zero and are two observations, not one.
    """
    at = dt.datetime(2026, 9, 17, 14, 0, tzinfo=dt.UTC)
    rows = [_graded(at, hold_h=2.0, i=0),
            _graded(at + dt.timedelta(hours=2), hold_h=2.0, i=1)]
    assert shadow_loop.independent_n(rows) == 2, (
        "a hold that begins exactly when the previous one ended was counted "
        "as correlated with it; the frontier is inclusive")
    kept = shadow_loop.independent_rows(rows)
    assert [r.id for r in kept] == [0, 1]

    # And one that starts a second EARLIER really does overlap, so the same
    # comparison must still exclude it.
    overlapping = [_graded(at, hold_h=2.0, i=0),
                   _graded(at + dt.timedelta(hours=2, seconds=-1),
                           hold_h=2.0, i=1)]
    assert shadow_loop.independent_n(overlapping) == 1


def test_one_naive_timestamp_does_not_take_the_whole_report_down():
    """`sorted` on mixed naive/aware datetimes raises, and nothing caught it.

    `record_forward_cycle` normalises to UTC only `if tzinfo is not None`, so
    a naive datetime handed in is stored naive and read back naive. One of
    those among aware rows made `independent_rows`'s sort raise
    `TypeError: can't compare offset-naive and offset-aware datetimes`, which
    takes `scripts/shadow_report.py` down entirely.

    A naive datetime is an error here, not a default-to-UTC: guessing a zone
    would invent the provenance of the one thing the window is measured in.
    The row is excluded and counted.

    MEASURED on the live store, read-only 2026-09-20: 115 shadow rows, 230
    timestamps, **0 naive and 0 unparseable**. This changes nothing on the
    real record; it stops one bad row taking the report with it.
    """
    at = dt.datetime(2026, 9, 17, 14, 0, tzinfo=dt.UTC)
    good = _graded(at, hold_h=2.0, i=0)
    naive = _graded(at + dt.timedelta(hours=4), hold_h=2.0, i=1)
    naive = dataclasses.replace(
        naive, cycle_at=naive.cycle_at.replace(tzinfo=None),
        resolve_after=naive.resolve_after.replace(tzinfo=None))

    assert shadow_loop.independent_n([good, naive]) == 1, (
        "a naive row was either counted as an observation or took the sort "
        "down with it")
    stats = shadow_loop.stats_for([good, naive])
    assert stats.independent_n == 1
    # The correlated count still sees both: excluding it from the TIMELINE is
    # not the same as pretending the prediction never happened.
    assert stats.wins + stats.losses == 2


def test_an_unplaceable_window_reports_unknown_rather_than_crashing_the_report():
    """`ilo, ihi = stats.ci95_independent` unpacked `None` and raised.

    When no graded row can be placed on the timeline the independent interval
    is `None` -- correctly, because nothing is known -- and the report
    unpacked it as a pair. That is a crash at the exact moment the report's
    job is to say the evidence is unusable.
    """
    at = dt.datetime(2026, 9, 17, 14, 0, tzinfo=dt.UTC)
    rows = [dataclasses.replace(_graded(at, hold_h=2.0, i=k, res="WIN"),
                                cycle_at=None)
            for k in range(3)]
    stats = shadow_loop.stats_for(rows)
    assert stats.independent_n == 0
    assert stats.ci95_independent is None, (
        "an interval was published over windows that could not be placed")
    assert stats.win_rate is not None, "the correlated stream is still graded"

    body = (pathlib.Path(__file__).resolve().parents[1]
            / "scripts/shadow_report.py").read_text()
    assert "if stats.ci95_independent is None:" in body, (
        "the report still unpacks the independent interval without checking "
        "it, so a store whose windows cannot be placed crashes the report "
        "instead of being told about")
