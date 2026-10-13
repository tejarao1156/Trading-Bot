"""The four pre-registered exit arms (EA-1), as pure functions.

``docs/audit/research/exits-replay.md`` replayed 16 exit rules on 11 real
round trips and could rank none of them (adjusted p = 0.48). It found instead
where an exit measurement goes wrong -- a second lot inheriting the first lot's
clock and high, a give-back arm gated at breakeven, a one-bid flash raising the
reference, a look-back that began before the fill -- and these tests are named
after those mistakes. Each was mutation-proven: the defect reinstated, the named
test watched to fail, the code restored.

Pure inputs only. The tests that need the 11 real paths are in
``test_exit_arms_replay_fixture.py``.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import tbot.risk.exit_arms as arms
from tbot.data.events import ScheduledEvent
from tbot.market_calendar import ET, session_for
from tbot.risk.exit_arms import (
    ALL_ARMS,
    ARMS,
    OFFLINE_ARMS,
    ArmKey,
    ArmLot,
    ArmObservation,
    ArmSpec,
    ArmState,
    cap_trigger,
    eligibility,
    evaluate_arm,
    evaluate_lots,
    giveback_trigger,
    momentum_trigger,
    replay_arm,
    session_flatten_at,
    underlying_change,
)
from tbot.risk.exits import ExitReason, ExitRules, event_aware_rules, should_exit

# Both config-derived defaults given, so building the rules reads no configuration.
RULES = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)
OCC = "TSLA261002P00335000"
T0 = dt.datetime(2026, 9, 28, 10, 0, tzinfo=ET)
STARTED = T0 - dt.timedelta(hours=1)
"""A process that has been up since before every lot below was opened."""


def lot(opened_at=T0, price=1.00, venue="webull", right="P", occ=OCC):
    return ArmLot(venue=venue, occ=occ, right=right, opened_at=opened_at, price=price)


def path(start, bids, *, step_s=60, age=5.0, underlying=None, venue="webull", occ=OCC):
    """One observation per ``step_s`` from ``start``; ``underlying`` is a parallel
    list of prints or None. Each observation carries the readings BEFORE it."""
    obs, seen = [], []
    for i, bid in enumerate(bids):
        at = start + dt.timedelta(seconds=step_s * i)
        und = None if underlying is None else underlying[i]
        obs.append(ArmObservation(venue=venue, occ=occ, at=at, sellable=bid, quote_age_s=age,
                                  underlying=und, spot_history=tuple(seen)))
        if und is not None:
            seen.append((at, und))
    return obs


def _run_python(code):
    """Run ``code`` in a fresh interpreter. This checkout's path contains a colon,
    which PYTHONPATH would split in two, so ``src`` goes in as an argument."""
    src = Path(__file__).resolve().parents[1] / "src"
    return subprocess.run([sys.executable, "-c", code, str(src)], capture_output=True,
                          text=True, timeout=120,
                          env={"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/")})


def spec(kind, param, name="X", needs_high_water=False):
    return ArmSpec(name, kind, param, needs_high_water)


# ------------------------------------------------------------------ registry
def test_an_arm_parameter_changed_without_a_new_trial():
    """The four arms are fixed in code now; a later edit is a new trial in the
    trial registry, not a tweak. This pins the pre-registered table."""
    table = {n: (a.kind, a.param, a.needs_high_water, a.primary) for n, a in ALL_ARMS.items()}
    assert table == {
        "HOLD60": ("cap", 60.0, False, True),
        "HOLD30": ("cap", 30.0, False, False),
        "GB30C": ("giveback", 0.30, True, False),
        "MOM3": ("momentum", 0.25, True, False),
        # Added 2026-10-05 (QUICK-PROFIT, shadow only): see tests/test_exit_arms_profit_arms.py.
        "TP8": ("take_profit", 8.0, False, False),
        "TP15": ("take_profit", 15.0, False, False),
        "TP25": ("take_profit", 25.0, False, False),
        "LK12_6": ("lock", 12.0, True, False),
        # Added 2026-10-13 (STACK-1 / DYN-LITE, shadow only): see tests/test_dyn_lite_arms.py.
        "CUT5": ("loser_cut", 5.0, True, False),
        "CUT10": ("loser_cut", 10.0, True, False),
        "D7P5": ("downtick", 5.0, True, False),
    }
    # The live shadow runs eight; the other three are studied offline only (QUICK-PROFIT-2): with
    # the $12 tier on, the live exit sells at +$12 and none of them could ever fire there. The
    # three added on 13 Oct 2026 sit BELOW the tier (a loser is under its price and a +$5 gate is
    # under +$12), so each can fire live.
    assert list(ARMS) == ["HOLD60", "HOLD30", "GB30C", "MOM3", "TP8", "CUT5", "CUT10", "D7P5"]
    assert list(OFFLINE_ARMS) == ["TP15", "TP25", "LK12_6"]
    assert list(ALL_ARMS) == [*ARMS, *OFFLINE_ARMS]
    assert arms.MOM_LOOKBACK_S == 180.0
    assert arms.MOM_LOOKBACK_TOLERANCE_S == 40.0
    assert arms.ROUND_TRIP_FEES == 0.12


def test_the_arm_registry_was_editable_at_run_time():
    with pytest.raises(TypeError):
        ARMS["HOLD90"] = spec("cap", 90.0)  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        ARMS["HOLD60"].param = 45.0  # type: ignore[misc]


def test_the_exit_arms_read_config_at_import():
    """``ExitRules()`` resolves two defaults from ``load_config``; an arm module
    that built one at import would latch the configuration before dotenv loads
    (the ``_default_trend_exit_fee`` lesson). In a fresh interpreter with
    ``load_config`` made fatal, import the module, build the rules and replay
    every arm."""
    code = """
import datetime as dt, sys
sys.path.insert(0, sys.argv[1])
import tbot.config, tbot.risk.exits as exits
def boom(*a, **k):
    raise AssertionError("an exit arm read the configuration")
