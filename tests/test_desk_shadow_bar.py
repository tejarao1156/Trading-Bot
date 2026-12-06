"""DESK-SHADOW-BAR (item 19, 18 Nov 2026): the signal desk's what-if rows under the shared bar.

The desk is a SHADOW strategy. At the shared acting bar (0.33) it can never act: on 18 Nov 0 of
164 desk rows reached a contract, because the reading is cut by the chart cap and then the
contract score is the reading times flow, data quality and the other factors (about half of it).
So the desk produced no shadow trades and the operator could not see which of its views would
have won. This builds a RECORD-ONLY branch: for a view whose actable reading is at or over a
lower shadow bar and under the shared bar, the desk stages a plain record of the contract it would
pick at that lower bar, and a recorder writes it as a ``shadow_prediction`` row of a counterfactual
signal (``<tag>_below_bar``). No order intent is built, nothing is appended to what the desk
returns, and no decision of any strategy moves.

Each test is named after the mistake it prevents. The fixtures are ``test_signal_desk``'s: a hot
chart (RSI 82) gives six views (conviction, momentum and mean_reversion, each with its mirror) at a
reading of 0.78 and a contract score of 0.715, so a shared bar of 0.90 is not cleared and a shadow
bar of 0.70 is.
"""
from __future__ import annotations

import datetime as dt
import math

import pytest
from test_conviction import _regime
from test_signal_desk import NOW, _rows, chain  # noqa: F401  (fixture)

import tbot.shadow_learning.compute.signal_desk as desk_module
from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.config import load_config
from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.order import OrderIntent
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS, propose_signal_desk
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

SHARED_BAR = 0.90       # above the 0.78 readings: nothing clears, so nothing is a real intent
SHADOW_BAR = 0.70       # under the 0.715 contract score and the 0.78 reading
AT = dt.datetime(2026, 11, 18, 10, 30, tzinfo=ET)


@pytest.fixture()
def hot_view(chain):  # noqa: F811
    """RSI 82, rising and overbought: conviction, momentum and mean_reversion (and each mirror)
    all read, at 0.78, and score 0.715 on the two-contract chain."""
    return build_view(chain, [], now=NOW, chart=_regime(Momentum.RISING, Extension.OVERBOUGHT,
                                                          rsi=82))


@pytest.fixture()
def cfg():
    return load_config({}) | {"learning_act_threshold": 0.20}


def _propose(view, cfg, *, act_threshold=SHARED_BAR, shadow_bar=SHADOW_BAR, shadow_out=None,
             chart_cap=1.0, level=Level.L4_FULL, venue_is_remote=None, keep_silence=False):
    """The desk's call. ``shadow_out`` also receives one ``DeskSilence`` per signal (S-C7: why it read nothing) and, for a
    reading whose view was not staged, one ``DeskFate`` (F10: what became of it); this file is about the what-if VIEWS, so
    both are taken out of the list again unless ``keep_silence`` is asked for (``tests/test_signal_desk_silence.py`` and
    ``tests/test_a_desk_reading_left_no_row_and_no_reason.py`` ask)."""
    got = propose_signal_desk(
        view=view, rows=_rows(view, cfg), snapshot=view.snapshot, config=cfg, cap=250.0,
        act_threshold=act_threshold, chart_cap=chart_cap, level=level,
        venue_is_remote=venue_is_remote, shadow_bar=shadow_bar, shadow_out=shadow_out)
    if shadow_out is not None and not keep_silence:
        shadow_out[:] = [e for e in shadow_out if not hasattr(e, "silence_code") and not hasattr(e, "fate_code")]
    return got


def _paper(**over):
    return load_config(env={}) | over


def _ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _batch(views, *, at=AT, config=None):
    return shadow_loop.stage_desk_shadow(
        views, cycle_at=at, act_threshold=SHARED_BAR, shadow_bar=SHADOW_BAR, spot=356.55,
        spot_source="test")


def _views(hot_view, cfg, **kw):
    out: list = []
    _propose(hot_view, cfg, shadow_out=out, **kw)
    return out


# ---------------------------------------------------------------- the row is written
def test_a_desk_view_below_the_shadow_bar_wrote_a_what_if_row(hot_view, cfg, tmp_path):
    """The whole point: a view under the shared bar and over the shadow bar became a
    ``shadow_prediction`` row of its own counterfactual signal, through the real recorder."""
    views = _views(hot_view, cfg)
    assert {v.tag for v in views} == {
        "conviction", "conviction_inverted", "momentum", "momentum_inverted",
        "mean_reversion", "mean_reversion_inverted"}
    batch = _batch(views)
    assert batch is not None
    conn = _ledger(tmp_path)
    written = shadow_loop.record_desk_shadow(conn, batch, config=_paper())
    # Two contracts exist (one call, one put): the first signal to claim a contract in a cycle
    # keeps it, the other four collide on `(cycle_at, occ_symbol)`.
    assert written == 2
    rows = shadow_db.load_shadow_predictions(conn)
    assert len(rows) == 2
    assert {r.signal for r in rows} <= set(shadow_db.DESK_BELOW_BAR_SIGNALS)
    for r in rows:
        assert r.signal.endswith("_below_bar")
        assert r.risk_allowed is False
        assert r.refusing_rule == shadow_db.DESK_BELOW_BAR_RULE
        assert r.entry_price is not None and r.entry_price > 0.0
        assert r.confidence == pytest.approx(0.715, abs=0.01), (
            "the row carries the contract score, so any bar between the shadow and the shared "
            "bar can be applied offline")
        assert r.resolved is False


