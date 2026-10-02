"""The arms against the 11 real round trips (EA-1): the regression anchor.

``tests/fixtures/exit_arms_eleven_paths.json`` is the closed Webull round trips
of 28 and 29 Sep 2026 and the recorded ``webull_chain`` book after each fill (917
bid rows up to the real exits, the whole path to the flatten beyond them), made by
``scripts/replay_exit_arms.py --write-fixture`` from the research data. Every
number asserted here is the research's own (``docs/audit/research/exits-replay.md``
section 2.3 and ``independent_windows.csv``), reproduced through
``tbot.risk.exit_arms`` and nothing else.
"""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import random
import sys
from pathlib import Path

import pytest

import tbot.risk.exit_arms as arms
from tbot.risk.exit_arms import ARMS, ArmObservation, replay_arm

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "exit_arms_eleven_paths.json"
SCRIPT = ROOT / "scripts" / "replay_exit_arms.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("replay_exit_arms_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod        # dataclasses look their module up by name
    try:
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.modules.pop(spec.name, None)


@pytest.fixture(scope="module")
def recorded(script):
    return script.lots_from_fixture(json.loads(FIXTURE.read_text()))


def test_the_arm_replay_no_longer_reproduces_the_eleven_real_lots(script, recorded):
    """Ledger -56.32, replayed actual -59.32, HOLD60 -37.32, independent windows 5 --
    and the other rows of research section 2.3 that are arms or baselines."""
    lots, degraded = recorded
    res = script.run(lots, degraded)
    assert res.lots == 11
    assert res.obs_rows_to_actual_exit == 917
    assert res.ledger_net == pytest.approx(-56.32)
    assert res.actual_s0 == pytest.approx(-59.32)
    assert res.actual_s1 == pytest.approx(-55.32)
    assert res.ledger_windows == 5
    s = res.standalone
    assert s["HOLD60"]["total_s0"] == pytest.approx(-37.32)
    assert s["HOLD60"]["total_s1"] == pytest.approx(-44.32)
    assert s["HOLD30"]["total_s0"] == pytest.approx(-52.32)
    assert s["HOLD30"]["total_s1"] == pytest.approx(-62.32)
    assert s["HOLD45"]["total_s0"] == pytest.approx(-55.32)       # B-45, a baseline
    assert s["MOM3"]["total_s0"] == pytest.approx(-50.32)          # the research's D row
    assert s["MOM3"]["total_s1"] == pytest.approx(-56.32)
    assert s["GB30C"]["total_s0"] == pytest.approx(-131.32)        # confirmed high, no cap
    assert s["GB30C"]["total_s1"] == pytest.approx(-138.32)
    assert {k: s[k]["independent_windows"] for k in ("HOLD30", "HOLD60", "MOM3", "GB30C")} == {
        "HOLD30": 10, "HOLD60": 8, "MOM3": 11, "GB30C": 5}
    assert all(v["unresolved"] == 0 and v["ineligible"] == 0 for v in s.values())


def test_the_arm_replay_paired_hold60_against_the_ledger_at_plus_twenty_dollars(script, recorded):
    """Section 2.9: HOLD60 added to the live ladder is -36.32 against the ledger's
    -56.32, a paired +20.00 in total at S0."""
    lots, degraded = recorded
    res = script.run(lots, degraded)
    rows = [r for r in res.rows if r.arm == "HOLD60"]
    assert sum(r.diff_s0 for r in rows) == pytest.approx(20.00)
    assert sum(r.diff_s1 for r in rows) == pytest.approx(14.00)


def test_the_arm_replay_printed_a_finding_below_the_floor(script, capsys):
    code = script.main(["--fixture", str(FIXTURE)])
    out = capsys.readouterr().out
    assert code == script.INSUFFICIENT_EXIT == 4
    assert "INSUFFICIENT" in out and "-56.32" in out and "-37.32" in out


def test_the_arm_replay_floors_were_retyped_not_imported():
    """The 30-window and 15-day floors are the repository's own, imported."""
    tree = ast.parse(SCRIPT.read_text())
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            values[node.targets[0].id] = node.value
    for name, source in (("MIN_WINDOWS", "MIN_SAMPLE"), ("MIN_DAYS", "MIN_TRADING_DAYS")):
        assert isinstance(values[name], ast.Name) and values[name].id == source, name


def test_the_replay_script_held_its_own_copy_of_an_arm_rule(script):
    """One implementation: the script calls the module's ``replay_arm`` and carries
    none of the arms' parameters as literals."""
    assert script.replay_arm is arms.replay_arm
    forbidden = {0.70, 0.75, 0.30, 0.25, 180, 40}
    tree = ast.parse(SCRIPT.read_text())
    found = {n.value for n in ast.walk(tree)
             if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
             and not isinstance(n.value, bool)}
    assert not (found & forbidden), found & forbidden


def test_the_replay_script_graded_a_simulator_round_trip_with_the_webull_ones(script, recorded):
    lots, degraded = recorded
    base = script.run(lots, degraded)
    sim = [script.RecordedLot(**{**vars(lots[0]), "venue": "simulator", "lot_id": "sim"})]
    mixed = script.run([*lots, *sim], degraded)
    assert mixed.lots == base.lots == 11
    assert mixed.ledger_net == pytest.approx(base.ledger_net)
    assert mixed.standalone["HOLD60"]["total_s0"] == pytest.approx(-37.32)


