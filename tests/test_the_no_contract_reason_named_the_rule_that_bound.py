"""The drive fired on a valid signal all morning, bought nothing, and the sentence it filed
named four rules and omitted the fifth that bound.

Tue 13 Oct 2026, 09:31-10:14 ET. The drive read +0.30% to +0.60% on every cycle and the real
``select_contract`` returned ``None`` on all 44 recorded books, for calls and for puts. The
refusal the dashboard filed as NO_CANDIDATE said "no contract in the nearest expiries is inside
the lab budget, the delta band, the liquidity gate and a tenor the surface does not call rich".
The rule that bound -- the decay ceiling, 65% of premium a day -- was in none of those words:
``TSLA261014C00380000`` ($125, delta 0.237, spread 2.4%, OI 3,618, a FAIR expiry) violates every
named rule not at all and was refused by the unnamed one. The operator reading "no contract
passes" could not tell WHICH rule was binding, or by how much.

What is held here, each test named after the mistake it prevents. Its companions are
``test_the_drive_funnel_counted_what_the_selection_ranked.py`` (the funnel is the selection's
own arithmetic) and ``test_the_drive_selection_was_unchanged_by_the_funnel.py`` (no pick moved).

* ``test_the_no_contract_reason_omitted_the_rule_that_bound`` -- the sentence names the first
  stage at which the survivors reached zero, in the order the selection applies them, and the
  rule(s) whose removal alone would have left a candidate, with the figures.
* ``test_the_binding_stage_was_not_named_first_under_the_400_character_clip`` -- the ledger
  keeps ``_REFUSAL_DETAIL_CHARS`` characters (400 until S-C3, 1,000 after); the rule that bound
  comes first, so a clip takes counts and not it.
* ``test_the_no_contract_reason_reached_the_ledger_the_panel_and_the_chip`` -- writer, ledger
  and both readers, through the real proposer.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import re

import pytest
from fastapi.testclient import TestClient

import tbot.app as app_module
from tbot.app import _make_proposer, _no_contract_reason, build
from tbot.data.bars import Bar, BarSeries
from tbot.engine import CycleResult
from tbot.market_calendar import ET, session_for
from tbot.ops.health import Level
from tbot.shadow_learning.compute.opening_drive import STRATEGY as OPENING_DRIVE
from tbot.shadow_learning.compute.opening_drive import (
    DriveFunnel,
    DriveReading,
    drive_funnel,
    select_contract,
)
from tbot.web.api import create_app
from tests._recorded_drive_chains import BASE, VARIANTS, recorded_chains, vols_for
from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.legacy_friday import LEGACY_FRIDAY

LIVE_CAP = 137.95
"""The drive's budget on 13 Oct 2026: 40% of the $344.88 trading base."""


# ================================================== the sentence names the rule that bound

def _live_shaped():
    """The 13 Oct book shape on twelve real chains: the front expiry FAIR, every later one
    RICH, a $137.95 cap. On most of them nothing is selected."""
    for rec in recorded_chains():
        if not rec.name.startswith("webull-"):
            continue
        for right in ("C", "P"):
            yield rec, right, vols_for(rec, "front_fair")


def _line(rec, right, funnel, *, budget=LIVE_CAP, config=None):
    return _no_contract_reason(
        rec.reading(right), rec.snapshot, priced=[], offer=lambda q: None,
        budget=budget, config=config or dict(BASE), funnel=funnel)


