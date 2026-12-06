"""The CLAUDE.md entry of REACHABLE-RANGE (option B, 26 Nov 2026), and its dated pointer, held to the code, the repository and the transcript.

The entry is "The reachable range of a `long_term` buy: how far TSLA usually moves before the same-day sale, recorded at the buy and printed on
the card", filed in section 4 right after LONG-TERM-ENTRY-RECORD, with a dated pointer at the end of that entry. These tests read text. They keep
an edit from putting a paraphrase in his mouth, tie each claim about a file, a test, a key, a number and a rollback to the tree, and keep the
pointer where the older entry can be found. Each test is named after the mistake it prevents.

**Join-safe by construction** (the pattern of ``tests/test_remove_pyth_claude_md_entry.py``). Other items' entries land beside this one at the
join. So (1) the entry's text ends at the first following top-level bullet (``"\\n- **"``) or the next section heading, never at a fixed
next-entry heading; (2) the stated revert order is APPLIED in a throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE
(``git log -1 --format=%H -- <this file>``), never at HEAD; and (3) a sha that is not a commit FAILS when a ``.git`` exists (a skip is for an export
with no git at all).
"""
from __future__ import annotations

import ast
import datetime as dt
import itertools
import json
import mmap
import os
import pathlib
import re
import subprocess
from zoneinfo import ZoneInfo

import pytest

import tbot.config as cfg
import tbot.paper_trading.compute.long_term_entry_record as rec
from tbot.data.bars import Bar, BarSeries
from tbot.market_calendar import session_for
from tests._order_sites import assert_order_sites

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")
ENTRY_TEST = "tests/test_reachable_range_claude_md_entry.py"
LEAD = ("- **The reachable range of a `long_term` buy: how far TSLA usually moves before the same-day sale, recorded at the buy and printed on the "
        "card (REACHABLE-RANGE, option B, 26 Nov 2026)")
RECORD_LEAD = "- **What a `long_term` buy looked like when it was made: the entry record (LONG-TERM-ENTRY-RECORD, 24 Nov 2026)"
FLOOR_LEAD = "- **A profit floor for `long_term`: an armed lot is sold back at its price paid (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026)"
POINTER = ('*Amended 26 Nov 2026 (REACHABLE-RANGE, option B; the entry "The reachable range of a `long_term` buy" below in this section).*')
BASE = "1590431c"
"""The live ``base_tsla`` this build was made on (the head of P1's fix round 1)."""
ORDER_AT = "71abfab8"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
CODE_COMMITS = ("3a5643d4", "a3830acc", "3dc9639a", "91c6b99f", "4f5e0b63", "c00fb93d", "de251822", "bd609322", "4488b3cf", "47969e19", "4b92587c", "b7f18f49")
"""The commits of this build before the commit that last edited this test, newest first. The commit that last edited this test is reverted first and
is not named (it cannot name itself)."""
TEST_FILES = ("tests/test_long_term_reach_range_math.py", "tests/test_long_term_reach_range_wiring.py", "tests/test_long_term_reach_range_readers.py",
              "tests/test_reach_lines_cannot_reach_the_live_desk.py", ENTRY_TEST)

# His words, as he typed them, with the Eastern time the transcript gives each. Both were typed between turns (``user`` records) and each is the whole message.
WORDS = (
    ("2026-11-25 12:02:07", "do you do a details research on this and once good add the build file and plan for it. once confirm we can start i will give go"),
    ("2026-11-26 20:28:32", "can you get done all items as the agents get freed? all waiting items by tmw mng open"),
)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _bounds(claude: str, lead: str = LEAD) -> tuple[int, int]:
    """An entry runs from its lead to the first top-level bullet after it, or to the next section heading."""
    begin = claude.index(lead)
    after = claude.find("\n- **", begin + 1)
    heading = claude.find("\n## ", begin + 1)
    return begin, min(x for x in (after, heading, len(claude)) if x != -1)


def _raw(claude: str = CLAUDE, lead: str = LEAD) -> str:
    begin, end = _bounds(claude, lead)
    return claude[begin:end]


def _entry(claude: str = CLAUDE) -> str:
    return _flat(_raw(claude))


