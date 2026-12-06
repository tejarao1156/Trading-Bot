"""The removal's differential test (``docs/PLAN-2026-12-05-REMOVE-UNWANTED.md``, "The differential test"; built in G0, run in every group G1 to G11).

``tests/_removal_differential_support.py`` builds the REAL proposer and a REAL engine on a fake clock, with the live settings (the 194 rows of Step 0's
copy); ``tests/_removal_differential_scenarios.py`` drives them; the golden ``tests/fixtures/removal_differential_golden.json`` holds what ``long_term``
did in each scenario on an export of ``34d2eecf``. A group that removes a proposer must leave ``long_term``'s rows as they are.

The golden is written ONLY on a tree whose ``src`` is that of ``34d2eecf``, by running this file with ``TBOT_WRITE_DIFFERENTIAL_GOLDEN=1``.

Tests named after the mistake:
* ``test_long_terms_rows_changed_in_a_scenario`` -- a removal changed what ``long_term`` proposed, was refused, sent, sold or recorded.
* ``test_the_golden_held_no_long_term_buy_or_sale`` -- a golden with no ``long_term`` buy that was sent, or no sale, proves nothing.
* ``test_a_scenario_sent_an_order_for_another_strategy`` -- the scenarios run live and the venue must not see a buy of another strategy; and
  ``test_the_collector_saw_a_planted_buy_of_another_strategy`` shows that the collector would see one.
* ``test_the_other_proposers_never_proposed`` -- in two scenarios the drive and MACD/RSI really propose (one on ``long_term``'s own contract) while their
  tier holds the order; a scenario in which they proposed nothing proves nothing about their removal.
* ``test_the_golden_held_no_refusal_or_decision_rows`` -- ``long_term``'s refusal and decision rows are in the golden and are compared.
* ``test_the_golden_lost_a_scenario`` -- every scenario has its golden, and no golden has a scenario that is gone.
* ``test_the_settings_fixture_was_not_the_194_rows`` -- the settings are the live ones (the stop rule and the +5% floor).
* The INTENDED CHANGES of the removal's "Effect on trading" row, each naming its group: a fault in the drive's code (G9), in the news path (G3), in MACD/RSI
  (G8) or in the desk (G7) changes what ``long_term`` can buy in that cycle; a buy of the news path (G3) or of the desk (G2) takes the room of a later
  ``long_term`` buy (R1, R14, R15). They hold on the base and say what changes; each adapts when its cause is gone.
"""
from __future__ import annotations

import dataclasses
import difflib
import inspect
import json
import os
import re

import pytest

import tbot.app as app_module
from tests import _removal_differential_scenarios as scenarios
from tests import _removal_differential_support as support

GOLDEN = support.GOLDEN


def _normal(value) -> dict:
    """The value as the golden stores it: JSON, sorted keys, floats as written, without the keys that start with an underscore (what the OTHER proposers put
    forward is read by ``test_the_other_proposers_never_proposed`` and is not part of ``long_term``'s rows: it must change when they are removed)."""
    value = {k: v for k, v in value.items() if not str(k).startswith("_")}
    return json.loads(json.dumps(value, default=str, sort_keys=True))


def _golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def _first_difference(expected, got) -> str:
    a = json.dumps(expected, indent=1, sort_keys=True).splitlines()
    b = json.dumps(got, indent=1, sort_keys=True).splitlines()
    return "\n".join(list(difflib.unified_diff(a, b, "golden", "now", lineterm="", n=2))[:60])


def test_write_the_golden_when_asked(tmp_path):
    """Writes the golden. Skipped unless ``TBOT_WRITE_DIFFERENTIAL_GOLDEN=1``; run it ONLY on an export whose ``src`` is that of ``34d2eecf``."""
    if os.environ.get("TBOT_WRITE_DIFFERENTIAL_GOLDEN") != "1":
        pytest.skip("the golden is written only on request, on the 34d2eecf tree")
    out = {name: _normal(fn(tmp_path / name)) for name, fn in scenarios.SCENARIOS.items()}
    GOLDEN.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def test_the_golden_lost_a_scenario():
    golden = _golden()
    assert sorted(golden) == sorted(scenarios.SCENARIOS), "the golden and the scenarios must name the same scenarios"