def test_the_no_contract_reason_omitted_the_rule_that_bound():
    """The 13 Oct shape: nothing is selected, and the sentence must name what bound.

    Twelve recorded chains x calls and puts, the front expiry FAIR and the rest RICH, the live
    cap. The first stage at which the survivors reach zero is the lab budget (the two or three
    contracts the skips leave cost $285-$600), and the rules whose removal ALONE would leave a
    candidate are the rich-expiry skip and the decay ceiling. The old sentence named neither;
    it named the delta band and the liquidity gate, which still had survivors.

    The claim "lifting only one rule leaves candidates" is held against the selection itself:
    with exactly that rule lifted by its own configuration, ``select_contract`` returns a
    contract if and only if the sentence names the rule. Mutation: have ``_no_contract_reason``
    ignore the funnel (the generic sentence is returned again) and this fails on the first book.
    """
    # each rule lifted ALONE, by its own configuration: (config, vols, budget)
    lifts = {
        "decay ceiling": lambda cfg, vols: ({**cfg, "theta_budget": 1000.0}, vols, LIVE_CAP),
        "rich-expiry skip": lambda cfg, vols: (cfg, None, LIVE_CAP),
        "lab budget": lambda cfg, vols: (
            {**cfg, "capital": 1e9, "max_cost_per_contract": 1e9}, vols, 1e9),
        "delta limits": lambda cfg, vols: (
            {**cfg, "single_leg_delta_min": 0.0, "single_leg_delta_max": 1.0}, vols,
            LIVE_CAP),
        "cost gate": lambda cfg, vols: (
            {k: v for k, v in cfg.items() if k != "target_friction_multiple"}, vols,
            LIVE_CAP),
    }
    seen_rules: set[str] = set()
    n = picked = 0
    for rec, right, vols in _live_shaped():
        reading = rec.reading(right)
        kw = dict(asof=rec.asof, vols=vols, budget=LIVE_CAP)
        funnel = drive_funnel(rec.snapshot, reading, config=dict(BASE), **kw)
        if select_contract(rec.snapshot, reading, config=dict(BASE), **kw) is not None:
            # the 28 Sep-1 Oct books are not all the 13 Oct shape: a 2-DTE put decays
            # slower than the ceiling, and there the funnel must say it has candidates
            assert funnel is not None and funnel.survivors and funnel.first_zero is None
            picked += 1
            continue
        assert funnel is not None and funnel.first_zero is not None
        line = _line(rec, right, funnel)
        n += 1

        # the first stage at which the survivors reached zero is named, and named first
        zero_label = {"budget": "the lab budget", "cost": "the cost gate",
                      "liquidity": "the liquidity gate", "delta": "the delta band",
                      "decay": "the decay ceiling", "rich": "the rich-expiry skip",
                      "offered": "the lab budget", "open": "the quote-after-open check",
                      "window": "DTE", "side": "standard"}[funnel.first_zero]
        assert zero_label in line, (rec.name, right, funnel.first_zero, line)
        assert line.split(", and ", 1)[1].startswith("no contract: 0 left after"), line
        assert line.index(zero_label) < line.index("left:"), line

        # the words are spent only on a stage that emptied the funnel
        for stage, words in (("delta", "delta band"), ("liquidity", "liquidity")):
            st = next(x for x in funnel.stages if x.stage == stage)
            if funnel.first_zero != stage and st.left > 0:
                assert words not in line, (rec.name, right, stage, line)
        assert "nearest expiries" not in line, line

        # every rule the sentence says would leave a candidate does, and every rule that
        # would does appear (to the three the sentence has room for)
        named = {name for name, _, _ in funnel.alone_items}
        for rule, lift in lifts.items():
            cfg, lifted_vols, lifted_budget = lift(dict(BASE), vols)
            lifted = select_contract(rec.snapshot, reading, asof=rec.asof, config=cfg,
                                     vols=lifted_vols, budget=lifted_budget)
            assert (lifted is not None) == (rule in named), (
                rec.name, right, rule, sorted(named), lifted and lifted.occ_symbol)
            if lifted is not None:
                seen_rules.add(rule)
                top3 = [name for name, _, _ in funnel.alone_items[:3]]
                if rule in top3:
                    assert rule in line, (rule, line)
    assert n + picked == 24
    assert n >= 12, f"only {n} of 24 recorded books are the live no-contract shape"
    assert {"decay ceiling", "rich-expiry skip"} <= seen_rules, seen_rules


def test_a_refusal_with_no_funnel_kept_the_sentence_it_always_had():
    """Counter-case: no funnel, and the sentence is what it always was. A funnel that could
    not be built must not turn into a different mistake."""
    rec, right, _ = next(iter(_live_shaped()))
    line = _line(rec, right, None)
    assert "no contract in the nearest expiries" in line
    assert "left:" not in line and "0 left after" not in line


