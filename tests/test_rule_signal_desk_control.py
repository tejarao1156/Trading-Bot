"""The ``signal_desk@base`` control: the desk's three bar-only signals and their mirrors
(LEARNING-LOOP T1.3, T1.5; register R3a-F10; group G12, 17 Nov 2026).

The live desk runs five signals, each as itself and as an ``_inverted`` mirror
(``signal_desk.propose_signal_desk``). Three of them read the chart and the data accuracy only
(``momentum``, ``mean_reversion``, ``macd_cross``); the other two need news and gamma readings the bot
does not record and are refused as bases. The control is the three, six streams in all, each stream
one rule file because the format names one signal per base (``rules/seed/signal_desk_*@base.json``).
Every test is named after the mistake it guards.
"""
from __future__ import annotations

import ast
import datetime as dt
import itertools
import json
import pathlib

import pytest

from tbot.compute.confidence import assess_data
from tbot.config import DRIVE_TRIGGER_RANGES
from tbot.market_calendar import session_for
from tbot.shadow_learning.research import lab_signals
from tbot.shadow_learning.rules import adapters, bases, exit_rules, interpret
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.shadow_learning.rules.research import replay
from tests._rule_loop_support import frozen_for_tests, seed_rule, with_path
from tests._rule_replay_support import (
    SEED_DIR,
    SESSIONS,
    book_quote,
    book_snapshot,
    chain,
    down_then_flat,
    history_bars,
    history_end,
    make_frozen,
    make_rule,
    path_bars,
)
from tests.test_rule_replay_session import D2, EVERY, FLOAT, World

DAY = SESSIONS[-1]
OPEN = session_for(DAY).open

SIGNALS = ("momentum", "mean_reversion", "macd_cross")
SEEDS = {
    "signal_desk_momentum@base": ("momentum", False),
    "signal_desk_mean_reversion@base": ("mean_reversion", False),
    "signal_desk_macd_cross@base": ("macd_cross", False),
    "signal_desk_momentum_inverted@base": ("momentum", True),
    "signal_desk_mean_reversion_inverted@base": ("mean_reversion", True),
    "signal_desk_macd_cross_inverted@base": ("macd_cross", True),
}


def _plan(seed: str, frozen=None) -> interpret.Plan:
    return interpret.plan_for(make_rule(seed, frozen or make_frozen()), float_dollars=FLOAT)


def _surge() -> list[float]:
    """+0.12 a minute for 60 minutes from the last close: on the history, momentum reads up and
    mean reversion reads down from about minute 20 (found by search; pinned below)."""
    start = history_end()
    return [start + 0.12 * (i + 1) for i in range(60)]


def _fall() -> list[float]:
    """-0.12 a minute for 60 minutes: the MACD histogram crosses down at the start and RSI is
    oversold from about minute 15, so mean reversion reads up."""
    start = history_end()
    return [start - 0.12 * (i + 1) for i in range(60)]


def _view(frozen, closes, minute: float, *, rows=None, second: float = 5.0):
    bars = history_bars() + path_bars(DAY, closes, history_end())
    now = OPEN + dt.timedelta(minutes=minute, seconds=second)
    at = now - dt.timedelta(seconds=3)
    snap = adapters.chain_snapshot_from_book(book_snapshot(at, rows or chain(at)))
    return interpret.build_view(now=now, one_minute=bars, snapshot=snap, frozen=frozen)


# ------------------------------------------------------------------------- the fixtures hold
def test_the_fixture_paths_still_fire_the_desk_signals_they_are_used_for():
    """If a signal's own rule moves, this says so instead of every test below failing blind."""
    frozen = make_frozen()
    chart = _view(frozen, _surge(), 25).features.regime
    desk = interpret._DeskView(chart=chart, accuracy=interpret._desk_accuracy())
    assert lab_signals.reading_for(desk, "momentum").direction == "up"
    assert lab_signals.reading_for(desk, "mean_reversion").direction == "down"
    cross = _view(frozen, _fall(), 7).features.regime
    desk = interpret._DeskView(chart=cross, accuracy=interpret._desk_accuracy())
    assert lab_signals.reading_for(desk, "macd_cross").direction == "down"


