"""The pre-registration record and the purchase guard (LEARNING-LOOP T2.3, T2.4 row rules).

The record is append-only: a second registration never rewrites the first, a changed list, test,
draw or purchase order after the first purchase row is refused, and a purchase is refused unless a
record exists whose time is before the purchase. A purchase is stamped by the guard's own clock,
names a registered list, and never repeats a session. Every path is under ``tmp_path``; nothing is
written under ``~/.trading-bot``.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import inspect
import json
import threading
from itertools import count

import pytest

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.research import prereg, prereg_store
from tests._rule_prereg_support import frame, weekdays

T0 = dt.datetime(2026, 11, 18, 3, 0, tzinfo=dt.UTC)
FRAME = frame()
R1_DAYS = weekdays(dt.date(2026, 10, 12), dt.date(2026, 11, 13))
R4_DAYS = [dt.date(2026, 11, 16), dt.date(2026, 11, 17)]
CONTENT = prereg.build_content(FRAME, [], list_size=8, recent=R1_DAYS, drift=R4_DAYS)
OTHER = prereg.build_content(FRAME, [], list_size=8, salt="a second draw of the same frame",
                             recent=R1_DAYS, drift=R4_DAYS)
ROWS = prereg.frame_rows(FRAME)


def minutes(n: int) -> dt.timedelta:
    return dt.timedelta(minutes=n)


def at(n: int):
    """A clock that reads ``T0 + n minutes``: the guard's clock, replaced the one way a test may."""
    return lambda: T0 + minutes(n)


def lines(root):
    return (root / "preregistration" / "registrations.jsonl").read_bytes().splitlines(keepends=True)


def purchases(root):
    path = root / "preregistration" / "purchases.jsonl"
    return path.read_bytes().splitlines(keepends=True) if path.exists() else []


def block(content, index=0):
    """The 10 sessions of list C block ``index``: a block is bought whole."""
    return [dt.date.fromisoformat(iso) for iso in content["lists"]["C"]["blocks"][index]["sessions"]]


def buy(root, n=10, *, name="C", index=0, content=CONTENT, purpose="list C block", sessions=None):
    """Authorise one purchase at ``T0 + n minutes``: block ``index`` of list C, or session ``index``
    of any other list."""
    if sessions is None:
        sessions = block(content, index) if name == "C" else [
            prereg.list_sessions(content, name)[index]]
    return prereg_store.authorise_purchase(root, purpose=purpose, list_name=name,
                                           sessions=sessions, clock=at(n))


def check(root, n=10, *, name="C", index=0, content=CONTENT, sessions=None, purpose="list C block"):
    if sessions is None:
        sessions = block(content, index) if name == "C" else [
            prereg.list_sessions(content, name)[index]]
    return prereg_store.check_purchase(root, at=T0 + minutes(n), purpose=purpose, list_name=name,
                                       sessions=sessions)


def with_rules(content, *entries):
    return {**content, "rules": [*content["rules"], *entries]}


def rule_entry(name, version=1, hash_="a" * 64, **more):
    return {"rule_id": name, "version": version, "hash": hash_, **more}


# ================================================================== registering
def test_a_second_registration_rewrote_the_first(tmp_path):
    first = prereg_store.register(tmp_path, CONTENT, now=T0)
    before = lines(tmp_path)[0]
    second = prereg_store.register(tmp_path, OTHER, now=T0 + minutes(5))
    assert first.appended and second.appended
    assert [r.seq for r in prereg_store.read_registrations(tmp_path)] == [1, 2]
    assert lines(tmp_path)[0] == before
    assert len(lines(tmp_path)) == 2


def test_the_same_registration_twice_wrote_two_lines(tmp_path):
    one = prereg_store.register(tmp_path, CONTENT, now=T0)
    two = prereg_store.register(tmp_path, CONTENT, now=T0 + minutes(9))
    assert one.appended and not two.appended
    assert two.registration.seq == 1 and two.registration.registered_at == T0
    assert len(lines(tmp_path)) == 1


def test_a_registration_line_carried_a_hash_it_did_not_have(tmp_path):
    done = prereg_store.register(tmp_path, CONTENT, now=T0)
    assert done.registration.content_sha256 == prereg.content_sha256(CONTENT)
    assert done.registration.lists_sha256 == prereg.lists_sha256(CONTENT)
    assert done.registration.tests_sha256 == prereg.tests_sha256(CONTENT)
    line = json.loads(lines(tmp_path)[0])
    assert line["seq"] == 1 and line["registered_at"] == T0.isoformat()
    assert line["content_sha256"] == prereg.content_sha256(CONTENT)
    assert line["prev_sha256"] == "0" * 64 and line["content"] == CONTENT
    assert done.registration.line_sha256 == hashlib.sha256(
        lines(tmp_path)[0].rstrip(b"\n")).hexdigest()


def test_a_naive_registration_time_was_stamped_into_the_record(tmp_path):
    with pytest.raises(ValueError, match="timezone"):
        prereg_store.register(tmp_path, CONTENT, now=dt.datetime(2026, 11, 18, 3, 0))
    assert not (tmp_path / "preregistration").exists()