tbot.config.load_config = boom
exits.load_config = boom
import tbot.risk.exit_arms as m
from tbot.market_calendar import ET
rules = exits.ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)
t0 = dt.datetime(2026, 9, 28, 10, 0, tzinfo=ET)
lot = m.ArmLot("webull", "TSLA261002P00335000", "P", t0, 1.0)
obs = [m.ArmObservation("webull", lot.occ, t0 + dt.timedelta(minutes=i + 1), b, 5.0, u)
       for i, (b, u) in enumerate([(1.0, 100.0), (1.0, 100.0), (0.5, 101.0)])]
for a in m.ARMS.values():
    m.replay_arm(a, lot, obs, flatten_at=None, process_started_at=t0 - dt.timedelta(hours=1),
                 rules=rules)
print("ok")
"""
    r = _run_python(code)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr[-800:]


def test_importing_the_exit_arms_changed_an_exit_decision():
    """Requirement zero: with nothing calling this module, the exit ladder must
    decide exactly as it did. Two fresh interpreters run ``should_exit`` over the
    same seeded inputs, one having imported the arms first; the decisions must be
    byte-identical."""
    code = """
import random, sys, json, datetime as dt
sys.path.insert(0, sys.argv[1])
{extra}
from tbot.risk.exits import ExitRules, should_exit
from tbot.market_calendar import ET
rules = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)
rng = random.Random(20261001)
out = []
for _ in range(400):
    now = dt.datetime(2026, 9, 28, 9, 30, tzinfo=ET) + dt.timedelta(minutes=rng.randint(0, 389))
    entry = round(rng.uniform(0.5, 3.0), 2)
    mark = round(entry * rng.uniform(0.4, 1.7), 2)
    opened = now - dt.timedelta(minutes=rng.randint(0, 240))
    d = should_exit(now=now, entry_price=entry, mark=mark, sellable=mark, opened_at=opened,
                    expiry=dt.date(2026, 10, 16), rules=rules)
    out.append([str(d.reason), d.detail])
print(json.dumps(out))
"""
    def run(extra):
        r = _run_python(code.format(extra=extra))
        assert r.returncode == 0, r.stderr[-800:]
        return r.stdout
    assert run("") == run("import tbot.risk.exit_arms")
    assert json.loads(run("import tbot.risk.exit_arms"))  # decided something


# ------------------------------------------------------------------ the lot's own clock
def test_a_second_lot_inherited_the_first_lots_clock():
    """Two buys of one contract 34 minutes apart (the real Mon 09:47 / 10:21
    shape). HOLD60 for the second lot fires at ITS OWN +60, not the position's."""
    lot1 = lot(T0)
    lot2 = lot(T0 + dt.timedelta(minutes=34))
    obs = path(T0 + dt.timedelta(minutes=1), [1.0] * 100)
    states: dict = {}
    fired_at: dict = {}
    for o in obs:
        open_lots = [lot1] + ([lot2] if o.at > lot2.opened_at else [])
        states, steps = evaluate_lots([ARMS["HOLD60"]], open_lots, o, states,
                                      process_started_at=STARTED, rules=RULES)
        for key, step in steps:
            if step.fired and key.opened_at not in fired_at:
                fired_at[key.opened_at] = o.at
    assert fired_at[lot1.opened_at] == T0 + dt.timedelta(minutes=60)
    assert fired_at[lot2.opened_at] == lot2.opened_at + dt.timedelta(minutes=60)
    assert fired_at[lot2.opened_at] > fired_at[lot1.opened_at]


def test_a_cap_measured_a_clock_running_backwards_as_age_zero():
    assert cap_trigger(opened_at=T0, now=T0 - dt.timedelta(seconds=1), minutes=30) is None
    assert cap_trigger(opened_at=T0, now=T0 + dt.timedelta(minutes=30), minutes=30) is True
    assert cap_trigger(opened_at=T0, now=T0 + dt.timedelta(minutes=29, seconds=59),
                       minutes=30) is False


def test_an_overnight_hold_was_charged_for_the_night_by_a_cap():
    """Trading minutes, from the exchange calendar: 15:30 Monday to 10:00 Tuesday
    is 30 + 30 = 60 trading minutes, not 18.5 hours."""
    mon = dt.datetime(2026, 9, 28, 15, 30, tzinfo=ET)
    assert cap_trigger(opened_at=mon, now=dt.datetime(2026, 9, 29, 9, 59, tzinfo=ET),
                       minutes=60) is False
    assert cap_trigger(opened_at=mon, now=dt.datetime(2026, 9, 29, 10, 0, tzinfo=ET),
                       minutes=60) is True


# ------------------------------------------------------------------ the lot's own high
def test_a_second_lot_inherited_the_first_lots_high_water_mark():
    """Lot 2's give-back reference starts at ITS OWN first sellable. Its first bid
    here is 0.69 of lot 1's high -- a position-level reference would fire it on
    its first evaluation (the real Mon 10:21 shape was 0.81)."""
    gb = ARMS["GB30C"]
    lot1 = lot(T0)
    lot2 = lot(T0 + dt.timedelta(minutes=3))
    bids = [1.00, 1.00, 1.00, 0.69, 0.69, 0.69]
    states: dict = {}
    seen: dict = {}
    for o in path(T0 + dt.timedelta(minutes=1), bids):
        open_lots = [lot1] + ([lot2] if o.at > lot2.opened_at else [])
        states, steps = evaluate_lots([gb], open_lots, o, states,
                                      process_started_at=STARTED, rules=RULES)
        for key, step in steps:
            seen.setdefault(key.opened_at, []).append(step)
    assert any(s.fired for s in seen[lot1.opened_at])  # lot 1: 0.69 <= 0.70 x 1.00
    assert not any(s.fired for s in seen[lot2.opened_at])
    key2 = ArmKey("webull", OCC, lot2.opened_at, "GB30C")
    assert states[key2].high == 0.69


def test_a_giveback_arm_seeded_its_high_at_the_price_paid():
    """Seeded at the price paid (the engine's start for a trail) instead of the
    lot's first sellable, a lot that opens already 22% under its fill is 'given
    back' before it has had a single reading."""
    g = spec("giveback", 0.20, "GB20", True)
    out = replay_arm(g, lot(price=1.00), path(T0 + dt.timedelta(minutes=1), [0.78] * 4),
                     flatten_at=None, process_started_at=STARTED, rules=RULES)
    assert out.status == "open"


