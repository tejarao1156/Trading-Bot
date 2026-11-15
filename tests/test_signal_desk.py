"""The live signal desk: six lab signals run for real, five of them wired.

The opening drive is this bot's only live strategy -- nine trades, ever -- and
the news/chart desk has refused 683 cycles in a row for "no thesis". This
widens the stream of real, graded observations without claiming any of it is
an edge: today's sweep found none, and `mean_reversion` specifically measured
below chance. Every test here is named for something that would otherwise go
wrong quietly -- a signal that throws taking the whole cycle down with it, a
mirror sharing its parent's grading bucket and hiding the very thing it exists
to find, a desk that only ever runs on cycles another path has already
succeeded on, a component built and never called.
"""
from __future__ import annotations

import datetime as dt

import pytest
from test_conviction import _regime
from test_strategy_lab import _quote

from tbot.compute.decision import sized_for_level
from tbot.compute.marketview import build_view
from tbot.compute.regime import Extension, Momentum
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS, propose_signal_desk
from tbot.shadow_learning.research.lab_signals import SIGNALS, reading_for

NOW = dt.datetime(2026, 9, 8, 14, 30, tzinfo=dt.UTC)      # 10:30 ET, a full session


# --------------------------------------------------------------- the universe
@pytest.fixture()
def chain():
    """Cheap, liquid quotes on both sides, well under the default $250 cap -- see
    `test_strategy_lab.chain`'s own docstring for why a real capture will not do:
    the default $250 cap admits nothing on it.

    A two-cent spread ($2.00 of round-trip friction) at the same $1.78 mid it had
    with five cents. The desk applies R6's friction line before it ranks
    (QUICK-PROFIT-2), the shipped line is $3.00 a contract, and a fixture that is a
    contract the shipped gate refuses is a fixture that tests the refusal.
    """
    expiry = dt.date(2026, 9, 18)     # 10 days out: comfortably past MIN_DTE
    spot = 356.55
    quotes = [
        _quote(expiry, 370.0, "C", 1.77, 1.79, delta=0.35, theta=-0.05,
              volume=9000.0, oi=2000.0),
        _quote(expiry, 345.0, "P", 1.77, 1.79, delta=0.35, theta=-0.05,
              volume=9000.0, oi=2000.0),
    ]
    return ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=spot, quotes=quotes, publisher_stamped=True,
                         underlying_last=spot, underlying_realtime=True)


@pytest.fixture()
def hot_view(chain):
    """A chart hot enough (RSI 82, rising and overbought) that `conviction`,
    `momentum` and `mean_reversion` all have a view -- the first two "up",
    the third "down", since RSI 82 clears mean_reversion's overbought leg.
    """
    chart = _regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=82)
    return build_view(chain, [], now=NOW, chart=chart)


@pytest.fixture()
def cfg():
    # A low, exploring bar -- deliberately, the same reasoning
    # `learning_act_threshold` itself is documented with: two weeks cannot
    # measure edge at thirty observations, only whether the machinery runs.
    return load_config({}) | {"learning_act_threshold": 0.20}


def _rows(view, cfg):
    return view.affordable(config=cfg, max_cost=250.0, dte_min=1, dte_max=45,
                           delta_min=cfg["single_leg_delta_min"],
                           delta_max=cfg["single_leg_delta_max"])


def _propose(view, cfg, *, level=Level.L4_FULL, venue_is_remote=None):
    rows = _rows(view, cfg)
    return propose_signal_desk(
        view=view, rows=rows, snapshot=view.snapshot, config=cfg, cap=250.0,
        act_threshold=cfg["learning_act_threshold"], chart_cap=1.0,
        level=level, venue_is_remote=venue_is_remote)


# ------------------------------------------------------------------ the roster
def test_live_signals_is_five_not_six():
    """`clock` is excluded -- deliberately, not by omission. See
    `signal_desk.LIVE_SIGNALS`'s own docstring for why: it has no view of its
    own without a `side` this desk has no schedule to supply, and its 0.50
    reading is documented safe only under a bar of 0.0, never a real one.
    """
    assert set(LIVE_SIGNALS) == set(SIGNALS) - {"clock"}
    assert len(LIVE_SIGNALS) == 5