# -------------------------------------------------------------------- the six control files
def test_a_signal_desk_signal_was_left_out_of_the_control_files():
    on_disk = {p.stem for p in SEED_DIR.glob("signal_desk_*@base.json")}
    assert on_disk == set(SEEDS)


def test_an_inverted_mirror_was_left_out_of_signal_desk_at_base():
    """The desk fires each signal and its ``_inverted`` mirror (R3a-F10): six streams, not three."""
    for rule_id, (signal, inverted) in SEEDS.items():
        raw = seed_rule(rule_id)
        assert raw["status_wanted"] == "control" and raw["rule_id"] == rule_id
        assert raw["entry"]["base"] == f"signal_desk:{signal}"
        assert raw["entry"]["direction"] == ("inverse" if inverted else "base")
        assert vocab.CONTROL_RULE_IDS[rule_id] == f"signal_desk:{signal}"
    assert sum(1 for _s, inv in SEEDS.values() if inv) == 3


@pytest.mark.parametrize("rule_id", sorted(SEEDS))
def test_a_desk_control_seed_was_refused_by_the_validator(rule_id, tmp_path):
    rule = sc.validate_rule(seed_rule(rule_id), frozen=frozen_for_tests(tmp_path))
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    assert rule.status_wanted == "control" and rule.origin == "claude"
    assert rule.data["paper_setting"] is None and rule.data["stated_reason"] is None


@pytest.mark.parametrize("rule_id, path, value, word", [
    ("signal_desk_momentum@base", "instrument.dte_min", 0, "dte_min"),
    ("signal_desk_momentum@base", "instrument.cost_cap", 250.0, "cost_cap"),
    ("signal_desk_mean_reversion@base", "exit.stop_fraction", 0.5, "stop_fraction"),
    ("signal_desk_macd_cross@base", "risk.max_open_lots", 1, "max_open_lots"),
    ("signal_desk_momentum_inverted@base", "entry.direction", "base", "direction"),
    ("signal_desk_momentum@base", "entry.direction", "inverse", "direction"),
])
def test_a_desk_control_whose_blocks_are_not_the_desks_was_accepted(rule_id, path, value, word,
                                                                      tmp_path):
    """A control is the desk as the freeze runs it. A mirror that says ``base`` (or the other way
    round) would be the parent twice, or the mirror under the parent's name."""
    out = sc.validate_rule(with_path(seed_rule(rule_id), path, value),
                           frozen=frozen_for_tests(tmp_path))
    assert isinstance(out, sc.Refusal)
    assert word in out.reason and "must be the" in out.reason


def test_a_desk_control_id_took_a_different_signals_base(tmp_path):
    out = sc.validate_rule(
        with_path(seed_rule("signal_desk_momentum@base"), "entry.base", "signal_desk:macd_cross"),
        frozen=frozen_for_tests(tmp_path))
    assert isinstance(out, sc.Refusal) and "momentum" in out.reason