def test_a_registration_time_went_backwards(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    with pytest.raises(prereg_store.PreregistrationError, match="earlier than"):
        prereg_store.register(tmp_path, OTHER, now=T0 - minutes(1))
    assert len(lines(tmp_path)) == 1


def test_a_record_with_no_lists_was_registered(tmp_path):
    bad = {k: v for k, v in CONTENT.items() if k != "lists"}
    with pytest.raises(prereg_store.PreregistrationError, match="lists"):
        prereg_store.register(tmp_path, bad, now=T0)
    assert not (tmp_path / "preregistration").exists()


# ===================================================== the lock after the first purchase
def test_a_changed_list_after_the_first_purchase_row_was_accepted(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 10)
    before = lines(tmp_path)
    with pytest.raises(prereg_store.ListsLocked, match="purchase") as raised:
        prereg_store.register(tmp_path, OTHER, now=T0 + minutes(20))
    assert "lists" in str(raised.value) and "list C block" in str(raised.value)
    assert lines(tmp_path) == before


def test_a_correction_before_any_purchase_overwrote_the_first_registration(tmp_path):
    """Nothing was bought: the correction is kept beside the first, and the first stays."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    done = prereg_store.register(tmp_path, OTHER, now=T0 + minutes(20))
    assert done.appended and done.registration.seq == 2
    assert len(lines(tmp_path)) == 2


def test_a_changed_test_after_the_first_purchase_row_was_accepted(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 10)
    looser = {**CONTENT, "tests": {**CONTENT["tests"], "s6": {**CONTENT["tests"]["s6"],
                                                             "alpha_one_sided": 0.05}}}
    with pytest.raises(prereg_store.ListsLocked, match="tests"):
        prereg_store.register(tmp_path, looser, now=T0 + minutes(20))
    assert len(lines(tmp_path)) == 1


def _edited(path, value):
    """``CONTENT`` with the nested ``path`` (a tuple of keys) set to ``value``."""
    out = copy.deepcopy(CONTENT)
    node = out
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return out


@pytest.mark.parametrize("path,word", [
    (("draw", "replacement"), "draw"),
    (("draw", "list_c_variants", "default"), "draw"),
    (("purchase_order", 2, "rule"), "purchase_order"),
    (("frame", "volatility"), "frame"),
    (("frame", "tape_use"), "frame"),
    (("quoted_from_plan", 0), "quoted_from_plan"),
    (("not_claimed", 0), "not_claimed"),
])
def test_a_changed_draw_or_purchase_order_after_the_first_purchase_row_was_accepted(
        tmp_path, path, word):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 10)
    edited = _edited(path, "bought at any price")
    with pytest.raises(prereg_store.ListsLocked, match=word):
        prereg_store.register(tmp_path, edited, now=T0 + minutes(20))
    assert prereg_store.plan(tmp_path, edited).kind == "refused"
    assert len(lines(tmp_path)) == 1


def test_a_changed_draw_before_any_purchase_was_refused(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    done = prereg_store.register(tmp_path, _edited(("draw", "replacement"), "another rule"),
                                 now=T0 + minutes(5))
    assert done.appended


def test_a_new_tape_file_after_the_first_purchase_row_locked_the_rules(tmp_path):
    """The record of which tape files were read is not part of the lock: a later registration that
    adds a rule is built from a frame the tape may have grown under."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 10)
    grown = _edited(("frame", "source"), {"tape_files": [{"name": "newer.bin"}]})
    grown = with_rules(grown, rule_entry("r1"))
    done = prereg_store.register(tmp_path, grown, now=T0 + minutes(20))
    assert done.appended and done.registration.seq == 2


def test_a_rule_version_vanished_from_a_later_registration(tmp_path):
    prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1")), now=T0)
    buy(tmp_path, 10)
    with pytest.raises(prereg_store.ListsLocked, match="r1"):
        prereg_store.register(tmp_path, CONTENT, now=T0 + minutes(20))
    with pytest.raises(prereg_store.ListsLocked, match="r1"):
        prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1", hash_="b" * 64)),
                              now=T0 + minutes(20))
    assert len(lines(tmp_path)) == 1


def test_a_new_rule_registered_after_the_first_purchase_was_refused(tmp_path):
    """A rule registered later is a new entry; the lists and the tests it is judged by do not move."""
    prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1")), now=T0)
    buy(tmp_path, 10)
    done = prereg_store.register(
        tmp_path, with_rules(CONTENT, rule_entry("r1"), rule_entry("r2")), now=T0 + minutes(20))
    assert done.appended and done.registration.seq == 2


ENTRY = {"rule_type": "flat_by_close", "max_hold_minutes": 370, "max_open_lots": 5,
         "variance_floor_sd": 250.0, "counted_as_trial": True,
         "evidence": {"lists_a_b": "applicable: single sessions", "list_c": "applicable: blocks"},
         "list_c_choice": {"variant": "blocks", "chosen_by": "default as built", "words": None}}


@pytest.mark.parametrize("field,value", [
    ("evidence", {"lists_a_b": "not applicable: say nothing", "list_c": "applicable: blocks"}),
    ("rule_type", "overnight_holder"),
    ("max_hold_minutes", 64800),
    ("variance_floor_sd", 1.0),
    ("counted_as_trial", False),
    ("a_field_the_entry_never_had", "added"),
])
def test_a_registered_rule_entry_changed_after_the_first_purchase_row_with_its_hash_the_same(
        tmp_path, field, value):
    """The lock covers the whole entry, not only its hash: the same hash with another statement of
    which lists apply to the rule is a rule judged on other terms than the ones registered."""
    prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1", **ENTRY)), now=T0)
    buy(tmp_path, 10)
    edited = with_rules(CONTENT, rule_entry("r1", **{**ENTRY, field: value}))
    with pytest.raises(prereg_store.ListsLocked, match="rule entry of r1 v1"):
        prereg_store.register(tmp_path, edited, now=T0 + minutes(20))
    assert prereg_store.plan(tmp_path, edited).kind == "refused"
    assert len(lines(tmp_path)) == 1