def test_the_settings_fixture_was_not_the_194_rows():
    rows = json.loads(support.SETTINGS_FIXTURE.read_text(encoding="utf-8"))
    assert len(rows) == 194
    assert rows["long_term_stop_fraction"] == 0.1 and rows["long_term_profit_floor_level"] == 0.05
    assert rows["long_term_mode"] == "act"


@pytest.mark.parametrize("name", sorted(scenarios.SCENARIOS))
def test_long_terms_rows_changed_in_a_scenario(name, tmp_path):
    expected = _golden()[name]
    got = _normal(scenarios.SCENARIOS[name](tmp_path))
    assert got == expected, f"{name}: long_term's rows differ from the golden:\n{_first_difference(expected, got)}"


def _sent(golden: dict):
    for name, scenario in golden.items():
        for cycle in scenario["cycles"]:
            for order in cycle["orders"]:
                yield name, order
        for cycle in scenario.get("after_restart", {}).get("cycles", []):
            for order in cycle["orders"]:
                yield name, order


def test_the_golden_held_no_long_term_buy_or_sale():
    orders = [o for _n, o in _sent(_golden()) if o["status"] == "filled" or o["filled"]]
    buys = [o for o in orders if not o["exit"] and o["strategy"] == "long_term"]
    sales = [o for o in orders if o["exit"]]
    assert buys, "no long_term buy was sent in any scenario"
    assert sales, "no sale was sent in any scenario"
    reasons = {o["reason"] for o in sales}
    for needed in ("long_term_target", "long_term_stop", "long_term_profit_floor", "long_term_session_end"):
        assert needed in reasons, (needed, sorted(str(r) for r in reasons))


def test_the_golden_held_no_refusal_or_decision_rows():
    """``long_term``'s refusal and decision rows are in the golden (the first build queried a column that does not exist and held ``[]`` for both)."""
    golden = _golden()
    refusals = sum(len(s["records"]["rejection_long_term"]) for s in golden.values())
    decisions = sum(len(s["records"]["decision_long_term"]) for s in golden.values())
    assert refusals >= 20 and decisions >= 10, (refusals, decisions)
    rules = {r["rule_code"] for s in golden.values() for r in s["records"]["rejection_long_term"]}
    for needed in ("R14", "R15", "R21", "R22", "R23", "LONG_TERM_STOP_HOLD"):
        assert needed in rules, (needed, sorted(rules))


def _reasons(scenario: dict) -> set:
    return {o["reason"] for c in scenario["cycles"] for o in c["orders"] if o["exit"]}


def test_every_long_term_rule_and_exit_has_a_scenario_that_fails_without_it():
    """Each named rule or exit is EXERCISED by a named scenario in the golden: R23 (no buy before 09:50), R20 (the daily fires cap), the stop-count gate and its
    pause, the expiry exit, and every exit of the shared ladder that an untagged lot reaches (quick profit, give-back, trend, trail, stop, target), and a
    ``long_term`` lot read as untagged. A rule that nothing exercises could be switched off without a failure; the mutants in HANDOFF-G0b.md show each of these
    scenarios fails when its rule is."""
    g = _golden()
    r23 = [r for r in g["first_entry_cutoff_r23"]["records"]["rejection_long_term"] if r["rule_code"] == "R23"]
    assert r23 and any(o["status"] == "filled" and not o["exit"] for c in g["first_entry_cutoff_r23"]["cycles"] for o in c["orders"])
    assert any("fires cap" in n for c in g["r20_daily_cap"]["cycles"] for n in c["notes"])
    assert any(r["rule_code"] == "LONG_TERM_STOP_HOLD" for r in g["stop_count_halts_the_day"]["records"]["rejection_long_term"])
    assert any(n.startswith("long_term: halted for the day") for c in g["stop_count_halts_the_day"]["cycles"] for n in c["notes"])
    assert any(n.startswith("long_term: paused") for c in g["pause_after_a_stop"]["cycles"] for n in c["notes"])
    assert any(o["status"] == "filled" and not o["exit"] for c in g["pause_after_a_stop"]["cycles"][2:] for o in c["orders"])
    assert any("expiry" in v for c in g["expiry_exit"]["cycles"] for v in c["exits"].values())
    assert "quick_profit" in _reasons(g["untagged_quick_profit"])
    assert "trend" in _reasons(g["untagged_trend_exit"])
    assert "trail" in _reasons(g["untagged_trail_exit"])
    assert {"stop", "target"} <= _reasons(g["untagged_lots_shared_ladder"])
    assert "quick_profit" in _reasons(g["a_long_term_lot_read_as_untagged"])
    sold = [o["contract"] for c in g["untagged_giveback_before_at_and_after_the_start"]["cycles"] for o in c["orders"] if o["reason"] == "giveback"]
    assert len(sold) == 2 and not any(s.endswith("00430000") for s in sold), sold      # opened before the start: held; at and after it: sold
    assert len([o for c in g["untagged_giveback_rebought_contract"]["cycles"] for o in c["orders"] if o["reason"] == "giveback"]) == 2