def test_a_giveback_arm_reused_the_breakeven_gate_and_never_fired_on_a_loser():
    """A lot 1% under water at its first bid that never gets back above the price
    paid, then falls to 69% of its high, must fire. ``desired_stop`` returns None
    for every such lot (9 of the 11 real ones were under water at the first bid)."""
    gb = ARMS["GB30C"]
    bids = [0.99, 1.00, 1.00, 0.69]       # price paid 1.10: the high never reaches it
    out = replay_arm(gb, lot(price=1.10), path(T0 + dt.timedelta(minutes=1), bids),
                     flatten_at=None, process_started_at=STARTED, rules=RULES)
    assert out.status == "fired"
    assert out.index == 3


def test_a_giveback_arm_was_armed_only_after_a_gain_and_missed_the_first_cycle():
    """Armed from the FIRST evaluation. The first reading seeds the high (and so can
    never itself fire: it IS the high); the very next reading is judged against it with
    no gain required. A lot that never rises above its price paid -- the bid is 1.00
    against 1.10 paid, 9 of the 11 real lots were under water at the first bid -- fires
    on the second reading when it falls to 0.69. A gate on a gain (``high > price_paid``),
    or a first reading that is not kept, leaves it unarmed."""
    paid = 1.10
    state, fired = giveback_trigger(None, price_paid=paid, now=T0, sellable=1.00,
                                    quote_age_s=5.0, giveback=0.30, rules=RULES)
    assert fired is False
    assert state.high == 1.00 and state.prev == (T0, 1.00)
    assert state.high < paid                       # never in the money
    state, fired = giveback_trigger(state, price_paid=paid, now=T0 + dt.timedelta(minutes=1),
                                    sellable=0.69, quote_age_s=5.0, giveback=0.30, rules=RULES)
    assert fired is True
    assert state.high == 1.00


def test_a_giveback_at_exactly_the_threshold_was_not_a_fire():
    """'At or below': a bid of exactly 0.70 against a confirmed high of 1.00 fires GB30C,
    and 0.71 does not. The comparison is inclusive; the binary residue of 1 - 0.30 must
    not decide it."""
    def second(bid):
        state, _ = giveback_trigger(None, price_paid=1.0, now=T0, sellable=1.00, quote_age_s=5.0,
                                    giveback=0.30, rules=RULES)
        return giveback_trigger(state, price_paid=1.0, now=T0 + dt.timedelta(minutes=1),
                                sellable=bid, quote_age_s=5.0, giveback=0.30, rules=RULES)[1]
    assert second(0.70) is True
    assert second(0.71) is False


def test_a_lot_net_charged_one_round_trip_for_a_multi_contract_lot():
    """Fees are per contract: 3 contracts bought at 1.00 and sold at 1.10 net
    3 x (10.00 - 0.12)."""
    assert arms.lot_net(1.00, 1.10, 3) == pytest.approx(3 * (10.00 - 0.12))
    assert arms.lot_net(1.00, 1.10) == pytest.approx(10.00 - 0.12)
    assert arms.lot_net(1.00, None) is None
    assert arms.lot_net(1.00, float("inf")) is None


def test_one_bid_flash_raised_the_giveback_reference():
    """Bids 0.90, 0.93, 0.91, 0.94, 1.04, 0.90, 0.77: the confirmed high stays at
    0.94 and a 20% arm does not fire at 0.77. The RAW high (1.04) fires it, as
    Monday's first trip did."""
    bids = [0.90, 0.93, 0.91, 0.94, 1.04, 0.90, 0.77]
    g20 = spec("giveback", 0.20, "GB20", True)
    out = replay_arm(g20, lot(price=0.95), path(T0 + dt.timedelta(minutes=1), bids),
                     flatten_at=None, process_started_at=STARTED, rules=RULES)
    assert out.status == "open"
    state = None
    for o in path(T0 + dt.timedelta(minutes=1), bids):
        state, _ = giveback_trigger(state, price_paid=0.95, now=o.at, sellable=o.sellable,
                                    quote_age_s=5.0, giveback=0.20, rules=RULES)
    assert state.high == pytest.approx(0.94)
    assert (1 - 0.20) * max(bids) + 1e-9 >= 0.77      # the raw high WOULD have fired
    assert not (1 - 0.20) * state.high + 1e-9 >= 0.77  # the confirmed one does not


def test_an_unreadable_bid_was_read_as_no_giveback():
    """Unknown is not zero: no bid, a zero bid, a NaN, a stale quote and an
    unknown age all return None and leave the state untouched."""
    base = ArmState(high=1.0, prev=(T0, 1.0), prev_age_s=5.0)
    later = T0 + dt.timedelta(minutes=1)
    for sellable, age in [(None, 5.0), (0.0, 5.0), (float("nan"), 5.0), (float("inf"), 5.0), (0.5, 31.0),
                          (0.5, None), (0.5, float("nan")), (0.5, -1.0)]:
        state, fired = giveback_trigger(base, price_paid=1.0, now=later, sellable=sellable,
                                        quote_age_s=age, giveback=0.30, rules=RULES)
        assert fired is None, (sellable, age)
        assert state is base
    state, fired = giveback_trigger(base, price_paid=1.0, now=later, sellable=0.5,
                                    quote_age_s=5.0, giveback=0.30, rules=RULES)
    assert fired is True


def test_an_arm_step_on_an_unreadable_bid_was_counted_as_evaluated():
    gb = ARMS["GB30C"]
    bad = ArmObservation("webull", OCC, T0 + dt.timedelta(minutes=1), None, None)
    step = evaluate_arm(gb, lot(), bad, None, process_started_at=STARTED, rules=RULES)
    assert step.status == "unevaluable" and step.fired is None
    assert step.state.unevaluable_cycles == 1