def test_a_decay_ceiling_that_alone_emptied_the_funnel_was_named_first():
    """The counter-example's own shape: every contract fails the decay ceiling and the stage
    that took the survivors to zero IS the decay ceiling. It leads the cause, with the
    figure, and the delta band and the liquidity gate -- which are not reached -- do not
    appear."""
    rec = recorded_chains()[1]
    cfg = {**BASE, "theta_budget": 1e-9}
    funnel = drive_funnel(rec.snapshot, rec.reading("P"), asof=rec.asof, config=cfg,
                          budget=LIVE_CAP)
    assert funnel.first_zero == "decay"
    line = _line(rec, "P", funnel, config=cfg)
    cause = line.split(", and ", 1)[1]
    assert cause.startswith("no contract: 0 left after the decay ceiling ("), cause
    assert re.search(r"slowest \d+%/day vs 0%\)", cause), cause
    assert "delta band" not in line and "liquidity" not in line, line


@pytest.mark.parametrize("variant, label, stage", [
    ("tight-liquidity", "the liquidity gate", "liquidity"),
    ("all-rich", "the rich-expiry skip", "rich"),
    ("stale-rows", "the quote-after-open check", "open"),
    ("tight-cost", "the cost gate", "cost"),
])
def test_each_binding_stage_is_named_with_its_own_words(variant, label, stage):
    """The stage that emptied the funnel is named in the words the operator knows it by."""
    v = VARIANTS[variant]
    n = 0
    for rec0 in recorded_chains()[1:5]:
        rec, vols = v.apply(rec0, "P")
        cfg = {**BASE, **v.config}
        funnel = drive_funnel(rec.snapshot, rec.reading("P"), asof=rec.asof, config=cfg,
                              vols=vols, budget=LIVE_CAP)
        if funnel.first_zero != stage:
            continue
        n += 1
        line = _line(rec, "P", funnel, config=cfg)
        assert f"0 left after {label}" in line, line
    assert n >= 1, f"{variant} never made {stage} the binding stage on a real chain"


# ================================================================ the 400 character clip

def test_the_binding_stage_was_not_named_first_under_the_400_character_clip(tmp_path):
    """The ledger keeps ``_REFUSAL_DETAIL_CHARS`` characters of a refusal (400 until S-C3; ``err[:N]``). The cause leads with the
    stage that bound, then what lifting one rule alone would leave, then the counts, and the
    whole is built to fit what is left after the drive's own head -- so nothing is clipped on
    the live head, and the binding stage survives a head that is twice as long.

    Through the real recorder: the sentence is written by ``_record_refusals`` and read back
    from the ledger. Mutations: put the counts before the cause (the position assertion fails),
    or stop fitting the sentence to the room (the stored row no longer equals the line).
    """
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        rec = recorded_chains()[1]
        cfg = {**BASE, "theta_budget": 1e-9}          # decay empties the funnel
        funnel = drive_funnel(rec.snapshot, rec.reading("P"), asof=rec.asof, config=cfg,
                              budget=LIVE_CAP)
        for why_len in (0, 120, 190):
            why = ("a long reason the drive fired " * 10)[:why_len] or "fired"
            reading = DriveReading(at=rec.at, fires=True, in_window=True,
                                   direction="down", move=-0.0042, session_open=400.0,
                                   last=398.3, why=why)
            line = _no_contract_reason(
                reading, rec.snapshot, priced=[], offer=lambda q: None,
                budget=LIVE_CAP, config=cfg, funnel=funnel)
            cause = line.split(", and ", 1)[1]
            assert len(line) <= app_module._REFUSAL_DETAIL_CHARS, (why_len, len(line))
            assert "the decay ceiling" in cause
            assert cause.index("the decay ceiling") < cause.index("left:"), cause

            result = CycleResult(at=rec.at, level=Level.L4_FULL, market_open=True,
                                 errors=[line])
            app._record_refusals(rec.at, result)
            body = TestClient(create_app(app.dashboard)).get("/api/refusals").json()
            stored = [r["detail"] for r in body["recent"]
                      if r["rule_code"] == "NO_CANDIDATE" and r["detail"].startswith(
                          reading.describe())]
            assert stored and stored[0] == line, (why_len, stored, line)
    finally:
        app.close()


def test_a_sentence_longer_than_the_ledger_keeps_still_led_with_the_binding_stage():
    """A caller's own lead is never cut by the funnel, and the funnel's additions are dropped
    before it: with no room at all the sentence is the lead alone."""
    rec = recorded_chains()[1]
    cfg = {**BASE, "theta_budget": 1e-9}
    funnel = drive_funnel(rec.snapshot, rec.reading("P"), asof=rec.asof, config=cfg,
                          budget=LIVE_CAP)
    lead = funnel.lead()
    assert funnel.compose(lead, 10_000).startswith(lead)
    assert funnel.compose(lead, len(lead)) == lead
    assert funnel.compose("x" * 500, 100) == "x" * 500
    rooms = list(range(len(lead), 420, 5))
    sizes = [len(funnel.compose(lead, room)) for room in rooms]
    assert sizes == sorted(sizes), "a roomier ledger gave a shorter sentence"
    assert all(size <= room for size, room in zip(sizes, rooms, strict=True))


