"""``scripts/rule_loop.py preregister``, ``prereg-verify`` and ``purchase-check`` (LEARNING-LOOP T2.3).

``preregister`` is a dry run unless ``--write`` is given with an explicit ``--root``, ``--studied``
and ``--row4-sessions``. Every path is under ``tmp_path``: the frame loader is replaced by the
synthetic frame (no tape is read), ``rule_loop.DATA_DIR`` is a temporary folder, and after every
test the operator's real ``~/.trading-bot/rule_loop`` is checked to be exactly as it was.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import pathlib
import re
import sys

import pytest

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import store
from tbot.shadow_learning.rules.research import gates, prereg, prereg_frame, prereg_store
from tests._rule_loop_support import (
    NOW,
    frozen_for_tests,
    good_rule,
    write_cache,
    write_trials,
)
from tests._rule_prereg_support import frame

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "rule_loop.py"


def _load():
    spec = importlib.util.spec_from_file_location("rule_loop_script_prereg", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rule_loop = _load()
REAL_DATA_DIR = rule_loop.DATA_DIR
FRAME = frame()
RECENT = prereg_frame.recent_block_sessions()
R4_DAYS = [dt.date(2026, 11, 16), dt.date(2026, 11, 17)]
SOURCE = {"tape_files": [{"name": "t.bin", "bytes": 1, "sha256": "0" * 64,
                          "first": "2018-09-04T08:05:00+00:00",
                          "last": "2024-09-16T23:59:00+00:00"}], "closes_read": 1500}
LATER = NOW.replace(hour=NOW.hour + 1)
seen_registered: list = []


def expected(list_size=8, rules=()):
    """The record the command should build from the synthetic frame."""
    return prereg.build_content(FRAME, list(rules), list_size=list_size, source=SOURCE,
                                recent=RECENT, drift=R4_DAYS)


def _snapshot(path: pathlib.Path):
    return None if not path.exists() else sorted(
        (str(p.relative_to(path)), p.stat().st_size) for p in path.rglob("*"))


@pytest.fixture(autouse=True)
def the_real_loop_folder_stays_as_it_was(tmp_path, monkeypatch):
    """``DATA_DIR`` is a temporary folder for the whole test, so a command that forgets its
    ``--root`` lands there and not in ``~/.trading-bot/rule_loop`` (a mutation run once wrote a
    synthetic registration there). After the test the real folder is checked, untouched."""
    real = REAL_DATA_DIR / "rule_loop"
    before = _snapshot(real)
    monkeypatch.setattr(rule_loop, "DATA_DIR", tmp_path / "data_dir")
    yield tmp_path / "data_dir" / "rule_loop"
    assert _snapshot(real) == before, "a test touched the operator's real loop folder"


@pytest.fixture
def default_root(the_real_loop_folder_stays_as_it_was):
    return the_real_loop_folder_stays_as_it_was


@pytest.fixture(autouse=True)
def synthetic_frame(monkeypatch):
    calls = []
    seen_registered.clear()

    def fake(cache_dir, data_dir, studied_path, registered=frozenset()):
        calls.append((str(cache_dir), str(data_dir), studied_path))
        seen_registered.append(frozenset(registered))
        return FRAME, SOURCE

    monkeypatch.setattr(prereg_frame, "load_frame", fake)
    return calls


@pytest.fixture
def home(tmp_path):
    class Home:
        rules = tmp_path / "rules"
        trials = write_trials(tmp_path, 3)
        cache = write_cache(tmp_path)
        loop = tmp_path / "rule_loop"
        frozen = frozen_for_tests(tmp_path)
        studied = tmp_path / "studied.txt"
        row4 = tmp_path / "row4.txt"
    Home.studied.write_text("")                            # an empty list: nothing was studied
    Home.row4.write_text("\n".join(d.isoformat() for d in R4_DAYS) + "\n")
    return Home


def run(home, *argv, now=NOW):
    out = io.StringIO()
    common = ["--rules-root", str(home.rules), "--trials-json", str(home.trials),
              "--config-cache", str(home.cache)]
    code = rule_loop.main([*common, *argv], now=now, out=out)
    return code, out.getvalue()


def write_args(home, *more):
    return ("preregister", "--write", "--root", str(home.loop), "--studied", str(home.studied),
            "--row4-sessions", str(home.row4), "--list-size", "8", *more)


def dry_args(home, *more):
    return ("preregister", "--root", str(home.loop), "--studied", str(home.studied),
            "--row4-sessions", str(home.row4), "--list-size", "8", *more)


def sha_in(text):
    found = re.findall(r"sha256\s+([0-9a-f]{64})", text)
    assert found, text
    return found[0]


def first_c(content=None):
    return prereg.list_sessions(content or expected(), "C")[0]


def first_block(content=None):
    """The 10 sessions of the first list C block: a block is bought whole."""
    blocks = (content or expected())["lists"]["C"]["blocks"]
    return [dt.date.fromisoformat(iso) for iso in blocks[0]["sessions"]]


# ==================================================================== a dry run
def test_preregister_wrote_without_the_flag(home, default_root):
    code, out = run(home, *dry_args(home))
    assert code == 0 and "DRY RUN" in out and "nothing was written" in out
    assert not home.loop.exists() and not default_root.exists()
    assert not home.rules.exists()


def test_the_dry_run_hashed_something_else_than_the_write(home):
    _, dry = run(home, *dry_args(home))
    _, wrote = run(home, *write_args(home))
    assert sha_in(dry) == sha_in(wrote) == prereg.content_sha256(expected())


def test_preregister_wrote_without_a_root(home, default_root):
    code, out = run(home, "preregister", "--write", "--studied", str(home.studied),
                    "--row4-sessions", str(home.row4), "--list-size", "8")
    assert code == 1 and "REFUSED" in out and "--root" in out
    assert not home.loop.exists()
    assert not default_root.exists()                              # not the default either


def test_preregister_wrote_without_a_studied_list(home):
    """No studied list is not the same as an empty one: an empty file says nothing was studied; a
    missing option says nobody asked."""
    code, out = run(home, "preregister", "--write", "--root", str(home.loop),
                    "--row4-sessions", str(home.row4), "--list-size", "8")
    assert code == 1 and "REFUSED" in out and "--studied" in out and "empty file" in out
    assert not home.loop.exists()
    home.studied.write_text("")
    code, _ = run(home, *write_args(home))
    assert code == 0                                              # an empty file is accepted


def test_preregister_wrote_without_the_row_4_sessions(home):
    code, out = run(home, "preregister", "--write", "--root", str(home.loop),
                    "--studied", str(home.studied), "--list-size", "8")
    assert code == 1 and "REFUSED" in out and "--row4-sessions" in out
    assert not home.loop.exists()


def test_preregister_defaults_were_not_a_dry_run_of_eighty_a_list():
    args = rule_loop.build_parser().parse_args(["preregister"])
    assert args.root is None and args.write is False
    assert args.studied is None and args.row4_sessions is None
    assert args.list_size == prereg.LIST_SIZE_AB == 80


def test_preregister_wrote_twice_for_one_registration(home):
    code, out = run(home, *write_args(home))
    assert code == 0 and "REGISTERED" in out and "seq 1" in out
    code, again = run(home, *write_args(home), now=LATER)
    assert code == 0 and "identical" in again and "nothing was written" in again
    lines = (home.loop / "preregistration" / "registrations.jsonl").read_text().splitlines()
    assert len(lines) == 1


def test_the_registered_record_differed_from_the_one_the_dry_run_printed(home):
    run(home, *write_args(home))
    (reg,) = prereg_store.read_registrations(home.loop)
    assert reg.registered_at == NOW
    assert reg.content == expected()
    assert reg.content["frame"]["source"] == SOURCE
    assert reg.content["lists"]["R1"] == [d.isoformat() for d in RECENT]
    assert reg.content["lists"]["R4"] == [d.isoformat() for d in R4_DAYS]


def test_the_write_did_not_say_which_line_to_keep_outside_the_folder(home):
    """The record proves order, not time, and a line is protected by the one after it: the hash of
    the newest line goes to git before the first purchase row."""
    code, out = run(home, *write_args(home))
    (reg,) = prereg_store.read_registrations(home.loop)
    assert code == 0 and f"line sha256 {reg.line_sha256}" in out
    assert "commit" in out and "git" in out and "before the first purchase row" in out
    digest = reg.content["frame"]["digest"]
    frame_file = home.loop / "preregistration" / prereg_store.frame_file_name(digest)
    assert frame_file.is_file() and str(frame_file) in out
    assert prereg_store.verify(home.loop).problems == []


def test_a_changed_list_after_a_purchase_was_written_by_the_command(home):
    run(home, *write_args(home))
    prereg_store.authorise_purchase(home.loop, purpose="list C block 1", list_name="C",
                                    sessions=first_block(), clock=lambda: LATER)
    path = home.loop / "preregistration" / "registrations.jsonl"
    before = path.read_bytes()
    code, out = run(home, "preregister", "--write", "--root", str(home.loop), "--studied",
                    str(home.studied), "--row4-sessions", str(home.row4), "--list-size", "10",
                    now=LATER.replace(hour=LATER.hour + 1))
    assert code == 1 and "REFUSED" in out and "purchase" in out
    assert path.read_bytes() == before
    code, dry = run(home, *dry_args(home), "--list-size", "10",
                    now=LATER.replace(hour=LATER.hour + 1))
    assert code == 1 and "REFUSED" in dry                       # a dry run says it too


def test_the_dry_run_hid_the_lists_it_would_register(home):
    _, out = run(home, *dry_args(home))
    content = expected()
    for name in ("A", "B", "C", "C-singles", "R1", "R4"):
        for day in prereg.list_sessions(content, name):
            assert day.isoformat() in out, (name, day)
        assert f"list {name}" in out
    assert "quartile cuts" in out and "single stratified" in out


def test_the_dry_run_said_nothing_of_the_lock(home):
    _, none = run(home, *dry_args(home))
    assert "0 earlier registration(s)" in none and "first purchase row: none yet" in none
    run(home, *write_args(home))
    prereg_store.authorise_purchase(home.loop, purpose="list C block 1", list_name="C",
                                    sessions=first_block(), clock=lambda: LATER)
    _, locked = run(home, *dry_args(home), now=LATER.replace(hour=LATER.hour + 1))
    assert "1 earlier registration(s)" in locked
    assert "first purchase row: 2026-11-17T19:30:00+00:00 (row 1: list C block 1)" in locked
    assert "locked" in locked


def test_the_dry_run_said_nothing_about_the_frame_it_drew_from(home):
    _, out = run(home, *dry_args(home))
    assert f"{len(FRAME)} sessions" in out and "eligible" in out
    assert "1500" in out or "tape" in out
    assert "tape read to 31 Aug 2026 for volatility cells only; no outcome computed" in out


def test_the_dry_run_said_nothing_when_no_studied_list_was_given(home):
    _, out = run(home, "preregister", "--root", str(home.loop), "--list-size", "8")
    assert "studied list: none given" in out and "row 4 list: none given" in out


def test_a_frame_that_could_not_be_read_was_drawn_as_empty(home, monkeypatch):
    def broken(*args, **kwargs):
        raise prereg_frame.FrameError("no ohlcv-1m tape file in /x")

    monkeypatch.setattr(prereg_frame, "load_frame", broken)
    code, out = run(home, "preregister")
    assert code == 2 and "no ohlcv-1m" in out


def test_a_draw_that_could_not_be_made_was_drawn_anyway(home):
    code, out = run(home, "preregister", "--list-size", "5000")
    assert code == 1 and "REFUSED" in out and "holds only" in out


def test_a_row_4_list_that_overlaps_a_tested_list_was_registered(home):
    home.row4.write_text(first_c().isoformat() + "\n")
    code, out = run(home, *dry_args(home))
    assert code == 1 and "REFUSED" in out and "also on list C" in out


def test_the_options_reached_the_loader(home, synthetic_frame):
    run(home, "preregister", "--tape-cache", "/c", "--data-dir", "/d", "--studied",
        str(home.studied), "--list-size", "8")
    assert synthetic_frame == [("/c", "/d", str(home.studied))]


def test_a_bought_list_was_held_out_of_the_next_draw(home):
    """After a list is bought its sessions are on disk and look held. The command hands the loader
    the registered lists, so a second look at the frame reproduces the record."""
    run(home, *dry_args(home))
    assert seen_registered[-1] == frozenset()
    run(home, *write_args(home))
    run(home, *dry_args(home))
    content = expected()
    held = set()
    for name in ("A", "B", "C", "C-singles"):
        held |= prereg.list_members(content, name, include_reserve=True)
    assert seen_registered[-1] == frozenset(held) and len(held) > 90


# =================================================================== the gates moved (F3)
def test_the_registered_gates_drifted_from_the_code_and_the_dry_run_said_nothing(home, monkeypatch):
    """The drift is read from the REGISTERED record, not from the record just built (which is
    built from the code as it is and can never differ from it)."""
    run(home, *write_args(home))
    _, quiet = run(home, *dry_args(home))
    assert "DRIFT" not in quiet
    monkeypatch.setattr(gates, "SECOND_LOOK_T", 1.5)
    code, out = run(home, *dry_args(home), now=LATER)
    assert code == 0 and "DRIFT" in out
    assert "second_look_t" in out and "registered 1.28" in out and "1.5" in out
    assert "registration 1" in out


def test_the_drift_was_hidden_by_the_lock_that_refused_the_registration(home, monkeypatch):
    run(home, *write_args(home))
    prereg_store.authorise_purchase(home.loop, purpose="list C block 1", list_name="C",
                                    sessions=first_block(), clock=lambda: LATER)
    monkeypatch.setattr(gates, "SECOND_LOOK_T", 1.5)
    code, out = run(home, *dry_args(home), now=LATER.replace(hour=LATER.hour + 1))
    assert code == 1 and "REFUSED" in out and "DRIFT" in out and "second_look_t" in out


# ======================================================= the rules and what each one says
def test_a_registered_overnight_rule_was_not_told_it_has_no_list_c(home):
    raw = good_rule(paper_setting=None)
    rule = sc.validate_rule(raw, frozen=home.frozen)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    store.register(home.rules, rule, trials_json=home.trials, now=NOW)
    _, out = run(home, *dry_args(home))
    assert "long_term@one_a_day v1" in out
    assert "list C not applicable" in out
    assert "no out-of-sample regime check" in out
    entries = prereg.rule_entries(store.registered_rules(home.rules))
    assert sha_in(out) == prereg.content_sha256(expected(rules=entries))


def test_a_damaged_registry_was_drawn_from(home):
    raw = good_rule(paper_setting=None)
    rule = sc.validate_rule(raw, frozen=home.frozen)
    store.register(home.rules, rule, trials_json=home.trials, now=NOW)
    log = home.rules / "registry_log.jsonl"
    log.write_text(log.read_text().replace('"seq":1', '"seq":9'))
    code, out = run(home, "preregister")
    assert code == 1 and "damaged" in out


# ==================================================================== purchase-check
def check_args(home, name="C", day=None, *more):
    days = [day] if day else first_block() if name == "C" else [first_c()]
    sessions = [arg for d in days for arg in ("--session", d.isoformat())]
    return ("purchase-check", "--root", str(home.loop), "--purpose", "list C", "--list", name,
            *sessions, *more)


def test_a_purchase_check_said_ok_with_no_registration(home, default_root):
    code, out = run(home, *check_args(home, "C", None, "--at", "2026-11-19T20:00:00+00:00"))
    assert code == 1 and "REFUSED" in out and "no pre-registration" in out
    assert not home.loop.exists() and not default_root.exists()


def test_a_purchase_check_after_the_registration_was_refused(home):
    run(home, *write_args(home))
    code, out = run(home, *check_args(home, "C", None, "--at", "2026-11-19T20:00:00+00:00"))
    assert code == 0 and out.startswith("OK") and "registration 1" in out
    assert not (home.loop / "preregistration" / "purchases.jsonl").exists()      # read only


def test_a_purchase_check_before_the_registration_was_allowed(home):
    run(home, *write_args(home))
    code, out = run(home, *check_args(home, "C", None, "--at", "2026-11-17T18:00:00+00:00"))
    assert code == 1 and "REFUSED" in out and "not before" in out


def test_a_purchase_check_for_a_session_off_the_list_was_allowed(home):
    run(home, *write_args(home))
    code, out = run(home, *check_args(home, "A", dt.date(2020, 3, 16), "--at",
                                      "2026-11-19T20:00:00+00:00"))
    assert code == 1 and "2020-03-16" in out
    mine = prereg.list_sessions(expected(), "A")[0]
    code, out = run(home, *check_args(home, "A", mine, "--at", "2026-11-19T20:00:00+00:00"))
    assert code == 0, out


def test_a_purchase_check_named_no_list_or_no_session(home):
    run(home, *write_args(home))
    code, out = run(home, "purchase-check", "--root", str(home.loop), "--purpose", "x",
                    "--session", first_c().isoformat(), "--at", "2026-11-19T20:00:00+00:00")
    assert code == 2 and "--list" in out
    code, out = run(home, "purchase-check", "--root", str(home.loop), "--purpose", "x", "--list",
                    "C", "--at", "2026-11-19T20:00:00+00:00")
    assert code == 2 and "must name its sessions" in out


def test_a_purchase_check_wrote_a_row_without_the_record_flag(home, default_root):
    run(home, *write_args(home))
    argv = check_args(home, "C", None)
    run(home, *argv, now=LATER)
    assert prereg_store.first_purchase(home.loop) is None
    code, out = run(home, *argv, "--record", now=LATER)
    assert code == 0 and "recorded" in out
    first = prereg_store.first_purchase(home.loop)
    assert first is not None and first.purpose == "list C" and first.at == LATER
    assert f"line sha256 {first.line_sha256}" in out and "git" in out
    code, out = run(home, "purchase-check", "--purpose", "x", "--list", "C", "--session",
                    first_c().isoformat(), "--record", now=LATER)
    assert code == 1 and "--root" in out
    assert not default_root.exists()


def test_a_purchase_was_recorded_at_a_time_the_caller_chose(home):
    """A purchase is stamped by the clock at the moment it is authorised: ``--at`` with
    ``--record`` would let a row be dated before a later registration."""
    run(home, *write_args(home))
    code, out = run(home, *check_args(home, "C", None, "--at", "2026-11-19T20:00:00+00:00"),
                    "--record", now=LATER)
    assert code == 1 and "REFUSED" in out and "--at" in out and "--record" in out
    assert prereg_store.first_purchase(home.loop) is None


def test_a_session_was_recorded_for_purchase_twice(home):
    run(home, *write_args(home))
    argv = check_args(home, "C", None, "--record")
    assert run(home, *argv, now=LATER)[0] == 0
    code, out = run(home, *argv, now=LATER.replace(hour=LATER.hour + 1))
    assert code == 1 and "already authorised" in out


def test_a_part_of_a_block_was_checked_as_a_block(home):
    run(home, *write_args(home))
    part = ("purchase-check", "--root", str(home.loop), "--purpose", "list C", "--list", "C",
            "--session", first_block()[0].isoformat(), "--session", first_block()[1].isoformat())
    code, out = run(home, *part, "--at", "2026-11-19T20:00:00+00:00")
    assert code == 1 and "REFUSED" in out and "a block at a time" in out
    code, out = run(home, *part, "--record", now=LATER)
    assert code == 1 and "a block at a time" in out
    assert prereg_store.first_purchase(home.loop) is None


def test_a_blank_purpose_was_checked_by_the_command(home):
    run(home, *write_args(home))
    argv = ["purchase-check", "--root", str(home.loop), "--purpose", "  ", "--list", "C"]
    for day in first_block():
        argv += ["--session", day.isoformat()]
    code, out = run(home, *argv, "--at", "2026-11-19T20:00:00+00:00")
    assert code == 2 and "stated purpose" in out
    code, out = run(home, *argv, "--record", now=LATER)
    assert code == 2 and "stated purpose" in out
    assert prereg_store.first_purchase(home.loop) is None


def test_a_purchase_check_took_a_naive_time(home):
    run(home, *write_args(home))
    code, out = run(home, *check_args(home, "C", None, "--at", "2026-11-19T20:00:00"))
    assert code == 2 and "timezone" in out


def test_the_defaults_are_under_the_loops_own_folder(default_root):
    args = rule_loop.build_parser().parse_args(["purchase-check", "--purpose", "x", "--list", "C"])
    assert args.root is None
    assert pathlib.Path.home() / ".trading-bot" / "rule_loop" == REAL_DATA_DIR / "rule_loop"
    assert rule_loop.default_loop_root() == default_root


def test_the_record_a_dry_run_printed_was_valid_json(home):
    run(home, *write_args(home))
    for line in (home.loop / "preregistration" / "registrations.jsonl").read_text().splitlines():
        json.loads(line)


# ====================================================================== prereg-verify
def test_the_verify_command_passed_a_record_it_could_not_reproduce(home):
    run(home, *write_args(home))
    code, out = run(home, "prereg-verify", "--root", str(home.loop))
    assert code == 0 and out.startswith("VERIFIED") and "1 registration" in out
    path = home.loop / "preregistration" / prereg_store.frame_file_name(
        expected()["frame"]["digest"])
    path.chmod(0o644)
    path.write_text(path.read_text().replace("0.", "9.", 1))
    code, out = run(home, "prereg-verify", "--root", str(home.loop))
    assert code == 1 and "PROBLEM" in out and "sha256" in out


def test_the_verify_command_said_ok_with_no_registration(home, default_root):
    code, out = run(home, "prereg-verify", "--root", str(home.loop))
    assert code == 1 and "no registration" in out
    assert not home.loop.exists() and not default_root.exists()


def test_the_verify_command_said_nothing_when_a_gate_moved(home, monkeypatch):
    run(home, *write_args(home))
    monkeypatch.setattr(gates, "SECOND_LOOK_T", 1.5)
    code, out = run(home, "prereg-verify", "--root", str(home.loop))
    assert code == 0 and "DRIFT" in out and "second_look_t" in out