# ------------------------------------------------------------------ the momentum window
def test_a_momentum_window_began_before_the_fill():
    """A look-back print older than the fill describes a move the lot never held
    through. The put is bought at T0; one minute later the print 120 s before the
    fill is the nearest to the 180 s target, and it is ignored -- unknown, not a
    signal."""
    now = T0 + dt.timedelta(minutes=1)
    history = [(T0 - dt.timedelta(seconds=120), 100.0)]
    assert underlying_change(now=now, underlying=105.0, history=history, opened_at=T0) is None
    _, fired = momentum_trigger(None, right="P", opened_at=T0, now=now, sellable=1.0,
                                quote_age_s=5.0, underlying=105.0, spot_history=history,
                                bid_giveback=0.25, rules=RULES)
    assert fired is None                      # the bid leg held, the spot leg is unknowable
    # the same 180 s look-back, taken AFTER the fill, is used
    later = T0 + dt.timedelta(minutes=6)
    assert underlying_change(now=later, underlying=105.0,
                             history=[(later - dt.timedelta(seconds=180), 100.0)],
                             opened_at=T0) == pytest.approx(5.0)


def test_a_momentum_lookback_outside_its_tolerance_was_used():
    now = T0 + dt.timedelta(minutes=10)
    near = [(now - dt.timedelta(seconds=180 + 40), 100.0)]
    far = [(now - dt.timedelta(seconds=180 + 41), 100.0)]
    assert underlying_change(now=now, underlying=101.0, history=near, opened_at=T0) == 1.0
    assert underlying_change(now=now, underlying=101.0, history=far, opened_at=T0) is None


def test_a_momentum_arm_read_a_print_taken_after_the_decision():
    """Point in time: only readings strictly before ``now`` can be the look-back,
    even if a caller hands over the whole day. At the arm's 180 s look-back a later
    print is out of tolerance anyway, so this uses a short look-back, where only
    the filter keeps the future out."""
    now = T0 + dt.timedelta(minutes=10)
    future = [(now + dt.timedelta(seconds=1), 90.0), (now, 90.0)]
    assert underlying_change(now=now, underlying=101.0, history=future, opened_at=T0,
                             lookback_s=10.0) is None
    past = [*future, (now - dt.timedelta(seconds=10), 100.0)]
    assert underlying_change(now=now, underlying=101.0, history=past, opened_at=T0,
                             lookback_s=10.0) == 1.0


def test_the_momentum_sign_was_not_flipped_for_a_call():
    now = T0 + dt.timedelta(minutes=10)
    hist = [(now - dt.timedelta(seconds=180), 100.0)]

    def fires(right, und):
        _, f = momentum_trigger(None, right=right, opened_at=T0, now=now, sellable=1.0,
                                quote_age_s=5.0, underlying=und, spot_history=hist,
                                bid_giveback=0.25, rules=RULES)
        return f

    assert fires("P", 101.0) is True and fires("P", 99.0) is False
    assert fires("C", 99.0) is True and fires("C", 101.0) is False
    assert fires("P", 100.0) is False and fires("C", 100.0) is False   # zero is not adverse
    assert fires("X", 101.0) is None                                    # unknown right: unknown


def test_the_momentum_bid_leg_fires_on_the_raw_high_not_the_confirmed_one():
    """MOM3's bid leg uses the RAW high: a flash to 1.04 then 0.77 is 74% of it."""
    state = None
    result = None
    for o in path(T0 + dt.timedelta(minutes=1), [0.90, 1.04, 0.77]):
        state, result = momentum_trigger(state, right="P", opened_at=T0, now=o.at,
                                         sellable=o.sellable, quote_age_s=5.0,
                                         underlying=None, spot_history=(),
                                         bid_giveback=0.25, rules=RULES)
    assert result is True and state.high == 1.04


# ------------------------------------------------------------------ pricing
def test_a_shadow_arm_was_priced_on_the_snapshot_that_fired_it():
    """The verdict is decided on one observation and priced on the NEXT:
    ``would_exit_price`` is the next bid, ``bid_at_signal`` the firing one."""
    bids = [1.00] * 29 + [1.10, 0.90, 0.80]
    out = replay_arm(ARMS["HOLD30"], lot(), path(T0 + dt.timedelta(minutes=1), bids),
                     flatten_at=None, process_started_at=STARTED, rules=RULES)
    assert out.status == "fired" and out.index == 29
    v = out.verdict
    assert v.bid_at_signal == 1.10 and v.would_exit_price == 0.90
    assert v.net_at_signal == pytest.approx((1.10 - 1.00) * 100 - 0.12)
    assert v.net_at_next == pytest.approx((0.90 - 1.00) * 100 - 0.12)


def test_a_shadow_arm_priced_a_verdict_with_no_next_observation_at_zero():
    out = replay_arm(ARMS["HOLD30"], lot(), path(T0 + dt.timedelta(minutes=1), [1.0] * 29 + [1.1]),
                     flatten_at=None, process_started_at=STARTED, rules=RULES)
    assert out.status == "fired"
    assert out.verdict.would_exit_price is None and out.verdict.net_at_next is None
    assert out.verdict.bid_at_signal == 1.1


# ------------------------------------------------------------------ the session-end flatten
def _quiet_day_obs(day, open_h, open_m, minutes=240):
    start = dt.datetime(day.year, day.month, day.day, open_h, open_m, tzinfo=ET)
    return path(start, [1.0] * minutes)


def test_an_arm_fired_after_the_session_flatten():
    """The flatten wins at 15:40, at 15:30 on the two days before a release, and at
    12:40 on a 13:00 half day -- an arm that would only have fired later never does."""
    hold60 = ARMS["HOLD60"]
    release = [ScheduledEvent("Q3 deliveries", dt.datetime(2026, 10, 2, 9, 1, tzinfo=ET),
                              "deliveries", source="test")]
    cases = [
        # (label, lot opened, schedule, expected flatten wall time)
        ("ordinary day", dt.datetime(2026, 9, 28, 14, 50, tzinfo=ET), [], (15, 40)),
        ("two days before a release", dt.datetime(2026, 9, 30, 14, 40, tzinfo=ET),
         release, (15, 30)),
        ("13:00 half day", dt.datetime(2026, 11, 27, 11, 50, tzinfo=ET), [], (12, 40)),
    ]
    for label, opened, schedule, (h, m) in cases:
        flatten = session_flatten_at(opened, RULES, schedule)
        assert (flatten.hour, flatten.minute) == (h, m), label
        obs = path(opened + dt.timedelta(minutes=1), [1.0] * 120)
        out = replay_arm(hold60, lot(opened_at=opened), obs, flatten_at=flatten,
                         process_started_at=opened - dt.timedelta(hours=1), rules=RULES)
        assert out.status == "session_end", label
        assert out.at == flatten, label
        # without the flatten the arm WOULD have fired later: the test has teeth
        free = replay_arm(hold60, lot(opened_at=opened), obs, flatten_at=None,
                          process_started_at=opened - dt.timedelta(hours=1), rules=RULES)
        assert free.status == "fired" and free.at > flatten, label


