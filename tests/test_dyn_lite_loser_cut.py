"""STACK-1 commit 2 (DYN-LITE): the loser cut and the stop dial, at the ladder and in the config.

The operator, 13 Oct 2026, early morning: not to wait for 50 percent either way because it can be
dynamic, a stop of minus 20 or 25 percent, and "Do it intelligently." What the replay
(``docs/audit/research/wk-dynamic-exit-replay-2026-10-13.md``) allows is smaller: the only
component with a consistent sign is an EARLY CUT of a lot that never got into profit, and a
tighter stop only together with it. So this ships two dials and one exit reason, **all at the
values the ladder always had**: ``stop_fraction`` 0.50, ``loser_cut_enabled`` False.

Every test is named after the mistake it prevents, and was shown RED with the defect reinstated.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import itertools
import json
import logging
import re
import tempfile
from pathlib import Path

import pytest

from tbot.config import (
    DEFAULTS,
    ENV_RANGES,
    PROD_PINNED,
    load_config,
)
from tbot.market_calendar import ET
from tbot.risk.exits import (
    ExitReason,
    ExitRules,
    should_exit,
    trading_hours_between,
)
from tbot.storage.config_table import BOUNDS, validate_overlay

NOW = dt.datetime(2026, 10, 13, 11, 0, tzinfo=ET)          # a Tuesday, mid-session
EXPIRY = dt.date(2026, 10, 16)
PAID = 1.20

ON = ExitRules(loser_cut_enabled=True)                      # 10 trading minutes, reach $5


def decide(*, bid=1.10, peak=1.15, held_min=15.0, age=2.0, printed="bid", rules=ON, qty=1,
           paid=PAID, now=NOW, sellable="bid", theta=-0.05, opened_at=None):
    """One ``should_exit`` call on a quote that is fresh and printed unless a test says not."""
    s = bid if sellable == "bid" else sellable
    p = bid if printed == "bid" else printed
    mark = (bid + 0.02) if bid is not None else None
    return should_exit(
        now=now, entry_price=paid, mark=mark,
        opened_at=opened_at or (now - dt.timedelta(minutes=held_min)), expiry=EXPIRY,
        theta=theta, sellable=s, quote_age_s=age, printed_bid=p, peak_bid=peak,
        rules=rules, qty=qty)


# ---------------------------------------------------------------- what it sells
def test_a_loser_cut_fired_on_a_lot_under_its_price_that_never_got_into_profit():
    """The positive case, so every counter-case below can mean something."""
    got = decide()
    assert got.reason is ExitReason.LOSER_CUT, got
    assert "$1.10" in got.detail and "$1.20 paid" in got.detail, got.detail
    assert got.urgency == "normal"
    assert got.should_close


def test_a_loser_cut_sold_a_lot_that_had_been_up_five_dollars():
    """The mistake: reading 'never reached +$5' as 'is not at +$5 now'. A lot that printed
    paid + $5 anywhere since its fill is the lot the +$12 tier is waiting for. At or above the
    reach is protected -- in whole hundredths of a cent, so 1.00 - 0.95 is $5 and not
    $4.9999999."""
    for paid in (1.20, 0.95, 2.28, 0.51):
        reach = round(paid + 0.05, 2)
        under = round(paid + 0.04, 2)
        assert decide(paid=paid, bid=round(paid - 0.10, 2), peak=reach).reason is not (
            ExitReason.LOSER_CUT), paid
        assert decide(paid=paid, bid=round(paid - 0.10, 2), peak=round(reach + 0.40, 2)).reason \
            is not ExitReason.LOSER_CUT, paid
        assert decide(paid=paid, bid=round(paid - 0.10, 2), peak=under).reason is (
            ExitReason.LOSER_CUT), paid


def test_a_loser_cut_fired_off_a_stale_quote():
    """Exactly QUICK_PROFIT's preconditions, for the same reason (an OPTIONAL rung that sells
    early): a fresh quote, a readable printed bid, an established peak. Anything else is not a
    reading, and an unread bid is not 'under the price paid'. The stop is the backstop.

    A quote of unknown age counts as stale (``None``), and so does one a hair over the trail's
    freshness gate; a bid the book never printed (non-finite or non-positive) is withheld."""
    for age in (None, 30.01, 600.0, float("nan"), -1.0):
        assert decide(age=age).reason is not ExitReason.LOSER_CUT, age
    assert decide(age=30.0).reason is ExitReason.LOSER_CUT, "a quote at the gate is usable"
    assert decide(sellable=None).reason is not ExitReason.LOSER_CUT
    for printed in (float("nan"), 0.0, -0.5):
        assert decide(printed=printed).reason is not ExitReason.LOSER_CUT, printed
    # the order is struck at the LOWER of the corrected and the printed bid, so is the trigger
    assert decide(bid=1.10, sellable=1.30, printed=1.10).reason is ExitReason.LOSER_CUT
    assert decide(bid=1.10, sellable=1.10, printed=1.30).reason is ExitReason.LOSER_CUT
    # an unestablished peak is "unknown", never "never reached"
    for peak in (None, float("nan"), 0.0, -1.0):
        assert decide(peak=peak).reason is not ExitReason.LOSER_CUT, peak


def test_a_loser_cut_fired_before_its_minutes():
    """The mistake: a clock on wall time, or off by a cycle. Trading minutes from the lot's OWN
    fill: nine and a half is a hold, ten is the cut."""
    assert decide(held_min=9.5).reason is not ExitReason.LOSER_CUT
    assert decide(held_min=10.0).reason is ExitReason.LOSER_CUT, "on the minute is the minute"
    assert decide(held_min=25.0).reason is ExitReason.LOSER_CUT
    # and the number is the rule's: 5 minutes is enough for a 5-minute rule, not for a 10
    five = dataclasses.replace(ON, loser_cut_minutes=5.0)
    assert decide(rules=five, held_min=5.0).reason is ExitReason.LOSER_CUT
    assert decide(held_min=5.0).reason is not ExitReason.LOSER_CUT


def test_a_loser_cut_counted_the_night_as_trading_minutes():
    """Filled at 15:55 Monday, read at 09:34 Tuesday: nine trading minutes (five and four), and
    seventeen and a half hours on a wall clock. A wall clock cut it; the calendar does not."""
    monday_open = dt.datetime(2026, 10, 12, 15, 55, tzinfo=ET)
    early = dt.datetime(2026, 10, 13, 9, 34, tzinfo=ET)
    assert trading_hours_between(monday_open, early) * 60 == pytest.approx(9.0, abs=1e-6)
    got = decide(now=early, opened_at=monday_open)
    assert got.reason is not ExitReason.LOSER_CUT, got
    later = dt.datetime(2026, 10, 13, 9, 36, tzinfo=ET)
    assert decide(now=later, opened_at=monday_open).reason is ExitReason.LOSER_CUT


def test_a_loser_cut_sold_a_lot_above_its_price():
    """'Under the price paid' is strict: at the price is not under, above is not under, one cent
    under is. It never sells a winner and never a breakeven."""
    assert decide(bid=1.20).reason is not ExitReason.LOSER_CUT
    assert decide(bid=1.21).reason is not ExitReason.LOSER_CUT
    assert decide(bid=1.40, peak=1.40).reason is not ExitReason.LOSER_CUT
    assert decide(bid=1.19).reason is ExitReason.LOSER_CUT


def test_a_short_leg_was_loser_cut():
    """A short is a leg this bot never closes by selling; the function's own second gate."""
    assert decide(qty=-1).reason is not ExitReason.LOSER_CUT
    assert decide(qty=0).reason is not ExitReason.LOSER_CUT


