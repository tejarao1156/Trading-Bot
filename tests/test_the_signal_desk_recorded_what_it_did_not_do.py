"""Four ways the signal desk's record said something other than what it did.

* **Cleared before the cap.** The desk tested `reading.confidence` against the
  bar, and `score_contract` then held every chart-instrument path at the chart
  cap -- at most 0.8 of the bar with live money (0.32 against 0.40). Momentum
  and negative_gamma, both chart reads, were reported without the "(<0.40)"
  marker and written to `signal_reading.acted_on` as cleared: 7 of 7 momentum
  rows acted_on=1 on the live store, against 0 momentum orders.
* **The raw reading recorded as the confidence acted on.** `meta['confidence']`
  was `reading.confidence`; the desk acted on the scored `sig.confidence`. The
  news path, the drive and the lab books all record the latter, so desk trades
  sat on a different, higher scale in the decision table and the calibration
  bands (0.76 recorded, 0.7151 scored).
* **The same reading bought every minute.** Nothing remembered a desk fire:
  2026-09-18 14:16, 14:17 and 14:18, one contract, keys that differed by a cent
  of limit, each graded as an independent observation.
* **Ties went to list position.** Agreeing tags pick the same contract at the
  same limit and the engine keeps the first -- always the earlier name in
  `LIVE_SIGNALS`, so later tags' fill records measured their position.
"""
import dataclasses
import datetime as dt

import pytest

from tbot.ops.health import Level
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS, propose_signal_desk
from tests.test_signal_desk import (  # noqa: F401  (chain, hot_view, cfg: fixtures)
    NOW,
    _rows,
    cfg,
    chain,
    hot_view,
)


def _desk(view, config, *, act_threshold, chart_cap, readings=None, **kw):
    return propose_signal_desk(
        view=view, rows=_rows(view, config), snapshot=view.snapshot,
        config=config,
        cap=250.0, act_threshold=act_threshold, chart_cap=chart_cap,
        level=Level.L4_FULL, venue_is_remote=None, readings_out=readings, **kw)


# ------------------------------------------------------------ 73: the cap
def test_a_reading_the_chart_cap_holds_below_the_bar_was_recorded_as_cleared(
        hot_view, cfg):  # noqa: F811
    readings: list = []
    intents, note = _desk(hot_view, cfg, act_threshold=0.40, chart_cap=0.32,
                          readings=readings)
    momentum = [r for r in readings if r[0] == "momentum"]
    assert momentum and momentum[0][2] >= 0.40, \
        "the fixture's momentum reading does not sit above the bar"
    assert momentum[0][3] is False, (
        "a chart reading the cap holds at 0.32 was recorded as having cleared "
        "a 0.40 bar")
    assert "momentum: up" in note and "(<0.40)" in note.split("momentum: up")[1]
    assert not any(i.meta["strategy"].startswith("momentum") for i in intents)


def test_a_chart_reading_under_an_open_cap_still_clears_and_trades(
        hot_view, cfg):  # noqa: F811
    """Requirement zero: with the cap above the bar (dry run) the same
    reading clears and proposes, exactly as before."""
    readings: list = []
    intents, _ = _desk(hot_view, cfg, act_threshold=0.40, chart_cap=1.0,
                       readings=readings)
    assert [r[3] for r in readings if r[0] == "momentum"] == [True]
    assert any(i.meta["strategy"] == "momentum" for i in intents)


# ----------------------------------------------------- 74: the confidence
def test_the_signal_desk_recorded_the_raw_reading_not_the_confidence_it_acted_on(
        hot_view, cfg):  # noqa: F811
    intents, _ = _desk(hot_view, cfg, act_threshold=0.20, chart_cap=1.0)
    assert intents
    for i in intents:
        assert i.meta["confidence"] == pytest.approx(
            i.meta["factors"]["signal_desk"]), (
            "the recorded confidence is not the scored one the desk acted on")
        assert "reading_confidence" in i.meta
    assert any(i.meta["reading_confidence"] != pytest.approx(i.meta["confidence"])
               for i in intents), "the fixture cannot tell the two apart"


# ------------------------------------------------------- 76: the re-fire
def test_the_same_signal_reading_bought_again_next_cycle(hot_view, cfg):  # noqa: F811
    fired = {"momentum": (NOW - dt.timedelta(minutes=1), "up")}
    intents, note = _desk(hot_view, cfg, act_threshold=0.20, chart_cap=1.0,
                          last_fired=fired, refire_min_gap_min=30.0)
    tags = {i.meta["strategy"] for i in intents}
    assert "momentum" not in tags, (
        "a signal filled a minute ago on the same reading was bought again")
    assert "held" in note
    # Held for that tag only: its mirror and the other signals still propose.
    assert "momentum_inverted" in tags