# ======================================================== writer -> ledger -> page reader

AT = dt.datetime(2026, 9, 3, 9, 31, 49, tzinfo=ET)
FRESH = AT + dt.timedelta(minutes=15)


@pytest.fixture()
def app(tmp_path):
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    # The half-share geometry the recorded Cboe chain's refusals were measured on (a $125
    # budget on the $1,000 float); the cost gate is the SHIPPED one (multiple 4, $12 tier).
    a.config["opening_drive_budget_share"] = 0.5
    # And at the two-hour entry decay horizon the recorded Cboe chain's refusals were measured
    # under (43f05cf; the shipped one is the ladder's one hour since 13 Oct 2026, a 130%
    # ceiling, which lets the capture's faster contracts through the decay stage and moves the
    # stage that binds). tests/legacy_entry_horizon.py.
    a.config.update(LEGACY_ENTRY_HORIZON)
    # And at the $250 cap and the 45-day window these refusals were measured under (FRIDAY-MODE,
    # 19 Oct 2026, moved them on paper; tests/legacy_friday.py).
    a.config.update(LEGACY_FRIDAY)
    yield a
    a.close()


def _cycle(app, snapshot, *, ingest=FRESH):
    """The real proposer on a +0.50% open; the drive intents and the cycle's result."""
    session = session_for(AT.date())
    app.dashboard.intraday = BarSeries("TSLA", "5m", [
        Bar(ts=session.open, open=400.0, high=402.0, low=400.0, close=402.0,
            volume=500_000)])
    app.dashboard.regime = None
    snap = dataclasses.replace(snapshot, ingest_ts=ingest.astimezone(dt.UTC))
    propose = _make_proposer(app.config, app.dashboard, app.dashboard.opening_drive_log)
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True)
    intents = [i for i in propose(snap, [], result)
               if (i.meta or {}).get("strategy") == OPENING_DRIVE]
    return intents, result


def _drive_lines(result):
    return [e for e in result.errors if e.startswith("opening drive")]


def test_the_drive_trades_when_nothing_binds(app, snapshot):
    """Guard against a vacuous file: at the shipped geometry the fixture drive buys."""
    intents, result = _cycle(app, snapshot)
    assert len(intents) == 1, result.errors
    assert _drive_lines(result) == []
    assert "no contract" not in app.dashboard.opening_drive.why


@pytest.mark.parametrize("setup, stage, words", [
    (lambda c: c.update(theta_budget=1e-9), "decay", "0 left after the decay ceiling"),
    (lambda c: c.update(single_leg_delta_min=0.99), "delta", "0 left after the delta band"),
    (lambda c: c.update(min_open_interest=10 ** 9), "liquidity",
     "0 left after the liquidity gate"),
])
def test_the_no_contract_reason_reached_the_ledger_the_panel_and_the_chip(
        app, snapshot, monkeypatch, setup, stage, words):
    """Writer, ledger, reader -- the whole trace, through the real proposer.

    The writer is ``_opening_drive_intents`` (every cycle the drive fires and the selection
    returns nothing); the durable record is ``Application._record_refusals`` writing the
    ``rejection`` row; the readers are ``/api/refusals`` (the panel's "most recent detail")
    and ``/api/opening_drive`` ``why`` (the drive chip's tooltip). After a restart the ledger
    row stands and the chip is rebuilt on the next cycle: the reading is not stored.
    """
    built: list[DriveFunnel] = []
    real = app_module.drive_funnel

    def spy(*a, **k):
        out = real(*a, **k)
        built.append(out)
        return out
    monkeypatch.setattr(app_module, "drive_funnel", spy)
    setup(app.config)

    intents, result = _cycle(app, snapshot)

    assert intents == []
    (line,) = _drive_lines(result)
    assert len(built) == 1 and built[0].first_zero == stage, built
    assert words in line, line
    assert line.index(words) < line.index("left:"), line
    assert "nearest expiries" not in line, line
    assert len(line) <= 400, len(line)
    # the words are spent on the stage that bound and on no stage that still had survivors
    for other, phrase in (("delta", "delta band"), ("liquidity", "liquidity")):
        if other != stage:
            assert phrase not in line, line

    # the durable record, and the panel that reads it
    app._record_refusals(AT, result)
    client = TestClient(create_app(app.dashboard))
    recent = client.get("/api/refusals").json()["recent"]
    stored = [r for r in recent if r["rule_code"] == "NO_CANDIDATE"
              and r["detail"].startswith("opening drive")]
    assert [r["detail"] for r in stored] == [line]

    # the chip: why it bought nothing FIRST (DRIVE-NEXT-BEST round 2: the chip is clipped at the
    # ledger's 400 and the reading sentence is long on a fire the chart gate read, so a
    # reading-first chip lost the cause), then the drive's own reason it fired
    drive = client.get("/api/opening_drive").json()
    reading = app.dashboard.opening_drive
    assert drive["why"] == reading.why
    assert drive["why"].startswith("no contract: " + words), drive["why"]
    assert "+0.50% from the 400.00 open clears" in drive["why"], drive["why"]
    assert len(drive["why"]) <= 400, drive["why"]
    assert drive["fires"] is True and drive["direction"] == "up"


