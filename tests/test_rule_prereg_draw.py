"""The pre-registration's draw and hash (LEARNING-LOOP T2.3, plan section 4 and register R3c-B4).

Lists A and B are single sessions of April 2023 - August 2026, drawn by a hash, stratified by year
(in proportion to months) and by quartile of the prior 20 sessions' realised volatility, with held
or studied sessions left out. List C is three blocks of 10 consecutive sessions, drawn the same
way. Every test is named after the mistake it prevents. The frame is synthetic (a SHA-256 of the
date): the draw reads the frame's own order and nothing else.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import random
from fractions import Fraction

import pytest

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.research import gates, prereg, stage_engine
from tests._rule_loop_support import frozen_for_tests, real_dead_families, seed_rule
from tests._rule_prereg_support import FIRST, LAST, frame, rv_of, weekdays

FRAME = frame()
CONTENT = prereg.build_content(FRAME, [], list_size=80)
MONTHS = {2023: 9, 2024: 12, 2025: 12, 2026: 8}


def _sessions(content, name):
    return prereg.list_sessions(content, name)


def _year_counts(sessions):
    out: dict[int, int] = {}
    for day in sessions:
        out[day.year] = out.get(day.year, 0) + 1
    return dict(sorted(out.items()))


# ================================================================ the apportionment
def test_the_years_did_not_follow_the_months():
    """80 sessions over 9, 12, 12 and 8 months: Hamilton's shares are 18, 23, 23 and 16."""
    quotas = prereg.apportion(80, {"2023": 9, "2024": 12, "2025": 12, "2026": 8},
                              {"2023": 99, "2024": 99, "2025": 99, "2026": 99},
                              tie_key=lambda key: key)
    assert quotas == {"2023": 18, "2024": 23, "2025": 23, "2026": 16}


def test_an_apportionment_gave_a_cell_more_than_it_holds():
    quotas = prereg.apportion(10, {"a": 1, "b": 1}, {"a": 2, "b": 100}, tie_key=lambda key: key)
    assert quotas == {"a": 2, "b": 8}


def test_an_apportionment_was_given_more_than_the_frame_holds():
    with pytest.raises(prereg.DrawError, match="holds only"):
        prereg.apportion(10, {"a": 1, "b": 1}, {"a": 2, "b": 3}, tie_key=lambda key: key)


def test_an_apportionment_changed_with_the_order_of_its_keys():
    """A tie goes to the tie key, never to whichever key the caller listed first."""
    one = prereg.apportion(1, {"a": 1, "b": 1, "c": 1}, {"a": 5, "b": 5, "c": 5},
                           tie_key=lambda key: {"a": 3, "b": 1, "c": 2}[key])
    two = prereg.apportion(1, {"c": 1, "b": 1, "a": 1}, {"c": 5, "b": 5, "a": 5},
                           tie_key=lambda key: {"a": 3, "b": 1, "c": 2}[key])
    assert one == two == {"a": 0, "b": 1, "c": 0}


def test_an_apportionment_lost_or_made_up_a_session():
    rng = random.Random(7)               # test-local, seeded: the code under test has no generator
    for _ in range(200):
        weights = {k: rng.randint(1, 12) for k in "abcde"}
        caps = {k: rng.randint(0, 9) for k in "abcde"}
        total = rng.randint(0, sum(caps.values()))
        quotas = prereg.apportion(total, weights, caps, tie_key=lambda key: key)
        assert sum(quotas.values()) == total
        assert all(0 <= quotas[k] <= caps[k] for k in caps)


# ====================================================================== lists A and B
def test_the_draw_changed_with_the_order_of_the_input():
    shuffled = list(FRAME)
    random.Random(3).shuffle(shuffled)
    assert prereg.build_content(shuffled, [], list_size=80) == CONTENT