def test_the_loser_cut_was_placed_above_the_stop_and_the_flatten():
    """Where it sits: after STOP, TRAIL, TREND, below SESSION_END and the DTE floor, above THETA
    and TIME. A lot the old ladder would stop is still a STOP, with its own detail; the session
    flatten is still the flatten; and a lot whose clock has run out and would have been TIME is
    now cut only because it is a loser."""
    stopped = decide(bid=0.55, peak=0.60)               # -54% on the bid
    assert stopped.reason is ExitReason.STOP, stopped
    flatten = decide(now=dt.datetime(2026, 10, 13, 15, 45, tzinfo=ET))
    assert flatten.reason is ExitReason.SESSION_END, flatten
    expiring = should_exit(
        now=dt.datetime(2026, 10, 13, 15, 35, tzinfo=ET), entry_price=PAID, mark=1.12,
        opened_at=NOW - dt.timedelta(minutes=60), expiry=dt.date(2026, 10, 13), theta=-0.05,
        sellable=1.10, quote_age_s=2.0, printed_bid=1.10, peak_bid=1.15, rules=ON)
    assert expiring.reason is ExitReason.EXPIRY, expiring
    # the clock would have sold it as TIME at two hours; it is a loser, so it is cut at ten
    # minutes instead -- and with the cut off the same lot is held until then.
    held = decide(held_min=80.0, rules=ExitRules(loser_cut_enabled=False, max_hold_hours=1.0))
    assert held.reason is ExitReason.TIME, held
    assert decide(held_min=80.0, rules=ExitRules(
        loser_cut_enabled=True, max_hold_hours=1.0)).reason is ExitReason.LOSER_CUT