def test_a_registered_rule_entry_lost_a_field_after_the_first_purchase_row(tmp_path):
    prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1", **ENTRY)), now=T0)
    buy(tmp_path, 10)
    thinner = with_rules(CONTENT, rule_entry("r1", **{k: v for k, v in ENTRY.items()
                                                     if k != "evidence"}))
    with pytest.raises(prereg_store.ListsLocked, match="rule entry of r1 v1"):
        prereg_store.register(tmp_path, thinner, now=T0 + minutes(20))


def test_a_rule_entry_was_changed_before_any_purchase_row_and_refused(tmp_path):
    """Before a purchase a correction is a correction, whatever field it changes."""
    prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1", **ENTRY)), now=T0)
    done = prereg_store.register(
        tmp_path, with_rules(CONTENT, rule_entry("r1", **{**ENTRY, "rule_type": "overnight_holder"})),
        now=T0 + minutes(5))
    assert done.appended


def test_a_new_rule_added_beside_an_unchanged_one_after_the_first_purchase_row_was_refused(
        tmp_path):
    prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1", **ENTRY)), now=T0)
    buy(tmp_path, 10)
    done = prereg_store.register(
        tmp_path, with_rules(CONTENT, rule_entry("r1", **ENTRY), rule_entry("r2", **ENTRY)),
        now=T0 + minutes(20))
    assert done.appended and done.registration.seq == 2


def test_the_list_c_choice_moved_after_list_c_was_bought(tmp_path):
    """The operator may choose singles for a rule before row 2 (list C) is bought. Once a list C
    session is authorised the choice is fixed; a purchase of list A does not fix it."""
    blocks = {"variant": "blocks", "chosen_by": "default as built", "words": None}
    singles = {"variant": "singles", "chosen_by": "the operator", "words": "use singles"}
    base = with_rules(CONTENT, rule_entry("r1", list_c_choice=blocks))
    chose = with_rules(CONTENT, rule_entry("r1", list_c_choice=singles))
    prereg_store.register(tmp_path, base, now=T0)
    buy(tmp_path, 10, name="A")
    done = prereg_store.register(tmp_path, chose, now=T0 + minutes(15))
    assert done.appended                                         # a list A row did not fix it
    buy(tmp_path, 20, name="C-singles", index=0)
    with pytest.raises(prereg_store.ListsLocked, match="r1"):
        prereg_store.register(tmp_path, base, now=T0 + minutes(30))
    assert len(lines(tmp_path)) == 2


def test_the_plan_said_it_would_write_what_the_lock_then_refused(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    assert prereg_store.plan(tmp_path, OTHER).kind == "append"
    assert prereg_store.plan(tmp_path, CONTENT).kind == "identical"
    buy(tmp_path, 10)
    refused = prereg_store.plan(tmp_path, OTHER)
    assert refused.kind == "refused" and "purchase" in refused.reason
    assert len(lines(tmp_path)) == 1                        # a plan writes nothing


@pytest.mark.parametrize("change", [
    lambda lists: lists["B"]["by_cell"].update({next(iter(lists["B"]["by_cell"])): ["2023-04-03"]}),
    lambda lists: lists["C"]["blocks"][0].update({"cell": "2099|Q1"}),
    lambda lists: lists["C"]["singles"]["by_cell"].update(
        {next(iter(lists["C"]["singles"]["by_cell"])): ["2023-04-03"]}),
    lambda lists: lists.update({"R4": ["2026-11-18"]}),
], ids=["list B", "list C blocks", "list C singles", "list R4"])
def test_one_list_changed_alone_after_a_purchase_was_accepted(tmp_path, change):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 10)
    lists = copy.deepcopy(CONTENT["lists"])
    change(lists)
    with pytest.raises(prereg_store.ListsLocked, match="lists"):
        prereg_store.register(tmp_path, {**CONTENT, "lists": lists}, now=T0 + minutes(20))
    assert len(lines(tmp_path)) == 1


# ============================================================== the purchase guard
def test_a_purchase_was_allowed_with_no_registration(tmp_path):
    with pytest.raises(prereg_store.PreregistrationMissing, match="no pre-registration") as raised:
        check(tmp_path, 0)
    assert "register" in str(raised.value)
    assert not (tmp_path / "preregistration").exists()      # looking creates nothing