def _section(entry: str, start: str, stop: str) -> str:
    return entry[entry.index(start):entry.index(stop)]


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """Section 4 (risk and money), right after the entry record's entry and before the profit floor's: the only position that survives other
    entries landing beside it."""
    at = CLAUDE.index
    assert at("## 4. Risk and money") < at(RECORD_LEAD) < at(LEAD) < at(FLOOR_LEAD) < at("## 5. Learning integrity")
    assert _bounds(CLAUDE, RECORD_LEAD)[1] == at(LEAD) - 1, "the new entry does not start right after the entry record's entry"


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry is cut at the first top-level bullet that follows it. Plant a neighbour after it (another build merged into the join) and
    require the same text, the same names and the same revert order."""
    _begin, end = _bounds(CLAUDE)
    neighbour = ("\n- **ZZPLANTED-NEIGHBOUR (join test).** Not this entry.\n\n"
                 "  Files: `src/tbot/zz_not_this.py`. Tests: `tests/test_zz_not_this.py`. Tests named after the mistake: "
                 "`test_zz_not_this_one`, `test_zz_nor_this_one`.\n")
    planted = CLAUDE[:end] + neighbour + CLAUDE[end:]
    assert _entry(planted) == _entry(CLAUDE)
    assert "ZZPLANTED" not in _entry(planted) and "zz_not_this" not in _entry(planted)


def test_the_pointer_was_missing_or_not_at_the_end_of_the_record_entry():
    """The dated pointer is INSIDE the entry record's entry, once, after the join paragraph of wave 5, and it is the last paragraph of that entry. It
    says what changed: a fifth group, the version still 1, the readers that print it, and that the text above stays as the record of 24 Nov."""
    begin, end = _bounds(CLAUDE, RECORD_LEAD)
    text = CLAUDE[begin:end]
    assert CLAUDE.count(POINTER) == 1 and POINTER in text, "the pointer is not inside the entry record's entry"
    assert text.index("What the verifier found, and the join (wave 5, 24 Nov 2026)") < text.index(POINTER)
    after = text[text.index(POINTER):]
    assert "\n- **" not in after, "another entry starts inside the pointer"
    note = _flat(after)
    for needle in ("fifth group", "`reach`", "the version stays 1", "INV-04", "the paper trade card", "the evening review",
                   "no new `DEFAULTS` key", "The text above stays as the record of 24 Nov."):
        assert needle in note, f"the pointer does not say {needle!r}"


# ---------------------------------------------------------------------------------------------- his words
def _transcript() -> pathlib.Path | None:
    env = os.environ.get("TBOT_TRANSCRIPT")
    if env:
        path = pathlib.Path(env)
        return path if path.exists() else None
    found = sorted(pathlib.Path.home().glob(".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    return found[0] if found else None


def _text_of(content) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(x, dict) and x.get("type") == "text" for x in content):
        return "\n".join(x.get("text", "") for x in content)
    return None


def _message_text(record: dict) -> str | None:
    """The text of a message of his: one typed between turns (a ``user`` record), or one typed while a turn runs (a ``queue-operation`` ``enqueue``
    and an ``attachment`` of type ``queued_command``)."""
    kind = record.get("type")
    if kind == "queue-operation":
        content = record.get("content")
        return content if record.get("operation") == "enqueue" and isinstance(content, str) else None
    if kind == "attachment":
        attachment = record.get("attachment") or {}
        return _text_of(attachment.get("prompt")) if attachment.get("type") == "queued_command" else None
    if kind != "user":
        return None
    return _text_of((record.get("message") or {}).get("content"))


def _message_at(mm: mmap.mmap, words: str, stamp: str) -> str | None:
    """The WHOLE text of a message of his that holds ``words`` and whose Eastern time is ``stamp``, or ``None``. A record that merely QUOTES his words
    (the coordinator's relay of them, an agent's report) has another time and does not count."""
    needle = json.dumps(words, ensure_ascii=False)[1:-1].encode()
    seen: set[int] = set()
    at = mm.find(needle)
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen:
            seen.add(start)
            head = mm[start:start + 3000]
            if (b'"type":"user"' in head or b'"type":"queue-operation"' in head
                    or b'"queued_command"' in mm[start:min(end, start + 20000)]):
                try:
                    record = json.loads(mm[start:end])
                except ValueError:
                    record = {}
                text = _message_text(record)
                when = record.get("timestamp")
                if text is not None and words in text and when:
                    moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ET)
                    if moment.strftime("%Y-%m-%d %H:%M:%S") == stamp:
                        return text
        at = mm.find(needle, end)
    return None


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each quotation of his in the entry is in a message of his, at the time the entry gives (Eastern), and is the WHOLE of that message. A paraphrase
    inside quote marks reached this file as his words more than once (RULES-6). Skipped where the session transcript is not on the machine (set
    TBOT_TRANSCRIPT to use another copy)."""
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    missing = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, words in WORDS:
            whole = _message_at(mm, words, stamp)
            if whole is None:
                missing.append((stamp, "not found at that time"))
            elif whole.strip() != words.strip():
                missing.append((stamp, f"the message goes on or begins earlier: {whole[:70]!r}"))
    assert not missing, f"a message of his is not in the transcript at the time the entry gives, or is longer than the entry's quotation: {missing}"


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The entry quotes his two messages as he typed them, at the time he typed them, and quotes nothing else as his: every timed quotation in it is
    one of the two."""
    entry = _entry()
    words = _section(entry, "**His words", "**Readings, said plainly.**")
    for stamp, text in WORDS:
        assert f"{stamp[11:]} ET" in words and f'"{text}"' in words, f"his words of {stamp} are not in the entry as he typed them"
    quoted = re.findall(r'(\d\d:\d\d:\d\d) ET[^"]{0,160}: "', entry)
    assert sorted(quoted) == sorted(stamp[11:] for stamp, _ in WORDS), quoted
    assert "Wed 25 Nov 2026" in words and "Thu 26 Nov 2026" in words and "typed between turns" in words and "the whole message" in words


def test_the_entry_said_a_reading_was_his_word():
    """The readings are readings: his 26 Nov message is read by the coordinator as his go on A and B and that is not his sentence about B; he gave no
    number; the brief's defaults answered its open questions."""
    entry = _entry()
    readings = _section(entry, "**Readings, said plainly.**", "**Why.**")
    for needle in ("**That is a reading, not his sentence about B:**", "he did not name B, the entry record or the trade card", "He gave no number",
                   "the researcher's, fixed before the data was read", "answered with its defaults, not by him", "option A", "Nothing here is live before the coordinator's go-live",
                   "nothing merges into `base_tsla` before every gate has passed"):
        assert needle in readings, f"the readings do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the claims, held to the code
