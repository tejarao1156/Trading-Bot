"""The ENTRY-ARMS-2 timing arms: FADE, WAIT_PULLBACK, NEAR_MONEY and LATE_SKIP.

``tbot.shadow_learning.research.entry_arms``, last section: pure functions, no I/O. Every test is named after a
mistake it guards against, and each was proved by reinstating that mistake in the module and
watching the named test go red (the exact commands and results are in the hand-off report). A
test that passes both ways is decoration.

The book is synthetic and hand-computable; nothing here uses the network, a broker, a model or
the live ledger. The script half (the file, the report, the isolation from the DRIVE-WAIT section)
is ``tests/test_replay_entry_timing_arms.py``.
"""

from __future__ import annotations

import ast
import datetime as dt
from pathlib import Path

import pytest

from tbot.research import cost_alternatives as ca
from tbot.shadow_learning.research import entry_arms as ea
from tests._entry_arms_support import rec
from tests._entry_timing_support import (
    CALL,
    DAY,
    OPEN_PX,
    PUT,
    ChainWorld,
    Spec,
    at,
    bars_from_closes,
    config,
    drive_prints,
    fires_of,
)

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "shadow_learning" / "research" / "entry_arms.py"


# ----------------------------------------------------------------- builders
def make_fire(*, direction: str = "up", move: float = 0.005, when: dt.datetime | None = None,
              open_px: float = OPEN_PX) -> ea.Fire:
    """A fire described by hand: the reading the timing arms are read against."""
    t = when or at(9, 31, 5)
    return ea.Fire(market_date=DAY, at=t, snapshot_key=f"webull_chain@{t.isoformat()}",
                   direction=direction, move=move, official_open=open_px,
                   spot=open_px * (1.0 + move))


def pad(closes: list[float], bars: int = 89) -> list[float]:
    """Flat bars out to 10:58, so a test about a signal never meets a hole in the tape."""
    return closes + [closes[-1]] * max(0, bars - len(closes))


def timing(world: ChainWorld, fire: ea.Fire, bars=()) -> dict[str, ea.TimingDecision]:
    signal = ea.wait_signal(fire, bars, world.timeline)
    return ea.decide_timing(fire, timeline=world.timeline, chain_at=world.chain_at,
                            config=config(), signal=signal)


def price(world: ChainWorld, td: ea.TimingDecision, hold: int = 30) -> ea.ArmPricing:
    return ea.price_arm(td.decision, world.series, world.timeline, (hold,))


UP = [100.2, 100.5]                 # +0.50% by the 09:32:05 snapshot: an up fire
DOWN = [99.8, 99.5]                 # -0.50%: a down fire


def two_sided_world(closes=UP, **kw) -> ChainWorld:
    specs = kw.pop("specs", None) or [Spec(CALL, 0.30), Spec(PUT, 0.30)]
    return ChainWorld(specs, drive_prints(closes), **kw)


# ============================================================ the timing fires
def test_the_timing_arms_started_at_the_pinned_wait_window_instead_of_the_live_drives():
    """The fire window of the timing arms opens at the live drive's own first-entry minute.

    A print +0.50% at 09:32:05 fires at 09:32:05 for the timing section; the DRIVE-WAIT shadow's
    pinned 09:46 start would not see it until 09:46.
    """
    world = two_sided_world()
    timing_fire = fires_of(world)
    assert [f.at for f in timing_fire][:1] == [at(9, 32, 5)]
    wait_fire = ea.detect_fires(world.timeline, OPEN_PX, config(), day=DAY)
    assert wait_fire and wait_fire[0].at == at(9, 46, 5), "the DRIVE-WAIT window moved"


def test_the_drive_wait_window_moved_when_the_timing_window_was_added():
    assert ea.DRIVE_START_MIN == 16.0
    world = two_sided_world()
    default = ea.detect_fires(world.timeline, OPEN_PX, config(), day=DAY)
    explicit = ea.detect_fires(world.timeline, OPEN_PX, config(), day=DAY, start_min=16.0)
    assert default == explicit


# ================================================================= FADE
def test_the_fade_arm_bought_the_same_side_as_the_drive():
    up = two_sided_world(UP)
    fire = fires_of(up)[0]
    got = timing(up, fire)
    assert fire.direction == "up"
    assert got["W0"].decision.right == "C" and got["W0"].decision.symbol == CALL
    assert got["FADE"].decision.traded
    assert got["FADE"].decision.right == "P" and got["FADE"].decision.symbol == PUT
    # and mirrored: a down drive is faded with a call
    down = two_sided_world(DOWN)
    fire = fires_of(down)[0]
    got = timing(down, fire)
    assert fire.direction == "down"
    assert got["W0"].decision.right == "P"
    assert got["FADE"].decision.right == "C" and got["FADE"].decision.symbol == CALL


def test_the_fade_arm_bought_a_put_the_drive_could_not_afford():
    """The drive's budget binds the fade: the dear put is not bought and the cheaper one is.

    ``TSLA261002P00340000`` has the higher delta and costs $252 against the $191 control budget.
    Ranking before the budget (or lifting it for the fade) would buy it.
    """
    dear = "TSLA261002P00340000"
    cheap = "TSLA261002P00330000"
    specs = [Spec(CALL, 0.30), Spec(dear, 0.35, bid=2.48, ask=2.52), Spec(cheap, 0.20)]
    world = two_sided_world(specs=specs)
    fire = fires_of(world)[0]
    got = timing(world, fire)
    assert got["FADE"].decision.symbol == cheap
    only_dear = two_sided_world(specs=[Spec(CALL, 0.30), Spec(dear, 0.35, bid=2.48, ask=2.52)])
    nothing = timing(only_dear, fires_of(only_dear)[0])["FADE"]
    assert not nothing.decision.traded and nothing.code == ea.REASON_NO_CONTRACT
    assert nothing.decision.symbol is None, "a refusal is not a position"


def test_the_fade_arm_was_priced_on_the_quote_of_the_contract_it_bought():
    """The put's own recorded ask and bid, crossed, with the ledger's fees: to the cent."""
    specs = [Spec(CALL, 0.30, bid=1.00, ask=1.02), Spec(PUT, 0.30, bid=1.48, ask=1.52)]
    world = two_sided_world(specs=specs)
    fire = fires_of(world)[0]
    got = timing(world, fire)
    fade = price(world, got["FADE"]).s0[30]
    base = price(world, got["W0"]).s0[30]
    assert fade.entry_ask == pytest.approx(1.52) and fade.exit_bid == pytest.approx(1.48)
    assert fade.pnl_usd == pytest.approx((1.48 - 1.52) * 100.0 - 0.12)
    assert base.pnl_usd == pytest.approx((1.00 - 1.02) * 100.0 - 0.12)