def test_a_purchase_at_or_before_the_registration_time_was_allowed(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    for n in (-5, 0):
        with pytest.raises(prereg_store.PreregistrationMissing, match="not before") as raised:
            check(tmp_path, n)
        assert T0.isoformat() in str(raised.value)
        assert (T0 + minutes(n)).isoformat() in str(raised.value)
    assert prereg_store.check_purchase(
        tmp_path, at=T0 + dt.timedelta(microseconds=1), purpose="p", list_name="C",
        sessions=block(CONTENT)).seq == 1


def test_a_naive_purchase_time_was_taken_as_utc(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    with pytest.raises(ValueError, match="timezone"):
        prereg_store.check_purchase(
            tmp_path, at=dt.datetime(2026, 11, 19, 3, 0), purpose="x", list_name="C",
            sessions=block(CONTENT))
    with pytest.raises(ValueError, match="timezone"):
        prereg_store.authorise_purchase(
            tmp_path, purpose="x", list_name="C", sessions=block(CONTENT),
            clock=lambda: dt.datetime(2026, 11, 19, 3, 0))


def test_a_purchase_before_a_later_registration_used_the_later_lists(tmp_path):
    """The lists in force at a (read-only) check are the newest registered BEFORE it."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.register(tmp_path, OTHER, now=T0 + minutes(60))
    in_other = prereg.list_members(OTHER, "A", include_reserve=True)
    in_content = prereg.list_members(CONTENT, "A", include_reserve=True)
    day_a = next(d for d in prereg.list_sessions(CONTENT, "A") if d not in in_other)
    day_b = next(d for d in prereg.list_sessions(OTHER, "A") if d not in in_content)
    before_second = 30
    assert check(tmp_path, before_second, name="A", sessions=[day_a]).seq == 1
    with pytest.raises(prereg_store.NotPreregistered):
        check(tmp_path, before_second, name="A", sessions=[day_b])
    assert check(tmp_path, 90, name="A", sessions=[day_b]).seq == 2


def test_a_purchase_for_a_session_not_on_the_list_was_allowed(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    a = prereg.list_sessions(CONTENT, "A")
    b = prereg.list_sessions(CONTENT, "B")
    c = prereg.list_sessions(CONTENT, "C")
    s = prereg.list_sessions(CONTENT, "C-singles")
    assert check(tmp_path, 10, name="A", sessions=a[:3]).seq == 1
    assert check(tmp_path, 10, name="C", sessions=c).seq == 1
    assert check(tmp_path, 10, name="C-singles", sessions=s).seq == 1
    assert check(tmp_path, 10, name="R1", sessions=R1_DAYS).seq == 1
    assert check(tmp_path, 10, name="R4", sessions=R4_DAYS).seq == 1
    for name, wrong in (("A", b[:1]), ("B", a[:1]), ("A", c[:1]), ("C", a[:1]), ("C", s[:1]),
                        ("C-singles", c[:1]), ("R1", R4_DAYS[:1]), ("R4", R1_DAYS[:1])):
        with pytest.raises(prereg_store.NotPreregistered, match=wrong[0].isoformat()):
            check(tmp_path, 10, name=name, sessions=wrong)
    with pytest.raises(prereg_store.NotPreregistered, match="2020-03-16"):
        check(tmp_path, 10, name="A", sessions=[dt.date(2020, 3, 16)])


def test_a_part_of_a_list_c_block_was_bought(tmp_path):
    """A block is ten consecutive sessions bought as one: lots carried across it are what list C
    tests, and a block bought in part is no block."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    whole = block(CONTENT, 0)
    for part in (whole[:2], whole[:9], whole[1:], [whole[0], whole[-1]]):
        with pytest.raises(prereg_store.PurchaseRefused, match="a block at a time") as raised:
            check(tmp_path, 10, name="C", sessions=part)
        assert whole[0].isoformat() in str(raised.value) and whole[-1].isoformat() in str(
            raised.value)
        with pytest.raises(prereg_store.PurchaseRefused, match="a block at a time"):
            buy(tmp_path, 10, name="C", sessions=part)
    assert purchases(tmp_path) == []
    assert check(tmp_path, 10, name="C", sessions=whole).seq == 1
    two = [*block(CONTENT, 0), *block(CONTENT, 1)]
    assert buy(tmp_path, 11, name="C", sessions=two).seq == 1            # two whole blocks in one go


def test_a_block_was_bought_whole_and_a_session_of_it_again(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 10, index=0)
    with pytest.raises(prereg_store.PurchaseRefused, match="already authorised in purchase row 1"):
        buy(tmp_path, 11, name="C", sessions=block(CONTENT, 0)[:3])


def test_a_session_of_list_c_singles_was_held_to_a_block(tmp_path):
    """Singles are single sessions: the whole-block rule is list C's blocks only."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    assert buy(tmp_path, 10, name="C-singles", index=0).seq == 1


def test_a_reserve_session_was_refused_as_if_it_were_off_the_list(tmp_path):
    """A replacement is the next session of the same cell and half in key order: it is registered
    too."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    reserve = sorted(prereg.list_members(CONTENT, "A", include_reserve=True)
                     - set(prereg.list_sessions(CONTENT, "A")))
    assert reserve, "the fixture has no reserve"
    assert check(tmp_path, 1, name="A", sessions=reserve[:1]).seq == 1


def test_a_purchase_named_no_list_was_checked_against_nothing(tmp_path):
    """Rows 1 and 4 have registered lists too (R1, R4): a purchase with no list is no purchase."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    some = [dt.date(2024, 1, 2)]
    with pytest.raises(ValueError, match="must name its list"):
        prereg_store.check_purchase(tmp_path, at=T0 + minutes(1), purpose="x", list_name=None,
                                    sessions=some)
    with pytest.raises(ValueError, match="must name its list"):
        prereg_store.authorise_purchase(tmp_path, purpose="x", list_name=None, sessions=some,
                                        clock=at(1))
    assert purchases(tmp_path) == []


def test_a_purchase_for_a_list_named_no_sessions_was_checked_against_nothing(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    with pytest.raises(ValueError, match="must name its sessions"):
        prereg_store.check_purchase(tmp_path, at=T0 + minutes(1), purpose="x", list_name="A",
                                    sessions=[])
    with pytest.raises(ValueError, match="must name its sessions"):
        prereg_store.authorise_purchase(tmp_path, purpose="x", list_name="A", sessions=[],
                                        clock=at(1))
    assert purchases(tmp_path) == []


def test_a_list_that_does_not_exist_was_accepted(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    with pytest.raises(ValueError, match="list must be"):
        prereg_store.check_purchase(tmp_path, at=T0 + minutes(1), purpose="x", list_name="D",
                                    sessions=[dt.date(2024, 1, 2)])


def test_the_guard_wrote_a_row_when_it_refused(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    with pytest.raises(prereg_store.PurchaseRefused):
        buy(tmp_path, -1)
    with pytest.raises(prereg_store.PurchaseRefused):
        prereg_store.authorise_purchase(
            tmp_path, purpose="x", list_name="A", sessions=[dt.date(2020, 3, 16)], clock=at(1))
    assert purchases(tmp_path) == []


def test_an_authorised_purchase_left_no_row_in_the_log(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    c = prereg.list_sessions(CONTENT, "C")[:10]
    row = prereg_store.authorise_purchase(
        tmp_path, purpose="list C, block 1", list_name="C", sessions=c, clock=at(5))
    assert row.seq == 1 and row.registration_seq == 1
    first = prereg_store.first_purchase(tmp_path)
    assert first is not None and first.at == T0 + minutes(5) and first.purpose == "list C, block 1"
    stored = json.loads(purchases(tmp_path)[0])
    assert stored["sessions"] == [d.isoformat() for d in c]
    assert stored["registration_sha256"] == prereg.content_sha256(CONTENT)
    assert stored["list"] == "C"


def test_no_purchase_row_was_found_where_none_exists(tmp_path):
    assert prereg_store.first_purchase(tmp_path) is None
    prereg_store.register(tmp_path, CONTENT, now=T0)
    assert prereg_store.first_purchase(tmp_path) is None


# ================================================ the guard's own clock (F2) and repeats (F7)
def test_a_purchase_took_the_time_it_was_given():
    """``at`` is not an argument of the authorising call: the clock is the guard's. A test may
    replace the clock, which is a named keyword and says so."""
    params = inspect.signature(prereg_store.authorise_purchase).parameters
    assert "at" not in params and "clock" in params
    assert "TEST ONLY" in (prereg_store.authorise_purchase.__doc__ or "")


def test_the_guard_read_a_clock_that_was_not_the_machines(tmp_path, monkeypatch):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    monkeypatch.setattr(prereg_store, "_utc_now", lambda: T0 + minutes(77))
    row = prereg_store.authorise_purchase(
        tmp_path, purpose="x", list_name="C", sessions=block(CONTENT))
    assert row.at == T0 + minutes(77)


def test_a_purchase_backdated_before_a_later_registration_was_authorised(tmp_path):
    """A purchase stamped 30 minutes in, after a second registration at 60, would have relied on
    the first registration's lists after they were replaced."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.register(tmp_path, OTHER, now=T0 + minutes(60))
    in_other = prereg.list_members(OTHER, "A", include_reserve=True)
    old_only = next(d for d in prereg.list_sessions(CONTENT, "A") if d not in in_other)
    with pytest.raises(prereg_store.PurchaseRefused, match="earlier than registration 2"):
        prereg_store.authorise_purchase(tmp_path, purpose="backdated", list_name="A",
                                        sessions=[old_only], clock=at(30))
    assert purchases(tmp_path) == []
    # and at the registration instant itself
    with pytest.raises(prereg_store.PurchaseRefused):
        prereg_store.authorise_purchase(tmp_path, purpose="same instant", list_name="A",
                                        sessions=[old_only], clock=at(60))


def test_a_purchase_row_was_dated_before_the_row_before_it(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 10, index=0)
    with pytest.raises(prereg_store.PurchaseRefused, match="earlier than purchase row 1"):
        buy(tmp_path, 5, index=1)
    assert len(purchases(tmp_path)) == 1


def test_the_same_session_was_authorised_twice(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 10, index=0)
    with pytest.raises(prereg_store.PurchaseRefused, match="already authorised in purchase row 1"):
        buy(tmp_path, 11, index=0)
    with pytest.raises(prereg_store.PurchaseRefused, match="already authorised"):
        check(tmp_path, 12, index=0)                     # the read-only look says it too
    assert len(purchases(tmp_path)) == 1
    assert buy(tmp_path, 12, index=1).seq == 2


def test_a_session_authorised_two_rows_earlier_was_authorised_again(tmp_path):
    """The repeat is looked up in every earlier row, not only the last."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 10, index=0)                                  # row 1: block 0
    buy(tmp_path, 11, name="A", index=0)                        # row 2
    buy(tmp_path, 12, name="A", index=1)                        # row 3
    with pytest.raises(prereg_store.PurchaseRefused, match="already authorised in purchase row 1"):
        buy(tmp_path, 13, name="C", sessions=block(CONTENT, 0))
    with pytest.raises(prereg_store.PurchaseRefused, match="already authorised in purchase row 2"):
        buy(tmp_path, 13, name="A", index=0)
    with pytest.raises(prereg_store.PurchaseRefused, match="already authorised in purchase row 2"):
        check(tmp_path, 14, name="A", index=0)
    assert len(purchases(tmp_path)) == 3


def test_a_blank_purpose_was_authorised(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    for blank in ("", "   ", "\n\t"):
        with pytest.raises(ValueError, match="stated purpose"):
            buy(tmp_path, 10, purpose=blank)
        with pytest.raises(ValueError, match="stated purpose"):
            check(tmp_path, 10, purpose=blank)
    assert purchases(tmp_path) == []


def test_a_session_was_named_twice_in_one_purchase(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    day = prereg.list_sessions(CONTENT, "C")[0]
    with pytest.raises(prereg_store.PurchaseRefused, match="twice"):
        buy(tmp_path, 10, sessions=[day, day])
    assert purchases(tmp_path) == []


def test_a_reserve_was_bought_before_the_session_it_replaces_was_tried(tmp_path):
    """Not enforced and not claimed: the guard says only that a reserve session is on the list.
    A replacement is the purchase task's own outcome-blind step."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    reserve = sorted(prereg.list_members(CONTENT, "A", include_reserve=True)
                     - set(prereg.list_sessions(CONTENT, "A")))
    assert buy(tmp_path, 10, name="A", sessions=reserve[:2]).seq == 1


