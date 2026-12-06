"""The CLAUDE.md entry of N1 (the second TSLA price asked only inside the exchange's extended session, 26 Nov 2026), held to the code, the repository and the transcript.

The entry is "The second TSLA price is asked only inside the exchange's extended session: ... (N1, 26 Nov 2026)", filed in section 2 right after the P1 entry
it stands on. Beside it stands a dated paragraph at the top of the file (N1 comes out before P1). These tests read text. They keep an edit from putting a
paraphrase in his mouth, tie each claim about a file, a test, a number, a sentence and a rollback to the tree, and keep the paragraph at the top where a
reader who wants to roll back will find it. Each test is named after the mistake it prevents.

**Join-safe by construction** (the pattern of ``tests/test_remove_pyth_claude_md_entry.py``). Other items' entries land beside this one at the join. So
(1) the entry's text ends at the first following top-level bullet (``"\\n- **"``) or the next section heading; (2) the stated revert order is APPLIED in a
throwaway shared clone checked out at the commit that LAST EDITED THIS TEST FILE, never at HEAD; and (3) a sha that is not a commit FAILS when a ``.git``
exists (a skip is for an export with no git at all).
"""
from __future__ import annotations

import ast
import contextlib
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

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
ET = ZoneInfo("America/New_York")
ENTRY_TEST = "tests/test_night_quote_claude_md_entry.py"
ORDER_AT = "d6f31c75"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
LEAD = ("- **The second TSLA price is asked only inside the exchange's extended session: the loop no longer asks the stockanalysis quote at night, on "
        "weekends or on market holidays, and the page says \"not asked\" where it said \"no reading\" (N1, 26 Nov 2026)")
P1 = "- **The Pyth standby price source was removed: the bot asks nobody for a TSLA price it cannot read (P1, 26 Nov 2026)"
P1_ENTRY_TEST = "tests/test_remove_pyth_claude_md_entry.py"
BASE = "1590431c"
"""The head of P1 that this build was made on (P1 is in its final checks on 26 Nov 2026; the coordinator merges it before N1)."""
P1_TREE = "b1c52a8e"
"""The live ``base_tsla`` before P1: P1's own order leaves its tree."""
CODE_COMMITS = ("3a1b45b1", "34a3cc98", "e55fbb21", "dc40805e", "3a87c840", "31f13954")
"""The commits of this build before the commit that last edited this test, newest first: the two of fix round 1 (the code, then the tests first), the commit
of the first entry, and the three of the first build. The commit that last edited this test is reverted first and is not named (it cannot name itself)."""
TESTS_FILE = "tests/test_the_second_price_was_asked_at_night.py"

QUESTION = ("Second TSLA price at night: the bot asks stockanalysis.com for TSLA's price every minute, all day: about 1,380 requests a day, only 389 of them "
            "in market hours. In market hours it is the only check on Webull's TSLA price and it feeds the price chip. At night it only repeats the last "
            "close, and the bot already ignores it then. Stop asking at night?")
ANSWER = ("2026-11-26 13:52:25", "Yes, 04:00-20:00 only (Recommended)")
OPTION_TEXT = ("2026-11-26 13:50:52", "Ask only from 04:00 to 20:00 ET on trading days. Saves about 480 requests a day and all of them on weekends and "
                                      "holidays. No change to trading or to the page in market hours.")
