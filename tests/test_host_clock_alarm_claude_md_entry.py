"""The CLAUDE.md entry "A host-clock alarm" (HOST-CLOCK-ALARM, 25 Nov 2026), held to his words, to the data and to the code.

These tests read text. They keep an edit from turning a quotation into a paraphrase, and they tie every claim about a file, a test, a constant,
a figure of the real ledger or a rollback to the tree. His one message is compared with the session transcript when it is on this machine
(set TBOT_TRANSCRIPT to use another copy). Each test is named after the mistake it prevents.

**Join-safe by construction (the coordinator's note of 25 Nov 2026).** The entry's range ends at the first following top-level bullet (or the
next section heading), never at a fixed next entry, because other items' entries land beside this one at the join. The rollback order is applied
at the commit that last edited THIS test (``git log -1 -- <this file>``; since the T-STAMP fix of 27 Nov 2026 the pinned ``ORDER_AT``, because ``git log -1`` now names the
T-STAMP commit), not at HEAD, because other items' commits sit on top of it at the join.
A commit the entry names that is not in the history FAILS the build when a ``.git`` exists; the tests skip only when there is no git at all
(an export)."""
from __future__ import annotations

import functools
import json
import os
import pathlib
import re
import statistics
import subprocess

import pytest
from _host_clock_support import DAY_23, DAY_24, FIXTURE
from _transcript_stamp import eastern_stamp

from tbot.ops import clock_lead as cl

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
THIS = "tests/test_host_clock_alarm_claude_md_entry.py"
LEAD = "- **A host-clock alarm: how far this machine's clock is from the venue's"
ORDER_AT = "7ff480ba"
"""T-STAMP (27 Nov 2026): the commit that last edited THIS test before the T-STAMP commit. The rollback order is applied here and no longer at ``git log -1``, which now names the
T-STAMP commit: a clone checked out there holds the page rewrite of dashboard layout C (a later item), and the revert of the page row (``24416b31``) conflicts in ``index.html``."""
BASE = "20529576"
WORDS = (("03:16:22", "I have done it. Okay."),)
HAS_GIT = (ROOT / ".git").exists()


def _flat(text: str) -> str:
    return " ".join(text.split())


def _raw_entry() -> str:
    """From the entry's lead to the first following top-level bullet or section heading (not a fixed next entry)."""
    begin = CLAUDE.index(LEAD)
    ends = [x for x in (CLAUDE.find("\n- **", begin + 1), CLAUDE.find("\n## ", begin + 1)) if x != -1]
    return CLAUDE[begin:min(ends)]


def _entry() -> str:
    return _flat(_raw_entry())


def _git(*args: str, cwd: pathlib.Path = ROOT, check: bool = True) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = "/private/tmp:/tmp"
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=env, check=check)


def test_the_entry_was_written_once_and_in_section_1():
    assert CLAUDE.count(LEAD) == 1, "the entry is missing or was written twice"
    begin = CLAUDE.index(LEAD)
    assert CLAUDE.index("## 1. Time and dates") < begin < CLAUDE.index("## 2. Data honesty")
    assert "\n- **" not in _raw_entry()[3:], "the entry range ran into the next entry"


def test_a_quotation_of_his_was_edited_into_a_paraphrase():
    entry = _entry()
    for stamp, words in WORDS:
        assert f'{stamp} ET: "{words}"' in entry, f"his words of {stamp} ET are not in the entry as he wrote them"
    assert "no words of his" in entry or "gave no words" in entry, "the entry does not say that he gave no words on the alarm"


