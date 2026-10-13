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
    re-run every arm on all 11 trips; no decision, and no firing bid, may move."""
    lots, _ = recorded
    moved, tested = _moved(script, lots, _arm_decision)
    assert tested == 11 * len(ARMS)   # 11 lots; 44 until the four profit arms of 2026-10-05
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
    assert tested == 11 * len(ARMS)   # 11 lots; 44 until the four profit arms of 2026-10-05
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


def test_the_point_in_time_harness_missed_a_leak_through_a_later_underlying_print(script, recorded):
    """B3 for the MOM3 half: the harness overwrites the later UNDERLYING prints as well as
    the later bids. A rule that peeks at the first underlying print after the observation
    it is deciding on -- the history the module is handed carries the whole day -- must
    be flagged, or a harness that garbled only the bids would say 'zero moved' of a leak
    through the underlying. This rule reads no bid after the decision at all."""
    lots, _ = recorded

    def leaky_spot(_script, rec, _arm, observations):
        for k, obs in enumerate(observations):
            later = [p for t, p in obs.spot_history if t > obs.at]
            if later and obs.underlying is not None and later[0] > obs.underlying:
                return (k, obs.at, obs.sellable)
        return None

    moved, tested = _moved(script, lots, leaky_spot)
    assert tested == 11 * len(ARMS)   # 11 lots; 44 until the four profit arms of 2026-10-05
    assert moved >= 10


def test_the_fixture_was_not_the_file_the_writer_writes(script, recorded):
    """The committed fixture is exactly what ``--write-fixture`` writes for the lots it
    holds (one lot a line, same keys, same order), so regenerating it from the research
    data is a no-op and a hand edit shows."""
    lots, degraded = recorded
    doc = json.loads(FIXTURE.read_text())
    assert script.fixture_text(script.fixture_dict(lots, degraded, doc["provenance"])) \
        == FIXTURE.read_text()
    assert script.fixture_dict(lots, degraded, {})["version"] == script.FIXTURE_VERSION
    assert script.fixture_dict([], [], {})["lots"] == []
    bad = dict(doc, version=script.FIXTURE_VERSION + 1)
    with pytest.raises(ValueError):
        script.lots_from_fixture(bad)


def test_the_standalone_table_counted_a_fire_and_a_flatten_as_the_same_thing(script, recorded):
    """The per-rule table on the eleven real lots. Every lot ends either by the rule or by
    the session-end flatten (so ``by rule + flatten = n``), a win is a positive S0 net, and
    the mean hold is in trading-clock minutes from the lot's own fill. The figures are the
    replay's own (a regression pin: the research tables do not carry these columns)."""
    lots, degraded = recorded
    s = script.run(lots, degraded).standalone
    expected = {
        "HOLD60": (3, 8, 3, 54.3), "HOLD30": (3, 10, 1, 30.1), "GB30C": (3, 6, 5, 111.1),
        "MOM3": (1, 11, 0, 4.8), "HOLD45": (3, 9, 2, 42.5),
    }
    for name, (wins, by_arm, flatten, hold) in expected.items():
        row = s[name]
        assert (row["wins"], row["by_arm"], row["flatten"]) == (wins, by_arm, flatten), name
        assert row["by_arm"] + row["flatten"] == row["n"] == 11, name
        assert round(row["mean_hold_min"], 1) == hold, name
    assert s["MOM3"]["unevaluable_cycles"] == 33
    assert all(s[n]["unevaluable_cycles"] == 0 for n in ("HOLD60", "HOLD30", "GB30C", "HOLD45"))


def test_an_unknown_net_was_counted_as_a_win_or_as_a_zero(script, recorded):
    """A rule whose firing observation has no readable bid has an UNKNOWN S0 net: it is
    neither a win nor a loss, and the win count must not move for it in either direction.
    HOLD60 fires on the clock, so blanking the firing row's bid changes nothing but that
    one net: the lot that was a win drops out of the wins and nothing else changes."""
    import dataclasses

    lots, degraded = recorded
    rules = script.replay_rules()
    base = script.run(lots, degraded).standalone["HOLD60"]
    for i, rec in enumerate(lots):
        out = script.replay_lot(rec, ARMS["HOLD60"], rules)
        if out.status != "fired" or out.verdict.net_at_signal <= 0 or out.index == rec.actual_idx:
            continue
        at, _bid, ask, age = rec.obs[out.index]
        blanked = list(rec.obs)
        blanked[out.index] = (at, None, ask, age)
        changed = list(lots)
        changed[i] = dataclasses.replace(rec, obs=blanked)
        row = script.run(changed, degraded).standalone["HOLD60"]
        assert row["wins"] == base["wins"] - 1
        assert row["n"] == base["n"] and row["by_arm"] == base["by_arm"]
        break
    else:
        raise AssertionError("no winning HOLD60 lot to blank in the fixture")