def test_a_session_was_in_both_list_a_and_list_b():
    a, b = set(_sessions(CONTENT, "A")), set(_sessions(CONTENT, "B"))
    assert len(a) == len(b) == 80
    assert a.isdisjoint(b)
    reserve_a = prereg.list_members(CONTENT, "A", include_reserve=True) - a
    reserve_b = prereg.list_members(CONTENT, "B", include_reserve=True) - b
    assert reserve_a.isdisjoint(b | reserve_b) and reserve_b.isdisjoint(a | reserve_a)


def test_the_year_shares_of_both_lists_did_not_follow_the_months():
    assert _year_counts(_sessions(CONTENT, "A")) == {2023: 18, 2024: 23, 2025: 23, 2026: 16}
    assert _year_counts(_sessions(CONTENT, "B")) == {2023: 18, 2024: 23, 2025: 23, 2026: 16}


def test_a_volatility_quartile_was_over_drawn_inside_a_year():
    for name in ("A", "B"):
        cells: dict[tuple[int, str], int] = {}
        for cell, days in CONTENT["lists"][name]["by_cell"].items():
            year, quartile = cell.split("|")
            cells[(int(year), quartile)] = len(days)
        for year in MONTHS:
            counts = [cells.get((year, f"Q{q}"), 0) for q in (1, 2, 3, 4)]
            assert max(counts) - min(counts) <= 1, (name, year, counts)


def test_a_session_was_drawn_into_the_quartile_its_own_volatility_does_not_hold():
    """A session's cell is the quartile of ITS reading against the cuts of the whole frame."""
    cuts = CONTENT["frame"]["quartile_cuts"]
    reading = {s.session.isoformat(): s.rv20 for s in FRAME}
    for name in ("A", "B"):
        for cell, days in CONTENT["lists"][name]["by_cell"].items():
            year, quartile = cell.split("|")
            for iso in days:
                assert iso.startswith(year)
                q = sum(1 for cut in cuts if reading[iso] >= cut) + 1
                assert f"Q{q}" == quartile, (iso, reading[iso], cuts)


def test_the_hash_order_inside_a_cell_was_not_the_registered_one():
    """An independent reading of the rule: within a cell, sort by SHA-256(salt|A|date|cell);
    list A takes positions 0, 2, 4 ... and list B positions 1, 3, 5 ... of the survivors."""
    salt = CONTENT["draw"]["salt"]
    taken = {d for block in CONTENT["lists"]["C"]["blocks"] for d in block["sessions"]}
    cell = "2024|Q3"
    year, quartile = cell.split("|")
    cuts = CONTENT["frame"]["quartile_cuts"]
    pool = [s.session.isoformat() for s in FRAME
            if s.session.isoformat() not in taken and s.session.year == int(year)
            and sum(1 for cut in cuts if s.rv20 >= cut) + 1 == int(quartile[1])]

    def key(iso):
        return int(hashlib.sha256(f"{salt}|sessions|{iso}|{cell}".encode()).hexdigest(), 16)

    ordered = sorted(pool, key=key)
    quota = CONTENT["lists"]["quotas"][cell]
    assert CONTENT["lists"]["A"]["by_cell"][cell] == ordered[0::2][:quota]
    assert CONTENT["lists"]["B"]["by_cell"][cell] == ordered[1::2][:quota]
    assert CONTENT["lists"]["A"]["reserve"][cell] == ordered[0::2][quota:2 * quota]


def test_a_held_or_studied_session_was_drawn():
    held = {day: "held: bought quotes on disk" for day in weekdays(dt.date(2024, 2, 1),
                                                                 dt.date(2024, 4, 30))}
    studied = {day: "studied: an earlier test used it" for day in weekdays(
        dt.date(2025, 5, 1), dt.date(2025, 5, 30))}
    content = prereg.build_content(frame(excluded={**held, **studied}), [], list_size=80)
    out = set(held) | set(studied)
    for name in ("A", "B", "C"):
        assert set(_sessions(content, name)).isdisjoint(out)
        assert prereg.list_members(content, name, include_reserve=True).isdisjoint(out)
    assert content["frame"]["excluded"] == {
        "held: bought quotes on disk": len(held), "studied: an earlier test used it": len(studied)}