# ------------------------------------------------------------ the switch is off
def _grid():
    """Every input the ladder reads, spread wide: marks from -60% to +80%, each kind of quote,
    each hold, the flatten window and the day of expiry."""
    paid = (0.95, 2.28)
    bid_move = (-0.60, -0.30, -0.12, -0.04, 0.0, 0.03, 0.12, 0.45, 0.80)
    ages = (None, 5.0)
    held = (1.0, 8.0, 10.0, 45.0, 75.0, 190.0)
    theta = (None, -0.4)
    trend = (None,)
    qty = (1, -1)
    when = (NOW, dt.datetime(2026, 10, 13, 15, 27, tzinfo=ET),
            dt.datetime(2026, 10, 13, 15, 45, tzinfo=ET))
    peaks = (None, -1.0, 0.5, 5.0)           # relative: absolute dollars filled in per input
    for p, mv, age, h, th, tr, q, w, pk in itertools.product(
            paid, bid_move, ages, held, theta, trend, qty, when, peaks):
        bid = round(p * (1.0 + mv), 2)
        if bid <= 0.0:
            continue
        yield dict(now=w, entry_price=p, mark=round(bid + 0.02, 2),
                   opened_at=w - dt.timedelta(minutes=h), expiry=EXPIRY, theta=th, sellable=bid,
                   quote_age_s=age, printed_bid=bid, trend=tr, qty=q), (
            None if pk is None else (round(max(bid, p) + pk / 100.0, 2) if pk > 0 else bid))


def test_loser_cut_off_changed_the_old_ladder():
    """Requirement Zero, proven on a grid of 10,368 inputs: with the switch OFF -- whatever its
    numbers say and whatever peak a caller supplies -- the ladder returns the SAME reason,
    detail and urgency as the ladder QUICK-PROFIT-2 shipped (a bare ``ExitRules`` with the
    tier on and the one-hour hold). And the control: the same grid with the switch ON does cut
    some of them, so an unreachable rule could not pass this by sitting still."""
    tip = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0, max_hold_hours=1.0,
                    expiry_close_before_end_min=30.0, cycle_seconds=60.0)
    off = dataclasses.replace(tip, loser_cut_enabled=False, loser_cut_minutes=3.0,
                              loser_cut_reach_dollars=20.0)
    on = dataclasses.replace(tip, loser_cut_enabled=True)
    n = cut = 0
    for inputs, peak in _grid():
        a = should_exit(**inputs, rules=tip)
        b = should_exit(**inputs, rules=off, peak_bid=peak)
        assert (b.reason, b.detail, b.urgency) == (a.reason, a.detail, a.urgency), (inputs, peak)
        c = should_exit(**inputs, rules=on, peak_bid=peak)
        if c.reason is ExitReason.LOSER_CUT:
            cut += 1
            assert a.reason in (ExitReason.THETA, ExitReason.TIME, ExitReason.HOLD), (
                "the cut converted a decision that was not THETA, TIME or a hold", inputs, a)
        else:
            assert (c.reason, c.detail) == (a.reason, a.detail), (inputs, peak, a, c)
        n += 1
    assert n > 3000, n
    assert cut > 50, f"the switch ON cut only {cut} of {n}: the grid cannot tell the difference"


def test_a_bare_exit_rules_carried_the_loser_cut():
    """The dataclass defaults are the old ladder: every test, replay and lab book that builds a
    bare ``ExitRules`` is unaffected by the cut existing."""
    r = ExitRules()
    assert r.loser_cut_enabled is False
    assert (r.loser_cut_minutes, r.loser_cut_reach_dollars) == (10.0, 5.0)
    assert r.stop_fraction == 0.50
    # CHANGED 13 Oct 2026 (PROFIT-TURN, the operator's stop of minus 20 or 25 percent): the PAPER
    # configuration's stop default is now 0.25; the cut stays OFF (the lead's decision after the
    # replay of the live code: -$22 / -$18). The dataclass defaults above are untouched, which is
    # what keeps every bare ``ExitRules()`` the old ladder. Prod is pinned back to 0.50 / off
    # (``test_a_prod_host_ran_the_loser_cut`` and tests/test_profit_turn.py).
    assert (DEFAULTS["loser_cut_enabled"], DEFAULTS["loser_cut_minutes"],
            DEFAULTS["loser_cut_reach_dollars"], DEFAULTS["stop_fraction"]) == (
        False, 10.0, 5.0, 0.25)