def test_the_arm_replay_counted_a_degraded_window(script, recorded):
    """A degraded span over the first lot's hold takes it out of every arm's count."""
    lots, _ = recorded
    first = lots[0]
    outage = [(first.entry_at + dt.timedelta(minutes=10), first.entry_at + dt.timedelta(minutes=20))]
    res = script.run(lots, outage)
    assert res.reports["HOLD60"].excluded_degraded == 1
    assert res.reports["HOLD60"].lots == 10


def test_the_arm_replay_counted_concurrent_lots_as_independent(script, recorded):
    lots, degraded = recorded
    res = script.run(lots, degraded)
    assert res.ledger_windows == 5 < res.lots == 11
    assert res.reports["HOLD60"].independent_windows == 5


def test_the_fixture_is_the_webull_record_it_claims_to_be(recorded):
    lots, degraded = recorded
    assert len(lots) == 11
    assert {r.venue for r in lots} == {"webull"}
    assert all(r.entry_at.tzinfo and r.exit_at.tzinfo for r in lots)
    assert all(t.tzinfo for r in lots for t, *_ in r.obs)
    assert all(a.tzinfo and b.tzinfo for a, b in degraded)
    doc = json.loads(FIXTURE.read_text())
    assert doc["provenance"]["tier"] == "webull_chain"
    # no bid row is zero or crossed: the recorded book is a book, not a guess
    for r in lots:
        for _, bid, ask, _age in r.obs:
            assert bid is not None and ask is not None and 0 < bid <= ask


# ------------------------------------------------------------------ point in time
def _observations(rec, *, garble_after=None, rng=None):
    """Observations carrying the WHOLE day's underlying history -- past and future --
    so the module itself has to refuse a reading it could not have had."""
    spot = list(rec.spot)
    if garble_after is not None:
        cut = rec.obs[garble_after][0]
        spot = [(t, p if t <= cut else rng.uniform(1.0, 1000.0)) for t, p in spot]
    spot_at = dict(spot)
    out = []
    for k, (at, bid, _ask, age) in enumerate(rec.obs):
        bad = garble_after is not None and k > garble_after
        out.append(ArmObservation(
            venue=rec.venue, occ=rec.occ, at=at,
            sellable=rng.uniform(0.01, 5.0) if bad else bid,
            quote_age_s=rng.uniform(0.0, 10.0) if bad else age,
            underlying=spot_at.get(at), spot_history=tuple(spot)))
    return out


def _arm_decision(script, rec, arm, observations):
    from tbot.risk.exit_arms import ArmLot, session_flatten_at
    lot = ArmLot(rec.venue, rec.occ, rec.right, rec.entry_at, rec.entry_price, rec.qty)
    rules = script.replay_rules()
    out = replay_arm(arm, lot, observations, flatten_at=session_flatten_at(rec.entry_at, rules),
                     process_started_at=rec.entry_at, rules=rules)
    return None if out.index is None else (out.index, out.at, out.verdict.bid_at_signal)


def _moved(script, recorded_lots, decide):
    """How many (lot, rule) decisions change when everything AFTER the decision is
    overwritten with garbage. A rule that decides on what it has seen: zero."""
    rng = random.Random(1001)
    moved = tested = 0
    for rec in recorded_lots:
        for arm in ARMS.values():
            base = decide(script, rec, arm, _observations(rec))
            if base is None:
                continue
            tested += 1
            garbled = decide(script, rec, arm, _observations(rec, garble_after=base[0], rng=rng))
            moved += garbled != base
    return moved, tested


def test_an_arm_decision_moved_when_a_later_snapshot_changed(script, recorded):
    """The section 2.2 mutation harness as a unit test: overwrite every field of every
    snapshot after the decision (and every later underlying print) with garbage and
    re-run all four arms on all 11 trips; no decision, and no firing bid, may move."""
    lots, _ = recorded
    moved, tested = _moved(script, lots, _arm_decision)
    assert tested == 44
    assert moved == 0


def test_the_point_in_time_harness_can_fail(script, recorded):
    """B3: a deliberately leaky rule -- it peeks one snapshot ahead -- must be flagged,
    or a harness that says 'zero moved' proves nothing."""
    lots, _ = recorded

    def leaky(_script, rec, _arm, observations):
        for k in range(len(observations) - 1):
            if (observations[k + 1].sellable or 0) < (observations[k].sellable or 0):
                return (k, observations[k].at, observations[k].sellable)
        return None

    moved, tested = _moved(script, lots, leaky)
    assert tested == 44
    assert moved >= 20


def test_a_shadow_arm_priced_a_real_lot_on_the_snapshot_that_fired_it(script, recorded):
    """On the first real lot HOLD60 fires at the observation after its 60th trading
    minute; its price is the NEXT row's bid, and the firing row's bid sits beside it."""
    lots, _ = recorded
    rec = lots[0]
    out = script.replay_lot(rec, ARMS["HOLD60"], script.replay_rules())
    assert out.status == "fired"
    k = out.index
    assert out.verdict.bid_at_signal == rec.obs[k][1]
    assert out.verdict.would_exit_price == rec.obs[k + 1][1]
    assert out.verdict.would_exit_price != out.verdict.bid_at_signal