# ------------------------------------------------------------------- the blocks it is derived to
def test_the_desk_control_blocks_were_not_the_desks_own_values():
    c = make_frozen()
    for rule_id, (signal, inverted) in SEEDS.items():
        got = bases.control_blocks(rule_id, f"signal_desk:{signal}", c)
        assert got is not None
        assert got["entry"] == {"base": f"signal_desk:{signal}",
                                "direction": "inverse" if inverted else "base",
                                "window": None, "conditions": []}
        # the desk's candidate universe (app._candidate_universe): R18's one-day floor, the
        # frozen delta band, the cost cap and the spread cap, out to the traded window
        assert got["instrument"] == {
            "side": "follow", "dte_min": 1, "dte_max": c["max_dte"],
            "delta_min": c["single_leg_delta_min"], "delta_max": c["single_leg_delta_max"],
            "cost_cap": c["max_cost_per_contract"], "max_spread_share": c["max_spread_fraction"]}
        # the desk's lots leave through the shared ladder, as the drive's and MACD/RSI's do
        assert got["exit"]["overnight"] is False
        assert got["exit"]["stop_fraction"] == c["stop_fraction"]
        assert got["exit"]["max_hold_minutes"] == round(c["max_hold_hours"] * 60)
        # R16 is the desk's only per-day cap; the desk has no fire cap of its own
        assert got["risk"]["entries_per_day"] == c["max_trades_per_day"]
        assert got["risk"]["max_open_lots"] == c["max_concurrent_positions"]
        assert got["risk"]["cooloff_minutes"] == round(c["reentry_after_profit_cooloff_minutes"])


def test_the_desk_signals_other_than_the_three_got_blocks():
    c = make_frozen()
    assert bases.control_blocks("signal_desk_momentum@base", "signal_desk:conviction", c) is None
    assert bases.control_blocks("signal_desk_x@base", "signal_desk:momentum", c) is None
    # a control id for another strategy still reads that strategy's own blocks
    assert bases.control_blocks("long_term@base", "long_term", c) == bases.base_blocks(
        "long_term", c)
    # and a model rule on a desk base is still not filled from values it has no author for
    assert bases.base_blocks("signal_desk:momentum", c) is None


def test_the_desk_control_came_from_a_key_the_freeze_did_not_record():
    broken = {k: v for k, v in make_frozen().items() if k != "max_trades_per_day"}
    assert bases.control_blocks("signal_desk_momentum@base", "signal_desk:momentum",
                                broken) is None


def _gate_note(gate: str) -> str:
    return {g.gate: g.note for g in interpret.gate_table("signal_desk:momentum")}[gate]


def test_the_desk_decay_ceiling_note_named_a_stand_in_the_desk_does_not_use():
    """G12 review F2. The gate note said the drive's decay horizon "stands in for the desk's decay
    ceiling (max_hold_hours)", and a test pinned the two keys equal. The live desk takes its decay
    ceiling from ``entry_decay_horizon_hours`` itself, so nothing stands in for anything and the
    two keys may differ without the replay being wrong."""
    note = _gate_note("candidate universe")
    assert "stands in" not in note and "max_hold_hours" not in note
    assert "entry_decay_horizon_hours" in note and "the key the desk's own" in note


def _calls_named(tree: ast.AST, name: str) -> list[ast.Call]:
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call)
            and (getattr(node.func, "id", None) == name
                 or getattr(node.func, "attr", None) == name)]


def test_the_desk_did_not_take_its_decay_ceiling_from_the_entry_decay_horizon():
    """The premise of the note above, read from the live code: ``app`` hands the desk's
    ``_candidate_universe`` exit rules whose ``max_hold_hours`` is
    ``entry_decay_horizon_hours(config)``. If that call changes, the note is wrong again."""
    tree = ast.parse((pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
                      ).read_text())
    found = []
    for call in _calls_named(tree, "_candidate_universe"):
        for keyword in call.keywords:
            if keyword.arg != "exit_rules" or not isinstance(keyword.value, ast.Call):
                continue
            for inner in _calls_named(keyword.value, "replace"):
                for pair in inner.keywords:
                    if (pair.arg == "max_hold_hours" and isinstance(pair.value, ast.Call)
                            and getattr(pair.value.func, "id", None)
                            == "entry_decay_horizon_hours"):
                        found.append(call.lineno)
    assert found, "no _candidate_universe call hands the desk entry_decay_horizon_hours"