def test_a_session_with_no_prior_volatility_was_drawn():
    """No reading is not a middle reading: the session is left out and counted by name."""
    blank = frame(vol=lambda d: None if d.month == 6 else 0.5 + (d.toordinal() % 7) / 100.0)
    content = prereg.build_content(blank, [], list_size=40)
    for name in ("A", "B", "C"):
        assert all(day.month != 6 for day in _sessions(content, name))
    assert content["frame"]["excluded"] == {prereg.NO_VOLATILITY: sum(
        1 for s in blank if s.rv20 is None)}


def test_a_cell_short_of_sessions_was_filled_by_guesswork():
    """A year with almost no high-volatility sessions gives its quota to the year's other
    quartiles, by the same hash, and the total still holds."""
    quiet = frame(vol=lambda d: 0.3 + hash_unit(d) * (0.12 if d.year == 2025 else 0.7))
    content = prereg.build_content(quiet, [], list_size=80)
    assert len(_sessions(content, "A")) == len(_sessions(content, "B")) == 80
    quotas = content["lists"]["quotas"]
    assert sum(quotas.values()) == 80
    cells = {c: len(days) for c, days in content["lists"]["A"]["by_cell"].items()}
    assert cells == quotas
    assert _year_counts(_sessions(content, "A"))[2025] == 23          # the year keeps its share
    assert not {"2025|Q3", "2025|Q4"} & set(quotas)                   # from the cells that exist


def hash_unit(day):
    return int.from_bytes(hashlib.sha256(day.isoformat().encode()).digest()[:4], "big") / 2**32


def test_a_frame_too_small_for_the_lists_was_drawn_anyway():
    tiny = frame(dt.date(2023, 4, 3), dt.date(2023, 6, 30))
    with pytest.raises(prereg.DrawError):
        prereg.build_content(tiny, [], list_size=80)


def test_a_session_outside_the_window_was_drawn():
    wide = frame(dt.date(2023, 3, 1), LAST)
    with pytest.raises(prereg.DrawError, match="outside"):
        prereg.build_content(wide, [], list_size=80)
    with pytest.raises(prereg.DrawError, match="twice"):
        prereg.build_content([*FRAME, FRAME[3]], [], list_size=80)


# ======================================================================== list C
def test_a_list_c_block_was_not_ten_consecutive_sessions():
    blocks = CONTENT["lists"]["C"]["blocks"]
    assert len(blocks) == 3
    order = [s.session.isoformat() for s in sorted(FRAME, key=lambda s: s.session)]
    for block in blocks:
        days = block["sessions"]
        assert len(days) == 10
        start = order.index(days[0])
        assert days == order[start:start + 10]


def test_a_list_c_block_ran_through_a_session_that_was_not_eligible():
    """Every 11th session held: runs of 10 exist between them, and no block crosses one."""
    every_11th = {s.session: "held: bought quotes on disk" for i, s in enumerate(FRAME)
                  if i % 11 == 0}
    content = prereg.build_content(frame(excluded=every_11th), [], list_size=40)
    assert set(_sessions(content, "C")).isdisjoint(every_11th)
    every_9th = {s.session: "held: bought quotes on disk" for i, s in enumerate(FRAME)
                 if i % 9 == 0}
    with pytest.raises(prereg.DrawError, match="10 consecutive"):
        prereg.build_content(frame(excluded=every_9th), [], list_size=40)


def test_list_c_blocks_were_drawn_beside_each_other():
    """A block's prior 20 sessions are its stratum: blocks start 30 sessions or more apart."""
    order = [s.session.isoformat() for s in sorted(FRAME, key=lambda s: s.session)]
    starts = sorted(order.index(b["sessions"][0]) for b in CONTENT["lists"]["C"]["blocks"])
    assert all(b - a >= 30 for a, b in itertools.pairwise(starts)), starts


def _one_stretch(length):
    """Only ``length`` consecutive sessions of 2024 may be drawn, all of one volatility."""
    days = [d for d in weekdays() if d.year == 2024][:length]
    keep = set(days)
    return frame(excluded={d: "held: bought quotes on disk" for d in weekdays() if d not in keep},
                 vol=lambda d: 0.5)