def test_the_entry_named_a_key_the_group_does_not_hold():
    """The 22 keys the entry lists are the keys of the group, in the order of the code (``REACH_FIELDS``) and of the brief."""
    entry = _entry()
    changes = _section(entry, "**What changes.**", "**What does not change.**")
    listed = re.search(r"every one present in every record[^:]*: (.*?)\. Rounding is", changes)
    assert listed, "the entry lists no keys"
    keys = re.findall(r"`([a-z0-9_]+)`", listed.group(1))
    assert tuple(keys) == tuple(rec.REACH_FIELDS) and len(keys) == 22, keys
    assert "The group has 22 keys" in changes


def test_the_numbers_in_the_entry_were_not_the_constants():
    """Each number the entry states is the constant or the arithmetic in the code."""
    entry = _entry()
    assert rec.REACH_MIN_RETURNS == 5 and "`REACH_MIN_RETURNS` (5) returns" in entry and '"N returns, under 5"' in entry
    assert round(rec.REACH_QUANTILE, 4) == 0.6745 and "`REACH_QUANTILE` (0.6745, the 75th percentile of the standard normal)" in entry
    assert rec.ENTRY_RECORD_VERSION == 1 and "`ENTRY_RECORD_VERSION` stays 1" in entry
    assert rec.REACH_GROUP_ENABLED is True and "`REACH_GROUP_ENABLED = False`" in entry
    # the sale instants the entry states are the calendar's close less the engine's window
    half = session_for(dt.date(2026, 11, 27)).close - dt.timedelta(minutes=20)
    normal = session_for(dt.date(2026, 11, 25)).close - dt.timedelta(minutes=20)
    eve = session_for(dt.date(2026, 12, 31)).close - dt.timedelta(minutes=30)
    assert half.strftime("%H:%M") == "12:40" and normal.strftime("%H:%M") == "15:40" and eve.strftime("%H:%M") == "15:30"
    assert "15:40 ET on a normal day, 15:30 on the two days before a release and on the day of an after-the-close release, and **12:40 on a 13:00 half day**" in entry
    assert half.isoformat() == "2026-11-27T12:40:00-05:00" and "`2026-11-27T12:40:00-05:00`, `flatten_min` 20.0" in entry
    assert "Rounding is 7 digits for the volatility, 4 for dollars, 6 for fractions and 4 for ratios" in entry
    source = (ROOT / "src" / "tbot" / "paper_trading" / "compute" / "long_term_entry_record.py").read_text()
    assert "_rd(sigma, 7)" in source and "_rd(one_usd, 4)" in source and "_rd(one_pct, 6)" in source and "_rd(abs(target) / move, 4)" in source