def test_a_win_was_a_net_of_zero_or_under_a_dollar_or_a_missing_verdict(script):
    """Win means a net above zero, however small: $0.88 (a one-cent gain after the $0.12
    of fees) is a win, exactly zero is not, a loss is not, and an outcome with no verdict
    is not."""
    def outcome(net, verdict=True):
        pv = arms.PricedVerdict(1.0, None, net, None) if verdict else None
        return arms.ArmOutcome("HOLD60", "fired", 3, None, pv, 0)

    assert script._is_win(outcome(0.88)) is True
    assert script._is_win(outcome(0.0)) is False
    assert script._is_win(outcome(-0.12)) is False
    assert script._is_win(outcome(None)) is False
    assert script._is_win(outcome(5.0, verdict=False)) is False


def test_the_history_window_cannot_reach_the_momentum_lookback(script):
    """The underlying history handed to an observation must reach back at least as far as
    the momentum arm may look: its 180 s look-back plus the 40 s tolerance."""
    assert script.HISTORY_WINDOW_S >= arms.MOM_LOOKBACK_S + arms.MOM_LOOKBACK_TOLERANCE_S


def test_the_replay_report_printed_numbers_and_verdicts_it_did_not_have(script, recorded):
    """The rendered report: signed two-decimal figures, a 'n/a' for what is unknown, one
    line per arm in the paired table, and the INSUFFICIENT sentence naming exactly the
    arms it was run over (eleven since 13 Oct 2026: CUT5, CUT10 and D7P5 sit after TP8, in
    ``ALL_ARMS`` order) and never claiming the floor."""
    lots, degraded = recorded
    out = script.render(script.run(lots, degraded))
    assert ("INSUFFICIENT: HOLD60, HOLD30, GB30C, MOM3, TP8, CUT5, CUT10, D7P5, TP15, TP25, "
            "LK12_6 are below the floor.") in out
    assert "AT THE FLOOR" not in out
    assert "ledger net (A)                         -56.32" in out
    assert "real exit times at the recorded bid    -59.32  (S1 -55.32)" in out
    assert "HOLD60   INSUFFICIENT     11        5     2     +1.82     +1.27       4      2     5" in out
    assert "MOM3     INSUFFICIENT     11        5     2     +0.55     +0.00       6      5     0       0          33" in out
    assert script._f(None) == "n/a" and script._hold(None) == "n/a"
    assert script._f(1.2345) == "+1.23" and script._f(-1.2345, 3) == "-1.234"
    assert script._f(-1e-13) == "+0.00" and script._f(0.0) == "+0.00"
    assert script._hold(12.34) == "12.3"


def test_the_replay_exited_zero_when_it_measured_nothing_or_had_not_reached_the_floor(
        script, tmp_path, monkeypatch, capsys):
    """Exit 4 for a run below the floor and for a run with no closed round trips at all (and
    a sentence that says nothing was measured, not 'at the floor'); exit 0 only when every
    arm has reached the floors, with the sentence that says the decision rule is not built."""
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"version": script.FIXTURE_VERSION, "provenance": {},
                                 "degraded_windows": [], "lots": []}))
    assert script.main(["--fixture", str(empty)]) == script.INSUFFICIENT_EXIT == 4
    out = capsys.readouterr().out
    assert "NO CLOSED WEBULL ROUND TRIPS WERE RECORDED" in out and "AT THE FLOOR" not in out
    assert script.main(["--fixture", str(FIXTURE)]) == 4
    capsys.readouterr()
    monkeypatch.setattr(script, "MIN_WINDOWS", 1)
    monkeypatch.setattr(script, "MIN_DAYS", 1)
    assert script.main(["--fixture", str(FIXTURE)]) == 0
    out = capsys.readouterr().out
    assert "AT THE FLOOR" in out and "INSUFFICIENT:" not in out


def test_the_replay_script_needed_the_test_runners_import_path():
    """Run as a script, in a fresh interpreter with no PYTHONPATH and from another
    directory, the file finds ``tbot`` by itself and exits 4 (below the floor) printing the
    reproduced ledger figure."""
    import os
    import subprocess

    r = subprocess.run([sys.executable, str(SCRIPT), "--fixture", str(FIXTURE)], cwd="/",
                       capture_output=True, text=True, timeout=300,
                       env={"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/")})
    assert r.returncode == 4, r.stderr[-800:]
    assert "ledger net (A)" in r.stdout and "-56.32" in r.stdout