# ======================================================== no folder unless something was kept (F9)
def test_a_refused_purchase_created_the_loops_folder(tmp_path):
    root = tmp_path / "rule_loop"
    with pytest.raises(prereg_store.PreregistrationMissing):
        prereg_store.authorise_purchase(
            root, purpose="x", list_name="C", sessions=block(CONTENT), clock=at(10))
    assert not root.exists()
    prereg_store.register(root, CONTENT, now=T0)
    with pytest.raises(prereg_store.PurchaseRefused):
        buy(root, -3)
    assert sorted(p.name for p in (root / "preregistration").iterdir()) == [
        ".lock", "registrations.jsonl"]


def test_a_refused_first_registration_created_the_loops_folder(tmp_path):
    root = tmp_path / "rule_loop"
    for bad in ({k: v for k, v in CONTENT.items() if k != "tests"}, {}):
        with pytest.raises(prereg_store.PreregistrationError):
            prereg_store.register(root, bad, now=T0)
    with pytest.raises(prereg_store.PreregistrationError, match="do not hash"):
        prereg_store.register(root, CONTENT, now=T0, frame_rows=[["2024-01-02", 0.5, None]])
    assert not root.exists()


# ================================================================== a hand-edited record
def _edit(root, transform):
    path = root / "preregistration" / "registrations.jsonl"
    path.write_bytes(transform(path.read_bytes()))