def test_an_arm_beat_the_flatten_on_a_tie():
    """HOLD30 comes due on the very observation the flatten starts: the flatten wins."""
    flatten = dt.datetime(2026, 9, 28, 15, 40, tzinfo=ET)
    opened = flatten - dt.timedelta(minutes=30)
    obs = path(opened + dt.timedelta(minutes=1), [1.0] * 40)
    out = replay_arm(ARMS["HOLD30"], lot(opened_at=opened), obs, flatten_at=flatten,
                     process_started_at=opened - dt.timedelta(hours=1), rules=RULES)
    assert out.status == "session_end" and out.at == flatten


def test_the_arm_flatten_moment_disagreed_with_the_exit_ladders_own():
    """The flatten is taken from ``tbot.risk.exits``, not retyped: the moment this
    module reports is exactly the first minute ``should_exit`` answers SESSION_END."""
    release = [ScheduledEvent("Q3 deliveries", dt.datetime(2026, 10, 2, 9, 1, tzinfo=ET),
                              "deliveries", source="test")]
    for day, schedule in [(dt.date(2026, 9, 28), []), (dt.date(2026, 9, 30), release),
                          (dt.date(2026, 11, 27), []), (dt.date(2026, 12, 24), [])]:
        assert session_for(day) is not None
        noon = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        flatten = session_flatten_at(noon, RULES, schedule)
        ladder = event_aware_rules(noon, RULES, schedule)

        def reason(now, ladder=ladder, noon=noon):
            return should_exit(now=now, entry_price=1.0, mark=1.0, sellable=1.0,
                               opened_at=noon, expiry=dt.date(2026, 12, 31),
                               rules=ladder).reason

        assert reason(flatten - dt.timedelta(minutes=1)) is not ExitReason.SESSION_END, day
        assert reason(flatten) is ExitReason.SESSION_END, day


def test_a_flatten_was_computed_for_a_closed_market():
    sat = dt.datetime(2026, 9, 26, 12, 0, tzinfo=ET)
    assert session_flatten_at(sat, RULES, []) is None


def test_the_flatten_used_the_utc_date_after_the_market_day_ended():
    """21:34 Eastern is already tomorrow in UTC; the session is the market's date."""
    evening = dt.datetime(2026, 9, 28, 21, 34, tzinfo=ET)
    flatten = session_flatten_at(evening.astimezone(dt.UTC), RULES, [])
    assert flatten == dt.datetime(2026, 9, 28, 15, 40, tzinfo=ET)


# ------------------------------------------------------------------ restarts and venues
def test_a_restart_gave_a_giveback_arm_a_high_water_mark_it_never_measured():
    """A lot opened before this process started is ineligible for GB30C and MOM3
    (their high is unmeasured); the HOLD arms derive from the fill time and stay
    valid."""
    opened = T0
    restart = T0 + dt.timedelta(minutes=20)
    bids = [1.0, 1.0, 0.50, 0.50] + [0.50] * 60
    obs = path(T0 + dt.timedelta(minutes=25), bids)
    out = {n: replay_arm(a, lot(opened_at=opened), obs, flatten_at=None,
                         process_started_at=restart, rules=RULES) for n, a in ARMS.items()}
    assert out["GB30C"].status == "ineligible_restart" and out["GB30C"].verdict is None
    assert out["MOM3"].status == "ineligible_restart"
    assert out["HOLD30"].status == "fired" and out["HOLD60"].status == "fired"
    assert eligibility(ARMS["GB30C"], opened_at=opened, process_started_at=restart) \
        == "ineligible_restart"
    assert eligibility(ARMS["HOLD60"], opened_at=opened, process_started_at=restart) == "eligible"
    # a lot opened at the very moment the process started was seen from its first sellable
    assert eligibility(ARMS["GB30C"], opened_at=restart, process_started_at=restart) == "eligible"


def test_a_simulator_lot_shared_arm_state_with_a_webull_lot():
    """State is keyed by venue as well as contract and fill time, and a lot is
    only graded against the book of its own venue.

    The ``states`` mapping is carried from call to call, so the KEY is what keeps two
    venues apart (the observation filter only decides who is stepped). A Webull
    observation seeds the Webull lot's confirmed high at 1.00; the simulator's book
    for the SAME contract and fill time then shows its own first sellable, 0.69. The
    simulator lot must seed at 0.69 (it is its own high: it cannot have given anything
    back) and not fire; a key without the venue hands it the Webull high of 1.00 and
    0.69 fires."""
    gb = ARMS["GB30C"]
    wb, sim = lot(venue="webull"), lot(venue="simulator")
    wb_key, sim_key = (ArmKey(v, OCC, T0, "GB30C") for v in ("webull", "simulator"))
    wb_obs = path(T0 + dt.timedelta(minutes=1), [1.00, 1.00], venue="webull")
    states, steps = {}, []
    for o in wb_obs:
        states, steps = evaluate_lots([gb], [wb, sim], o, states,
                                      process_started_at=STARTED, rules=RULES)
        assert [k.venue for k, _ in steps] == ["webull"]      # the simulator lot is skipped
    assert set(states) == {wb_key}
    assert states[wb_key].high == 1.00

    sim_obs = path(T0 + dt.timedelta(minutes=3), [0.69], venue="simulator")[0]
    states, steps = evaluate_lots([gb], [wb, sim], sim_obs, states,
                                  process_started_at=STARTED, rules=RULES)
    assert [k.venue for k, _ in steps] == ["simulator"]
    assert set(states) == {wb_key, sim_key}
    assert states[wb_key].high == 1.00                        # the Webull lot's state is untouched
    assert states[sim_key].high == 0.69                       # the simulator lot seeded itself
    assert steps[0][1].fired is False and steps[0][1].status == "not_fired"