def test_list_c_blocks_were_placed_beside_each_other_when_the_frame_had_no_room():
    """40 sessions hold two blocks 30 apart, never three: the draw refuses, it does not crowd."""
    with pytest.raises(prereg.DrawError, match="could be placed"):
        prereg.build_content(_one_stretch(40), [], list_size=4)


def test_list_c_blocks_in_a_tight_frame_were_not_thirty_sessions_apart():
    content = prereg.build_content(_one_stretch(75), [], list_size=4)
    order = [s.session.isoformat() for s in sorted(_one_stretch(75), key=lambda s: s.session)]
    starts = sorted(order.index(b["sessions"][0]) for b in content["lists"]["C"]["blocks"])
    assert len(starts) == 3
    assert all(b - a >= 30 for a, b in itertools.pairwise(starts)), starts


def test_the_list_c_numbers_were_changed():
    """Three blocks of 10 consecutive sessions (plan T2.3), 20 sessions of room between them."""
    assert (prereg.C_BLOCKS, prereg.C_BLOCK_SESSIONS, prereg.C_GAP_SESSIONS) == (3, 10, 20)
    assert (prereg.LIST_SIZE_AB, prereg.RV_WINDOW) == (80, 20)


def test_list_c_blocks_all_came_from_one_volatility_state():
    cells = [b["cell"] for b in CONTENT["lists"]["C"]["blocks"]]
    assert len({cell.split("|")[1] for cell in cells}) == 3, cells


def test_list_c_blocks_did_not_follow_the_months():
    """Three blocks over 9, 12, 12 and 8 months: the largest remainders are 2024, 2025, 2023."""
    years = sorted(int(b["cell"].split("|")[0]) for b in CONTENT["lists"]["C"]["blocks"])
    assert years == [2023, 2024, 2025]


def test_a_list_c_session_was_also_in_list_a_or_b():
    c = set(_sessions(CONTENT, "C"))
    assert len(c) == 30
    for name in ("A", "B"):
        assert c.isdisjoint(prereg.list_members(CONTENT, name, include_reserve=True))


# ================================================================ determinism, the hash
def test_the_same_inputs_gave_another_hash():
    again = prereg.build_content(frame(), [], list_size=80)
    assert again == CONTENT
    assert prereg.content_sha256(again) == prereg.content_sha256(CONTENT)
    assert len(prereg.content_sha256(CONTENT)) == 64


def test_the_hash_ignored_a_changed_list_a_changed_test_or_a_changed_rule():
    base = prereg.content_sha256(CONTENT)
    other_salt = prereg.build_content(FRAME, [], list_size=80, salt="another registration")
    assert prereg.content_sha256(other_salt) != base
    assert prereg.lists_sha256(other_salt) != prereg.lists_sha256(CONTENT)
    edited = {**CONTENT, "tests": {**CONTENT["tests"], "s6": {**CONTENT["tests"]["s6"],
                                                              "alpha_one_sided": 0.01}}}
    assert prereg.content_sha256(edited) != base
    assert prereg.tests_sha256(edited) != prereg.tests_sha256(CONTENT)
    assert prereg.lists_sha256(edited) == prereg.lists_sha256(CONTENT)
    with_rule = {**CONTENT, "rules": [{"rule_id": "x", "version": 1, "hash": "0" * 64}]}
    assert prereg.content_sha256(with_rule) != base


def test_a_float_that_moves_a_session_between_quartiles_changed_nothing_in_the_record():
    """Volatilities are rounded to 10 places before any cut: a change in the 14th place is not a
    change in the lists or the hash."""
    nudged = frame(vol=lambda d: round(rv_of(d), 10) + 1e-14)
    assert prereg.build_content(nudged, [], list_size=80) == CONTENT


def test_the_record_holds_no_time():
    """The hash is over what was registered, not when: a re-run on another day is the same
    registration (the time lives in the log line)."""
    assert "registered_at" not in CONTENT and "now" not in CONTENT