GO = ("2026-11-26 14:16:20",
      "Once everything is done, just in sequence, I can use just start everything. Can you start everything if you have any questions, ask me right now "
      "because I'll not be available for next 1 or 2 hours. So if you're okay, just follow the regular process what we follow every day. Do research, "
      "find 100% sure, find all the gaps, then start implementation. Safe merge. Once everything is done, just whatever you're doing, you have to update "
      "in the plan as well. I mean the we have a .md file, right? Evening build.md file, right? Add in that.")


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
    """Section 2 (data honesty), after the P1 entry it stands on and before the model boundary: the only position that survives other entries landing
    beside it."""
    at = CLAUDE.index
    assert at("## 2. Data honesty") < at(P1) < at(LEAD) < at("## 3. The model boundary")


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry is cut at the first top-level bullet that follows it. Plant a neighbour after it (another build merged into the join) and require the
    same text, the same names and the same revert order."""
    _begin, end = _bounds(CLAUDE)
    neighbour = ("\n- **ZZPLANTED-NEIGHBOUR (join test).** Not this entry.\n\n"
                 "  Files: `src/tbot/zz_not_this.py`. Tests: `tests/test_zz_not_this.py`. Tests named after the mistake: "
                 "`test_zz_not_this_one`, `test_zz_nor_this_one`.\n")
    planted = CLAUDE[:end] + neighbour + CLAUDE[end:]
    assert _entry(planted) == _entry(CLAUDE)
    assert "ZZPLANTED" not in _entry(planted) and "zz_not_this" not in _entry(planted)


# ---------------------------------------------------------------------------------------------- his words
def _transcript() -> pathlib.Path | None:
    env = os.environ.get("TBOT_TRANSCRIPT")
    if env:
        path = pathlib.Path(env)
        return path if path.exists() else None
    found = sorted(pathlib.Path.home().glob(".claude/projects/*/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
    return found[0] if found else None


def _eastern(record: dict) -> str | None:
    when = record.get("timestamp")
    if not when:
        return None
    return dt.datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(ET).strftime("%Y-%m-%d %H:%M:%S")


def _text_of(content) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(x, dict) and x.get("type") == "text" for x in content):
        return "\n".join(x.get("text", "") for x in content)
    return None


def _message_text(record: dict) -> str | None:
    """The text of a message of his typed while a turn runs (a ``queue-operation`` ``enqueue`` and an ``attachment`` of type ``queued_command``) or
    between turns (a ``user`` record)."""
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


def _records_holding(mm: mmap.mmap, text: str):
    """Every record (a parsed JSON line) of the transcript that holds ``text`` once JSON-escaped."""
    needle = json.dumps(text, ensure_ascii=False)[1:-1].encode()
    seen: set[int] = set()
    at = mm.find(needle)
    while at != -1:
        start = mm.rfind(b"\n", 0, at) + 1
        end = mm.find(b"\n", at)
        end = len(mm) if end == -1 else end
        if start not in seen:
            seen.add(start)
            with contextlib.suppress(ValueError):
                yield json.loads(mm[start:end])
        at = mm.find(needle, end)


def _answers_at(mm: mmap.mmap, stamp: str) -> dict | None:
    """His answers to the question box he answered at ``stamp`` (Eastern): ``{question: answer}``."""
    for record in _records_holding(mm, ANSWER[1]):
        result = record.get("toolUseResult") if record.get("type") == "user" else None
        answers = result.get("answers") if isinstance(result, dict) else None
        if isinstance(answers, dict) and answers and _eastern(record) == stamp:
            return answers
    return None


def _message_at(mm: mmap.mmap, words: str, stamp: str) -> str | None:
    """The WHOLE text of a message of his that holds ``words`` and whose Eastern time is ``stamp``, or ``None``."""
    for record in _records_holding(mm, words):
        text = _message_text(record)
        if text is not None and words in text and _eastern(record) == stamp:
            return text
    return None


@contextlib.contextmanager
def _open():
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        yield mm


def test_a_quotation_of_his_is_not_in_the_transcript():
    """His answer is a value of the answers of a question box he answered at 13:52:25 ET, and the question the entry quotes is a key of that same record;
    the option's text is in the bot's own record of 13:50:52 ET; his 14:16:20 ET message is, whole, a message of his at that time. A paraphrase inside
    quote marks reached this file as his words more than once (RULES-6). Skipped where the session transcript is not on the machine (set TBOT_TRANSCRIPT
    to use another copy)."""
    with _open() as mm:
        answers = _answers_at(mm, ANSWER[0])
        assert answers is not None, "no question box answered at 13:52:25 ET holds his answer"
        assert ANSWER[1] in [str(v) for v in answers.values()], answers
        assert QUESTION in answers, "the question the entry quotes is not a question of that box"
        assert answers[QUESTION] == ANSWER[1], "his answer to THAT question is not the one the entry gives"
        held = [r for r in _records_holding(mm, OPTION_TEXT[1]) if _eastern(r) == OPTION_TEXT[0]]
        assert held, "the option's text is not in a record of 13:50:52 ET"
        whole = _message_at(mm, GO[1], GO[0])
        assert whole is not None, "his 14:16:20 ET message is not in the transcript at that time"
        assert whole.strip() == GO[1].strip(), "the entry quotes only part of his 14:16:20 ET message"


def test_the_entry_put_a_paraphrase_in_his_mouth():
    """The entry quotes his answer and his 14:16:20 ET message as he typed them, at the time he typed them, marks the question and the option's text as the
    bot's words and not his, and quotes nothing else as his: the only timed quotations of his are those two. The 14:16:20 ET message was sent while a turn
    ran, and the entry says so."""
    entry = _entry()
    words = _section(entry, "**His words", "**Readings, said plainly.**")
    assert f'"{ANSWER[1]}"' in words and f'"{GO[1]}"' in words and f'"{QUESTION}"' in words and f'"{OPTION_TEXT[1]}"' in words
    assert "13:52:25 ET" in words and "14:16:20 ET" in words and "13:50:52 ET" in words
    assert "the bot's words and not his" in words and "the bot's words, not his" in words
    assert words.count("while a turn ran") == 1 and "Thu 26 Nov 2026" in words
    timed = re.findall(r"(\d\d:\d\d:\d\d) ET", words)
    assert sorted(set(timed)) == ["13:50:52", "13:52:25", "14:16:20"], timed
    assert "his literal" not in words, "the words paragraph carries a reading"


def test_the_entry_said_a_reading_was_his_word():
    """The readings are readings: the half-day end at 17:00 is the coordinator's reading of his "04:00-20:00", for him to correct, and asks less than he
    approved; the brief's defaults answered its four open questions and not he; the build edits no plan file."""
    readings = _section(_entry(), "**Readings, said plainly.**", "**What was measured")
    for needle in ("is read as", "the coordinator's reading", "for him to correct", "17:00", "Fri 27 Nov and Thu 24 Dec 2026", "never more", "a one-line change",
                   "defaults, not by him", "Q1", "Q2", "Q3", "Q4", "Keep as now", "edits no plan file", "No change to trading or to the page in market hours"):
        assert needle in readings, f"the readings do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- tied to the tree