@pytest.mark.parametrize("odd", [1, 1.0, "true", "True", "1", "yes", [True]])
def test_a_one_or_the_word_true_turned_the_recorder_on(hot_view, cfg, tmp_path, odd):
    """Mutant M18 (item 19's verifier, 18 Nov 2026): the recorder's switch was read by truth. On a
    paper profile with a staged batch in hand, a `1` or the string `"true"` must write NOTHING, and
    the real boolean `True` writes the rows (the control, so the test cannot pass by staging
    nothing)."""
    batch = _batch(_views(hot_view, cfg))
    assert batch is not None and batch.rows, "the fixture must stage a batch"
    conn = _ledger(tmp_path)
    stats = shadow_loop.DeskShadowStats()

    written = shadow_loop.record_desk_shadow(
        conn, batch, config=_paper(signal_desk_shadow_bar_enabled=odd), stats=stats)

    assert written == 0, f"{odd!r} turned the desk what-if recorder on"
    assert shadow_db.load_shadow_predictions(conn) == []
    assert stats.cycles_staged == 0, "the recorder counted a cycle it was not switched on for"
    assert shadow_loop.record_desk_shadow(
        conn, batch, config=_paper(signal_desk_shadow_bar_enabled=True)) > 0, "the control"


def test_a_desk_view_at_the_shared_bar_is_not_a_what_if(hot_view, cfg):
    """A view that cleared the shared bar is a real intent, never also a what-if row."""
    out: list = []
    intents, _note = _propose(hot_view, cfg, act_threshold=0.20, shadow_out=out)
    assert intents, "the fixture must have real intents at a shared bar of 0.20"
    assert out == []


# ------------------------------------------------------- no order, no change in decision
def test_the_desk_shadow_bar_built_an_order_intent(hot_view, cfg):
    """Design A: the what-if is a plain record. With the shadow bar on, the desk's return value
    holds NO intent, and nothing staged is an ``OrderIntent`` or carries a leg."""
    out: list = []
    intents, _note = _propose(hot_view, cfg, shadow_out=out)
    assert intents == [], "a view under the shared bar became an order intent"
    assert out, "the fixture staged nothing, so this proved nothing"
    for view in out:
        assert not isinstance(view, OrderIntent)
        assert not hasattr(view, "legs") and not hasattr(view, "quantity")


_INTENT_CASES = [
    # (shared bar, shadow bar, a what-if is staged, a real intent is built). The fixture's six
    # views all read 0.78 and score 0.715, so a given shared bar clears all of them or none:
    (0.20, 0.10, False, True),    # every view clears the shared bar: real intents, no what-if
    (0.71, 0.70, False, True),    # clears on the score by a hair, the shadow bar just under it
    (0.75, 0.70, False, False),   # the reading clears, the contract score does not: neither
    (0.79, 0.70, True, False),    # the reading is under the shared bar: what-ifs, no real intent
    (SHARED_BAR, SHADOW_BAR, True, False),
]


@pytest.mark.parametrize("shared, shadow, staged, real", _INTENT_CASES)
def test_the_shadow_bar_changed_the_set_of_real_intents(hot_view, cfg, shared, shadow, staged, real):
    """The bar can only ADD what-if records. Same readings with the bar on and off give the
    identical real intents and the identical note.

    Item 19's verifier (18 Nov 2026, note 2) found the one case this had, a shared bar of 0.75 and
    a shadow bar of 0.70, staged NOTHING (the reading 0.78 clears 0.75, the contract score 0.715
    does not), so the comparison was `[] == []` and a desk that returned its what-if records among
    the real intents, or let the shadow bar into the real comparison, would have passed. The cases
    now include the ones that stage and the ones that build a real intent, and each says which it
    is, so a fixture that stops staging fails here and not silently.
    """
    off_intents, off_note = _propose(hot_view, cfg, act_threshold=shared, shadow_bar=None)
    out: list = []
    on_intents, on_note = _propose(hot_view, cfg, act_threshold=shared, shadow_bar=shadow,
                                   shadow_out=out)
    key = lambda i: (i.meta["strategy"], i.limit_price, i.quantity,   # noqa: E731
                     i.legs[0].quote.occ_symbol)
    assert bool(out) is staged, f"the case no longer stages as written: {len(out)} what-if view(s)"
    assert bool(off_intents) is real, f"the case no longer builds as written: {len(off_intents)}"
    assert [key(i) for i in on_intents] == [key(i) for i in off_intents]
    assert on_note == off_note
    for view in out:
        assert not isinstance(view, OrderIntent)
        assert view not in on_intents