def test_an_arm_graded_a_lot_against_another_contracts_book():
    other = ArmObservation("webull", "TSLA261002P00340000", T0 + dt.timedelta(minutes=1),
                           1.0, 5.0)
    step = evaluate_arm(ARMS["HOLD30"], lot(), other, None, process_started_at=STARTED,
                        rules=RULES)
    assert step.status == "unevaluable" and step.fired is None


def test_a_naive_now_or_fill_time_was_accepted_by_the_momentum_window():
    """The momentum window's own clock and fill time are guarded, not only the readings
    inside its history. With an empty history, or an unusable underlying, nothing else
    would touch the naive stamp, so the arm would quietly answer ``None`` for a clock
    it had guessed at instead of refusing it."""
    naive = dt.datetime(2026, 9, 28, 10, 0)
    aware_history = [(T0 - dt.timedelta(seconds=180), 100.0)]
    for history in ([], aware_history):
        with pytest.raises(ValueError):
            underlying_change(now=naive, underlying=101.0, history=history, opened_at=T0)
        with pytest.raises(ValueError):
            underlying_change(now=T0, underlying=101.0, history=history, opened_at=naive)
    with pytest.raises(ValueError):          # even when the underlying is unusable
        underlying_change(now=naive, underlying=None, history=[], opened_at=T0)
    with pytest.raises(ValueError):
        underlying_change(now=T0, underlying=None, history=[], opened_at=naive)


def test_a_naive_clock_was_guessed_as_utc_by_an_arm():
    naive = dt.datetime(2026, 9, 28, 10, 0)
    with pytest.raises(ValueError):
        cap_trigger(opened_at=naive, now=T0, minutes=30)
    with pytest.raises(ValueError):
        cap_trigger(opened_at=T0, now=naive, minutes=30)
    with pytest.raises(ValueError):
        giveback_trigger(None, price_paid=1.0, now=naive, sellable=1.0, quote_age_s=5.0,
                         giveback=0.3, rules=RULES)
    with pytest.raises(ValueError):
        underlying_change(now=T0, underlying=1.0, history=[(naive, 1.0)], opened_at=T0)
    with pytest.raises(ValueError):
        eligibility(ARMS["GB30C"], opened_at=naive, process_started_at=T0)
    with pytest.raises(ValueError):
        session_flatten_at(naive, RULES, [])


# ------------------------------------------------------------------ boundaries (EA-1 round 3 sweep)
# Each test below is the twin of a rule a plausible-but-wrong implementation would
# still satisfy under the tests above: a threshold at a value where < and <= agree,
# a choice among several candidates when only one was offered, a field that no
# assertion read.
def test_a_cap_called_a_lot_at_the_instant_of_its_fill_a_clock_running_backwards():
    """Age zero is an age: ``now == opened_at`` is not yet due (False), and only a
    ``now`` BEFORE the fill is unknowable (None). ``<=`` would make the fill cycle
    itself unevaluable."""
    assert cap_trigger(opened_at=T0, now=T0, minutes=30) is False


def test_a_giveback_fired_a_hair_above_a_threshold_that_float_rounding_put_below():
    """1 - 0.30 times a confirmed high of 1.30 is 0.9099999999999999 in binary, so a
    bid of exactly 0.91 -- 70.0% of the high to the cent -- is 'above' it. The
    inclusive comparison must absorb that residue, or a lot sitting exactly on the
    line is not sold (the same at 1.40 / 0.98)."""
    for high, bid in ((1.30, 0.91), (1.40, 0.98)):
        assert (1 - 0.30) * high < bid                     # the trap exists in binary
        state, _ = giveback_trigger(None, price_paid=1.0, now=T0, sellable=high,
                                    quote_age_s=5.0, giveback=0.30, rules=RULES)
        _, fired = giveback_trigger(state, price_paid=1.0, now=T0 + dt.timedelta(minutes=1),
                                    sellable=bid, quote_age_s=5.0, giveback=0.30, rules=RULES)
        assert fired is True, (high, bid)


def test_a_quote_exactly_as_old_as_the_freshness_limit_was_called_stale():
    """The trail's own gate is inclusive at both ends: age 0 s and age exactly
    ``trail_max_quote_age_s`` are fresh, the next hundredth is not."""
    later = T0 + dt.timedelta(minutes=1)
    base = ArmState(high=1.0, prev=(T0, 1.0), prev_age_s=5.0)
    limit = RULES.trail_max_quote_age_s
    for age in (0.0, limit):
        _, fired = giveback_trigger(base, price_paid=1.0, now=later, sellable=0.5,
                                    quote_age_s=age, giveback=0.30, rules=RULES)
        assert fired is True, age
    _, fired = giveback_trigger(base, price_paid=1.0, now=later, sellable=0.5,
                                quote_age_s=limit + 0.01, giveback=0.30, rules=RULES)
    assert fired is None


def test_a_stale_previous_reading_was_paired_with_a_fresh_one_to_raise_the_high():
    """The high moves only on two FRESH consecutive readings. Here the previous
    reading (1.10) is 31 s old and the current (1.20) is fresh: the confirmed high
    stays at 1.00. Judging the pair by the current age alone would raise it to 1.10."""
    base = ArmState(high=1.0, prev=(T0, 1.10), prev_age_s=31.0)
    state, fired = giveback_trigger(base, price_paid=1.0, now=T0 + dt.timedelta(minutes=1),
                                    sellable=1.20, quote_age_s=5.0, giveback=0.30, rules=RULES)
    assert fired is False and state.high == 1.0
    assert state.prev == (T0 + dt.timedelta(minutes=1), 1.20) and state.prev_age_s == 5.0