# -------------------------------------------------------------- the stop dial
def _boot_rules(rows=None, env=None):
    from tbot import app as app_mod

    data = Path(tempfile.mkdtemp())
    if rows is not None:
        (data / "config_cache.json").write_text(json.dumps(rows))
    app = app_mod.build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true", **(env or {})})
    try:
        return app.engine.exit_rules, app.dashboard.exit_rules, dict(app.config)
    finally:
        app.close()


def test_the_stop_fraction_row_was_ignored_by_the_ladder():
    """The mistake: a key in the table that the engine's ``ExitRules`` was never built from.
    A row of 0.30 must be what the ladder stops at -- and what the Positions page prints, which
    reads the same object."""
    rules, published, config = _boot_rules(rows={"stop_fraction": 0.30})
    assert config["stop_fraction"] == 0.30
    assert rules.stop_fraction == 0.30
    assert published is rules, "the page reads rules the engine is not deciding on"
    # through the real rule: -35% on the bid is a stop under 0.30 and a hold under the default
    probe = dict(now=NOW, entry_price=1.00, mark=0.66, opened_at=NOW - dt.timedelta(minutes=20),
                 expiry=EXPIRY, theta=-0.05, sellable=0.65, quote_age_s=2.0, printed_bid=0.65)
    hit = should_exit(**probe, rules=rules)
    assert hit.reason is ExitReason.STOP and "-30% stop" in hit.detail, hit
    # the paper default is 0.25 since 13 Oct 2026 (PROFIT-TURN): the same -35% is a stop there too,
    # named for ITS number; and a row of 0.50 -- the documented way back -- holds the lot.
    default_rules, _, default_config = _boot_rules()
    assert default_config["stop_fraction"] == 0.25 and default_rules.stop_fraction == 0.25
    got = should_exit(**probe, rules=default_rules)
    assert got.reason is ExitReason.STOP and "-25% stop" in got.detail, got
    back, _, back_config = _boot_rules(rows={"stop_fraction": 0.50})
    assert back_config["stop_fraction"] == 0.50 and back.stop_fraction == 0.50
    assert should_exit(**probe, rules=back).reason is not ExitReason.STOP


def test_the_standing_sell_priced_its_stop_at_the_ladders_old_fifty_percent():
    """Every reader of the stop takes it from the one object. The venue-resident standing sell is
    priced ``-stop_fraction`` below the reference (``Engine._protective_prices``); built from a
    row of 0.25 it must rest at 75% of what was paid, not at the declared 50%, or the venue and
    the in-process rule are two policies."""
    from tbot.risk.portfolio import Portfolio  # noqa: F401 -- the book comes from the helper
    from tests.test_exits_and_marks import _book, _engine, _snap
    from tests.test_risk_rules import quote

    rules, _, _ = _boot_rules(rows={"stop_fraction": 0.25})
    assert rules.stop_fraction == 0.25
    occ = "TSLA261016C00380000"
    q = quote(occ_symbol=occ, expiry=EXPIRY, bid=1.18, ask=1.20, delta=0.30, theta=-0.05)
    pf = _book(occ, price=1.00, at=NOW - dt.timedelta(minutes=30))
    eng = _engine(pf, _snap([q], NOW), exit_rules=rules)
    stop, _limit = eng._protective_prices(pf.positions[occ], None, q)
    assert stop == pytest.approx(0.75, abs=1e-9), stop
    default = _engine(pf, _snap([q], NOW), exit_rules=ExitRules())
    assert default._protective_prices(pf.positions[occ], None, q)[0] == pytest.approx(0.50)


def _boot_records(rows=None, env=None):
    """The records the ``tbot`` logger emitted while ``app.build`` booted over ``rows``."""
    from tbot import app as app_mod

    data = Path(tempfile.mkdtemp())
    if rows is not None:
        (data / "config_cache.json").write_text(json.dumps(rows))
    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    cap = _Capture(level=logging.DEBUG)
    logger = logging.getLogger("tbot")
    logger.addHandler(cap)
    old = logger.level
    logger.setLevel(logging.DEBUG)
    app = None
    try:
        app = app_mod.build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true", **(env or {})})
    finally:
        logger.removeHandler(cap)
        logger.setLevel(old)
        if app is not None:
            app.close()
    return records