def _golden_buys(scenario) -> list:
    return [o for c in scenario["cycles"] for o in c["orders"] if o["status"] == "filled" and not o["exit"]]


def _buffer_notes(scenario) -> list:
    return [n for c in scenario["cycles"] for n in c["notes"] if "the flatten window opens too soon" in n]


def test_the_last_entry_buffer_is_refused_at_its_edge_and_on_the_half_day():
    """The last-entry buffer of the same-day rule (``LONG_TERM_LAST_ENTRY_BUFFER_MIN`` 10: a candidate is refused from 15:29:00 on a full day, from 12:29:00 on
    a 13:00 close) is EXERCISED: a candidate on a free book is refused at the first second of the buffer (15:29:00; at 15:30:00 the proposer's own direction window has ended) and at 12:30 on 24 Dec 2026,
    with the engine's own words and no order; one minute before (15:28:00) the buy is made. Without these scenarios the buffer could be set to 0 and no
    scenario would fail (mutant K4 of the independent verifier of G0, 6 Dec 2026)."""
    g = _golden()
    for name in ("last_entry_buffer_1529_full_day", "last_entry_buffer_1230_half_day"):
        assert _buffer_notes(g[name]) and not _golden_buys(g[name]), name
        assert all(not c["orders"] for c in g[name]["cycles"]), name
    assert len(_golden_buys(g["last_entry_buffer_1528_full_day"])) == 1 and not _buffer_notes(g["last_entry_buffer_1528_full_day"])


def _live_runs(tmp_path):
    for name, fn in sorted(scenarios.SCENARIOS.items()):
        yield name, fn(tmp_path / name)


def test_a_scenario_sent_an_order_for_another_strategy(tmp_path):
    """Run live: EVERY buy the venue saw in any scenario is ``long_term``'s (a shadow strategy's tier holds the drive's, MACD/RSI's and the desk's; the news
    part clears no bar). The untagged-lot scenarios sell lots opened elsewhere; that is a sale, never a buy."""
    for name, out in _live_runs(tmp_path):
        assert out["not_long_term_buys"] == [], (name, out["not_long_term_buys"])


def test_the_collector_saw_a_planted_buy_of_another_strategy(tmp_path):
    """The collector would see a buy of another strategy: plant a copy of the ``long_term`` buy with the drive's name on it and collect again."""
    world = support.build_world(tmp_path)
    with support.patched_engine_time(world):
        support.cycle(world, support.at(support.NORMAL_DAY, 10, 0))
    assert support.collect(world)["not_long_term_buys"] == []
    intent, key = world.venue.submitted[0]
    planted = dataclasses.replace(intent, meta={**dict(intent.meta or {}), "strategy": "opening_drive"})
    world.venue.submitted.append((planted, key + "-planted"))
    seen = support.collect(world)["not_long_term_buys"]
    assert [b["strategy"] for b in seen] == ["opening_drive"], seen


def _other_proposers(tmp_path):
    for name in ("other_proposers_ahead", "drive_on_the_same_contract"):
        yield name, scenarios.SCENARIOS[name](tmp_path / name)["_other_proposers"]


def test_the_other_proposers_never_proposed(tmp_path):
    """The drive and MACD/RSI really put an intent forward ahead of ``long_term`` in ``other_proposers_ahead``, and the drive nominates ``long_term``'s own
    contract in ``drive_on_the_same_contract`` -- while they stay shadow (the golden holds no order of theirs). Each is checked only while its proposer exists
    (G9 removes the drive's, G8 MACD/RSI's); a group that removed one sees this test stop asserting it, and ``long_term``'s rows stay compared."""
    runs = dict(_other_proposers(tmp_path))
    ahead = {s for c in runs["other_proposers_ahead"] for s in c["strategies"]}
    assert "long_term" in ahead
    if hasattr(app_module, "_opening_drive_intents"):
        assert "opening_drive" in ahead, runs["other_proposers_ahead"]
    if hasattr(app_module, "_macd_rsi_intents"):
        assert "macd_rsi" in ahead, runs["other_proposers_ahead"]
    if hasattr(app_module, "_opening_drive_intents"):
        for cycle in runs["drive_on_the_same_contract"][1:]:
            by = {c.split(":", 1)[0]: c.split(":", 1)[1] for c in cycle["contracts"]}
            assert by.get("opening_drive") == by.get("long_term"), cycle