# ----------------------------------------------------------------- one view, built from bars
def test_signal_desk_at_base_took_its_accuracy_from_a_chain_it_does_not_have():
    """The replay has no ``assess_data`` score for a recorded minute: the control declares one
    (the lowest that clears the desk's own bar) and says so. It must not read it off the chain."""
    frozen = make_frozen()
    at = OPEN + dt.timedelta(minutes=25, seconds=2)
    no_market = [book_quote(at=at, expiry=exp, right=right, strike=strike, bid=None, ask=None,
                            delta=None, gamma=None, iv=None, iv_known=False, data_age_s=99999.0,
                            age_is_measured=False, publisher_stamped=False, quote_age_s=99999.0)
                 for exp in (dt.date(2026, 12, 18), dt.date(2026, 11, 20))
                 for right, strike in (("C", 395.0), ("P", 365.0))]
    good, junk = _view(frozen, _surge(), 25), _view(frozen, _surge(), 25, rows=no_market)
    assert not assess_data(junk.snapshot).is_tradeable, "the fixture chain must be unusable"
    assert assess_data(good.snapshot).is_tradeable
    for rule_id in ("signal_desk_momentum@base", "signal_desk_mean_reversion_inverted@base"):
        plan = _plan(rule_id)
        a, b = interpret.read_base(plan, good), interpret.read_base(plan, junk)
        assert a.direction == b.direction and a.direction in ("up", "down"), rule_id
    accuracy = interpret._desk_accuracy()
    assert accuracy.score == interpret.DESK_ACCURACY_SCORE >= 0.60 and accuracy.is_tradeable
    assert any("declared" in note for note in accuracy.notes)
    for rule_id in SEEDS:
        labels = " | ".join(_plan(rule_id).not_as_live)
        assert "accuracy approximated" in labels and str(interpret.DESK_ACCURACY_SCORE) in labels


def test_signal_desk_at_base_read_more_than_the_chart_and_the_accuracy(monkeypatch):
    """The three signals read ``view.chart`` and ``view.accuracy`` and nothing else. A view with
    more in it would be an input the bars cannot give: that signal would be 'observed only'."""
    seen: list[object] = []
    real = lab_signals.reading_for

    def spy(view, signal, **kw):
        seen.append(view)
        return real(view, signal, **kw)

    monkeypatch.setattr(lab_signals, "reading_for", spy)
    view = _view(make_frozen(), _surge(), 25)
    for signal in SIGNALS:
        interpret.read_base(_plan(f"signal_desk_{signal}@base"), view)
    assert len(seen) == 3
    for desk in seen:
        assert sorted(vars(desk)) == ["accuracy", "chart"]


def test_a_desk_signal_was_asked_to_read_a_chain_it_was_not_given():
    """Each signal, run on a view that has the two attributes and refuses every other one."""
    class Strict:
        def __init__(self, chart, accuracy):
            object.__setattr__(self, "chart", chart)
            object.__setattr__(self, "accuracy", accuracy)

        def __getattr__(self, name):
            raise AssertionError(f"the desk signal read view.{name}")

    chart = _view(make_frozen(), _surge(), 25).features.regime
    strict = Strict(chart, interpret._desk_accuracy())
    for signal in SIGNALS:
        for invert in (False, True):
            lab_signals.reading_for(strict, signal, invert=invert)


# ----------------------------------------------------------------- the mirror, as the desk makes it
@pytest.mark.parametrize("closes, minute", [(_surge, 25), (_surge, 40), (_fall, 7), (_fall, 30),
                                            (down_then_flat, 45)])
