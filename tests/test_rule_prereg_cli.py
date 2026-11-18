"""``scripts/rule_loop.py preregister`` and ``purchase-check`` (LEARNING-LOOP T2.3).

``preregister`` is a dry run unless ``--write`` is given with an explicit ``--root``. Every path
is under ``tmp_path``; the frame loader is replaced by the synthetic frame, so no tape is read and
nothing under ``~/.trading-bot`` is touched.
"""
from __future__ import annotations

import importlib.util
import io
import json
import pathlib
import re
import sys

import pytest

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import store
from tbot.shadow_learning.rules.research import prereg, prereg_frame, prereg_store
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
REAL_DEFAULT_LOOP_ROOT = rule_loop.default_loop_root
FRAME = frame()
SOURCE = {"tape_files": [{"name": "t.bin", "bytes": 1, "sha256": "0" * 64,
                          "first": "2018-09-04T08:05:00+00:00",
                          "last": "2024-09-16T23:59:00+00:00"}], "closes_read": 1500}


seen_registered: list = []


@pytest.fixture(autouse=True)
def the_default_loop_folder_is_a_temporary_one(tmp_path, monkeypatch):
    """A command that forgets its --root must land in a temporary folder, never in the operator's
    real ``~/.trading-bot/rule_loop`` (a mutation run once wrote a synthetic registration there)."""
    default = tmp_path / "default_loop_root"
    monkeypatch.setattr(rule_loop, "default_loop_root", lambda: default)
    return default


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
    return Home


def run(home, *argv, now=NOW):
    out = io.StringIO()
    common = ["--rules-root", str(home.rules), "--trials-json", str(home.trials),
              "--config-cache", str(home.cache)]
    code = rule_loop.main([*common, *argv], now=now, out=out)
    return code, out.getvalue()


def sha_in(text):
    found = re.findall(r"sha256\s+([0-9a-f]{64})", text)
    assert found, text
    return found[0]


# ==================================================================== a dry run
def test_preregister_wrote_without_the_flag(home):
    code, out = run(home, "preregister", "--root", str(home.loop), "--list-size", "8")
    assert code == 0 and "DRY RUN" in out and "nothing was written" in out
    assert not home.loop.exists()
    assert not home.rules.exists()


def test_the_dry_run_hashed_something_else_than_the_write(home):
    _, dry = run(home, "preregister", "--list-size", "8")
    _, wrote = run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    expected = prereg.content_sha256(prereg.build_content(FRAME, [], list_size=8,
                                                          source=SOURCE))
    assert sha_in(dry) == sha_in(wrote) == expected


def test_preregister_wrote_without_a_root(home, the_default_loop_folder_is_a_temporary_one):
    code, out = run(home, "preregister", "--write", "--list-size", "8")
    assert code == 1 and "REFUSED" in out and "--root" in out
    assert not home.loop.exists()
    assert not the_default_loop_folder_is_a_temporary_one.exists()        # not the default either


def test_preregister_defaults_were_not_a_dry_run_of_eighty_a_list():
    """With no --root a dry run reads the default folder; it never writes there."""
    args = rule_loop.build_parser().parse_args(["preregister"])
    assert args.root is None and args.write is False
    assert args.list_size == prereg.LIST_SIZE_AB == 80


def test_preregister_wrote_twice_for_one_registration(home):
    argv = ("preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    code, out = run(home, *argv)
    assert code == 0 and "REGISTERED" in out and "seq 1" in out
    code, again = run(home, *argv, now=NOW.replace(hour=NOW.hour + 1))
    assert code == 0 and "identical" in again and "nothing was written" in again
    lines = (home.loop / "preregistration" / "registrations.jsonl").read_text().splitlines()
    assert len(lines) == 1


def test_the_registered_record_differed_from_the_one_the_dry_run_printed(home):
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    (reg,) = prereg_store.read_registrations(home.loop)
    assert reg.registered_at == NOW
    assert reg.content["draw"]["list_size"] == 8
    assert reg.content["frame"]["source"] == SOURCE


def test_a_changed_list_after_a_purchase_was_written_by_the_command(home):
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    prereg_store.authorise_purchase(home.loop, at=NOW.replace(hour=NOW.hour + 1), purpose="x")
    before = (home.loop / "preregistration" / "registrations.jsonl").read_bytes()
    code, out = run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "10",
                    now=NOW.replace(hour=NOW.hour + 2))
    assert code == 1 and "REFUSED" in out and "purchase" in out
    assert (home.loop / "preregistration" / "registrations.jsonl").read_bytes() == before
    code, dry = run(home, "preregister", "--root", str(home.loop), "--list-size", "10",
                    now=NOW.replace(hour=NOW.hour + 2))
    assert code == 1 and "REFUSED" in dry                       # a dry run says it too