def test_a_signal_removed_from_the_registry_cannot_go_on_being_asked_for():
    """LIVE_SIGNALS is derived from SIGNALS, not typed out a second time."""
    assert tuple(n for n in SIGNALS if n != "clock") == LIVE_SIGNALS


# --------------------------------------------------------------- the on switch
def test_signal_desk_is_on_by_default_and_every_signal_with_it():
    d = load_config({})
    assert d["signal_desk_enabled"] is True
    for name in LIVE_SIGNALS:
        assert d[f"signal_desk_{name}_enabled"] is True


def test_the_master_switch_silences_every_signal(hot_view, cfg):
    cfg = cfg | {"signal_desk_enabled": False}
    intents, note = _propose(hot_view, cfg)
    assert intents == []
    assert note is None


def test_a_disabled_signal_is_reported_off_and_never_scored(hot_view, cfg):
    cfg = cfg | {"signal_desk_momentum_enabled": False}
    intents, note = _propose(hot_view, cfg)
    assert "momentum: off" in note
    assert all(i.meta["strategy"] not in ("momentum", "momentum_inverted")
              for i in intents)
    # A neighbour is untouched -- the switch is per signal, not a kill switch
    # for the desk, matching "if one turns out to be pathological... without
    # softening the acting threshold... every other signal still has to clear."
    assert "conviction: up" in note


# ----------------------------------------------- configured tunable thresholds
def test_mean_reversions_configured_rsi_band_reaches_the_real_signal(hot_view, cfg):
    """CONSOLE-RELIABILITY (13 Nov 2026): `signal_desk_mean_reversion_rsi_high`
    is a real settings key (`config_table.BOUNDS`), but a settings key with no
    reader is a row nobody reads, not a tunable parameter -- CLAUDE.md section 7's
    own "a component that is built, tested and never called is not a feature."
    `hot_view`'s RSI is 82, which clears the shipped default `rsi_high=70.0` and
    reads "down". Raising the configured high band past 82 must silence it --
    proof the desk's own call site reads the config value, not the old literal.
    """
    intents, note = _propose(hot_view, cfg)
    assert "mean_reversion: down" in note

    raised = cfg | {"signal_desk_mean_reversion_rsi_high": 95.0}
    intents, note = _propose(hot_view, raised)
    assert "mean_reversion: no view" in note
    assert "mean_reversion_inverted: no view" in note
    assert all(i.meta["strategy"] not in ("mean_reversion", "mean_reversion_inverted")
              for i in intents)


def test_the_configured_thresholds_reach_reading_for_by_name(hot_view, cfg, monkeypatch):
    """Both of signal_desk's own tunable numbers, proved at the call boundary: the
    desk must pass the REAL config value through to `reading_for` under the exact
    keyword names that function dispatches on (`mean_reversion_rsi_low/_high`,
    `macd_cross_floor`), for every signal -- `reading_for` ignores the three for
    every signal but `mean_reversion`/`macd_cross`, so passing them uniformly is
    harmless and is what the plan's step 4 calls for.
    """
    import tbot.shadow_learning.compute.signal_desk as sd

    real = sd.reading_for
    captured: dict[str, dict] = {}

    def _capture(view, name, **kw):
        captured[name] = kw
        return real(view, name, **kw)

    monkeypatch.setattr(sd, "reading_for", _capture)
    configured = cfg | {
        "signal_desk_mean_reversion_rsi_low": 12.0,
        "signal_desk_mean_reversion_rsi_high": 88.0,
        "signal_desk_macd_cross_floor": 0.33,
    }
    _propose(hot_view, configured)
    assert captured, "reading_for was never called"
    for name, kw in captured.items():
        assert kw.get("mean_reversion_rsi_low") == 12.0, name
        assert kw.get("mean_reversion_rsi_high") == 88.0, name
        assert kw.get("macd_cross_floor") == 0.33, name