def test_the_desk_mirror_was_not_the_desks_own_inversion(closes, minute):
    """Each stream's bet equals the live desk's own ``reading_for(..., invert=...)`` direction on
    the same chart: the mirror of an unclear or absent reading stays absent."""
    frozen = make_frozen()
    view = _view(frozen, closes(), minute)
    desk = interpret._DeskView(chart=view.features.regime, accuracy=interpret._desk_accuracy())
    for rule_id, (signal, inverted) in SEEDS.items():
        live = lab_signals.reading_for(
            desk, signal, invert=inverted,
            mean_reversion_rsi_low=float(frozen["signal_desk_mean_reversion_rsi_low"]),
            mean_reversion_rsi_high=float(frozen["signal_desk_mean_reversion_rsi_high"]),
            macd_cross_floor=float(frozen["signal_desk_macd_cross_floor"]))
        got = interpret.decide_entry(_plan(rule_id), view, interpret.RuleBook())
        assert got.bet == (live.direction if live is not None else None), (rule_id, minute)


def test_a_mirror_took_the_side_of_its_parent():
    view = _view(make_frozen(), _surge(), 25)
    parent = interpret.decide_entry(_plan("signal_desk_mean_reversion@base"), view,
                                    interpret.RuleBook())
    mirror = interpret.decide_entry(_plan("signal_desk_mean_reversion_inverted@base"), view,
                                    interpret.RuleBook())
    assert (parent.bet, mirror.bet) == ("down", "up")
    assert (parent.right, mirror.right) == ("P", "C")
    assert mirror.enters and parent.enters, (parent.reason, mirror.reason)


def test_a_mirror_manufactured_a_view_where_the_parent_had_none():
    flat = [history_end()] * 60
    view = _view(make_frozen(), flat, 25)
    for rule_id in SEEDS:
        got = interpret.decide_entry(_plan(rule_id), view, interpret.RuleBook())
        assert got.stage == "signal" and got.bet is None, rule_id


# ---------------------------------------------------------------------- the desk's refire gap
def test_signal_desk_at_base_bought_again_inside_the_desks_refire_gap():
    """The live desk holds a same-direction re-entry of one tag for ``signal_desk_refire_min_gap_min``
    (30): one RSI state was once bought on three consecutive cycles and graded as three. A
    different direction is new information and is never held."""
    frozen = make_frozen()
    gap = float(frozen["signal_desk_refire_min_gap_min"])
    assert gap == 30.0
    view = _view(frozen, _surge(), 25)
    plan = _plan("signal_desk_mean_reversion@base")                  # bets down here
    fired_at = view.now - dt.timedelta(minutes=10)
    held = interpret.decide_entry(plan, view, interpret.RuleBook(
        last_fire=(fired_at, None), last_fire_bet="down", fires_today=1))
    assert held.stage == "risk" and "refire gap" in held.reason and "30" in held.reason
    other = interpret.decide_entry(plan, view, interpret.RuleBook(
        last_fire=(fired_at, None), last_fire_bet="up", fires_today=1))
    assert other.enters, other.reason
    waited = interpret.decide_entry(plan, view, interpret.RuleBook(
        last_fire=(view.now - dt.timedelta(minutes=gap), None), last_fire_bet="down",
        fires_today=1))
    assert waited.enters, waited.reason
    first = interpret.decide_entry(plan, view, interpret.RuleBook())
    assert first.enters


def test_the_desk_refire_gap_was_read_from_the_wrong_key_or_zeroed():
    frozen = make_frozen(signal_desk_refire_min_gap_min=45.0)
    view = _view(frozen, _surge(), 25)
    plan = _plan("signal_desk_mean_reversion@base", frozen)
    at = view.now - dt.timedelta(minutes=40)
    held = interpret.decide_entry(plan, view, interpret.RuleBook(
        last_fire=(at, None), last_fire_bet="down", fires_today=1))
    assert held.stage == "risk" and "45" in held.reason
    off = make_frozen(signal_desk_refire_min_gap_min=0.0)
    free = interpret.decide_entry(_plan("signal_desk_mean_reversion@base", off),
                                  _view(off, _surge(), 25), interpret.RuleBook(
        last_fire=(view.now - dt.timedelta(minutes=1), None), last_fire_bet="down", fires_today=1))
    assert free.enters, free.reason