def test_the_fixture_numbers_in_the_entry_were_not_the_codes():
    """The three real orders the entry names (10:01, 12:24 and 13:48 ET on 25 Nov): the ratios, the return counts and the minutes it states are the
    ones the built group gives on the fixture."""
    data = json.loads((ROOT / "tests" / "fixtures" / "reach_range_tsla_1m_2026_11_25.json").read_text())
    rows = [(Bar(ts=dt.datetime.fromisoformat(b[0]), open=b[2], high=b[3], low=b[4], close=b[5], volume=b[6]), dt.datetime.fromisoformat(b[1]))
            for b in data["bars"]]
    got = []
    for order in data["orders"]:
        at = dt.datetime.fromisoformat(order["at"])
        series = BarSeries("TSLA", "1m", [bar for bar, final in rows if final <= at])
        got.append(rec.reachable_range(series, at=at, needed=order["needed"], flatten_min_of=lambda now: 20.0, same_day_only=True))
    entry = _entry()
    assert "target ratio 0.45, 0.96 and 1.01, stop ratio 0.33, 0.72 and 0.72, from 30, 173 and 256 returns, with 339, 195 and 112 minutes to the 15:40 sale" in entry
    assert [f"{g['target_reach_ratio']:.2f}" for g in got] == ["0.45", "0.96", "1.01"]
    assert [f"{g['stop_reach_ratio']:.2f}" for g in got] == ["0.33", "0.72", "0.72"]
    assert [g["sigma_n"] for g in got] == [30, 173, 256] and [round(g["minutes_left"]) for g in got] == [339, 195, 112]
    assert "$16.38 (09:49 ET on 25 Nov, 351 minutes left) to $1.58 (15:21 ET on 24 Nov, 18 minutes left)" in entry


def test_the_entry_called_a_setting_a_key_it_is_not():
    """The group has no settings key and no pin: the switch is a module constant, and the entry says so (a key would move the rule-loop freeze)."""
    entry = _entry()
    # ``loser_cut_reach_dollars`` is the older loser cut's own key (the word "reach" is a coincidence); any other key named for reach is new
    assert not [k for k in cfg.DEFAULTS if "reach" in k and k != "loser_cut_reach_dollars"], "the group gained a DEFAULTS key"
    for needle in ("**Not locked to paper in code, said plainly.**", "have no setting, no `TBOT_*` variable and no pin", "`LONG_TERM_PINNED`",
                   "No new `DEFAULTS` key, so the frozen configuration of the rule loop, its hashes and the registration pins do not move",
                   "`long_term_entry_record_enabled`", "`LONG_TERM_ENTRY_RECORD_ROLLBACK`"):
        assert needle in entry, needle
    assert "long_term_entry_record_enabled" in cfg.DEFAULTS and cfg.LONG_TERM_ENTRY_RECORD_ROLLBACK == {"long_term_entry_record_enabled": False}


def test_the_entry_order_sites_were_not_the_counts_the_code_has():
    """The entry says no order site was added: the counts are the engine's and the app's."""
    assert "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`" in _entry()
    engine = (ROOT / "src" / "tbot" / "engine.py").read_text()
    app = (ROOT / "src" / "tbot" / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)


def test_the_entry_hid_the_unbound_local_it_found():
    """The defect the tests of the module could not see, found by ``ruff`` before any commit, is said, with the alias that fixes it and the test that drives
    the real closure; and the alias is in the code."""
    entry = _entry()
    for needle in ("A defect the tests of the module could not see, found by `ruff` (F823) before any commit", "`UnboundLocalError`",
                   "`engine_exit_rules`", "a test drives the REAL closure"):
        assert needle in entry, needle
    source = (ROOT / "src" / "tbot" / "app.py").read_text()
    assert "engine_exit_rules = exit_rules" in source and "exit_rules=engine_exit_rules)" in source