def _buys(world):
    return [o for o in world.venue.placed.values() if not (o.intent.meta or {}).get("exit")]


def _fault_world(tmp_path):
    return support.build_world(tmp_path, cash=2000.0, others=True, tape=support.history_tape(support.NORMAL_DAY))


def _boom(message):
    def boom(*_a, **_k):
        raise RuntimeError(message)

    return boom


def test_a_fault_in_the_drive_cost_long_term_its_cycle(tmp_path, monkeypatch):
    """INTENDED CHANGE of G9 (the plan's "Effect on trading"). On the base, ``_opening_drive_intents`` runs in ``propose`` with no ``try``: a fault in the drive's
    code fails the whole proposer, so ``long_term`` proposes and buys nothing that minute and the cycle's errors name the fault. Once the drive is removed the cause
    cannot happen and the same cycle buys (this test then checks that the buy goes out)."""
    world = _fault_world(tmp_path)
    has_drive = hasattr(app_module, "_opening_drive_intents")
    if has_drive:
        monkeypatch.setattr(app_module, "_opening_drive_intents", _boom("the drive's code failed"))
    with support.patched_engine_time(world):
        result = support.cycle(world, support.at(support.NORMAL_DAY, 10, 0))
    if has_drive:
        assert not _buys(world), "long_term bought in a cycle in which the drive's code raised (the base drops it)"
        assert any("the drive's code failed" in str(e) for e in result.errors), [str(e)[:120] for e in result.errors]
    else:
        assert len(_buys(world)) == 1 and (_buys(world)[0].intent.meta or {}).get("strategy") == "long_term"


def test_a_fault_in_macd_rsi_did_not_cost_long_term_its_cycle(tmp_path, monkeypatch):
    """Group G8 (MACD/RSI). ``_macd_rsi_intents`` has its own ``try`` in ``propose``: a fault in it costs only its own candidate, and ``long_term`` still buys.
    The test holds before and after G8 (after it, there is no cause and the buy goes out all the same)."""
    world = _fault_world(tmp_path)
    has = hasattr(app_module, "_macd_rsi_intents")
    if has:
        monkeypatch.setattr(app_module, "_macd_rsi_intents", _boom("the MACD/RSI code failed"))
    with support.patched_engine_time(world):
        result = support.cycle(world, support.at(support.NORMAL_DAY, 10, 0))
    assert len(_buys(world)) == 1 and (_buys(world)[0].intent.meta or {}).get("strategy") == "long_term"
    if has:
        assert any("the MACD/RSI code failed" in str(e) for e in result.errors), [str(e)[:120] for e in result.errors]


def test_a_fault_in_the_desk_did_not_cost_long_term_its_cycle(tmp_path, monkeypatch):
    """Group G7 (the signal desk). ``propose_signal_desk`` is called inside its own ``try`` in ``propose``: a fault in it is logged and ``long_term`` still buys.
    The test holds before and after G7."""
    world = _fault_world(tmp_path)
    has = hasattr(app_module, "propose_signal_desk")
    if has:
        monkeypatch.setattr(app_module, "propose_signal_desk", _boom("the desk code failed"))
    with support.patched_engine_time(world):
        support.cycle(world, support.at(support.NORMAL_DAY, 10, 0))
    assert len(_buys(world)) == 1 and (_buys(world)[0].intent.meta or {}).get("strategy") == "long_term"


def _news_path_present() -> bool:
    return re.search(r"(?<![A-Za-z_])rank_contracts\(", inspect.getsource(app_module._make_proposer)) is not None


def _news_world(tmp_path, *, news: bool):
    world = support.build_world(tmp_path, cash=1500.0, others=True, tape=support.history_tape(support.NORMAL_DAY),
                                extra_rows={"news_cluster_enabled": True})
    with support.patched_engine_time(world):
        support.cycle(world, support.at(support.NORMAL_DAY, 9, 45), news=news)
        support.cycle(world, support.at(support.NORMAL_DAY, 10, 0))
    return world