def test_the_dry_run_hid_the_lists_it_would_register(home):
    _, out = run(home, "preregister", "--list-size", "8")
    content = prereg.build_content(FRAME, [], list_size=8, source=SOURCE)
    for name in ("A", "B", "C"):
        for day in prereg.list_sessions(content, name):
            assert day.isoformat() in out, (name, day)
    assert "list A" in out and "list B" in out and "list C" in out
    assert "quartile cuts" in out


def test_the_dry_run_said_nothing_of_the_lock(home):
    _, none = run(home, "preregister", "--root", str(home.loop), "--list-size", "8")
    assert "0 earlier registration(s)" in none and "first purchase row: none yet" in none
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    prereg_store.authorise_purchase(home.loop, at=NOW.replace(hour=NOW.hour + 1),
                                    purpose="list C block 1")
    _, locked = run(home, "preregister", "--root", str(home.loop), "--list-size", "8",
                    now=NOW.replace(hour=NOW.hour + 2))
    assert "1 earlier registration(s)" in locked
    assert "first purchase row: 2026-11-17T19:30:00+00:00 (row 1: list C block 1)" in locked
    assert "locked" in locked


def test_the_dry_run_said_nothing_about_the_frame_it_drew_from(home):
    _, out = run(home, "preregister", "--list-size", "8")
    assert f"{len(FRAME)} sessions" in out and "eligible" in out
    assert "1500" in out or "tape" in out


def test_a_frame_that_could_not_be_read_was_drawn_as_empty(home, monkeypatch):
    def broken(*args, **kwargs):
        raise prereg_frame.FrameError("no ohlcv-1m tape file in /x")

    monkeypatch.setattr(prereg_frame, "load_frame", broken)
    code, out = run(home, "preregister")
    assert code == 2 and "no ohlcv-1m" in out


def test_a_draw_that_could_not_be_made_was_drawn_anyway(home, monkeypatch):
    code, out = run(home, "preregister", "--list-size", "5000")
    assert code == 1 and "REFUSED" in out and "holds only" in out


def test_a_bought_list_was_held_out_of_the_next_draw(home):
    """After a list is bought its sessions are on disk and look held. The command hands the loader
    the registered lists, so a second look at the frame reproduces the record."""
    run(home, "preregister", "--list-size", "8")
    assert seen_registered[-1] == frozenset()
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    run(home, "preregister", "--root", str(home.loop), "--list-size", "8")
    content = prereg.build_content(FRAME, [], list_size=8, source=SOURCE)
    expected = set()
    for name in ("A", "B", "C"):
        expected |= prereg.list_members(content, name, include_reserve=True)
    assert seen_registered[-1] == frozenset(expected) and len(expected) > 60


def test_the_options_reached_the_loader(home, synthetic_frame):
    run(home, "preregister", "--tape-cache", "/c", "--data-dir", "/d", "--studied", "/s.txt",
        "--list-size", "8")
    assert synthetic_frame == [("/c", "/d", "/s.txt")]


# ======================================================= the rules and what each one says
def test_a_registered_overnight_rule_was_not_told_it_has_no_list_c(home):
    raw = good_rule(paper_setting=None)
    rule = sc.validate_rule(raw, frozen=home.frozen)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    store.register(home.rules, rule, trials_json=home.trials, now=NOW)
    _, out = run(home, "preregister", "--list-size", "8")
    assert "long_term@one_a_day v1" in out
    assert "list C not applicable" in out
    assert "no out-of-sample regime check" in out
    content = prereg.build_content(FRAME, prereg.rule_entries(store.registered_rules(home.rules)),
                                   list_size=8, source=SOURCE)
    assert sha_in(out) == prereg.content_sha256(content)