def test_the_fade_arm_that_found_no_snapshot_was_valued_at_zero():
    world = two_sided_world(first=(9, 31), last=(9, 40))
    late = make_fire(when=at(9, 55, 5))
    td = ea.decide_fade(late, world.timeline, world.chain_at, config())
    assert not td.decision.traded and td.code == ea.REASON_NO_SNAPSHOT
    p = price(world, td)
    assert not p.s0[30].priced and p.s0[30].pnl_usd is None


# ================================================================ WAIT_PULLBACK
# Closes by minute from 09:30 (index i is the bar starting i minutes after the open). The move
# peaks at 100.9, gives back .4 (over a third of .9) on bar 5, keeps falling, and bar 7 (open
# 100.45, close 100.6) is the first green bar after: a signal at its close, 09:38:00.
W1 = [100.2, 100.5, 100.8, 100.9, 100.7, 100.5, 100.45, 100.6]


def wait_world(closes=W1, *, switch: dt.datetime | None = None, **kw) -> ChainWorld:
    """The CALL is 1.02 until ``switch`` and 1.10 from it: the fill snapshot's ask differs from
    the decision snapshot's, so a fill on the wrong snapshot shows in the price."""
    cut = switch or at(9, 38, 5)

    def ask(t: dt.datetime) -> float:
        return 1.02 if t < cut else 1.10

    specs = [Spec(CALL, 0.30, ask=ask), Spec(PUT, 0.30)]
    return ChainWorld(specs, drive_prints(pad(closes)), **kw)


def up_fire(world: ChainWorld) -> ea.Fire:
    fire = fires_of(world)[0]
    assert fire.direction == "up" and fire.at == at(9, 32, 5)
    return fire


@pytest.mark.parametrize(("lag_s", "signal_at", "decision_at", "fill_at"), [
    (2.0, at(9, 38, 2), at(9, 37, 5), at(9, 38, 5)),
    (30.0, at(9, 38, 30), at(9, 38, 5), at(9, 39, 5))])
def test_wait_pullback_filled_on_the_signal_bar(lag_s, signal_at, decision_at, fill_at):
    """A signal on a bar's close fills on the next snapshot, never the one it was read from.

    The bar closes 09:38:00 and is served final ``lag_s`` after: that is when the signal exists.
    The contract is chosen on the snapshot held then and bought at the ask the NEXT snapshot
    records for it (1.10; the decision snapshot's is 1.02).
    """
    world = wait_world(switch=fill_at)
    fire = up_fire(world)
    bars = bars_from_closes(pad(W1), lag_s=lag_s)
    sig = ea.wait_signal(fire, bars, world.timeline)
    assert sig.ok, sig.reason
    assert sig.armed_bar.ts == at(9, 35, 0) and sig.signal_bar.ts == at(9, 37, 0)
    assert sig.signal_at == signal_at
    assert sig.decision.ingest_ts == decision_at and sig.fill.ingest_ts == fill_at
    assert sig.fill.key != sig.decision.key
    assert sig.fill.ingest_ts >= sig.signal_bar.closes_at
    got = timing(world, fire, bars)["WAIT_PULLBACK"]
    assert got.decision.traded and got.decision.nominal_at == fill_at
    p = price(world, got).s0[30]
    assert p.fill_at == fill_at, "bought on the signal bar's own snapshot"
    assert p.entry_ask == pytest.approx(1.10), "priced on the decision snapshot's ask (1.02)"
    assert p.pnl_usd == pytest.approx((1.00 - 1.10) * 100.0 - 0.12)


def test_a_signal_filled_on_the_snapshot_it_was_read_from():
    """A snapshot received at exactly the signal instant is the decision snapshot, not the fill."""
    t = [ea.SnapMeta(f"k{i}", s - dt.timedelta(seconds=5), s, 100.0)
         for i, s in enumerate((at(9, 37, 30), at(9, 38, 0), at(9, 38, 40)))]
    tl = ea.Timeline(t)
    decision, _ = tl.held(at(9, 38, 0))
    assert decision.key == "k1"
    fill, _ = ea.snapshot_after(tl, at(9, 38, 0), not_key=decision.key)
    assert fill.key == "k2"
    again, _ = ea.snapshot_after(tl, at(9, 38, 0))
    assert again.key == "k1", "without the guard the decision snapshot fills"


def test_a_signal_with_no_snapshot_near_it_was_filled_from_a_later_one():
    """A recording hole is a missed fill. The next snapshot after it is never borrowed."""
    t = [ea.SnapMeta(f"k{i}", s - dt.timedelta(seconds=5), s, 100.0)
         for i, s in enumerate((at(9, 37, 30), at(9, 45, 0)))]
    tl = ea.Timeline(t)
    fill, why = ea.snapshot_after(tl, at(9, 38, 0))
    assert fill is None and "recording gap" in why
    near, _ = ea.snapshot_after(tl, at(9, 44, 0))
    assert near is not None and near.key == "k1", "within the limit it is the fill"
    nothing, why = ea.snapshot_after(tl, at(9, 46, 0))
    assert nothing is None and "no snapshot was received" in why


def test_wait_pullback_signalled_at_the_open_of_the_bar_instead_of_its_close():
    """A bar still forming is not a bar: the signal never exists before the bar closed."""
    world = wait_world()
    sig = ea.wait_signal(up_fire(world), bars_from_closes(pad(W1), lag_s=0.0), world.timeline)
    assert sig.signal_bar.ts == at(9, 37, 0)
    assert sig.signal_at == sig.signal_bar.closes_at == at(9, 38, 0)
    assert sig.fill.ingest_ts >= sig.signal_bar.closes_at
    assert sig.decision.ingest_ts < sig.signal_bar.closes_at <= sig.fill.ingest_ts


def test_a_signal_was_placed_before_the_bar_was_held_final():
    """Served final 40 s after its close: the signal waits for that, and so does the fill."""
    world = wait_world(switch=at(9, 39, 5))
    sig = ea.wait_signal(up_fire(world), bars_from_closes(pad(W1), lag_s=40.0), world.timeline)
    assert sig.ok
    assert sig.signal_bar.final_at == at(9, 38, 40)
    assert sig.signal_at == at(9, 38, 40) and sig.fill.ingest_ts >= sig.signal_bar.final_at
    assert sig.fill.ingest_ts == at(9, 39, 5)