def test_the_entry_said_the_range_was_a_forecast():
    """The entry calls the ratio a description, says IV flat and before fees, and never uses a word of probability for it; it says what is not claimed."""
    entry = _entry()
    assert "a description, not a forecast" in entry and "IV flat" in entry and "before fees" in entry
    changes = _section(entry, "**What changes.**", "**What does not change.**")
    assert "never uses a word of probability" in changes and 'never "probability"' in entry
    not_claimed = _section(entry, "**Not claimed.**", "**Not locked to paper in code, said plainly.**")
    for needle in ("Any edge.", "predicts a win, a target or a stop", "That the ratio is calibrated", "That five returns are enough", "about 32% at 5 returns and 13% at 30",
                   "FINAL bars only", "nothing did"):
        assert needle in not_claimed, needle


def test_the_entry_left_out_what_does_not_change():
    entry = _entry()
    does_not = _section(entry, "**What does not change.**", "**What the real data says")
    for needle in ("No order, limit, size, rule, setting or exit", "stays 1", "INV-04", "`RECORD_GROUPS`", "`eod_review.py` and `daily_invariants.py` are not edited",
                   "No new `DEFAULTS` key", "No page shows the group"):
        assert needle in does_not, needle


def test_the_entry_gave_a_measurement_without_its_label():
    """Each measured figure carries its label (M builder, R the research, S the researcher's simulation) and the honest limit of the factor is said."""
    entry = _entry()
    data = _section(entry, "**What the real data says", "**Not claimed.**")
    for needle in ("labels: M measured by the builder on 26 Nov 2026, read only; R taken from the research and not measured again",
                   "the largest difference in any ratio, gain, loss or volatility is 0.00005: rounding", "13 of the 15 get numbers",
                   "(M, `nice 19`, a loaded host, the median of 300 calls)", "0.79 ms on a tape of 1,690 bars", "1.18 ms on 2,206 bars",
                   "(S, the researcher's simulation of 20,000 driftless walks)", "4% (360 minutes left) to 18% (20 minutes left) LOWER"):
        assert needle in data, needle
    why = _section(entry, "**Why.**", "**What changes.**")
    assert "R: taken from `docs/audit/research/dynamic-take-profit-2026-11-25.md`" in why and "not a finding" in why and "one regime" in why


def test_the_entry_gave_a_first_live_check_the_bot_cannot_pass():
    """Fri 27 Nov closes at 13:00 ET, so the first long_term entry after the restart has its sale at 12:40: the entry states the check, and the one
    restart, with its hours."""
    entry = _entry()
    deploy = _section(entry, "**Deployment.**", "**Gates, said plainly.**")
    for needle in ("one restart while flat, outside 09:30 to 16:00 ET on a trading day and outside 05:45 to 06:15 ET", "the rollback branch", "blue-green boot check",
                   "Nothing to clear", "**First live check:**", "Fri 27 Nov 2026 closes at 13:00 ET", "12:40"):
        assert needle in deploy, needle
    assert session_for(dt.date(2026, 11, 27)).close.strftime("%H:%M") == "13:00"
    for path in ("src/tbot/app.py", "src/tbot/learning/long_term_entry_readings.py", "src/tbot/paper_trading/compute/long_term_entry_record.py"):
        assert f"`{path}`" in deploy and (ROOT / path).exists(), path


def test_the_entry_said_a_gate_it_did_not_run_as_run():
    """The adversarial review, the independent verifier and the full suite are the coordinator's: the entry says the builder did not run them."""
    gates = _section(_entry(), "**Gates, said plainly.**", "Files:")
    for needle in ("Tests first:", "put", "defects back one at a time in a scratch export of the head (never in the worktree)", "`ruff check` on every changed file is clean",
                   "`scripts/validate_requirements.py --dead` exits 0", "the guard family", "**Not run by the builder and not claimed:**", "the adversarial review, the independent verifier "
                   "and the full suite on the exact commit"):
        assert needle in gates, needle
    assert "@@" not in _entry(), "a placeholder of the draft is still in the entry"


# ---------------------------------------------------------------------------------------------- files and tests named
def _named(path: pathlib.Path) -> set[str]:
    return {n.name for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.FunctionDef)}