# ======================================================== the pinned small fixture
def test_the_pinned_fixture_moved():
    """A characterisation: 12-session lists over the synthetic frame. If this fails, the draw or
    the hash changed: a registered list can no longer be reproduced from the same frame."""
    small = prereg.build_content(FRAME, [], list_size=12)
    assert [d.isoformat() for d in _sessions(small, "C")][:3] == PINNED["c_first3"]
    assert [d.isoformat() for d in _sessions(small, "A")][:5] == PINNED["a_first5"]
    assert [d.isoformat() for d in _sessions(small, "B")][:5] == PINNED["b_first5"]
    assert prereg.content_sha256(small) == PINNED["sha256"]


PINNED = {
    "c_first3": ["2023-12-04", "2023-12-05", "2023-12-06"],
    "a_first5": ["2023-05-01", "2023-07-27", "2023-11-06", "2024-01-08", "2024-02-02"],
    "b_first5": ["2023-05-05", "2023-06-28", "2023-10-04", "2024-04-02", "2024-07-02"],
    "sha256": "879d6c4c4f4304227edce984f50c332b23dc910e251b76c01ee925ecc196a3b8",
}


# ================================================== per-rule statements (R3c-B4)
@pytest.fixture(scope="module")
def frozen(tmp_path_factory):
    return frozen_for_tests(tmp_path_factory.mktemp("frozen"))


def _rule(frozen, name="long_term@one_a_day", **exit_changes):
    raw = seed_rule(name)
    if exit_changes:                  # a changed exit no longer equals the strategy: no paper setting
        raw["paper_setting"] = None
    raw["exit"] = {**raw["exit"], **exit_changes}
    rule = sc.validate_rule(raw, frozen=frozen, dead_families=real_dead_families())
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    return rule


def test_an_overnight_holder_read_list_c_as_applicable(frozen):
    """A hold limit over 10 sessions leaves a lot open at a block's end: the statement is the
    plain one, word for word, and lists A and B (flat-by-15:40 rules only) say so too."""
    entry = prereg.rule_entry(_rule(frozen, overnight=True, max_hold_minutes=64800))
    assert entry["rule_type"] == "overnight_holder"
    assert entry["evidence"]["list_c"] == gates.OVERNIGHT_NO_LIST_C
    assert entry["evidence"]["list_c"].startswith("list C not applicable")
    assert entry["evidence"]["lists_a_b"].startswith("not applicable")
    assert entry["variance_floor_sd"] == gates.variance_floor_sd(overnight=True, max_open_lots=5)


def test_an_overnight_holder_inside_ten_days_lost_its_list_c(frozen):
    entry = prereg.rule_entry(_rule(frozen, overnight=True, max_hold_minutes=14400))
    assert entry["rule_type"] == "overnight_holder"
    assert entry["evidence"]["list_c"].startswith("applicable")
    assert entry["evidence"]["lists_a_b"].startswith("not applicable")


def test_a_rule_flat_by_the_close_lost_a_list(frozen):
    entry = prereg.rule_entry(_rule(frozen, "long_term@flat1540"))
    assert entry["rule_type"] == "flat_by_close"
    assert entry["evidence"]["lists_a_b"].startswith("applicable")
    assert entry["evidence"]["list_c"].startswith("applicable")


def test_a_control_was_registered_as_a_trial_with_a_test(frozen):
    entry = prereg.rule_entry(_rule(frozen, "long_term@base"))
    assert entry["counted_as_trial"] is False
    assert entry["evidence"]["lists_a_b"].startswith("none")


def test_a_rule_entry_dropped_the_hash_it_was_registered_under(frozen):
    rule = _rule(frozen)
    entry = prereg.rule_entry(rule)
    assert entry["hash"] == rule.rule_hash and len(entry["hash"]) == 64
    assert (entry["rule_id"], entry["version"]) == (rule.rule_id, rule.version)