def test_a_re_fire_after_the_gap_or_in_the_other_direction_is_not_held(
        hot_view, cfg):  # noqa: F811
    """Requirement zero, both ways: time passed, or new information."""
    late = {"momentum": (NOW - dt.timedelta(minutes=31), "up")}
    intents, _ = _desk(hot_view, cfg, act_threshold=0.20, chart_cap=1.0,
                       last_fired=late, refire_min_gap_min=30.0)
    assert "momentum" in {i.meta["strategy"] for i in intents}

    flipped = {"momentum": (NOW - dt.timedelta(minutes=1), "down")}
    intents, _ = _desk(hot_view, cfg, act_threshold=0.20, chart_cap=1.0,
                       last_fired=flipped, refire_min_gap_min=30.0)
    assert "momentum" in {i.meta["strategy"] for i in intents}


# -------------------------------------------------------- 81: the tie-break
def test_two_signals_that_agree_are_both_graded_not_only_the_first_in_list_order(
        chain, cfg):  # noqa: F811
    from tbot.compute.marketview import build_view
    from tests.test_signal_desk import Extension, Momentum, _regime

    firsts = set()
    counts = set()
    for minute in range(len(LIVE_SIGNALS)):
        now = NOW + dt.timedelta(minutes=minute)
        snap = dataclasses.replace(chain, snapshot_ts=now, ingest_ts=now)
        view = build_view(snap, [], now=now, chart=_regime(
            Momentum.RISING, Extension.OVERBOUGHT, rsi=82))
        intents, _ = _desk(view, cfg, act_threshold=0.20, chart_cap=1.0)
        calls = [i for i in intents if i.legs[0].quote.right == "C"]
        assert len(calls) >= 2, "the fixture has no two agreeing tags"
        firsts.add(calls[0].meta["strategy"])
        counts.add(len(intents))
    assert len(firsts) >= 2, (
        f"the same tag ({firsts}) won every tie: list position, not merit, "
        f"decided whose record collected the fill")
    assert len(counts) == 1, "rotation dropped or added an intent"


# ------------------------------------------- 76: the writer, the reader, a restart
def _desk_order(tag: str, at: dt.datetime):
    from tbot.broker.base import Fill, OrderStatus, PlacedOrder
    from tbot.risk.order import Leg, OrderIntent, Side
    from tests.test_strategy_lab import _quote

    q = _quote(dt.date(2026, 9, 18), 370.0, "C", 1.75, 1.80, delta=0.35,
               theta=-0.05, volume=9000.0, oi=2000.0)
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=1.80, submitted_at=at,
                         meta={"strategy": tag, "event_class": tag,
                               "carried_by": tag})
    return PlacedOrder(
        order_id=f"sim-{tag}", idempotency_key=f"entry|{tag}|1.80#0",
        status=OrderStatus.FILLED, intent=intent, submitted_at=at,
        fills=[Fill(occ_symbol=q.occ_symbol, quantity=1, price=1.80,
                    fees=0.05, filled_at=at, venue="simulator")],
        venue="simulator")


def _last_fired_seen_by_the_desk(app, monkeypatch) -> dict:
    import tbot.app as app_mod
    from tbot.data.chain import ChainSnapshot
    from tbot.engine import CycleResult

    seen: list = []
    real = app_mod.propose_signal_desk

    def _spy(**kw):
        seen.append(kw)
        return real(**kw)

    monkeypatch.setattr(app_mod, "propose_signal_desk", _spy)
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=NOW, ingest_ts=NOW,
                         spot=356.55, quotes=[], publisher_stamped=True)
    app.engine.propose(snap, [], CycleResult(at=NOW, level=Level.L4_FULL,
                                            market_open=True))
    assert seen, "the proposer never reached the desk"
    assert seen[0]["refire_min_gap_min"] > 0
    return dict(seen[0]["last_fired"] or {})


def test_a_desk_fill_reaches_the_hold_and_survives_a_restart(tmp_path,
                                                            monkeypatch):
    from tbot.app import build

    env = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"}
    at = NOW - dt.timedelta(minutes=1)
    app = build(env)
    try:
        app.engine.on_order(_desk_order("mean_reversion", at))
        fired = _last_fired_seen_by_the_desk(app, monkeypatch)
        assert fired.get("mean_reversion") == (at, "up"), (
            "a desk fill never reached the desk's re-fire hold")
    finally:
        app.close()

    again = build(env)
    try:
        fired = _last_fired_seen_by_the_desk(again, monkeypatch)
        assert fired.get("mean_reversion") == (at, "up"), (
            "a restart forgot the fill a minute old, so the same reading "
            "could be bought again")
    finally:
        again.close()