def test_bars_written_after_the_fact_were_read_as_a_move_that_did_not_pull_back():
    """A session whose bars were written days later is a session the live system did not have.

    The close of every bar is the same market fact either way, but this signal could not have
    been acted on: no signal, and the row says so by name instead of calling the move flat.
    """
    world = wait_world()
    fire = up_fire(world)
    backfilled = bars_from_closes(pad(W1), lag_s=3 * 86400.0)
    sig = ea.wait_signal(fire, backfilled, world.timeline)
    assert not sig.ok and sig.code == "bars_not_held_in_time"
    assert "after the fact" in sig.reason
    live = ea.wait_signal(fire, bars_from_closes(pad(W1), lag_s=2.0), world.timeline)
    assert live.ok


@pytest.mark.parametrize(("dip", "armed"), [(102.0, True), (102.1, False)])
def test_wait_pullback_signalled_before_a_third_of_the_extension_was_given_back(dip, armed):
    """Extension 3.0 (100 to 103): a close at 102.0 gave back exactly a third; 102.1 did not."""
    closes = pad([101.0, 103.0, dip, dip + 0.6])
    fire = make_fire(when=at(9, 31, 5))
    world = ChainWorld([Spec(CALL, 0.30), Spec(PUT, 0.30)], drive_prints(closes))
    sig = ea.wait_signal(fire, bars_from_closes(closes), world.timeline)
    assert sig.ok is armed, sig.reason
    if not armed:
        assert sig.code == "no_pullback"


def test_wait_pullback_measured_the_pullback_against_a_high_that_had_not_happened_yet():
    """The extension is the high SO FAR. Against the session's eventual 106 the dip is not a third."""
    closes = pad([101.0, 103.0, 102.0, 102.6, 104.0, 106.0])
    fire = make_fire(when=at(9, 31, 5))
    world = ChainWorld([Spec(CALL, 0.30), Spec(PUT, 0.30)], drive_prints(closes))
    sig = ea.wait_signal(fire, bars_from_closes(closes), world.timeline)
    assert sig.ok, sig.reason
    assert sig.extreme == pytest.approx(103.0) and sig.reach == pytest.approx(3.0)
    assert sig.signal_bar.ts == at(9, 33, 0)


def explicit_bars(pairs: list[tuple[float, float]], *, lag_s: float = 2.0) -> list[ea.Bar1m]:
    """Bars from (open, close) pairs, flat out to 10:58, so a gap between bars can be described."""
    bars = []
    start = at(9, 30, 0)
    last = pairs[-1][1]
    for i in range(89):
        o, c = pairs[i] if i < len(pairs) else (last, last)
        ts = start + dt.timedelta(minutes=i)
        final = ts + dt.timedelta(seconds=60 + lag_s)
        bars.append(ea.Bar1m(ts, o, c, final, final))
    return bars


def test_wait_pullback_signalled_on_the_bar_that_made_the_pullback():
    """A bar that gaps down and closes green still over a third below the high ARMS the move.

    It is not also the resume: the signal is the first LATER bar that closes back up.
    """
    bars = explicit_bars([(100.0, 103.0),      # the extension: 3.0 off the open
                          (99.0, 101.0),       # gaps down, closes GREEN, 2.0 below the high: armed
                          (101.0, 100.5),      # red
                          (100.5, 101.5)])     # green: the signal
    world = ChainWorld([Spec(CALL, 0.30)], drive_prints([103.0, 101.0, 100.5, 101.5]))
    sig = ea.wait_signal(make_fire(when=at(9, 30, 40)), bars, world.timeline)
    assert sig.ok, sig.reason
    assert sig.armed_bar.ts == at(9, 31, 0), "the green gap-down bar arms the move"
    assert sig.signal_bar.ts == at(9, 33, 0), "and is not itself the resume"


def test_wait_pullback_called_a_down_bar_a_resume_because_it_closed_above_the_previous_close():
    """A bar that closes above the last close but below its own open is a red bar, not a resume."""
    closes = pad([100.2, 100.5, 100.8, 100.9, 100.7, 100.5, 100.45])
    bars = bars_from_closes(closes)
    # bar 7 gaps up and sells off: opens 100.9, closes 100.55: above the previous close 100.45,
    # below its own open. Not a close back in the drive's direction.
    bars[7] = ea.Bar1m(bars[7].ts, 100.9, 100.55, bars[7].first_seen, bars[7].final_at)
    world = ChainWorld([Spec(CALL, 0.30)], drive_prints(closes))
    fire = make_fire(when=at(9, 32, 5))
    sig = ea.wait_signal(fire, bars, world.timeline)
    assert not sig.ok and sig.code == "no_resume"


def test_wait_pullback_signalled_on_a_bar_that_closed_before_the_drive_fired():
    """The wait begins at the fire: a resume that closed before it is history, not a signal."""
    bars = explicit_bars([(100.0, 103.0),      # the extension
                          (103.0, 101.0),      # a deep dip: armed, if bars before the fire counted
                          (101.0, 102.0),      # green: a signal, if bars before the fire counted
                          (102.0, 101.9),      # red, after the fire: arms the move now
                          (101.9, 101.9),      # flat
                          (101.9, 102.5)])     # green: the real signal
    world = ChainWorld([Spec(CALL, 0.30)], drive_prints([103.0, 101.0, 102.0, 101.9, 101.9, 102.5]))
    fire = make_fire(when=at(9, 33, 30))       # bar 2 closed at 09:33:00, before the fire
    sig = ea.wait_signal(fire, bars, world.timeline)
    assert sig.ok, sig.reason
    assert sig.signal_bar.ts == at(9, 35, 0), "the resume that closed before the fire signalled"
    assert sig.signal_at > fire.at


def resume_path(k: int) -> list[tuple[float, float]]:
    """The extension on bar 0, flat at the high, a deep dip on bar k-2, red, then green on bar k."""
    pairs = [(100.0, 103.0)] + [(103.0, 103.0)] * (k - 3)
    pairs += [(103.0, 101.0), (101.0, 100.9), (100.9, 101.5)]
    return pairs


def test_wait_pullback_filled_after_eleven():
    """No signal whose bar closes at or after 11:00; no fill at or after it. Gave up: no fill."""
    fire = make_fire(when=at(9, 31, 5))
    for k, ok in ((87, True), (88, True), (89, False)):
        bars = explicit_bars(resume_path(k), lag_s=2.0)
        world = ChainWorld([Spec(CALL, 0.30)], drive_prints([103.0]))
        sig = ea.wait_signal(fire, bars, world.timeline)
        assert sig.ok is ok, (k, sig.reason)
        if ok:
            assert sig.fill.ingest_ts < at(11, 0, 0)
    # served final 30 s late, the 10:58 bar's signal can only fill at 11:00:05: gave up
    late = explicit_bars(resume_path(88), lag_s=30.0)
    sig = ea.wait_signal(fire, late, ChainWorld([Spec(CALL, 0.30)], drive_prints([103.0])).timeline)
    assert not sig.ok and sig.code == "after_deadline" and sig.fill is None
    # and so can a recording hole that pushes the fill past 11:00
    holed = ChainWorld([Spec(CALL, 0.30)], drive_prints([103.0]), skip={at(10, 59, 5)})
    sig = ea.wait_signal(fire, explicit_bars(resume_path(88), lag_s=2.0), holed.timeline)
    assert not sig.ok and sig.code == "after_deadline" and sig.fill is None


