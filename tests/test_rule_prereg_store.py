"""The pre-registration record and the purchase guard (LEARNING-LOOP T2.3, T2.4 row rules).

The record is append-only: a second registration never rewrites the first, a changed list after
the first purchase row is refused, and a purchase is refused unless a record exists whose time is
before the purchase. Every path is under ``tmp_path``; nothing is written under ``~/.trading-bot``.
"""
from __future__ import annotations

import datetime as dt
import json
import threading

import pytest

from tbot.shadow_learning.rules.research import prereg, prereg_store
from tests._rule_prereg_support import frame

T0 = dt.datetime(2026, 11, 18, 3, 0, tzinfo=dt.UTC)
FRAME = frame()
CONTENT = prereg.build_content(FRAME, [], list_size=8)
OTHER = prereg.build_content(FRAME, [], list_size=8, salt="a second draw of the same frame")


def minutes(n: int) -> dt.timedelta:
    return dt.timedelta(minutes=n)


def lines(root):
    return (root / "preregistration" / "registrations.jsonl").read_bytes().splitlines(keepends=True)


def purchases(root):
    path = root / "preregistration" / "purchases.jsonl"
    return path.read_bytes().splitlines(keepends=True) if path.exists() else []


def with_rules(content, *entries):
    return {**content, "rules": [*content["rules"], *entries]}


def rule_entry(name, version=1, hash_="a" * 64):
    return {"rule_id": name, "version": version, "hash": hash_}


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
    prereg_store.authorise_purchase(tmp_path, at=T0 + minutes(10), purpose="list C session")
    before = lines(tmp_path)
    with pytest.raises(prereg_store.ListsLocked, match="purchase") as raised:
        prereg_store.register(tmp_path, OTHER, now=T0 + minutes(20))
    assert "lists" in str(raised.value) and "list C session" in str(raised.value)
    assert lines(tmp_path) == before