def test_a_tighter_stop_was_set_without_the_loser_cut_and_boot_said_nothing():
    """The replay found no robust tighter stop WITHOUT the early cut (-$171 / -$104 against no
    stop on two sets of real lots). Nothing in code pairs the two, so the boot says it, in
    words, where the operator will read it: WARNING, naming the numbers and the way out. With the
    cut on, or the stop at 0.50, there is no warning -- and a line that always says what the dials
    are and where they came from."""
    # PROFIT-TURN (13 Oct 2026): the paper defaults ARE the loud pair now -- stop 0.25 with the cut
    # OFF (the lead's decision after the replay of the live code) -- so the default boot says so,
    # in words, and the quiet boots are the cut turned on and the stop put back.
    default = _boot_records()
    warned = [r.getMessage() for r in default if r.levelno == logging.WARNING
              and "the loser cut is OFF" in r.getMessage()]
    assert len(warned) == 1, [r.getMessage() for r in default if "stop" in r.getMessage()]
    assert "-$171 / -$104" in warned[0] and "TBOT_LOSER_CUT_ENABLED" in warned[0]
    assert "-$22 / -$18" in warned[0] and "decision, not a finding" in warned[0]
    info = [r.getMessage() for r in default if r.getMessage().startswith("exit dials:")]
    assert len(info) == 1 and "stop_fraction=0.25 [default]" in info[0], info
    assert "loser cut OFF" in info[0]
    # and the ladder line says WHY it is off and that one row turns it on
    ladder = next(r.getMessage() for r in default
                  if r.getMessage().startswith("exit ladder (PROFIT-TURN): give-back"))
    assert "loser cut OFF [default]" in ladder and "shipped OFF on 13 Oct 2026" in ladder, ladder
    assert "-$22 / -$18" in ladder and "TBOT_LOSER_CUT_ENABLED=true" in ladder, ladder

    paired = _boot_records(rows={"stop_fraction": 0.20}, env={"TBOT_LOSER_CUT_ENABLED": "true"})
    assert not [r for r in paired if r.levelno >= logging.WARNING
                and "the loser cut is OFF" in r.getMessage()]
    line = next(r.getMessage() for r in paired if r.getMessage().startswith("exit dials:"))
    assert "loser cut ON" in line and "stop_fraction=0.2 [settings row" in line
    on = next(r.getMessage() for r in paired
              if r.getMessage().startswith("exit ladder (PROFIT-TURN): give-back"))
    assert "loser cut ON" in on and "shipped OFF" not in on, on

    back = _boot_records(rows={"stop_fraction": 0.50})
    assert not [r for r in back if r.levelno >= logging.WARNING
                and "the loser cut is OFF" in r.getMessage()]


@pytest.mark.parametrize("value", [0.0, 0.05, 0.09, 0.51, 0.8, 1.0, -0.2, float("nan")])
def test_a_stop_fraction_outside_the_bounds_was_accepted(value, caplog):
    """The settings row door AND the environment door, one range. 0.10 to 0.50: 0.50 is the
    ladder's own stop and must stay inside (the way back), and nothing above it is a tighter
    stop. A stop of 0 or a negative would sell at once; 0.8 would not be a stop."""
    accepted, complaints = validate_overlay({"stop_fraction": value}, DEFAULTS)
    assert "stop_fraction" not in accepted, value
    assert any("stop_fraction" in c for c in complaints), complaints
    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config(env={"TBOT_STOP_FRACTION": repr(value)})
    assert cfg["stop_fraction"] == DEFAULTS["stop_fraction"], f"TBOT_STOP_FRACTION={value} obeyed"


@pytest.mark.parametrize("value", [0.10, 0.20, 0.25, 0.35, 0.50])
def test_a_stop_fraction_inside_the_bounds_was_refused(value):
    accepted, complaints = validate_overlay({"stop_fraction": value}, DEFAULTS)
    assert accepted == {"stop_fraction": value} and not complaints, complaints
    assert load_config(env={"TBOT_STOP_FRACTION": str(value)})["stop_fraction"] == value