def test_wait_pullback_read_a_missing_minute_as_a_flat_one():
    closes = pad(W1)
    bars = bars_from_closes(closes)
    del bars[4]                                    # the 09:34 bar was never recorded
    world = wait_world()
    sig = ea.wait_signal(up_fire(world), bars, world.timeline)
    assert not sig.ok and sig.code == "bars_missing"
    assert "09:34" in sig.reason


def test_wait_pullback_bought_a_contract_the_fill_snapshot_did_not_quote():
    """Chosen on the signal snapshot, absent from the fill snapshot: no trade, never a neighbour."""
    absent = {at(9, 38, 5): {CALL}}
    world = wait_world(absent=absent)
    fire = up_fire(world)
    got = timing(world, fire, bars_from_closes(pad(W1)))["WAIT_PULLBACK"]
    assert not got.decision.traded and got.code == "not_quoted_at_fill"
    assert got.decision.symbol is None


def test_wait_pullback_bought_the_wrong_side_on_a_down_drive():
    mirror = [200.0 - c for c in W1]               # the same path, mirrored about 100
    world = ChainWorld([Spec(CALL, 0.30), Spec(PUT, 0.30)], drive_prints(pad(mirror)))
    fire = fires_of(world)[0]
    assert fire.direction == "down"
    bars = bars_from_closes(pad(mirror))
    got = timing(world, fire, bars)["WAIT_PULLBACK"]
    assert got.decision.traded and got.decision.right == "P" and got.decision.symbol == PUT
    assert got.detail["signal_bar"] == bars[7].ts.astimezone(dt.UTC).isoformat()


def test_wait_pullback_read_a_fire_after_the_deadline():
    world = wait_world()
    late = make_fire(when=at(11, 0, 5))
    sig = ea.wait_signal(late, bars_from_closes(pad(W1, 200)), world.timeline)
    assert not sig.ok and sig.code == "after_deadline"
    on_the_dot = make_fire(when=at(11, 0, 0))
    assert ea.wait_signal(on_the_dot, bars_from_closes(pad(W1, 200)), world.timeline).code \
        == "after_deadline"


# ------------------------------------------------------------- the bars book
def _lines(day=DAY):
    """Version and final lines in the recorded bars book's own format."""
    def version(minute, o, c, h, first_seen="2026-09-29T09:40:30-04:00"):
        stamp = dt.datetime.combine(day, dt.time(9, minute), tzinfo=ea.ET).isoformat()
        return {"kind": "version", "symbol": "TSLA", "interval": "1m", "source": "webull",
                "bar_ts": stamp, "o": o, "c": c, "content_hash": h, "first_seen": first_seen}

    def final(minute, h, final_at):
        stamp = dt.datetime.combine(day, dt.time(9, minute), tzinfo=ea.ET).isoformat()
        return {"kind": "final", "symbol": "TSLA", "interval": "1m", "source": "webull",
                "bar_ts": stamp, "content_hash": h, "final_at": final_at}

    return version, final


def test_a_held_bar_that_was_never_final_was_read_as_a_bar():
    """A bar still forming (a version with no final line) is not a bar anyone had."""
    version, final = _lines()
    records = [version(30, 100.0, 100.4, "a"), final(30, "a", "2026-09-29T09:31:20-04:00"),
               version(31, 100.4, 100.9, "b")]           # held only: no final line
    got = ea.minute_bars_from_book(records, DAY)
    assert [b.ts.minute for b in got.bars] == [30]
    assert got.held_only == 1


def test_a_bar_of_another_symbol_or_source_was_merged_into_the_tape():
    version, final = _lines()
    other = {**version(31, 1.0, 1.1, "z"), "symbol": "NVDA"}
    other_final = {**final(31, "z", "2026-09-29T09:32:00-04:00"), "symbol": "NVDA"}
    foreign_source = {**version(32, 1.0, 1.1, "y"), "source": "nasdaq"}
    records = [version(30, 100.0, 100.4, "a"), final(30, "a", "2026-09-29T09:31:20-04:00"),
               other, other_final, foreign_source]
    got = ea.minute_bars_from_book(records, DAY)
    assert [b.ts.minute for b in got.bars] == [30]
    assert got.foreign == 3


def test_two_finalised_versions_of_one_bar_were_both_used():
    version, final = _lines()
    records = [version(30, 100.0, 100.4, "a"), final(30, "a", "2026-09-29T09:31:20-04:00"),
               version(30, 100.0, 100.6, "b"), final(30, "b", "2026-09-29T09:35:00-04:00")]
    got = ea.minute_bars_from_book(records, DAY)
    assert len(got.bars) == 1 and got.bars[0].close == pytest.approx(100.4)
    assert got.revised == 1, "the disagreement is counted, never hidden"


def test_a_naive_bar_stamp_was_guessed_to_be_utc():
    version, final = _lines()
    naive = {**version(30, 100.0, 100.4, "a"), "bar_ts": "2026-09-29T09:30:00"}
    got = ea.minute_bars_from_book([naive, final(30, "a", "2026-09-29T09:31:20-04:00")], DAY)
    assert got.bars == () and got.bad_stamp >= 1


def test_the_timing_bars_reader_disagreed_with_flip_as_reader():
    """The one-minute tape is read exactly as the sibling shadow reads it (same bars, same finals)."""
    from tbot.shadow_learning.research import flip_shadow as fs

    version, final = _lines()
    records = [version(30, 100.0, 100.4, "a"), final(30, "a", "2026-09-29T09:31:20-04:00"),
               version(31, 100.4, 100.9, "b"), final(31, "b", "2026-09-29T09:32:10-04:00"),
               version(32, 100.9, 101.0, "c"),
               version(33, 101.0, 101.2, "d"), final(33, "d", "2026-09-29T09:34:05-04:00"),
               version(33, 101.0, 101.1, "e"), final(33, "e", "2026-09-29T09:40:00-04:00")]
    mine = ea.minute_bars_from_book(records, DAY)
    theirs = fs.minute_bars(records, DAY)
    assert [(b.ts, b.open, b.close, b.final_at) for b in mine.bars] \
        == [(b.ts, b.open, b.close, b.final_at) for b in theirs.bars]
    assert (mine.held_only, mine.revised) == (theirs.held_only, theirs.revised)