def test_an_unusable_underlying_print_was_used_as_a_lookback():
    """A zero, NaN or missing underlying now, or a zero print in the history, is
    unknown; a bad print nearest the target is skipped for a good one in tolerance."""
    now = T0 + dt.timedelta(minutes=10)
    good = (now - dt.timedelta(seconds=160), 100.0)
    for und in (0.0, float("nan"), float("inf"), None):
        assert underlying_change(now=now, underlying=und, history=[good], opened_at=T0) is None
    history = [(now - dt.timedelta(seconds=180), 0.0), (now - dt.timedelta(seconds=181), float("nan")),
               good]
    assert underlying_change(now=now, underlying=105.0, history=history, opened_at=T0) \
        == pytest.approx(5.0)


def test_a_momentum_lookback_took_the_first_print_it_found_not_the_nearest():
    """Three prints are offered, unsorted, all inside the tolerance of a 180 s
    look-back; the reading 2 s from the target is the one used. 'First in the list',
    'earliest' and 'latest' each give a different answer (105 - 104, 105 - 99)."""
    now = T0 + dt.timedelta(minutes=10)
    history = [(now - dt.timedelta(seconds=150), 104.0), (now - dt.timedelta(seconds=200), 99.0),
               (now - dt.timedelta(seconds=178), 102.0)]
    assert underlying_change(now=now, underlying=105.0, history=history, opened_at=T0) \
        == pytest.approx(3.0)


def test_a_momentum_window_that_began_at_the_fill_instant_was_ignored():
    """'At or after the fill': a print stamped exactly at the fill is the lot's own
    first reading, and the look-back that starts there is the lot's to use. Only one
    strictly before the fill is unknowable."""
    now = T0 + dt.timedelta(seconds=180)
    assert underlying_change(now=now, underlying=105.0, history=[(T0, 100.0)],
                             opened_at=T0) == pytest.approx(5.0)
    assert underlying_change(now=now, underlying=105.0,
                             history=[(T0 - dt.timedelta(microseconds=1), 100.0)],
                             opened_at=T0) is None


def _mom(sellable, *, high, spot=100.0, age=5.0, right="P"):
    now = T0 + dt.timedelta(minutes=10)
    hist = [(now - dt.timedelta(seconds=180), 100.0)]
    return momentum_trigger(ArmState(high=high), right=right, opened_at=T0, now=now,
                            sellable=sellable, quote_age_s=age, underlying=spot,
                            spot_history=hist, bid_giveback=0.25, rules=RULES)


def test_the_momentum_bid_leg_threshold_was_not_inclusive_at_three_quarters_of_the_high():
    """0.75 x the raw high fires, a cent above does not; the binary residue of
    0.75 x 1.2 (0.8999999999999999) must not leave a bid of 0.90 unsold. A flat
    underlying keeps the other leg out of it."""
    assert _mom(0.75, high=1.00)[1] is True
    assert _mom(0.76, high=1.00)[1] is False
    assert (1 - 0.25) * 1.2 < 0.90                      # the trap exists in binary
    assert _mom(0.90, high=1.20)[1] is True


def test_an_unreadable_bid_made_momentum_say_it_had_not_fired():
    """A stale bid with a flat underlying is unknown, not 'held': None. The spot leg
    alone can still fire."""
    assert _mom(0.5, high=1.0, age=31.0)[1] is None
    assert _mom(None, high=1.0)[1] is None
    assert _mom(0.5, high=1.0, age=31.0, spot=101.0)[1] is True


def test_a_step_dropped_the_bid_it_was_fired_on():
    """The firing observation's bid travels on the step (the engine's S0), and only
    a fired step carries one."""
    gb = ARMS["GB30C"]
    o1, o2 = path(T0 + dt.timedelta(minutes=1), [1.00, 0.69])
    s1 = evaluate_arm(gb, lot(), o1, None, process_started_at=STARTED, rules=RULES)
    s2 = evaluate_arm(gb, lot(), o2, s1.state, process_started_at=STARTED, rules=RULES)
    assert (s1.status, s1.bid_at_signal) == ("not_fired", None)
    assert (s2.status, s2.bid_at_signal) == ("fired", 0.69)
    bad = ArmObservation("webull", OCC, o2.at, None, None)
    assert evaluate_arm(gb, lot(), bad, s1.state, process_started_at=STARTED,
                        rules=RULES).bid_at_signal is None


def test_an_arm_graded_a_lot_against_another_venues_book():
    """Direct, not through ``evaluate_lots``: the same contract on the simulator's
    book is not a webull lot's evidence."""
    sim = ArmObservation("simulator", OCC, T0 + dt.timedelta(minutes=1), 1.0, 5.0)
    step = evaluate_arm(ARMS["HOLD30"], lot(venue="webull"), sim, None,
                        process_started_at=STARTED, rules=RULES)
    assert step.status == "unevaluable" and step.fired is None


def test_a_lot_of_another_contract_was_stepped_against_this_contracts_book():
    """``evaluate_lots`` skips it: no step, no state, rather than a recorded
    'unevaluable' that would be counted against a book the lot was never on."""
    elsewhere = lot(occ="TSLA261002P00340000")
    o = path(T0 + dt.timedelta(minutes=1), [1.0])[0]
    states, steps = evaluate_lots([ARMS["HOLD30"]], [elsewhere], o, {},
                                  process_started_at=STARTED, rules=RULES)
    assert steps == [] and states == {}


def test_a_multi_contract_lot_was_priced_as_one_contract_in_a_replay():
    """A lot of 3 contracts: both nets of the verdict scale by 3 and carry 3 round trips
    of fees."""
    three = ArmLot("webull", OCC, "P", T0, 1.00, 3)
    bids = [1.00] * 29 + [1.10, 0.90]
    out = replay_arm(ARMS["HOLD30"], three, path(T0 + dt.timedelta(minutes=1), bids),
                     flatten_at=None, process_started_at=STARTED, rules=RULES)
    assert out.status == "fired"
    assert out.verdict.net_at_signal == pytest.approx(3 * ((1.10 - 1.00) * 100 - 0.12))
    assert out.verdict.net_at_next == pytest.approx(3 * ((0.90 - 1.00) * 100 - 0.12))