def test_a_correction_before_any_purchase_overwrote_the_first_registration(tmp_path):
    """Nothing was bought: the correction is kept beside the first, and the first stays."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    done = prereg_store.register(tmp_path, OTHER, now=T0 + minutes(20))
    assert done.appended and done.registration.seq == 2
    assert len(lines(tmp_path)) == 2


def test_a_changed_test_after_the_first_purchase_row_was_accepted(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.authorise_purchase(tmp_path, at=T0 + minutes(10), purpose="list C session")
    looser = {**CONTENT, "tests": {**CONTENT["tests"], "s6": {**CONTENT["tests"]["s6"],
                                                             "alpha_one_sided": 0.05}}}
    with pytest.raises(prereg_store.ListsLocked, match="tests"):
        prereg_store.register(tmp_path, looser, now=T0 + minutes(20))
    assert len(lines(tmp_path)) == 1


def test_a_rule_version_vanished_from_a_later_registration(tmp_path):
    prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1")), now=T0)
    prereg_store.authorise_purchase(tmp_path, at=T0 + minutes(10), purpose="list C session")
    with pytest.raises(prereg_store.ListsLocked, match="r1"):
        prereg_store.register(tmp_path, CONTENT, now=T0 + minutes(20))
    with pytest.raises(prereg_store.ListsLocked, match="r1"):
        prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1", hash_="b" * 64)),
                              now=T0 + minutes(20))
    assert len(lines(tmp_path)) == 1


def test_a_new_rule_registered_after_the_first_purchase_was_refused(tmp_path):
    """A rule registered later is a new entry; the lists and the tests it is judged by do not move."""
    prereg_store.register(tmp_path, with_rules(CONTENT, rule_entry("r1")), now=T0)
    prereg_store.authorise_purchase(tmp_path, at=T0 + minutes(10), purpose="list C session")
    done = prereg_store.register(
        tmp_path, with_rules(CONTENT, rule_entry("r1"), rule_entry("r2")), now=T0 + minutes(20))
    assert done.appended and done.registration.seq == 2


def test_the_plan_said_it_would_write_what_the_lock_then_refused(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    assert prereg_store.plan(tmp_path, OTHER).kind == "append"
    assert prereg_store.plan(tmp_path, CONTENT).kind == "identical"
    prereg_store.authorise_purchase(tmp_path, at=T0 + minutes(10), purpose="x")
    refused = prereg_store.plan(tmp_path, OTHER)
    assert refused.kind == "refused" and "purchase" in refused.reason
    assert len(lines(tmp_path)) == 1                        # a plan writes nothing


# ============================================================== the purchase guard
def test_a_purchase_was_allowed_with_no_registration(tmp_path):
    with pytest.raises(prereg_store.PreregistrationMissing, match="no pre-registration") as raised:
        prereg_store.check_purchase(tmp_path, at=T0, purpose="list C session")
    assert "register" in str(raised.value)
    assert not (tmp_path / "preregistration").exists()      # looking creates nothing


def test_a_purchase_at_or_before_the_registration_time_was_allowed(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    for at in (T0 - minutes(5), T0):
        with pytest.raises(prereg_store.PreregistrationMissing, match="not before") as raised:
            prereg_store.check_purchase(tmp_path, at=at, purpose="list C session")
        assert T0.isoformat() in str(raised.value) and at.isoformat() in str(raised.value)
    assert prereg_store.check_purchase(
        tmp_path, at=T0 + dt.timedelta(microseconds=1), purpose="p").seq == 1


def test_a_naive_purchase_time_was_taken_as_utc(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    with pytest.raises(ValueError, match="timezone"):
        prereg_store.check_purchase(tmp_path, at=dt.datetime(2026, 11, 19, 3, 0), purpose="x")


def test_a_purchase_before_a_later_registration_used_the_later_lists(tmp_path):
    """The lists in force at a purchase are the newest registered BEFORE it."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.register(tmp_path, OTHER, now=T0 + minutes(60))
    in_other = prereg.list_members(OTHER, "A", include_reserve=True)
    in_content = prereg.list_members(CONTENT, "A", include_reserve=True)
    day_a = next(d for d in prereg.list_sessions(CONTENT, "A") if d not in in_other)
    day_b = next(d for d in prereg.list_sessions(OTHER, "A") if d not in in_content)
    before_second = T0 + minutes(30)
    assert prereg_store.check_purchase(tmp_path, at=before_second, purpose="x", list_name="A",
                                       sessions=[day_a]).seq == 1
    with pytest.raises(prereg_store.NotPreregistered):
        prereg_store.check_purchase(tmp_path, at=before_second, purpose="x", list_name="A",
                                    sessions=[day_b])
    assert prereg_store.check_purchase(tmp_path, at=T0 + minutes(90), purpose="x", list_name="A",
                                       sessions=[day_b]).seq == 2