# ================================================================ NEAR_MONEY
def near_world(*specs: Spec) -> tuple[ChainWorld, ea.Fire]:
    world = ChainWorld(list(specs), drive_prints(UP))
    return world, fires_of(world)[0]


def test_near_money_ranked_before_the_affordability_filter():
    """The closest-to-0.45 contract is $400 and unaffordable; the affordable one is bought."""
    dear = Spec("TSLA261002C00360000", 0.46, bid=3.96, ask=4.00)
    cheap = Spec("TSLA261002C00365000", 0.41, bid=1.46, ask=1.50)
    world, fire = near_world(dear, cheap, Spec(PUT, 0.30))
    td = ea.decide_near_money(fire, world.timeline, world.chain_at, config())
    assert td.decision.traded and td.decision.symbol == cheap.occ
    assert td.detail["in_band"] == 2 and td.detail["in_band_within_budget"] == 1


def test_near_money_bought_a_zero_dte_or_far_dated_contract():
    """In band and affordable at 1 DTE and 8 DTE, which the drive's picker would take; not here."""
    today_plus_1 = Spec("TSLA260930C00362500", 0.45, bid=1.16, ask=1.20,
                        expiry=dt.date(2026, 9, 30))
    far = Spec("TSLA261007C00362500", 0.44, bid=1.26, ask=1.30, expiry=dt.date(2026, 10, 7))
    ok = Spec("TSLA261002C00365000", 0.41, bid=1.46, ask=1.50)         # 3 DTE
    world, fire = near_world(today_plus_1, far, ok)
    td = ea.decide_near_money(fire, world.timeline, world.chain_at, config())
    assert td.decision.symbol == ok.occ and td.detail["dte"] == 3
    # on the same chain the drive's own picker takes the 1-DTE contract: the window is real
    drive = ea.decide_arm(fire, ea.ARMS[0], world.timeline, world.chain_at, config())
    assert drive.traded
    no_ok, fire2 = near_world(today_plus_1, far)
    nothing = ea.decide_near_money(fire2, no_ok.timeline, no_ok.chain_at, config())
    assert not nothing.decision.traded


@pytest.mark.parametrize("delta", [0.38, 0.53, 0.30])
def test_near_money_took_a_delta_outside_the_band(delta):
    world, fire = near_world(Spec("TSLA261002C00365000", delta, bid=1.46, ask=1.50))
    td = ea.decide_near_money(fire, world.timeline, world.chain_at, config())
    assert not td.decision.traded and td.code == ea.REASON_NO_CONTRACT
    assert td.detail["in_band"] == 0


def test_near_money_took_the_band_edges_out():
    for delta in (0.40, 0.50):
        world, fire = near_world(Spec("TSLA261002C00365000", delta, bid=1.46, ask=1.50))
        td = ea.decide_near_money(fire, world.timeline, world.chain_at, config())
        assert td.decision.traded, delta


def test_near_money_bought_a_contract_the_drives_liquidity_gate_refuses():
    """In band and affordable, with a 10% bid-ask: the drive's own friction gate refuses it."""
    wide = Spec("TSLA261002C00365000", 0.45, bid=1.40, ask=1.55)
    world, fire = near_world(wide)
    td = ea.decide_near_money(fire, world.timeline, world.chain_at, config())
    assert not td.decision.traded
    assert td.detail["in_band"] == 1 and td.detail["in_band_within_budget"] == 1
    thin = Spec("TSLA261002C00365000", 0.45, bid=1.46, ask=1.50, oi=50.0)
    world, fire = near_world(thin)
    assert not ea.decide_near_money(fire, world.timeline, world.chain_at, config()).decision.traded


def test_near_money_that_could_not_buy_looked_like_an_arm_that_chose_not_to():
    """Nothing in band is affordable: the row says how many, how dear, and at what budget."""
    dear = Spec("TSLA261002C00360000", 0.46, bid=4.96, ask=5.00)
    world, fire = near_world(dear)
    td = ea.decide_near_money(fire, world.timeline, world.chain_at, config())
    assert not td.decision.traded and td.code == ea.REASON_NO_CONTRACT
    assert td.detail == {"in_band": 1, "in_band_within_budget": 0,
                         "cheapest_in_band_ask": 5.0, "budget_usd": 191.0}
    assert "cheapest ask $5.00" in td.decision.reason and "$191" in td.decision.reason


def test_near_money_arm_that_bought_nothing_was_paired_as_a_zero():
    base = rec(dt.date(2026, 9, 1), "W0", 30, s0=-10.0, s1=-10.0)
    arm = rec(dt.date(2026, 9, 1), "NEAR_MONEY", 30, traded=False, s0=None, s1=None)
    cell = ea.timing_cell([base, arm], "NEAR_MONEY", 30, "S1")
    assert cell.rows == () and cell.excluded["arm_no_trade"] == 1


# ================================================================ LATE_SKIP
def _control(traded: bool = True) -> ea.TimingDecision:
    d = ea.ArmDecision(arm="W0", fire_key="k", nominal_at=at(9, 46, 5), snapshot_key="s",
                       traded=traded, reason=None if traded else "no contract", persistence_move=None,
                       right="C", symbol=CALL if traded else None)
    return ea.TimingDecision("W0", d, None if traded else ea.REASON_NO_CONTRACT)


@pytest.mark.parametrize(("move", "skipped"), [
    (0.0149, False), (0.0150, True), (0.0150 - 5e-10, True), (0.0151, True),
    (-0.0149, False), (-0.0150, True), (-0.03, True), (0.0030, False)])
def test_late_skip_skipped_at_a_move_just_under_the_threshold(move, skipped):
    fire = make_fire(direction="up" if move > 0 else "down", move=move)
    td = ea.decide_late_skip(fire, _control())
    assert td.skipped is skipped
    assert td.decision.traded is (not skipped)
    if not skipped:
        assert td.decision.symbol == CALL, "under the threshold it takes the baseline's trade"
    else:
        assert td.decision.symbol is None and td.code == ea.REASON_SKIPPED


def _skip_row(day, fire, *, skipped: bool, hold: int = 30) -> dict:
    return {**rec(day, "LATE_SKIP", hold, fire=fire, traded=not skipped, s0=None, s1=None),
            "skipped": skipped}