@functools.lru_cache(maxsize=1)
def _transcript_scan():
    """One streamed pass over the session transcript (close to a gigabyte): ``(his typed messages found, the bot's sntp runs found)``, each
    as a set of ``HH:MM:SS`` Eastern stamps, or ``None`` when the transcript is not on this machine."""
    env = os.environ.get("TBOT_TRANSCRIPT")
    found = [pathlib.Path(env)] if env else sorted(pathlib.Path.home().glob(".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    if not found or not found[0].exists():
        return None
    hits: set[str] = set()
    runs: set[str] = set()
    with found[0].open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            typed = '"type":"user"' in line and any(words in line for _stamp, words in WORDS)
            ran = 'sntp -t 3 time.apple.com' in line and '"type":"assistant"' in line
            if not (typed or ran):
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            clock = eastern_stamp(record)
            if clock is None:
                continue        # T-STAMP (27 Nov 2026): a record with no usable time (an api-request-blob holds the text of his messages) says nothing about when they were sent
            content = (record.get("message") or {}).get("content")
            if typed and record.get("type") == "user":
                texts = [content] if isinstance(content, str) else [c.get("text", "") for c in (content or []) if isinstance(c, dict)]
                for stamp, words in WORDS:
                    if words in texts and clock == f"2026-11-24 {stamp}":
                        hits.add(stamp)          # his typed message is exactly these words, not a report that quotes them
            if ran and record.get("type") == "assistant":
                commands = [str((c.get("input") or {}).get("command", "")) for c in (content or [])
                            if isinstance(c, dict) and c.get("type") == "tool_use"]
                if any("sntp -t 3 time.apple.com" in c for c in commands) and clock[:10] == "2026-11-23":
                    runs.add(clock[11:])
    return hits, runs


def test_a_quotation_of_his_is_not_in_the_transcript():
    scan = _transcript_scan()
    if scan is None:
        pytest.skip("the session transcript is not on this machine")
    hits, _runs = scan
    assert hits == {s for s, _w in WORDS}, f"a quotation or its time is not in the transcript: {hits}"


def test_the_entry_gave_the_operator_an_sntp_he_did_not_run():
    """The `sntp` of 17:05 ET on 23 Nov 2026 was run by the BOT (the assistant's own tool call, 17:05:50 ET), not by the operator. The first
    version of this entry, of the module's docstring, of the test's docstring and of the fixture's note all said 'his own sntp'."""
    entry = _entry()
    assert "the bot's own `sntp -t 3 time.apple.com`" in entry and "17:05:50 ET" in entry and "the bot's `sntp` read 7.918 s" in entry
    forbidden = ("operator's own ``sntp``", "operator's ``sntp``", "operator's own sntp", "his own `sntp`", "his `sntp`")
    texts = {"the entry": entry}
    for rel in ("src/tbot/ops/clock_lead.py", "tests/test_host_clock_alarm.py", "tests/fixtures/host_clock_fills_2026_11_23_24.json"):
        texts[rel] = (ROOT / rel).read_text()
    for where, text in texts.items():
        for phrase in forbidden:
            assert phrase not in text, f"{where} says {phrase!r}"
    scan = _transcript_scan()
    if scan is None:
        pytest.skip("the session transcript is not on this machine")
    _hits, runs = scan
    assert "17:05:50" in runs, f"no assistant tool call ran sntp at 17:05:50 ET on 23 Nov in the transcript: {sorted(runs)}"


def test_the_entry_named_a_median_the_data_does_not_have():
    """'The send time is 4.31 to 21.33 s after the cycle's start (median 12.88, n = 20)': 12.88 is the upper of the two middle values of
    20; the median is their mean, 11.11. The figures are computed here from the fixture (each fill's send time minus its cycle's start)."""
    import datetime as dt

    gaps = sorted((dt.datetime.fromisoformat(r["sent_at"]) - dt.datetime.fromisoformat(r["cycle_at"])).total_seconds()
                  for r in FIXTURE["fills"])
    entry = _entry()
    assert len(gaps) == 20
    assert f"{gaps[0]:.2f} to {gaps[-1]:.2f} s after the cycle's start (median {statistics.median(gaps):.2f}, n = 20)" in entry, "the entry's send-time statistics are not the fixture's"
    assert "median 12.88" not in entry


def test_the_entry_left_out_his_words_the_readings_or_the_limits():
    entry = _entry()
    for needle in ("**The operator's words (Eastern time, copied from the session transcript on 25 Nov 2026).**",
                   "**Readings, said plainly.**", "**What was wrong.**", "**What changes.**", "**Not claimed.**",
                   "**Not locked to paper in code, said plainly.**", "**Rollback.**", "**Deployment.**",
                   "**What a slow clock does on the trading path (read from the code, not run).**",
                   "**Four traps"):
        assert needle in entry, f"the entry has no {needle!r}"


def test_the_entry_promised_profit_or_an_edge():
    entry = _entry().lower()
    assert "changes no decision" in entry and "any edge" in entry
    for bad in ("will make money", "guarantees", "improves profit", "raises the win rate", "the clock is fixed"):
        assert bad not in entry, bad


def test_the_entry_named_a_constant_the_alarm_does_not_have():
    entry = _entry()
    expected = {"HOST_CLOCK_ALARM_ENABLED": True, "WARN_S": 2.0, "CRITICAL_S": 15.0, "LEAD_BELIEVED_MAX_S": 60.0,
                "FILL_AFTER_SEND_BELIEVED_S": 120.0, "REPEAT_EVERY_S": 3600.0, "LOCK_WAIT_S": 0.2, "DISAGREE_SLACK_S": 0.5,
                "FIRST_READ_FILLS": 400, "WINDOW_ORDERS": 3, "BUSY_LINE_AFTER": 5}
    for name, value in expected.items():
        assert f"`{name} = {value}`" in entry, f"the entry does not state `{name} = {value}`"
        assert getattr(cl, name) == value, f"the entry says {name} = {value}; the code holds {getattr(cl, name)}"


def test_the_entry_said_a_new_key_was_added_to_the_settings():
    """The switch is a module constant: a new ``DEFAULTS`` key would move the frozen configuration the nightly loop's rule hashes are made from."""
    from tbot import config

    assert [k for k in config.DEFAULTS if "clock" in k.lower()] == [], "a clock key was added to DEFAULTS"
    entry = _entry()
    assert "no new `DEFAULTS` key" in entry and "no settings row" in entry


def test_the_entry_figures_drifted_from_the_replay_of_the_real_fills():
    """The two intervals and the lead ranges the entry quotes are computed here from the fixture (the 20 real fills)."""
    entry = _entry()

    def interval(rows):
        points = [cl.fill_point(r["sent_at"], r["filled_at"], r["rested_s"], fill_id=r["fill_id"], order_id=r["order_id"]) for r in rows]
        reading = cl.assess(points)
        return reading, round(reading.offset_lo_s, 2), round(reading.offset_hi_s, 2)

    fast, lo23, hi23 = interval(DAY_23)
    ok, lo24, hi24 = interval(DAY_24)
    assert fast.state == "fast" and ok.state == "ok"
    assert f"[{lo23:+.2f}, {hi23:+.2f}] s" in entry and f"[{lo24:+.2f}, {hi24:+.2f}] s" in entry
    leads23 = sorted(cl.fill_point(r["sent_at"], r["filled_at"], r["rested_s"]).lead_s for r in DAY_23)
    leads24 = sorted(cl.fill_point(r["sent_at"], r["filled_at"], r["rested_s"]).lead_s for r in DAY_24)
    assert f"{leads23[0]:+.2f} / " in entry and f"{leads23[-1]:+.2f} s" in entry
    assert f"{leads24[0]:+.2f} / " in entry and f"{leads24[-1]:+.2f} s" in entry
    assert (len(DAY_23), len(DAY_24)) == (8, 12) and "8 fills" in entry and "12 fills" in entry


def test_the_entry_named_a_file_or_a_test_that_does_not_exist():
    raw = _raw_entry()
    block = raw[raw.index("Files:"):]
    files = set(re.findall(r"`((?:src|tests|scripts|docs)/[A-Za-z0-9_./-]+\.(?:py|html|md|json))`", block))
    assert len(files) >= 10, files
    for rel in sorted(files):
        if rel.startswith("docs/audit/"):
            continue
        assert (ROOT / rel).exists(), f"the entry names {rel}, which is not on the tree"
    sources = "\n".join(p.read_text() for p in sorted((ROOT / "tests").glob("test_host_clock_alarm*.py")))
    named = set(re.findall(r"`(test_[a-z0-9_]+)`", block))
    assert len(named) >= 25, len(named)
    for test in sorted(named):
        assert f"def {test}(" in sources, f"the entry names {test}, which no host-clock test file defines"


def test_the_entry_said_the_alarm_has_a_control_or_a_route():
    entry = _entry()
    assert "no new control, route, request or POST" in entry or "No new control, route, request or POST" in entry
    page = (ROOT / "src" / "tbot" / "web" / "static" / "index.html").read_text()
    assert page.count("hostClockCell(") >= 2


def test_the_post_mortem_entry_kept_its_claim_that_no_alarm_was_built():
    """The HOST-CLOCK entry says 'A clock alarm (`host_lead_s` over 2 s) is not built'. It carries a dated pointer here, and the
    sentence is left as the record of 24 Nov."""
    assert "A clock alarm (`host_lead_s` over 2 s) is not built (brief Q2)" in CLAUDE
    assert "*Amended 25 Nov 2026 (HOST-CLOCK-ALARM; the entry below)." in CLAUDE


# ============================================================================ the rollback, and the commits it names
def _named_shas() -> list[str]:
    raw = _raw_entry()
    match = re.search(r"`git revert --no-commit((?: [0-9a-f]{8})+)`", raw)
    assert match, "the entry gives no `git revert --no-commit <sha> ...` order"
    return match.group(1).split()


def test_the_entry_named_a_commit_that_is_not_in_the_history():
    """A missing sha FAILS when there is a ``.git`` (a squash, a rebase or a typo made it vanish); the test skips only with no git."""
    if not HAS_GIT:
        pytest.skip("no git history here (an export)")
    shas = _named_shas()
    assert len(shas) >= 4 and len(set(shas)) == len(shas)
    missing = [s for s in shas if _git("cat-file", "-e", f"{s}^{{commit}}", check=False).returncode != 0]
    assert not missing, f"the entry names commits that are not in the history: {missing}"
    assert _git("cat-file", "-e", f"{BASE}^{{commit}}", check=False).returncode == 0, f"the base {BASE} is not in the history"


def test_the_rollback_order_conflicted_where_other_items_sit_on_top(tmp_path):
    """Applied on a shared clone, at the commit that last edited THIS test (not at HEAD: other items' commits sit on top at the join),
    newest first: clean, and ``src`` and ``scripts`` equal the base afterwards."""
    if not HAS_GIT:
        pytest.skip("no git history here (an export)")
    shas = _named_shas()
    tip = _git("rev-parse", f"{ORDER_AT}^{{commit}}", check=False).stdout.strip()
    assert tip, f"{ORDER_AT} is not a commit here"
    assert _git("log", "-1", "--format=%H", tip, "--", THIS).stdout.strip() == tip, f"{ORDER_AT} is not a commit that edited this test"
    clone = tmp_path / "clone"
    _git("clone", "--shared", "--quiet", "--no-checkout", str(ROOT), str(clone), cwd=tmp_path)
    _git("checkout", "--quiet", "--detach", tip, cwd=clone)
    done = _git("revert", "--no-commit", *shas, cwd=clone, check=False)
    assert done.returncode == 0, f"the entry's revert order does not apply at {tip[:8]}: {done.stdout[-400:]} {done.stderr[-400:]}"
    same = _git("diff", "--quiet", BASE, "--", "src", "scripts", cwd=clone, check=False)
    assert same.returncode == 0, "after the revert, src or scripts differs from the base"