def test_the_chip_served_why_the_drive_fired_and_nothing_of_why_it_bought_nothing(
        app, snapshot):
    """The reader half on its own: the page's chip tooltip is ``esc(d.why)`` of
    ``/api/opening_drive``, and until now that was only the clock's reason."""
    from pathlib import Path

    page = (Path(app_module.__file__).parent / "web" / "static" / "index.html").read_text()
    assert 'el.title=esc(d.why||"")+age+win' in page, "the chip no longer reads `why`"
    app.config.update(theta_budget=1e-9)
    _cycle(app, snapshot)
    assert "0 left after the decay ceiling" in app.dashboard.opening_drive.why


def test_the_cost_gate_and_the_budget_sentences_agree_with_the_funnel(
        app, snapshot, monkeypatch):
    """The two sentences that already named their stage (a contract that cleared the budget
    and was refused by the cost gate; one whose offered limit is over it) are closed with the
    funnel's counts, and the stage the funnel calls first-zero is the stage they name."""
    built: list[DriveFunnel] = []
    real = app_module.drive_funnel
    monkeypatch.setattr(app_module, "drive_funnel",
                        lambda *a, **k: built.append(real(*a, **k)) or built[-1])

    app.config["quick_profit_dollars"] = 5.0           # ceiling $1.25: the cost gate binds
    intents, result = _cycle(app, snapshot)
    (line,) = _drive_lines(result)
    assert intents == [] and "cost gate" in line and "$1.25" in line, line
    assert built[-1].first_zero == "cost"
    assert len(line) <= app_module._REFUSAL_DETAIL_CHARS

    app.config["quick_profit_dollars"] = 12.0
    app.dashboard.opening_drive_log.days.clear()
    built.clear()
    from tbot.compute.freshmark import Mark
    from tbot.compute.marketview import MarketView

    real_mark = MarketView.mark

    def shifted(self, occ):
        m = real_mark(self, occ)
        return None if m is None else Mark(value=1.40, basis="shifted",
                                           effective_age_s=0.0, shift=1.40 - m.recorded,
                                           recorded=m.recorded)
    monkeypatch.setattr(MarketView, "mark", shifted)
    intents, result = _cycle(app, snapshot)
    (line,) = _drive_lines(result)
    assert intents == [] and "is over the drive's" in line, line
    assert built[-1].first_zero in ("budget", "offered")
    assert len(line) <= app_module._REFUSAL_DETAIL_CHARS


def test_a_funnel_that_could_not_be_built_cost_the_cycle_its_reason(
        app, snapshot, monkeypatch):
    """Never raises: a funnel that blows up leaves the sentence it replaces, and the
    proposer still returns."""
    def boom(*a, **k):
        raise RuntimeError("funnel blew up")
    monkeypatch.setattr(app_module, "drive_funnel", boom)
    app.config.update(single_leg_delta_min=0.99)

    intents, result = _cycle(app, snapshot)

    assert intents == []
    (line,) = _drive_lines(result)
    assert "no contract in the nearest expiries" in line, line