def test_late_skip_counted_an_unpriced_trade_as_zero():
    """The baseline had no usable quotes: skipping it avoided an UNKNOWN, not $0."""
    day = dt.date(2026, 9, 1)
    control = rec(day, "W0", 30, fire="14:00:00", s0=None, s1=None, priced=False)
    cell = ea.timing_cell([control, _skip_row(day, "14:00:00", skipped=True)], "LATE_SKIP",
                          30, "S1")
    assert cell.rows == ()
    assert cell.excluded["unpriced"] == 1
    summary = ea.summarise_cell(cell)
    assert summary["windows"] == 0 and summary["pairs"] == 0


def test_late_skip_recorded_a_declined_trade_as_a_priced_zero():
    """A declined fire's own row is a refusal, not a position that made $0 on a quote."""
    world = two_sided_world([100.2, 102.0])         # +2.0% by the 09:32:05 snapshot
    fire = fires_of(world)[0]
    assert fire.move == pytest.approx(0.02)
    decisions = timing(world, fire)
    priced = {n: (None if td.skipped else
                  ea.price_arm(td.decision, world.series, world.timeline, ea.TIMING_HOLDS_MIN))
              for n, td in decisions.items()}
    rows = ea.timing_records(fire, decisions, priced, open_source=ea.OPEN_FROM_BARS)
    skipped = [r for r in rows if r["arm"] == "LATE_SKIP"]
    assert len(skipped) == len(ea.TIMING_HOLDS_MIN)
    for r in skipped:
        assert r["skipped"] is True and r["traded"] is False
        assert r["reason_code"] == "skipped_late_move" and "skipped" in r["reason"]
        assert r["s0"]["priced"] is False and r["s0"]["pnl_usd"] is None
        assert r["s1"]["priced"] is False and r["s1"]["pnl_usd"] is None
    base = next(r for r in rows if r["arm"] == "W0" and r["hold_min"] == 30)
    assert base["s0"]["priced"] and base["s0"]["pnl_usd"] == pytest.approx(-2.12)


def test_late_skip_judged_trades_it_did_not_skip():
    day = dt.date(2026, 9, 1)
    rows = [rec(day, "W0", 30, fire="14:00:00", s0=-40.0, s1=-40.0),
            _skip_row(day, "14:00:00", skipped=True),
            rec(day, "W0", 30, fire="19:00:00", s0=25.0, s1=25.0),
            _skip_row(day, "19:00:00", skipped=False)]
    cell = ea.timing_cell(rows, "LATE_SKIP", 30, "S1")
    assert [r.diff_usd for r in cell.rows] == [40.0]
    assert cell.excluded["not_skipped"] == 1


def test_late_skip_valued_an_avoided_loss_as_a_loss():
    """Skipping a trade that lost $40 is +$40 to the arm; skipping one that made $25 is -$25."""
    day = dt.date(2026, 9, 1)
    rows = [rec(day, "W0", 30, fire="14:00:00", s0=-40.0, s1=-38.0),
            _skip_row(day, "14:00:00", skipped=True),
            rec(day, "W0", 30, fire="19:00:00", s0=25.0, s1=22.0),
            _skip_row(day, "19:00:00", skipped=True)]
    s1 = ea.timing_cell(rows, "LATE_SKIP", 30, "S1")
    assert sorted(r.diff_usd for r in s1.rows) == [-22.0, 38.0]
    s0 = ea.timing_cell(rows, "LATE_SKIP", 30, "S0")
    assert sorted(r.diff_usd for r in s0.rows) == [-25.0, 40.0]
    assert all(r.arm_usd == 0.0 for r in s1.rows), "a position that was never opened made $0"


def test_late_skip_paired_a_skip_with_a_baseline_that_made_no_trade():
    day = dt.date(2026, 9, 1)
    control = rec(day, "W0", 30, fire="14:00:00", traded=False, s0=None, s1=None)
    cell = ea.timing_cell([control, _skip_row(day, "14:00:00", skipped=True)], "LATE_SKIP",
                          30, "S1")
    assert cell.rows == () and cell.excluded["control_no_trade"] == 1


def test_late_skip_paired_a_baseline_cut_by_the_flatten_or_stale():
    day = dt.date(2026, 9, 1)
    cut = rec(day, "W0", 30, fire="14:00:00", s0=-5.0, s1=-5.0, cut=True)
    stale = rec(day, "W0", 30, fire="19:00:00", s0=-5.0, s1=-5.0, fresh=False)
    cell = ea.timing_cell([cut, _skip_row(day, "14:00:00", skipped=True),
                           stale, _skip_row(day, "19:00:00", skipped=True)], "LATE_SKIP", 30, "S1")
    assert cell.rows == ()
    assert cell.excluded["cut_by_flatten"] == 1 and cell.excluded["stale_quote"] == 1


def test_a_timing_row_of_another_source_was_paired():
    day = dt.date(2026, 9, 1)
    control = rec(day, "W0", 30, fire="14:00:00", s0=-10.0, s1=-10.0)
    foreign = rec(day, "FADE", 30, fire="14:00:00", s0=5.0, s1=5.0, source="nasdaq_chain")
    cell = ea.timing_cell([control, foreign], "FADE", 30, "S1")
    assert cell.rows == () and cell.excluded[ea.FOREIGN_KEY] == 1
    foreign_control = rec(day, "W0", 30, fire="14:00:00", s0=-10.0, s1=-10.0, source="nasdaq")
    ours = rec(day, "FADE", 30, fire="14:00:00", s0=5.0, s1=5.0)
    assert ea.timing_cell([foreign_control, ours], "FADE", 30, "S1").rows == ()


# ----------------------------------------------------------- real trades
def _real(day, hh, move, net, *, direction="down", symbol=PUT):
    opened = at(hh, 0, 0, day=day)
    return ea.RealDriveTrade(day, opened, opened + dt.timedelta(minutes=60), symbol, direction,
                             move, net)


def test_late_skip_judged_a_real_trade_with_no_recorded_reading():
    day = dt.date(2026, 9, 29)
    got = ea.late_skip_real([_real(day, 10, None, -30.0), _real(day, 11, -0.02, -20.0),
                             _real(day, 12, -0.01, +9.0)])
    assert got["trades"] == 3 and got["no_reading"] == 1
    assert got["would_skip"] == 1 and got["would_keep"] == 1
    assert [t["net_usd"] for t in got["skipped_trades"]] == [-20.0]


@pytest.mark.parametrize(("move", "skipped"), [
    (0.0150, True), (-0.0150, True), (0.0149, False), (-0.0149, False)])
def test_late_skip_kept_a_real_trade_at_exactly_the_threshold(move, skipped):
    """A real trade whose recorded reading is exactly 1.50% is one the arm declines."""
    got = ea.late_skip_real([_real(dt.date(2026, 9, 29), 10, move, -20.0)])
    assert (got["would_skip"], got["would_keep"]) == ((1, 0) if skipped else (0, 1))
    assert len(got["skipped_trades"]) == (1 if skipped else 0)