def test_the_desk_refire_note_said_the_live_hold_reads_only_the_session():
    """G12 review F3. The note said the gap is held "same session only, as the live fills it
    reads". The live desk reads the latest fill per tag from the WHOLE ledger
    (``app._desk_fires_from_ledger``). The replay's session-only hold gives the same answer
    because the gap's own bound is shorter than any overnight gap, and the note now says that
    and the bound it rests on."""
    note = _gate_note("refire gap")
    assert "as the live fills it reads" not in note
    assert "whole ledger" in note and "375" in note
    high = DRIVE_TRIGGER_RANGES["signal_desk_refire_min_gap_min"][1]
    assert f"{high:g}" in note
    overnight = (dt.datetime.combine(DAY, dt.time(9, 30)) - dt.datetime.combine(
        DAY - dt.timedelta(days=1), dt.time(16, 0))).total_seconds() / 60.0
    assert high < overnight, "the premise of the note: no gap reaches into the next session"


def test_the_refire_gap_was_applied_to_a_base_that_has_none():
    """The drive has its own refire rule and MACD/RSI its own signal key: the desk's gap is the
    desk's. A ``last_fire_bet`` on another base changes nothing."""
    frozen = make_frozen()
    plan = interpret.plan_for(make_rule("macd_rsi@base", frozen), float_dollars=FLOAT)
    view = _view(frozen, down_then_flat(), 45)
    book = interpret.RuleBook(last_fire=(view.now - dt.timedelta(minutes=1), None),
                              last_fire_bet="up", fires_today=1)
    got = interpret.decide_entry(plan, view, book)
    assert "refire gap" not in got.reason


# ---------------------------------------------------------------------- the exit, as live
@pytest.mark.parametrize("rule_id", sorted(SEEDS))
def test_a_desk_control_ran_exit_rules_that_were_not_the_live_ones(rule_id):
    plan = _plan(rule_id)
    now = OPEN + dt.timedelta(hours=2)
    live = exit_rules.exit_rules_at(now, plan.frozen)
    live = exit_rules.exit_rules_for_position(
        live, exit_rules.LotFields(strategy=None, ask=2.0), plan.frozen)
    assert interpret.exit_rules_for_plan(plan, now, lot_strategy=None, ask=2.0) == live
    assert plan.exit.overnight is False and plan.exit.target == "base"


def test_a_desk_control_bought_a_contract_expiring_today():
    """T1.3: the picker is ``select_contract`` ("not as live") inside the desk's own band: R18's
    one-day floor, so never today's expiry."""
    at = OPEN + dt.timedelta(minutes=25, seconds=2)
    today = book_quote(at=at, expiry=DAY, right="P", strike=372.0, bid=0.98, ask=1.0, delta=-0.30,
                       theta=-0.02)                 # cheap, in the band, and expiring today
    view = _view(make_frozen(), _surge(), 25, rows=[*chain(at), today])
    assert today.occ_symbol in {q.occ_symbol for q in view.snapshot.quotes}
    plan = _plan("signal_desk_mean_reversion@base")
    got = interpret.decide_entry(plan, view, interpret.RuleBook())
    assert got.enters and got.quote.right == "P"
    assert (got.quote.expiry - view.asof).days >= 1


# --------------------------------------------------------------------------- the gate table
def test_the_gate_table_of_signal_desk_left_a_live_gate_unsaid():
    table = {g.gate: g for g in interpret.gate_table("signal_desk:momentum")}
    assert {g.status for g in table.values()} <= {"replayed", "dropped", "approximated"}
    assert all(g.note for g in table.values())
    wanted = {
        "direction": "approximated", "inverted mirror": "replayed",
        "accuracy": "approximated", "picker": "approximated", "refire gap": "replayed",
        "acting threshold": "dropped", "per-signal switch": "dropped",
        "desk switch and mode": "dropped", "money gate": "dropped",
        "candidate universe": "approximated", "one account for six tags": "approximated",
        "signal_desk:conviction and :negative_gamma": "dropped",
        "capability ceiling": "dropped", "kill switch": "dropped", "drawdown gate": "dropped",
        "losing-streak halt": "dropped", "R14 buying power": "approximated",
        "cooling-off": "approximated", "R9 quote freshness": "replayed",
        "R17 earnings blackout": "approximated",
    }
    for gate, status in wanted.items():
        assert gate in table, f"the table does not name {gate!r}"
        assert table[gate].status == status, (gate, table[gate].status)
    assert "0.6" in table["accuracy"].note and "declared" in table["accuracy"].note