def test_the_shadow_bar_cases_cover_both_a_staged_row_and_a_real_intent():
    """A guard on the cases themselves: at least one stages and at least one builds."""
    assert any(staged for *_x, staged, _r in _INTENT_CASES)
    assert any(real for *_x, _s, real in _INTENT_CASES)
    assert any(not staged and not real for *_x, staged, real in _INTENT_CASES)


def test_the_desk_note_changed_and_the_page_parser_broke(hot_view, cfg):
    """`/api/signals` parses the desk line (`_DESK_DIRECTION`). The what-if branch must add no
    text to it: the note is byte for byte the same with the shadow bar on or off."""
    _intents, off_note = _propose(hot_view, cfg, shadow_bar=None)
    out: list = []
    _intents, on_note = _propose(hot_view, cfg, shadow_out=out)
    assert out and on_note == off_note


def test_a_shadow_bar_above_the_shared_bar_staged_a_row(hot_view, cfg):
    """A bar at or above the shared bar stages nothing: the branch is only ever BELOW it."""
    for bar in (SHARED_BAR, SHARED_BAR + 0.05, 1.0):
        out: list = []
        _propose(hot_view, cfg, shadow_bar=bar, shadow_out=out)
        assert out == [], bar


def test_the_two_comparisons_used_two_bars(hot_view, cfg):
    """The shadow bar must reach BOTH comparisons: the reading (0.78) and the contract score
    (`rank_contracts`, 0.715). A bar of 0.75 is under the reading and over the score: the view
    passes the first and the contract is not actionable, so nothing is staged; 0.71 stages."""
    over_score: list = []
    _propose(hot_view, cfg, shadow_bar=0.75, shadow_out=over_score)
    assert over_score == [], "the shadow bar reached the reading but not the contract score"
    under_score: list = []
    _propose(hot_view, cfg, shadow_bar=0.71, shadow_out=under_score)
    assert len(under_score) == 6


def test_a_what_if_was_staged_for_a_view_under_the_shadow_bar(hot_view, cfg):
    """And a reading under the shadow bar itself stages nothing (0.78 < 0.79)."""
    out: list = []
    _propose(hot_view, cfg, shadow_bar=0.79, shadow_out=out)
    assert out == []


def test_the_shadow_branch_ran_on_a_money_gated_desk(hot_view, cfg):
    """The desk's money gate stops the what-if branch too: a prod profile, or a live run with no
    reading of the venue, stages nothing (and returns nothing real)."""
    for gated in (cfg | {"profile": "prod"}, cfg | {"dry_run": False}):
        out: list = []
        intents, _note = _propose(hot_view, gated, shadow_out=out, venue_is_remote=None)
        assert intents == [] and out == [], gated["profile"]
    out = []
    _propose(hot_view, cfg, shadow_out=out)
    assert out, "the control: the same desk on paper stages what-if views"


def test_the_shadow_bar_loosened_the_chart_cap(hot_view, cfg, monkeypatch):
    """The chart cap is untouched. Every `rank_contracts` call the desk makes gets the cap the
    proposer was given, the shadow bar is passed only as the bar, and the cap still binds what the
    what-if sees: a chart-carried reading is held to 0.264, so its actable value and its contract
    score stay at or under the cap. (A bar under the cap, 0.20, is what lets these rows exist; the
    cap is not the barrier any more only because no order can follow.)"""
    seen: list[tuple[float, float]] = []
    real = desk_module.rank_contracts

    def spy(*args, **kwargs):
        seen.append((kwargs["chart_cap"], kwargs["act_threshold"]))
        return real(*args, **kwargs)

    monkeypatch.setattr(desk_module, "rank_contracts", spy)
    out: list = []
    _propose(hot_view, cfg, chart_cap=0.264, shadow_bar=0.20, shadow_out=out)
    assert out, "the what-if branch staged nothing, so this proved nothing"
    assert seen and {cap for cap, _bar in seen} == {0.264}
    assert {bar for _cap, bar in seen} == {0.20}
    for view in out:
        assert view.actable <= 0.264 + 1e-9, "the chart cap did not bind the what-if reading"
        assert view.score <= 0.264 + 1e-9, "the chart cap did not bind the what-if score"
    # a bar over the cap stages nothing for a chart-carried reading: the cap is not bypassed
    over: list = []
    _propose(hot_view, cfg, chart_cap=0.264, shadow_bar=0.30, shadow_out=over)
    assert over == []