def test_a_replay_lost_count_of_the_cycles_it_could_not_read():
    """An outcome carries the number of unreadable cycles the arm lived through,
    whether it fired or the path ended first."""
    gb = ARMS["GB30C"]
    fired = replay_arm(gb, lot(), path(T0 + dt.timedelta(minutes=1), [1.0, None, None, 0.69]),
                       flatten_at=None, process_started_at=STARTED, rules=RULES)
    assert fired.status == "fired" and fired.unevaluable_cycles == 2
    ended = replay_arm(gb, lot(), path(T0 + dt.timedelta(minutes=1), [1.0, None, 1.0]),
                       flatten_at=None, process_started_at=STARTED, rules=RULES)
    assert ended.status == "open" and ended.unevaluable_cycles == 1


def test_a_flatten_outcome_forgot_the_cycles_the_arm_could_not_read():
    """The session-end outcome is an outcome like the others: it carries the number of
    unreadable cycles lived through before the flatten took the lot (two here), and
    zero when the flatten was the very first observation."""
    gb = ARMS["GB30C"]
    obs = path(T0 + dt.timedelta(minutes=1), [1.0, None, None, 1.0])
    out = replay_arm(gb, lot(), obs, flatten_at=obs[3].at, process_started_at=STARTED,
                     rules=RULES)
    assert (out.status, out.index, out.unevaluable_cycles) == ("session_end", 3, 2)
    first = replay_arm(gb, lot(), obs, flatten_at=obs[0].at, process_started_at=STARTED,
                       rules=RULES)
    assert (first.status, first.index, first.unevaluable_cycles) == ("session_end", 0, 0)


class _NoOffset(dt.tzinfo):
    """A tzinfo that is present but answers no offset: ``tzinfo is not None`` and
    ``utcoffset() is None`` at once, which Python itself calls a naive datetime."""

    def utcoffset(self, d):
        return None

    def dst(self, d):
        return None

    def tzname(self, d):
        return "none"


def test_a_timezone_that_answered_no_offset_was_accepted_as_aware():
    """Aware means BOTH a tzinfo and an offset. A stamp whose tzinfo cannot say its
    offset is naive by Python's own definition and is as much a guess as no zone."""
    odd = dt.datetime(2026, 9, 28, 10, 0, tzinfo=_NoOffset())
    assert odd.tzinfo is not None and odd.utcoffset() is None
    with pytest.raises(ValueError):
        cap_trigger(opened_at=odd, now=odd, minutes=30)
    with pytest.raises(ValueError):
        underlying_change(now=odd, underlying=101.0, history=[], opened_at=odd)
    with pytest.raises(ValueError):
        underlying_change(now=T0, underlying=101.0, history=[(odd, 100.0)], opened_at=T0)
    with pytest.raises(ValueError):
        session_flatten_at(odd, RULES, [])


def test_a_momentum_lookback_tie_went_to_the_later_print_not_the_earlier():
    """Two prints exactly as far from the 180 s target (170 s and 190 s back): the
    EARLIER one is the look-back, whichever order they are offered in. The longer
    window is the one the 'about three minutes' claim can be checked against; picking
    the later would shorten it silently."""
    now = T0 + dt.timedelta(minutes=10)
    # the lower price is the earlier print in one case and the later in the other, so a
    # tie broken by price, by list order or by 'latest' each gives a wrong answer
    for early_px, late_px in ((100.0, 104.0), (104.0, 100.0)):
        early = (now - dt.timedelta(seconds=190), early_px)
        late = (now - dt.timedelta(seconds=170), late_px)
        for history in ([early, late], [late, early]):
            assert underlying_change(now=now, underlying=105.0, history=history, opened_at=T0) \
                == pytest.approx(105.0 - early_px), (early_px, late_px)


def test_an_arm_step_on_another_books_naive_clock_was_called_unevaluable_not_refused():
    """The clock is checked before the book is: an observation from another venue or
    contract is 'not this lot's evidence', but a naive stamp on it is still a guessed
    zone, and says so loudly rather than being filed as one more unevaluable cycle."""
    naive = dt.datetime(2026, 9, 28, 10, 1)
    for other in (ArmObservation("simulator", OCC, naive, 1.0, 5.0),
                  ArmObservation("webull", "TSLA261002P00340000", naive, 1.0, 5.0)):
        with pytest.raises(ValueError):
            evaluate_arm(ARMS["HOLD30"], lot(), other, None, process_started_at=STARTED,
                         rules=RULES)


def test_a_public_arm_record_was_mutable():
    """Every record this module hands around is frozen and slotted: a step returns a new
    state and nothing edits one in place, nor sprouts an attribute the next reader never
    sees."""
    records = [arms.ArmSpec, arms.ArmLot, arms.ArmObservation, arms.ArmKey, arms.ArmState,
               arms.ArmStep, arms.PricedVerdict, arms.ArmOutcome, arms.ArmReport]
    for cls in records:
        assert dataclasses.is_dataclass(cls)
        assert cls.__dataclass_params__.frozen, cls.__name__
        assert hasattr(cls, "__slots__"), cls.__name__
    state = ArmState(high=1.0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        state.high = 2.0  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        state.invented = 1  # type: ignore[attr-defined]


def test_a_priced_verdict_defaulted_to_the_wrong_quantity():
    """One contract unless said otherwise: the default quantity is 1, so a single-lot
    verdict carries one round trip of fees."""
    v = arms.price_verdict(lot_price=1.00, bid_at_signal=1.10, next_bid=0.90)
    assert v.net_at_signal == pytest.approx(10.00 - 0.12)
    assert v.net_at_next == pytest.approx(-10.00 - 0.12)
    assert v.bid_at_signal == 1.10 and v.would_exit_price == 0.90
    two = arms.price_verdict(lot_price=1.00, bid_at_signal=1.10, next_bid=None, qty=2)
    assert two.net_at_signal == pytest.approx(2 * (10.00 - 0.12))
    assert two.would_exit_price is None and two.net_at_next is None