def test_the_entry_named_a_test_or_a_file_that_does_not_exist():
    """Every ``src/``, ``tests/``, ``scripts/`` and tracked ``docs/`` path the entry names exists, except the file this build adds and the brief (local
    only); every test it names is a function in one of the files of this build."""
    entry = _entry()
    paths = set(re.findall(r"`((?:src/tbot|tests|scripts)/[A-Za-z0-9_./]+\.(?:py|json))`", entry))
    paths |= {"docs/PLAN-2026-11-25-EVENING-BUILD.md"}
    assert "docs/PLAN-2026-11-25-EVENING-BUILD.md" in entry
    assert "`src/tbot/research/reach_lines.py`" in entry and "`tests/fixtures/reach_range_tsla_1m_2026_11_25.json`" in entry
    for path in sorted(paths):
        assert (ROOT / path).exists(), f"the entry names {path}, which does not exist"
    named = set(re.findall(r"`(test_[a-z0-9_]+)`", entry))
    assert len(named) >= 40, len(named)
    have: set[str] = set()
    for name in (*TEST_FILES, "tests/test_the_entry_record_reached_a_decision.py", "tests/test_long_term_entry_record_math.py",
                 "tests/test_long_term_entry_record_wiring.py"):
        have |= _named(ROOT / name)
    assert not (named - have), f"the entry names tests that do not exist: {sorted(named - have)}"


def test_the_entry_missed_a_test_of_the_build():
    """Every test function of the four new test files is named in the entry (a test not named is a test nobody can find from the entry)."""
    entry = _entry()
    unnamed: list[str] = []
    for name in TEST_FILES:
        for test in sorted(_named(ROOT / name)):
            if test.startswith("test_") and f"`{test}`" not in entry:
                unnamed.append(f"{name}::{test}")
    assert not unnamed, f"tests of the build that the entry does not name: {unnamed}"


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env(ceiling=None):
    """The environment without any inherited ``GIT_*`` variable, and, for a scratch clone, ``GIT_CEILING_DIRECTORIES`` set to the folder above it: this
    machine's home folder is itself a git repository, and a git command that cannot find its own repository must not walk up into that one."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if ceiling is not None:
        env["GIT_CEILING_DIRECTORIES"] = str(ceiling)
    return env


def _git(cwd, *args, timeout=300, ceiling=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(ceiling))


def _order() -> list[str]:
    entry = _entry()
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "the entry states no `git revert --no-commit ...` order"
    return found.group(1).split()


def test_the_stated_order_was_not_newest_first():
    """The order is the commits of ``CODE_COMMITS``, in that order, and each is an ancestor of the one before it (so reverting newest first never reverts a
    commit before one that depends on it). A sha that is not a commit FAILS when a ``.git`` exists."""
    shas = _order()
    assert tuple(shas) == CODE_COMMITS, f"the entry's order {shas} is not the commits of the build {CODE_COMMITS}"
    assert len(shas) == len(set(shas)) >= 4
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the entry) is not a commit here"
    for newer, older in itertools.pairwise(shas):
        assert _git(ROOT, "merge-base", "--is-ancestor", older, newer).returncode == 0, f"{older} is not an ancestor of {newer}: the order is not newest first"


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the module
    docstring), with that commit reverted first as the entry says. It applies with no conflict and the whole tree is the base's afterwards (``1590431c``),
    with nothing left behind, the five new files gone and the three changed tests back. A sha that is not a commit FAILS here when a ``.git`` exists; with
    no ``.git`` (an export) the test is skipped."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", ENTRY_TEST)
    assert last.returncode == 0 and last.stdout.strip().startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {ENTRY_TEST}"
    entry_commit = last.stdout.strip()
    clone = tmp_path / "clone"
    ceiling = tmp_path.parent
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone), ceiling=ceiling)
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commit, ceiling=ceiling).returncode == 0, f"could not check out {entry_commit} in the clone"
    done = _git(clone, "revert", "--no-commit", entry_commit, *shas, ceiling=ceiling)
    assert done.returncode == 0, f"git revert --no-commit {entry_commit[:8]} {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE, ceiling=ceiling).returncode == 0, f"the tree is not the text of {BASE} after the revert order"
    assert _git(clone, "diff", "--cached", "--quiet", BASE, ceiling=ceiling).returncode == 0, f"the index is not the text of {BASE}"
    stray = _git(clone, "ls-files", "--others", "--exclude-standard", ceiling=ceiling).stdout.split()
    assert not stray, f"the revert order left files behind: {stray}"
    for path in (*TEST_FILES, "src/tbot/research/reach_lines.py", "tests/fixtures/reach_range_tsla_1m_2026_11_25.json"):
        assert not (clone / path).exists(), f"{path} is still there after the revert order"
    assert "def reachable_range" not in (clone / "src/tbot/paper_trading/compute/long_term_entry_record.py").read_text()
    assert "reach" not in (clone / "tests/test_the_entry_record_reached_a_decision.py").read_text().split("READERS =")[1].split("\n")[0]