# ------------------------------------------------- a fault never costs the cycle
def test_a_fault_in_the_desk_what_if_recorder_stopped_the_cycle(hot_view, cfg, monkeypatch):
    """The what-if branch runs inside the proposer's hot path every cycle. A raise there must be
    logged and recorded, never propagated: the desk's real intents, its note and the other signals
    are unchanged. Here the "up" views sit under the shared bar (so they are what-ifs) and every
    what-if pricing call raises, while the "down" views clear the bar and are real intents."""
    monkeypatch.setattr(desk_module, "_actable",
                        lambda reading, chart_cap: 0.65 if reading.direction == "up" else 0.78)
    real = desk_module._best_intent

    def boom(reading, **kwargs):
        if kwargs["act_threshold"] == 0.60:
            raise RuntimeError("the what-if pricing failed")
        return real(reading, **kwargs)

    monkeypatch.setattr(desk_module, "_best_intent", boom)
    base_intents, base_note = _propose(hot_view, cfg, act_threshold=0.70, shadow_bar=None)
    assert base_intents, "the fixture must have real intents (the down views) for this to prove anything"
    out: list = []
    intents, note = _propose(hot_view, cfg, act_threshold=0.70, shadow_bar=0.60, shadow_out=out)
    key = lambda i: (i.meta["strategy"], i.limit_price, i.legs[0].quote.occ_symbol)   # noqa: E731
    assert [key(i) for i in intents] == [key(i) for i in base_intents]
    assert note == base_note
    faults = [o for o in out if hasattr(o, "cause")]
    assert len(faults) == 3, "one fault record per up view"
    assert all("RuntimeError" in f.cause for f in faults)


def test_a_fault_staging_the_what_if_batch_raised(hot_view, cfg):
    """`stage_desk_shadow` is called from the proposer: garbage in, never an exception."""
    assert shadow_loop.stage_desk_shadow(
        [object(), None, 3], cycle_at=AT, act_threshold=SHARED_BAR, shadow_bar=SHADOW_BAR,
        spot=None, spot_source=None) is None


def test_a_fault_in_the_recorder_raised_into_the_shadow_loop(hot_view, cfg, tmp_path):
    """`record_desk_shadow` never raises, whatever the connection or the batch is. A closed
    connection counts a failure and writes nothing."""
    batch = _batch(_views(hot_view, cfg))
    conn = _ledger(tmp_path)
    conn.close()
    stats = shadow_loop.DeskShadowStats()
    assert shadow_loop.record_desk_shadow(conn, batch, config=_paper(), stats=stats) == 0
    assert stats.failures >= 1 and stats.last_failure


def test_a_staged_fault_reached_no_row_and_counted_as_a_failure(hot_view, cfg, tmp_path):
    """A fault the desk recorded travels in the batch and is counted by the recorder."""
    fault = desk_module.DeskShadowFault(tag="momentum", cause="RuntimeError: x")
    batch = _batch([fault])
    assert batch is not None and batch.rows == () and batch.faults
    conn = _ledger(tmp_path)
    stats = shadow_loop.DeskShadowStats()
    assert shadow_loop.record_desk_shadow(conn, batch, config=_paper(), stats=stats) == 0
    assert stats.failures == 1 and "RuntimeError" in (stats.last_failure or "")
    assert shadow_db.load_shadow_predictions(conn) == []


# --------------------------------------------------- the daily ceiling, read from the table
def _ten_batches(hot_view, cfg, n):
    views = _views(hot_view, cfg)
    return [_batch(views, at=AT + dt.timedelta(minutes=i)) for i in range(n)]


def test_the_desk_what_if_rows_ran_past_their_daily_cap(hot_view, cfg, tmp_path):
    """Two rows a cycle, ceiling 5: the sixth row is declined, counted over the ceiling, and a
    restart (a new stats object on the same table) does not reset the count."""
    conn = _ledger(tmp_path)
    config = _paper(shadow_signal_desk_max_rows_per_day=5)
    stats = shadow_loop.DeskShadowStats()
    for batch in _ten_batches(hot_view, cfg, 4):
        shadow_loop.record_desk_shadow(conn, batch, config=config, stats=stats)
    rows = shadow_db.load_shadow_predictions(conn)
    assert len(rows) == 5
    assert stats.rows_over_ceiling >= 3
    # A restart: nothing in process remembers the count, the table does.
    fresh = shadow_loop.DeskShadowStats()
    later = _batch(_views(hot_view, cfg), at=AT + dt.timedelta(minutes=30))
    assert shadow_loop.record_desk_shadow(conn, later, config=config, stats=fresh) == 0
    assert len(shadow_db.load_shadow_predictions(conn)) == 5


def test_an_unreadable_row_count_wrote_a_row(hot_view, cfg, tmp_path, monkeypatch):
    """None is not zero: a count that cannot be read writes nothing (a ceiling that read an
    unreadable table as an empty day would be no ceiling)."""
    conn = _ledger(tmp_path)
    monkeypatch.setattr(shadow_db, "count_signal_rows", lambda *a, **k: None)
    stats = shadow_loop.DeskShadowStats()
    batch = _batch(_views(hot_view, cfg))
    assert shadow_loop.record_desk_shadow(conn, batch, config=_paper(), stats=stats) == 0
    assert shadow_db.load_shadow_predictions(conn) == []
    assert stats.failures >= 1