def test_a_news_buy_took_the_room_of_a_long_term_buy(tmp_path):
    """INTENDED CHANGE of G3 (the news path; the plan's "Effect on trading"). A bearish news cluster makes the news path buy two puts at 09:45 (a real buy of the
    untagged path: R1, R14 and R15 count every open position); at 10:00 ``long_term``'s candidate is then refused by R14 and R15 and nothing is sent. Without the
    cluster the same candidate is bought at 10:00. After G3 the cluster is ignored, no news buy goes out, and ``long_term`` buys in both runs."""
    with_news = _news_world(tmp_path / "with", news=True)
    control = _news_world(tmp_path / "control", news=False)
    assert [b for b in _buys(control) if (b.intent.meta or {}).get("strategy") == "long_term"], "the control did not buy at 10:00"
    others = [b for b in _buys(with_news) if (b.intent.meta or {}).get("strategy") != "long_term"]
    long_terms = [b for b in _buys(with_news) if (b.intent.meta or {}).get("strategy") == "long_term"]
    if _news_path_present():
        assert len(others) == 2, "the news path did not buy (the cluster is ignored?)"
        assert not long_terms, "a long_term buy was sent beside two news buys that took its room"
        refused = [v for out in with_news.outcomes for v in out["verdicts"] if not v["allowed"]]
        assert any(f.startswith(("R14", "R15")) for v in refused for f in v["failures"]), with_news.outcomes[-1]["verdicts"]
    else:
        assert not others and len(long_terms) == 1


def test_a_fault_in_the_news_path_cost_long_term_its_cycle(tmp_path, monkeypatch):
    """INTENDED CHANGE of G3. ``rank_contracts`` (the news path's contract choice) is called in ``propose`` outside the drive's ``try``: a fault in it fails the
    cycle's proposer, so ``long_term``'s intent, built earlier in the same function, is dropped with it. After G3 there is no such call and the cycle buys."""
    world = support.build_world(tmp_path, cash=2000.0, others=True, tape=support.history_tape(support.NORMAL_DAY),
                                extra_rows={"news_cluster_enabled": True})
    present = _news_path_present()
    if present:
        monkeypatch.setattr(app_module, "rank_contracts", _boom("the news path failed"))
    with support.patched_engine_time(world):
        result = support.cycle(world, support.at(support.NORMAL_DAY, 10, 0), news=True)
    if present:
        assert not _buys(world), "long_term bought in a cycle in which the news path raised"
        assert any("the news path failed" in str(e) for e in result.errors), [str(e)[:120] for e in result.errors]
    else:
        assert len(_buys(world)) == 1 and (_buys(world)[0].intent.meta or {}).get("strategy") == "long_term"


def test_a_stand_in_for_a_desk_buy_took_the_room_of_a_long_term_buy(tmp_path):
    """INTENDED CHANGE of G2 (the desk's mirror books; the plan's "Effect on trading"). A desk buy (``conviction``, ``conviction_inverted``) is an untagged-tier
    open lot to R1, R14 and R15. The desk could not be made to fill in this world (its candidate is refused by R2 once the news path holds the contract), so the
    stand-in is an untagged lot of $840 on a $1,000 book: ``long_term``'s candidate is refused by R14 or R15; with no such lot it is bought."""
    with_lot = support.build_world(tmp_path / "with", lots=({"strike": 430.0, "right": "C", "paid": 8.40, "tagged": False},))
    with support.patched_engine_time(with_lot):
        support.cycle(with_lot, support.at(support.NORMAL_DAY, 10, 0))
    refused = [v for out in with_lot.outcomes for v in out["verdicts"] if not v["allowed"]]
    assert refused and any(f.startswith(("R14", "R15")) for v in refused for f in v["failures"]), with_lot.outcomes[0]["verdicts"]
    assert not [o for out in with_lot.outcomes for o in out["orders"]], "a long_term buy was sent beside a lot that took its room"
    without = support.build_world(tmp_path / "without")
    with support.patched_engine_time(without):
        support.cycle(without, support.at(support.NORMAL_DAY, 10, 0))
    assert [o for out in without.outcomes for o in out["orders"] if not o["exit"]], "the same candidate was not bought on a book with room"