def _files_line() -> str:
    entry = _entry()
    return entry[entry.rindex("Files:"):]


def test_the_entry_named_a_test_that_does_not_exist():
    """Every test name in the entry's last sentence is a real test function of this build, none is listed twice, every test the new file defines is
    listed, and every file in the Files line is on the tree."""
    entry = _entry()
    tail = entry[entry.index("Tests named after the mistake:"):]
    names = re.findall(r"`(test_[a-z0-9_]+)`", tail)
    assert len(names) == len(set(names)), "a test name is listed twice"
    corpus = " ".join((ROOT / "tests" / n).read_text() for n in (pathlib.Path(TESTS_FILE).name, pathlib.Path(ENTRY_TEST).name, "test_blind_w1_app.py"))
    for name in names:
        assert f"def {name}(" in corpus, f"{name} is not a test of this build"
    defined = set(re.findall(r"^def (test_[a-z0-9_]+)\(", (ROOT / TESTS_FILE).read_text(), re.M))
    assert defined <= set(names), f"the entry leaves out tests of the build: {sorted(defined - set(names))}"
    assert f"({len(defined)} test functions)" in entry, f"the entry does not say the file holds {len(defined)} test functions"
    listed = re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_/.]+\.(?:py|html))`", _files_line())
    assert len(listed) >= 8, listed
    for rel in listed:
        assert (ROOT / rel).exists(), rel


def test_the_entry_gave_a_sentence_the_code_does_not_say():
    """The three example sentences of the entry (the closed day, the half day after 17:00, the boot line's rule) and the route's note are what the code
    says; the chip's words are the page's."""
    from tbot.data.quote import quote_ask, quote_hours_boot_line

    entry = _entry()
    closed = quote_ask(dt.datetime(2026, 11, 26, 12, 0, tzinfo=ET))[1]
    half = quote_ask(dt.datetime(2026, 11, 27, 17, 0, tzinfo=ET))[1]
    inside = quote_ask(dt.datetime(2026, 11, 27, 10, 0, tzinfo=ET))[1]
    boot = quote_hours_boot_line(dt.datetime(2026, 11, 26, 12, 0, tzinfo=ET))
    for sentence in (closed, half):
        assert f"`{sentence}`" in entry, f"the entry does not carry {sentence!r}"
    assert inside.startswith("asked: inside the extended session of Fri 27 Nov, 04:00-17:00 ET")
    assert "`stockanalysis quote: asked: inside the extended session of <day>, 04:00-20:00 ET (exchange calendar)`" in entry
    assert boot.startswith("stockanalysis quote: asked once a cycle only inside the exchange calendar's extended session")
    assert boot.endswith("then restart.")
    assert "no quote yet; the quote is asked each cycle inside the exchange's extended session" in entry
    html = (ROOT / "src/tbot/web/static/index.html").read_text()
    assert "extended hours: closed, not asked" in entry and "extended hours: closed, not asked" in html
    api = (ROOT / "src/tbot/web/api.py").read_text()
    assert "no quote yet; the quote is asked each cycle \"" in api and "\"inside the exchange's extended session\"" in api


def test_the_entry_gave_a_number_that_does_not_add_up():
    """The log counts are labelled as the builder's own measurement, and they add up: 6,956 inside and 7,973 outside make 14,929, and 7,973 is 53.4% of
    it. The brief's earlier count (14,768 and 7,812, 52.9%) is named as the brief's, and the year's arithmetic is labelled as the brief's."""
    entry = _entry()
    measured = _section(entry, "**What was measured", "**What changes.**")
    for needle in ("14,929", "7,973", "6,956", "53.4%", "17:22 ET", "14,768", "7,812", "52.9%", "the brief's", "284,820", "240,780", "525,600", "not run again"):
        assert needle in measured, f"the measured paragraph does not say {needle!r}"
    assert 6956 + 7973 == 14929 and round(7973 / 14929 * 100, 1) == 53.4
    assert 525600 - 240780 == 284820 and round(284820 / 525600 * 100, 1) == 54.2
    assert 14929 - 14768 == 161


def test_the_entry_claimed_a_setting_or_a_pin_the_config_does_not_have():
    """The entry says the rollback is a module constant, with no setting, no ``DEFAULTS`` key, no pin and no ``TBOT_*`` variable, and that it applies on
    every profile. Hold it to the code."""
    import tbot.config as cfg
    import tbot.data.quote as quote

    assert quote.ASK_ONLY_IN_EXTENDED_SESSION is True
    assert sorted(set(quote.__all__) & {"ASK_ONLY_IN_EXTENDED_SESSION", "quote_ask", "quote_hours_boot_line"}) == [
        "ASK_ONLY_IN_EXTENDED_SESSION", "quote_ask", "quote_hours_boot_line"]
    assert not [k for k in cfg.DEFAULTS if "quote_not_asked" in k or "ask_only" in k.lower() or "extended_session" in k.lower()]
    assert not [k for k in cfg.ENV_OVERRIDES if "ASK_ONLY" in k or "NOT_ASKED" in k]
    assert "ASK_ONLY_IN_EXTENDED_SESSION" not in (ROOT / "src/tbot/config.py").read_text(), "the config names the constant: a pin or a setting"
    entry = _entry()
    lead = entry[:entry.index("**His words")]
    assert "paper account only" not in lead.lower() and "it applies on every profile" in lead and "not locked to paper in code" in lead
    locked = _section(entry, "**Not locked to paper in code, said plainly.**", "**Gates, said plainly.**")
    for needle in ("no setting", "no `TBOT_*` variable", "no profile check", "A prod profile would also stop asking at night", "`DEFAULTS` key",
                   "`HOST_CLOCK_ALARM_ENABLED`", "`WARN_ON_CACHE_SPELL`", "`CHAIN_TIMING_RECORD`", "`USE_HOST_SEND_TIME`"):
        assert needle in locked, f"the paragraph does not say {needle!r}"
    for constant in ("HOST_CLOCK_ALARM_ENABLED", "WARN_ON_CACHE_SPELL", "CHAIN_TIMING_RECORD", "USE_HOST_SEND_TIME"):
        assert any(constant in p.read_text() for p in (ROOT / "src/tbot").rglob("*.py")), f"the precedent {constant} is not in src"


def test_the_entry_said_the_chip_went_through_esc():
    """``renderQuote`` stays self-contained (three tests lift it with ``$`` and ``ago`` only), so it has no ``esc()`` to call. The entry says so, in
    plain words, and says no server string goes through ``innerHTML``; the function's body holds no ``esc(`` and no ``innerHTML``."""
    entry = _entry()
    what = _section(entry, "**What changes.**", "**What the page shows")
    for needle in ("`renderQuote` must stay self-contained", "it has no `esc()` to call", "never through `innerHTML`", "double-escape", "an element whose `innerHTML` throws"):
        assert needle in what, f"the entry does not say {needle!r}"
    body = re.search(r"function renderQuote\(.*?\n\}", (ROOT / "src/tbot/web/static/index.html").read_text(), re.S).group(0)
    assert "esc(" not in body and "innerHTML" not in re.sub(r"//.*", "", body)


def test_a_guard_that_passes_on_the_old_head_did_not_say_so():
    """The gates paragraph says that four of the new file's 35 tests pass on ``1590431c`` because they pin what STAYS, and that each says so in its
    docstring. The docstring of every one of them says "pins what STAYS", and no other test of the file does."""
    tree = ast.parse((ROOT / TESTS_FILE).read_text())
    saying = {n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
              and "pins what STAYS" in " ".join((ast.get_docstring(n) or "").split())}
    assert saying == {
        "test_a_second_caller_asked_the_quote_outside_the_gate",
        "test_the_mark_correction_decided_differently_with_the_night_gate",
        "test_a_quote_not_asked_at_night_turned_its_health_row_dead",
        "test_a_quote_that_exists_was_overruled_by_a_stale_reason",
    }, sorted(saying)
    gates = _section(_entry(), "**Gates, said plainly.**", "**Rollback.**")
    assert "four of them pin what STAYS" in gates, "the gates paragraph does not say which tests pass on the base"


def test_the_entry_said_the_gates_it_did_not_run_as_run():
    """The gates paragraph is the builder's own account. It says the tests were written first and how many failed on the base and for what reason; it
    names the mutants and that each was killed by a named test; it gives the families that were run; and it says that the independent verifier, the
    adversarial review and the full suite on the exact commit are NOT run by the builder, that nothing ran against the live bot or the vendor, and it
    claims no verdict that nobody has given."""
    gates = _section(_entry(), "**Gates, said plainly.**", "**Rollback.**")
    for needle in ("Tests first", "1590431c", "failed", "the reasons they are named after", "mutants", "killed", "named test", "Not run by the builder",
                   "adversarial review", "independent verifier", "full suite", "Nothing ran against the live bot", "the vendor", "the data folder",
                   "ruff check", "validate_requirements.py --dead"):
        assert needle in gates, f"the gates paragraph does not say {needle!r}"
    assert "VERIFIED" not in gates and "MERGE AFTER FIXES" not in gates, "the gates paragraph claims a verdict that nobody has given"


def test_the_go_live_checks_left_out_a_check_of_the_brief():
    """The brief's section 13 lists the checks after the restart: the boot line, the first cycle, no request at night, the first ask at 04:00, in session,
    the half-day 17:00 on Fri 27 Nov, the health page. The entry lists seven, numbered. They end where the fix-round paragraph begins."""
    checks = _section(_entry(), "**Go-live checks", "**Fix round 1")
    for number in range(1, 8):
        assert f"({number})" in checks, f"the go-live checks do not hold ({number})"
    for needle in ("ONE line that starts `stockanalysis quote: asked once a cycle only inside the exchange calendar's extended session`", "first cycle",
                   "api/quotes/s/TSLA", "04:00:00 ET", "pre-market $X", "17:00:00 ET", "Sat 28 and Sun 29 Nov", "/api/health", "no new row"):
        assert needle in checks, f"the go-live checks do not say {needle!r}"


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env(), check=False)