@pytest.mark.parametrize("ceiling", [0, -3, None, "many"])
def test_a_bad_ceiling_wrote_rows(hot_view, cfg, tmp_path, ceiling):
    """A zero, negative or unreadable ceiling writes nothing: never a looser reading."""
    conn = _ledger(tmp_path)
    config = _paper(shadow_signal_desk_max_rows_per_day=ceiling)
    shadow_loop.record_desk_shadow(conn, _batch(_views(hot_view, cfg)), config=config)
    assert shadow_db.load_shadow_predictions(conn) == []


def test_the_what_if_switch_off_wrote_a_row(hot_view, cfg, tmp_path):
    conn = _ledger(tmp_path)
    config = _paper(signal_desk_shadow_bar_enabled=False)
    assert shadow_loop.record_desk_shadow(
        conn, _batch(_views(hot_view, cfg)), config=config) == 0
    assert shadow_db.load_shadow_predictions(conn) == []


# ---------------------------------------------------------------- idempotency and honesty
def test_a_below_bar_row_was_written_twice(hot_view, cfg, tmp_path):
    """Idempotent on `(cycle_at, occ_symbol, signal)`: a replayed cycle updates, never
    duplicates, and an update is not counted against the day's ceiling."""
    conn = _ledger(tmp_path)
    batch = _batch(_views(hot_view, cfg))
    config = _paper(shadow_signal_desk_max_rows_per_day=2)
    shadow_loop.record_desk_shadow(conn, batch, config=config)
    shadow_loop.record_desk_shadow(conn, batch, config=config)
    assert len(shadow_db.load_shadow_predictions(conn)) == 2


def test_a_desk_view_with_no_priced_contract_became_a_row(hot_view, cfg):
    """A view whose contract has no usable price is skipped: never a row with an invented one."""
    views = _views(hot_view, cfg)
    import dataclasses

    for bad in (None, 0.0, -1.0, float("nan"), float("inf")):
        broken = [dataclasses.replace(v, limit_price=bad) for v in views]
        assert _batch(broken) is None, bad


def test_a_naive_cycle_stamp_was_recorded(hot_view, cfg, tmp_path):
    """A naive datetime is an error, not a default-to-UTC: nothing is written."""
    conn = _ledger(tmp_path)
    stats = shadow_loop.DeskShadowStats()
    batch = _batch(_views(hot_view, cfg), at=dt.datetime(2026, 11, 18, 10, 30))
    shadow_loop.record_desk_shadow(conn, batch, config=_paper(), stats=stats)
    assert shadow_db.load_shadow_predictions(conn) == []


def test_a_stage_outlived_its_cycle(hot_view, cfg, tmp_path):
    """`Application._record_shadow_loop` writes the batch only when it was staged on THIS
    cycle (`batch.cycle_at == result.at`), the way every sibling what-if does."""
    import tbot.app as app_module
    from tbot.web.api import DashboardState

    conn = _ledger(tmp_path)
    app = app_module.Application.__new__(app_module.Application)
    app.conn = conn
    app.config = _paper()
    dash = DashboardState(config={"symbol": "TSLA"})
    dash.desk_shadow = _batch(_views(hot_view, cfg), at=AT)
    app.dashboard = dash

    class _Engine:
        last_snapshot = None
    app.engine = _Engine()

    class _Result:
        def __init__(self, at):
            self.priced_candidates = []
            self.at = at

    app._record_shadow_loop(_Result(AT + dt.timedelta(minutes=1)), None)   # a LATER cycle
    assert shadow_db.load_shadow_predictions(conn) == [], "a stale stage was written"
    app._record_shadow_loop(_Result(AT), None)                              # this cycle
    assert len(shadow_db.load_shadow_predictions(conn)) == 2


def test_the_rotation_kept_a_later_tag_from_losing_every_collision():
    """Two views on the same side name the same contract and only the first keeps the row. The
    staged order rotates by the minute (as the desk's real intents do), so a later tag in
    `LIVE_SIGNALS` is not always the loser; and the same minute gives the same order."""
    from types import SimpleNamespace

    views = [SimpleNamespace(tag=t) for name in LIVE_SIGNALS for t in (name, f"{name}_inverted")]
    firsts = set()
    for minute in range(len(LIVE_SIGNALS)):
        at = NOW + dt.timedelta(minutes=minute)
        order = desk_module._rotated_views(views, now=at)
        assert sorted(v.tag for v in order) == sorted(v.tag for v in views)
        assert [v.tag for v in order] == [v.tag for v in desk_module._rotated_views(views, now=at)]
        # a parent stays beside its mirror
        names = [v.tag.removesuffix("_inverted") for v in order]
        assert all(names[i] == names[i + 1] for i in range(0, len(names), 2))
        firsts.add(order[0].tag.removesuffix("_inverted"))
    assert firsts == set(LIVE_SIGNALS), "one signal led every cycle: list position, not merit"


def test_the_what_if_record_is_finite_and_complete(hot_view, cfg):
    for v in _views(hot_view, cfg):
        assert v.direction in ("up", "down")
        assert math.isfinite(v.limit_price) and v.limit_price > 0.0
        assert math.isfinite(v.score) and SHADOW_BAR <= v.score < SHARED_BAR
        assert math.isfinite(v.actable) and SHADOW_BAR <= v.actable < SHARED_BAR
        assert v.quote.occ_symbol