# ------------------------------------------------------------ never raises
def test_a_signal_that_throws_is_caught_and_the_rest_still_run(hot_view, cfg,
                                                                monkeypatch):
    """CLAUDE.md: "NEVER raises, NEVER blocks the cycle. A signal that throws
    is caught, logged, and treated as no reading." This is the regression for
    exactly that promise, on the desk that is untested-edge code going live
    for the first time.
    """
    import tbot.shadow_learning.compute.signal_desk as sd

    real = sd.reading_for

    def _boom(view, name, **kw):
        if name == "momentum":
            raise RuntimeError("synthetic failure")
        return real(view, name, **kw)

    monkeypatch.setattr(sd, "reading_for", _boom)
    intents, note = _propose(hot_view, cfg)
    assert "momentum: error (RuntimeError)" in note
    assert "momentum_inverted: error (RuntimeError)" in note
    # conviction still reads and still proposes -- one signal's defect did not
    # cost the rest of the loop.
    assert any(i.meta["strategy"] == "conviction" for i in intents)


def test_propose_signal_desk_itself_never_escapes_the_proposer(hot_view, cfg,
                                                                monkeypatch):
    """Belt and suspenders: `tbot.app`'s own call site wraps
    `propose_signal_desk` in a second `try/except` in addition to the one
    inside it, so a defect in the desk's own setup code -- not a signal, the
    function around them -- cannot cost the opening drive's or the news
    path's candidates too. Exercised directly here against the function the
    inner guard cannot reach: a raise before the per-signal loop even starts.
    """
    import tbot.shadow_learning.compute.signal_desk as sd

    def _boom(*a, **kw):
        raise RuntimeError("setup blew up")

    monkeypatch.setattr(sd, "real_money_refusal", _boom)
    with pytest.raises(RuntimeError):
        _propose(hot_view, cfg)
    # The assertion that matters is in test_the_desk_is_genuinely_wired_...
    # below, which proves `tbot.app.propose()` itself survives this.


# --------------------------------------------------------------- the mirror
def test_the_mirror_reads_the_opposite_direction_at_the_same_confidence(hot_view):
    up = reading_for(hot_view, "momentum", chart_cap=1.0)
    down = reading_for(hot_view, "momentum", invert=True, chart_cap=1.0)
    assert up.direction == "up" and down.direction == "down"
    assert up.confidence == down.confidence


def test_the_parent_and_its_mirror_are_tagged_separately_not_blended(hot_view, cfg):
    """The whole point of running a mirror: "a rule measured reliably wrong is
    informative in its own right." Tagging it identically to its parent would
    average a signal's outcomes with the outcomes of the exact opposite bet,
    which hides precisely the case this desk exists to find.
    """
    intents, _note = _propose(hot_view, cfg)
    tags = {i.meta["strategy"] for i in intents}
    assert "momentum" in tags and "momentum_inverted" in tags
    for i in intents:
        if i.meta["strategy"] == "momentum_inverted":
            assert i.meta["event_class"] == "momentum_inverted"
            assert i.meta["carried_by"] == "momentum_inverted"
            assert i.legs[0].side.value == "buy"
            # The inverted call must actually be the opposite side.
            parent = next(j for j in intents if j.meta["strategy"] == "momentum")
            assert i.legs[0].quote.right != parent.legs[0].quote.right


def test_tagged_the_way_the_opening_drive_tags_itself(hot_view, cfg):
    """`meta['strategy'] = meta['event_class'] = meta['carried_by']`, all
    three, all equal -- exactly the pattern `_opening_drive_intents` writes.
    """
    intents, _note = _propose(hot_view, cfg)
    assert intents
    for i in intents:
        tag = i.meta["strategy"]
        assert i.meta["event_class"] == tag
        assert i.meta["carried_by"] == tag