def test_a_damaged_registry_was_drawn_from(home):
    raw = good_rule(paper_setting=None)
    rule = sc.validate_rule(raw, frozen=home.frozen)
    store.register(home.rules, rule, trials_json=home.trials, now=NOW)
    log = home.rules / "registry_log.jsonl"
    log.write_text(log.read_text().replace('"seq":1', '"seq":9'))
    code, out = run(home, "preregister")
    assert code == 1 and "damaged" in out


# ==================================================================== purchase-check
def test_a_purchase_check_said_ok_with_no_registration(home):
    code, out = run(home, "purchase-check", "--root", str(home.loop), "--purpose", "list C",
                    "--at", "2026-11-19T20:00:00+00:00")
    assert code == 1 and "REFUSED" in out and "no pre-registration" in out
    assert not home.loop.exists()


def test_a_purchase_check_after_the_registration_was_refused(home):
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    code, out = run(home, "purchase-check", "--root", str(home.loop), "--purpose", "list C",
                    "--at", "2026-11-19T20:00:00+00:00")
    assert code == 0 and out.startswith("OK") and "registration 1" in out
    assert not (home.loop / "preregistration" / "purchases.jsonl").exists()      # read only


def test_a_purchase_check_before_the_registration_was_allowed(home):
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    code, out = run(home, "purchase-check", "--root", str(home.loop), "--purpose", "x",
                    "--at", "2026-11-17T18:00:00+00:00")
    assert code == 1 and "REFUSED" in out and "not before" in out


def test_a_purchase_check_for_a_session_off_the_list_was_allowed(home):
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    code, out = run(home, "purchase-check", "--root", str(home.loop), "--purpose", "x",
                    "--list", "A", "--session", "2020-03-16", "--at", "2026-11-19T20:00:00+00:00")
    assert code == 1 and "2020-03-16" in out
    content = prereg.build_content(FRAME, [], list_size=8, source=SOURCE)
    mine = prereg.list_sessions(content, "A")[0].isoformat()
    code, out = run(home, "purchase-check", "--root", str(home.loop), "--purpose", "x",
                    "--list", "A", "--session", mine, "--at", "2026-11-19T20:00:00+00:00")
    assert code == 0, out


def test_a_purchase_check_wrote_a_row_without_the_record_flag(
        home, the_default_loop_folder_is_a_temporary_one):
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    argv = ("purchase-check", "--root", str(home.loop), "--purpose", "list C block 1",
            "--at", "2026-11-19T20:00:00+00:00")
    run(home, *argv)
    assert prereg_store.first_purchase(home.loop) is None
    code, out = run(home, *argv, "--record")
    assert code == 0 and "recorded" in out
    first = prereg_store.first_purchase(home.loop)
    assert first is not None and first.purpose == "list C block 1"
    code, out = run(home, "purchase-check", "--purpose", "x", "--record",
                    "--at", "2026-11-19T20:00:00+00:00")
    assert code == 1 and "--root" in out
    assert not the_default_loop_folder_is_a_temporary_one.exists()


def test_a_purchase_check_took_a_naive_time(home):
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    code, out = run(home, "purchase-check", "--root", str(home.loop), "--purpose", "x",
                    "--at", "2026-11-19T20:00:00")
    assert code == 2 and "timezone" in out


def test_the_defaults_are_under_the_loops_own_folder():
    args = rule_loop.build_parser().parse_args(["purchase-check", "--purpose", "x"])
    assert args.root is None
    assert REAL_DEFAULT_LOOP_ROOT() == pathlib.Path.home() / ".trading-bot" / "rule_loop"


def test_the_record_a_dry_run_printed_was_valid_json(home):
    run(home, "preregister", "--write", "--root", str(home.loop), "--list-size", "8")
    for line in (home.loop / "preregistration" / "registrations.jsonl").read_text().splitlines():
        json.loads(line)