def test_late_skip_published_a_mean_over_real_trades_below_the_floor():
    day = dt.date(2026, 9, 29)
    got = ea.late_skip_real([_real(day, 10, -0.02, -20.0), _real(day, 12, 0.03, 15.0)])
    cell = got["cell"]
    assert cell["insufficient"] is True and cell["mean_usd"] is None
    assert cell["interval_usd"] is None
    assert cell["windows"] == 2
    assert "ledger" in cell["label"] and "REAL" in cell["label_shadow"]


def test_late_skip_valued_a_real_loss_it_would_have_avoided_with_the_wrong_sign():
    """Over the floors, avoiding real losses of $20 each averages +$20, not -$20."""
    days = [dt.date(2026, 9, 1) + dt.timedelta(days=i) for i in range(40)]
    trades = [_real(d, 10, -0.02, -20.0) for d in days if d.weekday() < 5]
    got = ea.late_skip_real(trades, floor_windows=3, floor_sessions=3)
    assert got["cell"]["mean_usd"] == pytest.approx(20.0)
    assert got["cell"]["insufficient"] is False


# ============================================================ the registry
def test_the_drive_wait_registry_moved_when_a_timing_constant_changed(monkeypatch):
    cfg = config()
    wait_hash = ea.registry_hash(cfg)
    timing_hash = ea.timing_registry_hash(cfg)
    monkeypatch.setattr(ea, "WAIT_PULLBACK_FRACTION", 0.5)
    monkeypatch.setattr(ea, "LATE_SKIP_MOVE", 0.02)
    monkeypatch.setattr(ea, "NEAR_MONEY_DELTA_MIN", 0.35)
    monkeypatch.setattr(ea, "NEAR_MONEY_DTE_MAX", 9)
    monkeypatch.setattr(ea, "TIMING_HOLDS_MIN", (10, 30))
    assert ea.registry_hash(cfg) == wait_hash, "a timing constant changed the DRIVE-WAIT registry"
    assert ea.timing_registry_hash(cfg) != timing_hash, "the timing registry ignored its own rule"


def test_the_timing_registry_moved_when_a_drive_wait_constant_changed(monkeypatch):
    cfg = config()
    base = ea.timing_registry_hash(cfg)
    monkeypatch.setattr(ea, "FLOOR_WINDOWS", 31)
    assert ea.timing_registry_hash(cfg) != base, "a changed floor is a new trial"


def test_the_drive_wait_arm_set_gained_a_timing_arm():
    assert [a.name for a in ea.ARMS] == ["W0", "W10", "W15", "W10s"]
    assert ea.HOLDS_MIN == (45, 60) and ea.CELLS[0] == ea.PRIMARY
    names = {a.name for a in ea.TIMING_ARMS}
    assert names == {"W0", "FADE", "WAIT_PULLBACK", "NEAR_MONEY", "LATE_SKIP"}
    assert ea.TIMING_JUDGED == ("FADE", "WAIT_PULLBACK", "NEAR_MONEY", "LATE_SKIP")
    assert ea.protocol(config())["arms"] == [
        {"name": a.name, "delay_min": a.delay_min, "persistence": a.persistence,
         "same_contract": a.same_contract, "role": a.role} for a in ea.ARMS]


def test_the_timing_protocol_read_the_live_drives_first_entry_minute_from_a_literal():
    cfg = config()
    assert ea.timing_protocol(cfg)["fire"]["start_min"] == cfg["opening_drive_first_entry_min"]
    moved = {**cfg, "opening_drive_first_entry_min": 16.0}
    assert ea.timing_registry_hash(moved) != ea.timing_registry_hash(cfg)


# ============================================================ records and cells
def test_a_modelled_price_was_reported_as_recorded():
    """Every timing row carries its provenance, and its prices are the book's own quotes."""
    specs = [Spec(CALL, 0.30, bid=1.00, ask=1.02), Spec(PUT, 0.30, bid=1.48, ask=1.52)]
    world = two_sided_world(specs=specs)
    fire = fires_of(world)[0]
    decisions = timing(world, fire)
    priced = {n: (None if td.skipped else
                  ea.price_arm(td.decision, world.series, world.timeline, ea.TIMING_HOLDS_MIN))
              for n, td in decisions.items()}
    rows = ea.timing_records(fire, decisions, priced, open_source=ea.OPEN_FROM_BARS)
    assert len(rows) == len(ea.TIMING_ARMS) * len(ea.TIMING_HOLDS_MIN)
    assert {r["price_basis"] for r in rows} == {"recorded"}
    assert {r["venue"] for r in rows} == {"webull"} and {r["source"] for r in rows} == {"webull_chain"}
    fade = next(r for r in rows if r["arm"] == "FADE" and r["hold_min"] == 30)
    assert fade["s0"]["entry_ask"] == 1.52 and fade["s0"]["exit_bid"] == 1.48
    assert fade["right"] == "P" and fade["symbol"] == PUT
    assert len({r["key"] for r in rows}) == len(rows)
    assert all(r["key"].startswith(fire.key) for r in rows)


def test_a_timing_key_collided_with_a_drive_wait_key():
    """Same fire, same hold: the timing control and the DRIVE-WAIT control are different keys' homes."""
    world = two_sided_world()
    fire = fires_of(world)[0]
    wait_priced = {a.name: ea.price_arm(
        ea.decide_arm(fire, a, world.timeline, world.chain_at, config()), world.series,
        world.timeline) for a in ea.ARMS[:1]}
    wait_rows = ea.arm_records(fire, wait_priced, open_source="webull bars book")
    decisions = timing(world, fire)
    priced = {n: ea.price_arm(td.decision, world.series, world.timeline, ea.TIMING_HOLDS_MIN)
              for n, td in decisions.items() if not td.skipped}
    timing_rows = ea.timing_records(fire, decisions, {**priced, "LATE_SKIP": None},
                                    open_source="webull bars book")
    shared = {r["key"] for r in wait_rows} & {r["key"] for r in timing_rows}
    assert shared, "the baseline reuses the control's key shape on purpose"
    for r in timing_rows:
        if r["key"] in shared:
            twin = next(w for w in wait_rows if w["key"] == r["key"])
            assert (twin["s0"], twin["s1"], twin["symbol"]) == (r["s0"], r["s1"], r["symbol"]), \
                "the timing baseline disagrees with the DRIVE-WAIT control it restates"


FIRE_TIMES_UTC = ("13:40:00", "14:50:00", "16:00:00", "17:10:00", "18:20:00", "19:30:00")
"""Seventy minutes apart: no two 55-minute holds overlap, so every fire is its own window."""