def test_the_desk_table_called_the_accuracy_a_measurement():
    note = {g.gate: g.note for g in interpret.gate_table("signal_desk")}["accuracy"]
    assert "not measured" in note or "not recorded" in note


# ---------------------------------------------------------------------- a whole session replayed
def _desk_session(tmp_path, seeds):
    world = World(tmp_path)
    closes = _surge()
    world.path(D2, closes + [closes[-1]] * 330)
    world.book(D2, EVERY)
    world.write()
    plans = [_plan(seed) for seed in seeds]
    result = replay.replay_session(world.freeze(D2), plans, replay.CarryState())
    return plans, result


def test_a_desk_control_and_its_mirror_did_not_trade_the_same_cycles_in_opposite_directions(
        tmp_path):
    plans, result = _desk_session(tmp_path, ["signal_desk_mean_reversion@base",
                                             "signal_desk_mean_reversion_inverted@base"])
    parent, mirror = (result.rules[replay.rule_key(p)] for p in plans)
    assert len(parent.lots_opened) >= 2, result.degraded_reasons
    parent_at = [lot["opened_at"] for lot in parent.lots_opened]
    mirror_at = [lot["opened_at"] for lot in mirror.lots_opened]
    # every cycle the parent entered on, the mirror entered on, the other way round. The mirror may
    # enter later still: this fixture chain lists three calls and two puts in the delta band, so
    # the put side runs out of contracts first.
    assert mirror_at[:len(parent_at)] == parent_at
    assert {lot["right"] for lot in parent.lots_opened} == {"P"}
    assert {lot["right"] for lot in mirror.lots_opened} == {"C"}


def test_a_desk_control_bought_the_same_reading_every_cycle_in_a_replayed_session(tmp_path):
    """On a session where RSI sits overbought for hours, one tag may buy once per refire gap,
    not once per cycle (the replay's own book carries the last fire into the next decision)."""
    plans, result = _desk_session(tmp_path, ["signal_desk_mean_reversion@base"])
    rs = result.rules[replay.rule_key(plans[0])]
    opened = sorted(dt.datetime.fromisoformat(lot["opened_at"]) for lot in rs.lots_opened)
    assert len(opened) >= 2, "the session should offer more than one entry"
    gaps = [(b - a).total_seconds() / 60.0 for a, b in itertools.pairwise(opened)]
    assert min(gaps) >= 30.0, gaps


def test_the_desk_control_labels_said_it_was_the_live_desk(tmp_path):
    plans, result = _desk_session(tmp_path, ["signal_desk_momentum@base"])
    rs = result.rules[replay.rule_key(plans[0])]
    text = " | ".join(rs.not_as_live)
    assert "not as live" in text and "accuracy approximated" in text


def test_the_seed_files_drifted_from_the_derivation():
    """A seed is what ``control_blocks`` derives from the shipped defaults, byte for byte in
    meaning: change a default and this says which file to regenerate."""
    config = make_frozen()
    for rule_id, (signal, _inv) in SEEDS.items():
        raw = json.loads((SEED_DIR / f"{rule_id}.json").read_text())
        derived = bases.control_blocks(rule_id, f"signal_desk:{signal}", config)
        assert derived is not None
        for block in ("entry", "instrument", "exit", "risk"):
            assert raw[block] == derived[block], (rule_id, block)
