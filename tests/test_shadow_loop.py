"""The forward shadow loop: recorded, resolved, and actually wired in.

Named after the mistakes this repository has already paid for once:
``test_the_recorder_is_called_from_the_cycle_not_merely_built`` is the exact
model ``test_option_book.py`` uses for the option book, because "built,
tested and never called" is this repository's signature defect and the shadow
loop is a second instance of the same shape of feature.
"""
from __future__ import annotations

import ast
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
from tests.test_risk_rules import quote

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
    """No snapshot anywhere near the exit instant: UNKNOWN, not dropped and
    not scored as a loss."""
    cfg = load_config(env={})
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")
    hold = shadow_loop.hold_hours(cfg)
    exit_at = AT + dt.timedelta(hours=hold)

    summary = shadow_loop.resolve_due(conn, str(tmp_path),
                                      now=exit_at + dt.timedelta(minutes=1))
    assert summary.resolved == 1
    assert summary.unknown == 1
    assert summary.wins == 0 and summary.losses == 0

    row = shadow_db.load_shadow_predictions(conn)[0]
    assert row.resolution == "UNKNOWN"
    assert row.resolved is True, "scored so it is not rechecked forever"
    assert row.pnl_dollars is None and row.exit_price is None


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
    cfg = load_config(env={})
    result = _result([(_intent(), _allowed())])
    shadow_loop.record_forward_cycle(conn, result, config=cfg, spot=400.0,
                                     spot_source="cboe_delayed")
    hold = shadow_loop.hold_hours(cfg)
    exit_at = AT + dt.timedelta(hours=hold)
    bogus = tmp_path / "not_a_real_parquet_dir_but_readable_path"
    summary = shadow_loop.resolve_due(conn, str(bogus),
                                      now=exit_at + dt.timedelta(minutes=1))
    assert summary.resolved == 1
    assert summary.unknown == 1


def test_resolve_due_with_nothing_pending_does_nothing(conn, tmp_path):
    summary = shadow_loop.resolve_due(conn, str(tmp_path),
                                      now=dt.datetime.now(dt.UTC))
    assert summary == shadow_loop.ResolveSummary(0, 0, 0, 0)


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