def test_a_hand_edited_registration_was_trusted(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    first = prereg.list_sessions(CONTENT, "A")[0].isoformat()
    _edit(tmp_path, lambda data: data.replace(first.encode(), b"2023-04-04", 1))
    with pytest.raises(prereg_store.PreregistrationDamaged, match="content"):
        prereg_store.read_registrations(tmp_path)
    with pytest.raises(prereg_store.PreregistrationDamaged):
        check(tmp_path, 5)
    with pytest.raises(prereg_store.PreregistrationDamaged):
        prereg_store.register(tmp_path, OTHER, now=T0 + minutes(5))


def test_a_deleted_first_line_was_not_noticed(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.register(tmp_path, OTHER, now=T0 + minutes(5))
    _edit(tmp_path, lambda data: data.splitlines(keepends=True)[1])
    with pytest.raises(prereg_store.PreregistrationDamaged, match="seq"):
        prereg_store.read_registrations(tmp_path)


def test_a_swapped_pair_of_lines_was_not_noticed(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.register(tmp_path, OTHER, now=T0 + minutes(5))
    _edit(tmp_path, lambda data: b"".join(reversed(data.splitlines(keepends=True))))
    with pytest.raises(prereg_store.PreregistrationDamaged):
        prereg_store.read_registrations(tmp_path)


def test_a_forged_first_line_did_not_break_the_chain_of_the_second(tmp_path):
    """A whole-line rewrite: the chain hashes every line's bytes, so line 2 no longer follows 1."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.register(tmp_path, OTHER, now=T0 + minutes(5))
    first = json.loads(lines(tmp_path)[0])
    first["registered_at"] = (T0 - minutes(500)).isoformat()
    forged = (prereg_store.canonical_line(first) + "\n").encode()
    _edit(tmp_path, lambda data: forged + data.splitlines(keepends=True)[1])
    with pytest.raises(prereg_store.PreregistrationDamaged, match=r"chain|follow"):
        prereg_store.read_registrations(tmp_path)


def test_the_newest_registration_was_rewritten_whole_and_nothing_saw_it(tmp_path):
    """A line is protected by the line AFTER it. The newest registration has none until a purchase
    row relies on it: that row carries the hash of the line it relied on."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.register(tmp_path, OTHER, now=T0 + minutes(5))
    forged = json.loads(lines(tmp_path)[1])
    forged["registered_at"] = (T0 + minutes(1)).isoformat()
    forged_line = (prereg_store.canonical_line(forged) + "\n").encode()
    original = lines(tmp_path)[1]
    _edit(tmp_path, lambda data: data.splitlines(keepends=True)[0] + forged_line)
    assert [r.seq for r in prereg_store.read_registrations(tmp_path)] == [1, 2]     # the limit, said
    _edit(tmp_path, lambda data: data.splitlines(keepends=True)[0] + original)
    buy(tmp_path, 10, content=OTHER)
    _edit(tmp_path, lambda data: data.splitlines(keepends=True)[0] + forged_line)
    with pytest.raises(prereg_store.PreregistrationDamaged, match="line it relied on"):
        prereg_store.read_purchases(tmp_path)
    with pytest.raises(prereg_store.PreregistrationDamaged):
        prereg_store.register(tmp_path, with_rules(OTHER, rule_entry("r1")), now=T0 + minutes(40))


def test_a_torn_last_line_was_read_as_a_registration(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    _edit(tmp_path, lambda data: data[:-1])
    with pytest.raises(prereg_store.PreregistrationDamaged, match="torn"):
        prereg_store.read_registrations(tmp_path)


def test_a_repeated_key_in_a_registration_was_read_as_the_last_one(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    _edit(tmp_path, lambda data: data.replace(b'"seq":1', b'"seq":1,"seq":1', 1))
    with pytest.raises(prereg_store.PreregistrationDamaged):
        prereg_store.read_registrations(tmp_path)


def _edit_purchases(root, transform):
    path = root / "preregistration" / "purchases.jsonl"
    path.write_bytes(transform(path.read_bytes()))


def test_a_hand_edited_purchase_row_was_trusted(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 5, index=0)
    buy(tmp_path, 6, index=1)
    _edit_purchases(tmp_path, lambda data: data.splitlines(keepends=True)[1])   # row 1 deleted
    with pytest.raises(prereg_store.PreregistrationDamaged, match="seq"):
        prereg_store.first_purchase(tmp_path)
    with pytest.raises(prereg_store.PreregistrationDamaged):
        prereg_store.register(tmp_path, OTHER, now=T0 + minutes(20))


def test_a_purchase_row_was_rewritten_inside_the_log(tmp_path):
    """Each row carries the hash of the row before it: a changed middle row breaks the chain."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    for n in range(3):
        buy(tmp_path, 5 + n, index=n)
    rows = purchases(tmp_path)
    middle = json.loads(rows[1])
    middle["purpose"] = "something else"
    _edit_purchases(tmp_path, lambda data: rows[0] + (
        prereg_store.canonical_line(middle) + "\n").encode() + rows[2])
    with pytest.raises(prereg_store.PreregistrationDamaged, match=r"chain|follow"):
        prereg_store.read_purchases(tmp_path)


def test_a_purchase_row_carried_no_hash_of_the_row_before(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    first = buy(tmp_path, 5, index=0)
    second = buy(tmp_path, 6, index=1)
    rows = purchases(tmp_path)
    assert first.prev_sha256 == prereg_store.GENESIS
    assert first.line_sha256 == hashlib.sha256(rows[0].rstrip(b"\n")).hexdigest()
    assert second.prev_sha256 == first.line_sha256
    stored = json.loads(rows[1])
    assert stored["prev_sha256"] == first.line_sha256
    assert stored["registration_line_sha256"] == prereg_store.read_registrations(
        tmp_path)[0].line_sha256


def test_a_cut_purchase_log_tail_was_noticed_without_an_outside_copy(tmp_path):
    """The limit, pinned: a purchase log cut back to an earlier row reads as a valid shorter log.
    Only a copy kept outside this folder (the line hash printed at ``--record``, committed to git)
    can show the cut."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 5, index=0)
    buy(tmp_path, 6, index=1)
    _edit_purchases(tmp_path, lambda data: data.splitlines(keepends=True)[0])
    assert [r.seq for r in prereg_store.read_purchases(tmp_path)] == [1]


def test_a_purchase_row_relied_on_a_registration_that_does_not_exist(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 5)
    row = json.loads(purchases(tmp_path)[0])
    row["registration_seq"] = 4
    _edit_purchases(tmp_path, lambda data: (prereg_store.canonical_line(row) + "\n").encode())
    with pytest.raises(prereg_store.PreregistrationDamaged, match="relied on registration 4"):
        prereg_store.read_purchases(tmp_path)


def test_purchase_rows_went_back_in_time(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 5, index=0)
    buy(tmp_path, 9, index=1)
    rows = purchases(tmp_path)
    second = json.loads(rows[1])
    second["at"] = (T0 + minutes(2)).isoformat()
    _edit_purchases(tmp_path, lambda data: rows[0] + (
        prereg_store.canonical_line(second) + "\n").encode())
    with pytest.raises(prereg_store.PreregistrationDamaged, match="dated before"):
        prereg_store.read_purchases(tmp_path)


# =============================================== the frame rows and the verify step (F8)
def test_the_frame_rows_were_not_kept_where_they_could_be_checked(tmp_path):
    done = prereg_store.register(tmp_path, CONTENT, now=T0, frame_rows=ROWS)
    digest = CONTENT["frame"]["digest"]
    path = tmp_path / "preregistration" / prereg_store.frame_file_name(digest)
    assert path.name == f"frame-{digest}.json" and done.appended
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert json.loads(path.read_text()) == json.loads(sc.canonical_json(ROWS))
    assert not path.stat().st_mode & 0o222                       # read-only
    again = prereg_store.register(tmp_path, OTHER, now=T0 + minutes(5), frame_rows=ROWS)
    assert again.appended and sorted(p.name for p in path.parent.iterdir()) == sorted(
        [".lock", "registrations.jsonl", path.name])


def test_a_frame_file_that_differs_was_overwritten(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0, frame_rows=ROWS)
    path = tmp_path / "preregistration" / prereg_store.frame_file_name(CONTENT["frame"]["digest"])
    path.chmod(0o644)
    path.write_text("[]")
    with pytest.raises(prereg_store.PreregistrationDamaged, match="frame file"):
        prereg_store.register(tmp_path, OTHER, now=T0 + minutes(5), frame_rows=ROWS)


def test_the_verify_step_passed_a_record_it_could_not_reproduce(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0, frame_rows=ROWS)
    result = prereg_store.verify(tmp_path)
    assert result.problems == [] and result.registrations == 1 and result.drift == []


def test_the_verify_step_passed_a_record_with_no_frame_file(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    result = prereg_store.verify(tmp_path)
    assert any("no frame file" in p for p in result.problems)


def test_the_verify_step_passed_a_frame_file_edited_after_the_fact(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0, frame_rows=ROWS)
    path = tmp_path / "preregistration" / prereg_store.frame_file_name(CONTENT["frame"]["digest"])
    path.chmod(0o644)
    path.write_text(path.read_text().replace("0.", "9.", 1))
    result = prereg_store.verify(tmp_path)
    assert any("sha256" in p for p in result.problems)


def test_the_verify_step_passed_lists_that_do_not_follow_from_the_frame(tmp_path):
    """A registration whose lists were not drawn from its own frame rows."""
    forged = {**CONTENT, "lists": OTHER["lists"]}
    prereg_store.register(tmp_path, forged, now=T0, frame_rows=ROWS)
    result = prereg_store.verify(tmp_path)
    assert any("lists do not follow" in p for p in result.problems)


def test_the_verify_step_said_nothing_about_a_gate_that_moved(tmp_path, monkeypatch):
    from tbot.shadow_learning.rules.research import gates
    prereg_store.register(tmp_path, CONTENT, now=T0, frame_rows=ROWS)
    monkeypatch.setattr(gates, "SECOND_LOOK_T", 1.5)
    result = prereg_store.verify(tmp_path)
    assert result.problems == [] and any("second_look_t" in line for line in result.drift)


def test_the_verify_step_read_a_damaged_record_as_empty(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0, frame_rows=ROWS)
    _edit(tmp_path, lambda data: data[:-1])
    with pytest.raises(prereg_store.PreregistrationDamaged):
        prereg_store.verify(tmp_path)
    empty = prereg_store.verify(tmp_path / "nothing_here")
    assert empty.registrations == 0 and any("no registration" in p for p in empty.problems)


# ======================================================================== the folder
def test_the_record_left_files_beside_its_own_folder(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    buy(tmp_path, 5)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["preregistration"]
    assert sorted(p.name for p in (tmp_path / "preregistration").iterdir()) == [
        ".lock", "purchases.jsonl", "registrations.jsonl"]


def test_a_read_only_look_created_the_loops_folder(tmp_path):
    root = tmp_path / "rule_loop"
    assert prereg_store.read_registrations(root) == []
    assert prereg_store.first_purchase(root) is None
    assert prereg_store.plan(root, CONTENT).kind == "append"
    assert prereg_store.verify(root).registrations == 0
    assert not root.exists()


def test_two_threads_registered_the_same_content_twice(tmp_path):
    results = []

    def run():
        results.append(prereg_store.register(tmp_path, CONTENT, now=T0).appended)

    threads = [threading.Thread(target=run) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [False] * 7 + [True]
    assert len(lines(tmp_path)) == 1


def test_two_threads_numbered_purchase_rows_with_a_gap(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    ticks = count(5)
    sessions = prereg.list_sessions(CONTENT, "A")

    def run(i):
        # the clock is read inside the lock, so the rows are in time order whatever the threads do
        prereg_store.authorise_purchase(tmp_path, purpose=f"p{i}", list_name="A",
                                        sessions=[sessions[i]],
                                        clock=lambda: T0 + minutes(next(ticks)))

    threads = [threading.Thread(target=run, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rows = [json.loads(line) for line in purchases(tmp_path)]
    assert [r["seq"] for r in rows] == list(range(1, 9))
    assert [r["at"] for r in rows] == sorted(r["at"] for r in rows)
    assert len(prereg_store.read_purchases(tmp_path)) == 8


def test_sixteen_threads_with_the_real_clock_numbered_purchase_rows_with_a_gap(tmp_path):
    """The lock is what keeps 16 purchases at once in one numbered, chained log: without the file
    lock several threads read the same rows and write the same number ("line 8 has seq 7")."""
    singles = prereg.list_sessions(CONTENT, "C-singles")
    for round_ in range(3):
        root = tmp_path / f"round{round_}"
        prereg_store.register(root, CONTENT, now=dt.datetime.now(dt.UTC) - dt.timedelta(hours=1))
        barrier = threading.Barrier(16)
        failures = []

        def run(i, root=root, barrier=barrier, failures=failures, base=round_ * 16):
            barrier.wait()
            try:
                prereg_store.authorise_purchase(root, purpose=f"p{i}", list_name="C-singles",
                                                sessions=[singles[base % 14 + i]])
            except Exception as exc:                     # a thread's failure is the test's
                failures.append(repr(exc))

        threads = [threading.Thread(target=run, args=(i,)) for i in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert failures == [], failures
        rows = prereg_store.read_purchases(root)
        assert [r.seq for r in rows] == list(range(1, 17))
        assert [r.at for r in rows] == sorted(r.at for r in rows)
        assert len({d for r in rows for d in r.sessions}) == 16