def test_the_proposer_passed_the_shared_bar_and_the_chart_cap_unchanged():
    """The production call site hands the desk the SAME shared bar and chart cap
    `decision_levels` computed (never a recomputed or lowered one), plus the shadow bar and the
    out-list as their own keywords. A wiring check on `app._make_proposer`'s parse tree."""
    import ast
    import pathlib

    tree = ast.parse((pathlib.Path(desk_module.__file__).parents[2] / "app.py").read_text())
    maker = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name == "_make_proposer")
    call = next(n for n in ast.walk(maker) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name) and n.func.id == "propose_signal_desk")
    kw = {k.arg: ast.unparse(k.value) for k in call.keywords}
    assert kw["act_threshold"] == "act_threshold"
    assert kw["chart_cap"] == "chart_cap"
    assert kw["shadow_bar"] == "desk_bar"
    assert kw["shadow_out"] == "desk_shadow_out"
    assigns = {ast.unparse(a.targets[0]).strip("()"): ast.unparse(a.value) for a in ast.walk(maker)
               if isinstance(a, ast.Assign) and len(a.targets) == 1}
    assert assigns["chart_cap, act_threshold"] == "decision_levels(config)"
    assert assigns["desk_bar"] == "shadow_loop.desk_shadow_bar(config, act_threshold)"


def test_decision_levels_ignored_the_shadow_keys():
    """`decision_levels` (the shared bar and the chart cap, which every other proposer reads) is
    the same whatever the three shadow keys say."""
    from tbot.app import decision_levels

    base = load_config({})
    moved = base | {"signal_desk_shadow_bar_enabled": False,
                    "signal_desk_shadow_act_threshold": 0.05,
                    "shadow_signal_desk_max_rows_per_day": 1}
    assert decision_levels(moved) == decision_levels(base)


def test_a_shadow_branch_handed_a_cleared_reading_staged_a_view(hot_view, cfg):
    """The branch's own guard, tested on the helper directly (at the call site a cleared reading
    never reaches it): a reading at or over the shared bar, or a shadow bar that is not strictly
    under the shared bar, stages nothing; a reading between the bars stages."""
    from tbot.shadow_learning.research.lab_signals import reading_for

    reading = reading_for(hot_view, "conviction", invert=False, chart_cap=1.0)
    assert reading is not None

    def staged(*, actable, shadow_bar, act_threshold):
        out: list = []
        desk_module._stage_shadow_view(
            reading, actable=actable, tag="conviction", into=out, shadow_bar=shadow_bar,
            act_threshold=act_threshold, rows=_rows(hot_view, cfg), view=hot_view,
            snapshot=hot_view.snapshot, config=cfg, cap=250.0, chart_cap=1.0, level=Level.L4_FULL)
        return out

    assert len(staged(actable=0.78, shadow_bar=0.70, act_threshold=0.90)) == 1, "the control"
    assert staged(actable=0.80, shadow_bar=0.70, act_threshold=0.75) == [], "a cleared reading"
    assert staged(actable=0.70, shadow_bar=0.70, act_threshold=0.70) == [], "a bar equal to the shared bar"
    assert staged(actable=0.78, shadow_bar=0.95, act_threshold=0.90) == [], "a bar over the shared bar"
    assert staged(actable=0.78, shadow_bar=float("nan"), act_threshold=0.90) == []
    assert staged(actable=0.78, shadow_bar=0.70, act_threshold=float("inf")) == []


# ================================================= review fixes (item 19 review, 18 Nov 2026)
def test_a_rotation_fault_cost_the_desks_real_intents(hot_view, cfg, monkeypatch):
    """S1. The clock rotation of the staged views runs inside the desk every cycle. A raise there
    must never reach the desk's own loop: the real intents are unchanged and the failure is
    staged as a fault record."""
    monkeypatch.setattr(desk_module, "_actable",
                        lambda reading, chart_cap: 0.65 if reading.direction == "up" else 0.78)
    base, base_note = _propose(hot_view, cfg, act_threshold=0.70, shadow_bar=None)
    assert base, "the fixture must have real intents (the down views)"

    def boom(*a, **k):
        raise RuntimeError("rotation failed")

    monkeypatch.setattr(desk_module, "_rotated_views", boom)
    out: list = []
    intents, note = _propose(hot_view, cfg, act_threshold=0.70, shadow_bar=0.60, shadow_out=out)
    assert [i.meta["strategy"] for i in intents] == [i.meta["strategy"] for i in base]
    assert note == base_note
    views = [o for o in out if not hasattr(o, "cause")]
    faults = [o for o in out if hasattr(o, "cause")]
    assert len(views) == 3, "the what-if views are kept, unrotated, when the rotation fails"
    assert faults and all("RuntimeError" in f.cause for f in faults)