# ---------------------------------------------- rank only what you can buy
def test_only_the_side_the_reading_expresses_is_ranked(hot_view, cfg):
    """`tbot.shadow_learning.research.lab.StrategyLab` measured this exact defect on
    2026-09-08: without a hard filter on the side, a book and its own mirror
    both held calls AND puts, and "the pair -- the thing that makes an
    inverted book interpretable -- measured nothing." This is the regression
    for the identical mistake in this desk.

    With both sides in the book the filter never has to act: the call and the
    put here are identical but for side, so `score_contract`'s 0.35 wrong-side
    flow factor alone ranks the expressed side first. That penalty is a
    multiplier, not a veto -- at this exploring bar of 0.20 the wrong-side
    contract is still actionable -- so the filter only bites when the
    expressed side has nothing this cycle. This test therefore withholds each
    side in turn, which is exactly the cycle on which an unfiltered desk
    falls through and buys the other side.
    """
    intents, _note = _propose(hot_view, cfg)
    by_tag = {i.meta["strategy"]: i for i in intents}
    # momentum reads "up" on this fixture -- a call, never a put.
    assert by_tag["momentum"].legs[0].quote.right == "C"
    assert by_tag["momentum_inverted"].legs[0].quote.right == "P"
    # mean_reversion reads "down" at RSI 82 -- a put, never a call.
    assert by_tag["mean_reversion"].legs[0].quote.right == "P"
    assert by_tag["mean_reversion_inverted"].legs[0].quote.right == "C"

    rows = _rows(hot_view, cfg)
    assert {r.right for r in rows} == {"C", "P"}
    for only in ("C", "P"):
        one_side = [r for r in rows if r.right == only]
        readings: list = []
        intents, _note = propose_signal_desk(
            view=hot_view, rows=one_side, snapshot=hot_view.snapshot,
            config=cfg, cap=250.0, act_threshold=cfg["learning_act_threshold"],
            chart_cap=1.0, level=Level.L4_FULL, venue_is_remote=None,
            readings_out=readings)
        want = {tag: ("C" if d == "up" else "P")
                for tag, d, _c, cleared in readings if cleared}
        by_tag = {i.meta["strategy"]: i for i in intents}
        # Every leg is on the side its own reading expresses...
        for tag, intent in by_tag.items():
            assert intent.legs[0].quote.right == want[tag], (
                f"{tag} expresses {want[tag]} and bought "
                f"{intent.legs[0].quote.right} with only {only} in the book")
        # ...so a tag whose side is absent proposes nothing, not the other side.
        starved = {t for t, side in want.items() if side != only}
        assert starved and starved.isdisjoint(by_tag), sorted(starved & set(by_tag))
        # Requirement zero: the filter costs the expressed side nothing.
        fed = {t for t, side in want.items() if side == only}
        assert fed and fed <= set(by_tag), sorted(fed - set(by_tag))


# --------------------------------------------------------------- sizing reuse
def test_quantity_is_zero_when_the_ladder_says_the_level_may_not_open(hot_view,
                                                                       cfg):
    """No new sizing logic: `propose_signal_desk` sizes through
    `tbot.compute.decision.sized_for_level`, the identical function the news
    path and the opening drive already call. Proven here by the shared
    behaviour rather than by import identity: a level that may not open sizes
    to zero everywhere, including here.
    """
    intents, _note = _propose(hot_view, cfg, level=Level.L0_HALTED)
    assert intents == []


def test_sized_for_level_is_the_one_and_only_implementation():
    """`tbot.app._sized_for_level` and `tbot.shadow_learning.compute.signal_desk`'s own sizing
    are the same function object, not two copies that can drift apart.
    """
    import tbot.app as app
    import tbot.shadow_learning.compute.signal_desk as sd

    assert app._sized_for_level is sized_for_level
    # signal_desk imports `sized_for_level` directly (see its own imports);
    # this asserts there is no second `def sized_for_level` shadowing it.
    assert sd.sized_for_level is sized_for_level


# ------------------------------------------------------------------ visibility
def test_a_quiet_cycle_now_shows_six_opinions_not_one_silence(hot_view, cfg):
    """Where the desk currently reports why nothing was proposed, it should
    now also report what each signal read -- "so a human watching the
    dashboard can see six opinions instead of one silence."
    """
    _intents, note = _propose(hot_view, cfg)
    assert note is not None and note.startswith("signal desk:")
    for name in LIVE_SIGNALS:
        assert f"{name}:" in note
        assert f"{name}_inverted:" in note