def test_a_purchase_for_a_session_not_on_the_list_was_allowed(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    at = T0 + minutes(10)
    a = prereg.list_sessions(CONTENT, "A")
    b = prereg.list_sessions(CONTENT, "B")
    c = prereg.list_sessions(CONTENT, "C")
    assert prereg_store.check_purchase(tmp_path, at=at, purpose="x", list_name="A",
                                       sessions=a[:3]).seq == 1
    assert prereg_store.check_purchase(tmp_path, at=at, purpose="x", list_name="C",
                                       sessions=c).seq == 1
    for name, wrong in (("A", b[:1]), ("B", a[:1]), ("A", c[:1]), ("C", a[:1])):
        with pytest.raises(prereg_store.NotPreregistered, match=wrong[0].isoformat()):
            prereg_store.check_purchase(tmp_path, at=at, purpose="x", list_name=name,
                                        sessions=wrong)
    with pytest.raises(prereg_store.NotPreregistered, match="2020-03-16"):
        prereg_store.check_purchase(tmp_path, at=at, purpose="x", list_name="A",
                                    sessions=[dt.date(2020, 3, 16)])


def test_a_reserve_session_was_refused_as_if_it_were_off_the_list(tmp_path):
    """A replacement is the next session of the same cell and half in hash order: it is
    registered too."""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    reserve = sorted(prereg.list_members(CONTENT, "A", include_reserve=True)
                     - set(prereg.list_sessions(CONTENT, "A")))
    assert reserve, "the fixture has no reserve"
    assert prereg_store.check_purchase(tmp_path, at=T0 + minutes(1), purpose="x", list_name="A",
                                       sessions=reserve[:1]).seq == 1


def test_a_purchase_for_a_list_named_no_sessions_was_checked_against_nothing(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    for call in (prereg_store.check_purchase, prereg_store.authorise_purchase):
        with pytest.raises(ValueError, match="must name its sessions"):
            call(tmp_path, at=T0 + minutes(1), purpose="x", list_name="A", sessions=[])
    assert purchases(tmp_path) == []


def test_a_list_that_does_not_exist_was_accepted(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    with pytest.raises(ValueError, match="list"):
        prereg_store.check_purchase(tmp_path, at=T0 + minutes(1), purpose="x", list_name="D",
                                    sessions=[])


def test_the_guard_wrote_a_row_when_it_refused(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    with pytest.raises(prereg_store.PurchaseRefused):
        prereg_store.authorise_purchase(tmp_path, at=T0 - minutes(1), purpose="x")
    with pytest.raises(prereg_store.PurchaseRefused):
        prereg_store.authorise_purchase(
            tmp_path, at=T0 + minutes(1), purpose="x", list_name="A",
            sessions=[dt.date(2020, 3, 16)])
    assert purchases(tmp_path) == []


def test_an_authorised_purchase_left_no_row_in_the_log(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    c = prereg.list_sessions(CONTENT, "C")[:10]
    row = prereg_store.authorise_purchase(
        tmp_path, at=T0 + minutes(5), purpose="list C, block 1", list_name="C", sessions=c)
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
        prereg_store.check_purchase(tmp_path, at=T0 + minutes(5), purpose="x")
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
    """A whole-line rewrite: the chain hashes every line's bytes, so line 2 no longer follows 1.
    (The record proves ORDER. A single line's time stamp cannot be proved: no clock outside
    this machine vouches for it.)"""
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.register(tmp_path, OTHER, now=T0 + minutes(5))
    first = json.loads(lines(tmp_path)[0])
    first["registered_at"] = (T0 - minutes(500)).isoformat()
    forged = (prereg_store.canonical_line(first) + "\n").encode()
    _edit(tmp_path, lambda data: forged + data.splitlines(keepends=True)[1])
    with pytest.raises(prereg_store.PreregistrationDamaged, match=r"chain|follow"):
        prereg_store.read_registrations(tmp_path)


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


def test_a_hand_edited_purchase_row_was_trusted(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.authorise_purchase(tmp_path, at=T0 + minutes(5), purpose="one")
    prereg_store.authorise_purchase(tmp_path, at=T0 + minutes(6), purpose="two")
    path = tmp_path / "preregistration" / "purchases.jsonl"
    path.write_bytes(path.read_bytes().splitlines(keepends=True)[1])      # the first row deleted
    with pytest.raises(prereg_store.PreregistrationDamaged, match="seq"):
        prereg_store.first_purchase(tmp_path)
    with pytest.raises(prereg_store.PreregistrationDamaged):
        prereg_store.register(tmp_path, OTHER, now=T0 + minutes(20))


# ======================================================================== the folder
def test_the_record_left_files_beside_its_own_folder(tmp_path):
    prereg_store.register(tmp_path, CONTENT, now=T0)
    prereg_store.authorise_purchase(tmp_path, at=T0 + minutes(5), purpose="x")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["preregistration"]
    assert sorted(p.name for p in (tmp_path / "preregistration").iterdir()) == [
        ".lock", "purchases.jsonl", "registrations.jsonl"]


def test_a_read_only_look_created_the_loops_folder(tmp_path):
    root = tmp_path / "rule_loop"
    assert prereg_store.read_registrations(root) == []
    assert prereg_store.first_purchase(root) is None
    assert prereg_store.plan(root, CONTENT).kind == "append"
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

    def run(i):
        prereg_store.authorise_purchase(tmp_path, at=T0 + minutes(5 + i), purpose=f"p{i}")

    threads = [threading.Thread(target=run, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rows = [json.loads(line) for line in purchases(tmp_path)]
    assert [r["seq"] for r in rows] == list(range(1, 9))