# ============================================ the registered numbers are the code's numbers
def test_a_registered_number_was_typed_a_second_time():
    tests = CONTENT["tests"]
    assert tests["s6"]["alpha_one_sided"] == stats.S6_ALPHA_ONE_SIDED
    assert tests["s6"]["alpha_text"] == "0.05/14"
    assert tests["s6"]["judgements_cap"] == stats.S6_JUDGEMENTS == 14
    assert tests["s6"]["resamples"] == stats.S6_RESAMPLES
    assert tests["s6"]["look_at_exposure_sessions"] == {"1": 100, "2": 200}
    assert tests["s6"]["closed_lot_floor"] == gates.CLOSED_LOT_FLOOR == 30
    assert tests["s6"]["second_look_t"] == gates.SECOND_LOOK_T == 1.28
    assert tests["s6"]["list_c_purchase_when"] == "p at or below 0.05/14 or t at least 1.28"
    assert tests["s2"]["family_alpha"] == 0.10
    assert tests["s2"]["one_sided_z"] == gates.S2_Z == 1.83
    assert tests["s5"]["futility_at_exposure_sessions"] == gates.FUTILITY_AT == 50
    assert tests["s5"]["safety_net_from_exposure_session"] == stats.CS_MIN_OBSERVATIONS == 30
    assert tests["canary"]["seed"] == stage_engine.REGISTERED_CANARY_SEED
    assert tests["canary"]["max_false_passes_per_shape"] == stats.CANARY_MAX_FALSE_PASSES == 46


def test_the_s2_z_was_not_the_holm_threshold_of_three_rules():
    """1.83 is the first Holm step for 3 frozen rules at a family error of 0.10, one-sided."""
    from statistics import NormalDist
    assert round(NormalDist().inv_cdf(1 - Fraction(1, 10) / 3), 2) == gates.S2_Z
    assert CONTENT["tests"]["s2"]["max_frozen_rules"] == 3


def test_the_registered_tests_drifted_from_the_code_without_a_word(monkeypatch):
    assert prereg.drift_from_code(CONTENT) == []
    monkeypatch.setattr(gates, "SECOND_LOOK_T", 1.5)
    monkeypatch.setattr(stats, "S6_JUDGEMENTS", 20)
    drift = prereg.drift_from_code(CONTENT)
    assert any("second_look_t" in line and "1.28" in line and "1.5" in line for line in drift)
    assert any("judgements_cap" in line for line in drift)


def test_the_purchase_order_was_not_registered():
    order = {row["row"]: row for row in CONTENT["purchase_order"]}
    assert list(order) == ["1", "2", "3", "4", "all"]
    assert "0.05/14" in order["2"]["rule"] and "1.28" in order["2"]["rule"]
    assert "$0.12 a session or less" in order["3"]["rule"] and "26" in order["3"]["rule"]
    assert "100 guard" in order["all"]["counted_cost"]
    assert prereg.purchase_order() == CONTENT["purchase_order"]


def test_the_registered_futility_rule_was_left_to_the_code():
    futility = CONTENT["tests"]["s5"]["futility"]
    assert "mean session net" in futility and "at or below zero" in futility
    assert "50" in futility


# ============================================================================== time
def test_the_window_months_were_counted_by_hand():
    assert prereg.months_by_year(prereg.FRAME_FIRST, prereg.FRAME_LAST) == MONTHS
    assert (dt.date(2023, 4, 1), dt.date(2026, 8, 31)) == (prereg.FRAME_FIRST, prereg.FRAME_LAST)
    assert FIRST >= prereg.FRAME_FIRST and LAST <= prereg.FRAME_LAST


def test_the_two_header_only_definition_days_and_the_seen_block_are_named():
    assert dt.date(2024, 1, 16) in prereg.KNOWN_UNUSABLE
    assert dt.date(2024, 8, 5) in prereg.KNOWN_UNUSABLE
    assert (dt.date(2026, 8, 24), dt.date(2026, 11, 13)) == (prereg.SEEN_FIRST, prereg.SEEN_LAST)