def _order() -> list[str]:
    entry = _entry()
    paragraph = _section(entry, "**Rollback.**", "**Deployment.**")
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "the entry states no `git revert --no-commit ...` order"
    assert "`git log --oneline -- tests/test_night_quote_claude_md_entry.py`" in paragraph
    return found.group(1).split()


def test_the_entry_named_a_commit_that_does_not_exist():
    shas = _order()
    assert tuple(shas) == CODE_COMMITS, f"the entry's order {shas} is not the commits of the build {CODE_COMMITS}"
    assert len(shas) == len(set(shas)) >= 2
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} (named by the entry) is not a commit here"


def test_the_stated_order_was_not_newest_first():
    """Each commit in the stated order is an ancestor of the one before it, so a revert in that order never meets a later edit of the same lines first.
    Held to git (skipped with no ``.git``)."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for newer, older in itertools.pairwise(shas):
        assert _git(ROOT, "merge-base", "--is-ancestor", older, newer).returncode == 0, f"{older} is not an ancestor of {newer}: the order is not newest first"


def _clone_at(tmp_path: pathlib.Path, name: str, commit: str) -> pathlib.Path:
    clone = tmp_path / name
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", commit).returncode == 0, f"could not check out {commit} in the clone"
    return clone


def _anchor_commit(path: str) -> str:
    """The pinned commit ``ORDER_AT`` (this test's own last edit before the 5 Dec 2026 removal), checked to be a commit that edited ``path``."""
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", path)
    assert last.returncode == 0 and last.stdout.strip().startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {path}"
    return last.stdout.strip()


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is APPLIED, in a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (not at HEAD: see the module
    docstring), with that commit reverted first as the entry says. It applies with no conflict and the whole tree is the base's afterwards (the head of
    P1, ``1590431c``), with nothing left behind and neither new test file on the tree. A sha that is not a commit FAILS here when a ``.git`` exists; with
    no ``.git`` (an export) the test is skipped."""
    shas = _order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, *shas):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    entry_commit = _anchor_commit(ENTRY_TEST)
    clone = _clone_at(tmp_path, "clone", entry_commit)
    done = _git(clone, "revert", "--no-commit", entry_commit, *shas)
    assert done.returncode == 0, f"git revert --no-commit {entry_commit[:8]} {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(clone, "diff", "--quiet", BASE).returncode == 0, f"the tree is not the text of {BASE} after the revert order"
    assert _git(clone, "diff", "--cached", "--quiet", BASE).returncode == 0, f"the index is not the text of {BASE}"
    stray = _git(clone, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the revert order left files behind: {stray}"
    assert not (clone / ENTRY_TEST).exists() and not (clone / TESTS_FILE).exists()
    assert "def quote_ask(" not in (clone / "src/tbot/data/quote.py").read_text()


TOP_P1 = "**Amendment of 26 Nov 2026 to the rollback sequence (P1)."
TOP_N1 = "**Amendment of 26 Nov 2026 to the rollback sequence (N1)."


def _p1_order() -> list[str]:
    """The revert order that P1's own entry states, read from P1's rollback paragraph."""
    entry = _flat(_raw(CLAUDE, P1))
    paragraph = entry[entry.index("**Rollback.**"):entry.index("**Deployment.**")]
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", paragraph)
    assert found, "P1's entry states no `git revert --no-commit ...` order"
    return found.group(1).split()


def test_the_top_of_the_file_sent_a_reader_to_p1_first():
    """The paragraph at the top of this file ("Amendment of 26 Nov 2026 to the rollback sequence (P1)") says "With P1 joined, take P1 out first". N1 was
    built on P1's head, so with N1 joined a reader must take N1 out first, and then P1's order applies. A third dated paragraph, right after it, says so
    and names the tree each order leaves."""
    top = CLAUDE[:CLAUDE.index("## 1. Time and dates")]
    assert TOP_P1 in top and TOP_N1 in top, "the top of the file has no dated paragraph for N1 beside P1's"
    assert top.index(TOP_P1) < top.index(TOP_N1), "N1's paragraph is not after P1's"
    paragraph = _flat(top[top.index(TOP_N1):].split("\n\n")[0])
    for needle in ("With N1 joined, take N1 out first", "its entry", "`1590431c`", "P1's order", "`b1c52a8e`", "the amendment above", "then S1", "the evening build",
                   "the night build", "the wave-5 order", "the commit that last edited the entry test"):
        assert needle in paragraph, f"the top paragraph does not say {needle!r}: {paragraph}"


def test_the_n1_order_and_then_the_p1_order_did_not_apply(tmp_path):
    """Applied. In a throwaway ``git clone --shared`` checked out at the commit that LAST EDITED THIS TEST (never at HEAD): N1's stated order (that commit
    first) leaves ``1590431c``; committed there, P1's stated order (the commit that last edited P1's entry test first, as P1's entry says) leaves
    ``b1c52a8e`` with nothing left behind. A sha that is not a commit FAILS when a ``.git`` exists; with no ``.git`` (an export) the test is skipped."""
    n1, p1 = _order(), _p1_order()
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, P1_TREE, *n1, *p1):
        assert _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit here"
    entry_commit = _anchor_commit(ENTRY_TEST)
    ident = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")
    chain = _clone_at(tmp_path, "chain", entry_commit)
    done = _git(chain, "revert", "--no-commit", entry_commit, *n1)
    assert done.returncode == 0, f"N1's order failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(chain, "diff", "--quiet", BASE).returncode == 0 and _git(chain, "diff", "--cached", "--quiet", BASE).returncode == 0
    committed = _git(chain, *ident, "commit", "-q", "-m", "N1 taken out")
    assert committed.returncode == 0, committed.stderr[-300:]
    p1_last = _git(chain, "log", "-1", "--format=%H", "--", P1_ENTRY_TEST).stdout.strip()
    assert p1_last, f"git knows no commit that edited {P1_ENTRY_TEST}"
    done = _git(chain, "revert", "--no-commit", p1_last, *p1)
    assert done.returncode == 0, f"P1's order failed after N1 was taken out: {done.stdout[-300:]} {done.stderr[-300:]}"
    assert _git(chain, "diff", "--quiet", P1_TREE).returncode == 0, f"the tree is not the text of {P1_TREE} after N1's order and then P1's"
    assert _git(chain, "diff", "--cached", "--quiet", P1_TREE).returncode == 0, f"the index is not the text of {P1_TREE}"
    stray = _git(chain, "ls-files", "--others", "--exclude-standard").stdout.split()
    assert not stray, f"the two orders left files behind: {stray}"


def test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    """The order tests must not use HEAD: at the join HEAD holds other items' commits, which this order does not revert. Since the 5 Dec 2026
    removal (plan X13) the anchor is the pinned commit ``ORDER_AT``, which edited this file, not whatever commit edits it last."""
    tree = ast.parse(pathlib.Path(__file__).read_text())
    for name in ("test_the_stated_revert_order_did_not_apply", "test_the_n1_order_and_then_the_p1_order_did_not_apply"):
        func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        calls = [[a.value if isinstance(a, ast.Constant) else None for a in c.args]
                 for c in ast.walk(func) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in {"_clone_at", "_anchor_commit"}]
        assert calls, f"{name} does not clone at a commit it computed"
        assert not [c for c in calls if "HEAD" in c], f"{name} was tried at HEAD"
        assert any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_anchor_commit" for n in ast.walk(func)), (
            f"{name} does not take the pinned commit that edited this test")
        assert not any(isinstance(n, ast.Name) and n.id == "_last_edit" for n in ast.walk(func)), f"{name} found its anchor with a moving last edit"
    assert re.fullmatch(r"[0-9a-f]{8}", ORDER_AT), "the anchor is not a pinned short sha"


# ---------------------------------------------------------------------------------------------- fix round 1 (the review of 26 Nov 2026)
FIX_ROUND = "**Fix round 1 (26 Nov 2026, after the adversarial review)."


def _fix_round() -> str:
    entry = _entry()
    assert FIX_ROUND in entry, "the entry has no fix-round paragraph"
    return _section(entry, FIX_ROUND, "**Files and tests.**")


def _check(number: int) -> str:
    checks = _section(_entry(), "**Go-live checks", "**Fix round 1")
    return _section(checks, f"({number}) ", f"({number + 1}) ") if number < 7 else checks[checks.index("(7) "):]


def test_go_live_check_3_read_1566_on_a_clean_night(tmp_path):
    """Go-live check (3) said "reads 0 until 04:00". The log holds 10,392 old quote lines in the undated September format (``22:16:04 ET INFO ...``);
    their first 19 characters, when a line starts ``20:`` to ``23:``, sort AFTER ``2026-11-26 ...``, so the filter passed 1,566 of them and the check
    read 1,566 on a clean night, and a correct build looked broken (F1 of the review). The command is RUN here against a planted log: three undated
    lines that sort high, one dated line before the cutoff and two after it give 2, and the same log without the two later lines gives 0. The cutoff in
    the entry is an example: the test swaps it for its own."""
    text = _check(3)
    found = [c for c in re.findall(r"`([^`]+)`", text) if "awk -v b=" in c]
    assert len(found) == 1, f"check (3) holds {len(found)} awk commands"
    command = found[0]
    assert "/^20[0-9][0-9]-[0-9][0-9]-[0-9][0-9] / && substr($0,1,19) >= b" in command, "the filter is not anchored on a dated line"
    assert "logs/tbot.err.log" in command and command.rstrip().endswith("grep -ac 'api/quotes/s/TSLA'")
    command = re.sub(r'-v b="[^"]*"', '-v b="2026-11-26 19:30:00"', command)
    url = 'HTTP Request: GET https://stockanalysis.com/api/quotes/s/TSLA "HTTP/1.1 200 OK"'
    lines = [f"22:16:04 ET INFO    {url}", f"23:01:12 ET INFO    {url}", f"20:30:00 ET INFO    {url}",
             f"2026-11-26 19:29:28 ET INFO    {url}", f"2026-11-26 19:31:28 ET INFO    {url}", f"2026-11-27 04:00:03 ET INFO    {url}"]
    (tmp_path / "logs").mkdir()
    for kept, expected in ((lines, "2"), (lines[:4], "0")):
        (tmp_path / "logs" / "tbot.err.log").write_text("\n".join(kept) + "\n")
        done = subprocess.run(["sh", "-c", command], cwd=tmp_path, capture_output=True, text=True, timeout=60)
        assert done.stdout.strip() == expected, f"check (3) read {done.stdout.strip()!r} where {expected} is right: {done.stderr[-200:]}"
    # the old form is the mistake: it passes the undated lines
    old = command.replace("/^20[0-9][0-9]-[0-9][0-9]-[0-9][0-9] / && ", "")
    (tmp_path / "logs" / "tbot.err.log").write_text("\n".join(lines[:4]) + "\n")
    done = subprocess.run(["sh", "-c", old], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "3", "the unanchored form no longer shows the mistake this test exists for"


def test_the_night_count_was_given_for_a_calendar_day_as_if_it_were_one_night():
    """The entry said "A clean weeknight, 20:00 to 04:00, was 480 requests (Mon 16 Nov)". 480 is the out-of-window count of the CALENDAR day Mon 16 Nov
    (00:00 to 04:00 and 20:00 to 24:00: halves of two nights). The one night, Mon 16 Nov 20:00 to Tue 17 Nov 04:00, holds 476 (N4 of the review)."""
    measured = _section(_entry(), "**What was measured", "**What changes.**")
    assert "was 480 requests (Mon 16 Nov)" not in measured
    for needle in ("476", "Mon 16 Nov 20:00 to Tue 17 Nov 04:00", "480 is the count of the calendar day Mon 16 Nov"):
        assert needle in measured, f"the measured paragraph does not say {needle!r}"


def test_go_live_check_4_called_the_old_after_hours_print_a_failure():
    """From 04:00 the vendor replays the last after-hours print until its first pre-market print (the brief measured 04:03:20 ET on 25 Nov). A correct
    chip then reads "after-hours $X · Nh old" in amber, not "pre-market $X" (N7 of the review). The check says so, so a reader does not take a correct
    chip for a failure."""
    four = _check(4)
    for needle in ("pre-market $X", "until the vendor's first pre-market print", "after-hours $X", "amber", "not a failure", "04:03:20"):
        assert needle in four, f"go-live check (4) does not say {needle!r}"


def test_the_gates_paragraph_gave_no_result_for_the_second_run_of_the_entry_tests():
    """"the same files were run again with it, after it was written" gave no result (N11 of the review). It gives the builder's 520 passed and the
    review's 519 passed, 1 skipped (an unrelated entry test that wants another session's transcript), each labelled as whose run it was."""
    gates = _section(_entry(), "**Gates, said plainly.**", "**Rollback.**")
    assert "the same files were run again with it, after it was written;" not in gates
    for needle in ("520 passed", "519 passed, 1 skipped", "the builder's", "the reviewer's", "another session's transcript"):
        assert needle in gates, f"the gates paragraph does not say {needle!r}"


def test_the_entry_claimed_a_scan_the_test_does_not_make():
    """The entry says nothing else in ``src``, ``scripts`` or ``research`` asks the quote and that a test pins it. The test scanned ``src`` and
    ``scripts`` only (N6 of the review). It scans ``research`` too, for a maker of the client and for a call of ``fetch`` or ``quote_reader``."""
    entry = _entry()
    assert "nothing else in `src`, `scripts` or `research` asks it (a test pins the count" in entry
    source = (ROOT / TESTS_FILE).read_text()
    func = source[source.index("def test_a_second_caller_asked_the_quote_outside_the_gate"):source.index("def test_the_not_asked_field_was_written_and_never_declared")]
    assert 'ROOT / "research"' in func and 'rglob("*.py")' in func and "callers == []" in func


def test_reading_two_said_the_chip_was_hidden_in_session_for_every_view():
    """Reading (2) said "In the regular session the header chip is hidden, as before". It is hidden when the loop answers; a not-asked answer that meets
    a regular session is an OLD view (a loop that stopped at night), and the chip says so in amber (F2 of the review). The reading says both."""
    readings = _section(_entry(), "**Readings, said plainly.**", "**What was measured")
    two = readings[readings.index("(2) "):readings.index("(3) ")]
    for needle in ("hidden", "when the loop answers", "an OLD view", "amber", "not asked", "regular session"):
        assert needle in two, f"reading (2) does not say {needle!r}: {two}"
    assert "In the regular session the header chip is hidden, as before." not in two


def test_the_fix_round_paragraph_was_missing_or_left_out_a_finding():
    """The fix-round paragraph names every finding of the review (F1, F2, N1 to N7, N9, N10, N11), says that the verdict was MERGE AFTER FIXES with no
    money-path defect, that N8 and N12 are the coordinator's, and which of its new tests passed before the fix (they kill a mutant that survived) and
    which failed. Every test it names is a test of this build."""
    para = _fix_round()
    for needle in ("MERGE AFTER FIXES", "no defect on the money path", "F1", "F2", "N1", "N2", "N3", "N4", "N5", "N6", "N7", "N9", "N10", "N11",
                   "N8", "N12", "the coordinator's", "M13", "M15", "M34", "M40", "failed on `e55fbb21`", "passes on `e55fbb21`", "Not run by the builder",
                   "independent verifier", "full suite"):
        assert needle in para, f"the fix-round paragraph does not say {needle!r}"
    corpus = " ".join((ROOT / "tests" / n).read_text() for n in (pathlib.Path(TESTS_FILE).name, pathlib.Path(ENTRY_TEST).name))
    names = re.findall(r"`(test_[a-z0-9_]+)`", para)
    assert names, "the fix-round paragraph names no test"
    for name in names:
        assert f"def {name}(" in corpus, f"{name} is not a test of this build"