def _fade_cell(sessions: int, windows: int) -> dict:
    """``windows`` independent FADE-less-baseline pairs spread over ``sessions`` distinct dates."""
    rows = []
    for i in range(windows):
        day = dt.date(2026, 9, 1) + dt.timedelta(days=i % sessions)
        fire = FIRE_TIMES_UTC[i // sessions]
        rows += [rec(day, "W0", 30, fire=fire, s0=-10.0, s1=-10.0),
                 rec(day, "FADE", 30, fire=fire, s0=0.0, s1=0.0)]
    dates = {r["market_date"] for r in rows}
    summary = ea.build_timing_summary(
        rows, real_trades=[], calibration={"status": "ok", "reason": "ok"},
        sessions={d: {"status": "computed", "open_source": ea.OPEN_FROM_BARS} for d in dates},
        fires=[{}])
    cell = summary["arms"]["FADE"]["primary"]["S1"]
    assert (cell["windows"], cell["sessions"]) == (windows, sessions), "the builder is wrong"
    return cell


def test_the_session_floor_was_dropped_from_a_timing_cell():
    """30 independent windows are enough windows and still too few days: INSUFFICIENT."""
    cell = _fade_cell(sessions=5, windows=30)
    assert cell["insufficient"] is True and cell["mean_usd"] is None
    assert cell["interval_usd"] is None and cell["floor_sessions"] == 15


def test_the_window_floor_was_dropped_from_a_timing_cell():
    """29 windows over 20 days are enough days and one window short: INSUFFICIENT."""
    cell = _fade_cell(sessions=20, windows=29)
    assert cell["insufficient"] is True and cell["mean_usd"] is None
    assert cell["interval_usd"] is None and cell["floor_windows"] == 30


@pytest.mark.parametrize(("sessions", "windows"), [(15, 30), (16, 32)])
def test_a_timing_cell_at_both_floors_was_called_insufficient(sessions, windows):
    """The floors are exactly 30 windows and 15 sessions: at both, the statistics are computed."""
    cell = _fade_cell(sessions=sessions, windows=windows)
    assert cell["insufficient"] is False
    assert cell["mean_usd"] == pytest.approx(10.0) and cell["interval_usd"] is not None


def test_a_timing_cell_below_thirty_windows_published_a_statistic():
    rows = []
    for i in range(10):
        day = dt.date(2026, 9, 1) + dt.timedelta(days=i)
        rows += [rec(day, "W0", 30, s0=-10.0, s1=-10.0), rec(day, "FADE", 30, s0=5.0, s1=5.0)]
    cell = ea.summarise_cell(ea.timing_cell(rows, "FADE", 30, "S1"))
    assert cell["insufficient"] and cell["mean_usd"] is None and cell["interval_usd"] is None
    assert cell["windows"] == 10 and cell["floor_windows"] == ea.FLOOR_WINDOWS


def test_the_timing_summary_gave_a_verdict_below_the_floor():
    rows = [rec(dt.date(2026, 9, 1), "W0", 30), rec(dt.date(2026, 9, 1), "FADE", 30, s0=1, s1=1)]
    s = ea.build_timing_summary(
        rows, real_trades=[], calibration={"status": "ok", "reason": "ok"},
        sessions={"2026-09-01": {"status": "computed", "open_source": ea.OPEN_FROM_BARS}},
        fires=[{}])
    assert s["verdict"]["status"] == "INSUFFICIENT"
    assert all(a["verdict"]["status"] == "INSUFFICIENT" for a in s["arms"].values())
    assert set(s["arms"]) == set(ea.TIMING_JUDGED)
    assert s["promotion_applied"] is False and s["trial_cells"] == 16


def test_the_timing_verdict_ignored_a_replay_that_did_not_match_the_real_orders(monkeypatch):
    monkeypatch.setattr(ea, "FLOOR_WINDOWS", 2)
    monkeypatch.setattr(ea, "FLOOR_SESSIONS", 2)
    rows = []
    for i in range(4):
        day = dt.date(2026, 9, 1) + dt.timedelta(days=i)
        rows += [rec(day, "W0", 30, s0=-10.0, s1=-10.0), rec(day, "FADE", 30, s0=10.0, s1=10.0)]
    sessions = {r["market_date"]: {"status": "computed", "open_source": ea.OPEN_FROM_BARS}
                for r in rows}
    good = ea.build_timing_summary(rows, real_trades=[], fires=[{}], sessions=sessions,
                                   calibration={"status": "ok", "reason": "ok"})
    assert good["arms"]["FADE"]["verdict"]["status"] == "rule satisfied"
    bad = ea.build_timing_summary(rows, real_trades=[], fires=[{}], sessions=sessions,
                                  calibration={"status": "failed", "reason": "gap $0.35"})
    assert bad["arms"]["FADE"]["verdict"]["status"] == "withheld"


# ============================================================ off the trading path
def test_the_timing_section_can_reach_a_trading_adapter():
    tree = ast.parse(MODULE.read_text())
    modules = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            modules.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            modules.add(n.module)
            modules.update(f"{n.module}.{a.name}" for a in n.names)
    bad = sorted(m for m in modules if any(f in m for f in ("tbot.broker", "tbot.app", "webull",
                                                            "tbot.engine", "TradeClient",
                                                            "flip_shadow")))
    assert not bad, f"the module imports a path that can trade, or its own sibling: {bad}"


def test_the_timing_section_copied_the_drives_rules_instead_of_calling_them():
    text = MODULE.read_text()
    tree = ast.parse(text)
    defined = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    for name in ("select_contract", "passes_liquidity", "hold_exit", "price_structure",
                 "independent_windows", "pick_at_budget", "OpeningDriveLog"):
        assert name not in defined, f"{name} is copied into the module"
    for call in ("ca.pick_at_budget", "decide_arm(", "paired_cell(", "summarise_cell(",
                 "verdict({", "ca.effective_budget"):
        assert call in text, f"{call}: the timing section no longer reaches the shared rule"
    assert "ca.price_structure" in text and "ca.hold_exit" in text


def test_the_timing_arms_never_gave_a_model_a_field_for_a_price():
    """The timing rows hold no field a model could have written (CLAUDE.md section 3)."""
    world = two_sided_world()
    fire = fires_of(world)[0]
    decisions = timing(world, fire)
    rows = ea.timing_records(fire, decisions, dict.fromkeys(decisions), open_source="x")
    banned = {"model", "llm", "prompt", "confidence", "completion"}
    assert not (set().union(*(r.keys() for r in rows)) & banned)
    assert ca.PRICE_BASIS == "recorded"