# -------------------------------------------------------- calibration grading
def test_calibration_grades_a_signal_and_its_mirror_as_separate_paths():
    """Verifies, rather than assumes, that tagging a signal and its mirror
    distinctly actually reaches `calibration.calibrate`'s `path_performance`
    bucket -- which is keyed by `carried_by`, not by `event_class` as a
    first reading of the task might suggest. Traced end to end:
    `tbot.app.Service._learn` reads `meta.get("carried_by", "news")` off
    every filled order straight into the pending decision, and
    `calibrate` groups `usable` reflections by exactly that field.
    """
    from tbot.learning.calibration import calibrate
    from tbot.learning.reflection import Outcome, Reflection

    def _refl(i: int, carried_by: str) -> Reflection:
        return Reflection(
            decision_id=f"{carried_by}-{i}",
            resolved_at=NOW, direction="up", event_class=carried_by,
            sources=(carried_by,),
            outcome=Outcome(realised_pnl=1.0 if i % 2 else -1.0, friction=1.0,
                            fees=0.05, holding_s=3600.0),
            lesson="test", carried_by=carried_by,
            # A tier, because `calibrate` sets an untiered reflection
            # aside rather than average a simulator's wins with a
            # venue's losses. Without this the bucket under test is
            # empty for a reason unrelated to what is being checked.
            venue="webull")

    reflections = ([_refl(i, "momentum") for i in range(5)]
                  + [_refl(i, "momentum_inverted") for i in range(5)])
    cal = calibrate(reflections, prior_band_floors={}, prior_source_weights={},
                    prior_class_direction={}, now=NOW)
    assert "momentum" in cal.path_performance
    assert "momentum_inverted" in cal.path_performance
    assert cal.path_performance["momentum"] is not cal.path_performance[
        "momentum_inverted"]
    # `lots`, not `n`: all five share one resolved_at/holding_s here, so
    # they are one overlapping window under `_independent`. This test is
    # about the two paths getting separate dict entries, not about
    # independence.
    assert cal.path_performance["momentum"]["lots"] == 5
    assert cal.path_performance["momentum_inverted"]["lots"] == 5


# --------------------------------------------------------------------- wiring
def test_the_desk_is_genuinely_wired_into_the_proposer(monkeypatch):
    """"A component that is built, tested and never called is not a
    feature." Proved by tracing the call path from `tbot.app.build`'s own
    `propose=_make_proposer(...)`, on a cycle with no news at all -- exactly
    the cycles this desk exists to cover, and exactly the cycles a
    call-path check must not skip.
    """
    import tbot.app as app
    from tbot.web.api import DashboardState

    calls = []
    real = app.propose_signal_desk

    def _spy(**kw):
        calls.append(kw)
        return real(**kw)

    monkeypatch.setattr(app, "propose_signal_desk", _spy)

    cfg = load_config({}) | {"learning_act_threshold": 0.20}
    state = DashboardState(config=cfg)
    snapshot = ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW,
                             ingest_ts=NOW, spot=356.55, quotes=[],
                             publisher_stamped=True)
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)
    intents = app._make_proposer(cfg, state)(snapshot, [], result)

    assert calls, "propose_signal_desk was never called -- built and never wired"
    assert intents == [], "an empty chain must propose nothing, from any path"
    assert any("signal desk:" in e for e in result.errors), (
        "the desk ran but left no visible trace on a cycle with no news")


def test_a_defect_in_the_desks_setup_does_not_cost_the_news_paths_candidates(
        monkeypatch):
    """The second line of defence: `tbot.app.propose`'s own `try/except`
    around `propose_signal_desk`, exercised by making the desk raise outright
    and checking the cycle still returns cleanly (an empty list here, since
    the fixture carries no news either) rather than propagating.
    """
    import tbot.app as app
    from tbot.web.api import DashboardState

    def _boom(**kw):
        raise RuntimeError("the desk fell over")

    monkeypatch.setattr(app, "propose_signal_desk", _boom)

    cfg = load_config({}) | {"learning_act_threshold": 0.20}
    state = DashboardState(config=cfg)
    snapshot = ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW,
                             ingest_ts=NOW, spot=356.55, quotes=[],
                             publisher_stamped=True)
    result = CycleResult(at=NOW, level=Level.L4_FULL, market_open=True)
    intents = app._make_proposer(cfg, state)(snapshot, [], result)

    assert intents == []
    assert any("signal desk crashed: RuntimeError" in e for e in result.errors)