def test_the_desk_what_if_fault_log_was_not_throttled(hot_view, cfg, monkeypatch, caplog):
    """S2. A persistent fault in the what-if pricing logged a traceback per failing view per
    cycle (about 3 a minute, all day). Once per cause, like the recorder's `_logged_causes`; the
    fault records still reach the recorder every time."""
    import logging

    real = desk_module._best_intent

    def boom(reading, **kw):
        if kw["act_threshold"] == 0.60:
            raise RuntimeError("persistent fault")
        return real(reading, **kw)

    monkeypatch.setattr(desk_module, "_best_intent", boom)
    monkeypatch.setattr(desk_module, "_actable", lambda reading, chart_cap: 0.65)
    monkeypatch.setattr(desk_module, "_logged_shadow_causes", set())
    caplog.set_level(logging.DEBUG)
    faults = 0
    for _ in range(5):
        out: list = []
        _propose(hot_view, cfg, act_threshold=0.70, shadow_bar=0.60, shadow_out=out)
        faults += sum(1 for o in out if hasattr(o, "cause"))
    tracebacks = [r for r in caplog.records if r.levelno >= logging.WARNING and r.exc_info]
    assert len(tracebacks) == 1, f"{len(tracebacks)} tracebacks over 5 cycles"
    assert faults == 5 * 6, "every failing view must still reach the recorder as a fault"


def test_a_staging_fault_in_the_proposer_cost_the_cycle(hot_view, cfg, monkeypatch):
    """The proposer's own guard, end to end through the real `_make_proposer` closure:
    `stage_desk_shadow` raising leaves no stage and costs the cycle nothing."""
    import tbot.app as app_mod
    from tbot.engine import CycleResult
    from tbot.web.api import DashboardState

    monkeypatch.setattr(app_mod, "publish_view", lambda *a, **k: hot_view)
    cfg2 = cfg | {"learning_act_threshold": 0.90}

    def boom(*a, **k):
        raise RuntimeError("stage failed")

    monkeypatch.setattr(shadow_loop, "stage_desk_shadow", boom)
    state = DashboardState(config=cfg2)
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)
    intents = app_mod._make_proposer(cfg2, state)(hot_view.snapshot, [], result)
    assert state.desk_shadow is None
    assert not any(i.meta.get("strategy") in desk_module.LIVE_SIGNALS for i in intents)


def test_a_what_if_view_reached_the_proposers_intents(hot_view, cfg, monkeypatch):
    """End to end through the real `_make_proposer`: with the shadow bar on and off the proposer
    returns the same intents and the same errors; a batch is staged only when on, stamped with
    this cycle, and it holds no order."""
    import tbot.app as app_mod
    from tbot.engine import CycleResult
    from tbot.web.api import DashboardState

    monkeypatch.setattr(app_mod, "publish_view", lambda *a, **k: hot_view)
    seen = {}
    for label, enabled in (("on", True), ("off", False)):
        cfg2 = cfg | {"learning_act_threshold": 0.90, "signal_desk_shadow_bar_enabled": enabled}
        state = DashboardState(config=cfg2)
        result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)
        intents = app_mod._make_proposer(cfg2, state)(hot_view.snapshot, [], result)
        seen[label] = (sorted((i.meta.get("strategy"), i.limit_price) for i in intents),
                       list(result.errors), state.desk_shadow)
    assert seen["on"][0] == seen["off"][0]
    assert seen["on"][1] == seen["off"][1]
    assert seen["off"][2] is None
    batch = seen["on"][2]
    assert batch is not None and batch.rows
    assert batch.act_threshold == 0.90 and batch.shadow_bar == 0.08
    assert batch.cycle_at == NOW
    assert not any(isinstance(r, OrderIntent) for r in batch.rows)


def test_the_what_if_row_was_priced_at_the_mid_or_sized_by_the_desk(hot_view, cfg, tmp_path):
    """S3. The row's entry price is the limit the desk would have offered (the ask, rounded the
    way the desk rounds), never the mid, and its quantity is 1 whatever the desk's own sizing."""
    views = _views(hot_view, cfg)
    conn = _ledger(tmp_path)
    shadow_loop.record_desk_shadow(conn, _batch(views), config=_paper())
    rows = shadow_db.load_shadow_predictions(conn)
    assert rows
    by_occ = {v.quote.occ_symbol: v for v in views}
    for r in rows:
        view = next(v for v in views if v.quote.occ_symbol == r.occ_symbol)
        assert r.entry_price == pytest.approx(view.limit_price)
        assert r.mid is not None and r.entry_price != pytest.approx(r.mid), (
            "the fixture's limit (the ask) must differ from the mid for this to prove anything")
        assert r.quantity == 1
    assert len(by_occ) == len(rows)