@pytest.mark.parametrize("key, bad, good", [
    ("loser_cut_minutes", (0.0, 2.9, 60.1, 1000.0, float("nan")), (3.0, 10.0, 60.0)),
    ("loser_cut_reach_dollars", (0.0, 0.99, 20.1, 500.0, float("nan")), (1.0, 5.0, 20.0)),
])
def test_a_loser_cut_number_outside_the_bounds_was_accepted(key, bad, good, caplog):
    for value in bad:
        accepted, _ = validate_overlay({key: value}, DEFAULTS)
        assert key not in accepted, (key, value)
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            cfg = load_config(env={f"TBOT_{key.upper()}": repr(value)})
        assert cfg[key] == DEFAULTS[key], (key, value)
    for value in good:
        accepted, complaints = validate_overlay({key: value}, DEFAULTS)
        assert accepted == {key: value} and not complaints, (key, value, complaints)
        assert load_config(env={f"TBOT_{key.upper()}": str(value)})[key] == value


def test_every_dyn_lite_key_had_one_bound_for_both_doors():
    """One declaration, two doors: a drift between them is how a value is legal by one road and
    refused by the other. The loser cut's switch is a boolean and has no range."""
    for key in ("stop_fraction", "loser_cut_minutes", "loser_cut_reach_dollars"):
        assert key in BOUNDS and key in ENV_RANGES, key
        assert BOUNDS[key] == ENV_RANGES[key], key
        low, high = BOUNDS[key]
        assert low <= DEFAULTS[key] <= high, (key, DEFAULTS[key])
    assert BOUNDS["stop_fraction"] == (0.10, 0.50)
    assert "loser_cut_enabled" not in BOUNDS


def test_a_prod_host_ran_the_loser_cut():
    """The same shape as the quick-profit override's F7: a shared, durable settings row (or a
    ``TBOT_`` line) must not put an unproven early exit on real money. A prod profile, or any
    real-money venue's credentials, runs it OFF whatever either says. The stop dial needs no
    pin -- a tighter stop only sells sooner, and its range stops at the ladder's own 0.50."""
    assert PROD_PINNED["loser_cut_enabled"] is False
    cfg = load_config(env={"TBOT_PROFILE": "prod", "TBOT_LOSER_CUT_ENABLED": "true"})
    assert cfg["profile"] == "prod" and cfg["loser_cut_enabled"] is False
    venue = load_config(env={"HOOD_USERNAME": "set", "TBOT_LOSER_CUT_ENABLED": "true"})
    assert venue["profile"] == "prod" and venue["loser_cut_enabled"] is False
    from tbot.storage.config_sync import apply_overlay

    prod = load_config(env={"TBOT_PROFILE": "prod"})
    merged = apply_overlay(prod, {"loser_cut_enabled": True}, env={"TBOT_PROFILE": "prod"})
    assert merged["loser_cut_enabled"] is False
    # paper obeys it
    assert load_config(env={"TBOT_LOSER_CUT_ENABLED": "true"})["loser_cut_enabled"] is True
    # CHANGED 13 Oct 2026 (PROFIT-TURN): this said "prod keeps a tighter stop it was asked for: a
    # pin is not needed". The paper default is 0.25 now, so prod needs the pin to keep today's
    # behaviour: it runs 0.50 whatever a row or a line says (tests/test_profit_turn.py has the
    # one-test-per-door cases).
    assert load_config(env={"TBOT_PROFILE": "prod", "TBOT_STOP_FRACTION": "0.2"}
                       )["stop_fraction"] == 0.50
    assert load_config(env={"TBOT_PROFILE": "prod"})["stop_fraction"] == 0.50


# ---------------------------------------------------------------- the page
def test_the_loser_cut_reason_had_no_label_on_the_page():
    """Every place a reason is listed: the engine's ``ExitReason`` and the page's one label map.
    A code with no entry is shown as written, which is how ``quick_profit`` would have shipped
    bare. And the stop's words must not state a fixed -50%: with a dial it is a lie at 0.30."""
    html = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static"
            / "index.html").read_text()
    block = re.search(r"const EXIT_REASON_LABELS=\{(.*?)\};", html, re.S).group(1)
    labels = dict(re.findall(r'(\w+):"([^"]*)"', block))
    for reason in ExitReason:
        assert reason.value in labels, f"{reason.value!r} has no words on the page"
    assert labels["loser_cut"] and "loser" in labels["loser_cut"].lower()
    assert "-50%" not in labels["stop"] and "50%" not in labels["stop"], labels["stop"]