def test_an_update_was_counted_against_the_days_ceiling(hot_view, cfg, tmp_path):
    """S3. A replayed batch updates its rows and does not use the day's ceiling. With a ceiling
    of 2: the batch (2 rows) is written, replayed (2 updates, nothing over the ceiling), and a
    later batch's 2 rows are declined and counted."""
    conn = _ledger(tmp_path)
    config = _paper(shadow_signal_desk_max_rows_per_day=2)
    stats = shadow_loop.DeskShadowStats()
    views = _views(hot_view, cfg)
    first = _batch(views, at=AT)
    assert shadow_loop.record_desk_shadow(conn, first, config=config, stats=stats) == 2
    assert shadow_loop.record_desk_shadow(conn, first, config=config, stats=stats) == 2
    assert stats.rows_over_ceiling == 0, "an update was counted against the ceiling"
    later = _batch(views, at=AT + dt.timedelta(minutes=1))
    assert shadow_loop.record_desk_shadow(conn, later, config=config, stats=stats) == 0
    assert stats.rows_over_ceiling == 2
    assert len(shadow_db.load_shadow_predictions(conn)) == 2


def test_the_call_site_rotation_never_ran(hot_view, cfg):
    """S3. The staged views are rotated by the minute INSIDE `propose_signal_desk` (the helper
    alone being right is not enough): the same readings a minute apart stage in a different
    order, and the same minute gives the same order."""
    orders = []
    for minute in (0, 1, 2, 0):
        view = build_view(hot_view.snapshot, [], now=NOW + dt.timedelta(minutes=minute),
                          chart=_regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82))
        out: list = []
        propose_signal_desk(
            view=view, rows=_rows(view, cfg), snapshot=view.snapshot, config=cfg, cap=250.0,
            act_threshold=SHARED_BAR, chart_cap=1.0, level=Level.L4_FULL, venue_is_remote=None,
            shadow_bar=0.60, shadow_out=out)
        orders.append([v.tag for v in out if not hasattr(v, "silence_code")])     # the views, not S-C7's reasons
    assert all(len(o) == 6 for o in orders)
    assert orders[0] != orders[1] != orders[2], "the staged order did not rotate by the minute"
    assert orders[0] == orders[3]


def test_the_desk_ceiling_was_logged_every_cycle(hot_view, cfg, tmp_path, caplog):
    """S5. Hitting the day's ceiling is said once per market date (and the counter says how many
    rows were declined), not every cycle and not never."""
    import logging

    import tbot.app as app_mod
    from tbot.web.api import DashboardState

    conn = _ledger(tmp_path)
    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = conn
    app.config = _paper(shadow_signal_desk_max_rows_per_day=2)
    app.dashboard = DashboardState(config={"symbol": "TSLA"})

    class _Engine:
        last_snapshot = None
    app.engine = _Engine()

    class _Result:
        def __init__(self, at):
            self.priced_candidates = []
            self.at = at

    views = _views(hot_view, cfg)
    caplog.set_level(logging.INFO)
    for minute in range(4):
        at = AT + dt.timedelta(minutes=minute)
        app.dashboard.desk_shadow = _batch(views, at=at)
        app._record_shadow_loop(_Result(at), None)
    said = [r for r in caplog.records if "desk what-if" in r.getMessage()
            and "ceiling" in r.getMessage()]
    assert len(said) == 1, [r.getMessage() for r in said]
    assert "2026-11-18" in said[0].getMessage() and "2" in said[0].getMessage()
    # the next market date says it again
    next_day = AT + dt.timedelta(days=1)
    app.dashboard.desk_shadow = _batch(views, at=next_day)
    app._record_shadow_loop(_Result(next_day), None)
    app.dashboard.desk_shadow = _batch(views, at=next_day + dt.timedelta(minutes=1))
    app._record_shadow_loop(_Result(next_day + dt.timedelta(minutes=1)), None)
    app.dashboard.desk_shadow = _batch(views, at=next_day + dt.timedelta(minutes=2))
    app._record_shadow_loop(_Result(next_day + dt.timedelta(minutes=2)), None)
    said = [r for r in caplog.records if "desk what-if" in r.getMessage()
            and "ceiling" in r.getMessage()]
    assert len(said) == 2


def test_the_desk_stats_counter_had_no_reader():
    """S5. The recorder's in-process counters live on the Application (logged, not served), so
    the dashboard carries no field nobody reads."""
    from tbot.web.api import DashboardState

    assert "desk_shadow_stats" not in DashboardState.__dataclass_fields__
    assert "desk_shadow" in DashboardState.__dataclass_fields__


def test_a_batch_held_two_views_on_one_contract(hot_view, cfg):
    """Two views on one contract in one cycle can only ever keep one row (the table is unique on
    `(cycle_at, occ_symbol)`): the batch holds the FIRST, in the desk's rotated order, so the
    others are not written, queried or counted as declined by the ceiling."""
    views = _views(hot_view, cfg)
    assert len(views) == 6
    batch = _batch(views)
    assert batch is not None
    assert [r.quote.occ_symbol for r in batch.rows] == sorted({v.quote.occ_symbol for v in views},
                                                              key=[v.quote.occ_symbol for v in views].index)
    assert len(batch.rows) == len({v.quote.occ_symbol for v in views}) == 2
    firsts = {}
    for v in views:
        firsts.setdefault(v.quote.occ_symbol, v.tag)
    assert {r.tag for r in batch.rows} == set(firsts.values())
